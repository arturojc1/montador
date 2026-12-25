"""Montaje: EDL de cada segmento, render de los segmentos (con huella para no rehacerlos), unión con la transición,
versión en baja (`montar`) y, solo con confirmación, la final en Montajes/ (`final`).

- `montar(d)` escribe edl/<id>.json, renderiza cada segmento a 540p en previas/segmentos/<id>_540.mp4 (solo si
  cambió su huella: EDL, tramo, parámetros del render y tamaño/mtime de las fuentes), su hoja en previas/<id>.jpg
  y une todo en previas/«<título> vN (baja).mp4», con N el siguiente libre en previas/. Nunca escribe en Montajes.
- `final(d, confirmado=True)` es lo único que escribe en Montajes/<título>/: el 1080p, la previsualización a 540p,
  la versión de móvil y el .mlt de la versión siguiente libre, sin pisar nada (temporales «….en_curso.…» en la
  misma carpeta y movimiento exclusivo). Antes de escribir las demás salidas comprueba que el pico real del
  1080p no pase de −1 dBTP.

Memoria acotada: cada segmento se renderiza ya con su transición (fundido a negro y negro en silencio al final), el
techo de tasa y las etiquetas de color de su alto, y la unión de los fragmentos es `concat -c:v copy`; dentro de un
segmento, cada toma se renderiza aparte (render.video_por_piezas). El pico no depende del número de
segmentos ni de la duración.

Un segmento `clips` cuya composición no cuadra con el tramo (falta o sobra material) o tiene errores no se
renderiza: se para con un mensaje que lo nombra y se corrige en el estudio.
"""
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time

from . import a_medida, catalogo, color, elecciones, encuadre, fotos, mezcla, mlt, musica, narracion, proyecto, render, revelado, subtitulos, velocidad
from .render import FPS

PICO_MAX_DB = -1.0
TARJETA_S = 3.0                 # titulo_inicial / rotulo_final
FUNDIDO_TARJETA_S = 0.5
FUENTES_TARJETA = ("/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
PREVIA = (960, 540, ["-c:v", "libx264", "-crf", "26", "-preset", "medium"], 192)
# Móvil: 720p a unos 3,5 Mbps en total (vídeo con techo de 3,6 Mbps + AAC 160k)
MOVIL = (1280, 720, ["-c:v", "libx264", "-preset", "slow", "-b:v", "3300k", "-maxrate", "3600k",
                     "-bufsize", "7200k", "-profile:v", "high", "-level", "4.0"], 160)


class SinConfirmar(ValueError):
    """`final` sin confirmación explícita."""


class EspacioInsuficiente(ValueError):
    """No hay disco libre para el render."""


# Perfiles de exportación: alto y techo de tasa (maxrate/bufsize/profile/level) del máster.
PERFILES = {"4k": {"alto": 2160, "techo": render.TECHO[2160]},
            "1080": {"alto": 1080, "techo": render.TECHO[1080]},
            # solo el sonido, en un .m4a: sale de los segmentos de la versión en baja (suenan igual), que suelen estar ya hechos
            "sonido": {"alto": 540, "techo": render.TECHO[540]}}
TEXTO_PERFILES = "4k, 1080 o sonido"
NOMBRES_PERFIL = {"4k": "4K", "1080": "1080p", "sonido": "del sonido"}
FADE_BORDE_S = 0.3                # fundido de sonido en los bordes de un tramo
COLOR_BT709 = render.COLOR_BT709
EXTRAS = ("copia1080", "capitulos", "miniaturas", "movil", "previa", "mlt", "subtitulos")
ORDEN_EXTRAS = ("copia1080", "previa", "movil", "mlt", "capitulos", "subtitulos", "miniaturas")    # el orden en que se hacen
EXTRAS_SONIDO = ("capitulos", "subtitulos")      # los que no necesitan la imagen
EXTRAS_HOY = ("previa", "movil", "mlt")
EXTRAS_4K = ("copia1080", "capitulos", "miniaturas")
# El volumen de la final (LUFS): None lo deja como sale de la mezcla. YouTube baja lo que pasa de −14 y no sube lo que no llega;
# −23 es el de las televisiones europeas.
BITS = (8, 10)
FORMATOS = tuple(render.FORMATOS)
SIN_FORMATO = ("mlt",)                     # los extras que solo se hacen en horizontal: el proyecto de Shotcut es de 16:9
VOLUMENES = {"normal": None, "youtube": -14.0, "tv": -23.0}
MB_POR_S = {540: 2, 1080: 8, 2160: 30}      # disco estimado por segundo de vídeo y alto (con intermedias)


def comprobar_espacio(rutas_dirs, dur_s, alto):
    """Lanza EspacioInsuficiente si en alguno de los directorios queda menos de 1,5× el espacio estimado."""
    if alto not in MB_POR_S:
        raise ValueError(f"alto no válido: {alto} (vale {' o '.join(map(str, MB_POR_S))})")
    necesario = dur_s * MB_POR_S[alto] * 1e6 * 1.5
    for dir_ in rutas_dirs:
        existente = os.path.abspath(dir_)
        while not os.path.exists(existente) and os.path.dirname(existente) != existente:
            existente = os.path.dirname(existente)       # el directorio aún no existe: mide su ancestro
        libre = shutil.disk_usage(existente).free
        if libre < necesario:
            gb = lambda b: f"{b / 1e9:.1f}".replace(".", ",")
            raise EspacioInsuficiente(f"Hacen falta unos {gb(necesario)} GB libres en {dir_} y hay {gb(libre)} GB.")


def _s(x):
    return f"{x:.1f}".replace(".", ",") + " s"


def _escribir_si_cambia(ruta, datos):
    """JSON atómico; no toca el fichero si el contenido es el mismo."""
    texto = json.dumps(datos, ensure_ascii=False, indent=1, allow_nan=False) + "\n"
    try:
        with open(ruta, encoding="utf-8") as f:
            if f.read() == texto:
                return
    except FileNotFoundError:
        pass
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".edl.", suffix=".tmp", dir=os.path.dirname(ruta))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
        os.replace(tmp, ruta)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# --- EDL de cada segmento -------------------------------------------------------------------------------------------

def _resumen_tramo(t):
    return {**{k: t.get(k) for k in ("cancion", "archivo", "ruta", "inicio_s", "fin_s", "bpm", "tiempos_compas")}, **({"puntos": t["puntos"]} if t.get("puntos") else {})}


def _ruta_narracion(d, x):
    """Le pone a la voz en off de una toma o de una foto la ruta de su grabación."""
    if x.get("narracion"):
        try:
            x["narracion"] = dict(x["narracion"], ruta=narracion.ruta(d, x["narracion"]["archivo"]))
        except ValueError as error:
            raise ValueError(f"{x['archivo']}: {error}") from None


def _edl_clips(d, seg, entradas):
    sid = seg["id"]
    r = elecciones.componer_segmento(d, sid)
    if r["falta_s"] > 0 or r["sobra_s"] > 0:
        partes = []
        if r["falta_s"] > 0:
            partes.append(f"falta {_s(r['falta_s'])} de material")
        if r["sobra_s"] > 0:
            partes.append(f"sobra {_s(r['sobra_s'])} de material")
        raise ValueError(" y ".join(partes) + " frente al tramo de música; ajústalo en el estudio")
    tramo = elecciones.tramo_del_segmento(d, sid)
    idx = elecciones.indice(entradas)
    tomas = []
    for t in r["tomas"]:
        e = idx.get(t["archivo"])
        if e is None:
            raise ValueError(f"{t['archivo']} no está en el catálogo")
        toma = dict(t, ruta=e.get("ruta"))
        for k in ("corregir_luz", "realce_cara"):
            if e.get(k):
                toma[k] = e[k]
        if rev := revelado.con_lut(d, e.get("revelado")):
            toma["revelado"] = rev
        if not toma["ruta"] or not os.path.isfile(toma["ruta"]):
            raise ValueError(f"no encuentro el vídeo {toma['ruta'] or t['archivo']}")
        if toma.get("recuadro"):
            dentro = idx.get(toma["recuadro"]["archivo"]) or {}
            if not dentro.get("ruta") or not os.path.isfile(dentro["ruta"]):
                raise ValueError(f"{t['archivo']}: no encuentro lo que va en su recuadro, {dentro.get('ruta') or toma['recuadro']['archivo']}")
            toma["recuadro"] = dict(toma["recuadro"], ruta=dentro["ruta"], tipo=dentro.get("tipo"), duracion_s=dentro.get("duracion_s"),
                                    **({"revelado": rev} if (rev := revelado.con_lut(d, dentro.get("revelado"))) else {}))
        _ruta_narracion(d, toma)
        tomas.append(toma)
    return tramo, {"tomas": tomas, "avisos": r["avisos"], "apertura_s": r.get("apertura_s", 0.0)}


def _edl_fotos(d, seg, entradas):
    sid = seg["id"]
    eleccion = elecciones.cargar_estudio(d, sid)
    if eleccion is None:
        raise ValueError(f"no hay estudio/{sid}.json (falta montador proponer)")
    if "fotos" not in eleccion:
        raise ValueError(f"estudio/{sid}.json no es de un segmento de fotos")
    tramo = elecciones.tramo_del_segmento(d, sid)
    pl = fotos.plan(eleccion, tramo, entradas, f"segmento «{sid}»")
    for f in pl["fotos"]:
        if not f["ruta"] or not os.path.isfile(f["ruta"]):
            raise ValueError(f"no encuentro la foto {f['ruta'] or f['archivo']}")
        _ruta_narracion(d, f)
    return tramo, pl


def preparar(d, p=None, solo=None):
    """[{seg, tramo, edl}] de todos los segmentos (o solo los de la lista `solo`), en orden, con edl/<id>.json
    escrito. Comprueba todos antes de renderizar nada: ValueError con un renglón por segmento que no se puede
    montar (con `solo`: «El segmento «X» no se puede montar: motivo»)."""
    p = proyecto.cargar(d) if p is None else p
    entradas = catalogo.cargar(d)
    res, errores = [], []
    niveles, bandas = mezcla.limpia(p.get("mezcla")), p.get("bandas") if mezcla.banda_valida(p.get("bandas")) else None
    segmentos = p.get("segmentos") or []
    if not segmentos:
        raise ValueError("proyecto.json no tiene segmentos")
    for seg in segmentos:
        sid = seg.get("id")
        if solo is not None and sid not in solo:
            continue
        nombre = f"«{sid}»" + (f" ({seg['titulo']})" if seg.get("titulo") else "")
        try:
            elecciones.validar_id(sid)
            if seg.get("tipo") == "clips":
                tramo, edl = _edl_clips(d, seg, entradas)
                if p.get("subtitulos") is True:
                    for t in edl["tomas"]:
                        if (subs := subtitulos.de_toma(t)):
                            t["subtitulos"] = subs
            elif seg.get("tipo") == "fotos":
                tramo, edl = _edl_fotos(d, seg, entradas)
            else:
                raise ValueError(f"tipo de segmento desconocido: {seg.get('tipo')!r}")
            if tramo.get("a_medida") and os.path.isfile(tramo["a_medida"]["a_medida"]["ruta"]):
                a_medida.preparar(d, tramo["a_medida"])
            if not tramo.get("ruta") or not os.path.isfile(tramo["ruta"]):
                raise ValueError(f"no encuentro la canción «{tramo.get('cancion')}» ({tramo.get('ruta')})")
            for t in (*edl.get("tomas", ()), *edl.get("fotos", ())):
                if c := color.con_montaje(t.get("color"), p.get("color"), foto="fotos" in edl):
                    t["color"] = color.con_lut(d, c)
                if t.get("recuadro") and (c := color.tinte(p.get("color"))):
                    t["recuadro"] = {**t["recuadro"], "tinte": color.con_lut(d, c)}
                if bandas:
                    t["bandas"] = bandas
            if niveles:
                tramo = {**tramo, "mezcla": niveles}
        except (ValueError, RuntimeError) as e:
            msg = str(e)
            pref = f"segmento «{sid}»: "
            errores.append(f"segmento {nombre}: {msg[len(pref):] if msg.startswith(pref) else msg}")
            continue
        datos = {"segmento": sid, "tipo": seg["tipo"], "titulo": seg.get("titulo", ""),
                 "tramo": _resumen_tramo(tramo), **({"mezcla": niveles} if niveles else {}),
                 "frames": render.frames_total(tramo) + round((edl.get("apertura_s") or 0) * FPS), **edl}
        res.append({"seg": seg, "tramo": tramo, "edl": datos})
    if errores and solo is not None:
        raise ValueError("\n".join(f"El segmento {e[len('segmento '):].replace(': ', ' no se puede montar: ', 1)}"
                                   for e in errores))
    if errores:
        raise ValueError("no se puede montar (corrígelo en el estudio):\n  - " + "\n  - ".join(errores))
    for x in res:
        _escribir_si_cambia(os.path.join(d, "edl", f"{x['seg']['id']}.json"), x["edl"])
    return res


# --- render de segmentos con huella ----------------------------------------------------------------------------------

def _fuentes(x):
    rutas = [x["tramo"]["ruta"]]
    rutas += [c["ruta"] for c in x["edl"].get("tomas", [])]
    rutas += sorted({c["recuadro"]["ruta"] for c in x["edl"].get("tomas", []) if c.get("recuadro")})
    rutas += [f["ruta"] for f in x["edl"].get("fotos", []) if x["edl"]["tipo"] == "fotos"]
    rutas += sorted({r for k in ("tomas", "fotos") for t in x["edl"].get(k, []) for r in color.rutas_lut(t.get("color"))})
    revelados = [r for c in x["edl"].get("tomas", []) for r in (c.get("revelado"), (c.get("recuadro") or {}).get("revelado")) if r]
    rutas += sorted({r["lut_ruta"] for r in revelados if r.get("lut_ruta")})
    rutas += sorted({t["narracion"]["ruta"] for k in ("tomas", "fotos") for t in x["edl"].get(k, []) if t.get("narracion")})
    res = {}
    for r in rutas:
        st = os.stat(r)
        res[r] = [st.st_size, st.st_mtime_ns]
    return res


def _sin_comentarios(edl):
    """El edl sin los comentarios ni los marcadores de las tomas ni sus frases (no afectan al render: no deben invalidar la caché)."""
    e = {k: v for k, v in edl.items() if k != "avisos"}
    if isinstance(e.get("tomas"), list):
        e["tomas"] = [{k: v for k, v in t.items() if k not in ("comentario", "voz_frases", "marcadores")} for t in e["tomas"]]
    if isinstance(e.get("fotos"), list):
        e["fotos"] = [{k: v for k, v in f.items() if k != "marcadores"} if isinstance(f, dict) else f for f in e["fotos"]]
    if render.formato() == "horizontal":              # hacia dónde se corta en vertical no cambia nada aquí
        for k in ("tomas", "fotos"):
            if isinstance(e.get(k), list):
                e[k] = [_sin_vertical(t) for t in e[k]]
    return e


def _sin_vertical(t):
    if not (isinstance(t, dict) and "vertical" in (t.get("encuadre") or {})):
        return t
    enc = encuadre.apaisado(t["encuadre"])
    return {**{k: v for k, v in t.items() if k != "encuadre"}, **({"encuadre": enc} if enc else {})}


def huella(x, alto, hueco_f=0, ventana=None):
    """sha256 del EDL, el tramo (con sus pulsos), los parámetros del render y el tamaño/mtime de las fuentes.
    `hueco_f`: los fotogramas de transición horneada al final (0 = el último segmento o un corte): un segmento con
    otro fundido, o que deja de ser el último, es otro render. `ventana`: ver render_segmento."""
    datos = {"version": render.VERSION_RENDER, "alto": alto, "fps": FPS, "codificacion": render.codificacion(alto),
             "audio": render.AUDIO, "edl": _sin_comentarios(x["edl"]),
             "pulsos": x["tramo"].get("pulsos"), "fuentes": _fuentes(x),
             "zoom": fotos.ZOOM_POR_S if x["edl"]["tipo"] == "fotos" else None}
    if hueco_f:
        datos["transicion_f"] = hueco_f
    if any(t.get("encuadre") for t in [*datos["edl"].get("tomas", ()), *datos["edl"].get("fotos", ())]):
        datos["recorte"] = 2                              # 2: en posición par (ver encuadre.filtros)
    if any(velocidad.marca(t) for t in datos["edl"].get("tomas", ())):
        datos["lenta"] = 1                                # los fotogramas que faltan, inventados (fluida.py)
    if ventana:
        datos["ventana"] = list(ventana)
    if render.formato() != "horizontal":
        datos["formato"] = render.formato()
    # el techo de tasa, el perfil y el color van en el fragmento, no en la unión
    datos["techo"] = [render.techo(alto), render.COLOR_BT709]
    return hashlib.sha256(json.dumps(datos, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _hoja(video, destino, dur):
    """Hoja de contacto del segmento: 4×3 fotogramas repartidos."""
    n = 12
    tmp = render.temporal_junto(destino)
    try:
        render.ffmpeg(["-i", video, "-vf", f"fps={n / max(dur, 0.04):.6f},scale=320:180:flags=lanczos,"
                       f"tile=4x3", "-frames:v", "1", "-q:v", "4", "-f", "image2", tmp], f"hoja de {video}")
        os.replace(tmp, destino)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def render_segmento(d, x, alto, hoja=False, hueco_f=0, aparte=False, orden=None, ventana=None):
    """Renderiza el segmento en previas/segmentos/<id>_<alto>.mp4 si cambió su huella; si no, lo reutiliza.
    El fragmento sale ya con su transición (`hueco_f` fotogramas de fundido a negro y de negro en silencio al final;
    0 en el último), el techo de tasa y las etiquetas de color de su alto: la unión solo lo copia. `aparte`: es una
    variante de una exportación parcial (otro `hueco_f` que en el montaje entero): va en «<id>_<alto>_aparte.mp4»
    para no pisar la caché del montaje. `orden`: (i, n) del segmento entre los que se renderizan, para el registro.
    `ventana`: (desde, hasta), en fotogramas, si solo se va a usar ese trozo: si el segmento entero no está hecho, va en «<id>_<alto>_tramo.mp4»
    con lo demás en negro.
    -> {ruta, dur_s (sin la transición), pico_db, reutilizado, aprovechadas (las tomas que ya estaban hechas), hoja, frames (sin la transición),
    hueco_f, avisos}."""
    if ventana:
        entero = render_segmento(d, x, alto, hoja, hueco_f, aparte, orden, ventana=False)
        if entero:
            return entero
    sid = x["seg"]["id"]
    nombre = f"{sid}_{alto}" + ("_tramo" if ventana else "_aparte" if aparte else "") + ("_10b" if render.bits() == 10 else "") + (f"_{render.formato()}" if render.formato() != "horizontal" else "")
    salida = os.path.join(d, "previas", "segmentos", f"{nombre}.mp4")
    cache = os.path.join(d, ".cache", "segmentos", f"{nombre}.json")
    h = huella(x, alto, hueco_f, ventana)
    previo = None
    try:
        with open(cache, encoding="utf-8") as f:
            previo = json.load(f)
    except (FileNotFoundError, ValueError):
        pass
    reutilizado = False
    if previo and previo.get("huella") == h and os.path.isfile(salida):
        st = os.stat(salida)
        reutilizado = [st.st_size, st.st_mtime_ns] == previo.get("salida")
    titulo, aprovechadas = _titulo_segmento(x["seg"]), 0
    if ventana is False and not reutilizado:             # solo se preguntaba si ya estaba
        return None
    if reutilizado:
        render.mensaje(f"Segmento «{titulo}»: ya estaba hecho, se reutiliza")
        dur, pico = previo["dur_s"], previo["pico_db"]
    else:
        tomas = x["edl"]["tomas"] if x["edl"]["tipo"] == "clips" else x["edl"].get("fotos") or []
        cuantas = f"{len(tomas)} {'tomas' if x['edl']['tipo'] == 'clips' else 'fotos'}"
        cuando = f" {orden[0]} de {orden[1]}:" if orden else ""
        render.mensaje(f"Segmento{cuando} «{titulo}» ({cuantas}, {render.mmss(x['edl']['frames'] / FPS)})")
        if x["edl"]["tipo"] == "clips":
            aprovechadas = render.segmento_clips(d, x["seg"], x["edl"]["tomas"], x["tramo"], salida, alto, hueco_f, ventana)
        else:
            aprovechadas = fotos.segmento_fotos(d, x["seg"], x["edl"], x["tramo"], salida, alto, hueco_f, ventana)
        dur = round(render.duracion(salida) - hueco_f / FPS, 3)
        render.mensaje("Midiendo el pico de sonido")
        pico = round(render.pico_real_db(salida), 2)
        st = os.stat(salida)
        _escribir_si_cambia(cache, {"huella": h, "salida": [st.st_size, st.st_mtime_ns], "dur_s": dur,
                                    "pico_db": pico})
    ruta_hoja = None
    if hoja:
        ruta_hoja = os.path.join(d, "previas", f"{sid}.jpg")
        if not reutilizado or not os.path.isfile(ruta_hoja):
            _hoja(salida, ruta_hoja, dur)
    return {"ruta": salida, "dur_s": dur, "pico_db": pico, "reutilizado": reutilizado, "aprovechadas": aprovechadas, "hoja": ruta_hoja,
            "frames": x["edl"]["frames"], "hueco_f": hueco_f, "avisos": list(x["edl"].get("avisos") or [])}


# --- unión -----------------------------------------------------------------------------------------------------------

def _titulo_segmento(seg):
    return (seg.get("titulo") or "").strip() or seg["id"]


def _duracion_texto(segundos):
    """«12 min 30 s» (o «45 s» si no llega al minuto)."""
    s = int(round(segundos))
    return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"


def _tamano_texto(n):
    """El tamaño de un archivo, «1,2 GB» o «850 MB» (decimal, coma española)."""
    return f"{n / 1e9:.1f} GB".replace(".", ",") if n >= 1e9 else f"{n / 1e6:.0f} MB"


def _texto_empieza(perfil, alcance, extras, titulos):
    """«Empieza: exportación 4K · segmento «Día 1» · extras: miniaturas». `titulos`: {id: título} de los segmentos."""
    tipo = alcance["tipo"]
    if tipo == "segmento":
        que = f"segmento «{titulos.get(alcance['id']) or alcance['id']}»"
    elif tipo == "tramo":
        que = f"tramo de {render.mmss(alcance['desde'])} a {render.mmss(alcance['hasta'])}"
    else:
        que = "todo el montaje"
    texto = f"Empieza: exportación {NOMBRES_PERFIL[perfil]} · {que}"
    return texto + (f" · extras: {', '.join(extras)}" if extras else "")


def _terminado(t0, ruta):
    """El mensaje final de una tarea: «Terminado en 12 min 30 s · «nombre», 1,2 GB»."""
    try:
        tam = f", {_tamano_texto(os.path.getsize(ruta))}"
    except OSError:
        tam = ""
    render.mensaje(f"Terminado en {_duracion_texto(time.monotonic() - t0)} · «{os.path.basename(ruta)}»{tam}")


def _fuente_tarjeta():
    return next((f for f in FUENTES_TARJETA if os.path.isfile(f)), None)


def frames_linea(d, p=None, detalle=None):
    """Los fotogramas de cada segmento en la Línea, como saldrán renderizados, sin renderizar: [(id, frames, error)].
    Es la única fuente de duraciones (la usan /api/linea y las exportaciones parciales): tramo de música más la
    apertura, redondeados a fotograma igual que el `edl["frames"]` de `preparar`. Un segmento sin tramo de música
    vale `None` (cuenta 0 en la Línea) y lleva su motivo; uno al que le falta o le sobra material (o cuya
    composición falla) conserva su duración y lleva el motivo.
    `detalle`: un dict que se rellena con {id: {"tramo", "error", "compuesto"}} de lo ya calculado (el tramo de música y, en
    los segmentos de clips cuya composición salió bien, el resultado de `componer_segmento`), para que /api/linea no
    lo repita."""
    p = proyecto.cargar(d) if p is None else p
    res = []
    # los ficheros se leen una vez, no por segmento
    try:
        canciones, me = musica.cargar(d), elecciones.cargar_musica_estudio(d)
    except (OSError, ValueError) as e:       # un musica.json roto no tumba la Línea: cada segmento lleva el motivo
        canciones = me = None
        carga_error = f"no se puede leer la música del proyecto: {e}"
    else:
        carga_error = None
    for seg in p.get("segmentos") or ():
        sid = seg.get("id")
        if carga_error:
            res.append((sid, None, carga_error))
            continue
        try:
            tramo = elecciones.tramo_del_segmento(d, sid, p=p, canciones=canciones, musica_estudio=me)
        except ValueError as e:
            if detalle is not None:
                detalle[sid] = {"tramo": None, "error": str(e), "compuesto": None}
            res.append((sid, None, str(e)))
            continue
        error, apertura = None, 0.0
        if detalle is not None:
            detalle[sid] = {"tramo": tramo, "error": None, "compuesto": None}
        if seg.get("tipo") == "clips":
            try:
                r = elecciones.componer_segmento(d, sid, tramo=tramo)
                if detalle is not None:
                    detalle[sid]["compuesto"] = r
                apertura = r.get("apertura_s", 0.0)
                if r["falta_s"] or r["sobra_s"]:
                    error = ("falta" if r["falta_s"] else "sobra") + f" material: {round(r['falta_s'] or r['sobra_s'], 1)} s"
            except ValueError as e:
                error = str(e)
        res.append((sid, render.frames_total(tramo) + round((apertura or 0) * FPS), error))
    return res


def _hueco_f(p):
    tr = p.get("transicion") or {}
    tipo = tr.get("tipo", "fundido")
    if tipo not in ("fundido", "corte"):
        raise ValueError(f"transición desconocida en proyecto.json: {tipo!r} (vale «fundido» o «corte»)")
    return round(float(tr.get("dur_s", 0.5)) * FPS) if tipo == "fundido" else 0


def piezas(p, segs):
    """La línea de tiempo: [{tipo: "segmento"|"tarjeta", ..., en_f, frames}] y el hueco de la transición."""
    tr = p.get("transicion") or {}
    tipo = tr.get("tipo", "fundido")
    if tipo not in ("fundido", "corte"):
        raise ValueError(f"transición desconocida en proyecto.json: {tipo!r} (vale «fundido» o «corte»)")
    hueco = round(float(tr.get("dur_s", 0.5)) * FPS) if tipo == "fundido" else 0
    lista = []
    if (p.get("titulo_inicial") or "").strip():
        lista.append({"tipo": "tarjeta", "texto": p["titulo_inicial"].strip(), "frames": round(TARJETA_S * FPS)})
    for x, info in segs:
        lista.append({"tipo": "segmento", "id": x["seg"]["id"], "titulo": x["seg"].get("titulo", ""),
                      "ruta": info["ruta"], "frames": info["frames"], "tramo": x["tramo"]})
    if (p.get("rotulo_final") or "").strip():
        lista.append({"tipo": "tarjeta", "texto": p["rotulo_final"].strip(), "frames": round(TARJETA_S * FPS)})
    pos = 0
    for k, pz in enumerate(lista):
        pz["en_f"] = pos
        pos += pz["frames"] + (hueco if k < len(lista) - 1 else 0)
    return lista, hueco, pos


def _tarjeta(texto, dur_f, hueco_f, destino, alto, tmpdir, k, que):
    """La tarjeta de título como un fragmento más (mismos parámetros que los segmentos): texto blanco sobre negro con
    fundidos de 0,5 s, y `hueco_f` fotogramas de transición horneada detrás (negro y silencio)."""
    W, H = render.tamano(alto)
    dur = dur_f / FPS
    fuente = _fuente_tarjeta()
    letras = H * 0.08 if W > H else min(W * 0.1, W * 0.88 / (0.56 * max(len(l) for l in texto.splitlines() or [" "])))        # que quepa a lo ancho
    ruta_texto = os.path.join(tmpdir, f"t{k}.txt")
    with open(ruta_texto, "w", encoding="utf-8") as f:
        f.write(texto)
    letra = f"fontfile={render.escapar_filtro(fuente)}:" if fuente else ""
    td = hueco_f / FPS
    partes = [f"color=c=black:s={W}x{H}:r={FPS}:d={dur + td:.3f},format=yuv420p,"
              f"drawtext={letra}textfile={render.escapar_filtro(ruta_texto)}:fontcolor=white:"
              f"fontsize={round(letras)}:x=(w-text_w)/2:y=(h-text_h)/2,"
              f"fade=t=in:st=0:d={FUNDIDO_TARJETA_S},"
              f"fade=t=out:st={dur - FUNDIDO_TARJETA_S:.3f}:d={FUNDIDO_TARJETA_S},"
              f"trim=end_frame={dur_f + hueco_f},setsar=1,{render.ETIQUETAS_COLOR}[vout]",
              f"anullsrc=r=48000:cl=stereo,atrim=duration={dur + td:.3f}[aout]"]
    d, video = render.grafica_de_salida(alto), render.salida_video(alto)
    if d:                                                      # unas letras sobre negro caben de sobra en el techo de tasa
        partes[0], video = partes[0].replace("[vout]", ",format=nv12,hwupload[vout]"), render.calidad(render.CALIDADES_GRAFICA[0])
    script = render._escribir_grafo(partes, tmpdir)
    try:
        render.ffmpeg([*(render.dispositivo(d) if d else []), "-filter_complex_script", script, "-map", "[vout]", "-map", "[aout]", "-r", str(FPS),
                       *video, *render.AUDIO, "-frames:v", str(dur_f + hueco_f),
                       "-map_chapters", "-1", "-movflags", "+faststart", destino], que)
    finally:
        os.unlink(script)


def _unir_copia(rutas, tmp, total_f, progreso, audio, dir_trabajo):
    """Junta los fragmentos con el demuxer `concat` y `-c:v copy`: memoria casi constante, sin decodificar vídeo.
    `audio`: «copy» o «aac» (recodificar solo el audio de la unión)."""
    lista = os.path.join(dir_trabajo, f"concat_{os.getpid()}.txt")
    try:
        render.lista_concat(rutas, lista)
        render.ffmpeg(["-f", "concat", "-safe", "0", "-i", lista, "-map", "0:v", "-map", "0:a", "-c:v", "copy",
                       *(["-c:a", "copy"] if audio == "copy" else
                         ["-af", "aresample=async=1:first_pts=0", *render.AUDIO]),
                       "-t", f"{total_f / FPS:.3f}", "-map_chapters", "-1",
                       "-movflags", "+faststart", tmp], "unión de los segmentos",
                      progreso=_avance(progreso, total_f / FPS))
    finally:
        if os.path.exists(lista):
            os.unlink(lista)


def _unir_filtro(rutas, frames, tmp, alto, total_f, progreso, techo, codif, dir_trabajo):
    """La unión de siempre, para cuando los fragmentos no tienen los mismos parámetros: los decodifica, los lleva a
    W×H, 25 fps y 48 kHz y los recodifica. Las transiciones ya vienen horneadas: solo concatena. Abre todos los
    fragmentos en una orden: vale en 540 y 1080, pero en 4K `unir` no la usa (falla con un error claro)."""
    W, H = render.tamano(alto)
    cmd, partes, etiquetas = [], [], []
    for k, (ruta, fr) in enumerate(zip(rutas, frames)):
        cmd += ["-i", ruta]
        partes.append(f"[{k}:v]fps={FPS},scale={W}:{H}:flags=lanczos,setsar=1,format=yuv420p,"
                      f"trim=end_frame={fr},setpts=PTS-STARTPTS[pv{k}]")
        partes.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,apad,"
                      f"atrim=duration={fr / FPS:.3f},asetpts=PTS-STARTPTS[pa{k}]")
        etiquetas.append(f"[pv{k}][pa{k}]")
    partes.append("".join(etiquetas) + f"concat=n={len(rutas)}:v=1:a=1[vc][ac]")
    partes.append("[vc]format=yuv420p[vout]")
    partes.append(f"[ac]atrim=duration={total_f / FPS:.3f}[aout]")
    script = render._escribir_grafo(partes, dir_trabajo)
    try:
        extra = COLOR_BT709 if alto in (1080, 2160) else []
        render.ffmpeg(cmd + ["-filter_complex_script", script, "-map", "[vout]", "-map", "[aout]",
                             "-r", str(FPS), *(codif or [*render.codificacion(alto), "-pix_fmt", render.pixel()]), *techo,
                             *extra, *render.AUDIO, "-frames:v", str(total_f), "-map_chapters", "-1",
                             "-movflags", "+faststart", tmp], "unión de los segmentos",
                      progreso=_avance(progreso, total_f / FPS))
    finally:
        os.unlink(script)


# Audio de la unión por copia: «copy» (los paquetes AAC de cada fragmento tal cual) o «aac» (recodificar solo el audio
# de la unión, con el vídeo copiado). Medido: con «copy» ffmpeg avisa de «Non-monotonic DTS» en cada unión (los paquetes
# de cebado del AAC de cada fragmento se solapan: el siguiente empieza 21 ms antes y se corrige sumándole 1 tick); con
# «aac» no hay avisos y la línea de tiempo del audio queda limpia. Clics no hay en ningún caso (las uniones caen en
# el silencio horneado y en el fundido de entrada), así que la causa es la marca de tiempo, no el sonido.
AUDIO_UNION = "aac"


def unir(d, p, segs, salida, alto, progreso=None, techo=(), codif=None):
    """Une los segmentos renderizados (y las tarjetas) en `salida` con la transición de proyecto.json. Cada
    fragmento ya lleva su transición horneada (render_segmento con `hueco_f`; las tarjetas se renderizan aquí igual):
    «fundido» = el vídeo se funde a negro en sus últimos dur_s y siguen dur_s de negro en silencio; «corte» = uno
    detrás de otro. Si todos los fragmentos tienen los mismos parámetros (`render.parametros_iguales`) se juntan con
    `concat -c copy`, sin recodificar vídeo; si no, con un aviso, se recodifica como antes (`techo` y `codif` solo
    cuentan en ese caso). Escribe en el temporal «….en_curso.mp4» junto a `salida` (no la toca).
    `progreso`: callable (evento: dict) -> None; recibe {"hecho_s", "total_s"}.
    -> (piezas, frames totales, ruta del temporal)."""
    lista, hueco, total_f = piezas(p, segs)
    tmp = render.temporal_junto(salida)
    if os.path.exists(tmp):
        os.unlink(tmp)                      # restos de un intento anterior (nuestros)
    tmpdir = tempfile.mkdtemp(prefix=f"tarjetas.{os.getpid()}.", dir=os.path.join(d, ".cache")) \
        if any(pz["tipo"] == "tarjeta" for pz in lista) else None
    try:
        rutas, frames, info = [], [], dict((x["seg"]["id"], i) for x, i in segs)
        for k, pz in enumerate(lista):
            h = 0 if k == len(lista) - 1 else hueco
            if pz["tipo"] == "segmento":
                esperado = info[pz["id"]].get("hueco_f", 0)
                if esperado != h:
                    raise RuntimeError(f"el segmento «{pz['id']}» se renderizó con una transición de {esperado} "
                                       f"fotogramas y aquí le tocan {h}")
                rutas.append(pz["ruta"])
            else:
                ruta = os.path.join(tmpdir, f"t{k}.mp4")
                _tarjeta(pz["texto"], pz["frames"], h, ruta, alto, tmpdir, k, f"tarjeta «{pz['texto']}»")
                rutas.append(ruta)
            frames.append(pz["frames"] + h)
        try:
            if render.parametros_iguales(rutas):
                n = len(info)
                render.mensaje(f"Uniendo {n} segmento{'s' if n != 1 else ''} sin recodificar")
                _unir_copia(rutas, tmp, total_f, progreso, AUDIO_UNION, os.path.join(d, ".cache"))
            elif alto == 2160:
                # el respaldo abriría todos los fragmentos 4K en una sola orden (decodificación y memoria a lo
                # grande): en 4K no se usa, se pide rehacer los fragmentos
                raise RuntimeError("Los fragmentos no coinciden en su codificación; borra previas/segmentos y vuelve "
                                   "a exportar")
            else:
                aviso = "Aviso: los fragmentos no tienen los mismos parámetros; se unen recodificando."
                print(aviso, file=sys.stderr)
                render.mensaje(aviso)
                _unir_filtro(rutas, frames, tmp, alto, total_f, progreso, techo, codif, os.path.join(d, ".cache"))
        except BaseException:               # fallo o cancelación: no dejar «….en_curso.mp4» a medias
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        return lista, total_f, tmp
    finally:
        if tmpdir:
            for f in os.listdir(tmpdir):
                os.unlink(os.path.join(tmpdir, f))
            os.rmdir(tmpdir)


# --- versiones en previas/ -------------------------------------------------------------------------------------------

def siguiente_baja(previas, titulo):
    """Una más que la mayor «<titulo> vN (baja).mp4» de previas/ (1 si no hay)."""
    rx = re.compile(r"^" + re.escape(titulo) + r" v(\d+) \(baja\)\.mp4$")
    nombres = os.listdir(previas) if os.path.isdir(previas) else []
    return max((int(m.group(1)) for n in nombres if (m := rx.match(n))), default=0) + 1


def _avance(progreso, total_s):
    """De un callable de eventos a uno de `render.ffmpeg` (hecho_s) que emite {"hecho_s", "total_s"}; None si no hay."""
    if progreso is None:
        return None
    return lambda hecho_s: progreso({"hecho_s": round(min(hecho_s, total_s), 3), "total_s": round(total_s, 3)})


def _huecos(p, orden):
    """{id: hueco_f} de los segmentos `orden` en la unión de `p`: el de la transición, salvo el último elemento de la
    unión (el último segmento si no hay rótulo final), que no lleva."""
    h = _hueco_f(p)
    cierre = bool((p.get("rotulo_final") or "").strip())
    return {sid: (h if k < len(orden) - 1 or cierre else 0) for k, sid in enumerate(orden)}


def huecos_segmentos(p, ids, p_completo=None):
    """[(hueco_f, aparte)] de los segmentos `ids` (en orden) en la unión de `p`. `aparte`: ese hueco no es el que
    llevan en el montaje entero `p_completo` (una exportación parcial): su render va en otro archivo de la caché."""
    aqui = _huecos(p, list(ids))
    completo = aqui if p_completo is None else _huecos(p_completo, [sg.get("id") for sg in p_completo["segmentos"]])
    return [(aqui[sid], aqui[sid] != completo.get(sid, aqui[sid])) for sid in ids]


# --- restos de una ejecución que murió sin poder limpiar (SIGKILL, apagón, falta de memoria) ---------------------------

# Las carpetas y ficheros de trabajo llevan el PID de quien los creó en el nombre; sin PID legible (o de una versión
# anterior) solo se tocan si tienen más de RESTOS_HORAS horas: ninguna ejecución normal dura tanto sin escribir en ellos.
RESTOS_HORAS = 6
# `grafo_` y `concat_` exigen el PID y la extensión: un id de segmento podría empezar así (`grafo_540.mp4` es caché).
_RX_RESTO = re.compile(r"^(?:\.tomas_(?:(\d+)_)?|tarjetas\.(?:(\d+)\.)?|grafo_(\d+)_.*\.txt$|concat_(\d+)\.txt$)")


def _pid_vivo(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True                         # existe, es de otro usuario
    return True


def barrer_restos(d, ahora=None):
    """Borra los restos de ejecuciones muertas: `.tomas_*` y `grafo_*` en previas/segmentos, `tarjetas.*`, `grafo_*` y
    `concat_*.txt` en .cache, y los «….en_curso.mp4» de previas/segmentos y .cache/piezas con más de RESTOS_HORAS horas. Nunca toca lo
    de un PID que sigue vivo (otra exportación en curso); sin PID en el nombre, solo si es antiguo.
    -> lista de las rutas borradas."""
    ahora = time.time() if ahora is None else ahora
    borradas = []
    for sub in (os.path.join("previas", "segmentos"), os.path.join(".cache", "piezas"), ".cache"):
        carpeta = os.path.join(d, sub)
        try:
            nombres = os.listdir(carpeta)
        except OSError:
            continue
        for n in nombres:
            m = _RX_RESTO.match(n)
            en_curso = sub != ".cache" and ".en_curso." in n
            if not (m or en_curso):
                continue
            ruta = os.path.join(carpeta, n)
            try:
                pid = next((int(g) for g in m.groups() if g), None) if m else None
                if pid is not None:
                    if _pid_vivo(pid):
                        continue
                elif ahora - os.lstat(ruta).st_mtime < RESTOS_HORAS * 3600:
                    continue
                if os.path.isdir(ruta) and not os.path.islink(ruta):
                    shutil.rmtree(ruta)
                else:
                    os.unlink(ruta)
                borradas.append(ruta)
            except OSError:
                pass                        # otra ejecución lo está borrando, o no se puede: no es grave
    return borradas


def _ventanas(plan, lista):
    """El trozo de cada segmento de la unión `lista` que entra en un tramo, en sus fotogramas."""
    a, b = plan["ventana"]
    return [(max(a - pz["en_f"], 0), min(b - pz["en_f"], pz["frames"])) for pz in lista]


def _render_segmentos(d, xs, alto, progreso, hoja=False, huecos=None, ventanas=None):
    """Renderiza cada segmento avisando del paso («segmento», i, n, id) y de su avance. `huecos`: [(hueco_f,
    aparte)] por segmento (ver huecos_segmentos); sin él, sin transición horneada. `ventanas`: el trozo que se usa de cada uno (_ventanas)."""
    segs = []
    for k, x in enumerate(xs, 1):
        sid = x["seg"]["id"]
        if progreso:
            progreso({"paso": "segmento", "i": k, "n": len(xs), "id": sid})
        render.PROGRESO_CODIFICAR = _avance(progreso, (x["edl"]["frames"] + (huecos[k - 1][0] if huecos else 0)) / FPS)
        try:
            hueco_f, aparte = huecos[k - 1] if huecos else (0, False)
            segs.append((x, render_segmento(d, x, alto, hoja=hoja, hueco_f=hueco_f, aparte=aparte,
                                            orden=(k, len(xs)), ventana=ventanas[k - 1] if ventanas else None)))
            for a in segs[-1][1]["avisos"]:
                render.mensaje(f"Aviso: {a}")
        finally:
            render.PROGRESO_CODIFICAR = None
            render.limpiar_piezas(d)
    return segs


def _resumen(segs):
    return {x["seg"]["id"]: {"dur_s": i["dur_s"], "pico_db": i["pico_db"], "reutilizado": i["reutilizado"],
                             "ruta": i["ruta"], "hoja": i["hoja"], "avisos": i["avisos"]} for x, i in segs}


def montar(d, baja=True, progreso=None):
    """La versión en baja (540p) en previas/«<título> vN (baja).mp4».
    `progreso`: callable (evento: dict) -> None (pasos «segmento» y «unir», y el avance de cada uno).
    -> {segmentos: {id: {dur_s, pico_db, reutilizado, ruta, hoja, avisos}}, salida, version, dur_s}."""
    if not baja:
        raise ValueError("montar solo hace la versión en baja (--baja); la final es «montador final --confirmado»")
    t0 = time.monotonic()
    p = proyecto.cargar(d)
    titulo = p["titulo"]
    proyecto._validar_titulo(titulo)
    render.mensaje("Empieza: previa 540p")
    barrer_restos(d)
    xs = preparar(d, p)
    os.makedirs(os.path.join(d, ".cache"), exist_ok=True)
    segs = _render_segmentos(d, xs, 540, progreso, hoja=True,
                             huecos=huecos_segmentos(p, [x["seg"]["id"] for x in xs]))
    previas = os.path.join(d, "previas")
    version = siguiente_baja(previas, titulo)
    salida = os.path.join(previas, f"{titulo} v{version} (baja).mp4")
    proyecto.comprobar_libres([salida])
    if progreso:
        progreso({"paso": "unir"})
    _, total_f, tmp = unir(d, p, segs, salida, 540, progreso)
    try:
        proyecto.mover_sin_pisar(tmp, salida)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    _terminado(t0, salida)
    return {"segmentos": _resumen(segs), "salida": salida, "version": version, "dur_s": round(total_f / FPS, 3)}


def recodificar(origen, destino, ancho, alto, codif, audio_k, progreso=None, total_s=None):
    """`origen` a ancho×alto en un temporal junto a `destino` y movimiento exclusivo (no pisa).
    `audio_k`: kbps del AAC; None copia el audio de `origen` (-c:a copy)."""
    proyecto.comprobar_libres([destino])
    tmp = render.temporal_junto(destino)
    if os.path.exists(tmp):
        os.unlink(tmp)
    try:
        grafica, prepara = render.lectura(origen)
        render.ffmpeg([*grafica, "-i", origen, "-vf", ",".join([*prepara, f"scale={ancho}:{alto}:flags=lanczos,setsar=1"]), *codif,
                       "-pix_fmt", "yuv420p", "-r", str(FPS),
                       *(["-c:a", "copy"] if audio_k is None else ["-c:a", "aac", "-b:a", f"{audio_k}k",
                                                                   "-ar", "48000"]),
                       "-map_chapters", "-1", "-movflags", "+faststart", tmp], f"recodificar {destino}",
                       progreso=_avance(progreso, total_s) if total_s else None)
        proyecto.mover_sin_pisar(tmp, destino)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _medida(x):
    """(ancho, alto, …) de una salida de 16:9, en el formato que se está haciendo."""
    a, b = render.FORMATOS[render.formato()]
    return x if a > b else (x[1] * a // min(a, b), x[1] * b // min(a, b), *x[2:])


def segmentos_mlt(lista, final):
    """Los segmentos de la línea de tiempo para mlt.escribir, recortados del vídeo final."""
    res = []
    for pz in lista:
        if pz["tipo"] != "segmento":
            continue
        t = pz["tramo"]
        res.append({"id": pz["id"], "titulo": pz["titulo"], "ruta": final, "desde_s": pz["en_f"] / FPS,
                    "en_s": pz["en_f"] / FPS, "dur_s": pz["frames"] / FPS,
                    "musica": {"ruta": t["ruta"], "inicio_s": t["inicio_s"]}})
    return res


def _hms(s):
    s = int(s)
    h, m = divmod(s // 60, 60)
    return f"{h}:{m:02d}:{s % 60:02d}" if h else f"{m}:{s % 60:02d}"


def capitulos(lista, fps=FPS):
    """Capítulos de YouTube de la línea de tiempo: («M:SS Título» por pieza `segmento`, avisos).
    El primero va en 0:00 aunque haya tarjeta inicial. Avisos si hay menos de 3 o alguno dura menos de 10 s."""
    segs = [pz for pz in lista if pz["tipo"] == "segmento"]
    lineas = [f"{_hms(0 if k == 0 else pz['en_f'] / fps)} {pz.get('titulo') or pz['id']}"
              for k, pz in enumerate(segs)]
    avisos = []
    if len(segs) < 3:
        avisos.append(f"YouTube pide al menos 3 capítulos y hay {len(segs)}: no los mostrará")
    for pz in segs:
        if pz["frames"] / fps < 10:
            dur = f"{pz['frames'] / fps:.1f}".replace(".", ",")
            avisos.append(f"el capítulo «{pz.get('titulo') or pz['id']}» dura menos de 10 s ({dur} s): "
                          "YouTube no los muestra")
    return "\n".join(lineas) + "\n", avisos


def instantes_miniatura(lista, edls, fps=FPS, ventana=None):
    """4 instantes (s) del máster para las miniaturas: el centro de las tomas con ancla (apertura, estribillo,
    final; hasta 3) y el de la toma más larga; sin duplicados a menos de 2 s; si faltan, repartidos.
    `edls`: {id del segmento: edl}. `ventana`: (desde_f, hasta_f) del montaje de `lista`: solo cuentan las tomas
    (recortadas) de ese tramo y los instantes salen relativos a su inicio."""
    a_f, b_f = ventana if ventana else (0, None)
    anclas = {"apertura": 0, "estribillo": 1, "final": 2}
    con_ancla, mayor = [], None
    total = ((b_f if ventana else max((pz["en_f"] + pz["frames"] for pz in lista), default=0)) - a_f) / fps
    for pz in lista:
        edl = (edls or {}).get(pz.get("id")) if pz["tipo"] == "segmento" else None
        tomas = (edl or {}).get("tomas") or []
        if not tomas:
            continue
        # el final de la última toma es el del segmento, que incluye `apertura_s` (t_segmento_s ya la lleva sumada)
        ini = render.inicios_frames(tomas, pz["tramo"])[:-1] + [pz["frames"]]
        # de una apertura en varios trozos cuenta el más largo: si no, se quedaría con todas las miniaturas
        abre = max((k for k, t in enumerate(tomas) if t.get("ancla") == "apertura"), key=lambda k: ini[k + 1] - ini[k], default=None)
        for k, t in enumerate(tomas):
            c0, c1 = pz["en_f"] + ini[k], pz["en_f"] + ini[k + 1]
            if ventana:
                c0, c1 = max(c0, a_f), min(c1, b_f)
                if c1 <= c0:
                    continue
            centro = ((c0 + c1) / 2 - a_f) / fps
            if t.get("ancla") in anclas and (t["ancla"] != "apertura" or k == abre):
                con_ancla.append((anclas[t["ancla"]], centro))
            if mayor is None or c1 - c0 > mayor[0]:
                mayor = (c1 - c0, centro)
    candidatos = [c for _, c in sorted(con_ancla)[:3]] + ([mayor[1]] if mayor else [])
    res = []
    def anadir(t):
        if len(res) < 4 and all(abs(t - r) >= 2.0 for r in res):
            res.append(t)
    for t in candidatos:
        anadir(t)
    n = 5
    while len(res) < 4 and n <= 200:
        for j in range(1, n):
            anadir(total * j / n)
        n += 1
    while len(res) < 4:                                  # un vídeo de pocos segundos: se admiten cercanos
        res.append(total * (len(res) + 1) / 5)
    return [round(t, 3) for t in sorted(res)]


def _planas(rutas):
    """Todas las rutas de salida en una lista (las miniaturas van en una lista dentro del dict)."""
    return [r for v in rutas.values() for r in (v if isinstance(v, list) else [v])]


def aviso_final_incompleto(rutas, salida=None, perfil=None):
    """Avisa (en stderr) de qué salidas de la versión están escritas y cuáles faltan. El máster no se borra."""
    nombres = {"final": {"4k": "vídeo final 4K", "sonido": "sonido"}.get(perfil, "vídeo final 1080p"), "copia1080": "copia 1080p",
               "previa": "previsualización 540p", "movil": "versión móvil", "mlt": "proyecto de Shotcut (.mlt)",
               "capitulos": "capítulos", "miniaturas": "miniatura", "subtitulos": "subtítulos"}
    hechas, faltan = [], []
    for k, v in rutas.items():
        for r in (v if isinstance(v, list) else [v]):
            (hechas if os.path.exists(r) else faltan).append(f"  - {nombres[k]}: {r}")
    texto = ("AVISO: la versión final se ha quedado a medias (un paso ha fallado después de mover el vídeo "
             "final a Montajes; no se ha borrado nada).\nEscritas:\n" + ("\n".join(hechas) or "  (ninguna)")
             + "\nFaltan:\n" + ("\n".join(faltan) or "  (ninguna)"))
    print(texto, file=salida or sys.stderr, flush=True)
    return texto


def clave_tiempo(perfil):
    return perfil + ("-10" if render.bits() == 10 else "")


def _guardar_tiempo(d, perfil, segundos_render, dur_s):
    """.cache/tiempos.json: {perfil: segundos de render por segundo de vídeo} de la última final completa que
    renderizó todos sus segmentos. Mide el máster (segmentos y unión); los extras (copia 1080p, previa, móvil, mlt,
    miniaturas) no cuentan: el diálogo Exportar da una sola estimación («según el último») sin importar los extras
    marcados, y la copia 1080p es una fracción pequeña del 4K."""
    ruta = os.path.join(d, ".cache", "tiempos.json")
    try:
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
        if not isinstance(datos, dict):
            datos = {}
    except (OSError, ValueError):
        datos = {}
    if dur_s > 0:
        datos[perfil] = round(segundos_render / dur_s, 3)
        _escribir_si_cambia(ruta, datos)


def _escribir_atomico(ruta, texto=None, hacer=None):
    """Escribe `ruta` sin pisar: temporal junto a ella (lo rellena `hacer(tmp)` o `texto`) y movimiento exclusivo."""
    proyecto.comprobar_libres([ruta])
    tmp = render.temporal_junto(ruta)
    if os.path.exists(tmp):
        os.unlink(tmp)
    try:
        if hacer:
            hacer(tmp)
        else:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(texto)
        proyecto.mover_sin_pisar(tmp, ruta)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _marca(s):
    s = int(round(s))
    return f"{s // 60}m{s % 60:02d}"


def plan_alcance(p, lineas, alcance):
    """Qué se exporta: {tipo, ids (los segmentos que se renderizan), p (proyecto con el que se unen), off_f (el
    inicio del recorte dentro de la unión de esos segmentos), dur_f (lo que dura el archivo), sufijo, ventana}.
    `lineas`: frames_linea(). `alcance`: None/«todo», {"tipo": "todo"}, {"tipo": "segmento", "id"} o
    {"tipo": "tramo", "desde", "hasta"} (segundos de la Línea). ValueError en español si no vale."""
    if alcance in (None, "todo"):
        alcance = {"tipo": "todo"}
    if not isinstance(alcance, dict) or alcance.get("tipo") not in ("todo", "segmento", "tramo"):
        raise ValueError(f"alcance no válido: {alcance!r} (vale todo, un segmento o un tramo)")
    sin_tarjetas = dict(p, titulo_inicial="", rotulo_final="")
    tipo = alcance["tipo"]
    if tipo == "todo":
        return {"tipo": tipo, "ids": None, "p": p, "off_f": 0, "dur_f": None, "sufijo": "", "ventana": None}
    if tipo == "segmento":
        sid = alcance.get("id")
        lin = next((l for l in lineas if l[0] == sid), None)
        if lin is None:
            raise ValueError(f"no existe el segmento «{sid}»")
        if lin[1] is None:
            raise ValueError(f"El segmento «{sid}» no se puede montar: {lin[2]}")
        seg = next(sg for sg in p["segmentos"] if sg.get("id") == sid)
        nombre = (seg.get("titulo") or "").strip().replace("/", "-") or sid
        return {"tipo": tipo, "ids": [sid], "p": sin_tarjetas, "off_f": 0, "dur_f": lin[1],
                "sufijo": f" – {nombre}", "ventana": None}
    try:
        desde, hasta = float(alcance["desde"]), float(alcance["hasta"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("el tramo necesita «desde» y «hasta» en segundos") from None
    total = sum(l[1] or 0 for l in lineas)
    if not (math.isfinite(desde) and math.isfinite(hasta)) or not 0 <= desde < hasta \
            or round(hasta * FPS) > total:
        raise ValueError(f"el tramo {desde:g}–{hasta:g} s no cabe en la Línea (dura {total / FPS:.1f} s)")
    if hasta - desde < 1 - 1e-9:
        raise ValueError("el tramo debe durar al menos 1 s")
    df, hf = round(desde * FPS), min(round(hasta * FPS), total)
    hueco = _hueco_f(p)
    tocados, pos = [], 0
    for sid, fr, err in lineas:
        fr = fr or 0
        if pos < hf and pos + fr > df:
            if err and not fr:
                raise ValueError(f"El segmento «{sid}» no se puede montar: {err}")
            tocados.append((sid, fr, pos))
        pos += fr
    # la unión de los tocados, con el hueco de transición entre uno y otro (sin tarjetas)
    en_f, k = [], 0
    for _, fr, _p in tocados:
        en_f.append(k)
        k += fr + hueco
    off = df - tocados[0][2]
    fin = en_f[-1] + (hf - tocados[-1][2])
    return {"tipo": tipo, "ids": [t[0] for t in tocados], "p": sin_tarjetas, "off_f": off, "dur_f": fin - off,
            "ventana": (off, fin), "sufijo": f" – tramo {_marca(desde)}-{_marca(hasta)}"}


def _recortar_lista(lista, off_f, dur_f):
    """Las piezas de la unión vistas desde el recorte [off_f, off_f+dur_f): sin lo que queda fuera, con la música
    del segmento avanzada lo que se le cortó al principio."""
    res = []
    for pz in lista:
        a, b = max(pz["en_f"], off_f), min(pz["en_f"] + pz["frames"], off_f + dur_f)
        if b <= a or pz["tipo"] != "segmento":
            continue
        # la música avanza lo recortado, apertura incluida: es coherente con el .mlt completo
        t = dict(pz["tramo"], inicio_s=pz["tramo"]["inicio_s"] + (a - pz["en_f"]) / FPS)
        res.append(dict(pz, en_f=a - off_f, frames=b - a, tramo=t, desde_f=a - pz["en_f"]))
    return res


def _coma(x):
    return f"{x:.1f}".replace(".", ",").replace("-", "−")


def texto_volumen(sonido):
    """«−14,1 LUFS, pico −1,3 dB» de lo que da render.medir_sonido."""
    if sonido["lufs"] is None:
        return "en silencio"
    return f"{_coma(sonido['lufs'])} LUFS, pico {_coma(sonido['pico_db'])} dB"


def _ajustar_volumen(tmp, objetivo, sonido, dur_f, progreso):
    """Lleva el sonido de `tmp` a `objetivo` LUFS sin tocar el vídeo, con el limitador de la mezcla para que no pase del pico."""
    if sonido["lufs"] is None or abs(objetivo - sonido["lufs"]) < 0.3:
        return sonido
    g = objetivo - sonido["lufs"]
    otro = render.temporal_junto(tmp)
    try:
        for _ in range(2):                  # el limitador se queda con algo de lo que se sube: la segunda vuelta lo compensa
            render.ffmpeg(["-i", tmp, "-map", "0:v", "-map", "0:a", "-c:v", "copy", "-af",
                           f"volume={g:.2f}dB," + render.limitador(dur_f / FPS).removesuffix("[aout]"), *render.AUDIO, "-map_metadata", "0",
                           "-movflags", "+faststart", otro], "volumen", progreso=_avance(progreso, dur_f / FPS))
            nuevo = render.medir_sonido(otro)
            if nuevo["lufs"] is None or abs(objetivo - nuevo["lufs"]) < 0.5 or objetivo < sonido["lufs"]:
                break
            g += objetivo - nuevo["lufs"]
        os.replace(otro, tmp)
    finally:
        if os.path.exists(otro):
            os.unlink(otro)
    return nuevo


def _bajar_pico(tmp, sonido, dur_f, progreso=None):
    """Si el sonido de `tmp` pasa del pico máximo (la mezcla no pasa, pero el AAC a veces se inventa uno), lo vuelve a comprimir con el limitador más
    bajo y el otro modo del codificador, sin tocar el vídeo. -> su sonido, medido."""
    if sonido["pico_db"] is None or sonido["pico_db"] <= PICO_MAX_DB:
        return sonido
    render.mensaje(f"Bajando un pico de sonido de {_coma(sonido['pico_db'])} dB")
    otro = render.temporal_junto(tmp)
    try:
        for limite in (0.708, 0.56):                # −3 y −5 dB
            render.ffmpeg(["-i", tmp, "-map", "0:v", "-map", "0:a", "-c:v", "copy", "-af",
                           render.limitador(dur_f / FPS, limite).removesuffix("[aout]"), *render.AUDIO, "-aac_coder", "fast", "-map_metadata", "0",
                           "-movflags", "+faststart", otro], "pico de sonido", progreso=_avance(progreso, dur_f / FPS))
            nuevo = render.medir_sonido(otro)
            if nuevo["pico_db"] <= PICO_MAX_DB:
                os.replace(otro, tmp)
                return nuevo
    finally:
        if os.path.exists(otro):
            os.unlink(otro)
    return sonido


def _solo_el_sonido(video, tmp):
    """Saca el sonido de `video`, sin recodificarlo, a `tmp` y borra el vídeo. -> tmp"""
    render.ffmpeg(["-i", video, "-map", "0:a", "-c:a", "copy", "-map_chapters", "-1", "-movflags", "+faststart", tmp], "solo el sonido")
    os.unlink(video)
    return tmp


def _comprobar_pico(ruta, tmp, sonido=None):
    if sonido is None:
        render.mensaje("Midiendo el sonido")
        sonido = render.medir_sonido(tmp)
    pico = round(sonido["pico_db"], 2)
    if pico > PICO_MAX_DB:
        raise RuntimeError(f"pico real {pico:+.1f} dBTP en el vídeo final (máximo {PICO_MAX_DB:+.1f}): no sigo. "
                           f"Se queda en {tmp} para revisarlo (se borra en el próximo final)")
    return pico


def _recortar(origen, tmp, off_f, dur_f, alto, techo, progreso):
    """Recorta `origen` a [off_f, off_f+dur_f) recodificando (exacto al fotograma) con fundidos de sonido de 0,3 s."""
    dur, antes = dur_f / FPS, 0.5 / FPS if off_f else 0
    # el -ss va delante: salta a la imagen clave anterior y desde ahí descarta hasta el fotograma justo, en vez de descodificarlo todo desde el principio.
    # Medio fotograma antes: en un montaje de piezas juntadas la marca del fotograma puede caer unas milésimas antes de su sitio, y se perdía
    entrada = ["-ss", f"{off_f / FPS - antes:.3f}", "-i", origen]
    imagen, sonido = "setpts=PTS-STARTPTS", (f"atrim=start={antes:.3f},asetpts=PTS-STARTPTS,afade=t=in:st=0:d={FADE_BORDE_S},"
                                             f"afade=t=out:st={max(dur - FADE_BORDE_S, 0):.3f}:d={FADE_BORDE_S}")
    fin, avance = ["-t", f"{dur:.3f}", "-map_chapters", "-1", "-movflags", "+faststart", tmp], _avance(progreso, dur)
    if d := render.grafica_de_salida(alto):                    # la imagen por un lado, y luego el sonido con ella
        sola, (grafica, prepara) = os.path.splitext(tmp)[0] + ".imagen.mp4", render.lectura(origen)
        try:
            render.con_la_grafica(d, [*grafica, *entrada], f"[0:v]{','.join([*prepara, imagen, render.ETIQUETAS_COLOR])}[vout]", dur_f, sola, "recorte del tramo", avance)
            render.ffmpeg(["-i", sola, *entrada, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", sonido, *render.AUDIO, *fin], "recorte del tramo")
        finally:
            render._quitar([sola])
        return
    extra = COLOR_BT709 if alto in (1080, 2160) else []
    render.ffmpeg([*entrada, "-vf", imagen, "-af", sonido, *render.codificacion(alto), "-pix_fmt", render.pixel(), *techo, *extra, *render.AUDIO, "-r", str(FPS),
                   "-frames:v", str(dur_f), *fin], "recorte del tramo", progreso=avance)


def _un_segmento(origen, tmp, dur_f, progreso):
    """El segmento ya renderizado, solo y sin transición: ya lleva el techo de tasa y las etiquetas de color de su
    alto, así que se copia (remux con +faststart)."""
    render.ffmpeg(["-i", origen, "-c", "copy", "-map_chapters", "-1", "-movflags", "+faststart", tmp],
                  "segmento suelto", progreso=_avance(progreso, dur_f / FPS))


def fotograma(d, t, alto=2160, salida_dir=None):
    """Guarda en Montajes/<título>/Fotogramas la imagen del instante `t` de la Línea, tal como saldría en el montaje. Solo renderiza la toma o la foto en
    la que cae, y esa pieza queda hecha para cuando se exporte. -> la ruta del .jpg"""
    p, f, de = proyecto.cargar(d), int(t * FPS + 1e-6), None
    marca = f"{_marca(f // FPS)}s{f % FPS:02d}"                  # minuto, segundo y fotograma
    lineas = frames_linea(d, p)
    if not 0 <= f < sum(n or 0 for _, n, _e in lineas):
        raise ValueError(f"el instante {t} no está en la línea de tiempo")
    for sid, n, _e in lineas:
        if f < (n or 0):
            de = sid
            break
        f -= n or 0
    x = preparar(d, p, solo=[de])[0]
    hueco = _huecos(p, [s.get("id") for s in p["segmentos"]])[de]
    clips = x["edl"]["tipo"] == "clips"
    i, desde = max((k, c) for k, c in enumerate(round(c["t_segmento_s"] * FPS) for c in x["edl"]["tomas" if clips else "fotos"]) if c <= f)
    entero = render_segmento(d, x, alto, hueco_f=hueco, ventana=False)
    if entero:
        origen, desde = entero["ruta"], 0
    else:
        junto = os.path.join(d, "previas", "segmentos", "fotograma.mp4")              # no se escribe: solo dice dónde trabajar
        origen = render.segmento_clips(d, x["seg"], x["edl"]["tomas"], x["tramo"], junto, alto, hueco, (f, f + 1), True) if clips else \
            fotos.segmento_fotos(d, x["seg"], x["edl"], x["tramo"], junto, alto, hueco, (f, f + 1), True)
    base = os.path.join(proyecto.carpeta_de(p["titulo"], salida_dir), "Fotogramas")
    os.makedirs(base, exist_ok=True)
    nombre, k = f"{p['titulo']} {marca}", 1
    ruta = os.path.join(base, f"{nombre}.jpg")
    while os.path.exists(ruta):
        k += 1
        ruta = os.path.join(base, f"{nombre} ({k}).jpg")
    _escribir_atomico(ruta, hacer=lambda tmp: render.ffmpeg(
        ["-ss", f"{max((f - desde) / FPS - 0.5 / FPS, 0):.4f}", "-i", origen, "-frames:v", "1", "-vf", "scale=out_range=pc,format=yuvj444p", "-q:v", "2", "-update", "1", "-f", "image2", tmp], "fotograma"))
    render.limpiar_piezas(d)
    return ruta


def final(d, confirmado=False, bits=8, perfil=None, formato=None, **opciones):
    """La versión final (ver `_final`), con `bits` por color: 8 (H.264) o 10 (HEVC), y en el `formato` de FORMATOS (None, horizontal). El
    sonido solo no tiene color ni forma."""
    formato = formato or "horizontal"
    if formato not in FORMATOS:
        raise ValueError(f"formato no válido: {formato!r} (vale {', '.join(FORMATOS)})")
    if bits not in BITS:
        raise ValueError(f"bits no válidos: {bits!r} (vale {' o '.join(map(str, BITS))})")
    with render.a_bits(8 if perfil == "sonido" else bits), render.en_formato("horizontal" if perfil == "sonido" else formato):
        return _final(d, confirmado, perfil=perfil, **opciones)


def _final(d, confirmado=False, salida_dir=None, validar_mlt=True, progreso=None, perfil=None, alcance=None,
           extras=None, volumen=None):
    """La versión final en Montajes/<título>/ («<título> vN» siguiente libre). Se niega sin `confirmado`.
    `perfil`: "1080" (None) o "4k": el alto del máster; o "sonido": solo el sonido, en un .m4a, con los extras de EXTRAS_SONIDO. `extras`: de EXTRAS; None = previa, móvil y .mlt (lo de
    hoy) y, con perfil "4k", copia 1080p, capítulos y miniaturas. `copia1080` se ignora con el perfil 1080.
    `alcance`: None («todo»), {"tipo": "segmento", "id"} o {"tipo": "tramo", "desde", "hasta"} (segundos de la
    Línea); ver plan_alcance. En un parcial `capitulos` se ignora (con un aviso en `avisos`). Para si el pico real del máster pasa de −1 dBTP.
    `volumen`: de VOLUMENES; None o «normal», como sale de la mezcla.
    `progreso`: callable (evento: dict) -> None (pasos «segmento», «unir», «volumen», «copia1080», «previa», «movil», «mlt»,
    «capitulos», «subtitulos» y «miniaturas»).
    -> {version, rutas, pico_db, lufs, lra, dur_s, segmentos, mlt_validado (True, o None si no hay melt), perfil, extras
    y, si se pidieron, capitulos (texto) y miniaturas (rutas)}."""
    if confirmado is not True:
        raise SinConfirmar("la versión final solo se renderiza con confirmación explícita "
                           "(montador final --confirmado), después de revisar la versión en baja")
    if alcance in (None, "todo"):
        alcance = {"tipo": "todo"}
    elif not isinstance(alcance, dict) or alcance.get("tipo") not in ("todo", "segmento", "tramo"):
        raise ValueError(f"alcance no válido: {alcance!r} (vale todo, un segmento o un tramo)")
    nombre_perfil = perfil or "1080"
    if nombre_perfil not in PERFILES:
        raise ValueError(f"perfil no válido: {perfil!r} (vale {TEXTO_PERFILES})")
    if (volumen or "normal") not in VOLUMENES:
        raise ValueError(f"volumen no válido: {volumen!r} (vale {', '.join(VOLUMENES)})")
    pidieron_capitulos = extras is not None and "capitulos" in extras
    if extras is None:
        extras = {"4k": EXTRAS_4K, "sonido": ()}.get(perfil, EXTRAS_HOY)
    desconocidos = [e for e in extras if e not in EXTRAS]
    if desconocidos:
        raise ValueError(f"extra no válido: {', '.join(map(str, desconocidos))} (valen {', '.join(EXTRAS)})")
    extras = [e for e in ORDEN_EXTRAS if e in extras and not (e == "copia1080" and nombre_perfil == "1080")]
    solo_sonido = nombre_perfil == "sonido"
    if solo_sonido:
        extras = [e for e in extras if e in EXTRAS_SONIDO]
    if render.formato() != "horizontal":
        extras = [e for e in extras if e not in SIN_FORMATO]
    alto, techo = PERFILES[nombre_perfil]["alto"], render.techo(PERFILES[nombre_perfil]["alto"])
    p = proyecto.cargar(d)
    titulo = p["titulo"]
    plan = plan_alcance(p, frames_linea(d, p) if alcance["tipo"] != "todo" else (), alcance)
    parcial = plan["tipo"] != "todo"
    xs, p_unir = preparar(d, p, plan["ids"]), plan["p"]
    resultado = {}
    if parcial and "capitulos" in extras:
        extras = [e for e in extras if e != "capitulos"]
        if pidieron_capitulos:
            resultado["avisos"] = ["los capítulos no se hacen en una exportación parcial: se ignoran"]
    version = proyecto.siguiente_version(salida_dir, titulo)
    rutas = proyecto.rutas_salida(titulo, version, salida_dir, sufijo=plan["sufijo"] + (f" – {render.formato()}" if render.formato() != "horizontal" else ""), extras=extras, ext="m4a" if solo_sonido else "mp4")
    maestro = os.path.splitext(rutas["final"])[0] + ".mp4"      # donde se monta (un temporal suyo); la final, salvo si es solo el sonido
    proyecto.comprobar_libres(_planas(rutas))
    # la duración se conoce sin renderizar: los frames de cada segmento están en su EDL
    prevista, _, unida_f = piezas(p_unir, [(x, {"ruta": None, "frames": x["edl"]["frames"]}) for x in xs])
    # el tramo escribe sus piezas, los segmentos y la unión de la que se corta; de las demás tomas, nada
    espacio = lambda: comprobar_espacio([d, os.path.dirname(rutas["final"])], (unida_f if plan["tipo"] != "tramo" else 3 * plan["dur_f"]) / FPS, alto)
    try:
        espacio()
    except EspacioInsuficiente:                 # las piezas de otras exportaciones se pueden volver a hacer
        render.limpiar_piezas(d, 0)
        espacio()
    os.makedirs(os.path.join(d, ".cache"), exist_ok=True)
    barrer_restos(d)
    t0 = time.monotonic()
    render.mensaje(_texto_empieza(nombre_perfil, alcance, extras,
                                  {sg.get("id"): _titulo_segmento(sg) for sg in p["segmentos"] if sg.get("id")}))
    for a in resultado.get("avisos", []):
        render.mensaje(f"Aviso: {a}")
    if render.con_bateria():
        render.mensaje("El portátil no está enchufado: con la batería tarda bastante más")
    segs = _render_segmentos(d, xs, alto, progreso,
                             huecos=huecos_segmentos(p_unir, [x["seg"]["id"] for x in xs], p),
                             ventanas=[(0, 0)] * len(xs) if solo_sonido else _ventanas(plan, prevista) if plan["tipo"] == "tramo" else None)
    os.makedirs(os.path.dirname(rutas["final"]), exist_ok=True)
    if plan["tipo"] == "segmento":
        lista = piezas(p_unir, [(xs[0], {"ruta": segs[0][1]["ruta"], "frames": xs[0]["edl"]["frames"]})])[0]
        total_f = plan["dur_f"]
        tmp = render.temporal_junto(maestro)
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
            _un_segmento(segs[0][1]["ruta"], tmp, total_f, progreso)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
    elif plan["tipo"] == "tramo":
        if progreso:
            progreso({"paso": "unir"})
        interm = os.path.join(d, ".cache", "tramo.mp4")
        lista, _, tmp_interm = unir(d, p_unir, segs, interm, alto, progreso, techo=(),
                                    codif=render.intermedia(alto))
        total_f = plan["dur_f"]
        tmp = render.temporal_junto(maestro)
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
            if progreso:
                progreso({"paso": "recortar"})
            _recortar(tmp_interm, tmp, plan["off_f"], total_f, alto, techo, progreso)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        finally:
            if os.path.exists(tmp_interm):
                os.unlink(tmp_interm)
    else:
        if progreso:
            progreso({"paso": "unir"})
        lista, total_f, tmp = unir(d, p_unir, segs, maestro, alto, progreso, techo=techo)
    render.mensaje("Midiendo el sonido")
    sonido, objetivo = render.medir_sonido(tmp), VOLUMENES[volumen or "normal"]
    if objetivo is not None:
        if progreso:
            progreso({"paso": "volumen"})
        render.mensaje(f"Ajustando el volumen de {_coma(sonido['lufs'] or 0)} a {_coma(objetivo)} LUFS")
        sonido = _ajustar_volumen(tmp, objetivo, sonido, total_f, progreso)
    sonido = _bajar_pico(tmp, sonido, total_f, progreso)
    pico = _comprobar_pico(rutas["final"], tmp, sonido)
    render.mensaje(f"Volumen: {texto_volumen(sonido)}")
    if solo_sonido:
        tmp = _solo_el_sonido(tmp, render.temporal_junto(rutas["final"]))
    proyecto.mover_sin_pisar(tmp, rutas["final"])
    seg_render = time.monotonic() - t0          # solo render y unión: los extras no cuentan
    lista_unida = lista
    if plan["tipo"] == "tramo":
        lista = _recortar_lista(lista, plan["off_f"], total_f)
    validado = None
    total_s = total_f / FPS
    try:
        for extra in extras:
            if progreso:
                progreso({"paso": extra})
            if extra == "copia1080":
                recodificar(rutas["final"], rutas["copia1080"], *render.tamano(1080),
                            render.CODIFICACION[1080] + render.TECHO[1080] + COLOR_BT709, None,
                            progreso=progreso, total_s=total_s)
            elif extra in ("previa", "movil"):
                recodificar(rutas["final"], rutas[extra], *_medida(PREVIA if extra == "previa" else MOVIL),
                            progreso=progreso, total_s=total_s)
            elif extra == "mlt":
                tmp_mlt = render.temporal_junto(rutas["mlt"])
                if os.path.exists(tmp_mlt):
                    os.unlink(tmp_mlt)
                try:
                    mlt.escribir(d, segmentos_mlt(lista, rutas["final"]), tmp_mlt)
                    if validar_mlt and mlt.hay_melt():
                        mlt.validar(tmp_mlt)
                        validado = True
                    proyecto.mover_sin_pisar(tmp_mlt, rutas["mlt"])
                finally:
                    if os.path.exists(tmp_mlt):
                        os.unlink(tmp_mlt)
            elif extra == "capitulos":
                texto, avisos = capitulos(lista, FPS)
                _escribir_atomico(rutas["capitulos"], "".join(f"# Aviso: {a}\n" for a in avisos) + texto)
                resultado["capitulos"] = texto
                if avisos:                  # además de en el archivo, para que la interfaz y la CLI los muestren
                    resultado["avisos"] = resultado.get("avisos", []) + list(avisos)
                    for a in avisos:
                        render.mensaje(f"Aviso: {a}")
            elif extra == "subtitulos":
                rotulos = subtitulos.del_montaje(lista, {x["seg"]["id"]: x["edl"] for x in xs}, FPS)
                _escribir_atomico(rutas["subtitulos"], subtitulos.srt(rotulos))
                if not rotulos:
                    resultado["avisos"] = resultado.get("avisos", []) + ["no hay voces en lo exportado: el fichero de subtítulos está vacío"]
                    render.mensaje("Aviso: " + resultado["avisos"][-1])
            elif extra == "miniaturas":
                instantes = instantes_miniatura(lista_unida, {x["seg"]["id"]: x["edl"] for x in xs}, FPS,
                                                ventana=plan["ventana"])
                for ruta, t in zip(rutas["miniaturas"], instantes):
                    _escribir_atomico(ruta, hacer=lambda tmp, t=t: render.ffmpeg(
                        ["-ss", f"{t:.3f}", "-i", rutas["final"], "-frames:v", "1",
                         "-vf", "scale={}:{}:flags=lanczos,setsar=1".format(*_medida((1280, 720))), "-q:v", "3", tmp], f"miniatura {ruta}"))
                resultado["miniaturas"] = list(rutas["miniaturas"])
    except BaseException as e:
        e.incompleta = aviso_final_incompleto(rutas, perfil=nombre_perfil)   # lo lee `montador final --progreso`
        raise
    try:
        # solo una final completa y sin segmentos sacados de la caché: con alguno reutilizado el tiempo sería de
        # menos trabajo y falsearía la estimación del diálogo
        if not parcial and not solo_sonido and not any(i["reutilizado"] or i["aprovechadas"] for _, i in segs):
            _guardar_tiempo(d, clave_tiempo(nombre_perfil), seg_render, total_s)
    except OSError:
        pass                                # el tiempo es solo una estimación: no estropea una final hecha
    _terminado(t0, rutas["final"])
    return {"version": version, "rutas": rutas, "pico_db": pico, "lufs": sonido["lufs"], "lra": sonido["lra"], "dur_s": round(total_s, 3),
            "segmentos": _resumen(segs), "mlt_validado": validado, "perfil": nombre_perfil, "extras": extras,
            "alcance": plan["tipo"], **resultado}
