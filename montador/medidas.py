"""Medidas que cuestan un ffmpeg o un ffprobe y no cambian mientras no cambie el fichero (la sonoridad de un trozo, las proporciones de
una foto), guardadas de una sesión a otra: sin esto, abrir un proyecto volvía a medir la música entera.

Están en `~/.cache/montador/medidas.json` (o bajo `$XDG_CACHE_HOME`; con `$MONTADOR_BIBLIOTECA`, en su carpeta). Se puede borrar.
"""
import contextlib
import fcntl
import hashlib
import json
import os
import tempfile
import threading

MAX = 4000
_CERROJO = threading.Lock()
_LEIDAS = {}                 # ruta del fichero -> {clave: valor}


def _ruta():
    if fija := os.environ.get("MONTADOR_BIBLIOTECA"):
        return os.path.join(fija, "medidas.json")
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "montador", "medidas.json")


def _leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _guardar(ruta, clave, valor):
    """Añade una medida a lo que haya en el fichero (otro proceso puede haber escrito las suyas). Si no se puede, se vuelve a medir otro día."""
    with contextlib.suppress(OSError):
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta + ".cerrojo", "w") as c:
            fcntl.flock(c, fcntl.LOCK_EX)
            d = _leer(ruta)
            d.pop(clave, None)
            d[clave] = valor
            for vieja in list(d)[:max(len(d) - MAX, 0)]:
                del d[vieja]
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(ruta), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(d, f)
                os.replace(tmp, ruta)
            except BaseException:
                os.unlink(tmp)
                raise
            _LEIDAS[ruta] = d


def recordar(que, fichero, medir):
    """Lo que da `medir()`, guardado para `que` (algo que pase a JSON) y ese fichero tal como está ahora. Un None no se guarda."""
    st = os.stat(fichero)
    clave = hashlib.sha256(json.dumps([que, os.path.abspath(fichero), st.st_size, st.st_mtime_ns]).encode()).hexdigest()[:24]
    ruta = _ruta()
    with _CERROJO:
        if ruta not in _LEIDAS:
            _LEIDAS[ruta] = _leer(ruta)
        if clave in _LEIDAS[ruta]:
            return _LEIDAS[ruta][clave]
    valor = medir()
    if valor is not None:
        with _CERROJO:
            _guardar(ruta, clave, valor)
    return valor
