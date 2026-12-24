"""La voz en off: edición, grabación (con un micrófono de mentira) y que suena donde toca en el montaje, con la música más baja."""
import base64
import math
import os
import struct
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_correcciones as tc  # noqa: E402

from montador import __main__ as cli, edicion, fotos, montaje, narracion, render  # noqa: E402
from montador.edicion import ErrorEdicion  # noqa: E402

A, B = tc.A, tc.B
MICRO = "-re -f lavfi -i sine=f=1000:r=48000"


def tono(ruta, hz, dur, db=-20):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    tc.ff("-f", "lavfi", "-i", f"sine=f={hz}:d={dur}:r=48000,volume={db}dB", "-ac", "2", ruta)


def nivel(ruta, a, b, hz):
    """Cuánto (dB) suena la frecuencia `hz` en `ruta` entre los segundos a y b."""
    x = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(a), "-t", str(b - a), "-i", ruta, "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                       capture_output=True, check=True).stdout
    m = struct.unpack(f"<{len(x) // 2}h", x)
    c = sum(v * math.cos(2 * math.pi * hz * i / 8000) for i, v in enumerate(m))
    s = sum(v * math.sin(2 * math.pi * hz * i / 8000) for i, v in enumerate(m))
    return 20 * math.log10(max(math.hypot(c, s) * 2 / len(m) / 32768, 1e-6))


class Parte(unittest.TestCase):
    def test_validar_y_limpiar(self):
        self.assertIsNone(narracion.invalido({"archivo": "a.wav", "dura_s": 3, "desde_s": 1, "duck_db": -20, "limpiar": True, "volumen_db": -6}))
        for malo in ("x", {}, {"archivo": "a.wav"}, {"archivo": "../a.wav", "dura_s": 3}, {"archivo": ".a", "dura_s": 3}, {"archivo": "a", "dura_s": 0.1},
                     {"archivo": "a", "dura_s": 3, "x": 1}, {"archivo": "a", "dura_s": 3, "volumen_db": 3}, {"archivo": "a", "dura_s": 3, "duck_db": -7},
                     {"archivo": "a", "dura_s": 3, "limpiar": 1}, {"archivo": "a", "dura_s": 3, "desde_s": -1}, {"archivo": "a", "dura_s": True}):
            self.assertTrue(narracion.invalido(malo), malo)
        self.assertEqual(narracion.limpio({"archivo": "a", "dura_s": 3.00001, "desde_s": 0, "volumen_db": 0.0, "duck_db": -14, "limpiar": False}), {"archivo": "a", "dura_s": 3.0})

    def test_tramos_y_unir(self):
        n = lambda **k: {"archivo": "a", "dura_s": 4, **k}
        edl = [{"t_segmento_s": 1, "narracion": n(desde_s=0.5)}, {"t_segmento_s": 3}, {"t_segmento_s": 8, "narracion": n(duck_db=0)}, {"t_segmento_s": 9.9, "narracion": n()}]
        self.assertEqual([x[:2] for x in narracion.tramos(edl, 10)], [(1.5, 5.5), (8, 10)])          # se corta al acabar; la última no cabe
        self.assertEqual(narracion.unir([(4, 6, -20), (1, 5, -14), (8, 9, 0)]), [(1, 6, -20), (8, 9, 0)])
        self.assertEqual(narracion.unir([(1, 2, -14), (2, 3, 0)]), [(1, 2, -14), (2, 3, 0)])


class Edicion(tc.Base):
    def setUp(self):
        super().setUp()
        tono(os.path.join(self.d, "narraciones", "voz.wav"), 1000, 6)

    def test_poner_cambiar_y_quitar(self):
        edicion.narracion(self.d, A, {"archivo": "voz.wav", "desde_s": 1})
        self.assertEqual(self.trozos()[0]["narracion"], {"archivo": "voz.wav", "dura_s": 6.0, "desde_s": 1.0})
        edicion.narracion(self.d, A, {"entrada_s": 2, "limpiar": True, "desde_s": None})             # no puede durar más de lo que queda
        self.assertEqual(self.trozos()[0]["narracion"], {"archivo": "voz.wav", "dura_s": 4.0, "entrada_s": 2.0, "limpiar": True})
        self.assertIn("narracion", next(t for t in edicion.resumen_linea(self.d)["segmentos"][0]["tomas"] if t["archivo"] == "A.MP4"))
        edicion.narracion(self.d, A, quitar=True)
        self.assertNotIn("narracion", self.trozos()[0])
        self.assertTrue(os.path.isfile(os.path.join(self.d, "narraciones", "voz.wav")))
        edicion.deshacer(self.d)
        self.assertIn("narracion", self.trozos()[0])

    def test_lo_que_no_vale(self):
        for malo in ({"archivo": "no.wav"}, {"desde_s": 1}, {}, {"archivo": "voz.wav", "entrada_s": 50}, {"archivo": "../orig/A.MP4"}, {"archivo": "voz.wav", "duck_db": -3}):
            with self.assertRaises(ErrorEdicion, msg=malo):
                edicion.narracion(self.d, A, malo)
        with self.assertRaises(ErrorEdicion):
            edicion.narracion(self.d, [A, B], {"archivo": "voz.wav"})

    def test_dividir(self):
        """Se queda con la mitad en la que empieza, a la misma hora."""
        edicion.narracion(self.d, A, {"archivo": "voz.wav", "desde_s": 1})
        edicion.dividir(self.d, A, 14.0)
        de_a = lambda: [t.get("narracion") for t in self.trozos() if t["archivo"] == "A.MP4"]
        self.assertEqual([bool(n) for n in de_a()], [True, False])
        edicion.deshacer(self.d)
        edicion.narracion(self.d, A, {"desde_s": 5})
        edicion.dividir(self.d, A, 14.0)
        self.assertEqual([n and n.get("desde_s") for n in de_a()], [None, 1.0])

    def test_en_una_foto(self):
        tc.te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg", "compases_por_foto": 2})
        edicion.foto_narracion(self.d, "fotos", "F1.jpg", {"archivo": "voz.wav"})
        self.assertEqual(self.leer("estudio/fotos.json")["efectos"], {"F1.jpg": {"narracion": {"archivo": "voz.wav", "dura_s": 6.0}}})
        f = self.llamar("linea")["segmentos"][1]["fotos"][0]
        self.assertTrue(os.path.isfile(os.path.join(self.d, f["narracion_audio"])))
        self.llamar("editar", accion="foto_narracion", sid="fotos", archivos=["F1.jpg"], quitar=True)
        self.assertNotIn("efectos", self.leer("estudio/fotos.json"))

    def test_la_copia_que_suena(self):
        """Lleva ya la sonoridad de las voces, se hace una vez y cambia con la limpieza; si falta la grabación, la línea carga igual."""
        self.llamar("editar", accion="narracion", refs=[A], cambios={"archivo": "voz.wav"})
        toma = lambda: next(t for t in self.llamar("linea")["segmentos"][0]["tomas"] if t["archivo"] == "A.MP4")
        a = toma()["narracion_audio"]
        ruta = os.path.join(self.d, a)
        self.assertAlmostEqual(render.sonoridad_lufs(ruta, 0, 6), render.OBJETIVO_VOZ_LUFS, delta=1)
        with open(os.path.join(os.path.dirname(narracion.__file__), "estudio_web", "narracion.js"), encoding="utf-8") as f:
            self.assertIn(f"SILENCIO_S: {narracion.SILENCIO_S},", f.read())
        silencio = subprocess.run(["ffmpeg", "-i", ruta, "-t", "0.45", "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
        self.assertLess(float(silencio.split("max_volume: ")[1].split()[0]), -40)
        antes = os.stat(ruta).st_mtime_ns
        self.assertEqual((toma()["narracion_audio"], os.stat(ruta).st_mtime_ns), (a, antes))
        edicion.narracion(self.d, A, {"limpiar": True})
        self.assertNotEqual(toma()["narracion_audio"], a)
        os.unlink(os.path.join(self.d, "narraciones", "voz.wav"))
        self.assertIsNone(toma()["narracion_audio"])
        with self.assertRaisesRegex(ValueError, "voz.wav"):
            montaje._ruta_narracion(self.d, {"archivo": "A.MP4", "narracion": {"archivo": "voz.wav"}})

    def test_anadir_un_audio(self):
        with open(os.path.join(self.d, "narraciones", "voz.wav"), "rb") as f:
            datos = base64.b64encode(f.read()).decode()
        self.assertEqual(self.llamar("narracion_anadir", nombre="voz.wav", datos=datos), {"archivo": "voz 2.wav"})
        self.assertEqual(self.llamar("narracion_anadir", nombre="a/b.wav", datos=datos)["archivo"], "a b.wav")
        for nombre, d in (("x.txt", datos), ("roto.wav", base64.b64encode(b"nada").decode()), ("x.wav", "ñ")):
            self.llamar("narracion_anadir", 400, nombre=nombre, datos=d)
        self.assertEqual(sorted(os.listdir(os.path.join(self.d, "narraciones"))), ["a b.wav", "voz 2.wav", "voz.wav"])

    def test_linea_de_ordenes(self):
        otro = os.path.join(self.d, "otro.wav")
        tono(otro, 500, 2)
        with mock.patch("sys.stdout"):
            for orden in (["--archivo", otro, "--desde", "1", "--musica", "-20"], ["--limpiar", "on"]):
                args = cli.construir().parse_args(["trozo", "narracion", A, "--proyecto", self.d, *orden]) if hasattr(cli, "construir") else None
                if args is None:
                    self.assertEqual(subprocess.run([sys.executable, "-m", "montador", "trozo", "narracion", A, "--proyecto", self.d, *orden], capture_output=True).returncode, 0)
                else:
                    args.func(args)
        self.assertEqual(self.trozos()[0]["narracion"], {"archivo": "otro.wav", "dura_s": 2.0, "desde_s": 1.0, "duck_db": -20, "limpiar": True})


class Grabar(tc.Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"MONTADOR_MICRO": MICRO})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(narracion._al_salir)

    def carpeta(self):
        return sorted(os.listdir(os.path.join(self.d, "narraciones")))

    def test_grabar(self):
        r = self.llamar("grabar", accion="empezar")
        self.assertTrue(0 < r["grabado_s"] < 1)
        time.sleep(0.6)
        n = self.llamar("grabar", accion="nivel")
        self.assertGreater(n["grabado_s"], r["grabado_s"] + 0.3)
        self.assertAlmostEqual(n["pico"], 0.125, delta=0.02)
        f = self.llamar("grabar", accion="parar")
        self.assertEqual((f["archivo"], f["floja"]), ("Voz en off.wav", False))
        self.assertGreaterEqual(f["dura_s"], n["grabado_s"])
        self.assertAlmostEqual(render.duracion(os.path.join(self.d, "narraciones", f["archivo"])), f["dura_s"], delta=0.01)
        self.assertEqual(self.carpeta(), ["Voz en off.wav"])                # sin restos
        self.assertEqual(self.llamar("grabar", accion="nivel"), {"parada": True})
        self.llamar("grabar", 400, accion="parar")

    def test_cancelar_y_volver_a_empezar(self):
        self.llamar("grabar", accion="empezar")
        self.llamar("grabar", accion="empezar")                             # la de antes se tira
        self.llamar("grabar", accion="cancelar")
        self.assertEqual(self.carpeta(), [])

    def test_si_el_motor_se_cierra_de_golpe_suelta_el_microfono(self):
        guion = ("import os,sys,time\nfrom montador import narracion\nnarracion.empezar(sys.argv[1])\n"
                 "print(narracion._GRABANDO[0].p.pid, flush=True)\nos.kill(os.getpid(), 9)")
        pid = int(subprocess.run([sys.executable, "-c", guion, self.d], capture_output=True, text=True).stdout)
        fin = time.monotonic() + 3
        while os.path.exists(f"/proc/{pid}") and time.monotonic() < fin:
            time.sleep(0.05)
        self.assertFalse(os.path.exists(f"/proc/{pid}"))

    def test_sin_microfono(self):
        with mock.patch.dict(os.environ, {"MONTADOR_MICRO": "-f lavfi -i nada"}):
            self.assertIn("micrófono", self.llamar("grabar", 400, accion="empezar")["errores"][0])
        self.assertEqual(self.carpeta(), [])

    def test_en_silencio_lo_dice(self):
        with mock.patch.dict(os.environ, {"MONTADOR_MICRO": "-re -f lavfi -i anullsrc=r=48000:cl=mono"}):
            self.llamar("grabar", accion="empezar")
            time.sleep(0.5)
            self.assertTrue(self.llamar("grabar", accion="parar")["floja"])


class EnElMontaje(tc.Base):
    """Música: un tono de 300 Hz; voz en off: uno de 1000 Hz; el clip con voz: 440 Hz."""

    def setUp(self):
        super().setUp()
        self.cancion, self.voz = os.path.join(self.d, "c.wav"), os.path.join(self.d, "narraciones", "v.wav")
        tono(self.cancion, 300, 13)
        # la voz: 1 s en silencio y 3 s de tono, para ver que `entrada_s` cuenta
        os.makedirs(os.path.dirname(self.voz))
        tc.ff("-f", "lavfi", "-i", "sine=f=1000:d=4:r=48000,volume=-20dB,volume=0:enable='lt(t,1)'", self.voz)
        self.tramo = {"inicio_s": 0, "fin_s": 8, "ruta": self.cancion, "cancion": "x"}
        self.salida = os.path.join(self.d, "s.mp4")

    def comprobar(self, suena, calla, baja, alta):
        for a, b in suena:
            self.assertGreater(nivel(self.salida, a, b, 1000), -35, (a, b))
        for a, b in calla:
            self.assertLess(nivel(self.salida, a, b, 1000), -60, (a, b))
        ref = nivel(self.salida, *alta, 300)
        for a, b in baja:
            self.assertAlmostEqual(nivel(self.salida, a, b, 300), ref - 14, delta=1, msg=(a, b))

    def test_clips(self):
        """Empieza en un clip y sigue sobre el siguiente, que tiene su propia voz: la música baja una sola vez."""
        orig = os.path.join(self.d, "orig", "A.MP4")
        tc.video(orig, "604030", tam="320x180")
        edl = [{"archivo": "A.MP4", "ruta": orig, "entrada_s": 10, "salida_s": 14, "t_segmento_s": 0,
                "narracion": {"archivo": "v.wav", "ruta": self.voz, "entrada_s": 1, "dura_s": 3, "desde_s": 2.5}},
               {"archivo": "A.MP4", "ruta": orig, "entrada_s": 2, "salida_s": 10, "t_segmento_s": 4, "voz": True, "voz_inicio_s": 3, "voz_fin_s": 4.5}]
        render.segmento_clips(self.d, {"id": "s1"}, edl, {**self.tramo, "fin_s": 12}, self.salida, 540)      # el fundido final de la música, lejos
        self.comprobar([(2.7, 3.7), (4.2, 5.3)], [(1, 2.3), (5.7, 7)], [(3, 4), (5.1, 5.4), (5.7, 6.3)], (1, 2))
        self.assertGreater(nivel(self.salida, 5.2, 6.3, 440), -40)
        self.assertAlmostEqual(render.duracion(self.salida), 12, delta=0.03)

    def test_se_corta_con_el_segmento(self):
        orig = os.path.join(self.d, "orig", "A.MP4")
        tc.video(orig, "604030", tam="320x180")
        edl = [{"archivo": "A.MP4", "ruta": orig, "entrada_s": 0, "salida_s": 8, "t_segmento_s": 0,
                "narracion": {"archivo": "v.wav", "ruta": self.voz, "entrada_s": 1, "dura_s": 3, "desde_s": 6}}]
        render.segmento_clips(self.d, {"id": "s1"}, edl, self.tramo, self.salida, 540)
        self.assertAlmostEqual(render.duracion(self.salida), 8, delta=0.03)
        self.comprobar([(6.2, 7.8)], [(4, 5.8)], [], (1, 2))

    def test_fotos(self):
        foto = os.path.join(self.d, "f.png")
        tc.ff("-f", "lavfi", "-i", "color=0x604030:s=640x360,format=rgb24", "-frames:v", "1", foto)
        pl = {"fotos": [{"archivo": "1", "ruta": foto, "t_segmento_s": 0, "dur_s": 4, "narracion": {"archivo": "v.wav", "ruta": self.voz, "dura_s": 4, "desde_s": 1}},
                        {"archivo": "2", "ruta": foto, "t_segmento_s": 4, "dur_s": 4}], "avisos": []}
        fotos.segmento_fotos({"segmentos": []}, {"id": "f"}, pl, self.tramo, self.salida, 540)
        self.comprobar([(2.2, 4.8)], [(1, 1.8), (5.2, 7)], [(2, 4)], (0.5, 0.8))

    def test_cambia_la_huella(self):
        x = lambda **n: {"edl": {"tipo": "clips", "tomas": [{"archivo": "A", "ruta": __file__, "narracion": {"archivo": "v.wav", "ruta": self.voz, "dura_s": 3, **n}}]}, "tramo": {"ruta": __file__}}
        antes = montaje.huella(x(), 540)
        self.assertNotEqual(antes, montaje.huella(x(volumen_db=-3), 540))
        tono(self.voz, 700, 3)                                              # regrabada con el mismo nombre
        self.assertNotEqual(antes, montaje.huella(x(), 540))


if __name__ == "__main__":
    unittest.main()
