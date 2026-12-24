"""La voz en off: una grabación (o un audio que ya se tenga) que suena encima del montaje desde un clip o una foto.

El campo `narracion` de un trozo o de una foto es un dict con solo lo que no es lo de siempre:
  archivo       el nombre de un fichero de la carpeta `narraciones/` del proyecto (obligatorio)
  dura_s        cuánto suena (obligatorio; lo pone el motor)
  entrada_s     desde qué segundo de la grabación (0)
  desde_s       cuánto después de empezar el clip (0)
  volumen_db    de −30 a 0 (0), sobre la sonoridad de las voces
  duck_db       cuánto baja la música debajo: −20, −14 (lo normal) o 0
  limpiar       true: quita ruido y golpes y la iguala, como «Voz clara» (no)

Va con su clip: si el clip se mueve, la voz también. Puede seguir sonando sobre los clips siguientes, hasta el final del segmento.
En la vista previa suena una copia ligera (audio/voz-….mp3) que ya lleva la limpieza y la sonoridad del montaje.
"""
import atexit
import hashlib
import math
import os
import re
import shlex
import shutil
import struct
import subprocess
import threading
import time

CARPETA = "narraciones"
DURA_MIN = 0.3
FUNDIDO_S = 0.05
GANANCIA_DB = (-20.0, 28.0)       # más margen que las voces de los clips: el micrófono de un portátil graba muy bajo
DUCKS_DB = (-20, -14, 0)
RANGOS = {"entrada_s": (0.0, 36000.0), "desde_s": (0.0, 3600.0), "dura_s": (DURA_MIN, 3600.0), "volumen_db": (-30.0, 0.0)}
CAMPOS = ("archivo", *RANGOS, "duck_db", "limpiar")
EXTENSIONES = (".wav", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wma", ".webm", ".mp4", ".mov")


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def nombre_valido(n):
    return isinstance(n, str) and 0 < len(n) <= 120 and n == n.strip() and not n.startswith(".") and not re.search(r"[/\\\x00-\x1f]", n)


def invalido(n):
    """Texto del error si la voz en off `n` no vale, o None."""
    if not isinstance(n, dict):
        return "narracion debe ser un objeto"
    raros = sorted(set(map(str, n)) - set(CAMPOS))
    if raros:
        return f"narracion: no existe {', '.join(raros)} (hay {', '.join(CAMPOS)})"
    if not nombre_valido(n.get("archivo")):
        return f"narracion: archivo debe ser el nombre de un audio de la carpeta {CARPETA}/ del proyecto"
    if "dura_s" not in n:
        return "narracion: falta dura_s"
    for k, (a, b) in RANGOS.items():
        if k in n and not (_num(n[k]) and a <= n[k] <= b):
            return f"narracion: {k} debe ser un número entre {a:g} y {b:g}"
    if "duck_db" in n and not (_num(n["duck_db"]) and n["duck_db"] in DUCKS_DB):
        return f"narracion: duck_db debe ser uno de {', '.join(map(str, DUCKS_DB))}"
    if not isinstance(n.get("limpiar", False), bool):
        return "narracion: limpiar debe ser true o false"
    return None


def limpio(n):
    """`n` sin lo que vale lo de siempre."""
    res = {"archivo": n["archivo"], "dura_s": round(float(n["dura_s"]), 3)}
    for k in ("entrada_s", "desde_s", "volumen_db"):
        if round(float(n.get(k) or 0), 3):
            res[k] = round(float(n[k]), 3)
    if n.get("duck_db", -14) != -14:
        res["duck_db"] = int(n["duck_db"])
    if n.get("limpiar"):
        res["limpiar"] = True
    return res


# --- los ficheros -------------------------------------------------------------------------------------------------------

def ruta(d, nombre):
    """La ruta de la grabación `nombre` del proyecto `d`; ValueError si no está."""
    if not nombre_valido(nombre):
        raise ValueError("ese nombre de voz en off no vale")
    r = os.path.join(d, CARPETA, nombre)
    if not os.path.isfile(r):
        raise ValueError(f"no encuentro la voz en off «{nombre}» en {CARPETA}/")
    return r


def duracion(r):
    from . import render
    return render.duracion(r)


def nombre_libre(d, base, ext):
    """`base` + `ext`, con un número detrás si ya hay uno así en narraciones/."""
    k, n = 1, base + ext
    while os.path.lexists(os.path.join(d, CARPETA, n)):
        k += 1
        n = f"{base} {k}{ext}"
    return n


def anadir(d, origen=None, nombre=None, datos=None):
    """Copia en el proyecto un audio (de la ruta `origen`, o los bytes `datos` con su `nombre`) y devuelve cómo se llama aquí."""
    from . import render
    nombre = os.path.basename(origen) if origen else nombre
    base, ext = os.path.splitext(str(nombre or ""))
    if ext.lower() not in EXTENSIONES:
        raise ValueError(f"«{nombre}» no parece un audio (valen {', '.join(EXTENSIONES)})")
    base = re.sub(r"[/\\\x00-\x1f]", " ", base).strip(" .")[:80] or "Voz en off"
    os.makedirs(os.path.join(d, CARPETA), exist_ok=True)
    final = nombre_libre(d, base, ext.lower())
    tmp = os.path.join(d, CARPETA, f".{os.getpid()}-{threading.get_ident()}{ext.lower()}")
    try:
        if origen:
            shutil.copyfile(origen, tmp)
        else:
            with open(tmp, "wb") as f:
                f.write(datos)
        if not render.tiene_audio(tmp):
            raise ValueError(f"«{nombre}» no tiene sonido, o no se puede leer")
        if duracion(tmp) < DURA_MIN:
            raise ValueError(f"«{nombre}» es demasiado corto")
        os.replace(tmp, os.path.join(d, CARPETA, final))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return final


def filtros(r, limpiar):
    """Los filtros que la dejan como se oye en el montaje, en la vista previa y al exportar: su limpieza y la sonoridad de las voces."""
    from . import audio, render
    antes = audio.filtros(audio.PRESETS["voz"]["audio"]) if limpiar else []
    g = render.ganancia_db(render.sonoridad_lufs(r, 0, duracion(r), antes), render.OBJETIVO_VOZ_LUFS, GANANCIA_DB)
    return [*antes, "aresample=48000", "aformat=channel_layouts=stereo", f"volume={g:.2f}dB"]


_CERROJO = threading.Lock()


def copia(d, n):
    """La copia que suena en la vista previa, hecha si falta: su ruta en el proyecto («audio/voz-….mp3»)."""
    r = ruta(d, n["archivo"])
    st = os.stat(r)
    clave = hashlib.sha256(repr((n["archivo"], st.st_size, st.st_mtime_ns, bool(n.get("limpiar")), 1)).encode()).hexdigest()[:16]
    rel = f"audio/voz-{clave}.mp3"
    destino = os.path.join(d, rel)
    with _CERROJO:
        if not os.path.isfile(destino):
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            tmp = f"{destino}.{os.getpid()}.tmp"
            p = subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", "-i", r, "-vn", "-af",
                                ",".join([*filtros(r, n.get("limpiar")), "alimiter=limit=0.95:level=0"]), "-c:a", "libmp3lame", "-b:a", "160k", "-f", "mp3", tmp],
                               capture_output=True, text=True, stdin=subprocess.DEVNULL)
            if p.returncode:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise ValueError(f"no se puede preparar la voz en off «{n['archivo']}»: {p.stderr.strip()[-200:]}")
            os.replace(tmp, destino)
    return rel


# --- en el montaje --------------------------------------------------------------------------------------------------------

def tramos(edl, total):
    """[(a, b, narracion)] en s del segmento, de los clips o fotos que llevan voz en off; se cortan al acabar el segmento."""
    res = []
    for c in edl:
        n = c.get("narracion")
        if n:
            a = c["t_segmento_s"] + n.get("desde_s", 0)
            b = min(a + n["dura_s"], total)
            if b - a >= DURA_MIN:
                res.append((a, b, n))
    return res


def unir(rangos):
    """Los rangos (a, b, db) en los que baja la música, sin solaparse: donde hablan dos a la vez baja una sola vez, lo que más pida."""
    res = []
    for a, b, db in sorted(rangos):
        if res and a < res[-1][1]:
            x, y, z = res[-1]
            res[-1] = (x, max(y, b), min(z, db))
        else:
            res.append((a, b, db))
    return res


def rango_duck(t):
    a, b, n = t
    return a, b, n.get("duck_db", -14)


def poner(cmd, partes, mezcla, voces, primera):
    """Añade las voces en off `voces` (ver tramos) a la orden de audio del segmento; `primera`: el índice de la próxima entrada."""
    from . import render
    for k, (a, b, n) in enumerate(voces):
        cmd += ["-ss", f"{n.get('entrada_s', 0):.3f}", "-t", f"{b - a:.3f}", "-i", n["ruta"]]
        ms = int(round(a * 1000))
        partes.append(f"[{primera + k}:a]{','.join(filtros(n['ruta'], n.get('limpiar')))},"
                      f"{render._sonido_toma(n, b - a, FUNDIDO_S, (FUNDIDO_S, FUNDIDO_S))}adelay={ms}|{ms}[off{k}]")
        mezcla.append(f"[off{k}]")


# --- grabar ---------------------------------------------------------------------------------------------------------------

MAX_GRABACION_S = 900
MUESTRAS = 48000
CABECERA = 44                 # bytes de la cabecera del WAV que escribe ffmpeg con +bitexact
_GRABANDO = {}                # la grabación en marcha del proceso: {d, tmp, p}
_CERROJO_GRABAR = threading.Lock()


def _micro():
    """Los argumentos de ffmpeg que abren el micrófono: el que tenga elegido el sistema. MONTADOR_MICRO pone otros (para las pruebas)."""
    if os.environ.get("MONTADOR_MICRO"):
        return shlex.split(os.environ["MONTADOR_MICRO"])
    return ["-f", "pulse", "-fragment_size", "4800", "-i", "default"]


def _grabado_s(tmp):
    try:
        return max(os.path.getsize(tmp) - CABECERA, 0) / (2 * MUESTRAS)
    except OSError:
        return 0.0


def _parar_proceso(g):
    p = g["p"]
    if p.poll() is None:
        try:
            p.stdin.write(b"q")
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def empezar(d, espera_s=5.0):
    """Empieza a grabar el micrófono. Vuelve cuando ya está entrando sonido, con lo grabado hasta ese momento: {grabado_s}."""
    with _CERROJO_GRABAR:
        if _GRABANDO:
            _parar_proceso(_GRABANDO)                     # una que se quedó a medias (la página se recargó)
            _borrar(_GRABANDO["tmp"])
            _GRABANDO.clear()
        os.makedirs(os.path.join(d, CARPETA), exist_ok=True)
        tmp = os.path.join(d, CARPETA, f".grabando-{os.getpid()}.wav")
        _borrar(tmp)
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", *_micro(), "-t", str(MAX_GRABACION_S), "-ac", "1", "-ar", str(MUESTRAS), "-c:a", "pcm_s16le",
                              "-flush_packets", "1", "-fflags", "+bitexact", "-flags:a", "+bitexact", tmp],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        g = {"d": d, "tmp": tmp, "p": p}
        fin = time.monotonic() + espera_s
        while time.monotonic() < fin and p.poll() is None and not _grabado_s(tmp):
            time.sleep(0.01)
        if p.poll() is not None or not _grabado_s(tmp):
            _parar_proceso(g)
            _borrar(tmp)
            detalle = (p.stderr.read() or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
            raise ValueError("no se puede grabar: no llega sonido del micrófono" + (f" ({detalle[0][:160]})" if detalle else ""))
        _GRABANDO.update(g)
        return {"grabado_s": round(_grabado_s(tmp), 3)}


def _borrar(r):
    if os.path.exists(r):
        os.unlink(r)


def nivel():
    """Cómo va la grabación: {grabado_s, pico}, con el pico (0 a 1) de la última décima de segundo; None si no se está grabando."""
    if not _GRABANDO or _GRABANDO["p"].poll() is not None:
        return None
    tmp = _GRABANDO["tmp"]
    s = _grabado_s(tmp)
    with open(tmp, "rb") as f:
        n = min(int(s * MUESTRAS), MUESTRAS // 10)
        f.seek(CABECERA + (int(s * MUESTRAS) - n) * 2)
        x = f.read(n * 2)
    m = struct.unpack(f"<{len(x) // 2}h", x[:len(x) // 2 * 2])
    return {"grabado_s": round(s, 3), "pico": round(max(map(abs, m), default=0) / 32768, 4)}


def parar(d, guardar=True):
    """Acaba la grabación. Con `guardar`, la deja en narraciones/ y devuelve {archivo, dura_s, floja}; si no, la tira."""
    from . import render
    with _CERROJO_GRABAR:
        if not _GRABANDO:
            raise ValueError("no se está grabando nada")
        g = dict(_GRABANDO)
        _GRABANDO.clear()
        _parar_proceso(g)
        try:
            if not guardar:
                return {}
            if g["d"] != d:
                raise ValueError("esa grabación era de otro proyecto")
            dura = _grabado_s(g["tmp"])
            if dura < DURA_MIN:
                raise ValueError("la grabación es demasiado corta")
            lufs = render.sonoridad_lufs(g["tmp"], 0, dura)
            nombre = nombre_libre(d, "Voz en off", ".wav")
            os.replace(g["tmp"], os.path.join(d, CARPETA, nombre))
            return {"archivo": nombre, "dura_s": round(dura, 3), "floja": lufs is None or lufs < -55}
        finally:
            _borrar(g["tmp"])


@atexit.register
def _al_salir():
    if _GRABANDO:
        _parar_proceso(_GRABANDO)
        _borrar(_GRABANDO["tmp"])
