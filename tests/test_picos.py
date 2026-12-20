import os, shutil, struct, subprocess, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fixtures  # noqa: E402
from montador import api, musica, picos, proyecto  # noqa: E402


def _audio_sintetico(ruta):
    """1 s de seno a plena escala, 1 s de silencio, 0,5 s de seno (2,5 s en total), como mp3."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "aevalsrc='if(between(t,1,2),0,0.9*sin(2*PI*440*t))':d=2.5:s=44100",
                    "-c:a", "libmp3lame", "-b:a", "128k", ruta],
                   check=True, stdin=subprocess.DEVNULL, capture_output=True)


def _leer(ruta):
    with open(ruta, "rb") as f:
        datos = f.read()
    cab = struct.unpack("<HI", datos[6:12])
    return datos[:6], cab, list(struct.unpack(f"{len(datos) - 12}b", datos[12:]))


class TestPicos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="montador-picos-")
        cls.mp3 = os.path.join(cls.tmp, "s.mp3")
        _audio_sintetico(cls.mp3)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_formato_y_valores(self):
        destino = os.path.join(self.tmp, "s.picos")
        picos.generar(self.mp3, destino)
        magia, (por_s, n), v = _leer(destino)
        self.assertEqual(magia, b"PICOS1")
        self.assertEqual(por_s, 200)
        self.assertAlmostEqual(n, 2.5 * 200, delta=12)          # el mp3 añade algo de relleno
        self.assertEqual(len(v), 2 * n)
        mins, maxs = v[0::2], v[1::2]
        self.assertTrue(all(a <= b for a, b in zip(mins, maxs)))
        self.assertGreater(max(maxs), 120)                       # el seno llega cerca de +127
        self.assertLess(min(mins), -120)
        silencio = range(int(1.1 * 200), int(1.9 * 200))
        self.assertTrue(all(abs(mins[k]) <= 3 and abs(maxs[k]) <= 3 for k in silencio))
        sonido = range(int(0.2 * 200), int(0.8 * 200))
        self.assertTrue(all(maxs[k] > 100 and mins[k] < -100 for k in sonido))
        self.assertEqual([f for f in os.listdir(self.tmp) if f.endswith(".tmp")], [])

    def test_audio_ilegible_falla_sin_dejar_fichero(self):
        malo = os.path.join(self.tmp, "malo.mp3")
        with open(malo, "wb") as f:
            f.write(b"no es audio")
        destino = os.path.join(self.tmp, "malo.picos")
        with self.assertRaises(RuntimeError):
            picos.generar(malo, destino)
        self.assertFalse(os.path.exists(destino))

    def test_ruta_de_picos(self):
        self.assertEqual(picos.ruta_de("audio/Canción (2).mp3"), "audio/Canción (2).picos")


class TestOpPicos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp(prefix="montador-op-picos-")
        cls.mp3 = os.path.join(cls.base, "s.mp3")
        _audio_sintetico(cls.mp3)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def setUp(self):
        material = os.path.join(self.base, "Material")
        os.makedirs(material, exist_ok=True)
        self.d = proyecto.nuevo("Picos", [material], carpetas_musica=[])
        os.makedirs(os.path.join(self.d, "audio"), exist_ok=True)
        shutil.copy(self.mp3, os.path.join(self.d, "audio", "S.mp3"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.api = api.Api(self.d)

    def test_genera_si_falta_y_no_regenera(self):
        est, cuerpo = self.api.llamar("picos", {"audio": "audio/S.mp3"})
        self.assertEqual((est, cuerpo), (200, {"picos": "audio/S.picos"}))
        destino = os.path.join(self.d, "audio", "S.picos")
        self.assertTrue(os.path.isfile(destino))
        with mock.patch.object(picos, "generar", side_effect=AssertionError("no debía regenerar")):
            self.assertEqual(self.api.llamar("picos", {"audio": "audio/S.mp3"})[0], 200)

    def test_rechaza_rutas_fuera_de_audio(self):
        for a in ("../S.mp3", "audio/../proyecto.json", "proyecto.json", "audio/sub/S.mp3", "/etc/passwd",
                  "audio/NoExiste.mp3", "audio/S.wav", None, 3):
            est, cuerpo = self.api.llamar("picos", {"audio": a})
            self.assertEqual(est, 404, a)
            self.assertIn("errores", cuerpo)

    def test_audio_roto_da_error_de_api(self):
        with open(os.path.join(self.d, "audio", "R.mp3"), "wb") as f:
            f.write(b"basura")
        est, cuerpo = self.api.llamar("picos", {"audio": "audio/R.mp3"})
        self.assertEqual(est, 422)
        self.assertIn("errores", cuerpo)


if __name__ == "__main__":
    unittest.main()
