"""zonas.js (las zonas del color en el inspector y en el visor), en node con el DOM de mentira del inspector. Se salta si no hay node."""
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
const botones = t => hallar(insp(), e => e.tag === "button" && e.textContent === t);
const zona = () => seccion("Zonas");
const enZona = etq => hallar(zona(), e => e.children && e.children[0] && e.children[0].textContent === etq && e.children[1] && e.children[1].tag === "input")[0];
const mover = (etq, v) => { const r = enZona(etq).children[1]; r.value = String(v); r.oy.input(); };
const res = {};
(async () => {
  await pausa(); await cargar();
  sel("d1#0"); fetches.length = 0; timers.length = 0;
  res.sinNada = [!!zona(), botones("Círculo").length, botones("Colocar").length];
  botones("Círculo")[0].oy.click(); await disparar();
  res.nueva = [editar().length, botones("Colocar").length, run(`[ZON.activa.i, zonActivaDe(L.items[0]).z.forma, L.items[0].toma.color === undefined]`)];
  mover("Exposición", 0.8); await disparar();
  res.poner = editar(); fetches.length = 0;
  mover("Borde suave", 20); await disparar(); res.borde = editar(); fetches.length = 0;
  botones("Degradado")[0].oy.click(); await disparar();
  res.dos = [editar().length, botones("Colocar").length, run(`(insDe(L.items[0]).color || {}).zonas.length`)];
  run(`{ const a = zonActivaDe(L.items[0]); a.lista[a.i].exposicion = -1; zonGuardar(itemsSeleccionados(), a.refs, a.lista); }`); await disparar();
  res.segunda = editar(); fetches.length = 0;
  botones("Ver qué entra").slice(-1)[0].oy.click(); res.ver = run(`[zonViendo(L.items[0]), corHaceFalta(L.items[0])]`);
  sel("d1#1"); res.otra = run(`!!zonActivaDe(L.items[1])`);
  sel("d1#0"); fetches.length = 0; timers.length = 0;
  const quitar = hallar(zona(), e => e.tag === "button" && e.textContent === "Quitar");
  quitar[0].oy.click(); await disparar(); res.quitar = editar(); fetches.length = 0;
  sel("f1#0"); res.enFotos = !!zona();
  // la geometría del visor
  const z = { forma: "circulo", x: 40, y: 60, ancho: 30, alto: 50, giro: 20 }, A = 16 / 9;
  res.mover = run(`(() => { const z = ${JSON.stringify(z)}, A = 16 / 9, r = {};
    for (const [que, p, q] of zonAsas(z)) r[que] = zonMover(z, que, ...zonPunto(z, A, p, q), A);
    r.lejos = zonMover(z, "mover", 9, -9, A); r.recto = zonMover(z, "giro", 0.4 + 0.01, 0.2, A).giro; r.ancho0 = zonMover(z, "ancho", 0.4, 0.6, A).ancho;
    return r; })()`);
  res.partida = z;
  // la que sigue a algo: se dibuja donde está ahora y se guarda su sitio de partida
  sel("d1#0"); fetches.length = 0; timers.length = 0;
  res.sigue = run(`(() => { const x = L.items[0], s = segundoVisto(x, tiempoLinea()), z = { forma: "circulo", x: 40, y: 50, exposicion: 1, sigue: [[s - 1, 0, 0], [s + 1, 20, -10]] };
    COR.visto = null; ZON.activa = { refs: [refDe(x)], i: 0 }; ZON.borrador = null; x.toma.color = { zonas: [z] };
    const a = zonActivaDe(x), r = { ahora: [a.z.x, a.z.y] };
    ZON.gesto = { x, que: "mover", dx: 0, dy: 0, M: { de: () => [0.6, 0.55], aspecto: 16 / 9 } }; zonArrastrar({ clientX: 0, clientY: 0 });
    const g = ZON.borrador.lista[0]; ZON.gesto = null; r.guardada = [g.x, g.y, g.sigue.length];
    r.pegar = corSinSeguir({ zonas: [z], contraste: 3 }); return r; })()`);
  res.dibujo = run(`(() => { const x = L.items[0]; x.toma.proxy = x.toma.proxy || "p.mp4"; const s = segundoVisto(x, x.ini + 1), de = zonPintar, t = []; ZON.activa = { refs: [refDe(x)], i: 0 };
    ZON.borrador = null; x.toma.color = { zonas: [{ forma: "circulo", x: 40, exposicion: 1, sigue: [[s - 1, 0, 0], [s + 1, 20, 0]] }] };
    zonPintar = y => { if (y) t.push(Math.round(zonActivaDe(y).z.x)); }; corAlPintar(x, x.ini); corAlPintar(x, x.ini + 1); zonPintar = de; return t; })()`);
  run("pintarInspector()"); res.botonesSigue = ["Volver a seguir", "Dejar quieta"].map(t => botones(t).length);
  console.log(JSON.stringify(res)); process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(tj.NODE, "sin node")
class Zonas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ficheros = "|".join([os.path.join(WEB, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR] + [os.path.join(WEB, f) for f in ("correccion.js", "zonas.js", "textos.js")])
        r = subprocess.run([tj.NODE, "-e", ARNES, ficheros], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_anadir_y_ajustar(self):
        """Una zona recién puesta no cambia nada: no se guarda hasta que se le da un ajuste, pero ya se puede colocar."""
        r = self.r
        self.assertEqual(r["sinNada"], [True, 1, 0])
        self.assertEqual(r["nueva"], [0, 1, [0, "circulo", True]])
        self.assertEqual(r["poner"][0]["cambios"], {"zonas": [{"forma": "circulo", "exposicion": 0.8}]})
        self.assertEqual(r["borde"][0]["cambios"], {"zonas": [{"forma": "circulo", "exposicion": 0.8, "borde": 20}]})

    def test_dos_y_quitar(self):
        r = self.r
        self.assertEqual(r["dos"], [0, 2, 1])
        self.assertEqual([z["forma"] for z in r["segunda"][0]["cambios"]["zonas"]], ["circulo", "degradado"])
        self.assertEqual([z["forma"] for z in r["quitar"][0]["cambios"]["zonas"]], ["degradado"])
        self.assertTrue(r["enFotos"])

    def test_ver_que_entra(self):
        self.assertEqual(self.r["ver"], [True, True])
        self.assertFalse(self.r["otra"])

    def test_las_asas(self):
        """Pulsar un asa sin moverla deja la zona como estaba, y no se sale de sus límites."""
        m, z = self.r["mover"], self.r["partida"]
        for que in ("mover", "ancho", "alto", "giro"):
            for k, v in z.items():
                self.assertEqual(m[que][k], v) if k == "forma" else self.assertAlmostEqual(m[que][k], v, delta=0.11, msg=f"{que} {k}")
        self.assertEqual((m["lejos"]["x"], m["lejos"]["y"], m["recto"], m["ancho0"]), (120, -20, 0, 2))

    def test_la_que_sigue_a_algo(self):
        r = self.r["sigue"]
        self.assertEqual(r["ahora"], [50, 45])
        self.assertEqual(r["guardada"], [50, 60, 2])
        self.assertEqual(r["pegar"], {"zonas": [{"forma": "circulo", "x": 40, "y": 50, "exposicion": 1}], "contraste": 3})
        self.assertEqual(self.r["dibujo"], [40, 50])                 # el dibujo, del instante que se ve, no del de antes
        self.assertEqual(self.r["botonesSigue"], [1, 1])


if __name__ == "__main__":
    unittest.main()
