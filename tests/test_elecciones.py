"""Elecciones por segmento (generalizadas de Suiza '26) y propuesta automática. Lógica pura: sin numpy ni ffmpeg."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from montador import elecciones, musica, propuesta, voces as vc  # noqa: E402
from montador.elecciones import (LEAD_VOZ, COLA_VOZ, cuadrar, componer, validar, guardar, cargar)  # noqa: E402

INICIO = 100.0


def tramo(estribillo=INICIO + 8.0, segmento="s1"):
    """Tramo sintético: un pulso cada 0,5 s, compás de 2 s, 40 pulsos (20 s), estribillo en 8,0 del tramo."""
    return {"segmento": segmento, "inicio_s": INICIO, "fin_s": INICIO + 20.0, "tiempos_compas": 4,
            "pulsos": [round(0.5 * k, 3) for k in range(41)], "estribillo_s": estribillo}


def trozo(archivo, ent, sal, estado="elegido", ancla=None, voz=False, origen="propuesta"):
    return {"archivo": archivo, "entrada_s": ent, "salida_s": sal, "estado": estado, "ancla": ancla,
            "voz": voz, "origen": origen}


def catalogo(*clips):
    """clips: (archivo, hora 'HH:MM', duración)."""
    return [{"archivo": a, "id": a.replace(".", "_"), "tipo": "video", "fecha": f"2026-11-08T{h}:00",
             "duracion_s": d, "problemas": []} for a, h, d in clips]


CAT = catalogo(("A.MP4", "10:00", 60.0), ("B.MP4", "09:00", 60.0), ("C.MP4", "11:00", 60.0),
               ("D.MP4", "12:00", 60.0))


def duraciones(r):
    return [round(t["salida_s"] - t["entrada_s"], 3) for t in r["tomas"]]


class TestCuadrar(unittest.TestCase):
    def test_cuadrar_centra_dentro_del_rango(self):
        c = cuadrar(trozo("A.MP4", 1.3, 6.9), tramo())
        self.assertEqual(c["compases"], 2)
        self.assertAlmostEqual(c["entrada_c"], 2.1, places=6)
        self.assertAlmostEqual(c["salida_c"], 6.1, places=6)

    def test_cuadrar_rango_menor_que_un_compas_falla(self):
        with self.assertRaises(ValueError):
            cuadrar(trozo("A.MP4", 1.0, 2.5), tramo())

    def test_final_menor_de_8_pulsos_falla(self):
        with self.assertRaises(ValueError) as e:
            cuadrar(trozo("A.MP4", 0.0, 3.9, ancla="final"), tramo())
        self.assertIn("final", str(e.exception))

    def test_cuadrar_no_toca_el_trozo(self):
        t = trozo("A.MP4", 1.3, 6.9)
        cuadrar(t, tramo())
        self.assertNotIn("entrada_c", t)

    def test_compas_de_3_pulsos(self):
        t = dict(tramo(None), tiempos_compas=3, pulsos=[round(0.5 * k, 3) for k in range(37)])   # 12 compases de 1,5 s
        self.assertEqual(cuadrar(trozo("A.MP4", 0.0, 4.6), t)["compases"], 3)
        # el final necesita 8 pulsos: 3 compases de 3
        with self.assertRaises(ValueError):
            cuadrar(trozo("A.MP4", 0.0, 3.1, ancla="final"), t)
        self.assertEqual(cuadrar(trozo("A.MP4", 0.0, 4.6, ancla="final"), t)["compases"], 3)
        r = componer([trozo("A.MP4", 0.0, 9.0), trozo("B.MP4", 0.0, 9.0)], t, CAT, [])
        self.assertEqual((r["falta_s"], r["sobra_s"]), (0.0, 0.0))
        self.assertAlmostEqual(sum(duraciones(r)), 18.0, places=6)


class TestComponer(unittest.TestCase):
    def test_apertura_va_antes_de_la_musica(self):
        trozos = [trozo("A.MP4", 0.0, 4.0), trozo("B.MP4", 0.0, 4.0), trozo("C.MP4", 10.0, 23.3, ancla="apertura")]
        self.assertEqual(validar(trozos, tramo()), [])
        r = componer(trozos, tramo(None), CAT, [])
        self.assertEqual(r["apertura_s"], 13.28)                                  # fotogramas enteros a 25 fps
        ap = r["tomas"][0]
        self.assertEqual((ap["archivo"], ap["ancla"], ap["t_segmento_s"], ap["salida_s"]), ("C.MP4", "apertura", 0.0, 23.28))
        self.assertEqual([t["archivo"] for t in r["tomas"][1:]], ["B.MP4", "A.MP4"])
        self.assertEqual(r["tomas"][1]["t_segmento_s"], 13.28)                    # la música empieza al acabar
        self.assertTrue(validar([trozo("A.MP4", 0.0, 0.5, ancla="apertura")], tramo()))           # demasiado corta

    def test_la_apertura_puede_llevar_varios_trozos_seguidos(self):
        trozos = [trozo("C.MP4", 10.0, 12.03, ancla="apertura"), trozo("A.MP4", 0.0, 4.0), trozo("C.MP4", 15.0, 15.5, ancla="apertura"),
                  trozo("B.MP4", 0.0, 4.0), trozo("A.MP4", 20.0, 23.0, ancla="apertura")]
        self.assertEqual(validar(trozos, tramo()), [])
        r = componer(trozos, tramo(None), CAT, [])
        ap = r["tomas"][:3]
        self.assertEqual([(t["archivo"], t["entrada_s"], t["t_segmento_s"], t["junta"]) for t in ap],
                         [("C.MP4", 10.0, 0.0, "salida"), ("C.MP4", 15.0, 2.0, "las dos"), ("A.MP4", 20.0, 2.48, "entrada")])       # como en la lista
        self.assertEqual((r["apertura_s"], r["tomas"][3]["t_segmento_s"], r["tomas"][3]["ancla"]), (5.48, 5.48, None))
        self.assertTrue(validar([trozo("A.MP4", 0.0, 3.0, ancla="apertura"), trozo("B.MP4", 0.0, 0.3, ancla="apertura")], tramo()))      # un trozo así no se ve
        self.assertTrue(validar([trozo("A.MP4", 0.0, 4.0, ancla="final"), trozo("B.MP4", 0.0, 4.0, ancla="final")], tramo()))

    def test_tras_coloca_fuera_de_su_hora(self):
        # horas: B 09:00, A 10:00, C 11:00, D 12:00. D va tras B; C abre el segmento
        trozos = [trozo("A.MP4", 0.0, 4.0), trozo("B.MP4", 0.0, 4.0), trozo("C.MP4", 0.0, 4.0),
                  dict(trozo("D.MP4", 0.0, 4.0), tras={"archivo": "B.MP4", "entrada_s": 0.2})]
        r = componer(trozos, tramo(None), CAT, [])
        self.assertEqual([t["archivo"] for t in r["tomas"]], ["B.MP4", "D.MP4", "A.MP4", "C.MP4"])
        trozos[2]["tras"] = "inicio"
        r = componer(trozos, tramo(None), CAT, [])
        self.assertEqual([t["archivo"] for t in r["tomas"]], ["C.MP4", "B.MP4", "D.MP4", "A.MP4"])
        self.assertEqual(validar(trozos, tramo()), [])

    def test_tras_en_cadena_y_destino_que_no_esta(self):
        trozos = [trozo("A.MP4", 0.0, 4.0), trozo("B.MP4", 0.0, 4.0),
                  dict(trozo("C.MP4", 0.0, 4.0), tras={"archivo": "D.MP4", "entrada_s": 0.0}),
                  dict(trozo("D.MP4", 0.0, 4.0), tras="inicio")]
        r = componer(trozos, tramo(None), CAT, [])
        self.assertEqual([t["archivo"] for t in r["tomas"]], ["D.MP4", "C.MP4", "B.MP4", "A.MP4"])
        trozos[3]["estado"] = "descartado"                 # C iba tras D: vuelve a su hora y avisa
        r = componer(trozos, tramo(None), CAT, [])
        self.assertEqual([t["archivo"] for t in r["tomas"]], ["B.MP4", "A.MP4", "C.MP4"])
        self.assertTrue(any("ya no está elegido" in a for a in r["avisos"]), r["avisos"])

    def test_tras_ciclo_no_cuelga_y_no_valido_es_error(self):
        trozos = [dict(trozo("A.MP4", 0.0, 4.0), tras={"archivo": "B.MP4", "entrada_s": 0.0}),
                  dict(trozo("B.MP4", 0.0, 4.0), tras={"archivo": "A.MP4", "entrada_s": 0.0})]
        self.assertEqual(len(componer(trozos, tramo(None), CAT, [])["tomas"]), 2)
        for malo in ("final", {"archivo": "A.MP4"}, {"archivo": "../A", "entrada_s": 0}, 3):
            self.assertTrue(validar([dict(trozo("A.MP4", 0.0, 4.0), tras=malo)], tramo()), malo)

    def test_orden_por_fecha_y_entrada(self):
        trozos = [trozo("A.MP4", 6.0, 10.0), trozo("A.MP4", 0.0, 4.0), trozo("B.MP4", 0.0, 4.0)]
        r = componer(trozos, tramo(None), CAT, [])
        self.assertEqual([(t["archivo"], t["entrada_s"]) for t in r["tomas"]],
                         [("B.MP4", 0.0), ("A.MP4", 0.0), ("A.MP4", 6.0)])
        self.assertTrue(any("salto dentro del mismo vídeo" in a for a in r["avisos"]), r["avisos"])

    def test_solo_los_elegidos(self):
        trozos = [trozo("A.MP4", 0.0, 4.0), trozo("B.MP4", 0.0, 4.0, estado="propuesto"),
                  trozo("C.MP4", 0.0, 4.0, estado="descartado")]
        r = componer(trozos, tramo(None), CAT, [])
        self.assertEqual([t["archivo"] for t in r["tomas"]], ["A.MP4"])

    def test_ancla_estribillo_empieza_en_su_compas(self):
        trozos = [trozo("A.MP4", 0.0, 4.0), trozo("B.MP4", 0.0, 4.0), trozo("C.MP4", 0.0, 4.0, ancla="estribillo"),
                  trozo("D.MP4", 0.0, 4.0, ancla="final"), trozo("A.MP4", 10.0, 14.0)]
        t = tramo()
        r = componer(trozos, t, CAT, [])
        est = next(x for x in r["tomas"] if x["archivo"] == "C.MP4")
        self.assertAlmostEqual(est["t_segmento_s"], 8.0, places=6)
        self.assertAlmostEqual(est["t_segmento_s"], t["estribillo_s"] - t["inicio_s"], places=6)
        self.assertEqual([x["archivo"] for x in r["tomas"]], ["B.MP4", "A.MP4", "C.MP4", "A.MP4", "D.MP4"])
        self.assertEqual(r["falta_s"], 0.0)
        self.assertEqual(r["sobra_s"], 0.0)

    def test_final_cierra_y_suma_igual_al_tramo(self):
        trozos = [trozo("D.MP4", 0.0, 8.5, ancla="final"), trozo("A.MP4", 0.0, 4.4), trozo("B.MP4", 0.0, 8.3)]
        r = componer(trozos, tramo(None), CAT, [])
        self.assertEqual(r["tomas"][-1]["archivo"], "D.MP4")
        self.assertEqual(r["tomas"][-1]["ancla"], "final")
        self.assertAlmostEqual(sum(duraciones(r)), 20.0, places=6)
        self.assertEqual((r["falta_s"], r["sobra_s"]), (0.0, 0.0))
        fin = 0.0
        for x, d in zip(r["tomas"], duraciones(r)):
            self.assertAlmostEqual(x["t_segmento_s"], fin, places=6); fin += d

    def test_falta_material_avisa_sin_rellenar(self):
        r = componer([trozo("A.MP4", 0.0, 4.0)], tramo(None), CAT, [])
        self.assertEqual(len(r["tomas"]), 1)
        self.assertAlmostEqual(r["falta_s"], 16.0, places=6)
        self.assertTrue(any("16,0 s" in a for a in r["avisos"]), r["avisos"])

    def test_sobra_recorta_a_los_largos_sin_bajar_de_2_compases(self):
        trozos = [trozo("A.MP4", 0.0, 8.0), trozo("B.MP4", 0.0, 4.0), trozo("D.MP4", 0.0, 12.0, ancla="final")]
        r = componer(trozos, tramo(None), CAT, [])
        dur = {x["archivo"]: d for x, d in zip(r["tomas"], duraciones(r))}
        self.assertAlmostEqual(dur["A.MP4"], 4.0, places=6)
        self.assertAlmostEqual(dur["B.MP4"], 4.0, places=6)
        self.assertAlmostEqual(dur["D.MP4"], 12.0, places=6)
        self.assertEqual(r["sobra_s"], 0.0)
        a = next(x for x in r["tomas"] if x["archivo"] == "A.MP4")
        self.assertTrue(0.0 <= a["entrada_s"] and a["salida_s"] <= 8.0)

    def test_sobra_sin_poder_recortar_avisa(self):
        trozos = [trozo("A.MP4", 0.0, 4.0), trozo("B.MP4", 0.0, 4.0), trozo("D.MP4", 0.0, 16.0, ancla="final")]
        r = componer(trozos, tramo(None), CAT, [])
        self.assertAlmostEqual(r["sobra_s"], 4.0, places=6)
        self.assertTrue(any("4,0 s" in a and "sobra" in a for a in r["avisos"]), r["avisos"])

    def test_voz_cubre_la_frase(self):
        voces = [{"archivo": "A.MP4", "inicio_s": 5.0, "fin_s": 7.0, "texto": "hola"}]
        r = componer([trozo("A.MP4", 1.0, 8.0, voz=True)], tramo(None), CAT, voces)
        t = r["tomas"][0]
        self.assertTrue(t["voz"])
        self.assertLessEqual(t["entrada_s"], 5.0 - LEAD_VOZ)
        self.assertGreaterEqual(t["salida_s"], 7.0 + COLA_VOZ)
        self.assertGreaterEqual(t["entrada_s"], 1.0)
        self.assertLessEqual(t["salida_s"], 8.0)
        self.assertEqual(t["voz_texto"], "hola")

    def test_archivo_fuera_del_catalogo_falla_con_su_nombre(self):
        with self.assertRaises(ValueError) as e:
            componer([trozo("Z.MP4", 0.0, 4.0)], tramo(None), CAT, [])
        self.assertIn("Z.MP4", str(e.exception))

    def test_archivo_con_carpeta_y_repetido_por_id(self):
        cat = [{"archivo": "GoPro/X.MP4", "id": "GoPro__X", "tipo": "video", "fecha": "2026-11-08T10:00:00",
                "duracion_s": 30.0},
               {"archivo": "Y.MP4", "id": "c1__Y", "tipo": "video", "fecha": "2026-11-08T09:00:00", "duracion_s": 30.0},
               {"archivo": "Y.MP4", "id": "c2__Y", "tipo": "video", "fecha": "2026-11-08T11:00:00", "duracion_s": 30.0}]
        self.assertEqual(validar([trozo("GoPro/X.MP4", 0.0, 4.0)], tramo()), [])
        r = componer([trozo("GoPro/X.MP4", 0.0, 4.0), trozo("c2__Y", 0.0, 4.0), trozo("c1__Y", 0.0, 4.0)],
                     tramo(None), cat, [])
        self.assertEqual([t["archivo"] for t in r["tomas"]], ["c1__Y", "GoPro/X.MP4", "c2__Y"])
        with self.assertRaises(ValueError):
            componer([trozo("Y.MP4", 0.0, 4.0)], tramo(None), cat, [])      # ambiguo: hay que usar el id

    def test_componer_no_recorta_un_trozo_de_voz(self):
        voces = [{"archivo": "A.MP4", "inicio_s": 0.25, "fin_s": 7.5, "texto": "hola"}]
        trozos = [trozo("A.MP4", 0.0, 8.0, voz=True), trozo("B.MP4", 0.0, 8.0)]
        t = dict(tramo(None), pulsos=[round(0.5 * k, 3) for k in range(17)])
        r = componer(trozos, t, CAT, voces)
        d = {x["archivo"]: round(x["salida_s"] - x["entrada_s"], 3) for x in r["tomas"]}
        self.assertEqual(d["A.MP4"], 8.0)
        self.assertEqual(r["falta_s"], 0.0)


class TestSonidoPorClip(unittest.TestCase):
    def test_volumen_fuera_de_rango(self):
        for v in (-31, 1, 0.5, "x", True, None, float("nan")):
            t = dict(trozo("A.MP4", 0.0, 4.0), volumen_db=v)
            self.assertTrue(any("volumen" in e for e in validar([t], tramo())), v)
        for v in (-30, -6.5, 0, 0.0):
            self.assertEqual(validar([dict(trozo("A.MP4", 0.0, 4.0), volumen_db=v)], tramo()), [], v)

    def test_duck_valores(self):
        for v in (-10, 1, "x", True, None):
            t = dict(trozo("A.MP4", 0.0, 4.0), duck_db=v)
            self.assertTrue(any("duck" in e for e in validar([t], tramo())), v)
        for v in (-20, -14, 0, -14.0):
            self.assertEqual(validar([dict(trozo("A.MP4", 0.0, 4.0), duck_db=v)], tramo()), [], v)
        for k in ("fundido_entrada_s", "fundido_salida_s"):
            for v in (-0.1, 1.1, "x", True, None):
                self.assertTrue(any("fundido" in e for e in validar([dict(trozo("A.MP4", 0.0, 4.0), **{k: v})], tramo())), (k, v))
            self.assertEqual(validar([dict(trozo("A.MP4", 0.0, 4.0), **{k: 0.5})], tramo()), [])

    def test_tomas_llevan_campos(self):
        t = dict(trozo("A.MP4", 0.0, 4.0), volumen_db=-6, duck_db=-20, fundido_entrada_s=0.5, fundido_salida_s=0.25)
        r = componer([t, trozo("B.MP4", 0.0, 4.0)], tramo(None), CAT, [])
        con = next(x for x in r["tomas"] if x["archivo"] == "A.MP4")
        sin = next(x for x in r["tomas"] if x["archivo"] == "B.MP4")
        self.assertEqual((con["volumen_db"], con["duck_db"], con["fundido_entrada_s"], con["fundido_salida_s"]),
                         (-6, -20, 0.5, 0.25))
        self.assertFalse({"volumen_db", "duck_db", "fundido_entrada_s", "fundido_salida_s"} & set(sin))

    def test_limpiar_conserva_campos(self):
        t = dict(trozo("A.MP4", 0.0, 4.0), volumen_db=-6, duck_db=0)
        self.assertEqual(elecciones.limpiar([t])[0]["volumen_db"], -6)
        self.assertEqual(elecciones.limpiar([t])[0]["duck_db"], 0)


class TestValidar(unittest.TestCase):
    def test_ancla_en_trozo_no_elegido_es_error(self):
        for estado in ("propuesto", "descartado"):
            errores = validar([trozo("A.MP4", 0.0, 4.0, estado=estado, ancla="final")], tramo())
            self.assertTrue(any("ancla" in e and "elegido" in e for e in errores), (estado, errores))
        self.assertEqual(validar([trozo("A.MP4", 0.0, 4.0, ancla="final")], tramo()), [])

    def test_voz_que_corta_la_frase_no_es_error(self):
        voces = [{"archivo": "A.MP4", "inicio_s": 5.0, "fin_s": 7.0}]
        self.assertEqual(validar([trozo("A.MP4", 5.0, 9.0, voz=True)], tramo(), voces), [])
        self.assertEqual(validar([trozo("A.MP4", 4.0, 9.0, voz=True)], tramo(), voces), [])

    def test_voz_cuadrada_que_corta_la_frase_se_limita_a_la_toma(self):
        voces = [{"archivo": "A.MP4", "inicio_s": 5.0, "fin_s": 8.0}]
        t = trozo("A.MP4", 5.0 - LEAD_VOZ, 8.0 + COLA_VOZ, voz=True)
        self.assertEqual(cuadrar(t, tramo())["compases"], 1)
        self.assertEqual(validar([t], tramo(), voces), [])
        toma = componer([t], tramo(None), CAT, voces)["tomas"][0]
        self.assertGreaterEqual(toma["voz_inicio_s"], toma["entrada_s"])
        self.assertLessEqual(toma["voz_fin_s"], toma["salida_s"])

    def test_voz_de_otro_segmento_no_cuenta(self):
        voces = [{"segmento": "otro", "archivo": "A.MP4", "inicio_s": 5.0, "fin_s": 7.0}]
        t = trozo("A.MP4", 4.0, 9.0, voz=True)
        self.assertNotIn("voz_inicio_s", componer([t], tramo(None), CAT, voces)["tomas"][0])
        voces[0]["segmento"] = "s1"
        self.assertEqual(componer([t], tramo(None), CAT, voces)["tomas"][0]["voz_texto"], "")

    def test_voz_con_dos_frases_que_corta_no_es_error(self):
        voces = [{"archivo": "A.MP4", "inicio_s": 1.0, "fin_s": 2.0},
                 {"archivo": "A.MP4", "inicio_s": 7.0, "fin_s": 9.5}]
        self.assertEqual(validar([trozo("A.MP4", 0.5, 9.0, voz=True)], tramo(), voces), [])
        self.assertEqual(validar([trozo("A.MP4", 0.5, 10.5, voz=True)], tramo(), voces), [])

    def test_descartado_repetido_no_bloquea(self):
        self.assertEqual(validar([trozo("A.MP4", 0.0, 4.0), trozo("A.MP4", 0.0, 4.0, estado="descartado")],
                                 tramo()), [])
        self.assertTrue(validar([trozo("A.MP4", 0.0, 4.0), trozo("A.MP4", 0.0, 4.0, estado="propuesto")], tramo()))

    def test_trozo_valido_sin_errores(self):
        self.assertEqual(validar([trozo("A.MP4", 0.0, 4.0), trozo("B.MP4", 0.0, 1.0, estado="descartado")],
                                 tramo()), [])

    def test_tipos_raros_y_no_finitos_son_errores_no_excepciones(self):
        for cambio in ({"ancla": {}}, {"estado": ["x"]}, {"origen": {}}, {"ancla": ["final"]}, {"voz": 1},
                       {"entrada_s": float("nan")}, {"salida_s": float("inf")}, {"entrada_s": "1"}):
            errores = validar([dict(trozo("A.MP4", 10.0, 18.0), **cambio)], tramo())
            self.assertTrue(errores, cambio)

    def test_escribir_json_rechaza_nan(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                elecciones._escribir_json(os.path.join(d, "x.json"), {"x": float("nan")})
            self.assertEqual(os.listdir(d), [])

    def test_ajustar_es_un_id_reservado(self):
        with self.assertRaises(ValueError):
            elecciones.validar_id("ajustar")

    def test_valores_fuera_de_lo_permitido(self):
        malos = [dict(trozo("A.MP4", 0.0, 4.0), estado="quizá"), dict(trozo("A.MP4", 0.0, 4.0), ancla="medio"),
                 dict(trozo("A.MP4", 0.0, 4.0), origen="web"), trozo("../x.MP4", 0.0, 4.0),
                 trozo("/abs/x.MP4", 0.0, 4.0), trozo("a/../../x.MP4", 0.0, 4.0),
                 trozo("A.MP4", 4.0, 2.0), trozo("A.MP4", -1.0, 4.0), dict(trozo("A.MP4", 0.0, 4.0), extra=1)]
        for t in malos:
            self.assertTrue(validar([t], tramo()), t)


# --- proyecto sintético --------------------------------------------------------------------------------------------

def cancion(nombre="Clics", dur=200.0, estribillo=80.0, alta=lambda t: int(t // 4) % 2 == 0):
    """Entrada de musica.json de una canción a 120 bpm (compás de 2 s) con energía alta donde diga `alta`."""
    return {"cancion": nombre, "archivo": nombre + ".mp3", "ruta": f"/m/{nombre}.mp3", "duracion_s": dur,
            "bpm": 120.0, "bpm_alternativo": None, "pulsos": [round(k * 0.5, 4) for k in range(int(dur / 0.5) + 1)],
            "tiempos_compas": 4, "compas_s": 2.0, "fase_compas": 0, "fase_s": 0.0, "confianza": 0.9,
            "energia": [{"t": k * 0.5, "rms": 0.5 if alta(k * 0.5) else 0.1} for k in range(int(dur / 0.5))],
            "estribillo_s": estribillo, "estribillo_auto": estribillo, "revisar": False, "bpm_forzado": None,
            "ajustes": {}}


def video(archivo, hora, dur=30.0, dia=1, momentos=(), **kw):
    e = {"id": archivo.replace("/", "__").rsplit(".", 1)[0], "archivo": archivo, "ruta": f"/v/{archivo}",
         "carpeta": "/v", "tipo": "video", "duracion_s": dur, "fecha": f"2026-11-{9 + dia:02d}T{hora}:00",
         "dia": dia, "problemas": [], "problemas_auto": [], "descripcion": f"desc {archivo}",
         "momentos": list(momentos), "calidad": 4, "etiquetas": [], "proxy": None}
    e.update(kw)
    return e


def foto(archivo, fecha, dia=2):
    return {"id": archivo.rsplit(".", 1)[0], "archivo": archivo, "ruta": f"/v/{archivo}", "carpeta": "/v",
            "tipo": "foto", "duracion_s": None, "fecha": fecha, "dia": dia, "problemas": [], "problemas_auto": [],
            "descripcion": "", "momentos": [], "calidad": None, "etiquetas": []}


def frase(archivo, ini, fin, punt, texto="¡Qué bonito!"):
    return {"id": f"{archivo}@{ini}", "entrada": archivo.rsplit(".", 1)[0], "archivo": archivo,
            "ruta": f"/v/{archivo}", "dia": 1, "fecha": "", "inicio_s": ini, "fin_s": fin, "texto": texto,
            "confianza": 0.8, "motivos": [], "puntuacion": punt}


class Proyecto:
    """Un proyecto en un temporal: proyecto.json, catalogo.json, musica.json y frases.json."""

    def __init__(self, segmentos, entradas, canciones=None, frases=()):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.p = {"titulo": "Prueba", "carpetas": ["/v"], "carpetas_musica": ["/m"], "segmentos": segmentos}
        self.entradas, self.canciones, self.frases = entradas, canciones or [cancion()], list(frases)
        for nombre, datos in (("proyecto.json", self.p), ("catalogo.json", {"entradas": entradas}),
                              ("musica.json", {"canciones": self.canciones}), ("frases.json", {"frases": self.frases})):
            with open(os.path.join(self.d, nombre), "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False)

    def proponer(self, **kw):
        return propuesta.proponer(self.d, **kw)

    def leer(self, nombre):
        with open(os.path.join(self.d, "estudio", nombre), encoding="utf-8") as f:
            return json.load(f)

    def componer(self, sid):
        return elecciones.componer_segmento(self.d, sid)

    def cerrar(self):
        self.tmp.cleanup()


def seg_clips(sid="s1", **kw):
    s = {"id": sid, "tipo": "clips", "titulo": "Día 1", "dias": [1], "cancion": "Clics", "excluidos": []}
    s.update(kw)
    return s


def clips(n, dur=30.0, dia=1):
    return [video(f"GoPro/GX{k:03d}.MP4", f"{8 + k // 6:02d}:{(k % 6) * 10:02d}", dur, dia,
                  momentos=[f"0:{5 + (k % 3) * 3:02d} – algo", "0:25 – otro"]) for k in range(n)]


class TestGuardar(unittest.TestCase):
    def setUp(self):
        self.pr = Proyecto([seg_clips()], CAT)
        self.d = self.pr.d

    def tearDown(self):
        self.pr.cerrar()

    def test_guardar_y_cargar_ida_y_vuelta(self):
        self.assertIsNone(cargar(self.d, "s1"))
        trozos = [trozo("A.MP4", 0.0, 4.0), trozo("B.MP4", 1.0, 5.0, estado="descartado", origen="catalogo"),
                  trozo("C.MP4", 2.0, 6.0, estado="propuesto", origen="añadido", voz=True)]
        guardar(self.d, "s1", trozos, tramo=tramo(), voces=[])
        guardar(self.d, "s1", trozos, tramo=tramo(), voces=[])
        self.assertEqual(cargar(self.d, "s1"), trozos)
        self.assertEqual(os.listdir(os.path.join(self.d, "estudio")), ["s1.json"])       # sin .tmp
        with open(os.path.join(self.d, "estudio", "s1.json"), encoding="utf-8") as f:
            texto = f.read()
        self.assertIn("añadido", texto)
        self.assertNotIn("/home", texto)

    def test_guardar_rechaza_dos_estribillos(self):
        trozos = [trozo("A.MP4", 0.0, 4.0, ancla="estribillo"), trozo("B.MP4", 0.0, 4.0, ancla="estribillo")]
        with self.assertRaises(ValueError) as e:
            guardar(self.d, "s1", trozos, tramo=tramo(), voces=[])
        self.assertIn("estribillo", str(e.exception))
        self.assertIsNone(cargar(self.d, "s1"))

    def test_guardar_rechaza_estribillo_sin_estribillo_s(self):
        with self.assertRaises(ValueError) as e:
            guardar(self.d, "s1", [trozo("A.MP4", 0.0, 4.0, ancla="estribillo")], tramo=tramo(None), voces=[])
        self.assertIn("estribillo", str(e.exception))
        self.assertIsNone(cargar(self.d, "s1"))

    def test_guardar_segmento_sin_tramo_falla_claro(self):
        with self.assertRaises(ValueError) as e:
            guardar(self.d, "s1", [trozo("A.MP4", 0.0, 4.0)], voces=[])
        self.assertIn("s1", str(e.exception))
        self.assertIsNone(cargar(self.d, "s1"))

    def test_id_de_segmento_no_valido(self):
        for malo in ("../x", "a/b", ".oculto", "musica", ""):
            with self.assertRaises(ValueError, msg=malo):
                guardar(self.d, malo, [], tramo=tramo(), voces=[])

    def test_tramo_del_estudio_y_propuestas_del_segmento(self):
        elecciones.guardar_musica_estudio(self.d, {"segmentos": {"s1": {
            "cancion": "Clics", "tramo": {"inicio_s": 10.1, "fin_s": 29.9}, "auto": True}}})
        t = elecciones.tramo_del_segmento(self.d, "s1")
        self.assertEqual((t["inicio_s"], t["fin_s"], t["segmento"]), (10.0, 30.0, "s1"))
        guardar(self.d, "s1", [trozo("A.MP4", 0.0, 4.0, voz=True)], voces=[])
        os.makedirs(os.path.join(self.d, "proxies"))
        open(os.path.join(self.d, "proxies", "A_MP4.mp4"), "w").close()
        with open(os.path.join(self.d, "frases.json"), "w", encoding="utf-8") as f:
            json.dump({"frases": [{"archivo": "A.MP4", "inicio_s": 1.0, "fin_s": 2.0, "texto": "hola"}]}, f)
        r = elecciones.propuestas_del_segmento(self.d, "s1")
        self.assertEqual((r[0]["proxy"], r[0]["texto"], r[0]["fecha"]),
                         ("proxies/A_MP4.mp4", "hola", "2026-11-08T10:00:00"))
        self.assertIsNone(elecciones.propuestas_del_segmento(self.d, "otro"))


class TestProponer(unittest.TestCase):
    def setUp(self):
        self.proyectos = []

    def tearDown(self):
        for p in self.proyectos: p.cerrar()

    def nuevo(self, *a, **kw):
        p = Proyecto(*a, **kw)
        self.proyectos.append(p)
        return p

    def test_proponer_llena_el_tramo_exacto(self):
        for n in (3, 12, 60):                     # poco material (alarga), justo, y mucho (deja clips fuera)
            with self.subTest(clips=n):
                pr = self.nuevo([seg_clips()], clips(n), frases=[frase("GoPro/GX001.MP4", 10.0, 13.0, 0.8)])
                pr.proponer()
                me = pr.leer("musica.json")["segmentos"]["s1"]
                self.assertEqual(me["cancion"], "Clics")
                ini, fin = me["tramo"]["inicio_s"], me["tramo"]["fin_s"]
                self.assertAlmostEqual(fin - ini, 60.0, delta=2.0)
                self.assertTrue(ini <= 80.0 < fin)                       # alrededor del estribillo
                trozos = cargar(pr.d, "s1")
                self.assertEqual(validar(trozos, elecciones.tramo_del_segmento(pr.d, "s1"), pr.frases), [])
                r = pr.componer("s1")
                self.assertEqual((r["falta_s"], r["sobra_s"]), (0.0, 0.0), r["avisos"])
                self.assertAlmostEqual(sum(duraciones(r)), fin - ini, places=3)
                elegidos = [t for t in trozos if t["estado"] == "elegido"]
                self.assertEqual(len(elegidos), len(r["tomas"]))
                usos = {}
                for t in elegidos: usos[t["archivo"]] = usos.get(t["archivo"], 0) + 1
                self.assertLessEqual(max(usos.values()), 2)
                self.assertTrue(all(t["estado"] in ("elegido", "propuesto") for t in trozos))
                if n >= 12:                       # con 3 clips, sus momentos ya están todos elegidos
                    self.assertTrue(any(t["estado"] == "propuesto" and t["origen"] == "catalogo" for t in trozos))
                fechas = [next(e["fecha"] for e in pr.entradas if e["archivo"] == x["archivo"]) for x in r["tomas"]]
                self.assertEqual(fechas, sorted(fechas))
                if n == 12:
                    # energía: 1 compás en lo intenso, 2 en lo tranquilo
                    self.assertEqual({x["compases"] for x in r["tomas"] if not x["voz"]}, {1, 2})

    def test_energia_decide_la_duracion(self):
        pr = self.nuevo([seg_clips(duracion_s=40)], clips(40),
                        canciones=[cancion(alta=lambda t: 100 <= t < 120, estribillo=None)])
        pr.proponer()
        r = pr.componer("s1")
        self.assertEqual((r["falta_s"], r["sobra_s"]), (0.0, 0.0), r["avisos"])
        t = elecciones.tramo_del_segmento(pr.d, "s1")
        self.assertTrue(t["inicio_s"] < 100 and t["fin_s"] > 120, t["inicio_s"])     # el pico, dentro
        fuera = [x for x in r["tomas"]
                 if x["compases"] != (1 if 100 <= t["inicio_s"] + x["t_segmento_s"] < 120 else 2)]
        self.assertLessEqual(len(fuera), 1, fuera)                      # como mucho, el ajuste del total
        self.assertGreater(sum(1 for x in r["tomas"] if x["compases"] == 1), 5)

    def test_proponer_no_pisa_lo_elegido(self):
        pr = self.nuevo([seg_clips(), {"id": "f", "tipo": "fotos", "titulo": "Fotos", "dias": [2],
                                       "cancion": "Clics", "excluidos": []}],
                        clips(12) + [foto("IMG_1.jpg", "2026-11-11T10:00:00")])
        pr.proponer()
        trozos = cargar(pr.d, "s1")
        trozos[0]["estado"] = "descartado"
        guardar(pr.d, "s1", trozos)
        fotos = pr.leer("f.json")
        fotos["compases_por_foto"] = 3
        elecciones.guardar_fotos(pr.d, "f", fotos)
        me = pr.leer("musica.json")
        me["segmentos"]["s1"] = {"cancion": "Clics", "tramo": {"inicio_s": 20.0, "fin_s": 50.0}, "auto": False}
        elecciones.guardar_musica_estudio(pr.d, me)
        lineas = pr.proponer()
        self.assertEqual(cargar(pr.d, "s1"), trozos)
        self.assertEqual(pr.leer("f.json")["compases_por_foto"], 3)
        self.assertEqual(pr.leer("musica.json"), me)
        self.assertTrue(any("no lo toco" in x for x in lineas), lineas)
        # con --rehacer se rehace la propuesta, pero el tramo que eligió el autor se respeta
        pr.proponer(rehacer=["s1"])
        nuevos = cargar(pr.d, "s1")
        self.assertNotEqual(nuevos, trozos)
        self.assertEqual(pr.leer("musica.json")["segmentos"]["s1"]["tramo"], {"inicio_s": 20.0, "fin_s": 50.0})
        self.assertEqual(pr.leer("f.json")["compases_por_foto"], 3)
        r = pr.componer("s1")
        self.assertEqual((r["falta_s"], r["sobra_s"]), (0.0, 0.0), r["avisos"])
        with self.assertRaises(ValueError):
            pr.proponer(rehacer=["no-existe"])

    def test_rehacer_fotos_descarta_giros_y_efectos(self):
        pr = self.nuevo([{"id": "f", "tipo": "fotos", "titulo": "Fotos", "dias": [2], "cancion": "Clics",
                          "excluidos": []}], [foto("IMG_1.jpg", "2026-11-11T10:00:00")])
        pr.proponer()
        datos = pr.leer("f.json")
        datos.update(giros={"IMG_1.jpg": 90}, efectos={"IMG_1.jpg": {"zoom": "acercar", "zoom_pct": 12}})
        elecciones.guardar_fotos(pr.d, "f", datos)
        pr.proponer()                                                  # sin --rehacer no se toca
        self.assertEqual(pr.leer("f.json")["efectos"], {"IMG_1.jpg": {"zoom": "acercar", "zoom_pct": 12}})
        pr.proponer(rehacer=["f"])                                     # con --rehacer, como los giros, se pierden
        d = pr.leer("f.json")
        self.assertFalse({"giros", "efectos"} & set(d), d)

    def test_frases_entran_con_voz(self):
        fr = [frase("GoPro/GX001.MP4", 10.0, 13.0, 0.8, "¡Mira qué vista!"),
              frase("GoPro/GX002.MP4", 4.0, 7.5, 0.3, "esto no"),
              frase("GoPro/GX003.MP4", 15.0, 18.0, 0.9, "descartada"),
              frase("GoPro/GX004.MP4", 6.0, 9.0, 0.7, "de otro segmento")]
        fr[2]["estado"] = "descartada"
        fr[3]["segmento"] = "otro"
        pr = self.nuevo([seg_clips()], clips(12), frases=fr)
        pr.proponer()
        trozos = cargar(pr.d, "s1")
        voz = [t for t in trozos if t["voz"]]
        self.assertEqual(len(voz), 1)
        t = voz[0]
        self.assertEqual((t["archivo"], t["estado"], t["origen"]), ("GoPro/GX001.MP4", "elegido", "frase"))
        self.assertLessEqual(t["entrada_s"], 10.0 - LEAD_VOZ)
        self.assertGreaterEqual(t["salida_s"], 13.0 + COLA_VOZ)
        r = pr.componer("s1")
        self.assertEqual((r["falta_s"], r["sobra_s"]), (0.0, 0.0), r["avisos"])
        toma = next(x for x in r["tomas"] if x["voz"])
        self.assertEqual(toma["voz_texto"], "¡Mira qué vista!")
        self.assertLessEqual(toma["entrada_s"], 10.0 - LEAD_VOZ)
        self.assertGreaterEqual(toma["salida_s"], 13.0 + COLA_VOZ)
        self.assertEqual(vc.UMBRAL_SUGERIDO, 0.55)

    def test_frase_elegida_entra_aunque_puntue_poco(self):
        fr = [frase("GoPro/GX001.MP4", 10.0, 13.0, 0.1, "elegida a mano"),
              frase("GoPro/GX002.MP4", 10.0, 13.0, 0.95, "descartada a mano"),
              frase("GoPro/GX003.MP4", 10.0, 13.0, 0.1, "propuesta floja")]
        fr[0]["estado"] = "elegida"
        fr[1]["estado"] = "descartada"
        fr[2]["estado"] = "propuesta"
        pr = self.nuevo([seg_clips()], clips(12), frases=fr)
        pr.proponer()
        voz = [t for t in cargar(pr.d, "s1") if t["voz"]]
        self.assertEqual([t["archivo"] for t in voz], ["GoPro/GX001.MP4"])
        r = pr.componer("s1")
        self.assertEqual((r["falta_s"], r["sobra_s"]), (0.0, 0.0), r["avisos"])
        # una elegida que no cabe (clip más corto que la frase) avisa en lugar de entrar
        fr2 = [dict(frase("GoPro/GX000.MP4", 0.5, 5.5, 0.1, "larga"), estado="elegida")]
        pr2 = self.nuevo([seg_clips()], clips(12, dur=6.0), frases=fr2)
        lineas = pr2.proponer()
        self.assertFalse([t for t in cargar(pr2.d, "s1") if t["voz"]])
        self.assertTrue(any("larga" in x and "no entra" in x for x in lineas), lineas)

    def test_pocos_compases_acorta_antes_de_quitar_clips(self):
        # 3 clips de 6 s (caben 2 compases en cada uno) y un tramo de 5 compases: 2 + 2 + 1, sin falta
        pr = self.nuevo([seg_clips(duracion_s=10)], clips(3, dur=6.0),
                        canciones=[cancion(alta=lambda t: False, estribillo=None)])
        pr.proponer()
        r = pr.componer("s1")
        self.assertEqual(elecciones._compases(elecciones.tramo_del_segmento(pr.d, "s1")), 5)
        self.assertEqual((r["falta_s"], r["sobra_s"]), (0.0, 0.0), r["avisos"])
        self.assertEqual(sorted(x["compases"] for x in r["tomas"]), [1, 2, 2])
        self.assertEqual(len({x["archivo"] for x in r["tomas"]}), 3)

    def test_excluidos_no_aparecen(self):
        mat = clips(12) + [video("Movil/VID_X.mp4", "09:05", momentos=["0:05 – x"]),
                           video("Movil/ROTO.mp4", "09:06", dur=None),
                           video("Movil/AUSENTE.mp4", "09:07", ausente=True),
                           video("Movil/ILEGIBLE.mp4", "09:08", problemas_auto=["no se puede leer: x"]),
                           video("Movil/DIA2.mp4", "09:09", dia=2)]
        pr = self.nuevo([seg_clips(excluidos=["VID_X.mp4", "GoPro/GX003.MP4"])], mat)
        pr.proponer()
        archivos = {t["archivo"] for t in cargar(pr.d, "s1")}
        for fuera in ("Movil/VID_X.mp4", "GoPro/GX003.MP4", "Movil/ROTO.mp4", "Movil/AUSENTE.mp4",
                      "Movil/ILEGIBLE.mp4", "Movil/DIA2.mp4"):
            self.assertNotIn(fuera, archivos)
        self.assertIn("GoPro/GX004.MP4", archivos)
        # por `archivos` en lugar de `dias`
        pr2 = self.nuevo([seg_clips(dias=None, archivos=["GX001.MP4", "GoPro/GX002.MP4", "Movil/DIA2.mp4"],
                                    excluidos=["GoPro/GX002.MP4"])], mat)
        pr2.proponer()
        self.assertEqual({t["archivo"] for t in cargar(pr2.d, "s1")}, {"GoPro/GX001.MP4", "Movil/DIA2.mp4"})

    def test_fotos_en_orden_de_fecha(self):
        fotos = [foto("IMG_3.jpg", "2026-11-11T12:00:00"), foto("IMG_1.jpg", "2026-11-11T18:00:00"),
                 foto("IMG-20261111-WA0030.jpg", "2026-11-11T09:00:00"), foto("IMG_2.jpg", "2026-11-11T10:00:00"),
                 foto("IMG_EXC.jpg", "2026-11-11T11:00:00"), foto("IMG_OTRO.jpg", "2026-11-11T11:30:00", dia=3)]
        pr = self.nuevo([{"id": "fotos", "tipo": "fotos", "titulo": "Fotos", "dias": [2], "cancion": "Clics",
                          "excluidos": ["IMG_EXC.jpg"]}], fotos)
        pr.proponer()
        d = pr.leer("fotos.json")
        self.assertEqual(d["fotos"], ["IMG-20261111-WA0030.jpg", "IMG_2.jpg", "IMG_3.jpg", "IMG_1.jpg"])
        self.assertEqual(d["final"], "IMG_1.jpg")
        self.assertEqual(d["compases_por_foto"], 2)
        tr = pr.leer("musica.json")["segmentos"]["fotos"]["tramo"]
        self.assertAlmostEqual(tr["fin_s"] - tr["inicio_s"], 3 * 2 * 2.0 + 12.0, delta=2.0)

    def test_cli_proponer(self):
        import contextlib, io
        from montador.__main__ import main
        pr = self.nuevo([seg_clips()], clips(12))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(main(["proponer", "--proyecto", pr.d]), 0)
            self.assertIsNotNone(cargar(pr.d, "s1"))
            self.assertEqual(main(["proponer", "--proyecto", pr.d]), 0)
            self.assertEqual(main(["proponer", "--proyecto", pr.d, "--rehacer", "s1"]), 0)
            self.assertEqual(main(["proponer", "--proyecto", pr.d, "--rehacer", "nada"]), 1)
        self.assertIn("no lo toco", out.getvalue())
        self.assertIn("falta 0,0 s, sobra 0,0 s", out.getvalue())
        self.assertIn("nada", err.getvalue())


def cancion_irregular(nombre="Irregular", compases=100):
    """Rejilla irregular: compases de 1,95, 2,0 y 2,15 s (2 compases miden de 3,95 a 4,15 s), 4 pulsos cada uno."""
    pulsos, t = [0.0], 0.0
    for k in range(compases):
        largo = (1.95, 2.0, 2.15)[k % 3]
        for j in range(1, 5):
            pulsos.append(round(t + largo * j / 4, 4))
        t += largo
    c = cancion(nombre, dur=round(t, 4), estribillo=None, alta=lambda t: True)
    c.update(pulsos=pulsos, compas_s=2.0333)
    return c


class TestCorrecciones(unittest.TestCase):
    def setUp(self):
        self.proyectos = []

    def tearDown(self):
        for p in self.proyectos: p.cerrar()

    def nuevo(self, *a, **kw):
        p = Proyecto(*a, **kw)
        self.proyectos.append(p)
        return p

    def test_voz_en_clip_corto_con_rejilla_irregular_no_rompe(self):
        c = cancion_irregular()
        t = musica.tramo(c, 0.0, 60.0)
        t["segmento"] = "s1"
        self.assertAlmostEqual(elecciones._min_tramo(t, 2), 3.95, places=3)
        self.assertAlmostEqual(elecciones._max_tramo(t, 2), 4.15, places=3)
        corto = video("Movil/CORTO.mp4", "07:00", dur=4.10)
        fr = [frase("Movil/CORTO.mp4", 0.3, 3.55, 0.9, "¡Qué corto!")]
        pr = self.nuevo([seg_clips(cancion="Irregular")], [corto] + clips(12), canciones=[c], frases=fr)
        lineas = pr.proponer()
        trozos = cargar(pr.d, "s1")
        self.assertFalse([x for x in trozos if x["voz"]], trozos)
        self.assertTrue(any("¡Qué corto!" in x and "no entra" in x for x in lineas), lineas)
        r = pr.componer("s1")
        self.assertEqual((r["falta_s"], r["sobra_s"]), (0.0, 0.0), r["avisos"])

    def test_un_segmento_que_falla_no_para_los_demas(self):
        from unittest import mock
        pr = self.nuevo([seg_clips("malo"), seg_clips("bueno")], clips(12))
        original = propuesta.proponer_clips

        def falla(seg, *a, **kw):
            if seg["id"] == "malo":
                raise ValueError("fallo de prueba")
            return original(seg, *a, **kw)

        with mock.patch.object(propuesta, "proponer_clips", falla):
            lineas = pr.proponer()
        self.assertTrue(any(x.startswith("malo: AVISO") and "fallo de prueba" in x for x in lineas), lineas)
        self.assertIsNone(cargar(pr.d, "malo"))
        self.assertIsNotNone(cargar(pr.d, "bueno"))
        self.assertEqual(set(pr.leer("musica.json")["segmentos"]), {"bueno"})
        r = pr.componer("bueno")
        self.assertEqual((r["falta_s"], r["sobra_s"]), (0.0, 0.0), r["avisos"])

    def test_tramo_sin_auto_es_del_autor(self):
        pr = self.nuevo([seg_clips()], clips(12), canciones=[cancion("Clics"), cancion("Otra")])
        elegido = {"cancion": "Otra", "tramo": {"inicio_s": 20.0, "fin_s": 50.0}}       # sin «auto»
        elecciones.guardar_musica_estudio(pr.d, {"segmentos": {"s1": elegido}})
        pr.proponer()
        pr.proponer(rehacer=["s1"])
        self.assertEqual(pr.leer("musica.json")["segmentos"]["s1"], elegido)
        t = elecciones.tramo_del_segmento(pr.d, "s1")
        self.assertEqual((t["cancion"], t["inicio_s"], t["fin_s"]), ("Otra", 20.0, 50.0))
        r = pr.componer("s1")
        self.assertEqual((r["falta_s"], r["sobra_s"]), (0.0, 0.0), r["avisos"])

    def test_segundo_uso_que_no_cabe_no_se_alarga(self):
        # clips de 5 s: caben 2 compases por clip (uno de 2 o dos de 1), nunca dos de 2
        from unittest import mock
        pr = self.nuevo([seg_clips(duracion_s=30)],
                        [video(f"C{k}.mp4", f"10:0{k}", dur=5.0, momentos=["0:02 – x"]) for k in range(3)]
                        + [video("L.mp4", "10:05", dur=12.0)])
        original, fallidos = propuesta.subclip, []

        def espia(clip, duracion, uso=0, evitar=()):
            r = original(clip, duracion, uso, evitar)
            if r is None: fallidos.append((clip["archivo"], uso))
            return r

        with mock.patch.object(propuesta, "subclip", espia):
            pr.proponer()
        # el hueco que no cabe se descarta la primera vez: no se vuelve a alargar ni a intentar
        self.assertTrue(fallidos)
        self.assertEqual(len(fallidos), len(set(fallidos)), fallidos)
        trozos = [x for x in cargar(pr.d, "s1") if x["estado"] == "elegido"]
        for k in range(3):
            rs = sorted((x["entrada_s"], x["salida_s"]) for x in trozos if x["archivo"] == f"C{k}.mp4")
            self.assertTrue(all(a[1] <= b[0] for a, b in zip(rs, rs[1:])), rs)
        r = pr.componer("s1")
        # C0–C2 dan 2 compases cada uno; L (12 s), 5 en dos usos (2 + 3 compases: 4,05 + 6,05 s)
        self.assertEqual(sum(x["compases"] for x in r["tomas"]), 11)
        self.assertAlmostEqual(r["falta_s"], 8.0, places=3)
        self.assertTrue(any("falta material" in a for a in r["avisos"]), r["avisos"])


class TestElegirTramo(unittest.TestCase):
    def test_sin_estribillo_va_al_pico_de_energia(self):
        c = cancion(estribillo=None, alta=lambda t: 140 <= t < 160)
        ini, fin = propuesta.elegir_tramo(c, 30.0)
        self.assertTrue(ini <= 150 <= fin, (ini, fin))
        self.assertIn(ini, musica.compases(c))
        self.assertIn(fin, musica.compases(c))

    def test_cancion_corta_entera(self):
        c = cancion(dur=40.0)
        self.assertEqual(propuesta.elegir_tramo(c, 60.0), (0.0, 40.0))


if __name__ == "__main__":
    unittest.main()


class TestEfectosDelTrozo(unittest.TestCase):
    """Sonido ambiente, zoom y fundidos de imagen: campos opcionales del trozo (y de la foto)."""

    def errores(self, **campos):
        return validar([dict(trozo("A.MP4", 0.0, 4.0), **campos)], tramo())

    def test_sonido_solo_mudo_ambiente_o_voz(self):
        for v in ("mudo", "ambiente", "voz"):
            self.assertEqual(self.errores(sonido=v), [], v)
        for v in ("ruido", "", None, True, 1, ["voz"]):
            self.assertTrue(any("sonido" in e for e in self.errores(sonido=v)), v)

    def test_nivel_db_de_menos_30_a_0(self):
        for v in (-30, -12, -12.5, 0, 0.0):
            self.assertEqual(self.errores(nivel_db=v), [], v)
        for v in (-30.5, 1, "x", True, None, float("nan"), float("inf")):
            self.assertTrue(any("nivel_db" in e for e in self.errores(nivel_db=v)), v)

    def test_zoom_ninguno_acercar_o_alejar(self):
        for v in ("ninguno", "acercar", "alejar"):
            self.assertEqual(self.errores(zoom=v), [], v)
        for v in ("dentro", None, True, 3):
            self.assertTrue(any("zoom" in e for e in self.errores(zoom=v)), v)

    def test_zoom_pct_de_2_a_20(self):
        for v in (2, 8, 8.5, 20):
            self.assertEqual(self.errores(zoom_pct=v), [], v)
        for v in (1.9, 20.1, 0, -5, "x", True, None, float("nan")):
            self.assertTrue(any("zoom_pct" in e for e in self.errores(zoom_pct=v)), v)

    def test_fundidos_de_imagen_de_0_a_1(self):
        for k in ("fundido_img_entrada_s", "fundido_img_salida_s"):
            for v in (0, 0.2, 1, 1.0):
                self.assertEqual(self.errores(**{k: v}), [], (k, v))
            for v in (-0.1, 1.1, "x", True, None):
                self.assertTrue(any(k in e for e in self.errores(**{k: v})), (k, v))

    def test_sonido_de_voz_manda(self):
        self.assertEqual(elecciones.sonido_de({"voz": True}), "voz")
        self.assertEqual(elecciones.sonido_de({"voz": False}), "mudo")
        self.assertEqual(elecciones.sonido_de({"voz": False, "sonido": "ambiente"}), "ambiente")
        self.assertEqual(elecciones.sonido_de({"voz": True, "sonido": "ambiente"}), "voz")        # voz true manda
        for derivado in ("voz", "mudo"):
            self.assertEqual(elecciones.sonido_de({"voz": False, "sonido": derivado}), "mudo", derivado)
            self.assertEqual(elecciones.sonido_de({"voz": True, "sonido": derivado}), "voz", derivado)

    def test_normalizar_sonido(self):
        n = elecciones.normalizar_sonido
        self.assertEqual(n({"voz": True, "sonido": "ambiente", "nivel_db": -6, "zoom": "acercar"}),
                         {"voz": True, "zoom": "acercar"})
        self.assertEqual(n({"voz": False, "sonido": "ambiente", "nivel_db": -6}),
                         {"voz": False, "sonido": "ambiente", "nivel_db": -6})
        self.assertEqual(n({"voz": False, "sonido": "voz"}), {"voz": False})
        self.assertEqual(n({"voz": False, "sonido": "mudo"}), {"voz": False})
        t = {"voz": True, "sonido": "ambiente"}
        n(t)
        self.assertIn("sonido", t)                       # no toca el original

    def test_limpiar_no_guarda_basura_de_sonido(self):
        x = elecciones.limpiar([dict(trozo("A.MP4", 0.0, 4.0, voz=True), sonido="ambiente", nivel_db=-6),
                                dict(trozo("B.MP4", 0.0, 4.0), sonido="voz")])
        self.assertFalse({"sonido", "nivel_db"} & set(x[0]) | {"sonido"} & set(x[1]), x)

    def test_toma_con_voz_y_ambiente_a_mano_es_de_voz(self):
        incoherente = dict(trozo("A.MP4", 0.0, 4.0, voz=True), sonido="ambiente", nivel_db=-6, zoom="acercar")
        fr = [{"archivo": "A.MP4", "inicio_s": 1.0, "fin_s": 2.0, "texto": "hola"}]
        r = componer([incoherente], tramo(None), CAT, fr)
        t = r["tomas"][0]
        self.assertEqual((t["voz"], "voz_inicio_s" in t, "sonido" in t, "nivel_db" in t, t["zoom"]),
                         (True, True, False, False, "acercar"))

    def test_ambiente_no_hace_frase_ni_voz(self):
        t = dict(trozo("A.MP4", 0.0, 4.0), sonido="ambiente", nivel_db=-6)
        fr = [{"archivo": "A.MP4", "inicio_s": 1.0, "fin_s": 2.0, "texto": "hola"}]
        x = componer([t], tramo(None), CAT, fr)["tomas"][0]
        self.assertEqual((x["voz"], x["sonido"], x["nivel_db"]), (False, "ambiente", -6))
        self.assertFalse({"voz_inicio_s", "voz_fin_s", "voz_texto"} & set(x))

    def test_nivel_huerfano_no_entra_en_el_edl(self):
        for extra in ({"nivel_db": -6}, {"nivel_db": -6, "sonido": "mudo"}, {"nivel_db": -6, "sonido": "voz"}):
            x = componer([dict(trozo("A.MP4", 0.0, 4.0), **extra)], tramo(None), CAT, [])["tomas"][0]
            self.assertFalse({"nivel_db", "sonido"} & set(x), (extra, x))

    def test_limpiar_conserva_los_campos_nuevos(self):
        campos = dict(sonido="ambiente", nivel_db=-6, zoom="acercar", zoom_pct=12, fundido_img_entrada_s=0.5,
                      fundido_img_salida_s=0.25)
        x = elecciones.limpiar([dict(trozo("A.MP4", 0.0, 4.0), **campos)])[0]      # voz false: el ambiente se guarda
        for k, v in campos.items():
            self.assertEqual(x[k], v, k)
        sin = elecciones.limpiar([trozo("A.MP4", 0.0, 4.0)])[0]
        self.assertFalse(set(elecciones.EFECTOS) & set(sin))

    def test_guardar_y_cargar_dejan_los_campos(self):
        with tempfile.TemporaryDirectory() as d:
            campos = dict(sonido="ambiente", nivel_db=-6, zoom="alejar", zoom_pct=3, fundido_img_salida_s=1)
            guardar(d, "s1", [dict(trozo("A.MP4", 0.0, 4.0), **campos)], tramo(), [])
            x = cargar(d, "s1")[0]
            for k, v in campos.items():
                self.assertEqual(x[k], v, k)

    def test_toma_lleva_solo_los_campos_que_hay(self):
        campos = dict(sonido="ambiente", nivel_db=-6, zoom="acercar", zoom_pct=12, fundido_img_entrada_s=0.5,
                      fundido_img_salida_s=0.25)
        r = componer([dict(trozo("A.MP4", 0.0, 4.0), **campos), trozo("B.MP4", 0.0, 4.0)], tramo(None), CAT, [])
        con = next(x for x in r["tomas"] if x["archivo"] == "A.MP4")
        sin = next(x for x in r["tomas"] if x["archivo"] == "B.MP4")
        for k, v in campos.items():
            self.assertEqual(con[k], v, k)
        self.assertFalse(set(elecciones.EFECTOS) & set(sin), sin)

    def test_sin_campos_nuevos_la_toma_es_la_de_antes(self):
        r = componer([trozo("A.MP4", 0.0, 4.0, voz=True), trozo("B.MP4", 0.0, 4.0)], tramo(None), CAT, [])
        for x in r["tomas"]:
            self.assertEqual(set(x), {"archivo", "entrada_s", "salida_s", "t_segmento_s", "voz", "ancla", "compases",
                                      "trozo_entrada_s", "trozo_salida_s"}, x)

    def test_la_apertura_lleva_los_campos(self):
        t = dict(trozo("A.MP4", 0.0, 4.0, ancla="apertura"), zoom="acercar", fundido_img_entrada_s=0.5)
        r = componer([t, trozo("B.MP4", 0.0, 4.0)], tramo(None), CAT, [])
        ap = next(x for x in r["tomas"] if x["ancla"] == "apertura")
        self.assertEqual((ap["zoom"], ap["fundido_img_entrada_s"]), ("acercar", 0.5))


class TestEfectosDeFotos(unittest.TestCase):
    BASE = {"fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg", "compases_por_foto": 2}

    def errores(self, efectos):
        return elecciones.validar_fotos(dict(self.BASE, efectos=efectos))

    def test_validar_efectos(self):
        self.assertEqual(self.errores({"F1.jpg": {"zoom": "acercar", "zoom_pct": 10, "fundido_img_entrada_s": 0.5,
                                                  "fundido_img_salida_s": 1}}), [])
        self.assertEqual(self.errores({}), [])
        self.assertEqual(elecciones.validar_fotos(self.BASE), [])      # sin «efectos», como siempre
        for malo in ([], {"F1.jpg": "acercar"}, {"../x.jpg": {}}, {"F1.jpg": {"zoom": "dentro"}},
                     {"F1.jpg": {"zoom_pct": 21}}, {"F1.jpg": {"fundido_img_salida_s": 2}},
                     {"F1.jpg": {"sonido": "voz"}}, {"F1.jpg": {"giro": 90}}):
            self.assertTrue(self.errores(malo), malo)

    def test_efectos_limpios_quita_lo_que_no_dice_nada(self):
        datos = {"efectos": {"F1.jpg": {"zoom": "acercar", "zoom_pct": 8, "fundido_img_entrada_s": 0},
                             "F2.jpg": {"zoom_pct": 8}, "F3.jpg": {"zoom": "ninguno", "zoom_pct": 5,
                                                                    "fundido_img_salida_s": 0.5}}}
        self.assertEqual(elecciones.efectos_limpios(datos), {
            "F1.jpg": {"zoom": "acercar"}, "F3.jpg": {"zoom": "ninguno", "zoom_pct": 5, "fundido_img_salida_s": 0.5}})
        self.assertEqual(elecciones.efectos_limpios({}), {})

    def test_guardar_fotos_escribe_efectos_solo_si_hay(self):
        with tempfile.TemporaryDirectory() as d:
            elecciones.guardar_fotos(d, "f", self.BASE)
            self.assertNotIn("efectos", elecciones.cargar_estudio(d, "f"))
            elecciones.guardar_fotos(d, "f", dict(self.BASE, efectos={"F1.jpg": {"zoom": "alejar", "zoom_pct": 8}}))
            self.assertEqual(elecciones.cargar_estudio(d, "f")["efectos"], {"F1.jpg": {"zoom": "alejar"}})
            with self.assertRaises(ValueError):
                elecciones.guardar_fotos(d, "f", dict(self.BASE, efectos={"F1.jpg": {"zoom": "x"}}))

    def test_plan_lleva_los_efectos_de_cada_foto(self):
        cat = [{"archivo": "F1.jpg", "id": "f1", "tipo": "foto", "ruta": "/x/F1.jpg"},
               {"archivo": "F2.jpg", "id": "f2", "tipo": "foto", "ruta": "/x/F2.jpg"}]
        from montador import fotos as mod_fotos
        t = tramo(None)
        sin = mod_fotos.plan(self.BASE, t, cat)
        for f in sin["fotos"]:
            self.assertEqual(set(f), {"archivo", "ruta", "t_segmento_s", "dur_s"}, f)       # como antes de los efectos
        con = mod_fotos.plan(dict(self.BASE, giros={"F1.jpg": 90}, efectos={
            "F1.jpg": {"zoom": "acercar", "zoom_pct": 12, "fundido_img_entrada_s": 0.5}}), t, cat)
        f1, f2 = con["fotos"]
        self.assertEqual((f1["zoom"], f1["zoom_pct"], f1["fundido_img_entrada_s"], f1["giro"]),
                         ("acercar", 12, 0.5, 90))
        self.assertEqual(set(f2), {"archivo", "ruta", "t_segmento_s", "dur_s"})
