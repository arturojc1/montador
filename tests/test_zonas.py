"""Las zonas del color (máscaras): que se validan y limpian, que la página enseña lo mismo que sale en el vídeo, y su panel."""
import json
import math
import os
import random
import subprocess
import unittest

from montador import color, corregidos, edicion
from montador.__main__ import _una_zona
from tests.test_color import JS, NODE

ZONAS = [{"forma": "circulo", "x": 30, "y": 40, "ancho": 50, "alto": 70, "giro": 25, "exposicion": 1.2},
         {"forma": "rectangulo", "x": 60, "y": 55, "ancho": 40, "alto": 50, "giro": -30, "borde": 20, "saturacion": -100},
         {"forma": "degradado", "y": 30, "alto": 45, "giro": 10, "exposicion": -1.5, "temperatura": 40},
         {"forma": "circulo", "invertir": True, "borde": 80, "exposicion": -1},
         {"forma": "rectangulo", "borde": 0, "ancho": 50, "alto": 50, "contraste": 60}]


def ff(px, w, h, vf, pix="rgb24"):
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", pix, "-s", f"{w}x{h}", "-i", "-", "-vf", vf + ",format=rgb24",
                        "-frames:v", "1", "-f", "rawvideo", "-"], input=px, capture_output=True)
    assert r.returncode == 0, r.stderr.decode()
    return r.stdout


def js(codigo, datos):
    guion = ("const vm=require('vm'),fs=require('fs');const c=vm.createContext({console,Math,Float32Array,Uint32Array,Uint8ClampedArray});"
             "vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);c.D=JSON.parse(fs.readFileSync(0,'utf8'));"
             "console.log(JSON.stringify(vm.runInContext(" + json.dumps(codigo) + ",c)))")
    r = subprocess.run([NODE, "-e", guion, JS], input=json.dumps(datos), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


class Datos(unittest.TestCase):
    def test_invalidas(self):
        for v in ({}, [1], [{"forma": "estrella"}], [{}], [{"forma": "circulo", "nitidez": 3}], [{"forma": "circulo", "x": 500}],
                  [{"forma": "circulo", "exposicion": "1"}], [{"forma": "circulo", "invertir": 1}], [{"forma": "circulo", "exposicion": 1}] * 4,
                  [{"forma": "circulo", "ancho": 0}], [{"forma": "circulo", "x": float("nan")}]):
            self.assertIsNotNone(color.invalido({"zonas": v}), v)
        self.assertIsNone(color.invalido({"zonas": ZONAS[:3]}))

    def test_limpio(self):
        """Lo que vale lo de partida no se guarda, y una zona que no cambia nada tampoco."""
        self.assertEqual(color.limpio({"zonas": [{"forma": "circulo", "x": 50, "ancho": 40, "invertir": False, "exposicion": 1}]}),
                         {"zonas": [{"forma": "circulo", "exposicion": 1}]})
        self.assertEqual(color.limpio({"zonas": [{"forma": "circulo", "x": 10}]}), {})
        self.assertEqual(color.fundir({"zonas": ZONAS[:1], "contraste": 5}, {"zonas": None}), {"contraste": 5})
        self.assertEqual(color.solo_lut({"zonas": ZONAS[:1]}), {})

    def test_linea_de_ordenes(self):
        self.assertEqual(_una_zona("degradado", "y=30", "invertir", "exposicion=-1"), {"forma": "degradado", "y": 30.0, "invertir": True, "exposicion": -1.0})
        with self.assertRaises(edicion.ErrorEdicion):
            _una_zona("estrella")


class EnElVideo(unittest.TestCase):
    W, H = 192, 108

    def gris(self, zona, w=W, h=H, visto=(1.0, 1.0)):
        s = ff(bytes([110]) * (w * h * 3), w, h, "format=gbrp," + color._zona(zona, visto, "gbrp"))
        return lambda x, y: s[(int(y * h) * w + int(x * w)) * 3]

    def test_cada_forma_donde_se_dice(self):
        p = self.gris({"forma": "circulo", "x": 25, "y": 50, "ancho": 30, "alto": 40, "exposicion": 1.5})
        self.assertGreater(p(0.25, 0.5), 150)
        for fuera in ((0.42, 0.5), (0.25, 0.72), (0.75, 0.5), (0.36, 0.66)):
            self.assertAlmostEqual(p(*fuera), 110, delta=1)
        p = self.gris({"forma": "rectangulo", "x": 25, "y": 50, "ancho": 30, "alto": 40, "borde": 0, "exposicion": 1.5})
        self.assertGreater(p(0.38, 0.68), 150)                              # la esquina, que en la elipse queda fuera
        self.assertAlmostEqual(p(0.42, 0.5), 110, delta=1)
        p = self.gris({"forma": "degradado", "y": 50, "alto": 40, "exposicion": 1.5})
        self.assertGreater(p(0.1, 0.25), 150)
        self.assertAlmostEqual(p(0.9, 0.75), 110, delta=1)
        self.assertTrue(115 < p(0.5, 0.5) < 175)
        p = self.gris({"forma": "degradado", "y": 50, "alto": 40, "giro": 90, "exposicion": 1.5})      # girado: entra la derecha
        self.assertGreater(p(0.95, 0.9), 150)
        self.assertAlmostEqual(p(0.05, 0.1), 110, delta=1)
        p = self.gris({"forma": "circulo", "invertir": True, "exposicion": 1.5})
        self.assertAlmostEqual(p(0.5, 0.5), 110, delta=1)
        self.assertGreater(p(0.05, 0.5), 150)

    def test_un_4_3_recortado(self):
        """La zona se coloca en lo que se ve: en un 4:3 entero, la parte que sobra por arriba y por abajo no cuenta."""
        z = {"forma": "rectangulo", "x": 50, "y": 10, "ancho": 40, "alto": 20, "borde": 0, "exposicion": 1.5}
        p = self.gris(z, 144, 108, (1.0, 0.75))
        self.assertGreater(p(0.5, 0.125 + 0.75 * 0.1), 150)
        self.assertAlmostEqual(p(0.5, 0.125 + 0.75 * 0.24), 110, delta=1)

    def test_no_se_queda_en_el_primer_fotograma_ni_choca_con_otras(self):
        """La máscara es de un fotograma, pero la imagen se mueve; y tres zonas seguidas con viñeta y grano pasan por el mismo sitio."""
        vf = ",".join(color.filtros({"contraste": 10, "zonas": ZONAS[:3], "vineta": 30, "grano": 20}, 108))
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=192x108:r=25:d=2,format=yuv420p", "-vf", vf + ",format=rgb24",
                            "-f", "rawvideo", "-"], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        n = 192 * 108 * 3
        self.assertEqual(len(r.stdout), 50 * n)
        self.assertNotEqual(r.stdout[:n], r.stdout[-n:])

    def test_foto(self):
        vf = ",".join(color.filtros_foto({"zonas": [{"forma": "degradado", "y": 50, "alto": 20, "saturacion": -100}]}, 108))
        s = ff(bytes([200, 60, 40]) * (192 * 108), 192, 108, vf)
        self.assertLess(max(s[:3]) - min(s[:3]), 6)
        self.assertGreater(s[-3] - s[-1], 140)


@unittest.skipUnless(NODE, "sin node")
class ParidadPagina(unittest.TestCase):
    def test_como_ffmpeg(self):
        rnd = random.Random(3)
        base = [rnd.randrange(30, 226) for _ in range(12 * 3)]
        w, h = 192, 108
        px = bytes(v for y in range(h) for x in range(w) for v in base[((y // 27) * 3 + x // 64) * 3:][:3])
        rgba = [v for i in range(0, len(px), 3) for v in (*px[i:i + 3], 255)]
        for z in ZONAS:
            a = ff(px, w, h, "format=gbrp," + color._zona(z, (1.0, 1.0), "gbrp"))
            b = js("(() => { const p = Uint8ClampedArray.from(D.px), m = marcoImagen(192, 108, null), z = D.z, t = {}; for (const k of COLOR.ZONA_AJUSTES) if (z[k]) t[k] = z[k];"
                   "aplicarZona(tablaColor(t), p, 192, m, pesosZona(z, m)); return Array.from(p); })()", {"px": rgba, "z": z})
            dif = [abs(a[i // 4 * 3 + i % 4] - b[i]) for i in range(len(b)) if i % 4 < 3]
            self.assertLessEqual(max(dif), 3, z)
            self.assertGreater(sum(x != y for x, y in zip(rgba, b)), 1000, z)          # y algo ha cambiado

    def test_con_bandas_y_4_3(self):
        """En el proxy de un 4:3, con bandas a los lados: el mismo peso que en el motor, y las bandas no se tocan."""
        z = {"forma": "circulo", "x": 30, "y": 20, "ancho": 40, "alto": 40, "exposicion": 1.5}
        pw, ph, esquina = corregidos._marco({"resolucion": "1440x1080"}, 192, 108)
        visto = corregidos._visto(pw, ph, esquina)
        self.assertEqual((pw, ph), (144, 108))
        self.assertAlmostEqual(visto[1], 0.75)
        a = ff(bytes([110]) * (144 * 108 * 3), 144, 108, "format=gbrp," + color._zona(z, visto, "gbrp"))
        b = js("(() => { const p = new Uint8ClampedArray(192 * 108 * 4).fill(110), m = marcoImagen(192, 108, 4 / 3);"
               "aplicarZona(tablaColor({ exposicion: 1.5 }), p, 192, m, pesosZona(D, m)); return Array.from(p); })()", z)
        for y in range(108):
            for x in range(144):
                self.assertAlmostEqual(a[(y * 144 + x) * 3], b[(y * 192 + x + 24) * 4], delta=3)
            self.assertEqual(b[(y * 192 + 3) * 4], 110)

    def test_constantes(self):
        c = js("COLOR", 0)
        self.assertEqual({k: tuple(v) for k, v in c["ZONA_CAMPOS"].items()}, color.ZONA_CAMPOS)
        self.assertEqual((tuple(c["ZONA_AJUSTES"]), c["MAX_ZONAS"], tuple(c["FUERA_DE_LUT"])), (color.ZONA_AJUSTES, color.MAX_ZONAS, color.FUERA_DE_LUT))
        self.assertEqual((c["DESENFOQUE"], tuple(c["PIXEL"]), {k: tuple(v) for k, v in c["ZONA_TAPAR"].items()}, tuple(c["ALREDEDOR"])), (color.DESENFOQUE, color.PIXEL, color.ZONA_TAPAR, color.ALREDEDOR))
        self.assertEqual((c["LINEAS_NEBLINA"], c["LINEAS_LUZ"], tuple(c["NEBLINA"]), c["CLARIDAD_SUAVE"], tuple(c["RESPLANDOR"]), c["RADIOS"]),
                         (color.LINEAS_NEBLINA, color.LINEAS_LUZ, color.NEBLINA, color.CLARIDAD_SUAVE, color.RESPLANDOR, color.RADIOS))


if __name__ == "__main__":
    unittest.main()
