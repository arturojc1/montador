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
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", ruta_audio, "-vn", "-ac", "1", "-ar", str(SR),
                        "-f", "s16le", "-"], capture_output=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg no puede leer {ruta_audio}: {r.stderr.decode(errors='replace').strip()[-300:]}")
    x = np.frombuffer(r.stdout[: len(r.stdout) // 2 * 2], dtype="<i2").astype(np.int32)
    n = -(-len(x) // BLOQUE)
    if n:
        # el último bloque, si es parcial, se rellena repitiendo su última muestra (no altera su mín ni su máx)
        x = np.pad(x, (0, n * BLOQUE - len(x)), mode="edge").reshape(n, BLOQUE)
        mn, mx = x.min(axis=1), x.max(axis=1)
    else:
        mn = mx = np.zeros(0, dtype=np.int32)
    pico = max(int(np.abs(mn).max(initial=0)), int(np.abs(mx).max(initial=0)))
    pares = np.empty(2 * n, dtype=np.int8)
    if pico:
        pares[0::2] = np.round(mn * (127.0 / pico))
        pares[1::2] = np.round(mx * (127.0 / pico))
    else:
        pares[:] = 0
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
