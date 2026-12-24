"""La corrección de color: validación, fórmula, paridad con la página y con ffmpeg."""
import json, math, os, random, shutil, subprocess, sys, tempfile, unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
from montador import color, optica  # noqa: E402

NODE = shutil.which("node")
JS = os.path.join(RAIZ, "montador", "estudio_web", "color.js")
CASOS = [
    {"exposicion": 0.7}, {"exposicion": -1.5, "contraste": 40}, {"luces": -80, "sombras": 70}, {"luces": 60, "sombras": -100},
    {"temperatura": 60, "tinte": -30}, {"saturacion": -100}, {"saturacion": 50, "intensidad": -60}, {"intensidad": 100},
    {"ruedas": {"sombras": [0.5, -0.4, 0.1], "medios": [-0.3, 0.6, -0.2], "luces": [0.2, 0.2, 0.3]}},
    {"curva": [[0, 0.1], [0.3, 0.2], [0.7, 0.85], [1, 0.95]]}, {"curva": [[0.1, 0], [0.5, 0.5], [0.6, 0.5], [0.9, 1]]},
    {"curvas": {"azul": [[0, 0.15], [1, 0.9]], "rojo": [[0, 0], [0.4, 0.5], [1, 1]]}, "contraste": 20},
    {"tonos": {"tono": [[0.1, 0.5], [0.6, -1]], "saturacion": [[0.3, 0], [0.6, 0.8], [0.9, 0]], "luz": [[0.55, -0.6]]}, "exposicion": 0.2},
    {"colores": [{"tono": 213, "giro": -40, "saturacion": 60, "luz": -50}, {"tono": 5, "ancho": 12, "sat_min": 20, "luz_min": 20, "luz_max": 70, "saturacion": -70}]},
    {"colores": [{"tono": 350, "resto": 100}, {"tono": 120, "resto": 60, "luz": 30}], "look": "cine"},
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

    def test_un_solo_color(self):
        cielo, hierba, gris = (0.35, 0.55, 0.85), (0.35, 0.55, 0.2), (0.5, 0.5, 0.5)
        croma = lambda p: max(p) - min(p)
        luma = lambda p: color.LR * p[0] + color.LG * p[1] + color.LB * p[2]
        f = color.funcion({"colores": [{"tono": 213, "saturacion": 50}]})
        self.assertAlmostEqual(croma(f(*cielo)), 1.5 * croma(cielo), delta=0.03)
        self.assertAlmostEqual(luma(f(*cielo)), luma(cielo), delta=0.005)
        for p in (hierba, gris):                                              # lo demás ni se entera
            for a, b in zip(p, f(*p)):
                self.assertAlmostEqual(a, b, places=6)
        r = color.funcion({"colores": [{"tono": 213, "giro": 120}]})(*cielo)    # el azul pasa a rojo rosado sin cambiar de luz
        self.assertAlmostEqual(color.tono_de(*r)[0] * 360, (color.tono_de(*cielo)[0] * 360 + 120) % 360, delta=1)
        self.assertAlmostEqual(luma(r), luma(cielo), delta=0.005)
        solo = color.funcion({"colores": [{"tono": 213, "resto": 100}]})       # solo queda ese color
        self.assertAlmostEqual(croma(solo(*hierba)), 0, places=6)
        self.assertAlmostEqual(croma(solo(*cielo)), croma(cielo), delta=0.01)
        oscuro = color.funcion({"colores": [{"tono": 213, "luz": -100, "luz_max": 40}]})      # el cielo claro queda fuera
        self.assertAlmostEqual(oscuro(*cielo)[2], cielo[2], places=6)
        self.assertLess(oscuro(0.1, 0.18, 0.4)[2], 0.25)

    def test_curvas_por_tonos_dan_la_vuelta(self):
        f = color.funcion({"tonos": {"saturacion": [[0.05, 1], [0.5, -1]]}})
        antes = None
        for i in range(721):                                                  # sin escalón al pasar por el rojo
            r = f(*(0.4 + 0.3 * x for x in color._del_tono(i / 720)))
            s = max(r) - min(r)
            if antes is not None:
                self.assertLess(abs(s - antes), 0.02, i)
            antes = s
        g = color.funcion({"tonos": {"luz": [[0.3, -1]]}})                     # un solo punto: igual para todos, y nada para los grises
        self.assertAlmostEqual(g(0.8, 0.2, 0.2)[0], 0.4, places=6)
        self.assertAlmostEqual(g(0.5, 0.5, 0.5)[0], 0.5, places=9)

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
        for c in CASOS + [{}, {"nitidez": 40, "ruido": 10, "vineta": 100, "grano": 5}, {"lut": "Teal & Orange", "lut_pct": 40}]:
            self.assertIsNone(color.invalido(c), c)

    def test_invalidos(self):
        for c in ([], None, {"brillo": 1}, {"exposicion": 3}, {"exposicion": True}, {"contraste": float("nan")}, {"nitidez": -1},
                  {"ruedas": {"grises": [0, 0, 0]}}, {"ruedas": {"luces": [0, 0]}}, {"ruedas": {"luces": [0, 0, 2]}},
                  {"curva": [[0, 0]]}, {"curva": [[0.5, 0], [0.5, 1]]}, {"curva": [[0, 0], [1, 1.2]]}, {"look": "sepia"},
                  {"curvas": {"cian": [[0, 0], [1, 1]]}}, {"curvas": {"rojo": [[0, 0]]}}, {"curvas": []}, {"vineta": -1}, {"grano": 101},
                  {"tonos": {"brillo": [[0, 1]]}}, {"tonos": {"luz": []}}, {"tonos": {"luz": [[1, 0.5]]}}, {"tonos": {"luz": [[0.2, 1.5]]}},
                  {"tonos": {"luz": [[0.5, 0], [0.2, 0]]}}, {"tonos": {"luz": [[0, 0], [0.995, 0]]}}, {"tonos": []}, {"parpadeo": 101},
                  {"colores": {}}, {"colores": [{"giro": 10}]}, {"colores": [{"tono": 400}]}, {"colores": [{"tono": 10, "nada": 1}]},
                  {"colores": [{"tono": 10, "luz_min": 60, "luz_max": 40}]}, {"colores": [{"tono": 10}] * 4}, {"colores": [10]},
                  {"lut": ""}, {"lut": "../x"}, {"lut": "a/b"}, {"lut": ".oculta"}, {"lut": 3}, {"lut": "x", "lut_pct": 101}, {"lut_ruta": "/etc/passwd"},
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
        b = {"curvas": {"rojo": [[0, 0.1], [1, 1]], "azul": [[0, 0.2], [1, 1]]}, "lut": "x", "lut_pct": 30}
        self.assertEqual(color.fundir(b, {"curvas": {"rojo": None}, "lut": None}), {"curvas": {"azul": [[0, 0.2], [1, 1]]}})
        self.assertEqual(color.fundir(b, {"curvas": {"rojo": [[0, 0], [1, 1]], "azul": None}, "lut_pct": 0}), {})


def cubo(n, f, cabeza=""):
    e = [i / (n - 1) for i in range(n)]
    return cabeza + f"LUT_3D_SIZE {n}\n" + "".join("%.6f %.6f %.6f\n" % tuple(f(r, g, b)) for b in e for g in e for r in e)


class Lut(unittest.TestCase):
    def valor(self, texto, p):
        return color._en_tabla(color.TAMANO_LUT, color.interpretar_lut(texto), *p)

    def test_identidad_de_cualquier_tamano(self):
        for n in (2, 17, 33, 40):
            t = cubo(n, lambda *p: p, '# hecha a mano\nTITLE "Mi LUT"\n')
            for p in muestras(20):
                for a, b in zip(self.valor(t, p), p):
                    self.assertAlmostEqual(a, b, places=4)

    def test_canales_en_su_sitio_dominio_y_1d(self):
        giro = cubo(5, lambda r, g, b: (g, b, r))
        for a, b in zip(self.valor(giro, (0.2, 0.5, 0.9)), (0.5, 0.9, 0.2)):
            self.assertAlmostEqual(a, b, places=4)
        medio = cubo(3, lambda *p: p, "DOMAIN_MIN 0 0 0\nDOMAIN_MAX 2 2 2\n")
        self.assertAlmostEqual(self.valor(medio, (0.8, 0.8, 0.8))[0], 0.4, places=4)
        uno = "LUT_1D_SIZE 3\n0 0 1\n0.25 0.5 0.5\n1 1 0\n"
        for a, b in zip(self.valor(uno, (0.5, 0.25, 1.0)), (0.25, 0.25, 0.0)):
            self.assertAlmostEqual(a, b, places=2)

    def test_lo_que_no_es_una_lut(self):
        for t in ("", "hola", "0 0 0\n1 1 1\n", "LUT_3D_SIZE 2\n0 0 0\n", "LUT_3D_SIZE 200\n", "LUT_3D_SIZE x\n", "LUT_3D_SIZE 2\n" + "nan 0 0\n" * 8,
                  cubo(2, lambda *p: p, "DOMAIN_MIN 1 1 1\n"), "LUT_3D_SIZE 2\n" + "1 2\n" * 8):
            with self.assertRaises(ValueError, msg=t[:30]):
                color.interpretar_lut(t)

    def test_guardar_en_el_proyecto(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = cubo(2, lambda *p: p), cubo(2, lambda r, g, b: (b, g, r))
            self.assertEqual(color.luts(d), [])
            self.assertEqual(color.anadir_lut(d, "Cálida.CUBE", a), "Cálida")
            self.assertEqual(color.anadir_lut(d, "Cálida.cube", a), "Cálida")           # la misma: no se repite
            self.assertEqual(color.anadir_lut(d, "Cálida.cube", b), "Cálida 2")         # otra: la primera no se pisa
            fuera = color.anadir_lut(d, "../../fuera.cube", b)
            self.assertIn(fuera, color.luts(d))
            self.assertEqual(sorted(os.listdir(d)), ["luts"])
            self.assertTrue(all(os.path.dirname(color.ruta_lut(d, n)) == os.path.join(d, "luts") for n in color.luts(d)))
            with self.assertRaises(ValueError):
                color.anadir_lut(d, "mala.cube", "nada")
            for n in ("no está", "../luts/Cálida", None):
                with self.assertRaises(ValueError):
                    color.ruta_lut(d, n)
            f = color.funcion(color.con_lut(d, {"lut": "Cálida 2", "lut_pct": 50}))
            for x, y in zip(f(0.2, 0.5, 0.8), (0.5, 0.5, 0.5)):
                self.assertAlmostEqual(x, y, places=4)
            with self.assertRaises(ValueError):
                color.funcion({"lut": "Cálida"})                                          # sin saber dónde está, no se aplica a medias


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
        self.assertEqual({k: tuple(v) for k, v in c["COLOR_CAMPOS"].items()}, color.COLOR_CAMPOS)
        self.assertEqual((tuple(c["CURVAS_TONO"]), c["GIRO_CURVA"], c["MAX_COLORES"], tuple(c["COLOR_EFECTOS"])),
                         (color.CURVAS_TONO, color.GIRO_CURVA, color.MAX_COLORES, color.COLOR_EFECTOS))
        self.assertEqual((tuple(c["RUEDAS"]), c["MAX_PUNTOS"], c["TAMANO_LUT"], c["PIVOTE"], c["LOOK_PCT_DEFECTO"]),
                         (color.RUEDAS, color.MAX_PUNTOS, color.TAMANO_LUT, color.PIVOTE, color.LOOK_PCT_DEFECTO))

    def test_misma_formula(self):
        ps = muestras()
        js = self.js("D.casos.map(c => { const f = funcionColor(c); return D.ps.map(p => f(...p)); })", {"casos": CASOS, "ps": ps})
        self.assertEqual({k: self.js("[COLOR.CANALES, COLOR.FUERA_DE_LUT]")[i] for i, k in enumerate("ab")},
                         {"a": list(color.CANALES), "b": list(color.FUERA_DE_LUT)})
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

    def test_misma_lut(self):
        t = color.interpretar_lut(cubo(4, lambda r, g, b: (r * r, (g + b) / 2, 1 - b)))
        ps = muestras(50)
        js = self.js("(COLOR.LUTS.x = D.t, D.ps.map(p => funcionColor({ lut: 'x', lut_pct: 70, contraste: 10 })(...p)))", {"t": t, "ps": ps})
        with tempfile.TemporaryDirectory() as d:
            color.anadir_lut(d, "x", cubo(4, lambda r, g, b: (r * r, (g + b) / 2, 1 - b)))
            f = color.funcion(color.con_lut(d, {"lut": "x", "lut_pct": 70, "contraste": 10}))
            for p, q in zip(ps, js):
                for a, b in zip(f(*p), q):
                    self.assertAlmostEqual(a, b, places=6)

    def test_limpiar_como_el_motor(self):
        casos = CASOS + [{"curvas": {"rojo": [[0, 0], [1, 1]], "azul": [[0, 0.1], [1, 1]]}, "lut": "x", "lut_pct": 100, "vineta": 0, "grano": 3}, {"lut": "x", "lut_pct": 0},
                         {"tonos": {"luz": [[0.2, 0], [0.4, 0]], "tono": [[0, 0.1]]}, "colores": [{"tono": 10, "ancho": 40}, {"tono": 20, "luz": 5}]},
                         {"exposicion": 0, "look": "cine", "look_pct": 0, "curva": [[0, 0], [1, 1]], "ruedas": {"luces": [0, 0, 0]}}]
        self.assertEqual(self.js("D.map(limpiarColor)", casos), json.loads(json.dumps([color.limpio(c) for c in casos])))

    def test_enderezar_y_vineta_como_ffmpeg(self):
        """Lo que la página enseña en pausa es lo que hacen los filtros, también con las bandas negras de un 4:3."""
        W, H, w, h = 192, 108, 144, 108
        fuente = f"testsrc2=s={w}x{h}:r=25:d=0.04,gblur=sigma=2,format=rgb24"
        ff = lambda vf, pix="rgba": subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", fuente + (("," + vf) if vf else "") +
                                                    f",pad={W}:{H}:(ow-iw)/2:0:color=black,format={pix}", "-frames:v", "1", "-f", "rawvideo", "-"],
                                                   capture_output=True, check=True).stdout
        px = list(ff(""))
        m = self.js("marcoImagen(192, 108, 4 / 3)")
        self.assertEqual((m["x"], m["y"], m["w"], m["h"]), (24, 0, 144, 108))
        self.assertAlmostEqual(m["esquina"], math.hypot(4, 3) / math.hypot(4, 2.25), places=6)
        self.assertEqual(self.js("[marcoImagen(768, 432, 1080 / 1920), marcoImagen(768, 432, 1.777), marcoImagen(768, 432, null)]"),
                         [{"x": 263, "y": 0, "w": 242, "h": 432, "esquina": 1}] + [{"x": 0, "y": 0, "w": 768, "h": 432, "esquina": 1}] * 2)
        lente = optica.filtros_lente({"lente": 80})[0]
        vin = color._vineta({"vineta": 60}, m["esquina"])
        for vf, js in ((lente, "Array.from(enderezar(Uint8ClampedArray.from(D), 192, marcoImagen(192, 108, 4 / 3), 80))"),
                       (vin, "(() => { const p = Uint8ClampedArray.from(D); oscurecerBordes(p, 192, marcoImagen(192, 108, 4 / 3), 60); return Array.from(p); })()")):
            a, b = ff(vf), self.js(js, px)
            dif = [abs(x - y) for x, y in zip(a, b)]
            self.assertLess(sum(dif) / len(dif), 1.2, vf)
            self.assertEqual(b[:4 * 24], px[:4 * 24])                    # las bandas no se tocan

    def test_scopes(self):
        r = self.js("[contarScope('histograma', D, 2, 256, 1), contarScope('onda', D, 2, 2, 4), contarScope('vector', D, 2, 9, 9)]"
                    ".map(s => ({ r: Array.from(s.r), g: Array.from(s.g), b: Array.from(s.b) }))",
                    [255, 0, 0, 255, 128, 128, 128, 255])
        self.assertEqual((r[0]["r"][255], r[0]["r"][128], r[0]["g"][0]), (1, 1, 1))
        self.assertEqual(sum(r[1]["r"]), 2)
        self.assertGreater(r[2]["r"][4 * 9 + 4], 0)              # el gris, en el centro


class Ffmpeg(unittest.TestCase):
    def test_vineta(self):
        """La luz cae como dice la fórmula, y un 4:3 que se verá recortado queda igual que ya recortado."""
        def linea(w, h, esquina, y):
            r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=0xb4b4b4:s={w}x{h}:d=0.04:r=25,format=gbrp", "-vf",
                                ",".join(["scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", *color.filtros({"vineta": 70}, h, esquina),
                                          "scale=in_color_matrix=bt709:in_range=tv,format=gray"]), "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr.decode())
            return r.stdout[y * w:(y + 1) * w]
        a, ang = linea(576, 324, 1.0, 0), color.angulo_vineta(70)
        self.assertAlmostEqual(a[1], 180 * math.cos(ang) ** 4, delta=4)
        self.assertAlmostEqual(linea(576, 324, 1.0, 162)[288], 180, delta=2)
        b = linea(576, 432, math.hypot(576, 432) / math.hypot(576, 324), 54)
        for x in range(2, 574, 30):
            self.assertAlmostEqual(a[x], b[x], delta=4)

    def test_grano(self):
        """El grano se nota, no cambia la luz media y se ve igual de grueso (el mismo ruido a 540) en 4K."""
        def medir(w, h):
            r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=gray:s={w}x{h}:d=0.08:r=25,format=yuv420p", "-vf",
                                ",".join([*color.filtros({"grano": 60}, h), "scale=960:540:flags=area,format=gray"]), "-frames:v", "2", "-f", "rawvideo", "-"], capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr.decode())
            x, y = r.stdout[:518400:7], r.stdout[518400::7]
            m = sum(x) / len(x)
            self.assertNotEqual(x, y)                                                      # se mueve de un fotograma a otro
            return m, math.sqrt(sum((v - m) ** 2 for v in x) / len(x))
        (m1, s1), (m2, s2) = medir(960, 540), medir(3840, 2160)
        self.assertAlmostEqual(m1, m2, delta=1)
        self.assertGreater(s1, 3)
        self.assertGreater(s2, s1 * 0.6)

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
