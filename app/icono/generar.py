"""Dibuja el icono de Montador (1024x1024 RGBA) solo con numpy y zlib.

Uso: .venv/bin/python app/icono/generar.py app/icono/icono.png
Después: cargo tauri icon app/icono/icono.png  (desde app/src-tauri)

Tinta #16181a sobre papel #f4f1ea, con el acento #ff4f00 como cabezal.
Una pista de clips (barras de tinta) cruzada por una línea de cabezal.
"""
import struct
import sys
import zlib

import numpy as np

N, S = 1024, 2  # tamaño final y sobremuestreo
M = N * S
y, x = np.mgrid[0:M, 0:M].astype(np.float32) / S


def rect(x0, y0, x1, y1, r=0):
    """Máscara de un rectángulo (con esquinas redondeadas de radio r)."""
    cx = np.clip(x, x0 + r, x1 - r)
    cy = np.clip(y, y0 + r, y1 - r)
    return ((x - cx) ** 2 + (y - cy) ** 2) <= r * r


img = np.zeros((M, M, 4), np.float32)


def pintar(mask, rgb):
    img[mask] = [*(c / 255 for c in rgb), 1.0]


pintar(rect(32, 32, 992, 992, 190), (0xF4, 0xF1, 0xEA))  # papel
tinta, acento = (0x16, 0x18, 0x1A), (0xFF, 0x4F, 0x00)
# tres pistas de clips, de largo distinto, como un corte de montaje
for (y0, x0, x1) in [(268, 190, 560), (448, 190, 834), (628, 330, 834)]:
    pintar(rect(x0, y0, x1, y0 + 116, 22), tinta)
for (y0, x0, x1) in [(268, 590, 834), (628, 190, 300)]:
    pintar(rect(x0, y0, x1, y0 + 116, 22), tinta)
pintar(rect(500, 168, 524, 856, 0), acento)  # cabezal
pintar(rect(470, 168, 554, 214, 10), acento)  # asa del cabezal

img = img.reshape(N, S, N, S, 4).mean(axis=(1, 3))
rgba = (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)
filas = b"".join(b"\x00" + rgba[i].tobytes() for i in range(N))


def trozo(tipo, datos):
    c = struct.pack(">I", len(datos)) + tipo + datos
    return c + struct.pack(">I", zlib.crc32(tipo + datos))


with open(sys.argv[1], "wb") as f:
    f.write(b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", N, N, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(filas, 9)) + trozo(b"IEND", b""))
