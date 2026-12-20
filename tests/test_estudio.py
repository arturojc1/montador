"""Servidor del estudio (trasladado del test_selector.py de Suiza '26 y ampliado): seguridad, Range, API de escenas,
frases, fotos y música. Proyecto sintético en un temporal (con apóstrofo y tildes en la ruta), servidor en el puerto 0.
Sin numpy ni ffmpeg."""
import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from urllib.parse import quote

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from montador import elecciones, estudio, musica  # noqa: E402
from montador.__main__ import construir_parser  # noqa: E402

CONTENIDO = bytes(range(256)) * 4          # 1024 bytes
AUDIO_APOSTROFO = "L'été à Zürich.mp3"


def cancion(nombre="Clics", dur=300.0, estribillo=108.0):
    """musica.json: 120 bpm (compás de 2 s), energía cada 0,5 s (600 puntos en 300 s)."""
    return {"cancion": nombre, "archivo": nombre + ".wav", "ruta": f"/m/{nombre}.wav", "duracion_s": dur,
            "bpm": 120.0, "bpm_alternativo": None, "pulsos": [round(k * 0.5, 4) for k in range(int(dur / 0.5) + 1)],
            "tiempos_compas": 4, "compas_s": 2.0, "fase_compas": 0, "fase_s": 0.0, "confianza": 0.9,
            "energia": [{"t": k * 0.5, "rms": 0.1 + (k % 7) / 10} for k in range(int(dur / 0.5))],
            "estribillo_s": estribillo, "estribillo_auto": estribillo, "revisar": False, "bpm_forzado": None,
            "ajustes": {}, "audio": f"audio/{nombre}.mp3"}


def video(archivo, hora, dia=1, dur=60.0):
    return {"id": os.path.splitext(archivo)[0], "archivo": archivo, "ruta": f"/originales/{archivo}",
            "carpeta": "/originales", "tipo": "video", "duracion_s": dur, "fecha": f"2026-11-{9 + dia:02d}T{hora}:00",
            "dia": dia, "problemas": [], "problemas_auto": [], "descripcion": f"clip {archivo}",
            "momentos": ["0:30 – algo"], "calidad": 4, "etiquetas": [], "proxy": None, "hoja": None}


def foto(archivo, hora, dia=2):
    return {"id": os.path.splitext(archivo)[0], "archivo": archivo, "ruta": f"/originales/{archivo}",
            "carpeta": "/originales", "tipo": "foto", "duracion_s": None, "fecha": f"2026-11-{9 + dia:02d}T{hora}:00",
            "dia": dia, "problemas": [], "problemas_auto": [], "descripcion": "", "momentos": [], "calidad": None,
            "etiquetas": [], "proxy": None, "hoja": None}


def trozo(archivo, ent, sal, estado="elegido", ancla=None, voz=False, origen="añadido"):
    return {"archivo": archivo, "entrada_s": ent, "salida_s": sal, "estado": estado, "ancla": ancla, "voz": voz,
            "origen": origen}


ENTRADAS = [video("A.MP4", "10:00"), video("B.MP4", "09:00"), video("Móvil/C.MP4", "11:00"),
            video("Z.MP4", "10:00", dia=3), foto("F1.jpg", "10:00"), foto("F2.jpg", "11:00"),
            foto("F3.jpg", "12:00"), foto("F9.jpg", "12:00", dia=3)]
FRASES = [
    {"id": "A@11", "entrada": "A", "archivo": "A.MP4", "inicio_s": 11.0, "fin_s": 13.0, "texto": "hola",
     "puntuacion": 0.8, "confianza": 0.9, "motivos": []},
    {"id": "A@40", "entrada": "A", "archivo": "A.MP4", "inicio_s": 40.0, "fin_s": 42.0, "texto": "otro segmento",
     "puntuacion": 0.7, "segmento": "otro"},
    {"id": "B@5", "entrada": "B", "archivo": "B.MP4", "inicio_s": 5.0, "fin_s": 7.0, "texto": "descartada",
     "puntuacion": 0.6, "estado": "descartada"},
    {"id": "Z@1", "entrada": "Z", "archivo": "Z.MP4", "inicio_s": 1.0, "fin_s": 3.0, "texto": "de otro día",
     "puntuacion": 0.9},
]
SEGMENTOS = [{"id": "s1", "tipo": "clips", "titulo": "Día 1", "dias": [1], "cancion": "Clics", "excluidos": []},
             {"id": "fotos", "tipo": "fotos", "titulo": "Fotos", "dias": [2], "cancion": "Clics", "excluidos": []},
             {"id": "otro", "tipo": "clips", "titulo": "Sin tramo", "dias": [3], "cancion": "Clics", "excluidos": []}]


def escribir(ruta, datos):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        raiz = os.path.join(self.tmp.name, "Viaje 'Día 1'")
        self.d = d = os.path.join(raiz, "montaje")
        self.originales = os.path.join(raiz, "originales")
        os.makedirs(self.originales)
        with open(os.path.join(self.originales, "A.MP4"), "wb") as f:
            f.write(b"ORIGINAL")
        escribir(os.path.join(d, "proyecto.json"), {"titulo": "Viaje 'Día 1'", "carpetas": [raiz],
                                                     "carpetas_musica": ["/m"], "segmentos": SEGMENTOS})
        escribir(os.path.join(d, "catalogo.json"), {"entradas": ENTRADAS})
        escribir(os.path.join(d, "musica.json"), {"canciones": [cancion(), cancion("L'été à Zürich", 200.0, None)]})
        escribir(os.path.join(d, "frases.json"), {"frases": FRASES})
        escribir(os.path.join(d, "estudio", "musica.json"), {"segmentos": {
            "s1": {"cancion": "Clics", "tramo": {"inicio_s": 100.0, "fin_s": 120.0}, "auto": True},
            "fotos": {"cancion": "Clics", "tramo": {"inicio_s": 0.0, "fin_s": 20.0}, "auto": True}}})
        for rel, datos in (("proxies/A.mp4", CONTENIDO), (".cache/proxies-240/A.mp4", CONTENIDO[:200]), ("audio/Clics.mp3", CONTENIDO), ("audio/Clics.picos", b"PICOS1" + CONTENIDO[:50]),
                           (f"audio/{AUDIO_APOSTROFO}", CONTENIDO[:100]), ("hojas/fotos_01.jpg", b"\xff\xd8jpg"),
                           ("secreto.txt", b"no")):
            os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
            with open(os.path.join(d, rel), "wb") as f:
                f.write(datos)
        escribir(os.path.join(d, "hojas", "fotos.json"),
                 {"fotos_01": [e["ruta"] for e in ENTRADAS if e["tipo"] == "foto"]})
        self.pagina = os.path.join(self.tmp.name, "pagina")
        os.makedirs(self.pagina)
        with open(os.path.join(self.pagina, "index.html"), "w") as f:
            f.write("<h1>hola</h1>")
        self.arrancar(self.pagina)

    def arrancar(self, pagina):
        self.srv = estudio.Estudio(self.d, 0, pagina)
        self.hilo = threading.Thread(target=lambda: self.srv.serve_forever(0.02), daemon=True)
        self.hilo.start()
        self.addCleanup(self._parar, self.srv, self.hilo)
        self.puerto = self.srv.server_port

    def _parar(self, srv, hilo):
        srv.shutdown()
        srv.server_close()
        hilo.join(5)

    def pedir(self, metodo, ruta, cuerpo=None, cabeceras=None, crudo=None):
        c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
        h = dict(cabeceras or {})
        if cuerpo is not None:
            crudo = json.dumps(cuerpo).encode()
            h.setdefault("Content-Type", "application/json")
        c.request(metodo, ruta, body=crudo, headers=h)
        r = c.getresponse()
        datos = r.read()
        c.close()
        return r, datos

    def api(self, metodo, ruta, cuerpo=None):
        r, d = self.pedir(metodo, ruta, cuerpo)
        self.assertEqual(r.getheader("Content-Type"), "application/json; charset=utf-8", ruta)
        return r.status, json.loads(d)

    def fichero(self, sid="s1"):
        return os.path.join(self.d, "estudio", f"{sid}.json")

    def leer(self, rel):
        with open(os.path.join(self.d, rel), encoding="utf-8") as f:
            return json.load(f)


class TestRed(Base):
    def test_escucha_solo_en_localhost(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_host_ajeno_rechazado(self):
        r, _ = self.pedir("GET", "/api/proyecto", cabeceras={"Host": "evil.example"})
        self.assertEqual(r.status, 403)
        r, _ = self.pedir("GET", "/api/proyecto", cabeceras={"Host": f"evil.example:{self.puerto}"})
        self.assertEqual(r.status, 403)
        r, _ = self.pedir("POST", "/api/segmento/s1", {"trozos": []}, {"Host": "evil.example"})
        self.assertEqual(r.status, 403)
        self.assertFalse(os.path.exists(self.fichero()))
        r, _ = self.pedir("GET", "/api/proyecto", cabeceras={"Host": f"localhost:{self.puerto}"})
        self.assertEqual(r.status, 200)

    def test_post_sin_json_rechazado(self):
        r, _ = self.pedir("POST", "/api/segmento/s1", {"trozos": []}, {"Content-Type": "text/plain"})
        self.assertEqual(r.status, 415)
        self.assertEqual(r.getheader("Connection"), "close")
        r, _ = self.pedir("POST", "/api/musica/s1", {"cancion": "Clics", "inicio_s": 0, "fin_s": 10},
                          {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(r.status, 415)
        self.assertFalse(os.path.exists(self.fichero()))
        self.assertTrue(self.leer("estudio/musica.json")["segmentos"]["s1"]["auto"])

    def test_error_temprano_en_post_cierra_la_conexion(self):
        # el cuerpo no leído no puede tomarse por la siguiente petición de la misma conexión
        c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
        c.request("POST", "/api/segmento/nada", body=b'{"trozos": []}', headers={"Content-Type": "application/json"})
        r = c.getresponse()
        r.read()
        self.assertEqual((r.status, r.getheader("Connection")), (404, "close"))
        c.close()

    def test_index_y_estaticos(self):
        r, d = self.pedir("GET", "/")
        self.assertEqual((r.status, d), (200, b"<h1>hola</h1>"))
        self.assertEqual(self.pedir("GET", "/static/index.html")[0].status, 200)
        self.assertEqual(self.pedir("GET", "/static/nada.js")[0].status, 404)

    def test_pagina_con_rutas_relativas(self):
        """index.html enlaza `estudio.css` y `estudio.js` relativos: así carga igual en la app (tauri://localhost/),
        cuyo frontendDist es estudio_web/ tal cual, sin /static/."""
        with open(os.path.join(self.pagina, "estudio.js"), "w") as f:
            f.write("1;")
        os.makedirs(os.path.join(self.pagina, "sub"))
        with open(os.path.join(self.pagina, "sub", "a.css"), "w") as f:
            f.write("a{}")
        r, d = self.pedir("GET", "/estudio.js")
        self.assertEqual((r.status, d, r.getheader("Content-Type")), (200, b"1;", "text/javascript; charset=utf-8"))
        self.assertEqual(self.pedir("GET", "/sub/a.css")[1], b"a{}")
        for ruta in ("/nada.js", "/sub", "/sub/", "/..%2fsecreto.txt", "/sub/../../secreto.txt"):
            self.assertEqual(self.pedir("GET", ruta)[0].status, 404, ruta)
        with open(os.path.join(estudio.PAGINA, "index.html"), encoding="utf-8") as f:
            pagina = f.read()
        self.assertNotIn("/static/", pagina)
        self.assertIn('href="estudio.css"', pagina)
        self.assertIn('src="estudio.js"', pagina)

    def test_fuentes_con_su_tipo(self):
        """Las fuentes de fuentes/ (las que enlaza estudio.css) se sirven con tipo de fuente."""
        os.makedirs(os.path.join(self.pagina, "fuentes"))
        for nombre, tipo in (("a.ttf", "font/ttf"), ("b.otf", "font/otf"), ("c.woff2", "font/woff2")):
            with open(os.path.join(self.pagina, "fuentes", nombre), "wb") as f:
                f.write(b"\x00\x01\x00\x00")
            for ruta in (f"/fuentes/{nombre}", f"/static/fuentes/{nombre}"):
                r, d = self.pedir("GET", ruta)
                self.assertEqual((r.status, r.getheader("Content-Type"), d), (200, tipo, b"\x00\x01\x00\x00"), ruta)

    def test_sin_pagina_404_json_limpio(self):
        self.arrancar(os.path.join(self.tmp.name, "no_existe"))
        s, d = self.api("GET", "/")
        self.assertEqual((s, d), (404, {"errores": ["no encontrado"]}))
        self.assertEqual(self.api("GET", "/api/proyecto")[0], 200)

    def test_ruta_desconocida_404(self):
        for metodo, ruta in (("GET", "/api/nada"), ("GET", "/api"), ("POST", "/api/proyecto"),
                             ("POST", "/api/segmento/s1/otra"), ("GET", "/nada")):
            r, d = self.pedir(metodo, ruta, {} if metodo == "POST" else None)
            self.assertEqual(r.status, 404, ruta)
            self.assertIn("errores", json.loads(d))

    def test_excepcion_al_cargar_datos_es_500_json(self):
        with open(os.path.join(self.d, "catalogo.json"), "w") as f:
            f.write("{roto")
        s, d = self.api("GET", "/api/segmento/s1")
        self.assertEqual(s, 500)
        self.assertTrue(d["errores"][0].startswith("error interno"))
        s, d = self.api("POST", "/api/segmento/s1", {"trozos": []})
        self.assertEqual(s, 500)
        with open(os.path.join(self.d, "proyecto.json"), "w") as f:
            f.write("{roto")
        s, d = self.api("POST", "/api/segmento/s1/vista", {"trozos": []})
        self.assertEqual(s, 500)
        self.assertEqual(self.api("GET", "/api/proyecto")[0], 500)


class TestFallo(unittest.TestCase):
    def _manejador(self, enviado):
        import io
        m = object.__new__(estudio.Manejador)
        m._enviado, m.close_connection, m.wfile = enviado, False, io.BytesIO()
        return m

    def test_no_escribe_500_tras_las_cabeceras(self):
        m = self._manejador(True)
        m._fallo(RuntimeError("a medias"))
        self.assertEqual((m.wfile.getvalue(), m.close_connection), (b"", True))
        m = self._manejador(False)
        m._fallo(BrokenPipeError())
        self.assertEqual((m.wfile.getvalue(), m.close_connection), (b"", True))


class TestFicheros(Base):
    def test_completo_con_accept_ranges(self):
        r, d = self.pedir("GET", "/proxies/A.mp4")
        self.assertEqual((r.status, d), (200, CONTENIDO))
        self.assertEqual(r.getheader("Accept-Ranges"), "bytes")
        self.assertEqual(r.getheader("Content-Type"), "video/mp4")

    def test_proxy_ligero_de_cache_con_range(self):
        r, d = self.pedir("GET", "/proxies-240/A.mp4", cabeceras={"Range": "bytes=0-9"})
        self.assertEqual((r.status, d), (206, CONTENIDO[:10]))
        r, _ = self.pedir("GET", "/.cache/proxies-240/A.mp4")
        self.assertEqual(r.status, 404)

    def test_range_parcial_206(self):
        r, d = self.pedir("GET", "/proxies/A.mp4", cabeceras={"Range": "bytes=10-19"})
        self.assertEqual(r.status, 206)
        self.assertEqual(d, CONTENIDO[10:20])
        self.assertEqual(r.getheader("Content-Range"), "bytes 10-19/1024")

    def test_range_abierto_y_sufijo(self):
        r, d = self.pedir("GET", "/proxies/A.mp4", cabeceras={"Range": "bytes=1000-"})
        self.assertEqual((r.status, d), (206, CONTENIDO[1000:]))
        r, d = self.pedir("GET", "/proxies/A.mp4", cabeceras={"Range": "bytes=-24"})
        self.assertEqual((r.status, d, r.getheader("Content-Range")), (206, CONTENIDO[-24:], "bytes 1000-1023/1024"))
        r, d = self.pedir("GET", "/proxies/A.mp4", cabeceras={"Range": "bytes=-5000"})
        self.assertEqual((r.status, d), (206, CONTENIDO))
        r, d = self.pedir("GET", "/proxies/A.mp4", cabeceras={"Range": "bytes=1000-5000"})
        self.assertEqual((r.status, r.getheader("Content-Range")), (206, "bytes 1000-1023/1024"))

    def test_range_fuera_416(self):
        for rango in ("bytes=1024-", "bytes=5000-6000", "bytes=20-10", "bytes=abc", "bytes=-", "bytes=0-1,5-6",
                      "bytes=-0"):
            r, _ = self.pedir("GET", "/proxies/A.mp4", cabeceras={"Range": rango})
            self.assertEqual(r.status, 416, rango)
            self.assertEqual(r.getheader("Content-Range"), "bytes */1024")

    def test_fichero_vacio_con_range_416(self):
        open(os.path.join(self.d, "proxies", "vacio.mp4"), "wb").close()
        r, d = self.pedir("GET", "/proxies/vacio.mp4")
        self.assertEqual((r.status, d), (200, b""))
        for rango in ("bytes=-5", "bytes=0-", "bytes=0-10"):
            r, _ = self.pedir("GET", "/proxies/vacio.mp4", cabeceras={"Range": rango})
            self.assertEqual((r.status, r.getheader("Content-Range")), (416, "bytes */0"), rango)

    def test_audio_con_range(self):
        r, d = self.pedir("GET", "/audio/Clics.mp3")
        self.assertEqual((r.status, d, r.getheader("Content-Type")), (200, CONTENIDO, "audio/mpeg"))
        self.assertEqual(r.getheader("Accept-Ranges"), "bytes")
        r, d = self.pedir("GET", "/audio/Clics.mp3", cabeceras={"Range": "bytes=512-"})
        self.assertEqual((r.status, d, r.getheader("Content-Range")), (206, CONTENIDO[512:], "bytes 512-1023/1024"))
        r, _ = self.pedir("GET", "/audio/Clics.mp3", cabeceras={"Range": "bytes=2000-"})
        self.assertEqual(r.status, 416)
        self.assertEqual(self.pedir("GET", "/audio/Clics.wav")[0].status, 404)

    def test_picos_se_sirven_como_binario(self):
        r, d = self.pedir("GET", "/audio/Clics.picos")
        self.assertEqual((r.status, d[:6], r.getheader("Content-Type")), (200, b"PICOS1", "application/octet-stream"))
        r, d = self.pedir("GET", "/audio/Clics.picos", cabeceras={"Range": "bytes=6-9"})
        self.assertEqual((r.status, len(d)), (206, 4))
        self.assertEqual(self.pedir("GET", "/audio/NoHay.picos")[0].status, 404)
        self.assertEqual(self.pedir("GET", "/hojas/fotos_01.picos")[0].status, 404)

    def test_api_picos_genera_y_valida(self):
        import subprocess
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=1", "-c:a", "libmp3lame",
                        os.path.join(self.d, "audio", "Tono.mp3")], check=True, capture_output=True, stdin=subprocess.DEVNULL)
        q = quote("audio/Tono.mp3", safe="")
        r, d = self.pedir("GET", f"/api/picos?audio={q}")
        self.assertEqual((r.status, json.loads(d)), (200, {"picos": "audio/Tono.picos"}))
        r, d = self.pedir("GET", "/audio/Tono.picos")
        self.assertEqual((r.status, d[:6]), (200, b"PICOS1"))
        self.assertEqual(self.pedir("GET", "/api/picos?audio=..%2Fsecreto.txt")[0].status, 404)
        self.assertEqual(self.pedir("GET", "/api/picos")[0].status, 404)

    def test_ruta_con_apostrofo(self):
        # el proyecto está en «Viaje 'Día 1'/montaje» y el audio se llama «L'été à Zürich.mp3»
        ruta = "/audio/" + quote(AUDIO_APOSTROFO)
        r, d = self.pedir("GET", ruta, cabeceras={"Range": "bytes=0-9"})
        self.assertEqual((r.status, d), (206, CONTENIDO[:10]))
        r, d = self.pedir("GET", "/audio/" + quote(AUDIO_APOSTROFO, safe="'"))
        self.assertEqual((r.status, d), (200, CONTENIDO[:100]))
        s, m = self.api("GET", "/api/musica")
        self.assertEqual(s, 200)
        self.assertEqual(m["canciones"][1]["audio"], f"audio/{AUDIO_APOSTROFO}")
        s, p = self.api("GET", "/api/proyecto")
        self.assertEqual(p["titulo"], "Viaje 'Día 1'")
        s, d = self.api("POST", "/api/musica/s1", {"cancion": "L'été à Zürich", "inicio_s": 0.0, "fin_s": 20.0})
        self.assertEqual((s, d["cancion"]), (200, "L'été à Zürich"))

    def test_hojas_solo_jpg(self):
        r, d = self.pedir("GET", "/hojas/fotos_01.jpg")
        self.assertEqual((r.status, r.getheader("Content-Type"), d), (200, "image/jpeg", b"\xff\xd8jpg"))
        self.assertEqual(self.pedir("GET", "/hojas/fotos.json")[0].status, 404)

    def test_ruta_con_puntos_rechazada(self):
        for ruta in ("/proxies/../secreto.txt", "/proxies/%2e%2e/secreto.txt", "/proxies/%2E%2E%2Fsecreto.txt",
                     "/static/../secreto.txt", "/static/%2e%2e/secreto.txt", "/proxies//etc/passwd",
                     "/proxies/..%5csecreto.txt", "/proxies/./A.mp4", "/static//etc/passwd", "/proxies/%00A.mp4",
                     "/audio/..%2F..%2Foriginales%2FA.MP4", "/audio/%2e%2e/proyecto.json",
                     "/hojas/..%2f..%2fsecreto.txt", "/proxies/%2Fetc%2Fpasswd", "//etc/passwd"):
            r, _ = self.pedir("GET", ruta)
            self.assertIn(r.status, (403, 404), ruta)

    def test_solo_su_extension_y_solo_dentro(self):
        self.assertEqual(self.pedir("GET", "/proxies/")[0].status, 404)
        self.assertEqual(self.pedir("GET", "/proxies/noexiste.mp4")[0].status, 404)
        with open(os.path.join(self.d, "proxies", "x.txt"), "w") as f:
            f.write("x")
        self.assertEqual(self.pedir("GET", "/proxies/x.txt")[0].status, 404)
        os.symlink(os.path.join(self.d, "secreto.txt"), os.path.join(self.d, "proxies", "enlace.mp4"))
        self.assertEqual(self.pedir("GET", "/proxies/enlace.mp4")[0].status, 404)
        os.symlink(os.path.join(self.originales, "A.MP4"), os.path.join(self.d, "audio", "orig.mp3"))
        self.assertEqual(self.pedir("GET", "/audio/orig.mp3")[0].status, 404)

    def test_originales_y_datos_no_se_sirven(self):
        for ruta in ("/originales/A.MP4", "/../originales/A.MP4", "/proyecto.json", "/catalogo.json",
                     "/estudio/s1.json", "/secreto.txt", "/montador/estudio.py", "/proxies/A.MP4",
                     "/" + quote(os.path.join(self.originales, "A.MP4"))):
            self.assertEqual(self.pedir("GET", ruta)[0].status, 404, ruta)


class TestProyecto(Base):
    def test_proyecto(self):
        elecciones.guardar(self.d, "s1", [trozo("A.MP4", 10.0, 18.0)], voces=[])
        s, d = self.api("GET", "/api/proyecto")
        self.assertEqual(s, 200)
        self.assertEqual(d["titulo"], "Viaje 'Día 1'")
        self.assertEqual(d["segmentos"], [
            {"id": "s1", "tipo": "clips", "titulo": "Día 1", "cancion": "Clics", "auto": True,
             "tramo": {"inicio_s": 100.0, "fin_s": 120.0}, "duracion_s": 20.0, "guardado": True},
            {"id": "fotos", "tipo": "fotos", "titulo": "Fotos", "cancion": "Clics", "auto": True,
             "tramo": {"inicio_s": 0.0, "fin_s": 20.0}, "duracion_s": 20.0, "guardado": False},
            {"id": "otro", "tipo": "clips", "titulo": "Sin tramo", "cancion": "Clics", "auto": None,
             "tramo": None, "duracion_s": None, "guardado": False}])


class TestEditarHttp(Base):
    def test_post_editar_pasa_el_cuerpo_y_relaya_el_400(self):
        te_ = [trozo("A.MP4", 10.0, 18.0)]
        escribir(self.fichero(), {"segmento": "s1", "trozos": te_})
        estado, r = self.api("POST", "/api/editar", {"accion": "voz", "refs": ["s1/A.MP4@10.0"], "on": True})
        self.assertEqual(estado, 200, r)
        self.assertIs(self.leer("estudio/s1.json")["trozos"][0]["voz"], True)
        estado, r = self.api("POST", "/api/editar", {"accion": "volar", "refs": ["s1/A.MP4@10.0"]})
        self.assertEqual(estado, 400)
        self.assertIn("volar", r["errores"][0])
        estado, r = self.api("GET", "/api/previa")
        self.assertEqual((estado, r), (200, {"al_dia": False, "previa": None}))


class TestEscenas(Base):
    def test_segmento_desconocido_404(self):
        for metodo, ruta, cuerpo in (("GET", "/api/segmento/nada", None), ("GET", "/api/catalogo/nada", None),
                                     ("GET", "/api/fotos/nada", None), ("GET", "/api/frases?segmento=nada", None),
                                     ("POST", "/api/segmento/nada", {"trozos": []}),
                                     ("POST", "/api/segmento/nada/vista", {"trozos": []}),
                                     ("POST", "/api/fotos/nada", {"fotos": []}),
                                     ("POST", "/api/musica/nada", {"cancion": "Clics", "inicio_s": 0, "fin_s": 8})):
            s, d = self.api(metodo, ruta, cuerpo)
            self.assertEqual((s, d), (404, {"errores": ["segmento desconocido"]}), ruta)
        self.assertFalse(os.path.exists(self.fichero("nada")))
        self.assertNotIn("nada", self.leer("estudio/musica.json")["segmentos"])

    def test_segmento_de_otro_tipo_404(self):
        for metodo, ruta, cuerpo in (("GET", "/api/segmento/fotos", None),
                                     ("POST", "/api/segmento/fotos", {"trozos": []}),
                                     ("POST", "/api/segmento/fotos/vista", {"trozos": []}),
                                     ("GET", "/api/fotos/s1", None), ("POST", "/api/fotos/s1", {"fotos": []})):
            self.assertEqual(self.api(metodo, ruta, cuerpo)[0], 404, ruta)
        self.assertFalse(os.path.exists(self.fichero("fotos")))
        self.assertFalse(os.path.exists(self.fichero("s1")))

    def test_segmento_sin_guardar_con_tramo_y_voces(self):
        s, d = self.api("GET", "/api/segmento/s1")
        self.assertEqual(s, 200)
        self.assertEqual((d["guardado"], d["trozos"], d["tramo_error"]), (False, [], None))
        self.assertEqual((d["inicio_s"], d["fin_s"], d["estribillo_s"], d["cancion"], d["audio"]),
                         (100.0, 120.0, 108.0, "Clics", "audio/Clics.mp3"))
        self.assertEqual(d["pulsos"], [round(0.5 * k, 4) for k in range(41)])
        self.assertEqual((d["tiempos_compas"], d["compas_s"]), (4, 2.0))
        # solo las frases no descartadas de los clips del segmento y no asignadas a otro
        self.assertEqual(d["voces"], [{"id": "A@11", "archivo": "A.MP4", "inicio_s": 11.0, "fin_s": 13.0,
                                       "texto": "hola", "desde_s": round(11.0 - elecciones.LEAD_VOZ, 3),
                                       "hasta_s": round(13.0 + elecciones.COLA_VOZ, 3)}])

    def test_segmento_sin_tramo_no_rompe(self):
        s, d = self.api("GET", "/api/segmento/otro")
        self.assertEqual(s, 200)
        self.assertIn("tramo de música", d["tramo_error"])
        self.assertIsNone(d["pulsos"])
        s, d = self.api("POST", "/api/segmento/otro/vista", {"trozos": [trozo("Z.MP4", 10.0, 18.0)]})
        self.assertEqual((s, d["tomas"]), (200, []))
        self.assertIn("tramo de música", d["errores"][0])
        s, d = self.api("POST", "/api/segmento/otro", {"trozos": [trozo("Z.MP4", 10.0, 18.0)]})
        self.assertEqual(s, 400)
        self.assertFalse(os.path.exists(self.fichero("otro")))

    def test_guardar_dos_veces_sin_duplicar(self):
        trozos = [trozo("A.MP4", 10.0, 14.0), trozo("B.MP4", 20.0, 28.0, "descartado"),
                  trozo("A.MP4", 30.0, 36.0, "propuesto", origen="catalogo")]
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": trozos})[0], 200)
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": trozos})[0], 200)
        s, d = self.api("GET", "/api/segmento/s1")
        self.assertTrue(d["guardado"])
        self.assertEqual([{k: t[k] for k in elecciones.CAMPOS} for t in d["trozos"]], trozos)
        self.assertEqual(elecciones.cargar(self.d, "s1"), trozos)
        self.assertEqual(sorted(f for f in os.listdir(os.path.join(self.d, "estudio")) if f != ".cerrojo"), ["musica.json", "s1.json"])

    def test_comentario_se_guarda_y_vuelve(self):
        a = dict(trozo("A.MP4", 10.0, 14.0), comentario="  mejor más corto  ")
        b = dict(trozo("B.MP4", 20.0, 28.0, "descartado"), comentario="   ")
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": [a, b]})[0], 200)
        guardados = elecciones.cargar(self.d, "s1")
        self.assertEqual(guardados[0]["comentario"], "mejor más corto")
        self.assertNotIn("comentario", guardados[1])          # vacío: no se guarda
        _, d = self.api("GET", "/api/segmento/s1")
        self.assertEqual(d["trozos"][0]["comentario"], "mejor más corto")

    def test_comentario_no_valido_se_niega(self):
        for malo in (12, "x" * (elecciones.MAX_COMENTARIO + 1)):
            s, d = self.api("POST", "/api/segmento/s1", {"trozos": [dict(trozo("A.MP4", 10.0, 14.0), comentario=malo)]})
            self.assertEqual(s, 400)
            self.assertIn("comentario", d["errores"][0])
        self.assertFalse(os.path.exists(self.fichero("s1")))

    def test_guardar_acepta_campos_de_pantalla_y_no_los_guarda(self):
        trozos = [trozo("A.MP4", 25.0, 33.0), trozo("Móvil/C.MP4", 1.0, 9.0, "propuesto")]
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": trozos})[0], 200)
        _, d = self.api("GET", "/api/segmento/s1")
        por = {t["archivo"]: t for t in d["trozos"]}
        self.assertEqual((por["A.MP4"]["proxy"], por["A.MP4"]["momento"], por["A.MP4"]["en_catalogo"]),
                         ("proxies/A.mp4", "0:30 – algo", True))
        self.assertIsNone(por["Móvil/C.MP4"]["proxy"])
        for k in ("descripcion", "momento", "dia", "fecha", "proxy", "duracion_clip_s", "en_catalogo", "texto"):
            self.assertIn(k, por["A.MP4"])
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": d["trozos"]})[0], 200)
        for t in elecciones.cargar(self.d, "s1"):
            self.assertEqual(set(t), set(elecciones.CAMPOS))

    def test_trozo_guardado_fuera_del_catalogo_no_rompe(self):
        elecciones.guardar(self.d, "s1", [trozo("FUERA.MP4", 1.0, 9.0)], voces=[])
        s, d = self.api("GET", "/api/segmento/s1")
        self.assertEqual(s, 200)
        self.assertFalse(d["trozos"][0]["en_catalogo"])
        self.assertIsNone(d["trozos"][0]["proxy"])

    def test_trozo_de_voz_trae_su_texto(self):
        trozos = [trozo("A.MP4", 10.0, 18.0, voz=True, origen="frase")]
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": trozos})[0], 200)
        _, d = self.api("GET", "/api/segmento/s1")
        self.assertEqual(d["trozos"][0]["texto"], "hola")

    def test_guardar_dos_estribillos_400(self):
        trozos = [trozo("A.MP4", 10.0, 18.0, ancla="estribillo"), trozo("B.MP4", 20.0, 28.0, ancla="estribillo")]
        s, d = self.api("POST", "/api/segmento/s1", {"trozos": trozos})
        self.assertEqual(s, 400)
        self.assertTrue(any("estribillo" in e for e in d["errores"]))
        self.assertFalse(os.path.exists(self.fichero()))

    def test_voz_que_corta_la_frase_se_guarda(self):
        s, d = self.api("POST", "/api/segmento/s1", {"trozos": [trozo("A.MP4", 12.0, 20.0, voz=True)]})
        self.assertEqual(s, 200, d)

    def test_cuerpo_invalido_400(self):
        for crudo in (b"{no json", b"[]", b"\xff\xfe", b'"x"'):
            r, d = self.pedir("POST", "/api/segmento/s1", crudo=crudo, cabeceras={"Content-Type": "application/json"})
            self.assertEqual(r.status, 400, crudo)
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"otro": 1})[0], 400)
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": "x"})[0], 400)
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": [{"archivo": "A.MP4"}]})[0], 400)
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": [trozo("../x", 1.0, 9.0)]})[0], 400)
        self.assertFalse(os.path.exists(self.fichero()))

    def test_sin_content_length_411_y_grande_413(self):
        c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
        c.putrequest("POST", "/api/segmento/s1")
        c.putheader("Content-Type", "application/json")
        c.endheaders()
        r = c.getresponse()
        r.read()
        c.close()
        self.assertEqual(r.status, 411)
        r, _ = self.pedir("POST", "/api/segmento/s1", crudo=b"{}",
                          cabeceras={"Content-Type": "application/json", "Content-Length": str(10 ** 9)})
        self.assertEqual(r.status, 413)

    def test_vista_no_escribe_fichero(self):
        trozos = [trozo("A.MP4", 10.0, 18.0), trozo("B.MP4", 20.0, 28.0)]
        s, d = self.api("POST", "/api/segmento/s1/vista", {"trozos": trozos})
        self.assertEqual(s, 200)
        self.assertEqual(d["errores"], [])
        self.assertEqual(len(d["tomas"]), 2)
        self.assertEqual([t["t_segmento_s"] for t in d["tomas"]], [0.0, 8.0])     # B (09:00) antes que A
        self.assertIn("avisos", d)
        self.assertEqual(d["falta_s"], 4.0)
        self.assertFalse(os.path.exists(self.fichero()))

    def test_trozos_con_tipos_raros_nunca_500(self):
        for cambio in ({"ancla": {}}, {"estado": ["x"]}, {"origen": {}}, {"archivo": ["A.MP4"]}, {"voz": "sí"},
                       {"entrada_s": None}, {"salida_s": {}}, {"ancla": ["estribillo"]}):
            t = dict(trozo("A.MP4", 10.0, 18.0), **cambio)
            s, d = self.api("POST", "/api/segmento/s1/vista", {"trozos": [t]})
            self.assertEqual((s, d["tomas"]), (200, []), cambio)
            self.assertTrue(d["errores"], cambio)
            s, d = self.api("POST", "/api/segmento/s1", {"trozos": [t, t]})
            self.assertEqual(s, 400, cambio)
        self.assertFalse(os.path.exists(self.fichero()))

    def test_nan_e_infinito_rechazados(self):
        for crudo in (b'{"trozos": [{"archivo": "A.MP4", "entrada_s": NaN, "salida_s": 18, "estado": "elegido", '
                      b'"ancla": null, "voz": false, "origen": "propuesta"}]}',
                      b'{"trozos": [{"archivo": "A.MP4", "entrada_s": 10, "salida_s": Infinity, "estado": "elegido", '
                      b'"ancla": null, "voz": false, "origen": "propuesta"}]}'):
            for ruta in ("/api/segmento/s1", "/api/segmento/s1/vista"):
                r, d = self.pedir("POST", ruta, crudo=crudo, cabeceras={"Content-Type": "application/json"})
                self.assertEqual(r.status, 400, ruta)
        r, _ = self.pedir("POST", "/api/musica/s1", crudo=b'{"cancion": "Clics", "inicio_s": 0, "fin_s": -Infinity}',
                          cabeceras={"Content-Type": "application/json"})
        self.assertEqual(r.status, 400)
        self.assertFalse(os.path.exists(self.fichero()))
        self.assertTrue(self.leer("estudio/musica.json")["segmentos"]["s1"]["auto"])
        # y si llegara un número no finito por otro camino, validar lo para
        self.assertTrue(elecciones.validar([trozo("A.MP4", 10.0, float("inf"))], {"pulsos": [0, 1], "inicio_s": 0}))

    def test_vista_error_de_componer_es_lista_no_500(self):
        s, d = self.api("POST", "/api/segmento/s1/vista", {"trozos": [trozo("NO.MP4", 10.0, 18.0)]})
        self.assertEqual((s, d["tomas"]), (200, []))
        self.assertTrue(any("NO.MP4" in e for e in d["errores"]))
        s, d = self.api("POST", "/api/segmento/s1/vista",
                        {"trozos": [trozo("A.MP4", 10.0, 18.0, ancla="estribillo"),
                                    trozo("B.MP4", 1, 9, ancla="estribillo")]})
        self.assertEqual(s, 200)
        self.assertTrue(d["errores"])
        s, d = self.api("POST", "/api/segmento/s1/vista", {"trozos": [1, "x", None]})
        self.assertEqual(s, 200)
        self.assertTrue(d["errores"])

    def test_catalogo_del_segmento(self):
        s, d = self.api("GET", "/api/catalogo/s1")
        self.assertEqual(s, 200)
        self.assertEqual([c["archivo"] for c in d], ["B.MP4", "A.MP4", "Móvil/C.MP4"])     # Z.MP4 es de otro día
        self.assertEqual({c["archivo"]: c["proxy"] for c in d},
                         {"A.MP4": "proxies/A.mp4", "B.MP4": None, "Móvil/C.MP4": None})
        self.assertNotIn("ruta", d[0])
        s, d = self.api("GET", "/api/catalogo/fotos")
        self.assertEqual([c["archivo"] for c in d], ["F1.jpg", "F2.jpg", "F3.jpg"])
        self.assertEqual((d[1]["hoja"], d[1]["celda"]), ("hojas/fotos_01.jpg",
                                                         {"col": 1, "fila": 0, "cols": 4, "filas": 3}))


class TestFrases(Base):
    def test_frases_del_segmento_con_estado(self):
        s, d = self.api("GET", "/api/frases?segmento=s1")
        self.assertEqual(s, 200)
        por = {f["id"]: f for f in d["frases"]}
        self.assertEqual(sorted(por), ["A@11", "B@5"])      # ni la de otro segmento ni la de otro día
        self.assertEqual((por["B@5"]["estado"], por["A@11"]["estado"]), ("descartada", "propuesta"))
        self.assertEqual((por["A@11"]["en_trozo_elegido"], por["A@11"]["sugerida"], por["A@11"]["proxy"]),
                         (False, True, "proxies/A.mp4"))
        trozos = [trozo("A.MP4", 10.0, 18.0, voz=True, origen="frase")]
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": trozos})[0], 200)
        _, d = self.api("GET", "/api/frases?segmento=s1")
        por = {f["id"]: f for f in d["frases"]}
        self.assertEqual((por["A@11"]["en_trozo_elegido"], por["A@11"]["en_escena"], por["B@5"]["en_trozo_elegido"]),
                         (True, True, False))
        _, d = self.api("GET", "/api/frases?segmento=otro")
        self.assertEqual([f["id"] for f in d["frases"]], ["Z@1"])   # A@40 es de «otro», pero A.MP4 es del día 1

    def test_frases_tambien_de_los_clips_de_sus_trozos(self):
        # «otro» es del día 3; un trozo suyo de A.MP4 (día 1) trae la frase de A asignada a «otro»
        escribir(self.fichero("otro"), {"segmento": "otro", "trozos": [trozo("A.MP4", 38.0, 46.0, voz=True)]})
        _, d = self.api("GET", "/api/frases?segmento=otro")
        self.assertEqual([f["id"] for f in d["frases"]], ["A@11", "A@40", "Z@1"])    # A@11 no tiene segmento
        _, d = self.api("GET", "/api/segmento/otro")
        self.assertEqual([v["id"] for v in d["voces"]], ["A@11", "A@40", "Z@1"])

    def test_estudio_editado_a_mano_y_roto_da_409(self):
        for contenido in ('{"trozos": [1]}', '{"trozos": [{"archivo": ["x"], "entrada_s": 1, "salida_s": 2}]}',
                          '{"trozos": "x"}', '[]', '{roto', '{"fotos": []}'):
            with open(self.fichero(), "w", encoding="utf-8") as f:
                f.write(contenido)
            for ruta in ("/api/frases?segmento=s1", "/api/segmento/s1"):
                s, d = self.api("GET", ruta)
                self.assertEqual(s, 409, (contenido, ruta))
                self.assertIn("estudio/s1.json", d["errores"][0])
            s, d = self.api("POST", "/api/musica/s1", {"cancion": "Clics", "inicio_s": 0, "fin_s": 20})
            self.assertEqual(s, 200, contenido)
            self.assertIn("estudio/s1.json", d["avisos"][0])
        with open(self.fichero("fotos"), "w", encoding="utf-8") as f:
            f.write('{"trozos": []}')
        self.assertEqual(self.api("GET", "/api/fotos/fotos")[0], 409)

    def test_descartar_una_frase_persiste(self):
        s, d = self.api("POST", "/api/frases/A@11", {"estado": "descartada"})
        self.assertEqual((s, d["frase"]["estado"]), (200, "descartada"))
        _, d = self.api("GET", "/api/frases?segmento=s1")
        self.assertEqual({f["id"]: f["estado"] for f in d["frases"]}["A@11"], "descartada")
        self.assertEqual({f["id"]: f.get("estado") for f in self.leer("frases.json")["frases"]}["A@11"], "descartada")
        _, d = self.api("GET", "/api/segmento/s1")
        self.assertEqual(d["voces"], [])                        # ya no cuenta como voz
        # un trozo con voz que la cortaría ya se puede guardar
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": [trozo("A.MP4", 12.0, 20.0, voz=True)]})[0],
                         200)
        self.assertEqual(self.api("POST", "/api/frases/A@11", {"estado": "elegida"})[0], 200)
        self.assertEqual(self.api("GET", "/api/frases?segmento=s1")[1]["frases"][0]["estado"], "elegida")

    def test_recortar_el_final_de_una_frase_permite_guardar(self):
        escribir(os.path.join(self.d, "frases.json"), {"frases": [
            {"id": "B@10", "entrada": "B", "archivo": "B.MP4", "inicio_s": 10.0, "fin_s": 14.0,
             "texto": "hola y una palabra suelta", "puntuacion": 0.8}]})
        voz = {"trozos": [trozo("B.MP4", 9.5, 13.6, voz=True, origen="frase")]}
        s, d = self.api("POST", "/api/frases/B@10", {"fin_s": 13.0})
        self.assertEqual(s, 200, d)
        self.assertEqual((d["frase"]["inicio_s"], d["frase"]["fin_s"], d["frase"]["fin_auto_s"]), (10.0, 13.0, 14.0))
        s, d = self.api("POST", "/api/segmento/s1", voz)
        self.assertEqual(s, 200, d)
        self.assertEqual(self.api("POST", "/api/segmento/s1/vista", voz)[1]["errores"], [])
        f = self.leer("frases.json")["frases"][0]
        self.assertEqual((f["inicio_autor_s"], f["fin_autor_s"]), (10.0, 13.0))
        _, d = self.api("GET", "/api/frases?segmento=s1")
        self.assertEqual((d["frases"][0]["fin_s"], d["frases"][0]["ajustada"]), (13.0, True))

    def test_frase_no_valida(self):
        for cuerpo in ({"estado": "otra"}, {"estado": None}, {"inicio_s": 13.0}, {"fin_s": 61.0},
                       {"inicio_s": -1}, {"fin_s": "13"}, {}, {"nota": "x"}, {"inicio_s": 5, "fin_s": 5}):
            s, _ = self.api("POST", "/api/frases/A@11", cuerpo)
            self.assertEqual(s, 400, cuerpo)
        self.assertEqual(self.leer("frases.json")["frases"], FRASES)
        self.assertEqual(self.api("POST", "/api/frases/NADA@1", {"estado": "descartada"}),
                         (404, {"errores": ["frase desconocida"]}))
        r, _ = self.pedir("POST", "/api/frases/A@11", crudo=b'{"inicio_s": NaN}',
                          cabeceras={"Content-Type": "application/json"})
        self.assertEqual(r.status, 400)

    def test_frases_sin_segmento_400(self):
        self.assertEqual(self.api("GET", "/api/frases")[0], 400)


class TestMaterial(Base):
    def test_ruta_material_llama_a_la_op_con_el_segmento(self):
        llamadas = []
        self.srv.api.llamar = lambda op, args: (llamadas.append((op, args)) or (200, [{"archivo": "A.MP4"}]))
        self.assertEqual(self.api("GET", "/api/material?sid=s1"), (200, [{"archivo": "A.MP4"}]))
        self.assertEqual(llamadas, [("material", {"sid": "s1"})])

    def test_ruta_material_sin_segmento_pasa_sid_vacio(self):
        llamadas = []
        self.srv.api.llamar = lambda op, args: (llamadas.append((op, args)) or (400, {"errores": ["falta sid"]}))
        self.assertEqual(self.api("GET", "/api/material")[0], 400)
        self.assertEqual(llamadas, [("material", {"sid": None})])


class TestFotos(Base):
    def test_fotos_sin_guardar(self):
        s, d = self.api("GET", "/api/fotos/fotos")
        self.assertEqual(s, 200)
        self.assertEqual((d["fotos"], d["final"], d["compases_por_foto"], d["guardado"]), ([], None, 2, False))
        self.assertEqual([c["archivo"] for c in d["candidatas"]], ["F1.jpg", "F2.jpg", "F3.jpg"])
        self.assertEqual((d["compases_tramo"], d["compas_s"], d["cancion"]), (10, 2.0, "Clics"))

    def test_guardar_fotos_y_releer(self):
        cuerpo = {"fotos": ["F3.jpg", "F1.jpg"], "final": "F1.jpg", "compases_por_foto": 3}
        s, d = self.api("POST", "/api/fotos/fotos", cuerpo)
        self.assertEqual(s, 200, d)
        self.assertEqual(self.api("POST", "/api/fotos/fotos", cuerpo)[0], 200)
        _, d = self.api("GET", "/api/fotos/fotos")
        self.assertEqual((d["fotos"], d["final"], d["compases_por_foto"], d["guardado"]),
                         (["F3.jpg", "F1.jpg"], "F1.jpg", 3, True))
        self.assertEqual(self.leer("estudio/fotos.json"), dict(cuerpo, segmento="fotos"))

    def test_fotos_final_fuera_de_la_lista_400(self):
        s, d = self.api("POST", "/api/fotos/fotos", {"fotos": ["F1.jpg", "F2.jpg"], "final": "F3.jpg",
                                                     "compases_por_foto": 2})
        self.assertEqual(s, 400)
        self.assertTrue(any("final" in e for e in d["errores"]))
        self.assertFalse(os.path.exists(self.fichero("fotos")))

    def test_fotos_repetidas_o_no_validas_400(self):
        for cuerpo in ({"fotos": ["F1.jpg", "F1.jpg"], "final": "F1.jpg", "compases_por_foto": 2},
                       {"fotos": ["NO.jpg"], "final": "NO.jpg", "compases_por_foto": 2},
                       {"fotos": ["A.MP4"], "final": "A.MP4", "compases_por_foto": 2},
                       {"fotos": ["F1.jpg"], "final": "F1.jpg", "compases_por_foto": 0},
                       {"fotos": ["../F1.jpg"], "final": "../F1.jpg", "compases_por_foto": 2},
                       {"fotos": "F1.jpg"}):
            s, _ = self.api("POST", "/api/fotos/fotos", cuerpo)
            self.assertEqual(s, 400, cuerpo)
        self.assertFalse(os.path.exists(self.fichero("fotos")))

    def test_linea_de_tiempo(self):
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": [trozo("A.MP4", 10.0, 30.0)]})[0], 200)
        s, d = self.api("GET", "/api/linea")
        self.assertEqual(s, 200, d)
        segs = {x["id"]: x for x in d["segmentos"]}
        s1 = segs["s1"]
        self.assertEqual((s1["tipo"], s1["inicio_s"], s1["apertura_s"]), ("clips", 0.0, 0.0))
        self.assertTrue(s1["tomas"] and all("proxy" in t and "t_segmento_s" in t for t in s1["tomas"]))
        self.assertEqual(s1["musica"]["desde_s"], 100.0)
        # los segmentos van seguidos en la línea y la duración total es su suma
        inicio = 0.0
        for x in d["segmentos"]:
            self.assertAlmostEqual(x["inicio_s"], inicio, places=3)
            inicio += x["duracion_s"]
        self.assertAlmostEqual(d["duracion_s"], inicio, places=3)

    def test_linea_calcula_una_vez_por_segmento(self):
        from unittest import mock
        from montador import elecciones as el
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": [trozo("A.MP4", 10.0, 30.0)]})[0], 200)
        componer, tramos = [], []
        orig_c, orig_t = el.componer, el.tramo_del_segmento
        with mock.patch.object(el, "componer", lambda *a, **k: componer.append(1) or orig_c(*a, **k)), \
                mock.patch.object(el, "tramo_del_segmento", lambda d, sid, **k: tramos.append(sid) or orig_t(d, sid, **k)):
            s, d = self.api("GET", "/api/linea")
        self.assertEqual(s, 200, d)
        clips = [x for x in d["segmentos"] if x["tipo"] == "clips" and x["tomas"]]
        self.assertTrue(clips)
        self.assertEqual(len(componer), len(clips))
        self.assertEqual(len(tramos), len(set(tramos)))      # el tramo de cada segmento, una sola vez

    def test_linea_lleva_comentario_y_compases_por_foto(self):
        t = trozo("A.MP4", 10.0, 30.0)
        t["comentario"] = "mejor más corto"
        self.assertEqual(self.api("POST", "/api/segmento/s1", {"trozos": [t]})[0], 200)
        self.assertEqual(self.api("POST", "/api/fotos/fotos", {"fotos": ["F1.jpg"], "final": "F1.jpg", "compases_por_foto": 3})[0], 200)
        _, d = self.api("GET", "/api/linea")
        segs = {x["id"]: x for x in d["segmentos"]}
        self.assertEqual(segs["s1"]["tomas"][0]["comentario"], "mejor más corto")
        self.assertEqual(segs["fotos"]["compases_por_foto"], 3)

    def test_giros_se_guardan_y_vuelven(self):
        cuerpo = {"fotos": ["F1.jpg"], "final": "F1.jpg", "compases_por_foto": 2,
                  "giros": {"F1.jpg": 90, "F2.jpg": 270, "F3.jpg": 0}}
        self.assertEqual(self.api("POST", "/api/fotos/fotos", cuerpo)[0], 200)
        self.assertEqual(self.leer("estudio/fotos.json")["giros"], {"F1.jpg": 90, "F2.jpg": 270})   # sin los 0
        _, d = self.api("GET", "/api/fotos/fotos")
        self.assertEqual(d["giros"], {"F1.jpg": 90, "F2.jpg": 270})
        cuerpo["giros"] = {}
        self.assertEqual(self.api("POST", "/api/fotos/fotos", cuerpo)[0], 200)
        self.assertNotIn("giros", self.leer("estudio/fotos.json"))

    def test_giros_no_validos_400(self):
        for giros in ({"F1.jpg": 45}, {"F1.jpg": "90"}, {"../F1.jpg": 90}, [90], {"F1.jpg": True}):
            s, _ = self.api("POST", "/api/fotos/fotos", {"fotos": ["F1.jpg"], "final": "F1.jpg",
                                                         "compases_por_foto": 2, "giros": giros})
            self.assertEqual(s, 400, giros)
        self.assertFalse(os.path.exists(self.fichero("fotos")))

    def test_giro_en_el_plan_y_en_el_render(self):
        from montador import fotos as mf
        t = {"pulsos": [0.5 * k for k in range(41)], "tiempos_compas": 4, "inicio_s": 0.0, "fin_s": 20.0}
        pl = mf.plan({"fotos": ["F1.jpg", "F2.jpg"], "final": "F2.jpg", "compases_por_foto": 2,
                      "giros": {"F1.jpg": 90}}, t, ENTRADAS)
        self.assertEqual([f.get("giro") for f in pl["fotos"]], [90, None])
        self.assertIn("transpose=1,scale=", mf.cadena_foto(0, 10, 960, 540, 1, giro=90))
        self.assertIn("transpose=2,scale=", mf.cadena_foto(0, 10, 960, 540, 1, giro=270))
        self.assertIn("]scale=", mf.cadena_foto(0, 10, 960, 540, 1))

    def test_vista_grande_de_una_foto(self):
        import subprocess
        orig = os.path.join(self.originales, "F1.jpg")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=2400x1800:d=0.04",
                        "-frames:v", "1", orig], check=True)
        entradas = [dict(e, ruta=orig) if e["archivo"] == "F1.jpg" else e for e in ENTRADAS]
        escribir(os.path.join(self.d, "catalogo.json"), {"entradas": entradas})
        r, datos = self.pedir("GET", "/vistas/F1.jpg")
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "image/jpeg"))
        vista = os.path.join(self.d, "vistas", "F1.jpg")
        self.assertTrue(os.path.isfile(vista))
        ancho = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width", "-of", "csv=p=0", vista],
                               capture_output=True, text=True).stdout.strip()
        self.assertEqual(ancho, "1600")                                   # reducida, nunca el original
        for malo in ("/vistas/A.jpg", "/vistas/NO.jpg", "/vistas/F2.jpg", "/vistas/F1.png"):
            self.assertEqual(self.pedir("GET", malo)[0].status, 404, malo)  # vídeo, no existe, sin original

    def test_fotos_que_no_caben_se_guardan_con_aviso(self):
        s, d = self.api("POST", "/api/fotos/fotos", {"fotos": ["F1.jpg", "F2.jpg", "F3.jpg"], "final": "F3.jpg",
                                                     "compases_por_foto": 6})
        self.assertEqual(s, 200)
        self.assertTrue(any("compases" in a for a in d["avisos"]))


class TestMusica(Base):
    def test_musica_canciones_y_energia_reducida(self):
        s, d = self.api("GET", "/api/musica")
        self.assertEqual(s, 200)
        c = d["canciones"][0]
        self.assertEqual((c["cancion"], c["audio"], c["revisar"], c["estribillo_s"]),
                         ("Clics", "audio/Clics.mp3", False, 108.0))
        self.assertLessEqual(len(c["energia"]), estudio.MAX_PUNTOS_ENERGIA)
        self.assertGreaterEqual(len(c["energia"]), 300)
        self.assertEqual(max(x["rms"] for x in c["energia"]), 0.7)
        self.assertEqual(c["compases"][:3], [0.0, 2.0, 4.0])
        self.assertNotIn("ruta", c)
        self.assertEqual(d["segmentos"]["s1"]["tramo"], {"inicio_s": 100.0, "fin_s": 120.0})

    def test_musica_tramo_ajustado_a_compas(self):
        elecciones.guardar(self.d, "s1", [trozo("A.MP4", 10.0, 18.0)], voces=[])
        s, d = self.api("POST", "/api/musica/s1", {"cancion": "Clics", "inicio_s": 10.9, "fin_s": 29.2})
        self.assertEqual(s, 200, d)
        self.assertEqual((d["inicio_s"], d["fin_s"], d["duracion_s"], d["compases"], d["auto"]),
                         (10.0, 30.0, 20.0, 10, False))
        self.assertTrue(any("falta material" in a for a in d["avisos"]))
        me = self.leer("estudio/musica.json")["segmentos"]
        self.assertEqual(me["s1"], {"cancion": "Clics", "tramo": {"inicio_s": 10.0, "fin_s": 30.0}, "auto": False})
        self.assertTrue(me["fotos"]["auto"])                          # los demás no se tocan
        _, seg = self.api("GET", "/api/segmento/s1")
        self.assertEqual((seg["inicio_s"], seg["fin_s"], seg["estribillo_s"]), (10.0, 30.0, None))
        # un segmento sin tramo también se puede elegir (y uno de fotos)
        self.assertEqual(self.api("POST", "/api/musica/otro", {"cancion": "Clics", "inicio_s": 0, "fin_s": 16})[0],
                         200)
        self.assertEqual(self.api("POST", "/api/musica/fotos", {"cancion": "Clics", "inicio_s": 0, "fin_s": 40})[0],
                         200)

    def test_musica_tramo_no_valido_400(self):
        for cuerpo in ({"cancion": "Nada", "inicio_s": 0, "fin_s": 10}, {"cancion": "Clics", "inicio_s": 10, "fin_s": 5},
                       {"cancion": "Clics", "inicio_s": -1, "fin_s": 5}, {"cancion": "Clics", "inicio_s": 0, "fin_s": 999},
                       {"cancion": "Clics", "inicio_s": "0", "fin_s": 10}, {"cancion": "Clics", "inicio_s": True, "fin_s": 10},
                       {"inicio_s": 0, "fin_s": 10}):
            s, d = self.api("POST", "/api/musica/s1", cuerpo)
            self.assertEqual(s, 400, cuerpo)
        self.assertTrue(self.leer("estudio/musica.json")["segmentos"]["s1"]["auto"])

    def test_musica_ajustar_estribillo(self):
        s, d = self.api("POST", "/api/musica/ajustar", {"cancion": "Clics", "estribillo_s": 51.3})
        self.assertEqual(s, 200, d)
        self.assertEqual(d["cancion"]["estribillo_s"], 52.0)              # al compás más cercano
        self.assertEqual(musica.buscar(musica.cargar(self.d), "Clics")["estribillo_s"], 52.0)
        s, d = self.api("POST", "/api/musica/ajustar", {"cancion": "Clics", "estribillo_s": None})
        self.assertEqual((s, d["cancion"]["estribillo_s"]), (200, None))
        for cuerpo in ({"cancion": "Clics"}, {"cancion": "Nada", "estribillo_s": 1.0},
                       {"cancion": "Clics", "estribillo_s": 9999}, {"cancion": "Clics", "estribillo_s": "x"}):
            self.assertEqual(self.api("POST", "/api/musica/ajustar", cuerpo)[0], 400, cuerpo)

    def test_reducir_energia(self):
        e = [{"t": k * 0.5, "rms": k} for k in range(1000)]
        r = estudio.reducir_energia(e)
        self.assertLessEqual(len(r), 400)
        self.assertEqual((r[0], r[-1]["rms"]), ({"t": 0.0, "rms": 2}, 999))
        self.assertEqual(estudio.reducir_energia(e[:10]), [{"t": x["t"], "rms": x["rms"]} for x in e[:10]])
        self.assertEqual(estudio.reducir_energia(None), [])


class TestCss(unittest.TestCase):
    """estudio.css: tokens de D1 en los dos temas, sin colores fijos en la línea y sin bordes de acento."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(estudio.PAGINA, "estudio.css"), encoding="utf-8") as f:
            cls.css = f.read()

    def _bloque(self, tema):
        import re
        m = re.search(r':root\[data-tema="%s"\]\s*\{(.*?)\n\}' % tema, self.css, re.S)
        self.assertIsNotNone(m, tema)
        return m.group(1)

    def test_css_tokens_en_los_dos_temas(self):
        tokens = ["fondo", "tarjeta", "texto", "suave", "borde", "boton", "acento", "video", "toma", "elegido",
                  "estribillo", "frase-borde", "onda-tramo", "compas", "cabezal",
                  "papel", "tinta", "hilo", "hilo-f", "clip", "clip-raya", "corte", "clip-etq", "ui", "dato"]
        for tema in ("claro", "oscuro"):
            b = self._bloque(tema)
            for t in tokens:
                self.assertIn(f"--{t}:", b, f"falta --{t} en {tema}")

    def test_css_sin_colores_fijos_en_la_linea(self):
        i = self.css.index("la línea de tiempo, a lo editor")
        bloque = self.css[i:]
        for fijo in ("#2a2a2e", "#34343a", "#000"):
            self.assertNotIn(fijo, bloque)

    def test_css_sin_bordes_de_acento(self):
        import re
        for regla in re.findall(r"[^{}]+\{[^{}]*\}", self.css):
            sel, cuerpo = regla.split("{", 1)
            for decl in cuerpo.rstrip("}").split(";"):
                if "var(--acento)" not in decl:
                    continue
                prop = decl.split(":")[0].strip()
                if re.fullmatch(r"border-(left|right|top|bottom)(-color)?|box-shadow", prop):
                    self.fail(f"borde o sombra de acento: {sel.strip()} {{ {decl.strip()} }}")
                if prop in ("border", "border-color"):
                    # solo en botones que también rellenan con el acento
                    self.assertIn("background: var(--acento)", cuerpo, f"borde de acento sin relleno: {sel.strip()}")

    def test_css_acento_solo_rellena_reproducir(self):
        """D1: el acento no es relleno de botón (activo, primario…); solo #lin-play y el botón «Exportar» del diálogo, y el contorno de foco."""
        import re
        permitidos = {"#lin-play", "#lin-play:hover:not(:disabled)", ".exp-principal", ".exp-principal:hover:not(:disabled)"}
        for regla in re.findall(r"[^{}]+\{[^{}]*\}", self.css):
            sel, cuerpo = regla.split("{", 1)
            sel = re.sub(r"/\*.*?\*/", "", sel, flags=re.S).strip()
            for decl in cuerpo.rstrip("}").split(";"):
                if "var(--acento)" not in decl:
                    continue
                prop = decl.split(":")[0].strip()
                if prop in ("background", "background-color", "border-color", "border"):
                    self.assertIn(sel, permitidos, f"relleno de acento fuera de Reproducir: {sel} {{ {decl.strip()} }}")
        for sel in ("button.activo", "button.primario"):
            self.assertRegex(self.css, re.escape(sel) + r"[^{]*\{[^}]*background: var\(--tinta\)")


class TestCli(unittest.TestCase):
    def test_cli_estudio_puerto_por_defecto(self):
        a = construir_parser().parse_args(["estudio"])
        self.assertEqual((a.puerto, a.proyecto), (8766, None))
        a = construir_parser().parse_args(["estudio", "--proyecto", "/x", "--puerto", "9000"])
        self.assertEqual((a.puerto, a.proyecto), (9000, "/x"))

    def test_puerto_ocupado_error_claro(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "proyecto.json"), "w") as f:
                f.write("{}")
            s = socket.socket()
            s.bind(("127.0.0.1", 0))
            s.listen()
            try:
                with self.assertRaises(RuntimeError) as cm:
                    estudio.servir(d, s.getsockname()[1], aviso=lambda *a, **k: None)
                self.assertIn("--puerto", str(cm.exception))
            finally:
                s.close()


if __name__ == "__main__":
    unittest.main()
