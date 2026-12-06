"""Servidor local del estudio: sirve la página (montador/estudio_web/), los proxies (proxies/), las copias ligeras de
la música (audio/), las hojas de contacto (hojas/, para las miniaturas de las fotos) y una API JSON sobre las elecciones
del proyecto: escenas de cada segmento `clips`, frases, fotos y música. Generaliza el selector.py de Suiza '26, con la
misma seguridad: escucha solo en 127.0.0.1, comprueba la cabecera Host, los POST van en JSON, Range en proxies y audio,
y rechaza `..`, rutas absolutas y travesía codificada. Nunca sirve los originales. Solo stdlib.

Uso: montador estudio [--proyecto D] [--puerto 8766]

API (todo JSON, UTF-8; los errores son {"errores": [mensaje, ...]}):
  GET  /                              estudio_web/index.html (/static/<f>: el resto de esa carpeta)
  GET  /proxies/<f>.mp4, /audio/<f>.mp3   200, o 206/416 con Range (Accept-Ranges: bytes)
  GET  /hojas/<f>.jpg                 hoja de contacto
  GET  /vistas/<id>.jpg               copia de una foto del catálogo a 1600 px como mucho (para verla en grande; se
                                      hace la primera vez en vistas/ y se rehace si cambia el original)
  GET  /api/proyecto                  {titulo, segmentos: [{id, tipo, titulo, cancion, auto, tramo, duracion_s,
                                      guardado}]}
  GET  /api/segmento/<id>             escenas de un segmento clips (trozos con los campos de pantalla, tramo, voces)
  POST /api/segmento/<id>/vista       {trozos} -> {tomas, avisos, falta_s, sobra_s, errores}; no escribe nada
  POST /api/segmento/<id>             {trozos} -> 200 {avisos} | 400 {errores}
  GET  /api/catalogo/<id>             el material del segmento (vídeos o fotos)
  GET  /api/frases?segmento=<id>      las frases del segmento con su estado y si están elegidas
  GET  /api/fotos/<id>                {fotos, final, compases_por_foto, candidatas, tramo...}
  POST /api/fotos/<id>                {fotos, final, compases_por_foto} -> 200 {avisos} | 400 {errores}
  GET  /api/linea                     el montaje con lo guardado, para previsualizarlo sin render (tomas con su proxy,
                                      música de cada segmento, fotos)
  GET  /api/musica                    {canciones (energía reducida a ~400 puntos), segmentos (estudio/musica.json)}
  POST /api/musica/ajustar            {cancion, estribillo_s} -> 200 {cancion} | 400 {errores}
  POST /api/musica/<id_segmento>      {cancion, inicio_s, fin_s} -> 200 {segmento, cancion, inicio_s, fin_s, ...}
Ver el informe de la Task 7 para los cuerpos completos.
"""
import json
import math
import os
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from . import catalogo, elecciones, fotos as mod_fotos, musica, propuesta, proyecto, voces

PUERTO = 8766
PAGINA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "estudio_web")
MAX_BODY = 4 * 1024 * 1024
TROZO_FICHERO = 65536
MAX_PUNTOS_ENERGIA = 400
TIPOS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml",
         ".png": "image/png", ".ico": "image/x-icon", ".jpg": "image/jpeg", ".mp4": "video/mp4",
         ".mp3": "audio/mpeg"}
# carpeta del proyecto -> extensión que se sirve y si admite Range
CARPETAS = {"proxies": (".mp4", True), "audio": (".mp3", True), "hojas": (".jpg", False)}


def _dimensiones_catalogo(e):
    """(ancho, alto) de la entrada según su `resolucion` («5120x3840») y su rotación, o (None, None)."""
    m = re.fullmatch(r"(\d+)x(\d+)", str(e.get("resolucion") or ""))
    if not m:
        return None, None
    w, h = int(m.group(1)), int(m.group(2))
    return (h, w) if abs(int(e.get("rotacion") or 0)) % 180 == 90 else (w, h)


class ErrorApi(Exception):
    """Error con su estado HTTP y un mensaje para {"errores": [...]}."""
    estado = 400

    def __init__(self, msg, estado=None):
        super().__init__(msg)
        if estado is not None:
            self.estado = estado


class NoEncontrado(ErrorApi):
    """404 con un mensaje JSON."""
    estado = 404


def _sin_constantes(nombre):
    raise ValueError(f"{nombre} no es un número JSON válido")


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _limpiar(trozos):
    """Quita los campos de pantalla: solo quedan los de elecciones.CAMPOS y OPCIONALES (los que falten los señala
    validar)."""
    if not isinstance(trozos, list):
        return trozos
    campos = elecciones.CAMPOS + elecciones.OPCIONALES
    return [{k: t[k] for k in campos if k in t} if isinstance(t, dict) else t for t in trozos]


def reducir_energia(energia, maximo=MAX_PUNTOS_ENERGIA):
    """La curva [{t, rms}] en `maximo` puntos como mucho: el máximo de cada grupo, con el t de su primer punto."""
    energia = [x for x in energia or () if isinstance(x, dict) and _num(x.get("t")) and _num(x.get("rms"))]
    if len(energia) <= maximo:
        return [{"t": round(x["t"], 3), "rms": round(x["rms"], 4)} for x in energia]
    k = math.ceil(len(energia) / maximo)
    return [{"t": round(energia[i]["t"], 3), "rms": round(max(x["rms"] for x in energia[i:i + k]), 4)}
            for i in range(0, len(energia), k)]


class Estudio(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, d, puerto=PUERTO, dir_pagina=PAGINA):
        super().__init__(("127.0.0.1", puerto), Manejador)
        self.d = os.path.abspath(d)
        self.dir_pagina = dir_pagina
        self.cerrojo = threading.Lock()      # las escrituras (leer, cambiar y guardar) van de una en una
        self.cerrojo_vistas = threading.Lock()   # las copias grandes de las fotos, de una en una

    # --- datos del proyecto (se leen en cada petición: el CLI puede haberlos cambiado) ---
    def _proyecto(self):
        return proyecto.cargar(self.d)

    def _segmento(self, sid, tipo=None, p=None):
        """El segmento `sid` de proyecto.json (del `tipo` pedido). NoEncontrado si no está o es de otro tipo."""
        p = self._proyecto() if p is None else p
        s = next((s for s in p.get("segmentos", ()) if s.get("id") == sid), None)
        if s is None:
            raise NoEncontrado("segmento desconocido")
        if tipo and s.get("tipo") != tipo:
            raise NoEncontrado(f"«{sid}» no es un segmento de {tipo}")
        try:
            elecciones.validar_id(sid)
        except ValueError as x:
            raise NoEncontrado(str(x)) from None
        return s

    def _guardado(self, sid):
        try:
            return os.path.isfile(elecciones._ruta(self.d, sid))
        except ValueError:
            return False

    def _tramo(self, sid, p=None, canciones=None):
        """(tramo, None) o (None, motivo) si el segmento aún no tiene tramo de música válido. Los ficheros se leen
        fuera del try: un JSON roto es un 500, no un «sin tramo»."""
        p = self._proyecto() if p is None else p
        canciones = musica.cargar(self.d) if canciones is None else canciones
        me = elecciones.cargar_musica_estudio(self.d)
        try:
            return elecciones.tramo_del_segmento(self.d, sid, p=p, canciones=canciones, musica_estudio=me), None
        except ValueError as x:
            return None, str(x)

    def _leer_estudio(self, sid, tipo):
        """estudio/<id>.json comprobado por encima: la lista de trozos (clips) o el dict (fotos), o None si no existe.
        ErrorApi 409 si está roto o no tiene la forma esperada (p. ej. editado a mano)."""
        try:
            datos = elecciones.cargar_estudio(self.d, sid)
        except (ValueError, OSError) as x:
            raise ErrorApi(f"estudio/{sid}.json no se puede leer: {x}", 409) from None
        if datos is None:
            return None
        if tipo == "clips":
            trozos = datos.get("trozos") if isinstance(datos, dict) else None
            if not isinstance(trozos, list):
                raise ErrorApi(f"estudio/{sid}.json no es de un segmento de clips (falta la lista «trozos»)", 409)
            for i, t in enumerate(trozos):
                if not (isinstance(t, dict) and isinstance(t.get("archivo"), str)
                        and _num(t.get("entrada_s")) and _num(t.get("salida_s"))):
                    raise ErrorApi(f"estudio/{sid}.json: el trozo {i + 1} no es válido (archivo, entrada_s y "
                                   f"salida_s); corrígelo o vuelve a proponer el segmento", 409)
            return trozos
        if not isinstance(datos, dict) or not isinstance(datos.get("fotos"), list):
            raise ErrorApi(f"estudio/{sid}.json no es de un segmento de fotos (falta la lista «fotos»)", 409)
        return datos

    def _claves_segmento(self, seg, entradas, idx, trozos):
        """Los clips del segmento: su material más los de sus trozos (claves como en el campo `archivo`)."""
        claves = {elecciones.clave(e, idx) for e in propuesta.material(seg, entradas, "video")}
        return claves | {t["archivo"] for t in trozos}

    def _audio(self, e):
        """Ruta de la copia ligera (relativa al proyecto, «audio/<f>.mp3») si existe; si no, None."""
        a = (e or {}).get("audio")
        if (isinstance(a, str) and a.startswith("audio/") and a.count("/") == 1
                and os.path.isfile(os.path.join(self.d, a))):
            return a
        return None

    def _celdas(self):
        """{ruta del original: {hoja, col, fila}} de las hojas de fotos (hojas/fotos.json) que existen."""
        try:
            with open(os.path.join(self.d, "hojas", "fotos.json"), encoding="utf-8") as f:
                manifiesto = json.load(f)
        except (OSError, ValueError):
            return {}
        res = {}
        for nombre, rutas in (manifiesto.items() if isinstance(manifiesto, dict) else ()):
            rel = f"hojas/{nombre}.jpg"
            if not isinstance(rutas, list) or not os.path.isfile(os.path.join(self.d, rel)):
                continue
            for k, r in enumerate(rutas):
                res[r] = {"hoja": rel, "col": k % catalogo.HOJA_COLS, "fila": k // catalogo.HOJA_COLS,
                          "cols": catalogo.HOJA_COLS, "filas": catalogo.HOJA_FILAS}
        return res

    def _hoja(self, e):
        h = e.get("hoja")
        return h if isinstance(h, str) and os.path.isfile(os.path.join(self.d, h)) else None

    def _ficha(self, e, idx, celdas):
        """Una entrada del catálogo para la página (sin la ruta del original)."""
        f = {"archivo": elecciones.clave(e, idx), "id": e.get("id"), "tipo": e.get("tipo"),
             "descripcion": e.get("descripcion", ""), "fecha": e.get("fecha", ""), "dia": e.get("dia"),
             "duracion_s": e.get("duracion_s"), "momentos": list(e.get("momentos") or ()),
             "calidad": e.get("calidad"), "proxy": elecciones._proxy(self.d, e)}
        if e.get("tipo") == "foto":
            c = celdas.get(e.get("ruta"))
            f.update(hoja=c["hoja"] if c else None, celda=({k: c[k] for k in ("col", "fila", "cols", "filas")}
                                                          if c else None))
        else:
            f["hoja"] = self._hoja(e)
        return f

    # --- proyecto ---
    def api_proyecto(self):
        p = self._proyecto()
        me = elecciones.cargar_musica_estudio(self.d)["segmentos"]
        res = []
        for s in p.get("segmentos", ()):
            sid = s.get("id")
            m = me.get(sid) or {}
            tr = m.get("tramo") if isinstance(m.get("tramo"), dict) else None
            dur = (round(tr["fin_s"] - tr["inicio_s"], 3)
                   if tr and _num(tr.get("inicio_s")) and _num(tr.get("fin_s")) else None)
            res.append({"id": sid, "tipo": s.get("tipo"), "titulo": s.get("titulo", ""),
                        "cancion": m.get("cancion") or s.get("cancion"), "auto": m.get("auto") if m else None,
                        "tramo": {"inicio_s": tr.get("inicio_s"), "fin_s": tr.get("fin_s")} if tr else None,
                        "duracion_s": dur, "guardado": self._guardado(sid)})
        return {"titulo": p.get("titulo", ""), "segmentos": res}

    # --- escenas (segmentos clips) ---
    def _enriquecer(self, sid, trozos, idx, vs):
        res = []
        for t in trozos:
            x = dict(t)
            c = idx.get(t.get("archivo")) if isinstance(t, dict) else None
            if c is None:
                x.update(descripcion="", momento="", dia=None, fecha="", proxy=None, duracion_clip_s=None,
                         en_catalogo=False, texto="")
                res.append(x)
                continue
            momento = ""
            for m in c.get("momentos") or ():
                s = elecciones.segundos(m)
                if s is not None and _num(t.get("entrada_s")) and _num(t.get("salida_s")) \
                        and t["entrada_s"] <= s <= t["salida_s"]:
                    momento = m
                    break
            f = None
            if t.get("voz") and _num(t.get("entrada_s")) and _num(t.get("salida_s")):
                f = elecciones._frase(t, vs, sid)
            x.update(descripcion=c.get("descripcion", ""), momento=momento, dia=c.get("dia"),
                     fecha=c.get("fecha", ""), proxy=elecciones._proxy(self.d, c),
                     duracion_clip_s=c.get("duracion_s"), en_catalogo=True,
                     texto=" ".join(v.get("texto", "") for v in sorted(f[1], key=lambda v: v["inicio_s"]))
                     if f else "")
            res.append(x)
        return res

    def _voces_segmento(self, sid, seg, entradas, idx, vs, trozos):
        """Frases (no descartadas) de los clips del segmento o de sus trozos, para la franja de voz de la página:
        desde_s/hasta_s es lo que debe cubrir una toma con voz; inicio_s/fin_s, la frase."""
        claves = self._claves_segmento(seg, entradas, idx, trozos)
        res = []
        for v in vs:
            if v.get("segmento") not in (None, sid):
                continue
            e = idx.get(v.get("archivo")) or idx.get(v.get("entrada"))
            a = elecciones.clave(e, idx) if e else v.get("archivo")
            if a not in claves:
                continue
            res.append({"id": v.get("id"), "archivo": a, "inicio_s": v["inicio_s"], "fin_s": v["fin_s"],
                        "texto": v.get("texto", ""),
                        "desde_s": round(v["inicio_s"] - v.get("lead_s", elecciones.LEAD_VOZ), 3),
                        "hasta_s": round(v["fin_s"] + elecciones.COLA_VOZ, 3)})
        return res

    def api_segmento(self, sid):
        p = self._proyecto()
        seg = self._segmento(sid, "clips", p)
        entradas = catalogo.cargar(self.d)
        idx = elecciones.indice(entradas)
        vs = elecciones.voces_del_proyecto(self.d)
        guardados = self._leer_estudio(sid, "clips")
        trozos = guardados or []
        canciones = musica.cargar(self.d)
        tramo, error = self._tramo(sid, p, canciones)
        res = {"segmento": sid, "titulo": seg.get("titulo", ""), "guardado": guardados is not None,
               "trozos": self._enriquecer(sid, trozos, idx, vs), "tramo_error": error,
               "cancion": None, "audio": None, "inicio_s": None, "fin_s": None, "pulsos": None,
               "tiempos_compas": None, "compas_s": None, "estribillo_s": None, "revisar": None,
               "voces": self._voces_segmento(sid, seg, entradas, idx, vs, trozos)}
        if tramo:
            e = elecciones._cancion(canciones, tramo["cancion"])
            res.update(cancion=tramo["cancion"], audio=self._audio(e), inicio_s=tramo["inicio_s"],
                       fin_s=tramo["fin_s"], pulsos=tramo["pulsos"], tiempos_compas=tramo["tiempos_compas"],
                       compas_s=tramo["compas_s"], estribillo_s=tramo.get("estribillo_s"),
                       revisar=tramo.get("revisar"))
        return res

    def vista(self, sid, trozos):
        p = self._proyecto()
        self._segmento(sid, "clips", p)
        vacio = {"tomas": [], "avisos": [], "falta_s": 0.0, "sobra_s": 0.0}
        tramo, error = self._tramo(sid, p)
        if tramo is None:
            return dict(vacio, errores=[error])
        trozos = _limpiar(trozos)
        vs = elecciones.voces_del_proyecto(self.d)
        entradas = catalogo.cargar(self.d)
        errores = elecciones.validar(trozos, tramo, vs)
        if errores:
            return dict(vacio, errores=errores)
        try:
            r = elecciones.componer(trozos, tramo, entradas, vs)
        except ValueError as x:
            return dict(vacio, errores=[str(x)])
        return dict(r, errores=[])

    def guardar_segmento(self, sid, trozos):
        """-> (estado HTTP, cuerpo)."""
        p = self._proyecto()
        self._segmento(sid, "clips", p)
        tramo, error = self._tramo(sid, p)
        if tramo is None:
            return 400, {"errores": [error]}
        trozos = _limpiar(trozos)
        vs = elecciones.voces_del_proyecto(self.d)
        entradas = catalogo.cargar(self.d)
        errores = elecciones.validar(trozos, tramo, vs)
        if errores:
            return 400, {"errores": errores}
        with self.cerrojo:
            try:
                elecciones.guardar(self.d, sid, trozos, tramo, vs)
            except ValueError as x:
                return 400, {"errores": [str(x)]}
        try:
            avisos = elecciones.componer(trozos, tramo, entradas, vs)["avisos"]
        except ValueError as x:
            avisos = [str(x)]
        return 200, {"avisos": avisos}

    # --- catálogo ---
    def api_catalogo(self, sid):
        seg = self._segmento(sid)
        entradas = catalogo.cargar(self.d)
        idx = elecciones.indice(entradas)
        tipo = "foto" if seg.get("tipo") == "fotos" else "video"
        celdas = self._celdas() if tipo == "foto" else {}
        return [self._ficha(e, idx, celdas) for e in propuesta.material(seg, entradas, tipo)]

    # --- frases ---
    def api_frases(self, sid):
        seg = self._segmento(sid, "clips")
        entradas = catalogo.cargar(self.d)
        idx = elecciones.indice(entradas)
        trozos = self._leer_estudio(sid, "clips") or []
        claves = self._claves_segmento(seg, entradas, idx, trozos)
        res = []
        for f in voces.cargar_frases(self.d):
            if not isinstance(f, dict) or f.get("segmento") not in (None, sid) \
                    or not (_num(f.get("inicio_s")) and _num(f.get("fin_s"))):
                continue
            e = idx.get(f.get("archivo")) or idx.get(f.get("entrada"))
            a = elecciones.clave(e, idx) if e else f.get("archivo")
            if a not in claves:
                continue
            nombres = {a, f.get("archivo"), f.get("entrada")}
            usos = [t for t in trozos if t.get("voz") is True and t["archivo"] in nombres
                    and t["entrada_s"] < f["fin_s"] and t["salida_s"] > f["inicio_s"]]
            e = e or {}
            res.append({"id": f.get("id"), "archivo": a, "inicio_s": f["inicio_s"], "fin_s": f["fin_s"],
                        "inicio_auto_s": f.get("inicio_auto_s", f["inicio_s"]),
                        "fin_auto_s": f.get("fin_auto_s", f["fin_s"]),
                        "ajustada": voces.INICIO_AUTOR in f,
                        "texto": f.get("texto", ""), "puntuacion": f.get("puntuacion"),
                        "confianza": f.get("confianza"), "motivos": f.get("motivos") or [],
                        "estado": f.get("estado") or "propuesta", "segmento": f.get("segmento"),
                        "sugerida": (f.get("puntuacion") or 0) >= voces.UMBRAL_SUGERIDO,
                        "en_trozo_elegido": any(t.get("estado") == "elegido" for t in usos),
                        "en_escena": any(t.get("estado") != "descartado" for t in usos),
                        "desde_s": round(f["inicio_s"] - f.get("lead_s", elecciones.LEAD_VOZ), 3),
                        "hasta_s": round(f["fin_s"] + elecciones.COLA_VOZ, 3),
                        "dia": e.get("dia"), "fecha": e.get("fecha", ""),
                        "proxy": elecciones._proxy(self.d, e) if e else None,
                        "duracion_clip_s": e.get("duracion_s")})
        return {"segmento": sid, "frases": res}

    def guardar_frase(self, fid, cuerpo):
        """Estado y límites de una frase, retocados por el autor, en frases.json (bajo el cerrojo). Los límites
        quedan en inicio_s/fin_s (y en inicio_autor_s/fin_autor_s, que catalogar conserva); los primeros límites
        automáticos, en inicio_auto_s/fin_auto_s."""
        campos = {"estado", "inicio_s", "fin_s"}
        if not cuerpo or set(cuerpo) - campos:
            return 400, {"errores": ["el cuerpo debe ser {\"estado\", \"inicio_s\", \"fin_s\"} (alguno de ellos)"]}
        if "estado" in cuerpo and cuerpo["estado"] not in voces.ESTADOS_FRASE:
            return 400, {"errores": [f"«estado» debe ser {', '.join(voces.ESTADOS_FRASE)}"]}
        for k in ("inicio_s", "fin_s"):
            if k in cuerpo and not _num(cuerpo[k]):
                return 400, {"errores": [f"«{k}» debe ser un número"]}
        with self.cerrojo:
            lista = voces.cargar_frases(self.d)
            f = next((f for f in lista if isinstance(f, dict) and f.get("id") == fid), None)
            if f is None:
                raise NoEncontrado("frase desconocida")
            ini, fin = cuerpo.get("inicio_s", f.get("inicio_s")), cuerpo.get("fin_s", f.get("fin_s"))
            if not (_num(ini) and _num(fin)):
                raise ErrorApi(f"frases.json: la frase «{fid}» no tiene inicio_s/fin_s numéricos", 409)
            ini, fin = round(float(ini), 3), round(float(fin), 3)
            idx = elecciones.indice(catalogo.cargar(self.d))
            e = idx.get(f.get("archivo")) or idx.get(f.get("entrada")) or {}
            dur = e.get("duracion_s")
            if ini < 0 or fin <= ini or (_num(dur) and fin > dur + 0.05):
                limite = f" (el clip dura {dur} s)" if _num(dur) else ""
                return 400, {"errores": [f"límites no válidos: {ini}–{fin} s; inicio_s < fin_s y los dos dentro "
                                         f"del clip{limite}"]}
            if "estado" in cuerpo:
                f["estado"] = cuerpo["estado"]
            if "inicio_s" in cuerpo or "fin_s" in cuerpo:
                f.setdefault("inicio_auto_s", f.get("inicio_s"))
                f.setdefault("fin_auto_s", f.get("fin_s"))
                f["inicio_s"] = f[voces.INICIO_AUTOR] = ini
                f["fin_s"] = f[voces.FIN_AUTOR] = fin
            voces.guardar_frases(self.d, lista)
        return 200, {"frase": {k: f.get(k) for k in ("id", "archivo", "entrada", "texto", "estado", "inicio_s",
                                                     "fin_s", "inicio_auto_s", "fin_auto_s")}}

    # --- fotos ---
    def _avisos_fotos(self, sid, datos, tramo, error, entradas):
        if tramo is None:
            return [error]
        if not datos.get("fotos"):
            return []
        try:
            return mod_fotos.plan(datos, tramo, entradas, que=f"segmento «{sid}»")["avisos"]
        except ValueError as x:
            return [str(x)]

    # --- línea de tiempo (previsualización sin render) ---
    def api_linea(self):
        """El montaje tal como saldría con lo guardado, para reproducirlo en la página con los proxies, la copia
        ligera de cada canción y las vistas de las fotos, sin renderizar nada:
        {titulo, segmentos: [{id, tipo, titulo, inicio_s (en la línea), duracion_s, apertura_s, musica: {audio,
        desde_s, duracion_s, ganancia_db}, tomas | fotos, errores}]}. Un segmento que no se puede montar va con sus
        errores y sin tomas (no para la línea)."""
        from . import render
        p = self._proyecto()
        entradas = catalogo.cargar(self.d)
        idx = elecciones.indice(entradas)
        canciones = musica.cargar(self.d)
        vs = elecciones.voces_del_proyecto(self.d)
        celdas = self._celdas()
        res, t = [], 0.0
        for seg in p.get("segmentos", ()):
            sid = seg.get("id")
            x = {"id": sid, "tipo": seg.get("tipo"), "titulo": seg.get("titulo", ""), "inicio_s": round(t, 3),
                 "duracion_s": 0.0, "apertura_s": 0.0, "musica": None, "tomas": [], "fotos": [], "errores": []}
            tramo, error = self._tramo(sid, p, canciones)
            if tramo is None:
                x["errores"].append(error or "sin tramo de música")
                res.append(x)
                continue
            total = tramo["fin_s"] - tramo["inicio_s"]
            try:
                e = musica.buscar(canciones, tramo["cancion"])
            except ValueError:
                e = None
            a, b = tramo["inicio_s"], tramo["fin_s"]
            x["musica"] = {"cancion": tramo["cancion"], "audio": self._audio(e), "desde_s": a,
                           "duracion_s": round(total, 3), "ganancia_db": render.ganancia_musica(tramo, total),
                           # para dibujar la pista: la onda y los compases del tramo, en s desde su inicio
                           "energia": [{"t": round(p_["t"] - a, 3), "rms": p_["rms"]}
                                       for p_ in reducir_energia([q for q in (e or {}).get("energia") or ()
                                                                  if a <= q.get("t", -1) <= b], 600)],
                           "compases": [round(c_ - a, 3) for c_ in (musica.compases(e) if e and e.get("pulsos") else [])
                                        if a <= c_ <= b]}
            try:
                if seg.get("tipo") == "clips":
                    trozos = self._leer_estudio(sid, "clips") or []
                    r = elecciones.componer(trozos, tramo, entradas, vs)
                    x["apertura_s"] = r.get("apertura_s", 0.0)
                    for tm in r["tomas"]:
                        c = idx.get(tm["archivo"]) or {}
                        w, h = _dimensiones_catalogo(c)
                        x["tomas"].append(dict(tm, proxy=elecciones._proxy(self.d, c), aspecto=(w / h if w and h else None),
                                               hoja=self._hoja(c), duracion_clip_s=c.get("duracion_s"),
                                               descripcion=c.get("descripcion", "")))
                    if r["falta_s"] or r["sobra_s"]:
                        x["errores"].append(("falta" if r["falta_s"] else "sobra") +
                                            f" material: {round(r['falta_s'] or r['sobra_s'], 1)} s")
                else:
                    datos = self._leer_estudio(sid, "fotos") or {}
                    pl = mod_fotos.plan(dict(datos, compases_por_foto=datos.get("compases_por_foto") or 2),
                                        tramo, entradas)
                    for f in pl["fotos"]:
                        c = idx.get(f["archivo"]) or {}
                        cel = celdas.get(c.get("ruta"))
                        x["fotos"].append({"archivo": f["archivo"], "id": c.get("id"), "t_segmento_s": f["t_segmento_s"],
                                           "dur_s": f["dur_s"], "giro": f.get("giro", 0),
                                           "descripcion": c.get("descripcion", ""),
                                           "hoja": cel["hoja"] if cel else None,
                                           "celda": ({k: cel[k] for k in ("col", "fila", "cols", "filas")} if cel else None)})
            except ValueError as err:
                x["errores"].append(str(err))
            x["duracion_s"] = round(total + x["apertura_s"], 3)
            t += x["duracion_s"]
            res.append(x)
        return {"titulo": p.get("titulo", ""), "duracion_s": round(t, 3), "segmentos": res}

    VISTA_LADO = 1600

    def vista_foto(self, fid):
        """Nombre en vistas/ de la copia grande de la foto `fid` (id del catálogo); la hace si falta o si el original
        es más reciente. Nunca sirve el original: solo esta copia reducida (con la orientación EXIF aplicada)."""
        e = next((x for x in catalogo.cargar(self.d) if x.get("id") == fid), None)
        if e is None or e.get("tipo") != "foto" or not e.get("ruta") or not os.path.isfile(e["ruta"]):
            raise NoEncontrado("no encontrado")
        if not re.fullmatch(r"[\w.\-]+", fid):
            raise NoEncontrado("no encontrado")
        carpeta = os.path.join(self.d, "vistas")
        nombre = fid + ".jpg"
        destino = os.path.join(carpeta, nombre)
        with self.cerrojo_vistas:
            if not (os.path.isfile(destino) and os.path.getmtime(destino) >= os.path.getmtime(e["ruta"])):
                os.makedirs(carpeta, exist_ok=True)
                tmp = destino + ".en_curso.jpg"
                lado = self.VISTA_LADO
                r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-i", e["ruta"],
                                    "-frames:v", "1", "-vf",
                                    f"scale='min({lado},iw)':'min({lado},ih)':force_original_aspect_ratio=decrease,"
                                    "format=yuvj420p", "-q:v", "3", "-update", "1", tmp],
                                   capture_output=True, text=True, stdin=subprocess.DEVNULL)
                if r.returncode != 0 or not os.path.isfile(tmp):
                    if os.path.exists(tmp):
                        os.unlink(tmp)
                    raise ErrorApi("no se pudo preparar la foto en grande", 500)
                os.replace(tmp, destino)
        return nombre

    def api_fotos(self, sid):
        p = self._proyecto()
        seg = self._segmento(sid, "fotos", p)
        entradas = catalogo.cargar(self.d)
        idx = elecciones.indice(entradas)
        datos = self._leer_estudio(sid, "fotos")
        guardado = datos is not None
        datos = datos or {}
        eleccion = {"fotos": list(datos.get("fotos") or []), "final": datos.get("final"),
                    "compases_por_foto": datos.get("compases_por_foto") or seg.get("compases_por_foto")
                    or propuesta.COMPASES_POR_FOTO, "giros": dict(datos.get("giros") or {})}
        celdas = self._celdas()
        material = propuesta.material(seg, entradas, "foto")
        candidatas = [dict(self._ficha(e, idx, celdas), en_material=True) for e in material]
        vistas = {c["archivo"] for c in candidatas}
        for nombre in eleccion["fotos"]:       # elegidas que ya no están en el material del segmento
            if nombre not in vistas:
                e = idx.get(nombre)
                candidatas.append(dict(self._ficha(e, idx, celdas), en_material=False) if e else
                                  {"archivo": nombre, "en_material": False, "en_catalogo": False})
        tramo, error = self._tramo(sid, p)
        res = dict(eleccion, segmento=sid, titulo=seg.get("titulo", ""), guardado=guardado,
                   candidatas=candidatas, tramo_error=error, cancion=None, inicio_s=None, fin_s=None,
                   compas_s=None, compases_tramo=None,
                   avisos=self._avisos_fotos(sid, eleccion, tramo, error, entradas) if tramo else [])
        if tramo:
            res.update(cancion=tramo["cancion"], inicio_s=tramo["inicio_s"], fin_s=tramo["fin_s"],
                       compas_s=tramo["compas_s"], compases_tramo=len(mod_fotos._inicios_compas(tramo)) - 1)
        return res

    def guardar_fotos(self, sid, cuerpo):
        p = self._proyecto()
        self._segmento(sid, "fotos", p)
        datos = {k: cuerpo.get(k) for k in ("fotos", "final", "compases_por_foto", "giros")}
        errores = elecciones.validar_fotos(datos)
        entradas = catalogo.cargar(self.d)
        if not errores:
            idx = elecciones.indice(entradas)
            for f in datos["fotos"]:
                e = idx.get(f)
                if e is None:
                    errores.append(f"la foto «{f}» no está en el catálogo")
                elif e.get("tipo") != "foto":
                    errores.append(f"«{f}» no es una foto")
        if errores:
            return 400, {"errores": errores}
        with self.cerrojo:
            try:
                elecciones.guardar_fotos(self.d, sid, datos)
            except ValueError as x:
                return 400, {"errores": [str(x)]}
        tramo, error = self._tramo(sid, p)
        return 200, {"avisos": self._avisos_fotos(sid, datos, tramo, error, entradas)}

    # --- música ---
    def _cancion_web(self, e):
        return {"cancion": e.get("cancion"), "archivo": e.get("archivo"), "audio": self._audio(e),
                "ausente": bool(e.get("ausente")), "duracion_s": e.get("duracion_s"), "bpm": e.get("bpm"),
                "bpm_alternativo": e.get("bpm_alternativo"), "bpm_forzado": e.get("bpm_forzado"),
                "tiempos_compas": e.get("tiempos_compas") or musica.TIEMPOS_COMPAS, "compas_s": e.get("compas_s"),
                "fase_compas": e.get("fase_compas"), "fase_s": e.get("fase_s"), "pulsos": e.get("pulsos") or [],
                "compases": musica.compases(e) if e.get("pulsos") else [], "confianza": e.get("confianza"),
                "estribillo_s": e.get("estribillo_s"), "estribillo_auto": e.get("estribillo_auto"),
                "revisar": bool(e.get("revisar")), "energia": reducir_energia(e.get("energia"))}

    def api_musica(self):
        return {"canciones": [self._cancion_web(e) for e in musica.cargar(self.d)],
                "segmentos": elecciones.cargar_musica_estudio(self.d)["segmentos"]}

    def elegir_tramo(self, sid, cuerpo):
        """El tramo que elige el autor, de compás a compás, en estudio/musica.json con "auto": false."""
        p = self._proyecto()
        seg = self._segmento(sid, p=p)
        nombre, ini, fin = cuerpo.get("cancion"), cuerpo.get("inicio_s"), cuerpo.get("fin_s")
        if not isinstance(nombre, str) or not nombre:
            return 400, {"errores": ["falta «cancion»"]}
        if not (_num(ini) and _num(fin)):
            return 400, {"errores": ["«inicio_s» y «fin_s» deben ser números"]}
        canciones = musica.cargar(self.d)
        try:
            e = musica.buscar(canciones, nombre)
        except ValueError as x:
            return 400, {"errores": [str(x)]}
        dur = e.get("duracion_s") or 0
        if ini < 0 or fin <= ini or fin > dur + 0.5:
            return 400, {"errores": [f"tramo no válido: {ini}–{fin} s (la canción dura {dur} s)"]}
        try:
            t = musica.tramo(e, ini, fin)
        except ValueError as x:
            return 400, {"errores": [str(x)]}
        with self.cerrojo:
            me = elecciones.cargar_musica_estudio(self.d)
            me["segmentos"][sid] = {"cancion": e["cancion"],
                                    "tramo": {"inicio_s": t["inicio_s"], "fin_s": t["fin_s"]}, "auto": False}
            try:
                elecciones.guardar_musica_estudio(self.d, me)
            except ValueError as x:
                return 400, {"errores": [str(x)]}
        tramo, error = self._tramo(sid, p, canciones)
        entradas = catalogo.cargar(self.d)
        tipo = "fotos" if seg.get("tipo") == "fotos" else "clips"
        try:
            datos = self._leer_estudio(sid, tipo)
        except ErrorApi as x:
            datos, avisos = None, [str(x)]
        else:
            avisos = []
        if tramo is None:
            avisos = [error]
        elif datos is not None and tipo == "fotos":
            avisos = self._avisos_fotos(sid, datos, tramo, None, entradas)
        elif datos is not None:
            vs = elecciones.voces_del_proyecto(self.d)
            errores = elecciones.validar(datos, tramo, vs)
            try:
                avisos = errores or elecciones.componer(datos, tramo, entradas, vs)["avisos"]
            except ValueError as x:
                avisos = [str(x)]
        return 200, {"segmento": sid, "cancion": e["cancion"], "inicio_s": t["inicio_s"], "fin_s": t["fin_s"],
                     "duracion_s": round(t["fin_s"] - t["inicio_s"], 3),
                     "compases": (len(t["pulsos"]) - 1) // t["tiempos_compas"],
                     "estribillo_s": t.get("estribillo_s"), "auto": False, "avisos": avisos}

    def ajustar_musica(self, cuerpo):
        nombre = cuerpo.get("cancion")
        if not isinstance(nombre, str) or not nombre or "estribillo_s" not in cuerpo:
            return 400, {"errores": ["el cuerpo debe ser {\"cancion\": ..., \"estribillo_s\": s o null}"]}
        est = cuerpo["estribillo_s"]
        if est is not None and not _num(est):
            return 400, {"errores": ["«estribillo_s» debe ser un número o null"]}
        with self.cerrojo:
            try:
                e = (musica.ajustar_en_proyecto(self.d, nombre, sin_estribillo=True) if est is None
                     else musica.ajustar_en_proyecto(self.d, nombre, estribillo=est))
            except ValueError as x:
                return 400, {"errores": [str(x)]}
        return 200, {"cancion": self._cancion_web(e)}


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
                if not p[1].lower().endswith(ext):
                    return self._error(404, "no encontrado")
                return self._archivo(os.path.join(self.server.d, p[0]), [p[1]], rango=rango)
            if p[0] == "vistas" and len(p) == 2 and p[1].lower().endswith(".jpg"):
                nombre = self.server.vista_foto(p[1][:-4])
                return self._archivo(os.path.join(self.server.d, "vistas"), [nombre])
            if p[0] == "api":
                return self._api_get(p[1:])
            self._error(404, "no encontrado")
        except ErrorApi as x:
            self._error(x.estado, str(x))
        except Exception as x:      # noqa: BLE001 — cualquier fallo es un 500 en JSON, nunca un cierre mudo
            self._fallo(x)

    def _api_get(self, p):
        srv = self.server
        if p == ["proyecto"]:
            return self._json(200, srv.api_proyecto())
        if p == ["musica"]:
            return self._json(200, srv.api_musica())
        if p == ["linea"]:
            return self._json(200, srv.api_linea())
        if p == ["frases"]:
            q = parse_qs(urlsplit(self.path).query)
            sid = (q.get("segmento") or [None])[0]
            if not sid:
                return self._error(400, "falta ?segmento=<id>")
            return self._json(200, srv.api_frases(sid))
        if len(p) == 2 and p[0] == "segmento":
            return self._json(200, srv.api_segmento(p[1]))
        if len(p) == 2 and p[0] == "catalogo":
            return self._json(200, srv.api_catalogo(p[1]))
        if len(p) == 2 and p[0] == "fotos":
            return self._json(200, srv.api_fotos(p[1]))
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
            if sid is not None and accion != "frase":
                srv._segmento(sid, "clips" if accion in ("guardar", "vista") else
                              "fotos" if accion == "fotos" else None)
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._rechazar(415, "el cuerpo debe ser application/json")
            if self.headers.get("Transfer-Encoding"):
                return self._rechazar(411, "hace falta Content-Length (sin Transfer-Encoding)")
            try:
                n = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._rechazar(411, "falta Content-Length")
            if n < 0 or n > MAX_BODY:
                return self._rechazar(413, "cuerpo demasiado grande")
            crudo = self.rfile.read(n)
            try:
                d = json.loads(crudo.decode("utf-8"), parse_constant=_sin_constantes)
            except ValueError:
                d = None
            if not isinstance(d, dict):
                return self._error(400, "el cuerpo debe ser un objeto JSON")
            if accion in ("guardar", "vista"):
                if "trozos" not in d:
                    return self._error(400, "el cuerpo debe ser un JSON con {\"trozos\": [...]}")
                if accion == "vista":
                    return self._json(200, srv.vista(sid, d["trozos"]))
                estado, cuerpo = srv.guardar_segmento(sid, d["trozos"])
            elif accion == "fotos":
                estado, cuerpo = srv.guardar_fotos(sid, d)
            elif accion == "frase":
                estado, cuerpo = srv.guardar_frase(sid, d)
            elif accion == "ajustar":
                estado, cuerpo = srv.ajustar_musica(d)
            else:
                estado, cuerpo = srv.elegir_tramo(sid, d)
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
