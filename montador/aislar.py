"""Aislar la voz: deja lo que se habla en un clip y baja lo demás (viento, agua, tráfico, gente), con una red neuronal (DPDFNet, 48 kHz) que corre en
el procesador. No sale nada del ordenador y Montador nunca descarga el modelo: si falta, lo dice (ver `RUTA` y la guía).

ffmpeg no sabe hacerlo dentro de una cadena de filtros, así que se hace antes: `pista` da un WAV con el sonido del trozo ya limpio, y con él
siguen los demás filtros (audio.py), tanto al montar como en la copia de la vista previa. La voz limpia se guarda en bloques de BLOQUE_S segundos en
`~/.cache/montador/voz/`: recortar el clip, moverlo o cambiar la cantidad no vuelve a pasar la red. Se puede borrar.
"""
import concurrent.futures
import contextlib
import fcntl
import hashlib
import json
import math
import os
import subprocess
import tempfile
import threading
import time

import numpy as np

VERSION = 2
MODELO = "dpdfnet8_48khz_hr.onnx"
F = 48000
BLOQUE_S = 5
ANTES_S = 2.0                 # lo que la red oye antes de un bloque suelto, para que llegue ya hecha al ruido que hay
JUNTA = 480                   # muestras que un bloque sigue en el siguiente: se funden, que no se note la junta
NIVEL_DB, SUBE_DB = -20.0, 30.0   # a qué volumen oye la red cada bloque, y lo más que se sube: una voz floja, tal cual, la toma por ruido
GRAVES_HZ = 80                # por debajo no hay voz, y el retumbo del coche o del viento le tapa lo demás
FONDO_DB = 40.0               # lo que baja el fondo con la cantidad casi al máximo; al 100, desaparece
TOPE_BYTES = 1024 ** 3
A_LA_VEZ = max(1, min(4, (os.cpu_count() or 2) // 2))      # tramos a la vez, con un hilo cada uno: la red no reparte bien un solo tramo
_CERROJO = threading.Lock()
_RED = {}


def ruta_modelo():
    carpeta = os.environ.get("MONTADOR_MODELOS") or os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "montador", "modelos")
    return os.path.join(carpeta, MODELO)


def disponible():
    return os.path.isfile(ruta_modelo())


def falta():
    return f"para aislar la voz falta el modelo «{MODELO}» en {os.path.dirname(ruta_modelo())} (ver «Aislar la voz» en la guía)"


class Red:
    """El modelo cargado. `limpiar` recibe y devuelve muestras a 48 kHz en mono."""

    def __init__(self, ruta):
        import onnxruntime as ort                    # solo al usarlo: tarda en cargar
        op = ort.SessionOptions()
        op.intra_op_num_threads, op.inter_op_num_threads, op.log_severity_level = 1, 1, 3
        self._s = ort.InferenceSession(ruta, op, providers=["CPUExecutionProvider"])
        (self._espectro, self._estado), self._salidas = (x.name for x in self._s.get_inputs()), [x.name for x in self._s.get_outputs()]
        self.n = (int(self._s.get_inputs()[0].shape[2]) - 1) * 2
        m = self._s.get_modelmeta().custom_metadata_map
        numeros = lambda k: np.array([float(x) for x in m[k].split(",")], np.float32)
        self._inicial = np.zeros(int(m["state_size"]), np.float32)
        a, b, k = numeros("erb_norm_init"), numeros("spec_norm_init"), int(m["erb_norm_state_size"])
        self._inicial[:len(a)], self._inicial[k:k + len(b)] = a, b
        if len(self._s.get_inputs()[1].shape) > 1:
            self._inicial = self._inicial.reshape([1] * (len(self._s.get_inputs()[1].shape) - 1) + [-1])

    def fotograma(self, espectro, estado):
        return self._s.run(self._salidas, {self._espectro: espectro, self._estado: estado})

    def limpiar(self, x):
        n, h = self.n, self.n // 2
        if not len(x):
            return x
        v = np.sin(np.pi / 2 * np.sin(np.pi * (np.arange(n) + 0.5) / n) ** 2).astype(np.float32)
        y = np.pad(np.pad(x, (0, 2 * n)), (h, h), "reflect") if len(x) + 2 * n > h else np.pad(x, (h, 2 * n + h))
        cuantos, estado = 1 + (len(y) - n) // h, self._inicial
        res = np.zeros(len(y), np.float32)
        for k in range(cuantos):
            e = np.fft.rfft(y[k * h:k * h + n] * v).astype(np.complex64)
            s, estado = self.fotograma(np.stack([e.real, e.imag], -1).astype(np.float32).reshape(1, 1, -1, 2), estado)
            s = s.reshape(-1, 2)
            res[k * h:k * h + n] += np.fft.irfft(s[:, 0] + 1j * s[:, 1], n).astype(np.float32) * v
        return res[h + 2 * n:][:len(x)]              # la red va 2 ventanas por detrás


def red():
    ruta = ruta_modelo()
    if not os.path.isfile(ruta):
        raise RuntimeError(falta())
    if ruta not in _RED:
        _RED.clear()
        _RED[ruta] = Red(ruta)
    return _RED[ruta]


def carpeta():
    if fija := os.environ.get("MONTADOR_BIBLIOTECA"):
        return os.path.join(fija, "voz")
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "montador", "voz")


def _leer(ruta, desde_s, dura_s):
    """Las muestras (n, 2) de `ruta` desde `desde_s`; con silencio donde el sonido del vídeo aún no ha empezado."""
    r = subprocess.run(["nice", "-n", "10", "ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-ss", f"{desde_s:.6f}", "-t", f"{dura_s:.6f}", "-i", ruta, "-map", "0:a:0", "-vn",
                        "-af", "aresample=48000:async=1:first_pts=0", "-ac", "2", "-f", "f32le", "-"], capture_output=True, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError("no se pudo leer el sonido: " + (r.stderr.decode(errors="replace").strip().splitlines() or ["ffmpeg falló"])[-1])
    return np.frombuffer(r.stdout, np.float32).reshape(-1, 2)


def _guardar(destino, escribir):
    fd, tmp = tempfile.mkstemp(prefix=".en_curso.", suffix=os.path.splitext(destino)[1], dir=os.path.dirname(destino))
    os.close(fd)
    try:
        escribir(tmp)
        os.replace(tmp, destino)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _sin_graves(x):
    if not len(x):
        return x
    f = np.fft.rfftfreq(len(x), 1 / F)
    return np.fft.irfft(np.fft.rfft(x) / np.sqrt(1 + (GRAVES_HZ / np.maximum(f, 1e-3)) ** 8), len(x)).astype(np.float32)


def _ganancia(x):
    """Por cuánto se multiplica cada muestra de `x`, que empieza con un bloque, para que la red la oiga a NIVEL_DB: va de un bloque a otro poco a poco."""
    largo = BLOQUE_S * F
    db = []
    for k in range(0, max(len(x), 1), largo):
        z = x[k:k + largo]
        corto = db and len(z) < F // 2
        db.append(db[-1] if corto else min(max(NIVEL_DB - 10 * math.log10(float(np.mean(z ** 2)) + 1e-12), 0), SUBE_DB) if len(z) else 0.0)
    return (10 ** (np.interp(np.arange(len(x)), (np.arange(len(db)) + 0.5) * largo, db) / 20)).astype(np.float32)


def _bloques(ruta, base, a, b):
    """Las rutas de los bloques de voz limpia del `a` al `b` (sin él), hechos los que falten, varios a la vez."""
    rutas = [f"{base}.{k}.npy" for k in range(a, b)]
    faltan = []
    for k in range(a, b):
        if os.path.exists(rutas[k - a]):
            os.utime(rutas[k - a])
        else:
            faltan.append(k)
    cada = math.ceil(len(faltan) / A_LA_VEZ) or 1
    tramos = []                                      # [k, z) seguidos, repartidos entre los que van a la vez
    for k in faltan:
        if tramos and tramos[-1][1] == k and k - tramos[-1][0] < cada:
            tramos[-1][1] = k + 1
        else:
            tramos.append([k, k + 1])

    def hacer(tramo):
        k, z = tramo
        previo = min(k, 1)                           # se leen también los bloques de al lado: la ganancia de este depende de ellos
        x = _sin_graves(_leer(ruta, (k - previo) * BLOQUE_S, (z - k + previo + 1) * BLOQUE_S).mean(1))
        g = _ganancia(x)
        inicio, fin = previo * BLOQUE_S * F, (previo + z - k) * BLOQUE_S * F + JUNTA
        antes = min(round(ANTES_S * F), inicio)
        y = red().limpiar((x * g)[inicio - antes:fin])[antes:] / g[inicio:fin]
        for i in range(k, z):
            trozo = y[(i - k) * BLOQUE_S * F:(i - k + 1) * BLOQUE_S * F + JUNTA].astype(np.float16)
            _guardar(rutas[i - a], lambda tmp: np.save(tmp, trozo))
    if tramos:
        red()                                        # se carga una vez, antes de repartir
        with concurrent.futures.ThreadPoolExecutor(A_LA_VEZ) as p:
            list(p.map(hacer, tramos))
    return rutas


def _voz(rutas):
    """La voz limpia de unos bloques seguidos, fundidos en sus juntas."""
    largo = BLOQUE_S * F
    res = np.zeros(largo * len(rutas) + JUNTA, np.float32)
    sube = np.linspace(0, 1, JUNTA, dtype=np.float32)
    for i, r in enumerate(rutas):
        x = np.load(r).astype(np.float32)
        if i and len(x):
            m = min(JUNTA, len(x))
            x[:m] *= sube[:m]
        if i < len(rutas) - 1 and len(x) > largo:
            x[largo:] *= 1 - sube[:len(x) - largo]
        res[i * largo:i * largo + len(x)] += x
    return res


def _podar(dentro):
    ficheros = sorted((x.stat().st_mtime, x.stat().st_size, x.path) for x in os.scandir(dentro) if x.name != ".cerrojo")
    total = sum(x[1] for x in ficheros)
    for cuando, tam, ruta in ficheros:
        if total <= TOPE_BYTES or time.time() - cuando < 3600:             # lo de la última hora puede estar usándose
            break
        with contextlib.suppress(FileNotFoundError):
            os.unlink(ruta)
        total -= tam


def fondo(cantidad):
    """Cuánto queda de lo que no es voz, de 1 a 0, con una `cantidad` de 0 a 100."""
    return 0.0 if cantidad >= 100 else 10 ** (-FONDO_DB * cantidad / 100 / 20)


def pista(ruta, desde_s, hasta_s, cantidad, avisa=None):
    """(WAV, segundo del vídeo en que empieza) con el sonido de `ruta` entre esos segundos, o algo más, con la voz aislada. `avisa()`: si hay que hacerlo."""
    a, b = max(int(desde_s // BLOQUE_S), 0), max(math.ceil(hasta_s / BLOQUE_S), int(desde_s // BLOQUE_S) + 1)
    st = os.stat(ruta)
    base = os.path.join(carpeta(), hashlib.sha256(json.dumps([VERSION, MODELO, BLOQUE_S, ANTES_S, os.path.abspath(ruta), st.st_size, st.st_mtime_ns]).encode()).hexdigest()[:20])
    destino = f"{base}.{a}-{b}.{cantidad:g}.wav"
    os.makedirs(carpeta(), exist_ok=True)
    with _CERROJO, open(os.path.join(carpeta(), ".cerrojo"), "w") as c:      # de uno en uno, también entre la app y una exportación
        fcntl.flock(c, fcntl.LOCK_EX)
        if os.path.exists(destino):
            os.utime(destino)
            return destino, float(a * BLOQUE_S)
        if avisa:
            avisa()
        voz, queda = _voz(_bloques(ruta, base, a, b)), fondo(cantidad)
        todo = _leer(ruta, a * BLOQUE_S, (b - a) * BLOQUE_S)
        mezcla = voz[:len(todo), None] * (1 - queda) + todo * queda

        def escribir(tmp):
            subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-f", "f32le", "-ar", str(F), "-ac", "2", "-i", "pipe:0", "-c:a", "pcm_f32le", tmp],
                           input=mezcla.astype(np.float32).tobytes(), check=True, capture_output=True)
        _guardar(destino, escribir)
        _podar(carpeta())
    return destino, float(a * BLOQUE_S)
