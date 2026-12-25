"""Imagen dentro de imagen: edición, y que la copia de la vista previa y el montaje enseñan lo mismo en el mismo sitio."""
import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_correcciones as tc  # noqa: E402
import test_encadenado as tenc  # noqa: E402
from montador import color, corregidos, edicion, encadenado, montaje, recuadro, render  # noqa: E402
from montador.edicion import ErrorEdicion  # noqa: E402

A, B = tc.A, tc.B
MARRON, AZUL = tenc.MARRON, tenc.AZUL
WEB = os.path.join(os.path.dirname(recuadro.__file__), "estudio_web")


class Parte(unittest.TestCase):
    def test_validar_y_limpiar(self):
        self.assertIsNone(recuadro.invalido({"archivo": "B.MP4", "tam": 40, "forma": "circulo", "borde": False, "dura_s": 2}))
        for malo in ("x", {}, {"archivo": ""}, {"archivo": "B", "x": 1}, {"archivo": "B", "tam": 5}, {"archivo": "B", "forma": "estrella"},
                     {"archivo": "B", "posicion": "fuera"}, {"archivo": "B", "borde": 1}, {"archivo": "B", "entrada_s": -1}, {"archivo": "B", "dura_s": 0.1}):
            self.assertTrue(recuadro.invalido(malo), malo)
        self.assertEqual(recuadro.limpio({"archivo": "B", "tam": 30, "borde": True, "posicion": "arriba-derecha", "entrada_s": 0, "forma": "circulo"}),
                         {"archivo": "B", "forma": "circulo"})

    def test_sitio(self):
        x, y, w, h = recuadro.sitio({"tam": 30}, 16 / 9)
        self.assertAlmostEqual(w, 0.3)
        self.assertAlmostEqual(h, 0.3)
        self.assertAlmostEqual((1 - x - w) * 16 / 9, y)                   # el mismo margen a los dos lados
        x, y, w, h = recuadro.sitio({"tam": 30, "forma": "circulo", "posicion": "centro"}, 16 / 9)
        self.assertAlmostEqual(w * 16 / 9, h)
        self.assertAlmostEqual(x + w / 2, 0.5)
        for a in (9 / 16, 1, 4 / 3, 2.4):                                 # cabe y no se deforma
            _, _, w, h = recuadro.sitio({"tam": 40}, a)
            self.assertAlmostEqual(w * 16 / 9 / h, a)
            self.assertLessEqual(max(w, h), 0.4 + 1e-9)
        x, y, w, h = recuadro.sitio({}, 16 / 9, 1.2)                      # con el zoom al máximo sigue dentro
        self.assertAlmostEqual(0.5 + (x + w - 0.5) * 1.2, 1 - recuadro.MARGEN * 9 / 16)

    def test_ventana_y_partir(self):
        self.assertEqual(recuadro.ventana({}, 4), (0, 4))
        self.assertEqual(recuadro.ventana({"desde_s": 1, "dura_s": 2}, 4), (1, 3))
        self.assertEqual(recuadro.ventana({"desde_s": 1}, 4, 1.5), (1, 2.5))
        r = {"archivo": "B", "entrada_s": 5, "desde_s": 1, "dura_s": 3}
        self.assertEqual(recuadro.partir(r, 6, 2), [{"archivo": "B", "entrada_s": 5, "desde_s": 1}, {"archivo": "B", "entrada_s": 6, "dura_s": 2}])
        self.assertEqual(recuadro.partir(r, 6, 4.2), [{"archivo": "B", "entrada_s": 5, "desde_s": 1, "dura_s": 3}, {}])

    @unittest.skipUnless(shutil.which("node"), "sin node")
    def test_la_pagina_lo_pone_en_el_mismo_sitio(self):
        with open(os.path.join(WEB, "recuadro.js"), encoding="utf-8") as f:
            js = f.read()
        js = "const limitar = (x, a, b) => Math.min(Math.max(x, a), b);" + js[js.index("const REC = "):js.index("// --- en pausa")]
        casos = [({"posicion": p, "forma": f, "tam": t}, a, z) for p in recuadro.titulos.POSICIONES for f in recuadro.FORMAS for t in (10, 45)
                 for a in (0.5, 1.78, 2.4) for z in (1, 1.2)] + [({}, 1.5, 1)]
        tiempos = [({}, 4, None), ({"desde_s": 1, "dura_s": 2}, 4, None), ({"desde_s": 9}, 4, None), ({"desde_s": 1}, 4, 1.5)]
        out = subprocess.run(["node", "-e", js + f"console.log(JSON.stringify([{json.dumps(casos)}.map(c => recSitio(...c)), {json.dumps(tiempos)}.map(c => recVentana(...c))]))"],
                             capture_output=True, text=True, check=True).stdout
        sitios, ventanas = json.loads(out)
        for c, visto in zip(casos, sitios):
            for x, y in zip(visto, recuadro.sitio(*c)):
                self.assertAlmostEqual(x, y, places=6, msg=str(c))
        self.assertEqual([tuple(v) for v in ventanas], [recuadro.ventana(*c) for c in tiempos])


class Edicion(tc.Base):
    def test_poner_cambiar_dividir_y_quitar(self):
        edicion.recuadro(self.d, [A], {"archivo": "B.MP4", "entrada_s": 3, "tam": 30})
        self.assertEqual(self.trozos()[0]["recuadro"], {"archivo": "B.MP4", "entrada_s": 3})
        edicion.recuadro(self.d, [A], {"forma": "circulo"})
        self.assertEqual(self.trozos()[0]["recuadro"], {"archivo": "B.MP4", "entrada_s": 3, "forma": "circulo"})
        self.assertIn("recuadro", next(t for t in edicion.resumen_linea(self.d)["segmentos"][0]["tomas"] if t["archivo"] == "A.MP4"))
        edicion.dividir(self.d, A, 14.0)
        a = [t for t in self.trozos() if t["archivo"] == "A.MP4"]
        self.assertEqual([t["recuadro"].get("entrada_s") for t in a], [3, 7])
        edicion.recuadro(self.d, [A], {"archivo": "A.MP4"})                       # otro archivo: desde su principio
        self.assertEqual(self.trozos()[0]["recuadro"], {"archivo": "A.MP4", "forma": "circulo"})
        edicion.recuadro(self.d, [A], quitar=True)
        self.assertNotIn("recuadro", self.trozos()[0])

    def test_lo_que_no_vale(self):
        for malo in ({"archivo": "NO.MP4"}, {"tam": 30}, {}, {"archivo": "B.MP4", "entrada_s": 5000}, {"archivo": "B.MP4", "tam": 90}):
            with self.assertRaises(ErrorEdicion, msg=malo):
                edicion.recuadro(self.d, [A], malo)
        with self.assertRaises(ErrorEdicion):
            edicion.recuadro(self.d, [A])

    def test_avisa_si_el_video_se_acaba(self):
        dur = next(e for e in tc.te.ENTRADAS if e["archivo"] == "B.MP4")["duracion_s"]
        self.assertTrue(edicion.recuadro(self.d, [A], {"archivo": "B.MP4", "entrada_s": dur - 2})["avisos"])

    def test_la_linea_y_la_copia(self):
        self.proxies()
        edicion.recuadro(self.d, [A], {"archivo": "B.MP4"})
        de_a = lambda: next(t for t in self.llamar("linea")["segmentos"][0]["tomas"] if t["archivo"] == "A.MP4")
        a = de_a()
        self.assertIsNone(a["corregido"]["normal"])
        r = self.llamar("corregir", archivo=a["archivo"], entrada_s=a["entrada_s"], salida_s=a["salida_s"], recuadro=a["recuadro"])
        self.assertEqual(de_a()["corregido"]["normal"], r["ruta"])
        self.llamar("corregir", 400, archivo=a["archivo"], entrada_s=1, salida_s=3, recuadro={"archivo": "B.MP4", "tam": 1})
        lista = self.llamar("archivos")["archivos"]
        self.assertIn(("B.MP4", "video"), [(x["archivo"], x["tipo"]) for x in lista])
        self.assertNotIn("ruta", lista[0])

    def test_la_exportacion_lo_prepara(self):
        """El camino entero hasta la lista de lo que se exporta, no solo el render: sale con su ruta, o se dice qué falta."""
        with open(os.path.join(self.d, "catalogo.json"), encoding="utf-8") as f:
            entradas = json.load(f)["entradas"]
        for e in entradas:
            e["ruta"] = os.path.join(self.d, e["archivo"])
            os.makedirs(os.path.dirname(e["ruta"]), exist_ok=True)
            open(e["ruta"], "wb").close()
        componer = montaje.elecciones.componer_segmento
        cuadrado = mock.patch.object(montaje.elecciones, "componer_segmento",
                                     lambda *a: {**componer(*a), "falta_s": 0, "sobra_s": 0, "avisos": ["uno"], "apertura_s": 1.5})
        dentro = next(e for e in entradas if e["archivo"] == "C.MP4" or e["archivo"].endswith("/C.MP4"))
        edicion.recuadro(self.d, [A], {"archivo": dentro["archivo"]})
        with cuadrado:
            edl = montaje._edl_clips(self.d, {"id": "s1"}, entradas)[1]
            self.assertEqual((edl["avisos"], edl["apertura_s"]), (["uno"], 1.5))
            self.assertEqual([t["recuadro"]["ruta"] for t in edl["tomas"] if t.get("recuadro")], [dentro["ruta"]])
            os.unlink(dentro["ruta"])
            with self.assertRaisesRegex(ValueError, "en su recuadro"):
                montaje._edl_clips(self.d, {"id": "s1"}, entradas)


class LoQueSeVe(tc.Base):
    """El mismo recuadro en la copia de la vista previa y en el montaje."""

    def comparar(self, toma, puntos, fuente="B.MP4", tipo="video", previo=None, llena=1.0):
        """`puntos`: [(fotograma, x, y en partes del cuadro que se ve, color)]."""
        rutas = {k: os.path.join(self.d, "proxies", k[0] + ".mp4") for k in ("A.MP4", "B.MP4")}
        toma = {"archivo": "A.MP4", "ruta": self.original or rutas["A.MP4"], "entrada_s": 10, "salida_s": 12, **toma}
        r = dict(toma["recuadro"], ruta=getattr(self, "foto", None) if tipo == "foto" else rutas["B.MP4"], tipo=tipo, duracion_s=20)
        salida, previa, n = os.path.join(self.d, "e.mp4"), None, 0
        if previo:
            previo = {"archivo": "B.MP4", "entrada_s": 5, "salida_s": 7, **previo}
            n = encadenado.fotogramas(toma, 50, 25)
            render._toma_intermedia(0, dict(previo, ruta=rutas["B.MP4"]), 50, 960, 540, 540, os.path.join(self.d, "p.mp4"), "t", n)
            previa = (os.path.join(self.d, "p.mp4"), 50)
        render._toma_intermedia(1, dict(toma, recuadro=r), 50, 960, 540, 540, salida, "t", 0, previa)
        c = corregidos.hacer(self.d, self.a._del_catalogo("A.MP4"), toma, previo=previo and (self.a._del_catalogo("B.MP4"), previo))
        copia, f0 = os.path.join(self.d, c["ruta"]), round((toma["entrada_s"] - c["desde_s"]) / c.get("velocidad", 1) * 25)
        self.assertAlmostEqual(render.duracion(salida), 2, delta=0.02)
        for f, x, y, color in puntos:
            en = lambda k: f"(iw-2)*{0.5 + (x - 0.5) / k:.4f}:(ih-2)*{0.5 + (y - 0.5) / k:.4f}"
            for que, visto in (("montaje", tenc.cuadro(salida, f, en(1))), ("copia", tenc.cuadro(copia, f0 + f, en(llena)))):
                for a, b in zip(visto, color):
                    self.assertAlmostEqual(a, b, delta=8, msg=f"{que}, fotograma {f} en {x}, {y}: {visto} y no {color}")
        return salida, copia

    original = None

    def test_video_entero_con_su_borde(self):
        self.proxies()
        x, y, w, h = recuadro.sitio({}, 16 / 9)
        for f in (0, 25, 49):
            self.comparar({"recuadro": {"archivo": "B.MP4"}}, [(f, x + w / 2, y + h / 2, AZUL), (f, x + w / 2, y + 0.0005, (255,) * 3),
                                                               (f, x + 0.001, y + 0.002, MARRON), (f, x - 0.02, y + h / 2, MARRON), (f, 0.3, 0.7, MARRON)])

    def test_circulo_a_ratos_con_velocidad_y_rampa(self):
        self.proxies()
        r = {"archivo": "B.MP4", "forma": "circulo", "posicion": "centro", "tam": 50, "borde": False, "desde_s": 0.6, "dura_s": 1.0}
        toma = {"entrada_s": 8, "salida_s": 12, "velocidad": 2, "rampa": {"forma": "frena"}, "recuadro": r}
        self.comparar(toma, [(10, 0.5, 0.5, MARRON), (28, 0.5, 0.5, AZUL), (28, 0.5 - 0.5 * 9 / 32 + 0.01, 0.27, MARRON), (45, 0.5, 0.5, MARRON)])

    def test_lleva_el_color_del_montaje(self):
        """El color de todo el montaje cae también en el recuadro: igual en la copia y en lo que se exporta."""
        self.proxies()
        edicion.color_montaje(self.d, {"saturacion": -100, "vineta": 100})
        gris = lambda c: (round(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]),) * 3
        tinte = color.tinte(corregidos.color_montaje(self.d))
        self.assertNotIn("vineta", tinte)
        x, y, w, h = recuadro.sitio({"posicion": "centro"}, 16 / 9)
        self.comparar({"recuadro": {"archivo": "B.MP4", "posicion": "centro", "tinte": tinte}}, [(20, x + w / 2, y + h / 2, gris(AZUL))])
        # y al exportar lo pone montaje.py
        self.assertIn('"tinte": color.con_lut', open(montaje.__file__, encoding="utf-8").read())

    def test_foto_girada(self):
        self.proxies()
        self.foto = os.path.join(self.d, "f.jpg")
        tc.ff("-f", "lavfi", "-i", "color=0x8090c0:s=1200x800,format=gbrp", "-frames:v", "1", self.foto)
        ruta = os.path.join(self.d, "catalogo.json")
        with open(ruta, encoding="utf-8") as f:
            cat = json.load(f)
        (cat["entradas"] if isinstance(cat, dict) else cat).append({"archivo": "f.jpg", "id": "ff", "tipo": "foto", "ruta": self.foto, "fecha": "2026-01-01 10:00:00"})
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(cat, f)
        self.a.vista_foto("ff")
        x, y, w, h = recuadro.sitio({"posicion": "abajo-izquierda", "tam": 40}, 1.5)
        self.comparar({"recuadro": {"archivo": "f.jpg", "posicion": "abajo-izquierda", "tam": 40}},
                      [(3, x + w / 2, y + h / 2, AZUL), (40, x + 0.02, y + h - 0.03, AZUL), (40, x + w + 0.02, y + h / 2, MARRON)], tipo="foto")

    def test_con_un_4_3_que_la_pagina_amplia(self):
        """El proxy de un 4:3 lleva bandas y la página lo amplía hasta llenar: el recuadro se coloca en lo que se ve."""
        self.proxies()
        self.original = os.path.join(self.d, "g.mp4")
        tc.video(self.original, "604030", tam="640x480")
        proxy = os.path.join(self.d, "proxies", "A.mp4")
        tc.ff("-i", self.original, "-vf", "scale=576:432,pad=768:432:96:0", "-c:v", "libx264", "-crf", "5", "-colorspace", "bt709", proxy)
        e = self.a._del_catalogo("A.MP4")
        ruta = os.path.join(self.d, "catalogo.json")
        with open(ruta, encoding="utf-8") as f:
            cat = json.load(f)
        next(x for x in cat["entradas"] if x["archivo"] == e["archivo"])["resolucion"] = "640x480"
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(cat, f)
        x, y, w, h = recuadro.sitio({}, 16 / 9)
        self.comparar({"recuadro": {"archivo": "B.MP4", "borde": False}}, [(20, x + w / 2, y + h / 2, AZUL), (20, x + 0.02, y + 0.03, AZUL), (20, x + w - 0.02, y + h - 0.03, AZUL),
                      (20, x - 0.02, y + h / 2, MARRON), (20, x + w / 2, y + h + 0.03, MARRON)], llena=4 / 3)

    def test_la_cola_del_encadenado_lo_lleva(self):
        self.proxies()
        # sale un clip azul con un recuadro marrón en medio, y entra uno marrón con uno azul en una esquina
        x, y, w, h = recuadro.sitio({}, 16 / 9)
        prev = {"recuadro": {"archivo": "A.MP4", "posicion": "centro", "borde": False, "entrada_s": 3}}
        toma = {"encadenado_s": 0.4, "recuadro": {"archivo": "B.MP4", "borde": False}}
        real = render._con_recuadro
        def con_ruta(c, *a):                                         # el del anterior, con la ruta que pondría montaje._edl_clips
            r = dict(c["recuadro"], ruta=os.path.join(self.d, "proxies", c["recuadro"]["archivo"][0] + ".mp4"), tipo="video", duracion_s=20)
            return real(dict(c, recuadro=r), *a)
        with mock.patch.object(render, "_con_recuadro", con_ruta):
            self.comparar(toma, [(0, 0.5, 0.5, MARRON), (0, 0.2, 0.5, AZUL), (5, 0.2, 0.5, tenc.entre(AZUL, MARRON, 0.5)),
                                 (30, 0.2, 0.5, MARRON), (30, x + w / 2, y + h / 2, AZUL)], previo=prev)


class Orden(tc.Cli):
    def test_correcciones_por_la_cli(self):
        self.cli("trozo", "recuadro", A, "--archivo", "B.MP4", "--entrada", "2", "--forma", "circulo", "--borde", "off")
        self.assertEqual(self.trozos()[0]["recuadro"], {"archivo": "B.MP4", "entrada_s": 2, "forma": "circulo", "borde": False})
        self.cli("trozo", "recuadro", A, "--quitar")
        self.assertNotIn("recuadro", self.trozos()[0])


if __name__ == "__main__":
    unittest.main()
