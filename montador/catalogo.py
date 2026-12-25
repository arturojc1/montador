"""Catálogo del material: escaneo de las carpetas, fechas y días, proxies y hojas de contacto.

Solo lee los originales (ffprobe y os.stat). Lo generado va a <proyecto>/proxies/ y <proyecto>/hojas/.
No se guarda GPS. Los campos que escribe Claude (descripcion, momentos, calidad, etiquetas y
cualquier otro que no sea de los objetivos) se conservan al volver a catalogar.
"""
import datetime as dt
import json
import os
import re
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

from . import color, revelado

EXT_VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".mts", ".m2ts", ".3gp", ".webm", ".mpg", ".mpeg"}
EXT_FOTO = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff"}
EXT_AUDIO = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac", ".wma", ".aiff", ".aif"}

PROXY_W, PROXY_H = 768, 432
_CERROJO = threading.Lock()          # el catálogo se relee y se escribe de una vez
HOJA_COLS, HOJA_FILAS = 4, 3
HOJA_W, HOJA_H = 320, 180
# Todas las celdas en el mismo formato: si cambia a mitad de la secuencia (las JPEG de Fujifilm son 4:2:2 y las del
# móvil 4:2:0), tile se queda solo con las últimas y el resto de la hoja sale en negro.
HOJA_FORMATO = ",format=yuvj420p"
FUENTE_LETRA = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MARGEN_FUERA_DE_RANGO_DIAS = 60
TOLERANCIA_COINCIDENCIA_S = 10 * 60

# Campos que calcula escanear(); todo lo demás de una entrada vieja lo escribió Claude (o Arturo).
CAMPOS_OBJETIVOS = {
    "id", "archivo", "ruta", "carpeta", "grupo", "camara", "tipo", "duracion_s", "resolucion", "fps",
    "audio", "fecha", "fecha_camara", "fuente_fecha", "desfase_h", "dia", "problemas_auto",
    "proxy", "hoja", "ausente",
}
CAMPOS_CLAUDE_VACIOS = {"descripcion": "", "momentos": [], "calidad": None, "etiquetas": []}
UTC = "UTC"  # aparece en el aviso de metadatos en UTC (lo busca desajustes)

# Fecha (y opcionalmente hora) en el nombre: IMG-20261111-WA0030, VID_20261111_153000,
# PXL_20261111_153000123, 2026-11-11 15.30.00, Screenshot_20261111-153000...
_RX_NOMBRE = re.compile(
    r"(?<!\d)(20\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])"
    r"(?:[-_ T.]?([01]\d|2[0-3])[-_.:h]?([0-5]\d)[-_.:m]?([0-5]\d))?(?!\d{1,2}(?!\d))")


# ---------------------------------------------------------------- utilidades

def _iso(f):
    return f.strftime("%Y-%m-%dT%H:%M:%S") if f else None


def _de_iso(s):
    return dt.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S") if s else None


def _fecha_valida(f):
    return f is not None and 2000 <= f.year <= dt.date.today().year + 1


def _ffprobe(ruta, *args):
    r = subprocess.run(["ffprobe", "-v", "error", *args, "-of", "json", ruta],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        msg = (r.stderr.strip().splitlines() or ["error desconocido"])[-1]
        msg = msg.replace(ruta + ": ", "").replace(ruta, os.path.basename(ruta))
        raise RuntimeError(msg)
    return json.loads(r.stdout or "{}")


def _tipo_por_extension(nombre):
    ext = os.path.splitext(nombre)[1].lower()
    if ext in EXT_VIDEO:
        return "video"
    if ext in EXT_FOTO:
        return "foto"
    if ext in EXT_AUDIO:
        return "audio"
    return None


def _fps(s):
    for clave in ("avg_frame_rate", "r_frame_rate"):
        v = s.get(clave) or "0/0"
        try:
            num, den = (int(x) for x in v.split("/"))
        except ValueError:
            continue
        if num and den:
            return round(num / den, 3)
    return None


def _de_metadatos(texto):
    """creation_time de ffprobe («2026-11-10T10:00:00.000000Z») o fecha EXIF («2026:11:10 18:45:00»)."""
    if not texto:
        return None
    m = re.match(r"\s*(\d{4})[-:](\d\d)[-:](\d\d)[T ](\d\d):(\d\d):(\d\d)", texto)
    if not m:
        return None
    try:
        f = dt.datetime(*map(int, m.groups()))
    except ValueError:
        return None
    return f if _fecha_valida(f) else None


def _de_nombre(nombre):
    """(fecha, tiene_hora) a partir del nombre del fichero, o (None, False)."""
    for m in _RX_NOMBRE.finditer(os.path.splitext(nombre)[0]):
        a, mes, d, h, mi, s = m.groups()
        try:
            if h is not None:
                f = dt.datetime(int(a), int(mes), int(d), int(h), int(mi), int(s))
            else:
                f = dt.datetime(int(a), int(mes), int(d), 12, 0, 0)
        except ValueError:
            continue
        if _fecha_valida(f):
            return f, h is not None
    return None, False


def _horas_exactas(diferencia_s, tolerancia_s=90):
    """Si la diferencia es un número no nulo de horas (±tolerancia, hasta 14 h), devuelve esas horas."""
    h = round(diferencia_s / 3600)
    if h != 0 and abs(h) <= 14 and abs(diferencia_s - h * 3600) <= tolerancia_s:
        return h
    return None


def _hora_corte(corte):
    h, m = (int(x) for x in (corte or "00:00").split(":"))
    return dt.timedelta(hours=h, minutes=m)


def jornada(fecha_iso, corte_dia="06:00"):
    """Fecha (date) de la jornada: lo grabado antes de corte_dia cuenta para el día anterior."""
    return (_de_iso(fecha_iso) - _hora_corte(corte_dia)).date()


def dia_de(fecha_iso, primera_jornada_iso, corte_dia="06:00"):
    """Número de día (desde 1) de una fecha respecto a la primera jornada (fecha ISO «AAAA-MM-DD»)."""
    primera = dt.date.fromisoformat(primera_jornada_iso[:10])
    return (jornada(fecha_iso, corte_dia) - primera).days + 1


# ---------------------------------------------------------------- escaneo

def _recorrer(carpetas):
    """(carpeta, ruta, relativa) de cada fichero; salta ocultos y proyectos montaje/ (con proyecto.json).
    Devuelve también los ignorados (no medios). Sin duplicados aunque las carpetas se solapen."""
    vistos, medios, ignorados = set(), [], []
    for carpeta in carpetas:
        carpeta = os.path.abspath(carpeta)
        if not os.path.isdir(carpeta):
            continue
        for raiz, dirs, ficheros in os.walk(carpeta):
            dirs[:] = sorted(x for x in dirs if not x.startswith(".")
                             and not os.path.exists(os.path.join(raiz, x, "proyecto.json")))
            for n in sorted(ficheros):
                if n.startswith("."):
                    continue
                ruta = os.path.join(raiz, n)
                real = os.path.realpath(ruta)
                if real in vistos or not os.path.isfile(ruta):
                    continue
                vistos.add(real)
                rel = os.path.relpath(ruta, carpeta)
                if _tipo_por_extension(n):
                    medios.append((carpeta, ruta, rel))
                else:
                    ignorados.append(ruta)
    return medios, ignorados


def _sondear(ruta, tipo):
    """Datos técnicos con ffprobe. Devuelve (datos, problemas)."""
    datos = {"duracion_s": None, "resolucion": None, "fps": None, "audio": False,
             "camara": None, "_creation": None, "_local": None}
    try:
        if tipo == "foto":
            info = _ffprobe(ruta, "-show_entries", "stream=codec_type,width,height:frame_tags",
                            "-read_intervals", "%+#1")
        else:
            info = _ffprobe(ruta, "-show_entries",
                            "format=duration:format_tags:stream=codec_type,width,height,"
                            "avg_frame_rate,r_frame_rate,pix_fmt,color_transfer:stream_tags:stream_side_data=rotation")
    except RuntimeError as e:
        return dict(datos, tipo=tipo), [f"no se puede leer: {e}"]
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    datos["audio"] = any(s.get("codec_type") == "audio" for s in streams)
    problemas = []
    if tipo == "video" and v is None:
        tipo = "audio" if datos["audio"] else tipo
        if not datos["audio"]:
            problemas.append("no tiene pista de vídeo")
    if v is not None and v.get("width"):
        w, h = v["width"], v["height"]
        rot = next((sd.get("rotation") for sd in v.get("side_data_list", []) if "rotation" in sd), 0)
        if rot and abs(int(rot)) % 180 == 90:
            w, h = h, w
        datos["resolucion"] = f"{w}x{h}"
    if tipo == "foto":
        tags = {}
        for fr in info.get("frames", []):
            tags.update(fr.get("tags", {}))
        datos["_exif"] = next((_de_metadatos(tags.get(k)) for k in
                               ("DateTimeOriginal", "DateTimeDigitized", "DateTime")
                               if _de_metadatos(tags.get(k))), None)
        datos["camara"] = (tags.get("Model") or "").strip() or None
        return dict(datos, tipo=tipo), problemas
    fmt = info.get("format", {})
    try:
        datos["duracion_s"] = round(float(fmt["duration"]), 2)
    except (KeyError, ValueError, TypeError):
        problemas.append("sin duración legible")
    if tipo == "video" and v is not None:
        datos["fps"] = _fps(v)
        datos["_perfil"] = revelado.detectar(v.get("color_transfer"), ruta)
        if not datos["_perfil"] and re.search(r"1[02][lb]e$", str(v.get("pix_fmt"))):
            datos["_diez_bits"] = True
    ftags = {k.lower(): val for k, val in fmt.get("tags", {}).items()}
    datos["_creation"] = _de_metadatos(ftags.get("creation_time"))
    # iPhone: fecha local con zona («2026-11-06T20:27:52+0100»): es hora local de verdad.
    datos["_local"] = _de_metadatos(ftags.get("com.apple.quicktime.creationdate"))
    datos["camara"] = (ftags.get("com.apple.quicktime.model") or ftags.get("com.android.model")
                       or ftags.get("model") or None)
    if not datos["camara"] and str(ftags.get("encoder", "")).upper().startswith("DJI"):
        datos["camara"] = ftags["encoder"].strip()           # «DJI Mini5 Pro»
    if not datos["camara"] and re.match(r"DJI_\d", os.path.basename(ruta), re.I):
        datos["camara"] = "DJI"
    if not datos["camara"] and v is not None:
        handler = (v.get("tags", {}).get("handler_name") or "")
        if "gopro" in handler.lower():
            datos["camara"] = "GoPro"
    return dict(datos, tipo=tipo), problemas


def _fecha(datos, nombre, ruta):
    """(fecha_camara, fuente, problemas). Nunca falla: en el peor caso, la fecha de modificación."""
    del_nombre, con_hora = _de_nombre(nombre)
    if datos.get("_exif"):
        return datos["_exif"], "exif", []
    if datos.get("_local"):
        return datos["_local"], "metadatos", []
    ct = datos.get("_creation")
    if ct:
        if del_nombre and con_hora:
            h = _horas_exactas((del_nombre - ct).total_seconds())
            if h is not None:
                return del_nombre, "nombre", [
                    f"metadatos en {UTC} probablemente ({h:+d} h respecto a la hora del nombre): "
                    f"se usa la hora del nombre"]
        return ct, "metadatos", []
    if del_nombre:
        return del_nombre, "nombre", [] if con_hora else ["solo fecha en el nombre, hora desconocida (se toma las 12:00)"]
    mt = dt.datetime.fromtimestamp(os.stat(ruta).st_mtime).replace(microsecond=0)
    return mt, "mtime", ["sin fecha en metadatos ni en el nombre: se usa la de modificación del fichero"]


def _grupo(carpeta, rel, varias=False):
    """Grupo de cámara: la subcarpeta del fichero (o el nombre de la carpeta si está en la raíz).
    Con varias carpetas en el proyecto lleva delante el nombre de la carpeta («Ana/GoPro» frente a
    «Arturo/GoPro») para que desajustes y desfases las traten por separado."""
    d = os.path.dirname(rel)
    base = os.path.basename(carpeta)
    if not d:
        return base
    return f"{base}/{d}" if varias else d


def _desfase(desfases, e):
    """Horas a sumar: por grupo (subcarpeta), grupo antiguo sin el nombre de la carpeta (claves de
    proyectos de antes de distinguir carpetas), cámara, carpeta (ruta absoluta) o nombre de la carpeta."""
    antiguo = os.path.dirname(e.get("archivo") or "") or None
    for clave in (e["grupo"], antiguo, e.get("camara"), e["carpeta"], os.path.basename(e["carpeta"])):
        if clave and clave in (desfases or {}):
            return desfases[clave]
    return 0


def _id(rel):
    base = os.path.splitext(rel)[0].replace(os.sep, "__")
    return re.sub(r"[^\w.\-]+", "_", base).strip("_") or "medio"


def escanear(p):
    """Una entrada por fichero de medios de p["carpetas"], ordenadas por fecha. Ver el informe de la
    Task 2 o CAMPOS_OBJETIVOS para el esquema."""
    medios, _ = _recorrer(p.get("carpetas", []))
    varias = len({os.path.abspath(c) for c in p.get("carpetas", [])}) > 1
    with ThreadPoolExecutor(6) as ex:
        sondeos = list(ex.map(lambda m: _sondear(m[1], _tipo_por_extension(m[1])), medios))
    entradas, ids = [], set()
    for (carpeta, ruta, rel), (datos, problemas) in zip(medios, sondeos):
        f, fuente, avisos = _fecha(datos, os.path.basename(rel), ruta)
        ident = _id(rel)
        n = 2
        while ident.lower() in ids:
            ident = f"{_id(rel)}~{n}"
            n += 1
        ids.add(ident.lower())
        e = {
            "id": ident,
            "archivo": rel,
            "ruta": ruta,
            "carpeta": carpeta,
            "grupo": _grupo(carpeta, rel, varias),
            "camara": datos.get("camara"),
            "tipo": datos["tipo"],
            "duracion_s": datos["duracion_s"],
            "resolucion": datos["resolucion"],
            "fps": datos["fps"],
            "audio": datos["audio"],
            "fecha_camara": _iso(f),
            "fuente_fecha": fuente,
        }
        # El desfase corrige el reloj de la cámara: solo se aplica a fechas de EXIF o metadatos.
        # Ni a la del nombre (ya es local, también cuando corrige unos metadatos en UTC) ni a mtime.
        h = _desfase(p.get("desfases"), e) if fuente in ("exif", "metadatos") else 0
        e["desfase_h"] = h
        e["fecha"] = _iso(f + dt.timedelta(hours=h))
        if datos.get("_perfil"):                # lo elegido a mano manda (fusionar conserva el de antes)
            e["revelado"] = {"perfil": datos["_perfil"]}
        if datos.get("_diez_bits"):
            problemas = problemas + [DIEZ_BITS]
        e["problemas_auto"] = problemas + avisos
        entradas.append(e)
    _asignar_dias(entradas, p.get("corte_dia", "06:00"))
    for e in entradas:
        e["problemas"] = list(e["problemas_auto"])
        for k, v in CAMPOS_CLAUDE_VACIOS.items():
            e[k] = list(v) if isinstance(v, list) else v
        e["proxy"] = None
        e["hoja"] = None
    entradas.sort(key=lambda e: (e["fecha"] or "", e["ruta"]))
    return entradas


DIEZ_BITS = "vídeo de 10 bits sin curva declarada: si está grabado en logarítmico, elige su curva en «Revelado»"
SIN_DIA_ILEGIBLE = "fichero ilegible: sin día"
SIN_DIA_MTIME = "fecha de modificación fuera de los días del viaje: sin día"
SIN_DIA_RANGO = "fecha fuera del rango del resto del material: sin día"


def _ilegible(e):
    return any(x.startswith("no se puede leer") for x in e["problemas_auto"])


def _asignar_dias(entradas, corte):
    """dia = días desde la primera jornada fiable + 1 (nunca 0 ni negativo). Fiables: fechas de EXIF,
    metadatos o nombre a menos de 60 días de su mediana. Quedan sin día (None, con aviso):
    los ficheros ilegibles, las fechas fiables fuera de ese margen y las de modificación (mtime) que
    caen fuera del intervalo primera–última jornada fiable (una copia o un clip roto no crean días)."""
    for e in entradas:
        e["dia"] = None
    fiables = [(e, jornada(e["fecha"], corte)) for e in entradas
               if e["fecha"] and e["fuente_fecha"] != "mtime" and not _ilegible(e)]
    margen = dt.timedelta(days=MARGEN_FUERA_DE_RANGO_DIAS)
    validas = []
    if fiables:
        js = sorted(j for _, j in fiables)
        mediana = js[len(js) // 2]
        validas = [j for j in js if abs(j - mediana) <= margen]
    for e in entradas:
        if _ilegible(e):
            e["problemas_auto"].append(SIN_DIA_ILEGIBLE)
            continue
        if not e["fecha"]:
            continue
        j = jornada(e["fecha"], corte)
        if not validas:
            # Sin ninguna fecha fiable: el día sale de las fechas de modificación.
            primera = min(jornada(x["fecha"], corte) for x in entradas if x["fecha"] and not _ilegible(x))
            e["dia"] = (j - primera).days + 1
        elif not validas[0] <= j <= validas[-1] and (e["fuente_fecha"] == "mtime" or abs(j - mediana) > margen):
            e["problemas_auto"].append(SIN_DIA_MTIME if e["fuente_fecha"] == "mtime" else SIN_DIA_RANGO)
        else:
            e["dia"] = (j - validas[0]).days + 1


# ---------------------------------------------------------------- desajustes

def desajustes(entradas):
    """Avisos y propuestas de desfase (list[str]); nunca cambia nada."""
    avisos = []
    # 1. Metadatos en UTC frente a la hora local del nombre.
    utc = {}
    for e in entradas:
        for x in e.get("problemas_auto", e.get("problemas", [])):
            if UTC in x:
                utc.setdefault(e.get("grupo"), []).append(e)
    for g, es in sorted(utc.items()):
        otros = [e for e in entradas if e.get("grupo") == g and e.get("fuente_fecha") == "metadatos"
                 and e.get("tipo") == "video"]
        a = (f"«{g}»: {len(es)} fichero(s) con los metadatos en {UTC} (se ha usado la hora local del nombre).")
        if otros:
            a += (f" Otros {len(otros)} vídeo(s) de «{g}» sin hora en el nombre probablemente también van"
                  f" en {UTC}: revisa desfases[\"{g}\"] (solo se aplica a las fechas de EXIF o metadatos, no a las tomadas del nombre).")
        avisos.append(a)
    # 2. Dos grupos que coinciden si a uno se le suma un número exacto de horas.
    fechables = [e for e in entradas if e.get("fecha") and e.get("fuente_fecha") != "mtime"
                 and not any("hora desconocida" in x for x in e.get("problemas", []))]
    grupos = {}
    for e in fechables:
        grupos.setdefault(e.get("grupo"), []).append(_de_iso(e["fecha"]))
    nombres = sorted(grupos, key=lambda g: str(g))
    for i, a in enumerate(nombres):
        for b in nombres[i + 1:]:
            ta, tb = grupos[a], grupos[b]

            def coinciden(h):
                d = dt.timedelta(hours=h)
                return sum(1 for t in tb
                           if any(abs((t + d - s).total_seconds()) <= TOLERANCIA_COINCIDENCIA_S for s in ta))
            cuentas = {h: coinciden(h) for h in range(-14, 15)}
            mejor = max(cuentas.values())
            hs = [h for h, c in cuentas.items() if c == mejor]
            if len(hs) == 1 and hs[0] != 0 and mejor >= 2 and mejor > 2 * cuentas[0]:
                h = hs[0]
                avisos.append(
                    f"«{b}» parece ir {-h:+d} h respecto a «{a}»: {mejor} toma(s) coinciden a menos de "
                    f"{TOLERANCIA_COINCIDENCIA_S // 60} min si se suman {h:+d} h a «{b}». "
                    f"Propuesta: desfases[\"{b}\"] = {h} (o desfases[\"{a}\"] = {-h}).")
    # 3. Sin fecha, solo con fecha o con fechas absurdas.
    sin = [e for e in entradas if e.get("fuente_fecha") == "mtime"]
    if sin:
        avisos.append(f"{len(sin)} fichero(s) sin fecha: se usa la de modificación del fichero "
                      f"({', '.join(e.get('archivo', '?') for e in sin[:5])}{'…' if len(sin) > 5 else ''}).")
    solo = [e for e in entradas if any("hora desconocida" in x for x in e.get("problemas", []))]
    if solo:
        avisos.append(f"{len(solo)} fichero(s) solo con la fecha en el nombre (hora desconocida).")
    fechas = sorted(e["fecha"][:10] for e in entradas if e.get("fecha"))
    if fechas:
        mediana = dt.date.fromisoformat(fechas[len(fechas) // 2])
        raros = [e for e in entradas if e.get("fecha")
                 and abs(dt.date.fromisoformat(e["fecha"][:10]) - mediana).days > MARGEN_FUERA_DE_RANGO_DIAS]
        for e in raros:
            avisos.append(f"{e.get('archivo', '?')}: fecha {e['fecha']} muy lejos del resto "
                          f"(¿reloj de la cámara sin poner?).")
    return avisos


# ---------------------------------------------------------------- fusión y guardado

def fusionar(viejo, nuevo):
    """Las entradas de `nuevo` (escaneo) con lo que Claude escribió en `viejo`, emparejadas por ruta.
    De una entrada vieja se conserva todo campo no objetivo y los problemas que no son automáticos.
    Las viejas cuyo original ya no aparece se conservan (con `ausente`) solo si tienen algo escrito."""
    por_ruta = {e["ruta"]: e for e in viejo}
    res, vistas = [], set()
    for e in nuevo:
        if e["ruta"] in vistas:
            continue
        vistas.add(e["ruta"])
        v = por_ruta.get(e["ruta"])
        e = dict(e)
        if v:
            for k, val in v.items():
                if k not in CAMPOS_OBJETIVOS and k != "problemas":
                    e[k] = val
            auto_viejos = set(v.get("problemas_auto", []))
            propios = [x for x in v.get("problemas", []) if x not in auto_viejos]
            e["problemas"] = e["problemas_auto"] + [x for x in propios if x not in e["problemas_auto"]]
            if v.get("proxy") and not e.get("proxy"):
                e["proxy"] = v["proxy"]
            if v.get("hoja") and not e.get("hoja"):
                e["hoja"] = v["hoja"]
        e.pop("ausente", None)
        res.append(e)
    for v in viejo:
        if v["ruta"] in vistas:
            continue
        escrito = any(v.get(k) not in (None, "", [], {}) for k in v
                      if k not in CAMPOS_OBJETIVOS and k != "problemas") or \
            [x for x in v.get("problemas", []) if x not in v.get("problemas_auto", [])]
        if escrito:
            v = dict(v, ausente=True)
            res.append(v)
            vistas.add(v["ruta"])
    res.sort(key=lambda e: (e.get("fecha") or "", e["ruta"]))
    return res


def cargar(d):
    """Entradas de <d>/catalogo.json ([] si no existe)."""
    ruta = os.path.join(d, "catalogo.json")
    if not os.path.exists(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)
    return datos["entradas"] if isinstance(datos, dict) else datos


def guardar(d, entradas, ignorados=(), avisos=()):
    """Escribe <d>/catalogo.json de forma atómica."""
    datos = {"entradas": entradas, "ignorados": list(ignorados), "desajustes": list(avisos)}
    fd, tmp = tempfile.mkstemp(prefix=".catalogo.", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=1, allow_nan=False)
            f.write("\n")
        os.replace(tmp, os.path.join(d, "catalogo.json"))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# ---------------------------------------------------------------- proxies y hojas

def _al_dia(destino, origenes):
    """True si `destino` existe y es más reciente que todos los orígenes."""
    if not os.path.exists(destino):
        return False
    m = os.stat(destino).st_mtime
    return all(os.stat(o).st_mtime <= m for o in origenes if os.path.exists(o))


def _ffmpeg_a(destino, args):
    """Ejecuta ffmpeg hacia un temporal junto a `destino` y lo coloca con os.replace."""
    base, ext = os.path.splitext(destino)
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(base) + ".", suffix=".tmp" + ext,
                               dir=os.path.dirname(destino))
    os.close(fd)
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", *args, tmp], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL)
        if r.returncode != 0 or os.path.getsize(tmp) == 0:
            raise RuntimeError((r.stderr.strip().splitlines() or ["ffmpeg falló"])[-1])
        os.replace(tmp, destino)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _legible(e):
    return e.get("tipo") == "video" and e.get("duracion_s") and not e.get("ausente") \
        and os.path.exists(e["ruta"])


def _escala(w, h, tras=()):
    """Encajar en w×h con bandas; `tras`: los filtros que van sobre la imagen, antes de las bandas."""
    return (f"scale={w}:{h}:force_original_aspect_ratio=decrease," + "".join(x + "," for x in tras) +
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1")


def _rel_proxy(d, e):
    """La ruta relativa del proxy de la entrada. Revelado de otra manera es otro fichero: quien lo tenga abierto o en caché no los confunde."""
    h = revelado.huella(d, e.get("revelado"))
    return os.path.join("proxies", e["id"] + (f".{h}" if h else "") + ".mp4")


def _quitar_otros(destino, ident):
    """Borra los proxies de esa entrada con otro revelado."""
    carpeta = os.path.dirname(destino)
    for f in os.listdir(carpeta):
        if f != os.path.basename(destino) and re.fullmatch(re.escape(ident) + r"(\.[0-9a-f]{8})?(\.mudo)?\.mp4", f):
            os.unlink(os.path.join(carpeta, f))


def proxies(d, entradas):
    """proxies/<id>.mp4 (768×432, h264 + AAC, faststart) de cada vídeo legible, ya revelado si lo pide su `revelado`. No rehace los que ya
    son más recientes que su original. Rellena e["proxy"] (ruta relativa a `d`). Los fallos van a
    e["problemas"] y no paran el resto."""
    from . import render
    carpeta = os.path.join(d, "proxies")
    os.makedirs(carpeta, exist_ok=True)

    def uno(e):
        try:
            rel = _rel_proxy(d, e)
        except ValueError as err:                 # falta su LUT de cámara
            _anotar(e, f"no se pudo revelar: {err}")
            e["proxy"] = None
            return
        destino = os.path.join(d, rel)
        if not _al_dia(destino, [e["ruta"]]):
            args = [*render.en_grafica(e["ruta"]), "-i", e["ruta"]]
            if not e.get("audio"):
                args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
            args += ["-map", "0:v:0", "-map", "0:a:0" if e.get("audio") else "1:a:0", "-shortest",
                     "-vf", _escala(PROXY_W, PROXY_H, revelado.filtros(e["ruta"], revelado.con_lut(d, e.get("revelado")))),
                     "-c:v", "libx264", "-preset", "veryfast",
                     "-crf", "28", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ac", "2",
                     "-movflags", "+faststart", "-map_metadata", "-1"]
            try:
                _ffmpeg_a(destino, args)
            except RuntimeError as err:
                _anotar(e, f"no se pudo hacer el proxy: {err}")
                e["proxy"] = None
                return
            _quitar_otros(destino, e["id"])
        e["proxy"] = rel

    for e in entradas:
        if not _legible(e):
            e["proxy"] = None
    with ThreadPoolExecutor(2) as ex:
        list(ex.map(uno, [e for e in entradas if _legible(e)]))


def _anotar(e, problema):
    for k in ("problemas_auto", "problemas"):
        e.setdefault(k, [])
        if problema not in e[k]:
            e[k].append(problema)


def _mmss(t):
    t = int(t)
    return f"{t // 60}:{t % 60:02d}"


def _rotulo(texto):
    """drawtext con el texto escapado (dos puntos, comillas, barras)."""
    t = texto.replace("\\", "\\\\\\\\").replace("'", "’").replace(":", "\\:").replace("%", "\\%")
    letra = f"fontfile={FUENTE_LETRA}:" if os.path.exists(FUENTE_LETRA) else ""
    return (f"drawtext={letra}text='{t}':fontsize=18:fontcolor=yellow:box=1:boxcolor=black@0.7:"
            f"boxborderw=4:x=6:y=6")


def _hoja_video(d, e):
    rel = os.path.join("hojas", e["id"] + ".jpg")
    destino = os.path.join(d, rel)
    proxy = os.path.join(d, e["proxy"]) if e.get("proxy") else None
    fuente = proxy if proxy and os.path.exists(proxy) else e["ruta"]
    if _al_dia(destino, [e["ruta"]] + ([proxy] if proxy else [])):
        return rel
    n = HOJA_COLS * HOJA_FILAS
    dur = float(e["duracion_s"])
    with tempfile.TemporaryDirectory(dir=os.path.join(d, "hojas")) as tmp:
        for k in range(n):
            t = dur * (k + 0.5) / n
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", fuente,
                            "-frames:v", "1", "-vf", _escala(HOJA_W, HOJA_H) + "," + _rotulo(_mmss(t)) + HOJA_FORMATO,
                            "-q:v", "4", os.path.join(tmp, f"{k:02d}.jpg")],
                           capture_output=True, stdin=subprocess.DEVNULL)
        hechos = sorted(x for x in os.listdir(tmp) if x.endswith(".jpg"))
        if not hechos:
            raise RuntimeError("no se pudo extraer ningún fotograma")
        # Los fotogramas que falten (final del vídeo) quedan en negro.
        for k in range(n):
            f = os.path.join(tmp, f"{k:02d}.jpg")
            if not os.path.exists(f):
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                                f"color=c=black:s={HOJA_W}x{HOJA_H}:d=0.04", "-frames:v", "1", f],
                               capture_output=True, stdin=subprocess.DEVNULL)
        _ffmpeg_a(destino, ["-framerate", "1", "-i", os.path.join(tmp, "%02d.jpg"),
                            "-vf", f"tile={HOJA_COLS}x{HOJA_FILAS}", "-frames:v", "1", "-q:v", "4"])
    return rel


def _hoja_fotos(d, nombre, grupo):
    """hojas/<nombre>.jpg con hasta 12 fotos, rotuladas con su nombre de fichero."""
    rel = os.path.join("hojas", nombre + ".jpg")
    destino = os.path.join(d, rel)
    n = HOJA_COLS * HOJA_FILAS
    with tempfile.TemporaryDirectory(dir=os.path.join(d, "hojas")) as tmp:
        for k in range(n):
            f = os.path.join(tmp, f"{k:02d}.jpg")
            if k < len(grupo):
                e = grupo[k]
                cmd = ["ffmpeg", "-v", "error", "-y", "-i", e["ruta"], "-frames:v", "1",
                       "-vf", _escala(HOJA_W, HOJA_H) + "," + _rotulo(os.path.basename(e["archivo"])[:30]) + HOJA_FORMATO,
                       "-q:v", "4", f]
                # un fallo puntual (memoria, E/S) no debe dejar la foto en negro sin avisar: se reintenta y, si
                # sigue fallando, se anota en sus problemas (la celda queda en negro)
                for _ in range(3):
                    r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
                    if r.returncode == 0 and os.path.exists(f) and os.path.getsize(f) > 0:
                        break
                    if os.path.exists(f):
                        os.unlink(f)
                else:
                    ultima = (r.stderr.strip().splitlines() or [f"ffmpeg salió con {r.returncode}"])[-1]
                    _anotar(e, f"no se pudo sacar la miniatura para la hoja: {ultima}")
            if not os.path.exists(f):
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                                f"color=c=black:s={HOJA_W}x{HOJA_H}:d=0.04", "-frames:v", "1", f],
                               capture_output=True, stdin=subprocess.DEVNULL)
        _ffmpeg_a(destino, ["-framerate", "1", "-i", os.path.join(tmp, "%02d.jpg"),
                            "-vf", f"tile={HOJA_COLS}x{HOJA_FILAS}", "-frames:v", "1", "-q:v", "4"])
    return rel


def hojas(d, entradas):
    """Hojas de contacto en <d>/hojas/: una por vídeo (hojas/<id>.jpg, 4×3 fotogramas repartidos y
    rotulados con su minuto, sacados del proxy si existe) y una por cada 12 fotos en orden
    cronológico (hojas/fotos_NN.jpg, rotuladas con el nombre). No rehace las que están al día.
    Rellena e["hoja"]."""
    carpeta = os.path.join(d, "hojas")
    os.makedirs(carpeta, exist_ok=True)

    def uno(e):
        try:
            e["hoja"] = _hoja_video(d, e)
        except RuntimeError as err:
            e["hoja"] = None
            _anotar(e, f"no se pudo hacer la hoja: {err}")

    videos = [e for e in entradas if _legible(e)]
    for e in entradas:
        if e.get("tipo") == "video" and not _legible(e):
            e["hoja"] = None
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(uno, videos))

    fotos = [e for e in entradas if e.get("tipo") == "foto" and not e.get("ausente")
             and os.path.exists(e["ruta"])]
    manifiesto_ruta = os.path.join(carpeta, "fotos.json")
    try:
        with open(manifiesto_ruta, encoding="utf-8") as f:
            manifiesto = json.load(f)
    except (OSError, ValueError):
        manifiesto = {}
    nuevo = {}
    trabajos = []
    for i in range(0, len(fotos), HOJA_COLS * HOJA_FILAS):
        grupo = fotos[i:i + HOJA_COLS * HOJA_FILAS]
        nombre = f"fotos_{i // (HOJA_COLS * HOJA_FILAS) + 1:02d}"
        rutas = [e["ruta"] for e in grupo]
        nuevo[nombre] = rutas
        destino = os.path.join(carpeta, nombre + ".jpg")
        if manifiesto.get(nombre) == rutas and _al_dia(destino, rutas):
            for e in grupo:
                e["hoja"] = os.path.join("hojas", nombre + ".jpg")
        else:
            trabajos.append((nombre, grupo))

    def fotos_uno(t):
        nombre, grupo = t
        try:
            rel = _hoja_fotos(d, nombre, grupo)
        except RuntimeError as err:
            rel = None
            for e in grupo:
                _anotar(e, f"no se pudo hacer la hoja de fotos: {err}")
        for e in grupo:
            e["hoja"] = rel
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(fotos_uno, trabajos))
    for nombre in set(manifiesto) - set(nuevo):
        try:
            os.unlink(os.path.join(carpeta, nombre + ".jpg"))
        except OSError:
            pass
    fd, tmp = tempfile.mkstemp(prefix=".fotos.", suffix=".tmp", dir=carpeta)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(nuevo, f, ensure_ascii=False, indent=1, allow_nan=False)
    os.replace(tmp, manifiesto_ruta)


def rellenar_generados(d, entradas):
    """Pone e["proxy"] y e["hoja"] si el fichero generado existe (para --sin-proxies)."""
    for e in entradas:
        if e.get("tipo") != "video":
            continue
        try:
            rel = _rel_proxy(d, e)
        except ValueError:
            rel = os.path.join("proxies", e["id"] + ".mp4")
        e["proxy"] = rel if os.path.exists(os.path.join(d, rel)) else None


def revelar(d, archivo, rev):
    """Cambia el revelado (ver revelado.py) del vídeo `archivo` («archivo» o «id» del catálogo): hace su proxy y su hoja y lo apunta en el
    catálogo. -> la entrada. ValueError si no vale; RuntimeError si no se pudo hacer (y entonces todo queda como estaba)."""
    if error := revelado.invalido(rev):
        raise ValueError(error)
    e = next((e for e in cargar(d) if archivo in (e.get("archivo"), e.get("id"))), None)
    if e is None:
        raise ValueError(f"«{archivo}» no está en el catálogo")
    if not _legible(e):
        raise ValueError(f"«{archivo}» no es un vídeo que se pueda leer")
    e = dict(e, revelado=revelado.limpio(rev) or {"perfil": revelado.NINGUNO}, problemas=[])
    viejo = e.get("proxy")
    if e["revelado"]["perfil"].startswith("lut:"):
        color.traer_lut(d, e["revelado"]["perfil"][4:])      # ValueError si falta
    proxies(d, [e])
    if not e["proxy"]:
        raise RuntimeError("; ".join(e["problemas"]) or "no se pudo hacer la copia")
    nuevo = {k: e[k] for k in ("revelado", "proxy")}
    try:
        nuevo["hoja"] = _hoja_video(d, e)
    except (RuntimeError, OSError):
        pass                                                 # la de antes sigue valiendo para reconocerlo
    with _CERROJO:
        with open(os.path.join(d, "catalogo.json"), encoding="utf-8") as f:
            datos = json.load(f)
        datos = datos if isinstance(datos, dict) else {"entradas": datos}
        for x in datos["entradas"]:
            if x["ruta"] == e["ruta"]:
                x.update(nuevo)
                x["problemas"] = [p for p in x.get("problemas", []) if p != DIEZ_BITS]
                e = x
        guardar(d, datos["entradas"], datos.get("ignorados", ()), datos.get("desajustes", ()))
    if viejo and viejo != e["proxy"]:
        ligero = os.path.join(d, ".cache", "proxies-240", os.path.basename(viejo))
        if os.path.exists(ligero):
            os.unlink(ligero)
    return e


# ---------------------------------------------------------------- comando

def resumen(entradas):
    """Líneas de texto con el resumen por días."""
    lineas = []
    tipos = {t: [e for e in entradas if e.get("tipo") == t and not e.get("ausente")]
             for t in ("video", "foto", "audio")}
    dur = sum(e.get("duracion_s") or 0 for e in tipos["video"])
    lineas.append(f"{len(tipos['video'])} vídeos ({int(dur // 3600)} h {int(dur % 3600 // 60):02d} min), "
                  f"{len(tipos['foto'])} fotos, {len(tipos['audio'])} audios.")
    dias = {}
    for e in entradas:
        if not e.get("ausente"):
            dias.setdefault(e.get("dia"), []).append(e)
    for dia in sorted(dias, key=lambda x: (x is None, x or 0)):
        es = dias[dia]
        v = [e for e in es if e["tipo"] == "video"]
        dv = sum(e.get("duracion_s") or 0 for e in v)
        fecha = min(e["fecha"] for e in es if e.get("fecha"))[:10]
        nombre = f"Día {dia} ({fecha})" if dia is not None else "Sin día"
        lineas.append(f"  {nombre}: {len(v)} vídeos ({int(dv // 60)} min {int(dv % 60):02d} s), "
                      f"{sum(1 for e in es if e['tipo'] == 'foto')} fotos, "
                      f"{sum(1 for e in es if e['tipo'] == 'audio')} audios")
    con = [e for e in entradas if e.get("problemas_auto")]
    if con:
        lineas.append(f"{len(con)} fichero(s) con avisos:")
        for e in con:
            lineas.append(f"  {e['archivo']}: {'; '.join(e['problemas_auto'])}")
    ausentes = [e for e in entradas if e.get("ausente")]
    if ausentes:
        lineas.append(f"{len(ausentes)} entrada(s) descritas cuyo original ya no está (se conservan).")
    return lineas


def catalogar(d, sin_proxies=False):
    """Escanea, fusiona con el catalogo.json previo, hace proxies y hojas y guarda.
    Devuelve (entradas, ignorados, avisos)."""
    from . import proyecto
    p = proyecto.cargar(d)
    faltan = [c for c in p.get("carpetas", []) if not os.path.isdir(c)]
    _, ignorados = _recorrer(p.get("carpetas", []))
    entradas = fusionar(cargar(d), escanear(p))
    avisos = [f"no se encuentra la carpeta {c}" for c in faltan] + desajustes(entradas)
    if sin_proxies:
        rellenar_generados(d, entradas)
    else:
        proxies(d, entradas)
    hojas(d, entradas)
    guardar(d, entradas, ignorados, avisos)
    return entradas, ignorados, avisos
