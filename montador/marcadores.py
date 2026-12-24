"""Marcadores: notas con color en un instante de un clip o de una foto, para acordarse de algo mientras se monta.

`marcadores` de un trozo (o de los efectos de una foto): [{"s", "texto"?, "color"?}]. `s` es el segundo del original en un clip y los
segundos desde que aparece en una foto: así van con lo que señalan aunque el clip se mueva, se recorte o cambie de velocidad. Uno que se
queda fuera del recorte no se ve, pero no se pierde. No cambian nada del vídeo (la huella del montaje no los cuenta).
"""
import math

COLORES = ("azul", "verde", "amarillo", "rojo", "morado")
DEFECTO = "azul"
MAX, MAX_TEXTO = 50, 300
JUNTOS_S = 0.02              # dos marcadores más cerca que esto son el mismo


def _numero(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def invalido(v):
    """Texto del error si `v` no vale como `marcadores`, o None."""
    if not isinstance(v, list) or len(v) > MAX:
        return f"marcadores debe ser una lista de como mucho {MAX}"
    for m in v:
        if not isinstance(m, dict) or set(m) - {"s", "texto", "color"} or not _numero(m.get("s")) or m["s"] < 0:
            return "marcadores: cada uno lleva s (segundos, 0 o más) y, si quieres, texto y color"
        if "texto" in m and not (isinstance(m["texto"], str) and len(m["texto"]) <= MAX_TEXTO):
            return f"marcadores: el texto tiene como mucho {MAX_TEXTO} letras"
        if "color" in m and (not isinstance(m["color"], str) or m["color"] not in COLORES):
            return f"marcadores: el color debe ser uno de {', '.join(COLORES)}"
    return None


def limpio(v):
    """Ordenados y sin lo que no dice nada (un texto vacío, el color de siempre)."""
    res = []
    for m in sorted(v, key=lambda m: m["s"]):
        x = {"s": round(float(m["s"]), 3)}
        if (m.get("texto") or "").strip():
            x["texto"] = " ".join(m["texto"].split())
        if m.get("color") and m["color"] != DEFECTO:
            x["color"] = m["color"]
        res.append(x)
    return res


def en(v, s):
    """El marcador que hay en `s`, o None."""
    return next((m for m in v or () if abs(m["s"] - s) <= JUNTOS_S), None)


def poner(v, s, texto=None, color=None):
    """`v` con uno en `s`: nuevo, o el que ya había con lo que se da cambiado."""
    m = dict(en(v, s) or {"s": s})
    m.update({k: x for k, x in (("texto", texto), ("color", color)) if x is not None})
    return limpio([x for x in v or () if abs(x["s"] - s) > JUNTOS_S] + [m])


def quitar(v, s=None):
    """`v` sin el de `s`, o sin ninguno."""
    return [] if s is None else [x for x in v or () if abs(x["s"] - s) > JUNTOS_S]


def partir(v, corte):
    """(los de antes de `corte`, los de después): al dividir un clip, cada uno va con su mitad."""
    return [m for m in v if m["s"] < corte], [m for m in v if m["s"] >= corte]
