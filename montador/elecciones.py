"""Elecciones del autor por segmento (estudio/<id>.json): validar, guardar, cargar, cuadrar a compases y componer
la secuencia de tomas de un segmento `clips` sobre los pulsos de su tramo de música. Generaliza el elecciones.py de
Suiza '26 (mismos campos y reglas).

Un trozo es un dict con exactamente estos campos (CAMPOS):
  archivo              el vídeo: `archivo` del catálogo (ruta relativa a su carpeta, p. ej. "GoPro/GX011390.MP4");
                       si dos carpetas tienen el mismo `archivo`, el `id` de la entrada
  entrada_s, salida_s  rango que marcó el autor, en s del clip (los del proxy son los mismos)
  estado               "elegido" | "propuesto" | "descartado"
  ancla                None | "estribillo" | "final" | "apertura" (va antes de la música, entero y con su sonido; la
                       canción empieza cuando acaba)
  voz                  bool: se oye el audio del vídeo (la música baja 14 dB); las frases elegidas son trozos con voz
  origen               "propuesta" (la propuesta automática) | "frase" (una frase destacada) | "catalogo" (una
                       alternativa de los momentos del catálogo) | "añadido" (lo añadió el autor en el estudio)
y, opcionales (OPCIONALES):
  comentario           texto libre del autor sobre el trozo (no afecta al montaje); vacío = no se guarda
  volumen_db           volumen del sonido propio del clip, de −30 a 0 dB (sin campo: 0, sin cambio)
  volumen_puntos       cómo cambia ese volumen a lo largo del clip: [[segundo del original, dB], …] (ver volumen.py)
  duck_db              cuánto baja la música cuando suena su voz: −20, −14 (por defecto) o 0
  fundido_entrada_s, fundido_salida_s   fundido del sonido propio al entrar y al salir, de 0 a 1 s (sin campo: el de siempre)
  sonido               "ambiente": se oye el audio del clip en toda la toma (con `voz` en false). `voz` manda: con `voz`
                       true se oye la voz y `sonido` no cuenta; sin ninguno de los dos, el clip va mudo. Los valores
                       "voz" y "mudo" son derivados: se aceptan pero se ignoran y no se guardan (`sonido_de`)
  nivel_db             nivel del sonido «ambiente» respecto a la música, de −30 a 0 dB (sin campo: −12); solo cuenta
                       con sonido efectivo «ambiente»
  zoom                 "ninguno" | "acercar" | "alejar": zoom lento de la imagen a lo largo de la toma (sin campo: ninguno)
  zoom_pct             de 2 a 20: cuánto cambia la escala entre el principio y el final de la toma (sin campo: 8)
  fundido_img_entrada_s, fundido_img_salida_s   fundido de la imagen desde y hacia negro, de 0 a 1 s (sin campo: 0)
  encadenado_s         fundido encadenado: la imagen aparece sobre la del anterior, de 0 a 1 s (sin campo: corte) (ver encadenado.py)
  transicion           cómo entra mientras dura encadenado_s: "barrido_izq", "empuje_arr", "zoom", "circulo"… (sin campo: se disuelve) (ver encadenado.py)
  marcadores           notas con color en instantes del trozo; no cambian el vídeo (ver marcadores.py)
  encuadre             ampliar, mover y girar la imagen, y pasar de un encuadre a otro: {escala, x, y, giro, fondo, hasta} (ver encuadre.py)
  color                corrección de color: {exposicion, contraste, ruedas, curva, look...} (ver color.py)
  audio                corrección del sonido propio: {graves_hz, ruido, compresor...} (ver audio.py)
  optica               estabilizar y enderezar el gran angular: {estabilizar, lente} (ver optica.py)
  velocidad, rampa     cámara rápida o lenta, y cómo cambia a lo largo del clip (ver velocidad.py)
  lenta                "mezcla": a cámara lenta, los fotogramas que faltan son mezcla de los vecinos (sin campo: se inventan, ver fluida.py)
  recuadro             otro vídeo o una foto en pequeño sobre la imagen: {archivo, entrada_s, posicion...} (ver recuadro.py)
  tras                 dónde va, fuera del orden cronológico: "inicio" (abre el segmento) o {archivo, entrada_s} (justo
                       después de ese trozo elegido; se busca el del mismo archivo con la entrada más cercana). Sin él,
                       o si ese trozo ya no está elegido, va en su hora. No se aplica a los anclados.

Un compás son `tiempos_compas` pulsos del tramo (4 por defecto; los inicios de compás son los pulsos de índice
múltiplo de tiempos_compas). Las «voces» que se comprueban son las frases de frases.json (archivo, inicio_s, fin_s,
texto; opcionales lead_s y segmento). Una toma con voz se coloca, si cabe, de forma que contenga las frases que
solapan su rango; si no, se respeta el rango del autor y la voz se limita a la toma (no es error: los tiempos de
la transcripción incluyen silencios y el autor decide dónde cortar).

El tramo de cada segmento sale de estudio/musica.json (ver `tramo_del_segmento`).
"""
import functools
import json
import math
import os
import re
import tempfile

from . import a_medida, audio as mod_audio, color as mod_color, encadenado as mod_encadenado, encuadre as mod_encuadre, marcadores as mod_marcadores, narracion as mod_narracion, optica as mod_optica, recuadro as mod_recuadro, titulos as mod_titulos, velocidad as mod_velocidad, volumen as mod_volumen

LEAD_VOZ = 0.25          # s de imagen antes de que empiece la frase en la toma de voz
COLA_VOZ = 0.25          # s mínimos de imagen tras el final de la frase (caben la rampa del ducking y el fundido)
MIN_FINAL = 8            # pulsos: la toma con ancla «final» dura al menos esto
TIEMPOS_COMPAS = 4       # pulsos por compás si el tramo no lo dice

Trozo = dict
CAMPOS = ("archivo", "entrada_s", "salida_s", "estado", "ancla", "voz", "origen")
SONIDO = ("volumen_db", "volumen_puntos", "duck_db", "fundido_entrada_s", "fundido_salida_s", "sonido", "nivel_db", "audio")   # el sonido propio del clip
IMAGEN = ("zoom", "zoom_pct", "fundido_img_entrada_s", "fundido_img_salida_s", "encadenado_s", "transicion", "color", "encuadre", "titulo", "narracion", "marcadores")   # zoom, fundidos, color, encuadre, texto, voz en off y marcadores (que no se ven en el vídeo)
EFECTOS = SONIDO + IMAGEN + ("optica", "velocidad", "rampa", "lenta", "recuadro")      # solo de los clips: la óptica (estabilizar, gran angular), la velocidad y su rampa, y otra imagen encima
OPCIONALES = ("comentario", "tras") + EFECTOS
SONIDOS = ("mudo", "ambiente", "voz")   # qué se oye del clip
NIVEL_DEFECTO_DB = -12.0   # nivel del sonido «ambiente» (respecto a la música) si el trozo no dice otro
NIVEL_MIN_DB = -30.0       # y su rango: de −30 a 0 dB
ZOOMS = ("ninguno", "acercar", "alejar")
ZOOM_PCT_MIN, ZOOM_PCT_MAX, ZOOM_PCT_DEFECTO = 2.0, 20.0, 8.0   # escala final respecto a la inicial, en %
FUNDIDO_IMG_MAX_S = 1.0    # fundido de la imagen desde y hacia negro: de 0 a 1 s
VOLUMEN_MIN_DB = -30.0     # volumen del clip: de −30 a 0 dB (solo atenúa)
DUCKS_DB = (-20, -14, 0)   # música bajo el clip: más baja, normal (el ducking de siempre) o sin bajar
FUNDIDO_MAX_S = 1.0        # fundido del sonido del clip, al entrar y al salir: de 0 a 1 s
MAX_COMENTARIO = 2000     # caracteres
ESTADOS = ("elegido", "propuesto", "descartado")
ANCLAS = (None, "estribillo", "final", "apertura")
MIN_APERTURA_S = 0.4       # lo menos que dura un trozo de la apertura si hay varios; en total, 1 s
FPS_APERTURA = 25          # la apertura dura fotogramas enteros (los del render)
ORIGENES = ("propuesta", "frase", "catalogo", "añadido")
GIROS = (0, 90, 180, 270)   # giro de una foto, en grados en el sentido de las agujas del reloj
MARGEN_2C = 0.05         # s: holgura al dimensionar n compases (igual que el estudio al añadir un trozo)
EPS = 0.002              # s: redondeo de los tiempos a milésimas
MIN_RECORTE = 2          # compases: el ajuste del total no deja ningún trozo por debajo
MAX_ALTERNATIVAS = 3     # por vídeo
DIR_ESTUDIO = "estudio"
MUSICA_ESTUDIO = "musica.json"     # estudio/musica.json: canción y tramo de cada segmento
RESERVADOS = {"musica", "ajustar"}  # ids que chocarían con estudio/musica.json o con la ruta /api/musica/ajustar


def _s(x):
    """Segundos para un aviso: «16,0 s»."""
    return f"{x:.1f}".replace(".", ",") + " s"


def _nombre(i, t):
    return f"trozo {i + 1} ({t.get('archivo', '?')} {t.get('entrada_s', '?')}–{t.get('salida_s', '?')})"


def validar_id(segmento_id):
    """El id de un segmento sirve como nombre de fichero en estudio/. ValueError si no."""
    if (not isinstance(segmento_id, str) or not segmento_id or segmento_id.startswith(".")
            or re.search(r"[/\\\0]", segmento_id) or segmento_id in RESERVADOS):
        raise ValueError(f"id de segmento no válido: {segmento_id!r} (sin «/», sin empezar por «.», "
                         f"y no puede ser {', '.join(sorted(RESERVADOS))})")
    return segmento_id


def _ruta(d, segmento_id):
    return os.path.join(d, DIR_ESTUDIO, f"{validar_id(segmento_id)}.json")


def ruta_rel(segmento_id):
    """estudio/<id>.json relativa a la carpeta del proyecto."""
    return os.path.join(DIR_ESTUDIO, f"{validar_id(segmento_id)}.json")


def _escribir_json(ruta, datos):
    carpeta = os.path.dirname(ruta)
    os.makedirs(carpeta, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".estudio.", suffix=".tmp", dir=carpeta)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=1, allow_nan=False)
            f.write("\n")
        os.replace(tmp, ruta)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# --- catálogo ------------------------------------------------------------------------------------------------------

def _entradas(catalogo):
    """Lista de entradas del catálogo: acepta la lista, {"entradas": [...]} o {"videos": [...]} (formato de Suiza)."""
    if isinstance(catalogo, dict):
        return catalogo.get("entradas") or catalogo.get("videos") or []
    return list(catalogo or ())


def indice(catalogo):
    """{clave: entrada} con el `id` y, si no se repite entre carpetas, el `archivo` de cada entrada."""
    es = _entradas(catalogo)
    cuenta = {}
    for e in es:
        cuenta[e.get("archivo")] = cuenta.get(e.get("archivo"), 0) + 1
    res = {}
    for e in es:
        if e.get("id"):
            res[e["id"]] = e
    for e in es:
        if e.get("archivo") and cuenta[e["archivo"]] == 1:
            res[e["archivo"]] = e
    return res


def clave(e, idx=None):
    """Lo que va en el campo `archivo` de un trozo para la entrada `e`: su `archivo`, o su `id` si se repite."""
    if idx is None or idx.get(e.get("archivo")) is e:
        return e.get("archivo") or e.get("id")
    return e.get("id") or e.get("archivo")


# --- rejilla del tramo ---------------------------------------------------------------------------------------------

def _tc(tramo):
    return int(tramo.get("tiempos_compas") or TIEMPOS_COMPAS)


def _compases(tramo):
    return (len(tramo["pulsos"]) - 1) // _tc(tramo)


def _t(tramo, c):
    """Instante (s del tramo) del inicio del compás c. Más allá del último pulso se extrapola con el pulso medio
    (solo sirve para medir lo que sobra)."""
    p = tramo["pulsos"]; ult = len(p) - 1; k = _tc(tramo) * c
    if k <= ult: return p[k]
    return p[ult] + (k - ult) * (p[ult] - p[0]) / ult


@functools.lru_cache(maxsize=64)
def _extremos(pulsos, tc):
    """([lo menos], [lo más]) que duran 0, 1, 2… compases seguidos en algún punto de la rejilla `pulsos`. Se pregunta cientos de veces por
    edición y siempre por las mismas rejillas."""
    c = pulsos[:(len(pulsos) - 1) // tc * tc + 1:tc]
    difs = [[b - a for a, b in zip(c, c[n:])] for n in range(len(c))]
    return [min(d) for d in difs], [max(d) for d in difs]


def _min_tramo(tramo, n):
    """Lo menos que duran n compases seguidos en algún punto del tramo (la rejilla no es regular)."""
    if n > _compases(tramo): return float("inf")
    return _extremos(tuple(tramo["pulsos"]), _tc(tramo))[0][n]


def _max_tramo(tramo, n):
    """Lo más que duran n compases seguidos en algún punto del tramo."""
    if n > _compases(tramo): return float("inf")
    return _extremos(tuple(tramo["pulsos"]), _tc(tramo))[1][n]


def _compas_medio(tramo):
    return (_t(tramo, _compases(tramo)) - _t(tramo, 0)) / _compases(tramo)


def _min_final_compases(tramo):
    return -(-MIN_FINAL // _tc(tramo))


# --- cuadre --------------------------------------------------------------------------------------------------------

def _n_compases(largo, tramo):
    """Compases enteros que caben en `largo` s en algún punto de la rejilla."""
    n, N, menos = 0, _compases(tramo), _extremos(tuple(tramo["pulsos"]), _tc(tramo))[0]
    while n < N and menos[n + 1] <= largo + EPS: n += 1
    return n


def cuadrar(trozo, tramo):
    """Copia del trozo con `compases` (los compases enteros del tramo que caben en su rango: los más que caben en
    algún punto de la rejilla) y `entrada_c`/`salida_c`: esos compases, a su duración media en el tramo y sin pasar
    del rango, centrados en él. La duración exacta depende de dónde caiga la toma: componer la mide allí y, si no
    cabe, le quita un compás. ValueError si no cabe un compás, o si es el `final` y no llega a MIN_FINAL pulsos."""
    largo = mod_velocidad.largo(trozo)
    n = _n_compases(largo, tramo)
    if n == 0:
        falta = _min_tramo(tramo, 1) - largo
        raise ValueError(f"{trozo['archivo']} {trozo['entrada_s']}–{trozo['salida_s']}: el rango ({_s(largo)}) "
                         f"es menor que un compás; le faltan {_s(falta)}")
    if trozo.get("ancla") == "final" and _tc(tramo) * n < MIN_FINAL:
        nmin = _min_final_compases(tramo)
        falta = _min_tramo(tramo, nmin) - largo
        raise ValueError(f"{trozo['archivo']} {trozo['entrada_s']}–{trozo['salida_s']}: el final necesita al menos "
                         f"{MIN_FINAL} pulsos ({nmin} compases); le faltan {_s(falta)}")
    return _centrar(dict(trozo, compases=n), min(n * _compas_medio(tramo), largo))


def _centrar(c, dur, frase=None):
    """entrada_c/salida_c: lo que se ve en `dur` s de montaje, centrado en el rango; con `frase` (a, b), desplazado lo justo para
    contenerla."""
    dur = dur * mod_velocidad.de(c)
    a0, b0 = c["entrada_s"], c["salida_s"]
    ent = (a0 + b0) / 2 - dur / 2
    if frase:
        ent = min(max(ent, frase[1] - dur), frase[0])
    ent = min(max(ent, a0), b0 - dur)
    c["entrada_c"] = round(ent, 3); c["salida_c"] = round(ent + dur, 3)
    return c


# --- validación ----------------------------------------------------------------------------------------------------

def _frase(trozo, voces, segmento=None):
    """Frases (de frases.json) del mismo clip que solapan el rango del trozo; las asignadas a otro segmento no
    cuentan. -> ((inicio − LEAD_VOZ, fin + COLA_VOZ) que las cubre todas, [frases]) o None."""
    a = trozo["archivo"]
    vs = [v for v in voces or () if a in (v.get("archivo"), v.get("entrada"))
          and (segmento is None or v.get("segmento") in (None, segmento))
          and v["inicio_s"] < trozo["salida_s"] and v["fin_s"] > trozo["entrada_s"]]
    if not vs: return None
    return (min(v["inicio_s"] - v.get("lead_s", LEAD_VOZ) for v in vs), max(v["fin_s"] + COLA_VOZ for v in vs)), vs


def _frases_de(vs):
    """[[inicio, fin, texto, id]] de unas frases, en orden, para los subtítulos."""
    return [[v["inicio_s"], v["fin_s"], v.get("texto", ""), v.get("id")] for v in sorted(vs, key=lambda v: v["inicio_s"])]


def _archivo_valido(a):
    return (isinstance(a, str) and a and not a.startswith("/") and "\\" not in a and "\0" not in a
            and ".." not in a.split("/"))


def _num_finito(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def sonido_de(t):
    """El sonido efectivo de un trozo o una toma: «voz» si `voz` es true (manda); si no, «ambiente» si `sonido` lo
    dice; si no, «mudo». Un `sonido` «voz» o «mudo» escrito a mano se ignora (es lo que se deduce de `voz`)."""
    if t.get("voz"):
        return "voz"
    return "ambiente" if t.get("sonido") == "ambiente" else "mudo"


def efectos_de(t, voz=None):
    """Los campos de efectos de un trozo que valen para el montaje: los de `EFECTOS` que tiene, salvo `sonido` y
    `nivel_db` si su sonido efectivo no es «ambiente» (`voz` true manda, y sin ambiente el nivel no cuenta) y `audio` si va mudo. La rampa de velocidad
    descuadraría la voz de la imagen: tampoco cuenta.
    `voz`: para forzar el valor de `voz` (la apertura suena siempre entera, con su sonido)."""
    sonido = sonido_de(t if voz is None else dict(t, voz=voz))
    fuera = () if sonido == "ambiente" else ("sonido", "nivel_db", "rampa") if sonido == "voz" else ("sonido", "nivel_db", "audio")
    return {k: t[k] for k in EFECTOS if k in t and k not in fuera}


def normalizar_sonido(t):
    """Copia del trozo sin la basura de sonido que deja un interruptor de voz: con `voz` true, sin `sonido` ni
    `nivel_db`; y un `sonido` «voz» o «mudo» (derivado de `voz`) no se guarda."""
    x = dict(t)
    if x.get("voz") is True:
        x.pop("sonido", None)
        x.pop("nivel_db", None)
    elif x.get("sonido") in ("voz", "mudo"):
        del x["sonido"]
    return x


def _imagen_invalida(t, foto=False):
    """Texto del error si algún campo de imagen (zoom, fundidos) de un trozo o de una foto no vale, o None."""
    if "zoom" in t and not (isinstance(t["zoom"], str) and t["zoom"] in ZOOMS):
        return f"zoom debe ser uno de {', '.join(ZOOMS)}"
    if "zoom_pct" in t and not (_num_finito(t["zoom_pct"]) and ZOOM_PCT_MIN <= t["zoom_pct"] <= ZOOM_PCT_MAX):
        return f"zoom_pct debe ser un número entre {ZOOM_PCT_MIN:g} y {ZOOM_PCT_MAX:g}"
    for k in ("fundido_img_entrada_s", "fundido_img_salida_s"):
        if k in t and not (_num_finito(t[k]) and 0 <= t[k] <= FUNDIDO_IMG_MAX_S):
            return f"{k}: el fundido de imagen debe ser un número entre 0 y {FUNDIDO_IMG_MAX_S:g} s"
    if "encadenado_s" in t and not (_num_finito(t["encadenado_s"]) and 0 <= t["encadenado_s"] <= mod_encadenado.MAX_S):
        return f"encadenado_s: el fundido encadenado debe ser un número entre 0 y {mod_encadenado.MAX_S:g} s"
    if "transicion" in t and (error := mod_encadenado.invalida(t["transicion"], foto)):
        return error
    if "titulo" in t and (error := mod_titulos.invalido(t["titulo"])):
        return error
    if "encuadre" in t and (error := mod_encuadre.invalido(t["encuadre"])):
        return error
    if "narracion" in t and (error := mod_narracion.invalido(t["narracion"])):
        return error
    if "marcadores" in t and (error := mod_marcadores.invalido(t["marcadores"])):
        return error
    return mod_color.invalido(t["color"]) if "color" in t else None


def _sonido_invalido(t):
    """Texto del error si algún campo de sonido o de imagen del trozo no vale, o None."""
    if "sonido" in t and not (isinstance(t["sonido"], str) and t["sonido"] in SONIDOS):
        return f"sonido debe ser uno de {', '.join(SONIDOS)}"
    if "nivel_db" in t and not (_num_finito(t["nivel_db"]) and NIVEL_MIN_DB <= t["nivel_db"] <= 0):
        return f"nivel_db debe ser un número entre {NIVEL_MIN_DB:g} y 0 dB"
    if "volumen_db" in t and not (_num_finito(t["volumen_db"]) and VOLUMEN_MIN_DB <= t["volumen_db"] <= 0):
        return f"el volumen debe ser un número entre {VOLUMEN_MIN_DB:g} y 0 dB"
    if "volumen_puntos" in t and (error := mod_volumen.invalidos(t["volumen_puntos"])):
        return error
    if "duck_db" in t and not (_num_finito(t["duck_db"]) and t["duck_db"] in DUCKS_DB):
        return f"duck_db debe ser uno de {', '.join(str(x) for x in DUCKS_DB)}"
    for k in ("fundido_entrada_s", "fundido_salida_s"):
        if k in t and not (_num_finito(t[k]) and 0 <= t[k] <= FUNDIDO_MAX_S):
            return f"{k}: el fundido debe ser un número entre 0 y {FUNDIDO_MAX_S:g} s"
    return ((mod_velocidad.invalida(t["velocidad"]) if "velocidad" in t else None) or (mod_velocidad.rampa_invalida(t["rampa"]) if "rampa" in t else None) or (mod_velocidad.lenta_invalida(t["lenta"]) if "lenta" in t else None) or (mod_audio.invalido(t["audio"]) if "audio" in t else None) or (mod_optica.invalido(t["optica"]) if "optica" in t else None)
            or (mod_recuadro.invalido(t["recuadro"]) if "recuadro" in t else None)
            or _imagen_invalida(t))


def validar(trozos, tramo, voces=()):
    """Errores que bloquean guardar o montar (lista vacía si todo está bien)."""
    errores = []
    if not isinstance(trozos, list): return ["las elecciones deben ser una lista de trozos"]
    apertura = 0.0
    vistos = set(); anclas = {"estribillo": 0, "final": 0, "apertura": 0}
    for i, t in enumerate(trozos):
        if not isinstance(t, dict): errores.append(f"trozo {i + 1}: no es un objeto"); continue
        n = _nombre(i, t)
        if set(t) - set(OPCIONALES) != set(CAMPOS):
            errores.append(f"{n}: campos {sorted(t)}; se esperan {sorted(CAMPOS)} (y opcional {', '.join(OPCIONALES)})")
            continue
        if "comentario" in t and not (isinstance(t["comentario"], str) and len(t["comentario"]) <= MAX_COMENTARIO):
            errores.append(f"{n}: el comentario debe ser un texto de como mucho {MAX_COMENTARIO} caracteres"); continue
        err = _sonido_invalido(t)
        if err:
            errores.append(f"{n}: {err}"); continue
        if not _tras_valido(t.get("tras")):
            errores.append(f"{n}: «tras» debe ser \"inicio\" o {{archivo, entrada_s}}"); continue
        a = t["archivo"]
        if not _archivo_valido(a):
            errores.append(f"{n}: nombre de archivo no válido"); continue
        # tipos primero: un valor que no es del tipo esperado (p. ej. un objeto) no sigue adelante
        malos = len(errores)
        if not (isinstance(t["estado"], str) and t["estado"] in ESTADOS):
            errores.append(f"{n}: estado «{t['estado']}» no válido")
        if not (t["ancla"] is None or isinstance(t["ancla"], str) and t["ancla"] in ANCLAS):
            errores.append(f"{n}: ancla «{t['ancla']}» no válida")
        if not (isinstance(t["origen"], str) and t["origen"] in ORIGENES):
            errores.append(f"{n}: origen «{t['origen']}» no válido")
        if not isinstance(t["voz"], bool): errores.append(f"{n}: voz debe ser true o false")
        e, s = t["entrada_s"], t["salida_s"]
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in (e, s)):
            errores.append(f"{n}: entrada_s y salida_s deben ser números finitos")
        if len(errores) > malos: continue
        if e < 0 or s <= e: errores.append(f"{n}: rango no válido"); continue
        if t["ancla"] in anclas and t["estado"] != "elegido":
            errores.append(f"{n}: ancla «{t['ancla']}» en un trozo que no está elegido (se ignoraría)")
        if t["estado"] == "descartado": continue      # un descartado no estorba (ni como repetido)
        k = (a, round(e, 3), round(s, 3))
        if k in vistos: errores.append(f"{n}: trozo repetido")
        vistos.add(k)
        if t["ancla"] in anclas:
            anclas[t["ancla"]] += 1
            if t["ancla"] == "estribillo" and tramo.get("estribillo_s") is None:
                errores.append(f"{n}: ancla «estribillo» en un tramo sin estribillo (estribillo_s es null)")
        if t["estado"] != "elegido": continue
        if t["ancla"] == "apertura":                   # no va a compás: dura lo que dure su rango
            if mod_velocidad.largo(t) < MIN_APERTURA_S - EPS: errores.append(f"{n}: un trozo de la apertura debe durar al menos {_s(MIN_APERTURA_S)}")
            apertura += mod_velocidad.largo(t)
            continue
        try: cuadrar(t, tramo)
        except ValueError as x: errores.append(f"{n}: {x}")
    if 0 < apertura < 1.0 - EPS: errores.append("la apertura debe durar al menos 1 s en total")
    for k, c in anclas.items():
        if c > 1 and k != "apertura": errores.append(f"hay {c} trozos con ancla «{k}»; como máximo uno por segmento")
    return errores


# --- estudio/musica.json y tramo del segmento ----------------------------------------------------------------------

def cargar_musica_estudio(d):
    """{"segmentos": {id: {"cancion", "tramo": {"inicio_s", "fin_s", "saltos"}, "puntos", "auto"}}} de estudio/musica.json (vacío si
    no existe). `saltos`: los de una canción a medida (a_medida.py); `puntos`: su volumen a lo largo del segmento (volumen.py)."""
    ruta = os.path.join(d, DIR_ESTUDIO, MUSICA_ESTUDIO)
    if not os.path.exists(ruta):
        return {"segmentos": {}}
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)
    datos.setdefault("segmentos", {})
    return datos


def guardar_musica_estudio(d, datos):
    for sid, m in datos.get("segmentos", {}).items():
        validar_id(sid)
        tr = m.get("tramo") or {}
        if not isinstance(m.get("cancion"), str) or not m["cancion"]:
            raise ValueError(f"estudio/musica.json, {sid}: falta la canción")
        if not all(isinstance(tr.get(k), (int, float)) for k in ("inicio_s", "fin_s")) \
                or tr["fin_s"] <= tr["inicio_s"] or tr["inicio_s"] < 0:
            raise ValueError(f"estudio/musica.json, {sid}: tramo no válido {tr}")
        if tr.get("saltos") and (error := a_medida.invalidos(tr["saltos"], tr["inicio_s"], tr["fin_s"])):
            raise ValueError(f"estudio/musica.json, {sid}: {error}")
        if m.get("puntos") and (error := mod_volumen.invalidos(m["puntos"])):
            raise ValueError(f"estudio/musica.json, {sid}: {error}")
    _escribir_json(os.path.join(d, DIR_ESTUDIO, MUSICA_ESTUDIO), {"segmentos": datos.get("segmentos", {})})


def _segmento(p, segmento_id):
    s = next((s for s in p.get("segmentos", ()) if s.get("id") == segmento_id), None)
    if s is None:
        raise ValueError(f"no hay ningún segmento «{segmento_id}» en proyecto.json")
    return s


def _cancion(canciones, nombre):
    """La entrada de musica.json de la canción (por nombre, archivo o ruta)."""
    from . import musica
    return musica.buscar(canciones, nombre)


def cancion_canonica(canciones, nombre):
    """El nombre en musica.json de la canción `nombre` (por nombre, archivo, ruta o parte del nombre), o None."""
    try:
        return _cancion(canciones, nombre)["cancion"]
    except ValueError:
        return None


def tramo_del_segmento(d, segmento_id, p=None, canciones=None, musica_estudio=None):
    """El tramo (musica.tramo) del segmento con su canción y su tramo de estudio/musica.json, más "segmento".
    La canción es siempre la de estudio/musica.json. Si la entrada es automática ("auto": true) y la canción de
    proyecto.json ya es otra, ValueError; sin "auto" o con "auto": false es elección del autor y manda.
    ValueError si el segmento no tiene canción o tramo."""
    from . import musica, proyecto
    p = proyecto.cargar(d) if p is None else p
    seg = _segmento(p, segmento_id)
    canciones = musica.cargar(d) if canciones is None else canciones
    me = (cargar_musica_estudio(d) if musica_estudio is None else musica_estudio)["segmentos"].get(segmento_id)
    if not me:
        raise ValueError(f"el segmento «{segmento_id}» no tiene tramo de música en estudio/musica.json "
                         f"(falta montador proponer)")
    nombre = me["cancion"]
    if me.get("auto") is True and seg.get("cancion") and cancion_canonica(canciones, seg["cancion"]) != nombre:
        raise ValueError(f"el segmento «{segmento_id}» tiene en estudio/musica.json un tramo de «{me['cancion']}» "
                         f"pero su canción es «{seg['cancion']}» (repite montador proponer)")
    e, tr = _cancion(canciones, nombre), me["tramo"]
    if tr.get("saltos"):
        e = a_medida.entrada(d, e, tr["inicio_s"], tr["fin_s"], tr["saltos"])
        t = {**musica.tramo(e), "a_medida": e}
    else:
        t = musica.tramo(e, tr["inicio_s"], tr["fin_s"])
    if me.get("puntos"):
        t["puntos"] = me["puntos"]
    t["segmento"] = segmento_id
    return t


# --- frases --------------------------------------------------------------------------------------------------------

def voces_del_proyecto(d=None, frases=None):
    """Las frases de frases.json que cuentan como voz (las que no están «descartada»)."""
    if frases is None:
        from . import voces
        frases = voces.cargar_frases(d)
    return [f for f in frases if f.get("estado") != "descartada"]


# --- ficheros ------------------------------------------------------------------------------------------------------

def cargar_estudio(d, segmento_id):
    """El contenido de estudio/<id>.json tal cual (trozos o fotos), o None si no existe."""
    try:
        with open(_ruta(d, segmento_id), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def cargar(d, segmento_id):
    """Trozos guardados del segmento `clips` (descartados incluidos), o None si no hay fichero."""
    datos = cargar_estudio(d, segmento_id)
    if datos is None:
        return None
    if "trozos" not in datos:
        raise ValueError(f"estudio/{segmento_id}.json no es de un segmento de clips")
    return datos["trozos"]


def limpiar(trozos):
    res = []
    for t in (normalizar_sonido(t) for t in trozos):
        x = {k: (round(float(t[k]), 3) if k in ("entrada_s", "salida_s") else t[k]) for k in CAMPOS}
        if (t.get("comentario") or "").strip():
            x["comentario"] = t["comentario"].strip()
        for k in EFECTOS:
            if k in t:
                x[k] = t[k]
        for k, mod in (("color", mod_color), ("audio", mod_audio), ("optica", mod_optica), ("encuadre", mod_encuadre), ("titulo", mod_titulos), ("narracion", mod_narracion), ("marcadores", mod_marcadores), ("recuadro", mod_recuadro)):
            if k in x:
                x[k] = mod.limpio(x[k])
                if not x[k]:
                    del x[k]
        if "volumen_puntos" in x and not mod_volumen.limpios(x["volumen_puntos"]):
            del x["volumen_puntos"]
        if t.get("tras") == "inicio":
            x["tras"] = "inicio"
        elif isinstance(t.get("tras"), dict):
            x["tras"] = {"archivo": t["tras"]["archivo"], "entrada_s": round(float(t["tras"]["entrada_s"]), 3)}
        res.append(x)
    return res


def _tras_valido(tras):
    if tras is None or tras == "inicio":
        return True
    return (isinstance(tras, dict) and set(tras) == {"archivo", "entrada_s"} and _archivo_valido(tras["archivo"])
            and isinstance(tras["entrada_s"], (int, float)) and not isinstance(tras["entrada_s"], bool)
            and math.isfinite(tras["entrada_s"]))


def _claves_orden(cs):
    """Clave de orden de cada trozo libre (por `_i`): su hora (fecha del clip, archivo, entrada) o, con `tras`, justo
    detrás del trozo al que sigue (o al principio). Las cadenas (A tras B tras C) se siguen; un ciclo o un destino que
    ya no está elegido vuelven a la hora del trozo. -> ({_i: clave}, avisos)."""
    propia = {c["_i"]: (1, c["_inicio"], c["archivo"], c["entrada_s"], c["_i"]) for c in cs}
    por_i = {c["_i"]: c for c in cs}
    avisos = []

    def destino(c):
        tr = c.get("tras")
        if not isinstance(tr, dict): return None
        mismos = [o for o in cs if o["archivo"] == tr["archivo"] and o is not c]
        if not mismos: return None
        return min(mismos, key=lambda o: abs(o["entrada_s"] - tr["entrada_s"]))

    def clave(c, vistos):
        tr = c.get("tras")
        if tr == "inicio":
            return (0, c["_i"])
        d = destino(c)
        if tr is not None and d is None:
            avisos.append(f"{_nombre(c['_i'], c)}: el trozo tras el que iba ya no está elegido; va en su hora")
        if d is None or d["_i"] in vistos:
            return propia[c["_i"]]
        return clave(d, vistos | {c["_i"]}) + (c["_i"],)

    return {i: clave(c, {i}) for i, c in por_i.items()}, avisos


def guardar(d, segmento_id, trozos, tramo=None, voces=None):
    """Valida y escribe estudio/<id>.json de forma atómica (sobrescribe). ValueError con los errores si no vale.
    `tramo` y `voces` por defecto: los del proyecto (tramo_del_segmento y frases.json)."""
    validar_id(segmento_id)
    if tramo is None: tramo = tramo_del_segmento(d, segmento_id)
    if voces is None: voces = voces_del_proyecto(d)
    errores = validar(trozos, tramo, voces)
    if errores: raise ValueError("; ".join(errores))
    _escribir_json(_ruta(d, segmento_id), {"segmento": segmento_id, "trozos": limpiar(trozos)})


def validar_fotos(datos):
    errores = []
    fotos = datos.get("fotos") if isinstance(datos, dict) else None
    if not isinstance(fotos, list) or not all(_archivo_valido(f) for f in fotos):
        return ["«fotos» debe ser una lista de archivos del catálogo"]
    if len(set(fotos)) != len(fotos): errores.append("hay fotos repetidas")
    if fotos and datos.get("final") not in fotos: errores.append("«final» debe ser una de las fotos")
    if not fotos and datos.get("final") is not None: errores.append("«final» sin fotos")
    c = datos.get("compases_por_foto")
    if not isinstance(c, int) or isinstance(c, bool) or c < 1: errores.append("«compases_por_foto» debe ser ≥ 1")
    giros = datos.get("giros")
    if giros is not None and not (isinstance(giros, dict) and all(
            _archivo_valido(k) and isinstance(v, int) and not isinstance(v, bool) and v in GIROS
            for k, v in giros.items())):
        errores.append("«giros» debe ser {foto: 0, 90, 180 o 270}")
    efectos = datos.get("efectos")
    if efectos is not None:
        if not (isinstance(efectos, dict) and all(_archivo_valido(k) and isinstance(v, dict)
                                                  for k, v in efectos.items())):
            errores.append("«efectos» debe ser {foto: {zoom, zoom_pct, fundido_img_entrada_s, fundido_img_salida_s, encadenado_s, transicion, color, encuadre}}")
        else:
            for k, v in efectos.items():
                if set(v) - set(IMAGEN):
                    errores.append(f"«efectos» de {k}: campos {sorted(v)}; se esperan {', '.join(IMAGEN)}")
                    continue
                err = _imagen_invalida(v, True)
                if err:
                    errores.append(f"«efectos» de {k}: {err}")
    return errores


def giros_limpios(datos):
    """Los giros distintos de 0 (grados en el sentido de las agujas del reloj, sobre la orientación EXIF)."""
    return {k: v for k, v in sorted((datos.get("giros") or {}).items()) if v}


def efectos_limpios(datos):
    """Los efectos de imagen de las fotos ({foto: {zoom, zoom_pct, fundido_img_*}}) sin lo que no dice nada: un
    `zoom_pct` de 8 (el de por defecto) o un fundido de 0 se quitan, y una foto sin ningún campo no aparece. A
    diferencia de un vídeo, una foto con `zoom: "ninguno"` lo conserva: sin `zoom` hace el zoom lento de siempre."""
    res = {}
    for foto, v in sorted((datos.get("efectos") or {}).items()):
        x = {}
        for k in IMAGEN:
            if k not in v:
                continue
            if k == "zoom_pct" and v[k] == ZOOM_PCT_DEFECTO:
                continue
            if (k.startswith("fundido_img") or k == "encadenado_s") and not v[k]:
                continue
            limpio = {"color": mod_color.limpio, "encuadre": mod_encuadre.limpio, "titulo": mod_titulos.limpio, "narracion": mod_narracion.limpio, "marcadores": mod_marcadores.limpio}.get(k)
            x[k] = limpio(v[k]) if limpio else v[k]
            if limpio and not x[k]:
                del x[k]
        if not x.get("encadenado_s") or x.get("transicion") == "disolver":
            x.pop("transicion", None)
        if x:
            res[foto] = x
    return res


def guardar_fotos(d, segmento_id, datos):
    """Valida y escribe estudio/<id>.json de un segmento `fotos`: {"fotos": [...], "final", "compases_por_foto"} y,
    si hay alguna girada, "giros" ({foto: grados}; también de fotos aún no elegidas) y, si alguna tiene efectos de
    imagen, "efectos" ({foto: {zoom, zoom_pct, fundido_img_entrada_s, fundido_img_salida_s, color}})."""
    errores = validar_fotos(datos)
    if errores: raise ValueError("; ".join(errores))
    res = {"segmento": segmento_id, "fotos": list(datos["fotos"]), "final": datos.get("final"),
           "compases_por_foto": datos["compases_por_foto"]}
    if giros_limpios(datos):
        res["giros"] = giros_limpios(datos)
    if efectos_limpios(datos):
        res["efectos"] = efectos_limpios(datos)
    _escribir_json(_ruta(d, segmento_id), res)


# --- composición ---------------------------------------------------------------------------------------------------

def _repartir(cs, cap):
    """Ajusta los compases de `cs` (cuadrados, sin ancla) a `cap`: quita compás a compás al más largo sin bajar de
    MIN_RECORTE. Los trozos de voz no se tocan (como los anclados).
    -> (compases por trozo, compases que faltan, compases que sobran)."""
    n = [c["compases"] for c in cs]
    sobra = sum(n) - cap
    while sobra > 0:
        j = max((j for j in range(len(n)) if n[j] > MIN_RECORTE and not cs[j].get("voz")), key=lambda j: n[j],
                default=None)
        if j is None: break
        n[j] -= 1; sobra -= 1
    return n, max(0, -sobra), max(0, sobra)


def _desajuste(cs, cap):
    """(compases fuera, recortes) si `cs` llena un hueco de `cap` compases."""
    hi = sum(c["compases"] for c in cs)
    lo = sum(c["compases"] if c.get("voz") else min(c["compases"], MIN_RECORTE) for c in cs)
    return max(0, lo - cap) + max(0, cap - hi), max(0, hi - cap)


def _colocar(cs, tramo):
    """Coloca los trozos cuadrados: el estribillo en su compás, el final cerrando y los demás, en orden, en los huecos
    que dejan (repartidos entre antes y después del estribillo como mejor llenen ambos).
    -> ([(trozo, compás de inicio, compases)], s que faltan, s que sobran)."""
    N = _compases(tramo)
    tc = _tc(tramo)
    est = next((c for c in cs if c.get("ancla") == "estribillo"), None)
    fin = next((c for c in cs if c.get("ancla") == "final"), None)
    claves, _ = _claves_orden([c for c in cs if not c.get("ancla")])
    libres = sorted((c for c in cs if not c.get("ancla")), key=lambda c: claves[c["_i"]])
    fin_libre = N - fin["compases"] if fin else N
    if fin_libre < 0: raise ValueError(f"{_nombre(fin['_i'], fin)}: el final es más largo que el tramo")
    colocados = []
    if est is not None:
        if tramo.get("estribillo_s") is None:
            raise ValueError("ancla «estribillo» en un tramo sin estribillo (estribillo_s es null)")
        p = tramo["pulsos"]
        e = min(range(N + 1), key=lambda k: abs(tramo["inicio_s"] + p[tc * k] - tramo["estribillo_s"]))
        if e + est["compases"] > fin_libre:
            raise ValueError(f"{_nombre(est['_i'], est)}: el estribillo (compás {e + 1}, {est['compases']} compases) "
                             f"no cabe antes del final")
        resto = fin_libre - e - est["compases"]
        mejor = min(range(len(libres) + 1), key=lambda k: tuple(
            x + y for x, y in zip(_desajuste(libres[:k], e), _desajuste(libres[k:], resto))) + (k,))
        huecos = [(0, e, libres[:mejor]), (e + est["compases"], fin_libre, libres[mejor:])]
        colocados.append((est, e, est["compases"]))
    else:
        huecos = [(0, fin_libre, libres)]
    if fin is not None: colocados.append((fin, fin_libre, fin["compases"]))
    falta = sobra = 0.0
    for a, b, grupo in huecos:
        n, fl, sb = _repartir(grupo, b - a)
        k = a
        for c, m in zip(grupo, n):
            colocados.append((c, k, m)); k += m
        if fl: falta += _t(tramo, b) - _t(tramo, k)
        if sb: sobra += _t(tramo, k) - _t(tramo, b)
    colocados.sort(key=lambda x: (x[1], x[0].get("ancla") is not None))
    return colocados, falta, sobra


def componer(trozos, tramo, catalogo, voces):
    """Monta los trozos `elegido` sobre el tramo: cuadra, ordena (fecha del clip y entrada_s), coloca las anclas
    (estribillo en el compás de estribillo_s, final cerrando) y ajusta el total.
    -> {"tomas": [...], "avisos": [...], "falta_s": s, "sobra_s": s}. Cada toma: archivo, entrada_s, salida_s,
    t_segmento_s (s desde el inicio del tramo), voz, ancla y compases (y voz_inicio_s/voz_fin_s/voz_texto si la
    voz casa con alguna frase). ValueError si un trozo no se puede montar."""
    por_archivo = indice(catalogo)
    elegidos = [(i, t) for i, t in enumerate(trozos) if t.get("estado") == "elegido"]
    aperturas = [(i, t) for i, t in elegidos if t.get("ancla") == "apertura"]
    elegidos = [(i, t) for i, t in elegidos if t.get("ancla") != "apertura"]
    cs = []
    for i, t in elegidos:
        n = _nombre(i, t)
        c = por_archivo.get(t["archivo"])
        if c is None: raise ValueError(f"{n}: el archivo no está en el catálogo")
        if t["salida_s"] > (c.get("duracion_s") or 0) + 0.05:
            raise ValueError(f"{n}: acaba después del final del clip ({c.get('duracion_s')} s)")
        try: q = cuadrar(t, tramo)
        except ValueError as x: raise ValueError(f"{n}: {x}") from None
        q["_i"] = i; q["_inicio"] = c.get("fecha") or c.get("inicio") or ""
        cs.append(q)
    for k in ("estribillo", "final"):
        if sum(1 for c in cs if c.get("ancla") == k) > 1: raise ValueError(f"hay más de un trozo con ancla «{k}»")
    for c in cs: c["_n0"] = c["compases"]
    nmin_final = _min_final_compases(tramo)
    colocados, falta, sobra = [], 0.0, 0.0
    for _ in range(sum(c["compases"] for c in cs) + 1):
        colocados, falta, sobra = _colocar(cs, tramo)
        # la rejilla no es regular: si en su sitio los compases no caben en el rango, el trozo pierde uno
        largos = [c for c, k, m in colocados
                  if _t(tramo, k + m) - _t(tramo, k) > mod_velocidad.largo(c) + EPS]
        if not largos: break
        for c in largos:
            c["compases"] -= 1
            if c["compases"] < 1 or (c.get("ancla") == "final" and c["compases"] < nmin_final):
                raise ValueError(f"{_nombre(c['_i'], c)}: en su sitio del tramo sus compases no caben en el rango")
    avisos = _claves_orden([c for c in cs if not c.get("ancla")])[1] + [f"{_nombre(c['_i'], c)}: recortado de {c['_n0']} a {m} compases para que quepa"
              for c, k, m in colocados if m < c["_n0"]]
    tomas = []
    for c, k, m in colocados:
        dur = _t(tramo, k + m) - _t(tramo, k)
        f = _frase(c, voces, tramo.get("segmento")) if c["voz"] else None
        q = _centrar(dict(c), dur, f[0] if f else None)
        toma = {"archivo": c["archivo"], "entrada_s": q["entrada_c"], "salida_s": round(q["entrada_c"] + dur * mod_velocidad.de(c), 3),
                "t_segmento_s": round(_t(tramo, k), 3), "voz": bool(c["voz"]), "ancla": c.get("ancla"),
                "compases": m, "trozo_entrada_s": round(c["entrada_s"], 3),
                "trozo_salida_s": round(c["salida_s"], 3)}
        if c.get("tras") is not None:
            toma["tras"] = c["tras"]
        if c.get("comentario"):
            toma["comentario"] = c["comentario"]
        toma.update(efectos_de(c))
        if f:
            vs = f[1]
            toma["voz_frases"] = _frases_de(vs)
            # la voz nunca sale de la toma: si la toma corta la frase, se oye solo lo que cae dentro
            vi = max(min(v["inicio_s"] for v in vs), toma["entrada_s"])
            vf = min(max(v["fin_s"] for v in vs), toma["salida_s"])
            if vf > vi + EPS:
                toma.update(voz_inicio_s=round(vi, 3), voz_fin_s=round(vf, 3),
                            voz_texto=" ".join(v.get("texto", "") for v in sorted(vs, key=lambda v: v["inicio_s"])))
        tomas.append(toma)
    for x, y in zip(tomas, tomas[1:]):
        if x["archivo"] == y["archivo"]:
            avisos.append(f"salto dentro del mismo vídeo: {x['archivo']} ({x['entrada_s']}–{x['salida_s']} y "
                          f"{y['entrada_s']}–{y['salida_s']})")
    falta = round(falta, 3); sobra = round(sobra, 3)
    if falta > 0: avisos.append(f"falta material: {_s(falta)} sin cubrir del tramo")
    if sobra > 0: avisos.append(f"sobra material: {_s(sobra)} que no caben ni recortando a {MIN_RECORTE} compases")
    apertura_s = 0.0
    if aperturas:
        # la apertura va antes de la música: entera (en fotogramas), con su sonido; lo demás se corre detrás. Si son varios trozos, uno tras
        # otro como están en la lista
        delante, fotogramas = [], 0
        for i, t in aperturas:
            c = por_archivo.get(t["archivo"])
            if c is None: raise ValueError(f"{_nombre(i, t)}: el archivo no está en el catálogo")
            if t["salida_s"] > (c.get("duracion_s") or 0) + 0.05:
                raise ValueError(f"{_nombre(i, t)}: acaba después del final del clip ({c.get('duracion_s')} s)")
            f = _frase(t, voces, tramo.get("segmento"))
            # fotogramas enteros, sin pasar del rango que marcó el autor
            n = math.floor(mod_velocidad.largo(t) * FPS_APERTURA + 1e-6)
            delante.append({"archivo": t["archivo"], "entrada_s": round(t["entrada_s"], 3),
                            "salida_s": round(t["entrada_s"] + n / FPS_APERTURA * mod_velocidad.de(t), 3), "t_segmento_s": round(fotogramas / FPS_APERTURA, 3), "voz": True,
                            "ancla": "apertura", "compases": 0,
                            "trozo_entrada_s": round(t["entrada_s"], 3),
                            "trozo_salida_s": round(t["salida_s"], 3),
                            **({"comentario": t["comentario"]} if t.get("comentario") else {}),
                            **({"voz_frases": _frases_de(f[1])} if f else {}),
                            **efectos_de(t, voz=True)})
            fotogramas += n
        if len(delante) > 1:
            for k, x in enumerate(delante):                 # entre dos trozos el sonido no se apaga: se empalma (ver render.JUNTA_S)
                x["junta"] = ("salida" if k == 0 else "entrada" if k == len(delante) - 1 else "las dos")
        apertura_s = round(fotogramas / FPS_APERTURA, 3)
        for x in tomas:
            x["t_segmento_s"] = round(x["t_segmento_s"] + apertura_s, 3)
        tomas[:0] = delante
    return {"tomas": tomas, "avisos": avisos, "falta_s": falta, "sobra_s": sobra, "apertura_s": apertura_s}


def componer_segmento(d, segmento_id, tramo=None):
    """componer con lo guardado del proyecto: estudio/<id>.json, su tramo, catalogo.json y frases.json. `tramo`: el
    ya calculado del segmento (si no, se calcula)."""
    from . import catalogo as cat
    trozos = cargar(d, segmento_id)
    if trozos is None:
        raise ValueError(f"no hay estudio/{segmento_id}.json (falta montador proponer)")
    return componer(trozos, tramo or tramo_del_segmento(d, segmento_id), cat.cargar(d), voces_del_proyecto(d))


# --- propuestas para el estudio ------------------------------------------------------------------------------------

def segundos(m):
    """Instante de un momento del catálogo «m:ss – texto» (o «h:mm:ss – …»), o None."""
    try:
        partes = str(m).split(" ")[0].split(":")
        if not 2 <= len(partes) <= 3: return None
        s = 0
        for x in partes: s = s * 60 + int(x)
        return s
    except ValueError:
        return None


def _proxy(d, e):
    """Ruta del proxy relativa al proyecto si existe en disco; si no, None."""
    rel = e.get("proxy") or (f"proxies/{e['id']}.mp4" if e.get("id") else None)
    if rel and d and os.path.isfile(os.path.join(d, rel)):
        return rel
    return None


def propuestas_del_segmento(d, segmento_id, catalogo=None, frases=None):
    """Los trozos de estudio/<id>.json (descartados incluidos) con lo que necesita el estudio para enseñarlos:
    descripcion, momento (el primero del catálogo que cae en el rango), dia, fecha, proxy (relativo al proyecto, o
    None si no está en disco), duracion_clip_s y, en los de voz, texto (las frases que solapa). None si el segmento
    aún no tiene propuesta."""
    from . import catalogo as cat
    trozos = cargar(d, segmento_id)
    if trozos is None:
        return None
    idx = indice(cat.cargar(d) if catalogo is None else catalogo)
    voces = voces_del_proyecto(d, frases)
    res = []
    for t in trozos:
        c = idx.get(t["archivo"]) or {}
        momento = ""
        for m in c.get("momentos") or ():
            s = segundos(m)
            if s is not None and t["entrada_s"] <= s <= t["salida_s"]:
                momento = m; break
        f = _frase(t, voces, segmento_id) if t["voz"] else None
        res.append(dict(t, descripcion=c.get("descripcion", ""), momento=momento, dia=c.get("dia"),
                        fecha=c.get("fecha", ""), proxy=_proxy(d, c), duracion_clip_s=c.get("duracion_s"),
                        texto=" ".join(v.get("texto", "") for v in sorted(f[1], key=lambda v: v["inicio_s"]))
                        if f else ""))
    return res
