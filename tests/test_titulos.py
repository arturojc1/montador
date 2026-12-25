"""Los textos sobre la imagen (título de un clip o de una foto, subtítulos de las voces) y el volumen de la final."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_correcciones as tc  # noqa: E402
import test_elecciones as tel  # noqa: E402
from montador import edicion, elecciones, fotos, montaje, proyecto, render, subtitulos, titulos  # noqa: E402
from montador.edicion import ErrorEdicion  # noqa: E402

A, B = tc.A, tc.B
W, H = 1280, 720


def imagen(ruta, t=0.0, tam=(W, H)):
    r = tc.ff("-ss", f"{t:.3f}", "-i", ruta, "-frames:v", "1", "-vf", f"scale={tam[0]}:{tam[1]}:in_color_matrix=bt709:in_range=tv,format=rgb24", "-f", "rawvideo", "-")
    return np.frombuffer(r, np.uint8).reshape(tam[1], tam[0], 3).astype(int)


def letras(img, fondo, umbral=60):
    """(x0, y0, x1, y1) de lo que no es fondo, o None."""
    ys, xs = np.where(np.abs(img - fondo).max(axis=2) > umbral)
    return (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())) if len(xs) else None


class Modelo(unittest.TestCase):
    def test_validar(self):
        self.assertIsNone(titulos.invalido({"texto": "Hola"}))
        self.assertIsNone(titulos.invalido({"texto": "Hola\nadiós", "estilo": "cine", "posicion": "arriba", "tam": 80, "color": "#ffcc00", "desde_s": 1, "dura_s": 2}))
        for t in (None, {}, {"texto": " \n"}, {"texto": "x" * 201}, {"texto": "a\nb\nc\nd\ne"}, {"texto": "a", "estilo": "raro"}, {"texto": "a", "posicion": 5},
                  {"texto": "a", "tam": 300}, {"texto": "a", "tam": True}, {"texto": "a", "color": "rojo"}, {"texto": "a", "color": "#ffffff\n"},
                  {"texto": "a", "desde_s": -1}, {"texto": "a", "dura_s": 0.1}, {"texto": "a", "fuente": "x"}, {"texto": "a", "movimiento": "gira"}, {"texto": 3}):
            self.assertTrue(titulos.invalido(t), t)

    def test_limpio_quita_lo_de_siempre(self):
        self.assertEqual(titulos.limpio({"texto": "  Hola \n\n que  tal ", "estilo": "grande", "posicion": "centro", "tam": 100, "color": "#FFFFFF", "desde_s": 0}),
                         {"texto": "Hola\nque tal"})
        self.assertEqual(titulos.limpio({"texto": "a", "estilo": "rotulo", "posicion": "centro"}), {"texto": "a", "estilo": "rotulo", "posicion": "centro"})
        self.assertEqual(titulos.limpio({"texto": "a", "movimiento": "fundido"}), {"texto": "a"})
        self.assertEqual(titulos.limpio({"texto": "a", "movimiento": "sube"}), {"texto": "a", "movimiento": "sube"})
        self.assertEqual(titulos.limpio({"texto": ""}), {})

    def test_ventana_siempre_dentro_del_clip(self):
        self.assertEqual(titulos.ventana({}, 4), (0, 4))
        self.assertEqual(titulos.ventana({"desde_s": 1, "dura_s": 2}, 4), (1, 3))
        self.assertEqual(titulos.ventana({"desde_s": 9, "dura_s": 2}, 4), (3.5, 4))
        self.assertEqual(titulos.ventana({"desde_s": 1}, 0.3), (0.0, 0.3))

    def test_el_texto_no_es_una_orden(self):
        a = titulos.ass({"texto": "{\\b1}x\\Ny"}, 2.0)
        self.assertIn("\\{\\\u2060b1\\}x\\\u2060Ny", a.splitlines()[-1])


class Dibujo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.orig = os.path.join(self.d, "o.mp4")
        tc.video(self.orig, "404858", dur=6, tam="1280x720")

    def toma(self, seg=3.0, **campos):
        salida = os.path.join(self.d, "e.mp4")
        render._toma_intermedia(0, {"archivo": "o.mp4", "ruta": self.orig, "entrada_s": 1.0, "salida_s": 1.0 + seg, **campos}, round(seg * 25), W, H, 1080, salida, "p")
        return salida

    def test_la_previa_es_el_montaje(self):
        fondo = imagen(self.toma(1.0))
        for t in ({"texto": "Picos de Europa\nOctubre"}, {"texto": "Día 1: ñandú\nLa Farfada", "estilo": "rotulo"},
                  {"texto": "el mar", "estilo": "cine", "posicion": "arriba-derecha", "tam": 150, "color": "#ffcc00"}, {"texto": "Hola", "estilo": "sencillo"}):
            real = imagen(self.toma(3.0, titulo=t), 1.5)
            png = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-f", "rawvideo", "-pix_fmt", "rgba", "-"], input=titulos.png(t), capture_output=True).stdout
            p = np.frombuffer(png, np.uint8).reshape(H, W, 4).astype(float)
            previa = fondo * (1 - p[..., 3:] / 255) + p[..., :3] * p[..., 3:] / 255
            self.assertGreater(p[..., 3].max(), 200, t)
            self.assertLess(np.abs(real - previa).mean(), 1.2, t)
            self.assertLess(np.abs(real[p[..., 3] > 0] - previa[p[..., 3] > 0]).mean(), 8, t)
            x, y = letras(real, fondo), letras(previa, fondo)
            self.assertTrue(all(abs(a - b) <= 3 for a, b in zip(x, y)), (t, x, y))
        self.assertTrue(base64.b64decode(titulos.png_datos({"texto": "x"}).split(",")[1]).startswith(b"\x89PNG"))

    def test_sale_a_su_hora_y_en_su_sitio(self):
        fondo = imagen(self.toma(1.0))
        r = self.toma(4.0, titulo={"texto": "Hola", "desde_s": 1, "dura_s": 2})
        self.assertIsNone(letras(imagen(r, 0.8), fondo))
        self.assertIsNotNone(letras(imagen(r, 2.0), fondo))
        self.assertIsNone(letras(imagen(r, 3.1), fondo))
        for pos, comprobar in (("arriba-izquierda", lambda c: c[2] < W / 2 and c[3] < H / 2), ("abajo-derecha", lambda c: c[0] > W / 2 and c[1] > H / 2),
                               ("centro", lambda c: abs((c[0] + c[2]) - W) < 12 and abs((c[1] + c[3]) - H) < H * 0.08)):
            c = letras(imagen(self.toma(2.0, titulo={"texto": "Hola", "tam": 60, "posicion": pos}), 1.0), fondo)
            self.assertTrue(comprobar(c), (pos, c))

    def test_el_zoom_no_lo_amplia_y_el_fundido_lo_apaga(self):
        fondo = imagen(self.toma(1.0))
        t = {"texto": "Hola"}
        quieto = letras(imagen(self.toma(3.0, titulo=t), 2.2), fondo)
        zoom = letras(imagen(self.toma(3.0, titulo=t, zoom="acercar", zoom_pct=20), 2.2), fondo)
        self.assertTrue(all(abs(a - b) <= 2 for a, b in zip(quieto, zoom)), (quieto, zoom))
        self.assertLess(imagen(self.toma(2.0, titulo=t, fundido_img_salida_s=1.0), 1.96).max(), 20)

    def test_parado_queda_donde_siempre(self):
        """El que se ha movido acaba en el mismo sitio, con cualquier letra y en cualquier parte."""
        fondo = imagen(self.toma(1.0))
        for t in ({"texto": "Picos de Europa\nOctubre"}, {"texto": "Día 1\nLa Farfada", "estilo": "rotulo"}, {"texto": "Hola", "estilo": "rotulo", "posicion": "arriba-derecha"},
                  {"texto": "el mar", "estilo": "cine", "posicion": "derecha"}, {"texto": "Hola", "estilo": "sencillo"}, {"texto": "Hola", "posicion": "arriba-izquierda"}):
            quieto = letras(imagen(self.toma(2.0, titulo=t), 1.2), fondo)
            sube = letras(imagen(self.toma(2.0, titulo={**t, "movimiento": "sube"}), 1.2), fondo)
            self.assertTrue(all(abs(a - b) <= 1 for a, b in zip(quieto, sube)), (t, quieto, sube))

    def test_se_mueve_como_dice_la_cuenta(self):
        fondo = imagen(self.toma(1.0))
        base = {"texto": "Hola", "posicion": "izquierda", "desde_s": 0.5}
        x0, y0, x1, y1 = letras(imagen(self.toma(3.0, titulo=base), 1.6), fondo, 40)
        for m in ("sube", "lado", "crece"):
            t = {**base, "movimiento": m}
            r, vistos = self.toma(3.0, titulo=t), []
            for s in (0.8, 0.96, 1.2, 2.4):
                c = letras(imagen(r, s - 0.01), fondo, 40)          # el primer fotograma desde ahí: el de `s`
                dx, dy, e = titulos.movido(t, 0.5, 3.0, s)
                ax, ay = 110 / 1.5, H / 2                       # el punto por el que está sujeto
                esperado = [ax + (x0 - ax) * e + dx * W, ay + (y0 - ay) * e + dy * H, ax + (x1 - ax) * e + dx * W, ay + (y1 - ay) * e + dy * H]
                with self.subTest(m=m, s=s):
                    self.assertTrue(all(abs(a - b) <= 2.5 for a, b in zip(c, esperado)), (c, esperado))
                vistos.append(tuple(c))
            self.assertGreater(len(set(vistos)), 1, m)
        self.assertIsNone(letras(imagen(self.toma(3.0, titulo={**base, "movimiento": "sube"}), 0.4), fondo))

    def test_de_golpe(self):
        fondo = imagen(self.toma(1.0))
        r = self.toma(3.0, titulo={"texto": "Hola", "movimiento": "corte", "desde_s": 1, "dura_s": 1})
        self.assertIsNone(letras(imagen(r, 0.95), fondo))
        lleno = imagen(r, 1.5)
        for s in (0.99, 1.95):
            self.assertLess(np.abs(imagen(r, s) - lleno).mean(), 0.5, s)
        self.assertIsNone(letras(imagen(r, 1.99), fondo))

    def test_al_crecer_las_lineas_no_se_parten_por_otro_sitio(self):
        fondo = imagen(self.toma(1.0))
        t = {"texto": "Una subida larga hasta el refugio de arriba del todo", "tam": 84, "movimiento": "crece"}
        r = self.toma(3.0, titulo=t)
        altos = [letras(imagen(r, s), fondo) for s in (0.5, 1.2, 1.9, 2.5)]
        self.assertLess(max(c[3] - c[1] for c in altos), min(c[3] - c[1] for c in altos) * 1.08, altos)

    def test_en_una_foto(self):
        foto = os.path.join(self.d, "f.jpg")
        tc.ff("-f", "lavfi", "-i", "color=0x404858:s=1600x1200", "-frames:v", "1", foto)
        salidas = []
        for t in (None, {"texto": "Hola", "estilo": "rotulo"}):
            guion = os.path.join(self.d, "f.ass")
            cad = fotos.cadena_foto(0, 50, W, H, textos=titulos.filtro_toma({"titulo": t} if t else {}, 50, 25, guion))
            r = os.path.join(self.d, "f.mp4")
            tc.ff("-i", foto, "-filter_complex", cad, "-map", "[v0]", "-c:v", "libx264", "-crf", "4", r)
            salidas.append(imagen(r, 1.0))
        c = letras(salidas[1], salidas[0], 25)
        self.assertTrue(c and c[2] < W / 2 and c[1] > H / 2, c)

    def test_subtitulos_sobre_la_imagen(self):
        fondo = imagen(self.toma(1.0))
        r = self.toma(3.0, subtitulos=[(0.5, 1.5, "¿Algo que decir? Eh a ver,\nno me grabes así")])
        self.assertIsNone(letras(imagen(r, 0.3), fondo))
        x0, y0, x1, y1 = letras(imagen(r, 1.0), fondo)
        self.assertTrue(y0 > H * 0.7 and y1 < H * 0.97 and abs(x0 + x1 - W) < 12, (x0, y0, x1, y1))
        self.assertIsNone(letras(imagen(r, 1.7), fondo))


class Subtitulos(unittest.TestCase):
    def test_partir(self):
        self.assertEqual(subtitulos.partir(1, 2, "Hola."), [(1, 2, "Hola.")])
        self.assertEqual(subtitulos.partir(1, 2, "  "), [])
        texto = "La verdad es que grabo mucho contigo, pero soy muy pesado con esto. Y luego, cuando llegamos arriba, nos sentamos a comer mirando el valle entero."
        r = subtitulos.partir(10, 20, texto)
        self.assertEqual(" ".join(x[2].replace("\n", " ") for x in r), texto)
        self.assertEqual((r[0][0], r[-1][1]), (10, 20))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(r, r[1:])))
        for _, _, x in r:
            self.assertLessEqual(len(x.split("\n")), 2)
            self.assertTrue(all(len(l) <= 44 for l in x.split("\n")), x)
        self.assertTrue(r[0][2].endswith("esto."))                            # corta donde acaba la oración
        self.assertEqual(len(subtitulos.partir(0, 1, texto)), 1)              # dicho en un segundo: no da para más de uno

    def test_de_una_toma_a_su_velocidad_y_recortada(self):
        t = {"entrada_s": 10.0, "salida_s": 14.0, "t_segmento_s": 30.0, "velocidad": 2, "voz_frases": [[9.0, 12.0, "uno dos", "a"], [13.0, 20.0, "tres", "b"]]}
        self.assertEqual(subtitulos.de_toma(t), [(0.0, 1.0, "uno dos"), (1.5, 2.0, "tres")])
        self.assertEqual(subtitulos.de_edl({"tomas": [t]}), [(30.0, 31.0, "uno dos"), (31.5, 32.0, "tres")])

    def test_del_montaje_y_de_un_tramo(self):
        edl = {"tomas": [{"entrada_s": 0.0, "salida_s": 8.0, "t_segmento_s": 2.0, "voz_frases": [[1.0, 3.0, "uno", "a"], [5.0, 7.0, "dos", "b"]]}]}
        lista = [{"tipo": "tarjeta", "en_f": 0, "frames": 75}, {"tipo": "segmento", "id": "s", "en_f": 75, "frames": 250, "tramo": {"inicio_s": 0}}]
        self.assertEqual(subtitulos.del_montaje(lista, {"s": edl}, 25), [(6.0, 8.0, "uno"), (10.0, 12.0, "dos")])
        corte = montaje._recortar_lista(lista, 175, 100)                       # de 7 a 11 s
        self.assertEqual(subtitulos.del_montaje(corte, {"s": edl}, 25), [(0.0, 1.0, "uno"), (3.0, 4.0, "dos")])

    def test_srt(self):
        self.assertEqual(subtitulos.srt([(1.0, 2.5, "Hola\nque tal"), (3661.0004, 3662, "x")]),
                         "1\n00:00:01,000 --> 00:00:02,500\nHola\nque tal\n\n2\n01:01:01,000 --> 01:01:02,000\nx\n\n")

    def test_componer_da_las_frases(self):
        voces = [{"id": "f1", "archivo": "A.MP4", "inicio_s": 1.0, "fin_s": 2.0, "texto": "hola"}, {"id": "f2", "archivo": "A.MP4", "inicio_s": 11.0, "fin_s": 12.0, "texto": "adiós"}]
        r = elecciones.componer([tel.trozo("A.MP4", 0.0, 4.0, voz=True), tel.trozo("A.MP4", 10.0, 14.0, ancla="apertura"), tel.trozo("B.MP4", 0.0, 4.0)], tel.tramo(None), tel.CAT, voces)
        self.assertEqual([t.get("voz_frases") for t in r["tomas"]], [[[11.0, 12.0, "adiós", "f2"]], None, [[1.0, 2.0, "hola", "f1"]]])


class Edicion(tc.Base):
    def test_titulo_de_un_clip(self):
        r = edicion.titulo(self.d, [A], cambios={"texto": "Hola", "estilo": "rotulo"})
        self.assertEqual(r["cambios"][0]["campos"]["titulo"]["despues"], {"texto": "Hola", "estilo": "rotulo"})
        edicion.titulo(self.d, [A], cambios={"estilo": None, "tam": 80})
        self.assertEqual(self.trozos()[0]["titulo"], {"texto": "Hola", "tam": 80})
        tomas = edicion.comprobar(self.d, "s1")["tomas"]
        self.assertEqual(next(t for t in tomas if t["ref"] == A)["titulo"], {"texto": "Hola", "tam": 80})
        self.assertEqual(self.llamar("linea")["segmentos"][0]["tomas"][0].get("titulo") or self.llamar("linea")["segmentos"][0]["tomas"][1].get("titulo"), {"texto": "Hola", "tam": 80})
        edicion.dividir(self.d, A, 14.0)
        self.assertEqual([("titulo" in t) for t in self.trozos() if t["archivo"] == "A.MP4"], [True, False])      # se queda en la primera mitad
        edicion.deshacer(self.d)
        edicion.titulo(self.d, [A], quitar=True)
        self.assertNotIn("titulo", self.trozos()[0])
        edicion.deshacer(self.d)
        edicion.titulo(self.d, [A], cambios={"texto": ""})
        self.assertNotIn("titulo", self.trozos()[0])
        for kw in ({}, {"cambios": {}}, {"cambios": {"tam": 80}}, {"cambios": {"texto": "a", "estilo": "x"}}, {"cambios": {"texto": "a"}, "quitar": True}):
            with self.assertRaises(ErrorEdicion, msg=str(kw)):
                edicion.titulo(self.d, [A], **kw)

    def test_titulo_de_una_foto(self):
        tc.te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg", "compases_por_foto": 2})
        edicion.foto_zoom(self.d, "fotos", ["F1.jpg"], "acercar")
        self.llamar("editar", accion="foto_titulo", refs=["fotos/F1.jpg"], cambios={"texto": "Fin"})
        self.assertEqual(self.leer("estudio/fotos.json")["efectos"]["F1.jpg"], {"zoom": "acercar", "titulo": {"texto": "Fin"}})
        self.llamar("editar", accion="foto_titulo", refs=["fotos/F1.jpg"], quitar=True)
        self.assertEqual(self.leer("estudio/fotos.json")["efectos"]["F1.jpg"], {"zoom": "acercar"})

    def test_frase_y_subtitulos(self):
        tc.te.escribir(os.path.join(self.d, "frases.json"), {"frases": [{"id": "B@6", "entrada": "B", "archivo": "B.MP4", "inicio_s": 6.0, "fin_s": 8.0, "texto": "ola"}]})
        edicion.frase(self.d, "B@6", " Hola,  mundo ")
        f = self.leer("frases.json")["frases"][0]
        self.assertEqual((f["texto"], f["texto_autor"], f["texto_auto"]), ("Hola, mundo", "Hola, mundo", "ola"))
        tm = next(t for t in self.llamar("linea")["segmentos"][0]["tomas"] if t["archivo"] == "B.MP4")
        self.assertEqual(tm["rotulos"][0][2], "Hola, mundo")
        edicion.frase(self.d, "B@6", "")
        self.assertEqual(self.leer("frases.json")["frases"][0]["texto"], "ola")
        edicion.deshacer(self.d)
        self.assertEqual(self.leer("frases.json")["frases"][0]["texto"], "Hola, mundo")
        for x in (("no", "a"), ("B@6", None)):
            with self.assertRaises(ErrorEdicion):
                edicion.frase(self.d, *x)
        self.assertFalse(self.llamar("linea")["subtitulos"])
        self.llamar("editar", accion="subtitulos", on=True, refs=[])
        self.assertTrue(self.llamar("linea")["subtitulos"])
        edicion.deshacer(self.d)
        self.assertNotIn("subtitulos", proyecto.cargar(self.d))
        self.llamar("editar", 400, accion="subtitulos", on="x", refs=[])

    def test_imagen_del_titulo(self):
        self.assertTrue(self.llamar("titulo", titulo={"texto": "Hola"})["imagen"].startswith("data:image/png;base64,"))
        self.llamar("titulo", 400, titulo={"texto": ""})

    def test_ordenes(self):
        env = dict(os.environ, MONTADOR_PYTHON=sys.executable)

        def cli(*args, codigo=0):
            r = subprocess.run([os.path.join(tc.RAIZ, "bin", "montador"), *args, "--proyecto", self.d, "--json"], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, codigo, r.stdout + r.stderr)
            return r
        cli("trozo", "titulo", A, "--texto", "Día 1\\nLa Farfada", "--estilo", "rotulo", "--desde", "1", "--color", "ffcc00")
        self.assertEqual(self.trozos()[0]["titulo"], {"texto": "Día 1\nLa Farfada", "estilo": "rotulo", "color": "#ffcc00", "desde_s": 1.0})
        cli("trozo", "titulo", A, "--quitar")
        cli("trozo", "titulo", A, codigo=2)
        cli("linea", "--subtitulos", "on")
        self.assertTrue(json.loads(cli("linea").stdout)["subtitulos"])


class Volumen(unittest.TestCase):
    def test_medir_y_ajustar(self):
        with tempfile.TemporaryDirectory() as d:
            r = os.path.join(d, "v.mp4")
            tc.ff("-f", "lavfi", "-i", "color=black:s=320x180:r=25:d=12", "-f", "lavfi", "-i", "anoisesrc=a=0.05:c=pink:r=48000:d=12:seed=1", "-shortest",
                  "-c:v", "libx264", "-c:a", "aac", "-ac", "2", r)
            m = render.medir_sonido(r)
            self.assertTrue(-50 < m["lufs"] < -20 and m["pico_db"] < -5 and m["lra"] is not None, m)
            self.assertEqual(render.pico_real_db(r), m["pico_db"])
            video = tc.ff("-i", r, "-map", "0:v", "-c", "copy", "-f", "md5", "-")
            for objetivo in (-14.0, -23.0):
                n = montaje._ajustar_volumen(r, objetivo, render.medir_sonido(r), 300, None)
                self.assertAlmostEqual(n["lufs"], objetivo, delta=0.6)
                self.assertLessEqual(n["pico_db"], -1.0)
                self.assertEqual(render.medir_sonido(r)["lufs"], n["lufs"])
                self.assertAlmostEqual(render.duracion(r), 12, delta=0.05)
            self.assertEqual(tc.ff("-i", r, "-map", "0:v", "-c", "copy", "-f", "md5", "-"), video)       # el vídeo no se toca
            self.assertEqual(os.listdir(d), ["v.mp4"])

    def test_un_pico_de_mas_se_baja_sin_tocar_el_video(self):
        with tempfile.TemporaryDirectory() as d:
            r = os.path.join(d, "v.mp4")
            tc.ff("-f", "lavfi", "-i", "color=black:s=320x180:r=25:d=4", "-f", "lavfi", "-i", "sine=440:r=48000:d=4", "-shortest", "-af", "volume='if(between(t,1,1.02),11,2)':eval=frame",
                  "-c:v", "libx264", "-c:a", "aac", "-b:a", "192k", "-ac", "2", r)
            m, video = render.medir_sonido(r), tc.ff("-i", r, "-map", "0:v", "-c", "copy", "-f", "md5", "-")
            self.assertGreater(m["pico_db"], -1.0)
            n = montaje._bajar_pico(r, m, 100)
            self.assertLessEqual(n["pico_db"], -1.0)
            self.assertEqual((n, render.medir_sonido(r)["pico_db"]), (render.medir_sonido(r), n["pico_db"]))
            self.assertAlmostEqual(n["lufs"], m["lufs"], delta=1)
            self.assertEqual(tc.ff("-i", r, "-map", "0:v", "-c", "copy", "-f", "md5", "-"), video)
            self.assertEqual(montaje._bajar_pico(r, n, 100), n)                                          # si no pasa, no se toca
            self.assertEqual(os.listdir(d), ["v.mp4"])

    def test_silencio(self):
        with tempfile.TemporaryDirectory() as d:
            r = os.path.join(d, "v.mp4")
            tc.ff("-f", "lavfi", "-i", "color=black:s=320x180:r=25:d=3", "-f", "lavfi", "-i", "anullsrc=r=48000:d=3", "-shortest", "-c:a", "aac", r)
            m = render.medir_sonido(r)
            self.assertIsNone(m["lufs"])
            self.assertEqual(montaje._ajustar_volumen(r, -14.0, m, 75, None), m)
            self.assertEqual(montaje.texto_volumen(m), "en silencio")
        self.assertEqual(montaje.texto_volumen({"lufs": -14.06, "pico_db": -1.31}), "−14,1 LUFS, pico −1,3 dB")


if __name__ == "__main__":
    unittest.main()
