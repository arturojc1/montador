"""Modo banco de la página: la op `banco_guardar` (API y HTTP), el flag y la carga de banco.js, y las funciones de medida
de banco.js en node (con un DOM de mentira). Se salta lo de node si no hay node."""
import json
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio as te  # noqa: E402
from montador.api import Api  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGINA = os.path.join(RAIZ, "montador", "estudio_web")
JS_BANCO = os.path.join(PAGINA, "banco.js")
NODE = shutil.which("node")


class TestOpGuardar(te.Base):
    def setUp(self):
        super().setUp()
        self.marcar(True)
        self.a = Api(self.d)
        self.datos = {"version": 1, "nivel": "N0", "fotogramas": {"n": 10, "p99": 41.5}}

    def marcar(self, banco):
        p = self.leer("proyecto.json")
        if banco:
            p["banco"] = True
        else:
            p.pop("banco", None)
        te.escribir(os.path.join(self.d, "proyecto.json"), p)

    def ruta(self, nombre):
        return os.path.join(self.d, ".cache", "banco", nombre)

    def test_guarda_un_json_por_corrida_y_nivel(self):
        estado, cuerpo = self.a.llamar("banco_guardar", {"corrida": "20261221-190000-cpu200", "nivel": "N0",
                                                         "datos": self.datos})
        self.assertEqual(estado, 200, cuerpo)
        self.assertEqual(cuerpo["ruta"], ".cache/banco/20261221-190000-cpu200-N0.json")
        with open(self.ruta("20261221-190000-cpu200-N0.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), self.datos)
        self.assertEqual(os.listdir(os.path.join(self.d, ".cache", "banco")), ["20261221-190000-cpu200-N0.json"])

    def test_otra_pasada_no_pisa_la_anterior_pero_la_misma_si(self):
        for corrida, valor in (("a", 1), ("b", 2), ("a", 3)):
            self.assertEqual(self.a.llamar("banco_guardar", {"corrida": corrida, "nivel": "N0", "datos": {"v": valor}})[0], 200)
        self.assertEqual(sorted(os.listdir(os.path.join(self.d, ".cache", "banco"))), ["a-N0.json", "b-N0.json"])
        with open(self.ruta("a-N0.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"v": 3})

    def test_solo_en_un_banco(self):
        self.marcar(False)
        estado, cuerpo = self.a.llamar("banco_guardar", {"corrida": "a", "nivel": "N0", "datos": {}})
        self.assertEqual(estado, 400)
        self.assertIn("banco", cuerpo["errores"][0])
        self.assertFalse(os.path.exists(os.path.join(self.d, ".cache", "banco")))

    def test_valida_los_nombres_y_los_datos(self):
        malos = [{"corrida": "../x", "nivel": "N0", "datos": {}}, {"corrida": "a/b", "nivel": "N0", "datos": {}},
                 {"corrida": "a", "nivel": "../N0", "datos": {}}, {"corrida": "", "nivel": "N0", "datos": {}},
                 {"corrida": "a" * 61, "nivel": "N0", "datos": {}}, {"corrida": "a b", "nivel": "N0", "datos": {}},
                 {"corrida": "a", "nivel": "N0", "datos": []}, {"corrida": "a", "nivel": "N0"},
                 {"corrida": 3, "nivel": "N0", "datos": {}}, {"nivel": "N0", "datos": {}}]
        for a in malos:
            with self.subTest(a=a):
                estado, cuerpo = self.a.llamar("banco_guardar", a)
                self.assertEqual(estado, 400, cuerpo)
                self.assertTrue(cuerpo["errores"])
        self.assertFalse(os.path.exists(os.path.join(self.d, ".cache", "banco")))

    def test_http_igual_que_la_api(self):
        cuerpo = {"corrida": "h", "nivel": "N1", "datos": self.datos}
        estado, d = self.api("POST", "/api/banco/guardar", cuerpo)
        self.assertEqual(estado, 200, d)
        self.assertEqual(d, {"ruta": ".cache/banco/h-N1.json"})
        self.assertEqual(self.api("POST", "/api/banco/guardar", {"corrida": "../h", "nivel": "N1", "datos": {}})[0], 400)
        self.assertEqual(self.api("POST", "/api/banco/otra", cuerpo)[0], 404)

    def test_no_cambia_lo_que_ve_el_sondeo(self):
        antes = self.a.llamar("estado", {})[1]["ficheros"]
        self.a.llamar("banco_guardar", {"corrida": "a", "nivel": "N0", "datos": self.datos})
        self.assertEqual(self.a.llamar("estado", {})[1]["ficheros"], antes)


class TestPaginaSinFlag(unittest.TestCase):
    def test_index_carga_banco_js_el_ultimo(self):
        with open(os.path.join(PAGINA, "index.html"), encoding="utf-8") as f:
            html = f.read()
        scripts = [l.strip() for l in html.splitlines() if l.strip().startswith("<script src=")]
        self.assertIn('<script src="banco.js"></script>', scripts)
        self.assertGreater(scripts.index('<script src="banco.js"></script>'), scripts.index('<script src="estudio.js"></script>'))
        self.assertGreater(scripts.index('<script src="banco.js"></script>'), scripts.index('<script src="cajon.js"></script>'))


class TestNombresDeLaPagina(unittest.TestCase):
    """banco.js envuelve y llama funciones globales de estudio.js y cajon.js por su nombre: si alguien las renombra o las
    mete en un módulo, el modo banco se rompería sin ruido. Aquí se nota."""
    FUNCIONES_ESTUDIO = ("armarCambio", "ponerDelante", "abandonarCambio", "rutaAOp", "fijarZoom", "seleccionar",
                         "limpiarSeleccion", "buscarLinea", "reproducirLinea", "pausarLinea", "tiempoLinea", "itemEn",
                         "videosLinea", "errores", "irA", "fijarCalidad", "pedirSeguro")
    CONSTANTES_ESTUDIO = ("PPS_MAX", "CAL", "L", "EN_APP", "st")

    def leer(self, nombre):
        with open(os.path.join(PAGINA, nombre), encoding="utf-8") as f:
            return f.read()

    def test_estudio_js_tiene_lo_que_usa_banco_js(self):
        import re
        e = self.leer("estudio.js")
        for n in self.FUNCIONES_ESTUDIO:
            self.assertRegex(e, rf"(?m)^(async )?function {n}\(", n)
        for n in self.CONSTANTES_ESTUDIO:
            self.assertRegex(e, rf"(?m)^const {n} ", n)
        cajon = self.leer("cajon.js")
        self.assertRegex(cajon, r"(?m)^function alternarCajon\(")
        self.assertRegex(cajon, r"(?m)^const CJ ")

    def test_armar_cambio_y_poner_delante_se_llaman_por_su_nombre(self):
        """El gancho solo ve el cruce si estudio.js llama a la función global (no a una copia local)."""
        e = self.leer("estudio.js")
        self.assertIn("ponerDelante(v);", e)
        self.assertIn("armarCambio(cambio);", e)
        self.assertIn("abandonarCambio();", e)


ARNES = r"""
const fs = require("fs"), vm = require("vm");
const codigo = fs.readFileSync(process.argv[1], "utf8");
const prueba = process.argv[2];
const salida = {};
function ctx(extra) {
  const c = Object.assign({ console, setTimeout, clearTimeout, performance, URLSearchParams, Date, Promise, Math, Number, String,
                            Object, Array, Map, Set, Symbol, Error, JSON, Infinity, NaN, parseFloat, isFinite }, extra);
  return vm.createContext(c);
}
function cargar(c) { vm.runInContext(codigo, c, { filename: "banco.js" }); return c; }
function ok(cond, msg) { if (!cond) { console.log("FALLO: " + msg); process.exitCode = 1; } }
function igual(a, b, msg) { ok(JSON.stringify(a) === JSON.stringify(b), msg + ": " + JSON.stringify(a) + " != " + JSON.stringify(b)); }

if (prueba === "sin_flag") {
  // un `window` y un `document` que anotan cualquier acceso: sin flag no debe tocarse nada
  const toques = [];
  const espia = nombre => new Proxy({}, { get(t, k) { toques.push(nombre + "." + String(k)); return undefined; },
                                          set(t, k) { toques.push(nombre + "=" + String(k)); return true; } });
  const c = ctx({ location: { search: "" }, window: espia("window"), document: espia("document") });
  c.window.__MONTADOR_BANCO__ = undefined; toques.length = 0;
  cargar(c);
  // lo único permitido: leer __MONTADOR_BANCO__ (el flag de la app)
  igual(toques.filter(t => t !== "window.__MONTADOR_BANCO__"), [], "accesos sin flag");
  ok(c.BANCO_NIVELES === undefined || true, "carga");
  const c2 = ctx({ location: { search: "?banco=0" }, window: espia("window"), document: espia("document") });
  toques.length = 0; cargar(c2);
  igual(toques.filter(t => t !== "window.__MONTADOR_BANCO__"), [], "accesos con banco=0");
  // sin location (otro arnés): no hace nada ni falla
  cargar(ctx({}));
  console.log("ok");
}

if (prueba === "estadistica") {
  const c = cargar(ctx({ location: { search: "" } }));
  igual(c.bancoPorcentil([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 50), 5, "p50");
  igual(c.bancoPorcentil([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95), 10, "p95");
  igual(c.bancoPorcentil([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 99), 10, "p99");
  igual(c.bancoPorcentil([7], 99), 7, "uno");
  ok(Number.isNaN(c.bancoPorcentil([], 50)), "vacío");
  const e = c.bancoEstadisticas([40, 41, 39, 90, 40, 70, 40, 40, 40, 40], [60, 80]);
  igual([e.n, e.min, e.max, e.p50, e.mayor_60, e.mayor_80], [10, 39, 90, 40, 2, 1], "estadísticas");
  igual(e.media, 48, "media");
  const v = c.bancoEstadisticas([], [60]);
  igual([v.n, v.p50, v.max, v.mayor_60], [0, null, null, 0], "vacío");
  ok(!JSON.stringify(v).includes("NaN"), "sin NaN en JSON");
  const a = c.bancoEstadisticasAbs([-10, 30, -50, 10], [40]);
  igual([a.n, a.max, a.p50, a.mayor_40, a.media_con_signo], [4, 50, 10, 1, -5], "abs");
  igual(c.bancoEstadisticas([NaN, 5, undefined, 7]).n, 2, "descarta no finitos");
  console.log("ok");
}

if (prueba === "parametros") {
  const c = cargar(ctx({ location: { search: "" } }));
  let p = c.bancoParametros("", undefined);
  ok(!p.activo, "sin nada, inactivo");
  p = c.bancoParametros("?banco=1&corrida=x%2Fy&etiqueta=cpu200&solo=n0, n5&calidad=ligera&calentamiento=2&max=10", undefined);
  igual([p.activo, p.corrida, p.etiqueta, p.solo, p.calidad, p.calentamiento_s, p.max_s], [true, "x_y", "cpu200", ["N0", "N5"], "ligera", 2, 10], "url");
  p = c.bancoParametros("", "1"); ok(p.activo, "entorno 1");
  p = c.bancoParametros("", "0"); ok(!p.activo, "entorno 0");
  p = c.bancoParametros("", true); ok(p.activo, "entorno true");
  p = c.bancoParametros("", "banco=1&corrida=c1&etiqueta=sin_limite");
  igual([p.activo, p.corrida, p.etiqueta, p.calidad, p.calentamiento_s, p.max_s], [true, "c1", "sin_limite", "normal", 5, 0], "entorno con parámetros");
  p = c.bancoParametros("?banco=1&corrida=url", "banco=1&corrida=env"); igual(p.corrida, "url", "la URL manda");
  p = c.bancoParametros("?banco=1", undefined); ok(/^\d{8}-\d{6}$/.test(p.corrida), "corrida por defecto: " + p.corrida);
  console.log("ok");
}

if (prueba === "medidor") {
  const c = cargar(ctx({ location: { search: "" } }));
  let reloj = 0;
  const m = c.bancoMedidor(() => reloj);
  const A = { currentSrc: "a.mp4" }, B = { currentSrc: "b.mp4" };
  const meta = n => ({ presentedFrames: n });
  // antes de medir: solo se anota el último fotograma
  m.fotograma(A, 1000, meta(1), true); m.fotograma(A, 1040, meta(2), true);
  igual(m.intervalos.length, 0, "no mide antes de empezar");
  reloj = 1100; m.empezar();
  m.fotograma(A, 1080, meta(3), true);                       // 40 ms desde el anterior
  m.fotograma(A, 1120, meta(4), true);                       // 40
  m.fotograma(A, 1240, meta(6), true);                       // 120 y se salta un fotograma
  igual(m.intervalos, [40, 40, 120], "intervalos");
  igual(m.saltos, 1, "saltos presentados");
  // el que está detrás no cuenta; el cruce: último de A -> primero de B delante
  m.fotograma(B, 1260, meta(1), false); m.fotograma(B, 1300, meta(2), false);
  igual(m.intervalos.length, 3, "el de detrás no cuenta");
  m.fotograma(B, 1320, meta(3), true);
  igual(m.huecosCruce, [80], "hueco del cruce"); igual(m.intervalos[3], 80, "el cruce es un intervalo más");
  m.fotograma(B, 1360, meta(4), true);
  igual(m.intervalos[4], 40, "tras el cruce, normal");
  // cruces: armado -> delante
  reloj = 2000; m.armado_({ v: A, desde: 1950 });
  reloj = 2060; m.delante(B); igual(m.cruces.length, 0, "otro vídeo no cierra el cruce");
  m.delante(A); igual(m.cruces, [{ lat: 110, total: 60 }], "cruce: desde el corte, y desde su play()");
  m.delante(A); igual(m.cruces.length, 1, "no se cierra dos veces");
  reloj = 3000; m.armado_({ v: B, desde: 2990 }); m.abandonado(); igual(m.abandonados, 1, "abandonado");
  m.delante(B); igual(m.cruces.length, 1, "un cruce abandonado no se cierra");
  // un cruce que empezó antes de medir no cuenta
  m.parar(); reloj = 5000; m.empezar(); reloj = 5100; m.armado_({ v: A, desde: 5090 });
  m.parar(); m.empezar();
  reloj = 6000; m.armado_({ v: A, desde: 5990 }); reloj = 6050; m.delante(A);
  igual(m.cruces, [{ lat: 60, total: 50 }], "cruce tras reiniciar");
  // el entrante arranca antes del corte, detrás: se cuenta desde el corte, y su imagen ya puesta es un fotograma más
  m.parar(); m.empezar(); m.fotograma(A, 6100, meta(9), true);
  const cc = { v: B, desde: 6060 }; reloj = 6060; m.armado_(cc);
  m.fotograma(B, 6110, meta(1), false); m.fotograma(A, 6120, meta(10), true);
  reloj = 6140; cc.desde = 6138; m.delante(B); m.fotograma(B, 6150, meta(2), true);
  igual(m.cruces, [{ lat: 2, total: 80 }], "cruce adelantado"); igual(m.huecosCruce, [20], "lo que se queda quieta la imagen al cortar");
  igual(m.intervalos, [20, 20, 10], "el fotograma del cruce no se salta");
  // fotogramas perdidos: delta por <video>, con reinicio al cambiar de fuente
  m.parar(); m.empezar();
  m.calidades([[A, { totalVideoFrames: 100, droppedVideoFrames: 1 }]]);        // base
  m.calidades([[A, { totalVideoFrames: 150, droppedVideoFrames: 3 }]]);        // +50, +2
  m.calidades([[A, { totalVideoFrames: 20, droppedVideoFrames: 0 }]]);         // cargó otra fuente: 20, 0
  m.calidades([[A, { totalVideoFrames: 45, droppedVideoFrames: 1 }], [B, { totalVideoFrames: 9, droppedVideoFrames: 9 }]]);   // +25 +1 (B es la base)
  igual([m.total, m.perdidos], [95, 3], "perdidos");
  // deriva y rAF
  m.deriva(-30, 10); m.deriva(NaN, -20); m.deriva(50, NaN);
  m.pintado(100); m.pintado(116); m.pintado(200);
  reloj = 9000; m.parar();
  const r = m.resultado(true);
  igual([r.deriva_audio_ms.n, r.deriva_audio_ms.max, r.deriva_audio_ms.mayor_40], [2, 50, 1], "deriva audio");
  igual([r.deriva_video_ms.n, r.deriva_video_ms.max], [2, 20], "deriva vídeo");
  igual([r.raf.n, r.raf.max, r.raf.mayor_50, r.raf.mayor_100], [2, 84, 1, 0], "raf");
  igual([r.perdidos.total, r.perdidos.perdidos, r.perdidos.pct], [95, 3, 3.158], "pct perdidos");
  ok(r.tareas_largas.soportado && r.tareas_largas.n === 0, "sin tareas largas");
  ok(!JSON.stringify(r).includes("NaN") && !JSON.stringify(r).includes("null,null,null,null,null,null,null"), "JSON limpio");
  // tareas largas
  m.empezar(); m.tareas.push(60, 120, 30); reloj += 60000; m.parar();
  const t = m.resultado(false).tareas_largas;
  igual([t.soportado, t.n, t.mayor_50, t.mayor_100, t.max_ms, t.por_minuto], [false, 3, 2, 1, 120, 2], "tareas largas");
  console.log("ok");
}

if (prueba === "ganchos") {
  // estudio.js llama a estas funciones por su nombre: envolverlas en el objeto global se ve; se puede deshacer
  const llamadas = [];
  const g = { armarCambio: c => { llamadas.push("armar"); return "r1"; }, ponerDelante: v => { llamadas.push("poner"); },
              abandonarCambio: () => { llamadas.push("abandonar"); } };
  const c = cargar(ctx({ location: { search: "" } }));
  const visto = [];
  const med = { armado_: x => visto.push(["armado", x.id]), delante: v => visto.push(["delante", v.id]), abandonado: () => visto.push(["abandonado"]) };
  const deshacer = c.bancoInstalarGanchos(g, med);
  igual(g.armarCambio({ id: 7 }), "r1", "devuelve lo de siempre");
  g.ponerDelante({ id: 8 }); g.abandonarCambio();
  igual(llamadas, ["armar", "poner", "abandonar"], "las originales se llaman");
  igual(visto, [["armado", 7], ["delante", 8], ["abandonado"]], "el medidor lo ve");
  deshacer(); g.ponerDelante({ id: 9 });
  igual(visto.length, 3, "deshecho");
  console.log("ok");
}

if (prueba === "integracion") {
  // Un nivel entero con una Línea de mentira: el orden de las llamadas, lo que se mide y lo que se guarda.
  const posts = [], llamadas = [];
  const c0 = { location: { search: "?banco=1&corrida=prueba-cpu&etiqueta=cpu&calentamiento=0.3&max=1.2" }, performance, URLSearchParams, Date };
  const c = ctx(c0);
  c.window = c; c.innerWidth = 1000; c.innerHeight = 600; c.devicePixelRatio = 1; c.navigator = { userAgent: "arnes", hardwareConcurrency: 4 };
  c.document = { createElement: () => ({ style: {}, setAttribute() {}, textContent: "" }), body: { append() {} },
                 getElementById: id => (id === "lin-audio" ? c.audio : null) };
  c.audio = { paused: true, seeking: false, readyState: 4, currentTime: 0 };
  c.requestAnimationFrame = f => setTimeout(() => f(performance.now()), 16);
  const video = id => { const v = { id, paused: true, seeking: false, readyState: 4, currentTime: 0, currentSrc: id + ".mp4", n: 0,
    requestVideoFrameCallback(f) { v.cb = f; }, getVideoPlaybackQuality() { return { totalVideoFrames: v.n, droppedVideoFrames: 0 }; } }; return v; };
  const va = video("a"), vb = video("b");
  setInterval(() => { for (const v of [va, vb]) if (!v.paused && v.cb) { const f = v.cb; v.cb = null; v.n++; v.currentTime += 0.04; f(performance.now(), { presentedFrames: v.n }); } }, 40);
  const seg = { id: "N0", tipo: "clips", titulo: "N0", inicio_s: 0, duracion_s: 3, apertura_s: 0, errores: [], fotos: [],
                tomas: [{ zoom: "acercar", fundido_img_entrada_s: 0.5 }, {}], musica: { audio: "a.mp3", duracion_s: 3, desde_s: 20 } };
  Object.assign(c, {
    st: { proyecto: {}, pestana: "escenas" }, CAL: { actual: "normal" }, EN_APP: false, PPS_MAX: 60,
    L: { datos: { segmentos: [seg, { id: "otro", tipo: "clips", inicio_s: 3, duracion_s: 3 }] }, total: 6, jugando: false, t: 0, t0: 0, reloj0: 0,
         delante: va, cambio: null, cargado: new Map([[va, "N0#0"]]), items: [] },
    errores: () => ["x"],
    fijarCalidad: async () => {}, irA: async () => { llamadas.push("irA"); c.st.pestana = "linea"; return true; },
    buscarLinea: t => { llamadas.push("buscar" + t); c.L.t = t; }, videosLinea: () => [va, vb], tiempoVideo: v => v.currentTime,
    velDe: o => o.velocidad || 1, segundoDe: (x, t) => x.toma.entrada_s + (t - x.ini) * (x.toma.velocidad || 1),
    reproducirLinea: () => { llamadas.push("play"); const L = c.L; L.jugando = true; L.t0 = L.t; L.reloj0 = performance.now(); va.paused = false; c.audio.paused = false; },
    pausarLinea: () => { const L = c.L; if (L.jugando) { L.t = c.tiempoLinea(); L.jugando = false; llamadas.push("pausa"); } va.paused = true; c.audio.paused = true; },
    tiempoLinea: () => (c.L.jugando ? c.L.t0 + (performance.now() - c.L.reloj0) / 1000 : c.L.t),
    itemEn: t => ({ seg, tipo: "video", clave: "N0#0", ini: 0, fin: 3, toma: { entrada_s: 0 } }),
    rutaAOp: (m, r, cu) => null, armarCambio() {}, ponerDelante() {}, abandonarCambio() {},
    pedirSeguro: async (m, ruta, cuerpo) => { posts.push([m, ruta, cuerpo]); return { status: 200, d: {} }; },
  });
  cargar(c);
  const espera = setInterval(() => {
    if (!posts.some(p => p[2].nivel === "fin")) return;
    clearInterval(espera);
    igual(posts.map(p => [p[0], p[1], p[2].corrida, p[2].nivel]), [["POST", "/api/banco/guardar", "prueba-cpu", "N0"], ["POST", "/api/banco/guardar", "prueba-cpu", "fin"]], "lo guardado");
    const d = posts[0][2].datos;
    igual([d.version, d.nivel, d.etiqueta, d.calidad, d.completo], [1, "N0", "cpu", "normal", true], "cabecera");
    ok(d.medido_s > 0.8 && d.medido_s < 2, "medido_s " + d.medido_s);
    ok(d.fotogramas.n >= 15, "fotogramas " + d.fotogramas.n);
    ok(d.fotogramas.p50 >= 30 && d.fotogramas.p50 <= 60, "p50 " + d.fotogramas.p50);
    ok(d.raf.n > 20 && d.perdidos.total > 15, "raf y perdidos " + JSON.stringify([d.raf.n, d.perdidos]));
    igual(d.segmento.efectos, { zoom: 1, fundido_img: 1, ambiente: 0, texto: 0, color: 0, audio: 0, encadenado: 0, fotos_encadenadas: 0, fotos_con_efecto: 0 }, "efectos del segmento");
    igual(d.interfaz, null, "N0 sin interfaz cargada");
    ok(d.deriva_video_ms.n > 10 && d.deriva_audio_ms.n > 10, "deriva medida");
    ok(!JSON.stringify(posts).includes("NaN"), "sin NaN");
    igual(llamadas.filter(x => x !== "pausa").slice(0, 3), ["irA", "buscar0", "play"], "orden");
    ok(llamadas.includes("pausa"), "acaba en pausa");
    // el gancho de rutas: la op de guardado y el resto sigue igual
    igual(c.rutaAOp("POST", "/api/banco/guardar", { a: 1 }), { op: "banco_guardar", args: { a: 1 } }, "ruta de la op");
    igual(c.rutaAOp("GET", "/api/linea", null), null, "el resto va a la tabla de siempre");
    console.log("ok"); process.exit(process.exitCode || 0);
  }, 100);
  setTimeout(() => { console.log("FALLO: no terminó " + JSON.stringify(posts.map(p => p[2].nivel))); process.exit(1); }, 15000);
}

if (prueba === "con_flag") {
  // con el flag arranca: crea el aviso y espera a la página (sin `st`, no pasa de ahí)
  const hijos = [];
  const el = () => ({ style: {}, setAttribute() {}, textContent: "" });
  const doc = { createElement: el, body: { append: e => hijos.push(e) }, getElementById: () => null };
  const c = ctx({ location: { search: "?banco=1&corrida=prueba" }, window: { __MONTADOR_BANCO__: undefined }, document: doc });
  cargar(c);
  setTimeout(() => {
    ok(hijos.length === 1, "aviso creado");
    igual(vm.runInContext("BANCO.par.corrida", c), "prueba", "parámetros");
    ok(/esperando/.test(hijos[0].textContent), "mensaje: " + hijos[0].textContent);
    console.log("ok"); process.exit(process.exitCode || 0);
  }, 300);
}
"""


@unittest.skipUnless(NODE, "no hay node")
class TestBancoJs(unittest.TestCase):
    def correr(self, prueba):
        r = subprocess.run([NODE, "-e", ARNES, "--", JS_BANCO, prueba], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ok", r.stdout, r.stdout + r.stderr)

    def test_sin_flag_no_toca_nada(self):
        self.correr("sin_flag")

    def test_estadistica(self):
        self.correr("estadistica")

    def test_parametros(self):
        self.correr("parametros")

    def test_medidor(self):
        self.correr("medidor")

    def test_ganchos(self):
        self.correr("ganchos")

    def test_un_nivel_entero_con_una_linea_de_mentira(self):
        self.correr("integracion")

    def test_con_flag_arranca(self):
        self.correr("con_flag")


if __name__ == "__main__":
    unittest.main()
