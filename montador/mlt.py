"""Proyecto de Shotcut (MLT) del montaje: los segmentos como clips en V1 y la música en A1.

V1 lleva un clip por segmento, con su audio (la mezcla con voces, fundidos y limitador), en su sitio de la línea
de tiempo; entre segmento y segmento queda el hueco negro de la transición. Los clips apuntan al vídeo final
(«<título> vN.mp4», que no cambia) recortado en cada segmento, no a los renders de previas/ (que se rehacen).
A1 lleva la canción de cada segmento en su tramo, silenciada (la mezcla ya está en V1): sirve de referencia para
rehacer la mezcla en Shotcut. Se valida con el melt del snap de Shotcut (`validar`).
"""
import os
import subprocess
import xml.etree.ElementTree as ET

from .render import FPS

MELT = "/snap/shotcut/current"


def _prop(el, nombre, valor):
    ET.SubElement(el, "property", name=nombre).text = str(valor)


def _producer(root, pid, ruta, ini, frames, solo_audio=False, comentario=None, titulo=None):
    p = ET.SubElement(root, "producer", id=pid, **{"in": str(ini), "out": str(ini + frames - 1)})
    _prop(p, "length", ini + frames)
    _prop(p, "eof", "pause")
    _prop(p, "resource", ruta)
    _prop(p, "mlt_service", "avformat-novalidate")
    _prop(p, "seekable", 1)
    if solo_audio:
        _prop(p, "video_index", -1)
    _prop(p, "shotcut:caption", titulo or os.path.basename(ruta))
    if comentario:
        _prop(p, "shotcut:comment", comentario)
    return p


def _entry(pl, pid, ini, frames):
    ET.SubElement(pl, "entry", producer=pid, **{"in": str(ini), "out": str(ini + frames - 1)})


def _pista(pid, nombre, video):
    pl = ET.Element("playlist", id=pid)
    _prop(pl, "shotcut:video" if video else "shotcut:audio", 1)
    _prop(pl, "shotcut:name", nombre)
    return pl


def xml(segmentos, alto=1080, titulo=""):
    """El XML del proyecto. `segmentos`: [{id, titulo, ruta, desde_s, dur_s, en_s, musica: {ruta, inicio_s}|None}]
    (`ruta` y `desde_s`: el vídeo y el instante donde empieza el segmento dentro de él; `en_s`: su sitio en la
    línea de tiempo)."""
    W, H = alto * 16 // 9, alto
    piezas = []
    for k, s in enumerate(segmentos):
        en, frames, src = round(s["en_s"] * FPS), round(s["dur_s"] * FPS), round(s.get("desde_s", 0) * FPS)
        piezas.append((k, s, en, frames, src))
    total = max((en + fr for _, _, en, fr, _ in piezas), default=1)
    root = ET.Element("mlt", LC_NUMERIC="C", version="7.42.0", title="Shotcut version 26.10.3",
                      producer="main_bin")
    ET.SubElement(root, "profile", description=f"HD {alto}p 25 fps", width=str(W), height=str(H),
                  progressive="1", sample_aspect_num="1", sample_aspect_den="1",
                  display_aspect_num="16", display_aspect_den="9",
                  frame_rate_num=str(FPS), frame_rate_den="1", colorspace="709")
    bin_ = ET.SubElement(root, "playlist", id="main_bin")
    _prop(bin_, "xml_retain", 1)
    fondo = ET.SubElement(root, "producer", id="black", **{"in": "0", "out": str(total - 1)})
    _prop(fondo, "mlt_service", "color")
    _prop(fondo, "resource", "black")
    _prop(fondo, "length", total)

    v1 = _pista("V1", "Segmentos", True)
    a1 = _pista("A1", "Música (referencia)", False)
    pos_v = pos_a = 0
    for k, s, en, frames, src in piezas:
        if frames <= 0:
            continue
        if en > pos_v:
            ET.SubElement(v1, "blank", length=str(en - pos_v))
        _producer(root, f"seg{k + 1}", s["ruta"], src, frames, titulo=s.get("titulo") or s.get("id"),
                  comentario=f"Segmento {s.get('id')}")
        _entry(v1, f"seg{k + 1}", src, frames)
        pos_v = en + frames
        m = s.get("musica")
        if m and m.get("ruta"):
            if en > pos_a:
                ET.SubElement(a1, "blank", length=str(en - pos_a))
            ini = round(m["inicio_s"] * FPS)
            _producer(root, f"musica{k + 1}", m["ruta"], ini, frames, solo_audio=True,
                      comentario=f"Canción del segmento {s.get('id')} (sin fundidos: la mezcla está en V1)")
            _entry(a1, f"musica{k + 1}", ini, frames)
            pos_a = en + frames
    root.extend([v1, a1])
    tr = ET.SubElement(root, "tractor", id="tractor0", title=titulo or "Shotcut version 26.10.3",
                       **{"in": "0", "out": str(total - 1)})
    _prop(tr, "shotcut", 1)
    _prop(tr, "shotcut:projectAudioChannels", 2)
    _prop(tr, "shotcut:projectFolder", 1)
    ET.SubElement(tr, "track", producer="black")
    ET.SubElement(tr, "track", producer="V1")
    ET.SubElement(tr, "track", producer="A1", hide="both")      # silenciada: la mezcla ya está en V1
    trans = [(("a_track", 0), ("b_track", 1), ("compositing", 0), ("distort", 0), ("rotate_center", 0),
              ("mlt_service", "qtblend"), ("threads", 0))]
    for b in (1, 2):
        trans.append((("a_track", 0), ("b_track", b), ("mlt_service", "mix"), ("always_active", 1), ("sum", 1)))
    for i, props in enumerate(trans):
        t = ET.SubElement(tr, "transition", id=f"transition{i}")
        for k_, v in props:
            _prop(t, k_, v)
    ET.indent(root)
    return '<?xml version="1.0" standalone="no"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def escribir(p, segmentos, salida):
    """Escribe el proyecto de Shotcut en `salida` (exclusivo: FileExistsError si ya existe).
    p: directorio del proyecto (el título va en el tractor); segmentos: los de `xml`."""
    titulo = ""
    try:
        from . import proyecto
        titulo = proyecto.cargar(p).get("titulo", "")
    except (OSError, ValueError, TypeError):
        pass
    contenido = xml(segmentos, titulo=titulo)
    os.makedirs(os.path.dirname(os.path.abspath(salida)), exist_ok=True)
    with open(salida, "x", encoding="utf-8") as f:
        f.write(contenido)


def hay_melt(s=MELT):
    return os.path.isfile(os.path.join(s, "bin", "melt"))


def validar(ruta, s=MELT):
    """melt <mlt> -consumer null con el Shotcut del snap. RuntimeError si no sale con 0."""
    entorno = dict(os.environ, LD_LIBRARY_PATH=f"{s}/lib", MLT_REPOSITORY=f"{s}/lib/mlt-7",
                   MLT_DATA=f"{s}/share/mlt-7", MLT_PROFILES_PATH=f"{s}/share/mlt-7/profiles",
                   QT_PLUGIN_PATH=f"{s}/lib/qt6", QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([f"{s}/bin/melt", ruta, "-consumer", "null"], env=entorno, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        ultima = ((r.stderr or "").strip().splitlines() or ["sin mensaje"])[-1]
        raise RuntimeError(f"melt no valida {ruta}: {ultima}")
