"""Lo que es del montaje entero, no de un clip: el nivel de cada pista (la música, las voces y el sonido ambiente) y las bandas de cine.

Van en proyecto.json: `mezcla` {musica, voz, ambiente}, en dB sobre como sale cada una con su nivelado automático (sin campo, 0; en el mínimo,
silencio), y `bandas`, la proporción de lo que se ve (2.39, 2.35…). Las voces son las de los clips, la apertura y la voz en off.
Cambiar un nivel no rehace la imagen: al exportar solo se vuelve a mezclar. mezcla.js hace lo mismo al reproducir.
"""
import math

PISTAS = ("musica", "voz", "ambiente")
MIN_DB, MAX_DB = -30.0, 6.0
BANDAS = (1.85, 2.0, 2.2, 2.35, 2.39)


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def invalida(m):
    """Texto del error si los niveles `m` no valen, o None."""
    if not isinstance(m, dict) or (raros := sorted(set(map(str, m)) - set(PISTAS))):
        return f"mezcla: hay {', '.join(PISTAS)}" if isinstance(m, dict) else "mezcla debe ser un objeto {pista: dB}"
    for k, v in m.items():
        if not (_num(v) and MIN_DB <= v <= MAX_DB):
            return f"mezcla: {k} debe ser un número entre {MIN_DB:g} (silencio) y {MAX_DB:g} dB"
    return None


def limpia(m):
    return {k: round(float(m[k]), 1) for k in PISTAS if _num((m or {}).get(k)) and round(float(m[k]), 1)}


def fundir(actual, cambios):
    """`actual` con `cambios` encima (None o 0 quitan el campo), limpia. ValueError si no vale."""
    if not isinstance(cambios, dict):
        raise ValueError("mezcla: los cambios deben ser un objeto {pista: dB}")
    res = {**(actual or {}), **cambios}
    res = {k: v for k, v in res.items() if v is not None}
    if error := invalida(res):
        raise ValueError(error)
    return limpia(res)


def filtro(m, pista):
    """El filtro que pone una pista a su nivel, con su coma detrás; "" si no cambia."""
    v = (m or {}).get(pista) or 0
    return "" if not v else "volume=0," if v <= MIN_DB else f"volume={v:g}dB,"


def banda_valida(v):
    return _num(v) and any(abs(v - b) < 1e-6 for b in BANDAS)


def bandas(v):
    """Los filtros que tapan de negro lo que sobra de un cuadro de 16:9 para que se vea a `v`:1. Recortar y volver a rellenar, y no dibujar encima:
    así vale igual con 10 bits. En posición par, por el color."""
    if not v:
        return []
    franja = f"2*round((ih-iw/{v:g})/4)"
    return [f"crop=iw:ih-2*{franja}:0:{franja}", "pad=iw:2*trunc(iw*9/32):0:(oh-ih)/2:color=black"]
