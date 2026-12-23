"""Corrección de color de un clip o de una foto: los parámetros, su fórmula y la LUT que la lleva a ffmpeg.

Todo lo que cambia el color se resume en una función r,g,b -> r,g,b que se muestrea en una LUT 3D (`lut3d` de ffmpeg).
La página (estudio_web/color.js) tiene la misma función para enseñar el ajuste al momento: si se toca aquí, se toca allí
(tests/test_color.py compara las dos).

El campo `color` de un trozo o de una foto es un dict con solo lo que no es neutro:
  exposicion           −2 a 2 (pasos de diafragma)
  contraste, luces, sombras, temperatura, tinte, saturacion, intensidad   −100 a 100
  ruedas               {sombras | medios | luces: [x, y, nivel]} de −1 a 1 (x, y: el punto dentro de la rueda)
  curva                [[x, y], ...] de 2 a 8 puntos de 0 a 1, con x creciente (curva maestra)
  look, look_pct       un aspecto de LOOKS y su intensidad (0 a 100; sin campo, 100)
  nitidez, ruido       0 a 100: enfoque y reducción de ruido (no van en la LUT)
"""
import atexit
import hashlib
import json
import math
import os
import shutil
import tempfile

RANGOS = {"exposicion": (-2.0, 2.0), "contraste": (-100.0, 100.0), "luces": (-100.0, 100.0),
          "sombras": (-100.0, 100.0), "temperatura": (-100.0, 100.0), "tinte": (-100.0, 100.0),
          "saturacion": (-100.0, 100.0), "intensidad": (-100.0, 100.0), "nitidez": (0.0, 100.0), "ruido": (0.0, 100.0)}
RUEDAS = ("sombras", "medios", "luces")
MAX_PUNTOS = 8
LOOK_PCT_DEFECTO = 100
# los aspectos son correcciones ya hechas, con los mismos parámetros
LOOKS = {
    "cine": {"nombre": "Cine", "color": {"contraste": 14, "saturacion": -8, "luces": -12, "ruedas": {
        "sombras": [0.18, -0.16, 0.0], "luces": [-0.14, 0.12, 0.0]}}},
    "calido": {"nombre": "Cálido", "color": {"temperatura": 28, "contraste": 6, "intensidad": 15}},
    "frio": {"nombre": "Frío", "color": {"temperatura": -28, "contraste": 8, "saturacion": -6}},
    "vivo": {"nombre": "Vivo", "color": {"contraste": 16, "saturacion": 14, "intensidad": 30}},
    "pelicula": {"nombre": "Película", "color": {"saturacion": -18, "temperatura": 8, "curva": [
        [0, 0.07], [0.25, 0.25], [0.75, 0.79], [1, 0.95]]}},
    "atardecer": {"nombre": "Atardecer", "color": {"temperatura": 38, "tinte": 12, "intensidad": 20, "luces": -15}},
    "noche": {"nombre": "Noche", "color": {"exposicion": -0.35, "temperatura": -40, "saturacion": -20, "contraste": 12}},
    "bn": {"nombre": "Blanco y negro", "color": {"saturacion": -100, "contraste": 18}},
}
CAMPOS = tuple(RANGOS) + ("ruedas", "curva", "look", "look_pct")
FUERA_DE_LUT = ("nitidez", "ruido")
TAMANO_LUT = 33
PIVOTE = 0.435            # el gris del que se separan (o al que se acercan) claros y oscuros con el contraste
LR, LG, LB = 0.2126, 0.7152, 0.0722       # luma bt709


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


# --- validar y limpiar ----------------------------------------------------------------------------------------------

def invalido(c):
    """Texto del error si la corrección `c` no vale, o None."""
    if not isinstance(c, dict):
        return "color debe ser un objeto con las correcciones"
    raros = sorted(set(map(str, c)) - set(CAMPOS))
    if raros:
        return f"color: no existe {', '.join(raros)} (hay {', '.join(CAMPOS)})"
    for k, (a, b) in RANGOS.items():
        if k in c and not (_num(c[k]) and a <= c[k] <= b):
            return f"color: {k} debe ser un número entre {a:g} y {b:g}"
    if "ruedas" in c:
        r = c["ruedas"]
        if not isinstance(r, dict) or set(r) - set(RUEDAS):
            return f"color: ruedas debe ser un objeto con {', '.join(RUEDAS)}"
        for k, v in r.items():
            if not (isinstance(v, (list, tuple)) and len(v) == 3 and all(_num(x) and -1 <= x <= 1 for x in v)):
                return f"color: la rueda de {k} debe ser [x, y, nivel], cada uno de −1 a 1"
    if "curva" in c:
        p = c["curva"]
        if not (isinstance(p, (list, tuple)) and 2 <= len(p) <= MAX_PUNTOS
                and all(isinstance(q, (list, tuple)) and len(q) == 2 and all(_num(x) and 0 <= x <= 1 for x in q) for q in p)
                and all(b[0] - a[0] >= 0.01 - 1e-9 for a, b in zip(p, p[1:]))):
            return (f"color: la curva son de 2 a {MAX_PUNTOS} puntos [x, y] de 0 a 1, con x creciente "
                    "(al menos 0,01 entre puntos)")
    if "look" in c and not (isinstance(c["look"], str) and c["look"] in LOOKS):
        return f"color: el aspecto debe ser uno de {', '.join(LOOKS)}"
    if "look_pct" in c and not (_num(c["look_pct"]) and 0 <= c["look_pct"] <= 100):
        return "color: look_pct debe ser un número entre 0 y 100"
    return None


def _corto(x, n=3):
    x = round(float(x), n)
    return int(x) if x == int(x) else x


def limpio(c):
    """La corrección sin lo neutro (deslizadores a 0, ruedas centradas, curva recta); {} si no queda nada."""
    res = {}
    for k in RANGOS:
        if k in c and _corto(c[k]) != 0:
            res[k] = _corto(c[k])
    ruedas = {k: [_corto(x) for x in c["ruedas"][k]] for k in RUEDAS if k in (c.get("ruedas") or {})}
    ruedas = {k: v for k, v in ruedas.items() if any(v)}
    if ruedas:
        res["ruedas"] = ruedas
    if c.get("curva"):
        p = [[_corto(x), _corto(y)] for x, y in c["curva"]]
        # recta solo si todos los puntos están en la diagonal y llega de un extremo al otro
        if not (all(abs(x - y) < 1e-9 for x, y in p) and p[0][0] == 0 and p[-1][0] == 1):
            res["curva"] = p
    if c.get("look") and c.get("look_pct", LOOK_PCT_DEFECTO) != 0:
        res["look"] = c["look"]
        if _corto(c.get("look_pct", LOOK_PCT_DEFECTO)) != LOOK_PCT_DEFECTO:
            res["look_pct"] = _corto(c["look_pct"])
    return res


def fundir(actual, cambios):
    """`actual` con `cambios` encima (None quita el campo; en `ruedas`, rueda a rueda), limpio."""
    res = dict(actual or {})
    for k, v in cambios.items():
        if v is None:
            res.pop(k, None)
            if k == "look":
                res.pop("look_pct", None)
        elif k == "ruedas" and isinstance(v, dict):
            r = dict(res.get("ruedas") or {})
            for kk, vv in v.items():
                if vv is None:
                    r.pop(kk, None)
                else:
                    r[kk] = vv
            res["ruedas"] = r
        else:
            res[k] = v
    error = invalido(res)
    if error:
        raise ValueError(error)
    return limpio(res)


# --- la fórmula (la misma que color.js) -------------------------------------------------------------------------------

def _pendientes(p):
    """Pendientes de Fritsch-Carlson: la curva pasa por los puntos sin ondular entre ellos."""
    n = len(p)
    d = [(p[i + 1][1] - p[i][1]) / (p[i + 1][0] - p[i][0]) for i in range(n - 1)]
    m = [d[0]] + [0.0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2 for i in range(1, n - 1)] + [d[-1]]
    for i in range(n - 1):
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / d[i], m[i + 1] / d[i]
        s = a * a + b * b
        if s > 9:
            t = 3 / math.sqrt(s)
            m[i], m[i + 1] = t * a * d[i], t * b * d[i]
    return m


def _curva(p, m, x):
    if x <= p[0][0]:
        return p[0][1]
    if x >= p[-1][0]:
        return p[-1][1]
    i = 0
    while x > p[i + 1][0]:
        i += 1
    h = p[i + 1][0] - p[i][0]
    t = (x - p[i][0]) / h
    t2, t3 = t * t, t * t * t
    return ((2 * t3 - 3 * t2 + 1) * p[i][1] + (t3 - 2 * t2 + t) * h * m[i]
            + (-2 * t3 + 3 * t2) * p[i + 1][1] + (t3 - t2) * h * m[i + 1])


def _rgb_rueda(v):
    """El desplazamiento de cada canal del punto de una rueda: rojo arriba, verde abajo a la izquierda, azul abajo a la
    derecha (suman 0: la rueda tiñe, el nivel aclara)."""
    x, y = v[0], v[1]
    return (y, -0.8660254 * x - 0.5 * y, 0.8660254 * x - 0.5 * y)


def funcion(c):
    """La función (r, g, b) -> (r, g, b), de 0 a 1, de la corrección `c` (sin nitidez ni ruido)."""
    ev = c.get("exposicion", 0)
    te, ti = c.get("temperatura", 0) / 100, c.get("tinte", 0) / 100
    gr, gg, gb = 2 ** (0.35 * te), 2 ** (-0.25 * ti), 2 ** (-0.35 * te)
    y = LR * gr + LG * gg + LB * gb                    # cambiar el tono no aclara ni oscurece
    k = (2 ** ev) / y
    mul = [(g * k) ** (1 / 2.2) for g in (gr, gg, gb)]  # ganancias en luz lineal, ya pasadas a gamma
    ruedas = c.get("ruedas") or {}
    so, me, lu = (ruedas.get(n) or (0, 0, 0) for n in RUEDAS)
    lift = [0.25 * o + 0.25 * so[2] for o in _rgb_rueda(so)]
    gama = [2 ** -(0.5 * o + me[2]) for o in _rgb_rueda(me)]
    gain = [1 + 0.5 * o + 0.5 * lu[2] for o in _rgb_rueda(lu)]
    con = 2 ** (c.get("contraste", 0) / 100)
    hl, sh = 0.9 * c.get("luces", 0) / 100, 0.9 * c.get("sombras", 0) / 100
    puntos = c.get("curva")
    pend = _pendientes(puntos) if puntos else None
    sat, viva = 1 + c.get("saturacion", 0) / 100, c.get("intensidad", 0) / 100
    look = funcion(LOOKS[c["look"]]["color"]) if c.get("look") else None
    mezcla = c.get("look_pct", LOOK_PCT_DEFECTO) / 100

    def f(r, g, b):
        v = [r, g, b]
        for i in range(3):
            x = v[i] * mul[i]
            x = x * gain[i] + lift[i] * (1 - x)
            x = x ** gama[i] if x > 0 else 0.0
            v[i] = PIVOTE + (x - PIVOTE) * con
        r, g, b = v
        if hl or sh:
            y = min(max(LR * r + LG * g + LB * b, 0.0), 1.0)
            q = 1 + sh * (1 - y) ** 3 + hl * (1 - y) * y * y
            r, g, b = r * q, g * q, b * q
        if puntos:
            r, g, b = _curva(puntos, pend, r), _curva(puntos, pend, g), _curva(puntos, pend, b)
        y = LR * r + LG * g + LB * b
        s = sat
        if viva:
            s *= 1 + viva * (1 - min(max(max(r, g, b) - min(r, g, b), 0.0), 1.0))
        r, g, b = y + (r - y) * s, y + (g - y) * s, y + (b - y) * s
        r, g, b = min(max(r, 0.0), 1.0), min(max(g, 0.0), 1.0), min(max(b, 0.0), 1.0)
        if look:
            lr, lg, lb = look(r, g, b)
            r, g, b = r + (lr - r) * mezcla, g + (lg - g) * mezcla, b + (lb - b) * mezcla
        return r, g, b
    return f


# --- ffmpeg -----------------------------------------------------------------------------------------------------------

_LUTS = {}
_CARPETA = None


def solo_lut(c):
    return {k: v for k, v in (c or {}).items() if k not in FUERA_DE_LUT}


def _carpeta():
    global _CARPETA
    if _CARPETA is None or not os.path.isdir(_CARPETA):
        _CARPETA = tempfile.mkdtemp(prefix="montador_luts_")
        atexit.register(shutil.rmtree, _CARPETA, True)
    return _CARPETA


def lut(c):
    """Ruta del .cube de la corrección `c`: en una carpeta temporal del proceso, una vez por corrección."""
    clave = hashlib.sha256(json.dumps(solo_lut(c), sort_keys=True).encode()).hexdigest()[:24]
    ruta = _LUTS.get(clave)
    if ruta and os.path.isfile(ruta):
        return ruta
    f, n = funcion(c), TAMANO_LUT - 1
    lineas = [f"LUT_3D_SIZE {TAMANO_LUT}"]
    for b in range(TAMANO_LUT):
        for g in range(TAMANO_LUT):
            for r in range(TAMANO_LUT):
                lineas.append("%.6f %.6f %.6f" % f(r / n, g / n, b / n))
    ruta = os.path.join(_carpeta(), clave + ".cube")
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(ruta))
    with os.fdopen(fd, "w") as sal:
        sal.write("\n".join(lineas) + "\n")
    os.replace(tmp, ruta)
    _LUTS[clave] = ruta
    return ruta


def filtros(c, alto):
    """Los filtros de ffmpeg de la corrección para un cuadro yuv bt709 de rango limitado de `alto` líneas, en orden:
    ruido, color y nitidez. [] sin corrección. El paso por RGB va a 10 bits (a 8 se pierden un par de niveles)."""
    c = c or {}
    res = []
    if c.get("ruido"):
        k = c["ruido"] / 100
        res.append(f"hqdn3d={6 * k:.2f}:{4.5 * k:.2f}:{8 * k:.2f}:{6 * k:.2f}")
    if solo_lut(c):
        res += ["scale=in_color_matrix=bt709:in_range=tv:out_range=pc", "format=gbrp10le",
                f"lut3d=file='{lut(c)}':interp=tetrahedral",
                "scale=out_color_matrix=bt709:out_range=tv", "format=yuv420p"]
    if c.get("nitidez"):
        lado = min(max(int(alto / 270) // 2 * 2 + 3, 3), 13)      # el mismo detalle a cualquier resolución
        res.append(f"unsharp={lado}:{lado}:{1.5 * c['nitidez'] / 100:.3f}")
    return res


def filtros_foto(c, alto):
    """Como `filtros`, para una imagen que ya va en RGB plano (gbrp), como las fotos del montaje."""
    c = c or {}
    res = []
    if c.get("ruido"):
        k = c["ruido"] / 100
        res += [f"hqdn3d={6 * k:.2f}:{4.5 * k:.2f}:0:0"]
    if solo_lut(c):
        res += ["format=gbrp", f"lut3d=file='{lut(c)}':interp=tetrahedral"]
    if c.get("nitidez"):
        lado = min(max(int(alto / 270) // 2 * 2 + 3, 3), 13)
        res.append(f"unsharp={lado}:{lado}:{1.5 * c['nitidez'] / 100:.3f}")
    return res


# --- automático e igualar ---------------------------------------------------------------------------------------------

def medir(pixeles, c=None):
    """Estadística de una lista de píxeles (r, g, b) de 0 a 1 (con la corrección `c` puesta, si se da): percentiles de luma,
    medias por canal y saturación. None si no hay imagen (todo negro)."""
    f = funcion(c) if c and solo_lut(c) else None
    lumas, sr, sg, sb, sat, n = [], 0.0, 0.0, 0.0, 0.0, 0
    for r, g, b in pixeles:
        if max(r, g, b) <= 0.012:          # bandas negras y negro puro: no dicen nada
            continue
        if f:
            r, g, b = f(r, g, b)
        y = LR * r + LG * g + LB * b
        lumas.append(y)
        if 0.08 < y < 0.92:                # lo quemado y lo hundido no tienen color fiable
            sr += r; sg += g; sb += b
            sat += max(r, g, b) - min(r, g, b)
            n += 1
    if len(lumas) < 50 or not n:
        return None
    lumas.sort()
    q = lambda p: lumas[min(int(p * len(lumas)), len(lumas) - 1)]
    return {"p2": q(0.02), "p50": q(0.5), "p98": q(0.98), "r": sr / n, "g": sg / n, "b": sb / n, "sat": sat / n}


def _lim(x, a, b):
    return min(max(x, a), b)


def _tono(m, ref, fuerza):
    """(temperatura, tinte) que llevan las medias de `m` hacia las de `ref`."""
    log = lambda a, b: 2.2 * math.log2(max(a, 1e-3) / max(b, 1e-3))
    te = (log(ref["r"], ref["b"]) - log(m["r"], m["b"])) / 0.7
    medio = lambda x: math.sqrt(max(x["r"], 1e-3) * max(x["b"], 1e-3))
    ti = -(log(ref["g"], medio(ref)) - log(m["g"], medio(m))) / 0.25
    return te * 100 * fuerza, ti * 100 * fuerza


def auto(m):
    """El balance automático a partir de `medir`: exposición, contraste y blancos, con mesura."""
    ev = _lim(2.2 * math.log2(0.44 / max(m["p50"], 0.02)) * 0.5, -1.0, 1.0)
    # que los claros no se quemen al subir
    ev = min(ev, max(2.2 * math.log2(0.98 / max(m["p98"], 0.02)), 0.0)) if ev > 0 else ev
    k = 2 ** (ev / 2.2)
    rango = max((m["p98"] - m["p2"]) * k, 0.05)
    con = _lim(100 * math.log2(0.9 / rango), 0, 30)
    te, ti = _tono(m, {"r": 1, "g": 1, "b": 1}, 0.45)
    return limpio({"exposicion": round(ev, 2), "contraste": round(con), "temperatura": round(_lim(te, -30, 30)),
                   "tinte": round(_lim(ti, -20, 20)), "intensidad": 8})


def igualar(pixeles, ref, pasadas=4):
    """La corrección que acerca una toma (sus `pixeles`) a la estadística `ref` de otra. Cada pasada mide el resultado de la
    anterior y corrige lo que falta: los controles se influyen entre sí. {} si no hay nada que medir."""
    p = {"exposicion": 0.0, "contraste": 0.0, "temperatura": 0.0, "tinte": 0.0, "saturacion": 0.0}
    for _ in range(pasadas):
        m = medir(pixeles, limpio(p))
        if m is None:
            return {}
        ev = 2.2 * math.log2(max(ref["p50"], 0.02) / max(m["p50"], 0.02))
        con = 100 * math.log2(max(ref["p98"] - ref["p2"], 0.05) / max(m["p98"] - m["p2"], 0.05))
        te, ti = _tono(m, ref, 1)
        sat = 100 * (max(ref["sat"], 0.01) / max(m["sat"], 0.01) - 1)
        for k, v, tope in (("exposicion", ev, 1.5), ("contraste", con, 40), ("temperatura", te, 100), ("tinte", ti, 60),
                           ("saturacion", sat, 40)):
            p[k] = _lim(p[k] + 0.7 * v, -tope, tope)
    return limpio({k: round(v, 2 if k == "exposicion" else 0) for k, v in p.items()})
