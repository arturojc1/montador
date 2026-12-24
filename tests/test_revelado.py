"""Revelado de vídeo logarítmico y HDR: las curvas de cada fabricante, la LUT, el catálogo y que la copia y el montaje salen iguales."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import numpy as np

from montador import catalogo, color, montaje, render, revelado

FF = shutil.which("ffmpeg")
# el valor grabado del gris medio (0,18) según la documentación de cada curva
GRIS = {"slog3": 0.410557184750733, "slog3g": 0.410557184750733, "slog2": 0.339532524633774, "vlog": 0.423311448760136,
        "clog3": 0.34338937037393549, "clog2": 0.39825469256149191, "dlog": 0.3987645561893306, "nlog": 0.36366777011713869,
        "flog": 0.45931845866162124, "flog2": 0.39100724189123004, "applelog": 0.48827245852686763, "logc3": 0.391006832034084,
        "gplog2": 0.542}


def video(ruta, valores, tv=True, hlg=False, w=320, h=180, s=1):
    """Un vídeo de 10 bits, liso, con los códigos de 10 bits (Y, Cb, Cr) dados."""
    y, u, v = valores
    prim, trc, matriz = ("bt2020", "arib-std-b67", "bt2020nc") if hlg else ("bt709",) * 3
    rango = "tv" if tv else "pc"                 # puesto en los fotogramas: si no, ffmpeg los convierte al codificar
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=black:s={w}x{h}:r=25:d={s},format=yuv420p10le,"
                    f"geq=lum={y}:cb={u}:cr={v},setparams=range={rango}:color_primaries={prim}:color_trc={trc}:colorspace={matriz}", "-c:v", "libx265", "-x265-params", "log-level=none:lossless=1", "-pix_fmt", "yuv420p10le",
                    "-color_range", rango, "-colorspace", matriz, "-color_primaries", prim, "-color_trc", trc, ruta], check=True, stdin=subprocess.DEVNULL)


def nivel(ruta):
    """La luminancia media del centro del vídeo, de 0 a 1."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", ruta, "-frames:v", "1", "-vf", "crop=32:32,format=gray", "-f", "rawvideo", "-"],
                       capture_output=True, stdin=subprocess.DEVNULL)
    return np.frombuffer(r.stdout, np.uint8).mean() / 255          # `gray` sale en rango completo


class Curvas(unittest.TestCase):
    def test_el_gris_medio_de_cada_fabricante(self):
        for p, y in GRIS.items():
            with self.subTest(p):
                self.assertAlmostEqual(float(revelado.PERFILES[p][1](np.array(y))), 0.18, delta=0.0006)

    def test_crecen_y_acaban_en_blanco_sin_quemarse_antes(self):
        x = np.linspace(0, 1, 400)
        for p in revelado.PERFILES:
            with self.subTest(p):
                y = revelado.revelar(np.stack([x] * 3, -1), {"perfil": p})[:, 1]
                self.assertTrue((np.diff(y) >= -1e-9).all())
                self.assertAlmostEqual(y[-1], 1, places=3)
                self.assertLess(y[380], 1)                         # queda detalle hasta arriba

    def test_el_gris_sigue_gris_y_queda_donde_en_un_video_normal(self):
        for p, v in GRIS.items():
            with self.subTest(p):
                r, g, b = revelado.revelar([v] * 3, {"perfil": p})
                self.assertAlmostEqual(r, g, places=3)
                self.assertAlmostEqual(b, g, places=3)
                self.assertAlmostEqual(g, 0.409, delta=0.003)

    def test_la_matriz_es_la_que_publica_gopro(self):
        np.testing.assert_allclose(revelado.matriz("2020"), [[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]], atol=2e-4)

    def test_bajar_la_exposicion_recupera_las_altas_luces(self):
        a, b = (revelado.revelar([[v] * 3 for v in (0.80, 0.84)], {"perfil": "slog3", "ev": ev})[:, 1] for ev in (0, -3))
        self.assertGreater(b[1] - b[0], 1.5 * (a[1] - a[0]))

    def test_un_color_que_no_cabe_no_da_negativos_ni_cambia_el_brillo(self):
        rgb = revelado.revelar([0.05, 0.75, 0.05], {"perfil": "hlg"})
        self.assertGreaterEqual(rgb.min(), 0)
        self.assertGreater(rgb[1], rgb[0])


class Datos(unittest.TestCase):
    def test_validar_y_limpiar(self):
        for r in ({"perfil": "slog3"}, {"perfil": "slog3", "ev": -1.5}, {"perfil": "lut:Mi cámara"}, {"perfil": "ninguno"}):
            self.assertIsNone(revelado.invalido(r))
        for r in ({}, {"perfil": "otro"}, {"perfil": "slog3", "ev": 9}, {"perfil": "slog3", "ev": True}, {"perfil": "slog3", "x": 1},
                  {"perfil": "lut:../x"}, {"perfil": "lut:Mi cámara", "ev": 1}, []):
            self.assertIsNotNone(revelado.invalido(r), r)
        self.assertEqual(revelado.limpio({"perfil": "ninguno", "ev": 1}), {})
        self.assertEqual(revelado.limpio({"perfil": "slog3", "ev": 0}), {"perfil": "slog3"})

    def test_detectar(self):
        self.assertEqual(revelado.detectar("arib-std-b67"), "hlg")
        self.assertEqual(revelado.detectar("smpte2084"), "pq")
        with tempfile.TemporaryDirectory() as d:
            def con(texto):
                ruta = os.path.join(d, "a.mp4")
                with open(ruta, "wb") as f:
                    f.write(b"\0" * 400000 + texto + b"\0" * 5000)
                return revelado.detectar("bt709", ruta)
            self.assertEqual(con(b'<Item name="CaptureGammaEquation" value="s-log3-cine"/>'), "slog3")
            self.assertEqual(con(b'<Item name="CaptureGammaEquation" value="s-log3"/><Item name="CaptureColorPrimaries" value="s-gamut3-cine"/>'), "slog3")
            self.assertEqual(con(b'<Item name="CaptureGammaEquation" value="s-log3"/>'), "slog3g")
            self.assertIsNone(con(b'<Item name="CaptureGammaEquation" value="rec709"/>'))
            self.assertIsNone(con(b""))
        self.assertIsNone(revelado.detectar(None, "/no/existe"))


@unittest.skipUnless(FF, "sin ffmpeg")
class Videos(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.join(t.name, "Viaje '26")          # un apóstrofo en la ruta, como en los proyectos de verdad
        os.makedirs(self.d)
        self.v = os.path.join(self.d, "a.mp4")

    def entrada(self, **k):
        return {"id": "a", "archivo": "a.mp4", "ruta": self.v, "tipo": "video", "duracion_s": 1, "audio": False, "problemas": [], "resolucion": "320x180", **k}

    def test_el_codigo_del_gris_llega_a_su_sitio_en_los_dos_rangos(self):
        # S-Log3 graba el gris en el código 420 de 1023 aunque el vídeo sea de rango limitado; GP-Log2, en el 554 de rango completo
        for perfil, codigo, tv in (("slog3", 420, True), ("vlog", 433, True), ("gplog2", 554, False), ("applelog", 64 + 0.48827 * 876, True)):
            with self.subTest(perfil):
                video(self.v, (round(codigo), 512, 512), tv)
                e = self.entrada(revelado={"perfil": perfil})
                catalogo.proxies(self.d, [e])
                self.assertAlmostEqual(nivel(os.path.join(self.d, e["proxy"])), 0.409, delta=0.012)

    def test_la_copia_y_el_montaje_salen_iguales(self):
        # un color, para que también cuente la matriz
        video(self.v, (520, 440, 600), hlg=True)
        for rev in ({"perfil": "hlg"}, {"perfil": "hlg", "ev": 1}):
            e = self.entrada(revelado=rev)
            catalogo.proxies(self.d, [e])
            c = {"archivo": "a.mp4", "ruta": self.v, "entrada_s": 0, "salida_s": 0.4, "revelado": revelado.con_lut(self.d, rev)}
            sal = os.path.join(self.d, "toma.mp4")
            render._toma_intermedia(0, c, 10, 960, 540, 540, sal, "x")
            def rgb(r):
                p = subprocess.run(["ffmpeg", "-v", "error", "-i", r, "-frames:v", "1", "-vf", "crop=32:32,scale=in_color_matrix=bt709:in_range=tv,format=rgb24",
                                    "-f", "rawvideo", "-"], capture_output=True, stdin=subprocess.DEVNULL).stdout
                return np.frombuffer(p, np.uint8).reshape(-1, 3).mean(0)
            a, b = rgb(os.path.join(self.d, e["proxy"])), rgb(sal)
            np.testing.assert_allclose(a, b, atol=2.5)
            self.assertGreater(a[0], a[2] + 20)

    def test_cambiar_el_revelado_hace_otra_copia_y_quita_la_vieja(self):
        video(self.v, (420, 512, 512))
        e = self.entrada()
        catalogo.proxies(self.d, [e])
        self.assertEqual(e["proxy"], "proxies/a.mp4")
        e["revelado"] = {"perfil": "slog3"}
        catalogo.proxies(self.d, [e])
        nuevo = e["proxy"]
        self.assertRegex(nuevo, r"^proxies/a\.[0-9a-f]{8}\.mp4$")
        self.assertEqual(os.listdir(os.path.join(self.d, "proxies")), [os.path.basename(nuevo)])
        e["revelado"] = {"perfil": "ninguno"}
        catalogo.proxies(self.d, [e])
        self.assertEqual(os.listdir(os.path.join(self.d, "proxies")), ["a.mp4"])

    def test_una_lut_de_camara_del_proyecto(self):
        video(self.v, (420, 512, 512))
        cubo = "TITLE \"x\"\nLUT_3D_SIZE 2\n" + "".join(f"{1 - r} {1 - g} {1 - b}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1))
        nombre = color.anadir_lut(self.d, "Mi 'cámara'", cubo)
        e = self.entrada(revelado={"perfil": f"lut:{nombre}"})
        catalogo.proxies(self.d, [e])
        self.assertAlmostEqual(nivel(os.path.join(self.d, e["proxy"])), 1 - (420 - 64) / 876, delta=0.012)
        for _ in range(2):                                  # la del proyecto y la de la biblioteca
            os.unlink(color.ruta_lut(self.d, nombre))
        catalogo.proxies(self.d, [e])
        self.assertIsNone(e["proxy"])
        self.assertIn("no se pudo revelar", e["problemas"][-1])

    def test_catalogar_reconoce_el_hdr_y_respeta_lo_elegido(self):
        video(self.v, (420, 512, 512), hlg=True)
        video(os.path.join(self.d, "b.mp4"), (420, 512, 512))
        p = {"carpetas": [self.d]}
        a, b = catalogo.escanear(p)
        self.assertEqual(a["revelado"], {"perfil": "hlg"})
        self.assertNotIn("revelado", b)
        self.assertIn(catalogo.DIEZ_BITS, b["problemas"])
        viejo = dict(a, revelado={"perfil": "ninguno"})
        self.assertEqual(catalogo.fusionar([viejo], [a, b])[0]["revelado"], {"perfil": "ninguno"})
        sin = {k: v for k, v in a.items() if k != "revelado"}               # un proyecto de antes: se revela al volver a catalogar
        self.assertEqual(catalogo.fusionar([sin], [a, b])[0]["revelado"], {"perfil": "hlg"})

    def test_un_fotograma_de_prueba(self):
        video(self.v, (420, 512, 512))
        self.assertTrue(revelado.fotograma(self.v, 0.2, {"perfil": "slog3"}).startswith("data:image/jpeg;base64,"))


if __name__ == "__main__":
    unittest.main()
