"""claude_panel.js en node: Markdown seguro, resumen de cambios por fragmento, estado en vivo y peticiones rápidas.

Se salta si no hay node.
"""
import json, os, shutil, subprocess, unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(RAIZ, "montador", "estudio_web", "claude_panel.js")
NODE = shutil.which("node")

ARNES = r"""
const fs = require("fs"), vm = require("vm");
const ctx = vm.createContext({ console, JSON, Math, Number, String, Object, Array, Map, Set });
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 2], "utf8"), ctx);
const casos = JSON.parse(process.argv[process.argv.length - 1]);
console.log(JSON.stringify(casos.map(c => vm.runInContext(c, ctx))));
"""


def evaluar(*expresiones):
    r = subprocess.run([NODE, "-e", ARNES, "--", JS, json.dumps(expresiones)], capture_output=True, text=True,
                       timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


def cambio(ref_antes, ref, **campos):
    return {"ref_antes": ref_antes, "ref": ref, "campos": {k: {"antes": a, "despues": d} for k, (a, d) in campos.items()}}


def accion(orden, tipo, cambios=(), **otros):
    return {"orden": orden, "resultado": "", "datos": {"tipo": tipo, "ok": True, "cambios": list(cambios), **otros}}


def resumen(acciones, fichas=()):
    return evaluar(f"resumenCambios({json.dumps(acciones)}, {json.dumps(list(fichas))})")[0]


@unittest.skipUnless(NODE, "no hay node")
class TestMarkdown(unittest.TestCase):
    def test_escapa_html(self):
        h, = evaluar('mdAHtml("<script>alert(1)</script> **a** <img src=x onerror=y> a & b")')
        self.assertNotIn("<script", h)
        self.assertNotIn("<img", h)
        self.assertIn("&lt;script&gt;", h)
        self.assertIn("<strong>a</strong>", h)
        self.assertIn("a &amp; b", h)

    def test_en_linea(self):
        h, = evaluar('mdAHtml("El **2** dura *3 s* y `montador linea` _ya_.")')
        self.assertEqual(h, "<p>El <strong>2</strong> dura <em>3 s</em> y <code>montador linea</code> <em>ya</em>.</p>")

    def test_sin_cerrar_se_queda_literal(self):
        h, = evaluar('mdAHtml("2 * 3 = 6 y **sin cerrar")')
        self.assertEqual(h, "<p>2 * 3 = 6 y **sin cerrar</p>")

    def test_listas_parrafos_y_saltos(self):
        h, = evaluar(r'mdAHtml("Hecho:\n- uno\n- **dos**\n\n1. a\n2. b\n\nlínea\nseguida")')
        self.assertEqual(h, "<p>Hecho:</p><ul><li>uno</li><li><strong>dos</strong></li></ul>"
                            "<ol><li>a</li><li>b</li></ol><p>línea<br>seguida</p>")

    def test_encabezado_y_tabla(self):
        h, = evaluar(r'mdAHtml("## Día 1\n| Trozo | Dura |\n|---|---|\n| 2 | **3 s** |\n| 5 | 4 s |")')
        self.assertEqual(h, "<h4>Día 1</h4><table><thead><tr><th>Trozo</th><th>Dura</th></tr></thead><tbody>"
                            "<tr><td>2</td><td><strong>3 s</strong></td></tr><tr><td>5</td><td>4 s</td></tr></tbody></table>")

    def test_vacio(self):
        self.assertEqual(evaluar('mdAHtml("")', "mdAHtml(null)"), ["", ""])


@unittest.skipUnless(NODE, "no hay node")
class TestFormatos(unittest.TestCase):
    def test_nombre_corto(self):
        self.assertEqual(evaluar('nombreCorto("dia1/sub/GX011193.MP4@11.9")', 'nombreCorto("fotos/IMG_1.jpg")',
                                 'nombreCorto("dia1")'), ["GX011193", "IMG_1", "dia1"])

    def test_tiempo_y_numero(self):
        self.assertEqual(evaluar("tiempoComa(18.5)", "tiempoComa(65)", "numeroComa(-8, 0)", "numeroComa(3.25)"),
                         ["0:18,5", "1:05,0", "−8", "3,3"])


@unittest.skipUnless(NODE, "no hay node")
class TestResumen(unittest.TestCase):
    R = "dia1/GX011193.MP4@11.9"

    def test_ajustar_con_numero_de_la_ficha(self):
        r = resumen([accion("montador trozo ajustar …", "trozo ajustar",
                            [cambio(self.R, self.R, salida_s=(18.5, 16.0))], avisos=["ojo"])],
                    [{"n": 2, "ref": self.R, "texto": "2 · …"}])
        self.assertEqual(r["filas"], [{"ref": self.R, "n": 2, "nombre": "GX011193",
                                       "cambios": ["salida 0:18,5 → 0:16,0"], "clic": True}])
        self.assertEqual(r["avisos"], ["ojo"])

    def test_cadena_de_refs_y_duracion(self):
        nueva = "dia1/GX011193.MP4@12.5"
        r = resumen([accion("a", "trozo ajustar", [cambio(self.R, nueva, entrada_s=(11.9, 12.5), salida_s=(17.9, 16.0))]),
                     accion("b", "trozo voz", [cambio(nueva, nueva, voz=(True, False))])])
        self.assertEqual(len(r["filas"]), 1)
        self.assertEqual(r["filas"][0]["ref"], nueva)
        self.assertEqual(r["filas"][0]["n"], None)
        self.assertEqual(r["filas"][0]["cambios"], ["duración 6,0 → 3,5 s", "sin voz"])

    def test_vuelta_al_valor_inicial_no_sale(self):
        r = resumen([accion("a", "trozo voz", [cambio(self.R, self.R, voz=(True, False))]),
                     accion("b", "trozo voz", [cambio(self.R, self.R, voz=(False, True))])])
        self.assertEqual(r["filas"], [])

    def test_dividir_y_mover_una_sola_fila(self):
        mitad = "dia1/GX011193.MP4@15.4"
        div = accion("d", "trozo dividir", [
            cambio(self.R, self.R, salida_s=(20.0, 15.4)),
            {"ref_antes": None, "ref": mitad, "campos": {"entrada_s": {"antes": None, "despues": 15.4},
                                                          "salida_s": {"antes": None, "despues": 20.0}}}])
        mov = accion("m", "trozo mover", [cambio(self.R, self.R, tras=(None, {"archivo": "GX011190.MP4", "entrada_s": 3}))])
        r = resumen([div, mov])
        self.assertEqual(len(r["filas"]), 1, r)
        self.assertEqual(r["filas"][0]["cambios"], ["movido tras GX011190", "dividido en 0:15,4"])

    def test_trozo_nuevo_sale_como_anadido(self):
        nuevo = {"ref_antes": None, "ref": "dia1/GX011150.MP4@5.0", "campos": {"entrada_s": {"antes": None, "despues": 5.0},
                                                                               "salida_s": {"antes": None, "despues": 9.05}}}
        r = resumen([accion("n", "trozo nuevo", [nuevo])])
        self.assertEqual([(f["nombre"], f["cambios"]) for f in r["filas"]], [("GX011150", ["añadido 0:05,0–0:09,1"])])

    def test_sustituir_por_archivo_muestra_lo_nuevo_y_no_es_un_dividir(self):
        # el viejo (mismo vídeo que lo nuevo) pasa a propuesto: no es la madre de nada
        viejo = cambio(self.R, self.R, estado=("elegido", "propuesto"))
        nuevo = {"ref_antes": None, "ref": "dia1/GX011193.MP4@40.0", "campos": {"entrada_s": {"antes": None, "despues": 40.0},
                                                                                "salida_s": {"antes": None, "despues": 46.0}}}
        r = resumen([accion("s", "trozo sustituir", [viejo, nuevo])])
        textos = [t for f in r["filas"] for t in f["cambios"]]
        self.assertTrue(any(t.startswith("añadido 0:40,0") for t in textos), r)
        self.assertFalse(any("dividido" in t for t in textos), r)
        self.assertEqual(len(r["filas"]), 2)

    def test_fotos(self):
        r = resumen([accion("g", "foto girar", [cambio("fotos/IMG_1.jpg", "fotos/IMG_1.jpg", giro=(0, 90))]),
                     accion("o", "foto orden", [cambio("fotos/A.jpg", "fotos/A.jpg", orden=(0, 1)),
                                                cambio("fotos/B.jpg", "fotos/B.jpg", orden=(1, 0))]),
                     accion("c", "foto compases", [cambio("fotos", "fotos", compases_por_foto=(2, 4))])])
        self.assertEqual([(f["nombre"], f["cambios"], f["clic"]) for f in r["filas"]], [
            ("IMG_1", ["girada 90°"], True),
            ("Fotos de fotos", ["nuevo orden de fotos"], False),
            ("Fotos de fotos", ["4 compases por foto"], False)])

    def test_efectos_salen_con_texto_legible(self):
        r = resumen([accion("a", "trozo sonido", [cambio(self.R, self.R, voz=(True, False), sonido=(None, "ambiente"),
                                                         nivel_db=(None, -6))]),
                     accion("b", "trozo zoom", [cambio(self.R, self.R, zoom=(None, "acercar"), zoom_pct=(None, 12))]),
                     accion("c", "trozo fundido-imagen", [cambio(self.R, self.R, fundido_img_entrada_s=(None, 0.5),
                                                                  fundido_img_salida_s=(None, 1))])])
        self.assertEqual(r["filas"][0]["cambios"], ["sonido: ambiente", "sonido ambiente a −6 dB", "zoom: acercar 12 %",
                                                    "fundido de imagen de entrada 0,5 s", "fundido de imagen de salida 1,0 s"])

    def test_efectos_volver_a_lo_de_siempre(self):
        r = resumen([accion("a", "trozo sonido", [cambio(self.R, self.R, voz=(False, True), sonido=("ambiente", None),
                                                         nivel_db=(-6, None))]),
                     accion("b", "trozo zoom", [cambio(self.R, self.R, zoom=("alejar", None), zoom_pct=(5, None))]),
                     accion("c", "trozo fundido-imagen", [cambio(self.R, self.R, fundido_img_entrada_s=(0.5, None))])])
        self.assertEqual(r["filas"][0]["cambios"], ["con voz", "sin zoom",
                                                    "sin fundido de imagen de entrada"])

    def test_quitar_el_ambiente_no_habla_del_nivel(self):
        for orden, campos, esperado in (
                ("trozo sonido", {"sonido": ("ambiente", None), "nivel_db": (-6, None)}, ["sin sonido ambiente"]),
                ("trozo sonido", {"sonido": ("ambiente", None)}, ["sin sonido ambiente"]),
                ("trozo voz", {"voz": (False, True), "sonido": ("ambiente", None), "nivel_db": (-6, None)}, ["con voz"])):
            r = resumen([accion("a", orden, [cambio(self.R, self.R, **campos)])])
            self.assertEqual(r["filas"][0]["cambios"], esperado, campos)

    def test_correcciones_de_color_y_de_sonido(self):
        c = {"look": "cine", "look_pct": 50, "contraste": 12, "exposicion": -0.35, "ruedas": {"luces": [0, 0, 0.1]}}
        r = resumen([accion("a", "trozo color", [cambio(self.R, self.R, color=(None, c))]),
                     accion("b", "trozo audio", [cambio(self.R, self.R, audio=(None, {"graves_hz": 90, "eq_agudos": 1.5, "ruido": 30}))])])
        self.assertEqual(r["filas"][0]["cambios"], ["color: aspecto cine al 50 %, exposición −0,35, contraste +12, ruedas",
                                                    "sonido corregido: corte de graves a 90 Hz, menos ruido, agudos +1,5 dB"])
        r = resumen([accion("a", "trozo color", [cambio(self.R, self.R, color=(c, None))])])
        self.assertEqual(r["filas"][0]["cambios"], ["sin corrección de color"])
        r = resumen([accion("a", "trozo color", [cambio(self.R, self.R, color=(None, {"lut": "Teal", "lut_pct": 40, "vineta": 30, "curvas": {"rojo": [[0, 0], [1, 0.9]]}}))]),
                     accion("b", "trozo optica", [cambio(self.R, self.R, optica=(None, {"estabilizar": 50, "lente": 20}))])])
        self.assertEqual(r["filas"][0]["cambios"], ["color: viñeta +30, curva del rojo, LUT «Teal» al 40 %", "estabilizado al 50 %, ojo de pez corregido al 20 %"])

    def test_zoom_solo_modo_o_solo_porcentaje(self):
        r = resumen([accion("a", "trozo zoom", [cambio(self.R, self.R, zoom=("acercar", "alejar"))])])
        self.assertEqual(r["filas"][0]["cambios"], ["zoom: alejar"])
        r = resumen([accion("a", "trozo zoom", [cambio(self.R, self.R, zoom_pct=(8.5, 12.5))])])
        self.assertEqual(r["filas"][0]["cambios"], ["zoom 12,5 %"])

    def test_quitar_el_zoom_no_habla_del_porcentaje(self):
        foto = "fotos/IMG_1.jpg"
        for orden, ref, despues, esperado in (
                ("trozo zoom", self.R, None, "sin zoom"), ("trozo zoom", self.R, "ninguno", "sin zoom"),
                ("foto zoom", foto, None, "zoom lento de siempre"), ("foto zoom", foto, "ninguno", "sin zoom")):
            r = resumen([accion("a", orden, [cambio(ref, ref, zoom=("acercar", despues), zoom_pct=(12, None))])])
            self.assertEqual(r["filas"][0]["cambios"], [esperado], (orden, despues))

    def test_efectos_de_fotos_y_dividir(self):
        r = resumen([accion("z", "foto zoom", [cambio("fotos/IMG_1.jpg", "fotos/IMG_1.jpg", zoom=(None, "acercar"),
                                                      zoom_pct=(None, 10))]),
                     accion("f", "foto fundido-imagen", [cambio("fotos/IMG_1.jpg", "fotos/IMG_1.jpg",
                                                                fundido_img_salida_s=(None, 0.5))])])
        self.assertEqual([(f["nombre"], f["cambios"]) for f in r["filas"]],
                         [("IMG_1", ["zoom: acercar 10 %", "fundido de imagen de salida 0,5 s"])])
        mitad = "dia1/GX011193.MP4@15.4"
        div = accion("d", "trozo dividir", [
            cambio(self.R, self.R, salida_s=(20.0, 15.4), fundido_img_salida_s=(0.5, None)),
            {"ref_antes": None, "ref": mitad, "campos": {"entrada_s": {"antes": None, "despues": 15.4},
                                                          "salida_s": {"antes": None, "despues": 20.0}}}])
        self.assertEqual(resumen([div])["filas"][0]["cambios"], ["dividido en 0:15,4"])

    def test_errores_y_comprobar(self):
        r = resumen([{"orden": "montador trozo ajustar x", "resultado": "",
                      "datos": {"tipo": "trozo ajustar", "ok": False, "errores": ["no cabe"]}},
                     {"orden": "montador trozo voz x", "resultado": "", "datos": {"tipo": "trozo voz", "ok": False}},
                     accion("c1", "segmento comprobar", comprobar={"sid": "dia1", "falta_s": 0, "sobra_s": 3, "errores": [], "duracion_s": 40}),
                     accion("c2", "segmento comprobar", comprobar={"sid": "dia1", "falta_s": 0, "sobra_s": 1.2, "errores": [], "duracion_s": 42}),
                     accion("c3", "segmento comprobar", comprobar={"sid": "dia2", "falta_s": 2, "sobra_s": 0, "errores": [], "duracion_s": None})])
        self.assertEqual(r["errores"], ["no cabe", "Falló: montador trozo voz x"])
        self.assertEqual(r["comprobaciones"], [{"sid": "dia1", "titulo": "dia1", "texto": "dura 42,0 s · sobra 1,2 s"},
                                               {"sid": "dia2", "titulo": "dia2", "texto": "falta 2,0 s"}])

    def test_titulos_de_segmento(self):
        a = [accion("c", "foto compases", [cambio("fotos", "fotos", compases_por_foto=(2, 4))]),
             accion("k", "segmento comprobar", comprobar={"sid": "fotos", "falta_s": 0, "sobra_s": 0, "errores": [], "duracion_s": 8})]
        r = evaluar(f'resumenCambios({json.dumps(a)}, [], s => s === "fotos" ? "Paseo" : s)')[0]
        self.assertEqual(r["filas"][0]["nombre"], "Fotos de Paseo")
        self.assertEqual(r["comprobaciones"], [{"sid": "fotos", "titulo": "Paseo", "texto": "dura 8,0 s · cuadra"}])

    def test_historial_viejo_sin_datos(self):
        r = resumen([{"orden": "montador trozo ajustar x", "resultado": "{…"}])
        self.assertEqual(r, {"filas": [], "comprobaciones": [], "avisos": [], "errores": []})


@unittest.skipUnless(NODE, "no hay node")
class TestEstadoYPeticiones(unittest.TestCase):
    def test_estado_de_orden(self):
        self.assertEqual(evaluar('estadoDeOrden("montador trozo ajustar dia1/GX011193.MP4@11.9 --salida 3 --json")',
                                 'estadoDeOrden("montador segmento comprobar dia1 --json")',
                                 'estadoDeOrden("montador linea --json")',
                                 'estadoDeOrden("ls -la")',
                                 'estadoDeOrden("montador trozo nuevo dia1 GX011150.MP4 --entrada 5 --compases 2 --json")',
                                 'estadoDeOrden("montador trozo sustituir dia1/GX011193.MP4@11.9 --por dia1/GX011150.MP4@5 --json")',
                                 'estadoDeOrden("montador segmento material dia1 --json")',
                                 'estadoDeOrden("montador trozo sonido dia1/GX011193.MP4@11.9 ambiente --nivel-db -8 --json")',
                                 'estadoDeOrden("montador trozo zoom dia1/GX011193.MP4@11.9 acercar --pct 10 --json")',
                                 'estadoDeOrden("montador trozo fundido-imagen dia1/GX011193.MP4@11.9 --salida 0.5 --json")',
                                 'estadoDeOrden("montador foto zoom fotos/IMG_1.jpg alejar --json")',
                                 'estadoDeOrden("montador foto fundido-imagen fotos/IMG_1.jpg --entrada 1 --json")'),
                         ["Ajustando GX011193…", "Comprobando dia1…", "Leyendo la línea…", "Trabajando…", "Añadiendo GX011150…",
                          "Sustituyendo GX011193…", "Mirando el material de dia1…",
                          "Ajustando el sonido de GX011193…", "Ajustando el zoom de GX011193…",
                          "Ajustando los fundidos de imagen de GX011193…", "Ajustando el zoom de IMG_1…",
                          "Ajustando los fundidos de imagen de IMG_1…"])

    def test_peticiones(self):
        self.assertEqual(evaluar('peticionesRapidas([])', 'peticionesRapidas([{tipo: "video"}])',
                                 'peticionesRapidas([{tipo: "foto"}])'),
                         [["¿Qué segmentos tienen falta o sobra?"], ["Acorta 1 s", "Sin voz", "Comprueba el segmento"],
                          ["Gira a la derecha"]])


if __name__ == "__main__":
    unittest.main()
