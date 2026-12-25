"""Las medidas guardadas de una sesión a otra: se mide una vez por fichero, y otra si el fichero cambia."""
import os
import random
import tempfile
import unittest
from unittest import mock

from montador import elecciones, medidas, render


class TestMedidas(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        self.f = os.path.join(t.name, "a.mp3")
        with open(self.f, "wb") as f:
            f.write(b"uno")
        for p in (mock.patch.dict(os.environ, {"MONTADOR_BIBLIOTECA": os.path.join(t.name, "b")}), mock.patch.dict(medidas._LEIDAS, clear=True),
                  mock.patch.dict(render._SONORIDAD, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.veces = 0

    def medir(self, valor=-14.5):
        self.veces += 1
        return valor

    def otra_sesion(self):
        medidas._LEIDAS.clear()
        render._SONORIDAD.clear()

    def test_se_mide_una_vez_y_vale_en_otra_sesion(self):
        for _ in range(2):
            self.assertEqual(medidas.recordar(["x", 1], self.f, self.medir), -14.5)
        self.otra_sesion()
        self.assertEqual(medidas.recordar(["x", 1], self.f, self.medir), -14.5)
        self.assertEqual(self.veces, 1)

    def test_otra_pregunta_u_otro_contenido_se_miden(self):
        medidas.recordar(["x", 1], self.f, self.medir)
        medidas.recordar(["x", 2], self.f, self.medir)
        with open(self.f, "wb") as f:
            f.write(b"otra cosa")
        medidas.recordar(["x", 1], self.f, self.medir)
        self.assertEqual(self.veces, 3)

    def test_lo_que_no_se_pudo_medir_se_vuelve_a_intentar(self):
        medidas.recordar("x", self.f, lambda: self.medir(None))
        self.assertEqual(medidas.recordar("x", self.f, self.medir), -14.5)

    def test_un_fichero_estropeado_o_una_carpeta_sin_permiso_no_impiden_medir(self):
        medidas.recordar("x", self.f, self.medir)
        with open(medidas._ruta(), "w") as f:
            f.write("{roto")
        self.otra_sesion()
        self.assertEqual(medidas.recordar("x", self.f, self.medir), -14.5)
        self.otra_sesion()
        with mock.patch.dict(os.environ, {"MONTADOR_BIBLIOTECA": os.path.join(self.f, "no-es-carpeta")}):
            self.assertEqual(medidas.recordar("x", self.f, self.medir), -14.5)

    def test_no_crece_sin_fin(self):
        with mock.patch.object(medidas, "MAX", 3):
            for i in range(5):
                medidas.recordar(i, self.f, self.medir)
            self.otra_sesion()
            medidas.recordar(4, self.f, self.medir)
            self.assertEqual(self.veces, 5)
            medidas.recordar(0, self.f, self.medir)
            self.assertEqual(self.veces, 6)

    def test_la_sonoridad_de_la_musica_no_se_repite_al_volver_a_abrir(self):
        with mock.patch.object(render, "_medir_lufs", side_effect=lambda *a: self.medir()):
            for _ in range(2):
                self.assertEqual(render.sonoridad_lufs(self.f, 1, 2), -14.5)
                self.otra_sesion()
            render.sonoridad_lufs(self.f, 1, 2, ("volume=3dB",))
        self.assertEqual(self.veces, 2)


class TestRejilla(unittest.TestCase):
    def test_los_extremos_son_los_de_mirar_compas_a_compas(self):
        azar = random.Random(3)
        for tc in (3, 4):
            for n in (tc + 1, 41, 90):
                p = [0.0]
                while len(p) < n:
                    p.append(p[-1] + azar.uniform(0.4, 0.6))
                t = {"pulsos": p, "tiempos_compas": tc}
                N = elecciones._compases(t)
                for k in range(N + 1):
                    difs = [elecciones._t(t, i + k) - elecciones._t(t, i) for i in range(N - k + 1)]
                    self.assertEqual((elecciones._min_tramo(t, k), elecciones._max_tramo(t, k)), (min(difs), max(difs)))
                self.assertEqual(elecciones._min_tramo(t, N + 1), float("inf"))


if __name__ == "__main__":
    unittest.main()
