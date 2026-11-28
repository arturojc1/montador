"""Mini proyecto sintético generado con ffmpeg para los tests (lo reutilizan las tareas siguientes).

    from fixtures import crear
    fx = crear(tmp)          # genera todo dentro de `tmp` (unos pocos segundos)
    fx["material"]           # carpeta de material: "<tmp>/Suiza '26 · Día 1" (espacios, tildes, apóstrofo)
    fx["musica"]             # carpeta de música con fx["cancion"]

Todas las horas son de reloj local "de cámara" (sin zona), salvo el vídeo del móvil, cuyos
metadatos van en UTC (una hora menos que la hora local de su nombre), como en Android.
"""
import os
import struct
import subprocess

ANCHO, ALTO, FPS = 320, 180, 25
DUR_CLIP = 6.0
DUR_CANCION = 20.0
BPM_CANCION = 120  # clic cada 0,5 s

# Vídeos: (ruta relativa al material, creation_time que se escribe en los metadatos, fecha local esperada)
VIDEOS = [
    ("GoPro/GX010001.MP4", "2026-11-10T10:00:00Z", "2026-11-10T10:00:00"),
    # A las 02:00 del día 11: con corte_dia 06:00 cuenta como el día 1.
    ("GoPro/GX010002.MP4", "2026-11-11T02:00:00Z", "2026-11-11T02:00:00"),
    ("GoPro/GX010003.MP4", "2026-11-11T12:00:00Z", "2026-11-11T12:00:00"),
    # Android: metadatos en UTC; la hora local está en el nombre (una hora más).
    ("Móvil/VID_20261111_153000.mp4", "2026-11-11T14:30:00Z", "2026-11-11T15:30:00"),
]
# Fotos: (ruta relativa, EXIF DateTimeOriginal o None, fecha local esperada)
FOTOS = [
    ("Móvil/DSC 0001.jpg", "2026:11:10 18:45:00", "2026-11-10T18:45:00"),
    # WhatsApp: sin EXIF; solo la fecha del nombre (hora desconocida: se toma el mediodía).
    ("IMG-20261111-WA0030.jpg", None, "2026-11-11T12:00:00"),
]
TRUNCADO = "GoPro/GX010099.MP4"
IGNORADOS = ["notas.txt", "GoPro/GX010001.LRV", "GoPro/GX010001.THM"]
CANCION = "Canción de prueba.wav"


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True,
                   stdin=subprocess.DEVNULL, capture_output=True)


def _video(ruta, creation_time, frec):
    _ffmpeg("-f", "lavfi", "-i", f"testsrc=size={ANCHO}x{ALTO}:rate={FPS}:duration={DUR_CLIP}",
            "-f", "lavfi", "-i", f"sine=frequency={frec}:sample_rate=48000:duration={DUR_CLIP}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "64k", "-shortest",
            "-metadata", f"creation_time={creation_time}", ruta)


def _exif_app1(fecha, modelo="Cámara de prueba"):
    """Segmento APP1 Exif mínimo (TIFF little-endian): IFD0 con Model y puntero a ExifIFD con
    DateTimeOriginal. Sin GPS."""
    modelo_b = modelo.encode("utf-8") + b"\0"
    fecha_b = fecha.encode("ascii") + b"\0"  # 20 bytes
    # Distribución: cabecera TIFF (8) | IFD0: 2 + 2*12 + 4 = 30 | ExifIFD: 2 + 12 + 4 = 18 | datos
    off_ifd0 = 8
    off_exif = off_ifd0 + 30
    off_modelo = off_exif + 18
    off_fecha = off_modelo + len(modelo_b)
    tiff = b"II*\0" + struct.pack("<I", off_ifd0)
    tiff += struct.pack("<H", 2)
    tiff += struct.pack("<HHII", 0x0110, 2, len(modelo_b), off_modelo)   # Model
    tiff += struct.pack("<HHII", 0x8769, 4, 1, off_exif)                 # ExifIFD
    tiff += struct.pack("<I", 0)
    tiff += struct.pack("<H", 1)
    tiff += struct.pack("<HHII", 0x9003, 2, len(fecha_b), off_fecha)     # DateTimeOriginal
    tiff += struct.pack("<I", 0)
    tiff += modelo_b + fecha_b
    cuerpo = b"Exif\0\0" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(cuerpo) + 2) + cuerpo


def _foto(ruta, color, exif_fecha):
    _ffmpeg("-f", "lavfi", "-i", f"color=c={color}:size=640x480:duration=1", "-frames:v", "1",
            "-q:v", "4", ruta)
    if exif_fecha:
        with open(ruta, "rb") as f:
            datos = f.read()
        assert datos[:2] == b"\xff\xd8"
        with open(ruta, "wb") as f:
            f.write(datos[:2] + _exif_app1(exif_fecha) + datos[2:])


def _cancion(ruta):
    # Seno de fondo + un clic de 30 ms cada 0,5 s (120 bpm), estéreo, 44,1 kHz.
    clic = "if(lt(mod(t\\,0.5)\\,0.03)\\,0.8*sin(2*PI*1500*t)\\,0)"
    _ffmpeg("-f", "lavfi", "-i", f"sine=frequency=220:sample_rate=44100:duration={DUR_CANCION}",
            "-f", "lavfi", "-i", f"aevalsrc={clic}:s=44100:d={DUR_CANCION}",
            "-filter_complex", "[0][1]amix=inputs=2:normalize=0,volume=0.7,aformat=channel_layouts=stereo",
            "-c:a", "pcm_s16le", ruta)


def crear(base):
    """Genera el material dentro de `base` y devuelve un dict con rutas absolutas:
    raiz, material, musica, cancion, videos (dict rel -> ruta), fotos (dict rel -> ruta),
    truncado, ignorados (lista), esperado (dict rel -> fecha local esperada sin desfases)."""
    base = os.path.abspath(base)
    material = os.path.join(base, "Suiza '26 · Día 1")
    musica = os.path.join(base, "Música")
    for d in (os.path.join(material, "GoPro"), os.path.join(material, "Móvil"), musica):
        os.makedirs(d, exist_ok=True)
    videos, fotos, esperado = {}, {}, {}
    for i, (rel, ct, local) in enumerate(VIDEOS):
        r = os.path.join(material, rel)
        _video(r, ct, 330 + 110 * i)
        videos[rel] = r
        esperado[rel] = local
    for (rel, exif, local), color in zip(FOTOS, ("orange", "teal")):
        r = os.path.join(material, rel)
        _foto(r, color, exif)
        fotos[rel] = r
        esperado[rel] = local
    # mp4 truncado: sin el átomo moov final, ffprobe no lo puede leer.
    truncado = os.path.join(material, TRUNCADO)
    with open(videos[VIDEOS[0][0]], "rb") as f:
        datos = f.read()
    with open(truncado, "wb") as f:
        f.write(datos[: len(datos) // 3])
    ignorados = []
    for rel in IGNORADOS:
        r = os.path.join(material, rel)
        with open(r, "wb") as f:
            f.write(b"no es un medio\n" if rel.endswith(".txt") else datos[:2048])
        ignorados.append(r)
    cancion = os.path.join(musica, CANCION)
    _cancion(cancion)
    return {"raiz": base, "material": material, "musica": musica, "cancion": cancion,
            "videos": videos, "fotos": fotos, "truncado": truncado, "ignorados": ignorados,
            "esperado": esperado}
