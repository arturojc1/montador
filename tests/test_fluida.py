"""Cámara lenta fluida: que el movimiento se encuentre, que los fotogramas inventados se parezcan a los de verdad, y que salga igual en el montaje y en la copia."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import test_correcciones as tc  # noqa: E402
import test_estudio as te  # noqa: E402
from montador import corregidos, edicion, fluida, montaje, render, velocidad  # noqa: E402

W, H, PASO = 640, 360, 12          # lo que se mueve el cuadro, en px por fotograma


def escena(x, w=W, h=H):
    """Un fondo con manchas y, encima, un cuadro con dibujo que está en `x`."""
    r = np.random.default_rng(3)
    fondo = r.normal(0, 1, (h // 8 + 2, w // 8 + 2)).astype(np.float32)
    X, Y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    im = 110 + 22 * fluida._tomar(fondo, X / 8, Y / 8)
    cx, cy = X - x, Y - 120
    dentro = (cx >= 0) & (cx < 160) & (cy >= 0) & (cy < 120)
    im[dentro] = (150 + 60 * np.sin(cx / 7) * np.cos(cy / 9))[dentro]
    return np.clip(im, 16, 235).astype(np.uint8)


def psnr(a, b):
    return 10 * np.log10(255 ** 2 / ((a.astype(np.float32) - b) ** 2).mean())


def grises(ruta, w=W, h=H, pix="gray", tipo=np.uint8):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", ruta, "-vf", f"scale={w}:{h}", "-pix_fmt", pix, "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(r, tipo).reshape(-1, h, w)


def video(ruta, n=30, salto=1, pix="yuv420p", *extra):
    """La escena, con el cuadro moviéndose PASO px por fotograma; `salto` 2 se queda con uno de cada dos."""
    datos = b"".join(escena(20 + PASO * k * salto).tobytes() for k in range(n))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", "25", "-i", "-", *extra, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "4", "-pix_fmt", pix, ruta],
                   input=datos, check=True)


class Movimiento(unittest.TestCase):
    def test_inventa_lo_que_habia_en_medio(self):
        a, real, b = (escena(100 + PASO * k) for k in (0, 1, 2))
        mezcla = psnr(real, (a.astype(np.float32) + b) / 2)
        u, v = fluida.movimiento(*(fluida.piramide(x.astype(np.float32)) for x in (a, b)), 0.5)
        self.assertGreater(psnr(real, fluida.entre(a, b, u, v, 0.5)), mezcla + 6)
        self.assertAlmostEqual(float(np.median(u[150:210, 160:250])), 2 * PASO, delta=1)
        self.assertLess(np.abs(np.median(u[20:100])), 0.3)                                # el fondo no se mueve
        # y a otros instantes, no solo a la mitad
        u, v = fluida.movimiento(*(fluida.piramide(x.astype(np.float32)) for x in (a, b)), 0.25)
        self.assertGreater(psnr(escena(100 + PASO // 2), fluida.entre(a, b, u, v, 0.25)), 27)

    def test_entre_dos_planos_distintos_no_inventa(self):
        a, b = escena(100), 255 - escena(100)[::-1]
        f = lambda x: {"planos": [x, x[::2, ::2], x[::2, ::2]], "juntos": [fluida.cuartetos(x)] * 3, "luz": fluida.piramide(fluida._pequena(x, 1))}
        fa, fb = f(a), f(b)
        self.assertIs(fluida._fotograma(fa, fb, 0.4)[0], a)
        self.assertIs(fluida._fotograma(fa, fb, 0.6)[0], b)

    def test_instantes(self):
        self.assertEqual(fluida.instantes(0.5, None, 1, 4, 6, 25), [-0.02, 0, 0.02, 0.04, 0.06, 0.08])
        r = {"forma": "frena", "cantidad": 100}
        x = fluida.instantes(1, r, 0, 50, 60, 25)
        self.assertAlmostEqual(x[25], velocidad.recorrido(r, 0.5) * 2)
        self.assertAlmostEqual(x[55], 55 / 25)
        self.assertEqual(x, sorted(x))

    def test_cuando_hace_falta(self):
        for t, fps, si in (({"velocidad": 0.5}, 25, True), ({"velocidad": 0.5}, 50, False), ({"velocidad": 0.5}, 29.97, True), ({"velocidad": 0.5, "lenta": "mezcla"}, 25, False), ({}, 25, False),
                           ({"velocidad": 2}, 25, False), ({"rampa": {"forma": "frena"}}, 25, True), ({"rampa": {"forma": "frena"}}, 120, False), ({"rampa": {"forma": "atras"}}, 25, False)):
            self.assertEqual(fluida.hace_falta(t, fps, 25), si, (t, fps))


@unittest.skipUnless(shutil.which("ffmpeg"), "hace falta ffmpeg")
class Fichero(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = lambda n: os.path.join(self.tmp.name, n)

    def test_a_la_mitad(self):
        video(self.f("a.mp4"), 20, 2)
        fluida.hacer(self.f("a.mp4"), self.f("b.mp4"), [0.2 + n / 50 for n in range(20)], W, H)
        x = grises(self.f("b.mp4"))
        self.assertEqual(len(x), 20)
        for n in range(20):
            self.assertGreater(psnr(x[n], escena(20 + PASO * (10 + n))), 30 if n % 2 == 0 else 25, n)

    def test_mas_alla_del_final_se_queda_en_el_ultimo(self):
        video(self.f("a.mp4"), 8)
        fluida.hacer(self.f("a.mp4"), self.f("b.mp4"), [n / 50 for n in range(25)], W, H)
        x = grises(self.f("b.mp4"))
        self.assertEqual(len(x), 25)
        self.assertGreater(psnr(x[24], escena(20 + PASO * 7)), 30)

    def test_diez_bits_y_su_color(self):
        video(self.f("a.mov"), 8, 2, "yuv420p10le", "-vf", "setparams=range=tv:colorspace=bt2020nc:color_trc=arib-std-b67:color_primaries=bt2020")
        fluida.aparte(self.f("a.mov"), self.f("b.mp4"), [n / 50 for n in range(10)], W, H)
        s = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=pix_fmt,color_transfer,color_primaries,color_space", "-of", "csv=p=0", self.f("b.mp4")], capture_output=True, text=True).stdout
        for x in ("yuv420p10le", "arib-std-b67", "bt2020nc", "bt2020"):
            self.assertIn(x, s)
        y = grises(self.f("b.mp4"), pix="gray10le", tipo=np.uint16)
        self.assertGreater(psnr(y[5] / 1023 * 255, grises(self.f("a.mov"), pix="gray10le", tipo=np.uint16)[2] / 1023 * 255), 12)

    def test_error_claro_y_sin_restos(self):
        with open(self.f("malo.mp4"), "wb") as f:
            f.write(b"nada")
        with self.assertRaises((RuntimeError, subprocess.CalledProcessError)):
            fluida.hacer(self.f("malo.mp4"), self.f("b.mp4"), [0, 1], W, H)
        with self.assertRaises(RuntimeError):
            fluida.aparte(self.f("malo.mp4"), self.f("b.mp4"), [0, 1], W, H)
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["malo.mp4"])


@unittest.skipUnless(shutil.which("ffmpeg"), "hace falta ffmpeg")
class Montaje(tc.Base):
    def setUp(self):
        super().setUp()
        self.orig = os.path.join(self.originales, "A.MP4")
        video(self.orig, 45)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", self.orig, "-vf", "scale=768:432", "-crf", "8", os.path.join(self.d, "proxies", "A.mp4")], check=True)
        self.e = dict(next(x for x in te.ENTRADAS if x["archivo"] == "A.MP4"), resolucion=f"{W}x{H}", proxy="proxies/A.mp4", duracion_s=1.8)

    def toma(self, **k):
        return {"archivo": "A.MP4", "ruta": self.orig, "entrada_s": 0.4, "salida_s": 0.8, "velocidad": 0.5, **k}

    def render(self, t, frames=20):
        salida = os.path.join(self.tmp.name, "toma.mp4")
        render._toma_intermedia(0, t, frames, 960, 540, 540, salida, "prueba")
        self.assertEqual([f for f in os.listdir(self.tmp.name) if "lenta" in f or "orden" in f], [])
        return grises(salida)

    def test_montaje_y_copia_iguales_y_mejor_que_la_mezcla(self):
        real = [escena(20 + PASO * (10 + n / 2)) for n in range(20)]
        x, y = self.render(self.toma()), self.render(self.toma(lenta="mezcla"))
        self.assertEqual(len(x), 20)
        nota = lambda v: np.mean([psnr(v[n], real[n]) for n in range(3, 18, 2)])
        self.assertGreater(nota(x), nota(y) + 2)
        r = corregidos.hacer(self.d, self.e, self.toma())
        z = grises(os.path.join(self.d, r["ruta"]))
        k = round((0.4 - r["desde_s"]) / 0.5 * 25)
        for n in range(2, 18):
            self.assertGreater(psnr(z[k + n], x[n]), 24, n)
            self.assertGreater(psnr(z[k + n], x[n]), max(psnr(z[k + n + s], x[n]) for s in (-2, 2)), n)
        self.assertNotEqual(corregidos.plan(self.d, self.e, self.toma())["rel"], corregidos.plan(self.d, self.e, self.toma(lenta="mezcla"))["rel"])

    def test_con_rampa_estabilizada_y_del_reves(self):
        r = {"forma": "lento_en_medio", "cantidad": 80}
        x = self.render(self.toma(velocidad=1, salida_s=1.2, rampa=r))
        for n in range(1, 19):
            self.assertGreater(psnr(x[n], escena(20 + PASO * (10 + 20 * velocidad.recorrido(r, n / 20)))), 21, n)
        self.assertEqual(len(self.render(self.toma(optica={"estabilizar": 50}))), 20)
        x = self.render(self.toma(rampa={"forma": "atras"}))
        self.assertGreater(psnr(x[1], escena(20 + PASO * 19)), psnr(x[1], escena(20 + PASO * 11)) + 3)
        x = self.render(self.toma(rampa={"forma": "congela", "cantidad": 40, "en": 50}))
        self.assertGreater(psnr(x[11], x[15]), 35)

    def test_lo_ya_renderizado_con_mezcla_no_vale(self):
        self.assertNotEqual(render._firma(self.toma()), render._firma({**self.toma(), "lenta": "mezcla"}))
        self.assertEqual(render._firma(self.toma())[0]["lenta"], "fluida")
        self.assertNotIn("lenta", render._firma(self.toma(velocidad=1))[0])
        x = lambda **k: {"seg": {"id": "s1"}, "tramo": {"ruta": __file__, "pulsos": [0, 1]}, "edl": {"tipo": "clips", "tomas": [self.toma(**k)]}}
        self.assertNotEqual(montaje.huella(x(), 540), montaje.huella(x(lenta="mezcla"), 540))

    def test_editar(self):
        ref = edicion.ref_de("s1", self.trozos()[0])
        self.llamar("editar", accion="lenta", refs=[ref], modo="mezcla")
        self.assertEqual(self.trozos()[0]["lenta"], "mezcla")
        self.llamar("editar", accion="lenta", refs=[ref], modo="fluida")
        self.assertNotIn("lenta", self.trozos()[0])
        self.llamar("editar", 400, accion="lenta", refs=[ref], modo="x")
        edicion.velocidad(self.d, [ref], 0.5, modo="mezcla")                       # las dos cosas, un solo cambio
        self.assertEqual((self.trozos()[0]["velocidad"], self.trozos()[0]["lenta"]), (0.5, "mezcla"))
        edicion.deshacer(self.d)
        self.assertFalse({"velocidad", "lenta"} & set(self.trozos()[0]))
        self.assertTrue(velocidad.lenta_invalida("x"))


if __name__ == "__main__":
    unittest.main()
