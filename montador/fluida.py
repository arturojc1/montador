"""Cámara lenta fluida: los fotogramas que le faltan al vídeo se inventan moviendo lo que hay entre los dos vecinos, en vez de mezclarlos.

Para cada instante `t` entre dos fotogramas se busca, en pequeño, el movimiento `u` que hace que uno (llevado `t·u` adelante) y otro (llevado
`(1−t)·u` atrás) enseñen lo mismo en ese punto; de grueso a fino, por mínimos cuadrados en ventanas (Lucas y Kanade). Con él se mueven los dos a
tamaño completo y se juntan. El `minterpolate` de ffmpeg da algo parecido, pero tarda más de un segundo por fotograma a 1080p y pasa por 8 bits.
"""
import functools
import json
import math
import os
import signal
import subprocess
import sys
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from . import musica, velocidad

ANCHO = 320                   # px: el tamaño al que se busca el movimiento
MINIMO = 12                   # px: el lado corto del nivel más pequeño
VENTANA = 4                   # px a cada lado: lo que se mueve junto
VUELTAS = 2                   # por nivel
CERCA = 0.04                  # a menos de esto de un fotograma de verdad, se pone ese
OTRO_PLANO = 14               # lo que se diferencian de media (de 255) dos fotogramas, ya movidos, si son de dos planos
HILOS = 3                     # con más se estorban
FRANJA = 64                   # filas de cada vez


def _caja(x, r):
    """La media en ventanas de 2r+1 por 2r+1."""
    np = musica._np()
    for eje in (0, 1):
        n = x.shape[eje]
        s = np.cumsum(np.concatenate([np.zeros_like(x.take([0], eje)), x], eje), eje, dtype=np.float32)
        a, b = np.maximum(np.arange(n) - r, 0), np.minimum(np.arange(n) + r + 1, n)
        d = (b - a).astype(np.float32)
        x = (s.take(b, eje) - s.take(a, eje)) / (d[:, None] if eje == 0 else d)
    return x


@functools.lru_cache(maxsize=16)
def _malla(h, w):
    np = musica._np()
    return np.arange(w, dtype=np.float32)[None, :], np.arange(h, dtype=np.float32)[:, None]


def _tomar(im, x, y):
    """`im` en los puntos (x, y), entre píxeles; fuera, el del borde. En float32."""
    np = musica._np()
    h, w = im.shape
    x, y = np.clip(x, 0, w - 1.001), np.clip(y, 0, h - 1.001)
    i, j = x.astype(np.int32), y.astype(np.int32)
    x -= i
    y -= j
    k, p = (j * w + i), im.ravel()
    a = p.take(k).astype(np.float32)
    a += x * (p.take(k + 1) - a)
    k += w
    b = p.take(k).astype(np.float32)
    b += x * (p.take(k + 1) - b)
    b -= a
    b *= y
    a += b
    return a


def _mitad(im):
    h, w = im.shape[0] // 2 * 2, im.shape[1] // 2 * 2
    return (im[0:h:2, 0:w:2] + im[1:h:2, 0:w:2] + im[0:h:2, 1:w:2] + im[1:h:2, 1:w:2]) * 0.25


def _ampliar(u, h, w):
    """El campo `u` a h×w, suave."""
    np = musica._np()
    X, Y = _malla(h, w)
    a, b = u.shape
    return _tomar(u, np.broadcast_to((X + 0.5) * b / w - 0.5, (h, w)), np.broadcast_to((Y + 0.5) * a / h - 0.5, (h, w)))


def _derivadas(im):
    np = musica._np()
    dx, dy = np.empty_like(im), np.empty_like(im)
    dx[:, 1:-1] = (im[:, 2:] - im[:, :-2]) * 0.5
    dx[:, 0], dx[:, -1] = 0, 0
    dy[1:-1] = (im[2:] - im[:-2]) * 0.5
    dy[0], dy[-1] = 0, 0
    return dx, dy


def piramide(im):
    """La imagen (float32) y sus mitades, de grande a pequeña."""
    res = [im]
    while min(res[-1].shape) // 2 >= MINIMO:
        res.append(_mitad(res[-1]))
    return res


def movimiento(pa, pb, t):
    """El campo (u, v), en px del nivel grande, con que lo que hay en `pa` pasa a `pb` visto en el instante `t`. `pa` y `pb`: ver `piramide`."""
    np = musica._np()
    u = v = None
    for a, b in zip(pa[::-1], pb[::-1]):
        h, w = a.shape
        X, Y = _malla(h, w)
        if u is None:
            u, v = np.zeros((h, w), np.float32), np.zeros((h, w), np.float32)
        else:
            kx, ky = w / u.shape[1], h / u.shape[0]
            u, v = _ampliar(u, h, w) * kx, _ampliar(v, h, w) * ky
        for _ in range(VUELTAS):
            wa, wb = _tomar(a, X - t * u, Y - t * v), _tomar(b, X + (1 - t) * u, Y + (1 - t) * v)
            dx, dy = _derivadas((1 - t) * wb + t * wa)
            e = wb - wa
            peso = 1 / (1 + np.abs(e) * 0.1)
            gx, gy = dx * peso, dy * peso
            xx, xy, yy = _caja(gx * dx, VENTANA) + 0.5, _caja(gx * dy, VENTANA), _caja(gy * dy, VENTANA) + 0.5
            ex, ey = _caja(gx * e, VENTANA), _caja(gy * e, VENTANA)
            det = xx * yy - xy * xy
            u -= np.clip((yy * ex - xy * ey) / det, -2, 2)
            v -= np.clip((xx * ey - xy * ex) / det, -2, 2)
            u, v = _caja(u, 2), _caja(v, 2)
    return u, v


def cuartetos(im):
    """El plano `im` (enteros de 8 o 16 bits) con cada píxel junto al de su derecha y a los dos de debajo en un solo entero: así se buscan de una
    vez, que es lo que más tarda."""
    np = musica._np()
    g, n = (np.uint32, 8) if im.dtype == np.uint8 else (np.uint64, 16)
    q = im.astype(g)
    q[:, :-1] |= im[:, 1:].astype(g) << g(n)
    q[:, -1] |= im[:, -1].astype(g) << g(n)
    par = g((1 << 2 * n) - 1)
    q[:-1] |= (q[1:] & par) << g(2 * n)
    q[-1] |= q[-1] << g(2 * n)
    return q


def _tomar_de(q, x, y):
    """`_tomar`, de unos `cuartetos`. Cambia `x` e `y`."""
    np = musica._np()
    h, w = q.shape
    np.clip(x, 0, w - 1.001, out=x)
    np.clip(y, 0, h - 1.001, out=y)
    i, j = x.astype(np.int32), y.astype(np.int32)
    x -= i
    y -= j
    j *= w
    j += i
    c = q.ravel().take(j.astype(np.intp), mode="clip").view(np.uint8 if q.dtype == np.uint32 else np.uint16).reshape(*x.shape, 4)
    a = c[..., 0].astype(np.float32)
    a += x * (c[..., 1] - a)
    b = c[..., 2].astype(np.float32)
    b += x * (c[..., 3] - b)
    b -= a
    b *= y
    a += b
    return a


def entre(a, b, u, v, t):
    """El plano de imagen que hay en el instante `t` entre `a` y `b` (planos o sus `cuartetos`), con el movimiento (u, v) a cualquier tamaño.
    Se hace por franjas: a tamaño completo, los pasos intermedios no caben en la caché y tardaría el triple."""
    np = musica._np()
    a, b = (x if x.dtype in (np.uint32, np.uint64) else cuartetos(x) for x in (a, b))
    h, w = a.shape
    kx, ky = w / u.shape[1], h / u.shape[0]
    X = np.arange(w, dtype=np.float32)
    cx = np.clip((X + 0.5) / kx - 0.5, 0, u.shape[1] - 1.001)
    ix = cx.astype(np.int32)
    cx = (cx - ix).astype(np.float32)
    # el campo, ya ensanchado; a lo alto, en cada franja
    campo = [(c[:, ix] * (1 - cx) + c[:, ix + 1] * cx).astype(np.float32) for c in (u * kx, v * ky)]
    res = np.empty((h, w), np.uint8 if a.dtype == np.uint32 else np.uint16)
    for y0 in range(0, h, FRANJA):
        Y = np.arange(y0, min(y0 + FRANJA, h), dtype=np.float32)[:, None]
        cy = np.clip((Y[:, 0] + 0.5) / ky - 0.5, 0, u.shape[0] - 1.001)
        iy = cy.astype(np.int32)
        cy = (cy - iy).astype(np.float32)[:, None]
        fu, fv = (c[iy] * (1 - cy) + c[iy + 1] * cy for c in campo)
        r = _tomar_de(a, X - t * fu, Y - t * fv)
        q = _tomar_de(b, X + (1 - t) * fu, Y + (1 - t) * fv)
        q -= r
        q *= t
        r += q
        r += 0.5
        res[y0:y0 + FRANJA] = r
    return res


def hace_falta(t, fps_origen, fps):
    """True si a la toma `t` le faltan fotogramas (va más despacio de lo que da el original) y se ha pedido inventarlos (lo normal)."""
    return t.get("lenta") != "mezcla" and velocidad.falta(velocidad.de(t), t.get("rampa"), fps_origen, fps)


def instantes(v, rampa, antes, frames, total, fps):
    """El segundo, contando desde donde empieza la toma, que se ve en cada uno de los `total` fotogramas: los `antes` primeros van delante de la
    toma, que dura `frames`. Fuera de ella se va a la velocidad media."""
    r = rampa if rampa and rampa["forma"] in velocidad.FORMAS else None
    dura = frames / fps * v
    return [(n / fps * v if not 0 < n < frames else velocidad.recorrido(r, n / frames) * dura) for n in range(-antes, total - antes)]


def _pequena(im, escala):
    """El plano de luz, a ANCHO px de ancho como mucho y en 8 bits."""
    np = musica._np()
    k = max(math.ceil(im.shape[1] / ANCHO), 1)
    h, w = im.shape[0] // k, im.shape[1] // k
    return (im[:h * k, :w * k].reshape(h, k, w, k).mean(axis=(1, 3), dtype=np.float32) * escala).astype(np.float32)


def _fotograma(a, b, t):
    """Los tres planos del instante `t` entre los fotogramas `a` y `b`: {planos, luz (su pirámide)}."""
    np = musica._np()
    u, v = movimiento(a["luz"], b["luz"], t)
    h, w = u.shape
    X, Y = _malla(h, w)
    if np.abs(_tomar(a["luz"][0], X - t * u, Y - t * v) - _tomar(b["luz"][0], X + (1 - t) * u, Y + (1 - t) * v)).mean() > OTRO_PLANO:
        return (a if t < 0.5 else b)["planos"]
    return [entre(p, q, u, v, t) for p, q in zip(a["juntos"], b["juntos"])]


def hacer(origen, destino, segundos, w, h, hilos=2, grafica=((), ())):
    """Escribe en `destino` (sin sonido, a 25 fps) lo que se ve en cada uno de los `segundos` de `origen`, en orden, a w×h.
    `grafica`: ver render.lectura."""
    np = musica._np()
    x = velocidad.datos(origen)
    fps, diez = x["fps"], x["diez"]
    w, h = w // 2 * 2, h // 2 * 2
    primero = max(math.floor(min(segundos) * fps) - 1, 0)
    pix, tipo, escala = ("yuv420p10le", np.uint16, 0.25) if diez else ("yuvj420p" if x["completa"] else "yuv420p", np.uint8, 1.0)
    lee = subprocess.Popen(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", *grafica[0], "-threads", str(hilos), "-ss", f"{max(primero - 0.5, 0) / fps:.5f}", "-i", origen, "-an", "-sn", "-dn",
                            "-vf", ",".join([*grafica[1], f"fps={fps:.6f}", f"scale={w}:{h}"]), "-pix_fmt", pix, "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    # por la tubería no llega el color: hay que ponérselo a los fotogramas (las opciones solas no llegan todas al fichero)
    pares = dict(zip(x["etiquetas"][::2], x["etiquetas"][1::2]))
    color_de = ":".join(f"{k}={pares[o]}" for k, o in (("range", "-color_range"), ("colorspace", "-colorspace"), ("color_trc", "-color_trc"), ("color_primaries", "-color_primaries")) if o in pares)
    escribe = subprocess.Popen(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", pix, "-s", f"{w}x{h}", "-r", f"{velocidad.FPS}", "-i", "-", "-vf", f"setparams={color_de}" if color_de else "null",
                                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "6", "-pix_fmt", pix, *x["etiquetas"], "-threads", str(hilos), "-map_metadata", "-1",
                                "-video_track_timescale", "90000", destino], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    luz, color = w * h, (w // 2) * (h // 2)
    bytes_ = (luz + 2 * color) * tipo().itemsize
    vistos, fin = {}, False                        # los últimos fotogramas leídos, por su número
    ultimo = primero - 1

    def leer(n):
        """El fotograma `n` del original; si se acaba antes, el último que haya."""
        nonlocal ultimo, fin
        while ultimo < n and not fin:
            d = lee.stdout.read(bytes_)
            if len(d) < bytes_:
                fin = True
                break
            p = np.frombuffer(d, tipo)
            ultimo += 1
            vistos[ultimo] = {"planos": [p[:luz].reshape(h, w), p[luz:luz + color].reshape(h // 2, w // 2), p[luz + color:].reshape(h // 2, w // 2)]}
            vistos.pop(ultimo - 3, None)
        if not vistos:
            raise RuntimeError("no se pudo leer el vídeo")
        return vistos[min(max(n, min(vistos)), ultimo)]

    def con_luz(f):
        if "luz" not in f:
            f["juntos"] = [cuartetos(p) for p in f["planos"]]
            f["luz"] = piramide(_pequena(f["planos"][0], escala))
        return f

    def soltar(pendientes, hasta):
        while len(pendientes) > hasta:
            r = pendientes.popleft()
            for p in (r if isinstance(r, list) else r.result()):
                escribe.stdin.write(p.tobytes())

    try:
        pendientes = deque()
        with ThreadPoolExecutor(HILOS) as grupo:
            for s in segundos:
                pos = max(s * fps, primero)
                n = math.floor(pos + CERCA)
                a, t = leer(n), pos - n
                if t < CERCA:
                    pendientes.append(a["planos"])
                else:
                    b = leer(n + 1)
                    a = leer(n)
                    pendientes.append(a["planos"] if a is b else (b["planos"] if t > 1 - CERCA else grupo.submit(_fotograma, con_luz(a), con_luz(b), t)))
                soltar(pendientes, 2 * HILOS)
            soltar(pendientes, 0)
        escribe.stdin.close()
        error = escribe.stderr.read().decode(errors="replace")
        if escribe.wait():
            raise RuntimeError("no se pudo hacer la cámara lenta: " + (error.strip().splitlines() or ["ffmpeg falló"])[-1])
    except BrokenPipeError:
        raise RuntimeError("no se pudo hacer la cámara lenta: " + (escribe.stderr.read().decode(errors="replace").strip().splitlines() or ["ffmpeg falló"])[-1]) from None
    finally:
        for p in (lee, escribe):
            if p.poll() is None:
                p.kill()
            p.wait()
        lee.stdout.close()
        escribe.stderr.close()
        if not escribe.stdin.closed:
            try:
                escribe.stdin.close()
            except BrokenPipeError:
                pass
        if escribe.returncode and os.path.exists(destino):
            os.unlink(destino)


def aparte(origen, destino, segundos, w, h, hilos=2):
    """`hacer` en otro proceso, a baja prioridad: mientras se edita, el estudio tiene que seguir contestando."""
    r = subprocess.run(["nice", "-n", "10", sys.executable, "-m", "montador.fluida"], input=json.dumps([origen, destino, segundos, w, h, hilos]), capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.abspath(__file__)))})
    if r.returncode:
        raise RuntimeError((r.stderr.strip().splitlines() or ["no se pudo hacer la cámara lenta"])[-1])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))          # para que cierre también su ffmpeg
    try:
        hacer(*json.load(sys.stdin))
    except (RuntimeError, OSError, subprocess.CalledProcessError) as x:
        sys.exit(str(x))
