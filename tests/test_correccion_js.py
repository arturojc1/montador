"""correccion.js y el reproductor con copias corregidas, en node con el DOM de mentira del inspector. Se salta si no hay node."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio_js as tj  # noqa: E402
from montador import color  # noqa: E402

WEB = os.path.join(tj.RAIZ, "montador", "estudio_web")
ARNES = tj.ARNES_INSPECTOR[:tj.ARNES_INSPECTOR.index("const tituloSec")] + r"""
const sel = (...claves) => run(`L.seleccion = new Set(${JSON.stringify(claves)}); pintarSeleccion()`);
const mover = (etq, v) => { const r = fila(etq).children[1]; r.value = String(v); r.oy.input(); };
const corr = () => fetches.filter(f => f.ruta.includes("/api/corregir")).map(f => f.body);
const res = {};
(async () => {
  await pausa(); fetches.length = 0; timers.length = 0;
  const casos = JSON.parse(process.argv[process.argv.length - 2]);
  ctx.casos = casos;
  res.fundir = run(`casos.map(([a, b]) => fundirColor(a, b))`);
  res.completa = run(`fundirColor({ exposicion: 1, look: "cine", look_pct: 40, curva: [[0, .1], [1, 1]], ruedas: { medios: [.1, 0, 0] } }, corCompleta({ contraste: 5, ruedas: { luces: [0, .2, 0] } }))`);

  // --- los controles: se ven ya y dos seguidos se guardan juntos ---
  await cargar(); sel("d1#0"); timers.length = 0;
  res.secciones = secciones().map(d => d.children[0].textContent);
  mover("Contraste", 20); mover("Luces", -30); mover("Exposición", 0.5); mover("Exposición", 0);
  res.local = run(`[L.items[0].toma.color, L.items[0].toma.corregido, corFaltan().length]`);
  res.sinEnviar = editar().length;
  respEditar = { status: 400, d: { errores: ["no vale"] } };
  await disparar();
  res.enviado = editar();
  res.rechazado = run(`[L.items[0].toma.color === undefined, L.items[0].toma.corregido === undefined]`);
  respEditar = { status: 200, d: { lote: "L1", cambios: [] } };
  fetches.length = 0;
  mover("Cortar graves", 90); mover("Agudos", -3);
  await disparar(); res.sonido = editar(); fetches.length = 0;
  sel("f1#0", "d1#1"); mover("Temperatura", 12); await disparar(); res.mezcla = editar();
  sel("f1#0"); res.fotoSinSonido = secciones().map(d => d.children[0].textContent).includes("Mejorar el sonido");

  // --- bajar un trozo: el que hay entre las marcas, en segundos del vídeo; su nivel se cambia y se quita en su fila ---
  await cargar(); sel("d1#0"); timers.length = 0; fetches.length = 0;
  const boton = t => hallar(insp(), e => e.tag === "button" && e.textContent === t)[0];
  run(`L.marcas = { a: null, b: null }`); boton("Bajar entre marcas").oy.click(); res.sinMarcas = [els["#lin-estado"].textContent, editar().length];
  run(`L.marcas = { a: L.items[0].ini + 0.5, b: L.items[0].ini + 1.5 }`); boton("Bajar entre marcas").oy.click(); await disparar();
  res.bajado = [editar().map(e => e.cambios), run(`[L.items[0].toma.entrada_s, L.items[0].toma.audio]`)];

  // --- óptica: solo los clips, y un cambio detrás de otro van juntos ---
  await cargar(); fetches.length = 0; timers.length = 0;
  sel("f1#0", "d1#1"); mover("Estabilizar", 50); mover("Ojo de pez", 30);
  res.opticaLocal = run(`[L.items[1].toma.optica, L.items[1].toma.corregido.local]`);
  await disparar(); res.optica = editar();
  sel("f1#0"); res.fotoSinOptica = [secciones().map(d => d.children[0].textContent).includes("Estabilizar y objetivo"), !!fila("Viñeta"), !!fila("Grano")];

  // --- con el ratón apretado ni guarda ni repinta ---
  await cargar(); sel("d1#0"); timers.length = 0; fetches.length = 0;
  run(`INS.pulsado = true`); mover("Contraste", 10);
  const n = run(`INS.pinturas`);
  await disparar(); run(`pintarInspector()`);
  res.pulsado = [editar().length, run(`INS.pinturas`) - n, run(`INS.porPintar`)];
  run(`INS.pulsado = false`); await disparar();
  res.soltado = editar().length;

  // --- qué fichero se reproduce ---
  ctx.tm = { archivo: "A.mp4", proxy: "proxies/A.mp4", proxy_ligero: ".cache/proxies-240/A.mp4", entrada_s: 20, salida_s: 24 };
  const medio = c => { ctx.c = c; return run(`(() => { const m = medioDe({ ...tm, corregido: c }); return [rutaMedio(m.ruta), m.desde, m.falta]; })()`); };
  const N = ".cache/corregidos/n.mp4", G = ".cache/corregidos/g.mp4";
  res.medio = [medio(undefined), medio({ normal: null, ligera: null, desde_s: 18 }), medio({ normal: N, ligera: null, desde_s: 18 }), medio({ normal: N, ligera: G, desde_s: 18 })];
  run(`CAL.actual = "ligera"`);
  res.medioLigera = [medio(undefined), medio({ normal: N, ligera: null, desde_s: 18 }), medio({ normal: N, ligera: G, desde_s: 18 })];
  run(`CAL.actual = "normal"`);
  const vieja = (src, desde, dur, c, t, libre) => { ctx.v = { dataset: { src }, _desde: desde, duration: dur }; ctx.c = c; ctx.t = t; ctx.libre = libre;
    return run(`copiaVieja(v, { ...tm, corregido: c }, t, libre)`); };
  const u = r => run(`url(${JSON.stringify(r)})`), lista = { normal: N, ligera: null, desde_s: 18 }, falta = { normal: null, ligera: null, desde_s: 18 };
  res.vieja = {
    lista_en_pausa: vieja(u("proxies/A.mp4"), 0, 60, lista, 21, true),
    lista_reproduciendo: vieja(u("proxies/A.mp4"), 0, 60, lista, 21, false),
    la_misma: vieja(u("corregidos/n.mp4"), 18, 8, lista, 21, true),
    falta_se_queda_la_de_antes: vieja(u("corregidos/x.mp4"), 18, 8, falta, 21, true),
    falta_y_no_llega: vieja(u("corregidos/x.mp4"), 18, 8, falta, 27, false),
    falta_y_empieza_despues: vieja(u("corregidos/x.mp4"), 18, 8, falta, 17, false),
    sin_correccion: vieja(u("corregidos/x.mp4"), 18, 8, undefined, 21, true),
    solo_cambia_la_calidad: vieja(u("proxies-240/A.mp4"), 0, 60, undefined, 21, true),
  };
  // un clip que no suena se reproduce de su copia sin pista de sonido
  run(`MUDAS["proxies/A.mp4"] = "proxies/A.mudo.mp4"; MUDAS["${N}"] = ".cache/corregidos/n.mudo.mp4"; MUDAS["${G}"] = null`);
  const de = cambios => { ctx.cambios = cambios; return run(`rutaMedio(medioDe({ ...tm, ...cambios }).ruta)`); };
  res.mudas = { mudo: de({}), corregido: de({ corregido: lista }), sin_hacer: de({ corregido: { ...lista, normal: G } }), ambiente: de({ sonido: "ambiente" }), voz: de({ voz: true }), apertura: de({ ancla: "apertura" }) };
  const viejaCon = (src, cambios, libre) => { ctx.v = { dataset: { src: u(src) }, _desde: 0, duration: 60 }; ctx.cambios = cambios; ctx.libre = libre; return run(`copiaVieja(v, { ...tm, ...cambios }, 21, libre)`); };
  res.muda_vieja = [viejaCon("proxies/A.mudo.mp4", { sonido: "ambiente" }, false), viejaCon("proxies/A.mudo.mp4", {}, true), viejaCon("proxies/A.mp4", {}, true)];
  run(`for (const k of Object.keys(MUDAS)) delete MUDAS[k]`);
  // la copia empieza en el segundo 18 del clip: la entrada (20) es el 2 del fichero
  res.carga = run(`(() => { const v = { dataset: {}, readyState: 1, currentTime: 0, addEventListener() {} };
    cargarEn(v, { clave: "z#0", toma: { ...tm, corregido: { normal: "${N}", desde_s: 18 } } }, 0.1); L.cargado.delete(v);
    return [v.src, v._desde, Math.round(v.currentTime * 1000) / 1000, Math.round(tiempoVideo(v) * 1000) / 1000]; })()`);

  // --- la cola: de una en una, desde el cabezal, nunca reproduciendo ---
  const conCopia = () => { const l = linea(); for (const t of l.segmentos[0].tomas) Object.assign(t, { proxy: "proxies/x.mp4", voz: false, color: { contraste: 5 }, corregido: { normal: null, ligera: null, desde_s: 18 } });
    Object.assign(l.segmentos[1].fotos[0], { color: { contraste: 5 }, corregida: null }); return l; };
  let hechas = 0, pide = 0, alaVez = 0; const mudas = [];
  const fetch0 = ctx.fetch;
  ctx.fetch = async (ruta, op) => {
    if (ruta.includes("/api/mudas")) { const { rutas } = JSON.parse(op.body); mudas.push(rutas); return { status: 200, json: async () => ({ mudas: Object.fromEntries(rutas.map(r => [r, r + ".muda"])) }) }; }
    if (!ruta.includes("/api/corregir")) return fetch0(ruta, op);
    pide++; alaVez = Math.max(alaVez, pide); fetches.push({ ruta, body: JSON.parse(op.body) }); await esperar(); pide--;
    const b = JSON.parse(op.body);
    if (b.archivo === "C.mp4") return { status: 422, json: async () => ({ errores: ["roto"] }) };
    return { status: 200, json: async () => ({ ruta: `.cache/corregidos/${++hechas}.x`, desde_s: 18 }) };
  };
  datosLinea = conCopia(); await run(`cargarLinea(null, st.seqNav)`); fetches.length = 0;
  run(`L.jugando = true; corSiguiente()`); await pausa(); res.jugando = corr().length;
  run(`L.jugando = false; L.t = 5; corSiguiente()`); await pausa(); await pausa();
  res.cola = { orden: corr().map(b => b.archivo), alaVez, cuerpo: corr()[0], foto: corr().find(b => b.archivo === "a.jpg"),
    puestas: run(`[L.items[0].toma.corregido.normal, L.items[1].toma.corregido.normal, L.items[2].toma.corregido.normal, L.items[3].foto.corregida]`),
    estado: els["#lin-estado"].textContent, faltan: run(`corFaltan().length`) };
  res.pedidas = mudas;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
CASOS = [
    [{}, {"exposicion": 0.5}],
    [{"exposicion": 0.5, "contraste": 3}, {"exposicion": None}],
    [{"exposicion": 0.5}, {"exposicion": 0}],
    [{"ruedas": {"sombras": [0.1, 0, 0], "luces": [0, 0, 0.2]}}, {"ruedas": {"sombras": None, "medios": [0, 0.1, 0]}}],
    [{"ruedas": {"sombras": [0.1, 0, 0]}}, {"ruedas": {"sombras": [0, 0, 0]}}],
    [{"look": "cine", "look_pct": 40}, {"look": None}],
    [{"look": "cine", "look_pct": 40}, {"look_pct": 100}],
    [{"look": "cine"}, {"look": "noche", "look_pct": 30}],
    [{"lut": "x", "lut_pct": 40, "curvas": {"rojo": [[0, 0.1], [1, 1]]}}, {"lut": None, "curvas": {"rojo": None, "azul": [[0, 0], [1, 0.8]]}}],
    [{"lut": "x"}, {"lut": "y", "lut_pct": 0, "vineta": 20, "grano": 0}],
    [{"curva": [[0, 0.1], [1, 1]]}, {"curva": [[0, 0], [1, 1]]}],
    [{}, {"curva": [[0, 0], [0.4, 0.3], [1, 1]], "nitidez": 20}],
]


@unittest.skipUnless(tj.NODE, "no hay node")
class TestCorreccion(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        ficheros = "|".join([os.path.join(WEB, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR, os.path.join(WEB, "correccion.js"), os.path.join(WEB, "marcadores.js")])
        r = subprocess.run([tj.NODE, "-e", ARNES, "--", json.dumps(CASOS), ficheros], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_fundir_como_el_motor(self):
        self.assertEqual(self.r["fundir"], [color.fundir(a, b) for a, b in CASOS])

    def test_pegar_sustituye_todo(self):
        self.assertEqual(self.r["completa"], {"contraste": 5, "ruedas": {"luces": [0, 0.2, 0]}})

    def test_los_controles_se_ven_ya_y_se_guardan_juntos(self):
        r = self.r
        self.assertIn("Color", r["secciones"])
        self.assertIn("Mejorar el sonido", r["secciones"])
        self.assertEqual(r["local"][0], {"contraste": 20, "luces": -30})
        self.assertTrue(r["local"][1]["local"])
        self.assertEqual(r["local"][2], 0)                   # no se prepara una copia de algo sin guardar
        self.assertEqual(r["sinEnviar"], 0)
        self.assertEqual(r["enviado"], [{"accion": "color", "refs": ["d1/A.mp4@20.0"], "cambios": {"contraste": 20, "luces": -30, "exposicion": None}}])
        self.assertEqual(r["rechazado"], [True, True])       # si el motor no lo acepta, vuelve lo que había

    def test_sonido_y_seleccion_mezclada(self):
        r = self.r
        self.assertEqual(r["sonido"], [{"accion": "audio", "refs": ["d1/A.mp4@20.0"], "cambios": {"graves_hz": 90, "eq_agudos": -3}}])
        self.assertEqual(r["mezcla"], [{"accion": "color", "refs": ["d1/B.mp4@20.0"], "cambios": {"temperatura": 12}},
                                       {"accion": "foto_color", "sid": "f1", "archivos": ["a.jpg"], "cambios": {"temperatura": 12}}])
        self.assertFalse(r["fotoSinSonido"])

    def test_bajar_un_trozo(self):
        self.assertEqual(self.r["sinMarcas"], ["Marca antes ese trozo del clip (I y O)", 0])
        cambios, (entrada, audio) = self.r["bajado"]
        self.assertEqual(cambios, [{"bajadas": [[entrada + 0.5, entrada + 1.499, -60]]}])

    def test_optica(self):
        r = self.r
        self.assertEqual(r["opticaLocal"], [{"estabilizar": 50, "lente": 30}, True])
        self.assertEqual(r["optica"], [{"accion": "optica", "refs": ["d1/B.mp4@20.0"], "cambios": {"estabilizar": 50, "lente": 30}}])
        self.assertEqual(r["fotoSinOptica"], [False, True, False])

    def test_arrastrando_ni_guarda_ni_repinta(self):
        self.assertEqual(self.r["pulsado"], [0, 0, True])
        self.assertEqual(self.r["soltado"], 1)

    def test_que_fichero_se_reproduce(self):
        self.assertEqual(self.r["medio"], [["proxies/A.mp4", 0, False], ["proxies/A.mp4", 0, True], ["corregidos/n.mp4", 18, False],
                                           ["corregidos/n.mp4", 18, False]])
        self.assertEqual(self.r["medioLigera"], [["proxies-240/A.mp4", 0, False], ["corregidos/n.mp4", 18, False], ["corregidos/g.mp4", 18, False]])

    def test_cuando_cambia_de_copia_lo_que_se_ve(self):
        self.assertEqual(self.r["vieja"], {
            "lista_en_pausa": True, "lista_reproduciendo": False, "la_misma": False, "falta_se_queda_la_de_antes": False,
            "falta_y_no_llega": True, "falta_y_empieza_despues": True, "sin_correccion": True, "solo_cambia_la_calidad": False})

    def test_un_clip_mudo_no_lleva_pista_de_sonido(self):
        """Sale de su copia muda si ya está hecha; el que suena, nunca, y si estaba en la muda pasa a la suya sin esperar a la pausa."""
        self.assertEqual(self.r["mudas"], {"mudo": "proxies/A.mudo.mp4", "corregido": "corregidos/n.mudo.mp4", "sin_hacer": "corregidos/g.mp4",
                                           "ambiente": "proxies/A.mp4", "voz": "proxies/A.mp4", "apertura": "proxies/A.mp4"})
        self.assertEqual(self.r["muda_vieja"], [True, False, False])

    def test_pide_las_mudas_una_vez(self):
        pedidas = [r for x in self.r["pedidas"] for r in x]
        self.assertIn("proxies/x.mp4", pedidas)
        self.assertTrue([r for r in pedidas if "corregidos/" in r])          # y la de cada copia, al acabar de hacerla
        self.assertEqual(len(pedidas), len(set(pedidas)))

    def test_la_copia_se_coloca_en_su_segundo(self):
        src, desde, en_fichero, en_clip = self.r["carga"]
        self.assertTrue(src.endswith("corregidos/n.mp4"))
        self.assertEqual((desde, en_fichero, en_clip), (18, 1.9, 19.9))

    def test_la_cola(self):
        c = self.r["cola"]
        self.assertEqual(self.r["jugando"], 0)
        self.assertEqual(c["orden"], ["B.mp4", "C.mp4", "a.jpg", "A.mp4"])       # desde el cabezal y dando la vuelta
        self.assertEqual(c["alaVez"], 1)
        self.assertEqual(c["cuerpo"], {"archivo": "B.mp4", "entrada_s": 20, "salida_s": 22, "ligero": False, "color": {"contraste": 5}})
        self.assertEqual(c["foto"], {"archivo": "a.jpg", "color": {"contraste": 5}})
        self.assertEqual(c["puestas"], [".cache/corregidos/3.x", ".cache/corregidos/1.x", None, ".cache/corregidos/2.x"])
        self.assertIn("C.mp4", c["estado"])
        self.assertEqual(c["faltan"], 0)                      # la que falló no se repite sin parar


if __name__ == "__main__":
    unittest.main()
