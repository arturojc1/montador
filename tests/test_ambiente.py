"""Los ajustes que miran alrededor de cada punto (quitar neblina, claridad y resplandor) y lo que tapa una zona (desenfocar y pixelar): que hacen
lo que dicen y que la página enseña lo mismo que sale en el vídeo."""
import json
import unittest

from montador import color, corregidos
from montador.__main__ import _una_zona
from tests.test_color import NODE
from tests.test_zonas import ff, js

W, H = 192, 108


def paisaje(w=W, h=H):
    """Un valle con neblina: cielo claro arriba, un monte lavado en medio y hierba con textura abajo, con algo oscuro y algo quemado."""
    px = bytearray()
    for y in range(h):
        for x in range(w):
            v, u = y / h, x / w
            if v < 0.35:
                p = (150 + 60 * v, 180 + 40 * v, 225)
            elif v < 0.6:
                p = (150 + 14 * ((x // 9) % 2), 158 + 12 * ((x // 9) % 2), 165)
            else:
                k = 26 if (x // 4 + y // 4) % 2 else 0
                p = (70 + k, 95 + k, 50 + k)
            if 0.1 < u < 0.2 and v > 0.5:
                p = (14, 14, 18)
            if 0.7 < u < 0.8 and 0.15 < v < 0.3:
                p = (255, 250, 240)
            px += bytes(int(q) for q in p)
    return bytes(px)


def medias(px, x0, x1, y0, y1, w=W):
    n = [0, 0, 0]
    for y in range(y0, y1):
        for x in range(x0, x1):
            for c in range(3):
                n[c] += px[(y * w + x) * 3 + c]
    k = (x1 - x0) * (y1 - y0)
    return [v / k for v in n]


def con(c, px=None, w=W, h=H, **o):
    return ff(px or paisaje(w, h), w, h, "format=gbrp," + ",".join(color.filtros_foto(c, h, **o)))


class Datos(unittest.TestCase):
    def test_rangos_y_limpio(self):
        for c in ({"neblina": -1}, {"neblina": 101}, {"claridad": -101}, {"resplandor": "3"}, {"zonas": [{"forma": "circulo", "pixelar": 120}]},
                  {"desenfoque": 10}, {"zonas": [{"forma": "circulo", "neblina": 10}]}):
            self.assertIsNotNone(color.invalido(c), c)
        c = {"neblina": 40, "claridad": -20, "resplandor": 0, "zonas": [{"forma": "circulo", "desenfoque": 60}, {"forma": "rectangulo", "pixelar": 0}]}
        self.assertIsNone(color.invalido(c))
        self.assertEqual(color.limpio(c), {"neblina": 40, "claridad": -20, "zonas": [{"forma": "circulo", "desenfoque": 60}]})
        self.assertEqual(color.solo_lut(color.limpio(c)), {})
        self.assertEqual(_una_zona("circulo", "pixelar=50"), {"forma": "circulo", "pixelar": 50.0})


class EnElVideo(unittest.TestCase):
    def test_neblina(self):
        """Lo lavado coge contraste y color; lo que ya era oscuro no se hunde."""
        antes, sal = paisaje(), con({"neblina": 100})
        monte, monte2 = medias(antes, 60, 120, 40, 62), medias(sal, 60, 120, 40, 62)
        self.assertLess(sum(monte2), sum(monte) * 0.85)
        negro, negro2 = medias(antes, 25, 33, 80, 100), medias(sal, 25, 33, 80, 100)
        self.assertLess(abs(sum(negro2) - sum(negro)) / 3, 14)
        croma = lambda p: max(p) - min(p)
        self.assertGreater(croma(medias(sal, 0, 60, 5, 30)), 1.3 * croma(medias(antes, 0, 60, 5, 30)))

    def test_claridad(self):
        def textura(px):
            f = [px[(85 * W + x) * 3 + 1] for x in range(60, 180)]
            return max(f) - min(f)
        nada = textura(paisaje())
        self.assertGreater(textura(con({"claridad": 100})), nada * 1.4)
        self.assertLess(textura(con({"claridad": -100})), nada * 0.7)

    def test_resplandor(self):
        """La luz se derrama alrededor de lo quemado y no llega a lo oscuro que está lejos."""
        antes, sal = paisaje(), con({"resplandor": 100})
        self.assertGreater(medias(sal, 126, 132, 18, 30)[0], medias(antes, 126, 132, 18, 30)[0] + 4)
        self.assertAlmostEqual(medias(sal, 25, 33, 90, 105)[1], medias(antes, 25, 33, 90, 105)[1], delta=1.5)

    def test_tapar_solo_dentro(self):
        z = {"forma": "rectangulo", "x": 70, "y": 80, "ancho": 40, "alto": 30, "borde": 0}
        antes = paisaje()
        for k in ("desenfoque", "pixelar"):
            sal = con({"zonas": [{**z, k: 100}]})
            fila = lambda px, a, b: [px[(86 * W + x) * 3 + 1] for x in range(a, b)]
            self.assertLess(max(fila(sal, 120, 150)) - min(fila(sal, 120, 150)), 10, k)               # la textura ha desaparecido
            for a, b in zip(fila(sal, 40, 90), fila(antes, 40, 90)):
                self.assertAlmostEqual(a, b, delta=2)

    def test_con_todo_lo_demas_y_en_yuv(self):
        """La cadena de los clips, con dos zonas y todo a la vez: ninguna etiqueta se repite."""
        c = {"neblina": 50, "claridad": 40, "resplandor": 30, "contraste": 10, "vineta": 20, "nitidez": 20, "ruido": 10, "grano": 20,
             "zonas": [{"forma": "circulo", "desenfoque": 40, "exposicion": 1}, {"forma": "circulo", "x": 20, "pixelar": 40}]}
        self.assertEqual(len(ff(paisaje(), W, H, "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p," + ",".join(color.filtros(c, H))
                                + ",scale=in_color_matrix=bt709:in_range=tv")), W * H * 3)

    def test_igual_a_cualquier_resolucion(self):
        """La copia de 432 líneas y el original de 2160 se tienen que ver igual."""
        for c in ({"neblina": 80}, {"claridad": 70}, {"resplandor": 70}, {"zonas": [{"forma": "circulo", "desenfoque": 50}]}):
            chica, grande = con(c), None
            r = ff(paisaje(), W, H, f"scale={W * 5}:{H * 5}:flags=neighbor,format=gbrp," + ",".join(color.filtros_foto(c, H * 5)) + f",scale={W}:{H}:flags=area")
            for x0, y0 in ((10, 10), (70, 45), (130, 20), (100, 75), (22, 80)):
                for a, b in zip(medias(chica, x0, x0 + 12, y0, y0 + 12), medias(r, x0, x0 + 12, y0, y0 + 12)):
                    self.assertAlmostEqual(a, b, delta=6, msg=(c, x0, y0, grande))


@unittest.skipUnless(NODE, "sin node")
class ParidadPagina(unittest.TestCase):
    CASOS = [{"neblina": 100}, {"neblina": 40, "contraste": 20}, {"claridad": 100}, {"claridad": -80}, {"resplandor": 100},
             {"neblina": 60, "claridad": 50, "resplandor": 40, "exposicion": 0.3},
             {"zonas": [{"forma": "circulo", "desenfoque": 100}]}, {"zonas": [{"forma": "rectangulo", "borde": 10, "pixelar": 100, "exposicion": 0.5}]},
             {"zonas": [{"forma": "circulo", "invertir": True, "desenfoque": 30}]}]

    def _comparar(self, c, w, h, m, aspecto, px, sal):
        rgba = [v for i in range(0, len(px), 3) for v in (*px[i:i + 3], 255)]
        pag = js("(() => { const m = marcoImagen(D.w, D.h, D.a), px = Uint8ClampedArray.from(D.px); return Array.from(corregirImagen(px, D.w, m, D.c)); })()",
                 {"w": w, "h": h, "a": aspecto, "px": rgba, "c": c})
        dif = [abs(sal[i * 3 + q] - pag[i * 4 + q]) for i in range(w * h) for q in range(3)]
        self.assertLess(sum(dif) / len(dif), 2.4, c)          # ffmpeg corta los decimales a cada paso, y aquí va a 8 bits; los clips, a 10
        self.assertLess(sorted(dif)[int(len(dif) * 0.99)], 12, c)

    def test_como_ffmpeg(self):
        px = paisaje()
        for c in self.CASOS:
            self._comparar(c, W, H, None, None, px, con(c))

    def test_4_3_con_bandas(self):
        """Un 4:3 en su copia: las bandas negras no entran en la cuenta y se quedan negras."""
        w, h = 144, 108
        esquina = 1.0
        for c in ({"neblina": 100}, {"claridad": 80}, {"zonas": [{"forma": "circulo", "pixelar": 80}]}):
            visto = corregidos._visto(w, h, 1.1)
            px = ff(paisaje(w, h), w, h, f"pad={W}:{H}:(ow-iw)/2:0:color=black")
            sal = ff(px, W, H, f"crop={w}:{h},format=gbrp," + ",".join(color.filtros_foto(c, round(h * visto[1]), visto)) + f",pad={W}:{H}:(ow-iw)/2:0:color=black")
            self._comparar(c, W, H, None, 4 / 3, px, sal)
            self.assertEqual(max(sal[:20 * 3]), 0)
        self.assertEqual(esquina, 1.0)


if __name__ == "__main__":
    unittest.main()
