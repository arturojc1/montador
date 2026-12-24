"""Render de un segmento `clips`: las tomas del EDL sobre su tramo de canción, a 540p (baja) o 1080p (final).

Generaliza `render_bloque` de Suiza '26: realce de cara y corrección de luz opcionales por toma, voces con la
música bajada 14 dB, fundidos de la canción de 0,4 s (entrada) y 3,0 s (salida, que acaba en el total) y
sonoridad EBU R128 por canción y por voz (−16 LUFS) y limitador a −3 dBFS con latency=1. También lleva lo común a los demás renders (fotos, unión): fps, tamaños,
codificación, escapado de filtros, pico real y duración.

Las rutas solo van como argumentos de `-i` (nunca dentro de un filtro), así que espacios, tildes y apóstrofos
no necesitan escapado; lo que sí va en un filtro (drawtext) pasa por `escapar_filtro`.
"""
import contextlib
import contextvars
import json
import math
import os
import re
import subprocess
import sys
import tempfile

from . import audio, color, elecciones, encadenado, encuadre, narracion, optica, recuadro, revelado, titulos, velocidad

FPS = 25
DUCK_DB = -14.0
RAMPA_S = 0.15
FUNDIDO_ENTRADA_S = 0.4
FUNDIDO_SALIDA_S = 3.0      # acaba en `total`: la canción se apaga dentro de su segmento
LIMITE_PICO = 0.708         # −3 dBFS; con margen para que los picos entre muestras y el AAC no pasen de −1 dBTP
ATAQUE_MS = 1               # ataque del limitador (con 5 ms se escapaban transitorios: +1,3 dBTP en Picos v1)
# Sonoridad (EBU R128): cada tramo de canción y cada voz se lleva a su objetivo, para que ningún segmento suene más
# fuerte que otro ni ninguna voz se pierda. Las ganancias se limitan para no subir ruido ni aplastar nada.
OBJETIVO_MUSICA_LUFS = -16.0
OBJETIVO_VOZ_LUFS = -16.0
GANANCIA_MUSICA_DB = (-12.0, 12.0)
GANANCIA_VOZ_DB = (-6.0, 15.0)
# Sonido «ambiente» de una toma: su nivel (`nivel_db`, −12 por defecto) es relativo a la música, que queda en
# OBJETIVO_MUSICA_LUFS; la ganancia del clip para llegar ahí baja hasta −40 dB (nivel mínimo −30 con un clip fuerte).
GANANCIA_AMBIENTE_DB = (-40.0, 20.0)
# ebur128 no mide menos de 0,4 s: las tomas más cortas se miden en una ventana así de su original.
VENTANA_MEDIDA_S = 0.5
FUNDIDO_AMBIENTE_S = 0.2
ALTOS = (540, 1080, 2160)
# Codificación de los segmentos y de la unión según el alto (los tests la abrevian con mock.patch.dict).
CODIFICACION = {540: ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"],
                1080: ["-c:v", "libx264", "-preset", "medium", "-crf", "18"],
                2160: ["-c:v", "libx264", "-preset", "medium", "-crf", "18"]}
AUDIO = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
# Techo de tasa del vídeo (maxrate/bufsize/profile/level) según el alto, y etiquetas de color (bt709): se aplican
# a cada fragmento (segmento, tarjeta), no a la unión, que solo copia. El perfil y el nivel se fijan siempre (también
# en 540p): x264 los elige según el contenido y los fragmentos tienen que llevar el mismo SPS para juntarse sin recodificar.
TECHO = {540: ["-profile:v", "high", "-level", "3.1"],
         1080: ["-maxrate", "20M", "-bufsize", "40M", "-profile:v", "high", "-level", "4.1"],
         2160: ["-maxrate", "40M", "-bufsize", "80M", "-profile:v", "high", "-level", "5.1"]}
# Lo mismo con 10 bits por color: HEVC Main10, que es lo que leen las teles (H.264 de 10 bits no lo leen). Tarda más que H.264.
# Las cabeceras se repiten y el nivel se fija para juntar los fragmentos sin recodificar; los hilos se limitan por la memoria.
_X265 = "log-level=error:repeat-headers=1:open-gop=0:pools=6:frame-threads=2:level-idc="
CODIFICACION_10 = {540: ["-c:v", "libx265", "-preset", "veryfast", "-crf", "24", "-x265-params", _X265 + "3.1"],
                   1080: ["-c:v", "libx265", "-preset", "fast", "-crf", "18", "-x265-params", _X265 + "4.1"],
                   2160: ["-c:v", "libx265", "-preset", "fast", "-crf", "19", "-x265-params",
                          _X265.replace("pools=6:frame-threads=2", "pools=4:frame-threads=1:rc-lookahead=5:bframes=3") + "5.1"]}      # 2 GB en vez de 2,8, y ocupa lo mismo
TECHO_10 = {540: ["-profile:v", "main10", "-tag:v", "hvc1"],
            1080: ["-maxrate", "20M", "-bufsize", "40M", "-profile:v", "main10", "-tag:v", "hvc1"],
            2160: ["-maxrate", "40M", "-bufsize", "80M", "-profile:v", "main10", "-tag:v", "hvc1"]}
_BITS = contextvars.ContextVar("bits", default=8)
COLOR_BT709 = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
# Hilos del decodificador del original (HEVC de 5K) y del codificador de la toma intermedia, solo en 4K: con todos los
# núcleos, una toma de 2160p pasa de 2,6 GB de pico a 1,5 GB con estos tope por unos 18 % más de tiempo (ver el informe).
HILOS_TOMA = {2160: {"entrada": 2, "salida": 3}}
# Hilos de la tanda (varios decodificadores 4K y el codificador final): en 4K y con todos los núcleos, 8 entradas pasaban
# de 4 GB; con estos topes la tanda de 4 entradas da unos 2,9 GB (ver el informe).
HILOS_TANDA = {2160: {"entrada": 1, "salida": 4}}
# Tomas que como mucho junta una orden de ffmpeg al componer un segmento (valor por medida: ver el informe; el pico
# crece unos 0,23 GB por entrada en 4K sobre una base de 1,9 GB del codificador).
TANDA_TOMAS = 4
TANDA_TOMAS_10 = 3         # en 4K con 10 bits, cada entrada son unos 0,37 GB
# Tomas con sonido ambiente que como mucho abre a la vez el paso de audio del segmento: si hay más, cada grupo se mezcla
# antes en un fichero aparte (solo audio) y el paso final abre ese.
TANDA_AMBIENTE = 8
INTERMEDIA_CRF = {540: "16", 1080: "10", 2160: "12"}   # tomas sueltas antes de unirlas: casi sin pérdida
# Los efectos (sonido ambiente, zoom y fundidos de imagen) no la suben: sus campos van en el EDL y ya cambian la huella,
# y subirla obligaría a volver a renderizar los montajes que no los llevan.
VERSION_RENDER = 6         # súbela si cambia el render: invalida las huellas de los segmentos (6: transición, techo y color horneados, tandas)
HORIZONTAL_MIN = 1.2       # w/h desde el que una toma no 16:9 se recorta para llenar el cuadro (4:3 = 1,33)


FORMATOS = {"horizontal": (16, 9), "vertical": (9, 16), "cuadrado": (1, 1)}
_FORMATO = contextvars.ContextVar("formato", default="horizontal")


@contextlib.contextmanager
def en_formato(nombre):
    """Dentro, todo se renderiza en ese formato (de FORMATOS): el montaje se edita en 16:9 y cada toma se vuelve a encuadrar desde el original."""
    antes = _FORMATO.set(nombre)
    try:
        yield
    finally:
        _FORMATO.reset(antes)


def formato():
    return _FORMATO.get()


def tamano(alto):
    """(ancho, alto) del render: `alto` es el lado corto, como en «1080p»."""
    if alto not in ALTOS:
        raise ValueError(f"alto no válido: {alto} (vale {' o '.join(map(str, ALTOS))})")
    a, b = FORMATOS[formato()]
    return alto * a // min(a, b), alto * b // min(a, b)


@contextlib.contextmanager
def a_bits(bits):
    """Dentro, todo se renderiza con `bits` por color, 8 o 10: las tomas intermedias, los fragmentos y la unión."""
    antes = _BITS.set(bits)
    try:
        yield
    finally:
        _BITS.reset(antes)


def bits():
    return _BITS.get()


def pixel():
    return "yuv420p10le" if bits() == 10 else "yuv420p"


def codificacion(alto):
    return list((CODIFICACION_10 if bits() == 10 else CODIFICACION)[alto])


def techo(alto):
    return list((TECHO_10 if bits() == 10 else TECHO)[alto])


def intermedia(alto):
    """La codificación de lo que se vuelve a leer enseguida (una toma suelta, el montaje del que se corta un tramo): casi sin pérdida."""
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", INTERMEDIA_CRF[alto], "-pix_fmt", pixel()]


def grafo(texto):
    """El grafo de filtros `texto`, escrito para 8 bits, con los bits que tocan. Lo que solo sabe trabajar con 8 (el zoom, la viñeta, el
    grano y la cámara lenta interpolada) lo sigue haciendo: ffmpeg convierte, con tramado, antes y después."""
    if bits() != 10:
        return texto
    texto = re.sub(r"format=(yuva?420p)(?![0-9a-z])", r"format=\1XX", texto).replace("XX", "10le")
    texto = re.sub(r"overlay=(?!format)", "overlay=format=yuv420p10:", texto)
    return re.sub(r"(lutyuv=y=\d+:u=128:v=128)", r"format=yuv420p,\1", texto)     # sus números son de 8 bits


def salida_video(alto):
    """Opciones de vídeo de un fragmento a `alto`: codificación, píxel, techo de tasa y etiquetas de color."""
    return [*codificacion(alto), "-pix_fmt", pixel(), *techo(alto), *COLOR_BT709]


def escapar_filtro(valor):
    """Escapa un valor (una ruta, un texto) para ponerlo como opción de un filtro dentro de un filtergraph:
    primero el nivel de la opción (\\ ' :) y luego el del grafo (\\ ' [ ] , ;)."""
    v = str(valor)
    for c in ("\\", "'", ":"):
        v = v.replace(c, "\\" + c)
    res = []
    for c in v:
        res.append("\\" + c if c in "\\'[],;" else c)
    return "".join(res)


class SinMemoria(RuntimeError):
    """ffmpeg murió por SIGKILL (returncode -9): lo normal cuando el ámbito de systemd (MemoryMax) o el kernel lo
    matan por falta de memoria. `--progreso` lo marca con `"sin_memoria": true` para que la app lo reconozca."""


def _fallo_ffmpeg(que, returncode, ultima):
    if returncode == -9:
        return SinMemoria(f"{que}: ffmpeg falló (lo mató el sistema, probablemente por falta de memoria)")
    return RuntimeError(f"{que}: ffmpeg falló ({ultima})")


def ffmpeg(args, que="ffmpeg", progreso=None):
    """Ejecuta ffmpeg; RuntimeError con la última línea del error si falla.
    `progreso`: callable (hecho_s: float) -> None; si se da, se añade «-progress pipe:1 -nostats» y se le avisa con
    el tiempo ya codificado (out_time_us)."""
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y"]
    if progreso is None:
        r = subprocess.run([*cmd, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            ultima = (r.stderr.strip().splitlines() or ["sin mensaje"])[-1]
            raise _fallo_ffmpeg(que, r.returncode, ultima)
        return r
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as err:
        proc = subprocess.Popen([*cmd, "-progress", "pipe:1", "-nostats", *args], stdout=subprocess.PIPE,
                                stderr=err, text=True, stdin=subprocess.DEVNULL)
        try:
            for linea in proc.stdout:
                if linea.startswith("out_time_us="):
                    try:
                        progreso(max(int(linea.split("=", 1)[1]), 0) / 1e6)
                    except ValueError:
                        pass                    # «N/A» al principio
            proc.wait()
        finally:
            if proc.poll() is None:             # cancelado (señal o excepción): no dejar ffmpeg huérfano
                proc.kill()
                proc.wait()
        if proc.returncode != 0:
            err.seek(0)
            ultima = (err.read().strip().splitlines() or ["sin mensaje"])[-1]
            raise _fallo_ffmpeg(que, proc.returncode, ultima)
    return subprocess.CompletedProcess(proc.args, 0)


# Aviso de progreso del segmento que se está renderizando (lo pone montaje); lo usan los renders de segmentos.
# Es global del proceso y no es seguro con hilos: solo lo fija la CLI (`montar`/`final`), que renderiza en serie.
PROGRESO_CODIFICAR = None

# Receptor de los mensajes de estado (texto en español para el registro de la interfaz). Como PROGRESO_CODIFICAR, es
# global del proceso y solo lo fija la CLI con --progreso; sin él, `mensaje` no hace nada.
MENSAJE = None

# Dónde mira `memoria_grupo` (parcheables en las pruebas).
CGROUP_PROPIO = "/proc/self/cgroup"
RAIZ_CGROUP = "/sys/fs/cgroup"


def mensaje(texto):
    """Cuenta al registro qué está haciendo el motor (si la CLI lo pidió con --progreso)."""
    if MENSAJE:
        MENSAJE(texto)


def mmss(segundos):
    """Una duración como m:ss («12:32»)."""
    s = int(round(segundos))
    return f"{s // 60}:{s % 60:02d}"


def memoria_grupo():
    """La memoria del grupo de control (cgroup v2) de este proceso: {"usada": bytes (anon de memory.stat), "tope":
    bytes de memory.max o None si no tiene tope}. None si no se puede leer (otro sistema, sin permisos…)."""
    try:
        with open(CGROUP_PROPIO, encoding="utf-8") as f:
            ruta = next(l[3:].strip() for l in f if l.startswith("0::"))
        base = os.path.join(RAIZ_CGROUP, ruta.lstrip("/"))
        with open(os.path.join(base, "memory.stat"), encoding="utf-8") as f:
            usada = next(int(l.split()[1]) for l in f if l.startswith("anon "))
        with open(os.path.join(base, "memory.max"), encoding="utf-8") as f:
            tope = f.read().strip()
        return {"usada": usada, "tope": None if tope == "max" else int(tope)}
    except (OSError, StopIteration, ValueError, IndexError):
        return None


def duracion(ruta):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", ruta],
                         capture_output=True, check=True, text=True).stdout
    return float(out.strip())


def pico_real_db(ruta):
    """Pico real (dBTP) del audio de `ruta`."""
    return medir_sonido(ruta)["pico_db"]


def medir_sonido(ruta):
    """El volumen de `ruta` como lo miden las televisiones y YouTube (EBU R128): {lufs (el volumen medio que se percibe), lra (cuánto
    cambia de lo flojo a lo fuerte) y pico_db (pico real, dBTP)}. Un silencio da lufs None."""
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", ruta, "-vn", "-af", "ebur128=peak=true",
                          "-f", "null", "-"], check=True, capture_output=True, text=True).stderr
    picos = [ln.split("Peak:")[1].split("dBFS")[0] for ln in err.splitlines() if ln.strip().startswith("Peak:")]
    if not picos:
        raise RuntimeError(f"ebur128 no dio el pico de {ruta}")
    v = picos[-1].strip()

    def ultimo(nombre, unidad):
        xs = [ln.split(f"{nombre}:")[1].split(unidad)[0].strip() for ln in err.splitlines() if ln.strip().startswith(f"{nombre}:")]
        x = float(xs[-1]) if xs and xs[-1] not in ("nan", "") else None
        return x if x is not None and x > -70 else None
    return {"lufs": ultimo("I", "LUFS"), "lra": ultimo("LRA", "LU"), "pico_db": float("-inf") if v in ("-inf", "") else float(v)}


_SONORIDAD = {}


def sonoridad_lufs(ruta, inicio_s, dur_s, filtros=()):
    """Sonoridad integrada (LUFS, EBU R128) del audio de `ruta` entre inicio_s e inicio_s + dur_s; None si no hay
    audio o es silencio. Con `filtros` (la corrección de sonido de la toma) se mide como suena después de ellos. Se guarda en
    memoria por (ruta, tamaño, mtime, inicio, duración, filtros)."""
    try:
        st = os.stat(ruta)
    except OSError:
        return None
    clave = (ruta, st.st_size, st.st_mtime_ns, round(inicio_s, 3), round(dur_s, 3), tuple(filtros))
    if clave not in _SONORIDAD:
        err = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-ss", f"{max(inicio_s, 0):.3f}",
                              "-t", f"{max(dur_s, 0.1):.3f}", "-i", ruta, "-vn", "-af", ",".join([*filtros, "ebur128"]), "-f", "null", "-"],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL).stderr
        valor = None
        resumen = err.split("Summary:")[-1] if "Summary:" in err else ""
        for ln in resumen.splitlines():
            ln = ln.strip()
            if ln.startswith("I:"):
                try:
                    valor = float(ln.split()[1])
                except (IndexError, ValueError):
                    valor = None
                break
        _SONORIDAD[clave] = valor if valor is not None and valor > -70 else None
    return _SONORIDAD[clave]


def ganancia_db(lufs, objetivo, limites):
    """dB que llevan `lufs` a `objetivo`, dentro de `limites`; 0 si no se pudo medir."""
    if lufs is None:
        return 0.0
    return round(min(max(objetivo - lufs, limites[0]), limites[1]), 2)


def ganancia_musica(tramo, total):
    ruta = tramo.get("ruta")
    return ganancia_db(sonoridad_lufs(ruta, tramo["inicio_s"], total) if ruta else None, OBJETIVO_MUSICA_LUFS,
                       GANANCIA_MUSICA_DB)


def temporal_junto(salida):
    """Ruta temporal junto a `salida` (mismo sistema de ficheros: os.replace / os.link exclusivo)."""
    base, ext = os.path.splitext(salida)
    return base + ".en_curso" + ext


def tiene_audio(ruta):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of",
                          "csv=p=0", ruta], capture_output=True, text=True).stdout
    return bool(out.strip())


def _fps(ruta):
    """Los fotogramas por segundo del vídeo, o None."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate", "-of",
                          "csv=p=0", ruta], capture_output=True, text=True).stdout.strip().strip(",")
    n, _, m = out.partition("/")
    try:
        return float(n) / float(m or 1)
    except (ValueError, ZeroDivisionError):
        return None


def dimensiones(ruta):
    """(ancho, alto) tal como se verá tras aplicar la rotación de los metadatos."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json", ruta],
                         check=True, capture_output=True, text=True).stdout
    s = json.loads(out)["streams"][0]
    w, h = s["width"], s["height"]
    rot = 0
    for sd in s.get("side_data_list", []):
        if "rotation" in sd:
            rot = int(round(float(sd["rotation"])))
    rot = rot or int(round(float(s.get("tags", {}).get("rotate", 0))))
    return (h, w) if abs(rot) % 180 == 90 else (w, h)


_CAMPOS_FIRMA = ("codec_type,codec_name,profile,level,width,height,pix_fmt,r_frame_rate,time_base,sample_rate,"
                 "channels,channel_layout,sample_fmt,color_space,color_primaries,color_transfer,color_range,field_order")


def firma_flujos(ruta):
    """Los parámetros que tienen que coincidir para unir sin recodificar, por flujo, o None si ffprobe no puede."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", f"stream={_CAMPOS_FIRMA}", "-of", "json", ruta],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    try:
        flujos = json.loads(r.stdout)["streams"]
    except (ValueError, KeyError):
        return None
    return sorted(json.dumps(f, sort_keys=True) for f in flujos)


def parametros_iguales(rutas):
    """True si todos los fragmentos tienen la misma codificación (códec, perfil, nivel, resolución, píxel, fps,
    timebase, color y audio): solo así se pueden juntar con `concat -c copy`. False si falta alguno o ffprobe falla."""
    firmas = [firma_flujos(r) for r in rutas]
    if not firmas or any(f is None for f in firmas) or len(firmas[0]) != 2:
        return False
    return all(f == firmas[0] for f in firmas)


def frames_total(tramo):
    return round((tramo["fin_s"] - tramo["inicio_s"]) * FPS)


def inicios_frames(edl, tramo):
    """Fotograma de inicio de cada toma y, al final, el total (la misma aritmética en el render y el MLT)."""
    return [round(c["t_segmento_s"] * FPS) for c in edl] + [frames_total(tramo)]


# --- realce y luz (de Suiza, con el cuadro W×H en lugar de 1920×1080 fijo) -----------------------------------------

CURVA_GLOBAL = [(0, 0), (0.1, 0.17), (0.25, 0.35), (0.5, 0.58), (0.8, 0.82), (1, 1)]
ROJO_CARA = [(0, 0), (0.25, 0.28), (0.5, 0.53), (0.85, 0.85), (1, 1)]
AZUL_CARA = [(0, 0), (0.25, 0.23), (0.5, 0.47), (0.85, 0.85), (1, 1)]
CURVA_CARA = [(0, 0), (0.1, 0.16), (0.25, 0.37), (0.5, 0.62), (1, 1)]
CURVA_ROJO = [(0, 0), (0.5, 0.51), (1, 1)]
CURVA_AZUL = [(0, 0), (0.5, 0.49), (1, 1)]
LUZ = "eq=gamma=1.25:saturation=1.1"


def _curva(puntos, g):
    """Puntos de curves mezclados con la identidad: g=0 no hace nada, g=1 la curva completa."""
    return " ".join(f"{x:g}/{x + g * (y - x):.3f}" for x, y in puntos)


def _realce(i, rc, W, H):
    """Cadena [r{i}] -> [v{i}]: luz de habitación + realce de la cara sobre el cuadro W×H.

    realce_cara = {cx, cy, rx, ry, fuerza, global} (coordenadas relativas al cuadro): elipse de centro (cx, cy)
    y semiejes (rx, ry); fuerza 0-1, opacidad del extra sobre la cara; global 0-1 (0 por defecto), subida suave
    de sombras y medios de todo el cuadro. La máscara se calcula a W/4×H/4 y se amplía."""
    cx, cy, rx, ry = (float(rc[k]) for k in ("cx", "cy", "rx", "ry"))
    fuerza = min(max(float(rc.get("fuerza", 1.0)), 0.0), 1.0)
    glob = min(max(float(rc.get("global", 0.0)), 0.0), 1.0)
    mw, mh = W // 4, H // 4
    sigma = 45 * W / 1920
    elipse = f"255*{fuerza:.3f}*lt(pow((X/W-{cx})/{rx},2)+pow((Y/H-{cy})/{ry},2),1)"
    base = f"[r{i}]"
    pre = ""
    if glob > 0:
        pre = (f"[r{i}]curves=master='{_curva(CURVA_GLOBAL, glob)}':"
               f"red='{_curva(CURVA_ROJO, glob)}':blue='{_curva(CURVA_AZUL, glob)}'[g{i}];")
        base = f"[g{i}]"
    return (pre + f"{base}split=3[o{i}][l{i}][m{i}];"
            f"[l{i}]curves=master='{_curva(CURVA_CARA, 1)}':red='{_curva(ROJO_CARA, 1)}':"
            f"blue='{_curva(AZUL_CARA, 1)}',hqdn3d=2:1.5:3:3,format=yuva420p[c{i}];"
            f"[m{i}]scale={mw}:{mh},format=gray,geq=lum='{elipse}',gblur=sigma={sigma:.2f}:steps=3,"
            f"scale={W}:{H}:flags=bicubic,format=gray[k{i}];"
            f"[c{i}][k{i}]alphamerge[a{i}];"
            f"[o{i}][a{i}]overlay=format=auto,format=yuv420p[v{i}]")


# --- zoom y fundidos de imagen --------------------------------------------------------------------------------------

def perspective_zoom(z):
    """Filtro `perspective` de un zoom centrado subpíxel: en cada fotograma, el rectángulo de la imagen de tamaño
    W/z × H/z (`z`: expresión de ffmpeg con `in`, el número de fotograma desde 1) va al cuadro entero, con
    coordenadas en coma flotante (`zoompan` redondea a píxeles enteros y tiembla)."""
    s = f"(1-1/({z}))/2"
    x_a, x_b = f"W*{s}", f"W-W*{s}"
    y_a, y_b = f"H*{s}", f"H-H*{s}"
    return (f"perspective=x0='{x_a}':y0='{y_a}':x1='{x_b}':y1='{y_a}':x2='{x_a}':y2='{y_b}':"
            f"x3='{x_b}':y3='{y_b}':interpolation=cubic:sense=source:eval=frame")


def zoom_de(c, frames, cola=0):
    """El filtro del zoom que pide la toma o foto `c` a lo largo de sus `frames` fotogramas; None sin zoom.
    Con `cola`, sigue tantos fotogramas más tal como acaba. Con t/d la fracción recorrida: acercar z = 1 + pct/100·t/d; alejar z = 1 + pct/100·(1 − t/d)."""
    modo = c.get("zoom")
    if modo not in ("acercar", "alejar"):
        return None
    pct = c.get("zoom_pct")
    k = (elecciones.ZOOM_PCT_DEFECTO if pct is None else pct) / 100
    avance = f"min((in-1)/{frames},1)" if cola else f"(in-1)/{frames}"
    return perspective_zoom(f"1+{k:g}*{avance}" if modo == "acercar" else f"1+{k:g}*(1-{avance})")


def fundidos_imagen(c, frames):
    """Los filtros de fundido desde y hacia negro de `c` (lineales, en fotogramas enteros; no cambian la duración).
    Si entrada y salida no caben en la toma, se acotan en proporción."""
    entrada = float(c.get("fundido_img_entrada_s") or 0)
    salida = float(c.get("fundido_img_salida_s") or 0)
    d = frames / FPS
    if entrada + salida > d:
        k = d / (entrada + salida)
        entrada, salida = entrada * k, salida * k
    n_e = min(frames, max(1, int(entrada * FPS + 0.5))) if entrada > 0 else 0
    n_s = 0
    if salida > 0:
        n_e = min(n_e, max(frames - 1, 1))          # que quede al menos un fotograma para la salida
        n_s = max(1, min(frames - n_e, int(salida * FPS + 0.5)))
    if frames == 1:                                 # el único fotograma es a la vez el primero y el último
        return ["fade=t=in:s=0:n=1"] if n_e or n_s else []
    res = [f"fade=t=in:s=0:n={n_e}"] if n_e else []
    if n_s:
        # ffmpeg llega al negro en el fotograma s+n: tiene que ser el último de la toma (frames-1)
        n_s = min(n_s, frames - 1)
        res.append(f"fade=t=out:s={frames - 1 - n_s}:n={n_s}")
    return res


def sobre_imagen(c, frames, textos=None):
    """Los filtros que van sobre la imagen ya colocada de la toma `c`: sus textos y sus fundidos. `textos`: el fichero donde dejar el
    guion de su título y sus subtítulos (sin él no se dibujan). El zoom no los amplía y el fundido a negro sí los apaga."""
    return (titulos.filtro_toma(c, frames, FPS, textos) if textos else []) + fundidos_imagen(c, frames)


def efectos_imagen(c, frames, textos=None):
    """Los filtros de imagen (zoom, textos y fundidos) de la toma `c`, en orden; [] sin campos."""
    z = zoom_de(c, frames)
    return ([z] if z else []) + sobre_imagen(c, frames, textos)


def entrada_cola(previa):
    """Los argumentos para leer la cola de `previa` = (toma intermedia, sus fotogramas sin contar la cola)."""
    ruta, frames = previa
    return ["-ss", f"{max(frames - 0.5, 0) / FPS:.3f}", "-i", ruta]


def con_cola(cad, i, cola, n, resto=(), tipo="disolver"):
    """El grafo `cad`, que acaba en [v{i}], con la imagen de [cola] encima `n` fotogramas, yéndose con la transición `tipo`, y
    después los filtros `resto`; acaba también en [v{i}]."""
    base = cad.removesuffix(f"[v{i}]")
    fin = "".join(f",{x}" for x in resto)
    return (f"{base}[base{i}];[{cola}]trim=end_frame={n},setpts=PTS-STARTPTS,setsar=1[cola{i}];"
            + encadenado.mezcla(f"base{i}", f"cola{i}", n, tipo=tipo, fps=FPS) + f"{fin}[v{i}]")


def colas(tomas, frames_tomas):
    """Los fotogramas de cola que tiene que dejar cada toma (o foto) para que la siguiente se funda con ella."""
    return [encadenado.fotogramas(tomas[i + 1], frames_tomas[i + 1], FPS) if i + 1 < len(tomas) else 0 for i in range(len(tomas))]


def _cadena_video(i, w, h, frames, W, H, luz=False, realce=None, efectos=(), correccion=None, lente=(), mover=None, desde=0, ritmo=None, revela=(), encuadra=None, para=()):
    """[i:v] -> [v{i}]: la toma encajada en W×H a 25 fps, con su óptica, su luz, su corrección de color, su realce y sus efectos.
    `lente`: los filtros que la enderezan; `mover`: el que la estabiliza, con `desde` fotogramas de más por delante (los que
    necesita para suavizar), que se quitan. `ritmo`: los filtros de su velocidad, (antes, después) de darle tamaño. `revela`: los que
    la pasan a color normal (revelado.py), que van lo primero después de darle tamaño. `encuadra`: (su encuadre, los px a los que se prepara la
    imagen entera, cuánto es eso respecto a como sale sin encuadrar, la expresión de lo que se lleva del clip), o None (ver encuadre.py).
    `para`: los que congelan la imagen (velocidad.parada)."""
    etalonaje = "".join("," + x for x in color.filtros(correccion, H))
    antes, mezcla = ritmo or ([f"fps={FPS}"], [])
    corte = ["tpad=stop_mode=clone:stop_duration=2", f"trim=end_frame={frames}", "setpts=PTS-STARTPTS"]
    f = ",".join(antes if mover or mezcla else ["tpad=stop_mode=clone:stop_duration=2", *antes, *corte[1:]])
    # la óptica es de la imagen entera: después de darle tamaño y antes de recortarla o ponerle bandas
    op = "".join("," + x for x in [*revela, *mezcla, *(corte if mezcla and not mover else ()), *lente, *([mover, "tpad=stop_mode=clone:stop_duration=2", f"trim=start_frame={desde}:end_frame={desde + frames}",
                                              "setpts=PTS-STARTPTS"] if mover else []), *para])
    fin = f"r{i}" if realce else f"v{i}"
    if encuadra:
        e, (pw, ph), k, avance = encuadra
        visto, esquina = encuadre.visto(w / h)
        cadena = [f"scale={pw}:{ph}:flags=lanczos:out_range=tv{op}", "setsar=1", *([LUZ] if luz else []), *color.filtros(correccion, round(H * k), esquina, visto),
                  *encuadre.filtros(e, w / h, pw, ph, W, H, avance)]
        cad = f"[{i}:v]{f},{','.join(cadena)},format=yuv420p[{fin}]"
    elif abs(w / h - 16 / 9) < 0.02:
        f += f",scale={W}:{H}:flags=lanczos:out_range=tv{op},setsar=1"
        if luz:
            f += "," + LUZ
        cad = f"[{i}:v]{f}{etalonaje},format=yuv420p[{fin}]"
    elif w / h >= HORIZONTAL_MIN:
        # horizontal en otra proporción (4:3 de la GoPro, 3:2): llena el cuadro recortando arriba y abajo
        f += f",scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos:out_range=tv{op},crop={W}:{H},setsar=1"
        if luz:
            f += "," + LUZ
        cad = f"[{i}:v]{f}{etalonaje},format=yuv420p[{fin}]"
    else:
        # vertical o casi cuadrado: entero, con bandas negras a los lados (sin fondo difuminado)
        f += f",scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos:out_range=tv{op}"
        if etalonaje:           # antes de las bandas: aclarar las sombras no las vuelve grises
            f += ("," + LUZ if luz else "") + etalonaje
        f += f",pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
        if luz and not etalonaje:
            f += "," + LUZ
        cad = f"[{i}:v]{f},format=yuv420p[{fin}]"
    cad += ";" + _realce(i, realce, W, H) if realce else ""
    if efectos:       # detrás de todo (encuadre, luz y realce ya puestos): el zoom amplía la imagen terminada
        fin_v = f"[v{i}]"
        cad = cad.removesuffix(fin_v) + "," + ",".join(efectos) + fin_v
    return cad


def _ganancia_duck(rangos):
    """Expresión de volumen: 1 fuera de voz y −14 dB dentro, con rampas de 0,15 s. Cada rango es (a, b) o
    (a, b, db) si la toma pide otro nivel (0 dB: no baja)."""
    r = RAMPA_S
    partes = []
    for x in rangos:
        a, b = x[0], x[1]
        db = x[2] if len(x) > 2 else DUCK_DB
        if db >= 0:
            continue
        g = 10 ** (db / 20)
        partes.append(f"(1-{1 - g:.5f}*min(clip((t-{a - r:.3f})/{r},0,1),clip(({b + r:.3f}-t)/{r},0,1)))")
    return "*".join(partes)


def correccion_audio(c):
    """Los filtros de la velocidad y de la corrección de sonido de la toma `c`, para poner al principio de su cadena («» sin corrección)."""
    return "".join(x + "," for x in velocidad.filtros_audio(velocidad.de(c)) + audio.filtros(c.get("audio")))


def _sonido_toma(c, dur, entrada_def, salida_def):
    """Filtros de volumen y fundidos del sonido propio de la toma `c` (de `dur` s), a continuación de la ganancia
    automática. Sin campos (o a 0), los fundidos de siempre (`entrada_def` y `salida_def`: (st, d) o None)."""
    f = ""
    v = c.get("volumen_db")
    if v is not None and v <= elecciones.VOLUMEN_MIN_DB:
        f += "volume=0,"          # el mínimo del control es «silencio», no −30 dB
    elif v:
        f += f"volume={v:g}dB,"
    fe, fs = c.get("fundido_entrada_s"), c.get("fundido_salida_s")
    if not fe:
        if entrada_def:
            f += f"afade=t=in:st=0:d={entrada_def},"
    elif fe > 0:
        f += f"afade=t=in:d={min(fe, dur):g},"
    if not fs:
        if salida_def:
            f += f"afade=t=out:st={max(dur - salida_def[0], 0):.3f}:d={salida_def[1]},"
    elif fs > 0:
        f += f"afade=t=out:st={max(dur - fs, 0):.3f}:d={min(fs, dur):g},"
    return f


def cadena_musica(idx, total, rangos_voz=(), ganancia=0.0):
    """[idx:a] -> [mus]: la canción del tramo a su sonoridad (`ganancia` dB), con sus fundidos (y el ducking de las
    voces)."""
    mus = (f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={ganancia:.2f}dB,apad,"
           f"atrim=duration={total:.3f},"
           f"afade=t=in:st=0:d={FUNDIDO_ENTRADA_S},"
           f"afade=t=out:st={max(total - FUNDIDO_SALIDA_S, 0):.3f}:d={min(FUNDIDO_SALIDA_S, total):.3f}")
    duck = _ganancia_duck(rangos_voz) if rangos_voz else ""
    if duck:
        mus += ",volume='" + duck + "':eval=frame"
    return mus + "[mus]"


def limitador(total):
    return (f"atrim=duration={total:.3f},"
            f"alimiter=limit={LIMITE_PICO}:level=0:attack={ATAQUE_MS}:release=50:latency=1[aout]")


def entrada_musica(tramo, total, que):
    ruta = tramo.get("ruta")
    if not ruta or not os.path.isfile(ruta):
        raise ValueError(f"{que}: no encuentro la canción «{tramo.get('cancion')}» ({ruta})")
    return ["-ss", f"{tramo['inicio_s']:.3f}", "-t", f"{total + 0.5:.3f}", "-i", ruta]


def _cola_video(partes, frames, hueco_f):
    """El vídeo del remate de la transición horneada: se funde a negro en los últimos `hueco_f` fotogramas de sus
    `frames` y siguen `hueco_f` de negro. Cambia la etiqueta final [vout] por la de entrada del remate."""
    if not hueco_f:
        return list(partes)
    td = hueco_f / FPS
    res = [x.replace("[vout]", "[vbase]") for x in partes]
    res.append(f"[vbase]fade=t=out:st={max(frames / FPS - td, 0):.3f}:d={td:.3f},"
               f"tpad=stop_mode=add:stop_duration={td:.3f}:color=black,format=yuv420p[vout]")
    return res


def _cola_audio(partes, frames, hueco_f):
    """El audio del remate: `hueco_f` fotogramas de silencio tras el segmento. Cambia [aout] por [abase]."""
    if not hueco_f:
        return list(partes)
    td = hueco_f / FPS
    res = [x.replace("[aout]", "[abase]") for x in partes]
    res.append(f"[abase]apad=pad_dur={td:.3f},atrim=duration={(frames + hueco_f) / FPS:.3f}[aout]")
    return res


def cola_transicion(partes, frames, hueco_f):
    """Hornea la transición al final del segmento (la unión ya no mezcla nada): el vídeo se funde a negro en los
    últimos `hueco_f` fotogramas y siguen `hueco_f` de negro; el audio sigue con otros tantos de silencio."""
    return _cola_audio(_cola_video(partes, frames, hueco_f), frames, hueco_f)


def _escribir_grafo(partes, dir=None):
    """Escribe el grafo en un script temporal (en `dir` si se da: el proyecto, no /tmp)."""
    fd, script = tempfile.mkstemp(prefix=f"grafo_{os.getpid()}_", suffix=".txt", dir=dir)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(grafo(";\n".join(partes)) + "\n")
    return script


def rangos_voz(edl):
    """[(a, b, toma)] en s del segmento de cada toma con voz (por las frases que casan)."""
    res = []
    for c in edl:
        if c.get("voz") and "voz_inicio_s" in c:
            a = c["t_segmento_s"] + (c["voz_inicio_s"] - c["entrada_s"]) / velocidad.de(c)
            b = c["t_segmento_s"] + (c["voz_fin_s"] - c["entrada_s"]) / velocidad.de(c)
            res.append((a, b, c))
    return res


def segmento_clips(p, seg, edl, tramo, salida, alto=540, hueco_f=0):
    """Renderiza el segmento `clips` en `salida` (mp4 W×alto, 25 fps, yuv420p, AAC 48 kHz).

    p: directorio del proyecto; seg: el segmento de proyecto.json; edl: las tomas de `componer` con `ruta`
    (y opcionales `corregir_luz` y `realce_cara`); tramo: el de `tramo_del_segmento`. Dura exactamente el tramo
    (en fotogramas) más `hueco_f` de transición horneada (fundido a negro y negro en silencio, ver cola_transicion)."""
    que = f"segmento «{seg.get('id')}»"
    if not edl:
        raise ValueError(f"{que}: no tiene tomas")
    W, H = tamano(alto)
    # con apertura (la primera toma, antes de la música) el segmento dura apertura + tramo y la canción entra detrás
    ap = edl[0] if edl[0].get("ancla") == "apertura" else None
    ap_f = round(velocidad.largo(ap) * FPS) if ap else 0
    ap_s = ap_f / FPS
    total_mus = tramo["fin_s"] - tramo["inicio_s"]
    n_total = frames_total(tramo) + ap_f
    total = n_total / FPS if ap else total_mus
    inicios = [round(c["t_segmento_s"] * FPS) for c in edl] + [n_total]
    for i, c in enumerate(edl):
        if inicios[i + 1] - inicios[i] <= 0:
            raise ValueError(f"{que}: la toma {i + 1} ({c.get('archivo')}) no ocupa ningún fotograma")
        if not os.path.isfile(c["ruta"]):
            raise ValueError(f"{que}: no encuentro el vídeo {c['ruta']}")
    with directorio_de_trabajo(salida) as tomas_dir:
        _segmento_clips(seg, edl, tramo, salida, alto, que, W, H, total, n_total, inicios, tomas_dir,
                        total_mus, ap_s, hueco_f)


def _toma_intermedia(i, c, frames, W, H, alto, destino, que, cola=0, previa=None):
    """Renderiza la toma `c` sola (un único decodificador del original) a W×H, 25 fps y `frames` fotogramas, con
    su luz, su realce, su zoom y sus fundidos de imagen, en `destino`. Así el grafo del segmento no abre todos los originales a la vez: con
    originales grandes (5K HEVC de GoPro) decenas de decodificadores simultáneos agotan la memoria.
    `cola`: los fotogramas de más que se dejan al final para que la siguiente se funda con ella. `previa`: (fichero, fotogramas) de la
    anterior, si esta se funde con ella: su cola va por debajo de los textos y de los fundidos a negro."""
    todos, n_enc = frames + cola, encadenado.fotogramas(c, frames, FPS) if previa else 0
    # el antiparpadeo mira los fotogramas de después: se le dan, y `-frames:v` los corta
    leidos = todos + color.mira_delante(c.get("color"))
    hilos = HILOS_TOMA.get(alto, {})
    v, rampa = velocidad.de(c), c.get("rampa")
    a0, corre = c["entrada_s"], rampa                  # el segundo del original que se ve en cada fotograma, para las zonas que siguen a algo
    etalonaje = color.con_recorrido(c.get("color"), lambda n: a0 + velocidad.recorrido(corre, n / frames) * frames / FPS * v, leidos)
    orden = None
    if rampa and rampa["forma"] in velocidad.ORDENES:           # del revés: se prepara el trozo ya en ese orden y se sigue con él
        orden, antes = destino + ".orden.mp4", min(c["entrada_s"], optica.MARGEN_S * max(v, 1) + optica.PASO_S) if (c.get("optica") or {}).get("estabilizar") else 0
        salida_s = c["entrada_s"] + frames / FPS * v
        velocidad.reordenar(c["ruta"], orden, rampa["forma"], c["entrada_s"], salida_s, antes, (leidos - frames) / FPS * v + optica.MARGEN_S * max(v, 1) + 0.5, None, hilos.get("entrada", 2))
        c, rampa = {**c, "ruta": orden, "entrada_s": antes, "salida_s": antes + salida_s - c["entrada_s"]}, None
    ruta = c["ruta"]
    w, h = dimensiones(ruta)
    fps_origen = _fps(ruta) if v < 1 or rampa else None
    # `ini`: el segundo de lo leído en que empieza la toma
    ritmo_desde = lambda ini: velocidad.filtros_video(v, fps_origen, FPS, (rampa, ini, frames / FPS) if rampa else None)
    ritmo = ritmo_desde(0)
    entrada = [*(["-threads", str(hilos["entrada"])] if hilos else []),
               "-ss", f"{c['entrada_s']:.3f}", "-t", f"{(leidos / FPS + 0.5) * v:.3f}", "-i", ruta]
    o = optica.limpio(c.get("optica") or {})
    trf, desde, borrar = None, 0, []
    revela = revelado.filtros(ruta, c.get("revelado"), "tv")
    enc, encuadra, (mw, mh, ma) = encuadre.limpio(c.get("encuadre")), None, (W, H, alto)
    if encuadre.otro_formato(W / H):
        enc = encuadre.en_formato(enc, w / h, W / H)
    else:
        enc.pop("vertical", None)
    if enc or encuadre.otro_formato(W / H):
        px, k = encuadre.tamano(enc, w / h, W, H, w)
        encuadra, (mw, mh, ma) = (enc, px, k, f"(in-1)/{frames}"), (*px, max(round(H * k), 1))
    if o.get("estabilizar"):
        # el mismo rango que mira la copia de la vista previa (optica.ventana), empezando a un número entero de fotogramas
        a, b = optica.ventana(c["entrada_s"], c["entrada_s"] + frames / FPS * v, v=v)
        desde = math.floor((c["entrada_s"] - a) / v * FPS + 1e-6)
        a = c["entrada_s"] - desde / FPS * v
        ritmo = ritmo_desde(c["entrada_s"] - a)
        entrada = [*entrada[:-6], "-ss", f"{a:.3f}", "-t", f"{b - a + 0.5 * v:.3f}", "-i", ruta]
        trf = _medir_movimiento(entrada, o, w, h, mw, mh, ma, ritmo, revela)
    try:
        ancho = mw if encuadra else W if w / h >= HORIZONTAL_MIN else round(H * w / h)
        zoom, resto = zoom_de(c, frames, cola), sobre_imagen(c, frames, destino + ".ass")
        rec, efectos = c.get("recuadro"), ([zoom] if zoom else []) + ([] if n_enc else resto)
        cad = _cadena_video(0, w, h, leidos, W, H, c.get("corregir_luz"), c.get("realce_cara"), [] if rec else efectos, etalonaje, optica.filtros_lente(o),
                            optica.filtro_mover(o, trf, ancho, FPS) if trf else None, desde, ritmo, revela, encuadra, velocidad.parada(rampa, frames))
        if n_enc:
            entrada = [*entrada, *entrada_cola(previa)]
        if rec:
            mas, encima = _con_recuadro(c, 2 if n_enc else 1, frames, W, H, borrar)
            entrada += mas
            cad = f"{cad.removesuffix('[v0]')}[sin];{encima};[con]{','.join(efectos or ['null'])}[v0]"
        if n_enc:
            cad = con_cola(cad, 0, "1:v", n_enc, resto, encadenado.tipo(c))
        ffmpeg([*entrada,
            "-filter_complex", grafo(cad), "-map", "[v0]", "-an", "-r", str(FPS), *intermedia(alto),
            *(["-threads", str(hilos["salida"])] if hilos else []),
            "-frames:v", str(todos), destino], f"{que}, toma {i + 1} ({c.get('archivo')})")
    finally:
        for f in [*borrar, *([trf] if trf else []), *([orden] if orden else [])]:
            os.unlink(f)


def _con_recuadro(c, k, frames, W, H, borrar):
    """(argumentos de entrada, grafo de [sin] a [con]) del recuadro de la toma `c`, con sus entradas desde la `k`."""
    from . import fotos
    r = c["recuadro"]
    es_foto = r.get("tipo") == "foto"
    w, h = dimensiones(r["ruta"])
    o = fotos.orientacion_exif(r["ruta"]) if es_foto else 1
    if o >= 5:
        w, h = h, w
    queda = None if es_foto or not r.get("duracion_s") else r["duracion_s"] - (r.get("entrada_s") or 0)
    return recuadro.poner("sin", "con", k, r, r["ruta"], w / h, (0, 0, W, H), (0, frames / FPS, queda), borrar, FPS, recuadro.zoom_maximo(c),
                          fotos.ROTACION.get(o, "") if es_foto else None, revela=() if es_foto else revelado.filtros(r["ruta"], r.get("revelado"), "tv"))


def _medir_movimiento(entrada, o, w, h, W, H, alto, ritmo, revela=()):
    """El movimiento de la toma, medido con el mismo encaje y la misma óptica con que se va a mover, a ALTO_MEDIDA como mucho."""
    k = max(alto / optica.ALTO_MEDIDA, 1)
    lado = "increase" if w / h >= HORIZONTAL_MIN else "decrease"
    escala = f"scale={round(W / k)}:{round(H / k)}:force_original_aspect_ratio={lado}:flags=bicubic:out_range=tv"
    trf = optica.medir(entrada, [*ritmo[0], escala, *revela, *ritmo[1], *optica.filtros_lente(o)], tempfile.gettempdir())
    return optica.ampliar(trf, k)


def tandas(frames_tomas, hueco_f=0, maximo=None):
    """Reparte las tomas (sus fotogramas) en tandas de como mucho `maximo` (TANDA_TOMAS) tomas: [[i, ...], ...].
    La última tanda tiene que ser más larga que la transición horneada (el fundido a negro va en ella): si no,
    toma antes tomas de la anterior (hasta `maximo`)."""
    maximo = maximo or TANDA_TOMAS
    n = len(frames_tomas)
    res = [list(range(a, min(a + maximo, n))) for a in range(0, n, maximo)]
    while len(res) > 1 and hueco_f and sum(frames_tomas[i] for i in res[-1]) <= hueco_f and len(res[-1]) < maximo:
        res[-1].insert(0, res[-2].pop())
        if not res[-2]:
            del res[-2]
    if hueco_f and sum(frames_tomas[i] for i in res[-1]) <= hueco_f:
        aviso = (f"Aviso: la última tanda ({sum(frames_tomas[i] for i in res[-1])} fotogramas) no cubre el fundido de "
                 f"{hueco_f}: el fundido a negro de la transición será más corto.")
        print(aviso, file=sys.stderr)
        mensaje(aviso)
    return res


ETIQUETAS_COLOR = "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"


def con_etiquetas_color(partes):
    """Etiqueta el cuadro de [vout] (bt709, rango limitado) al final del grafo: los fragmentos tienen que llevar los
    mismos parámetros para juntarse sin recodificar y las etiquetas que heredan de la fuente (GoPro, JPEG) varían."""
    res = list(partes)
    assert res[-1].endswith("[vout]")
    res[-1] = res[-1][:-len("[vout]")] + f",{ETIQUETAS_COLOR}[vout]"
    return res


def _tanda_video(tanda, frames_tomas, preparar, tomas_dir, k, W, H, alto, que, hueco_f, fin, hecho_f):
    """Una tanda de tomas -> un fragmento de vídeo (sin audio) con la codificación final, con a lo sumo TANDA_TOMAS
    entradas en la orden. `preparar(i, j)` -> (argumentos de entrada, parte del grafo [v{j}], ficheros a borrar):
    para una toma de clips es su intermedia (un decodificador del original por vez); para una foto, la foto.
    `fin`: es la última tanda y lleva la transición horneada."""
    cmd, partes, etiquetas, borrar = [], [], [], []
    frames_tanda = 0
    hilos = HILOS_TANDA.get(alto)
    hilos_salida = ["-threads", str(hilos["salida"])] if hilos else []
    for j, i in enumerate(tanda):
        frames_tanda += frames_tomas[i]
        args, parte, tmp = preparar(i, j)
        borrar += tmp
        cmd += (["-threads", str(hilos["entrada"])] if hilos else []) + args
        partes.append(parte)
        etiquetas.append(f"[v{j}]")
    partes.append("".join(etiquetas) + f"concat=n={len(tanda)}:v=1:a=0,format=yuv420p[vout]")
    if fin:
        partes = _cola_video(partes, frames_tanda, hueco_f)
    partes = con_etiquetas_color(partes)
    salida = os.path.join(tomas_dir, f"tanda{k:03d}.mp4")
    script = _escribir_grafo(partes, tomas_dir)
    try:
        prog = PROGRESO_CODIFICAR
        ffmpeg(cmd + ["-filter_complex_script", script, "-map", "[vout]", "-an", "-r", str(FPS),
                      *salida_video(alto), *hilos_salida, "-frames:v", str(frames_tanda + (hueco_f if fin else 0)),
                      "-map_chapters", "-1", salida], que,
               progreso=(lambda h: prog(hecho_f / FPS + h)) if prog else None)
    finally:
        os.unlink(script)
        for r in borrar:
            if os.path.exists(r):
                os.unlink(r)
    return salida, frames_tanda


def video_por_tandas(frames_tomas, preparar, tomas_dir, W, H, alto, que, hueco_f=0, nombre="Tomas"):
    """El vídeo del segmento por tandas de pocas tomas (TANDA_TOMAS): cada tanda se codifica aparte en un fragmento y
    el fragmento de la última lleva la transición horneada. `nombre`: cómo se llaman las piezas en el registro
    («Tomas», «Fotos»). -> lista de rutas de los fragmentos, en orden."""
    reparto = tandas(frames_tomas, hueco_f, TANDA_TOMAS_10 if bits() == 10 and alto == 2160 else None)
    fragmentos, hecho_f = [], 0
    for k, tanda in enumerate(reparto):
        mensaje(f"{nombre} {tanda[0] + 1}–{tanda[-1] + 1} de {len(frames_tomas)} (tanda {k + 1} de {len(reparto)})")
        ruta, fr = _tanda_video(tanda, frames_tomas, preparar, tomas_dir, k, W, H, alto, que, hueco_f,
                                k == len(reparto) - 1, hecho_f)
        fragmentos.append(ruta)
        hecho_f += fr
    return fragmentos


@contextlib.contextmanager
def directorio_de_trabajo(salida):
    """Una carpeta temporal junto a `salida` para las tomas intermedias y las tandas; se borra al salir."""
    os.makedirs(os.path.dirname(os.path.abspath(salida)), exist_ok=True)
    tomas_dir = tempfile.mkdtemp(prefix=f".tomas_{os.getpid()}_", dir=os.path.dirname(os.path.abspath(salida)))
    try:
        yield tomas_dir
    finally:
        for f in os.listdir(tomas_dir):
            os.unlink(os.path.join(tomas_dir, f))
        os.rmdir(tomas_dir)


def lista_concat(rutas, destino):
    """Escribe la lista del demuxer `concat` (una línea `file` por ruta, con las comillas escapadas)."""
    with open(destino, "w", encoding="utf-8") as f:
        for r in rutas:
            f.write("file '" + os.path.abspath(r).replace("'", "'\\''") + "'\n")


def _tomas_ambiente(edl, inicios, desde):
    """[(i, toma, inicio_s, dur_s)] de las tomas con sonido «ambiente» que tienen pista de audio (sin ella no suena
    nada y no se abre entrada), desde la `desde`-ésima (la apertura, si la hay, lleva su sonido aparte). Inicio y
    duración salen de los fotogramas del vídeo, para que el audio caiga justo bajo su imagen."""
    res = []
    for i in range(desde, len(edl)):
        c = edl[i]
        if elecciones.sonido_de(c) == "ambiente" and tiene_audio(c["ruta"]):
            res.append((i, c, inicios[i] / FPS, (inicios[i + 1] - inicios[i]) / FPS))
    return res


def _sonoridad_ambiente(ruta, inicio_s, dur, filtros=()):
    """Sonoridad del clip de una toma; si es demasiado corta para medirla, la de una ventana de VENTANA_MEDIDA_S
    alrededor, sin salirse del fichero."""
    if dur < VENTANA_MEDIDA_S:
        centro = inicio_s + dur / 2
        inicio_s = max(min(centro - VENTANA_MEDIDA_S / 2, duracion(ruta) - VENTANA_MEDIDA_S), 0.0)
        dur = VENTANA_MEDIDA_S
    return sonoridad_lufs(ruta, inicio_s, dur, filtros)


def _cadena_ambiente(idx, c, inicio_s, dur, etiqueta, origen_s=0.0):
    """[idx:a] -> [etiqueta]: el clip entero (`dur` s desde su entrada) a `nivel_db` bajo la música, con fundidos de
    0,2 s, colocado en `inicio_s` - `origen_s` del audio resultante. Sin ducking de la música. `volumen_db` y los
    fundidos propios de la toma son del sonido «voz»: aquí no cuentan."""
    nivel = c.get("nivel_db")
    nivel = elecciones.NIVEL_DEFECTO_DB if nivel is None else nivel
    lufs = _sonoridad_ambiente(c["ruta"], c["entrada_s"], dur * velocidad.de(c), audio.filtros(c.get("audio")))
    # sin medida (silencio o fichero cortísimo), `nivel_db` como ganancia: nunca suena a su nivel original
    g = nivel if lufs is None else ganancia_db(lufs, OBJETIVO_MUSICA_LUFS + nivel, GANANCIA_AMBIENTE_DB)
    f = min(FUNDIDO_AMBIENTE_S, dur / 2)
    ms = int(round((inicio_s - origen_s) * 1000))
    return (f"[{idx}:a]{correccion_audio(c)}aresample=48000,aformat=channel_layouts=stereo,volume={g:.2f}dB,"
            f"afade=t=in:st=0:d={f:g},afade=t=out:st={dur - f:.3f}:d={f:g},adelay={ms}|{ms}[{etiqueta}]")


def _entrada_ambiente(c, dur):
    return ["-ss", f"{c['entrada_s']:.3f}", "-t", f"{dur * velocidad.de(c):.3f}", "-i", c["ruta"]]


def _mezcla_ambiente(grupo, k, tomas_dir, que):
    """Mezcla en un WAV (solo audio, float) las tomas ambiente de `grupo` y devuelve (ruta, inicio_s del WAV en el
    segmento): el paso final abre ese fichero en vez de una entrada por toma."""
    origen = grupo[0][2]
    cmd, partes, etiquetas = [], [], []
    for j, (i, c, inicio, dur) in enumerate(grupo):
        cmd += _entrada_ambiente(c, dur)
        partes.append(_cadena_ambiente(j, c, inicio, dur, f"a{j}", origen))
        etiquetas.append(f"[a{j}]")
    partes.append("".join(etiquetas) + f"amix=inputs={len(grupo)}:normalize=0:duration=longest[aamb]")
    ruta = os.path.join(tomas_dir, f"ambiente{k:03d}.wav")
    script = _escribir_grafo(partes, tomas_dir)
    try:
        ffmpeg(cmd + ["-filter_complex_script", script, "-map", "[aamb]", "-c:a", "pcm_f32le", ruta],
               f"{que}, sonido ambiente {k + 1}")
    finally:
        os.unlink(script)
    return ruta, origen


def _audio_ambiente(ambientes, primera, cmd, partes, mezcla, tomas_dir, que):
    """Añade el sonido ambiente de las tomas a la orden de audio del segmento (`cmd`, `partes`, `mezcla`, que se
    modifican); `primera` es el índice de la próxima entrada. Hasta TANDA_AMBIENTE tomas se abren directamente; con
    más, por grupos (ver _mezcla_ambiente)."""
    if len(ambientes) <= TANDA_AMBIENTE:
        for k, (i, c, inicio, dur) in enumerate(ambientes):
            cmd += _entrada_ambiente(c, dur)
            partes.append(_cadena_ambiente(primera + k, c, inicio, dur, f"amb{k}"))
            mezcla.append(f"[amb{k}]")
        return
    for k in range(0, len(ambientes), TANDA_AMBIENTE):
        grupo = ambientes[k:k + TANDA_AMBIENTE]
        ruta, origen = _mezcla_ambiente(grupo, k // TANDA_AMBIENTE, tomas_dir, que)
        n = k // TANDA_AMBIENTE
        cmd += ["-i", ruta]
        ms = int(round(origen * 1000))
        partes.append(f"[{primera + n}:a]adelay={ms}|{ms}[amb{n}]")
        mezcla.append(f"[amb{n}]")


def _segmento_clips(seg, edl, tramo, salida, alto, que, W, H, total, n_total, inicios, tomas_dir, total_mus,
                    ap_s=0.0, hueco_f=0):
    # 1. el vídeo, por tandas de pocas tomas, cada una un fragmento con la codificación final
    frames_tomas = [inicios[i + 1] - inicios[i] for i in range(len(edl))]

    cola = colas(edl, frames_tomas)

    def toma(i, j):
        ruta = os.path.join(tomas_dir, f"{i:03d}.mp4")
        previa = (os.path.join(tomas_dir, f"{i - 1:03d}.mp4"), frames_tomas[i - 1]) if i and cola[i - 1] else None
        _toma_intermedia(i, edl[i], frames_tomas[i], W, H, alto, ruta, que, cola[i], previa)
        # la que presta su cola se borra con la que la usa (puede ir en otra tanda)
        return ["-i", ruta], _cadena_video(j, W, H, frames_tomas[i], W, H), ([] if cola[i] else [ruta]) + ([previa[0]] if previa else [])
    fragmentos = video_por_tandas(frames_tomas, toma, tomas_dir, W, H, alto, que, hueco_f)
    lista = os.path.join(tomas_dir, "tandas.txt")
    lista_concat(fragmentos, lista)
    # 2. un paso solo de audio sobre el segmento entero (música, apertura, voces y ducking), con el vídeo copiado
    cmd = ["-f", "concat", "-safe", "0", "-i", lista]
    partes = []
    cmd += entrada_musica(tramo, total_mus, que)
    rangos = rangos_voz(edl)
    off = narracion.tramos(edl, total)
    # el ducking va en tiempo de la canción (que empieza tras la apertura, si la hay)
    bajadas = [(a, b, c.get("duck_db", DUCK_DB)) for a, b, c in rangos]
    if off:
        bajadas = narracion.unir(bajadas + [narracion.rango_duck(x) for x in off])
    partes.append(cadena_musica(1, total_mus, [(a - ap_s, b - ap_s, db) for a, b, db in bajadas],
                                ganancia_musica(tramo, total_mus)))
    mezcla = ["[mus]"]
    extra = 0
    if ap_s:
        ms = int(round(ap_s * 1000))
        partes.append(f"[mus]adelay={ms}|{ms},apad,atrim=duration={total:.3f}[musd]")
        mezcla = ["[musd]"]
        ap = edl[0]
        if tiene_audio(ap["ruta"]):
            # el sonido de la apertura, entero y a la sonoridad de las voces, con fundidos cortos
            extra = 1
            cmd += ["-ss", f"{ap['entrada_s']:.3f}", "-t", f"{ap_s * velocidad.de(ap):.3f}", "-i", ap["ruta"]]
            g = ganancia_db(sonoridad_lufs(ap["ruta"], ap["entrada_s"], ap_s * velocidad.de(ap), audio.filtros(ap.get("audio"))), OBJETIVO_VOZ_LUFS, GANANCIA_VOZ_DB)
            partes.append(f"[2:a]{correccion_audio(ap)}aresample=48000,aformat=channel_layouts=stereo,volume={g:.2f}dB,"
                          f"{_sonido_toma(ap, ap_s, 0.1, (0.4, 0.4))}"
                          f"apad,atrim=duration={total:.3f}[apert]")
            mezcla.append("[apert]")
    for k, (a, b, c) in enumerate(rangos):
        idx = 2 + extra + k
        cmd += ["-ss", f"{c['voz_inicio_s']:.3f}", "-t", f"{(b - a) * velocidad.de(c):.3f}", "-i", c["ruta"]]
        ms = int(round(a * 1000))
        g = ganancia_db(sonoridad_lufs(c["ruta"], c["voz_inicio_s"], (b - a) * velocidad.de(c), audio.filtros(c.get("audio"))), OBJETIVO_VOZ_LUFS, GANANCIA_VOZ_DB)
        partes.append(f"[{idx}:a]{correccion_audio(c)}aresample=48000,aformat=channel_layouts=stereo,volume={g:.2f}dB,"
                      f"{_sonido_toma(c, b - a, 0.05, (0.05, 0.05))}"
                      f"adelay={ms}|{ms}[voz{k}]")
        mezcla.append(f"[voz{k}]")
    # el sonido ambiente de las tomas que lo piden (todo su rango, sin tocar la música)
    narracion.poner(cmd, partes, mezcla, off, 2 + extra + len(rangos))
    _audio_ambiente(_tomas_ambiente(edl, inicios, 1 if ap_s else 0), 2 + extra + len(rangos) + len(off), cmd, partes, mezcla,
                    tomas_dir, que)
    partes.append("".join(mezcla) + f"amix=inputs={len(mezcla)}:normalize=0:duration=first," + limitador(total))
    audio_sobre_video(cmd, partes, salida, n_total, que, hueco_f)


def audio_sobre_video(cmd, partes, salida, frames, que, hueco_f=0):
    """Pone el audio de `partes` ([aout]) sobre el vídeo ya codificado (la entrada 0 de `cmd`), copiándolo: solo
    se codifica el audio. Escribe en un temporal junto a `salida` y lo coloca con os.replace."""
    mensaje("Música y voces del segmento")
    os.makedirs(os.path.dirname(os.path.abspath(salida)), exist_ok=True)
    tmp = temporal_junto(salida)
    total = frames + hueco_f
    script = _escribir_grafo(_cola_audio(partes, frames, hueco_f), os.path.dirname(os.path.abspath(salida)))
    try:
        ffmpeg(cmd + ["-filter_complex_script", script, "-map", "0:v", "-map", "[aout]", "-c:v", "copy", *AUDIO,
                      "-t", f"{total / FPS:.3f}", "-map_chapters", "-1", "-movflags", "+faststart", tmp], que)
        os.replace(tmp, salida)
    finally:
        os.unlink(script)
        if os.path.exists(tmp):
            os.unlink(tmp)
