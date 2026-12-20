"""Registro de la compilación (motor): mensajes {"mensaje"} y memoria del grupo en los eventos de avance.

Los renders reales usan un proyecto de prueba temporal (el de test_montaje); nunca se toca Montajes ni un proyecto real.
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from montador import __main__ as cli  # noqa: E402
from montador import montaje, proyecto, render  # noqa: E402
from test_montaje import RAPIDO, TITULO, crear_proyecto  # noqa: E402


class TestMemoriaGrupo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="montador-memoria-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.grupo = os.path.join(self.tmp, "sys", "user.slice", "app.scope")
        os.makedirs(self.grupo)
        self.proc = os.path.join(self.tmp, "cgroup")
        with open(self.proc, "w") as f:
            f.write("0::/user.slice/app.scope\n")
        for pa in (mock.patch.object(render, "CGROUP_PROPIO", self.proc),
                   mock.patch.object(render, "RAIZ_CGROUP", os.path.join(self.tmp, "sys"))):
            pa.start()
            self.addCleanup(pa.stop)

    def escribir(self, nombre, texto):
        with open(os.path.join(self.grupo, nombre), "w") as f:
            f.write(texto)

    def test_usada_y_tope(self):
        self.escribir("memory.stat", "anon 1234\nfile 99\n")
        self.escribir("memory.max", "9999\n")
        self.assertEqual(render.memoria_grupo(), {"usada": 1234, "tope": 9999})

    def test_sin_tope(self):
        self.escribir("memory.stat", "file 99\nanon 1234\n")
        self.escribir("memory.max", "max\n")
        self.assertEqual(render.memoria_grupo(), {"usada": 1234, "tope": None})

    def test_ficheros_ausentes(self):
        self.assertIsNone(render.memoria_grupo())
        self.escribir("memory.stat", "anon 1\n")             # falta memory.max
        self.assertIsNone(render.memoria_grupo())

    def test_sin_cgroup_v2(self):
        with open(self.proc, "w") as f:
            f.write("12:memory:/x\n")
        self.assertIsNone(render.memoria_grupo())
        with mock.patch.object(render, "CGROUP_PROPIO", os.path.join(self.tmp, "no_existe")):
            self.assertIsNone(render.memoria_grupo())


class TestConProgreso(unittest.TestCase):
    def correr(self, tarea):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            codigo = cli._con_progreso(None, tarea)
        return codigo, [json.loads(l) for l in out.getvalue().splitlines()]

    def test_mensaje_es_linea_json_y_se_restaura(self):
        def tarea(ev):
            render.mensaje("Hola «mundo»")
            return 1
        anterior = render.MENSAJE
        codigo, lineas = self.correr(tarea)
        self.assertEqual(codigo, 0)
        self.assertEqual(lineas, [{"mensaje": "Hola «mundo»"}, {"resultado": 1}])
        self.assertIs(render.MENSAJE, anterior)

    def test_se_restaura_si_falla(self):
        def tarea(ev):
            raise RuntimeError("x")
        anterior = render.MENSAJE
        codigo, _ = self.correr(tarea)
        self.assertEqual(codigo, 1)
        self.assertIs(render.MENSAJE, anterior)

    def test_memoria_en_avance_como_mucho_cada_2_s(self):
        reloj = iter([100.0, 100.5, 101.9, 102.1, 110.0])

        def tarea(ev):
            ev({"paso": "unir"})
            for h in range(4):
                ev({"hecho_s": h, "total_s": 10})
            return None
        mem = {"usada": 5, "tope": None}
        with mock.patch.object(render, "memoria_grupo", return_value=mem), \
                mock.patch.object(cli.time, "monotonic", lambda: next(reloj)):
            _, lineas = self.correr(tarea)
        avances = [l for l in lineas if "hecho_s" in l]
        self.assertEqual(["memoria" in a for a in avances], [True, False, False, True])
        self.assertEqual(avances[0]["memoria"], mem)
        self.assertNotIn("memoria", lineas[0])               # el paso no lleva memoria

    def test_sin_memoria_disponible_no_pone_el_campo(self):
        with mock.patch.object(render, "memoria_grupo", return_value=None):
            _, lineas = self.correr(lambda ev: ev({"hecho_s": 1, "total_s": 2}))
        self.assertEqual(lineas[0], {"hecho_s": 1, "total_s": 2})


class TestMensajesDeRender(unittest.TestCase):
    def test_mensaje_sin_global_no_hace_nada(self):
        self.assertIsNone(render.MENSAJE)
        render.mensaje("x")

    def test_tandas_de_tomas_y_de_fotos(self):
        msgs = []
        def preparar(i, j):
            return ["-i", "x"], f"[{j}:v]null[v{j}]", []
        with mock.patch.object(render, "MENSAJE", msgs.append), \
                mock.patch.object(render, "_tanda_video", lambda *a, **k: ("r", a[1][a[0][0]])):
            render.video_por_tandas([10] * 5, preparar, "d", 1, 1, 540, "q")
            render.video_por_tandas([10] * 5, preparar, "d", 1, 1, 540, "q", nombre="Fotos")
        k = (5 + render.TANDA_TOMAS - 1) // render.TANDA_TOMAS
        self.assertEqual(msgs[0], f"Tomas 1–{min(5, render.TANDA_TOMAS)} de 5 (tanda 1 de {k})")
        self.assertTrue(any(m.startswith("Fotos 1–") and m.endswith(f"de {k})") for m in msgs))

    def test_tanda_final_corta_avisa_tambien_como_mensaje(self):
        msgs = []
        with mock.patch.object(render, "MENSAJE", msgs.append), contextlib.redirect_stderr(io.StringIO()):
            render.tandas([100, 3], 12, 1)
        self.assertEqual(len(msgs), 1)
        self.assertTrue(msgs[0].startswith("Aviso: la última tanda"))


class TestMensajesDeMontaje(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="montador-registro-")
        cls.montajes = os.path.join(cls.tmp, "Montajes")
        cls.parches = [mock.patch.object(proyecto, "MONTAJES", cls.montajes),
                       mock.patch.dict(render.CODIFICACION, RAPIDO),
                       mock.patch.object(montaje, "PREVIA", (960, 540, RAPIDO[540], 128)),
                       mock.patch.object(montaje, "MOVIL", (1280, 720, RAPIDO[540], 128))]
        for pa in cls.parches:
            pa.start()
        cls.fx, cls.d = crear_proyecto(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        for pa in reversed(cls.parches):
            pa.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def mensajes(self, f):
        msgs = []
        with mock.patch.object(render, "MENSAJE", msgs.append):
            f()
        return msgs

    def test_a_montar_y_reutilizar_y_final(self):
        # montar: Empieza, segmentos, tandas, unir y Terminado, en orden
        msgs = self.mensajes(lambda: montaje.montar(self.d))
        self.assertEqual(msgs[0], "Empieza: previa 540p")
        self.assertEqual(msgs[1], "Segmento 1 de 2: «Día 1» (2 tomas, 0:08)")
        self.assertIn("Tomas 1–2 de 2 (tanda 1 de 1)", msgs)
        self.assertIn("Fotos 1–2 de 2 (tanda 1 de 1)", msgs)
        self.assertIn("Segmento 2 de 2: «Fotos» (2 fotos, 0:12)", msgs)
        self.assertIn("Música y voces del segmento", msgs)
        self.assertIn("Midiendo el pico de sonido", msgs)
        self.assertIn("Uniendo 2 segmentos sin recodificar", msgs)
        self.assertRegex(msgs[-1], r"^Terminado en (\d+ min )?\d+ s · «Viaje 'Día 1' v\d+ \(baja\)\.mp4», [\d,]+ MB$")
        orden = [msgs.index(m) for m in (msgs[0], msgs[1], "Tomas 1–2 de 2 (tanda 1 de 1)", msgs[-1])]
        self.assertEqual(orden, sorted(orden))
        # otra vez: todo reutilizado
        msgs = self.mensajes(lambda: montaje.montar(self.d))
        self.assertIn("Segmento «Día 1»: ya estaba hecho, se reutiliza", msgs)
        self.assertIn("Segmento «Fotos»: ya estaba hecho, se reutiliza", msgs)
        self.assertFalse([m for m in msgs if m.startswith("Segmento ") and " de 2" in m])
        self.assertNotIn("Midiendo el pico de sonido", msgs)
        # final 1080p de un segmento, sin extras
        msgs = self.mensajes(lambda: montaje.final(
            self.d, confirmado=True, salida_dir=self.montajes, validar_mlt=False, extras=[],
            alcance={"tipo": "segmento", "id": "dia1"}))
        self.assertEqual(msgs[0], "Empieza: exportación 1080p · segmento «Día 1»")
        self.assertRegex(msgs[-1], r"^Terminado en .* · «.*Día 1.*\.mp4», .*MB$")

    def test_empieza_de_final(self):
        f = montaje._texto_empieza
        self.assertEqual(f("4k", {"tipo": "todo"}, [], {}), "Empieza: exportación 4K · todo el montaje")
        self.assertEqual(f("1080", {"tipo": "tramo", "desde": 65, "hasta": 130.4}, ["miniaturas", "mlt"], {}),
                         "Empieza: exportación 1080p · tramo de 1:05 a 2:10 · extras: miniaturas, mlt")
        self.assertEqual(f("4k", {"tipo": "segmento", "id": "d"}, ["previa"], {"d": "Día 2"}),
                         "Empieza: exportación 4K · segmento «Día 2» · extras: previa")

    def test_formatos(self):
        self.assertEqual(render.mmss(752.4), "12:32")
        self.assertEqual(render.mmss(8), "0:08")
        self.assertEqual(montaje._duracion_texto(750), "12 min 30 s")
        self.assertEqual(montaje._duracion_texto(45.4), "45 s")
        self.assertEqual(montaje._tamano_texto(1.2e9), "1,2 GB")
        self.assertEqual(montaje._tamano_texto(850e6), "850 MB")


if __name__ == "__main__":
    unittest.main()
