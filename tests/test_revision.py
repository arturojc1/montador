"""Control de revisión (`rev` / `rev_base` / `forzar`) y cerrojo de proyecto entre procesos (montador/revision.py)."""
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio as te  # noqa: E402
from montador import edicion, revision  # noqa: E402
from montador.api import Api  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CUERPO_FOTOS = {"fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg", "compases_por_foto": 2}


class Base(te.Base):
    def setUp(self):
        super().setUp()
        self.antes_env = os.environ.pop("MONTADOR_LOTE", None)
        self.addCleanup(self._env)
        self.a = Api(self.d)
        te.escribir(self.fichero(), {"segmento": "s1", "trozos": [te.trozo("A.MP4", 10.0, 18.0)]})
        te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F1.jpg"], "final": "F1.jpg",
                                            "compases_por_foto": 2})

    def _env(self):
        os.environ.pop("MONTADOR_LOTE", None)
        if self.antes_env is not None:
            os.environ["MONTADOR_LOTE"] = self.antes_env

    def lotes(self):
        d = os.path.join(self.d, ".cache", "deshacer")
        return sorted(n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n))) if os.path.isdir(d) else []

    def bytes(self, rel):
        with open(os.path.join(self.d, rel), "rb") as f:
            return f.read()

    def tocar(self, rel):
        """Otro proceso reescribe `rel` con un campo más (siempre distinto)."""
        ruta = os.path.join(self.d, rel)
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
        datos["tocado_fuera"] = time.time_ns()
        te.escribir(ruta, datos)

    def por_fuera(self, sid="s1"):
        """Otro proceso cambia el segmento (en un fichero nuevo, sin pasar por la API)."""
        te.escribir(self.fichero(sid), {"segmento": sid, "trozos": [te.trozo("B.MP4", 5.0, 9.0)]})


class TestRev(Base):
    def test_rev_de(self):
        r = revision.rev_de(self.d, ["estudio/s1.json"])
        self.assertRegex(r, r"^[0-9a-f]{12}$")
        self.assertEqual(r, revision.rev_de(self.d, ["estudio/s1.json"]))
        self.por_fuera()
        self.assertNotEqual(r, revision.rev_de(self.d, ["estudio/s1.json"]))
        self.assertNotEqual(revision.rev_de(self.d, ["nada.json"]), revision.rev_de(self.d, ["otro.json"]))
        self.assertNotEqual(revision.rev_de(self.d, ["nada.json"]), revision.rev_de(self.d, ["estudio/s1.json"]))
        self.assertNotEqual(revision.rev_de(self.d, ["frases.json", "musica.json"]),
                            revision.rev_de(self.d, ["musica.json", "frases.json"]))

    def test_las_lecturas_traen_rev(self):
        for op, args, ficheros in (
                ("segmento", {"sid": "s1"}, ["estudio/s1.json"]),
                ("fotos", {"sid": "fotos"}, ["estudio/fotos.json"]),
                ("frases", {"segmento": "s1"}, ["frases.json"]),
                ("musica", {}, ["estudio/musica.json", "musica.json"]),
                ("proyecto", {}, ["proyecto.json", "estudio/musica.json"])):
            with self.subTest(op=op):
                estado, d = self.a.llamar(op, args)
                self.assertEqual(estado, 200, d)
                self.assertEqual(d["rev"], revision.rev_de(self.d, ficheros))

    def test_estado(self):
        antes = {rel: os.stat(os.path.join(self.d, rel)).st_mtime_ns for rel in ("proyecto.json", "estudio/s1.json")}
        estado, d = self.a.llamar("estado", {})
        self.assertEqual(estado, 200, d)
        self.assertEqual(d["ficheros"]["estudio/s1.json"], self.a.llamar("segmento", {"sid": "s1"})[1]["rev"])
        self.assertEqual(d["ficheros"]["estudio/fotos.json"], self.a.llamar("fotos", {"sid": "fotos"})[1]["rev"])
        self.assertEqual(d["ficheros"]["frases.json"], self.a.llamar("frases", {"segmento": "s1"})[1]["rev"])
        self.assertEqual(d["conjuntos"]["musica"], self.a.llamar("musica", {})[1]["rev"])
        self.assertNotIn("estudio/.cerrojo", d["ficheros"])
        self.assertEqual(d["conjuntos"]["proyecto"], self.a.llamar("proyecto", {})[1]["rev"])
        self.assertEqual(antes, {rel: os.stat(os.path.join(self.d, rel)).st_mtime_ns for rel in antes})
        # un segmento que aún no se guardó está en la lista (con la rev de «ausente»)
        self.assertEqual(self.api("GET", "/api/estado")[1]["ficheros"], d["ficheros"])

    def test_estado_cambia_con_un_fichero(self):
        r0 = self.a.llamar("estado", {})[1]["ficheros"]["estudio/s1.json"]
        self.por_fuera()
        self.assertNotEqual(self.a.llamar("estado", {})[1]["ficheros"]["estudio/s1.json"], r0)


class TestComprobacion(Base):
    """409 con rev vieja (sin escribir ni lote), 200 con la actual (y rev nueva), `forzar` pisa, sin rev_base como hoy."""

    def casos(self):
        """(nombre, op, args sin rev, ficheros de la rev, ficheros que escribe, cómo cambiarlos por fuera)."""
        nuevo_s1 = [te.trozo("A.MP4", 12.0, 20.0)]
        return [
            ("guardar", "guardar", {"sid": "s1", "trozos": nuevo_s1}, ["estudio/s1.json"], "estudio/s1.json",
             lambda: self.por_fuera("s1")),
            ("guardar_fotos", "guardar_fotos", {"sid": "fotos", "cuerpo": dict(CUERPO_FOTOS)},
             ["estudio/fotos.json"], "estudio/fotos.json",
             lambda: te.escribir(self.fichero("fotos"), {"segmento": "fotos", "fotos": ["F3.jpg"], "final": "F3.jpg",
                                                         "compases_por_foto": 2})),
            ("frase", "frase", {"fid": "A@11", "cuerpo": {"estado": "elegida"}}, ["frases.json"], "frases.json",
             lambda: te.escribir(os.path.join(self.d, "frases.json"), {"frases": te.FRASES[:1]})),
            ("tramo", "tramo", {"sid": "s1", "cuerpo": {"cancion": "Clics", "inicio_s": 0.0, "fin_s": 20.0}},
             ["estudio/musica.json", "musica.json"], "estudio/musica.json",
             lambda: self.tocar("estudio/musica.json")),
            ("ajustar", "ajustar", {"cuerpo": {"cancion": "Clics", "estribillo_s": None}},
             ["estudio/musica.json", "musica.json"], "musica.json",
             lambda: self.tocar("musica.json")),
        ]

    def con_rev(self, op, args, **extra):
        if op == "guardar":
            return dict(args, **extra)
        return dict(args, cuerpo=dict(args["cuerpo"], **extra))

    def test_409_con_rev_vieja_no_escribe_ni_crea_lote(self):
        for nombre, op, args, ficheros, escrito, cambiar in self.casos():
            with self.subTest(nombre):
                vieja = revision.rev_de(self.d, ficheros)
                cambiar()
                lotes = self.lotes()
                antes = self.bytes(escrito)
                estado, d = self.a.llamar(op, self.con_rev(op, args, rev_base=vieja))
                self.assertEqual(estado, 409, d)
                self.assertEqual(d["errores"], ["ha cambiado fuera del estudio"])
                self.assertIs(d["cambiado_fuera"], True)
                self.assertEqual(d["rev"], revision.rev_de(self.d, ficheros))
                self.assertEqual(self.bytes(escrito), antes)
                self.assertEqual(self.lotes(), lotes)

    def test_200_con_rev_actual_devuelve_la_nueva(self):
        for nombre, op, args, ficheros, escrito, cambiar in self.casos():
            with self.subTest(nombre):
                base = revision.rev_de(self.d, ficheros)
                estado, d = self.a.llamar(op, self.con_rev(op, args, rev_base=base))
                self.assertEqual(estado, 200, d)
                self.assertEqual(d["rev"], revision.rev_de(self.d, ficheros))
                if nombre != "ajustar":     # ajustar con el mismo estribillo (null) puede no cambiar nada
                    self.assertNotEqual(d["rev"], base)

    def test_forzar_pisa(self):
        for nombre, op, args, ficheros, escrito, cambiar in self.casos():
            with self.subTest(nombre):
                vieja = revision.rev_de(self.d, ficheros)
                cambiar()
                estado, d = self.a.llamar(op, self.con_rev(op, args, rev_base=vieja, forzar=True))
                self.assertEqual(estado, 200, d)
                self.assertEqual(d["rev"], revision.rev_de(self.d, ficheros))

    def test_sin_rev_base_como_hoy(self):
        for nombre, op, args, ficheros, escrito, cambiar in self.casos():
            with self.subTest(nombre):
                cambiar()
                estado, d = self.a.llamar(op, args)
                self.assertEqual(estado, 200, d)

    def test_rev_base_mal_formada_es_400(self):
        estado, d = self.a.llamar("guardar", {"sid": "s1", "trozos": [te.trozo("A.MP4", 12.0, 20.0)], "rev_base": 5})
        self.assertEqual(estado, 400, d)
        estado, d = self.a.llamar("frase", {"fid": "A@11", "cuerpo": {"estado": "elegida", "forzar": "si"}})
        self.assertEqual(estado, 400, d)

    def test_rev_base_no_es_un_campo_del_guardado(self):
        """frase tiene un cuerpo cerrado (estado, inicio_s, fin_s): rev_base y forzar no cuentan como campos."""
        base = revision.rev_de(self.d, ["frases.json"])
        estado, d = self.a.llamar("frase", {"fid": "A@11", "cuerpo": {"estado": "elegida", "rev_base": base}})
        self.assertEqual(estado, 200, d)

    def test_http_409_y_200(self):
        trozos = [te.trozo("A.MP4", 12.0, 20.0)]
        base = self.api("GET", "/api/segmento/s1")[1]["rev"]
        self.por_fuera()
        estado, d = self.api("POST", "/api/segmento/s1", {"trozos": trozos, "rev_base": base})
        self.assertEqual((estado, d["cambiado_fuera"]), (409, True))
        estado, d = self.api("POST", "/api/segmento/s1", {"trozos": trozos, "rev_base": d["rev"]})
        self.assertEqual(estado, 200, d)
        base = self.api("GET", "/api/frases?segmento=s1")[1]["rev"]
        estado, d = self.api("POST", "/api/frases/A@11", {"estado": "elegida", "rev_base": base})
        self.assertEqual(estado, 200, d)
        self.assertEqual(self.api("GET", "/api/frases?segmento=s1")[1]["rev"], d["rev"])

    def test_el_cerrojo_no_entra_en_los_lotes(self):
        estado, d = self.a.llamar("guardar", {"sid": "s1", "trozos": [te.trozo("A.MP4", 12.0, 20.0)]})
        self.assertEqual(estado, 200, d)
        self.assertTrue(os.path.isfile(os.path.join(self.d, "estudio", ".cerrojo")))
        lote = os.path.join(self.d, ".cache", "deshacer", self.lotes()[0], "lote.json")
        with open(lote) as f:
            self.assertEqual(list(json.load(f)["ficheros"]), ["estudio/s1.json"])
        self.assertNotIn("estudio/.cerrojo", self.a.llamar("estado", {})[1]["ficheros"])


HOLD = """
import sys, time
sys.path.insert(0, {raiz!r})
from montador import revision
with revision.cerrojo_proyecto({d!r}):
    print("dentro", flush=True)
    time.sleep({seg})
"""

BUCLE = """
import sys
sys.path.insert(0, {raiz!r})
from montador import edicion
from montador.api import Api
d, via, mios = {d!r}, {via!r}, {mios!r}
for k in mios:
    ref = f"s1/A.MP4@{{10 + 3 * k}}.0"
    if via == "edicion":
        edicion.fijar_comentario(d, ref, "hecho")
    else:
        estado, r = Api(d).llamar("editar", {{"accion": "comentario", "refs": [ref], "texto": "hecho"}})
        assert estado == 200, r
"""


class TestCerrojo(Base):
    def py(self, codigo, **k):
        return subprocess.Popen([sys.executable, "-c", codigo], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, cwd=RAIZ, **k)

    def test_reentrante_en_el_mismo_hilo(self):
        fin = []

        def dentro():
            with revision.cerrojo_proyecto(self.d):
                with revision.cerrojo_proyecto(self.d + "/"):      # otra grafía de la misma carpeta
                    with revision.cerrojo_proyecto(os.path.join(self.d, "estudio", "..")):
                        fin.append(1)
            # Api llama a edicion y edicion crea su Api: todo bajo el mismo cerrojo
            with revision.cerrojo_proyecto(self.d):
                estado, r = self.a.llamar("editar", {"accion": "comentario", "refs": ["s1/A.MP4@10.0"], "texto": "x"})
                fin.append(estado)
                fin.append(self.a.llamar("deshacer", {})[0])
            fin.append(edicion.fijar_comentario(self.d, "s1/A.MP4@10.0", "y") and 1)
        h = threading.Thread(target=dentro, daemon=True)
        h.start()
        h.join(15)
        self.assertFalse(h.is_alive(), "bloqueo por reentrada")
        self.assertEqual(fin, [1, 200, 200, 1])

    def test_el_cerrojo_se_suelta_tras_una_excepcion(self):
        with self.assertRaises(RuntimeError):
            with revision.cerrojo_proyecto(self.d):
                raise RuntimeError("x")
        p = self.py(HOLD.format(raiz=RAIZ, d=self.d, seg=0))
        self.assertEqual(p.communicate(timeout=15)[0].strip(), "dentro")

    def test_otro_proceso_excluye_a_edicion_y_a_api(self):
        for nombre, accion in (
                ("edicion", lambda: edicion.fijar_comentario(self.d, "s1/A.MP4@10.0", "tras el cerrojo")),
                ("api", lambda: self.a.llamar("guardar", {"sid": "s1", "trozos": [te.trozo("A.MP4", 12.0, 20.0)]}))):
            with self.subTest(nombre):
                p = self.py(HOLD.format(raiz=RAIZ, d=self.d, seg=1.5))
                self.assertEqual(p.stdout.readline().strip(), "dentro")
                t0 = time.monotonic()
                accion()
                self.assertGreaterEqual(time.monotonic() - t0, 0.8, "no esperó al otro proceso")
                p.communicate(timeout=15)

    def test_los_otros_escritores_esperan_al_cerrojo(self):
        """proponer (estudio/), voces.frases (frases.json) y musica ajustar (musica.json) toman el mismo cerrojo."""
        from montador import musica, propuesta, voces
        casos = (
            ("proponer", lambda: propuesta.proponer(self.d, rehacer=["s1"])),
            ("frases", lambda: voces.frases([], te.ENTRADAS, d=self.d)),
            ("musica_ajustar", lambda: musica.ajustar_en_proyecto(self.d, "Clics", estribillo=100.0)),
        )
        for nombre, accion in casos:
            with self.subTest(nombre):
                p = self.py(HOLD.format(raiz=RAIZ, d=self.d, seg=1.5))
                self.assertEqual(p.stdout.readline().strip(), "dentro")
                t0 = time.monotonic()
                accion()
                self.assertGreaterEqual(time.monotonic() - t0, 0.8, "no esperó al otro proceso")
                p.communicate(timeout=15)

    def test_dos_procesos_no_pierden_ediciones(self):
        """Dos procesos (uno por `edicion`, otro por `Api`) editan a la vez trozos distintos del mismo segmento: cada
        escritura lee, cambia y guarda el fichero entero, y sin cerrojo una lectura vieja pisaría lo del otro."""
        n = 12
        te.escribir(self.fichero(), {"segmento": "s1", "trozos": [te.trozo("A.MP4", 10.0 + 3 * k, 12.0 + 3 * k)
                                                                   for k in range(n)]})
        ps = [self.py(BUCLE.format(raiz=RAIZ, d=self.d, via=via, mios=list(range(n))[quien::2]))
              for quien, via in ((0, "edicion"), (1, "api"))]
        for p in ps:
            _, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err)
        self.assertEqual([t.get("comentario") for t in self.leer("estudio/s1.json")["trozos"]], ["hecho"] * n)
