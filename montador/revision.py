"""Revisión de los ficheros del proyecto y cerrojo entre procesos.

`rev_de(d, ficheros)`: sha256 corto (12 hex) del contenido de esos ficheros (rutas relativas a `d`). Se calcula solo al
leer o al guardar (son JSON pequeños), nunca por fotograma. Una página que lee con `rev` y guarda con `rev_base` sabe si
alguien (Claude, la terminal, otra ventana) cambió los ficheros entre una cosa y otra.

`cerrojo_proyecto(d)`: `fcntl.flock` exclusivo sobre `<d>/estudio/.cerrojo` para el leer-modificar-escribir. Es
reentrante dentro del mismo hilo (contador): `Api` llama a `edicion` y `edicion` crea su propia `Api`, y todas piden el
mismo cerrojo sin bloquearse. Entre hilos y entre procesos sí se excluyen (cada `flock` es de su propio descriptor).
El `.cerrojo` no es un `.json` ni está en ningún lote ni en ninguna huella."""
import contextlib
import fcntl
import functools
import hashlib
import os
import threading

NOMBRE_CERROJO = ".cerrojo"
DIR_ESTUDIO = "estudio"
LARGO_REV = 12

_hilo = threading.local()


def _huella_fichero(d, rel):
    h = hashlib.sha256(rel.encode("utf-8") + b"\0")
    try:
        with open(os.path.join(d, rel), "rb") as f:
            datos = f.read()
    except OSError:
        h.update(b"-\0")
    else:
        h.update(b"+" + str(len(datos)).encode() + b"\0" + datos)
    return h.digest()


def rev_de(d, ficheros, huellas=None):
    """sha256 corto del contenido de `ficheros` (relativos a `d`, en ese orden). Un fichero que no existe cuenta como
    «ausente»: crearlo o borrarlo cambia la revisión. `huellas` ({rel: huella}) deja a quien pide varias revs sobre los
    mismos ficheros leerlos y hashearlos una sola vez."""
    h = hashlib.sha256()
    for rel in ficheros:
        if huellas is None:
            h.update(_huella_fichero(d, rel))
        else:
            if rel not in huellas:
                huellas[rel] = _huella_fichero(d, rel)
            h.update(huellas[rel])
    return h.hexdigest()[:LARGO_REV]


def _abrir(d):
    """Descriptor de estudio/.cerrojo, o None si no se puede (proyecto de solo lectura: se sigue sin cerrojo de fichero)."""
    try:
        os.makedirs(os.path.join(d, DIR_ESTUDIO), exist_ok=True)
        return os.open(os.path.join(d, DIR_ESTUDIO, NOMBRE_CERROJO), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return None


@contextlib.contextmanager
def cerrojo_proyecto(d):
    """Exclusión del proyecto `d` entre hilos y procesos; reentrante en el mismo hilo."""
    activos = _hilo.__dict__.setdefault("activos", {})
    fd = _abrir(d)
    if fd is None:
        yield
        return
    try:
        st = os.fstat(fd)
        clave = (st.st_dev, st.st_ino)          # el mismo fichero aunque se llegue por rutas distintas
        if clave in activos:                    # reentrada: ya lo tenemos en este hilo
            os.close(fd)
            fd = None
            activos[clave] += 1
        else:
            fcntl.flock(fd, fcntl.LOCK_EX)
            activos[clave] = 1
    except BaseException:
        if fd is not None:
            os.close(fd)
        raise
    try:
        yield
    finally:
        activos[clave] -= 1
        if activos[clave] == 0:
            del activos[clave]
        if fd is not None:
            os.close(fd)                        # cerrar el descriptor suelta el flock


def con_cerrojo(fn):
    """Decorador para funciones `fn(d, ...)` que leen, cambian y escriben ficheros del proyecto `d`."""
    @functools.wraps(fn)
    def envuelta(d, *a, **k):
        with cerrojo_proyecto(d):
            return fn(d, *a, **k)
    return envuelta
