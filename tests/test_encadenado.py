"""Fundido encadenado: edición, vista previa y montaje, que tienen que enseñar lo mismo en cada fotograma."""
import json
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_correcciones as tc  # noqa: E402
import test_estudio_js as tj  # noqa: E402
from montador import corregidos, edicion, encadenado, fotos, montaje, render  # noqa: E402
from montador.edicion import ErrorEdicion  # noqa: E402

A, B = tc.A, tc.B
MARRON, AZUL = (0x60, 0x40, 0x30), (0x80, 0x90, 0xc0)


def cuadro(ruta, f, punto="iw/2:ih/2"):
    """El color (r, g, b) del fotograma `f`."""
    return list(tc.ff("-i", ruta, "-frames:v", "1", "-vf", f"select=eq(n\\,{f}),scale=in_color_matrix=bt709:in_range=tv,format=rgb24,crop=2:2:{punto}",
                      "-f", "rawvideo", "-")[:3])


def entre(a, b, k):
    return [x + (y - x) * k for x, y in zip(a, b)]


class Parte(unittest.TestCase):
    def test_cuanto_dura(self):
        self.assertEqual(encadenado.fotogramas({"encadenado_s": 0.5}, 100, 25), 13)
        self.assertEqual(encadenado.fotogramas({"encadenado_s": 1}, 10, 25), 10)          # no más que la toma
        self.assertEqual(encadenado.fotogramas({}, 100, 25), 0)
        self.assertEqual(encadenado.fotogramas({"encadenado_s": 1, "fundido_img_entrada_s": 0.2}, 100, 25), 0)

    def test_escala_deshace_la_de_la_pagina(self):
        t = {"entrada_s": 0, "salida_s": 4, "encadenado_s": 1}
        self.assertEqual(encadenado.escala({}, t), 1)
        self.assertAlmostEqual(encadenado.escala({"zoom": "acercar", "zoom_pct": 10}, t), 1.1)
        self.assertAlmostEqual(encadenado.escala({}, {**t, "zoom": "alejar", "zoom_pct": 10}), 1 / 1.075)
        self.assertAlmostEqual(encadenado.escala({}, t, 1, 4 / 3), 0.75)

    def test_colas(self):
        ts = [{}, {"encadenado_s": 0.4}, {}, {"encadenado_s": 1}]
        self.assertEqual(render.colas(ts, [50, 50, 50, 5]), [10, 0, 5, 0])


class Edicion(tc.Base):
    def test_poner_quitar_y_excluir_el_de_negro(self):
        edicion.fundido_imagen(self.d, [A, B], entrada_s=0.5)
        edicion.fundido_imagen(self.d, [B], encadenado_s=0.8)
        self.assertEqual([(t.get("fundido_img_entrada_s"), t.get("encadenado_s")) for t in self.trozos()], [(0.5, None), (None, 0.8)])
        edicion.fundido_imagen(self.d, [B], entrada_s=0.3)
        self.assertEqual((self.trozos()[1].get("fundido_img_entrada_s"), self.trozos()[1].get("encadenado_s")), (0.3, None))
        edicion.fundido_imagen(self.d, [B], encadenado_s=0.8)
        edicion.fundido_imagen(self.d, [B], encadenado_s=0)
        self.assertNotIn("encadenado_s", self.trozos()[1])
        for malo in ({"encadenado_s": 1.5}, {"encadenado_s": -1}, {"encadenado_s": 0.5, "entrada_s": 0.5}, {}):
            with self.assertRaises(ErrorEdicion, msg=malo):
                edicion.fundido_imagen(self.d, [B], **malo)

    def test_la_linea_dice_con_quien_se_funde(self):
        self.proxies()
        edicion.fundido_imagen(self.d, [A, B], encadenado_s=0.4)
        a, b = self.llamar("linea")["segmentos"][0]["tomas"]
        self.assertNotIn("previo", a)                       # el primero no tiene con quién
        self.assertNotIn("corregido", a)
        self.assertEqual((b["previo"]["archivo"], b["previo"]["salida_s"]), (a["archivo"], a["salida_s"]))
        self.assertIsNone(b["corregido"]["normal"])
        r = self.llamar("corregir", archivo=b["archivo"], entrada_s=b["entrada_s"], salida_s=b["salida_s"], encadenado_s=0.4, previo=b["previo"])
        b2 = self.llamar("linea")["segmentos"][0]["tomas"][1]
        self.assertEqual(b2["corregido"]["normal"], r["ruta"])
        # cambiar el anterior es otra copia
        edicion.color(self.d, [A], cambios={"exposicion": 1})
        self.assertIsNone(self.llamar("linea")["segmentos"][0]["tomas"][1]["corregido"]["normal"])

    def test_previo_malo(self):
        self.proxies()
        for previo in ({"archivo": "NO.MP4", "entrada_s": 0, "salida_s": 2}, {"archivo": "A.MP4"}, "A.MP4", {"entrada_s": 0, "salida_s": 2},
                       {"archivo": "A.MP4", "entrada_s": 0, "salida_s": 2, "color": {"nada": 1}}):
            s, _ = self.a.llamar("corregir", {"archivo": "B.MP4", "entrada_s": 5, "salida_s": 9, "encadenado_s": 0.4, "previo": previo})
            self.assertIn(s, (400, 404), previo)


class LoQueSeVe(tc.Base):
    """El mismo encadenado en la copia de la vista previa y en el montaje."""

    def comparar(self, a, b, colores=(MARRON, AZUL), n=10):
        """Monta las tomas `a` (2 s) y `b` (2 s, encadenada n fotogramas) y compara con la copia de `b`."""
        for x, nombre in ((a, "A"), (b, "B")):
            x.setdefault("ruta", os.path.join(self.d, "proxies", nombre + ".mp4"))
        b["encadenado_s"] = n / 25
        ea, eb = (self.a._del_catalogo(k) for k in ("A.MP4", "B.MP4"))
        carpeta = os.path.join(self.d, "salida")
        os.makedirs(carpeta, exist_ok=True)
        frames, colas = [50, 50], render.colas([a, b], [50, 50])
        rutas = [os.path.join(carpeta, x) for x in ("0.mp4", "1.mp4")]
        render._toma_intermedia(0, a, 50, 960, 540, 540, rutas[0], "t", colas[0])
        render._toma_intermedia(1, b, 50, 960, 540, 540, rutas[1], "t", colas[1], (rutas[0], frames[0]))
        n_frames = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", rutas[1]],
                                  capture_output=True, text=True).stdout.strip()
        self.assertEqual(n_frames, "50")
        r = corregidos.hacer(self.d, eb, b, previo=(ea, encadenado.anterior(a)))
        copia, f0 = os.path.join(self.d, r["ruta"]), round((b["entrada_s"] - r["desde_s"]) / r.get("velocidad", 1) * 25)
        for f in (0, 2, 5, 8, 12, 30):
            esperado = entre(*colores, min(f / n, 1))
            for que, visto in (("montaje", cuadro(rutas[1], f)), ("copia", cuadro(copia, f0 + f))):
                for x, y in zip(visto, esperado):
                    self.assertAlmostEqual(x, y, delta=6, msg=f"{que}, fotograma {f}: {visto} y no {esperado}")
        return rutas[1], copia

    def test_de_un_color_a_otro(self):
        self.proxies()
        self.comparar({"archivo": "A.MP4", "entrada_s": 10, "salida_s": 12}, {"archivo": "B.MP4", "entrada_s": 5, "salida_s": 7})

    def test_con_velocidad_y_zoom(self):
        self.proxies()
        self.comparar({"archivo": "A.MP4", "entrada_s": 10, "salida_s": 14, "velocidad": 2, "zoom": "acercar"},
                      {"archivo": "B.MP4", "entrada_s": 5, "salida_s": 6, "velocidad": 0.5, "zoom": "alejar"})

    def test_el_anterior_se_acaba_o_sale_a_negro(self):
        self.proxies()
        self.comparar({"archivo": "A.MP4", "entrada_s": 18, "salida_s": 20}, {"archivo": "B.MP4", "entrada_s": 5, "salida_s": 7})
        self.comparar({"archivo": "A.MP4", "entrada_s": 10, "salida_s": 12, "fundido_img_salida_s": 0.4},
                      {"archivo": "B.MP4", "entrada_s": 5, "salida_s": 7}, ((0, 0, 0), AZUL))

    def test_lleva_la_correccion_del_anterior(self):
        self.proxies()
        a = {"archivo": "A.MP4", "entrada_s": 10, "salida_s": 12, "color": {"saturacion": -100}}
        gris = round(0.2126 * MARRON[0] + 0.7152 * MARRON[1] + 0.0722 * MARRON[2])
        self.comparar(a, {"archivo": "B.MP4", "entrada_s": 5, "salida_s": 7}, ((gris,) * 3, AZUL))


class Segmentos(tc.Base):
    def test_un_segmento_entero_y_no_quedan_restos(self):
        """Con una toma por tanda, la cola pasa de una tanda a la siguiente."""
        orig = {}
        for n, c in (("A", "604030"), ("B", "8090c0")):
            orig[n] = os.path.join(self.d, "orig", n + ".MP4")
            tc.video(orig[n], c, tam="1280x720")
        edl = [{"archivo": "A.MP4", "ruta": orig["A"], "entrada_s": 10, "salida_s": 12, "t_segmento_s": 0},
               {"archivo": "B.MP4", "ruta": orig["B"], "entrada_s": 5, "salida_s": 7, "t_segmento_s": 2, "encadenado_s": 0.4},
               {"archivo": "A.MP4", "ruta": orig["A"], "entrada_s": 3, "salida_s": 5, "t_segmento_s": 4, "encadenado_s": 0.4}]
        salida = os.path.join(self.d, "seg.mp4")
        tramo = {"inicio_s": 0, "fin_s": 6, "ruta": orig["A"], "cancion": "x"}
        with mock.patch.object(render, "TANDA_TOMAS", 1):
            render.segmento_clips(self.d, {"id": "s1"}, edl, tramo, salida)
        for f, esperado in ((49, MARRON), (50, MARRON), (55, entre(MARRON, AZUL, 0.5)), (62, AZUL), (99, AZUL), (105, entre(AZUL, MARRON, 0.5)), (149, MARRON)):
            visto = cuadro(salida, f)
            for x, y in zip(visto, esperado):
                self.assertAlmostEqual(x, y, delta=7, msg=f"fotograma {f}: {visto} y no {esperado}")
        self.assertFalse([x for x in os.listdir(self.d) if x.startswith(".tomas_")])

    def test_fotos(self):
        rutas = []
        for n, c in (("1", "604030"), ("2", "8090c0")):
            rutas.append(os.path.join(self.d, n + ".png"))
            tc.ff("-f", "lavfi", "-i", f"color=0x{c}:s=1200x675,format=rgb24", "-frames:v", "1", rutas[-1])
        pl = {"fotos": [{"archivo": "1", "ruta": rutas[0], "t_segmento_s": 0, "dur_s": 2},
                        {"archivo": "2", "ruta": rutas[1], "t_segmento_s": 2, "dur_s": 2, "encadenado_s": 0.4}], "avisos": []}
        cancion = os.path.join(self.d, "c.mp4")
        tc.video(cancion, "000000", dur=5, tam="320x180")
        salida = os.path.join(self.d, "fotos.mp4")
        fotos.segmento_fotos({"segmentos": []}, {"id": "f"}, pl, {"inicio_s": 0, "fin_s": 4, "ruta": cancion, "cancion": "x"}, salida)
        for f, esperado in ((49, MARRON), (50, MARRON), (55, entre(MARRON, AZUL, 0.5)), (62, AZUL), (99, AZUL)):
            visto = cuadro(salida, f)
            for x, y in zip(visto, esperado):
                self.assertAlmostEqual(x, y, delta=7, msg=f"fotograma {f}: {visto} y no {esperado}")

    def test_cambia_la_huella(self):
        x = {"edl": {"tipo": "clips", "tomas": [{"archivo": "A", "ruta": __file__}]}, "tramo": {"ruta": __file__}}
        y = {"edl": {"tipo": "clips", "tomas": [{"archivo": "A", "ruta": __file__, "encadenado_s": 0.5}]}, "tramo": {"ruta": __file__}}
        self.assertNotEqual(montaje.huella(x, 540), montaje.huella(y, 540))


ARNES = tj.ARNES_INSPECTOR[:tj.ARNES_INSPECTOR.index("const tituloSec")] + r"""
const sel = (...claves) => run(`L.seleccion = new Set(${JSON.stringify(claves)}); pintarSeleccion()`);
const res = {};
(async () => {
  await pausa(); await cargar(); timers.length = 0; fetches.length = 0;
  res.items = run(`L.items.map(x => x.clave)`);
  sel("d1#0"); res.primero = !!fila("Encadena con el anterior");
  sel("d1#1"); const r = fila("Encadena con el anterior").children[1];
  r.value = "0.5"; r.oy.input(); await disparar(); res.enviado = editar();
  // la copia que falta se pide con la toma anterior
  run(`Object.assign(L.items[1].toma, { encadenado_s: 0.5, zoom: "alejar", zoom_pct: 6, previo: { archivo: "A.mp4", entrada_s: 1, salida_s: 2 }, proxy: "p.mp4", corregido: { normal: null, ligera: null, desde_s: 0 } })`);
  res.peticion = run(`corPeticion(L.items[1])`);
  run(`corLocal("color", [refDe(L.items[1])], { contraste: null })`); res.sigue = run(`!!L.items[1].toma.corregido`);
  // fotos: la anterior encima, yéndose
  const im = { dataset: {}, style: {}, hidden: false };
  ctx.cola = els["#lin-cola"] = { style: {}, firstElementChild: im };
  run(`L.cola = null`);
  run(`{ const fs = L.items.filter(x => x.tipo === "foto"), f = fs[0]; if (fs.length < 2) L.items.push({ ...f, clave: "f1#9", ini: f.fin, fin: f.fin + 3, foto: { ...f.foto, id: "z", archivo: "z.jpg" } }); }
    var G = L.items.filter(x => x.tipo === "foto"); G[1].foto = { ...G[1].foto, encadenado_s: 0.5 };`);
  const op = d => run(`pintarEncadenado(G[1], G[1].ini + ${d}); cola.style.opacity`);
  run(`pintarEncadenado(G[0], G[0].ini + 1)`);
  res.precarga = [im.dataset.src === run(`fuenteFoto(G[0])`), ctx.cola.style.opacity];
  res.opacidades = [op(0), op(0.25), op(0.5), op(2)];
  run(`G[0].foto.fundido_img_salida_s = 0.3`); op(0.1); res.negro = im.hidden;
  run(`G[1].foto.fundido_img_entrada_s = 0.3`); res.desde_negro = op(0.1);
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
WEB = os.path.join(tj.RAIZ, "montador", "estudio_web")


@unittest.skipUnless(tj.NODE, "sin node")
class Pagina(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ficheros = "|".join([os.path.join(WEB, "color.js"), tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR, os.path.join(WEB, "correccion.js")])
        r = subprocess.run([tj.NODE, "-e", ARNES, "--", ficheros], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_el_control(self):
        self.assertFalse(self.r["primero"])
        self.assertEqual([(c["accion"], c["encadenado_s"]) for c in self.r["enviado"]], [("fundido_imagen", 0.5)])

    def test_la_copia_se_pide_con_la_toma_anterior(self):
        p = self.r["peticion"]
        self.assertEqual((p["previo"]["archivo"], p["encadenado_s"], p["zoom"], p["zoom_pct"]), ("A.mp4", 0.5, "alejar", 6))
        self.assertTrue(self.r["sigue"])

    def test_fotos(self):
        self.assertEqual(self.r["precarga"], [True, "0"])
        self.assertEqual(self.r["opacidades"], ["1", "0.5", "0", "0"])
        self.assertTrue(self.r["negro"])
        self.assertEqual(self.r["desde_negro"], "0")

    def test_ningun_fichero_pisa_las_funciones_de_otro(self):
        """Los de la página comparten sus nombres globales: uno repetido sustituye al otro sin avisar."""
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            ficheros = re.findall(r'<script[^>]* src="([\w./-]+\.js)"', f.read())
        self.assertGreater(len(ficheros), 5)
        de = {}
        for n in ficheros:
            with open(os.path.join(WEB, n), encoding="utf-8") as f:
                for x in re.findall(r"^(?:async )?function (\w+)", f.read(), re.M):
                    de.setdefault(x, []).append(n)
        self.assertEqual({k: v for k, v in de.items() if len(v) > 1}, {})


if __name__ == "__main__":
    unittest.main()
