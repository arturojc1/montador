"""Proxies ligeros de 240p (montador/proxies.py) y su aparición en la línea de tiempo (`proxy_ligero`)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import test_montaje as tm  # noqa: E402
from montador import __main__ as cli, catalogo, proxies  # noqa: E402
from montador.api import Api  # noqa: E402


def dimensiones(ruta):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height", "-of", "csv=p=0", ruta], capture_output=True, text=True, check=True)
    return tuple(int(x) for x in r.stdout.strip().split(","))


class TestProxiesLigeros(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="montador-proxies-")
        cls.fx, cls.d = tm.crear_proyecto(cls.tmp)
        entradas = catalogo.cargar(cls.d)
        catalogo.proxies(cls.d, entradas)           # los proxies normales (768x432)
        catalogo.guardar(cls.d, entradas)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def borrar(self):
        shutil.rmtree(os.path.join(self.d, ".cache", "proxies-240"), ignore_errors=True)

    def test_ligeros_crea_240p(self):
        self.borrar()
        eventos = []
        r = proxies.ligeros(self.d, progreso=eventos.append)
        self.assertEqual(r["fallos"], [])
        videos = [e for e in catalogo.cargar(self.d) if e["tipo"] == "video"]
        self.assertEqual((r["hechos"], r["saltados"]), (len(videos), 0))
        self.assertEqual(len([ev for ev in eventos if ev["paso"] == "proxy"]), len(videos))
        for e in videos:
            self.assertEqual(dimensiones(os.path.join(self.d, proxies.ruta_ligero(self.d, e))), (426, 240))

    def test_copia_muda(self):
        """La misma imagen sin la pista de sonido; se rehace si la suya cambia, y fuera de sus carpetas no se hace ninguna."""
        def pistas(rel):
            return subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", os.path.join(self.d, rel)],
                                  capture_output=True, text=True, check=True).stdout.split()

        def imagen(rel):
            return subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(self.d, rel), "-map", "0:v", "-f", "framemd5", "-"], capture_output=True, check=True).stdout
        rel = next(e["proxy"] for e in catalogo.cargar(self.d) if e["tipo"] == "video")
        malas = ["proxies/no.mp4", "../proxies/x.mp4", "proxies/../catalogo.json", "/etc/passwd", "audio/x.mp3"]
        estado, r = Api(self.d).llamar("mudas", {"rutas": [rel, *malas]})
        self.assertEqual(estado, 200)
        muda = r["mudas"].pop(rel)
        self.assertEqual((muda, r["mudas"]), (rel[:-4] + ".mudo.mp4", dict.fromkeys(malas)))
        self.assertEqual((pistas(rel), pistas(muda)), (["video", "audio"], ["video"]))
        self.assertEqual(imagen(rel), imagen(muda))
        self.assertIsNone(proxies.muda(self.d, muda))               # de una muda no se hace otra
        hecha = os.stat(os.path.join(self.d, muda)).st_mtime_ns
        proxies.muda(self.d, rel)
        self.assertEqual(os.stat(os.path.join(self.d, muda)).st_mtime_ns, hecha)
        os.utime(os.path.join(self.d, muda), (1, 1))
        proxies.muda(self.d, rel)
        self.assertGreater(os.stat(os.path.join(self.d, muda)).st_mtime, 1000)
        self.assertEqual(Api(self.d).llamar("mudas", {"rutas": "x"})[0], 400)

    def test_ligeros_no_rehace(self):
        self.borrar()
        proxies.ligeros(self.d)
        carpeta = os.path.join(self.d, ".cache", "proxies-240")
        antes = {n: os.stat(os.path.join(carpeta, n)).st_mtime_ns for n in os.listdir(carpeta)}
        r = proxies.ligeros(self.d)
        self.assertEqual((r["hechos"], r["saltados"]), (0, len(antes)))
        self.assertEqual(antes, {n: os.stat(os.path.join(carpeta, n)).st_mtime_ns for n in os.listdir(carpeta)})

    def test_ruta_ligero_viejo_es_none(self):
        self.borrar()
        proxies.ligeros(self.d)
        e = next(e for e in catalogo.cargar(self.d) if e["tipo"] == "video")
        rel = proxies.ruta_ligero(self.d, e)
        self.assertTrue(rel)
        os.utime(os.path.join(self.d, rel), (1, 1))             # más viejo que el original
        self.assertIsNone(proxies.ruta_ligero(self.d, e))
        self.borrar()
        self.assertIsNone(proxies.ruta_ligero(self.d, e))       # y si no existe

    def test_ruta_ligero_mas_viejo_que_el_proxy_normal_es_none(self):
        self.borrar()
        proxies.ligeros(self.d)
        e = next(e for e in catalogo.cargar(self.d) if e["tipo"] == "video")
        self.assertTrue(proxies.ruta_ligero(self.d, e))
        normal = os.path.join(self.d, "proxies", e["id"] + ".mp4")
        os.utime(normal, None)
        ligero = os.path.join(self.d, ".cache", "proxies-240", e["id"] + ".mp4")
        t = os.stat(normal).st_mtime - 5
        os.utime(ligero, (t, t))
        self.assertIsNone(proxies.ruta_ligero(self.d, e))

    def test_api_linea_proxy_ligero(self):
        self.borrar()
        tomas = lambda: [t for s in Api(self.d).llamar("linea", {})[1]["segmentos"] for t in s.get("tomas", [])]
        self.assertTrue(tomas())
        for t in tomas():
            self.assertIn("proxy_ligero", t)
            self.assertIsNone(t["proxy_ligero"])
        proxies.ligeros(self.d)
        for t in tomas():
            self.assertTrue(t["proxy_ligero"].startswith(os.path.join(".cache", "proxies-240")), t)
            self.assertTrue(os.path.isfile(os.path.join(self.d, t["proxy_ligero"])))

    def test_cli_proxies_ligeros_progreso(self):
        self.borrar()
        salida = tm.capturar_cli(["proxies", "--ligeros", "--progreso", "--proyecto", self.d])
        self.assertEqual(salida[0], 0)
        lineas = [json.loads(x) for x in salida[1].splitlines()]
        self.assertIn("resultado", lineas[-1])
        self.assertEqual(lineas[-1]["resultado"]["fallos"], [])


if __name__ == "__main__":
    unittest.main()
