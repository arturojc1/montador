"""Aislar la voz (aislar.py): con una red de mentira que hace de filtro (deja lo grave, «la voz», y quita lo agudo, «el ruido»)."""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import numpy as np

from montador import aislar, audio, corregidos, edicion, render
from tests import test_correcciones as tc

F = aislar.F


class RedFalsa(aislar.Red):
    """Como la de verdad, da cada fotograma con 4 de retraso; quita todo lo que pase de 1 kHz. Cuenta los segundos que se le han dado."""

    def __init__(self):
        self.n, self._inicial, self.oidos = 960, [], []

    def fotograma(self, espectro, estado):
        s = espectro.copy()
        s[:, :, 20:] = 0
        cola = [*estado, s]
        return (cola[0], cola[1:]) if len(cola) > 4 else (np.zeros_like(s), cola)

    def limpiar(self, x):
        self.oidos.append(round(len(x) / F, 2))
        return super().limpiar(x)


def nivel(x, hz):
    """La amplitud del tono de `hz` en las muestras `x`."""
    t = np.arange(len(x)) / F
    return 2 * abs(np.mean(x * np.exp(-2j * np.pi * hz * t)))


def leer(ruta, *antes):
    r = subprocess.run(["ffmpeg", "-v", "error", *antes, "-i", ruta, "-map", "0:a:0", "-ac", "2", "-ar", str(F), "-f", "f32le", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.float32)[::2]


class ConRed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="montador-aislar-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.red = RedFalsa()
        modelos = os.path.join(self.tmp, "modelos")
        os.makedirs(modelos)
        open(os.path.join(modelos, aislar.MODELO), "w").close()
        for p in (mock.patch.object(aislar, "red", lambda: self.red), mock.patch.dict(os.environ, MONTADOR_BIBLIOTECA=os.path.join(self.tmp, "cache"), MONTADOR_MODELOS=modelos)):
            p.start()
            self.addCleanup(p.stop)


class Pista(ConRed):
    def setUp(self):
        super().setUp()
        for k, v in (("BLOQUE_S", 10), ("A_LA_VEZ", 1)):
            p = mock.patch.object(aislar, k, v)
            p.start()
            self.addCleanup(p.stop)
        self.video = os.path.join(self.tmp, "v.wav")          # voz: 300 Hz, que arranca en el 12,5; ruido: 3 kHz, siempre
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc='0.4*sin(2*PI*300*t)*gte(t,12.5)+0.2*sin(2*PI*3000*t)|0.4*sin(2*PI*300*t)*gte(t,12.5)+0.2*sin(2*PI*3000*t)':s=48000:d=34", self.video], check=True)

    def test_deja_la_voz_en_su_sitio_y_quita_lo_demas(self):
        ruta, cero = aislar.pista(self.video, 11, 28, 100)
        self.assertEqual(cero, 10)
        x = leer(ruta)
        self.assertEqual(len(x), 20 * F)
        self.assertAlmostEqual(nivel(x[4 * F:5 * F], 300), 0.4, delta=0.01)
        self.assertLess(nivel(x[4 * F:5 * F], 3000), 0.002)
        arranca = next(i for i, v in enumerate(np.abs(x)) if v > 0.1) / F
        self.assertAlmostEqual(arranca, 2.5, delta=0.003)                       # los labios

    def test_la_cantidad_baja_el_fondo_y_no_la_voz(self):
        for cantidad, fondo in ((25, 0.316), (50, 0.1), (99, 0.0105)):
            x = leer(aislar.pista(self.video, 13, 19, cantidad)[0])[4 * F:5 * F]
            with self.subTest(cantidad=cantidad):
                self.assertAlmostEqual(nivel(x, 300), 0.4, delta=0.01)
                self.assertAlmostEqual(nivel(x, 3000), 0.2 * fondo, delta=0.002)

    def test_la_junta_de_dos_bloques_no_se_nota(self):
        aislar.pista(self.video, 11, 19, 100)
        aislar.pista(self.video, 21, 29, 100)                                   # hechos por separado
        x = leer(aislar.pista(self.video, 11, 29, 100)[0])
        t = np.arange(18 * F // 2, 22 * F // 2) / F
        self.assertLess(np.abs(x[18 * F // 2:22 * F // 2] - 0.4 * np.sin(2 * np.pi * 300 * t)).max(), 0.01)

    def test_recortar_o_cambiar_la_cantidad_no_vuelve_a_pasar_la_red(self):
        aislar.pista(self.video, 11, 19, 100)
        aislar.pista(self.video, 14, 16, 100)
        aislar.pista(self.video, 12, 18, 40)
        self.assertEqual(self.red.oidos, [12.01])
        avisos = []
        aislar.pista(self.video, 12, 24, 40, lambda: avisos.append(1))          # solo el bloque que falta
        aislar.pista(self.video, 12, 24, 40, lambda: avisos.append(1))
        self.assertEqual((self.red.oidos, avisos), ([12.01, 12.01], [1]))

    def test_lo_que_falta_se_reparte_y_sale_igual(self):
        with mock.patch.object(aislar, "BLOQUE_S", 5):
            aislar.pista(self.video, 11, 14, 100)                               # ya está hecho el bloque del 10 al 15
            self.red.oidos.clear()
            with mock.patch.object(aislar, "A_LA_VEZ", 3):
                x = leer(aislar.pista(self.video, 1, 34, 100)[0])
        self.assertEqual(len(self.red.oidos), 3)                                # [0, 10), [15, 25) y [25, 35)
        t = np.arange(13 * F, 33 * F) / F
        self.assertLess(np.abs(x[13 * F:33 * F] - 0.4 * np.sin(2 * np.pi * 300 * t)).max(), 0.01)

    def test_una_voz_floja_no_se_toma_por_ruido(self):
        """La red de verdad se come lo que le llega flojo; aquí, todo fotograma por debajo de -35 dB. Un retumbo grave no debe engañar a la medida."""
        flojo = os.path.join(self.tmp, "flojo.wav")
        voz = "0.01*sin(2*PI*300*t)*(1+3*gte(t,20))+0.1*sin(2*PI*25*t)"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"aevalsrc='{voz}|{voz}':s=48000:d=30", "-c:a", "pcm_f32le", flojo], check=True)
        pasa = self.red.fotograma
        nivel_de = lambda s: 10 * np.log10(float((s ** 2).sum()) * 2 / 960 ** 2 + 1e-12)
        self.red.fotograma = lambda s, estado: pasa(s if nivel_de(s) > -35 else s * 0, estado)
        x = leer(aislar.pista(flojo, 0, 30, 100)[0])
        for a, hz300 in ((4, 0.01), (14, 0.01), (24, 0.04)):                    # y sale al volumen que tenía
            self.assertAlmostEqual(nivel(x[a * F:(a + 1) * F], 300) / hz300, 1, delta=0.02)
        self.assertLess(nivel(x[4 * F:5 * F], 25), 0.001)

    def test_el_final_del_video(self):
        x = leer(aislar.pista(self.video, 31, 34, 100)[0])
        self.assertEqual(len(x), 4 * F)
        self.assertAlmostEqual(nivel(x[2 * F:3 * F], 300), 0.4, delta=0.01)

    def test_la_poda_respeta_lo_reciente(self):
        viejo, nuevo = (aislar.pista(self.video, a, a + 5, 100)[0] for a in (2, 22))
        for r in os.scandir(aislar.carpeta()):
            if ".0" in r.name:
                os.utime(r.path, (1, 1))
        with mock.patch.object(aislar, "TOPE_BYTES", 1000):
            aislar._podar(aislar.carpeta())
        self.assertEqual((os.path.exists(viejo), os.path.exists(nuevo)), (False, True))


class Montaje(ConRed):
    def setUp(self):
        super().setUp()
        self.clip = os.path.join(self.tmp, "c.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=16", "-f", "lavfi", "-i",
                        "aevalsrc='0.4*sin(2*PI*300*t)*gte(t,12)+0.2*sin(2*PI*3000*t)|0.4*sin(2*PI*300*t)*gte(t,12)+0.2*sin(2*PI*3000*t)':s=48000:d=16", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", self.clip], check=True)

    def test_voz_ambiente_y_apertura_salen_de_la_pista_limpia(self):
        c = {"ruta": self.clip, "entrada_s": 11.0, "salida_s": 14.0, "audio": {"aislar": 100}, "sonido": "ambiente"}
        orden = render._entrada_ambiente(c, 3)
        self.assertEqual((orden[1], orden[-1].endswith(".100.wav")), ("1.000", True))
        x = leer(orden[-1], *orden[:4])
        self.assertAlmostEqual(next(i for i, v in enumerate(np.abs(x)) if v > 0.1) / F, 1.0, delta=0.005)
        self.assertLess(nivel(x[2 * F:], 3000), 0.002)
        self.assertEqual(render.fuente_sonido(c, 11, 14)[0], orden[-1])
        self.assertEqual(render._entrada_ambiente(dict(c, audio={"ruido": 5}), 3)[-1], self.clip)          # sin aislar, el vídeo de siempre

    def test_los_demas_filtros_van_detras(self):
        self.assertEqual(audio.filtros({"aislar": 60}), ["aresample=48000"])
        self.assertEqual(audio.limpio({"aislar": 0}), {})
        self.assertIsNotNone(audio.invalido({"aislar": 101}))


class Proyecto(tc.Base):
    """La copia de la vista previa y la edición."""

    def test_sin_modelo_no_se_puede_poner_y_se_puede_quitar(self):
        vacia = os.path.join(self.d, "sin modelos")
        with mock.patch.dict(os.environ, MONTADOR_MODELOS=vacia):
            for kw in ({"cambios": {"aislar": 80}}, {"preset": "aislar"}):
                with self.assertRaisesRegex(edicion.ErrorEdicion, "falta el modelo"):
                    edicion.audio(self.d, [tc.A], **kw)
            edicion.audio(self.d, [tc.A], cambios={"aislar": 0, "ruido": 10})
            self.assertFalse(self.llamar("linea")["aislar"])

    def test_la_copia_de_la_vista_previa_lleva_la_voz_limpia(self):
        self.proxies()
        original, pide = os.path.join(self.d, "con sonido.mp4"), []
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=gray:s=64x36:r=25:d=20", "-f", "lavfi", "-i", "sine=3000:d=20", "-c:v", "libx264", "-c:a", "aac", original], check=True)
        limpio = os.path.join(self.d, "limpio.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc='0.4*sin(2*PI*300*t)|0.4*sin(2*PI*300*t)':s=48000:d=20", limpio], check=True)
        e = {"archivo": "A.MP4", "id": "A", "tipo": "video", "ruta": original, "duracion_s": 20.0, "resolucion": "768x432", "proxy": "proxies/A.mp4"}
        with mock.patch.object(aislar, "pista", lambda *a: pide.append(a) or (limpio, 0.0)):
            r = corregidos.hacer(self.d, e, {"archivo": "A.MP4", "entrada_s": 10, "salida_s": 14, "audio": {"aislar": 70}})
        self.assertEqual((pide[0][0], pide[0][3]), (original, 70))
        x = leer(os.path.join(self.d, r["ruta"]))
        self.assertGreater(nivel(x[F:2 * F], 300), 0.35)
        self.assertLess(nivel(x[F:2 * F], 3000), 0.01)


class DeVerdad(unittest.TestCase):
    @unittest.skipUnless(aislar.disponible(), "no está el modelo")
    def test_la_red_de_verdad_no_descoloca_ni_apaga_la_voz(self):
        """Un sonido hablado de mentira (armónicos que suben y bajan a ritmo de sílabas) con ruido: el ruido baja mucho donde no se habla y el retraso es 0."""
        t = np.arange(6 * F) / F
        silabas = np.clip(np.sin(2 * np.pi * 3.1 * t), 0, 1) * ((t > 2) & (t < 5))
        f0 = 140 + 25 * np.sin(2 * np.pi * 0.7 * t)
        voz = silabas * sum(np.sin(k * 2 * np.pi * np.cumsum(f0) / F) / k ** 1.2 for k in range(1, 22)) * 0.12
        ruido = np.random.default_rng(1).normal(0, 0.02, len(t))
        y = aislar.red().limpiar((voz + ruido).astype(np.float32))
        self.assertEqual(len(y), len(t))
        fondo = lambda x: np.sqrt(np.mean(x[int(5.3 * F):int(5.9 * F)] ** 2))
        self.assertLess(20 * np.log10(fondo(y) / fondo(ruido) + 1e-9), -15)
        a, b = np.fft.rfft(voz, 2 * len(t)), np.fft.rfft(y, 2 * len(t))
        c = np.fft.irfft(b * np.conj(a))
        k = int(np.argmax(c))
        self.assertLess(abs(k if k < len(t) else k - 2 * len(t)) / F, 0.002)


if __name__ == "__main__":
    unittest.main()
