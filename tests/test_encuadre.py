"""Encuadre: ampliar, mover, girar, rellenar y pasar de un encuadre a otro (encuadre.py). Las imágenes de prueba llevan una marca en un sitio
conocido y se mira dónde acaba."""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np  # noqa: E402

import test_correcciones as tc  # noqa: E402
from montador import corregidos, edicion, encadenado, encuadre, fotos, render  # noqa: E402


def marca(ruta, w, h, x, y, dur=1.0, lado=0.04, fondo="gray"):
    """Un vídeo gris de w×h con un cuadrado blanco centrado en (x, y), en partes de la imagen."""
    a = round(h * lado / 2) * 2
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={fondo}:s={w}x{h}:r=25:d={dur}", "-vf",
                    f"drawbox=x={round(x * w - a / 2)}:y={round(y * h - a / 2)}:w={a}:h={a}:color=white:t=fill,format=yuv420p",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", ruta], check=True)


def cuadros(ruta, W, H):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", ruta, "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, H, W)


def centro(im, umbral=200):
    ys, xs = np.nonzero(im > umbral)
    return (xs.mean() + 0.5) / im.shape[1], (ys.mean() + 0.5) / im.shape[0], len(xs)


class Cuentas(unittest.TestCase):
    def test_validar_y_limpiar(self):
        self.assertEqual(encuadre.limpio({"escala": 100, "x": 0, "giro": 0.001, "fondo": "negro"}), {})
        self.assertEqual(encuadre.limpio({"escala": 150.0, "hasta": {"escala": 150}}), {"escala": 150})
        self.assertEqual(encuadre.limpio({"escala": 150, "hasta": {}}), {"escala": 150, "hasta": {}})
        for malo in ([], {"zoom": 1}, {"escala": 99}, {"escala": 401}, {"x": "1"}, {"giro": 16}, {"fondo": "rosa"}, {"hasta": 3}, {"hasta": {"giro": 1}},
                     {"hasta": {"escala": 50}}, {"y": True}):
            self.assertTrue(encuadre.invalido(malo), malo)

    def test_fundir(self):
        self.assertEqual(encuadre.fundir({"escala": 150, "x": 20}, {"x": None, "y": 5}), {"escala": 150, "y": 5})
        # el final sale de como empieza, y después solo cambia lo que se da
        e = encuadre.fundir({"escala": 150, "x": 20}, {"hasta": {"x": -20}})
        self.assertEqual(e, {"escala": 150, "x": 20, "hasta": {"escala": 150, "x": -20}})
        self.assertEqual(encuadre.fundir(e, {"hasta": {"escala": 200}})["hasta"], {"escala": 200, "x": -20})
        self.assertNotIn("hasta", encuadre.fundir(e, {"hasta": None}))
        with self.assertRaises(ValueError):
            encuadre.fundir({}, {"escala": 500})

    def test_nunca_asoma_un_borde(self):
        for aspecto in (16 / 9, 4 / 3, 3 / 2, 21 / 9):
            an, al = encuadre.imagen(aspecto)
            for e in ({"giro": 9}, {"giro": -15, "escala": 130, "x": 100, "y": -100}, {"escala": 100, "y": 100, "hasta": {"escala": 300, "x": -100}}):
                g = math.radians(e.get("giro", 0))
                for n in range(11):
                    s, cx, cy = encuadre.vista(e, an, al, n / 10)
                    for sx in (-0.5, 0.5):
                        for sy in (-0.5, 0.5):
                            x = cx + (sx * 16 / 9 * math.cos(g) + sy * math.sin(g)) / (16 / 9) / s
                            y = cy + (-sx * 16 / 9 * math.sin(g) + sy * math.cos(g)) / s
                            self.assertLessEqual(abs(x), an / 2 + 1e-9, (aspecto, e, n))
                            self.assertLessEqual(abs(y), al / 2 + 1e-9, (aspecto, e, n))

    def test_llenar(self):
        an, al = encuadre.imagen(9 / 16)
        self.assertAlmostEqual(encuadre.vista({"fondo": "llenar"}, an, al)[0], (16 / 9) ** 2)
        self.assertEqual(encuadre.vista({}, an, al), (1.0, 0.0, 0.0))
        self.assertEqual(encuadre.imagen(4 / 3, foto=True), (0.75, 1.0))              # una foto va entera; un vídeo 4:3 se recorta
        self.assertEqual(encuadre.imagen(4 / 3), (1.0, 4 / 3))
        self.assertEqual(encuadre.imagen(16 / 9, cuadro=9 / 16), ((16 / 9) ** 2, 1.0))          # al exportar en vertical llena el cuadro


class Render(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.mkdtemp(prefix="montador-encuadre-")
        cls.r = {}
        for n, (w, h, x, y) in {"ancho": (1920, 1080, 0.75, 0.25), "cuatro": (1440, 1080, 0.5, 0.1), "vertical": (608, 1080, 0.5, 0.5)}.items():
            cls.r[n] = os.path.join(cls.t, n + ".mp4")
            marca(cls.r[n], w, h, x, y)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.t, ignore_errors=True)

    def toma(self, video, e, W=960, H=540, **c):
        destino = os.path.join(self.t, "salida.mp4")
        render._toma_intermedia(0, {"archivo": video, "ruta": self.r[video], "entrada_s": 0.0, "salida_s": 0.8, **({"encuadre": e} if e else {}), **c}, 20, W, H, 540, destino, "prueba")
        x = cuadros(destino, W, H)
        self.assertEqual(len(x), 20)
        return x

    def esperado(self, video, e, u, x, y, aspecto, W=960, H=540):
        """Dónde cae en el cuadro el punto (x, y) de la imagen, según `vista`."""
        e = encuadre.en_formato(e, aspecto, W / H)
        an, al = encuadre.imagen(aspecto, cuadro=W / H)
        s, cx, cy = encuadre.vista(e, *encuadre.imagen_tras_fondo(e, an, al), u, W / H)
        g, dx, dy = math.radians(e.get("giro", 0)), ((x - 0.5) * an - cx) * s * W / H, ((y - 0.5) * al - cy) * s
        return 0.5 + (dx * math.cos(g) - dy * math.sin(g)) * H / W, 0.5 + dx * math.sin(g) + dy * math.cos(g)

    def comprueba(self, video, e, x, y, aspecto, W=960, H=540, **c):
        im = self.toma(video, e, W, H, **c)
        for n in (0, 9, 19):
            ex, ey = self.esperado(video, e, n / 20, x, y, aspecto, W, H)
            cx, cy, _ = centro(im[n])
            self.assertAlmostEqual(cx, ex, delta=2 / W + 1e-3, msg=(e, n))
            self.assertAlmostEqual(cy, ey, delta=2 / H + 1e-3, msg=(e, n))
        return im

    def test_ampliar_y_mover(self):
        im = self.comprueba("ancho", {"escala": 200, "x": 60, "y": -80}, 0.75, 0.25, 16 / 9)
        _, _, n = centro(im[0])
        self.assertAlmostEqual(math.sqrt(n), 540 * 0.04 * 2, delta=2.5)

    def test_girar_como_las_agujas_del_reloj(self):
        im = self.comprueba("ancho", {"giro": 10}, 0.75, 0.25, 16 / 9)
        x, y, _ = centro(im[0])
        self.assertGreater(y, 0.25)                      # lo de arriba a la derecha baja
        self.assertGreater(im[0].min(), 90)              # sin esquinas negras

    def test_moverse_entre_dos_encuadres(self):
        im = self.comprueba("ancho", {"escala": 120, "x": -50, "hasta": {"escala": 180, "x": 90, "y": -90}}, 0.75, 0.25, 16 / 9)
        self.assertFalse(np.array_equal(im[5], im[6]))
        self.comprueba("ancho", {"escala": 125, "giro": -6, "hasta": {"escala": 110, "y": -40}}, 0.75, 0.25, 16 / 9)

    def test_un_cuatro_tercios_se_puede_subir_y_bajar(self):
        im = self.toma("cuatro", {"y": -100})
        self.assertAlmostEqual(centro(im[0])[1], 0.1 * 4 / 3, delta=0.01)
        self.comprueba("cuatro", {"y": -60}, 0.5, 0.1, 4 / 3)

    def test_vertical_con_fondo_y_lleno(self):
        negro = self.toma("vertical", None)
        self.assertLess(negro[0][270, 60], 20)
        self.assertGreater(negro[0][270, 400], 100)
        dif = self.comprueba("vertical", {"fondo": "difuminado"}, 0.5, 0.5, 608 / 1080)
        self.assertGreater(dif[0][60, 60], 55)
        self.assertLess(dif[0][60, 60], 95)                 # el fondo, más oscuro que la imagen
        self.assertAlmostEqual(int(dif[0][60, 480]), int(negro[0][60, 480]), delta=3)
        lleno = self.comprueba("vertical", {"fondo": "llenar"}, 0.5, 0.5, 608 / 1080)
        self.assertGreater(lleno[0].min(), 100)
        self.comprueba("vertical", {"fondo": "difuminado", "escala": 140, "x": 30}, 0.5, 0.5, 608 / 1080)

    def test_en_un_cuadro_vertical(self):
        self.comprueba("ancho", {"vertical": 90}, 0.75, 0.25, 16 / 9, 540, 960)
        self.comprueba("ancho", {"escala": 200, "x": 90, "y": -90, "giro": 5, "hasta": {"escala": 230, "x": 80, "y": -70}}, 0.75, 0.25, 16 / 9, 540, 960)
        im = self.toma("ancho", None, 540, 960)
        self.assertGreater(im[0].min(), 100)

    def test_con_lo_demas(self):
        """La estabilización, la velocidad, el zoom, un recuadro y un encadenado siguen funcionando con encuadre."""
        e = {"escala": 150, "x": 50, "y": -50}
        self.toma("ancho", e, optica={"estabilizar": 50, "lente": 20}, color={"contraste": 20, "vineta": 30, "nitidez": 20, "zonas": [{"forma": "circulo", "x": 50, "y": 50, "ancho": 40, "alto": 40, "exposicion": 1}]})
        im = self.toma("ancho", e, zoom="acercar", zoom_pct=20)
        x, y = self.esperado("ancho", e, 0, 0.75, 0.25, 16 / 9)
        k = 1 + 0.2 * 19 / 20
        cx, cy, _ = centro(im[19])
        self.assertAlmostEqual(cx, 0.5 + (x - 0.5) * k, delta=0.005)
        self.assertAlmostEqual(cy, 0.5 + (y - 0.5) * k, delta=0.005)
        rec = {"archivo": "vertical", "ruta": self.r["vertical"], "duracion_s": 1.0, "posicion": "abajo-derecha", "borde": False}
        sin, con = self.toma("ancho", None, recuadro=rec), self.toma("ancho", e, recuadro=rec)
        self.assertLess(np.abs(sin[0][400:, 800:].astype(int) - con[0][400:, 800:]).mean(), 3)          # el recuadro no se amplía ni se mueve


def carta(ruta, w, h, desfase=0.0, dur=20, banda=None):
    """Una imagen en la que cada sitio tiene su gris y su raya (se reconoce si se descoloca). `banda`: (ancho, alto) del proxy, con ella dentro."""
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    lum = f"lum='60+110*X/W+40*sin(9*Y/H+{desfase})':cb=128:cr=128"
    pad = f",pad={banda[0]}:{banda[1]}:(ow-iw)/2:(oh-ih)/2:color=black" if banda else ""
    tc.ff("-f", "lavfi", "-i", f"color=gray:s={w}x{h}:d=1:r=1", "-f", "lavfi", "-i", f"sine=f=440:d={dur}:r=48000", "-vf",
          f"format=yuv420p,geq={lum}{pad},loop=loop=-1:size=1,setpts=N/25/TB,fps=25,trim=duration={dur}", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "4", "-colorspace", "bt709", "-c:a", "aac", ruta)


class Profundidad(unittest.TestCase):
    """Un original de 10 bits (o lo que da la gráfica, nv12) se encuadra igual que uno de 8: `crop` se equivoca en las posiciones impares."""

    def test_el_color_no_cambia_con_el_formato(self):
        for e in ({"escala": 170, "x": 13, "y": -7}, {"escala": 131, "giro": 4}, {"escala": 170, "giro": 4, "hasta": {"escala": 198, "x": 32, "y": -10}}):
            e = encuadre.limpio(e)
            pw, ph, _ = (*encuadre.tamano(e, 4 / 3, 640, 360, 640)[0], None)
            cadena = ",".join(encuadre.filtros(e, 4 / 3, pw, ph, 640, 360, "(in-1)/5"))
            colores = []
            for formato in ("yuv420p", "nv12", "yuv420p10le"):
                r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=0x2060ff:s={pw}x{ph}:r=25:d=0.2", "-vf",
                                    f"format={formato},{cadena},scale=1:1:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
                colores.append(np.frombuffer(r, np.uint8).astype(int))
            for c in colores[1:]:
                self.assertLess(abs(c - colores[0]).max(), 4, (e, colores))


class PreviaYMontaje(tc.Base):
    """Lo que ya va encuadrado dentro de la copia de la vista previa es lo mismo que sale al exportar."""

    def grises(self, ruta, desde=0):
        r = tc.ff("-i", ruta, "-vf", f"select=gte(n\\,{desde}),scale=192:108:flags=area,format=gray", "-frames:v", "50", "-fps_mode", "passthrough", "-f", "rawvideo", "-")
        return np.frombuffer(r, np.uint8).reshape(-1, 108, 192).astype(int)

    def comparar(self, toma, previo=None, tam=(768, 432)):
        orig = {n: os.path.join(self.d, "orig", n + ".mp4") for n in "AB"}
        for n, d in (("A", 0.0), ("B", 2.5)):
            w, h = tam if n == "A" else (768, 432)
            carta(orig[n], w, h, d)
            k = min(768 / w, 432 / h)
            carta(os.path.join(self.d, "proxies", n + ".mp4"), round(w * k / 2) * 2, round(h * k / 2) * 2, d, banda=(768, 432) if (w, h) != (768, 432) else None)
        ruta = os.path.join(self.d, "catalogo.json")
        with open(ruta, encoding="utf-8") as f:
            cat = json.load(f)
        next(x for x in cat["entradas"] if x["archivo"] == "A.MP4")["resolucion"] = f"{tam[0]}x{tam[1]}"
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(cat, f)
        toma = {"archivo": "A.MP4", "entrada_s": 10, "salida_s": 12, **toma}
        previa, n, salida = None, 0, os.path.join(self.d, "e.mp4")
        if previo is not None:
            previo = {"archivo": "B.MP4", "entrada_s": 5, "salida_s": 7, **previo}
            n = encadenado.fotogramas(toma, 50, 25)
            previa = (os.path.join(self.d, "p.mp4"), 50)
            render._toma_intermedia(0, dict(previo, ruta=orig["B"]), 50, 960, 540, 540, previa[0], "t", n)
        con = dict(toma, ruta=orig["A"], **({"recuadro": dict(toma["recuadro"], ruta=orig["B"], tipo="video", duracion_s=20)} if toma.get("recuadro") else {}))
        render._toma_intermedia(1, con, 50, 960, 540, 540, salida, "t", 0, previa)
        c = corregidos.hacer(self.d, self.a._del_catalogo("A.MP4"), toma, previo=previo and (self.a._del_catalogo("B.MP4"), encadenado.anterior(previo)))
        m, p = self.grises(salida), self.grises(os.path.join(self.d, c["ruta"]), round((toma["entrada_s"] - c["desde_s"]) / c.get("velocidad", 1) * 25))
        self.assertEqual(len(m), 50)
        for f in (0, 3, 7, 12, 30, 49):
            self.assertLess(np.abs(m[f, 2:-2, 2:-2] - p[f, 2:-2, 2:-2]).mean(), 2.2, f"fotograma {f}")
        return c["ruta"], m, p

    def test_encadenado(self):
        """Los dos con su encuadre: el que sale se queda como acabó."""
        ruta, m, _ = self.comparar({"encadenado_s": 0.4, "encuadre": {"escala": 200, "x": 80, "y": -100, "hasta": {"escala": 140}}},
                                   {"encuadre": {"escala": 150, "x": -50, "giro": 6, "hasta": {"escala": 220, "x": 100}}})
        self.assertIn(corregidos.ENCUADRADA + ".mp4", ruta)
        self.assertGreater(np.abs(m[0] - m[30]).mean(), 8)

    def test_encadenado_con_uno_solo_encuadrado(self):
        self.comparar({"encadenado_s": 0.4}, {"encuadre": {"escala": 250, "x": 100}}, tam=(640, 480))
        self.comparar({"encadenado_s": 0.4, "encuadre": {"giro": -8}, "velocidad": 2, "salida_s": 14}, {})

    def test_sigue_a_algo(self):
        """Con lo que hace falta que vaya dentro de la copia, y saliendo de otro que también sigue."""
        q = [[4, 20, 30], [6, 60, 50], [10, 30, 40], [12, 75, 70], [14, 40, 60]]
        ruta, m, _ = self.comparar({"encadenado_s": 0.4, "encuadre": {"escala": 180, "sigue": q}}, {"encuadre": {"escala": 150, "sigue": q}})
        self.assertIn(corregidos.ENCUADRADA + ".mp4", ruta)
        self.assertGreater(np.abs(m[12] - m[49]).mean(), 4)

    def test_recuadro(self):
        ruta, m, _ = self.comparar({"encuadre": {"escala": 130, "hasta": {"escala": 230, "x": 100, "y": 100}}, "recuadro": {"archivo": "B.MP4", "tam": 40}})
        self.assertIn(corregidos.ENCUADRADA, ruta)
        x, y = slice(116, 182), slice(8, 45)
        self.assertLess(np.abs(m[0][y, x] - m[49][y, x]).mean(), 1)                     # el recuadro no se mueve

    def test_vertical_con_fondo(self):
        ruta, m, p = self.comparar({"encuadre": {"fondo": "difuminado"}}, tam=(608, 1080))
        self.assertNotIn(corregidos.ENCUADRADA, ruta)               # se puede seguir moviendo sin rehacerla
        self.assertGreater(m[0][:, 180].mean(), 30)

    def test_no_hace_falta_copia_si_solo_se_mueve(self):
        e = self.a._del_catalogo("A.MP4")
        tc.video(os.path.join(self.d, "proxies", "A.mp4"), "604030")
        t = {"archivo": "A.MP4", "entrada_s": 10, "salida_s": 12, "encuadre": {"escala": 200, "x": 50}}
        self.assertIsNone(corregidos.plan(self.d, e, t))
        a = corregidos.plan(self.d, e, dict(t, color={"contraste": 10}))["rel"]
        self.assertEqual(a, corregidos.plan(self.d, e, dict(t, color={"contraste": 10}, encuadre={"giro": 3}))["rel"])


class Fotos(tc.Base):
    def foto(self, w=1200, h=900, x=0.75, y=0.25):
        ruta = os.path.join(self.originales, "F1.jpg")
        a = round(h * 0.05 / 2) * 2
        tc.ff("-f", "lavfi", "-i", f"color=gray:s={w}x{h}", "-frames:v", "1", "-vf", f"drawbox=x={round(x * w - a / 2)}:y={round(y * h - a / 2)}:w={a}:h={a}:color=white:t=fill", "-q:v", "2", ruta)
        return ruta

    def exporta(self, ruta, efectos, giro=0, frames=20):
        salida = os.path.join(self.d, "f.mp4")
        cad = fotos.cadena_foto(0, frames, 960, 540, 1, giro=giro, efectos=efectos, medidas=fotos.medidas({"ruta": ruta, "encuadre": efectos.get("encuadre")}, 960, 540))
        tc.ff("-noautorotate", "-i", ruta, "-filter_complex", f"{cad};[v0]format=yuv420p[o]", "-map", "[o]", "-c:v", "libx264", "-crf", "8", salida)
        return cuadros(salida, 960, 540)

    def test_donde_cae(self):
        ruta = self.foto()
        for giro, (x, y), aspecto in ((0, (0.75, 0.25), 4 / 3), (90, (0.75, 0.75), 3 / 4)):
            for e in ({"escala": 180, "x": 40, "y": -30}, {"fondo": "llenar"}, {"escala": 110, "giro": 5, "hasta": {"escala": 170, "y": -20}}):
                im = self.exporta(ruta, {"encuadre": e, "zoom": "ninguno"}, giro)
                an, al = encuadre.imagen(aspecto, True)
                for n in (0, 10, 19):
                    s, cx, cy = encuadre.vista(e, an, al, n / 20)
                    g, dx, dy = math.radians(e.get("giro", 0)), ((x - 0.5) * an - cx) * s * 16 / 9, ((y - 0.5) * al - cy) * s
                    esperado = 0.5 + (dx * math.cos(g) - dy * math.sin(g)) * 9 / 16, 0.5 + dx * math.sin(g) + dy * math.cos(g)
                    if not all(0.03 < v < 0.97 for v in esperado):
                        continue
                    visto = centro(im[n])
                    for a, b in zip(visto, esperado):
                        self.assertAlmostEqual(a, b, delta=0.006, msg=(giro, e, n))

    def test_sin_encuadre_todo_como_antes(self):
        self.assertEqual(fotos.cadena_foto(0, 20, 960, 540), fotos.cadena_foto(0, 20, 960, 540, efectos={"encuadre": {}}, medidas=(1200, 900)))

    def test_el_segundo_encuadre_sustituye_al_zoom_lento(self):
        e = {"escala": 100, "hasta": {"escala": 150}}
        self.assertEqual(fotos.cadena_foto(0, 20, 960, 540, efectos={"encuadre": e}, medidas=(1200, 900)).count("perspective"), 1)
        self.assertEqual(fotos.cadena_foto(0, 20, 960, 540, efectos={"encuadre": e, "zoom": "acercar"}, medidas=(1200, 900)).count("perspective"), 2)

    def test_la_vista_con_fondo(self):
        """La vista lleva ya el fondo y el giro: es el cuadro entero, igual que al exportar."""
        ruta = self.foto()
        tc.te.escribir(os.path.join(self.d, "catalogo.json"), {"entradas": [dict(e, ruta=ruta) if e["archivo"] == "F1.jpg" else e for e in tc.te.ENTRADAS]})
        tc.te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg"], "final": "F1.jpg", "compases_por_foto": 2, "giros": {"F1.jpg": 90}})
        edicion.foto_encuadre(self.d, "fotos", "F1.jpg", cambios={"fondo": "difuminado"})
        f = lambda: self.llamar("linea")["segmentos"][1]["fotos"][0]
        self.assertEqual((f()["corregida"], f()["encuadre"], round(f()["aspecto"], 3)), (None, {"fondo": "difuminado"}, 1.333))
        r = self.llamar("corregir", archivo="F1.jpg", encuadre={"fondo": "difuminado"}, giro=90)
        self.assertEqual(f()["corregida"], r["ruta"])
        self.assertIn(corregidos.CON_FONDO + ".jpg", r["ruta"])
        gris = lambda *a: np.frombuffer(tc.ff(*a, "-frames:v", "1", "-vf", "scale=192:108:flags=area:out_range=pc,format=gray", "-f", "rawvideo", "-"), np.uint8).reshape(108, 192).astype(int)
        vista = gris("-i", os.path.join(self.d, r["ruta"]))
        self.exporta(ruta, {"encuadre": {"fondo": "difuminado"}, "zoom": "ninguno"}, 90)
        montaje = gris("-i", os.path.join(self.d, "f.mp4"))
        self.assertLess(np.abs(vista - montaje).mean(), 4)
        self.assertGreater(vista[50, 10], 30)


class Editar(tc.Base):
    def test_poner_mover_dividir_y_quitar(self):
        A, B = tc.A, tc.B
        edicion.encuadre(self.d, [A, B], {"escala": 150, "x": 20})
        edicion.encuadre(self.d, [A], {"hasta": {"escala": 200}})
        self.assertEqual([t["encuadre"] for t in self.trozos()], [{"escala": 150, "x": 20, "hasta": {"escala": 200, "x": 20}}, {"escala": 150, "x": 20}])
        edicion.dividir(self.d, A, 14.0)                    # justo a la mitad
        a, b = [t for t in self.trozos() if t["archivo"] == "A.MP4"]
        self.assertEqual((a["encuadre"], b["encuadre"]), ({"escala": 150, "x": 20, "hasta": {"escala": 175, "x": 20}}, {"escala": 175, "x": 20, "hasta": {"escala": 200, "x": 20}}))
        edicion.encuadre(self.d, [B], quitar=True)
        self.assertNotIn("encuadre", next(t for t in self.trozos() if t["archivo"] == "B.MP4"))
        for malo in ({"escala": 50}, {"nada": 1}, {}, "x"):
            with self.assertRaises(edicion.ErrorEdicion, msg=malo):
                edicion.encuadre(self.d, [B], malo)

    def test_por_la_api_y_la_terminal(self):
        self.proxies()
        self.llamar("editar", accion="encuadre", refs=[tc.A], cambios={"giro": -2.5})
        t = next(x for x in self.llamar("linea")["segmentos"][0]["tomas"] if x["archivo"] == "A.MP4")
        self.assertEqual((t["encuadre"], t.get("corregido")), ({"giro": -2.5}, None))
        env = dict(os.environ, MONTADOR_PYTHON=sys.executable)
        def cli(*a, codigo=0):
            r = subprocess.run([os.path.join(tc.RAIZ, "bin", "montador"), *a, "--proyecto", self.d, "--json"], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, codigo, r.stdout + r.stderr)
        cli("trozo", "encuadre", tc.B, "--escala", "150", "--y", "-40", "--hasta-escala", "120", "--fondo", "difuminado")
        self.assertEqual(self.trozos()[1]["encuadre"], {"escala": 150, "y": -40, "fondo": "difuminado", "hasta": {"escala": 120, "y": -40}})
        cli("trozo", "encuadre", tc.B, "--quieto")
        self.assertNotIn("hasta", self.trozos()[1]["encuadre"])
        cli("trozo", "encuadre", tc.B, codigo=2)
        cli("trozo", "encuadre", tc.B, "--quieto", "--hasta-x", "3", codigo=2)


if __name__ == "__main__":
    unittest.main()
