"""Banco de fluidez, la parte de fuera (tools/banco/): el informe con JSON de ejemplo, el muestreo de /proc y el ejecutor con una
app de mentira. Sin pantalla, sin app, sin ffmpeg."""
import datetime
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(RAIZ, "tools", "banco")
sys.path.insert(0, TOOLS)
import informe  # noqa: E402
import muestrear  # noqa: E402

T0 = datetime.datetime(2026, 12, 21, 18, 0, 0, tzinfo=datetime.timezone.utc)


def nivel(n, corrida="c1", etiqueta="cpu200", p99=41.0, mayor80=0, perdidos_pct=0.0, cruce_p95=40.0, cruce_max=70.0,
          tarea_max=30.0, tareas_min=0.0, da_p95=10.0, da_max=30.0, dv_p95=12.0, dv_max=35.0, efectos=None, soportado=True,
          inicio_s=0.0, fotos=False, completo=True):
    """El JSON que guarda banco.js de un nivel (con la forma de verdad)."""
    n_int = 0 if fotos else 1500
    esperado = {"N1": {"fundido_img": 12}, "N2": {"zoom": 12}, "N3": {"ambiente": 12},
                "N4": {"fundido_img": 12, "zoom": 12, "ambiente": 12}}
    efectos = {"zoom": 0, "fundido_img": 0, "ambiente": 0, "fotos_con_efecto": 0, **(esperado.get(n, {}) if efectos is None else efectos)}
    d = {
        "version": 1, "nivel": n, "corrida": corrida, "etiqueta": etiqueta,
        "fecha": (T0 + datetime.timedelta(seconds=inicio_s)).isoformat().replace("+00:00", "Z"), "completo": completo,
        "calidad": "normal", "en_app": True, "calentamiento_s": 5,
        "segmento": {"id": n, "tipo": "fotos" if fotos else "clips", "titulo": n, "duracion_s": 59.5,
                     "n_tomas": 12, "n_fotos": 0, "errores": [], "efectos": efectos},
        "interfaz": None, "navegador": {"ua": "x", "dpr": 1, "ancho": 1440, "alto": 900, "nucleos": 8, "rvfc": True},
        "medido_s": 54.0,
        "fotogramas": {"n": n_int, "min": 38.0, "media": 40.1, "p50": 40.0, "p95": 41.0, "p99": p99, "max": p99 + 5,
                       "mayor_60": 0, "mayor_80": mayor80, "saltos_presentados": 0},
        "perdidos": {"total": 0 if fotos else 1350, "perdidos": 0, "pct": None if fotos else perdidos_pct},
        "cruces": {"n": 0 if fotos else 12, "min": 20.0, "media": 30.0, "p50": 30.0, "p95": cruce_p95, "p99": cruce_p95,
                   "max": cruce_max, "mayor_80": 0, "mayor_120": 0, "por_minuto": 13.3,
                   "total_ms": {"n": 12}, "hueco_ms": {"n": 12, "max": 60.0}, "abandonados": 0, "por_tiempo": 0},
        "raf": {"n": 3200, "min": 15.0, "media": 16.8, "p50": 16.7, "p95": 18.0, "p99": 20.0, "max": tarea_max,
                "mayor_20": 5, "mayor_33": 2, "mayor_50": 1 if tareas_min else 0, "mayor_100": 0},
        "tareas_largas": {"soportado": soportado, "n": 0, "mayor_50": 0, "mayor_100": 0, "max_ms": tarea_max,
                          "por_minuto": tareas_min, "raf_mayor_100": 0},
        "deriva_audio_ms": {"n": 3000, "min": 0.0, "media": 8.0, "p50": 7.0, "p95": da_p95, "p99": da_max, "max": da_max,
                            "mayor_40": 0, "mayor_80": 0, "media_con_signo": -3.0},
        "deriva_video_ms": {"n": 3000, "min": 0.0, "media": 9.0, "p50": 8.0, "p95": dv_p95, "p99": dv_max, "max": dv_max,
                            "mayor_40": 0, "mayor_80": 0, "media_con_signo": 2.0},
    }
    return d


def sistema(corrida="c1", etiqueta="cpu200", niveles=None, cpu_web=50.0, limite="CPUQuota=200%"):
    """Muestras cada 0,5 s que cubren cada nivel: `niveles` = {nivel: (inicio_s, cpu_web)}."""
    ms = []
    for _, (ini, cpu) in (niveles or {}).items():
        for k in range(int(70 / 0.5)):
            t = T0.timestamp() + ini + k * 0.5
            ms.append({"t": t, "cpu_web": cpu, "cpu_gpu": 10.0, "cpu_red": 0.0, "cpu_app": 20.0, "rss_web_mb": 500.0 + k,
                       "rss_total_mb": 900.0})
    return {"version": 1, "corrida": corrida, "etiqueta": etiqueta, "limite": limite, "pid_app": 1, "intervalo_s": 0.5,
            "nucleos": 8, "muestras": ms}


def escribir_banco(base, niveles, sis=None, corrida="c1"):
    carpeta = os.path.join(base, ".cache", "banco")
    os.makedirs(carpeta, exist_ok=True)
    with open(os.path.join(base, "proyecto.json"), "w", encoding="utf-8") as f:
        json.dump({"titulo": "Banco", "banco": True, "segmentos": []}, f)
    for d in niveles:
        with open(os.path.join(carpeta, f"{d['corrida']}-{d['nivel']}.json"), "w", encoding="utf-8") as f:
            json.dump(d, f)
    with open(os.path.join(carpeta, f"{corrida}-fin.json"), "w", encoding="utf-8") as f:
        json.dump({"version": 1, "corrida": corrida, "nivel": "fin", "datos": {}}, f)
    if sis:
        with open(os.path.join(carpeta, f"sistema-{sis['corrida']}.json"), "w", encoding="utf-8") as f:
            json.dump(sis, f)


class TestMetricas(unittest.TestCase):
    def test_umbrales_del_diseno(self):
        v = informe.veredicto(informe.metricas(nivel("N0")))
        self.assertEqual(v, ("PASA", []))
        casos = {"p99_ms": nivel("N0", p99=61.0), "pct_80": nivel("N0", mayor80=8),          # 8 de 1500 = 0,53 %
                 "perdidos_pct": nivel("N0", perdidos_pct=0.6), "cruce_max_ms": nivel("N0", cruce_max=121.0),
                 "cruce_p95_ms": nivel("N0", cruce_p95=81.0), "tarea_max_ms": nivel("N0", tarea_max=101.0),
                 "tareas_min": nivel("N0", tareas_min=5.0), "deriva_audio_p95_ms": nivel("N0", da_p95=41.0),
                 "deriva_audio_max_ms": nivel("N0", da_max=81.0), "deriva_video_p95_ms": nivel("N0", dv_p95=41.0),
                 "deriva_video_max_ms": nivel("N0", dv_max=81.0)}
        for clave, d in casos.items():
            with self.subTest(clave):
                texto, fallan = informe.veredicto(informe.metricas(d))
                self.assertEqual((texto, fallan), ("NO PASA", [clave]))
        # justo en el umbral cumple (salvo las tareas por minuto, que es «menos de 5»)
        ok = nivel("N0", p99=60.0, mayor80=7, perdidos_pct=0.5, cruce_max=120.0, cruce_p95=80.0, tarea_max=100.0,
                   tareas_min=4.9, da_p95=40.0, da_max=80.0, dv_p95=40.0, dv_max=80.0)
        self.assertEqual(informe.veredicto(informe.metricas(ok)), ("PASA", []))

    def test_cpu_del_ejecutor_entra_en_el_veredicto(self):
        d = nivel("N0")
        m = informe.metricas(d, {"cpu_web": 71.0})
        self.assertEqual(informe.veredicto(m), ("NO PASA", ["cpu_web"]))
        self.assertEqual(informe.veredicto(informe.metricas(d, {"cpu_web": 70.0})), ("PASA", []))
        self.assertIsNone(informe.metricas(d)["cpu_web"])

    def test_las_fotos_no_miden_intervalos_ni_cruces(self):
        m = informe.metricas(nivel("F0", fotos=True))
        for k in ("p99_ms", "pct_80", "perdidos_pct", "cruce_p95_ms", "cruce_max_ms"):
            self.assertIsNone(m[k], k)
        self.assertEqual(informe.veredicto(m)[0], "PASA")           # repintado, tareas largas y deriva de la música

    def test_sin_longtask_se_aproxima_con_raf(self):
        d = nivel("N0", soportado=False, tarea_max=120.0)
        d["raf"]["mayor_50"] = 6
        m = informe.metricas(d)
        self.assertTrue(m["tareas_aprox"])
        self.assertEqual(m["tarea_max_ms"], 120.0)
        self.assertAlmostEqual(m["tareas_min"], 6 / 54.0 * 60, places=3)
        self.assertEqual(informe.veredicto(m), ("NO PASA", ["tarea_max_ms", "tareas_min"]))

    def test_sin_ningun_dato(self):
        self.assertEqual(informe.veredicto(informe.metricas({"nivel": "N0"}))[0], "SIN DATOS")

    def test_margen_es_la_subida_sobre_el_umbral(self):
        base, otro = informe.metricas(nivel("N0", p99=41.0)), informe.metricas(nivel("N1", p99=47.0))
        mg = {k: (d, f) for k, d, f in informe.margen(otro, base)}
        self.assertAlmostEqual(mg["p99_ms"][0], 6.0)
        self.assertAlmostEqual(mg["p99_ms"][1], 0.10)

    def test_la_cpu_del_nivel_sale_de_su_ventana(self):
        d0, d1 = nivel("N0", inicio_s=0), nivel("N1", inicio_s=100)
        s = sistema(niveles={"N0": (5, 30.0), "N1": (105, 90.0)})        # la muestra de cada nivel arranca tras su calentamiento
        s["muestras"] += [{"t": T0.timestamp() + 80, "cpu_web": 999.0, "cpu_gpu": 0, "cpu_app": 0, "rss_web_mb": 1.0}]
        self.assertAlmostEqual(informe.sistema_del_nivel(s, d0)["cpu_web"], 30.0)
        self.assertAlmostEqual(informe.sistema_del_nivel(s, d1)["cpu_web"], 90.0)
        self.assertEqual(informe.sistema_del_nivel(None, d0), {})
        self.assertEqual(informe.sistema_del_nivel(s, nivel("N2", inicio_s=500)), {})
        # sin proceso web en la muestra (rss 0) no hay CPU de la página
        s2 = {"muestras": [{"t": T0.timestamp() + 6, "cpu_web": 0.0, "rss_web_mb": 0.0, "cpu_app": 5.0}]}
        self.assertIsNone(informe.sistema_del_nivel(s2, d0)["cpu_web"])


class TestInforme(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.banco = os.path.join(self.tmp.name, "banco")

    def hacer(self, niveles, sis=None, **kw):
        escribir_banco(self.banco, niveles, sis)
        return informe.informe(self.banco, **kw)

    def test_tabla_veredictos_y_margenes(self):
        niveles = [nivel("N0", inicio_s=0), nivel("N1", p99=44.0, inicio_s=100), nivel("N2", p99=70.0, inicio_s=200),
                   nivel("N3", inicio_s=300), nivel("N4", p99=90.0, mayor80=20, inicio_s=400), nivel("F0", fotos=True, inicio_s=500)]
        s = sistema(niveles={"N0": (5, 30.0), "N1": (105, 33.0), "N2": (205, 40.0), "N3": (305, 31.0), "N4": (405, 80.0), "F0": (505, 10.0)})
        t = self.hacer(niveles, s)
        self.assertIn("## Corrida c1 (cpu200)", t)
        self.assertIn("| Métrica | Umbral | N0 | N1 | N2 | N3 | N4 | F0 |", t)
        self.assertIn("| **Veredicto** |", t)
        fila = [l for l in t.splitlines() if l.startswith("| **Veredicto**")][0]
        self.assertEqual([c.strip() for c in fila.split("|")[3:-1]], ["**PASA**", "**PASA**", "**NO PASA**", "**PASA**", "**NO PASA**", "**PASA**"])
        self.assertIn("**70,0**", t)                                    # p99 de N2 incumple
        self.assertIn("- N2 no pasa por: Intervalo entre fotogramas, p99 (ms).", t)
        self.assertIn("- N4 no pasa por: ", t)
        self.assertIn("CPU del proceso web", t)
        self.assertIn("**80,0**", t)
        # márgenes: N1 sube 3 ms de p99 (5 % del umbral) y cabe; N2 no cabe
        marg = {l.split("|")[1].strip(): l for l in t.splitlines() if l.startswith("| ") and "|" in l and any(
            l.startswith(f"| {e} |") for e in ("fundidos de imagen", "zoom", "sonido ambiente", "los tres efectos a la vez"))}
        self.assertTrue(marg["fundidos de imagen"].rstrip().endswith("| sí |"), marg["fundidos de imagen"])
        self.assertTrue(marg["zoom"].rstrip().endswith("| no |"), marg["zoom"])
        self.assertTrue(marg["sonido ambiente"].rstrip().endswith("| sí |"), marg["sonido ambiente"])
        self.assertIn("Fallan N2, N4. Pasan: N0, N1, N3, F0.", t)
        self.assertIn("El primer nivel que falla marca qué lo provoca: el zoom", t)

    def test_todo_pasa(self):
        t = self.hacer([nivel("N0"), nivel("N1")])
        self.assertIn("Todos los niveles medidos pasan los umbrales", t)
        self.assertIn("Sin muestras de CPU del ejecutor", t)

    def test_la_base_que_falla_lo_dice(self):
        t = self.hacer([nivel("N0", p99=80.0), nivel("N1", p99=80.0)])
        self.assertIn("La línea base (N0) ya no pasa", t)

    def test_niveles_sin_el_efecto_aplicado_no_valen(self):
        """Banco generado antes de la rama de efectos: N1 no tiene fundidos; su margen no vale."""
        t = self.hacer([nivel("N0"), nivel("N1", efectos={})])
        self.assertIn("N1: sin efectos aplicados (fundido_img)", t)
        linea = [l for l in t.splitlines() if l.startswith("| fundidos de imagen |")][0]
        self.assertIn("no vale (sin efecto aplicado)", linea)

    def test_avisa_de_pasada_incompleta_y_longtask_aproximado(self):
        t = self.hacer([nivel("N0", completo=False, soportado=False)])
        self.assertIn("N0: la pasada no llegó al final del segmento", t)
        self.assertIn("no da tareas largas", t)

    def test_varias_corridas_y_filtro(self):
        a = [nivel("N0", corrida="a", etiqueta="cpu200"), nivel("N1", corrida="a", etiqueta="cpu200")]
        b = [nivel("N0", corrida="b", etiqueta="sin_limite", p99=30.0)]
        escribir_banco(self.banco, a, corrida="a")
        escribir_banco(self.banco, b, corrida="b")
        t = informe.informe(self.banco)
        self.assertIn("## Corrida a (cpu200)", t)
        self.assertIn("## Corrida b (sin_limite)", t)
        self.assertNotIn("## Corrida a", informe.informe(self.banco, ["b"]))
        with self.assertRaises(ValueError):
            informe.informe(self.banco, ["zzz"])

    def test_sin_resultados(self):
        os.makedirs(self.banco)
        with self.assertRaisesRegex(ValueError, "no hay resultados"):
            informe.informe(self.banco)

    def test_ignora_ficheros_raros(self):
        escribir_banco(self.banco, [nivel("N0")])
        carpeta = os.path.join(self.banco, ".cache", "banco")
        for nombre, contenido in (("roto.json", "{no"), ("lista.json", "[1,2]"), ("otro.txt", "x"), ("sin.json", '{"nivel":"N0"}')):
            with open(os.path.join(carpeta, nombre), "w") as f:
                f.write(contenido)
        self.assertIn("## Corrida c1", informe.informe(self.banco))

    def test_cli_escribe_el_fichero_y_dice_donde(self):
        escribir_banco(self.banco, [nivel("N0")])
        salida = os.path.join(self.tmp.name, "sub", "informe.md")
        r = subprocess.run([sys.executable, os.path.join(TOOLS, "informe.py"), self.banco, "--salida", salida],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(salida, r.stdout)
        with open(salida, encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("# Banco de fluidez: informe"))
        r = subprocess.run([sys.executable, os.path.join(TOOLS, "informe.py"), self.banco, "--salida", "-"], capture_output=True, text=True)
        self.assertIn("## Corrida c1", r.stdout)
        r = subprocess.run([sys.executable, os.path.join(TOOLS, "informe.py"), os.path.join(self.tmp.name, "vacio")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)

    def test_por_defecto_va_a_docs_investigacion(self):
        self.assertTrue(os.path.isdir(os.path.join(RAIZ, "docs", "investigacion")))
        self.assertEqual(os.path.dirname(informe.RAIZ), os.path.dirname(RAIZ))


class TestMuestrear(unittest.TestCase):
    def test_parsea_stat_con_nombre_raro(self):
        linea = "1234 (Web Content (x) y) S 77 1234 1234 0 -1 4194304 100 0 0 0 150 30 0 0 20 0 5 0 100 1000000 2500 18446744073709551615"
        p = muestrear.parsear_stat(linea)
        self.assertEqual((p["pid"], p["comm"], p["ppid"], p["ticks"], p["rss_pag"]), (1234, "Web Content (x) y", 77, 180, 2500))
        self.assertEqual(p["estado"], "S")
        self.assertIsNone(muestrear.parsear_stat("basura"))
        self.assertIsNone(muestrear.parsear_stat("1 (a) S 1 2"))

    def test_clases(self):
        self.assertEqual(muestrear.clase_de("WebKitWebProces"), "web")
        self.assertEqual(muestrear.clase_de("WebKitGPUProces"), "gpu")
        self.assertEqual(muestrear.clase_de("WebKitNetworkPr"), "red")
        self.assertEqual(muestrear.clase_de("montador-app"), "app")

    def test_arbol_y_muestra(self):
        def p(pid, ppid, comm, ticks, rss=256):
            return {"pid": pid, "ppid": ppid, "comm": comm, "ticks": ticks, "rss_pag": rss}
        a = {1: p(1, 0, "montador-app", 0), 2: p(2, 1, "WebKitWebProces", 0), 3: p(3, 2, "bwrap", 0), 9: p(9, 0, "otro", 0)}
        self.assertEqual(sorted(muestrear.arbol(1, a)), [1, 2, 3])
        n = muestrear.TICKS
        b = {1: p(1, 0, "montador-app", n // 2), 2: p(2, 1, "WebKitWebProces", n), 3: p(3, 2, "bwrap", n // 4),
             4: p(4, 1, "WebKitGPUProces", 1000)}          # el 4 es nuevo: no cuenta CPU hasta tener dos muestras
        m = muestrear.muestra(muestrear.arbol(1, a), muestrear.arbol(1, b), 1.0)
        self.assertEqual((m["cpu_web"], m["cpu_gpu"]), (100.0, 0.0))
        self.assertAlmostEqual(m["cpu_app"], 75.0, delta=2.0)             # app (50) + bwrap (25), contados como «app»
        self.assertGreater(m["rss_web_mb"], 0)
        self.assertEqual(muestrear.arbol(5, a), {})
        a[2]["estado"] = "Z"                                              # un zombi no cuenta (ni sus hijos)
        self.assertEqual(sorted(muestrear.arbol(1, a)), [1])

    @unittest.skipUnless(os.path.isdir("/proc/self"), "sin /proc")
    def test_mide_un_proceso_que_trabaja(self):
        with tempfile.TemporaryDirectory() as t:
            salida = os.path.join(t, "s.json")
            hijo = subprocess.Popen([sys.executable, "-c", "while True: pass"])
            try:
                time.sleep(0.2)
                m = subprocess.Popen([sys.executable, os.path.join(TOOLS, "muestrear.py"), "--pid", str(hijo.pid), "--salida", salida,
                                      "--corrida", "c", "--etiqueta", "e", "--limite", "CPUQuota=200%", "--intervalo", "0.2"])
                time.sleep(1.5)
                m.terminate()
                self.assertEqual(m.wait(10), 0)
            finally:
                hijo.kill()
                hijo.wait()
            with open(salida, encoding="utf-8") as f:
                d = json.load(f)
            self.assertEqual((d["corrida"], d["etiqueta"], d["limite"], d["pid_app"]), ("c", "e", "CPUQuota=200%", hijo.pid))
            self.assertGreaterEqual(len(d["muestras"]), 4)
            medias = [x["cpu_app"] for x in d["muestras"][1:]]
            self.assertGreater(sum(medias) / len(medias), 60.0)           # el bucle gasta ~1 núcleo
            self.assertTrue(all(0 <= x["t"] - time.time() + 10 for x in d["muestras"]))

    def test_para_si_el_proceso_desaparece(self):
        with tempfile.TemporaryDirectory() as t:
            salida = os.path.join(t, "s.json")
            hijo = subprocess.Popen(["sleep", "0.6"])
            r = subprocess.run([sys.executable, os.path.join(TOOLS, "muestrear.py"), "--pid", str(hijo.pid), "--salida", salida,
                                "--intervalo", "0.2"], timeout=20)
            hijo.wait()
            self.assertEqual(r.returncode, 0)
            self.assertTrue(os.path.isfile(salida))


APP_FALSA = r'''#!/usr/bin/env python3
"""Una app de mentira: hace lo que haría banco.js (escribir un JSON por nivel y el de fin) y se queda esperando."""
import json, os, sys, time, urllib.parse
q = urllib.parse.parse_qs(os.environ["MONTADOR_BANCO"])
corrida, etiqueta = q["corrida"][0], q["etiqueta"][0]
carpeta = os.path.join(os.environ["MONTADOR_PROYECTO"], ".cache", "banco")
os.makedirs(carpeta, exist_ok=True)
with open(os.environ["PRUEBA_REGISTRO"], "a") as f:
    cg = open("/proc/self/cgroup").read().strip().split(":")[-1]
    try:
        cpu = open("/sys/fs/cgroup" + cg + "/cpu.max").read().strip()
    except OSError:
        cpu = "?"
    f.write(json.dumps({"pid": os.getpid(), "corrida": corrida, "etiqueta": etiqueta, "cpu_max": cpu, "raiz": os.environ.get("MONTADOR_RAIZ"),
                        "solo": q.get("solo"), "max": q.get("max"), "calidad": q.get("calidad")}) + "\n")
time.sleep(float(os.environ.get("PRUEBA_TARDA", "0.5")))
modelo = json.load(open(os.environ["PRUEBA_NIVEL"]))
for n in ("N0", "N1"):
    d = dict(modelo, nivel=n, corrida=corrida, etiqueta=etiqueta)
    d["segmento"] = dict(d["segmento"], id=n)
    json.dump(d, open(os.path.join(carpeta, f"{corrida}-{n}.json"), "w"))
json.dump({"version": 1, "nivel": "fin", "corrida": corrida, "datos": {}}, open(os.path.join(carpeta, f"{corrida}-fin.json"), "w"))
time.sleep(60)
'''


class TestEjecutor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.banco = os.path.join(self.tmp.name, "banco")
        os.makedirs(self.banco)
        with open(os.path.join(self.banco, "proyecto.json"), "w") as f:
            json.dump({"titulo": "B", "banco": True, "segmentos": []}, f)
        self.app = os.path.join(self.tmp.name, "app_falsa.py")
        with open(self.app, "w") as f:
            f.write(APP_FALSA)
        os.chmod(self.app, os.stat(self.app).st_mode | stat.S_IXUSR)
        self.modelo = os.path.join(self.tmp.name, "nivel.json")
        with open(self.modelo, "w") as f:
            json.dump(nivel("N0", inicio_s=0), f)
        self.registro = os.path.join(self.tmp.name, "registro.jsonl")
        self.informe = os.path.join(self.tmp.name, "informe.md")

    def correr(self, *args, entorno=None, banco=None, timeout=90, tools=TOOLS):
        env = {**os.environ, "MONTADOR_APP": self.app, "PRUEBA_REGISTRO": self.registro, "PRUEBA_NIVEL": self.modelo,
               "MONTADOR_PYTHON": sys.executable, **(entorno or {})}
        return subprocess.run(["bash", os.path.join(tools, "ejecutar.sh"), banco or self.banco, *args], capture_output=True,
                              text=True, env=env, timeout=timeout)

    def registros(self):
        try:
            with open(self.registro) as f:
                return [json.loads(l) for l in f if l.strip()]
        except OSError:
            return []

    def vivo(self, pid):
        try:
            os.kill(pid, 0)
            with open(f"/proc/{pid}/stat") as f:
                return f.read().split(") ")[-1].split()[0] != "Z"
        except OSError:
            return False

    def test_sin_si_no_abre_nada(self):
        r = self.correr()
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("--si", r.stderr)
        self.assertEqual(self.registros(), [])

    def test_no_es_un_banco(self):
        with open(os.path.join(self.banco, "proyecto.json"), "w") as f:
            json.dump({"titulo": "B", "segmentos": []}, f)
        r = self.correr("--si")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no es un banco", r.stderr)
        self.assertEqual(self.registros(), [])

    def test_sin_app_de_esta_rama_dice_como_compilarla(self):
        # desde una copia de tools/ sin `app/` al lado: en el repositorio, una app compilada se abriría de verdad
        tools = os.path.join(self.tmp.name, "raiz", "tools", "banco")
        shutil.copytree(TOOLS, tools)
        r = self.correr("--si", entorno={"MONTADOR_APP": ""}, tools=tools)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("MONTADOR_APP", r.stderr)

    def test_una_pasada_sin_limite_genera_informe_y_para_la_app(self):
        r = self.correr("--si", "--sin-limite", "--solo", "N0,N1", "--max", "5", "--calidad", "ligera", "--salida", self.informe)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        reg = self.registros()
        self.assertEqual(len(reg), 1)
        self.assertEqual((reg[0]["etiqueta"], reg[0]["solo"], reg[0]["max"], reg[0]["calidad"]),
                         ("sin_limite", ["N0,N1"], ["5"], ["ligera"]))
        self.assertEqual(os.path.realpath(reg[0]["raiz"]), os.path.realpath(RAIZ))
        self.assertFalse(self.vivo(reg[0]["pid"]), "la app falsa sigue viva")
        carpeta = os.path.join(self.banco, ".cache", "banco")
        sis = [f for f in os.listdir(carpeta) if f.startswith("sistema-")]
        self.assertEqual(len(sis), 1)
        with open(os.path.join(carpeta, sis[0])) as f:
            self.assertEqual(json.load(f)["limite"], "sin límite")
        with open(self.informe, encoding="utf-8") as f:
            t = f.read()
        self.assertIn("(sin_limite)", t)
        self.assertIn("| N0 | N1 |", t)

    @unittest.skipUnless(shutil.which("systemd-run") and subprocess.run(
        ["systemd-run", "--user", "--scope", "-q", "-p", "CPUQuota=200%", "true"], capture_output=True).returncode == 0,
        "sin systemd-run --user --scope")
    def test_por_defecto_dos_pasadas_la_primera_con_limite_de_cpu(self):
        r = self.correr("--si", "--salida", self.informe)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        reg = self.registros()
        self.assertEqual([x["etiqueta"] for x in reg], ["cpu200", "sin_limite"])
        self.assertEqual(reg[0]["cpu_max"], "200000 100000")              # la app falsa corrió en un scope con CPUQuota=200%
        self.assertNotEqual(reg[1]["cpu_max"], "200000 100000")
        self.assertFalse(any(self.vivo(x["pid"]) for x in reg))
        with open(self.informe, encoding="utf-8") as f:
            t = f.read()
        self.assertIn("(cpu200)", t)
        self.assertIn("(sin_limite)", t)
        self.assertIn("CPUQuota=200%", t)

    def test_cpu_otro_valor(self):
        if subprocess.run(["systemd-run", "--user", "--scope", "-q", "-p", "CPUQuota=150%", "true"], capture_output=True).returncode != 0:
            self.skipTest("sin systemd-run --user --scope")
        r = self.correr("--si", "--solo-limite", "--cpu", "150", "--sin-informe")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        reg = self.registros()
        self.assertEqual(([x["etiqueta"] for x in reg], reg[0]["cpu_max"]), (["cpu150"], "150000 100000"))
        self.assertFalse(os.path.exists(self.informe))

    def test_si_la_app_muere_antes_de_acabar_falla_sin_colgarse(self):
        with open(self.app, "w") as f:
            f.write("#!/bin/sh\nexit 3\n")
        r = self.correr("--si", "--sin-limite", "--sin-informe", timeout=30)
        self.assertEqual(r.returncode, 1)
        self.assertIn("terminó antes", r.stderr)

    def test_timeout(self):
        with open(self.app, "w") as f:
            f.write("#!/bin/sh\nsleep 60\n")
        r = self.correr("--si", "--sin-limite", "--sin-informe", "--timeout", "2", timeout=40)
        self.assertEqual(r.returncode, 1)
        self.assertIn("agotado el tiempo", r.stderr)

    def test_opciones_incompatibles_y_ayuda(self):
        self.assertEqual(self.correr("--si", "--sin-limite", "--solo-limite").returncode, 2)
        self.assertEqual(self.correr("--no-existe").returncode, 2)
        r = subprocess.run(["bash", os.path.join(TOOLS, "ejecutar.sh"), "--help"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn("--sin-limite", r.stdout)


if __name__ == "__main__":
    unittest.main()
