"""Núcleo de edición por referencias: cambia los trozos de estudio/<sid>.json (ajustar, voz, estado, orden, ancla,
comentario) sin pasar por el estudio, con las mismas validaciones (todo se guarda por `Api.llamar("guardar")`), y
agrupa lo escrito en lotes que `deshacer` revierte.

Una ref señala un trozo: `<sid>/<archivo>@<entrada_s con 1 decimal>` (`archivo` puede llevar «/»: el sid es lo anterior
a la primera «/» y la entrada lo posterior a la última «@»). Se resuelve al trozo del mismo archivo con la entrada más
cercana, a menos de TOLERANCIA_S; si caben dos, es ambigua.

Cada edición devuelve {"lote", "cambios": [{"ref_antes", "ref", "campos": {campo: {"antes", "despues"}}}], "avisos"}.
Si algo no vale, ErrorEdicion (con `errores`) y no se escribe nada. Lo que cambia la entrada de un trozo, o lo descarta,
reescribe en el mismo guardado los `tras` de los demás que apuntaban a él.

Lotes: las escrituras con el mismo id de lote (`$MONTADOR_LOTE`, o uno nuevo por llamada) comparten una copia de los
ficheros tal como estaban antes de la primera, en .cache/deshacer/<lote>/ (con lote.json: hash de antes y de después
de cada fichero). `deshacer` los devuelve a ese estado (y deja el lote marcado como «deshecho», con el estado que pisó en
rehacer/, para `rehacer`; cualquier edición nueva vacía esa pila); si alguien los tocó después, avisa (y con `forzar` los pisa).
Se guardan los MAX_LOTES últimos.
"""
import contextlib
import collections
import contextvars
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import tempfile
import time

from . import catalogo as cat
from . import a_medida, musica as mod_musica, volumen as mod_volumen
from . import aislar as mod_aislar, audio as mod_audio, color as mod_color, corregidos, elecciones, encadenado as mod_encadenado, encuadre as mod_encuadre, marcadores as mod_marcadores, mezcla as mod_mezcla, narracion as mod_narracion, optica as mod_optica, recuadro as mod_recuadro, silencios, titulos as mod_titulos, velocidad as mod_velocidad, propuesta, proyecto, voces
from .api import Api, ErrorApi
from .revision import con_cerrojo

TOLERANCIA_S = 0.6       # s: lo que puede errar la entrada de una ref (llevan 1 decimal); más lejos no es esa ref
EXACTA_S = 0.05          # s: desempate: si un solo trozo está a menos de esto de la ref, gana aunque otros estén
                         # dentro de TOLERANCIA_S; si no, con varios dentro de la tolerancia la ref es ambigua
MAX_LOTES = 200          # con el autoguardado cada cambio es un lote (~10 KB cada uno, ≤ 150 KB por fichero)
DIR_DESHACER = os.path.join(".cache", "deshacer")
LOTE_JSON = "lote.json"
ANCLAJES = ("inicio", "centro", "fin")


FOTO_FINAL_S = 12.0           # lo que suele durar la foto de cierre (fotos.FINAL_S)
DURA_MUSICA_MAX_S = 1200.0


class ErrorEdicion(Exception):
    def __init__(self, errores):
        self.errores = [errores] if isinstance(errores, str) else list(errores)
        super().__init__("; ".join(self.errores))


# --- refs ----------------------------------------------------------------------------------------------------------

def ref_de(sid, trozo):
    return f"{sid}/{trozo['archivo']}@{float(trozo['entrada_s']):.1f}"


def _partir(ref):
    if not isinstance(ref, str) or "/" not in ref or "@" not in ref.split("/", 1)[1]:
        raise ErrorEdicion(f"ref no válida: {ref!r} (formato <sid>/<archivo>@<entrada_s>)")
    sid, resto = ref.split("/", 1)
    archivo, _, t = resto.rpartition("@")
    try:
        entrada = float(t)
    except ValueError:
        raise ErrorEdicion(f"ref no válida: {ref!r} (la entrada no es un número)") from None
    if not sid or not archivo:
        raise ErrorEdicion(f"ref no válida: {ref!r}")
    return sid, archivo, entrada


def _trozos(d, sid):
    try:
        trozos = elecciones.cargar(d, sid)
    except (ValueError, OSError) as x:
        raise ErrorEdicion(str(x)) from None
    if trozos is None:
        raise ErrorEdicion(f"no hay estudio/{sid}.json")
    return trozos


def _buscar(trozos, ref, sid, archivo, entrada):
    cerca = [i for i, t in enumerate(trozos)
             if t.get("archivo") == archivo and abs(t["entrada_s"] - entrada) <= TOLERANCIA_S + 1e-9]
    if not cerca:
        raise ErrorEdicion(f"{ref}: no hay ningún trozo de {archivo} con entrada cerca de {entrada:.1f} s en {sid}")
    if len(cerca) > 1:
        exactas = [i for i in cerca if abs(trozos[i]["entrada_s"] - entrada) <= EXACTA_S]
        if len(exactas) == 1:
            return exactas[0]
        raise ErrorEdicion(f"{ref}: ref ambigua, la cumplen {len(cerca)} trozos (entradas "
                           + ", ".join(f"{trozos[i]['entrada_s']:.1f}" for i in cerca) + ")")
    return cerca[0]


def resolver_ref(d, ref):
    """-> (sid, índice del trozo en estudio/<sid>.json)."""
    sid, archivo, entrada = _partir(ref)
    return sid, _buscar(_trozos(d, sid), ref, sid, archivo, entrada)


# --- lotes y deshacer ----------------------------------------------------------------------------------------------

_sin_env = contextvars.ContextVar("montador_lote_sin_env", default=False)


@contextlib.contextmanager
def lote_propio():
    """Dentro, `lote_actual` ignora $MONTADOR_LOTE y da un id nuevo cada vez: lo usa la API (autoguardado y `editar`),
    para que un entorno heredado no junte toda la sesión en un solo lote. Solo la CLI respeta la variable."""
    t = _sin_env.set(True)
    try:
        yield
    finally:
        _sin_env.reset(t)


def lote_actual():
    return (None if _sin_env.get() else os.environ.get("MONTADOR_LOTE")) or (time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2))


def _hash(ruta):
    try:
        with open(ruta, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except FileNotFoundError:
        return None


def _dir_lote(d, lote):
    if (not isinstance(lote, str) or not lote or lote.startswith(".") or "/" in lote or "\\" in lote
            or "\0" in lote):
        raise ErrorEdicion(f"id de lote no válido: {lote!r}")
    return os.path.join(d, DIR_DESHACER, lote)


def _leer_lote(carpeta):
    try:
        with open(os.path.join(carpeta, LOTE_JSON), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _lotes(d):
    """[(creado_ns, nombre)] de los lotes guardados, del más viejo al más nuevo."""
    base = os.path.join(d, DIR_DESHACER)
    res = []
    if os.path.isdir(base):
        for n in os.listdir(base):
            datos = _leer_lote(os.path.join(base, n))
            if datos is not None and "deshecho_ns" not in datos:
                res.append((datos.get("creado_ns", 0), n))
    return sorted(res)


def _deshechos(d):
    """[(deshecho_ns, nombre)] de los lotes deshechos (la pila de rehacer), del más viejo al más nuevo."""
    base = os.path.join(d, DIR_DESHACER)
    res = []
    if os.path.isdir(base):
        for n in os.listdir(base):
            datos = _leer_lote(os.path.join(base, n))
            if datos is not None and "deshecho_ns" in datos:
                res.append((datos["deshecho_ns"], n))
    return sorted(res)


PILA_JSON = "pila.json"     # {hay_deshacer, hay_rehacer}: lo lee el sondeo sin recorrer los lotes


def _escribir_pila(d):
    """Recalcula la pila recorriendo los lotes y la guarda (atómico) en .cache/deshacer/pila.json. -> la pila."""
    pila = {"hay_deshacer": bool(_lotes(d)), "hay_rehacer": bool(_deshechos(d))}
    base = os.path.join(d, DIR_DESHACER)
    try:
        os.makedirs(base, exist_ok=True)
        _escribir_atomico(os.path.join(base, PILA_JSON), json.dumps(pila).encode("utf-8"))
    except OSError:
        pass
    return pila


@con_cerrojo
def _recalcular_pila(d):
    """Respaldo de `_pila` (falta pila.json o está roto): bajo el cerrojo del proyecto, para no pisar con un valor viejo
    el que acaba de escribir una operación; si ya hay uno válido, ése manda."""
    p = _leer_pila(d)
    return p if p is not None else _escribir_pila(d)


def _leer_pila(d):
    try:
        with open(os.path.join(d, DIR_DESHACER, PILA_JSON), encoding="utf-8") as f:
            p = json.load(f)
        if isinstance(p, dict) and isinstance(p.get("hay_deshacer"), bool) and isinstance(p.get("hay_rehacer"), bool):
            return {"hay_deshacer": p["hay_deshacer"], "hay_rehacer": p["hay_rehacer"]}
    except (OSError, ValueError):
        pass
    return None


def _pila(d):
    return _leer_pila(d) or _recalcular_pila(d)


def hay_deshacer(d):
    return _pila(d)["hay_deshacer"]


def hay_rehacer(d):
    return _pila(d)["hay_rehacer"]


def _leer_lote_vivo(carpeta):
    """Como `_leer_lote`, pero un lote deshecho cuenta como inexistente (una edición nueva lo sustituye)."""
    datos = _leer_lote(carpeta)
    return None if datos is None or "deshecho_ns" in datos else datos


def _aparcar(carpeta):
    """Si `carpeta` es un lote deshecho (el mismo id que una edición nueva), lo aparta a «<id>~deshecho» para que la
    edición no lo pise: si sale mal vuelve (`_desaparcar`); si sale bien, `_vaciar_rehacer` lo borra con los demás."""
    if _leer_lote(carpeta) is None or _leer_lote_vivo(carpeta) is not None:
        return None
    aparte = carpeta + "~deshecho"
    shutil.rmtree(aparte, ignore_errors=True)
    os.replace(carpeta, aparte)
    return aparte


def _desaparcar(carpeta, aparte):
    if aparte is not None and os.path.isdir(aparte):      # si no está, no se enmascara la excepción original
        shutil.rmtree(carpeta, ignore_errors=True)
        os.replace(aparte, carpeta)


def _vaciar_rehacer(d):
    for _, n in _deshechos(d):
        shutil.rmtree(os.path.join(d, DIR_DESHACER, n), ignore_errors=True)


def _instantanea(d, lote, ficheros):
    """Antes de escribir `ficheros` (rutas relativas a `d`): copia los que el lote aún no tiene. Idempotente."""
    carpeta = _dir_lote(d, lote)
    datos = _leer_lote(carpeta)
    if datos is None:
        datos = {"creado_ns": time.time_ns(), "ficheros": {}}
    for rel in ficheros:
        if rel in datos["ficheros"]:
            continue
        h = _hash(os.path.join(d, rel))
        if h is not None:
            destino = os.path.join(carpeta, "ficheros", rel)
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            shutil.copy2(os.path.join(d, rel), destino)
        datos["ficheros"][rel] = {"antes": h, "despues": h}
    elecciones._escribir_json(os.path.join(carpeta, LOTE_JSON), datos)


def _podar(d, conservar):
    """Deja los MAX_LOTES lotes más nuevos (nunca borra `conservar`)."""
    viejos = [n for _, n in _lotes(d) if n != conservar]
    sobran = viejos[:max(0, len(viejos) + 1 - MAX_LOTES)]
    for n in sobran:
        shutil.rmtree(os.path.join(d, DIR_DESHACER, n), ignore_errors=True)
    if sobran:
        _escribir_pila(d)


def _escribir_atomico(destino, contenido):
    fd, tmp = tempfile.mkstemp(prefix=".deshacer.", suffix=".tmp", dir=os.path.dirname(destino))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(contenido)
        os.replace(tmp, destino)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _anotar_despues(d, lote, ficheros, vaciar=True):
    """Tras escribir `ficheros`: anota su hash en el lote."""
    carpeta = _dir_lote(d, lote)
    datos = _leer_lote(carpeta)
    for rel in ficheros:
        datos["ficheros"][rel]["despues"] = _hash(os.path.join(d, rel))
    elecciones._escribir_json(os.path.join(carpeta, LOTE_JSON), datos)
    if vaciar:                  # (`_editar` lo hace una vez al final: si falla a medias, no se ha editado nada)
        _vaciar_rehacer(d)      # una edición de verdad: lo deshecho ya no se puede rehacer
        _escribir_pila(d)


def _revertir_lote(carpeta, previo, ficheros):
    """Deja el lote como estaba antes de añadirle `ficheros` (`previo` = su lote.json de entonces, o None si no existía)."""
    if previo is None:
        shutil.rmtree(carpeta, ignore_errors=True)
        return
    for rel in ficheros:
        if rel not in previo["ficheros"]:
            try:
                os.unlink(os.path.join(carpeta, "ficheros", rel))
            except OSError:
                pass
    elecciones._escribir_json(os.path.join(carpeta, LOTE_JSON), previo)


@con_cerrojo
def con_lote(d, ficheros, fn, lote=None):
    """Ejecuta `fn()` guardando antes una instantánea de `ficheros` (rutas relativas a `d`) en el lote de esta llamada
    (`$MONTADOR_LOTE` o uno nuevo). -> lo que devuelva `fn`. Si `fn` falla, los ficheros vuelven a como estaban y no
    queda lote; si `fn` no cambia ninguno, tampoco. Va bajo el cerrojo del proyecto (reentrante). `lote`: el id, si
    quien llama ya lo ha dado a conocer."""
    lote = lote or lote_actual()
    carpeta = _dir_lote(d, lote)
    previo = _leer_lote_vivo(carpeta)
    contenido = {}
    for rel in ficheros:
        try:
            with open(os.path.join(d, rel), "rb") as f:
                contenido[rel] = f.read()
        except FileNotFoundError:
            contenido[rel] = None
    hashes = {rel: _hash(os.path.join(d, rel)) for rel in ficheros}
    aparte = _aparcar(carpeta)
    try:
        _instantanea(d, lote, ficheros)
        r = fn()
        if all(_hash(os.path.join(d, rel)) == hashes[rel] for rel in ficheros):
            _revertir_lote(carpeta, previo, ficheros)
            _desaparcar(carpeta, aparte)
            return r
        _anotar_despues(d, lote, ficheros)
    except BaseException:
        for rel in ficheros:
            ruta = os.path.join(d, rel)
            if _hash(ruta) != hashes[rel]:
                if contenido[rel] is None:
                    os.unlink(ruta)
                else:
                    _escribir_atomico(ruta, contenido[rel])
        _revertir_lote(carpeta, previo, ficheros)
        _desaparcar(carpeta, aparte)
        raise
    _podar(d, lote)
    return r


def _poner(d, carpeta, sub, rel, h):
    """Deja `rel` como estaba (hash `h`; None = no existía) copiando de carpeta/sub/rel, de forma atómica."""
    destino = os.path.join(d, rel)
    if h is None:
        if os.path.exists(destino):
            os.unlink(destino)
        return
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".deshacer.", suffix=".tmp", dir=os.path.dirname(destino))
    os.close(fd)
    try:
        shutil.copyfile(os.path.join(carpeta, sub, rel), tmp)
        os.replace(tmp, destino)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


@con_cerrojo
def deshacer(d, lote=None, forzar=False):
    """Devuelve los ficheros del lote (el último si no se dice) a como estaban antes. -> {"lote", "ficheros",
    "pisados", "hay_deshacer", "hay_rehacer"}; `pisados` son los que alguien había cambiado después de la edición
    (ErrorEdicion si no hay forzar). El lote queda en la pila de rehacer."""
    if lote is None:
        todos = _lotes(d)
        if not todos:
            raise ErrorEdicion("no hay nada que deshacer")
        lote = todos[-1][1]
    carpeta = _dir_lote(d, lote)
    datos = _leer_lote_vivo(carpeta)
    if datos is None:
        raise ErrorEdicion(f"no existe el lote {lote}")
    pisados = [rel for rel, h in datos["ficheros"].items() if _hash(os.path.join(d, rel)) != h["despues"]]
    if pisados and not forzar:
        raise ErrorEdicion([f"{rel}: ha cambiado desde la edición; deshacer lo pisaría (usa forzar)"
                            for rel in pisados])
    # el estado actual, para rehacer
    for rel, h in datos["ficheros"].items():
        h["rehacer"] = _hash(os.path.join(d, rel))
        if h["rehacer"] is not None:
            destino = os.path.join(carpeta, "rehacer", rel)
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            shutil.copy2(os.path.join(d, rel), destino)
    for rel, h in datos["ficheros"].items():
        _poner(d, carpeta, "ficheros", rel, h["antes"])
    datos["deshecho_ns"] = time.time_ns()
    elecciones._escribir_json(os.path.join(carpeta, LOTE_JSON), datos)
    return {"lote": lote, "ficheros": sorted(datos["ficheros"]), "pisados": sorted(pisados), **_escribir_pila(d)}


@con_cerrojo
def rehacer(d, forzar=False):
    """Vuelve a poner lo último que se deshizo. Misma forma de resultado que `deshacer`. Si alguien tocó los ficheros
    desde el deshacer, ErrorEdicion salvo con `forzar`."""
    todos = _deshechos(d)
    if not todos:
        raise ErrorEdicion("no hay nada que rehacer")
    lote = todos[-1][1]
    carpeta = _dir_lote(d, lote)
    datos = _leer_lote(carpeta)
    if datos is None:       # el lote desapareció o se estropeó entre listarlo y leerlo
        raise ErrorEdicion([f"no se puede rehacer el lote {lote}: su instantánea no se puede leer"])
    pisados = [rel for rel, h in datos["ficheros"].items() if _hash(os.path.join(d, rel)) != h["antes"]]
    if pisados and not forzar:
        raise ErrorEdicion([f"{rel}: ha cambiado desde el deshacer; rehacer lo pisaría (usa forzar)"
                            for rel in pisados])
    for rel, h in datos["ficheros"].items():
        _poner(d, carpeta, "rehacer", rel, h["rehacer"])
        h["despues"] = h.pop("rehacer")
    datos.pop("deshecho_ns")
    shutil.rmtree(os.path.join(carpeta, "rehacer"), ignore_errors=True)
    elecciones._escribir_json(os.path.join(carpeta, LOTE_JSON), datos)
    return {"lote": lote, "ficheros": sorted(datos["ficheros"]), "pisados": sorted(pisados), **_escribir_pila(d)}


# --- edición -------------------------------------------------------------------------------------------------------

def _rel(sid):
    return os.path.join(elecciones.DIR_ESTUDIO, f"{sid}.json")


def _vista_sin_lanzar(api, sid, trozos):
    """El cuerpo de la vista tal cual (con sus `errores`, que puede haber). Solo lanza si la llamada misma falla."""
    estado, cuerpo = api.llamar("vista", {"sid": sid, "trozos": trozos})
    if estado != 200:
        raise ErrorEdicion(cuerpo.get("errores") or [f"error {estado}"])
    return cuerpo


def _sin_numero(error):
    """El error sin «trozo N»: un `mover` o un descarte cambian el número del trozo, no su error."""
    return re.sub(r"^trozo \d+ ", "", error)


@con_cerrojo
def _editar(d, refs, mutar, anadir=None, sids=(), retocar=None, agregar=None):
    """Resuelve `refs`, aplica `mutar(k, trozo, ctx, avisos)` (devuelve {campo: nuevo valor} o None) al k-ésimo,
    reescribe los `tras` que apuntaban a trozos cambiados y guarda todo (o nada). `ctx` = [(sid, índice, trozo)] de las refs.
    Con `anadir(k, trozo_ya_mutado)` (devuelve un trozo nuevo, varios en una lista, o None) se insertan justo detrás del k-ésimo.
    `sids`: segmentos que se cargan aunque ninguna ref sea suyo (para `agregar`). `retocar(datos)`: toca a mano los
    trozos de `datos` ({sid: lista}) tras `mutar` (lo que los demás tienen en `tras`, por ejemplo). `agregar(datos)`
    devuelve [(sid, trozo nuevo)] que se añaden al final de su segmento (sin ref previa a la que ir detrás)."""
    if not refs and not sids:
        raise ErrorEdicion("no se ha dado ninguna ref")
    api = Api(d)
    api.lotes = False       # el lote lo lleva esta función: que `guardar` no abra otro
    antes, datos, ctx = {}, {}, []
    for ref in refs:
        sid, archivo, entrada = _partir(ref)
        if sid not in datos:
            antes[sid] = _trozos(d, sid)
            datos[sid] = json.loads(json.dumps(antes[sid]))
        n = _buscar(datos[sid], ref, sid, archivo, entrada)
        if any(sid == s2 and n == n2 for s2, n2, _ in ctx):
            raise ErrorEdicion(f"la ref {ref} está repetida (apunta al mismo trozo que otra de la lista)")
        ctx.append((sid, n, datos[sid][n]))
    for sid in sids:
        if sid not in datos:
            try:
                previo = elecciones.cargar(d, sid)
            except (ValueError, OSError) as x:
                raise ErrorEdicion(str(x)) from None
            if previo is None:
                raise ErrorEdicion(f"el segmento {sid} aún no tiene propuesta (créala antes con `montador proponer`; la app no tiene botón para ello)")
            antes[sid] = previo
            datos[sid] = json.loads(json.dumps(antes[sid]))
    # a qué trozo apunta cada `tras` (en el estado de antes)
    destinos = {}
    for sid, ts in antes.items():
        for i, t in enumerate(ts):
            tr = t.get("tras")
            if isinstance(tr, dict):
                mismos = [j for j, o in enumerate(ts) if o["archivo"] == tr["archivo"] and j != i]
                if mismos:
                    destinos[(sid, i)] = min(mismos, key=lambda j: abs(ts[j]["entrada_s"] - tr["entrada_s"]))
    avisos, cambios = [], {}
    for k, (sid, i, _) in enumerate(ctx):
        t = datos[sid][i]
        nuevos = mutar(k, t, ctx, avisos) or {}
        for campo, v in nuevos.items():
            if v is None and campo in ("tras", "comentario", *elecciones.EFECTOS):
                t.pop(campo, None)
            else:
                t[campo] = v
    if retocar is not None:
        retocar(datos)
    for (sid, i), j in destinos.items():
        a, n = antes[sid][j], datos[sid][j]
        tr = datos[sid][i].get("tras")
        if tr != antes[sid][i].get("tras"):
            continue            # este `tras` ya lo ha cambiado la propia edición
        if n["estado"] == "descartado" and a["estado"] != "descartado":
            datos[sid][i].pop("tras", None)
            avisos.append(f"{ref_de(sid, antes[sid][i])}: iba tras {ref_de(sid, a)}, que se ha descartado; "
                          f"se quita el «tras» y va en su hora")
        elif n["entrada_s"] != a["entrada_s"]:
            datos[sid][i]["tras"] = {"archivo": n["archivo"], "entrada_s": n["entrada_s"]}
    resultado = []
    for sid in datos:
        for i, (a, n) in enumerate(zip(antes[sid], datos[sid])):
            campos = {c: {"antes": a.get(c), "despues": n.get(c)}
                      for c in sorted(set(a) | set(n)) if a.get(c) != n.get(c)}
            if campos:
                resultado.append({"ref_antes": ref_de(sid, a), "ref": ref_de(sid, n), "campos": campos})
                cambios[sid] = True
    if anadir is not None:
        nuevos = []
        for k, (sid, i, _) in enumerate(ctx):
            nuevo = anadir(k, datos[sid][i])
            for x in reversed(nuevo if isinstance(nuevo, list) else [nuevo] if nuevo is not None else []):
                nuevos.append((sid, i, x))
        for sid, i, nuevo in sorted(nuevos, key=lambda x: -x[1]):      # de atrás adelante: los índices no se mueven
            previo = antes[sid][i]
            datos[sid].insert(i + 1, nuevo)
            if nuevo.get("tras") and not nuevo.get("ancla") and not previo.get("ancla"):
                # lo que iba tras el trozo partido va tras su segunda mitad: así la segunda queda siempre pegada a la
                # primera, esté lo que depende de ella antes o después en la lista
                viejo = {"archivo": previo["archivo"], "entrada_s": previo["entrada_s"]}
                for t in datos[sid]:
                    if t is not nuevo and t.get("tras") == viejo:
                        t["tras"] = {"archivo": nuevo["archivo"], "entrada_s": nuevo["entrada_s"]}
                        resultado.append({"ref_antes": ref_de(sid, t), "ref": ref_de(sid, t), "campos": {
                            "tras": {"antes": viejo, "despues": t["tras"]}}})
            resultado.append({"ref_antes": None, "ref": ref_de(sid, nuevo),
                              "campos": {c: {"antes": None, "despues": v} for c, v in sorted(nuevo.items())}})
            cambios[sid] = True
    if agregar is not None:
        for sid, nuevo in agregar(datos):
            datos[sid].append(nuevo)
            resultado.append({"ref_antes": None, "ref": ref_de(sid, nuevo),
                              "campos": {c: {"antes": None, "despues": v} for c, v in sorted(nuevo.items())}})
            cambios[sid] = True
    lote = lote_actual()
    if not cambios:
        return {"lote": lote, "cambios": [], "avisos": avisos}
    for sid in cambios:
        # un segmento que ya tenía errores no bloquea su reparación: solo cuentan los errores NUEVOS
        v_antes = _vista_sin_lanzar(api, sid, antes[sid])
        v_despues = _vista_sin_lanzar(api, sid, datos[sid])
        # regla: se rechaza si crece el número de algún error (texto sin «trozo N»); un duplicado de uno existente cuenta
        # como nuevo y los que desaparecen o se repiten menos no molestan
        previos_err = collections.Counter(_sin_numero(e) for e in v_antes.get("errores", ()))
        ahora_err = collections.Counter(_sin_numero(e) for e in v_despues.get("errores", ()))
        crecidos = {e for e, n in ahora_err.items() if n > previos_err[e]}
        if crecidos:
            raise ErrorEdicion([e for e in v_despues["errores"] if _sin_numero(e) in crecidos])
        previos = set(v_antes.get("avisos", ()))
        avisos += [x for x in v_despues.get("avisos", ()) if x not in previos]
    ficheros = [_rel(sid) for sid in cambios]
    carpeta = _dir_lote(d, lote)
    lote_previo = _leer_lote_vivo(carpeta)
    contenido = {}
    for rel in ficheros:
        try:
            with open(os.path.join(d, rel), "rb") as f:
                contenido[rel] = f.read()
        except FileNotFoundError:
            contenido[rel] = None       # hoy no ocurre (ninguna edición crea un estudio nuevo), pero es inocuo: si falla, se quita lo escrito
    aparte = _aparcar(carpeta)
    escritos = []
    try:
        _instantanea(d, lote, ficheros)
        for sid in cambios:
            estado, cuerpo = api.llamar("guardar", {"sid": sid, "trozos": datos[sid]})
            if estado != 200:
                raise ErrorEdicion(cuerpo.get("errores") or [f"error {estado}"])
            escritos.append(_rel(sid))
            _anotar_despues(d, lote, [_rel(sid)], vaciar=False)
    except BaseException:
        # todo o nada: lo ya escrito vuelve a como estaba y el lote queda como antes de esta llamada
        for rel in escritos:
            if contenido[rel] is None:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(os.path.join(d, rel))
            else:
                _escribir_atomico(os.path.join(d, rel), contenido[rel])
        _revertir_lote(carpeta, lote_previo, ficheros)
        _desaparcar(carpeta, aparte)
        raise
    _vaciar_rehacer(d)
    _escribir_pila(d)
    _podar(d, lote)
    return {"lote": lote, "cambios": resultado, "avisos": avisos}


# --- fotos ---------------------------------------------------------------------------------------------------------

@con_cerrojo
def _editar_fotos(d, sid, mutar):
    """Aplica `mutar(datos, idx)` a la elección de fotos de `sid` ({fotos, final, compases_por_foto, giros, efectos}), la
    guarda con la misma validación que `Api.guardar_fotos` y devuelve {lote, cambios, avisos}. Una foto se nombra
    por su ref `<sid>/<archivo>`."""
    api = Api(d)
    api.lotes = False       # el lote lo lleva esta función
    try:
        actual = api.api_fotos(sid)
    except ErrorApi as x:
        raise ErrorEdicion(str(x)) from None
    antes = {"fotos": list(actual["fotos"]), "final": actual["final"],
             "compases_por_foto": actual["compases_por_foto"], "giros": dict(actual.get("giros") or {}),
             "efectos": elecciones.efectos_limpios(actual)}
    datos = json.loads(json.dumps(antes))
    idx = elecciones.indice(cat.cargar(d))
    mutar(datos, idx)
    datos["giros"] = elecciones.giros_limpios(datos)
    datos["efectos"] = elecciones.efectos_limpios(datos)
    lote = lote_actual()
    cambios = []
    todas = sorted((set(antes["fotos"]) | set(datos["fotos"]) | set(antes["giros"]) | set(datos["giros"])
                    | set(antes["efectos"]) | set(datos["efectos"]) | {antes["final"], datos["final"]}) - {None})
    for f in todas:
        campos = {}
        for campo, a, n in (("orden", antes["fotos"].index(f) if f in antes["fotos"] else None,
                             datos["fotos"].index(f) if f in datos["fotos"] else None),
                            ("elegida", f in antes["fotos"], f in datos["fotos"]),
                            ("giro", antes["giros"].get(f, 0), datos["giros"].get(f, 0)),
                            ("final", f == antes["final"], f == datos["final"]),
                            *((c, antes["efectos"].get(f, {}).get(c), datos["efectos"].get(f, {}).get(c))
                              for c in elecciones.IMAGEN)):
            if a != n:
                campos[campo] = {"antes": a, "despues": n}
        if campos:
            cambios.append({"ref_antes": f"{sid}/{f}", "ref": f"{sid}/{f}", "campos": campos})
    if antes["compases_por_foto"] != datos["compases_por_foto"]:
        cambios.append({"ref_antes": sid, "ref": sid, "campos": {"compases_por_foto": {
            "antes": antes["compases_por_foto"], "despues": datos["compases_por_foto"]}}})
    if not cambios:
        return {"lote": lote, "cambios": [], "avisos": []}
    avisos = []

    def escribir():
        estado, cuerpo = api.llamar("guardar_fotos", {"sid": sid, "cuerpo": datos})
        if estado != 200:
            raise ErrorEdicion(cuerpo.get("errores") or [f"error {estado}"])
        avisos.extend(cuerpo.get("avisos") or ())

    con_lote(d, [_rel(sid)], escribir, lote)
    return {"lote": lote, "cambios": cambios, "avisos": avisos}


def _foto_del_catalogo(idx, archivo):
    e = idx.get(archivo) if isinstance(archivo, str) else None
    if e is None:
        raise ErrorEdicion(f"la foto «{archivo}» no está en el catálogo")
    if e.get("tipo") != "foto":
        raise ErrorEdicion(f"«{archivo}» no es una foto")


def _arreglar_final(datos):
    """Tras quitar o poner fotos: la del cierre sigue siendo una elegida (la última, si la suya ya no está)."""
    if not datos["fotos"]:
        datos["final"] = None
    elif datos["final"] not in datos["fotos"]:
        datos["final"] = datos["fotos"][-1]


def fotos_ordenar(d, sid, archivos):
    """Reordena las fotos elegidas: `archivos` es una permutación de las que ya hay."""
    def mutar(datos, idx):
        if not isinstance(archivos, list) or sorted(map(str, archivos)) != sorted(datos["fotos"]):
            raise ErrorEdicion("el nuevo orden debe tener exactamente las fotos elegidas del segmento, cada una una vez")
        datos["fotos"] = list(archivos)
    return _editar_fotos(d, sid, mutar)


def foto_estado(d, sid, archivo, elegida):
    """Elige (al final de la lista) o quita una foto del montaje."""
    def mutar(datos, idx):
        _foto_del_catalogo(idx, archivo)
        if elegida and archivo not in datos["fotos"]:
            datos["fotos"].append(archivo)
        elif not elegida and archivo in datos["fotos"]:
            datos["fotos"].remove(archivo)
        _arreglar_final(datos)
    return _editar_fotos(d, sid, mutar)


def foto_girar(d, sid, archivo, grados):
    """Gira la foto 90° a la derecha (90) o a la izquierda (-90), sumando a su giro actual módulo 360."""
    def mutar(datos, idx):
        if grados not in (-90, 90) or isinstance(grados, bool):
            raise ErrorEdicion("grados debe ser -90 o 90")
        _foto_del_catalogo(idx, archivo)
        datos["giros"][archivo] = (datos["giros"].get(archivo, 0) + grados) % 360
    return _editar_fotos(d, sid, mutar)


def _fotos_de(d, sid, archivos, idx):
    """Los nombres de las fotos (uno o varios, sin repetir) como lista; error si alguna no es una foto del catálogo."""
    if isinstance(archivos, str):
        archivos = [archivos]
    if not isinstance(archivos, list) or not archivos:
        raise ErrorEdicion("da al menos una foto")
    if len(set(archivos)) != len(archivos):
        raise ErrorEdicion("hay fotos repetidas en la lista")
    for a in archivos:
        _foto_del_catalogo(idx, a)
    return archivos


def _efectos_de_fotos(d, sid, archivos, campos):
    """Pone `campos` ({campo: valor, o None para quitarlo}) en los efectos de imagen de esas fotos."""
    def mutar(datos, idx):
        for a in _fotos_de(d, sid, archivos, idx):
            actual = dict(datos["efectos"].get(a) or {})
            for c, v in _resolver(campos, actual).items():
                if v is None:
                    actual.pop(c, None)
                else:
                    actual[c] = v
            datos["efectos"][a] = actual
    return _editar_fotos(d, sid, mutar)


def foto_zoom(d, sid, archivos, modo, pct=None):
    """Zoom de una o varias fotos del segmento: «ninguno», «acercar» o «alejar» (con `pct`, de 2 a 20, por defecto 8)
    o «predeterminado» (se quitan `zoom` y `zoom_pct`: vuelve el zoom lento de siempre). Una foto sin ningún zoom
    guardado hace el zoom lento de siempre; con uno explícito (también «ninguno») hace ese."""
    if modo == "predeterminado":
        if pct is not None:
            raise ErrorEdicion("pct solo vale con acercar o alejar")
        return _efectos_de_fotos(d, sid, archivos, {"zoom": None, "zoom_pct": None})
    return _efectos_de_fotos(d, sid, archivos, _zoom_campos(modo, pct, False))


def foto_fundido_imagen(d, sid, archivos, entrada_s=None, salida_s=None, encadenado_s=None, transicion=None):
    """Fundido de la imagen de una o varias fotos desde y hacia negro, o encadenado con la foto anterior, de 0 a 1 s (0 quita
    el campo). `transicion`: cómo se pasa de la anterior a esta (encadenado.DE_FOTO). Lo que no se da no se toca."""
    return _efectos_de_fotos(d, sid, archivos, _fundidos_imagen(entrada_s, salida_s, encadenado_s, transicion, foto=True))


def foto_final(d, sid, archivo):
    """La foto del cierre (una sola; debe estar elegida)."""
    def mutar(datos, idx):
        _foto_del_catalogo(idx, archivo)
        if archivo not in datos["fotos"]:
            raise ErrorEdicion(f"«{archivo}» no está entre las fotos elegidas del segmento {sid}")
        datos["final"] = archivo
    return _editar_fotos(d, sid, mutar)


def fotos_compases(d, sid, n):
    """Compases por foto de todo el segmento (≥ 1)."""
    def mutar(datos, idx):
        if not isinstance(n, int) or isinstance(n, bool) or n < 1:
            raise ErrorEdicion("los compases por foto deben ser un entero ≥ 1")
        datos["compases_por_foto"] = n
    return _editar_fotos(d, sid, mutar)


def _num(x, nombre):
    if not isinstance(x, (int, float)) or isinstance(x, bool) or x != x or x in (float("inf"), float("-inf")):
        raise ErrorEdicion(f"{nombre} no es un número: {x!r}")
    return float(x)


def ajustar(d, refs, entrada=None, salida=None, duracion=None, anclar="inicio"):
    """Cambia entrada, salida o duración (con `anclar`: "inicio" deja la entrada, "fin" la salida, "centro" el
    punto medio) de los trozos; se recorta a [0, duración del clip]."""
    if entrada is None and salida is None and duracion is None:
        raise ErrorEdicion("hay que dar entrada, salida o duracion")
    if anclar not in ANCLAJES:
        raise ErrorEdicion(f"anclar debe ser {', '.join(ANCLAJES)}")
    for v, n in ((entrada, "entrada"), (salida, "salida"), (duracion, "duracion")):
        if v is not None:
            _num(v, n)
    if duracion is not None and duracion <= 0:
        raise ErrorEdicion("la duración debe ser positiva")
    idx = elecciones.indice(cat.cargar(d))

    def mutar(k, t, ctx, avisos):
        antes_t = dict(t)
        e = float(entrada) if entrada is not None else t["entrada_s"]
        s = float(salida) if salida is not None else t["salida_s"]
        if duracion is not None:
            largo = duracion * mod_velocidad.de(t)          # la duración es la del montaje
            if anclar == "inicio":
                s = e + largo
            elif anclar == "fin":
                e = s - largo
            else:
                m = (e + s) / 2
                e, s = m - largo / 2, m + largo / 2
        nombre = ref_de(ctx[k][0], antes_t)
        total = (idx.get(t["archivo"]) or {}).get("duracion_s")
        antes = (e, s)
        e = max(0.0, e)
        if total:
            s = min(s, float(total))
            e = min(e, float(total))
        if (e, s) != antes:
            avisos.append(f"{nombre}: recortado al clip (0–{total if total else '?'} s)")
        if s <= e:
            raise ErrorEdicion(f"{nombre}: la salida ({s:g}) debe ser mayor que la entrada ({e:g})")
        return {"entrada_s": round(e, 3), "salida_s": round(s, 3)}

    return _editar(d, refs, mutar)


def deslizar(d, refs, delta_s):
    """Cambia qué parte del vídeo se ve sin tocar cuánto dura ni dónde va: el rango entero se corre `delta_s` s por el original
    (hasta donde dé)."""
    delta = _num(delta_s, "delta_s")
    idx = elecciones.indice(cat.cargar(d))

    def mutar(k, t, ctx, avisos):
        largo = t["salida_s"] - t["entrada_s"]
        total = (idx.get(t["archivo"]) or {}).get("duracion_s")
        e = max(t["entrada_s"] + delta, 0.0)
        if total:
            e = max(min(e, float(total) - largo), 0.0)
        if abs(e - t["entrada_s"] - delta) > elecciones.EPS:
            avisos.append(f"{ref_de(ctx[k][0], t)}: el vídeo no da para más ({'empieza' if delta < 0 else 'acaba'} ahí)")
        if abs(e - t["entrada_s"]) < elecciones.EPS:
            return None
        return {"entrada_s": round(e, 3), "salida_s": round(e + largo, 3)}
    return _editar(d, refs, mutar)


def rodar(d, ref_a, ref_b, compases):
    """Mueve el corte entre dos clips seguidos `compases` compases (negativo: hacia atrás): lo que gana uno lo pierde el otro, y lo
    demás no se mueve. El principio del primero y el final del segundo se quedan como están."""
    if isinstance(compases, bool) or not isinstance(compases, int) or not compases:
        raise ErrorEdicion("rodar: compases debe ser un número entero distinto de 0")
    sid = _partir(ref_a)[0]
    if _partir(ref_b)[0] != sid:
        raise ErrorEdicion("rodar: los dos clips deben ser del mismo segmento")
    trozos, api = _trozos(d, sid), Api(d)
    tomas, tramo = _vista_sin_lanzar(api, sid, trozos).get("tomas", ()), api._tramo(sid)[0]

    def sitio(ref):
        t = trozos[_buscar(trozos, ref, *_partir(ref))]
        k = next((k for k, tm in enumerate(tomas) if tm["archivo"] == t["archivo"]
                  and abs(tm.get("trozo_entrada_s", tm["entrada_s"]) - t["entrada_s"]) <= EXACTA_S), None)
        if k is None:
            raise ErrorEdicion(f"{ref}: no está en el montaje")
        if tomas[k].get("ancla") == "apertura":
            raise ErrorEdicion(f"{ref}: la apertura va antes de la música; recórtala por su borde")
        return k
    a, b = sitio(ref_a), sitio(ref_b)
    if b != a + 1:
        raise ErrorEdicion("rodar: el segundo clip debe ir justo detrás del primero")
    n = (tomas[a]["compases"] + compases, tomas[b]["compases"] - compases)
    if min(n) < 1:
        raise ErrorEdicion("rodar: cada clip debe quedarse con un compás al menos")
    idx = elecciones.indice(cat.cargar(d))
    # los que el montaje ya recortaba para que cupiera todo se quedan con lo que enseñan: si no, al cambiar los rangos el recorte
    # podría caer en otros clips y se moverían cortes que nadie ha tocado
    puestos, refs = [a, b], [ref_a, ref_b]
    for k, tm in enumerate(tomas):
        if k in (a, b) or tm.get("ancla") == "apertura":
            continue
        t = next((t for t in trozos if t["archivo"] == tm["archivo"] and t.get("estado") == "elegido"
                  and abs(tm["trozo_entrada_s"] - t["entrada_s"]) <= EXACTA_S and abs(tm["trozo_salida_s"] - t["salida_s"]) <= EXACTA_S), None)
        if t is not None and elecciones.cuadrar(t, tramo)["compases"] > tm["compases"]:
            puestos.append(k)
            refs.append(ref_de(sid, t))
    n += tuple(tomas[k]["compases"] for k in puestos[2:])

    def mutar(k, t, ctx, avisos):
        tm, v = tomas[puestos[k]], mod_velocidad.de(t)
        largo, minimo = _largo_compases(tramo, n[k])[0] * v, elecciones._max_tramo(tramo, n[k]) * v
        total = float((idx.get(t["archivo"]) or {}).get("duracion_s") or float("inf"))
        e, s = (tm["entrada_s"], min(tm["entrada_s"] + largo, total)) if k != 1 else (max(tm["salida_s"] - largo, 0.0), tm["salida_s"])
        if s - e < minimo - elecciones.EPS:
            raise ErrorEdicion(f"{ref_de(sid, t)}: al vídeo no le queda material para tanto")
        return {"entrada_s": round(e, 3), "salida_s": round(s, 3)}
    return _editar(d, refs, mutar)


LENTAS = ("fluida", "mezcla")


def velocidad(d, refs, v, rango=False, modo=None):
    """La velocidad de uno o varios clips (1 la normal, 2 el doble, 0.5 cámara lenta). El clip sigue durando lo mismo en el montaje y
    enseña más o menos trozo de vídeo desde su entrada; los de voz y la apertura, y todos con `rango`, conservan su trozo de vídeo
    y son ellos los que se acortan o se alargan. `modo`: además, ver `lenta`."""
    if modo not in (None, *LENTAS):
        raise ErrorEdicion("lenta: fluida o mezcla")
    tambien = {"lenta": "mezcla" if modo == "mezcla" else None} if modo else {}
    v = round(_num(v, "velocidad"), 3)
    error = mod_velocidad.invalida(v)
    if error:
        raise ErrorEdicion(error)
    idx = elecciones.indice(cat.cargar(d))

    def mutar(k, t, ctx, avisos):
        if abs(v - mod_velocidad.de(t)) < 1e-6:
            return tambien or None
        cambio = {"velocidad": v if v != 1 else None, **tambien}
        if rango or t.get("voz") or t.get("ancla") == "apertura":
            return cambio
        s, total = t["entrada_s"] + mod_velocidad.largo(t) * v, (idx.get(t["archivo"]) or {}).get("duracion_s")
        if total and s > float(total) + elecciones.EPS:
            s = float(total)
            avisos.append(f"{ref_de(ctx[k][0], t)}: a esa velocidad el vídeo se acaba antes; el clip queda más corto")
        cambio["salida_s"] = round(s, 3)
        return cambio
    return _editar(d, refs, mutar)


def lenta(d, refs, modo):
    """De dónde salen los fotogramas que faltan a cámara lenta: "fluida", se inventan con el movimiento (lo normal); "mezcla", se mezclan los vecinos."""
    if modo not in LENTAS:
        raise ErrorEdicion("lenta: fluida o mezcla")
    return _editar(d, refs, lambda k, t, c, a: {"lenta": "mezcla" if modo == "mezcla" else None})


def rampa(d, refs, forma, cantidad=None, en=None):
    """Hace que la velocidad cambie dentro del clip: `forma` es una de velocidad.TODAS o «ninguna»; `cantidad`, de 1 a 100 (None:
    la que tuviera, o velocidad.CANTIDAD). La velocidad media no cambia: el clip dura lo mismo y enseña el mismo trozo de vídeo.
    Con «congela», `en` es dónde se para la imagen, de 0 a 100 (% del clip); «atras» y «vaiven» no llevan nada más."""
    if forma not in (*mod_velocidad.TODAS, "ninguna"):
        raise ErrorEdicion(f"rampa no válida: {forma!r} ({', '.join(mod_velocidad.TODAS)} o ninguna)")
    if forma == "ninguna":
        return _editar(d, refs, lambda k, t, c, a: {"rampa": None})

    def mutar(k, t, ctx, avisos):
        if t.get("voz") or t.get("ancla") == "apertura":
            raise ErrorEdicion(f"{ref_de(ctx[k][0], t)}: suena con su voz, y una rampa descuadraría la imagen del sonido")
        antes = t.get("rampa") or {}
        r = {"forma": forma}
        if forma not in mod_velocidad.ORDENES:
            r["cantidad"] = cantidad if cantidad is not None else antes.get("cantidad", mod_velocidad.CANTIDAD if forma != mod_velocidad.CONGELA else 40)
        if forma == mod_velocidad.CONGELA:
            r["en"] = en if en is not None else antes.get("en", mod_velocidad.EN)
        elif en is not None:
            raise ErrorEdicion("rampa: «en» solo vale con «congela»")
        if error := mod_velocidad.rampa_invalida(r):
            raise ErrorEdicion(error)
        return {"rampa": r}
    return _editar(d, refs, mutar)


def _arriba(x):
    """Segundos redondeados HACIA ARRIBA a una décima («1,94» → «2,0 s»): lo que se propone ha de valer."""
    return f"{math.ceil(round(x * 10, 6)) / 10:.1f}".replace(".", ",") + " s"


def dividir(d, ref, en_s):
    """Parte un trozo en dos en el instante `en_s` (tiempo del original, dentro de su rango). La primera mitad queda con
    los fundidos de entrada y el ancla (salvo «final», que pasa a la segunda); lo que iba tras el trozo pasa a ir tras la segunda; la segunda, justo detrás (`tras` = la primera), copia
    voz, volumen, duck y estado y se queda con el fundido de salida. Cada mitad ha de llegar a un compás."""
    en_s = round(_num(en_s, "en_s"), 3)
    sid, archivo, entrada = _partir(ref)
    trozos = _trozos(d, sid)
    original = json.loads(json.dumps(trozos[_buscar(trozos, ref, sid, archivo, entrada)]))
    tramo = Api(d)._tramo(sid)[0]
    abre = original.get("ancla") == "apertura"             # antes de la música no hay compases: basta con que se vea
    minimo = elecciones.MIN_APERTURA_S if abre else elecciones._min_tramo(tramo, 1) if tramo else None

    def mutar(k, t, ctx, avisos):
        nombre = ref_de(sid, t)
        if not t["entrada_s"] < en_s < t["salida_s"]:
            raise ErrorEdicion(f"{nombre}: el corte ({en_s:g}) debe estar dentro del trozo "
                               f"({t['entrada_s']:g}–{t['salida_s']:g})")
        if minimo is not None and min(en_s - t["entrada_s"], t["salida_s"] - en_s) / mod_velocidad.de(t) < minimo - elecciones.EPS:
            raise ErrorEdicion(f"{nombre}: cada mitad necesita al menos {_arriba(minimo)}")
        cambio = {"salida_s": en_s}
        for c in ("fundido_salida_s", "fundido_img_salida_s"):
            if c in t:
                cambio[c] = None
        if original.get("ancla") == "final":
            cambio["ancla"] = None          # el cierre es la segunda mitad
            avisos.append(f"{nombre}: el ancla «final» pasa a la segunda mitad; la primera va en su hora")
        elif original.get("ancla") and not abre:
            avisos.append(f"{nombre}: el ancla «{original['ancla']}» se queda en la primera mitad; "
                          f"la segunda va en su hora (no detrás de la primera)")
        if original.get("rampa"):
            cambio["rampa"] = None
            avisos.append(f"{nombre}: la rampa era del clip entero; las dos mitades van a velocidad constante")
        if original.get("encuadre"):
            cambio["encuadre"] = encuadres()[0] or None
        if original.get("recuadro"):
            cambio["recuadro"] = mitades()[0] or None
        if original.get("marcadores"):
            cambio["marcadores"] = mod_marcadores.partir(original["marcadores"], en_s)[0] or None
        if narracion_detras():
            cambio["narracion"] = None
        return cambio

    def narracion_detras():
        """La voz en off que empieza pasado el corte, para la segunda mitad; None si se queda en la primera (y sigue sonando)."""
        n, corte = original.get("narracion"), (en_s - original["entrada_s"]) / mod_velocidad.de(original)
        return mod_narracion.limpio({**n, "desde_s": n["desde_s"] - corte}) if n and n.get("desde_s", 0) >= corte else None

    def encuadres():
        return mod_encuadre.partir(original["encuadre"], (en_s - original["entrada_s"]) / (original["salida_s"] - original["entrada_s"]))

    def mitades():
        v = mod_velocidad.de(original)
        return mod_recuadro.partir(original["recuadro"], mod_velocidad.largo(original), (en_s - original["entrada_s"]) / v)

    def anadir(k, primera):
        nuevo = {"archivo": primera["archivo"], "entrada_s": en_s, "salida_s": original["salida_s"],
                 "estado": primera["estado"], "ancla": original["ancla"] if original.get("ancla") in ("final", "apertura") else None,
                 "voz": primera.get("voz", False)}
        if not original.get("ancla"):      # un trozo con ancla no entra en el orden por `tras`
            nuevo["tras"] = {"archivo": primera["archivo"], "entrada_s": primera["entrada_s"]}
        for c in ("origen", "volumen_db", "volumen_puntos", "duck_db", "fundido_salida_s", "sonido", "nivel_db", "zoom", "zoom_pct",
                  "fundido_img_salida_s", "color", "audio", "optica", "velocidad", "lenta"):
            if c in original:
                nuevo[c] = original[c]
        if original.get("encuadre") and (e := encuadres()[1]):
            nuevo["encuadre"] = e
        if original.get("recuadro") and (r := mitades()[1]):
            nuevo["recuadro"] = r
        if original.get("marcadores") and (m := mod_marcadores.partir(original["marcadores"], en_s)[1]):
            nuevo["marcadores"] = m
        if (n := narracion_detras()):
            nuevo["narracion"] = n
        return nuevo

    return _editar(d, [ref], mutar, anadir)


def _pausas(d, ref, t, pausa_s=None):
    """[[a, b], …] de lo que se calla en el trozo `t`, en segundos del original."""
    pausa_s = silencios.PAUSA_S if pausa_s is None else _numero(pausa_s, "pausa_s")
    if not silencios.PAUSA_MIN_S <= pausa_s <= silencios.PAUSA_MAX_S:
        raise ErrorEdicion(f"silencios: la pausa va de {silencios.PAUSA_MIN_S:g} a {silencios.PAUSA_MAX_S:g} s")
    ruta = (elecciones.indice(cat.cargar(d)).get(t["archivo"]) or {}).get("ruta")
    if not ruta or not os.path.isfile(ruta):
        raise ErrorEdicion(f"{ref}: no encuentro el vídeo")
    return silencios.pausas(ruta, t["entrada_s"], t["salida_s"], pausa_s)


def quitar_silencios(d, ref, pausa_s=None):
    """Parte la apertura por las pausas de `pausa_s` segundos o más y quita lo que se calla. Solo la apertura: con música, los cortes van a compás."""
    sid, archivo, entrada = _partir(ref)
    trozos = _trozos(d, sid)
    original = json.loads(json.dumps(trozos[_buscar(trozos, ref, sid, archivo, entrada)]))
    if original.get("ancla") != "apertura":
        raise ErrorEdicion(f"{ref}: solo se quitan los silencios de la apertura (lo que va antes de la música); con música, los cortes van a compás")
    if original.get("rampa"):
        raise ErrorEdicion(f"{ref}: tiene una rampa de velocidad; quítala antes de quitar los silencios")
    e, s = original["entrada_s"], original["salida_s"]
    fuera = _pausas(d, ref, original, pausa_s)
    partes = silencios.quedan(e, s, fuera, elecciones.MIN_APERTURA_S * mod_velocidad.de(original))
    if partes == [[e, s]]:
        return {"lote": lote_actual(), "cambios": [], "avisos": [f"{ref}: no hay pausas de ese largo que quitar"]}
    quito = (s - e) - sum(b - a for a, b in partes)

    def mutar(k, t, ctx, avisos):
        avisos.append(f"{ref}: {len(partes)} {'trozo' if len(partes) == 1 else 'trozos'}, {f'{quito:.1f}'.replace('.', ',')} s menos")
        x = _parte(original, *partes[0], None, len(partes) == 1)
        return {**{c: None for c in original if c not in x}, **x}
    return _editar(d, [ref], mutar, lambda k, t: [_parte(original, a, b, antes[1], b == partes[-1][1]) for antes, (a, b) in zip(partes, partes[1:])])


def _parte(t, a, b, previa, ultima):
    """El trozo `t` recortado a [a, b], con lo que llevaba puesto en ese rato. `previa`: dónde acaba la parte anterior (None en la primera)."""
    v, r = mod_velocidad.de(t), {**json.loads(json.dumps(t)), "entrada_s": a, "salida_s": b}
    if previa is not None:
        for c in ("comentario", "fundido_entrada_s", "fundido_img_entrada_s", "encadenado_s", "transicion", "titulo", "tras"):
            r.pop(c, None)
    if not ultima:
        for c in ("fundido_salida_s", "fundido_img_salida_s"):
            r.pop(c, None)
    for c, mod in (("encuadre", mod_encuadre), ("recuadro", mod_recuadro)):
        if not r.get(c):
            continue
        x, ini, fin = r[c], t["entrada_s"], t["salida_s"]
        for corte, lado in ((b, 0), (a, 1)):              # primero se quita lo de detrás y luego lo de delante
            if x and ini < corte < fin:
                x = mod.partir(x, (corte - ini) / (fin - ini))[lado] if c == "encuadre" else mod.partir(x, (fin - ini) / v, (corte - ini) / v)[lado]
                fin = corte if lado == 0 else fin
        r[c] = x
    if r.get("marcadores"):
        r["marcadores"] = [m for m in r["marcadores"] if a <= m["s"] <= b]
    if n := r.pop("narracion", None):                     # la voz en off se queda en el trozo donde empieza
        ini = t["entrada_s"] + (n.get("desde_s") or 0) * v
        if (previa is None or ini >= previa) and (ini < b or ultima):
            r["narracion"] = mod_narracion.limpio({**n, "desde_s": round(max(ini - a, 0) / v, 3)})
    return {c: x for c, x in r.items() if x not in (None, [], {}) or c in elecciones.CAMPOS}


# --- material: nuevo y sustituir ------------------------------------------------------------------------------------

def material(d, sid):
    """Los vídeos del segmento por orden de grabación, cada uno con sus `rangos` (los trozos del estudio): lo que
    pinta el cajón de material. Ver `Api.api_material`."""
    try:
        return Api(d).api_material(sid)["material"]
    except ErrorApi as x:
        raise ErrorEdicion(str(x)) from None


def _largo_compases(tramo, n):
    """Lo que dura un trozo de `n` compases en cualquier punto del tramo (como `maxCompases` + MARGEN_2C de la
    página: cuadra a n compases donde caiga). Sin tramo, 4 s. Si el tramo tiene menos de n compases, el tramo entero.
    -> (segundos, aviso o None)."""
    if tramo is None:
        return 4.0, None
    total = elecciones._compases(tramo)
    if n > total:
        return (round(elecciones._t(tramo, total) - elecciones._t(tramo, 0) + elecciones.MARGEN_2C, 3),
                f"el tramo del segmento solo tiene {total} compases y se pidieron {n}: se usa el tramo entero")
    return round(elecciones._max_tramo(tramo, n) + elecciones.MARGEN_2C, 3), None


def _del_material(d, sid, archivo):
    """(clave del campo `archivo`, entrada del catálogo) del vídeo `archivo` si está en el material del segmento."""
    if not isinstance(archivo, str) or not archivo:
        raise ErrorEdicion("falta el archivo")
    try:
        api = Api(d)
        seg = api._segmento(sid, "clips")
    except ErrorApi as x:
        raise ErrorEdicion(str(x)) from None
    entradas = cat.cargar(d)
    idx = elecciones.indice(entradas)
    for e in propuesta.material(seg, entradas, "video"):
        if archivo in propuesta._nombres(e):
            return elecciones.clave(e, idx), e
    raise ErrorEdicion(f"{archivo}: no está en el material del segmento {sid}")


def _rango_valido(clave, e, entrada, salida):
    if not salida > entrada:
        raise ErrorEdicion(f"la salida ({salida:g}) debe ser mayor que la entrada ({entrada:g})")
    total = e.get("duracion_s")
    if entrada < 0 or (total and salida > float(total) + elecciones.EPS):
        raise ErrorEdicion(f"{clave}: el rango {entrada:g}–{salida:g} s queda fuera del vídeo "
                           f"(0–{total if total else '?'} s)")


def _solapa(sid, trozos, clave, entrada, salida, ignorar=()):
    """Error si [entrada, salida) pisa un trozo `elegido` del mismo vídeo (salvo los índices de `ignorar`)."""
    for i, t in enumerate(trozos):
        if i in ignorar or t["archivo"] != clave or t.get("estado") != "elegido":
            continue
        if entrada < t["salida_s"] - elecciones.EPS and salida > t["entrada_s"] + elecciones.EPS:
            raise ErrorEdicion(f"{clave}: el rango {entrada:g}–{salida:g} s solapa con {ref_de(sid, t)} "
                               f"({t['entrada_s']:g}–{t['salida_s']:g} s), que ya está elegido")


def _dependientes(trozos, k):
    """Índices de los trozos cuyo `tras` apunta al k-ésimo (misma regla que `_editar`: el del mismo archivo más cercano)."""
    res = []
    for i, t in enumerate(trozos):
        tr = t.get("tras")
        if not isinstance(tr, dict) or i == k:
            continue
        mismos = [j for j, o in enumerate(trozos) if o["archivo"] == tr["archivo"] and j != i]
        if mismos and min(mismos, key=lambda j: abs(trozos[j]["entrada_s"] - tr["entrada_s"])) == k:
            res.append(i)
    return res


def nuevo(d, sid, archivo, entrada_s, salida_s=None, duracion_s=None, compases=None, voz=False, tras=None,
          inicio=False):
    """Añade al segmento un trozo `elegido` (origen «añadido») del vídeo `archivo`, que ha de estar en el material del
    segmento. El final, con una de: `salida_s`, `duracion_s` o `compases` (lo que ocupan n compases en cualquier punto
    del tramo, más MARGEN_2C; sin tramo, 4 s). Sin `tras` (una ref) ni `inicio`, va en su hora. Rechaza un rango fuera del
    vídeo o que solape con otro trozo elegido del mismo vídeo. Si el segmento aún no tiene `estudio/<sid>.json`, lo rechaza
    (crearlo haría que `proponer` lo diera por hecho). El trozo nuevo sale en `cambios` con `ref_antes` null."""
    avisos_nuevo = []
    if sum(x is not None for x in (salida_s, duracion_s, compases)) != 1:
        raise ErrorEdicion("da una de salida_s, duracion_s o compases")
    if tras and inicio:
        raise ErrorEdicion("da tras o inicio, no los dos")
    entrada = round(_num(entrada_s, "entrada_s"), 3)
    clave, e = _del_material(d, sid, archivo)
    try:
        trozos = elecciones.cargar(d, sid)
    except (ValueError, OSError) as x:
        raise ErrorEdicion(str(x)) from None
    if trozos is None:
        # crearlo haría que `montador proponer` dejase de proponer en este segmento («ya tiene estudio»)
        raise ErrorEdicion(f"el segmento {sid} aún no tiene propuesta (créala antes con `montador proponer`; la app no tiene botón para ello)")
    if salida_s is not None:
        salida = _num(salida_s, "salida_s")
    elif duracion_s is not None:
        if _num(duracion_s, "duracion_s") <= 0:
            raise ErrorEdicion("la duración debe ser positiva")
        salida = entrada + float(duracion_s)
    else:
        if isinstance(compases, bool) or not isinstance(compases, int) or compases < 1:
            raise ErrorEdicion("compases debe ser un entero de 1 en adelante")
        largo, aviso = _largo_compases(Api(d)._tramo(sid)[0], compases)
        salida = entrada + largo
        if aviso:
            avisos_nuevo.append(aviso)
    salida = round(salida, 3)
    _rango_valido(clave, e, entrada, salida)
    _solapa(sid, trozos, clave, entrada, salida)
    marca = None
    if tras:
        sid_t, archivo_t, entrada_t = _partir(tras)
        if sid_t != sid:
            raise ErrorEdicion(f"{tras}: no está en el segmento {sid}")
        t = trozos[_buscar(trozos, tras, sid_t, archivo_t, entrada_t)]
        marca = {"archivo": t["archivo"], "entrada_s": t["entrada_s"]}
    elif inicio:
        marca = "inicio"
    nuevo_t = {"archivo": clave, "entrada_s": entrada, "salida_s": salida, "estado": "elegido", "ancla": None,
               "voz": bool(voz), "origen": "añadido"}
    if marca is not None:
        nuevo_t["tras"] = marca
    # lo que ya iba tras ese trozo (o al principio) pasa a ir tras el nuevo: queda justo detrás del destino, no un sitio a la derecha
    if marca == "inicio":
        hijos = [i for i, t in enumerate(trozos) if t.get("tras") == "inicio"]
    elif marca is not None:
        hijos = _dependientes(trozos, _buscar(trozos, tras, *_partir(tras)))
    else:
        hijos = []
    hijos = [i for i in hijos if trozos[i].get("estado") == "elegido"]      # solo los que suenan: de los demás no se toca nada

    def retocar(datos):
        for i in hijos:
            datos[sid][i]["tras"] = {"archivo": clave, "entrada_s": entrada}

    r = _editar(d, [], None, sids=(sid,), agregar=lambda datos: [(sid, nuevo_t)], retocar=retocar)
    r["avisos"] = avisos_nuevo + r["avisos"]
    return r


def sustituir(d, ref, por_ref=None, por_archivo=None, entrada_s=None):
    """Lo nuevo ocupa el sitio de `ref` (su `tras`, su ancla y su duración) y `ref` pasa a `propuesto`. Lo nuevo es un
    trozo existente (`por_ref`: pasa a elegido y su salida se ajusta a la duración) o un rango nuevo de un vídeo del
    material (`por_archivo` y `entrada_s`). Si el vídeo no da para tanta duración, lo que dé, con aviso. Lo que iba tras
    `ref` va ahora tras lo nuevo."""
    if (por_ref is None) == (por_archivo is None):
        raise ErrorEdicion("da una de por_ref o por_archivo (con entrada_s)")
    sid, archivo, entrada = _partir(ref)
    trozos = _trozos(d, sid)
    k = _buscar(trozos, ref, sid, archivo, entrada)
    viejo = trozos[k]
    largo = mod_velocidad.largo(viejo)          # lo que ocupa en el montaje
    deps = _dependientes(trozos, k)
    idx_cat = elecciones.indice(cat.cargar(d))
    avisos = []

    def tope(clave, entrada_n, largo=largo):
        """Salida de lo nuevo: entrada + largo, sin pasar del final del vídeo (con aviso si recorta)."""
        total = (idx_cat.get(clave) or {}).get("duracion_s")
        salida = entrada_n + largo
        if total and salida > float(total) + elecciones.EPS:
            avisos.append(f"{clave}: el vídeo dura {float(total):g} s y desde {entrada_n:g} s da {float(total) - entrada_n:g} s "
                          f"({largo:g} s tenía {ref_de(sid, viejo)}); queda más corto")
            salida = float(total)
        return round(salida, 3)

    def heredado(nuevo_t):
        """Lo del sitio: el ancla, el `tras`, el título y la voz en off del viejo."""
        for c in ("titulo", "narracion"):
            if viejo.get(c) and not nuevo_t.get(c):
                nuevo_t[c] = json.loads(json.dumps(viejo[c]))
        nuevo_t["ancla"] = viejo.get("ancla")
        nuevo_t.pop("tras", None)
        tr = viejo.get("tras")
        if tr is not None and not (isinstance(tr, dict) and tr["archivo"] == nuevo_t["archivo"]
                                   and abs(tr["entrada_s"] - nuevo_t["entrada_s"]) <= TOLERANCIA_S):
            nuevo_t["tras"] = json.loads(json.dumps(tr))

    if por_ref is not None:
        if por_archivo is not None or entrada_s is not None:
            raise ErrorEdicion("da una de por_ref o por_archivo (con entrada_s), no las dos")
        sid2, archivo2, entrada2 = _partir(por_ref)
        if sid2 != sid:
            raise ErrorEdicion(f"{por_ref}: no está en el segmento {sid}")
        k2 = _buscar(trozos, por_ref, sid2, archivo2, entrada2)
        if k2 == k:
            raise ErrorEdicion(f"{ref}: no se puede sustituir por sí mismo")
        otro = trozos[k2]
        if otro.get("estado") == "elegido":
            raise ErrorEdicion(f"{por_ref}: ya está elegido; para cambiarlo de sitio usa mover")
        salida = tope(otro["archivo"], otro["entrada_s"], largo * mod_velocidad.de(otro))
        _solapa(sid, trozos, otro["archivo"], otro["entrada_s"], salida, ignorar=(k, k2))
        nueva_clave = {"archivo": otro["archivo"], "entrada_s": otro["entrada_s"]}
        refs = [ref, por_ref]

        def mutar(i, t, ctx, av):
            if i == 0:
                return _a_propuesto(t)
            cambio = {"estado": "elegido", "salida_s": salida}
            hecho = dict(t, **cambio)
            heredado(hecho)
            cambio["ancla"] = hecho["ancla"]
            cambio["tras"] = hecho.get("tras")
            for c in ("titulo", "narracion"):
                if hecho.get(c) != t.get(c):
                    cambio[c] = hecho[c]
            av.extend(avisos)
            return cambio

        anadir_args = {}
    else:
        if entrada_s is None:
            raise ErrorEdicion("con por_archivo hace falta entrada_s")
        entrada_n = round(_num(entrada_s, "entrada_s"), 3)
        clave, e = _del_material(d, sid, por_archivo)
        if clave == viejo["archivo"] and abs(entrada_n - viejo["entrada_s"]) <= TOLERANCIA_S:
            raise ErrorEdicion(f"{ref}: ya es ese rango")
        salida = tope(clave, entrada_n)
        _rango_valido(clave, e, entrada_n, salida)
        _solapa(sid, trozos, clave, entrada_n, salida, ignorar=(k,))
        nuevo_t = {"archivo": clave, "entrada_s": entrada_n, "salida_s": salida, "estado": "elegido", "ancla": None,
                   "voz": False, "origen": "añadido"}
        heredado(nuevo_t)
        nueva_clave = {"archivo": clave, "entrada_s": entrada_n}
        refs = [ref]

        def mutar(i, t, ctx, av):
            av.extend(avisos)
            return _a_propuesto(t)

        anadir_args = {"agregar": lambda datos: [(sid, nuevo_t)]}

    def retocar(datos):
        for j in deps:
            if por_ref is not None and trozos[j] is otro:       # el propio sustituto ya hereda el `tras` del viejo
                continue
            datos[sid][j]["tras"] = dict(nueva_clave)

    return _editar(d, refs, mutar, retocar=retocar, **anadir_args)


def _a_propuesto(t):
    """Cambio de un trozo que deja su sitio: propuesto, sin ancla (un propuesto no puede tenerla) y sin `tras`."""
    return {"estado": "propuesto", "ancla": None, "tras": None}


def fijar_voz(d, refs, on):
    """Con o sin voz. Con voz, quita el `sonido` ambiente y su `nivel_db` del trozo (`voz` manda: ya no hay ambiente
    que guardar); sin voz, un trozo en ambiente sigue en ambiente."""
    if on:
        return _editar(d, refs, lambda k, t, c, a: {"voz": True, "sonido": None, "nivel_db": None})
    return _editar(d, refs, lambda k, t, c, a: {"voz": False})


def fijar_estado(d, refs, estado):
    if estado not in elecciones.ESTADOS:
        raise ErrorEdicion(f"estado no válido: {estado!r} ({', '.join(elecciones.ESTADOS)})")
    return _editar(d, refs, lambda k, t, c, a: {"estado": estado, "ancla": None} if estado == "descartado"
                   else {"estado": estado})


def mover(d, refs, tras=None, inicio=False, en_su_hora=False, elegir=False):
    """Pone los trozos, encadenados en el orden dado, tras `tras` (una ref), al principio (`inicio`) o en su hora.
    Con `elegir`, en el mismo lote los pasa a `elegido` (para meter un propuesto en el montaje de una vez)."""
    if sum(bool(x) for x in (tras, inicio, en_su_hora)) != 1:
        raise ErrorEdicion("mover: da exactamente una de tras, inicio o en_su_hora")
    destino = None
    if tras:
        sid_t, archivo_t, entrada_t = _partir(tras)
        trozos_t = _trozos(d, sid_t)
        j = _buscar(trozos_t, tras, sid_t, archivo_t, entrada_t)
        destino = (sid_t, j)
        for r in refs:
            if _partir(r)[0] != sid_t:
                raise ErrorEdicion(f"{r}: no está en el segmento {sid_t} de {tras}")
        if any(resolver_ref(d, r) == destino for r in refs):
            raise ErrorEdicion(f"{tras}: no puede ir tras sí mismo")
        destino_t = trozos_t[j]

    extra = {"estado": "elegido"} if elegir else {}
    # lo que ya iba tras el destino (o al principio) pasa a ir tras el último de los movidos: lo movido queda justo detrás
    # del destino (el desempate por orden del fichero lo dejaría un sitio a la derecha de lo que ya iba allí)
    reapuntar = {}
    if not en_su_hora:
        movidos = [resolver_ref(d, r) for r in refs]
        for sid_m in dict.fromkeys(m[0] for m in movidos):
            if tras and sid_m != destino[0]:
                continue
            ts = _trozos(d, sid_m)
            propios = [i for s_, i in movidos if s_ == sid_m]
            hijos = _dependientes(ts, destino[1]) if tras else [i for i, t in enumerate(ts) if t.get("tras") == "inicio"]
            ultimo = ts[propios[-1]]
            if not (elegir or ultimo.get("estado") == "elegido"):
                continue            # lo movido no suena: los que iban tras el destino siguen donde estaban
            hijos = [i for i in hijos if ts[i].get("estado") == "elegido"]
            reapuntar[sid_m] = ([i for i in hijos if i not in propios],
                                {"archivo": ultimo["archivo"], "entrada_s": ultimo["entrada_s"]})

    def retocar(datos):
        for sid_m, (hijos, clave_u) in reapuntar.items():
            for i in hijos:
                datos[sid_m][i]["tras"] = dict(clave_u)

    def mutar(k, t, ctx, avisos):
        if en_su_hora:
            return {"tras": None, **extra}
        if k > 0:
            ant = ctx[k - 1][2]
            nuevo = {"archivo": ant["archivo"], "entrada_s": ant["entrada_s"]}
        elif inicio:
            nuevo = "inicio"
        else:
            nuevo = {"archivo": destino_t["archivo"], "entrada_s": destino_t["entrada_s"]}
        if t.get("ancla"):
            avisos.append(f"{ref_de(ctx[k][0], t)}: está anclado ({t['ancla']}); el «tras» no se aplica")
        return {"tras": nuevo, **extra}

    return _editar(d, refs, mutar, retocar=retocar)


def fijar_ancla(d, ref, ancla):
    ancla = None if ancla in (None, "ninguna") else ancla
    if ancla not in elecciones.ANCLAS:
        raise ErrorEdicion(f"ancla no válida: {ancla!r} (ninguna, estribillo, final, apertura)")
    return _editar(d, [ref], lambda k, t, c, a: {"ancla": ancla})


def fijar_comentario(d, ref, texto):
    texto = (texto or "").strip()
    return _editar(d, [ref], lambda k, t, c, a: {"comentario": texto or None})


def _marcadores(s, texto, color, quitar):
    """La función que cambia los marcadores de un trozo o una foto."""
    if s is not None:
        s = round(_numero(s, "s"), 3)
        if s < 0:
            raise ErrorEdicion("s: el instante del marcador debe ser 0 o más")
    elif not quitar:
        raise ErrorEdicion("falta s: en qué segundo va el marcador")
    if (malo := mod_marcadores.invalido([{"s": s or 0, **{k: v for k, v in (("texto", texto), ("color", color)) if v is not None}}])):
        raise ErrorEdicion(malo)

    def nuevos(t):
        hay = t.get("marcadores")
        if quitar:
            if s is not None and not mod_marcadores.en(hay, s):
                raise ErrorEdicion(f"no hay ningún marcador en {s:g} s")
            return mod_marcadores.quitar(hay, s) or None
        res = mod_marcadores.poner(hay, s, texto, color)
        if len(res) > mod_marcadores.MAX:
            raise ErrorEdicion(f"ya hay {mod_marcadores.MAX} marcadores, el máximo")
        return res
    return nuevos


def marcador(d, ref, s=None, texto=None, color=None, quitar=False):
    """Pone, cambia o quita un marcador en el segundo `s` del original del clip `ref` (con `quitar` y sin `s`, todos)."""
    nuevos = _marcadores(s, texto, color, quitar)

    def mutar(k, t, c, a):
        if not quitar and not t["entrada_s"] - 0.05 <= s <= t["salida_s"] + 0.05:
            raise ErrorEdicion(f"{ref_de(_partir(ref)[0], t)}: el marcador ({s:g}) debe estar dentro del trozo ({t['entrada_s']:g}–{t['salida_s']:g})")
        return {"marcadores": nuevos(t)}
    return _editar(d, [ref], mutar)


def foto_marcador(d, sid, archivo, s=None, texto=None, color=None, quitar=False):
    """Lo mismo en una foto; `s` son los segundos desde que aparece."""
    return _efectos_de_fotos(d, sid, archivo, {"marcadores": _marcadores(s, texto, color, quitar)})


def _numero(x, que):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        raise ErrorEdicion(f"{que}: debe ser un número, no {x!r}")
    return x


def fijar_volumen(d, refs, db):
    """Volumen del sonido propio de los trozos, de −30 a 0 dB (0 = sin cambio: se quita el campo)."""
    db = _numero(db, "volumen")
    if not elecciones.VOLUMEN_MIN_DB <= db <= 0:
        raise ErrorEdicion(f"volumen: {db:g} dB fuera de rango (de {elecciones.VOLUMEN_MIN_DB:g} a 0)")
    return _editar(d, refs, lambda k, t, c, a: {"volumen_db": db or None})


def _puntos(puntos):
    if not puntos:
        return None
    if error := mod_volumen.invalidos(puntos):
        raise ErrorEdicion(error)
    return mod_volumen.limpios(puntos)


def volumen_puntos(d, refs, puntos):
    """El volumen del sonido propio a lo largo del clip: `puntos`, [[segundo del original, dB]] (ver volumen.py); vacío o None, siempre igual."""
    limpios = _puntos(puntos)
    return _editar(d, refs, lambda k, t, c, a: {"volumen_puntos": limpios})


def _lo_que_piden(d, sid, seg, tramo):
    """Cuánto tendría que durar la música para lo que hay elegido en el segmento, en s."""
    api, dura, compas = Api(d), tramo["fin_s"] - tramo["inicio_s"], tramo["compas_s"]
    if seg.get("tipo") == "fotos":
        f = api.api_fotos(sid)
        if not f["fotos"]:
            raise ErrorEdicion(f"{sid}: no hay fotos elegidas")
        return (len(f["fotos"]) - 1) * f["compases_por_foto"] * compas + max(FOTO_FINAL_S, compas)
    r = elecciones.componer(elecciones.cargar(d, sid) or [], tramo, cat.cargar(d), elecciones.voces_del_proyecto(d))
    if not r["tomas"]:
        raise ErrorEdicion(f"{sid}: no hay clips elegidos")
    return dura - r["falta_s"] + r["sobra_s"]


def musica(d, sid, cambios):
    """La música de un segmento. `cambios`:
      duracion_s   cuánto dura: el tramo se alarga o se acorta por compases, saltando donde menos se nota (a_medida.py). "clips": lo que pida lo que
                   hay elegido en el segmento. None: el tramo entero
      puntos       su volumen a lo largo del segmento, [[segundo desde que empieza, dB]] (volumen.py); None: siempre igual"""
    if not isinstance(cambios, dict) or not cambios or set(cambios) - {"duracion_s", "puntos"}:
        raise ErrorEdicion("música: di cuánto dura (duracion_s) o su volumen (puntos)")
    seg = next((s for s in proyecto.cargar(d).get("segmentos") or () if s.get("id") == sid), None)
    actual = elecciones.cargar_musica_estudio(d)["segmentos"].get(sid)
    if seg is None or not actual:
        raise ErrorEdicion(f"no hay ningún segmento «{sid}»" if seg is None else f"{sid}: aún no tiene música")
    nuevo, avisos = json.loads(json.dumps(actual)), []
    tr = nuevo["tramo"]
    if "puntos" in cambios:
        nuevo.pop("puntos", None)
        if p := _puntos(cambios["puntos"]):
            nuevo["puntos"] = p
    if "duracion_s" in cambios:
        quiere = cambios["duracion_s"]
        tr.pop("saltos", None)
        if quiere is not None:
            try:
                e = mod_musica.buscar(mod_musica.cargar(d), nuevo["cancion"])
                entero = mod_musica.tramo(e, tr["inicio_s"], tr["fin_s"])
                if quiere == "clips":
                    quiere = _lo_que_piden(d, sid, seg, entero)
                quiere = _num(quiere, "duracion_s")
                if not entero["compas_s"] <= quiere <= DURA_MUSICA_MAX_S:
                    raise ErrorEdicion(f"la música puede durar de {entero['compas_s']:.0f} a {DURA_MUSICA_MAX_S:.0f} s")
                r = a_medida.buscar(e, tr["inicio_s"], tr["fin_s"], quiere)
                if r["saltos"]:
                    tr["saltos"] = r["saltos"]
                    a_medida.preparar(d, a_medida.entrada(d, e, tr["inicio_s"], tr["fin_s"], r["saltos"]))
                    if r["nota"] > a_medida.SE_NOTA:
                        avisos.append("Puede notarse el salto: prueba con otra duración o con otro tramo")
            except (ValueError, RuntimeError, OSError, ErrorApi) as x:
                raise ErrorEdicion(str(x)) from None
    lote = lote_actual()
    if nuevo == actual:
        return {"lote": lote, "cambios": [], "avisos": avisos}
    if tr != actual["tramo"]:
        nuevo["auto"] = False

    def hacer():
        me = elecciones.cargar_musica_estudio(d)
        me["segmentos"][sid] = nuevo
        elecciones.guardar_musica_estudio(d, me)
    con_lote(d, [os.path.join(elecciones.DIR_ESTUDIO, elecciones.MUSICA_ESTUDIO)], hacer, lote=lote)
    dura = lambda m: round(a_medida.duracion(m["tramo"]["inicio_s"], m["tramo"]["fin_s"], m["tramo"].get("saltos")), 2)
    campos = {k: {"antes": a, "despues": n} for k, a, n in (("duracion_s", dura(actual), dura(nuevo)), ("puntos", actual.get("puntos"), nuevo.get("puntos"))) if a != n}
    return {"lote": lote, "cambios": [{"ref_antes": sid, "ref": sid, "campos": campos}] if campos else [], "avisos": avisos}


def fijar_duck(d, refs, db):
    """Cuánto baja la música bajo la voz de los trozos: −20, −14 (el de siempre: se quita el campo) o 0."""
    db = _numero(db, "duck")
    if db not in elecciones.DUCKS_DB:
        raise ErrorEdicion(f"duck: {db:g} dB no válido (uno de {', '.join(str(x) for x in elecciones.DUCKS_DB)})")
    return _editar(d, refs, lambda k, t, c, a: {"duck_db": None if db == -14 else db})


def fijar_fundidos(d, refs, entrada_s=None, salida_s=None):
    """Fundido del sonido propio al entrar y/o al salir, de 0 a 1 s (0 = el de siempre: se quita el campo).
    Lo que no se da no se toca."""
    nuevos = _fundidos((("fundido_entrada_s", entrada_s), ("fundido_salida_s", salida_s)),
                       elecciones.FUNDIDO_MAX_S, "fundidos")
    return _editar(d, refs, lambda k, t, c, a: dict(nuevos))


def _fundidos(nuevos_por_campo, maximo, que, faltan="entrada_s, salida_s o los dos"):
    """{campo: valor redondeado o None si es 0}, con cada valor entre 0 y `maximo` s. Lo que es None no se toca."""
    nuevos = {}
    for campo, v in nuevos_por_campo:
        if v is None:
            continue
        v = _numero(v, campo)
        if not 0 <= v <= maximo:
            raise ErrorEdicion(f"{campo}: {v:g} s fuera de rango (de 0 a {maximo:g})")
        nuevos[campo] = round(v, 3) or None
    if not nuevos:
        raise ErrorEdicion(f"{que}: da {faltan}")
    return nuevos


def _nivel(nivel_db):
    nivel_db = _numero(nivel_db, "nivel_db")
    if not elecciones.NIVEL_MIN_DB <= nivel_db <= 0:
        raise ErrorEdicion(f"nivel_db: {nivel_db:g} dB fuera de rango (de {elecciones.NIVEL_MIN_DB:g} a 0)")
    return nivel_db


def sonido(d, refs, modo, nivel_db=None):
    """Qué se oye del clip: «mudo», «ambiente» (el audio de la toma entera, a `nivel_db` de la música; por defecto
    −12) o «voz» (la frase con el ducking de siempre). «voz» y «mudo» son el interruptor `voz` (activado o no) y no
    dejan campo `sonido` ni `nivel_db`; «ambiente» deja `sonido: "ambiente"` con `voz` apagada, y `nivel_db` solo si
    no es el de por defecto (sin `nivel_db` se respeta el que hubiera). `nivel_db` solo vale con «ambiente»."""
    if modo not in elecciones.SONIDOS:
        raise ErrorEdicion(f"sonido no válido: {modo!r} ({', '.join(elecciones.SONIDOS)})")
    if nivel_db is not None and modo != "ambiente":
        raise ErrorEdicion("nivel_db solo vale con el sonido «ambiente»")
    if nivel_db is not None:
        nivel_db = _nivel(nivel_db)

    def mutar(k, t, ctx, avisos):
        nuevos = {"voz": modo == "voz", "sonido": "ambiente" if modo == "ambiente" else None}
        if modo != "ambiente":
            nuevos["nivel_db"] = None
        elif nivel_db is not None:
            nuevos["nivel_db"] = None if nivel_db == elecciones.NIVEL_DEFECTO_DB else nivel_db
        return nuevos
    return _editar(d, refs, mutar)


def _zoom_pct(pct):
    pct = _numero(pct, "pct")
    if not elecciones.ZOOM_PCT_MIN <= pct <= elecciones.ZOOM_PCT_MAX:
        raise ErrorEdicion(f"pct: {pct:g} % fuera de rango (de {elecciones.ZOOM_PCT_MIN:g} a "
                           f"{elecciones.ZOOM_PCT_MAX:g})")
    return round(pct, 3)


def _zoom_campos(modo, pct, ninguno_es_nada):
    """{zoom, zoom_pct} que deja la orden de zoom (None = se quita el campo). En un vídeo «ninguno» es el de por
    defecto y se quita; en una foto no (sin `zoom` hace el zoom lento de siempre)."""
    if modo not in elecciones.ZOOMS:
        raise ErrorEdicion(f"zoom no válido: {modo!r} ({', '.join(elecciones.ZOOMS)})")
    if pct is not None and modo == "ninguno":
        raise ErrorEdicion("pct solo vale con acercar o alejar")
    campos = {"zoom": None if modo == "ninguno" and ninguno_es_nada else modo}
    if modo == "ninguno":
        campos["zoom_pct"] = None
    elif pct is not None:
        pct = _zoom_pct(pct)
        campos["zoom_pct"] = None if pct == elecciones.ZOOM_PCT_DEFECTO else pct
    return campos


def zoom(d, refs, modo, pct=None):
    """Zoom lento de la imagen del clip: «ninguno» (se quitan `zoom` y `zoom_pct`), «acercar» o «alejar», con `pct`
    (de 2 a 20, por defecto 8): lo que cambia la escala entre el principio y el final de la toma. Sin `pct` se
    respeta el que tuviera el trozo."""
    campos = _zoom_campos(modo, pct, True)
    return _editar(d, refs, lambda k, t, c, a: dict(campos))


CORTE = "corte"              # «transicion» que quita la que hubiera


def _fundidos_imagen(entrada_s, salida_s, encadenado_s, transicion=None, foto=False):
    """Los campos de los fundidos de imagen que cambian. Un clip entra desde negro o encadenado con el anterior, no de las dos
    formas: poner una quita la otra. `transicion`: cómo pasa del anterior a este (encadenado.TRANSICIONES), o «corte» para quitarla;
    sin decir cuánto dura, conserva lo que duraba (`encadenado_s` es entonces una función del trozo; ver `_resolver`)."""
    if transicion is not None and transicion != CORTE and (malo := mod_encadenado.invalida(transicion, foto)):
        raise ErrorEdicion(f"{malo} o {CORTE}")
    if entrada_s and (encadenado_s or transicion not in (None, CORTE)):
        raise ErrorEdicion("fundido de imagen: entra desde negro (entrada_s) o encadenado con el anterior (encadenado_s), no los dos")
    if transicion == CORTE:
        if encadenado_s:
            raise ErrorEdicion("transicion: un corte no dura nada (encadenado_s)")
        encadenado_s = 0
    elif transicion is not None and encadenado_s is not None and not encadenado_s:
        raise ErrorEdicion("transicion: tiene que durar algo (encadenado_s)")
    if transicion not in (None, CORTE) and encadenado_s is None:
        nuevos = _fundidos((("fundido_img_salida_s", salida_s),), elecciones.FUNDIDO_IMG_MAX_S, "") if salida_s is not None else {}
        nuevos["encadenado_s"] = lambda t: mod_encadenado.de(t) or mod_encadenado.DURA_S
    else:
        nuevos = _fundidos((("fundido_img_entrada_s", entrada_s), ("fundido_img_salida_s", salida_s), ("encadenado_s", encadenado_s)),
                       elecciones.FUNDIDO_IMG_MAX_S, "fundido de imagen", "entrada_s, salida_s, encadenado_s o transicion")
    if nuevos.get("encadenado_s"):
        nuevos["fundido_img_entrada_s"] = None
    elif nuevos.get("fundido_img_entrada_s"):
        nuevos["encadenado_s"] = None
    if "encadenado_s" in nuevos and not nuevos["encadenado_s"]:
        nuevos["transicion"] = None
    elif transicion is not None:
        nuevos["transicion"] = None if transicion == "disolver" else transicion
    return nuevos


def _resolver(campos, t):
    """`campos` con lo que depende de lo que ya tenía el trozo o la foto `t`."""
    return {k: v(t) if callable(v) else v for k, v in campos.items()}


def fundido_imagen(d, refs, entrada_s=None, salida_s=None, encadenado_s=None, transicion=None):
    """Fundido de la imagen del clip desde negro al entrar y/o hacia negro al salir, o encadenado con la del clip anterior, de 0 a
    1 s (0 quita el campo). `transicion`: cómo se pasa del anterior a este. Lo que no se da no se toca."""
    nuevos = _fundidos_imagen(entrada_s, salida_s, encadenado_s, transicion)
    return _editar(d, refs, lambda k, t, c, a: _resolver(nuevos, t))


# --- corrección de color y de sonido -------------------------------------------------------------------------------

def _pixeles_de(d, idx, archivo, rango=None, giro=False):
    """Los píxeles, en pequeño, de un clip (los de su proxy entre `rango`) o de una foto, para medir su color."""
    e = idx.get(archivo)
    if e is None:
        raise ErrorEdicion(f"«{archivo}» no está en el catálogo")
    try:
        if e.get("tipo") == "foto":
            return corregidos.pixeles(e["ruta"])
        rel = elecciones._proxy(d, e)
        if not rel:
            raise ErrorEdicion(f"«{archivo}» no tiene proxy: no se puede medir su color")
        return corregidos.pixeles(os.path.join(d, rel), rango[0], rango[1])
    except (RuntimeError, OSError) as x:
        raise ErrorEdicion(f"«{archivo}»: {x}") from None


def _color_y_rango(d, ref):
    """(archivo, (entrada, salida) o None si es una foto, corrección de color o None) de `ref`."""
    if "@" in ref:
        sid, archivo, entrada = _partir(ref)
        ts = _trozos(d, sid)
        t = ts[_buscar(ts, ref, sid, archivo, entrada)]
        return t["archivo"], (t["entrada_s"], t["salida_s"]), t.get("color")
    sid, _, archivo = ref.partition("/")
    if not archivo:
        raise ErrorEdicion(f"ref no válida: {ref!r}")
    try:
        return archivo, None, (Api(d).api_fotos(sid)["efectos"].get(archivo) or {}).get("color")
    except ErrorApi as x:
        raise ErrorEdicion(str(x)) from None


def color_de(d, ref):
    """La corrección de color del clip o de la foto de `ref` ({} sin ella)."""
    return _color_y_rango(d, ref)[2] or {}


def _medida_de(d, idx, ref):
    """La estadística de color del clip o de la foto de `ref`, con su propia corrección puesta: a la que se igualan otros."""
    archivo, rango, c = _color_y_rango(d, ref)
    px = _pixeles_de(d, idx, archivo, rango)
    try:
        m = mod_color.medir(px, mod_color.con_lut(d, c))
    except (ValueError, OSError) as x:
        raise ErrorEdicion(str(x)) from None
    if m is None:
        raise ErrorEdicion(f"{ref}: es casi todo negro y no se puede medir su color")
    return m


SIN_BALANCE = ("tonos", "colores", "look", "look_pct", "lut", "lut_pct") + mod_color.FUERA_DE_LUT


def _color_nuevo(d, cambios, quitar, auto, igualar):
    """Comprueba que se pide una sola cosa y devuelve `nuevo(actual, pixeles) -> corrección`; `pixeles` es una función."""
    if sum((cambios is not None, bool(quitar), bool(auto), igualar is not None)) != 1:
        raise ErrorEdicion("color: da una sola cosa: cambios, quitar, auto o igualar")
    if quitar:
        return lambda actual, pixeles: {}
    if cambios is not None:
        if not isinstance(cambios, dict) or not cambios:
            raise ErrorEdicion("color: los cambios deben ser un objeto {campo: valor}, no vacío")
        if cambios.get("lut") is not None:
            try:
                mod_color.traer_lut(d, cambios["lut"])
            except (ValueError, OSError) as x:
                raise ErrorEdicion(str(x)) from None

        def fundir(actual, pixeles):
            try:
                return mod_color.fundir(actual, cambios)
            except ValueError as x:
                raise ErrorEdicion(str(x)) from None
        return fundir
    idx = elecciones.indice(cat.cargar(d))
    ref = _medida_de(d, idx, igualar) if igualar is not None else None

    def medido(actual, pixeles):
        px = pixeles(idx)
        if ref is not None:
            c = mod_color.igualar(px, ref)
        else:
            m = mod_color.medir(px)
            if m is None:
                raise ErrorEdicion("es casi todo negro: no hay nada que ajustar")
            c = mod_color.auto(m)
        # lo que no es balance (aspecto, LUT, viñeta, nitidez…) lo eligió Arturo: se queda
        return mod_color.limpio({**{k: v for k, v in (actual or {}).items() if k in SIN_BALANCE}, **c})
    return medido


def color(d, refs, cambios=None, quitar=False, auto=False, igualar=None):
    """Corrección de color de uno o varios clips (ver color.py). `cambios`: {campo: valor, o None para quitarlo}, encima de lo que
    tuviera cada uno; `quitar`: todo fuera; `auto`: exposición, contraste y blancos medidos en el propio clip; `igualar`: la
    ref de otro clip o foto a cuyo color se acercan."""
    nuevo = _color_nuevo(d, cambios, quitar, auto, igualar)

    def mutar(k, t, ctx, avisos):
        c = nuevo(t.get("color"), lambda idx: _pixeles_de(d, idx, t["archivo"], (t["entrada_s"], t["salida_s"])))
        return {"color": c or None} if c or "color" in t else None
    return _editar(d, refs, mutar)


def seguir_zona(d, ref, zona=1, desde_s=None, quieta=False):
    """Hace que la zona de color número `zona` del clip vaya detrás de lo que tiene dentro en el segundo `desde_s` del original (None: la mitad
    del clip), o la deja `quieta`."""
    from . import seguir

    def mutar(k, t, ctx, avisos):
        r = ref_de(ctx[k][0], t)
        zonas = [dict(z) for z in (t.get("color") or {}).get("zonas") or ()]
        if not 1 <= zona <= len(zonas):
            raise ErrorEdicion(f"{r}: no tiene la zona {zona}" + (f" (tiene {len(zonas)})" if zonas else "; ponla antes con «trozo color --zona»"))
        z = zonas[zona - 1]
        z.pop("sigue", None)
        if not quieta:
            if z["forma"] == "degradado":
                raise ErrorEdicion(f"{r}: un degradado no sigue a nada: usa un círculo o un rectángulo")
            s = (t["entrada_s"] + t["salida_s"]) / 2 if desde_s is None else desde_s
            if not t["entrada_s"] <= s <= t["salida_s"]:
                raise ErrorEdicion(f"{r}: --desde tiene que caer dentro del clip ({t['entrada_s']:g}–{t['salida_s']:g})")
            try:
                x = seguir.ruta(d, elecciones.indice(cat.cargar(d))[t["archivo"]], t, z, s)
            except (RuntimeError, OSError, ValueError) as error:
                raise ErrorEdicion(f"{r}: no se pudo seguir: {error}") from None
            z["sigue"] = x["sigue"]
            a, b = x["perdido"]
            if a is not None or b is not None:
                avisos.append(f"{r}: se pierde de vista " + " y ".join(p for p in (f"antes de {a:g} s" if a is not None else "", f"después de {b:g} s" if b is not None else "") if p) + ": ahí la zona se queda quieta")
        return {"color": {**t["color"], "zonas": zonas}}
    return _editar(d, [ref], mutar)


def foto_color(d, sid, archivos, cambios=None, quitar=False, auto=False, igualar=None):
    """Como `color`, para una o varias fotos del segmento."""
    nuevo = _color_nuevo(d, cambios, quitar, auto, igualar)

    def mutar(datos, idx):
        for a in _fotos_de(d, sid, archivos, idx):
            actual = dict(datos["efectos"].get(a) or {})
            c = nuevo(actual.get("color"), lambda i, a=a: _pixeles_de(d, i, a))
            for k in ("grano", "parpadeo"):        # solo de los clips (ver color.filtros_foto)
                c.pop(k, None)
            for z in c.get("zonas") or ():
                z.pop("sigue", None)
            actual.pop("color", None)
            datos["efectos"][a] = {**actual, "color": c} if c else actual
    return _editar_fotos(d, sid, mutar)


def _titulo_nuevo(actual, cambios, quitar):
    """El título que queda al poner `cambios` ({campo: valor, o None para quitarlo}) sobre `actual`; None si no queda texto."""
    if (cambios is None) == (not quitar):
        raise ErrorEdicion("título: da una sola cosa: cambios o quitar")
    if quitar:
        return None
    if not (isinstance(cambios, dict) and cambios):
        raise ErrorEdicion("título: los cambios deben ser un objeto {campo: valor}, no vacío")
    t = {k: v for k, v in {**(actual or {}), **cambios}.items() if v is not None}
    if not str(t.get("texto") or "").strip():
        if "texto" in cambios:
            return None
        raise ErrorEdicion("título: falta el texto")
    error = mod_titulos.invalido(t)
    if error:
        raise ErrorEdicion(error)
    return mod_titulos.limpio(t) or None


def titulo(d, refs, cambios=None, quitar=False):
    """El texto sobre la imagen de uno o varios clips (ver titulos.py). `cambios`: {campo: valor, o None para quitarlo}, encima de lo
    que tuviera cada uno (sin texto, se quita entero); `quitar`: fuera."""
    def mutar(k, t, ctx, avisos):
        n = _titulo_nuevo(t.get("titulo"), cambios, quitar)
        return {"titulo": n} if n or "titulo" in t else None
    return _editar(d, refs, mutar)


def recuadro(d, refs, cambios=None, quitar=False):
    """Otro vídeo o una foto en pequeño sobre la imagen del clip (ver recuadro.py). `cambios`: {campo: valor, o None para quitarlo},
    encima de lo que tuviera cada uno; al cambiar de archivo se empieza por su principio si no se dice otra entrada. `quitar`: fuera."""
    if (cambios is None) == (not quitar):
        raise ErrorEdicion("recuadro: da una sola cosa: cambios o quitar")
    if quitar:
        return _editar(d, refs, lambda k, t, c, a: {"recuadro": None})
    if not (isinstance(cambios, dict) and cambios):
        raise ErrorEdicion("recuadro: los cambios deben ser un objeto {campo: valor}, no vacío")
    idx = elecciones.indice(cat.cargar(d))

    def mutar(k, t, ctx, avisos):
        antes = dict(t.get("recuadro") or {})
        if cambios.get("archivo") and cambios["archivo"] != antes.get("archivo"):
            antes.pop("entrada_s", None)
        r = {k: v for k, v in {**antes, **cambios}.items() if v is not None}
        if error := mod_recuadro.invalido(r):
            raise ErrorEdicion(error)
        e = idx.get(r["archivo"])
        if e is None or e.get("tipo") not in ("video", "foto"):
            raise ErrorEdicion(f"recuadro: «{r['archivo']}» no está en el catálogo")
        if e["tipo"] == "foto":
            r.pop("entrada_s", None)
        elif e.get("duracion_s"):
            queda = e["duracion_s"] - r.get("entrada_s", 0)
            if queda < mod_recuadro.DURA_MIN:
                raise ErrorEdicion(f"recuadro: «{r['archivo']}» dura {e['duracion_s']:g} s; no se puede empezar en {r.get('entrada_s', 0):g}")
            x, y = mod_recuadro.ventana(r, mod_velocidad.largo(t))
            if queda < y - x - 0.05:
                avisos.append(f"{ref_de(ctx[k][0], t)}: el vídeo del recuadro se acaba a los {queda:.1f} s y se va antes que el clip")
        return {"recuadro": mod_recuadro.limpio(r)}
    return _editar(d, refs, mutar)


def _narracion_nueva(d, actual, cambios, quitar):
    """La voz en off que queda al poner `cambios` sobre `actual`; None si se quita."""
    if (cambios is None) == (not quitar):
        raise ErrorEdicion("voz en off: da una sola cosa: cambios o quitar")
    if quitar:
        return None
    if not (isinstance(cambios, dict) and cambios):
        raise ErrorEdicion("voz en off: los cambios deben ser un objeto {campo: valor}, no vacío")
    antes = dict(actual or {})
    if cambios.get("archivo") and cambios["archivo"] != antes.get("archivo"):
        antes.pop("entrada_s", None)
        antes.pop("dura_s", None)
    n = {k: v for k, v in {**antes, **cambios}.items() if v is not None}
    if not n.get("archivo"):
        raise ErrorEdicion("voz en off: aquí no hay ninguna; di qué audio poner")
    try:
        largo = mod_narracion.duracion(mod_narracion.ruta(d, n["archivo"]))
        n.setdefault("dura_s", largo)
        if error := mod_narracion.invalido(n):
            raise ErrorEdicion(error)
    except ValueError as x:
        raise ErrorEdicion(str(x)) from None
    queda = largo - n.get("entrada_s", 0)
    if queda < mod_narracion.DURA_MIN:
        raise ErrorEdicion(f"voz en off: «{n['archivo']}» dura {largo:.1f} s; no se puede empezar en {n['entrada_s']:g}")
    n["dura_s"] = min(n["dura_s"], queda)
    return mod_narracion.limpio(n)


def narracion(d, ref, cambios=None, quitar=False):
    """La voz en off que empieza en un clip (ver narracion.py). `cambios`: {campo: valor, o None para quitarlo}, encima de lo que
    tuviera; al cambiar de archivo suena entero si no se dice otra cosa. `quitar`: fuera (la grabación se queda en su carpeta)."""
    def mutar(k, t, ctx, avisos):
        return {"narracion": _narracion_nueva(d, t.get("narracion"), cambios, quitar)}
    refs = [ref] if isinstance(ref, str) else list(ref)
    if len(refs) != 1 and not quitar:
        raise ErrorEdicion("voz en off: elige un solo clip o una sola foto")
    return _editar(d, refs, mutar)


def foto_narracion(d, sid, archivos, cambios=None, quitar=False):
    """Como `narracion`, para una foto del segmento."""
    if not quitar and not isinstance(archivos, str) and len(archivos) != 1:
        raise ErrorEdicion("voz en off: elige un solo clip o una sola foto")

    def mutar(datos, idx):
        for a in _fotos_de(d, sid, archivos, idx):
            actual = dict(datos["efectos"].get(a) or {})
            n = _narracion_nueva(d, actual.pop("narracion", None), cambios, quitar)
            datos["efectos"][a] = {**actual, "narracion": n} if n else actual
    return _editar_fotos(d, sid, mutar)


def foto_titulo(d, sid, archivos, cambios=None, quitar=False):
    """Como `titulo`, para una o varias fotos del segmento."""
    def mutar(datos, idx):
        for a in _fotos_de(d, sid, archivos, idx):
            actual = dict(datos["efectos"].get(a) or {})
            n = _titulo_nuevo(actual.pop("titulo", None), cambios, quitar)
            datos["efectos"][a] = {**actual, "titulo": n} if n else actual
    return _editar_fotos(d, sid, mutar)


def frase(d, fid, texto):
    """Corrige lo que se dice en una frase (lo que sale en los subtítulos). Un texto vacío vuelve al de la transcripción."""
    if not isinstance(fid, str) or not isinstance(texto, str):
        raise ErrorEdicion("frase: hacen falta su id y el texto")
    api, lote = Api(d), lote_actual()
    api.lotes = False
    antes = next((f for f in voces.cargar_frases(d) if f.get("id") == fid), None)
    if antes is None:
        raise ErrorEdicion(f"no hay ninguna frase «{fid}»")

    def hacer():
        estado, r = api.guardar_frase(fid, {"texto": texto})
        if estado != 200:
            raise ErrorEdicion(r.get("errores") or [f"error {estado}"])
        return r["frase"]["texto"]
    nuevo = con_lote(d, ["frases.json"], hacer, lote=lote)
    cambio = {"ref_antes": fid, "ref": fid, "campos": {"texto": {"antes": antes.get("texto", ""), "despues": nuevo}}}
    return {"lote": lote, "cambios": [cambio] if nuevo != antes.get("texto", "") else [], "avisos": []}


def subtitulos(d, on):
    """Pone o quita los subtítulos de las voces sobre la imagen, en todo el montaje (`subtitulos` en proyecto.json)."""
    if not isinstance(on, bool):
        raise ErrorEdicion("subtítulos: di si se ponen o se quitan")
    return _del_montaje(d, "subtitulos", lambda antes: on or None, lambda v: v is True)


def _del_montaje(d, campo, nuevo, ensena=lambda v: v):
    """Cambia un campo de proyecto.json que es del montaje entero: `nuevo`(lo que hay) da su valor, o None para quitarlo. `ensena`: cómo sale en los cambios."""
    lote, p = lote_actual(), proyecto.cargar(d)
    antes = p.get(campo)
    despues = nuevo(antes)

    def hacer():
        p = proyecto.cargar(d)
        p.pop(campo, None)
        if despues is not None:
            p[campo] = despues
        proyecto.guardar(d, p)
    if despues == antes:
        return {"lote": lote, "cambios": [], "avisos": []}
    con_lote(d, ["proyecto.json"], hacer, lote=lote)
    return {"lote": lote, "cambios": [{"ref_antes": campo, "ref": campo, "campos": {campo: {"antes": ensena(antes), "despues": ensena(despues)}}}], "avisos": []}


def mezcla(d, cambios):
    """El nivel de la música, las voces y el ambiente en todo el montaje (ver mezcla.py). `cambios`: {pista: dB, o None para dejarla como sale}."""
    if not (isinstance(cambios, dict) and cambios):
        raise ErrorEdicion("mezcla: di qué pista cambiar")

    def nuevo(antes):
        try:
            return mod_mezcla.fundir(mod_mezcla.limpia(antes), cambios) or None
        except ValueError as x:
            raise ErrorEdicion(str(x)) from None
    return _del_montaje(d, "mezcla", nuevo)


def bandas(d, valor):
    """Las bandas de cine de todo el montaje: `valor` es la proporción de lo que se ve (una de mezcla.BANDAS), o None para quitarlas."""
    if valor is not None and not mod_mezcla.banda_valida(valor):
        raise ErrorEdicion(f"bandas: vale {', '.join(f'{b:g}' for b in mod_mezcla.BANDAS)}, o nada para quitarlas")
    return _del_montaje(d, "bandas", lambda antes: valor)


def color_montaje(d, cambios=None, quitar=False):
    """El color que va encima del de cada clip y cada foto, en todo el montaje (ver color.con_montaje). `cambios`: {campo: valor, o None para
    quitarlo}, encima de lo que hubiera; `quitar`: todo fuera."""
    if isinstance(cambios, dict) and (raros := sorted(k for k in set(cambios) - set(mod_color.MONTAJE) if cambios[k] is not None)):
        raise ErrorEdicion(f"color: {', '.join(raros)} se pone clip a clip, no en todo el montaje")
    if isinstance(cambios, dict):
        cambios = {k: v for k, v in cambios.items() if k in mod_color.MONTAJE}
    nuevo = _color_nuevo(d, cambios, quitar, False, None)
    return _del_montaje(d, "color", lambda antes: nuevo(mod_color.del_montaje(antes), None) or None)


def optica(d, refs, cambios=None, quitar=False):
    """Estabilizar y enderezar el gran angular de uno o varios clips (ver optica.py). `cambios`: {campo: valor, o None para
    quitarlo}; `quitar`: todo fuera."""
    if (cambios is None) == (not quitar):
        raise ErrorEdicion("optica: da una sola cosa: cambios o quitar")
    if cambios is not None and not (isinstance(cambios, dict) and cambios):
        raise ErrorEdicion("optica: los cambios deben ser un objeto {campo: valor}, no vacío")

    def mutar(k, t, ctx, avisos):
        try:
            o = {} if quitar else mod_optica.fundir(t.get("optica"), cambios)
        except ValueError as x:
            raise ErrorEdicion(str(x)) from None
        return {"optica": o or None} if o or "optica" in t else None
    return _editar(d, refs, mutar)


def _encuadre_nuevo(actual, cambios, quitar):
    if (cambios is None) == (not quitar):
        raise ErrorEdicion("encuadre: da una sola cosa: cambios o quitar")
    if cambios is not None and not (isinstance(cambios, dict) and cambios):
        raise ErrorEdicion("encuadre: los cambios deben ser un objeto {campo: valor}, no vacío")
    try:
        return {} if quitar else mod_encuadre.fundir(actual, cambios)
    except ValueError as x:
        raise ErrorEdicion(str(x)) from None


def encuadre(d, refs, cambios=None, quitar=False):
    """Ampliar, mover y girar la imagen de uno o varios clips, su fondo y el movimiento de un encuadre a otro (ver encuadre.py).
    `cambios`: {campo: valor, o None para quitarlo}; `hasta` admite solo lo que cambia del encuadre final."""
    if isinstance(cambios, dict) and cambios.get("sigue") and len(refs) != 1:
        raise ErrorEdicion("encuadre: lo que se sigue es de un solo clip")

    def mutar(k, t, ctx, avisos):
        e = _encuadre_nuevo(t.get("encuadre"), cambios, quitar)
        return {"encuadre": e or None} if e or "encuadre" in t else None
    return _editar(d, refs, mutar)


def seguir_encuadre(d, ref, x, y, tam=20, desde_s=None, escala=None):
    """Hace que el encuadre del clip vaya detrás de lo que hay en (x, y), en % de lo que se ve desde arriba a la izquierda, en el segundo `desde_s`
    del original (None: la mitad del clip). `tam`: lo que ocupa, en % del alto. Si no estaba ampliado, se amplía a `escala` (o ESCALA_SEGUIR):
    sin que sobre imagen no hay por dónde moverse."""
    from . import seguir
    if not (0 <= x <= 100 and 0 <= y <= 100 and 2 <= tam <= 100):
        raise ErrorEdicion("seguir: x e y van de 0 a 100, y el tamaño, de 2 a 100")

    def mutar(k, t, ctx, avisos):
        r = ref_de(ctx[k][0], t)
        s = (t["entrada_s"] + t["salida_s"]) / 2 if desde_s is None else desde_s
        if not t["entrada_s"] <= s <= t["salida_s"]:
            raise ErrorEdicion(f"{r}: --desde tiene que caer dentro del clip ({t['entrada_s']:g}–{t['salida_s']:g})")
        try:
            q = seguir.camara(d, elecciones.indice(cat.cargar(d))[t["archivo"]], t, {"forma": "circulo", "x": x, "y": y, "ancho": tam * 9 / 16, "alto": tam}, s)
        except (RuntimeError, OSError, ValueError) as error:
            raise ErrorEdicion(f"{r}: no se pudo seguir: {error}") from None
        a, b = q["perdido"]
        if a is not None or b is not None:
            avisos.append(f"{r}: se pierde de vista " + " y ".join(p for p in (f"antes de {a:g} s" if a is not None else "", f"después de {b:g} s" if b is not None else "") if p) + ": ahí el encuadre se queda quieto")
        actual = t.get("encuadre") or {}
        amplia = escala or max(actual.get("escala", 100), ESCALA_SEGUIR)
        return {"encuadre": _encuadre_nuevo(actual, {"sigue": q["sigue"], "escala": amplia}, False)}
    return _editar(d, [ref], mutar)


ESCALA_SEGUIR = 140


def foto_encuadre(d, sid, archivos, cambios=None, quitar=False):
    """Como `encuadre`, para una o varias fotos del segmento."""
    if isinstance(cambios, dict) and cambios.get("sigue"):
        raise ErrorEdicion("en una foto no hay nada que seguir")
    def mutar(datos, idx):
        for a in _fotos_de(d, sid, archivos, idx):
            actual = dict(datos["efectos"].get(a) or {})
            e = _encuadre_nuevo(actual.pop("encuadre", None), cambios, quitar)
            datos["efectos"][a] = {**actual, "encuadre": e} if e else actual
    return _editar_fotos(d, sid, mutar)


def audio(d, refs, cambios=None, quitar=False, preset=None, bajar=None):
    """Corrección del sonido propio de uno o varios clips (ver audio.py). `cambios`: {campo: valor, o None para quitarlo};
    `preset`: uno de audio.PRESETS (sustituye lo que hubiera, menos los trozos bajados); `quitar`: todo fuera; `bajar`: [desde_s, hasta_s, db], un trozo
    del vídeo que suena más bajo, además de los que ya haya."""
    if sum((cambios is not None, bool(quitar), preset is not None, bajar is not None)) != 1:
        raise ErrorEdicion("audio: da una sola cosa: cambios, preset, bajar o quitar")
    if preset is not None and preset not in mod_audio.PRESETS:
        raise ErrorEdicion(f"audio: no existe el ajuste {preset!r} (hay {', '.join(mod_audio.PRESETS)})")
    if cambios is not None and not (isinstance(cambios, dict) and cambios):
        raise ErrorEdicion("audio: los cambios deben ser un objeto {campo: valor}, no vacío")
    if (mod_audio.PRESETS[preset]["audio"] if preset else cambios or {}).get("aislar") and not mod_aislar.disponible():
        raise ErrorEdicion(mod_aislar.falta())

    def mutar(k, t, ctx, avisos):
        try:
            tenia = t.get("audio") or {}
            a = {} if quitar else {**mod_audio.PRESETS[preset]["audio"], **{k: v for k, v in tenia.items() if k == "bajadas"}} if preset else \
                mod_audio.fundir(tenia, {"bajadas": [*(tenia.get("bajadas") or ()), bajar]} if bajar is not None else cambios)
        except ValueError as x:
            raise ErrorEdicion(str(x)) from None
        if a and elecciones.sonido_de(t) == "mudo" and t.get("ancla") != "apertura":
            avisos.append(f"{ref_de(ctx[k][0], t)}: el clip va mudo; la corrección se oirá cuando lleve voz o ambiente")
        return {"audio": a or None} if a or "audio" in t else None
    return _editar(d, refs, mutar)


# --- consulta ------------------------------------------------------------------------------------------------------

def _ref_toma(sid, tm):
    return ref_de(sid, {"archivo": tm["archivo"], "entrada_s": tm.get("trozo_entrada_s", tm["entrada_s"])})


LETRAS_DESCRIPCION = 120


def _descripcion_corta(idx, archivo):
    """La descripción del catálogo del clip, recortada (con «…») a LETRAS_DESCRIPCION; vacía si no hay."""
    t = ((idx.get(archivo) or {}).get("descripcion") or "").strip()
    return t if len(t) <= LETRAS_DESCRIPCION else t[:LETRAS_DESCRIPCION - 1].rstrip() + "…"


def _efectos_visibles(x, foto=False):
    """Los efectos de imagen (y el nivel del sonido ambiente) de una toma o una foto de la Línea que no son los de
    por defecto: lo que el ayudante necesita saber. En una foto, «ninguno» no es el de por defecto (sin zoom hace el
    zoom lento de siempre)."""
    res = {}
    if x.get("zoom") and (foto or x["zoom"] != "ninguno"):
        res["zoom"] = x["zoom"]
        if x["zoom"] != "ninguno":
            res["zoom_pct"] = x.get("zoom_pct", elecciones.ZOOM_PCT_DEFECTO)
    if x.get("sonido") == "ambiente":
        res["nivel_db"] = x.get("nivel_db", elecciones.NIVEL_DEFECTO_DB)
    for k in ("fundido_img_entrada_s", "fundido_img_salida_s", "encadenado_s", "transicion", "color", "encuadre", "audio", "optica", "velocidad", "rampa", "lenta", "recuadro", "titulo", "narracion", "marcadores"):
        if x.get(k):
            res[k] = x[k]
    if x.get("volumen_puntos"):
        res["volumen_puntos"] = x["volumen_puntos"]
    if x.get("voz_frases"):
        res["frases"] = [{"id": f[3], "texto": f[2]} for f in x["voz_frases"]]
    return res


def resumen_linea(d):
    """La línea de tiempo en pequeño: por segmento, su sitio y sus tomas con la ref del trozo de cada una y la
    descripción del catálogo de su clip (corta)."""
    estado, cuerpo = Api(d).llamar("linea", {})
    if estado != 200:
        raise ErrorEdicion(cuerpo.get("errores") or [f"error {estado}"])
    idx = elecciones.indice(cat.cargar(d))
    segmentos = []
    for s in cuerpo["segmentos"]:
        x = {k: s.get(k) for k in ("id", "tipo", "titulo", "inicio_s", "duracion_s", "apertura_s", "errores")}
        if s.get("musica"):
            x["musica"] = {k: s["musica"][k] for k in ("cancion", "duracion_s", "puntos", "a_medida") if s["musica"].get(k)}
        if s.get("tipo") == "clips" and x.get("errores"):
            try:
                x["trozos"] = trozos_del_segmento(d, s["id"])["trozos"]      # para repararlo: refs y error de cada trozo
            except ErrorEdicion:
                pass
        if s.get("tipo") == "clips":
            x["tomas"] = [{"ref": _ref_toma(s["id"], tm), "archivo": tm["archivo"], "t_segmento_s": tm["t_segmento_s"],
                           "entrada_s": tm["entrada_s"], "salida_s": tm["salida_s"], "voz": tm["voz"],
                           "ancla": tm.get("ancla"), "sonido": tm.get("sonido"), **_efectos_visibles(tm),
                           "descripcion": _descripcion_corta(idx, tm["archivo"])} for tm in s.get("tomas", ())]
        else:
            x["fotos"] = [{"ref": f"{s['id']}/{f['archivo']}", "archivo": f["archivo"], "t_segmento_s": f["t_segmento_s"], "dur_s": f["dur_s"],
                           **_efectos_visibles(f, foto=True), "descripcion": _descripcion_corta(idx, f["archivo"])}
                          for f in s.get("fotos", ())]
        segmentos.append(x)
    luts = mod_color.luts(d)
    return {"titulo": cuerpo.get("titulo", ""), "duracion_s": cuerpo.get("duracion_s"), "segmentos": segmentos,
            **({"subtitulos": True} if cuerpo.get("subtitulos") else {}), **{k: cuerpo[k] for k in ("mezcla", "bandas", "color") if cuerpo.get(k)}, **({"luts": luts} if luts else {})}


def ver_trozos(d, refs):
    """Cada trozo con su ref y lo que dice el catálogo de su clip."""
    idx = elecciones.indice(cat.cargar(d))
    res = []
    for ref in refs:
        sid, i = resolver_ref(d, ref)
        t = _trozos(d, sid)[i]
        c = idx.get(t["archivo"]) or {}
        res.append(dict(t, ref=ref_de(sid, t), sid=sid, duracion_clip_s=c.get("duracion_s"),
                        descripcion=c.get("descripcion", "")))
    return res


def comprobar(d, sid):
    """Lo guardado del segmento, compuesto: falta_s, sobra_s, avisos, errores y tomas. Si el segmento no se puede montar,
    `errores` dice por qué y `tomas` va vacía (no es un fallo de la orden)."""
    api = Api(d)
    v = _vista_sin_lanzar(api, sid, _trozos(d, sid))
    tomas = [dict(tm, ref=_ref_toma(sid, tm)) for tm in v.get("tomas", ())]
    return {"falta_s": v["falta_s"], "sobra_s": v["sobra_s"], "avisos": v["avisos"], "errores": v["errores"],
            "tomas": tomas}


def _trozos_con_error(sid, trozos, errores):
    """Cada trozo con su ref, su rango y el error que le toca (None si ninguno): `validar` nombra «trozo N (…)»."""
    por_n = {}
    for e in errores:
        m = re.match(r"trozo (\d+) ", e)
        if m:
            por_n.setdefault(int(m.group(1)), []).append(e)
    res = []
    for i, t in enumerate(trozos):
        ref = None
        if isinstance(t, dict) and isinstance(t.get("entrada_s"), (int, float)) and t.get("archivo"):
            ref = ref_de(sid, t)
        res.append({"ref": ref, "archivo": t.get("archivo"), "entrada_s": t.get("entrada_s"), "salida_s": t.get("salida_s"),
                    "estado": t.get("estado"), "error": "; ".join(por_n[i + 1]) if (i + 1) in por_n else None})
    return res


def trozos_del_segmento(d, sid):
    """Todos los trozos de un segmento con su ref y su error (`trozo ver SID --todos`): sirve para reparar uno roto."""
    api = Api(d)
    trozos = _trozos(d, sid)
    errores = _vista_sin_lanzar(api, sid, trozos)["errores"]
    return {"sid": sid, "errores": errores, "trozos": _trozos_con_error(sid, trozos, errores)}
