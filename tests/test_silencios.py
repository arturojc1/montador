"""Las pausas de la voz (silencios.py) y quitarlas de la apertura (edicion.quitar_silencios)."""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import numpy as np

from montador import edicion, silencios

from . import test_edicion as ted


def hablar(ruta, tramos, dura, ruido=0.004, golpes=()):
    """Un sonido con `ruido` de fondo en el que «se habla» en los `tramos`: sílabas de unos 0,2 s con huecos cortos."""
    r = 16000
    t = np.arange(int(dura * r)) / r
    x = np.random.default_rng(1).normal(0, ruido, len(t))
    voz = 0.25 * (np.sin(2 * np.pi * 220 * t) + 0.6 * np.sin(2 * np.pi * 700 * t) + 0.3 * np.sin(2 * np.pi * 1900 * t)) * (0.55 + 0.45 * np.sin(2 * np.pi * 4.5 * t))
    for a, b in tramos:
        m = (t >= a) & (t < b)
        x[m] += voz[m]
    for g in golpes:
        m = (t >= g) & (t < g + 0.05)
        x[m] += 0.5 * np.sin(2 * np.pi * 900 * t[m])
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(r), "-ac", "1", "-i", "-", ruta], input=x.astype(np.float32).tobytes(), check=True)


class TestPausas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.ruta = os.path.join(self.tmp, "a.wav")

    def cerca(self, res, esperado):
        self.assertEqual(len(res), len(esperado), res)
        for (a, b), (c, d) in zip(res, esperado):
            self.assertAlmostEqual(a, c, delta=0.12)
            self.assertAlmostEqual(b, d, delta=0.12)

    def test_encuentra_las_pausas_con_ruido_de_fondo(self):
        for ruido in (0.0005, 0.004, 0.03):
            hablar(self.ruta, [(1.5, 4.0), (4.5, 6.0), (8.0, 10.0)], 11.0, ruido)
            with self.subTest(ruido=ruido):
                # las puntas también; la de medio segundo no llega
                self.cerca(silencios.pausas(self.ruta, 0.0, 11.0), [(0.0, 1.38), (6.2, 7.88), (10.2, 11.0)])

    def test_mide_desde_donde_se_le_dice(self):
        hablar(self.ruta, [(1.5, 4.0), (4.5, 6.0), (8.0, 10.0)], 11.0)
        self.cerca(silencios.pausas(self.ruta, 3.0, 9.0), [(6.2, 7.88)])
        self.cerca(silencios.pausas(self.ruta, 3.0, 9.0, 0.4), [(6.2, 7.88)])            # quitar 0,2 s no vale la pena si no queda hueco

    def test_un_golpe_suelto_no_es_voz(self):
        hablar(self.ruta, [(0.0, 3.0), (6.0, 9.0)], 9.0, golpes=(4.5,))
        self.cerca(silencios.pausas(self.ruta, 0.0, 9.0), [(3.2, 5.88)])

    def test_sin_voz_o_sin_sonido_no_hay_nada_que_quitar(self):
        hablar(self.ruta, [], 6.0, ruido=0.1)
        self.assertEqual(silencios.pausas(self.ruta, 0.0, 6.0), [])
        hablar(self.ruta, [(0.0, 6.0)], 6.0)
        self.assertEqual(silencios.pausas(self.ruta, 0.0, 6.0), [])
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=s=64x36:d=2", "-an", self.ruta + ".mp4"], check=True)
        self.assertEqual(silencios.pausas(self.ruta + ".mp4", 0.0, 2.0), [])

    def test_lo_que_queda(self):
        q = silencios.quedan
        self.assertEqual(q(0, 10, []), [[0, 10]])
        self.assertEqual(q(0, 10, [[0, 1], [4, 6], [9, 10]]), [[1, 4], [6, 9]])
        self.assertEqual(q(0, 10, [[4, 6], [6.2, 8]]), [[0, 6.2], [8, 10]])                 # un «sí» suelto no se pierde: se queda su pausa
        self.assertEqual(q(0, 10, [[0.3, 2], [5, 6]]), [[0, 5], [6, 10]])
        self.assertEqual(q(0, 10, [[5, 9.8]]), [[0, 10]])


class TestQuitar(ted.te.Base):
    poner, trozos = ted.TestEdicion.poner, ted.TestEdicion.trozos

    def quitar(self, pausas, **t):
        self.poner([{**ted.te.trozo("A.MP4", 10.0, 20.0, ancla="apertura", voz=True), **t}, ted.te.trozo("B.MP4", 5.0, 9.0)])
        with mock.patch.object(silencios, "pausas", return_value=pausas) as m, mock.patch("os.path.isfile", return_value=True):
            r = edicion.quitar_silencios(self.d, "s1/A.MP4@10.0", 1.2)
        self.assertEqual(m.call_args.args[1:], (10.0, 20.0, 1.2))
        return r, [x for x in self.trozos() if x["archivo"] == "A.MP4"]

    def test_parte_y_junta_en_una_sola_edicion(self):
        antes = len(edicion._lotes(self.d))
        r, xs = self.quitar([[12.0, 14.0], [16.5, 18.0]])
        self.assertEqual([(x["entrada_s"], x["salida_s"], x["ancla"], x["voz"]) for x in xs],
                         [(10.0, 12.0, "apertura", True), (14.0, 16.5, "apertura", True), (18.0, 20.0, "apertura", True)])
        self.assertIn("3,5 s menos", " ".join(r["avisos"]))
        self.assertEqual(len(edicion._lotes(self.d)), antes + 1)
        edicion.deshacer(self.d)
        self.assertEqual([(x["entrada_s"], x["salida_s"]) for x in self.trozos() if x["archivo"] == "A.MP4"], [(10.0, 20.0)])

    def test_cada_parte_se_queda_con_lo_suyo(self):
        _, xs = self.quitar([[12.0, 14.0], [16.0, 18.0]], fundido_entrada_s=0.5, fundido_salida_s=0.6, fundido_img_salida_s=1.0, volumen_db=-3, titulo={"texto": "Hola"},
                            color={"contraste": 20}, encuadre={"escala": 120, "hasta": {"escala": 200}},
                            marcadores=[{"s": 11.0}, {"s": 13.0}, {"s": 15.0}])
        a, b, c = xs
        self.assertEqual([x.get("volumen_db") for x in xs], [-3, -3, -3])
        self.assertEqual([x.get("color") for x in xs], [{"contraste": 20}] * 3)
        self.assertEqual([x.get("titulo") is not None for x in xs], [True, False, False])
        self.assertEqual([(x.get("fundido_entrada_s"), x.get("fundido_salida_s"), x.get("fundido_img_salida_s")) for x in xs], [(0.5, None, None), (None, None, None), (None, 0.6, 1.0)])
        self.assertEqual([[m["s"] for m in x.get("marcadores", [])] for x in xs], [[11.0], [15.0], []])
        # el movimiento de la cámara sigue por donde iba, sin lo que se ha quitado
        self.assertEqual((a["encuadre"]["escala"], c["encuadre"]["hasta"]["escala"]), (120, 200))
        self.assertLess(a["encuadre"]["hasta"]["escala"], b["encuadre"]["escala"])
        self.assertLess(b["encuadre"]["hasta"]["escala"], c["encuadre"]["escala"])

    def test_la_voz_en_off_se_queda_donde_empezaba(self):
        for desde, esperado in ((0.0, [0.0, None, None]), (1.0, [1.0, None, None]), (3.0, [None, 0.0, None]), (5.0, [None, 1.0, None]), (9.0, [None, None, 1.0])):
            with self.subTest(desde=desde):
                n = {"archivo": "a.wav", "dura_s": 2.0, "desde_s": desde}
                _, xs = self.quitar([[12.0, 14.0], [16.0, 18.0]], narracion=n)
                self.assertEqual([x["narracion"].get("desde_s", 0.0) if x.get("narracion") else None for x in xs], esperado)

    def test_sin_pausas_no_cambia_nada(self):
        r, xs = self.quitar([])
        self.assertEqual((r["cambios"], len(xs)), ([], 1))
        self.assertIn("no hay pausas", r["avisos"][0])

    def test_solo_en_la_apertura_y_con_una_pausa_razonable(self):
        self.poner([ted.te.trozo("A.MP4", 10.0, 20.0, voz=True), ted.te.trozo("B.MP4", 5.0, 9.0, ancla="apertura")])
        with self.assertRaisesRegex(edicion.ErrorEdicion, "apertura"):
            edicion.quitar_silencios(self.d, "s1/A.MP4@10.0")
        for mala in (0.1, 9, "x"):
            with self.assertRaises(edicion.ErrorEdicion):
                edicion.quitar_silencios(self.d, "s1/B.MP4@5.0", mala)


if __name__ == "__main__":
    unittest.main()
