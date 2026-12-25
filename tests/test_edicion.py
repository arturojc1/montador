"""Núcleo de edición por refs (montador/edicion.py): refs, ediciones, lotes y deshacer. Proyecto sintético de test_estudio."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio as te  # noqa: E402
from montador import edicion, elecciones  # noqa: E402
from montador.api import Api  # noqa: E402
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

    def test_fijar_volumen_y_deshacer(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0), te.trozo("B.MP4", 5.0, 9.0)])
        r = edicion.fijar_volumen(self.d, ["s1/A.MP4@10.0", "s1/B.MP4@5.0"], -12)
        self.assertEqual([t["volumen_db"] for t in self.trozos()], [-12, -12])
        self.assertEqual(len(r["cambios"]), 2)
        with self.assertRaises(ErrorEdicion):
            edicion.fijar_volumen(self.d, ["s1/A.MP4@10.0"], -40)
        with self.assertRaises(ErrorEdicion):
            edicion.fijar_duck(self.d, ["s1/A.MP4@10.0"], -10)
        edicion.fijar_duck(self.d, ["s1/A.MP4@10.0"], -20)
        self.assertEqual(self.trozos()[0]["duck_db"], -20)
        edicion.deshacer(self.d)
        self.assertNotIn("duck_db", self.trozos()[0])
        edicion.deshacer(self.d)
        self.assertNotIn("volumen_db", self.trozos()[0])

    # --- sonido, zoom y fundidos de imagen -----------------------------------------------------------------------------

    def test_sonido_ambiente_con_varios_refs_y_deshacer(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0), te.trozo("B.MP4", 5.0, 9.0, voz=True)])
        antes = self.bytes()
        r = edicion.sonido(self.d, ["s1/A.MP4@10.0", "s1/B.MP4@5.0"], "ambiente")
        a, b = self.trozos()
        self.assertEqual((a["sonido"], b["sonido"], a["voz"], b["voz"]), ("ambiente", "ambiente", False, False))
        self.assertNotIn("nivel_db", a)                  # el nivel por defecto (-12) no se escribe
        self.assertEqual(len(r["cambios"]), 2)
        self.assertEqual(r["cambios"][1]["campos"]["voz"], {"antes": True, "despues": False})
        despues = self.bytes()
        edicion.deshacer(self.d)
        self.assertEqual(self.bytes(), antes)
        edicion.rehacer(self.d)
        self.assertEqual(self.bytes(), despues)

    def test_sonido_nivel_y_valor_por_defecto(self):
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "ambiente", nivel_db=-6)
        self.assertEqual(self.trozos()[0]["nivel_db"], -6)
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "ambiente", nivel_db=-12)       # el de por defecto: se quita
        self.assertNotIn("nivel_db", self.trozos()[0])
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "ambiente", nivel_db=0)
        self.assertEqual(self.trozos()[0]["nivel_db"], 0)
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "ambiente")                       # sin nivel: se respeta el que había
        self.assertEqual(self.trozos()[0]["nivel_db"], 0)

    def test_sonido_voz_y_mudo_son_el_interruptor_de_voz(self):
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "voz")
        t = self.trozos()[0]
        self.assertEqual((t["voz"], "sonido" in t), (True, False))
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "ambiente")
        self.assertEqual(self.trozos()[0]["sonido"], "ambiente")
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "mudo")
        t = self.trozos()[0]
        self.assertEqual((t["voz"], "sonido" in t), (False, False))
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "ambiente")
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "voz")
        t = self.trozos()[0]
        self.assertEqual((t["voz"], "sonido" in t), (True, False))

    def test_sonido_errores_no_escriben(self):
        antes = self.bytes()
        for args in (("ruido", None), ("ambiente", -31), ("ambiente", 1), ("ambiente", "x"), ("voz", -6), ("mudo", -6),
                     (None, None)):
            with self.assertRaises(ErrorEdicion, msg=args):
                edicion.sonido(self.d, ["s1/A.MP4@10.0"], args[0], nivel_db=args[1])
        self.assertEqual(self.bytes(), antes)

    def test_voz_on_quita_el_ambiente_y_su_nivel_y_se_deshace_exacto(self):
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "ambiente", nivel_db=-6)
        ambiente = self.bytes()
        edicion.fijar_voz(self.d, ["s1/A.MP4@10.0"], True)
        t = self.trozos()[0]
        self.assertEqual((t["voz"], "sonido" in t, "nivel_db" in t), (True, False, False))
        edicion.deshacer(self.d)
        self.assertEqual(self.bytes(), ambiente)

    def test_voz_off_no_toca_el_ambiente(self):
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "ambiente", nivel_db=-6)
        antes = self.bytes()
        edicion.fijar_voz(self.d, ["s1/A.MP4@10.0"], False)
        self.assertEqual(self.bytes(), antes)

    def test_sonido_mudo_o_voz_quitan_el_nivel(self):
        for modo in ("mudo", "voz"):
            edicion.sonido(self.d, ["s1/A.MP4@10.0"], "ambiente", nivel_db=-6)
            edicion.sonido(self.d, ["s1/A.MP4@10.0"], modo)
            t = self.trozos()[0]
            self.assertFalse({"sonido", "nivel_db"} & set(t), (modo, t))
            edicion.deshacer(self.d)
            self.assertEqual(self.trozos()[0]["nivel_db"], -6)
            edicion.deshacer(self.d)

    def test_zoom_con_varios_refs_y_deshacer(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0), te.trozo("B.MP4", 5.0, 9.0)])
        antes = self.bytes()
        r = edicion.zoom(self.d, ["s1/A.MP4@10.0", "s1/B.MP4@5.0"], "acercar", pct=12)
        self.assertEqual([(t["zoom"], t["zoom_pct"]) for t in self.trozos()], [("acercar", 12)] * 2)
        self.assertEqual(r["cambios"][0]["campos"]["zoom"], {"antes": None, "despues": "acercar"})
        edicion.zoom(self.d, ["s1/A.MP4@10.0"], "alejar")                 # sin pct: se queda el 12
        self.assertEqual((self.trozos()[0]["zoom"], self.trozos()[0]["zoom_pct"]), ("alejar", 12))
        edicion.zoom(self.d, ["s1/A.MP4@10.0"], "acercar", pct=8)         # el de por defecto: se quita
        self.assertNotIn("zoom_pct", self.trozos()[0])
        edicion.deshacer(self.d)
        edicion.deshacer(self.d)
        edicion.deshacer(self.d)
        self.assertEqual(self.bytes(), antes)

    def test_zoom_ninguno_quita_los_campos(self):
        edicion.zoom(self.d, ["s1/A.MP4@10.0"], "acercar", pct=15)
        edicion.zoom(self.d, ["s1/A.MP4@10.0"], "ninguno")
        t = self.trozos()[0]
        self.assertFalse({"zoom", "zoom_pct"} & set(t), t)

    def test_zoom_errores_no_escriben(self):
        antes = self.bytes()
        for modo, pct in (("dentro", None), (None, None), ("acercar", 1.9), ("acercar", 20.1), ("alejar", "x"),
                          ("acercar", True), ("ninguno", 8)):
            with self.assertRaises(ErrorEdicion, msg=(modo, pct)):
                edicion.zoom(self.d, ["s1/A.MP4@10.0"], modo, pct=pct)
        self.assertEqual(self.bytes(), antes)

    def test_fundido_imagen_parciales_y_cero_lo_quita(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0), te.trozo("B.MP4", 5.0, 9.0)])
        edicion.fundido_imagen(self.d, ["s1/A.MP4@10.0", "s1/B.MP4@5.0"], entrada_s=0.5)
        self.assertEqual([t["fundido_img_entrada_s"] for t in self.trozos()], [0.5, 0.5])
        edicion.fundido_imagen(self.d, ["s1/A.MP4@10.0"], salida_s=0.25)
        t = self.trozos()[0]
        self.assertEqual((t["fundido_img_entrada_s"], t["fundido_img_salida_s"]), (0.5, 0.25))
        edicion.fundido_imagen(self.d, ["s1/A.MP4@10.0"], entrada_s=0)
        t = self.trozos()[0]
        self.assertEqual(("fundido_img_entrada_s" in t, t["fundido_img_salida_s"]), (False, 0.25))
        edicion.deshacer(self.d)
        self.assertEqual(self.trozos()[0]["fundido_img_entrada_s"], 0.5)

    def test_fundido_imagen_errores(self):
        antes = self.bytes()
        for kw in ({}, {"entrada_s": 1.1}, {"salida_s": -0.1}, {"entrada_s": "x"}, {"entrada_s": True}):
            with self.assertRaises(ErrorEdicion, msg=kw):
                edicion.fundido_imagen(self.d, ["s1/A.MP4@10.0"], **kw)
        self.assertEqual(self.bytes(), antes)

    def test_dividir_reparte_los_efectos(self):
        t = te.trozo("A.MP4", 10.0, 18.0)
        t.update(sonido="ambiente", nivel_db=-6, zoom="acercar", zoom_pct=12, fundido_img_entrada_s=0.5,
                 fundido_img_salida_s=0.25)
        self.poner([t])
        edicion.dividir(self.d, "s1/A.MP4@10.0", 14.0)
        a, b = self.trozos()
        for x in (a, b):
            self.assertEqual((x["sonido"], x["nivel_db"], x["zoom"], x["zoom_pct"]), ("ambiente", -6, "acercar", 12))
        self.assertEqual((a.get("fundido_img_entrada_s"), a.get("fundido_img_salida_s")), (0.5, None))
        self.assertEqual((b.get("fundido_img_entrada_s"), b.get("fundido_img_salida_s")), (None, 0.25))

    def test_resumen_linea_sin_efectos_no_los_trae(self):
        tm = next(s for s in edicion.resumen_linea(self.d)["segmentos"] if s["id"] == "s1")["tomas"][0]
        self.assertFalse((set(elecciones.IMAGEN) | {"nivel_db"}) & set(tm), tm)
        self.assertEqual(tm["sonido"], "mudo")

    def test_resumen_linea_cuenta_los_efectos(self):
        edicion.zoom(self.d, ["s1/A.MP4@10.0"], "acercar", pct=12)
        edicion.sonido(self.d, ["s1/A.MP4@10.0"], "ambiente", nivel_db=-6)
        edicion.fundido_imagen(self.d, ["s1/A.MP4@10.0"], salida_s=0.5)
        tm = next(s for s in edicion.resumen_linea(self.d)["segmentos"] if s["id"] == "s1")["tomas"][0]
        self.assertEqual((tm["sonido"], tm["nivel_db"], tm["zoom"], tm["zoom_pct"], tm["fundido_img_salida_s"]),
                         ("ambiente", -6, "acercar", 12, 0.5))
        self.assertNotIn("fundido_img_entrada_s", tm)


    def test_rehacer_devuelve_el_estado_de_despues(self):
        edicion.fijar_volumen(self.d, ["s1/A.MP4@10.0"], -12)
        despues = self.bytes()
        self.assertFalse(edicion.hay_rehacer(self.d))
        r = edicion.deshacer(self.d)
        self.assertTrue(r["hay_rehacer"])
        self.assertFalse(r["hay_deshacer"])
        self.assertNotIn("volumen_db", self.trozos()[0])
        r = edicion.rehacer(self.d)
        self.assertEqual(self.bytes(), despues)
        self.assertEqual(r["ficheros"], ["estudio/s1.json"])
        self.assertEqual((r["hay_deshacer"], r["hay_rehacer"]), (True, False))
        # y se puede volver a deshacer
        edicion.deshacer(self.d)
        self.assertNotIn("volumen_db", self.trozos()[0])

    def test_dos_deshacer_dos_rehacer_en_orden_inverso(self):
        edicion.fijar_volumen(self.d, ["s1/A.MP4@10.0"], -12)
        uno = self.bytes()
        edicion.fijar_duck(self.d, ["s1/A.MP4@10.0"], -20)
        dos = self.bytes()
        edicion.deshacer(self.d)
        edicion.deshacer(self.d)
        edicion.rehacer(self.d)
        self.assertEqual(self.bytes(), uno)
        edicion.rehacer(self.d)
        self.assertEqual(self.bytes(), dos)
        with self.assertRaises(ErrorEdicion) as c:
            edicion.rehacer(self.d)
        self.assertEqual(c.exception.errores, ["no hay nada que rehacer"])

    def test_rehacer_con_el_lote_ilegible_da_error_claro(self):
        edicion.fijar_volumen(self.d, ["s1/A.MP4@10.0"], -12)
        edicion.deshacer(self.d)
        lista = edicion._deshechos(self.d)
        # el lote se listó, pero su lote.json ya no se lee
        with mock.patch.object(edicion, "_deshechos", lambda d: lista), \
                mock.patch.object(edicion, "_leer_lote", lambda carpeta: None):
            with self.assertRaises(ErrorEdicion) as c:
                edicion.rehacer(self.d)
        self.assertIn("no se puede leer", c.exception.errores[0])

    def test_edicion_nueva_vacia_la_pila_de_rehacer(self):
        edicion.fijar_volumen(self.d, ["s1/A.MP4@10.0"], -12)
        edicion.deshacer(self.d)
        self.assertTrue(edicion.hay_rehacer(self.d))
        edicion.fijar_duck(self.d, ["s1/A.MP4@10.0"], -20)
        self.assertFalse(edicion.hay_rehacer(self.d))
        with self.assertRaises(ErrorEdicion) as c:
            edicion.rehacer(self.d)
        self.assertEqual(c.exception.errores, ["no hay nada que rehacer"])

    def test_rehacer_con_ficheros_cambiados_pide_forzar(self):
        edicion.fijar_volumen(self.d, ["s1/A.MP4@10.0"], -12)
        despues = self.bytes()
        edicion.deshacer(self.d)
        self.poner([te.trozo("A.MP4", 10.0, 17.0)])
        with self.assertRaises(ErrorEdicion) as c:
            edicion.rehacer(self.d)
        self.assertIn("usa forzar", c.exception.errores[0])
        r = edicion.rehacer(self.d, forzar=True)
        self.assertEqual(r["pisados"], ["estudio/s1.json"])
        self.assertEqual(self.bytes(), despues)

    def pila_json(self):
        with open(os.path.join(self.d, edicion.DIR_DESHACER, edicion.PILA_JSON), encoding="utf-8") as f:
            return json.load(f)

    def test_pila_json_se_mantiene_y_se_reconstruye(self):
        edicion.fijar_volumen(self.d, ["s1/A.MP4@10.0"], -12)
        self.assertEqual(self.pila_json(), {"hay_deshacer": True, "hay_rehacer": False})
        edicion.deshacer(self.d)
        self.assertEqual(self.pila_json(), {"hay_deshacer": False, "hay_rehacer": True})
        edicion.rehacer(self.d)
        self.assertEqual(self.pila_json(), {"hay_deshacer": True, "hay_rehacer": False})
        edicion.deshacer(self.d)
        edicion.fijar_duck(self.d, ["s1/A.MP4@10.0"], -20)
        self.assertEqual(self.pila_json(), {"hay_deshacer": True, "hay_rehacer": False})
        edicion.deshacer(self.d)
        # borrado o roto: se recalcula una vez y se reescribe
        ruta = os.path.join(self.d, edicion.DIR_DESHACER, edicion.PILA_JSON)
        for contenido in (None, b"{no es json", b'{"hay_deshacer": 1}'):
            if contenido is None:
                os.unlink(ruta)
            else:
                with open(ruta, "wb") as f:
                    f.write(contenido)
            self.assertEqual((edicion.hay_deshacer(self.d), edicion.hay_rehacer(self.d)), (False, True))
            self.assertEqual(self.pila_json(), {"hay_deshacer": False, "hay_rehacer": True})

    def test_pila_json_no_cambia_si_la_edicion_falla(self):
        refs = self.dos_segmentos()
        edicion.fijar_volumen(self.d, refs[:1], -12)
        edicion.deshacer(self.d)
        with self.fallar("otro"), self.assertRaises(ErrorEdicion):
            edicion.fijar_voz(self.d, refs, True)
        self.assertEqual(self.pila_json(), {"hay_deshacer": False, "hay_rehacer": True})

    def test_mismo_id_que_un_deshecho_no_lo_pierde_si_la_edicion_falla_o_no_cambia(self):
        refs = self.dos_segmentos()
        os.environ["MONTADOR_LOTE"] = "z"
        edicion.fijar_volumen(self.d, refs[:1], -12)
        despues = self.bytes("s1")
        edicion.deshacer(self.d)
        # falla
        with self.fallar("otro"), self.assertRaises(ErrorEdicion):
            edicion.fijar_voz(self.d, refs, True)
        self.assertTrue(edicion.hay_rehacer(self.d))
        # no cambia nada (el volumen ya es el de por defecto)
        edicion.fijar_volumen(self.d, refs[:1], 0)
        self.assertTrue(edicion.hay_rehacer(self.d))
        self.assertEqual(os.listdir(os.path.join(self.d, edicion.DIR_DESHACER, "z")).count("lote.json"), 1)
        edicion.rehacer(self.d)
        self.assertEqual(self.bytes("s1"), despues)
        # y una edición real con ese id sí la vacía
        edicion.deshacer(self.d)
        edicion.fijar_duck(self.d, refs[:1], -20)
        self.assertFalse(edicion.hay_rehacer(self.d))
        self.assertEqual([n for n in os.listdir(os.path.join(self.d, edicion.DIR_DESHACER)) if n != edicion.PILA_JSON], ["z"])

    def test_recalculo_de_pila_no_pisa_una_valida(self):
        edicion.fijar_volumen(self.d, ["s1/A.MP4@10.0"], -12)
        ruta = os.path.join(self.d, edicion.DIR_DESHACER, edicion.PILA_JSON)
        os.unlink(ruta)
        # otra operación escribe la pila correcta justo cuando el sondeo iba a recalcular
        original = edicion._leer_pila
        llamadas = []

        def leer(d):
            llamadas.append(1)
            if len(llamadas) == 1:
                resultado = original(d)      # None: no existe
                edicion._escribir_pila(d)    # la operación la deja escrita
                os.utime(ruta)
                return resultado
            return original(d)
        with mock.patch.object(edicion, "_leer_pila", leer), \
                mock.patch.object(edicion, "_escribir_pila", wraps=edicion._escribir_pila) as esc:
            self.assertTrue(edicion.hay_deshacer(self.d))
        # el recálculo bajo cerrojo vio la pila válida y no volvió a escribir (solo la escritura simulada de arriba)
        self.assertEqual(esc.call_count, 1)

    def test_desaparcar_no_enmascara_la_excepcion(self):
        carpeta = os.path.join(self.d, "x")
        edicion._desaparcar(carpeta, carpeta + "~deshecho")      # no existe: no hace nada

    def test_fallo_al_instantanear_devuelve_el_deshecho_a_su_sitio(self):
        refs = self.dos_segmentos()
        os.environ["MONTADOR_LOTE"] = "z"
        edicion.fijar_volumen(self.d, refs[:1], -12)
        edicion.deshacer(self.d)
        with mock.patch.object(edicion, "_instantanea", side_effect=OSError("disco")), \
                self.assertRaises(OSError):
            edicion.fijar_duck(self.d, refs[:1], -20)
        base = os.path.join(self.d, edicion.DIR_DESHACER)
        self.assertEqual(sorted(n for n in os.listdir(base) if n != edicion.PILA_JSON), ["z"])
        self.assertTrue(edicion.hay_rehacer(self.d))
        edicion.rehacer(self.d)

    def test_volumen_por_defecto_quita_el_campo(self):
        edicion.fijar_volumen(self.d, ["s1/A.MP4@10.0"], -6)
        edicion.fijar_volumen(self.d, ["s1/A.MP4@10.0"], 0)
        edicion.fijar_duck(self.d, ["s1/A.MP4@10.0"], -20)
        edicion.fijar_duck(self.d, ["s1/A.MP4@10.0"], -14)
        self.assertEqual(set(self.trozos()[0]), set(elecciones.CAMPOS))

    def test_fundidos_parciales(self):
        edicion.fijar_fundidos(self.d, ["s1/A.MP4@10.0"], entrada_s=0.5)
        t = self.trozos()[0]
        self.assertEqual(t["fundido_entrada_s"], 0.5)
        self.assertNotIn("fundido_salida_s", t)
        edicion.fijar_fundidos(self.d, ["s1/A.MP4@10.0"], salida_s=0.25)
        t = self.trozos()[0]
        self.assertEqual((t["fundido_entrada_s"], t["fundido_salida_s"]), (0.5, 0.25))
        edicion.fijar_fundidos(self.d, ["s1/A.MP4@10.0"], entrada_s=0)
        self.assertNotIn("fundido_entrada_s", self.trozos()[0])
        with self.assertRaises(ErrorEdicion):
            edicion.fijar_fundidos(self.d, ["s1/A.MP4@10.0"], entrada_s=2)
        with self.assertRaises(ErrorEdicion):
            edicion.fijar_fundidos(self.d, ["s1/A.MP4@10.0"])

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

    def test_resolver_ref_desempate_exacto(self):
        self.poner([te.trozo("A.MP4", 10.0, 14.0), te.trozo("A.MP4", 10.4, 18.0)])
        self.assertEqual(edicion.resolver_ref(self.d, "s1/A.MP4@10.0"), ("s1", 0))
        self.assertEqual(edicion.resolver_ref(self.d, "s1/A.MP4@10.4"), ("s1", 1))
        with self.assertRaises(ErrorEdicion) as c:
            edicion.resolver_ref(self.d, "s1/A.MP4@10.2")
        self.assertIn("ambigua", str(c.exception))

    def test_resolver_ref_tolerancia_justa(self):
        self.assertEqual(edicion.resolver_ref(self.d, "s1/A.MP4@10.6"), ("s1", 0))
        self.assertEqual(edicion.resolver_ref(self.d, "s1/A.MP4@9.4"), ("s1", 0))
        with self.assertRaises(ErrorEdicion):
            edicion.resolver_ref(self.d, "s1/A.MP4@10.7")

    def dos_segmentos(self):
        te.escribir(os.path.join(self.d, "estudio", "musica.json"), {"segmentos": {
            "s1": {"cancion": "Clics", "tramo": {"inicio_s": 100.0, "fin_s": 120.0}, "auto": True},
            "otro": {"cancion": "Clics", "tramo": {"inicio_s": 0.0, "fin_s": 20.0}, "auto": True}}})
        self.poner([te.trozo("A.MP4", 10.0, 18.0)], "otro")
        return ["s1/A.MP4@10.0", "otro/A.MP4@10.0"]

    def fallar(self, sid):
        original = Api.llamar

        def llamar(api, op, args):
            if op == "guardar" and args.get("sid") == sid:
                return 400, {"errores": ["boom"]}
            return original(api, op, args)
        return mock.patch.object(Api, "llamar", llamar)

    def test_fallo_en_segundo_segmento_revierte(self):
        refs = self.dos_segmentos()
        antes = (self.bytes("s1"), self.bytes("otro"))
        with self.fallar("otro"), self.assertRaises(ErrorEdicion) as c:
            edicion.fijar_voz(self.d, refs, True)
        self.assertEqual(c.exception.errores, ["boom"])
        self.assertEqual((self.bytes("s1"), self.bytes("otro")), antes)
        self.assertEqual(edicion._lotes(self.d), [])

    def test_fallo_no_deja_lote_vacio(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0)])
        antes = self.bytes()
        with self.fallar("s1"), self.assertRaises(ErrorEdicion):
            edicion.fijar_voz(self.d, ["s1/A.MP4@10.0"], True)
        self.assertEqual(self.bytes(), antes)
        self.assertEqual(edicion._lotes(self.d), [])
        with self.assertRaises(ErrorEdicion):
            edicion.deshacer(self.d)

    def test_fallo_en_lote_existente_lo_deja_como_estaba(self):
        refs = self.dos_segmentos()
        os.environ["MONTADOR_LOTE"] = "z"
        edicion.fijar_voz(self.d, refs[:1], True)
        tras_1 = self.bytes("s1")
        lote_json = open(os.path.join(self.d, ".cache", "deshacer", "z", "lote.json"), "rb").read()
        with self.fallar("otro"), self.assertRaises(ErrorEdicion):
            edicion.ajustar(self.d, refs, duracion=4)
        self.assertEqual(self.bytes("s1"), tras_1)
        self.assertEqual(open(os.path.join(self.d, ".cache", "deshacer", "z", "lote.json"), "rb").read(), lote_json)
        edicion.deshacer(self.d)

    def test_ajustar_duracion_anclas(self):
        for anclar, esperado in (("inicio", (10.0, 14.0)), ("centro", (12.0, 16.0)), ("fin", (14.0, 18.0))):
            with self.subTest(anclar=anclar):
                self.poner([te.trozo("A.MP4", 10.0, 18.0)])
                r = edicion.ajustar(self.d, ["s1/A.MP4@10.0"], duracion=4, anclar=anclar)
                t = self.trozos()[0]
                self.assertEqual((t["entrada_s"], t["salida_s"]), esperado)
                self.assertEqual(r["cambios"][0]["ref_antes"], "s1/A.MP4@10.0")
                self.assertEqual(r["cambios"][0]["ref"], f"s1/A.MP4@{esperado[0]:.1f}")

    def test_refs_repetidas_se_rechazan(self):
        antes = self.bytes()
        for refs in (["s1/A.MP4@10.0", "s1/A.MP4@10.0"], ["s1/A.MP4@10.0", "s1/A.MP4@10.3"]):   # igual o dentro de la tolerancia
            with self.subTest(refs=refs), self.assertRaises(ErrorEdicion) as c:
                edicion.fijar_voz(self.d, refs, True)
            self.assertIn("repetida", str(c.exception.errores))
        self.assertEqual(self.bytes(), antes)
        self.assertEqual(edicion._lotes(self.d), [])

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

    def test_dividir_en_dos_y_deshacer(self):
        previo = self.bytes()
        r = edicion.dividir(self.d, "s1/A.MP4@10.0", 14.0)
        ts = self.trozos()
        self.assertEqual([(t["entrada_s"], t["salida_s"]) for t in ts], [(10.0, 14.0), (14.0, 18.0)])
        self.assertEqual(ts[1]["tras"], {"archivo": "A.MP4", "entrada_s": 10.0})
        self.assertEqual([c["ref_antes"] for c in r["cambios"]], ["s1/A.MP4@10.0", None])
        self.assertEqual([c["ref"] for c in r["cambios"]], ["s1/A.MP4@10.0", "s1/A.MP4@14.0"])
        edicion.deshacer(self.d)
        self.assertEqual(self.bytes(), previo)

    def test_dividir_mitad_corta_rechaza_sin_lote(self):
        previo = self.bytes()
        with self.assertRaises(ErrorEdicion) as c:
            edicion.dividir(self.d, "s1/A.MP4@10.0", 10.5)
        self.assertIn("cada mitad necesita al menos 2,0 s", c.exception.errores[0])
        with self.assertRaises(ErrorEdicion):
            edicion.dividir(self.d, "s1/A.MP4@10.0", 18.0)
        self.assertEqual(self.bytes(), previo)
        self.assertEqual(edicion._lotes(self.d), [])

    def test_dividir_la_apertura_deja_las_dos_mitades_delante_y_tras_van_a_la_segunda(self):
        t = te.trozo("A.MP4", 10.0, 18.0, ancla="apertura")
        otro = te.trozo("B.MP4", 5.0, 9.0)
        otro["tras"] = {"archivo": "A.MP4", "entrada_s": 10.0}
        self.poner([t, otro])
        edicion.dividir(self.d, "s1/A.MP4@10.0", 14.0)
        ts = {(x["archivo"], x["entrada_s"]): x for x in self.trozos()}
        self.assertEqual(ts[("A.MP4", 10.0)]["ancla"], "apertura")
        self.assertEqual(ts[("A.MP4", 14.0)]["ancla"], "apertura")
        self.assertEqual(ts[("B.MP4", 5.0)]["tras"], {"archivo": "A.MP4", "entrada_s": 10.0})   # el ancla no ordena

    def _orden(self):
        a = Api(self.d)
        return [(t["archivo"], t["entrada_s"]) for t in a.llamar("vista", {"sid": "s1", "trozos": self.trozos()})[1]["tomas"]]

    def test_dividir_con_dependientes_antes_y_despues(self):
        b = te.trozo("B.MP4", 5.0, 9.0)
        b["tras"] = {"archivo": "A.MP4", "entrada_s": 10.0}
        c = te.trozo("Móvil/C.MP4", 20.0, 24.0)
        c["tras"] = {"archivo": "A.MP4", "entrada_s": 10.0}
        self.poner([b, te.trozo("A.MP4", 10.0, 18.0), c])      # B antes de A en la lista; C después
        edicion.dividir(self.d, "s1/A.MP4@10.0", 14.0)
        ts = {(t["archivo"], t["entrada_s"]): t for t in self.trozos()}
        self.assertEqual(ts[("B.MP4", 5.0)]["tras"], {"archivo": "A.MP4", "entrada_s": 14.0})
        self.assertEqual(ts[("Móvil/C.MP4", 20.0)]["tras"], {"archivo": "A.MP4", "entrada_s": 14.0})
        o = self._orden()
        self.assertEqual(o[:2], [("A.MP4", 10.0), ("A.MP4", 14.0)])

    def test_dividir_ancla_final_va_a_la_segunda(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0, ancla="final")])
        r = edicion.dividir(self.d, "s1/A.MP4@10.0", 14.0)
        a, b = self.trozos()
        self.assertEqual((a["ancla"], b["ancla"], "tras" in b), (None, "final", False))
        self.assertTrue(any("final" in x for x in r["avisos"]), r["avisos"])
        self.assertFalse(any("ya no está elegido" in x for x in r["avisos"]))

    def test_dividir_la_apertura(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0, ancla="apertura")])
        r = edicion.dividir(self.d, "s1/A.MP4@10.0", 14.0)
        a, b = self.trozos()
        self.assertEqual((a["ancla"], b["ancla"], "tras" in b, r["avisos"]), ("apertura", "apertura", False, []))
        edicion.dividir(self.d, "s1/A.MP4@10.0", 10.5)               # antes de la música no manda el compás
        self.assertEqual(self._orden()[:3], [("A.MP4", 10.0), ("A.MP4", 10.5), ("A.MP4", 14.0)])

    def test_minimo_se_redondea_hacia_arriba(self):
        self.assertEqual(edicion._arriba(1.94), "2,0 s")
        self.assertEqual(edicion._arriba(2.0), "2,0 s")
        self.assertEqual(edicion._arriba(2.01), "2,1 s")

    def test_dividir_copia_sonido(self):
        t = te.trozo("A.MP4", 10.0, 18.0, voz=True)
        t.update(volumen_db=-6.0, duck_db=-20.0, fundido_entrada_s=0.5, fundido_salida_s=0.8, comentario="hola")
        self.poner([t])
        edicion.dividir(self.d, "s1/A.MP4@10.0", 14.0)
        a, b = self.trozos()
        for x in (a, b):
            self.assertIs(x["voz"], True)
            self.assertEqual((x["volumen_db"], x["duck_db"], x["estado"]), (-6.0, -20.0, "elegido"))
        self.assertEqual((a.get("fundido_entrada_s"), a.get("fundido_salida_s")), (0.5, None))
        self.assertEqual((b.get("fundido_entrada_s"), b.get("fundido_salida_s")), (None, 0.8))
        self.assertEqual((a["comentario"], "comentario" in b), ("hola", False))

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

    def _lotes_hasta(self, n):
        for k in range(n):
            os.environ["MONTADOR_LOTE"] = f"l{k:03d}"
            edicion.fijar_voz(self.d, ["s1/A.MP4@10.0"], k % 2 == 0)
        return {x for _, x in edicion._lotes(self.d)}

    def test_max_lotes(self):
        self.assertEqual(edicion.MAX_LOTES, 200)
        nombres = self._lotes_hasta(21)
        self.assertEqual(len(nombres), 21)      # el 21.º no echa al 1.º
        self.assertIn("l000", nombres)

    def test_poda_solo_pasados_max_lotes(self):
        nombres = self._lotes_hasta(edicion.MAX_LOTES)
        self.assertEqual(len(nombres), edicion.MAX_LOTES)
        self.assertIn("l000", nombres)
        os.environ["MONTADOR_LOTE"] = "extra"
        edicion.fijar_voz(self.d, ["s1/A.MP4@10.0"], True)      # la última dejó voz=False: esta sí cambia
        nombres = {x for _, x in edicion._lotes(self.d)}
        self.assertEqual(len(nombres), edicion.MAX_LOTES)
        self.assertNotIn("l000", nombres)
        self.assertIn("extra", nombres)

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

    def test_componer_lleva_trozo_salida(self):
        tramo = elecciones.tramo_del_segmento(self.d, "s1")
        from montador import catalogo
        # la salida del trozo (no la de la toma recortada y centrada) permite saber hasta dónde se puede estirar hacia atrás
        r = elecciones.componer([te.trozo("A.MP4", 10.0, 50.0)], tramo, catalogo.cargar(self.d), [])
        self.assertEqual(r["tomas"][0]["trozo_salida_s"], 50.0)
        self.assertLess(r["tomas"][0]["salida_s"], 50.0)

    def test_componer_lleva_tras(self):
        tramo = elecciones.tramo_del_segmento(self.d, "s1")
        from montador import catalogo
        t = te.trozo("A.MP4", 10.0, 50.0)
        t["tras"] = "inicio"
        r = elecciones.componer([t], tramo, catalogo.cargar(self.d), [])
        self.assertEqual(r["tomas"][0]["tras"], "inicio")
        r = elecciones.componer([te.trozo("A.MP4", 10.0, 50.0)], tramo, catalogo.cargar(self.d), [])
        self.assertNotIn("tras", r["tomas"][0])


class TestMaterial(te.Base):
    """Fase C: `material` (cajón), `nuevo` y `sustituir`. s1: vídeos B (09:00), A (10:00) y Móvil/C (11:00), de 60 s,
    y un tramo de 10 compases de 2 s (dos compases: 4 s, más MARGEN_2C)."""
    poner, trozos, bytes = TestEdicion.poner, TestEdicion.trozos, TestEdicion.bytes

    def setUp(self):
        super().setUp()
        self.antes_env = os.environ.pop("MONTADOR_LOTE", None)
        self.addCleanup(TestEdicion._env, self)
        self.poner([te.trozo("A.MP4", 10.0, 18.0)])

    def test_material_por_orden_de_grabacion_con_rangos(self):
        t3 = dict(te.trozo("A.MP4", 40.0, 44.0, estado="descartado", voz=True), comentario="nota")
        t3["tras"] = "inicio"
        t2 = dict(te.trozo("A.MP4", 30.0, 34.0, estado="propuesto"), tras={"archivo": "A.MP4", "entrada_s": 10.0})
        self.poner([te.trozo("A.MP4", 10.0, 18.0), t2, t3])
        m = edicion.material(self.d, "s1")
        self.assertEqual([x["archivo"] for x in m], ["B.MP4", "A.MP4", "Móvil/C.MP4"])
        a = m[1]
        self.assertEqual(a["rangos"], [
            {"ref": "s1/A.MP4@10.0", "entrada_s": 10.0, "salida_s": 18.0, "estado": "elegido", "voz": False, "sonido": None,
             "tras": None, "comentario": ""},
            {"ref": "s1/A.MP4@30.0", "entrada_s": 30.0, "salida_s": 34.0, "estado": "propuesto", "voz": False, "sonido": None,
             "tras": {"archivo": "A.MP4", "entrada_s": 10.0}, "comentario": ""},
            {"ref": "s1/A.MP4@40.0", "entrada_s": 40.0, "salida_s": 44.0, "estado": "descartado", "voz": True, "sonido": None,
             "tras": "inicio", "comentario": "nota"}])
        self.assertEqual((a["duracion_s"], a["hora"], a["dia"], a["descripcion"]), (60.0, "10:00", 1, "clip A.MP4"))
        self.assertIn("fecha", a)
        self.assertIn("proxy", a)
        self.assertEqual(m[0]["rangos"], [])
        self.assertEqual(m[0]["hora"], "09:00")

    def test_material_sin_estudio_y_segmento_no_de_clips(self):
        os.unlink(self.fichero("s1"))
        self.assertEqual([x["rangos"] for x in edicion.material(self.d, "s1")], [[], [], []])
        with self.assertRaises(ErrorEdicion):
            edicion.material(self.d, "fotos")
        with self.assertRaises(ErrorEdicion):
            edicion.material(self.d, "nada")

    def test_material_en_la_api(self):
        s, r = Api(self.d).llamar("material", {"sid": "s1"})
        self.assertEqual(s, 200)
        self.assertEqual(r["sid"], "s1")
        self.assertEqual([x["archivo"] for x in r["material"]], ["B.MP4", "A.MP4", "Móvil/C.MP4"])
        s, r = Api(self.d).llamar("material", {"sid": "fotos"})
        self.assertEqual(s, 404)

    # --- nuevo ---
    def test_nuevo_con_salida_en_su_hora(self):
        r = edicion.nuevo(self.d, "s1", "B.MP4", 5.0, salida_s=9.0)
        self.assertEqual([c["ref"] for c in r["cambios"]], ["s1/B.MP4@5.0"])
        self.assertIsNone(r["cambios"][0]["ref_antes"])
        t = [x for x in self.trozos() if x["archivo"] == "B.MP4"][0]
        self.assertEqual((t["entrada_s"], t["salida_s"], t["estado"], t["origen"], t["voz"], t["ancla"]),
                         (5.0, 9.0, "elegido", "añadido", False, None))
        self.assertNotIn("tras", t)

    def test_nuevo_con_duracion_y_voz(self):
        edicion.nuevo(self.d, "s1", "B.MP4", 5.0, duracion_s=4.5, voz=True)
        t = [x for x in self.trozos() if x["archivo"] == "B.MP4"][0]
        self.assertEqual((t["salida_s"], t["voz"]), (9.5, True))

    def test_nuevo_con_compases_usa_el_maximo_del_tramo_mas_margen(self):
        edicion.nuevo(self.d, "s1", "B.MP4", 5.0, compases=2)
        t = [x for x in self.trozos() if x["archivo"] == "B.MP4"][0]
        self.assertAlmostEqual(t["salida_s"] - t["entrada_s"], 4.05, places=3)
        edicion.nuevo(self.d, "s1", "Móvil/C.MP4", 5.0, compases=3)
        t = [x for x in self.trozos() if x["archivo"] == "Móvil/C.MP4"][0]
        self.assertAlmostEqual(t["salida_s"] - t["entrada_s"], 6.05, places=3)

    def test_nuevo_con_compases_sin_tramo_son_4_s(self):
        te.escribir(os.path.join(self.d, "estudio", "musica.json"), {"segmentos": {}})
        # sin tramo no se puede componer: el segmento no se guarda, pero el cálculo cae a 4 s
        self.assertEqual(edicion._largo_compases(None, 2), (4.0, None))

    def test_nuevo_con_mas_compases_que_el_tramo_usa_el_tramo_entero_con_aviso(self):
        r = edicion.nuevo(self.d, "s1", "B.MP4", 5.0, compases=50)
        t = [x for x in self.trozos() if x["archivo"] == "B.MP4"][0]
        self.assertAlmostEqual(t["salida_s"] - t["entrada_s"], 20.05, places=3)
        self.assertTrue(any("10 compases" in a and "50" in a for a in r["avisos"]), r["avisos"])

    def test_nuevo_en_segmento_lleno_avisa_de_lo_que_sobra(self):
        self.poner([te.trozo("B.MP4", 5.0, 9.05), te.trozo("A.MP4", 10.0, 14.05), te.trozo("Móvil/C.MP4", 5.0, 9.05),
                    te.trozo("B.MP4", 20.0, 24.05), te.trozo("A.MP4", 30.0, 34.05)])
        r = edicion.nuevo(self.d, "s1", "Móvil/C.MP4", 20.0, compases=2)
        self.assertTrue(any("sobra material" in a for a in r["avisos"]), r["avisos"])   # el aviso del motor, que no se pierde
        self.assertEqual(len(self.trozos()), 6)

    def test_mover_con_elegir_es_atomico(self):
        # un propuesto entra en el montaje (estado + sitio) en un solo lote, con los avisos del motor
        self.poner([te.trozo("B.MP4", 5.0, 9.05), te.trozo("A.MP4", 10.0, 14.05), te.trozo("Móvil/C.MP4", 5.0, 9.05),
                    te.trozo("B.MP4", 20.0, 24.05), te.trozo("A.MP4", 40.0, 44.05),
                    te.trozo("A.MP4", 30.0, 34.05, estado="propuesto")])
        previo = self.bytes()
        r = edicion.mover(self.d, ["s1/A.MP4@30.0"], tras="s1/B.MP4@5.0", elegir=True)
        t = [x for x in self.trozos() if x["entrada_s"] == 30.0][0]
        self.assertEqual((t["estado"], t["tras"]), ("elegido", {"archivo": "B.MP4", "entrada_s": 5.0}))
        self.assertTrue(any("sobra material" in a for a in r["avisos"]), r["avisos"])
        self.assertEqual(len([c for c in r["cambios"] if c["ref"] == "s1/A.MP4@30.0"]), 1)
        edicion.deshacer(self.d)                                    # un solo deshacer lo devuelve todo
        self.assertEqual(self.bytes(), previo)
        edicion.rehacer(self.d)                                     # y un solo rehacer
        self.assertEqual([x["estado"] for x in self.trozos() if x["entrada_s"] == 30.0], ["elegido"])

    def test_mover_con_elegir_invalido_no_deja_nada_a_medias(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0), te.trozo("B.MP4", 5.0, 9.0, estado="propuesto")])
        previo = self.bytes()
        with self.assertRaises(ErrorEdicion):
            edicion.mover(self.d, ["s1/B.MP4@5.0"], tras="s1/B.MP4@5.0", elegir=True)       # tras sí mismo
        with self.assertRaises(ErrorEdicion):
            edicion.mover(self.d, ["s1/B.MP4@5.0"], elegir=True)                             # sin destino
        self.assertEqual(self.bytes(), previo)
        self.assertEqual([x["estado"] for x in self.trozos()], ["elegido", "propuesto"])

    def test_mover_elegir_por_la_api(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0), te.trozo("B.MP4", 5.0, 9.0, estado="propuesto")])
        s, r = Api(self.d).llamar("editar", {"accion": "mover", "refs": ["s1/B.MP4@5.0"], "inicio": True, "elegir": True})
        self.assertEqual(s, 200, r)
        b = [x for x in self.trozos() if x["archivo"] == "B.MP4"][0]
        self.assertEqual((b["estado"], b["tras"]), ("elegido", "inicio"))

    def orden(self):
        """Los trozos elegidos del segmento en el orden en que sonarán (la regla del estudio: `_claves_orden`)."""
        ts = [t for t in self.trozos() if t["estado"] == "elegido"]
        cs = [dict(t, _i=i, _inicio={"B.MP4": 0, "A.MP4": 100, "Móvil/C.MP4": 200}[t["archivo"]] + t["entrada_s"])
              for i, t in enumerate(ts)]
        claves, _ = elecciones._claves_orden(cs)
        return [f'{t["archivo"].split("/")[-1][0]}{t["entrada_s"]:g}' for _, t in sorted(zip((claves[c["_i"]] for c in cs), ts), key=lambda x: x[0])]

    def test_nuevo_en_el_mismo_hueco_dos_veces_queda_donde_se_soltó(self):
        self.poner([te.trozo("B.MP4", 5.0, 9.05), te.trozo("A.MP4", 10.0, 14.05)])
        edicion.nuevo(self.d, "s1", "Móvil/C.MP4", 3.0, duracion_s=4, tras="s1/B.MP4@5.0")
        self.assertEqual(self.orden(), ["B5", "C3", "A10"])
        edicion.nuevo(self.d, "s1", "B.MP4", 30.0, duracion_s=4, tras="s1/B.MP4@5.0")      # otra vez en el hueco B|…
        self.assertEqual(self.orden(), ["B5", "B30", "C3", "A10"])                          # justo tras B, no tras M
        edicion.deshacer(self.d)
        self.assertEqual(self.orden(), ["B5", "C3", "A10"])

    def test_nuevo_dos_veces_al_principio_la_ultima_va_la_primera(self):
        self.poner([te.trozo("B.MP4", 5.0, 9.05), te.trozo("A.MP4", 10.0, 14.05)])
        edicion.nuevo(self.d, "s1", "Móvil/C.MP4", 3.0, duracion_s=4, inicio=True)
        edicion.nuevo(self.d, "s1", "B.MP4", 30.0, duracion_s=4, inicio=True)
        self.assertEqual(self.orden(), ["B30", "C3", "B5", "A10"])

    def test_mover_elegir_en_el_mismo_hueco_dos_veces_y_al_principio(self):
        self.poner([te.trozo("B.MP4", 5.0, 9.05), te.trozo("A.MP4", 10.0, 14.05),
                    te.trozo("Móvil/C.MP4", 3.0, 7.05, estado="propuesto"), te.trozo("Móvil/C.MP4", 30.0, 34.05, estado="propuesto")])
        edicion.mover(self.d, ["s1/Móvil/C.MP4@3.0"], tras="s1/B.MP4@5.0", elegir=True)
        edicion.mover(self.d, ["s1/Móvil/C.MP4@30.0"], tras="s1/B.MP4@5.0", elegir=True)
        self.assertEqual(self.orden(), ["B5", "C30", "C3", "A10"])
        edicion.mover(self.d, ["s1/A.MP4@10.0"], inicio=True)
        edicion.mover(self.d, ["s1/B.MP4@5.0"], inicio=True)
        self.assertEqual(self.orden(), ["B5", "A10", "C30", "C3"])                           # lo que iba al principio sigue tras lo último movido

    def test_mover_varios_y_los_que_iban_tras_el_destino_pasan_tras_el_ultimo(self):
        self.poner([te.trozo("B.MP4", 5.0, 9.05), te.trozo("A.MP4", 10.0, 14.05),
                    te.trozo("Móvil/C.MP4", 3.0, 7.05), te.trozo("Móvil/C.MP4", 30.0, 34.05)])
        edicion.mover(self.d, ["s1/Móvil/C.MP4@3.0"], tras="s1/B.MP4@5.0")
        edicion.mover(self.d, ["s1/Móvil/C.MP4@30.0", "s1/A.MP4@10.0"], tras="s1/B.MP4@5.0")
        self.assertEqual(self.orden(), ["B5", "C30", "A10", "C3"])

    def test_mover_un_propuesto_sin_elegir_no_toca_a_los_que_iban_tras_el_destino(self):
        # A iba tras B; mover C (propuesto) tras B sin elegirlo no debe hacer que A pierda su sitio
        a = te.trozo("A.MP4", 10.0, 14.05)
        a["tras"] = {"archivo": "B.MP4", "entrada_s": 5.0}
        self.poner([te.trozo("B.MP4", 5.0, 9.05), a, te.trozo("Móvil/C.MP4", 3.0, 7.05, estado="propuesto")])
        r = edicion.mover(self.d, ["s1/Móvil/C.MP4@3.0"], tras="s1/B.MP4@5.0")
        ts = {(t["archivo"], t["entrada_s"]): t for t in self.trozos()}
        self.assertEqual(ts[("A.MP4", 10.0)]["tras"], {"archivo": "B.MP4", "entrada_s": 5.0})
        self.assertEqual([c["ref"] for c in r["cambios"]], ["s1/Móvil/C.MP4@3.0"])         # sin ruido en los demás
        self.assertFalse(any("ya no está elegido" in x for x in r["avisos"]), r["avisos"])
        self.assertEqual(self.orden(), ["B5", "A10"])

    def test_mover_propuesto_con_otro_elegido_del_mismo_video_no_hace_saltar_a_los_hijos(self):
        a = te.trozo("A.MP4", 10.0, 14.05)
        a["tras"] = {"archivo": "B.MP4", "entrada_s": 5.0}
        self.poner([te.trozo("B.MP4", 5.0, 9.05), a, te.trozo("Móvil/C.MP4", 30.0, 34.05),
                    te.trozo("Móvil/C.MP4", 3.0, 7.05, estado="propuesto")])
        edicion.mover(self.d, ["s1/Móvil/C.MP4@3.0"], tras="s1/B.MP4@5.0")
        ts = {(t["archivo"], t["entrada_s"]): t for t in self.trozos()}
        self.assertEqual(ts[("A.MP4", 10.0)]["tras"], {"archivo": "B.MP4", "entrada_s": 5.0})
        self.assertEqual(self.orden(), ["B5", "A10", "C30"])

    def test_reapuntar_solo_a_los_hijos_elegidos(self):
        p = te.trozo("A.MP4", 40.0, 44.05, estado="propuesto")
        p["tras"] = {"archivo": "B.MP4", "entrada_s": 5.0}
        self.poner([te.trozo("B.MP4", 5.0, 9.05), p, te.trozo("Móvil/C.MP4", 3.0, 7.05, estado="propuesto")])
        r = edicion.mover(self.d, ["s1/Móvil/C.MP4@3.0"], tras="s1/B.MP4@5.0", elegir=True)
        self.assertEqual([c["ref"] for c in r["cambios"]], ["s1/Móvil/C.MP4@3.0"])         # el propuesto que iba tras B ni se toca
        r = edicion.nuevo(self.d, "s1", "A.MP4", 10.0, duracion_s=4, tras="s1/B.MP4@5.0")
        self.assertEqual([c["ref"] for c in r["cambios"] if c["ref_antes"]], ["s1/Móvil/C.MP4@3.0"])    # solo el elegido C pasa tras lo nuevo

    def test_nuevo_sin_estudio_pide_proponer_antes(self):
        # crear estudio/<sid>.json haría que `montador proponer` no tocase ese segmento («ya tiene estudio»)
        os.unlink(self.fichero("s1"))
        with self.assertRaises(ErrorEdicion) as cm:
            edicion.nuevo(self.d, "s1", "B.MP4", 5.0, duracion_s=4.0)
        self.assertIn("proponer", str(cm.exception))
        self.assertFalse(os.path.exists(self.fichero("s1")))

    def test_nuevo_tras_y_al_inicio(self):
        edicion.nuevo(self.d, "s1", "B.MP4", 5.0, duracion_s=4.0, tras="s1/A.MP4@10.0")
        t = [x for x in self.trozos() if x["archivo"] == "B.MP4"][0]
        self.assertEqual(t["tras"], {"archivo": "A.MP4", "entrada_s": 10.0})
        edicion.nuevo(self.d, "s1", "Móvil/C.MP4", 5.0, duracion_s=4.0, inicio=True)
        t = [x for x in self.trozos() if x["archivo"] == "Móvil/C.MP4"][0]
        self.assertEqual(t["tras"], "inicio")
        with self.assertRaises(ErrorEdicion):
            edicion.nuevo(self.d, "s1", "B.MP4", 30.0, duracion_s=4.0, tras="s1/A.MP4@10.0", inicio=True)

    def test_nuevo_rechazos(self):
        antes = self.bytes()
        casos = [
            (dict(archivo="Z.MP4", entrada_s=1.0, duracion_s=4.0), "material"),          # de otro día
            (dict(archivo="NoExiste.MP4", entrada_s=1.0, duracion_s=4.0), "material"),
            (dict(archivo="B.MP4", entrada_s=58.0, duracion_s=4.0), "vídeo"),            # pasa del final (60 s)
            (dict(archivo="B.MP4", entrada_s=-1.0, duracion_s=4.0), "vídeo"),
            (dict(archivo="A.MP4", entrada_s=12.0, duracion_s=4.0), "s1/A.MP4@10.0"),    # solapa con el elegido
            (dict(archivo="B.MP4", entrada_s=5.0), "una de"),                            # sin fin
            (dict(archivo="B.MP4", entrada_s=5.0, salida_s=9.0, duracion_s=4.0), "una de"),
            (dict(archivo="B.MP4", entrada_s=5.0, salida_s=4.0), "salida"),
            (dict(archivo="B.MP4", entrada_s=5.0, compases=0), "compases"),
            (dict(archivo="B.MP4", entrada_s=5.0, duracion_s=4.0, tras="s1/Q.MP4@1.0"), "Q.MP4"),
        ]
        for kw, texto in casos:
            with self.subTest(kw=kw):
                with self.assertRaises(ErrorEdicion) as c:
                    edicion.nuevo(self.d, "s1", **kw)
                self.assertIn(texto, str(c.exception))
        self.assertEqual(self.bytes(), antes)

    def test_nuevo_no_solapa_pero_acepta_junto_a_propuesto_o_descartado(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0), te.trozo("A.MP4", 30.0, 38.0, estado="propuesto")])
        edicion.nuevo(self.d, "s1", "A.MP4", 18.0, duracion_s=4.0)           # pegado al elegido: no solapa
        edicion.nuevo(self.d, "s1", "A.MP4", 33.0, duracion_s=4.0)           # sobre un propuesto: vale
        self.assertEqual(len(self.trozos()), 4)

    def test_nuevo_deshacer_y_rehacer(self):
        antes = self.bytes()
        edicion.nuevo(self.d, "s1", "B.MP4", 5.0, duracion_s=4.0)
        despues = self.bytes()
        edicion.deshacer(self.d)
        self.assertEqual(self.bytes(), antes)
        edicion.rehacer(self.d)
        self.assertEqual(self.bytes(), despues)

    # --- sustituir ---
    def test_sustituir_por_archivo_conserva_sitio_y_ancla(self):
        t = te.trozo("A.MP4", 10.0, 18.0, ancla="estribillo")
        t["tras"] = "inicio"
        dep = te.trozo("B.MP4", 5.0, 9.0)
        dep["tras"] = {"archivo": "A.MP4", "entrada_s": 10.0}
        self.poner([t, dep])
        r = edicion.sustituir(self.d, "s1/A.MP4@10.0", por_archivo="Móvil/C.MP4", entrada_s=20.0)
        ts = {(x["archivo"], x["entrada_s"]): x for x in self.trozos()}
        viejo, nuevo = ts[("A.MP4", 10.0)], ts[("Móvil/C.MP4", 20.0)]
        self.assertEqual(viejo["estado"], "propuesto")
        self.assertIsNone(viejo["ancla"])
        self.assertEqual((nuevo["estado"], nuevo["ancla"], nuevo["tras"], nuevo["salida_s"], nuevo["origen"]),
                         ("elegido", "estribillo", "inicio", 28.0, "añadido"))
        # lo que iba tras el viejo va ahora tras el nuevo
        self.assertEqual(ts[("B.MP4", 5.0)]["tras"], {"archivo": "Móvil/C.MP4", "entrada_s": 20.0})
        self.assertIn("s1/Móvil/C.MP4@20.0", [c["ref"] for c in r["cambios"]])

    def test_sustituir_reencadena_dependientes_con_tras_aproximado(self):
        dep = te.trozo("B.MP4", 5.0, 9.0)
        dep["tras"] = {"archivo": "A.MP4", "entrada_s": 10.04}          # apunta al viejo por cercanía
        self.poner([te.trozo("A.MP4", 10.0, 18.0), dep])
        edicion.sustituir(self.d, "s1/A.MP4@10.0", por_archivo="Móvil/C.MP4", entrada_s=20.0)
        b = [x for x in self.trozos() if x["archivo"] == "B.MP4"][0]
        self.assertEqual(b["tras"], {"archivo": "Móvil/C.MP4", "entrada_s": 20.0})

    def test_sustituir_por_ref_reencadena_dependientes_menos_el_sustituto(self):
        dep = te.trozo("Móvil/C.MP4", 5.0, 9.0)
        dep["tras"] = {"archivo": "A.MP4", "entrada_s": 10.04}
        sust = te.trozo("B.MP4", 5.0, 9.0, estado="propuesto")
        sust["tras"] = {"archivo": "A.MP4", "entrada_s": 10.0}
        self.poner([te.trozo("A.MP4", 10.0, 18.0), dep, sust])
        edicion.sustituir(self.d, "s1/A.MP4@10.0", por_ref="s1/B.MP4@5.0")
        ts = {x["archivo"]: x for x in self.trozos()}
        self.assertEqual(ts["Móvil/C.MP4"]["tras"], {"archivo": "B.MP4", "entrada_s": 5.0})
        self.assertNotIn("tras", ts["B.MP4"])       # hereda el del viejo: ninguno

    def test_sustituir_por_ref_reutiliza_el_propuesto(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0), te.trozo("B.MP4", 5.0, 9.0, estado="propuesto")])
        edicion.sustituir(self.d, "s1/A.MP4@10.0", por_ref="s1/B.MP4@5.0")
        ts = {x["archivo"]: x for x in self.trozos()}
        self.assertEqual(ts["A.MP4"]["estado"], "propuesto")
        self.assertEqual((ts["B.MP4"]["estado"], ts["B.MP4"]["entrada_s"], ts["B.MP4"]["salida_s"]),
                         ("elegido", 5.0, 13.0))
        self.assertEqual(len(ts), 2)

    def test_sustituir_video_corto_da_lo_que_da_con_aviso(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0)])
        r = edicion.sustituir(self.d, "s1/A.MP4@10.0", por_archivo="B.MP4", entrada_s=55.0)
        nuevo = [x for x in self.trozos() if x["archivo"] == "B.MP4"][0]
        self.assertEqual(nuevo["salida_s"], 60.0)
        self.assertTrue(any("B.MP4" in a for a in r["avisos"]))

    def test_sustituir_rechazos(self):
        self.poner([te.trozo("A.MP4", 10.0, 18.0), te.trozo("B.MP4", 5.0, 9.0),
                    te.trozo("Móvil/C.MP4", 1.0, 5.0, estado="propuesto")])
        antes = self.bytes()
        casos = [
            (dict(por_archivo="Z.MP4", entrada_s=1.0), "material"),
            (dict(por_archivo="B.MP4", entrada_s=6.0), "s1/B.MP4@5.0"),          # solapa con un elegido
            (dict(por_archivo="B.MP4"), "entrada"),
            (dict(por_archivo="B.MP4", entrada_s=-2.0), "vídeo"),
            (dict(por_ref="s1/B.MP4@5.0"), "ya está elegido"),
            (dict(por_ref="s1/A.MP4@10.0"), "sí mismo"),
            (dict(), "por"),
            (dict(por_ref="s1/Móvil/C.MP4@1.0", por_archivo="B.MP4", entrada_s=30.0), "una de"),
        ]
        for kw, texto in casos:
            with self.subTest(kw=kw):
                with self.assertRaises(ErrorEdicion) as c:
                    edicion.sustituir(self.d, "s1/A.MP4@10.0", **kw)
                self.assertIn(texto, str(c.exception))
        self.assertEqual(self.bytes(), antes)

    def test_sustituir_por_otro_rango_del_mismo_video_vale(self):
        edicion.sustituir(self.d, "s1/A.MP4@10.0", por_archivo="A.MP4", entrada_s=30.0)
        ts = sorted(self.trozos(), key=lambda x: x["entrada_s"])
        self.assertEqual([(x["entrada_s"], x["estado"]) for x in ts], [(10.0, "propuesto"), (30.0, "elegido")])

    def test_sustituir_deshacer_y_rehacer(self):
        antes = self.bytes()
        edicion.sustituir(self.d, "s1/A.MP4@10.0", por_archivo="B.MP4", entrada_s=5.0)
        despues = self.bytes()
        edicion.deshacer(self.d)
        self.assertEqual(self.bytes(), antes)
        edicion.rehacer(self.d)
        self.assertEqual(self.bytes(), despues)

    # --- por la op `editar` ---
    def test_editar_nuevo_y_sustituir(self):
        a = Api(self.d)
        s, r = a.llamar("editar", {"accion": "nuevo", "sid": "s1", "archivo": "B.MP4", "entrada_s": 5.0,
                                   "compases": 2, "tras": "s1/A.MP4@10.0"})
        self.assertEqual(s, 200, r)
        self.assertEqual(r["cambios"][0]["ref"], "s1/B.MP4@5.0")
        s, r = a.llamar("editar", {"accion": "sustituir", "refs": ["s1/A.MP4@10.0"], "por_archivo": "Móvil/C.MP4",
                                   "entrada_s": 3.0})
        self.assertEqual(s, 200, r)
        s, r = a.llamar("editar", {"accion": "sustituir", "refs": ["s1/B.MP4@5.0"], "por_ref": "s1/A.MP4@10.0"})
        self.assertEqual(s, 200, r)
        s, r = a.llamar("editar", {"accion": "nuevo", "sid": "s1", "archivo": "Z.MP4", "entrada_s": 1.0,
                                   "duracion_s": 4.0})
        self.assertEqual(s, 400)
        self.assertIn("material", r["errores"][0])
        s, r = a.llamar("editar", {"accion": "nuevo", "refs": ["s1/A.MP4@10.0"], "sid": "s1", "archivo": "B.MP4",
                                   "entrada_s": 40.0, "duracion_s": 4.0})
        self.assertEqual(s, 400)
        self.assertIn("no lleva refs", r["errores"][0])
        s, r = a.llamar("editar", {"accion": "sustituir", "refs": [], "por_ref": "s1/A.MP4@10.0"})
        self.assertEqual(s, 400)
        s, r = a.llamar("editar", {"accion": "nuevo", "archivo": "B.MP4", "entrada_s": 1.0, "duracion_s": 4.0})
        self.assertEqual(s, 400)


class TestSegmentoRoto(te.Base):
    """PT-04: un trozo que no se puede montar (aquí, de medio segundo) no bloquea reparar ni mirar el segmento."""

    def setUp(self):
        super().setUp()
        self.antes_env = os.environ.pop("MONTADOR_LOTE", None)
        self.addCleanup(lambda: os.environ.__setitem__("MONTADOR_LOTE", self.antes_env) if self.antes_env
                        else os.environ.pop("MONTADOR_LOTE", None))
        te.escribir(self.fichero("s1"), {"segmento": "s1", "trozos": [te.trozo("A.MP4", 10.0, 10.5),
                                                                       te.trozo("B.MP4", 3.0, 11.0)]})
        self.ref_malo = "s1/A.MP4@10.0"

    def trozos(self):
        return self.leer("estudio/s1.json")["trozos"]

    def test_el_segmento_esta_roto(self):
        v = Api(self.d).llamar("vista", {"sid": "s1", "trozos": self.trozos()})[1]
        self.assertTrue(v["errores"], "el montaje de prueba debería tener un error")

    def test_ajustar_el_trozo_corto_lo_repara(self):
        r = edicion.ajustar(self.d, [self.ref_malo], duracion=8)
        self.assertEqual(len(r["cambios"]), 1)
        t = next(t for t in self.trozos() if t["archivo"] == "A.MP4")
        self.assertGreater(t["salida_s"] - t["entrada_s"], 5)
        self.assertEqual(Api(self.d).llamar("vista", {"sid": "s1", "trozos": self.trozos()})[1]["errores"], [])

    def test_descartar_el_trozo_corto_lo_repara(self):
        edicion.fijar_estado(self.d, [self.ref_malo], "descartado")
        self.assertEqual(next(t for t in self.trozos() if t["archivo"] == "A.MP4")["estado"], "descartado")

    def test_un_error_nuevo_se_sigue_rechazando(self):
        antes = open(self.fichero("s1"), "rb").read()
        with self.assertRaises(ErrorEdicion):
            edicion.ajustar(self.d, [self.ref_malo], entrada=10.0, salida=9.0)
        with self.assertRaises(ErrorEdicion):
            edicion.ajustar(self.d, ["s1/B.MP4@3.0"], duracion=0.2)     # un error nuevo en otro trozo
        self.assertEqual(open(self.fichero("s1"), "rb").read(), antes)

    def test_un_error_repetido_cuenta_como_nuevo(self):
        # el error de A ya existía una vez; copiar el trozo lo duplica (mismo texto, otro número) y se rechaza
        with mock.patch.object(edicion, "_vista_sin_lanzar") as v:
            e1 = "trozo 1 (A.MP4 10.0–10.5): X"
            v.side_effect = [{"errores": [e1], "avisos": []}, {"errores": [e1, "trozo 2 (A.MP4 10.0–10.5): X"], "avisos": []}]
            with self.assertRaises(ErrorEdicion):
                edicion.fijar_voz(self.d, [self.ref_malo], True)

    def test_comprobar_devuelve_errores_sin_lanzar(self):
        c = edicion.comprobar(self.d, "s1")
        self.assertTrue(c["errores"])
        self.assertEqual(c["tomas"], [])

    def test_linea_lista_los_trozos_del_segmento_roto(self):
        s1 = next(s for s in edicion.resumen_linea(self.d)["segmentos"] if s["id"] == "s1")
        self.assertTrue(s1["errores"])
        self.assertEqual(s1["tomas"], [])
        malo = next(t for t in s1["trozos"] if t["ref"] == self.ref_malo)
        self.assertIn("menor que un compás", malo["error"])
        bueno = next(t for t in s1["trozos"] if t["archivo"] == "B.MP4")
        self.assertIsNone(bueno["error"])

    def test_ver_todos_los_trozos_del_segmento(self):
        r = edicion.trozos_del_segmento(self.d, "s1")
        self.assertEqual([t["ref"] for t in r["trozos"]], [self.ref_malo, "s1/B.MP4@3.0"])
        self.assertTrue(r["errores"])
        self.assertTrue(r["trozos"][0]["error"])
        with self.assertRaises(ErrorEdicion):
            edicion.trozos_del_segmento(self.d, "no_existe")


class TestFotos(te.Base):
    def setUp(self):
        super().setUp()
        self.antes_env = os.environ.pop("MONTADOR_LOTE", None)
        self.addCleanup(self._env)
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg", "F2.jpg", "F3.jpg"],
                                            "final": "F3.jpg", "compases_por_foto": 2})

    def _env(self):
        os.environ.pop("MONTADOR_LOTE", None)
        if self.antes_env is not None:
            os.environ["MONTADOR_LOTE"] = self.antes_env

    def datos(self):
        return self.leer("estudio/fotos.json")

    def bytes_fotos(self):
        with open(self.fichero("fotos"), "rb") as f:
            return f.read()

    def test_ordenar_y_deshacer(self):
        antes = self.datos()
        r = edicion.fotos_ordenar(self.d, "fotos", ["F3.jpg", "F1.jpg", "F2.jpg"])
        self.assertEqual(set(r), {"lote", "cambios", "avisos"})
        self.assertEqual(self.datos()["fotos"], ["F3.jpg", "F1.jpg", "F2.jpg"])
        self.assertEqual(self.datos()["final"], "F3.jpg")
        with self.assertRaises(ErrorEdicion):       # no es una permutación de las elegidas
            edicion.fotos_ordenar(self.d, "fotos", ["F1.jpg", "F2.jpg"])
        edicion.deshacer(self.d)
        self.assertEqual(self.datos(), antes)

    def test_estado_quitar_y_poner(self):
        edicion.foto_estado(self.d, "fotos", "F3.jpg", False)
        d = self.datos()
        self.assertEqual((d["fotos"], d["final"]), (["F1.jpg", "F2.jpg"], "F2.jpg"))
        edicion.foto_estado(self.d, "fotos", "F3.jpg", True)
        self.assertEqual(self.datos()["fotos"], ["F1.jpg", "F2.jpg", "F3.jpg"])

    def test_girar_acumula(self):
        edicion.foto_girar(self.d, "fotos", "F1.jpg", 90)
        edicion.foto_girar(self.d, "fotos", "F1.jpg", 90)
        self.assertEqual(self.datos()["giros"], {"F1.jpg": 180})
        edicion.foto_girar(self.d, "fotos", "F1.jpg", -90)
        self.assertEqual(self.datos()["giros"], {"F1.jpg": 90})
        edicion.foto_girar(self.d, "fotos", "F1.jpg", -90)
        self.assertNotIn("giros", self.datos())
        edicion.foto_girar(self.d, "fotos", "F2.jpg", -90)
        self.assertEqual(self.datos()["giros"], {"F2.jpg": 270})
        with self.assertRaises(ErrorEdicion):
            edicion.foto_girar(self.d, "fotos", "F1.jpg", 45)

    def test_zoom_de_fotos_varias_y_deshacer(self):
        antes = self.bytes_fotos()
        r = edicion.foto_zoom(self.d, "fotos", ["F1.jpg", "F2.jpg"], "acercar", pct=12)
        self.assertEqual(self.datos()["efectos"], {"F1.jpg": {"zoom": "acercar", "zoom_pct": 12},
                                                   "F2.jpg": {"zoom": "acercar", "zoom_pct": 12}})
        self.assertEqual([c["ref"] for c in r["cambios"]], ["fotos/F1.jpg", "fotos/F2.jpg"])
        self.assertEqual(r["cambios"][0]["campos"]["zoom"], {"antes": None, "despues": "acercar"})
        edicion.foto_zoom(self.d, "fotos", "F1.jpg", "alejar")             # una sola, por nombre; respeta el pct
        self.assertEqual(self.datos()["efectos"]["F1.jpg"], {"zoom": "alejar", "zoom_pct": 12})
        edicion.foto_zoom(self.d, "fotos", "F1.jpg", "acercar", pct=8)
        self.assertEqual(self.datos()["efectos"]["F1.jpg"], {"zoom": "acercar"})
        for _ in range(3):
            edicion.deshacer(self.d)
        self.assertEqual(self.bytes_fotos(), antes)
        self.assertNotIn("efectos", self.datos())

    def test_zoom_predeterminado_de_fotos_vuelve_al_lento(self):
        edicion.foto_zoom(self.d, "fotos", ["F1.jpg", "F2.jpg"], "acercar", pct=12)
        edicion.fotos_compases(self.d, "fotos", 2)
        edicion.foto_fundido_imagen(self.d, "fotos", ["F1.jpg"], entrada_s=0.5)
        antes = self.bytes_fotos()
        edicion.foto_zoom(self.d, "fotos", ["F1.jpg", "F2.jpg"], "predeterminado")
        self.assertEqual(self.datos()["efectos"], {"F1.jpg": {"fundido_img_entrada_s": 0.5}})
        edicion.deshacer(self.d)
        self.assertEqual(self.bytes_fotos(), antes)
        edicion.foto_zoom(self.d, "fotos", ["F1.jpg"], "ninguno")
        edicion.foto_zoom(self.d, "fotos", ["F1.jpg"], "predeterminado")
        self.assertNotIn("zoom", self.datos()["efectos"]["F1.jpg"])
        with self.assertRaises(ErrorEdicion):
            edicion.foto_zoom(self.d, "fotos", ["F1.jpg"], "predeterminado", pct=8)
        with self.assertRaises(ErrorEdicion):                    # solo las fotos tienen zoom «predeterminado»
            edicion.zoom(self.d, ["s1/A.MP4@10.0"], "predeterminado")

    def test_zoom_ninguno_de_una_foto_se_conserva(self):
        edicion.foto_zoom(self.d, "fotos", "F1.jpg", "acercar", pct=15)
        edicion.foto_zoom(self.d, "fotos", "F1.jpg", "ninguno")
        self.assertEqual(self.datos()["efectos"], {"F1.jpg": {"zoom": "ninguno"}})   # sin zoom sería el lento de siempre

    def test_fundido_imagen_de_fotos(self):
        edicion.foto_fundido_imagen(self.d, "fotos", ["F1.jpg", "F3.jpg"], entrada_s=0.5)
        edicion.foto_fundido_imagen(self.d, "fotos", ["F3.jpg"], salida_s=1)
        self.assertEqual(self.datos()["efectos"], {"F1.jpg": {"fundido_img_entrada_s": 0.5},
                                                   "F3.jpg": {"fundido_img_entrada_s": 0.5, "fundido_img_salida_s": 1}})
        edicion.foto_fundido_imagen(self.d, "fotos", ["F1.jpg", "F3.jpg"], entrada_s=0)
        self.assertEqual(self.datos()["efectos"], {"F3.jpg": {"fundido_img_salida_s": 1}})

    def test_efectos_de_fotos_errores_y_no_tocan_nada(self):
        antes = self.bytes_fotos()
        for f in (lambda: edicion.foto_zoom(self.d, "fotos", ["F1.jpg"], "dentro"),
                  lambda: edicion.foto_zoom(self.d, "fotos", ["F1.jpg"], "acercar", pct=30),
                  lambda: edicion.foto_zoom(self.d, "fotos", ["F1.jpg"], "ninguno", pct=8),
                  lambda: edicion.foto_zoom(self.d, "fotos", ["NO.jpg"], "acercar"),
                  lambda: edicion.foto_zoom(self.d, "fotos", ["A.MP4"], "acercar"),
                  lambda: edicion.foto_zoom(self.d, "fotos", ["F1.jpg", "F1.jpg"], "acercar"),
                  lambda: edicion.foto_zoom(self.d, "fotos", [], "acercar"),
                  lambda: edicion.foto_fundido_imagen(self.d, "fotos", ["F1.jpg"]),
                  lambda: edicion.foto_fundido_imagen(self.d, "fotos", ["F1.jpg"], entrada_s=2),
                  lambda: edicion.foto_fundido_imagen(self.d, "fotos", ["NO.jpg"], entrada_s=0.5)):
            with self.assertRaises(ErrorEdicion):
                f()
        self.assertEqual(self.bytes_fotos(), antes)

    def test_las_demas_ordenes_de_fotos_conservan_los_efectos(self):
        edicion.foto_zoom(self.d, "fotos", "F1.jpg", "acercar", pct=12)
        edicion.foto_girar(self.d, "fotos", "F1.jpg", 90)
        edicion.foto_estado(self.d, "fotos", "F1.jpg", False)       # quitada del montaje: sus efectos se guardan
        edicion.fotos_compases(self.d, "fotos", 1)
        self.assertEqual(self.datos()["efectos"], {"F1.jpg": {"zoom": "acercar", "zoom_pct": 12}})

    def test_final_unica(self):
        edicion.foto_final(self.d, "fotos", "F1.jpg")
        self.assertEqual(self.datos()["final"], "F1.jpg")
        with self.assertRaises(ErrorEdicion):       # F3 está elegida pero probemos una no elegida
            edicion.foto_estado(self.d, "fotos", "F3.jpg", False)
            edicion.foto_final(self.d, "fotos", "F3.jpg")

    def test_compases_minimo_1(self):
        edicion.fotos_compases(self.d, "fotos", 1)
        self.assertEqual(self.datos()["compases_por_foto"], 1)
        for n in (0, -2, 1.5, True):
            with self.assertRaises(ErrorEdicion):
                edicion.fotos_compases(self.d, "fotos", n)
        self.assertEqual(self.datos()["compases_por_foto"], 1)

    def test_foto_inexistente_error(self):
        antes = self.datos()
        for f in (lambda: edicion.foto_girar(self.d, "fotos", "NO.jpg", 90),
                  lambda: edicion.foto_estado(self.d, "fotos", "NO.jpg", True),
                  lambda: edicion.foto_final(self.d, "fotos", "NO.jpg"),
                  lambda: edicion.foto_girar(self.d, "fotos", "A.MP4", 90),
                  lambda: edicion.fotos_ordenar(self.d, "fotos", ["F1.jpg", "F2.jpg", "NO.jpg"]),
                  lambda: edicion.foto_girar(self.d, "s1", "F1.jpg", 90)):
            with self.assertRaises(ErrorEdicion):
                f()
        self.assertEqual(self.datos(), antes)
        self.assertFalse(os.path.isdir(os.path.join(self.d, ".cache", "deshacer")))

    def test_con_lote_falla_no_deja_lote(self):
        def mal():
            with open(self.fichero("fotos"), "w") as f:
                f.write("{}")
            raise ValueError("x")
        antes = open(self.fichero("fotos"), "rb").read()
        with self.assertRaises(ValueError):
            edicion.con_lote(self.d, ["estudio/fotos.json"], mal)
        self.assertEqual(open(self.fichero("fotos"), "rb").read(), antes)
        self.assertEqual(edicion._lotes(self.d), [])
        # sin cambios reales tampoco queda lote
        self.assertEqual(edicion.con_lote(self.d, ["estudio/fotos.json"], lambda: 7), 7)
        self.assertEqual(edicion._lotes(self.d), [])


if __name__ == "__main__":
    unittest.main()
