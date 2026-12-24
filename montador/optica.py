"""Corrección óptica de un clip: estabilizar la imagen y enderezar el gran angular (ojo de pez).

El campo `optica` de un trozo es un dict con solo lo que no es neutro:
  estabilizar          0 a 100: cuánto se suaviza el movimiento de la cámara (recorta un poco los bordes)
  lente                0 a 100: cuánto se endereza la curvatura del gran angular (recorta las esquinas)

Estabilizar son dos pasadas de vid.stab: la primera mide el movimiento y la segunda mueve la imagen. El suavizado y el recorte
dependen de los fotogramas que se miran, así que la vista previa y el montaje miran el mismo rango (`ventana`): lo que se ve es
lo que sale. La página endereza el gran angular en el fotograma parado con la misma fórmula (color.js, `enderezar`).
"""
import math
import os
import re
import subprocess
import tempfile

RANGOS = {"estabilizar": (0.0, 100.0), "lente": (0.0, 100.0)}
CAMPOS = tuple(RANGOS)
K1, K2 = -0.30, -0.03     # la distorsión que quita `lente` a 100 (radio: 1 en la esquina de la imagen)
MARGEN_S = 1.0            # la página arranca cada clip un poco antes de su entrada
PASO_S = 2                # la ventana va en segundos pares: recortar un poco no la cambia
ALTO_MEDIDA = 1080        # el movimiento no se mide en imágenes más altas: cuesta mucho y no gana nada


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def invalido(o):
    """Texto del error si la corrección `o` no vale, o None."""
    if not isinstance(o, dict):
        return "optica debe ser un objeto con las correcciones"
    raros = sorted(set(map(str, o)) - set(CAMPOS))
    if raros:
        return f"optica: no existe {', '.join(raros)} (hay {', '.join(CAMPOS)})"
    for k, (a, b) in RANGOS.items():
        if k in o and not (_num(o[k]) and a <= o[k] <= b):
            return f"optica: {k} debe ser un número entre {a:g} y {b:g}"
    return None


def limpio(o):
    """La corrección sin lo neutro; {} si no queda nada."""
    res = {}
    for k in CAMPOS:
        v = round(float(o.get(k) or 0), 2)
        if v:
            res[k] = int(v) if v == int(v) else v
    return res


def fundir(actual, cambios):
    """`actual` con `cambios` encima (None quita el campo), limpio. ValueError si no vale."""
    res = {k: v for k, v in {**(actual or {}), **cambios}.items() if v is not None}
    error = invalido(res)
    if error:
        raise ValueError(error)
    return limpio(res)


def ventana(entrada_s, salida_s, dur=None, v=1):
    """(desde, hasta) en s: el rango del clip que cubre la copia corregida de una toma y en el que se mide su movimiento."""
    margen = MARGEN_S * max(v, 1)          # a cámara rápida (velocidad `v`), el mismo rato son más segundos de vídeo
    a = max(math.floor((entrada_s - margen) / PASO_S) * PASO_S, 0)
    b = math.ceil((salida_s + margen) / PASO_S) * PASO_S
    return a, min(b, dur) if dur else b


def filtros_lente(o):
    """Los filtros que enderezan la imagen entera (sin recortar ni bandas). [] sin corrección."""
    k = ((o or {}).get("lente") or 0) / 100
    return [f"lenscorrection=k1={K1 * k:.5f}:k2={K2 * k:.5f}:i=bilinear"] if k else []


def medir(args, filtros, carpeta, hilos=()):
    """Primera pasada: mide el movimiento de lo que dan `args` (la entrada de ffmpeg) y `filtros`. -> ruta del fichero."""
    fd, trf = tempfile.mkstemp(prefix="mov_", suffix=".trf", dir=carpeta)
    os.close(fd)
    r = subprocess.run(["nice", "-n", "10", "ffmpeg", "-hide_banner", "-nostdin", "-v", "error", *hilos, *args, "-an", "-vf",
                        ",".join([*filtros, f"vidstabdetect=shakiness=6:accuracy=15:result='{trf}'"]), "-f", "null", "-"],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0 or os.path.getsize(trf) == 0:
        raise RuntimeError((r.stderr.strip().splitlines() or ["no se pudo medir el movimiento"])[-1])
    return trf


_LM = re.compile(r"\(LM (-?\d+) (-?\d+) (-?\d+) (-?\d+) (-?\d+) ")


def ampliar(trf, k):
    """Pasa el fichero medido en una imagen `k` veces más pequeña a la escala de la que se va a mover (son píxeles)."""
    if k == 1:
        return trf
    with open(trf, encoding="ascii") as f:
        texto = f.read()
    with open(trf, "w", encoding="ascii") as f:
        f.write(_LM.sub(lambda m: "(LM " + " ".join(str(round(int(x) * k)) for x in m.groups()) + " ", texto))
    return trf


def filtro_mover(o, trf, ancho, fps):
    """Segunda pasada: el filtro que mueve la imagen, de `ancho` px, según lo medido. Lo que se puede mover está acotado, y con
    ello el recorte: como mucho un 16 % a 100."""
    k = o["estabilizar"] / 100
    # `copy`: vidstabtransform escribe en el fotograma que recibe; si es del decodificador, rompe los siguientes
    return (f"copy,vidstabtransform=input='{trf}':smoothing={max(round(fps * (0.2 + 1.0 * k)), 1)}:maxshift={round(ancho * (0.015 + 0.05 * k))}"
            f":maxangle={0.01 + 0.03 * k:.3f}:optzoom=1:interpol=bicubic")
