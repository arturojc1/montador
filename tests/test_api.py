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
