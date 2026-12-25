"""Render de un segmento `fotos`: cada foto encajada sobre negro, con un zoom lento subpíxel, cambiando en el compás;
la última se mantiene hasta el final del tramo (~12 s). La música lleva los mismos fundidos y limitador que los
segmentos de clips.

El zoom es subpíxel y sin temblor: cada foto se escala y encaja una sola vez y después el filtro `perspective`
(interpolación cúbica, coordenadas en coma flotante evaluadas en cada fotograma) toma en cada fotograma el
rectángulo centrado de tamaño W/z × H/z, con z = 1 + ZOOM_POR_S·t. No hay redondeo de posición a píxeles enteros
(lo que hace temblar a `zoompan`). No necesita numpy.

Una foto con `zoom` propio (acercar, alejar o ninguno) usa ese en vez del zoom lento; sus fundidos de imagen van
detrás (ver render.zoom_de y render.fundidos_imagen).
"""
import functools
import os
import re
import subprocess

from . import color, encadenado, encuadre, mezcla, narracion, render, titulos
from .render import FPS

ZOOM_POR_S = 0.008          # el zoom crece lo mismo por segundo en todas: 2 compases a 120 bpm ≈ ×1,03; 12 s ≈ ×1,10
FINAL_S = 12.0              # duración esperada de la foto final
AVISO_FINAL_S = (8.0, 16.0) # fuera de este margen, aviso

ROTACION = {1: "", 2: "hflip,", 3: "hflip,vflip,", 4: "vflip,", 5: "transpose=0,", 6: "transpose=1,",
            7: "transpose=3,", 8: "transpose=2,"}
# giro que pide el autor en el estudio (grados, sentido de las agujas del reloj), después de la orientación EXIF
GIRO = {0: "", 90: "transpose=1,", 180: "hflip,vflip,", 270: "transpose=2,"}


def orientacion_exif(ruta):
    """Orientación EXIF (1..8; 1 si no hay). Se aplica a mano (con -noautorotate) para no depender de la versión
    de ffmpeg."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "frame_tags=Orientation", "-of", "csv=p=0",
                        ruta], capture_output=True, text=True)
    m = re.search(r"[1-8]", r.stdout or "")
    return int(m.group()) if m else 1


def aspecto(ruta):
    """ancho/alto de la foto como se ve (con su orientación EXIF, sin el giro del autor); None si no se puede leer."""
    try:
        return _aspecto(ruta, os.path.getmtime(ruta))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return None


@functools.lru_cache(maxsize=4096)
def _aspecto(ruta, _mtime):
    w, h = render.dimensiones(ruta)
    return h / w if orientacion_exif(ruta) >= 5 else w / h


def _inicios_compas(tramo):
    tc = int(tramo.get("tiempos_compas") or 4)
    pulsos = tramo["pulsos"]
    n = (len(pulsos) - 1) // tc
    return [pulsos[k * tc] for k in range(n + 1)]


def plan(eleccion, tramo, catalogo, que="segmento"):
    """Las fotos del segmento en el tiempo: {"fotos": [{archivo, ruta, t_segmento_s, dur_s}], "avisos": [...]}.
    Cada foto dura `compases_por_foto` compases del tramo y la final llega hasta el fin del tramo. La `final` de
    la elección va siempre la última. ValueError si no hay fotos, si no están en el catálogo o si no caben."""
    from . import elecciones
    errores = elecciones.validar_fotos(eleccion)
    if errores:
        raise ValueError(f"{que}: " + "; ".join(errores))
    nombres = list(eleccion.get("fotos") or [])
    if not nombres:
        raise ValueError(f"{que}: no tiene fotos elegidas")
    final = eleccion.get("final")
    if final in nombres:
        nombres = [n for n in nombres if n != final] + [final]
    cpf = int(eleccion.get("compases_por_foto") or 2)
    idx = elecciones.indice(catalogo)
    bars = _inicios_compas(tramo)
    n_compases = len(bars) - 1
    total = round(tramo["fin_s"] - tramo["inicio_s"], 4)
    necesarios = (len(nombres) - 1) * cpf + 1
    if n_compases < necesarios:
        raise ValueError(f"{que}: el tramo tiene {n_compases} compases y {len(nombres)} fotos a {cpf} compases "
                         f"necesitan al menos {necesarios} (elige un tramo más largo o menos fotos en el estudio)")
    fotos, avisos = [], []
    for k, nombre in enumerate(nombres):
        e = idx.get(nombre)
        if e is None:
            raise ValueError(f"{que}: la foto «{nombre}» no está en el catálogo")
        t0 = bars[k * cpf]
        t1 = total if k == len(nombres) - 1 else bars[(k + 1) * cpf]
        f = {"archivo": nombre, "ruta": e.get("ruta"), "t_segmento_s": round(t0, 3), "dur_s": round(t1 - t0, 3)}
        if (eleccion.get("giros") or {}).get(nombre):
            f["giro"] = eleccion["giros"][nombre]
        # zoom y fundidos de imagen de la foto (solo los que dice el autor; sin `zoom`, el zoom lento de siempre)
        f.update((eleccion.get("efectos") or {}).get(nombre) or {})
        fotos.append(f)
    dur_final = fotos[-1]["dur_s"]
    if not AVISO_FINAL_S[0] <= dur_final <= AVISO_FINAL_S[1]:
        avisos.append(f"la foto final dura {_s(dur_final)} (lo normal son unos {_s(FINAL_S)})")
    return {"fotos": fotos, "avisos": avisos}


def _s(x):
    return f"{x:.1f}".replace(".", ",") + " s"


def zoom_perspective(W, H, ritmo=ZOOM_POR_S, fps=FPS):
    """Filtro `perspective` del zoom lento centrado: en el fotograma n, el rectángulo de la imagen de tamaño
    W/z × H/z (z = 1 + ritmo·n/fps) va al cuadro entero, con coordenadas en coma flotante."""
    return render.perspective_zoom(f"1+{ritmo}*in/{fps}")


def cadena_foto(i, frames, W, H, orientacion=1, ritmo=ZOOM_POR_S, giro=0, efectos=None, textos=(), quieta=None, medidas=None):
    """[i:v] (un único fotograma) -> [v{i}]: enderezada (EXIF y giro del autor), encajada en W×H sobre negro (una
    vez), repetida `frames` veces y con el zoom lento subpíxel. `setparams=range=tv`: el JPEG llega marcado como rango
    completo y el RGB saldría convertido a yuvj420p; todos los fragmentos tienen que ser iguales para unirse sin
    recodificar. La matriz se pide (bt709, la que dice la etiqueta del vídeo): por defecto ffmpeg pasa el RGB a yuv con la de
    bt601 y los colores salen cambiados.

    efectos: la foto del plan; su `zoom`, si lo tiene, sustituye al zoom lento ("ninguno": quieta), y sus fundidos
    de imagen no cambian los fotogramas. `textos`: el filtro de su título (titulos.filtro_toma). `quieta`: la escala a la que se
    queda parada, en lugar de su zoom. `medidas`: (ancho, alto) del fichero, que hace falta si lleva encuadre."""
    efectos = efectos or {}
    e, otro = encuadre.apaisado(efectos.get("encuadre")), encuadre.otro_formato(W / H)
    # si va de un encuadre a otro ya se mueve: sin el zoom lento de siempre
    zoom = render.zoom_de(efectos, frames) if efectos.get("zoom") else "" if "hasta" in e else zoom_perspective(W, H, ritmo)
    if quieta:
        zoom = render.perspective_zoom(f"{quieta:.5f}") if quieta != 1 else ""
    zoom = f"{zoom}," if zoom else ""
    coloca = f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,"
    alto, marco, mueve = H, f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=gbrp,", ""
    if (e or otro) and medidas:
        w, h = medidas if (orientacion >= 5) == ((giro or 0) % 180 != 0) else medidas[::-1]
        if otro:
            e = encuadre.en_formato(efectos.get("encuadre"), w / h, W / H, True)
        (pw, ph), k = encuadre.tamano(e, w / h, W, H, w, True)
        coloca, alto = f"scale={pw}:{ph}:flags=lanczos,setsar=1,", round(H * k)
        fs = encuadre.filtros(e, w / h, pw, ph, W, H, f"(in-1)/{frames}", True, i)
        mueve = fs.pop() + "," if fs[-1].startswith("perspective") else ""
        marco = f"format=gbrp,{','.join(fs)},format=gbrp,"
    etalonaje = "".join(f"{f}," for f in color.filtros_foto(efectos.get("color"), alto))
    fundidos = "".join(f"{f}," for f in render.fundidos_imagen(efectos, frames))
    textos = "".join(f",{x}" for x in textos)
    return (f"[{i}:v]{ROTACION.get(orientacion, '')}{GIRO.get(giro or 0, '')}"
            f"{coloca}{etalonaje}{marco}"
            f"loop=loop={frames - 1}:size=1:start=0,setpts=N/{FPS}/TB,{mueve}{zoom}"
            f"trim=end_frame={frames}{textos},{fundidos}setparams=range=tv,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[v{i}]")


def medidas(f, W, H):
    """(ancho, alto) del fichero de la foto si hacen falta para encuadrarla; si no, None."""
    return render.dimensiones(f["ruta"]) if encuadre.otro_formato(W / H) or encuadre.apaisado(f.get("encuadre")) else None


def _foto_encadenada(f, previa, frames, frames_previa, W, H, textos):
    """(argumentos de entrada, grafo hasta [v0]) de la foto `f` fundiéndose con la `previa`, que se queda como acaba. `textos`: el fichero para los suyos."""
    n = encadenado.fotogramas(f, frames, FPS)
    sin = lambda x: {k: v for k, v in x.items() if not k.startswith("fundido_img")}
    ep = encuadre.limpio(previa.get("encuadre"))
    acaba = encadenado.zoom(previa, 1) if previa.get("zoom") else 1 if "hasta" in ep else 1 + ZOOM_POR_S * frames_previa / FPS
    cola = cadena_foto(1, n, W, H, orientacion_exif(previa["ruta"]), giro=previa.get("giro", 0), efectos={**sin(previa), "encuadre": encuadre.final(ep)}, quieta=acaba,
                       medidas=medidas(previa, W, H))
    if previa.get("fundido_img_salida_s"):
        cola = cola.removesuffix("[v1]") + ",lutyuv=y=16:u=128:v=128[v1]"
    cad = render.con_cola(cadena_foto(0, frames, W, H, orientacion_exif(f["ruta"]), giro=f.get("giro", 0), efectos=sin(f), medidas=medidas(f, W, H)),
                          0, "v1", n, render.sobre_imagen(f, frames, textos), encadenado.tipo(f))
    return ["-noautorotate", "-i", f["ruta"], "-noautorotate", "-i", previa["ruta"]], f"{cola};{cad}"


def segmento_fotos(p, seg, eleccion, tramo, salida, alto=540, hueco_f=0, ventana=None, solo_pieza=False):
    """Renderiza el segmento `fotos` en `salida` (mp4 W×alto, 25 fps, yuv420p, AAC 48 kHz; con `hueco_f`
    fotogramas más de transición horneada: fundido a negro y negro en silencio).

    p: directorio del proyecto (para el catálogo); seg: el segmento de proyecto.json; eleccion: estudio/<id>.json
    ({fotos, final, compases_por_foto}) o, ya calculado, el resultado de `plan`; tramo: el del segmento.
    `ventana`: (desde, hasta), en fotogramas: las fotos que caen fuera salen en negro. `solo_pieza`: ver render.segmento_clips. -> cuántas piezas ya estaban hechas"""
    from . import catalogo
    que = f"segmento «{seg.get('id')}»"
    pl = eleccion if "fotos" in eleccion and eleccion["fotos"] and isinstance(eleccion["fotos"][0], dict) \
        else plan(eleccion, tramo, catalogo.cargar(p), que)
    W, H = render.tamano(alto)
    total = tramo["fin_s"] - tramo["inicio_s"]
    n_total = render.frames_total(tramo)
    inicios = [round(f["t_segmento_s"] * FPS) for f in pl["fotos"]] + [n_total]
    frames_fotos = [inicios[i + 1] - inicios[i] for i in range(len(pl["fotos"]))]
    for i, f in enumerate(pl["fotos"]):
        if frames_fotos[i] <= 0:
            raise ValueError(f"{que}: la foto {f['archivo']} no ocupa ningún fotograma")
        if not f.get("ruta") or not os.path.isfile(f["ruta"]):
            raise ValueError(f"{que}: no encuentro la foto {f.get('ruta') or f['archivo']}")

    def foto(i, destino, _cola, _previa, pieza):
        f, textos = pl["fotos"][i], os.path.join(tomas_dir, f"foto{i:03d}.ass")
        if i and encadenado.de(f):
            entrada, cad = _foto_encadenada(f, pl["fotos"][i - 1], frames_fotos[i], frames_fotos[i - 1], W, H, textos)
        else:
            entrada, cad = ["-noautorotate", "-i", f["ruta"]], cadena_foto(0, frames_fotos[i], W, H, orientacion_exif(f["ruta"]), giro=f.get("giro", 0), efectos=f,
                                                                           textos=render.bandas(f) + titulos.filtro_toma(f, frames_fotos[i], FPS, textos), medidas=medidas(f, W, H))
        pieza.escribir(entrada, cad, frames_fotos[i], 0, alto, destino, f"{que}, foto {f['archivo']}")
    # el vídeo, foto a foto (cada JPEG se decodifica entero: decenas a la vez agotan la memoria), y un paso solo de audio con el vídeo copiado
    with render.directorio_de_trabajo(salida) as tomas_dir:
        fragmentos, aprovechadas = render.video_por_piezas(p, pl["fotos"], frames_fotos, foto, tomas_dir, alto, hueco_f, "Foto", ventana, presta=False)
        if solo_pieza:
            return render.pieza_guardada(fragmentos, tomas_dir)
        lista = os.path.join(tomas_dir, "piezas.txt")
        render.lista_concat(fragmentos, lista)
        cmd = ["-f", "concat", "-safe", "0", "-i", lista, *render.entrada_musica(tramo, total, que)]
        off, suena = narracion.tramos(pl["fotos"], total), ["[mus]"]
        partes = [render.cadena_musica(1, total, narracion.unir(map(narracion.rango_duck, off)), render.ganancia_musica(tramo, total), mezcla.filtro(tramo.get("mezcla"), "musica"), tramo.get("puntos"))]
        narracion.poner(cmd, partes, suena, off, 2, mezcla.filtro(tramo.get("mezcla"), "voz"))
        partes.append(("".join(suena) + f"amix=inputs={len(suena)}:normalize=0:duration=first," if off else "[mus]") + render.limitador(total))
        render.audio_sobre_video(cmd, partes, salida, n_total, que, hueco_f)
    return aprovechadas
