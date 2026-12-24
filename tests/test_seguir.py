"""Las zonas de color que van detrás de algo: que se encuentra por dónde va, y que la máscara va con ello en la copia y en el montaje."""
import os
import tempfile
import unittest

import numpy as np

from montador import color, corregidos, edicion, encuadre, render, seguir
from tests import test_correcciones as tc
from tests.test_color import NODE
from tests.test_zonas import js

W, H, FPS = 640, 360, 25


def sitio(t):
    """El centro del cuadro que se mueve, en px, en el segundo `t`."""
    return 120 + 60 * t, 180 + 70 * np.sin(t * 1.3)


def video(ruta, dur=6, para=None, sitio=sitio):
    """Un cuadro con dibujo que se mueve sobre un fondo con dibujo. Desde `para` ya no está."""
    azar = np.random.default_rng(3)
    suave = lambda h, w, k: np.kron(azar.integers(60, 190, (h // k + 1, w // k + 1)), np.ones((k, k)))[:h, :w]
    fondo, cosa, cuadros = suave(H, W, 20) * 0.5 + 40, suave(60, 60, 10), []
    for n in range(int(dur * FPS)):
        im = fondo.copy()
        if para is None or n / FPS < para:
            x, y = (int(round(v)) for v in sitio(n / FPS))
            im[y - 30:y + 30, x - 30:x + 30] = cosa
        cuadros.append(im.clip(0, 255).astype(np.uint8).tobytes())
    import subprocess
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-vf", "format=yuv420p",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", ruta], input=b"".join(cuadros), check=True)


ZONA = {"forma": "rectangulo", "ancho": 9.4, "alto": 16.7, "borde": 10, "exposicion": 2}


class Cuentas(unittest.TestCase):
    def test_datos(self):
        bueno = {**ZONA, "sigue": [[1.0, 0, 0], [2.5, 10.5, -3]]}
        self.assertIsNone(color.invalido({"zonas": [bueno]}))
        self.assertEqual(color.limpio({"zonas": [bueno]})["zonas"][0]["sigue"], bueno["sigue"])
        for s in ([], "x", [[1, 2]], [[2, 0, 0], [1, 0, 0]], [[1, 0, 200]], [[1, 0, float("nan")]], [[i, 0, 0] for i in range(color.MAX_SIGUE + 1)]):
            self.assertIsNotNone(color.invalido({"zonas": [{**ZONA, "sigue": s}]}), s)

    def test_simplificar_y_recorrido(self):
        xs = [(t, 2 * t if t < 5 else 10, 0) for t in range(11)]
        self.assertEqual(color.simplificar(xs, 0.1), [xs[0], xs[5], xs[10]])
        c = {"zonas": [{**ZONA, "sigue": [[2, 0, 0], [4, 20, 10]]}, ZONA], "contraste": 5}
        r = color.con_recorrido(c, lambda n: 1 + n / 25, 101)
        self.assertEqual([[round(v, 3) for v in p] for p in r["zonas"][0]["mueve"]], [[0, 0, 0], [25, 0, 0], [75, 20, 10], [100, 20, 10]])
        self.assertNotIn("sigue", r["zonas"][0])
        self.assertEqual((r["zonas"][1], r["contraste"]), (ZONA, 5))
        self.assertIs(color.con_recorrido({"zonas": [ZONA]}, None, 5)["zonas"][0], ZONA)

    @unittest.skipUnless(NODE, "sin node")
    def test_la_pagina_la_pone_en_el_mismo_sitio(self):
        with open(os.path.join(os.path.dirname(color.__file__), "estudio_web", "zonas.js"), encoding="utf-8") as f:
            codigo = f.read()
        codigo = codigo[codigo.index("function zonMovida"):codigo.index("/** La zona donde está")]
        s = [[1.0, 0, 0], [2.5, 10.5, -3], [4, -20, 8]]
        ts = [0, 1, 1.7, 2.5, 3.1, 4, 9]
        for t, x in zip(ts, js(f"{codigo}; D.ts.map(t => zonMovida({{ sigue: D.s }}, t))", {"ts": ts, "s": s})):
            for a, b in zip(color.movida(s, t), x):
                self.assertAlmostEqual(a, b, places=9)


class Seguir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.orig = os.path.join(self.d, "o.mp4")
        os.makedirs(os.path.join(self.d, "proxies"))
        self.e = {"archivo": "o.mp4", "id": "o", "tipo": "video", "ruta": self.orig, "proxy": "proxies/o.mp4", "duracion_s": 6, "fps": 25, "resolucion": "640x360"}

    def hacer(self, **k):
        video(self.orig, **k)
        tc.ff("-i", self.orig, "-vf", "scale=768:432", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", os.path.join(self.d, "proxies", "o.mp4"))

    def zona(self, t):
        x, y = sitio(t)
        return {**ZONA, "x": round(x / W * 100, 1), "y": round(y / H * 100, 1)}

    def test_lo_encuentra(self):
        self.hacer()
        z, toma = self.zona(3), {"archivo": "o.mp4", "entrada_s": 1.0, "salida_s": 5.0}
        r = seguir.ruta(self.d, self.e, toma, z, 3)
        self.assertEqual(r["perdido"], [None, None])
        for t in np.arange(1, 5.01, 0.25):
            x, y = sitio(t)
            dx, dy = color.movida(r["sigue"], t)
            self.assertAlmostEqual(z["x"] + dx, x / W * 100, delta=1.0, msg=t)
            self.assertAlmostEqual(z["y"] + dy, y / H * 100, delta=1.6, msg=t)
        self.assertEqual([round(v, 1) + 0 for v in color.movida(r["sigue"], 3)], [0, 0])
        self.assertLess(len(r["sigue"]), 60)

    def test_se_pierde_y_no_hay_nada(self):
        self.hacer(para=4)
        toma = {"archivo": "o.mp4", "entrada_s": 1.0, "salida_s": 5.5}
        r = seguir.ruta(self.d, self.e, toma, self.zona(3), 3)
        self.assertIsNone(r["perdido"][0])
        self.assertAlmostEqual(r["perdido"][1], 4, delta=0.2)
        tc.ff("-f", "lavfi", "-i", "color=gray:s=768x432:d=6:r=25", "-c:v", "libx264", os.path.join(self.d, "proxies", "o.mp4"))
        with self.assertRaisesRegex(ValueError, "liso"):
            seguir.ruta(self.d, self.e, toma, self.zona(3), 3)

    def test_la_mascara_va_con_ello(self):
        """En la copia y en el montaje, con velocidad, rampas y encuadre: lo aclarado es siempre el cuadro y nada más."""
        self.hacer()
        z = self.zona(3)
        sigue = [[round(t, 2), (sitio(t)[0] - sitio(3)[0]) / W * 100, (sitio(t)[1] - sitio(3)[1]) / H * 100] for t in np.arange(0, 6, 0.1)]
        for v, r in ((1, None), (2, None), (1, {"forma": "atras"}), (1, {"forma": "congela", "en": 25, "cantidad": 40}), (0.5, {"forma": "frena", "cantidad": 90})):
            dur = 2.0
            base = {"archivo": "o.mp4", "ruta": self.orig, "entrada_s": 1.2, "salida_s": 1.2 + dur * v, **({"velocidad": v} if v != 1 else {}), **({"rampa": r} if r else {})}
            con = {**base, "color": {"zonas": [{**z, "sigue": sigue}]}}
            sin = {**base, "color": {"zonas": [{"forma": "circulo", "x": -20, "y": -20, "ancho": 2, "alto": 2, "exposicion": 0.1}]}}
            rutas = []
            for k, t in (("a", con), ("b", sin)):
                m = os.path.join(self.d, k + ".mp4")
                render._toma_intermedia(0, t, 50, 960, 540, 540, m, "p")
                c = corregidos.hacer(self.d, self.e, t)
                rutas.append((m, 0, os.path.join(self.d, c["ruta"]), (1.2 - c["desde_s"]) / v))
            for t in (0.0, 0.6, 1.2, 1.9):
                x, y = sitio(1.2 + _recorrido(r, t / dur) * dur * v)
                for i, que in ((0, "montaje"), (2, "copia")):
                    a, b = (self.gris(f[i], t + f[i + 1]) for f in rutas)
                    dif = a - b > 25
                    self.assertGreater(dif.sum(), 1200, (que, v, r, t))
                    ys, xs = np.nonzero(dif)
                    self.assertAlmostEqual(xs.mean(), x, delta=6 + 3 * v, msg=(que, v, r, t))
                    self.assertAlmostEqual(ys.mean(), y, delta=6 + 3 * v, msg=(que, v, r, t))
                    self.assertLess(dif.sum(), 4600, (que, v, r, t))

    def gris(self, ruta, t):
        return np.frombuffer(tc.ff("-ss", f"{t:.3f}", "-i", ruta, "-frames:v", "1", "-vf", f"scale={W}:{H},format=gray", "-f", "rawvideo", "-"), np.uint8).reshape(H, W).astype(int)

    def test_en_4k_la_mascara_se_calcula_a_la_mitad(self):
        z = {**ZONA, "x": 30, "y": 40, "mueve": [(0, 0, 0), (10, 40, 20)]}
        ims = []
        for alto in (360, 2160):
            vf = "format=gbrp10le," + color._zona(z, (1.0, 1.0), "gbrp10le", alto) + ",format=gray"
            ims.append(np.frombuffer(tc.ff("-f", "lavfi", "-i", f"color=0x404040:s={W}x{H}:r=25:d=0.6", "-vf", vf, "-frames:v", "12", "-f", "rawvideo", "-"), np.uint8).reshape(12, H, W).astype(int))
        for n, x, y in ((0, 30, 40), (5, 50, 50), (11, 70, 60)):
            for im in ims:
                ys, xs = np.nonzero(im[n] > 100)
                self.assertAlmostEqual(xs.mean(), x / 100 * W, delta=3)
                self.assertAlmostEqual(ys.mean(), y / 100 * H, delta=3)


def _recorrido(r, u):
    from montador import velocidad
    return velocidad.recorrido(r, u)


class Camara(tc.Base):
    """El encuadre que va detrás de algo: lo seguido se queda en el centro, en lo que se exporta y en la copia."""

    def preparar(self):
        for c in ("proxies", "orig"):
            os.makedirs(os.path.join(self.d, c), exist_ok=True)
        # despacio, y sin acercarse a los bordes: el encuadre suaviza y se para donde acaba la imagen
        self.sitio = lambda t: (220 + 25 * t, 180 + 12 * np.sin(t))
        chico = os.path.join(self.d, "chico.mp4")
        video(chico, 8, sitio=self.sitio)
        tc.ff("-i", chico, "-vf", "scale=768:432", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", os.path.join(self.d, "proxies", "A.mp4"))
        return self.a._del_catalogo("A.MP4")

    def test_lo_sigue_despacio(self):
        e, t = self.preparar(), {"archivo": "A.MP4", "entrada_s": 1, "salida_s": 7}
        x, y = self.sitio(4)
        r = seguir.camara(self.d, e, t, {"forma": "rectangulo", "x": x / 6.4, "y": y / 3.6, "ancho": 10, "alto": 18}, 4)
        self.assertEqual(r["perdido"], [None, None])
        self.assertIsNone(encuadre.invalido({"sigue": r["sigue"]}))
        self.assertLess(len(r["sigue"]), 60)
        for s in (1.05, 2, 3, 4, 5, 6, 6.95):
            a, b = color.movida(r["sigue"], s)
            self.assertAlmostEqual(a, self.sitio(s)[0] / 6.4, delta=0.8)
            self.assertAlmostEqual(b, self.sitio(s)[1] / 3.6, delta=1.6)

    def test_en_el_montaje(self):
        """Con el recorrido conocido, un punto que se mueve por la imagen se queda quieto en el centro del cuadro: horizontal y vertical."""
        ruta, W0, H0 = os.path.join(self.d, "punto.mp4"), 1280, 720
        import subprocess
        px, py = "260+(n-1)*12", "420-(n-1)*4"               # `overlay` cuenta desde 1
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=gray:s={W0}x{H0}:r=25:d=3", "-f", "lavfi", "-i", "color=c=white:s=40x40:r=25:d=3", "-filter_complex",
                        f"[0][1]overlay=x='{px}':y='{py}':eval=frame,format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", ruta], check=True)
        en = lambda n: ((280 + n * 12) / W0 * 100, (440 - n * 4) / H0 * 100)
        s0 = 0.4
        sigue = [[0, *en(0)], [2.8, *en(70)]]
        for (W, H), escala, tope in (((960, 540), 200, 0.004), ((540, 960), 100, 0.006), ((540, 540), 200, 0.006)):
            for mas in ({}, {"velocidad": 2, "salida_s": 2.4}, {"rampa": {"forma": "acelera", "cantidad": 60}}, {"encuadre": {"giro": 6}}):
                toma = {"archivo": "A.MP4", "ruta": ruta, "entrada_s": s0, "salida_s": 1.4, **mas}
                toma["encuadre"] = {**(mas.get("encuadre") or {}), "escala": escala, "sigue": sigue}
                salida = os.path.join(self.d, "s.mp4")
                render._toma_intermedia(0, toma, 25, W, H, 540, salida, "prueba")
                r = subprocess.run(["ffmpeg", "-v", "error", "-i", salida, "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True)
                ims = np.frombuffer(r.stdout, np.uint8).reshape(-1, H, W)
                self.assertEqual(len(ims), 25)
                for n in (3, 12, 22):
                    ys, xs = np.nonzero(ims[n] > 200)
                    self.assertGreater(len(xs), 100, (W, H, mas, n))
                    self.assertAlmostEqual((xs.mean() + 0.5) / W, 0.5, delta=tope * 3 if "rampa" in mas or "velocidad" in mas else tope, msg=(W, H, mas, n))
                    if escala > 100:             # sin ampliar no sobra imagen por arriba
                        self.assertAlmostEqual((ys.mean() + 0.5) / H, 0.5, delta=tope * 3, msg=(W, H, mas, n))

    def test_se_para_en_el_borde(self):
        e = {"escala": 150, "sigue": [[0, 0, 0], [10, 100, 100]]}
        for u, esperado in ((0, -1 / 6), (10, 1 / 6)):
            c = encuadre.centro_de(16 / 9, *color.movida(e["sigue"], u))
            s, x, y = encuadre.vista(e, 1.0, 1.0, centro=c)
            self.assertAlmostEqual(x, esperado); self.assertAlmostEqual(y, esperado)
        q = encuadre.final(e, 10)
        self.assertEqual(q, {"escala": 150, "x": 100, "y": 100})
        self.assertEqual(encuadre.final(e, 5), {"escala": 150})

    def test_no_pierde_detalle_al_cruzar_la_imagen(self):
        """El recorrido entero no se mete en el cuadro: se recorta después de moverla."""
        e = encuadre.con_recorrido({"escala": 100, "sigue": [[0, 20, 50], [4, 80, 50]]}, lambda n: n / 25, 100)
        n = encuadre.en_formato(e, 16 / 9, 9 / 16)
        (pw, ph), _ = encuadre.tamano(n, 16 / 9, 1080, 1920, 3840)
        fs = encuadre.filtros(n, 16 / 9, pw, ph, 1080, 1920)
        self.assertTrue(fs[-2].startswith("perspective"), fs)
        self.assertTrue(fs[-1].startswith("crop=1080:1920:"), fs)
        self.assertLess(max(map(len, fs)), 60000)
        self.assertTrue(all(int(v) % 2 == 0 for v in fs[-1].split(":")[2:]))

    def test_guardar(self):
        from unittest import mock
        A, B, q = tc.A, tc.B, [[10.0, 30, 40], [14.0, 60, 50]]
        with mock.patch.object(seguir, "camara", return_value={"sigue": q, "perdido": [None, 13.0]}) as m:
            r = edicion.seguir_encuadre(self.d, A, 30, 40)
            self.assertEqual((m.call_args[0][3]["x"], m.call_args[0][3]["alto"]), (30, 20))
            self.assertTrue(any("13 s" in x for x in r["avisos"]))
            self.assertEqual(self.trozos()[0]["encuadre"], {"escala": 140, "sigue": q})
            edicion.seguir_encuadre(self.d, A, 30, 40, escala=180)
            self.assertEqual(self.trozos()[0]["encuadre"]["escala"], 180)
            for args in ((A, 130, 4), (A, 30, 40, 20, 500)):
                with self.assertRaises(edicion.ErrorEdicion):
                    edicion.seguir_encuadre(self.d, *args)
        with self.assertRaises(edicion.ErrorEdicion):
            edicion.encuadre(self.d, [A, B], {"sigue": q})
        edicion.dividir(self.d, A, 12.0)
        self.assertEqual([t["encuadre"]["sigue"] for t in self.trozos() if t["archivo"] == "A.MP4"], [q, q])
        edicion.encuadre(self.d, [A], {"x": 20})                      # colocarlo a mano deja de seguir
        self.assertEqual(self.trozos()[0]["encuadre"], {"escala": 180, "x": 20})
        for malo in ([], [[1, 2]], [[2, 0, 0], [1, 0, 0]], [[1, 0, 300]], "x", [[i, 0, 0] for i in range(encuadre.MAX_SIGUE + 1)]):
            if malo:
                self.assertIsNotNone(encuadre.invalido({"sigue": malo}), malo)


class Editar(tc.Base):
    def test_seguir_zona(self):
        from unittest import mock
        from montador.edicion import ErrorEdicion
        A = tc.A
        with self.assertRaisesRegex(ErrorEdicion, "zona"):
            edicion.seguir_zona(self.d, A)
        edicion.color(self.d, [A], {"zonas": [ZONA, {"forma": "degradado", "exposicion": -1}]})
        with mock.patch.object(seguir, "ruta", return_value={"sigue": [[10, 0, 0], [12, 5, 5]], "perdido": [None, 12.0]}) as m:
            r = edicion.seguir_zona(self.d, A, 1, 11)
            self.assertEqual(m.call_args[0][4], 11)
            for args in ((A, 2), (A, 3), (A, 1, 500)):
                with self.assertRaises(ErrorEdicion):
                    edicion.seguir_zona(self.d, *args)
        self.assertTrue(any("12 s" in x for x in r["avisos"]))
        self.assertEqual(self.trozos()[0]["color"]["zonas"][0]["sigue"], [[10, 0, 0], [12, 5, 5]])
        edicion.seguir_zona(self.d, A, quieta=True)
        self.assertNotIn("sigue", self.trozos()[0]["color"]["zonas"][0])


if __name__ == "__main__":
    unittest.main()
