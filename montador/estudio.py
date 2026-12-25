"""Servidor local del estudio: sirve la página (montador/estudio_web/), los proxies (proxies/), las copias ligeras de
la música (audio/), las hojas de contacto (hojas/, para las miniaturas de las fotos) y una API JSON sobre las elecciones
del proyecto: escenas de cada segmento `clips`, frases, fotos y música. Generaliza el selector.py de Suiza '26, con la
misma seguridad: escucha solo en 127.0.0.1, comprueba la cabecera Host, los POST van en JSON, Range en proxies y audio,
y rechaza `..`, rutas absolutas y travesía codificada. Nunca sirve los originales. Solo stdlib.

Uso: montador estudio [--proyecto D] [--puerto 8766]

API (todo JSON, UTF-8; los errores son {"errores": [mensaje, ...]}):
  GET  /                              estudio_web/index.html (/<f> o /static/<f>: el resto de esa carpeta)
  GET  /proxies/<f>.mp4, /audio/<f>.mp3, /audio/<f>.picos   200, o 206/416 con Range (Accept-Ranges: bytes)
  GET  /hojas/<f>.jpg                 hoja de contacto
  GET  /vistas/mini/<id>.jpg          miniatura (96 px de alto) de esa foto, para la línea de tiempo; se hace una vez
  GET  /vistas/<id>.jpg               copia de una foto del catálogo a 1600 px como mucho (para verla en grande; se
                                      hace la primera vez en vistas/ y se rehace si cambia el original)
  GET  /api/proyecto                  {titulo, segmentos: [{id, tipo, titulo, cancion, auto, tramo, duracion_s,
                                      guardado}]}
  GET  /api/segmento/<id>             escenas de un segmento clips (trozos con los campos de pantalla, tramo, voces)
  POST /api/segmento/<id>/vista       {trozos} -> {tomas, avisos, falta_s, sobra_s, errores}; no escribe nada
  POST /api/segmento/<id>             {trozos} -> 200 {avisos} | 400 {errores}
  GET  /api/catalogo/<id>             el material del segmento (vídeos o fotos)
  GET  /api/picos?audio=audio/<f>.mp3 {picos: "audio/<f>.picos"} (los genera si faltan; luego GET /audio/<f>.picos)
  GET  /api/archivos                 todos los vídeos y fotos del proyecto (para el recuadro)
  GET  /api/material?sid=<id>        el material del segmento (cajón de la Línea): vídeos con sus rangos usados
  GET  /api/frases?segmento=<id>      las frases del segmento con su estado y si están elegidas
  GET  /api/fotos/<id>                {fotos, final, compases_por_foto, candidatas, tramo...}
  POST /api/fotos/<id>                {fotos, final, compases_por_foto} -> 200 {avisos} | 400 {errores}
  GET  /api/linea                     el montaje con lo guardado, para previsualizarlo sin render (tomas con su proxy,
                                      música de cada segmento, fotos)
  POST /api/editar                    {accion: ajustar|mover|dividir|nuevo|sustituir|voz|estado|ancla|comentario|marcador|volumen|duck|fundidos|
                                       sonido|zoom|fundido_imagen y las de fotos (fotos_orden|foto_estado|foto_giro|foto_final|
                                       fotos_compases|foto_zoom|foto_fundido_imagen|foto_marcador), refs, ...} ->
                                      200 {lote, cambios: [{ref_antes, ref, campos}], avisos} | 400 {errores}
  POST /api/banco/guardar             {corrida, nivel, datos} -> 200 {ruta} | 400 {errores}: el resultado de un nivel del banco de
                                      fluidez (solo en un proyecto `banco: true`; ver estudio_web/banco.js)
  GET  /api/versiones                 {versiones: [{id, nombre, creada, resumen, actual}]}: las copias con nombre del montaje
  POST /api/version                   {accion: guardar|volver|renombrar|borrar, id?, nombre?} -> 200 {versiones, ...} | 400 {errores}
  POST /api/deshacer                  {lote?, forzar?} -> 200 {lote, ficheros, pisados, hay_deshacer, hay_rehacer} |
                                      400 {errores} | 409 {errores, necesita_forzar: true}
  POST /api/rehacer                   {forzar?} -> 200 {lote, ficheros, pisados, hay_deshacer, hay_rehacer} | 400 {errores} |
                                      409 {errores, necesita_forzar: true}
  GET  /api/estado                    {ficheros: {rel: rev}, conjuntos, pila: {hay_deshacer, hay_rehacer}}: lo que cambia el sondeo de la página (no escribe)
  GET  /api/previa                    {al_dia, previa}: la previa más reciente es más nueva que estudio/ y proyecto.json
  GET  /api/musica                    {canciones (energía reducida a ~400 puntos), segmentos (estudio/musica.json)}
  POST /api/musica/ajustar            {cancion, estribillo_s} -> 200 {cancion} | 400 {errores}
  POST /api/musica/<id_segmento>      {cancion, inicio_s, fin_s} -> 200 {segmento, cancion, inicio_s, fin_s, ...}
Revisión: las lecturas (proyecto, segmento, fotos, frases, musica) traen `rev`; los POST de guardado aceptan `rev_base`
(y `forzar`) y devuelven 409 {errores, rev, cambiado_fuera} si cambió fuera. Ver el informe de la Task 7 para los cuerpos.

La lógica de la API vive en montador/api.py (clase Api, que comparte con `montador rpc`); aquí solo van las rutas.
"""
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from .api import Api, ErrorApi, MAX_PUNTOS_ENERGIA, NoEncontrado, reducir_energia  # noqa: F401 — se reexportan

PUERTO = 8766
PAGINA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "estudio_web")
MAX_BODY = 4 * 1024 * 1024
MAX_BODY_LUT = 16 * 1024 * 1024          # una LUT .cube de 65 de lado ocupa unos 8 MB
MAX_BODY_AUDIO = 64 * 1024 * 1024        # una voz en off (en base64 ocupa un tercio más)
TROZO_FICHERO = 65536
TIPOS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml",
         ".png": "image/png", ".ico": "image/x-icon", ".jpg": "image/jpeg", ".mp4": "video/mp4",
         ".mp3": "audio/mpeg", ".picos": "application/octet-stream", ".otf": "font/otf", ".ttf": "font/ttf", ".woff2": "font/woff2"}
# carpeta del proyecto -> extensión que se sirve y si admite Range
CARPETAS = {"proxies": (".mp4", True), "audio": ((".mp3", ".picos"), True), "hojas": (".jpg", False), "proxies-240": (".mp4", True),
            "corregidos": ((".mp4", ".jpg"), True)}
# carpeta de la URL -> carpeta real, si no es la misma (los proxies ligeros viven en .cache/)
CARPETA_REAL = {"proxies-240": os.path.join(".cache", "proxies-240"), "corregidos": os.path.join(".cache", "corregidos")}


def _sin_constantes(nombre):
    raise ValueError(f"{nombre} no es un número JSON válido")


class Estudio(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, d, puerto=PUERTO, dir_pagina=PAGINA):
        super().__init__(("127.0.0.1", puerto), Manejador)
        self.api = Api(d)
        self.d = self.api.d
        self.dir_pagina = dir_pagina


class Manejador(BaseHTTPRequestHandler):
    server_version = "Estudio"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):
        if os.environ.get("MONTADOR_ESTUDIO_LOG"):
            super().log_message(fmt, *a)

    def send_response(self, code, message=None):
        self._enviado = True
        super().send_response(code, message)

    # --- respuestas ---
    def _json(self, estado, obj):
        cuerpo = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(estado)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _error(self, estado, msg):
        self._json(estado, {"errores": [msg]})

    def _rechazar(self, estado, msg):
        """Error antes de leer el cuerpo: se cierra la conexión (lo no leído no puede tomarse por otra petición)."""
        self.close_connection = True
        self._error(estado, msg)

    def _fallo(self, x):
        """Excepción inesperada: 500 en JSON si aún no se ha enviado nada; si no, solo se corta la conexión."""
        self.close_connection = True
        if isinstance(x, (BrokenPipeError, ConnectionResetError)) or self._enviado:
            return
        try:
            self._error(500, f"error interno: {type(x).__name__}: {x}")
        except OSError:
            pass

    def _host_ok(self):
        """Contra DNS rebinding: la cabecera Host debe ser la del propio servidor."""
        h = (self.headers.get("Host") or "").lower()
        return h in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}")

    def _partes(self):
        """Segmentos de la ruta ya decodificados, o None si no es aceptable (.., vacíos, \\, NUL, absoluta)."""
        ruta = unquote(urlsplit(self.path).path)
        if not ruta.startswith("/") or "\x00" in ruta or "\\" in ruta:
            return None
        partes = ruta[1:].split("/")
        if partes == [""]:
            return []
        if any(p in ("", ".", "..") for p in partes):
            return None
        return partes

    # --- GET ---
    def do_GET(self):
        self._enviado = False
        try:
            if not self._host_ok():
                return self._error(403, "Host no permitido")
            p = self._partes()
            if p is None:
                return self._error(404, "no encontrado")
            if p == []:
                return self._archivo(self.server.dir_pagina, ["index.html"])
            if p[0] == "static" and len(p) > 1:
                return self._archivo(self.server.dir_pagina, p[1:])
            if p[0] in CARPETAS and len(p) == 2:
                ext, rango = CARPETAS[p[0]]
                if not p[1].lower().endswith(ext):      # `ext` es un texto o una tupla de extensiones
                    return self._error(404, "no encontrado")
                return self._archivo(os.path.join(self.server.d, CARPETA_REAL.get(p[0], p[0])), [p[1]], rango=rango)
            if p[0] == "vistas" and len(p) == 2 and p[1].lower().endswith(".jpg"):
                estado, cuerpo = self.server.api.llamar("vista_foto", {"fid": p[1][:-4]})
                if estado != 200:
                    return self._error(estado, cuerpo["errores"][0])
                return self._archivo(self.server.d, cuerpo["ruta"].split("/"))
            if p[0] == "vistas" and len(p) == 3 and p[1] == "mini" and p[2].lower().endswith(".jpg"):
                estado, cuerpo = self.server.api.llamar("vista_mini", {"fid": p[2][:-4]})
                if estado != 200:
                    return self._error(estado, cuerpo["errores"][0])
                return self._archivo(self.server.d, cuerpo["ruta"].split("/"))
            if p[0] == "api":
                return self._api_get(p[1:])
            # El resto, de la carpeta de la página: index.html enlaza estudio.css y estudio.js relativos, como los
            # ve la app de escritorio (tauri://localhost/ sirve estudio_web/ tal cual).
            return self._archivo(self.server.dir_pagina, p)
        except ErrorApi as x:
            self._error(x.estado, str(x))
        except Exception as x:      # noqa: BLE001 — cualquier fallo es un 500 en JSON, nunca un cierre mudo
            self._fallo(x)

    def _api_get(self, p):
        llamar = self.server.api.llamar
        if p in (["proyecto"], ["musica"], ["linea"], ["estado"], ["luts"], ["aspectos"], ["versiones"]):
            return self._json(*llamar(p[0], {}))
        if p == ["tiempos_render"]:
            return self._json(*llamar("tiempos_render", {}))
        if p == ["previa"]:
            return self._json(*llamar("previa_al_dia", {}))
        if p == ["frases"]:
            q = parse_qs(urlsplit(self.path).query)
            sid = (q.get("segmento") or [None])[0]
            return self._json(*llamar("frases", {"segmento": sid} if sid else {}))
        if p == ["picos"]:
            q = parse_qs(urlsplit(self.path).query)
            return self._json(*llamar("picos", {"audio": (q.get("audio") or [None])[0]}))
        if p == ["archivos"]:
            return self._json(*llamar("archivos", {}))
        if p == ["material"]:
            q = parse_qs(urlsplit(self.path).query)
            return self._json(*llamar("material", {"sid": (q.get("sid") or [None])[0]}))
        if len(p) == 2 and p[0] in ("segmento", "catalogo", "fotos"):
            return self._json(*llamar(p[0], {"sid": p[1]}))
        self._error(404, "no encontrado")

    # --- POST ---
    def _ruta_post(self, p):
        """(acción, segmento) de una ruta POST, o None."""
        if p is None or p[:1] != ["api"]:
            return None
        q = p[1:]
        if len(q) == 2 and q[0] == "segmento":
            return "guardar", q[1]
        if len(q) == 3 and q[0] == "segmento" and q[2] == "vista":
            return "vista", q[1]
        if len(q) == 2 and q[0] == "fotos":
            return "fotos", q[1]
        if len(q) == 2 and q[0] == "frases":
            return "frase", q[1]
        if q in (["editar"], ["deshacer"], ["rehacer"], ["fotograma"], ["fotograma_guardar"], ["corregir"], ["mudas"], ["lut"], ["lut_anadir"], ["aspecto_guardar"], ["aspecto_quitar"], ["revelado"], ["revelar"], ["seguir"], ["titulo"], ["grabar"], ["narracion_anadir"], ["version"]):
            return q[0], None
        if q == ["banco", "guardar"]:
            return "banco_guardar", None
        if q == ["musica", "ajustar"]:
            return "ajustar", None
        if len(q) == 2 and q[0] == "musica":
            return "tramo", q[1]
        return None

    def do_POST(self):
        self._enviado = False
        try:
            if not self._host_ok():
                return self._rechazar(403, "Host no permitido")
            r = self._ruta_post(self._partes())
            if r is None:
                return self._rechazar(404, "no encontrado")
            accion, sid = r
            srv = self.server
            op = "guardar_fotos" if accion == "fotos" else accion
            srv.api.comprobar_segmento(op, sid)
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._rechazar(415, "el cuerpo debe ser application/json")
            if self.headers.get("Transfer-Encoding"):
                return self._rechazar(411, "hace falta Content-Length (sin Transfer-Encoding)")
            try:
                n = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._rechazar(411, "falta Content-Length")
            if n < 0 or n > {"lut_anadir": MAX_BODY_LUT, "narracion_anadir": MAX_BODY_AUDIO}.get(accion, MAX_BODY):
                return self._rechazar(413, "cuerpo demasiado grande")
            crudo = self.rfile.read(n)
            try:
                d = json.loads(crudo.decode("utf-8"), parse_constant=_sin_constantes)
            except ValueError:
                d = None
            if not isinstance(d, dict):
                return self._error(400, "el cuerpo debe ser un objeto JSON")
            if accion in ("editar", "deshacer", "rehacer", "banco_guardar", "fotograma", "fotograma_guardar", "corregir", "mudas", "lut", "lut_anadir", "aspecto_guardar", "aspecto_quitar", "revelado", "revelar", "seguir", "titulo", "grabar", "narracion_anadir", "version"):
                args = d
            elif accion in ("guardar", "vista"):
                args = {"sid": sid, "trozos": d["trozos"]} if "trozos" in d else {"sid": sid}
                args.update({k: d[k] for k in ("rev_base", "forzar") if k in d})
            else:
                args = {"fid" if accion == "frase" else "sid": sid, "cuerpo": d}
            estado, cuerpo = srv.api.llamar(op, args)
            self._json(estado, cuerpo)
        except ErrorApi as x:
            self._rechazar(x.estado, str(x))
        except Exception as x:      # noqa: BLE001
            self._fallo(x)

    # --- ficheros ---
    def _archivo(self, raiz, partes, rango=False):
        raiz = os.path.realpath(raiz)
        ruta = os.path.realpath(os.path.join(raiz, *partes))
        if (not os.path.isdir(raiz) or os.path.commonpath([raiz, ruta]) != raiz or ruta == raiz
                or not os.path.isfile(ruta)):
            return self._error(404, "no encontrado")
        tipo = TIPOS.get(os.path.splitext(ruta)[1].lower())
        if tipo is None:
            return self._error(404, "no encontrado")
        tam = os.path.getsize(ruta)
        ini, fin, estado = 0, tam - 1, 200
        if rango:
            r = (self.headers.get("Range") or "").strip().lower()
            if r.startswith("bytes="):
                m = re.fullmatch(r"bytes=(\d*)-(\d*)", r)
                if not m or (m[1] == "" and m[2] == "") or tam == 0:
                    return self._416(tam)
                if m[1] == "":                                   # sufijo: los últimos n bytes
                    n = int(m[2])
                    if n == 0:
                        return self._416(tam)
                    ini = max(0, tam - n)
                else:
                    ini = int(m[1])
                    fin = min(tam - 1, int(m[2])) if m[2] else tam - 1
                    if ini >= tam or (m[2] and int(m[2]) < ini):
                        return self._416(tam)
                estado = 206
        largo = fin - ini + 1 if tam else 0
        self.send_response(estado)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(largo))
        self.send_header("Cache-Control", "no-store")
        if rango:
            self.send_header("Accept-Ranges", "bytes")
            if estado == 206:
                self.send_header("Content-Range", f"bytes {ini}-{fin}/{tam}")
        self.end_headers()
        with open(ruta, "rb") as f:
            f.seek(ini)
            resto = largo
            while resto > 0:
                trozo = f.read(min(TROZO_FICHERO, resto))
                if not trozo:
                    self.close_connection = True       # el fichero encogió: lo enviado no llega a Content-Length
                    break
                self.wfile.write(trozo)
                resto -= len(trozo)

    def _416(self, tam):
        cuerpo = "Range no satisfacible".encode("utf-8")
        self.send_response(416)
        self.send_header("Content-Range", f"bytes */{tam}")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)


def servir(d, puerto=PUERTO, dir_pagina=PAGINA, aviso=print):
    """Arranca el estudio sobre el proyecto `d` hasta Ctrl+C."""
    if not os.path.isfile(os.path.join(d, "proyecto.json")):
        raise FileNotFoundError(f"no hay proyecto.json en {d}")
    try:
        srv = Estudio(d, puerto, dir_pagina)
    except OSError as x:
        raise RuntimeError(f"no se puede escuchar en 127.0.0.1:{puerto} ({x.strerror or x}); "
                           f"prueba con otro --puerto") from None
    aviso(f"Estudio en http://127.0.0.1:{srv.server_port}/  (Ctrl+C para parar)", flush=True)
    if not os.path.isfile(os.path.join(dir_pagina, "index.html")):
        aviso("AVISO: aún no está la página del estudio (montador/estudio_web/); solo funciona la API.", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
