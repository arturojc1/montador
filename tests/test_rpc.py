"""`montador rpc`: motor por JSON en líneas (una petición/respuesta por línea) sobre montador/api.py."""
import io
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio as te  # noqa: E402
from montador import rpc  # noqa: E402
from montador.api import Api  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestRpc(te.Base):
    def lanzar(self, d=None):
        env = dict(os.environ, MONTADOR_PYTHON=sys.executable)
        p = subprocess.Popen([os.path.join(RAIZ, "bin", "montador"), "rpc", "--proyecto", d or self.d],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=env, text=True, encoding="utf-8")
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdin.close(), p.stdout.close(), p.stderr.close()))
        return p

    def test_listo_primero(self):
        p = self.lanzar()
        self.assertEqual(json.loads(p.stdout.readline()), {"listo": True, "version": 1})

    def test_proyecto_ida_y_vuelta(self):
        p = self.lanzar()
        p.stdout.readline()
        p.stdin.write(json.dumps({"id": 7, "op": "proyecto", "args": {}}) + "\n")
        p.stdin.flush()
        r = json.loads(p.stdout.readline())
        self.assertEqual((r["id"], r["estado"]), (7, 200))
        self.assertEqual(r["cuerpo"], Api(self.d).llamar("proyecto", {})[1])

    def test_linea_no_json_400(self):
        p = self.lanzar()
        p.stdout.readline()
        p.stdin.write("esto no es json\n")
        p.stdin.flush()
        self.assertEqual(json.loads(p.stdout.readline()),
                         {"id": None, "estado": 400, "cuerpo": {"errores": ["petición no válida"]}})

    def test_eof_sale_con_0(self):
        p = self.lanzar()
        p.stdout.readline()
        p.stdin.close()
        self.assertEqual(p.wait(timeout=20), 0)

    def test_respuestas_fuera_de_orden(self):
        def lenta(*a, **k):
            time.sleep(0.5)
            return 200, {"lenta": True}

        class Tuberia:
            """Entrada que entrega las dos peticiones y no da EOF hasta que ambas respuestas han salido."""
            def __init__(self, hecho):
                self.hecho = hecho

            def __iter__(self):
                for i, op in ((1, "linea"), (2, "proyecto")):
                    yield json.dumps({"id": i, "op": op, "args": {}}) + "\n"
                self.hecho.wait(5)

        class Salida(io.StringIO):
            def __init__(self, hecho):
                super().__init__()
                self.hecho = hecho

            def write(self, s):
                n = super().write(s)
                if s.count("\n") and len(self.getvalue().splitlines()) >= 3:
                    self.hecho.set()
                return n

        hecho = threading.Event()
        salida = Salida(hecho)
        original = Api.llamar
        with mock.patch.object(Api, "llamar", autospec=True,
                               side_effect=lambda s, op, a: lenta() if op == "linea" else original(s, op, a)):
            self.assertEqual(rpc.servir(self.d, Tuberia(hecho), salida), 0)
        lineas = [json.loads(x) for x in salida.getvalue().splitlines()]
        self.assertEqual(lineas[0], {"listo": True, "version": 1})
        self.assertEqual([x["id"] for x in lineas[1:]], [2, 1])

    def test_ruta_con_apostrofo(self):
        self.assertIn("'", self.d)
        p = self.lanzar()
        p.stdout.readline()
        p.stdin.write(json.dumps({"id": 1, "op": "segmento", "args": {"sid": "s1"}}) + "\n")
        p.stdin.flush()
        r = json.loads(p.stdout.readline())
        self.assertEqual((r["id"], r["estado"]), (1, 200))


    def test_respuesta_no_serializable_da_500(self):
        entrada = io.StringIO(json.dumps({"id": 3, "op": "proyecto", "args": {}}) + "\n")
        salida = io.StringIO()
        with mock.patch.object(Api, "llamar", return_value=(200, {"raro": object()})):
            self.assertEqual(rpc.servir(self.d, entrada, salida), 0)
        lineas = [json.loads(x) for x in salida.getvalue().splitlines()]
        self.assertEqual(lineas[1:], [{"id": 3, "estado": 500, "cuerpo": {"errores": ["respuesta no serializable"]}}])

    def test_peticion_mal_formada_devuelve_su_id(self):
        entrada = io.StringIO("".join(json.dumps(x) + "\n" for x in (
            {"id": 5, "op": 3}, {"id": True, "op": 3}, {"id": "x", "args": []}, ["no", "es", "objeto"])))
        salida = io.StringIO()
        self.assertEqual(rpc.servir(self.d, entrada, salida), 0)
        lineas = [json.loads(x) for x in salida.getvalue().splitlines()]
        error = {"errores": ["petición no válida"]}
        self.assertEqual(lineas[1:], [{"id": 5, "estado": 400, "cuerpo": error}] +
                         [{"id": None, "estado": 400, "cuerpo": error}] * 3)

    def test_bytes_no_utf8_no_tumban_el_motor(self):
        """Aunque el sistema abra stdin/stdout en otra codificación, el motor habla UTF-8 y sigue vivo."""
        crudo_in = io.BytesIO(b"\xff\xfe basura\n" +
                              json.dumps({"id": 9, "op": "proyecto", "args": {}}).encode() + b"\n")
        crudo_out = io.BytesIO()
        entrada = io.TextIOWrapper(crudo_in, encoding="ascii", errors="strict")
        salida = io.TextIOWrapper(crudo_out, encoding="ascii", errors="strict", write_through=True)
        with mock.patch.object(sys, "stdin", entrada), mock.patch.object(sys, "stdout", salida):
            self.assertEqual(rpc.servir(self.d), 0)
        lineas = [json.loads(x) for x in crudo_out.getvalue().decode("utf-8").splitlines()]
        self.assertEqual(lineas[1], {"id": None, "estado": 400, "cuerpo": {"errores": ["petición no válida"]}})
        self.assertEqual((lineas[2]["id"], lineas[2]["estado"]), (9, 200))
        self.assertEqual(lineas[2]["cuerpo"], Api(self.d).llamar("proyecto", {})[1])

if __name__ == "__main__":
    unittest.main()
