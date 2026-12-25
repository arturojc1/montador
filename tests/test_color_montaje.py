"""El color de todo el montaje: encima del de cada clip, igual en la copia de la vista previa, en lo que se exporta y en la página."""
import json
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_correcciones as tc  # noqa: E402
import test_estudio as te  # noqa: E402
import test_estudio_js as tj  # noqa: E402
from montador import color, corregidos, edicion, montaje, proyecto, render, versiones  # noqa: E402
from montador.edicion import ErrorEdicion  # noqa: E402

WEB = os.path.join(tj.RAIZ, "montador", "estudio_web")
CLIP, TODO = {"exposicion": 0.4, "vineta": 10}, {"look": "cine", "temperatura": 25, "vineta": 5, "grano": 30}


def pasar(px, *cs):
    for c in cs:
        px = color.funcion(color.solo_lut(c))(*px)
    return px


class Datos(unittest.TestCase):
    def test_encima_del_de_cada_uno(self):
        self.assertEqual(color.con_montaje(CLIP, None), CLIP)
        self.assertEqual(color.con_montaje(None, {}), {})
        self.assertEqual(color.con_montaje(CLIP, TODO), {"exposicion": 0.4, "vineta": 10, "grano": 30, "montaje": {"look": "cine", "temperatura": 25}})
        self.assertEqual(color.con_montaje(None, {"grano": 30}, foto=True), {})
        self.assertEqual(color.con_montaje(None, {"grano": 30}), {"grano": 30})
        for malo in ("x", {"zonas": []}, {"nitidez": 20}, {"exposicion": 9}):                    # un proyecto tocado a mano no rompe nada
            self.assertEqual(color.con_montaje(CLIP, malo), CLIP)

    def test_no_se_guarda_en_el_clip(self):
        self.assertIsNotNone(color.invalido({"montaje": {}}))
        self.assertNotIn("montaje", color.limpio(color.con_montaje(CLIP, TODO)))

    def test_las_dos_en_orden_y_sin_corregir_nada_es_lo_de_siempre(self):
        f = color.filtros(color.con_montaje({"contraste": 30, "claridad": 20}, {"look": "cine"}), 540)
        luts = [x for x in f if "lut3d" in x]
        self.assertEqual(len(luts), 2)
        self.assertLess(f.index(luts[0]), f.index(luts[1]))
        self.assertIn(color.lut({"look": "cine"}), luts[1])
        self.assertEqual(color.filtros(color.con_montaje(CLIP, {}), 540), color.filtros(CLIP, 540))

    def test_ninguna_lut_a_diez_bits(self):
        """A 10 bits ffmpeg no tiene cuentas rápidas para una LUT: van a 16, y sin ir y venir si no hay nada más que hacer en RGB."""
        for c in ({"contraste": 30}, {"contraste": 30, "claridad": 20}, {"zonas": [{"forma": "circulo", "x": 50, "y": 50, "ancho": 20, "alto": 20, "exposicion": 1}]}):
            cad = ",".join(color.filtros(color.con_montaje(c, {"look": "cine"}), 540))
            formato = ""
            for paso in re.split(r"[,;]", cad):
                formato = paso if "format=" in paso else formato
                if "lut3d=" in paso:
                    self.assertTrue(formato.endswith("format=gbrp16le"), cad)
        self.assertNotIn("gbrp10le", ",".join(color.filtros(color.con_montaje({"contraste": 30}, {"look": "cine"}), 540)))


class Guardar(tc.Base):
    def test_guardar_deshacer_y_versiones(self):
        edicion.color_montaje(self.d, {"look": "cine", "exposicion": 0.2})
        r = self.llamar("editar", accion="color_montaje", refs=[], cambios={"exposicion": None, "ruedas": {"medios": [0.1, 0, 0]}})
        self.assertEqual(r["cambios"][0]["campos"]["color"]["despues"], {"look": "cine", "ruedas": {"medios": [0.1, 0, 0]}})
        self.assertEqual(self.llamar("linea")["color"], {"look": "cine", "ruedas": {"medios": [0.1, 0, 0]}})
        v = versiones.guardar(self.d, "con color")
        edicion.deshacer(self.d)
        self.assertEqual(proyecto.cargar(self.d)["color"], {"look": "cine", "exposicion": 0.2})
        self.llamar("editar", accion="color_montaje", refs=[], quitar=True)
        self.assertNotIn("color", proyecto.cargar(self.d))
        self.assertIsNone(self.llamar("linea")["color"])
        versiones.volver(self.d, v)
        self.assertEqual(proyecto.cargar(self.d)["color"]["look"], "cine")
        for malos in ({"zonas": [{"forma": "circulo", "exposicion": 1}]}, {"parpadeo": 20}, {"exposicion": 9}, {}, None):
            with self.assertRaises(ErrorEdicion):
                edicion.color_montaje(self.d, malos)
        edicion.color_montaje(self.d, color.completa({"look": "noche"}))                 # un aspecto guardado: trae a None lo que aquí no va
        self.assertEqual(proyecto.cargar(self.d)["color"], {"look": "noche"})

    def test_por_la_terminal(self):
        env = dict(os.environ, MONTADOR_PYTHON=sys.executable)
        def cli(*a, codigo=0):
            r = subprocess.run([os.path.join(tc.RAIZ, "bin", "montador"), *a, "--proyecto", self.d, "--json"], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, codigo, r.stdout + r.stderr)
            return json.loads(r.stdout) if not codigo else None
        cli("trozo", "color", "montaje", "--look", "cine", "--grano", "20")
        self.assertEqual(cli("linea")["color"], {"look": "cine", "grano": 20})
        cli("trozo", "color", "montaje", "--auto", codigo=2)
        cli("trozo", "color", "montaje", "--quitar")
        self.assertNotIn("color", cli("linea"))


class DeVerdad(tc.Base):
    def test_la_copia_y_la_exportacion_son_iguales(self):
        self.proxies()
        orig = os.path.join(self.originales, "A.MP4")
        tc.video(orig, "604030", 20, "1280x720")
        toma = lambda: next(t for t in self.llamar("linea")["segmentos"][0]["tomas"] if t["archivo"] == "A.MP4")
        self.assertNotIn("corregido", toma())
        edicion.color_montaje(self.d, {"look": "cine", "temperatura": 25})
        self.assertEqual((toma()["corregido"]["normal"], "color" in toma()), (None, False))          # sin corrección propia también lleva copia
        pide = lambda **k: self.llamar("corregir", archivo="A.MP4", entrada_s=10, salida_s=12, **k)["ruta"]
        sola, con = pide(), pide(color={"exposicion": 0.4})
        for ruta, c in ((sola, None), (con, {"exposicion": 0.4})):
            salida = os.path.join(self.tmp.name, "toma.mp4")
            render._toma_intermedia(0, {"archivo": "A.MP4", "ruta": orig, "entrada_s": 10.0, "salida_s": 12.0,
                                        "color": color.con_lut(self.d, color.con_montaje(c, corregidos.color_montaje(self.d)))}, 50, 960, 540, 540, salida, "prueba")
            quiero = [255 * x for x in pasar((0x60 / 255, 0x40 / 255, 0x30 / 255), c or {}, {"look": "cine", "temperatura": 25})]
            for x, y, z in zip(tc.rgb(salida), tc.rgb(os.path.join(self.d, ruta)), quiero):
                self.assertAlmostEqual(x, y, delta=4)
                self.assertAlmostEqual(x, z, delta=5)
        edicion.color_montaje(self.d, {"temperatura": -25})
        self.assertNotIn(pide(), (sola, con))                                                # otro color, otra copia
        edicion.deshacer(self.d)
        self.assertEqual(pide(), sola)                                                       # y al deshacer sirve la de antes

    def test_una_foto(self):
        orig = os.path.join(self.originales, "F1.jpg")
        tc.ff("-f", "lavfi", "-i", "color=0x406080:s=1200x900", "-frames:v", "1", orig)
        te.escribir(os.path.join(self.d, "catalogo.json"), {"entradas": [dict(e, ruta=orig) if e["archivo"] == "F1.jpg" else e for e in te.ENTRADAS]})
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg"], "final": "F1.jpg", "compases_por_foto": 2})
        f = lambda: self.llamar("linea")["segmentos"][1]["fotos"][0]
        edicion.color_montaje(self.d, {"grano": 40})
        self.assertIsNone(f()["corregida"])
        self.llamar("corregir", 400, archivo="F1.jpg")                                        # una foto no lleva grano: no hay nada que hacer
        edicion.color_montaje(self.d, {"saturacion": -100})
        r = self.llamar("corregir", archivo="F1.jpg")
        self.assertEqual(f()["corregida"], r["ruta"])
        px = list(tc.ff("-i", os.path.join(self.d, r["ruta"]), "-vf", "format=rgb24,crop=2:2", "-f", "rawvideo", "-")[:3])
        self.assertLess(max(px) - min(px), 6)

    def test_la_huella_cuenta_las_dos_lut(self):
        rutas = [os.path.join(self.tmp.name, f"{n}.cube") for n in "ab"]
        for r in rutas:
            open(r, "w").write("x")
        c = {"lut": "a", "lut_ruta": rutas[0], "montaje": {"lut": "b", "lut_ruta": rutas[1]}}
        self.assertEqual(color.rutas_lut(c), rutas)
        x = {"seg": {"id": "s1"}, "tramo": {"ruta": __file__, "pulsos": [0, 1]}, "edl": {"tipo": "clips", "tomas": [{"ruta": __file__, "entrada_s": 0, "color": c}]}}
        h = montaje.huella(x, 540)
        open(rutas[1], "w").write("otra")
        self.assertNotEqual(h, montaje.huella(x, 540))


ARNES = tj.ARNES_INSPECTOR[:tj.ARNES_INSPECTOR.index("const tituloSec")] + r"""
const sel = (...claves) => run(`L.seleccion = new Set(${JSON.stringify(claves)}); pintarSeleccion()`);
const fila_ = etq => hallar(els["#inspector"], e => e.children && e.children[0] && e.children[0].textContent === etq && e.children[1])[0];
const res = {}, corr = () => fetches.filter(f => f.ruta.includes("/api/corregir")).map(f => f.body);
(async () => {
  await pausa();
  const base = linea(); for (const t of base.segmentos[0].tomas) t.proxy = "proxies/x.mp4";
  Object.assign(base.segmentos[0].tomas[0], { color: { exposicion: 0.4 }, corregido: { normal: "n.mp4", ligera: null, desde_s: 18 } });
  datosLinea = base; await run(`cargarLinea(null, st.seqNav)`);
  sel(); run("pintarInspector()"); fetches.length = 0; timers.length = 0;
  res.faltan0 = run("corFaltan().length");
  const r = fila_("Temperatura").children[1]; r.value = "25"; r.oy.input();
  res.alMomento = run("[L.datos.color, L.items[0].toma.corregido, L.items[1].toma.corregido, corFaltan().length]");
  const g = fila_("Grano").children[1]; g.value = "30"; g.oy.input();
  await disparar(); res.guarda = editar(); fetches.length = 0;
  respEditar = { status: 400, d: { errores: ["no vale"] } };
  run("L.datos.color = null; L.items[0].toma.corregido = { normal: 'n.mp4', ligera: null, desde_s: 18 }; pintarInspector()");
  const v = fila_("Viñeta").children[1]; v.value = "30"; v.oy.input(); await disparar();
  res.rechazado = run("[L.datos.color, L.items[0].toma.corregido.normal]");
  // lo que pide y lo que enseña
  run(`L.datos.color = ${JSON.stringify(TODO)}; for (const x of L.items) { delete insDe(x).local; if (x.tipo !== "foto") x.toma.corregido = { normal: null, ligera: null, desde_s: 18 }; }`);
  res.pide = run("L.items.map(corPeticion)");
  run("L.datos.color = { grano: 30 }"); res.fotoSoloGrano = run("corPeticion(L.items.find(x => x.tipo === 'foto'))");
  run(`L.datos.color = ${JSON.stringify(TODO)}`);
  ctx.ImageData = class { constructor(d, w, h) { this.data = d; this.width = w; this.height = h; } };
  ctx.px = new Uint8ClampedArray(32 * 18 * 4); for (let i = 0; i < ctx.px.length; i += 4) ctx.px.set([96, 64, 48, 255], i);
  res.centro = run(`["L.items[0]", 0, 1].map((_, k) => { const s = corCorregido({ data: px, width: 32, height: 18 }, { x: L.items[k], id: "q" + k }); const i = (9 * 32 + 16) * 4; return [...s.data.slice(i, i + 3)]; })`);
  // la misma imagen con la misma corrección no se recalcula; con otra corrección, otro instante u otro fotograma, sí
  res.guardada = run(`(() => {
    const e = { data: px, width: 32, height: 18 }, v = { x: L.items[0], id: "g" }, a = corCorregido(e, v), r = [corCorregido(e, v) === a];
    r.push(corCorregido(e, { ...v, id: "h" }) !== a); const b = corCorregido(e, v);
    r.push(corCorregido({ ...e }, v) !== b); const c = corCorregido(e, v);
    L.items[0].toma.color = { ...L.items[0].toma.color, exposicion: 1 }; r.push(corCorregido(e, v) !== c);
    const d = corCorregido(e, v); L.datos.color = { ...L.datos.color, contraste: 40 }; r.push(corCorregido(e, v) !== d);
    return r; })()`);
  run("L.datos.color = null"); res.sinNada = run("corCorregido(px, { x: L.items[1], id: 'z' }) === px");
  console.log(JSON.stringify(res)); process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(tj.NODE, "sin node")
class Pagina(unittest.TestCase):
    def test_panel_peticiones_e_imagen(self):
        ficheros = "|".join([os.path.join(WEB, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR] + [os.path.join(WEB, f) for f in ("correccion.js", "mezcla.js")])
        p = subprocess.run([tj.NODE, "-e", f"const TODO = {json.dumps(TODO)};\n" + ARNES, ficheros], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        r = json.loads(p.stdout.strip().splitlines()[-1])
        local = {"normal": None, "ligera": None, "desde_s": 0, "local": True}
        self.assertEqual(r["faltan0"], 0)
        self.assertEqual(r["guardada"], [True] * 5)
        self.assertEqual(r["alMomento"], [{"temperatura": 25}, local, local, 0])              # se ve ya; las copias, cuando esté guardado
        self.assertEqual(r["guarda"], [{"accion": "color_montaje", "refs": [], "cambios": {"temperatura": 25, "grano": 30}}])
        self.assertEqual(r["rechazado"], [None, "n.mp4"])
        self.assertTrue(all(x["montaje"] == TODO for x in r["pide"]), r["pide"])
        self.assertEqual([x.get("color") for x in r["pide"][:2]], [{"exposicion": 0.4}, None])
        self.assertIsNone(r["fotoSoloGrano"])
        for visto, c in zip(r["centro"], ({"exposicion": 0.4}, {})):
            quiero = pasar((96 / 255, 64 / 255, 48 / 255), c, {"look": "cine", "temperatura": 25})
            for a, b in zip(visto, quiero):
                self.assertAlmostEqual(a, 255 * b, delta=2)
        self.assertTrue(r["sinNada"])


if __name__ == "__main__":
    unittest.main()
