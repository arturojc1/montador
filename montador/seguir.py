"""Seguimiento de una zona de color (y del encuadre: ver `camara`): por dónde va lo que hay dentro de ella a lo largo del clip.

Se busca, fotograma a fotograma y en los dos sentidos desde el instante en que se colocó, el trozo de imagen que más se parece al de la
zona (correlación normalizada, sobre fotogramas pequeños en gris). La imagen es la misma que lleva la copia corregida: enderezada y
estabilizada, sin color. Sale una lista de [segundo del original, x, y], con lo que se ha movido la zona en % de la imagen que se ve.
Solo sigue la posición: ni el tamaño ni el giro.
"""
import math
import os
import subprocess

from . import color, corregidos, encuadre, optica, velocidad

FPS = 12.5                    # con la mitad de los fotogramas basta: entre dos no da tiempo a irse lejos
LADO = 36                     # px del lado mayor del trozo que se busca: la imagen se prepara a la escala que lo deja así
ANCHO = (160, 640)            # entre qué anchos puede quedar la imagen
BUSCA = 0.11                  # hasta dónde se busca de un fotograma al siguiente, en partes del ancho
PERDIDO = 0.5                 # por debajo de este parecido ya no es lo mismo: se para ahí
CAIDA = 0.25                  # y también si baja tanto de golpe respecto a como iba: algo lo ha tapado
APRENDE = 0.12                # cuánto se pone al día el trozo con cada fotograma: gira y cambia de luz poco a poco
TOLERANCIA = 0.12             # % de la imagen que se perdona al quitar puntos del recorrido
CAMARA = 0.6                  # segundos (del montaje) que promedia el encuadre que sigue a algo: va como una cámara al hombro de alguien tranquilo


def ruta(d, e, toma, z, t_s, traza=None):
    """{sigue: [[s, x, y], …], perdido: [desde_s o None, hasta_s o None]} de la zona `z`, colocada en el segundo `t_s` del original."""
    xs, _, perdido = _recorrido(d, e, toma, z, t_s, traza)
    lim = lambda v: round(float(min(max(v, -140), 140)), 2)
    return {"sigue": _pocos(xs, TOLERANCIA, color.MAX_SIGUE, lim), "perdido": perdido}


def camara(d, e, toma, z, t_s):
    """Como `ruta`, para el encuadre (ver encuadre.py): dónde está lo que hay en la zona `z`, en % de la imagen que se ve, con un movimiento suave.
    Donde se pierde, se queda quieta."""
    xs, tiempos, perdido = _recorrido(d, e, toma, z, t_s)
    x0, y0 = (z.get(k, color.ZONA_CAMPOS[k][2]) for k in ("x", "y"))
    puntos, n = [color.movida(xs, s) for s in tiempos], math.ceil(CAMARA * FPS * 2.5)
    pesos = [math.exp(-0.5 * (i / (CAMARA * FPS)) ** 2) for i in range(-n, n + 1)]
    ultimo = len(puntos) - 1

    def punto(i, j):            # más allá de las puntas sigue como iba: repetir la primera adelantaría la cámara al empezar, y la última la retrasaría al acabar
        borde = 0 if i < 0 else ultimo
        return puntos[i][j] if 0 <= i <= ultimo else 2 * puntos[borde][j] - puntos[min(max(2 * borde - i, 0), ultimo)][j]
    suave = lambda i, j: sum(p * punto(i + q, j) for q, p in zip(range(-n, n + 1), pesos)) / sum(pesos)
    lim = lambda v: round(float(min(max(v, encuadre.SIGUE[0]), encuadre.SIGUE[1])), 2)
    return {"sigue": _pocos([(s, x0 + suave(i, 0), y0 + suave(i, 1)) for i, s in enumerate(tiempos)], 0.05, encuadre.MAX_SIGUE, lim), "perdido": perdido}


def _pocos(xs, tol, tope, lim):
    while len(q := color.simplificar(xs, tol)) > tope:
        tol *= 1.5
    return [[round(s, 3), lim(x), lim(y)] for s, x, y in q]


def _recorrido(d, e, toma, z, t_s, traza=None):
    """([(segundo, x, y)] de lo que se ha movido la zona, los segundos de todos los fotogramas, dónde se pierde)."""
    import numpy as np
    frames, tiempos, W, H = _fotogramas(d, e, toma, z)
    if len(frames) < 2:
        raise ValueError("no hay bastantes fotogramas que seguir")
    x0, y0, ancho, alto = (z.get(k, color.ZONA_CAMPOS[k][2]) / 100 for k in ("x", "y", "ancho", "alto"))
    k0 = min(range(len(tiempos)), key=lambda i: abs(tiempos[i] - t_s))
    # el trozo: lo de dentro de la zona, sin pasar de media imagen ni bajar de 12 px
    tw, th = (int(min(max(p * lado * 0.8, 12), lado * 0.5)) // 2 * 2 + 1 for p, lado in ((ancho, W), (alto, H)))
    borde = max(tw, th) // 2 + math.ceil(BUSCA * W) + 2
    imagen = lambda i: np.pad(frames[i].astype(np.float32), borde, mode="edge")
    cx, cy = min(max(x0, 0), 1) * W - 0.5, min(max(y0, 0), 1) * H - 0.5
    primero = _trozo(imagen(k0), cx + borde, cy + borde, tw, th)
    if primero.std() < 1.5:
        raise ValueError("dentro de la zona no hay nada que reconocer (es todo liso): ponla sobre algo con detalle")
    puntos, perdido = {k0: (cx, cy)}, [None, None]
    for lado, paso in enumerate((-1, 1)):
        x, y, vx, vy, modelo, i, iba = cx, cy, 0.0, 0.0, primero, k0 + paso, None
        while 0 <= i < len(frames):
            im = imagen(i)
            nx, ny, parecido = _buscar(im, modelo, min(max(x + vx, 0), W - 1) + borde, min(max(y + vy, 0), H - 1) + borde, math.ceil(BUSCA * W))
            if traza is not None:
                traza.append((round(tiempos[i], 2), round(parecido, 2)))
            if parecido < PERDIDO or iba is not None and parecido < min(iba - CAIDA, 0.75):
                perdido[lado] = round(tiempos[i], 2)
                break
            iba = parecido if iba is None else 0.8 * iba + 0.2 * parecido
            # contra el trozo de partida, muy cerca: que no se vaya escurriendo poco a poco
            rx, ry, p = _buscar(im, primero, nx, ny, 2)
            if p > 0.75:
                nx, ny = rx, ry
            nx, ny = nx - borde, ny - borde
            vx, vy, x, y = (nx - x) * 0.7, (ny - y) * 0.7, nx, ny
            modelo = (1 - APRENDE) * modelo + APRENDE * _trozo(im, x + borde, y + borde, tw, th)
            puntos[i] = (x, y)
            if not (-0.02 * W < x < 1.02 * W and -0.02 * H < y < 1.02 * H):
                break
            i += paso
    orden = sorted(puntos)
    suave = lambda n, j: sum(puntos[orden[min(max(n + q, 0), len(orden) - 1)]][j] * p for q, p in ((-1, 0.25), (0, 0.5), (1, 0.25)))
    xs = [(tiempos[i], (suave(n, 0) - cx) / W * 100, (suave(n, 1) - cy) / H * 100) for n, i in enumerate(orden)]
    dx0, dy0 = color.movida(xs, t_s)
    return [(s, dx - dx0, dy - dy0) for s, dx, dy in xs], tiempos, perdido            # en el instante de partida, donde se puso


def _trozo(im, x, y, w, h):
    a, b = int(round(y)) - h // 2, int(round(x)) - w // 2
    return im[a:a + h, b:b + w]


def _buscar(im, modelo, x, y, radio):
    """(x, y, parecido) del sitio de `im` que más se parece a `modelo`, a `radio` px o menos de (x, y)."""
    import numpy as np
    h, w = modelo.shape
    a, b = max(int(round(y)) - h // 2 - radio, 0), max(int(round(x)) - w // 2 - radio, 0)
    zona = im[a:int(round(y)) + h // 2 + radio + 1, b:int(round(x)) + w // 2 + radio + 1]
    v = np.lib.stride_tricks.sliding_window_view(zona, (h, w))
    m = modelo - modelo.mean()
    cruz = np.einsum("ijkl,kl->ij", v, m, optimize=True)
    n = h * w
    # la varianza de cada ventana, con sumas acumuladas
    def sumas(q):
        c = np.zeros((q.shape[0] + 1, q.shape[1] + 1))
        c[1:, 1:] = q.astype(np.float64).cumsum(0).cumsum(1)
        return c[h:, w:] - c[:-h, w:] - c[h:, :-w] + c[:-h, :-w]
    var = np.maximum(sumas(zona * zona) - sumas(zona) ** 2 / n, 1e-3)
    p = cruz / np.sqrt(var * max(float((m * m).sum()), 1e-3))
    j, i = np.unravel_index(int(p.argmax()), p.shape)
    def fino(q, k):                 # el máximo, entre píxeles
        if not 0 < k < len(q) - 1:
            return 0.0
        den = q[k - 1] - 2 * q[k] + q[k + 1]
        return float((q[k - 1] - q[k + 1]) / (2 * den)) if den < -1e-9 else 0.0
    return b + i + w // 2 + fino(p[j], i), a + j + h // 2 + fino(p[:, i], j), float(p[j, i])


def _fotogramas(d, e, toma, z):
    """(fotogramas en gris de lo que se ve de la imagen, su segundo del original, ancho, alto)."""
    import numpy as np
    origen = corregidos._origen(d, e, False)
    if not origen:
        raise ValueError("falta la copia de trabajo del vídeo")
    v, o = velocidad.de(toma), optica.limpio(toma.get("optica") or {})
    a, b = optica.ventana(toma["entrada_s"], toma["salida_s"], e.get("duracion_s"), v)
    pw, ph, esquina = corregidos._marco(e, corregidos.PROXY_W, corregidos.PROXY_H)
    fx, fy = corregidos._visto(pw, ph, esquina)
    asp = pw * fx / (ph * fy)
    mayor = max(min(z.get("ancho", 40.0), 60) / 100, min(z.get("alto", 60.0), 60) / 100 / asp, 0.02)      # en partes del ancho
    W = int(min(max(LADO / 0.8 / mayor, ANCHO[0]), ANCHO[1])) // 2 * 2
    H = max(round(W / asp / 2) * 2, 2)
    # las mismas entradas que la copia, para que la estabilización mida lo mismo
    entrada, borrar = ["-ss", f"{a:g}", "-t", f"{b - a:.3f}", "-i", os.path.join(d, origen)], []
    cor = {k: x for k, x in (("optica", o), ("velocidad", v)) if x and x != 1}
    try:
        vf = corregidos._filtros_video(d, e, cor, a, entrada, False, borrar)
        vf += [f"crop={round(pw * fx)}:{round(ph * fy)}", f"scale={W}:{H}:flags=area", f"fps={FPS}", "format=gray"]
        crudo = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-threads", "2", *entrada, "-map", "0:v:0", "-vf", ",".join(vf), "-f", "rawvideo", "-"],
                               check=True, capture_output=True, stdin=subprocess.DEVNULL).stdout
    except subprocess.CalledProcessError as error:
        raise ValueError("no se pudo leer el vídeo") from error
    finally:
        for f in borrar:
            if os.path.exists(f):
                os.unlink(f)
    n = len(crudo) // (W * H)
    todos, s = np.frombuffer(crudo, np.uint8, n * W * H).reshape(n, H, W), [a + i / FPS * v for i in range(n)]
    dentro = [i for i in range(n) if toma["entrada_s"] - v / FPS <= s[i] <= toma["salida_s"] + v / FPS]
    return todos[dentro], [s[i] for i in dentro], W, H
