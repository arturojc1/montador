"""Picos de onda de una canción para dibujarla en la Línea (`audio/<nombre>.picos`, junto a su copia mp3).

Formato (little-endian): b"PICOS1" + uint16 pares por segundo (200) + uint32 número de pares, y luego, por cada
par, dos int8 [mín, máx] intercalados. Escala ±127 respecto al pico absoluto de todo el fichero (un fichero en
silencio sale a ceros). ffmpeg decodifica a mono s16 a 8 kHz y numpy agrupa en bloques de 40 muestras.
Necesita numpy (como el análisis de música)."""
import os
import struct
import subprocess
import tempfile

MAGIA = b"PICOS1"
SR = 8000
PARES_POR_S = 200
BLOQUE = SR // PARES_POR_S      # 40 muestras por par
CABECERA = len(MAGIA) + struct.calcsize("<HI")      # 12 bytes
TIMEOUT_S = 300


def valido(ruta):
    """El fichero existe, empieza por la magia y su tamaño es exactamente 12 + 2 × (número de pares)."""
    try:
        with open(ruta, "rb") as f:
            cab = f.read(CABECERA)
        if len(cab) != CABECERA or cab[:len(MAGIA)] != MAGIA:
            return False
        _, n = struct.unpack("<HI", cab[len(MAGIA):])
        return os.path.getsize(ruta) == CABECERA + 2 * n
    except (OSError, struct.error):
        return False


def al_dia(ruta, audio):
    """Los picos `ruta` sirven para la copia `audio`: válidos y no más viejos que ella."""
    try:
        return valido(ruta) and os.path.getmtime(ruta) >= os.path.getmtime(audio)
    except OSError:
        return False


def ruta_de(audio):
    """«audio/<f>.mp3» -> «audio/<f>.picos»."""
    return os.path.splitext(audio)[0] + ".picos"


def generar(ruta_audio, destino):
    """Escribe en `destino` (atómico) los picos de `ruta_audio`. RuntimeError si no se puede leer o falta numpy."""
    try:
        import numpy as np
    except ImportError:
        raise RuntimeError("los picos de onda necesitan numpy: usa bin/montador "
                           "(o MONTADOR_PYTHON con un Python que lo tenga)") from None
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", ruta_audio, "-vn", "-ac", "1", "-ar", str(SR),
                            "-f", "s16le", "-"], capture_output=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"ffmpeg tarda demasiado en decodificar {ruta_audio}") from None
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg no puede leer {ruta_audio}: {r.stderr.decode(errors='replace').strip()[-300:]}")
    x = np.frombuffer(r.stdout[: len(r.stdout) // 2 * 2], dtype="<i2")
    n = -(-len(x) // BLOQUE)
    completos = len(x) // BLOQUE
    mn = np.zeros(n, dtype=np.int16)
    mx = np.zeros(n, dtype=np.int16)
    if completos:
        bloques = x[: completos * BLOQUE].reshape(completos, BLOQUE)      # vistas: sin copiar el PCM
        mn[:completos], mx[:completos] = bloques.min(axis=1), bloques.max(axis=1)
    if n > completos:                                                       # el último bloque, parcial
        mn[-1], mx[-1] = x[completos * BLOQUE:].min(), x[completos * BLOQUE:].max()
    # abs(-32768) desborda en int16: el pico se calcula en int32 (solo sobre los n mín y máx)
    pico = max(int(np.abs(mn.astype(np.int32)).max(initial=0)), int(np.abs(mx.astype(np.int32)).max(initial=0)))
    pares = np.zeros(2 * n, dtype=np.int8)
    if pico:
        pares[0::2] = np.round(mn.astype(np.float64) * (127.0 / pico))
        pares[1::2] = np.round(mx.astype(np.float64) * (127.0 / pico))
    carpeta = os.path.dirname(os.path.abspath(destino))
    os.makedirs(carpeta, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".picos.", suffix=".tmp", dir=carpeta)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(MAGIA + struct.pack("<HI", PARES_POR_S, n) + pares.tobytes())
        os.replace(tmp, destino)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
