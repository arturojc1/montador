"""Voces: transcripción con Whisper (con caché) y propuesta de frases destacadas.

- `transcribir(d, entradas)` escribe `<d>/.cache/transcripciones/<id>.json` y devuelve las transcripciones.
  Solo usa el modelo de Whisper que ya está en la caché local: nunca descarga nada.
- `frases(transcripciones, catalogo, d)` puntúa las frases y escribe `<d>/frases.json` (versionado).

`d` es el directorio del proyecto (`montaje/`), como en `catalogo.proxies`/`hojas`.
"""
import contextlib
import json
import math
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
# Troceado de segmentos largos
FIN_FRASE = (".", "!", "?", "…")
PAUSA_S = 0.5
# Aviso que se anota en `problemas` (y `problemas_auto`) de una entrada que no se pudo transcribir
FALLO_VOZ = "no se pudo transcribir la voz"

_RX_RISAS = re.compile(r"\b(?:j[aeij]){2,}\b|\b(?:j[aei]\s*){3,}|\b(?:h[ae]){2,}\b|\brisas?\b|\[risas\]",
                       re.IGNORECASE)

_modelos = {}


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


def _cargar_modelo(modelo):
    """WhisperModel desde la caché local. RuntimeError en español si falta el paquete o el modelo."""
    if modelo in _modelos:
        return _modelos[modelo]
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # no salir a la red bajo ningún concepto
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise RuntimeError("no está faster_whisper (Whisper) en este Python: usa el lanzador bin/montador "
                           "o cataloga con --sin-voces") from None
    try:
        m = WhisperModel(modelo, device="cpu", compute_type="int8", local_files_only=True)
    except Exception as err:
        raise RuntimeError(f"no se pudo cargar el modelo «{modelo}» de Whisper desde la caché local "
                           f"(no descargo nada): {type(err).__name__}: {err}. Cataloga con --sin-voces "
                           "o pide permiso para descargarlo") from None
    _modelos[modelo] = m
    return m


def _confianza(seg):
    lp = getattr(seg, "avg_logprob", None)
    if lp is None:
        return None
    return round(max(0.0, min(1.0, math.exp(lp))), 3)


def _transcribir_uno(motor, ruta, idioma):
    with tempfile.TemporaryDirectory() as t:
        wav = os.path.join(t, "a.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", "-i", ruta, "-vn", "-ac", "1",
                        "-ar", "16000", wav], check=True, capture_output=True)
        segs, _ = motor.transcribe(wav, language=idioma, vad_filter=True, word_timestamps=True)
        res = []
        for s in segs:
            texto = (s.text or "").strip()
            if not texto:
                continue
            palabras = [{"inicio_s": round(w.start, 2), "fin_s": round(w.end, 2), "palabra": w.word.strip(),
                         "prob": round(w.probability, 3)} for w in (getattr(s, "words", None) or [])]
            res.append({"inicio_s": round(s.start, 2), "fin_s": round(s.end, 2), "texto": texto,
                        "confianza": _confianza(s),
                        "prob_sin_voz": round(getattr(s, "no_speech_prob", 0.0) or 0.0, 3),
                        "palabras": palabras})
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


def _detalle(err):
    if isinstance(err, subprocess.CalledProcessError):
        lineas = [x for x in (err.stderr or b"").decode("utf-8", "replace").splitlines() if x.strip()]
        return "ffmpeg no pudo extraer el audio" + (f" ({lineas[-1].strip()})" if lineas else "")
    return f"{type(err).__name__}: {err}"


def _anotar(e, problema):
    for clave in ("problemas", "problemas_auto"):
        lista = e.setdefault(clave, [])
        if problema not in lista:
            lista.append(problema)


def transcribir(d, entradas, modelo="small", motor=None, progreso=None, errores=None):
    """Transcribe los vídeos/audios con voz de `entradas` en el idioma de proyecto.json.
    Usa la caché `.cache/transcripciones/<id>.json` mientras el original no cambie (tamaño y mtime),
    ni el modelo ni el idioma. Devuelve la lista de transcripciones (una por entrada transcribible):
    {id, archivo, ruta, modelo, idioma, tamano, mtime_ns, segmentos: [{inicio_s, fin_s, texto,
    confianza, prob_sin_voz, palabras: [{inicio_s, fin_s, palabra, prob}]}]}.
    `motor`: objeto con `.transcribe` como WhisperModel (para tests); si no, el modelo de la caché.
    `progreso`: función opcional que recibe un texto por cada fichero que se transcribe.
    Si falla un fichero (ffmpeg o Whisper), se anota «no se pudo transcribir la voz: …» en sus `problemas`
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
    for i, e in enumerate(validas, 1):
        cache = ruta_cache(d, e)
        huella = _huella(e["ruta"])
        t = _leer_cache(cache, huella, modelo, idioma)
        if t is None:
            if motor is None:
                motor = _cargar_modelo(modelo)
            if progreso:
                progreso(f"[{i}/{len(validas)}] transcribiendo {e.get('archivo') or e['ruta']}")
            try:
                segmentos = _transcribir_uno(motor, e["ruta"], idioma)
            except Exception as err:  # un fichero malo no para el resto
                motivo = _detalle(err)
                _anotar(e, f"{FALLO_VOZ}: {motivo}")
                if errores is not None:
                    errores.append((e.get("archivo") or e["ruta"], motivo))
                continue
            t = {"id": e.get("id") or _nombre(e), "archivo": e.get("archivo"), "ruta": e["ruta"],
                 "modelo": modelo, "idioma": idioma, **huella, "segmentos": segmentos}
            _escribir_json(cache, t, indent=None)
        res.append(t)
    return res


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
    conf = 0.5 if conf is None else conf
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
    trozos = _cortar(ps, lambda i: ps[i]["palabra"].rstrip("»\"')").endswith(FIN_FRASE))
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
    if not (DUR_MIN_S <= dur <= DUR_MAX_S):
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
    """Si el autor retocó los límites de la frase (inicio_autor_s/fin_autor_s), pasan a inicio_s/fin_s."""
    a, b = f.get(INICIO_AUTOR), f.get(FIN_AUTOR)
    if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (a, b)) and a < b:
        f["inicio_s"], f["fin_s"] = a, b
    return f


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
                aplicar_limites_del_autor(f)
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
