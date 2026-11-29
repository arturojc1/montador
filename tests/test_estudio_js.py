"""estudio.js en node, con un DOM de mentira: un guardado no marca «guardado» si se editó mientras tanto.

Se salta si no hay node.
"""
import os, shutil, subprocess, sys, unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(RAIZ, "montador", "estudio_web", "estudio.js")
NODE = shutil.which("node")

ARNES = r"""
const fs = require("fs"), vm = require("vm");
// Un objeto «comodín»: cualquier propiedad, llamada o construcción devuelve otro comodín.
function U() {
  const guardado = {};
  return new Proxy(function () {}, {
    get(t, k) {
      if (k in guardado) return guardado[k];
      if (k === Symbol.toPrimitive) return () => 0;
      if (k === Symbol.iterator) return function* () {};
      if (k === "then") return undefined;
      if (k === "length") return 0;
      return (guardado[k] = U());
    },
    set(t, k, v) { guardado[k] = v; return true; },
    apply() { return U(); },
    construct() { return U(); },
  });
}
// fetch que se resuelve a mano: cada petición queda en `pendientes`.
const pendientes = [];
function fetch(ruta, op) {
  return new Promise(res => pendientes.push({ ruta, op, responder: d => res({ status: 200, json: async () => d }) }));
}
const ctx = vm.createContext({
  document: U(), window: U(), location: { hash: "" }, fetch, confirm: () => true,
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, Date, Math, JSON, Promise, Map, Set, Array, Object,
  Number, String, Infinity, Symbol,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
async function responder(trozo, d) {
  for (let i = 0; i < 50 && !pendientes.some(p => p.ruta.includes(trozo)); i++) await esperar();
  const i = pendientes.findIndex(p => p.ruta.includes(trozo));
  if (i < 0) throw new Error("sin petición a " + trozo);
  pendientes.splice(i, 1)[0].responder(d);
  for (let k = 0; k < 20; k++) await esperar();
}
const res = {};
(async () => {
  for (let k = 0; k < 20; k++) await esperar();     // que iniciar() termine o falle con el DOM de mentira
  pendientes.length = 0;

  // --- Escenas ---
  for (const editar of [false, true]) {
    run(`E.sid = "s1"; E.datos = {}; E.trozos = []; E.guardando = false; marcarGuardado("x", true);`);
    const p = run(`guardarEscenas()`);
    if (editar) run(`tocado()`);
    await responder("/api/segmento/s1", { trozos: [] });
    await p;
    res["escenas_" + editar] = run(`E.sucio`);
  }

  // --- Fotos ---
  for (const editar of [false, true]) {
    run(`P.sid = "f1"; P.datos = { candidatas: [] }; P.porNombre = new Map(); P.fotos = ["a.jpg"]; P.final = "a.jpg"; P.cpf = 2;
         P.guardando = false; marcarFotos("x", true);`);
    const p = run(`guardarFotos()`);
    if (editar) run(`P.cpf = 3; tocadoFotos()`);
    await responder("/api/fotos/f1", { avisos: [] });
    await p;
    res["fotos_" + editar] = run(`[P.sucio, P.cpf]`);
  }

  // --- Música ---
  for (const editar of [false, true]) {
    run(`M.sid = "s1"; M.cancion = "C"; M.ini = 0; M.fin = 4; M.guardando = false;
         M.datos = { segmentos: {}, canciones: [{ cancion: "C", compases: [0, 2, 4, 6, 8] }] };
         marcarMusica("x", true);`);
    const p = run(`guardarMusica()`);
    if (editar) run(`M.ini = 2; M.fin = 8; M.ediciones++; marcarMusica("Tramo sin guardar", true)`);
    await responder("/api/musica/s1", { cancion: "C", inicio_s: 0, fin_s: 4, avisos: [] });
    for (const q of pendientes.splice(0)) q.responder({ segmentos: [] });   // cargarProyecto
    await p;
    res["musica_" + editar] = run(`[M.sucio, M.ini, M.fin]`);
  }

  // --- Frases ---
  for (const editar of [false, true]) {
    run(`globalThis.f = { id: "fr1", inicio_s: 1, fin_s: 2, _ini: 1.5, _fin: 2, _lead: 0.25, _cola: 0.25,
                          _sucia: true, _el: document, estado: "propuesta" };
         F.frases = [f]; F.guardando = new Set();`);
    const p = run(`guardarFrase(f)`);
    if (editar) run(`limiteFrase(f, "inicio_s", 1.7)`);
    await responder("/api/frases/fr1", { frase: { estado: "propuesta", inicio_s: 1.5, fin_s: 2 } });
    await p;
    res["frases_" + editar] = run(`[f._sucia, f._ini, f.inicio_s]`);
  }
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(NODE, "no hay node")
class TestGuardadoConEdicionesEnCurso(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run([NODE, "-e", ARNES, "--", JS], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        import json
        cls.res = json.loads(r.stdout.strip().splitlines()[-1])

    def test_escenas(self):
        self.assertIs(self.res["escenas_false"], False)
        self.assertIs(self.res["escenas_true"], True)

    def test_fotos(self):
        self.assertEqual(self.res["fotos_false"], [False, 2])
        self.assertEqual(self.res["fotos_true"], [True, 3])

    def test_musica_no_pisa_el_tramo_nuevo(self):
        self.assertEqual(self.res["musica_false"], [False, 0, 4])
        self.assertEqual(self.res["musica_true"], [True, 2, 8])

    def test_frases_no_pisa_los_limites_nuevos(self):
        self.assertEqual(self.res["frases_false"], [False, 1.5, 1.5])
        self.assertEqual(self.res["frases_true"], [True, 1.7, 1.5])


if __name__ == "__main__":
    unittest.main()
