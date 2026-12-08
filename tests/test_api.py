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
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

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

    def test_deshacer_sin_nada_es_400(self):
        estado, r = self.a.llamar("deshacer", {})
        self.assertEqual(estado, 400)
        self.assertNotIn("necesita_forzar", r)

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
