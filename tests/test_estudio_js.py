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
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, Date, Math, JSON, Promise, Map, Set, Array, Object,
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
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, Date, Math, JSON, Promise, Map, Set, Array, Object,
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
  event: { listen: async (nombre, f) => { oyentes[nombre] = f; return () => {}; } },
} : undefined;
const temas = [];
class HTMLElement { constructor(escribe) { this.isContentEditable = false; this.escribe = escribe; } matches() { return this.escribe; } }
const ctx = vm.createContext({
  HTMLElement, document, window, location: { hash: "" }, fetch, confirm: () => true, URLSearchParams,
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, Date, Math, JSON, Promise, Map, Set, Array, Object,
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
for (const id of ["#div-izq", "#div-claude", "#div-linea"]) {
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
  event: { listen: async (nombre, f) => { oyentes[nombre] = f; return () => {}; } },
} : undefined;
class HTMLElement { constructor(escribe) { this.escribe = escribe; } matches() { return this.escribe; } }
const ctx = vm.createContext({
  HTMLElement, document, window, localStorage, location: { hash: "" }, fetch, URLSearchParams,
  confirm: m => { mensajeConfirm.push(m); return respuestaConfirm(m); },
  setTimeout: () => 0, clearTimeout: () => {}, getComputedStyle: () => U(), requestAnimationFrame: () => 0, console, Date, Math, JSON, Promise, Map, Set, Array, Object,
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
  res.resumen = els["#claude-resumen"].textContent;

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
  // fin sin ediciones no recarga
  els["#claude-texto"].value = "hola"; await run(`enviarClaude()`); await pausa();
  const antes2 = invocaciones.filter(i => i.nombre === "api").length;
  oyentes["claude-fin"]({ payload: { ok: true, ediciones: false, coste: 0.01, lote: null, mensaje: null } });
  await pausa();
  res.fin_sin_ediciones = invocaciones.filter(i => i.nombre === "api").length - antes2;

  // enviar con cambios sin guardar: pregunta
  items();
  run(`st.fot.sucio = true`);
  mensajeConfirm = []; respuestaConfirm = () => false;
  const n0 = invocaciones.filter(i => i.nombre === "claude_enviar").length;
  els["#claude-texto"].value = "cambia"; await run(`enviarClaude()`); await pausa();
  res.cambios_preguntas = mensajeConfirm.length;
  res.cambios_cancelado = invocaciones.filter(i => i.nombre === "claude_enviar").length - n0;
  res.cambios_sigue_sucio = run(`st.fot.sucio`);
  // dice «no» a guardar y «sí» a descartar
  let k = 0; respuestaConfirm = () => k++ === 1; mensajeConfirm = [];
  await run(`enviarClaude()`); await pausa();
  res.cambios_descartar = [mensajeConfirm.length, invocaciones.filter(i => i.nombre === "claude_enviar").length - n0, run(`st.fot.sucio`)];
  respuestaConfirm = () => true;
  oyentes["claude-fin"] && oyentes["claude-fin"]({ payload: { ok: true, ediciones: false } }); await pausa();

  // deshacer con pisados
  mensajeConfirm = [];
  let llamadas = [];
  respuestas = { claude_deshacer: a => { llamadas.push(a.forzar);
    return a.forzar ? { lote: "L2", ficheros: ["x"], pisados: ["x"] } : { errores: ["x cambió: usa forzar"], necesita_forzar: true }; } };
  await run(`deshacerClaude()`); await pausa();
  res.deshacer_llamadas = llamadas; res.deshacer_pregunta = mensajeConfirm.length;
  // …y si dice que no, no repite
  llamadas = []; respuestaConfirm = () => false; await run(`deshacerClaude()`); await pausa();
  res.deshacer_no = llamadas;
  respuestaConfirm = () => true;

  // la selección se limpia al llegar un fin con ediciones y tras un deshacer correcto
  items(); run(`seleccionar("d1#0")`);
  respuestas = { claude_deshacer: { lote: "L3", ficheros: [] } };
  await run(`deshacerClaude()`); await pausa();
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
  res.carrera = { burbuja: run(`CL.burbuja`), en_curso: run(`CL.enCurso`), error: textos().includes("no encuentro claude en x"),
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
  res.recargar_despues = sel();
  try { await rec; } catch (e) { /* el DOM de mentira */ }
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
        self.assertNotIn("ref", f)
        self.assertEqual((f["archivo"], f["sid"], f["duracion_linea_s"]), ("fotos/F.jpg", "d1", 2.9))
        self.assertEqual(self.app["resumen"], "3 fragmentos · Día 1 · 7,9 s")

    def test_enviar_pregunta_si_hay_cambios(self):
        a = self.app
        self.assertEqual(a["confirm_sin_cambios"], 0)
        self.assertEqual((a["cambios_preguntas"], a["cambios_cancelado"], a["cambios_sigue_sucio"]), (2, 0, True))   # guardar? no; descartar? no: no se envía
        # «no» a guardar y «sí» a descartar: se descarta y se envía
        self.assertEqual(a["cambios_descartar"], [2, 1, False])

    def test_enviar_desactivado_en_curso(self):
        a = self.app
        self.assertEqual(a["enviar_invoca"], [{"texto": "acorta estos", "n": 3}])
        self.assertTrue(a["enviar_desactivado"])
        self.assertTrue(a["parar_activo"])
        self.assertEqual(a["enviar_en_curso"], 1)
        self.assertFalse(a["fin_activo"])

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
        self.assertEqual(a["pan_inicial"], {"izq": 220, "claude": 360, "linea": None})
        self.assertEqual(a["pan_limites"], {"izq": 160, "claude": 260, "linea": 140})
        self.assertEqual(a["pan_limites_css"], {"--p-izq": "160px", "--p-claude": "260px", "--p-linea": "140px"})

    def test_paneles_se_guardan_y_cargan(self):
        a = self.app
        self.assertEqual(a["pan_guardado"], {"izq": 160, "claude": 260, "linea": 140})
        self.assertEqual(a["pan_guardado2"], {"izq": 300, "claude": 400, "linea": 200})
        self.assertEqual(a["pan_cargado"], {"izq": 300, "claude": 400, "linea": 200})
        self.assertEqual(a["pan_cargado_css"]["--p-izq"], "300px")
        self.assertEqual(a["pan_roto"], {"izq": 300, "claude": 400, "linea": 200})   # lo roto se ignora y quedan los actuales
        self.assertEqual(a["pan_arrastre"], 450)
        self.assertEqual(a["pan_arrastre_guardado"], 450)
        self.assertIs(a["pan_pintadas"], True)    # cada cambio repinta la línea

    def test_ventana_estrecha_no_pisa_lo_elegido(self):
        a = self.app
        self.assertEqual(a["pan_estrecho"]["css"], {"izq": "160px", "claude": "260px"})
        self.assertEqual(a["pan_estrecho"]["pan"], {"izq": 300, "claude": 400, "linea": 200})
        self.assertEqual(a["pan_estrecho"]["guardado"], {"izq": 300, "claude": 400, "linea": 200})
        self.assertEqual(a["pan_ancho"], {"izq": "300px", "claude": "400px"})
        self.assertEqual(a["pan_otro_divisor"], {"izq": 300, "claude": 400, "linea": 250})

    def test_doble_clic_restablece(self):
        a = self.app
        self.assertEqual(a["pan_dbl_izq"], {"izq": 220, "claude": 400, "linea": 200})
        self.assertEqual(a["pan_dbl_linea"], {"izq": 220, "claude": 400, "linea": None})
        self.assertIs(a["pan_dbl_linea_css"], False)

    def test_panel_solo_en_app(self):
        self.assertIs(self.app["panel_oculto"], False)
        self.assertIs(self.web["panel_oculto"], True)


if __name__ == "__main__":
    unittest.main()
