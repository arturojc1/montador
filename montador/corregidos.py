"""Copias corregidas para la vista previa: el trozo del proxy que usa una toma, con su corrección de color, de sonido y óptica ya
puesta, en .cache/corregidos/. Reproducirlas cuesta lo mismo que un proxy, así que corregir no quita fluidez. También lleva puesto el
fundido encadenado con la toma anterior (encadenado.py), que si no obligaría a reproducir dos vídeos a la vez.

Cada copia cubre el rango de la toma con un margen y se nombra con la huella de todo lo que la define: si algo cambia es
otra copia, y las viejas se borran cuando la carpeta pasa de TOPE_BYTES."""
import base64
import hashlib
import json
import math
import os
import subprocess
import tempfile
import threading
import time

from . import aislar, audio, catalogo, color, elecciones, encadenado, encuadre, fluida, optica, proxies, recuadro, render, velocidad

VERSION = 3
MAX_CAUDAL = "4M"         # tope de las copias: el grano no se comprime, y sin tope cuesta el quíntuple de reproducir
CARPETA = os.path.join(".cache", "corregidos")
TOPE_BYTES = 2 * 1024 ** 3
FOTOGRAMA_LADO = 768
PROXY_W, PROXY_H = 768, 432
ENCUADRADA, CON_FONDO = "-encuadrada", "-fondo"      # en el nombre de las copias que ya llevan puesto el encuadre, o el fondo de una foto
_CERROJO = threading.Lock()


_PROYECTO = {}


def color_montaje(d):
    """El color de todo el montaje, de proyecto.json, que solo se relee si cambia."""
    ruta = os.path.join(d, "proyecto.json")
    try:
        st = os.stat(ruta)
    except OSError:
        return {}
    clave = (os.path.abspath(ruta), st.st_mtime_ns, st.st_size)
    if _PROYECTO.get("clave") != clave:
        with open(ruta, encoding="utf-8") as f:
            _PROYECTO.update(clave=clave, color=color.del_montaje(json.load(f).get("color")))
    return _PROYECTO["color"]


def _correccion(t, montaje=None):
    """{color, audio, optica, velocidad, rampa} de la toma o foto que cambian algo, o {}. `montaje`: el color que va encima del suyo."""
    res = {k: c for k, mod in (("color", color), ("audio", audio), ("optica", optica)) if t.get(k) and (c := mod.limpio(t[k]))}
    if c := color.con_montaje(res.get("color"), montaje):
        res["color"] = c
    e = encuadre.apaisado(t.get("encuadre"))
    if e.get("fondo") == "difuminado":
        res["fondo"] = "difuminado"
    res.update(velocidad.marca(t))
    # la rampa depende de dónde empieza y acaba la toma
    return {**res, **({"velocidad": v} if (v := velocidad.de(t)) != 1 else {}),
            **({"rampa": {**t["rampa"], "entrada_s": t["entrada_s"], "salida_s": t["salida_s"]}} if t.get("rampa") else {})}


def _huella_lut(d, c):
    """Lo que distingue a la LUT de la corrección `c` (None sin ella): si el fichero cambia, es otra copia."""
    if (c or {}).get("montaje"):
        suya, otra = _huella_lut(d, {**c, "montaje": None}), _huella_lut(d, c["montaje"])
        return [suya, otra] if otra else suya
    if not (c or {}).get("lut"):
        return None
    try:
        st = os.stat(color.ruta_lut(d, c["lut"]))
        return [st.st_size, st.st_mtime_ns]
    except (ValueError, OSError):
        return "falta"


def _huella(d, rel, resto):
    st = os.stat(os.path.join(d, rel))
    return hashlib.sha256(json.dumps([VERSION, rel, st.st_size, st.st_mtime_ns, resto], sort_keys=True).encode()).hexdigest()[:20]


def _marco(e, W, H):
    """Dónde está la imagen del clip dentro de su proxy de W×H, que la lleva entera con bandas negras: (ancho, alto, esquina).
    Las correcciones son de la imagen, no de las bandas. `esquina`: ver color.filtros (un 4:3 se ve recortado a 16:9)."""
    w, h = proxies.dimensiones(e)
    a = w / h if w and h else W / H
    if abs(a - 16 / 9) < 0.02:
        return W, H, 1.0
    par = lambda x: int(x / 2 + 0.01) * 2                # hacia dentro: que no entre una columna de la banda
    pw, ph = (par(H * a), H) if a < W / H else (W, par(W / a))
    if a < render.HORIZONTAL_MIN:
        return pw, ph, 1.0
    vw, vh = min(pw, ph * 16 / 9), min(ph, pw * 9 / 16)
    return pw, ph, math.hypot(pw, ph) / math.hypot(vw, vh)


def _visto(pw, ph, esquina):
    """La parte del ancho y del alto de la imagen de pw×ph que se acabará viendo (un 4:3 se ve recortado a 16:9): ver color.peso_zona."""
    return (1.0, 1.0) if esquina == 1 else (min(1.0, ph * 16 / 9 / pw), min(1.0, pw * 9 / 16 / ph))


def _aspecto(e):
    w, h = proxies.dimensiones(e)
    return w / h if w and h else 16 / 9


def _origen(d, e, ligero):
    return (proxies.ruta_ligero(d, e) if ligero else None) or elecciones._proxy(d, e)


def _llena(e):
    """Cuánto amplía la página el proxy del clip para llenar el cuadro (como `escalaToma`)."""
    w, h = proxies.dimensiones(e)
    a = w / h if w and h else 16 / 9
    return max((16 / 9) / a, a / (16 / 9)) if a >= render.HORIZONTAL_MIN and abs(a - 16 / 9) >= 0.02 else 1.0


def _encadenado(d, e, toma, previo, ligero):
    """Lo que define el fundido encadenado con la toma anterior, `previo` = (su clip, ella): {s, entrada_s, escala, negro, salida_s, cola,
    correccion}; {} si no lo hay o el clip anterior no tiene proxy. `cola` es la huella de la imagen de la que sale."""
    s = encadenado.de(toma)
    if not s or not previo or not previo[0]:
        return {}
    ep, p = previo
    origen = _origen(d, ep, ligero)
    if not origen:
        return {}
    copia = plan(d, ep, p, ligero)
    en, sale = encuadre.apaisado(toma.get("encuadre")), encuadre.apaisado(p.get("encuadre"))
    if en or sale:
        # cada una con su encuadre: las dos van ya encuadradas en la copia
        z = encadenado.escala(p, toma)
        return {"encuadre": _encuadre(toma, en), "encadenado": {
            "s": s, **_transicion(toma), "entrada_s": toma["entrada_s"], "salida_s": p["salida_s"], "negro": bool(p.get("fundido_img_salida_s")), "escala": round(z, 4),
            "encuadre": None if copia and copia["correccion"].get("encuadre") else encuadre.final(sale, p["salida_s"], _aspecto(ep)), "cola": copia["rel"] if copia else _huella(d, origen, None)}}
    return {"encadenado": {"s": s, **_transicion(toma, _llena(e)), "entrada_s": toma["entrada_s"], "salida_s": p["salida_s"], "negro": bool(p.get("fundido_img_salida_s")),
                           "escala": round(encadenado.escala(p, toma, _llena(ep), _llena(e)), 4),
                           "cola": copia["rel"] if copia else _huella(d, origen, None)}}


def _transicion(toma, llena=1.0):
    """Lo que define cómo entra `toma`, si no se disuelve sin más: la transición y qué parte de la copia se ve."""
    t = encadenado.tipo(toma)
    return {} if t == "disolver" else {"tipo": t, "amplia": round(encadenado.amplia(toma, llena), 4)}


def _encuadre(toma, e):
    """Lo que define el encuadre cuando va dentro de la copia: él y el rato en que se mueve."""
    return {"e": e, "entrada_s": toma["entrada_s"], "salida_s": toma["salida_s"], "recorte": 2}      # 2: en posición par (ver encuadre.filtros)


_CATALOGO = {}


def _del_catalogo(d, archivo):
    """La entrada de `archivo`; el catálogo solo se relee si cambia."""
    ruta = os.path.join(d, "catalogo.json")
    try:
        st = os.stat(ruta)
    except OSError:
        return None
    clave = (os.path.abspath(ruta), st.st_mtime_ns, st.st_size)
    if _CATALOGO.get("clave") != clave:
        _CATALOGO.update(clave=clave, indice=elecciones.indice(catalogo.cargar(d)))
    return _CATALOGO["indice"].get(archivo)


def _recuadro(d, toma, ligero):
    """Lo que define el recuadro de la toma, {recuadro: {...}}; {} si no lleva, o si lo que enseña no está o no tiene proxy."""
    r = recuadro.limpio(toma.get("recuadro"))
    e = _del_catalogo(d, r["archivo"]) if r else None
    if not e:
        return {}
    if e.get("tipo") == "foto":
        # la huella es la del original: su vista se hace al preparar la copia
        if not e.get("ruta") or not os.path.isfile(e["ruta"]):
            return {}
        origen, st = os.path.join("vistas", f"{e['id']}.jpg"), os.stat(e["ruta"])
        h = [st.st_size, st.st_mtime_ns]
    else:
        origen = _origen(d, e, ligero)
        if not origen:
            return {}
        h = _huella(d, origen, None)
    en = encuadre.apaisado(toma.get("encuadre"))         # el recuadro no se mueve con la imagen: el encuadre va ya en la copia
    return {**({"encuadre": _encuadre(toma, en)} if en else {}), "recuadro": {"r": r, "origen": origen, "huella": h, "entrada_s": toma["entrada_s"], "salida_s": toma["salida_s"],
                         "zoom": round(recuadro.zoom_maximo(toma), 4), **({"tinte": t, "lut": _huella_lut(d, t)} if (t := color.tinte(color_montaje(d))) else {})}}


def plan(d, e, toma, ligero=False, previo=None):
    """{rel, desde_s, hasta_s, origen, correccion} de la copia corregida de la toma, exista o no; None si la toma no tiene
    correcciones o el clip no tiene proxy. `previo`: (clip, toma) de la anterior, por si se funde con ella."""
    cor = {**_correccion(toma, color_montaje(d)), **_recuadro(d, toma, ligero), **(_encadenado(d, e, toma, previo, ligero) if e else {})}
    origen = _origen(d, e, ligero) if cor and e else None
    if not origen:
        return None
    a, b = optica.ventana(toma["entrada_s"], toma["salida_s"], e.get("duracion_s"), velocidad.de(toma))
    lut = _huella_lut(d, cor.get("color"))
    h = _huella(d, origen, [a, b, cor, *([lut] if lut else [])])
    # la página lo ve en el nombre: lo que ya va encuadrado no se vuelve a encuadrar
    return {"rel": os.path.join(CARPETA, h + (ENCUADRADA if cor.get("encuadre") else "") + ".mp4"), "desde_s": a, "hasta_s": b, "origen": origen, "correccion": cor}


def _usar(ruta):
    """True si la copia existe; la marca como usada (una vez al día basta) para que la poda se lleve antes las viejas."""
    try:
        st = os.stat(ruta)
        if time.time() - st.st_mtime > 86400:
            os.utime(ruta)
        return st.st_size > 0
    except OSError:
        return False


def estado(d, e, toma, previo=None):
    """Para la línea: {normal, ligera: ruta o None si falta hacerla, desde_s}; None sin correcciones."""
    p = plan(d, e, toma, previo=previo)
    if p is None:
        return None
    q = plan(d, e, toma, True, previo)
    return {"normal": p["rel"] if _usar(os.path.join(d, p["rel"])) else None,
            "ligera": q["rel"] if _usar(os.path.join(d, q["rel"])) else None, "desde_s": p["desde_s"],
            **({"velocidad": v} if (v := velocidad.de(toma)) != 1 else {})}


def _ffmpeg(destino, args):
    """ffmpeg a baja prioridad y con pocos hilos, hacia un temporal que se coloca al acabar."""
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".en_curso.", suffix=os.path.splitext(destino)[1], dir=os.path.dirname(destino))
    os.close(fd)
    try:
        r = subprocess.run(["nice", "-n", "10", "ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", *args, tmp],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode != 0 or os.path.getsize(tmp) == 0:
            raise RuntimeError((r.stderr.strip().splitlines() or ["ffmpeg falló"])[-1])
        os.replace(tmp, destino)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _podar(carpeta, salvo):
    """Deja la carpeta en TOPE_BYTES borrando lo que hace más que no se usa; y los restos de una copia interrumpida. La copia muda
    (proxies.muda) cuenta y se va con la suya."""
    vivos, sueltas = [], {}
    for f in os.scandir(carpeta):
        st = f.stat()
        if f.name.startswith(".en_curso."):
            if time.time() - st.st_mtime > 3600:
                os.unlink(f.path)
        elif f.name.endswith(proxies.MUDO):
            sueltas[f.path.removesuffix(proxies.MUDO) + ".mp4"] = st.st_size
        elif f.path != salvo:
            vivos.append((st.st_mtime, st.st_size, f.path))
    total = sum(x[1] for x in vivos) + sum(sueltas.values()) + os.path.getsize(salvo)
    for _, tam, ruta in sorted(vivos):
        if total <= TOPE_BYTES:
            break
        os.unlink(ruta)
        total -= tam
        if ruta in sueltas:
            os.unlink(ruta.removesuffix(".mp4") + proxies.MUDO)
            total -= sueltas[ruta]


def hacer(d, e, toma, ligero=False, previo=None):
    """La copia corregida de la toma, hecha si falta: {ruta, desde_s}. None si no hay nada que corregir."""
    p = plan(d, e, toma, ligero, previo)
    if p is None:
        return None
    destino = os.path.join(d, p["rel"])
    enc = p["correccion"].get("encadenado")
    cola = _entrada_cola(d, enc, *previo, ligero) if enc and not _usar(destino) else None
    with _CERROJO:                         # de una en una: la edición no compite con ella
        if not _usar(destino):
            cor = p["correccion"]
            es_ligero = ligero and p["origen"] == proxies.ruta_ligero(d, e)
            entrada = ["-ss", f"{p['desde_s']:g}", "-t", f"{p['hasta_s'] - p['desde_s']:.3f}", "-i", os.path.join(d, p["origen"])]
            trf, suena = [], ["-map", "0:a:0?"]
            try:
                r = cor.get("rampa")
                if r and r["forma"] in velocidad.ORDENES:         # del revés: la imagen sale de un trozo ya en ese orden; el sonido, del de siempre
                    os.makedirs(os.path.dirname(destino), exist_ok=True)
                    trf.append(f"{destino}.orden.mp4")
                    velocidad.reordenar(os.path.join(d, p["origen"]), trf[0], r["forma"], r["entrada_s"], r["salida_s"], r["entrada_s"] - p["desde_s"], p["hasta_s"] - r["salida_s"], e.get("duracion_s"))
                    sonido, entrada = entrada, ["-i", trf[0]]
                else:
                    sonido = []
                lenta = cor.get("lenta") == "fluida"
                if lenta:                                         # a cámara lenta: la imagen sale de un trozo ya a su velocidad, con los fotogramas que le faltan
                    os.makedirs(os.path.dirname(destino), exist_ok=True)
                    trf.append(f"{destino}.lenta.mp4")
                    sonido = sonido or entrada
                    _hacer_lenta(d, p, cor, trf[-2] if len(trf) > 1 else None, trf[-1], es_ligero)
                    entrada = ["-i", trf[-1]]
                vf, af = _filtros_video(d, e, cor, p["desde_s"], entrada, es_ligero, trf, p["hasta_s"], lenta), velocidad.filtros_audio(cor.get("velocidad", 1)) + audio.filtros(cor.get("audio"), p["desde_s"], cor.get("velocidad", 1))
                if cola or cor.get("recuadro"):
                    v, grafo, mas = cor.get("velocidad", 1), [f"[0:v:0]{','.join([*vf, f'fps={render.FPS}'])},setsar=1[p]"], []
                    if cor.get("recuadro"):
                        mas, g = _con_recuadro(d, e, cor["recuadro"], 2 if cola else 1, p["desde_s"], v, es_ligero, trf, bool(cor.get("encuadre")))
                        grafo.append(g)
                    if cola:
                        grafo.append(_con_cola("q" if mas else "p", enc, (enc["entrada_s"] - p["desde_s"]) / v, cola[1], es_ligero, previo[0]))
                    imagen = [*(cola[0] if cola else []), *mas, "-filter_complex", ";".join(grafo), "-map", "[v]" if cola else "[q]"]
                else:
                    imagen = ["-map", "0:v:0", *(["-vf", ",".join(vf)] if vf else [])]
                if (cantidad := (cor.get("audio") or {}).get("aislar")) and render.tiene_audio(e["ruta"]):      # del original: la voz limpia ya vale para montar
                    voz, cero = aislar.pista(e["ruta"], p["desde_s"], p["hasta_s"], cantidad)
                    sonido = ["-ss", f"{p['desde_s'] - cero:.3f}", "-t", f"{p['hasta_s'] - p['desde_s']:.3f}", "-i", voz]
                if sonido:
                    k = 1 + imagen.count("-i")                    # las entradas van delante de los filtros
                    corte = next((i for i, x in enumerate(imagen) if x in ("-filter_complex", "-map")), 0)
                    imagen, suena = [*imagen[:corte], *sonido, *imagen[corte:]], ["-map", f"{k}:a:0?"]
                _ffmpeg(destino, ["-threads", "2", *entrada, *imagen, *suena, *(["-af", ",".join(af)] if af else []),
                              "-c:v", "libx264", "-preset", "superfast", "-crf", "21", "-maxrate", MAX_CAUDAL, "-bufsize", MAX_CAUDAL, "-bf", "0", "-g", "12",
                              "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                              "-color_range", "tv", "-threads", "3", "-c:a", "aac", "-b:a", "128k", "-ac", "2",
                              "-movflags", "+faststart", "-map_metadata", "-1"])
            finally:
                for f in trf:
                    if os.path.exists(f):
                        os.unlink(f)
            _podar(os.path.dirname(destino), destino)
    return {"ruta": p["rel"], "desde_s": p["desde_s"], **({"velocidad": v} if (v := velocidad.de(toma)) != 1 else {})}


def _entrada_cola(d, enc, ep, p, ligero):
    """(argumentos de entrada, fotogramas que sobran delante) de la cola de la toma anterior: lo que sigue a su salida, con sus
    correcciones. Se lee desde un poco antes: si el vídeo se acaba ahí, se repite su último fotograma."""
    copia = hacer(d, ep, p, ligero)
    t = (p["salida_s"] - copia["desde_s"]) / copia.get("velocidad", 1) if copia else p["salida_s"]
    antes = min(int(t * render.FPS), 12)
    return (["-ss", f"{t - antes / render.FPS:.3f}", "-t", f"{antes / render.FPS + enc['s'] + 0.2:.3f}",
             "-i", os.path.join(d, copia["ruta"] if copia else _origen(d, ep, ligero))], antes)


def _con_recuadro(d, e, rec, k, desde_s, v, ligero, borrar, encuadrada=False):
    """(argumentos de entrada, grafo de [p] a [q]) del recuadro de una copia que empieza en el segundo `desde_s` del clip `e`."""
    r = rec["r"]
    W, H = (proxies.LIGERO_W, proxies.LIGERO_H) if ligero else (PROXY_W, PROXY_H)
    llena = 1.0 if encuadrada else _llena(e)
    w, h = W / llena, H / llena              # lo que se verá del proxy cuando la página llene el cuadro con él
    er = _del_catalogo(d, r["archivo"])
    ruta, recorte, queda = os.path.join(d, rec["origen"]), "", None
    if er.get("tipo") == "foto":
        a, b = render.dimensiones(ruta)
    else:
        rw, rh = (proxies.LIGERO_W, proxies.LIGERO_H) if ligero and rec["origen"] == proxies.ruta_ligero(d, er) else (PROXY_W, PROXY_H)
        a, b, _ = _marco(er, rw, rh)
        recorte = f"crop={a}:{b}," if (a, b) != (rw, rh) else ""
        queda = er["duracion_s"] - (r.get("entrada_s") or 0) if er.get("duracion_s") else None
    return recuadro.poner("p", "q", k, r, ruta, a / b, ((W - w) / 2, (H - h) / 2, w, h),
                          ((rec["entrada_s"] - desde_s) / v, (rec["salida_s"] - rec["entrada_s"]) / v, queda), borrar, render.FPS, rec["zoom"],
                          "" if er.get("tipo") == "foto" else None, recorte, tinte=color.filtros(color.con_lut(d, rec.get("tinte")), H))


def _con_cola(base, enc, desde_s, antes, ligero, ep=None):
    """El grafo de la copia de una toma que se funde con la anterior: la cola encima de [base] desde su entrada, en [v]."""
    W, H = (proxies.LIGERO_W, proxies.LIGERO_H) if ligero else (PROXY_W, PROXY_H)
    n = max(1, int(enc["s"] * render.FPS + 0.5))
    w, h = (round(x * enc["escala"] / 2) * 2 for x in (W, H))
    coloca, z = "", enc.get("amplia") or 1
    vw, vh = (round(x / z / 2) * 2 for x in (W, H))
    ventana = (vw, vh, (W - vw) // 4 * 2, (H - vh) // 4 * 2) if z > 1.001 else None
    if enc.get("encuadre") is not None:              # la anterior, encuadrada como acaba
        e, (pw, ph, _) = enc["encuadre"], _marco(ep, W, H)
        coloca = ",".join([*([f"crop={pw}:{ph}"] if (pw, ph) != (W, H) else []), *encuadre.filtros(e, _aspecto(ep), pw, ph, W, H, i=1)]) + ","
    return (f"[1:v:0]fps={render.FPS},tpad=stop_mode=clone:stop_duration=2,trim=start_frame={antes}:end_frame={antes + n},setpts=PTS-STARTPTS,"
            f"{coloca}scale={w}:{h},crop={min(w, W)}:{min(h, H)},pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
            f"{',lutyuv=y=16:u=128:v=128' if enc['negro'] else ''}[c];" + encadenado.mezcla(base, "c", n, desde_s, enc.get("tipo") or "disolver", ventana, render.FPS) + "[v]")


def _segundo(r, s):
    """El segundo del original que se ve donde, sin la rampa `r`, se vería el `s`."""
    dura = r["salida_s"] - r["entrada_s"] if r else 0
    return r["entrada_s"] + velocidad.recorrido(r, (s - r["entrada_s"]) / dura) * dura if dura else s


def _hacer_lenta(d, p, cor, orden, destino, ligero):
    """El trozo de proxy de la copia `p`, ya a su velocidad y con todos sus fotogramas. `orden`: el vídeo ya puesto en su orden, si va del revés."""
    v, r, desde, hasta = cor.get("velocidad", 1), cor.get("rampa"), p["desde_s"], p["hasta_s"]
    a, b = (r["entrada_s"], r["salida_s"]) if r else (desde, hasta)
    antes, frames, total = round((a - desde) / v * render.FPS), max(round((b - a) / v * render.FPS), 1), math.ceil((hasta - desde) / v * render.FPS)
    base = a - desde if orden else a
    cuando = [max(base + s, 0) for s in fluida.instantes(v, r, antes, frames, total, render.FPS)]
    W, H = (proxies.LIGERO_W, proxies.LIGERO_H) if ligero else (PROXY_W, PROXY_H)
    fluida.aparte(orden or os.path.join(d, p["origen"]), destino, cuando, W, H)


def _filtros_video(d, e, cor, desde_s, entrada, ligero, borrar, hasta_s=None, a_su_ritmo=False):
    """Los filtros de imagen de la copia: óptica y color sobre la imagen sin sus bandas, que se vuelven a poner al final. El
    fichero con el movimiento medido se apunta en `borrar`. `desde_s` y `hasta_s`: los segundos del clip en que empieza y acaba la copia.
    `a_su_ritmo`: la entrada ya va a la velocidad que toca."""
    W, H = (proxies.LIGERO_W, proxies.LIGERO_H) if ligero else (PROXY_W, PROXY_H)
    pw, ph, esquina = _marco(e, W, H)
    recorte = [f"crop={pw}:{ph}"] if (pw, ph) != (W, H) else []
    o = cor.get("optica") or {}
    v = cor.get("velocidad", 1)
    r = cor.get("rampa")
    rampa = ({k: r[k] for k in ("forma", "cantidad", "en") if k in r}, r["entrada_s"] - desde_s, (r["salida_s"] - r["entrada_s"]) / v) if r else None
    ritmo = [x for y in velocidad.filtros_video(v, render.FPS, render.FPS, rampa) for x in y] if v != 1 or r else []
    if a_su_ritmo:
        ritmo = [f"fps={render.FPS}"]
    en = cor.get("encuadre")
    segundo, frames = lambda n: _segundo(r, desde_s + n / render.FPS * v), round(((hasta_s or desde_s) - desde_s) / v * render.FPS)
    c = color.con_recorrido(cor.get("color"), segundo, frames)
    if (color.mira_delante(c) or en or any("mueve" in z for z in (c or {}).get("zonas") or ())) and not ritmo:
        ritmo = [f"fps={render.FPS}"]
    antes = recorte + ritmo + optica.filtros_lente(o)
    vf = list(antes)
    if o.get("estabilizar"):
        borrar.append(optica.medir(entrada, antes, tempfile.gettempdir(), ("-threads", "2")))
        vf.append(optica.filtro_mover(o, borrar[-1], pw, render.FPS))
    if r:
        vf += velocidad.parada(r, round((r["salida_s"] - r["entrada_s"]) / v * render.FPS), round((r["entrada_s"] - desde_s) / v * render.FPS))
    visto = _visto(pw, ph, esquina)
    vf += color.filtros(color.con_lut(d, c), round(ph * visto[1]), esquina, visto)
    if en:
        dura = (en["salida_s"] - en["entrada_s"]) / v
        avance = f"((in-1)/{render.FPS}-{(en['entrada_s'] - desde_s) / v:.4f})/{dura:.4f}"
        return vf + encuadre.filtros(encuadre.con_recorrido(en["e"], segundo, frames), _aspecto(e), pw, ph, W, H, avance)
    if cor.get("fondo") and recorte:
        return vf + [encuadre.difuminado(pw, ph, W, H)]
    return (vf + [f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black"] if recorte else vf) if vf else []


# --- fotos ----------------------------------------------------------------------------------------------------------------

def fondo_foto(f):
    """El giro (grados) con el que hay que poner el fondo difuminado a la foto `f`; None si no lo lleva."""
    return f.get("giro") or 0 if encuadre.limpio(f.get("encuadre")).get("fondo") == "difuminado" else None


def plan_foto(d, fid, c, fondo=None):
    """Ruta relativa de la vista corregida de la foto `fid` (su vista tiene que existir); None sin corrección. Con `fondo` (ver fondo_foto) es
    un cuadro entero, con la foto ya girada."""
    c = color.con_montaje(color.limpio(c or {}), color_montaje(d), foto=True)
    vista = os.path.join("vistas", fid + ".jpg")
    if not (c or fondo is not None) or not os.path.isfile(os.path.join(d, vista)):
        return None
    lut = _huella_lut(d, c)
    return os.path.join(CARPETA, _huella(d, vista, [c, *([lut] if lut else []), *([["fondo", fondo]] if fondo is not None else [])])
                        + (CON_FONDO if fondo is not None else "") + ".jpg")


def estado_foto(d, fid, c, fondo=None):
    rel = plan_foto(d, fid, c, fondo)
    return rel if rel and _usar(os.path.join(d, rel)) else None


def hacer_foto(d, fid, c, fondo=None):
    """La vista corregida de la foto, hecha si falta: {ruta} o None sin corrección."""
    from . import fotos
    rel = plan_foto(d, fid, c, fondo)
    if rel is None:
        return None
    destino = os.path.join(d, rel)
    with _CERROJO:
        if not _usar(destino):
            vista = os.path.join(d, "vistas", fid + ".jpg")
            detras, c = [], color.con_montaje(color.limpio(c or {}), color_montaje(d), foto=True)
            if fondo is not None:
                w, h = render.dimensiones(vista)
                w, h = (h, w) if fondo % 180 else (w, h)
                k = min(1920 / w, 1080 / h)
                pw, ph = (round(x * k / 2) * 2 for x in (w, h))
                detras = [*([fotos.GIRO[fondo].rstrip(",")] if fondo else []), f"scale={pw}:{ph}:flags=lanczos,setsar=1,format=gbrp",
                          *([encuadre.difuminado(pw, ph, 1920, 1080, rgb=True)] if (pw, ph) != (1920, 1080) else [])]
            _ffmpeg(destino, ["-i", vista, "-frames:v", "1", "-vf",
                              ",".join((color.filtros_foto(color.con_lut(d, c), render.dimensiones(vista)[1]) if c else []) + detras + ["format=yuvj420p"]), "-q:v", "3", "-update", "1"])
            _podar(os.path.dirname(destino), destino)
    return {"ruta": rel}


# --- un fotograma: para ajustar en pausa y para medir -----------------------------------------------------------------

def _entrada_en(ruta, t):
    """Argumentos para leer de `ruta` el fotograma que se ve en `t` (el último que empieza en `t` o antes). `t` None: una imagen."""
    return ["-i", ruta] if t is None else ["-ss", f"{max(t - 0.035, 0):.3f}", "-i", ruta]


def fotograma(ruta, t=None):
    """El fotograma de `ruta` en `t` s (o la imagen, sin `t`) como «data:image/jpeg;base64,…», sin corregir. Va en la
    respuesta y no como fichero porque la página tiene que leer sus píxeles."""
    vf = (f"scale='min({FOTOGRAMA_LADO},iw)':'min({FOTOGRAMA_LADO},ih)':force_original_aspect_ratio=decrease"
          + (":in_color_matrix=bt709:in_range=tv" if t is not None else "")
          + ",format=gbrp,scale=out_color_matrix=bt601:out_range=pc,format=yuvj444p")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", *_entrada_en(ruta, t), "-frames:v", "1", "-an",
                        "-vf", vf, "-q:v", "2", "-f", "mjpeg", "-"], capture_output=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("no se pudo leer el fotograma")
    return "data:image/jpeg;base64," + base64.b64encode(r.stdout).decode()


def pixeles(ruta, a=None, b=None, n=5):
    """Los píxeles [(r, g, b)] de 0 a 1, en pequeño, de `n` fotogramas repartidos entre `a` y `b` s de un vídeo (o de una
    imagen, sin `a`): lo que miden el balance automático y el igualado."""
    res = []
    for t in [None] if a is None else [a + (b - a) * (i + 0.5) / n for i in range(n)]:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", *_entrada_en(ruta, t), "-frames:v", "1", "-an", "-vf",
                            "scale=64:36:flags=area" + (":in_color_matrix=bt709:in_range=tv" if t is not None else "") + ",format=rgb24",
                            "-f", "rawvideo", "-"], capture_output=True, stdin=subprocess.DEVNULL)
        p = r.stdout
        res += [(p[i] / 255, p[i + 1] / 255, p[i + 2] / 255) for i in range(0, len(p) - 2, 3)]
    if not res:
        raise RuntimeError("no se pudo leer la imagen")
    return res
