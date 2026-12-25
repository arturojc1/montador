"""Proxies ligeros (426×240) para previsualizar en equipos lentos: .cache/proxies-240/<mismo nombre que el normal>.mp4. Y las copias
mudas (<nombre>.mudo.mp4, junto a la suya) de lo que se reproduce: la misma imagen, sin la pista de sonido. Casi todos los clips van mudos
bajo la música, y descodificar y sincronizar un sonido que no se oye le cuesta a WebKit un tercio de lo que gasta reproduciendo."""
import os
import re
from concurrent.futures import ThreadPoolExecutor

from . import catalogo, elecciones

LIGERO_W, LIGERO_H = 426, 240
CARPETA = os.path.join(".cache", "proxies-240")
MUDO = ".mudo.mp4"
CON_MUDA = re.compile(r"(proxies|\.cache/(proxies-240|corregidos))/[^/\\]+(?<!\.mudo)\.mp4")


def dimensiones(e):
    """(ancho, alto) de la entrada del catálogo según su `resolucion` («5120x3840») y su rotación, o (None, None)."""
    m = re.fullmatch(r"(\d+)x(\d+)", str(e.get("resolucion") or ""))
    if not m:
        return None, None
    w, h = int(m.group(1)), int(m.group(2))
    return (h, w) if abs(int(e.get("rotacion") or 0)) % 180 == 90 else (w, h)


def aspecto(e):
    """ancho/alto de la imagen del clip, o None si no se sabe."""
    w, h = dimensiones(e)
    return w / h if w and h else None


def _destino_rel(proxy_rel):
    return os.path.join(CARPETA, os.path.basename(proxy_rel))


def _candidatas(d, entradas):
    """[(entrada, ruta relativa del proxy normal)] de las entradas que tienen proxy en disco."""
    res = []
    for e in entradas:
        if e.get("tipo") != "video":
            continue
        rel = elecciones._proxy(d, e)
        if rel:
            res.append((e, rel))
    return res


def ruta_ligero(d, e):
    """Ruta relativa a `d` del proxy ligero de la entrada si existe y es más reciente que el original; si no, None."""
    rel = elecciones._proxy(d, e)
    if not rel:
        return None
    ligero = _destino_rel(rel)
    destino = os.path.join(d, ligero)
    origenes = [e["ruta"]] if e.get("ruta") else []
    origenes.append(os.path.join(d, rel))             # el ligero sale del proxy normal: si éste es más nuevo, está viejo
    return ligero if catalogo._al_dia(destino, origenes) else None


def ligeros(d, progreso=None):
    """Crea los proxies ligeros que faltan o son más viejos que su original (se hacen a partir del proxy normal).
    `progreso`: callable (evento: dict) -> None, con {"paso": "proxy", "i", "n", "id"} antes de cada uno.
    -> {"hechos": int, "saltados": int, "fallos": [str]}."""
    entradas = catalogo.cargar(d)
    cands = _candidatas(d, entradas)
    os.makedirs(os.path.join(d, CARPETA), exist_ok=True)
    hechos, saltados, fallos = 0, 0, []
    for k, (e, rel) in enumerate(cands, 1):
        if ruta_ligero(d, e):
            saltados += 1
            continue
        if progreso:
            progreso({"paso": "proxy", "i": k, "n": len(cands), "id": e["id"]})
        args = ["-i", os.path.join(d, rel), "-map", "0:v:0", "-map", "0:a:0?",
                "-vf", catalogo._escala(LIGERO_W, LIGERO_H), "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "30", "-bf", "0", "-g", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k",
                "-ac", "2", "-movflags", "+faststart", "-map_metadata", "-1"]
        try:
            catalogo._ffmpeg_a(os.path.join(d, _destino_rel(rel)), args)
            hechos += 1
        except RuntimeError as err:
            fallos.append(f"{e.get('archivo') or e['id']}: {err}")
    return {"hechos": hechos, "saltados": saltados, "fallos": fallos}


def muda(d, rel):
    """La ruta relativa de la copia sin sonido de `rel` (un proxy o una copia corregida), hecha si falta: es el mismo vídeo, sin
    recodificar. None si `rel` no está o no se pudo hacer."""
    if not isinstance(rel, str) or not CON_MUDA.fullmatch(rel) or not os.path.isfile(os.path.join(d, rel)):
        return None
    destino = rel.removesuffix(".mp4") + MUDO
    if not catalogo._al_dia(os.path.join(d, destino), [os.path.join(d, rel)]):
        try:
            catalogo._ffmpeg_a(os.path.join(d, destino), ["-i", os.path.join(d, rel), "-map", "0:v:0", "-c", "copy", "-movflags", "+faststart", "-map_metadata", "-1"])
        except (RuntimeError, OSError):
            return None
    return destino


def mudas(d, rutas):
    """{ruta: su copia sin sonido, o None}."""
    with ThreadPoolExecutor(2) as ex:
        return dict(zip(rutas, ex.map(lambda r: muda(d, r), rutas)))
