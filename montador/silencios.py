"""Las pausas de lo que se dice en un trozo de vídeo, para quitarlas: dónde calla la voz, mirando solo el sonido.

Se mide la fuerza de la banda de la voz cada 20 ms. Lo que cuenta como callado depende de cada grabación: queda entre el ruido de fondo
(lo más flojo que hay) y la voz (lo más fuerte). Un golpe suelto dentro de una pausa no es voz."""
import subprocess

FPS = 50                      # medidas por segundo
RITMO = 8000                  # Hz: de sobra para la voz
BANDA = "highpass=f=180,highpass=f=180,lowpass=f=3200"
UMBRAL = 0.42                 # entre el ruido (0) y la voz (1), en dB: por debajo está callado
DIFERENCIA_DB = 9.0           # si entre la voz y el ruido hay menos, no se distinguen
GOLPE_S = 0.12                # un sonido más corto que esto, con silencio a los dos lados, no es voz
ANTES_S, DESPUES_S = 0.12, 0.2          # lo que se deja antes de volver a hablar y después de callar
PAUSA_MIN_S, PAUSA_MAX_S, PAUSA_S = 0.4, 3.0, 0.8       # desde qué largo se puede quitar una pausa, y la de siempre


def _fuerza(ruta, desde_s, hasta_s):
    """Los dB de cada 1/FPS s del sonido entre los dos instantes."""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-ss", f"{desde_s:.3f}", "-t", f"{hasta_s - desde_s:.3f}", "-i", ruta, "-map", "0:a:0?",
                        "-af", BANDA, "-ac", "1", "-ar", str(RITMO), "-f", "f32le", "-"], capture_output=True, stdin=subprocess.DEVNULL)
    paso = RITMO // FPS
    x = np.frombuffer(r.stdout[:len(r.stdout) // 4 * 4], np.float32)
    x = x[:len(x) // paso * paso].reshape(-1, paso)
    return 20 * np.log10(np.sqrt((x.astype(np.float64) ** 2).mean(axis=1)) + 1e-6)


def _tramos(callado):
    """[(callado, desde, hasta)] de las rachas de la lista."""
    res = []
    for i, v in enumerate(callado):
        if res and res[-1][0] == v:
            res[-1][2] = i + 1
        else:
            res.append([v, i, i + 1])
    return res


def pausas(ruta, desde_s, hasta_s, minima_s=PAUSA_S):
    """[[a, b], …] en segundos del vídeo: lo que se puede quitar entre los dos instantes sin tocar la voz. [] si no hay nada, o si no se oye
    la voz por encima del ruido. Las puntas también cuentan: lo de antes de empezar a hablar y lo de después de acabar."""
    import numpy as np
    db = _fuerza(ruta, desde_s, hasta_s)
    if len(db) < FPS:
        return []
    db = np.convolve(np.pad(db, 2, mode="edge"), np.ones(5) / 5, "valid")             # 0,1 s: que no cuenten los huecos entre sílabas
    ruido, voz = np.percentile(db, 8), np.percentile(db, 92)
    if voz - ruido < DIFERENCIA_DB:
        return []
    rachas = _tramos((db < ruido + UMBRAL * (voz - ruido)).tolist())
    callado = []
    for k, (v, a, b) in enumerate(rachas):
        golpe = not v and b - a <= GOLPE_S * FPS + 4 and 0 < k < len(rachas) - 1 and min(rachas[k - 1][2] - rachas[k - 1][1], rachas[k + 1][2] - rachas[k + 1][1]) >= 0.25 * FPS
        callado += [v or golpe] * (b - a)
    res = []
    for v, a, b in _tramos(callado):
        if not v:
            continue
        x = desde_s if a == 0 else desde_s + a / FPS + DESPUES_S
        y = hasta_s if b == len(callado) else desde_s + b / FPS - ANTES_S
        if (b - a) / FPS >= minima_s and y - x >= 0.2:
            res.append([round(x, 3), round(y, 3)])
    return res


def quedan(desde_s, hasta_s, fuera, minimo_s=0.4):
    """[[a, b], …]: los trozos que quedan al quitar `fuera`. Uno más corto que `minimo_s` no se deja suelto: se queda la pausa que
    lo separa del anterior (o, si es el primero, la que viene detrás)."""
    res, a = [], desde_s
    for x, y in [*fuera, [hasta_s, hasta_s]]:
        if x - a >= minimo_s:
            res.append([round(a, 3), round(x, 3)])
        elif res and x > a:
            res[-1][1] = round(x, 3)
        elif x > a:
            continue
        a = y
    return res or [[desde_s, hasta_s]]
