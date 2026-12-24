"""La velocidad de un clip: 1 es la suya, 2 el doble de rápido, 0.5 cámara lenta.

El campo `velocidad` de un trozo o de una toma solo se guarda si no es 1. Sus `entrada_s` y `salida_s` son siempre segundos del
original; lo que dura en el montaje es ese rango partido por la velocidad (`largo`).

El campo `rampa` ({forma, cantidad}) hace que la velocidad cambie dentro del clip: acelera, frena, o va más lento o más rápido en
medio. `velocidad` sigue siendo la media, así que ni la duración ni el trozo de vídeo cambian; solo cambia a qué segundo del original
toca cada instante (`recorrido`). Es de la imagen: el sonido de ambiente va a la media, y un clip con voz no la usa.
"""
import math

MIN, MAX = 0.25, 8.0
# (signo, vueltas) de la velocidad a lo largo del clip: 1 + signo·k·cos(vueltas·π·u), que de media es 1
FORMAS = {"acelera": (-1, 1), "frena": (1, 1), "lento_en_medio": (1, 2), "rapido_en_medio": (-1, 2)}
CANTIDAD = 60                 # la que tiene una rampa si no se dice otra (de 1 a 100)
FUERZA = 0.85                 # k con cantidad 100: lo más lento va al 15 % de la media y lo más rápido al 185 %
TRAMOS = 32                   # los trozos rectos con los que se lo damos a ffmpeg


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


def rampa_invalida(r):
    """Texto del error si la rampa `r` no vale, o None."""
    if not isinstance(r, dict) or r.get("forma") not in FORMAS or set(r) - {"forma", "cantidad"}:
        return f"rampa debe llevar «forma» ({', '.join(FORMAS)}) y, si acaso, «cantidad»"
    c = r.get("cantidad", CANTIDAD)
    if isinstance(c, bool) or not isinstance(c, (int, float)) or not 1 <= c <= 100:
        return "rampa: la cantidad debe ser un número entre 1 y 100"
    return None


def _fuerza(r):
    return FUERZA * r.get("cantidad", CANTIDAD) / 100


def recorrido(r, u):
    """Qué parte del trozo de vídeo (0 a 1) se ha visto en la parte `u` (0 a 1) del clip. Como en estudio.js."""
    if not r or not 0 < u < 1:
        return u
    signo, n = FORMAS[r["forma"]]
    return u + signo * _fuerza(r) * math.sin(n * math.pi * u) / (n * math.pi)


def _reloj(v, rampa):
    """La expresión de setpts que pone la imagen a su velocidad. `rampa`: None o (rampa, segundo del vídeo leído en que empieza la
    toma, lo que dura en el montaje); fuera de la toma se va a la media."""
    if not rampa:
        return f"setpts=PTS/{v:g}"
    r, ini, dur = rampa
    xs = [ini + recorrido(r, i / TRAMOS) * dur * v for i in range(TRAMOS + 1)]
    partes = [f"min(T,{ini:.5f})/{v:g}", f"max(T-{xs[-1]:.5f},0)/{v:g}"]
    partes += [f"clip(T-{a:.5f},0,{b - a:.5f})*{dur / TRAMOS / (b - a):.6f}" for a, b in zip(xs, xs[1:])]
    return f"setpts='({'+'.join(partes)})/TB'"


def mezcla(v, fps_origen, fps):
    """True si a esa velocidad el original no da para `fps` fotogramas por segundo: hay que mezclar los vecinos, o iría a saltos."""
    return v < 1 and (fps_origen or fps) * v < fps - 0.5


def filtros_video(v, fps_origen, fps, rampa=None):
    """(antes, después) de dar tamaño a la imagen: los filtros que la ponen a su velocidad y a `fps`. Mezclar fotogramas cuesta
    mucho en imágenes grandes: va después. `rampa`: ver `_reloj`."""
    if v == 1 and not rampa:
        return [f"fps={fps}"], []
    lento = v * (1 - _fuerza(rampa[0])) if rampa else v
    if mezcla(lento, fps_origen, fps):
        return [_reloj(v, rampa)], [f"framerate=fps={fps}:interp_start=0:interp_end=255:scene=100"]
    return [_reloj(v, rampa), f"fps={fps}"], []


def filtros_audio(v):
    """Los filtros que ponen el sonido a esa velocidad sin cambiarle el tono."""
    res = []
    while v < 0.5:                # atempo no baja de la mitad de una vez
        res.append("atempo=0.5")
        v /= 0.5
    return res + ([f"atempo={v:g}"] if v != 1 else [])
