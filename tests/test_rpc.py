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


if __name__ == "__main__":
    unittest.main()
