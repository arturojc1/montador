"""Banco de pruebas de fluidez: genera un proyecto de prueba (un «montaje paralelo») con un segmento de ~60 s por nivel
de carga, para medir en la Línea de tiempo si los efectos y la interfaz cargada limitan la reproducción fluida.
Diseño: docs/superpowers/specs/2026-12-21-banco-de-fluidez-design.md.

`crear(desde, destino, niveles, proxies)` escribe un proyecto nuevo en `destino` a partir de una COPIA del proyecto real
(`desde`, que solo se lee). El material y la música son los mismos en todos los niveles, para que la comparación sea justa:

  N0  línea base: cortes normales (2–3 compases, de 3 a 6 s), sin efectos
  N1  solo fundidos de imagen (entrada y salida de 0,5 s en todos los clips)
  N2  solo zoom (8 %, alternando acercar y alejar)
  N3  solo sonido ambiente
  N4  todo a la vez (fundidos + zoom + ambiente)
  N5  N4 con cortes densos: clips de 1 compás de 2 pulsos (~1 s, el peor caso de cruces por minuto)
  N6  N5 con la interfaz cargada (la marca `interfaz_cargada` del segmento; la aplica la página, banco.js)
  N7  N0 con el color corregido en todos los clips (suena y se ve desde las copias corregidas)
  N8  N5 con todo corregido en todos los clips: color, viñeta, grano, sonido, estabilizar y ojo de pez
  N9  N5 con un texto distinto en cada clip y subtítulos que cambian dos veces por clip (los pone la página, banco.js)
  N10 clips de ~1 s con zoom, ambiente, color y un fundido encadenado en cada corte (horneado en la copia corregida)
  F0  fotos sin efecto (como hoy)
  F1  fotos con zoom y fundidos explícitos
  F2  fotos con zoom y encadenadas (las dos fotos a la vez en pantalla)

Los campos de efecto (sonido, zoom, fundidos de imagen) solo se escriben si `elecciones` los tiene (rama `efectos`); si no,
los niveles con efectos salen sin ellos y se avisa. Cada nivel es un segmento con el id del nivel: la página (banco.js)
los reconoce así.

Los medios (proxies, audio, hojas, vistas) se enlazan con enlace duro o, si no se puede (otro sistema de ficheros), se
copian: el servidor del estudio y el de medios de la app rechazan los enlaces simbólicos que salen de la carpeta del
proyecto. Nada se escribe en el origen.
"""
import datetime
import json
import os
import shutil

from . import catalogo, elecciones, fotos as mod_fotos, musica, proyecto

NIVELES = ("N0", "N1", "N2", "N3", "N4", "N5", "N6", "N7", "N8", "N9", "N10", "F0", "F1", "F2")
DESCRIPCION = {
    "N0": "línea base: cortes de 3 a 6 s, sin efectos",
    "N1": "solo fundidos de imagen (0,5 s)",
    "N2": "solo zoom (8 %, alterna acercar y alejar)",
    "N3": "solo sonido ambiente",
    "N4": "todos los efectos a la vez",
    "N5": "todos los efectos con cortes de ~1 s",
    "N6": "como N5 con la interfaz cargada",
    "N7": "color corregido en todos los clips",
    "N8": "como N5 con color, grano, sonido y estabilizado",
    "N9": "como N5 con texto en todos los clips y subtítulos",
    "F0": "fotos sin efecto (como hoy)",
    "N10": "cortes de ~1 s con color y encadenados",
    "F1": "fotos con zoom y fundidos",
    "F2": "fotos con zoom y encadenadas",
}
EFECTOS_DEL_NIVEL = {"N1": ("fundido",), "N2": ("zoom",), "N3": ("ambiente",),
                     "N4": ("fundido", "zoom", "ambiente"), "N5": ("fundido", "zoom", "ambiente"),
                     "N6": ("fundido", "zoom", "ambiente"), "N7": ("color",),
                     "N8": ("fundido", "zoom", "ambiente", "color", "audio", "optica"),
                     "N9": ("fundido", "zoom", "ambiente", "texto"), "N10": ("zoom", "ambiente", "color", "encadenado"),
                     "F1": ("fundido", "zoom"), "F2": ("zoom", "encadenado")}
DENSOS = ("N5", "N6", "N8", "N9", "N10")          # los niveles de cortes de ~1 s
PROXIES = ("normal", "240", "540")   # 540 es otro nombre de «normal» (los proxies de proxies/); 240 añade los ligeros
DURACION_S = 60.0
INICIO_S = 20.0                   # el tramo empieza en el compás más cercano a este instante de la canción
SUFIJO_COMPAS_2 = " [banco compás 2]"
COMPASES_N0 = (2, 3, 2, 2, 3)     # compases de 4 pulsos por clip (3 a 6 s a 100–120 bpm), en ciclo
CPF_FOTOS = 2                     # compases por foto
FUNDIDO_IMG_S = 0.5
ZOOM_PCT = 8
COLORES = ({"look": "cine", "contraste": 10}, {"exposicion": 0.3, "temperatura": 20, "curva": [[0, 0], [0.3, 0.25], [1, 1]]},
           {"look": "pelicula", "saturacion": 10, "ruedas": {"sombras": [0.1, -0.1, 0]}})
HUECO_S = 0.5                     # separación entre dos tomas del mismo clip
MARGEN_S = 0.5                    # lo que se deja libre al principio y al final de cada clip
MIN_FOTOS = 6


def _s(x):
    return f"{x:.1f}".replace(".", ",") + " s"


# --- lo que hay de la rama de efectos ------------------------------------------------------------------------------

def efectos_disponibles():
    """Qué efectos existen ya en `elecciones` (los campos de trozo y de foto de la rama `efectos`)."""
    op = getattr(elecciones, "OPCIONALES", ())
    return {"fundido": "fundido_img_entrada_s" in op and "fundido_img_salida_s" in op,
            "zoom": "zoom" in op and "zoom_pct" in op,
            "ambiente": "sonido" in op, "color": "color" in op, "audio": "audio" in op, "optica": "optica" in op, "texto": "titulo" in op,
            "encadenado": "encadenado_s" in op,
            "fotos": hasattr(elecciones, "IMAGEN")}


def _campos_del_clip(efectos, i):
    """Los campos de efecto del clip nº `i` para los efectos `efectos` (los que ya existen)."""
    c = {}
    if "fundido" in efectos:
        c.update(fundido_img_entrada_s=FUNDIDO_IMG_S, fundido_img_salida_s=FUNDIDO_IMG_S)
    if "zoom" in efectos:
        c.update(zoom="acercar" if i % 2 == 0 else "alejar", zoom_pct=ZOOM_PCT)
    if "ambiente" in efectos:
        c["sonido"] = "ambiente"
    if "color" in efectos:
        c["color"] = COLORES[i % len(COLORES)]
    if "optica" in efectos:
        c["optica"] = {"estabilizar": 40, "lente": 30}
        c["color"] = dict(c.get("color") or {}, vineta=30, grano=40)       # el grano es lo que más pesa en la copia
    if "texto" in efectos:
        c["titulo"] = {"texto": f"Clip número {i + 1}\nBanco de fluidez", "estilo": ("grande", "rotulo", "cine")[i % 3]}
    if "encadenado" in efectos and i:                 # el primero no tiene con quién
        c["encadenado_s"] = FUNDIDO_IMG_S
    if "audio" in efectos:
        c["audio"] = {"graves_hz": 80, "ruido": 30, "compresor": 30}
    return c


# --- ficheros ------------------------------------------------------------------------------------------------------

def _enlazar(origen, destino):
    """Enlace duro (o copia si no se puede) de `origen` en `destino`; crea la carpeta. No toca el origen."""
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    if os.path.lexists(destino):
        return
    try:
        os.link(origen, destino)
    except OSError:
        shutil.copy2(origen, destino)


def _enlazar_si_existe(d_origen, d_destino, rel):
    a = os.path.join(d_origen, rel)
    if os.path.isfile(a):
        _enlazar(a, os.path.join(d_destino, rel))
        return True
    return False


def _proxy_rel(d, e):
    """Ruta del proxy (relativa al proyecto) de la entrada si existe en disco; si no, None."""
    rel = e.get("proxy") or (f"proxies/{e['id']}.mp4" if e.get("id") else None)
    return rel if rel and os.path.isfile(os.path.join(d, rel)) else None


def _ligero_rel(proxy_rel):
    return os.path.join(".cache", "proxies-240", os.path.basename(proxy_rel))


# --- rejilla y reparto ---------------------------------------------------------------------------------------------

def _ventana(tramo, n):
    """(min, max) de lo que duran n compases seguidos del tramo (la rejilla no es regular)."""
    tc = int(tramo.get("tiempos_compas") or 4)
    p = tramo["pulsos"]
    ds = [p[tc * (k + n)] - p[tc * k] for k in range((len(p) - 1) // tc - n + 1)]
    return min(ds), max(ds)


def _largo_de(tramo, n):
    """Largo del rango de un trozo de n compases: lo bastante para que n compases quepan en cualquier sitio del tramo y
    menos de lo que hace falta para n + 1 (así `cuadrar` da n)."""
    mn, mx = _ventana(tramo, n)
    sig = _ventana(tramo, n + 1)[0]
    margen = 0.01
    return round(mx + margen, 3) if mx + 2 * margen < sig else round((mn + sig) / 2, 3)


def _compases_n0(total):
    """Los compases de cada clip de N0 (ciclo de 2 y 3) hasta llenar `total` compases justos."""
    res, resto, k = [], total, 0
    while resto > 0:
        n = COMPASES_N0[k % len(COMPASES_N0)]
        k += 1
        if resto - n == 1:
            n = n - 1 if n > 2 else n + 1
        n = min(n, resto)
        res.append(n)
        resto -= n
    return res


def _asignar(videos, largos):
    """Un rango [entrada, salida] por largo: reparte los vídeos (por fecha) de forma pareja y, si un vídeo vuelve a tocar,
    usa el siguiente hueco sin solapar. ValueError si no hay material para tantos."""
    cursor = {e["id"]: MARGEN_S for e in videos}
    res = []
    nv = len(videos)
    for i, largo in enumerate(largos):
        pos = int(i * nv / len(largos)) if len(largos) <= nv else i % nv
        for paso in range(nv):
            e = videos[(pos + paso) % nv]
            ent = cursor[e["id"]]
            if ent + largo + MARGEN_S <= e["duracion_s"]:
                cursor[e["id"]] = ent + largo + HUECO_S
                res.append((e, round(ent, 3), round(ent + largo, 3)))
                break
        else:
            raise ValueError(f"no hay material suficiente: faltan clips con proxy para {len(largos)} tomas de "
                             f"{_s(largo)} (hay {nv} vídeos con proxy)")
    return res


def _trozo(e, ent, sal, idx, extra):
    return dict({"archivo": elecciones.clave(e, idx), "entrada_s": ent, "salida_s": sal, "estado": "elegido",
                 "ancla": None, "voz": False, "origen": "añadido"}, **extra)


# --- el generador --------------------------------------------------------------------------------------------------

def _elegir_cancion(p, canciones):
    """La canción del banco: la del primer segmento de clips del proyecto si existe y dura lo bastante; si no, la
    primera que dure lo bastante."""
    largas = [c for c in canciones if (c.get("duracion_s") or 0) >= INICIO_S + DURACION_S + 10]
    if not largas:
        raise ValueError(f"ninguna canción de musica.json dura {_s(INICIO_S + DURACION_S + 10)} (hace falta música "
                         "para un tramo de 60 s)")
    for s in p.get("segmentos", ()):
        if s.get("tipo") == "clips" and s.get("cancion"):
            try:
                c = musica.buscar(canciones, s["cancion"])
            except ValueError:
                continue
            if c in largas:
                return c
    return largas[0]


def _tramo_base(cancion):
    """(inicio_s, fin_s) de un tramo de ~60 s en compases de la canción, que empieza cerca de INICIO_S."""
    bars = musica.compases(cancion)
    k0 = min(range(len(bars)), key=lambda k: abs(bars[k] - INICIO_S))
    k1 = min((k for k in range(k0 + 1, len(bars))), key=lambda k: abs(bars[k] - bars[k0] - DURACION_S), default=None)
    if k1 is None:
        raise ValueError(f"«{cancion['cancion']}»: la rejilla no tiene compases suficientes para un tramo de 60 s")
    return bars[k0], bars[k1]


def _variante_compas_2(cancion):
    """La canción con compás de 2 pulsos (mismo audio y pulsos): sus compases miden ~1 s y permiten los clips de 1 s."""
    c = dict(cancion)
    c["cancion"] = cancion["cancion"] + SUFIJO_COMPAS_2
    c["tiempos_compas"] = 2
    if c.get("compas_s"):
        c["compas_s"] = round(c["compas_s"] / 2, 4)
    return c


def crear(desde, destino, niveles=None, proxies="normal", avisar=print):
    """Genera el banco en `destino` desde la copia de proyecto `desde` (solo se lee). Devuelve
    {destino, niveles: {nivel: {...}}, avisos, calidad, comprobacion}. ValueError (o FileNotFoundError, FileExistsError)
    si no se puede, sin dejar nada escrito en `destino`."""
    niveles = list(NIVELES if niveles is None else niveles)
    malos = [n for n in niveles if n not in NIVELES]
    if malos:
        raise ValueError(f"nivel desconocido: {', '.join(malos)} (los hay {', '.join(NIVELES)})")
    niveles = [n for n in NIVELES if n in niveles]
    if not niveles:
        raise ValueError("no hay ningún nivel que generar")
    if proxies not in PROXIES:
        raise ValueError(f"--proxies debe ser uno de {', '.join(PROXIES)}")
    desde = os.path.abspath(os.path.expanduser(desde))
    destino = os.path.abspath(os.path.expanduser(destino))
    if not os.path.isfile(os.path.join(desde, "proyecto.json")):
        raise FileNotFoundError(f"no hay proyecto.json en {desde}")
    real_o, real_d = os.path.realpath(desde), os.path.realpath(destino)
    if real_d == real_o or real_d.startswith(real_o + os.sep) or real_o.startswith(real_d + os.sep):
        raise ValueError("el destino no puede estar dentro del origen ni contenerlo: el banco no escribe en la copia "
                         f"de origen ({desde})")
    if os.path.exists(os.path.join(destino, "proyecto.json")):
        raise FileExistsError(f"ya existe un proyecto en {destino}: no lo piso")

    p0 = proyecto.cargar(desde)
    entradas = catalogo.cargar(desde)
    canciones = musica.cargar(desde)
    idx = elecciones.indice(entradas)
    videos = sorted((e for e in entradas if e.get("tipo") == "video" and (e.get("duracion_s") or 0) > 0
                     and _proxy_rel(desde, e)), key=lambda e: (e.get("fecha") or "", e.get("archivo") or ""))
    if any(n.startswith("N") for n in niveles) and not videos:
        raise ValueError("el origen no tiene vídeos con proxy: no hay material suficiente para el banco")
    base = _elegir_cancion(p0, canciones)
    t_ini, t_fin = _tramo_base(base)
    var = _variante_compas_2(base) if any(n in DENSOS for n in niveles) else None
    avisos, resumen = [], {}
    disp = efectos_disponibles()

    # --- los trozos de cada nivel (todo se calcula antes de escribir nada)
    tramo4 = musica.tramo(base, t_ini, t_fin)
    n_c4 = (len(tramo4["pulsos"]) - 1) // 4
    rangos_n0 = _asignar(videos, [_largo_de(tramo4, n) for n in _compases_n0(n_c4)]) if any(
        n.startswith("N") and n not in DENSOS for n in niveles) else []
    rangos_denso = []
    if var is not None:
        tramo2 = musica.tramo(var, t_ini, t_fin)
        n_c2 = (len(tramo2["pulsos"]) - 1) // 2
        rangos_denso = _asignar(videos, [_largo_de(tramo2, 1)] * n_c2)
    # las fotos llenan el tramo a CPF_FOTOS compases cada una y la última llega hasta el final: se deja a esa lo que
    # pide el plan de fotos (al menos AVISO_FINAL_S[0] s) para que no salga el aviso de «foto final muy corta»
    compas_medio = (tramo4["pulsos"][-1] - tramo4["pulsos"][0]) / n_c4
    ultima = -(-(mod_fotos.AVISO_FINAL_S[0] + 0.1) // compas_medio)
    n_fotos = max(2, int((n_c4 - ultima) // CPF_FOTOS + 1))
    nombres_fotos = _fotos_del_banco(desde, entradas, idx, n_fotos) if any(n.startswith("F") for n in niveles) else []

    estudio = {}
    for nivel in niveles:
        efs = EFECTOS_DEL_NIVEL.get(nivel, ())
        # las fotos llevan sus efectos en «efectos» del fichero de fotos: hace falta además que `elecciones` los acepte
        aplicados = [e for e in efs if disp[e] and (nivel not in ("F1", "F2") or disp["fotos"])]
        pendientes = [e for e in efs if e not in aplicados]
        resumen[nivel] = {"descripcion": DESCRIPCION[nivel], "efectos": list(efs), "efectos_aplicados": aplicados,
                          "efectos_pendientes": pendientes, "interfaz_cargada": nivel == "N6"}
        if pendientes:
            avisos.append(f"{nivel}: efectos pendientes de la rama efectos ({', '.join(pendientes)}): "
                          "el nivel se genera sin ellos")
        if nivel.startswith("F"):
            datos = {"segmento": nivel, "fotos": list(nombres_fotos), "final": nombres_fotos[-1],
                     "compases_por_foto": CPF_FOTOS}
            if aplicados:
                datos["efectos"] = {f: dict(_campos_del_clip(aplicados, i)) for i, f in enumerate(nombres_fotos)}
                for v in datos["efectos"].values():
                    v.pop("sonido", None)
            estudio[nivel] = datos
        else:
            rangos = rangos_denso if nivel in DENSOS else rangos_n0
            estudio[nivel] = {"segmento": nivel, "trozos": [
                _trozo(e, a, b, idx, _campos_del_clip(aplicados, i)) for i, (e, a, b) in enumerate(rangos)]}
    if any(a.endswith("el nivel se genera sin ellos") for a in avisos):
        avisos.insert(0, "niveles con efectos pendientes de la rama efectos: se generan sin los campos que aún no "
                         "existen (la línea base y la densidad de cortes ya valen)")

    # --- escribir
    os.makedirs(destino, exist_ok=True)
    try:
        _escribir(desde, destino, p0, entradas, canciones, base, var, t_ini, t_fin, niveles, estudio, resumen,
                  videos, idx, proxies, avisos)
    except BaseException:
        if not os.listdir(destino):
            os.rmdir(destino)
        raise
    comprobacion = comprobar(destino)
    for a in avisos:
        avisar(f"AVISO: {a}")
    avisar(f"Banco de fluidez en {destino} ({len(niveles)} niveles, «{base['cancion']}», tramo "
           f"{t_ini:.2f}–{t_fin:.2f} s):")
    for nivel in niveles:
        c = comprobacion[nivel]
        if "n_fotos" in c:
            detalle = f"{c['n_fotos']} fotos"
        else:
            detalle = (f"{c['n_tomas']} tomas de {c['dur_min_s']:.2f} a {c['dur_max_s']:.2f} s "
                       f"(media {c['dur_media_s']:.2f} s)")
        extra = f"; {'; '.join(c['avisos'])}" if c["avisos"] else ""
        avisar(f"  {nivel}: {resumen[nivel]['descripcion']}: {c['duracion_s']:.1f} s, {detalle}{extra}")
    return {"destino": destino, "niveles": resumen, "avisos": avisos, "comprobacion": comprobacion,
            "calidad": "ligera" if proxies == "240" else "normal"}


def _fotos_del_banco(desde, entradas, idx, n):
    """Hasta `n` fotos para F0/F1 (por fecha): primero las que ya tienen vista grande (vistas/<id>.jpg) y, si no bastan,
    otras repartidas por todo el material. ValueError si hay menos de MIN_FOTOS."""
    todas = sorted((e for e in entradas if e.get("tipo") == "foto"), key=lambda e: (e.get("fecha") or "", e["archivo"]))
    if len(todas) < MIN_FOTOS:
        raise ValueError(f"el origen solo tiene {len(todas)} fotos: el banco necesita al menos {MIN_FOTOS} (niveles F)")
    con = [e for e in todas if e.get("id") and os.path.isfile(os.path.join(desde, "vistas", e["id"] + ".jpg"))]
    elegidas = _equidistantes(con, n)
    if len(elegidas) < n:
        resto = [e for e in todas if e not in elegidas]
        elegidas += _equidistantes(resto, n - len(elegidas))
    elegidas.sort(key=lambda e: (e.get("fecha") or "", e["archivo"]))
    return [elecciones.clave(e, idx) for e in elegidas]


def _equidistantes(lista, n):
    """`n` elementos repartidos por `lista` (todos si hay menos)."""
    if len(lista) <= n:
        return list(lista)
    return [lista[int(i * len(lista) / n)] for i in range(n)]


def _escribir(desde, destino, p0, entradas, canciones, base, var, t_ini, t_fin, niveles, estudio, resumen, videos, idx,
              proxies, avisos):
    # proyecto.json
    dias = sorted({e["dia"] for e in entradas if e.get("dia") is not None})
    segmentos = []
    for nivel in niveles:
        r = resumen[nivel]
        cancion = var["cancion"] if nivel in DENSOS else base["cancion"]
        segmentos.append({"id": nivel, "tipo": "fotos" if nivel.startswith("F") else "clips",
                          "titulo": f"{nivel} · {r['descripcion']}", "dias": dias, "cancion": cancion,
                          "duracion_s": DURACION_S, "excluidos": [],
                          "banco": {"descripcion": r["descripcion"], "efectos": r["efectos"],
                                    "efectos_aplicados": r["efectos_aplicados"],
                                    "interfaz_cargada": r["interfaz_cargada"]}})
    p = {k: p0[k] for k in ("carpetas", "carpetas_musica", "idioma", "corte_dia", "desfases", "transicion",
                            "titulo_inicial", "rotulo_final") if k in p0}
    p.update(titulo=f"Banco de fluidez · {p0.get('titulo', '')}".rstrip(" ·"), banco=True, segmentos=segmentos)
    proyecto.guardar(destino, p)
    # catálogo, frases, música
    catalogo.guardar(destino, entradas)
    if os.path.isfile(os.path.join(desde, "frases.json")):
        shutil.copyfile(os.path.join(desde, "frases.json"), os.path.join(destino, "frases.json"))
    musica.guardar(destino, [base] + ([var] if var else []))
    elecciones.guardar_musica_estudio(destino, {"segmentos": {
        n: {"cancion": var["cancion"] if n in DENSOS else base["cancion"],
            "tramo": {"inicio_s": round(t_ini, 4), "fin_s": round(t_fin, 4)}, "auto": False} for n in niveles}})
    for nivel in niveles:
        elecciones._escribir_json(os.path.join(destino, elecciones.ruta_rel(nivel)), estudio[nivel])
    # medios: solo lo que usan los niveles pedidos
    usados = set()
    for nivel in niveles:
        for t in estudio[nivel].get("trozos", ()):
            usados.add(t["archivo"])
    for e in videos:
        if elecciones.clave(e, idx) in usados:
            rel = _proxy_rel(desde, e)
            _enlazar_si_existe(desde, destino, rel)
            if proxies == "240":
                _enlazar_si_existe(desde, destino, _ligero_rel(rel))
    if proxies == "240" and usados and not any(
            os.path.isfile(os.path.join(destino, _ligero_rel(_proxy_rel(desde, e)))) for e in videos
            if elecciones.clave(e, idx) in usados):
        avisos.append("--proxies 240: el origen no tiene proxies ligeros (.cache/proxies-240): la calidad «ligera» "
                      "usará los normales")
    for c in [base] + ([var] if var else []):
        a = c.get("audio")
        if isinstance(a, str) and a.startswith("audio/"):
            _enlazar_si_existe(desde, destino, a)
            _enlazar_si_existe(desde, destino, os.path.splitext(a)[0] + ".picos")
    hojas = os.path.join(desde, "hojas")
    if os.path.isdir(hojas):
        for f in sorted(os.listdir(hojas)):
            if os.path.isfile(os.path.join(hojas, f)):
                _enlazar(os.path.join(hojas, f), os.path.join(destino, "hojas", f))
    for nivel in niveles:
        for foto in estudio[nivel].get("fotos", ()):
            e = idx.get(foto) or {}
            if e.get("id"):
                for rel in (f"vistas/{e['id']}.jpg", f"vistas/mini/{e['id']}.jpg"):
                    _enlazar_si_existe(desde, destino, rel)


def comprobar(d):
    """Compone cada nivel del banco `d` y resume lo que sale: {nivel: {duracion_s, n_tomas, dur_min_s, dur_max_s,
    dur_media_s, falta_s, sobra_s, avisos}} (o n_fotos en los de fotos). Un nivel que no se puede montar lleva
    `error`."""
    p = proyecto.cargar(d)
    entradas = catalogo.cargar(d)
    res = {}
    for s in p.get("segmentos", ()):
        sid = s["id"]
        try:
            tramo = elecciones.tramo_del_segmento(d, sid, p=p)
            dur = round(tramo["fin_s"] - tramo["inicio_s"], 3)
            if s.get("tipo") == "fotos":
                pl = mod_fotos.plan(elecciones.cargar_estudio(d, sid), tramo, entradas, sid)
                res[sid] = {"duracion_s": dur, "n_fotos": len(pl["fotos"]), "falta_s": 0.0, "sobra_s": 0.0,
                            "avisos": pl["avisos"]}
                continue
            r = elecciones.componer(elecciones.cargar(d, sid), tramo, entradas, [])
            ds = [t["salida_s"] - t["entrada_s"] for t in r["tomas"]]
            res[sid] = {"duracion_s": dur, "n_tomas": len(ds), "dur_min_s": min(ds), "dur_max_s": max(ds),
                        "dur_media_s": sum(ds) / len(ds), "falta_s": r["falta_s"], "sobra_s": r["sobra_s"],
                        "avisos": [a for a in r["avisos"] if not a.startswith("salto dentro del mismo vídeo")]}
        except (ValueError, OSError) as x:
            res[sid] = {"error": str(x), "duracion_s": 0.0, "avisos": [str(x)]}
    return res
