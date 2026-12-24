"""encuadre.js (las cuentas, el inspector y el visor), en node con el DOM de mentira del inspector. Se salta si no hay node."""
import json
import math
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio_js as tj  # noqa: E402

from montador import color, encuadre  # noqa: E402

WEB = os.path.join(tj.RAIZ, "montador", "estudio_web")
CASOS = [({}, 16 / 9, False), ({"giro": 7, "escala": 130, "x": 40, "y": -90}, 16 / 9, False), ({"y": 60, "hasta": {"escala": 250, "x": -100}}, 4 / 3, False),
         ({"fondo": "llenar", "giro": -12}, 9 / 16, False), ({"fondo": "difuminado", "escala": 160, "x": 50}, 9 / 16, False), ({"escala": 180, "x": 80, "y": 20}, 4 / 3, True),
         ({"escala": 200, "x": 30}, 21 / 9, False), ({"fondo": "llenar", "hasta": {"escala": 150}}, 3 / 4, True)]
SIGUE = {"escala": 130, "sigue": [[10, 20, 30], [11.5, 45, 60], [14, 95, 70]], "hasta": {"escala": 170}}
ARNES = tj.ARNES_INSPECTOR[:tj.ARNES_INSPECTOR.index("const tituloSec")] + r"""
const sel = (...claves) => run(`L.seleccion = new Set(${JSON.stringify(claves)}); pintarSeleccion()`);
const seccion = t => secciones().find(d => d.children[0].textContent === t);
const zona = () => seccion("Encuadre");
const boton = t => hallar(zona(), e => e.tag === "button" && e.textContent === t)[0];
const fila_ = etq => hallar(zona(), e => e.children && e.children[0] && e.children[0].textContent === etq && e.children[1])[0];
const mover = (etq, v) => { const r = fila_(etq).children[1]; r.value = String(v); r.oy.input(); };
const enc = k => run(`JSON.stringify(insDe(L.items[${k}]).encuadre || null)`);
const res = {};
(async () => {
  const CASOS = __CASOS__;
  res.vistas = CASOS.map(([e, a, foto]) => run(`(() => { const [e, a, foto] = ${JSON.stringify([e, a, foto])};
    return [0, 0.3, 1].map(u => { const p = encPartes(foto ? { tipo: "foto", foto: { id: "zz", encuadre: e, aspecto: a } } : { tipo: "video", toma: { encuadre: e, aspecto: a } }, u); return [p.s, p.cx, p.cy, p.e]; }); })()`));
  res.cortes = CASOS.filter(c => !c[0].giro).map(([e, a, foto]) => run(`(() => { const [e, a, foto] = ${JSON.stringify([e, a, foto])};
    return [-100, 0, 70].map(v => { const d = { encuadre: { ...e, vertical: v }, aspecto: a, id: "zz" }, q = encCorte(foto ? { tipo: "foto", foto: d } : { tipo: "video", toma: d }, 0); return q && [q.izq, q.ancho]; }); })()`));
  res.sigue = [16 / 9, 4 / 3, 9 / 16].map(a => run(`(() => { const a = ${a}, e = __SIGUE__, x = { tipo: "video", ini: 3, fin: 7, toma: { encuadre: e, aspecto: a, entrada_s: 10, salida_s: 14 } };
    return [0, 0.3, 1].map(u => { const p = encPartes(x, u), q = encCorte(x, u); return [p.s, p.cx, p.cy, q.izq, q.ancho]; }); })()`));
  res.sigueLimpio = run(`[encLimpio(__SIGUE__), encFundir(__SIGUE__, { x: 10 }), encFundir({ escala: 150, x: 5, hasta: { escala: 150, x: 9 } }, { sigue: [[1, 2, 3]] }), encFundir(__SIGUE__, { sigue: null })]`);
  await pausa(); await cargar();
  sel("d1#0"); fetches.length = 0; timers.length = 0;
  res.de_partida = [!!zona(), !!fila_("Fondo"), !!boton("Quitar el encuadre"), run(`transformVideo(L.items[0], null)`)];
  mover("Ampliar", 150); mover("Horizontal", 40); res.alMomento = [enc(0), run(`transformVideo(L.items[0], null)`), run(`!!L.items[0].toma.corregido`)];
  await disparar(); res.ampliar = editar(); fetches.length = 0;
  run(`L.items[0].toma.encuadre = { escala: 150, x: 40 }; pintarInspector()`);
  boton("Ir a otro encuadre").oy.click(); await disparar(); res.mueve = editar(); res.mueveEnc = enc(0); fetches.length = 0;
  run(`L.items[0].toma.encuadre = { escala: 150, x: 40, hasta: { escala: 170, x: 40 } }; pintarInspector()`);
  mover("Horizontal", -30); await disparar(); res.alAcabar = [editar(), enc(0)]; fetches.length = 0;
  boton("Al empezar").oy.click(); mover("Horizontal", 0); await disparar(); res.alEmpezar = [editar(), enc(0)]; fetches.length = 0;
  res.efecto = run(`(() => { const x = L.items[0], a = efectoImagen(x, x.ini), b = efectoImagen(x, x.fin); return [a.u, b.u, transformVideo(x, a) !== transformVideo(x, b)]; })()`);
  // la copia que ya va encuadrada no se vuelve a encuadrar
  res.cocida = run(`[transformVideo(L.items[0], null, { dataset: { src: "corregidos/ab-encuadrada.mp4" } }), transformVideo(L.items[0], null, { dataset: { src: "corregidos/ab.mp4" } }) !== "scale(1)"]`);
  // con un recuadro hace falta otra copia; sin él, no
  res.rehace = run(`(() => { const x = L.items[0], d = x.toma; const r = [encRehace(x, {})]; d.recuadro = { archivo: "a" }; r.push(encRehace(x, {})); delete d.recuadro;
    d.encuadre = { fondo: "difuminado" }; r.push(encRehace(x, {})); return r; })()`);
  boton("Dejar quieta").oy.click(); await disparar(); fetches.length = 0;
  sel("f1#0"); fetches.length = 0; timers.length = 0;
  res.fotoFondo = !!fila_("Fondo");
  mover("Ampliar", 120); await disparar(); res.foto = editar(); fetches.length = 0;
  res.arrastra = run(`(() => { const x = { tipo: "video", toma: { encuadre: { escala: 200, giro: 5 }, aspecto: 16 / 9 } }, p = encPartes(x, 0);
    const c = encArrastra(p, 60, -25, 360), q = encPartes({ tipo: "video", toma: { encuadre: { escala: 200, giro: 5, ...c }, aspecto: 16 / 9 } }, 0);
    return { c, p: [p.s, p.cx, p.cy], q: [q.s, q.cx, q.cy], tope: encArrastra(p, 9999, 9999, 360), quieto: encArrastra(encPartes({ tipo: "video", toma: { aspecto: 16 / 9 } }, 0), 50, 50, 360) }; })()`);
  res.limpio = run(`[encLimpio({ escala: 100, x: 0, fondo: "negro" }), encLimpio({ escala: 150, hasta: { escala: 150 } }), encFundir({ escala: 150, x: 20 }, { hasta: { x: -20 } }), encFundir({ escala: 150, hasta: { escala: 200 } }, { hasta: { escala: null } })]`);
  console.log(JSON.stringify(res)); process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
""".replace("__CASOS__", json.dumps(CASOS)).replace("__SIGUE__", json.dumps(SIGUE))


@unittest.skipUnless(tj.NODE, "sin node")
class Encuadre(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ficheros = "|".join([os.path.join(WEB, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR]
                            + [os.path.join(WEB, f) for f in ("correccion.js", "zonas.js", "textos.js", "recuadro.js", "encuadre.js")])
        r = subprocess.run([tj.NODE, "-e", ARNES, ficheros], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_mismas_cuentas_que_al_exportar(self):
        for (e, a, foto), v in zip(CASOS, self.r["vistas"]):
            an, al = encuadre.imagen(a, foto)
            for u, (s, cx, cy, amplia) in zip((0, 0.3, 1), v):
                for x, y in zip(encuadre.vista(e, *encuadre.imagen_tras_fondo(e, an, al), u), (s, cx, cy)):
                    self.assertAlmostEqual(x, y, places=9, msg=(e, a, foto, u))
                self.assertAlmostEqual(amplia, 1 if foto else max(an, al), places=9)

    def test_lo_que_sigue_a_algo(self):
        """En el mismo sitio que al exportar, en horizontal y en la guía del corte vertical."""
        v = 9 / 16
        for a, vistas in zip((16 / 9, 4 / 3, 9 / 16), self.r["sigue"]):
            an, al = encuadre.imagen(a)
            for u, (s, cx, cy, izq, ancho) in zip((0, 0.3, 1), vistas):
                p = color.movida(SIGUE["sigue"], 10 + 4 * u)
                r = encuadre.vista(SIGUE, an, al, u, centro=encuadre.centro_de(a, *p))
                for x, y in zip(r, (s, cx, cy)):
                    self.assertAlmostEqual(x, y, places=9, msg=(a, u))
                if a < 1.2:
                    continue
                n, (jn, jl) = encuadre.en_formato(SIGUE, a, v), encuadre.imagen(a, False, v)
                s2, cx2, _ = encuadre.vista(n, jn, jl, u, v, encuadre.centro_de(a, *p, v))
                self.assertAlmostEqual(izq, ((cx2 - 0.5 / s2) / jn * an - cx) * s + 0.5, delta=0.004, msg=(a, u))
                self.assertAlmostEqual(ancho, 1 / s2 / jn * an * s, delta=0.004, msg=(a, u))
        self.assertEqual(self.r["sigueLimpio"], [encuadre.limpio(SIGUE), encuadre.fundir(SIGUE, {"x": 10}),
                                                 encuadre.fundir({"escala": 150, "x": 5, "hasta": {"escala": 150, "x": 9}}, {"sigue": [[1, 2, 3]]}), encuadre.fundir(SIGUE, {"sigue": None})])

    def test_se_ve_al_momento_y_se_guarda(self):
        self.assertEqual(self.r["de_partida"], [True, False, False, "scale(1)"])
        e, tr, copia = self.r["alMomento"]
        self.assertEqual(json.loads(e), {"escala": 150, "x": 40})
        self.assertIn("scale(1.500000) translate(-6.6667%, 0.0000%)", tr)
        self.assertFalse(copia)                                # no hace falta preparar nada
        self.assertEqual(len(self.r["ampliar"]), 1)
        c = self.r["ampliar"][0]
        self.assertEqual((c["accion"], c["cambios"]), ("encuadre", {"escala": 150, "x": 40}))

    def test_movimiento(self):
        self.assertEqual(self.r["mueve"][0]["cambios"], {"hasta": {"escala": 170}})
        self.assertEqual(json.loads(self.r["mueveEnc"]), {"escala": 150, "x": 40, "hasta": {"escala": 170, "x": 40}})
        cuerpos, e = self.r["alAcabar"]
        self.assertEqual(cuerpos[0]["cambios"], {"hasta": {"x": -30}})
        self.assertEqual(json.loads(e)["hasta"], {"escala": 170, "x": -30})
        cuerpos, e = self.r["alEmpezar"]
        self.assertEqual(cuerpos[0]["cambios"], {"x": None})
        self.assertEqual(json.loads(e), {"escala": 150, "hasta": {"escala": 170, "x": -30}})
        self.assertEqual(self.r["efecto"], [0, 1, True])

    def test_copias(self):
        self.assertEqual(self.r["cocida"], ["scale(1)", True])
        self.assertEqual(self.r["rehace"], [False, True, True])

    def test_fotos(self):
        self.assertTrue(self.r["fotoFondo"])
        c = self.r["foto"][0]
        self.assertEqual((c["accion"], c["cambios"]), ("foto_encuadre", {"escala": 120}))
        self.assertTrue(c["archivos"])

    def test_arrastrar(self):
        """El punto que se coge acaba donde se suelta."""
        r = self.r["arrastra"]
        (s, x0, y0), (_, x1, y1), g = r["p"], r["q"], math.radians(5)
        dx, dy = (x0 - x1) * s * 360 * 16 / 9, (y0 - y1) * s * 360
        self.assertAlmostEqual(dx * math.cos(g) - dy * math.sin(g), 60, delta=2.5)
        self.assertAlmostEqual(dx * math.sin(g) + dy * math.cos(g), -25, delta=2.5)
        self.assertEqual(r["tope"], {"x": -100, "y": -100})
        self.assertEqual(r["quieto"], {})

    def test_limpiar(self):
        self.assertEqual(self.r["limpio"], [{}, {"escala": 150}, {"escala": 150, "x": 20, "hasta": {"escala": 150, "x": -20}}, {"escala": 150, "hasta": {}}])

    def test_el_corte_vertical_es_el_que_se_exporta(self):
        """Lo que la guía deja a la vista en el visor de 16:9 es lo que sale en el vídeo vertical."""
        v = 9 / 16
        for (e, a, foto), cortes in zip((c for c in CASOS if not c[0].get("giro")), self.r["cortes"]):
            for lado, q in zip((-100, 0, 70), cortes):
                if foto:
                    self.assertIsNone(q)
                    continue
                if e.get("fondo") == "difuminado":
                    continue
                n = encuadre.en_formato({**e, "vertical": lado}, a, v, foto)
                (an, al), (jn, jl) = encuadre.imagen(a, foto), encuadre.imagen(a, foto, v)
                s, cx, _ = encuadre.vista(e, an, al)
                s2, cx2, _ = encuadre.vista(n, jn, jl, 0.0, v)
                izq, ancho = (0.5 + (cx2 - 0.5 / s2) / jn), 1 / s2 / jn                           # en partes de la imagen
                self.assertAlmostEqual(q[0], ((izq - 0.5) * an - cx) * s + 0.5, delta=0.004, msg=(e, a, lado))
                self.assertAlmostEqual(q[1], ancho * an * s, delta=0.004, msg=(e, a, lado))


if __name__ == "__main__":
    unittest.main()
