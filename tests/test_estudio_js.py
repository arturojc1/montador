"""estudio.js en node, con un DOM de mentira: un guardado no marca «guardado» si se editó mientras tanto.

Se salta si no hay node.
"""
import os, re, shutil, subprocess, sys, unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS_ORDENES = os.path.join(RAIZ, "montador", "estudio_web", "ordenes.js")
JS_ESTUDIO = os.path.join(RAIZ, "montador", "estudio_web", "estudio.js")
JS_PANEL = os.path.join(RAIZ, "montador", "estudio_web", "claude_panel.js")


def _estudio_con_ordenes():
    """estudio.js registra sus órdenes en ordenes.js y usa claude_panel.js (que el HTML carga antes): para los arneses, van en un solo fichero."""
    import atexit, tempfile
    carpeta = tempfile.mkdtemp(prefix="estudio_js_")
    atexit.register(shutil.rmtree, carpeta, True)
    ruta = os.path.join(carpeta, "estudio.js")
    with open(ruta, "w", encoding="utf-8") as sal:
        for f in (JS_ORDENES, JS_PANEL, JS_ESTUDIO):
            with open(f, encoding="utf-8") as ent:
                sal.write(ent.read() + "\n")
    return ruta


JS = _estudio_con_ordenes()
JS_COMPILAR = os.path.join(RAIZ, "montador", "estudio_web", "compilar.js")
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
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, performance, Date, Math, JSON, Promise, Map, Set, Array, Object,
  Number, String, Infinity, Symbol,
});
ctx.window.__TAURI__ = undefined;     // modo web: un comodín sería «función» y parecería la app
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
    run(`E.rev = "r0"; E.sid = "s1"; E.datos = {}; E.trozos = []; E.guardando = false; marcarGuardado("x", true);`);
    const p = run(`guardarEscenas()`);
    if (editar) run(`tocado()`);
    await responder("/api/segmento/s1", { trozos: [] });
    await p;
    res["escenas_" + editar] = run(`E.sucio`);
  }

  // --- Fotos ---
  for (const editar of [false, true]) {
    run(`P.rev = "r0"; P.sid = "f1"; P.datos = { candidatas: [] }; P.porNombre = new Map(); P.fotos = ["a.jpg"]; P.final = "a.jpg"; P.cpf = 2;
         P.guardando = false; marcarFotos("x", true);`);
    const p = run(`guardarFotos()`);
    if (editar) run(`P.cpf = 3; tocadoFotos()`);
    await responder("/api/fotos/f1", { avisos: [] });
    await p;
    res["fotos_" + editar] = run(`[P.sucio, P.cpf]`);
  }

  // --- Música ---
  for (const editar of [false, true]) {
    run(`M.rev = "r0"; M.sid = "s1"; M.cancion = "C"; M.ini = 0; M.fin = 4; M.guardando = false;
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
         F.rev = "r0"; F.frases = [f]; F.guardando = new Set();`);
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


ARNES_TRANSPORTE = r"""
const fs = require("fs"), vm = require("vm");
const enApp = process.argv[process.argv.length - 2] === "app";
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
const invocaciones = [], peticiones = [];
async function fetch(ruta, op) { peticiones.push({ ruta, op }); return { status: 200, json: async () => ({ web: true }) }; }
const window = U();
window.__MONTADOR_MEDIOS__ = undefined;     // sin definir, como en el navegador (un comodín sería verdadero)
window.__TAURI__ = enApp
  ? { core: { invoke: async (nombre, a) => { invocaciones.push({ nombre, a }); return { estado: 200, cuerpo: { app: true } }; } } }
  : undefined;
const ctx = vm.createContext({
  document: U(), window, location: { hash: "" }, fetch, confirm: () => true, URLSearchParams,
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, performance, Date, Math, JSON, Promise, Map, Set, Array, Object,
  Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
(async () => {
  for (let k = 0; k < 20; k++) await esperar();
  invocaciones.length = 0; peticiones.length = 0;
  const res = {};
  res.en_app = run(`EN_APP`);
  res.url = run(`url("proxies/A B.mp4")`);
  window.__MONTADOR_MEDIOS__ = "http://127.0.0.1:5000/k/";
  res.url_plan_b = run(`url("proxies/a b.mp4")`);
  window.__MONTADOR_MEDIOS__ = undefined;
  res.ruta = run(`[
    rutaAOp("GET", "/api/segmento/dia%201"),
    rutaAOp("POST", "/api/segmento/dia1/vista", { trozos: [] }),
    rutaAOp("POST", "/api/segmento/dia1", { trozos: [1] }),
    rutaAOp("GET", "/api/frases?segmento=s1"),
    rutaAOp("POST", "/api/frases/f%2F1", { a: 1 }),
    rutaAOp("POST", "/api/musica/ajustar", { cancion: "x" }),
    rutaAOp("POST", "/api/musica/s1", { b: 2 }),
    rutaAOp("GET", "/vistas/f1.jpg"),
    rutaAOp("GET", "/api/nada"),
    rutaAOp("DELETE", "/api/proyecto"),
    rutaAOp("POST", "/api/editar", { accion: "voz", refs: ["a"], on: true }),
    rutaAOp("POST", "/api/deshacer", { forzar: true }),
    rutaAOp("GET", "/api/previa"),
  ]`);
  res.pedir = await run(`pedir("GET", "/api/proyecto")`);
  res.pedir404 = await run(`pedir("GET", "/api/nada")`);
  res.invocaciones = invocaciones;
  res.peticiones = peticiones;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _transporte(modo):
    import json
    r = subprocess.run([NODE, "-e", ARNES_TRANSPORTE, "--", modo, JS], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestTransporte(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _transporte("app")
        cls.web = _transporte("web")

    def test_ruta_a_op(self):
        r = self.app["ruta"]
        self.assertEqual(r[0], {"op": "segmento", "args": {"sid": "dia 1"}})
        self.assertEqual(r[1], {"op": "vista", "args": {"sid": "dia1", "trozos": []}})
        self.assertEqual(r[2], {"op": "guardar", "args": {"sid": "dia1", "trozos": [1]}})
        self.assertEqual(r[3], {"op": "frases", "args": {"segmento": "s1"}})
        self.assertEqual(r[4], {"op": "frase", "args": {"fid": "f/1", "cuerpo": {"a": 1}}})
        self.assertEqual(r[5], {"op": "ajustar", "args": {"cuerpo": {"cancion": "x"}}})
        self.assertEqual(r[6], {"op": "tramo", "args": {"sid": "s1", "cuerpo": {"b": 2}}})
        self.assertEqual(r[7], {"op": "vista_foto", "args": {"fid": "f1"}})
        self.assertIsNone(r[8])
        self.assertIsNone(r[9])

    def test_rutaAOp_editar_deshacer_previa(self):
        r = self.app["ruta"]
        self.assertEqual(r[10], {"op": "editar", "args": {"accion": "voz", "refs": ["a"], "on": True}})
        self.assertEqual(r[11], {"op": "deshacer", "args": {"forzar": True}})
        self.assertEqual(r[12], {"op": "previa_al_dia", "args": {}})

    def test_app_usa_invoke(self):
        self.assertIs(self.app["en_app"], True)
        self.assertEqual(self.app["invocaciones"], [{"nombre": "api", "a": {"op": "proyecto", "args": {}}}])
        self.assertEqual(self.app["pedir"], {"status": 200, "d": {"app": True}})
        self.assertEqual(self.app["peticiones"], [])

    def test_app_ruta_desconocida_es_404(self):
        self.assertEqual(self.app["pedir404"], {"status": 404, "d": {"errores": ["ruta desconocida"]}})

    def test_url_en_app(self):
        self.assertEqual(self.app["url"], "montaje://localhost/proxies/A%20B.mp4")

    def test_url_plan_b_se_lee_al_llamar(self):
        self.assertEqual(self.app["url_plan_b"], "http://127.0.0.1:5000/k/proxies/a%20b.mp4")
        self.assertEqual(self.web["url_plan_b"], "/proxies/a%20b.mp4")

    def test_web_sigue_con_fetch(self):
        self.assertIs(self.web["en_app"], False)
        self.assertEqual(self.web["url"], "/proxies/A%20B.mp4")
        self.assertEqual(self.web["invocaciones"], [])
        self.assertEqual(self.web["pedir"], {"status": 200, "d": {"web": True}})
        self.assertEqual(self.web["peticiones"][0], {"ruta": "/api/proyecto", "op": {"method": "GET", "headers": {}}})


ARNES_TEMA = r"""
const fs = require("fs"), vm = require("vm");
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
async function fetch() { return { status: 200, json: async () => ({}) }; }
const almacen = {}, oyentes = [], eventos = [];
const localStorage = { getItem: k => (k in almacen ? almacen[k] : null), setItem: (k, v) => { almacen[k] = String(v); } };
const document = U();
document.documentElement = { dataset: {}, style: { setProperty() {} } };
document.dispatchEvent = ev => { eventos.push(ev.type); };
const window = U();
window.__TAURI__ = undefined;
let oscuro = false;
window.matchMedia = () => ({ get matches() { return oscuro; }, addEventListener: (t, f) => oyentes.push(f) });
const ctx = vm.createContext({
  document, window, localStorage, location: { hash: "" }, fetch, confirm: () => true, CustomEvent,
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, performance, Date, Math, JSON, Promise, Map, Set, Array, Object,
  Number, String, Infinity, Symbol,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
(async () => {
  for (let k = 0; k < 20; k++) await esperar();
  const res = {}, d = document.documentElement.dataset;
  run(`aplicarTema("oscuro")`);
  res.oscuro = [d.tema, almacen["estudio.tema"]];
  oscuro = true; run(`aplicarTema("sistema")`);
  res.sistema_oscuro = [d.tema, almacen["estudio.tema"]];
  oscuro = false; for (const f of oyentes) f();            // «sistema» sigue el ajuste del sistema al cambiar
  res.sigue = d.tema;
  run(`aplicarTema("claro")`);
  oscuro = true; for (const f of oyentes) f();             // con «claro» el cambio del sistema no cuenta
  res.claro_fijo = d.tema;
  run(`aplicarTema("raro")`);
  res.invalido = d.tema;
  res.eventos = eventos.filter(e => e === "tema-cambiado").length > 0;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(NODE, "no hay node")
class TestTema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import json
        r = subprocess.run([NODE, "-e", ARNES_TEMA, "--", JS], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.res = json.loads(r.stdout.strip().splitlines()[-1])

    def test_oscuro_se_aplica_y_se_guarda(self):
        self.assertEqual(self.res["oscuro"], ["oscuro", "oscuro"])

    def test_sistema_sigue_matchmedia(self):
        self.assertEqual(self.res["sistema_oscuro"], ["oscuro", "sistema"])

    def test_sistema_sigue_los_cambios_del_sistema(self):
        self.assertEqual(self.res["sigue"], "claro")
        self.assertEqual(self.res["claro_fijo"], "claro")

    def test_tema_desconocido_cae_en_sistema(self):
        self.assertEqual(self.res["invalido"], "oscuro")   # el sistema decía oscuro

    def test_emite_tema_cambiado(self):
        self.assertTrue(self.res["eventos"])


ARNES_APP = r"""
const fs = require("fs"), vm = require("vm");
const enApp = process.argv[process.argv.length - 3] === "app";
const conProyecto = process.argv[process.argv.length - 2] === "proyecto";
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
const invocaciones = [], oyentes = {}, teclas = [];
async function fetch() { return { status: 200, json: async () => ({ segmentos: [] }) }; }
const els = {};
const document = U();
document.querySelector = sel => els[sel] || (els[sel] = U());
document.addEventListener = (tipo, f) => { if (tipo === "keydown") teclas.push(f); };
const window = U();
const ruedas = [];
window.addEventListener = (tipo, f) => { if (tipo === "wheel") ruedas.push(f); };
window.__MONTADOR_MEDIOS__ = undefined;
const ESTADO = { tema: "oscuro", generacion: 7, proyecto: conProyecto ? "/v/Picos/montaje" : null,
                 recientes: [{ ruta: "/v/Picos/montaje", nombre: "Picos" }, { ruta: "/v/Suiza/montaje", nombre: "Suiza" }] };
window.__TAURI__ = enApp ? {
  core: { invoke: async (nombre, a) => {
    invocaciones.push({ nombre, a });
    if (nombre === "estado_app") return ESTADO;
    if (nombre === "fijar_zoom") return a.factor;
    if (nombre === "api") return { estado: 200, cuerpo: { segmentos: [], titulo: "Picos" } };
    return null;
  } },
  event: { listen: async (nombre, f) => { const antes = oyentes[nombre]; oyentes[nombre] = ev => { if (antes) antes(ev); return f(ev); }; return () => {}; } },
} : undefined;
const temas = [];
class HTMLElement { constructor(escribe) { this.isContentEditable = false; this.escribe = escribe; } matches() { return this.escribe; } }
const ctx = vm.createContext({
  HTMLElement, document, window, location: { hash: "" }, fetch, confirm: () => true, URLSearchParams,
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, performance, Date, Math, JSON, Promise, Map, Set, Array, Object,
  Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const res = {};
  res.tema = run(`TEMA.modo`);
  res.inicio_visible = els["#inicio"] ? els["#inicio"].hidden === false : false;
  res.pidio_proyecto = invocaciones.some(i => i.nombre === "api" && i.a.op === "proyecto");
  res.recientes_pintados = run(`(st.recientes || []).map(r => r.nombre)`);

  // hayCambiosSinGuardar() refleja sucia(st.pestana)
  res.sucia = run(`[
    (st.pestana = "escenas", st.esc.sucio = true, hayCambiosSinGuardar()),
    (st.esc.sucio = false, hayCambiosSinGuardar()),
    (st.pestana = "fotos", st.fot.sucio = true, hayCambiosSinGuardar()),
    (st.pestana = "linea", hayCambiosSinGuardar()),
    (st.pestana = null, hayCambiosSinGuardar()),
  ]`);
  run(`st.fot.sucio = false`);

  // el evento proyecto-cambiado muestra la barra
  const barra = els["#aviso-fuera"] || (els["#aviso-fuera"] = U());
  barra.hidden = true;
  res.oyente = typeof oyentes["proyecto-cambiado"] === "function";
  if (res.oyente) oyentes["proyecto-cambiado"]({ payload: null });
  res.barra_visible = barra.hidden === false;

  // Ctrl+2 cambia a Frases solo en la app
  run(`st.pestana = "escenas"`);
  const ev = { ctrlKey: true, metaKey: false, altKey: false, shiftKey: false, key: "2", target: null,
               preventDefault() { this.prevenido = true; }, stopPropagation() {} };
  for (const f of teclas) f(ev);
  for (let k = 0; k < 10; k++) await esperar();
  res.ctrl2 = run(`st.pestana`);
  // …pero no mientras se escribe en un campo (spec §7)
  run(`st.pestana = "escenas"`);
  for (const [escribe, destino] of [[true, "campo"], [false, "boton"]]) {
    run(`st.pestana = "escenas"`);
    const ev2 = { ctrlKey: true, metaKey: false, altKey: false, shiftKey: false, key: "2", target: new HTMLElement(escribe),
                  preventDefault() {}, stopPropagation() {} };
    for (const f of teclas) f(ev2);
    for (let k = 0; k < 10; k++) await esperar();
    res["ctrl2_" + destino] = run(`st.pestana`);
  }

  // zoom de toda la interfaz: Ctrl+rueda fuera de la línea de tiempo, Ctrl+0, Ctrl+= y nada al escribir
  let desde = invocaciones.length;
  const zooms = () => invocaciones.slice(desde).filter(i => i.nombre === "fijar_zoom").map(i => i.a.factor);
  const rueda = (dy, dentro) => { const e = { ctrlKey: true, metaKey: false, deltaY: dy, prevenido: false,
    target: { closest: sel => (dentro && sel === "#tl-scroll" ? {} : null) }, preventDefault() { this.prevenido = true; } };
    for (const f of ruedas) f(e); return e; };
  const tecla = (key, target) => { const e = { ctrlKey: true, metaKey: false, altKey: false, shiftKey: false, key, target,
    preventDefault() { this.prevenido = true; }, stopPropagation() {} }; for (const f of teclas) f(e); return e; };
  const asentar = async () => { for (let k = 0; k < 10; k++) await esperar(); };
  run(`ZOOM.actual = 1`);
  const r1 = rueda(-100, false); await asentar();
  res.zoom_rueda = zooms();
  res.zoom_rueda_prevenida = r1.prevenido;
  rueda(100, true); await asentar();
  res.zoom_rueda_en_linea = zooms();
  rueda(100, false); await asentar();
  res.zoom_rueda_alejar = zooms();
  tecla("0", null); await asentar();
  res.zoom_ctrl0 = zooms();
  tecla("+", null); await asentar();
  tecla("-", null); tecla("-", null); await asentar();
  res.zoom_teclas = zooms().slice(3);
  const n0 = invocaciones.length;
  tecla("0", new HTMLElement(true)); await asentar();
  res.zoom_escribiendo = invocaciones.length - n0;
  run(`ZOOM.actual = 2`); desde = invocaciones.length;
  rueda(-100, false); await asentar();
  res.zoom_tope = zooms();
  run(`ZOOM.actual = 1`);

  // cada llamada a la API lleva la generación que dio estado_app; tras cerrarPagina() ya no se llama
  res.generaciones = invocaciones.filter(i => i.nombre === "api").map(i => i.a.generacion);
  if (enApp) {
    run(`cerrarPagina()`);
    const n = invocaciones.length;
    res.tras_cerrar = await run(`pedir("GET", "/api/proyecto")`);
    res.tras_cerrar_invoca = invocaciones.length > n;
  }

  // pregunta de Rust antes de cerrar: responde con lo que haya sin guardar
  invocaciones.length = 0;
  run(`st.pestana = "escenas"; st.esc.sucio = true`);
  if (enApp) await run(`responderCambios(7, false)`);
  res.respuesta = invocaciones.filter(i => i.nombre === "cambios_respuesta").map(i => i.a);
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _app(modo, proyecto):
    import json
    r = subprocess.run([NODE, "-e", ARNES_APP, "--", modo, proyecto, JS], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestApp(unittest.TestCase):
    """Lo propio de la app de escritorio: cambios sin guardar, cambios de fuera, Ctrl+1…5 e inicio sin proyecto."""

    @classmethod
    def setUpClass(cls):
        cls.app = _app("app", "proyecto")
        cls.inicio = _app("app", "sin")
        cls.web = _app("web", "sin")

    def test_zoom_de_la_interfaz_con_ctrl_rueda_y_teclas(self):
        a = self.app
        self.assertEqual(a["zoom_rueda"], [1.1])
        self.assertTrue(a["zoom_rueda_prevenida"])
        self.assertEqual(a["zoom_rueda_en_linea"], [1.1])      # sobre #tl-scroll no se pide nada más
        self.assertEqual(a["zoom_rueda_alejar"], [1.1, 1.0])
        self.assertEqual(a["zoom_ctrl0"], [1.1, 1.0, 1])
        self.assertEqual(a["zoom_teclas"], [1.1, 1.0, 0.9])
        self.assertEqual(a["zoom_escribiendo"], 0)
        self.assertEqual(a["zoom_tope"], [2])

    def test_zoom_de_la_interfaz_no_existe_en_la_web(self):
        self.assertEqual(self.web["zoom_rueda"], [])
        self.assertEqual(self.web["zoom_teclas"], [])

    def test_hay_cambios_sin_guardar_refleja_sucia(self):
        self.assertEqual(self.app["sucia"], [True, False, True, False, False])
        self.assertEqual(self.web["sucia"], [True, False, True, False, False])

    def test_proyecto_cambiado_muestra_la_barra(self):
        self.assertTrue(self.app["oyente"])
        self.assertTrue(self.app["barra_visible"])
        self.assertFalse(self.web["oyente"])

    def test_ctrl_numero_cambia_de_pestana_solo_en_la_app(self):
        self.assertEqual(self.app["ctrl2"], "frases")
        self.assertEqual(self.web["ctrl2"], "escenas")

    def test_ctrl_numero_no_actua_al_escribir_en_un_campo(self):
        self.assertEqual(self.app["ctrl2_campo"], "escenas")
        self.assertEqual(self.app["ctrl2_boton"], "frases")

    def test_tema_de_los_ajustes(self):
        self.assertEqual(self.app["tema"], "oscuro")

    def test_con_proyecto_no_hay_inicio(self):
        self.assertFalse(self.app["inicio_visible"])
        self.assertTrue(self.app["pidio_proyecto"])

    def test_sin_proyecto_pantalla_de_inicio_con_recientes(self):
        self.assertTrue(self.inicio["inicio_visible"])
        self.assertFalse(self.inicio["pidio_proyecto"])
        self.assertEqual(self.inicio["recientes_pintados"], ["Picos", "Suiza"])

    def test_api_lleva_la_generacion(self):
        self.assertTrue(self.app["generaciones"])
        self.assertEqual(set(self.app["generaciones"]), {7})

    def test_pagina_cerrada_no_llama(self):
        self.assertEqual(self.app["tras_cerrar"], {"status": 409, "d": {"errores": ["el proyecto ha cambiado: recarga"]}})
        self.assertFalse(self.app["tras_cerrar_invoca"])

    def test_responde_a_la_pregunta_de_cerrar(self):
        self.assertEqual(self.app["respuesta"],
                         [{"seq": 7, "sucia": True, "pestana": "Escenas"}])

ARNES_CLAUDE = r"""
const fs = require("fs"), vm = require("vm");
const enApp = process.argv[process.argv.length - 2] === "app";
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
const invocaciones = [], oyentes = {}, teclas = [], escuchas = {}, confirmaciones = [];
let respuestas = {}, mensajeConfirm = [];
let respuestaConfirm = () => true;
async function fetch() { return { status: 200, json: async () => ({ segmentos: [] }) }; }
const els = {};
const document = U();
document.querySelector = sel => els[sel] || (els[sel] = U());
document.createElement = () => { const e = U(); e.children = []; e.append = (...c) => { e.children.push(...c); }; return e; };
document.addEventListener = (tipo, f) => { if (tipo === "keydown") teclas.push(f); };
els["#tl-scroll"] = U();
els["#tl-scroll"].addEventListener = (tipo, f) => { (escuchas[tipo] = escuchas[tipo] || []).push(f); };
const almacen = {};
const localStorage = { getItem: k => (k in almacen ? almacen[k] : null), setItem: (k, v) => { almacen[k] = String(v); } };
const propiedades = {};
els["#p-linea"] = U(); els["#p-linea"].style = { setProperty: (k, v) => { propiedades[k] = v; }, removeProperty: k => { delete propiedades[k]; } };
const oyentesEl = {};
for (const id of ["#div-izq", "#div-claude", "#div-linea", "#plegar-izq"]) {
  els[id] = U(); els[id].addEventListener = (tipo, f) => { oyentesEl[id + " " + tipo] = f; };
}
const window = U();
window.addEventListener = () => {};
window.__MONTADOR_MEDIOS__ = undefined;
window.__TAURI__ = enApp ? {
  core: { invoke: async (nombre, a) => {
    invocaciones.push({ nombre, a });
    if (nombre === "estado_app") return { tema: "oscuro", generacion: 1, proyecto: "/v/P/montaje", recientes: [] };
    if (nombre === "api") return { estado: 200, cuerpo: { segmentos: [], titulo: "Picos" } };
    if (nombre === "claude_historial") return [];
    if (nombre in respuestas) { const r = respuestas[nombre]; return typeof r === "function" ? r(a) : r; }
    return null;
  } },
  event: { listen: async (nombre, f) => { const antes = oyentes[nombre]; oyentes[nombre] = ev => { if (antes) antes(ev); return f(ev); }; return () => {}; } },
} : undefined;
class HTMLElement { constructor(escribe) { this.escribe = escribe; } matches() { return this.escribe; } }
const ctx = vm.createContext({
  HTMLElement, document, window, localStorage, location: { hash: "" }, fetch, URLSearchParams,
  confirm: m => { mensajeConfirm.push(m); return respuestaConfirm(m); },
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, cancelAnimationFrame: () => {}, setInterval: () => 0, clearInterval: () => {}, console, performance, Date, Math, JSON, Promise, Map, Set, Array, Object,
  Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const pausa = async () => { for (let k = 0; k < 20; k++) await esperar(); };
const items = () => run(`L.items = [
  { clave: "d1#0", tipo: "video", seg: { id: "d1", titulo: "Día 1" }, ini: 0, fin: 2.5,
    toma: { archivo: "A.mp4", entrada_s: 12.3, salida_s: 14.8, trozo_entrada_s: 10.04, voz: true, ancla: null, descripcion: "lago" } },
  { clave: "d1#1", tipo: "video", seg: { id: "d1", titulo: "Día 1" }, ini: 2.5, fin: 5,
    toma: { archivo: "B.mp4", entrada_s: 3, salida_s: 5.5, trozo_entrada_s: 3, voz: false, ancla: "final", tras: { archivo: "A.mp4", entrada_s: 10 } } },
  { clave: "d1#2", tipo: "foto", seg: { id: "d1", titulo: "Día 1" }, ini: 5, fin: 7.9, foto: { archivo: "fotos/F.jpg", descripcion: "cima" } },
]; L.total = 8; st.pestana = "linea"; st.proyecto = { titulo: "Picos" };`);
const tecla = key => { const ev = { key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, target: null,
  preventDefault() {}, stopPropagation() {} }; for (const f of teclas) f(ev); };
const sel = () => run(`[...L.seleccion].sort()`);
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const res = {};
  res.panel_oculto = els["#claude-panel"] ? els["#claude-panel"].hidden : null;
  if (!enApp) { console.log(JSON.stringify(res)); return; }
  items();

  // paneles (pintarPista se sustituye por un contador: aquí no hay datos de línea)
  run(`globalThis.__pintadas = 0; pintarPista = () => { globalThis.__pintadas++; }`);
  res.pan_inicial = JSON.parse(JSON.stringify(run(`PAN`)));
  res.pan_limites = run(`aplicarPaneles({ izq: 10, claude: 5, linea: 20 })`);
  res.pan_limites_css = { ...propiedades };
  res.pan_guardado = JSON.parse(almacen["estudio.paneles"]);
  run(`aplicarPaneles({ izq: 300, claude: 400, linea: 200 })`);
  res.pan_guardado2 = JSON.parse(almacen["estudio.paneles"]);
  run(`PAN.izq = 1; PAN.claude = 1; PAN.linea = null`);
  res.pan_cargado = run(`cargarPaneles()`);
  res.pan_cargado_css = { ...propiedades };
  almacen["estudio.paneles"] = "{roto"; res.pan_roto = run(`cargarPaneles()`);
  almacen["estudio.paneles"] = JSON.stringify({ izq: 300, claude: 400, linea: 200 });
  run(`cargarPaneles()`);
  oyentesEl["#div-izq dblclick"]();
  res.pan_dbl_izq = JSON.parse(JSON.stringify(run(`PAN`)));
  oyentesEl["#div-linea dblclick"]();
  res.pan_dbl_linea = JSON.parse(JSON.stringify(run(`PAN`)));
  res.pan_dbl_linea_css = "--p-linea" in propiedades;
  // ventana estrecha: al CSS va lo que cabe, pero lo elegido (y lo guardado) no cambia; al ensanchar vuelve
  els[".lin-d1"] = U(); els[".lin-d1"].clientWidth = 700;
  run(`aplicarPaneles({ izq: 300, claude: 400, linea: 200 })`);
  res.pan_estrecho = { css: { izq: propiedades["--p-izq"], claude: propiedades["--p-claude"] }, pan: JSON.parse(JSON.stringify(run(`PAN`))),
                       guardado: JSON.parse(almacen["estudio.paneles"]) };
  els[".lin-d1"].clientWidth = 2000;
  run(`aplicarPaneles({}, false)`);
  res.pan_ancho = { izq: propiedades["--p-izq"], claude: propiedades["--p-claude"] };
  els[".lin-d1"].clientWidth = 700;
  run(`aplicarPaneles({ linea: 250 })`);      // tocar otra zona no guarda lo acortado
  res.pan_otro_divisor = JSON.parse(almacen["estudio.paneles"]);
  els[".lin-d1"].clientWidth = 0;
  run(`aplicarPaneles({ izq: 300, claude: 400, linea: 200 })`);
  // arrastre: el divisor del panel de Claude crece hacia la izquierda
  run(`aplicarPaneles({ claude: 400 })`);
  oyentesEl["#div-claude pointerdown"]({ button: 0, clientX: 800, preventDefault() {}, pointerId: 1 });
  oyentesEl["#div-claude pointermove"]({ clientX: 750 });
  res.pan_arrastre = run(`PAN.claude`);
  oyentesEl["#div-claude pointerup"]();
  res.pan_arrastre_guardado = JSON.parse(almacen["estudio.paneles"]).claude;
  res.pan_pintadas = run(`globalThis.__pintadas`) > 5;
  // plegar: la zona deja su sitio (0 px) pero recuerda su tamaño; al desplegar vuelve el elegido
  const guardadas = () => JSON.parse(almacen["estudio.paneles"]).plegadas || [];
  const ancho = () => [propiedades["--p-izq"], propiedades["--p-claude"], run(`PAN.izq`), run(`PAN.claude`)];
  oyentesEl["#plegar-izq click"]();
  res.pl_izq = [guardadas(), ancho(), els["#plegar-izq"].title];
  run(`PLEGADO.izq = false; cargarPaneles()`);
  res.pl_recordado = run(`PLEGADO.izq`);
  oyentesEl["#plegar-izq click"]();
  res.pl_vuelve = [guardadas(), ancho()];
  run(`ejecutar("solo_visor")`); res.pl_solo = guardadas();
  run(`ejecutar("solo_visor")`); res.pl_todas = guardadas();
  // arrastrar el divisor casi hasta el borde la pliega; tirar de él la abre
  oyentesEl["#div-izq pointerdown"]({ button: 0, clientX: 300, preventDefault() {}, pointerId: 1 });
  oyentesEl["#div-izq pointermove"]({ clientX: 20 }); oyentesEl["#div-izq pointerup"]();
  res.pl_arrastre = [guardadas(), run(`PAN.izq`) >= 260];
  oyentesEl["#div-izq pointerdown"]({ button: 0, clientX: 0, preventDefault() {}, pointerId: 1 });
  oyentesEl["#div-izq pointermove"]({ clientX: 310 }); oyentesEl["#div-izq pointerup"]();
  res.pl_abre = [guardadas(), run(`PAN.izq`)];
  run(`aplicarPaneles({ izq: 300, claude: 450 })`);

  // selección
  run(`seleccionar("d1#0")`); res.sel_clic = sel();
  run(`seleccionar("d1#1")`); res.sel_clic2 = sel();
  run(`seleccionar("d1#2", { aditivo: true })`); res.sel_ctrl = sel();
  run(`seleccionar("d1#1", { aditivo: true })`); res.sel_ctrl_quita = sel();
  run(`seleccionar("d1#0")`); run(`seleccionar("d1#2", { rango: true })`); res.sel_rango = sel();
  tecla("Escape"); res.sel_esc = sel();
  // el clic en un bloque de la pista (pointerdown)
  const bloque = { dataset: { clave: "d1#1" } };
  const pd = { button: 0, target: { closest: s => (s === ".tl-clip" ? bloque : null) }, ctrlKey: false, metaKey: false, shiftKey: false,
               pointerId: 1, clientX: 0 };
  try { for (const f of escuchas.pointerdown) f(pd); res.sel_pointer = sel(); } catch (e) { res.sel_pointer = "error " + e; }
  run(`limpiarSeleccion()`);

  // contexto
  run(`seleccionar("d1#0")`); run(`seleccionar("d1#1", { aditivo: true })`); run(`seleccionar("d1#2", { aditivo: true })`);
  res.ctx = JSON.parse(JSON.stringify(run(`contextoSeleccion()`)));

  // enviar: sin cambios sin guardar, en curso y fin
  els["#claude-texto"].value = "acorta estos";
  respuestas = { claude_enviar: null };
  const p = run(`enviarClaude()`);
  await p; await pausa();
  res.enviar_invoca = invocaciones.filter(i => i.nombre === "claude_enviar").map(i => ({ texto: i.a.texto, n: i.a.contexto.fragmentos.length }));
  res.enviar_desactivado = els["#claude-enviar"].disabled;
  res.parar_activo = els["#claude-parar"].disabled === false;
  res.confirm_sin_cambios = mensajeConfirm.length;
  // un segundo envío en curso no hace nada
  els["#claude-texto"].value = "otra";
  await run(`enviarClaude()`);
  res.enviar_en_curso = invocaciones.filter(i => i.nombre === "claude_enviar").length;
  // fin con ediciones recarga la línea
  const antes = invocaciones.filter(i => i.nombre === "api").length;
  oyentes["claude-fin"]({ payload: { ok: true, ediciones: true, coste: 0.12, lote: "L1", mensaje: null } });
  await pausa();
  res.fin_activo = els["#claude-enviar"].disabled;
  res.fin_recarga = invocaciones.filter(i => i.nombre === "api").length - antes;
  items();
  // con Claude trabajando, ↶ y ↷ desactivados; al acabar vuelven según la pila
  run(`L.pila = { hay_deshacer: true, hay_rehacer: true }`);
  els["#claude-texto"].value = "hola"; await run(`enviarClaude()`); await pausa();
  res.botones_en_curso = [els["#lin-deshacer"].disabled, els["#lin-rehacer"].disabled];
  oyentes["claude-fin"]({ payload: { ok: true, ediciones: false, coste: 0, lote: null, mensaje: null } }); await pausa();
  res.botones_tras_fin = [els["#lin-deshacer"].disabled, els["#lin-rehacer"].disabled];
  // fin sin ediciones no recarga
  els["#claude-texto"].value = "hola"; await run(`enviarClaude()`); await pausa();
  const antes2 = invocaciones.filter(i => i.nombre === "api").length;
  oyentes["claude-fin"]({ payload: { ok: true, ediciones: false, coste: 0.01, lote: null, mensaje: null } });
  await pausa();
  res.fin_sin_ediciones = invocaciones.filter(i => i.nombre === "api").length - antes2;

  // enviar con un guardado en vuelo: espera a que acabe y no pregunta nada
  items();
  let acabar;
  run(`AUTO.fotos = { timer: null, pendiente: false, enVuelo: null }`);
  run(`AUTO.fotos.enVuelo = new Promise(r => { globalThis.__acabar = r; })`);
  mensajeConfirm = [];
  const n0 = invocaciones.filter(i => i.nombre === "claude_enviar").length;
  els["#claude-texto"].value = "cambia";
  const envio = run(`enviarClaude()`);
  await pausa();
  res.espera_antes = invocaciones.filter(i => i.nombre === "claude_enviar").length - n0;
  run(`AUTO.fotos.enVuelo = null; globalThis.__acabar()`);
  await envio; await pausa();
  res.espera_despues = invocaciones.filter(i => i.nombre === "claude_enviar").length - n0;
  res.espera_preguntas = mensajeConfirm.length;
  respuestaConfirm = () => true;
  oyentes["claude-fin"] && oyentes["claude-fin"]({ payload: { ok: true, ediciones: false } }); await pausa();

  // deshacer con pisados
  mensajeConfirm = [];
  let llamadas = [];
  respuestas = { claude_deshacer: a => { llamadas.push(a.forzar);
    return a.forzar ? { lote: "L2", ficheros: ["x"], pisados: ["x"] } : { errores: ["x cambió: usa forzar"], necesita_forzar: true }; } };
  await run(`deshacerUltimo()`); await pausa();
  res.deshacer_llamadas = llamadas; res.deshacer_pregunta = mensajeConfirm.length;
  // …y si dice que no, no repite
  llamadas = []; respuestaConfirm = () => false; await run(`deshacerUltimo()`); await pausa();
  res.deshacer_no = llamadas;
  respuestaConfirm = () => true;

  // al llegar un fin con ediciones y tras un deshacer correcto, lo elegido que ya no está se olvida
  items(); run(`seleccionar("d1#0")`);
  respuestas = { claude_deshacer: { lote: "L3", ficheros: [] } };
  await run(`deshacerUltimo()`); await pausa();
  res.sel_tras_deshacer = sel();
  items(); run(`seleccionar("d1#0")`); run(`CL.enCurso = true`);
  oyentes["claude-fin"]({ payload: { ok: true, ediciones: true } }); await pausa();
  res.sel_tras_fin = sel();

  // carrera: claude-fin llega antes de que vuelva el invoke de claude_enviar
  const hist = [];
  els["#claude-hist"].append = m => { hist.push(m); };
  const textos = () => hist.flatMap(m => m.children.map(c => c.textContent));
  run(`CL.enCurso = false; CL.burbuja = null`);
  respuestas = { claude_enviar: () => { oyentes["claude-fin"]({ payload: { ok: false, ediciones: false, mensaje: "no encuentro claude en x" } }); return null; } };
  els["#claude-texto"].value = "rápido"; hist.length = 0;
  await run(`enviarClaude()`); await pausa();
  res.carrera = { burbuja: run(`CL.burbuja`), en_curso: run(`CL.enCurso`), error: textos().some(t => t.includes("no encuentro claude en x")),
                  usuario: textos().includes("rápido") };

  // doble envío durante el primer await: solo pasa uno
  respuestas = { claude_enviar: null };
  run(`CL.enCurso = false`);
  const n1 = invocaciones.filter(i => i.nombre === "claude_enviar").length;
  els["#claude-texto"].value = "uno";
  const p1 = run(`enviarClaude()`), p2 = run(`enviarClaude()`);
  await p1; await p2; await pausa();
  res.doble = invocaciones.filter(i => i.nombre === "claude_enviar").length - n1;
  // si Rust dice que ya hay uno en curso, no se rehabilita Enviar
  run(`CL.enCurso = false; CL.burbuja = null`);
  respuestas = { claude_enviar: () => { throw "ya hay un encargo en curso"; } };
  els["#claude-texto"].value = "dos"; await run(`enviarClaude()`); await pausa();
  res.rechazado_en_curso = [run(`CL.enCurso`), els["#claude-enviar"].disabled];

  // durante un encargo no se sale de la Línea
  run(`CL.enCurso = true; st.pestana = "linea"`);
  els["#claude-estado"].textContent = "";
  res.bloqueo = { r: await run(`irA("escenas")`), pestana: run(`st.pestana`), aviso: els["#claude-estado"].textContent };
  // red de seguridad: un fin con ediciones fuera de la Línea enseña la barra «cambiado fuera»
  els["#aviso-fuera"] = U(); els["#aviso-fuera"].hidden = true;
  run(`st.pestana = "escenas"; CL.enCurso = true`);
  oyentes["claude-fin"]({ payload: { ok: true, ediciones: true } }); await pausa();
  res.fin_fuera = els["#aviso-fuera"].hidden;
  els["#aviso-fuera"].hidden = true;
  run(`st.pestana = "escenas"; CL.enCurso = true`);
  oyentes["claude-fin"]({ payload: { ok: true, ediciones: false } }); await pausa();
  res.fin_fuera_sin_ediciones = els["#aviso-fuera"].hidden;
  // «Recargar» limpia la selección
  run(`st.pestana = "linea"; CL.enCurso = false`);
  items(); run(`seleccionar("d1#0")`); run(`seleccionar("d1#1", { aditivo: true })`);
  res.recargar_antes = sel();
  const rec = run(`recargarDatos()`);
  try { await rec; } catch (e) { /* el DOM de mentira */ }
  res.recargar_despues = sel();      // recargar espera antes a los guardados en vuelo
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _claude(modo):
    import json
    r = subprocess.run([NODE, "-e", ARNES_CLAUDE, "--", modo, JS], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestSeleccionYPanelClaude(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _claude("app")
        cls.web = _claude("web")

    def test_seleccion_clic_ctrl_mayus_esc(self):
        a = self.app
        self.assertEqual(a["sel_clic"], ["d1#0"])
        self.assertEqual(a["sel_clic2"], ["d1#1"])
        self.assertEqual(a["sel_ctrl"], ["d1#1", "d1#2"])
        self.assertEqual(a["sel_ctrl_quita"], ["d1#2"])
        self.assertEqual(a["sel_rango"], ["d1#0", "d1#1", "d1#2"])
        self.assertEqual(a["sel_esc"], [])
        self.assertEqual(a["sel_pointer"], ["d1#1"])

    def test_contexto_usa_trozo_entrada(self):
        c = self.app["ctx"]
        f = c["fragmentos"][0]
        self.assertEqual(f["ref"], "d1/A.mp4@10.0")      # trozo_entrada_s 10.04, no la entrada recortada 12.3
        self.assertEqual((f["entrada_s"], f["salida_s"]), (12.3, 14.8))
        self.assertEqual((f["inicio_linea_s"], f["fin_linea_s"], f["duracion_linea_s"]), (0, 2.5, 2.5))
        self.assertEqual((f["voz"], f["ancla"], f["tras"], f["tipo"], f["descripcion"]), (True, None, None, "video", "lago"))
        g = c["fragmentos"][1]
        self.assertEqual((g["ref"], g["ancla"], g["tras"]), ("d1/B.mp4@3.0", "final", {"archivo": "A.mp4", "entrada_s": 10}))
        self.assertEqual(c["proyecto"], {"titulo": "Picos"})
        self.assertIn("cabezal_s", c)
        self.assertIsNone(c["deshecho"])

    def test_foto_sin_ref(self):
        f = self.app["ctx"]["fragmentos"][2]
        self.assertEqual(f["tipo"], "foto")
        self.assertEqual(f["ref"], "d1/fotos/F.jpg")      # la ref de una foto es <sid>/<archivo>, sin @
        self.assertEqual(f["n"], 3)
        self.assertEqual((f["archivo"], f["sid"], f["duracion_linea_s"]), ("fotos/F.jpg", "d1", 2.9))

    def test_enviar_a_claude_espera_guardados(self):
        a = self.app
        self.assertEqual(a["confirm_sin_cambios"], 0)
        # con un guardado en vuelo no se envía hasta que acaba, y nunca se pregunta nada
        self.assertEqual((a["espera_antes"], a["espera_despues"], a["espera_preguntas"]), (0, 1, 0))

    def test_enviar_desactivado_en_curso(self):
        a = self.app
        self.assertEqual(a["enviar_invoca"], [{"texto": "acorta estos", "n": 3}])
        self.assertTrue(a["enviar_desactivado"])
        self.assertTrue(a["parar_activo"])
        self.assertEqual(a["enviar_en_curso"], 1)
        self.assertFalse(a["fin_activo"])

    def test_deshacer_rehacer_desactivados_con_claude_en_curso(self):
        a = self.app
        self.assertEqual(a["botones_en_curso"], [True, True])
        self.assertEqual(a["botones_tras_fin"][0], False)                    # deshacer vuelve; rehacer según la pila

    def test_fin_con_ediciones_recarga_linea(self):
        self.assertGreaterEqual(self.app["fin_recarga"], 1)
        self.assertEqual(self.app["fin_sin_ediciones"], 0)

    def test_deshacer_pisados_pregunta_y_fuerza(self):
        a = self.app
        self.assertEqual(a["deshacer_llamadas"], [False, True])
        self.assertEqual(a["deshacer_pregunta"], 1)
        self.assertEqual(a["deshacer_no"], [False])

    def test_fin_llega_antes_que_el_invoke(self):
        c = self.app["carrera"]
        self.assertIsNone(c["burbuja"])
        self.assertFalse(c["en_curso"])
        self.assertTrue(c["error"])
        self.assertTrue(c["usuario"])

    def test_doble_envio_solo_pasa_uno(self):
        self.assertEqual(self.app["doble"], 1)
        self.assertEqual(self.app["rechazado_en_curso"], [True, True])

    def test_limpia_seleccion_tras_ediciones_y_deshacer(self):
        self.assertEqual(self.app["sel_tras_deshacer"], [])
        self.assertEqual(self.app["sel_tras_fin"], [])

    def test_no_se_sale_de_la_linea_durante_un_encargo(self):
        b = self.app["bloqueo"]
        self.assertIs(b["r"], False)
        self.assertEqual(b["pestana"], "linea")
        self.assertIn("Espera a que acabe el encargo de Claude", b["aviso"])

    def test_fin_con_ediciones_fuera_de_la_linea_avisa(self):
        self.assertIs(self.app["fin_fuera"], False)                   # la barra se ve
        self.assertIs(self.app["fin_fuera_sin_ediciones"], True)      # sin ediciones, no

    def test_recargar_limpia_la_seleccion(self):
        self.assertEqual(self.app["recargar_antes"], ["d1#0", "d1#1"])
        self.assertEqual(self.app["recargar_despues"], [])

    def test_paneles_limite(self):
        a = self.app
        self.assertEqual(a["pan_inicial"], {"izq": 340, "claude": 360, "linea": None})
        self.assertEqual(a["pan_limites"], {"izq": 260, "claude": 260, "linea": 140})
        self.assertEqual(a["pan_limites_css"], {"--p-izq": "260px", "--p-claude": "260px", "--p-linea": "140px"})

    def test_paneles_se_guardan_y_cargan(self):
        a = self.app
        self.assertEqual(a["pan_guardado"], {"izq": 260, "claude": 260, "linea": 140})
        self.assertEqual(a["pan_guardado2"], {"izq": 300, "claude": 400, "linea": 200})
        self.assertEqual(a["pan_cargado"], {"izq": 300, "claude": 400, "linea": 200})
        self.assertEqual(a["pan_cargado_css"]["--p-izq"], "300px")
        self.assertEqual(a["pan_roto"], {"izq": 300, "claude": 400, "linea": 200})   # lo roto se ignora y quedan los actuales
        self.assertEqual(a["pan_arrastre"], 450)
        self.assertEqual(a["pan_arrastre_guardado"], 450)
        self.assertIs(a["pan_pintadas"], True)    # cada cambio repinta la línea

    def test_plegar_zonas(self):
        a = self.app
        self.assertEqual(a["pl_izq"], [["izq"], ["0px", "450px", 300, 450], "Desplegar el inspector (Ctrl+Alt+I)"])
        self.assertIs(a["pl_recordado"], True)
        self.assertEqual(a["pl_vuelve"], [[], ["300px", "450px", 300, 450]])
        self.assertEqual(a["pl_solo"], ["izq", "claude", "linea"])
        self.assertEqual(a["pl_todas"], [])
        self.assertEqual(a["pl_arrastre"], [["izq"], True])
        self.assertEqual(a["pl_abre"], [[], 310])

    def test_ventana_estrecha_no_pisa_lo_elegido(self):
        a = self.app
        self.assertEqual(a["pan_estrecho"]["css"], {"izq": "260px", "claude": "260px"})
        self.assertEqual(a["pan_estrecho"]["pan"], {"izq": 300, "claude": 400, "linea": 200})
        self.assertEqual(a["pan_estrecho"]["guardado"], {"izq": 300, "claude": 400, "linea": 200})
        self.assertEqual(a["pan_ancho"], {"izq": "300px", "claude": "400px"})
        self.assertEqual(a["pan_otro_divisor"], {"izq": 300, "claude": 400, "linea": 250})

    def test_doble_clic_restablece(self):
        a = self.app
        self.assertEqual(a["pan_dbl_izq"], {"izq": 340, "claude": 400, "linea": 200})
        self.assertEqual(a["pan_dbl_linea"], {"izq": 340, "claude": 400, "linea": None})
        self.assertIs(a["pan_dbl_linea_css"], False)

    def test_panel_solo_en_app(self):
        self.assertIs(self.app["panel_oculto"], False)
        self.assertIs(self.web["panel_oculto"], True)


ARNES_CONTEXTO = r"""
const fs = require("fs"), vm = require("vm");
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
// Un DOM mínimo de verdad para lo que prueba este arnés (fichas, mensajes, bloques de la línea).
class El {
  constructor() {
    this.children = []; this.dataset = {}; this.oy = {}; this.hidden = false; this._t = ""; this.className = ""; this.disabled = false;
    const cl = new Set(); this.cl = cl;
    this.classList = { add: c => cl.add(c), remove: c => cl.delete(c), contains: c => cl.has(c),
                       toggle: (c, f) => { if (f === undefined ? !cl.has(c) : f) cl.add(c); else cl.delete(c); } };
    this.props = {};
    this.style = { setProperty: (k, v) => { this.props[k] = v; }, removeProperty: k => { delete this.props[k]; } };
  }
  set textContent(v) { this._t = String(v); this.children = []; }
  get textContent() { return this._t + this.children.map(c => c.textContent).join(""); }
  append(...c) { this.children.push(...c); }
  addEventListener(t, f) { this.oy[t] = f; }
  setAttribute() {}
  tiene(c) { return this.className.split(" ").includes(c) || this.cl.has(c); }
  remove() {}
}
const reales = ["#claude-fichas", "#claude-vacio", "#claude-quitar-todos", "#claude-hist", "#lin-estado", "#claude-mas", "#claude-menu",
                "#claude-nueva", "#claude-terminal", "#claude-enviar", "#claude-parar", "#claude-estado", "#lin-deshacer", "#lin-rehacer"];
const enApp = process.argv[process.argv.length - 2] === "app";
const els = {}, accedidos = new Set(), invocaciones = [], teclas = [], escuchas = {}, oyentes = {}, fetches = [];
for (const r of reales) els[r] = new El();
els["#claude-menu"].hidden = true;
let respuestas = {}, respuestasFetch = [];
async function fetch(ruta, op) {
  fetches.push({ ruta, body: op && op.body });
  const r = (ruta.includes("deshacer") || ruta.includes("rehacer")) && respuestasFetch.length ? respuestasFetch.shift() : { status: 200, d: { segmentos: [] } };
  return { status: r.status, json: async () => r.d };
}
const document = U();
document.querySelector = sel => { accedidos.add(sel); return els[sel] || (els[sel] = U()); };
let bloques = [];
document.querySelectorAll = sel => {
  const m = /^(\.[\w-]+)(?:\[data-clave="(.*)"\])?$/.exec(sel);
  const todos = m && m[1] === ".tl-clip" ? bloques : m && m[1] === ".ficha" ? els["#claude-fichas"].children : [];
  return m && m[2] != null ? todos.filter(e => e.dataset.clave === m[2]) : todos;
};
document.createElement = () => new El();
document.addEventListener = (tipo, f) => { if (tipo === "keydown") teclas.push(f); };
els["#tl-scroll"] = U();
els["#tl-scroll"].addEventListener = (tipo, f) => { (escuchas[tipo] = escuchas[tipo] || []).push(f); };
const window = U();
window.addEventListener = () => {};
window.__MONTADOR_MEDIOS__ = undefined;
window.__TAURI__ = !enApp ? undefined : {
  core: { invoke: async (nombre, a) => {
    invocaciones.push({ nombre, a });
    if (nombre in respuestas) { const r = respuestas[nombre]; return typeof r === "function" ? r(a) : r; }
    if (nombre === "estado_app") return { tema: "oscuro", generacion: 1, proyecto: "/v/P/montaje", recientes: [] };
    if (nombre === "api") return { estado: 200, cuerpo: { segmentos: [], titulo: "Picos" } };
    if (nombre === "claude_historial") return [];
    return null;
  } },
  event: { listen: async (nombre, f) => { const antes = oyentes[nombre]; oyentes[nombre] = ev => { if (antes) antes(ev); return f(ev); }; return () => {}; } },
};
class HTMLElement { constructor(escribe) { this.escribe = escribe; } matches() { return this.escribe; } }
const ctx = vm.createContext({
  HTMLElement, document, window, localStorage: { getItem: () => null, setItem: () => {} }, location: { hash: "" }, fetch, URLSearchParams,
  confirm: () => true, setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, cancelAnimationFrame: () => {}, setInterval: () => 0, clearInterval: () => {}, console,
  performance, Date, Math, JSON, Promise, Map, Set, Array, Object, Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const pausa = async () => { for (let k = 0; k < 20; k++) await esperar(); };
const items = () => run(`L.items = [
  { clave: "d1#0", tipo: "video", seg: { id: "d1", titulo: "Día 1" }, ini: 0, fin: 2.5,
    toma: { archivo: "GX011193.MP4", entrada_s: 12.3, salida_s: 14.8, trozo_entrada_s: 10.04, voz: true, ancla: null } },
  { clave: "d1#1", tipo: "video", seg: { id: "d1", titulo: "Día 1" }, ini: 2.5, fin: 5,
    toma: { archivo: "B.mp4", entrada_s: 3, salida_s: 5.5, trozo_entrada_s: 3, voz: false, ancla: null } },
  { clave: "d1#2", tipo: "foto", seg: { id: "d1", titulo: "Día 1" }, ini: 5, fin: 7.9, foto: { archivo: "fotos/F.jpg", descripcion: "cima" } },
]; L.total = 8; st.pestana = "linea"; st.proyecto = { titulo: "Picos" };
 L.seleccion.clear(); L.ancla = null;`);
const tecla = (key, extra = {}) => { const ev = { key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, target: null,
  preventDefault() {}, stopPropagation() {}, ...extra }; for (const f of teclas) f(ev); };
const sel = () => run(`[...L.seleccion].sort()`);
const fichas = () => els["#claude-fichas"].children;
const textos = () => fichas().map(f => f.children[0].textContent);
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const res = {};
  items();
  bloques = ["d1#0", "d1#1", "d1#2"].map(c => { const b = new El(); b.dataset.clave = c; return b; });
  if (!enApp) {
    // en la web (sin Claude), Ctrl+Z va por /api/deshacer, con la misma pregunta si pisa cambios
    fetches.length = 0;
    tecla("z", { ctrlKey: true }); await pausa();
    res.web_simple = fetches.filter(f => f.ruta.includes("deshacer")).map(f => f.ruta);
    fetches.length = 0;
    respuestasFetch = [{ status: 409, d: { errores: ["x ha cambiado"], necesita_forzar: true } }, { status: 200, d: { lote: "L9", ficheros: [] } }];
    tecla("z", { ctrlKey: true }); await pausa();
    res.web_forzar = fetches.filter(f => f.ruta.includes("deshacer")).map(f => f.body);
    // Ctrl+Mayús+Z y Ctrl+Y rehacen (si la pila lo permite); el 409 pregunta igual que deshacer
    run(`L.pila = { hay_deshacer: true, hay_rehacer: false }`);
    fetches.length = 0;
    tecla("Z", { ctrlKey: true, shiftKey: true }); await pausa();
    res.rehacer_sin_pila = fetches.filter(f => f.ruta.includes("rehacer")).length;
    run(`L.pila = { hay_deshacer: true, hay_rehacer: true }`);
    tecla("Z", { ctrlKey: true, shiftKey: true }); await pausa();
    run(`L.pila = { hay_deshacer: true, hay_rehacer: true }`);
    tecla("y", { ctrlKey: true }); await pausa();
    res.rehacer_atajos = fetches.filter(f => f.ruta.includes("rehacer")).map(f => f.ruta);
    fetches.length = 0;
    respuestasFetch = [{ status: 409, d: { errores: ["x ha cambiado"], necesita_forzar: true } }, { status: 200, d: { lote: "L8", ficheros: [], hay_deshacer: true, hay_rehacer: false } }];
    run(`L.pila = { hay_deshacer: true, hay_rehacer: true }`);
    await run(`rehacerUltimo()`); await pausa();
    res.rehacer_forzar = fetches.filter(f => f.ruta.includes("rehacer")).map(f => f.body);
    res.pila_tras_rehacer = [els["#lin-rehacer"].disabled, els["#lin-deshacer"].disabled];
    console.log(JSON.stringify(res));
    return;
  }

  // sin selección
  run(`pintarSeleccion()`);
  res.vacio = { texto: els["#claude-vacio"].textContent, oculto: els["#claude-vacio"].hidden, fichas: fichas().length,
                quitar_oculto: els["#claude-quitar-todos"].hidden };

  // fichas numeradas en el orden de la línea, aunque se elijan al revés
  run(`seleccionar("d1#2")`); run(`seleccionar("d1#0", { aditivo: true })`);
  res.fichas = textos();
  res.fichas_vacio_oculto = els["#claude-vacio"].hidden;
  res.quitar_visible = els["#claude-quitar-todos"].hidden;
  res.numeros_linea = bloques.map(b => b.props["--n"]);
  run(`seleccionar("d1#1", { aditivo: true })`);
  res.fichas3 = textos();
  res.numeros_linea3 = bloques.map(b => b.props["--n"]);
  res.sel_clase = bloques.map(b => b.cl.has("sel"));

  // las fichas salen del contexto que se envía
  res.contexto_n = run(`contextoSeleccion().fragmentos.map(f => f.n)`);
  res.contexto_refs = run(`contextoSeleccion().fragmentos.map(f => f.ref)`);
  res.fichas_refs = run(`fichasSeleccion().map(f => f.ref)`);
  res.fichas_ns = run(`fichasSeleccion().map(f => f.n)`);

  // quitar una ficha
  fichas()[1].children[1].oy.click();
  res.tras_quitar = sel();
  res.fichas_tras_quitar = textos();
  res.numeros_tras_quitar = bloques.map(b => b.props["--n"]);

  // quitar todos
  els["#claude-quitar-todos"].oy.click();
  res.tras_todos = sel();
  res.vacio_tras_todos = [els["#claude-vacio"].hidden, fichas().length, bloques.map(b => b.props["--n"])];

  // hover: ficha -> clip, clip -> ficha
  run(`seleccionar("d1#0")`); run(`seleccionar("d1#1", { aditivo: true })`);
  fichas()[1].oy.mouseenter();
  res.hover_ficha = bloques.map(b => b.cl.has("resalta"));
  fichas()[1].oy.mouseleave();
  res.hover_ficha_fuera = bloques.map(b => b.cl.has("resalta"));
  const blq = bloques[0];
  for (const f of escuchas.mouseover) f({ target: { closest: s => (s === ".tl-clip" ? blq : null) } });
  res.hover_clip = fichas().map(f => f.cl.has("resalta"));
  for (const f of escuchas.mouseout) f({ target: { closest: s => (s === ".tl-clip" ? blq : null) } });
  res.hover_clip_fuera = fichas().map(f => f.cl.has("resalta"));

  // moverse entre hijos del mismo clip no barre nada
  let barridos = 0; const qs = document.querySelectorAll;
  document.querySelectorAll = sel => { barridos++; return qs(sel); };
  run(`resaltar(null)`);
  for (const f of escuchas.mouseover) f({ target: { closest: s => (s === ".tl-clip" ? blq : null) } });
  const tras1 = barridos;
  for (const f of escuchas.mouseover) f({ target: { closest: s => (s === ".tl-clip" ? blq : null) } });
  for (const f of escuchas.mouseout) f({ relatedTarget: {}, target: { closest: s => (s === ".tl-clip" ? { ...blq, contains: () => true } : null) } });
  res.hover_barridos = [tras1 > 0, barridos - tras1];
  res.hover_sigue = run(`L.resalta`);
  document.querySelectorAll = qs; run(`resaltar(null)`);

  // el mensaje enviado muestra sus fichas, y las fichas viajan a Rust
  run(`limpiarSeleccion()`); run(`seleccionar("d1#0")`); run(`seleccionar("d1#2", { aditivo: true })`);
  els["#claude-texto"].value = "acorta";
  els["#claude-hist"].textContent = "";
  await run(`enviarClaude()`); await pausa();
  const env = invocaciones.filter(i => i.nombre === "claude_enviar").pop();
  res.enviar_fichas = env.a.fichas;
  const usuario = els["#claude-hist"].children[0];
  res.msg_usuario = usuario.children.map(c => [c.className, c.textContent]);
  oyentes["claude-fin"]({ payload: { ok: true, ediciones: false } }); await pausa();
  // sin selección: no lleva fichas ni muestra nada
  run(`limpiarSeleccion()`);
  els["#claude-texto"].value = "todo"; els["#claude-hist"].textContent = "";
  await run(`enviarClaude()`); await pausa();
  const env2 = invocaciones.filter(i => i.nombre === "claude_enviar").pop();
  res.enviar_sin = [env2.a.fichas, els["#claude-hist"].children[0].children.length];
  oyentes["claude-fin"]({ payload: { ok: true, ediciones: false } }); await pausa();
  // el historial guardado también las muestra
  run(`pintarHistorialClaude([{ rol: "arturo", texto: "hola", fichas: [{ n: 1, ref: "d1/A@1.0", texto: "1 · A 0:12–0:15" }, { n: 2, ref: "x", texto: "2 · F" }] },
                              { rol: "arturo", texto: "viejo" }])`);
  res.historial = els["#claude-hist"].children.map(m => m.children.map(c => c.textContent));

  // el bloque del encargo: resumen por fragmento, Deshacer de ese lote y la previa (solo en el último)
  const buscar = (el, f, out = []) => { if (f(el)) out.push(el); for (const c of el.children || []) buscar(c, f, out); return out; };
  run(`pintarHistorialClaude([
    { rol: "arturo", texto: "acorta el 1", fichas: [{ n: 1, ref: "d1/A.MP4@1.0", texto: "1 · …" }] },
    { rol: "claude", texto: "Hecho: **3 s**", lote: "L1", deshecho: false, ok: true, acciones: [
      { orden: "montador trozo ajustar d1/A.MP4@1.0 --salida 4 --json", resultado: "{}",
        datos: { tipo: "trozo ajustar", ok: true, cambios: [{ ref_antes: "d1/A.MP4@1.0", ref: "d1/A.MP4@1.0",
                 campos: { salida_s: { antes: 5, despues: 4 } } }], avisos: ["ojo"] } }] },
    { rol: "arturo", texto: "y otro" },
    { rol: "claude", texto: "Listo", lote: "L2", deshecho: false, ok: true, acciones: [] },
    { rol: "claude", texto: "Nada", lote: null, ok: false, mensaje: "parado", acciones: [] }])`);
  const raiz = els["#claude-hist"];
  const botones = buscar(raiz, e => e.oy && e.oy.click && ["Deshacer", "Exportar previa 540p", "Reintentar"].includes(e._t));
  res.bloque_botones = botones.map(b => b._t);
  res.bloque_fila = buscar(raiz, e => e.className === "claude-fila").map(e => e.textContent);
  res.bloque_md = buscar(raiz, e => e.innerHTML !== undefined && /<strong>/.test(e.innerHTML)).length;
  buscar(raiz, e => e._t === "Reintentar")[0].oy.click();
  res.bloque_reintentar = els["#claude-texto"].value;
  invocaciones.length = 0;
  respuestas = { claude_deshacer: { lote: "L1", ficheros: [] }, claude_historial: [] };
  botones[0].oy.click(); await pausa();
  res.bloque_deshacer = invocaciones.filter(i => i.nombre === "claude_deshacer").map(i => i.a);
  res.bloque_recarga = invocaciones.some(i => i.nombre === "claude_historial");
  respuestas = {};

  // menú «⋯»
  res.menu_inicial = els["#claude-menu"].hidden;
  els["#claude-mas"].oy.click();
  res.menu_abierto = els["#claude-menu"].hidden;
  tecla("Escape");
  res.menu_escape = els["#claude-menu"].hidden;

  // Ctrl+Z en la línea
  invocaciones.length = 0;
  items(); run(`seleccionar("d1#0")`);
  tecla("z", { ctrlKey: true }); await pausa();
  res.ctrl_z = invocaciones.filter(i => i.nombre === "claude_deshacer" || (i.nombre === "api" && i.a.op === "linea")).map(i => i.nombre + ":" + (i.a.op || JSON.stringify(i.a)));
  // con pisados: pregunta y repite con forzar
  invocaciones.length = 0;
  respuestas = { claude_deshacer: a => (a.forzar ? { lote: "L2", ficheros: [] } : { errores: ["x cambió"], necesita_forzar: true }) };
  tecla("z", { ctrlKey: true }); await pausa();
  res.ctrl_z_forzar = invocaciones.filter(i => i.nombre === "claude_deshacer").map(i => i.a.forzar);
  respuestas = {};
  // rehacer en la app va por Rust (como deshacer): quita CL.deshecho y repinta el historial
  invocaciones.length = 0;
  run(`CL.deshecho = { lote: "L1", ficheros: [] }; L.pila = { hay_deshacer: true, hay_rehacer: true }`);
  respuestas = { claude_rehacer: { lote: "L1", ficheros: [] }, claude_historial: [] };
  await run(`rehacerUltimo()`); await pausa();
  res.app_rehacer = invocaciones.filter(i => ["claude_rehacer", "claude_historial"].includes(i.nombre))
    .map(i => i.nombre + ":" + JSON.stringify(i.a || null));
  res.app_rehacer_deshecho = run(`CL.deshecho`);
  respuestas = {};
  res.ctrl_z_sel = sel();
  invocaciones.length = 0;
  tecla("z", { ctrlKey: true, target: new HTMLElement(true) }); await pausa();
  res.ctrl_z_campo = invocaciones.length;
  run(`st.pestana = "escenas"`);
  tecla("z", { ctrlKey: true }); await pausa();
  res.ctrl_z_otra_pestana = invocaciones.length;
  run(`st.pestana = "linea"`);

  // sin #lin-info: carga y error en la barra de estado
  accedidos.clear();
  let resolver;
  respuestas = { api: () => new Promise(r => { resolver = r; }) };
  const carga = run(`cargarLinea("todos", st.seqNav)`);
  await pausa();
  res.cargando = els["#lin-estado"].textContent;
  resolver({ estado: 500, cuerpo: { errores: ["no se pudo montar"] } });
  await carga; await pausa();
  res.error_estado = els["#lin-estado"].textContent;
  res.tocó_lin_info = accedidos.has("#lin-info");
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _contexto(modo="app"):
    import json
    r = subprocess.run([NODE, "-e", ARNES_CONTEXTO, "--", modo, JS], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


WEB = os.path.join(RAIZ, "montador", "estudio_web")


@unittest.skipUnless(NODE, "no hay node")
class TestContextoVisible(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _contexto()
        cls.web = _contexto("web")
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            cls.html = f.read()
        with open(os.path.join(WEB, "estudio.css"), encoding="utf-8") as f:
            cls.css = f.read()

    def test_bloque_del_encargo(self):
        self.assertEqual(self.r["bloque_botones"], ["Deshacer", "Deshacer", "Exportar previa 540p", "Reintentar"])
        self.assertEqual(self.r["bloque_fila"], ["1 · Asalida 0:05,0 → 0:04,0"])
        self.assertGreaterEqual(self.r["bloque_md"], 1)
        self.assertEqual(self.r["bloque_deshacer"], [{"forzar": False, "lote": "L1"}])
        self.assertTrue(self.r["bloque_recarga"])
        self.assertEqual(self.r["bloque_reintentar"], "y otro")

    def test_sin_seleccion_dice_todo_el_montaje(self):
        v = self.r["vacio"]
        self.assertEqual(v["texto"], "todo el montaje")       # tras «Claude verá:»
        self.assertIs(v["oculto"], False)
        self.assertEqual(v["fichas"], 0)
        self.assertIs(v["quitar_oculto"], True)
        self.assertIn("Claude verá:", self.html)

    def test_fichas_numeradas_en_orden(self):
        r = self.r
        # elegidas al revés (foto y luego el primer clip), salen en el orden de la línea
        self.assertEqual(r["fichas"], ["1 · GX011193 0:12–0:15", "2 · F"])
        self.assertIs(r["fichas_vacio_oculto"], True)
        self.assertIs(r["quitar_visible"], False)
        # la línea numera con el mismo orden
        self.assertEqual(r["numeros_linea"], [1, None, 2])
        self.assertEqual(r["fichas3"], ["1 · GX011193 0:12–0:15", "2 · B 0:03–0:06", "3 · F"])
        self.assertEqual(r["numeros_linea3"], [1, 2, 3])
        self.assertEqual(r["sel_clase"], [True, True, True])

    def test_quitar_ficha_quita_de_la_seleccion(self):
        r = self.r
        self.assertEqual(r["tras_quitar"], ["d1#0", "d1#2"])
        self.assertEqual(r["fichas_tras_quitar"], ["1 · GX011193 0:12–0:15", "2 · F"])
        self.assertEqual(r["numeros_tras_quitar"], [1, None, 2])

    def test_quitar_todos(self):
        r = self.r
        self.assertEqual(r["tras_todos"], [])
        self.assertEqual(r["vacio_tras_todos"], [False, 0, [None, None, None]])

    def test_hover_ficha_resalta_clip(self):
        r = self.r
        self.assertEqual(r["hover_ficha"], [False, True, False])
        self.assertEqual(r["hover_ficha_fuera"], [False, False, False])
        self.assertEqual(r["hover_clip"], [True, False])        # y al revés: el clip resalta su ficha
        self.assertEqual(r["hover_clip_fuera"], [False, False])

    def test_mensaje_enviado_muestra_sus_fichas(self):
        r = self.r
        esperadas = [{"n": 1, "ref": "d1/GX011193.MP4@10.0", "texto": "1 · GX011193 0:12–0:15"},
                     {"n": 2, "ref": "d1/fotos/F.jpg", "texto": "2 · F"}]
        self.assertEqual(r["enviar_fichas"], esperadas)
        self.assertEqual(r["msg_usuario"], [["claude-texto", "acorta"],
                                            ["claude-fichas", "con 2 fragmentos: 1 · GX011193 0:12–0:15; 2 · F"]])
        self.assertEqual(r["enviar_sin"], [[], 1])
        self.assertEqual(r["historial"], [["hola", "con 2 fragmentos: 1 · A 0:12–0:15; 2 · F"], ["viejo"]])

    def test_sin_cabecera_y_menu_mas(self):
        import re
        self.assertNotIn("claude-cab", self.html)
        self.assertNotIn("claude-cab", self.css)
        self.assertNotIn('id="claude-deshacer"', self.html)
        m = re.search(r'<div id="claude-menu"[^>]*>(.*?)</div>', self.html, re.S)
        self.assertIsNotNone(m)
        self.assertIn('id="claude-nueva"', m.group(1)); self.assertIn("Nueva conversación", m.group(1))
        self.assertIn('id="claude-terminal"', m.group(1)); self.assertIn("Terminal", m.group(1))
        self.assertLess(self.html.index('id="claude-enviar"'), self.html.index('id="claude-mas"'))   # junto a Enviar
        r = self.r
        self.assertEqual((r["menu_inicial"], r["menu_abierto"], r["menu_escape"]), (True, False, True))

    def test_letra_mas_pequena(self):
        import re
        m = re.search(r'#claude-panel\s*\{[^}]*\}', self.css)
        self.assertIsNotNone(m)
        self.assertIn("font-size: max(11px, 0.87em)", m.group(0))

    def test_sin_linea_de_resumen(self):
        r = self.r
        self.assertNotIn("lin-info", self.html)
        self.assertEqual(r["cargando"], "Cargando el montaje…")
        self.assertIn("no se pudo montar", r["error_estado"])
        self.assertIs(r["tocó_lin_info"], False)

    def test_ctrl_z_en_la_web_usa_la_api(self):
        self.assertEqual(self.web["web_simple"], ["/api/deshacer"])
        self.assertEqual(self.web["web_forzar"], ["{}", '{"forzar":true}'])
        for t in ('id="lin-deshacer"', 'id="lin-rehacer"', 'title="Deshacer (Ctrl+Z)"', 'aria-label="Deshacer (Ctrl+Z)"',
                  'title="Rehacer (Ctrl+Mayús+Z)"', 'aria-label="Rehacer (Ctrl+Mayús+Z)"'):
            self.assertIn(t, self.html)
        self.assertRegex(self.html, r'id="lin-rehacer"[^>]*\bdisabled\b')           # sin pila conocida, desactivado
        self.assertEqual(self.web["rehacer_sin_pila"], 0)                    # sin nada que rehacer, el atajo no hace nada
        self.assertEqual(self.web["rehacer_atajos"], ["/api/rehacer", "/api/rehacer"])    # Ctrl+Mayús+Z y Ctrl+Y
        self.assertEqual(self.web["rehacer_forzar"], ["{}", '{"forzar":true}'])
        self.assertEqual(self.web["pila_tras_rehacer"], [True, False])      # [rehacer.disabled, deshacer.disabled]

    def test_fichas_salen_del_contexto_enviado(self):
        r = self.r
        self.assertEqual(r["contexto_n"], [1, 2, 3])
        self.assertEqual(r["fichas_ns"], [1, 2, 3])
        self.assertEqual(r["fichas_refs"], r["contexto_refs"])

    def test_hover_dentro_del_mismo_clip_no_barre(self):
        self.assertEqual(self.r["hover_barridos"], [True, 0])
        self.assertEqual(self.r["hover_sigue"], "d1#0")

    def test_ctrl_z_deshace_en_la_linea(self):
        r = self.r
        self.assertEqual(r["ctrl_z"], ['claude_deshacer:{"forzar":false,"lote":null}', "api:linea"])      # por Rust: deja la nota a Claude
        self.assertEqual(r["ctrl_z_forzar"], [False, True])
        self.assertEqual(r["ctrl_z_sel"], [])
        self.assertEqual(r["app_rehacer"], ['claude_rehacer:{"forzar":false}', "claude_historial:null"])   # por Rust, no por /api/rehacer
        self.assertIsNone(r["app_rehacer_deshecho"])
        self.assertEqual(r["ctrl_z_campo"], 0)
        self.assertEqual(r["ctrl_z_otra_pestana"], 0)


ARNES_AUTO = r"""
const fs = require("fs"), vm = require("vm");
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
const pendientes = [], peticiones = [];
function fetch(ruta, op) {
  peticiones.push(ruta);
  return new Promise(res => pendientes.push({ ruta, op, responder: (d, status = 200) => res({ status, json: async () => d }) }));
}
let reloj = 0, sigId = 1; const temporizadores = new Map();
const setTimeout_ = (f, ms) => { const id = sigId++; temporizadores.set(id, { f, en: reloj + ms }); return id; };
const clearTimeout_ = id => { temporizadores.delete(id); };
const avanzar = async ms => {
  reloj += ms;
  for (const [id, t] of [...temporizadores]) if (t.en <= reloj) { temporizadores.delete(id); t.f(); }
  for (let k = 0; k < 20; k++) await esperar();
};
const document = U(), elementos = {};
document.querySelector = sel => elementos[sel] || (elementos[sel] = U());
const ctx = vm.createContext({
  document, window: U(), location: { hash: "" }, fetch, confirm: () => true,
  setTimeout: setTimeout_, clearTimeout: clearTimeout_, getComputedStyle: () => U(), requestAnimationFrame: () => 0, cancelAnimationFrame: () => {}, setInterval: () => 0, clearInterval: () => {}, console, performance, Date, Math, JSON, Promise, Map, Set, Array, Object,
  Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp,
});
ctx.window.__TAURI__ = undefined;
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
async function responder(trozo, d, status) {
  for (let i = 0; i < 50 && !pendientes.some(p => p.ruta.includes(trozo)); i++) await esperar();
  const i = pendientes.findIndex(p => p.ruta.includes(trozo));
  if (i < 0) throw new Error("sin petición a " + trozo);
  pendientes.splice(i, 1)[0].responder(d, status);
  for (let k = 0; k < 20; k++) await esperar();
}
const cuantas = trozo => peticiones.filter(r => r.includes(trozo)).length;
const res = {};
(async () => {
  for (let k = 0; k < 20; k++) await esperar();
  pendientes.length = 0; peticiones.length = 0; temporizadores.clear();
  const prep = () => run(`E.rev = "r0"; E.sid = "s1"; E.datos = {}; E.trozos = []; E.guardando = false; E.sucio = false;
                          AUTO.escenas = undefined;`);

  // clic: al momento
  prep();
  run(`tocado(true)`);
  res.clic_al_momento = cuantas("/api/segmento/s1");
  res.clic_texto = run(`$("#esc-estado-guardado").textContent`);
  await responder("/api/segmento/s1", { trozos: [] });
  res.clic_acabado = run(`[E.sucio, $("#esc-estado-guardado").textContent]`);
  await avanzar(1000);
  pendientes.length = 0;

  // escribir: una sola vez a los 400 ms del último cambio
  peticiones.length = 0; prep();
  run(`tocado()`); await avanzar(300);
  run(`tocado()`); await avanzar(300);
  run(`tocado()`); await avanzar(300);
  res.escribir_antes = cuantas("/api/segmento/s1");
  await avanzar(150);
  res.escribir_despues = cuantas("/api/segmento/s1");
  await responder("/api/segmento/s1", { trozos: [] });
  pendientes.length = 0;

  // uno en vuelo y uno pendiente
  peticiones.length = 0; prep();
  run(`tocado(true)`);
  run(`tocado(true)`); run(`tocado(true)`);
  res.vuelo_durante = cuantas("/api/segmento/s1");
  await responder("/api/segmento/s1", { trozos: [] });
  res.vuelo_tras_primero = cuantas("/api/segmento/s1");
  res.vuelo_sucio_mientras = run(`E.sucio`);
  await responder("/api/segmento/s1", { trozos: [] });
  res.vuelo_final = [cuantas("/api/segmento/s1"), run(`E.sucio`)];
  pendientes.length = 0;

  // rechazo: «No guardado», el cambio se queda y el siguiente lo reintenta
  peticiones.length = 0; prep();
  run(`tocado(true)`);
  await responder("/api/segmento/s1", { errores: ["trozo 1: no cabe"] }, 400);
  res.rechazo = run(`[E.sucio, $("#esc-estado-guardado").textContent]`);
  run(`tocado(true)`);
  res.reintenta = cuantas("/api/segmento/s1");
  await responder("/api/segmento/s1", { trozos: [] });
  res.reintentado = run(`[E.sucio, $("#esc-estado-guardado").textContent]`);

  // fotos: un clic guarda al momento; el campo de compases, a los 400 ms
  peticiones.length = 0; pendientes.length = 0;
  run(`P.rev = "r0"; P.sid = "f1"; P.datos = { candidatas: [] }; P.porNombre = new Map(); P.fotos = ["a.jpg"]; P.final = "a.jpg"; P.cpf = 2;
       P.guardando = false; AUTO.fotos = undefined;`);
  peticiones.length = 0;
  run(`tocadoFotos()`);
  res.fotos_clic = cuantas("/api/fotos/f1");
  await responder("/api/fotos/f1", { avisos: [] });
  peticiones.length = 0;
  run(`tocadoFotos(false)`); await avanzar(100);
  res.fotos_campo_antes = cuantas("/api/fotos/f1");
  await avanzar(400);
  res.fotos_campo_despues = cuantas("/api/fotos/f1");
  await responder("/api/fotos/f1", { avisos: [] });

  // música: soltar el recorte guarda al momento
  peticiones.length = 0; pendientes.length = 0;
  run(`M.rev = "r0"; M.sid = "s1"; M.cancion = "C"; M.ini = 0; M.fin = 4; M.guardando = false; AUTO.musica = undefined;
       M.datos = { segmentos: {}, canciones: [{ cancion: "C", compases: [0, 2, 4, 6, 8] }] };`);
  run(`programarGuardado("musica", true)`);
  res.musica_suelta = cuantas("/api/musica/s1");
  await responder("/api/musica/s1", { cancion: "C", inicio_s: 0, fin_s: 4, avisos: [] });
  pendientes.length = 0;

  // frases: un paso guarda al momento; escribir, a los 400 ms
  peticiones.length = 0; pendientes.length = 0;
  run(`globalThis.f = { id: "fr1", inicio_s: 1, fin_s: 2, _ini: 1, _fin: 2, _lead: 0.25, _cola: 0.25, duracion_clip_s: 10,
                        _sucia: false, _el: document, estado: "propuesta" };
       F.rev = "r0"; F.frases = [f]; F.guardando = new Set(); AUTO.frases = undefined;`);
  run(`limiteFrase(f, "inicio_s", 1.5, true)`);
  res.frase_paso = cuantas("/api/frases/fr1");
  await responder("/api/frases/fr1", { frase: { estado: "propuesta", inicio_s: 1.5, fin_s: 2 } });
  peticiones.length = 0;
  run(`limiteFrase(f, "fin_s", 2.5)`); await avanzar(100);
  res.frase_campo_antes = cuantas("/api/frases/fr1");
  await avanzar(400);
  res.frase_campo_despues = cuantas("/api/frases/fr1");
  await responder("/api/frases/fr1", { frase: { estado: "propuesta", inicio_s: 1.5, fin_s: 2.5 } });
  // --- estado y límites de una frase: una cola por frase ---
  const frase = () => run(`globalThis.f = { id: "fr1", inicio_s: 1, fin_s: 2, _ini: 1, _fin: 2, _lead: 0.25, _cola: 0.25, duracion_clip_s: 10,
                        _sucia: false, _el: document, estado: "propuesta" };
       F.rev = "r0"; F.frases = [f]; F.guardando = new Set(); AUTO.frases = undefined; AUTO.fotos = undefined; AUTO.escenas = undefined;
       AUTO.musica = undefined;`);
  const cuerpos = () => pendientes.filter(q => q.ruta.includes("/api/frases/fr1")).map(q => JSON.parse(q.op.body));
  // estado mientras se guardan los límites: salen los dos, y el segundo con lo último
  peticiones.length = 0; pendientes.length = 0; frase();
  run(`limiteFrase(f, "inicio_s", 1.5, true)`);
  run(`estadoFrase(f, "elegida")`);
  res.q_uno_en_vuelo = pendientes.length;
  await responder("/api/frases/fr1", { frase: { estado: "propuesta", inicio_s: 1.5, fin_s: 2 } });
  res.q_segundo = cuerpos();
  await responder("/api/frases/fr1", { frase: { estado: "elegida", inicio_s: 1.5, fin_s: 2 } });
  res.q_final = run(`[f.estado, f.inicio_s, f._sucia]`);
  // límites mientras se guarda el estado
  peticiones.length = 0; pendientes.length = 0; frase();
  run(`estadoFrase(f, "descartada")`);
  run(`limiteFrase(f, "fin_s", 3, true)`);
  res.q2_uno_en_vuelo = pendientes.length;
  await responder("/api/frases/fr1", { frase: { estado: "descartada", inicio_s: 1, fin_s: 2 } });
  res.q2_segundo = cuerpos();
  await responder("/api/frases/fr1", { frase: { estado: "descartada", inicio_s: 1, fin_s: 3 } });
  res.q2_final = run(`[f.estado, f.fin_s, f._sucia]`);
  // vaciarGuardados espera un estado en vuelo
  peticiones.length = 0; pendientes.length = 0; frase();
  run(`estadoFrase(f, "elegida")`);
  let acabo = false;
  const espera = run(`vaciarGuardados("frases")`).then(() => { acabo = true; });
  for (let k = 0; k < 20; k++) await esperar();
  res.espera_estado_antes = acabo;
  await responder("/api/frases/fr1", { frase: { estado: "elegida", inicio_s: 1, fin_s: 2 } });
  await espera;
  res.espera_estado_despues = acabo;

  // responderCambios: vacía el temporizador y no deja sucia; un rechazo sí
  const invocadas = [];
  ctx.window.__TAURI__ = { core: { invoke: async (n, a) => { invocadas.push({ n, a }); } } };
  peticiones.length = 0; pendientes.length = 0; frase();
  run(`st.pestana = "frases"; limiteFrase(f, "inicio_s", 1.5)`);   // en el temporizador
  const resp = run(`responderCambios(5, false)`);
  await responder("/api/frases/fr1", { frase: { estado: "propuesta", inicio_s: 1.5, fin_s: 2 } });
  await resp;
  res.resp_limpia = invocadas.filter(i => i.n === "cambios_respuesta").map(i => i.a);
  invocadas.length = 0; peticiones.length = 0; pendientes.length = 0; frase();
  run(`st.pestana = "frases"; limiteFrase(f, "inicio_s", 1.5)`);
  const resp2 = run(`responderCambios(6, false)`);
  await responder("/api/frases/fr1", { errores: ["límites no válidos"] }, 400);
  await resp2;
  res.resp_rechazo = invocadas.filter(i => i.n === "cambios_respuesta").map(i => i.a);
  ctx.window.__TAURI__ = undefined;

  // guardar() que lanza: «No guardado»
  GUARDA_LANZA: {
    run(`GUARDAR_DE.escenas = () => { throw new Error("roto"); }`);
    run(`programarGuardado("escenas", true)`);
    res.lanza = run(`$("#esc-estado-guardado").textContent`);
  }
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(NODE, "no hay node")
class TestGuardadoAutomatico(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run([NODE, "-e", ARNES_AUTO, "--", JS], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        import json
        cls.res = json.loads(r.stdout.strip().splitlines()[-1])

    def test_clic_guarda_al_momento(self):
        self.assertEqual(self.res["clic_al_momento"], 1)
        self.assertEqual(self.res["clic_texto"], "Guardando…")
        self.assertEqual(self.res["clic_acabado"], [False, "Guardado"])
        self.assertEqual(self.res["fotos_clic"], 1)
        self.assertEqual(self.res["musica_suelta"], 1)
        self.assertEqual(self.res["frase_paso"], 1)

    def test_escribir_guarda_a_los_400ms_una_vez(self):
        self.assertEqual((self.res["escribir_antes"], self.res["escribir_despues"]), (0, 1))
        self.assertEqual((self.res["fotos_campo_antes"], self.res["fotos_campo_despues"]), (0, 1))
        self.assertEqual((self.res["frase_campo_antes"], self.res["frase_campo_despues"]), (0, 1))

    def test_un_guardado_en_vuelo_y_uno_pendiente(self):
        self.assertEqual(self.res["vuelo_durante"], 1)            # tres cambios, un solo envío en vuelo
        self.assertEqual(self.res["vuelo_tras_primero"], 2)       # el pendiente sale al acabar el primero
        self.assertIs(self.res["vuelo_sucio_mientras"], True)
        self.assertEqual(self.res["vuelo_final"], [2, False])

    def test_rechazo_muestra_no_guardado_y_reintenta(self):
        self.assertEqual(self.res["rechazo"][0], True)
        self.assertTrue(self.res["rechazo"][1].startswith("No guardado: "))
        self.assertEqual(self.res["reintenta"], 2)
        self.assertEqual(self.res["reintentado"], [False, "Guardado"])

    def test_frase_estado_y_limites_en_cola(self):
        r = self.res
        self.assertEqual((r["q_uno_en_vuelo"], r["q_segundo"], r["q_final"]),
                         (1, [{"estado": "elegida", "rev_base": "r0"}], ["elegida", 1.5, False]))
        self.assertEqual((r["q2_uno_en_vuelo"], r["q2_segundo"], r["q2_final"]),
                         (1, [{"inicio_s": 1, "fin_s": 3, "rev_base": "r0"}], ["descartada", 3, False]))
        self.assertEqual((r["espera_estado_antes"], r["espera_estado_despues"]), (False, True))

    def test_responder_cambios_vacia_y_solo_un_rechazo_es_sucia(self):
        self.assertEqual(self.res["resp_limpia"], [{"seq": 5, "sucia": False, "pestana": "Frases"}])
        self.assertEqual(self.res["resp_rechazo"], [{"seq": 6, "sucia": True, "pestana": "Frases"}])

    def test_guardar_que_lanza_muestra_no_guardado(self):
        self.assertEqual(self.res["lanza"], "No guardado: roto")

    def test_sin_botones_guardar(self):
        base = os.path.join(RAIZ, "montador", "estudio_web")
        with open(os.path.join(base, "index.html"), encoding="utf-8") as fh: html = fh.read()
        with open(JS, encoding="utf-8") as fh: js = fh.read()
        for ident in ("esc-guardar", "fra-guardar", "fot-guardar", "mus-guardar", "guardar-frase"):
            self.assertNotIn(ident, html)
            self.assertNotIn(ident, js)
        self.assertNotIn("Guardar límites", html)
        self.assertNotIn("Guardar tramo", html)
        self.assertNotIn("resolverCambiosAntesDeEnviar", js)



JS_EDICION = os.path.join(RAIZ, "montador", "estudio_web", "edicion_linea.js")

ARNES_EDICION = r"""
const fs = require("fs"), vm = require("vm");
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
class El {
  constructor() {
    this.children = []; this.dataset = {}; this.oy = {}; this.hidden = false; this._t = ""; this.className = ""; this.disabled = false;
    const cl = new Set(); this.cl = cl;
    this.classList = { add: c => cl.add(c), remove: c => cl.delete(c), contains: c => cl.has(c),
                       toggle: (c, f) => { if (f === undefined ? !cl.has(c) : f) cl.add(c); else cl.delete(c); } };
    this.props = {}; this.style = { setProperty: (k, v) => { this.props[k] = v; }, removeProperty: k => { delete this.props[k]; } };
  }
  set textContent(v) { this._t = String(v); this.children = []; }
  get textContent() { return this._t + this.children.map(c => c.textContent).join(""); }
  append(...c) { this.children.push(...c); }
  addEventListener(t, f) { this.oy[t] = f; }
  setAttribute() {}
  remove() { this.quitado = true; }
}
const fetches = [], escuchas = {}, teclas = [], rafs = [];
let respEditar = { status: 200, d: { lote: "L1", cambios: [] } }, datosLinea = null;
async function fetch(ruta, op) {
  fetches.push({ ruta, body: op && op.body ? JSON.parse(op.body) : null });
  if (ruta.includes("/api/editar")) return { status: respEditar.status, json: async () => respEditar.d };
  if (ruta.includes("/api/linea")) return { status: 200, json: async () => datosLinea };
  return { status: 200, json: async () => ({ lote: "L0", ficheros: [] }) };
}
const els = {};
const document = U();
document.querySelector = sel => els[sel] || (els[sel] = U());
document.querySelectorAll = () => [];
document.createElement = () => new El();
document.addEventListener = (tipo, f) => { if (tipo === "keydown") teclas.push(f); };
for (const id of ["#lin-estado", "#lin-deshacer", "#lin-rehacer", ".tl-p-video"]) els[id] = new El();
els["#tl-scroll"] = U();
els["#tl-scroll"].addEventListener = (tipo, f) => { (escuchas[tipo] = escuchas[tipo] || []).push(f); };
els["#tl-scroll"].getBoundingClientRect = () => ({ left: 100, top: 0 });
els["#tl-scroll"].scrollLeft = 0;
const window = U();
window.addEventListener = () => {};
window.__MONTADOR_MEDIOS__ = undefined;
window.__TAURI__ = undefined;
class HTMLElement { constructor(escribe) { this.escribe = escribe; } matches() { return this.escribe; } }
const ctx = vm.createContext({
  HTMLElement, document, window, localStorage: { getItem: () => null, setItem: () => {} }, location: { hash: "" }, fetch, URLSearchParams,
  confirm: () => true, setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), console, performance, Date, Math, JSON, Promise,
  Map, Set, Array, Object, Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp,
  requestAnimationFrame: f => { rafs.push(f); return rafs.length; }, cancelAnimationFrame: () => {},
});
for (const f of process.argv[process.argv.length - 1].split("|")) vm.runInContext(fs.readFileSync(f, "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const pausa = async () => { for (let k = 0; k < 30; k++) await esperar(); };
const fotograma = () => { const hoy = rafs.splice(0); for (const f of hoy) f(); };

// 2 segmentos de 120 bpm en 4/4: compases cada 2 s. d1: A(0-4) B(4-6) C(6-12); d2: D(12-16)
const toma = (archivo, t, compases, extra = {}) => ({ archivo, entrada_s: 20, salida_s: 20 + compases * 2, trozo_entrada_s: 20, t_segmento_s: t,
  compases, duracion_clip_s: 60, trozo_salida_s: 30, voz: false, ancla: null, ...extra });
const linea = (orden, extraA = {}) => {
  const T = { A: toma("A.mp4", 0, 2, extraA), B: toma("B.mp4", 4, 1), C: toma("C.mp4", 6, 3), D: toma("D.mp4", 0, 2) };
  let t = 0;
  const d1 = orden.map(k => { const c = T[k]; const x = { ...c, t_segmento_s: t }; t += c.compases * 2; return x; });
  const mus = n => ({ cancion: "x", duracion_s: n * 2, compases: Array.from({ length: n + 1 }, (_, i) => i * 2) });
  return { titulo: "P", duracion_s: 16, segmentos: [
    { id: "d1", tipo: "clips", titulo: "Día 1", inicio_s: 0, duracion_s: 12, apertura_s: 0, musica: mus(6), tomas: d1, fotos: [], errores: [] },
    { id: "d2", tipo: "clips", titulo: "Día 2", inicio_s: 12, duracion_s: 4, apertura_s: 0, musica: mus(2), tomas: [T.D], fotos: [], errores: [] }] };
};
const cargar = async (orden, extraA) => { datosLinea = linea(orden, extraA); await run(`cargarLinea(null, st.seqNav)`); await pausa(); };
const clips = {};
const clip = clave => clips[clave] || (clips[clave] = Object.assign(new El(), { dataset: { clave } }));
const X = t => 100 + t * 10;
const evt = (x, extra = {}) => ({ button: 0, pointerId: 1, clientX: x, clientY: 10, ctrlKey: false, metaKey: false, shiftKey: false, ...extra });
const abajo = (clave, x, asa, extra = {}) => {
  const a = asa ? Object.assign(new El(), { dataset: { lado: asa } }) : null;
  const ev = evt(x, { target: { closest: s => (s === ".tl-clip" ? clip(clave) : s === ".tl-asa" ? a : null) }, ...extra });
  for (const f of escuchas.pointerdown) f(ev);
};
const mover = (x, extra) => { for (const f of escuchas.pointermove) f(evt(x, extra)); };
const soltar = async (x, extra) => { for (const f of escuchas.pointerup) f(evt(x, extra)); await pausa(); };
const editar = () => fetches.filter(f => f.ruta.includes("/api/editar")).map(f => f.body);
const lineas = () => fetches.filter(f => f.ruta.includes("/api/linea")).length;
const sel = () => run(`[...L.seleccion].sort()`);
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const res = {};
  run(`buscarLinea = () => {}; pintarPista = () => {}; pintarListaSegmentos = () => {}; pintarFichas = () => {};`);
  run(`st.pestana = "linea"; st.proyecto = { titulo: "P" }; L.pps = 10;`);
  await cargar(["A", "B", "C"]);
  const A = "d1/A.mp4@20.0", B = "d1/B.mp4@20.0", C = "d1/C.mp4@20.0";

  // --- imán y límites (funciones puras) ---
  const item = k => run(`L.items[${k}]`);
  res.iman_4_2 = run(`duracionImanada(L.items[0], 4.2, false)`);
  res.iman_sin = run(`duracionImanada(L.items[0], 4.2, true)`);
  res.iman_min = run(`duracionImanada(L.items[0], 0.1, false)`);
  res.limites = run(`limitesRecorte(L.items[0])`);
  res.limites_izq = run(`limitesRecorte(L.items[0], "fin")`);
  run(`delete L.items[0].toma.trozo_salida_s`);
  res.limites_izq_sin = run(`limitesRecorte(L.items[0], "fin")`);
  run(`L.items[0].toma.duracion_clip_s = 24; L.items[0].toma.trozo_entrada_s = 20;`);
  res.limites_fin = run(`limitesRecorte(L.items[0])`);
  res.iman_tope = run(`duracionImanada(L.items[0], 100, false)`);
  await cargar(["A", "B", "C"]);

  // --- 50 pointermove: ni una llamada y como mucho un repintado por fotograma ---
  fetches.length = 0; rafs.length = 0; run(`EDL.pinturas = 0`);
  abajo("d1#0", X(4), "der");
  for (let i = 1; i <= 50; i++) mover(X(4) + i * 0.5);
  res.mov_llamadas = fetches.length; res.mov_rafs = rafs.length; res.mov_pinturas_antes = run(`EDL.pinturas`);
  fotograma();
  res.mov_pinturas = run(`EDL.pinturas`);
  res.mov_etiqueta = els[".tl-p-video"].children[0].children[0].children[0].textContent;
  res.mov_capa = els[".tl-p-video"].children.length;
  // --- borde derecho: ajustar, anclar inicio ---
  datosLinea = linea(["A", "B", "C"]);
  respEditar = { status: 200, d: { lote: "L1", cambios: [{ ref_antes: A, ref: A }] } };
  await soltar(X(4) + 25);
  res.derecho = editar(); res.derecho_lineas = lineas(); res.derecho_sel = sel(); res.capa_quitada = els[".tl-p-video"].children[0].quitado === true;

  // --- borde izquierdo: ajustar, anclar fin; la ref cambia y la selección la sigue ---
  fetches.length = 0; await cargar(["A", "B", "C"]); fetches.length = 0;
  datosLinea = linea(["A", "B", "C"], { trozo_entrada_s: 22 });
  respEditar = { status: 200, d: { lote: "L2", cambios: [{ ref_antes: A, ref: "d1/A.mp4@22.0" }] } };
  abajo("d1#0", X(0), "izq"); mover(X(0) + 20); fotograma(); await soltar(X(0) + 20);
  res.izquierdo = editar(); res.izq_sel = sel(); res.izq_ref = run(`refDe(L.items[L.items.findIndex(x => L.seleccion.has(x.clave))])`);

  // --- rechazo: mensaje en la barra de estado y sin recarga ---
  await cargar(["A", "B", "C"]); fetches.length = 0;
  respEditar = { status: 400, d: { errores: ["no caben los compases en su sitio del tramo"] } };
  abajo("d1#2", X(12), "der"); mover(X(12) - 30); await soltar(X(12) - 30);
  res.rechazo = { texto: els["#lin-estado"].textContent, error: els["#lin-estado"].cl.has("error"), lineas: lineas(), editar: editar().length };

  // --- menos de 6 px: es un clic ---
  fetches.length = 0; rafs.length = 0; run(`limpiarSeleccion()`);
  abajo("d1#1", X(5)); mover(X(5) + 3); await soltar(X(5) + 3);
  res.clic = { llamadas: fetches.filter(f => f.ruta.includes("/api/editar")).length, rafs: rafs.length, sel: sel() };

  // --- mover al hueco ---
  respEditar = { status: 200, d: { lote: "L3", cambios: [{ ref_antes: B, ref: B }] } };
  fetches.length = 0; await cargar(["A", "B", "C"]); fetches.length = 0;
  datosLinea = linea(["B", "A", "C"]);
  abajo("d1#1", X(5)); mover(X(11.9)); fotograma(); await soltar(X(11.9));
  res.mover_tras = editar();
  fetches.length = 0; await cargar(["A", "B", "C"]); fetches.length = 0;
  datosLinea = linea(["B", "A", "C"]);
  abajo("d1#1", X(5)); mover(X(0.5)); await soltar(X(0.5));
  res.mover_inicio = editar(); res.mover_sel = sel(); res.mover_sel_ref = run(`L.items.filter(x => L.seleccion.has(x.clave)).map(refDe)`);
  // en su mismo sitio: nada
  await cargar(["A", "B", "C"]); fetches.length = 0;
  abajo("d1#1", X(5)); mover(X(4.5)); await soltar(X(4.5));
  res.mover_mismo = editar();
  // varios, en el orden de la línea aunque se eligieran al revés
  await cargar(["A", "B", "C"]); fetches.length = 0;
  run(`seleccionar("d1#1"); seleccionar("d1#0", { aditivo: true })`);
  datosLinea = linea(["C", "A", "B"]);
  abajo("d1#1", X(5)); res.varios_sel_al_pulsar = sel(); mover(X(11.9)); await soltar(X(11.9));
  res.varios = editar();
  // clic en uno de varios elegidos: se queda solo ese
  await cargar(["A", "B", "C"]); fetches.length = 0;
  run(`seleccionar("d1#1"); seleccionar("d1#0", { aditivo: true })`);
  abajo("d1#1", X(5)); await soltar(X(5));
  res.varios_clic = sel();

  // --- fuera del segmento ---
  await cargar(["A", "B", "C"]); fetches.length = 0;
  abajo("d1#1", X(5)); mover(X(13)); fotograma();
  res.hueco_fuera = run(`huecoDestino(x_(13))`);
  res.hueco_dentro = run(`huecoDestino(x_(11.9))`);
  res.cursor_fuera = els["#tl-scroll"].style.cursor;
  await soltar(X(13));
  res.fuera_editar = editar().length;
  res.hueco_sin_arrastre = run(`huecoDestino(x_(5))`);
  // Escape cancela
  abajo("d1#1", X(5)); mover(X(11.9));
  for (const f of teclas) f({ key: "Escape", ctrlKey: false, metaKey: false, altKey: false, target: null, preventDefault() {}, stopPropagation() {} });
  await soltar(X(11.9));
  res.escape = editar().length;

  // --- fluidez: con el arrastre en marcha, un fotograma no recorre la línea ni mide el DOM ---
  const cuenta = { filter: 0, refDe: 0, rect: 0 };
  const rectOriginal = els["#tl-scroll"].getBoundingClientRect;
  els["#tl-scroll"].getBoundingClientRect = () => { cuenta.rect++; return rectOriginal(); };
  res.fluidez = {};
  for (const modo of ["mover", "borde"]) {
    await cargar(["A", "B", "C"]); fetches.length = 0;
    globalThis.__cuenta = cuenta;
    ctx.__cuenta = cuenta;
    run(`(() => { const o = refDe; refDe = (...a) => { __cuenta.refDe++; return o(...a); };
      L.items.filter = function (...a) { __cuenta.filter++; return Array.prototype.filter.apply(this, a); }; })()`);
    if (modo === "mover") abajo("d1#1", X(5)); else abajo("d1#0", X(4), "der");
    mover(X(5) + 8); fotograma();                       // aquí empieza el arrastre y se precalcula todo
    cuenta.filter = cuenta.refDe = cuenta.rect = 0; run(`EDL.pinturas = 0`);
    for (let i = 1; i <= 50; i++) mover(X(5) + 8 + i * 2);
    fotograma();
    res.fluidez[modo] = { ...cuenta, pinturas: run(`EDL.pinturas`) };
    if (modo === "mover") {
      els["#tl-scroll"].scrollLeft = 50;
      for (const f of escuchas.scroll || []) f({});
      res.origen_tras_scroll = run(`EDL.gesto.origen`);
      els["#tl-scroll"].scrollLeft = 0;
    }
    run(`edicionCancelar()`);
    run(`refDe = refDe`);
  }
  res.hay_escucha_scroll = (escuchas.scroll || []).length > 0;
  els["#tl-scroll"].getBoundingClientRect = rectOriginal;

  // --- asas de recorte: ancho según el clip y zona para moverlo (el clip B mide 2 s) ---
  res.asa_anchos = run(`[5, 11.9, 12, 29.9, 30, 200].map(anchoAsa)`);
  res.asa_clases = {};
  for (const pps of [3, 10, 20]) res.asa_clases[pps] = run(`L.pps = ${pps}; claseAsas(x_(L.items[1].fin) - x_(L.items[1].ini))`);
  await cargar(["A", "B", "C"]); fetches.length = 0;
  run(`L.pps = 3`);                                          // B: 6 px; el asa izquierda lo cubriría entero
  abajo("d1#1", 100 + 5 * 3, "izq");
  res.asa_6px = run(`EDL.gesto && EDL.gesto.tipo`);
  run(`edicionCancelar()`);
  run(`L.pps = 10`);                                         // B: 20 px: aquí el asa sí recorta
  abajo("d1#1", 100 + 4 * 10 + 1, "izq");
  res.asa_20px = run(`EDL.gesto && EDL.gesto.tipo`);
  run(`edicionCancelar()`);
  // la línea de inserción aparece al mover y no al recortar
  abajo("d1#1", X(5)); mover(X(8)); fotograma();
  res.insercion_mover = run(`EDL.capa.hueco.style.display`);
  run(`edicionCancelar()`);
  abajo("d1#0", X(4), "der"); mover(X(4) + 20); fotograma();
  res.insercion_recorte = run(`EDL.capa.hueco.style.display`);
  run(`edicionCancelar()`);

  // --- deshacer: botón y Ctrl+Z (no en un campo) ---
  fetches.length = 0;
  els["#lin-deshacer"].oy.click(); await pausa();
  res.boton = fetches.filter(f => f.ruta.includes("deshacer")).length;
  fetches.length = 0;
  const z = target => { for (const f of teclas) f({ key: "z", ctrlKey: true, metaKey: false, altKey: false, shiftKey: false, target, preventDefault() {}, stopPropagation() {} }); };
  z(null); await pausa();
  res.ctrl_z = fetches.filter(f => f.ruta.includes("deshacer")).length;
  fetches.length = 0; z(new HTMLElement(true)); await pausa();
  res.ctrl_z_campo = fetches.filter(f => f.ruta.includes("deshacer")).length;
  // …y se queda donde estaba, con lo elegido, aunque el segmento de las otras pestañas sea otro
  run(`globalThis.__idas = []; buscarLinea = t => { __idas.push(t); }; st.seg.todos = "d2"; L.t = 5; L.seleccion = new Set(["d1#1"])`);
  await run(`deshacerUltimo()`); await pausa();
  res.deshacer_sitio = { idas: run(`__idas`), sel: sel() };
  run(`buscarLinea = () => {}; st.seg.todos = null`);
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _edicion():
    import json
    r = subprocess.run([NODE, "-e", ARNES_EDICION, "--", JS + "|" + JS_EDICION], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestEdicionLinea(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _edicion()

    def test_iman_a_compases(self):
        r = self.r["iman_4_2"]
        self.assertEqual(r["compases"], 2)
        self.assertAlmostEqual(r["dur_s"], 4.05)                      # 4,0 + MARGEN_2C
        self.assertAlmostEqual(self.r["iman_min"]["dur_s"], 2.05)     # nunca menos de un compás

    def test_mayus_sin_iman(self):
        r = self.r["iman_sin"]
        self.assertIsNone(r["compases"])
        self.assertAlmostEqual(r["dur_s"], 4.2)

    def test_limites_original(self):
        self.assertEqual(self.r["limites"], {"min_s": 2, "max_s": 40})               # 60 - 20 s de fichero por delante
        self.assertEqual(self.r["limites_fin"], {"min_s": 2, "max_s": 4})            # 24 - 20
        self.assertLessEqual(self.r["iman_tope"]["dur_s"], 4)
        # borde izquierdo: hasta el final del trozo (30), no el de la toma centrada (24); sin él, el de la toma
        self.assertEqual(self.r["limites_izq"], {"min_s": 2, "max_s": 30})
        self.assertEqual(self.r["limites_izq_sin"], {"min_s": 2, "max_s": 24})

    def test_fotograma_sin_recorrer_la_linea_ni_medir_el_dom(self):
        for modo in ("mover", "borde"):
            r = self.r["fluidez"][modo]
            self.assertEqual((r["filter"], r["refDe"], r["rect"]), (0, 0, 0), modo)
            self.assertEqual(r["pinturas"], 1, modo)                   # 50 movimientos, un repintado
        self.assertTrue(self.r["hay_escucha_scroll"])
        self.assertEqual(self.r["origen_tras_scroll"], 50)             # al desplazarse la línea se vuelve a medir

    def test_soltar_borde_derecho_llama_ajustar_anclar_inicio(self):
        self.assertEqual(self.r["derecho"], [{"accion": "ajustar", "refs": ["d1/A.mp4@20.0"], "duracion": 6.05, "anclar": "inicio"}])
        self.assertEqual(self.r["derecho_lineas"], 1)                  # una sola recarga
        self.assertTrue(self.r["capa_quitada"])

    def test_soltar_borde_izquierdo_anclar_fin(self):
        self.assertEqual(self.r["izquierdo"], [{"accion": "ajustar", "refs": ["d1/A.mp4@20.0"], "duracion": 2.05, "anclar": "fin"}])

    def test_rechazo_vuelve_y_avisa(self):
        r = self.r["rechazo"]
        self.assertEqual(r["texto"], "no caben los compases en su sitio del tramo")
        self.assertTrue(r["error"])
        self.assertEqual((r["editar"], r["lineas"]), (1, 0))           # se intentó una vez y no se recargó

    def test_pointermove_no_llama_api(self):
        r = self.r
        self.assertEqual(r["mov_llamadas"], 0)
        self.assertLessEqual(r["mov_rafs"], 1)
        self.assertEqual(r["mov_pinturas_antes"], 0)
        self.assertEqual(r["mov_pinturas"], 1)                         # 50 movimientos, un repintado
        self.assertEqual(r["mov_capa"], 1)
        self.assertEqual(r["mov_etiqueta"], "3 compases · 6,0 s")

    def test_asas_segun_el_ancho_del_clip(self):
        self.assertEqual(self.r["asa_anchos"], [0, 0, 4, 4, 10, 10])         # < 12 px sin asas, < 30 px de 4 px
        self.assertEqual(self.r["asa_clases"], {"3": "minimo", "10": "estrecho", "20": ""})   # cambia con el zoom

    def test_clip_de_6_px_se_mueve_aunque_se_pulse_su_asa(self):
        self.assertEqual(self.r["asa_6px"], "mover")
        self.assertEqual(self.r["asa_20px"], "borde")                        # con sitio, el asa recorta como siempre

    def test_linea_de_insercion_solo_al_mover(self):
        self.assertEqual(self.r["insercion_mover"], "block")
        self.assertEqual(self.r["insercion_recorte"], "none")

    def test_arrastre_menor_6px_es_clic(self):
        self.assertEqual(self.r["clic"], {"llamadas": 0, "rafs": 0, "sel": ["d1#1"]})

    def test_mover_al_hueco(self):
        self.assertEqual(self.r["mover_tras"], [{"accion": "mover", "refs": ["d1/B.mp4@20.0"], "tras": "d1/C.mp4@20.0"}])
        self.assertEqual(self.r["mover_inicio"], [{"accion": "mover", "refs": ["d1/B.mp4@20.0"], "inicio": True}])
        self.assertEqual(self.r["mover_mismo"], [])
        self.assertEqual(self.r["mover_sel_ref"], ["d1/B.mp4@20.0"])
        self.assertEqual(self.r["mover_sel"], ["d1#0"])                # B es ahora el primero

    def test_mover_varios_en_orden(self):
        self.assertEqual(self.r["varios_sel_al_pulsar"], ["d1#0", "d1#1"])   # pulsar uno de varios no los suelta
        self.assertEqual(self.r["varios"], [{"accion": "mover", "refs": ["d1/A.mp4@20.0", "d1/B.mp4@20.0"], "tras": "d1/C.mp4@20.0"}])
        self.assertEqual(self.r["varios_clic"], ["d1#1"])

    def test_hueco_fuera_de_segmento_es_null(self):
        r = self.r
        self.assertIsNone(r["hueco_fuera"])
        self.assertEqual(r["hueco_dentro"], {"sid": "d1", "trasRef": "d1/C.mp4@20.0", "x": 120})
        self.assertEqual(r["cursor_fuera"], "not-allowed")
        self.assertEqual((r["fuera_editar"], r["escape"]), (0, 0))
        self.assertIsNone(r["hueco_sin_arrastre"])

    def test_ctrl_z_deshace_salvo_en_campo(self):
        r = self.r
        self.assertEqual((r["boton"], r["ctrl_z"], r["ctrl_z_campo"]), (1, 1, 0))

    def test_deshacer_no_mueve_el_cabezal(self):
        self.assertEqual(self.r["deshacer_sitio"], {"idas": [5], "sel": ["d1#1"]})

    def test_seleccion_sigue_ref_nueva_tras_recarga(self):
        self.assertEqual(self.r["izq_sel"], ["d1#0"])
        self.assertEqual(self.r["izq_ref"], "d1/A.mp4@22.0")

    def test_html_tiene_boton_y_script(self):
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            h = f.read()
        self.assertIn('id="lin-deshacer"', h)
        self.assertIn('src="edicion_linea.js"', h)
        self.assertNotIn("claude-deshacer", h)


ARNES_CALIDAD = r"""
const fs = require("fs"), vm = require("vm");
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
const modo = process.argv[process.argv.length - 2];       // «app» o «web»
const enApp = modo === "app";
let ahora = 1000;
const lineaNueva = { segmentos: [{ id: "d1", tipo: "clips", tomas: [
  { archivo: "A.mp4", proxy_ligero: ".cache/proxies-240/A.mp4" }, { archivo: "B.mp4", proxy_ligero: ".cache/proxies-240/B.mp4" }] }] };
async function fetch(u) { return { status: 200, json: async () => (String(u).includes("/api/linea") ? lineaNueva : {}) }; }
process.on("unhandledRejection", () => {});
function video(nombre) {
  const clases = new Set(), v = {
    nombre, hidden: true, dataset: {}, style: {}, readyState: 0, seeking: false, paused: true, muted: true, seeks: [],
    cambiosDeSrc: 0, _ct: 0,
    classList: { add: c => clases.add(c), remove: c => clases.delete(c), contains: c => clases.has(c),
                 toggle: (c, on) => { if (on) clases.add(c); else clases.delete(c); } },
    get currentTime() { return v._ct; }, set currentTime(x) { v._ct = x; v.seeks.push(x); },
    set src(s) { v.cambiosDeSrc++; v._src = s; v.readyState = 0; }, get src() { return v._src; },
    play() { v.paused = false; return Promise.resolve(); }, pause() { v.paused = true; },
    addEventListener() {}, removeEventListener() {},
  };
  return v;
}
const va = video("a"), vb = video("b");
const els = { "#lin-va": va, "#lin-vb": vb };
const invocaciones = [], oyentes = {}, almacen = {};
const selectores = [];
const sel = { value: "normal", addEventListener: (t, f) => { sel.cambio = f; } };
els["#tl-calidad"] = sel;
const estado = { hidden: false, textContent: "", classList: { toggle() {} } };
els["#tl-calidad-estado"] = estado;
const etq = { hidden: false }; els["#tl-calidad-etq"] = etq;
const document = U();
document.querySelector = s => els[s] || (els[s] = U());
const window = U();
window.__TAURI__ = enApp ? {
  core: { invoke: async (n, a) => {
    if (n === "api") return { estado: 200, cuerpo: a && a.op === "linea" ? lineaNueva : {} };
    invocaciones.push(n); return null; } },
  event: { listen: async (n, f) => { oyentes[n] = f; return () => {}; } },
} : undefined;
window.__MONTADOR_MEDIOS__ = "http://127.0.0.1:1/k/";
class HTMLElement { constructor(e) { this.escribe = e; } matches() { return this.escribe; } }
const ctx = vm.createContext({
  HTMLElement, document, window, location: { hash: "" }, fetch, confirm: () => true, performance: { now: () => ahora },
  localStorage: { getItem: k => (k in almacen ? almacen[k] : null), setItem: (k, v) => { almacen[k] = v; } },
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
  console, Date, Math, JSON, Promise, Map, Set, Array, Object, Number, String, Infinity, Symbol, URLSearchParams,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const toma = (a, lig) => ({ archivo: a, proxy: "proxies/" + a, proxy_ligero: lig ? ".cache/proxies-240/" + a : null, entrada_s: 10, salida_s: 15 });
const seg = { id: "d1", tipo: "clips" };
(async () => {
  for (let k = 0; k < 20; k++) await esperar();
  const res = {};
  const poner = (ligA, ligB) => run(`L.datos = { segmentos: [{ id: "d1", tipo: "clips", tomas: [${JSON.stringify(toma("A.mp4", ligA))}, ${JSON.stringify(toma("B.mp4", ligB))}] }] };
    L.items = L.datos.segmentos[0].tomas.map((t, k) => ({ clave: "d1#" + k, tipo: "video", seg: ${JSON.stringify(seg)}, ini: k * 5, fin: k * 5 + 5, toma: t }));
    L.total = 10; L.t = 0; st.pestana = "linea";`);
  // 1. ligera con ligeros
  poner(true, true);
  await run(`fijarCalidad("ligera")`);
  res.invocado_con_todos = invocaciones.slice();
  run(`reproducirLinea()`); run(`pintarLinea()`);
  res.src_a = va.src; res.src_b = vb.src;
  // 2. cambiar a normal en plena reproducción: el de delante sigue; el precargado se recarga
  const srcAntes = va.cambiosDeSrc;
  await run(`fijarCalidad("normal")`); run(`pintarLinea()`);
  res.delante_src_cambios = va.cambiosDeSrc - srcAntes;
  res.delante_src = va.src; res.b_src_tras_cambio = vb.src;
  // 3. ligera sin ligero en la toma B: usa el normal
  await run(`fijarCalidad("ligera")`);
  res.proxyDe = run(`[proxyDe(L.items[0].toma), proxyDe({ proxy: "proxies/Z.mp4", proxy_ligero: null })]`);
  // 4. elegir ligera sin ligeros lanza generar (una sola vez)
  invocaciones.length = 0;
  poner(false, false);
  await run(`fijarCalidad("normal")`); await run(`fijarCalidad("ligera")`);
  res.lanza = invocaciones.slice();
  res.aviso = estado.textContent;
  await run(`lanzarLigeros()`);
  res.no_repite = invocaciones.length;
  // 5. fin de la tarea: se pone proxy_ligero sin recargar la línea
  if (enApp) {
    await oyentes["tarea-progreso"]({ payload: { tipo: "ligeros", evento: { paso: "proxy", i: 2, n: 5 } } });
    res.progreso = estado.textContent;
    await oyentes["tarea-fin"]({ payload: { tipo: "ligeros", ok: true, resultado: {} } });
    res.tras_fin = run(`L.items.map(x => x.toma.proxy_ligero)`);
    await oyentes["calidad-previa"]({ payload: "normal" });
    res.menu = run(`CAL.actual`);
    res.etq_oculta = etq.hidden;
  } else {
    res.guardado = almacen["montador.calidad_previa"];
    res.web_sin_invocar = invocaciones.length;
  }
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _calidad(modo):
    import json
    r = subprocess.run([NODE, "-e", ARNES_CALIDAD, "--", modo, JS], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestCalidad(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _calidad("app")
        cls.web = _calidad("web")

    def test_ligera_usa_proxy_ligero(self):
        self.assertIn("proxies-240/A.mp4", self.app["src_a"])
        self.assertNotIn("generar_ligeros", self.app["invocado_con_todos"])           # nada que generar si ya están todos

    def test_ligera_sin_ligero_usa_normal(self):
        self.assertEqual(self.app["proxyDe"], [".cache/proxies-240/A.mp4", "proxies/Z.mp4"])

    def test_cambiar_calidad_no_corta_la_reproduccion(self):
        self.assertEqual(self.app["delante_src_cambios"], 0)           # el clip actual sigue como estaba
        self.assertIn("proxies-240/A.mp4", self.app["delante_src"])
        self.assertIn("proxies/B.mp4", self.app["b_src_tras_cambio"])   # el siguiente ya va con la calidad nueva

    def test_elegir_ligera_sin_ligeros_lanza_generar(self):
        self.assertEqual(self.app["lanza"], ["generar_ligeros"])
        self.assertEqual(self.app["no_repite"], 1)
        self.assertEqual(self.app["progreso"], "Preparando la vista ligera: 2 de 5")
        self.assertEqual(self.app["tras_fin"], [".cache/proxies-240/A.mp4", ".cache/proxies-240/B.mp4"])
        self.assertEqual(self.app["menu"], "normal")                    # el evento del menú Ver cambia la calidad
        self.assertTrue(self.app["etq_oculta"])                         # en la app se elige en el menú

    def test_web_guarda_en_localStorage(self):
        self.assertEqual(self.web["guardado"], "ligera")
        self.assertEqual(self.web["web_sin_invocar"], 0)               # la web no genera: usa los que haya
        self.assertIn("no los genera", self.web["aviso"])              # y avisa de que faltan
        self.assertNotIn("no los genera", self.app["aviso"])           # (la app sí los genera)

    def test_la_url_del_ligero_es_proxies_240(self):
        with open(JS, encoding="utf-8") as f:
            js = f.read()
        self.assertIn("proxies-240/", js)
        self.assertNotIn(".cache", self.app["src_a"])
        self.assertEqual(self.app["src_a"], "http://127.0.0.1:1/k/proxies-240/A.mp4")


class TestBordesDeClipYTextoCentrado(unittest.TestCase):
    """Tarea 4 del pulido: hueco y asas de los clips, y texto centrado con `text-box` (el aspecto se comprueba en WebKitGTK)."""
    @classmethod
    def setUpClass(cls):
        web = os.path.join(RAIZ, "montador", "estudio_web")
        cls.css = open(os.path.join(web, "estudio.css"), encoding="utf-8").read()
        cls.js = open(os.path.join(web, "estudio.js"), encoding="utf-8").read()

    def test_hueco_de_2_px_y_franja(self):
        self.assertRegex(self.css, r"\.tl-clip \{[^}]*border-width: 0 1px")             # 1 px por lado: 2 px entre clips
        self.assertRegex(self.css, r"\.tl-clip \{[^}]*--franja-alto: 14px")
        self.assertRegex(self.css, r"\.tl-clip \.tl-etq \{[^}]*background: var\(--franja\)")
        self.assertRegex(self.js, r"const ALTO_MINI = 42;")                              # 56 - 14: las miniaturas van bajo la franja

    def test_asas_de_10_px_y_4_en_clips_estrechos(self):
        self.assertRegex(self.css, r"\.tl-asa \{[^}]*width: 10px")
        self.assertRegex(self.css, r"\.tl-clip\.estrecho \.tl-asa \{ width: 4px; \}")
        self.assertNotRegex(self.css, r"rgba\(0, 0, 0, \.55\);\n\s*display: none")        # el filo de la línea de inserción es un token
        self.assertRegex(self.js, r"const ANCHO_ESTRECHO = 30;")
        self.assertIn("const ANCHO_MINIMO = 12;", self.js)
        self.assertIn("if (!ap && anchoAsa(ancho) > 0) for", self.js)         # un clip mínimo no lleva asas
        self.assertRegex(self.css, r"\.tl-clip:hover \.tl-asa::after \{ opacity")           # las asas se ven al pasar por el clip

    def test_sin_acento_en_los_clips(self):
        clips = self.css[self.css.index("Hueco de 2 px"):self.css.index(".tl-seg .tl-etq")]
        asas = self.css[self.css.index(".tl-asa {"):self.css.index(".tl-clip.arrastrado")]
        insercion = self.css[self.css.index(".tl-fantasma-hueco {"):self.css.index("/* fotos en la línea")]
        for trozo in (clips, asas, insercion):
            self.assertNotIn("--acento", trozo)
            self.assertNotIn("--cabezal", trozo)
            self.assertNotIn("--hilo-f", trozo)

    def test_un_boton_de_simbolo_dice_su_nombre_y_su_dibujo_existe(self):
        raiz = os.path.join(RAIZ, "montador", "estudio_web")
        html = open(os.path.join(raiz, "index.html"), encoding="utf-8").read()
        botones = re.findall(r"<button\b([^>]*)>(.*?)</button>", html, re.S)
        for atr, dentro in botones:
            if not re.sub(r"<[^>]*>", "", dentro).strip():             # sin palabras a la vista
                self.assertRegex(atr, r'aria-label="[^"]+"|class="plegador"|id="compilar-texto"|data-(pista|herramienta)=', atr)
            self.assertEqual(atr.count("class="), min(1, atr.count("class=")), atr)
        js = "".join(open(os.path.join(raiz, f), encoding="utf-8").read() for f in sorted(os.listdir(raiz)) if f.endswith(".js"))
        tabla = js[js.index("const INS_ICONOS = {"):]; tabla = tabla[:tabla.index("};")]
        usados = set(re.findall(r': "([a-z-]+)"', tabla)) | set(re.findall(r'class="ico ([a-z-]+)"', html)) | set(re.findall(r'icono\("([a-z-]+)"\)', js)) \
            | set(re.findall(r'soloIcono\([^;]*?, "([a-z-]+)",', js))
        self.assertGreater(len(usados), 15)
        self.assertIn(".ico-btn[hidden], .solo-ico[hidden] { display: none; }", self.css)      # su `display` pisaba al atributo
        for u in usados:
            self.assertIn(f".ico.{u} {{", self.css)

    def test_rotulos_sueltos_en_su_propio_elemento(self):
        html = open(os.path.join(RAIZ, "montador", "estudio_web", "index.html"), encoding="utf-8").read()
        for t in ("Tema", "Calidad", "Seguir el cabezal", "Segmento", "Canción", "Con voz", "Ocultar descartados"):
            self.assertIn(f'<span class="rotulo">{t}</span>', html)       # un texto anónimo en un flex no se recorta con text-box
        self.assertIn('rot.className = "rotulo"', self.js)                 # el «bucle» del reproductor, generado en JS
        self.assertRegex(self.css, r"\.rotulo, [^{]*\{ text-box: trim-both cap alphabetic; \}")

    def test_text_box_en_controles_de_una_linea(self):
        m = re.search(r"([^{}]*)\{ text-box: trim-both cap alphabetic; \}", self.css)
        self.assertIsNotNone(m)
        for sel in ("button", ".balance", ".tl-etq-nombre", ".tl-menu button"):
            self.assertIn(sel, m.group(1))
        self.assertRegex(self.css, r"button \{ padding-block: calc\(3px \+ var\(--trim\)\); \}")   # la altura no cambia


ARNES_ONDA = r"""
const fs = require("fs"), vm = require("vm");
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
const peticiones = [], dibujos = [];
let estadoPicos = 200, binario = null;
async function fetch(ruta) {
  peticiones.push(ruta);
  if (ruta.startsWith("/api/picos")) return { status: estadoPicos, ok: estadoPicos === 200, json: async () => estadoPicos === 200 ? { picos: "audio/c.picos" } : { errores: ["no"] } };
  return { status: 200, ok: true, arrayBuffer: async () => binario, json: async () => ({}) };
}
function lienzo(ancho) {
  const rects = [], trazos = [];
  const g = { scale() {}, translate() {}, beginPath() {}, stroke() {}, fill() {}, closePath() {}, save() {}, restore() {},
    moveTo(x, y) { trazos.push(["m", x, y]); }, lineTo(x, y) { trazos.push(["l", x, y]); },
    fillRect(x, y, w, h) { rects.push({ x, y, w, h, alfa: g.globalAlpha }); }, clearRect() {}, globalAlpha: 1 };
  return { clientHeight: 52, clientWidth: ancho, style: {}, rects, trazos, getContext: () => g };
}
const sc = new Proxy({ scrollLeft: 0, clientWidth: 400 }, { get: (t, k) => k in t ? t[k] : U() });
const els = { "#tl-scroll": sc };
const document = U();
document.querySelector = sel => els[sel] || U();
const window = U();
window.__TAURI__ = undefined; window.__MONTADOR_MEDIOS__ = undefined; window.devicePixelRatio = 1;
const ctx = vm.createContext({
  document, window, location: { hash: "" }, fetch, confirm: () => true, URLSearchParams,
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, performance, Date, Math, JSON, Promise, Map, Set, Array, Object,
  Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp, Int8Array, Float32Array, Uint8Array, ArrayBuffer, DataView, Error,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
function fichero(pares, porSeg = 200, cuantos = pares.length) {
  const b = new Uint8Array(12 + 2 * pares.length);
  b.set([80, 73, 67, 79, 83, 49]);
  const dv = new DataView(b.buffer);
  dv.setUint16(6, porSeg, true); dv.setUint32(8, cuantos, true);
  pares.forEach(([a, c], i) => { b[12 + 2 * i] = a & 255; b[13 + 2 * i] = c & 255; });
  return b.buffer;
}
ctx.fichero = fichero; ctx.lienzo = lienzo; ctx.sc = sc; ctx.dibujos = dibujos;
(async () => {
  for (let k = 0; k < 20; k++) await esperar();
  const res = {};
  peticiones.length = 0;
  const buenos = [[-10, 20], [-30, 5], [0, 0], [-127, 127]];
  ctx.buf = fichero(buenos);
  res.leer = run(`(() => { const p = leerPicos(buf); return { porSeg: p.porSeg, min: Array.from(p.min), max: Array.from(p.max) }; })()`);
  ctx.malaMagia = (() => { const b = new Uint8Array(fichero(buenos)); b[0] = 88; return b.buffer; })();
  ctx.corto = fichero(buenos, 200, 5);
  ctx.largo = new Uint8Array(fichero(buenos).byteLength + 2).buffer;
  res.invalidos = run(`[leerPicos(malaMagia), leerPicos(corto), leerPicos(new ArrayBuffer(4)), leerPicos(null)]`);
  // reducción por píxel: 8 pares a 2 por segundo "lógico" (porSeg=4): 2 s visibles en 2 px = 4 pares por píxel
  ctx.p8 = fichero([[-1, 1], [-5, 2], [-2, 9], [-3, 3], [-4, 4], [-8, 1], [0, 2], [-6, 7]], 4);
  res.columnas = run(`(() => { const p = leerPicos(p8); const c = columnasOnda(p, 0, 2, 2); return { linea: c.linea, mn: Array.from(c.mn), mx: Array.from(c.mx) }; })()`);
  // mucho zoom: 4 pares en 40 px -> línea interpolada, sin saltos
  res.zoom = run(`(() => { const p = leerPicos(p8); const c = columnasOnda(p, 0, 2, 40); return { linea: c.linea, mx: Array.from(c.mx) }; })()`);
  // dibujo con picos: tramo de 10 s a 20 px/s = 200 px, visible entero; 200 pares/s
  const pares = []; for (let i = 0; i < 2000; i++) pares.push([-Math.round(60 * Math.abs(Math.sin(i / 30))), Math.round(60 * Math.abs(Math.sin(i / 30)))]);
  ctx.pares = fichero(pares);
  run(`L.pps = 20; L.items = [];`);
  ctx.s = { inicio_s: 0, apertura_s: 0, musica: { audio: "audio/c.mp3", desde_s: 0, duracion_s: 10, energia: [{ t: 0, rms: 0.5 }, { t: 5, rms: 1 }], compases: [2, 4] } };
  ctx.cv1 = lienzo(200);
  run(`dibujarOndaLinea(cv1, s)`);
  res.sin_picos = { rects: ctx.cv1.rects.filter(r => r.alfa === 0.75).map(r => r.w) };
  binario = ctx.pares;
  await run(`pedirPicos("audio/c.mp3")`);
  await run(`pedirPicos("audio/c.mp3")`);
  res.peticiones_ok = peticiones.slice();
  ctx.cv2 = lienzo(200);
  run(`dibujarOndaLinea(cv2, s)`);
  res.con_picos = { rects: ctx.cv2.rects.map(r => ({ x: r.x, w: r.w, h: r.h, alfa: r.alfa })), ancho: ctx.cv2.style.width, izq: ctx.cv2.style.left };
  // lo mismo otra vez no se dibuja; con otro volumen, sí
  const n2 = ctx.cv2.rects.length; run(`dibujarOndaLinea(cv2, s)`); res.otra_vez = ctx.cv2.rects.length - n2;
  run(`s.musica.puntos = [[0, -6], [10, -6]]; dibujarOndaLinea(cv2, s)`); res.otro_volumen = ctx.cv2.rects.length > n2;
  run(`delete s.musica.puntos`);
  // a mucho zoom: 20 s de tramo a 600 px/s -> 12000 px de bloque, ventana de 400 px: el canvas es solo lo visible
  ctx.s2 = { inicio_s: 0, apertura_s: 0, musica: { audio: "audio/c.mp3", desde_s: 0, duracion_s: 10, energia: [], compases: [] } };
  run(`L.pps = 600`);
  sc.scrollLeft = 3000;
  ctx.cv3 = lienzo(6000);
  run(`dibujarOndaLinea(cv3, s2)`);
  res.visible = { izq: ctx.cv3.style.left, ancho: ctx.cv3.style.width, n: ctx.cv3.rects.length, trazos: ctx.cv3.trazos.length };
  // un 422: una sola petición y a la energía
  peticiones.length = 0; estadoPicos = 422;
  await run(`pedirPicos("audio/mala.mp3")`);
  await run(`pedirPicos("audio/mala.mp3")`);
  res.peticiones_422 = peticiones.slice();
  res.estado_422 = run(`PICOS.get("audio/mala.mp3").estado`);
  res.ruta = run(`[rutaAOp("GET", "/api/picos?audio=audio%2Fc%20d.mp3"), rutaAOp("GET", "/api/picos")]`);
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(NODE, "no hay node")
class TestOndaConPicos(unittest.TestCase):
    """Tarea 3 del pulido: onda de la música con picos (mín/máx por píxel), línea a mucho zoom, caída a la energía."""
    @classmethod
    def setUpClass(cls):
        import json
        r = subprocess.run([NODE, "-e", ARNES_ONDA, "--", JS], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.res = json.loads(r.stdout.strip().splitlines()[-1])

    def test_leer_picos(self):
        r = self.res["leer"]
        self.assertEqual(r["porSeg"], 200)
        self.assertEqual(r["min"], [-10, -30, 0, -127])
        self.assertEqual(r["max"], [20, 5, 0, 127])

    def test_leer_picos_valida(self):
        self.assertEqual(self.res["invalidos"], [None, None, None, None])      # magia, longitud, corto y nulo

    def test_reduccion_por_pixel_da_min_y_max(self):
        c = self.res["columnas"]
        self.assertFalse(c["linea"])
        self.assertEqual([round(x * 127) for x in c["mn"]], [-5, -8])          # pares 0-3 y 4-7
        self.assertEqual([round(x * 127) for x in c["mx"]], [9, 7])

    def test_mucho_zoom_es_linea_interpolada(self):
        z = self.res["zoom"]
        self.assertTrue(z["linea"])
        saltos = [abs(b - a) for a, b in zip(z["mx"], z["mx"][1:])]
        self.assertLess(max(saltos), 0.1)                                       # continua, sin escalones de bloque

    def test_sin_picos_cae_a_la_energia(self):
        self.assertTrue(self.res["sin_picos"]["rects"])                         # los rectángulos de energía de siempre

    def test_con_picos_columnas_de_1_px(self):
        self.assertEqual((self.res["otra_vez"], self.res["otro_volumen"]), (0, True))
        c = self.res["con_picos"]
        rs = [r for r in c["rects"] if r["alfa"] == 0.75]
        self.assertGreater(len(rs), 150)
        self.assertLessEqual(max(r["w"] for r in rs), 1)                        # nada de bloques anchos
        self.assertGreaterEqual(min(r["h"] for r in rs), 1)

    def test_canvas_solo_lo_visible(self):
        v = self.res["visible"]
        self.assertLessEqual(float(v["ancho"][:-2]), 400 + 2 * 120)             # ventana más margen, no los 6000 px del bloque
        self.assertGreater(float(v["izq"][:-2]), 2000)                          # desplazado a la parte visible
        self.assertEqual(v["n"], 0)                                             # a 600 px/s (< 1 par por píxel) es línea, no rectángulos

    def test_una_sola_peticion_por_cancion(self):
        self.assertEqual(self.res["peticiones_ok"], ["/api/picos?audio=audio%2Fc.mp3", "/audio/c.picos"])
        self.assertEqual(self.res["peticiones_422"], ["/api/picos?audio=audio%2Fmala.mp3"])    # un 422 no se reintenta
        self.assertEqual(self.res["estado_422"], "fallo")

    def test_ruta_de_la_app(self):
        self.assertEqual(self.res["ruta"], [{"op": "picos", "args": {"audio": "audio/c d.mp3"}}, None])


if __name__ == "__main__":
    unittest.main()


ARNES_CAMBIO = r"""
const fs = require("fs"), vm = require("vm");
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
async function fetch() { return { status: 200, json: async () => ({}) }; }
const modo = process.argv[process.argv.length - 2];       // «rvfc» o «eventos» (sin requestVideoFrameCallback)
let ahora = 1000;
// Un <video> de mentira: anota los seeks y los play/pause, y deja disparar a mano los eventos y los fotogramas.
function video(nombre) {
  const clases = new Set(), oyentes = {}, v = {
    nombre, hidden: true, dataset: {}, style: {}, readyState: 0, seeking: false, paused: true, muted: true, seeks: [],
    cambiosDeSrc: 0, plays: 0, pauses: 0, rvfc: [], _ct: 0,
    classList: { add: c => clases.add(c), remove: c => clases.delete(c), contains: c => clases.has(c),
                 toggle: (c, on) => { if (on) clases.add(c); else clases.delete(c); } },
    get currentTime() { return v._ct; },
    set currentTime(x) { v._ct = x; v.seeks.push(x); },
    set src(s) { v.cambiosDeSrc++; v._src = s; v.readyState = 0; },
    get src() { return v._src; },
    play() { v.paused = false; v.plays++; return Promise.resolve(); },
    pause() { v.paused = true; v.pauses++; },
    addEventListener(t, f) { (oyentes[t] = oyentes[t] || []).push(f); },
    removeEventListener(t, f) { oyentes[t] = (oyentes[t] || []).filter(g => g !== f); },
    emitir(t) { for (const f of [...(oyentes[t] || [])]) f(); },
    cargar(ct) { v.readyState = 4; v._ct = ct; v.emitir("loadedmetadata"); v.seeks.length = 0; },   // metadatos y su seek a la entrada
    esDelante: () => clases.has("delante"),
  };
  if (modo === "rvfc") v.requestVideoFrameCallback = f => { v.rvfc.push(f); return v.rvfc.length; };
  return v;
}
const va = video("a"), vb = video("b"), els = { "#lin-va": va, "#lin-vb": vb };
const document = U();
document.querySelector = sel => els[sel] || (els[sel] = U());
const window = U(); window.__TAURI__ = undefined;
const ctx = vm.createContext({
  document, window, location: { hash: "" }, fetch, confirm: () => true, performance: { now: () => ahora },
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
  console, Date, Math, JSON, Promise, Map, Set, Array, Object, Number, String, Infinity, Symbol,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const seg = { id: "d1", titulo: "Día 1" };
const toma = (archivo, entrada) => ({ archivo, proxy: "proxies/" + archivo, entrada_s: entrada, salida_s: entrada + 5, voz: false, ancla: null });
const nombres = () => [va, vb].filter(v => v.esDelante()).map(v => v.nombre);
(async () => {
  for (let k = 0; k < 20; k++) await esperar();
  run(`L.items = [
    { clave: "d1#0", tipo: "video", seg: ${JSON.stringify(seg)}, ini: 0, fin: 5, toma: ${JSON.stringify(toma("A.mp4", 10))} },
    { clave: "d1#1", tipo: "video", seg: ${JSON.stringify(seg)}, ini: 5, fin: 10, toma: ${JSON.stringify(toma("B.mp4", 20))} },
    { clave: "d1#2", tipo: "foto", seg: ${JSON.stringify(seg)}, ini: 10, fin: 12, foto: { archivo: "F.jpg", id: "f" } },
  ]; L.total = 12; L.t = 0; st.pestana = "linea";`);
  const res = {};
  // arranca la toma 1: se muestra ya (no hay nada delante) y precarga la 2 en el otro <video>
  run(`reproducirLinea()`); run(`pintarLinea()`);
  va.cargar(10); va.readyState = 4;
  res.arranque = { delante: nombres(), plays: va.plays, precarga_b: vb.dataset.src || null };
  vb.readyState = 4; vb.cargar(20);    // ya hay metadatos del precargado, que se coloca en su entrada
  run(`pintarLinea()`);
  res.precarga_entrada = vb._ct;

  // (a) el arranque va con retraso: ni dentro de la gracia ni mientras busca se corrige por deriva
  ahora += 100; va._ct = 10.0; run(`pintarLinea()`);          // reloj en 0.1 s, el vídeo en 10.0: nada que corregir
  ahora += 200; va._ct = 9.0; run(`pintarLinea()`);           // deriva grande, pero estamos en el arranque (1 s)
  res.gracia_sin_seek = va.seeks.slice();
  ahora += 2000; va.seeking = true; va._ct = 10.2; run(`pintarLinea()`);   // reloj en 2.3 s (12.3), pero está buscando
  res.buscando_sin_seek = va.seeks.slice();
  va.seeking = false; run(`pintarLinea()`);
  res.deriva_tras_gracia = va.seeks.slice();                   // ya pasó la gracia: 12.3 contra 10.2 -> busca
  va.seeks.length = 0; va._ct = 12.6;                          // dentro de la tolerancia (0.5): sin seek
  ahora += 100; run(`pintarLinea()`);
  res.tolerancia_sin_seek = va.seeks.slice();
  // salto explícito: busca aunque esté en gracia y buscando
  va.seeking = true; run(`buscarLinea(1)`);
  res.salto_explicito = va.seeks.slice();
  va.seeking = false;

  // (b) frontera 5 s: el entrante juega detrás y no pasa delante hasta presentar un fotograma
  run(`buscarLinea(4.9)`); va.seeks.length = 0; va._ct = 14.9; ahora += 50; va.seeking = false; va.readyState = 4;
  vb.paused = true; vb.plays = 0; vb.seeks.length = 0;
  ahora += 100;     // reloj en 5.0
  run(`pintarLinea()`);
  res.frontera = { delante: nombres(), b_plays: vb.plays, a_pausado: va.paused, b_seeks: vb.seeks.slice(), a_pauses: va.pauses, b_visible: !vb.hidden };
  ahora += 16; run(`pintarLinea()`);
  res.antes_de_fotograma = { delante: nombres(), a_pausado: va.paused };
  if (modo === "rvfc") { res.rvfc_pedidos = vb.rvfc.length; for (const f of vb.rvfc.splice(0)) f(); }
  else { vb._ct = 20.001; vb.emitir("timeupdate"); res.rvfc_pedidos = 0; vb._ct = 20.05; vb.emitir("timeupdate"); }
  ahora += 16; run(`pintarLinea()`);
  res.tras_fotograma = { delante: nombres(), a_pausado: va.paused, b_pausado: vb.paused, a_src_cambios: va.cambiosDeSrc, b_seeks: vb.seeks.slice() };

  // un cambio que no presenta fotograma se fuerza pasado el tope: nada se queda atascado
  run(`buscarLinea(0)`); va._ct = 10; va.readyState = 4; ahora += 16; run(`pintarLinea()`);
  res.vuelta_a_a = nombres();
  // la foto oculta los dos <video>; las pausas se respetan
  run(`buscarLinea(10.5)`);
  res.foto = { hidden: [va.hidden, vb.hidden], delante: nombres(), pausados: [va.paused, vb.paused] };
  run(`pausarLinea()`);
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


ARNES_PAUSA = r"""
const fs = require("fs"), vm = require("vm");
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
async function fetch() { return { status: 200, json: async () => ({}) }; }
let ahora = 1000;
// Un <video> cuyo seek tarda: currentTime pone `seeking` hasta que la prueba lo acaba.
function video(nombre) {
  const clases = new Set(), v = {
    nombre, hidden: true, dataset: {}, style: {}, readyState: 0, seeking: false, paused: true, muted: true, seeks: [], _ct: 0,
    classList: { add: c => clases.add(c), remove: c => clases.delete(c), contains: c => clases.has(c),
                 toggle: (c, on) => { if (on) clases.add(c); else clases.delete(c); } },
    get currentTime() { return v._ct; },
    set currentTime(x) { v._ct = x; v.seeking = true; v.seeks.push(x); },
    set src(s) { v._src = s; v.readyState = 0; }, get src() { return v._src; },
    play() { v.paused = false; return Promise.resolve(); }, pause() { v.paused = true; },
    addEventListener() {}, removeEventListener() {},
    cargar(ct) { v.readyState = 4; v._ct = ct; v.seeks.length = 0; },
    acabarSeek() { v.seeking = false; v.readyState = 4; },
    esDelante: () => clases.has("delante"),
  };
  return v;
}
const va = video("a"), vb = video("b"), els = { "#lin-va": va, "#lin-vb": vb };
const document = U();
document.querySelector = sel => els[sel] || (els[sel] = U());
const window = U(); window.__TAURI__ = undefined;
let rafs = [];
const ctx = vm.createContext({
  document, window, location: { hash: "" }, fetch, confirm: () => true, performance: { now: () => ahora },
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(),
  requestAnimationFrame: f => { rafs.push(f); return rafs.length; }, cancelAnimationFrame: () => {},
  console, Date, Math, JSON, Promise, Map, Set, Array, Object, Number, String, Infinity, Symbol,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const seg = { id: "d1", titulo: "Día 1" };
const toma = (archivo, entrada) => ({ archivo, proxy: "proxies/" + archivo, entrada_s: entrada, salida_s: entrada + 5, voz: false, ancla: null });
const nombres = () => [va, vb].filter(v => v.esDelante()).map(v => v.nombre);
const fotograma = () => { const f = rafs; rafs = []; ahora += 16; for (const g of f) g(); };
(async () => {
  for (let k = 0; k < 20; k++) await esperar();
  run(`L.items = [
    { clave: "d1#0", tipo: "video", seg: ${JSON.stringify(seg)}, ini: 0, fin: 5, toma: ${JSON.stringify(toma("A.mp4", 10))} },
    { clave: "d1#1", tipo: "video", seg: ${JSON.stringify(seg)}, ini: 5, fin: 10, toma: ${JSON.stringify(toma("B.mp4", 20))} },
    { clave: "d1#2", tipo: "video", seg: ${JSON.stringify(seg)}, ini: 10, fin: 15, toma: ${JSON.stringify(toma("C.mp4", 40))} },
  ]; L.total = 15; L.t = 0; st.pestana = "linea";`);
  const res = {};
  run(`pintarLinea()`); va.cargar(10); va.readyState = 4;     // en pausa, delante A; B se precarga detrás
  run(`pintarLinea()`); vb.cargar(20);
  rafs = [];
  // salto en pausa a C (no precargada): carga su src y busca; mientras busca, delante sigue A
  run(`buscarLinea(12)`);
  vb.cargar(40); vb.seeks.length = 0;                          // metadatos de C en el otro <video> (b)
  fotograma();                                                  // alinea: busca 42
  res.c_seeks = vb.seeks.slice();
  res.mientras_busca = { delante: nombres(), rafs: rafs.length };
  vb.acabarSeek();
  fotograma();
  res.tras_seek = { delante: nombres(), rafs: rafs.length };
  // salto en pausa a 0,3 s de la entrada de la toma B (dentro de la tolerancia de reproducción): busca el cabezal
  run(`buscarLinea(2)`); va.cargar(10); va.seeks.length = 0; fotograma(); va.acabarSeek(); fotograma();
  vb.cargar(20); vb.readyState = 4; vb.seeks.length = 0; va.seeks.length = 0;
  run(`buscarLinea(5.3)`);
  res.cerca_de_entrada = { b: vb.seeks.slice(), a: va.seeks.slice() };
  // un seek que nunca acaba no deja el bucle para siempre: vence CAMBIO_MAX_MS
  run(`buscarLinea(12)`);
  for (let k = 0; k < 200 && rafs.length; k++) { ahora += 20; fotograma(); }
  res.vencido = { rafs: rafs.length, cambio: run(`L.cambio === null`) };
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _pausa():
    import json
    r = subprocess.run([NODE, "-e", ARNES_PAUSA, "--", JS], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestSaltoEnPausa(unittest.TestCase):
    """PT-09: en pausa, un salto a una toma no precargada acaba mostrando la toma nueva en el punto del cabezal."""

    @classmethod
    def setUpClass(cls):
        cls.a = _pausa()

    def test_el_salto_busca_el_cabezal_y_se_resuelve_solo(self):
        a = self.a
        self.assertEqual(a["c_seeks"], [42])
        self.assertEqual(a["mientras_busca"]["delante"], ["a"])      # aún con la toma anterior...
        self.assertEqual(a["mientras_busca"]["rafs"], 1)             # ...pero repintando hasta que acabe el seek
        self.assertEqual(a["tras_seek"]["delante"], ["b"])           # acabado el seek, delante la nueva
        self.assertEqual(a["tras_seek"]["rafs"], 0)                  # y ya no repinta

    def test_en_pausa_se_muestra_el_fotograma_del_cabezal_no_el_de_la_entrada(self):
        self.assertEqual(self.a["cerca_de_entrada"]["b"], [20.3])

    def test_un_seek_que_no_acaba_vence_por_tiempo(self):
        self.assertEqual(self.a["vencido"], {"rafs": 0, "cambio": True})


def _cambio(modo):
    import json
    r = subprocess.run([NODE, "-e", ARNES_CAMBIO, "--", modo, JS], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestCambioDeToma(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rvfc = _cambio("rvfc")
        cls.eventos = _cambio("eventos")

    def test_arranque_y_precarga(self):
        for a in (self.rvfc, self.eventos):
            self.assertEqual(a["arranque"]["delante"], ["a"])
            self.assertEqual(a["arranque"]["plays"], 1)
            self.assertIn("B.mp4", a["arranque"]["precarga_b"])
            self.assertEqual(a["precarga_entrada"], 19.9)         # el precargado, sonando, espera 0,1 s antes de su entrada

    def test_sin_seek_por_deriva_en_el_arranque_ni_buscando(self):
        for a in (self.rvfc, self.eventos):
            self.assertEqual(a["gracia_sin_seek"], [])
            self.assertEqual(a["buscando_sin_seek"], [])
            self.assertEqual(a["tolerancia_sin_seek"], [])

    def test_deriva_grande_pasada_la_gracia_si_busca(self):
        for a in (self.rvfc, self.eventos):
            self.assertEqual(len(a["deriva_tras_gracia"]), 1)

    def test_salto_explicito_siempre_busca(self):
        for a in (self.rvfc, self.eventos):
            self.assertEqual(a["salto_explicito"], [11])          # entrada 10 + 1 s

    def test_el_entrante_juega_detras_y_pasa_delante_con_su_fotograma(self):
        for a in (self.rvfc, self.eventos):
            f = a["frontera"]
            self.assertEqual(f["delante"], ["a"])                  # el saliente sigue delante, con su imagen
            self.assertEqual(f["b_plays"], 1)
            self.assertFalse(f["a_pausado"])
            self.assertTrue(f["b_visible"])
            self.assertEqual(f["b_seeks"], [])                     # el precargado no se mueve
            self.assertEqual(a["antes_de_fotograma"]["delante"], ["a"])
            self.assertFalse(a["antes_de_fotograma"]["a_pausado"])
            t = a["tras_fotograma"]
            self.assertEqual(t["delante"], ["b"])
            self.assertTrue(t["a_pausado"])
            self.assertFalse(t["b_pausado"])
            self.assertEqual(t["a_src_cambios"], 1)                # el de delante nunca recarga su src
            self.assertEqual(t["b_seeks"], [])

    def test_usa_requestvideoframecallback_si_existe(self):
        self.assertEqual(self.rvfc["rvfc_pedidos"], 1)

    def test_foto_oculta_los_videos(self):
        for a in (self.rvfc, self.eventos):
            self.assertEqual(a["foto"]["hidden"], [True, True])
            self.assertEqual(a["foto"]["delante"], [])
            self.assertEqual(a["foto"]["pausados"], [True, True])


PARIDAD_FUNDIDOS = [(300, 0.5, 1), (60, 1, 1), (30, 1, 1), (15, 1, 0.5), (90, 0, 0.3), (90, 0.3, 0)]      # (fotogramas, entrada, salida)

ARNES_EFECTOS = r"""
const fs = require("fs"), vm = require("vm");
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
async function fetch() { return { status: 200, json: async () => ({}) }; }
let ahora = 1000;
const PARIDAD = JSON.parse(process.argv[process.argv.length - 2]);
// un style que anota cada escritura (para comprobar que un clip sin efectos no escribe nada)
function estilo(escrituras) { return new Proxy({}, { set(t, k, v) { t[k] = v; if (escrituras) escrituras.push([k, v]); return true; } }); }
function video(nombre) {
  const clases = new Set(), v = {
    nombre, hidden: true, dataset: {}, style: estilo(), readyState: 0, seeking: false, paused: true, muted: true, volume: 1, _ct: 0,
    classList: { add: c => clases.add(c), remove: c => clases.delete(c), contains: c => clases.has(c),
                 toggle: (c, on) => { if (on) clases.add(c); else clases.delete(c); } },
    get currentTime() { return v._ct; }, set currentTime(x) { v._ct = x; },
    set src(s) { v._src = s; v.readyState = 0; }, get src() { return v._src; },
    play() { v.paused = false; return Promise.resolve(); }, pause() { v.paused = true; },
    addEventListener() {}, removeEventListener() {},
    cargar(ct) { v.readyState = 4; v._ct = ct; },
  };
  return v;
}
const va = video("a"), vb = video("b");
const foto = { hidden: true, dataset: {}, style: estilo(), src: "" };
const escNegro = [], negro = { style: estilo(escNegro) };
const audio = { dataset: {}, style: {}, muted: false, volume: 1, paused: true, readyState: 4, currentTime: 0, play() { audio.paused = false; return Promise.resolve(); }, pause() { audio.paused = true; } };
const els = { "#lin-va": va, "#lin-vb": vb, "#lin-foto": foto, "#lin-negro": negro, "#lin-audio": audio };
const document = U();
document.querySelector = sel => els[sel] || (els[sel] = U());
const window = U(); window.__TAURI__ = undefined;
let rafs = [];
const ctx = vm.createContext({
  document, window, location: { hash: "" }, fetch, confirm: () => true, performance: { now: () => ahora },
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(),
  requestAnimationFrame: f => { rafs.push(f); return rafs.length; }, cancelAnimationFrame: () => {},
  console, Date, Math, JSON, Promise, Map, Set, Array, Object, Number, String, Infinity, Symbol,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const musica = { audio: "m.mp3", ganancia_db: -6, duracion_s: 200, desde_s: 0 };
const seg = { id: "d1", titulo: "Día 1", inicio_s: 0, apertura_s: 0, musica };
const segF = { id: "f1", titulo: "Fotos", inicio_s: 30, apertura_s: 0, musica: null };
const toma = (archivo, entrada, extra = {}) => ({ archivo, proxy: "proxies/" + archivo, entrada_s: entrada, salida_s: entrada + 10, voz: false, ancla: null, ...extra });
const fot = (archivo, extra = {}) => ({ archivo, id: "i" + archivo[0], giro: 0, ...extra });
const adelantar = (s) => { ahora += s * 1000; if (!audio.paused) audio.currentTime += s; run(`pintarLinea()`); };
const quietos = () => ({ delante: [va, vb].filter(v => v.classList.contains("delante")).map(v => v.nombre) });
(async () => {
  for (let k = 0; k < 20; k++) await esperar();
  run(`L.items = [
    { clave: "d1#0", tipo: "video", seg: ${JSON.stringify(seg)}, ini: 0, fin: 10, toma: ${JSON.stringify(toma("A.mp4", 10))} },
    { clave: "d1#1", tipo: "video", seg: ${JSON.stringify(seg)}, ini: 10, fin: 20, toma: ${JSON.stringify(toma("B.mp4", 20, { sonido: "ambiente", nivel_db: -6, volumen_db: -30, duck_db: -20, fundido_entrada_s: 1, fundido_salida_s: 1, zoom: "acercar", zoom_pct: 10, fundido_img_entrada_s: 2, fundido_img_salida_s: 2 }))} },
    { clave: "d1#2", tipo: "video", seg: ${JSON.stringify(seg)}, ini: 20, fin: 30, toma: ${JSON.stringify(toma("C.mp4", 40, { voz: true, sonido: "voz", voz_inicio_s: 41, voz_fin_s: 48, zoom: "ninguno" }))} },
    { clave: "f1#0", tipo: "foto", seg: ${JSON.stringify(segF)}, ini: 30, fin: 40, foto: ${JSON.stringify(fot("a.jpg", { zoom: "alejar", zoom_pct: 20, fundido_img_salida_s: 1 }))} },
    { clave: "f1#1", tipo: "foto", seg: ${JSON.stringify(segF)}, ini: 40, fin: 50, foto: ${JSON.stringify(fot("b.jpg", { zoom: null }))} },
    { clave: "f1#2", tipo: "foto", seg: ${JSON.stringify(segF)}, ini: 50, fin: 60, foto: ${JSON.stringify(fot("c.jpg", { zoom: null, fundido_img_entrada_s: 1 }))} },
    { clave: "f1#3", tipo: "foto", seg: ${JSON.stringify(segF)}, ini: 60, fin: 70, foto: ${JSON.stringify(fot("d.jpg", { zoom: "ninguno" }))} },
  ]; L.total = 70; L.t = 0; st.pestana = "linea";`);
  const res = { constantes: run(`EFECTOS_CONST`) };
  const m = (modo, pct, t, d) => run(`factorZoom(${JSON.stringify(modo)}, ${pct}, ${t}, ${d})`);
  res.zoom = { acercar: [m("acercar", 10, 0, 10), m("acercar", 10, 5, 10), m("acercar", 10, 10, 10)],
               alejar: [m("alejar", 10, 0, 10), m("alejar", 10, 5, 10), m("alejar", 10, 10, 10)],
               defecto: m("acercar", undefined, 10, 10), ninguno: m("ninguno", 10, 5, 10), fuera: [m("acercar", 10, -3, 10), m("acercar", 10, 99, 10)] };
  const f = (t, d, e, s) => run(`opacidadFundido(${t}, ${d}, ${e}, ${s})`);
  res.fundido = { entrada: [f(0, 10, 2, 0), f(1, 10, 2, 0), f(2, 10, 2, 0), f(9, 10, 2, 0)], salida: [f(5, 10, 0, 2), f(9, 10, 0, 2), f(10, 10, 0, 2)],
                  ninguno: f(0, 10, 0, 0), acotado: [f(2, 4, 3, 3), f(1.2, 4, 3, 3)] };   // 3 + 3 > 4: 2 y 2 → en t = 1 vale 0,5; en 2, 1; en 1,2 → 0,6
  res.paridad = { zoom: {}, fundidos: PARIDAD.map(([n, e, s]) => Array.from({ length: n }, (_, i) => f(i / 25, n / 25, e, s))) };
  for (const [modo, pct] of [["acercar", 8], ["alejar", 20]]) for (const i of [0, 1, 45, 89]) res.paridad.zoom[`${modo} ${i}`] = m(modo, pct, i / 30, 3);
  const g = (t, d, nivel) => run(`gananciaAmbiente(${JSON.stringify(nivel == null ? {} : { nivel_db: nivel })}, ${t}, ${d}, 1)`);
  res.ambiente = { defecto: g(5, 10), nivel: g(5, 10, -6), entrada: [g(0, 10), g(0.1, 10), g(0.2, 10)], salida: [g(9.9, 10), g(10, 10)], corta: g(0.5, 1) };

  // --- reproducir un clip sin efectos: no se escribe nada nuevo ---
  run(`buscarLinea(2)`); va.cargar(12); run(`pintarLinea()`);
  run(`reproducirLinea()`); escNegro.length = 0;
  for (let i = 0; i < 5; i++) adelantar(0.5);
  res.sin_efectos = { negro: escNegro.length, ef: run(`L.efNegro === 0`), will: va.style.willChange === undefined, transform: va.style.transform,
                      muda: va.muted, delante: quietos().delante };

  // --- el clip B: zoom, fundido y ambiente, solo mientras suena ---
  run(`pausarLinea(); buscarLinea(15)`);                         // en pausa: neutro
  for (const v of [va, vb]) { v.readyState = 4; v.seeking = false; } run(`pintarLinea()`);
  res.pausa_b = { transform: [[va, vb].find(v => v.classList.contains("delante")).style.transform], negro: escNegro.slice(-1) };
  run(`reproducirLinea()`);
  // el <video> de la toma actual: el que tiene su src (delante o, durante un cambio, detrás)
  const estadoB = (src = "B.mp4") => { const v = [va, vb].find(e => e._src && e._src.includes(src)) || va;
    return { transform: v.style.transform, will: v.style.willChange === undefined ? "" : v.style.willChange, muted: v.muted, vol: v.volume, delante: v.classList.contains("delante") }; };
  // en la frontera: el entrante (B) se coloca detrás; se fuerza hasta que pase delante
  run(`buscarLinea(10.0)`);
  for (const v of [va, vb]) if (v.readyState === 0 || v.readyState) v.readyState = 4;
  for (let i = 0; i < 6; i++) { adelantar(0.016); for (const v of [va, vb]) { v.readyState = 4; v.seeking = false; } }
  res.b_inicio = { ...estadoB(), negro: run(`L.efNegro`) };
  adelantar(1.0);                                               // t ≈ 11,1: fundido a mitad
  res.b_fundido = { negro: run(`L.efNegro`), vel: negro.style.opacity, will_negro: negro.style.willChange, ...estadoB() };
  adelantar(4.0);                                               // t ≈ 15,1: zoom 1 + 0,1·(5,1/10)
  res.b_medio = { ...estadoB(), negro: run(`L.efNegro`), musica: audio.volume };
  // ambiente: nivel -6 dB sobre la música (ganancia -6 dB → 0,501); sin ducking de la música
  res.b_ambiente = { vol: estadoB().vol, esperado: Math.pow(10, -6 / 20) * Math.pow(10, -6 / 20), musica: audio.volume, musica_esperada: Math.pow(10, -6 / 20), muted: estadoB().muted };
  run(`buscarLinea(19)`); for (let i = 0; i < 6; i++) { adelantar(0.016); for (const v of [va, vb]) { v.readyState = 4; v.seeking = false; } }
  res.b_salida = { negro: run(`L.efNegro`), transform: estadoB().transform };
  // pausar: todo neutro
  run(`pausarLinea()`);
  res.b_pausa = { velo: run(`L.efNegro`), negro: negro.style.opacity, will_negro: negro.style.willChange, will: [va.style.willChange, vb.style.willChange].map(w => w || ""), transform: estadoB().transform };

  // --- al cambiar de clip (a C, con voz y sin efectos): neutro ---
  run(`reproducirLinea(); buscarLinea(15)`); for (let i = 0; i < 6; i++) { adelantar(0.016); for (const v of [va, vb]) { v.readyState = 4; v.seeking = false; } }
  res.antes_de_c = estadoB().will === "transform";
  run(`buscarLinea(23)`); for (let i = 0; i < 6; i++) { adelantar(0.3); for (const v of [va, vb]) { v.readyState = 4; v.seeking = false; } }      // sin fotograma, se cambia al vencer el tope
  res.en_c = { negro: negro.style.opacity, will: [va.style.willChange, vb.style.willChange].map(w => w || ""), muted: estadoB("C.mp4").muted };
  run(`pausarLinea()`);

  // --- en pausa: el monitor enseña el efecto en el punto del cabezal; al llegar al final, el del final ---
  run(`buscarLinea(11)`); va.seeking = vb.seeking = false; va.readyState = vb.readyState = 4; run(`pintarLinea()`);
  res.cabezal = { negro: run(`L.efNegro`), transform: estadoB().transform, will: estadoB().will };
  run(`buscarLinea(15)`);
  res.cabezal_medio = { negro: run(`L.efNegro`), transform: estadoB().transform };
  run(`L.items.length`); run(`globalThis.__items = L.items; L.items = L.items.slice(0, 4); L.total = 40; buscarLinea(39)`); run(`reproducirLinea()`); adelantar(2);
  res.final = { jugando: run(`L.jugando`), negro: run(`L.efNegro`), transform: foto.style.transform };
  run(`L.items = globalThis.__items; L.total = 70`);
  // al salir de la Línea, neutro
  run(`buscarLinea(10.5); quitarEfectoLinea()`);
  res.salir = { negro: negro.style.opacity, velo: run(`L.efNegro`) };

  // --- fotos ---
  const t0 = r => foto.style.transform;
  run(`buscarLinea(30)`);
  res.foto_pausa = foto.style.transform;                         // zoom propio en pausa: neutro
  run(`reproducirLinea()`); adelantar(0.016);
  res.foto_inicio = { transform: foto.style.transform, will: foto.style.willChange, negro: run(`L.efNegro`) };
  adelantar(4.984);                                              // t = 35: alejar a la mitad → 1 + 0,2·0,5
  res.foto_medio = foto.style.transform;
  adelantar(4.5);                                                // t = 39,5: fundido de salida 1 s → opacidad 0,5
  res.foto_salida = { negro: run(`L.efNegro`) };
  adelantar(1.5);                                                // t = 41: foto sin zoom propio → el lento de siempre
  res.foto_lenta = { transform: foto.style.transform, negro: negro.style.opacity };
  run(`pausarLinea(); buscarLinea(45)`);
  res.foto_lenta_pausa = foto.style.transform;                   // la lenta sigue también en pausa (como siempre)
  run(`reproducirLinea()`); run(`buscarLinea(50.5)`);
  res.foto_solo_fundido = { transform: foto.style.transform, negro: run(`L.efNegro`) };   // fundido 1 s desde negro; zoom lento
  run(`buscarLinea(65)`);
  res.foto_ninguno = { transform: foto.style.transform };
  run(`pausarLinea()`);
  res.foto_fin = { negro: negro.style.opacity, will: foto.style.willChange || "" };
  // la fórmula del zoom de una foto sin zoom propio sale de ZOOM_POR_S
  res.fuente = { sin_numero_magico: !run(`pintarLinea.toString()`).includes("0.008") };
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _efectos():
    import json
    r = subprocess.run([NODE, "-e", ARNES_EFECTOS, "--", json.dumps(PARIDAD_FUNDIDOS), JS], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestEfectosEnLaLinea(unittest.TestCase):
    """La vista previa de la Línea aproxima el zoom, los fundidos de imagen y el sonido ambiente con las fórmulas del motor."""

    @classmethod
    def setUpClass(cls):
        cls.r = _efectos()

    def test_constantes_iguales_a_las_del_motor(self):
        import re
        from montador import elecciones, fotos
        c = self.r["constantes"]
        self.assertEqual(c["NIVEL_DEFECTO_DB"], elecciones.NIVEL_DEFECTO_DB)
        self.assertEqual(c["NIVEL_MIN_DB"], elecciones.NIVEL_MIN_DB)
        self.assertEqual((c["ZOOM_PCT_MIN"], c["ZOOM_PCT_MAX"], c["ZOOM_PCT_DEFECTO"]),
                         (elecciones.ZOOM_PCT_MIN, elecciones.ZOOM_PCT_MAX, elecciones.ZOOM_PCT_DEFECTO))
        self.assertEqual(c["FUNDIDO_IMG_MAX_S"], elecciones.FUNDIDO_IMG_MAX_S)
        self.assertEqual(c["ZOOM_POR_S"], fotos.ZOOM_POR_S)
        # el fundido del ambiente vive en render.py (que importa mucho): se lee del texto, si ya está
        with open(os.path.join(RAIZ, "montador", "render.py"), encoding="utf-8") as f:
            m = re.search(r"^FUNDIDO_AMBIENTE_S\s*=\s*([\d.]+)", f.read(), re.M)
        self.assertIsNotNone(m, "render.py ya no define FUNDIDO_AMBIENTE_S")
        self.assertEqual(c["FUNDIDO_AMBIENTE_S"], float(m.group(1)))
        # los rangos que usa el inspector salen de la misma tabla
        with open(os.path.join(RAIZ, "montador", "estudio_web", "inspector.js"), encoding="utf-8") as f:
            ins = f.read()
        for k in ("NIVEL_MIN_DB", "NIVEL_DEFECTO_DB", "ZOOM_PCT_MIN", "ZOOM_PCT_MAX", "ZOOM_PCT_DEFECTO", "FUNDIDO_IMG_MAX_S"):
            self.assertIn(f"EFECTOS_CONST.{k}", ins)

    def test_las_formulas_dan_lo_mismo_que_los_filtros_del_render(self):
        import re
        from unittest import mock
        from montador import render
        self.assertEqual(render.FPS, 25)                              # los tiempos de `paridad` van a 25 fps
        for modo, pct in (("acercar", 8), ("alejar", 20)):
            with mock.patch.object(render, "perspective_zoom", lambda z: z):
                expr = render.zoom_de({"zoom": modo, "zoom_pct": pct}, 90)
            for i in (0, 1, 45, 89):
                motor = eval(expr.replace("in", "n"), {"n": i + 1})
                self.assertAlmostEqual(self.r["paridad"]["zoom"][f"{modo} {i}"], motor, places=4)
        for k, (frames, e, s) in enumerate(PARIDAD_FUNDIDOS):
            filtros = render.fundidos_imagen({"fundido_img_entrada_s": e, "fundido_img_salida_s": s}, frames)
            alfa, pasos = [1.0] * frames, []
            for f in filtros:
                m = re.fullmatch(r"fade=t=(in|out):s=(\d+):n=(\d+)", f)
                self.assertIsNotNone(m, f)
                tipo, s0, n = m.group(1), int(m.group(2)), int(m.group(3))
                pasos.append(n)
                for i in range(frames):
                    a = min(1, max(0, (i - s0) / n))
                    alfa[i] = min(alfa[i], a if tipo == "in" else 1 - a)
            tolerancia = 1.5 / min(pasos)                            # el render cuenta en fotogramas enteros
            for i in range(frames):
                self.assertAlmostEqual(self.r["paridad"]["fundidos"][k][i], alfa[i], delta=tolerancia, msg=f"caso {k}, fotograma {i}")

    def test_zoom_con_la_formula_del_motor(self):
        z = self.r["zoom"]
        self.assertEqual(z["acercar"], [1, 1.05, 1.1])
        self.assertEqual(z["alejar"], [1.1, 1.05, 1])
        self.assertEqual(z["defecto"], 1.08)                      # el 8 % por defecto
        self.assertEqual(z["ninguno"], 1)
        self.assertEqual(z["fuera"], [1, 1.1])                   # el tiempo se acota a la toma

    def test_fundido_lineal_y_acotado(self):
        f = self.r["fundido"]
        self.assertEqual(f["entrada"], [0, 0.5, 1, 1])
        self.assertEqual(f["salida"], [1, 0.5, 0])
        self.assertEqual(f["ninguno"], 1)
        self.assertEqual(f["acotado"], [1, 0.6])                  # 3 + 3 s en una toma de 4: se reducen a 2 + 2

    def test_ambiente_nivel_y_fundidos_de_0_2_s(self):
        a = self.r["ambiente"]
        self.assertAlmostEqual(a["defecto"], 10 ** (-12 / 20))
        self.assertAlmostEqual(a["nivel"], 10 ** (-6 / 20))
        self.assertEqual(a["entrada"][0], 0)
        self.assertAlmostEqual(a["entrada"][1], 0.5 * 10 ** (-12 / 20))
        self.assertAlmostEqual(a["entrada"][2], 10 ** (-12 / 20))
        self.assertAlmostEqual(a["salida"][0], 0.5 * 10 ** (-12 / 20))
        self.assertEqual(a["salida"][1], 0)
        self.assertAlmostEqual(a["corta"], 10 ** (-12 / 20))      # en una toma de 1 s, 0,2 s caben

    def test_un_clip_sin_efectos_no_escribe_nada_nuevo(self):
        s = self.r["sin_efectos"]
        self.assertEqual(s["negro"], 0)
        self.assertTrue(s["ef"])
        self.assertTrue(s["will"])
        self.assertEqual(s["transform"], "scale(1)")
        self.assertTrue(s["muda"])

    def test_en_pausa_se_ve_el_efecto_del_cabezal(self):
        r = self.r
        self.assertEqual(r["pausa_b"]["transform"][0], "scale(1.05)")             # t = 15: mitad del acercar 10 %
        self.assertEqual(r["cabezal"]["negro"], 0.5)                              # t = 11: mitad del fundido de 2 s
        self.assertEqual(r["cabezal"]["transform"], "scale(1.01)")
        self.assertEqual(r["cabezal"]["will"], "")                                # sin capas en pausa
        self.assertEqual(r["cabezal_medio"], {"negro": 0, "transform": "scale(1.05)"})
        self.assertEqual(r["b_pausa"]["will"], ["", ""])
        self.assertEqual(r["b_pausa"]["will_negro"], "")
        self.assertEqual(r["b_pausa"]["negro"], str(r["b_pausa"]["velo"]))        # pausar no hace saltar la imagen

    def test_al_llegar_al_final_se_queda_como_acaba(self):
        self.assertEqual(self.r["final"], {"jugando": False, "negro": 1, "transform": "rotate(0deg) scale(1)"})

    def test_al_salir_de_la_linea_queda_neutro(self):
        self.assertEqual(self.r["salir"], {"negro": "0", "velo": 0})

    def test_clip_con_zoom_y_fundido_mientras_se_reproduce(self):
        r = self.r
        self.assertEqual(r["b_inicio"]["will"], "transform")
        self.assertGreater(r["b_inicio"]["negro"], 0.9)           # empieza a negro
        self.assertAlmostEqual(r["b_fundido"]["negro"], 0.45, delta=0.06)
        self.assertEqual(r["b_fundido"]["will_negro"], "opacity")
        self.assertEqual(r["b_fundido"]["vel"], str(r["b_fundido"]["negro"]))
        self.assertEqual(r["b_medio"]["negro"], 0)                # pasado el fundido, sin velo
        z = float(r["b_medio"]["transform"][6:-1])
        self.assertAlmostEqual(z, 1 + 0.1 * 5.1 / 10, delta=0.003)
        self.assertGreater(r["b_salida"]["negro"], 0.4)           # fundido de salida de 2 s: a 1 s del final, mitad
        self.assertLess(r["b_salida"]["negro"], 0.6)

    def test_ambiente_suena_a_su_nivel_sin_bajar_la_musica(self):
        a = self.r["b_ambiente"]
        self.assertFalse(a["muted"])
        self.assertAlmostEqual(a["vol"], a["esperado"], places=2)
        self.assertAlmostEqual(a["musica"], a["musica_esperada"], places=2)      # la música no baja (sin ducking)

    def test_al_cambiar_de_clip_vuelve_a_neutro(self):
        r = self.r
        self.assertTrue(r["antes_de_c"])
        self.assertEqual(r["en_c"]["negro"], "0")
        self.assertEqual(r["en_c"]["will"], ["", ""])
        self.assertFalse(r["en_c"]["muted"])                      # la voz de C (frase de 1 a 8 s) suena como siempre

    def test_fotos(self):
        r = self.r
        self.assertEqual(r["foto_pausa"], "rotate(0deg) scale(1.2)")              # en pausa, el zoom del cabezal
        self.assertEqual(r["foto_inicio"]["will"], "transform")
        self.assertAlmostEqual(float(r["foto_inicio"]["transform"][len("rotate(0deg) scale("):-1]), 1.2, delta=0.001)   # alejar 20 %: empieza en 1,2
        self.assertEqual(r["foto_medio"], "rotate(0deg) scale(1.1)")
        self.assertAlmostEqual(r["foto_salida"]["negro"], 0.5, delta=0.01)
        self.assertEqual(r["foto_lenta"]["negro"], "0")
        self.assertEqual(r["foto_lenta"]["transform"], "rotate(0deg) scale(1.008)")               # 0,008 · 1 s
        self.assertEqual(r["foto_lenta_pausa"], "rotate(0deg) scale(1.04)")                       # sin zoom propio: el lento de siempre, también en pausa
        self.assertEqual(r["foto_solo_fundido"]["transform"], "rotate(0deg) scale(1.004)")
        self.assertAlmostEqual(r["foto_solo_fundido"]["negro"], 0.5, delta=0.01)
        self.assertEqual(r["foto_ninguno"]["transform"], "rotate(0deg) scale(1)")                 # «ninguno»: foto quieta
        self.assertEqual(r["foto_fin"]["negro"], "0")
        self.assertEqual(r["foto_fin"]["will"], "")

    def test_el_zoom_lento_de_las_fotos_sale_de_la_constante(self):
        self.assertTrue(self.r["fuente"]["sin_numero_magico"])


# --- los cruces entre clips y fotos, fotograma a fotograma: lo que se ve es siempre lo de delante -----------------------------
ARNES_CRUCES = ARNES_EFECTOS.split("const va = video")[0] + r"""
function mundo(a, b) {
  const va = video("a"), vb = video("b");
  for (const v of [va, vb]) { v.rvfc = []; v.requestVideoFrameCallback = f => v.rvfc.push(f); }
  const foto = { hidden: true, dataset: {}, style: estilo(), complete: true, onload: null,
                 set src(s) { this._src = s; this.complete = false; }, get src() { return this._src; },
                 cargar() { this.complete = true; if (this.onload) this.onload(); } };
  const negro = { style: estilo() };
  const els = { "#lin-va": va, "#lin-vb": vb, "#lin-foto": foto, "#lin-negro": negro };
  const document = U(); document.querySelector = sel => els[sel] || (els[sel] = U());
  const window = U(); window.__TAURI__ = undefined;
  let ahora = 1000;
  const ctx = vm.createContext({ document, window, location: { hash: "" }, fetch, confirm: () => true, performance: { now: () => ahora },
    setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 1, cancelAnimationFrame: () => {},
    console, Date, Math, JSON, Promise, Map, Set, Array, Object, Number, String, Infinity, Symbol });
  vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
  const run = code => vm.runInContext(code, ctx);
  const item = (k, o) => {
    const comun = { clave: "d1#" + k, seg: { id: "d1", inicio_s: 0, apertura_s: 0 }, ini: k * 10, fin: k * 10 + 10 };
    return o.tipo === "foto" ? { ...comun, tipo: "foto", foto: { archivo: k + ".jpg", id: "i" + k, giro: 0, zoom: null, ...o.efectos } }
      : { ...comun, tipo: "video", toma: { archivo: k + ".mp4", proxy: "p/" + k + ".mp4", entrada_s: 5, salida_s: 15, voz: false, ...o.efectos } };
  };
  ctx.__items = [item(0, a), item(1, b)];
  run(`L.items = __items; L.total = 20; st.pestana = "linea"`);
  const listos = () => { for (const v of [va, vb]) { v.readyState = 4; v.seeking = false; } };
  const paso = (dt) => { ahora += dt * 1000; run(`pintarLinea()`); };
  const ver = () => {
    const d = [va, vb].find(v => v.classList.contains("delante") && !v.hidden), el = d || foto;
    return { t: run(`tiempoLinea()`), que: d ? d.nombre : "foto", negro: Number(negro.style.opacity || 0), transform: el.style.transform,
             will: el.style.willChange || "", velo_will: negro.style.willChange || "" };
  };
  return { va, vb, foto, run, paso, ver, listos, pieza: (sel, e) => { els[sel] = e; } };
}
(async () => {
  for (let k = 0; k < 5; k++) await new Promise(r => setImmediate(r));
  const CASOS = JSON.parse(process.argv[process.argv.length - 2]), res = {};
  for (const [nombre, a, b] of CASOS) {
    const m = mundo(a, b), cuadros = { antes: [], pendiente: [], despues: [] };
    m.run(`buscarLinea(9.7)`); m.listos(); if (m.foto.onload) m.foto.cargar(); m.paso(0); m.run(`reproducirLinea()`); m.paso(0.05); m.listos(); m.paso(0.05);
    cuadros.antes.push(m.ver());
    if (b.tipo !== "foto" && a.tipo === "foto") { m.va.readyState = m.vb.readyState = 0; }
    m.paso(0.25);                                                        // cruza el corte (t ≈ 10,05)
    if (b.tipo !== "foto" && a.tipo === "foto") { m.va.readyState = m.vb.readyState = 1; m.paso(0); }
    for (let i = 0; i < 4; i++) { cuadros.pendiente.push(m.ver()); m.paso(0.05); }
    // ahora lo nuevo ya tiene imagen
    if (b.tipo === "foto") m.foto.cargar();
    else { m.listos(); for (const v of [m.va, m.vb]) for (const f of v.rvfc.splice(0)) f(); }
    m.paso(0.05);
    for (let i = 0; i < 3; i++) { cuadros.despues.push(m.ver()); m.paso(0.05); }
    res[nombre] = cuadros;
  }
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""

_SALE = {"fundido_img_salida_s": 1}
_ENTRA = {"fundido_img_entrada_s": 1}
_ZA = {"zoom": "acercar", "zoom_pct": 10}
_ZB = {"zoom": "alejar", "zoom_pct": 10}
CRUCES = [(f"{ta}-{tb} {que}{' zoom' if zoom else ''}", {"tipo": ta, "efectos": {**ea, **(_ZA if zoom else {})}},
           {"tipo": tb, "efectos": {**eb, **(_ZB if zoom else {})}})
          for ta in ("video", "foto") for tb in ("video", "foto")
          for que, ea, eb in (("salida-nada", _SALE, {}), ("salida-entrada", _SALE, _ENTRA), ("nada-entrada", {}, _ENTRA))
          for zoom in (False, True)]


@unittest.skipUnless(NODE, "no hay node")
class TestCrucesConEfectos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import json
        r = subprocess.run([NODE, "-e", ARNES_CRUCES, "--", "[]", json.dumps(CRUCES), JS], capture_output=True, text=True,
                           timeout=90, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    @staticmethod
    def _escala(transform):
        return float(transform.split("scale(")[1][:-1])

    def test_lo_que_se_ve_es_siempre_lo_de_delante(self):
        for nombre, a, b in CRUCES:
            with self.subTest(nombre):
                c, ea, eb = self.r[nombre], a["efectos"], b["efectos"]
                final_a = 1 if "fundido_img_salida_s" in ea else 0
                negro_b = lambda t: max(0, 1 - (t - 10)) if "fundido_img_entrada_s" in eb else 0
                escala_final_a = 1.1 if "zoom" in ea else (1.08 if a["tipo"] == "foto" else 1)

                def escala_b(t):
                    if "zoom" in eb:
                        return 1 + 0.1 * (1 - (t - 10) / 10)
                    return 1 + 0.008 * (t - 10) if b["tipo"] == "foto" else 1
                for q in c["pendiente"]:
                    if a["tipo"] == b["tipo"]:
                        # sigue delante lo saliente, como acaba: ni reaparece a plena luz ni se adelanta lo del entrante
                        self.assertEqual(q["que"], c["antes"][0]["que"])
                        self.assertAlmostEqual(q["negro"], final_a, places=2)
                        self.assertAlmostEqual(self._escala(q["transform"]), escala_final_a, places=3)
                        self.assertEqual(q["will"], c["antes"][0]["will"])            # sin recomponer lo que se ve
                    else:
                        # lo nuevo ya está puesto pero sin imagen: el mayor de los dos negros
                        self.assertAlmostEqual(q["negro"], max(final_a, negro_b(q["t"])), places=2)
                for q in c["despues"]:
                    if a["tipo"] == b["tipo"] == "video":
                        self.assertNotEqual(q["que"], c["antes"][0]["que"])
                    self.assertAlmostEqual(q["negro"], negro_b(q["t"]), places=2)
                    self.assertAlmostEqual(self._escala(q["transform"]), escala_b(q["t"]), places=3)
                self.assertEqual(len({q["will"] for q in c["despues"]}), 1)
                velos = [q["velo_will"] for fase in ("antes", "pendiente", "despues") for q in c[fase]]
                if "opacity" in velos:                                                # una vez puesto, no va y viene
                    self.assertEqual(velos[velos.index("opacity"):], ["opacity"] * (len(velos) - velos.index("opacity")))


# --- un salto dentro del clip que se ve: el velo y la escala esperan al fotograma nuevo -----------------------------------------
ARNES_SALTOS = ARNES_CRUCES.split("(async () => {\n  for (let k = 0; k < 5")[0] + r"""
(async () => {
  for (let k = 0; k < 5; k++) await new Promise(r => setImmediate(r));
  const clip = efectos => ({ tipo: "video", efectos });
  const conSeek = m => { for (const v of [m.va, m.vb]) Object.defineProperty(v, "currentTime", { get: () => v._ct, set: x => { v._ct = x; v.seeking = true; } }); };
  const listo = m => { m.listos(); };
  const preparar = (efectos, t) => {
    const m = mundo(clip(efectos), clip({}));
    m.run(`buscarLinea(${t})`); listo(m); m.paso(0); conSeek(m); listo(m);
    return m;
  };
  const efectos = { fundido_img_salida_s: 1, zoom: "acercar", zoom_pct: 10 }, res = {};
  { // bucle dentro del clip: de su final (a negro) al principio
    const m = preparar(efectos, 9);
    m.run(`L.marcas = { a: 2, b: 9.98 }; L.bucle = true; hayMarcas = () => true; reproducirLinea()`);
    m.paso(0.05); m.paso(0.9);
    res.antes = m.ver();
    m.paso(0.05);                                          // cruza la marca de salida: salta a 2 y busca
    res.buscando = [m.ver()]; m.paso(0.1); res.buscando.push(m.ver());
    listo(m); m.paso(0.05); res.llega = m.ver();
  }
  { // salto en pausa, del final (a negro) al principio
    const m = preparar(efectos, 9.9);
    res.p_antes = m.ver();
    m.run(`buscarLinea(2)`); res.p_buscando = m.ver(); res.p_pendiente = m.run(`L.raf`) > 0 && m.run(`L.espera !== null`);
    listo(m); m.paso(0.016);                               // el fotograma del rAF
    res.p_llega = m.ver(); res.p_acabado = m.run(`L.espera === null`);
  }
  { // un seek que no acaba
    const m = preparar(efectos, 9.9);
    m.run(`buscarLinea(2)`); m.paso(1.0); res.n_antes = m.ver(); m.paso(0.6); res.n_vencido = m.ver();
    res.n_parado = m.run(`L.espera !== null && performance.now() - L.espera.desde >= CAMBIO_MAX_MS`);
  }
  { // sin efectos no se espera nada
    const m = preparar({}, 9);
    m.run(`buscarLinea(2)`); res.sin = m.run(`L.espera === null`);
  }
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(NODE, "no hay node")
class TestSaltoDentroDelClip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import json
        r = subprocess.run([NODE, "-e", ARNES_SALTOS, "--", "[]", JS], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_en_bucle_no_asoma_el_fotograma_final_a_plena_luz(self):
        r = self.r
        self.assertGreater(r["antes"]["negro"], 0.9)
        for q in r["buscando"]:
            self.assertEqual((q["negro"], q["transform"]), (r["antes"]["negro"], r["antes"]["transform"]))
        self.assertEqual(r["llega"]["negro"], 0)
        self.assertLess(float(r["llega"]["transform"][6:-1]), 1.03)

    def test_en_pausa_acaba_pintando_el_punto_nuevo(self):
        r = self.r
        self.assertTrue(r["p_pendiente"])
        self.assertEqual(r["p_buscando"]["negro"], r["p_antes"]["negro"])
        self.assertEqual(r["p_buscando"]["transform"], r["p_antes"]["transform"])
        self.assertEqual((r["p_llega"]["negro"], r["p_llega"]["transform"]), (0, "scale(1.02)"))
        self.assertTrue(r["p_acabado"])

    def test_un_seek_que_no_acaba_no_deja_la_imagen_en_negro(self):
        r = self.r
        self.assertGreater(r["n_antes"]["negro"], 0.8)
        self.assertEqual((r["n_vencido"]["negro"], r["n_vencido"]["transform"]), (0, "scale(1.02)"))
        self.assertTrue(r["n_parado"])

    def test_sin_efectos_no_se_espera_nada(self):
        self.assertTrue(self.r["sin"])


# --- recargar la Línea tras editar: sonando sigue donde iba y el monitor enseña el clip que ahora toca ------------------------
ARNES_RECARGA = ARNES_CRUCES.split("(async () => {\n  for (let k = 0; k < 5")[0] + r"""
const linea = clips => {
  let t = 0;
  const tomas = clips.map(([n, dur, extra]) => { const tm = { archivo: n + ".mp4", proxy: "p/" + n + ".mp4", entrada_s: 5, salida_s: 5 + dur,
    t_segmento_s: t, voz: false, ...extra }; t += dur; return tm; });
  return { duracion_s: t, titulo: "P", segmentos: [{ id: "d1", tipo: "clips", inicio_s: 0, duracion_s: t, apertura_s: 0, errores: [], tomas, fotos: [] }] };
};
const tic = async () => { for (let k = 0; k < 10; k++) await new Promise(r => setImmediate(r)); };
const ABC = [["A", 10], ["B", 10], ["C", 10]];
async function preparar(t, jugando) {
  const m = mundo({ tipo: "video" }, { tipo: "video" });
  m.run(`pedirSeguro = async () => ({ status: 200, d: __datos }); vigente = () => true;
    pintarPista = () => {}; pintarSeleccion = () => {}; pintarListaSegmentos = () => {}; refrescarPila = () => {}; lanzarLigeros = () => {};`);
  m.escrito = [];
  for (const v of [m.va, m.vb]) {
    Object.defineProperty(v, "currentTime", { get: () => v._ct, set: x => { v._ct = x; m.escrito.push(v.nombre + " t=" + x); } });
    Object.defineProperty(v, "src", { get: () => v._src, set: x => { v._src = x; m.escrito.push(v.nombre + " src=" + x); } });
  }
  m.cargar = async clips => { m.run(`__datos = ${JSON.stringify(linea(clips))}`); await m.run(`cargarLinea(null, 0)`); await tic(); };
  m.asentar = () => { for (let i = 0; i < 4; i++) { m.listos(); for (const v of [m.va, m.vb]) for (const f of v.rvfc.splice(0)) f(); m.paso(0); } };
  m.delante = () => { const v = [m.va, m.vb].find(v => v.classList.contains("delante")); return { que: v.nombre, src: String(v._src).split("/").pop() }; };
  await m.cargar(ABC);
  m.run(`buscarLinea(${t})`); m.asentar();
  if (jugando) { m.run(`reproducirLinea()`); m.paso(0); m.asentar(); }
  return m;
}
(async () => {
  await tic();
  const res = {};
  { // ▶ en 1 s, edición de zoom a los 7 s
    const m = await preparar(1, true);
    m.paso(6); m.va._ct = 11; m.escrito.length = 0;
    await m.cargar([["A", 10, { zoom: "acercar" }], ["B", 10], ["C", 10]]);
    res.zoom = { t: m.run(`tiempoLinea()`), jugando: m.run(`L.jugando`), escrito: m.escrito.slice(), delante: m.delante() };
  }
  for (const jugando of [true, false]) { // mover: B, A, C con el cabezal sobre la primera posición
    const m = await preparar(1, jugando);
    const antes = m.delante(); m.run(`L.seleccion = new Set(["d1#0"]); L.ancla = "d1#0"`);
    m.escrito.length = 0;
    await m.cargar([["B", 10], ["A", 10], ["C", 10]]); m.asentar();
    res["mover" + jugando] = { antes, despues: m.delante(), sel: m.run(`[...L.seleccion, L.ancla]`),
                               recargas: m.escrito.filter(e => e.includes(" src=") && e.includes("B.mp4")) };
  }
  { // sustituir el clip visible y deshacer
    const m = await preparar(1, false);
    await m.cargar([["D", 10], ["B", 10], ["C", 10]]); m.asentar();
    res.sustituir = m.delante();
    await m.cargar(ABC); m.asentar();
    res.deshacer = m.delante();
  }
  { // insertar otro antes: el visible cambia de índice y es el mismo <video>, sin recargarlo ni moverlo
    const m = await preparar(1, true);
    const antes = m.delante(); m.va._ct = 6; m.escrito.length = 0;
    await m.cargar([["Z", 0.4], ...ABC]); m.asentar();
    res.insertar = { antes, despues: m.delante(), delante: m.escrito.filter(e => e.startsWith(antes.que + " ")),
                     clave: m.run(`L.cargado.get(L.delante)`) };
    res.natural = [m.run(`cruceNatural({}, L.items[0], false)`), m.run(`cruceNatural(L.items[0], L.items[1], false)`)];
  }
  { // sonando de A a B: qué se escribe en el cabezal, el clip activo y el medidor
    const m = mundo({ tipo: "video" }, { tipo: "video" }), escrito = {}, lienzos = [];
    m.run(`L.pps = 10`);
    for (const id of ["tl-cabezal", "tl-activo", "med-musica", "med-voz"]) {
      escrito[id] = [];
      m.pieza(`#${id}`, { style: new Proxy({}, { set(o, k, v) { o[k] = v; escrito[id].push([k, v]); return true; } }),
                          classList: { add: c => lienzos.push(c), remove: c => lienzos.push(c), toggle: c => lienzos.push(c) } });
    }
    m.run(`buscarLinea(9.5)`); m.listos(); m.paso(0); m.run(`reproducirLinea()`);
    for (let i = 0; i < 12; i++) { m.paso(0.1); m.asentar ? m.asentar() : m.listos(); }
    res.pie = { escrito, lienzos };
    res.mmss = [0, 9.96, 59.96, 61.25, 369.99999999999994, 370, 725.4].map(x => m.run(`mmss(${x})`));
  }
  { // sonando por 25 s, una edición deja solo A (10 s)
    const m = await preparar(25, true);
    m.escrito.length = 0;
    await m.cargar([["A", 10]]);
    const puntos = m.escrito.filter(e => e.includes(" t=")).map(e => Number(e.split(" t=")[1]));    // antes de repintar nada más
    m.asentar();
    res.acortar = { jugando: m.run(`L.jugando`), t: m.run(`L.t`), delante: m.delante(), puntos };
  }
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(NODE, "no hay node")
class TestRecargaTrasEditar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import json
        r = subprocess.run([NODE, "-e", ARNES_RECARGA, "--", "[]", JS], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_editar_sonando_sigue_donde_iba_sin_buscar(self):
        z = self.r["zoom"]
        self.assertAlmostEqual(z["t"], 7, places=2)
        self.assertTrue(z["jugando"])
        self.assertEqual(z["escrito"], [])                       # ni currentTime ni src
        self.assertEqual(z["delante"]["src"], "A.mp4")

    def test_mover_cambia_el_monitor_al_clip_que_ahora_toca(self):
        for k in ("movertrue", "moverfalse"):
            with self.subTest(k):
                m = self.r[k]
                self.assertEqual((m["antes"]["src"], m["despues"]["src"]), ("A.mp4", "B.mp4"))
                self.assertNotEqual(m["antes"]["que"], m["despues"]["que"])      # el precargado, sin parpadeo
                self.assertEqual(m["recargas"], [])                              # y sin recargarlo
                self.assertEqual(m["sel"], ["d1#1", "d1#1"])                     # la selección sigue a su clip

    def test_sustituir_y_deshacer(self):
        self.assertEqual(self.r["sustituir"]["src"], "D.mp4")
        self.assertEqual(self.r["deshacer"]["src"], "A.mp4")

    def test_insertar_antes_no_toca_el_video_que_se_ve(self):
        i = self.r["insertar"]
        self.assertEqual(i["despues"], i["antes"])
        self.assertEqual(i["delante"], [])
        self.assertEqual(i["clave"], "d1#1")

    def test_mmss_redondea_antes_de_separar(self):
        self.assertEqual(self.r["mmss"], ["0:00,0", "0:10,0", "1:00,0", "1:01,3", "6:10,0", "6:10,0", "12:05,4"])

    def test_sonando_en_el_pie_solo_se_escribe_transform(self):
        """Fluidez: left, width, height o cambiar clases en cada fotograma repintan el pie y el vídeo va a tirones."""
        e, clases = self.r["pie"]["escrito"], self.r["pie"]["lienzos"]
        self.assertEqual({k for w in e.values() for k, _ in w}, {"transform"})
        self.assertEqual(clases, [])
        self.assertGreater(len(e["tl-cabezal"]), 10)                         # se mueve en cada fotograma
        self.assertEqual(e["tl-cabezal"][0][1], "translateX(95px)")
        self.assertEqual([v for _, v in e["tl-activo"]],                     # y la lámina, solo en el corte: A (0-10 s) y B (10-20 s)
                         ["translateX(1px) scaleX(0.98)", "translateX(101px) scaleX(0.98)"])

    def test_acortar_la_linea_sonando_se_para_en_su_final(self):
        a = self.r["acortar"]
        self.assertEqual((a["jugando"], a["t"], a["delante"]["src"]), (False, 10, "A.mp4"))
        self.assertTrue(a["puntos"])
        self.assertAlmostEqual(a["puntos"][-1], 15, places=1)    # la salida de A (5 + 10), no 30 s de su original

    def test_un_clip_que_ya_no_esta_no_cuenta_como_cruce_natural(self):
        self.assertEqual(self.r["natural"], [False, True])


# --- el reloj de la Línea espera a la música y la sigue; el vídeo entrante arranca un poco antes del corte ---------------------
ARNES_RELOJ = ARNES_CRUCES.split("(async () => {\n  for (let k = 0; k < 5")[0] + r"""
// La música simulada: tras play() (o tras un salto) tarda `retraso` ms en sonar y luego avanza a `ritmo` veces el tiempo real.
function conMusica(opciones = {}) {
  const m = mundo({ tipo: "video" }, { tipo: "video" }), seeks = [];
  const a = { dataset: {}, readyState: 4, seeking: false, paused: true, muted: false, volume: 1, retraso: 100, ritmo: 1, _ct: 0, espera: 0, seeks,
    get currentTime() { return a._ct; }, set currentTime(x) { a._ct = x; a.seeking = true; a.espera = a.retraso; seeks.push(x); },
    set src(x) { a._src = x; }, get src() { return a._src; },
    play() { a.paused = false; a.espera = a.retraso; return Promise.resolve(); }, pause() { a.paused = true; },
    avanzar(ms) { if (a.seeking) a.seeking = false;
      if (a.paused) return; const e = Math.min(ms, a.espera); a.espera -= e; a._ct += (ms - e) / 1000 * a.ritmo; } };
  Object.assign(a, opciones);
  m.pieza("#lin-audio", a);
  m.run(`for (const x of L.items) { x.seg = L.items[0].seg; x.seg.musica = { audio: "c.mp3", desde_s: 30, duracion_s: 20, ganancia_db: 0 }; }`);
  m.a = a;
  m.t = () => m.run(`tiempoLinea()`);
  m.desfase = () => (a._ct - 30 - m.t()) * 1000;                       // ms; negativo = la música va por detrás del cabezal
  m.cuadros = (n, cada) => { for (let i = 0; i < n; i++) { a.avanzar(16); m.paso(0.016); if (cada) cada(i); } };
  m.run(`buscarLinea(1)`); m.listos(); a.avanzar(16); m.paso(0);
  return m;
}
(async () => {
  for (let k = 0; k < 5; k++) await new Promise(r => setImmediate(r));
  const res = {};
  { // ▶ con la música tardando 100 ms
    const m = conMusica(); const ts = [];
    m.run(`reproducirLinea()`); m.cuadros(4, () => ts.push(m.t()));
    res.espera = ts.slice(); m.cuadros(30, () => ts.push(m.t()));
    res.arranque = { desfase: m.desfase(), avanza: ts.every((t, i) => !i || t >= ts[i - 1]), mayor: Math.max(...ts.slice(1).map((t, i) => t - ts[i])) };
  }
  { // la música nunca suena: el cabezal no se queda parado
    const m = conMusica({ retraso: 1e9 }); m.run(`reproducirLinea()`); m.cuadros(100); res.muda = m.t();
  }
  { // sin música: el reloj de siempre, sin esperar a nada
    const m = conMusica(); m.run(`L.items[0].seg.musica = null; reproducirLinea()`); m.cuadros(10); res.sin = m.t();
  }
  { // salto sonando: también espera, y un salto corto (0,2 s) mueve la música en vez de deshacerse
    const m = conMusica(); m.run(`reproducirLinea()`); m.cuadros(40); m.a.seeks.length = 0;
    const antes = m.t(); m.run(`buscarLinea(${antes + 0.2})`); m.cuadros(40);
    res.salto = { seeks: m.a.seeks.length, avance: m.t() - antes, desfase: m.desfase() };
  }
  { // la música va un 3 % más lenta: el cabezal la sigue sin saltos
    const m = conMusica({ ritmo: 0.97 }); m.run(`reproducirLinea()`); m.cuadros(40); const ts = []; m.a.seeks.length = 0;
    m.cuadros(300, () => ts.push(m.t()));
    const d = ts.slice(1).map((t, i) => (t - ts[i]) * 1000);
    res.lenta = { desfase: m.desfase(), min: Math.min(...d), max: Math.max(...d), seeks: m.a.seeks.length };
  }
  { // currentTime da un pico suelto de −150 ms: no se nota en el cabezal; y si se congela, tampoco lo arrastra
    const m = conMusica(); m.run(`reproducirLinea()`); m.cuadros(60);
    const ct = m.a._ct; m.a._ct = ct - 0.15; m.paso(0.016); m.a._ct = ct + 0.016; m.cuadros(20); res.pico = m.desfase();
    const t = m.t(); for (let i = 0; i < 10; i++) m.paso(0.016); res.congelada = m.t() - t;
  }
  { // pausar durante la espera deja el cabezal donde estaba
    const m = conMusica(); m.run(`reproducirLinea()`); m.cuadros(3); m.run(`pausarLinea()`);
    res.pausa = { t: m.run(`L.t`), arranque: m.run(`L.arranque`) };
  }
  const rvfc = m => { for (const v of [m.va, m.vb]) for (const f of v.rvfc.splice(0)) f(); };
  { // el corte (10 s): el entrante arranca antes, mudo y detrás, y pasa delante en el mismo paso en que se cruza
    const m = mundo({ tipo: "video" }, { tipo: "video" });
    m.run(`buscarLinea(9.5)`); m.listos(); m.paso(0); m.listos(); m.run(`reproducirLinea()`); m.paso(0.35);
    const foto = () => ({ delante: m.ver().que, b_suena: !m.vb.paused, b_mudo: m.vb.muted });
    res.lejos = foto(); m.paso(0.08); res.cerca = foto(); m.paso(0.03); rvfc(m); m.paso(0.02); res.listo = foto();
    m.paso(0.03); res.cruzado = { t: m.t ? 0 : m.run(`tiempoLinea()`), ...foto(), a_parado: m.va.paused, adelanto: m.run(`L.adelanto`) };
    res.aprende = [m.run(`L.latencias`), m.run(`adelantoCorte()`)];                          // tardó 30 ms: al siguiente, 50 (el mínimo)
    res.topes = [[0.09], [0.2, 0.03]].map(l => m.run(`L.latencias = ${JSON.stringify(l)}; adelantoCorte()`));
  }
  { // la precarga: en pausa en su entrada; sonando, antes de ella; y los metadatos tardíos no deshacen un salto
    const m = mundo({ tipo: "video" }, { tipo: "video" }), oyentes = [];
    m.run(`buscarLinea(2)`); m.listos(); m.run(`L.cargado.delete(videosLinea()[1])`); m.paso(0); res.precarga = [m.vb._ct];
    m.run(`reproducirLinea()`); m.paso(0.1); res.precarga.push(m.vb._ct);
    m.run(`L.cargado.delete(videosLinea()[1])`); m.vb.dataset.src = ""; m.vb.addEventListener = (n, f) => oyentes.push([n, f]);
    m.paso(0.1); m.vb.readyState = 1; m.run(`buscarLinea(13)`);
    for (const [n, f] of oyentes) if (n === "loadedmetadata") f();
    res.metadatos = [oyentes.length > 0, m.vb._ct];
  }
  { // con música, el vídeo sale un poco después que ella
    const m = conMusica(); m.run(`reproducirLinea()`); m.cuadros(1); const p = [!m.a.paused, !m.va.paused]; m.cuadros(3); res.orden = [...p, !m.va.paused];
  }
  for (const [nombre, accion] of [["pausa", `pausarLinea()`], ["salto", `buscarLinea(3)`]]) { // se arrepiente antes del corte
    const m = mundo({ tipo: "video" }, { tipo: "video" });
    m.run(`buscarLinea(9.5)`); m.listos(); m.paso(0); m.listos(); m.run(`reproducirLinea()`); m.paso(0.46);
    const antes = !m.vb.paused; m.vb._ct = 5.03; m.run(accion); m.listos(); m.paso(0);
    res["arrepentido_" + nombre] = { antes, b_parado: m.vb.paused, b_en: m.vb.currentTime, adelanto: m.run(`L.adelanto`), delante: m.ver().que };
  }
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(NODE, "no hay node")
class TestRelojSigueALaMusica(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import json
        r = subprocess.run([NODE, "-e", ARNES_RELOJ, "--", "[]", JS], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_el_cabezal_espera_a_que_suene_la_musica(self):
        self.assertEqual(self.r["espera"], [1, 1, 1, 1])
        a = self.r["arranque"]
        self.assertLess(abs(a["desfase"]), 5)
        self.assertTrue(a["avanza"])
        self.assertLess(a["mayor"], 0.04)

    def test_si_la_musica_no_llega_a_sonar_el_cabezal_sigue(self):
        self.assertGreater(self.r["muda"], 1.8)
        self.assertLess(self.r["muda"], 2.2)                     # 1,6 s menos la espera máxima (0,6 s)

    def test_sin_musica_no_se_espera(self):
        self.assertAlmostEqual(self.r["sin"], 1.16, places=3)

    def test_un_salto_corto_sonando_mueve_la_musica(self):
        s = self.r["salto"]
        self.assertEqual(s["seeks"], 1)
        self.assertGreater(s["avance"], 0.6)
        self.assertLess(abs(s["desfase"]), 5)

    def test_sigue_a_una_musica_mas_lenta_sin_saltos(self):
        x = self.r["lenta"]
        self.assertLess(abs(x["desfase"]), 20)
        self.assertEqual(x["seeks"], 0)
        self.assertGreater(x["min"], 15)                         # cada paso de 16 ms, entre 15 y 17: nada que se vea
        self.assertLess(x["max"], 17)

    def test_ni_un_pico_ni_una_congelacion_arrastran_el_cabezal(self):
        self.assertLess(abs(self.r["pico"]), 5)
        self.assertGreater(self.r["congelada"], 0.15)

    def test_pausar_mientras_espera(self):
        self.assertEqual(self.r["pausa"], {"t": 1, "arranque": None})

    def test_el_entrante_arranca_antes_y_el_corte_cae_en_su_sitio(self):
        r = self.r
        self.assertEqual(r["lejos"], {"delante": "a", "b_suena": False, "b_mudo": True})
        self.assertEqual(r["cerca"], {"delante": "a", "b_suena": True, "b_mudo": True})
        self.assertEqual(r["listo"]["delante"], "a")             # ya tiene imagen, pero aún no es su turno
        self.assertGreaterEqual(r["cruzado"]["t"], 10)
        self.assertEqual((r["cruzado"]["delante"], r["cruzado"]["a_parado"], r["cruzado"]["adelanto"]), ("b", True, None))

    def test_si_no_se_llega_al_corte_el_entrante_vuelve_a_su_entrada(self):
        for k in ("pausa", "salto"):
            with self.subTest(k):
                x = self.r["arrepentido_" + k]
                self.assertEqual(x, {"antes": True, "b_parado": True, "b_en": 5 if k == "pausa" else 4.9, "adelanto": None, "delante": "a"})

    def test_el_adelanto_sale_de_lo_que_tardaron_los_ultimos(self):
        self.assertAlmostEqual(self.r["aprende"][0][0], 0.03, places=3)
        self.assertEqual(self.r["aprende"][1], 0.05)
        self.assertAlmostEqual(self.r["topes"][0], 0.106, places=3)
        self.assertEqual(self.r["topes"][1], 0.16)

    def test_sonando_se_precarga_antes_de_la_entrada(self):
        self.assertEqual(self.r["precarga"], [5, 4.9])

    def test_unos_metadatos_tardios_no_deshacen_un_salto(self):
        self.assertEqual(self.r["metadatos"], [True, 8])          # 13 s es el segundo 3 de B, que entra en el 5

    def test_el_video_sale_despues_que_la_musica(self):
        self.assertEqual(self.r["orden"], [True, False, True])


ARNES_COMPILAR = r"""
const fs = require("fs"), vm = require("vm");
const enApp = process.argv[process.argv.length - 3] === "app";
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
const invocaciones = [], oyentes = {}, clics = {}, mensajes = [], intervalos = [], almacen = {}, creados = [], temporizadores = [], limpiados = [];
let respuestas = {}, alDia = true, respuestaConfirm = () => true, finalRechazada = false, previaFalla = false;
async function fetch() { return { status: 200, json: async () => ({ segmentos: [] }) }; }
const els = {};
const document = U();
document.querySelector = sel => els[sel] || (els[sel] = U());
document.createElement = tag => { const e = U(); e.tag = tag; e.addEventListener = (t, f) => { if (t === "click") e.alClic = f; }; creados.push(e); return e; };
const pintadas = [];
const escDoc = {};
document.addEventListener = (tipo, f) => { (escDoc[tipo] = escDoc[tipo] || []).push(f); };
for (const id of ["#compilar-boton", "#compilar-previa", "#compilar-exportar", "#exp-ok", "#compilar-cancelar", "#compilar-cancelar-si", "#compilar-cancelar-no", "#compilar-carpeta", "#compilar-fin-cerrar", "#compilar-texto", "#compilar-ver-registro"]) {
  els[id] = U(); els[id].addEventListener = (tipo, f) => { if (tipo === "click") clics[id] = f; };
}
const window = U();
window.addEventListener = () => {};
window.__MONTADOR_MEDIOS__ = undefined;
window.__TAURI__ = enApp ? {
  core: { invoke: async (nombre, a) => {
    invocaciones.push({ nombre, a });
    if (nombre === "estado_app") return { tema: "oscuro", generacion: 1, proyecto: "/v/P/montaje", recientes: [] };
    if (nombre === "api") {
      if (a.op === "previa_al_dia" && previaFalla) throw new Error("sin red");
      if (a.op === "previa_al_dia") return { estado: 200, cuerpo: { al_dia: alDia, previa: null } };
      return { estado: 200, cuerpo: { segmentos: [], titulo: "Picos" } };
    }
    if (nombre === "claude_historial") return [];
    if (nombre === "compilar" && a.tipo === "final" && finalRechazada) throw "la versión final no se ha confirmado";
    if (nombre in respuestas) { const r = respuestas[nombre]; if (typeof r === "function") return r(a); return r; }
    return null;
  } },
  event: { listen: async (nombre, f) => { const antes = oyentes[nombre]; oyentes[nombre] = ev => { if (antes) antes(ev); return f(ev); }; return () => {}; } },
} : undefined;
class HTMLElement { constructor(escribe) { this.escribe = escribe; } matches() { return this.escribe; } }
const ctx = vm.createContext({
  HTMLElement, document, window, localStorage: { getItem: k => (k in almacen ? almacen[k] : null), setItem: (k, v) => { almacen[k] = String(v); } }, location: { hash: "" }, fetch, URLSearchParams,
  confirm: m => { mensajes.push(m); return respuestaConfirm(m); },
  setTimeout: (f, ms) => { temporizadores.push({ f, ms }); return temporizadores.length; }, clearTimeout: n => { limpiados.push(n); }, setInterval: (f, ms) => { intervalos.push(ms); return intervalos.length; }, clearInterval: () => { intervalos.push("clear"); }, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, performance, Date, Math, JSON, Promise, Map, Set, Array, Object,
  Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp,
});
const fuentes = process.argv[process.argv.length - 1].split("|");
for (const f of fuentes) vm.runInContext(fs.readFileSync(f, "utf8"), ctx);
const exportar = async () => { await clics["#compilar-exportar"](); await pausa(); await clics["#exp-ok"](); await pausa(); };
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const pausa = async () => { for (let k = 0; k < 20; k++) await esperar(); };
const llamadas = nombre => invocaciones.filter(i => i.nombre === nombre).map(i => i.a);
els["#registro-lineas"] = U(); els["#registro-lineas"].replaceChildren = (...n) => { pintadas.push(n.map(x => x.textContent)); };
(async () => {
  await pausa();
  const res = {};
  res.hidden_inicial = els["#compilar"] ? els["#compilar"].hidden : null;
  res.oyentes = Object.keys(oyentes).filter(k => k.startsWith("tarea-"));
  res.invoca_tarea_en_curso = llamadas("tarea_en_curso").length;
  if (!enApp) { console.log(JSON.stringify(res)); return; }
  run(`st.proyecto = { titulo: "Picos" }`);

  // previa: invoca compilar sin preguntar nada
  await clics["#compilar-previa"](); await pausa();
  res.previa = llamadas("compilar");
  res.previa_confirm = mensajes.length;
  res.desactivado_en_curso = els["#compilar-boton"].disabled;
  res.cancelar_visible = els["#compilar-cancelar"].hidden === false;
  // un segundo clic con la tarea en curso invoca igual (Rust la encola)
  await clics["#compilar-previa"](); await pausa();
  res.previa_doble = llamadas("compilar").length;

  // progreso: segmento 2 de 4 con el 52 % del segmento -> 38 %
  oyentes["tarea-progreso"]({ payload: { tipo: "previa", evento: { paso: "segmento", i: 2, n: 4, id: "dia2" } } });
  res.progreso_paso = els["#compilar-texto"].textContent;
  oyentes["tarea-progreso"]({ payload: { tipo: "previa", evento: { hecho_s: 2.08, total_s: 4 } } });
  res.progreso = els["#compilar-texto"].textContent;
  res.relleno = els["#compilar-relleno"].style.width;
  res.barra_visible = els["#compilar-barra"].hidden === false;
  oyentes["tarea-progreso"]({ payload: { tipo: "previa", evento: { paso: "unir" } } });
  oyentes["tarea-progreso"]({ payload: { tipo: "previa", evento: { hecho_s: 1, total_s: 4 } } });
  res.progreso_unir = els["#compilar-texto"].textContent;

  // cancelar
  run(`COMP.registro.inicio = Date.now() - 12 * 60000 - 5000`);
  await clics["#compilar-cancelar"](); await pausa();
  res.pregunta = { texto: els["#compilar-cancelar-texto"].textContent, visible: els["#compilar-cancelar-confirma"].hidden === false,
                   boton_oculto: els["#compilar-cancelar"].hidden, cancelados: llamadas("cancelar_tarea").length };
  await clics["#compilar-cancelar-no"](); await pausa();
  res.tras_no = { visible: els["#compilar-cancelar-confirma"].hidden === false, boton_oculto: els["#compilar-cancelar"].hidden, cancelados: llamadas("cancelar_tarea").length };
  await clics["#compilar-cancelar"](); await pausa();
  await clics["#compilar-cancelar-si"](); await pausa();
  res.cancelar = llamadas("cancelar_tarea").length;
  oyentes["tarea-progreso"]({ payload: { tipo: "previa", evento: { hecho_s: 3, total_s: 4 } } });
  res.cancelar_deshabilitado = els["#compilar-cancelar"].disabled;

  // fin ok de la previa
  oyentes["tarea-fin"]({ payload: { tipo: "previa", ok: true, resultado: { salida: "/v/P/montaje/previas/Picos v3 (baja).mp4" } } });
  res.fin_texto = els["#compilar-fin-texto"].textContent;
  res.fin_visible = els["#compilar-fin"].hidden === false;
  res.fin_carpeta_visible = els["#compilar-carpeta"].hidden === false;
  res.fin_boton_activo = els["#compilar-boton"].disabled === false;
  res.fin_barra_oculta = els["#compilar-barra"].hidden;
  await clics["#compilar-carpeta"](); await pausa();
  res.abrir_carpeta = llamadas("abrir_carpeta");

  // final: la página ya no pregunta (lo hace Rust dentro de `compilar`); solo pasa `avisoPrevia` y, si Rust dice que
  // no, vuelve al reposo sin mostrar un error
  mensajes.length = 0; finalRechazada = true; alDia = false;
  await exportar();
  res.final_no = { invocaciones: llamadas("compilar").slice(2), en_curso: els["#compilar-boton"].disabled, fin_visible: els["#compilar-fin"].hidden === false };
  finalRechazada = false; alDia = true;
  await exportar();
  res.final_al_dia = llamadas("compilar").pop();
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "x" } });
  // si falla la consulta de la previa, la final sigue y el diálogo avisa
  previaFalla = true;
  await exportar();
  res.final_previa_falla = llamadas("compilar").pop();
  previaFalla = false;
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "x" } });
  alDia = false;
  await exportar();
  res.final_si = llamadas("compilar");
  res.confirm_final = mensajes.length;
  res.cancelar_reactivado = els["#compilar-cancelar"].disabled;
  const anchos = [];
  const ev = e => { oyentes["tarea-progreso"]({ payload: { tipo: "final", evento: e } }); anchos.push(parseInt(els["#compilar-relleno"].style.width)); };
  ev({ paso: "segmento", i: 1, n: 2, id: "a" }); ev({ hecho_s: 5, total_s: 5 });
  ev({ paso: "segmento", i: 2, n: 2, id: "b" }); ev({ hecho_s: 5, total_s: 5 });
  ev({ paso: "unir" }); ev({ hecho_s: 10, total_s: 10 });
  ev({ paso: "copia1080" }); ev({ hecho_s: 10, total_s: 10 });
  ev({ paso: "previa" }); ev({ hecho_s: 10, total_s: 10 });
  ev({ paso: "movil" }); ev({ hecho_s: 10, total_s: 10 });
  ev({ paso: "mlt" }); ev({ paso: "capitulos" }); ev({ paso: "miniaturas" });
  res.anchos_final = anchos;
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: true, resultado: { rutas: { final: "/v/Montajes/Picos/Picos v3.mp4", previa: "x", movil: "y", mlt: "z" } } } });
  res.fin_final = els["#compilar-fin-texto"].textContent;
  await clics["#compilar-carpeta"](); await pausa();
  res.abrir_carpeta_final = llamadas("abrir_carpeta").pop();

  // doble clic en Final: una sola confirmación
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "x" } });
  const antesDoble = llamadas("compilar").length;
  await clics["#compilar-exportar"](); await pausa();
  const d1 = clics["#exp-ok"](), d2 = clics["#exp-ok"]();
  await d1; await d2; await pausa();
  res.doble_confirm = llamadas("compilar").length - antesDoble;
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "x" } });

  // menú: Escape y clic fuera lo cierran
  els["#compilar-menu"].hidden = false;
  for (const f of escDoc.keydown) f({ key: "Escape" });
  res.escape = els["#compilar-menu"].hidden;
  els["#compilar-menu"].hidden = false;
  for (const f of escDoc.click) f({ target: { closest: () => null } });
  res.fuera = els["#compilar-menu"].hidden;
  els["#compilar-menu"].hidden = false;
  for (const f of escDoc.click) f({ target: { closest: () => ({}) } });
  res.dentro = els["#compilar-menu"].hidden;

  // fin con error e incompleta
  respuestas = {};
  await clics["#compilar-previa"](); await pausa();
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "pico real +0.4 dBTP", incompleta: "AVISO: a medias\nEscritas:\n  - vídeo final 1080p: /v/Montajes/Picos/Picos v4.mp4" } });
  res.error_texto = els["#compilar-fin-texto"].textContent;
  res.error_detalle = els["#compilar-fin-detalle"].textContent;
  res.error_carpeta = run(`COMP.carpeta`);
  res.error_clase = els["#compilar-fin"].classList;
  oyentes["tarea-fin"]({ payload: { tipo: "previa", ok: false, error: "cancelado" } });
  res.cancelado_texto = els["#compilar-fin-texto"].textContent;

  // rechazo de Rust («ya hay una tarea en curso»): se vuelve al reposo con el mensaje
  respuestas = { compilar: () => { throw "ya hay una tarea en curso"; } };
  await clics["#compilar-previa"](); await pausa();
  res.rechazo_texto = els["#compilar-fin-texto"].textContent;
  res.rechazo_activo = els["#compilar-boton"].disabled === false;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _compilar(modo):
    import json
    r = subprocess.run([NODE, "-e", ARNES_COMPILAR, "--", modo, "x", JS + "|" + JS_COMPILAR], capture_output=True, text=True,
                       timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestCompilar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _compilar("app")
        cls.web = _compilar("web")

    def test_oculto_en_web(self):
        self.assertNotEqual(self.web["hidden_inicial"], False)
        self.assertEqual(self.web["oyentes"], [])
        self.assertEqual(self.web["invoca_tarea_en_curso"], 0)
        self.assertEqual(self.app["hidden_inicial"], False)
        self.assertEqual(sorted(self.app["oyentes"]), ["tarea-cola", "tarea-fin", "tarea-progreso"])
        self.assertEqual(self.app["invoca_tarea_en_curso"], 1)

    def test_previa_invoca_compilar(self):
        self.assertEqual(self.app["previa"], [{"tipo": "previa"}])
        self.assertEqual(self.app["previa_confirm"], 0)

    def test_final_la_confirma_rust_no_la_pagina(self):
        a = self.app
        # rechazada por Rust: se invocó con el aviso (no hay previa al día), sin error visible y sin confirm() de la página
        self.assertEqual(a["final_no"]["invocaciones"], [{"tipo": "final", "avisoPrevia": True, "opciones": {"perfil": "4k", "alcance": "todo", "extras": ["copia1080", "capitulos", "miniaturas"]}}])
        self.assertFalse(a["final_no"]["fin_visible"])
        self.assertEqual(a["final_al_dia"], {"tipo": "final", "avisoPrevia": False, "opciones": {"perfil": "4k", "alcance": "todo", "extras": ["copia1080", "capitulos", "miniaturas"]}})
        self.assertEqual(a["final_si"][-1], {"tipo": "final", "avisoPrevia": True, "opciones": {"perfil": "4k", "alcance": "todo", "extras": ["copia1080", "capitulos", "miniaturas"]}})
        self.assertEqual(a["confirm_final"], 0)
        self.assertEqual(a["final_previa_falla"], {"tipo": "final", "avisoPrevia": True, "opciones": {"perfil": "4k", "alcance": "todo", "extras": ["copia1080", "capitulos", "miniaturas"]}})

    def test_progreso_pinta_barra(self):
        a = self.app
        self.assertEqual(a["progreso_paso"], "▸ Exportando: segmento 2 de 4 · 23 %")   # previa: segmentos 0-90 %
        self.assertEqual(a["progreso"], "▸ Exportando: segmento 2 de 4 · 34 %")
        self.assertEqual(a["relleno"], "34%")
        self.assertTrue(a["barra_visible"])
        self.assertEqual(a["progreso_unir"], "▸ Exportando: uniendo · 93 %")     # unir 90-100 %

    def test_fin_ok_muestra_abrir_carpeta(self):
        a = self.app
        self.assertEqual(a["fin_texto"], "Previa lista: Picos v3 (baja).mp4")
        self.assertTrue(a["fin_visible"] and a["fin_carpeta_visible"] and a["fin_boton_activo"])
        self.assertTrue(a["fin_barra_oculta"])
        self.assertEqual(a["abrir_carpeta"], [{"ruta": "/v/P/montaje/previas"}])
        self.assertEqual(a["fin_final"], "Exportación lista: Picos v3.mp4")
        self.assertEqual(a["abrir_carpeta_final"], {"ruta": "/v/Montajes/Picos"})

    def test_fin_error_muestra_mensaje_e_incompleta(self):
        a = self.app
        self.assertEqual(a["error_texto"], "No se pudo exportar: pico real +0.4 dBTP")
        self.assertIn("AVISO: a medias", a["error_detalle"])
        self.assertEqual(a["error_carpeta"], "/v/Montajes/Picos")
        self.assertEqual(a["cancelado_texto"], "Exportación cancelada")

    def test_cancelar_pregunta_en_la_pagina(self):
        a = self.app
        self.assertEqual(a["pregunta"], {"texto": "¿Cancelar la previa? Lleva 12 min y se perderá lo hecho.", "visible": True,
                                         "boton_oculto": True, "cancelados": 0})
        self.assertEqual(a["tras_no"], {"visible": False, "boton_oculto": False, "cancelados": 0})
        self.assertEqual(a["cancelar"], 1)
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertIn(">Sí, cancelar<", html)

    def test_cancelar(self):
        self.assertEqual(self.app["cancelar"], 1)
        self.assertTrue(self.app["cancelar_deshabilitado"])      # los eventos de progreso no lo reactivan
        self.assertFalse(self.app["cancelar_reactivado"])        # una tarea nueva sí

    def test_doble_clic_en_final_una_confirmacion(self):
        self.assertEqual(self.app["doble_confirm"], 1)

    def test_menu_se_cierra_con_escape_y_clic_fuera(self):
        a = self.app
        self.assertTrue(a["escape"] and a["fuera"])
        self.assertFalse(a["dentro"])

    def test_porcentaje_monotono_en_la_final(self):
        a = self.app["anchos_final"]
        self.assertEqual(a, sorted(a))
        self.assertEqual(a[0], 0)
        self.assertEqual((a[3], a[5], a[-1]), (60, 72, 99))

    def test_boton_activo_en_curso_y_segunda_previa_se_encola(self):
        a = self.app
        self.assertFalse(a["desactivado_en_curso"])
        self.assertTrue(a["cancelar_visible"])
        self.assertEqual(a["previa_doble"], 2)
        self.assertEqual(a["rechazo_texto"], "No se pudo exportar: ya hay una tarea en curso")
        self.assertTrue(a["rechazo_activo"])


CUERPO_REGISTRO = r"""
els["#registro-cola"] = U(); els["#registro-cola"].replaceChildren = (...n) => { colas.push(n.length); };
const colas = [];
const prog = (tipo, evento) => oyentes["tarea-progreso"]({ payload: { tipo, evento } });
(async () => {
  await pausa();
  const res = {};
  run(`st.proyecto = { titulo: "Picos" }`);
  await clics["#compilar-previa"](); await pausa();
  // panel cerrado: la línea se guarda pero no se pinta
  prog("previa", { mensaje: "Preparando el segmento 1" });
  res.cerrado_pintadas = pintadas.length;
  res.cerrado_lineas = JSON.parse(JSON.stringify(run(`COMP.registro.lineas`)));
  // abrir: se recuerda y se pinta
  await clics["#compilar-texto"](); await pausa();
  res.recordado = almacen["estudio.registro"];
  res.abierto_hidden = els["#compilar-registro"].hidden;
  res.abierto_pintadas = pintadas.slice(-1)[0];
  res.texto_abierto = els["#compilar-texto"].textContent;
  res.reloj = intervalos.slice();
  // cabecera
  const cab = () => run(`textoCabeceraRegistro(Date.now())`);
  run(`COMP.registro.inicio = Date.now() - 252000; COMP.registro.pct = 50; COMP.registro.memoria = { usada: 3.4 * 1024 ** 3, tope: 9.5 * 1024 ** 3 }`);
  res.cab_completa = cab();
  run(`COMP.registro.pct = 2`); res.cab_poco_pct = cab();
  run(`COMP.registro.pct = 50; COMP.registro.inicio = Date.now() - 10000`); res.cab_poco_tiempo = cab();
  run(`COMP.registro.pct = 90; COMP.registro.inicio = Date.now() - 30000; COMP.registro.memoria = { usada: 3.4 * 1024 ** 3, tope: null }`); res.cab_menos_1 = cab();
  prog("previa", { hecho_s: 1, total_s: 4, memoria: { usada: 2 * 1024 ** 3, tope: 8 * 1024 ** 3 } });
  res.cab_evento = els["#registro-cabecera"].textContent;
  // pasos como línea
  prog("previa", { paso: "unir" }); prog("previa", { paso: "segmento", i: 1, n: 2, id: "a" });
  res.lineas_pasos = run(`COMP.registro.lineas.map(l => l.texto)`);
  res.hora = run(`COMP.registro.lineas[0].hora`);
  // tope de 500
  for (let k = 0; k < 600; k++) prog("previa", { mensaje: "m" + k });
  res.tope = run(`COMP.registro.lineas.length`);
  res.primera = run(`COMP.registro.lineas[0].texto`);
  res.ultima = run(`COMP.registro.lineas[COMP.registro.lineas.length - 1].texto`);
  // cola
  oyentes["tarea-cola"]({ payload: { cola: [{ id: "7", tipo: "previa", texto: "Previa" }, { id: "8", tipo: "final", texto: "Final 4K" }] } });
  res.cola_filas = creados.filter(e => e.className === "registro-fila-cola").length;
  res.cola_hijos = colas.slice(-1)[0];
  const quitar = creados.filter(e => e.className === "registro-quitar").slice(-2);
  const clase = c => creados.filter(e => e.className === c);
  const antesQ = clase("registro-quitar").length;
  await quitar[1].alClic(); await pausa();
  res.pregunta_quitar = { quitado: llamadas("quitar_de_cola").length, si: clase("registro-quitar-si").length, no: clase("registro-quitar-no").length,
                          espera: temporizadores[temporizadores.length - 1].ms, si_texto: clase("registro-quitar-si")[0].textContent };
  // la pregunta sobrevive a que se repinte la cola (línea de registro, progreso, `tarea-cola` con la misma fila)
  const siAntes = clase("registro-quitar-si").length, tq = run(`COMP.quitando.t`);
  prog("previa", { mensaje: "otra línea" });
  oyentes["tarea-cola"]({ payload: { cola: [{ id: "7", tipo: "previa", texto: "Previa" }, { id: "8", tipo: "final", texto: "Final 4K" }] } });
  res.sobrevive = { sigue: run(`COMP.quitando && COMP.quitando.id`), repintada: clase("registro-quitar-si").length - siAntes, limpiado: limpiados.includes(tq) };
  temporizadores[temporizadores.length - 1].f();                       // a los 4 s vuelve a la ×
  res.vuelve = { quitado: llamadas("quitar_de_cola").length, cruces: clase("registro-quitar").length - antesQ };
  await quitar[1].alClic(); await pausa();                             // otra vez: «No» también vuelve
  await clase("registro-quitar-no").slice(-1)[0].alClic(); await pausa();
  res.no_quita = { quitado: llamadas("quitar_de_cola").length, cruces: clase("registro-quitar").length - antesQ };
  // si la fila desaparece de la cola, la pregunta y su temporizador se limpian
  await clase("registro-quitar").slice(-1)[0].alClic(); await pausa();
  const t2 = run(`COMP.quitando.t`);
  oyentes["tarea-cola"]({ payload: { cola: [{ id: "7", tipo: "previa", texto: "Previa" }] } });
  res.fila_desaparece = { quitando: run(`COMP.quitando`), limpiado: limpiados.includes(t2) };
  oyentes["tarea-cola"]({ payload: { cola: [{ id: "7", tipo: "previa", texto: "Previa" }, { id: "8", tipo: "final", texto: "Final 4K" }] } });
  await clase("registro-quitar").slice(-1)[0].alClic(); await pausa();
  await clase("registro-quitar-si").slice(-1)[0].alClic(); await pausa();
  res.quitar = llamadas("quitar_de_cola");
  res.cola_nota = creados.filter(e => e.className === "registro-cola-titulo").slice(-1)[0].title;
  // con tarea en curso: botón activo, diálogo «Añadir a la cola» e invoca compilar
  res.boton_activo = els["#compilar-boton"].disabled === false;
  const antes = llamadas("compilar").length;
  await clics["#compilar-exportar"](); await pausa();
  res.dialogo_ok = els["#exp-ok"].textContent;
  await clics["#exp-ok"](); await pausa();
  res.encola_invoca = llamadas("compilar").length - antes;
  // fin y «Ver registro»
  oyentes["tarea-fin"]({ payload: { tipo: "previa", ok: true, resultado: { salida: "/v/P/montaje/previas/Picos v3 (baja).mp4" } } });
  res.ver_visible = els["#compilar-ver-registro"].hidden === false;
  res.ver_oculto_antes = els["#compilar-registro-ver"].hidden;
  await clics["#compilar-ver-registro"]();
  res.ver_mostrado = els["#compilar-registro-ver"].hidden === false;
  res.ver_texto = els["#compilar-registro-ver"].textContent;
  await clics["#compilar-ver-registro"]();
  res.ver_vuelve = els["#compilar-registro-ver"].hidden;
  res.panel_tras_fin = els["#compilar-registro"].hidden;
  res.reloj_tras_fin = intervalos.slice(-1)[0];
  // la siguiente de la cola arranca sola: registro nuevo y barra a cero
  prog("final", { mensaje: "Arranca la final" });
  res.sig_lineas = run(`COMP.registro.lineas.map(l => l.texto)`);
  res.sig_relleno = els["#compilar-relleno"].style.width;
  res.sig_tipo = run(`COMP.enCurso`);
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "cancelado" } });
  res.cancelada = run(`COMP.registroFinal`);
  // si el motor ya escribió «Terminado en …», no se añade otra igual al acabar bien
  prog("previa", { mensaje: "Terminado en 1 min 2 s · «Picos v3 (baja).mp4», 2 MB" });
  oyentes["tarea-fin"]({ payload: { tipo: "previa", ok: true, resultado: { salida: "/v/P/montaje/previas/Picos v3 (baja).mp4" } } });
  res.terminados_con_motor = run(`COMP.registroFinal`).split("\\n").filter(l => l.includes("Terminado en")).length;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""

ARNES_REGISTRO = ARNES_COMPILAR.split("(async () => {")[0] + CUERPO_REGISTRO


@unittest.skipUnless(NODE, "no hay node")
class TestRegistroYCola(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import json
        r = subprocess.run([NODE, "-e", ARNES_REGISTRO, "--", "app", "x", JS + "|" + JS_COMPILAR], capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.a = json.loads(r.stdout.strip().splitlines()[-1])

    def test_mensaje_es_una_linea_con_hora_y_cerrado_no_pinta(self):
        a = self.a
        self.assertEqual([l["texto"] for l in a["cerrado_lineas"]], ["Preparando el segmento 1"])
        self.assertRegex(a["cerrado_lineas"][0]["hora"], r"^\d\d:\d\d$")
        self.assertEqual(a["cerrado_pintadas"], 0)

    def test_abrir_se_recuerda_y_pinta(self):
        a = self.a
        self.assertEqual(a["recordado"], "1")
        self.assertFalse(a["abierto_hidden"])
        self.assertEqual(len(a["abierto_pintadas"]), 1)
        self.assertRegex(a["abierto_pintadas"][0], r"^\d\d:\d\d  Preparando el segmento 1$")
        self.assertTrue(a["texto_abierto"].startswith("▾ "))
        self.assertIn(1000, a["reloj"])

    def test_cabecera(self):
        a = self.a
        self.assertEqual(a["cab_completa"], "Transcurrido 4:12 · Quedan ~4 min · Memoria 3,4 de 9,5 GB")
        self.assertEqual(a["cab_poco_pct"], "Transcurrido 4:12 · Memoria 3,4 de 9,5 GB")
        self.assertEqual(a["cab_poco_tiempo"], "Transcurrido 0:10 · Memoria 3,4 de 9,5 GB")
        self.assertEqual(a["cab_menos_1"], "Transcurrido 0:30 · Quedan menos de 1 min · Memoria 3,4 GB")
        self.assertIn("Memoria 2,0 de 8,0 GB", a["cab_evento"])

    def test_pasos_como_lineas(self):
        self.assertEqual(self.a["lineas_pasos"][-1], "Uniendo")
        self.assertRegex(self.a["hora"], r"^\d\d:\d\d$")

    def test_tope_de_500_lineas(self):
        a = self.a
        self.assertEqual(a["tope"], 500)
        self.assertEqual(a["primera"], "m100")
        self.assertEqual(a["ultima"], "m599")

    def test_cola_pinta_filas_y_quitar_llama(self):
        a = self.a
        self.assertEqual(a["cola_filas"], 2)
        self.assertEqual(a["cola_hijos"], 3)          # título y dos filas
        self.assertEqual(a["quitar"], [{"id": "8"}])
        self.assertEqual(a["pregunta_quitar"], {"quitado": 0, "si": 1, "no": 1, "espera": 4000, "si_texto": "Sí"})
        self.assertEqual(a["sobrevive"], {"sigue": "8", "repintada": a["sobrevive"]["repintada"], "limpiado": False})   # repintar la cola no cierra la pregunta
        self.assertGreaterEqual(a["sobrevive"]["repintada"], 2)               # la fila se rehízo al menos por la línea y por `tarea-cola`
        self.assertEqual(a["fila_desaparece"], {"quitando": None, "limpiado": True})
        self.assertEqual(a["vuelve"]["quitado"], 0)                         # la × se rehace a los 4 s
        self.assertGreater(a["vuelve"]["cruces"], 0)
        self.assertEqual(a["no_quita"]["quitado"], 0)
        self.assertEqual(a["cola_nota"], "Cada una se compila tal como esté el montaje cuando le toque")

    def test_en_curso_el_boton_sigue_activo_y_el_dialogo_encola(self):
        a = self.a
        self.assertTrue(a["boton_activo"])
        self.assertEqual(a["dialogo_ok"], "Añadir a la cola")
        self.assertEqual(a["encola_invoca"], 1)

    def test_ver_registro_tras_el_fin(self):
        a = self.a
        self.assertTrue(a["ver_visible"])
        self.assertTrue(a["ver_oculto_antes"])
        self.assertTrue(a["ver_mostrado"])
        self.assertIn("m599", a["ver_texto"])
        self.assertIn("Terminado en", a["ver_texto"])
        self.assertTrue(a["ver_vuelve"])
        self.assertTrue(a["panel_tras_fin"])
        self.assertEqual(a["reloj_tras_fin"], "clear")

    def test_el_terminado_del_motor_no_se_repite(self):
        self.assertEqual(self.a["terminados_con_motor"], 1)

    def test_la_siguiente_de_la_cola_empieza_registro_nuevo(self):
        a = self.a
        self.assertEqual(a["sig_lineas"], ["Arranca la final"])
        self.assertEqual(a["sig_relleno"], "0%")
        self.assertEqual(a["sig_tipo"], "final")
        self.assertIn("Cancelada", a["cancelada"])


CUERPO_REGISTRO2 = r"""
els["#registro-cola"] = U(); els["#registro-cola"].replaceChildren = () => {};
const prog = (tipo, evento) => oyentes["tarea-progreso"]({ payload: { tipo, evento } });
(async () => {
  await pausa();
  const res = {};
  run(`st.proyecto = { titulo: "Picos" }`);
  await clics["#compilar-previa"](); await pausa();
  prog("previa", { paso: "segmento", i: 1, n: 2, id: "a" }); prog("previa", { mensaje: "uno" });
  // la cola pedida al cargar se pinta al abrir el panel
  await clics["#compilar-texto"](); await pausa();
  res.filas_al_cargar = creados.filter(e => e.className === "registro-fila-cola").length;
  res.cola_estado = run(`COMP.cola.map(c => c.id)`);
  res.reloj_abierto = intervalos.slice();
  // un compilar que falla con tarea en curso no toca su estado
  const antes = run(`JSON.stringify([COMP.enCurso, COMP.paso, COMP.registro.lineas.length, COMP.registro.inicio])`);
  respuestas = { compilar: () => { throw "la cola está llena (8 tareas)"; } };
  await clics["#compilar-previa"](); await pausa();
  res.estado_igual = antes === run(`JSON.stringify([COMP.enCurso, COMP.paso, COMP.registro.lineas.length, COMP.registro.inicio])`);
  res.error_encolando = els["#compilar-fin-texto"].textContent;
  res.sigue_en_curso = run(`COMP.enCurso`);
  // cerrar el panel limpia el reloj
  await clics["#compilar-texto"](); await pausa();
  res.reloj_cerrado = intervalos.slice();
  // fin de A, y fin de B sin avance previo: registros separados
  oyentes["tarea-fin"]({ payload: { tipo: "previa", ok: true, resultado: { salida: "/v/a.mp4" } } });
  const a = els["#compilar-registro-ver"].textContent;
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "no arranca" } });
  res.registro_a = a;
  res.registro_b = els["#compilar-registro-ver"].textContent;
  res.registro_a_final = run(`COMP.registroFinal`) === res.registro_b;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""

ARNES_REGISTRO2 = (ARNES_COMPILAR.split("(async () => {")[0]
                   .replace("let respuestas = {}", 'let respuestas = { cola_de_tareas: [{ id: "3", tipo: "previa", texto: "Previa" }, { id: "4", tipo: "final", texto: "Final" }] }')
                   + CUERPO_REGISTRO2)


@unittest.skipUnless(NODE, "no hay node")
class TestRegistroYColaRonda1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import json
        r = subprocess.run([NODE, "-e", ARNES_REGISTRO2, "--", "app", "x", JS + "|" + JS_COMPILAR], capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.a = json.loads(r.stdout.strip().splitlines()[-1])

    def test_cola_de_tareas_al_cargar_pinta_filas(self):
        self.assertEqual(self.a["cola_estado"], ["3", "4"])
        self.assertEqual(self.a["filas_al_cargar"], 2)

    def test_reloj_se_crea_abierto_y_se_limpia_al_cerrar(self):
        self.assertEqual(self.a["reloj_abierto"], [1000])
        self.assertEqual(self.a["reloj_cerrado"], [1000, "clear"])

    def test_compilar_fallido_con_tarea_en_curso_no_toca_su_estado(self):
        a = self.a
        self.assertTrue(a["estado_igual"])
        self.assertEqual(a["sigue_en_curso"], "previa")
        self.assertEqual(a["error_encolando"], "No se pudo exportar: la cola está llena (8 tareas)")

    def test_fin_sin_avance_previo_no_mezcla_registros(self):
        a = self.a
        self.assertIn("uno", a["registro_a"])
        self.assertIn("Terminado", a["registro_a"])
        self.assertNotIn("no arranca", a["registro_a"])
        self.assertIn("no arranca", a["registro_b"])
        self.assertNotIn("uno", a["registro_b"])
        self.assertEqual(len(a["registro_b"].splitlines()), 1)
        self.assertTrue(a["registro_a_final"])


ARNES_EXPORTAR = r"""
const fs = require("fs"), vm = require("vm");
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
class El {
  constructor() { this.checked = false; this.disabled = false; this.hidden = false; this.value = ""; this.textContent = ""; this.oyentes = {};
    this.abierto = false; this.opciones = []; this.classList = { toggle() {}, add() {}, remove() {} }; this.style = {}; }
  setAttribute(k, v) { this["attr_" + k] = v; } getAttribute(k) { return this["attr_" + k]; }
  addEventListener(t, f) { (this.oyentes[t] = this.oyentes[t] || []).push(f); }
  showModal() { this.abierto = true; } close() { this.abierto = false; }
  replaceChildren(...hijos) { this.opciones = hijos; } append(...hijos) { this.opciones.push(...hijos); }
}
const invocaciones = [], oyentes = {}, els = {}, almacen = {};
let tiempos = { "4k": null, "1080": null }, alDia = false, linea = null, finalRechazada = false;
async function fetch() { return { status: 200, json: async () => ({ segmentos: [] }) }; }
const document = U();
document.querySelector = sel => els[sel] || (els[sel] = U());
document.createElement = tag => { const e = new El(); e.tag = tag; return e; };
const IDS = ["#compilar-boton", "#compilar-previa", "#compilar-exportar", "#compilar-cancelar", "#compilar-carpeta", "#compilar-fin-cerrar",
  "#compilar-fin", "#compilar-fin-texto", "#compilar-fin-detalle", "#compilar-barra", "#compilar-texto", "#compilar-pista", "#compilar-relleno", "#compilar-registro", "#compilar-ver-registro", "#compilar-registro-ver", "#registro-cabecera", "#registro-lineas", "#registro-cola",
  "#exportar", "#exp-ok", "#exp-cancelar", "#exp-estimacion", "#exp-segmento", "#exp-tramo-texto",
  "#exp-perfil-4k", "#exp-perfil-1080", "#exp-perfil-sonido", "#exp-bits", "#exp-formato", "#exp-alcance-todo", "#exp-alcance-segmento", "#exp-alcance-tramo",
  ...["copia1080", "previa", "movil", "mlt", "capitulos", "subtitulos", "miniaturas"].map(x => "#exp-extra-" + x)];
for (const id of IDS) els[id] = new El();
const window = U();
window.addEventListener = () => {};
window.__MONTADOR_MEDIOS__ = undefined;
window.__TAURI__ = {
  core: { invoke: async (nombre, a) => {
    invocaciones.push({ nombre, a });
    if (nombre === "estado_app") return { tema: "oscuro", generacion: 1, proyecto: "/v/P/montaje", recientes: [] };
    if (nombre === "api") {
      if (a.op === "previa_al_dia") return { estado: 200, cuerpo: { al_dia: alDia, previa: null } };
      if (a.op === "tiempos_render") return { estado: 200, cuerpo: tiempos };
      if (a.op === "linea") return { estado: 200, cuerpo: linea };
      return { estado: 200, cuerpo: { segmentos: [], titulo: "Picos" } };
    }
    if (nombre === "claude_historial") return [];
    if (nombre === "compilar" && finalRechazada) throw "la versión final no se ha confirmado";
    return null;
  } },
  event: { listen: async (nombre, f) => { const antes = oyentes[nombre]; oyentes[nombre] = ev => { if (antes) antes(ev); return f(ev); }; return () => {}; } },
};
class HTMLElement { constructor(escribe) { this.escribe = escribe; } matches() { return this.escribe; } }
const ctx = vm.createContext({
  HTMLElement, document, window, location: { hash: "" }, fetch, URLSearchParams,
  localStorage: { getItem: k => (k in almacen ? almacen[k] : null), setItem: (k, v) => { almacen[k] = String(v); } },
  confirm: () => true,
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, performance, Date, Math, JSON, Promise, Map, Set, Array, Object,
  Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp, isFinite, parseFloat, parseInt, Boolean,
});
const fuentes = process.argv[process.argv.length - 1].split("|");
for (const f of fuentes) vm.runInContext(fs.readFileSync(f, "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const pausa = async () => { for (let k = 0; k < 20; k++) await esperar(); };
const llamadas = nombre => invocaciones.filter(i => i.nombre === nombre).map(i => i.a);
const clic = async id => { for (const f of els[id].oyentes.click || []) await f({}); await pausa(); };
const cambia = async (id, props) => { Object.assign(els[id], props); for (const f of els[id].oyentes.change || []) await f({ target: els[id] }); await pausa(); };
const abrir = async () => { await clic("#compilar-exportar"); };
const estado = () => {
  const x = {};
  for (const k of ["copia1080", "previa", "movil", "mlt", "capitulos", "subtitulos", "miniaturas"]) x[k] = { marcada: els["#exp-extra-" + k].checked, desactivada: els["#exp-extra-" + k].disabled };
  return { abierto: els["#exportar"].abierto, perfil4k: els["#exp-perfil-4k"].checked, perfil1080: els["#exp-perfil-1080"].checked,
    todo: els["#exp-alcance-todo"].checked, segmento: els["#exp-alcance-segmento"].checked, tramo: els["#exp-alcance-tramo"].checked,
    tramo_desactivado: els["#exp-alcance-tramo"].disabled, tramo_texto: els["#exp-tramo-texto"].textContent,
    select_desactivado: els["#exp-segmento"].disabled, titulos: els["#exp-segmento"].opciones.map(o => o.textContent),
    estimacion: els["#exp-estimacion"].textContent, extras: x };
};
const lineaDe = total => ({ titulo: "Picos", duracion_s: total, segmentos: [
  { id: "dia1", titulo: "Día 1", inicio_s: 0, duracion_s: 40, errores: [] }, { id: "dia2", titulo: "Día 2", inicio_s: 40, duracion_s: total - 40 },
  // no se pueden exportar: con errores (falta material) o sin duración (sin tramo de música)
  { id: "roto", titulo: "Roto", inicio_s: total, duracion_s: 10, errores: ["falta material: 3 s"] },
  { id: "vacio", titulo: "Vacío", inicio_s: total, duracion_s: 0, errores: [] }] });
const SALIDA = {};
(async () => {
  await pausa();
  run(`st.proyecto = { titulo: "Picos" }`);
  linea = lineaDe(100);
  const res = {};
  await abrir();
  res.defecto = estado();
  await clic("#exp-ok");
  res.invoca_defecto = llamadas("compilar").pop();
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "x" } });
  res.guardado_tras_exportar = almacen["estudio.exportar"] || null;

  // 1080: la copia se queda sin enviar (aunque siga marcada) y vuelve con 4K
  await abrir();
  await cambia("#exp-perfil-1080", { checked: true });
  res.en_1080 = estado();
  await clic("#exp-ok");
  res.invoca_1080 = llamadas("compilar").pop();
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "x" } });
  await abrir();
  res.recordado_1080 = estado();
  await cambia("#exp-perfil-4k", { checked: true });
  res.vuelve_4k = estado();
  await cambia("#exp-perfil-sonido", { checked: true });
  res.sonido = [estado().extras, run(`opcionesExportar()`), els["#exp-estimacion"].textContent];
  await cambia("#exp-perfil-4k", { checked: true });
  await clic("#exp-cancelar");
  res.cancelado_cerrado = estado().abierto;
  res.cancelado_invoca = llamadas("compilar").length;

  // un segmento: sin capítulos
  await abrir();
  await cambia("#exp-perfil-4k", { checked: true });
  await cambia("#exp-alcance-segmento", { checked: true });
  await cambia("#exp-segmento", { value: "dia2" });
  res.en_segmento = estado();
  await clic("#exp-ok");
  res.invoca_segmento = llamadas("compilar").pop();
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "x" } });

  // marcas: el tramo se habilita y envía desde/hasta
  run(`L.marcas = { a: 12.5, b: 40 }`);
  await abrir();
  await cambia("#exp-perfil-4k", { checked: true });
  res.con_marcas = estado();
  await cambia("#exp-alcance-tramo", { checked: true });
  res.estimacion_tramo = els["#exp-estimacion"].textContent;
  await clic("#exp-ok");
  res.invoca_tramo = llamadas("compilar").pop();
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "x" } });
  run(`L.marcas = { a: 10, b: 10.6 }`);
  await abrir();
  res.tramo_corto = els["#exp-alcance-tramo"].disabled;
  await clic("#exp-cancelar");
  run(`L.marcas = { a: null, b: null }`);

  // estimación con tiempos medidos
  tiempos = { "4k": 2.5, "1080": 0.8 };
  await abrir();
  await cambia("#exp-perfil-4k", { checked: true });
  res.est_4k = els["#exp-estimacion"].textContent;
  await cambia("#exp-perfil-1080", { checked: true });
  res.est_1080 = els["#exp-estimacion"].textContent;
  tiempos = { "4k": 2.5, "1080": 0.8, "1080-10": 2 };
  await clic("#exp-cancelar"); await abrir();
  const recordado = run(`localStorage.getItem(CLAVE_EXPORTAR)`);
  await cambia("#exp-perfil-1080", { checked: true });
  await cambia("#exp-bits", { value: "10" });
  res.diez = [els["#exp-estimacion"].textContent, run(`opcionesExportar().bits`), JSON.parse(run(`(guardarExportar(), localStorage.getItem(CLAVE_EXPORTAR))`)).bits];
  await cambia("#exp-formato", { value: "vertical" });
  res.formato = [run(`opcionesExportar().formato`), els["#exp-extra-mlt"].disabled, JSON.parse(run(`(guardarExportar(), localStorage.getItem(CLAVE_EXPORTAR))`)).formato];
  await cambia("#exp-perfil-sonido", { checked: true });
  res.formato.push(els["#exp-formato"].disabled, run(`"formato" in opcionesExportar()`));
  res.diez.push(els["#exp-bits"].disabled, run(`"bits" in opcionesExportar()`));
  run(`localStorage.setItem(CLAVE_EXPORTAR, ${JSON.stringify(recordado)})`);
  await clic("#exp-cancelar");
  res.pidio_tiempos = llamadas("api").filter(a => a.op === "tiempos_render").length;

  // fin con la lista de archivos y error de memoria tal cual
  await abrir();
  await clic("#exp-ok");
  oyentes["tarea-progreso"]({ payload: { tipo: "final", evento: { paso: "copia1080" } } });
  oyentes["tarea-progreso"]({ payload: { tipo: "final", evento: { hecho_s: 5, total_s: 10 } } });
  res.paso_copia = els["#compilar-texto"].textContent;
  oyentes["tarea-progreso"]({ payload: { tipo: "final", evento: { paso: "miniaturas" } } });
  res.paso_miniaturas = els["#compilar-texto"].textContent;
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: true, resultado: { rutas: {
    final: "/m/Picos/Picos v1.mp4", copia1080: "/m/Picos/Picos v1 (1080p).mp4", capitulos: "/m/Picos/Picos v1 – capítulos.txt",
    miniaturas: ["/m/Picos/Picos v1 – miniatura 1.jpg", "/m/Picos/Picos v1 – miniatura 2.jpg"] },
    avisos: ["YouTube pide al menos 3 capítulos y hay 2: no los mostrará"] } } });
  res.fin_texto = els["#compilar-fin-texto"].textContent;
  res.fin_detalle = els["#compilar-fin-detalle"].textContent;
  res.fin_carpeta = run(`COMP.carpeta`);
  await abrir();
  await clic("#exp-ok");
  oyentes["tarea-fin"]({ payload: { tipo: "final", ok: false, error: "La exportación se ha quedado sin memoria; prueba con 1080p o cierra otras aplicaciones" } });
  res.fin_memoria = els["#compilar-fin-texto"].textContent;

  // sin tiempos medidos y sin la Línea cargada: la frase genérica
  tiempos = { "4k": null, "1080": null };
  await abrir();
  res.est_generica = els["#exp-estimacion"].textContent;
  res.tramo_sin_marcas = els["#exp-alcance-tramo"].disabled;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _exportar(almacen_previo=None):
    import json
    r = subprocess.run([NODE, "-e", ARNES_EXPORTAR, "--", "x", "x", JS + "|" + JS_COMPILAR], capture_output=True, text=True,
                       timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestExportar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _exportar()

    def test_exportar_por_defecto_4k_con_copia_capitulos_miniaturas(self):
        d = self.r["defecto"]
        self.assertTrue(d["abierto"] and d["perfil4k"] and not d["perfil1080"])
        self.assertTrue(d["todo"] and not d["segmento"] and not d["tramo"])
        marcadas = [k for k, v in d["extras"].items() if v["marcada"]]
        self.assertEqual(sorted(marcadas), ["capitulos", "copia1080", "miniaturas"])
        self.assertFalse(any(v["desactivada"] for v in d["extras"].values()))
        self.assertEqual(d["titulos"], ["Día 1", "Día 2"], "sin los segmentos con errores ni de duración 0")

    def test_marcas_habilitan_tramo(self):
        self.assertTrue(self.r["defecto"]["tramo_desactivado"])
        c = self.r["con_marcas"]
        self.assertFalse(c["tramo_desactivado"])
        self.assertEqual(c["tramo_texto"], "Entre las marcas (0:12,5–0:40)")
        self.assertEqual(self.r["invoca_tramo"]["opciones"],
                         {"perfil": "4k", "alcance": "tramo", "desde": 12.5, "hasta": 40, "extras": ["copia1080", "miniaturas"]})
        self.assertTrue(self.r["tramo_sin_marcas"])
        self.assertTrue(self.r["tramo_corto"], "un tramo de menos de 1 s no se puede exportar")

    def test_copia_solo_con_4k(self):
        a = self.r["en_1080"]["extras"]["copia1080"]
        self.assertTrue(a["desactivada"])
        self.assertEqual(self.r["invoca_1080"]["opciones"]["perfil"], "1080")
        self.assertEqual(self.r["invoca_1080"]["opciones"]["extras"], ["capitulos", "miniaturas"])
        self.assertFalse(self.r["vuelve_4k"]["extras"]["copia1080"]["desactivada"])

    def test_solo_el_sonido(self):
        extras, opciones, estimacion = self.r["sonido"]
        self.assertEqual(sorted(k for k, v in extras.items() if not v["desactivada"]), ["capitulos", "subtitulos"])
        self.assertEqual((opciones["perfil"], opciones["extras"]), ("sonido", ["capitulos"]))
        self.assertIn("si ya has hecho la previa", estimacion)

    def test_capitulos_solo_con_todo(self):
        s = self.r["en_segmento"]
        self.assertTrue(s["extras"]["capitulos"]["desactivada"])
        self.assertFalse(s["select_desactivado"])
        self.assertEqual(self.r["invoca_segmento"]["opciones"],
                         {"perfil": "4k", "alcance": "segmento", "segmento": "dia2", "extras": ["copia1080", "miniaturas"]})
        self.assertTrue(self.r["defecto"]["select_desactivado"])

    def test_diez_bits(self):
        texto, bits, guardado, desactivado, con_sonido = self.r["diez"]
        self.assertIn("según el último", texto)
        self.assertEqual((bits, guardado, desactivado, con_sonido), (10, 10, True, False))

    def test_formato(self):
        self.assertEqual(self.r["formato"], ["vertical", True, "vertical", True, False])

    def test_opciones_recordadas(self):
        import json
        g = json.loads(self.r["guardado_tras_exportar"])
        self.assertEqual(g["perfil"], "4k")
        self.assertEqual(sorted(g["extras"]), ["capitulos", "copia1080", "miniaturas"])
        self.assertNotIn("alcance", g)
        # recordado el 1080: al reabrir sigue en 1080 y el alcance vuelve a «todo»
        r = self.r["recordado_1080"]
        self.assertTrue(r["perfil1080"] and r["todo"] and not r["tramo"])
        self.assertTrue(r["extras"]["copia1080"]["marcada"])       # la casilla recuerda lo marcado aunque esté desactivada

    def test_invoca_compilar_con_opciones(self):
        self.assertEqual(self.r["invoca_defecto"],
                         {"tipo": "final", "avisoPrevia": True,
                          "opciones": {"perfil": "4k", "alcance": "todo", "extras": ["copia1080", "capitulos", "miniaturas"]}})
        self.assertEqual(self.r["cancelado_invoca"], 2)          # Cancelar no invoca nada más
        self.assertFalse(self.r["cancelado_cerrado"])

    def test_estimacion_con_y_sin_tiempos(self):
        self.assertIn("1:40", self.r["est_4k"])
        self.assertIn("unos 4 min", self.r["est_4k"])            # 100 s × 2,5
        self.assertIn("unos 1 min", self.r["est_1080"])          # 100 s × 0,8 = 80 s
        self.assertIn("4K tarda unas 3-4 veces más que 1080p", self.r["est_generica"])
        self.assertIn("0:27,5", self.r["estimacion_tramo"])
        self.assertGreaterEqual(self.r["pidio_tiempos"], 1)

    def test_progreso_de_los_pasos_nuevos_y_fin(self):
        self.assertRegex(self.r["paso_copia"], r"^▸ Exportando: copia 1080p · \d+ %$")
        self.assertRegex(self.r["paso_miniaturas"], r"^▸ Exportando: miniaturas · \d+ %$")
        self.assertEqual(self.r["fin_texto"], "Exportación lista: Picos v1.mp4")
        self.assertEqual(self.r["fin_detalle"], "Archivos escritos:\n  Picos v1.mp4\n  Picos v1 (1080p).mp4\n  Picos v1 – capítulos.txt\n"
                                                "  Picos v1 – miniatura 1.jpg\n  Picos v1 – miniatura 2.jpg\n"
                                                "Aviso: YouTube pide al menos 3 capítulos y hay 2: no los mostrará")
        self.assertEqual(self.r["fin_carpeta"], "/m/Picos")
        self.assertEqual(self.r["fin_memoria"], "No se pudo exportar: La exportación se ha quedado sin memoria; "
                                                "prueba con 1080p o cierra otras aplicaciones")




# --- las fotos en la línea de tiempo (Tarea 11) ---------------------------------------------------------------------

_PRELUDIO_FOTOS = (ARNES_EDICION.split("(async () => {")[0]
    .replace("document.createElement = () => new El();", """const etiquetas = [], lienzos = [], dibujos = { drawImage: 0, giros: [] }, imagenes = [];
document.createElement = tag => {
  const e = new El(); e.tag = tag; etiquetas.push(tag);
  e.getBoundingClientRect = () => ({ width: 180, height: 120 });
  if (tag === "canvas") e.getContext = () => ({ save() {}, restore() {}, translate() {}, rotate(a) { dibujos.giros.push(a); },
                                                drawImage() { dibujos.drawImage++; } });
  return e;
};
class Image { set src(v) { this._src = v; this.naturalWidth = 1600; this.naturalHeight = 1200; imagenes.push(v);
  Promise.resolve().then(() => this.onload && this.onload()); } get src() { return this._src; } }""")
    .replace("for (const id of [", 'els["#tl-lienzo"] = new El(); els["#tl-scroll"] = U();\nfor (const id of [')
    .replace("  requestAnimationFrame: f =>", "  Image, requestAnimationFrame: f =>"))

ARNES_FOTOS = _PRELUDIO_FOTOS + r"""
const ARCH = ["a.jpg", "b.jpg", "c.jpg", "d.jpg"];
const lineaF = () => {
  const d = linea(["A", "B", "C"]);
  d.duracion_s = 24;
  d.segmentos.pop();
  d.segmentos.push({ id: "f1", tipo: "fotos", titulo: "Fotos", inicio_s: 12, duracion_s: 12, apertura_s: 0, musica: null, tomas: [], errores: [],
    fotos: ARCH.map((a, k) => ({ archivo: a, id: "i" + k, t_segmento_s: k * 3, dur_s: 3, giro: k === 1 ? 90 : 0, final: k === 3, descripcion: "", hoja: null, celda: null })) });
  return d;
};
const cargarF = async () => { datosLinea = lineaF(); await run(`cargarLinea(null, st.seqNav)`); await pausa(); };
const menu = async (clave, x, y = 10) => {
  let prevenido = false;
  const ev = evt(x, { clientY: y, target: { closest: s => (s === ".tl-clip" ? clip(clave) : null) }, preventDefault() { prevenido = true; } });
  for (const f of escuchas.contextmenu) f(ev);
  return prevenido;
};
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const res = {};
  run(`buscarLinea = () => {}; pintarListaSegmentos = () => {}; pintarFichas = () => {};`);
  run(`st.pestana = "linea"; st.proyecto = { titulo: "P" };`);
  els["#tl-scroll"].clientWidth = 602;
  const bloques = () => els["#tl-lienzo"].children[2].children;      // regla, segmentos, vídeo

  // --- «Ajustar» por defecto: todo cabe ---
  res.ajustado_inicial = run(`L.ajustado`);
  await cargarF();
  res.fit = run(`({ pps: L.pps, ultimo: x_(L.items[L.items.length - 1].fin), ajustado: L.ajustado })`);

  // --- miniaturas y banda propia ---
  for (let i = 0; i < 3; i++) { fotograma(); await pausa(); }
  res.video_tags = etiquetas.filter(t => t === "video").length;
  res.imagenes = [...imagenes];
  res.dibujadas = dibujos.drawImage;
  res.giros = dibujos.giros.map(g => Math.round(g * 1000) / 1000);
  const fb = bloques().filter(b => b.className.startsWith("tl-clip foto"));
  const vb = bloques().filter(b => b.className.startsWith("tl-clip") && !b.className.includes("foto"));
  res.fotos_bloques = fb.length;
  res.banda_foto = fb.every(b => b.children.some(c => c.className === "tl-banda-foto"));
  res.banda_video = vb.some(b => b.children.some(c => c.className === "tl-banda-foto"));
  res.lienzo_foto = fb.every(b => b.children.some(c => c.tag === "canvas"));
  // repintar la pista sin que cambien aprovecha los dibujos; con otro giro se vuelve a dibujar solo esa
  const lienzosF = () => run(`MINIS_FOTO.map(m => m.cv)`);
  const antesF = lienzosF(); dibujos.drawImage = 0;
  run(`pintarPista()`); fotograma(); await pausa();
  res.repintada = [dibujos.drawImage, lienzosF().every((c, k) => c === antesF[k]), run(`MINIS_FOTO.every(m => m.cv.parentNode === undefined || !!m.cv.parentNode)`)];
  run(`L.items.find(x => x.tipo === "foto").foto.giro = 180; pintarPista()`); fotograma(); await pausa();
  res.girada = dibujos.drawImage;
  run(`L.items.find(x => x.tipo === "foto").foto.giro = 0; pintarPista()`); fotograma(); await pausa();
  // a zoom grande, las que quedan fuera de la vista no se cargan ni se pintan
  imagenes.length = 0; dibujos.drawImage = 0; run(`IMGS_FOTO.clear()`);
  els["#tl-scroll"].clientWidth = 300;
  run(`fijarZoom(60)`);
  for (let i = 0; i < 3; i++) { fotograma(); await pausa(); }
  res.fuera_imagenes = imagenes.length; res.fuera_dibujos = dibujos.drawImage;
  els["#tl-scroll"].scrollLeft = 12 * 60 - 100; for (const f of escuchas.scroll || []) f({});
  for (let i = 0; i < 3; i++) { fotograma(); await pausa(); }
  res.visibles_imagenes = imagenes.length;
  els["#tl-scroll"].scrollLeft = 0; els["#tl-scroll"].clientWidth = 602;

  // --- arrastrar ---
  run(`L.ajustado = false; L.pps = 10`);
  const caso = async (clave, de, a, extra) => {
    await cargarF(); fetches.length = 0;
    if (extra) extra();
    abajo(clave, X(de)); mover(X(a)); fotograma(); await soltar(X(a));
    return editar();
  };
  res.arrastre_medio = await caso("f1#0", 13, 20.9);        // a entre c y d
  res.arrastre_final = await caso("f1#0", 13, 23.9);
  res.arrastre_inicio = await caso("f1#2", 21, 12.1);
  res.arrastre_cierre = await caso("f1#3", 23, 13);
  res.arrastre_cierre_estado = { texto: els["#lin-estado"].textContent, error: els["#lin-estado"].cl.has("error") };
  els["#lin-estado"].textContent = "";
  res.huecos_tras_cierre = (await cargarF(), abajo("f1#0", X(13)), mover(X(14)), fotograma(), run(`EDL.gesto.huecos.huecos.map(h => h.x / L.pps)`));
  run(`edicionCancelar()`);
  res.arrastre_mismo = await caso("f1#1", 16, 15.5);
  res.arrastre_fuera = await caso("f1#1", 16, 5);
  res.arrastre_sel = sel();
  res.arrastre_varios = await caso("f1#0", 13, 23.9, () => run(`seleccionar("f1#0"); seleccionar("f1#2", { aditivo: true })`));
  res.arrastre_varios_sel = sel();
  res.fantasma = run(`EDL.gesto`) === null;

  // --- menú ---
  await cargarF(); run(`limpiarSeleccion()`); fetches.length = 0;
  res.menu_video = await menu("d1#0", X(1));
  res.menu_video_abierto = run(`MENU_FOTO.el !== null`);
  res.menu_foto = await menu("f1#2", X(21));
  res.menu_textos = run(`MENU_FOTO.entradas.map(e => e.texto)`);
  res.menu_sel = sel();
  res.menu_pos = [];
  for (const [x, y] of [[X(0), 20], [1990, 690], [1990, 20], [100, 690]]) {
    window.innerWidth = 2000; window.innerHeight = 700;
    await menu("f1#2", x, y); const m = run(`MENU_FOTO.el`); res.menu_pos.push([m.style.left, m.style.top]);
  }
  window.innerWidth = 2000; window.innerHeight = 700;
  res.menu_scroll = (() => { for (const f of escuchas.scroll || []) f({}); return run(`MENU_FOTO.el === null`); })();
  await menu("f1#2", X(21));
  res.menu_botones = run(`MENU_FOTO.el.children.length`);
  res.menu_acciones = [];
  for (let i = 0; i < 4; i++) {
    await menu("f1#2", X(21)); fetches.length = 0;
    await run(`elegirMenuFoto(${i})`); await pausa();
    res.menu_acciones.push(editar()[0]);
  }
  res.menu_cerrado = run(`MENU_FOTO.el === null`);
  await menu("f1#2", X(21));
  for (const f of teclas) f({ key: "Escape", ctrlKey: false, metaKey: false, altKey: false, target: null, preventDefault() {}, stopPropagation() {} });
  res.menu_escape = run(`MENU_FOTO.el === null`);

  // --- contexto de Claude ---
  run(`limpiarSeleccion(); seleccionar("f1#1")`);
  res.contexto = run(`contextoSeleccion().fragmentos`);
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _fotos():
    import json
    r = subprocess.run([NODE, "-e", ARNES_FOTOS, "--", JS + "|" + JS_EDICION], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestFotosEnLinea(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _fotos()

    def test_ajustar_por_defecto_cabe_todo(self):
        r = self.r
        self.assertTrue(r["ajustado_inicial"])
        self.assertTrue(r["fit"]["ajustado"])
        self.assertLessEqual(r["fit"]["ultimo"], 602)

    def test_foto_miniatura_de_vista(self):
        r = self.r
        self.assertEqual(r["video_tags"], 0)
        self.assertTrue(r["lienzo_foto"])
        self.assertEqual(sorted(r["imagenes"]), [f"/vistas/mini/i{k}.jpg" for k in range(4)])   # miniaturas, una por foto
        self.assertEqual(r["dibujadas"], 4)
        self.assertEqual(r["repintada"], [0, True, True])
        self.assertEqual(r["girada"], 1)
        self.assertIn(1.571, r["giros"])                                                    # la girada 90° se rota
        self.assertEqual((r["fuera_imagenes"], r["fuera_dibujos"]), (0, 0))                 # fuera de la vista, ni se carga
        self.assertEqual(r["visibles_imagenes"], 3)                                         # solo las que entran al desplazarse (la 4.ª no)

    def test_banda_fotos_distinta(self):
        r = self.r
        self.assertEqual(r["fotos_bloques"], 4)
        self.assertTrue(r["banda_foto"])
        self.assertFalse(r["banda_video"])

    def test_arrastrar_foto_llama_fotos_orden(self):
        r = self.r
        def cuerpo(archivos): return [{"accion": "fotos_orden", "sid": "f1", "archivos": archivos}]
        self.assertEqual(r["arrastre_medio"], cuerpo(["b.jpg", "c.jpg", "a.jpg", "d.jpg"]))
        self.assertEqual(r["arrastre_final"], cuerpo(["b.jpg", "c.jpg", "a.jpg", "d.jpg"]))    # no hay hueco tras la del cierre
        self.assertEqual(r["arrastre_inicio"], cuerpo(["c.jpg", "a.jpg", "b.jpg", "d.jpg"]))
        self.assertEqual(r["arrastre_varios"], cuerpo(["b.jpg", "a.jpg", "c.jpg", "d.jpg"]))
        self.assertEqual(r["huecos_tras_cierre"], [12, 15, 18, 21])
        self.assertEqual(r["arrastre_mismo"], [])
        self.assertEqual(r["arrastre_fuera"], [])
        self.assertTrue(r["fantasma"])

    def test_arrastrar_la_foto_del_cierre_avisa_sin_llamar(self):
        r = self.r
        self.assertEqual(r["arrastre_cierre"], [])
        self.assertEqual(r["arrastre_cierre_estado"], {
            "texto": "La foto del cierre va siempre la última; cambia cuál es con «Foto del cierre».", "error": True})

    def test_menu_foto_queda_dentro_de_la_ventana(self):
        r = self.r
        for izq, arr in r["menu_pos"]:
            self.assertLessEqual(float(izq[:-2]) + 180, 2000)
            self.assertLessEqual(float(arr[:-2]) + 120, 700)
        self.assertEqual(r["menu_pos"][0], [f"{100}px", "20px"])
        self.assertEqual(r["menu_pos"][1], ["1816px", "576px"])
        self.assertTrue(r["menu_scroll"])

    def test_menu_foto_girar_quitar_final(self):
        r = self.r
        self.assertFalse(r["menu_video"])
        self.assertFalse(r["menu_video_abierto"])
        self.assertTrue(r["menu_foto"])
        self.assertEqual(r["menu_textos"], ["Quitar del montaje", "Girar a la izquierda", "Girar a la derecha", "Foto del cierre"])
        self.assertEqual(r["menu_botones"], 4)
        self.assertEqual(r["menu_sel"], ["f1#2"])
        ref = ["f1/c.jpg"]
        self.assertEqual(r["menu_acciones"], [
            {"accion": "foto_estado", "refs": ref, "elegida": False},
            {"accion": "foto_giro", "refs": ref, "grados": -90},
            {"accion": "foto_giro", "refs": ref, "grados": 90},
            {"accion": "foto_final", "refs": ref}])
        self.assertTrue(r["menu_cerrado"])
        self.assertTrue(r["menu_escape"])

    def test_seleccion_foto_en_contexto_claude(self):
        f = self.r["contexto"]
        self.assertEqual(len(f), 1)
        self.assertEqual((f[0]["ref"], f[0]["tipo"], f[0]["archivo"], f[0]["sid"]), ("f1/b.jpg", "foto", "b.jpg", "f1"))


# --- el inspector -------------------------------------------------------------------------------------------------

JS_INSPECTOR = os.path.join(RAIZ, "montador", "estudio_web", "inspector.js")

ARNES_INSPECTOR = r"""
const fs = require("fs"), vm = require("vm");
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
const creados = [];
class El {
  constructor(tag) {
    this.tag = tag; this.children = []; this.dataset = {}; this.oy = {}; this.hidden = false; this._t = ""; this.className = ""; this.disabled = false;
    this.value = ""; this.checked = false; this.quitado = false;
    const cl = new Set(); this.cl = cl;
    this.classList = { add: c => cl.add(c), remove: c => cl.delete(c), contains: c => cl.has(c),
                       toggle: (c, f) => { if (f === undefined ? !cl.has(c) : f) cl.add(c); else cl.delete(c); } };
    this.props = {}; this.style = { setProperty: (k, v) => { this.props[k] = v; }, removeProperty: k => { delete this.props[k]; } };
    creados.push(tag);
  }
  set textContent(v) { this._t = String(v); this.children = []; }
  get textContent() { return this._t + this.children.map(c => c.textContent).join(""); }
  append(...c) { this.children.push(...c); }
  addEventListener(t, f) { this.oy[t] = f; }
  setAttribute() {}
  contains() { return false; }
  remove() { this.quitado = true; }
  scrollIntoView() { this.visto = true; }
}
const almacen = {};
const fetches = [], escuchas = {}, teclas = [], rafs = [], timers = [];
let respEditar = { status: 200, d: { lote: "L1", cambios: [] } }, datosLinea = null, retener = null, idTimer = 0;
async function fetch(ruta, op) {
  fetches.push({ ruta, body: op && op.body ? JSON.parse(op.body) : null });
  if (ruta.includes("/api/editar")) { if (retener) await retener; return { status: respEditar.status, json: async () => respEditar.d }; }
  if (ruta.includes("/api/linea")) return { status: 200, json: async () => datosLinea };
  return { status: 200, json: async () => ({ lote: "L0", ficheros: [] }) };
}
const els = {};
const document = U();
document.querySelector = sel => els[sel] || (els[sel] = U());
document.querySelectorAll = () => [];
document.createElement = tag => new El(tag);
document.addEventListener = (tipo, f) => { if (tipo === "keydown") teclas.push(f); };
for (const id of ["#lin-estado", "#lin-deshacer", ".tl-p-video", "#inspector", "#lin-tiempo .d", "#lin-tiempo .f", "#lin-tiempo .t"]) els[id] = new El("div");
els["#tl-scroll"] = U();
els["#tl-scroll"].addEventListener = (tipo, f) => { (escuchas[tipo] = escuchas[tipo] || []).push(f); };
els["#tl-scroll"].getBoundingClientRect = () => ({ left: 100, top: 0 });
els["#tl-scroll"].scrollLeft = 0;
const window = U();
window.addEventListener = () => {};
window.__MONTADOR_MEDIOS__ = undefined;
window.__TAURI__ = undefined;
class HTMLElement { constructor(escribe) { this.escribe = escribe; } matches() { return this.escribe; } }
const ctx = vm.createContext({
  HTMLElement, document, window, localStorage: { getItem: k => (k in almacen ? almacen[k] : null), setItem: (k, v) => { almacen[k] = String(v); } }, location: { hash: "" }, fetch, URLSearchParams,
  confirm: () => true, console, performance, Date, Math, JSON, Promise,
  setTimeout: (f, ms) => { timers.push({ f, ms, id: ++idTimer }); return idTimer; },
  clearTimeout: id => { const i = timers.findIndex(t => t.id === id); if (i >= 0) timers.splice(i, 1); },
  Map, Set, Array, Object, Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp,
  requestAnimationFrame: f => { rafs.push(f); return rafs.length; }, cancelAnimationFrame: () => {},
});
for (const f of process.argv[process.argv.length - 1].split("|")) vm.runInContext(fs.readFileSync(f, "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const pausa = async () => { for (let k = 0; k < 30; k++) await esperar(); };
const disparar = async () => { const hoy = timers.splice(0); for (const t of hoy) t.f(); await pausa(); };

const toma = (archivo, t, compases, extra = {}) => ({ archivo, entrada_s: 20, salida_s: 20 + compases * 2, trozo_entrada_s: 20, t_segmento_s: t,
  compases, duracion_clip_s: 60, trozo_salida_s: 30, voz: true, ancla: null, volumen_db: 0, duck_db: -14, fundido_entrada_s: 0,
  fundido_salida_s: 0, hoja: "hojas/" + archivo + ".jpg", descripcion: "Descripción de " + archivo, ...extra });
const foto = (archivo, t, extra = {}) => ({ archivo, id: "i" + archivo[0], t_segmento_s: t, dur_s: 4, giro: 0, final: false, descripcion: "foto " + archivo, ...extra });
const linea = (extraA = {}) => {
  let t = 0;
  const T = [toma("A.mp4", 0, 2, extraA), toma("B.mp4", 4, 1), toma("C.mp4", 6, 3)];
  const mus = n => ({ cancion: "x", duracion_s: n * 2, compases: Array.from({ length: n + 1 }, (_, i) => i * 2) });
  return { titulo: "P", duracion_s: 20, segmentos: [
    { id: "d1", tipo: "clips", titulo: "Día 1", inicio_s: 0, duracion_s: 12, apertura_s: 0, musica: mus(6), tomas: T, fotos: [], errores: [] },
    { id: "f1", tipo: "fotos", titulo: "Fotos", inicio_s: 12, duracion_s: 8, apertura_s: 0, musica: mus(4), compases_por_foto: 2, tomas: [],
      fotos: [foto("a.jpg", 0, { giro: 90 }), foto("b.jpg", 4, { final: true })], errores: [] }] };
};
const cargar = async (extraA) => { datosLinea = linea(extraA); await run(`cargarLinea(null, st.seqNav)`); await pausa(); };
const editar = () => fetches.filter(f => f.ruta.includes("/api/editar")).map(f => f.body);
const hallar = (el, pred, acc = []) => { if (pred(el)) acc.push(el); for (const c of el.children) hallar(c, pred, acc); return acc; };
const insp = () => els["#inspector"];
const fila = etq => hallar(insp(), e => e.className === "ins-fila" && e.children[0].textContent === etq)[0];
const secciones = () => hallar(insp(), e => e.tag === "details");
const tituloSec = d => d.children[0].textContent;
const etiquetas = () => hallar(insp(), e => e.className === "ins-fila").map(e => e.children[0].textContent);
const boton = txt => hallar(insp(), e => e.tag === "button" && e.textContent === txt)[0];
const rango = etq => fila(etq).children.find(c => c.tag === "input");
const textoFila = etq => fila(etq).children.slice(1).map(c => c.textContent).join("");
const tecla = (el, key) => { let parado = false; el.oy.keydown({ key, preventDefault() {}, stopPropagation() { parado = true; } }); return parado; };
const A = "d1/A.mp4@20.0", B = "d1/B.mp4@20.0", C = "d1/C.mp4@20.0";
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const res = {};
  run(`globalThis.__pls = pintarListaSegmentos; globalThis.__llevados = []; buscarLinea = t => globalThis.__llevados.push(t);
    pintarPista = () => {}; pintarListaSegmentos = () => {}; pintarFichas = () => {};`);
  run(`st.pestana = "linea"; st.proyecto = { titulo: "P" }; L.pps = 10;`);
  await cargar();
  const sel = (...cl) => { run(`limpiarSeleccion()`); cl.forEach((c, i) => run(`seleccionar(${JSON.stringify(c)}, { aditivo: ${i > 0} })`)); };

  // --- sin selección ---
  res.ayuda = insp().textContent;

  // --- un clip ---
  creados.length = 0;
  sel("d1#0");
  res.etiquetas = etiquetas();
  res.archivo = hallar(insp(), e => e.className === "ins-archivo")[0].textContent;
  res.archivo_title = hallar(insp(), e => e.className === "ins-archivo")[0].title;
  res.descripcion = hallar(insp(), e => e.className === "ins-desc")[0].textContent;
  res.entrada = rango && fila("Entrada").children[1].value; res.salida = fila("Salida").children[1].value;
  res.duracion = textoFila("Duración"); res.en_montaje = textoFila("En el montaje");
  const img = hallar(insp(), e => e.tag === "img")[0];
  res.mini = { src: img.src, w: img.style.width, h: img.style.height, left: img.style.left, top: img.style.top, imgs: hallar(insp(), e => e.tag === "img").length };
  res.creados_video = creados.filter(t => t === "video").length;
  res.pinturas_sel = run(`INS.pinturas`);

  // Intro aplica, Esc restaura
  fetches.length = 0;
  const ent = fila("Entrada").children[1];
  ent.value = "22,5";
  res.esc_para = tecla(ent, "Escape"); res.esc_valor = ent.value; res.esc_llamadas = editar().length;
  ent.value = "22,5";
  datosLinea = linea({ trozo_entrada_s: 22.5 });
  respEditar = { status: 200, d: { lote: "L1", cambios: [{ ref_antes: A, ref: "d1/A.mp4@22.5" }] } };
  tecla(ent, "Enter"); await pausa();
  res.intro = editar(); res.intro_sel = run(`[...L.seleccion]`);
  ent.oy.change(); await pausa();
  res.intro_unica = editar().length;
  await cargar(); sel("d1#0"); fetches.length = 0;
  const sal = fila("Salida").children[1];
  sal.value = "basura"; sal.oy.change(); res.basura_valor = sal.value; res.basura_llamadas = editar().length;
  respEditar = { status: 200, d: { lote: "L1", cambios: [] } };

  // sonido
  fetches.length = 0;
  const cas = fila("Con voz").children.find(c => c.tag === "label").children[0];
  cas.checked = true; cas.oy.change(); await pausa();
  res.voz = editar();

  // estado, ancla, comentario
  fetches.length = 0;
  sel("d1#0");
  const selE = fila("Estado").children[1]; selE.value = "descartado"; selE.oy.change(); await pausa();
  sel("d1#0");
  const selA = fila("Ancla").children[1]; selA.value = "estribillo"; selA.oy.change(); await pausa();
  sel("d1#0");
  const selA2 = fila("Ancla").children[1]; selA2.value = "ninguna"; selA2.oy.change(); await pausa();
  sel("d1#0");
  const com = fila("Nota").children[1]; com.value = "ojo"; com.oy.change(); await pausa();
  res.otros = editar();

  // posición
  await cargar({ tras: { archivo: "B.mp4", entrada_s: 20 } }); sel("d1#0");
  res.posicion = fila("Posición").children[1].textContent;
  res.volver_activo = !boton("Volver a su hora").disabled;
  fetches.length = 0; boton("Volver a su hora").oy.click(); await pausa();
  res.volver = editar();
  await cargar(); sel("d1#1");
  res.posicion_hora = fila("Posición").children[1].textContent; res.volver_desactivado = boton("Volver a su hora").disabled;

  // --- volumen: llama a editar y aplica a la toma ---
  await cargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  const vol = rango("Volumen");
  vol.value = "-12"; vol.oy.input();
  res.vol_etq = textoFila("Volumen");
  res.vol_toma = run(`L.items[0].toma.volumen_db`);
  res.vol_antes_de_plazo = editar().length;
  res.vol_gain = run(`volumenToma(L.items[0].toma, 22)`);
  res.vol_gain_silencio = (run(`L.items[0].toma.volumen_db = -30`), run(`volumenToma(L.items[0].toma, 22)`));
  run(`L.items[0].toma.volumen_db = -12`);
  res.vol_timers = timers.map(t => t.ms);
  await disparar();
  res.vol_editar = editar();
  // el reproductor aplica el volumen de la toma al video (no solo al cargar)
  res.fuente_volume = run(`pintarLinea.toString().includes("volumenToma(x.toma, desde)")`);
  const vol2 = rango("Volumen");
  res.silencio_etq = (vol2.value = "-30", vol2.oy.input(), textoFila("Volumen"));
  timers.length = 0;

  // --- 400 ms: muchos movimientos, un solo plazo; una sola petición en vuelo ---
  await cargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  const v2 = rango("Volumen");
  for (let k = 1; k <= 20; k++) { v2.value = String(-k); v2.oy.input(); }
  res.p400_timers = timers.map(t => t.ms); res.p400_llamadas = editar().length;
  retener = new Promise(r => { globalThis.soltar = r; });
  await disparar();                       // sale la primera (la última: -20), queda retenida
  res.p400_vuelo = editar().map(b => b.db);
  v2.value = "-25"; v2.oy.input();
  await disparar();                       // vence el plazo del nuevo, pero hay una en vuelo
  res.p400_en_vuelo = editar().map(b => b.db);
  globalThis.soltar(); retener = null; await pausa(); await pausa();
  res.p400_despues = editar().map(b => b.db);

  // --- música bajo el clip y fundidos ---
  await cargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  res.duck_valor = fila("Música bajo el clip").children[1].value;
  res.duck_opciones = fila("Música bajo el clip").children[1].children.map(o => [o.value, o.textContent]);
  const d = fila("Música bajo el clip").children[1]; d.value = "-20"; d.oy.change(); await pausa();
  res.duck_editar = editar();
  res.duck_toma = run(`L.items[0].toma.duck_db`);
  res.duck_ganancia = run(`[duckToma({ duck_db: -20 }), duckToma({}), duckToma({ duck_db: 0 })]`);
  await cargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  res.fund_auto = [textoFila("Fundido al entrar"), textoFila("Fundido al salir")];
  const fe = rango("Fundido al entrar"); fe.value = "0.5"; fe.oy.input();
  const fs_ = rango("Fundido al salir"); fs_.value = "1"; fs_.oy.input();
  res.fund_etq = [textoFila("Fundido al entrar"), textoFila("Fundido al salir")];
  await disparar();
  res.fund_editar = editar();
  // rampas: entrada 0,5 s desde el inicio de la toma (entrada_s 20), salida 1 s hasta su final (24)
  res.rampas = run(`(() => { const t = { entrada_s: 20, salida_s: 24, volumen_db: -6, fundido_entrada_s: 0.5, fundido_salida_s: 1 };
    const g = Math.pow(10, -6 / 20); return [volumenToma(t, 20) , volumenToma(t, 20.25) / g, volumenToma(t, 22) / g, volumenToma(t, 23.5) / g, volumenToma(t, 24)]; })()`);

  // --- varios: el volumen y la música se aplican a todos ---
  await cargar(); sel("d1#0", "d1#2"); fetches.length = 0; timers.length = 0;
  res.varios_titulo = hallar(insp(), e => e.className === "ins-cuenta")[0].textContent;
  res.varios_etiquetas = etiquetas();
  const vv = rango("Volumen"); vv.value = "-9"; vv.oy.input(); await disparar();
  res.varios_volumen = editar();
  fetches.length = 0;
  const dv = fila("Música bajo el clip").children[1]; dv.value = "0"; dv.oy.change(); await pausa();
  res.varios_duck = editar();
  sel("d1#0", "d1#2"); fetches.length = 0;
  boton("Sin voz").oy.click(); await pausa(); sel("d1#0", "d1#2");
  boton("Descartados").oy.click(); await pausa(); sel("d1#0", "d1#2");
  boton("Volver a su hora").oy.click(); await pausa();
  res.varios_comunes = editar();

  // --- un clip que no suena: solo «Con sonido» y la nota; no hay deslizadores ni música bajo el clip ---
  await cargar({ voz: false }); sel("d1#0");
  res.sinsonido = { etq: etiquetas(), rangos: hallar(insp(), e => e.tag === "input" && e.type === "range").length,
                    nota: hallar(insp(), e => e.className === "ins-ayuda").map(e => e.textContent),
                    selects: hallar(insp(), e => e.tag === "select").length };
  await cargar({ voz: false, ancla: "apertura" }); sel("d1#0");
  res.apertura_suena = [etiquetas().includes("Volumen"), etiquetas().includes("Fundido al entrar")];
  await cargar(); sel("d1#0");
  res.con_sonido = [etiquetas().includes("Volumen"), etiquetas().includes("Fundido al salir"), etiquetas().includes("Música bajo el clip"),
                    hallar(insp(), e => e.className === "ins-ayuda").length];

  // --- secciones plegables: se recuerdan al cambiar de clip y al recargar ---
  await cargar(); sel("d1#0");
  res.sec_titulos = secciones().map(tituloSec);
  res.sec_abiertas = secciones().map(d => d.open);
  const dsonido = secciones().find(d => tituloSec(d) === "Sonido");
  dsonido.open = false; dsonido.oy.toggle();
  res.sec_guardado = JSON.parse(almacen["estudio.ins.secciones"]);
  sel("d1#1");
  res.sec_otro_clip = secciones().map(d => [tituloSec(d), d.open]);
  sel("f1#0");
  res.sec_foto = secciones().map(d => [tituloSec(d), d.open]);
  secciones().find(d => tituloSec(d) === "Foto").oy.toggle();       // sin cambiar: no escribe de más
  res.sec_guardado_foto = JSON.parse(almacen["estudio.ins.secciones"]);
  run(`pintarInspector()`);                                         // «recargar»: se lee de lo guardado
  res.sec_recarga = secciones().map(d => [tituloSec(d), d.open]);
  const dsonido2 = (sel("d1#0"), secciones().find(d => tituloSec(d) === "Sonido"));
  dsonido2.open = true; dsonido2.oy.toggle();
  res.sec_reabierta = JSON.parse(almacen["estudio.ins.secciones"]);
  almacen["estudio.ins.secciones"] = "{roto";
  res.sec_roto = (sel("d1#0"), secciones().map(d => d.open));

  // --- la lista de segmentos: una línea por segmento y un clic lleva el cabezal ---
  els["#lin-segs"] = new El("ul");
  run(`__pls()`);
  const lis = els["#lin-segs"].children;
  res.segs_filas = lis.map(li => li.children[0].children.map(c => c.textContent));
  res.segs_titulos = lis.map(li => li.children[0].title);
  run(`globalThis.__llevados.length = 0`);
  lis[1].children[0].oy.click();
  res.segs_clic = run(`globalThis.__llevados`);
  res.segs_dentro = lis.length;

  // --- el duck de varios clips vuelve a lo que había si el motor lo rechaza ---
  await cargar(); sel("d1#0", "d1#2"); fetches.length = 0;
  respEditar = { status: 400, d: { errores: ["no se pudo"] } };
  const dr = fila("Música bajo el clip").children[1]; dr.value = "-20"; dr.oy.change();
  res.duck_rech_local = run(`L.items.filter(x => x.tipo !== "foto" && x.toma.archivo !== "B.mp4").map(x => x.toma.duck_db)`);
  await pausa();
  res.duck_rech_despues = run(`L.items.filter(x => x.tipo !== "foto" && x.toma.archivo !== "B.mp4").map(x => x.toma.duck_db)`);
  res.duck_rech_select = fila("Música bajo el clip").children[1].value;
  respEditar = { status: 200, d: { lote: "L1", cambios: [] } };

  // --- fotos ---
  await cargar(); sel("f1#0"); fetches.length = 0;
  res.foto_etiquetas = etiquetas();
  const fi = hallar(insp(), e => e.tag === "img")[0];
  res.foto_img = [fi.src, fi.style.transform];
  res.foto_botones = hallar(insp(), e => e.tag === "button").map(b => [b.textContent, b.disabled]);
  for (const t of ["Quitar del montaje", "Girar a la izquierda", "Girar a la derecha", "Foto del cierre"]) { sel("f1#0"); boton(t).oy.click(); await pausa(); }
  const cpf = fila("Compases por foto").children[1];
  res.cpf_valor = cpf.value;
  sel("f1#0"); const cpf2 = fila("Compases por foto").children[1]; cpf2.value = "4"; cpf2.oy.change(); await pausa();
  res.foto_editar = editar();
  sel("f1#1"); res.foto_cierre = boton("Es la foto del cierre").disabled;

  // --- no repinta con pointermove ni por fotograma ---
  await cargar(); sel("d1#1");
  const antes = run(`INS.pinturas`);
  for (let i = 0; i < 50; i++) for (const f of escuchas.pointermove || []) f({ clientX: 100 + i, clientY: 10, pointerId: 1, buttons: 0 });
  for (let i = 0; i < 20; i++) run(`pintarLinea()`);
  res.repinta = run(`INS.pinturas`) - antes;
  run(`seleccionar("d1#2")`); res.repinta_sel = run(`INS.pinturas`) - antes;

  // --- fundidos sobre el rango de la voz y los automáticos del render ---
  res.voz_rango = run(`(() => { const t = { entrada_s: 20, salida_s: 30, voz: true, voz_inicio_s: 22, voz_fin_s: 26, fundido_entrada_s: 1, fundido_salida_s: 1 };
    return [21.9, 22, 22.5, 24, 25.5, 26, 26.1].map(d => volumenToma(t, d)); })()`);
  res.auto_voz = run(`(() => { const t = { entrada_s: 20, salida_s: 30, voz: true, voz_inicio_s: 22, voz_fin_s: 26 };
    return [22, 22.025, 22.05, 25.975, 26].map(d => volumenToma(t, d)); })()`);
  res.auto_apertura = run(`(() => { const t = { ancla: "apertura", entrada_s: 20, salida_s: 25, voz: true, voz_inicio_s: 21, voz_fin_s: 24 };
    return [20, 20.05, 20.1, 24.6, 24.8, 25].map(d => volumenToma(t, d)); })()`);

  // --- salir de la Línea con un valor por guardar: se guarda antes de cargar la otra pestaña ---
  await cargar(); sel("d1#0"); fetches.length = 0; timers.length = 0;
  const vs = rango("Volumen"); vs.value = "-7"; vs.oy.input();
  const nav = run(`irA("escenas")`);
  await pausa();
  res.salir_orden = fetches.map(f => f.ruta.includes("/api/editar") ? "editar" : f.ruta);
  res.salir_editar = editar();
  try { await nav; } catch (e) { /* el resto de irA no importa aquí */ }
  run(`st.pestana = "linea"`);

  // --- un valor pendiente no se enseña en otro clip ---
  await cargar(); sel("d1#0"); timers.length = 0; retener = new Promise(r => { globalThis.soltar = r; });
  const va = rango("Volumen"); va.value = "-15"; va.oy.input();
  run(`seleccionar("d1#1")`);                      // el cambio de selección manda el pendiente y repinta
  res.otro_clip_vol = [rango("Volumen").value, textoFila("Volumen")];
  run(`seleccionar("d1#0")`);
  res.mismo_clip_vol = rango("Volumen").value;
  globalThis.soltar(); retener = null; await pausa();

  // --- Ver en Escenas ---
  await cargar(); sel("d1#1");
  run(`globalThis.__irA = null; irA = async (p, sid, o) => { globalThis.__irA = [p, sid]; E.sid = sid;
    E.trozos = [{ archivo: "B.mp4", entrada_s: 5, _el: null }, { archivo: "B.mp4", entrada_s: 20, _el: __el }]; o.alCargar(); return true; };`.replace("__el", "globalThis.__tarjeta"));
  const tarjeta = new El("div"); ctx.__tarjeta = tarjeta; run(`globalThis.__tarjeta = __tarjeta`);
  boton("Ver en Escenas").oy.click(); await pausa();
  res.escenas = { ir: run(`globalThis.__irA`), resaltada: tarjeta.cl.has("resaltado"), visto: tarjeta.visto === true };

  // --- Efectos: sonido, zoom y fundidos de imagen ---
  const cargarEf = async (extraA, mut) => { datosLinea = linea(extraA); if (mut) mut(datosLinea); await run(`cargarLinea(null, st.seqNav)`); await pausa(); };
  const valorSel = etq => fila(etq).children[1].value;
  const opcionesSel = etq => fila(etq).children[1].children.map(o => [o.value, o.textContent]);
  await cargarEf({ voz: false, sonido: "ambiente", nivel_db: -6, zoom: "acercar", zoom_pct: 12, fundido_img_entrada_s: 0.5 });
  sel("d1#0");
  res.ef_etq = etiquetas().slice(etiquetas().indexOf("Sonido del clip"), etiquetas().indexOf("Estado"));
  res.ef_valores = { sonido: valorSel("Sonido del clip"), zoom: valorSel("Zoom"), nivel: textoFila("Nivel del ambiente"), pct: textoFila("Cantidad de zoom"),
                     entra: textoFila("Entra desde negro"), sale: textoFila("Sale a negro"),
                     nivel_rango: [rango("Nivel del ambiente").min, rango("Nivel del ambiente").max, rango("Nivel del ambiente").value],
                     pct_rango: [rango("Cantidad de zoom").min, rango("Cantidad de zoom").max, rango("Cantidad de zoom").value],
                     fund_rango: [rango("Entra desde negro").min, rango("Entra desde negro").max, rango("Entra desde negro").step] };
  res.ef_opciones = { sonido: opcionesSel("Sonido del clip"), zoom: opcionesSel("Zoom") };
  fetches.length = 0;
  fila("Sonido del clip").children[1].value = "mudo"; fila("Sonido del clip").children[1].oy.change(); await pausa();
  res.ef_sel_sonido = editar();
  sel("d1#0"); fetches.length = 0; fila("Zoom").children[1].value = "alejar"; fila("Zoom").children[1].oy.change(); await pausa();
  res.ef_sel_zoom = editar();
  sel("d1#0"); fetches.length = 0; timers.length = 0;
  const rn = rango("Nivel del ambiente"); rn.value = "-18"; rn.oy.input();
  res.ef_nivel_local = [run(`L.items[0].toma.nivel_db`), textoFila("Nivel del ambiente")];
  await disparar(); res.ef_nivel = editar();
  sel("d1#0"); fetches.length = 0; timers.length = 0;
  const rp = rango("Cantidad de zoom"); rp.value = "15"; rp.oy.input(); await disparar(); res.ef_pct = editar();
  sel("d1#0"); fetches.length = 0; timers.length = 0;
  const rf2 = rango("Sale a negro"); rf2.value = "0.75"; rf2.oy.input(); res.ef_sale_txt = textoFila("Sale a negro"); await disparar(); res.ef_fundido = editar();
  sel("d1#0"); fetches.length = 0; timers.length = 0;
  const rf0 = rango("Entra desde negro"); rf0.value = "0"; rf0.oy.input(); res.ef_entra_cero = textoFila("Entra desde negro"); await disparar(); res.ef_fundido0 = editar();
  // sin ambiente no hay nivel; sin zoom, tampoco la cantidad
  await cargarEf({}); sel("d1#0");
  res.ef_sin = { sonido: valorSel("Sonido del clip"), nivel: etiquetas().includes("Nivel del ambiente"), pct: etiquetas().includes("Cantidad de zoom"), zoom: valorSel("Zoom") };
  // una foto: «Predeterminado» (zoom lento) y sin sonido
  await cargarEf({}); sel("f1#0");
  res.ef_foto = { etq: etiquetas().slice(etiquetas().indexOf("Zoom"), etiquetas().indexOf("Compases por foto")), zoom: valorSel("Zoom"), opciones: opcionesSel("Zoom"),
                  sec: secciones().map(tituloSec) };
  fetches.length = 0; fila("Zoom").children[1].value = "acercar"; fila("Zoom").children[1].oy.change(); await pausa();
  res.ef_foto_zoom = editar();
  await cargarEf({}, d => { Object.assign(d.segmentos[1].fotos[0], { zoom: "alejar", zoom_pct: 10 }); }); sel("f1#0");
  res.ef_foto_propio = { zoom: valorSel("Zoom"), pct: textoFila("Cantidad de zoom") };
  fetches.length = 0; fila("Zoom").children[1].value = "predeterminado"; fila("Zoom").children[1].oy.change(); await pausa();
  res.ef_foto_pred = editar();
  sel("f1#0"); fetches.length = 0; timers.length = 0;
  const rff = rango("Sale a negro"); rff.value = "0.5"; rff.oy.input(); await disparar(); res.ef_foto_fundido = editar();
  // varias fotos: un solo cambio con todas
  sel("f1#0", "f1#1"); fetches.length = 0; fila("Zoom").children[1].value = "ninguno"; fila("Zoom").children[1].oy.change(); await pausa();
  res.ef_fotos_varias = editar();
  // varios clips: un solo cambio con las dos refs
  await cargarEf({ voz: false, sonido: "ambiente" }); sel("d1#0", "d1#2");
  res.ef_varios_sonido = valorSel("Sonido del clip"); res.ef_varios_opciones = opcionesSel("Sonido del clip");
  fetches.length = 0; fila("Zoom").children[1].value = "acercar"; fila("Zoom").children[1].oy.change(); await pausa();
  res.ef_varios_zoom = editar();
  // una selección mixta: la nota, la sección y dos llamadas en secuencia (clips y luego fotos), con el aviso de los dos pasos
  await cargarEf({}); sel("d1#0", "f1#0");
  res.ef_mixta = { cuenta: hallar(insp(), e => e.className === "ins-cuenta")[0].textContent, sec: secciones().map(tituloSec),
                   etq: etiquetas(), zoom_opciones: opcionesSel("Zoom") };
  fetches.length = 0; fila("Zoom").children[1].value = "acercar"; fila("Zoom").children[1].oy.change(); await pausa();
  res.ef_mixta_zoom = editar();
  res.ef_mixta_aviso = els["#lin-estado"].textContent;
  res.ef_mixta_seleccion = run(`[...L.seleccion].sort()`);
  sel("d1#0", "f1#0"); fetches.length = 0; timers.length = 0;
  const rm = rango("Entra desde negro"); rm.value = "0.4"; rm.oy.input(); await disparar();
  res.ef_mixta_fundido = editar();
  sel("d1#0", "f1#0"); fetches.length = 0;
  fila("Sonido del clip").children[1].value = "ambiente"; fila("Sonido del clip").children[1].oy.change(); await pausa();
  res.ef_mixta_sonido = editar();
  // en ambiente los controles de la voz no salen; con voz y ambiente elegidos, solo cambian los de voz
  await cargarEf({ voz: false, sonido: "ambiente", volumen_db: -30 }); sel("d1#0");
  res.ef_amb = { etq: etiquetas(), nota: hallar(insp(), e => e.className === "ins-ayuda").map(e => e.textContent) };
  sel("d1#0", "d1#2"); fetches.length = 0; timers.length = 0;
  const va_ = rango("Volumen"); res.ef_amb_vol = va_.value; va_.value = "-9"; va_.oy.input(); await disparar();
  res.ef_amb_varios = { editar: editar(), ambiente: run(`L.items[0].toma.volumen_db`) };
  // la apertura: quitar los silencios, desde la pausa que se elija
  await cargarEf({ voz: true, ancla: "apertura" }); sel("d1#0"); fetches.length = 0;
  { const [, elige, quita] = fila("Silencios").children;
    elige.value = "1.2"; elige.oy.change(); quita.oy.click(); await pausa();
    res.silencios = editar(); }
  await cargarEf({ voz: true }); sel("d1#0");
  res.silencios_musica = etiquetas().includes("Silencios");
  // la apertura suena entera: sin selector de sonido, con sus controles de volumen
  await cargarEf({ voz: false, ancla: "apertura" }); sel("d1#0");
  res.ef_apertura = { etq: etiquetas(), nota: hallar(insp(), e => e.className === "ins-ayuda").map(e => e.textContent) };
  sel("d1#0", "d1#2"); fetches.length = 0;
  fila("Sonido del clip").children[1].value = "mudo"; fila("Sonido del clip").children[1].oy.change(); await pausa();
  res.ef_apertura_varios = editar(); res.ef_apertura_globo = fila("Sonido del clip").children[1].title;
  // valores distintos: «Varios» en los deslizadores
  await cargarEf({ voz: false, sonido: "ambiente", nivel_db: -3, zoom: "acercar", zoom_pct: 15, fundido_img_entrada_s: 1 },
    d => Object.assign(d.segmentos[0].tomas[2], { voz: false, sonido: "ambiente", zoom: "acercar" }));
  sel("d1#0", "d1#2");
  res.ef_varios_rangos = ["Nivel del ambiente", "Cantidad de zoom", "Entra desde negro", "Sale a negro"].map(textoFila);
  // la segunda parte de una selección mixta falla: se avisa de que la primera quedó hecha
  await cargarEf({}); sel("d1#0", "f1#0");
  let n_ = 0; respEditar = { get status() { return n_++ ? 400 : 200; }, d: { lote: "L1", cambios: [], errores: ["no se pudo"] } };
  fila("Zoom").children[1].value = "acercar"; fila("Zoom").children[1].oy.change(); await pausa();
  res.ef_medio = els["#lin-estado"].textContent;
  // si el motor rechaza, el selector vuelve a lo que había
  await cargarEf({}); sel("d1#0"); respEditar = { status: 400, d: { errores: ["no"] } };
  fila("Zoom").children[1].value = "acercar"; fila("Zoom").children[1].oy.change(); await pausa();
  res.ef_rechazo = valorSel("Zoom");
  respEditar = { status: 200, d: { lote: "L1", cambios: [] } };

  // --- el tiempo va en los controles del visor ---
  run(`pintarMarcoLinea(75.3, null)`);
  res.tiempo = [els["#lin-tiempo .d"].textContent, els["#lin-tiempo .f"].textContent, els["#lin-tiempo .t"].textContent];
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _inspector():
    import json
    r = subprocess.run([NODE, "-e", ARNES_INSPECTOR, "--", JS + "|" + JS_EDICION + "|" + JS_INSPECTOR], capture_output=True, text=True,
                       timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestInspector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _inspector()

    def test_sin_seleccion_ayuda(self):
        self.assertIn("Elige un clip o una foto", self.r["ayuda"])

    def test_un_clip_campos(self):
        r = self.r
        for e in ( "Volumen", "Música bajo el clip", "Fundido al entrar",
                  "Fundido al salir", "Estado", "Ancla", "Posición", "Nota"):
            self.assertIn(e, r["etiquetas"])
        self.assertEqual((r["archivo"], r["descripcion"]), ("A.mp4", "Descripción de A.mp4"))
        self.assertEqual((r["entrada"], r["salida"]), ("20", "30"))
        self.assertEqual((r["duracion"], r["en_montaje"]), ("10,0 s", "4,0 s"))

    def test_miniatura_de_hoja(self):
        r = self.r
        self.assertEqual(r["mini"]["imgs"], 1)
        self.assertEqual(r["mini"]["src"], "/hojas/A.mp4.jpg")
        # fotograma 5 de 12 (a mitad del trozo 20–30 de 60 s): columna 1, fila 1 de una hoja de 4 × 3
        self.assertEqual((r["mini"]["w"], r["mini"]["h"], r["mini"]["left"], r["mini"]["top"]), ("400%", "300%", "-100%", "-100%"))
        self.assertEqual(r["creados_video"], 0)

    def test_intro_aplica_esc_restaura(self):
        r = self.r
        self.assertTrue(r["esc_para"])
        self.assertEqual((r["esc_valor"], r["esc_llamadas"]), ("20", 0))
        self.assertEqual(r["intro"], [{"accion": "ajustar", "refs": ["d1/A.mp4@20.0"], "entrada": 22.5}])
        self.assertEqual(r["intro_unica"], 1)                       # el `change` posterior no repite la edición
        self.assertEqual((r["basura_valor"], r["basura_llamadas"]), ("30", 0))

    def test_filas_de_dos_columnas(self):
        r = self.r
        css = open(os.path.join(RAIZ, "montador", "estudio_web", "estudio.css"), encoding="utf-8").read()
        for e in ("Entrada", "Salida", "Duración", "En el montaje", "Con voz", "Volumen", "Estado", "Posición"):
            self.assertIn(e, r["etiquetas"])
        self.assertRegex(css, r"\.ins-etq \{[^}]*flex: 0 0 9em")
        self.assertRegex(css, r"\.ins-fila \{[^}]*min-height: 28px")
        self.assertRegex(css, r"input\[type=range\] \+ \.ins-valor")       # el valor del deslizador, en la misma fila
        self.assertEqual(r["vol_etq"], "−12 dB")

    def test_secciones_plegables_recordadas(self):
        r = self.r
        self.assertEqual(r["sec_titulos"], ["Clip", "Sonido", "Efectos", "Montaje"])
        self.assertEqual(r["sec_abiertas"], [True, True, True, True])
        self.assertEqual(r["sec_guardado"], {"sonido": False})
        self.assertEqual(r["sec_otro_clip"], [["Clip", True], ["Sonido", False], ["Efectos", True], ["Montaje", True]])
        self.assertEqual(r["sec_foto"], [["Foto", True], ["Efectos", True], ["Segmento", True]])
        self.assertEqual(r["sec_guardado_foto"], {"sonido": False})
        self.assertEqual(r["sec_recarga"], [["Foto", True], ["Efectos", True], ["Segmento", True]])
        self.assertEqual(r["sec_reabierta"], {})
        self.assertEqual(r["sec_roto"], [True, True, True, True])           # un valor guardado roto no estropea nada

    def test_sin_sonido_oculta_controles(self):
        s = self.r["sinsonido"]
        self.assertEqual(s["etq"], ["Entrada", "Salida", "Duración", "En el montaje", "Con voz",
                                    "Sonido del clip", "Velocidad", "Ritmo", "Zoom", "Entra desde negro", "Sale a negro", "Estado", "Ancla", "Posición", "Nota"])
        # Sonido del clip, Zoom, Estado y Ancla; y los dos fundidos de imagen: ni volumen, fundidos de sonido ni música
        self.assertEqual((s["rangos"], s["selects"]), (2, 6))
        self.assertEqual(s["nota"], [])
        self.assertEqual(self.r["apertura_suena"], [True, True])       # la apertura suena aunque no sea «voz»
        self.assertEqual(self.r["con_sonido"], [True, True, True, 0])

    def test_efectos_valores_y_controles(self):
        r = self.r
        self.assertEqual(r["ef_etq"], ["Sonido del clip", "Nivel del ambiente", "Velocidad", "Ritmo", "Zoom", "Cantidad de zoom", "Entra desde negro", "Sale a negro"])
        v = r["ef_valores"]
        self.assertEqual((v["sonido"], v["zoom"]), ("ambiente", "acercar"))
        self.assertEqual((v["nivel"], v["pct"], v["entra"], v["sale"]), ("−6 dB", "12 %", "0,5 s", "Sin fundido"))
        self.assertEqual(v["nivel_rango"], ["-30", "0", "-6"])
        self.assertEqual(v["pct_rango"], ["2", "20", "12"])
        self.assertEqual(v["fund_rango"], ["0", "1", "0.05"])
        self.assertEqual(r["ef_opciones"]["sonido"], [["mudo", "Mudo"], ["ambiente", "Ambiente"], ["voz", "Voz"]])
        self.assertEqual(r["ef_opciones"]["zoom"], [["ninguno", "Ninguno"], ["acercar", "Acercar"], ["alejar", "Alejar"]])

    def test_efectos_un_clip_llama_a_editar(self):
        r = self.r
        A = "d1/A.mp4@20.0"
        self.assertEqual(r["ef_sel_sonido"], [{"accion": "sonido", "refs": [A], "modo": "mudo"}])
        self.assertEqual(r["ef_sel_zoom"], [{"accion": "zoom", "refs": [A], "modo": "alejar"}])
        self.assertEqual(r["ef_nivel_local"], [-18, "−18 dB"])
        self.assertEqual(r["ef_nivel"], [{"accion": "sonido", "refs": [A], "modo": "ambiente", "nivel_db": -18}])
        self.assertEqual(r["ef_pct"], [{"accion": "zoom", "refs": [A], "modo": "acercar", "pct": 15}])
        self.assertEqual(r["ef_sale_txt"], "0,75 s")
        self.assertEqual(r["ef_fundido"], [{"accion": "fundido_imagen", "refs": [A], "salida_s": 0.75}])
        self.assertEqual(r["ef_entra_cero"], "Sin fundido")
        self.assertEqual(r["ef_fundido0"], [{"accion": "fundido_imagen", "refs": [A], "entrada_s": 0}])

    def test_efectos_sin_ambiente_ni_zoom_no_hay_nivel_ni_cantidad(self):
        self.assertEqual(self.r["ef_sin"], {"sonido": "voz", "nivel": False, "pct": False, "zoom": "ninguno"})

    def test_efectos_de_una_foto(self):
        r = self.r
        self.assertEqual(r["ef_foto"]["etq"], ["Zoom", "Entra desde negro", "Sale a negro"])      # las fotos no tienen sonido
        self.assertEqual(r["ef_foto"]["zoom"], "predeterminado")
        self.assertEqual(r["ef_foto"]["opciones"], [["predeterminado", "Predeterminado (lento)"], ["ninguno", "Ninguno"],
                                                     ["acercar", "Acercar"], ["alejar", "Alejar"]])
        self.assertEqual(r["ef_foto"]["sec"], ["Foto", "Efectos", "Segmento"])
        self.assertEqual(r["ef_foto_zoom"], [{"accion": "foto_zoom", "sid": "f1", "archivos": ["a.jpg"], "modo": "acercar"}])
        self.assertEqual(r["ef_foto_propio"], {"zoom": "alejar", "pct": "10 %"})
        self.assertEqual(r["ef_foto_pred"], [{"accion": "foto_zoom", "sid": "f1", "archivos": ["a.jpg"], "modo": "predeterminado"}])
        self.assertEqual(r["ef_foto_fundido"], [{"accion": "foto_fundido_imagen", "sid": "f1", "archivos": ["a.jpg"], "salida_s": 0.5}])
        self.assertEqual(r["ef_fotos_varias"], [{"accion": "foto_zoom", "sid": "f1", "archivos": ["a.jpg", "b.jpg"], "modo": "ninguno"}])

    def test_efectos_de_varios_clips_en_un_solo_cambio(self):
        r = self.r
        self.assertEqual(r["ef_varios_sonido"], "")                                              # ambiente y voz: «Varios»
        self.assertEqual(r["ef_varios_opciones"][0], ["", "Varios"])
        self.assertEqual(r["ef_varios_zoom"], [{"accion": "zoom", "refs": ["d1/A.mp4@20.0", "d1/C.mp4@20.0"], "modo": "acercar"}])

    def test_efectos_con_clips_y_fotos_son_dos_llamadas_en_secuencia(self):
        r = self.r
        m = r["ef_mixta"]
        self.assertEqual(m["cuenta"], "2 elegidos")
        self.assertEqual(m["sec"], ["Efectos"])
        self.assertIn("Sonido del clip", m["etq"])
        self.assertEqual([o[0] for o in m["zoom_opciones"]], ["", "ninguno", "acercar", "alejar"])   # sin «predeterminado»: no vale en clips
        self.assertEqual(r["ef_mixta_zoom"], [
            {"accion": "zoom", "refs": ["d1/A.mp4@20.0"], "modo": "acercar"},
            {"accion": "foto_zoom", "sid": "f1", "archivos": ["a.jpg"], "modo": "acercar"}])
        self.assertIn("dos pasos", r["ef_mixta_aviso"])
        self.assertIn("deshacer dos veces", r["ef_mixta_aviso"])
        self.assertEqual(r["ef_mixta_seleccion"], ["d1#0", "f1#0"])                                 # siguen elegidos los dos
        self.assertEqual(r["ef_mixta_fundido"], [
            {"accion": "fundido_imagen", "refs": ["d1/A.mp4@20.0"], "entrada_s": 0.4},
            {"accion": "foto_fundido_imagen", "sid": "f1", "archivos": ["a.jpg"], "entrada_s": 0.4}])
        self.assertEqual(r["ef_mixta_sonido"], [{"accion": "sonido", "refs": ["d1/A.mp4@20.0"], "modo": "ambiente"}])   # el sonido, solo a los clips

    def test_en_ambiente_los_controles_de_voz_no_salen(self):
        r = self.r
        for e in ("Volumen", "Música bajo el clip", "Fundido al entrar", "Fundido al salir"):
            self.assertNotIn(e, r["ef_amb"]["etq"])
        self.assertIn("Nivel del ambiente", r["ef_amb"]["etq"])

    def test_voz_y_ambiente_elegidos_el_volumen_solo_va_a_la_voz(self):
        r = self.r
        self.assertEqual(r["ef_amb_vol"], "0")                    # el valor es el del clip con voz, no el −30 del ambiente
        self.assertEqual(r["ef_amb_varios"], {"editar": [{"accion": "volumen", "refs": ["d1/C.mp4@20.0"], "db": -9}], "ambiente": -30})

    def test_quitar_los_silencios_solo_en_la_apertura(self):
        self.assertEqual(self.r["silencios"], [{"accion": "silencios", "refs": ["d1/A.mp4@20.0"], "pausa_s": 1.2}])
        self.assertFalse(self.r["silencios_musica"])

    def test_la_apertura_suena_entera_y_no_se_elige_su_sonido(self):
        r = self.r
        self.assertNotIn("Sonido del clip", r["ef_apertura"]["etq"])
        self.assertIn("Volumen", r["ef_apertura"]["etq"])
        self.assertEqual(r["ef_apertura"]["nota"], [])                  # sin explicaciones a la vista
        self.assertIn("La apertura no cambia", r["ef_apertura_globo"])
        self.assertEqual(r["ef_apertura_varios"], [{"accion": "sonido", "refs": ["d1/C.mp4@20.0"], "modo": "mudo"}])

    def test_deslizadores_con_valores_distintos_dicen_varios(self):
        self.assertEqual(self.r["ef_varios_rangos"], ["Varios", "Varios", "Varios", "Sin fundido"])

    def test_si_falla_la_segunda_parte_se_dice_que_la_primera_quedo(self):
        self.assertIn("no se pudo", self.r["ef_medio"])
        self.assertIn("La primera parte quedó hecha: se quita con un ↶.", self.r["ef_medio"])

    def test_efectos_rechazados_devuelven_el_selector(self):
        self.assertEqual(self.r["ef_rechazo"], "ninguno")

    def test_efectos_en_el_html_y_css(self):
        web = os.path.join(RAIZ, "montador", "estudio_web")
        html = open(os.path.join(web, "index.html"), encoding="utf-8").read()
        css = open(os.path.join(web, "estudio.css"), encoding="utf-8").read()
        self.assertIn('id="lin-negro"', html)
        self.assertRegex(css, r"video\.previa-material \{ z-index: 4")          # la previa del cajón tapa el velo: se ve sin efectos
        self.assertRegex(css, r"\.lin-negro \{[^}]*opacity: 0")
        self.assertNotRegex(css, r"\.lin-negro \{[^}]*(border|outline)[^}]*\}")

    def test_clip_cabecera(self):
        css = open(os.path.join(RAIZ, "montador", "estudio_web", "estudio.css"), encoding="utf-8").read()
        self.assertRegex(css, r"\.ins-mini \{[^}]*flex: 0 0 96px; width: 96px")
        self.assertRegex(css, r"\.ins-archivo \{[^}]*text-overflow: ellipsis; white-space: nowrap")
        self.assertRegex(css, r"\.ins-desc \{[^}]*-webkit-line-clamp: 2")
        self.assertEqual(self.r["archivo_title"], "A.mp4")

    def test_segmentos_en_seccion(self):
        html = open(os.path.join(RAIZ, "montador", "estudio_web", "index.html"), encoding="utf-8").read()
        lateral = html[html.index('<aside class="lin-lateral">'):html.index("</aside>")]
        sec = lateral[lateral.index('<details id="sec-segs"'):lateral.index("</details>")]
        self.assertIn("<summary>Segmentos</summary>", sec)
        self.assertIn('id="lin-segs"', sec)
        r = self.r
        self.assertEqual(r["segs_filas"], [["Día 1", "0:12,0"], ["Fotos", "0:08,0"]])
        self.assertIn("Día 1 · x", r["segs_titulos"][0])
        self.assertEqual(r["segs_clic"][0], 12)                       # el clic lleva el cabezal al principio del segmento

    def test_sonido_llama_editar_voz(self):
        self.assertEqual(self.r["voz"], [{"accion": "voz", "refs": ["d1/A.mp4@20.0"], "on": True}])

    def test_otros_campos_llaman_editar(self):
        A = ["d1/A.mp4@20.0"]
        self.assertEqual(self.r["otros"], [
            {"accion": "estado", "refs": A, "estado": "descartado"},
            {"accion": "ancla", "refs": A, "ancla": "estribillo"},
            {"accion": "ancla", "refs": A, "ancla": None},
            {"accion": "comentario", "refs": A, "texto": "ojo"}])

    def test_volver_a_su_hora(self):
        r = self.r
        self.assertEqual(r["posicion"], "Tras B 0:20")
        self.assertTrue(r["volver_activo"])
        self.assertEqual(r["volver"], [{"accion": "mover", "refs": ["d1/A.mp4@20.0"], "en_su_hora": True}])
        self.assertEqual(r["posicion_hora"], "En su hora")
        self.assertTrue(r["volver_desactivado"])

    def test_varios_acciones_comunes(self):
        r = self.r
        refs = ["d1/A.mp4@20.0", "d1/C.mp4@20.0"]
        self.assertEqual(r["varios_titulo"], "2 clips elegidos")
        self.assertNotIn("Entrada", r["varios_etiquetas"])
        self.assertEqual(r["varios_comunes"], [
            {"accion": "voz", "refs": refs, "on": False},
            {"accion": "estado", "refs": refs, "estado": "descartado"},
            {"accion": "mover", "refs": refs, "en_su_hora": True}])

    def test_foto_acciones(self):
        r = self.r
        ref = ["f1/a.jpg"]
        self.assertEqual(r["foto_img"], ["/vistas/mini/ia.jpg", "rotate(90deg)"])
        self.assertIn("Compases por foto", r["foto_etiquetas"])
        self.assertEqual(r["cpf_valor"], "2")
        self.assertEqual(r["foto_editar"], [
            {"accion": "foto_estado", "refs": ref, "elegida": False},
            {"accion": "foto_giro", "refs": ref, "grados": -90},
            {"accion": "foto_giro", "refs": ref, "grados": 90},
            {"accion": "foto_final", "refs": ref},
            {"accion": "fotos_compases", "sid": "f1", "n": 4}])
        self.assertTrue(r["foto_cierre"])

    def test_no_repinta_en_pointermove(self):
        self.assertEqual(self.r["repinta"], 0)
        self.assertEqual(self.r["repinta_sel"], 1)

    def test_inspector_en_lugar_del_contador(self):
        html = open(os.path.join(RAIZ, "montador", "estudio_web", "index.html"), encoding="utf-8").read()
        css = open(os.path.join(RAIZ, "montador", "estudio_web", "estudio.css"), encoding="utf-8").read()
        lateral = html[html.index('<aside class="lin-lateral">'):html.index("</aside>")]
        self.assertLess(lateral.index('id="inspector"'), lateral.index('id="lin-segs"'))
        self.assertNotIn("lin-contador", html)
        self.assertNotIn("lin-contador", css)
        self.assertIn('src="inspector.js"', html)
        self.assertNotIn("claude-pestana", html)                 # sin pestañas «Inspector | Claude»

    def test_tiempo_en_controles_del_visor(self):
        html = open(os.path.join(RAIZ, "montador", "estudio_web", "index.html"), encoding="utf-8").read()
        controles = html[html.index('<div class="lin-controles">'):]
        controles = controles[:controles.index("</div>")]
        self.assertIn('id="lin-tiempo"', controles)
        self.assertEqual(self.r["tiempo"], ["1:15", ",3", " / 0:20,0"])

    def test_volumen_llama_editar_y_aplica_al_video(self):
        r = self.r
        self.assertEqual(r["vol_etq"], "−12 dB")
        self.assertEqual(r["vol_toma"], -12)                       # la vista previa lo recoge al momento
        self.assertEqual(r["vol_antes_de_plazo"], 0)
        self.assertAlmostEqual(r["vol_gain"], 10 ** (-12 / 20), places=6)
        self.assertEqual(r["vol_gain_silencio"], 0)
        self.assertEqual(r["vol_editar"], [{"accion": "volumen", "refs": ["d1/A.mp4@20.0"], "db": -12}])
        self.assertTrue(r["fuente_volume"])
        self.assertEqual(r["silencio_etq"], "Silencio")

    def test_duck_de_varios_clips_se_restaura_si_el_motor_lo_rechaza(self):
        r = self.r
        self.assertEqual(r["duck_rech_local"], [-20, -20])               # al momento, como los deslizadores
        self.assertEqual(r["duck_rech_despues"], [-14, -14])
        self.assertEqual(r["duck_rech_select"], "-14")

    def test_volumen_a_400ms(self):
        r = self.r
        self.assertEqual(r["p400_timers"], [400])                  # veinte movimientos, un solo plazo
        self.assertEqual(r["p400_llamadas"], 0)
        self.assertEqual(r["p400_vuelo"], [-20])
        self.assertEqual(r["p400_en_vuelo"], [-20])                # una sola en vuelo por campo
        self.assertEqual(r["p400_despues"], [-20, -25])            # el valor nuevo sale cuando termina la anterior

    def test_duck_y_fundidos(self):
        r = self.r
        A = ["d1/A.mp4@20.0"]
        self.assertEqual(r["duck_valor"], "-14")
        self.assertEqual(r["duck_opciones"], [["-14", "Normal"], ["-20", "Más baja"], ["0", "Sin bajar"]])
        self.assertEqual(r["duck_editar"], [{"accion": "duck", "refs": A, "db": -20}])
        self.assertEqual(r["duck_toma"], -20)
        self.assertAlmostEqual(r["duck_ganancia"][0], 10 ** (-20 / 20), places=6)
        self.assertAlmostEqual(r["duck_ganancia"][1], 10 ** (-14 / 20), places=6)      # sin dato: -14, como el render
        self.assertEqual(r["duck_ganancia"][2], 1)
        self.assertEqual(r["fund_auto"], ["Automático", "Automático"])
        self.assertEqual(r["fund_etq"], ["0,5 s", "1 s"])
        self.assertEqual(r["fund_editar"], [{"accion": "fundidos", "refs": A, "entrada_s": 0.5},
                                           {"accion": "fundidos", "refs": A, "salida_s": 1}])
        ini, a, medio, b, fin = r["rampas"]
        self.assertEqual(ini, 0)
        self.assertAlmostEqual(a, 0.5, places=6)
        self.assertAlmostEqual(medio, 1, places=6)
        self.assertAlmostEqual(b, 0.5, places=6)
        self.assertEqual(fin, 0)

    def test_fundidos_sobre_el_rango_de_la_voz(self):
        r = self.r
        f = r["voz_rango"]
        self.assertEqual(f[0], 0)                                   # antes de la voz
        self.assertEqual(f[1], 0)                                   # entra en voz_inicio_s
        self.assertAlmostEqual(f[2], 0.5, places=6)
        self.assertAlmostEqual(f[3], 1, places=6)
        self.assertAlmostEqual(f[4], 0.5, places=6)                 # sale antes de voz_fin_s
        self.assertEqual((f[5], f[6]), (0, 0))

    def test_fundido_automatico_como_el_render(self):
        r = self.r
        a = r["auto_voz"]                                           # voz: 0,05 s al entrar y al salir
        self.assertEqual((a[0], a[4]), (0, 0))
        self.assertAlmostEqual(a[1], 0.5, places=6)
        self.assertAlmostEqual(a[2], 1, places=6)
        self.assertAlmostEqual(a[3], 0.5, places=6)
        p = r["auto_apertura"]                                      # apertura: 0,1 s al entrar y 0,4 s al salir, toda la toma
        self.assertEqual((p[0], p[5]), (0, 0))
        self.assertAlmostEqual(p[1], 0.5, places=6)
        self.assertAlmostEqual(p[2], 1, places=6)
        self.assertAlmostEqual(p[3], 1, places=6)
        self.assertAlmostEqual(p[4], 0.5, places=6)

    def test_salir_de_la_linea_guarda_lo_pendiente(self):
        r = self.r
        self.assertEqual(r["salir_orden"][0], "editar")             # antes de cargar nada de la otra pestaña
        self.assertEqual(r["salir_editar"], [{"accion": "volumen", "refs": ["d1/A.mp4@20.0"], "db": -7}])

    def test_valor_pendiente_solo_en_su_clip(self):
        r = self.r
        self.assertEqual(r["otro_clip_vol"], ["0", "0 dB"])
        self.assertEqual(r["mismo_clip_vol"], "-15")

    def test_varios_volumen_a_todos(self):
        r = self.r
        refs = ["d1/A.mp4@20.0", "d1/C.mp4@20.0"]
        self.assertEqual(r["varios_volumen"], [{"accion": "volumen", "refs": refs, "db": -9}])
        self.assertEqual(r["varios_duck"], [{"accion": "duck", "refs": refs, "db": 0}])

    def test_ver_en_escenas(self):
        e = self.r["escenas"]
        self.assertEqual(e["ir"], ["escenas", "d1"])
        self.assertTrue(e["resaltada"])
        self.assertTrue(e["visto"])


ARNES_REV = r"""
const fs = require("fs"), vm = require("vm");
const modo = process.argv[process.argv.length - 2];       // "web" o "app"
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
// Un elemento con texto, hijos, clases, oyentes y «hidden»; lo que no conoce es un comodín.
class ElBase {
  constructor() {
    this.children = []; this.oy = {}; this.hidden = true; this._t = ""; this.cl = new Set(); this.dataset = {};
    this.classList = { add: c => this.cl.add(c), remove: c => this.cl.delete(c), contains: c => this.cl.has(c),
                       toggle: (c, f) => { if (f === undefined ? !this.cl.has(c) : f) this.cl.add(c); else this.cl.delete(c); } };
  }
  set textContent(v) { this._t = String(v); this.children = []; }
  get textContent() { return this._t + this.children.map(c => c.textContent).join(""); }
  append(...c) { this.children.push(...c); }
  addEventListener(t, f) { this.oy[t] = f; }
}
function El() {
  return new Proxy(new ElBase(), { get(t, k) {
    if (k in t) return t[k];
    if (typeof k === "symbol" || k === "then") return undefined;
    return (t[k] = U());
  } });
}
const pendientes = [], peticiones = [];
function fetch(ruta, op) {
  peticiones.push(ruta);
  return new Promise(res => pendientes.push({ ruta, op, responder: (d, status = 200) => res({ status, json: async () => d }) }));
}
let reloj = 0, sigId = 1; const temporizadores = new Map();
const setTimeout_ = (f, ms) => { const id = sigId++; temporizadores.set(id, { f, en: reloj + ms }); return id; };
const clearTimeout_ = id => { temporizadores.delete(id); };
const esperar = () => new Promise(r => setImmediate(r));
const avanzar = async ms => {
  reloj += ms;
  for (const [id, t] of [...temporizadores]) if (t.en <= reloj) { temporizadores.delete(id); t.f(); }
  for (let k = 0; k < 20; k++) await esperar();
};
const document = U(), elementos = {};
document.querySelector = sel => elementos[sel] || (elementos[sel] = El());
document.createElement = () => El();
document.visibilityState = "visible";
const window = U();
window.__TAURI__ = modo === "app" ? { core: { invoke: async () => ({ estado: 200, cuerpo: {} }) } } : undefined;
const ctx = vm.createContext({
  document, window, location: { hash: "" }, fetch, confirm: () => true, URLSearchParams,
  setTimeout: setTimeout_, clearTimeout: clearTimeout_, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, performance, Date, Math, JSON, Promise, Map, Set, Array, Object,
  Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp, setInterval: () => 0,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
async function responder(trozo, d, status) {
  for (let i = 0; i < 50 && !pendientes.some(p => p.ruta.includes(trozo)); i++) await esperar();
  const i = pendientes.findIndex(p => p.ruta.includes(trozo));
  if (i < 0) throw new Error("sin petición a " + trozo);
  const q = pendientes.splice(i, 1)[0];
  q.responder(d, status);
  for (let k = 0; k < 20; k++) await esperar();
  return q.op && q.op.body ? JSON.parse(q.op.body) : null;
}
const cuantas = trozo => peticiones.filter(r => r.includes(trozo)).length;
const sin = trozo => pendientes.filter(p => p.ruta.includes(trozo)).length;
const cuerpos = trozo => pendientes.filter(p => p.ruta.includes(trozo)).map(p => JSON.parse(p.op.body));
const barra = id => { const el = elementos[id]; return { texto: el.textContent, botones: el.children.map(b => b.textContent), el }; };
const clic = (id, i) => { elementos[id].children[i].oy.click(); };
const res = {};
(async () => {
  for (let k = 0; k < 20; k++) await esperar();
  pendientes.length = 0; peticiones.length = 0; temporizadores.clear();
  res.en_app = run(`EN_APP`);
  run(`st.proyecto = { titulo: "P", segmentos: [] }; st.pestana = "escenas"; irA = async (...a) => { globalThis.irAArgs = a; };`);
  res.ruta_estado = run(`rutaAOp("GET", "/api/estado")`);
  res.ruta_guardar = run(`[rutaAOp("POST", "/api/segmento/s1", { trozos: [1], rev_base: "r1", forzar: true }),
                           rutaAOp("POST", "/api/segmento/s1", { trozos: [1] }),
                           rutaAOp("POST", "/api/frases/f1", { estado: "elegida", rev_base: "r1" })]`);

  // --- sondeo: solo en la web y solo con la página visible ---
  const prepE = () => run(`E.sid = "s1"; E.datos = {}; E.trozos = []; E.guardando = false; E.sucio = false; E.rev = "r1";
                           E.conflicto = false; E.forzar = false; AUTO.escenas = undefined; globalThis.irAArgs = undefined;
                           $("#aviso-fuera").hidden = true;`);
  prepE(); peticiones.length = 0; pendientes.length = 0;
  const p0 = run(`sondearCambios()`);
  res.sondeo_peticiones = peticiones.filter(r => r.includes("/api/estado")).length;
  if (modo === "app") { await p0; console.log(JSON.stringify(res)); return; }
  await responder("/api/estado", { ficheros: { "estudio/s1.json": "r1" }, conjuntos: { musica: "m1" }, pila: { hay_deshacer: true, hay_rehacer: true } });
  await p0;
  res.sondeo_pila = run(`[L.pila.hay_deshacer, L.pila.hay_rehacer]`);
  res.sondeo_igual = run(`$("#aviso-fuera").hidden`);
  const p1 = run(`sondearCambios()`);
  await responder("/api/estado", { ficheros: { "estudio/s1.json": "r9" }, conjuntos: { musica: "m1" } });
  await p1;
  res.sondeo_distinto = run(`$("#aviso-fuera").hidden`);
  // con la barra ya visible no pregunta más
  peticiones.length = 0;
  run(`sondearCambios()`);
  res.sondeo_con_barra = peticiones.length;
  // página oculta: ni una petición
  prepE(); peticiones.length = 0;
  document.visibilityState = "hidden";
  run(`sondearCambios()`);
  res.sondeo_oculto = peticiones.length;
  document.visibilityState = "visible";
  // un guardado propio en vuelo no es «cambiado fuera»
  prepE(); peticiones.length = 0; pendientes.length = 0;
  run(`tocado(true)`);
  run(`sondearCambios()`);
  res.sondeo_en_vuelo = peticiones.filter(r => r.includes("/api/estado")).length;
  await responder("/api/segmento/s1", { trozos: [], rev: "r2" });
  // la rev cambió por un guardado propio mientras volaba el sondeo
  prepE(); peticiones.length = 0; pendientes.length = 0;
  const p2 = run(`sondearCambios()`);
  run(`E.rev = "r2"`);
  await responder("/api/estado", { ficheros: { "estudio/s1.json": "r2" }, conjuntos: {} });
  await p2;
  res.sondeo_propio = run(`$("#aviso-fuera").hidden`);
  // música (conjunto) y frases (frases.json)
  run(`M.sid = "s1"; M.rev = "m1"; M.guardando = false; st.pestana = "musica"; $("#aviso-fuera").hidden = true`);
  const p3 = run(`sondearCambios()`);
  await responder("/api/estado", { ficheros: {}, conjuntos: { musica: "m2" } });
  await p3;
  res.sondeo_musica = run(`$("#aviso-fuera").hidden`);
  run(`F.sid = "s1"; F.rev = "f1"; F.guardando = new Set(); st.pestana = "frases"; $("#aviso-fuera").hidden = true`);
  const p4 = run(`sondearCambios()`);
  await responder("/api/estado", { ficheros: { "frases.json": "f2" }, conjuntos: {} });
  await p4;
  res.sondeo_frases = run(`$("#aviso-fuera").hidden`);
  run(`st.pestana = "escenas"; $("#aviso-fuera").hidden = true`);

  // --- escenas: rev enviada y adoptada ---
  prepE(); peticiones.length = 0; pendientes.length = 0;
  run(`tocado(true)`);
  res.esc_cuerpo1 = await responder("/api/segmento/s1", { trozos: [], rev: "r2" });
  res.esc_rev_adoptada = run(`E.rev`);
  run(`tocado(true)`);
  res.esc_cuerpo2 = await responder("/api/segmento/s1", { trozos: [], rev: "r3" });

  // --- 409: aviso con dos botones y autoguardado suspendido ---
  prepE(); peticiones.length = 0; pendientes.length = 0;
  run(`tocado(true)`);
  await responder("/api/segmento/s1", { errores: ["ha cambiado fuera del estudio"], rev: "zz", cambiado_fuera: true }, 409);
  const b = barra("#esc-estado-guardado");
  res.c409 = { texto: b.texto, botones: b.botones, rev: run(`E.rev`), sucio: run(`E.sucio`), conflicto: run(`E.conflicto`) };
  peticiones.length = 0;
  run(`tocado(true)`); run(`tocado()`); await avanzar(1000);
  run(`programarGuardado("escenas", true)`);
  res.c409_suspendido = peticiones.length;
  res.c409_texto_tras_cambio = barra("#esc-estado-guardado").botones;
  // «Guardar de todos modos»: reenvía con forzar
  clic("#esc-estado-guardado", 1);
  res.forzar_cuerpo = await responder("/api/segmento/s1", { trozos: [], rev: "r5" });
  res.forzar_tras = run(`[E.rev, E.conflicto, E.forzar, E.sucio]`);
  run(`tocado(true)`);
  res.forzar_siguiente = await responder("/api/segmento/s1", { trozos: [], rev: "r6" });
  // «Recargar (perder mis cambios)»
  prepE(); peticiones.length = 0; pendientes.length = 0;
  run(`tocado(true)`);
  await responder("/api/segmento/s1", { errores: ["x"], rev: "zz", cambiado_fuera: true }, 409);
  peticiones.length = 0;
  clic("#esc-estado-guardado", 0);
  for (let k = 0; k < 10; k++) await esperar();
  res.recargar = { ir: run(`globalThis.irAArgs && [globalThis.irAArgs[0], globalThis.irAArgs[2]]`),
                   peticiones: peticiones.length, conflicto: run(`E.conflicto`) };

  // --- fotos ---
  run(`P.sid = "f1"; P.datos = { candidatas: [] }; P.porNombre = new Map(); P.fotos = ["a.jpg"]; P.final = "a.jpg"; P.cpf = 2;
       P.guardando = false; AUTO.fotos = undefined; P.rev = "p1"; P.conflicto = false; st.pestana = "fotos"`);
  peticiones.length = 0; pendientes.length = 0;
  run(`tocadoFotos()`);
  res.fot_cuerpo = (await responder("/api/fotos/f1", { avisos: [], rev: "p2" })).rev_base;
  res.fot_rev = run(`P.rev`);
  run(`tocadoFotos()`);
  await responder("/api/fotos/f1", { errores: ["x"], rev: "zz", cambiado_fuera: true }, 409);
  res.fot_conflicto = [run(`P.conflicto`), run(`P.rev`), barra("#fot-estado-guardado").botones];

  // --- música: tramo y estribillo ---
  run(`M.sid = "s1"; M.cancion = "C"; M.ini = 0; M.fin = 4; M.guardando = false; AUTO.musica = undefined; M.rev = "m1"; M.conflicto = false;
       M.datos = { segmentos: {}, canciones: [{ cancion: "C", compases: [0, 2, 4, 6, 8] }] }; st.pestana = "musica"`);
  peticiones.length = 0; pendientes.length = 0;
  run(`programarGuardado("musica", true)`);
  res.mus_cuerpo = (await responder("/api/musica/s1", { cancion: "C", inicio_s: 0, fin_s: 4, avisos: [], rev: "m2" })).rev_base;
  pendientes.length = 0;
  res.mus_rev = run(`M.rev`);
  run(`marcarEstribillo(2)`);
  res.est_cuerpo = await responder("/api/musica/ajustar", { cancion: { cancion: "C" }, rev: "m3" });
  res.est_rev = run(`M.rev`);
  run(`marcarEstribillo(4)`);
  await responder("/api/musica/ajustar", { errores: ["x"], rev: "zz", cambiado_fuera: true }, 409);
  res.est_conflicto = [run(`M.conflicto`), run(`M.rev`)];
  res.est_botones = barra("#mus-estado-guardado").botones;
  run(`M.conflicto = false`);

  // --- frases: una a una, con la rev de la anterior; 409 retiene el estado pendiente ---
  const frase = id => run(`globalThis.${id} = { id: "${id}", inicio_s: 1, fin_s: 2, _ini: 1, _fin: 2, _lead: 0.25, _cola: 0.25, duracion_clip_s: 10,
                           _sucia: false, _el: document, estado: "propuesta" }; ${id}`);
  frase("fr1"); frase("fr2");
  run(`F.frases = [fr1, fr2]; F.guardando = new Set(); F.rev = "q1"; F.conflicto = false; F.forzar = false; F.cadena = undefined;
       AUTO.frases = undefined; st.pestana = "frases"; fr1._sucia = false; fr2._sucia = false`);
  peticiones.length = 0; pendientes.length = 0;
  run(`estadoFrase(fr1, "elegida")`); run(`estadoFrase(fr2, "elegida")`);
  for (let k = 0; k < 5; k++) await esperar();
  res.fra_en_vuelo = [sin("/api/frases/fr1"), sin("/api/frases/fr2")];
  res.fra_cuerpo1 = await responder("/api/frases/fr1", { frase: { estado: "elegida" }, rev: "q2" });
  res.fra_cuerpo2 = await responder("/api/frases/fr2", { frase: { estado: "elegida" }, rev: "q3" });
  res.fra_rev = run(`F.rev`);
  run(`estadoFrase(fr1, "descartada")`);
  await responder("/api/frases/fr1", { errores: ["x"], rev: "zz", cambiado_fuera: true }, 409);
  res.fra_409 = { conflicto: run(`F.conflicto`), rev: run(`F.rev`), pend: run(`fr1._estadoPend`), botones: barra("#fra-estado-guardado").botones };
  peticiones.length = 0;
  run(`estadoFrase(fr2, "descartada")`);                 // mientras dura el conflicto no sale nada
  for (let k = 0; k < 5; k++) await esperar();
  res.fra_suspendida = peticiones.length;
  res.fra_sucia_409 = run(`sucia("frases")`);               // un estado atascado cuenta como cambio sin guardar
  clic("#fra-estado-guardado", 1);
  res.fra_forzar1 = await responder("/api/frases/fr1", { frase: { estado: "descartada" }, rev: "q4" });
  await responder("/api/frases/fr2", { frase: { estado: "descartada" }, rev: "q5" });      // «de todos modos» reenvía también la fr2
  res.fra_sucia_tras = run(`sucia("frases")`);
  run(`estadoFrase(fr1, "elegida")`);
  await responder("/api/frases/fr1", { errores: ["x"], rev: "zz", cambiado_fuera: true }, 409);
  run(`descartarCambios("frases")`);
  res.fra_descartada = [run(`sucia("frases")`), run(`fr1._estadoPend === undefined`)];
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _rev(modo):
    import json
    r = subprocess.run([NODE, "-e", ARNES_REV, "--", modo, JS], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestControlDeRevision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.web = _rev("web")
        cls.app = _rev("app")

    def test_rutaAOp_estado_y_rev_base(self):
        self.assertEqual(self.web["ruta_estado"], {"op": "estado", "args": {}})
        a, b, c = self.web["ruta_guardar"]
        self.assertEqual(a, {"op": "guardar", "args": {"sid": "s1", "trozos": [1], "rev_base": "r1", "forzar": True}})
        self.assertEqual(b, {"op": "guardar", "args": {"sid": "s1", "trozos": [1]}})
        self.assertEqual(c, {"op": "frase", "args": {"fid": "f1", "cuerpo": {"estado": "elegida", "rev_base": "r1"}}})

    def test_rev_enviada_y_adoptada(self):
        w = self.web
        self.assertEqual(w["esc_cuerpo1"]["rev_base"], "r1")
        self.assertEqual(w["esc_rev_adoptada"], "r2")
        self.assertEqual(w["esc_cuerpo2"]["rev_base"], "r2")
        self.assertEqual(w["fot_cuerpo"], "p1")
        self.assertEqual(w["fot_rev"], "p2")
        self.assertEqual(w["mus_cuerpo"], "m1")
        self.assertEqual(w["mus_rev"], "m2")
        self.assertEqual(w["est_cuerpo"]["rev_base"], "m2")
        self.assertEqual(w["est_rev"], "m3")

    def test_409_avisa_con_dos_botones_y_suspende_el_autoguardado(self):
        w = self.web
        self.assertTrue(w["c409"]["texto"].startswith("Ha cambiado fuera del estudio"))
        self.assertEqual(w["c409"]["botones"], ["Recargar (perder mis cambios)", "Guardar de todos modos"])
        self.assertEqual((w["c409"]["rev"], w["c409"]["sucio"], w["c409"]["conflicto"]), ("r1", True, True))  # nada se pierde ni se adopta
        self.assertEqual(w["c409_suspendido"], 0)
        self.assertEqual(len(w["c409_texto_tras_cambio"]), 2)          # un cambio más no borra los botones

    def test_guardar_de_todos_modos_manda_forzar(self):
        w = self.web
        self.assertIs(w["forzar_cuerpo"]["forzar"], True)
        self.assertEqual(w["forzar_cuerpo"]["rev_base"], "r1")
        self.assertEqual(w["forzar_tras"], ["r5", False, False, False])
        self.assertNotIn("forzar", w["forzar_siguiente"])               # solo ese guardado
        self.assertEqual(w["forzar_siguiente"]["rev_base"], "r5")

    def test_recargar_vuelve_a_leer_sin_guardar(self):
        self.assertEqual(self.web["recargar"], {"ir": ["escenas", {"preguntar": False}], "peticiones": 0, "conflicto": False})

    def test_fotos_y_musica_ante_409(self):
        w = self.web
        self.assertEqual(w["fot_conflicto"][0:2], [True, "p2"])
        self.assertEqual(len(w["fot_conflicto"][2]), 2)
        self.assertEqual(w["est_conflicto"], [True, "m3"])

    def test_frases_van_de_una_en_una_con_la_rev_de_la_anterior(self):
        w = self.web
        self.assertEqual(w["fra_en_vuelo"], [1, 0])
        self.assertEqual(w["fra_cuerpo1"]["rev_base"], "q1")
        self.assertEqual(w["fra_cuerpo2"]["rev_base"], "q2")
        self.assertEqual(w["fra_rev"], "q3")

    def test_estado_atascado_en_409_cuenta_como_sin_guardar(self):
        self.assertIs(self.web["fra_sucia_409"], True)
        self.assertIs(self.web["fra_sucia_tras"], False)
        self.assertEqual(self.web["fra_descartada"], [False, True])

    def test_409_del_estribillo_solo_ofrece_recargar(self):
        self.assertEqual(self.web["est_botones"], ["Recargar (perder mis cambios)"])

    def test_frases_409_retiene_el_estado_y_forzar_lo_reenvia(self):
        w = self.web
        self.assertEqual(w["fra_409"]["conflicto"], True)
        self.assertEqual(w["fra_409"]["rev"], "q3")
        self.assertEqual(w["fra_409"]["pend"], "descartada")
        self.assertEqual(len(w["fra_409"]["botones"]), 2)
        self.assertEqual(w["fra_suspendida"], 0)
        self.assertEqual(w["fra_forzar1"]["estado"], "descartada")
        self.assertIs(w["fra_forzar1"]["forzar"], True)

    def test_sondeo_solo_en_la_web_y_solo_visible(self):
        w = self.web
        self.assertIs(self.app["en_app"], True)
        self.assertEqual(self.app["sondeo_peticiones"], 0)              # en la app avisa el vigilante de Rust
        self.assertEqual(w["sondeo_oculto"], 0)
        self.assertEqual(w["sondeo_con_barra"], 0)
        self.assertEqual(w["sondeo_en_vuelo"], 0)
        self.assertEqual(w["sondeo_pila"], [True, True])               # el sondeo pasa la pila a ↶ ↷
        self.assertIs(w["sondeo_igual"], True)                         # barra oculta: nada cambió
        self.assertIs(w["sondeo_distinto"], False)                     # rev distinta: barra visible
        self.assertIs(w["sondeo_propio"], True)                        # un guardado propio mientras volaba no avisa
        self.assertIs(w["sondeo_musica"], False)
        self.assertIs(w["sondeo_frases"], False)


# --- vaciar lo pendiente antes de compilar y de deshacer; guardar solo con `rev` (revisión final de la rama) -------------

JS_EDICION_ = os.path.join(RAIZ, "montador", "estudio_web", "edicion_linea.js")
JS_INSPECTOR_ = os.path.join(RAIZ, "montador", "estudio_web", "inspector.js")

ARNES_FINAL = (ARNES_REV.split("const res = {};")[0]
    .replace('vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);',
             'for (const f of process.argv[process.argv.length - 1].split("|")) vm.runInContext(fs.readFileSync(f, "utf8"), ctx);')
    .replace("invoke: async () => ({ estado: 200, cuerpo: {} })",
             "invoke: async (n, a) => window.__alInvocar ? window.__alInvocar(n, a) : ({ estado: 200, cuerpo: {} })")
    + r"""
const orden = [];
ctx.__orden = orden;
const res = {};
const pendiente = () => run(`insProgramar("volumen", -12, ["d1/A.mp4@20.0"], v => ({ accion: "volumen", db: v }), null)`);
(async () => {
  for (let k = 0; k < 20; k++) await esperar();
  pendientes.length = 0; peticiones.length = 0; temporizadores.clear();
  run(`st.proyecto = { titulo: "P", segmentos: [] }; st.pestana = "linea"; cargarLinea = async () => {}; irA = async () => {};
       globalThis.__puerta = null;
       aplicarEdicion = async (c, r) => { __orden.push("editar"); EDL.ocupado = true;
         if (globalThis.__puerta) await globalThis.__puerta; EDL.ocupado = false; return true; };
       globalThis.__msgs = []; mostrarFinCompilar = (t, o) => { __msgs.push(t); };
       insVaciar_ = insVaciar;`);
  if (modo === "app") {
    window.__alInvocar = async (n, a) => {
      orden.push(n === "api" ? a.op : n);
      if (n === "api") return { estado: 200, cuerpo: { al_dia: true } };
      if (n === "claude_deshacer") return { lote: "L9", ficheros: [] };
      return null;
    };
    // compilar la final con un deslizador por guardar: la edición va antes que la consulta de la previa y que `compilar`
    pendiente();
    await run(`exportarAhora({ perfil: "1080", alcance: "todo", extras: [] })`);
    res.final_orden = orden.splice(0); run(`COMP.enCurso = null`);
    pendiente();
    await run(`compilarPrevia()`);
    res.previa_orden = orden.splice(0); run(`COMP.enCurso = null`);
    // una edición de la línea en vuelo: compilar espera a que se libere
    run(`EDL.ocupado = true`);
    const pc = run(`compilarPrevia()`);
    await avanzar(500);
    res.ocupado_espera = orden.slice();
    run(`EDL.ocupado = false`);
    await avanzar(100); await pc;
    res.ocupado_libre = orden.splice(0); run(`COMP.enCurso = null`);
    // …y si no se libera nunca, vence a los 10 s y no compila
    run(`EDL.ocupado = true`);
    const pt = run(`compilarPrevia()`);
    for (let k = 0; k < 210; k++) await avanzar(50);
    await pt;
    res.vence_orden = orden.splice(0);
    res.vence_mensaje = run(`__msgs`).slice(-1)[0];
    run(`EDL.ocupado = false`);
    // deshacer con un deslizador pendiente: guarda el valor y luego deshace
    pendiente();
    await run(`deshacerUltimo()`);
    res.deshacer_orden = orden.splice(0);
    // deshacer con la edición en vuelo que no acaba: no deshace
    run(`EDL.ocupado = true`);
    const pd = run(`deshacerUltimo()`);
    for (let k = 0; k < 210; k++) await avanzar(50);
    await pd;
    res.deshacer_vence = orden.splice(0);
    res.deshacer_vence_msg = run(`$("#claude-hist")`) !== undefined;
    run(`EDL.ocupado = false`);
  } else {
    // sin `rev` (la lectura falló) no se guarda sin protección
    const prepE = () => run(`E.sid = "s1"; E.datos = {}; E.trozos = []; E.guardando = false; E.sucio = false; E.rev = null;
                             E.conflicto = false; E.forzar = false; AUTO.escenas = undefined; st.pestana = "escenas"`);
    prepE(); peticiones.length = 0;
    run(`tocado(true)`);
    for (let k = 0; k < 10; k++) await esperar();
    res.esc_peticiones = peticiones.filter(r => r.includes("/api/segmento")).length;
    res.esc_texto = barra("#esc-estado-guardado").texto;
    res.esc_sucio = run(`E.sucio`);
    // con rev sí guarda; y «guardar de todos modos» (forzar) también sin rev
    run(`E.rev = "r1"`); run(`tocado(true)`);
    res.esc_con_rev = (await responder("/api/segmento/s1", { trozos: [], rev: "r2" })).rev_base;
    run(`E.rev = null; E.forzar = true; tocado(true)`);
    res.esc_forzar = (await responder("/api/segmento/s1", { trozos: [], rev: "r3" })).forzar;
    run(`E.forzar = false`);
    // fotos
    run(`P.sid = "f1"; P.datos = { candidatas: [] }; P.porNombre = new Map(); P.fotos = ["a.jpg"]; P.final = "a.jpg"; P.cpf = 2;
         P.guardando = false; AUTO.fotos = undefined; P.rev = null; P.conflicto = false; st.pestana = "fotos"`);
    peticiones.length = 0; run(`tocadoFotos()`);
    for (let k = 0; k < 10; k++) await esperar();
    res.fot = [peticiones.filter(r => r.includes("/api/fotos")).length, barra("#fot-estado-guardado").texto];
    // música: tramo y estribillo
    run(`M.sid = "s1"; M.cancion = "C"; M.ini = 0; M.fin = 4; M.guardando = false; AUTO.musica = undefined; M.rev = null; M.conflicto = false;
         M.datos = { segmentos: {}, canciones: [{ cancion: "C", compases: [0, 2, 4, 6, 8] }] }; st.pestana = "musica"`);
    peticiones.length = 0; run(`programarGuardado("musica", true)`);
    for (let k = 0; k < 10; k++) await esperar();
    res.mus = [peticiones.filter(r => r.includes("/api/musica")).length, barra("#mus-estado-guardado").texto];
    await run(`marcarEstribillo(2)`);
    res.est_peticiones = peticiones.filter(r => r.includes("/api/musica")).length;
    // frases
    run(`globalThis.fr1 = { id: "fr1", inicio_s: 1, fin_s: 2, _ini: 1, _fin: 2, _lead: 0.25, _cola: 0.25, duracion_clip_s: 10,
                            _sucia: false, _el: document, estado: "propuesta" };
         F.frases = [fr1]; F.guardando = new Set(); F.rev = null; F.conflicto = false; F.forzar = false; F.cadena = undefined;
         AUTO.frases = undefined; st.pestana = "frases"`);
    peticiones.length = 0; run(`estadoFrase(fr1, "elegida")`);
    for (let k = 0; k < 10; k++) await esperar();
    res.fra = [peticiones.filter(r => r.includes("/api/frases")).length, run(`fr1._error`)];
  }
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
""")


def _final(modo):
    import json
    r = subprocess.run([NODE, "-e", ARNES_FINAL, "--", modo, JS + "|" + JS_COMPILAR + "|" + JS_EDICION_ + "|" + JS_INSPECTOR_],
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestVaciarYSinRev(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _final("app")
        cls.web = _final("web")

    def test_compilar_manda_antes_lo_pendiente(self):
        a = self.app
        self.assertEqual(a["final_orden"], ["editar", "previa_al_dia", "compilar"])
        self.assertEqual(a["previa_orden"], ["editar", "compilar"])

    def test_compilar_espera_a_la_edicion_en_vuelo(self):
        a = self.app
        self.assertEqual(a["ocupado_espera"], [])
        self.assertEqual(a["ocupado_libre"], ["compilar"])

    def test_compilar_no_sigue_si_la_edicion_no_acaba(self):
        a = self.app
        self.assertEqual(a["vence_orden"], [])
        self.assertIn("edición sin terminar", a["vence_mensaje"])

    def test_deshacer_guarda_el_pendiente_y_luego_deshace(self):
        self.assertEqual(self.app["deshacer_orden"], ["editar", "claude_deshacer", "claude_historial", "estado"])   # y el sondeo de la pila de rehacer
        self.assertEqual(self.app["deshacer_vence"], [])

    def test_sin_rev_no_se_guarda(self):
        w = self.web
        self.assertEqual(w["esc_peticiones"], 0)
        self.assertEqual(w["esc_texto"], "No guardado: recarga la pestaña")
        self.assertIs(w["esc_sucio"], True)
        self.assertEqual(w["fot"], [0, "No guardado: recarga la pestaña"])
        self.assertEqual(w["mus"], [0, "No guardado: recarga la pestaña"])
        self.assertEqual(w["est_peticiones"], 0)
        self.assertEqual(w["fra"], [0, "No guardado: recarga la pestaña"])

    def test_con_rev_o_forzando_si_se_guarda(self):
        self.assertEqual(self.web["esc_con_rev"], "r1")
        self.assertIs(self.web["esc_forzar"], True)


ARNES_DISTRIBUCION = r"""
const fs = require("fs"), vm = require("vm");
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
class El {
  constructor() {
    this.children = []; this.dataset = {}; this.oy = {}; this.hidden = false; this._t = ""; this.className = ""; this.title = "";
    const cl = new Set(); this.cl = cl;
    this.classList = { add: c => cl.add(c), remove: c => cl.delete(c), contains: c => cl.has(c),
                       toggle: (c, f) => { if (f === undefined ? !cl.has(c) : f) cl.add(c); else cl.delete(c); } };
    this.attrs = {};
    this.style = { setProperty() {}, removeProperty() {} };
  }
  set textContent(v) { this._t = String(v); this.children = []; }
  get textContent() { return this._t + this.children.map(c => c.textContent).join(""); }
  append(...c) { this.children.push(...c); }
  addEventListener(t, f) { this.oy[t] = f; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  remove() {}
}
const reales = ["#lin-barra", "#lin-estado", "#lin-errores", "#lin-tiempo .d", "#lin-tiempo .f", "#lin-tiempo .t", "#lin-actual",
                "#lin-ayuda", "#lin-ayuda-btn", "#lin-ayuda-cerrar", "#lin-fotograma"];
const els = {}, teclas = [], focos = [];
for (const r of reales) { els[r] = new El(); els[r].focus = () => focos.push(r); }
els["#lin-barra"].hidden = true; els["#lin-ayuda"].hidden = true;
const document = U();
document.querySelector = sel => els[sel] || (els[sel] = U());
document.createElement = () => new El();
document.addEventListener = (tipo, f) => { if (tipo === "keydown") teclas.push(f); };
const window = U();
window.addEventListener = () => {};
window.__TAURI__ = undefined;
window.innerHeight = 0;
class HTMLElement { constructor(escribe) { this.escribe = escribe; } matches() { return this.escribe; } }
async function fetch() { return { status: 200, json: async () => ({}) }; }
const ctx = vm.createContext({
  HTMLElement, document, window, localStorage: { getItem: () => null, setItem: () => {} }, location: { hash: "" }, fetch, URLSearchParams,
  confirm: () => true, setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console,
  performance, Date, Math, JSON, Promise, Map, Set, Array, Object, Number, String, Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const tecla = (key, extra = {}) => { const ev = { key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, target: null,
  preventDefault() {}, stopPropagation() {}, ...extra }; for (const f of teclas) f(ev); };
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const res = {};
  const barra = els["#lin-barra"];
  // la barra de estado: oculta sin mensaje, visible con uno o con un error
  run(`estadoLinea("")`); res.barra_vacia = barra.hidden;
  run(`estadoLinea("Cargando el montaje…")`); res.barra_cargando = barra.hidden;
  run(`estadoLinea("")`); res.barra_otra_vez_vacia = barra.hidden;
  run(`estadoLinea("no se pudo montar", true)`); res.barra_error = [barra.hidden, els["#lin-estado"].cl.has("error")];
  run(`estadoLinea("")`);
  run(`erroresLinea(["Día 1: falta un vídeo"])`); res.barra_con_errores = [barra.hidden, els["#lin-errores"].children.length];
  run(`erroresLinea([])`); res.barra_sin_errores = barra.hidden;
  // guardar el fotograma del cabezal: el botón espera a que esté, y se dice dónde queda o qué ha fallado
  const peticiones = []; ctx.__p = peticiones; ctx.__r = { status: 200, d: { ruta: "/m/T/Fotogramas/T 0m12s10.jpg" } };
  run(`fetch = async (r, o) => { __p.push([r, JSON.parse(o.body).t_s]); return { status: __r.status, json: async () => __r.d }; }; tiempoLinea = () => 12.4; L.total = 20; L.items = [{}]`);
  const foto = els["#lin-fotograma"], mensaje = els["#lin-estado"];
  run(`ejecutar("guardar_fotograma")`); run(`ejecutar("guardar_fotograma")`); const durante = [foto.disabled, mensaje.textContent];
  for (let k = 0; k < 10; k++) await esperar();
  res.fotograma = { peticiones: peticiones.slice(), durante, despues: [foto.disabled, mensaje.textContent] };
  ctx.__r = { status: 422, d: { errores: ["no encuentro el vídeo"] } }; run(`ejecutar("guardar_fotograma")`);
  for (let k = 0; k < 10; k++) await esperar();
  res.fotograma.fallo = [foto.disabled, mensaje.textContent, mensaje.cl.has("error")];
  run(`L.items = []; estadoLinea("")`);
  // el tiempo: «m:ss,d / m:ss,d»
  run(`L.total = 391.5; L.relojCifras = null; L.relojDecima = null; L.relojTotal = null`);
  run(`pintarMarcoLinea(23.3, null)`);
  res.tiempo = ["#lin-tiempo .d", "#lin-tiempo .f", "#lin-tiempo .t"].map(s => els[s].textContent).join("");
  // el segmento y el clip, con el texto completo en el title
  run(`pintarActualLinea({ tipo: "video", seg: { id: "d1", titulo: "Día 1" }, toma: { archivo: "GX011193.MP4", ancla: "apertura" } })`);
  res.actual = [els["#lin-actual"].textContent, els["#lin-actual"].title];
  run(`pintarActualLinea(null)`);
  res.actual_vacio = [els["#lin-actual"].textContent, els["#lin-actual"].title];
  // «?»: abre el diálogo, Escape lo cierra, y no hace nada más
  const ayuda = els["#lin-ayuda"], btn = els["#lin-ayuda-btn"];
  run(`st.pestana = "linea"`);
  res.ayuda_inicial = ayuda.hidden;
  btn.oy.click(); res.ayuda_abierta = [ayuda.hidden, btn.attrs["aria-expanded"]];
  tecla("Escape"); res.ayuda_escape = [ayuda.hidden, btn.attrs["aria-expanded"]];
  btn.oy.click(); btn.oy.click(); res.ayuda_alterna = ayuda.hidden;
  btn.oy.click(); els["#lin-ayuda-cerrar"].oy.click(); res.ayuda_cerrar = ayuda.hidden;
  // foco: entra en el cuadro al abrir, vuelve al botón al cerrar, y Escape cierra aunque se escriba en un campo
  focos.length = 0;
  btn.oy.click(); res.foco_abre = focos.slice();
  focos.length = 0;
  tecla("Escape", { target: new HTMLElement(true) }); res.foco_escape_en_campo = [ayuda.hidden, focos.slice()];
  // la línea nunca pasa de lo que cabe: ventana de 700, cabecera de 60 → 700 - 60 - 206 = 434 px en el CSS, lo elegido se guarda
  run(`L.total = 0`);
  window.innerHeight = 700; els[".cabeza"] = new El(); els[".cabeza"].offsetHeight = 60;
  const css = {}; els["#p-linea"] = new El(); els["#p-linea"].style = { setProperty: (k, v) => { css[k] = v; }, removeProperty: k => { delete css[k]; } };
  const r1 = run(`aplicarPaneles({ linea: 900 }, false)`); res.tope = [css["--p-linea"], r1.linea, run(`PAN.linea`)];
  run(`aplicarPaneles({ linea: 300 }, false)`); res.tope_cabe = css["--p-linea"];
  window.innerHeight = 300; run(`aplicarPaneles({}, false)`); res.tope_minimo = css["--p-linea"];
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _distribucion():
    import json
    r = subprocess.run([NODE, "-e", ARNES_DISTRIBUCION, "--", "web", JS], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


def _arbol_html(texto):
    """El index.html como árbol mínimo: cada nodo es {tag, attrs, hijos, texto}."""
    from html.parser import HTMLParser
    VACIOS = {"meta", "link", "input", "img", "br", "hr", "source"}

    class P(HTMLParser):
        def __init__(self):
            super().__init__()
            self.raiz = {"tag": "#raiz", "attrs": {}, "hijos": [], "texto": ""}
            self.pila = [self.raiz]

        def handle_starttag(self, tag, attrs):
            n = {"tag": tag, "attrs": dict(attrs), "hijos": [], "texto": ""}
            self.pila[-1]["hijos"].append(n)
            if tag not in VACIOS:
                self.pila.append(n)

        def handle_endtag(self, tag):
            if tag in VACIOS:
                return
            for i in range(len(self.pila) - 1, 0, -1):
                if self.pila[i]["tag"] == tag:
                    del self.pila[i:]
                    return

        def handle_data(self, d):
            for n in self.pila:
                n["texto"] += d

    p = P()
    p.feed(texto)
    return p.raiz


def _buscar(n, pred):
    if pred(n):
        yield n
    for h in n["hijos"]:
        yield from _buscar(h, pred)


def _clases(n):
    return (n["attrs"].get("class") or "").split()


@unittest.skipUnless(NODE, "no hay node")
class TestDistribucionLinea(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _distribucion()
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            cls.html = f.read()
        with open(os.path.join(WEB, "estudio.css"), encoding="utf-8") as f:
            cls.css = f.read()
        cls.arbol = _arbol_html(cls.html)
        cls.linea = next(_buscar(cls.arbol, lambda n: n["attrs"].get("id") == "p-linea"))

    def _id(self, i):
        return next(_buscar(self.linea, lambda n: n["attrs"].get("id") == i), None)

    def test_guardar_fotograma(self):
        self.assertEqual(self.r["fotograma"], {
            "peticiones": [["/api/fotograma_guardar", 12.4]], "durante": [True, "Guardando el fotograma…"],
            "despues": [False, "Guardado: /m/T/Fotogramas/T 0m12s10.jpg"], "fallo": [False, "no encuentro el vídeo", True]})

    def test_barra_de_estado_oculta_sin_mensaje(self):
        r = self.r
        barra = self._id("lin-barra")
        self.assertIn("barra", _clases(barra))
        self.assertIn("hidden", barra["attrs"])                       # nace oculta
        self.assertIs(r["barra_vacia"], True)
        self.assertIs(r["barra_cargando"], False)
        self.assertIs(r["barra_otra_vez_vacia"], True)
        self.assertEqual(r["barra_error"], [False, True])
        self.assertEqual(r["barra_con_errores"], [False, 1])
        self.assertIs(r["barra_sin_errores"], True)

    def test_transporte_una_fila(self):
        r = self.r
        self.assertEqual(r["tiempo"], "0:23,3 / 6:31,5")
        self.assertEqual(r["actual"], ["Día 1 · GX011193.MP4 · apertura sin música"] * 2)
        self.assertEqual(r["actual_vacio"], ["", ""])
        controles = next(_buscar(self.linea, lambda n: "lin-controles" in _clases(n)))
        hijos = [h for h in controles["hijos"]]
        self.assertEqual(len(hijos), 3)                                # tiempo · botones · segmento y ayuda
        ids = [i["attrs"].get("id") for h in hijos for i in _buscar(h, lambda n: "id" in n["attrs"])]
        self.assertEqual(ids, ["lin-tiempo", "lin-inicio", "lin-anterior", "lin-play", "lin-siguiente", "lin-fin", "lin-repetir",
                               "lin-aviso", "lin-actual", "lin-fotograma", "lin-ayuda-btn"])
        self.assertRegex(self.css, r"\.lin-controles\s*\{[^}]*height:\s*36px")

    def test_pantalla_sin_formula_de_alto(self):
        self.assertNotIn("100vh - var(--alto-cabeza, 120px) - 420px", self.css)
        self.assertRegex(self.css, r"\.lin-pantalla\s*\{[^}]*flex:\s*1 1 0")
        self.assertRegex(self.css, r"#p-linea(?::not\(\[hidden\]\))?\s*\{[^}]*display:\s*grid")
        self.assertRegex(self.css, r"#p-linea(?::not\(\[hidden\]\))?\s*\{[^}]*--alto-cabeza")

    def test_el_pie_tiene_capa_propia_para_que_el_video_no_parpadee(self):
        """La línea de tiempo se actualiza en cada fotograma. Sin capa propia para el pie, WebKitGTK intercala fotogramas
        viejos del vídeo del visor (medido en la app: ~10 por 40 s sin la capa, 0-2 con ella)."""
        self.assertRegex(self.css, r"\.lin-pie\s*\{[^}]*will-change:\s*transform")
        # y el de detrás sigue pintándose (sin hidden/visibility): ocultarlo devolvía los fotogramas negros del cambio
        self.assertNotRegex(self.css, r"\.lin-pantalla video[^{]*\{[^}]*(visibility:\s*hidden|display:\s*none)")

    def test_lo_que_se_mueve_sonando_va_en_capa_propia(self):
        """Cabezal, clip activo y medidor: solo `transform` y con capa, para no repintar el pie en cada fotograma (medido: con
        left, clases y height, del 25 al 50 % de los fotogramas a más de 60 ms; con esto, menos del 4 %)."""
        for sel in (r"\.tl-cabezal", r"\.tl-activo", r"\.tl-med-barra i"):
            self.assertRegex(self.css, sel + r" \{[^}]*will-change: transform", sel)
        self.assertNotRegex(self.css, r"\.tl-clip[\w.]*\.activo")       # el clip activo no cambia de clase
        with open(os.path.join(WEB, "estudio.js"), encoding="utf-8") as f:
            ancho = re.search(r"const ANCHO_LAMINA = (\d+);", f.read()).group(1)
        self.assertRegex(self.css, r"\.tl-activo \{[^}]*width: %spx" % ancho)        # la escala del JS cuenta con ese ancho
        self.assertGreaterEqual(int(ancho), 100)                                      # con 1 px, el redondeo de pantalla se multiplica
        self.assertRegex(self.css, r"\.tl-clip \{[^}]*content-visibility: auto")     # los bloques fuera de la vista, gratis

    def test_sin_nota_de_atajos_y_boton_ayuda(self):
        r = self.r
        visor = next(_buscar(self.linea, lambda n: "lin-visor" in _clases(n)))
        self.assertEqual([n for n in _buscar(visor, lambda n: "nota" in _clases(n))], [])
        self.assertNotIn("clic o arrastrar en la línea: mover el cabezal ·", self.html)
        btn = self._id("lin-ayuda-btn")
        self.assertEqual(btn["texto"].strip(), "?")
        dlg = self._id("lin-ayuda")
        self.assertEqual(dlg["attrs"].get("role"), "dialog")
        self.assertIn("hidden", dlg["attrs"])
        self.assertIsNotNone(self._id("lin-ayuda-lista"))               # la lista se genera desde el registro (TestOrdenes)
        self.assertIs(r["ayuda_inicial"], True)
        self.assertEqual(r["ayuda_abierta"], [False, "true"])
        self.assertEqual(r["ayuda_escape"], [True, "false"])
        self.assertIs(r["ayuda_alterna"], True)                        # dos clics: abre y vuelve a cerrar
        self.assertIs(r["ayuda_cerrar"], True)
        self.assertEqual(r["foco_abre"], ["#lin-ayuda-cerrar"])
        self.assertEqual(r["foco_escape_en_campo"], [True, ["#lin-ayuda-btn"]])

    def test_la_linea_no_pasa_de_lo_que_cabe(self):
        r = self.r
        self.assertEqual(r["tope"], ["434px", 900, 900])        # solo se acorta el CSS, no lo elegido
        self.assertEqual(r["tope_cabe"], "300px")
        self.assertEqual(r["tope_minimo"], "140px")             # ni por debajo del mínimo
        self.assertRegex(self.css, r"\.lin-pie\s*\{[^}]*max-height:\s*calc\(100vh - var\(--alto-cabeza, 0px\) - 206px\)")

    def test_ancho_minimo_y_transporte_estrecho(self):
        self.assertIn("body { min-width: 1000px; }", self.css)       # en todas las pestañas: el portátil deja 1153 px
        self.assertRegex(self.css, r"\.lin-controles\s*\{[^}]*minmax\(28px, 1fr\)")
        self.assertRegex(self.css, r"@container \(max-width: 480px\)\s*\{[^}]*\.lin-actual\s*\{\s*display:\s*none")
        self.assertRegex(self.css, r"\.lin-visor\s*\{[^}]*container-type:\s*inline-size")

    def test_barra_linea_agrupada(self):
        herr = next(_buscar(self.linea, lambda n: "tl-herramientas" in _clases(n)))
        grupos = [h for h in herr["hijos"] if "grupo" in _clases(h)]
        self.assertEqual(len(grupos), 4)
        ids = [[n["attrs"]["id"] for n in _buscar(g, lambda n: "id" in n["attrs"] and n["tag"] in ("button", "select", "input", "span"))]
               for g in grupos]
        self.assertEqual(ids[0], ["tl-cajon", "tl-marcadores"])
        self.assertEqual(ids[1], ["lin-deshacer", "lin-rehacer", "tl-versiones", "lin-recargar"])
        self.assertEqual(ids[3], ["tl-menos", "tl-zoom", "tl-mas", "tl-ajustar"])
        self.assertEqual(ids[2][0], "tl-seguir")
        self.assertIn("tl-calidad", ids[2])
        barra = self._id("lin-barra")
        self.assertIsNone(next(_buscar(barra, lambda n: n["attrs"].get("id") == "lin-recargar"), None))
        self.assertRegex(self.css, r"\.tl-herramientas\s*\{[^}]*flex-wrap:\s*wrap")
        self.assertRegex(self.css, r"\.tl-herramientas \.grupo\s*\{[^}]*flex-wrap:\s*nowrap")
        self.assertRegex(self.css, r"\.tl-herramientas \.grupo \+ \.grupo[^{]*\{[^}]*border-left:\s*1px solid var\(--hilo-f\)")

    def test_paneles_siguen_funcionando(self):
        # los divisores y sus tamaños siguen en su sitio; lo demás lo prueban TestSeleccionYPanelClaude
        for i in ("div-izq", "div-claude", "div-linea"):
            self.assertIsNotNone(self._id(i), i)
        self.assertIsNotNone(next(_buscar(self.linea, lambda n: "lin-d1" in _clases(n)), None))
        self.assertRegex(self.css, r"var\(--p-linea")


# --- registro de órdenes y transporte de la Línea ----------------------------------------------------------------------

ARNES_ORDENES = r"""
const fs = require("fs"), vm = require("vm");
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
class El {
  constructor() { this.children = []; this.dataset = {}; this.oy = {}; this.hidden = false; this._t = ""; this.attrs = {}; this.title = "";
    this.className = ""; this.style = { setProperty() {}, removeProperty() {} };
    const cl = new Set(); this.classList = { add: c => cl.add(c), remove: c => cl.delete(c), contains: c => cl.has(c), toggle() {} }; }
  set textContent(v) { this._t = String(v); this.children = []; }
  get textContent() { return this._t + this.children.map(c => typeof c === "string" ? c : c.textContent).join(""); }
  append(...c) { this.children.push(...c); }
  addEventListener(t, f) { this.oy[t] = f; }
  setAttribute(k, v) { this.attrs[k] = String(v); this["_a_" + k] = (this["_a_" + k] || 0) + 1; }
  focus() {}
  pause() { this.paused = true; }
  play() { this.paused = false; return Promise.resolve(); }
  removeAttribute() {}
  get paused() { return this._p !== false; }
  set paused(v) { this._p = v; }
}
const els = {}, teclas = [];
const document = U();
document.querySelector = sel => els[sel] || (els[sel] = new El());
document.createElement = () => new El();
document.addEventListener = (tipo, f) => { if (tipo === "keydown") teclas.push(f); };
const window = U(); window.addEventListener = () => {}; window.__TAURI__ = undefined; window.innerHeight = 0;
// un `matches` que evalúa de verdad el selector (solo «etiqueta» y «etiqueta:not([type=x])», separados por comas)
class HTMLElement { constructor(tag, type, propio, deslizador) { this.tag = tag; this.type = type; this.isContentEditable = false; this.propio = !!propio; this.deslizador = !!deslizador; }
  matches(sel) { return sel.split(",").some(p => { const m = /^\s*(\w+)(?::not\(\[type=(\w+)\]\))?\s*$/.exec(p);
    return !!m && m[1] === this.tag && !(m[2] && this.type === m[2]); }); }
  closest(sel) { return (this.propio && sel.includes("separator")) || (this.deslizador && sel.includes('role="slider"')) ? this : null; } }
async function fetch() { return { status: 200, json: async () => ({}) }; }
let ahora = 1000;
const ctx = vm.createContext({
  HTMLElement, document, window, localStorage: { getItem: () => null, setItem: () => {} }, location: { hash: "" }, fetch, URLSearchParams,
  confirm: () => true, setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0,
  cancelAnimationFrame: () => {}, console, performance: { now: () => ahora }, Date, Math, JSON, Promise, Map, Set, Array, Object, Number, String,
  Infinity, Symbol, decodeURIComponent, encodeURIComponent, RegExp, Error,
});
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"), ctx);
const run = code => vm.runInContext(code, ctx);
const esperar = () => new Promise(r => setImmediate(r));
const tecla = (key, extra = {}) => { const ev = { key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, target: null, hechos: 0,
  preventDefault() { this.hechos++; }, stopPropagation() { this.parado = true; }, parado: false, ...extra }; for (const f of teclas) f(ev); return ev; };
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const res = {};
  // el registro
  res.ordenes = run(`ORDENES.map(o => [o.id, o.zona, o.teclas])`);
  const dup = codigo => { try { run(codigo); return null; } catch (e) { return String(e.message); } };
  res.dup_tecla = dup(`registrar({ id: "x1", zona: "linea", texto: "x", teclas: ["Espacio"], hacer() {} })`);
  res.dup_id = dup(`registrar({ id: "reproducir", zona: "global", texto: "x", teclas: [], hacer() {} })`);
  res.otra_zona = dup(`registrar({ id: "x2", zona: "global", texto: "x", teclas: ["Espacio"], hacer() {} })`);
  run(`ORDENES.pop()`);
  // títulos y aria-label
  run(`instalarAyudaLinea()`);
  res.titulos = ["inicio", "anterior", "play", "siguiente", "fin", "repetir"].map(i => els["#lin-" + i].title);
  res.atajoDe = [run(`atajoDe("corte_siguiente")`), run(`atajoDe("nada")`)];
  res.ayuda = els["#lin-ayuda-lista"].children.map(li => li.textContent);
  // despacho y campos
  run(`st.pestana = "linea"; L.total = 100; L.t = 10; L.jugando = false; L.items = []`);
  res.campos = {};
  const objetivos = { boton: new HTMLElement("button"), texto: new HTMLElement("input", "text"), checkbox: new HTMLElement("input", "checkbox"),
    textarea: new HTMLElement("textarea"), select: new HTMLElement("select"), ce: Object.assign(new HTMLElement("div"), { isContentEditable: true }) };
  for (const [k, target] of Object.entries(objetivos)) { run(`L.t = 10`); tecla("ArrowRight", { target }); res.campos[k] = run(`L.t`); }
  // un separador (divisor): ↑ no mueve el cabezal y el evento no se consume (llega al manejador del divisor)
  run(`L.t = 10`); const sep = tecla("ArrowUp", { target: new HTMLElement("div", null, true) });
  res.separador = [run(`L.t`), sep.hechos, sep.parado];
  run(`st.pestana = "fotos"; L.t = 10`); tecla("ArrowRight"); res.otra_pestana = run(`L.t`);
  run(`st.pestana = "linea"; L.t = 10`); tecla("ArrowRight", { ctrlKey: true }); res.con_ctrl = run(`L.t`);
  const ev = tecla("ArrowLeft"); res.flecha = [run(`L.t`), ev.hechos];
  // un asa del panel Fragmento con el foco: solo ← → Inicio Fin son suyas; Espacio y Ctrl+Z siguen siendo de la Línea
  const asa = new HTMLElement("div", null, false, true);
  res.asa = {};
  for (const k of ["ArrowRight", "ArrowLeft", "Home", "End"]) { run(`L.t = 10`); const e2 = tecla(k, { target: asa }); res.asa[k] = [run(`L.t`), e2.hechos, e2.parado]; }
  run(`L.t = 10; L.jugando = false`); const esp = tecla(" ", { target: asa }); res.asa.espacio = [run(`L.jugando`), esp.hechos]; tecla(" ");
  const cz = tecla("z", { ctrlKey: true, target: asa }); res.asa.ctrl_z = cz.hechos;
  run(`L.pila.hay_rehacer = true`);
  const czs = tecla("z", { ctrlKey: true, shiftKey: true, target: asa }); res.asa.ctrl_mayus_z = czs.hechos;
  run(`L.t = 10; L.jugando = false`);
  // montaje de prueba: dos segmentos, el primero con tres clips (0-4, 4-9, 9-12) y el segundo con dos (12-20, 20-30)
  run(`(() => {
    const s1 = { id: "a", inicio_s: 0, duracion_s: 12 }, s2 = { id: "b", inicio_s: 12, duracion_s: 18 };
    L.items = [[s1, 0, 4], [s1, 4, 9], [s1, 9, 12], [s2, 12, 20], [s2, 20, 30]].map(([seg, ini, fin], k) => ({ seg, ini, fin, tipo: "foto", foto: {}, clave: "c" + k }));
    L.total = 30; L.t = 5; L.jugando = false; st.pestana = "linea";
  })()`);
  const en = (t, k) => { run(`L.t = ${t}`); tecla(k); return run(`L.t`); };
  res.cortes = {
    sig_1: en(5, "ArrowDown"), sig_2: en(9, "ArrowDown"), sig_ultimo: en(10, "ArrowDown"),
    ant_1: en(10, "ArrowUp"), ant_2: en(9, "ArrowUp"), ant_primero: en(2, "ArrowUp"), ant_primero_en_corte: en(4, "ArrowUp"),
    sig_seg2: en(13, "ArrowDown"), ant_seg2: en(25, "ArrowUp"), ant_seg2_primero: en(15, "ArrowUp"),
    inicio: en(10, "Home"), inicio_seg2: en(25, "Home"), fin: en(5, "End"), fin_seg2: en(13, "End"),
  };
  // los botones llaman a las mismas órdenes
  run(`L.t = 5`); els["#lin-siguiente"].oy.click(); res.boton_siguiente = run(`L.t`);
  els["#lin-inicio"].oy.click(); res.boton_inicio = run(`L.t`);
  // ▶/⏸: cambia al reproducir y no se toca el DOM en cada fotograma
  const play = els["#lin-play"];
  run(`L.t = 0; L.iconoJugando = undefined; pintarLinea()`);
  res.play_inicial = [play.dataset.estado, play.attrs["aria-label"]];
  tecla(" "); res.play_jugando = [run(`L.jugando`), play.dataset.estado, play.attrs["aria-label"]];
  const n0 = play._a_aria_label || play["_a_aria-label"];
  for (let i = 0; i < 20; i++) { ahora += 16; run(`pintarLinea()`); }
  res.play_sin_tocar = (play["_a_aria-label"] === n0);
  tecla(" "); res.play_pausa = [run(`L.jugando`), play.dataset.estado, play.attrs["aria-label"]];
  res.repetir = els["#lin-repetir"].title;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _ordenes():
    import json
    r = subprocess.run([NODE, "-e", ARNES_ORDENES, "--", JS], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestOrdenes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _ordenes()

    def test_registro_sin_teclas_duplicadas_por_zona(self):
        r = self.r
        self.assertEqual([o[0] for o in r["ordenes"]], ["reproducir", "atras5", "adelante5", "corte_anterior", "corte_siguiente",
                                                         "inicio_segmento", "fin_segmento", "deshacer", "rehacer", "herramienta_seleccion", "herramienta_recorte",
                                                         "herramienta_cuchilla", "marcar_entrada", "marcar_salida", "elegir_segmento", "quitar_marcas", "guardar_fotograma", "alternar_bucle",
                                                         "plegar_izq", "plegar_linea", "plegar_claude", "solo_visor"])
        self.assertEqual([o[2][0] for o in r["ordenes"] if o[2]], ["Espacio", "←", "→", "↑", "↓", "Inicio", "Fin", "Ctrl+Z", "Ctrl+Mayús+Z", "V", "T", "C", "I", "O", "Ctrl+A", "Alt+X", "Ctrl+Alt+F",
                                                                      "Ctrl+Alt+I", "Ctrl+Alt+L", "Ctrl+Alt+C", "Ctrl+Alt+V"])
        self.assertIn("ya es de reproducir", r["dup_tecla"])
        self.assertIn("repetida", r["dup_id"])
        self.assertIsNone(r["otra_zona"])                              # misma tecla en otra zona sí se admite

    def test_atajos_no_actuan_en_campos(self):
        r = self.r
        # el selector se evalúa de verdad: fuera de un campo (botón) y en un checkbox sí actúa; en input de texto, textarea,
        # select y contenteditable no
        self.assertEqual(r["campos"], {"boton": 15, "checkbox": 15, "texto": 10, "textarea": 10, "select": 10, "ce": 10})
        self.assertEqual(r["separador"], [10, 0, False])               # el divisor se queda con sus flechas: ni se mueve ni se consume
        self.assertEqual(r["otra_pestana"], 10)                        # la zona «linea» solo con la pestaña Línea visible
        self.assertEqual(r["con_ctrl"], 10)                            # Ctrl+→ no es →
        self.assertEqual(r["flecha"], [5, 1])                          # y la orden hecha cancela el comportamiento del navegador
        for k in ("ArrowRight", "ArrowLeft", "Home", "End"):
            self.assertEqual(r["asa"][k], [10, 0, False], k)           # con el foco en un asa, sus teclas (← → Inicio Fin) no mueven el cabezal ni se consumen
        self.assertEqual(r["asa"]["espacio"], [True, 1])               # pero Espacio sigue reproduciendo,
        self.assertGreaterEqual(r["asa"]["ctrl_z"], 1)                 # Ctrl+Z deshace
        self.assertGreaterEqual(r["asa"]["ctrl_mayus_z"], 1)           # y Ctrl+Mayús+Z rehace

    def test_title_sale_del_registro(self):
        r = self.r
        self.assertEqual(r["titulos"][:5], ["Inicio del segmento (Inicio)", "Corte anterior (↑)", "Reproducir o parar (Espacio)",
                                            "Corte siguiente (↓)", "Fin del segmento (Fin)"])
        self.assertEqual(r["atajoDe"], ["↓", ""])
        self.assertIn("Repetir entre marcas", r["repetir"])

    def test_ayuda_listada_desde_el_registro(self):
        ayuda = self.r["ayuda"]
        self.assertEqual(len(ayuda), 23)                               # 21 órdenes con tecla + los dos gestos con el ratón
        for fila in ("Espacio Reproducir o parar", "← 5 s atrás", "→ 5 s adelante", "↑ Corte anterior", "↓ Corte siguiente",
                     "Inicio Inicio del segmento", "Fin Fin del segmento", "Ctrl+Z Deshacer el último cambio", "V Herramienta Selección", "T Herramienta Recorte",
                     "C Herramienta Cuchilla"):
            self.assertIn(fila, ayuda)
        self.assertTrue(any("Ctrl + rueda" in f for f in ayuda))

    def test_corte_siguiente_y_anterior(self):
        c = self.r["cortes"]
        self.assertEqual([c["sig_1"], c["sig_2"]], [9, 12 - 1e-3])     # en el último clip, ↓ va al final del segmento
        self.assertEqual(c["sig_ultimo"], 12 - 1e-3)
        self.assertEqual([c["ant_1"], c["ant_2"]], [9, 4])
        self.assertEqual([c["ant_primero"], c["ant_primero_en_corte"]], [0, 0])   # en el primer clip, ↑ va al inicio del segmento
        self.assertEqual([c["sig_seg2"], c["ant_seg2"], c["ant_seg2_primero"]], [20, 20, 12])   # el corte es del segmento que suena

    def test_inicio_y_fin_de_segmento(self):
        c = self.r["cortes"]
        self.assertEqual([c["inicio"], c["inicio_seg2"]], [0, 12])
        self.assertEqual([c["fin"], c["fin_seg2"]], [12 - 1e-3, 30 - 1e-3])
        self.assertEqual([self.r["boton_siguiente"], self.r["boton_inicio"]], [9, 0])


@unittest.skipUnless(NODE, "no hay node")
class TestTransporteLinea(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _ordenes()
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            cls.html = f.read()
        with open(os.path.join(WEB, "estudio.css"), encoding="utf-8") as f:
            cls.css = f.read()

    def test_play_cambia_a_pausa(self):
        r = self.r
        self.assertEqual(r["play_inicial"], ["play", "Reproducir"])
        self.assertEqual(r["play_jugando"], [True, "pausa", "Pausar"])
        self.assertIs(r["play_sin_tocar"], True)                       # veinte fotogramas sin tocar el DOM
        self.assertEqual(r["play_pausa"], [False, "play", "Reproducir"])

    def test_botones_con_svg_y_aria(self):
        for i, etiqueta in (("lin-inicio", "Inicio del segmento"), ("lin-anterior", "Corte anterior"), ("lin-play", "Reproducir"),
                            ("lin-siguiente", "Corte siguiente"), ("lin-fin", "Fin del segmento"), ("lin-repetir", "Repetir entre marcas")):
            m = re.search(r'<button id="%s"[^>]*>(.*?)</button>' % i, self.html, re.S)
            self.assertIsNotNone(m, i)
            self.assertIn('aria-label="%s"' % etiqueta, m.group(0))
            self.assertIn('fill="currentColor"' if i != "lin-repetir" else 'stroke="currentColor"', m.group(1))
        self.assertRegex(self.html, r'<button id="lin-repetir"[^>]*\bdisabled\b')       # sin marcas: la Tarea 5 lo activa
        self.assertLess(self.html.index('src="ordenes.js"'), self.html.index('src="estudio.js"'))
        self.assertRegex(self.css, r"will-change:\s*transform")                          # el arreglo del parpadeo sigue ahí


# --- la columna de herramientas y la Cuchilla (fase B, Tarea 3) -----------------------------------------------------

_PRELUDIO_HERR = (ARNES_EDICION.split("(async () => {")[0]
    .replace("localStorage: { getItem: () => null, setItem: () => {} }",
             "localStorage: { getItem: k => (k in almacen ? almacen[k] : null), setItem: (k, v) => { almacen[k] = v; } }")
    .replace("const fetches = [],", "const almacen = {};\nconst fetches = [],")
    .replace("els[\"#tl-scroll\"].scrollLeft = 0;", "els[\"#tl-scroll\"].scrollLeft = 0;\nels[\".tl-p-video\"].getBoundingClientRect = () => { cuentaRect++; return { top: 0, bottom: 40 }; };")
    .replace("const fetches = [],", "let cuentaRect = 0;\nconst fetches = [],", 1)
    .replace('JS_PLACEHOLDER', ''))

ARNES_HERR = _PRELUDIO_HERR + r"""
const A = "d1/A.mp4@20.0";
const rectSc = els["#tl-scroll"].getBoundingClientRect;
els["#tl-scroll"].getBoundingClientRect = () => { cuentaRect++; return rectSc(); };
const capaC = () => { const v = els[".tl-p-video"].children.filter(c => !c.quitado); return v[v.length - 1]; };
const tecla = k => { let pv = false; for (const f of teclas) f({ key: k, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, target: null, preventDefault() { pv = true; }, stopPropagation() {} }); return pv; };
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const res = {};
  run(`buscarLinea = () => {}; pintarPista = () => {}; pintarListaSegmentos = () => {}; pintarFichas = () => {};`);
  run(`st.pestana = "linea"; st.proyecto = { titulo: "P" }; L.pps = 10;`);
  await cargar(["A", "B", "C"]);

  // --- recordar ---
  res.inicial = run(`L.herbramienta`) ?? run(`L.herramienta`);
  run(`fijarHerramienta("recorte")`);
  res.guardada = almacen["estudio.herramienta"];
  almacen["estudio.herramienta"] = "cuchilla"; res.leida = run(`leerHerramienta()`);
  almacen["estudio.herramienta"] = "cosa"; res.leida_mala = run(`leerHerramienta()`);
  run(`fijarHerramienta("nada")`); res.tras_invalida = run(`L.herramienta`);

  // --- V, T y C ---
  res.teclas = ["c", "t", "v", "C"].map(k => { const pv = tecla(k); return [k, run(`L.herramienta`), pv]; });
  res.dataset = els["#tl-scroll"].dataset.herramienta;

  // --- Recorte: la mitad izquierda es la entrada; la derecha, la salida ---
  tecla("t");
  run(`EDL.gesto = null`);
  fetches.length = 0; rafs.length = 0;
  datosLinea = linea(["A", "B", "C"], { trozo_entrada_s: 22 });
  respEditar = { status: 200, d: { lote: "L2", cambios: [{ ref_antes: A, ref: "d1/A.mp4@22.0" }] } };
  abajo("d1#0", X(1));
  res.rec_izq_gesto = run(`[EDL.gesto.tipo, EDL.gesto.lado]`);
  mover(X(1) + 20); fotograma(); res.rec_tabla = run(`!!EDL.gesto.tabla`);
  await soltar(X(1) + 20);
  res.rec_izq = editar();
  await cargar(["A", "B", "C"]); fetches.length = 0;
  datosLinea = linea(["A", "B", "C"]);
  respEditar = { status: 200, d: { lote: "L3", cambios: [{ ref_antes: A, ref: A }] } };
  abajo("d1#0", X(3)); res.rec_der_gesto = run(`[EDL.gesto.tipo, EDL.gesto.lado]`);
  mover(X(3) + 25); fotograma(); await soltar(X(3) + 25);
  res.rec_der = editar();
  // Recorte: el tercio del centro desliza el contenido (tirar a la derecha enseña lo de antes) y el corte entre dos clips se mueve
  await cargar(["A", "B", "C"], { duracion_clip_s: 36, velocidad: 2 }); fetches.length = 0;
  respEditar = { status: 200, d: { lote: "L4", cambios: [{ ref_antes: A, ref: "d1/A.mp4@18.0" }] } };
  const va = els["#lin-va"], vb = els["#lin-vb"];
  abajo("d1#0", X(2)); res.des_gesto = run(`EDL.gesto.tipo`);
  mover(X(2) + 10); fotograma();
  res.des_limites = run(`[EDL.gesto.min, EDL.gesto.max]`);
  res.des_etq = run(`EDL.capa.etq.textContent`);
  await soltar(X(2) + 10); res.des = editar();
  await cargar(["A", "B", "C"], { duracion_clip_s: 30 }); fetches.length = 0;
  respEditar = { status: 200, d: { lote: "L5", cambios: [] } };
  abajo("d1#0", X(4) - 1, "der"); res.rod_gesto = run(`EDL.gesto.tipo`);
  mover(X(4) - 1 - 17); fotograma();
  res.rod_cortes = run(`EDL.gesto.cortes`);
  await soltar(X(4) - 1 - 17); res.rod = editar();
  // el último clip no tiene vecino: su borde recorta
  await cargar(["A", "B", "C"]); abajo("d1#2", run(`100 + x_(L.items[2].fin)`) - 1, "der"); res.rod_ultimo = run(`EDL.gesto.tipo`);
  run(`edicionCancelar(); L.arrastrando = false`);
  // el tiempo del clip a otra velocidad
  res.tiempos = run(`[segundoDe({ ini: 10, toma: { entrada_s: 5, velocidad: 2 } }, 11.5), largoDe({ entrada_s: 1, salida_s: 5, velocidad: 0.5 }),
    tiempoVideo({ currentTime: 3, _vel: 2, _desde: 4 }), tiempoVideo({ currentTime: 3, _desde: 4 })]`);
  res.ritmo = run(`(() => { const v = { currentTime: 0, playbackRate: 1, _vel: 1, _desde: 0 }; ponerRitmo(v, { velocidad: 2 }); const a = v.playbackRate;
    v._vel = 2; ponerRitmo(v, { velocidad: 2 }); llevarVideo(v, 9); return [a, v.playbackRate, v.currentTime]; })()`);
  res.fundido_rapido = run(`volumenToma({ ancla: "apertura", entrada_s: 0, salida_s: 8, velocidad: 2, fundido_entrada_s: 1 }, 1)`);
  // Selección: la mitad izquierda sin asa mueve, no recorta
  tecla("v"); await cargar(["A", "B", "C"]); fetches.length = 0;
  abajo("d1#0", X(1)); res.sel_gesto = run(`EDL.gesto.tipo`); run(`edicionCancelar(); L.arrastrando = false`);

  // --- Cuchilla: dividir con en_s ajustado al compás (los compases están cada 2 s; A es 0–4 s del tramo, entrada 20) ---
  tecla("c"); await cargar(["A", "B", "C"]); fetches.length = 0;
  const A2 = "d1/A.mp4@22.0";
  const partido = () => { const d = linea(["A", "B", "C"]); const a = d.segmentos[0].tomas[0], a2 = { ...a, trozo_entrada_s: 22, entrada_s: 22, t_segmento_s: 2 };
    a.salida_s = 22; a.compases = 1; a2.compases = 1; d.segmentos[0].tomas.splice(1, 0, a2); return d; };
  datosLinea = partido();
  respEditar = { status: 200, d: { lote: "L4", cambios: [{ ref_antes: A, ref: A }, { ref_antes: null, ref: A2 }] } };
  const g = abajo("d1#0", X(2.9)); await pausa();
  res.cuchilla = editar(); res.cuchilla_lineas = lineas();
  res.cuchilla_sel_ref = run(`L.items.filter(x => L.seleccion.has(x.clave)).map(refDe)`);
  res.cuchilla_sin_gesto = run(`EDL.gesto`) === null;

  // --- Mayús: sin ajuste ---
  await cargar(["A", "B", "C"]); fetches.length = 0;
  datosLinea = partido();
  abajo("d1#0", X(2.9), null, { shiftKey: true }); await pausa();
  res.mayus = editar();
  res.mayus_sel = run(`L.seleccion.size`);

  // --- el origen es toma.entrada_s (la toma va centrada en el trozo), no trozo_entrada_s ---
  await cargar(["A", "B", "C"]); fetches.length = 0;
  run(`L.items[0].toma.entrada_s = 21`);
  abajo("d1#0", X(2.9), null, { shiftKey: true }); await pausa();
  res.centrada = editar();
  // --- una foto no se divide, ni se elige ni se mueve ---
  await cargar(["A", "B", "C"]); fetches.length = 0; run(`limpiarSeleccion()`);
  run(`L.items[1].tipo = "foto"; L.items[1].foto = { archivo: "f.jpg" }`);
  abajo("d1#1", X(5));
  res.foto = { gesto: run(`EDL.gesto`), sel: sel(), texto: els["#lin-estado"].textContent, error: els["#lin-estado"].cl.has("error") };
  mover(X(9)); await soltar(X(9)); res.foto_editar = editar().length;

  // --- rechazo: se muestra el mensaje del motor tal cual y no se recarga ---
  await cargar(["A", "B", "C"]); fetches.length = 0;
  respEditar = { status: 400, d: { errores: ["d1/A.mp4@20.0: cada mitad necesita al menos 2,0 s"] } };
  abajo("d1#0", X(3.9)); await pausa();
  res.rechazo = { texto: els["#lin-estado"].textContent, error: els["#lin-estado"].cl.has("error"), lineas: lineas(), editar: editar().length };

  // --- pointermove: ni API ni layout ni recorrer la línea; un solo repintado por fotograma ---
  run(`quitarCuchilla()`);
  await cargar(["A", "B", "C"]); fetches.length = 0; rafs.length = 0; run(`EDL.pinturas = 0`);
  for (let i = 0; i < 50; i++) mover(X(1) + i * 0.1);
  res.mov_rafs = rafs.length; res.mov_pinturas_antes = run(`EDL.pinturas`);
  fotograma();                                                          // aquí se prepara la capa (una sola medida)
  res.mov_linea = [capaC().children[0].style.left, capaC().children[0].style.display];
  cuentaRect = 0; fetches.length = 0;
  const cuenta = { filter: 0, refDe: 0 };
  ctx.__cuenta = cuenta;
  run(`(() => { const o = refDe; refDe = (...a) => { __cuenta.refDe++; return o(...a); };
    L.items.filter = function (...a) { __cuenta.filter++; return Array.prototype.filter.apply(this, a); }; })()`);
  for (let i = 0; i < 50; i++) mover(i < 49 ? X(2.9) + i * 0.1 : X(2.9), { shiftKey: i === 49 });
  res.mov2_rafs = rafs.length;
  fotograma();
  res.mov2 = { rect: cuentaRect, fetches: fetches.length, filter: cuenta.filter, refDe: cuenta.refDe, pinturas: run(`EDL.pinturas`),
               capas: els[".tl-p-video"].children.filter(c => !c.quitado).length, left: capaC().children[0].style.left };
  mover(X(20)); fotograma();                                            // fuera de todo clip: la línea se oculta
  res.fuera = capaC().children[0].style.display;
  for (const f of escuchas.pointerleave || []) f({});
  res.salir = els[".tl-p-video"].children.filter(c => !c.quitado).length === 0;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _herramientas():
    import json
    r = subprocess.run([NODE, "-e", ARNES_HERR, "--", JS + "|" + JS_EDICION], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestHerramientas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _herramientas()
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            cls.html = f.read()
        with open(os.path.join(WEB, "estudio.css"), encoding="utf-8") as f:
            cls.css = f.read()

    def test_herramienta_se_recuerda(self):
        r = self.r
        self.assertEqual(r["inicial"], "seleccion")
        self.assertEqual(r["guardada"], "recorte")
        self.assertEqual((r["leida"], r["leida_mala"], r["tras_invalida"]), ("cuchilla", "seleccion", "recorte"))

    def test_v_t_c_cambian_herramienta(self):
        r = self.r
        self.assertEqual(r["teclas"], [["c", "cuchilla", True], ["t", "recorte", True], ["v", "seleccion", True], ["C", "cuchilla", True]])
        self.assertEqual(r["dataset"], "cuchilla")

    def test_recorte_mitad_izquierda_entrada(self):
        r = self.r
        self.assertEqual(r["rec_izq_gesto"], ["borde", "izq"])
        self.assertTrue(r["rec_tabla"])                                # la misma tabla precalculada del arrastre de bordes
        self.assertEqual(r["rec_izq"], [{"accion": "ajustar", "refs": ["d1/A.mp4@20.0"], "duracion": 2.05, "anclar": "fin"}])
        self.assertEqual(r["rec_der_gesto"], ["borde", "der"])
        self.assertEqual(r["rec_der"], [{"accion": "ajustar", "refs": ["d1/A.mp4@20.0"], "duracion": 6.05, "anclar": "inicio"}])
        self.assertEqual(r["sel_gesto"], "mover")                      # en Selección, el cuerpo del clip sigue moviendo

    def test_recorte_desliza_el_contenido(self):
        r = self.r
        self.assertEqual(r["des_gesto"], "deslizar")
        self.assertEqual(r["des_limites"], [-20, 6])                   # hasta el principio y el final del vídeo
        self.assertEqual(r["des_etq"], "−2,0 s de vídeo")              # 1 s de línea a doble velocidad
        self.assertEqual(r["des"], [{"accion": "deslizar", "refs": ["d1/A.mp4@20.0"], "delta_s": -2}])

    def test_recorte_mueve_el_corte(self):
        r = self.r
        self.assertEqual(r["rod_gesto"], "rodar")
        self.assertEqual(r["rod_cortes"], [{"n": -1, "t": 2}, {"n": 0, "t": 4}])       # B solo tiene un compás: no puede ceder
        self.assertEqual(r["rod"][0]["accion"], "rodar")
        self.assertEqual((r["rod"][0]["refs"][0], len(r["rod"][0]["refs"]), r["rod"][0]["compases"]), ("d1/A.mp4@20.0", 2, -1))
        self.assertEqual(r["rod_ultimo"], "borde")

    def test_el_tiempo_a_otra_velocidad(self):
        r = self.r
        self.assertEqual(r["tiempos"], [8, 8, 10, 7])
        self.assertEqual(r["ritmo"], [2, 1, 4.5])                      # el proxy corre al doble; la copia ya va a su velocidad
        self.assertEqual(r["fundido_rapido"], 0.5)                     # 1 s del original son 0,5 s: a mitad del fundido

    def test_cuchilla_llama_dividir_con_en_s_ajustado(self):
        r = self.r
        self.assertEqual(r["cuchilla"], [{"accion": "dividir", "refs": ["d1/A.mp4@20.0"], "en_s": 22}])   # 2,9 s -> compás de 2 s
        self.assertEqual(r["cuchilla_lineas"], 1)
        self.assertEqual(r["cuchilla_sel_ref"], ["d1/A.mp4@22.0"])      # queda elegida la segunda mitad
        self.assertTrue(r["cuchilla_sin_gesto"])

    def test_cuchilla_mayus_sin_ajuste(self):
        self.assertEqual(self.r["mayus"], [{"accion": "dividir", "refs": ["d1/A.mp4@20.0"], "en_s": 22.9}])

    def test_cuchilla_origen_es_la_entrada_de_la_toma(self):
        self.assertEqual(self.r["centrada"], [{"accion": "dividir", "refs": ["d1/A.mp4@20.0"], "en_s": 23.9}])   # 21 + 2,9

    def test_cuchilla_no_divide_fotos(self):
        r = self.r
        self.assertEqual(r["foto"], {"gesto": None, "sel": [], "texto": "Las fotos no se dividen", "error": True})
        self.assertEqual(r["foto_editar"], 0)

    def test_cuchilla_rechazo_muestra_minimo(self):
        r = self.r["rechazo"]
        self.assertEqual(r["texto"], "d1/A.mp4@20.0: cada mitad necesita al menos 2,0 s")
        self.assertTrue(r["error"])
        self.assertEqual((r["editar"], r["lineas"]), (1, 0))

    def test_pointermove_sin_api_ni_layout(self):
        r = self.r
        self.assertEqual((r["mov_rafs"], r["mov_pinturas_antes"]), (1, 0))      # 50 movimientos, un fotograma pedido
        self.assertEqual(r["mov_linea"], ["20px", "block"])                     # 1,0 s -> compás de 2 s
        m = r["mov2"]
        self.assertEqual((r["mov2_rafs"], m["rect"], m["fetches"], m["filter"], m["refDe"]), (1, 0, 0, 0, 0))
        self.assertEqual((m["pinturas"], m["capas"]), (2, 1))
        self.assertAlmostEqual(float(m["left"][:-2]), 29)                       # el último movimiento lleva Mayús: la línea va al puntero, sin compás
        self.assertEqual(r["fuera"], "none")
        self.assertTrue(r["salir"])

    def test_columna_en_el_html_y_el_css(self):
        m = re.search(r'<div id="tl-herr"[^>]*>(.*?)</div>', self.html, re.S)
        self.assertIsNotNone(m)
        self.assertLess(self.html.index('id="tl-herr"'), self.html.index('class="tl-nombres"'))     # a la izquierda de las cabeceras
        botones = re.findall(r'<button[^>]*data-herramienta="(\w+)"[^>]*aria-label="([^"]+)"[^>]*>(.*?)</button>', m.group(1), re.S)
        self.assertEqual([(b[0], b[1]) for b in botones], [("seleccion", "Selección"), ("recorte", "Recorte"), ("cuchilla", "Cuchilla")])
        for b in botones:
            self.assertIn("currentColor", b[2])
        self.assertRegex(self.css, r"\.tl-herr \{[^}]*flex: 0 0 32px")
        activa = re.search(r'\.tl-herr button\[aria-pressed="true"\] \{([^}]*)\}', self.css).group(1)
        self.assertIn("var(--boton)", activa)
        self.assertNotIn("border", activa)
        self.assertRegex(self.css, r"will-change:\s*transform")


# --- cabeceras de pista y medidor de mezcla (fase B, Tarea 4) --------------------------------------------------------

_PRELUDIO_PISTAS = (ARNES_ORDENES.split("(async () => {")[0]
    .replace("toggle() {}", "toggle(c, f) { if (f) cl.add(c); else cl.delete(c); }")
    .replace("localStorage: { getItem: () => null, setItem: () => {} }",
             "localStorage: { getItem: k => (k in almacen ? almacen[k] : null), setItem: (k, v) => { almacen[k] = v; } }")
    .replace("async function fetch() { return { status: 200, json: async () => ({}) }; }",
             "const llamadas = [];\nasync function fetch(...a) { llamadas.push(a); return { status: 200, json: async () => ({}) }; }")
    .replace("const els = {}, teclas = [];", "const almacen = {};\nconst els = {}, teclas = [];"))

ARNES_PISTAS = _PRELUDIO_PISTAS + r"""
const botones = ["v1", "a1", "a2"].map(p => { const b = new El(); b.dataset.pista = p; return b; });
document.querySelectorAll = sel => (sel === "#tl-nombres .tl-pista-btn" ? botones : []);
const [bV1, bA1, bA2] = botones;
const audio = document.querySelector("#lin-audio");
const medM = document.querySelector("#med-musica"), medV = document.querySelector("#med-voz");
const escrituras = { m: 0, v: 0 };
for (const [el, k] of [[medM, "m"], [medV, "v"]]) {
  let h = ""; Object.defineProperty(el.style, "transform", { get: () => h, set: v => { h = v; escrituras[k]++; }, enumerable: true });
}
const pistasGuardadas = () => JSON.parse(almacen["estudio.pistas"]);
const pulsado = () => botones.map(b => b.attrs["aria-pressed"]);
const altura = el => `${(parseFloat(el.style.transform.replace("scaleY(", "")) * 100).toFixed(1)}%`;
const nivelEn = (t, extra = "") => { run(`L.t = ${t}; L.jugando = false; ${extra}; pintarLinea()`); return [altura(medM), altura(medV)]; };
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const res = {};
  const montaje = () => run(`(() => {
    const seg = { id: "a", inicio_s: 0, duracion_s: 30, apertura_s: 0, musica: { audio: "m.mp3", duracion_s: 100, desde_s: 0, ganancia_db: -6 } };
    const toma = { proxy: "p.mp4", archivo: "A.mp4", ancla: "cuerpo", voz: true, voz_inicio_s: 22, voz_fin_s: 28, entrada_s: 20, salida_s: 30,
                   fundido_entrada_s: 0.05, fundido_salida_s: 0.05, volumen_db: -6, duck_db: -10, t_segmento_s: 0 };
    L.items = [{ tipo: "video", seg, toma, ini: 0, fin: 10, clave: "a#0", k: 1, n: 1 }];
    L.total = 30; L.t = 0; L.jugando = false; L.forzar = false; st.pestana = "linea"; L.medidor = { musica: NaN, voz: NaN };
  })()`);
  montaje();
  const va = document.querySelector("#lin-va"), vb = document.querySelector("#lin-vb");
  run(`videosLinea = () => [document.querySelector("#lin-va"), document.querySelector("#lin-vb")]`);
  const pantalla = document.querySelector(".lin-pantalla"), aviso = document.querySelector("#lin-aviso");
  const volumenes = () => ({ musica: run(`document.querySelector("#lin-audio").volume`), voz: [va.volume, vb.volume] });

  // --- recordar: lo guardado se lee, y lo roto o raro cuenta como «no» ---
  run(`instalarPistas()`);
  const reinstalar = () => run(`L.pistas = leerPistas(); aplicarPistas()`);   // los clics se enlazan una sola vez
  res.sin_guardar = [run(`L.pistas`), pulsado(), aviso.hidden];
  almacen["estudio.pistas"] = JSON.stringify({ v1: { oculta: true }, a1: { silencio: false }, a2: { silencio: true } });
  reinstalar();
  res.recordadas = [run(`L.pistas`), pulsado(), pantalla.classList.contains("v1-oculta"), aviso.textContent];
  almacen["estudio.pistas"] = "{roto";
  res.rotas = run(`leerPistas()`);
  almacen["estudio.pistas"] = JSON.stringify({ v1: { oculta: "si" }, a1: 1, a2: { silencio: true, otra: 3 } });
  res.raras = run(`leerPistas()`);
  delete almacen["estudio.pistas"]; reinstalar();
  bA2.oy.click();
  res.guardada = pistasGuardadas();
  res.guardada_clave = "estudio.pistas" in almacen;

  // --- silenciar la música: solo el elemento de audio de la vista previa; ninguna llamada a la API ---
  llamadas.length = 0; delete almacen["estudio.pistas"]; reinstalar();
  bA2.oy.click();                                   // A2 silenciada
  res.musica_muted = [audio.muted, pulsado()];
  nivelEn(5);
  res.musica_muted_tras_pintar = audio.muted;
  bA2.oy.click();
  res.musica_activa = [audio.muted, pulsado()];
  res.sin_api = llamadas.length;

  // --- silenciar las voces: el <video> activo queda en muted aunque la voz esté activa ---
  run(`L.t = 5; L.forzar = true; pintarLinea()`);
  const activo = () => run(`L.delante`);
  res.voz_activa = [activo().muted, activo().volume];
  bA1.oy.click();
  res.voz_silenciada = [activo().muted, audio.muted];
  bA1.oy.click();
  res.voz_vuelve = activo().muted;

  // --- ocultar V1: una capa sobre el visor; los <video> no se tocan (nada de display ni visibility) ---
  bV1.oy.click();
  res.oculta = [pantalla.classList.contains("v1-oculta"), activo().muted, va.hidden, [va, vb].map(v => [v.style.display, v.style.visibility])];
  res.oculta_aviso = aviso.textContent;
  bV1.oy.click();
  res.visible = [pantalla.classList.contains("v1-oculta"), aviso.textContent, aviso.hidden];

  // --- el aviso, con sus combinaciones ---
  const avisoCon = (v, a1, a2) => { run(`L.pistas = { v1: { oculta: ${v} }, a1: { silencio: ${a1} }, a2: { silencio: ${a2} } }; aplicarPistas()`); return [aviso.textContent, aviso.title, aviso.hidden]; };
  res.avisos = [avisoCon(false, false, true), avisoCon(false, true, false), avisoCon(false, true, true), avisoCon(true, false, false),
                avisoCon(true, false, true), avisoCon(true, true, true), avisoCon(false, false, false)];

  // --- el medidor sigue el volumen de la toma, la ganancia de la música y el duck ---
  run(`L.pistas = { v1: { oculta: false }, a1: { silencio: false }, a2: { silencio: false } }`);
  montaje();
  const db = l => Math.round(20 * Math.log10(l) * 2) / 2;
  const pct = d => ((d + 40) / 40 * 100).toFixed(1) + "%";
  const g6 = Math.pow(10, -6 / 20), duck = Math.pow(10, -10 / 20);
  res.esperado_con_voz = [pct(db(g6 * duck)), pct(db(g6))];       // t = 5 s: la toma habla (desde 25), la música baja
  res.esperado_sin_voz = [pct(db(g6)), pct(-40)];                 // t = 1 s: antes de la voz (desde 21)
  res.con_voz = nivelEn(5, "L.forzar = true");
  res.sin_voz = nivelEn(1, "L.forzar = true");
  res.fundido_voz = (run(`L.t = 22.01`), run(`volumenToma(L.items[0].toma, 22.01)`) < g6);
  res.duck_otro = (() => { run(`L.items[0].toma.duck_db = -20`); return nivelEn(5, "L.forzar = true"); })();
  res.esperado_duck_otro = pct(db(g6 * Math.pow(10, -20 / 20)));
  run(`L.items[0].toma.duck_db = -10`);
  res.vol_otro = (() => { run(`L.items[0].toma.volumen_db = -12; L.items[0].toma._db = undefined`); return nivelEn(5, "L.forzar = true"); })();
  res.esperado_vol_otro = pct(db(Math.pow(10, -12 / 20)));
  run(`L.items[0].toma.volumen_db = -6; L.items[0].toma._db = undefined`);
  res.fuente_funciones = run(`pintarLinea.toString().includes("volumenToma(x.toma, desde)") && pintarMusicaLinea.toString().includes("duckToma(x.toma)")`);
  res.escala = [run(`dbMedidor(1)`), run(`dbMedidor(0)`), run(`dbMedidor(1e-9)`), run(`dbMedidor(2)`), run(`dbMedidor(0.5)`)];

  // una pista silenciada en la vista previa baja su barra a cero
  nivelEn(5, "L.forzar = true");
  bA2.oy.click(); res.musica_silenciada = [altura(medM), altura(medV)];
  bA2.oy.click(); bA1.oy.click(); res.voz_silenciada_barra = [altura(medM), altura(medV)];
  bA1.oy.click(); res.vuelven = [altura(medM), altura(medV)];

  // --- solo escribe en el DOM cuando el valor redondeado cambia ---
  nivelEn(5, "L.forzar = true");
  const e0 = { ...escrituras };
  for (let i = 0; i < 50; i++) { run(`L.t = ${5 + i * 0.001}; pintarLinea()`); }
  res.escrituras_estables = [escrituras.m - e0.m, escrituras.v - e0.v];
  run(`L.t = 1; L.forzar = true; pintarLinea()`);
  res.escrituras_cambio = [escrituras.m - e0.m, escrituras.v - e0.v];
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _pistas():
    import json
    r = subprocess.run([NODE, "-e", ARNES_PISTAS, "--", JS], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestCabecerasYMedidor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _pistas()
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            cls.html = f.read()
        with open(os.path.join(WEB, "estudio.css"), encoding="utf-8") as f:
            cls.css = f.read()

    def test_silenciar_musica_solo_vista_previa(self):
        r = self.r
        self.assertEqual(r["musica_muted"], [True, ["false", "false", "true"]])
        self.assertIs(r["musica_muted_tras_pintar"], True)          # el fotograma no lo deshace
        self.assertEqual(r["musica_activa"], [False, ["false", "false", "false"]])
        self.assertEqual(r["sin_api"], 0)                           # nada va a la API: el render no cambia
        self.assertEqual(r["voz_activa"], [False, r["voz_activa"][1]])
        self.assertEqual(r["voz_silenciada"], [True, False])        # silenciar voces no silencia la música
        self.assertIs(r["voz_vuelve"], False)

    def test_ocultar_v1(self):
        r = self.r
        self.assertEqual(r["oculta"][:2], [True, False])             # la capa; el sonido de las voces sigue
        self.assertEqual(r["oculta"][3], [[None, None], [None, None]])  # ni display ni visibility en los <video> (devuelven el parpadeo)
        self.assertEqual(r["oculta_aviso"], "Vista previa: vídeo oculto")
        self.assertEqual(r["visible"], [False, "", True])
        regla = re.search(r"\.lin-pantalla\.v1-oculta::after \{([^}]*)\}", self.css).group(1)
        self.assertIn("var(--video)", regla)
        self.assertNotRegex(regla, r"display:\s*none|visibility")
        self.assertNotIn("border", regla)
        self.assertIn("pointer-events: none", regla)               # la capa no se come los clics del visor
        self.assertRegex(self.css, r"will-change:\s*transform")      # el arreglo del parpadeo sigue ahí

    def test_pistas_recordadas(self):
        r = self.r
        libre = {"v1": {"oculta": False}, "a1": {"silencio": False}, "a2": {"silencio": False}}
        self.assertEqual(r["sin_guardar"], [libre, ["false", "false", "false"], True])
        activa = {"v1": {"oculta": True}, "a1": {"silencio": False}, "a2": {"silencio": True}}
        self.assertEqual(r["recordadas"], [activa, ["true", "false", "true"], True, "Vista previa: vídeo oculto, música silenciada"])
        self.assertEqual(r["rotas"], libre)
        self.assertEqual(r["raras"], {"v1": {"oculta": False}, "a1": {"silencio": False}, "a2": {"silencio": True}})
        self.assertEqual(r["guardada"], {"v1": {"oculta": False}, "a1": {"silencio": False}, "a2": {"silencio": True}})
        self.assertTrue(r["guardada_clave"])                   # en localStorage; el proyecto no se toca

    def test_aviso_en_transporte(self):
        r = self.r
        textos = [a[0] for a in r["avisos"]]
        self.assertEqual(textos, ["Vista previa: música silenciada", "Vista previa: voces silenciadas",
                                  "Vista previa: voces y música silenciadas", "Vista previa: vídeo oculto",
                                  "Vista previa: vídeo oculto, música silenciada",
                                  "Vista previa: vídeo oculto, voces y música silenciadas", ""])
        self.assertEqual([a[1] for a in r["avisos"]], textos)             # el title lleva el texto completo
        self.assertEqual([a[2] for a in r["avisos"]], [False] * 6 + [True])
        self.assertRegex(self.html, r'<span class="lin-derecha">\s*<span id="lin-aviso"')
        regla = re.search(r"\.lin-aviso \{([^}]*)\}", self.css).group(1)
        self.assertIn("text-overflow: ellipsis", regla)
        self.assertIn("white-space: nowrap", regla)
        self.assertIn("min-width: 0", regla)
        self.assertRegex(self.css, r"\.lin-controles \{[^}]*height: 36px")      # la fila de transporte no crece

    def test_cabeceras_en_el_html(self):
        for p, lab in (("v1", "Vídeo oculto en la vista previa"), ("a1", "Voces silenciadas en la vista previa"), ("a2", "Música silenciada en la vista previa")):
            m = re.search(r'<button[^>]*data-pista="%s"[^>]*>' % p, self.html)
            self.assertIsNotNone(m, p)
            self.assertIn('aria-label="%s"' % lab, m.group(0))
            self.assertIn("render no cambia", m.group(0))
        self.assertIn('id="tl-nombres"', self.html)
        regla = re.search(r"\.tl-n \.tl-pista-btn\[aria-pressed=\"true\"\] \{([^}]*)\}", self.css).group(1)
        self.assertNotIn("acento", regla)
        self.assertNotIn("border", regla)

    def test_medidor_sigue_duck_y_volumen(self):
        r = self.r
        self.assertEqual(r["con_voz"], r["esperado_con_voz"])         # música: ganancia y duck; voz: volumen de la toma
        self.assertEqual(r["sin_voz"], r["esperado_sin_voz"])          # fuera de la voz: sin duck y sin barra de voz
        self.assertEqual(r["duck_otro"][0], r["esperado_duck_otro"])
        self.assertEqual(r["vol_otro"][1], r["esperado_vol_otro"])
        self.assertTrue(r["fundido_voz"])
        self.assertTrue(r["fuente_funciones"])                        # las mismas funciones que la vista previa
        self.assertEqual(r["escala"], [0, -40, -40, 0, -6])            # de −40 a 0 dB, a 0,5 dB
        self.assertEqual(r["musica_silenciada"], ["0.0%", r["esperado_con_voz"][1]])   # lo que se oye en la vista previa
        self.assertEqual(r["voz_silenciada_barra"], [r["esperado_con_voz"][0], "0.0%"])
        self.assertEqual(r["vuelven"], r["esperado_con_voz"])

    def test_medidor_solo_escribe_al_cambiar(self):
        r = self.r
        self.assertEqual(r["escrituras_estables"], [0, 0])             # cincuenta fotogramas casi iguales: ni una escritura
        self.assertEqual(r["escrituras_cambio"], [1, 1])                # al cambiar el nivel, una cada barra

    def test_medidor_en_el_html(self):
        self.assertRegex(self.html, r'id="tl-medidor"[^>]*title="Nivel de mezcla \(no mide el sonido\)"')
        self.assertLess(self.html.index('id="tl-scroll"'), self.html.index('id="tl-medidor"'))   # a la derecha de las pistas
        for i in ("med-musica", "med-voz"):
            self.assertIn('id="%s"' % i, self.html)
        self.assertRegex(self.css, r"\.tl-medidor \{[^}]*flex: 0 0 18px")
        barra = re.search(r"\.tl-med-barra i \{([^}]*)\}", self.css).group(1)
        self.assertIn("var(--suave)", barra)


# --- marcas de entrada y salida y bucle (fase B, Tarea 5) -------------------------------------------------------------

ARNES_MARCAS = (_PRELUDIO_HERR
    .replace("setItem: (k, v) => { almacen[k] = v; }", "setItem: (k, v) => { almacen[k] = v; escrituras++; }")
    .replace("const almacen = {};", "const almacen = {};\nlet escrituras = 0;", 1)) + r"""
const teclaCon = (key, extra = {}) => { let pv = false; for (const f of teclas) f({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, target: null, preventDefault() { pv = true; }, stopPropagation() {}, ...extra }); return pv; };
const asa = cual => ({ dataset: { marca: cual } });
const marcas = () => run(`[L.marcas.a, L.marcas.b]`);
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const res = {};
  run(`pintarPista = () => {}; pintarListaSegmentos = () => {}; pintarFichas = () => {};`);
  run(`st.pestana = "linea"; st.proyecto = { titulo: "P" }; L.pps = 10;`);
  await cargar(["A", "B", "C"]);
  res.total = run(`L.total`);
  run(`L.ajustado = false; L.pps = 10; L.marcasProyecto = "P"`);          // (pintarPista, que sincroniza al pintar, está anulado)

  // --- I y O marcan en el cabezal ---
  run(`L.t = 3; L.jugando = false`); res.i = [teclaCon("i"), marcas()];
  run(`L.t = 9`); res.o = [teclaCon("O"), marcas()];
  res.guardada = JSON.parse(almacen["estudio.marcas"]);
  res.titulo_orden = [run(`tituloDe("marcar_entrada")`), run(`tituloDe("quitar_marcas")`)];

  // --- se ordenan al fijar la segunda ---
  run(`quitarMarcas()`);
  run(`L.t = 9`); teclaCon("o"); run(`L.t = 4`); teclaCon("i");
  res.ordenadas = marcas();
  run(`L.t = 4`); teclaCon("o"); res.iguales = marcas();                  // coinciden: queda solo la última
  run(`quitarMarcas(); L.t = 8`); teclaCon("i"); run(`L.t = 2`); teclaCon("i"); res.cruce_misma = marcas();

  // --- quitar marcas (Alt+X) ---
  run(`quitarMarcas(); L.t = 3`); teclaCon("i"); run(`L.t = 9`); teclaCon("o");
  run(`L.bucle = true`);
  res.quitar = [teclaCon("x", { altKey: true }), marcas(), run(`L.bucle`)];
  res.x_sin_alt = [teclaCon("x"), run(`L.marcas.a`)];

  // --- el botón 🔁: deshabilitado sin marcas, conmutador con ellas ---
  const rep = els["#lin-repetir"] = { oy: {}, attrs: {}, disabled: false, title: "", addEventListener(t, f) { this.oy[t] = f; },
    setAttribute(k, v) { this.attrs[k] = String(v); } };
  rep.oy.click = null;
  run(`instalarAyudaLinea()`);
  run(`quitarMarcas()`); res.rep_sin = [rep.disabled, rep.attrs["aria-pressed"]];
  run(`L.t = 3`); teclaCon("i"); run(`L.t = 9`); teclaCon("o");
  res.rep_con = [rep.disabled, rep.attrs["aria-pressed"]];
  rep.oy.click(); res.rep_activo = [run(`L.bucle`), rep.attrs["aria-pressed"], almacen["estudio.marcas"].includes('"bucle":true')];
  rep.oy.click(); res.rep_inactivo = [run(`L.bucle`), rep.attrs["aria-pressed"]];

  // --- el bucle vuelve a la entrada al cruzar la salida (un solo mecanismo, con el buscarLinea de siempre) ---
  const saltos = [];
  ctx.__saltos = saltos;
  run(`(() => { const o = buscarLinea; buscarLinea = t => { __saltos.push(t); return o(t); }; })()`);
  run(`quitarMarcas(); fijarMarca("a", 2); fijarMarca("b", 5); L.bucle = true`);
  const reproduciendo = (t, previo) => run(`L.jugando = true; L.t0 = ${t}; L.reloj0 = performance.now(); L.tPrev = ${previo}; pintarLinea()`);
  reproduciendo(4.5, 4.4); res.antes = [saltos.length, run(`L.jugando`)];
  reproduciendo(5.01, 4.99); res.cruza = [saltos.slice(), run(`Math.round(L.t0 * 10) / 10`)];     // salta a la entrada y sigue
  saltos.length = 0;
  run(`L.bucle = false`); reproduciendo(5.01, 4.99); res.sin_bucle = saltos.length;
  run(`L.bucle = true`); reproduciendo(5.01, null); res.sin_previo = saltos.length;                // empezar pasada la salida no salta
  reproduciendo(7, 6.9); res.pasada = saltos.length;
  run(`L.jugando = false; pintarLinea()`); res.pausa_tprev = run(`L.tPrev`);
  res.sin_otro_bucle = run(`pintarLinea.toString().includes("L.bucle")`);

  // --- arrastrar una marca: se ajusta al compás (Mayús la suelta) ---
  els["#tl-scroll"].scrollLeft = 0;
  run(`L.jugando = false; quitarMarcas(); fijarMarca("a", 3); fijarMarca("b", 9)`);
  const hacer = (cual, x, extra = {}) => { ctx.__a = asa(cual); ctx.__ev = { clientX: x, shiftKey: false, ...extra };
    run(`marcaPulsar(__ev, __a)`); const r = run(`marcaMover(__ev)`); run(`marcaSoltar()`); return r; };
  res.arrastre_a = [hacer("a", X(2.9)), marcas()];                // 2,9 s -> compás de 2 s
  res.arrastre_b = [hacer("b", X(10.8)), marcas()];               // 10,8 s -> 10 s
  res.arrastre_mayus = [hacer("a", X(2.9), { shiftKey: true }), marcas()];
  res.arrastre_cruce = [hacer("a", X(11.1)), marcas()];           // la entrada pasa de la salida: se ordenan
  res.sin_arrastre = run(`marcaMover({ clientX: 0, shiftKey: false })`);
  res.ajustar_seg2 = [run(`ajustarMarca(13.1, false)`), run(`ajustarMarca(13.1, true)`), run(`ajustarMarca(99, false)`)];

  // --- seguir arrastrando tras el cruce mueve la misma marca ---
  run(`quitarMarcas(); fijarMarca("a", 4); fijarMarca("b", 8)`);
  run(`marcaPulsar({ clientX: 0 }, { dataset: { marca: "a" } })`);
  ctx.__e1 = { clientX: X(9.9) }; ctx.__e2 = { clientX: X(13.9) };
  run(`marcaMover(__e1)`); const t1 = marcas(); run(`marcaMover(__e2)`); res.cruce_sigue = [t1, marcas()]; run(`marcaSoltar()`);

  // --- recordar: del mismo proyecto y dentro del montaje ---
  almacen["estudio.marcas"] = JSON.stringify({ proyecto: "P", a: 2, b: 5, bucle: true }); run(`leerMarcas()`);
  res.leidas = [marcas(), run(`L.bucle`)];
  almacen["estudio.marcas"] = JSON.stringify({ proyecto: "otro", a: 2, b: 5 }); run(`leerMarcas()`); res.otro_proyecto = marcas();
  almacen["estudio.marcas"] = JSON.stringify({ proyecto: "P", a: 2, b: 500 }); run(`leerMarcas()`); run(`sincronizarMarcas()`); res.fuera = marcas();
  almacen["estudio.marcas"] = "{roto"; run(`leerMarcas()`); res.rotas = [marcas(), run(`L.bucle`)];

  // --- otro proyecto: no se arrastran las marcas del anterior ni se guardan con el título del nuevo ---
  run(`st.proyecto = { titulo: "P" }; L.marcasProyecto = "P"; quitarMarcas(); fijarMarca("a", 2); fijarMarca("b", 5); L.bucle = true`);
  run(`st.proyecto = { titulo: "Q" }; sincronizarMarcas()`);
  res.otro = [marcas(), run(`L.bucle`), JSON.parse(almacen["estudio.marcas"]), run(`L.marcasProyecto`)];
  run(`fijarMarca("a", 1); fijarMarca("b", 3)`);
  run(`st.proyecto = { titulo: "P" }; sincronizarMarcas()`);
  res.vuelve = [marcas(), JSON.parse(almacen["estudio.marcas"]).proyecto];       // (una sola ranura: lo de Q no es de P)
  // --- el montaje se acorta: b se limita al total; si a ya no cabe, se descartan ---
  run(`quitarMarcas(); fijarMarca("a", 2); fijarMarca("b", 10); L.total = 6; sincronizarMarcas()`);
  res.recorta_b = [marcas(), JSON.parse(almacen["estudio.marcas"]).b, run(`hayMarcas()`)];
  run(`L.total = 2; sincronizarMarcas()`);
  res.recorta_a = [marcas(), run(`L.bucle`), run(`"rango" in contextoSeleccion()`)];
  run(`L.total = 16; quitarMarcas(); fijarMarca("a", 5); L.marcas.b = 40; L.total = 16`);
  run(`sincronizarMarcas()`); res.recorta_rango = run(`contextoSeleccion().rango`);
  run(`L.marcas.a = 16; L.marcas.b = 30; sincronizarMarcas()`); res.recorta_a_en_total = marcas();

  // --- arrastrar: sin escrituras ni tocar el DOM salvo left/width por fotograma; todo al soltar ---
  run(`L.total = 16; L.pps = 10; quitarMarcas(); fijarMarca("a", 3); fijarMarca("b", 9); L.bucle = true; aplicarMarcas()`);
  const caja = () => ({ style: {}, hidden: true });
  ctx.__els = { franja: caja(), a: caja(), b: caja() }; run(`L.marcaEls = __els; colocarMarcas()`);
  const titulo0 = els["#lin-repetir"].title, esc0 = escrituras, rafs0 = rafs.length;
  let cuentaRejilla = 0; ctx.__cuenta = () => cuentaRejilla++;
  run(`(() => { const o = rejillaMarcas; rejillaMarcas = (...a) => { __cuenta(); return o(...a); }; })()`);
  ctx.__a = asa("b"); run(`marcaPulsar({}, __a)`);
  for (let i = 0; i < 40; i++) { ctx.__ev = { clientX: X(9 + i * 0.1), shiftKey: true }; run(`marcaMover(__ev)`); }
  res.arr_durante = { escrituras: escrituras - esc0, rafs: rafs.length - rafs0, titulo: els["#lin-repetir"].title === titulo0,
                      rejilla: cuentaRejilla, left_antes: ctx.__els.b.style.left || null };
  fotograma();
  res.arr_fotograma = [ctx.__els.b.style.left, ctx.__els.franja.style.width, ctx.__els.franja.hidden];
  ctx.__ev = { clientX: X(12), shiftKey: true }; run(`marcaMover(__ev)`);
  run(`marcaSoltar()`);
  res.arr_soltar = { escrituras: escrituras - esc0, guardada: JSON.parse(almacen["estudio.marcas"]).b, b: ctx.__els.b.style.left,
                     lleva_titulo: els["#lin-repetir"].title.includes("activo") };
  rafs.length = 0;

  // --- repintar la pista no escribe en localStorage; Mayús+I no pone marca; el zoom se ignora al arrastrar una marca ---
  run(`quitarMarcas(); fijarMarca("a", 3); fijarMarca("b", 9)`);
  const esc1 = escrituras;
  for (let i = 0; i < 5; i++) run(`pintarMarcas({ append() {} })`);
  res.repinta_escrituras = escrituras - esc1;
  run(`quitarMarcas(); L.tPrev = null; tiempoLinea = () => 4`);
  run(`despachar({ key: "I", shiftKey: true, target: null }, "linea")`); res.mayus_i = marcas();
  run(`despachar({ key: "I", shiftKey: false, target: null }, "linea")`); res.solo_i = marcas();
  run(`L.pps = 10; L.arrastreMarca = { cual: "a", origen: 0, rej: [], raf: 0 }; fijarZoom(40)`);
  res.zoom_arrastrando = run(`L.pps`);
  run(`L.arrastreMarca = null`);

  // --- Claude: el rango solo si hay marcas, y nada de API ---
  fetches.length = 0;
  run(`quitarMarcas(); L.seleccion.clear()`); res.ctx_sin = run(`"rango" in contextoSeleccion()`);
  run(`fijarMarca("a", 2.5); fijarMarca("b", 7.25)`); res.ctx_con = run(`contextoSeleccion().rango`);
  res.llamadas = fetches.length;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _marcas():
    import json
    r = subprocess.run([NODE, "-e", ARNES_MARCAS, "--", JS + "|" + JS_EDICION], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestMarcas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _marcas()
        with open(os.path.join(WEB, "estudio.css"), encoding="utf-8") as f:
            cls.css = f.read()

    def test_i_o_marcan_en_el_cabezal(self):
        r = self.r
        self.assertEqual(r["i"], [True, [3, None]])
        self.assertEqual(r["o"], [True, [3, 9]])
        self.assertEqual(r["guardada"], {"proyecto": "P", "a": 3, "b": 9, "bucle": False})     # en localStorage, no en el proyecto
        self.assertEqual(r["titulo_orden"], ["Marcar entrada (I)", "Quitar marcas (Alt+X)"])    # salen del registro

    def test_marcas_se_ordenan(self):
        r = self.r
        self.assertEqual(r["ordenadas"], [4, 9])                       # O en 9 y luego I en 4
        self.assertEqual(r["iguales"], [None, 4])                      # coinciden: queda solo la última
        self.assertEqual(r["cruce_misma"], [2, None])                  # I dos veces: la segunda sustituye a la primera

    def test_bucle_vuelve_a_la_entrada(self):
        r = self.r
        self.assertEqual(r["antes"], [0, True])
        self.assertEqual(r["cruza"], [[2], 2.0])                       # al cruzar la salida salta a la entrada con buscarLinea
        self.assertEqual(r["sin_bucle"], 0)
        self.assertEqual(r["sin_previo"], 0)
        self.assertEqual(r["pasada"], 0)
        self.assertIsNone(r["pausa_tprev"])
        self.assertTrue(r["sin_otro_bucle"])                           # se comprueba en pintarLinea
        self.assertEqual(r["rep_sin"], [True, "false"])
        self.assertEqual(r["rep_con"], [False, "false"])
        self.assertEqual(r["rep_activo"], [True, "true", True])
        self.assertEqual(r["rep_inactivo"], [False, "false"])

    def test_quitar_marcas(self):
        r = self.r
        self.assertEqual(r["quitar"], [True, [None, None], False])     # también apaga el bucle
        self.assertEqual(r["x_sin_alt"][0], False)

    def test_arrastrar_marca_ajusta_al_compas(self):
        r = self.r
        self.assertEqual(r["arrastre_a"], [True, [2, 9]])
        self.assertEqual(r["arrastre_b"], [True, [2, 10]])
        self.assertEqual(r["arrastre_mayus"], [True, [2.9, 10]])       # Mayús: sin ajuste
        self.assertIs(r["arrastre_cruce"][0], True)
        self.assertTrue(r["arrastre_cruce"][1][0] < r["arrastre_cruce"][1][1])
        self.assertIs(r["sin_arrastre"], False)
        self.assertEqual(r["ajustar_seg2"], [14, 13.1, 16])            # compases del segundo segmento (desde 12 s, cada 2 s)
        self.assertEqual(r["cruce_sigue"][0], [8, 10])
        self.assertEqual(r["cruce_sigue"][1], [8, 14])               # sigue siendo la misma asa tras cruzar
        self.assertEqual(r["leidas"], [[2, 5], True])
        self.assertEqual(r["otro_proyecto"], [None, None])
        self.assertEqual(r["fuera"], [2, 16])                          # b se limita al total del montaje
        self.assertEqual(r["rotas"], [[None, None], False])

    def test_ajustes_finales_marcas(self):
        r = self.r
        self.assertEqual(r["repinta_escrituras"], 0)               # repintar la pista no guarda
        self.assertEqual(r["mayus_i"], [None, None])               # Mayús+I no es I
        self.assertEqual(r["solo_i"][0], 4)
        self.assertEqual(r["zoom_arrastrando"], 10)                # sin zoom mientras se arrastra una marca

    def test_marcas_de_otro_proyecto(self):
        r = self.r
        self.assertEqual(r["otro"], [[None, None], False, {"proyecto": "Q", "a": None, "b": None, "bucle": False}, "Q"])
        self.assertEqual(r["vuelve"], [[None, None], "P"])

    def test_marcas_se_recortan_al_montaje(self):
        r = self.r
        self.assertEqual(r["recorta_b"], [[2, 6], 6, True])
        self.assertEqual(r["recorta_a"], [[None, None], False, False])     # la entrada ya no cabe: sin rango para Claude
        self.assertEqual(r["recorta_rango"], {"desde_s": 5, "hasta_s": 16})
        self.assertEqual(r["recorta_a_en_total"], [None, None])

    def test_arrastre_sin_trabajo_por_movimiento(self):
        r = self.r
        d = r["arr_durante"]
        self.assertEqual((d["escrituras"], d["rafs"], d["titulo"], d["rejilla"]), (0, 1, True, 1))   # 40 movimientos: ni localStorage ni title, un fotograma, y la rejilla se calcula solo al pulsar
        self.assertEqual(d["left_antes"], "90px")                        # el DOM no se toca hasta el fotograma
        self.assertEqual(r["arr_fotograma"], ["129px", "99px", False])    # 9 + 3,9 s sin ajuste (Mayús) = 12,9 s
        s = r["arr_soltar"]
        self.assertEqual((s["escrituras"], s["guardada"], s["b"], s["lleva_titulo"]), (1, 12, "120px", True))      # al soltar: una escritura

    def test_contexto_claude_lleva_rango(self):
        r = self.r
        self.assertIs(r["ctx_sin"], False)
        self.assertEqual(r["ctx_con"], {"desde_s": 2.5, "hasta_s": 7.25})
        self.assertEqual(r["llamadas"], 0)

    def test_franja_y_asas_en_el_css(self):
        franja = re.search(r"\.tl-franja \{([^}]*)\}", self.css).group(1)
        self.assertIn("height: 10px", franja)
        self.assertIn("var(--hilo)", franja)
        self.assertNotIn("border", franja)
        self.assertNotIn("acento", self.css[self.css.index(".tl-marca {"):])
        self.assertRegex(self.css, r"\.tl-scroll \{[^}]*-webkit-user-select: none")      # arrastrar una asa no selecciona las etiquetas de la regla



# =================================================================================================================
# El cajón de material (cajon.js)
# =================================================================================================================
JS_CAJON = os.path.join(RAIZ, "montador", "estudio_web", "cajon.js")

_PREFIJO_CAJON = ARNES_EDICION[:ARNES_EDICION.index("// 2 segmentos de 120 bpm")]
_PREFIJO_CAJON = _PREFIJO_CAJON.replace(
    "localStorage: { getItem: () => null, setItem: () => {} }",
    "localStorage: { getItem: k => (k in almacen ? almacen[k] : null), setItem: (k, v) => { almacen[k] = String(v); } }", 1)
_PREFIJO_CAJON = _PREFIJO_CAJON.replace(
    "const ctx = vm.createContext(",
    r"""const almacen = {};
const pedidosMaterial = [];
let datosMaterial = {}, datosLinea2 = null;
for (const id of ["#cajon", "#cajon-lista", "#cajon-lienzo", "#cajon-titulo", "#cajon-estado", "#tl-cajon", "#lin-vm", "#lin-aviso", "#cajon-usar", "#cajon-parar", "#lin-audio",
                  "#frag", "#frag-trozo", "#frag-tiempos", "#frag-anadir", "#frag-barra", "#frag-rango", "#frag-asa-entrada", "#frag-asa-salida", "#frag-estado-elegido",
                  "#frag-estado-descartado", "#frag-estado-propuesto", "#frag-voz", "#frag-tras", "#frag-comentario", "#frag-mas", "#frag-nombre", "#frag-archivo", "#frag-ficha",
                  "#frag-nuevo", "#frag-probar", "#frag-encima", "#frag-clip", "#frag-play", "#frag-cerrar", "#cajon-filtro", "#prueba", "#prueba-texto", "#inspector", "#sec-segs"]) els[id] = new El();
els["#cajon"].hidden = true; els["#frag"].hidden = true; els["#frag-mas"].hidden = true;
for (const f of ["todos", "libres", "montaje"]) { const b = new El(); b.dataset.filtro = f; els["#cajon-filtro"].append(b); }
els["#cajon-usar"].hidden = true; els["#cajon-parar"].hidden = true;
els["#lin-audio"].paused = true; els["#lin-audio"].playes = 0;
els["#lin-audio"].play = () => { els["#lin-audio"].paused = false; els["#lin-audio"].playes++; return Promise.resolve(); };
els["#lin-audio"].pause = () => { els["#lin-audio"].paused = true; };
els["#lin-vm"].readyState = 1; els["#lin-vm"].hidden = true; els["#lin-vm"].paused = true;
els["#lin-vm"].play = () => { els["#lin-vm"].paused = false; return Promise.resolve(); };
els["#lin-vm"].pause = () => { els["#lin-vm"].paused = true; };
els["#cajon-lista"].clientWidth = 600; els["#cajon-lista"].scrollLeft = 0;
const ctx = vm.createContext(""", 1)
_PREFIJO_CAJON = _PREFIJO_CAJON.replace(
    'if (ruta.includes("/api/editar"))',
    r"""if (ruta.includes("/api/material")) {
    const sid = decodeURIComponent(ruta.split("sid=")[1]); pedidosMaterial.push(sid);
    const r = datosMaterial[sid]; return r === undefined ? { status: 500, json: async () => ({ errores: ["roto"] }) } : { status: 200, json: async () => ({ sid, material: r }) };
  }
  if (ruta.includes("/api/editar"))""", 1)

ARNES_CAJON = _PREFIJO_CAJON + r"""
const toma = (archivo, t, compases) => ({ archivo, entrada_s: 20, salida_s: 20 + compases * 2, trozo_entrada_s: 20, t_segmento_s: t,
  compases, duracion_clip_s: 60, trozo_salida_s: 30, voz: false, ancla: null, proxy: "proxies/" + archivo });
const lineaCajon = () => ({ titulo: "P", duracion_s: 20, segmentos: [
  { id: "d1", tipo: "clips", titulo: "Día 1", inicio_s: 0, duracion_s: 8, apertura_s: 0, musica: null, tomas: [toma("A.mp4", 0, 2), toma("B.mp4", 4, 2)], fotos: [], errores: [] },
  { id: "d2", tipo: "clips", titulo: "Día 2", inicio_s: 8, duracion_s: 8, apertura_s: 0, musica: null, tomas: [toma("D.mp4", 0, 4)], fotos: [], errores: [] },
  { id: "f", tipo: "fotos", titulo: "Fotos", inicio_s: 16, duracion_s: 4, apertura_s: 0, musica: null, tomas: [], fotos: [{ t_segmento_s: 0, id: "f1", archivo: "f1.jpg" }], errores: [] }] });
const vid = (archivo, hora, dur, rangos) => ({ archivo, proxy: "proxies/" + archivo, duracion_s: dur, fecha: "2026-11-10", hora, descripcion: "", dia: 1, rangos });
const R = (ent, sal, estado) => ({ ref: ent + "-" + sal, entrada_s: ent, salida_s: sal, estado });
const fichasEn = () => els["#cajon-lienzo"].children.filter(c => !c.quitado);
const peds = () => pedidosMaterial.length;
const res = {};
(async () => {
  datosLinea = lineaCajon();
  datosMaterial = {
    d1: [vid("A.mp4", "09:00:00", 100, [R(10, 30, "elegido"), R(50, 60, "descartado")]), { ...vid("B.mp4", "09:05:00", 40, []), hoja: "hojas/B.jpg" },
         vid("C.mp4", "09:10:00", 80, [R(0, 8, "propuesto")]), vid("E.mp4", "09:20:00", 20, [R(0, 20, "descartado")])],
    d2: [vid("D.mp4", "10:00:00", 50, [])],
  };
  await run(`cargarLinea(null, st.seqNav)`); await pausa();

  // cerrado: ni una petición, aunque el cabezal recorra la Línea
  run(`buscarLinea(2)`); run(`buscarLinea(10)`); run(`buscarLinea(2)`);
  res.cerrado_pide = peds();
  res.cerrado_oculto = els["#cajon"].hidden;

  // abrir: pide el segmento del cabezal (d1) una vez y pinta sus fichas
  run(`alternarCajon(true)`); await pausa();
  res.abierto_pedidos = pedidosMaterial.slice();
  res.abierto_visible = els["#cajon"].hidden === false;
  res.guardado = almacen["montador.cajon"];
  const fs1 = fichasEn();
  res.n_fichas = fs1.length;
  res.archivos = fs1.map(f => f.dataset.archivo);
  res.titulo = els["#cajon-titulo"].textContent;
  res.estado_txt = els["#cajon-estado"].textContent;
  const info = f => ({
    montaje: f.classList.contains("en-montaje"), marca: f.children[0].children.some(c => c.className === "ficha-marca"),
    hora: f.children[1].children[0].textContent, dur: f.children[1].children[1].textContent,
    mini: f.children[0].children[0] && f.children[0].children[0].src, hoja: f.children[0].style.backgroundImage, pos: f.children[0].style.backgroundPosition,
    rangos: f.children[2].children.map(r => [r.className, r.style.left, r.style.width]),
  });
  res.fichas = fs1.map(info);

  // buscar: en todo lo que se sabe del vídeo, sin acentos, y se abre en el momento encontrado
  run(`(() => { const f = CJ.cache.get("d1").fichas; f[0].hitos = [{ s: 15, texto: "0:15 – hórreo" }]; f[1].descripcion = "Pueblo de piedra";
    f[1].hitos = [{ s: null, texto: "nadie sabe cuándo" }, { s: 12, texto: "0:12 – hórreo con montaña" }, { s: 39, texto: "Mira la cabra" }]; f[2].etiquetas = ["río"]; })()`);
  const buscar = t => { ctx.__t = t; run(`buscarEnCajon(__t)`); return fichasEn().map(f => f.dataset.archivo); };
  const B = `fichaDe("B.mp4")`, A = `fichaDe("A.mp4")`;
  res.busca = { horreo: buscar(" HORREO "), estado: els["#cajon-estado"].textContent, desde: run(`inicioDePrevia(${B})`), usado: run(`rangoDeFicha(${A}).entrada_s`),
                nuevo: run(`rangoDeFicha(${B})`), dos: buscar("horreo montana"), titulo: fichasEn()[0].title, rio: buscar("rio"), nombre: buscar("e.mp4"), nada: buscar("zzz"),
                cabra: (buscar("cabra"), run(`inicioDePrevia(${B})`)), pueblo: (buscar("pueblo"), run(`inicioDePrevia(${B})`)), todas: buscar("") };

  // cruzar a d2 pide d2; volver a d1 no repite
  els["#cajon-lista"].scrollLeft = 77;
  run(`buscarLinea(10)`);
  res.primera_visita = { archivos: fichasEn().map(f => f.dataset.archivo), estado: els["#cajon-estado"].textContent,
                         atenuada: els["#cajon-lista"].classList.contains("cargando"), scroll: els["#cajon-lista"].scrollLeft };
  await pausa();
  res.tras_visita = { estado: els["#cajon-estado"].textContent, atenuada: els["#cajon-lista"].classList.contains("cargando") };
  res.tras_d2 = pedidosMaterial.slice();
  res.archivos_d2 = fichasEn().map(f => f.dataset.archivo);
  els["#cajon-lista"].scrollLeft = 40;
  run(`buscarLinea(2)`); await pausa();
  res.scroll_al_volver = els["#cajon-lista"].scrollLeft;
  res.tras_volver = pedidosMaterial.slice();
  res.archivos_vuelta = fichasEn().map(f => f.dataset.archivo);
  // segmento de fotos: no pide
  run(`buscarLinea(17)`); await pausa();
  res.fotos_pedidos = pedidosMaterial.length;
  res.fotos_texto = els["#cajon-estado"].textContent;
  run(`buscarLinea(2)`); await pausa();

  // recargar la Línea invalida la caché y vuelve a pedir solo el segmento actual
  await run(`cargarLinea(null, st.seqNav)`); await pausa();
  res.tras_recarga = pedidosMaterial.slice();

  // recargar no parpadea: las fichas y el desplazamiento se quedan mientras llega la respuesta, y luego se repintan
  els["#cajon-lista"].scrollLeft = 55;
  const antes = fichasEn().map(f => f.dataset.archivo);
  datosMaterial.d1 = datosMaterial.d1.map(v => (v.archivo === "B.mp4" ? { ...v, rangos: [R(0, 5, "elegido")] } : v));
  run(`invalidarCajon()`);
  res.swr_durante = { archivos: fichasEn().map(f => f.dataset.archivo), antes, estado: els["#cajon-estado"].textContent,
                      scroll: els["#cajon-lista"].scrollLeft, atenuada: els["#cajon-lista"].classList.contains("cargando"),
                      activas: fichasEn().filter(f => f.classList.contains("en-montaje")).length };
  await pausa();
  res.swr_despues = { archivos: fichasEn().map(f => f.dataset.archivo), estado: els["#cajon-estado"].textContent, scroll: els["#cajon-lista"].scrollLeft,
                      atenuada: els["#cajon-lista"].classList.contains("cargando"), activas: fichasEn().filter(f => f.classList.contains("en-montaje")).length };
  els["#cajon-lista"].scrollLeft = 0;

  // previsualizar: clic en la ficha de C (propuesto 0-8) y en la de A (primer hueco libre: 0)
  const vm = els["#lin-vm"];
  fichasEn()[2].oy.click(); await pausa();
  res.previa = { src: vm.src, oculto: vm.hidden, t: vm.currentTime, activa: fichasEn()[2].classList.contains("activa"), aviso: els["#lin-aviso"].textContent,
            clave: run(`CJ.previa`), titulo: els["#cajon-titulo"].textContent };
  els["#cajon-lista"].scrollLeft = 0; run(`pintarCajon()`);
  res.previa_tras_repintar = fichasEn().filter(f => f.classList.contains("activa")).map(f => f.dataset.archivo);
  run(`buscarLinea(3)`); await pausa();
  res.previa_cerrada = { oculto: vm.hidden, pausado: vm.paused, activa: fichasEn()[2].classList.contains("activa") };
  fichasEn()[0].oy.click(); await pausa();
  res.previa_a = vm.currentTime;
  run(`reproducirLinea()`);
  res.previa_cierra_al_reproducir = vm.hidden;
  run(`pausarLinea()`);

  // inicio de la previsualización
  res.inicios = run(`[inicioDePrevia({ duracion_s: 100, rangos: [] }),
    inicioDePrevia({ duracion_s: 100, rangos: [{ entrada_s: 0, salida_s: 30, estado: "elegido" }, { entrada_s: 30, salida_s: 40, estado: "descartado" }] }),
    inicioDePrevia({ duracion_s: 100, rangos: [{ entrada_s: 10, salida_s: 30, estado: "elegido" }] }),
    inicioDePrevia({ duracion_s: 20, rangos: [{ entrada_s: 0, salida_s: 20, estado: "elegido" }] }),
    inicioDePrevia({ duracion_s: 100, rangos: [{ entrada_s: 0, salida_s: 30, estado: "elegido" }, { entrada_s: 60, salida_s: 70, estado: "propuesto" }] })]`);

  // cerrar guarda el estado y quita la previsualización
  run(`alternarCajon(false)`);
  res.cerrado_guardado = almacen["montador.cajon"];
  res.cerrado_hidden = els["#cajon"].hidden;

  // virtualizado: 300 vídeos -> pocas fichas en el DOM, y al desplazarse cambian
  datosMaterial.d1 = Array.from({ length: 300 }, (_, i) => vid("V" + i + ".mp4", "09:00:00", 30, []));
  run(`CJ.cache.clear()`);
  run(`alternarCajon(true)`); await pausa();
  res.virt_n = fichasEn().length;
  res.virt_ancho = els["#cajon-lienzo"].style.width;
  res.virt_primera = fichasEn()[0].dataset.archivo;
  els["#cajon-lista"].scrollLeft = 138 * 150;
  rafs.length = 0;
  for (let k = 0; k < 5; k++) els["#cajon-lista"].oy.scroll();
  res.virt_rafs = rafs.length;                       // cinco eventos de scroll, un solo repintado
  fotograma();
  res.virt_n2 = fichasEn().length;
  res.virt_primera2 = fichasEn()[0].dataset.archivo;
  res.virt_quitadas = els["#cajon-lienzo"].children.filter(c => c.quitado).length > 0;
  els["#cajon-lista"].scrollLeft = 0; els["#cajon-lista"].oy.scroll(); fotograma();

  // un error del motor se dice, sin romper
  datosMaterial = {}; run(`CJ.cache.clear()`); run(`alternarCajon(false)`); run(`alternarCajon(true)`); await pausa();
  res.error_texto = els["#cajon-estado"].textContent;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


ARNES_CAJON_GESTOS = _PREFIJO_CAJON + r"""
const docOy = {};
document.addEventListener = (t, f) => { (docOy[t] = docOy[t] || []).push(f); };
document.removeEventListener = (t, f) => { docOy[t] = (docOy[t] || []).filter(g => g !== f); };
document.createElement = tag => Object.assign(new El(), { tag });
const timers = [];
ctx.setTimeout = (f, ms) => { timers.push({ f, ms }); return timers.length; };
ctx.clearTimeout = n => { if (timers[n - 1]) timers[n - 1].f = null; };
els[".tl-p-video"].getBoundingClientRect = () => ({ top: 0, bottom: 50, left: 0 });
const clipsEl = {};
els["#tl-scroll"].querySelector = () => null;
const baseQ = document.querySelector;
document.querySelector = sel => (sel.startsWith(".tl-clip[") ? (clipsEl[sel] = clipsEl[sel] || new El()) : baseQ(sel));
const vmOy = [];
els["#lin-vm"].addEventListener = (t, f) => { if (t === "loadedmetadata") vmOy.push(f); };
const claseEn = clave => (clipsEl[`.tl-clip[data-clave="${clave}"]`] || new El()).classList.contains("destino-sustituir");

const toma = (archivo, t, compases) => ({ archivo, entrada_s: 20, salida_s: 20 + compases * 2, trozo_entrada_s: 20, t_segmento_s: t,
  compases, duracion_clip_s: 60, trozo_salida_s: 30, voz: false, ancla: null, proxy: "proxies/" + archivo });
const MUS = { audio: "musica/x.mp3", desde_s: 10, duracion_s: 8, ganancia_db: 0, compases: [0, 2, 4, 6, 8] };
const lineaG = () => ({ titulo: "P", duracion_s: 12, segmentos: [
  { id: "d1", tipo: "clips", titulo: "Día 1", inicio_s: 0, duracion_s: 8, apertura_s: 0, musica: MUS, tomas: [toma("A.mp4", 0, 2), toma("B.mp4", 4, 2)], fotos: [], errores: [] },
  { id: "d2", tipo: "clips", titulo: "Día 2", inicio_s: 8, duracion_s: 4, apertura_s: 0, musica: null, tomas: [toma("D.mp4", 0, 2)], fotos: [], errores: [] }] });
const vid = (archivo, fecha, dur, rangos) => ({ archivo, proxy: "proxies/" + archivo, duracion_s: dur, fecha: "2026-11-10T" + fecha, hora: fecha.slice(0, 5), descripcion: "", dia: 1, rangos });
const R = (ref, ent, sal, estado) => ({ ref, entrada_s: ent, salida_s: sal, estado });
const A = "d1/A.mp4@20.0", B = "d1/B.mp4@20.0", C = "d1/C.mp4@5.0";
const fichasEn = () => els["#cajon-lienzo"].children.filter(c => !c.quitado);
const ficha = archivo => fichasEn().find(f => f.dataset.archivo === archivo);
const editar = () => fetches.filter(f => f.ruta.includes("/api/editar")).map(f => f.body);
const alts = () => fichasEn().filter(f => f.classList.contains("alternativa")).map(f => f.dataset.archivo);
const probar = f => f.children[0].children.find(c => c.className === "ficha-probar" && !c.quitado);
const ev = (x, y, extra = {}) => ({ button: 0, pointerId: 1, clientX: x, clientY: y, target: { closest: () => null }, ...extra });
const arrastrar = async (archivo, x, y, extra) => {          // pulsa la ficha, la mueve 40 veces hacia (x, y) y suelta
  ficha(archivo).oy.pointerdown(ev(300, 300));
  for (let k = 1; k <= 40; k++) for (const f of docOy.pointermove || []) f(ev(300 + (x - 300) * k / 40, 300 + (y - 300) * k / 40));
  fotograma();
  for (const f of docOy.pointerup || []) f(ev(x, y, extra));
  await pausa();
};
const res = {};
(async () => {
  run(`buscarLinea = () => {}; pintarPista = () => {}; pintarListaSegmentos = () => {}; pintarFichas = () => {};`);
  run(`st.pestana = "linea"; st.proyecto = { titulo: "P" }; L.pps = 10;`);
  datosLinea = lineaG();
  datosMaterial = {
    d1: [vid("A.mp4", "09:00:00", 100, [R(A, 20, 30, "elegido")]), vid("F.mp4", "09:00:30", 30, []), vid("B.mp4", "09:01:00", 40, [R(B, 20, 30, "elegido")]),
         vid("C.mp4", "09:02:30", 80, [R(C, 5, 9, "propuesto")]), vid("E.mp4", "09:30:00", 20, [])],
    d2: [vid("D.mp4", "10:00:00", 50, [])],
  };
  await run(`cargarLinea(null, st.seqNav)`); await pausa();
  run(`alternarCajon(true)`); await pausa();
  res.archivos = fichasEn().map(f => f.dataset.archivo);

  // --- destinos: funciones puras sobre la geometría del segmento (A 0-4 s, B 4-8 s, a 10 px/s) ---
  run(`CJ.segmento = L.items[0].seg`);
  ctx.__geo = run(`geometriaDeArrastre()`);
  res.geo = run(`__geo.huecos.map(h => [h.x, h.trasRef, h.tol])`);
  const dest = (px, py = 10) => { ctx.__p = [px, py]; return run(`(() => { const d = destinoDeArrastre(__geo, __p[0], __p[1]); return d && { tipo: d.tipo, trasRef: d.trasRef, x: d.x, ref: d.ref }; })()`); };
  res.destinos = { inicio: dest(2), entre: dest(41), clip_a: dest(20), clip_b: dest(60), final: dest(79), fuera_x: dest(95), antes: dest(-5), fuera_y: dest(40, 80), cerca_pero_clip: dest(55) };

  // --- arrastrar a un hueco: sin llamadas ni más de un fotograma mientras se mueve ---
  fetches.length = 0; rafs.length = 0; run(`EDL.pinturas = 0`);
  ficha("C.mp4").oy.pointerdown(ev(300, 300));
  for (let k = 1; k <= 40; k++) for (const f of docOy.pointermove || []) f(ev(300 - k * 5, 300 - k * 7));
  res.mov = { llamadas: fetches.length, rafs: rafs.length, pinturas: run(`EDL.pinturas`) };
  for (const f of docOy.pointermove || []) f(ev(140, 10));
  fotograma();
  const lineaIns = els[".tl-p-video"].children.find(c => c.className === "tl-fantasma");
  res.insercion = { left: lineaIns.children[0].style.left, display: lineaIns.children[0].style.display, pinturas: run(`EDL.pinturas`),
                    que: run(`CJ.gesto.que.textContent`) };
  const fan = run(`CJ.gesto.fan`);
  // sobre un clip: se marca el clip y se apaga la línea
  for (const f of docOy.pointermove || []) f(ev(120, 10));
  fotograma();
  res.sobre_clip = { linea: lineaIns.children[0].style.display, clase: claseEn("d1#0"), que: run(`CJ.gesto.que.textContent`) };
  for (const f of docOy.pointermove || []) f(ev(140, 10));
  fotograma();
  res.sin_clase = claseEn("d1#0");
  fetches.length = 0;
  respEditar = { status: 200, d: { lote: "L1", cambios: [] } };
  for (const f of docOy.pointerup || []) f(ev(140, 10));
  await pausa();
  res.hueco_propuesto = editar();
  res.limpio = { fan: fan.quitado === true, capa: lineaIns.quitado === true, claseEn: claseEn("d1#0"), oyentes: [(docOy.pointermove || []).length, (docOy.pointerup || []).length, (docOy.pointercancel || []).length], gesto: run(`CJ.gesto`) };
  res.recarga_invalida = pedidosMaterial.length;

  // --- hueco sin propuesto: trozo nuevo de 2 compases desde la primera parte libre; al principio y al final ---
  fetches.length = 0; await arrastrar("F.mp4", 140, 10); res.nuevo_tras_a = editar();
  fetches.length = 0; await arrastrar("F.mp4", 100, 10); res.nuevo_inicio = editar();
  fetches.length = 0; await arrastrar("E.mp4", 180, 10); res.nuevo_final = editar();
  fetches.length = 0; await arrastrar("A.mp4", 140, 10); res.nuevo_de_ficha_usada = editar();   // sus huecos libres: tras el trozo elegido (30)

  // --- soltar sobre un clip: sustituir con el mismo criterio ---
  fetches.length = 0; await arrastrar("F.mp4", 120, 10); res.sustituir_archivo = editar();
  fetches.length = 0; await arrastrar("C.mp4", 160, 10); res.sustituir_ref = editar();

  // --- nada se edita: fuera del segmento, fuera de la pista, Escape, un clic ---
  fetches.length = 0;
  await arrastrar("F.mp4", 400, 10); await arrastrar("F.mp4", 140, 90);
  res.fuera = editar(); res.fuera_aviso = els["#lin-estado"].textContent;
  ficha("F.mp4").oy.pointerdown(ev(300, 300)); for (const f of docOy.pointermove || []) f(ev(140, 10)); fotograma();
  res.escape = run(`cancelarGestoCajon()`);
  res.escape_sin_gesto = run(`cancelarGestoCajon()`);
  for (const f of docOy.pointerup || []) f(ev(140, 10)); await pausa();
  res.tras_escape = editar();
  // Esc con la ficha pulsada y sin mover: cancela el gesto (y el Esc de la Línea no borra la selección)
  ficha("F.mp4").oy.pointerdown(ev(300, 300));
  res.esc_pulsada = [run(`cancelarGestoCajon()`), run(`CJ.gesto`)];
  // pointercancel, pérdida de captura, botón soltado fuera y cambio de segmento a mitad: se cancela sin editar
  const arrancar = () => { ficha("F.mp4").oy.pointerdown(ev(300, 300)); for (const f of docOy.pointermove || []) f(ev(140, 10)); fotograma(); };
  arrancar(); const fan1 = run(`CJ.gesto.fan`);
  for (const f of docOy.pointercancel || []) f();
  res.cancel = { gesto: run(`CJ.gesto`), fan: fan1.quitado === true, oyentes: (docOy.pointermove || []).length };
  arrancar(); ficha("F.mp4").oy.lostpointercapture(); res.perdida = run(`CJ.gesto`);
  ficha("F.mp4").oy.pointerdown(ev(300, 300)); for (const f of docOy.pointermove || []) f(ev(140, 10)); fotograma();
  for (const f of docOy.pointermove || []) f(ev(150, 10, { buttons: 0 })); res.sin_boton = run(`CJ.gesto`);
  arrancar(); run(`CJ.sid = "d2"`); for (const f of docOy.pointerup || []) f(ev(140, 10)); await pausa();
  res.otro_segmento = { gesto: run(`CJ.gesto`), editar: editar().length }; run(`CJ.sid = "d1"`);
  // el motor lo rechaza: el mensaje sale en la barra de estado y la Línea no se recarga
  respEditar = { status: 400, d: { errores: ["rechazado por el motor"] } };
  const lin0 = fetches.filter(f => f.ruta.includes("/api/linea")).length;
  await arrastrar("F.mp4", 140, 10);
  res.rechazo = { texto: els["#lin-estado"].textContent, error: els["#lin-estado"].classList.contains("error"), editar: editar().length,
                  recargas: fetches.filter(f => f.ruta.includes("/api/linea")).length - lin0 };
  respEditar = { status: 200, d: { lote: "L1", cambios: [] } };
  fetches.length = 0;
  res.tags = { ficha: ficha("A.mp4").tag, abrir: ficha("A.mp4").children.find(c => c.className === "ficha-abrir").tag };
  const vm = els["#lin-vm"];
  ficha("F.mp4").oy.pointerdown(ev(300, 300)); for (const f of docOy.pointerup || []) f(ev(302, 300));
  res.clic_sin_mover = { editar: editar().length, oyentes: (docOy.pointerup || []).length };
  // el clic que llega tras arrastrar no previsualiza
  await arrastrar("F.mp4", 400, 10);
  ficha("F.mp4").oy.click(); res.clic_tras_arrastre = vm.hidden;
  // botón derecho o el botón Probar no arrastran
  ficha("F.mp4").oy.pointerdown(ev(300, 300, { button: 2 })); res.boton_derecho = run(`CJ.gesto`);
  ficha("F.mp4").oy.pointerdown(ev(300, 300, { target: { closest: s => (s === ".ficha-probar" ? {} : null) } })); res.sobre_probar = run(`CJ.gesto`);

  // --- alternativas con un clip elegido ---
  res.alt_sin = alts();
  run(`seleccionar("d1#0")`);
  res.alt_a = alts(); res.probar_en = fichasEn().filter(f => probar(f)).map(f => f.dataset.archivo);
  run(`seleccionar("d1#1")`);
  res.alt_b = alts();
  run(`seleccionar("d1#0"); seleccionar("d1#1", { aditivo: true })`);
  res.alt_dos = alts(); res.probar_dos = fichasEn().filter(f => probar(f)).length;
  run(`limpiarSeleccion()`);
  res.alt_limpio = alts();
  const elegidas = () => run(`[...L.seleccion]`), orden = () => run(`ejecutar("elegir_segmento")`);
  orden(); res.todo_el_segmento = elegidas(); orden(); res.toda_la_linea = elegidas(); orden(); res.otra_vez = elegidas();
  run(`seleccionarSegmento("d2"); seleccionarSegmento("d2")`); res.por_nombre = elegidas();
  run(`limpiarSeleccion()`);

  // --- probar: el candidato en bucle con la música; nada se edita hasta «Usar aquí» ---
  run(`seleccionar("d1#0")`);
  fetches.length = 0; timers.length = 0;
  probar(ficha("F.mp4")).oy.click({ stopPropagation() {} });
  const au = els["#lin-audio"];
  res.probar = { src: vm.src, t: vm.currentTime, oculto: vm.hidden, silenciado: vm.muted, audio_t: au.currentTime, audio_suena: !au.paused, audio_src: au.src,
                 usar: els["#cajon-usar"].hidden, parar: els["#cajon-parar"].hidden, texto: els["#prueba-texto"].textContent, barra: els["#prueba"].hidden,
                 timer_ms: timers[timers.length - 1].ms, editar: editar().length, activa: ficha("F.mp4").classList.contains("activa") };
  vm.currentTime = 3.9; au.currentTime = 99;
  timers[timers.length - 1].f();                                                 // vence el temporizador: vuelve al principio
  res.vuelta = { t: vm.currentTime, audio_t: au.currentTime, otro_timer: timers.length, editar: editar().length };
  // otra ficha con propuesto: empieza en él, dur = lo que dura el clip
  run(`seleccionar("d1#1")`);
  probar(ficha("C.mp4")).oy.click({ stopPropagation() {} });
  res.probar_c = { src: vm.src, t: vm.currentTime, timer_ms: timers[timers.length - 1].ms };
  // elegir otro clip cierra la prueba
  run(`seleccionar("d1#0")`);
  probar(ficha("F.mp4")).oy.click({ stopPropagation() {} });
  run(`seleccionar("d1#1")`);
  res.cierra_al_elegir = { oculto: vm.hidden, usar: els["#cajon-usar"].hidden, audio_pausado: au.paused, editar: editar().length };
  run(`seleccionar("d1#0")`);
  probar(ficha("F.mp4")).oy.click({ stopPropagation() {} });
  els["#cajon-parar"].oy.click();
  res.parar = { oculto: vm.hidden, usar: els["#cajon-usar"].hidden, audio_pausado: au.paused, editar: editar().length };
  probar(ficha("F.mp4")).oy.click({ stopPropagation() {} });
  res.cancelar_prueba_con_esc = run(`cancelarGestoCajon()`); res.tras_esc = vm.hidden;
  // una prueba vieja (metadatos que llegan tarde) no arma el temporizador de la nueva
  run(`seleccionar("d1#0")`);
  vm.readyState = 0; vmOy.length = 0; timers.length = 0;
  probar(ficha("F.mp4")).oy.click({ stopPropagation() {} });
  probar(ficha("B.mp4")).oy.click({ stopPropagation() {} });
  vmOy[0](); res.vieja = timers.filter(t => t.f).length;
  vmOy[1](); res.nueva = timers.filter(t => t.f).length;
  vm.readyState = 1;
  res.tags.probar = probar(ficha("F.mp4")).tag;
  probar(ficha("F.mp4")).oy.click({ stopPropagation() {} });
  respEditar = { status: 200, d: { lote: "L2", cambios: [] } };
  fetches.length = 0;
  run(`EDL.ocupado = true`); els["#cajon-usar"].oy.click(); await pausa();
  res.usar_ocupado = editar().length; run(`EDL.ocupado = false`);
  els["#cajon-usar"].oy.click(); els["#cajon-usar"].oy.click(); await pausa();
  res.usar = editar();
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _cajon_gestos():
    import json
    r = subprocess.run([NODE, "-e", ARNES_CAJON_GESTOS, "--", JS + "|" + JS_EDICION + "|" + JS_CAJON], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


def _cajon():
    import json
    r = subprocess.run([NODE, "-e", ARNES_CAJON, "--", JS + "|" + JS_EDICION + "|" + JS_CAJON], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(NODE, "no hay node")
class TestCajonGestos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _cajon_gestos()
        with open(os.path.join(WEB, "estudio.css"), encoding="utf-8") as f:
            cls.css = f.read()

    def test_elegir_todo_el_segmento(self):
        self.assertEqual(self.r["todo_el_segmento"], ["d1#0", "d1#1"])
        self.assertEqual((self.r["toda_la_linea"][:2], len(self.r["toda_la_linea"]) > 2), (["d1#0", "d1#1"], True))
        self.assertEqual(self.r["otra_vez"], ["d1#0", "d1#1"])
        self.assertTrue(self.r["por_nombre"] and all(x.startswith("d2#") for x in self.r["por_nombre"]))

    def test_destinos_hueco_clip_o_nada(self):
        r = self.r
        self.assertEqual(r["geo"], [[0, None, 10], [40, "d1/A.mp4@20.0", 10], [80, "d1/B.mp4@20.0", 10]])     # cortes del segmento, con su tolerancia
        d = r["destinos"]
        self.assertEqual(d["inicio"], {"tipo": "hueco", "trasRef": None, "x": 0})
        self.assertEqual(d["entre"]["trasRef"], "d1/A.mp4@20.0")
        self.assertEqual(d["final"]["trasRef"], "d1/B.mp4@20.0")
        self.assertEqual((d["clip_a"]["tipo"], d["clip_a"]["ref"]), ("clip", "d1/A.mp4@20.0"))
        self.assertEqual(d["cerca_pero_clip"]["tipo"], "clip")                                              # a 15 px del corte ya es el clip
        for k in ("fuera_x", "antes", "fuera_y"):
            self.assertIsNone(d[k])

    def test_arrastrar_no_llama_y_pinta_un_fotograma(self):
        r = self.r
        self.assertEqual(r["mov"], {"llamadas": 0, "rafs": 1, "pinturas": 0})         # 40 movimientos: ni una llamada, un fotograma pendiente
        self.assertEqual(r["insercion"], {"left": "40px", "display": "block", "pinturas": 1, "que": "Insertar aquí"})
        self.assertEqual(r["sobre_clip"], {"linea": "none", "clase": True, "que": "Sustituir este clip"})
        self.assertFalse(r["sin_clase"])
        self.assertEqual(r["limpio"], {"fan": True, "capa": True, "claseEn": False, "oyentes": [0, 0, 0], "gesto": None})

    def test_hueco_con_propuesto_elige_y_mueve(self):
        self.assertEqual(self.r["hueco_propuesto"], [       # una sola edición del motor: un lote, un deshacer, avisos intactos
            {"accion": "mover", "refs": ["d1/C.mp4@5.0"], "elegir": True, "tras": "d1/A.mp4@20.0"}])
        self.assertGreaterEqual(self.r["recarga_invalida"], 2)                         # tras editar se recarga la Línea y el cajón

    def test_hueco_sin_propuesto_crea_trozo_nuevo_de_2_compases(self):
        r = self.r
        base = {"accion": "nuevo", "sid": "d1", "compases": 2, "entrada_s": 0}
        self.assertEqual(r["nuevo_tras_a"], [{**base, "archivo": "F.mp4", "tras": "d1/A.mp4@20.0"}])
        self.assertEqual(r["nuevo_inicio"], [{**base, "archivo": "F.mp4", "inicio": True}])
        self.assertEqual(r["nuevo_final"], [{**base, "archivo": "E.mp4", "tras": "d1/B.mp4@20.0"}])
        self.assertEqual(r["nuevo_de_ficha_usada"][0]["entrada_s"], 0)                 # el primer hueco libre del vídeo

    def test_soltar_sobre_clip_sustituye(self):
        r = self.r
        self.assertEqual(r["sustituir_archivo"], [{"accion": "sustituir", "refs": ["d1/A.mp4@20.0"], "por_archivo": "F.mp4", "entrada_s": 0}])
        self.assertEqual(r["sustituir_ref"], [{"accion": "sustituir", "refs": ["d1/B.mp4@20.0"], "por_ref": "d1/C.mp4@5.0"}])

    def test_sin_efecto_no_edita(self):
        r = self.r
        self.assertEqual(r["fuera"], [])
        self.assertIn("Suelta la ficha", r["fuera_aviso"])
        self.assertIs(r["escape"], True)
        self.assertIs(r["escape_sin_gesto"], False)
        self.assertEqual(r["tras_escape"], [])
        self.assertEqual(r["clic_sin_mover"], {"editar": 0, "oyentes": 0})
        self.assertIs(r["clic_tras_arrastre"], True)                                   # el clic de después de arrastrar no previsualiza
        self.assertIsNone(r["boton_derecho"])
        self.assertIsNone(r["sobre_probar"])

    def test_gestos_cancelados_y_rechazados(self):
        r = self.r
        self.assertEqual(r["esc_pulsada"], [True, None])                              # Esc con la ficha pulsada: gesto cancelado y la selección queda
        self.assertEqual(r["cancel"], {"gesto": None, "fan": True, "oyentes": 0})     # pointercancel
        self.assertIsNone(r["perdida"])                                              # lostpointercapture
        self.assertIsNone(r["sin_boton"])                                            # buttons === 0
        self.assertEqual(r["otro_segmento"], {"gesto": None, "editar": 0})           # el cabezal cambió de segmento antes de soltar
        self.assertEqual(r["rechazo"], {"texto": "rechazado por el motor", "error": True, "editar": 1, "recargas": 0})
        self.assertEqual(r["vieja"], 0)                                              # la prueba vieja no arma nada
        self.assertEqual(r["nueva"], 1)
        self.assertEqual(r["usar_ocupado"], 0)                                       # con una edición en curso, «Usar aquí» no manda nada
        self.assertEqual(len(r["usar"]), 1)                                          # y un doble clic manda una sola
        self.assertEqual(r["tags"], {"ficha": "div", "abrir": "button", "probar": "button"})   # sin botones anidados

    def test_alternativas_con_un_clip_elegido(self):
        r = self.r
        self.assertEqual(r["alt_sin"], [])
        self.assertEqual(r["alt_a"], ["A.mp4", "F.mp4", "B.mp4"])                      # su vídeo y los grabados a menos de 2 min
        self.assertEqual(r["alt_b"], ["A.mp4", "F.mp4", "B.mp4", "C.mp4"])
        self.assertEqual((r["alt_dos"], r["probar_dos"], r["alt_limpio"]), ([], 0, []))     # con dos o ninguno elegido, nada
        self.assertEqual(r["probar_en"], r["alt_a"])                                   # «Probar» solo en las resaltadas

    def test_probar_en_bucle_con_musica_sin_editar(self):
        r = self.r
        p = r["probar"]
        self.assertTrue(p["src"].endswith("/proxies/F.mp4"))
        self.assertEqual((p["t"], p["oculto"], p["editar"], p["timer_ms"]), (0, False, 0, 4000))     # dura lo que el clip elegido
        self.assertEqual((p["silenciado"], p["audio_suena"], p["audio_t"]), (True, True, 10))       # la música de la Línea desde su sitio (desde_s + 0)
        self.assertTrue(p["audio_src"].endswith("/musica/x.mp3"))
        self.assertEqual((p["usar"], p["parar"], p["activa"]), (False, False, True))
        self.assertEqual((p["texto"], p["barra"]), ("Probando F en lugar de A", False))             # debajo del visor, qué se prueba y en lugar de qué
        self.assertEqual(r["vuelta"], {"t": 0, "audio_t": 10, "otro_timer": 2, "editar": 0})        # cada vuelta, al principio y rearmado
        self.assertEqual(r["probar_c"], {"src": "/proxies/C.mp4", "t": 5, "timer_ms": 4000})          # empieza en su propuesto
        for k in ("cierra_al_elegir", "parar"):
            self.assertEqual(r[k], {"oculto": True, "usar": True, "audio_pausado": True, "editar": 0})
        self.assertTrue(r["cancelar_prueba_con_esc"] and r["tras_esc"])

    def test_usar_aqui_sustituye(self):
        self.assertEqual(self.r["usar"], [{"accion": "sustituir", "refs": ["d1/A.mp4@20.0"], "por_archivo": "F.mp4", "entrada_s": 0}])

    def test_css_sin_bordes_de_acento(self):
        i = self.css.index("arrastrar una ficha del cajón")
        tramo = self.css[i:]
        self.assertNotIn("acento", tramo)
        self.assertNotRegex(tramo, r"border(?!-radius|: none)")
        self.assertRegex(tramo, r"\.cajon-lienzo > \.ficha \{[^}]*touch-action: none")
        self.assertIn(".tl-insercion", self.css)
        # las fichas de Claude (`span.ficha` del panel) no heredan nada del cajón: sus reglas llevan siempre el ámbito del cajón
        self.assertIsNone(re.search(r"^\.ficha(?:\.[\w-]+)*(?::\w+)? \{[^}]*(position: absolute|height: 62px|touch-action)", self.css, re.M))


# --- el panel «Fragmento» del cajón -------------------------------------------------------------------------------------------
ARNES_FRAGMENTO = ARNES_CAJON_GESTOS.split("\nconst toma = (archivo")[0] + r"""
const toma = (archivo, t, compases, extra = {}) => ({ archivo, entrada_s: 20, salida_s: 20 + compases * 2, trozo_entrada_s: 20, t_segmento_s: t,
  compases, duracion_clip_s: 60, trozo_salida_s: 30, voz: false, ancla: null, proxy: "proxies/" + archivo, ...extra });
const MUS = { audio: "musica/x.mp3", desde_s: 10, duracion_s: 8, ganancia_db: 0, compases: [0, 2, 4, 6, 8] };
const lineaG = () => ({ titulo: "P", duracion_s: 12, segmentos: [
  { id: "d1", tipo: "clips", titulo: "Día 1", inicio_s: 0, duracion_s: 8, apertura_s: 0, musica: MUS, tomas: [toma("A.mp4", 0, 2, { voz: true, comentario: "nota" }),
    toma("B.mp4", 4, 2, { tras: { archivo: "A.mp4", entrada_s: 20 } })], fotos: [], errores: [] },
  { id: "d2", tipo: "clips", titulo: "Día 2", inicio_s: 8, duracion_s: 4, apertura_s: 0, musica: null, tomas: [toma("D.mp4", 0, 2)], fotos: [], errores: [] }] });
const vid = (archivo, fecha, dur, rangos) => ({ archivo, proxy: "proxies/" + archivo, duracion_s: dur, fecha: "2026-11-10T" + fecha, hora: fecha.slice(0, 5), descripcion: "", dia: 1, rangos });
const R = (ref, ent, sal, estado) => ({ ref, entrada_s: ent, salida_s: sal, estado });
const A = "d1/A.mp4@20.0", B = "d1/B.mp4@20.0", C5 = "d1/C.mp4@5.0", C40 = "d1/C.mp4@40.0";
const material = () => ({
  d1: [vid("A.mp4", "09:00:00", 100, [R(A, 20, 30, "elegido")]), vid("B.mp4", "09:01:00", 40, [R(B, 20, 30, "elegido")]),
       vid("C.mp4", "09:02:30", 80, [R(C5, 5, 9, "propuesto"), R(C40, 40, 50, "descartado")]), vid("F.mp4", "09:30:00", 30, []),
       vid("G.mp4", "09:40:00", 30.035, [R("d1/G.mp4@10.0", 10, 15, "elegido")])],
  d2: [vid("D.mp4", "10:00:00", 50, [])],
});
const fichasEn = () => els["#cajon-lienzo"].children.filter(c => !c.quitado);
const ficha = archivo => fichasEn().find(f => f.dataset.archivo === archivo);
const editar = () => fetches.filter(f => f.ruta.includes("/api/editar")).map(f => f.body);
const recargas = () => fetches.filter(f => f.ruta.includes("/api/linea")).length;
const ev = (x, extra = {}) => ({ button: 0, pointerId: 1, clientX: x, clientY: 5, ...extra });
El.prototype.setAttribute = function (k, v) { (this.attrs = this.attrs || {})[k] = String(v); };
const E_ = id => els[id ? "#frag-" + id : "#frag"];
const vmEl = els["#lin-vm"];
let desenfoques = 0;
for (const l of ["entrada", "salida"]) E_("asa-" + l).blur = () => { desenfoques++; };
vmEl.currentTime = 0;
E_("barra").getBoundingClientRect = () => ({ left: 0, width: 200, top: 0, bottom: 14 });          // 200 px = todo el vídeo (con A: 0,5 s por px)
const moverA = x => { for (const f of docOy.pointermove || []) f(ev(x)); };
const soltarEn = async x => { for (const f of docOy.pointerup || []) f(ev(x)); await pausa(); };
const arrastrar = async (lado, x0, x1) => {          // pulsa el asa, la mueve en 20 pasos hasta x1 y suelta
  E_("asa-" + lado).oy.pointerdown(ev(x0));
  for (let k = 1; k <= 20; k++) moverA(x0 + (x1 - x0) * k / 20);
  fotograma();
  await soltarEn(x1);
};
const foto = () => ({
  visible: !E_("").hidden, tiempos: E_("tiempos").textContent, rango: [E_("rango").style.left, E_("rango").style.width, E_("rango").className],
  asas: [E_("asa-entrada").style.left, E_("asa-salida").style.left],
  trozos: E_("trozo").children.length, anadir: E_("anadir").textContent, inspector: els["#inspector"].hidden,
  estados: ["elegido", "descartado", "propuesto"].map(e => [e, E_("estado-" + e).classList.contains("activo"), E_("estado-" + e).disabled]),
  voz: [E_("voz").value, E_("voz").disabled], tras: [E_("tras").value, E_("tras").disabled], comentario: [E_("comentario").value, E_("comentario").disabled],
  aria: [E_("asa-entrada").attrs, E_("asa-salida").attrs, ["elegido", "descartado", "propuesto"].map(e => (E_("estado-" + e).attrs || {})["aria-pressed"])],
});
const res = {};
(async () => {
  run(`buscarLinea = () => { cerrarPrevia(); }; pintarPista = () => {}; pintarListaSegmentos = () => {}; pintarFichas = () => {};`);   // la buscarLinea de verdad cierra la previa
  run(`st.pestana = "linea"; st.proyecto = { titulo: "P" }; L.pps = 10;`);
  datosLinea = lineaG(); datosMaterial = material();
  await run(`cargarLinea(null, st.seqNav)`); await pausa();
  run(`alternarCajon(true)`); await pausa();
  res.sin_ficha = foto();

  // --- un trozo elegido: el monitor empieza en él y el panel lo enseña ---
  ficha("A.mp4").oy.click();
  res.a = foto(); res.a_t = vmEl.currentTime; res.a_titulo = E_("rango").title;
  res.a_opciones = E_("tras").children.map(o => [o.value, o.textContent]);

  // --- cada control manda su acción ---
  fetches.length = 0;
  E_("estado-elegido").oy.click(); res.estado_igual = editar().length;                        // ya lo está: nada
  E_("estado-descartado").oy.click(); await pausa(); res.estado = editar(); res.recargas_estado = recargas();
  fetches.length = 0; E_("voz").value = "ambiente"; E_("voz").oy.change(); await pausa(); res.voz = editar();
  fetches.length = 0; E_("comentario").value = "hola"; E_("comentario").oy.change(); await pausa(); res.comentario = editar();
  fetches.length = 0; E_("comentario").value = "nota "; E_("comentario").oy.change(); await pausa(); res.comentario_igual = editar();   // el mismo texto (sin contar espacios): nada
  fetches.length = 0; E_("tras").value = B; E_("tras").oy.change(); await pausa(); res.tras_clip = editar();
  fetches.length = 0; E_("tras").value = "inicio"; E_("tras").oy.change(); await pausa(); res.tras_inicio = editar();
  fetches.length = 0; E_("tras").value = ""; E_("tras").oy.change(); await pausa(); res.tras_su_hora = editar();
  fetches.length = 0; E_("tras").value = "fuera:X.mp4"; E_("tras").oy.change(); await pausa(); res.tras_fuera = editar();
  res.sigue_la_previa = { previa: run(`CJ.previa`), oculto: vmEl.hidden, panel: foto().visible };            // recargar la Línea no cierra la previsualización

  // --- el orden actual de un clip que va tras otro ---
  ficha("B.mp4").oy.click();
  res.b = foto(); res.b_opciones = E_("tras").children.map(o => o.value);

  // --- asas: nada hasta soltar; un gesto, una edición ---
  ficha("A.mp4").oy.click();
  fetches.length = 0; rafs.length = 0;
  E_("asa-salida").oy.pointerdown(ev(60));
  for (let k = 1; k <= 40; k++) moverA(60 + k);
  res.mov = { llamadas: fetches.length, rafs: rafs.length, pausado: vmEl.paused, oyentes: [(docOy.pointermove || []).length, (docOy.pointerup || []).length, (docOy.pointercancel || []).length] };
  fotograma();
  res.mov_visual = { t: vmEl.currentTime, tiempos: E_("tiempos").textContent, asa: E_("asa-salida").style.left, ancho: E_("rango").style.width };
  datosMaterial = material(); datosMaterial.d1[0].rangos = [R(A, 20, 50, "elegido")];
  await soltarEn(100);
  res.salida = editar(); res.salida_recargas = recargas();
  res.salida_monitor = { t: vmEl.currentTime, pausado: vmEl.paused };
  res.salida_panel = foto();                                                            // llegó el material nuevo: 20–50 s
  res.salida_limpio = { gesto: run(`CJ.asa`), oyentes: [(docOy.pointermove || []).length, (docOy.pointerup || []).length, (docOy.pointercancel || []).length] };

  // límites: el mínimo de un compás (2 s), el principio y el final del vídeo
  fetches.length = 0; await arrastrar("entrada", 40, 190); res.entrada_tope = editar();                      // más allá del fin: 50 − 2
  fetches.length = 0; await arrastrar("entrada", 40, -300); res.entrada_cero = editar();                     // por detrás del principio: 0
  fetches.length = 0; await arrastrar("salida", 100, 5); res.salida_minimo = editar();                       // por debajo del inicio: 20 + 2
  fetches.length = 0; await arrastrar("salida", 100, 900); res.salida_fin = editar();                        // más allá del vídeo: 100
  // sin moverse, o devolviendo el asa a su sitio: nada
  fetches.length = 0;
  E_("asa-salida").oy.pointerdown(ev(100)); await soltarEn(100); res.sin_mover = editar().length;
  E_("asa-salida").oy.pointerdown(ev(100)); moverA(130); moverA(100); fotograma(); await soltarEn(100); res.vuelta_al_sitio = editar().length;

  // el clic que sigue a soltar un asa no mueve el monitor; un clic en la barra, sí
  vmEl.currentTime = 7; E_("barra").oy.click(ev(80)); res.clic_tras_asa = vmEl.currentTime;
  await new Promise(r => setTimeout(r, 200));
  E_("barra").oy.click(ev(80)); res.clic_barra = vmEl.currentTime;

  // --- teclado ---
  datosMaterial = material(); await run(`cargarLinea(null, st.seqNav)`); await pausa(); ficha("A.mp4").oy.click(); fetches.length = 0;
  const tecla = (lado, key, extra = {}) => E_("asa-" + lado).oy.keydown({ key, preventDefault() {}, ...extra });
  tecla("salida", "ArrowRight"); await pausa(); tecla("salida", "ArrowLeft", { shiftKey: true }); await pausa();
  tecla("entrada", "ArrowRight", { shiftKey: true }); await pausa(); tecla("salida", "a"); await pausa();
  res.teclado = editar();
  desenfoques = 0; await arrastrar("salida", 60, 70); res.blur_al_soltar = desenfoques;         // el foco de un arrastre con puntero no se queda en el asa
  fetches.length = 0;
  tecla("salida", "End"); await pausa(); tecla("entrada", "Home"); await pausa(); tecla("entrada", "Home", { ctrlKey: true }); await pausa();
  res.teclado_extremos = editar();

  // --- rechazo del motor: el mensaje va a la barra de estado, no se recarga y el panel vuelve a lo que hay ---
  fetches.length = 0;
  respEditar = { status: 400, d: { errores: ["solapa con otro trozo del mismo vídeo"] } };
  const antes = foto();
  vmEl.currentTime = 11; vmEl.paused = false;
  await arrastrar("salida", 60, 90);
  res.rechazo_monitor = [vmEl.currentTime, vmEl.paused];                                  // el monitor vuelve a donde estaba
  res.rechazo = { texto: els["#lin-estado"].textContent, error: els["#lin-estado"].classList.contains("error"), editar: editar().length, recargas: recargas(),
                  igual: JSON.stringify(foto()) === JSON.stringify(antes), previa: run(`CJ.previa`), conservar: run(`CJ.conservar`) };
  const entradaAntes = run(`CJ.frag.entrada`);
  await arrastrar("entrada", 40, 60); res.rechazo_entrada = [entradaAntes, run(`CJ.frag.entrada`)];       // y el trozo que se sigue es el de antes
  respEditar = { status: 200, d: { lote: "L1", cambios: [] } };

  // --- Escape, puntero perdido, botón soltado fuera, otro botón, edición en curso y otro segmento: el asa vuelve sin editar ---
  fetches.length = 0;
  vmEl.currentTime = 11; vmEl.paused = false; desenfoques = 0;
  E_("asa-salida").oy.pointerdown(ev(60)); moverA(90); fotograma();
  res.monitor_arrastrando = [vmEl.currentTime, vmEl.paused];
  res.esc = [run(`cancelarGestoCajon()`), run(`CJ.asa`), E_("tiempos").textContent === antes.tiempos];
  res.esc_monitor = [vmEl.currentTime, vmEl.paused, desenfoques];
  E_("asa-salida").oy.pointerdown(ev(60)); moverA(90);
  for (const f of docOy.pointercancel || []) f();
  res.cancel = [run(`CJ.asa`), (docOy.pointermove || []).length];
  E_("asa-salida").oy.pointerdown(ev(60)); E_("asa-salida").oy.lostpointercapture(); res.perdida = run(`CJ.asa`);
  E_("asa-salida").oy.pointerdown(ev(60)); moverA(80); for (const f of docOy.pointermove || []) f(ev(90, { buttons: 0 })); res.sin_boton = run(`CJ.asa`);
  E_("asa-salida").oy.pointerdown(ev(60, { button: 2 })); res.boton_derecho = run(`CJ.asa`);
  run(`EDL.ocupado = true`); E_("asa-salida").oy.pointerdown(ev(60)); res.ocupado = run(`CJ.asa`); tecla("salida", "ArrowRight"); run(`EDL.ocupado = false`);
  E_("asa-salida").oy.pointerdown(ev(60)); moverA(80); run(`CJ.sid = "d2"`);
  await soltarEn(80); run(`CJ.sid = "d1"`);
  res.otro_segmento = { asa: run(`CJ.asa`), panel: foto().visible };
  res.sin_ediciones = editar().length;

  // --- límites con milésimas: las centésimas hacia dentro ---
  res.lim = [run(`limitesDeAsa("salida", { entrada: 7.865, salida: 12, min: 2.003, dur: 30.035 })`), run(`limitesDeAsa("entrada", { entrada: 7.865, salida: 12.135, min: 2.003, dur: 30.035 })`),
             run(`limitesDeAsa("entrada", { entrada: 0, salida: 2.57, min: 2, dur: 30 })`)];
  ficha("G.mp4").oy.click(); fetches.length = 0;
  await arrastrar("salida", 30, 900); res.g_salida = editar();                           // 30,035 de vídeo: ni 30,04
  res.g_aria = foto().aria;

  // --- varios trozos: el selector elige cuál se edita ---
  ficha("C.mp4").oy.click();
  res.c = foto(); res.c_t = vmEl.currentTime;
  const filas = () => E_("trozo").children.map(o => [o.dataset.ref, o.className, ...o.children.slice(1).map(s => s.textContent)]), fila = ref => E_("trozo").children.find(o => o.dataset.ref === ref).oy.click();
  res.c_lista = filas();
  res.c_otros = run(`CJ.frag.otros.length`);
  fila(C40);
  res.c2 = foto(); res.c2_t = vmEl.currentTime; res.c2_otros = run(`CJ.frag.otros.length`);
  fetches.length = 0; E_("estado-elegido").oy.click(); await pausa(); res.c2_estado = editar();
  fetches.length = 0; E_("asa-entrada").oy.pointerdown(ev(100)); moverA(110); await soltarEn(110); res.c2_asa = editar();       // 0,4 s por px: 40 + 4
  fila(C5);
  res.c_propuesto = foto();                                                             // un propuesto no enseña voz, orden ni comentario que no tiene
  fetches.length = 0; E_("estado-descartado").oy.click(); await pausa(); res.c1_estado = editar();

  // --- otro fragmento de un vídeo que ya tiene, y los de la barra se eligen con un clic ---
  E_("nuevo").oy.click();
  res.nuevo = { lista: filas(), rango: foto().rango[2], anadir: foto().anadir, otros: run(`CJ.frag.otros.length`), boton: E_("nuevo").disabled };
  fetches.length = 0; E_("anadir").oy.click(); await pausa(); res.nuevo_anade = editar();
  await new Promise(r => setTimeout(r, 170));
  run(`CJ.frag.nuevo = true; pintarFragmento()`); run(`CJ.frag.otros[1]`).oy.click({ stopPropagation() {} });
  res.clic_en_otro = foto().tiempos;
  // --- el botón principal quita lo que está puesto ---
  ficha("A.mp4").oy.click(); fetches.length = 0; E_("anadir").oy.click(); await pausa(); res.quitar = editar();

  // --- sin trozos: rango + «Añadir al montaje» ---
  ficha("F.mp4").oy.click();
  res.f = foto(); res.f_t = vmEl.currentTime;
  fetches.length = 0;
  E_("asa-salida").oy.pointerdown(ev(5)); for (let k = 1; k <= 10; k++) moverA(5 + k * 4); fotograma(); await soltarEn(45);   // 0,15 s por px
  res.f_asa = { editar: editar().length, tiempos: foto().tiempos };                     // el borrador cambia en memoria; el motor no se entera
  await arrastrar("entrada", 0, 10); res.f_entrada = foto().tiempos;
  E_("voz").value = "voz"; E_("voz").oy.change();
  E_("tras").value = "inicio"; E_("tras").oy.change();
  res.f_tras_opciones = E_("tras").children.map(o => o.value);
  fetches.length = 0; datosMaterial = material(); datosMaterial.d1[3].rangos = [R("d1/F.mp4@1.5", 1.5, 10.05, "elegido")];
  E_("anadir").oy.click(); await pausa();
  res.f_nuevo = editar();
  res.f_despues = foto();                                                               // ya tiene trozo: el panel lo edita
  fetches.length = 0; E_("estado-descartado").oy.click(); await pausa(); res.f_estado = editar();
  // con un clip al que ir detrás
  datosMaterial = material(); await run(`cargarLinea(null, st.seqNav)`); await pausa(); ficha("F.mp4").oy.click();
  E_("tras").value = B; E_("tras").oy.change(); fetches.length = 0; E_("anadir").oy.click(); await pausa(); res.f_nuevo_tras = editar();

  // --- un comentario tecleado y sin confirmar se guarda al cerrar el panel ---
  datosMaterial = material(); await run(`cargarLinea(null, st.seqNav)`); await pausa(); ficha("A.mp4").oy.click(); fetches.length = 0;
  E_("comentario").value = "pendiente";
  run(`buscarLinea(2)`); await pausa();
  res.comentario_al_cerrar = { editar: editar(), panel: foto().visible, previa: run(`CJ.previa`), oculto: vmEl.hidden };
  // sin fichas (error del material) se cierra todo, también el monitor
  ficha("A.mp4").oy.click(); fetches.length = 0;
  run(`vaciarCajon("No se pudo cargar el material")`);
  res.vaciado = { panel: foto().visible, previa: run(`CJ.previa`), oculto: vmEl.hidden, frag: run(`CJ.frag`) };
  datosMaterial = material(); run(`CJ.sid = null; alternarCajon(false); alternarCajon(true)`); await pausa();

  // --- probar es solo mirar: sin panel ---
  datosMaterial = material(); await run(`cargarLinea(null, st.seqNav)`); await pausa();
  run(`seleccionar("d1#0")`);
  const probar = f => f.children[0].children.find(c => c.className === "ficha-probar" && !c.quitado);
  probar(ficha("B.mp4")).oy.click({ stopPropagation() {} });
  res.probando = foto().visible;
  run(`cerrarPrevia()`);
  ficha("A.mp4").oy.click(); res.abierta = foto().visible; run(`buscarLinea(2)`); res.cabezal = [foto().visible, vmEl.hidden];
  ficha("A.mp4").oy.click(); run(`alternarCajon(false)`); res.cerrar_cajon = foto().visible;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


def _fragmento():
    import json
    r = subprocess.run([NODE, "-e", ARNES_FRAGMENTO, "--", JS + "|" + JS_EDICION + "|" + JS_CAJON], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


REF_A = "d1/A.mp4@20.0"


@unittest.skipUnless(NODE, "no hay node")
class TestCajonFragmento(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _fragmento()
        with open(os.path.join(WEB, "estudio.css"), encoding="utf-8") as f:
            cls.css = f.read()
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            cls.html = f.read()

    def test_aparece_al_elegir_una_ficha_con_su_trozo(self):
        r = self.r
        self.assertFalse(r["sin_ficha"]["visible"])
        a = r["a"]
        self.assertTrue(a["visible"])
        self.assertEqual(r["a_t"], 20)                                                   # el monitor empieza en el trozo que edita el panel
        self.assertEqual(a["tiempos"], "De 20,00 a 30,00 s · dura 10,00 s")
        self.assertEqual(a["rango"], ["20.00%", "10.00%", "frag-rango elegido"])         # sobre el vídeo entero (100 s)
        self.assertEqual(a["asas"], ["20.00%", "30.00%"])
        self.assertEqual((a["trozos"], a["anadir"], a["inspector"]), (1, "Quitar del montaje", True))      # sus fragmentos ocupan el sitio del inspector
        self.assertFalse(r["sin_ficha"]["inspector"])
        self.assertEqual(a["estados"], [["elegido", True, False], ["descartado", False, False], ["propuesto", False, False]])
        self.assertEqual((a["voz"], a["comentario"], a["tras"]), (["voz", False], ["nota", False], ["", False]))   # los datos del clip en la Línea

    def test_orden_con_los_textos_de_escenas(self):
        r = self.r
        self.assertEqual(r["a_opciones"], [["", "En su hora"], ["inicio", "Al principio del segmento"], ["d1/B.mp4@20.0", "Después de 09:01 B.mp4 (20,0 s)"]])
        self.assertEqual(r["b"]["tras"], ["d1/A.mp4@20.0", False])                       # B va tras A: lo marca
        self.assertEqual(r["b_opciones"], ["", "inicio", "d1/A.mp4@20.0"])               # y no se ofrece a sí mismo

    def test_cada_control_manda_su_accion(self):
        r = self.r
        self.assertEqual(r["estado_igual"], 0)
        self.assertEqual(r["estado"], [{"accion": "estado", "refs": [REF_A], "estado": "descartado"}])
        self.assertEqual(r["voz"], [{"accion": "sonido", "refs": [REF_A], "modo": "ambiente"}])
        self.assertEqual(r["comentario"], [{"accion": "comentario", "refs": [REF_A], "texto": "hola"}])
        self.assertEqual(r["comentario_igual"], [])
        self.assertEqual(r["tras_clip"], [{"accion": "mover", "refs": [REF_A], "tras": "d1/B.mp4@20.0"}])
        self.assertEqual(r["tras_inicio"], [{"accion": "mover", "refs": [REF_A], "inicio": True}])
        self.assertEqual(r["tras_su_hora"], [{"accion": "mover", "refs": [REF_A], "en_su_hora": True}])
        self.assertEqual(r["tras_fuera"], [])                                            # «ya no está elegido» no es un destino

    def test_editar_recarga_y_conserva_la_previsualizacion(self):
        r = self.r
        self.assertEqual(r["recargas_estado"], 1)                                        # una recarga de la Línea por edición
        self.assertEqual(r["sigue_la_previa"], {"previa": "A.mp4", "oculto": False, "panel": True})     # buscarLinea cierra la previa; con una edición del panel, no

    def test_arrastrar_un_asa_no_llama_hasta_soltar(self):
        r = self.r
        self.assertEqual(r["mov"], {"llamadas": 0, "rafs": 1, "pausado": True, "oyentes": [1, 1, 1]})     # 40 movimientos: ni una llamada y un fotograma pendiente
        v = r["mov_visual"]
        self.assertEqual(v["t"], 50)                                                     # el monitor salta al punto del asa (30 s + 40 px · 0,5 s/px)
        self.assertEqual((v["tiempos"], v["asa"], v["ancho"]), ("De 20,00 a 50,00 s · dura 30,00 s", "50.00%", "30.00%"))

    def test_soltar_manda_una_sola_edicion(self):
        r = self.r
        self.assertEqual(r["salida"], [{"accion": "ajustar", "refs": [REF_A], "salida": 50}])
        self.assertEqual(r["salida_recargas"], 1)
        self.assertEqual(r["salida_monitor"], {"t": 48.5, "pausado": False})            # enseña el último segundo y medio antes del fin y reproduce
        self.assertEqual(r["salida_panel"]["tiempos"], "De 20,00 a 50,00 s · dura 30,00 s")                # con el material nuevo
        self.assertEqual(r["salida_limpio"], {"gesto": None, "oyentes": [0, 0, 0]})

    def test_limites_del_video_y_minimo_de_un_compas(self):
        r = self.r
        self.assertEqual(r["entrada_tope"], [{"accion": "ajustar", "refs": [REF_A], "entrada": 48}])     # el inicio no pasa del fin (50) menos el compás (2 s)
        self.assertEqual(r["entrada_cero"], [{"accion": "ajustar", "refs": [REF_A], "entrada": 0}])
        self.assertEqual(r["salida_minimo"], [{"accion": "ajustar", "refs": [REF_A], "salida": 22}])
        self.assertEqual(r["salida_fin"], [{"accion": "ajustar", "refs": [REF_A], "salida": 100}])        # ni más allá del vídeo
        self.assertEqual((r["sin_mover"], r["vuelta_al_sitio"]), (0, 0))

    def test_clic_en_la_barra_lleva_el_monitor(self):
        self.assertEqual(self.r["clic_tras_asa"], 7)                                    # el clic que sigue a soltar un asa no mueve nada
        self.assertEqual(self.r["clic_barra"], 40)                                      # 80 px de 200 → 40 s de 100

    def test_flechas_en_el_asa(self):
        self.assertEqual(self.r["teclado"], [{"accion": "ajustar", "refs": [REF_A], "salida": 30.1},
                                              {"accion": "ajustar", "refs": [REF_A], "salida": 29},        # con Mayús, 1 s
                                              {"accion": "ajustar", "refs": [REF_A], "entrada": 21}])      # y otra tecla no hace nada

    def test_rechazo_del_motor_va_a_la_barra_sin_recargar(self):
        r = self.r["rechazo"]
        self.assertEqual(r["texto"], "solapa con otro trozo del mismo vídeo")
        self.assertTrue(r["error"])
        self.assertEqual((r["editar"], r["recargas"]), (1, 0))                           # se intentó una vez y no se recargó
        self.assertTrue(r["igual"])                                                      # el panel vuelve a lo que había
        self.assertEqual((r["previa"], r["conservar"]), ("A.mp4", False))

    def test_aria_de_las_asas_y_de_los_estados(self):
        a = self.r["a"]["aria"]
        self.assertEqual(a[0], {"aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": "20", "aria-valuetext": "20,00 s"})
        self.assertEqual(a[1]["aria-valuetext"], "30,00 s")
        self.assertEqual(a[2], ["true", "false", "false"])                              # aria-pressed en Elegir, Descartar y Propuesto

    def test_el_asa_suelta_el_foco_y_hay_extremos_de_teclado(self):
        r = self.r
        self.assertEqual(r["blur_al_soltar"], 1)
        self.assertEqual(r["teclado_extremos"], [{"accion": "ajustar", "refs": [REF_A], "salida": 100},     # Fin: hasta el final del vídeo
                                                  {"accion": "ajustar", "refs": [REF_A], "entrada": 0}])   # Inicio; con Ctrl no es del asa

    def test_centesimas_hacia_dentro(self):
        r = self.r
        self.assertEqual(r["lim"], [[9.87, 30.03], [0, 10.13], [0, 0.57]])
        self.assertEqual(r["g_salida"], [{"accion": "ajustar", "refs": ["d1/G.mp4@10.0"], "salida": 30.03}])   # nunca pasa del vídeo (30,035)

    def test_rechazo_y_cancelacion_devuelven_el_monitor_y_el_trozo(self):
        r = self.r
        self.assertEqual(r["rechazo_monitor"], [11, False])
        self.assertEqual(r["rechazo_entrada"][0], r["rechazo_entrada"][1])               # el trozo que se sigue no cambia si el motor rechaza
        self.assertNotEqual(r["monitor_arrastrando"][0], 11)
        self.assertEqual(r["monitor_arrastrando"][1], True)                              # mientras se arrastra, en pausa en el punto del asa
        self.assertEqual(r["esc_monitor"][:2], [11, False])                              # Esc: donde estaba y sonando como antes
        self.assertEqual(r["esc_monitor"][2], 1)

    def test_comentario_sin_confirmar_se_guarda_al_cerrar_y_sin_fichas_se_cierra_todo(self):
        c = self.r["comentario_al_cerrar"]
        self.assertEqual(c["editar"], [{"accion": "comentario", "refs": [REF_A], "texto": "pendiente"}])
        self.assertEqual((c["panel"], c["previa"], c["oculto"]), (False, None, True))
        v = self.r["vaciado"]
        self.assertEqual((v["panel"], v["previa"], v["oculto"], v["frag"]), (False, None, True, None))

    def test_gestos_cancelados_no_editan(self):
        r = self.r
        self.assertEqual(r["esc"], [True, None, True])
        self.assertEqual(r["cancel"], [None, 0])
        self.assertIsNone(r["perdida"])
        self.assertIsNone(r["sin_boton"])
        self.assertIsNone(r["boton_derecho"])
        self.assertIsNone(r["ocupado"])                                                  # con una edición en curso, ni asas ni flechas
        self.assertEqual(r["otro_segmento"]["asa"], None)
        self.assertEqual(r["sin_ediciones"], 0)

    def test_varios_trozos_el_selector_cambia_de_objetivo(self):
        r = self.r
        self.assertEqual(r["c_lista"], [["d1/C.mp4@5.0", "frag-item activo", "5,0 – 9,0 s", "4,0 s", "Propuesto"],       # empieza por el propuesto
                                         ["d1/C.mp4@40.0", "frag-item", "40,0 – 50,0 s", "10,0 s", "Descartado"]])
        self.assertEqual((r["c"]["anadir"], r["c_t"]), ("Añadir al montaje", 5))
        self.assertEqual(r["c"]["rango"][2], "frag-rango propuesto")
        self.assertEqual(r["c_otros"], 1)                                                # el otro trozo, tenue sobre la barra
        self.assertEqual(r["c2"]["tiempos"], "De 40,00 a 50,00 s · dura 10,00 s")
        self.assertEqual((r["c2_t"], r["c2"]["rango"][2], r["c2_otros"]), (40, "frag-rango descartado", 1))
        self.assertEqual(r["c2_estado"], [{"accion": "estado", "refs": ["d1/C.mp4@40.0"], "estado": "elegido"}])
        self.assertEqual(r["c2_asa"], [{"accion": "ajustar", "refs": ["d1/C.mp4@40.0"], "entrada": 44}])
        self.assertEqual(r["c1_estado"], [{"accion": "estado", "refs": ["d1/C.mp4@5.0"], "estado": "descartado"}])

    def test_otro_fragmento_del_mismo_video_y_quitar(self):
        n = self.r["nuevo"]
        self.assertEqual([f[1:2] + f[-1:] for f in n["lista"]], [["frag-item", "Propuesto"], ["frag-item", "Descartado"], ["frag-item activo", "Sin añadir"]])
        self.assertEqual((n["rango"], n["anadir"], n["otros"], n["boton"]), ("frag-rango borrador", "Añadir al montaje", 2, True))
        self.assertEqual([(c["accion"], c["archivo"], c["entrada_s"], c["salida_s"]) for c in self.r["nuevo_anade"]], [("nuevo", "C.mp4", 0, 4.05)])     # desde el primer hueco libre
        self.assertTrue(self.r["clic_en_otro"].startswith("De 40,00 a 50,00 s"))
        self.assertEqual(self.r["quitar"], [{"accion": "estado", "refs": [REF_A], "estado": "descartado"}])

    def test_un_trozo_no_elegido_no_ensena_datos_que_no_tiene(self):
        c = self.r["c_propuesto"]
        self.assertEqual(c["estados"], [["elegido", False, False], ["descartado", False, False], ["propuesto", True, False]])
        self.assertEqual((c["voz"], c["tras"], c["comentario"]), (["mudo", True], ["", True], ["", True]))   # desactivados, no inventados

    def test_sin_trozos_define_un_rango_y_lo_anade(self):
        r = self.r
        f = r["f"]
        self.assertEqual(r["f_t"], 0)
        self.assertTrue(f["tiempos"].startswith("De 0,00 a 4,05 s"))                        # dos compases (4 s + margen) desde su primer hueco
        self.assertEqual((f["anadir"], f["trozos"], f["rango"][2]), ("Añadir al montaje", 1, "frag-rango borrador"))
        self.assertTrue(all(e[1] is False and e[2] is True for e in f["estados"]))
        self.assertEqual((f["comentario"][1], f["voz"][1]), (True, False))
        self.assertEqual(r["f_asa"]["editar"], 0)                                        # el borrador solo cambia en memoria
        self.assertTrue(r["f_asa"]["tiempos"].startswith("De 0,00 a 10,05 s"))
        self.assertTrue(r["f_entrada"].startswith("De 1,50 a 10,05 s"))
        self.assertEqual(r["f_tras_opciones"], ["", "inicio", "d1/A.mp4@20.0", "d1/B.mp4@20.0"])
        self.assertEqual(r["f_nuevo"], [{"accion": "nuevo", "sid": "d1", "archivo": "F.mp4", "entrada_s": 1.5, "salida_s": 10.05, "voz": True, "inicio": True}])
        self.assertEqual((r["f_despues"]["anadir"], r["f_despues"]["rango"][2]), ("Quitar del montaje", "frag-rango elegido"))   # al llegar el trozo nuevo, el panel lo edita
        self.assertEqual(r["f_estado"], [{"accion": "estado", "refs": ["d1/F.mp4@1.5"], "estado": "descartado"}])
        self.assertEqual(r["f_nuevo_tras"], [{"accion": "nuevo", "sid": "d1", "archivo": "F.mp4", "entrada_s": 0, "salida_s": 4.05, "tras": "d1/B.mp4@20.0"}])

    def test_probar_cerrar_y_mover_el_cabezal_cierran_el_panel(self):
        r = self.r
        self.assertFalse(r["probando"])
        self.assertTrue(r["abierta"])
        self.assertEqual(r["cabezal"], [False, True])
        self.assertFalse(r["cerrar_cajon"])

    def test_html_y_css(self):
        for i in ("frag", "frag-barra", "frag-rango", "frag-asa-entrada", "frag-asa-salida", "frag-trozo", "frag-anadir", "frag-voz", "frag-tras", "frag-comentario",
                  "frag-estado-elegido", "frag-estado-descartado", "frag-estado-propuesto"):
            self.assertIn(f'id="{i}"', self.html)
        self.assertRegex(self.html, r'id="frag-asa-entrada"[^>]*role="slider"')
        self.assertRegex(self.css, r"\.frag-asa \{[^}]*touch-action: none")
        tramo = self.css[self.css.index("el cajón de material"):self.css.index("arrastrar una ficha del cajón")]
        self.assertNotRegex(tramo, r"--acento")                                          # nada de bordes ni contornos del acento


# --- el autoguardado de Escenas conserva los campos de efectos del trozo --------------------------------------------------------
ARNES_CAMPOS = ARNES_EDICION.split("// 2 segmentos de 120 bpm")[0] + r"""
(async () => {
  for (let k = 0; k < 40; k++) await esperar();
  const EFECTOS = { sonido: "ambiente", nivel_db: -9, zoom: "acercar", zoom_pct: 12, fundido_img_entrada_s: 0.5, fundido_img_salida_s: 0.25 };
  ctx.__trozos = [
    { archivo: "A.mp4", entrada_s: 1, salida_s: 5, estado: "elegido", ancla: null, voz: false, origen: "propuesta", ...EFECTOS, _id: 1, _el: null, fecha: "x" },
    { archivo: "B.mp4", entrada_s: 2, salida_s: 6, estado: "elegido", ancla: null, voz: true, origen: "propuesta", volumen_db: -3, _id: 2 }];
  run(`st.esc.trozos = __trozos`);
  run(`ajustar(st.esc.trozos[0], "salida_s", 7, false, false)`);             // se edita otra cosa
  const cuerpo = run(`paraServidor()`);
  // ambiente → «Con voz» → sin voz: el servidor quitó `sonido` al marcar la voz y no debe volver
  run(`cambiar(st.esc.trozos[0], { voz: true })`);
  const conVoz = run(`paraServidor()`)[0];
  run(`cambiar(st.esc.trozos[0], { voz: false })`);
  console.log(JSON.stringify({ cuerpo, efectos: EFECTOS, conVoz, sinVoz: run(`paraServidor()`)[0] }));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(NODE, "no hay node")
class TestAutoguardadoConservaEfectos(unittest.TestCase):
    def test_marcar_voz_quita_el_ambiente_y_desmarcarla_no_lo_resucita(self):
        import json
        r = subprocess.run([NODE, "-e", ARNES_CAMPOS, "--", JS], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout.strip().splitlines()[-1])
        for cuerpo, voz in ((d["conVoz"], True), (d["sinVoz"], False)):
            self.assertEqual(cuerpo["voz"], voz)
            self.assertNotIn("sonido", cuerpo)
            self.assertNotIn("nivel_db", cuerpo)
            self.assertEqual(cuerpo["zoom"], "acercar")                      # lo demás se conserva

    def test_los_campos_de_efectos_viajan_en_el_guardado(self):
        import json
        r = subprocess.run([NODE, "-e", ARNES_CAMPOS, "--", JS], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout.strip().splitlines()[-1])
        a, b = d["cuerpo"]
        self.assertEqual(a["salida_s"], 7)
        for k, v in d["efectos"].items():
            self.assertEqual(a[k], v, k)                                   # mover un asa no borra sonido, zoom ni fundidos de imagen
        self.assertNotIn("sonido", json.dumps(b))                          # y un trozo sin efectos no inventa ninguno
        self.assertEqual(b["volumen_db"], -3)
        with open(os.path.join(WEB, "estudio.js"), encoding="utf-8") as f:
            self.assertIn("E.trozos = d.trozos.map(t => ({ ...t, _id: st.sigId++ }))", f.read())   # al cargar se conserva todo lo que trae el trozo


@unittest.skipUnless(NODE, "no hay node")
class TestCajonMaterial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = _cajon()

    def test_ruta_a_la_op(self):
        r = subprocess.run([NODE, "-e", r"""
const fs = require("fs"), vm = require("vm");
const src = fs.readFileSync(process.argv[process.argv.length - 1], "utf8");
const m = src.match(/function rutaAOp[\s\S]*?\n}\n/)[0];
const ctx = vm.createContext({ URLSearchParams, decodeURIComponent });
vm.runInContext(m, ctx);
console.log(JSON.stringify([vm.runInContext('rutaAOp("GET", "/api/material?sid=dia%201")', ctx), vm.runInContext('rutaAOp("GET", "/api/material")', ctx)]));
""", "--", JS], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        import json
        self.assertEqual(json.loads(r.stdout), [{"op": "material", "args": {"sid": "dia 1"}}, None])

    def test_html_tiene_cajon_boton_monitor_y_script(self):
        with open(os.path.join(RAIZ, "montador", "estudio_web", "index.html"), encoding="utf-8") as f:
            h = f.read()
        for trozo in ('id="cajon"', 'id="cajon-lista"', 'id="tl-cajon"', 'id="lin-vm"', 'src="cajon.js"'):
            self.assertIn(trozo, h)

    def test_buscar(self):
        self.assertEqual(self.r["busca"], {
            "horreo": ["A.mp4", "B.mp4"], "estado": "2 de 4", "desde": 12, "nuevo": {"ref": None, "entrada_s": 12},
            "usado": 0,                                                       # el momento ya está en el montaje: se ofrece lo libre
            "dos": ["B.mp4"], "titulo": "B.mp4 · 0:12 – hórreo con montaña", "rio": ["C.mp4"], "nombre": ["E.mp4"], "nada": [],
            "cabra": 36, "pueblo": 0, "todas": ["A.mp4", "B.mp4", "C.mp4", "E.mp4"]})

    def test_cerrado_no_pide_nada(self):
        self.assertEqual(self.r["cerrado_pide"], 0)
        self.assertTrue(self.r["cerrado_oculto"])

    def test_abrir_pide_el_segmento_del_cabezal_y_guarda_el_estado(self):
        self.assertEqual(self.r["abierto_pedidos"], ["d1"])
        self.assertTrue(self.r["abierto_visible"])
        self.assertEqual(self.r["guardado"], "1")
        self.assertEqual(self.r["cerrado_guardado"], "0")
        self.assertTrue(self.r["cerrado_hidden"])
        self.assertIn("Día 1", self.r["titulo"])
        self.assertEqual(self.r["estado_txt"], "4 vídeos")

    def test_pinta_una_ficha_por_video_en_orden(self):
        self.assertEqual(self.r["archivos"], ["A.mp4", "B.mp4", "C.mp4", "E.mp4"])
        a, b, c, e = self.r["fichas"]
        self.assertEqual((a["hora"], a["dur"]), ("09:00:00", "1:40"))
        self.assertEqual(b["dur"], "40 s")
        self.assertTrue(a["mini"].endswith("proxies/A.mp4#t=0.1"))       # sin hoja: el proxy
        self.assertEqual(b["hoja"], 'url("/hojas/B.jpg")')               # con hoja: su primer fotograma (sin usar: el 0)
        self.assertEqual(b["pos"], "0px -11px")

    def test_marcada_si_esta_en_el_montaje(self):
        a, b, c, e = self.r["fichas"]
        self.assertEqual([x["montaje"] for x in self.r["fichas"]], [True, False, False, False])
        self.assertEqual([x["marca"] for x in self.r["fichas"]], [True, False, False, False])

    def test_barra_de_rangos_por_estado(self):
        a, b, c, e = self.r["fichas"]
        self.assertEqual(a["rangos"], [["rango elegido", "10.00%", "20.00%"], ["rango descartado", "50.00%", "10.00%"]])
        self.assertEqual(b["rangos"], [])
        self.assertEqual(c["rangos"], [["rango propuesto", "0.00%", "10.00%"]])

    def test_cambia_al_cruzar_de_segmento_sin_repetir_peticiones(self):
        self.assertEqual(self.r["tras_d2"], ["d1", "d2"])
        self.assertEqual(self.r["archivos_d2"], ["D.mp4"])
        self.assertEqual(self.r["tras_volver"], ["d1", "d2"])
        self.assertEqual(self.r["archivos_vuelta"], ["A.mp4", "B.mp4", "C.mp4", "E.mp4"])

    def test_primera_visita_no_vacia_bruscamente(self):
        p = self.r["primera_visita"]
        self.assertEqual(p["archivos"], ["A.mp4", "B.mp4", "C.mp4", "E.mp4"])        # la lista de antes se queda a la vista...
        self.assertEqual((p["estado"], p["atenuada"]), ("Cargando…", True))          # ...atenuada y con «Cargando…» en la cabecera
        self.assertEqual(self.r["tras_visita"], {"estado": "1 vídeo", "atenuada": False})
        self.assertEqual(self.r["scroll_al_volver"], 0)                              # otro segmento: la lista empieza por el principio

    def test_recargar_no_parpadea(self):
        d = self.r["swr_durante"]
        self.assertEqual(d["archivos"], d["antes"])                                   # las fichas siguen ahí mientras llega la respuesta
        self.assertEqual((d["scroll"], d["estado"], d["atenuada"], d["activas"]), (55, "Actualizando…", True, 1))
        h = self.r["swr_despues"]
        self.assertEqual(h["archivos"], d["antes"])
        self.assertEqual((h["scroll"], h["estado"], h["atenuada"], h["activas"]), (55, "4 vídeos", False, 2))   # se repinta con lo nuevo (B ya está en el montaje)

    def test_segmento_de_fotos_no_pide(self):
        self.assertEqual(self.r["fotos_pedidos"], 2)
        self.assertIn("fotos", self.r["fotos_texto"])

    def test_recargar_la_linea_vuelve_a_pedir_solo_el_actual(self):
        self.assertEqual(self.r["tras_recarga"], ["d1", "d2", "d1"])

    def test_clic_previsualiza_en_el_monitor(self):
        p = self.r["previa"]
        self.assertTrue(p["src"].endswith("/proxies/C.mp4"))
        self.assertFalse(p["oculto"])
        self.assertEqual(p["t"], 0)           # su propuesto empieza en 0
        self.assertTrue(p["activa"])
        self.assertEqual(p["clave"], "C.mp4")                                  # la previa se guarda por archivo, no por referencia
        self.assertIn("Día 1", p["titulo"])                                    # la cabecera del cajón dice siempre de qué es la lista
        self.assertEqual(self.r["previa_a"], 10)                              # con un trozo elegido, el monitor empieza en él (lo que edita el panel), no en el hueco libre

    def test_mover_el_cabezal_o_reproducir_cierra_la_previa(self):
        self.assertEqual(self.r["previa_cerrada"], {"oculto": True, "pausado": True, "activa": False})
        self.assertTrue(self.r["previa_cierra_al_reproducir"])

    def test_inicio_de_previa(self):
        self.assertEqual(self.r["inicios"], [0, 40, 0, 0, 60])

    def test_virtualizado_con_muchas_fichas(self):
        self.assertLess(self.r["virt_n"], 40)
        self.assertEqual(self.r["virt_ancho"], f"{300 * 138}px")
        self.assertEqual(self.r["virt_primera"], "V0.mp4")
        self.assertEqual(self.r["virt_rafs"], 1)
        self.assertLess(self.r["virt_n2"], 40)
        self.assertEqual(self.r["virt_primera2"], "V147.mp4")
        self.assertTrue(self.r["virt_quitadas"])

    def test_error_del_motor_se_muestra(self):
        self.assertIn("No se pudo cargar", self.r["error_texto"])
