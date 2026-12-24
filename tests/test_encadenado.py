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

    def test_transicion(self):
        def ver():
            t = self.trozos()[1]
            return t.get("encadenado_s"), t.get("transicion"), t.get("fundido_img_entrada_s")
        edicion.fundido_imagen(self.d, [B], entrada_s=0.3)
        edicion.fundido_imagen(self.d, [B], transicion="empuje_izq")
        self.assertEqual(ver(), (encadenado.DURA_S, "empuje_izq", None))
        edicion.fundido_imagen(self.d, [B], encadenado_s=0.8)
        edicion.fundido_imagen(self.d, [B], transicion="circulo")
        self.assertEqual(ver(), (0.8, "circulo", None))                      # cambiar de forma no cambia lo que dura
        edicion.fundido_imagen(self.d, [B], transicion="disolver")
        self.assertEqual(ver(), (0.8, None, None))
        edicion.fundido_imagen(self.d, [B], transicion="negro", encadenado_s=0.4)
        self.assertEqual(ver(), (0.4, "negro", None))
        for quitar in ({"transicion": "corte"}, {"encadenado_s": 0}, {"entrada_s": 0.2}):
            edicion.fundido_imagen(self.d, [B], transicion="negro")
            edicion.fundido_imagen(self.d, [B], **quitar)
            self.assertEqual(ver()[:2], (None, None), quitar)
        for malo in ({"transicion": "estrella"}, {"transicion": 3}, {"transicion": "zoom", "encadenado_s": 0}, {"transicion": "zoom", "entrada_s": 0.2},
                     {"transicion": "corte", "encadenado_s": 0.3}):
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


class Transiciones(tc.Base):
    """Cada transición: empieza en el anterior, acaba en el nuevo, y la copia de la vista previa pasa por donde pasa el montaje."""

    def cuadros(self, ruta, desde, n):
        crudo = tc.ff("-i", ruta, "-vf", f"trim=start_frame={desde}:end_frame={desde + n},setpts=PTS-STARTPTS,scale=48:27:flags=area,format=gray", "-f", "rawvideo", "-")
        self.assertEqual(len(crudo), 48 * 27 * n)
        return [crudo[i:i + 48 * 27] for i in range(0, len(crudo), 48 * 27)]

    def comprobar(self, transiciones):
        self.proxies()
        tc.ff("-y", "-f", "lavfi", "-i", "testsrc2=s=960x540:r=25:d=12", "-c:v", "libx264", "-preset", "ultrafast", "-g", "25", "-pix_fmt", "yuv420p",
              os.path.join(self.d, "proxies", "A.mp4"))      # con dibujo: así se nota lo que se mueve
        ea, eb = (self.a._del_catalogo(k) for k in ("A.MP4", "B.MP4"))
        a = {"archivo": "A.MP4", "ruta": os.path.join(self.d, "proxies", "A.mp4"), "entrada_s": 10, "salida_s": 11}
        base, n = os.path.join(self.d, "a.mp4"), 10
        colas = render.colas([a, {"archivo": "B.MP4", "encadenado_s": n / 25}], [25, 25])
        render._toma_intermedia(0, a, 25, 960, 540, 540, base, "t", colas[0])
        dif = lambda x, y: sum(abs(p - q) for p, q in zip(x, y)) / len(x)
        vistos = {}
        for t in transiciones:
            with self.subTest(transicion=t):
                b = {"archivo": "B.MP4", "ruta": os.path.join(self.d, "proxies", "B.mp4"), "entrada_s": 5, "salida_s": 6, "encadenado_s": n / 25, "transicion": t}
                m = os.path.join(self.d, "b.mp4")
                render._toma_intermedia(1, b, 25, 960, 540, 540, m, "t", colas[1], (base, 25))
                r = corregidos.hacer(self.d, eb, b, previo=(ea, encadenado.anterior(a)))
                f0 = round((b["entrada_s"] - r["desde_s"]) * 25)
                montaje, copia = self.cuadros(m, 0, 20), self.cuadros(os.path.join(self.d, r["ruta"]), f0, 20)
                for i, (x, y) in enumerate(zip(montaje, copia)):
                    self.assertLess(dif(x, y), 4, f"fotograma {i}")
                self.assertLess(dif(montaje[0], self.cuadros(base, 25, 1)[0]), 6, "no empieza en el anterior")
                self.assertGreater(dif(montaje[0], montaje[12]), 10)
                vistos[t] = montaje[4]
        for x in vistos:                                    # y ninguna se queda en otra
            for y in vistos:
                if x < y:
                    self.assertGreater(dif(vistos[x], vistos[y]), 0.5, (x, y))

    def test_las_que_mueven(self):
        self.comprobar(["disolver", "zoom", "empuje_izq", "empuje_der", "empuje_arr"])

    def test_las_demas(self):
        self.comprobar([t for t in encadenado.TRANSICIONES if t not in ("disolver", "zoom") and not t.startswith("empuje")])

    def test_dentro_de_lo_que_se_ve(self):
        """Con un zoom que se acerca, la copia lleva la transición solo en la parte que la página enseña."""
        self.proxies()
        self.assertEqual(corregidos._transicion({"archivo": "B.MP4", "entrada_s": 5, "salida_s": 6, "encadenado_s": 0.4}), {})
        b = {"archivo": "B.MP4", "entrada_s": 5, "salida_s": 6, "encadenado_s": 0.4, "transicion": "empuje_izq", "zoom": "alejar", "zoom_pct": 20}
        self.assertGreater(corregidos._transicion(b)["amplia"], 1.05)


class Segmentos(tc.Base):
    def test_un_segmento_entero_y_no_quedan_restos(self):
        """La cola de cada pieza pasa a la siguiente, también si la anterior cae fuera de la ventana."""
        orig = {}
        for n, c in (("A", "604030"), ("B", "8090c0")):
            orig[n] = os.path.join(self.d, "orig", n + ".MP4")
            tc.video(orig[n], c, tam="1280x720")
        edl = [{"archivo": "A.MP4", "ruta": orig["A"], "entrada_s": 10, "salida_s": 12, "t_segmento_s": 0},
               {"archivo": "B.MP4", "ruta": orig["B"], "entrada_s": 5, "salida_s": 7, "t_segmento_s": 2, "encadenado_s": 0.4},
               {"archivo": "A.MP4", "ruta": orig["A"], "entrada_s": 3, "salida_s": 5, "t_segmento_s": 4, "encadenado_s": 0.4}]
        salida = os.path.join(self.d, "seg.mp4")
        tramo = {"inicio_s": 0, "fin_s": 6, "ruta": orig["A"], "cancion": "x"}
        render.segmento_clips(self.d, {"id": "s1"}, edl, tramo, salida)
        for f, esperado in ((49, MARRON), (50, MARRON), (55, entre(MARRON, AZUL, 0.5)), (62, AZUL), (99, AZUL), (105, entre(AZUL, MARRON, 0.5)), (149, MARRON)):
            visto = cuadro(salida, f)
            for x, y in zip(visto, esperado):
                self.assertAlmostEqual(x, y, delta=7, msg=f"fotograma {f}: {visto} y no {esperado}")
        self.assertFalse([x for x in os.listdir(self.d) if x.startswith(".tomas_")])
        self.assertEqual(len([x for x in os.listdir(render.carpeta_piezas(self.d)) if x.endswith(".cola.mp4")]), 2)
        # si cambia la primera, la segunda (que lleva su cola) también; la tercera, no
        edl[0]["zoom"] = "acercar"
        self.assertEqual(render.segmento_clips(self.d, {"id": "s1"}, edl, tramo, salida), 1)
        otro = os.path.join(self.d, "otro")
        render.segmento_clips(otro, {"id": "s1"}, edl, tramo, salida, ventana=(100, 150))
        for f, esperado in ((99, (0, 0, 0)), (105, entre(AZUL, MARRON, 0.5)), (149, MARRON)):
            for x, y in zip(cuadro(salida, f), esperado):
                self.assertAlmostEqual(x, y, delta=7, msg=f"fotograma {f}")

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
  sel("d1#0"); res.primero = !!fila("Transición");
  sel("d1#1"); res.sin_nada = !!fila("Dura");
  const st = fila("Transición").children[1]; res.opciones = st.children.map(o => o.value);
  st.value = "barrido_izq"; st.oy.change(); await disparar(); res.transicion = editar().at(-1);
  run(`Object.assign(L.items[1].toma, { encadenado_s: 0.3, transicion: "barrido_izq" })`);
  sel("d1#0"); sel("d1#1"); const r = fila("Dura").children[1];
  r.value = "0.5"; r.oy.input(); await disparar(); res.enviado = editar().slice(-1);
  // la copia que falta se pide con la toma anterior
  run(`Object.assign(L.items[1].toma, { encadenado_s: 0.5, zoom: "alejar", zoom_pct: 6, previo: { archivo: "A.mp4", entrada_s: 1, salida_s: 2 }, proxy: "p.mp4", corregido: { normal: null, ligera: null, desde_s: 0 } })`);
  res.peticion = run(`corPeticion(L.items[1])`);
  run(`corLocal("color", [refDe(L.items[1])], { contraste: null })`); res.sigue = run(`!!L.items[1].toma.corregido`);
  // fotos: la anterior encima, yéndose
  const im = { dataset: {}, style: {}, hidden: false }, caja = { style: {}, firstElementChild: im };
  ctx.cola = els["#lin-cola"] = { style: {}, firstElementChild: caja };
  run(`L.cola = null`);
  run(`{ const fs = L.items.filter(x => x.tipo === "foto"), f = fs[0]; if (fs.length < 2) L.items.push({ ...f, clave: "f1#9", ini: f.fin, fin: f.fin + 3, foto: { ...f.foto, id: "z", archivo: "z.jpg" } }); }
    var G = L.items.filter(x => x.tipo === "foto"); G[1].foto = { ...G[1].foto, encadenado_s: 0.5 };`);
  const op = d => run(`pintarEncadenado(G[1], G[1].ini + ${d}); cola.style.opacity`);
  run(`pintarEncadenado(G[0], G[0].ini + 1)`);
  res.precarga = [im.dataset.src === run(`fuenteFoto(G[0])`), ctx.cola.style.opacity];
  res.opacidades = [op(0), op(0.25), op(0.5), op(2)];
  const paso = (t, d) => { run(`G[1].foto.transicion = ${JSON.stringify(t)}; pintarEncadenado(G[1], G[1].ini + ${d})`);
    return [run(`cola.style.opacity`), caja.style.opacity, caja.style.transform, ctx.cola.style.backgroundColor, run(`entradaFoto(G[1], G[1].ini + ${d})`)]; };
  res.empuje = [paso("empuje_izq", 0), paso("empuje_izq", 0.25), paso("empuje_izq", 0.6)]; res.zoom = paso("zoom", 0.25);
  res.blanco = [paso("blanco", 0), paso("blanco", 0.1), paso("blanco", 0.4)];
  run(`delete G[1].foto.transicion`);
  res.tabla = run(`TRANSICIONES`); res.acerca = run(`ZOOM_TRANSICION`);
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
        self.assertFalse(self.r["sin_nada"])
        self.assertEqual(self.r["opciones"], ["corte", *self.r["tabla"]])
        self.assertEqual((self.r["transicion"]["accion"], self.r["transicion"]["transicion"]), ("fundido_imagen", "barrido_izq"))
        self.assertNotIn("encadenado_s", self.r["transicion"])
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

    def test_las_mismas_que_el_motor(self):
        self.assertEqual({k: v[1] for k, v in self.r["tabla"].items()}, {k: k in encadenado.DE_FOTO for k in encadenado.TRANSICIONES})
        self.assertEqual(self.r["acerca"], encadenado.ZOOM_MAS)

    def test_fotos_que_se_empujan_y_destello(self):
        """Los mismos números que da ffmpeg en ese punto (vf_xfade: slideleft y fadewhite)."""
        inicio, medio, fin = self.r["empuje"]
        self.assertEqual((inicio[0], inicio[4]), ("1", "translate(100%, 0) "))
        self.assertEqual((medio[0], medio[2], medio[3], medio[4]), ("1", "translate(-50%, 0)", "transparent", "translate(50%, 0) "))
        self.assertEqual((fin[0], fin[4]), ("0", ""))
        self.assertEqual((self.r["zoom"][0], self.r["zoom"][2]), ("0.5", "scale(1.15)"))
        inicio, pronto, tarde = self.r["blanco"]
        self.assertEqual(inicio[:2] + inicio[3:], ["1", "1", "#fff", ""])
        for (op, foto, *_), p in ((pronto, 0.2), (tarde, 0.8)):
            q = 1 - p
            s = lambda a, b, v: (lambda x: x * x * (3 - 2 * x))(min(max((v - a) / (b - a), 0), 1))
            self.assertAlmostEqual(float(op) * float(foto), s(.8, 1, q) * q, delta=0.003)
            self.assertAlmostEqual(1 - float(op), (1 - s(.2, 1, q)) * p, delta=0.003)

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
