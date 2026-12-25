"""Velocidad del clip, deslizar su contenido y mover el corte entre dos: composición, edición, copia de la vista previa y montaje."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_correcciones as tc  # noqa: E402
import test_elecciones as tel  # noqa: E402
from montador import corregidos, edicion, elecciones, render, velocidad  # noqa: E402
from montador.edicion import ErrorEdicion  # noqa: E402

A, B = tc.A, tc.B


class Composicion(unittest.TestCase):
    def test_a_doble_velocidad_entra_el_doble_de_video(self):
        r = elecciones.componer([dict(tel.trozo("A.MP4", 1.0, 9.0), velocidad=2), tel.trozo("C.MP4", 0.0, 4.0)], tel.tramo(None), tel.CAT, [])
        a, b = r["tomas"]
        self.assertEqual((a["compases"], a["entrada_s"], a["salida_s"], a["velocidad"]), (2, 1.0, 9.0, 2))
        self.assertEqual((b["t_segmento_s"], b.get("velocidad")), (4.0, None))

    def test_a_camara_lenta(self):
        r = elecciones.componer([dict(tel.trozo("A.MP4", 1.0, 3.5), velocidad=0.5)], tel.tramo(None), tel.CAT, [])
        a = r["tomas"][0]
        self.assertEqual((a["compases"], a["entrada_s"], a["salida_s"]), (2, 1.25, 3.25))        # 5 s de montaje: dos compases, centrados

    def test_la_frase_sigue_dentro(self):
        voces = [{"archivo": "A.MP4", "inicio_s": 7.0, "fin_s": 8.0, "texto": "hola"}]
        r = elecciones.componer([dict(tel.trozo("A.MP4", 1.0, 9.9, voz=True), velocidad=2)], tel.tramo(None), tel.CAT, voces)
        a = r["tomas"][0]
        self.assertLessEqual(a["entrada_s"], 7.0)
        self.assertGreaterEqual(a["salida_s"], 8.0)
        x, y, _ = render.rangos_voz([a])[0]
        self.assertAlmostEqual(x, (7.0 - a["entrada_s"]) / 2, places=3)
        self.assertAlmostEqual(y - x, 0.5, places=3)

    def test_apertura_y_validacion(self):
        r = elecciones.componer([dict(tel.trozo("A.MP4", 0.0, 6.0, ancla="apertura"), velocidad=1.5), tel.trozo("B.MP4", 0.0, 4.0)],
                                tel.tramo(None), tel.CAT, [])
        self.assertEqual((r["apertura_s"], r["tomas"][0]["salida_s"], r["tomas"][1]["t_segmento_s"]), (4.0, 6.0, 4.0))
        for v in (0, 0.2, 9, "2", True, None, float("nan")):
            self.assertTrue(elecciones.validar([dict(tel.trozo("A.MP4", 0.0, 8.0), velocidad=v)], tel.tramo()), v)
        self.assertTrue(elecciones.validar([dict(tel.trozo("A.MP4", 0.0, 4.0), velocidad=4)], tel.tramo()))      # no llega a un compás
        self.assertEqual(elecciones.validar([dict(tel.trozo("A.MP4", 0.0, 4.0), velocidad=2)], tel.tramo()), [])

    def test_filtros(self):
        self.assertEqual(velocidad.filtros_audio(1), [])
        self.assertEqual(velocidad.filtros_audio(0.25), ["atempo=0.5", "atempo=0.5"])
        self.assertEqual(velocidad.filtros_audio(8), ["atempo=8"])
        self.assertEqual(velocidad.filtros_video(1, 50, 25), (["fps=25"], []))
        self.assertEqual(velocidad.filtros_video(0.5, 50, 25)[1], [])                 # el original da para la cámara lenta
        self.assertTrue(velocidad.filtros_video(0.5, 25, 25)[1])                      # no da: se mezclan fotogramas


class Pagina(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "sin node")
    def test_la_pagina_calcula_el_mismo_recorrido(self):
        with open(os.path.join(os.path.dirname(velocidad.__file__), "estudio_web", "estudio.js"), encoding="utf-8") as f:
            js = f.read()
        js = js[js.index("const RAMPAS = "):js.index("/** El segundo del original que de verdad")]
        casos = [({"forma": f, **c}, u / 10) for f in velocidad.FORMAS for c in ({}, {"cantidad": 100}, {"cantidad": 15}) for u in range(11)]
        otras = [({"forma": "congela", **c}, u / 10) for c in ({}, {"en": 0, "cantidad": 100}, {"en": 80, "cantidad": 40}) for u in range(11)]
        casos += otras + [({"forma": f}, u / 10) for f in velocidad.ORDENES for u in range(11)]
        out = subprocess.run(["node", "-e", js + f"console.log(JSON.stringify({json.dumps(casos)}.map(([r, u]) => recorrido(r, u))))"],
                             capture_output=True, text=True, check=True).stdout
        for (r, u), x in zip(casos, json.loads(out)):
            self.assertAlmostEqual(velocidad.recorrido(r, u), x, places=9, msg=f"{r} {u}")
        tomas = [{"velocidad": v, "rampa": r} for v in (0.25, 0.5, 0.98, 1, 1.5, 2, 4) for r in (None, *(r for r, u in casos if u == 0))]
        velde = "const velDe = o => o.velocidad || 1;"
        out = subprocess.run(["node", "-e", velde + js + f"console.log(JSON.stringify({json.dumps(tomas)}.map(vaLenta)))"], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [velocidad.falta(t["velocidad"], t["rampa"], None, 25) for t in tomas])
        for r in (r for r, _ in casos if r["forma"] in velocidad.FORMAS):          # siempre hacia delante
            xs = [velocidad.recorrido(r, i / 50) for i in range(51)]
            self.assertTrue(xs[0] == 0 and xs[-1] == 1 and all(b > a for a, b in zip(xs, xs[1:])), r)


class Edicion(tc.Base):
    def t(self, i=0):
        return self.trozos()[i]

    def test_sigue_durando_lo_mismo(self):
        edicion.velocidad(self.d, [A], 0.5)
        self.assertEqual((self.t()["velocidad"], self.t()["entrada_s"], self.t()["salida_s"]), (0.5, 10.0, 14.0))
        edicion.velocidad(self.d, [A], 1)
        self.assertEqual((self.t().get("velocidad"), self.t()["salida_s"]), (None, 18.0))
        edicion.velocidad(self.d, [A], 2, rango=True)
        self.assertEqual((self.t()["velocidad"], self.t()["salida_s"]), (2, 18.0))

    def test_la_voz_conserva_su_frase_y_el_video_se_acaba(self):
        edicion.velocidad(self.d, [B], 1.25)
        self.assertEqual((self.t(1)["velocidad"], self.t(1)["salida_s"]), (1.25, 9.0))
        r = edicion.velocidad(self.d, [A], 8)
        total = next(e for e in tc.te.ENTRADAS if e["archivo"] == "A.MP4")["duracion_s"]
        self.assertEqual(self.t()["salida_s"], total)
        self.assertTrue(any("se acaba" in x for x in r["avisos"]))
        for v in (0, 9, "x", None):
            with self.assertRaises(ErrorEdicion):
                edicion.velocidad(self.d, [A], v)

    def test_rampa(self):
        r = edicion.rampa(self.d, [A], "frena")
        self.assertEqual(self.t()["rampa"], {"forma": "frena", "cantidad": 60})
        self.assertEqual((self.t()["entrada_s"], self.t()["salida_s"]), (10.0, 18.0))
        edicion.rampa(self.d, [A], "frena", 90)
        edicion.rampa(self.d, [A], "lento_en_medio")
        self.assertEqual(self.t()["rampa"], {"forma": "lento_en_medio", "cantidad": 90})
        self.assertIn("rampa", next(t for t in edicion.comprobar(self.d, "s1")["tomas"] if t["archivo"] == "A.MP4"))
        r = edicion.dividir(self.d, A, 14.0)
        self.assertTrue(any("rampa" in x for x in r["avisos"]))
        self.assertFalse([t for t in self.trozos() if t.get("rampa")])
        for forma, n in (("a saltos", None), ("frena", 0), ("frena", 101), ("frena", "x")):
            with self.assertRaises(ErrorEdicion):
                edicion.rampa(self.d, [A], forma, n)
        with self.assertRaisesRegex(ErrorEdicion, "voz"):
            edicion.rampa(self.d, [B], "frena")
        # si se le da voz después, la rampa se queda guardada pero no cuenta
        t = dict(tel.trozo("A.MP4", 1.0, 9.0), rampa={"forma": "frena"})
        self.assertIn("rampa", elecciones.efectos_de(t))
        self.assertNotIn("rampa", elecciones.efectos_de(dict(t, voz=True)))

    def test_congelar_y_marcha_atras(self):
        edicion.rampa(self.d, [A], "congela")
        self.assertEqual(self.t()["rampa"], {"forma": "congela", "cantidad": 40, "en": 50})
        edicion.rampa(self.d, [A], "congela", en=12.5)
        edicion.rampa(self.d, [A], "congela", 70)
        self.assertEqual(self.t()["rampa"], {"forma": "congela", "cantidad": 70, "en": 12.5})
        edicion.rampa(self.d, [A], "atras")
        self.assertEqual(self.t()["rampa"], {"forma": "atras"})
        for args in (("congela", 40, 101), ("congela", 40, "x"), ("frena", 40, 10), ("atras", None, 10)):
            with self.assertRaises(ErrorEdicion, msg=args):
                edicion.rampa(self.d, [A], *args)

    def test_ajustar_y_dividir_van_en_tiempo_de_montaje(self):
        edicion.velocidad(self.d, [A], 2, rango=True)                                 # 8 s de vídeo en 4 s
        edicion.ajustar(self.d, [A], duracion=5)
        self.assertEqual(self.t()["salida_s"], 20.0)
        with self.assertRaises(ErrorEdicion):
            edicion.dividir(self.d, A, 13.0)                                          # 3 s de vídeo son 1,5 s: no llega a un compás
        edicion.dividir(self.d, A, 15.0)
        self.assertEqual([t["velocidad"] for t in self.trozos() if t["archivo"] == "A.MP4"], [2, 2])

    def test_deslizar(self):
        r = edicion.deslizar(self.d, [A], -3.5)
        self.assertEqual((self.t()["entrada_s"], self.t()["salida_s"]), (6.5, 14.5))
        self.assertEqual(r["cambios"][0]["ref"], "s1/A.MP4@6.5")
        r = edicion.deslizar(self.d, ["s1/A.MP4@6.5"], -100)
        self.assertEqual((self.t()["entrada_s"], self.t()["salida_s"]), (0.0, 8.0))
        self.assertTrue(r["avisos"])
        edicion.deslizar(self.d, ["s1/A.MP4@0.0"], 1000)
        total = next(e for e in tc.te.ENTRADAS if e["archivo"] == "A.MP4")["duracion_s"]
        self.assertEqual((self.t()["entrada_s"], self.t()["salida_s"]), (total - 8, total))
        with self.assertRaises(ErrorEdicion):
            edicion.deslizar(self.d, [f"s1/A.MP4@{total - 8:.1f}"], "x")

    def tomas(self):
        r = edicion.comprobar(self.d, "s1")
        self.assertEqual(r["errores"], [])
        return [(t["archivo"], t["compases"], t["t_segmento_s"]) for t in r["tomas"]]

    def test_rodar_mueve_solo_el_corte(self):
        # un segmento sin huecos: tres clips que llenan el tramo entre los tres
        antes = self.tomas()
        (x, nx, tx), (y, ny, ty) = antes[0], antes[1]
        refs = [t["ref"] for t in edicion.comprobar(self.d, "s1")["tomas"]][:2]
        fin = ty + 2.0 * ny
        edicion.rodar(self.d, *refs, -1)
        a, b = self.tomas()[:2]
        self.assertEqual((a[0], a[1], b[0], b[1]), (x, nx - 1, y, ny + 1))
        self.assertAlmostEqual(b[2], ty - 2.0, places=3)                                # el corte, un compás antes
        self.assertAlmostEqual(b[2] + 2.0 * b[1], fin, places=3)                        # y lo de detrás, en su sitio

    def test_rodar_con_mas_video_del_que_cabe(self):
        """El montaje recorta clips para que quepan en la canción: al mover un corte, ese recorte no puede cambiar de sitio."""
        tc.te.escribir(self.fichero("s1"), {"segmento": "s1", "trozos": [tc.te.trozo("A.MP4", 1.0 + 9.0 * k, 9.5 + 9.0 * k) for k in range(5)]})
        antes = edicion.comprobar(self.d, "s1")["tomas"]
        self.assertLess(sum(t["compases"] for t in antes), 5 * 4)                      # caben menos de los 4 compases de cada uno
        for i in range(len(antes) - 1):
            for n in (-1, 1):
                if min(antes[i]["compases"] + n, antes[i + 1]["compases"] - n) < 1:
                    continue
                edicion.rodar(self.d, antes[i]["ref"], antes[i + 1]["ref"], n)
                ahora = edicion.comprobar(self.d, "s1")["tomas"]
                esperado = [t["compases"] + (n if k == i else -n if k == i + 1 else 0) for k, t in enumerate(antes)]
                self.assertEqual([t["compases"] for t in ahora], esperado, (i, n))
                self.assertEqual([t["t_segmento_s"] for k, t in enumerate(ahora) if k != i + 1],
                                 [t["t_segmento_s"] for k, t in enumerate(antes) if k != i + 1], (i, n))
                edicion.deshacer(self.d)

    def test_rodar_lo_que_no_se_puede(self):
        a, b = [t["ref"] for t in edicion.comprobar(self.d, "s1")["tomas"]][:2]
        for args in ((a, b, 0), (a, b, 1.5), (a, b, True), (b, a, 1), (a, b, 50), (a, b, -50), (a, "s2/x@1.0", 1), (a, a, 1)):
            antes = self.trozos()
            with self.assertRaises(ErrorEdicion, msg=str(args)):
                edicion.rodar(self.d, *args)
            self.assertEqual(self.trozos(), antes)


def reloj(ruta, dur=12, fps=25, tam="640x360"):
    """Un vídeo que dice en qué segundo va: el brillo sube 15 niveles por segundo, y suena un tono solo del 5 al 6."""
    tc.ff("-f", "lavfi", "-i", f"color=black:s={tam}:d={dur}:r={fps},format=yuv420p,geq=lum='30+15*T':cb=128:cr=128",
          "-f", "lavfi", "-i", f"aevalsrc='0.4*sin(2*PI*440*t)*between(t,5,6)':d={dur}:s=48000", "-c:v", "libx264", "-preset", "ultrafast",
          "-crf", "4", "-c:a", "aac", ruta)


def segundo(ruta, t):
    """El segundo del original que se ve en el instante `t` de `ruta`."""
    v = tc.ff("-ss", f"{t:.3f}", "-i", ruta, "-frames:v", "1", "-vf", "format=yuv420p,crop=2:2", "-f", "rawvideo", "-")[0]
    return (v - 30) / 15


def tono(ruta):
    """(principio, fin) del tono, en s."""
    r = subprocess.run(["ffmpeg", "-i", ruta, "-af", "silencedetect=n=-30dB:d=0.05", "-f", "null", "-"], capture_output=True, text=True).stderr
    fin = [float(x.split("silence_end: ")[1].split()[0]) for x in r.splitlines() if "silence_end" in x]
    ini = [float(x.split("silence_start: ")[1].split()[0]) for x in r.splitlines() if "silence_start" in x]
    return fin[0], next((x for x in ini if x > fin[0]), render.duracion(ruta))


class PreviaYMontaje(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.orig = os.path.join(self.d, "o.mp4")
        reloj(self.orig)
        os.makedirs(os.path.join(self.d, "proxies"))
        tc.ff("-i", self.orig, "-vf", "scale=768:432", "-c:v", "libx264", "-crf", "8", "-c:a", "aac", os.path.join(self.d, "proxies", "o.mp4"))
        self.e = {"archivo": "o.mp4", "id": "o", "tipo": "video", "ruta": self.orig, "proxy": "proxies/o.mp4", "duracion_s": 12, "fps": 25,
                  "resolucion": "640x360"}

    def test_cada_velocidad_ensena_su_momento(self):
        for v in (0.25, 0.5, 1.5, 2, 4):
            dur = min(2.0, 7 / v)
            toma = {"archivo": "o.mp4", "ruta": self.orig, "entrada_s": 3.0, "salida_s": 3.0 + dur * v, "velocidad": v}
            salida = os.path.join(self.d, "e.mp4")
            frames = round(dur * 25)
            render._toma_intermedia(0, toma, frames, 960, 540, 540, salida, "p")
            r = corregidos.hacer(self.d, self.e, toma)
            copia = os.path.join(self.d, r["ruta"])
            self.assertEqual(r["velocidad"], v)
            for t in (0.0, dur / 2, dur - 0.08):
                self.assertAlmostEqual(segundo(salida, t), 3.0 + t * v, delta=0.1 + 0.05 * v, msg=f"montaje a {v}, {t}")
                self.assertAlmostEqual(segundo(copia, (3.0 - r["desde_s"]) / v + t), 3.0 + t * v, delta=0.16 + 0.05 * v, msg=f"previa a {v}, {t}")
            self.assertAlmostEqual(render.duracion(salida), dur, delta=0.05)
            a, b = tono(copia)
            self.assertAlmostEqual(a, (5 - r["desde_s"]) / v, delta=0.12, msg=f"sonido a {v}")
            self.assertAlmostEqual(b - a, 1 / v, delta=0.15, msg=f"sonido a {v}")

    def test_con_rampa_ensena_el_mismo_trozo_a_otro_ritmo(self):
        """El montaje y la copia enseñan en cada instante lo que dice `recorrido`, empiezan y acaban donde sin rampa, y duran lo mismo."""
        for v, forma, optica in ((1, "frena", None), (2, "acelera", None), (0.5, "lento_en_medio", None), (1.5, "rapido_en_medio", {"estabilizar": 40})):
            dur, r = 2.0, {"forma": forma, "cantidad": 80}
            toma = {"archivo": "o.mp4", "ruta": self.orig, "entrada_s": 3.4, "salida_s": 3.4 + dur * v, "rampa": r,
                    **({"velocidad": v} if v != 1 else {}), **({"optica": optica} if optica else {})}
            salida = os.path.join(self.d, "e.mp4")
            render._toma_intermedia(0, toma, 50, 960, 540, 540, salida, "p")
            c = corregidos.hacer(self.d, self.e, toma)
            copia = os.path.join(self.d, c["ruta"])
            for t in (0.0, 0.4, 1.0, 1.6, 1.92):
                visto = 3.4 + velocidad.recorrido(r, t / dur) * dur * v
                self.assertAlmostEqual(segundo(salida, t), visto, delta=0.1 + 0.08 * v, msg=f"montaje {forma} a {v}, {t}")
                self.assertAlmostEqual(segundo(copia, (3.4 - c["desde_s"]) / v + t), visto, delta=0.16 + 0.08 * v, msg=f"previa {forma} a {v}, {t}")
            self.assertAlmostEqual(render.duracion(salida), dur, delta=0.05)

    def test_piezas(self):
        """Cada fotograma del trozo reordenado, el que toca; si el vídeo no llega, el primero o el último, parado."""
        def frames(*a):
            return [k for ini, n, s in velocidad._piezas(*a) for k in (range(ini, ini + n) if s > 0 else range(ini + n - 1, ini - 1, -1) if s else [ini] * n)]
        self.assertEqual(frames("atras", 1, 2, 0, 0, 100, 5), [9, 8, 7, 6, 5])
        self.assertEqual(frames("atras", 1, 2, 0.4, 0.4, 100, 5), [11, 10, 9, 8, 7, 6, 5, 4, 3])
        self.assertEqual(frames("atras", 0.2, 1, 0.4, 0.6, 6, 5), [5, 5, 4, 3, 2, 1, 0, 0, 0])
        self.assertEqual(frames("vaiven", 1, 2, 0.4, 0.2, 100, 5), [3, 4, 5, 6, 7, 7, 6, 5])
        self.assertEqual(frames("vaiven", 0, 1.2, 0.2, 0.2, 100, 5), [0, 0, 1, 2, 2, 1, 0, 0])

    def test_congelado_y_en_otro_orden(self):
        """El montaje y la copia, en cada instante, lo que dice `recorrido`; el sonido de la copia sigue hacia delante."""
        for v, r, optica in ((1, {"forma": "congela", "en": 30, "cantidad": 40}, None), (0.5, {"forma": "congela", "en": 50, "cantidad": 50}, {"estabilizar": 40}),
                             (1, {"forma": "atras"}, None), (2, {"forma": "atras"}, {"estabilizar": 40}), (1.5, {"forma": "vaiven"}, None)):
            dur = 2.0
            toma = {"archivo": "o.mp4", "ruta": self.orig, "entrada_s": 3.4, "salida_s": 3.4 + dur * v, "rampa": r,
                    **({"velocidad": v} if v != 1 else {}), **({"optica": optica} if optica else {})}
            salida = os.path.join(self.d, "e.mp4")
            render._toma_intermedia(0, toma, 50, 960, 540, 540, salida, "p")
            c = corregidos.hacer(self.d, self.e, toma)
            copia = os.path.join(self.d, c["ruta"])
            for t in (0.0, 0.4, 1.0, 1.6, 1.92):
                visto = 3.4 + velocidad.recorrido(r, t / dur) * dur * v
                self.assertAlmostEqual(segundo(salida, t), visto, delta=0.1 + 0.08 * v, msg=f"montaje {r} a {v}, {t}")
                self.assertAlmostEqual(segundo(copia, (3.4 - c["desde_s"]) / v + t), visto, delta=0.16 + 0.08 * v, msg=f"previa {r} a {v}, {t}")
            self.assertAlmostEqual(render.duracion(salida), dur, delta=0.05)
            self.assertAlmostEqual(tono(copia)[0], (5 - c["desde_s"]) / v, delta=0.12, msg=str(r))
            self.assertFalse([x for k in (self.d, os.path.dirname(copia)) for x in os.listdir(k) if "orden" in x])

    def test_del_reves_con_encadenado(self):
        """Con más entradas en la copia, el sonido sigue saliendo de donde debe."""
        toma = {"archivo": "o.mp4", "ruta": self.orig, "entrada_s": 3.4, "salida_s": 5.4, "rampa": {"forma": "atras"}, "encadenado_s": 0.4}
        previo = {"archivo": "o.mp4", "entrada_s": 8.0, "salida_s": 10.0, "rampa": {"forma": "atras"}}
        c = corregidos.hacer(self.d, self.e, toma, previo=(self.e, previo))
        copia = os.path.join(self.d, c["ruta"])
        self.assertAlmostEqual(segundo(copia, 3.4 - c["desde_s"]), 7.7, delta=0.4)             # la cola del anterior sigue hacia atrás
        self.assertAlmostEqual(segundo(copia, 3.4 - c["desde_s"] + 1), 4.4, delta=0.2)
        self.assertAlmostEqual(tono(copia)[0], 5 - c["desde_s"], delta=0.12)

    def test_con_estabilizado(self):
        for v in (0.5, 2):
            toma = {"archivo": "o.mp4", "ruta": self.orig, "entrada_s": 3.4, "salida_s": 3.4 + 2 * v, "velocidad": v, "optica": {"estabilizar": 40}}
            salida = os.path.join(self.d, "e.mp4")
            render._toma_intermedia(0, toma, 50, 960, 540, 540, salida, "p")
            r = corregidos.hacer(self.d, self.e, toma)
            for t in (0.0, 1.0, 1.9):
                self.assertAlmostEqual(segundo(salida, t), 3.4 + t * v, delta=0.15, msg=f"montaje a {v}, {t}")
                self.assertAlmostEqual(segundo(os.path.join(self.d, r["ruta"]), (3.4 - r["desde_s"]) / v + t), 3.4 + t * v, delta=0.15)

    def test_camara_lenta_sin_saltos(self):
        """A media velocidad, ningún fotograma es repetición del anterior: los que faltan salen de mezclar los vecinos."""
        tc.ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=6", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", self.orig)
        salida = os.path.join(self.d, "e.mp4")
        render._toma_intermedia(0, {"archivo": "o.mp4", "ruta": self.orig, "entrada_s": 1.0, "salida_s": 2.0, "velocidad": 0.5}, 50, 960, 540, 540, salida, "p")
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", salida, "-vf", "tblend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
                            "-f", "null", "-"], capture_output=True, text=True).stdout
        v = [float(x.split("=")[1]) for x in r.splitlines() if "YAVG=" in x][2:-2]
        self.assertGreater(min(v), max(v) * 0.15)


class Ordenes(tc.Cli):
    def test_correcciones_por_la_cli(self):            # el de la clase de la que hereda ya corre en su módulo
        self.cli("trozo", "velocidad", A, "--a", "2")
        self.assertEqual((self.trozos()[0]["velocidad"], self.trozos()[0]["salida_s"]), (2, 26.0))
        self.cli("trozo", "velocidad", A, "--a", "1", "--rango")
        self.cli("trozo", "rampa", A, "frena", "--cantidad", "80")
        self.assertEqual(self.trozos()[0]["rampa"], {"forma": "frena", "cantidad": 80})
        self.cli("trozo", "rampa", A, "ninguna")
        self.assertNotIn("rampa", self.trozos()[0])
        self.cli("trozo", "deslizar", A, "--s", "-1.5")
        self.assertEqual(self.trozos()[0]["entrada_s"], 8.5)
        refs = [t["ref"] for t in json.loads(self.cli("linea").stdout)["segmentos"][0]["tomas"]][:2]
        self.cli("trozo", "rodar", *refs, "--compases", "-1")
        s, r = self.a.llamar("editar", {"accion": "rodar", "refs": refs[:1], "compases": 1})
        self.assertEqual(s, 400)


if __name__ == "__main__":
    unittest.main()
