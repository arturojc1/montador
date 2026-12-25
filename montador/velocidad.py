"""La velocidad de un clip: 1 es la suya, 2 el doble de rápido, 0.5 cámara lenta.

El campo `velocidad` de un trozo o de una toma solo se guarda si no es 1. Sus `entrada_s` y `salida_s` son siempre segundos del
original; lo que dura en el montaje es ese rango partido por la velocidad (`largo`).

El campo `rampa` ({forma, cantidad}) hace que la velocidad cambie dentro del clip: acelera, frena, o va más lento o más rápido en
medio. `velocidad` sigue siendo la media, así que ni la duración ni el trozo de vídeo cambian; solo cambia a qué segundo del original
toca cada instante (`recorrido`). Es de la imagen: el sonido de ambiente va a la media, y un clip con voz no la usa.

Hay tres formas más que no son una velocidad:
  congela   la imagen se para en el punto `en` (de 0 a 100, en % del clip) durante `cantidad` (% del clip) y sigue donde estaba
  atras     el trozo de vídeo, del final al principio
  vaiven    la primera mitad del trozo hacia delante y luego hacia atrás
Las dos últimas necesitan los fotogramas en otro orden: antes de nada se prepara un vídeo así (`reordenar`).
"""
import math
import os
import shutil
import subprocess
import tempfile

FPS = 25                      # el de los montajes (render.FPS)
MIN, MAX = 0.25, 8.0
# (signo, vueltas) de la velocidad a lo largo del clip: 1 + signo·k·cos(vueltas·π·u), que de media es 1
FORMAS = {"acelera": (-1, 1), "frena": (1, 1), "lento_en_medio": (1, 2), "rapido_en_medio": (-1, 2)}
CONGELA, ORDENES = "congela", ("atras", "vaiven")
TODAS = (*FORMAS, CONGELA, *ORDENES)
EN = 50                       # dónde se para la imagen si no se dice
MEMORIA = 300e6               # bytes de fotogramas que se guardan a la vez para darles la vuelta
CANTIDAD = 60                 # la que tiene una rampa si no se dice otra (de 1 a 100)
FUERZA = 0.85                 # k con cantidad 100: lo más lento va al 15 % de la media y lo más rápido al 185 %
TRAMOS = 32                   # los trozos rectos con los que se lo damos a ffmpeg


def de(t):
    """La velocidad de un trozo o una toma."""
    return float(t.get("velocidad") or 1)


def largo(t):
    """Lo que dura en el montaje el rango de un trozo o una toma, en s."""
    return (t["salida_s"] - t["entrada_s"]) / de(t)


def invalida(v):
    """Texto del error si `v` no vale, o None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not MIN <= v <= MAX:
        return f"velocidad debe ser un número entre {MIN:g} y {MAX:g} (1 es la normal)"
    return None


def rampa_invalida(r):
    """Texto del error si la rampa `r` no vale, o None."""
    if not isinstance(r, dict) or r.get("forma") not in TODAS or set(r) - {"forma", "cantidad", *(("en",) if r.get("forma") == CONGELA else ())}:
        return f"rampa debe llevar «forma» ({', '.join(TODAS)}) y, si acaso, «cantidad» (y «en», si congela)"
    c = r.get("cantidad", CANTIDAD)
    if isinstance(c, bool) or not isinstance(c, (int, float)) or not 1 <= c <= 100:
        return "rampa: la cantidad debe ser un número entre 1 y 100"
    en = r.get("en", EN)
    if isinstance(en, bool) or not isinstance(en, (int, float)) or not 0 <= en <= 100:
        return "rampa: «en» debe ser un número entre 0 y 100"
    return None


def _fuerza(r):
    return FUERZA * r.get("cantidad", CANTIDAD) / 100


def recorrido(r, u):
    """Qué parte del trozo de vídeo (0 a 1) se ha visto en la parte `u` (0 a 1) del clip. Como en estudio.js."""
    if r and r["forma"] in ORDENES:
        return 1 - u if r["forma"] == "atras" else min(u, 1 - u)
    if r and r["forma"] == CONGELA:
        en, c = r.get("en", EN) / 100, r.get("cantidad", CANTIDAD) / 100
        return u if u < en else max(en, u - c)
    if not r or not 0 < u < 1:
        return u
    signo, n = FORMAS[r["forma"]]
    return u + signo * _fuerza(r) * math.sin(n * math.pi * u) / (n * math.pi)


def _reloj(v, rampa):
    """La expresión de setpts que pone la imagen a su velocidad. `rampa`: None o (rampa, segundo del vídeo leído en que empieza la
    toma, lo que dura en el montaje); fuera de la toma se va a la media."""
    if not rampa:
        return f"setpts=PTS/{v:g}"
    r, ini, dur = rampa
    xs = [ini + recorrido(r, i / TRAMOS) * dur * v for i in range(TRAMOS + 1)]
    partes = [f"min(T,{ini:.5f})/{v:g}", f"max(T-{xs[-1]:.5f},0)/{v:g}"]
    partes += [f"clip(T-{a:.5f},0,{b - a:.5f})*{dur / TRAMOS / (b - a):.6f}" for a, b in zip(xs, xs[1:])]
    return f"setpts='({'+'.join(partes)})/TB'"


def mezcla(v, fps_origen, fps):
    """True si a esa velocidad el original no da para `fps` fotogramas por segundo: hay que mezclar los vecinos, o iría a saltos."""
    return v < 1 and (fps_origen or fps) * v < fps - 0.5


def falta(v, rampa, fps_origen, fps):
    """True si en algún momento de la toma faltan fotogramas."""
    r = rampa if rampa and rampa["forma"] in FORMAS else None
    return mezcla(v * (1 - _fuerza(r)) if r else v, fps_origen, fps)


def marca(t):
    """Lo que distingue a una toma lenta de cómo se hacía antes (mezclando), para no aprovechar lo ya renderizado: {} si no va lenta."""
    return {"lenta": t.get("lenta", "fluida")} if falta(de(t), t.get("rampa"), None, FPS) else {}


def lenta_invalida(x):
    """Texto del error si `x` no vale para `lenta`, o None. Sin el campo, los fotogramas que faltan se inventan (fluida.py)."""
    return None if x == "mezcla" else "lenta solo puede ser «mezcla»"


def filtros_video(v, fps_origen, fps, rampa=None):
    """(antes, después) de dar tamaño a la imagen: los filtros que la ponen a su velocidad y a `fps`. Mezclar fotogramas cuesta
    mucho en imágenes grandes: va después. `rampa`: ver `_reloj` (las que no cambian la velocidad se hacen aparte)."""
    if rampa and rampa[0]["forma"] not in FORMAS:
        rampa = None
    if v == 1 and not rampa:
        return [f"fps={fps}"], []
    if falta(v, rampa and rampa[0], fps_origen, fps):
        return [_reloj(v, rampa)], [f"framerate=fps={fps}:interp_start=0:interp_end=255:scene=100"]
    return [_reloj(v, rampa), f"fps={fps}"], []


def parada(r, frames, desde=0):
    """Los filtros que paran la imagen de una toma de `frames` fotogramas que empieza en el `desde` de lo que se lee. [] si no se para."""
    if not r or r["forma"] != CONGELA:
        return []
    k = min(round(r.get("en", EN) / 100 * frames), frames - 1)
    n = min(round(r.get("cantidad", CANTIDAD) / 100 * frames), frames - k)
    return [f"loop=loop={n}:size=1:start={desde + k}", "setpts=N/FRAME_RATE/TB"]


def _piezas(forma, entrada, salida, antes, despues, total, fps):
    """[(primer fotograma, cuántos, sentido)] del original que hacen el trozo reordenado; sentido 0: el mismo, parado."""
    n0, n, n1 = round(antes * fps), round((salida - entrada) * fps), round(despues * fps)
    e = round(entrada * fps)
    if forma == "atras":
        tramos = [(e - n1, e + n + n0, -1)]
    else:
        ida = (n + 1) // 2
        tramos = [(e - n0, e + ida, 1), (e + ida - (n - ida) - n1, e + ida, -1)]
    res = []
    for a, b, s in tramos:
        a2, b2 = max(a, 0), max(min(b, total), max(a, 0) + 1)
        x = [(a2, a2 - a, 0), (a2, b2 - a2, s), (b2 - 1, max(b - b2, 0), 0)]            # si el vídeo no llega, se para en su primer o último fotograma
        res += [p for p in (x if s > 0 else x[::-1]) if p[1] > 0]
    return res


def datos(origen):
    """Del vídeo: {ancho, alto (sin girar), fps, dura, diez (bits), completa (la gama), etiquetas (las opciones de ffmpeg con las de color)}."""
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,pix_fmt,avg_frame_rate,color_range,color_space,color_transfer,color_primaries,duration", "-of", "default=nw=1", origen],
                       check=True, capture_output=True, text=True).stdout
    x = dict(l.split("=", 1) for l in p.splitlines() if "=" in l)
    num, _, den = x["avg_frame_rate"].partition("/")
    return {"ancho": int(x["width"]), "alto": int(x["height"]), "fps": float(num) / float(den or 1), "diez": "10" in x["pix_fmt"], "completa": x.get("color_range") == "pc",
            "dura": float(x["duration"]) if x.get("duration") not in (None, "", "N/A") else 0,
            "etiquetas": [v for k, o in (("color_range", "-color_range"), ("color_space", "-colorspace"), ("color_transfer", "-color_trc"), ("color_primaries", "-color_primaries"))
                          if x.get(k) not in (None, "", "unknown", "reserved") for v in (o, x[k])]}


def juntar(nombres, carpeta, destino, fallo):
    """Une en `destino`, sin recodificar, los vídeos `nombres` de `carpeta`. `fallo`: cómo empieza el error."""
    lista = os.path.join(carpeta, "lista.txt")
    with open(lista, "w", encoding="utf-8") as f:
        f.writelines(f"file '{n}'\n" for n in nombres)
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lista, "-c", "copy", "-video_track_timescale", "90000", destino],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError(f"{fallo}: " + (r.stderr.strip().splitlines() or ["ffmpeg falló"])[-1])


def reordenar(origen, destino, forma, entrada_s, salida_s, antes_s, despues_s, dur_s, hilos=2, grafica=((), ())):
    """Escribe en `destino` (sin sonido) el trozo `entrada_s`–`salida_s` de `origen` con sus fotogramas en el orden de `forma`, con `antes_s` de
    más por delante y `despues_s` por detrás. Darle la vuelta guarda los fotogramas en memoria: se hace por partes cortas. `grafica`: ver
    render.lectura."""
    x = datos(origen)
    fps, diez, etiquetas = x["fps"], x["diez"], x["etiquetas"]
    dur_s = dur_s or x["dura"] or salida_s
    parte = max(4, min(100, int(MEMORIA / (x["ancho"] * x["alto"] * (3 if diez else 1.5)))))
    pix = "yuv420p10le" if diez else "yuvj420p" if x["completa"] else "yuv420p"
    carpeta = tempfile.mkdtemp(prefix=".orden_", dir=os.path.dirname(destino) or ".")
    try:
        nombres = []
        for a, n, s in _piezas(forma, entrada_s, salida_s, antes_s, despues_s, max(int(dur_s * fps) - 1, 1), fps):
            cortes = [(a, n)] if s == 0 else [(a + i, min(parte, n - i)) for i in range(0, n, parte)]
            for b, m in (cortes[::-1] if s < 0 else cortes):
                leer = m if s else 1
                vf = [*grafica[1], f"fps={fps:.6f}", "tpad=stop_mode=clone:stop=-1", f"trim=end_frame={leer}", *(["reverse"] if s < 0 else [f"loop=loop={m - 1}:size=1:start=0"] if not s and m > 1 else []),
                      f"setpts=N/({fps:.6f}*TB)"]
                nombres.append(f"{len(nombres):05d}.mp4")
                r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", *grafica[0], "-threads", str(hilos), "-ss", f"{max(b - 0.5, 0) / fps:.5f}", "-i", origen, "-an", "-sn", "-dn",
                                    "-vf", ",".join(vf), "-frames:v", str(m), "-c:v", "libx264", "-preset", "ultrafast", "-crf", "6", "-pix_fmt", pix, *etiquetas, "-threads", str(hilos + 1),
                                    "-map_metadata", "-1", "-video_track_timescale", "90000", os.path.join(carpeta, nombres[-1])], capture_output=True, text=True, stdin=subprocess.DEVNULL)
                if r.returncode:
                    raise RuntimeError("no se pudo dar la vuelta al vídeo: " + (r.stderr.strip().splitlines() or ["ffmpeg falló"])[-1])
        juntar(nombres, carpeta, destino, "no se pudo dar la vuelta al vídeo")
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)


def filtros_audio(v):
    """Los filtros que ponen el sonido a esa velocidad sin cambiarle el tono."""
    res = []
    while v < 0.5:                # atempo no baja de la mitad de una vez
        res.append("atempo=0.5")
        v /= 0.5
    return res + ([f"atempo={v:g}"] if v != 1 else [])
