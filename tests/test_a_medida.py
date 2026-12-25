"""Una canción a medida y el volumen con puntos: los saltos, el sonido que sale de verdad y cómo se guardan."""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import test_correcciones as tc  # noqa: E402
import test_estudio as te  # noqa: E402
from montador import a_medida, edicion, elecciones, montaje, musica, picos, render, volumen  # noqa: E402
from montador.edicion import ErrorEdicion  # noqa: E402

SR, PULSO, COMPAS = 22050, 0.5, 2.0
# la canción de prueba, por compases: una letra por acorde. La vuelta ABCD se repite; PQRS suena distinta y es el estribillo
FORMA = "ABCDABCDPQRSPQRSABCDABCDXYZW"
NOTAS = {c: [220 * 2 ** ((k * 5 + d) / 12) for d in (0, 4, 7)] for k, c in enumerate("ABCD")}
NOTAS |= {c: [330 * 2 ** ((k * 3 + d) / 12) for d in (0, 3, 6, 10)] for k, c in enumerate("PQRS")}
NOTAS |= {c: [523 * 2 ** ((k * 2 + d) / 12) for d in (0, 2)] for k, c in enumerate("XYZW")}


def cancion(ruta):
    """La escribe y devuelve su entrada, como la de musica.json."""
    n = int(COMPAS * SR)
    t = np.arange(n) / SR
    partes = []
    for c in FORMA:
        x = sum(np.sin(2 * np.pi * f * t) for f in NOTAS[c]) * (0.05 if c in "ABCD" else 0.09)
        for k in range(4):
            i = int(k * PULSO * SR)
            x[i:i + 400] += (0.5 if k == 0 else 0.3) * np.sin(2 * np.pi * 90 * t[:400]) * np.linspace(1, 0, 400)
        partes.append(x * np.minimum(1, np.minimum(t, t[::-1]) / 0.01))
    y = (np.concatenate(partes) * 32000).astype("<i2")
    with wave.open(ruta, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR), w.writeframes(y.tobytes())
    dur = len(FORMA) * COMPAS
    e = {"cancion": "Prueba", "archivo": "prueba.wav", "ruta": ruta, "huella": musica._huella(ruta), "duracion_s": dur, "bpm": 120.0, "bpm_alternativo": None,
         "pulsos": [round(k * PULSO, 4) for k in range(int(dur / PULSO) + 1)], "tiempos_compas": 4, "compas_s": COMPAS, "fase_compas": 0, "fase_s": 0.0,
         "confianza": 1.0, "revisar": False, "estribillo_s": 16.0, "energia": [{"t": k * 0.5, "rms": 0.1 + k / 1000} for k in range(int(dur * 2))], "audio": "audio/Prueba.mp3"}
    return e


def suena(partes):
    """Los acordes que se oyen, compás a compás."""
    return "".join(FORMA[round(a / COMPAS):round(b / COMPAS)] for a, b in partes)


def leer(ruta, sr=SR):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", ruta, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(r, dtype="<f4")


@unittest.skipUnless(shutil.which("ffmpeg"), "hace falta ffmpeg")
class ConCancion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.d = cls.tmp.name
        cls.e = cancion(os.path.join(cls.d, "prueba.wav"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class Saltos(ConCancion):
    def test_dura_lo_que_se_pide_y_salta_donde_suena_igual(self):
        for compases in (12, 16, 20, 24, 32, 36, 44):
            r = a_medida.buscar(self.e, 0, 56, compases * COMPAS)
            partes = a_medida.trozos(0, 56, r["saltos"])
            s = suena(partes)
            with self.subTest(compases=compases, s=s):
                self.assertEqual(r["compases"], compases)
                self.assertAlmostEqual(r["duracion_s"], compases * COMPAS, delta=0.1)
                self.assertEqual(len(s), compases)
                self.assertTrue(s.startswith("ABCD") and s.endswith("XYZW"), s)
                self.assertIn("P", s)                                   # no se pierde el estribillo
                self.assertTrue(r["saltos"])
                for a, b in zip(partes, partes[1:]):
                    # se entra como entra la canción o se sigue como habría seguido, y suena un rato antes de volver a saltar
                    i, j = round(a[1] / COMPAS), round(b[0] / COMPAS)
                    self.assertTrue(FORMA[i] == FORMA[j] or FORMA[i - 1] == FORMA[j - 1] or compases < 20, s)
                    self.assertGreaterEqual(b[1] - b[0], 4 * COMPAS - 0.1)

    def test_igual_de_larga_no_salta(self):
        self.assertEqual(a_medida.buscar(self.e, 0, 56, 56.4)["saltos"], [])

    def test_avisa_cuando_el_salto_se_nota(self):
        self.assertLess(a_medida.buscar(self.e, 0, 56, 48)["nota"], a_medida.SE_NOTA)
        self.assertGreater(a_medida.buscar(self.e, 24, 56, 12)["nota"], a_medida.SE_NOTA)   # de PQRS a XYZW no hay por dónde

    def test_saltos_que_no_valen(self):
        for malos in ("x", [[1]], [[1, "a"]], [[1, float("nan")]], [[90, 0]], [[10, 60]], [[10, 20], [15, 4]], [[True, 2]]):
            self.assertTrue(a_medida.invalidos(malos, 0, 56), malos)
        self.assertIsNone(a_medida.invalidos([[8, 0], [8, 0.02], [16, 24]], 0, 56))


class Sonido(ConCancion):
    def test_la_cancion_nueva(self):
        saltos = [[8.0, 32.0], [40.0, 16.0]]             # ABCD | ABCD | PQRSPQRSABCDABCDXYZW
        n = a_medida.entrada(self.d, self.e, 0, 56, saltos)
        self.assertEqual((n["duracion_s"], n["estribillo_s"], n["fase_compas"]), (56.0, 16.0, 0))
        self.assertEqual(n["pulsos"], [round(k * PULSO, 4) for k in range(113)])
        self.assertEqual(musica.tramo(n)["fin_s"], 56.0)
        a_medida.preparar(self.d, n)
        x, y = leer(self.e["ruta"]), leer(n["ruta"])
        self.assertAlmostEqual(len(y) / SR, 56 + a_medida.COLA_S, delta=0.01)
        t = 0
        for a, b in a_medida.trozos(0, 56, saltos):      # cada trozo, a su hora
            i, j, k = int((t + 0.1) * SR), int((a + 0.1) * SR), int((b - a - 0.2) * SR)
            self.assertGreater(np.corrcoef(y[i:i + k], x[j:j + k])[0, 1], 0.999)
            t += b - a
        # al pasar de uno a otro ni se apaga ni pega un golpe
        for s in (8.0, 16.0):
            junta, antes = (z[int((s - 0.03) * SR):int((s + 0.12) * SR)] for z in (y, x))
            self.assertAlmostEqual(np.sqrt((junta ** 2).mean()) / np.sqrt((antes ** 2).mean()), 1, delta=0.15)
        ligera = os.path.join(self.d, n["audio"])
        self.assertTrue(os.path.isfile(ligera) and picos.al_dia(picos.ruta_de(ligera), ligera))
        antes = os.stat(n["ruta"]).st_mtime_ns
        a_medida.preparar(self.d, n)                     # ya está: no se rehace
        self.assertEqual(os.stat(n["ruta"]).st_mtime_ns, antes)

    def test_un_salto_corrido_unas_milesimas_no_mueve_el_compas(self):
        n = a_medida.entrada(self.d, self.e, 0, 56, [[8.0, 32.021]])
        self.assertEqual(n["pulsos"][16], 8.0)
        self.assertEqual(len(n["pulsos"]) % 4, 1)
        self.assertAlmostEqual(n["pulsos"][17], 8.479, places=3)

    def test_si_cambia_el_ritmo_lo_dice(self):
        otra = musica.ajustar(self.e, bpm=97)
        with self.assertRaisesRegex(ValueError, "ya no cuadra"):
            a_medida.entrada(self.d, otra, 0, 56, [[8.0, 33.1]])


class Puntos(unittest.TestCase):
    P = [[2, 0], [4, -12], [5, -30], [6, 6]]

    def test_cuenta(self):
        self.assertEqual([volumen.en(self.P, s) for s in (0, 2, 3, 4, 4.5, 6, 9)], [0, 0, -6, -12, -21, 6, 6])
        self.assertEqual(volumen.en(None, 3), 0)

    def test_valen(self):
        for malos in ("x", [[1]], [[-1, 0]], [[1, 7]], [[1, -31]], [[1, None]], [[k, 0] for k in range(61)]):
            self.assertTrue(volumen.invalidos(malos), malos)
        self.assertEqual(volumen.limpios([[4, -3.04], [1.004, 0], [4.001, -5]]), [[1.0, 0.0], [4.0, -5.0]])
        self.assertIsNone(volumen.limpios([[1, 0], [2, 0]]))
        self.assertEqual(volumen.filtro(None), "")

    @unittest.skipUnless(shutil.which("ffmpeg"), "hace falta ffmpeg")
    def test_ffmpeg_hace_lo_mismo(self):
        for desde, v in ((0, 1), (1.5, 2)):
            r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=1000:r=48000:d=8,aformat=channel_layouts=mono,volume=4", "-af",
                                volumen.filtro(self.P, desde, v) + "anull", "-f", "f32le", "-"], capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr.decode())
            x = np.frombuffer(r.stdout, dtype="<f4")
            for t in (0.1, 0.3, 0.7, 1.1, 2.5, 3.5, 5.5, 7):
                rms = np.sqrt((x[int(t * 48000) - 480:int(t * 48000) + 480] ** 2).mean()) * math.sqrt(2) * 2
                quiere = volumen.en(self.P, desde + t * v)
                if quiere > -25:
                    self.assertAlmostEqual(20 * math.log10(rms), quiere, delta=0.7, msg=(desde, v, t))
        x = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=1000:r=48000:d=2", "-af", volumen.filtro([[0, -30]]) + "anull", "-f", "s16le", "-"], capture_output=True).stdout
        self.assertEqual(set(x), {0})

    @unittest.skipUnless(shutil.which("ffmpeg"), "hace falta ffmpeg")
    def test_la_musica_y_un_clip_salen_con_su_volumen(self):
        with tempfile.TemporaryDirectory() as d:
            tono = os.path.join(d, "t.wav")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=1000:r=48000:d=30", tono], check=True)
            def niveles(entrada, cadena, sale, ts):
                r = subprocess.run(["ffmpeg", "-v", "error", *entrada, "-filter_complex", cadena, "-map", sale, "-ac", "1", "-f", "f32le", "-"], capture_output=True)
                self.assertEqual(r.returncode, 0, r.stderr.decode())
                x = np.frombuffer(r.stdout, dtype="<f4")
                n = [20 * math.log10(np.sqrt((x[int(t * 48000):int(t * 48000) + 960] ** 2).mean()) + 1e-9) for t in ts]
                return [round(v - n[0], 1) for v in n]
            r = niveles(["-ss", "5", "-t", "12", "-i", tono], render.cadena_musica(0, 10, puntos=[[4, 0], [5, -12]]), "[mus]", (3, 4.5, 6))
            for a, b in zip(r, (0, -6, -12)):
                self.assertAlmostEqual(a, b, delta=0.4)
            # un clip a cámara rápida: los puntos van en segundos del original (12 → 1 s del montaje)
            c = {"ruta": tono, "entrada_s": 10.0, "velocidad": 2, "volumen_puntos": [[12, 0], [14, -20]]}
            r = niveles(["-ss", "10", "-t", "8", "-i", tono], "[0:a]" + render.correccion_audio(c, 10) + render._sonido_toma(c, 4, 0.05, (0.05, 0.05), 10) + "anull[a]", "[a]", (0.6, 1.5, 3))
            for a, b in zip(r, (0, -10, -20)):
                self.assertAlmostEqual(a, b, delta=0.6)


@unittest.skipUnless(shutil.which("ffmpeg"), "hace falta ffmpeg")
class Guardar(tc.Base):
    def setUp(self):
        super().setUp()
        self.e = cancion(os.path.join(self.tmp.name, "prueba.wav"))
        te.escribir(os.path.join(self.d, "musica.json"), {"canciones": [self.e]})
        te.escribir(os.path.join(self.d, "estudio", "musica.json"), {"segmentos": {
            s: {"cancion": "Prueba", "tramo": {"inicio_s": 0.0, "fin_s": 56.0}, "auto": False} for s in ("s1", "fotos")}})

    def estudio(self, sid="s1"):
        return self.leer("estudio/musica.json")["segmentos"][sid]

    def editar(self, estado=200, **a):
        return self.llamar("editar", estado, **a)

    def linea(self, sid="s1"):
        return next(s for s in self.llamar("linea")["segmentos"] if s["id"] == sid)["musica"]

    def test_duracion_linea_y_deshacer(self):
        antes = self.estudio()
        r = self.editar(accion="musica", sid="s1", cambios={"duracion_s": 40})
        self.assertAlmostEqual(r["cambios"][0]["campos"]["duracion_s"]["despues"], 40, delta=0.2)
        self.assertTrue(self.estudio()["tramo"]["saltos"])
        m = self.linea()
        self.assertAlmostEqual(m["duracion_s"], 40, delta=0.2)
        self.assertTrue(m["a_medida"] and m["audio"].startswith("audio/a medida ") and m["desde_s"] == 0)
        self.assertEqual(len(m["compases"]), 21)
        self.assertTrue(os.path.isfile(os.path.join(self.d, m["audio"])))
        self.assertEqual(self.llamar("picos", audio=m["audio"])["picos"], picos.ruta_de(m["audio"]))
        os.unlink(os.path.join(self.d, m["audio"]))
        self.assertEqual(self.linea()["audio"], m["audio"])                              # si falta, se rehace
        p = next(s for s in self.llamar("proyecto")["segmentos"] if s["id"] == "s1")
        self.assertAlmostEqual(p["duracion_s"], 40, delta=0.2)
        tramo = elecciones.tramo_del_segmento(self.d, "s1")
        self.assertAlmostEqual(render.frames_total(tramo) / render.FPS, 40, delta=0.2)
        self.editar(accion="musica", sid="s1", cambios={"duracion_s": None})
        self.assertEqual(self.estudio(), antes)
        self.llamar("deshacer")
        self.assertTrue(self.estudio()["tramo"]["saltos"])
        self.llamar("deshacer")
        self.assertEqual(self.estudio(), antes)

    def test_a_lo_elegido(self):
        self.editar(accion="musica", sid="s1", cambios={"duracion_s": "clips"})
        r = edicion.comprobar(self.d, "s1")
        self.assertEqual((r["falta_s"], r["sobra_s"]), (0, 0), r)
        self.assertLess(self.linea()["duracion_s"], 20)

    def test_puntos(self):
        self.editar(accion="musica", sid="s1", cambios={"puntos": [[10, 0], [2, -6]]})
        self.assertEqual(self.estudio()["puntos"], [[2.0, -6.0], [10.0, 0.0]])
        self.assertEqual(self.linea()["puntos"], [[2.0, -6.0], [10.0, 0.0]])
        # elegir otro tramo no se los lleva por delante; el resumen que entra en la huella del segmento los trae
        s, r = self.a.llamar("tramo", {"sid": "s1", "cuerpo": {"cancion": "Prueba", "inicio_s": 0, "fin_s": 32, "forzar": True}})
        self.assertEqual(s, 200, r)
        self.assertEqual(self.estudio()["puntos"], [[2.0, -6.0], [10.0, 0.0]])
        self.assertEqual(montaje._resumen_tramo(elecciones.tramo_del_segmento(self.d, "s1"))["puntos"], [[2.0, -6.0], [10.0, 0.0]])
        self.editar(accion="musica", sid="s1", cambios={"puntos": [[2, 0]]})
        self.assertNotIn("puntos", self.estudio())
        self.assertNotIn("puntos", montaje._resumen_tramo(elecciones.tramo_del_segmento(self.d, "s1")))

    def test_puntos_de_un_clip(self):
        ref = edicion.ref_de("s1", self.trozos()[1])
        self.editar(accion="volumen_puntos", refs=[ref], puntos=[[6, -10], [7, 0]])
        self.assertEqual(self.trozos()[1]["volumen_puntos"], [[6.0, -10.0], [7.0, 0.0]])
        self.editar(accion="dividir", refs=[ref], en_s=7)
        self.assertEqual([t.get("volumen_puntos") for t in self.trozos() if t["archivo"] == "B.MP4"], [[[6.0, -10.0], [7.0, 0.0]]] * 2)
        self.editar(accion="volumen_puntos", refs=[ref], puntos=[])
        self.assertEqual(sum("volumen_puntos" in t for t in self.trozos()), 1)

    def test_lo_que_no_vale(self):
        for a in ({"accion": "musica", "sid": "nada", "cambios": {"duracion_s": 30}}, {"accion": "musica", "sid": "s1", "cambios": {}},
                  {"accion": "musica", "sid": "s1", "cambios": {"duracion_s": "mucho"}}, {"accion": "musica", "sid": "s1", "cambios": {"duracion_s": 1}},
                  {"accion": "musica", "sid": "s1", "cambios": {"duracion_s": 99999}}, {"accion": "musica", "sid": "s1", "cambios": {"puntos": [[1, 20]]}},
                  {"accion": "musica", "sid": "s1", "cambios": {"cancion": "x"}}, {"accion": "volumen_puntos", "refs": [], "puntos": [[1, 20]]}):
            self.editar(400, **a)
        self.assertNotIn("saltos", self.estudio()["tramo"])

    def test_se_borran_las_que_nadie_usa_pasados_unos_dias(self):
        self.editar(accion="musica", sid="s1", cambios={"duracion_s": 40})
        carpeta = os.path.join(self.d, ".cache", "musica")
        viejas = [os.path.join(carpeta, "0" * 12 + ".flac"), os.path.join(self.d, "audio", "a medida " + "0" * 12 + ".mp3"), os.path.join(self.d, "audio", "Otra.mp3")]
        for v in viejas:
            with open(v, "wb") as f:
                f.write(b"x")
            os.utime(v, (1, 1))
        for f in os.listdir(carpeta):
            os.utime(os.path.join(carpeta, f), (1, 1))
        self.editar(accion="musica", sid="fotos", cambios={"duracion_s": 24})
        self.assertEqual([os.path.exists(v) for v in viejas], [False, False, True])
        self.assertEqual(len(os.listdir(carpeta)), 2)                                    # la de s1 sigue: se usa

    def test_cli(self):
        def cli(*a):
            r = subprocess.run([sys.executable, "-m", "montador", *a, "--proyecto", self.d, "--json"], capture_output=True, text=True, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            return r.returncode, json.loads(r.stdout or "{}")
        self.assertEqual(cli("segmento", "musica", "s1", "--duracion", "0:40", "--volumen", "0:-6", "10:0")[0], 0)
        self.assertEqual(self.estudio()["puntos"], [[0.0, -6.0], [10.0, 0.0]])
        s, r = cli("linea")
        self.assertTrue(next(x for x in r["segmentos"] if x["id"] == "s1")["musica"]["a_medida"])
        cli("segmento", "musica", "s1", "--duracion", "entera", "--volumen", "ninguno")
        self.assertEqual(self.estudio()["tramo"], {"inicio_s": 0.0, "fin_s": 56.0})
        self.assertEqual(cli("segmento", "musica", "s1", "--duracion", "1:2:3")[0], 2)


if __name__ == "__main__":
    unittest.main()
