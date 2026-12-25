"""La página hace con el volumen con puntos y la música a medida la misma cuenta que el motor, y los gestos de la línea de volumen."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import test_estudio_js as tj  # noqa: E402
from montador import a_medida, volumen  # noqa: E402

WEB = os.path.join(tj.RAIZ, "montador", "estudio_web")
PUNTOS = [[2, 0], [4, -12], [5, -30], [6, 6]]
ARNES = tj.ARNES_INSPECTOR[:tj.ARNES_INSPECTOR.index("const tituloSec")] + r"""
(async () => {
  await pausa(); await cargar();
  const res = {}, P = JSON.stringify(PUNTOS);
  res.db = run(`[0, 2, 3, 4, 4.5, 5, 6, 9].map(s => volDb(${P}, s))`);
  res.gana = run(`[volPunto(null, 3), volPunto([], 3), volPunto(${P}, 5), volPunto(${P}, 4)]`);
  res.toma = run(`[12, 13].map(s => volumenToma({ ancla: "apertura", entrada_s: 10, salida_s: 20, velocidad: 2, volumen_puntos: [[12, 0], [14, -20]] }, s))`);
  res.ambiente = run(`gananciaAmbiente({ entrada_s: 10, nivel_db: 0, velocidad: 2, volumen_puntos: [[12, 0], [14, -20]] }, 2, 6, 1)`);
  // un punto por encima de 0: como un <audio> no pasa de su volumen, baja todo lo demás
  res.sube = run(`(() => { const d = L.datos; L.datos = { segmentos: [{ musica: { puntos: [[0, 6]] } }] }; const r = [mezGanancia("musica"), mezGanancia("voz")]; L.datos = d; return r; })()`);
  res.trozos = run(`(() => { Object.assign(M, { ini: 1, fin: 50, saltos: [[20, 5], [30, 40]] }); const r = trozosMusica(); return [r, sinRepetir(r)]; })()`);
  res.leer = run(`["1:30", "90", "1:30,5", " 2:05.5 s", "", "x", "1:2:3"].map(leerDuracion)`);
  res.campos = run(`CAMPOS.includes("volumen_puntos")`);
  // los gestos: una caja de 100 px de ancho y 36 de alto (1 dB por píxel) que abarca de 0 a 10 s
  run(`var guardado = [], caja = { getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 36 }), append() {}, querySelectorAll: () => [] };
    var b = { classList: { add() {}, remove() {} }, style: {} }, punto = null;
    b._vol = { a: 0, z: 10, puntos: [], caja, linea: { setAttribute() {} }, cambia() {}, guardar(p) { guardado.push(JSON.parse(JSON.stringify(p))); return true; } };
    volPintar = () => {}; volNumero = () => {}; EDL.ocupado = false;
    var ev = (x, y, t, k, mas) => ({ clientX: x, clientY: y, timeStamp: t, buttons: 0, shiftKey: false, ...mas,
      target: { closest: q => q === ".tl-vol-p" ? (k == null ? null : { dataset: { k: String(k) } }) : q === ".tl-mus-asa" ? null : b } });`);
  res.lejos = run(`volPulsar(ev(50, 30, 0))`);
  run(`volPulsar(ev(20, 6, 1000)); volSoltar(true)`);                                      // un punto en 2 s, donde está la línea
  run(`volPulsar(ev(50, 7, 2000)); volMover(ev(60, 19, 2100)); volSoltar(true)`);        // otro en 5 s, a 6 s y 12 dB menos
  run(`volPulsar(ev(60, 18, 3000, 1)); volMover(ev(0, 18, 3100)); volSoltar(true)`);      // no adelanta al de antes
  run(`volPulsar(ev(20, 18, 4000, 1)); volMover(ev(20, 28, 4100, 1, { shiftKey: true })); volSoltar(true)`);      // Mayús: más fino
  run(`volPulsar(ev(20, 18, 5000, 1)); volMover(ev(90, 90, 5100)); volSoltar(false)`);    // cancelado
  res.trasCancelar = run(`JSON.parse(JSON.stringify(b._vol.puntos))`);
  run(`volPulsar(ev(20, 6, 6000, 0)); volSoltar(true); volPulsar(ev(20, 6, 6200, 0)); volSoltar(true)`);      // doble clic: fuera
  res.guardado = run(`guardado`);
  console.log(JSON.stringify(res)); process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
""".replace("PUNTOS", json.dumps(PUNTOS), 1)


@unittest.skipUnless(tj.NODE, "sin node")
class Pagina(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ficheros = "|".join([os.path.join(WEB, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR, os.path.join(WEB, "volumen.js")])
        p = subprocess.run([tj.NODE, "-e", ARNES, ficheros], capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr[-3000:]
        cls.r = json.loads(p.stdout.strip().splitlines()[-1])

    def casi(self, a, b):
        self.assertEqual(len(a), len(b))
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, places=6)

    def test_misma_cuenta_que_el_motor(self):
        self.casi(self.r["db"], [volumen.en(PUNTOS, s) for s in (0, 2, 3, 4, 4.5, 5, 6, 9)])
        self.casi(self.r["gana"], [1, 1, 0, 10 ** (-12 / 20)])
        self.casi(self.r["toma"], [1, 10 ** (-10 / 20)])
        self.casi([self.r["ambiente"]], [10 ** (-20 / 20)])
        self.casi(self.r["sube"], [10 ** (-6 / 20)] * 2)
        with open(os.path.join(WEB, "volumen.js"), encoding="utf-8") as f:
            self.assertIn(f"MIN: {volumen.MIN_DB:g}, MAX: {volumen.MAX_DB:g}", f.read())

    def test_mismos_trozos(self):
        partes, juntas = self.r["trozos"]
        self.assertEqual([tuple(p) for p in partes], a_medida.trozos(1, 50, [[20, 5], [30, 40]]))
        self.assertEqual(juntas, [[1, 30], [40, 50]])
        with open(tj.JS, encoding="utf-8") as f:
            self.assertIn(f"const CRUCE_S = {a_medida.CRUCE_S:g};", f.read())

    def test_duracion_escrita(self):
        self.assertEqual(self.r["leer"], [90, 90, 90.5, 125.5, None, None, None])

    def test_guardar_escenas_no_se_lleva_los_puntos(self):
        self.assertTrue(self.r["campos"])

    def test_gestos(self):
        self.assertFalse(self.r["lejos"])
        g = self.r["guardado"]
        self.assertEqual(g[0], [[2, 0]])
        self.assertEqual(g[1], [[2, 0], [6, -12]])
        self.assertEqual(g[2], [[2, 0], [2.05, -12]])
        self.assertEqual(g[3], [[2, 0], [2.05, -14]])
        self.assertEqual(self.r["trasCancelar"], g[3])
        self.assertEqual(g[4:], [[[2.05, -14]]])


if __name__ == "__main__":
    unittest.main()
