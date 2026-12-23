"""La corrección de color: validación, fórmula, paridad con la página y con ffmpeg."""
import json, os, random, shutil, subprocess, sys, unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
from montador import color  # noqa: E402

NODE = shutil.which("node")
JS = os.path.join(RAIZ, "montador", "estudio_web", "color.js")
CASOS = [
    {"exposicion": 0.7}, {"exposicion": -1.5, "contraste": 40}, {"luces": -80, "sombras": 70}, {"luces": 60, "sombras": -100},
    {"temperatura": 60, "tinte": -30}, {"saturacion": -100}, {"saturacion": 50, "intensidad": -60}, {"intensidad": 100},
    {"ruedas": {"sombras": [0.5, -0.4, 0.1], "medios": [-0.3, 0.6, -0.2], "luces": [0.2, 0.2, 0.3]}},
    {"curva": [[0, 0.1], [0.3, 0.2], [0.7, 0.85], [1, 0.95]]}, {"curva": [[0.1, 0], [0.5, 0.5], [0.6, 0.5], [0.9, 1]]},
    *({"look": k, "look_pct": 60, "exposicion": 0.2} for k in color.LOOKS),
]


def muestras(n=200):
    rnd = random.Random(7)
    return [(0, 0, 0), (1, 1, 1), (0.5, 0.5, 0.5)] + [tuple(rnd.random() for _ in range(3)) for _ in range(n)]


class Formula(unittest.TestCase):
    def test_sin_correccion_no_cambia_nada(self):
        f = color.funcion({})
        for p in muestras():
            for a, b in zip(p, f(*p)):
                self.assertAlmostEqual(a, b, places=9)

    def test_cada_control_hace_lo_que_dice(self):
        gris = (0.5, 0.5, 0.5)
        luma = lambda p: color.LR * p[0] + color.LG * p[1] + color.LB * p[2]
        self.assertGreater(color.funcion({"exposicion": 1})(*gris)[0], 0.6)
        r, g, b = color.funcion({"temperatura": 50})(*gris)
        self.assertTrue(r > g > b)
        self.assertAlmostEqual(luma((r, g, b)), 0.5, delta=0.02)          # el tono no cambia la luz
        r, g, b = color.funcion({"tinte": 50})(*gris)
        self.assertTrue(r > g and b > g)                                    # hacia magenta
        s = color.funcion({"sombras": 80})
        self.assertGreater(s(0.1, 0.1, 0.1)[0], 0.13)
        self.assertAlmostEqual(s(0.95, 0.95, 0.95)[0], 0.95, delta=0.002)
        l = color.funcion({"luces": -80})
        self.assertLess(l(0.8, 0.8, 0.8)[0], 0.75)
        self.assertAlmostEqual(l(0.05, 0.05, 0.05)[0], 0.05, delta=0.002)
        r, g, b = color.funcion({"look": "bn"})(0.8, 0.2, 0.4)
        self.assertAlmostEqual(r, g); self.assertAlmostEqual(g, b)

    def test_siempre_monotona_en_grises_y_dentro_de_rango(self):
        for c in CASOS:
            f, antes = color.funcion(c), -1
            for i in range(101):
                p = f(i / 100, i / 100, i / 100)
                self.assertTrue(all(0 <= x <= 1 for x in p), (c, p))
                y = color.LR * p[0] + color.LG * p[1] + color.LB * p[2]
                self.assertGreaterEqual(y, antes - 1e-6, (c, i))
                antes = y


class Validacion(unittest.TestCase):
    def test_validos(self):
        for c in CASOS + [{}, {"nitidez": 40, "ruido": 10}]:
            self.assertIsNone(color.invalido(c), c)

    def test_invalidos(self):
        for c in ([], None, {"brillo": 1}, {"exposicion": 3}, {"exposicion": True}, {"contraste": float("nan")}, {"nitidez": -1},
                  {"ruedas": {"grises": [0, 0, 0]}}, {"ruedas": {"luces": [0, 0]}}, {"ruedas": {"luces": [0, 0, 2]}},
                  {"curva": [[0, 0]]}, {"curva": [[0.5, 0], [0.5, 1]]}, {"curva": [[0, 0], [1, 1.2]]}, {"look": "sepia"},
                  {"look": ["cine"]}, {"look": "cine", "look_pct": 120}):
            self.assertIsNotNone(color.invalido(c), c)

    def test_limpio_quita_lo_neutro(self):
        self.assertEqual(color.limpio({"exposicion": 0, "contraste": 10.0, "ruedas": {"luces": [0, 0, 0], "medios": [0.1, 0, 0]},
                                       "curva": [[0, 0], [0.5, 0.5], [1, 1]], "look": "cine", "look_pct": 100}),
                         {"contraste": 10, "ruedas": {"medios": [0.1, 0, 0]}, "look": "cine"})
        self.assertEqual(color.limpio({"look": "cine", "look_pct": 0}), {})
        # un tramo de la diagonal recorta los extremos: no es neutro
        self.assertEqual(color.limpio({"curva": [[0.2, 0.2], [0.8, 0.8]]}), {"curva": [[0.2, 0.2], [0.8, 0.8]]})

    def test_fundir(self):
        a = {"exposicion": 0.5, "look": "cine", "look_pct": 50, "ruedas": {"luces": [0.1, 0, 0], "medios": [0, 0.2, 0]}}
        self.assertEqual(color.fundir(a, {"exposicion": None, "look": None, "ruedas": {"luces": None}}), {"ruedas": {"medios": [0, 0.2, 0]}})
        self.assertEqual(color.fundir(None, {"contraste": 5}), {"contraste": 5})
        with self.assertRaises(ValueError):
            color.fundir(a, {"contraste": 500})


class Automatico(unittest.TestCase):
    def escena(self, mul=(1, 1, 1), n=4000):
        rnd = random.Random(3)
        res = []
        for _ in range(n):
            y = 0.1 + 0.75 * rnd.random()
            res.append(tuple(min(max((y + rnd.uniform(-0.08, 0.08)) * k, 0), 1) for k in mul))
        return res

    def test_auto_aclara_lo_oscuro_y_enfria_lo_calido(self):
        c = color.auto(color.medir(self.escena((0.5, 0.42, 0.33))))
        self.assertGreater(c["exposicion"], 0.2)
        self.assertLess(c["temperatura"], -5)
        self.assertIsNone(color.invalido(c))

    def test_igualar_acerca_las_medias(self):
        a, b = self.escena((0.75, 0.7, 0.66)), self.escena((0.85, 0.86, 0.88))
        ref, m = color.medir(b), color.medir(a)
        tras = color.medir(a, color.igualar(a, ref))
        for k in ("p50", "r", "g", "b"):
            self.assertLess(abs(tras[k] - ref[k]), abs(m[k] - ref[k]) * 0.3 + 0.01, k)

    def test_sin_imagen(self):
        self.assertIsNone(color.medir([(0, 0, 0)] * 500))


@unittest.skipUnless(NODE, "sin node")
class ParidadPagina(unittest.TestCase):
    def js(self, codigo, datos=None):
        guion = ("const vm=require('vm'),fs=require('fs');const c=vm.createContext({console,Math,Float32Array,Uint32Array,Uint8ClampedArray});"
                 "vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);const D=JSON.parse(fs.readFileSync(0,'utf8'));c.D=D;"
                 "console.log(JSON.stringify(vm.runInContext(" + json.dumps(codigo) + ",c)))")
        r = subprocess.run([NODE, "-e", guion, JS], input=json.dumps(datos), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_mismas_constantes(self):
        c = self.js("COLOR")
        self.assertEqual({k: tuple(v) for k, v in c["RANGOS"].items()}, color.RANGOS)
        self.assertEqual(c["LOOKS"], json.loads(json.dumps(color.LOOKS)))
        self.assertEqual((tuple(c["RUEDAS"]), c["MAX_PUNTOS"], c["TAMANO_LUT"], c["PIVOTE"], c["LOOK_PCT_DEFECTO"]),
                         (color.RUEDAS, color.MAX_PUNTOS, color.TAMANO_LUT, color.PIVOTE, color.LOOK_PCT_DEFECTO))

    def test_misma_formula(self):
        ps = muestras()
        js = self.js("D.casos.map(c => { const f = funcionColor(c); return D.ps.map(p => f(...p)); })", {"casos": CASOS, "ps": ps})
        for c, fila in zip(CASOS, js):
            f = color.funcion(c)
            for p, q in zip(ps, fila):
                for a, b in zip(f(*p), q):
                    self.assertAlmostEqual(a, b, places=6, msg=str((c, p)))

    def test_la_tabla_da_lo_mismo_que_la_formula(self):
        c = {"exposicion": 0.3, "contraste": 20, "temperatura": 20, "look": "cine"}
        px = [v for p in muestras() for v in (*(round(x * 255) for x in p), 255)]
        sal = self.js("Array.from(aplicarTabla(tablaColor(D.c), D.px, new Uint8ClampedArray(D.px.length)))", {"c": c, "px": px})
        f = color.funcion(c)
        for i in range(0, len(px), 4):
            for a, b in zip(f(*(x / 255 for x in px[i:i + 3])), sal[i:i + 3]):
                self.assertAlmostEqual(a * 255, b, delta=4)

    def test_limpiar_como_el_motor(self):
        casos = CASOS + [{"exposicion": 0, "look": "cine", "look_pct": 0, "curva": [[0, 0], [1, 1]], "ruedas": {"luces": [0, 0, 0]}}]
        self.assertEqual(self.js("D.map(limpiarColor)", casos), json.loads(json.dumps([color.limpio(c) for c in casos])))

    def test_scopes(self):
        r = self.js("[contarScope('histograma', D, 2, 256, 1), contarScope('onda', D, 2, 2, 4), contarScope('vector', D, 2, 9, 9)]"
                    ".map(s => ({ r: Array.from(s.r), g: Array.from(s.g), b: Array.from(s.b) }))",
                    [255, 0, 0, 255, 128, 128, 128, 255])
        self.assertEqual((r[0]["r"][255], r[0]["r"][128], r[0]["g"][0]), (1, 1, 1))
        self.assertEqual(sum(r[1]["r"]), 2)
        self.assertGreater(r[2]["r"][4 * 9 + 4], 0)              # el gris, en el centro


class Ffmpeg(unittest.TestCase):
    def test_lut_en_video_da_la_formula(self):
        """Un color liso en yuv bt709 pasa por los filtros del motor y sale como dice la fórmula."""
        c = {"exposicion": 0.4, "contraste": 15, "temperatura": 25, "look": "pelicula"}
        f = color.funcion(c)
        antes, despues = "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "scale=in_color_matrix=bt709:in_range=tv,format=rgb24"

        def pasar(hexa, filtros):
            r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=0x{hexa}:s=64x64:d=0.04:r=25,format=gbrp", "-vf",
                                ",".join([antes, *filtros, despues]), "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr.decode())
            return r.stdout[:3]
        for hexa in ("808080", "a06040", "3060a0"):
            esperado = f(*(x / 255 for x in pasar(hexa, [])))
            for a, b in zip(esperado, pasar(hexa, color.filtros(c, 540))):
                self.assertAlmostEqual(a * 255, b, delta=3, msg=hexa)

    def test_filtros(self):
        self.assertEqual(color.filtros({}, 540), [])
        self.assertEqual(color.filtros(None, 540), [])
        n = color.filtros({"nitidez": 50, "ruido": 50}, 2160)
        self.assertTrue(n[0].startswith("hqdn3d=") and n[-1].startswith("unsharp=11:11:"), n)
        self.assertEqual(color.lut({"contraste": 5}), color.lut({"contraste": 5, "nitidez": 9}))


if __name__ == "__main__":
    unittest.main()
