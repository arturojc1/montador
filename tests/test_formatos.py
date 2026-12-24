"""Exportar en vertical y en cuadrado: el tamaño, por dónde se corta cada toma, los textos, el recuadro y el camino entero."""
import os
import tempfile
import unittest

import numpy as np

from montador import encuadre, montaje, recuadro, render, titulos
from tests import test_correcciones as tc


class Cuentas(unittest.TestCase):
    def ventana(self, e, aspecto, cuadro, foto=False, u=0.0):
        """(izquierda, arriba, ancho, alto) de lo que se ve, en partes de la imagen."""
        e = encuadre.en_formato(e, aspecto, cuadro, foto)
        an, al = encuadre.imagen(aspecto, foto, cuadro)
        s, cx, cy = encuadre.vista(e, *encuadre.imagen_tras_fondo(e, an, al), u, cuadro)
        return [round(v, 4) for v in (0.5 + (cx - 0.5 / s) / an, 0.5 + (cy - 0.5 / s) / al, 1 / s / an, 1 / s / al)]

    def test_tamanos(self):
        self.assertEqual([render.tamano(a) for a in (540, 1080, 2160)], [(960, 540), (1920, 1080), (3840, 2160)])
        with render.en_formato("vertical"):
            self.assertEqual([render.tamano(a) for a in (540, 1080, 2160)], [(540, 960), (1080, 1920), (2160, 3840)])
            self.assertEqual(montaje._medida(montaje.MOVIL)[:2], (720, 1280))
        with render.en_formato("cuadrado"):
            self.assertEqual(render.tamano(1080), (1080, 1080))
        self.assertEqual((render.tamano(1080), montaje._medida(montaje.PREVIA)[:2]), ((1920, 1080), (960, 540)))

    def test_lo_que_se_ve_en_vertical_sale_de_lo_que_se_ve_en_horizontal(self):
        v, a = 9 / 16, 16 / 9
        ancho = v / a
        self.assertEqual(self.ventana({}, a, v), [round(0.5 - ancho / 2, 4), 0, round(ancho, 4), 1])                 # todo el alto, por el centro
        self.assertEqual(self.ventana({"vertical": 100}, a, v), [round(1 - ancho, 4), 0, round(ancho, 4), 1])
        self.assertEqual(self.ventana({"vertical": -100}, a, v)[0], 0)
        # ampliado al doble y arriba a la derecha: dentro de ese cuarto
        x, y, w, h = self.ventana({"escala": 200, "x": 100, "y": -100}, a, v)
        self.assertEqual([y, h], [0, 0.5])
        self.assertAlmostEqual(x + w / 2, 0.75, places=3)
        self.assertAlmostEqual(self.ventana({"escala": 200, "x": 100, "y": -100, "vertical": -100}, a, v)[0], 0.5, places=3)
        # un 4:3 no enseña más alto que en 16:9
        self.assertEqual(self.ventana({}, 4 / 3, v)[1:4:2], [0.125, 0.75])
        # un vídeo de móvil llena el cuadro; en cuadrado, por el centro
        self.assertEqual(self.ventana({}, v, v), [0, 0, 1, 1])
        self.assertEqual(self.ventana({}, v, 1.0), [0, 0.2188, 1, 0.5625])
        # el movimiento va de uno a otro
        e = {"hasta": {"escala": 200, "x": 100}}
        self.assertEqual(self.ventana(e, a, v)[3], 1)
        self.assertAlmostEqual(self.ventana(e, a, v, u=1.0)[3], 0.5, places=3)

    def test_las_fotos_van_enteras(self):
        self.assertEqual(encuadre.en_formato({}, 4 / 3, 9 / 16, True)["fondo"], "difuminado")
        self.assertEqual(self.ventana({}, 4 / 3, 9 / 16, True)[::2], [0, 1])
        self.assertEqual(encuadre.en_formato({"fondo": "llenar"}, 4 / 3, 9 / 16, True)["fondo"], "llenar")
        _, y, w, h = self.ventana({"fondo": "llenar"}, 4 / 3, 9 / 16, True)
        self.assertEqual((y, h), (0, 1))
        self.assertAlmostEqual(w, 9 / 16 / (4 / 3), places=3)

    def test_en_horizontal_no_cambia_nada(self):
        e = {"escala": 150, "x": 20, "fondo": "llenar", "hasta": {"escala": 200}}
        self.assertEqual(encuadre.en_formato({**e, "vertical": 40}, 4 / 3, 16 / 9), e)
        self.assertEqual(encuadre.apaisado({**e, "vertical": 40}), e)
        self.assertEqual(encuadre.limpio({"vertical": 0}), {})
        self.assertIsNotNone(encuadre.invalido({"vertical": 101}))
        self.assertEqual(encuadre.partir({**e, "vertical": 40}, 0.5)[1]["vertical"], 40)

    def test_recuadro_y_textos(self):
        r = {"posicion": "abajo-derecha", "tam": 30}
        x, y, w, h = recuadro.sitio(r, 16 / 9, cuadro=9 / 16)
        self.assertGreater(w, 0.45)
        self.assertAlmostEqual((w * 9) / (h * 16), 16 / 9, places=6)
        self.assertAlmostEqual((1 - x - w) * 9, (1 - y - h) * 16, places=6)                 # igual de lejos de los dos bordes
        self.assertIn("PlayResX: 1920", titulos.ass({"texto": "Hola"}, 5))
        with render.en_formato("vertical"):
            g = titulos.ass({"texto": "Hola"}, 5)
        self.assertIn("PlayResX: 1080\nPlayResY: 1920", g)
        self.assertIn("\\fs108", g)


def toma(d, ruta, destino, W, H, **campos):
    c = {"archivo": "x", "ruta": ruta, "entrada_s": 0.0, "salida_s": 0.4, **campos}
    render._toma_intermedia(0, c, 10, W, H, min(W, H), destino, "p")
    return np.frombuffer(tc.ff("-i", destino, "-vf", "format=gray", "-f", "rawvideo", "-"), np.uint8).reshape(-1, H, W).astype(int)


class EnLaToma(unittest.TestCase):
    def test_se_corta_por_donde_se_dice(self):
        """Una imagen cuyo gris dice en qué columna está: en vertical se ve la parte pedida, con la imagen sin deformar."""
        with tempfile.TemporaryDirectory() as d:
            o = os.path.join(d, "o.mp4")
            tc.ff("-f", "lavfi", "-i", "color=gray:s=1280x720:d=0.6:r=25,format=yuv420p,geq=lum='30+180*X/W':cb=128:cr=128", "-c:v", "libx264", "-crf", "4", o)
            for W, H, f in ((540, 960, "vertical"), (540, 540, "cuadrado")):
                ancho = W / H / (16 / 9)
                for lado in (-100, 0, 60):
                    with render.en_formato(f):
                        im = toma(d, o, os.path.join(d, "e.mp4"), W, H, encuadre={"vertical": lado})
                    x0 = (1 - ancho) / 2 * (1 + lado / 100)
                    for x in (0.1, 0.5, 0.9):
                        self.assertAlmostEqual(im[5, H // 2, int(x * W)], (14 + 180 * (x0 + x * ancho)) * 255 / 219, delta=3, msg=(f, lado, x))


if __name__ == "__main__":
    unittest.main()
