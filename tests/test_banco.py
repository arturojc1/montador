"""Banco de fluidez (montador/banco.py): el generador del montaje paralelo. Origen sintético en un temporal (120 bpm,
compás de 2 s), sin ffmpeg ni numpy; los «proxies» son ficheros pequeños (el generador no los abre)."""
import ast
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_estudio as te  # noqa: E402
from montador import banco, catalogo, elecciones, fotos, musica  # noqa: E402
from montador.__main__ import main  # noqa: E402


def _huellas(raiz):
    """{ruta relativa: sha256} de todo lo que hay bajo `raiz` (y los directorios, vacíos o no)."""
    res = {}
    for r, dirs, ficheros in os.walk(raiz):
        for x in dirs:
            res[os.path.relpath(os.path.join(r, x), raiz) + "/"] = ""
        for f in ficheros:
            p = os.path.join(r, f)
            with open(p, "rb") as fh:
                res[os.path.relpath(p, raiz)] = hashlib.sha256(fh.read()).hexdigest()
    return res


def _origen(base, ligeros=False):
    """Un proyecto de origen: 12 vídeos de 40 s con proxy, 30 fotos (algunas con vista), 1 canción de 300 s."""
    d = os.path.join(base, "origen")
    entradas = [te.video(f"V{k:02d}.MP4", f"{8 + k // 2:02d}:{(k % 2) * 30:02d}", dia=1 + k // 6, dur=40.0 + k)
                for k in range(12)]
    entradas += [te.foto(f"F{k:02d}.JPG", f"{10 + k // 6:02d}:{(k % 6) * 10:02d}", dia=1 + k // 15) for k in range(30)]
    for e in entradas:
        if e["tipo"] == "video":
            e["proxy"] = f"proxies/{e['id']}.mp4"
    te.escribir(os.path.join(d, "proyecto.json"), {
        "titulo": "Viaje de origen", "carpetas": ["/originales"], "carpetas_musica": ["/m"],
        "corte_dia": "06:00", "desfases": {}, "transicion": {"tipo": "fundido", "dur_s": 0.5},
        "segmentos": [{"id": "s1", "tipo": "clips", "titulo": "Día 1", "dias": [1], "cancion": "Clics",
                       "duracion_s": 100, "excluidos": []}]})
    te.escribir(os.path.join(d, "catalogo.json"), {"entradas": entradas})
    te.escribir(os.path.join(d, "musica.json"), {"canciones": [te.cancion()]})
    te.escribir(os.path.join(d, "frases.json"), {"frases": te.FRASES})
    te.escribir(os.path.join(d, "estudio", "s1.json"), {"segmento": "s1", "trozos": []})
    te.escribir(os.path.join(d, "estudio", "musica.json"), {"segmentos": {
        "s1": {"cancion": "Clics", "tramo": {"inicio_s": 10.0, "fin_s": 110.0}, "auto": False}}})
    ficheros = [(f"proxies/{e['id']}.mp4", b"PROXY" + e["id"].encode()) for e in entradas if e["tipo"] == "video"]
    if ligeros:
        ficheros += [(f".cache/proxies-240/{e['id']}.mp4", b"LIGERO") for e in entradas if e["tipo"] == "video"]
    ficheros += [("audio/Clics.mp3", b"MP3" * 100), ("audio/Clics.picos", b"PICOS1" + b"\0" * 20),
                 ("hojas/GX.jpg", b"\xff\xd8hoja"), ("hojas/fotos.json", b"{}")]
    ficheros += [(f"vistas/{e['id']}.jpg", b"\xff\xd8vista") for e in entradas if e["tipo"] == "foto"][:20]
    ficheros += [(f"vistas/mini/{e['id']}.jpg", b"\xff\xd8mini") for e in entradas if e["tipo"] == "foto"][:20]
    for rel, datos in ficheros:
        os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
        with open(os.path.join(d, rel), "wb") as f:
            f.write(datos)
    return d


def _leer(d, rel):
    with open(os.path.join(d, rel), encoding="utf-8") as f:
        return json.load(f)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.origen = _origen(self.tmp.name)
        self.destino = os.path.join(self.tmp.name, "banco")

    def crear(self, **kw):
        sal = []
        r = banco.crear(self.origen, self.destino, avisar=sal.append, **kw)
        r["salida"] = sal
        return r


class TestCrear(Base):
    def test_genera_n0_y_n5(self):
        self.crear(niveles=["N0", "N5"])
        p = _leer(self.destino, "proyecto.json")
        self.assertIs(p["banco"], True)
        self.assertEqual([s["id"] for s in p["segmentos"]], ["N0", "N5"])
        for nivel in ("N0", "N5"):
            self.assertTrue(os.path.isfile(os.path.join(self.destino, "estudio", f"{nivel}.json")))
        me = elecciones.cargar_musica_estudio(self.destino)["segmentos"]
        self.assertEqual(set(me), {"N0", "N5"})
        for k in ("catalogo.json", "musica.json", "frases.json", "estudio/musica.json"):
            self.assertTrue(os.path.isfile(os.path.join(self.destino, k)), k)

    def test_cada_segmento_dura_60_s_mas_menos_un_compas_y_se_monta_sin_avisos_de_hueco(self):
        r = self.crear(niveles=["N0", "N1", "N5"])
        for nivel in ("N0", "N1", "N5"):
            tramo = elecciones.tramo_del_segmento(self.destino, nivel)
            dur = tramo["fin_s"] - tramo["inicio_s"]
            self.assertAlmostEqual(dur, 60.0, delta=2.0, msg=nivel)      # el compás del origen es de 2 s
            c = r["comprobacion"][nivel]
            self.assertEqual((c["falta_s"], c["sobra_s"]), (0.0, 0.0), nivel)
            self.assertEqual(elecciones.validar(elecciones.cargar(self.destino, nivel), tramo), [], nivel)

    def test_n0_tiene_cortes_de_3_a_6_s_y_n5_de_1_s(self):
        r = self.crear(niveles=["N0", "N5"])
        n0, n5 = r["comprobacion"]["N0"], r["comprobacion"]["N5"]
        self.assertGreaterEqual(n0["dur_min_s"], 3.0)
        self.assertLessEqual(n0["dur_max_s"], 6.0)
        self.assertAlmostEqual(n5["dur_media_s"], 1.0, delta=0.15)
        self.assertGreater(n5["n_tomas"], 3 * n0["n_tomas"])
        # N5 usa una variante de la canción con compás de 2 pulsos; la de la base no se toca
        canciones = {c["cancion"]: c for c in musica.cargar(self.destino)}
        self.assertEqual(len(canciones), 2)
        var = [c for k, c in canciones.items() if "compás 2" in k][0]
        self.assertEqual(var["tiempos_compas"], 2)
        self.assertEqual(elecciones.tramo_del_segmento(self.destino, "N5")["tiempos_compas"], 2)
        self.assertEqual(elecciones.tramo_del_segmento(self.destino, "N0")["tiempos_compas"], 4)

    def test_mismo_material_y_misma_musica_en_n0_a_n4(self):
        self.crear(niveles=["N0", "N1", "N2", "N3", "N4"])
        base = [(t["archivo"], t["entrada_s"], t["salida_s"]) for t in elecciones.cargar(self.destino, "N0")]
        for nivel in ("N1", "N2", "N3", "N4"):
            otro = [(t["archivo"], t["entrada_s"], t["salida_s"]) for t in elecciones.cargar(self.destino, nivel)]
            self.assertEqual(otro, base, nivel)
        me = elecciones.cargar_musica_estudio(self.destino)["segmentos"]
        self.assertEqual(len({(m["cancion"], m["tramo"]["inicio_s"], m["tramo"]["fin_s"]) for m in me.values()}), 1)

    def test_los_trozos_salen_de_clips_con_proxy_y_no_se_repiten_demasiado(self):
        self.crear(niveles=["N0", "N5"])
        for nivel in ("N0", "N5"):
            trozos = elecciones.cargar(self.destino, nivel)
            claves = [(t["archivo"], t["entrada_s"], t["salida_s"]) for t in trozos]
            self.assertEqual(len(set(claves)), len(claves), nivel)           # ninguno repetido
            for t in trozos:
                self.assertTrue(os.path.isfile(os.path.join(self.destino, "proxies", t["archivo"].replace(".MP4", ".mp4"))))
        self.assertGreaterEqual(len({t["archivo"] for t in elecciones.cargar(self.destino, "N0")}), 8)

    def test_no_modifica_el_origen(self):
        antes = _huellas(self.origen)
        self.crear(niveles=["N0", "N4", "N5", "N6", "F0", "F1"])
        self.assertEqual(_huellas(self.origen), antes)

    def test_los_medios_se_sirven_desde_el_banco(self):
        """El servidor rechaza enlaces simbólicos que salen de la carpeta: hay que enlazar duro o copiar."""
        self.crear(niveles=["N0"])
        for rel in ("audio/Clics.mp3", "audio/Clics.picos"):
            p = os.path.join(self.destino, rel)
            self.assertTrue(os.path.isfile(p) and not os.path.islink(p), rel)
        carpeta = os.path.join(self.destino, "proxies")
        usados = {t["archivo"].replace(".MP4", ".mp4") for t in elecciones.cargar(self.destino, "N0")}
        self.assertTrue(usados and all(os.path.isfile(os.path.join(carpeta, u)) for u in usados))
        self.assertFalse(any(os.path.islink(os.path.join(carpeta, f)) for f in os.listdir(carpeta)))
        self.assertTrue(os.path.isfile(os.path.join(self.destino, "hojas", "GX.jpg")))

    def test_la_linea_del_banco_se_calcula_con_la_api(self):
        from montador.api import Api
        self.crear(niveles=["N0", "N5", "F0"])
        estado, cuerpo = Api(self.destino).llamar("linea", {})
        self.assertEqual(estado, 200)
        self.assertEqual([s["id"] for s in cuerpo["segmentos"]], ["N0", "N5", "F0"])
        for s in cuerpo["segmentos"]:
            self.assertEqual(s["errores"], [], s["id"])
            self.assertAlmostEqual(s["duracion_s"], 60.0, delta=2.5, msg=s["id"])
        self.assertTrue(all(t["proxy"] for t in cuerpo["segmentos"][0]["tomas"]))
        self.assertGreater(len(cuerpo["segmentos"][2]["fotos"]), 5)

    def test_n6_lleva_la_marca_de_interfaz_cargada(self):
        self.crear(niveles=["N5", "N6"])
        segs = {s["id"]: s for s in _leer(self.destino, "proyecto.json")["segmentos"]}
        self.assertTrue(segs["N6"]["banco"]["interfaz_cargada"])
        self.assertFalse(segs["N5"]["banco"]["interfaz_cargada"])
        self.assertEqual(elecciones.cargar(self.destino, "N6"), elecciones.cargar(self.destino, "N5"))

    def test_por_defecto_todos_los_niveles(self):
        self.crear()
        ids = [s["id"] for s in _leer(self.destino, "proyecto.json")["segmentos"]]
        self.assertEqual(ids, ["N0", "N1", "N2", "N3", "N4", "N5", "N6", "N7", "N8", "N9", "N10", "F0", "F1", "F2"])

    def test_la_pagina_y_el_informe_conocen_todos_los_niveles(self):
        raiz = os.path.dirname(os.path.dirname(os.path.abspath(banco.__file__)))
        with open(os.path.join(raiz, "montador", "estudio_web", "banco.js"), encoding="utf-8") as f:
            rx = re.search(r"BANCO_NIVELES = /(.+)/;", f.read()).group(1)
        self.assertEqual([n for n in banco.NIVELES if not re.match(rx, n)], [])
        with open(os.path.join(raiz, "tools", "banco", "informe.py"), encoding="utf-8") as f:
            self.assertEqual(ast.literal_eval(re.search(r"^NIVELES = (\(.+\))$", f.read(), re.M).group(1)), banco.NIVELES)

    def test_niveles_en_orden_y_sin_repetir(self):
        self.crear(niveles=["F0", "N0", "N0"])
        ids = [s["id"] for s in _leer(self.destino, "proyecto.json")["segmentos"]]
        self.assertEqual(ids, ["N0", "F0"])

    def test_nivel_desconocido(self):
        with self.assertRaisesRegex(ValueError, "N99"):
            self.crear(niveles=["N0", "N99"])
        self.assertFalse(os.path.exists(self.destino))

    def test_no_pisa_un_proyecto_ni_escribe_dentro_del_origen(self):
        self.crear(niveles=["N0"])
        with self.assertRaises(FileExistsError):
            banco.crear(self.origen, self.destino, niveles=["N0"], avisar=lambda *_: None)
        with self.assertRaisesRegex(ValueError, "origen"):
            banco.crear(self.origen, os.path.join(self.origen, "banco"), niveles=["N0"], avisar=lambda *_: None)
        with self.assertRaisesRegex(ValueError, "origen"):
            banco.crear(self.origen, self.origen, niveles=["N0"], avisar=lambda *_: None)

    def test_origen_sin_proyecto(self):
        with self.assertRaises(FileNotFoundError):
            banco.crear(os.path.join(self.tmp.name, "nada"), self.destino, avisar=lambda *_: None)

    def test_pocos_clips_da_error_claro(self):
        cat = _leer(self.origen, "catalogo.json")
        for e in cat["entradas"]:
            if e["tipo"] == "video":
                e["duracion_s"] = 1.0
        te.escribir(os.path.join(self.origen, "catalogo.json"), cat)
        with self.assertRaisesRegex(ValueError, "material"):
            self.crear(niveles=["N0"])


EFECTOS_NUEVOS = ("sonido", "nivel_db", "zoom", "zoom_pct", "fundido_img_entrada_s", "fundido_img_salida_s")
SIN_EFECTOS = tuple(k for k in elecciones.OPCIONALES if k not in EFECTOS_NUEVOS)      # un `elecciones` anterior a los efectos


class TestEfectos(Base):
    def test_sin_los_campos_de_efecto_se_avisa_y_no_se_escriben(self):
        """Con un `elecciones` sin zoom, fundidos de imagen ni ambiente, los niveles con efectos salen sin ellos."""
        imagen = elecciones.IMAGEN
        with mock.patch.object(elecciones, "OPCIONALES", SIN_EFECTOS):
            del elecciones.IMAGEN
            try:
                r = self.crear(niveles=["N0", "N1", "N4", "F1"])
            finally:
                elecciones.IMAGEN = imagen
        self.assertTrue(any("pendientes de la rama efectos" in a for a in r["avisos"]), r["avisos"])
        self.assertTrue(any("pendientes de la rama efectos" in l for l in r["salida"]))
        for nivel in ("N1", "N4"):
            for t in elecciones.cargar(self.destino, nivel):
                self.assertEqual(set(t) - set(elecciones.CAMPOS), set(), nivel)
        self.assertEqual(r["niveles"]["N4"]["efectos_aplicados"], [])
        self.assertEqual(r["niveles"]["N4"]["efectos_pendientes"], ["fundido", "zoom", "ambiente"])
        self.assertEqual(r["niveles"]["N0"]["efectos_pendientes"], [])

    def test_con_los_campos_se_escriben_por_nivel(self):
        extra = EFECTOS_NUEVOS                                          # los de verdad, sin simular nada
        r = self.crear(niveles=["N0", "N1", "N2", "N3", "N4", "N5", "F0", "F1"])
        self.assertFalse(any("pendientes" in a for a in r["avisos"]), r["avisos"])
        esperado = {"N0": set(), "N1": {"fundido_img_entrada_s", "fundido_img_salida_s"}, "N2": {"zoom", "zoom_pct"},
                    "N3": {"sonido"}, "N4": {"fundido_img_entrada_s", "fundido_img_salida_s", "zoom", "zoom_pct", "sonido"}}
        esperado["N5"] = esperado["N4"]
        for nivel, campos in esperado.items():
            trozos = elecciones.cargar(self.destino, nivel)
            for t in trozos:
                self.assertEqual(set(t) & set(extra), campos, nivel)      # todos los clips, y solo lo del nivel
        z = [t["zoom"] for t in elecciones.cargar(self.destino, "N2")]
        self.assertEqual(set(z), {"acercar", "alejar"})                  # alternan
        self.assertEqual({t["zoom_pct"] for t in elecciones.cargar(self.destino, "N2")}, {8})
        self.assertEqual({t["fundido_img_entrada_s"] for t in elecciones.cargar(self.destino, "N1")}, {0.5})
        self.assertEqual({t["sonido"] for t in elecciones.cargar(self.destino, "N3")}, {"ambiente"})
        f0, f1 = elecciones.cargar_estudio(self.destino, "F0"), elecciones.cargar_estudio(self.destino, "F1")
        self.assertNotIn("efectos", f0)
        self.assertEqual(set(f1["efectos"]), set(f1["fotos"]))
        e = next(iter(f1["efectos"].values()))
        self.assertEqual(set(e), {"zoom", "zoom_pct", "fundido_img_entrada_s", "fundido_img_salida_s"})

    def test_niveles_con_encadenado(self):
        r = self.crear(niveles=["N10", "F2"])
        self.assertEqual([r["niveles"][n]["efectos_pendientes"] for n in ("N10", "F2")], [[], []])
        cs = [t.get("encadenado_s") for t in elecciones.cargar(self.destino, "N10")]
        self.assertEqual((cs[0], set(cs[1:])), (None, {0.5}))            # todos menos el primero, que no tiene con quién
        f2 = elecciones.cargar_estudio(self.destino, "F2")
        self.assertEqual([f2["efectos"][f].get("encadenado_s") for f in f2["fotos"]], [None] + [0.5] * (len(f2["fotos"]) - 1))

    def test_con_efectos_a_medias_solo_se_avisa_de_los_que_faltan(self):
        with mock.patch.object(elecciones, "OPCIONALES", SIN_EFECTOS + ("zoom", "zoom_pct")):
            r = self.crear(niveles=["N1", "N2", "N4"])
        self.assertEqual(r["niveles"]["N4"]["efectos_aplicados"], ["zoom"])
        self.assertEqual(r["niveles"]["N4"]["efectos_pendientes"], ["fundido", "ambiente"])
        self.assertEqual(r["niveles"]["N2"]["efectos_pendientes"], [])
        self.assertTrue(any("N1" in a and "pendientes" in a for a in r["avisos"]))


class TestFotos(Base):
    def test_f0_y_f1_son_60_s_de_fotos(self):
        r = self.crear(niveles=["F0", "F1"])
        for nivel in ("F0", "F1"):
            datos = elecciones.cargar_estudio(self.destino, nivel)
            self.assertEqual(elecciones.validar_fotos(datos), [], nivel)
            self.assertEqual(datos["compases_por_foto"], 2)
            tramo = elecciones.tramo_del_segmento(self.destino, nivel)
            plan = fotos.plan(datos, tramo, catalogo.cargar(self.destino), nivel)
            self.assertEqual(plan["avisos"], [], nivel)
            self.assertAlmostEqual(plan["fotos"][-1]["t_segmento_s"] + plan["fotos"][-1]["dur_s"], 60.0, delta=2.0)
            self.assertGreaterEqual(len(plan["fotos"]), 10)
            self.assertEqual(r["comprobacion"][nivel]["n_fotos"], len(plan["fotos"]))
        self.assertEqual(elecciones.cargar_estudio(self.destino, "F0")["fotos"],
                         elecciones.cargar_estudio(self.destino, "F1")["fotos"])

    def test_prefiere_fotos_con_vista_y_las_enlaza(self):
        self.crear(niveles=["F0"])
        elegidas = elecciones.cargar_estudio(self.destino, "F0")["fotos"]
        idx = elecciones.indice(catalogo.cargar(self.destino))
        con_vista = [a for a in elegidas if os.path.isfile(os.path.join(self.destino, "vistas", idx[a]["id"] + ".jpg"))]
        self.assertEqual(con_vista, elegidas)            # el origen tiene 20 vistas: bastan para las ~15 fotos


class TestProxies(unittest.TestCase):
    def test_proxies_240_enlaza_los_ligeros_y_avisa_si_faltan(self):
        with tempfile.TemporaryDirectory() as t:
            origen = _origen(t, ligeros=True)
            r = banco.crear(origen, os.path.join(t, "b240"), niveles=["N0"], proxies="240", avisar=lambda *_: None)
            usados = {x["archivo"].replace(".MP4", ".mp4") for x in elecciones.cargar(os.path.join(t, "b240"), "N0")}
            self.assertTrue(all(os.path.isfile(os.path.join(t, "b240", ".cache", "proxies-240", u)) for u in usados))
            self.assertEqual(r["calidad"], "ligera")
            r = banco.crear(origen, os.path.join(t, "b540"), niveles=["N0"], proxies="540", avisar=lambda *_: None)
            self.assertEqual(r["calidad"], "normal")
            self.assertFalse(os.path.exists(os.path.join(t, "b540", ".cache", "proxies-240")))
        with tempfile.TemporaryDirectory() as t:
            origen = _origen(t)
            r = banco.crear(origen, os.path.join(t, "b"), niveles=["N0"], proxies="240", avisar=lambda *_: None)
            self.assertTrue(any("ligeros" in a for a in r["avisos"]), r["avisos"])

    def test_proxies_no_valido(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(ValueError):
                banco.crear(_origen(t), os.path.join(t, "b"), proxies="720", avisar=lambda *_: None)


class TestCli(Base):
    def test_banco_crear(self):
        sal = io.StringIO()
        with redirect_stdout(sal):
            codigo = main(["banco", "crear", "--desde", self.origen, "--destino", self.destino, "--niveles", "N0,N5"])
        self.assertEqual(codigo, 0)
        self.assertEqual([s["id"] for s in _leer(self.destino, "proyecto.json")["segmentos"]], ["N0", "N5"])
        self.assertIn("N0", sal.getvalue())
        self.assertIn(self.destino, sal.getvalue())

    def test_banco_crear_error_da_codigo_1(self):
        with mock.patch("sys.stderr", io.StringIO()) as err:
            codigo = main(["banco", "crear", "--desde", self.origen, "--destino", self.destino, "--niveles", "N99"])
        self.assertEqual(codigo, 1)
        self.assertIn("N99", err.getvalue())

    def test_exige_desde_y_destino(self):
        with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
            main(["banco", "crear", "--desde", self.origen])


if __name__ == "__main__":
    unittest.main()
