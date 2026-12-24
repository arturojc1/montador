"""Proyecto de montaje (<carpeta>/montaje/proyecto.json) y versiones de las salidas en Montajes/.

Los originales nunca se tocan: el proyecto solo guarda sus rutas absolutas.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile

MONTAJES = "/home/arturojc/Vídeos/Montajes"
# Si está definida, sustituye a MONTAJES (la usa la prueba de extremo a extremo, que lanza la CLI en otro proceso).
ENTORNO_MONTAJES = "MONTADOR_MONTAJES"
RAIZ_CAJA = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GITIGNORE = """# Generados: se rehacen desde los originales
proxies/
hojas/
previas/
audio/
vistas/
.cache/
"""


def _por_defecto(titulo, carpetas, carpetas_musica):
    return {
        "titulo": titulo,
        "carpetas": list(carpetas),
        "carpetas_musica": list(carpetas_musica),
        "idioma": "es",
        "corte_dia": "06:00",
        "desfases": {},
        "transicion": {"tipo": "fundido", "dur_s": 0.5},
        "titulo_inicial": "",
        "rotulo_final": "",
        "segmentos": [],
    }


def _validar_titulo(titulo):
    if not titulo or not titulo.strip() or "/" in titulo or titulo in (".", "..") or "\0" in titulo:
        raise ValueError(f"título no válido para un nombre de fichero: {titulo!r}")


def _carpetas_absolutas(carpetas):
    res = []
    for c in carpetas:
        a = os.path.abspath(os.path.expanduser(c))
        if not os.path.isdir(a):
            raise FileNotFoundError(f"no existe la carpeta {a}")
        res.append(a)
    return res


def _git(d, *args):
    subprocess.run(["git", "-C", d, *args], check=True, capture_output=True, text=True)


def _identidad_git():
    """user.name y user.email de la configuración local de la caja (para que se pueda hacer commit)."""
    res = {}
    for clave in ("user.name", "user.email"):
        r = subprocess.run(["git", "-C", RAIZ_CAJA, "config", clave], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            res[clave] = r.stdout.strip()
    return res


def nuevo(titulo, carpetas, destino=None, carpetas_musica=()):
    """Crea <destino o carpetas[0]>/montaje/ con proyecto.json, .gitignore y git init. Devuelve la ruta.
    Falla (FileExistsError) si ya hay un proyecto.json. Solo crea montaje/: no toca nada más.
    git se prepara antes de escribir nada más: si falla (RuntimeError), se deshace lo creado para que se pueda
    volver a intentar."""
    _validar_titulo(titulo)
    if not carpetas:
        raise ValueError("hace falta al menos una carpeta de material")
    carpetas = _carpetas_absolutas(carpetas)
    musica = _carpetas_absolutas(carpetas_musica or [])
    base = os.path.abspath(os.path.expanduser(destino)) if destino else carpetas[0]
    d = os.path.join(base, "montaje")
    ruta = os.path.join(d, "proyecto.json")
    if os.path.exists(ruta):
        raise FileExistsError(f"ya existe un proyecto en {d}: no lo piso")
    habia_d = os.path.isdir(d)
    os.makedirs(d, exist_ok=True)
    git_dir = os.path.join(d, ".git")
    if not os.path.isdir(git_dir):
        try:
            _git(d, "init", "-q")
            for clave, valor in _identidad_git().items():
                _git(d, "config", clave, valor)
        except (subprocess.CalledProcessError, OSError) as e:
            # nada a medias: sin proyecto.json ni .git, para que un nuevo intento no choque con «ya existe»
            if habia_d:
                shutil.rmtree(git_dir, ignore_errors=True)
            else:
                shutil.rmtree(d, ignore_errors=True)
            detalle = ""
            if isinstance(e, subprocess.CalledProcessError):
                detalle = ((e.stderr or "").strip().splitlines() or [f"código {e.returncode}"])[-1]
            else:
                detalle = str(e)
            raise RuntimeError(f"no se ha podido preparar git en {d} ({detalle}); no se ha creado el "
                               "proyecto: arregla git y vuelve a intentarlo") from e
    for sub in ("estudio", "edl"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    gi = os.path.join(d, ".gitignore")
    if not os.path.exists(gi):
        with open(gi, "w", encoding="utf-8") as f:
            f.write(GITIGNORE)
    # Exclusivo: si otro proceso lo ha creado mientras tanto, falla.
    with open(ruta, "x", encoding="utf-8") as f:
        json.dump(_por_defecto(titulo, carpetas, musica), f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    return d


def cargar(d):
    with open(os.path.join(d, "proyecto.json"), encoding="utf-8") as f:
        return json.load(f)


def guardar(d, p):
    """Escribe proyecto.json de forma atómica (temporal en la misma carpeta + os.replace)."""
    fd, tmp = tempfile.mkstemp(prefix=".proyecto.", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, os.path.join(d, "proyecto.json"))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def carpeta_montajes():
    """La carpeta de Montajes: $MONTADOR_MONTAJES si está definida y no vacía; si no, MONTAJES."""
    return os.environ.get(ENTORNO_MONTAJES) or MONTAJES


def _carpeta_salida(titulo, salida_dir):
    _validar_titulo(titulo)
    return os.path.join(carpeta_montajes() if salida_dir is None else salida_dir, titulo)


def _re_version(titulo):
    return re.compile(r"^" + re.escape(titulo) +
                      r" v(\d+)(?: \((?:previsualización 540p|móvil|1080p)\)| – [^/]*)?\.(?:mp4|m4a|mlt|txt|srt|jpg)$")


def siguiente_version(salida_dir, titulo):
    """Una más que la mayor «<titulo> vN» (final, previa, móvil o .mlt) en <salida_dir>/<titulo>/; 1 si no hay.
    `salida_dir` es la carpeta de Montajes (None: carpeta_montajes())."""
    carpeta = _carpeta_salida(titulo, salida_dir)
    rx = _re_version(titulo)
    nombres = os.listdir(carpeta) if os.path.isdir(carpeta) else []
    return max((int(m.group(1)) for n in nombres if (m := rx.match(n))), default=0) + 1


def rutas_salida(titulo, version, salida_dir=None, sufijo="", extras=None, ext="mp4"):
    """Rutas de las salidas de la versión: <salida_dir>/<titulo>/«<titulo> vN<sufijo>…». Nunca «(anterior)».
    `salida_dir` es la carpeta de Montajes (None: carpeta_montajes()). `final` siempre está; de los `extras`
    (copia1080, previa, movil, mlt, capitulos, subtitulos, miniaturas) solo los pedidos; None: previa, movil y mlt (lo de hoy).
    `miniaturas` es una lista de 4 rutas. `ext`: la extensión de la final (m4a si es solo el sonido)."""
    base = os.path.join(_carpeta_salida(titulo, salida_dir), f"{titulo} v{int(version)}{sufijo}")
    todas = {
        "final": f"{base}.{ext}",
        "copia1080": f"{base} (1080p).mp4",
        "previa": f"{base} (previsualización 540p).mp4",
        "movil": f"{base} (móvil).mp4",
        "mlt": f"{base}.mlt",
        "capitulos": f"{base} – capítulos.txt",
        "subtitulos": f"{base}.srt",
        "miniaturas": [f"{base} – miniatura {k}.jpg" for k in range(1, 5)],
    }
    pedidos = ("previa", "movil", "mlt") if extras is None else tuple(extras)
    return {k: v for k, v in todas.items() if k == "final" or k in pedidos}


def comprobar_libres(rutas):
    """FileExistsError si alguna de las rutas ya existe: las versiones no se sobrescriben."""
    ocupadas = [r for r in rutas if os.path.exists(r)]
    if ocupadas:
        raise FileExistsError("ya existe y no lo sobrescribo: " + ", ".join(ocupadas))


def mover_sin_pisar(origen, destino):
    """Mueve `origen` a `destino` de forma exclusiva (os.link + unlink). Si `destino` ya existe:
    FileExistsError y `origen` se queda donde está."""
    try:
        os.link(origen, destino)
    except FileExistsError:
        raise FileExistsError(f"{destino} ya existe: no lo piso; el resultado se queda en {origen}") from None
    os.unlink(origen)
