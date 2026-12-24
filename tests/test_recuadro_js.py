"""recuadro.js (el recuadro en pausa y en el inspector), en node con el DOM de mentira del inspector. Se salta si no hay node."""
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
const seccion = t => secciones().find(d => d.children[0].textContent === t);
const boton = t => hallar(insp(), e => e.tag === "button" && e.textContent === t)[0];
const fichas = () => hallar(insp(), e => e.className === "rec-ficha");
const elegir = (etq, v) => { const s = fila(etq).children[1]; s.value = v; s.oy.change(); };
const mover = (etq, v) => { const r = fila(etq).children[1]; r.value = String(v); r.oy.input(); };
const res = {};
(async () => {
  await pausa(); await cargar();
  run(`REC.archivos = [{ archivo: "b.mp4", tipo: "video", proxy: "p/b.mp4", duracion_s: 9, dia: "2026-08-01", descripcion: "El lago al fondo", aspecto: 16 / 9 },
    { archivo: "sin.mp4", tipo: "video", proxy: null, duracion_s: 9, descripcion: "" }, { archivo: "f.jpg", tipo: "foto", id: "ff", duracion_s: null, descripcion: "Cumbre" }]`);
  sel("d1#0"); fetches.length = 0; timers.length = 0;
  res.sinNada = [!!seccion("Imagen dentro de imagen"), !!fila("Sitio")];
  boton("Elegir un vídeo o una foto").oy.click();
  res.lista = fichas().map(f => f.children[0].textContent);
  fichas()[0].oy.click(); await pausa();
  res.poner = editar(); res.local = run(`[L.items[0].toma.recuadro, L.items[0].toma.corregido]`); fetches.length = 0;
  const l = linea(); l.segmentos[0].tomas[0].recuadro = { archivo: "b.mp4", entrada_s: 2 };
  l.segmentos[0].tomas[0].corregido = { normal: null, ligera: null, desde_s: 0 }; l.segmentos[0].tomas[0].proxy = "proxies/A.mp4"; l.segmentos[0].tomas[0].zoom = "acercar";
  const recargar = async () => { datosLinea = JSON.parse(JSON.stringify(l)); await run(`cargarLinea(null, st.seqNav)`); };
  await recargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  res.filas = ["Se ve", "Empieza en", "Sitio", "Forma", "Borde", "Tamaño", "Aparece a los", "Dura"].map(t => !!fila(t));
  elegir("Borde", "false"); await pausa(); res.borde = editar(); fetches.length = 0;
  await recargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  mover("Tamaño", 45); await disparar(); res.tam = editar(); fetches.length = 0;
  await recargar();
  res.momentos = run(`(() => { const x = L.items[0]; return [recMomento(x, x.ini), recMomento(x, x.ini + 1.01)]; })()`);
  run(`L.items[0].toma.recuadro = { archivo: "b.mp4", entrada_s: 8, desde_s: 0.5 }`);
  res.acaba = run(`(() => { const x = L.items[0]; return [recMomento(x, x.ini + 0.2), recMomento(x, x.ini + 1), recMomento(x, x.ini + 1.8)]; })()`);
  await recargar();
  res.peticion = run(`corPeticion(L.items[0])`); res.haceFalta = run(`corHaceFalta(L.items[0])`);
  sel("f1#0"); res.enFotos = !!seccion("Imagen dentro de imagen");
  console.log(JSON.stringify(res)); process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(tj.NODE, "sin node")
class Recuadro(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ficheros = "|".join([os.path.join(WEB, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR] + [os.path.join(WEB, f) for f in ("correccion.js", "textos.js", "recuadro.js")])
        r = subprocess.run([tj.NODE, "-e", ARNES, ficheros], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_elegir_de_la_lista(self):
        self.assertEqual(self.r["sinNada"], [True, False])
        self.assertEqual(len(self.r["lista"]), 2)                          # el que no tiene proxy no se puede enseñar
        self.assertEqual(self.r["poner"], [{"accion": "recuadro", "refs": self.r["poner"][0]["refs"], "cambios": {"archivo": "b.mp4", "entrada_s": None}}])
        self.assertEqual(self.r["local"], [{"archivo": "b.mp4"}, {"normal": None, "ligera": None, "desde_s": 0, "local": True}])

    def test_controles(self):
        self.assertEqual(self.r["filas"], [True] * 8)
        self.assertEqual(self.r["borde"][0]["cambios"], {"borde": False})
        self.assertEqual(self.r["tam"][0]["cambios"], {"tam": 45})
        self.assertFalse(self.r["enFotos"])

    def test_en_pausa(self):
        self.assertEqual(self.r["momentos"], [{"archivo": "b.mp4", "t_s": 2}, {"archivo": "b.mp4", "t_s": 3}])
        self.assertEqual(self.r["acaba"], [None, {"archivo": "b.mp4", "t_s": 8.52}, None])
        self.assertEqual(self.r["peticion"]["recuadro"], {"archivo": "b.mp4", "entrada_s": 2})
        self.assertIn("zoom", self.r["peticion"])
        self.assertTrue(self.r["haceFalta"])


if __name__ == "__main__":
    unittest.main()
