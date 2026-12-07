"""Núcleo de edición por refs (montador/edicion.py): refs, ediciones, lotes y deshacer. Proyecto sintético de test_estudio."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio as te  # noqa: E402
from montador import edicion, elecciones  # noqa: E402
from montador.edicion import ErrorEdicion  # noqa: E402


class TestEdicion(te.Base):
    def setUp(self):
        super().setUp()
        self.antes_env = os.environ.pop("MONTADOR_LOTE", None)
        self.addCleanup(self._env)
        self.poner([te.trozo("A.MP4", 10.0, 18.0)])

    def _env(self):
        os.environ.pop("MONTADOR_LOTE", None)
        if self.antes_env is not None:
            os.environ["MONTADOR_LOTE"] = self.antes_env

    def poner(self, trozos, sid="s1"):
        te.escribir(self.fichero(sid), {"segmento": sid, "trozos": trozos})

    def trozos(self, sid="s1"):
        return self.leer(f"estudio/{sid}.json")["trozos"]

    def bytes(self, sid="s1"):
        with open(self.fichero(sid), "rb") as f:
            return f.read()

    def test_resolver_ref_exacta_y_tolerancia(self):
        self.assertEqual(edicion.resolver_ref(self.d, "s1/A.MP4@10.3"), ("s1", 0))
        with self.assertRaises(ErrorEdicion):
            edicion.resolver_ref(self.d, "s1/A.MP4@11.0")

    def test_resolver_ref_con_barra_en_archivo(self):
        self.poner([te.trozo("Móvil/C.MP4", 5.0, 9.0)])
        t = self.trozos()[0]
        self.assertEqual(edicion.ref_de("s1", t), "s1/Móvil/C.MP4@5.0")
        self.assertEqual(edicion.resolver_ref(self.d, "s1/Móvil/C.MP4@5.0"), ("s1", 0))

    def test_resolver_ref_ambigua(self):
        self.poner([te.trozo("A.MP4", 10.0, 14.0), te.trozo("A.MP4", 10.4, 18.0)])
        with self.assertRaises(ErrorEdicion) as c:
            edicion.resolver_ref(self.d, "s1/A.MP4@10.2")
        self.assertIn("ambigua", str(c.exception))

    def test_ajustar_duracion_anclas(self):
        for anclar, esperado in (("inicio", (10.0, 14.0)), ("centro", (12.0, 16.0)), ("fin", (14.0, 18.0))):
            with self.subTest(anclar=anclar):
                self.poner([te.trozo("A.MP4", 10.0, 18.0)])
                r = edicion.ajustar(self.d, ["s1/A.MP4@10.0"], duracion=4, anclar=anclar)
                t = self.trozos()[0]
                self.assertEqual((t["entrada_s"], t["salida_s"]), esperado)
                self.assertEqual(r["cambios"][0]["ref_antes"], "s1/A.MP4@10.0")
                self.assertEqual(r["cambios"][0]["ref"], f"s1/A.MP4@{esperado[0]:.1f}")

    def test_ajustar_recorta_al_clip(self):
        edicion.ajustar(self.d, ["s1/A.MP4@10.0"], salida=99)
        self.assertEqual(self.trozos()[0]["salida_s"], 60.0)

    def test_ajustar_invalido_no_escribe(self):
        antes = self.bytes()
        with self.assertRaises(ErrorEdicion):
            edicion.ajustar(self.d, ["s1/A.MP4@10.0"], salida=9.0)
        self.assertEqual(self.bytes(), antes)

    def test_voz_y_estado(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0, voz=True, ancla="estribillo")])
        edicion.fijar_voz(self.d, ["s1/A.MP4@10.0"], False)
        self.assertIs(self.trozos()[0]["voz"], False)
        edicion.fijar_estado(self.d, ["s1/A.MP4@10.0"], "descartado")
        t = self.trozos()[0]
        self.assertEqual((t["estado"], t["ancla"]), ("descartado", None))

    def test_ancla_y_comentario(self):
        edicion.fijar_ancla(self.d, "s1/A.MP4@10.0", "estribillo")
        self.assertEqual(self.trozos()[0]["ancla"], "estribillo")
        edicion.fijar_ancla(self.d, "s1/A.MP4@10.0", "ninguna")
        self.assertIsNone(self.trozos()[0]["ancla"])
        edicion.fijar_comentario(self.d, "s1/A.MP4@10.0", " bonito ")
        self.assertEqual(self.trozos()[0]["comentario"], "bonito")
        edicion.fijar_comentario(self.d, "s1/A.MP4@10.0", "")
        self.assertNotIn("comentario", self.trozos()[0])

    def trio(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0), te.trozo("B.MP4", 5.0, 9.0), te.trozo("Móvil/C.MP4", 20.0, 24.0)])
        return "s1/A.MP4@10.0", "s1/B.MP4@5.0", "s1/Móvil/C.MP4@20.0"

    def test_mover_encadena(self):
        r0, r1, r2 = self.trio()
        edicion.mover(self.d, [r1, r2], tras=r0)
        ts = {t["archivo"]: t for t in self.trozos()}
        self.assertEqual(ts["B.MP4"]["tras"], {"archivo": "A.MP4", "entrada_s": 10.0})
        self.assertEqual(ts["Móvil/C.MP4"]["tras"], {"archivo": "B.MP4", "entrada_s": 5.0})
        edicion.mover(self.d, [r2], inicio=True)
        self.assertEqual({t["archivo"]: t for t in self.trozos()}["Móvil/C.MP4"]["tras"], "inicio")
        edicion.mover(self.d, [r1, r2], en_su_hora=True)
        self.assertTrue(all("tras" not in t for t in self.trozos() if t["archivo"] != "x" and t["archivo"] != "A.MP4"))
        with self.assertRaises(ErrorEdicion):
            edicion.mover(self.d, [r0], tras=r0)

    def test_tras_se_reescribe_al_ajustar(self):
        r0, r1, _ = self.trio()
        edicion.mover(self.d, [r1], tras=r0)
        edicion.ajustar(self.d, [r0], entrada=12.0)
        b = {t["archivo"]: t for t in self.trozos()}["B.MP4"]
        self.assertEqual(b["tras"], {"archivo": "A.MP4", "entrada_s": 12.0})

    def test_descartar_quita_tras_con_aviso(self):
        r0, r1, _ = self.trio()
        edicion.mover(self.d, [r1], tras=r0)
        r = edicion.fijar_estado(self.d, [r0], "descartado")
        self.assertNotIn("tras", {t["archivo"]: t for t in self.trozos()}["B.MP4"])
        self.assertTrue(any("descartado" in a for a in r["avisos"]), r["avisos"])

    def test_lote_agrupa_y_deshace(self):
        r0, r1, _ = self.trio()
        inicial = self.bytes()
        os.environ["MONTADOR_LOTE"] = "x"
        edicion.ajustar(self.d, [r0], duracion=4)
        edicion.fijar_voz(self.d, [r1], True)
        self.assertNotEqual(self.bytes(), inicial)
        r = edicion.deshacer(self.d)
        self.assertEqual((r["lote"], r["pisados"]), ("x", []))
        self.assertEqual(self.bytes(), inicial)
        with self.assertRaises(ErrorEdicion):
            edicion.deshacer(self.d)

    def test_deshacer_avisa_si_pisaria(self):
        self.trio()
        inicial = self.bytes()
        os.environ["MONTADOR_LOTE"] = "y"
        edicion.fijar_voz(self.d, ["s1/A.MP4@10.0"], True)
        te.escribir(self.fichero(), {"segmento": "s1", "trozos": [te.trozo("A.MP4", 1.0, 5.0)]})
        with self.assertRaises(ErrorEdicion) as c:
            edicion.deshacer(self.d)
        self.assertIn("s1.json", str(c.exception))
        r = edicion.deshacer(self.d, forzar=True)
        self.assertEqual(r["pisados"], ["estudio/s1.json"])
        self.assertEqual(self.bytes(), inicial)

    def test_max_lotes(self):
        for k in range(edicion.MAX_LOTES + 1):
            os.environ["MONTADOR_LOTE"] = f"l{k:02d}"
            edicion.fijar_voz(self.d, ["s1/A.MP4@10.0"], k % 2 == 0)
        nombres = {n for _, n in edicion._lotes(self.d)}
        self.assertEqual(len(nombres), edicion.MAX_LOTES)
        self.assertNotIn("l00", nombres)
        self.assertIn("l20", nombres)

    def test_lote_nuevo_por_llamada(self):
        a = edicion.fijar_voz(self.d, ["s1/A.MP4@10.0"], True)["lote"]
        b = edicion.fijar_voz(self.d, ["s1/A.MP4@10.0"], False)["lote"]
        self.assertRegex(a, r"^\d{8}-\d{6}-[0-9a-f]{4}$")
        self.assertNotEqual(a, b)

    def test_consultas(self):
        ls = edicion.resumen_linea(self.d)
        s1 = next(s for s in ls["segmentos"] if s["id"] == "s1")
        self.assertEqual(s1["tomas"][0]["ref"], "s1/A.MP4@10.0")
        v = edicion.ver_trozos(self.d, ["s1/A.MP4@10.0"])[0]
        self.assertEqual((v["ref"], v["duracion_clip_s"]), ("s1/A.MP4@10.0", 60.0))
        c = edicion.comprobar(self.d, "s1")
        self.assertEqual(set(c), {"falta_s", "sobra_s", "avisos", "errores", "tomas"})

    def test_componer_lleva_trozo_entrada(self):
        tramo = elecciones.tramo_del_segmento(self.d, "s1")
        from montador import catalogo
        # el trozo es más largo que el tramo: la toma sale recortada pero conserva la entrada del trozo
        r = elecciones.componer([te.trozo("A.MP4", 10.0, 50.0)], tramo, catalogo.cargar(self.d), [])
        self.assertTrue(r["tomas"])
        self.assertEqual(r["tomas"][0]["trozo_entrada_s"], 10.0)


if __name__ == "__main__":
    unittest.main()
