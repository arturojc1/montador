import json, os, shutil, subprocess, sys, tempfile, time, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from montador import catalogo, proyecto  # noqa: E402
import fixtures  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def instantanea(carpeta, excluir="montaje"):
    res = {}
    for raiz, dirs, ficheros in os.walk(carpeta):
        dirs[:] = [x for x in dirs if not (raiz == carpeta and x == excluir)]
        for n in dirs + ficheros:
            r = os.path.join(raiz, n)
            st = os.lstat(r)
            res[os.path.relpath(r, carpeta)] = (st.st_mtime_ns, st.st_size)
    return res


class TestCatalogo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.fx = fixtures.crear(os.path.join(cls._tmp.name, "fx"))
        cls.antes = instantanea(cls.fx["material"])

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        # El proyecto dentro de la carpeta de material: el escaneo debe saltarse montaje/.
        destino = tempfile.mkdtemp(dir=self._tmp.name, prefix="dest ")
        self.d = proyecto.nuevo("Prueba 'Día'", [self.fx["material"]], destino=destino)
        self.p = proyecto.cargar(self.d)

    def tearDown(self):
        # Ningún test toca los originales.
        self.assertEqual(instantanea(self.fx["material"]), self.antes)

    def por_archivo(self, entradas):
        return {e["archivo"]: e for e in entradas}

    def test_escanear_tipos_y_duraciones(self):
        es = self.por_archivo(catalogo.escanear(self.p))
        for rel in self.fx["videos"]:
            e = es[rel]
            self.assertEqual(e["tipo"], "video")
            self.assertAlmostEqual(e["duracion_s"], fixtures.DUR_CLIP, delta=0.2)
            self.assertEqual(e["resolucion"], f"{fixtures.ANCHO}x{fixtures.ALTO}")
            self.assertEqual(e["fps"], fixtures.FPS)
            self.assertTrue(e["audio"])
            self.assertEqual(e["ruta"], self.fx["videos"][rel])
            self.assertEqual(e["carpeta"], self.fx["material"])
            if rel.startswith("GoPro/"):
                self.assertEqual(e["problemas"], [])
        for rel in self.fx["fotos"]:
            self.assertEqual(es[rel]["tipo"], "foto")
            self.assertEqual(es[rel]["resolucion"], "640x480")
            self.assertIsNone(es[rel]["duracion_s"])
        for e in es.values():
            for k, vacio in (("descripcion", ""), ("momentos", []), ("calidad", None), ("etiquetas", [])):
                self.assertEqual(e[k], vacio)
            self.assertNotIn("gps", e)
        self.assertEqual(es["GoPro/GX010001.MP4"]["fecha"], "2026-11-10T10:00:00")
        self.assertEqual(es["GoPro/GX010001.MP4"]["fuente_fecha"], "metadatos")
        self.assertEqual(es["Móvil/DSC 0001.jpg"]["fecha"], "2026-11-10T18:45:00")
        self.assertEqual(es["Móvil/DSC 0001.jpg"]["fuente_fecha"], "exif")
        # Ordenado por fecha.
        fechas = [e["fecha"] for e in catalogo.escanear(self.p) if e["fecha"]]
        self.assertEqual(fechas, sorted(fechas))
        # Audio suelto en una carpeta de material.
        p = dict(self.p, carpetas=[self.fx["musica"]])
        (e,) = catalogo.escanear(p)
        self.assertEqual(e["tipo"], "audio")
        self.assertAlmostEqual(e["duracion_s"], fixtures.DUR_CANCION, delta=0.2)
        self.assertEqual(e["archivo"], fixtures.CANCION)

    def test_ignora_no_medios_y_marca_corruptos(self):
        entradas = catalogo.escanear(self.p)
        rutas = {e["ruta"] for e in entradas}
        for r in self.fx["ignorados"]:
            self.assertNotIn(r, rutas)
        # No entra nada del propio proyecto aunque esté dentro de la carpeta de material.
        dentro = proyecto.nuevo("Dentro", [self.fx["material"]])
        try:
            os.makedirs(os.path.join(dentro, "proxies"))
            shutil.copy(self.fx["videos"]["GoPro/GX010001.MP4"], os.path.join(dentro, "proxies", "x.mp4"))
            entradas = catalogo.escanear(self.p)
            self.assertFalse([e for e in entradas if "montaje" in e["archivo"]])
        finally:
            shutil.rmtree(dentro)
        e = self.por_archivo(entradas)[fixtures.TRUNCADO]
        self.assertEqual(e["tipo"], "video")
        self.assertTrue(e["problemas"])
        self.assertIsNone(e["duracion_s"])
        # Aun así tiene una fecha razonable (la de modificación), pero ningún día.
        self.assertEqual(e["fuente_fecha"], "mtime")
        self.assertIsNotNone(e["fecha"])
        self.assertIsNone(e["dia"])
        self.assertIn(catalogo.SIN_DIA_ILEGIBLE, e["problemas"])
        self.assertIn("Sin día", "\n".join(catalogo.resumen(entradas)))
        self.assertEqual(len(entradas), len(self.fx["videos"]) + len(self.fx["fotos"]) + 1)

    def test_fecha_del_nombre_si_no_hay_exif(self):
        e = self.por_archivo(catalogo.escanear(self.p))["IMG-20261111-WA0030.jpg"]
        self.assertEqual(e["fuente_fecha"], "nombre")
        self.assertEqual(e["fecha"][:10], "2026-11-11")
        self.assertTrue(any("hora" in x for x in e["problemas"]))

    def test_metadatos_utc_frente_a_hora_del_nombre(self):
        e = self.por_archivo(catalogo.escanear(self.p))["Móvil/VID_20261111_153000.mp4"]
        self.assertEqual(e["fecha"], "2026-11-11T15:30:00")
        self.assertEqual(e["fuente_fecha"], "nombre")
        self.assertTrue(any("UTC" in x for x in e["problemas"]))
        self.assertTrue(any("UTC" in x for x in catalogo.desajustes(catalogo.escanear(self.p))))

    def test_corte_dia(self):
        es = self.por_archivo(catalogo.escanear(self.p))
        self.assertEqual(es["GoPro/GX010001.MP4"]["dia"], 1)
        self.assertEqual(es["GoPro/GX010002.MP4"]["dia"], 1)  # 02:00 del día 11
        self.assertEqual(es["GoPro/GX010003.MP4"]["dia"], 2)
        self.assertEqual(es["IMG-20261111-WA0030.jpg"]["dia"], 2)
        es = self.por_archivo(catalogo.escanear(dict(self.p, corte_dia="00:00")))
        self.assertEqual(es["GoPro/GX010002.MP4"]["dia"], 2)
        self.assertEqual(catalogo.dia_de("2026-11-11T05:59:00", "2026-11-10", "06:00"), 1)
        self.assertEqual(catalogo.dia_de("2026-11-11T06:00:00", "2026-11-10", "06:00"), 2)

    def test_fecha_mtime_fuera_de_los_dias_no_crea_dia(self):
        extra = tempfile.mkdtemp(dir=self._tmp.name, prefix="extra ")
        for nombre, cuando in (("copia.mp4", "2026-11-25T10:00:00"), ("dentro.mp4", "2026-11-10T20:00:00")):
            r = os.path.join(extra, nombre)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=25:duration=1",
                            "-c:v", "libx264", "-preset", "ultrafast", "-map_metadata", "-1", r], check=True)
            t = catalogo._de_iso(cuando).timestamp()
            os.utime(r, (t, t))
        es = self.por_archivo(catalogo.escanear(dict(self.p, carpetas=[self.fx["material"], extra])))
        self.assertEqual(es["copia.mp4"]["fuente_fecha"], "mtime")
        self.assertIsNone(es["copia.mp4"]["dia"])
        self.assertIn(catalogo.SIN_DIA_MTIME, es["copia.mp4"]["problemas"])
        self.assertEqual(es["dentro.mp4"]["dia"], 1)
        dias = {e["dia"] for e in es.values()}
        self.assertEqual(dias, {None, 1, 2})

    def test_desfase_no_se_aplica_a_la_hora_del_nombre(self):
        es = self.por_archivo(catalogo.escanear(dict(self.p, desfases={"Móvil": 1})))
        e = es["Móvil/VID_20261111_153000.mp4"]
        self.assertEqual(e["fecha"], "2026-11-11T15:30:00")
        self.assertEqual(e["desfase_h"], 0)
        # La foto con EXIF del mismo grupo sí se corrige.
        self.assertEqual(es["Móvil/DSC 0001.jpg"]["fecha"], "2026-11-10T19:45:00")
        self.assertEqual(es["Móvil/DSC 0001.jpg"]["desfase_h"], 1)

    def test_fallo_de_hoja_de_fotos_se_anota(self):
        (e,) = [x for x in catalogo.escanear(self.p) if x["archivo"] == "IMG-20261111-WA0030.jpg"]
        from unittest import mock
        with mock.patch.object(catalogo, "_hoja_fotos", side_effect=RuntimeError("roto")):
            catalogo.hojas(self.d, [e])
        self.assertIsNone(e["hoja"])
        self.assertTrue(any("hoja de fotos" in x for x in e["problemas"]))

    def test_desfase_por_carpeta(self):
        p = dict(self.p, desfases={"GoPro": -3})
        es = self.por_archivo(catalogo.escanear(p))
        e = es["GoPro/GX010003.MP4"]
        self.assertEqual(e["fecha"], "2026-11-11T09:00:00")
        self.assertEqual(e["fecha_camara"], "2026-11-11T12:00:00")
        self.assertEqual(e["desfase_h"], -3)
        # 10:00 − 3 h = 07:00 del día 10: sigue siendo el día 1; 02:00 − 3 h = 23:00 del 10.
        self.assertEqual(es["GoPro/GX010002.MP4"]["fecha"], "2026-11-10T23:00:00")
        # Las otras carpetas no cambian.
        self.assertEqual(es["Móvil/DSC 0001.jpg"]["fecha"], "2026-11-10T18:45:00")
        self.assertEqual(es["Móvil/DSC 0001.jpg"]["desfase_h"], 0)
        # También por la ruta absoluta de la carpeta de material y con medias horas.
        es = self.por_archivo(catalogo.escanear(dict(self.p, desfases={self.fx["material"]: 1.5})))
        self.assertEqual(es["GoPro/GX010001.MP4"]["fecha"], "2026-11-10T11:30:00")

    def test_varias_carpetas_separan_grupos_de_camara(self):
        # Dos personas con la misma estructura «GoPro/»: el reloj de Arturo va 2 h adelantado.
        base = tempfile.mkdtemp(dir=self._tmp.name, prefix="varias ")
        horas = ("10:00:00", "10:20:00", "11:05:00")
        for quien, mas in (("Ana", 0), ("Arturo", 2)):
            os.makedirs(os.path.join(base, quien, "GoPro"))
            for i, h in enumerate(horas):
                hh = f"{int(h[:2]) + mas:02d}{h[2:]}"
                fixtures._video(os.path.join(base, quien, "GoPro", f"GX01000{i}.MP4"),
                                f"2026-11-10T{hh}Z", 440)
        carpetas = [os.path.join(base, "Ana"), os.path.join(base, "Arturo")]
        p = dict(self.p, carpetas=carpetas)
        es = catalogo.escanear(p)
        self.assertEqual({e["grupo"] for e in es}, {"Ana/GoPro", "Arturo/GoPro"})
        texto = "\n".join(catalogo.desajustes(es))
        self.assertIn('desfases["Arturo/GoPro"] = -2', texto)
        # El desfase por grupo nuevo solo toca a una carpeta.
        es = catalogo.escanear(dict(p, desfases={"Arturo/GoPro": -2}))
        h = {(e["carpeta"], e["archivo"]): e["desfase_h"] for e in es}
        self.assertEqual(h[(carpetas[1], "GoPro/GX010000.MP4")], -2)
        self.assertEqual(h[(carpetas[0], "GoPro/GX010000.MP4")], 0)
        # Compatibilidad: la clave antigua «GoPro» sigue aplicándose (a las dos, como antes).
        es = catalogo.escanear(dict(p, desfases={"GoPro": 1}))
        self.assertEqual({e["desfase_h"] for e in es}, {1})
        # Con una sola carpeta, los grupos de siempre.
        es = catalogo.escanear(dict(p, carpetas=carpetas[:1]))
        self.assertEqual({e["grupo"] for e in es}, {"GoPro"})

    def test_desajustes_detecta_horas_exactas(self):
        def e(grupo, fecha):
            return {"grupo": grupo, "camara": None, "fecha": fecha, "fuente_fecha": "metadatos",
                    "problemas": [], "tipo": "video", "dia": 1}
        gopro = [e("GoPro", f"2026-11-10T{h}") for h in ("10:00:00", "10:20:00", "11:05:00", "16:00:00")]
        movil = [e("Móvil", f"2026-11-10T{h}") for h in ("09:01:30", "09:21:00", "10:04:00")]
        avisos = catalogo.desajustes(gopro + movil)
        texto = "\n".join(avisos)
        self.assertIn("Móvil", texto)
        self.assertIn("1 h", texto)
        # Si ya coinciden, no propone nada.
        movil_ok = [e("Móvil", f"2026-11-10T{h}") for h in ("10:01:30", "10:21:00", "11:04:00")]
        self.assertFalse([a for a in catalogo.desajustes(gopro + movil_ok) if "h respecto" in a])
        # Sin fecha (mtime) y fechas absurdas se avisan, sin fallar.
        raro = dict(e("Otra", "1970-01-01T00:00:00"))
        sin = dict(e("Otra", "2026-11-10T12:00:00"), fuente_fecha="mtime")
        texto = "\n".join(catalogo.desajustes(gopro + [raro, sin]))
        self.assertIn("modificación", texto)
        self.assertIn("1970", texto)

    def test_catalogar_dos_veces_conserva_descripciones_y_no_duplica(self):
        env = dict(os.environ, MONTADOR_PYTHON=sys.executable)
        lanzador = os.path.join(RAIZ, "bin", "montador")
        r = subprocess.run([lanzador, "catalogar", "--sin-proxies", "--sin-voces"], cwd=self.d,
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Día 1", r.stdout)
        self.assertIn("UTC", r.stdout)
        entradas = catalogo.cargar(self.d)
        n = len(entradas)
        self.assertEqual(n, len(self.fx["videos"]) + len(self.fx["fotos"]) + 1)
        for e in entradas:
            if e["tipo"] == "video" and e["duracion_s"]:
                self.assertTrue(os.path.exists(os.path.join(self.d, e["hoja"])), e["archivo"])
                self.assertIsNone(e["proxy"])
        e = next(x for x in entradas if x["archivo"] == "GoPro/GX010001.MP4")
        e.update(descripcion="Una carta de ajuste", momentos=["0:02 – pitido"], calidad=3,
                 etiquetas=["prueba"], destacado=True)
        e["problemas"].append("movido")
        catalogo.guardar(self.d, entradas)
        # Segunda vez, desde la carpeta superior con --proyecto.
        r = subprocess.run([lanzador, "catalogar", "--sin-proxies", "--sin-voces", "--proyecto", self.d],
                           cwd=self._tmp.name, capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        entradas = catalogo.cargar(self.d)
        self.assertEqual(len(entradas), n)
        self.assertEqual(len({x["ruta"] for x in entradas}), n)
        e = next(x for x in entradas if x["archivo"] == "GoPro/GX010001.MP4")
        self.assertEqual(e["descripcion"], "Una carta de ajuste")
        self.assertEqual(e["momentos"], ["0:02 – pitido"])
        self.assertEqual(e["calidad"], 3)
        self.assertEqual(e["etiquetas"], ["prueba"])
        self.assertTrue(e["destacado"])
        self.assertEqual(e["problemas"].count("movido"), 1)
        # Los datos objetivos se recalculan con el desfase nuevo.
        p = proyecto.cargar(self.d)
        p["desfases"] = {"GoPro": 1}
        proyecto.guardar(self.d, p)
        nuevas = catalogo.fusionar(entradas, catalogo.escanear(p))
        e = next(x for x in nuevas if x["archivo"] == "GoPro/GX010001.MP4")
        self.assertEqual(e["fecha"], "2026-11-10T11:00:00")
        self.assertEqual(e["descripcion"], "Una carta de ajuste")

    def test_fusionar_conserva_lo_descrito_de_un_original_que_ya_no_esta(self):
        viejo = [{"ruta": "/no/existe.mp4", "archivo": "existe.mp4", "descripcion": "algo",
                  "problemas": [], "problemas_auto": []},
                 {"ruta": "/no/vacio.mp4", "archivo": "vacio.mp4", "descripcion": "",
                  "momentos": [], "calidad": None, "etiquetas": [], "problemas": [], "problemas_auto": []}]
        res = catalogo.fusionar(viejo, [])
        self.assertEqual([x["ruta"] for x in res], ["/no/existe.mp4"])
        self.assertTrue(res[0]["ausente"])

    def test_proxies_no_se_rehacen(self):
        entradas = catalogo.escanear(self.p)
        catalogo.proxies(self.d, entradas)
        hechos = {}
        for e in entradas:
            if e["tipo"] == "video" and e["duracion_s"]:
                ruta = os.path.join(self.d, e["proxy"])
                self.assertTrue(ruta.startswith(os.path.join(self.d, "proxies") + os.sep))
                r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height",
                                    "-of", "json", ruta], capture_output=True, text=True)
                s = {x["codec_type"]: x for x in json.loads(r.stdout)["streams"]}
                self.assertEqual((s["video"]["codec_name"], s["video"]["width"], s["video"]["height"]),
                                 ("h264", 768, 432))
                self.assertEqual(s["audio"]["codec_name"], "aac")
                hechos[ruta] = os.stat(ruta).st_mtime_ns
            else:
                self.assertIsNone(e["proxy"])
        self.assertEqual(len(hechos), len(self.fx["videos"]))
        time.sleep(0.05)
        catalogo.proxies(self.d, catalogo.escanear(self.p))
        for ruta, mtime in hechos.items():
            self.assertEqual(os.stat(ruta).st_mtime_ns, mtime)
        # Las hojas tampoco se rehacen y usan el proxy.
        catalogo.hojas(self.d, entradas)
        hoja = os.path.join(self.d, "hojas", os.path.basename(next(iter(hechos)))[:-4] + ".jpg")
        self.assertTrue(os.path.exists(hoja))
        m = os.stat(hoja).st_mtime_ns
        catalogo.hojas(self.d, entradas)
        self.assertEqual(os.stat(hoja).st_mtime_ns, m)
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", hoja],
                           capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "1280,540")
        fotos = [e for e in entradas if e["tipo"] == "foto"]
        self.assertTrue(all(e["hoja"] and os.path.exists(os.path.join(self.d, e["hoja"])) for e in fotos))
        self.assertEqual(sorted(os.listdir(os.path.join(self.d, "proxies"))),
                         sorted(os.path.basename(r) for r in hechos))


if __name__ == "__main__":
    unittest.main()
