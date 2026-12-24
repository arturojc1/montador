"""Marcadores: notas con color en un instante de un clip o de una foto, que van con él y no cambian el vídeo."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_correcciones as tc  # noqa: E402
import test_estudio_js as tj  # noqa: E402
from montador import edicion, elecciones, marcadores, montaje  # noqa: E402
from montador.edicion import ErrorEdicion  # noqa: E402

A, B = tc.A, tc.B
WEB = os.path.join(tj.RAIZ, "montador", "estudio_web")


class Lista(unittest.TestCase):
    def test_poner_cambiar_y_quitar(self):
        v = marcadores.poner(None, 3)
        v = marcadores.poner(v, 1.5, "  falta \n música ", "rojo")
        self.assertEqual(v, [{"s": 1.5, "texto": "falta música", "color": "rojo"}, {"s": 3.0}])
        v = marcadores.poner(v, 1.51, color="azul")                   # el mismo: solo cambia el color, y el de siempre no se escribe
        self.assertEqual(v[0], {"s": 1.5, "texto": "falta música"})
        self.assertEqual(marcadores.partir(v, 3), ([v[0]], [v[1]]))
        self.assertEqual(marcadores.quitar(v, 1.5), [{"s": 3.0}])
        self.assertEqual(marcadores.quitar(v), [])

    def test_lo_que_no_vale(self):
        for malo in ("x", [1], [{}], [{"s": -1}], [{"s": "1"}], [{"s": 1, "texto": 3}], [{"s": 1, "color": "fucsia"}], [{"s": 1, "otro": 1}],
                     [{"s": 1, "texto": "a" * 400}], [{"s": i} for i in range(60)]):
            self.assertIsNotNone(marcadores.invalido(malo), malo)
        self.assertIsNone(marcadores.invalido([{"s": 0, "texto": "a", "color": "rojo"}]))


class Edicion(tc.Base):
    def test_en_un_clip(self):
        t = self.trozos()[0]
        s = t["entrada_s"] + 1
        edicion.marcador(self.d, A, s, "Aquí el título", "verde")
        self.assertEqual(self.trozos()[0]["marcadores"], [{"s": s, "texto": "Aquí el título", "color": "verde"}])
        self.assertEqual(self.llamar("linea")["segmentos"][0]["tomas"][1]["marcadores"][0]["texto"], "Aquí el título")
        self.assertIn("marcadores", edicion.resumen_linea(self.d)["segmentos"][0]["tomas"][1])
        for malo in ({"s": t["salida_s"] + 3}, {"s": None}, {"s": -1}, {"s": s, "color": "fucsia"}, {"s": s + 0.5, "quitar": True}):
            with self.assertRaises(ErrorEdicion, msg=malo):
                edicion.marcador(self.d, A, **malo)
        edicion.deshacer(self.d)
        self.assertNotIn("marcadores", self.trozos()[0])
        self.llamar("editar", accion="marcador", refs=[A], s=s, texto="otra")
        self.llamar("editar", accion="marcador", refs=[A], s=s, quitar=True)
        self.assertNotIn("marcadores", self.trozos()[0])

    def test_al_dividir_va_cada_uno_con_su_mitad(self):
        t = self.trozos()[0]
        medio = round((t["entrada_s"] + t["salida_s"]) / 2, 2)
        edicion.marcador(self.d, A, medio - 0.5, "antes")
        edicion.marcador(self.d, A, medio + 0.5, "después")
        edicion.dividir(self.d, A, medio)
        mitades = [[m["texto"] for m in x.get("marcadores", ())] for x in self.trozos() if x["archivo"] == t["archivo"]]
        self.assertEqual(sorted(mitades), [["antes"], ["después"]])

    def test_no_cambian_el_montaje(self):
        for tipo, lista in (("clips", "tomas"), ("fotos", "fotos")):
            con, sin = ({"tipo": tipo, lista: [{"archivo": "x", **m}]} for m in ({"marcadores": [{"s": 1}]}, {}))
            self.assertEqual(montaje._sin_comentarios(con), sin)

    def test_en_una_foto(self):
        self.assertEqual(elecciones.efectos_limpios({"efectos": {"a.jpg": {"marcadores": [{"s": 1.0004, "texto": " "}]}, "b.jpg": {"marcadores": []}}}),
                         {"a.jpg": {"marcadores": [{"s": 1.0}]}})


ARNES = tj.ARNES_INSPECTOR[:tj.ARNES_INSPECTOR.index("const tituloSec")] + r"""
const res = {};
(async () => {
  await pausa(); await cargar(); timers.length = 0; fetches.length = 0;
  run(`var V = L.items.filter(x => x.tipo === "video")[0], T = V.toma, Fo = L.items.filter(x => x.tipo === "foto")[0];
       T.marcadores = [{ s: T.entrada_s + 1, texto: "uno" }, { s: T.entrada_s - 5 }, { s: T.salida_s + 50 }]; Fo.foto.marcadores = [{ s: 0.5 }, { s: 999 }];`);
  const tiempos = () => run(`mcdLista().map(e => r3(e.t - e.x.ini))`);
  res.visibles = tiempos();                                            // los que quedan fuera del recorte no salen
  run(`T.velocidad = 2`); res.rapido = tiempos()[0]; run(`delete T.velocidad`);
  run(`T.rampa = { forma: "acelera", cantidad: 60 }`);
  res.rampa = run(`(() => { const t = V.ini + (V.fin - V.ini) * 0.4; return Math.abs(mcdTiempo(V, { s: mcdSegundo(V, t) }) - t); })()`);
  run(`delete T.rampa`);
  run(`L.t = V.ini; mcdIr(1)`); res.siguiente = run(`r3(tiempoLinea() - V.ini)`);
  run(`mcdIr(1)`); res.otro = run(`r3(tiempoLinea() - Fo.ini)`);
  run(`mcdIr(-1)`); res.anterior = run(`r3(tiempoLinea() - V.ini)`);
  run(`L.t = V.ini + 0.5; L.jugando = true; tiempoLinea = () => L.t;`);
  await run(`mcdPoner()`); res.clip = editar().at(-1); res.s = run(`r3(T.entrada_s + 0.5)`);
  run(`Fo = L.items.filter(x => x.tipo === "foto")[0]; L.t = Fo.ini + 0.25`);
  await run(`mcdPoner()`); res.foto = editar().at(-1);
  res.colores = run(`Object.keys(MCD_COLORES)`); res.juntos = run(`MCD_JUNTOS_S`);
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(tj.NODE, "sin node")
class Pagina(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ficheros = "|".join([tj.JS, tj.JS_EDICION, tj.JS_INSPECTOR, os.path.join(WEB, "marcadores.js")])
        r = subprocess.run([tj.NODE, "-e", ARNES, "--", ficheros], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.r = json.loads(r.stdout.strip().splitlines()[-1])

    def test_donde_caen(self):
        self.assertEqual(self.r["visibles"], [1, 0.5])
        self.assertEqual(self.r["rapido"], 0.5)
        self.assertLess(self.r["rampa"], 0.06)

    def test_de_uno_a_otro(self):
        self.assertEqual((self.r["siguiente"], self.r["otro"], self.r["anterior"]), (1, 0.5, 1))

    def test_poner_sin_parar(self):
        self.assertEqual((self.r["clip"]["accion"], self.r["clip"]["s"]), ("marcador", self.r["s"]))
        self.assertEqual((self.r["foto"]["accion"], self.r["foto"]["s"]), ("foto_marcador", 0.25))

    def test_los_mismos_colores_que_el_motor(self):
        self.assertEqual((self.r["colores"], self.r["juntos"]), (list(marcadores.COLORES), marcadores.JUNTOS_S))


if __name__ == "__main__":
    unittest.main()
