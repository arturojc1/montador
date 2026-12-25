"""Imagen dentro de imagen: otro vídeo o una foto, en pequeño, sobre un clip (el campo `recuadro` del trozo).

Va horneado, como el fundido encadenado: en la toma al montar y en su copia corregida para la vista previa (corregidos.py), así que
reproducirlo cuesta lo mismo que un clip cualquiera. En pausa, mientras no hay copia, lo dibuja la página (recuadro.js) en el mismo
sitio (`sitio`). Va mudo, a velocidad normal y debajo de los textos; el zoom del clip lo amplía con la imagen, y por eso se coloca un poco
más adentro: que no se salga cuando el zoom está al máximo."""
import math
import os
import tempfile

import numpy as np

from . import titulos

CAMPOS = ("archivo", "entrada_s", "posicion", "tam", "forma", "borde", "desde_s", "dura_s")
FORMAS = ("entera", "cuadrada", "circulo")
POSICION = "arriba-derecha"
TAM, TAM_MIN, TAM_MAX = 30, 10, 60      # % del ancho y del alto del cuadro: el hueco en el que cabe
MARGEN = 0.05                           # hasta el borde del cuadro, en partes de su alto
BORDE = 0.005                           # grosor del borde blanco y radio de las esquinas, en partes del alto del cuadro
RADIO = 0.012
DURA_MIN = 0.5
FUNDIDO_S = 0.24                        # al aparecer y al irse a mitad del clip; con el clip entero, entra y sale con él
COLA_S = 1.6                            # lo que sigue detrás del final del clip, por si el siguiente se funde con él
_num = titulos._num


def invalido(r):
    """El fallo de un recuadro, o None si vale."""
    if not isinstance(r, dict):
        return "el recuadro debe ser un objeto con su archivo"
    de_mas = sorted(set(r) - set(CAMPOS))
    if de_mas:
        return f"recuadro: campo desconocido «{de_mas[0]}» (valen {', '.join(CAMPOS)})"
    if not isinstance(r.get("archivo"), str) or not r["archivo"].strip():
        return "recuadro: falta el archivo"
    if "posicion" in r and r["posicion"] not in titulos.POSICIONES:
        return f"recuadro: «posicion» debe ser {', '.join(titulos.POSICIONES)}"
    if "forma" in r and r["forma"] not in FORMAS:
        return f"recuadro: «forma» debe ser {', '.join(FORMAS)}"
    if "tam" in r and not (_num(r["tam"]) and TAM_MIN <= r["tam"] <= TAM_MAX):
        return f"recuadro: «tam» va de {TAM_MIN} a {TAM_MAX} (% del cuadro)"
    if "borde" in r and not isinstance(r["borde"], bool):
        return "recuadro: «borde» debe ser true o false"
    for k in ("entrada_s", "desde_s"):
        if k in r and not (_num(r[k]) and r[k] >= 0):
            return f"recuadro: «{k}» debe ser 0 o más"
    if r.get("dura_s") is not None and not (_num(r["dura_s"]) and r["dura_s"] >= DURA_MIN):
        return f"recuadro: «dura_s» debe ser {DURA_MIN} o más"
    return None


def limpio(r):
    """El recuadro sin lo que ya es de por defecto; {} si no hay archivo."""
    if not isinstance(r, dict) or not r.get("archivo"):
        return {}
    defecto = {"entrada_s": 0, "posicion": POSICION, "tam": TAM, "forma": "entera", "borde": True, "desde_s": 0, "dura_s": None}
    return {"archivo": r["archivo"]} | {k: round(r[k], 3) if _num(r[k]) else r[k] for k in CAMPOS[1:] if k in r and r[k] != defecto[k]}


def ventana(r, largo, queda=None):
    """[desde, hasta] en segundos del clip, que dura `largo`; `queda`: lo que da el vídeo del recuadro desde su entrada."""
    a = max(0.0, min(r.get("desde_s") or 0, largo - DURA_MIN))
    b = min(largo, a + r["dura_s"]) if r.get("dura_s") else largo
    return a, b if queda is None else min(b, a + max(queda, 0))


def partir(r, largo, corte):
    """Los recuadros de las dos mitades de un clip que dura `largo` cortado en `corte` (segundos del clip); {} donde no se vería."""
    a, b = ventana(r, largo)
    res = []
    for ini, fin in ((0.0, corte), (corte, largo)):
        x, y = max(a, ini), min(b, fin)
        if y - x < DURA_MIN:
            res.append({})
            continue
        m = dict(r, entrada_s=(r.get("entrada_s") or 0) + x - a, desde_s=x - ini, dura_s=None if y >= fin - 1e-6 else y - x)
        res.append(limpio({k: v for k, v in m.items() if v is not None}))
    return res


def sitio(r, aspecto, zoom=1.0, cuadro=16 / 9):
    """(x, y, ancho, alto) en partes del cuadro (en uno más estrecho que el de 16:9, algo mayor). `aspecto`: ancho/alto de lo que se enseña; `zoom`: lo más que llega a ampliar
    el zoom del clip. Como `recSitio` en recuadro.js."""
    t = min(r.get("tam", TAM) / 100 * math.sqrt(max(16 / 9 / cuadro, 1)), 0.9)
    a = (1 if r.get("forma", "entera") != "entera" else aspecto) / cuadro        # en partes del cuadro: 1 es su misma forma
    w, h = (t, t / a) if a >= 1 else (t * a, t)
    n = titulos.POSICIONES[r.get("posicion", POSICION)] - 1
    ex, ey = (0.5 - MARGEN / max(cuadro, 1)) / zoom, (0.5 - MARGEN * min(cuadro, 1)) / zoom
    x = (0.5 - ex, 0.5 - w / 2, 0.5 + ex - w)[n % 3]
    y = (0.5 + ey - h, 0.5 - h / 2, 0.5 - ey)[n // 3]
    return x, y, w, h


def zoom_maximo(c, pct_defecto=8.0):
    """Lo más que amplía el zoom del clip `c`."""
    return 1 + (c.get("zoom_pct") or pct_defecto) / 100 if c.get("zoom") in ("acercar", "alejar") else 1.0


def _mascara(w, h, radio, dentro=0.0):
    """Cuánto cubre (0 a 1, con el canto suave) el rectángulo de esquinas redondas de w×h metido `dentro` px."""
    y, x = np.mgrid[0:h, 0:w] + 0.5
    r = max(min(radio, w / 2, h / 2) - dentro, 0)
    dx, dy = np.abs(x - w / 2) - (w / 2 - dentro - r), np.abs(y - h / 2) - (h / 2 - dentro - r)
    d = np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) + np.minimum(np.maximum(dx, dy), 0) - r
    return np.clip(0.5 - d, 0, 1)


def _pam(img):
    """Una imagen (alto, ancho, 4) de 8 bits en un fichero temporal que ffmpeg lee tal cual."""
    fd, ruta = tempfile.mkstemp(prefix="recuadro_", suffix=".pam")
    with os.fdopen(fd, "wb") as f:
        f.write(b"P7\nWIDTH %d\nHEIGHT %d\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n" % (img.shape[1], img.shape[0]))
        f.write(img.astype(np.uint8).tobytes())
    return ruta


def poner(base, salida, k, r, ruta, aspecto, marco, tramo, borrar, fps=25, zoom=1.0, foto=None, recorte="", revela=(), tinte=()):
    """(argumentos de entrada, grafo) que ponen el recuadro `r` sobre [base] (a `fps`) y dejan el resultado en [salida], sin más filtros
    detrás. Usa las entradas de `k` a `k + 2`.

    ruta, aspecto: lo que se enseña y su ancho/alto; foto: None si es un vídeo, o los filtros que la enderezan («» si ya lo está);
    recorte: el que le quita las bandas a un proxy; revela: los filtros que lo pasan a color normal; tinte: los del color de todo el montaje, ya en yuv. marco: (x, y, ancho, alto) en px del cuadro que se verá dentro de [base].
    tramo: (cuándo empieza la toma en [base], lo que dura, lo que da el vídeo). borrar: donde se apunta el fichero temporal del borde."""
    ini, largo, queda = tramo
    a, b = ventana(r, largo, queda)
    mx, my, mw, mh = marco
    x, y, w, h = sitio(r, aspecto, zoom, mw / mh if mw / mh < 1.7 else 16 / 9)
    lado = min(mw, mh)
    par = lambda v: max(int(v / 2 + 0.5) * 2, 2)
    w, h = par(w * mw), par(h * mh)
    x, y = par(mx + x * mw), par(my + y * mh)
    antes, detras = a <= 1e-6, b >= largo - 1e-6          # entra y sale con el clip: se ve también en los márgenes de la copia
    dura = b - a + (COLA_S if detras else 0)
    # la forma y el borde, en una imagen: lo que tapa la foto es blanco; su transparencia, el borde
    grosor = BORDE * lado if r.get("borde", True) else 0
    radio = min(w, h) / 2 if r.get("forma") == "circulo" else RADIO * lado
    forma = _mascara(w, h, radio)
    aro = np.zeros((h, w, 4))
    aro[..., :3], aro[..., 3] = 255, 255 * (1 - _mascara(w, h, radio, grosor)) if grosor else 0
    borrar += [_pam(np.repeat((255 * forma)[..., None], 4, 2)), _pam(aro)]
    entrada = [*(["-noautorotate"] if foto is not None else ["-ss", f"{r.get('entrada_s') or 0:.3f}", "-t", f"{dura + 0.5:.3f}"]), "-i", ruta,
               "-i", borrar[-2], "-i", borrar[-1]]
    entera = r.get("forma", "entera") == "entera"
    encaje = (f"scale={w}:{h}:flags=lanczos{'' if entera else ':force_original_aspect_ratio=increase'}{'' if foto is not None else ':out_range=tv'}"
              + ("" if entera else f",crop={w}:{h}"))
    if foto is not None:
        imagen = f"{foto}{encaje},format=gbrp,loop=loop=-1:size=1:start=0,setpts=N/{fps}/TB,setparams=range=tv,scale=out_color_matrix=bt709:out_range=tv"
    else:
        imagen = f"{recorte}setpts=PTS-STARTPTS,fps={fps},{encaje}{''.join(',' + x for x in revela)}"
    n = max(1, round(dura * fps))
    final = [f"fade=t=in:st=0:d={FUNDIDO_S}:alpha=1"] if not antes else []
    if not detras:
        final.append(f"fade=t=out:st={max(b - a - FUNDIDO_S, 0):.3f}:d={FUNDIDO_S}:alpha=1")
    t0 = round((ini + a) * fps) / fps
    if antes and t0:
        final.append(f"tpad=start_mode=clone:start_duration={t0:.3f}")
    elif t0:
        final.append(f"setpts=PTS+{t0:.3f}/TB")
    return entrada, (
        f"[{k}:v]{imagen},setsar=1,format=yuv420p{''.join(',' + x for x in tinte)},tpad=stop_mode=clone:stop_duration=2,trim=end_frame={n}[rec_i];"
        f"[{k + 2}:v]format=yuva420p[rec_b];[rec_i][rec_b]overlay=eof_action=repeat,format=yuva420p[rec_o];"
        f"[{k + 1}:v]format=rgba,extractplanes=r[rec_m];[rec_o][rec_m]alphamerge{''.join(',' + f for f in final)}[rec_f];"
        f"[{base}][rec_f]overlay=x={x}:y={y}:eof_action=pass,format=yuv420p[{salida}]")
