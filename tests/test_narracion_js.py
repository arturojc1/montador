"""narracion.js (la voz en off en la línea y en el inspector), en node con el DOM de mentira del inspector. Se salta si no hay node."""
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
const mover = (etq, v) => { const r = fila(etq).children[1]; r.value = String(v); r.oy.input(); };
const pedidas = op => fetches.map(f => f[1] && f[1].body ? [String(f[0]), JSON.parse(f[1].body)] : [String(f[0])]).filter(f => f[0].includes(op));
const res = {};
(async () => {
  await pausa(); await cargar();
  sel("d1#0"); fetches.length = 0; timers.length = 0;
  res.sin = [!!seccion("Voz en off"), !!boton("Grabar"), !!fila("Volumen de la voz")];
  const l = linea(), tm = l.segmentos[0].tomas[0];
  tm.narracion = { archivo: "v.wav", dura_s: 3, desde_s: 0.5 }; tm.narracion_audio = "audio/voz-1.mp3"; tm.narracion_largo_s = 6;
  const recargar = async () => { datosLinea = JSON.parse(JSON.stringify(l)); await run(`cargarLinea(null, st.seqNav)`); };
  await recargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  const x0 = run(`L.items[0].ini`);
  res.ini = x0; res.lista = run(`narLista().map(v => [v.a, v.b, v.src])`);
  res.bajada = run(`[0.2, 1, 3.6].map(s => narBajada(${x0} + s))`);
  res.ondas = run(`narOndas(L.items[0].seg)`);
  mover("Empieza a los", 1); await disparar(); res.desde = editar(); fetches.length = 0;
  await recargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  mover("Quitar del principio", 1); await disparar(); res.entrada = editar(); fetches.length = 0;
  await recargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  const duck = fila("Música").children[1]; duck.value = "0"; duck.oy.change(); await pausa(); res.duck = editar(); fetches.length = 0;
  await recargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  boton("Quitar").oy.click(); await pausa(); res.quitar = editar(); fetches.length = 0;
  // cómo suena, con un <audio> de mentira
  await recargar();
  res.suena = run(`(() => { const a = { dataset: {}, paused: true, readyState: 4, seeking: false, currentTime: 0, volume: 1, muted: false, play() { this.paused = false; return Promise.resolve(); }, pause() { this.paused = true; } };
    const viejo = document.querySelector; document.querySelector = s => s === "#lin-narracion" ? a : viejo(s);
    const r = [], x0 = L.items[0].ini, ver = s => { const v = narAlPintar(x0 + s); r.push([v, a.paused, Math.round(a.currentTime * 100) / 100, Math.round(a.volume * 100) / 100]); };
    L.jugando = true; L.arranque = null; ver(0.1); ver(1.5); a.currentTime = 1.5; ver(1.6); a.currentTime = 2; ver(1.7); ver(3.9);
    L.pistas.a1.silencio = true; ver(2); L.pistas.a1.silencio = false; L.jugando = false; ver(2); L.jugando = true; a.pause(); ver(-0.2); ver(3.6); a.ended = true; a.duration = 3; a.paused = true; ver(3.4); ver(1); a.ended = false; a.paused = false; a.currentTime = 3.9; ver(3.8); ver(3.9); L.items[0].toma.narracion.desde_s = 6; NAR.sucia = true; ver(4); ver(4.6); document.querySelector = viejo; return r; })()`);
  sel("f1#0"); res.enFotos = !!seccion("Voz en off"); sel("d1#0", "d1#1"); res.enVarios = !!seccion("Voz en off");
  res.desdeCabezal = run(`(() => { const x = L.items[0]; return [narDesde(x, x.ini + 1.2342), narDesde(x, x.fin + 1)]; })()`);
  console.log(JSON.stringify(res)); process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(tj.NODE, "sin node")
class Narracion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ficheros = "|".join([os.path.join(WEB, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR] + [os.path.join(WEB, f) for f in ("correccion.js", "textos.js", "narracion.js")])
        r = subprocess.run([tj.NODE, "-e", ARNES, ficheros], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_donde_suena(self):
        r = self.r
        (a, b, src), = r["lista"]
        self.assertEqual([round(a - r["ini"], 3), round(b - r["ini"], 3)], [0.5, 3.5])
        self.assertTrue(src.endswith("audio/voz-1.mp3"))
        self.assertEqual(r["bajada"][0], 1)
        self.assertAlmostEqual(r["bajada"][1], 10 ** (-14 / 20), places=6)
        self.assertEqual(r["bajada"][2], 1)
        self.assertAlmostEqual(r["ondas"][0][1] - r["ondas"][0][0], b - a, places=6)

    def test_reproducir(self):
        """Arranca medio segundo antes, en silencio; luego suena, corrige la deriva grande y no la pequeña, y se calla al acabar."""
        s = self.r["suena"]
        self.assertEqual(s[0], [0, False, 0, 0])          # a 0,4 s de sonar: ya en marcha, sin oírse
        self.assertEqual(s[1], [1, False, 1.5, 1])
        self.assertEqual(s[2][2], 1.5)
        self.assertEqual(s[3][2], 1.7)
        self.assertEqual(s[4][:2], [0, True])
        self.assertEqual(s[5][0], 0)
        self.assertTrue(s[6][1])
        self.assertEqual(s[7][:3], [0, True, 0])            # aún no toca: preparada en su entrada
        self.assertEqual((s[8][0], s[8][1]), (0, False))    # recién acabada: sigue un momento, callada
        self.assertTrue(s[9][1])                            # la grabación se ha acabado: no se reinicia
        self.assertEqual(s[10][1:3], [False, 1.0])          # se vuelve atrás: suena otra vez
        self.assertTrue(s[11][1])                           # acabada del todo: parada
        self.assertEqual(s[13][2], s[11][2])                # recién parada no se mueve
        self.assertEqual(s[14][1:3], [True, 0])             # y al rato, en su sitio para la siguiente

    def test_ajustes(self):
        r = self.r
        self.assertEqual(r["sin"][:2], [True, True])
        self.assertEqual((r["desde"][0]["accion"], r["desde"][0]["cambios"]), ("narracion", {"desde_s": 1}))
        self.assertEqual(r["entrada"][0]["cambios"], {"entrada_s": 1, "dura_s": 2})
        self.assertEqual(r["duck"][0]["cambios"], {"duck_db": 0})
        self.assertTrue(r["quitar"][0]["quitar"])
        self.assertEqual((r["enFotos"], r["enVarios"]), (True, False))
        self.assertEqual(r["desdeCabezal"], [1.234, 0])


if __name__ == "__main__":
    unittest.main()
