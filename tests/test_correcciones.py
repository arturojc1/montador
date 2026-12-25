"""Corrección de color y de sonido de punta a punta: edición, API, CLI, copias corregidas y render."""
import base64
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio as te  # noqa: E402
from montador import biblioteca, catalogo, audio, corregidos, edicion, elecciones, fotos, montaje, optica, render  # noqa: E402
from montador.api import Api  # noqa: E402
from montador.edicion import ErrorEdicion  # noqa: E402

RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
A, B = "s1/A.MP4@10.0", "s1/B.MP4@5.0"


def ff(*args):
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *args], capture_output=True)
    if r.returncode:
        raise AssertionError(r.stderr.decode())
    return r.stdout


def video(ruta, color, dur=20, tam="768x432"):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    ff("-f", "lavfi", "-i", f"color=0x{color}:s={tam}:d={dur}:r=25,format=gbrp", "-f", "lavfi", "-i", f"sine=f=440:d={dur}:r=48000",
       "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "5",
       "-colorspace", "bt709", "-c:a", "aac", ruta)


def rgb(ruta, t=0.5):
    return list(ff("-ss", str(t), "-i", ruta, "-frames:v", "1", "-vf",
                   "scale=in_color_matrix=bt709:in_range=tv,format=rgb24,crop=2:2:iw/2:ih/2", "-f", "rawvideo", "-")[:3])


class Base(te.Base):
    def setUp(self):
        super().setUp()
        previo = os.environ.pop("MONTADOR_LOTE", None)
        self.addCleanup(lambda: previo is not None and os.environ.__setitem__("MONTADOR_LOTE", previo))
        te.escribir(self.fichero("s1"), {"segmento": "s1", "trozos": [
            te.trozo("A.MP4", 10.0, 18.0), te.trozo("B.MP4", 5.0, 9.0, voz=True)]})
        self.a = Api(self.d)

    def trozos(self):
        return self.leer("estudio/s1.json")["trozos"]

    def proxies(self):
        video(os.path.join(self.d, "proxies", "A.mp4"), "604030")
        video(os.path.join(self.d, "proxies", "B.mp4"), "8090c0")

    def llamar(self, op, estado=200, **args):
        s, r = self.a.llamar(op, args)
        self.assertEqual(s, estado, r)
        return r


ROJIZA = "LUT_3D_SIZE 2\n" + "1 0.2 0\n" * 8


class Edicion(Base):
    def test_color_se_acumula_se_quita_y_se_deshace(self):
        r = edicion.color(self.d, [A, B], cambios={"exposicion": 0.5, "ruedas": {"luces": [0.1, 0, 0]}})
        self.assertEqual(len(r["cambios"]), 2)
        self.assertEqual(r["cambios"][0]["campos"]["color"]["antes"], None)
        edicion.color(self.d, [A], cambios={"exposicion": None, "contraste": 20})
        self.assertEqual(self.trozos()[0]["color"], {"contraste": 20, "ruedas": {"luces": [0.1, 0, 0]}})
        edicion.color(self.d, [A], quitar=True)
        self.assertNotIn("color", self.trozos()[0])
        edicion.deshacer(self.d)
        self.assertEqual(self.trozos()[0]["color"]["contraste"], 20)
        edicion.color(self.d, [A], cambios={"contraste": 0, "ruedas": {"luces": None}})
        self.assertNotIn("color", self.trozos()[0])                 # neutro del todo: no queda campo

    def test_color_no_valido_no_toca_nada(self):
        antes = self.trozos()
        for kw in ({"cambios": {"exposicion": 9}}, {"cambios": {"brillo": 1}}, {"cambios": {}}, {}, {"quitar": True, "auto": True},
                   {"igualar": "s1/A.MP4"}, {"igualar": "s1/NO.MP4@1.0"}):
            with self.assertRaises(ErrorEdicion, msg=str(kw)):
                edicion.color(self.d, [A], **kw)
        self.assertEqual(self.trozos(), antes)

    def test_audio(self):
        edicion.audio(self.d, [B], preset="voz")
        self.assertEqual(self.trozos()[1]["audio"], audio.PRESETS["voz"]["audio"])
        edicion.audio(self.d, [B], cambios={"ruido": None, "eq_graves": -3})
        a = self.trozos()[1]["audio"]
        self.assertNotIn("ruido", a)
        self.assertEqual(a["eq_graves"], -3)
        r = edicion.audio(self.d, [A], cambios={"compresor": 30})
        self.assertTrue(any("mudo" in x for x in r["avisos"]))
        edicion.audio(self.d, [B], bajar=[3, 4, -60])
        edicion.audio(self.d, [B], bajar=[1.5, 2, -12])
        edicion.audio(self.d, [B], preset="viento")                          # el ajuste cambia; lo bajado sigue
        self.assertEqual(self.trozos()[1]["audio"], {**audio.PRESETS["viento"]["audio"], "bajadas": [[1.5, 2, -12], [3, 4, -60]]})
        edicion.audio(self.d, [B], cambios={"bajadas": None})
        self.assertNotIn("bajadas", self.trozos()[1]["audio"])
        for malo in ([3, 3, -6], [3, 4, 1], [3, 4], "x"):
            with self.assertRaises(edicion.ErrorEdicion):
                edicion.audio(self.d, [B], bajar=malo)
        edicion.audio(self.d, [A, B], quitar=True)
        self.assertFalse(any("audio" in t for t in self.trozos()))
        for kw in ({"preset": "nada"}, {"cambios": {"graves_hz": 10}}, {"cambios": {"zumbido": 55}}, {}):
            with self.assertRaises(ErrorEdicion):
                edicion.audio(self.d, [B], **kw)

    def test_dividir_conserva_las_correcciones(self):
        edicion.color(self.d, [A], cambios={"contraste": 20})
        edicion.audio(self.d, [A], cambios={"ruido": 20})
        edicion.dividir(self.d, A, 14.0)
        self.assertEqual([(t["color"], t["audio"]) for t in self.trozos() if t["archivo"] == "A.MP4"],
                         [({"contraste": 20}, {"ruido": 20})] * 2)

    def test_foto(self):
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg", "compases_por_foto": 2})
        edicion.foto_color(self.d, "fotos", ["F1.jpg", "F2.jpg"], cambios={"look": "cine"})
        edicion.foto_zoom(self.d, "fotos", "F1.jpg", "acercar")
        self.assertEqual(self.leer("estudio/fotos.json")["efectos"],
                         {"F1.jpg": {"zoom": "acercar", "color": {"look": "cine"}}, "F2.jpg": {"color": {"look": "cine"}}})
        edicion.foto_color(self.d, "fotos", "F1.jpg", quitar=True)
        self.assertEqual(self.leer("estudio/fotos.json")["efectos"]["F1.jpg"], {"zoom": "acercar"})

    def test_auto_e_igualar_miden_el_proxy(self):
        self.proxies()
        edicion.color(self.d, [A], cambios={"look": "cine", "contraste": 50})
        edicion.color(self.d, [A], auto=True)
        c = self.trozos()[0]["color"]
        self.assertEqual(c["look"], "cine")                             # el aspecto elegido se queda
        self.assertGreater(c["exposicion"], 0)
        self.assertLess(c["temperatura"], 0)
        edicion.color(self.d, [A], quitar=True)
        video(os.path.join(self.d, "proxies", "A.mp4"), "605048")
        video(os.path.join(self.d, "proxies", "B.mp4"), "7c7474")
        edicion.color(self.d, [A], igualar=B)
        cor = self.llamar("corregir", archivo="A.MP4", entrada_s=10, salida_s=18, color=self.trozos()[0]["color"])
        antes, tras, meta = [0x60, 0x50, 0x48], rgb(os.path.join(self.d, cor["ruta"])), [0x7c, 0x74, 0x74]
        dif = lambda x: sum(abs(p - q) for p, q in zip(x, meta))
        self.assertLess(dif(tras), dif(antes) * 0.35, (tras, meta))

    def test_un_efecto_sin_sonido_no_cambia_el_montaje(self):
        t = dict(te.trozo("A.MP4", 1, 5), audio={"ruido": 20}, color={"contraste": 5})
        self.assertEqual(elecciones.efectos_de(t), {"color": {"contraste": 5}})          # mudo: el sonido no cuenta
        self.assertIn("audio", elecciones.efectos_de(dict(t, voz=True)))
        self.assertIn("audio", elecciones.efectos_de(dict(t, sonido="ambiente")))


    def test_optica(self):
        edicion.optica(self.d, [A, B], cambios={"estabilizar": 50, "lente": 20})
        edicion.optica(self.d, [A], cambios={"lente": None})
        self.assertEqual([t["optica"] for t in self.trozos()[:2]], [{"estabilizar": 50}, {"estabilizar": 50, "lente": 20}])
        edicion.dividir(self.d, A, 14.0)
        self.assertEqual([t["optica"] for t in self.trozos() if t["archivo"] == "A.MP4"], [{"estabilizar": 50}] * 2)
        edicion.optica(self.d, [B], quitar=True)
        self.assertNotIn("optica", next(t for t in self.trozos() if t["archivo"] == "B.MP4"))
        for kw in ({}, {"cambios": {}}, {"cambios": {"estabilizar": 101}}, {"cambios": {"giro": 1}}, {"cambios": {"lente": 5}, "quitar": True}):
            with self.assertRaises(ErrorEdicion):
                edicion.optica(self.d, [B], **kw)
        self.assertEqual(elecciones.efectos_de(dict(te.trozo("A.MP4", 1, 5), optica={"lente": 5})), {"optica": {"lente": 5}})

    def test_revelar_un_video_desde_la_pagina(self):
        self.proxies()
        ruta = os.path.join(self.d, "A de verdad.mp4")
        video(ruta, "686868", dur=2)
        c = self.leer("catalogo.json")
        for e in c["entradas"] if isinstance(c, dict) else c:
            if e["archivo"] == "A.MP4":
                e.update(ruta=ruta, duracion_s=2)
        te.escribir(os.path.join(self.d, "catalogo.json"), c)
        r = self.llamar("revelado", archivo="A.MP4", t_s=0.5, revelado={"perfil": "gplog2"})
        self.assertEqual(r["revelado"], {"perfil": "ninguno"})
        self.assertIn("A.MP4", r["misma_camara"])
        self.assertTrue(r["imagen"].startswith("data:image/jpeg"))
        r = self.llamar("revelar", archivo="A.MP4", revelado={"perfil": "gplog2", "ev": 1})
        self.assertRegex(r["proxy"], r"^proxies/A\.[0-9a-f]{8}\.mp4$")
        self.assertTrue(os.path.isfile(os.path.join(self.d, r["proxy"])))
        e = next(e for e in catalogo.cargar(self.d) if e["archivo"] == "A.MP4")
        self.assertEqual((e["proxy"], e["revelado"]), (r["proxy"], {"perfil": "gplog2", "ev": 1}))
        for malo in ({"perfil": "x"}, {}, None, {"perfil": "gplog2", "ev": 9}, {"perfil": "lut:no está"}):
            self.llamar("revelar", 400, archivo="A.MP4", revelado=malo)
        self.llamar("revelar", 404, archivo="no.mp4", revelado={"perfil": "hlg"})
        self.assertEqual(self.llamar("revelado", archivo="A.MP4")["revelado"], {"perfil": "gplog2", "ev": 1})       # lo que falla no cambia nada

    def test_lut_del_proyecto(self):
        for f in os.listdir(biblioteca.carpeta_luts()) if os.path.isdir(biblioteca.carpeta_luts()) else []:
            os.remove(os.path.join(biblioteca.carpeta_luts(), f))            # la biblioteca de pruebas la comparten todas las clases
        with self.assertRaises(ErrorEdicion):
            edicion.color(self.d, [A], cambios={"lut": "rojiza"})
        r = self.llamar("lut_anadir", nombre="rojiza.cube", texto=ROJIZA)
        self.assertEqual((r, self.llamar("luts")), ({"nombre": "rojiza", "luts": ["rojiza"]}, {"luts": ["rojiza"]}))
        self.assertEqual(len(self.llamar("lut", nombre="rojiza")["tabla"]), 33 ** 3 * 3)
        self.llamar("lut", 404, nombre="../rojiza")
        self.llamar("lut_anadir", 400, nombre="x.cube", texto="nada")
        self.llamar("lut_anadir", 400, nombre="x.cube")
        edicion.color(self.d, [A], cambios={"lut": "rojiza"})
        self.assertEqual(edicion.resumen_linea(self.d)["luts"], ["rojiza"])
        self.proxies()
        r = self.llamar("corregir", archivo="A.MP4", entrada_s=1, salida_s=3, color={"lut": "rojiza"})
        x = rgb(os.path.join(self.d, r["ruta"]))
        self.assertGreater(x[0], 200)
        self.assertLess(x[2], 40)
        # otra LUT con el mismo nombre de fichero es otra copia
        with open(os.path.join(self.d, "luts", "rojiza.cube"), "w") as f:
            f.write(ROJIZA + "# cambiada\n")
        self.assertNotEqual(self.llamar("corregir", archivo="A.MP4", entrada_s=1, salida_s=3, color={"lut": "rojiza"})["ruta"], r["ruta"])
        os.unlink(os.path.join(self.d, "luts", "rojiza.cube"))
        os.unlink(os.path.join(os.environ["MONTADOR_BIBLIOTECA"], "luts", "rojiza.cube"))
        e = self.llamar("corregir", 422, archivo="A.MP4", entrada_s=1, salida_s=3, color={"lut": "rojiza"})
        self.assertIn("rojiza", e["errores"][0])
        self.assertIsInstance(self.llamar("linea")["segmentos"], list)                       # la línea se abre igual

    def test_automatico_respeta_lo_que_no_es_balance(self):
        self.proxies()
        edicion.color(self.d, [A], cambios={"vineta": 30, "grano": 10, "look": "cine", "saturacion": -40})
        edicion.color(self.d, [A], auto=True)
        c = self.trozos()[0]["color"]
        self.assertEqual((c["vineta"], c["grano"], c["look"], c.get("saturacion")), (30, 10, "cine", None))

    def test_la_foto_no_lleva_grano(self):
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg"], "final": "F1.jpg", "compases_por_foto": 2})
        edicion.foto_color(self.d, "fotos", ["F1.jpg"], cambios={"grano": 40, "parpadeo": 50, "vineta": 20})
        self.assertEqual(self.leer("estudio/fotos.json")["efectos"]["F1.jpg"], {"color": {"vineta": 20}})


class CopiasCorregidas(Base):
    def test_las_bandas_se_quedan_negras(self):
        """Un vertical va con bandas en su proxy: aclarar las sombras no las vuelve grises, ni la óptica las mueve."""
        e = dict(next(x for x in te.ENTRADAS if x["archivo"] == "A.MP4"), resolucion="1080x1920")
        os.makedirs(os.path.join(self.d, "proxies"), exist_ok=True)
        ff("-f", "lavfi", "-i", "testsrc2=s=242x432:r=25:d=6", "-vf", "pad=768:432:263:0:color=black", "-pix_fmt", "yuv420p", os.path.join(self.d, "proxies", "A.mp4"))
        r = corregidos.hacer(self.d, dict(e, proxy="proxies/A.mp4", duracion_s=6), {"entrada_s": 1, "salida_s": 3, "color": {"sombras": 100, "exposicion": 1}, "optica": {"estabilizar": 40, "lente": 50}})
        px = ff("-ss", "2", "-i", os.path.join(self.d, r["ruta"]), "-frames:v", "1", "-vf", "format=gray", "-f", "rawvideo", "-")
        self.assertEqual(len(px), 768 * 432)
        self.assertLess(max(px[y * 768 + x] for y in range(0, 432, 9) for x in (0, 100, 250, 520, 700)), 6)
        self.assertGreater(max(px[200 * 768 + x] for x in range(270, 500)), 100)

    def test_linea_y_corregir(self):
        self.proxies()
        self.assertNotIn("corregido", self.llamar("linea")["segmentos"][0]["tomas"][0])
        edicion.color(self.d, [A], cambios={"exposicion": 1})
        tm = next(t for t in self.llamar("linea")["segmentos"][0]["tomas"] if t["archivo"] == "A.MP4")
        self.assertEqual((tm["corregido"]["normal"], tm["corregido"]["ligera"]), (None, None))
        r = self.llamar("corregir", archivo="A.MP4", entrada_s=tm["entrada_s"], salida_s=tm["salida_s"], color=tm["color"])
        ruta = os.path.join(self.d, r["ruta"])
        self.assertLessEqual(r["desde_s"], tm["entrada_s"] - 1)
        self.assertGreaterEqual(r["desde_s"] + render.duracion(ruta), min(tm["salida_s"] + 1, 20) - 0.05)
        self.assertGreater(rgb(ruta)[0], 0x60 + 20)
        self.assertTrue(render.tiene_audio(ruta))
        tm = next(t for t in self.llamar("linea")["segmentos"][0]["tomas"] if t["archivo"] == "A.MP4")
        self.assertEqual((tm["corregido"]["normal"], tm["corregido"]["desde_s"]), (r["ruta"], r["desde_s"]))
        m = os.stat(ruta).st_mtime_ns
        self.llamar("corregir", archivo="A.MP4", entrada_s=tm["entrada_s"], salida_s=tm["salida_s"], color=tm["color"])
        self.assertEqual(os.stat(ruta).st_mtime_ns, m)                 # ya estaba: no se rehace
        # se sirve por HTTP con su carpeta de la página, y con Range
        r = self.pedir("GET", "/corregidos/" + os.path.basename(ruta), cabeceras={"Range": "bytes=0-99"})
        self.assertEqual((r[0].status, len(r[1])), (206, 100))

    def test_recortar_un_poco_reutiliza_la_copia(self):
        self.proxies()
        e = next(x for x in te.ENTRADAS if x["archivo"] == "A.MP4")
        p = lambda a, b, **k: corregidos.plan(self.d, e, dict(entrada_s=a, salida_s=b, **(k or {"color": {"contraste": 5}})))["rel"]
        self.assertEqual(p(10.2, 14.1), p(10.6, 14.6))
        self.assertNotEqual(p(10.2, 14.1), p(6.2, 14.1))
        self.assertNotEqual(p(10.2, 14.1), p(10.2, 14.1, color={"contraste": 6}))
        self.assertIsNone(corregidos.plan(self.d, e, {"entrada_s": 1, "salida_s": 3, "color": {"contraste": 0}}))

    def test_errores(self):
        self.proxies()
        base = dict(archivo="A.MP4", entrada_s=1, salida_s=3)
        self.llamar("corregir", 404, **dict(base, archivo="NO.MP4"), color={"contraste": 5})
        self.llamar("corregir", 400, **base)
        self.llamar("corregir", 400, **base, color={"contraste": 500})
        self.llamar("corregir", 400, archivo="A.MP4", color={"contraste": 5})
        self.llamar("fotograma", 400, archivo="A.MP4")
        self.llamar("fotograma", 404, archivo="../A.MP4", t_s=1)

    def test_fotograma_sin_corregir(self):
        self.proxies()
        r = self.llamar("fotograma", archivo="A.MP4", t_s=3.0)
        cab, datos = r["imagen"].split(",", 1)
        self.assertEqual(cab, "data:image/jpeg;base64")
        ruta = os.path.join(self.tmp.name, "f.jpg")
        with open(ruta, "wb") as f:
            f.write(base64.b64decode(datos))
        px = list(ff("-i", ruta, "-vf", "format=rgb24,crop=2:2", "-f", "rawvideo", "-")[:3])
        for x, y in zip(px, (0x60, 0x40, 0x30)):
            self.assertAlmostEqual(x, y, delta=4)

    def test_foto(self):
        orig = os.path.join(self.originales, "F1.jpg")
        ff("-f", "lavfi", "-i", "color=0x406080:s=1200x900", "-frames:v", "1", orig)
        te.escribir(os.path.join(self.d, "catalogo.json"), {"entradas": [dict(e, ruta=orig) if e["archivo"] == "F1.jpg" else e for e in te.ENTRADAS]})
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg"], "final": "F1.jpg", "compases_por_foto": 2})
        edicion.foto_color(self.d, "fotos", "F1.jpg", cambios={"saturacion": -100})
        f = lambda: self.llamar("linea")["segmentos"][1]["fotos"][0]
        self.assertIsNone(f()["corregida"])
        r = self.llamar("corregir", archivo="F1.jpg", color=f()["color"])
        self.assertEqual(f()["corregida"], r["ruta"])
        px = list(ff("-i", os.path.join(self.d, r["ruta"]), "-vf", "format=rgb24,crop=2:2", "-f", "rawvideo", "-")[:3])
        self.assertLess(max(px) - min(px), 6)
        self.assertTrue(self.llamar("fotograma", archivo="F1.jpg")["imagen"].startswith("data:image/jpeg"))

    def test_la_poda_borra_lo_mas_viejo(self):
        carpeta = os.path.join(self.d, corregidos.CARPETA)
        os.makedirs(carpeta)
        rutas = [os.path.join(carpeta, f"{k}.mp4") for k in range(4)]
        for k, r in enumerate(rutas):
            with open(r, "wb") as f:
                f.write(b"x" * 100)
            os.utime(r, (1000 + k, 1000 + k))
        tope, corregidos.TOPE_BYTES = corregidos.TOPE_BYTES, 250
        self.addCleanup(setattr, corregidos, "TOPE_BYTES", tope)
        corregidos._podar(carpeta, rutas[0])
        self.assertEqual(sorted(os.listdir(carpeta)), ["0.mp4", "3.mp4"])
        for n in ("0.mudo.mp4", "3.mudo.mp4"):                      # las mudas cuentan, y se van con la suya
            with open(os.path.join(carpeta, n), "wb") as f:
                f.write(b"x" * 80)
        corregidos._podar(carpeta, rutas[0])
        self.assertEqual(sorted(os.listdir(carpeta)), ["0.mp4", "0.mudo.mp4"])


class Parpadeo(Base):
    def luces(self, ruta, a, b):
        """La luz media de los fotogramas `a` a `b` de un vídeo."""
        x = ff("-i", ruta, "-vf", f"trim=start_frame={a}:end_frame={b},scale=2:2:flags=area,format=gray", "-f", "rawvideo", "-")
        return [sum(x[i:i + 4]) / 4 for i in range(0, len(x), 4)]

    def test_un_timelapse_que_parpadea(self):
        """La luz salta de un fotograma a otro; corregido, casi no, tampoco en los últimos antes del corte. Igual en la copia."""
        orig = os.path.join(self.d, "proxies", "A.mp4")
        os.makedirs(os.path.dirname(orig), exist_ok=True)
        ff("-f", "lavfi", "-i", "nullsrc=s=192x108:r=25:d=20", "-vf", "geq=lum='if(mod(N,2),95,130)':cb=128:cr=128,scale=768:432,format=yuv420p", "-c:v", "libx264",
           "-preset", "ultrafast", "-crf", "5", orig)
        salto = lambda xs: max(abs(x - y) for x, y in zip(xs, xs[1:]))
        t = {"archivo": "A.MP4", "ruta": orig, "entrada_s": 10, "salida_s": 12}
        ruta = os.path.join(self.d, "t.mp4")
        for c, bien in (({}, lambda x: x > 25), ({"parpadeo": 60}, lambda x: x < 5)):
            render._toma_intermedia(0, dict(t, color=c), 50, 960, 540, 540, ruta, "t")
            xs = self.luces(ruta, 0, 99)
            self.assertEqual(len(xs), 50)
            self.assertTrue(bien(salto(xs)), (c, salto(xs)))
        r = corregidos.hacer(self.d, self.a._del_catalogo("A.MP4"), dict(t, color={"parpadeo": 60}))
        f = round((10 - r["desde_s"]) * 25)
        self.assertLess(salto(self.luces(os.path.join(self.d, r["ruta"]), f, f + 50)), 5)


class Sonido(unittest.TestCase):
    def test_validar_y_limpiar(self):
        self.assertEqual(audio.limpio({"ruido": 0, "graves_hz": 90.0, "zumbido": 0}), {"graves_hz": 90})
        self.assertEqual(audio.filtros({"ruido": 0}), [])
        for p in audio.PRESETS.values():
            self.assertIsNone(audio.invalido(p["audio"]))
        for malo in ([], {"x": 1}, {"ruido": -1}, {"graves_hz": 20}, {"eq_medios": 13}, {"zumbido": True}):
            self.assertIsNotNone(audio.invalido(malo), malo)

    def nivel(self, frec, a):
        r = subprocess.run(["ffmpeg", "-hide_banner", "-f", "lavfi", "-i", f"sine=f={frec}:d=3:r=48000", "-af",
                            ",".join([*audio.filtros(a), "volumedetect"]), "-f", "null", "-"], capture_output=True, text=True).stderr
        return float(r.split("mean_volume:")[1].split()[0])

    def test_cada_filtro_actua_donde_dice(self):
        n = self.nivel
        self.assertLess(n(50, {"graves_hz": 200}), n(50, {}) - 15)
        self.assertAlmostEqual(n(1000, {"graves_hz": 200}), n(1000, {}), delta=1)
        self.assertLess(n(100, {"zumbido": 50}), n(100, {}) - 15)
        self.assertAlmostEqual(n(80, {"eq_graves": 6}), n(80, {}) + 6, delta=2)
        self.assertAlmostEqual(n(2200, {"eq_medios": -6}), n(2200, {}) - 6, delta=1)
        self.assertAlmostEqual(n(12000, {"eq_agudos": 6}), n(12000, {}) + 6, delta=2)

    def test_bajar_un_trozo(self):
        """Suena más bajo justo ahí, en segundos del vídeo, también a otra velocidad, y al medir la sonoridad no cuenta."""
        import array
        a = {"bajadas": [[11, 12, -60], [12.5, 13, -20]]}

        def nivel(filtros, t):
            x = array.array("h", ff("-f", "lavfi", "-i", "sine=f=1000:d=4:r=48000", "-af", ",".join(filtros), "-ac", "1", "-f", "s16le", "-"))
            y = x[int((t - 0.05) * 48000):int((t + 0.05) * 48000)]
            return max(map(abs, y))
        f, pleno = audio.filtros(a, 10), nivel(["anull"], 0.5)
        self.assertEqual([round(nivel(f, t) / pleno, 2) for t in (0.5, 0.9, 1.1, 1.9, 2.1, 2.75, 3.1)], [1, 1, 0, 0, 1, 0.1, 1])
        self.assertEqual([round(nivel(audio.filtros(a, 10, 2), t) / pleno, 2) for t in (0.4, 0.75, 1.1)], [1, 0, 1])
        self.assertNotIn("volume", ",".join(audio.filtros(a)))
        self.assertEqual(audio.limpio({"bajadas": [[1, 2, 0]]}), {})

    def test_ningun_filtro_descoloca_el_sonido(self):
        """La voz sigue en su sitio (labios) y dura lo mismo con todos los filtros a la vez."""
        todo = {"graves_hz": 90, "zumbido": 50, "ruido": 60, "eq_graves": 3, "eq_medios": 3, "eq_agudos": 3, "sibilancia": 40, "compresor": 60}
        fuente = "aevalsrc='0.5*sin(2*PI*1500*t)*between(t,1,1.5)':s=48000:d=3"
        import array

        def arranque(a):
            x = array.array("h", ff("-f", "lavfi", "-i", fuente, "-af", ",".join(audio.filtros(a) or ["anull"]), "-ac", "1", "-f", "s16le", "-"))
            pico = max(abs(v) for v in x)
            return next(i for i, v in enumerate(x) if abs(v) > pico / 2), len(x)
        (i0, n0), (i1, n1) = arranque({}), arranque(todo)
        self.assertLess(abs(i0 - i1) / 48, 6, "ms")
        self.assertEqual(n0, n1)


class Render(unittest.TestCase):
    def test_sin_correccion_la_orden_es_la_de_siempre(self):
        self.assertEqual(render._cadena_video(0, 1920, 1080, 50, 960, 540, correccion=None), render._cadena_video(0, 1920, 1080, 50, 960, 540))
        self.assertEqual(render.correccion_audio({}, 0), "")

    def test_vertical_se_corrige_antes_de_las_bandas(self):
        cad = render._cadena_video(0, 1080, 1920, 50, 960, 540, luz=True, correccion={"exposicion": 1})
        self.assertLess(cad.index("lut3d"), cad.index(",pad="))
        self.assertEqual(cad.count(render.LUZ), 1)
        self.assertLess(cad.index(render.LUZ), cad.index("lut3d"))

    def test_el_color_va_antes_del_zoom_y_los_fundidos(self):
        c = {"zoom": "acercar", "fundido_img_entrada_s": 0.4}
        cad = render._cadena_video(0, 1920, 1080, 50, 960, 540, efectos=render.efectos_imagen(c, 50), correccion={"contraste": 5})
        self.assertLess(cad.index("lut3d"), cad.index("perspective"))
        self.assertLess(cad.index("perspective"), cad.index("fade="))

    def test_foto_conserva_y_corrige_su_color(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            f, s = os.path.join(d, "f.png"), os.path.join(d, "s.mp4")
            ff("-f", "lavfi", "-i", "color=0x20c020:s=640x360,format=rgb24", "-frames:v", "1", f)

            def pasar(efectos):
                ff("-i", f, "-filter_complex", fotos.cadena_foto(0, 3, 320, 180, efectos=efectos) + ";[v0]" + render.ETIQUETAS_COLOR + "[o]",
                   "-map", "[o]", "-frames:v", "3", "-c:v", "libx264", "-crf", "5", s)
                return rgb(s, 0)
            for x, y in zip(pasar(None), (0x20, 0xc0, 0x20)):
                self.assertAlmostEqual(x, y, delta=5)              # matriz bt709: antes salía (17, 166, 25)
            r, g, b = pasar({"color": {"saturacion": -100}})
            self.assertLess(max(r, g, b) - min(r, g, b), 6)


TEMBLOR = "crop=640:360:40+12*sin(n*1.9):30+10*cos(n*2.3)"          # una cámara que tiembla unos 10 px


def temblor(ruta, recorte="null"):
    """Cuánto cambia de un fotograma a otro (media de |diferencia|): con la escena quieta, solo tiembla la cámara."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", ruta, "-vf", f"{recorte},format=gray,scale=320:-2,tblend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
                        "-f", "null", "-"], capture_output=True, text=True)
    v = [float(x.split("=")[1]) for x in r.stdout.splitlines() if "YAVG=" in x][5:-5]
    return sum(v) / len(v)


class Optica(unittest.TestCase):
    def test_ampliar_el_movimiento_medido(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "a.trf")
            cab = "VID.STAB 1\n#      accuracy = 15\nFrame 1 (List 0 [])\n"
            with open(f, "w") as x:
                x.write(cab + "Frame 2 (List 2 [(LM 0 -3 91 90 48 0.807899 5.018229),(LM 8 1 409 153 48 0.5 2.0)])\n")
            optica.ampliar(f, 1)
            optica.ampliar(f, 2)
            with open(f) as x:
                self.assertEqual(x.read(), cab + "Frame 2 (List 2 [(LM 0 -6 182 180 96 0.807899 5.018229),(LM 16 2 818 306 96 0.5 2.0)])\n")

    def test_ventana(self):
        self.assertEqual(optica.ventana(10.2, 14.1), optica.ventana(10.6, 14.6))
        self.assertEqual(optica.ventana(0.5, 3, 3.4), (0, 3.4))

    def test_estabiliza_y_la_previa_encuadra_como_el_montaje(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d, mock.patch.object(tempfile, "tempdir", d):
            orig, exp = os.path.join(d, "o.mp4"), os.path.join(d, "e.mp4")
            ff("-f", "lavfi", "-i", "mandelbrot=s=720x420:r=1:start_scale=0.4:end_scale=0.4", "-frames:v", "1", os.path.join(d, "f.png"))
            ff("-loop", "1", "-framerate", "25", "-i", os.path.join(d, "f.png"), "-t", "8", "-vf", TEMBLOR, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p", orig)
            toma = {"archivo": "o.mp4", "ruta": orig, "entrada_s": 3.3, "salida_s": 5.3, "optica": {"estabilizar": 80}}
            render._toma_intermedia(0, dict(toma, optica={}), 50, 960, 540, 540, exp, "p")
            antes = temblor(exp)
            render._toma_intermedia(0, toma, 50, 960, 540, 540, exp, "p")
            self.assertAlmostEqual(render.duracion(exp), 2.0, delta=0.01)
            self.assertLess(temblor(exp), antes * 0.35)
            os.makedirs(os.path.join(d, "proxies"))
            ff("-i", orig, "-vf", "scale=768:432", "-c:v", "libx264", "-crf", "20", os.path.join(d, "proxies", "o.mp4"))
            e = {"archivo": "o.mp4", "id": "o", "tipo": "video", "ruta": orig, "proxy": "proxies/o.mp4", "duracion_s": 8, "fps": 25, "resolucion": "640x360"}
            r = corregidos.hacer(d, e, toma)
            self.assertEqual([f for f in os.listdir(d) if f.startswith("mov_")], [])
            cuadro = lambda f, t: ff("-ss", f"{t:.3f}", "-i", f, "-frames:v", "1", "-vf", "scale=240:135:flags=area,format=gray", "-f", "rawvideo", "-")
            a, b = cuadro(exp, 1.0), cuadro(os.path.join(d, r["ruta"]), 3.3 - r["desde_s"] + 1.0)
            sin = cuadro(orig, 4.3)
            dif = lambda x, y: sum(abs(p - q) for p, q in zip(x, y)) / len(x)
            self.assertLess(dif(a, b), dif(a, sin) * 0.6)

    def test_la_lente_va_antes_de_recortar_y_sin_ella_nada_cambia(self):
        lente = optica.filtros_lente({"lente": 50})
        for w, h, detras in ((1440, 1080, ",crop="), (1080, 1920, ",pad=")):
            cad = render._cadena_video(0, w, h, 50, 960, 540, lente=lente, correccion={"vineta": 20})
            self.assertLess(cad.index("scale=960:540"), cad.index("lenscorrection"))
            self.assertLess(cad.index("lenscorrection"), cad.index(detras))
        cad = render._cadena_video(0, 1440, 1080, 50, 960, 540, correccion={"vineta": 20})
        self.assertLess(cad.index(",crop="), cad.index("vignette"))                      # la viñeta es del cuadro que se ve


class RenderDeVerdad(Base):
    def test_previa_y_montaje_iguales_con_un_4_3(self):
        """Gran angular, viñeta y curva por canal: el 4:3 de la GoPro sale en el montaje como se ve en la vista previa."""
        orig = os.path.join(self.originales, "A.MP4")
        ff("-f", "lavfi", "-i", "testsrc2=s=1280x960:r=25:d=6,gblur=sigma=6", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p", orig)
        ff("-i", orig, "-vf", "scale=576:432,pad=768:432:96:0", "-crf", "15", os.path.join(self.d, "proxies", "A.mp4"))
        e = dict(next(x for x in te.ENTRADAS if x["archivo"] == "A.MP4"), resolucion="1280x960", proxy="proxies/A.mp4", duracion_s=6)
        toma = {"archivo": "A.MP4", "ruta": orig, "entrada_s": 2.0, "salida_s": 3.0, "optica": {"lente": 100},
                "color": {"vineta": 80, "curvas": {"azul": [[0, 0.2], [1, 0.8]]}}}
        salida = os.path.join(self.tmp.name, "toma.mp4")
        render._toma_intermedia(0, toma, 25, 960, 540, 540, salida, "prueba")
        r = corregidos.hacer(self.d, e, toma)
        cuadro = lambda f, t, vf: ff("-ss", str(t), "-i", f, "-frames:v", "1", "-vf", vf + "scale=160:90:flags=area,format=gray", "-f", "rawvideo", "-")
        a, b = cuadro(salida, 0.4, ""), cuadro(os.path.join(self.d, r["ruta"]), 2.4 - r["desde_s"], "crop=576:324,")
        self.assertLess(sum(abs(x - y) for x, y in zip(a, b)) / len(a), 3)

    def test_previa_y_exportacion_dan_el_mismo_color(self):
        self.proxies()
        orig = os.path.join(self.originales, "A.MP4")
        video(orig, "604030", 20, "1280x720")
        c = {"exposicion": 0.6, "temperatura": -20, "look": "pelicula"}
        toma = {"archivo": "A.MP4", "ruta": orig, "entrada_s": 10.0, "salida_s": 12.0, "color": c}
        salida = os.path.join(self.tmp.name, "toma.mp4")
        render._toma_intermedia(0, toma, 50, 960, 540, 540, salida, "prueba")
        r = self.llamar("corregir", archivo="A.MP4", entrada_s=10, salida_s=12, color=c)
        for x, y in zip(rgb(salida), rgb(os.path.join(self.d, r["ruta"]))):
            self.assertAlmostEqual(x, y, delta=4)

    def test_huella_cambia_con_la_correccion(self):
        x = lambda **k: {"seg": {"id": "s1"}, "tramo": {"ruta": __file__, "pulsos": [0, 1]},
                         "edl": {"tipo": "clips", "tomas": [dict({"ruta": __file__, "entrada_s": 0}, **k)]}}
        h = montaje.huella(x(), 540)
        self.assertNotEqual(h, montaje.huella(x(color={"contraste": 5}), 540))
        self.assertNotEqual(h, montaje.huella(x(audio={"ruido": 5}), 540))
        self.assertNotEqual(h, montaje.huella(x(optica={"lente": 5}), 540))
        lut = os.path.join(self.tmp.name, "l.cube")
        con = x(color={"lut": "l", "lut_ruta": lut})
        for t in ("a", "bb"):
            with open(lut, "w") as f:
                f.write(t)
            h, antes = montaje.huella(con, 540), h
            self.assertNotEqual(h, antes)                          # cambiar el fichero de la LUT es otro montaje


class Cli(Base):
    def cli(self, *args, codigo=0):
        env = dict(os.environ, MONTADOR_PYTHON=sys.executable)
        r = subprocess.run([os.path.join(RAIZ, "bin", "montador"), *args, "--proyecto", self.d, "--json"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, codigo, r.stdout + r.stderr)
        return r

    def test_ordenes(self):
        self.cli("trozo", "color", A, B, "--exposicion", "0.4", "--rueda", "sombras", "0.1", "-0.2", "0", "--curva", "0,0 0.5,0.6 1,1", "--look", "cine", "--look-pct", "50")
        self.assertEqual(self.trozos()[1]["color"], {"exposicion": 0.4, "ruedas": {"sombras": [0.1, -0.2, 0]},
                                                     "curva": [[0, 0], [0.5, 0.6], [1, 1]], "look": "cine", "look_pct": 50})
        self.cli("trozo", "color", A, "--exposicion", "0", "--curva", "ninguna", "--look", "ninguno")
        self.assertEqual(self.trozos()[0]["color"], {"ruedas": {"sombras": [0.1, -0.2, 0]}})
        self.cli("trozo", "audio", B, "--graves-hz", "90", "--eq-graves", "-3")
        self.assertEqual(self.trozos()[1]["audio"], {"graves_hz": 90, "eq_graves": -3})
        self.cli("trozo", "audio", B, "--preset", "voz")
        r = json.loads(self.cli("linea").stdout)
        tm = next(t for t in r["segmentos"][0]["tomas"] if t["ref"] == B)
        self.assertEqual((tm["audio"], tm["color"]["look"]), (audio.PRESETS["voz"]["audio"], "cine"))
        self.cli("trozo", "color", B, "--quitar")
        self.cli("trozo", "optica", A, B, "--estabilizar", "40", "--lente", "10")
        self.cli("trozo", "optica", A, "--lente", "0")
        self.assertEqual([t["optica"] for t in self.trozos()[:2]], [{"estabilizar": 40}, {"estabilizar": 40, "lente": 10}])
        lut = os.path.join(self.tmp.name, "rojiza.cube")
        with open(lut, "w") as f:
            f.write(ROJIZA)
        self.assertEqual(json.loads(self.cli("lut", lut).stdout), {"luts": ["rojiza"], "nuevas": ["rojiza"]})
        self.assertEqual(json.loads(self.cli("lut").stdout), {"luts": ["rojiza"]})
        self.cli("trozo", "color", B, "--lut", "rojiza", "--lut-pct", "40", "--curva-canal", "azul", "0,0.1 1,1", "--vineta", "15")
        self.assertEqual(self.trozos()[1]["color"], {"lut": "rojiza", "lut_pct": 40, "curvas": {"azul": [[0, 0.1], [1, 1]]}, "vineta": 15})
        self.cli("trozo", "color", B, "--lut", "ninguna", "--curva-canal", "azul", "ninguna", "--vineta", "0")
        self.assertNotIn("color", self.trozos()[1])
        for malo in (("trozo", "optica", A), ("trozo", "optica", A, "--lente", "200"), ("lut", self.fichero("s1")), ("trozo", "color", A, "--lut", "no"), ("trozo", "color", A), ("trozo", "color", A, "--contraste", "300"), ("trozo", "color", A, "--curva", "0,0"),
                     ("trozo", "color", A, "--rueda", "grises", "0", "0", "0"), ("trozo", "audio", B)):
            self.cli(*malo, codigo=2)


if __name__ == "__main__":
    unittest.main()
