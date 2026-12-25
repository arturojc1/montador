"""Corrección del sonido propio de un clip: los parámetros y los filtros de ffmpeg que los aplican, tanto al exportar (sobre
el original) como en la copia corregida de la vista previa (sobre el proxy).

El campo `audio` de un trozo es un dict con solo lo que no es neutro:
  graves_hz            corte de graves: 0 (sin corte) o de 40 a 300 Hz (viento, golpes, motor)
  zumbido              0, 50 o 60: quita el zumbido de la red eléctrica y sus armónicos
  aislar               0 a 100: deja la voz y baja todo lo demás (ver aislar.py; se hace antes que estos filtros)
  ruido                0 a 100: reducción de ruido de fondo
  eq_graves, eq_medios, eq_agudos   −12 a 12 dB
  sibilancia           0 a 100: suaviza las eses
  compresor            0 a 100: iguala lo flojo y lo fuerte
  bajadas              [[desde_s, hasta_s, db]]: trozos, en segundos del vídeo, que suenan más bajo (db de −60, en silencio, a 0): una tos, un golpe
La sonoridad se ajusta después de estos filtros (render.py), así que ninguno cambia cuánto se oye el clip en el montaje.
"""
import math

RANGOS = {"aislar": (0.0, 100.0), "ruido": (0.0, 100.0), "eq_graves": (-12.0, 12.0), "eq_medios": (-12.0, 12.0), "eq_agudos": (-12.0, 12.0),
          "sibilancia": (0.0, 100.0), "compresor": (0.0, 100.0)}
CORTE_HZ = (40.0, 300.0)
ZUMBIDOS = (0, 50, 60)
CAMPOS = ("graves_hz", "zumbido") + tuple(RANGOS)
SILENCIO_DB, MAX_BAJADAS, BAJADA_MIN_S, RAMPA_S = -60.0, 20, 0.04, 0.03      # la rampa: lo que tarda en bajar y en volver, sin chasquidos
# ajustes de partida para lo más corriente
PRESETS = {
    "aislar": {"nombre": "Solo la voz", "audio": {"aislar": 100, "graves_hz": 80}},
    "voz": {"nombre": "Voz clara", "audio": {"graves_hz": 90, "ruido": 35, "eq_medios": 2, "eq_agudos": 1.5, "sibilancia": 20,
                                             "compresor": 45}},
    "viento": {"nombre": "Quitar viento", "audio": {"graves_hz": 200, "ruido": 55, "eq_graves": -6, "compresor": 20}},
    "ambiente": {"nombre": "Ambiente limpio", "audio": {"graves_hz": 60, "ruido": 25}},
}
RETARDO_RUIDO = 1200      # muestras a 48 kHz que retrasa afftdn (25 ms, medidas): se compensan para no descolocar los labios


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _bajadas_invalidas(v):
    if not isinstance(v, (list, tuple)) or len(v) > MAX_BAJADAS:
        return f"audio: bajadas debe ser una lista de hasta {MAX_BAJADAS} trozos"
    for x in v:
        if not (isinstance(x, (list, tuple)) and len(x) == 3 and all(map(_num, x)) and 0 <= x[0] and x[0] + BAJADA_MIN_S <= x[1] and SILENCIO_DB <= x[2] <= 0):
            return f"audio: cada bajada es [desde_s, hasta_s, db], con db de {SILENCIO_DB:g} a 0"
    return None


def invalido(a):
    """Texto del error si la corrección `a` no vale, o None."""
    if not isinstance(a, dict):
        return "audio debe ser un objeto con las correcciones"
    raros = sorted(set(map(str, a)) - set(CAMPOS) - {"bajadas"})
    if raros:
        return f"audio: no existe {', '.join(raros)} (hay {', '.join(CAMPOS)})"
    if "graves_hz" in a and not (_num(a["graves_hz"]) and (a["graves_hz"] == 0 or CORTE_HZ[0] <= a["graves_hz"] <= CORTE_HZ[1])):
        return f"audio: graves_hz debe ser 0 o un número entre {CORTE_HZ[0]:g} y {CORTE_HZ[1]:g}"
    if "zumbido" in a and not (_num(a["zumbido"]) and a["zumbido"] in ZUMBIDOS):
        return "audio: zumbido debe ser 0, 50 o 60"
    for k, (x, y) in RANGOS.items():
        if k in a and not (_num(a[k]) and x <= a[k] <= y):
            return f"audio: {k} debe ser un número entre {x:g} y {y:g}"
    return _bajadas_invalidas(a["bajadas"]) if "bajadas" in a else None


def limpio(a):
    """La corrección sin lo neutro; {} si no queda nada."""
    res = {}
    for k in CAMPOS:
        if k in a:
            v = round(float(a[k]), 2)
            if v:
                res[k] = int(v) if v == int(v) else v
    if (b := sorted([round(float(x), 2) for x in y] for y in a.get("bajadas") or () if y[2])):
        res["bajadas"] = b
    return res


def fundir(actual, cambios):
    """`actual` con `cambios` encima (None quita el campo), limpio. ValueError si no vale."""
    res = {k: v for k, v in {**(actual or {}), **cambios}.items() if v is not None}
    error = invalido(res)
    if error:
        raise ValueError(error)
    return limpio(res)


def _ganancia(bajadas, desde_s, v):
    """La ganancia de las `bajadas` en cada instante `t` de un sonido que empieza en el segundo `desde_s` del vídeo y va a velocidad `v`."""
    r, partes = RAMPA_S, []
    for a, b, db in bajadas:
        a, b = (a - desde_s) / v, (b - desde_s) / v
        if b > 0:
            g = 0 if db <= SILENCIO_DB else 10 ** (db / 20)
            partes.append(f"(1-{1 - g:.5f}*clip(min(t-{a:.3f},{b:.3f}-t)/{r}+0.5,0,1))")
    return "*".join(partes)


def filtros(a, desde_s=None, v=1):
    """Los filtros de la corrección, en el orden de una cadena de voz: limpiar, ecualizar, comprimir y bajar trozos. [] sin corrección. `desde_s`: el
    segundo del vídeo en que empieza el sonido, ya a velocidad `v`; sin él no se bajan (al medir la sonoridad no cuentan)."""
    a = a or {}
    if not limpio(a):
        return []
    res = ["aresample=48000"]
    if a.get("graves_hz"):
        res.append(f"highpass=f={a['graves_hz']:g}:p=2")
    if a.get("zumbido"):
        res += [f"bandreject=f={a['zumbido'] * k:g}:t=h:w={2 + 2 * k}" for k in (1, 2, 3, 4)]
    if a.get("ruido"):
        k = a["ruido"] / 100
        res += [f"apad=pad_len={RETARDO_RUIDO}", f"afftdn=nr={3 + 27 * k:.1f}:nf={-45 + 15 * k:.1f}:tn=1",
                f"atrim=start_sample={RETARDO_RUIDO}", "asetpts=N/SR/TB"]
    if a.get("eq_graves"):
        res.append(f"bass=g={a['eq_graves']:g}:f=150:t=q:w=0.6")
    if a.get("eq_medios"):
        res.append(f"equalizer=f=2200:t=q:w=0.8:g={a['eq_medios']:g}")
    if a.get("eq_agudos"):
        res.append(f"treble=g={a['eq_agudos']:g}:f=7000:t=q:w=0.6")
    if a.get("sibilancia"):
        res.append(f"deesser=i={a['sibilancia'] / 100:.2f}:m=0.5:f=0.5")
    if a.get("compresor"):
        k = a["compresor"] / 100
        res.append(f"acompressor=threshold={-14 - 14 * k:.1f}dB:ratio={1.5 + 3.5 * k:.2f}:attack=8:release=180:"
                   f"makeup={1 + 1.6 * k:.2f}:knee=6")
    if desde_s is not None and (g := _ganancia(a.get("bajadas") or (), desde_s, v)):
        res += ["asetnsamples=n=240:p=0", f"volume='{g}':eval=frame"]         # de 5 en 5 ms: con los bloques de siempre se notarían los escalones
    return res
