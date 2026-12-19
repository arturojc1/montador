"""Render de un segmento `clips`: las tomas del EDL sobre su tramo de canción, a 540p (baja) o 1080p (final).

Generaliza `render_bloque` de Suiza '26: realce de cara y corrección de luz opcionales por toma, voces con la
música bajada 14 dB, fundidos de la canción de 0,4 s (entrada) y 3,0 s (salida, que acaba en el total) y
sonoridad EBU R128 por canción y por voz (−16 LUFS) y limitador a −3 dBFS con latency=1. También lleva lo común a los demás renders (fotos, unión): fps, tamaños,
codificación, escapado de filtros, pico real y duración.

Las rutas solo van como argumentos de `-i` (nunca dentro de un filtro), así que espacios, tildes y apóstrofos
no necesitan escapado; lo que sí va en un filtro (drawtext) pasa por `escapar_filtro`.
"""
import json
import os
import subprocess
import tempfile

from . import elecciones

FPS = 25
DUCK_DB = -14.0
RAMPA_S = 0.15
FUNDIDO_ENTRADA_S = 0.4
FUNDIDO_SALIDA_S = 3.0      # acaba en `total`: la canción se apaga dentro de su segmento
LIMITE_PICO = 0.708         # −3 dBFS; con margen para que los picos entre muestras y el AAC no pasen de −1 dBTP
ATAQUE_MS = 1               # ataque del limitador (con 5 ms se escapaban transitorios: +1,3 dBTP en Picos v1)
# Sonoridad (EBU R128): cada tramo de canción y cada voz se lleva a su objetivo, para que ningún segmento suene más
# fuerte que otro ni ninguna voz se pierda. Las ganancias se limitan para no subir ruido ni aplastar nada.
OBJETIVO_MUSICA_LUFS = -16.0
OBJETIVO_VOZ_LUFS = -16.0
GANANCIA_MUSICA_DB = (-12.0, 12.0)
GANANCIA_VOZ_DB = (-6.0, 15.0)
ALTOS = (540, 1080, 2160)
# Codificación de los segmentos y de la unión según el alto (los tests la abrevian con mock.patch.dict).
CODIFICACION = {540: ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"],
                1080: ["-c:v", "libx264", "-preset", "medium", "-crf", "18"],
                2160: ["-c:v", "libx264", "-preset", "medium", "-crf", "18"]}
AUDIO = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
INTERMEDIA_CRF = {540: "16", 1080: "10", 2160: "12"}   # tomas sueltas antes de unirlas: casi sin pérdida
VERSION_RENDER = 4         # súbela si cambia el render: invalida las huellas de los segmentos (4: −30 dB = silencio)
HORIZONTAL_MIN = 1.2       # w/h desde el que una toma no 16:9 se recorta para llenar el cuadro (4:3 = 1,33)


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


def ffmpeg(args, que="ffmpeg", progreso=None):
    """Ejecuta ffmpeg; RuntimeError con la última línea del error si falla.
    `progreso`: callable (hecho_s: float) -> None; si se da, se añade «-progress pipe:1 -nostats» y se le avisa con
    el tiempo ya codificado (out_time_us)."""
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y"]
    if progreso is None:
        r = subprocess.run([*cmd, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            ultima = (r.stderr.strip().splitlines() or ["sin mensaje"])[-1]
            raise RuntimeError(f"{que}: ffmpeg falló ({ultima})")
        return r
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as err:
        proc = subprocess.Popen([*cmd, "-progress", "pipe:1", "-nostats", *args], stdout=subprocess.PIPE,
                                stderr=err, text=True, stdin=subprocess.DEVNULL)
        try:
            for linea in proc.stdout:
                if linea.startswith("out_time_us="):
                    try:
                        progreso(max(int(linea.split("=", 1)[1]), 0) / 1e6)
                    except ValueError:
                        pass                    # «N/A» al principio
            proc.wait()
        finally:
            if proc.poll() is None:             # cancelado (señal o excepción): no dejar ffmpeg huérfano
                proc.kill()
                proc.wait()
        if proc.returncode != 0:
            err.seek(0)
            ultima = (err.read().strip().splitlines() or ["sin mensaje"])[-1]
            raise RuntimeError(f"{que}: ffmpeg falló ({ultima})")
    return subprocess.CompletedProcess(proc.args, 0)


# Aviso de progreso del segmento que se está renderizando (lo pone montaje); solo lo usa `codificar`.
# Es global del proceso y no es seguro con hilos: solo lo fija la CLI (`montar`/`final`), que renderiza en serie.
PROGRESO_CODIFICAR = None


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


_SONORIDAD = {}


def sonoridad_lufs(ruta, inicio_s, dur_s):
    """Sonoridad integrada (LUFS, EBU R128) del audio de `ruta` entre inicio_s e inicio_s + dur_s; None si no hay
    audio o es silencio. Se guarda en memoria por (ruta, tamaño, mtime, inicio, duración)."""
    try:
        st = os.stat(ruta)
    except OSError:
        return None
    clave = (ruta, st.st_size, st.st_mtime_ns, round(inicio_s, 3), round(dur_s, 3))
    if clave not in _SONORIDAD:
        err = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-ss", f"{max(inicio_s, 0):.3f}",
                              "-t", f"{max(dur_s, 0.1):.3f}", "-i", ruta, "-vn", "-af", "ebur128", "-f", "null", "-"],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL).stderr
        valor = None
        resumen = err.split("Summary:")[-1] if "Summary:" in err else ""
        for ln in resumen.splitlines():
            ln = ln.strip()
            if ln.startswith("I:"):
                try:
                    valor = float(ln.split()[1])
                except (IndexError, ValueError):
                    valor = None
                break
        _SONORIDAD[clave] = valor if valor is not None and valor > -70 else None
    return _SONORIDAD[clave]


def ganancia_db(lufs, objetivo, limites):
    """dB que llevan `lufs` a `objetivo`, dentro de `limites`; 0 si no se pudo medir."""
    if lufs is None:
        return 0.0
    return round(min(max(objetivo - lufs, limites[0]), limites[1]), 2)


def ganancia_musica(tramo, total):
    ruta = tramo.get("ruta")
    return ganancia_db(sonoridad_lufs(ruta, tramo["inicio_s"], total) if ruta else None, OBJETIVO_MUSICA_LUFS,
                       GANANCIA_MUSICA_DB)


def temporal_junto(salida):
    """Ruta temporal junto a `salida` (mismo sistema de ficheros: os.replace / os.link exclusivo)."""
    base, ext = os.path.splitext(salida)
    return base + ".en_curso" + ext


def tiene_audio(ruta):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of",
                          "csv=p=0", ruta], capture_output=True, text=True).stdout
    return bool(out.strip())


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
    elif w / h >= HORIZONTAL_MIN:
        # horizontal en otra proporción (4:3 de la GoPro, 3:2): llena el cuadro recortando arriba y abajo
        f += f",scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},setsar=1"
        if luz:
            f += "," + LUZ
        cad = f"[{i}:v]{f},format=yuv420p[{fin}]"
    else:
        # vertical o casi cuadrado: entero, con bandas negras a los lados (sin fondo difuminado)
        f += f",scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
        if luz:
            f += "," + LUZ
        cad = f"[{i}:v]{f},format=yuv420p[{fin}]"
    return cad + (";" + _realce(i, realce, W, H) if realce else "")


def _ganancia_duck(rangos):
    """Expresión de volumen: 1 fuera de voz y −14 dB dentro, con rampas de 0,15 s. Cada rango es (a, b) o
    (a, b, db) si la toma pide otro nivel (0 dB: no baja)."""
    r = RAMPA_S
    partes = []
    for x in rangos:
        a, b = x[0], x[1]
        db = x[2] if len(x) > 2 else DUCK_DB
        if db >= 0:
            continue
        g = 10 ** (db / 20)
        partes.append(f"(1-{1 - g:.5f}*min(clip((t-{a - r:.3f})/{r},0,1),clip(({b + r:.3f}-t)/{r},0,1)))")
    return "*".join(partes)


def _sonido_toma(c, dur, entrada_def, salida_def):
    """Filtros de volumen y fundidos del sonido propio de la toma `c` (de `dur` s), a continuación de la ganancia
    automática. Sin campos (o a 0), los fundidos de siempre (`entrada_def` y `salida_def`: (st, d) o None)."""
    f = ""
    v = c.get("volumen_db")
    if v is not None and v <= elecciones.VOLUMEN_MIN_DB:
        f += "volume=0,"          # el mínimo del control es «silencio», no −30 dB
    elif v:
        f += f"volume={v:g}dB,"
    fe, fs = c.get("fundido_entrada_s"), c.get("fundido_salida_s")
    if not fe:
        if entrada_def:
            f += f"afade=t=in:st=0:d={entrada_def},"
    elif fe > 0:
        f += f"afade=t=in:d={min(fe, dur):g},"
    if not fs:
        if salida_def:
            f += f"afade=t=out:st={max(dur - salida_def[0], 0):.3f}:d={salida_def[1]},"
    elif fs > 0:
        f += f"afade=t=out:st={max(dur - fs, 0):.3f}:d={min(fs, dur):g},"
    return f


def cadena_musica(idx, total, rangos_voz=(), ganancia=0.0):
    """[idx:a] -> [mus]: la canción del tramo a su sonoridad (`ganancia` dB), con sus fundidos (y el ducking de las
    voces)."""
    mus = (f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={ganancia:.2f}dB,apad,"
           f"atrim=duration={total:.3f},"
           f"afade=t=in:st=0:d={FUNDIDO_ENTRADA_S},"
           f"afade=t=out:st={max(total - FUNDIDO_SALIDA_S, 0):.3f}:d={min(FUNDIDO_SALIDA_S, total):.3f}")
    duck = _ganancia_duck(rangos_voz) if rangos_voz else ""
    if duck:
        mus += ",volume='" + duck + "':eval=frame"
    return mus + "[mus]"


def limitador(total):
    return (f"atrim=duration={total:.3f},"
            f"alimiter=limit={LIMITE_PICO}:level=0:attack={ATAQUE_MS}:release=50:latency=1[aout]")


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
                      "-map_chapters", "-1", "-movflags", "+faststart", tmp], que, progreso=PROGRESO_CODIFICAR)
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
    # con apertura (la primera toma, antes de la música) el segmento dura apertura + tramo y la canción entra detrás
    ap = edl[0] if edl[0].get("ancla") == "apertura" else None
    ap_f = round((ap["salida_s"] - ap["entrada_s"]) * FPS) if ap else 0
    ap_s = ap_f / FPS
    total_mus = tramo["fin_s"] - tramo["inicio_s"]
    n_total = frames_total(tramo) + ap_f
    total = n_total / FPS if ap else total_mus
    inicios = [round(c["t_segmento_s"] * FPS) for c in edl] + [n_total]
    for i, c in enumerate(edl):
        if inicios[i + 1] - inicios[i] <= 0:
            raise ValueError(f"{que}: la toma {i + 1} ({c.get('archivo')}) no ocupa ningún fotograma")
        if not os.path.isfile(c["ruta"]):
            raise ValueError(f"{que}: no encuentro el vídeo {c['ruta']}")
    os.makedirs(os.path.dirname(os.path.abspath(salida)), exist_ok=True)
    tomas_dir = tempfile.mkdtemp(prefix=".tomas_", dir=os.path.dirname(os.path.abspath(salida)))
    try:
        _segmento_clips(seg, edl, tramo, salida, alto, que, W, H, total, n_total, inicios, tomas_dir,
                        total_mus, ap_s)
    finally:
        for f in os.listdir(tomas_dir):
            os.unlink(os.path.join(tomas_dir, f))
        os.rmdir(tomas_dir)


def _toma_intermedia(i, c, frames, W, H, alto, destino, que):
    """Renderiza la toma `c` sola (un único decodificador del original) a W×H, 25 fps y `frames` fotogramas, con
    su luz y su realce, en `destino`. Así el grafo del segmento no abre todos los originales a la vez: con
    originales grandes (5K HEVC de GoPro) decenas de decodificadores simultáneos agotan la memoria."""
    ruta = c["ruta"]
    w, h = dimensiones(ruta)
    cad = _cadena_video(0, w, h, frames, W, H, c.get("corregir_luz"), c.get("realce_cara"))
    ffmpeg(["-ss", f"{c['entrada_s']:.3f}", "-t", f"{frames / FPS + 0.5:.3f}", "-i", ruta,
            "-filter_complex", cad, "-map", "[v0]", "-an", "-r", str(FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", INTERMEDIA_CRF[alto], "-pix_fmt", "yuv420p",
            "-frames:v", str(frames), destino], f"{que}, toma {i + 1} ({c.get('archivo')})")


def _segmento_clips(seg, edl, tramo, salida, alto, que, W, H, total, n_total, inicios, tomas_dir, total_mus,
                    ap_s=0.0):
    cmd, partes, etiquetas = [], [], []
    for i, c in enumerate(edl):
        frames = inicios[i + 1] - inicios[i]
        inter = os.path.join(tomas_dir, f"{i:03d}.mp4")
        _toma_intermedia(i, c, frames, W, H, alto, inter, que)
        cmd += ["-i", inter]
        partes.append(_cadena_video(i, W, H, frames, W, H))
        etiquetas.append(f"[v{i}]")
    n = len(edl)
    partes.append("".join(etiquetas) + f"concat=n={n}:v=1:a=0,format=yuv420p[vout]")
    cmd += entrada_musica(tramo, total_mus, que)
    rangos = rangos_voz(edl)
    # el ducking va en tiempo de la canción (que empieza tras la apertura, si la hay)
    partes.append(cadena_musica(n, total_mus, [(a - ap_s, b - ap_s, c.get("duck_db", DUCK_DB)) for a, b, c in rangos],
                                ganancia_musica(tramo, total_mus)))
    mezcla = ["[mus]"]
    extra = 0
    if ap_s:
        ms = int(round(ap_s * 1000))
        partes.append(f"[mus]adelay={ms}|{ms},apad,atrim=duration={total:.3f}[musd]")
        mezcla = ["[musd]"]
        ap = edl[0]
        if tiene_audio(ap["ruta"]):
            # el sonido de la apertura, entero y a la sonoridad de las voces, con fundidos cortos
            extra = 1
            cmd += ["-ss", f"{ap['entrada_s']:.3f}", "-t", f"{ap_s:.3f}", "-i", ap["ruta"]]
            g = ganancia_db(sonoridad_lufs(ap["ruta"], ap["entrada_s"], ap_s), OBJETIVO_VOZ_LUFS, GANANCIA_VOZ_DB)
            partes.append(f"[{n + 1}:a]aresample=48000,aformat=channel_layouts=stereo,volume={g:.2f}dB,"
                          f"{_sonido_toma(ap, ap_s, 0.1, (0.4, 0.4))}"
                          f"apad,atrim=duration={total:.3f}[apert]")
            mezcla.append("[apert]")
    for k, (a, b, c) in enumerate(rangos):
        idx = n + 1 + extra + k
        cmd += ["-ss", f"{c['voz_inicio_s']:.3f}", "-t", f"{b - a:.3f}", "-i", c["ruta"]]
        ms = int(round(a * 1000))
        g = ganancia_db(sonoridad_lufs(c["ruta"], c["voz_inicio_s"], b - a), OBJETIVO_VOZ_LUFS, GANANCIA_VOZ_DB)
        partes.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={g:.2f}dB,"
                      f"{_sonido_toma(c, b - a, 0.05, (0.05, 0.05))}"
                      f"adelay={ms}|{ms}[voz{k}]")
        mezcla.append(f"[voz{k}]")
    partes.append("".join(mezcla) + f"amix=inputs={len(mezcla)}:normalize=0:duration=first," + limitador(total))
    codificar(cmd, partes, salida, alto, n_total, que)
