import contextlib, importlib.util, io, json, os, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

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
        self.assertEqual(entera["fin_s"], bars[-1], "sin fin: hasta el último inicio de compás")
        self.assertEqual((len(entera["pulsos"]) - 1) % entera["tiempos_compas"], 0)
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
        # al cambiar la rejilla después, el estribillo se vuelve a llevar al compás nuevo
        b = musica.ajustar(a, bpm=120, fase=0.25)
        self.assertIn(b["estribillo_s"], musica.compases(b))
        self.assertLessEqual(abs(b["estribillo_s"] - 7.3), b["compas_s"] / 2 + 0.01)
        self.assertEqual(b["ajustes"], {"estribillo": 7.3, "bpm": 120, "fase": 0.25})
        # el tramo lo conserva (en segundos de la canción) si cae dentro, y None si no
        self.assertEqual(musica.tramo(b, 0, 18)["estribillo_s"], b["estribillo_s"])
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

    def test_revisar_solo_se_quita_con_la_rejilla(self):
        e = dict(self.entrada, revisar=True, ajustes={})
        for kw in ({"estribillo": 7.3}, {"sin_estribillo": True}, {"tiempos": 3}):
            self.assertTrue(musica.ajustar(e, **kw)["revisar"], kw)
        self.assertFalse(musica.ajustar(e, fase=4.0)["revisar"])
        self.assertFalse(musica.ajustar(e, bpm=120)["revisar"])
        confirmada = musica.ajustar(e)          # sin nada: rejilla comprobada de oído
        self.assertFalse(confirmada["revisar"])
        self.assertTrue(confirmada["ajustes"]["confirmado"])
        # al reanalizar se reaplica igual: el estribillo solo no la da por buena; la confirmación sí
        self.assertTrue(musica.reaplicar(dict(e), {"estribillo": 7.3})["revisar"])
        r = musica.reaplicar(dict(e), {"estribillo": 7.3, "confirmado": True})
        self.assertFalse(r["revisar"])
        self.assertEqual(r["ajustes"], {"estribillo": 7.3, "confirmado": True})

    def test_tiempos_por_compas_editable(self):
        e = self.entrada
        a = musica.ajustar(e, tiempos=3, fase=1.0)
        self.assertEqual(a["tiempos_compas"], 3)
        self.assertAlmostEqual(a["compas_s"], 1.5, delta=0.02)
        bars = musica.compases(a)
        self.assertIn(1.0 if 1.0 in e["pulsos"] else min(e["pulsos"], key=lambda x: abs(x - 1)), bars)
        for x, y in zip(bars, bars[1:]):
            self.assertAlmostEqual(y - x, 1.5, delta=0.05)
        t = musica.tramo(a, 2.4, 11.0)
        self.assertEqual(t["tiempos_compas"], 3)
        self.assertIn(t["inicio_s"], bars)
        self.assertIn(t["fin_s"], bars)
        self.assertEqual((len(t["pulsos"]) - 1) % 3, 0)
        self.assertEqual(a["ajustes"]["tiempos"], 3)
        # sobrevive a un bpm forzado posterior
        b = musica.ajustar(a, bpm=120, fase=0.5)
        self.assertEqual(b["tiempos_compas"], 3)
        self.assertAlmostEqual(b["compas_s"], 1.5, places=4)
        with self.assertRaises(ValueError):
            musica.ajustar(e, tiempos=1)

    @unittest.skipUnless(HAY_NUMPY, SIN_NUMPY)
    def test_compas_de_4_pulsos_a_90_bpm(self):
        ruta = os.path.join(self.tmp, "clics 90.wav")
        clic = "if(lt(mod(t\\,2/3)\\,0.03)\\,0.8*sin(2*PI*1500*t)\\,0)"
        _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:sample_rate=44100:duration=24",
                "-f", "lavfi", "-i", f"aevalsrc={clic}:s=44100:d=24",
                "-filter_complex", "[0][1]amix=inputs=2:normalize=0,volume=0.7", "-c:a", "pcm_s16le", ruta)
        e = musica.analizar(ruta)
        self.assertAlmostEqual(e["bpm"], 90, delta=1.0)
        self.assertEqual(e["tiempos_compas"], 4)
        self.assertAlmostEqual(e["compas_s"], 8 / 3, delta=0.05)


def _analizar_falso(ruta):
    """Sustituto de musica.analizar sin numpy: la rejilla de la canción de clics."""
    e = {"cancion": os.path.splitext(os.path.basename(ruta))[0], "archivo": os.path.basename(ruta),
         "ruta": os.path.abspath(ruta), "huella": musica._huella(ruta),
         "version_analisis": musica.VERSION_ANALISIS, "duracion_s": fixtures.DUR_CANCION,
         "bpm": 120.0, "bpm_alternativo": None,
         "pulsos": [round(k * 0.5, 4) for k in range(int(fixtures.DUR_CANCION / 0.5))],
         "tiempos_compas": 4, "compas_s": 2.0, "fase_compas": 0, "fase_s": 0.0, "confianza": 0.3,
         "energia": [], "estribillo_s": None, "estribillo_auto": None, "revisar": True,
         "bpm_forzado": None, "ajustes": {}}
    return e


class TestMusicaProyecto(unittest.TestCase):
    """musica.json en el proyecto (con analizar sustituido: no necesita numpy)."""

    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp(prefix="montador-musica-proy-")
        cls.wav = os.path.join(cls.base, "clics.wav")
        fixtures._cancion(cls.wav)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir=self.base)
        self.material = os.path.join(self.tmp, "Material")
        os.makedirs(self.material)
        p = mock.patch.object(musica, "analizar", side_effect=_analizar_falso)
        self.analizar = p.start()
        self.addCleanup(p.stop)

    def _carpeta(self, nombre, *canciones):
        c = os.path.join(self.tmp, nombre)
        os.makedirs(c, exist_ok=True)
        for n in canciones:
            shutil.copy2(self.wav, os.path.join(c, n))
        return c

    def _cli(self, *args):
        from montador import __main__ as cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(list(args)), 0)
        return out.getvalue()

    def test_carpeta_de_musica_ausente_conserva_sus_canciones(self):
        a = self._carpeta("Música A", "Canción de prueba.wav")
        b = self._carpeta("Música B", "Otra.wav")
        d = proyecto.nuevo("Ausente", [self.material], carpetas_musica=[a, b])
        self._cli("musica", "analizar", "--proyecto", d)
        self._cli("musica", "ajustar", "Otra", "--proyecto", d, "--bpm", "100", "--estribillo", "6")
        fuera = b + " (desconectado)"
        os.rename(b, fuera)
        salida = self._cli("musica", "analizar", "--proyecto", d)
        self.assertIn("AVISO", salida)
        self.assertIn("no existe la carpeta de música", salida)
        canc = {c["cancion"]: c for c in musica.cargar(d)}
        self.assertEqual(set(canc), {"Canción de prueba", "Otra"})
        self.assertTrue(canc["Otra"]["ausente"])
        self.assertEqual(canc["Otra"]["ajustes"], {"bpm": 100, "estribillo": 6.0})
        self.assertNotIn("ausente", canc["Canción de prueba"])
        # y vuelve: deja de estar ausente y conserva lo ajustado
        os.rename(fuera, b)
        self._cli("musica", "analizar", "--proyecto", d)
        canc = {c["cancion"]: c for c in musica.cargar(d)}
        self.assertNotIn("ausente", canc["Otra"])
        self.assertEqual(canc["Otra"]["bpm_forzado"], 100)

    # --- ajustes concurrentes durante un análisis largo (la fusión final de analizar_proyecto) ---

    def _proyecto_concurrente(self):
        a = self._carpeta("Música A", "Canción de prueba.wav", "Otra.wav", "Tercera.wav")
        d = proyecto.nuevo("Concurrente", [self.material], carpetas_musica=[a])
        musica.analizar_proyecto(d)
        return a, d

    def _canc(self, d):
        return {c["cancion"]: c for c in musica.cargar(d)}

    def _a_mitad(self, d, nombre, **kw):
        """Un callback de progreso que, la primera vez que se le llama, ajusta `nombre` como si fuera el estudio."""
        hecho = []

        def progreso(msg):
            if not hecho:
                hecho.append(msg)
                musica.ajustar_en_proyecto(d, nombre, **kw)
        return progreso

    def test_analisis_concurrente_cancion_reanalizada_conserva_el_ajuste(self):
        a, d = self._proyecto_concurrente()
        musica.analizar_proyecto(d, rehacer=True, progreso=self._a_mitad(d, "Tercera", estribillo=6))
        t = self._canc(d)["Tercera"]
        self.assertEqual(t["ajustes"], {"estribillo": 6.0})
        self.assertEqual(t["estribillo_s"], 6.0)

    def test_analisis_concurrente_cancion_vigente_conserva_el_ajuste(self):
        a, d = self._proyecto_concurrente()
        ruta = os.path.join(a, "Tercera.wav")           # solo esta cambia: se reanaliza; «Otra» queda vigente
        os.utime(ruta, (1_700_000_000, 1_700_000_000))
        self.analizar.reset_mock()
        musica.analizar_proyecto(d, progreso=self._a_mitad(d, "Otra", bpm=100))
        self.assertEqual([c.args[0] for c in self.analizar.call_args_list], [ruta])
        o = self._canc(d)["Otra"]
        self.assertEqual(o["ajustes"], {"bpm": 100.0})
        self.assertEqual(o["bpm_forzado"], 100.0)

    def test_analisis_sin_concurrencia_queda_igual(self):
        a, d = self._proyecto_concurrente()
        antes = self._canc(d)
        musica.analizar_proyecto(d, rehacer=True, progreso=lambda m: None)
        self.assertEqual(self._canc(d), antes)

    def test_analisis_concurrente_cancion_cuyo_analisis_falla_conserva_el_ajuste(self):
        a, d = self._proyecto_concurrente()

        def falla(ruta):
            if "Otra" in ruta:
                raise RuntimeError("no se pudo analizar")
            return _analizar_falso(ruta)
        self.analizar.side_effect = falla
        _, errores, _ = musica.analizar_proyecto(d, rehacer=True, progreso=self._a_mitad(d, "Otra", estribillo=4))
        self.assertEqual([os.path.basename(r) for r, _ in errores], ["Otra.wav"])
        o = self._canc(d)["Otra"]
        self.assertEqual(o["ajustes"], {"estribillo": 4.0})
        self.assertEqual(o["estribillo_s"], 4.0)

    def test_analisis_concurrente_cancion_ausente_conserva_el_ajuste_y_sigue_ausente(self):
        a = self._carpeta("Música A", "Canción de prueba.wav", "Tercera.wav")
        b = self._carpeta("Música B", "Otra.wav")
        d = proyecto.nuevo("Ausente concurrente", [self.material], carpetas_musica=[a, b])
        musica.analizar_proyecto(d)
        fuera = b + " (desconectado)"
        os.rename(b, fuera)
        musica.analizar_proyecto(d, rehacer=True, progreso=self._a_mitad(d, "Otra", estribillo=4))
        o = self._canc(d)["Otra"]
        self.assertEqual(o["ajustes"], {"estribillo": 4.0})
        self.assertTrue(o["ausente"])

    def test_dos_canciones_con_el_mismo_nombre_tienen_copias_distintas(self):
        a = self._carpeta("Música A", "Canción de prueba.wav")
        c = self._carpeta("Música C", "Canción de prueba.wav")
        d = proyecto.nuevo("Mismo nombre", [self.material], carpetas_musica=[a, c])
        self._cli("musica", "analizar", "--proyecto", d)
        canc = musica.cargar(d)
        audios = [x["audio"] for x in canc]
        self.assertEqual(len(set(audios)), 2, audios)
        for x in audios:
            self.assertTrue(os.path.exists(os.path.join(d, x)))
        # repetir no cambia los nombres ni crea más copias
        self._cli("musica", "analizar", "--proyecto", d, "--rehacer")
        self.assertEqual([x["audio"] for x in musica.cargar(d)], audios)
        self.assertEqual(len(os.listdir(os.path.join(d, "audio"))), 4)       # dos copias mp3 y sus dos .picos

    @unittest.skipUnless(HAY_NUMPY, SIN_NUMPY)
    def test_analizar_deja_los_picos_junto_a_la_copia(self):
        a = self._carpeta("Música A", "Canción de prueba.wav")
        d = proyecto.nuevo("Picos", [self.material], carpetas_musica=[a])
        self._cli("musica", "analizar", "--proyecto", d)
        audio = musica.cargar(d)[0]["audio"]
        picos = os.path.join(d, os.path.splitext(audio)[0] + ".picos")
        self.assertTrue(os.path.isfile(picos), os.listdir(os.path.join(d, "audio")))
        with open(picos, "rb") as f:
            self.assertEqual(f.read(6), b"PICOS1")

    def test_fallo_de_picos_es_un_aviso_no_un_error(self):
        a = self._carpeta("Música A", "Canción de prueba.wav")
        d = proyecto.nuevo("Sin picos", [self.material], carpetas_musica=[a])
        with mock.patch.object(musica.picos, "generar", side_effect=ValueError("roto")):
            canc, errores, avisos = musica.analizar_proyecto(d)
        self.assertEqual((len(canc), errores), (1, []))
        self.assertTrue(any("picos" in x for x in avisos), avisos)

    def test_carpeta_movida_conserva_los_ajustes(self):
        a = self._carpeta("Música A", "Canción de prueba.wav")
        d = proyecto.nuevo("Movida", [self.material], carpetas_musica=[a])
        self._cli("musica", "analizar", "--proyecto", d)
        self._cli("musica", "ajustar", "Canción de prueba", "--proyecto", d, "--estribillo", "8.3")
        nueva = os.path.join(self.tmp, "Música movida")
        shutil.move(a, nueva)
        p = proyecto.cargar(d)
        p["carpetas_musica"] = [nueva]
        proyecto.guardar(d, p)
        self.analizar.reset_mock()
        self._cli("musica", "analizar", "--proyecto", d)
        canc = musica.cargar(d)
        self.assertEqual(len(canc), 1)
        self.assertEqual(canc[0]["ruta"], os.path.join(nueva, "Canción de prueba.wav"))
        self.assertEqual(canc[0]["estribillo_s"], 8.0)
        self.assertEqual(canc[0]["ajustes"], {"estribillo": 8.3})
        self.analizar.assert_not_called()   # misma huella: no se reanaliza


    def test_confirmado_se_pierde_si_cambia_el_fichero(self):
        a = self._carpeta("Música A", "Canción de prueba.wav")
        d = proyecto.nuevo("Huella", [self.material], carpetas_musica=[a])
        self._cli("musica", "analizar", "--proyecto", d)
        self.assertTrue(musica.cargar(d)[0]["revisar"])
        e = musica.ajustar_en_proyecto(d, "Canción de prueba")        # comprobada de oído
        self.assertFalse(e["revisar"])
        self.assertEqual(e["ajustes"]["huella_confirmado"], e["huella"])
        # reanalizar el mismo fichero conserva la confirmación
        self._cli("musica", "analizar", "--proyecto", d, "--rehacer")
        r = musica.cargar(d)[0]
        self.assertFalse(r["revisar"])
        self.assertTrue(r["ajustes"]["confirmado"])
        # otro fichero con el mismo nombre: la confirmación ya no vale y vuelve `revisar`
        ruta = os.path.join(a, "Canción de prueba.wav")
        with open(ruta, "ab") as f:
            f.write(b"\0" * 4096)
        os.utime(ruta, (1_700_000_000, 1_700_000_000))
        self._cli("musica", "analizar", "--proyecto", d)
        r = musica.cargar(d)[0]
        self.assertTrue(r["revisar"])
        self.assertNotIn("confirmado", r["ajustes"])
        self.assertNotIn("huella_confirmado", r["ajustes"])

    def test_canciones_de_salta_proyectos_ocultas_y_audio_propio(self):
        m = self._carpeta("Música", "buena.wav")
        for sub in ("montaje", ".oculta", "Proyecto/audio", "Proyecto/previas", "Proyecto/otras"):
            os.makedirs(os.path.join(m, sub), exist_ok=True)
            shutil.copy2(self.wav, os.path.join(m, sub, "x.wav"))
        with open(os.path.join(m, "montaje", "proyecto.json"), "w") as f:
            f.write("{}")
        rel = lambda rs: sorted(os.path.relpath(r, m) for r in rs)
        self.assertEqual(rel(musica.canciones_de([m], os.path.join(m, "Proyecto"))),
                         ["Proyecto/otras/x.wav", "buena.wav"])
        self.assertEqual(rel(musica.canciones_de([m])),
                         ["Proyecto/audio/x.wav", "Proyecto/otras/x.wav", "Proyecto/previas/x.wav", "buena.wav"])


if __name__ == "__main__":
    unittest.main()
