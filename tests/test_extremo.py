"""Prueba de extremo a extremo (Task 9): la CLI real (bin/montador) en otro proceso, sobre la fixture.

nuevo → catalogar --sin-voces → descripciones a mano → musica analizar → segmentos en proyecto.json → proponer →
montar --baja. Se comprueba que las previas existen y duran lo que deben, que los originales no cambian (listado,
mtime y tamaño) y que `final` sin --confirmado se niega sin escribir nada.

Usa MONTADOR_PYTHON o, si no está, el Python que lanza los tests; sin numpy (para `musica analizar`), se salta. Montajes apunta a un
temporal con MONTADOR_MONTAJES: nunca se escribe en el Montajes real.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fixtures  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANZADOR = os.path.join(RAIZ, "bin", "montador")
PY_VENV = os.environ.get("MONTADOR_PYTHON") or sys.executable
MONTAJES_REAL = "/home/arturojc/Vídeos/Montajes"
TITULO = "Viaje 'Día 1'"
CANCION = "Canción de prueba"
DUR_CLIPS = 8.0      # duracion_s del segmento de clips (4 compases de 2 s a 120 bpm)
FPS = 25


def _venv_con_numpy():
    if not os.path.exists(PY_VENV):
        return False
    r = subprocess.run([PY_VENV, "-I", "-c", "import numpy"], capture_output=True)
    return r.returncode == 0


def instantanea(carpeta, salvo=()):
    """Listado recursivo con mtime_ns y tamaño de cada entrada (sin seguir enlaces), sin las subcarpetas `salvo`
    del primer nivel."""
    res = {}
    for raiz, dirs, ficheros in os.walk(carpeta):
        if raiz == carpeta:
            dirs[:] = [n for n in dirs if n not in salvo]
        for n in dirs + ficheros:
            r = os.path.join(raiz, n)
            st = os.lstat(r)
            res[os.path.relpath(r, carpeta)] = (st.st_mtime_ns, st.st_size)
    return res


def duracion(ruta):
    """Duración del vídeo contando fotogramas."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                        "-show_entries", "stream=nb_read_frames", "-of", "json", ruta],
                       capture_output=True, text=True, check=True)
    return int(json.loads(r.stdout)["streams"][0]["nb_read_frames"]) / FPS


@unittest.skipUnless(_venv_con_numpy(), "el Python de los tests no tiene numpy")
class TestExtremo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="montador-extremo-")
        cls.montajes = os.path.join(cls.tmp, "Montajes")
        cls.env = dict(os.environ, MONTADOR_PYTHON=PY_VENV, MONTADOR_MONTAJES=cls.montajes)
        cls.real_antes = os.path.exists(os.path.join(MONTAJES_REAL, TITULO))
        cls.fx = fixtures.crear(os.path.join(cls.tmp, "fixture"))
        # Como en el uso normal, montaje/ se crea dentro de la carpeta de material: fuera de montaje/, el material
        # (y la música) debe quedar exactamente igual.
        cls.material_antes = instantanea(cls.fx["material"])
        cls.musica_antes = instantanea(cls.fx["musica"])
        cls.viaje = cls.fx["material"]
        cls.d = os.path.join(cls.viaje, "montaje")
        cls.salidas = {}

        cls.cli("nuevo", TITULO, cls.fx["material"], "--musica", cls.fx["musica"])
        cls.cli("catalogar", "--sin-voces")

        # Lo que escribiría Claude mirando las hojas: descripciones, momentos y calidad.
        ruta_cat = os.path.join(cls.d, "catalogo.json")
        with open(ruta_cat, encoding="utf-8") as f:
            cat = json.load(f)
        for e in cat["entradas"]:
            if e["tipo"] in ("video", "foto"):
                e["descripcion"] = f"Prueba: {os.path.basename(e['archivo'])}"
                e["calidad"] = 3
                if e["tipo"] == "video" and e.get("duracion_s"):
                    # el formato real que escribe la skill: «m:ss – texto»
                    e["momentos"] = ["0:01 – carta de ajuste", "0:05 – sigue la carta"]
        with open(ruta_cat, "w", encoding="utf-8") as f:
            json.dump(cat, f, ensure_ascii=False, indent=1)
        cls.catalogo = cat["entradas"]

        cls.cli("musica", "analizar")

        ruta_p = os.path.join(cls.d, "proyecto.json")
        with open(ruta_p, encoding="utf-8") as f:
            p = json.load(f)
        p["segmentos"] = [
            # los 4 vídeos (días 1 y 2) en 4 compases: 1 compás cada uno, y sitio en el clip para una alternativa
            {"id": "dia1", "tipo": "clips", "titulo": "Día 1", "dias": [1, 2], "cancion": CANCION,
             "duracion_s": DUR_CLIPS, "excluidos": []},
            {"id": "fotos", "tipo": "fotos", "titulo": "Fotos", "dias": [1], "cancion": CANCION, "excluidos": []},
        ]
        with open(ruta_p, "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False, indent=2)

        cls.salidas["proponer"] = cls.cli("proponer")
        cls.salidas["montar"] = cls.cli("montar", "--baja")
        cls.antes_de_final = instantanea(cls.tmp)
        cls.r_final = cls.cli("final", check=False)
        cls.despues_de_final = instantanea(cls.tmp)

    @classmethod
    def cli(cls, *args, check=True):
        r = subprocess.run([LANZADOR, *args], capture_output=True, text=True, cwd=cls.viaje, env=cls.env,
                           stdin=subprocess.DEVNULL, timeout=600)
        if check and r.returncode != 0:
            shutil.rmtree(cls.tmp, ignore_errors=True)
            raise AssertionError(f"montador {' '.join(args)} salió con {r.returncode}:\n{r.stdout}\n{r.stderr}")
        return r

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _cargar(self, *partes):
        with open(os.path.join(self.d, *partes), encoding="utf-8") as f:
            return json.load(f)

    def test_catalogo_y_musica(self):
        archivos = {e["archivo"] for e in self.catalogo}
        self.assertFalse([a for a in archivos if a.startswith("montaje/")], "el catálogo no debe incluir montaje/")
        esperados = {v[0] for v in fixtures.VIDEOS} | {f[0] for f in fixtures.FOTOS}
        self.assertLessEqual(esperados, archivos)
        canciones = self._cargar("musica.json")["canciones"]
        self.assertEqual([c["cancion"] for c in canciones], [CANCION])
        self.assertAlmostEqual(canciones[0]["bpm"], fixtures.BPM_CANCION, delta=1.0)

    def test_propuesta_en_estudio(self):
        self.assertTrue(os.path.exists(os.path.join(self.d, "estudio", "dia1.json")))
        self.assertTrue(os.path.exists(os.path.join(self.d, "estudio", "fotos.json")))
        tramos = self._cargar("estudio", "musica.json")["segmentos"]
        t = tramos["dia1"]["tramo"]
        self.assertAlmostEqual(t["fin_s"] - t["inicio_s"], DUR_CLIPS, delta=0.05)
        self.assertIn("fotos", tramos)
        # los momentos del catálogo se leen: alguna alternativa de la propuesta sale de ellos
        trozos = self._cargar("estudio", "dia1.json")["trozos"]
        alternativas = [t for t in trozos if t.get("origen") == "catalogo"]
        self.assertTrue(alternativas, trozos)
        self.assertTrue(all(t["estado"] == "propuesto" for t in alternativas))

    def test_previas_existen_y_cumplen_duraciones(self):
        tramos = self._cargar("estudio", "musica.json")["segmentos"]
        previas = os.path.join(self.d, "previas")
        durs = {}
        for sid in ("dia1", "fotos"):
            seg = os.path.join(previas, "segmentos", f"{sid}_540.mp4")
            self.assertTrue(os.path.exists(seg), seg)
            self.assertTrue(os.path.exists(os.path.join(previas, f"{sid}.jpg")))
            t = tramos[sid]["tramo"]
            durs[sid] = duracion(seg)
            # todos menos el último llevan dentro la transición al siguiente (fundido y negro, 0,5 s)
            self.assertAlmostEqual(durs[sid], t["fin_s"] - t["inicio_s"] + (0.5 if sid == "dia1" else 0), delta=1.5 / FPS, msg=sid)
        baja = os.path.join(previas, f"{TITULO} v1 (baja).mp4")
        self.assertTrue(os.path.exists(baja), os.listdir(previas))
        self.assertIn(baja, self.salidas["montar"].stdout)
        self.assertAlmostEqual(duracion(baja), durs["dia1"] + durs["fotos"], delta=1.5 / FPS)

    def test_originales_sin_cambios(self):
        self.assertEqual(instantanea(self.fx["material"], salvo=("montaje",)), self.material_antes)
        self.assertEqual(instantanea(self.fx["musica"]), self.musica_antes)

    def test_nada_en_montajes(self):
        self.assertFalse(os.path.exists(self.montajes))
        self.assertEqual(os.path.exists(os.path.join(MONTAJES_REAL, TITULO)), self.real_antes)

    def test_final_sin_confirmar_se_niega_y_no_escribe(self):
        self.assertNotEqual(self.r_final.returncode, 0)
        self.assertIn("--confirmado", self.r_final.stderr)
        self.assertEqual(self.despues_de_final, self.antes_de_final)
        self.assertFalse(os.path.exists(self.montajes))


if __name__ == "__main__":
    unittest.main()
