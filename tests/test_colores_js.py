"""«Un solo color» y las curvas por tonos en la página (correccion.js), en node con el DOM de mentira del inspector."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio_js as tj  # noqa: E402

ARNES = tj.ARNES_INSPECTOR[:tj.ARNES_INSPECTOR.index("const tituloSec")] + r"""
const sel = (...claves) => run(`L.seleccion = new Set(${JSON.stringify(claves)}); pintarSeleccion()`);
const mover = (etq, v) => { const r = fila(etq).children[1]; r.value = String(v); r.oy.input(); };
const color = () => run(`JSON.parse(JSON.stringify(L.items[0].toma.color || null))`);
const res = {};
(async () => {
  await pausa(); await cargar(); sel("d1#0"); timers.length = 0; fetches.length = 0;
  // elegir: aún no cambia nada, así que no se guarda, pero ahí sigue al repintar
  run(`COR.borrador = { refs: [refDe(L.items[0])], lista: [{ tono: 213 }] }; pintarInspector()`);
  res.elegido = [color(), !!fila("Girar tono"), editar().length];
  mover("Amplitud", 40); await disparar();
  res.afinado = [color(), editar().length];
  // en cuanto hace algo, se guarda con lo afinado
  run(`COR.ver = { refs: [refDe(L.items[0])], q: { tono: 213, ancho: 40 } }; pintarInspector()`);
  res.viendo = run(`!!COR.ver`);
  fetches.length = 0;
  mover("Girar tono", -160);
  res.efecto = [color(), run(`COR.ver`)];
  await disparar(); res.enviado = editar();
  // vuelve a cero: se quita del proyecto y el control no desaparece
  mover("Girar tono", 0); fetches.length = 0; await disparar();
  res.neutro = [color(), editar(), !!fila("Girar tono")];
  // la luz de abajo no pasa de la de arriba
  mover("Hasta la luz", 40); mover("Desde la luz", 90);
  res.luces = run(`COR.borrador.lista[0]`);
  // si lo guardado cambia por otro lado (deshacer), manda lo guardado
  run(`L.items[0].toma.color = { colores: [{ tono: 10, luz: 20 }] }; pintarInspector()`);
  res.manda = run(`corColoresDe([L.items[0]], [refDe(L.items[0])])`);
  // el píxel tocado: la media de lo que hay, con los ajustes de antes y sin los de después
  const px = new Uint8ClampedArray(8 * 8 * 4);
  for (let i = 0; i < 64; i++) px.set(i % 8 < 4 ? [60, 120, 210, 255] : [120, 122, 121, 255], i * 4);
  ctx.px = px;
  res.pixel = run(`[corColorEn(px, 8, 8, 1, 3, {}), corColorEn(px, 8, 8, 1, 3, { colores: [{ tono: 213, giro: 90 }], look: "bn" }), corColorEn(px, 8, 8, 7, 7, {}), corColorEn(px, 8, 8, 0, 0, { saturacion: -80 })]`);
  res.fundir = run(`[fundirColor({ tonos: { luz: [[0.1, 0.2]] } }, { tonos: { saturacion: [[0.5, 1]], luz: null } }), fundirColor({ colores: [{ tono: 1, luz: 3 }] }, { colores: null }),
    fundirColor({ tonos: { luz: [[0.1, 0.2]] }, colores: [{ tono: 1, luz: 3 }] }, corCompleta({ contraste: 5 }))]`);
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(tj.NODE, "sin node")
class Colores(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        web = os.path.join(tj.RAIZ, "montador", "estudio_web")
        ficheros = "|".join([os.path.join(web, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR, os.path.join(web, "correccion.js")])
        r = subprocess.run([tj.NODE, "-e", ARNES, "--", ficheros], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_elegir_no_guarda_hasta_que_cambia_algo(self):
        self.assertEqual(self.r["elegido"], [None, True, 0])
        self.assertEqual(self.r["afinado"], [None, 0])

    def test_un_efecto_se_guarda_y_apaga_la_vista_de_lo_elegido(self):
        esperado = [{"tono": 213, "ancho": 40, "giro": -160}]
        self.assertTrue(self.r["viendo"])
        self.assertEqual(self.r["efecto"], [{"colores": esperado}, None])
        self.assertEqual([c["cambios"] for c in self.r["enviado"]], [{"colores": esperado}])

    def test_sin_efecto_se_quita_pero_el_control_sigue(self):
        c, enviado, sigue = self.r["neutro"]
        self.assertIsNone(c)
        self.assertEqual([x["cambios"] for x in enviado], [{"colores": None}])
        self.assertTrue(sigue)
        self.assertEqual((self.r["luces"]["luz_min"], self.r["luces"]["luz_max"]), (35, 40))
        self.assertEqual(self.r["manda"], [{"tono": 10, "luz": 20}])

    def test_cuentagotas(self):
        a, b, gris, apagado = self.r["pixel"]
        self.assertEqual(a, {"tono": 216})
        self.assertEqual(a, b)                          # lo que ya cambia el color no engaña al cuentagotas
        self.assertIsNone(gris)
        self.assertEqual(apagado["sat_min"], 0)

    def test_fundir(self):
        self.assertEqual(self.r["fundir"], [{"tonos": {"saturacion": [[0.5, 1]]}}, {}, {"contraste": 5}])


if __name__ == "__main__":
    unittest.main()
