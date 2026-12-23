"""La velocidad de un clip: 1 es la suya, 2 el doble de rápido, 0.5 cámara lenta.

El campo `velocidad` de un trozo o de una toma solo se guarda si no es 1. Sus `entrada_s` y `salida_s` son siempre segundos del
original; lo que dura en el montaje es ese rango partido por la velocidad (`largo`).
"""
import math

MIN, MAX = 0.25, 8.0


def de(t):
    """La velocidad de un trozo o una toma."""
    return float(t.get("velocidad") or 1)


def largo(t):
    """Lo que dura en el montaje el rango de un trozo o una toma, en s."""
    return (t["salida_s"] - t["entrada_s"]) / de(t)


def invalida(v):
    """Texto del error si `v` no vale, o None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not MIN <= v <= MAX:
        return f"velocidad debe ser un número entre {MIN:g} y {MAX:g} (1 es la normal)"
    return None


def mezcla(v, fps_origen, fps):
    """True si a esa velocidad el original no da para `fps` fotogramas por segundo: hay que mezclar los vecinos, o iría a saltos."""
    return v < 1 and (fps_origen or fps) * v < fps - 0.5


def filtros_video(v, fps_origen, fps):
    """(antes, después) de dar tamaño a la imagen: los filtros que la ponen a su velocidad y a `fps`. Mezclar fotogramas cuesta
    mucho en imágenes grandes: va después."""
    if v == 1:
        return [f"fps={fps}"], []
    if mezcla(v, fps_origen, fps):
        return [f"setpts=PTS/{v:g}"], [f"framerate=fps={fps}:interp_start=0:interp_end=255:scene=100"]
    return [f"setpts=PTS/{v:g}", f"fps={fps}"], []


def filtros_audio(v):
    """Los filtros que ponen el sonido a esa velocidad sin cambiarle el tono."""
    res = []
    while v < 0.5:                # atempo no baja de la mitad de una vez
        res.append("atempo=0.5")
        v /= 0.5
    return res + ([f"atempo={v:g}"] if v != 1 else [])
