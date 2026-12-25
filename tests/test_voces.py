import json, os, shutil, subprocess, sys, tempfile, time, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from montador import proyecto, transcribe, voces  # noqa: E402

HAY_MODELO = voces.python_de_voces() is not None and os.path.isdir(os.path.expanduser(
    "~/.cache/huggingface/hub/models--" + voces.MODELO.replace("/", "--")))


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True,
                   stdin=subprocess.DEVNULL, capture_output=True)


def _seno(ruta, dur=3.0):
    _ffmpeg("-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={dur}",
            "-c:a", "pcm_s16le", ruta)


def _entrada(ruta, ident, dur=3.0, **extra):
    e = {"id": ident, "archivo": os.path.basename(ruta), "ruta": ruta, "tipo": "video",
         "duracion_s": dur, "audio": True, "dia": 1, "fecha": "2026-11-10T10:00:00",
         "problemas": [], "problemas_auto": []}
    e.update(extra)
    return e


def _palabras(texto, inicio=0.0, cada=0.5, prob=0.9):
    return [{"inicio_s": round(inicio + i * cada, 2), "fin_s": round(inicio + (i + 1) * cada, 2), "palabra": p,
             "prob": prob} for i, p in enumerate(texto.split())]


class MotorFalso:
    """Imita a voces.Motor: cuenta las llamadas y apunta el idioma."""

    def __init__(self):
        self.llamadas, self.cerrado = [], False

    def transcribir(self, ruta, idioma):
        self.llamadas.append(idioma)
        if os.path.basename(ruta) == "roto.mp4":
            raise RuntimeError("ffmpeg no pudo extraer el audio (moov atom not found)")
        return _palabras("¡Qué bonito es esto!")

    def cerrar(self):
        self.cerrado = True


# Un «transcribe.py» de mentira para probar el diálogo entre los dos procesos sin cargar ningún modelo.
PROCESO_FALSO = """
import json, sys
modo = sys.argv[1]
if modo == "sin-modelo":
    print(json.dumps({"error": "OSError: no está en la caché"}), flush=True); sys.exit()
print(json.dumps({"listo": "cpu"}), flush=True)
for linea in sys.stdin:
    p = json.loads(linea)
    if modo == "se-cae":
        sys.stderr.write("ruido\\nKilled por falta de memoria\\n"); sys.exit(9)
    if "malo" in p["ruta"]:
        print(json.dumps({"error": "ffmpeg no pudo extraer el audio"}), flush=True); continue
    print(json.dumps({"palabras": [{"inicio_s": 0, "fin_s": 2.5, "palabra": p["idioma"], "prob": 0.9}]}), flush=True)
"""


def _trans(ident, segmentos):
    return {"id": ident, "archivo": ident + ".mp4", "ruta": f"/x/{ident}.mp4",
            "segmentos": [dict(s, palabras=[]) for s in segmentos]}


def _seg(inicio, fin, texto, confianza=0.9, sin_voz=0.05):
    return {"inicio_s": inicio, "fin_s": fin, "texto": texto, "confianza": confianza,
            "prob_sin_voz": sin_voz}


class TestFrases(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_frases_puntua_y_filtra(self):
        catalogo = [{"id": "a", "archivo": "a.mp4", "ruta": "/x/a.mp4", "dia": 1,
                     "fecha": "2026-11-10T10:00:00"},
                    {"id": "b", "archivo": "b.mp4", "ruta": "/x/b.mp4", "dia": 2,
                     "fecha": "2026-11-11T10:00:00"}]
        trans = [
            _trans("a", [_seg(0.0, 0.5, "Hola tú"),                       # muy corta: fuera
                         _seg(1.0, 41.0, "Una frase larguísima " * 20),   # 40 s: fuera
                         _seg(42.0, 46.0, "Mira qué vista tenemos aquí"),
                         _seg(50.0, 54.0, "¡Mira qué vista tenemos aquí!")]),
            _trans("b", [_seg(0.0, 3.0, "¿Dónde está el tren?"),
                         _seg(4.0, 7.0, "ja ja ja ja ja"),
                         _seg(8.0, 11.0, "nada que decir aquí", sin_voz=0.9)]),  # no es voz
        ]
        res = voces.frases(trans, catalogo, d=self.d)
        textos = [f["texto"] for f in res]
        self.assertNotIn("Hola tú", textos)
        self.assertFalse(any(t.startswith("Una frase larguísima") for t in textos))
        self.assertNotIn("nada que decir aquí", textos)
        for f in res:
            self.assertTrue(2.0 <= f["fin_s"] - f["inicio_s"] <= 15.0)
            for k in ("id", "archivo", "ruta", "inicio_s", "fin_s", "texto", "puntuacion"):
                self.assertIn(k, f)
            self.assertTrue(0.0 <= f["puntuacion"] <= 1.0)
        por_texto = {f["texto"]: f for f in res}
        self.assertGreater(por_texto["¡Mira qué vista tenemos aquí!"]["puntuacion"],
                           por_texto["Mira qué vista tenemos aquí"]["puntuacion"])
        self.assertIn("¿Dónde está el tren?", por_texto)
        self.assertGreater(por_texto["ja ja ja ja ja"]["puntuacion"],
                           por_texto["Mira qué vista tenemos aquí"]["puntuacion"])
        self.assertEqual(por_texto["¿Dónde está el tren?"]["dia"], 2)
        # frases.json en la raíz del proyecto, con las mismas frases.
        with open(os.path.join(self.d, "frases.json"), encoding="utf-8") as f:
            guardado = json.load(f)
        self.assertEqual([x["id"] for x in guardado["frases"]], [x["id"] for x in res])

    def test_frases_conserva_lo_anotado(self):
        catalogo = [{"id": "a", "archivo": "a.mp4", "ruta": "/x/a.mp4", "dia": 1,
                     "fecha": "2026-11-10T10:00:00"}]
        trans = [_trans("a", [_seg(2.0, 5.0, "¡Qué frío hace hoy!")])]
        res = voces.frases(trans, catalogo, d=self.d)
        datos = voces.cargar_frases(self.d)
        datos[0]["estado"] = "descartada"
        voces.guardar_frases(self.d, datos)
        res2 = voces.frases(trans, catalogo, d=self.d)
        self.assertEqual(len(res2), len(res))
        self.assertEqual(res2[0]["estado"], "descartada")


    def test_frases_conserva_los_limites_del_autor(self):
        catalogo = [{"id": "a", "archivo": "a.mp4", "ruta": "/x/a.mp4", "dia": 1,
                     "fecha": "2026-11-10T10:00:00"}]
        trans = [_trans("a", [_seg(2.0, 5.0, "¡Qué frío hace hoy!")])]
        voces.frases(trans, catalogo, d=self.d)
        datos = voces.cargar_frases(self.d)
        datos[0].update(estado="elegida", inicio_s=2.2, fin_s=4.5, inicio_autor_s=2.2, fin_autor_s=4.5)
        voces.guardar_frases(self.d, datos)
        res = voces.frases(trans, catalogo, d=self.d)
        self.assertEqual((res[0]["estado"], res[0]["inicio_s"], res[0]["fin_s"]), ("elegida", 2.2, 4.5))
        self.assertEqual(voces.cargar_frases(self.d)[0]["fin_s"], 4.5)

    def test_lo_marcado_pasa_a_la_frase_que_ocupa_su_sitio(self):
        # Al cambiar de modelo los cortes se mueven un poco y con ellos el id: lo que eligió el autor no se pierde.
        cat = [{"id": "a", "archivo": "a.mp4", "ruta": "/x/a.mp4", "dia": 1, "fecha": "2026-11-10T10:00:00"}]
        voces.frases([_trans("a", [_seg(2.0, 5.0, "Que frío hace hoy"), _seg(10.0, 13.0, "Vamos ya para casa"),
                                   _seg(30.0, 33.0, "Esto lo quiero")])], cat, d=self.d)
        datos = voces.cargar_frases(self.d)
        datos[0].update(estado="elegida", inicio_s=2.5, fin_s=4.5, inicio_autor_s=2.5, fin_autor_s=4.5,
                        inicio_auto_s=2.0, fin_auto_s=5.0)
        datos[1]["estado"] = "descartada"
        datos[2]["estado"] = "elegida"
        voces.guardar_frases(self.d, datos)
        res = voces.frases([_trans("a", [_seg(2.2, 5.1, "¡Qué frío hace hoy!"), _seg(9.8, 13.2, "Vámonos ya para casa."),
                                         _seg(20.0, 23.0, "Una frase nueva aquí")])], cat, d=self.d)
        self.assertEqual([(f["texto"], f.get("estado"), f["inicio_s"]) for f in res],
                         [("¡Qué frío hace hoy!", "elegida", 2.5), ("Vámonos ya para casa.", "descartada", 9.8),
                          ("Una frase nueva aquí", None, 20.0), ("Esto lo quiero", "elegida", 30.0)])
        self.assertEqual((res[0]["inicio_auto_s"], res[0]["fin_auto_s"]), (2.2, 5.1))

    def test_frases_conserva_las_de_un_original_ausente(self):
        cat = [{"id": "a", "archivo": "a.mp4", "ruta": "/no/existe/a.mp4", "dia": 1,
                "fecha": "2026-11-10T10:00:00"},
               {"id": "b", "archivo": "b.mp4", "ruta": "/no/existe/b.mp4", "dia": 1,
                "fecha": "2026-11-10T11:00:00"}]
        trans = [_trans("a", [_seg(2.0, 5.0, "¡Qué frío hace hoy!")]),
                 _trans("b", [_seg(1.0, 4.0, "Vamos a por el tren")])]
        trans[0]["ruta"], trans[1]["ruta"] = cat[0]["ruta"], cat[1]["ruta"]
        voces.frases(trans, cat, d=self.d)
        datos = voces.cargar_frases(self.d)
        for f in datos:
            f["estado"] = "elegida" if f["entrada"] == "a" else "descartada"
        voces.guardar_frases(self.d, datos)
        # El disco no está: «a» sigue en el catálogo como ausente; «b» ni está, pero tenía anotación.
        cat2 = [dict(cat[0], ausente=True)]
        res = voces.frases([], cat2, d=self.d)
        por_entrada = {f["entrada"]: f for f in res}
        self.assertEqual(por_entrada["a"]["estado"], "elegida")
        self.assertEqual(por_entrada["b"]["estado"], "descartada")
        self.assertTrue(por_entrada["a"]["ausente"])
        self.assertEqual(len(voces.cargar_frases(self.d)), 2)
        # Vuelve el disco: se regeneran sin «ausente» y con el estado.
        res = voces.frases(trans, cat, d=self.d)
        self.assertEqual({f["entrada"]: f["estado"] for f in res}, {"a": "elegida", "b": "descartada"})
        self.assertFalse(any(f.get("ausente") for f in res))

    def test_frases_conserva_las_de_un_fichero_que_falla_esta_vez(self):
        ruta = os.path.join(self.d, "c.mp4")          # el original existe: no es «ausente»
        with open(ruta, "wb") as f:
            f.write(b"x")
        cat = [{"id": "c", "archivo": "c.mp4", "ruta": ruta, "dia": 1, "fecha": "2026-11-10T10:00:00"},
               {"id": "d", "archivo": "d.mp4", "ruta": "/no/existe/d.mp4", "dia": 1,
                "fecha": "2026-11-10T11:00:00"}]
        trans = [dict(_trans("c", [_seg(2.0, 5.0, "¡Qué frío hace hoy!")]), ruta=ruta)]
        voces.frases(trans, cat, d=self.d)
        datos = voces.cargar_frases(self.d)
        self.assertEqual(len(datos), 1)
        datos[0]["estado"] = "elegida"
        datos[0]["nota"] = "la del frío"
        voces.guardar_frases(self.d, datos)
        # esta vez «c.mp4» no se puede transcribir: sus frases se quedan como estaban
        res = voces.frases([], cat, d=self.d, fallidos=["c.mp4"])
        self.assertEqual([(f["entrada"], f["estado"], f["nota"]) for f in res], [("c", "elegida", "la del frío")])
        self.assertFalse(res[0].get("ausente"))
        self.assertEqual(voces.cargar_frases(self.d), res)
        # sin fallo (el fichero ya no tiene voz): se van, como antes
        self.assertEqual(voces.frases([], cat, d=self.d), [])

    def test_partir_segmento_largo_por_palabras(self):
        # 28 s: «Hola a todos.» (0–3), un tramo sin puntos hasta 8,8 s, una pausa de 1 s y un tramo
        # continuo de 18 s sin pausas ni puntos (hay que cortarlo en el límite de 15 s).
        pal = [(0.0, 1.0, "Hola"), (1.0, 2.0, "a"), (2.0, 3.0, "todos.")]
        t = 3.2
        for i in range(8):            # 3.2 → 8.8, sin pausas
            pal.append((round(t, 2), round(t + 0.7, 2), f"uno{i}"))
            t += 0.7
        t += 1.0                      # pausa de 1 s
        while t + 1.0 <= 28.0:        # sin pausas ni puntos hasta 28 s
            pal.append((round(t, 2), round(t + 1.0, 2), "dos"))
            t += 1.0
        seg = {"inicio_s": 0.0, "fin_s": pal[-1][1], "texto": " ".join(p[2] for p in pal),
               "confianza": 0.8, "prob_sin_voz": 0.05,
               "palabras": [{"inicio_s": a, "fin_s": b, "palabra": w, "prob": 0.9} for a, b, w in pal]}
        self.assertGreater(seg["fin_s"] - seg["inicio_s"], 27.0)
        piezas = voces.partir(seg)
        self.assertGreater(len(piezas), 1)
        for p in piezas:
            self.assertLessEqual(p["fin_s"] - p["inicio_s"], 15.0)
            self.assertGreaterEqual(p["fin_s"] - p["inicio_s"], 2.0)
        self.assertEqual(piezas[0]["texto"], "Hola a todos.")
        self.assertEqual(piezas[1]["inicio_s"], 3.2)
        self.assertEqual(piezas[1]["fin_s"], 8.8)         # corte en la pausa de 1 s
        self.assertEqual(len(piezas), 4)                  # el tramo de 18 s, partido en el límite
        self.assertEqual(piezas[3]["fin_s"], pal[-1][1])
        # No se pierde ninguna palabra y van en orden.
        self.assertEqual(" ".join(p["texto"] for p in piezas), seg["texto"])
        cat = [{"id": "a", "archivo": "a.mp4", "ruta": "/x/a.mp4", "dia": 1, "fecha": "2026-11-10T10:00:00"}]
        t = {"id": "a", "archivo": "a.mp4", "ruta": "/x/a.mp4", "segmentos": [seg]}
        res = voces.frases([t], cat)
        self.assertEqual(len(res), len(piezas))
        self.assertEqual(len({f["id"] for f in res}), len(res))


class TestTranscribir(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = self._tmp.name
        self.material = os.path.join(base, "Viaje 'Día 1'")
        os.makedirs(self.material)
        self.d = proyecto.nuevo("Prueba", [self.material], destino=base)
        p = proyecto.cargar(self.d)
        p["idioma"] = "de"
        proyecto.guardar(self.d, p)
        self.wav = os.path.join(self.material, "voz 'uno'.wav")
        _seno(self.wav)

    def tearDown(self):
        self._tmp.cleanup()

    def test_transcribir_usa_cache(self):
        foto = _entrada(os.path.join(self.material, "x.jpg"), "x", tipo="foto", duracion_s=None)
        mudo = _entrada(self.wav, "mudo", audio=False)
        roto = _entrada(self.wav, "roto", duracion_s=None)
        e = _entrada(self.wav, "voz_uno")
        motor = MotorFalso()
        res = voces.transcribir(self.d, [foto, mudo, roto, e], motor=motor)
        self.assertEqual(motor.llamadas, ["de"])
        cache = os.path.join(self.d, ".cache", "transcripciones", "voz_uno.json")
        self.assertTrue(os.path.exists(cache))
        self.assertEqual([t["id"] for t in res], ["voz_uno"])
        seg = res[0]["segmentos"][0]
        for k in ("inicio_s", "fin_s", "texto", "confianza", "palabras"):
            self.assertIn(k, seg)
        self.assertEqual(seg["texto"], "¡Qué bonito es esto!")
        self.assertEqual(res[0]["idioma"], "de")
        mtime = os.stat(cache).st_mtime_ns

        # Segunda vez: no transcribe.
        res2 = voces.transcribir(self.d, [e], motor=motor)
        self.assertEqual(len(motor.llamadas), 1)
        self.assertEqual(os.stat(cache).st_mtime_ns, mtime)
        self.assertEqual(res2[0]["segmentos"], res[0]["segmentos"])

        # Si cambia el original (tamaño/mtime), vuelve a transcribir.
        time.sleep(0.01)
        _seno(self.wav, dur=4.0)
        voces.transcribir(self.d, [e], motor=motor)
        self.assertEqual(len(motor.llamadas), 2)

    def test_original_ausente_usa_la_cache(self):
        e = _entrada(self.wav, "voz_uno")
        motor = MotorFalso()
        voces.transcribir(self.d, [e], motor=motor)
        os.rename(self.wav, self.wav + ".fuera")
        res = voces.transcribir(self.d, [dict(e, ausente=True)], motor=motor)
        self.assertEqual(len(motor.llamadas), 1)
        self.assertEqual([t["id"] for t in res], ["voz_uno"])
        self.assertEqual(res[0]["segmentos"][0]["texto"], "¡Qué bonito es esto!")

    def test_un_fichero_malo_no_para_el_resto(self):
        malo = os.path.join(self.material, "roto.mp4")
        with open(malo, "wb") as f:
            f.write(b"esto no es un video" * 100)
        em = _entrada(malo, "roto", problemas=["movido"], problemas_auto=[])
        eb = _entrada(self.wav, "voz_uno")
        motor, errores = MotorFalso(), []
        res = voces.transcribir(self.d, [em, eb], motor=motor, errores=errores)
        self.assertEqual([t["id"] for t in res], ["voz_uno"])
        self.assertEqual(len(errores), 1)
        self.assertEqual(errores[0][0], "roto.mp4")
        aviso = [x for x in em["problemas"] if x.startswith(voces.FALLO_VOZ)]
        self.assertEqual(len(aviso), 1, em["problemas"])
        self.assertIn("ffmpeg", aviso[0])
        self.assertIn("movido", em["problemas"])
        self.assertIn(aviso[0], em["problemas_auto"])
        self.assertFalse(os.path.exists(voces.ruta_cache(self.d, em)))

    def test_segmentar_por_frases_y_silencios(self):
        ps = _palabras("Vamos a ver el lago ahora.") + _palabras("Ya. Vale.", 3.2) + _palabras("Mira qué vista tenemos", 9.0)
        segs = voces.segmentar(ps)
        self.assertEqual([(s["texto"], s["inicio_s"], s["fin_s"]) for s in segs],
                         [("Vamos a ver el lago ahora. Ya. Vale.", 0.0, 4.2), ("Mira qué vista tenemos", 9.0, 11.0)])
        self.assertEqual(segs[0]["confianza"], 0.9)
        largas = voces.segmentar(_palabras("uno dos tres cuatro cinco. " * 4))      # frases de 2,5 s: cada una, la suya
        self.assertEqual([s["fin_s"] - s["inicio_s"] for s in largas], [2.5] * 4)
        self.assertEqual(voces.segmentar([]), [])

    def test_una_frase_corta_y_entera_coge_el_silencio_de_al_lado(self):
        # Las marcas van justas a la voz: dicha deprisa, «¿Y el ternerito cuándo se lo ponen?» dura 1,4 s.
        ps = _palabras("Vale.", 2.0) + _palabras("¿Y el ternerito cuándo se lo ponen?", 6.0, 0.2) \
            + _palabras("Pues no lo sé.", 9.0, 0.3) + _palabras("Agur.", 13.0)
        self.assertEqual([(s["inicio_s"], s["fin_s"]) for s in voces.segmentar(ps)],
                         [(2.0, 2.5), (6.0, 8.0), (9.0, 11.0), (13.0, 13.5)])
        # la última no puede crecer hacia delante (ahí puede acabar el clip): crece hacia atrás
        self.assertEqual([(s["inicio_s"], s["fin_s"]) for s in voces.segmentar(ps[:-1])][-1], (8.2, 10.2))

    def _proceso(self, modo):
        guion = os.path.join(self._tmp.name, "falso.py")
        with open(guion, "w", encoding="utf-8") as f:
            f.write(PROCESO_FALSO)
        with mock.patch.object(voces, "_TRANSCRIBE", guion), \
                mock.patch.dict(os.environ, MONTADOR_PYTHON_VOCES=sys.executable):
            m = voces.Motor(modo)
        self.addCleanup(m.cerrar)
        return m

    def test_motor_habla_con_su_proceso_y_lo_cierra(self):
        m = self._proceso("bien")
        self.assertEqual(m.transcribir("/x/a 'b'.mp4", "de")[0]["palabra"], "de")
        with self.assertRaisesRegex(RuntimeError, "ffmpeg") as cm:
            m.transcribir("/x/malo.mp4", "de")
        self.assertNotIsInstance(cm.exception, voces.MotorCaido)
        self.assertEqual(m.transcribir("/x/c.mp4", "es")[0]["palabra"], "es")      # un fallo no lo deja inservible
        m.cerrar()
        self.assertEqual(m._p.returncode, 0)

    def test_si_el_proceso_se_cae_se_para_y_se_dice(self):
        m = self._proceso("se-cae")
        e = _entrada(self.wav, "voz_uno")
        with self.assertRaisesRegex(voces.MotorCaido, "Killed por falta de memoria"):
            voces.transcribir(self.d, [e], motor=m)
        self.assertEqual(e["problemas"], [])                  # no es culpa del fichero

    def test_sin_python_o_sin_modelo_falla_claro(self):
        with self.assertRaisesRegex(RuntimeError, "no está en la caché.*--sin-voces"):
            self._proceso("sin-modelo")
        with mock.patch.dict(os.environ, MONTADOR_PYTHON_VOCES="/no/existe/python"):
            with self.assertRaisesRegex(RuntimeError, "MONTADOR_PYTHON_VOCES.*--sin-voces"):
                voces.transcribir(self.d, [_entrada(self.wav, "voz_uno")])

    def test_transcribir_cierra_el_motor_que_abre(self):
        motor = MotorFalso()
        with mock.patch.object(voces, "Motor", lambda modelo: motor):
            voces.transcribir(self.d, [_entrada(self.wav, "voz_uno")])
        self.assertTrue(motor.cerrado)

    @unittest.skipUnless(HAY_MODELO, "no está Cohere Transcribe en este equipo")
    def test_transcribir_real_corto(self):
        e = _entrada(self.wav, "voz_uno")
        res = voces.transcribir(self.d, [e])
        self.assertEqual(e["problemas"], [])
        self.assertIsInstance(res[0]["segmentos"], list)
        self.assertIsInstance(voces.frases(res, [e], d=self.d), list)


class TestTrozosDeAudio(unittest.TestCase):
    """Lo que transcribe.py calcula sin el modelo."""
    def test_con_la_tarjeta_ocupada_sigue_con_el_procesador(self):
        import numpy as np
        for error, sigue in (("CUDA error: CUBLAS_STATUS_ALLOC_FAILED when calling `cublasCreate(handle)`", True), ("CUDA out of memory. Tried to…", True), ("otra cosa", False)):
            t = transcribe.Transcribe.__new__(transcribe.Transcribe)
            t.donde = "cuda"

            def una(trozo, idioma):
                if t.donde == "cuda":
                    raise RuntimeError(error)
                return [{"timestamp": (0, 1), "text": " hola", "prob": 0.9}]
            with mock.patch.object(t, "_una", una, create=True), mock.patch.object(t, "_al_procesador", lambda: setattr(t, "donde", "cpu"), create=True), \
                    mock.patch.object(transcribe, "leer_audio", lambda r: np.ones(transcribe.HZ, dtype=np.float32)):
                if sigue:
                    self.assertEqual([m["palabra"] for m in t.transcribir("x", "es")], ["hola"])
                else:
                    self.assertRaises(RuntimeError, t.transcribir, "x", "es")


    def test_ventanas_cortan_en_el_silencio(self):
        import numpy as np
        hz = transcribe.HZ
        audio = np.full(60 * hz, 0.5, np.float32)
        audio[int(23.0 * hz):int(23.3 * hz)] = 0
        vs = transcribe.ventanas(audio)
        self.assertTrue(23.0 <= vs[0][1] / hz <= 23.3, vs)
        self.assertEqual((vs[0][0], vs[-1][1]), (0, len(audio)))
        for (a, b), (c, _) in zip(vs, vs[1:]):
            self.assertEqual(b, c)
        self.assertTrue(all(0 < b - a <= 28 * hz for a, b in vs))
        self.assertEqual(transcribe.ventanas(audio[:0]), [])

    def test_la_confianza_va_con_su_palabra(self):
        piezas = [("▁Mir", 0.8), ("a", 0.6), ("▁-", 0.1), ("▁eso", 0.5)]
        marcas = [{"text": t, "timestamp": (0, 1)} for t in ("Mira", "eso", "otra")]
        self.assertEqual([round(m["prob"], 3) for m in transcribe.con_probabilidad(marcas, piezas, 0.3)], [0.7, 0.5, 0.3])


class MotorQueFalla(MotorFalso):
    """Falla en la segunda llamada, como si el modelo rompiera con un fichero."""

    def transcribir(self, ruta, idioma):
        if len(self.llamadas) == 1:
            self.llamadas.append(idioma)
            raise RuntimeError("el modelo se ha atragantado")
        return super().transcribir(ruta, idioma)


class TestCLI(unittest.TestCase):
    def test_catalogar_sigue_si_falla_un_fichero(self):
        import contextlib, io
        import fixtures
        from montador import __main__ as cli, catalogo
        with tempfile.TemporaryDirectory() as base:
            fx = fixtures.crear(os.path.join(base, "fx"))
            d = proyecto.nuevo("Prueba", [fx["material"]], destino=base)
            motor = MotorQueFalla()
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(voces, "Motor", lambda modelo: motor), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.main(["catalogar", "--sin-proxies", "--proyecto", d])
            self.assertEqual(rc, 0, err.getvalue())
            self.assertIn("No se pudo transcribir 1 fichero(s)", out.getvalue())
            self.assertIn("el modelo se ha atragantado", out.getvalue())
            self.assertEqual(len(motor.llamadas), 4)
            self.assertTrue(os.path.exists(os.path.join(d, "frases.json")))
            con_aviso = [e for e in catalogo.cargar(d)
                         if any(x.startswith(voces.FALLO_VOZ) for x in e["problemas"])]
            self.assertEqual(len(con_aviso), 1)
            self.assertEqual(len(os.listdir(os.path.join(d, ".cache", "transcripciones"))), 3)

    def test_catalogar_transcribe_salvo_sin_voces(self):
        import fixtures
        with tempfile.TemporaryDirectory() as base:
            fx = fixtures.crear(os.path.join(base, "fx"))
            d = proyecto.nuevo("Prueba", [fx["material"]], destino=base)
            env = dict(os.environ, MONTADOR_PYTHON=sys.executable)
            lanzador = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "montador")
            r = subprocess.run([lanzador, "catalogar", "--sin-proxies", "--sin-voces"], cwd=d, env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(os.path.exists(os.path.join(d, "frases.json")))
            self.assertFalse(os.path.isdir(os.path.join(d, ".cache", "transcripciones")))
            r = subprocess.run([lanzador, "catalogar", "--sin-proxies"], cwd=d, env=env,
                               capture_output=True, text=True)
            if not HAY_MODELO:
                self.assertEqual(r.returncode, 1)
                self.assertIn("--sin-voces", r.stderr)
                return
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("frases.json", r.stdout)
            self.assertTrue(os.path.exists(os.path.join(d, "frases.json")))
            cache = os.listdir(os.path.join(d, ".cache", "transcripciones"))
            # Los 4 vídeos legibles con audio; ni fotos, ni el truncado, ni los ignorados.
            self.assertEqual(len(cache), 4, cache)


if __name__ == "__main__":
    unittest.main()
