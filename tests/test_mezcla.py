"""El nivel de cada pista y las bandas de cine: los datos, guardarlos, la imagen y lo que hace la página. Cómo suena, en test_montaje."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np  # noqa: E402

import test_correcciones as tc  # noqa: E402
import test_estudio_js as tj  # noqa: E402
from montador import edicion, mezcla, proyecto, render, versiones  # noqa: E402

WEB = os.path.join(tj.RAIZ, "montador", "estudio_web")


class Datos(unittest.TestCase):
    def test_niveles(self):
        self.assertIsNone(mezcla.invalida({"musica": -30, "voz": 6}))
        for malo in ("x", {"otra": 1}, {"voz": 7}, {"voz": -31}, {"voz": True}, {"voz": "1"}, {"voz": float("nan")}):
            self.assertIsNotNone(mezcla.invalida(malo), malo)
        self.assertEqual(mezcla.fundir({"musica": -3, "voz": 2}, {"musica": None, "voz": 0, "ambiente": -4.04}), {"ambiente": -4})
        self.assertEqual([mezcla.filtro(m, "voz") for m in (None, {}, {"voz": -2.5}, {"voz": -30})], ["", "", "volume=-2.5dB,", "volume=0,"])

    def test_bandas(self):
        for v in mezcla.BANDAS:
            self.assertTrue(mezcla.banda_valida(v))
        for v in (None, 0, 1.78, "2.39", True):
            self.assertFalse(mezcla.banda_valida(v), v)
        self.assertEqual(mezcla.bandas(None), [])
        for W, H in ((960, 540), (1920, 1080), (3840, 2160)):
            for v in mezcla.BANDAS:
                for pix in ("yuv420p", "yuv420p10le"):
                    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=white:s={W}x{H}:r=25,format={pix}", "-vf", ",".join(mezcla.bandas(v)), "-frames:v", "1",
                                        "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    im = np.frombuffer(r.stdout, np.uint8)
                    self.assertEqual(im.size, W * H, (W, H, v))
                    filas = np.nonzero(im.reshape(H, W)[:, W // 2] > 128)[0]
                    self.assertAlmostEqual(len(filas), W / v, delta=2.1)
                    self.assertEqual(filas[0], H - 1 - filas[-1])

    def test_en_vertical_no_salen(self):
        self.assertTrue(render.bandas({"bandas": 2.39}))
        with render.en_formato("vertical"):
            self.assertEqual(render.bandas({"bandas": 2.39}), [])


class Guardar(tc.Base):
    def test_guardar_deshacer_y_versiones(self):
        r = edicion.mezcla(self.d, {"musica": -4, "ambiente": 2})
        self.assertEqual(r["cambios"][0]["campos"]["mezcla"], {"antes": None, "despues": {"musica": -4, "ambiente": 2}})
        edicion.bandas(self.d, 2.35)
        l = self.llamar("linea")
        self.assertEqual((l["mezcla"], l["bandas"]), ({"musica": -4, "ambiente": 2}, 2.35))
        una = versiones.guardar(self.d, "con bandas")
        self.assertEqual(edicion.bandas(self.d, 2.35)["cambios"], [])
        edicion.deshacer(self.d)
        self.assertNotIn("bandas", proyecto.cargar(self.d))
        self.llamar("editar", accion="mezcla", refs=[], cambios={"musica": None, "ambiente": None})
        self.assertNotIn("mezcla", proyecto.cargar(self.d))
        versiones.volver(self.d, una)
        self.assertEqual(proyecto.cargar(self.d)["bandas"], 2.35)
        self.llamar("editar", accion="bandas", refs=[], valor=None)
        self.assertNotIn("bandas", proyecto.cargar(self.d))
        for kw in ({"accion": "mezcla", "cambios": {"voz": 40}}, {"accion": "mezcla"}, {"accion": "bandas", "valor": 3}):
            self.llamar("editar", 400, refs=[], **kw)

    def test_por_la_terminal(self):
        env = dict(os.environ, MONTADOR_PYTHON=sys.executable)
        def cli(*a, codigo=0):
            r = subprocess.run([os.path.join(tc.RAIZ, "bin", "montador"), "linea", *a, "--proyecto", self.d, "--json"], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, codigo, r.stdout + r.stderr)
            return r.stdout
        cli("--musica", "-3", "--voz", "2")
        cli("--bandas", "2.39")
        r = json.loads(cli())
        self.assertEqual((r["mezcla"], r["bandas"]), ({"musica": -3, "voz": 2}, 2.39))
        cli("--bandas", "ninguna")
        self.assertNotIn("bandas", json.loads(cli()))
        cli("--voz", "50", codigo=2)


ARNES = tj.ARNES_INSPECTOR[:tj.ARNES_INSPECTOR.index("const tituloSec")] + r"""
const sel = (...claves) => run(`L.seleccion = new Set(${JSON.stringify(claves)}); pintarSeleccion()`);
const fila_ = etq => hallar(els["#inspector"], e => e.children && e.children[0] && e.children[0].textContent === etq && e.children[1])[0];
const res = {};
(async () => {
  await pausa(); await cargar(); sel(); run("pintarInspector()"); fetches.length = 0; timers.length = 0;
  res.hay = ["Música", "Voces", "Ambiente", "Bandas de cine"].map(t => !!fila_(t));
  const g = m => run(`(() => { L.datos.mezcla = ${JSON.stringify(m)}; return ["musica", "voz", "ambiente"].map(mezGanancia); })()`);
  res.ganancias = [g({}), g({ musica: -6 }), g({ voz: 6, musica: -30 })];
  run("L.datos.mezcla = {}; pintarInspector()");
  const r = fila_("Música").children[1]; r.value = "-8"; r.oy.input();
  res.alMomento = run("L.datos.mezcla"); await disparar(); res.guarda = editar(); fetches.length = 0;
  const s = fila_("Bandas de cine").children[1]; s.value = "2.39"; s.oy.change(); await pausa(); res.bandas = editar();
  res.franja = run(`(() => { L.datos.bandas = 2.39; const p = {}; const c = { hidden: true, style: { setProperty: (k, v) => { p[k] = v; } } }, viejo = document.querySelector;
    document.querySelector = q => q === "#lin-bandas" ? c : viejo(q); mezAlCargar(); const a = [c.hidden, p["--franja"]]; L.datos.bandas = null; mezAlCargar(); document.querySelector = viejo; return [...a, c.hidden]; })()`);
  sel("d1#0"); res.conAlgo = !!fila_("Bandas de cine");
  console.log(JSON.stringify(res)); process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(tj.NODE, "sin node")
class Pagina(unittest.TestCase):
    def test_panel_y_niveles(self):
        ficheros = "|".join([os.path.join(WEB, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR] + [os.path.join(WEB, f) for f in ("correccion.js", "mezcla.js")])
        p = subprocess.run([tj.NODE, "-e", ARNES, ficheros], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        r = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual((r["hay"], r["conAlgo"]), ([True] * 4, False))
        a, b, c = r["ganancias"]
        self.assertEqual(a, [1, 1, 1])
        self.assertEqual([round(x, 3) for x in b], [0.501, 1, 1])
        self.assertEqual([round(x, 3) for x in c], [0, 1, 0.501])            # si una sube, las demás bajan lo mismo
        self.assertEqual(r["alMomento"], {"musica": -8})
        self.assertEqual((r["guarda"][0]["accion"], r["guarda"][0]["cambios"]), ("mezcla", {"musica": -8}))
        self.assertEqual((r["bandas"][0]["accion"], r["bandas"][0]["valor"]), ("bandas", 2.39))
        self.assertEqual(r["franja"], [False, "12.808%", True])

    def test_mismos_limites(self):
        js = open(os.path.join(WEB, "mezcla.js"), encoding="utf-8").read()
        self.assertIn(f"MIN_DB: {mezcla.MIN_DB:g}, MAX_DB: {mezcla.MAX_DB:g}", js)
        self.assertIn(f"BANDAS: [{', '.join(f'{b:g}' for b in mezcla.BANDAS)}]", js)


if __name__ == "__main__":
    unittest.main()
