"""textos.js (títulos y subtítulos en el visor y en el inspector), en node con el DOM de mentira del inspector. Se salta si no hay node."""
import json
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio_js as tj  # noqa: E402
from montador import titulos  # noqa: E402

WEB = os.path.join(tj.RAIZ, "montador", "estudio_web")
ARNES = tj.ARNES_INSPECTOR[:tj.ARNES_INSPECTOR.index("const tituloSec")] + r"""
const sel = (...claves) => run(`L.seleccion = new Set(${JSON.stringify(claves)}); pintarSeleccion()`);
const buscarEn = (e, f) => f(e) ? e : e.children.map(c => buscarEn(c, f)).find(Boolean);
const areas = () => { const r = []; const ve = e => { if (e.tag === "textarea") r.push(e); e.children.forEach(ve); }; ve(els["#inspector"]); return r; };
const seccion = t => secciones().find(d => d.children[0].textContent === t);
const mover = (etq, v) => { const r = fila(etq).children[1]; r.value = String(v); r.oy.input(); };
const elegir = (etq, v) => { const s = fila(etq).children[1]; s.value = v; s.oy.change(); };
const res = {};
(async () => {
  await pausa();
  const casos = JSON.parse(process.argv[process.argv.length - 2]);
  ctx.casos = casos;
  res.ventanas = run(`casos.map(([t, d]) => txtVentana(t, d))`);
  res.opacidad = run(`[0, .2, .4, 2, 3.9, 4, 4.1].map(s => txtOpacidad({ texto: "a" }, 4, s, true))`);
  res.enPausa = run(`[0.5, 1, 3, 3.2].map(s => txtOpacidad({ texto: "a", desde_s: 1, dura_s: 2 }, 4, s, false))`);

  ctx.mueve = JSON.parse(process.argv[process.argv.length - 3]);
  res.movido = run(`mueve.map(([t, d, s]) => txtMovido(t, d, s, true))`);
  res.quietos = run(`["sube", "lado", "corte"].map(m => [txtMovido({ texto: "a", movimiento: m }, 4, 0.1, false), txtOpacidad({ texto: "a", movimiento: m }, 4, 0, true)])`);
  res.origen = run(`[{}, { estilo: "rotulo" }, { estilo: "sencillo", posicion: "arriba-derecha" }].map(txtOrigen)`);

  // --- el inspector ---
  await cargar(); sel("d1#0"); timers.length = 0; fetches.length = 0;
  res.secciones = secciones().map(d => d.children[0].textContent);
  res.sinTexto = !fila("Estilo");
  const c = seccion("Texto").children[1].children[0];
  c.value = "Hola"; c.oy.input();
  res.alEscribir = [run(`L.items[0].toma.titulo`), editar().length];
  c.oy.change(); await pausa();
  res.guardado = editar(); fetches.length = 0;
  c.oy.change(); await pausa(); res.repetido = editar().length;

  const l = linea(); l.segmentos[0].tomas[0].titulo = { texto: "Hola", estilo: "cine", dura_s: 2 };
  l.segmentos[0].tomas[0].voz_frases = [[20, 21, "ola", "f1"]]; l.segmentos[0].tomas[0].rotulos = [[0, 1, "ola"], [2, 3, "dos"]];
  l.segmentos[1].fotos[0].titulo = { texto: "Fin" };
  const recargar = async () => { datosLinea = JSON.parse(JSON.stringify(l)); await run(`cargarLinea(null, st.seqNav)`); };      // lo que toca la página no cambia lo guardado
  await recargar(); sel("d1#0"); timers.length = 0; fetches.length = 0;
  elegir("Sitio", "arriba"); await pausa(); res.sitio = editar(); fetches.length = 0;
  await recargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  mover("Se ve", 3); res.seVe = run(`L.items[0].toma.titulo`); await disparar(); res.dura = editar(); fetches.length = 0;
  await recargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  mover("Se ve", 4); await disparar(); res.entero = editar(); fetches.length = 0;
  const f = seccion("Subtítulos").children[1].children[0];
  f.value = "Hola a todos"; f.oy.change(); await pausa(); res.frase = editar(); fetches.length = 0;
  sel("d1#0", "f1#0"); res.varios = [areas().length, !!fila("Estilo"), !!fila("Se ve")];
  elegir("Color del texto", "#ffd34d"); await pausa(); await pausa(); res.mezcla = editar();
  sel("d1#0", "d1#1"); res.unoSinTexto = !seccion("Texto");

  // --- el visor ---
  const capa = () => ({ dataset: {}, style: { opacity: "0" }, decode: async () => {} });
  await recargar(); run(`TXT.dibujos.clear()`);
  const a = els["#lin-titulo-a"] = capa(), b = els["#lin-titulo-b"] = capa(), r = els["#lin-rotulo"] = new El("p");
  run(`TXT.dibujos.set(txtClave(L.items[0].toma.titulo), "data:uno"); TXT.dibujos.set(txtClave(L.items.find(x => x.foto).foto.titulo), "data:dos"); TXT.para = null; L.jugando = false`);
  const pinta = (i, s) => { run(`txtAlPintar(L.items[${i}], L.items[${i}].ini + ${s})`); return [a.src, a.style.opacity, b.src, b.style.opacity]; };
  res.visor = [pinta(0, 0), pinta(0, 1), pinta(0, 2.5), pinta(1, 0)];
  run(`L.jugando = true`);
  res.sonando = [pinta(0, 0.2), a.style.willChange, pinta(0, 1), pinta(1, 0.1)];
  const nFoto = run(`L.items.findIndex(x => x.foto)`); res.foto = pinta(nFoto, 1);
  run(`L.jugando = false`); pinta(0, 1); res.parado = [a.style.willChange, b.style.willChange];
  res.rotulos = [0.5, 1.5, 2.5].map(s => { run(`L.datos.subtitulos = true`); pinta(0, s); return r.textContent; });
  run(`L.datos.subtitulos = false`); pinta(0, 0.5); res.sinRotulos = r.textContent;

  // --- los dibujos que faltan: de uno en uno y nunca reproduciendo ---
  const fetch0 = ctx.fetch;
  ctx.fetch = async (ruta, op) => { if (!ruta.includes("/api/titulo")) return fetch0(ruta, op);
    const t = JSON.parse(op.body).titulo; fetches.push({ ruta, body: t }); return t.texto === "Fin" ? { status: 422, json: async () => ({ errores: ["roto"] }) } : { status: 200, json: async () => ({ imagen: "data:x" }) }; };
  const pedidos = () => fetches.filter(f => f.ruta.includes("/api/titulo")).map(f => f.body);
  run(`TXT.dibujos.clear()`); fetches.length = 0;
  run(`L.jugando = true; txtSiguiente()`); await pausa(); res.pideJugando = pedidos().length;
  run(`L.jugando = false; L.t = 0; txtSiguiente()`); await pausa(); await pausa(); await pausa();
  res.pedidos = pedidos(); res.fallo = els["#lin-estado"].textContent;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
VENTANAS = [[{}, 4], [{"desde_s": 1, "dura_s": 2}, 4], [{"desde_s": 9, "dura_s": 2}, 4], [{"desde_s": 1}, 0.3], [{"dura_s": 9}, 4]]
MUEVE = [[{"texto": "a", "movimiento": m, **t}, 4, s] for m in ("sube", "lado", "crece", "corte", None) for t in ({}, {"posicion": "derecha", "desde_s": 0.2, "dura_s": 0.8})
         for s in (0.2, 0.28, 0.44, 0.9, 3)]
A = "d1/A.mp4@20.0"


@unittest.skipUnless(tj.NODE, "no hay node")
class TestTextos(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        ficheros = "|".join([os.path.join(WEB, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR, os.path.join(WEB, "correccion.js"), os.path.join(WEB, "textos.js")])
        r = subprocess.run([tj.NODE, "-e", ARNES, "--", json.dumps(MUEVE), json.dumps(VENTANAS), ficheros], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_sale_a_la_misma_hora_que_en_el_montaje(self):
        self.assertEqual(self.r["ventanas"], [list(titulos.ventana(t, d)) for t, d in VENTANAS])
        self.assertEqual(self.r["opacidad"], [0, 0.5, 1, 1, 0.25, 0, 0])
        self.assertEqual(self.r["enPausa"], [0, 1, 1, 0])

    def test_se_mueve_como_en_el_montaje(self):
        for (t, d, s), js in zip(MUEVE, self.r["movido"]):
            x, y, e = titulos.movido(t, *titulos.ventana(t, d), s)
            n = {k: float(v) for k, v in re.findall(r"(\w+)\((-?[\d.]+)", js)}
            with self.subTest(t=t, s=s):
                self.assertAlmostEqual(n.get("translateX", 0), 100 * x, delta=0.001)
                self.assertAlmostEqual(n.get("translateY", 0), 100 * y, delta=0.001)
                self.assertAlmostEqual(n.get("scale", 1), e, delta=0.0001)
        self.assertEqual(self.r["quietos"], [["", 0], ["", 0], ["", 1]])                       # en pausa, ya en su sitio
        o = [[float(x) for x in re.findall(r"[\d.]+", v)] for v in self.r["origen"]]
        for a, b in zip(o, ([50, 50], [134 / 19.2, 100 - 114 / 10.8], [100 - 110 / 19.2, 90 / 10.8])):
            self.assertTrue(all(abs(p - q) < 0.01 for p, q in zip(a, b)), (a, b))

    def test_las_listas_son_las_del_motor(self):
        js = open(os.path.join(WEB, "textos.js"), encoding="utf-8").read()
        for e in (*titulos.ESTILOS, *titulos.POSICIONES, *titulos.MOVIMIENTOS):
            self.assertIn(f'["{e}", "', js)
        for e, p in titulos.POSICION.items():
            self.assertIn(f'{e}: "{p}"', js)
        self.assertIn(f"TXT_FUNDIDO_S = {titulos.FUNDIDO_S}, TXT_DURA_MIN = {titulos.DURA_MIN}", js)

    def test_escribir_se_ve_ya_y_se_guarda_al_salir(self):
        r = self.r
        self.assertIn("Texto", r["secciones"])
        self.assertNotIn("Subtítulos", r["secciones"])              # el clip no dice nada
        self.assertTrue(r["sinTexto"])                              # sin texto no hay aspecto que tocar
        self.assertEqual(r["alEscribir"], [{"texto": "Hola"}, 0])
        self.assertEqual(r["guardado"], [{"accion": "titulo", "refs": [A], "cambios": {"texto": "Hola"}}])
        self.assertEqual(r["repetido"], 0)

    def test_aspecto(self):
        r = self.r
        self.assertEqual(r["sitio"], [{"accion": "titulo", "refs": [A], "cambios": {"posicion": "arriba"}}])
        self.assertEqual(r["seVe"], {"texto": "Hola", "estilo": "cine", "dura_s": 3})
        self.assertEqual(r["dura"], [{"accion": "titulo", "refs": [A], "cambios": {"dura_s": 3}}])
        self.assertEqual(r["entero"], [{"accion": "titulo", "refs": [A], "cambios": {"dura_s": None}}])
        self.assertEqual(r["varios"], [0, True, False])
        self.assertEqual([(x["accion"], x["cambios"]) for x in r["mezcla"]], [("titulo", {"color": "#ffd34d"}), ("foto_titulo", {"color": "#ffd34d"})])
        self.assertTrue(r["unoSinTexto"])

    def test_corregir_lo_que_se_dice(self):
        self.assertEqual(self.r["frase"], [{"accion": "frase", "refs": [A], "id": "f1", "texto": "Hola a todos"}])

    def test_visor(self):
        r = self.r
        # las dos imágenes están cargadas desde el principio (este título y el que viene) y solo cambia la opacidad
        self.assertEqual(r["visor"], [["data:uno", "1", "data:dos", "0"], ["data:uno", "1", "data:dos", "0"], ["data:uno", "0", "data:dos", "0"], ["data:uno", "0", "data:dos", "0"]])
        self.assertEqual(r["sonando"], [["data:uno", "0.5", "data:dos", "0"], "opacity, transform", ["data:uno", "1", "data:dos", "0"], ["data:uno", "0", "data:dos", "0"]])
        self.assertEqual((r["foto"][2], r["foto"][3]), ("data:dos", "1"))
        self.assertEqual(r["parado"], ["", ""])

    def test_subtitulos(self):
        self.assertEqual(self.r["rotulos"], ["ola", "", "dos"])
        self.assertEqual(self.r["sinRotulos"], "")

    def test_dibujos_que_faltan(self):
        r = self.r
        self.assertEqual(r["pideJugando"], 0)
        self.assertEqual(r["pedidos"], [{"texto": "Hola", "estilo": "cine"}, {"texto": "Fin"}])       # el que falla no se repite
        self.assertIn("roto", r["fallo"])


if __name__ == "__main__":
    unittest.main()
