"""Corrección de color de un clip o de una foto: los parámetros, su fórmula y la LUT que la lleva a ffmpeg.

Todo lo que cambia el color se resume en una función r,g,b -> r,g,b que se muestrea en una LUT 3D (`lut3d` de ffmpeg).
La página (estudio_web/color.js) tiene la misma función para enseñar el ajuste al momento: si se toca aquí, se toca allí
(tests/test_color.py compara las dos).

El campo `color` de un trozo o de una foto es un dict con solo lo que no es neutro:
  exposicion           −2 a 2 (pasos de diafragma)
  contraste, luces, sombras, temperatura, tinte, saturacion, intensidad   −100 a 100
  ruedas               {sombras | medios | luces: [x, y, nivel]} de −1 a 1 (x, y: el punto dentro de la rueda)
  curva                [[x, y], ...] de 2 a 8 puntos de 0 a 1, con x creciente (curva maestra)
  curvas               {rojo | verde | azul: puntos como los de `curva`}: una curva para cada canal, después de la maestra
  tonos                {tono | saturacion | luz: [[x, v], ...]} de 1 a 8 puntos: cuánto cambia cada tono. x es el tono (0 a 1: rojo 0,
                       verde 0,33, azul 0,67) y v el cambio, de −1 a 1. La curva da la vuelta: el final enlaza con el principio
  colores              hasta 3 selecciones de un color y lo que se le hace (ver COLOR_CAMPOS): {tono, ancho, sat_min, luz_min, luz_max}
                       dicen qué se toca; {giro, saturacion, luz, resto}, cómo. `resto` quita color a todo lo que no está elegido
  look, look_pct       un aspecto de LOOKS y su intensidad (0 a 100; sin campo, 100)
  lut, lut_pct         el nombre de una LUT del proyecto (luts/<nombre>.cube) y su intensidad; va la última
  vineta               0 a 100: oscurece los bordes (no va en la LUT: depende del sitio)
  nitidez, ruido, grano   0 a 100: enfoque, reducción de ruido y grano de película (no van en la LUT)
  neblina              0 a 100: quita el velo blanco de la distancia (mira lo clara que es cada zona; no va en la LUT)
  claridad             −100 a 100: el contraste de lo mediano, sin tocar los bordes grandes; en negativo, suaviza (no va en la LUT)
  resplandor           0 a 100: lo muy claro derrama luz alrededor (no va en la LUT)
  parpadeo             0 a 100: iguala la luz de cada fotograma con la de los siguientes, para los timelapses que parpadean (no va en la LUT)

El montaje entero puede llevar además su propio color (`color` en proyecto.json), que va encima de la corrección de cada clip: `con_montaje` lo
mete en ella, en `montaje`, otro campo que nunca se guarda con el clip.

Para aplicar una corrección con `lut` hay que saber dónde está el fichero: `con_lut(d, c)` añade su ruta en `lut_ruta`, un campo
que nunca se guarda.
"""
import atexit
import hashlib
import itertools
import json
import math
import os
import re
import shutil
import tempfile

from . import biblioteca

RANGOS = {"exposicion": (-2.0, 2.0), "contraste": (-100.0, 100.0), "luces": (-100.0, 100.0),
          "sombras": (-100.0, 100.0), "temperatura": (-100.0, 100.0), "tinte": (-100.0, 100.0),
          "saturacion": (-100.0, 100.0), "intensidad": (-100.0, 100.0), "nitidez": (0.0, 100.0), "ruido": (0.0, 100.0),
          "vineta": (0.0, 100.0), "grano": (0.0, 100.0), "parpadeo": (0.0, 100.0), "neblina": (0.0, 100.0), "claridad": (-100.0, 100.0),
          "resplandor": (0.0, 100.0)}
RUEDAS = ("sombras", "medios", "luces")
CANALES = ("rojo", "verde", "azul")
MAX_PUNTOS = 8
CURVAS_TONO = ("tono", "saturacion", "luz")
GIRO_CURVA = 60.0         # los grados que gira el tono con la curva de tono arriba del todo
MAX_COLORES = 3
NOMBRES_TONO = {"rojo": 0, "naranja": 28, "amarillo": 55, "verde": 110, "cian": 180, "azul": 213, "morado": 275, "rosa": 330}
# (mínimo, máximo, lo que vale si no se dice; None: hay que decirlo)
COLOR_CAMPOS = {"tono": (0.0, 360.0, None), "ancho": (5.0, 90.0, 25.0), "sat_min": (0.0, 100.0, 5.0),
                "luz_min": (0.0, 100.0, 0.0), "luz_max": (0.0, 100.0, 100.0),
                "giro": (-180.0, 180.0, 0.0), "saturacion": (-100.0, 100.0, 0.0), "luz": (-100.0, 100.0, 0.0),
                "resto": (0.0, 100.0, 0.0)}
COLOR_EFECTOS = ("giro", "saturacion", "luz", "resto")
LOOK_PCT_DEFECTO = 100
# las zonas (máscaras): una forma sobre la imagen que se ve y los ajustes que se aplican solo dentro. En % de su ancho y de su alto.
MAX_ZONAS = 3
MAX_SIGUE = 200              # puntos del recorrido de una zona que sigue a algo (ver seguir.py)
FORMAS_ZONA = ("circulo", "rectangulo", "degradado")
ZONA_CAMPOS = {"x": (-20.0, 120.0, 50.0), "y": (-20.0, 120.0, 50.0), "ancho": (2.0, 200.0, 40.0), "alto": (2.0, 200.0, 60.0),
               "giro": (-180.0, 180.0, 0.0), "borde": (0.0, 100.0, 50.0)}
ZONA_AJUSTES = ("exposicion", "contraste", "luces", "sombras", "temperatura", "tinte", "saturacion", "intensidad")
ZONA_TAPAR = {"desenfoque": (0.0, 100.0), "pixelar": (0.0, 100.0)}       # y estos, que solo hay en las zonas: tapan lo de dentro
ZONA_HACE = ZONA_AJUSTES + tuple(ZONA_TAPAR)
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
CAMPOS = tuple(RANGOS) + ("ruedas", "curva", "curvas", "tonos", "colores", "zonas", "look", "look_pct", "lut", "lut_pct")
ALREDEDOR = ("neblina", "claridad", "resplandor")      # los que miran lo que hay alrededor de cada punto
FUERA_DE_LUT = ("nitidez", "ruido", "vineta", "grano", "parpadeo", "zonas") + ALREDEDOR + ("montaje",)
MONTAJE = tuple(k for k in CAMPOS if k not in FUERA_DE_LUT) + ("vineta", "grano")       # lo que admite el color de todo el montaje
CARPETA_LUTS = "luts"
MAX_LUT = 65              # el lado de la tabla más grande que se admite
TAMANO_LUT = 33
PIVOTE = 0.435            # el gris del que se separan (o al que se acercan) claros y oscuros con el contraste
LR, LG, LB = 0.2126, 0.7152, 0.0722       # luma bt709


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


# --- validar y limpiar ----------------------------------------------------------------------------------------------

def _puntos_validos(p):
    return (isinstance(p, (list, tuple)) and 2 <= len(p) <= MAX_PUNTOS
            and all(isinstance(q, (list, tuple)) and len(q) == 2 and all(_num(x) and 0 <= x <= 1 for x in q) for q in p)
            and all(b[0] - a[0] >= 0.01 - 1e-9 for a, b in zip(p, p[1:])))


def _tonos_validos(p):
    return (isinstance(p, (list, tuple)) and 1 <= len(p) <= MAX_PUNTOS
            and all(isinstance(q, (list, tuple)) and len(q) == 2 and all(map(_num, q)) and 0 <= q[0] < 1 and -1 <= q[1] <= 1 for q in p)
            and all(b[0] - a[0] >= 0.01 - 1e-9 for a, b in zip(p, p[1:])) and (len(p) == 1 or p[0][0] + 1 - p[-1][0] >= 0.01 - 1e-9))


def _colores_invalidos(v):
    if not isinstance(v, (list, tuple)) or len(v) > MAX_COLORES or not all(isinstance(q, dict) for q in v):
        return f"color: colores debe ser una lista de hasta {MAX_COLORES} selecciones"
    for q in v:
        raros = sorted(set(map(str, q)) - set(COLOR_CAMPOS))
        if raros:
            return f"color: en colores no existe {', '.join(raros)} (hay {', '.join(COLOR_CAMPOS)})"
        if "tono" not in q:
            return "color: a una selección de colores le falta el tono (de 0 a 360)"
        for k, x in q.items():
            a, b, _ = COLOR_CAMPOS[k]
            if not (_num(x) and a <= x <= b):
                return f"color: en colores, {k} debe ser un número entre {a:g} y {b:g}"
        if q.get("luz_min", 0) >= q.get("luz_max", 100):
            return "color: en colores, luz_min debe ser menor que luz_max"
    return None


def _zonas_invalidas(v):
    if not isinstance(v, (list, tuple)) or len(v) > MAX_ZONAS or not all(isinstance(z, dict) for z in v):
        return f"color: zonas debe ser una lista de hasta {MAX_ZONAS} zonas"
    for z in v:
        raros = sorted(set(map(str, z)) - {"forma", "invertir", "sigue", *ZONA_CAMPOS, *ZONA_HACE})
        if raros:
            return f"color: en zonas no existe {', '.join(raros)} (hay forma, invertir, {', '.join((*ZONA_CAMPOS, *ZONA_HACE))})"
        if z.get("forma") not in FORMAS_ZONA:
            return f"color: la forma de una zona debe ser {', '.join(FORMAS_ZONA)}"
        if not isinstance(z.get("invertir", False), bool):
            return "color: en zonas, invertir debe ser true o false"
        s = z.get("sigue")
        if s is not None and not (isinstance(s, (list, tuple)) and 0 < len(s) <= MAX_SIGUE and all(isinstance(p, (list, tuple)) and len(p) == 3 and all(map(_num, p))
                                  and abs(p[1]) <= 140 and abs(p[2]) <= 140 for p in s) and all(a[0] < b[0] for a, b in zip(s, s[1:]))):
            return f"color: en zonas, sigue debe ser una lista de hasta {MAX_SIGUE} [segundo, x, y], por orden"
        for k in (*ZONA_CAMPOS, *ZONA_HACE):
            a, b = (ZONA_CAMPOS.get(k) or ZONA_TAPAR.get(k) or RANGOS[k])[:2]
            if k in z and not (_num(z[k]) and a <= z[k] <= b):
                return f"color: en zonas, {k} debe ser un número entre {a:g} y {b:g}"
    return None


def nombre_lut_valido(n):
    return isinstance(n, str) and 0 < len(n) <= 80 and n == n.strip() and not n.startswith(".") and not re.search(r"[/\\\x00-\x1f]", n)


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
        if not _puntos_validos(c["curva"]):
            return PUNTOS_MAL.format("la curva")
    if "curvas" in c:
        r = c["curvas"]
        if not isinstance(r, dict) or set(r) - set(CANALES):
            return f"color: curvas debe ser un objeto con {', '.join(CANALES)}"
        for k, v in r.items():
            if not _puntos_validos(v):
                return PUNTOS_MAL.format(f"la curva del {k}")
    if "tonos" in c:
        r = c["tonos"]
        if not isinstance(r, dict) or set(r) - set(CURVAS_TONO):
            return f"color: tonos debe ser un objeto con {', '.join(CURVAS_TONO)}"
        for k, v in r.items():
            if not _tonos_validos(v):
                return (f"color: la curva de {k} por tonos son de 1 a {MAX_PUNTOS} puntos [x, v], con x de 0 a 1 creciente (al menos "
                        "0,01 entre puntos, también del último al primero) y v de −1 a 1")
    if "colores" in c and (error := _colores_invalidos(c["colores"])):
        return error
    if "zonas" in c and (error := _zonas_invalidas(c["zonas"])):
        return error
    if "look" in c and not (isinstance(c["look"], str) and c["look"] in LOOKS):
        return f"color: el aspecto debe ser uno de {', '.join(LOOKS)}"
    if "look_pct" in c and not (_num(c["look_pct"]) and 0 <= c["look_pct"] <= 100):
        return "color: look_pct debe ser un número entre 0 y 100"
    if "lut" in c and not nombre_lut_valido(c["lut"]):
        return "color: lut debe ser el nombre de una LUT del proyecto"
    if "lut_pct" in c and not (_num(c["lut_pct"]) and 0 <= c["lut_pct"] <= 100):
        return "color: lut_pct debe ser un número entre 0 y 100"
    return None


PUNTOS_MAL = f"color: {{}} son de 2 a {MAX_PUNTOS} puntos [x, y] de 0 a 1, con x creciente (al menos 0,01 entre puntos)"


def _curva_limpia(c):
    """Los puntos redondeados, o None si es la recta: todos en la diagonal y de un extremo al otro."""
    p = [[_corto(x), _corto(y)] for x, y in c]
    return None if all(abs(x - y) < 1e-9 for x, y in p) and p[0][0] == 0 and p[-1][0] == 1 else p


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
    if c.get("curva") and (p := _curva_limpia(c["curva"])):
        res["curva"] = p
    curvas = {k: p for k in CANALES if (c.get("curvas") or {}).get(k) and (p := _curva_limpia(c["curvas"][k]))}
    if curvas:
        res["curvas"] = curvas
    tonos = {k: [[_corto(x), _corto(y)] for x, y in q] for k in CURVAS_TONO if (q := (c.get("tonos") or {}).get(k))}
    tonos = {k: q for k, q in tonos.items() if any(y for _, y in q)}
    if tonos:
        res["tonos"] = tonos
    colores = [{k: _corto(q[k]) for k, (_, _, neutro) in COLOR_CAMPOS.items() if k in q and _corto(q[k]) != neutro}
               for q in c.get("colores") or ()]
    colores = [q for q in colores if any(k in q for k in COLOR_EFECTOS)]
    if colores:
        res["colores"] = colores
    zonas = [{"forma": z["forma"], **({"invertir": True} if z.get("invertir") else {}),
              **{k: _corto(z[k]) for k, (_, _, n) in ZONA_CAMPOS.items() if k in z and _corto(z[k]) != n},
              **{k: _corto(z[k]) for k in ZONA_HACE if _corto(z.get(k, 0)) != 0},
              **({"sigue": [list(p) for p in z["sigue"]]} if z.get("sigue") else {})} for z in c.get("zonas") or ()]
    zonas = [z for z in zonas if any(k in z for k in ZONA_HACE)]
    if zonas:
        res["zonas"] = zonas
    for k in ("look", "lut"):
        pct = c.get(k + "_pct", LOOK_PCT_DEFECTO)
        if c.get(k) and pct != 0:
            res[k] = c[k]
            if _corto(pct) != LOOK_PCT_DEFECTO:
                res[k + "_pct"] = _corto(pct)
    return res


def fundir(actual, cambios):
    """`actual` con `cambios` encima (None quita el campo; en `ruedas`, `curvas` y `tonos`, una a una), limpio."""
    res = dict(actual or {})
    for k, v in cambios.items():
        if v is None:
            res.pop(k, None)
            if k in ("look", "lut"):
                res.pop(k + "_pct", None)
        elif k in ("ruedas", "curvas", "tonos") and isinstance(v, dict):
            r = dict(res.get(k) or {})
            for kk, vv in v.items():
                if vv is None:
                    r.pop(kk, None)
                else:
                    r[kk] = vv
            res[k] = r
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


def _curva_ciclica(p):
    """Los puntos de una curva por tonos repetidos a los dos lados, para que dé la vuelta sin escalón, y sus pendientes."""
    q = [[x - 1, y] for x, y in p] + [list(z) for z in p] + [[x + 1, y] for x, y in p]
    return q, _pendientes(q)


def _suave(a, b, x):
    t = min(max((x - a) / (b - a), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def tono_de(r, g, b):
    """(tono de 0 a 1, croma) de un color."""
    mx, mn = max(r, g, b), min(r, g, b)
    c = mx - mn
    if c <= 0:
        return 0.0, 0.0
    h = (g - b) / c % 6 if mx == r else (b - r) / c + 2 if mx == g else (r - g) / c + 4
    return h / 6, c


def _del_tono(h):
    """El color puro (máximo 1, mínimo 0) del tono `h`."""
    return tuple(min(max(x, 0.0), 1.0) for x in (abs(h * 6 % 6 - 3) - 1, 2 - abs(h * 6 % 6 - 2), 2 - abs(h * 6 % 6 - 4)))


def _peso_color(q, h, c, y):
    """Cuánto entra (0 a 1) en la selección `q` un color de tono `h`, croma `c` y luma `y`. Los bordes son siempre suaves."""
    v = lambda k: q.get(k, COLOR_CAMPOS[k][2])
    d = abs((h * 360 - q["tono"] + 180) % 360 - 180)
    ancho, s0, a, b = v("ancho"), v("sat_min") / 100, v("luz_min") / 100, v("luz_max") / 100
    w = (1 - _suave(ancho, 1.5 * ancho + 10, d)) * _suave(s0, s0 + 0.12, c)
    if a > 0:
        w *= _suave(a - 0.1, a + 0.05, y)
    if b < 1:
        w *= 1 - _suave(b - 0.05, b + 0.1, y)
    return w


def _por_tonos(c):
    """La función de las curvas por tonos y de los colores elegidos, o None si no hay. Cambia el tono, el color y la luz de cada color
    según su tono; los grises no se tocan (no tienen tono)."""
    curvas = [_curva_ciclica(q) if (q := (c.get("tonos") or {}).get(k)) else None for k in CURVAS_TONO]
    colores = c.get("colores") or ()
    if not any(curvas) and not colores:
        return None
    resto = max((q.get("resto", 0) for q in colores), default=0) / 100

    def f(r, g, b):
        h, cr = tono_de(r, g, b)
        y = LR * r + LG * g + LB * b
        w = _suave(0.0, 0.12, cr)
        giro, sat, luz = ((_curva(*q, h) * w if q else 0.0) for q in curvas)
        giro *= GIRO_CURVA / 360
        sat += 1
        dentro = 0.0
        for q in colores:
            p = _peso_color(q, h, cr, y)
            giro += p * q.get("giro", 0) / 360
            sat *= 1 + p * q.get("saturacion", 0) / 100
            luz += p * q.get("luz", 0) / 100
            if q.get("resto"):
                dentro = max(dentro, p)
        sat *= 1 - resto * (1 - dentro)
        if giro:
            puro = _del_tono(h + giro)
            y0 = LR * puro[0] + LG * puro[1] + LB * puro[2]
            r, g, b = (y + (x - y0) * cr for x in puro)
        k = 2 ** luz
        return tuple(min(max((y + (x - y) * sat) * k, 0.0), 1.0) for x in (r, g, b))
    return f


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
    canales = [(q, _pendientes(q)) if (q := (c.get("curvas") or {}).get(n)) else None for n in CANALES]
    tonos = _por_tonos(c)
    look = funcion(LOOKS[c["look"]]["color"]) if c.get("look") else None
    mezcla = c.get("look_pct", LOOK_PCT_DEFECTO) / 100
    if c.get("lut") and not c.get("lut_ruta"):
        raise ValueError(f"color: falta dónde está la LUT «{c['lut']}» (con_lut)")
    tabla = leer_lut(c["lut_ruta"]) if c.get("lut") else None
    mezcla_lut = c.get("lut_pct", LOOK_PCT_DEFECTO) / 100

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
        r, g, b = (_curva(*q, x) if q else x for q, x in zip(canales, (r, g, b)))
        y = LR * r + LG * g + LB * b
        s = sat
        if viva:
            s *= 1 + viva * (1 - min(max(max(r, g, b) - min(r, g, b), 0.0), 1.0))
        r, g, b = y + (r - y) * s, y + (g - y) * s, y + (b - y) * s
        r, g, b = min(max(r, 0.0), 1.0), min(max(g, 0.0), 1.0), min(max(b, 0.0), 1.0)
        if tonos:
            r, g, b = tonos(r, g, b)
        if look:
            lr, lg, lb = look(r, g, b)
            r, g, b = r + (lr - r) * mezcla, g + (lg - g) * mezcla, b + (lb - b) * mezcla
        if tabla:
            lr, lg, lb = _en_tabla(TAMANO_LUT, tabla, r, g, b)
            r, g, b = r + (lr - r) * mezcla_lut, g + (lg - g) * mezcla_lut, b + (lb - b) * mezcla_lut
        return r, g, b
    return f


# --- LUT del proyecto -------------------------------------------------------------------------------------------------

def _en_tabla(n, t, r, g, b):
    """El valor de la tabla plana `t` (n³ × rgb, el rojo cambia más deprisa) en (r, g, b), con interpolación tetraédrica."""
    r, g, b = r * (n - 1), g * (n - 1), b * (n - 1)
    i, j, k = min(int(r), n - 2), min(int(g), n - 2), min(int(b), n - 2)
    pasos = sorted(((r - i, 3), (g - j, 3 * n), (b - k, 3 * n * n)), key=lambda x: -x[0])
    p = 3 * (i + n * (j + n * k))
    res, antes = [0.0, 0.0, 0.0], 1.0
    for f, paso in (*pasos, (0.0, 0)):
        w = antes - f
        for q in range(3):
            res[q] += w * t[p + q]
        antes, p = f, p + paso
    return res


def interpretar_lut(texto):
    """La tabla de un .cube (3D, o 1D convertida) en TAMANO_LUT³ × rgb. ValueError si no se entiende."""
    n, uno, a, b, v = None, False, [0.0] * 3, [1.0] * 3, []
    for linea in texto.lstrip("\ufeff").splitlines():
        p = linea.split("#", 1)[0].split()
        if not p:
            continue
        try:
            if p[0] in ("LUT_3D_SIZE", "LUT_1D_SIZE"):
                n, uno = int(p[1]), p[0] == "LUT_1D_SIZE"
            elif p[0] in ("DOMAIN_MIN", "DOMAIN_MAX"):
                q = [float(x) for x in p[1:4]]
                a, b = (q, b) if p[0] == "DOMAIN_MIN" else (a, q)
            elif p[0] in ("LUT_3D_INPUT_RANGE", "LUT_1D_INPUT_RANGE"):
                a, b = [float(p[1])] * 3, [float(p[2])] * 3
            elif p[0][0].isalpha():
                continue                          # TITLE y otras palabras que no cambian la tabla
            else:
                q = [float(x) for x in p]
                if len(q) != 3 or not all(math.isfinite(x) for x in q):
                    raise ValueError
                v += q
        except (ValueError, IndexError):
            raise ValueError(f"la LUT no se entiende: «{linea.strip()[:60]}»") from None
    if n is None:
        raise ValueError("no es una LUT .cube: no dice su tamaño (LUT_3D_SIZE)")
    if not 2 <= n <= (65536 if uno else MAX_LUT) or len(v) != 3 * (n if uno else n ** 3):
        raise ValueError(f"la LUT no está completa o es demasiado grande (hasta {MAX_LUT} de lado)")
    if len(a) != 3 or len(b) != 3 or any(y <= x for x, y in zip(a, b)):
        raise ValueError("la LUT dice un rango de entrada que no vale")
    N = TAMANO_LUT
    ejes = [[min(max((i / (N - 1) - a[q]) / (b[q] - a[q]), 0.0), 1.0) for i in range(N)] for q in range(3)]
    if uno:
        def canal(q, x):
            i = min(int(x * (n - 1)), n - 2)
            f = x * (n - 1) - i
            return v[3 * i + q] * (1 - f) + v[3 * (i + 1) + q] * f
        eje = [[canal(q, x) for x in ejes[q]] for q in range(3)]
        t = [eje[q][m[q]] for k in range(N) for j in range(N) for i in range(N) for m in ((i, j, k),) for q in range(3)]
    elif n == N and a == [0.0] * 3 and b == [1.0] * 3:
        t = v
    else:
        t = [x for k in range(N) for j in range(N) for i in range(N) for x in _en_tabla(n, v, ejes[0][i], ejes[1][j], ejes[2][k])]
    return [min(max(x, 0.0), 1.0) for x in t]


_TABLAS = {}


def leer_lut(ruta):
    """La tabla (como `interpretar_lut`) del fichero, leída una vez mientras no cambie."""
    st = os.stat(ruta)
    clave = (ruta, st.st_mtime_ns, st.st_size)
    if clave not in _TABLAS:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            _TABLAS[clave] = interpretar_lut(f.read())
    return _TABLAS[clave]


def ruta_lut(d, nombre):
    """El fichero de la LUT `nombre`: la del proyecto `d` o, si no la tiene, la de la biblioteca. ValueError si no está."""
    for carpeta in (os.path.join(d, CARPETA_LUTS), biblioteca.carpeta_luts()) if nombre_lut_valido(nombre) else ():
        ruta = os.path.join(carpeta, f"{nombre}.cube")
        if os.path.isfile(ruta):
            return ruta
    raise ValueError(f"no encuentro la LUT «{nombre}»: tiene que estar en la carpeta {CARPETA_LUTS}/ del proyecto")


def traer_lut(d, nombre):
    """La ruta de la LUT `nombre` en el proyecto `d`, copiada de la biblioteca si hace falta: lo que usa un proyecto va dentro de él.
    ValueError si no está o no se entiende."""
    ruta, suya = ruta_lut(d, nombre), os.path.join(d, CARPETA_LUTS, f"{nombre}.cube")
    leer_lut(ruta)
    if ruta != suya:
        os.makedirs(os.path.dirname(suya), exist_ok=True)
        tmp = suya + ".tmp"
        shutil.copy2(ruta, tmp)                 # con su fecha: lo que se hubiera preparado con ella sigue valiendo
        os.replace(tmp, suya)
    return suya


def completa(c):
    """La corrección `c` como cambios que sustituyen a todo lo que hubiera (ver `fundir`)."""
    return {**dict.fromkeys(("curva", "look", "lut", "colores", "zonas", *RANGOS)), **{k: v for k, v in c.items() if k not in ("ruedas", "curvas", "tonos")},
            **{k: {**dict.fromkeys(claves), **(c.get(k) or {})} for k, claves in (("ruedas", RUEDAS), ("curvas", CANALES), ("tonos", CURVAS_TONO))}}


def con_lut(d, c):
    """La corrección con la ruta de su LUT, lista para `funcion`, `lut` y `filtros`. Sin LUT, la misma."""
    if c and c.get("montaje"):
        c = {**c, "montaje": con_lut(d, c["montaje"])}
    return {**c, "lut_ruta": ruta_lut(d, c["lut"])} if c and c.get("lut") else c


def rutas_lut(c):
    """Los ficheros de LUT que usa la corrección, ya con sus rutas (ver con_lut)."""
    return [r for x in (c or {}, (c or {}).get("montaje") or {}) if (r := x.get("lut_ruta"))]


def del_montaje(m, foto=False):
    """El color de todo el montaje, limpio y sin lo que no puede llevar (ni, en una foto, el grano: ver filtros_foto); {} si no hay."""
    if not isinstance(m, dict) or set(m) - set(MONTAJE) or invalido(m):
        return {}
    return {k: v for k, v in limpio(m).items() if not (foto and k == "grano")}


def con_montaje(c, m, foto=False):
    """La corrección `c` de un clip o una foto con el color de todo el montaje `m` encima. La viñeta y el grano no se suman: vale la mayor."""
    m, c = del_montaje(m, foto), c or {}
    if not m:
        return c
    dentro = solo_lut(m)
    return {**c, **{k: max(m[k], c.get(k) or 0) for k in ("vineta", "grano") if k in m}, **({"montaje": dentro} if dentro else {})}


def tinte(m):
    """Lo del color del montaje `m` que le toca también a lo que va en un recuadro: el tono. La viñeta y el grano son del cuadro entero."""
    return solo_lut(del_montaje(m))


def _luts_en(carpeta):
    try:
        return {f[:-5] for f in os.listdir(carpeta) if f.endswith(".cube") and nombre_lut_valido(f[:-5])}
    except OSError:
        return set()


def luts(d):
    """Los nombres de las LUT que se pueden usar en el proyecto (las suyas y las de la biblioteca), en orden."""
    return sorted(_luts_en(os.path.join(d, CARPETA_LUTS)) | _luts_en(biblioteca.carpeta_luts()), key=str.casefold)


def _texto_lut(ruta):
    try:
        with open(ruta, encoding="utf-8", errors="replace", newline="") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _guardar_lut(carpetas, nombre, texto):
    """La deja en todas las `carpetas` con el mismo nombre. Si en alguna hay otra distinta que se llama así, lleva un número: la que
    esté puesta en un clip no cambia."""
    base = re.sub(r"[/\\\x00-\x1f]", " ", re.sub(r"\.cube$", "", nombre, flags=re.I)).lstrip(". ")[:70].strip() or "LUT"
    for k in range(1, 1000):
        n = base if k == 1 else f"{base} {k}"
        rutas = [os.path.join(c, n + ".cube") for c in carpetas]
        hay = [_texto_lut(r) for r in rutas]
        if any(x not in (None, texto) for x in hay):
            continue
        for r, x in zip(rutas, hay):
            if x is None:
                os.makedirs(os.path.dirname(r), exist_ok=True)
                with open(r, "x", encoding="utf-8", newline="") as f:
                    f.write(texto)
        return n
    raise ValueError("hay demasiadas LUT con ese nombre")


def anadir_lut(d, nombre, texto):
    """Guarda una LUT, comprobada, en el proyecto y en la biblioteca (para los demás proyectos), y devuelve su nombre."""
    interpretar_lut(texto)
    suya = os.path.join(d, CARPETA_LUTS)
    try:
        os.makedirs(biblioteca.carpeta_luts(), exist_ok=True)
        return _guardar_lut([suya, biblioteca.carpeta_luts()], nombre, texto)
    except OSError:                             # sin biblioteca se trabaja igual
        return _guardar_lut([suya], nombre, texto)


def anadir_a_la_biblioteca(ruta):
    """Guarda el fichero .cube `ruta` para todos los proyectos y devuelve su nombre."""
    texto = _texto_lut(ruta)
    if texto is None:
        raise ValueError("no existe")
    interpretar_lut(texto)
    return _guardar_lut([biblioteca.carpeta_luts()], os.path.basename(ruta), texto)


def llevar_a_la_biblioteca(d, nombre):
    """Deja en la biblioteca la LUT `nombre` del proyecto y devuelve cómo se llama allí."""
    return _guardar_lut([biblioteca.carpeta_luts()], nombre, _texto_lut(ruta_lut(d, nombre)))


# --- ffmpeg -----------------------------------------------------------------------------------------------------------

_LUTS = {}
_CARPETA = None


def solo_lut(c):
    return {k: v for k, v in (c or {}).items() if k not in FUERA_DE_LUT}


def _clave(c):
    c = solo_lut(c)
    if c.get("lut_ruta"):
        c["lut_ruta"] = [c["lut_ruta"], os.stat(c["lut_ruta"]).st_mtime_ns]
    return hashlib.sha256(json.dumps(c, sort_keys=True).encode()).hexdigest()[:24]


def _carpeta():
    global _CARPETA
    if _CARPETA is None or not os.path.isdir(_CARPETA):
        _CARPETA = tempfile.mkdtemp(prefix="montador_luts_")
        atexit.register(shutil.rmtree, _CARPETA, True)
    return _CARPETA


def lut(c):
    """Ruta del .cube de la corrección `c`: en una carpeta temporal del proceso, una vez por corrección."""
    clave = _clave(c)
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


def angulo_vineta(pct):
    """El ángulo del filtro `vignette`: la luz cae con cos⁴(ángulo · distancia al centro), con 1 en la esquina."""
    return 0.9 * math.sqrt(pct / 100)


def _vineta(c, esquina):
    return f"vignette=angle={min(angulo_vineta(c['vineta']) * esquina, math.pi / 2):.5f}"


ALTO_GRANO = 540          # el grano se hace a este tamaño y se amplía: se ve igual de grueso a cualquier resolución


def _grano(c, alto):
    ruido = f"noise=c0s={round(2 + 16 * c['grano'] / 100)}:c0f=t"
    if alto <= ALTO_GRANO:
        return [ruido]
    a, b, r, g, h = (f"[g{x}]" for x in "abrgh")
    return [f"split=3{a}{b}{r};{b}scale=-2:{ALTO_GRANO}:flags=neighbor,lutyuv=y=128:u=128:v=128,{ruido}{g};"
            f"{g}{r}scale=w=rw:h=rh:flags=bicubic{h};{a}{h}blend=c0_mode=grainmerge:c1_mode=normal:c2_mode=normal"]


_ZONAS = itertools.count()


def simplificar(puntos, tol):
    """Los puntos (t, x, y) que hacen falta para que la línea que los une no se aparte de la de todos más de `tol`."""
    if len(puntos) < 3:
        return list(puntos)
    quedan, pila = {0, len(puntos) - 1}, [(0, len(puntos) - 1)]
    while pila:
        a, b = pila.pop()
        (ta, xa, ya), (tb, xb, yb) = puntos[a], puntos[b]
        peor, k = tol, None
        for i in range(a + 1, b):
            t, x, y = puntos[i]
            u = (t - ta) / (tb - ta)
            if (e := math.hypot(x - xa - (xb - xa) * u, y - ya - (yb - ya) * u)) > peor:
                peor, k = e, i
        if k is not None:
            quedan.add(k)
            pila += [(a, k), (k, b)]
    return [puntos[i] for i in sorted(quedan)]


def movida(sigue, s):
    """(x, y): cuánto se ha movido la zona, en %, en el segundo `s` del original. Antes y después del recorrido se queda quieta."""
    if s <= sigue[0][0]:
        return tuple(sigue[0][1:])
    for (a, xa, ya), (b, xb, yb) in zip(sigue, sigue[1:]):
        if s <= b:
            u = (s - a) / (b - a)
            return xa + (xb - xa) * u, ya + (yb - ya) * u
    return tuple(sigue[-1][1:])


def con_recorrido(c, segundo, frames):
    """La corrección `c` con el recorrido de sus zonas en fotogramas (a 25 por segundo) de lo que se va a filtrar: `segundo(n)` es el del original
    que se ve en el fotograma `n`, de los `frames` que hay."""
    if not any(z.get("sigue") for z in (c or {}).get("zonas") or ()):
        return c
    def zona(z):
        if not z.get("sigue"):
            return z
        xs = [(n, *movida(z["sigue"], segundo(n))) for n in range(max(frames, 1))]
        return {**{k: v for k, v in z.items() if k != "sigue"}, "mueve": simplificar(xs, 0.05)}
    return {**c, "zonas": [zona(z) for z in c["zonas"]]}


def peso_zona(z, visto=(1.0, 1.0), tope=255, veces=(1, 1)):
    """La expresión de geq que da cuánto entra cada punto en la zona `z`, de 0 a `tope`. `visto`: la parte del ancho y del alto de esta imagen
    que se acabará viendo, centrada (un 4:3 se ve recortado a 16:9). Como `pesosZona` en color.js.
    `veces`: cuántas veces mayor que la imagen es la máscara, con la imagen en su esquina."""
    x, y, ancho, alto, giro, borde = (z.get(k, n) for k, (_, _, n) in ZONA_CAMPOS.items())
    cos, sen = math.cos(math.radians(giro)), math.sin(math.radians(giro))
    # en altos de lo que se ve, desde el centro de la zona y girado con ella: 0 y 1
    e = (f"st(4,W/{veces[0]}*{visto[0]:.6f}/(H/{veces[1]}*{visto[1]:.6f}));st(2,(((X+0.5)*{veces[0]}/W-0.5)/{visto[0]:.6f}+{0.5 - x / 100:.6f})*ld(4));"
         f"st(3,((Y+0.5)*{veces[1]}/H-0.5)/{visto[1]:.6f}+{0.5 - y / 100:.6f});"
         f"st(0,ld(2)*{cos:.7f}+ld(3)*{sen:.7f});st(1,ld(3)*{cos:.7f}-ld(2)*{sen:.7f});")
    if z["forma"] == "degradado":
        t = f"0.5-ld(1)/{alto / 100:.6f}"
    else:
        a, b = f"ld(0)/({ancho / 200:.6f}*ld(4))", f"ld(1)/{alto / 200:.6f}"
        r = f"hypot({a},{b})" if z["forma"] == "circulo" else f"max(abs({a}),abs({b}))"
        t = f"(1-{r})/{max(borde, 1) / 100:.4f}"
    w = "ld(5)*ld(5)*(3-2*ld(5))"
    return f"{e}st(5,clip({t},0,1));{tope}*({'1-' if z.get('invertir') else ''}{w})"


def _aplica(ajustes, fmt):
    """El filtro que pasa por la LUT de `ajustes` una imagen en `fmt`. A 16 bits aunque la imagen vaya a 10: ffmpeg solo tiene cuentas rápidas (AVX2) para 8 y
    para 16, y a 10 el procesador trabaja casi el triple para dar lo mismo."""
    hace = f"lut3d=file='{lut(ajustes)}':interp=tetrahedral"
    return f"format=gbrp16le,{hace},format={fmt}" if fmt == "gbrp10le" else hace


def _zona(z, visto, fmt, alto=0):
    """El filtro de una zona sobre una imagen en `fmt` (gbrp o gbrp10le), con `alto` líneas a la vista: la mezcla de la imagen con ella misma
    corregida, desenfocada o pixelada. La máscara se calcula una vez, con el primer fotograma; si la zona se mueve, se calcula mayor y se va
    eligiendo qué parte de ella toca."""
    a, b, r, m, c = (f"[z{next(_ZONAS)}]" for _ in range(5))
    gris, tope = ("gray10le", 1023) if fmt == "gbrp10le" else ("gray", 255)
    ajustes = {k: z[k] for k in ZONA_AJUSTES if k in z}
    hace = [_aplica(ajustes, fmt)] if ajustes else []
    if z.get("desenfoque"):
        hace.append(f"gblur=sigma={max(DESENFOQUE * z['desenfoque'] / 100 * alto, 0.3):.3f}:steps=2")
    if z.get("pixelar"):
        hace.append("pixelize=w={0}:h={0}".format(lado_pixel(z["pixelar"], alto)))
    if z.get("mueve"):
        mascara = _mascara_movil(z, visto, tope, 2 if alto > 1200 else 1)
    else:
        mascara = f"geq=lum='{peso_zona(z, visto, tope)}'"
    return (f"split=3{a}{b}{r};{r}trim=end_frame=1,format={gris},{mascara},mergeplanes=0x000000:{fmt}{m};"
            f"{b}{','.join(hace)}{c};{a}{c}{m}maskedmerge")


DESENFOQUE = 0.045        # el radio (sigma) del desenfoque al máximo, en partes del alto que se ve
PIXEL = (0.01, 0.07)      # el lado de los cuadros al pixelar: con nada y lo que crece hasta el máximo, igual


def lado_pixel(pct, alto):
    return max(int((PIXEL[0] + PIXEL[1] * pct / 100) * alto + 0.5), 2)


# Lo que mira alrededor de cada punto se mide en pequeño, a unas líneas fijas de lo que se ve, y se amplía: cuesta poco y sale igual a cualquier
# resolución. color.js hace las mismas cuentas.
LINEAS_NEBLINA, LINEAS_LUZ = 54, 136
NEBLINA = (0.8, 0.7, 0.25)                  # cuánto velo se quita al máximo; desde qué claridad ya no se quita más; la luz que se devuelve
CLARIDAD_SUAVE = 0.156                      # las diferencias mayores que esto (el borde de un monte con el cielo) cuentan cada vez menos: sin halos
RESPLANDOR = (0.55, 1.5)                    # desde qué claridad se derrama, y con qué curva
RADIOS = {"neblina": 2.5, "claridad": 5.0, "resplandor": 6.0}        # en líneas de las de arriba


def _reducida(lineas, visto):
    return f"scale=-2:{round(lineas / visto[1] / 2) * 2}:flags=area"


def _alrededor(clave, valor, visto, fmt):
    """El filtro de «neblina», «claridad» o «resplandor» sobre una imagen en `fmt` (gbrp o gbrp10le)."""
    gris, tope = ("gray10le", 1023) if fmt == "gbrp10le" else ("gray", 255)
    a, b, c, d, e, f, g = (f"[a{next(_ZONAS)}]" for _ in range(7))
    k, suave = valor / 100, f"gblur=sigma={RADIOS[clave]:g}:steps=2"
    if clave == "neblina":
        # el velo es claro y sin color: donde ni el canal más bajo es oscuro, hay velo. I = J·(1−h) + h  ->  J = 1 − (1−I)/(1−h), que es «burn»
        quita, techo, luz = NEBLINA
        sube = f"{tope}*pow(val/{tope},{1 - luz * k:.5f})"
        return (f"split=3{a}{b}{c};{b}{_reducida(LINEAS_NEBLINA, visto)},format={fmt},extractplanes=g+b+r{d}{e}{f};{d}{e}blend=all_mode=darken{g};"
                f"{g}{f}blend=all_mode=darken,format={gris},erosion,{suave},lutyuv=y='{tope}*(1-{quita * k:.5f}*min(val/{tope},{techo}))'{d};"
                f"{d}{c}scale=w=rw:h=rh:flags=bilinear,mergeplanes=0x000000:{fmt}{e};{e}{a}blend=all_mode=burn,lutrgb=r='{sube}':g='{sube}':b='{sube}'")
    if clave == "claridad":
        medio = (tope + 1) // 2
        return (f"split=3{a}{b}{c};{b}{_reducida(LINEAS_LUZ, visto)},{_LUMA},format={fmt},extractplanes=g,format={gris},{suave}{d};{c}{_LUMA},format={fmt},extractplanes=g,format={gris},split{e}{f};{d}{f}scale=w=rw:h=rh:flags=bilinear{g};"
                f"{e}{g}blend=all_mode=grainextract,lutyuv=y='{medio}+(val-{medio})/(1+abs(val-{medio})/{CLARIDAD_SUAVE * tope:.2f})',mergeplanes=0x000000:{fmt}{b};"
                f"{a}{b}blend=all_mode={'grainmerge' if k > 0 else 'grainextract'}:all_opacity={abs(k):.4f}")
    desde, curva = RESPLANDOR
    x = f"{tope}*pow(clip((val/{tope}-{desde})/{1 - desde:.4f},0,1),{curva})"
    return (f"split=3{a}{b}{c};{b}{_reducida(LINEAS_LUZ, visto)},lutrgb=r='{x}':g='{x}':b='{x}',{suave}{d};{d}{c}scale=w=rw:h=rh:flags=bilinear{e};"
            f"{a}{e}blend=all_mode=screen:all_opacity={k:.4f}")


_LUMA = "colorchannelmixer=" + ":".join(f"{x}r={LR}:{x}g={LG}:{x}b={LB}" for x in "rgb")


def _mascara_movil(z, visto, tope, entre):
    """Los filtros que hacen, del primer fotograma, la máscara de una zona que se mueve. `entre`: a qué fracción del tamaño se calcula."""
    m = z["mueve"]
    lados, veces = [], []
    for j in (1, 2):
        mayor, menor = max(p[j] for p in m), min(p[j] for p in m)
        veces.append(1 + math.ceil((mayor - menor) / 100 * visto[j - 1] - 1e-9))
        # de la máscara grande, la zona está puesta en su sitio más avanzado: cuánto hay que correrse para verla en el que toca
        pasos = "".join(f"+{b[j] - a[j]:.3f}*clip((n-{a[0]})/{b[0] - a[0]},0,1)" for a, b in zip(m, m[1:]) if abs(b[j] - a[j]) >= 0.0005)
        lados.append(f"{'iw' if j == 1 else 'ih'}/{veces[-1]}*{visto[j - 1] / 100:.7f}*({mayor:.3f}-({m[0][j]:.3f}{pasos}))".replace("+-", "-"))
    campos = {k: n for k, (_, _, n) in ZONA_CAMPOS.items()}
    lejos = {**z, "x": z.get("x", campos["x"]) + max(p[1] for p in m), "y": z.get("y", campos["y"]) + max(p[2] for p in m)}
    tam = f"scale=iw/{entre}*{veces[0]}:ih/{entre}*{veces[1]}:flags=neighbor," if entre > 1 or veces != [1, 1] else ""
    return (f"{tam}geq=lum='{peso_zona(lejos, visto, tope, veces)}',loop=loop={m[-1][0]}:size=1:start=0,setpts=STARTPTS+N/(25*TB),"
            f"crop=w=iw/{veces[0]}:h=ih/{veces[1]}:x='{lados[0]}':y='{lados[1]}'" + (f",scale=iw*{entre}:ih*{entre}:flags=bilinear" if entre > 1 else ""))


def mira_delante(c):
    """Los fotogramas que mira por delante de cada uno el antiparpadeo de la corrección (0 sin él). Hacen falta también después del
    último que se va a ver, o la imagen volvería a parpadear al final del clip."""
    k = (c or {}).get("parpadeo") or 0
    return round(3 + 22 * k / 100) if k else 0


def filtros(c, alto, esquina=1.0, visto=(1.0, 1.0)):
    """Los filtros de ffmpeg de la corrección para un cuadro yuv bt709 de rango limitado de `alto` líneas, en orden:
    parpadeo (cuenta con 25 fotogramas por segundo), ruido, neblina, color, claridad, zonas, resplandor, viñeta, nitidez y grano. [] sin corrección. El paso por RGB va a 10 bits (a 8 se pierden un par de niveles).
    `esquina`: la diagonal de esta imagen partida por la de lo que se acabará viendo de ella (la viñeta es del cuadro que se ve).
    `visto`: ver peso_zona; `alto` son las líneas que se ven. El grano a más de ALTO_GRANO lleva etiquetas propias: cabe una sola corrección por grafo."""
    c = c or {}
    res = [f"deflicker=size={mira_delante(c)}"] if c.get("parpadeo") else []
    if c.get("ruido"):
        k = c["ruido"] / 100
        res.append(f"hqdn3d={6 * k:.2f}:{4.5 * k:.2f}:{8 * k:.2f}:{6 * k:.2f}")
    if solo_lut(c) or c.get("montaje") or c.get("vineta") or c.get("zonas") or any(c.get(k) for k in ALREDEDOR):
        fmt = "gbrp10le" if c.get("zonas") or any(c.get(k) for k in ALREDEDOR) else "gbrp16le"        # solo con LUT, sin ir y venir (ver _aplica)
        res += ["scale=in_color_matrix=bt709:in_range=tv:out_range=pc", f"format={fmt}",
                *_en_rgb(c, visto, fmt, alto),
                *(["format=rgb24", _vineta(c, esquina)] if c.get("vineta") else []),
                "scale=out_color_matrix=bt709:out_range=tv", "format=yuv420p"]
    if c.get("nitidez"):
        lado = min(max(int(alto / 270) // 2 * 2 + 3, 3), 13)      # el mismo detalle a cualquier resolución
        res.append(f"unsharp={lado}:{lado}:{1.5 * c['nitidez'] / 100:.3f}")
    if c.get("grano"):
        res += _grano(c, alto)
    return res


def _en_rgb(c, visto, fmt, alto):
    """Los filtros del color sobre una imagen en `fmt`, por orden: lo que quita la neblina, la LUT, la claridad, las zonas, el resplandor y la LUT de
    todo el montaje."""
    mira = lambda k: [_alrededor(k, c[k], visto, fmt)] if c.get(k) else []
    return [*mira("neblina"), *([_aplica(c, fmt)] if solo_lut(c) else []), *mira("claridad"),
            *(_zona(z, visto, fmt, alto) for z in c.get("zonas") or ()), *mira("resplandor"),
            *([_aplica(c["montaje"], fmt)] if c.get("montaje") else [])]


def filtros_foto(c, alto, visto=(1.0, 1.0)):
    """Como `filtros`, para una imagen que ya va en RGB plano (gbrp), como las fotos del montaje. Sin parpadeo ni grano: la foto se
    corrige una vez y se repite, y un grano parado parece suciedad."""
    c = c or {}
    res = []
    if c.get("ruido"):
        k = c["ruido"] / 100
        res += [f"hqdn3d={6 * k:.2f}:{4.5 * k:.2f}:0:0"]
    if x := _en_rgb(c, visto, "gbrp", alto):
        res += ["format=gbrp", *x]
    if c.get("vineta"):
        res += ["format=rgb24", _vineta(c, 1.0)]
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
