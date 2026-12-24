"""Versiones del montaje: guardarlo con un nombre, volver a él y que nada se pierda por el camino."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_correcciones as tc  # noqa: E402
import test_estudio_js as tj  # noqa: E402
from montador import edicion, proyecto, versiones  # noqa: E402
from montador.edicion import ErrorEdicion  # noqa: E402

A = tc.A


class Versiones(tc.Base):
    def nombres(self):
        return [(v["nombre"], v["actual"]) for v in versiones.lista(self.d)]

    def test_guardar_cambiar_y_volver(self):
        self.assertEqual(versiones.lista(self.d), [])
        antes = self.trozos()
        una = versiones.guardar(self.d, "  La  buena ")
        self.assertEqual(self.nombres(), [("La buena", True)])
        self.assertEqual(versiones.lista(self.d)[0]["resumen"]["clips"], 2)
        edicion.color(self.d, [A], cambios={"exposicion": 1})
        cambiado = self.trozos()
        self.assertEqual(self.nombres(), [("La buena", False)])
        r = versiones.volver(self.d, una)
        self.assertEqual(self.trozos(), antes)
        # lo que había no estaba en ninguna: se ha guardado solo, y se puede volver también a ello
        self.assertEqual(sorted(self.nombres()), [("Antes de volver a «La buena»", False), ("La buena", True)])
        versiones.volver(self.d, r["guardada"])
        self.assertEqual(self.trozos(), cambiado)
        self.assertEqual(len(versiones.lista(self.d)), 2)               # las dos estaban guardadas: ni una más
        self.assertIsNone(versiones.volver(self.d, r["guardada"])["lote"])

    def test_volver_se_deshace_de_una_vez(self):
        una = versiones.guardar(self.d, "una")
        edicion.color(self.d, [A], cambios={"exposicion": 1})
        edicion.subtitulos(self.d, True)
        cambiado, p = self.trozos(), proyecto.cargar(self.d)
        r = versiones.volver(self.d, una)
        self.assertNotIn("subtitulos", proyecto.cargar(self.d))
        self.assertEqual(edicion.deshacer(self.d)["lote"], r["lote"])
        self.assertEqual((self.trozos(), proyecto.cargar(self.d)), (cambiado, p))

    def test_lo_que_no_es_del_montaje_no_se_toca(self):
        una = versiones.guardar(self.d, "una")
        p = proyecto.cargar(self.d)
        proyecto.guardar(self.d, {**p, "carpetas": ["/otra"], "titulo": "Otro"})
        nuevo = os.path.join(self.d, "estudio", "mas.json")
        with open(nuevo, "w", encoding="utf-8") as f:
            f.write("{}")
        versiones.volver(self.d, una)
        self.assertEqual((proyecto.cargar(self.d)["carpetas"], proyecto.cargar(self.d)["titulo"]), (["/otra"], "Otro"))
        self.assertFalse(os.path.exists(nuevo))                         # un segmento que aún no existía
        edicion.deshacer(self.d)
        self.assertTrue(os.path.exists(nuevo))

    def test_renombrar_borrar_y_lo_que_no_vale(self):
        una = versiones.guardar(self.d, "una")
        versiones.renombrar(self.d, una, "otra")
        self.assertEqual(self.nombres(), [("otra", True)])
        for f in (lambda: versiones.guardar(self.d, " "), lambda: versiones.guardar(self.d, "a" * 90), lambda: versiones.volver(self.d, "../../x"),
                  lambda: versiones.volver(self.d, "20260101-000000-abcd"), lambda: versiones.borrar(self.d, None)):
            self.assertRaises(ErrorEdicion, f)
        with open(os.path.join(self.d, "versiones", "20260101-000000-abcd.json"), "w", encoding="utf-8") as f:
            json.dump({"nombre": "mala", "estudio": {"../x.json": {}}, "proyecto": {}}, f)
        self.assertEqual(len(versiones.lista(self.d)), 1)               # una estropeada no impide ver las demás
        self.assertRaises(ErrorEdicion, versiones.volver, self.d, "20260101-000000-abcd")
        versiones.borrar(self.d, una)
        self.assertEqual(versiones.lista(self.d), [])

    def test_por_la_api(self):
        r = self.llamar("version", accion="guardar", nombre="una")
        self.assertEqual([v["id"] for v in self.llamar("versiones")["versiones"]], [r["id"]])
        edicion.color(self.d, [A], cambios={"exposicion": 1})
        r = self.llamar("version", accion="volver", id=r["id"])
        self.assertTrue(r["lote"] and r["guardada"])
        self.assertIn("errores", self.llamar("version", estado=400, accion="explotar"))
        self.assertIn("errores", self.llamar("version", estado=400, accion="guardar", nombre=""))

    def test_el_chat_no_puede_borrarlas(self):
        with open(os.path.join(tj.RAIZ, "app", "src-tauri", "src", "claude.rs"), encoding="utf-8") as f:
            rs = f.read()
        for accion, puede in (("lista", True), ("guardar", True), ("volver", True), ("borrar", False)):
            self.assertEqual(f'"Bash(montador version {accion}:*)"' in rs, puede, accion)
        self.assertNotIn('"Bash(montador version:*)"', rs)


if __name__ == "__main__":
    unittest.main()
