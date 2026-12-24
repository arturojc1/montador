"""Lo que vale para todos los proyectos: las LUT que se han añadido alguna vez y los aspectos de color guardados con nombre.

Está en `~/.local/share/montador` (o bajo `$XDG_DATA_HOME`, o donde diga `$MONTADOR_BIBLIOTECA`):
  luts/<nombre>.cube     las LUT
  aspectos.json          {nombre: corrección de color, como `color` en un trozo}

Un proyecto no depende de ella: al usar una LUT de aquí se copia a su carpeta `luts/`, y un aspecto se escribe entero en el clip.
"""
import contextlib
import fcntl
import json
import os
import tempfile

MAX_ASPECTOS = 200


def carpeta():
    if fija := os.environ.get("MONTADOR_BIBLIOTECA"):
        return fija
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "montador")


def carpeta_luts():
    return os.path.join(carpeta(), "luts")


def _ruta():
    return os.path.join(carpeta(), "aspectos.json")


@contextlib.contextmanager
def _cerrojo():
    os.makedirs(carpeta(), exist_ok=True)
    with open(os.path.join(carpeta(), ".cerrojo"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def aspectos():
    """{nombre: corrección}, en orden. Lo que no se entienda se salta: un fichero estropeado no puede impedir trabajar."""
    from . import color
    try:
        with open(_ruta(), encoding="utf-8") as f:
            datos = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(datos, dict):
        return {}
    return {n: datos[n] for n in sorted(datos, key=str.casefold) if color.nombre_lut_valido(n) and isinstance(datos[n], dict) and not color.invalido(datos[n])}


def _escribir(datos):
    fd, tmp = tempfile.mkstemp(dir=carpeta(), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=1)
        os.replace(tmp, _ruta())
    except BaseException:
        os.unlink(tmp)
        raise


def _leer_para_cambiar():
    """Los aspectos tal como están en el fichero. ValueError si existe y no se puede leer: guardar encima perdería los demás."""
    try:
        with open(_ruta(), encoding="utf-8") as f:
            datos = json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError:
        datos = None
    if not isinstance(datos, dict):
        raise ValueError(f"el fichero de aspectos está estropeado: {_ruta()}")
    return datos


def guardar_aspecto(d, nombre, c, sustituir=False):
    """Guarda la corrección `c` de un clip del proyecto `d` con ese nombre. Lo que es de ese clip y de ningún otro (por dónde se mueve una
    zona) no va. FileExistsError si ya hay uno que se llama así y no se dijo `sustituir`."""
    from . import color
    nombre = nombre.strip() if isinstance(nombre, str) else nombre
    if not color.nombre_lut_valido(nombre):
        raise ValueError("el nombre no vale: hasta 80 letras, sin barras y sin empezar por un punto")
    if error := color.invalido(c):
        raise ValueError(error)
    c = color.limpio(c)
    if c.get("zonas"):
        c = {**c, "zonas": [{k: v for k, v in z.items() if k != "sigue"} for z in c["zonas"]]}
    if not c:
        raise ValueError("ese clip no tiene ninguna corrección de color que guardar")
    if c.get("lut"):
        c["lut"] = color.llevar_a_la_biblioteca(d, c["lut"])
    with _cerrojo():
        datos = _leer_para_cambiar()
        if nombre in datos and not sustituir:
            raise FileExistsError(f"ya hay un aspecto que se llama «{nombre}»")
        if nombre not in datos and len(datos) >= MAX_ASPECTOS:
            raise ValueError(f"no caben más de {MAX_ASPECTOS} aspectos")
        _escribir({**datos, nombre: c})
    return nombre


def quitar_aspecto(nombre):
    """Lo quita de la biblioteca. Los clips que lo llevan se quedan como están."""
    with _cerrojo():
        datos = _leer_para_cambiar()
        if nombre not in datos:
            raise ValueError(f"no hay ningún aspecto que se llame «{nombre}»")
        _escribir({k: v for k, v in datos.items() if k != nombre})
