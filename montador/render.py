"""Render de un segmento `clips`: las tomas del EDL sobre su tramo de canción, a 540p (baja) o 1080p (final).

Generaliza `render_bloque` de Suiza '26: realce de cara y corrección de luz opcionales por toma, voces con la
música bajada 14 dB, fundidos de la canción de 0,4 s (entrada) y 3,0 s (salida, que acaba en el total) y
limitador a −2 dBFS con latency=1. También lleva lo común a los demás renders (fotos, unión): fps, tamaños,
codificación, escapado de filtros, pico real y duración.

Las rutas solo van como argumentos de `-i` (nunca dentro de un filtro), así que espacios, tildes y apóstrofos
no necesitan escapado; lo que sí va en un filtro (drawtext) pasa por `escapar_filtro`.
"""
import json
import os
import subprocess
import tempfile

FPS = 25
DUCK_DB = -14.0
RAMPA_S = 0.15
FUNDIDO_ENTRADA_S = 0.4
FUNDIDO_SALIDA_S = 3.0      # acaba en `total`: la canción se apaga dentro de su segmento
LIMITE_PICO = 0.79          # −2 dBFS; con margen para que el AAC no pase de −1 dBTP
ALTOS = (540, 1080)
# Codificación de los segmentos y de la unión según el alto (los tests la abrevian con mock.patch.dict).
CODIFICACION = {540: ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"],
                1080: ["-c:v", "libx264", "-preset", "medium", "-crf", "18"]}
AUDIO = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
VERSION_RENDER = 1          # súbela si cambia el render: invalida las huellas de los segmentos


def tamano(alto):
    """(ancho, alto) 16:9 del render."""
    if alto not in ALTOS:
        raise ValueError(f"alto no válido: {alto} (vale {' o '.join(map(str, ALTOS))})")
    return alto * 16 // 9, alto


def codificacion(alto):
    return list(CODIFICACION[alto])


def escapar_filtro(valor):
    """Escapa un valor (una ruta, un texto) para ponerlo como opción de un filtro dentro de un filtergraph:
    primero el nivel de la opción (\\ ' :) y luego el del grafo (\\ ' [ ] , ;)."""
    v = str(valor)
    for c in ("\\", "'", ":"):
        v = v.replace(c, "\\" + c)
    res = []
    for c in v:
        res.append("\\" + c if c in "\\'[],;" else c)
    return "".join(res)


def ffmpeg(args, que="ffmpeg"):
    """Ejecuta ffmpeg; RuntimeError con la última línea del error si falla."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", *args],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        ultima = (r.stderr.strip().splitlines() or ["sin mensaje"])[-1]
        raise RuntimeError(f"{que}: ffmpeg falló ({ultima})")
    return r


def duracion(ruta):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", ruta],
                         capture_output=True, check=True, text=True).stdout
    return float(out.strip())


def pico_real_db(ruta):
    """Pico real (dBTP: ebur128 con peak=true) del audio de `ruta`."""
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", ruta, "-vn", "-af", "ebur128=peak=true",
                          "-f", "null", "-"], check=True, capture_output=True, text=True).stderr
    picos = [ln.split("Peak:")[1].split("dBFS")[0] for ln in err.splitlines() if ln.strip().startswith("Peak:")]
    if not picos:
        raise RuntimeError(f"ebur128 no dio el pico de {ruta}")
    v = picos[-1].strip()
    return float("-inf") if v in ("-inf", "") else float(v)


def temporal_junto(salida):
    """Ruta temporal junto a `salida` (mismo sistema de ficheros: os.replace / os.link exclusivo)."""
    base, ext = os.path.splitext(salida)
    return base + ".en_curso" + ext


def dimensiones(ruta):
    """(ancho, alto) tal como se verá tras aplicar la rotación de los metadatos."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json", ruta],
                         check=True, capture_output=True, text=True).stdout
    s = json.loads(out)["streams"][0]
    w, h = s["width"], s["height"]
    rot = 0
    for sd in s.get("side_data_list", []):
        if "rotation" in sd:
            rot = int(round(float(sd["rotation"])))
    rot = rot or int(round(float(s.get("tags", {}).get("rotate", 0))))
    return (h, w) if abs(rot) % 180 == 90 else (w, h)


def frames_total(tramo):
    return round((tramo["fin_s"] - tramo["inicio_s"]) * FPS)


def inicios_frames(edl, tramo):
    """Fotograma de inicio de cada toma y, al final, el total (la misma aritmética en el render y el MLT)."""
    return [round(c["t_segmento_s"] * FPS) for c in edl] + [frames_total(tramo)]


# --- realce y luz (de Suiza, con el cuadro W×H en lugar de 1920×1080 fijo) -----------------------------------------

CURVA_GLOBAL = [(0, 0), (0.1, 0.17), (0.25, 0.35), (0.5, 0.58), (0.8, 0.82), (1, 1)]
ROJO_CARA = [(0, 0), (0.25, 0.28), (0.5, 0.53), (0.85, 0.85), (1, 1)]
AZUL_CARA = [(0, 0), (0.25, 0.23), (0.5, 0.47), (0.85, 0.85), (1, 1)]
CURVA_CARA = [(0, 0), (0.1, 0.16), (0.25, 0.37), (0.5, 0.62), (1, 1)]
CURVA_ROJO = [(0, 0), (0.5, 0.51), (1, 1)]
CURVA_AZUL = [(0, 0), (0.5, 0.49), (1, 1)]
LUZ = "eq=gamma=1.25:saturation=1.1"


def _curva(puntos, g):
    """Puntos de curves mezclados con la identidad: g=0 no hace nada, g=1 la curva completa."""
    return " ".join(f"{x:g}/{x + g * (y - x):.3f}" for x, y in puntos)


def _realce(i, rc, W, H):
    """Cadena [r{i}] -> [v{i}]: luz de habitación + realce de la cara sobre el cuadro W×H.

    realce_cara = {cx, cy, rx, ry, fuerza, global} (coordenadas relativas al cuadro): elipse de centro (cx, cy)
    y semiejes (rx, ry); fuerza 0-1, opacidad del extra sobre la cara; global 0-1 (0 por defecto), subida suave
    de sombras y medios de todo el cuadro. La máscara se calcula a W/4×H/4 y se amplía."""
    cx, cy, rx, ry = (float(rc[k]) for k in ("cx", "cy", "rx", "ry"))
    fuerza = min(max(float(rc.get("fuerza", 1.0)), 0.0), 1.0)
    glob = min(max(float(rc.get("global", 0.0)), 0.0), 1.0)
    mw, mh = W // 4, H // 4
    sigma = 45 * W / 1920
    elipse = f"255*{fuerza:.3f}*lt(pow((X/W-{cx})/{rx},2)+pow((Y/H-{cy})/{ry},2),1)"
    base = f"[r{i}]"
    pre = ""
    if glob > 0:
        pre = (f"[r{i}]curves=master='{_curva(CURVA_GLOBAL, glob)}':"
               f"red='{_curva(CURVA_ROJO, glob)}':blue='{_curva(CURVA_AZUL, glob)}'[g{i}];")
        base = f"[g{i}]"
    return (pre + f"{base}split=3[o{i}][l{i}][m{i}];"
            f"[l{i}]curves=master='{_curva(CURVA_CARA, 1)}':red='{_curva(ROJO_CARA, 1)}':"
            f"blue='{_curva(AZUL_CARA, 1)}',hqdn3d=2:1.5:3:3,format=yuva420p[c{i}];"
            f"[m{i}]scale={mw}:{mh},format=gray,geq=lum='{elipse}',gblur=sigma={sigma:.2f}:steps=3,"
            f"scale={W}:{H}:flags=bicubic,format=gray[k{i}];"
            f"[c{i}][k{i}]alphamerge[a{i}];"
            f"[o{i}][a{i}]overlay=format=auto,format=yuv420p[v{i}]")


def _cadena_video(i, w, h, frames, W, H, luz=False, realce=None):
    f = f"tpad=stop_mode=clone:stop_duration=2,fps={FPS},trim=end_frame={frames},setpts=PTS-STARTPTS"
    fin = f"r{i}" if realce else f"v{i}"
    if abs(w / h - 16 / 9) < 0.02:
        f += f",scale={W}:{H}:flags=lanczos,setsar=1"
        if luz:
            f += "," + LUZ
        cad = f"[{i}:v]{f},format=yuv420p[{fin}]"
    else:
        # vertical u otra proporción: primer plano ajustado sobre fondo difuminado
        fg = f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,setsar=1"
        if luz:
            fg += "," + LUZ
        cad = (f"[{i}:v]{f},split[s{i}a][s{i}b];"
               f"[s{i}a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
               f"boxblur={max(2, round(20 * W / 1920))},setsar=1[bg{i}];[s{i}b]{fg}[fg{i}];"
               f"[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2,format=yuv420p[{fin}]")
    return cad + (";" + _realce(i, realce, W, H) if realce else "")


def _ganancia_duck(rangos):
    """Expresión de volumen: 1 fuera de voz y −14 dB dentro, con rampas de 0,15 s."""
    g = 10 ** (DUCK_DB / 20)
    r = RAMPA_S
    return "*".join(f"(1-{1 - g:.5f}*min(clip((t-{a - r:.3f})/{r},0,1),clip(({b + r:.3f}-t)/{r},0,1)))"
                    for a, b in rangos)


def cadena_musica(idx, total, rangos_voz=()):
    """[idx:a] -> [mus]: la canción del tramo con sus fundidos (y el ducking de las voces)."""
    mus = (f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=duration={total:.3f},"
           f"afade=t=in:st=0:d={FUNDIDO_ENTRADA_S},"
           f"afade=t=out:st={max(total - FUNDIDO_SALIDA_S, 0):.3f}:d={min(FUNDIDO_SALIDA_S, total):.3f}")
    if rangos_voz:
        mus += ",volume='" + _ganancia_duck(rangos_voz) + "':eval=frame"
    return mus + "[mus]"


def limitador(total):
    return (f"atrim=duration={total:.3f},"
            f"alimiter=limit={LIMITE_PICO}:level=0:attack=5:release=50:latency=1[aout]")


def entrada_musica(tramo, total, que):
    ruta = tramo.get("ruta")
    if not ruta or not os.path.isfile(ruta):
        raise ValueError(f"{que}: no encuentro la canción «{tramo.get('cancion')}» ({ruta})")
    return ["-ss", f"{tramo['inicio_s']:.3f}", "-t", f"{total + 0.5:.3f}", "-i", ruta]


def codificar(cmd, partes, salida, alto, frames, que):
    """Escribe el grafo en un script, codifica [vout]+[aout] en un temporal junto a `salida` y lo coloca con
    os.replace (los segmentos son caché: se pueden rehacer)."""
    os.makedirs(os.path.dirname(os.path.abspath(salida)), exist_ok=True)
    tmp = temporal_junto(salida)
    fd, script = tempfile.mkstemp(prefix="grafo_", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(";\n".join(partes) + "\n")
        ffmpeg(cmd + ["-filter_complex_script", script, "-map", "[vout]", "-map", "[aout]",
                      "-r", str(FPS), *codificacion(alto), "-pix_fmt", "yuv420p", *AUDIO,
                      "-frames:v", str(frames), "-t", f"{frames / FPS:.3f}",
                      "-map_chapters", "-1", "-movflags", "+faststart", tmp], que)
        os.replace(tmp, salida)
    finally:
        os.unlink(script)
        if os.path.exists(tmp):
            os.unlink(tmp)


def rangos_voz(edl):
    """[(a, b, toma)] en s del segmento de cada toma con voz (por las frases que casan)."""
    res = []
    for c in edl:
        if c.get("voz") and "voz_inicio_s" in c:
            a = c["t_segmento_s"] + (c["voz_inicio_s"] - c["entrada_s"])
            b = c["t_segmento_s"] + (c["voz_fin_s"] - c["entrada_s"])
            res.append((a, b, c))
    return res


def segmento_clips(p, seg, edl, tramo, salida, alto=540):
    """Renderiza el segmento `clips` en `salida` (mp4 W×alto, 25 fps, yuv420p, AAC 48 kHz).

    p: directorio del proyecto; seg: el segmento de proyecto.json; edl: las tomas de `componer` con `ruta`
    (y opcionales `corregir_luz` y `realce_cara`); tramo: el de `tramo_del_segmento`. Dura exactamente el tramo
    (en fotogramas)."""
    que = f"segmento «{seg.get('id')}»"
    if not edl:
        raise ValueError(f"{que}: no tiene tomas")
    W, H = tamano(alto)
    total = tramo["fin_s"] - tramo["inicio_s"]
    n_total = frames_total(tramo)
    inicios = inicios_frames(edl, tramo)
    cmd, partes, etiquetas = [], [], []
    for i, c in enumerate(edl):
        frames = inicios[i + 1] - inicios[i]
        if frames <= 0:
            raise ValueError(f"{que}: la toma {i + 1} ({c.get('archivo')}) no ocupa ningún fotograma")
        ruta = c["ruta"]
        if not os.path.isfile(ruta):
            raise ValueError(f"{que}: no encuentro el vídeo {ruta}")
        w, h = dimensiones(ruta)
        cmd += ["-ss", f"{c['entrada_s']:.3f}", "-t", f"{frames / FPS + 0.5:.3f}", "-i", ruta]
        partes.append(_cadena_video(i, w, h, frames, W, H, c.get("corregir_luz"), c.get("realce_cara")))
        etiquetas.append(f"[v{i}]")
    n = len(edl)
    partes.append("".join(etiquetas) + f"concat=n={n}:v=1:a=0,format=yuv420p[vout]")
    cmd += entrada_musica(tramo, total, que)
    rangos = rangos_voz(edl)
    partes.append(cadena_musica(n, total, [(a, b) for a, b, _ in rangos]))
    mezcla = ["[mus]"]
    for k, (a, b, c) in enumerate(rangos):
        idx = n + 1 + k
        cmd += ["-ss", f"{c['voz_inicio_s']:.3f}", "-t", f"{b - a:.3f}", "-i", c["ruta"]]
        ms = int(round(a * 1000))
        partes.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                      f"afade=t=in:st=0:d=0.05,afade=t=out:st={max(b - a - 0.05, 0):.3f}:d=0.05,"
                      f"adelay={ms}|{ms}[voz{k}]")
        mezcla.append(f"[voz{k}]")
    partes.append("".join(mezcla) + f"amix=inputs={len(mezcla)}:normalize=0:duration=first," + limitador(total))
    codificar(cmd, partes, salida, alto, n_total, que)
