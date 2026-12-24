"""La API sin red (montador/api.py): `Api.llamar(op, args)` da lo mismo que la petición HTTP equivalente contra
`Estudio`, y los errores salen como (estado, {"errores": [...]}). Reutiliza el proyecto sintético de test_estudio."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio as te  # noqa: E402
from montador.api import Api  # noqa: E402


class TestApi(te.Base):
    def setUp(self):
        super().setUp()
        self.a = Api(self.d)

    def jpeg(self):
        """F1.jpg real (2400x1800, generado con ffmpeg) como original de la entrada F1 del catálogo."""
        orig = os.path.join(self.originales, "F1.jpg")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=2400x1800:d=0.04",
                        "-frames:v", "1", orig], check=True)
        entradas = [dict(e, ruta=orig) if e["archivo"] == "F1.jpg" else e for e in te.ENTRADAS]
        te.escribir(os.path.join(self.d, "catalogo.json"), {"entradas": entradas})

    def test_cada_op_igual_que_http(self):
        trozos = [te.trozo("A.MP4", 10.0, 18.0, voz=True, origen="frase")]
        # (op, args, método HTTP, ruta, cuerpo HTTP): primero lecturas y vistas, después escrituras
        casos = [
            ("proyecto", {}, "GET", "/api/proyecto", None),
            ("segmento", {"sid": "s1"}, "GET", "/api/segmento/s1", None),
            ("vista", {"sid": "s1", "trozos": trozos}, "POST", "/api/segmento/s1/vista", {"trozos": trozos}),
            ("catalogo", {"sid": "s1"}, "GET", "/api/catalogo/s1", None),
            ("frases", {"segmento": "s1"}, "GET", "/api/frases?segmento=s1", None),
            ("fotos", {"sid": "fotos"}, "GET", "/api/fotos/fotos", None),
            ("musica", {}, "GET", "/api/musica", None),
            ("linea", {}, "GET", "/api/linea", None),
            ("guardar", {"sid": "s1", "trozos": trozos}, "POST", "/api/segmento/s1", {"trozos": trozos}),
            ("frase", {"fid": "A@11", "cuerpo": {"estado": "descartada"}}, "POST", "/api/frases/A@11",
             {"estado": "descartada"}),
            ("guardar_fotos", {"sid": "fotos", "cuerpo": {"fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg"}},
             "POST", "/api/fotos/fotos", {"fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg"}),
            ("ajustar", {"cuerpo": {"cancion": "Clics", "estribillo_s": 100.0}}, "POST", "/api/musica/ajustar",
             {"cancion": "Clics", "estribillo_s": 100.0}),
            ("tramo", {"sid": "s1", "cuerpo": {"cancion": "Clics", "inicio_s": 0.0, "fin_s": 20.0}}, "POST",
             "/api/musica/s1", {"cancion": "Clics", "inicio_s": 0.0, "fin_s": 20.0}),
            # errores
            ("segmento", {"sid": "nada"}, "GET", "/api/segmento/nada", None),
            ("frases", {}, "GET", "/api/frases", None),
            ("guardar", {"sid": "s1"}, "POST", "/api/segmento/s1", {}),
        ]
        for op, args, metodo, ruta, cuerpo in casos:
            with self.subTest(op=op, ruta=ruta):
                esperado = self.api(metodo, ruta, cuerpo)
                self.assertEqual(self.a.llamar(op, args), esperado)

    def test_op_desconocida_404(self):
        self.assertEqual(self.a.llamar("nada", {}), (404, {"errores": ["operación desconocida: nada"]}))

    def test_guardar_en_segmento_de_tipo_equivocado_da_error(self):
        """Como por HTTP hoy: el segmento de otro tipo es un NoEncontrado (404) con {"errores": [...]}."""
        trozos = [te.trozo("A.MP4", 10.0, 18.0)]
        casos = (("guardar", {"sid": "fotos", "trozos": trozos}, "/api/segmento/fotos", {"trozos": trozos}),
                 ("vista", {"sid": "fotos", "trozos": trozos}, "/api/segmento/fotos/vista", {"trozos": trozos}),
                 ("guardar_fotos", {"sid": "s1", "cuerpo": {"fotos": []}}, "/api/fotos/s1", {"fotos": []}))
        for op, args, ruta, cuerpo in casos:
            estado, resp = self.a.llamar(op, args)
            self.assertEqual((estado, list(resp)), (404, ["errores"]), op)
            self.assertEqual((estado, resp), self.api("POST", ruta, cuerpo), op)

    def test_cuerpo_que_no_es_objeto_400(self):
        for op, args in (("frase", {"fid": "A@11", "cuerpo": []}), ("ajustar", {"cuerpo": "x"}),
                         ("tramo", {"sid": "s1", "cuerpo": None})):
            self.assertEqual(self.a.llamar(op, args)[0], 400, op)

    def test_vista_foto_devuelve_ruta(self):
        self.jpeg()
        estado, cuerpo = self.a.llamar("vista_foto", {"fid": "F1"})
        self.assertEqual((estado, cuerpo), (200, {"ruta": "vistas/F1.jpg"}))
        self.assertTrue(os.path.isfile(os.path.join(self.d, cuerpo["ruta"])))
        self.assertEqual(self.pedir("GET", "/vistas/F1.jpg")[0].status, 200)
        for malo in ("A", "NO", "F2"):
            self.assertEqual(self.a.llamar("vista_foto", {"fid": malo})[0], 404, malo)

    def test_vista_mini_pequena_reutilizada_y_ids_malos(self):
        self.jpeg()
        estado, cuerpo = self.a.llamar("vista_mini", {"fid": "F1"})
        self.assertEqual((estado, cuerpo), (200, {"ruta": "vistas/mini/F1.jpg"}))
        ruta = os.path.join(self.d, cuerpo["ruta"])
        self.assertTrue(os.path.isfile(ruta))
        alto = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height",
                               "-of", "csv=p=0", ruta], capture_output=True, text=True).stdout.strip()
        self.assertLessEqual(int(alto), 96)
        m = os.path.getmtime(ruta)
        self.assertEqual(self.a.llamar("vista_mini", {"fid": "F1"})[0], 200)
        self.assertEqual(os.path.getmtime(ruta), m)                     # reutilizada, no rehecha
        self.assertEqual(self.pedir("GET", "/vistas/mini/F1.jpg")[0].status, 200)
        for malo in ("A", "NO", "F2", "../F1", ""):
            self.assertEqual(self.a.llamar("vista_mini", {"fid": malo})[0], 404, malo)


class TestLotesDeGuardado(te.Base):
    def setUp(self):
        super().setUp()
        self.a = Api(self.d)
        self.antes_env = os.environ.pop("MONTADOR_LOTE", None)
        self.addCleanup(self._env)

    def _env(self):
        os.environ.pop("MONTADOR_LOTE", None)
        if self.antes_env is not None:
            os.environ["MONTADOR_LOTE"] = self.antes_env

    def lotes(self):
        d = os.path.join(self.d, ".cache", "deshacer")
        return sorted(n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n))) if os.path.isdir(d) else []

    def test_guardar_crea_lote_y_se_deshace(self):
        te.escribir(self.fichero(), {"segmento": "s1", "trozos": [te.trozo("A.MP4", 10.0, 18.0)]})
        with open(self.fichero(), "rb") as f:
            antes = f.read()
        s, r = self.a.llamar("guardar", {"sid": "s1", "trozos": [te.trozo("A.MP4", 12.0, 20.0)]})
        self.assertEqual(s, 200, r)
        self.assertEqual(len(self.lotes()), 1)
        s, r = self.a.llamar("deshacer", {})
        self.assertEqual(s, 200, r)
        with open(self.fichero(), "rb") as f:
            self.assertEqual(f.read(), antes)
        # fotos, frase, tramo y ajustar también
        for op, args, rel in (
                ("guardar_fotos", {"sid": "fotos", "cuerpo": {"fotos": ["F1.jpg"], "final": "F1.jpg",
                                                              "compases_por_foto": 2}}, "estudio/fotos.json"),
                ("frase", {"fid": "A@11", "cuerpo": {"estado": "elegida"}}, "frases.json"),
                ("tramo", {"sid": "s1", "cuerpo": {"cancion": "Clics", "inicio_s": 0.0, "fin_s": 20.0}},
                 "estudio/musica.json"),
                ("ajustar", {"cuerpo": {"cancion": "Clics", "estribillo_s": None}}, "musica.json")):
            ruta = os.path.join(self.d, rel)
            previo = open(ruta, "rb").read() if os.path.exists(ruta) else None
            s, r = self.a.llamar(op, args)
            self.assertEqual(s, 200, (op, r))
            n = len(self.lotes())
            self.assertEqual(n, 1, op)
            self.assertEqual(self.a.llamar("deshacer", {})[0], 200, op)
            self.assertEqual(open(ruta, "rb").read() if os.path.exists(ruta) else None, previo, op)

    def test_guardar_rechazado_sin_lote(self):
        s, r = self.a.llamar("guardar_fotos", {"sid": "fotos", "cuerpo": {"fotos": ["F1.jpg"], "final": "F2.jpg",
                                                                          "compases_por_foto": 2}})
        self.assertEqual(s, 400)
        s, r = self.a.llamar("guardar", {"sid": "s1", "trozos": [te.trozo("A.MP4", 10.0, 11.0)]})
        self.assertEqual(s, 400)
        self.assertEqual(self.lotes(), [])

    def test_editar_no_duplica_el_lote(self):
        te.escribir(self.fichero(), {"segmento": "s1", "trozos": [te.trozo("A.MP4", 10.0, 18.0)]})
        s, r = self.a.llamar("editar", {"accion": "voz", "refs": ["s1/A.MP4@10.0"], "on": True})
        self.assertEqual(s, 200, r)
        self.assertEqual(self.lotes(), [r["lote"]])

    def test_editar_fotos_orden(self):
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg",
                                            "compases_por_foto": 2})
        s, r = self.a.llamar("editar", {"accion": "fotos_orden", "sid": "fotos", "archivos": ["F2.jpg", "F1.jpg"]})
        self.assertEqual(s, 200, r)
        self.assertEqual(self.leer("estudio/fotos.json")["fotos"], ["F2.jpg", "F1.jpg"])
        self.assertEqual(self.lotes(), [r["lote"]])
        s, r = self.a.llamar("editar", {"accion": "foto_giro", "sid": "fotos", "archivo": "F1.jpg", "grados": 90})
        self.assertEqual((s, self.leer("estudio/fotos.json")["giros"]), (200, {"F1.jpg": 90}))
        s, r = self.a.llamar("editar", {"accion": "foto_estado", "refs": ["fotos/F3.jpg"], "elegida": True})
        self.assertEqual(s, 200, r)
        s, r = self.a.llamar("editar", {"accion": "foto_final", "sid": "fotos", "archivo": "F3.jpg"})
        self.assertEqual(s, 200, r)
        s, r = self.a.llamar("editar", {"accion": "fotos_compases", "sid": "fotos", "n": 4})
        self.assertEqual(s, 200, r)
        d = self.leer("estudio/fotos.json")
        self.assertEqual((d["fotos"], d["final"], d["compases_por_foto"]), (["F2.jpg", "F1.jpg", "F3.jpg"], "F3.jpg", 4))
        s, r = self.a.llamar("editar", {"accion": "fotos_orden", "sid": "fotos", "archivos": ["F1.jpg"]})
        self.assertEqual(s, 400)
        self.assertTrue(r["errores"])


class TestEditar(te.Base):
    def setUp(self):
        super().setUp()
        self.a = Api(self.d)
        self.antes_env = os.environ.pop("MONTADOR_LOTE", None)
        self.addCleanup(self._env)
        te.escribir(self.fichero(), {"segmento": "s1", "trozos": [
            te.trozo("A.MP4", 10.0, 18.0), te.trozo("A.MP4", 30.0, 36.0)]})

    def _env(self):
        os.environ.pop("MONTADOR_LOTE", None)
        if self.antes_env is not None:
            os.environ["MONTADOR_LOTE"] = self.antes_env

    def trozos(self):
        return self.leer("estudio/s1.json")["trozos"]

    def lotes(self):
        d = os.path.join(self.d, ".cache", "deshacer")
        return sorted(n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n))) if os.path.isdir(d) else []

    def test_editar_volumen(self):
        refs = ["s1/A.MP4@10.0", "s1/A.MP4@30.0"]
        estado, r = self.a.llamar("editar", {"accion": "volumen", "refs": refs, "db": -9})
        self.assertEqual(estado, 200, r)
        self.assertEqual([t["volumen_db"] for t in self.trozos()], [-9, -9])
        estado, r = self.a.llamar("editar", {"accion": "duck", "refs": refs[:1], "db": 0})
        self.assertEqual(estado, 200, r)
        self.assertEqual(self.trozos()[0]["duck_db"], 0)
        estado, r = self.a.llamar("editar", {"accion": "fundidos", "refs": refs, "entrada_s": 0.4, "salida_s": 0.2})
        self.assertEqual(estado, 200, r)
        self.assertEqual(self.trozos()[1]["fundido_salida_s"], 0.2)
        estado, r = self.a.llamar("editar", {"accion": "volumen", "refs": refs, "db": -99})
        self.assertEqual(estado, 400)
        estado, r = self.a.llamar("editar", {"accion": "volumen", "refs": refs, "db": "alto"})
        self.assertEqual(estado, 400)

    def test_ajustar_devuelve_ref_nueva(self):
        estado, r = self.a.llamar("editar", {"accion": "ajustar", "refs": ["s1/A.MP4@10.0"], "duracion": 4,
                                             "anclar": "fin"})
        self.assertEqual(estado, 200, r)
        self.assertEqual(r["cambios"][0]["ref_antes"], "s1/A.MP4@10.0")
        self.assertEqual(r["cambios"][0]["ref"], "s1/A.MP4@14.0")
        self.assertIn("lote", r)
        self.assertEqual(self.trozos()[0]["entrada_s"], 14.0)

    def test_error_de_compases_es_400_sin_lote(self):
        estado, r = self.a.llamar("editar", {"accion": "ajustar", "refs": ["s1/A.MP4@10.0"], "salida": 5})
        self.assertEqual(estado, 400)
        self.assertTrue(r["errores"])
        self.assertEqual(self.lotes(), [])

    def test_mover_y_voz(self):
        estado, r = self.a.llamar("editar", {"accion": "mover", "refs": ["s1/A.MP4@10.0"], "tras": "s1/A.MP4@30.0"})
        self.assertEqual(estado, 200, r)
        self.assertEqual(self.trozos()[0]["tras"], {"archivo": "A.MP4", "entrada_s": 30.0})
        estado, r = self.a.llamar("editar", {"accion": "voz", "refs": ["s1/A.MP4@30.0"], "on": True})
        self.assertEqual(estado, 200, r)
        self.assertIs(self.trozos()[1]["voz"], True)

    def test_api_editar_dividir(self):
        estado, r = self.a.llamar("editar", {"accion": "dividir", "refs": ["s1/A.MP4@10.0"], "en_s": 14.0})
        self.assertEqual(estado, 200, r)
        self.assertEqual([(t["entrada_s"], t["salida_s"]) for t in self.trozos()[:2]], [(10.0, 14.0), (14.0, 18.0)])
        self.assertIsNone(r["cambios"][-1]["ref_antes"])
        estado, r = self.a.llamar("editar", {"accion": "dividir", "refs": ["s1/A.MP4@10.0"], "en_s": 10.5})
        self.assertEqual(estado, 400)
        estado, r = self.a.llamar("editar", {"accion": "dividir", "refs": ["s1/A.MP4@10.0", "s1/A.MP4@14.0"], "en_s": 12})
        self.assertEqual(estado, 400)

    def test_api_ignora_montador_lote(self):
        os.environ["MONTADOR_LOTE"] = "heredado"
        lotes = []
        for estado in ("descartado", "elegido"):
            s, r = self.a.llamar("editar", {"accion": "estado", "refs": ["s1/A.MP4@10.0"], "estado": estado})
            self.assertEqual(s, 200, r)
            lotes.append(r["lote"])
        self.assertNotEqual(lotes[0], lotes[1])
        self.assertNotIn("heredado", lotes)
        self.assertEqual(self.lotes(), sorted(lotes))
        s, r = self.a.llamar("guardar", {"sid": "s1", "trozos": [te.trozo("A.MP4", 12.0, 20.0)]})
        self.assertEqual(s, 200, r)
        self.assertNotIn("heredado", self.lotes())

    def test_foto_estado_exige_booleano(self):
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg"], "final": "F1.jpg",
                                            "compases_por_foto": 2})
        for malo in ("false", "true", 0, 1, None):
            s, r = self.a.llamar("editar", {"accion": "foto_estado", "sid": "fotos", "archivo": "F1.jpg",
                                            "elegida": malo})
            self.assertEqual(s, 400, malo)
        self.assertEqual(self.leer("estudio/fotos.json")["fotos"], ["F1.jpg"])
        s, r = self.a.llamar("editar", {"accion": "foto_estado", "sid": "fotos", "archivo": "F1.jpg",
                                        "elegida": False})
        self.assertEqual(s, 200, r)

    def test_editar_concurrente_conserva_ambos_cambios(self):
        import threading
        os.environ["MONTADOR_LOTE"] = "conc"
        resultados = []

        def hacer(ref, estado):
            resultados.append(self.a.llamar("editar", {"accion": "estado", "refs": [ref], "estado": estado}))
        hilos = [threading.Thread(target=hacer, args=("s1/A.MP4@10.0", "descartado")),
                 threading.Thread(target=hacer, args=("s1/A.MP4@30.0", "descartado"))]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(30)
        self.assertEqual([r[0] for r in resultados], [200, 200], resultados)
        self.assertEqual([t["estado"] for t in self.trozos()], ["descartado", "descartado"])

    def test_accion_desconocida_400(self):
        estado, r = self.a.llamar("editar", {"accion": "volar", "refs": ["s1/A.MP4@10.0"]})
        self.assertEqual(estado, 400)
        self.assertIn("volar", r["errores"][0])
        estado, r = self.a.llamar("editar", {"refs": ["s1/A.MP4@10.0"]})
        self.assertEqual(estado, 400)

    def test_deshacer_y_409_si_pisado(self):
        antes = self.trozos()
        estado, r = self.a.llamar("editar", {"accion": "estado", "refs": ["s1/A.MP4@10.0"], "estado": "descartado"})
        self.assertEqual(estado, 200, r)
        lote = r["lote"]
        te.escribir(self.fichero(), {"segmento": "s1", "trozos": [te.trozo("A.MP4", 10.0, 17.0)]})
        estado, r = self.a.llamar("deshacer", {})
        self.assertEqual(estado, 409)
        self.assertIs(r["necesita_forzar"], True)
        self.assertTrue(r["errores"])
        estado, r = self.a.llamar("deshacer", {"lote": lote, "forzar": True})
        self.assertEqual(estado, 200, r)
        self.assertEqual(r["lote"], lote)
        self.assertEqual(self.trozos(), antes)

    def test_rehacer_y_pila_en_la_api(self):
        antes = self.trozos()
        estado, r = self.a.llamar("editar", {"accion": "estado", "refs": ["s1/A.MP4@10.0"], "estado": "descartado"})
        despues = self.trozos()
        self.assertEqual(self.a.llamar("estado", {})[1]["pila"], {"hay_deshacer": True, "hay_rehacer": False})
        estado, r = self.a.llamar("deshacer", {})
        self.assertEqual((r["hay_deshacer"], r["hay_rehacer"]), (False, True))
        self.assertEqual(self.a.llamar("estado", {})[1]["pila"], {"hay_deshacer": False, "hay_rehacer": True})
        self.assertEqual(self.trozos(), antes)
        estado, r = self.a.llamar("rehacer", {})
        self.assertEqual(estado, 200, r)
        self.assertEqual((r["hay_deshacer"], r["hay_rehacer"]), (True, False))
        self.assertEqual(self.trozos(), despues)
        estado, r = self.a.llamar("rehacer", {})
        self.assertEqual(estado, 400)
        self.assertEqual(r["errores"], ["no hay nada que rehacer"])

    def test_deshacer_sin_nada_es_400(self):
        estado, r = self.a.llamar("deshacer", {})
        self.assertEqual(estado, 400)
        self.assertNotIn("necesita_forzar", r)

    def test_previa_al_dia_ignora_en_curso(self):
        previas = os.path.join(self.d, "previas")
        os.makedirs(previas, exist_ok=True)
        p = os.path.join(previas, "T v1 (baja).en_curso.mp4")
        with open(p, "wb") as f:
            f.write(b"x")
        t = os.path.getmtime(self.fichero()) + 10
        os.utime(p, (t, t))
        self.assertEqual(self.a.llamar("previa_al_dia", {}), (200, {"al_dia": False, "previa": None}))

    def test_api_tiempos_render(self):
        self.assertEqual(self.a.llamar("tiempos_render", {}), (200, {"4k": None, "1080": None, "4k-10": None, "1080-10": None}))
        cache = os.path.join(self.d, ".cache")
        os.makedirs(cache, exist_ok=True)
        ruta = os.path.join(cache, "tiempos.json")
        with open(ruta, "w", encoding="utf-8") as f:
            f.write('{"1080": 2.5, "4k": 9.125, "otro": 1}')
        self.assertEqual(self.a.llamar("tiempos_render", {}), (200, {"4k": 9.125, "1080": 2.5, "4k-10": None, "1080-10": None}))
        self.assertEqual(self.api("GET", "/api/tiempos_render"), (200, {"4k": 9.125, "1080": 2.5, "4k-10": None, "1080-10": None}))
        with open(ruta, "w", encoding="utf-8") as f:
            f.write('{"1080": "x", "4k": -1}')
        self.assertEqual(self.a.llamar("tiempos_render", {}), (200, {"4k": None, "1080": None, "4k-10": None, "1080-10": None}))
        with open(ruta, "w", encoding="utf-8") as f:
            f.write("no es json")
        self.assertEqual(self.a.llamar("tiempos_render", {}), (200, {"4k": None, "1080": None, "4k-10": None, "1080-10": None}))

    def test_previa_al_dia(self):
        self.assertEqual(self.a.llamar("previa_al_dia", {}), (200, {"al_dia": False, "previa": None}))
        previas = os.path.join(self.d, "previas")
        os.makedirs(previas, exist_ok=True)
        p = os.path.join(previas, "T v1 (baja).mp4")
        with open(p, "wb") as f:
            f.write(b"x")
        t = os.path.getmtime(self.fichero()) + 10
        os.utime(p, (t, t))
        estado, r = self.a.llamar("previa_al_dia", {})
        self.assertEqual((estado, r["al_dia"], r["previa"]), (200, True, "T v1 (baja).mp4"))
        x = os.path.join(self.d, "estudio", "x.json")
        te.escribir(x, {})
        os.utime(x, (t + 10, t + 10))
        self.assertEqual(self.a.llamar("previa_al_dia", {})[1]["al_dia"], False)


class TestEditarEfectos(te.Base):
    """Acciones `sonido`, `zoom`, `fundido_imagen`, `foto_zoom` y `foto_fundido_imagen` de la op `editar`."""

    def setUp(self):
        super().setUp()
        self.a = Api(self.d)
        self.antes_env = os.environ.pop("MONTADOR_LOTE", None)
        self.addCleanup(self._env)
        self.refs = ["s1/A.MP4@10.0", "s1/A.MP4@30.0"]
        te.escribir(self.fichero(), {"segmento": "s1", "trozos": [
            te.trozo("A.MP4", 10.0, 18.0), te.trozo("A.MP4", 30.0, 36.0)]})
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg",
                                            "compases_por_foto": 2})

    def _env(self):
        os.environ.pop("MONTADOR_LOTE", None)
        if self.antes_env is not None:
            os.environ["MONTADOR_LOTE"] = self.antes_env

    def trozos(self):
        return self.leer("estudio/s1.json")["trozos"]

    def bytes(self):
        with open(self.fichero(), "rb") as f:
            return f.read()

    def editar(self, **a):
        return self.a.llamar("editar", a)

    def test_sonido(self):
        s, r = self.editar(accion="sonido", refs=self.refs, modo="ambiente", nivel_db=-8)
        self.assertEqual(s, 200, r)
        self.assertEqual([(t["sonido"], t["nivel_db"]) for t in self.trozos()], [("ambiente", -8)] * 2)
        self.assertEqual(len(r["cambios"]), 2)
        s, r = self.editar(accion="sonido", refs=self.refs[:1], modo="voz")
        self.assertEqual(s, 200, r)
        t = self.trozos()[0]
        self.assertEqual((t["voz"], "sonido" in t), (True, False))
        for malo in ({"modo": "ruido"}, {"modo": "ambiente", "nivel_db": -50}, {"modo": "voz", "nivel_db": -6},
                     {"modo": None}, {}):
            s, r = self.editar(accion="sonido", refs=self.refs, **malo)
            self.assertEqual(s, 400, malo)
            self.assertTrue(r["errores"])

    def test_zoom(self):
        s, r = self.editar(accion="zoom", refs=self.refs, modo="alejar", pct=5)
        self.assertEqual(s, 200, r)
        self.assertEqual([(t["zoom"], t["zoom_pct"]) for t in self.trozos()], [("alejar", 5)] * 2)
        s, r = self.editar(accion="zoom", refs=self.refs, modo="ninguno")
        self.assertEqual(s, 200, r)
        self.assertFalse({"zoom", "zoom_pct"} & set(self.trozos()[0]))
        for malo in ({"modo": "dentro"}, {"modo": "acercar", "pct": 99}, {"modo": "acercar", "pct": "mucho"}, {}):
            self.assertEqual(self.editar(accion="zoom", refs=self.refs, **malo)[0], 400, malo)

    def test_fundido_imagen(self):
        s, r = self.editar(accion="fundido_imagen", refs=self.refs, entrada_s=0.5, salida_s=1)
        self.assertEqual(s, 200, r)
        self.assertEqual([(t["fundido_img_entrada_s"], t["fundido_img_salida_s"]) for t in self.trozos()],
                         [(0.5, 1)] * 2)
        for malo in ({}, {"entrada_s": 3}, {"salida_s": "x"}):
            self.assertEqual(self.editar(accion="fundido_imagen", refs=self.refs, **malo)[0], 400, malo)

    def test_cada_edicion_es_un_lote_y_se_deshace(self):
        antes = self.bytes()
        s, r = self.editar(accion="zoom", refs=self.refs, modo="acercar")
        self.assertEqual(s, 200, r)
        s, d = self.a.llamar("deshacer", {})
        self.assertEqual(s, 200, d)
        self.assertEqual(self.bytes(), antes)

    def test_foto_zoom_y_fundido(self):
        s, r = self.editar(accion="foto_zoom", sid="fotos", archivo="F1.jpg", modo="acercar", pct=10)
        self.assertEqual(s, 200, r)
        s, r = self.editar(accion="foto_zoom", refs=["fotos/F1.jpg", "fotos/F2.jpg"], modo="alejar")
        self.assertEqual(s, 200, r)
        s, r = self.editar(accion="foto_fundido_imagen", sid="fotos", archivos=["F1.jpg", "F2.jpg"], salida_s=0.5)
        self.assertEqual(s, 200, r)
        s, r = self.editar(accion="foto_fundido_imagen", refs=["fotos/F2.jpg"], entrada_s=1)
        self.assertEqual(s, 200, r)
        self.assertEqual(self.leer("estudio/fotos.json")["efectos"], {
            "F1.jpg": {"zoom": "alejar", "zoom_pct": 10, "fundido_img_salida_s": 0.5},
            "F2.jpg": {"zoom": "alejar", "fundido_img_entrada_s": 1, "fundido_img_salida_s": 0.5}})
        for malo in (dict(accion="foto_zoom", refs=["fotos/F1.jpg", "s1/F2.jpg"], modo="acercar"),
                     dict(accion="foto_zoom", sid="fotos", archivo="NO.jpg", modo="acercar"),
                     dict(accion="foto_zoom", sid="fotos", archivo="F1.jpg", modo="dentro"),
                     dict(accion="foto_fundido_imagen", sid="fotos", archivo="F1.jpg"),
                     dict(accion="foto_fundido_imagen", sid="fotos", archivo="F1.jpg", salida_s=2)):
            s, r = self.editar(**malo)
            self.assertEqual(s, 400, malo)
            self.assertTrue(r["errores"])

    def test_api_fotos_devuelve_los_efectos_y_guardar_sin_ellos_no_los_borra(self):
        self.editar(accion="foto_zoom", sid="fotos", archivo="F1.jpg", modo="acercar", pct=10)
        s, r = self.a.llamar("fotos", {"sid": "fotos"})
        self.assertEqual((s, r["efectos"]), (200, {"F1.jpg": {"zoom": "acercar", "zoom_pct": 10}}))
        # la página guarda {fotos, final, compases_por_foto, giros} sin hablar de efectos: se conservan
        s, r = self.a.llamar("guardar_fotos", {"sid": "fotos", "cuerpo": {
            "fotos": ["F2.jpg", "F1.jpg"], "final": "F1.jpg", "compases_por_foto": 3, "giros": {}}})
        self.assertEqual(s, 200, r)
        d = self.leer("estudio/fotos.json")
        self.assertEqual((d["fotos"], d["efectos"]), (["F2.jpg", "F1.jpg"], {"F1.jpg": {"zoom": "acercar", "zoom_pct": 10}}))
        # y con «efectos» explícito se sustituyen
        s, r = self.a.llamar("guardar_fotos", {"sid": "fotos", "cuerpo": {
            "fotos": ["F2.jpg", "F1.jpg"], "final": "F1.jpg", "compases_por_foto": 3, "efectos": {}}})
        self.assertEqual(s, 200, r)
        self.assertNotIn("efectos", self.leer("estudio/fotos.json"))
        s, r = self.a.llamar("guardar_fotos", {"sid": "fotos", "cuerpo": {
            "fotos": ["F1.jpg"], "final": "F1.jpg", "compases_por_foto": 3, "efectos": {"F1.jpg": {"zoom": "x"}}}})
        self.assertEqual(s, 400)

    def test_linea_lleva_efectos_con_sus_valores_por_defecto(self):
        s, r = self.a.llamar("linea", {})
        self.assertEqual(s, 200, r)
        t0 = next(x for x in r["segmentos"] if x["id"] == "s1")["tomas"][0]
        self.assertEqual((t0["sonido"], t0["nivel_db"], t0["zoom"], t0["zoom_pct"], t0["fundido_img_entrada_s"],
                          t0["fundido_img_salida_s"]), ("mudo", -12, "ninguno", 8, 0, 0))
        f0 = next(x for x in r["segmentos"] if x["id"] == "fotos")["fotos"][0]
        self.assertEqual((f0["zoom"], f0["zoom_pct"], f0["fundido_img_entrada_s"], f0["fundido_img_salida_s"]),
                         (None, 8, 0, 0))
        self.editar(accion="sonido", refs=self.refs[:1], modo="ambiente", nivel_db=-6)
        self.editar(accion="zoom", refs=self.refs[:1], modo="acercar", pct=12)
        self.editar(accion="fundido_imagen", refs=self.refs[:1], salida_s=0.5)
        self.editar(accion="foto_zoom", sid="fotos", archivo="F1.jpg", modo="alejar", pct=3)
        r = self.a.llamar("linea", {})[1]
        t0 = next(x for x in r["segmentos"] if x["id"] == "s1")["tomas"][0]
        self.assertEqual((t0["sonido"], t0["nivel_db"], t0["zoom"], t0["zoom_pct"], t0["fundido_img_salida_s"]),
                         ("ambiente", -6, "acercar", 12, 0.5))
        f0 = next(x for x in r["segmentos"] if x["id"] == "fotos")["fotos"][0]
        self.assertEqual((f0["archivo"], f0["zoom"], f0["zoom_pct"]), ("F1.jpg", "alejar", 3))
        self.assertEqual(self.a.llamar("linea", {})[1]["segmentos"][0]["tomas"][1]["sonido"], "mudo")

    # --- una sola autoridad sonido/voz al guardar desde la página (Escenas) -------------------------------------------

    def guardar(self, *trozos):
        s, r = self.a.llamar("guardar", {"sid": "s1", "trozos": list(trozos)})
        self.assertEqual(s, 200, r)
        return self.trozos()

    def test_guardar_conserva_el_ambiente_con_voz_false(self):
        t = dict(te.trozo("A.MP4", 10.0, 18.0), sonido="ambiente", nivel_db=-6, zoom="acercar", zoom_pct=12,
                 fundido_img_entrada_s=0.5, pantalla="x")
        g, = self.guardar(t)
        self.assertEqual((g["voz"], g["sonido"], g["nivel_db"], g["zoom"], g["zoom_pct"], g["fundido_img_entrada_s"]),
                         (False, "ambiente", -6, "acercar", 12, 0.5))
        self.assertNotIn("pantalla", g)

    def test_guardar_con_voz_true_descarta_ambiente_y_nivel(self):
        # el interruptor de voz de Escenas sobre un clip en ambiente: voz true manda y no queda basura
        t = dict(te.trozo("A.MP4", 10.0, 18.0, voz=True), sonido="ambiente", nivel_db=-6, zoom="alejar")
        g, = self.guardar(t)
        self.assertEqual((g["voz"], "sonido" in g, "nivel_db" in g, g["zoom"]), (True, False, False, "alejar"))

    def test_guardar_ignora_sonido_voz_o_mudo_escritos_a_mano(self):
        for derivado in ("voz", "mudo"):
            g, = self.guardar(dict(te.trozo("A.MP4", 10.0, 18.0), sonido=derivado))
            self.assertNotIn("sonido", g, derivado)

    def test_combinacion_incoherente_a_mano_es_de_voz_en_la_vista_y_en_la_linea(self):
        te.escribir(self.fichero(), {"segmento": "s1", "trozos": [
            dict(te.trozo("A.MP4", 10.0, 18.0, voz=True), sonido="ambiente", nivel_db=-6)]})
        s, r = self.a.llamar("vista", {"sid": "s1", "trozos": self.trozos()})
        t = r["tomas"][0]
        self.assertEqual((s, t["voz"], "sonido" in t, "nivel_db" in t), (200, True, False, False))     # no hay ambiente
        s, r = self.a.llamar("linea", {})
        self.assertEqual(r["segmentos"][0]["tomas"][0]["sonido"], "voz")

    def test_foto_zoom_predeterminado(self):
        self.editar(accion="foto_zoom", sid="fotos", archivo="F1.jpg", modo="acercar", pct=10)
        s, r = self.editar(accion="foto_zoom", sid="fotos", archivo="F1.jpg", modo="predeterminado")
        self.assertEqual(s, 200, r)
        self.assertNotIn("efectos", self.leer("estudio/fotos.json"))
        s, r = self.editar(accion="foto_zoom", sid="fotos", archivo="F1.jpg", modo="predeterminado", pct=8)
        self.assertEqual(s, 400)
        s, r = self.editar(accion="zoom", refs=self.refs, modo="predeterminado")
        self.assertEqual(s, 400)

    def test_material_lleva_lo_que_pasa_y_lo_que_se_dice(self):
        cat = self.leer("catalogo.json")
        lista = cat if isinstance(cat, list) else cat.get("entradas")
        e = next(x for x in lista if x["archivo"] == "A.MP4")
        e.update(momentos=["0:30 – hórreo", "sin hora"], etiquetas=["pueblo"])
        te.escribir(os.path.join(self.d, "catalogo.json"), cat)
        te.escribir(os.path.join(self.d, "frases.json"), {"frases": [{"entrada": e["id"], "inicio_s": 3.5, "fin_s": 5, "texto": "Mira la cabra"}]})
        s, r = self.a.llamar("material", {"sid": "s1"})
        a = next(v for v in r["material"] if v["archivo"] == "A.MP4")
        self.assertEqual((s, a["etiquetas"], a["hitos"]), (200, ["pueblo"], [
            {"s": 30, "texto": "0:30 – hórreo"}, {"s": None, "texto": "sin hora"}, {"s": 3.5, "texto": "Mira la cabra"}]))

    def test_material_lleva_voz_tras_y_comentario(self):
        te.escribir(self.fichero(), {"segmento": "s1", "trozos": [
            dict(te.trozo("A.MP4", 10.0, 18.0, estado="propuesto", voz=True), comentario="ojo", tras="inicio")]})
        s, r = self.a.llamar("material", {"sid": "s1"})
        a = next(v for v in r["material"] if v["archivo"] == "A.MP4")
        self.assertEqual((s, a["rangos"][0]["voz"], a["rangos"][0]["tras"], a["rangos"][0]["comentario"]),
                         (200, True, "inicio", "ojo"))
