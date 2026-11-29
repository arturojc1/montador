import json, os, subprocess, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from montador import proyecto  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def instantanea(carpeta):
    """Listado recursivo con mtime_ns y tamaño de cada entrada."""
    res = {}
    for raiz, dirs, ficheros in os.walk(carpeta):
        for n in dirs + ficheros:
            r = os.path.join(raiz, n)
            st = os.lstat(r)
            res[os.path.relpath(r, carpeta)] = (st.st_mtime_ns, st.st_size)
    return res


class TestProyecto(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.viaje = os.path.join(self.tmp, "Viaje 'Día 1'")
        os.makedirs(os.path.join(self.viaje, "GoPro"))
        for n in ("GoPro/GX010001.MP4", "IMG-20261111-WA0030.jpg", "notas.txt"):
            with open(os.path.join(self.viaje, n), "wb") as f:
                f.write(b"x" * 10)
        # Ninguna prueba escribe en el Montajes real.
        self.montajes = os.path.join(self.tmp, "Montajes")
        p = mock.patch.object(proyecto, "MONTAJES", self.montajes)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self._tmp.cleanup()

    def test_nuevo_crea_estructura_y_git(self):
        musica = os.path.join(self.tmp, "Música")
        os.makedirs(musica)
        d = proyecto.nuevo("Viaje 'Día 1'", [self.viaje], carpetas_musica=[musica])
        self.assertEqual(d, os.path.join(self.viaje, "montaje"))
        p = proyecto.cargar(d)
        self.assertEqual(p, {
            "titulo": "Viaje 'Día 1'",
            "carpetas": [self.viaje],
            "carpetas_musica": [musica],
            "idioma": "es",
            "corte_dia": "06:00",
            "desfases": {},
            "transicion": {"tipo": "fundido", "dur_s": 0.5},
            "titulo_inicial": "",
            "rotulo_final": "",
            "segmentos": [],
        })
        with open(os.path.join(d, ".gitignore"), encoding="utf-8") as f:
            ignorados = f.read().split()
        for x in ("proxies/", "hojas/", "previas/", "audio/", ".cache/"):
            self.assertIn(x, ignorados)
        self.assertTrue(os.path.isdir(os.path.join(d, ".git")))
        self.assertTrue(os.path.isdir(os.path.join(d, "estudio")))
        self.assertTrue(os.path.isdir(os.path.join(d, "edl")))
        r = subprocess.run(["git", "-C", d, "rev-parse", "--is-inside-work-tree"],
                           capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "true")

    def test_nuevo_con_destino(self):
        destino = os.path.join(self.tmp, "otro sitio")
        d = proyecto.nuevo("X", [self.viaje], destino=destino)
        self.assertEqual(d, os.path.join(destino, "montaje"))
        self.assertFalse(os.path.exists(os.path.join(self.viaje, "montaje")))

    def test_nuevo_no_toca_los_originales(self):
        antes = instantanea(self.viaje)
        destino = os.path.join(self.tmp, "fuera")
        proyecto.nuevo("Viaje", [self.viaje], destino=destino)
        self.assertEqual(instantanea(self.viaje), antes)
        # Dentro de la carpeta: solo aparece montaje/, lo demás queda igual.
        proyecto.nuevo("Viaje", [self.viaje])
        despues = {k: v for k, v in instantanea(self.viaje).items()
                   if k != "montaje" and not k.startswith("montaje" + os.sep)}
        antes_sin_dir = {k: v for k, v in antes.items()}
        self.assertEqual(set(despues), set(antes_sin_dir))
        for k, v in antes_sin_dir.items():
            if os.path.isfile(os.path.join(self.viaje, k)):
                self.assertEqual(despues[k], v, k)

    def test_nuevo_falla_si_ya_existe(self):
        d = proyecto.nuevo("Viaje", [self.viaje])
        with open(os.path.join(d, "proyecto.json"), "rb") as f:
            original = f.read()
        with self.assertRaises(FileExistsError):
            proyecto.nuevo("Otro", [self.viaje])
        with open(os.path.join(d, "proyecto.json"), "rb") as f:
            self.assertEqual(f.read(), original)

    def test_nuevo_falla_si_la_carpeta_no_existe(self):
        with self.assertRaises(FileNotFoundError):
            proyecto.nuevo("Viaje", [os.path.join(self.tmp, "no existe")])

    def test_guardar_es_atomico_y_conserva_tildes(self):
        d = proyecto.nuevo("Viaje", [self.viaje])
        p = proyecto.cargar(d)
        p["titulo"] = "Día 2 · Zúrich"
        proyecto.guardar(d, p)
        self.assertEqual(proyecto.cargar(d)["titulo"], "Día 2 · Zúrich")
        with open(os.path.join(d, "proyecto.json"), encoding="utf-8") as f:
            self.assertIn("Zúrich", f.read())
        self.assertEqual(sorted(n for n in os.listdir(d) if n.endswith(".tmp")), [])

    def test_siguiente_version_salta_las_existentes(self):
        t = "Viaje 'Día 1'"
        self.assertEqual(proyecto.siguiente_version(self.montajes, t), 1)
        carpeta = os.path.join(self.montajes, t)
        os.makedirs(carpeta)
        for n in (f"{t} v1.mp4", f"{t} v3 (previsualización 540p).mp4", f"{t} v2x.mp4",
                  f"Otro v9.mp4", "notas.txt"):
            open(os.path.join(carpeta, n), "w").close()
        self.assertEqual(proyecto.siguiente_version(self.montajes, t), 4)
        open(os.path.join(carpeta, f"{t} v5 (móvil).mp4"), "w").close()
        self.assertEqual(proyecto.siguiente_version(self.montajes, t), 6)
        open(os.path.join(carpeta, f"{t} v7.mlt"), "w").close()
        self.assertEqual(proyecto.siguiente_version(self.montajes, t), 8)

    def test_siguiente_version_usa_montajes_por_defecto(self):
        os.makedirs(os.path.join(self.montajes, "T"))
        open(os.path.join(self.montajes, "T", "T v2.mp4"), "w").close()
        self.assertEqual(proyecto.siguiente_version(None, "T"), 3)

    def test_mover_sin_pisar_falla_si_existe(self):
        origen = os.path.join(self.tmp, "tmp.mp4")
        destino = os.path.join(self.tmp, "dest.mp4")
        with open(origen, "w") as f:
            f.write("nuevo")
        with open(destino, "w") as f:
            f.write("viejo")
        with self.assertRaises(FileExistsError):
            proyecto.mover_sin_pisar(origen, destino)
        with open(destino) as f:
            self.assertEqual(f.read(), "viejo")
        self.assertTrue(os.path.exists(origen))
        os.unlink(destino)
        proyecto.mover_sin_pisar(origen, destino)
        self.assertFalse(os.path.exists(origen))
        with open(destino) as f:
            self.assertEqual(f.read(), "nuevo")

    def test_rutas_con_apostrofo_y_tildes(self):
        t = "Viaje 'Día 1'"
        r = proyecto.rutas_salida(t, 2)
        base = os.path.join(self.montajes, t, f"{t} v2")
        self.assertEqual(r, {
            "final": base + ".mp4",
            "previa": base + " (previsualización 540p).mp4",
            "movil": base + " (móvil).mp4",
            "mlt": base + ".mlt",
        })
        # Las rutas se pueden crear tal cual y siguiente_version las reconoce.
        os.makedirs(os.path.dirname(r["final"]))
        for ruta in r.values():
            open(ruta, "w").close()
        self.assertEqual(proyecto.siguiente_version(self.montajes, t), 3)
        with self.assertRaises(FileExistsError):
            proyecto.comprobar_libres(r.values())

    def test_montajes_desde_el_entorno(self):
        otra = os.path.join(self.tmp, "Otros Montajes")
        with mock.patch.dict(os.environ, {"MONTADOR_MONTAJES": otra}):
            self.assertEqual(proyecto.carpeta_montajes(), otra)
            r = proyecto.rutas_salida("Viaje", 1)
            self.assertEqual(r["final"], os.path.join(otra, "Viaje", "Viaje v1.mp4"))
            os.makedirs(os.path.join(otra, "Viaje"))
            open(os.path.join(otra, "Viaje", "Viaje v3.mp4"), "w").close()
            self.assertEqual(proyecto.siguiente_version(None, "Viaje"), 4)
        # vacía o sin definir: la constante (aquí, la parcheada)
        with mock.patch.dict(os.environ, {"MONTADOR_MONTAJES": ""}):
            self.assertEqual(proyecto.carpeta_montajes(), self.montajes)
        entorno = {k: v for k, v in os.environ.items() if k != "MONTADOR_MONTAJES"}
        with mock.patch.dict(os.environ, entorno, clear=True):
            self.assertEqual(proyecto.carpeta_montajes(), self.montajes)
            self.assertEqual(proyecto.siguiente_version(None, "Viaje"), 1)

    def test_titulo_con_barra_se_rechaza(self):
        with self.assertRaises(ValueError):
            proyecto.rutas_salida("a/b", 1)

    def test_git_que_falla_no_deja_un_proyecto_a_medias(self):
        bin_falso = os.path.join(self.tmp, "bin-falso")
        os.makedirs(bin_falso)
        with open(os.path.join(bin_falso, "git"), "w") as f:
            f.write("#!/bin/sh\necho 'fatal: git roto de prueba' >&2\nexit 128\n")
        os.chmod(os.path.join(bin_falso, "git"), 0o755)
        destino = os.path.join(self.tmp, "dest")
        os.makedirs(destino)
        d = os.path.join(destino, "montaje")
        roto = dict(os.environ, PATH=bin_falso + os.pathsep + os.environ.get("PATH", ""))
        with mock.patch.dict(os.environ, roto):
            with self.assertRaises(RuntimeError) as cm:
                proyecto.nuevo("Viaje", [self.viaje], destino=destino)
            self.assertIn("git roto de prueba", str(cm.exception))
            self.assertFalse(os.path.exists(d))
            # la CLI: error en español, sin traza
            from montador import __main__ as cli
            import contextlib, io
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(["nuevo", "Viaje", self.viaje, "--destino", destino]), 1)
            self.assertIn("no se ha podido preparar git", err.getvalue())
            self.assertFalse(os.path.exists(d))
            # montaje/ que ya existía (sin proyecto): se conserva, pero sin el .git a medias
            os.makedirs(d)
            with self.assertRaises(RuntimeError):
                proyecto.nuevo("Viaje", [self.viaje], destino=destino)
            self.assertEqual(os.listdir(d), [])
        # con git bien, el reintento funciona
        self.assertEqual(proyecto.nuevo("Viaje", [self.viaje], destino=destino), d)
        self.assertTrue(os.path.isdir(os.path.join(d, ".git")))
        self.assertEqual(proyecto.cargar(d)["titulo"], "Viaje")

    def test_cli_nuevo(self):
        destino = os.path.join(self.tmp, "cli")
        musica = os.path.join(self.tmp, "Música")
        os.makedirs(musica)
        # Por el lanzador, desde otra carpeta, con el Python de los tests.
        env = dict(os.environ, MONTADOR_PYTHON=sys.executable)
        lanzador = os.path.join(RAIZ, "bin", "montador")
        r = subprocess.run([lanzador, "nuevo", "Viaje 'Día 1'", self.viaje,
                            "--destino", destino, "--musica", musica],
                           capture_output=True, text=True, cwd=self.tmp, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = os.path.join(destino, "montaje")
        self.assertIn(d, r.stdout)
        p = proyecto.cargar(d)
        self.assertEqual(p["carpetas_musica"], [musica])
        r = subprocess.run([lanzador, "nuevo", "Otro", self.viaje,
                            "--destino", destino], capture_output=True, text=True, cwd=self.tmp, env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ya existe", r.stderr)


if __name__ == "__main__":
    unittest.main()
