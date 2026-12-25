"""Montaje: segmentos de clips y de fotos, unión con transición, versión en baja, final y MLT (Task 6).

Con la fixture: un segmento de clips de 8 s (dos tomas de 2 compases a 120 bpm, una con voz) y uno de 2 fotos de
12 s (4 s + la final de 8 s). Nunca se escribe en el Montajes real: proyecto.MONTAJES apunta a un temporal.
"""
import array
import cmath
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fixtures  # noqa: E402
from montador import __main__ as cli  # noqa: E402
from montador import elecciones, fotos, mlt, montaje, proyecto, render, voces  # noqa: E402

TITULO = "Viaje 'Día 1'"
CANCION = "Canción de prueba"
MONTAJES_REAL = "/home/arturojc/Vídeos/Montajes"
RAPIDO = {540: ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30"],
          1080: ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30"]}


def capturar_cli(argv):
    """(código, stdout) de `montador <argv>`."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        codigo = cli.main(argv)
    return codigo, out.getvalue()


def _probe(ruta, *entradas):
    r = subprocess.run(["ffprobe", "-v", "error", *entradas, "-of", "json", ruta],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def dur_video(ruta):
    s = _probe(ruta, "-select_streams", "v:0", "-count_frames", "-show_entries", "stream=nb_read_frames")
    return int(s["streams"][0]["nb_read_frames"]) / render.FPS


def tam_video(ruta):
    s = _probe(ruta, "-select_streams", "v:0", "-show_entries", "stream=width,height")["streams"][0]
    return s["width"], s["height"]


def gris_medio(ruta, t):
    """Luminancia media (0-255) del fotograma en t, a 16×9."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", ruta, "-frames:v", "1",
                          "-vf", "scale=16:9,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    return sum(out) / len(out)


def cancion_fija(ruta):
    """La entrada de musica.json de la canción de clics (120 bpm, compás de 2 s desde 0), sin numpy."""
    dur = fixtures.DUR_CANCION
    return {"cancion": CANCION, "archivo": os.path.basename(ruta), "ruta": ruta,
            "huella": {"tam": os.path.getsize(ruta), "mtime": int(os.path.getmtime(ruta))},
            "duracion_s": dur, "bpm": 120.0, "bpm_alternativo": None,
            "pulsos": [round(k * 0.5, 4) for k in range(int(dur / 0.5) + 1)],
            "tiempos_compas": 4, "compas_s": 2.0, "fase_compas": 0, "fase_s": 0.0,
            "confianza": 0.9, "energia": [], "estribillo_s": None, "estribillo_auto": None,
            "revisar": False, "bpm_forzado": None, "ajustes": {}}


TROZOS = [
    {"archivo": "GoPro/GX010001.MP4", "entrada_s": 0.0, "salida_s": 4.1, "estado": "elegido", "ancla": None,
     "voz": True, "origen": "frase"},
    {"archivo": "GoPro/GX010003.MP4", "entrada_s": 0.5, "salida_s": 4.6, "estado": "elegido", "ancla": None,
     "voz": False, "origen": "propuesta"},
]
FOTOS = {"fotos": ["Móvil/DSC 0001.jpg", "IMG-20261111-WA0030.jpg"], "final": "IMG-20261111-WA0030.jpg",
         "compases_por_foto": 2}


def crear_proyecto(base):
    fx = fixtures.crear(os.path.join(base, "fixture"))
    viaje = os.path.join(base, TITULO)
    os.makedirs(viaje)
    d = proyecto.nuevo(TITULO, [fx["material"]], destino=viaje, carpetas_musica=[fx["musica"]])
    p = proyecto.cargar(d)
    p["segmentos"] = [
        {"id": "dia1", "tipo": "clips", "titulo": "Día 1", "dias": [1], "cancion": CANCION, "excluidos": []},
        {"id": "fotos", "tipo": "fotos", "titulo": "Fotos", "dias": [1], "cancion": CANCION, "excluidos": []},
    ]
    proyecto.guardar(d, p)
    entradas = []
    for k, (rel, _, fecha) in enumerate(fixtures.VIDEOS):
        e = {"id": f"v{k}", "archivo": rel, "ruta": fx["videos"][rel], "carpeta": fx["material"], "tipo": "video",
             "duracion_s": fixtures.DUR_CLIP, "fecha": fecha, "dia": 1, "audio": True, "problemas": []}
        if k == 0:
            e["corregir_luz"] = True
        if k == 2:
            e["realce_cara"] = {"cx": 0.5, "cy": 0.4, "rx": 0.25, "ry": 0.45, "fuerza": 0.6, "global": 0.3}
        entradas.append(e)
    for k, (rel, _, fecha) in enumerate(fixtures.FOTOS):
        entradas.append({"id": f"f{k}", "archivo": rel, "ruta": fx["fotos"][rel], "carpeta": fx["material"],
                         "tipo": "foto", "fecha": fecha, "dia": 1, "problemas": []})
    with open(os.path.join(d, "catalogo.json"), "w", encoding="utf-8") as f:
        json.dump({"entradas": entradas}, f, ensure_ascii=False)
    with open(os.path.join(d, "musica.json"), "w", encoding="utf-8") as f:
        json.dump({"canciones": [cancion_fija(fx["cancion"])]}, f, ensure_ascii=False)
    voces.guardar_frases(d, [{"archivo": "GoPro/GX010001.MP4", "inicio_s": 1.0, "fin_s": 2.5, "texto": "¡Hola!",
                              "puntuacion": 0.9, "estado": "elegida"}])
    elecciones.guardar_musica_estudio(d, {"segmentos": {
        "dia1": {"cancion": CANCION, "tramo": {"inicio_s": 0.0, "fin_s": 8.0}, "auto": False},
        "fotos": {"cancion": CANCION, "tramo": {"inicio_s": 8.0, "fin_s": 20.0}, "auto": False}}})
    elecciones.guardar(d, "dia1", TROZOS)
    elecciones.guardar_fotos(d, "fotos", FOTOS)
    return fx, d


class TestHuellaSinEfectos(unittest.TestCase):
    """La huella de un segmento sin campos de efectos es la de antes de que existieran (los valores esperados salen de
    calcularla con el código anterior): ningún montaje ya renderizado se vuelve a renderizar. Las de 1080 son las de «faster» (0.18.0)."""
    TRAMO = {"ruta": "/x/c.wav", "pulsos": [0.0, 0.5, 1.0, 1.5, 2.0]}
    TOMAS = [{"archivo": "A.MP4", "entrada_s": 1.0, "salida_s": 5.0, "t_segmento_s": 0.0, "voz": True, "ancla": None,
              "compases": 2, "trozo_entrada_s": 0.5, "trozo_salida_s": 5.5, "volumen_db": -6, "ruta": "/x/A.MP4",
              "voz_inicio_s": 1.5, "voz_fin_s": 3.0, "voz_texto": "hola"},
             {"archivo": "B.MP4", "entrada_s": 2.0, "salida_s": 6.0, "t_segmento_s": 4.0, "voz": False,
              "ancla": "final", "compases": 2, "trozo_entrada_s": 2.0, "trozo_salida_s": 6.0, "ruta": "/x/B.MP4"}]
    FOTOS = [{"archivo": "F1.jpg", "ruta": "/x/F1.jpg", "t_segmento_s": 0.0, "dur_s": 4.0},
             {"archivo": "F2.jpg", "ruta": "/x/F2.jpg", "t_segmento_s": 4.0, "dur_s": 8.0, "giro": 90}]
    ESPERADA = {("clips", 540, 0): "f000e0c285dd899451b597e43b9414ccf6e33bc0522e0d47ae09779b169ecf72",
                ("clips", 1080, 12): "7ea12802bdcdfe1ceae2d9c773c999fbfbdc37bcf35813358145bc97f33f484d",
                ("fotos", 540, 0): "e8f00db780beaa37c17a8ceed01d368afa6308532555e210ad25a24b1a8e02f1",
                ("fotos", 1080, 12): "e780a268a4ff71a0a266c5debaa1b822c29084311dbe0b7c07358861034e865c"}

    def setUp(self):
        pa = mock.patch.object(montaje, "_fuentes", lambda x: {"/x/c.wav": [1, 2]})
        pa.start()
        self.addCleanup(pa.stop)

    def x(self, tipo):
        edl = ({"segmento": "dia1", "tipo": "clips", "titulo": "t", "frames": 200, "tomas": json.loads(json.dumps(self.TOMAS)),
                "avisos": [], "apertura_s": 0.0} if tipo == "clips" else
               {"segmento": "fotos", "tipo": "fotos", "titulo": "t", "frames": 300,
                "fotos": json.loads(json.dumps(self.FOTOS)), "avisos": []})
        return {"tramo": self.TRAMO, "edl": edl}

    def test_huella_de_antes(self):
        for (tipo, alto, hueco), esperada in self.ESPERADA.items():
            self.assertEqual(montaje.huella(self.x(tipo), alto, hueco), esperada, (tipo, alto, hueco))

    def test_cada_campo_nuevo_cambia_la_huella(self):
        base = montaje.huella(self.x("clips"), 540)
        for campo, valor in (("sonido", "ambiente"), ("nivel_db", -6), ("zoom", "acercar"), ("zoom_pct", 12),
                             ("fundido_img_entrada_s", 0.5), ("fundido_img_salida_s", 0.5)):
            x = self.x("clips")
            x["edl"]["tomas"][1][campo] = valor
            self.assertNotEqual(montaje.huella(x, 540), base, campo)
        base = montaje.huella(self.x("fotos"), 540)
        for campo, valor in (("zoom", "ninguno"), ("zoom_pct", 12), ("fundido_img_entrada_s", 0.5),
                             ("fundido_img_salida_s", 0.5)):
            x = self.x("fotos")
            x["edl"]["fotos"][0][campo] = valor
            self.assertNotEqual(montaje.huella(x, 540), base, campo)


class TestEfectosImagen(unittest.TestCase):
    """Zoom y fundidos de imagen del trozo y de la foto: van dentro de la cadena de cada toma, sin cambiar sus
    fotogramas; sin campos, los filtros son los de siempre."""
    W, H = 384, 216
    BASE = ("[0:v]tpad=stop_mode=clone:stop_duration=2,fps=25,trim=end_frame=50,setpts=PTS-STARTPTS,"
            "scale=960:540:")
    CADENAS = {(1920, 1080): BASE + "flags=lanczos:out_range=tv,setsar=1,format=yuv420p[v0]",
               (1440, 1080): BASE + "force_original_aspect_ratio=increase:flags=lanczos:out_range=tv,"
                                    "crop=960:540,setsar=1,format=yuv420p[v0]",
               (1080, 1920): BASE + "force_original_aspect_ratio=decrease:flags=lanczos:out_range=tv,"
                                    "pad=960:540:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=yuv420p[v0]"}
    S = "(1-1/(1+0.008*in/25))/2"
    FOTO = ("[0:v]transpose=1,scale=960:540:force_original_aspect_ratio=decrease:flags=lanczos,"
            "pad=960:540:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=gbrp,loop=loop=49:size=1:start=0,"
            f"setpts=N/25/TB,perspective=x0='W*{S}':y0='H*{S}':x1='W-W*{S}':y1='H*{S}':x2='W*{S}':"
            f"y2='H-H*{S}':x3='W-W*{S}':y3='H-H*{S}':interpolation=cubic:sense=source:eval=frame,"
            "trim=end_frame=50,setparams=range=tv,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[v0]")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def cadena_de(self, toma, w=1920, h=1080, frames=50):
        """La cadena de la pasada intermedia de `toma`."""
        with mock.patch.object(render, "ffmpeg") as ff, mock.patch.object(render, "dimensiones", lambda r: (w, h)):
            render._toma_intermedia(0, dict(toma, ruta="a.mp4", entrada_s=0.0), frames, 960, 540, 540, "i.mp4", "t")
        args = ff.call_args[0][0]
        return args[args.index("-filter_complex") + 1]

    # --- grafo ------------------------------------------------------------------------------------------------------

    def test_sin_campos_los_filtros_son_los_de_antes(self):
        for (w, h), esperada in self.CADENAS.items():
            for toma in ({}, {"zoom": "ninguno", "zoom_pct": 12, "fundido_img_entrada_s": 0,
                              "fundido_img_salida_s": 0}):
                self.assertEqual(self.cadena_de(toma, w, h), esperada, (w, h, toma))
        for efectos in (None, {"archivo": "F.jpg", "dur_s": 2.0}):
            self.assertEqual(fotos.cadena_foto(0, 50, 960, 540, 1, giro=90, efectos=efectos), self.FOTO)

    def test_zoom_de_la_toma(self):
        base = self.CADENAS[(1920, 1080)][:-len("[v0]")]
        cad = self.cadena_de({"zoom": "acercar", "zoom_pct": 12})
        self.assertTrue(cad.startswith(base + ",perspective="), cad)
        self.assertIn("(1-1/(1+0.12*(in-1)/50))/2", cad)
        self.assertNotIn("zoompan", cad)
        self.assertNotIn("fade", cad)
        self.assertIn("(1-1/(1+0.08*(1-(in-1)/50)))/2", self.cadena_de({"zoom": "alejar"}))   # 8 % por defecto

    def test_fundidos_de_la_toma(self):
        cola = lambda toma, frames=50: self.cadena_de(toma, frames=frames).split("format=yuv420p", 1)[1]
        self.assertEqual(cola({"fundido_img_entrada_s": 0.4}), ",fade=t=in:s=0:n=10[v0]")
        self.assertEqual(cola({"fundido_img_salida_s": 0.4}), ",fade=t=out:s=39:n=10[v0]")
        self.assertEqual(cola({"fundido_img_entrada_s": 0.4, "fundido_img_salida_s": 0.8}),
                         ",fade=t=in:s=0:n=10,fade=t=out:s=29:n=20[v0]")
        # no caben (1 + 1 s en 1 s de toma): se acotan en proporción
        self.assertEqual(cola({"fundido_img_entrada_s": 1.0, "fundido_img_salida_s": 1.0}, 25),
                         ",fade=t=in:s=0:n=13,fade=t=out:s=12:n=12[v0]")
        self.assertEqual(cola({"fundido_img_entrada_s": 0.75, "fundido_img_salida_s": 0.25}, 20),
                         ",fade=t=in:s=0:n=15,fade=t=out:s=14:n=5[v0]")
        # con un solo fotograma, el de salida es también el primero
        for campos in ({"fundido_img_salida_s": 0.5}, {"fundido_img_entrada_s": 1.0, "fundido_img_salida_s": 1.0}):
            self.assertEqual(cola(campos, 1), ",fade=t=in:s=0:n=1[v0]", campos)

    def test_efectos_detras_del_realce_y_en_vertical(self):
        cad = self.cadena_de({"zoom": "acercar", "realce_cara": {"cx": 0.5, "cy": 0.4, "rx": 0.25, "ry": 0.45}})
        self.assertLess(cad.index("overlay="), cad.index("perspective="))     # la cara se amplía con la imagen
        self.assertTrue(cad.endswith("eval=frame[v0]"), cad)
        cad = self.cadena_de({"zoom": "acercar"}, 1080, 1920)
        self.assertLess(cad.index("pad=960:540"), cad.index("perspective="))  # sobre el cuadro ya encajado

    def test_foto_con_zoom_y_fundidos(self):
        cad = fotos.cadena_foto(0, 50, 960, 540, 1, giro=90,
                                efectos={"zoom": "alejar", "zoom_pct": 10, "fundido_img_entrada_s": 0.4,
                                         "fundido_img_salida_s": 0.4})
        self.assertNotIn("0.008", cad)
        self.assertIn("(1-1/(1+0.1*(1-(in-1)/50)))/2", cad)
        self.assertIn("transpose=1,scale=", cad)
        self.assertLess(cad.index("pad="), cad.index("perspective="))
        self.assertTrue(cad.endswith("trim=end_frame=50,fade=t=in:s=0:n=10,fade=t=out:s=39:n=10,"
                                     "setparams=range=tv,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[v0]"), cad)
        quieta = fotos.cadena_foto(0, 50, 960, 540, 1, efectos={"zoom": "ninguno"})
        self.assertNotIn("perspective", quieta)
        self.assertNotIn("fade", quieta)
        # sin zoom propio, los fundidos no quitan el zoom lento de siempre
        self.assertIn("1+0.008*in/25", fotos.cadena_foto(0, 50, 960, 540, 1,
                                                         efectos={"fundido_img_salida_s": 0.4}))

    # --- fotogramas -------------------------------------------------------------------------------------------------

    def grises(self, ruta):
        """Los fotogramas de `ruta` en el plano Y tal cual (negro = 16)."""
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", ruta, "-vf", "extractplanes=y", "-f", "rawvideo",
                            "-pix_fmt", "gray", "-"], capture_output=True, check=True)
        n = self.W * self.H
        return [r.stdout[k:k + n] for k in range(0, len(r.stdout), n)]

    def marco(self):
        """Vídeo de 2 s: un cuadro blanco centrado de media anchura sobre gris; su anchura mide la escala."""
        ruta = os.path.join(self.tmp, "marco.mp4")
        render.ffmpeg(["-f", "lavfi", "-i", f"color=c=0x404040:s={self.W}x{self.H}:r=25:d=2,"
                       f"drawbox=x=96:y=54:w=192:h=108:color=white:t=fill,format=yuv420p",
                       "-c:v", "libx264", "-qp", "0", ruta])
        return ruta

    def toma(self, ruta, frames, **campos):
        destino = os.path.join(self.tmp, "toma.mp4")
        render._toma_intermedia(0, dict(campos, ruta=ruta, entrada_s=0.0), frames, self.W, self.H, 540, destino, "t")
        return self.grises(destino)

    def ancho(self, cuadro):
        fila = cuadro[(self.H // 2) * self.W:(self.H // 2 + 1) * self.W]
        return sum(v > 150 for v in fila)

    def test_toma_real_zoom_y_fundidos_sin_cambiar_fotogramas(self):
        ruta = self.marco()
        sin = self.toma(ruta, 40)
        con = self.toma(ruta, 40, zoom="acercar", zoom_pct=20, fundido_img_entrada_s=0.4,
                        fundido_img_salida_s=0.4)
        self.assertEqual((len(sin), len(con)), (40, 40))
        self.assertLess(max(con[0]), 18)                               # negro de verdad, no gris
        self.assertLess(max(con[-1]), 18)                              # y el último también
        solo = self.toma(ruta, 40, zoom="acercar", zoom_pct=20)
        self.assertEqual(self.ancho(solo[0]), self.ancho(sin[0]))      # empieza en el encuadre normal
        self.assertAlmostEqual(self.ancho(solo[-1]), 192 * (1 + 0.2 * 39 / 40), delta=2)
        lejos = self.toma(ruta, 40, zoom="alejar", zoom_pct=20)
        self.assertAlmostEqual(self.ancho(lejos[0]), 192 * 1.2, delta=2)
        self.assertAlmostEqual(self.ancho(lejos[-1]), 192 * 1.005, delta=2)

    def test_fundidos_en_tomas_de_muy_pocos_fotogramas(self):
        ruta = self.marco()
        foto = os.path.join(self.tmp, "f.png")
        render.ffmpeg(["-f", "lavfi", "-i", "color=white:s=300x500", "-frames:v", "1", foto])
        destino = os.path.join(self.tmp, "foto.mp4")
        salida = {"fundido_img_salida_s": 0.4}
        ambos = {"fundido_img_entrada_s": 1.0, "fundido_img_salida_s": 1.0}
        desigual = {"fundido_img_entrada_s": 1.0, "fundido_img_salida_s": 0.01}
        for frames in (1, 2, 3, 5):
            for campos in (salida, ambos, desigual):
                render.ffmpeg(["-i", foto, "-filter_complex",
                               fotos.cadena_foto(0, frames, self.W, self.H, efectos=campos), "-map", "[v0]",
                               "-r", "25", destino])
                for cuadros in (self.toma(ruta, frames, **campos), self.grises(destino)):
                    self.assertEqual(len(cuadros), frames)
                    self.assertLess(max(cuadros[-1]), 18, (frames, campos))
                    if "fundido_img_entrada_s" in campos:
                        self.assertLess(max(cuadros[0]), 18, (frames, campos))

    def test_foto_real_con_efectos_dura_lo_mismo(self):
        foto = os.path.join(self.tmp, "f.png")
        render.ffmpeg(["-f", "lavfi", "-i", "color=white:s=300x500", "-frames:v", "1", foto])
        destino = os.path.join(self.tmp, "foto.mp4")
        for efectos in ({}, {"zoom": "alejar", "fundido_img_entrada_s": 0.2, "fundido_img_salida_s": 0.2}):
            cad = fotos.cadena_foto(0, 30, self.W, self.H, 1, giro=90, efectos=efectos)
            render.ffmpeg(["-i", foto, "-filter_complex", cad, "-map", "[v0]", "-r", "25", destino])
            cuadros = self.grises(destino)
            self.assertEqual(len(cuadros), 30)
        self.assertLess(max(cuadros[0]), 18)
        self.assertGreater(max(cuadros[15]), 225)


class TestMontaje(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="montador-montaje-")
        cls.montajes = os.path.join(cls.tmp, "Montajes")
        cls.parches = [mock.patch.object(proyecto, "MONTAJES", cls.montajes),
                       mock.patch.dict(render.CODIFICACION, RAPIDO),
                       mock.patch.object(montaje, "PREVIA", (960, 540, RAPIDO[540], 128)),
                       mock.patch.object(montaje, "MOVIL", (1280, 720, RAPIDO[540], 128))]
        for pa in cls.parches:
            pa.start()
        cls.fx, cls.d = crear_proyecto(cls.tmp)
        cls.originales = {r: os.stat(r).st_mtime_ns for r in list(cls.fx["videos"].values())
                          + list(cls.fx["fotos"].values()) + [cls.fx["cancion"]]}
        cls.r1 = montaje.montar(cls.d)
        cls.montajes_tras_baja = os.path.exists(cls.montajes)

    @classmethod
    def tearDownClass(cls):
        for pa in reversed(cls.parches):
            pa.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def tearDown(self):
        # nada en el Montajes real y los originales intactos
        self.assertFalse(os.path.exists(os.path.join(MONTAJES_REAL, TITULO)))
        for r, m in self.originales.items():
            self.assertEqual(os.stat(r).st_mtime_ns, m, r)

    def preparado(self, sid):
        return next(x for x in montaje.preparar(self.d) if x["seg"]["id"] == sid)

    # --- segmentos -------------------------------------------------------------------------------------------------

    def test_segmento_clips_duracion_y_pico(self):
        x = self.preparado("dia1")
        self.assertEqual([t["archivo"] for t in x["edl"]["tomas"]], ["GoPro/GX010001.MP4", "GoPro/GX010003.MP4"])
        self.assertTrue(x["edl"]["tomas"][0]["voz"] and "voz_inicio_s" in x["edl"]["tomas"][0])
        self.assertTrue(x["edl"]["tomas"][0]["corregir_luz"])
        self.assertIn("realce_cara", x["edl"]["tomas"][1])
        salida = os.path.join(self.tmp, "salida 'clips'", "dia1.mp4")
        render.segmento_clips(self.d, x["seg"], x["edl"]["tomas"], x["tramo"], salida, 540)
        self.assertAlmostEqual(dur_video(salida), 8.0, delta=1 / render.FPS + 1e-6)
        self.assertAlmostEqual(render.duracion(salida), 8.0, delta=0.1)
        self.assertEqual(tam_video(salida), (960, 540))
        self.assertLessEqual(render.pico_real_db(salida), -1.0)
        # el resultado de montar también
        s = self.r1["segmentos"]["dia1"]
        self.assertAlmostEqual(s["dur_s"], 8.0, delta=0.1)
        self.assertLessEqual(s["pico_db"], -1.0)
        self.assertLessEqual(self.r1["segmentos"]["fotos"]["pico_db"], -1.0)

    def test_segmento_con_apertura_sin_musica(self):
        x = self.preparado("dia1")
        t0 = x["edl"]["tomas"][0]
        ap = {"archivo": t0["archivo"], "ruta": t0["ruta"], "entrada_s": 0.0, "salida_s": 3.0, "t_segmento_s": 0.0,
              "voz": True, "ancla": "apertura", "compases": 0}
        tomas = [ap] + [dict(t, t_segmento_s=t["t_segmento_s"] + 3.0) for t in x["edl"]["tomas"]]
        salida = os.path.join(self.tmp, "apertura", "dia1.mp4")
        render.segmento_clips(self.d, x["seg"], tomas, x["tramo"], salida, 540)
        self.assertAlmostEqual(dur_video(salida), 11.0, delta=1 / render.FPS + 1e-6)   # 3 s de apertura + 8 s
        self.assertLessEqual(render.pico_real_db(salida), -1.0)

    def test_segmento_con_la_apertura_en_varios_trozos(self):
        x = self.preparado("dia1")
        dir_ = os.path.join(self.tmp, "apertura2")
        os.makedirs(dir_, exist_ok=True)
        # un vídeo que cambia de nota cada segundo (300, 500, 700… Hz) y una canción en .m4a de 2500 Hz: por la nota se sabe qué suena y cuándo
        hablado, cancion, salida = (os.path.join(dir_, n) for n in ("hablado.mp4", "cancion.m4a", "dia1.mp4"))
        render.ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=6", "-f", "lavfi", "-i", "aevalsrc=0.3*sin(2*PI*(300+200*floor(t))*t):d=6:s=48000", "-c:a", "aac", "-shortest", hablado], "prueba")
        dura = x["tramo"]["fin_s"] - x["tramo"]["inicio_s"]
        render.ffmpeg(["-f", "lavfi", "-i", f"sine=2500:r=48000:d={dura + 8}", "-c:a", "aac", cancion], "prueba")
        tramo = dict(x["tramo"], ruta=cancion, inicio_s=3.0, fin_s=3.0 + dura)
        base = {"archivo": "hablado.mp4", "ruta": hablado, "voz": True, "ancla": "apertura", "compases": 0}
        aps = [{**base, "entrada_s": 1.0, "salida_s": 2.0, "t_segmento_s": 0.0, "junta": "salida"}, {**base, "entrada_s": 4.0, "salida_s": 4.6, "t_segmento_s": 1.0, "junta": "entrada"}]
        render.segmento_clips(self.d, x["seg"], aps + [dict(t, t_segmento_s=t["t_segmento_s"] + 1.6) for t in x["edl"]["tomas"]], tramo, salida, 540)
        pcm = array.array("f", subprocess.run(["ffmpeg", "-v", "error", "-i", salida, "-ac", "1", "-ar", "8000", "-f", "f32le", "-"], capture_output=True, check=True).stdout)
        def fuerza(hz, desde, hasta):
            y = pcm[round(desde * 8000):round(hasta * 8000)]
            return abs(sum(v * cmath.exp(-2j * cmath.pi * hz * i / 8000) for i, v in enumerate(y))) / len(y)
        for desde, hasta, suena in ((0.2, 0.9, 500), (1.1, 1.4, 1100), (2.2, 2.6, 2500)):
            f = {hz: fuerza(hz, desde, hasta) for hz in (500, 1100, 2500)}
            self.assertGreater(f[suena], 0.01, (desde, f))
            if desde < 1.6:                                      # antes de la música, solo el trozo que toca
                self.assertLess(max(v for hz, v in f.items() if hz != suena), f[suena] / 20, (desde, f))
        self.assertAlmostEqual(dur_video(salida), 9.6, delta=1 / render.FPS + 1e-6)
        self.assertLessEqual(render.pico_real_db(salida), -1.0)

    def test_sin_fondo_difuminado(self):
        self.assertNotIn("boxblur", render._cadena_video(0, 1440, 1080, 10, 960, 540))         # 4:3: recorta
        self.assertIn("crop=960:540", render._cadena_video(0, 1440, 1080, 10, 960, 540))
        vertical = render._cadena_video(0, 1080, 1920, 10, 960, 540)
        self.assertNotIn("boxblur", vertical)
        self.assertIn("pad=960:540", vertical)                                                     # bandas negras

    def test_fotos_plan_cambia_en_el_compas(self):
        x = self.preparado("fotos")
        fs = x["edl"]["fotos"]
        self.assertEqual([f["archivo"] for f in fs], FOTOS["fotos"])
        self.assertEqual([(f["t_segmento_s"], f["dur_s"]) for f in fs], [(0.0, 4.0), (4.0, 8.0)])
        # la final va la última aunque en la lista esté antes; y un tramo corto se rechaza
        with open(os.path.join(self.d, "catalogo.json"), encoding="utf-8") as f:
            cat = json.load(f)
        pl = fotos.plan(dict(FOTOS, final="Móvil/DSC 0001.jpg"), x["tramo"], cat)
        self.assertEqual(pl["fotos"][-1]["archivo"], "Móvil/DSC 0001.jpg")
        corto = dict(x["tramo"], fin_s=x["tramo"]["inicio_s"] + 4.0, pulsos=x["tramo"]["pulsos"][:9])
        with self.assertRaisesRegex(ValueError, "compases"):
            fotos.plan(FOTOS, corto, [{"archivo": a, "ruta": "/x"} for a in FOTOS["fotos"]], "segmento «fotos»")
        self.assertAlmostEqual(dur_video(self.r1["segmentos"]["fotos"]["ruta"]), 12.0, delta=1 / render.FPS + 1e-6)

    def test_fotos_zoom_sin_temblor(self):
        """Un punto brillante a través del zoom lento: su centroide avanza de forma monótona y con pasos
        regulares (con zoompan, que redondea a píxeles enteros, iría a saltos y hasta hacia atrás)."""
        W, H = 384, 216
        foto = os.path.join(self.tmp, "punto.png")
        render.ffmpeg(["-f", "lavfi", "-i", "color=black:s=640x360:d=0.04,format=gray,"
                       "geq=lum='255*exp(-(pow(X-150.3,2)+pow(Y-120.7,2))/18)'", "-frames:v", "1", foto])
        n = 40
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", foto, "-filter_complex",
                            fotos.cadena_foto(0, n, W, H, ritmo=0.05).replace("format=yuv420p[v0]", "format=gray[v0]"),
                            "-map", "[v0]", "-f", "rawvideo", "-"], capture_output=True, check=True)
        datos = r.stdout
        self.assertEqual(len(datos), n * W * H)
        xs = []
        for k in range(n):
            f = datos[k * W * H:(k + 1) * W * H]
            s = sx = 0
            for i, v in enumerate(f):
                if v:
                    s += v
                    sx += v * (i % W)
            xs.append(sx / s)
        d = [b - a for a, b in zip(xs, xs[1:])]
        self.assertTrue(all(x < 0 for x in d), d)                 # se aleja del centro, siempre
        self.assertLess(max(abs(x) for x in d) / min(abs(x) for x in d), 1.5, d)   # pasos regulares
        self.assertLess(max(abs(b - a) for a, b in zip(d, d[1:])), 0.05, d)

    # --- montar ----------------------------------------------------------------------------------------------------

    def test_montar_baja_une_con_transicion(self):
        r = self.r1
        self.assertEqual(r["salida"], os.path.join(self.d, "previas", f"{TITULO} v1 (baja).mp4"))
        self.assertTrue(os.path.isfile(r["salida"]))
        esperado = sum(s["dur_s"] for s in r["segmentos"].values()) + 0.5 * (len(r["segmentos"]) - 1)
        self.assertAlmostEqual(esperado, 20.5, delta=0.1)
        self.assertAlmostEqual(dur_video(r["salida"]), esperado, delta=2 / render.FPS + 1e-6)
        self.assertAlmostEqual(r["dur_s"], esperado, delta=2 / render.FPS + 1e-6)
        self.assertEqual(tam_video(r["salida"]), (960, 540))
        negro = gris_medio(r["salida"], 8.25)                       # el hueco es negro (Y=16)
        self.assertLess(negro, 20)
        self.assertGreater(gris_medio(r["salida"], 4.0), negro + 30)
        self.assertLess(gris_medio(r["salida"], 7.98), gris_medio(r["salida"], 7.0) - 20)   # fundido a negro
        self.assertLessEqual(render.pico_real_db(r["salida"]), -1.0)
        for sid in ("dia1", "fotos"):
            self.assertTrue(os.path.isfile(os.path.join(self.d, "edl", f"{sid}.json")))
            self.assertTrue(os.path.isfile(os.path.join(self.d, "previas", "segmentos", f"{sid}_540.mp4")))
            self.assertTrue(os.path.isfile(os.path.join(self.d, "previas", f"{sid}.jpg")))
        with open(os.path.join(self.d, "edl", "dia1.json"), encoding="utf-8") as f:
            edl = json.load(f)
        self.assertEqual(edl["frames"], 200)
        self.assertFalse(self.montajes_tras_baja)                   # montar no escribe en Montajes

    def test_montar_dos_veces_no_rehace_segmentos_ni_pisa(self):
        segs = os.path.join(self.d, "previas", "segmentos")
        antes = {f: os.stat(os.path.join(segs, f)).st_mtime_ns for f in os.listdir(segs)}
        v1 = self.r1["salida"]
        m1 = os.stat(v1).st_mtime_ns
        r2 = montaje.montar(self.d)
        self.assertTrue(all(s["reutilizado"] for s in r2["segmentos"].values()))
        self.assertEqual({f: os.stat(os.path.join(segs, f)).st_mtime_ns for f in antes}, antes)
        self.assertNotEqual(r2["salida"], v1)
        self.assertRegex(os.path.basename(r2["salida"]), r" v\d+ \(baja\)\.mp4$")
        self.assertEqual(os.stat(v1).st_mtime_ns, m1)
        # si cambia una elección, solo se rehace su segmento
        try:
            elecciones.guardar(self.d, "dia1", [dict(TROZOS[0]), dict(TROZOS[1], entrada_s=0.7, salida_s=4.8)])
            r3 = montaje.montar(self.d)
            self.assertFalse(r3["segmentos"]["dia1"]["reutilizado"])
            self.assertTrue(r3["segmentos"]["fotos"]["reutilizado"])
            self.assertEqual(len({v1, r2["salida"], r3["salida"]}), 3)
        finally:
            elecciones.guardar(self.d, "dia1", TROZOS)

    def test_segmento_que_no_cuadra_se_niega(self):
        antes = self.versiones()
        try:
            elecciones.guardar(self.d, "dia1", [TROZOS[0]])        # 4 s en un tramo de 8
            with self.assertRaises(ValueError) as cm:
                montaje.montar(self.d)
            msg = str(cm.exception)
            self.assertIn("«dia1»", msg)
            self.assertIn("falta 4,0 s", msg)
            self.assertIn("estudio", msg)
            with self.assertRaises(ValueError):
                montaje.final(self.d, confirmado=True)
        finally:
            elecciones.guardar(self.d, "dia1", TROZOS)
        self.assertEqual(self.versiones(), antes)

    def test_cli_montar(self):
        self.assertEqual(cli.main(["montar", "--proyecto", self.d]), 1)          # sin --baja
        with mock.patch("sys.stdout", new_callable=lambda: __import__("io").StringIO()) as out:
            self.assertEqual(cli.main(["montar", "--baja", "--proyecto", self.d]), 0)
        texto = out.getvalue()
        self.assertIn("dia1: 8,0 s", texto)
        self.assertIn("(reutilizado)", texto)
        self.assertIn("(baja).mp4", texto)

    def test_progreso_montar_pasos(self):
        eventos = []
        montaje.montar(self.d, progreso=eventos.append)
        pasos = [e for e in eventos if "paso" in e]
        self.assertEqual([e["id"] for e in pasos if e["paso"] == "segmento"], ["dia1", "fotos"])
        self.assertEqual([(e["i"], e["n"]) for e in pasos if e["paso"] == "segmento"], [(1, 2), (2, 2)])
        self.assertEqual(sum(e["paso"] == "unir" for e in pasos), 1)
        avance = [e for e in eventos if "hecho_s" in e]
        self.assertTrue(avance)
        self.assertTrue(all(0 <= e["hecho_s"] <= e["total_s"] for e in avance))
        self.assertEqual(render.PROGRESO_CODIFICAR, None)

    def test_cli_progreso_ultima_linea_resultado(self):
        codigo, texto = capturar_cli(["montar", "--baja", "--progreso", "--proyecto", self.d])
        self.assertEqual(codigo, 0)
        lineas = [json.loads(x) for x in texto.splitlines()]
        self.assertTrue(any(l.get("paso") == "unir" for l in lineas))
        self.assertEqual(list(lineas[-1]), ["resultado"])
        self.assertIn("salida", lineas[-1]["resultado"])

    def test_cli_progreso_error_es_json(self):
        with mock.patch.object(montaje, "montar", side_effect=RuntimeError("se rompió")):
            codigo, texto = capturar_cli(["montar", "--baja", "--progreso", "--proyecto", self.d])
        self.assertEqual(codigo, 1)
        self.assertEqual(json.loads(texto.splitlines()[-1]), {"error": "se rompió"})

    def test_cli_progreso_ffmpeg_muerto_por_sigkill_marca_sin_memoria(self):
        """El ámbito de systemd mata solo a ffmpeg (returncode -9, sin nada en stderr): el error lleva sin_memoria."""
        falso = tempfile.mkdtemp(dir=self.tmp)
        with open(os.path.join(falso, "ffmpeg"), "w") as f:
            f.write("#!/bin/sh\nkill -9 $$\n")
        os.chmod(os.path.join(falso, "ffmpeg"), 0o755)
        for con_progreso in (None, lambda s: None):
            with mock.patch.dict(os.environ, {"PATH": falso + os.pathsep + os.environ["PATH"]}):
                with self.assertRaises(render.SinMemoria) as cm:
                    render.ffmpeg(["-i", "x", "-f", "null", "-"], que="segmento dia1", progreso=con_progreso)
            self.assertIn("segmento dia1: ffmpeg falló", str(cm.exception))
        with mock.patch.object(montaje, "final", side_effect=cm.exception):
            codigo, texto = capturar_cli(["final", "--confirmado", "--progreso", "--proyecto", self.d])
        self.assertEqual(codigo, 1)
        ultima = json.loads(texto.splitlines()[-1])
        self.assertEqual(ultima, {"error": str(cm.exception), "sin_memoria": True})
        # un ffmpeg que falla de otra forma no lleva la marca
        with mock.patch.object(montaje, "final", side_effect=RuntimeError("segmento dia1: ffmpeg falló (x)")):
            _, texto = capturar_cli(["final", "--confirmado", "--progreso", "--proyecto", self.d])
        self.assertNotIn("sin_memoria", json.loads(texto.splitlines()[-1]))
        # y un CalledProcessError -9 también
        err = subprocess.CalledProcessError(-9, ["ffmpeg"])
        with mock.patch.object(montaje, "final", side_effect=err):
            _, texto = capturar_cli(["final", "--confirmado", "--progreso", "--proyecto", self.d])
        self.assertTrue(json.loads(texto.splitlines()[-1])["sin_memoria"])

    def test_cli_acepta_opciones_con_igual_y_extras_vacio(self):
        args = cli.construir_parser().parse_args(
            ["final", "--confirmado", "--perfil", "4k", "--segmento=-raro", "--extras", "", "--progreso"])
        self.assertEqual((args.segmento, args.extras), ("-raro", ""))
        args = cli.construir_parser().parse_args(["final", "--confirmado", "--desde=1.5", "--hasta=-0", "--extras="])
        self.assertEqual((args.desde, args.extras), (1.5, ""))

    def test_cli_perfil_no_valido_error_en_espanol(self):
        with mock.patch.object(montaje, "final") as final:
            codigo, texto = capturar_cli(["final", "--confirmado", "--perfil", "8k", "--progreso", "--proyecto", self.d])
            self.assertEqual(codigo, 1)
            self.assertEqual(json.loads(texto.splitlines()[-1]),
                             {"error": "perfil no válido: '8k' (vale 4k, 1080 o sonido)"})
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                codigo, _ = capturar_cli(["final", "--confirmado", "--perfil", "8k", "--proyecto", self.d])
            self.assertEqual(codigo, 1)
            self.assertIn("perfil no válido", err.getvalue())
            final.assert_not_called()

    def test_cli_progreso_sin_proyecto_da_error_json(self):
        vacio = tempfile.mkdtemp(dir=self.tmp)
        codigo, texto = capturar_cli(["montar", "--baja", "--progreso", "--proyecto", vacio])
        self.assertEqual(codigo, 1)
        ultima = json.loads(texto.splitlines()[-1])
        self.assertEqual(list(ultima), ["error"])

    def test_unir_que_falla_no_deja_en_curso(self):
        previas = os.path.join(self.d, "previas")
        antes = set(os.listdir(previas))

        def falla(args, que="", progreso=None):
            open(args[-1], "wb").write(b"parcial")
            raise KeyboardInterrupt
        p = proyecto.cargar(self.d)
        xs = montaje.preparar(self.d, p)
        segs = montaje._render_segmentos(self.d, xs, 540, None,
                                         huecos=montaje.huecos_segmentos(p, [x["seg"]["id"] for x in xs]))
        salida = os.path.join(previas, "prueba (baja).mp4")
        with mock.patch.object(render, "ffmpeg", falla):
            with self.assertRaises(KeyboardInterrupt):
                montaje.unir(self.d, p, segs, salida, 540)
        self.assertEqual(set(os.listdir(previas)), antes)
        self.assertFalse([n for n in os.listdir(previas) if ".en_curso." in n])

    def test_final_a_medias_lleva_incompleta(self):
        with mock.patch.object(montaje, "final", side_effect=RuntimeError("x")) as f:
            def falla(d, confirmado=False, progreso=None, **_opciones):
                e = RuntimeError("falló la móvil")
                e.incompleta = "AVISO: a medias"
                raise e
            f.side_effect = falla
            codigo, texto = capturar_cli(["final", "--confirmado", "--progreso", "--proyecto", self.d])
        self.assertEqual(codigo, 1)
        self.assertEqual(json.loads(texto.splitlines()[-1]),
                         {"error": "falló la móvil", "incompleta": "AVISO: a medias"})

    # --- final -----------------------------------------------------------------------------------------------------

    def versiones(self):
        carpeta = os.path.join(self.montajes, TITULO)
        return sorted(os.listdir(carpeta)) if os.path.isdir(carpeta) else []

    def test_final_sin_confirmar_se_niega(self):
        antes = self.versiones()
        hechos = os.path.isfile(os.path.join(self.d, "previas", "segmentos", "dia1_1080.mp4"))
        for conf in (False, None, "sí", 1):
            with self.assertRaises(montaje.SinConfirmar):
                montaje.final(self.d, confirmado=conf)
        self.assertEqual(cli.main(["final", "--proyecto", self.d]), 1)
        self.assertEqual(self.versiones(), antes)
        self.assertEqual(os.path.isfile(os.path.join(self.d, "previas", "segmentos", "dia1_1080.mp4")), hechos)

    def test_final_no_sobrescribe(self):
        r = montaje.final(self.d, confirmado=True, validar_mlt=False)
        carpeta = os.path.join(self.montajes, TITULO)
        self.assertEqual(r["version"], 1)
        self.assertEqual(r["rutas"], proyecto.rutas_salida(TITULO, 1, self.montajes))
        for clave, tam in (("final", (1920, 1080)), ("previa", (960, 540)), ("movil", (1280, 720))):
            self.assertTrue(os.path.isfile(r["rutas"][clave]), clave)
            self.assertEqual(tam_video(r["rutas"][clave]), tam, clave)
        self.assertAlmostEqual(dur_video(r["rutas"]["final"]), 20.5, delta=2 / render.FPS + 1e-6)
        self.assertLessEqual(r["pico_db"], -1.0)
        self.assertLessEqual(render.pico_real_db(r["rutas"]["final"]), -1.0)
        ET.parse(r["rutas"]["mlt"])
        self.assertEqual(sorted(os.listdir(carpeta)), sorted(os.path.basename(x) for x in r["rutas"].values()))
        mt = {k: os.stat(v).st_mtime_ns for k, v in r["rutas"].items()}
        # otra vez: v2, y la v1 no se toca; una versión ocupada (v3.mlt) se salta
        with open(os.path.join(carpeta, f"{TITULO} v3.mlt"), "w") as f:
            f.write("ocupado")
        r2 = montaje.final(self.d, confirmado=True, validar_mlt=False)
        self.assertEqual(r2["version"], 4)
        self.assertTrue(all(s["reutilizado"] for s in r2["segmentos"].values()))
        self.assertEqual({k: os.stat(v).st_mtime_ns for k, v in r["rutas"].items()}, mt)
        with open(os.path.join(carpeta, f"{TITULO} v3.mlt")) as f:
            self.assertEqual(f.read(), "ocupado")
        self.assertFalse([n for n in os.listdir(carpeta) if "en_curso" in n or "anterior" in n])
        # si una salida de la versión ya existe, no se renderiza nada
        with mock.patch.object(proyecto, "siguiente_version", return_value=1), \
                mock.patch.object(montaje, "unir", side_effect=AssertionError("no debe unir")):
            with self.assertRaises(FileExistsError):
                montaje.final(self.d, confirmado=True, validar_mlt=False)
        # el pico alto para antes de mover el final y de hacer las demás salidas
        def union_falsa(d, p, segs, salida, alto, progreso=None, techo=()):
            tmp = render.temporal_junto(salida)
            shutil.copyfile(self.r1["salida"], tmp)
            return [], 1, tmp

        with mock.patch.object(render, "medir_sonido", return_value={"lufs": -16.0, "lra": 5.0, "pico_db": -0.3}), \
                mock.patch.object(montaje, "unir", union_falsa):
            with self.assertRaisesRegex(RuntimeError, "pico real"):
                montaje.final(self.d, confirmado=True, validar_mlt=False)
        v5 = proyecto.rutas_salida(TITULO, 5, self.montajes)
        self.assertFalse([k for k, v in v5.items() if os.path.exists(v)])
        self.assertTrue(os.path.exists(render.temporal_junto(v5["final"])))       # se queda para revisarlo

    def test_final_con_subtitulos_y_volumen(self):
        ruta = os.path.join(self.d, "proyecto.json")
        with open(ruta, encoding="utf-8") as f:
            antes = f.read()
        self.addCleanup(lambda: open(ruta, "w", encoding="utf-8").write(antes))
        sin = {x["seg"]["id"]: montaje.huella(x, 540) for x in montaje.preparar(self.d)}
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(dict(json.loads(antes), subtitulos=True), f)
        con = {x["seg"]["id"]: x for x in montaje.preparar(self.d)}
        self.assertNotEqual(montaje.huella(con["dia1"], 540), sin["dia1"])                 # el que habla se rehace; el de las fotos, no
        self.assertEqual([montaje.huella(con[k], 540) == sin[k] for k in sin if con[k]["seg"]["tipo"] == "fotos"], [True])
        rotulos = [t.get("subtitulos") for t in con["dia1"]["edl"]["tomas"]]
        self.assertTrue(rotulos[0] and not rotulos[1], rotulos)
        pasos = []
        salida_dir = tempfile.mkdtemp(dir=self.tmp, prefix="Montajes-subs ")
        r = montaje.final(self.d, confirmado=True, salida_dir=salida_dir, extras=["subtitulos"], volumen="youtube", progreso=lambda e: pasos.append(e.get("paso")))
        self.assertAlmostEqual(r["lufs"], -14, delta=0.7)
        self.assertAlmostEqual(render.medir_sonido(r["rutas"]["final"])["lufs"], r["lufs"], delta=0.05)
        self.assertLessEqual(r["pico_db"], -1.0)
        self.assertAlmostEqual(dur_video(r["rutas"]["final"]), 20.5, delta=2 / render.FPS + 1e-6)
        self.assertTrue(pasos.index("unir") < pasos.index("volumen") < pasos.index("subtitulos"))
        with open(r["rutas"]["subtitulos"], encoding="utf-8") as f:
            srt = f.read()
        self.assertTrue(r["rutas"]["subtitulos"].endswith(f"{TITULO} v1.srt"))
        self.assertIn(rotulos[0][0][2], srt)
        with self.assertRaises(ValueError):
            montaje.final(self.d, confirmado=True, salida_dir=salida_dir, volumen="a tope")

    def test_final_en_10_bits(self):
        """Todo el camino en 10 bits (tomas, fotos, tarjetas, unión sin recodificar y tramo), en HEVC; la copia de 1080 y la previa, como siempre."""
        carpeta = os.path.join(self.d, "previas", "segmentos")
        estaban = set(os.listdir(carpeta)) if os.path.isdir(carpeta) else set()
        self.addCleanup(lambda: [os.unlink(os.path.join(carpeta, x)) for x in set(os.listdir(carpeta)) - estaban])
        salida_dir = tempfile.mkdtemp(dir=self.tmp, prefix="Montajes-10 ")
        campos = lambda ruta: subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                              "stream=codec_name,codec_tag_string,profile,pix_fmt,color_space,color_range", "-of", "csv=p=0", ruta],
                                             capture_output=True, text=True).stdout.strip()
        rapido = {k: ["-c:v", "libx265", "-preset", "ultrafast", "-crf", "30", *v[-2:]] for k, v in render.CODIFICACION_10.items()}
        with mock.patch.dict(render.CODIFICACION_10, rapido), mock.patch.object(render, "mensaje") as dice:
            r = montaje.final(self.d, confirmado=True, salida_dir=salida_dir, bits=10, extras=["previa"])
            tramo = montaje.final(self.d, confirmado=True, salida_dir=salida_dir, bits=10, extras=[], alcance={"tipo": "tramo", "desde": 2, "hasta": 6})
        for x in (r, tramo):
            self.assertEqual(campos(x["rutas"]["final"]), "hevc,Main 10,hvc1,yuv420p10le,tv,bt709")
        self.assertIn("h264", campos(r["rutas"]["previa"]))
        self.assertAlmostEqual(dur_video(r["rutas"]["final"]), 20.5, delta=2 / render.FPS + 1e-6)
        self.assertFalse([c for c in dice.call_args_list if "recodificando" in c.args[0]])
        self.assertEqual((render.bits(), render.pixel()), (8, "yuv420p"))          # lo siguiente vuelve a ser como siempre
        self.assertTrue([x for x in os.listdir(carpeta) if x.endswith("_10b.mp4")])         # la caché de 8 bits no se pisa
        for malo in (9, "10", None):
            with self.assertRaises(ValueError):
                montaje.final(self.d, confirmado=True, salida_dir=salida_dir, bits=malo)

    @unittest.skipUnless(render.grafica_de_salida(2160), "aquí no hay gráfica que codifique")
    def test_final_en_4k_con_la_grafica(self):
        """Lo codificado en la gráfica se junta sin recodificar y se descodifica sin errores: un tramo que pasa de un clip a una foto, y las tarjetas, que
        llevan la misma cabecera (el montaje entero en 4K tardaría minutos)."""
        carpeta = os.path.join(self.d, "previas", "segmentos")
        estaban = set(os.listdir(carpeta)) if os.path.isdir(carpeta) else set()
        self.addCleanup(lambda: [os.unlink(os.path.join(carpeta, x)) for x in set(os.listdir(carpeta)) - estaban])
        salida_dir = tempfile.mkdtemp(dir=self.tmp, prefix="Montajes-4k ")
        fotos = sum(n for s, n, _ in montaje.frames_linea(self.d) if s != "fotos") / render.FPS
        ruta = montaje.final(self.d, confirmado=True, salida_dir=salida_dir, perfil="4k", extras=[], alcance={"tipo": "tramo", "desde": fotos - 0.52, "hasta": fotos + 0.48})["rutas"]["final"]
        self.assertEqual(tam_video(ruta), (3840, 2160))
        hueco = montaje._hueco_f(proyecto.cargar(self.d)) / render.FPS
        self.assertAlmostEqual(dur_video(ruta), 1 + hueco, delta=1e-6)
        lee = subprocess.run(["ffmpeg", "-v", "error", "-i", ruta, "-map", "0:v", "-f", "null", "-"], capture_output=True, text=True)
        self.assertEqual((lee.returncode, lee.stderr), (0, ""))
        tarjeta = os.path.join(salida_dir, "tarjeta.mp4")
        montaje._tarjeta("Hola", 25, 0, tarjeta, 2160, salida_dir, 0, "tarjeta")
        self.assertEqual(render.firma_flujos(tarjeta), render.firma_flujos(ruta))
        self.assertAlmostEqual(dur_video(tarjeta), 1, delta=1e-6)

    def test_final_en_vertical(self):
        """Todo el camino (tomas, fotos, tarjetas, unión y extras) a lo alto, sin tocar la caché de la horizontal."""
        carpeta = os.path.join(self.d, "previas", "segmentos")
        estaban = set(os.listdir(carpeta)) if os.path.isdir(carpeta) else set()
        self.addCleanup(lambda: [os.unlink(os.path.join(carpeta, x)) for x in set(os.listdir(carpeta)) - estaban])
        salida_dir = tempfile.mkdtemp(dir=self.tmp, prefix="Montajes-v ")
        rapido = {k: ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", *v[-2:]] for k, v in render.CODIFICACION.items()}
        with mock.patch.dict(render.CODIFICACION, rapido), mock.patch.object(render, "mensaje") as dice:
            r = montaje.final(self.d, confirmado=True, salida_dir=salida_dir, formato="vertical", extras=["previa", "mlt", "miniaturas"])
        self.assertTrue(r["rutas"]["final"].endswith(" v1 – vertical.mp4"), r["rutas"]["final"])
        self.assertEqual([tam_video(r["rutas"][k]) for k in ("final", "previa")], [(1080, 1920), (540, 960)])
        self.assertEqual(tam_video(r["rutas"]["miniaturas"][0]), (720, 1280))
        self.assertNotIn("mlt", r["rutas"])
        self.assertAlmostEqual(dur_video(r["rutas"]["final"]), 20.5, delta=2 / render.FPS + 1e-6)
        self.assertFalse([c for c in dice.call_args_list if "recodificando" in c.args[0]])
        self.assertEqual(render.formato(), "horizontal")
        self.assertTrue([x for x in os.listdir(carpeta) if x.endswith("_vertical.mp4")])
        with self.assertRaises(ValueError):
            montaje.final(self.d, confirmado=True, salida_dir=salida_dir, formato="redondo")

    def test_el_corte_en_vertical_no_rehace_la_horizontal(self):
        x = montaje.preparar(self.d)[0]
        antes = montaje.huella(x, 540)
        x["edl"]["tomas"][0]["encuadre"] = {"vertical": 50}
        self.assertEqual(montaje.huella(x, 540), antes)
        with render.en_formato("vertical"):
            con = montaje.huella(x, 540)
            del x["edl"]["tomas"][0]["encuadre"]
            self.assertNotEqual(montaje.huella(x, 540), con)

    def test_grafo_en_10_bits(self):
        g = "[0:v]scale=1:1,format=yuv420p[a];[b]format=yuva420p[c];[a][c]overlay=eof_action=pass,format=yuv420p,lutyuv=y=16:u=128:v=128,format=yuv420p10le[v]"
        self.assertEqual(render.grafo(g), g)
        with render.a_bits(10):
            self.assertEqual(render.grafo(g), "[0:v]scale=1:1,format=yuv420p10le[a];[b]format=yuva420p10le[c];[a][c]overlay=format=yuv420p10:eof_action=pass,"
                                              "format=yuv420p10le,format=yuv420p,lutyuv=y=16:u=128:v=128,format=yuv420p10le[v]")

    def test_final_solo_el_sonido(self):
        """Un .m4a que suena igual que la versión en baja, sin renderizar nada que ya esté hecho en ella ni dejar vídeos."""
        salida_dir = tempfile.mkdtemp(dir=self.tmp, prefix="Montajes-sonido ")
        montaje.montar(self.d)
        r = montaje.final(self.d, confirmado=True, salida_dir=salida_dir, perfil="sonido", extras=["capitulos", "miniaturas", "previa"])
        self.assertTrue(r["rutas"]["final"].endswith(f"{TITULO} v1.m4a"))
        self.assertEqual(sorted(os.listdir(os.path.dirname(r["rutas"]["final"]))), [f"{TITULO} v1 – capítulos.txt", f"{TITULO} v1.m4a"])
        self.assertTrue(all(s["reutilizado"] for s in r["segmentos"].values()), r["segmentos"])
        tipos = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", r["rutas"]["final"]], capture_output=True, text=True).stdout.split()
        self.assertEqual(tipos, ["audio"])
        self.assertAlmostEqual(render.duracion(r["rutas"]["final"]), 20.5, delta=0.1)
        self.assertAlmostEqual(render.medir_sonido(r["rutas"]["final"])["lufs"], r["lufs"], delta=0.05)
        self.assertEqual(proyecto.siguiente_version(salida_dir, TITULO), 2)
        # un tramo deja sus variantes «aparte» en el proyecto, que es de todos los tests: se quitan las que no estaban
        carpeta = os.path.join(self.d, "previas", "segmentos")
        estaban = set(os.listdir(carpeta))
        self.addCleanup(lambda: [os.unlink(os.path.join(carpeta, x)) for x in set(os.listdir(carpeta)) - estaban])
        r = montaje.final(self.d, confirmado=True, salida_dir=salida_dir, perfil="sonido", alcance={"tipo": "tramo", "desde": 2, "hasta": 6})
        self.assertAlmostEqual(render.duracion(r["rutas"]["final"]), 4, delta=0.1)
        self.assertFalse([x for x in os.listdir(os.path.dirname(r["rutas"]["final"])) if x.endswith(".mp4")])

    def test_final_que_falla_tras_mover_el_1080p_avisa_de_lo_que_falta(self):
        salida_dir = tempfile.mkdtemp(dir=self.tmp, prefix="Montajes-fallo ")

        def union_falsa(d, p, segs, salida, alto, progreso=None, techo=()):
            tmp = render.temporal_junto(salida)
            shutil.copyfile(self.r1["salida"], tmp)
            return [], 1, tmp

        original = montaje.recodificar

        def recodificar(origen, destino, *a, **k):
            if "previsualización" in destino:
                raise RuntimeError("falló ffmpeg (prueba)")
            return original(origen, destino, *a, **k)

        err = io.StringIO()
        with mock.patch.object(render, "medir_sonido", return_value={"lufs": -16.0, "lra": 5.0, "pico_db": -3.0}), \
                mock.patch.object(montaje, "unir", union_falsa), \
                mock.patch.object(montaje, "recodificar", recodificar), \
                contextlib.redirect_stderr(err):
            with self.assertRaisesRegex(RuntimeError, "prueba"):
                montaje.final(self.d, confirmado=True, salida_dir=salida_dir, validar_mlt=False)
        rutas = proyecto.rutas_salida(TITULO, 1, salida_dir)
        self.assertTrue(os.path.isfile(rutas["final"]))                       # el 1080p no se borra
        for k in ("previa", "movil", "mlt"):
            self.assertFalse(os.path.exists(rutas[k]), k)
        texto = err.getvalue()
        self.assertIn("a medias", texto)
        escritas, faltan = texto.split("Faltan:")
        self.assertIn(rutas["final"], escritas)
        for k in ("previa", "movil", "mlt"):
            self.assertIn(rutas[k], faltan)
            self.assertNotIn(rutas[k], escritas)

    # --- mlt -------------------------------------------------------------------------------------------------------

    def test_mlt_estructura(self):
        lista, hueco, total = montaje.piezas(proyecto.cargar(self.d), [
            (x, {"ruta": self.r1["salida"], "frames": x["edl"]["frames"]}) for x in montaje.preparar(self.d)])
        self.assertEqual(hueco, 12)
        segs = montaje.segmentos_mlt(lista, self.r1["salida"])
        root = ET.fromstring(mlt.xml(segs))
        v1 = root.find("playlist[@id='V1']")
        self.assertEqual([e.tag for e in v1 if e.tag != "property"], ["entry", "blank", "entry"])
        self.assertEqual(v1.find("blank").get("length"), "12")
        entradas = v1.findall("entry")
        self.assertEqual((entradas[0].get("in"), entradas[0].get("out")), ("0", "199"))
        self.assertEqual((entradas[1].get("in"), entradas[1].get("out")), ("212", "511"))
        a1 = root.find("playlist[@id='A1']")
        self.assertEqual(len(a1.findall("entry")), 2)
        self.assertEqual(a1.findall("entry")[1].get("in"), str(8 * render.FPS))
        self.assertEqual(root.find("profile").get("width"), "1920")

    @unittest.skipUnless(mlt.hay_melt(), "sin /snap/shotcut/current")
    def test_mlt_valida_con_melt(self):
        lista, _, _ = montaje.piezas(proyecto.cargar(self.d), [
            (x, {"ruta": self.r1["salida"], "frames": x["edl"]["frames"]}) for x in montaje.preparar(self.d)])
        ruta = os.path.join(self.tmp, "mlt 'prueba'", f"{TITULO}.mlt")
        segs = montaje.segmentos_mlt(lista, self.r1["salida"])
        segs[1]["dur_s"] = 1.0                       # melt recorre toda la línea de tiempo: más corta, más rápido
        mlt.escribir(self.d, segs, ruta)
        mlt.validar(ruta)
        with self.assertRaises(FileExistsError):
            mlt.escribir(self.d, [], ruta)
        roto = os.path.join(self.tmp, "roto.mlt")
        with open(roto, "w") as f:
            f.write("<mlt><nada")
        with self.assertRaises(RuntimeError):
            mlt.validar(roto)

    def test_sonoridad_y_ganancia(self):
        cancion = self.fx["cancion"]
        l = render.sonoridad_lufs(cancion, 0.0, 5.0)
        self.assertIsNotNone(l)
        g = render.ganancia_db(l, render.OBJETIVO_MUSICA_LUFS, render.GANANCIA_MUSICA_DB)
        self.assertAlmostEqual(l + g, render.OBJETIVO_MUSICA_LUFS, delta=0.05) if \
            render.GANANCIA_MUSICA_DB[0] <= render.OBJETIVO_MUSICA_LUFS - l <= render.GANANCIA_MUSICA_DB[1] else None
        self.assertEqual(render.ganancia_db(None, -16, (-6, 6)), 0.0)
        self.assertEqual(render.ganancia_db(-40.0, -16, (-6, 15)), 15.0)        # no sube más del tope
        self.assertEqual(render.ganancia_db(-2.0, -16, (-12, 12)), -12.0)
        self.assertIn("volume=-3.00dB", render.cadena_musica(0, 10.0, ganancia=-3.0))

    # --- volumen, ducking y fundidos por toma ----------------------------------------------------------------------

    def grafo(self, tomas):
        """El grafo de filtros (lista de partes) que `segmento_clips` entregaría a ffmpeg, sin codificar."""
        x = self.preparado("dia1")
        capturado = []
        with mock.patch.object(render, "audio_sobre_video", lambda cmd, partes, *a, **k: capturado.append(list(partes))), \
                mock.patch.object(render, "video_por_piezas", lambda *a, **k: (["x.mp4"], 0)):
            render.segmento_clips(self.d, x["seg"], tomas, x["tramo"], os.path.join(self.tmp, "g", "g.mp4"), 540)
        return capturado[0]

    def tomas_base(self):
        return [dict(t) for t in self.preparado("dia1")["edl"]["tomas"]]

    def test_sin_campos_render_igual(self):
        base = self.grafo(self.tomas_base())
        self.assertEqual(base, self.grafo(self.tomas_base()))
        voz = [p for p in base if "[voz0]" in p][0]
        self.assertIn("afade=t=in:st=0:d=0.05,afade=t=out:", voz)
        self.assertNotIn("volume=-6", "".join(base))
        musica = [p for p in base if p.endswith("[mus]")][0]
        # el ducking de siempre: −14 dB (0,19953) y sin ningún otro factor
        self.assertEqual(musica.count("(1-0.80047*"), 1)
        # los valores por defecto explícitos no cambian nada
        t = self.tomas_base()
        for x in t:
            x.update(volumen_db=0, duck_db=-14, fundido_entrada_s=0, fundido_salida_s=0)
        self.assertEqual(base, self.grafo(t))

    def test_volumen_minimo_es_silencio(self):
        t = self.tomas_base()
        i = next(k for k, x in enumerate(t) if x.get("voz") and "voz_inicio_s" in x)
        t[i].update(volumen_db=-30)
        voz = [p for p in self.grafo(t) if "[voz0]" in p][0]
        self.assertIn("volume=0,", voz)
        self.assertNotIn("volume=-30", voz)
        t[i].update(volumen_db=-29)
        self.assertIn("volume=-29dB", "".join(self.grafo(t)))

    # --- sonido ambiente ------------------------------------------------------------------------------------------

    GRAFO_DE_ANTES = [
        "[1:a]aresample=48000,aformat=channel_layouts=stereo,volume=4.00dB,apad,atrim=duration=8.000,"
        "afade=t=in:st=0:d=0.4,afade=t=out:st=5.000:d=3.000,"
        "volume='(1-0.80047*min(clip((t-0.800)/0.15,0,1),clip((2.600-t)/0.15,0,1)))':eval=frame[mus]",
        "[2:a]aresample=48000,aformat=channel_layouts=stereo,volume=4.00dB,afade=t=in:st=0:d=0.05,"
        "afade=t=out:st=1.450:d=0.05,adelay=950|950[voz0]",
        "[mus][voz0]amix=inputs=2:normalize=0:duration=first,atrim=duration=8.000,"
        "alimiter=limit=0.708:level=0:attack=1:release=50:latency=1[aout]"]

    def orden(self, tomas, audio=True, lufs=-20.0):
        """(cmd, partes) del paso de audio de `segmento_clips`, sin codificar; sonoridad fija y `audio` para todos."""
        x = self.preparado("dia1")
        capturado = []
        with mock.patch.object(render, "audio_sobre_video",
                               lambda cmd, partes, *a, **k: capturado.append((list(cmd), list(partes)))), \
                mock.patch.object(render, "video_por_piezas", lambda *a, **k: (["x.mp4"], 0)), \
                mock.patch.object(render, "sonoridad_lufs", lambda *a, **k: lufs), \
                mock.patch.object(render, "tiene_audio", lambda ruta: audio):
            render.segmento_clips(self.d, x["seg"], tomas, x["tramo"], os.path.join(self.tmp, "g", "g.mp4"), 540)
        return capturado[0]

    def test_sin_campos_el_grafo_de_audio_es_el_de_antes(self):
        cmd, partes = self.orden(self.tomas_base())
        self.assertEqual(partes, self.GRAFO_DE_ANTES)
        self.assertEqual(cmd.count("-i"), 3)                              # tandas, canción y la voz
        # campos de sonido explícitos que equivalen a lo de siempre no cambian nada
        t = self.tomas_base()
        t[0]["sonido"], t[1]["sonido"] = "voz", "mudo"
        self.assertEqual(self.orden(t)[1], self.GRAFO_DE_ANTES)

    def test_ambiente_mezcla_el_clip_entero_sin_ducking(self):
        t = self.tomas_base()
        t[1]["sonido"] = "ambiente"
        cmd, partes = self.orden(t)
        # el clip entero (4 s desde su entrada) como una entrada más tras la voz; la música igual que antes
        self.assertEqual(cmd[-6:], ["-ss", "0.550", "-t", "4.000", "-i", t[1]["ruta"]])
        self.assertEqual(cmd.count("-i"), 4)
        self.assertEqual(partes[0], self.GRAFO_DE_ANTES[0])
        self.assertEqual(partes[1], self.GRAFO_DE_ANTES[1])
        # −12 dB bajo la música (que queda en −16 LUFS): el clip medido en −20 LUFS baja a −28: −8 dB; fundidos de 0,2 s
        # en su sitio del segmento (4 s)
        self.assertEqual(partes[2], "[3:a]aresample=48000,aformat=channel_layouts=stereo,volume=-8.00dB,"
                                    "afade=t=in:st=0:d=0.2,afade=t=out:st=3.800:d=0.2,adelay=4000|4000[amb0]")
        self.assertTrue(partes[3].startswith("[mus][voz0][amb0]amix=inputs=3:normalize=0:duration=first,"))
        self.assertEqual(sum("duck" in p or "eval=frame" in p for p in partes), 1)        # solo el de la voz de la toma 0

    def test_ambiente_respeta_nivel_y_no_los_ajustes_de_voz(self):
        t = self.tomas_base()
        t[1].update(sonido="ambiente", nivel_db=-6.0)
        _, partes = self.orden(t)
        self.assertIn("volume=-2.00dB,afade=t=in:st=0:d=0.2,afade=t=out:st=3.800:d=0.2,adelay=4000|4000[amb0]",
                      partes[2])
        # volumen, ducking y fundidos son de la voz: en ambiente ni silencian ni cambian nada
        t[1].update(volumen_db=-30, duck_db=0, fundido_entrada_s=0.5, fundido_salida_s=1.0)
        self.assertEqual(self.orden(t)[1], partes)
        # nivel mínimo con un clip fuerte: −16 − 30 − (−10) = −36 dB, sin recortarse
        t[1]["nivel_db"] = -30.0
        self.assertIn("volume=-36.00dB", self.orden(t, lufs=-10.0)[1][2])
        # sin medida, el nivel pedido como ganancia
        self.assertIn("volume=-30.00dB", self.orden(t, lufs=None)[1][2])

    def con_proyecto(self, **campos):
        ruta = os.path.join(self.d, "proyecto.json")
        with open(ruta, encoding="utf-8") as f:
            antes = f.read()
        self.addCleanup(lambda: open(ruta, "w", encoding="utf-8").write(antes))
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(dict(json.loads(antes), **campos), f)

    def test_mezcla_del_montaje(self):
        """Cada pista a su nivel, sin tocar las demás; y el resto de la orden, igual."""
        t = self.tomas_base()
        t[1]["sonido"] = "ambiente"
        antes = self.orden(t)[1]
        sin = montaje.huella(self.preparado("dia1"), 540)
        self.con_proyecto(mezcla={"musica": -6, "voz": 3, "ambiente": -30})
        self.assertNotEqual(montaje.huella(self.preparado("dia1"), 540), sin)
        partes = self.orden(t)[1]
        self.assertEqual(partes[0], antes[0].replace("volume=4.00dB,", "volume=4.00dB,volume=-6dB,"))
        self.assertEqual(partes[1], antes[1].replace("volume=4.00dB,", "volume=4.00dB,volume=3dB,"))
        self.assertEqual(partes[2], antes[2].replace("volume=-8.00dB,", "volume=-8.00dB,volume=0,"))
        self.assertEqual(partes[3:], antes[3:])

    def test_mezcla_y_bandas_en_las_fotos(self):
        import numpy as np
        antes = render.medir_sonido(self.r1["segmentos"]["fotos"]["ruta"])["lufs"]
        self.con_proyecto(mezcla={"musica": -10}, bandas=2.39)
        x, salida = self.preparado("fotos"), os.path.join(self.tmp, "bandas", "fotos.mp4")
        fotos.segmento_fotos(self.d, x["seg"], x["edl"], x["tramo"], salida, 540)
        self.assertAlmostEqual(render.medir_sonido(salida)["lufs"], antes - 10, delta=0.6)
        def cuadro(ruta):
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", ruta, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
            return np.frombuffer(r, np.uint8).reshape(540, 960).astype(int)
        con, sin = cuadro(salida), cuadro(self.r1["segmentos"]["fotos"]["ruta"])
        alto = round((540 - 960 / 2.39) / 2)
        self.assertLess(max(con[:alto - 2].max(), con[-alto + 2:].max()), 22)
        self.assertLess(abs(con[alto + 4:-alto - 4] - sin[alto + 4:-alto - 4]).mean(), 1.5)

    def tono(self, nombre, hz, dur=3.0):
        ruta = os.path.join(self.tmp, nombre)
        render.ffmpeg(["-f", "lavfi", "-i", f"sine=frequency={hz}:sample_rate=48000:duration={dur}", ruta])
        return ruta

    def pcm(self, ruta):
        import numpy as np
        o = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", ruta, "-ac", "1", "-ar", "48000", "-f",
                            "f32le", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(o, dtype=np.float32)

    def test_ambiente_en_tomas_muy_cortas_se_mide_una_ventana(self):
        ruta = self.tono("corto.wav", 440)
        lufs = render.sonoridad_lufs(ruta, 0.0, 3.0)
        for entrada in (0.0, 1.0, 2.8):                   # al principio, en medio y pegada al final del fichero
            c = {"ruta": ruta, "entrada_s": entrada}
            cadena = render._cadena_ambiente(0, c, 0.0, 0.2, "a")
            g = float(cadena.split("volume=")[1].split("dB")[0])
            self.assertAlmostEqual(g, render.OBJETIVO_MUSICA_LUFS - 12 - lufs, delta=0.5, msg=entrada)

    def test_ambiente_agrupado_suena_cada_toma_en_su_sitio(self):
        # ffmpeg de verdad: 11 tomas (dos grupos), cada una con su tono, separadas por silencios
        import numpy as np
        n = render.TANDA_AMBIENTE + 3
        hz = [300 + 150 * k for k in range(n)]
        ambientes = [(k, {"ruta": self.tono(f"t{k}.wav", hz[k]), "entrada_s": 0.5}, 0.3 + k, 0.6) for k in range(n)]
        tmp = tempfile.mkdtemp(dir=self.tmp)
        cmd, partes, mezcla = [], [], []
        render._audio_ambiente(ambientes, 0, cmd, partes, mezcla, tmp, "prueba")
        self.assertEqual(cmd.count("-i"), 2)
        self.assertEqual(partes, ["[0:a]adelay=300|300[amb0]", "[1:a]adelay=8300|8300[amb1]"])
        salida = os.path.join(tmp, "mezcla.wav")
        partes.append("".join(mezcla) + "amix=inputs=2:normalize=0:duration=longest[aout]")
        render.ffmpeg(cmd + ["-filter_complex", ";".join(partes), "-map", "[aout]", "-c:a", "pcm_f32le", salida])
        audio = self.pcm(salida)
        for k in range(n):
            trozo = audio[int((0.3 + k + 0.2) * 48000):int((0.3 + k + 0.4) * 48000)]      # sin los fundidos
            espectro = np.abs(np.fft.rfft(trozo))
            self.assertAlmostEqual(np.argmax(espectro) * 48000 / len(trozo), hz[k], delta=10, msg=k)
            self.assertGreater(np.abs(trozo).max(), 0.01, k)
            hueco = audio[int((0.3 + k + 0.65) * 48000):int((0.3 + k + 0.95) * 48000)]
            self.assertLess(np.abs(hueco).max(initial=0.0), 0.001, k)

    def test_ambiente_no_duplica_el_sonido_de_la_apertura(self):
        t = self.tomas_base()
        ap = {"archivo": t[0]["archivo"], "ruta": t[0]["ruta"], "entrada_s": 0.0, "salida_s": 3.0,
              "t_segmento_s": 0.0, "voz": False, "sonido": "ambiente", "ancla": "apertura", "compases": 0}
        cmd, partes = self.orden([ap] + [dict(x, t_segmento_s=x["t_segmento_s"] + 3.0) for x in t])
        self.assertEqual(sum("[apert]" in p for p in partes[:-1]), 1)
        self.assertNotIn("[amb", "".join(partes))
        self.assertEqual(cmd.count("-i"), 4)                  # tandas, canción, apertura y voz

    def test_varios_trozos_de_apertura_suenan_cada_uno_en_su_sitio(self):
        t = self.tomas_base()
        base = {"archivo": t[0]["archivo"], "ruta": t[0]["ruta"], "voz": True, "ancla": "apertura", "compases": 0}
        aps = [{**base, "entrada_s": 0.0, "salida_s": 1.0, "t_segmento_s": 0.0, "junta": "salida"}, {**base, "entrada_s": 2.0, "salida_s": 2.6, "t_segmento_s": 1.0, "junta": "las dos"},
               {**base, "entrada_s": 3.0, "salida_s": 4.4, "t_segmento_s": 1.6, "junta": "entrada"}]
        cmd, partes = self.orden(aps + [dict(x, t_segmento_s=x["t_segmento_s"] + 3.0) for x in t])
        suyas = [p for p in partes if "[apert" in p and "amix" not in p and "adelay" in p or "[apert]" in p and "amix" not in p]
        self.assertEqual(len(suyas), 3)
        self.assertEqual([[x for x in ("adelay=1000|1000", "adelay=1600|1600") if x in p] for p in suyas], [[], ["adelay=1000|1000"], ["adelay=1600|1600"]])
        self.assertEqual(len({re.search(r"volume=(-?[\d.]+)dB", p)[1] for p in suyas}), 1)                 # la misma voz, la misma subida
        mezcla = next(p for p in partes if "amix" in p)
        self.assertTrue(all(x in mezcla for x in ("[apert]", "[apert1]", "[apert2]")), mezcla)
        self.assertEqual(cmd.count("-i"), 6)                  # tandas, canción, tres de apertura y voz

    def test_ambiente_sin_pista_de_audio_es_silencio(self):
        t = self.tomas_base()
        t[1]["sonido"] = "ambiente"
        cmd, partes = self.orden(t, audio=False)
        self.assertNotIn("[amb0]", "".join(partes))
        self.assertEqual(cmd.count("-i"), 3)                  # tandas, canción y la voz (sin entrada de la toma ambiente)
        self.assertEqual(partes, self.GRAFO_DE_ANTES)

    def test_ambiente_no_baja_la_musica_ni_duplica_la_voz(self):
        # una toma sin voz y con ambiente: ni ducking ni voz de frase, y entra desde el principio del segmento
        t = self.tomas_base()
        t[0].update(voz=False, sonido="ambiente")
        _, partes = self.orden(t)
        self.assertNotIn("eval=frame", partes[0])
        self.assertNotIn("[voz0]", "".join(partes))
        self.assertIn("adelay=0|0[amb0]", "".join(partes))
        # con `voz` true manda la voz (como en `elecciones.sonido_de`): sigue el ducking y no hay ambiente
        t = self.tomas_base()
        t[0]["sonido"] = "ambiente"
        self.assertEqual(self.orden(t)[1], self.GRAFO_DE_ANTES)

    def test_muchas_tomas_ambiente_se_agrupan(self):
        # con más de TANDA_AMBIENTE tomas, la orden de audio del segmento no abre una entrada por toma: cada grupo se
        # mezcla antes en un fichero y el paso final solo abre ese
        x = self.preparado("dia1")
        t0 = self.tomas_base()[1]
        n = render.TANDA_AMBIENTE * 2 + 1
        tomas = [dict(t0, sonido="ambiente", entrada_s=0.5 + k, salida_s=1.5 + k, t_segmento_s=k * 0.4,
                      voz=False, archivo=f"v{k}") for k in range(n)]
        mezclas = []

        def falso(args, que="ffmpeg", progreso=None):
            mezclas.append(list(args))
            if "-filter_complex_script" in args:
                with open(args[args.index("-filter_complex_script") + 1], encoding="utf-8") as f:
                    mezclas[-1] = args + ["GRAFO", f.read()]
            open(args[-1], "wb").close()
        capturado = []
        with mock.patch.object(render, "audio_sobre_video", lambda cmd, partes, *a, **k: capturado.append((list(cmd), list(partes)))), \
                mock.patch.object(render, "video_por_piezas", lambda *a, **k: (["x.mp4"], 0)), \
                mock.patch.object(render, "sonoridad_lufs", lambda *a, **k: -20.0), \
                mock.patch.object(render, "tiene_audio", lambda r: True), \
                mock.patch.object(render, "ffmpeg", falso):
            render.segmento_clips(self.d, x["seg"], tomas, x["tramo"], os.path.join(self.tmp, "g2", "g.mp4"), 540)
        cmd, partes = capturado[0]
        self.assertEqual(len(mezclas), 3)                     # 8 + 8 + 1
        self.assertEqual([m.count("-i") for m in mezclas], [8, 8, 1])
        self.assertEqual(cmd.count("-i"), 2 + 3)              # tandas, canción y un fichero por grupo
        # entradas: 0 tandas, 1 canción y detrás un fichero por grupo, cada uno en el inicio de su primera toma
        self.assertEqual([p for p in partes if "[amb" in p and "amix" not in p],
                         ["[2:a]adelay=0|0[amb0]", "[3:a]adelay=3200|3200[amb1]", "[4:a]adelay=6400|6400[amb2]"])
        self.assertIn("[mus][amb0][amb1][amb2]amix=inputs=4", partes[-1])

    # --- unión por fragmentos: transición horneada, copia y tandas ------------------------------------------------

    def test_segmento_lleva_la_transicion_horneada(self):
        x = self.preparado("dia1")
        salida = os.path.join(self.tmp, "horneado", "dia1.mp4")
        render.segmento_clips(self.d, x["seg"], x["edl"]["tomas"], x["tramo"], salida, 540, 12)
        self.assertAlmostEqual(dur_video(salida), 8.0 + 12 / render.FPS, delta=1 / render.FPS + 1e-6)
        self.assertGreater(gris_medio(salida, 6.0), 40)                 # se ve el vídeo
        self.assertLess(gris_medio(salida, 8.3), 20)                    # y tras el segmento hay negro
        self.assertLess(gris_medio(salida, 7.98), gris_medio(salida, 7.0) - 20)       # fundido a negro
        mudo = subprocess.run(["ffmpeg", "-hide_banner", "-ss", "8.05", "-i", salida, "-vn", "-af", "volumedetect",
                               "-f", "null", "-"], capture_output=True, text=True).stderr
        self.assertRegex(mudo, r"max_volume: -(9\d|inf)", mudo)            # el hueco es silencio
        self.assertEqual(render._cola_audio(["b[aout]"], 200, 0), ["b[aout]"])
        self.assertIn("apad=pad_dur=0.480,atrim=duration=8.480", render._cola_audio(["b[aout]"], 200, 12)[1])

    def test_remate(self):
        negro = "tpad=stop_mode=add:stop_duration=0.480:color=black"
        self.assertEqual(render.remate(200, 0, 0), [])                         # sin hueco no se toca nada
        self.assertEqual(render.remate(200, 0, 12), ["fade=t=out:st=7.520:d=0.480", negro])
        self.assertEqual(render.remate(200, 12, 12), [])                       # todavía no le toca
        # la última dura menos que el fundido: empieza en la anterior y sigue por donde iba
        self.assertEqual(render.remate(200, 5, 12), ["fade=t=out:st=7.720:d=0.480"])
        self.assertEqual(render.remate(5, 0, 12), ["setpts=PTS+0.280/TB", "fade=t=out:st=0:d=0.480", "setpts=PTS-0.280/TB", negro])

    def test_ultimo_segmento_sin_transicion(self):
        p = proyecto.cargar(self.d)
        self.assertEqual(montaje.huecos_segmentos(p, ["dia1", "fotos"]), [(12, False), (0, False)])
        self.assertEqual(self.r1["segmentos"]["fotos"]["dur_s"], self.r1["segmentos"]["fotos"]["dur_s"])
        self.assertAlmostEqual(render.duracion(self.r1["segmentos"]["fotos"]["ruta"]), 12.0, delta=0.1)
        self.assertAlmostEqual(render.duracion(self.r1["segmentos"]["dia1"]["ruta"]), 8.5, delta=0.1)
        # con rótulo final el último segmento ya no es el último; con corte no hay hueco; una variante va aparte
        self.assertEqual(montaje.huecos_segmentos(dict(p, rotulo_final="Fin"), ["dia1", "fotos"]),
                         [(12, False), (12, False)])
        self.assertEqual(montaje.huecos_segmentos(dict(p, transicion={"tipo": "corte"}), ["dia1", "fotos"]),
                         [(0, False), (0, False)])
        self.assertEqual(montaje.huecos_segmentos(dict(p, titulo_inicial="", rotulo_final=""), ["dia1"], p),
                         [(0, True)])

    def test_huella_cambia_con_la_transicion(self):
        x = self.preparado("dia1")
        h0 = montaje.huella(x, 540)
        self.assertEqual(h0, montaje.huella(x, 540, 0))
        self.assertNotEqual(h0, montaje.huella(x, 540, 12))
        self.assertNotEqual(montaje.huella(x, 540, 12), montaje.huella(x, 540, 6))
        self.assertNotEqual(montaje.huella(x, 1080), montaje.huella(x, 540))
        # y la caché lo respeta: cambiar el hueco rehace el segmento (y una variante aparte no pisa la del montaje)
        ruta = self.r1["segmentos"]["dia1"]["ruta"]
        m = os.stat(ruta).st_mtime_ns
        r = montaje.render_segmento(self.d, x, 540, hueco_f=12)
        self.assertTrue(r["reutilizado"])
        v = montaje.render_segmento(self.d, x, 540, hueco_f=0, aparte=True)
        self.assertFalse(v["reutilizado"])
        self.assertTrue(v["ruta"].endswith("dia1_540_aparte.mp4"))
        self.assertAlmostEqual(render.duracion(v["ruta"]), 8.0, delta=0.1)
        self.assertEqual(os.stat(ruta).st_mtime_ns, m)

    def test_linea_de_tiempo_igual_que_antes(self):
        """La transición horneada no cambia la Línea: mismo en_f y los mismos frames totales que con la unión de hoy."""
        p = proyecto.cargar(self.d)
        xs = montaje.preparar(self.d, p)
        segs = [(x, {"ruta": f"{x['seg']['id']}.mp4", "frames": x["edl"]["frames"]}) for x in xs]
        for pr in (dict(p, titulo_inicial="Hola", rotulo_final="Fin"), p):
            lista, hueco, total = montaje.piezas(pr, segs)
            en_f, pos = [], 0
            for k, pz in enumerate(lista):                  # la fórmula de siempre
                en_f.append(pos)
                pos += pz["frames"] + (hueco if k < len(lista) - 1 else 0)
            self.assertEqual([pz["en_f"] for pz in lista], en_f)
            self.assertEqual(total, pos)
        lista, _, total = montaje.piezas(p, segs)
        self.assertEqual([pz["en_f"] for pz in lista], [0, 212])
        self.assertEqual(total, 200 + 12 + 300)
        self.assertAlmostEqual(dur_video(self.r1["salida"]), total / render.FPS, delta=1 / render.FPS + 1e-6)
        self.assertEqual(self.r1["dur_s"], total / render.FPS)
        self.assertEqual([f for _, f, _ in montaje.frames_linea(self.d, p)], [200, 300])

    def test_unir_real_copia_sin_recodificar(self):
        """La unión de los fragmentos reales: sin aviso, con el vídeo copiado (mismos paquetes que en los segmentos)."""
        eventos = io.StringIO()
        p = proyecto.cargar(self.d)
        xs = montaje.preparar(self.d, p)
        segs = montaje._render_segmentos(self.d, xs, 540, None,
                                         huecos=montaje.huecos_segmentos(p, [x["seg"]["id"] for x in xs]))
        self.assertTrue(render.parametros_iguales([i["ruta"] for _, i in segs]))
        with contextlib.redirect_stderr(eventos):
            _, total_f, tmp = montaje.unir(self.d, p, segs, os.path.join(self.tmp, "copia.mp4"), 540)
        self.assertEqual(eventos.getvalue(), "")
        try:
            self.assertEqual(total_f, 512)
            self.assertAlmostEqual(dur_video(tmp), 512 / render.FPS, delta=1 / render.FPS + 1e-6)
            self.assertAlmostEqual(render.duracion(tmp), 512 / render.FPS, delta=0.06)

            def tam_paquetes(ruta):
                s = _probe(ruta, "-select_streams", "v:0", "-show_entries", "packet=size")["packets"]
                return [int(q["size"]) for q in s]
            antes, despues = tam_paquetes(tmp), sum((tam_paquetes(i["ruta"]) for _, i in segs), [])
            self.assertEqual(len(antes), len(despues))
            # los mismos paquetes: solo cambian unos bytes los fotogramas clave (el SPS y el PPS en línea: el muxer
            # los guarda en la cabecera y los repite en cada clave)
            difieren = [(a, b) for a, b in zip(antes, despues) if a != b]
            self.assertTrue(all(0 < abs(b - a) < 100 for a, b in difieren), difieren)
        finally:
            os.unlink(tmp)

    def test_unir_con_tarjetas_tambien_copia(self):
        """Las tarjetas son un fragmento más con los mismos parámetros: con ellas la unión sigue sin recodificar."""
        p = dict(proyecto.cargar(self.d), titulo_inicial="Día 1: l'été", rotulo_final="Fin")
        xs = montaje.preparar(self.d, p)
        segs = montaje._render_segmentos(self.d, xs, 540, None, huecos=montaje.huecos_segmentos(
            p, [x["seg"]["id"] for x in xs], proyecto.cargar(self.d)))
        self.assertEqual([i["hueco_f"] for _, i in segs], [12, 12])
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(render, "ffmpeg", wraps=render.ffmpeg) as ff:
            lista, total_f, tmp = montaje.unir(self.d, p, segs, os.path.join(self.tmp, "tarjetas.mp4"), 540)
        try:
            self.assertEqual(err.getvalue(), "")
            self.assertEqual(total_f, 75 + 12 + 200 + 12 + 300 + 12 + 75)
            self.assertAlmostEqual(dur_video(tmp), total_f / render.FPS, delta=1 / render.FPS + 1e-6)
            d = {x["codec_type"]: float(x["duration"]) for x in _probe(
                tmp, "-show_entries", "stream=codec_type,duration")["streams"]}
            self.assertAlmostEqual(d["audio"], d["video"], delta=0.002)        # sin desfase tras 4 uniones
            self.assertAlmostEqual(d["audio"], total_f / render.FPS, delta=0.002)
            ultima = ff.call_args_list[-1].args[0]
            self.assertEqual(ultima[ultima.index("-c:v") + 1], "copy")
            self.assertGreater(gris_medio(tmp, 1.5), gris_medio(tmp, 0.0))          # se ve el texto
        finally:
            os.unlink(tmp)

    def test_campos_de_la_firma(self):
        for campo in ("color_range", "field_order", "channel_layout", "sample_fmt"):
            self.assertIn(campo, render._CAMPOS_FIRMA)

    def test_audio_exacto_con_muchas_uniones(self):
        tj = os.path.join(self.tmp, "tj.mp4")
        os.makedirs(os.path.join(self.d, ".cache"), exist_ok=True)
        montaje._tarjeta("X", 75, 12, tj, 540, self.tmp, 0, "t")
        sal = os.path.join(self.tmp, "veinte.mp4")
        montaje._unir_copia([tj] * 20, sal, 87 * 20, None, "aac", os.path.join(self.d, ".cache"))
        d = {x["codec_type"]: float(x["duration"]) for x in _probe(
            sal, "-show_entries", "stream=codec_type,duration")["streams"]}
        self.assertAlmostEqual(d["video"], 69.6, delta=0.001)
        self.assertAlmostEqual(d["audio"], d["video"], delta=0.002)

    def test_lista_de_concat_en_cache_y_se_borra(self):
        vistos = []

        def ffmpeg(args, *a, **k):
            vistos.append(args[args.index("-i") + 1])
            self.assertTrue(os.path.isfile(vistos[0]))
        cache = os.path.join(self.tmp, "cache_lista")
        os.makedirs(cache)
        with mock.patch.object(render, "ffmpeg", ffmpeg):
            montaje._unir_copia(["a.mp4"], os.path.join(self.tmp, "Montajes", "x.en_curso.mp4"), 10, None, "aac", cache)
        self.assertEqual(os.path.dirname(vistos[0]), cache)
        self.assertEqual(os.listdir(cache), [])
        with mock.patch.object(render, "ffmpeg", side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                montaje._unir_copia(["a.mp4"], os.path.join(self.tmp, "x.mp4"), 10, None, "aac", cache)
        self.assertEqual(os.listdir(cache), [])

    def test_script_del_grafo_en_el_directorio_pedido(self):
        ruta = render._escribir_grafo(["a[vout]"], self.tmp)
        try:
            self.assertEqual(os.path.dirname(ruta), self.tmp)
        finally:
            os.unlink(ruta)

    def test_linea_con_musica_json_roto_no_cae(self):
        ruta = os.path.join(self.d, "musica.json")
        with open(ruta, encoding="utf-8") as f:
            ok = f.read()
        try:
            with open(ruta, "w", encoding="utf-8") as f:
                f.write("{roto")
            lin = montaje.frames_linea(self.d)
            self.assertEqual([(l[0], l[1]) for l in lin], [("dia1", None), ("fotos", None)])
            self.assertTrue(all(l[2] for l in lin))
        finally:
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(ok)

    def test_parametros_iguales(self):
        rutas = [self.r1["segmentos"][s]["ruta"] for s in ("dia1", "fotos")]
        self.assertTrue(render.parametros_iguales(rutas))
        otro = os.path.join(self.tmp, "otro.mp4")
        render.ffmpeg(["-i", rutas[0], "-vf", "scale=480:270", "-c:v", "libx264", "-preset", "ultrafast", "-c:a",
                       "copy", otro])
        self.assertFalse(render.parametros_iguales([rutas[0], otro]))
        self.assertFalse(render.parametros_iguales([rutas[0], os.path.join(self.tmp, "no existe.mp4")]))
        self.assertFalse(render.parametros_iguales([]))

    def espiar(self):
        """(contexto, llamadas): las órdenes que se le dan a ffmpeg."""
        llamadas, real = [], render.ffmpeg

        def espia(args, que="ffmpeg", progreso=None):
            llamadas.append(list(args))
            return real(args, que, progreso)
        return mock.patch.object(render, "ffmpeg", espia), llamadas

    def test_una_pieza_por_toma_y_solo_se_rehace_la_que_cambia(self):
        x = self.preparado("dia1")
        d, tomas = os.path.join(self.tmp, "proyecto piezas"), [dict(t) for t in x["edl"]["tomas"]]
        salida = os.path.join(d, "previas", "segmentos", "dia1.mp4")
        n = len(tomas)
        self.assertGreater(n, 1)

        def renderiza(ts, **k):
            ctx, llamadas = self.espiar()
            with ctx:
                hechas = render.segmento_clips(d, x["seg"], ts, x["tramo"], salida, 540, 12, **k)
            self.assertAlmostEqual(dur_video(salida), 8.0 + 12 / render.FPS, delta=1 / render.FPS + 1e-6)
            # el último paso solo codifica el audio: el vídeo se copia
            self.assertEqual(llamadas[-1][llamadas[-1].index("-c:v") + 1], "copy")
            return hechas, [a for a in llamadas if "-an" in a]
        hechas, video = renderiza(tomas)
        self.assertEqual((hechas, len(video)), (0, n))
        self.assertEqual({a.count("-i") for a in video}, {1})             # cada orden abre un solo original
        self.assertEqual({a.count("-c:v") for a in video}, {1})           # y lo codifica una sola vez
        self.assertEqual(renderiza(tomas), (n, []))                       # sin cambios, ninguna
        tomas[0]["comentario"], tomas[0]["volumen_db"] = "nota", -6      # lo que no se ve tampoco
        self.assertEqual(renderiza(tomas), (n, []))
        tomas[0]["color"] = {"exposicion": 0.3}
        tomas[0]["titulo"] = {"texto": "Hola"}
        hechas, video = renderiza(tomas)
        self.assertEqual((hechas, len(video)), (n - 1, 1))
        self.assertEqual({os.path.splitext(f)[1] for f in os.listdir(render.carpeta_piezas(d))}, {".mp4"})     # ni el texto ni nada a medias
        # si a una le falta memoria, se repite en dos pasos y sale lo mismo
        tomas[0]["color"], real = {"exposicion": 0.4}, render.Pieza.escribir
        intentos = []

        def escribir(pieza, *a):
            intentos.append(a)
            if len(intentos) == 1:
                raise render.SinMemoria("sin memoria")
            real(pieza, *a)
        with mock.patch.object(render.Pieza, "escribir", escribir):
            hechas, video = renderiza(tomas)
        self.assertEqual((hechas, len(video), len(intentos)), (n - 1, 2, 2))
        self.assertEqual(renderiza(tomas), (n, []))
        # si se corta a medias, sigue donde iba
        shutil.rmtree(render.carpeta_piezas(d))
        real, vistas = render._toma_intermedia, []

        def cortada(i, *a, **k):
            if i == 1:
                raise KeyboardInterrupt
            vistas.append(i)
            return real(i, *a, **k)
        with mock.patch.object(render, "_toma_intermedia", cortada), self.assertRaises(KeyboardInterrupt):
            render.segmento_clips(d, x["seg"], tomas, x["tramo"], salida, 540, 12)
        self.assertEqual(renderiza(tomas)[0], 1)
        self.assertFalse([f for f in os.listdir(render.carpeta_piezas(d)) if "en_curso" in f])

    def test_una_ventana_solo_renderiza_lo_suyo(self):
        x = self.preparado("dia1")
        d, tomas = os.path.join(self.tmp, "proyecto ventana"), x["edl"]["tomas"]
        salida, corte = os.path.join(d, "previas", "segmentos", "dia1.mp4"), round(tomas[1]["t_segmento_s"] * render.FPS)
        ctx, llamadas = self.espiar()
        with ctx:
            render.segmento_clips(d, x["seg"], tomas, x["tramo"], salida, 540, 12, ventana=(0, corte))
        self.assertEqual(len([a for a in llamadas if "-an" in a and "lavfi" not in a]), 1)
        self.assertAlmostEqual(dur_video(salida), 8.0 + 12 / render.FPS, delta=1 / render.FPS + 1e-6)
        self.assertGreater(gris_medio(salida, 0.5), 40)
        self.assertLess(gris_medio(salida, corte / render.FPS + 0.5), 18)

    def test_fotograma(self):
        """La imagen de un instante sale de la pieza en la que cae, que queda hecha, y se guarda sin pisar nada."""
        d, salida = self.d, os.path.join(self.tmp, "fotogramas")
        shutil.rmtree(render.carpeta_piezas(d), True)
        llamadas, de_verdad = [], render._toma_intermedia
        with mock.patch.object(render, "_toma_intermedia", lambda i, *a, **k: (llamadas.append(i), de_verdad(i, *a, **k))[1]), \
                mock.patch.object(montaje, "render_segmento", lambda *a, **k: None):             # el segmento entero no está hecho
            r = montaje.fotograma(d, 5.04, 540, salida)
        self.assertEqual(os.path.basename(os.path.dirname(r)), "Fotogramas")
        self.assertRegex(os.path.basename(r), r" 0m05s01\.jpg$")
        self.assertEqual((len(llamadas), render.dimensiones(r)), (1, (960, 540)))
        self.assertRegex(montaje.fotograma(d, 5.04, 540, salida), r"0m05s01 \(2\)\.jpg$")
        self.assertTrue(os.path.isfile(montaje.fotograma(d, 9.0, 540, salida)))                 # una foto
        with self.assertRaisesRegex(ValueError, "no está en la línea"):
            montaje.fotograma(d, 1000, 540, salida)

    def test_las_piezas_viejas_se_borran_al_pasar_del_tope(self):
        d = os.path.join(self.tmp, "proyecto tope")
        os.makedirs(render.carpeta_piezas(d))
        rutas = [os.path.join(render.carpeta_piezas(d), n) for n in ("a.mp4", "b.mp4", "c.mp4", "otra.12.en_curso.mp4")]
        for k, r in enumerate(rutas):
            with open(r, "wb") as f:
                f.write(b"x" * 100)
            os.utime(r, (1000 - k, 1000 - k))
        render.limpiar_piezas(d, 250)
        self.assertEqual([os.path.exists(r) for r in rutas], [True, True, False, True])
        render.limpiar_piezas(d, 0)
        self.assertEqual([os.path.exists(r) for r in rutas], [False, False, False, True])
        render.limpiar_piezas(os.path.join(self.tmp, "no existe"))

    def test_la_grafica_solo_si_da_lo_mismo(self):
        v = {"streams": [{"codec_name": "hevc", "profile": "Main", "pix_fmt": "yuvj420p", "width": 5120, "height": 3840}]}
        sumas = {"bien": "MD5=1", "mal": "MD5=2", "no": ""}

        def corre(cmd, **k):
            if cmd[0] == "ffprobe":
                return mock.Mock(stdout=json.dumps(v))
            return mock.Mock(stdout=sumas[cmd[cmd.index("-hwaccel_device") + 1].split("/")[-1]] if "-hwaccel" in cmd else "MD5=1")
        with mock.patch.object(render.subprocess, "run", corre), mock.patch.dict(os.environ):
            os.environ.pop("MONTADOR_SIN_GRAFICA", None)
            for hay, espera in ((["/d/no", "/d/bien"], ["-hwaccel", "vaapi", "-hwaccel_device", "/d/bien"]), (["/d/mal"], []), ([], [])):
                render._GRAFICA.clear()
                with mock.patch.object(render.glob, "glob", lambda _: hay):
                    self.assertEqual(render.en_grafica("x.mp4"), espera, hay)
            with mock.patch.object(render.glob, "glob", lambda _: ["/d/bien"]):       # otro vídeo de la misma clase: no se vuelve a comprobar
                self.assertEqual(render.en_grafica("y.mp4"), [])
            render._GRAFICA.clear()
            v["streams"][0].update(width=1920, height=1080)                 # pequeño: no merece la pena
            with mock.patch.object(render.glob, "glob", lambda _: ["/d/bien"]):
                self.assertEqual(render.en_grafica("x.mp4"), [])
        render._GRAFICA.clear()

    def test_con_bateria(self):
        """Solo si se está gastando la del propio ordenador: la del ratón no cuenta."""
        for k, (fuentes, espera) in enumerate((([("Battery", "", "Discharging")], True), ([("Battery", "", "Charging")], False), ([("Mains", "", "")], False),
                                               ([("Battery", "Device", "Discharging"), ("Battery", "", "Full")], False), ([], False))):
            raiz = os.path.join(self.tmp, f"corriente{k}")
            for n, (tipo, alcance, estado) in enumerate(fuentes):
                os.makedirs(os.path.join(raiz, str(n)))
                for f, x in (("type", tipo), ("scope", alcance), ("status", estado)):
                    if x:
                        with open(os.path.join(raiz, str(n), f), "w", encoding="ascii") as sale:
                            sale.write(x + "\n")
            with mock.patch.object(render, "CORRIENTE", raiz):
                self.assertEqual(render.con_bateria(), espera, fuentes)

    def test_huella_ignora_comentario_pero_no_volumen(self):
        x = self.preparado("dia1")
        h0 = montaje.huella(x, 540)
        x["edl"]["tomas"][0]["comentario"] = "nota"
        self.assertEqual(h0, montaje.huella(x, 540))
        x["edl"]["tomas"][0]["volumen_db"] = -6
        self.assertNotEqual(h0, montaje.huella(x, 540))

    def test_efectos_llegan_al_edl_y_a_la_huella(self):
        """Los campos de efectos del trozo y de la foto salen en el EDL del segmento y cambian su huella; sin ellos,
        el EDL es el de siempre."""
        d2 = os.path.join(self.tmp, "copia efectos")
        shutil.copytree(self.d, d2, ignore=shutil.ignore_patterns("previas", ".cache"))
        antes_c, antes_f = (next(x for x in montaje.preparar(d2) if x["seg"]["id"] == s) for s in ("dia1", "fotos"))
        for t in antes_c["edl"]["tomas"]:
            self.assertFalse(set(elecciones.EFECTOS) & set(t), t)
        for f in antes_f["edl"]["fotos"]:
            self.assertFalse(set(elecciones.IMAGEN) & set(f), f)
        trozos = elecciones.cargar(d2, "dia1")
        trozos[0].update(sonido="ambiente", nivel_db=-6, zoom="acercar", zoom_pct=12, fundido_img_entrada_s=0.5)
        trozos[0]["voz"] = False
        trozos[1].update(fundido_img_salida_s=1.0)
        elecciones.guardar(d2, "dia1", trozos)
        fotos_ = elecciones.cargar_estudio(d2, "fotos")
        fotos_["efectos"] = {fotos_["fotos"][0]: {"zoom": "alejar", "zoom_pct": 5, "fundido_img_salida_s": 0.5}}
        elecciones.guardar_fotos(d2, "fotos", fotos_)
        xs = {x["seg"]["id"]: x for x in montaje.preparar(d2)}
        t0, t1 = xs["dia1"]["edl"]["tomas"]
        self.assertEqual((t0["sonido"], t0["nivel_db"], t0["zoom"], t0["zoom_pct"], t0["fundido_img_entrada_s"]),
                         ("ambiente", -6, "acercar", 12, 0.5))
        self.assertEqual(t1["fundido_img_salida_s"], 1.0)
        self.assertFalse({"sonido", "zoom", "fundido_img_entrada_s"} & set(t1))
        f0, f1 = xs["fotos"]["edl"]["fotos"]
        self.assertEqual((f0["zoom"], f0["zoom_pct"], f0["fundido_img_salida_s"]), ("alejar", 5, 0.5))
        self.assertFalse(set(elecciones.IMAGEN) & set(f1), f1)
        with open(os.path.join(d2, "edl", "dia1.json"), encoding="utf-8") as f:       # y el EDL escrito
            self.assertEqual(json.load(f)["tomas"][0]["sonido"], "ambiente")
        self.assertNotEqual(montaje.huella(antes_c, 540), montaje.huella(xs["dia1"], 540))
        self.assertNotEqual(montaje.huella(antes_f, 540), montaje.huella(xs["fotos"], 540))

    def test_volumen_y_fundidos_en_filtros(self):
        t = self.tomas_base()
        i = next(k for k, x in enumerate(t) if x.get("voz") and "voz_inicio_s" in x)
        t[i].update(volumen_db=-6, fundido_entrada_s=0.5, fundido_salida_s=0.25)
        g = self.grafo(t)
        voz = [p for p in g if "[voz0]" in p][0]
        self.assertIn("volume=", voz)
        self.assertIn("volume=-6dB", "".join(g))
        self.assertIn("afade=t=in:d=0.5", voz)
        self.assertIn(":d=0.25", voz)
        self.assertNotIn("afade=t=in:st=0:d=0.05", voz)
        base = [p for p in self.grafo(self.tomas_base()) if "[voz0]" in p][0]
        self.assertNotEqual(voz, base)

    def test_duck_por_toma(self):
        t = self.tomas_base()
        i = next(k for k, x in enumerate(t) if x.get("voz") and "voz_inicio_s" in x)
        t[i]["duck_db"] = -20
        musica = [p for p in self.grafo(t) if p.endswith("[mus]")][0]
        self.assertIn(f"(1-{1 - 10 ** (-20 / 20):.5f}*", musica)
        self.assertNotIn("(1-0.80047*", musica)
        t[i]["duck_db"] = 0
        musica = [p for p in self.grafo(t) if p.endswith("[mus]")][0]
        self.assertNotIn("(1-", musica)
        self.assertNotIn("eval=frame", musica)

    def test_linea_y_motor_comparten_fotogramas(self):
        from montador.api import Api
        linea = Api(self.d).api_linea()
        fl = montaje.frames_linea(self.d)
        xs = montaje.preparar(self.d)
        self.assertEqual([f for _, f, _e in fl], [x["edl"]["frames"] for x in xs])
        pos = 0
        for s_, (_, fr, _e) in zip(linea["segmentos"], fl):
            self.assertEqual(round(s_["inicio_s"] * render.FPS), pos)
            self.assertEqual(round(s_["duracion_s"] * render.FPS), fr)
            pos += fr
        self.assertEqual(round(linea["duracion_s"] * render.FPS), pos)

    def test_frames_linea_suma_fotogramas_no_segundos(self):
        tramos = {"a": 8.013, "b": 9.017, "c": 7.021}
        p = {"segmentos": [{"id": k, "tipo": "fotos"} for k in tramos]}
        with mock.patch.object(elecciones, "tramo_del_segmento",
                               lambda d, sid, **kw: {"inicio_s": 0.0, "fin_s": tramos[sid]}):
            fl = montaje.frames_linea("x", p)
        self.assertEqual([f for _, f, _e in fl], [round(t * 25) for t in tramos.values()])

    def test_api_linea_lleva_campos_por_defecto(self):
        from montador.api import Api
        linea = Api(self.d).api_linea()
        for tm in next(s for s in linea["segmentos"] if s["id"] == "dia1")["tomas"]:
            self.assertEqual((tm["volumen_db"], tm["duck_db"], tm["fundido_entrada_s"], tm["fundido_salida_s"]),
                             (0, -14, 0, 0))

    # --- rutas raras -----------------------------------------------------------------------------------------------

    def test_rutas_con_apostrofo(self):
        raro = os.path.join(self.tmp, "Día 'dos', a: b [c]; d")
        os.makedirs(raro)
        clip = os.path.join(raro, "Toma 'uno', 1: x.mp4")
        cancion = os.path.join(raro, "Canción 'rara', 2: b.wav")
        foto = os.path.join(raro, "Foto 'tres'; [y].jpg")
        shutil.copyfile(self.fx["videos"]["GoPro/GX010001.MP4"], clip)
        shutil.copyfile(self.fx["cancion"], cancion)
        shutil.copyfile(self.fx["fotos"]["Móvil/DSC 0001.jpg"], foto)
        x = self.preparado("dia1")
        tramo = dict(x["tramo"], ruta=cancion)
        tomas = [dict(t, ruta=clip) for t in x["edl"]["tomas"]]
        salida = os.path.join(raro, "salida 'clips'.mp4")
        render.segmento_clips(self.d, x["seg"], tomas, tramo, salida, 540, 12)
        self.assertAlmostEqual(dur_video(salida), 8.0 + 12 / render.FPS, delta=1 / render.FPS + 1e-6)
        xf = self.preparado("fotos")
        pl = {"fotos": [dict(f, ruta=foto) for f in xf["edl"]["fotos"]], "avisos": []}
        salida_f = os.path.join(raro, "salida 'fotos'.mp4")
        fotos.segmento_fotos(self.d, xf["seg"], pl, dict(xf["tramo"], ruta=cancion), salida_f, 540, 12)
        self.assertAlmostEqual(dur_video(salida_f), 12.0 + 12 / render.FPS, delta=1 / render.FPS + 1e-6)
        # unión con tarjetas (drawtext con textfile en .cache/ del proyecto, que lleva apóstrofos)
        p = dict(proyecto.cargar(self.d), titulo_inicial="Día 1: l'été, [x]; y\\z", rotulo_final="Fin")
        segs = [(x, {"ruta": salida, "frames": 200, "hueco_f": 12}),
                (xf, {"ruta": salida_f, "frames": 300, "hueco_f": 12})]
        destino = os.path.join(raro, f"{TITULO} unión.mp4")
        lista, total_f, tmp = montaje.unir(self.d, p, segs, destino, 540)
        self.assertEqual([pz["tipo"] for pz in lista], ["tarjeta", "segmento", "segmento", "tarjeta"])
        self.assertEqual(total_f, 75 + 12 + 200 + 12 + 300 + 12 + 75)
        self.assertAlmostEqual(dur_video(tmp), total_f / render.FPS, delta=1 / render.FPS + 1e-6)
        self.assertGreater(gris_medio(tmp, 1.5), gris_medio(tmp, 0.0))      # se ve el texto
        self.assertFalse([n for n in os.listdir(os.path.join(self.d, ".cache")) if n.startswith("tarjetas.")])
        self.assertEqual(render.escapar_filtro("a'b:c,d"), "a\\\\\\'b\\\\:c\\,d")


RECODIFICAR_REAL = montaje.recodificar


def _pieza_seg(sid, titulo, en_f, frames, tomas=()):
    return {"tipo": "segmento", "id": sid, "titulo": titulo, "ruta": f"{sid}.mp4", "frames": frames, "en_f": en_f,
            "tramo": {"inicio_s": 0.0, "fin_s": frames / render.FPS, "ruta": "c.mp3"}}


class TestFinalPerfil(unittest.TestCase):
    """`final` con perfil y extras, con todo simulado (ni ffmpeg ni render reales)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="montador-perfil-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.d = os.path.join(self.tmp, "proy")
        os.makedirs(self.d)
        self.salida = os.path.join(self.tmp, "Montajes")
        self.llamadas = []                     # (nombre, args)
        self.renders = []
        self.espacio = []
        SEGS = [{"id": "a", "titulo": "A"}, {"id": "b", "titulo": "B"}, {"id": "roto", "titulo": "R"}]
        self.SEGS = SEGS
        self.lineas = [("a", 200, None), ("b", 300, None)]
        self.roto = False
        self.reutilizados = set()               # ids de segmentos que el render simulado da por sacados de la caché
        self.unir_p = []
        self.xs = xs = [{"seg": {"id": "a", "titulo": "A"}, "tramo": {"inicio_s": 0.0, "fin_s": 8.0, "ruta": "c.mp3"},
               "edl": {"tipo": "clips", "frames": 200, "tomas": [
                   {"t_segmento_s": 0.0, "ancla": None}, {"t_segmento_s": 3.0, "ancla": "estribillo"}]}},
              {"seg": {"id": "b", "titulo": "B"}, "tramo": {"inicio_s": 0.0, "fin_s": 12.0, "ruta": "c.mp3"},
               "edl": {"tipo": "clips", "frames": 300, "tomas": [{"t_segmento_s": 0.0, "ancla": None}]}}]
        self.parches = [
            mock.patch.object(proyecto, "cargar", lambda d: {
                "titulo": "T", "transicion": {"tipo": "corte"}, "segmentos": SEGS}),
            mock.patch.object(montaje, "preparar", self.preparar),
            mock.patch.object(montaje, "frames_linea", lambda d, p=None: list(self.lineas)),
            mock.patch.object(montaje, "_render_segmentos", lambda d, xs_, alto, prog, hoja=False, huecos=None, ventanas=None: self.renders.append(
                ("render", [x["seg"]["id"] for x in xs_], ventanas)) or [
                (x, {"ruta": "x.mp4", "frames": x["edl"]["frames"], "dur_s": x["edl"]["frames"] / 25,
                     "pico_db": -3, "reutilizado": x["seg"]["id"] in self.reutilizados, "aprovechadas": 0, "hoja": None,
                     "avisos": []}) for x in xs_]),
            mock.patch.object(montaje, "unir", self.unir),
            mock.patch.object(montaje, "comprobar_espacio", lambda dirs, dur, alto: self.espacio.append(
                (list(dirs), dur, alto))),
            mock.patch.object(render, "medir_sonido", lambda r: {"lufs": -16.0, "lra": 5.0, "pico_db": -3.0}),
            mock.patch.object(montaje, "recodificar", self.recodificar),
            mock.patch.object(render, "ffmpeg", self.ffmpeg),
            mock.patch.object(mlt, "escribir", lambda d, segs, ruta: open(ruta, "w").close()),
            mock.patch.object(mlt, "hay_melt", lambda: False),
        ]
        for pa in self.parches:
            pa.start()
            self.addCleanup(pa.stop)

    def preparar(self, d, p=None, solo=None):
        if solo is not None and "roto" in solo:
            raise ValueError("El segmento «roto» no se puede montar: falta material")
        return [x for x in self.xs if solo is None or x["seg"]["id"] in solo]

    def unir(self, d, p, segs, salida, alto, progreso=None, techo=(), codif=None):
        self.unir_p.append((p, codif))
        self.llamadas.append(("unir", (alto, list(techo))))
        tmp = render.temporal_junto(salida)
        open(tmp, "w").close()
        lista, _, total = montaje.piezas(p, segs)
        return lista, total, tmp

    def recodificar(self, origen, destino, ancho, alto, codif, audio_k, progreso=None, total_s=None):
        self.llamadas.append(("recodificar", (destino, ancho, alto, list(codif), audio_k)))
        open(destino, "w").close()

    def ffmpeg(self, args, que="ffmpeg", progreso=None):
        self.llamadas.append(("ffmpeg", list(args)))
        open(args[-1], "w").close()

    def final(self, **kw):
        return montaje.final(self.d, confirmado=True, salida_dir=self.salida, **kw)

    def nombres(self):
        return sorted(os.listdir(os.path.join(self.salida, "T")))

    def test_final_sin_opciones_igual_que_hoy(self):
        r = self.final()
        self.assertEqual(sorted(r["rutas"]), ["final", "mlt", "movil", "previa"])
        self.assertEqual(r["perfil"], "1080")
        self.assertEqual(r["extras"], ["previa", "movil", "mlt"])
        self.assertEqual(self.llamadas[0], ("unir", (1080, montaje.PERFILES["1080"]["techo"])))
        self.assertEqual(self.espacio[0][2], 1080)
        self.assertEqual(self.espacio[0][0], [self.d, os.path.join(self.salida, "T")])
        self.assertAlmostEqual(self.espacio[0][1], 20.0)
        self.assertEqual(self.nombres(), ["T v1 (móvil).mp4", "T v1 (previsualización 540p).mp4", "T v1.mlt",
                                          "T v1.mp4"])
        self.assertNotIn("capitulos", r)

    def test_final_4k_extras_por_defecto(self):
        r = self.final(perfil="4k")
        self.assertEqual(self.llamadas[0], ("unir", (2160, montaje.PERFILES["4k"]["techo"])))
        self.assertEqual(self.espacio[0][2], 2160)
        self.assertEqual(r["extras"], ["copia1080", "capitulos", "miniaturas"])
        self.assertEqual(sorted(r["rutas"]), ["capitulos", "copia1080", "final", "miniaturas"])
        self.assertEqual(len(r["miniaturas"]), 4)
        self.assertTrue(all(os.path.isfile(m) for m in r["miniaturas"]))
        self.assertTrue(r["capitulos"].startswith("0:00 A\n"))
        self.assertIn("T v1 (1080p).mp4", self.nombres())
        self.assertIn("T v1 – capítulos.txt", self.nombres())

    def test_final_extras_explicitos_sustituyen(self):
        r = self.final(perfil="4k", extras=["movil"])
        self.assertEqual(r["extras"], ["movil"])
        self.assertEqual(self.nombres(), ["T v1 (móvil).mp4", "T v1.mp4"])

    def test_copia1080_ignorada_con_perfil_1080(self):
        r = self.final(perfil="1080", extras=["copia1080", "movil"])
        self.assertEqual(r["extras"], ["movil"])
        self.assertNotIn("copia1080", r["rutas"])
        self.assertEqual(self.nombres(), ["T v1 (móvil).mp4", "T v1.mp4"])

    def test_copia_1080_copia_el_audio(self):
        self.final(perfil="4k", extras=["copia1080"])
        _, (destino, ancho, alto, codif, audio_k) = next(l for l in self.llamadas if l[0] == "recodificar")
        self.assertEqual((ancho, alto, audio_k), (1920, 1080, None))
        self.assertEqual(codif[-len(montaje.COLOR_BT709):], ["-colorspace", "bt709", "-color_primaries", "bt709",
                                                              "-color_trc", "bt709"])
        self.assertIn(montaje.PERFILES["1080"]["techo"][1], codif)

    def test_previa_y_movil_sin_etiquetas_de_color(self):
        self.final(extras=["previa", "movil"])
        for _, (destino, _a, _b, codif, _k) in (l for l in self.llamadas if l[0] == "recodificar"):
            self.assertNotIn("-colorspace", codif)

    def test_aviso_de_capitulo_corto_solo_cambia_la_coma_del_numero(self):
        lista = [_pieza_seg("a", "Día 1. Llegada", 0, 25 * 6)]
        _, avisos = montaje.capitulos(lista, 25)
        self.assertIn("«Día 1. Llegada» dura menos de 10 s (6,0 s)", avisos[-1])

    def test_miniaturas_con_apertura_usan_el_final_del_segmento(self):
        # segmento de 8 s con apertura de 2 s: tramo de 6 s (150 f) y 200 f en total; tomas en 0 y 5 s (ya desplazadas)
        pz = _pieza_seg("a", "A", 0, 200)
        pz["tramo"]["fin_s"] = 6.0
        edls = {"a": {"tomas": [{"t_segmento_s": 0.0, "ancla": None}, {"t_segmento_s": 5.0, "ancla": "final"}]}}
        self.assertIn(6.5, montaje.instantes_miniatura([pz], edls, 25))     # centro de 5 s a 8 s

    def test_tiempos_solo_miden_render_y_union(self):
        reloj = iter([100.0, 110.0, 999.0])          # inicio, tras unir, (cualquier lectura posterior)
        with mock.patch.object(montaje.time, "monotonic", lambda: next(reloj)):
            self.final(perfil="4k")
        with open(os.path.join(self.d, ".cache", "tiempos.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"4k": 0.5})          # 10 s de render / 20 s de vídeo

    def test_recodificar_audio_none_es_copy_y_escala(self):
        cap = []
        with mock.patch.object(render, "ffmpeg", lambda a, *k, **kw: (cap.append(list(a)), open(a[-1], "w").close())):
            RECODIFICAR_REAL(os.path.join(self.tmp, "o.mp4"), os.path.join(self.tmp, "d.mp4"), 1920, 1080,
                                ["-c:v", "libx264"], None)
        a = cap[0]
        self.assertEqual(a[a.index("-c:a") + 1], "copy")
        self.assertNotIn("-b:a", a)
        self.assertIn("scale=1920:1080:flags=lanczos,setsar=1", a[a.index("-vf") + 1])

    def test_capitulos_formato_y_avisos(self):
        lista = [_pieza_seg("a", "Día 1", 0, 25 * 60), _pieza_seg("b", "Día 2", 25 * 65, 25 * 6)]
        texto, avisos = montaje.capitulos(lista, 25)
        self.assertEqual(texto, "0:00 Día 1\n1:05 Día 2\n")
        self.assertEqual(len(avisos), 2)          # menos de 3 capítulos y uno de 6 s
        self.assertTrue(any("3" in a for a in avisos) and any("10 s" in a for a in avisos))
        largo = [_pieza_seg("a", "A", 0, 25 * 20), _pieza_seg("b", "B", 25 * 3700, 25 * 20),
                 _pieza_seg("c", "C", 25 * 3725, 25 * 20)]
        texto, avisos = montaje.capitulos(largo, 25)
        self.assertEqual(texto.splitlines(), ["0:00 A", "1:01:40 B", "1:02:05 C"])
        self.assertEqual(avisos, [])

    def test_capitulos_primero_en_cero_con_tarjeta(self):
        lista = [{"tipo": "tarjeta", "texto": "T", "frames": 75, "en_f": 0}, _pieza_seg("a", "A", 87, 500)]
        texto, _ = montaje.capitulos(lista, 25)
        self.assertEqual(texto, "0:00 A\n")

    def test_capitulos_avisos_al_principio_del_archivo(self):
        self.final(perfil="4k", extras=["capitulos"])
        with open(os.path.join(self.salida, "T", "T v1 – capítulos.txt"), encoding="utf-8") as f:
            lineas = f.read().splitlines()
        self.assertTrue(lineas[0].startswith("# Aviso: "))
        self.assertEqual(lineas[-2:], ["0:00 A", "0:08 B"])

    def test_avisos_de_capitulos_llegan_al_resultado(self):
        r = self.final(perfil="4k", extras=["capitulos"])
        self.assertTrue(r["avisos"] and "al menos 3 capítulos" in r["avisos"][0])
        with open(r["rutas"]["capitulos"], encoding="utf-8") as f:       # y siguen en el archivo
            self.assertIn(r["avisos"][0], f.readline())
        self.assertNotIn("avisos", self.final(perfil="4k", extras=["miniaturas"]))

    def test_miniaturas_anclas_y_relleno(self):
        lista = [_pieza_seg("a", "A", 0, 200), _pieza_seg("b", "B", 212, 300)]
        edls = {"a": {"tomas": [{"t_segmento_s": 0.0, "ancla": None}, {"t_segmento_s": 3.0, "ancla": "estribillo"}]},
                "b": {"tomas": [{"t_segmento_s": 0.0, "ancla": None}]}}
        ins = montaje.instantes_miniatura(lista, edls, 25)
        self.assertEqual(len(ins), 4)
        self.assertIn(5.5, ins)                       # centro de la toma con ancla (3 s a 8 s)
        self.assertIn(8.48 + 6.0, [round(i, 2) for i in ins])    # la toma más larga: todo el segmento b
        self.assertEqual(ins, sorted(ins))
        self.assertTrue(all(b - a >= 2.0 for a, b in zip(ins, ins[1:])))
        sin = montaje.instantes_miniatura([_pieza_seg("a", "A", 0, 500)], {}, 25)    # sin tomas: repartidos
        self.assertEqual(len(sin), 4)
        self.assertTrue(all(0 < i < 20 for i in sin))

    def test_una_apertura_en_varios_trozos_da_una_sola_miniatura(self):
        ts = [{"t_segmento_s": t, "ancla": "apertura"} for t in (0.0, 3.0, 9.0, 12.0)] + [{"t_segmento_s": 15.0, "ancla": None}, {"t_segmento_s": 25.0, "ancla": "estribillo"}, {"t_segmento_s": 30.0, "ancla": "final"}]
        ins = montaje.instantes_miniatura([_pieza_seg("a", "A", 0, 1000)], {"a": {"tomas": ts}}, 25)
        self.assertEqual(ins, [6.0, 20.0, 27.5, 35.0])           # el trozo más largo de la apertura, la toma más larga, el estribillo y el final

    def test_siguiente_version_cuenta_sufijos_y_1080p(self):
        carpeta = os.path.join(self.tmp, "M")
        os.makedirs(os.path.join(carpeta, "T"))
        for n in ("T v2 (1080p).mp4", "T v3 – Día 1.mp4", "T v4 – capítulos.txt", "T v5 – miniatura 2.jpg"):
            open(os.path.join(carpeta, "T", n), "w").close()
        self.assertEqual(proyecto.siguiente_version(carpeta, "T"), 6)

    def test_rutas_salida_extras_y_sufijo(self):
        r = proyecto.rutas_salida("T", 2, self.salida, sufijo=" – Día 1", extras=["copia1080", "miniaturas"])
        base = os.path.join(self.salida, "T", "T v2 – Día 1")
        self.assertEqual(r["final"], base + ".mp4")
        self.assertEqual(r["copia1080"], base + " (1080p).mp4")
        self.assertEqual(r["miniaturas"], [f"{base} – miniatura {k}.jpg" for k in range(1, 5)])
        self.assertEqual(sorted(r), ["copia1080", "final", "miniaturas"])
        self.assertEqual(sorted(proyecto.rutas_salida("T", 1, self.salida)), ["final", "mlt", "movil", "previa"])

    def test_cancelar_no_deja_a_medias(self):
        def falla(origen, destino, *a, **k):
            if "(1080p)" in destino:
                raise RuntimeError("falló la copia")
            return self.recodificar(origen, destino, *a, **k)

        err = io.StringIO()
        with mock.patch.object(montaje, "recodificar", falla), contextlib.redirect_stderr(err):
            with self.assertRaises(RuntimeError) as cm:
                self.final(perfil="4k")
        rutas = proyecto.rutas_salida("T", 1, self.salida, extras=montaje.EXTRAS_4K)
        self.assertTrue(os.path.isfile(rutas["final"]))                 # el máster sigue ahí
        self.assertFalse(os.path.exists(rutas["copia1080"]))
        self.assertFalse([n for n in self.nombres() if "en_curso" in n])
        aviso = cm.exception.incompleta
        escritas, faltan = aviso.split("Faltan:")
        self.assertIn(rutas["final"], escritas)
        self.assertIn(rutas["copia1080"], faltan)
        self.assertIn(rutas["capitulos"], faltan)
        self.assertIn(rutas["miniaturas"][0], faltan)
        self.assertFalse(os.path.exists(os.path.join(self.d, ".cache", "tiempos.json")))

    def test_cancelar_con_ctrl_c_deja_el_aviso(self):
        def cancela(origen, destino, *a, **k):
            raise KeyboardInterrupt
        err = io.StringIO()
        with mock.patch.object(montaje, "recodificar", cancela), contextlib.redirect_stderr(err):
            with self.assertRaises(KeyboardInterrupt) as cm:
                self.final(perfil="4k")
        rutas = proyecto.rutas_salida("T", 1, self.salida, extras=montaje.EXTRAS_4K)
        self.assertTrue(os.path.isfile(rutas["final"]))
        self.assertIn(rutas["copia1080"], cm.exception.incompleta.split("Faltan:")[1])
        self.assertFalse([n for n in self.nombres() if "en_curso" in n])
        self.assertFalse(os.path.exists(os.path.join(self.d, ".cache", "tiempos.json")))

    def test_tiempos_se_guardan(self):
        self.final(perfil="4k")
        with open(os.path.join(self.d, ".cache", "tiempos.json"), encoding="utf-8") as f:
            datos = json.load(f)
        self.assertEqual(list(datos), ["4k"])
        self.assertGreaterEqual(datos["4k"], 0)
        self.final()
        with open(os.path.join(self.d, ".cache", "tiempos.json"), encoding="utf-8") as f:
            self.assertEqual(sorted(json.load(f)), ["1080", "4k"])

    def test_tiempos_no_se_actualizan_con_segmentos_reutilizados(self):
        self.final(perfil="4k")
        ruta = os.path.join(self.d, ".cache", "tiempos.json")
        with open(ruta, encoding="utf-8") as f:
            antes = json.load(f)
        self.reutilizados = {"b"}
        reloj = iter([100.0, 500.0, 999.0, 999.0])          # un render «lento» que no debe quedar como referencia
        with mock.patch.object(montaje.time, "monotonic", lambda: next(reloj)):
            self.final(perfil="4k")
        with open(ruta, encoding="utf-8") as f:
            self.assertEqual(json.load(f), antes)
        self.reutilizados = set()                           # todos renderizados: sí se actualiza
        reloj = iter([100.0, 110.0, 999.0, 999.0])
        with mock.patch.object(montaje.time, "monotonic", lambda: next(reloj)):
            self.final(perfil="4k")
        with open(ruta, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"4k": 0.5})

    def test_final_barre_restos_al_empezar(self):
        with mock.patch.object(montaje, "barrer_restos") as b:
            self.final()
        b.assert_called_once_with(self.d)

    def test_perfil_y_alcance_invalidos(self):
        for kw in ({"perfil": "8k"}, {"alcance": "parcial"}, {"extras": ["tele"]}):
            with self.assertRaises(ValueError):
                self.final(**kw)
        self.assertFalse(os.path.exists(self.salida))


    def _con_transicion(self, tipo, dur_s=0.5):
        pa = mock.patch.object(proyecto, "cargar", lambda d: {
            "titulo": "T", "titulo_inicial": "Hola", "rotulo_final": "Fin", "segmentos": self.SEGS,
            "transicion": {"tipo": tipo, "dur_s": dur_s}})
        pa.start()
        self.addCleanup(pa.stop)

    def _ffmpeg_recorte(self):
        return next(a for n, a in self.llamadas if n == "ffmpeg" and "-ss" in a)

    def test_tramo_dura_lo_pedido(self):
        r = self.final(alcance={"tipo": "tramo", "desde": 5, "hasta": 15})
        a = self._ffmpeg_recorte()
        self.assertEqual(a[a.index("-ss") + 1], "4.980")                 # medio fotograma antes de los 5 s
        self.assertEqual(a[a.index("-t") + 1], "10.000")
        self.assertLess(a.index("-ss"), a.index("-i"))          # salta directo; ffmpeg descarta hasta el fotograma justo
        self.assertIn("afade=t=in:st=0:d=0.3,afade=t=out:st=9.700:d=0.3", a[a.index("-af") + 1])
        self.assertIn("bt709", a)
        self.assertEqual(r["alcance"], "tramo")
        self.assertAlmostEqual(r["dur_s"], 10.0)
        self.assertIn("T v1 – tramo 0m05-0m15.mp4", self.nombres())

    def test_tramo_que_cruza_dos_segmentos_y_un_hueco_renderiza_solo_esos(self):
        self._con_transicion("fundido")
        r = self.final(alcance={"tipo": "tramo", "desde": 6, "hasta": 16})
        self.assertIn(("render", ["a", "b"], [(150, 200), (0, 200)]), self.renders)
        a = self._ffmpeg_recorte()
        self.assertEqual(a[a.index("-ss") + 1], "5.980")                 # a empieza en 0: 150 f dentro de a (y medio de margen)
        self.assertEqual(a[a.index("-t") + 1], "10.480")                 # la Línea (10 s) más el hueco de 12 f
        self.assertAlmostEqual(r["dur_s"], 10.48)
        r2 = self.final(alcance={"tipo": "tramo", "desde": 10, "hasta": 15})
        self.assertEqual(self.renders[-1], ("render", ["b"], [(50, 175)]))
        self.assertAlmostEqual(r2["dur_s"], 5.0)
        # sin tarjetas: la unión del tramo no lleva ni la inicial ni el rótulo final
        p_unir, codif = self.unir_p[0]
        self.assertEqual((p_unir["titulo_inicial"], p_unir["rotulo_final"]), ("", ""))
        self.assertIn("veryfast", codif)           # el intermedio va rápido y casi sin pérdida
        self.assertEqual(codif[codif.index("-crf") + 1], render.INTERMEDIA_CRF[1080])
        # el espacio cuenta también el intermedio (todos los segmentos tocados enteros)
        self.assertAlmostEqual(self.espacio[0][1], 3 * 10.48)             # solo lo que se va a renderizar

    def test_tramo_fuera_de_rango_rechaza(self):
        for desde, hasta in ((-1, 5), (5, 21), (30, 40), (8, 8), (9, 3)):
            with self.assertRaises(ValueError):
                self.final(alcance={"tipo": "tramo", "desde": desde, "hasta": hasta})
        self.assertFalse(os.path.exists(self.salida))

    def test_tramo_infinito_o_nan_rechaza(self):
        for hasta in (float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                self.final(alcance={"tipo": "tramo", "desde": 1, "hasta": hasta})

    def test_segmento_sano_se_exporta_con_otro_roto(self):
        self.lineas.append(("roto", None, "sin tramo de música"))
        r = self.final(alcance={"tipo": "segmento", "id": "a"})
        self.assertEqual(r["alcance"], "segmento")
        self.assertNotIn("unir", [n for n, _ in self.llamadas])
        r = self.final(alcance={"tipo": "tramo", "desde": 2, "hasta": 10})          # el roto vale 0 en la Línea
        self.assertAlmostEqual(r["dur_s"], 8.0)

    def test_parcial_que_toca_el_roto_se_rechaza_con_su_motivo(self):
        self.lineas.insert(1, ("roto", 100, "falta material: 2 s"))
        for alc in ({"tipo": "segmento", "id": "roto"}, {"tipo": "tramo", "desde": 6, "hasta": 10}):
            with self.assertRaisesRegex(ValueError, "«roto» no se puede montar: falta"):
                self.final(alcance=alc)
        self.lineas[1] = ("roto", None, "sin tramo de música")
        with self.assertRaisesRegex(ValueError, "«roto» no se puede montar: sin tramo"):
            self.final(alcance={"tipo": "segmento", "id": "roto"})
        self.assertFalse(os.path.exists(self.salida))

    def test_tramo_menor_de_1s_rechaza(self):
        with self.assertRaisesRegex(ValueError, "1 s"):
            self.final(alcance={"tipo": "tramo", "desde": 5, "hasta": 5.5})
        self.assertFalse(os.path.exists(self.salida))

    def test_segmento_sin_unir_y_con_sufijo(self):
        prog = []
        r = self.final(alcance={"tipo": "segmento", "id": "b"}, progreso=prog.append)
        self.assertNotIn({"paso": "unir"}, prog)
        self.assertNotIn("unir", [n for n, _ in self.llamadas])
        self.assertIn(("render", ["b"], None), self.renders)
        a = next(a for n, a in self.llamadas if n == "ffmpeg")
        self.assertEqual(a[a.index("-c") + 1], "copy")        # el techo y el color ya van en el fragmento
        self.assertNotIn("-maxrate", a)
        self.assertEqual(r["dur_s"], 12.0)
        self.assertIn("T v1 – B.mp4", self.nombres())

    def test_segmento_inexistente_rechaza(self):
        with self.assertRaisesRegex(ValueError, "«zz»"):
            self.final(alcance={"tipo": "segmento", "id": "zz"})
        self.assertFalse(os.path.exists(self.salida))

    def test_parcial_ignora_capitulos_con_aviso(self):
        r = self.final(alcance={"tipo": "segmento", "id": "a"}, extras=["capitulos", "previa"])
        self.assertEqual(len(r["avisos"]), 1)
        self.assertIn("capítulos", r["avisos"][0])
        self.assertNotIn("capitulos", r["rutas"])
        self.assertEqual(r["extras"], ["previa"])
        self.assertEqual(self.nombres(), ["T v1 – A (previsualización 540p).mp4", "T v1 – A.mp4"])

    def test_tramo_con_miniaturas_y_mlt_apuntan_al_parcial(self):
        r = self.final(alcance={"tipo": "tramo", "desde": 2, "hasta": 14}, extras=["miniaturas", "mlt"])
        self.assertEqual(len(r["miniaturas"]), 4)
        self.assertTrue(all(" – tramo 0m02-0m14" in m for m in r["miniaturas"]))
        self.assertTrue(r["rutas"]["mlt"].endswith("T v1 – tramo 0m02-0m14.mlt"))

    def test_sufijo_tramo_formato(self):
        pl = montaje.plan_alcance({"titulo": "T", "segmentos": [{"id": "a"}]}, [("a", 200 * 25, None)],
                                  {"tipo": "tramo", "desde": 90, "hasta": 175})
        self.assertEqual(pl["sufijo"], " – tramo 1m30-2m55")
        self.assertEqual(pl["dur_f"], 85 * 25)

    def test_miniaturas_de_ventana_solo_cuentan_el_tramo(self):
        lista = [_pieza_seg("a", "A", 0, 200), _pieza_seg("b", "B", 200, 300)]
        edls = {"a": {"tomas": [{"t_segmento_s": 0.0, "ancla": "apertura"}]},
                "b": {"tomas": [{"t_segmento_s": 0.0, "ancla": "final"}]}}
        t = montaje.instantes_miniatura(lista, edls, 25, ventana=(250, 400))
        self.assertEqual(len(t), 4)
        self.assertTrue(all(0 <= x <= 6.0 for x in t))


class TestBarrerRestos(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="montador-restos-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.seg = os.path.join(self.d, "previas", "segmentos")
        self.cache = os.path.join(self.d, ".cache")
        os.makedirs(self.seg)
        os.makedirs(self.cache)
        h = subprocess.Popen(["true"])
        h.wait()
        self.muerto = h.pid                      # un PID que ya no existe
        self.vivo = os.getpid()

    def _crea(self, carpeta, nombre, dir_=False, antiguo=False):
        ruta = os.path.join(carpeta, nombre)
        if dir_:
            os.makedirs(ruta)
            open(os.path.join(ruta, "t0.mp4"), "w").close()
        else:
            open(ruta, "w").close()
        if antiguo:
            t = time.time() - (montaje.RESTOS_HORAS + 1) * 3600
            os.utime(ruta, (t, t))
        return ruta

    def test_borra_lo_de_pids_muertos_y_respeta_lo_de_vivos(self):
        muertos = [self._crea(self.seg, f".tomas_{self.muerto}_ab", True),
                   self._crea(self.seg, f"grafo_{self.muerto}_x.txt"),
                   self._crea(self.cache, f"tarjetas.{self.muerto}.zz", True),
                   self._crea(self.cache, f"grafo_{self.muerto}_y.txt"),
                   self._crea(self.cache, f"concat_{self.muerto}.txt")]
        vivos = [self._crea(self.seg, f".tomas_{self.vivo}_ab", True),
                 self._crea(self.cache, f"tarjetas.{self.vivo}.zz", True),
                 self._crea(self.cache, f"concat_{self.vivo}.txt"),
                 self._crea(self.seg, "dia1_540.mp4"),                 # la caché de segmentos no se toca
                 self._crea(self.seg, "grafo_540.mp4", antiguo=True),  # ni la de un segmento con id «grafo»
                 self._crea(self.seg, "concat_1080.json", antiguo=True),
                 self._crea(self.cache, "tiempos.json")]
        borradas = montaje.barrer_restos(self.d)
        self.assertEqual(sorted(borradas), sorted(muertos))
        self.assertTrue(all(not os.path.exists(r) for r in muertos))
        self.assertTrue(all(os.path.exists(r) for r in vivos))

    def test_sin_pid_solo_si_es_antiguo(self):
        nuevo = self._crea(self.seg, ".tomas_zzz", True)
        viejo = self._crea(self.seg, ".tomas_yyy", True)
        os.utime(viejo, (0, 0))
        en_curso_nuevo = self._crea(self.seg, "dia2_540.en_curso.mp4")
        en_curso_viejo = self._crea(self.seg, "dia1_540.en_curso.mp4", antiguo=True)
        montaje.barrer_restos(self.d)
        self.assertTrue(os.path.exists(nuevo) and os.path.exists(en_curso_nuevo))
        self.assertFalse(os.path.exists(viejo) or os.path.exists(en_curso_viejo))

    def test_sin_carpetas_no_falla(self):
        self.assertEqual(montaje.barrer_restos(os.path.join(self.d, "nada")), [])

    def test_montar_barre_al_empezar(self):
        class Corte(Exception):
            pass
        with mock.patch.object(proyecto, "cargar", lambda d: {"titulo": "T", "segmentos": []}), \
                mock.patch.object(montaje, "preparar", side_effect=Corte), \
                mock.patch.object(montaje, "barrer_restos") as b:
            with self.assertRaises(Corte):
                montaje.montar(self.d)
        b.assert_called_once_with(self.d)

    def test_los_nombres_de_trabajo_llevan_el_pid(self):
        with render.directorio_de_trabajo(os.path.join(self.seg, "a.mp4")) as t:
            self.assertTrue(os.path.basename(t).startswith(f".tomas_{os.getpid()}_"))
        g = render._escribir_grafo(["a[vout]"], self.cache)
        self.assertTrue(os.path.basename(g).startswith(f"grafo_{os.getpid()}_"))
        os.unlink(g)


class TestAlto2160(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="montador-2160-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, ".cache"))
        sin = mock.patch.dict(os.environ, MONTADOR_SIN_GRAFICA="1")              # x264, salvo donde se diga
        sin.start()
        self.addCleanup(sin.stop)

    def _unir(self, alto, techo=None):
        capturado = []
        segs = [({"seg": {"id": "a"}, "tramo": {}}, {"ruta": "a.mp4", "frames": 100, "hueco_f": 0})]
        kw = {} if techo is None else {"techo": techo}
        with mock.patch.object(render, "ffmpeg", lambda args, *a, **k: capturado.append(list(args))), \
                contextlib.redirect_stderr(io.StringIO()):
            montaje.unir(self.tmp, {"transicion": {"tipo": "corte"}}, segs,
                         os.path.join(self.tmp, "s.mp4"), alto, **kw)
        return capturado[0]

    def _unir_simulado(self, iguales):
        capturado, lista = [], []
        segs = [({"seg": {"id": "a"}, "tramo": {}}, {"ruta": "a.mp4", "frames": 100, "hueco_f": 12}),
                ({"seg": {"id": "b"}, "tramo": {}}, {"ruta": "b.mp4", "frames": 50, "hueco_f": 0})]

        def ffmpeg(args, *a, **k):
            capturado.append(list(args))
            if "-f" in args and args[args.index("-f") + 1] == "concat":
                with open(args[args.index("-i") + 1], encoding="utf-8") as f:
                    lista.extend(f.read().splitlines())
        err = io.StringIO()
        with mock.patch.object(render, "ffmpeg", ffmpeg), mock.patch.object(render, "parametros_iguales",
                                                                            lambda rutas: iguales), \
                contextlib.redirect_stderr(err):
            r = montaje.unir(self.tmp, {"transicion": {"tipo": "fundido", "dur_s": 0.48}}, segs,
                             os.path.join(self.tmp, "s.mp4"), 540)
        return capturado, lista, err.getvalue(), r

    def test_unir_usa_concat_copy(self):
        cmds, lista, err, (_, total_f, _) = self._unir_simulado(True)
        self.assertEqual(len(cmds), 1)
        cmd = cmds[0]
        self.assertEqual(cmd[cmd.index("-f") + 1], "concat")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "copy")
        self.assertNotIn("-filter_complex_script", cmd)
        self.assertNotIn("libx264", cmd)
        self.assertEqual(lista, [f"file '{os.path.abspath('a.mp4')}'", f"file '{os.path.abspath('b.mp4')}'"])
        self.assertEqual(total_f, 100 + 12 + 50)
        self.assertEqual(err, "")
        self.assertIn("+faststart", cmd)
        self.assertTrue(cmd[-1].endswith("s.en_curso.mp4"))

    def test_unir_cae_a_la_union_de_hoy_si_los_parametros_difieren(self):
        cmds, lista, err, (_, total_f, _) = self._unir_simulado(False)
        cmd = cmds[0]
        self.assertIn("-filter_complex_script", cmd)
        self.assertNotIn("concat", cmd[cmd.index("-i") - 1:cmd.index("-i") + 1])
        self.assertIn("libx264", cmd)
        self.assertIn("-frames:v", cmd)
        self.assertEqual(cmd[cmd.index("-frames:v") + 1], "162")
        self.assertIn("Aviso", err)
        self.assertEqual(lista, [])

    def test_unir_rechaza_un_segmento_con_otra_transicion(self):
        segs = [({"seg": {"id": "a"}, "tramo": {}}, {"ruta": "a.mp4", "frames": 100, "hueco_f": 0}),
                ({"seg": {"id": "b"}, "tramo": {}}, {"ruta": "b.mp4", "frames": 50, "hueco_f": 0})]
        with mock.patch.object(render, "ffmpeg", lambda *a, **k: None):
            with self.assertRaisesRegex(RuntimeError, "«a».*12"):
                montaje.unir(self.tmp, {"transicion": {"tipo": "fundido", "dur_s": 0.48}}, segs,
                             os.path.join(self.tmp, "s.mp4"), 540)

    def test_tamano_2160(self):
        self.assertEqual(render.tamano(2160), (3840, 2160))
        self.assertEqual(render.INTERMEDIA_CRF[2160], "12")
        self.assertEqual(render.codificacion(2160)[-2:], render.codificacion(1080)[-2:])         # la misma calidad

    def test_unir_en_4k_no_usa_el_respaldo_de_filtro(self):
        llamadas = []
        with mock.patch.object(render, "ffmpeg", lambda *a, **k: llamadas.append(a)):
            with self.assertRaisesRegex(RuntimeError, "no coinciden.*borra previas/segmentos"):
                self._unir(2160, montaje.PERFILES["4k"]["techo"])
        self.assertEqual(llamadas, [])
        self.assertEqual([f for f in os.listdir(self.tmp) if f.endswith(".en_curso.mp4")], [])

    def test_unir_1080_lleva_techo_20M(self):
        cmd = self._unir(1080, montaje.PERFILES["1080"]["techo"])
        self.assertEqual(cmd[cmd.index("-maxrate") + 1], "20M")
        self.assertEqual(cmd[cmd.index("-level") + 1], "4.1")

    def test_unir_sin_techo_no_lo_lleva(self):
        self.assertNotIn("-maxrate", self._unir(540))

    def test_fotos_a_2160(self):
        cap = []
        with mock.patch.object(render.Pieza, "escribir", lambda self, entrada, cad, *a: cap.append(cad)), \
                mock.patch.object(render, "audio_sobre_video", lambda *a, **k: None), \
                mock.patch.object(render, "entrada_musica", lambda *a, **k: []), \
                mock.patch.object(render, "cadena_musica", lambda *a, **k: "anull[mus]"), \
                mock.patch.object(render, "limitador", lambda *a, **k: "anull[aout]"), \
                mock.patch.object(render, "frames_total", lambda t: 50), \
                mock.patch.object(fotos, "orientacion_exif", lambda r: 1):
            foto = os.path.join(self.tmp, "f.jpg")
            open(foto, "wb").close()
            pl = {"fotos": [{"archivo": "f.jpg", "ruta": foto, "t_segmento_s": 0.0}], "avisos": []}
            fotos.segmento_fotos(self.tmp, {"id": "f"}, pl, {"inicio_s": 0, "fin_s": 2}, "x.mp4", 2160)
        self.assertIn("3840:2160", cap[0])

    def test_lo_que_da_la_grafica_se_recorta_igual_que_lo_del_procesador(self):
        """Sin pasarlo a planos, un recorte en una posición impar cambiaba el azul por el rojo (el cielo salía naranja)."""
        ruta = os.path.join(self.tmp, "color.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=0x2060ff:s=320x240:r=25:d=0.2", "-pix_fmt", "yuv420p", ruta], check=True)
        self.assertEqual(render.planos(ruta), "format=pix_fmts=yuv420p")

        def suma(antes):
            return subprocess.run(["ffmpeg", "-v", "error", "-i", ruta, "-vf", f"{antes}crop=101:101:51:53:exact=1,scale=64:64,format=yuv420p", "-frames:v", "1",
                                   "-f", "md5", "-"], check=True, capture_output=True, text=True).stdout
        self.assertEqual(suma(f"format=nv12,{render.planos(ruta)},"), suma(""))

    def test_grafica_siempre_e_hilos_acotados_en_4k(self):
        """El original se lee con la gráfica a cualquier tamaño; los hilos de codificación solo se limitan en 4K (memoria acotada)."""
        cap = []
        c = {"ruta": "o.mp4", "entrada_s": 0.0, "archivo": "o.mp4"}
        with mock.patch.object(render, "ffmpeg", lambda args, *a, **k: cap.append(list(args))), mock.patch.object(render, "en_grafica", lambda r: ["-hwaccel", "vaapi"]), \
                mock.patch.object(render, "planos", lambda r: "format=pix_fmts=yuv420p"), mock.patch.object(render, "dimensiones", lambda r: (5120, 3840)):
            for pieza in (None, render.Pieza(cola="c.mp4")):
                render._toma_intermedia(0, c, 100, 3840, 2160, 2160, "i.mp4", "t", 5, None, pieza)
                render._toma_intermedia(0, c, 100, 1920, 1080, 1080, "i.mp4", "t", 5, None, pieza)
        cola4k, cola1080, pieza4k, pieza1080 = cap
        for cmd, hilos in ((cola4k, ["2", "3"]), (pieza4k, ["2", "6", "2"]), (cola1080, ["2"]), (pieza1080, ["2", "2"])):      # el último, el de la cola
            self.assertEqual(cmd[:4], ["-hwaccel", "vaapi", "-threads", "2"])
            self.assertTrue(cmd[cmd.index("-filter_complex") + 1].startswith("[0:v]format=pix_fmts=yuv420p,"))
            self.assertEqual([cmd[k + 1] for k, x in enumerate(cmd) if x == "-threads"], hilos)
        self.assertEqual([pieza4k[k + 1] for k, x in enumerate(pieza4k) if x == "-frames:v"], ["100", "5"])

    def test_en_4k_codifica_la_grafica_si_sabe(self):
        """Solo el 4K de 8 bits; y la huella y la clave de las piezas cambian: un fragmento de la gráfica no se puede juntar con uno de x264."""
        x264 = render.codificacion(2160)
        self.addCleanup(render._CODIFICA.__setitem__, slice(None), render._CODIFICA[:])
        with mock.patch.dict(os.environ):
            os.environ.pop("MONTADOR_SIN_GRAFICA", None)
            render._CODIFICA[:] = ["/d/1"]
            self.assertEqual([render.grafica_de_salida(a) for a in (540, 1080, 2160)], [None, None, "/d/1"])
            self.assertNotEqual(render.codificacion(2160), x264)
            self.assertEqual(render.codificacion(1080), render.CODIFICACION[1080])
            with render.a_bits(10):
                self.assertIsNone(render.grafica_de_salida(2160))
            render._CODIFICA[:] = []
            with mock.patch.object(render.glob, "glob", lambda _: ["/d/1", "/d/2"]), mock.patch.object(render, "_sabe_codificar", lambda d: d == "/d/2"):
                self.assertEqual(render.grafica_de_salida(2160), "/d/2")

    def test_cabe_en_la_tasa(self):
        """Cabe lo que no pasa de la tasa, y un rato por encima si después baja; no, lo que se pasa seguido."""
        justo = int(render.TASA_GRAFICA / 25 / 8)
        for tamanos, espera in (([justo] * 500, True), ([justo * 15] + [justo // 2] * 100, True), ([int(justo * 1.5)] * 30, True), ([int(justo * 1.5)] * 60, False),
                                ([justo // 2] * 500 + [justo * 3] * 20, False)):
            with mock.patch.object(render.subprocess, "run", lambda *a, **k: mock.Mock(stdout="".join(f"{t},\n" for t in tamanos))):
                self.assertEqual(render.cabe("x.mp4"), espera, (tamanos[0], len(tamanos)))

    def test_con_la_grafica_se_queda_la_mejor_que_cabe(self):
        destino, q = os.path.join(self.tmp, "p.7.en_curso.mp4"), render.CALIDADES_GRAFICA

        def falso(args, *a, **k):
            for n in q:
                ruta = os.path.join(self.tmp, f"p.7.en_curso.q{n}.mp4")
                self.assertIn(ruta, args)
                with open(ruta, "w") as f:
                    f.write(str(n))
        for cabe, espera in ((lambda r: ".q23." in r or ".q26." in r, 23), (lambda r: True, q[0]), (lambda r: False, q[-1])):
            with mock.patch.object(render, "ffmpeg", falso), mock.patch.object(render, "cabe", cabe):
                render.con_la_grafica("/d/1", ["-i", "x"], "[0:v]null[vout]", 50, destino, "t")
            with open(destino) as f:
                self.assertEqual(f.read(), str(espera))
            self.assertEqual([x for x in os.listdir(self.tmp) if ".q" in x], [])

    def test_la_grafica_de_verdad(self):
        """Dos piezas a calidades distintas, con su cola prestada, se juntan sin recodificar y se ven bien; y el recorte de un tramo dura lo justo."""
        with mock.patch.dict(os.environ):
            os.environ.pop("MONTADOR_SIN_GRAFICA", None)
            if not render.grafica_de_salida(2160):
                self.skipTest("aquí no hay gráfica que codifique")
            rutas = []
            for k, q in enumerate(render.CALIDADES_GRAFICA[::6]):
                rutas.append(os.path.join(self.tmp, f"g{k}.mp4"))
                cola = os.path.join(self.tmp, f"cola{k}.mp4")
                with mock.patch.object(render, "cabe", lambda r, q=q: f".q{q}." in r):
                    render.Pieza(cola=cola).escribir(["-f", "lavfi", "-i", "testsrc2=s=3840x2160:r=25:d=1"], "[0:v]null[v0]", 10, 3, 2160, rutas[-1], "t")
                self.assertEqual(self.cuenta(cola), 3)
            self.assertEqual(*map(render.firma_flujos, rutas))
            lista, junto, tramo = (os.path.join(self.tmp, n) for n in ("l.txt", "junto.mp4", "tramo.mp4"))
            render.lista_concat(rutas, lista)
            render.ffmpeg(["-f", "concat", "-safe", "0", "-i", lista, "-f", "lavfi", "-i", "sine=d=0.8", "-c:v", "copy", "-c:a", "aac", "-shortest", junto])
            montaje._recortar(junto, tramo, 6, 9, 2160, [], None)
            self.assertEqual((self.cuenta(junto), self.cuenta(tramo)), (20, 9))
            # el tramo empieza en el fotograma 6: se parece a él y no al de al lado
            salida = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", tramo, "-i", junto, "-lavfi",
                                     "[1:v]trim=start_frame=6:end_frame=10,setpts=PTS-STARTPTS[b];[0:v]trim=end_frame=4[a];[a][b]psnr", "-f", "null", "-"], capture_output=True, text=True).stderr
            self.assertGreater(float(re.search(r"PSNR y:([\d.]+)", salida).group(1)), 40)

    def test_el_tramo_no_pierde_su_primer_fotograma(self):
        """Aunque las marcas de tiempo del montaje caigan unas milésimas antes de su sitio (pasa al juntar piezas): se perdía el primero y se repetía el segundo."""
        limpio, origen, tramo = (os.path.join(self.tmp, n) for n in ("l.mp4", "o.mp4", "tramo.mp4"))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "nullsrc=s=64x64:r=25:d=2,geq=lum='16+N*4':cb=128:cr=128,format=yuv420p", "-f", "lavfi", "-i", "sine=d=2",
                        "-c:v", "libx264", "-crf", "1", "-bf", "0", "-video_track_timescale", "12800", "-c:a", "aac", limpio], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", limpio, "-c", "copy", "-bsf:v", "setts=ts='if(N,TS-20,TS)'", origen], check=True)        # 1,6 ms
        montaje._recortar(origen, tramo, 10, 12, 540, [], None)
        antes, ahora = self.lumas(origen)[10:22], self.lumas(tramo)
        self.assertEqual(len(ahora), 12)
        self.assertLess(max(abs(x - y) for x, y in zip(antes, ahora)), 2, (antes, ahora))          # cada fotograma es 4 niveles más claro que el anterior

    def lumas(self, ruta):
        crudo = subprocess.run(["ffmpeg", "-v", "error", "-i", ruta, "-fps_mode", "passthrough", "-vf", "scale=1:1:flags=area,format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True)
        return list(crudo.stdout)

    def cuenta(self, ruta):
        return int(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", ruta],
                                  capture_output=True, text=True).stdout.strip().strip(","))

    def test_comprobar_espacio_rechaza_con_gb(self):
        libre = mock.Mock(free=int(5e9))
        with mock.patch.object(montaje.shutil, "disk_usage", return_value=libre):
            with self.assertRaises(montaje.EspacioInsuficiente) as c:
                montaje.comprobar_espacio(["/x"], 600, 2160)
        self.assertEqual(str(c.exception), "Hacen falta unos 27,0 GB libres en /x y hay 5,0 GB.")

    def test_comprobar_espacio_ruta_inexistente(self):
        nueva = os.path.join(self.tmp, "no", "existe")
        montaje.comprobar_espacio([nueva], 1, 540)

    def test_comprobar_espacio_alto_invalido(self):
        with self.assertRaises(ValueError):
            montaje.comprobar_espacio([self.tmp], 1, 999)

    def test_comprobar_espacio_admite(self):
        libre = mock.Mock(free=int(100e9))
        with mock.patch.object(montaje.shutil, "disk_usage", return_value=libre):
            montaje.comprobar_espacio(["/x", "/y"], 600, 2160)


class TestCliFinalOpciones(unittest.TestCase):
    """`montador final` con las opciones de exportar, con `montaje.final` simulado (nada se renderiza)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="montador-clifinal-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        with open(os.path.join(self.tmp, "proyecto.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        self.resultado = {"version": 1, "dur_s": 10.0, "pico_db": -1.5, "lufs": -16.0, "lra": 5.0, "segmentos": [], "mlt_validado": True,
                          "rutas": {"final": "/x/T v1.mp4"}, "extras": [], "perfil": "1080", "alcance": "todo"}

    def final(self, *argv):
        """(código, stdout, kwargs de la llamada a final o None)."""
        with mock.patch.object(montaje, "final", return_value=self.resultado) as m, \
                mock.patch.object(cli, "_lineas_segmentos"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                codigo, texto = capturar_cli(["final", "--proyecto", self.tmp, *argv])
        self.err = err.getvalue()
        return codigo, texto, (m.call_args.kwargs if m.called else None)

    def test_cli_final_sin_opciones_llama_igual_que_hoy(self):
        codigo, _, kw = self.final("--confirmado")
        self.assertEqual(codigo, 0)
        self.assertEqual((kw["confirmado"], kw["perfil"], kw["alcance"], kw["extras"]), (True, None, None, None))
        codigo, _, kw = self.final()
        self.assertEqual((codigo, kw), (1, None))

    def test_cli_final_perfil_y_extras(self):
        _, _, kw = self.final("--confirmado", "--perfil", "4k")
        self.assertEqual((kw["perfil"], kw["extras"], kw["alcance"], kw["bits"]), ("4k", None, None, 8))
        self.assertEqual(self.final("--confirmado", "--bits", "10")[2]["bits"], 10)
        _, _, kw = self.final("--confirmado", "--perfil", "4k", "--extras", "movil, mlt")
        self.assertEqual(kw["extras"], ["movil", "mlt"])
        _, _, kw = self.final("--confirmado", "--extras", "")
        self.assertEqual(kw["extras"], [])
        _, _, kw = self.final("--confirmado", "--segmento", "dia1")
        self.assertEqual(kw["alcance"], {"tipo": "segmento", "id": "dia1"})
        _, _, kw = self.final("--confirmado", "--desde", "5", "--hasta", "15.5")
        self.assertEqual(kw["alcance"], {"tipo": "tramo", "desde": 5.0, "hasta": 15.5})

    def test_cli_extra_desconocido(self):
        codigo, _, kw = self.final("--confirmado", "--extras", "movil,tele")
        self.assertEqual((codigo, kw), (1, None))
        self.assertIn("tele", self.err)
        for valido in montaje.EXTRAS:
            self.assertIn(valido, self.err)
        with mock.patch.object(montaje, "final") as m:
            codigo, texto = capturar_cli(["final", "--confirmado", "--progreso", "--proyecto", self.tmp,
                                          "--extras", "tele"])
        self.assertEqual(codigo, 1)
        self.assertIn("tele", json.loads(texto.splitlines()[-1])["error"])
        m.assert_not_called()

    def test_cli_segmento_y_tramo_exclusivos(self):
        for argv in (("--segmento", "a", "--desde", "1", "--hasta", "5"), ("--segmento", "a", "--desde", "1"),
                     ("--desde", "1"), ("--hasta", "5")):
            with self.subTest(argv=argv):
                codigo, _, kw = self.final("--confirmado", *argv)
                self.assertEqual((codigo, kw), (1, None))
                self.assertTrue(self.err)

    def test_cli_final_muestra_todas_las_salidas(self):
        self.resultado.update(rutas={"final": "/x/T v1.mp4", "miniaturas": ["/x/m1.jpg", "/x/m2.jpg"]},
                              extras=["miniaturas"], avisos=["aviso uno"])
        _, texto, _ = self.final("--confirmado")
        for t in ("/x/T v1.mp4", "/x/m1.jpg", "/x/m2.jpg", "aviso uno"):
            self.assertIn(t, texto)


if __name__ == "__main__":
    unittest.main()
