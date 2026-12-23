"""Copias corregidas para la vista previa: el trozo del proxy que usa una toma, con su corrección de color y de sonido ya
puesta, en .cache/corregidos/. Reproducirlas cuesta lo mismo que un proxy, así que corregir no quita fluidez.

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

from . import audio, color, elecciones, proxies

VERSION = 1
CARPETA = os.path.join(".cache", "corregidos")
MARGEN_S = 1.0            # la página arranca cada clip un poco antes de su entrada
PASO_S = 2                # el rango se redondea a segundos pares: recortar un poco no obliga a rehacer la copia
TOPE_BYTES = 2 * 1024 ** 3
FOTOGRAMA_LADO = 768
_CERROJO = threading.Lock()


def _correccion(t):
    """{color, audio} de la toma o foto que cambian algo, o {}."""
    res = {}
    c = color.limpio(t["color"]) if t.get("color") else {}
    a = audio.limpio(t["audio"]) if t.get("audio") else {}
    if c:
        res["color"] = c
    if a:
        res["audio"] = a
    return res


def _huella(d, rel, resto):
    st = os.stat(os.path.join(d, rel))
    return hashlib.sha256(json.dumps([VERSION, rel, st.st_size, st.st_mtime_ns, resto], sort_keys=True).encode()).hexdigest()[:20]


def _rango(toma, dur):
    a = max(math.floor((toma["entrada_s"] - MARGEN_S) / PASO_S) * PASO_S, 0)
    b = math.ceil((toma["salida_s"] + MARGEN_S) / PASO_S) * PASO_S
    return a, min(b, dur) if dur else b


def _origen(d, e, ligero):
    return (proxies.ruta_ligero(d, e) if ligero else None) or elecciones._proxy(d, e)


def plan(d, e, toma, ligero=False):
    """{rel, desde_s, hasta_s, origen, correccion} de la copia corregida de la toma, exista o no; None si la toma no tiene
    correcciones o el clip no tiene proxy."""
    cor = _correccion(toma)
    origen = _origen(d, e, ligero) if cor and e else None
    if not origen:
        return None
    a, b = _rango(toma, e.get("duracion_s"))
    h = _huella(d, origen, [a, b, cor])
    return {"rel": os.path.join(CARPETA, h + ".mp4"), "desde_s": a, "hasta_s": b, "origen": origen, "correccion": cor}


def _usar(ruta):
    """True si la copia existe; la marca como usada (una vez al día basta) para que la poda se lleve antes las viejas."""
    try:
        st = os.stat(ruta)
        if time.time() - st.st_mtime > 86400:
            os.utime(ruta)
        return st.st_size > 0
    except OSError:
        return False


def estado(d, e, toma):
    """Para la línea: {normal, ligera: ruta o None si falta hacerla, desde_s}; None sin correcciones."""
    p = plan(d, e, toma)
    if p is None:
        return None
    q = plan(d, e, toma, ligero=True)
    return {"normal": p["rel"] if _usar(os.path.join(d, p["rel"])) else None,
            "ligera": q["rel"] if _usar(os.path.join(d, q["rel"])) else None, "desde_s": p["desde_s"]}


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
    """Deja la carpeta en TOPE_BYTES borrando lo que hace más que no se usa; y los restos de una copia interrumpida."""
    vivos = []
    for f in os.scandir(carpeta):
        st = f.stat()
        if f.name.startswith(".en_curso."):
            if time.time() - st.st_mtime > 3600:
                os.unlink(f.path)
        elif f.path != salvo:
            vivos.append((st.st_mtime, st.st_size, f.path))
    total = sum(x[1] for x in vivos) + os.path.getsize(salvo)
    for _, tam, ruta in sorted(vivos):
        if total <= TOPE_BYTES:
            break
        os.unlink(ruta)
        total -= tam


def hacer(d, e, toma, ligero=False):
    """La copia corregida de la toma, hecha si falta: {ruta, desde_s}. None si no hay nada que corregir."""
    p = plan(d, e, toma, ligero)
    if p is None:
        return None
    destino = os.path.join(d, p["rel"])
    with _CERROJO:                         # de una en una: la edición no compite con ella
        if not _usar(destino):
            alto = proxies.LIGERO_H if ligero else 432
            cor = p["correccion"]
            vf, af = color.filtros(cor.get("color"), alto), audio.filtros(cor.get("audio"))
            _ffmpeg(destino, ["-threads", "2", "-ss", f"{p['desde_s']:g}", "-i", os.path.join(d, p["origen"]),
                              "-t", f"{p['hasta_s'] - p['desde_s']:.3f}", "-map", "0:v:0", "-map", "0:a:0?",
                              *(["-vf", ",".join(vf)] if vf else []), *(["-af", ",".join(af)] if af else []),
                              "-c:v", "libx264", "-preset", "superfast", "-crf", "21", "-bf", "0", "-g", "12",
                              "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                              "-color_range", "tv", "-threads", "3", "-c:a", "aac", "-b:a", "128k", "-ac", "2",
                              "-movflags", "+faststart", "-map_metadata", "-1"])
            _podar(os.path.dirname(destino), destino)
    return {"ruta": p["rel"], "desde_s": p["desde_s"]}


# --- fotos ----------------------------------------------------------------------------------------------------------------

def plan_foto(d, fid, c):
    """Ruta relativa de la vista corregida de la foto `fid` (su vista tiene que existir); None sin corrección."""
    c = color.limpio(c) if c else {}
    vista = os.path.join("vistas", fid + ".jpg")
    if not c or not os.path.isfile(os.path.join(d, vista)):
        return None
    return os.path.join(CARPETA, _huella(d, vista, [c]) + ".jpg")


def estado_foto(d, fid, c):
    rel = plan_foto(d, fid, c)
    return rel if rel and _usar(os.path.join(d, rel)) else None


def hacer_foto(d, fid, c):
    """La vista corregida de la foto, hecha si falta: {ruta} o None sin corrección."""
    rel = plan_foto(d, fid, c)
    if rel is None:
        return None
    destino = os.path.join(d, rel)
    with _CERROJO:
        if not _usar(destino):
            _ffmpeg(destino, ["-i", os.path.join(d, "vistas", fid + ".jpg"), "-frames:v", "1", "-vf",
                              ",".join(color.filtros_foto(color.limpio(c), 900) + ["format=yuvj420p"]), "-q:v", "3", "-update", "1"])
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
