"""Voces: transcripción con Cohere Transcribe (con caché) y propuesta de frases destacadas.

- `transcribir(d, entradas)` escribe `<d>/.cache/transcripciones/<id>.json` y devuelve las transcripciones.
  Solo usa el modelo que ya está en la caché local: nunca descarga nada. Transcribe `transcribe.py`, en otro proceso.
- `frases(transcripciones, catalogo, d)` puntúa las frases y escribe `<d>/frases.json` (versionado).

`d` es el directorio del proyecto (`montaje/`), como en `catalogo.proxies`/`hojas`.
"""
import contextlib
import json
import os
import re
import subprocess
import tempfile

from .revision import cerrojo_proyecto

# Frases candidatas
DUR_MIN_S = 2.0
DUR_MAX_S = 15.0
DUR_IDEAL_S = (3.0, 8.0)
MAX_PROB_SIN_VOZ = 0.6
UMBRAL_SUGERIDO = 0.55  # puntuación a partir de la cual una frase merece entrar en la propuesta
PESOS = {"duracion": 0.35, "confianza": 0.35, "exclamacion": 0.2, "pregunta": 0.1, "risas": 0.2}

# Campos que calcula `frases` (el resto, p. ej. «estado» o «nota», se conserva al regenerar)
CAMPOS_FRASE = ("id", "entrada", "archivo", "ruta", "dia", "fecha", "inicio_s", "fin_s", "texto",
                "confianza", "motivos", "puntuacion", "ausente")
# Campos del autor (el estudio): estado ("propuesta" | "elegida" | "descartada") y los límites retocados a mano.
# Se conservan al regenerar como cualquier campo añadido; con los límites, inicio_s/fin_s pasan a ser los del autor.
ESTADOS_FRASE = ("propuesta", "elegida", "descartada")
INICIO_AUTOR, FIN_AUTOR = "inicio_autor_s", "fin_autor_s"
TEXTO_AUTOR = "texto_autor"             # lo que se dice, corregido a mano (los subtítulos)
# Troceado de segmentos largos
FIN_FRASE = (".", "!", "?", "…")
PAUSA_S = 0.5
# Aviso que se anota en `problemas` (y `problemas_auto`) de una entrada que no se pudo transcribir
FALLO_VOZ = "no se pudo transcribir la voz"

_RX_RISAS = re.compile(r"\b(?:j[aeij]){2,}\b|\b(?:j[aei]\s*){3,}|\b(?:h[ae]){2,}\b|\brisas?\b|\[risas\]",
                       re.IGNORECASE)

MODELO = "CohereLabs/cohere-transcribe-2.0-nano"
SILENCIO_S = 1.5            # un silencio mayor separa dos segmentos
PALABRAS_MIN = 4            # una frase con estas palabras merece llegar a DUR_MIN_S aunque se diga más deprisa
CONFIANZA_BAJA = 0.75       # la de Transcribe va casi siempre de aquí a 1: por debajo no puntúa
_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TRANSCRIBE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "transcribe.py")
# El venv propio de las voces, si lo hay, y el de Bardia, que ya tiene PyTorch y Transformers con este modelo.
PYTHONS_VOCES = (os.path.join(_RAIZ, ".venv-voces", "bin", "python"),
                 os.path.expanduser("~/Documentos/Bardia/.venv-cohere-gpu/bin/python"))


# ---------------------------------------------------------------- utilidades

def _escribir_json(ruta, datos, indent=1):
    d = os.path.dirname(ruta)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".voces.", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=indent, allow_nan=False)
            f.write("\n")
        os.replace(tmp, ruta)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _nombre(e):
    base = e.get("id") or os.path.splitext(e.get("archivo") or os.path.basename(e["ruta"]))[0]
    return re.sub(r"[^\w.\-]+", "_", base.replace(os.sep, "__")).strip("_") or "medio"


def _con_voz(e):
    """Vídeo o audio con pista de audio y duración conocida (esté o no el original)."""
    if e.get("tipo") not in ("video", "audio") or not e.get("duracion_s"):
        return False
    return not (e.get("tipo") == "video" and e.get("audio") is False)


def _presente(e):
    return not e.get("ausente") and os.path.exists(e.get("ruta") or "")


def transcribible(e):
    """Vídeo o audio con pista de audio, duración conocida, legible y presente."""
    if not _con_voz(e):
        return False
    if any(str(x).startswith("no se puede leer") for x in e.get("problemas_auto") or []):
        return False
    return _presente(e)


def _huella(ruta):
    st = os.stat(ruta)
    return {"tamano": st.st_size, "mtime_ns": st.st_mtime_ns}


def python_de_voces():
    """El Python con PyTorch y Transformers que transcribe, o None: MONTADOR_PYTHON_VOCES si está puesta; si no, el
    primero que exista de PYTHONS_VOCES."""
    fijo = os.environ.get("MONTADOR_PYTHON_VOCES")
    if fijo:
        return fijo if os.path.exists(fijo) else None
    return next((p for p in PYTHONS_VOCES if os.path.exists(p)), None)


class MotorCaido(RuntimeError):
    """El proceso que transcribe se ha cerrado: no tiene sentido seguir con los demás ficheros."""


class Motor:
    """Cohere Transcribe en su propio proceso (`transcribe.py`), con el modelo cargado mientras dure."""

    def __init__(self, modelo):
        python = python_de_voces()
        if python is None:
            raise RuntimeError("no encuentro un Python con PyTorch y Transformers para transcribir las voces: indícalo "
                               "en MONTADOR_PYTHON_VOCES o cataloga con --sin-voces")
        self._errores = tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace")
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")  # no salir a la red bajo ningún concepto
        self._p = subprocess.Popen([python, "-I", _TRANSCRIBE, modelo], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=self._errores, text=True, encoding="utf-8", env=env)
        try:
            r = self._leer()
        except BaseException:
            self.cerrar()
            raise
        if "error" in r:
            self.cerrar()
            raise RuntimeError(f"no se pudo cargar el modelo «{modelo}» de Transcribe (no descargo nada): {r['error']}. "
                               "Cataloga con --sin-voces si quieres seguir sin las frases")
        self.donde = r["listo"]

    def _leer(self):
        linea = self._p.stdout.readline()
        if linea:
            return json.loads(linea)
        self._errores.seek(0)
        lineas = [x.strip() for x in self._errores.read().splitlines() if x.strip()]
        raise MotorCaido("el proceso que transcribe las voces se ha cerrado" + (f": {lineas[-1][-300:]}" if lineas else ""))

    def transcribir(self, ruta, idioma):
        """Las palabras de `ruta`: [{inicio_s, fin_s, palabra, prob}]."""
        try:
            self._p.stdin.write(json.dumps({"ruta": ruta, "idioma": idioma}) + "\n")
            self._p.stdin.flush()
        except OSError:
            pass                    # ya no está: lo cuenta _leer
        r = self._leer()
        if "error" in r:
            raise RuntimeError(r["error"])
        return r["palabras"]

    def cerrar(self):
        """Cierra el proceso; si no se va solo, lo termina."""
        with contextlib.suppress(OSError):
            self._p.stdin.close()
        try:
            self._p.wait(5)
        except subprocess.TimeoutExpired:
            self._p.kill()
            self._p.wait()
        self._p.stdout.close()
        self._errores.close()


def _acaba_frase(palabra):
    return palabra.rstrip("»\"')").endswith(FIN_FRASE)


def segmentar(palabras):
    """Las palabras sueltas en segmentos: se corta al acabar una frase o en un silencio de más de SILENCIO_S. Los que
    duran menos de DUR_MIN_S se juntan con el vecino si están seguidos y el resultado no pasa de DUR_IDEAL_S. Las marcas
    del modelo van justas a la voz: una frase corta pero entera coge del silencio de al lado lo que le falte."""
    juntos = []
    for t in _cortar(palabras, lambda i: _acaba_frase(palabras[i]["palabra"])
                     or palabras[i + 1]["inicio_s"] - palabras[i]["fin_s"] > SILENCIO_S):
        if juntos and (_dur(t) < DUR_MIN_S or _dur(juntos[-1]) < DUR_MIN_S) \
                and t[0]["inicio_s"] - juntos[-1][-1]["fin_s"] <= SILENCIO_S \
                and t[-1]["fin_s"] - juntos[-1][0]["inicio_s"] <= DUR_IDEAL_S[1]:
            juntos[-1] = juntos[-1] + t
        else:
            juntos.append(t)
    res = [_pieza({"confianza": round(sum(w["prob"] for w in t) / len(t), 3)}, t) for t in juntos]
    for i, s in enumerate(res):
        if len(s["palabras"]) >= PALABRAS_MIN and s["fin_s"] - s["inicio_s"] < DUR_MIN_S:
            if i + 1 < len(res):
                s["fin_s"] = round(min(res[i + 1]["inicio_s"], s["inicio_s"] + DUR_MIN_S), 2)
            s["inicio_s"] = round(max(res[i - 1]["fin_s"] if i else 0.0, min(s["inicio_s"], s["fin_s"] - DUR_MIN_S)), 2)
    return res


# ---------------------------------------------------------------- transcripción

def ruta_cache(d, e):
    return os.path.join(d, ".cache", "transcripciones", _nombre(e) + ".json")


def _leer_cache(ruta, huella, modelo, idioma):
    """La transcripción en caché si sigue valiendo. Con `huella` None (original ausente), la que haya."""
    try:
        with open(ruta, encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        return None
    if huella is None:
        return c if isinstance(c.get("segmentos"), list) else None
    if c.get("tamano") == huella["tamano"] and c.get("mtime_ns") == huella["mtime_ns"] \
            and c.get("modelo") == modelo and c.get("idioma") == idioma and isinstance(c.get("segmentos"), list):
        return c
    return None


def _anotar(e, problema):
    for clave in ("problemas", "problemas_auto"):
        lista = e.setdefault(clave, [])
        if problema not in lista:
            lista.append(problema)


def transcribir(d, entradas, modelo=MODELO, motor=None, progreso=None, errores=None):
    """Transcribe los vídeos/audios con voz de `entradas` en el idioma de proyecto.json.
    Usa la caché `.cache/transcripciones/<id>.json` mientras el original no cambie (tamaño y mtime),
    ni el modelo ni el idioma. Devuelve la lista de transcripciones (una por entrada transcribible):
    {id, archivo, ruta, modelo, idioma, tamano, mtime_ns, segmentos: [{inicio_s, fin_s, texto,
    confianza, prob_sin_voz, palabras: [{inicio_s, fin_s, palabra, prob}]}]}.
    `motor`: objeto con `.transcribir` como Motor (para tests); si no, se abre uno y se cierra al acabar.
    `progreso`: función opcional que recibe un texto por cada fichero que se transcribe.
    Si falla un fichero (ffmpeg o el modelo), se anota «no se pudo transcribir la voz: …» en sus `problemas`
    y `problemas_auto`, se añade (archivo, motivo) a la lista `errores` si se da, y se sigue con el resto.
    Las entradas ausentes con transcripción en caché la conservan (sin comprobar la huella)."""
    from . import proyecto
    idioma = proyecto.cargar(d).get("idioma") or "es"
    res = []
    for e in entradas:
        if _con_voz(e) and not _presente(e):
            t = _leer_cache(ruta_cache(d, e), None, modelo, idioma)
            if t is not None:
                res.append(t)
    validas = [e for e in entradas if transcribible(e)]
    with contextlib.ExitStack() as al_acabar:
        _transcribir_validas(d, validas, modelo, idioma, motor, progreso, errores, res, al_acabar)
    return res


def _transcribir_validas(d, validas, modelo, idioma, motor, progreso, errores, res, al_acabar):
    for i, e in enumerate(validas, 1):
        cache = ruta_cache(d, e)
        huella = _huella(e["ruta"])
        t = _leer_cache(cache, huella, modelo, idioma)
        if t is None:
            if motor is None:
                motor = Motor(modelo)
                al_acabar.callback(motor.cerrar)
            if progreso:
                progreso(f"[{i}/{len(validas)}] transcribiendo {e.get('archivo') or e['ruta']}")
            try:
                segmentos = segmentar(motor.transcribir(e["ruta"], idioma))
            except MotorCaido:
                raise
            except Exception as err:  # un fichero malo no para el resto
                motivo = str(err)
                _anotar(e, f"{FALLO_VOZ}: {motivo}")
                if errores is not None:
                    errores.append((e.get("archivo") or e["ruta"], motivo))
                continue
            t = {"id": e.get("id") or _nombre(e), "archivo": e.get("archivo"), "ruta": e["ruta"],
                 "modelo": modelo, "idioma": idioma, **huella, "segmentos": segmentos}
            _escribir_json(cache, t, indent=None)
        res.append(t)


# ---------------------------------------------------------------- frases

def _f_duracion(dur):
    lo, hi = DUR_IDEAL_S
    if dur < lo:
        return 0.5 + 0.5 * (dur - DUR_MIN_S) / (lo - DUR_MIN_S)
    if dur > hi:
        return 1.0 - 0.6 * (dur - hi) / (DUR_MAX_S - hi)
    return 1.0


def puntuar(seg):
    """(puntuacion 0–1, motivos) de un segmento ya filtrado."""
    texto = seg["texto"]
    dur = seg["fin_s"] - seg["inicio_s"]
    conf = seg.get("confianza")
    conf = 0.5 if conf is None else max(0.0, (conf - CONFIANZA_BAJA) / (1 - CONFIANZA_BAJA))
    motivos = []
    p = PESOS["duracion"] * _f_duracion(dur) + PESOS["confianza"] * conf
    if "!" in texto or "¡" in texto:
        p += PESOS["exclamacion"]
        motivos.append("exclamación")
    if "?" in texto or "¿" in texto:
        p += PESOS["pregunta"]
        motivos.append("pregunta")
    if _RX_RISAS.search(texto):
        p += PESOS["risas"]
        motivos.append("risas")
    return round(min(1.0, p), 3), motivos


def _pieza(seg, palabras):
    return {"inicio_s": palabras[0]["inicio_s"], "fin_s": palabras[-1]["fin_s"],
            "texto": " ".join(w["palabra"] for w in palabras).strip(),
            "confianza": seg.get("confianza"), "prob_sin_voz": seg.get("prob_sin_voz"), "palabras": palabras}


def _dur(ps):
    return ps[-1]["fin_s"] - ps[0]["inicio_s"]


def _cortar(ps, corta_tras):
    """Parte la lista de palabras tras cada i con corta_tras(i) verdadero."""
    trozos, actual = [], []
    for i, w in enumerate(ps):
        actual.append(w)
        if i < len(ps) - 1 and corta_tras(i):
            trozos.append(actual)
            actual = []
    return trozos + ([actual] if actual else [])


def _por_limite(ps):
    trozos, actual = [], []
    for w in ps:
        if actual and w["fin_s"] - actual[0]["inicio_s"] > DUR_MAX_S:
            trozos.append(actual)
            actual = []
        actual.append(w)
    return trozos + ([actual] if actual else [])


def partir(seg):
    """Un segmento de más de DUR_MAX_S en piezas usando las marcas de palabra: primero por final de
    frase (. ! ? …), luego por pausas de más de PAUSA_S y, si aún hace falta, en el límite de 15 s.
    Las piezas de menos de DUR_MIN_S se juntan con una vecina si cabe. Sin palabras, lo deja igual."""
    ps = [w for w in seg.get("palabras") or [] if w.get("palabra")]
    if seg["fin_s"] - seg["inicio_s"] <= DUR_MAX_S or not ps:
        return [seg]
    trozos = _cortar(ps, lambda i: _acaba_frase(ps[i]["palabra"]))
    paso = []
    for t in trozos:
        if _dur(t) <= DUR_MAX_S:
            paso.append(t)
            continue
        for u in _cortar(t, lambda i: t[i + 1]["inicio_s"] - t[i]["fin_s"] > PAUSA_S):
            paso.extend([u] if _dur(u) <= DUR_MAX_S else _por_limite(u))
    juntos = []
    for t in paso:
        if juntos and (_dur(t) < DUR_MIN_S or _dur(juntos[-1]) < DUR_MIN_S) \
                and t[-1]["fin_s"] - juntos[-1][0]["inicio_s"] <= DUR_MAX_S:
            juntos[-1] = juntos[-1] + t
        else:
            juntos.append(t)
    return [_pieza(seg, t) for t in juntos]


def _candidata(seg):
    dur = seg["fin_s"] - seg["inicio_s"]
    if not (DUR_MIN_S <= round(dur, 2) <= DUR_MAX_S):
        return False
    if (seg.get("prob_sin_voz") or 0.0) > MAX_PROB_SIN_VOZ:
        return False
    texto = seg["texto"].strip()
    return len(texto.split()) >= 2 or bool(_RX_RISAS.search(texto))


def cargar_frases(d):
    ruta = os.path.join(d, "frases.json")
    if not os.path.exists(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)
    return datos.get("frases", []) if isinstance(datos, dict) else datos


def guardar_frases(d, lista):
    _escribir_json(os.path.join(d, "frases.json"), {"frases": lista})


def aplicar_limites_del_autor(f):
    """Si el autor retocó los límites de la frase (inicio_autor_s/fin_autor_s) o su texto (texto_autor), pasan a los que valen."""
    a, b = f.get(INICIO_AUTOR), f.get(FIN_AUTOR)
    if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (a, b)) and a < b:
        f["inicio_s"], f["fin_s"] = a, b
    if isinstance(f.get(TEXTO_AUTOR), str):
        f["texto"] = f[TEXTO_AUTOR]
    return f


def _heredar(nuevas, viejas):
    """Lo que el autor marcó en frases que ya no salen con el mismo id (otro modelo corta en otro sitio) pasa a la nueva
    del mismo clip que más coincida en el tiempo. Devuelve las marcadas que no coinciden con ninguna, para conservarlas."""
    ids, sueltas = {f["id"] for f in nuevas}, []
    for v in viejas:
        marca = {k: x for k, x in v.items() if k not in CAMPOS_FRASE}
        if not marca or v.get("id") in ids:
            continue
        def comun(f):
            return min(f["fin_s"], v["fin_s"]) - max(f["inicio_s"], v["inicio_s"])
        f = max((f for f in nuevas if f["entrada"] == v.get("entrada")), key=comun, default=None)
        if f is None or comun(f) <= 0 or any(k not in CAMPOS_FRASE for k in f):
            sueltas.append(dict(v))
            continue
        if "inicio_auto_s" in marca:
            marca.update(inicio_auto_s=f["inicio_s"], fin_auto_s=f["fin_s"])
        f.update(marca)
    return sueltas


def frases(transcripciones, catalogo, d=None, fallidos=()):
    """Candidatas {id, entrada, archivo, ruta, dia, fecha, inicio_s, fin_s, texto, confianza, motivos,
    puntuacion}, de 2–15 s y con voz, en orden de grabación. Si se da `d`, escribe `<d>/frases.json`
    conservando los campos añadidos a mano (p. ej. «estado») de las frases que siguen existiendo.
    `fallidos`: archivos (o rutas o ids) cuya transcripción ha fallado en esta pasada (los de `errores` de
    transcribir); sus frases anteriores se conservan tal cual, con su estado y notas."""
    por_ruta = {e.get("ruta"): e for e in catalogo}
    por_id = {e.get("id"): e for e in catalogo if e.get("id")}
    res = []
    for t in transcripciones:
        e = por_ruta.get(t.get("ruta")) or por_id.get(t.get("id")) or {}
        ident = e.get("id") or t.get("id")
        for s in (p for seg in t.get("segmentos") or [] for p in partir(seg)):
            if not _candidata(s):
                continue
            punt, motivos = puntuar(s)
            res.append({"id": f"{ident}@{s['inicio_s']:.2f}", "entrada": ident,
                        "archivo": e.get("archivo") or t.get("archivo"), "ruta": e.get("ruta") or t.get("ruta"),
                        "dia": e.get("dia"), "fecha": e.get("fecha"),
                        "inicio_s": s["inicio_s"], "fin_s": s["fin_s"], "texto": s["texto"].strip(),
                        "confianza": s.get("confianza"), "motivos": motivos, "puntuacion": punt})
    # leer lo viejo, fusionar y escribir va bajo el cerrojo del proyecto (el estudio también guarda frases.json)
    with cerrojo_proyecto(d) if d is not None else contextlib.nullcontext():
        if d is not None:
            viejas = cargar_frases(d)
            por_id_vieja = {f.get("id"): f for f in viejas}
            for f in res:
                for k, v in (por_id_vieja.get(f["id"]) or {}).items():
                    if k not in CAMPOS_FRASE:
                        f[k] = v
            sueltas = _heredar(res, [f for f in viejas if f.get("entrada") in {x["entrada"] for x in res}])
            for f in res:
                aplicar_limites_del_autor(f)
            res.extend(sueltas)
            # Las frases de originales que ya no están (disco desenchufado…) se conservan tal cual, marcadas
            # «ausente», si su entrada sigue en el catálogo o si tienen algo anotado.
            nuevas = {f["entrada"] for f in res}
            fallidos = set(fallidos or ())
            for f in viejas:
                if f.get("entrada") in nuevas:
                    continue
                if fallidos & {f.get("archivo"), f.get("ruta"), f.get("entrada")} - {None}:
                    res.append(dict(f))         # no se ha podido transcribir esta vez: se queda lo de antes
                    continue
                if os.path.exists(f.get("ruta") or ""):
                    continue
                e = por_id.get(f.get("entrada")) or por_ruta.get(f.get("ruta"))
                anotada = any(k not in CAMPOS_FRASE for k in f)
                if e is not None or anotada:
                    res.append(dict(f, ausente=True))
        res.sort(key=lambda f: (f.get("fecha") or "", f.get("ruta") or "", f["inicio_s"]))
        if d is not None:
            guardar_frases(d, res)
    return res
