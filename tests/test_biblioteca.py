"""La biblioteca compartida: LUT y aspectos de color que valen para todos los proyectos."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from montador import api, biblioteca, catalogo, color, revelado

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cubo(f):
    return "LUT_3D_SIZE 2\n" + "".join("%.4f %.4f %.4f\n" % f(r, g, b) for b in (0, 1) for g in (0, 1) for r in (0, 1))


A, B = cubo(lambda r, g, b: (r, g, b)), cubo(lambda r, g, b: (r, g * .8, b * .5))


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d1, self.d2, self.b = (os.path.join(t.name, x) for x in ("uno", "dos", "biblioteca"))
        os.makedirs(self.d1), os.makedirs(self.d2)
        p = mock.patch.dict(os.environ, {"MONTADOR_BIBLIOTECA": self.b})
        p.start()
        self.addCleanup(p.stop)


class Luts(Base):
    def test_la_de_un_proyecto_vale_en_otro(self):
        self.assertEqual(color.anadir_lut(self.d1, "DJI D-Log M.cube", B), "DJI D-Log M")
        self.assertEqual(color.luts(self.d2), ["DJI D-Log M"])
        self.assertEqual(color.leer_lut(color.ruta_lut(self.d2, "DJI D-Log M")), color.interpretar_lut(B))
        self.assertEqual(os.listdir(self.d2), [])                                 # mirarla no la trae
        suya = color.traer_lut(self.d2, "DJI D-Log M")
        self.assertEqual(suya, os.path.join(self.d2, "luts", "DJI D-Log M.cube"))
        self.assertEqual(color.ruta_lut(self.d2, "DJI D-Log M"), suya)
        os.unlink(os.path.join(self.b, "luts", "DJI D-Log M.cube"))               # el proyecto no depende de la biblioteca
        color.leer_lut(color.ruta_lut(self.d2, "DJI D-Log M"))

    def test_otra_con_el_mismo_nombre_no_pisa_a_ninguna(self):
        color.anadir_lut(self.d1, "x.cube", A)
        self.assertEqual(color.anadir_lut(self.d2, "x.cube", B), "x 2")
        self.assertEqual(color.leer_lut(color.ruta_lut(self.d1, "x")), color.interpretar_lut(A))
        self.assertEqual(color.leer_lut(color.ruta_lut(self.d1, "x 2")), color.interpretar_lut(B))

    def test_sin_biblioteca_se_trabaja_igual(self):
        with open(self.b, "w"):
            pass                                                                    # un fichero donde iría la carpeta
        self.assertEqual(color.anadir_lut(self.d1, "x.cube", A), "x")
        self.assertEqual((color.luts(self.d1), color.luts(self.d2)), (["x"], []))

    def test_para_todos_por_la_consola(self):
        f = os.path.join(self.d1, "Dron.cube")
        with open(f, "w") as x:
            x.write(B)
        r = subprocess.run([sys.executable, "-m", "montador", "lut", "--para-todos", f, "--json"], cwd=RAIZ, capture_output=True, text=True)
        self.assertEqual((r.returncode, json.loads(r.stdout)), (0, {"nuevas": ["Dron"]}), r.stderr)
        self.assertEqual(color.luts(self.d2), ["Dron"])


class Aspectos(Base):
    C = {"contraste": 20, "ruedas": {"luces": {"x": .1, "y": 0, "n": 0}}}

    def test_guardar_usar_y_quitar(self):
        llamar = api.Api(self.d1).llamar
        self.assertEqual(llamar("aspectos", {}), (200, {"aspectos": {}}))
        c = color.limpio({"contraste": 20, "saturacion": -10})
        self.assertEqual(llamar("aspecto_guardar", {"nombre": " Ocaso ", "color": c}), (200, {"aspectos": {"Ocaso": c}}))
        self.assertEqual(llamar("aspecto_guardar", {"nombre": "Ocaso", "color": {"contraste": 5}})[0], 409)
        self.assertEqual(biblioteca.aspectos()["Ocaso"], c)
        self.assertEqual(llamar("aspecto_guardar", {"nombre": "Ocaso", "color": {"contraste": 5}, "sustituir": True})[1]["aspectos"], {"Ocaso": {"contraste": 5}})
        for malo in ({"nombre": "", "color": c}, {"nombre": "a/b", "color": c}, {"nombre": "x", "color": {}}, {"nombre": "x", "color": {"nada": 1}}, {"nombre": "x"}, {}):
            self.assertEqual(llamar("aspecto_guardar", malo)[0], 400, malo)
        self.assertEqual(llamar("aspecto_quitar", {"nombre": "Ocaso"}), (200, {"aspectos": {}}))
        self.assertEqual(llamar("aspecto_quitar", {"nombre": "Ocaso"})[0], 400)

    def test_lleva_su_lut_y_no_lo_que_es_de_ese_clip(self):
        os.makedirs(os.path.join(self.d1, "luts"))
        with open(os.path.join(self.d1, "luts", "cine.cube"), "w") as f:            # de antes de que hubiera biblioteca
            f.write(B)
        z = {"forma": "circulo", "x": 50, "y": 50, "ancho": 20, "alto": 20, "exposicion": 1}
        biblioteca.guardar_aspecto(self.d1, "mío", {"lut": "cine", "zonas": [{**z, "sigue": [[1, 50, 50], [2, 60, 50]]}]})
        a = biblioteca.aspectos()["mío"]
        self.assertNotIn("sigue", a["zonas"][0])
        self.assertEqual(a["lut"], "cine")
        self.assertEqual(color.luts(self.d2), ["cine"])

    def test_completa_sustituye_todo(self):
        antes = {"exposicion": 1, "curvas": {"rojo": [[0, .1], [1, 1]]}, "look": "calido", "look_pct": 30, "contraste": 3}
        self.assertEqual(color.fundir(antes, color.completa({"contraste": 20})), {"contraste": 20})

    def test_un_fichero_estropeado_no_impide_trabajar_ni_se_pisa(self):
        os.makedirs(self.b)
        ruta = os.path.join(self.b, "aspectos.json")
        with open(ruta, "w") as f:
            f.write("{roto")
        self.assertEqual(biblioteca.aspectos(), {})
        with self.assertRaises(ValueError):
            biblioteca.guardar_aspecto(self.d1, "x", {"contraste": 5})
        with open(ruta) as f:
            self.assertEqual(f.read(), "{roto")


class Dron(unittest.TestCase):
    LUTS = ["Cálida", "DJI Air 3S D-Log M to Rec.709", "DJI Mini 5 Pro D-Log M to Rec.709 LUT"]

    def test_propone_la_de_su_modelo(self):
        e = {"camara": "DJI Mini5 Pro", "problemas": [catalogo.DIEZ_BITS]}
        self.assertEqual(revelado.sugerido(e, self.LUTS), "lut:DJI Mini 5 Pro D-Log M to Rec.709 LUT")
        self.assertEqual(revelado.sugerido({**e, "camara": "DJI"}, self.LUTS), "lut:DJI Air 3S D-Log M to Rec.709")
        self.assertIsNone(revelado.sugerido(e, ["Cálida"]))
        self.assertIsNone(revelado.sugerido({**e, "camara": "GoPro"}, self.LUTS))
        self.assertIsNone(revelado.sugerido({**e, "problemas": []}, self.LUTS))      # de 8 bits, o ya revelado


if __name__ == "__main__":
    unittest.main()
