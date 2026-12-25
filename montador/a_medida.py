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
SE_NOTA = 0.7                 # a partir de aquí un salto puede notarse, porque une dos partes que suenan distinto: mejor dar más saltos que uno así
COLA_S = 0.5                  # lo que se guarda de más al final, para que el fundido no llegue a silencio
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
    """Matriz [desde][hasta]: cuánto se nota pasar del principio de un compás al de otro. Un salto suena natural si lo que había antes de los dos
    puntos se parece (se entra como entra la canción) o si se parece lo que viene después (se sigue como habría seguido): cuenta sobre todo el que
    más. 1 es lo que cambia la canción, de media, de un compás a otro cualquiera."""
    np = musica._np()
    n, vecinos = len(croma), range(-tpc, tpc)
    def alrededor(m):
        return np.stack([m[np.clip(np.asarray(barras) + k, 0, n - 1)] for k in vecinos], axis=1)
    c, b = alrededor(croma), alrededor(bandas)
    dc = 1 - np.einsum("ikf,jkf->ijk", c, c)
    db = np.stack([np.sqrt(((b[i][None] - b) ** 2).mean(axis=2)) for i in range(len(b))])
    fuera = ~np.eye(len(barras), dtype=bool)
    m = dc / (dc[fuera].mean() + 1e-9) * 0.5 + db / (db[fuera].mean() + 1e-9) * 0.5
    antes, despues = m[:, :, :tpc].mean(axis=2), m[:, :, tpc:].mean(axis=2)
    return 0.6 * np.minimum(antes, despues) + 0.2 * (antes + despues)


def _camino(costes, compases, estribillo=None, seguidos=SEGUIDOS):
    """El recorrido más barato del principio al final del tramo que dura `compases`: [(desde, hasta)] en números de compás, o None. `estribillo`: el
    compás por el que tiene que pasar."""
    np = musica._np()
    n = len(costes)                       # los principios de compás, con el del final
    k, idx = seguidos, np.arange(n)
    if n - 1 < k or compases < k:
        return None
    saltar = costes + 2 * np.maximum(costes - SE_NOTA, 0) + POR_SALTO + np.where((idx[None] - idx[:, None]) % 4, FUERA_DE_FRASE, 0)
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
        # con FFT: np.correlate reparte cada paso entre todos los hilos y, con el procesador ocupado, tarda cien veces más
        a, b, n = a - a.mean(), b - b.mean(), len(a) + len(b)
        r = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)[:len(b) - len(a) + 1]
        suma = np.concatenate(([0.0], np.cumsum(b.astype(np.float64) ** 2)))
        e = np.sqrt(np.maximum(suma[len(a):] - suma[:-len(a)], 0) * float((a * a).sum())) + 1e-9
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
    """Los saltos que dejan el tramo en `duracion_s` (al compás más cercano): {saltos, duracion_s, compases, nota}. `nota`: lo que se nota
    el peor salto (0 nada, 1 como saltar a un sitio cualquiera). ValueError si no se puede."""
    np = musica._np()
    t = musica.tramo(entrada, inicio_s, fin_s)
    tpc, ini, fin = t["tiempos_compas"], t["inicio_s"], t["fin_s"]
    pulsos = [ini + p for p in t["pulsos"]]
    n = (len(pulsos) - 1) // tpc
    medio = (fin - ini) / n
    quiere = max(1, round(duracion_s / medio))
    res = {"inicio_s": ini, "fin_s": fin, "saltos": [], "compases": n, "duracion_s": round(fin - ini, 4), "nota": 0.0}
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
            "nota": round(max(float(costes[a, b]) for a, b in camino), 3)}


# --- la canción nueva ----------------------------------------------------------------------------------------------

def _id(e, partes):
    return hashlib.sha1(json.dumps([e["ruta"], e.get("huella"), partes, CRUCE_S, COLA_S]).encode()).hexdigest()[:12]


def entrada(d, e, inicio_s, fin_s, saltos):
    """La canción `e` a medida, con la forma de una de musica.json: empieza en 0 y dura lo que suman sus trozos. No escribe nada (ver `preparar`).
    ValueError si los saltos no valen, o si ya no caen en un compás (se ha corregido el ritmo después)."""
    if error := invalidos(saltos, inicio_s, fin_s):
        raise ValueError(f"«{e['cancion']}» a medida: {error}")
    partes, tpc = trozos(inicio_s, fin_s, saltos), e.get("tiempos_compas") or musica.TIEMPOS_COMPAS
    p, medio = e["pulsos"], 30 / e["bpm"]
    pulsos, energia, t, estribillo = [], [], 0.0, None
    curva = e.get("energia") or []
    for a, b in partes:
        suyos = [x for x in p[bisect.bisect_left(p, a - medio):bisect.bisect_left(p, b - medio)]]
        if not suyos or len(suyos) % tpc:
            raise ValueError(f"«{e['cancion']}» a medida ya no cuadra con sus compases: vuelve a ajustar su duración")
        pulsos += [round(t + max(x - a, 0) if k else t, 4) for k, x in enumerate(suyos)]
        if curva:
            paso = musica.VENTANA_ENERGIA
            energia += [{"t": round(t + k * paso, 2), "rms": curva[min(int((a + k * paso) / paso), len(curva) - 1)]["rms"]} for k in range(math.ceil((b - a) / paso - EPS))]
        est = e.get("estribillo_s")
        if estribillo is None and est is not None and a - medio <= est < b - medio:
            estribillo = round(t + max(est - a, 0), 4)
        t += b - a
    pulsos.append(round(t, 4))
    n = _id(e, partes)
    return {**{k: e.get(k) for k in ("cancion", "archivo", "bpm", "bpm_alternativo", "tiempos_compas", "compas_s", "confianza", "revisar")},
            "pulsos": pulsos, "fase_compas": 0, "fase_s": 0.0, "energia": energia, "estribillo_s": estribillo, "duracion_s": round(t, 4),
            "ruta": os.path.join(os.path.abspath(d), ".cache", "musica", f"{n}.flac"), "audio": f"audio/{PREFIJO}{n}.mp3",
            "a_medida": {"ruta": e["ruta"], "trozos": partes}}


def _grafo(partes, dura):
    """Los trozos, uno tras otro con un fundido corto centrado en cada unión, para que ninguno se corra del sitio."""
    c, n = CRUCE_S / 2, len(partes)
    res = [f"[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asplit={n}" + "".join(f"[e{k}]" for k in range(n))]
    for k, (a, b) in enumerate(partes):
        ini, fin = a - c if k else a, b + c if k < n - 1 else b + COLA_S
        res.append(f"[e{k}]atrim=start={ini:.5f}:end={fin:.5f},asetpts=PTS-STARTPTS[t{k}]")
    ultimo = "t0"
    for k in range(1, n):
        res.append(f"[{ultimo}][t{k}]acrossfade=d={CRUCE_S}:c1=tri:c2=tri[j{k}]")
        ultimo = f"j{k}"
    return ";".join(res) + f";[{ultimo}]apad,atrim=duration={dura + COLA_S:.5f}[sale]"


def preparar(d, nueva):
    """Escribe lo que falte de la canción a medida `nueva` (la de `entrada`): sin pérdida, ligera y sus picos. RuntimeError si no se puede."""
    ruta, ligera = nueva["ruta"], os.path.join(d, nueva["audio"])
    if not os.path.isfile(ruta):
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".medida.", suffix=".flac", dir=os.path.dirname(ruta))
        os.close(fd)
        try:
            m = nueva["a_medida"]
            r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-i", m["ruta"], "-filter_complex", _grafo(m["trozos"], nueva["duracion_s"]),
                                "-map", "[sale]", "-c:a", "flac", "-sample_fmt", "s16", tmp], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            if r.returncode:
                raise RuntimeError(f"no se pudo preparar «{nueva['cancion']}» a medida: " + (r.stderr.strip().splitlines() or ["ffmpeg falló"])[-1])
            os.replace(tmp, ruta)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        _limpiar(d, ruta)
    if not os.path.isfile(ligera):
        musica._copia_ligera(ruta, ligera)
    if not picos.al_dia(picos.ruta_de(ligera), ligera):
        try:
            picos.generar(ligera, picos.ruta_de(ligera))
        except RuntimeError:                 # sin picos la Línea dibuja la energía
            pass
    return nueva


def _limpiar(d, menos):
    """Borra las canciones a medida que no usa ningún segmento y tienen ya sus días."""
    from . import elecciones
    try:
        usadas = {os.path.basename(menos).split(".")[0]}
        canciones = musica.cargar(d)
        for m in elecciones.cargar_musica_estudio(d)["segmentos"].values():
            tr = m.get("tramo") or {}
            if tr.get("saltos"):
                usadas.add(_id(musica.buscar(canciones, m["cancion"]), trozos(tr["inicio_s"], tr["fin_s"], tr["saltos"])))
        antes = time.time() - DIAS_GUARDADA * 86400
        for carpeta, pref in ((os.path.join(d, ".cache", "musica"), ""), (os.path.join(d, "audio"), PREFIJO)):
            for f in os.listdir(carpeta) if os.path.isdir(carpeta) else ():
                n, ext = os.path.splitext(f)
                x = os.path.join(carpeta, f)
                if n.startswith(pref) and len(n) == len(pref) + 12 and ext in (".flac", ".mp3", ".picos") and n[len(pref):] not in usadas and os.path.getmtime(x) < antes:
                    os.unlink(x)
    except (OSError, ValueError, KeyError):
        pass
