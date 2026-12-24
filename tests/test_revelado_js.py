"""revelado.js (la sección «Revelado» del inspector), en node con el DOM de mentira del inspector. Se salta si no hay node."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio_js as tj  # noqa: E402

WEB = os.path.join(tj.RAIZ, "montador", "estudio_web")
ARNES = tj.ARNES_INSPECTOR[:tj.ARNES_INSPECTOR.index("const tituloSec")] + r"""
const sel = (...claves) => run(`L.seleccion = new Set(${JSON.stringify(claves)}); pintarSeleccion()`);
const seccion = () => secciones().find(d => d.children[0].textContent === "Revelado (log y HDR)");
const boton = t => hallar(seccion(), e => e.tag === "button" && e.textContent.startsWith(t))[0];
const curva = () => fila("Curva").children[1];
const res = {};
(async () => {
  await pausa(); await cargar();
  const archivo = run(`L.items[0].toma.archivo`);
  ctx.llamadas = [];
  run(`{ const antes = pedirSeguro; pedirSeguro = async (m, r, c) => {
    if (r !== "/api/revelado" && r !== "/api/revelar") return antes(m, r, c);
    llamadas.push([r, JSON.parse(JSON.stringify(c))]);
    if (r === "/api/revelar") return c.archivo === "roto.mp4" ? { status: 422, d: { errores: ["no se pudo"] } } : { status: 200, d: {} };
    return { status: 200, d: { perfiles: [["slog3", "Sony"], ["hlg", "HDR"]], luts: ["Mía"], revelado: { perfil: "ninguno" }, misma_camara: ["${archivo}", "otro.mp4", "roto.mp4"], ...(c.t_s != null ? { imagen: "data:x" } : {}) } };
  }; }`);
  sel("d1#0"); await pausa();
  res.opciones = curva().children.map(o => o.value);
  res.deInicio = [boton("Aplicar").disabled, !!fila("Exposición en cámara"), ctx.llamadas.length];
  curva().value = "slog3"; curva().oy.change(); await disparar(); await pausa();
  res.prueba = ctx.llamadas.at(-1);
  res.elegido = [boton("Aplicar").disabled, boton("Aplicar a los").textContent, !!fila("Exposición en cámara")];
  const r = fila("Exposición en cámara").children[1]; r.value = "-1.5"; r.oy.input(); await disparar(); await pausa();
  res.ev = ctx.llamadas.at(-1)[1].revelado;
  res.sinGuardar = ctx.llamadas.some(l => l[0] === "/api/revelar");
  ctx.llamadas.length = 0;
  boton("Aplicar a los").oy.click(); await pausa(); await pausa();
  res.aplicar = ctx.llamadas.filter(l => l[0] === "/api/revelar").map(l => l[1]);
  res.despues = run(`[REV.haciendo, REV.borrador, COR.foto, $("#lin-estado").textContent]`);
  sel("d1#0"); await pausa();
  curva().value = "lut:Mía"; curva().oy.change(); await pausa();
  res.lut = !!fila("Exposición en cámara");
  sel("f1#0"); res.enFotos = !!seccion();
  res.archivo = archivo;
  console.log(JSON.stringify(res)); process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(tj.NODE, "sin node")
class Revelado(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ficheros = "|".join([os.path.join(WEB, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR] + [os.path.join(WEB, f) for f in ("correccion.js", "revelado.js")])
        r = subprocess.run([tj.NODE, "-e", ARNES, ficheros], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_elegir_ensena_una_prueba_sin_cambiar_nada(self):
        r = self.r
        self.assertEqual(r["opciones"], ["ninguno", "slog3", "hlg", "lut:Mía", "\n"])
        self.assertEqual(r["deInicio"], [True, False, 1])
        self.assertEqual((r["prueba"][0], r["prueba"][1]["revelado"]), ("/api/revelado", {"perfil": "slog3"}))
        self.assertGreaterEqual(r["prueba"][1]["t_s"], 0)
        self.assertEqual(r["elegido"], [False, "Aplicar a los 3 de esta cámara", True])
        self.assertEqual(r["ev"], {"perfil": "slog3", "ev": -1.5})
        self.assertFalse(r["sinGuardar"])

    def test_aplicar_a_la_camara_va_de_uno_en_uno_y_cuenta_los_fallos(self):
        r = self.r
        self.assertEqual(r["aplicar"], [{"archivo": a, "revelado": {"perfil": "slog3", "ev": -1.5}} for a in (r["archivo"], "otro.mp4", "roto.mp4")])
        self.assertEqual(r["despues"][:3], [None, None, None])
        self.assertIn("roto: no se pudo", r["despues"][3])

    def test_una_lut_no_lleva_exposicion_y_las_fotos_no_se_revelan(self):
        self.assertFalse(self.r["lut"])
        self.assertFalse(self.r["enFotos"])


if __name__ == "__main__":
    unittest.main()
