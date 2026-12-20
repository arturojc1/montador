"""Música: pulsos, compás, energía y estribillo de cada canción (musica.json), su ajuste a mano y los tramos.

- `analizar(ruta)` necesita numpy (se importa solo ahí); `ajustar`, `compases`, `tramo` y `metronomo` no.
- Las canciones originales nunca se tocan: el estudio usa copias mp3 ligeras en <proyecto>/audio/.
- Lo que se corrige a mano (`montador musica ajustar`) queda en `ajustes` de cada canción y se vuelve a
  aplicar si se reanaliza.

Basado en Suiza '26 (Montaje/herramientas/compas.py y Catalogo/_scripts/musica.py).
"""
import array
import copy
import json
import math
import os
import subprocess
import tempfile
import wave

from . import picos
from .revision import cerrojo_proyecto, con_cerrojo, rev_de

SR, HOP = 8000, 80          # tramas de 10 ms
FPS = SR / HOP
UMBRAL_CONFIANZA = 0.5      # por debajo, la rejilla debe comprobarse de oído (revisar = True)
TIEMPOS_COMPAS = 4          # pulsos por compás por defecto (editable por canción: ajustar --tiempos)
COMPAS_IDEAL = (1.7, 2.2)   # s: compás de 4 pulsos preferido al elegir entre octavas de tempo
VENTANA_ENERGIA = 0.5       # s por punto de la curva de energía
VERSION_ANALISIS = 1
EXTENSIONES = (".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus")
RAZONES = (1, 2, 1 / 2, 3 / 2, 2 / 3, 4 / 3, 3 / 4)


# ---------------------------------------------------------------- utilidades

def _np():
    try:
        import numpy
    except ImportError:
        raise RuntimeError("el análisis de música necesita numpy: usa bin/montador "
                           "(o MONTADOR_PYTHON con un Python que lo tenga)") from None
    return numpy


def _escribir_json(ruta, datos):
    d = os.path.dirname(ruta)
    fd, tmp = tempfile.mkstemp(prefix=".musica.", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=1, allow_nan=False)
            f.write("\n")
        os.replace(tmp, ruta)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _huella(ruta):
    st = os.stat(ruta)
    return {"tam": st.st_size, "mtime": int(st.st_mtime)}


def _pcm(ruta, sr=SR):
    np = _np()
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", ruta, "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                       capture_output=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg no puede leer {ruta}: {r.stderr.decode(errors='replace').strip()[-300:]}")
    pcm = r.stdout[: len(r.stdout) // 2 * 2]
    return np.frombuffer(pcm, dtype="<i2").astype(np.float64)


def preferencia_compas(bpm):
    """Peso (0-1] con el que se prefiere una octava de tempo (×2 / ÷2) cuyo compás de 4 pulsos dure
    COMPAS_IDEAL (1,7-2,2 s, es decir, 109-141 bpm); fuera, cae suave (como la preferencia hacia 120 bpm
    de compas.py). Solo decide entre candidatos de tempo: el compás es siempre de TIEMPOS_COMPAS pulsos."""
    lo, hi = COMPAS_IDEAL
    c = TIEMPOS_COMPAS * 60.0 / bpm
    if lo <= c <= hi:
        return 1.0
    borde = lo if c < lo else hi
    return math.exp(-0.5 * (math.log2(c / borde) / 0.6) ** 2)


# ---------------------------------------------------------------- pulsos (como compas.py, con numpy)

def _envolvente(a):
    """Envolvente de ataques (subida de energía en dB por trama de 10 ms, sin media)."""
    np = _np()
    n = len(a) // HOP
    tr = a[: n * HOP].reshape(n, HOP)
    db = 10 * np.log10((tr * tr).mean(axis=1) + 1.0)
    on = np.concatenate([[0.0], np.maximum(0.0, np.diff(db))])
    return on - on.mean()


def _suma_rejilla(env, periodo, fase):
    np = _np()
    t = np.arange(fase, len(env) - 1, periodo)
    t = t[t < len(env) - 1]   # arange con paso real puede pasarse del final
    i = t.astype(int)
    f = t - i
    return float((env[i] * (1 - f) + env[i + 1] * f).sum())


def _mejor_fase(env, periodo):
    mejor, fase_m = -1e18, 0.0
    for f in range(int(periodo) + 1):
        s = _suma_rejilla(env, periodo, float(f))
        if s > mejor:
            mejor, fase_m = s, float(f)
    return mejor, fase_m


def _periodo_grueso(env):
    """Periodo (tramas) del pulso en 80-160 bpm: autocorrelación en L, 2L, 3L y 4L, con preferencia
    suave hacia 120 bpm, refinada en pasos de 0,05 tramas."""
    n = len(env)
    e = env - env.mean()
    cache = {}

    def ac(lag):
        if lag not in cache:
            cache[lag] = float(e[lag:] @ e[: n - lag]) / (n - lag)
        return cache[lag]

    def acf(x):
        i = int(x)
        return ac(i) + (x - i) * (ac(i + 1) - ac(i))

    def serie(L):
        ks = [k for k in (1, 2, 3, 4) if k * L < n / 2] or [1]
        return sum(acf(k * L) for k in ks) / len(ks)

    def peso(L):
        return preferencia_compas(60 * FPS / L)

    l0, l1 = int(FPS * 60 / 160), int(FPS * 60 / 80) + 1
    mejor, L_m = -1e18, float(l0)
    for L in range(l0, l1 + 1):
        sc = peso(L) * serie(L)
        if sc > mejor:
            mejor, L_m = sc, float(L)
    mejor2, L_f = -1e18, L_m
    x = L_m - 1.0
    while x <= L_m + 1.0:
        sc = serie(x)
        if sc > mejor2:
            mejor2, L_f = sc, x
        x += 0.05
    return L_f


def _seguir(env, per0, tol=4):
    """Pulsos (tramas) que siguen el tiempo local: cada pulso previsto va al ataque más fuerte a ±tol
    tramas; sin ataque claro se queda en la rejilla."""
    n = len(env)
    lista = env.tolist()
    mejor, fase, per_ini = -1e18, 0.0, per0
    q = per0 * 0.97
    while q <= per0 * 1.03:
        sc, f = _mejor_fase(env[:1500], q)
        sc /= (min(n, 1500) / q)
        if sc > mejor:
            mejor, fase, per_ini = sc, f, q
        q += 0.1
    rej = [lista[int(t)] for t in _rango(fase, n - 1, per_ini)]
    umbral = 0.25 * max(0.0, sum(rej) / max(1, len(rej)))
    t, per, out, prev = fase, per_ini, [], None
    while t < n - 1:
        lo, hi = max(0, int(round(t)) - tol), min(n - 1, int(round(t)) + tol)
        pico = max(range(lo, hi + 1), key=lambda i: (lista[i], -abs(i - t)))
        if lista[pico] > umbral:
            if prev is not None:
                per = min(per0 * 1.03, max(per0 * 0.97, 0.8 * per + 0.2 * (pico - prev)))
            real = float(pico)
        else:
            real = t
        if prev is not None and real - prev < 0.6 * per0:   # ni retroceder ni amontonarse
            real = prev + per
        out.append(real)
        prev = real
        t = real + per
    return out


def _rango(desde, hasta, paso):
    t = desde
    while t < hasta:
        yield t
        t += paso


def _fuerzas(env, tr):
    """Máximo de la envolvente a ±1 trama de cada instante (en tramas)."""
    np = _np()
    i = np.clip(np.rint(np.asarray(tr)).astype(int), 0, len(env) - 1)
    lo, hi = np.clip(i - 1, 0, len(env) - 1), np.clip(i + 1, 0, len(env) - 1)
    return np.maximum(np.maximum(env[lo], env[i]), env[hi])


def _fuertes(env):
    """Ataques fuertes: cuarto superior de los máximos locales positivos."""
    np = _np()
    c = env[1:-1]
    picos = np.nonzero((c > 0) & (c >= env[:-2]) & (c > env[2:]))[0] + 1
    if len(picos) == 0:
        return picos
    corte = np.sort(env[picos])[int(len(picos) * 0.75)]
    return picos[env[picos] >= corte]


def _puntuar(env, tr, fuertes):
    """(ataque medio EN los pulsos − en los puntos intermedios) × cobertura de los ataques fuertes.
    Devuelve (puntuación, claridad); la claridad (−1..1) es ~0 cuando los pulsos no destacan (ruido)."""
    np = _np()
    if len(tr) < 3:
        return -1e9, 0.0
    t = np.asarray(tr)
    en = float(_fuerzas(env, t).mean())
    medio = float(_fuerzas(env, (t[:-1] + t[1:]) / 2).mean())
    claridad = (en - medio) / (abs(en) + abs(medio) + 1e-9)
    if len(fuertes) == 0:
        return en - medio, claridad
    pos = np.rint(t).astype(int)
    j = np.searchsorted(pos, fuertes)
    izq = np.abs(fuertes - pos[np.clip(j - 1, 0, len(pos) - 1)])
    der = np.abs(pos[np.clip(j, 0, len(pos) - 1)] - fuertes)
    cob = float((np.minimum(izq, der) <= 3).mean())
    return (en - medio) * cob, claridad


def _fase_compas(env, tr, tpc):
    """Índice (0..tpc-1) del pulso con más acento medio: se toma como inicio de compás."""
    acc = []
    for j in range(tpc):
        v = _fuerzas(env, tr[j::tpc]) if tr[j::tpc] else []
        acc.append(float(v.mean()) if len(v) else -1e9)
    return max(range(tpc), key=lambda j: acc[j])


def _rejilla_de_pulsos(env):
    if len(env) < 4 * FPS:
        raise ValueError("canción demasiado corta para buscar el pulso (menos de 4 s)")
    per0 = _periodo_grueso(env)
    fuertes = _fuertes(env)
    cands = []
    for r in RAZONES:
        per = per0 * r
        bpm_c = 60 * FPS / per
        if r != 1 and not (80 <= bpm_c <= 160):
            continue
        if any(abs(per / c[1] - 1) < 0.03 for c in cands):
            continue
        tr = _seguir(env, per)
        sc, clar = _puntuar(env, tr, fuertes)
        sc *= preferencia_compas(bpm_c)   # entre octavas, la que da un compás de 1,7-2,2 s
        if r != 1:
            sc /= 1.15   # la razón de la autocorrelación solo cede ante una mejora clara
        cands.append((sc, per, tr, clar))
    cands.sort(key=lambda c: -c[0])
    mejor = cands[0]
    if len(cands) > 1 and mejor[0] > 0:
        separacion = max(0.0, min(1.0, (mejor[0] - cands[1][0]) / mejor[0]))
        alt = round(60 * FPS / cands[1][1], 1)
    else:
        separacion, alt = (1.0 if mejor[0] > 0 else 0.0), None
    # Dudosa si el segundo candidato se le acerca, si los pulsos apenas destacan de los puntos intermedios
    # o si la envolvente casi no se repite con ese periodo (ruido: ~0,01-0,04; clics: ~1; canciones: 0,03-0,3).
    tr = mejor[2]
    periodicidad = _periodicidad(env, (tr[-1] - tr[0]) / (len(tr) - 1)) if len(tr) > 1 else 0.0
    confianza = max(0.0, min(separacion, mejor[3], periodicidad / 0.1))
    return tr, alt, confianza


def _periodicidad(env, per):
    """Autocorrelación normalizada de la envolvente en 1-4 periodos (máximo a ±1 trama)."""
    e = env - env.mean()
    n = len(e)
    a0 = float(e @ e) / n
    if a0 <= 0:
        return 0.0
    vals = []
    for k in (1, 2, 3, 4):
        L0 = int(round(k * per))
        lags = [L for L in (L0 - 1, L0, L0 + 1) if 0 < L < n // 2]
        if lags:
            vals.append(max(float(e[L:] @ e[: n - L]) / (n - L) for L in lags))
    return sum(vals) / len(vals) / a0 if vals else 0.0


# ---------------------------------------------------------------- energía y estribillo

def _energia(a):
    """Curva [{t, rms}] cada VENTANA_ENERGIA s; rms lineal respecto a fondo de escala (0-1)."""
    np = _np()
    paso = int(SR * VENTANA_ENERGIA)
    n = max(1, int(math.ceil(len(a) / paso)))
    res = []
    for k in range(n):
        tr = a[k * paso:(k + 1) * paso] / 32768.0
        rms = float(np.sqrt((tr * tr).mean())) if len(tr) else 0.0
        res.append({"t": round(k * VENTANA_ENERGIA, 2), "rms": round(rms, 4)})
    return res


def _estribillo(a, inicios_compas, duracion):
    """Primera subida sostenida a la meseta de energía alta, en un inicio de compás; None si la canción
    no tiene un contraste claro (menos de 3 dB entre sus partes flojas y fuertes).

    Por compás: dB de su energía. Umbral al 80 % entre el percentil 20 y el 90. Es estribillo el primer
    compás (pasado el 8 % de la canción) que cruza el umbral desde abajo y lo mantiene 8 compases (a ±1 dB).
    Probado con Suiza: On Top Of The World exacto (50,4 s), Pompeii un compás tarde, What You Know ~14 s
    antes; siempre se puede corregir con `montador musica ajustar --estribillo`."""
    np = _np()
    bordes = list(inicios_compas) + [duracion]
    db = []
    for t0, t1 in zip(bordes, bordes[1:]):
        tr = a[int(t0 * SR):int(t1 * SR)] / 32768.0
        db.append(10 * math.log10(float((tr * tr).mean()) + 1e-12) if len(tr) else -120.0)
    sost = 8
    if len(db) < sost + 2:
        return None
    lo, hi = float(np.percentile(db, 20)), float(np.percentile(db, 90))
    if hi - lo < 3.0:
        return None
    umbral = lo + 0.8 * (hi - lo)
    for j in range(1, len(db) - sost + 1):
        if bordes[j] < 0.08 * duracion:
            continue
        tramo = db[j:j + sost]
        if db[j - 1] < umbral and min(tramo) >= umbral - 1.0 and sum(tramo) / sost >= umbral:
            return bordes[j]
    return None


# ---------------------------------------------------------------- API

def analizar(ruta):
    """Analiza una canción: pulsos, compás, confianza, energía y estribillo. Necesita numpy."""
    ruta = os.path.abspath(ruta)
    a = _pcm(ruta)
    duracion = round(len(a) / SR, 3)
    env = _envolvente(a)
    tr, alt, confianza = _rejilla_de_pulsos(env)
    pulsos = [round(t / FPS, 4) for t in tr]
    bpm = 60 * FPS * (len(tr) - 1) / (tr[-1] - tr[0])
    tpc = TIEMPOS_COMPAS
    fase = _fase_compas(env, tr, tpc)   # entre los tpc pulsos candidatos a abrir compás
    e = {
        "cancion": os.path.splitext(os.path.basename(ruta))[0],
        "archivo": os.path.basename(ruta),
        "ruta": ruta,
        "huella": _huella(ruta),
        "version_analisis": VERSION_ANALISIS,
        "duracion_s": duracion,
        "bpm": round(bpm, 2),
        "bpm_alternativo": alt,
        "pulsos": pulsos,
        "tiempos_compas": tpc,
        "compas_s": round(tpc * 60 / bpm, 4),
        "fase_compas": fase,
        "fase_s": pulsos[fase],
        "confianza": round(confianza, 3),
        "energia": _energia(a),
        "estribillo_s": None,
        "estribillo_auto": None,
        "revisar": confianza < UMBRAL_CONFIANZA,
        "bpm_forzado": None,
        "ajustes": {},
    }
    est = _estribillo(a, compases(e), duracion)
    e["estribillo_s"] = e["estribillo_auto"] = None if est is None else round(est, 4)
    return e


def compases(entrada):
    """Inicios de compás (s de la canción): cada `tiempos_compas` pulsos desde `fase_compas`."""
    return entrada["pulsos"][entrada["fase_compas"]::entrada.get("tiempos_compas") or TIEMPOS_COMPAS]


def _al_compas(entrada, t):
    bars = compases(entrada)
    if not bars:
        raise ValueError(f"{entrada.get('cancion')}: la rejilla no tiene compases")
    return min(bars, key=lambda c: abs(c - t))


def _rejilla_fija(bpm, ancla, duracion):
    """Pulsos ancla + k·60/bpm dentro de [0, duracion] (la rejilla se extiende hacia atrás desde el ancla)."""
    per = 60.0 / bpm
    k0 = -int(math.floor(ancla / per + 1e-9))
    k1 = int(math.floor((duracion - ancla) / per + 1e-9))
    return [round(ancla + k * per, 4) for k in range(k0, k1 + 1)]


def _en_cancion(entrada, nombre, t):
    t = float(t)
    if not (0 <= t <= entrada["duracion_s"]):
        raise ValueError(f"{nombre} {t} s fuera de la canción (0-{entrada['duracion_s']} s)")
    return t


def ajustar(entrada, bpm=None, fase=None, estribillo=None, sin_estribillo=False, tiempos=None):
    """Corrección a mano; devuelve una copia (no modifica `entrada`).

    - `bpm` (y `fase`, en s, un inicio de compás): rejilla fija fase + k·60/bpm en toda la canción; se
      guarda `bpm_forzado`. Sin `fase` se ancla en la `fase_s` actual.
    - Solo `fase`: con `bpm_forzado`, rehace la rejilla fija; si no, el compás pasa a empezar en el pulso
      detectado más cercano (los pulsos no cambian).
    - `tiempos`: pulsos por compás (3 para un 3/4); el compás sigue empezando en `fase` o en la `fase_s`
      actual.
    - `estribillo` (s): se lleva al inicio de compás más cercano. Si cambia la rejilla y no se da, el
      estribillo pedido (o el que hubiera) se vuelve a llevar al compás. `sin_estribillo` lo quita.
    - `revisar` pasa a False solo si se corrige la rejilla (`bpm` o `fase`) o si se llama sin nada
      (rejilla comprobada de oído: queda `confirmado` en `ajustes`, con la `huella_confirmado` del fichero). El estribillo o los tiempos solos no
      la dan por buena.
    - Lo pedido se acumula en `ajustes` y se reaplica al reanalizar.
    """
    e = copy.deepcopy(entrada)
    ajustes = dict(e.get("ajustes") or {})
    confirmar = bpm is None and fase is None and estribillo is None and not sin_estribillo and tiempos is None
    if bpm is not None:
        bpm = float(bpm)
        if not (20 <= bpm <= 400):
            raise ValueError(f"bpm {bpm} fuera de rango (20-400)")
    if tiempos is not None:
        if int(tiempos) != tiempos or not (2 <= tiempos <= 12):
            raise ValueError(f"tiempos por compás {tiempos} no válido (entero de 2 a 12)")
        tiempos = int(tiempos)
    if fase is not None:
        fase = _en_cancion(e, "fase", fase)
    if estribillo is not None:
        estribillo = _en_cancion(e, "estribillo", estribillo)
    e["tiempos_compas"] = tiempos or e.get("tiempos_compas") or TIEMPOS_COMPAS
    tpc = e["tiempos_compas"]
    bpm_rejilla = bpm if bpm is not None else (e.get("bpm_forzado") if fase is not None else None)
    ancla = fase if fase is not None else e["fase_s"]
    if bpm_rejilla:
        e["pulsos"] = _rejilla_fija(bpm_rejilla, ancla, e["duracion_s"])
        e["bpm"] = e["bpm_forzado"] = _num(bpm_rejilla)
    if bpm_rejilla or fase is not None or tiempos is not None:
        k = min(range(len(e["pulsos"])), key=lambda i: abs(e["pulsos"][i] - ancla))
        e["fase_compas"] = k % tpc
    e["compas_s"] = round(tpc * 60 / e["bpm"], 4)
    e["fase_s"] = e["pulsos"][e["fase_compas"]]
    cambia_rejilla = bool(bpm_rejilla) or fase is not None or tiempos is not None
    if sin_estribillo:
        e["estribillo_s"] = None
    elif estribillo is not None:
        e["estribillo_s"] = _al_compas(e, estribillo)
    elif e.get("estribillo_s") is not None and cambia_rejilla:
        # el instante pedido a mano, si lo hay (no el ya ajustado a la rejilla anterior)
        e["estribillo_s"] = _al_compas(e, ajustes.get("estribillo", e["estribillo_s"]))
    for clave, valor in (("bpm", _num(bpm) if bpm is not None else None), ("fase", fase),
                         ("tiempos", tiempos), ("estribillo", estribillo)):
        if valor is not None:
            ajustes.pop(clave, None)
            ajustes[clave] = valor
    if sin_estribillo:
        ajustes.pop("estribillo", None)
        ajustes["sin_estribillo"] = True
    elif estribillo is not None:
        ajustes.pop("sin_estribillo", None)
    if confirmar:
        ajustes["confirmado"] = True
        if e.get("huella"):
            # la confirmación vale para este fichero: si cambia, se vuelve a pedir que se revise
            ajustes["huella_confirmado"] = e["huella"]
    e["ajustes"] = ajustes
    if confirmar or bpm is not None or fase is not None:
        e["revisar"] = False
    return e


def _num(x):
    """120.0 -> 120 (más legible en musica.json)."""
    return int(x) if float(x).is_integer() else float(x)


def reaplicar(entrada, ajustes):
    """Vuelve a aplicar sobre un análisis nuevo lo corregido a mano (en el mismo orden de ajustar).
    La confirmación de oído (`confirmado`) se pierde si el fichero ha cambiado desde que se dio
    (`huella_confirmado` distinta de la huella nueva): `revisar` vuelve a ser la del análisis."""
    if not ajustes:
        return entrada
    ajustes = dict(ajustes)
    hc = ajustes.get("huella_confirmado")
    if hc is not None and entrada.get("huella") is not None and hc != entrada["huella"]:
        ajustes.pop("confirmado", None)
        ajustes.pop("huella_confirmado", None)
        if not ajustes:
            return entrada
    e = ajustar(entrada, bpm=ajustes.get("bpm"), fase=ajustes.get("fase"), tiempos=ajustes.get("tiempos"),
                estribillo=ajustes.get("estribillo"), sin_estribillo=bool(ajustes.get("sin_estribillo")))
    if ajustes.get("confirmado"):
        e = ajustar(e)
    e["ajustes"] = dict(ajustes)
    return e


def tramo(entrada, inicio_s=0.0, fin_s=None):
    """Tramo de compás a compás, con el formato de tramos.json de Suiza: inicio y fin en el inicio de
    compás más cercano (fin None: hasta el último inicio de compás), pulsos relativos al inicio del tramo
    (el primero abre compás: fase_compas 0) y estribillo_s en s de la canción, o None si cae fuera."""
    bars = compases(entrada)
    if not bars:
        raise ValueError(f"{entrada.get('cancion')}: la rejilla no tiene compases")
    ini = min(bars, key=lambda c: abs(c - inicio_s))
    if fin_s is None:
        fin = bars[-1]
    else:
        fin = min(bars, key=lambda c: abs(c - fin_s))
        if fin <= ini:
            siguientes = [c for c in bars if c > ini]
            fin = siguientes[0] if siguientes else ini
    if fin <= ini:
        raise ValueError(f"{entrada.get('cancion')}: tramo vacío ({inicio_s}-{fin_s} s)")
    rel = [round(p - ini, 4) for p in entrada["pulsos"] if ini - 1e-6 <= p <= fin + 1e-6]
    est = entrada.get("estribillo_s")
    return {
        "cancion": entrada["cancion"],
        "archivo": entrada["archivo"],
        "ruta": entrada.get("ruta"),
        "inicio_s": round(ini, 4),
        "fin_s": round(fin, 4),
        "bpm": entrada["bpm"],
        "pulsos": rel,
        "tiempos_compas": entrada.get("tiempos_compas") or TIEMPOS_COMPAS,   # compases: (len(pulsos)-1)//tiempos
        "compas_s": entrada["compas_s"],
        "fase_compas": 0,
        "estribillo_s": est if est is not None and ini <= est < fin else None,
        "bpm_alternativo": entrada.get("bpm_alternativo"),
        "confianza": entrada["confianza"],
        "revisar": entrada["revisar"],
    }


def metronomo(entrada, inicio_s, fin_s, salida):
    """mp3 del tramo [inicio_s, fin_s] (fin None: final) con un clic en cada pulso; el del inicio de
    compás, más agudo y fuerte. Para comprobar la rejilla de oído. Escribe `salida` de forma atómica."""
    fin_s = entrada["duracion_s"] if fin_s is None else fin_s
    if fin_s <= inicio_s:
        raise ValueError(f"tramo vacío ({inicio_s}-{fin_s} s)")
    sr = 44100
    n = int((fin_s - inicio_s) * sr)
    buf = array.array("h", bytes(2 * n))
    inicios = set(compases(entrada))

    def clic(t, f, ms, amp):
        i0, largo = int(t * sr), int(ms / 1000 * sr)
        for k in range(largo):
            if 0 <= i0 + k < n:
                buf[i0 + k] = int(amp * math.sin(2 * math.pi * f * k / sr) * (1 - k / largo))

    for p in entrada["pulsos"]:
        if inicio_s - 1e-6 <= p <= fin_s:
            if p in inicios:
                clic(p - inicio_s, 2500, 50, 28000)
            else:
                clic(p - inicio_s, 1200, 30, 16000)
    salida = os.path.abspath(salida)
    carpeta = os.path.dirname(salida)
    os.makedirs(carpeta, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        wav = os.path.join(d, "clics.wav")
        with wave.open(wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(buf.tobytes())
        fd, tmp = tempfile.mkstemp(prefix=".metronomo.", suffix=".tmp.mp3", dir=carpeta)
        os.close(fd)
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{inicio_s:.4f}", "-t", f"{fin_s - inicio_s:.4f}",
                            "-i", entrada["ruta"], "-i", wav, "-filter_complex",
                            "[0:a]aformat=channel_layouts=stereo,volume=0.7[a];"
                            "[1:a]aformat=channel_layouts=stereo[b];"
                            "[a][b]amix=inputs=2:duration=longest:normalize=0",
                            "-vn", "-t", f"{fin_s - inicio_s:.4f}", "-c:a", "libmp3lame", "-b:a", "128k", tmp],
                           check=True, capture_output=True, stdin=subprocess.DEVNULL)
            os.replace(tmp, salida)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise


# ---------------------------------------------------------------- proyecto: musica.json y audio/

def cargar(d):
    """Canciones de <d>/musica.json ([] si no existe)."""
    ruta = os.path.join(d, "musica.json")
    if not os.path.exists(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)
    return datos["canciones"] if isinstance(datos, dict) else datos


def guardar(d, canciones):
    _escribir_json(os.path.join(d, "musica.json"), {"canciones": canciones})


def buscar(canciones, nombre):
    """La canción por nombre (sin extensión), archivo o ruta; ValueError si no está o es ambigua."""
    exactas = [c for c in canciones if nombre in (c["cancion"], c["archivo"], c["ruta"])]
    if not exactas:
        bajo = nombre.casefold()
        exactas = [c for c in canciones if bajo in c["cancion"].casefold()]
    if not exactas:
        disponibles = ", ".join(f"«{c['cancion']}»" for c in canciones) or "ninguna (¿falta montador musica analizar?)"
        raise ValueError(f"no hay ninguna canción «{nombre}» en musica.json; hay: {disponibles}")
    if len(exactas) > 1:
        raise ValueError(f"«{nombre}» es ambiguo: " + ", ".join(f"«{c['cancion']}»" for c in exactas))
    return exactas[0]


def canciones_de(carpetas, proyecto_d=None):
    """Rutas de las canciones (recursivo, ordenadas) de las carpetas de música. Se salta las carpetas
    ocultas, las de un proyecto de montaje (con proyecto.json) y, si se da `proyecto_d`, sus audio/ y
    previas/ (por si la carpeta de música contiene el propio proyecto)."""
    res = []
    propias = set()
    if proyecto_d:
        propias = {os.path.realpath(os.path.join(proyecto_d, x)) for x in ("audio", "previas")}
    for c in carpetas:
        if os.path.exists(os.path.join(c, "proyecto.json")):
            continue
        for raiz, dirs, ficheros in os.walk(c):
            dirs[:] = sorted(x for x in dirs if not x.startswith(".")
                             and not os.path.exists(os.path.join(raiz, x, "proyecto.json"))
                             and os.path.realpath(os.path.join(raiz, x)) not in propias)
            for f in sorted(ficheros):
                if f.lower().endswith(EXTENSIONES) and not f.startswith("."):
                    res.append(os.path.join(raiz, f))
    return res


def _nombre_audio(e, usados):
    base = e["cancion"].replace("/", "_") or "cancion"
    nombre, k = f"{base}.mp3", 2
    while nombre in usados:
        nombre, k = f"{base} ({k}).mp3", k + 1
    usados.add(nombre)
    return f"audio/{nombre}"


def _copia_ligera(origen, destino):
    """mp3 de 128 kbps (estéreo, 44,1 kHz) para el estudio; atómico. El original no se toca."""
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".audio.", suffix=".tmp.mp3", dir=os.path.dirname(destino))
    os.close(fd)
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", origen, "-vn", "-ac", "2", "-ar", "44100",
                        "-c:a", "libmp3lame", "-b:a", "128k", tmp],
                       check=True, capture_output=True, stdin=subprocess.DEVNULL)
        os.replace(tmp, destino)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _dentro(ruta, carpeta):
    carpeta = os.path.abspath(carpeta)
    return os.path.abspath(ruta).startswith(carpeta.rstrip(os.sep) + os.sep)


def analizar_proyecto(d, rehacer=False, progreso=None):
    """Analiza las canciones de `carpetas_musica` y escribe musica.json y audio/.

    - Una canción ya analizada con la misma huella (tamaño y mtime) no se reanaliza (salvo `rehacer`);
      si se reanaliza, sus ajustes a mano se reaplican. La anterior se busca por ruta y, si la carpeta
      se ha movido, por archivo + huella.
    - Si una carpeta de música no existe (disco desconectado), sus canciones de musica.json se conservan
      con `ausente: true` y sus ajustes, y se avisa: nunca se pierden.
    - Un fallo en una canción no para el resto: va a `errores` (y la anterior, si la había, se conserva).
    Devuelve (canciones, errores, avisos)."""
    from . import proyecto
    p = proyecto.cargar(d)
    rev0 = rev_de(d, ["musica.json"])      # el análisis es largo y va fuera del cerrojo: al final se comprueba
    previas = cargar(d)
    por_ruta = {c["ruta"]: c for c in previas}
    usadas = set()        # id() de las previas ya emparejadas
    canciones, errores, avisos, usados = [], [], [], set()
    crudas, base = {}, {}   # por ruta: el análisis nuevo y los ajustes de la previa sobre los que se aplicó
    carpetas = p.get("carpetas_musica") or []
    faltan = [c for c in carpetas if not os.path.isdir(c)]
    for c in faltan:
        avisos.append(f"no existe la carpeta de música {c}: conservo sus canciones de musica.json "
                      "(marcadas como ausentes) con sus ajustes")
    presentes = [c for c in carpetas if os.path.isdir(c)]
    rutas = canciones_de(presentes, d)

    def previa_de(ruta):
        prev = por_ruta.get(ruta)
        if prev is None or id(prev) in usadas:
            try:
                h = _huella(ruta)
            except OSError:
                return None
            nombre = os.path.basename(ruta)
            prev = next((c for c in previas if id(c) not in usadas and c["ruta"] not in rutas
                         and c.get("archivo") == nombre and c.get("huella") == h), None)
        if prev is not None:
            usadas.add(id(prev))
        return prev

    emparejadas = [(ruta, previa_de(ruta)) for ruta in rutas]
    # las ausentes, primero: sus copias en audio/ conservan el nombre
    ausentes = [c for c in previas if id(c) not in usadas and any(_dentro(c["ruta"], f) for f in faltan)]
    for c in ausentes:
        c["ausente"] = True
        base[c["ruta"]] = c.get("ajustes")      # un ajuste concurrente a una ausente tampoco se pierde
        if c.get("audio"):
            usados.add(os.path.basename(c["audio"]))
    for ruta, prev in emparejadas:
        base[ruta] = (prev or {}).get("ajustes")     # antes de analizar: si el análisis falla, el ajuste concurrente tampoco se pierde
        if prev is not None and prev.get("ruta") != ruta:
            base[prev["ruta"]] = prev.get("ajustes")
        try:
            vigente = (prev is not None and not rehacer and prev.get("huella") == _huella(ruta)
                       and prev.get("version_analisis") == VERSION_ANALISIS)
            if vigente:
                e = dict(prev, ruta=ruta, archivo=os.path.basename(ruta))
                e.pop("ausente", None)
            else:
                if progreso:
                    progreso(f"Analizando {os.path.basename(ruta)}…")
                cruda = analizar(ruta)
                crudas[ruta] = copy.deepcopy(cruda)
                e = reaplicar(cruda, (prev or {}).get("ajustes"))
            audio = (prev or {}).get("audio")
            if not audio or os.path.basename(audio) in usados:
                audio = _nombre_audio(e, usados)
            usados.add(os.path.basename(audio))
            e["audio"] = audio
            destino = os.path.join(d, audio)
            if not vigente or not os.path.exists(destino):
                _copia_ligera(ruta, destino)
            try:
                picos_de = picos.ruta_de(destino)
                if not os.path.exists(picos_de) or os.path.getmtime(picos_de) < os.path.getmtime(destino):
                    picos.generar(destino, picos_de)
            except (RuntimeError, OSError) as err:      # sin picos la Línea dibuja la energía: no es un fallo de la canción
                avisos.append(f"no se pudieron calcular los picos de onda de {os.path.basename(ruta)}: {err}")
            canciones.append(e)
        except (RuntimeError, ValueError, OSError, subprocess.CalledProcessError) as err:
            errores.append((ruta, str(err)))
            if prev is not None:
                canciones.append(prev)
    canciones.extend(ausentes)
    with cerrojo_proyecto(d):
        if rev_de(d, ["musica.json"]) != rev0:
            # alguien (el estudio, `musica ajustar`) cambió musica.json durante el análisis: sus ajustes mandan
            actuales = {c.get("ruta"): c for c in cargar(d)}
            for i, e in enumerate(canciones):
                cur = actuales.get(e.get("ruta"))
                if cur is None or e.get("ruta") not in base or cur.get("ajustes") == base[e["ruta"]]:
                    continue
                if e["ruta"] in crudas:
                    nuevo = reaplicar(copy.deepcopy(crudas[e["ruta"]]), cur.get("ajustes"))
                else:
                    nuevo = dict(cur, ruta=e["ruta"], archivo=os.path.basename(e["ruta"]))
                    if e.get("ausente"):
                        nuevo["ausente"] = True
                    else:
                        nuevo.pop("ausente", None)
                nuevo["audio"] = e.get("audio")
                canciones[i] = nuevo
        guardar(d, canciones)
    return canciones, errores, avisos


@con_cerrojo
def ajustar_en_proyecto(d, nombre, **kw):
    """`ajustar` sobre la canción `nombre` de musica.json, guardando el resultado. Devuelve la entrada."""
    canciones = cargar(d)
    e = buscar(canciones, nombre)
    nueva = ajustar(e, **kw)
    canciones[canciones.index(e)] = nueva
    guardar(d, canciones)
    return nueva

