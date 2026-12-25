"""Los textos sobre la imagen: el título de un clip o una foto y los subtítulos de las voces.

Los dibuja libass, tanto en el montaje (un filtro más de la toma) como en la vista previa (una imagen transparente que la página pone
encima del vídeo): el mismo texto, con la misma letra y en el mismo sitio. La letra es la de la app, para no depender de las del equipo."""
import base64
import math
import os
import re
import struct
import subprocess
import tempfile
import zlib

import numpy as np

ESTILOS = ("grande", "cine", "rotulo", "sencillo")
# como las teclas del teclado numérico: 7 8 9 arriba, 4 5 6 en medio, 1 2 3 abajo
POSICIONES = {"arriba-izquierda": 7, "arriba": 8, "arriba-derecha": 9, "izquierda": 4, "centro": 5, "derecha": 6,
              "abajo-izquierda": 1, "abajo": 2, "abajo-derecha": 3}
POSICION = {"grande": "centro", "cine": "centro", "rotulo": "abajo-izquierda", "sencillo": "abajo"}     # la de cada estilo si no dice otra
MOVIMIENTOS = ("fundido", "sube", "lado", "crece", "corte")         # cómo aparece: el primero, el de siempre
CAMPOS = ("texto", "estilo", "posicion", "tam", "color", "movimiento", "desde_s", "dura_s")
MAX_TEXTO, MAX_LINEAS = 200, 4
TAM_MIN, TAM_MAX = 50, 200          # % del tamaño del estilo
DURA_MIN = 0.5
FUNDIDO_S = 0.4                     # aparece y se va
ENTRA_S = 0.6                       # lo que tarda en llegar a su sitio el que sube o entra de lado
SUBE, LADO = 0.05, 0.05             # desde cuánto más abajo (en partes del alto) o más a un lado (del ancho)
CRECE = 0.06                        # cuánto más grande acaba el que crece
FPS = 25
FUENTES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "estudio_web", "fuentes")
ANCHO, ALTO = 1920, 1080            # el cuadro en el que se miden las letras; libass lo lleva a cualquier tamaño
PNG_ANCHO, PNG_ALTO = 1280, 720     # la imagen de la vista previa

# (letra de la primera línea, la de las demás, negrita, separación entre letras, desenfoque de la sombra)
_ESTILO = {"grande": (150, 64, 1, 0, 10), "cine": (92, 46, 0, 20, 8), "rotulo": (60, 40, 1, 0, 0), "sencillo": (58, 58, 0, 0, 6)}
_COLOR = re.compile(r"#[0-9a-fA-F]{6}\Z")


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _lineas(texto):
    return [x for x in (" ".join(l.split()) for l in str(texto).splitlines()) if x]


def invalido(t):
    """El fallo de un título, o None si vale."""
    if not isinstance(t, dict):
        return "el título debe ser un objeto con su texto"
    de_mas = sorted(set(t) - set(CAMPOS))
    if de_mas:
        return f"título: campo desconocido «{de_mas[0]}» (valen {', '.join(CAMPOS)})"
    texto = t.get("texto")
    if not isinstance(texto, str) or not _lineas(texto):
        return "título: falta el texto"
    if len(texto) > MAX_TEXTO or len(_lineas(texto)) > MAX_LINEAS:
        return f"título: como mucho {MAX_TEXTO} letras y {MAX_LINEAS} líneas"
    if t.get("estilo", "grande") not in ESTILOS:
        return f"título: «estilo» debe ser {', '.join(ESTILOS)}"
    if t.get("posicion") is not None and t["posicion"] not in POSICIONES:
        return f"título: «posicion» debe ser {', '.join(POSICIONES)}"
    if t.get("movimiento") is not None and t["movimiento"] not in MOVIMIENTOS:
        return f"título: «movimiento» debe ser {', '.join(MOVIMIENTOS)}"
    if "tam" in t and not (_num(t["tam"]) and TAM_MIN <= t["tam"] <= TAM_MAX):
        return f"título: «tam» va de {TAM_MIN} a {TAM_MAX} (%)"
    if "color" in t and not (isinstance(t["color"], str) and _COLOR.match(t["color"])):
        return "título: «color» debe ser como #ffffff"
    if "desde_s" in t and not (_num(t["desde_s"]) and t["desde_s"] >= 0):
        return "título: «desde_s» debe ser 0 o más"
    if t.get("dura_s") is not None and not (_num(t["dura_s"]) and t["dura_s"] >= DURA_MIN):
        return f"título: «dura_s» debe ser {DURA_MIN} o más"
    return None


def limpio(t):
    """El título sin lo que ya es de por defecto; {} si no hay texto."""
    if not isinstance(t, dict) or not _lineas(t.get("texto") or ""):
        return {}
    estilo = t.get("estilo") or "grande"
    r = {"texto": "\n".join(_lineas(t["texto"]))}
    if estilo != "grande":
        r["estilo"] = estilo
    if t.get("posicion") and t["posicion"] != POSICION.get(estilo):
        r["posicion"] = t["posicion"]
    if t.get("tam") and t["tam"] != 100:
        r["tam"] = t["tam"]
    if t.get("color") and t["color"].lower() != "#ffffff":
        r["color"] = t["color"].lower()
    if t.get("movimiento") and t["movimiento"] != MOVIMIENTOS[0]:
        r["movimiento"] = t["movimiento"]
    for k in ("desde_s", "dura_s"):
        if t.get(k):
            r[k] = t[k]
    return r


def ventana(t, dur):
    """(desde, hasta) del título en un clip que dura `dur` segundos: siempre dentro del clip y de 0,5 s al menos, si el clip da para eso."""
    a = max(0.0, min(float(t.get("desde_s") or 0), dur - DURA_MIN))
    b = dur if not t.get("dura_s") else min(dur, a + float(t["dura_s"]))
    return a, b


def movido(t, a, b, s):
    """(x, y, escala) del título `t`, que se ve de `a` a `b`, en el segundo `s`: lo que se aparta de su sitio, en partes del ancho y del alto,
    y lo grande que está. La página hace la misma cuenta (textos.js)."""
    m = t.get("movimiento")
    if m == "crece":
        return 0.0, 0.0, 1 + CRECE * min(max((s - a) / (b - a), 0), 1)
    if m not in ("sube", "lado"):
        return 0.0, 0.0, 1.0
    falta = (1 - min(max((s - a) / min(ENTRA_S, (b - a) / 2), 0), 1)) ** 3
    if m == "sube":
        return 0.0, SUBE * falta, 1.0
    derecha = POSICIONES[t.get("posicion") or POSICION[t.get("estilo") or "grande"]] % 3 == 0
    return (LADO if derecha else -LADO) * falta, 0.0, 1.0


def _tiempo(s):
    c = max(0, round(s * 100))
    return f"{c // 360000}:{c // 6000 % 60:02d}:{c // 100 % 60:02d}.{c % 100:02d}"


def _seguro(texto):
    """El texto sin nada que libass tome por una orden suya."""
    return texto.replace("\\", "\\\u2060").replace("{", "\\{").replace("}", "\\}")


def _bgr(color):
    return f"&H{color[5:7]}{color[3:5]}{color[1:3]}&".upper()


# el cuadro, cuánto encoge la letra de los títulos y los márgenes (a los lados y abajo) de cada formato: en el móvil, el texto y los botones de
# las aplicaciones tapan la parte de abajo
_FORMATO = {"horizontal": (ANCHO, ALTO, 1, 110, 90, 200, 64), "vertical": (1080, 1920, 0.72, 80, 330, 80, 330), "cuadrado": (1080, 1080, 0.72, 70, 80, 80, 60)}


def _cabecera(formato):
    ancho, alto, _, lado, abajo, lado_sub, abajo_sub = _FORMATO[formato]
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {ancho}
PlayResY: {alto}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: None

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: texto,Nimbus Sans,60,&H00FFFFFF,&H00FFFFFF,&H50000000,&H00000000,0,0,0,0,100,100,0,0,1,3,0,5,{lado},{lado},{abajo},1
Style: caja,Nimbus Sans,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H38000000,0,0,0,0,100,100,0,0,4,0,24,1,{lado + 24},{lado + 24},{abajo + 24},1
Style: subtitulo,Nimbus Sans,54,&H00FFFFFF,&H00FFFFFF,&H40000000,&H00000000,0,0,0,0,100,100,0,0,1,3,0,2,{lado_sub},{lado_sub},{abajo_sub},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _evento(a, b, estilo, texto, lado=0):
    return f"Dialogue: 0,{_tiempo(a)},{_tiempo(b)},{estilo},,{lado},{lado},0,,{texto}\n"


def _titulo_ass(t, a, b, fundido, formato):
    ancho, alto, encoge, lado, abajo = _FORMATO[formato][:5]
    estilo = t.get("estilo") or "grande"
    grande, chica, negrita, separa, desenfoque = _ESTILO[estilo]
    k = float(t.get("tam") or 100) / 100 * (encoge if estilo in ("grande", "cine") else 1)          # la letra pequeña ya cabe, y en el móvil se lee peor
    lineas = _lineas(t["texto"])
    if estilo == "cine":
        lineas = [x.upper() for x in lineas]
    sitio, mueve = POSICIONES[t.get("posicion") or POSICION[estilo]], t.get("movimiento") if fundido else None
    marcas = f"\\an{sitio}\\1c{_bgr(t.get('color') or '#ffffff')}"
    if desenfoque:
        marcas += f"\\blur{desenfoque * k * 0.35:.1f}"
    partes = [f"\\fs{grande * k:.0f}\\b{negrita}\\fsp{separa * k:.0f}}}{_seguro(lineas[0])}"]
    partes += [f"{{\\fs{chica * k:.0f}\\b0\\fsp{separa * k * 0.5:.0f}}}{_seguro(x)}" for x in lineas[1:]]
    texto, caja = "\\N".join(partes), "caja" if estilo == "rotulo" else "texto"
    f = min(FUNDIDO_S, (b - a) / 2)
    evento = lambda x, y, mas, margen=0: _evento(x, y, caja, f"{{{marcas}{mas}{texto}", margen)
    if mueve not in ("sube", "lado", "crece"):
        return evento(a, b, f"\\fad({round(f * 1000)},{round(f * 1000)})" if fundido and mueve != "corte" else "")
    # libass solo mueve a paso constante: mientras se mueve, un texto por fotograma, cada uno ya en su sitio
    lado, abajo = (lado + 24, abajo + 24) if caja == "caja" else (lado, abajo)
    x0, y0 = (ancho - lado, lado, ancho / 2)[sitio % 3], (alto - abajo, alto / 2, abajo)[(sitio - 1) // 3]
    n, res = math.ceil(a * FPS - 1e-6), ""
    llega = b if mueve == "crece" else min(b, a + min(ENTRA_S, (b - a) / 2))
    while n / FPS < llega - 1e-6:
        s = n / FPS
        x, y, escala = movido(t, a, b, s)
        se_ve = min(max(min((s - a) / f, (b - s) / f), 0), 1)
        # al crecer, los márgenes ceden lo mismo que crece la letra: las líneas se parten siempre por donde al principio
        margen = round((ancho - (ancho - 2 * lado) * escala) / 2) if escala != 1 else 0
        tapa = round(255 * (1 - se_ve))
        res += evento(s, min((n + 1) / FPS, b), f"\\pos({x0 + x * ancho:.2f},{y0 + y * alto:.2f})" + (f"\\fscx{100 * escala:.3f}\\fscy{100 * escala:.3f}" if escala != 1 else "")
                      + (f"\\fade({tapa},{tapa},{tapa},0,0,0,0)" if tapa else ""), max(margen, 1) if escala != 1 else 0)
        n += 1
    return res + (evento(n / FPS, b, f"\\pos({x0:.2f},{y0:.2f})\\fad(0,{round(f * 1000)})") if n / FPS < b - 1e-6 else "")


def ass(titulo=None, dur=0.0, subs=(), fundido=True):
    """El guion de libass de un clip de `dur` segundos: su título y sus subtítulos ([(desde, hasta, texto)], en segundos del clip)."""
    from . import render
    r = _cabecera(render.formato())
    for a, b, texto in subs:
        r += _evento(a, b, "subtitulo", "\\N".join(_seguro(x) for x in _lineas(texto)))
    if titulo:
        r += _titulo_ass(titulo, *ventana(titulo, dur), fundido, render.formato())
    return r


def filtro(ruta):
    """El filtro de ffmpeg que dibuja el guion `ruta`."""
    from . import render
    return f"ass=filename={render.escapar_filtro(ruta)}:fontsdir={render.escapar_filtro(FUENTES)}"


def filtro_toma(c, frames, fps, destino):
    """[filtro] con los textos de la toma `c` (su `titulo` y sus `subtitulos`), con el guion escrito en `destino`; [] si no lleva."""
    t = limpio(c.get("titulo") or {})
    subs = c.get("subtitulos") or ()
    if not t and not subs:
        return []
    with open(destino, "w", encoding="utf-8") as f:
        f.write(ass(t, frames / fps, subs))
    return [filtro(destino)]


def _escribir_png(rgba):
    """Los bytes de un PNG con los píxeles `rgba` (alto × ancho × 4)."""
    alto, ancho = rgba.shape[:2]
    filas = np.zeros((alto, 1 + ancho * 4), np.uint8)               # cada fila empieza por su filtro: 0, ninguno
    filas[:, 1:] = rgba.reshape(alto, -1)

    def trozo(nombre, datos):
        return struct.pack(">I", len(datos)) + nombre + datos + struct.pack(">I", zlib.crc32(nombre + datos))
    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(filas.tobytes(), 6)) + trozo(b"IEND", b""))


def png(titulo):
    """La imagen transparente del título, para la vista previa: los bytes de un PNG. Se dibuja sobre negro y sobre blanco, y de lo que
    cambia entre los dos sale la transparencia de cada punto (el modo transparente del filtro de ffmpeg la aplica dos veces)."""
    fd, ruta = tempfile.mkstemp(prefix="titulo_", suffix=".ass")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(ass(dict(limpio(titulo), desde_s=0, dura_s=None), 10.0, fundido=False))
        fondo = "color={}:s=%dx%d:r=1:d=1,format=gbrp,%s" % (PNG_ANCHO, PNG_ALTO, filtro(ruta))
        r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-filter_complex",
                            f"{fondo.format('black')}[n];{fondo.format('white')}[b];[n][b]vstack,format=rgb24[v]", "-map", "[v]",
                            "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True)
    finally:
        os.unlink(ruta)
    if r.returncode or len(r.stdout) != PNG_ANCHO * PNG_ALTO * 6:
        raise RuntimeError("no se pudo dibujar el título: " + r.stderr.decode(errors="replace")[-300:])
    negro, blanco = np.frombuffer(r.stdout, np.uint8).reshape(2, PNG_ALTO, PNG_ANCHO, 3).astype(np.float32)
    a = np.clip(255 - (blanco - negro).mean(axis=2, keepdims=True), 0, 255)
    color = np.where(a > 0.5, np.clip(negro * 255 / np.maximum(a, 0.5), 0, 255), 0)
    return _escribir_png(np.concatenate([color, a], axis=2).round().astype(np.uint8))


def png_datos(titulo):
    return "data:image/png;base64," + base64.b64encode(png(titulo)).decode()
