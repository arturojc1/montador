"""Una canción a medida: el mismo tramo, más corto o más largo, saltando de un compás a otro que suene igual (como el «Remix» de otros editores).

El tramo guarda sus `saltos`, [[desde_s, hasta_s], …], en segundos de la canción y en el orden en que suenan: al llegar a `desde` se sigue por
`hasta` (hacia delante acorta, hacia atrás alarga). Empieza y acaba donde el tramo, y pasa por el estribillo si puede.

Con ellos se escribe una canción nueva (`preparar`): una copia ligera en audio/, para oírla en la Línea, y otra sin pérdida en .cache/musica/,
para exportar. Se rehacen solas si faltan. Para lo demás es una canción como otra cualquiera, con sus pulsos y su onda (`entrada`): reproducirla
no cuesta nada más. Buscar los saltos necesita numpy; usarlos, no.
"""
import bisect
import functools
import hashlib
import json
import math
import os
import subprocess
import tempfile
import time

from . import musica, picos

SR, VENTANA, PASO = 22050, 4096, 1024
SEGUIDOS = 4                  # compases que suenan seguidos, como poco, entre dos saltos
POR_SALTO = 0.35              # lo que cuesta un salto aunque suene igual: cuantos menos, mejor
FUERA_DE_FRASE = 0.15         # y lo que se añade si no salta un múltiplo de 4 compases, que es lo que suele medir una frase
BUSCA_S = 0.045               # cuánto se corre un salto para que los golpes caigan a la vez
CRUCE_S = 0.04                # el fundido entre lo que acaba y lo que entra
BUENO, REGULAR = 0.9, 1.5     # hasta aquí un salto (`parecido`) no se nota, o se nota poco
PREFIJO = "a medida "
DIAS_GUARDADA = 7             # una canción a medida que ya no usa nadie se borra a los días: si vuelve a hacer falta se rehace
EPS = 1e-6


# --- los saltos ----------------------------------------------------------------------------------------------------

def invalidos(saltos, inicio_s, fin_s):
    """Texto del error si `saltos` no valen para ese tramo, o None."""
    if not isinstance(saltos, (list, tuple)):
        return "saltos debe ser una lista de [desde, hasta]"
    t = inicio_s
    for x in saltos:
        if not (isinstance(x, (list, tuple)) and len(x) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in x)):
            return "cada salto debe ser [desde, hasta], en segundos de la canción"
        if not t < x[0] <= fin_s or not inicio_s <= x[1] < fin_s:
            return "los saltos deben ir en orden y quedar dentro del tramo"
        t = x[1]
    return None


def trozos(inicio_s, fin_s, saltos):
    """[(a, b)]: lo que suena, en segundos de la canción."""
    res, a = [], inicio_s
    for desde, hasta in saltos or ():
        res.append((a, desde))
        a = hasta
    return [*res, (a, fin_s)]


def duracion(inicio_s, fin_s, saltos):
    return sum(b - a for a, b in trozos(inicio_s, fin_s, saltos))


# --- a qué se parece cada compás -----------------------------------------------------------------------------------

@functools.lru_cache(maxsize=2)
def _sonido(ruta, _huella):
    return musica._pcm(ruta, SR) / 32768.0


def _rasgos(x, pulsos):
    """Por pulso, las notas que suenan (12) y cuánto en cada banda (en dB): (croma, bandas)."""
    np = musica._np()
    ventana = np.hanning(VENTANA)
    f = np.fft.rfftfreq(VENTANA, 1 / SR)
    nota = np.zeros((12, len(f)))
    for i, h in enumerate(f):
        if 60 <= h <= 2000:
            nota[int(round(12 * math.log2(h / 440))) % 12, i] = 1
    bordes = np.geomspace(50, 9000, 19)
    banda = np.array([(f >= a) & (f < b) for a, b in zip(bordes, bordes[1:])], dtype=float)
    croma, bandas = [], []
    for a, b in zip(pulsos, pulsos[1:]):
        ini = range(max(0, int(a * SR) - VENTANA // 4), max(int(b * SR) - VENTANA // 2, int(a * SR) + 1), PASO)
        m = np.zeros((len(ini), VENTANA))
        for k, i in enumerate(ini):
            y = x[i:i + VENTANA]
            m[k, :len(y)] = y
        s = (np.abs(np.fft.rfft(m * ventana, axis=1)) ** 2).mean(axis=0)
        c = np.sqrt(nota @ s)
        croma.append(c / (np.linalg.norm(c) + 1e-9))
        bandas.append(10 * np.log10(banda @ s + 1e-4))
    return np.array(croma), np.array(bandas)


def _costes(croma, bandas, barras, tpc):
    """Matriz [desde][hasta]: cuánto se nota pasar del principio de un compás al de otro. Se compara lo que sonaba con lo que va a sonar
    alrededor de los dos puntos; 1 es lo que cambia la canción, de media, de un compás a otro cualquiera."""
    np = musica._np()
    n, vecinos = len(croma), range(-tpc, tpc)
    def alrededor(m):
        return np.stack([m[np.clip(np.asarray(barras) + k, 0, n - 1)] for k in vecinos], axis=1)
    c, b = alrededor(croma), alrededor(bandas)
    pesos = np.array([1.0 if -2 <= k < 2 else 0.6 for k in vecinos])
    pesos /= pesos.sum()
    dc = np.einsum("k,ijk->ij", pesos, 1 - np.einsum("ikf,jkf->ijk", c, c))
    db = np.stack([np.sqrt(((b[i][None] - b) ** 2).mean(axis=2)) @ pesos for i in range(len(b))])
    fuera = ~np.eye(len(barras), dtype=bool)
    return dc / (dc[fuera].mean() + 1e-9) * 0.5 + db / (db[fuera].mean() + 1e-9) * 0.5


def _camino(costes, compases, estribillo=None, seguidos=SEGUIDOS):
    """El recorrido más barato del principio al final del tramo que dura `compases`: [(desde, hasta)] en números de compás, o None. `estribillo`: el
    compás por el que tiene que pasar."""
    np = musica._np()
    n = len(costes)                       # los principios de compás, con el del final
    k, idx = seguidos, np.arange(n)
    if n - 1 < k or compases < k:
        return None
    saltar = costes + POR_SALTO + np.where((idx[None] - idx[:, None]) % 4, FUERA_DE_FRASE, 0)
    saltar[np.abs(idx[None] - idx[:, None]) < 1] = np.inf
    f = np.full((compases + 1, 2, n), np.inf)           # [compases sonados][ha pasado por el estribillo][en qué compás está]
    de = np.full((compases + 1, 2, n), -1, dtype=int)   # -1: del compás anterior; si no, desde cuál saltó
    pasa = lambda a, b: estribillo is None or a <= estribillo < b
    f[k][int(pasa(0, k))][k] = 0.0
    antes = np.zeros((compases + 1, 2, n), dtype=int)   # si al llegar ya había pasado
    for m in range(k, compases):
        for e in (0, 1):
            v = f[m][e]
            if not np.isfinite(v).any():
                continue
            for b in range(n - 1):                      # seguir
                e2 = int(e or pasa(b, b + 1))
                if v[b] < f[m + 1][e2][b + 1]:
                    f[m + 1][e2][b + 1], de[m + 1][e2][b + 1], antes[m + 1][e2][b + 1] = v[b], -1, e
            if m + k > compases:
                continue
            t = v[:, None] + saltar
            quien = t.argmin(axis=0)
            for c in range(n - k):                      # saltar y tocar `k` seguidos
                e2, v2 = int(e or pasa(c, c + k)), t[quien[c], c]
                if v2 < f[m + k][e2][c + k]:
                    f[m + k][e2][c + k], de[m + k][e2][c + k], antes[m + k][e2][c + k] = v2, quien[c], e
    m, e, b = compases, 1, n - 1
    if not np.isfinite(f[m][e][b]):
        return None
    res = []
    while m > k or b != k:
        d, e2 = de[m][e][b], antes[m][e][b]
        if d < 0:
            m, b = m - 1, b - 1
        else:
            res.append((int(d), int(b - k)))
            m, b = m - k, int(d)
        e = e2
    return res[::-1]


def _afinar(x, desde, hasta, pulso_s):
    """`hasta` corrido unas milésimas para que lo que entra siga a lo que sonaba."""
    np = musica._np()
    mitad, lag = int(min(pulso_s, 0.4) * SR), int(BUSCA_S * SR)
    i, j = int(desde * SR), int(hasta * SR)
    if min(i, j) - mitad - lag < 0 or max(i, j) + mitad + lag > len(x):
        return hasta
    def mejor(a, b, tope):
        a = a - a.mean()
        r = np.correlate(b - b.mean(), a, mode="valid")
        e = np.sqrt(np.convolve((b - b.mean()) ** 2, np.ones(len(a)), mode="valid") * (a @ a)) + 1e-9
        k = int((r / e).argmax())
        return k - tope, float((r / e)[k])
    k, nota = mejor(x[i - mitad:i + mitad], x[j - mitad - lag:j + mitad + lag], lag)
    if nota < 0.5:                        # no es el mismo sonido repetido: que coincidan los golpes
        h = 32
        def golpes(y):
            y = y[:len(y) // h * h].reshape(-1, h)
            return np.maximum(np.diff(np.log10((y * y).mean(axis=1) + 1e-6), prepend=0), 0)
        a, b = golpes(x[i - mitad:i + mitad]), golpes(x[j - mitad - lag // h * h:j + mitad + lag // h * h])
        k = mejor(a, b, lag // h)[0] * h
    return hasta + k / SR


def buscar(entrada, inicio_s, fin_s, duracion_s):
    """Los saltos que dejan el tramo en `duracion_s` (al compás más cercano): {saltos, duracion_s, compases, parecido}. `parecido`: lo que se nota
    el peor salto (0 nada; más de REGULAR, bastante). ValueError si no se puede."""
    np = musica._np()
    t = musica.tramo(entrada, inicio_s, fin_s)
    tpc, ini, fin = t["tiempos_compas"], t["inicio_s"], t["fin_s"]
    pulsos = [ini + p for p in t["pulsos"]]
    n = (len(pulsos) - 1) // tpc
    medio = (fin - ini) / n
    quiere = max(1, round(duracion_s / medio))
    res = {"inicio_s": ini, "fin_s": fin, "saltos": [], "compases": n, "duracion_s": round(fin - ini, 4), "parecido": 0.0}
    if quiere == n:
        return res
    x = _sonido(entrada["ruta"], json.dumps(musica._huella(entrada["ruta"])))
    extra = entrada["pulsos"][:entrada["pulsos"].index(min(entrada["pulsos"], key=lambda p: abs(p - fin))) + tpc + 1]
    primero = min(range(len(extra)), key=lambda i: abs(extra[i] - ini))
    croma, bandas = _rasgos(x, extra)
    barras = [primero + tpc * k for k in range(n + 1)]
    costes = _costes(croma, bandas, barras, tpc)
    est = t["estribillo_s"]
    est = None if est is None else min(range(n), key=lambda k: abs(pulsos[tpc * k] - est))
    seguidos = min(SEGUIDOS, max(1, n // 2), max(1, quiere // 2))
    camino = _camino(costes, quiere, est, seguidos) or (_camino(costes, quiere, None, seguidos) if est is not None else None)
    if camino is None:
        raise ValueError(f"no se puede dejar «{entrada['cancion']}» en {round(duracion_s)} s: el tramo es demasiado corto")
    saltos = [[pulsos[tpc * a], _afinar(x, pulsos[tpc * a], pulsos[tpc * b], medio / tpc)] for a, b in camino]
    saltos = [[round(a, 4), round(min(max(b, ini), fin - 0.1), 4)] for a, b in saltos]
    return {**res, "saltos": saltos, "compases": quiere, "duracion_s": round(duracion(ini, fin, saltos), 4),
            "parecido": round(max(float(costes[a, b]) for a, b in camino), 3)}
