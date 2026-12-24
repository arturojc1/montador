"""CLI de edición (linea, trozo, segmento, deshacer) lanzando bin/montador sobre un proyecto temporal."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio as te  # noqa: E402

RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
LANZADOR = os.path.join(RAIZ, "bin", "montador")
REF = "s1/A.MP4@10.0"


class TestCliEdicion(te.Base):
    def setUp(self):
        super().setUp()
        te.escribir(self.fichero("s1"), {"segmento": "s1", "trozos": [te.trozo("A.MP4", 10.0, 18.0)]})

    def run_cli(self, *args):
        env = dict(os.environ, MONTADOR_PYTHON=sys.executable)
        env.pop("MONTADOR_LOTE", None)
        return subprocess.run([LANZADOR, *args, "--proyecto", self.d], capture_output=True, text=True, env=env)

    def bytes_s1(self):
        with open(self.fichero("s1"), "rb") as f:
            return f.read()

    def test_segmento_roto_comprobar_codigo_0_y_ver_todos(self):
        te.escribir(self.fichero("s1"), {"segmento": "s1", "trozos": [te.trozo("A.MP4", 10.0, 10.5)]})
        r = self.run_cli("segmento", "comprobar", "s1", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        c = json.loads(r.stdout)
        self.assertTrue(c["errores"])
        self.assertEqual(c["tomas"], [])
        r = self.run_cli("trozo", "ver", "s1", "--todos", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        t = json.loads(r.stdout)["trozos"]
        self.assertEqual(t[0]["ref"], REF)
        self.assertTrue(t[0]["error"])
        r = self.run_cli("trozo", "ajustar", REF, "--duracion", "8", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.run_cli("trozo", "ver", REF, "--todos", "--json")
        self.assertEqual(r.returncode, 2)

    def test_cli_trozo_dividir_json(self):
        r = self.run_cli("trozo", "dividir", REF, "--en", "14", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        j = json.loads(r.stdout)
        self.assertEqual([c["ref"] for c in j["cambios"]], ["s1/A.MP4@10.0", "s1/A.MP4@14.0"])
        r = self.run_cli("trozo", "dividir", REF, "--en", "10.5", "--json")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cada mitad necesita", json.loads(r.stdout)["errores"][0])
        r = self.run_cli("deshacer", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_cli_segmento_material_json_y_texto(self):
        r = self.run_cli("segmento", "material", "s1", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        j = json.loads(r.stdout)
        self.assertEqual([v["archivo"] for v in j["material"]], ["B.MP4", "A.MP4", "Móvil/C.MP4"])
        self.assertEqual(j["material"][1]["rangos"][0]["ref"], REF)
        r = self.run_cli("segmento", "material", "s1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("(sin usar)", r.stdout)
        self.assertIn(REF, r.stdout)
        self.assertEqual(self.run_cli("segmento", "material", "nada").returncode, 2)

    def test_cli_trozo_nuevo_y_sustituir_y_deshacer(self):
        antes = self.bytes_s1()
        r = self.run_cli("trozo", "nuevo", "s1", "B.MP4", "--entrada", "5", "--compases", "2", "--tras", REF, "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        j = json.loads(r.stdout)
        self.assertEqual(j["cambios"][0]["ref"], "s1/B.MP4@5.0")
        r = self.run_cli("trozo", "nuevo", "s1", "Z.MP4", "--entrada", "5", "--duracion", "4", "--json")
        self.assertEqual(r.returncode, 2)
        self.assertIn("material", json.loads(r.stdout)["errores"][0])
        r = self.run_cli("trozo", "nuevo", "s1", "B.MP4", "--entrada", "30", "--json")      # sin fin: lo rechaza argparse
        self.assertNotEqual(r.returncode, 0)
        r = self.run_cli("trozo", "sustituir", REF, "--por", "Móvil/C.MP4", "--entrada", "3", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("s1/Móvil/C.MP4@3.0", [c["ref"] for c in json.loads(r.stdout)["cambios"]])
        r = self.run_cli("trozo", "sustituir", "s1/B.MP4@5.0", "--por", REF, "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for _ in range(3):
            self.assertEqual(self.run_cli("deshacer", "--json").returncode, 0)
        self.assertEqual(self.bytes_s1(), antes)

    def test_cli_trozo_mover_elegir(self):
        r = self.run_cli("trozo", "estado", REF, "propuesto", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.run_cli("trozo", "mover", REF, "--inicio", "--elegir", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        c = [x for x in json.loads(r.stdout)["cambios"] if x["ref"] == REF][0]
        self.assertEqual(c["campos"]["estado"], {"antes": "propuesto", "despues": "elegido"})
        self.assertEqual(c["campos"]["tras"]["despues"], "inicio")

    def run_encerrado(self, *args, proyecto=None, cwd=None, sin_forzar=False):
        """Como el Claude de la app: con MONTADOR_PROYECTO_FIJO (y, si se pide, MONTADOR_SIN_FORZAR)."""
        env = dict(os.environ, MONTADOR_PYTHON=sys.executable, MONTADOR_PROYECTO_FIJO=os.path.realpath(self.d))
        env.pop("MONTADOR_LOTE", None)
        if sin_forzar:
            env["MONTADOR_SIN_FORZAR"] = "1"
        orden = [LANZADOR, *args] + (["--proyecto", proyecto] if proyecto else [])
        return subprocess.run(orden, capture_output=True, text=True, env=env, cwd=cwd)

    def test_proyecto_fijo_rechaza_otro_proyecto(self):
        otro = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, otro, True)
        with open(os.path.join(otro, "proyecto.json"), "w") as f:
            f.write("{}")
        r = self.run_encerrado("linea", "--json", proyecto=otro)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout), {"errores": ["este Claude solo puede trabajar en el proyecto abierto"]})
        # tampoco vale estar en el directorio de otro proyecto: se usa el fijo
        r = self.run_encerrado("linea", "--json", cwd=otro)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("s1", [s["id"] for s in json.loads(r.stdout)["segmentos"]])
        # el propio proyecto (ruta distinta pero la misma canónica) sí
        enlace = otro + "-enlace"
        os.symlink(self.d, enlace)
        self.addCleanup(os.unlink, enlace)
        r = self.run_encerrado("linea", "--json", proyecto=enlace)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_sin_forzar_rechaza_forzar_pero_no_deshacer(self):
        r = self.run_encerrado("trozo", "voz", REF, "on", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.run_encerrado("deshacer", "--forzar", "--json", sin_forzar=True)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout), {"errores": ["forzar solo se puede desde el botón Deshacer"]})
        r = self.run_encerrado("deshacer", "--json", sin_forzar=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # el botón de la app (sin las variables) sí puede forzar
        r = self.run_cli("deshacer", "--forzar", "--json")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["errores"], ["no hay nada que deshacer"])

    def test_linea_json(self):
        r = self.run_cli("linea", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        seg = {s["id"]: s for s in json.loads(r.stdout)["segmentos"]}
        self.assertIn("s1", seg)
        self.assertEqual(seg["s1"]["tomas"][0]["ref"], REF)

    def test_linea_json_trae_la_descripcion_del_catalogo(self):
        cat = self.leer("catalogo.json")
        for e in cat["entradas"]:
            if e["archivo"] == "A.MP4":
                e["descripcion"] = "La tienda de recuerdos " + "x" * 200
            if e["archivo"] == "F1.jpg":
                e["descripcion"] = "Una foto"
        te.escribir(os.path.join(self.d, "catalogo.json"), cat)
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg",
                                       "compases_por_foto": 1})
        r = self.run_cli("linea", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        seg = {s["id"]: s for s in json.loads(r.stdout)["segmentos"]}
        d = seg["s1"]["tomas"][0]["descripcion"]
        self.assertTrue(d.startswith("La tienda de recuerdos"))
        self.assertLessEqual(len(d), 120)
        fotos = {f["archivo"]: f for f in seg["fotos"]["fotos"]}
        self.assertEqual(fotos["F1.jpg"]["descripcion"], "Una foto")
        self.assertEqual(fotos["F2.jpg"]["descripcion"], "")

    def test_ajustar_y_salida(self):
        r = self.run_cli("trozo", "ajustar", REF, "--salida", "16", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["cambios"][0]["ref"], REF)
        self.assertEqual(self.leer("estudio/s1.json")["trozos"][0]["salida_s"], 16.0)
        r = self.run_cli("trozo", "ajustar", REF, "--salida", "16")  # sin --json: texto
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("cambiado", r.stdout)

    def test_voz_y_estado_con_valor_al_final(self):
        r = self.run_cli("trozo", "voz", REF, "on", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.leer("estudio/s1.json")["trozos"][0]["voz"])
        r = self.run_cli("trozo", "estado", REF, "descartado", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.leer("estudio/s1.json")["trozos"][0]["estado"], "descartado")

    def test_voz_valor_invalido_o_sin_refs(self):
        antes = self.bytes_s1()
        for args in (("maybe",), ("ON",), ()):
            r = self.run_cli("trozo", "voz", REF, *args, "--json") if args else self.run_cli("trozo", "voz", "on", "--json")
            self.assertEqual(r.returncode, 2, (args, r.stderr))
            self.assertTrue(json.loads(r.stdout)["errores"])
        r = self.run_cli("trozo", "voz", REF, "--json")  # un solo argumento: la ref sería el valor
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.bytes_s1(), antes)

    def test_error_codigo_2(self):
        antes = self.bytes_s1()
        r = self.run_cli("trozo", "ajustar", "s1/NoExiste.MP4@3", "--salida", "5", "--json")
        self.assertEqual(r.returncode, 2)
        self.assertTrue(json.loads(r.stdout)["errores"])
        self.assertEqual(self.bytes_s1(), antes)
        r = self.run_cli("trozo", "ajustar", "s1/NoExiste.MP4@3", "--salida", "5")
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.strip())

    def test_comprobar(self):
        r = self.run_cli("segmento", "comprobar", "s1", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("falta_s", json.loads(r.stdout))

    def test_deshacer_cli(self):
        antes = self.bytes_s1()
        self.assertEqual(self.run_cli("trozo", "ajustar", REF, "--salida", "16", "--json").returncode, 0)
        self.assertNotEqual(self.bytes_s1(), antes)
        r = self.run_cli("deshacer", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.bytes_s1(), antes)

    def test_rehacer_cli_y_sin_forzar(self):
        self.assertEqual(self.run_cli("trozo", "ajustar", REF, "--salida", "16", "--json").returncode, 0)
        despues = self.bytes_s1()
        self.assertEqual(self.run_cli("deshacer", "--json").returncode, 0)
        r = self.run_encerrado("rehacer", "--forzar", "--json", sin_forzar=True)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout), {"errores": ["forzar solo se puede desde el botón Rehacer"]})
        r = self.run_encerrado("rehacer", "--json", sin_forzar=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.bytes_s1(), despues)
        r = self.run_cli("rehacer", "--json")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["errores"], ["no hay nada que rehacer"])

    def test_foto_girar_json(self):
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg",
                                            "compases_por_foto": 2})
        r = self.run_cli("foto", "girar", "fotos/F1.jpg", "90", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("lote", json.loads(r.stdout))
        self.assertEqual(self.leer("estudio/fotos.json")["giros"], {"F1.jpg": 90})
        r = self.run_cli("foto", "girar", "fotos/F1.jpg", "-90", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("giros", self.leer("estudio/fotos.json"))
        r = self.run_cli("foto", "orden", "fotos", "F2.jpg", "F1.jpg", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.leer("estudio/fotos.json")["fotos"], ["F2.jpg", "F1.jpg"])
        self.assertEqual(self.run_cli("foto", "compases", "fotos", "3", "--json").returncode, 0)
        self.assertEqual(self.run_cli("foto", "final", "fotos/F1.jpg", "--json").returncode, 0)
        self.assertEqual(self.run_cli("foto", "estado", "fotos/F1.jpg", "quitada", "--json").returncode, 0)
        d = self.leer("estudio/fotos.json")
        self.assertEqual((d["fotos"], d["final"], d["compases_por_foto"]), (["F2.jpg"], "F2.jpg", 3))
        self.assertNotEqual(self.run_cli("foto", "girar", "fotos/F1.jpg", "45", "--json").returncode, 0)

    def test_cli_sonido_zoom_fundido_imagen(self):
        te.escribir(self.fichero("s1"), {"segmento": "s1", "trozos": [te.trozo("A.MP4", 10.0, 18.0),
                                                                    te.trozo("A.MP4", 30.0, 36.0)]})
        refs = [REF, "s1/A.MP4@30.0"]
        antes = self.bytes_s1()
        r = self.run_cli("trozo", "sonido", *refs, "ambiente", "--nivel-db", "-6", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        j = json.loads(r.stdout)
        self.assertEqual(len(j["cambios"]), 2)
        self.assertEqual(j["cambios"][0]["campos"]["sonido"], {"antes": None, "despues": "ambiente"})
        self.assertEqual([(t["sonido"], t["nivel_db"]) for t in self.leer("estudio/s1.json")["trozos"]],
                         [("ambiente", -6)] * 2)
        r = self.run_cli("trozo", "zoom", REF, "acercar", "--pct", "12", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        t = self.leer("estudio/s1.json")["trozos"][0]
        self.assertEqual((t["zoom"], t["zoom_pct"]), ("acercar", 12))
        r = self.run_cli("trozo", "fundido-imagen", *refs, "--entrada", "0.5", "--salida", "1", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        t = self.leer("estudio/s1.json")["trozos"][1]
        self.assertEqual((t["fundido_img_entrada_s"], t["fundido_img_salida_s"]), (0.5, 1))
        r = self.run_cli("trozo", "fundido-imagen", refs[1], "--encadenado", "0.4", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        t = self.leer("estudio/s1.json")["trozos"][1]
        self.assertEqual((t.get("fundido_img_entrada_s"), t["encadenado_s"]), (None, 0.4))
        r = self.run_cli("trozo", "fundidos", refs[1], "--entrada", "0.2", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.run_cli("trozo", "color", refs[1], "--un-color", "azul", "giro=20", "--por-tonos", "luz", "0.5,0.2", "--parpadeo", "40", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        c = self.leer("estudio/s1.json")["trozos"][1]["color"]
        self.assertEqual((c["parpadeo"], c["tonos"], c["colores"][0]["giro"]), (40, {"luz": [[0.5, 0.2]]}, 20))
        for _ in range(6):
            self.assertEqual(self.run_cli("deshacer", "--json").returncode, 0)
        self.assertEqual(self.bytes_s1(), antes)
        # texto (sin --json) y errores: código 2 y no se escribe nada
        r = self.run_cli("trozo", "zoom", REF, "alejar")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("zoom: None -> alejar", r.stdout)
        despues = self.bytes_s1()
        r = self.run_cli("trozo", "color", REF, "--un-color", "marrón", "giro=20", "--json")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no conozco el color «marrón» (hay rojo, naranja", r.stdout)
        for args in (("trozo", "sonido", REF, "ruido"), ("trozo", "sonido", REF, "voz", "--nivel-db", "-6"),
                     ("trozo", "sonido", REF, "ambiente", "--nivel-db", "-40"), ("trozo", "sonido", "ambiente"),
                     ("trozo", "zoom", REF, "dentro"), ("trozo", "zoom", REF, "acercar", "--pct", "50"),
                     ("trozo", "zoom", REF, "ninguno", "--pct", "5"), ("trozo", "fundido-imagen", REF),
                     ("trozo", "fundido-imagen", REF, "--entrada", "2")):
            r = self.run_cli(*args, "--json")
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertTrue(json.loads(r.stdout)["errores"], args)
        self.assertEqual(self.bytes_s1(), despues)

    def test_cli_foto_zoom_y_fundido_imagen(self):
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg",
                                            "compases_por_foto": 2})
        r = self.run_cli("foto", "zoom", "fotos/F1.jpg", "fotos/F2.jpg", "acercar", "--pct", "10", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([c["ref"] for c in json.loads(r.stdout)["cambios"]], ["fotos/F1.jpg", "fotos/F2.jpg"])
        r = self.run_cli("foto", "fundido-imagen", "fotos/F2.jpg", "--encadenado", "0.4", "--json")
        self.assertEqual(self.leer("estudio/fotos.json")["efectos"]["F2.jpg"]["encadenado_s"], 0.4)
        self.run_cli("foto", "fundido-imagen", "fotos/F2.jpg", "--encadenado", "0", "--json")
        r = self.run_cli("foto", "fundido-imagen", "fotos/F1.jpg", "--salida", "0.5", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.leer("estudio/fotos.json")["efectos"], {
            "F1.jpg": {"zoom": "acercar", "zoom_pct": 10, "fundido_img_salida_s": 0.5},
            "F2.jpg": {"zoom": "acercar", "zoom_pct": 10}})
        for args in (("foto", "zoom", "fotos/F1.jpg", "dentro"), ("foto", "zoom", "fotos/NO.jpg", "acercar"),
                     ("foto", "zoom", "F1.jpg", "acercar"), ("foto", "zoom", "fotos/F1.jpg", "s1/F2.jpg", "acercar"),
                     ("foto", "fundido-imagen", "fotos/F1.jpg"), ("foto", "fundido-imagen", "fotos/F1.jpg", "--entrada", "3")):
            r = self.run_cli(*args, "--json")
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
        self.assertEqual(self.run_cli("deshacer", "--json").returncode, 0)
        self.assertNotIn("fundido_img_salida_s", self.leer("estudio/fotos.json")["efectos"]["F1.jpg"])
        r = self.run_cli("foto", "zoom", "fotos/F1.jpg", "predeterminado", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("F1.jpg", self.leer("estudio/fotos.json")["efectos"])
        self.assertEqual(self.run_cli("foto", "zoom", "fotos/F1.jpg", "predeterminado", "--pct", "8", "--json").returncode, 2)
        self.assertEqual(self.run_cli("trozo", "zoom", REF, "predeterminado", "--json").returncode, 2)

    def test_render_no_existe_en_trozo(self):
        r = self.run_cli("trozo", "montar")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("invalid choice", r.stderr)
        r = self.run_cli("segmento", "montar")
        self.assertNotEqual(r.returncode, 0)

    def test_linea_md_nombra_todas_las_ordenes(self):
        with open(os.path.join(RAIZ, "montador", "claude", "linea.md"), encoding="utf-8") as f:
            md = f.read()
        for orden in ("montador linea", "montador trozo ver", "montador trozo ajustar", "montador trozo voz",
                      "montador trozo estado", "montador trozo mover", "montador trozo dividir", "montador trozo ancla",
                      "montador segmento material", "montador trozo nuevo", "montador trozo sustituir",
                      "montador trozo comentario", "montador segmento comprobar", "montador deshacer", "montador rehacer",
                      "montador foto orden", "montador foto estado", "montador foto girar",
                      "montador foto final", "montador foto compases",
                      "montador trozo volumen", "montador trozo duck", "montador trozo fundidos",
                      "montador trozo sonido", "montador trozo zoom", "montador trozo fundido-imagen",
                      "montador foto zoom", "montador foto fundido-imagen",
                      "montador trozo color", "montador foto color", "montador trozo audio", "montador trozo optica"):
            self.assertIn(orden, md)


if __name__ == "__main__":
    unittest.main()
