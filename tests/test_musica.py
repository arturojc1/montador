import contextlib, importlib.util, io, json, os, shutil, subprocess, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fixtures  # noqa: E402
from montador import musica, proyecto  # noqa: E402

HAY_NUMPY = importlib.util.find_spec("numpy") is not None
SIN_NUMPY = "numpy no está disponible"


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True,
                   stdin=subprocess.DEVNULL, capture_output=True)


def _duracion(ruta):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", ruta],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def _entrada_clics(ruta):
    """La entrada de la canción de clics: analizada si hay numpy; si no, la rejilla que tiene (120 bpm,
    clic cada 0,5 s desde 0), para que los tests de tramo y ajuste no dependan de numpy."""
    if HAY_NUMPY:
        return musica.analizar(ruta)
    dur = fixtures.DUR_CANCION
    return {"cancion": "Canción de prueba", "archivo": os.path.basename(ruta), "ruta": ruta,
            "duracion_s": dur, "bpm": 120.0, "bpm_alternativo": None,
            "pulsos": [round(k * 0.5, 4) for k in range(int(dur / 0.5))],
            "tiempos_compas": 4, "compas_s": 2.0, "fase_compas": 0, "fase_s": 0.0,
            "confianza": 0.9, "energia": [], "estribillo_s": None, "estribillo_auto": None,
            "revisar": False, "bpm_forzado": None, "ajustes": {}}


class TestMusica(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="montador-musica-")
        cls.carpeta = os.path.join(cls.tmp, "Música 'buena'")
        os.makedirs(cls.carpeta)
        cls.cancion = os.path.join(cls.carpeta, fixtures.CANCION)
        fixtures._cancion(cls.cancion)
        cls.entrada = _entrada_clics(cls.cancion)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _compases(self, e):
        return musica.compases(e)

    @unittest.skipUnless(HAY_NUMPY, SIN_NUMPY)
    def test_analizar_detecta_120_bpm(self):
        e = self.entrada
        self.assertAlmostEqual(e["bpm"], 120, delta=1.0)
        self.assertAlmostEqual(e["duracion_s"], fixtures.DUR_CANCION, delta=0.1)
        p = e["pulsos"]
        self.assertGreater(len(p), 35)
        # cada pulso cae en un clic (múltiplo de 0,5 s) a ±30 ms
        for t in p:
            self.assertLess(abs(t - round(t / 0.5) * 0.5), 0.03, t)
        self.assertEqual(e["tiempos_compas"], 4)
        self.assertAlmostEqual(e["compas_s"], 2.0, delta=0.05)
        self.assertIn(e["fase_s"], p)
        self.assertGreaterEqual(e["confianza"], 0.5)
        self.assertFalse(e["revisar"])
        self.assertIsNone(e["bpm_forzado"])
        self.assertTrue(e["energia"] and {"t", "rms"} <= set(e["energia"][0]))
        # canción plana: no hay subida de energía, así que no se inventa un estribillo
        self.assertIsNone(e["estribillo_s"])
        json.dumps(e)  # serializable (sin tipos de numpy)

    def test_tramo_de_compas_a_compas(self):
        e = self.entrada
        bars = self._compases(e)
        t = musica.tramo(e, 3.1, 13.2)
        self.assertIn(t["inicio_s"], bars)
        self.assertIn(t["fin_s"], bars)
        self.assertLessEqual(abs(t["inicio_s"] - 3.1), e["compas_s"] / 2 + 0.05)
        self.assertLessEqual(abs(t["fin_s"] - 13.2), e["compas_s"] / 2 + 0.05)
        self.assertEqual(t["pulsos"][0], 0.0)
        self.assertEqual(t["fase_compas"], 0)
        self.assertAlmostEqual(t["pulsos"][-1], t["fin_s"] - t["inicio_s"], delta=0.03)
        n_compases = (t["fin_s"] - t["inicio_s"]) / e["compas_s"]
        self.assertAlmostEqual(n_compases, round(n_compases), delta=0.05)
        for a, b in zip(t["pulsos"], t["pulsos"][1:]):
            self.assertAlmostEqual(b - a, 0.5, delta=0.04)
        for clave in ("cancion", "archivo", "inicio_s", "fin_s", "bpm", "pulsos", "fase_compas",
                      "estribillo_s", "confianza", "revisar"):
            self.assertIn(clave, t)
        # sin fin: hasta el final de la canción
        entera = musica.tramo(e, 0.0, None)
        self.assertEqual(entera["inicio_s"], bars[0])
        self.assertAlmostEqual(entera["fin_s"], e["duracion_s"], delta=0.01)
        # inicio y fin en el mismo compás: al menos un compás
        corto = musica.tramo(e, 6.1, 6.2)
        self.assertGreater(corto["fin_s"], corto["inicio_s"])

    def test_ajustar_fija_rejilla_y_quita_revisar(self):
        e = dict(self.entrada, revisar=True)
        a = musica.ajustar(e, bpm=100, fase=0.3)
        self.assertTrue(e["revisar"], "no modifica la entrada original")
        self.assertFalse(a["revisar"])
        self.assertEqual(a["bpm_forzado"], 100)
        self.assertEqual(a["bpm"], 100)
        self.assertAlmostEqual(a["fase_s"], 0.3, places=4)
        self.assertEqual(a["pulsos"][0], 0.3)
        for k, t in enumerate(a["pulsos"][:20]):
            self.assertAlmostEqual(t, 0.3 + 0.6 * k, places=3)
        self.assertLessEqual(a["pulsos"][-1], a["duracion_s"])
        self.assertAlmostEqual(a["compas_s"], a["tiempos_compas"] * 0.6, places=4)
        self.assertEqual(a["ajustes"], {"bpm": 100, "fase": 0.3})
        # una fase a mitad de canción ancla igual el compás, y la rejilla se extiende hacia atrás
        b = musica.ajustar(e, bpm=120, fase=9.25)
        self.assertIn(9.25, musica.compases(b))
        self.assertLess(b["pulsos"][0], 0.5)
        self.assertLess(b["fase_s"], b["compas_s"])
        # solo la fase, sin bpm: el compás arranca en el pulso detectado más cercano
        c = musica.ajustar(e, fase=4.52)
        self.assertIn(c["fase_s"], e["pulsos"])
        self.assertIn(min(e["pulsos"], key=lambda x: abs(x - 4.52)), musica.compases(c))
        self.assertEqual(c["pulsos"], e["pulsos"])
        self.assertFalse(c["revisar"])
        with self.assertRaises(ValueError):
            musica.ajustar(e, bpm=-5)

    def test_estribillo_se_ajusta_al_compas(self):
        e = self.entrada
        a = musica.ajustar(e, estribillo=7.3)
        bars = musica.compases(a)
        self.assertIn(a["estribillo_s"], bars)
        self.assertEqual(a["estribillo_s"], min(bars, key=lambda x: abs(x - 7.3)))
        self.assertFalse(a["revisar"])
        # al cambiar la rejilla después, el estribillo se vuelve a llevar al compás nuevo
        b = musica.ajustar(a, bpm=120, fase=0.25)
        self.assertIn(b["estribillo_s"], musica.compases(b))
        self.assertLessEqual(abs(b["estribillo_s"] - 7.3), b["compas_s"] / 2 + 0.01)
        self.assertEqual(b["ajustes"], {"estribillo": 7.3, "bpm": 120, "fase": 0.25})
        # el tramo lo conserva (en segundos de la canción) si cae dentro, y None si no
        self.assertEqual(musica.tramo(b, 0, None)["estribillo_s"], b["estribillo_s"])
        self.assertIsNone(musica.tramo(b, 12, 18)["estribillo_s"])
        # y se puede quitar
        c = musica.ajustar(b, sin_estribillo=True)
        self.assertIsNone(c["estribillo_s"])
        with self.assertRaises(ValueError):
            musica.ajustar(e, estribillo=999)

    @unittest.skipUnless(HAY_NUMPY, SIN_NUMPY)
    def test_rejilla_dudosa_marca_revisar(self):
        ruido = os.path.join(self.tmp, "ruido blanco.wav")
        _ffmpeg("-f", "lavfi", "-i", "anoisesrc=color=white:amplitude=0.4:duration=20:seed=7:sample_rate=44100",
                "-c:a", "pcm_s16le", ruido)
        e = musica.analizar(ruido)
        self.assertLess(e["confianza"], 0.5)
        self.assertTrue(e["revisar"])
        # aguas abajo no se rompe nada: hay rejilla, tramo y metrónomo, y se corrige con ajustar
        t = musica.tramo(e, 2.0, 12.0)
        self.assertGreater(t["fin_s"], t["inicio_s"])
        a = musica.ajustar(e, bpm=100, fase=0.5)
        self.assertFalse(a["revisar"])

    @unittest.skipUnless(HAY_NUMPY, SIN_NUMPY)
    def test_estribillo_detectado_en_la_subida(self):
        # 12 s de clics flojos y 18 s fuertes: el «estribillo» empieza en la subida, en un compás
        ruta = os.path.join(self.tmp, "subida.wav")
        clic = "if(lt(mod(t\\,0.5)\\,0.03)\\,0.8*sin(2*PI*1500*t)\\,0)"
        _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:sample_rate=44100:duration=30",
                "-f", "lavfi", "-i", f"aevalsrc={clic}:s=44100:d=30",
                "-filter_complex", "[0][1]amix=inputs=2:normalize=0,volume='if(lt(t,12),0.08,0.8)':eval=frame",
                "-c:a", "pcm_s16le", ruta)
        e = musica.analizar(ruta)
        self.assertIsNotNone(e["estribillo_s"])
        self.assertIn(e["estribillo_s"], musica.compases(e))
        self.assertAlmostEqual(e["estribillo_s"], 12.0, delta=e["compas_s"] / 2 + 0.05)
        self.assertEqual(e["estribillo_auto"], e["estribillo_s"])

    def test_metronomo_genera_mp3(self):
        salida = os.path.join(self.tmp, "comprobación 'clics'.mp3")
        musica.metronomo(self.entrada, 2.0, 10.0, salida)
        self.assertTrue(os.path.exists(salida))
        self.assertAlmostEqual(_duracion(salida), 8.0, delta=0.15)
        self.assertEqual([n for n in os.listdir(self.tmp) if n.endswith(".tmp")], [])

    @unittest.skipUnless(HAY_NUMPY, SIN_NUMPY)
    def test_cli_analizar_y_ajustar(self):
        from montador import __main__ as cli
        material = os.path.join(self.tmp, "Material")
        os.makedirs(material, exist_ok=True)
        d = proyecto.nuevo("Prueba música", [material], carpetas_musica=[self.carpeta])
        antes = {n: os.stat(os.path.join(self.carpeta, n)).st_mtime_ns for n in os.listdir(self.carpeta)}
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["musica", "analizar", "--proyecto", d]), 0)
        datos = musica.cargar(d)
        self.assertEqual(len(datos), 1)
        e = datos[0]
        self.assertEqual(e["cancion"], "Canción de prueba")
        audio = os.path.join(d, e["audio"])
        self.assertTrue(e["audio"].startswith("audio/") and os.path.exists(audio))
        self.assertAlmostEqual(_duracion(audio), fixtures.DUR_CANCION, delta=0.2)
        despues = {n: os.stat(os.path.join(self.carpeta, n)).st_mtime_ns for n in os.listdir(self.carpeta)}
        self.assertEqual(antes, despues, "no toca las canciones originales")
        # ajustar desde el CLI, por nombre con tilde
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["musica", "ajustar", "Canción de prueba", "--proyecto", d,
                                       "--bpm", "120", "--fase", "0.0", "--estribillo", "8.3"]), 0)
        a = musica.cargar(d)[0]
        self.assertEqual(a["bpm_forzado"], 120)
        self.assertEqual(a["estribillo_s"], 8.0)
        self.assertFalse(a["revisar"])
        # repetir el análisis no rehace la copia ni pierde lo ajustado a mano
        m_audio = os.stat(audio).st_mtime_ns
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["musica", "analizar", "--proyecto", d]), 0)
        r = musica.cargar(d)
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["bpm_forzado"], 120)
        self.assertEqual(r[0]["estribillo_s"], 8.0)
        self.assertEqual(os.stat(audio).st_mtime_ns, m_audio)
        # forzando el reanálisis, los ajustes se vuelven a aplicar
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["musica", "analizar", "--proyecto", d, "--rehacer"]), 0)
        r = musica.cargar(d)[0]
        self.assertEqual((r["bpm_forzado"], r["estribillo_s"], r["revisar"]), (120, 8.0, False))
        # una canción que no existe: error claro
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["musica", "ajustar", "No existe", "--proyecto", d, "--bpm", "90"]), 1)
        self.assertIn("No existe", err.getvalue())


if __name__ == "__main__":
    unittest.main()
