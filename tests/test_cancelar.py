"""Parar una orden desde fuera (kill): se corta como con Ctrl+C, sin dejar un ffmpeg suelto ni ficheros a medias."""
import contextlib
import io
import os
import signal
import subprocess
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from montador import __main__ as cli  # noqa: E402
from montador import montaje  # noqa: E402


class TestCancelar(unittest.TestCase):
    def test_kill_corta_el_proceso_en_curso_y_deja_la_senal_como_estaba(self):
        hijos, antes, real = [], signal.getsignal(signal.SIGTERM), subprocess.Popen

        def abrir(*a, **k):
            hijos.append(real(*a, **k))
            threading.Timer(0.2, os.kill, (os.getpid(), signal.SIGTERM)).start()
            return hijos[-1]

        def renderiza(*_a, **_k):
            with mock.patch("subprocess.Popen", abrir):
                subprocess.run(["sleep", "30"], check=True)
        err = io.StringIO()
        with mock.patch.object(montaje, "fotograma", renderiza), mock.patch.object(cli, "_dir_proyecto", return_value="."), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["fotograma", "3"]), 130)
        self.assertIn("cancelado", err.getvalue())
        self.assertIs(signal.getsignal(signal.SIGTERM), antes)
        self.assertEqual([h.wait(5) for h in hijos], [-signal.SIGKILL])


if __name__ == "__main__":
    unittest.main()
