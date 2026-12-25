"""Versiones del montaje: copias con nombre de lo que se ha decidido (los trozos, las fotos y la música de cada segmento, los segmentos,
los títulos y la transición entre ellos), para probar otra cosa y poder volver.

Cada una es un fichero en `versiones/<id>.json` del proyecto: {nombre, creada, resumen, estudio: {fichero: contenido}, proyecto: {campo: valor}}.
No guarda ni vídeos ni lo que es del material (el catálogo, su revelado, la transcripción), que vale para todas. Volver a una es un lote más:
se deshace con «deshacer». Si lo que hay no está en ninguna versión, antes se guarda solo.
"""
import json
import os
import re
import secrets
import tempfile
import time

from . import edicion, elecciones, proyecto
from .revision import con_cerrojo

DIR = "versiones"
DEL_PROYECTO = ("segmentos", "transicion", "titulo_inicial", "rotulo_final", "subtitulos", "mezcla", "bandas", "color")     # lo de proyecto.json que es del montaje
MAX_NOMBRE = 80
SOLA = "Antes de volver a «{}»"


class ErrorVersion(edicion.ErrorEdicion):
    pass


def _nombre(n):
    n = " ".join(n.split()) if isinstance(n, str) else ""
    if not n or len(n) > MAX_NOMBRE:
        raise ErrorVersion(f"la versión necesita un nombre de como mucho {MAX_NOMBRE} letras")
    return n


def _ruta(d, id_):
    if not isinstance(id_, str) or not re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{4}", id_):
        raise ErrorVersion(f"no existe la versión {id_!r}")
    return os.path.join(d, DIR, id_ + ".json")


def _contenido(d):
    """Lo que hay ahora: {"estudio": {fichero: contenido}, "proyecto": {campo: valor}}."""
    carpeta, estudio = os.path.join(d, elecciones.DIR_ESTUDIO), {}
    for n in sorted(os.listdir(carpeta)) if os.path.isdir(carpeta) else ():
        if n.endswith(".json") and not n.startswith("."):
            with open(os.path.join(carpeta, n), encoding="utf-8") as f:
                estudio[n] = json.load(f)
    p = proyecto.cargar(d)
    return {"estudio": estudio, "proyecto": {k: p[k] for k in DEL_PROYECTO if k in p}}


def _leer(d, id_):
    try:
        with open(_ruta(d, id_), encoding="utf-8") as f:
            v = json.load(f)
    except FileNotFoundError:
        raise ErrorVersion(f"no existe la versión {id_!r}") from None
    except (OSError, ValueError):
        v = None
    if not (isinstance(v, dict) and isinstance(v.get("nombre"), str) and isinstance(v.get("estudio"), dict) and isinstance(v.get("proyecto"), dict)
            and all(re.fullmatch(r"[^/\\.][^/\\]*\.json", n) for n in v["estudio"])):
        raise ErrorVersion(f"la versión {id_} está estropeada")
    return v


def _escribir(d, id_, v):
    ruta = _ruta(d, id_)
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".version.", suffix=".tmp", dir=os.path.dirname(ruta))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(v, f, ensure_ascii=False)
        os.replace(tmp, ruta)
    except BaseException:
        os.unlink(tmp)
        raise


def _resumen(d):
    """Cuánto dura y cuántos clips y fotos lleva, para distinguirlas en la lista."""
    estado, linea = edicion.Api(d).llamar("linea", {})
    if estado != 200:
        return {}
    ss = linea.get("segmentos", ())
    return {"duracion_s": linea.get("duracion_s"), "clips": sum(len(s.get("tomas") or ()) for s in ss), "fotos": sum(len(s.get("fotos") or ()) for s in ss)}


def lista(d):
    """[{id, nombre, creada, resumen, actual}], de la más nueva a la más vieja; `actual`: el montaje está como en ella. Las que no se
    puedan leer se saltan."""
    carpeta, ahora, res = os.path.join(d, DIR), _contenido(d), []
    for n in sorted(os.listdir(carpeta), reverse=True) if os.path.isdir(carpeta) else ():
        try:
            v = _leer(d, n.removesuffix(".json"))
        except ErrorVersion:
            continue
        res.append({"id": n[:-5], "nombre": v["nombre"], "creada": v.get("creada"), "resumen": v.get("resumen") or {},
                    "actual": {k: v[k] for k in ahora} == ahora})
    return res


@con_cerrojo
def guardar(d, nombre):
    """Guarda lo que hay ahora con ese nombre. -> su id."""
    id_ = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    _escribir(d, id_, {"nombre": _nombre(nombre), "creada": time.strftime("%Y-%m-%dT%H:%M:%S"), "resumen": _resumen(d), **_contenido(d)})
    return id_


@con_cerrojo
def renombrar(d, id_, nombre):
    _escribir(d, id_, {**_leer(d, id_), "nombre": _nombre(nombre)})


@con_cerrojo
def borrar(d, id_):
    _leer(d, id_)
    os.unlink(_ruta(d, id_))


@con_cerrojo
def volver(d, id_):
    """Deja el montaje como en la versión, en un solo lote. -> {"lote", "guardada": el id de la que se ha guardado sola, o None}."""
    v, ahora = _leer(d, id_), _contenido(d)
    if {k: v[k] for k in ahora} == ahora:
        return {"lote": None, "guardada": None}
    guardada = None if any(x["actual"] for x in lista(d)) else guardar(d, SOLA.format(v["nombre"])[:MAX_NOMBRE])
    nombres = sorted({*ahora["estudio"], *v["estudio"]})
    lote = edicion.lote_actual()

    def hacer():
        for n in nombres:
            ruta = os.path.join(d, elecciones.DIR_ESTUDIO, n)
            if n in v["estudio"]:
                if v["estudio"][n] != ahora["estudio"].get(n):
                    os.makedirs(os.path.dirname(ruta), exist_ok=True)
                    edicion._escribir_atomico(ruta, (json.dumps(v["estudio"][n], ensure_ascii=False, indent=2) + "\n").encode())
            else:
                os.unlink(ruta)
        p = {k: x for k, x in proyecto.cargar(d).items() if k not in DEL_PROYECTO}
        proyecto.guardar(d, {**p, **v["proyecto"]})
    edicion.con_lote(d, [os.path.join(elecciones.DIR_ESTUDIO, n) for n in nombres] + ["proyecto.json"], hacer, lote=lote)
    return {"lote": lote, "guardada": guardada}
