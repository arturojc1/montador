"""La lógica de la API del estudio, sin red: lee y escribe las elecciones del proyecto (escenas de cada segmento
`clips`, frases, fotos, música) y devuelve diccionarios. La comparten el servidor HTTP (estudio.py) y `montador rpc`:
ambos entran por `Api.llamar(op, args) -> (estado, cuerpo)`. Los errores son {"errores": [mensaje, ...]}.

Operaciones (op: args):
  proyecto: {}                 segmento: {sid}               vista: {sid, trozos}       guardar: {sid, trozos}
  catalogo: {sid}              frases: {segmento}            frase: {fid, cuerpo}       fotos: {sid}
  guardar_fotos: {sid, cuerpo} musica: {}                    ajustar: {cuerpo}          tramo: {sid, cuerpo}
  linea: {}                    vista_foto: {fid} -> {"ruta": "vistas/<fid>.jpg"} (relativa al proyecto)
  picos: {audio: "audio/<f>.mp3"} -> {"picos": "audio/<f>.picos"} (los genera si faltan; ver picos.py)
  fotograma_guardar: {t_s} -> {ruta}   (la imagen del montaje en ese segundo de la Línea, en 4K, en Montajes/<título>/Fotogramas)
  fotograma: {archivo, t_s?} -> {imagen: "data:image/jpeg;base64,…"}   (sin corregir; de un vídeo, en t_s del clip)
  seguir: {archivo, entrada_s, salida_s, t_s, zona, optica?, velocidad?, camara?} -> {sigue: [[s, x, y]…], perdido}   (el recorrido de una zona de color o, con `camara`, el de un encuadre; ver seguir.py)
  corregir: {archivo, entrada_s, salida_s, color?, audio?, optica?, velocidad?, rampa?, recuadro?, encuadre?, ligero?} -> {ruta, desde_s}   (la copia corregida; ver corregidos.py)
  mudas: {rutas: [ruta de un proxy o de una copia corregida]} -> {mudas: {ruta: la de su copia sin sonido, o null}}   (ver proxies.py)
  titulo: {titulo} -> {imagen: "data:image/png;base64,…"}   (el texto sobre la imagen, transparente; ver titulos.py)
  luts: {} -> {luts: [nombre]}; lut: {nombre} -> {nombre, tabla}; lut_anadir: {nombre, texto} -> {nombre, luts}   (LUT .cube; ver biblioteca.py)
  versiones: {} -> {versiones: [...]}; version: {accion: guardar|volver|renombrar|borrar, id?, nombre?} -> {versiones, id? o lote?, guardada?}   (ver versiones.py)
  aspectos: {} -> {aspectos: {nombre: color}}; aspecto_guardar: {nombre, color, sustituir?} y aspecto_quitar: {nombre} -> {aspectos}   (de todos los proyectos)
            {archivo, color} -> {ruta}   (de una foto)
  revelado: {archivo, t_s?, revelado?} -> {perfiles: [[clave, nombre]], luts, revelado, misma_camara, sugerido?, imagen?}   (cómo quedaría; ver revelado.py)
  revelar: {archivo, revelado} -> {archivo, revelado, proxy}   (rehace la copia de la vista previa: tarda lo que un proxy)
  banco_guardar: {corrida, nivel, datos} -> {ruta}   (el modo banco de la página; solo en un proyecto `banco: true`)
  estado: {} -> {ficheros: {rel: rev}, conjuntos: {musica, proyecto}}   (el sondeo del estudio web; no escribe)

Revisión: las lecturas segmento, fotos, musica, frases y proyecto devuelven `rev` (revision.rev_de de los ficheros que
las respaldan). guardar, guardar_fotos, frase, tramo y ajustar aceptan `rev_base` (y `forzar: true`) y, dentro del
cerrojo, si la revisión actual es otra devuelven 409 {errores, rev, cambiado_fuera: true} sin escribir. Los guardados
200 devuelven la `rev` nueva.
"""
import contextlib
import json
import math
import os
import re
import subprocess
import threading

from . import a_medida, aislar, catalogo, corregidos, elecciones, encadenado, encuadre, subtitulos, titulos, fotos as mod_fotos, mezcla, musica, picos as mod_picos, propuesta, proxies, proyecto, revision, voces

MAX_PUNTOS_ENERGIA = 400
_REVELANDO = threading.Lock()


CAMBIADO_FUERA = "ha cambiado fuera del estudio"
REV_PROYECTO = ["proyecto.json", os.path.join(elecciones.DIR_ESTUDIO, elecciones.MUSICA_ESTUDIO)]
REV_MUSICA = [os.path.join(elecciones.DIR_ESTUDIO, elecciones.MUSICA_ESTUDIO), "musica.json"]   # tramos y canciones
REV_FRASES = ["frases.json"]

OPS_CON_REV = ("guardar", "guardar_fotos", "frase", "tramo", "ajustar")   # aceptan rev_base y forzar

ACCIONES_FOTOS = ("fotos_orden", "foto_estado", "foto_giro", "foto_final", "fotos_compases", "foto_zoom",
                  "foto_fundido_imagen", "foto_color", "foto_encuadre", "foto_titulo", "foto_narracion", "foto_marcador")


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


SONIDO_POR_DEFECTO = {"volumen_db": 0, "duck_db": -14, "fundido_entrada_s": 0, "fundido_salida_s": 0}
# efectos de una toma de la Línea cuando el trozo no dice otra cosa (`sonido` se calcula aparte: depende de `voz`)
EFECTOS_POR_DEFECTO = {"nivel_db": elecciones.NIVEL_DEFECTO_DB, "zoom": "ninguno",
                       "zoom_pct": elecciones.ZOOM_PCT_DEFECTO, "fundido_img_entrada_s": 0, "fundido_img_salida_s": 0, "encadenado_s": 0}
# y los de una foto: sin `zoom`, el zoom lento de siempre (None)
EFECTOS_FOTO_POR_DEFECTO = dict(EFECTOS_POR_DEFECTO, zoom=None)
EFECTOS_FOTO_POR_DEFECTO.pop("nivel_db")


def _limpiar(trozos):
    """Quita los campos de pantalla: solo quedan los de elecciones.CAMPOS y OPCIONALES (los que falten los señala
    validar), y la basura de sonido (con `voz` true no cuentan `sonido` ni `nivel_db`)."""
    if not isinstance(trozos, list):
        return trozos
    campos = elecciones.CAMPOS + elecciones.OPCIONALES
    return [elecciones.normalizar_sonido({k: t[k] for k in campos if k in t}) if isinstance(t, dict) else t
            for t in trozos]


def reducir_energia(energia, maximo=MAX_PUNTOS_ENERGIA):
    """La curva [{t, rms}] en `maximo` puntos como mucho: el máximo de cada grupo, con el t de su primer punto."""
    energia = [x for x in energia or () if isinstance(x, dict) and _num(x.get("t")) and _num(x.get("rms"))]
    if len(energia) <= maximo:
        return [{"t": round(x["t"], 3), "rms": round(x["rms"], 4)} for x in energia]
    k = math.ceil(len(energia) / maximo)
    return [{"t": round(energia[i]["t"], 3), "rms": round(max(x["rms"] for x in energia[i:i + k]), 4)}
            for i in range(0, len(energia), k)]


class Api:
    """Las operaciones sobre el proyecto `d`; ni sabe de HTTP ni de procesos."""

    def __init__(self, d):
        self.d = os.path.abspath(d)
        self.lotes = True                    # cada guardado deja un lote de deshacer (edicion.py lo quita: lleva el suyo)
        self.cerrojo = threading.Lock()      # las escrituras (leer, cambiar y guardar) van de una en una
        self.picos_fallidos = {}                  # (audio, mtime del mp3) -> mensaje: no se reintenta hasta que cambie
        self._fotograma = threading.Lock()       # un fotograma a la vez: cada uno es una pieza en 4K
        self.cerrojo_vistas = threading.Lock()   # las copias grandes de las fotos, de una en una

    @contextlib.contextmanager
    def _escritura(self):
        """Una escritura (leer, cambiar y guardar): de una en una en este proceso y, con el cerrojo de fichero, entre
        procesos (el CLI, otra ventana). Reentrante: `edicion` vuelve a pedir el cerrojo de fichero sin bloquearse."""
        with self.cerrojo, revision.cerrojo_proyecto(self.d):
            yield

    def _rev(self, ficheros):
        return revision.rev_de(self.d, ficheros)

    def _rev_segmento(self, sid):
        return self._rev([elecciones.ruta_rel(sid)])

    def _conflicto(self, rev_base, forzar, ficheros):
        """Dentro del cerrojo: (409, cuerpo) si el cliente leyó otra versión de `ficheros` y no fuerza; si no, None.
        Sin `rev_base` (clientes antiguos, CLI) no se comprueba nada."""
        if rev_base is None or forzar:
            return None
        actual = self._rev(ficheros)
        if actual == rev_base:
            return None
        return 409, {"errores": [CAMBIADO_FUERA], "rev": actual, "cambiado_fuera": True}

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

    def picos(self, a):
        """Op `picos` {audio: "audio/<f>.mp3"} -> {"picos": "audio/<f>.picos"}: deja los picos de onda junto a la
        copia ligera (los genera si faltan o si la copia es más reciente). Solo ficheros de audio/ que existan."""
        if not (isinstance(a, str) and re.fullmatch(r"audio/[^/\\]+\.mp3", a) and not a.startswith("audio/.")
                and os.path.isfile(os.path.join(self.d, a))):
            raise NoEncontrado("no encontrado")
        rel = mod_picos.ruta_de(a)
        destino = os.path.join(self.d, rel)
        origen = os.path.join(self.d, a)
        with self.cerrojo_vistas:
            if not mod_picos.al_dia(destino, origen):
                clave = (a, os.path.getmtime(origen))
                if clave in self.picos_fallidos:        # ya falló con este mp3: no se relanza ffmpeg en cada petición
                    raise ErrorApi(self.picos_fallidos[clave], 422)
                try:
                    mod_picos.generar(origen, destino)
                except (RuntimeError, OSError) as x:
                    msg = f"no se pueden calcular los picos de {a}: {x}"
                    self.picos_fallidos[clave] = msg
                    raise ErrorApi(msg, 422) from None
        return {"picos": rel}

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
        rev = self._rev(REV_PROYECTO)       # antes de leer: si cambia entremedias, la rev queda vieja (409 de más, no de menos)
        p = self._proyecto()
        me = elecciones.cargar_musica_estudio(self.d)["segmentos"]
        res = []
        for s in p.get("segmentos", ()):
            sid = s.get("id")
            m = me.get(sid) or {}
            tr = m.get("tramo") if isinstance(m.get("tramo"), dict) else None
            dur = (round(a_medida.duracion(tr["inicio_s"], tr["fin_s"], tr.get("saltos")), 3)
                   if tr and _num(tr.get("inicio_s")) and _num(tr.get("fin_s")) else None)
            res.append({"id": sid, "tipo": s.get("tipo"), "titulo": s.get("titulo", ""),
                        "cancion": m.get("cancion") or s.get("cancion"), "auto": m.get("auto") if m else None,
                        "tramo": {"inicio_s": tr.get("inicio_s"), "fin_s": tr.get("fin_s")} if tr else None,
                        "duracion_s": dur, "guardado": self._guardado(sid)})
        return {"titulo": p.get("titulo", ""), "segmentos": res, "rev": rev}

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
        rev = self._rev_segmento(sid)       # antes de leer los datos
        entradas = catalogo.cargar(self.d)
        idx = elecciones.indice(entradas)
        vs = elecciones.voces_del_proyecto(self.d)
        guardados = self._leer_estudio(sid, "clips")
        trozos = guardados or []
        canciones = musica.cargar(self.d)
        tramo, error = self._tramo(sid, p, canciones)
        res = {"segmento": sid, "rev": rev, "titulo": seg.get("titulo", ""), "guardado": guardados is not None,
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

    def _con_lote(self, ficheros, fn):
        """`fn()` con la instantánea de `ficheros` en un lote (bajo el cerrojo, que ya tiene quien llama)."""
        if not self.lotes:
            return fn()
        from . import edicion
        with edicion.lote_propio():
            return edicion.con_lote(self.d, ficheros, fn)

    def guardar_segmento(self, sid, trozos, rev_base=None, forzar=False):
        """-> (estado HTTP, cuerpo). Con `rev_base`: 409 {cambiado_fuera} si estudio/<sid>.json ya no es el que leyó."""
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
        with self._escritura():
            fuera = self._conflicto(rev_base, forzar, [elecciones.ruta_rel(sid)])
            if fuera:
                return fuera
            try:
                self._con_lote([elecciones.ruta_rel(sid)], lambda: elecciones.guardar(self.d, sid, trozos, tramo, vs))
            except ValueError as x:
                return 400, {"errores": [str(x)]}
            rev = self._rev_segmento(sid)
        try:
            avisos = elecciones.componer(trozos, tramo, entradas, vs)["avisos"]
        except ValueError as x:
            avisos = [str(x)]
        return 200, {"avisos": avisos, "rev": rev}

    # --- catálogo ---
    def api_catalogo(self, sid):
        seg = self._segmento(sid)
        entradas = catalogo.cargar(self.d)
        idx = elecciones.indice(entradas)
        tipo = "foto" if seg.get("tipo") == "fotos" else "video"
        celdas = self._celdas() if tipo == "foto" else {}
        return [self._ficha(e, idx, celdas) for e in propuesta.material(seg, entradas, tipo)]

    def api_archivos(self):
        """Todos los vídeos y fotos del proyecto, por fecha, para elegir qué se pone en un recuadro. Un vídeo sin proxy no se puede enseñar."""
        entradas = catalogo.cargar(self.d)
        idx = elecciones.indice(entradas)
        return {"archivos": [{"archivo": elecciones.clave(e, idx), "id": e.get("id"), "tipo": e["tipo"], "dia": e.get("dia"), "duracion_s": e.get("duracion_s"),
                              "descripcion": e.get("descripcion", ""), "proxy": elecciones._proxy(self.d, e) if e["tipo"] == "video" else None,
                              "aspecto": proxies.aspecto(e)}
                             for e in sorted(entradas, key=lambda e: e.get("fecha") or "") if e.get("tipo") in ("video", "foto")]}

    def api_material(self, sid):
        """El cajón de material: los vídeos del segmento por orden de grabación, cada uno con sus trozos del estudio
        como `rangos` [{ref, entrada_s, salida_s, estado, voz, tras (None, "inicio" o {archivo, entrada_s}), comentario}] (vacío si no tiene ninguno). Barato: no compone nada.
        {sid, material: [{archivo, id, proxy, hoja, duracion_s, fecha, hora, dia, descripcion, etiquetas, hitos, rangos}]}. `hitos`: lo que
        pasa y lo que se dice en el vídeo, [{s (None si no se sabe), texto}], para buscar en él."""
        from .edicion import ref_de
        seg = self._segmento(sid, "clips")
        entradas = catalogo.cargar(self.d)
        idx = elecciones.indice(entradas)
        trozos = self._leer_estudio(sid, "clips") or []
        por_archivo = {}
        for t in trozos:
            por_archivo.setdefault(t["archivo"], []).append(
                {"ref": ref_de(sid, t), "entrada_s": t["entrada_s"], "salida_s": t["salida_s"],
                 "estado": t.get("estado"), "voz": bool(t.get("voz")), "sonido": t.get("sonido"), "tras": t.get("tras"),
                 "comentario": t.get("comentario") or ""})
        dicho = {}
        for x in voces.cargar_frases(self.d):
            dicho.setdefault(x.get("entrada"), []).append({"s": x.get("inicio_s"), "texto": x.get("texto") or ""})
        res = []
        for e in propuesta.material(seg, entradas, "video"):
            f = self._ficha(e, idx, {})
            pasa = [{"s": elecciones.segundos(m), "texto": m} for m in f["momentos"] if isinstance(m, str)]
            fecha = f["fecha"] or ""
            res.append({"archivo": f["archivo"], "id": f["id"], "proxy": f["proxy"], "hoja": f["hoja"],
                        "duracion_s": f["duracion_s"], "fecha": fecha, "hora": fecha[11:16], "dia": f["dia"],
                        "descripcion": f["descripcion"], "etiquetas": list(e.get("etiquetas") or ()), "hitos": pasa + dicho.get(e.get("id"), []),
                        "rangos": sorted(por_archivo.get(f["archivo"], ()), key=lambda r: r["entrada_s"])})
        return {"sid": sid, "material": res}

    # --- frases ---
    def api_frases(self, sid):
        seg = self._segmento(sid, "clips")
        rev = self._rev(REV_FRASES)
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
        return {"segmento": sid, "frases": res, "rev": rev}

    def guardar_frase(self, fid, cuerpo, rev_base=None, forzar=False):
        """Estado y límites de una frase, retocados por el autor, en frases.json (bajo el cerrojo). Los límites
        quedan en inicio_s/fin_s (y en inicio_autor_s/fin_autor_s, que catalogar conserva); los primeros límites
        automáticos, en inicio_auto_s/fin_auto_s."""
        campos = {"estado", "inicio_s", "fin_s", "texto"}
        if not cuerpo or set(cuerpo) - campos:
            return 400, {"errores": ["el cuerpo debe ser {\"estado\", \"inicio_s\", \"fin_s\", \"texto\"} (alguno de ellos)"]}
        if "estado" in cuerpo and cuerpo["estado"] not in voces.ESTADOS_FRASE:
            return 400, {"errores": [f"«estado» debe ser {', '.join(voces.ESTADOS_FRASE)}"]}
        if "texto" in cuerpo and not (isinstance(cuerpo["texto"], str) and len(cuerpo["texto"]) <= 1000):
            return 400, {"errores": ["«texto» debe ser un texto de 1000 letras como mucho"]}
        for k in ("inicio_s", "fin_s"):
            if k in cuerpo and not _num(cuerpo[k]):
                return 400, {"errores": [f"«{k}» debe ser un número"]}
        with self._escritura():
            fuera = self._conflicto(rev_base, forzar, REV_FRASES)
            if fuera:
                return fuera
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
            if "texto" in cuerpo:
                f.setdefault("texto_auto", f.get("texto", ""))
                f["texto"] = f[voces.TEXTO_AUTOR] = " ".join(cuerpo["texto"].split()) or f["texto_auto"]
            self._con_lote(["frases.json"], lambda: voces.guardar_frases(self.d, lista))
            rev = self._rev(REV_FRASES)
        return 200, {"rev": rev, "frase": {k: f.get(k) for k in ("id", "archivo", "entrada", "texto", "estado", "inicio_s",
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
        from . import color, montaje, render
        p = self._proyecto()
        # las duraciones salen de la misma función que las exportaciones: los mismos fotogramas
        # y se reutiliza lo que calcula (el tramo y la composición de cada segmento), no se hace dos veces
        detalle = {}
        frames = [fr for _, fr, _e in montaje.frames_linea(self.d, p, detalle=detalle)]
        entradas = catalogo.cargar(self.d)
        idx = elecciones.indice(entradas)
        canciones = musica.cargar(self.d)
        vs = elecciones.voces_del_proyecto(self.d)
        celdas = self._celdas()
        suyo = color.del_montaje(p.get("color"))
        res, t_f = [], 0
        for seg, fr in zip(p.get("segmentos", ()), frames):
            sid = seg.get("id")
            x = {"id": sid, "tipo": seg.get("tipo"), "titulo": seg.get("titulo", ""), "inicio_s": round(t_f / render.FPS, 3),
                 "duracion_s": 0.0, "apertura_s": 0.0, "musica": None, "tomas": [], "fotos": [], "errores": []}
            previo = detalle.get(sid)
            tramo, error = (previo["tramo"], previo["error"]) if previo else self._tramo(sid, p, canciones)
            if tramo is None:
                x["errores"].append(error or "sin tramo de música")
                res.append(x)
                continue
            total = tramo["fin_s"] - tramo["inicio_s"]
            try:
                e = tramo.get("a_medida") or musica.buscar(canciones, tramo["cancion"])
                if tramo.get("a_medida"):
                    a_medida.preparar(self.d, e)
            except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError):      # sin su copia, el segmento sale igual, pero sin música
                pass
            a, b = tramo["inicio_s"], tramo["fin_s"]
            x["musica"] = {"cancion": tramo["cancion"], "audio": self._audio(e), "desde_s": a,
                           "duracion_s": round(total, 3), "ganancia_db": render.ganancia_musica(tramo, total),
                           # para dibujar la pista: la onda y los compases del tramo, en s desde su inicio
                           "energia": [{"t": round(p_["t"] - a, 3), "rms": p_["rms"]}
                                       for p_ in reducir_energia([q for q in (e or {}).get("energia") or ()
                                                                  if a <= q.get("t", -1) <= b], 600)],
                           "compases": [round(c_ - a, 3) for c_ in (musica.compases(e) if e and e.get("pulsos") else [])
                                        if a <= c_ <= b],
                           **({"puntos": tramo["puntos"]} if tramo.get("puntos") else {}),
                           **({"a_medida": True} if tramo.get("a_medida") else {})}
            try:
                if seg.get("tipo") == "clips":
                    if previo and previo["compuesto"] is not None:
                        r = previo["compuesto"]
                    else:
                        trozos = self._leer_estudio(sid, "clips") or []
                        r = elecciones.componer(trozos, tramo, entradas, vs)
                    x["apertura_s"] = r.get("apertura_s", 0.0)
                    for i_, tm in enumerate(r["tomas"]):
                        c = idx.get(tm["archivo"]) or {}
                        antes = encadenado.anterior(r["tomas"][i_ - 1]) if i_ and encadenado.de(tm) else None
                        x["tomas"].append({**SONIDO_POR_DEFECTO, **EFECTOS_POR_DEFECTO, **tm,
                                           "sonido": elecciones.sonido_de(tm), "proxy": elecciones._proxy(self.d, c),
                                           "proxy_ligero": proxies.ruta_ligero(self.d, c) if c else None,
                                           **({"previo": antes} if antes else {}),
                                           **({"corregido": corregidos.estado(self.d, c, tm, antes and (idx.get(antes["archivo"]), antes))}
                                              if c and (antes or suyo or tm.get("color") or tm.get("audio") or tm.get("optica") or tm.get("velocidad") or tm.get("rampa") or tm.get("recuadro") or tm.get("encuadre")) else {}),
                                           **({"revelado": c["revelado"]} if c.get("revelado") else {}),
                                           "aspecto": proxies.aspecto(c), "hoja": self._hoja(c),
                                           "duracion_clip_s": c.get("duracion_s"),
                                           **({"rotulos": subs} if (subs := subtitulos.de_toma(tm)) else {}),
                                           **self._voz_en_off(tm),
                                           "descripcion": c.get("descripcion", "")})
                    if r["falta_s"] or r["sobra_s"]:
                        x["errores"].append(("falta" if r["falta_s"] else "sobra") +
                                            f" material: {round(r['falta_s'] or r['sobra_s'], 1)} s")
                else:
                    datos = self._leer_estudio(sid, "fotos") or {}
                    x["compases_por_foto"] = datos.get("compases_por_foto") or 2
                    pl = mod_fotos.plan(dict(datos, compases_por_foto=datos.get("compases_por_foto") or 2),
                                        tramo, entradas)
                    for f in pl["fotos"]:
                        c = idx.get(f["archivo"]) or {}
                        cel = celdas.get(c.get("ruta"))
                        x["fotos"].append({"archivo": f["archivo"], "id": c.get("id"), "t_segmento_s": f["t_segmento_s"],
                                           "dur_s": f["dur_s"], "giro": f.get("giro", 0),
                                           **EFECTOS_FOTO_POR_DEFECTO, **{k: f[k] for k in elecciones.IMAGEN if k in f},
                                           "final": f["archivo"] == datos.get("final"),
                                           **({"aspecto": mod_fotos.aspecto(c["ruta"])} if (f.get("encuadre") or f.get("giro")) and c.get("ruta") else {}),
                                           **({"corregida": corregidos.estado_foto(self.d, c["id"], f.get("color"), corregidos.fondo_foto(f))}
                                              if c.get("id") and (suyo or f.get("color") or corregidos.fondo_foto(f) is not None) else {}),
                                           **self._voz_en_off(f),
                                           "descripcion": c.get("descripcion", ""),
                                           "hoja": cel["hoja"] if cel else None,
                                           "celda": ({k: cel[k] for k in ("col", "fila", "cols", "filas")} if cel else None)})
            except ValueError as err:
                x["errores"].append(str(err))
            x["duracion_s"] = round((fr or 0) / render.FPS, 3)
            t_f += fr or 0
            res.append(x)
        return {"titulo": p.get("titulo", ""), "duracion_s": round(t_f / render.FPS, 3), "subtitulos": p.get("subtitulos") is True,
                "mezcla": mezcla.limpia(p.get("mezcla")), "bandas": p.get("bandas") if mezcla.banda_valida(p.get("bandas")) else None, "color": suyo or None,
                "aislar": aislar.disponible(), "segmentos": res}

    # --- corrección de color y sonido ---
    def _del_catalogo(self, archivo):
        e = elecciones.indice(catalogo.cargar(self.d)).get(archivo) if isinstance(archivo, str) else None
        if e is None:
            raise NoEncontrado("ese archivo no está en el catálogo")
        return e

    def imagen_titulo(self, a):
        """Op `titulo`: el título dibujado como saldrá en el montaje, en una imagen transparente para la vista previa."""
        t = a.get("titulo")
        error = titulos.invalido(t)
        if error:
            raise ErrorApi(error)
        try:
            return {"imagen": titulos.png_datos(t)}
        except (RuntimeError, OSError) as x:
            raise ErrorApi(str(x), 422) from None

    def fotograma_guardar(self, a):
        """Op `fotograma_guardar`: la imagen del montaje en el segundo `t_s` de la Línea, en 4K, en Montajes/<título>/Fotogramas."""
        if not _num(a.get("t_s")) or a["t_s"] < 0:
            raise ErrorApi("falta «t_s», el instante de la línea de tiempo")
        from . import montaje
        if not self._fotograma.acquire(blocking=False):
            raise ErrorApi("ya se está guardando un fotograma", 409)
        try:
            return {"ruta": montaje.fotograma(self.d, a["t_s"])}
        except (RuntimeError, OSError, ValueError) as x:
            raise ErrorApi(str(x), 422) from None
        finally:
            self._fotograma.release()

    def fotograma(self, a):
        """Op `fotograma`: la imagen que se está ajustando, sin corregir."""
        e = self._del_catalogo(a.get("archivo"))
        try:
            if e.get("tipo") == "foto":
                return {"imagen": corregidos.fotograma(os.path.join(self.d, "vistas", self.vista_foto(e["id"])))}
            if not _num(a.get("t_s")) or a["t_s"] < 0:
                raise ErrorApi("falta «t_s», el instante del clip")
            rel = elecciones._proxy(self.d, e)
            if not rel:
                raise NoEncontrado("el clip no tiene proxy")
            return {"imagen": corregidos.fotograma(os.path.join(self.d, rel), a["t_s"])}
        except (RuntimeError, OSError) as x:
            raise ErrorApi(str(x), 422) from None

    def corregir(self, a):
        """Op `corregir`: hace (si falta) la copia corregida de una toma o de una foto y dice cuál es."""
        from . import audio as mod_audio, color as mod_color, optica as mod_optica, velocidad as mod_velocidad
        e = self._del_catalogo(a.get("archivo"))
        mods = {"color": mod_color, "audio": mod_audio, "optica": mod_optica}
        t = {k: a[k] for k in mods if a.get(k)}
        malo = next((m for k in t if (m := mods[k].invalido(t[k]))), None)
        if not malo and a.get("velocidad") is not None:
            malo = mod_velocidad.invalida(a["velocidad"])
            t["velocidad"] = a["velocidad"]
        if not malo and a.get("rampa") is not None:
            malo = mod_velocidad.rampa_invalida(a["rampa"])
            t["rampa"] = a["rampa"]
        if not malo and a.get("lenta") is not None:
            malo = mod_velocidad.lenta_invalida(a["lenta"])
            t["lenta"] = a["lenta"]
        if malo:
            raise ErrorApi(malo)
        try:
            if e.get("tipo") == "foto":
                self.vista_foto(e["id"])
                if malo := encuadre.invalido(a.get("encuadre") or {}):
                    raise ErrorApi(malo)
                r = corregidos.hacer_foto(self.d, e["id"], t.get("color"), corregidos.fondo_foto(a))
            else:
                if not (_num(a.get("entrada_s")) and _num(a.get("salida_s")) and 0 <= a["entrada_s"] < a["salida_s"]):
                    raise ErrorApi("entrada_s y salida_s deben ser el rango de la toma")
                t.update({k: a[k] for k in ("encadenado_s", "transicion", "zoom", "zoom_pct", "recuadro", "encuadre") if a.get(k)})
                previo = self._previo(a["previo"]) if a.get("previo") and encadenado.de(t) else None
                if malo := elecciones._sonido_invalido(t):
                    raise ErrorApi(malo)
                for x in (t, previo[1] if previo else {}):          # la vista de la foto de un recuadro se hace la primera vez
                    if x.get("recuadro") and (f := self._del_catalogo(x["recuadro"]["archivo"])).get("tipo") == "foto":
                        self.vista_foto(f["id"])
                r = corregidos.hacer(self.d, e, dict(t, entrada_s=a["entrada_s"], salida_s=a["salida_s"]), bool(a.get("ligero")), previo)
        except (RuntimeError, OSError, ValueError) as x:
            raise ErrorApi(f"no se pudo preparar la copia corregida: {x}", 422) from None
        if r is None:
            raise ErrorApi("no hay nada que corregir")
        return r

    def seguir(self, a):
        """Op `seguir`: por dónde va lo que hay dentro de una zona de color, sin guardar nada."""
        from . import color as mod_color, optica as mod_optica, seguir as mod_seguir, velocidad as mod_velocidad
        e = self._del_catalogo(a.get("archivo"))
        z = a.get("zona")
        if e.get("tipo") == "foto":
            raise ErrorApi("en una foto no hay nada que seguir")
        if not all(_num(a.get(k)) for k in ("entrada_s", "salida_s", "t_s")) or not 0 <= a["entrada_s"] < a["salida_s"]:
            raise ErrorApi("entrada_s y salida_s deben ser el rango de la toma, y t_s el instante en que se colocó la zona")
        malo = mod_color.invalido({"zonas": [z]}) or (mod_optica.invalido(a["optica"]) if a.get("optica") else None)
        if not malo and a.get("velocidad") is not None:
            malo = mod_velocidad.invalida(a["velocidad"])
        if malo:
            raise ErrorApi(malo)
        try:
            return (mod_seguir.camara if a.get("camara") else mod_seguir.ruta)(self.d, e, {k: a[k] for k in ("entrada_s", "salida_s", "optica", "velocidad") if a.get(k) is not None}, z, a["t_s"])
        except (RuntimeError, OSError, ValueError) as x:
            raise ErrorApi(f"no se pudo seguir: {x}", 422) from None

    def _previo(self, p):
        """(clip, toma) de la toma anterior, con la que se funde la que se está preparando."""
        if not (isinstance(p, dict) and _num(p.get("entrada_s")) and _num(p.get("salida_s")) and 0 <= p["entrada_s"] < p["salida_s"]):
            raise ErrorApi("previo debe ser la toma anterior: archivo, entrada_s y salida_s")
        p = {k: p[k] for k in encadenado.DEL_ANTERIOR if k in p}
        if malo := elecciones._sonido_invalido(p):
            raise ErrorApi(f"previo: {malo}")
        return self._del_catalogo(p.get("archivo")), p

    def revelado(self, a):
        """Op `revelado`: qué revelados hay, cuál lleva el vídeo y, con `t_s`, cómo se ve ese instante con `revelado` (o con el suyo)."""
        from . import color as mod_color, revelado as mod_revelado
        e = self._del_catalogo(a.get("archivo"))
        rev = a["revelado"] if a.get("revelado") is not None else e.get("revelado") or {"perfil": mod_revelado.NINGUNO}
        if error := mod_revelado.invalido(rev):
            raise ErrorApi(error)
        r = {"perfiles": [[k, v[0]] for k, v in mod_revelado.PERFILES.items()], "luts": mod_color.luts(self.d),
             "revelado": e.get("revelado") or {"perfil": mod_revelado.NINGUNO},
             "misma_camara": [x["archivo"] for x in catalogo.cargar(self.d) if x.get("tipo") == "video" and not x.get("ausente")
                              and (x.get("camara"), x.get("grupo")) == (e.get("camara"), e.get("grupo"))]}
        if not e.get("revelado") and (s := mod_revelado.sugerido(e, r["luts"])):
            r["sugerido"] = s
        if a.get("t_s") is not None:
            if not _num(a["t_s"]) or a["t_s"] < 0:
                raise ErrorApi("«t_s» debe ser el instante del clip")
            try:
                r["imagen"] = mod_revelado.fotograma(e.get("ruta") or "", a["t_s"], mod_revelado.con_lut(self.d, rev))
            except (RuntimeError, OSError, ValueError) as x:
                raise ErrorApi(str(x), 422) from None
        return r

    def revelar(self, a):
        """Op `revelar`: cambia el revelado de un vídeo y rehace su copia, de uno en uno."""
        self._del_catalogo(a.get("archivo"))
        try:
            with _REVELANDO:
                e = catalogo.revelar(self.d, a["archivo"], a.get("revelado"))
        except ValueError as x:
            raise ErrorApi(str(x)) from None
        except (RuntimeError, OSError) as x:
            raise ErrorApi(f"no se pudo revelar: {x}", 422) from None
        return {"archivo": e["archivo"], "revelado": e["revelado"], "proxy": e["proxy"]}

    def lut(self, a):
        """Op `lut`: la tabla de una LUT del proyecto, para enseñar el ajuste en la página."""
        from . import color as mod_color
        try:
            t = mod_color.leer_lut(mod_color.ruta_lut(self.d, a.get("nombre")))
        except (ValueError, OSError) as x:
            raise NoEncontrado(str(x)) from None
        return {"nombre": a["nombre"], "tabla": [round(x, 4) for x in t]}

    def aspectos(self, op, a):
        """Los aspectos de color guardados con nombre, que valen para todos los proyectos."""
        from . import biblioteca
        try:
            if op == "aspecto_guardar":
                biblioteca.guardar_aspecto(self.d, a.get("nombre"), a.get("color"), sustituir=a.get("sustituir") is True)
            elif op == "aspecto_quitar":
                biblioteca.quitar_aspecto(a.get("nombre"))
        except FileExistsError as x:
            raise ErrorApi(str(x), 409) from None
        except ValueError as x:
            raise ErrorApi(str(x)) from None
        except OSError as x:
            raise ErrorApi(f"no se pudo guardar: {x}", 422) from None
        return {"aspectos": biblioteca.aspectos()}

    def lut_anadir(self, a):
        """Op `lut_anadir`: guarda en el proyecto y en la biblioteca una LUT elegida en la página."""
        from . import color as mod_color
        if not (isinstance(a.get("nombre"), str) and isinstance(a.get("texto"), str)):
            raise ErrorApi("faltan «nombre» y «texto»")
        try:
            n = mod_color.anadir_lut(self.d, a["nombre"], a["texto"])
        except (ValueError, OSError) as x:
            raise ErrorApi(str(x)) from None
        return {"nombre": n, "luts": mod_color.luts(self.d)}

    def _voz_en_off(self, x):
        """La copia que suena en la vista previa de la voz en off de una toma o una foto, y lo que dura la grabación entera:
        {narracion_audio, narracion_largo_s}; None si no se puede."""
        if not x.get("narracion"):
            return {}
        from . import narracion
        try:
            return {"narracion_audio": narracion.copia(self.d, x["narracion"]),
                    "narracion_largo_s": round(narracion.duracion(narracion.ruta(self.d, x["narracion"]["archivo"])), 3)}
        except (ValueError, OSError):
            return {"narracion_audio": None}

    def grabar(self, a):
        """Op `grabar`: {accion: empezar | nivel | parar | cancelar}. Graba el micrófono en el proyecto; ver narracion.py."""
        from . import narracion
        accion = a.get("accion")
        try:
            if accion == "empezar":
                return narracion.empezar(self.d)
            if accion == "nivel":
                return narracion.nivel() or {"parada": True}
            if accion in ("parar", "cancelar"):
                return narracion.parar(self.d, guardar=accion == "parar")
        except (ValueError, OSError) as x:
            raise ErrorApi(str(x)) from None
        raise ErrorApi("grabar: la acción debe ser empezar, nivel, parar o cancelar")

    def narracion_anadir(self, a):
        """Op `narracion_anadir`: guarda en el proyecto un audio elegido en la página ({nombre, datos: base64})."""
        import base64
        from . import narracion
        if not (isinstance(a.get("nombre"), str) and isinstance(a.get("datos"), str)):
            raise ErrorApi("faltan «nombre» y «datos»")
        try:
            return {"archivo": narracion.anadir(self.d, nombre=a["nombre"], datos=base64.b64decode(a["datos"], validate=True))}
        except (ValueError, OSError) as x:
            raise ErrorApi(str(x)) from None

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

    MINI_ALTO = 96

    def vista_mini(self, fid):
        """Ruta (en vistas/) de la miniatura de la foto `fid`: unos 96 px de alto, con la proporción y la orientación
        de la vista grande, de la que sale con ffmpeg. Se hace una vez y se rehace si la vista es más reciente."""
        grande = os.path.join(self.d, "vistas", self.vista_foto(fid))        # valida el id y deja la vista al día
        carpeta = os.path.join(self.d, "vistas", "mini")
        nombre = fid + ".jpg"
        destino = os.path.join(carpeta, nombre)
        with self.cerrojo_vistas:
            if not (os.path.isfile(destino) and os.path.getmtime(destino) >= os.path.getmtime(grande)):
                os.makedirs(carpeta, exist_ok=True)
                tmp = destino + ".en_curso.jpg"
                r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-i", grande,
                                    "-frames:v", "1", "-vf", f"scale=-2:'min({self.MINI_ALTO},ih)',format=yuvj420p",
                                    "-q:v", "5", "-update", "1", tmp],
                                   capture_output=True, text=True, stdin=subprocess.DEVNULL)
                if r.returncode != 0 or not os.path.isfile(tmp):
                    if os.path.exists(tmp):
                        os.unlink(tmp)
                    raise ErrorApi("no se pudo preparar la miniatura de la foto", 500)
                os.replace(tmp, destino)
        return "mini/" + nombre

    def api_fotos(self, sid):
        p = self._proyecto()
        seg = self._segmento(sid, "fotos", p)
        rev = self._rev_segmento(sid)       # antes de leer los datos
        entradas = catalogo.cargar(self.d)
        idx = elecciones.indice(entradas)
        datos = self._leer_estudio(sid, "fotos")
        guardado = datos is not None
        datos = datos or {}
        eleccion = {"fotos": list(datos.get("fotos") or []), "final": datos.get("final"),
                    "compases_por_foto": datos.get("compases_por_foto") or seg.get("compases_por_foto")
                    or propuesta.COMPASES_POR_FOTO, "giros": dict(datos.get("giros") or {}),
                    "efectos": elecciones.efectos_limpios(datos)}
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
        res = dict(eleccion, segmento=sid, rev=rev, titulo=seg.get("titulo", ""), guardado=guardado,
                   candidatas=candidatas, tramo_error=error, cancion=None, inicio_s=None, fin_s=None,
                   compas_s=None, compases_tramo=None,
                   avisos=self._avisos_fotos(sid, eleccion, tramo, error, entradas) if tramo else [])
        if tramo:
            res.update(cancion=tramo["cancion"], inicio_s=tramo["inicio_s"], fin_s=tramo["fin_s"],
                       compas_s=tramo["compas_s"], compases_tramo=len(mod_fotos._inicios_compas(tramo)) - 1)
        return res

    def guardar_fotos(self, sid, cuerpo, rev_base=None, forzar=False):
        p = self._proyecto()
        self._segmento(sid, "fotos", p)
        datos = {k: cuerpo.get(k) for k in ("fotos", "final", "compases_por_foto", "giros", "efectos")}
        if "efectos" not in cuerpo:      # quien no habla de efectos (la página de las fotos) no los borra
            datos["efectos"] = (self._leer_estudio(sid, "fotos") or {}).get("efectos")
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
        with self._escritura():
            fuera = self._conflicto(rev_base, forzar, [elecciones.ruta_rel(sid)])
            if fuera:
                return fuera
            try:
                self._con_lote([elecciones.ruta_rel(sid)], lambda: elecciones.guardar_fotos(self.d, sid, datos))
            except ValueError as x:
                return 400, {"errores": [str(x)]}
            rev = self._rev_segmento(sid)
        tramo, error = self._tramo(sid, p)
        return 200, {"avisos": self._avisos_fotos(sid, datos, tramo, error, entradas), "rev": rev}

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
        rev = self._rev(REV_MUSICA)         # antes de leer
        return {"canciones": [self._cancion_web(e) for e in musica.cargar(self.d)],
                "segmentos": elecciones.cargar_musica_estudio(self.d)["segmentos"], "rev": rev}

    def elegir_tramo(self, sid, cuerpo, rev_base=None, forzar=False):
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
        with self._escritura():
            fuera = self._conflicto(rev_base, forzar, REV_MUSICA)
            if fuera:
                return fuera
            me = elecciones.cargar_musica_estudio(self.d)
            puntos = (me["segmentos"].get(sid) or {}).get("puntos")
            me["segmentos"][sid] = {"cancion": e["cancion"], "tramo": {"inicio_s": t["inicio_s"], "fin_s": t["fin_s"]}, "auto": False,
                                    **({"puntos": puntos} if puntos else {})}
            try:
                self._con_lote([os.path.join(elecciones.DIR_ESTUDIO, elecciones.MUSICA_ESTUDIO)],
                               lambda: elecciones.guardar_musica_estudio(self.d, me))
            except ValueError as x:
                return 400, {"errores": [str(x)]}
            rev = self._rev(REV_MUSICA)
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
                     "estribillo_s": t.get("estribillo_s"), "auto": False, "avisos": avisos, "rev": rev}

    def ajustar_musica(self, cuerpo, rev_base=None, forzar=False):
        nombre = cuerpo.get("cancion")
        if not isinstance(nombre, str) or not nombre or "estribillo_s" not in cuerpo:
            return 400, {"errores": ["el cuerpo debe ser {\"cancion\": ..., \"estribillo_s\": s o null}"]}
        est = cuerpo["estribillo_s"]
        if est is not None and not _num(est):
            return 400, {"errores": ["«estribillo_s» debe ser un número o null"]}
        with self._escritura():
            fuera = self._conflicto(rev_base, forzar, REV_MUSICA)
            if fuera:
                return fuera
            try:
                e = self._con_lote(["musica.json"], lambda: (
                    musica.ajustar_en_proyecto(self.d, nombre, sin_estribillo=True) if est is None
                    else musica.ajustar_en_proyecto(self.d, nombre, estribillo=est)))
            except ValueError as x:
                return 400, {"errores": [str(x)]}
            rev = self._rev(REV_MUSICA)
        return 200, {"cancion": self._cancion_web(e), "rev": rev}

    # --- edición directa por refs (montador/edicion.py) ---
    def editar(self, a):
        """{accion, refs, ...} -> 200 {lote, cambios, avisos} | 400 {errores}. «ajustar» ya es la música, de ahí `accion`."""
        from . import edicion       # edicion importa Api: aquí para evitar el import circular
        accion, refs = a.get("accion"), a.get("refs")
        if (accion in ACCIONES_FOTOS or accion in ("nuevo", "musica")) and refs is None:
            refs = []
        if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs):
            return 400, {"errores": ["«refs» debe ser una lista de refs"]}
        ref = refs[0] if len(refs) == 1 else None
        try:
            with self._escritura(), edicion.lote_propio():   # edicion usa su propia Api: el cerrojo de fichero es reentrante
                return self._editar_bajo_cerrojo(edicion, accion, refs, ref, a)
        except edicion.ErrorEdicion as x:
            return 400, {"errores": x.errores}

    def _editar_bajo_cerrojo(self, edicion, accion, refs, ref, a):
        if accion == "ajustar":
            r = edicion.ajustar(self.d, refs, entrada=a.get("entrada"), salida=a.get("salida"),
                                duracion=a.get("duracion"), anclar=a.get("anclar", "inicio"))
        elif accion == "mover":
            r = edicion.mover(self.d, refs, tras=a.get("tras"), inicio=bool(a.get("inicio")),
                              en_su_hora=bool(a.get("en_su_hora")), elegir=bool(a.get("elegir")))
        elif accion == "dividir":
            if ref is None:
                return 400, {"errores": ["dividir: da exactamente una ref"]}
            r = edicion.dividir(self.d, ref, a.get("en_s"))
        elif accion == "silencios":
            if ref is None:
                return 400, {"errores": ["silencios: da exactamente una ref"]}
            r = edicion.quitar_silencios(self.d, ref, a.get("pausa_s"))
        elif accion == "nuevo":
            if refs:
                return 400, {"errores": ["nuevo: no lleva refs (da sid, archivo y entrada_s; para ir tras un trozo, «tras»)"]}
            r = edicion.nuevo(self.d, a.get("sid"), a.get("archivo"), a.get("entrada_s"), salida_s=a.get("salida_s"),
                              duracion_s=a.get("duracion_s"), compases=a.get("compases"), voz=bool(a.get("voz")),
                              tras=a.get("tras"), inicio=bool(a.get("inicio")))
        elif accion == "sustituir":
            if ref is None:
                return 400, {"errores": ["sustituir: da exactamente una ref"]}
            r = edicion.sustituir(self.d, ref, por_ref=a.get("por_ref"), por_archivo=a.get("por_archivo"),
                                  entrada_s=a.get("entrada_s"))
        elif accion == "voz":
            r = edicion.fijar_voz(self.d, refs, a.get("on"))
        elif accion == "estado":
            r = edicion.fijar_estado(self.d, refs, a.get("estado"))
        elif accion == "volumen":
            r = edicion.fijar_volumen(self.d, refs, a.get("db"))
        elif accion == "volumen_puntos":
            r = edicion.volumen_puntos(self.d, refs, a.get("puntos"))
        elif accion == "musica":
            r = edicion.musica(self.d, a.get("sid"), a.get("cambios"))
        elif accion == "duck":
            r = edicion.fijar_duck(self.d, refs, a.get("db"))
        elif accion == "fundidos":
            r = edicion.fijar_fundidos(self.d, refs, entrada_s=a.get("entrada_s"), salida_s=a.get("salida_s"))
        elif accion == "sonido":
            r = edicion.sonido(self.d, refs, a.get("modo"), nivel_db=a.get("nivel_db"))
        elif accion == "zoom":
            r = edicion.zoom(self.d, refs, a.get("modo"), pct=a.get("pct"))
        elif accion == "fundido_imagen":
            r = edicion.fundido_imagen(self.d, refs, entrada_s=a.get("entrada_s"), salida_s=a.get("salida_s"), encadenado_s=a.get("encadenado_s"), transicion=a.get("transicion"))
        elif accion == "color":
            r = edicion.color(self.d, refs, **self._args_color(a))
        elif accion == "recuadro":
            r = edicion.recuadro(self.d, refs, cambios=a.get("cambios"), quitar=bool(a.get("quitar")))
        elif accion == "narracion":
            r = edicion.narracion(self.d, refs, cambios=a.get("cambios"), quitar=bool(a.get("quitar")))
        elif accion == "titulo":
            r = edicion.titulo(self.d, refs, cambios=a.get("cambios"), quitar=bool(a.get("quitar")))
        elif accion == "frase":
            r = edicion.frase(self.d, a.get("id"), a.get("texto"))
        elif accion == "subtitulos":
            r = edicion.subtitulos(self.d, a.get("on"))
        elif accion == "mezcla":
            r = edicion.mezcla(self.d, a.get("cambios"))
        elif accion == "bandas":
            r = edicion.bandas(self.d, a.get("valor"))
        elif accion == "color_montaje":
            r = edicion.color_montaje(self.d, cambios=a.get("cambios"), quitar=bool(a.get("quitar")))
        elif accion == "optica":
            r = edicion.optica(self.d, refs, cambios=a.get("cambios"), quitar=bool(a.get("quitar")))
        elif accion == "encuadre":
            r = edicion.encuadre(self.d, refs, cambios=a.get("cambios"), quitar=bool(a.get("quitar")))
        elif accion == "velocidad":
            r = edicion.velocidad(self.d, refs, a.get("v"), rango=bool(a.get("rango")))
        elif accion == "lenta":
            r = edicion.lenta(self.d, refs, a.get("modo"))
        elif accion == "rampa":
            r = edicion.rampa(self.d, refs, a.get("forma"), a.get("cantidad"), a.get("en"))
        elif accion == "deslizar":
            r = edicion.deslizar(self.d, refs, a.get("delta_s"))
        elif accion == "rodar":
            if len(refs) != 2:
                return 400, {"errores": ["rodar: da las refs de los dos clips del corte"]}
            r = edicion.rodar(self.d, refs[0], refs[1], a.get("compases"))
        elif accion == "audio":
            r = edicion.audio(self.d, refs, cambios=a.get("cambios"), quitar=bool(a.get("quitar")), preset=a.get("preset"), bajar=a.get("bajar"))
        elif accion == "marcador":
            if ref is None:
                return 400, {"errores": ["marcador: da una sola ref"]}
            r = edicion.marcador(self.d, ref, a.get("s"), a.get("texto"), a.get("color"), bool(a.get("quitar")))
        elif accion in ("ancla", "comentario"):
            if ref is None:
                return 400, {"errores": [f"{accion}: da exactamente una ref"]}
            r = (edicion.fijar_ancla(self.d, ref, a.get("ancla")) if accion == "ancla"
                 else edicion.fijar_comentario(self.d, ref, a.get("texto")))
        elif accion in ACCIONES_FOTOS:
            r = self._editar_fotos(edicion, accion, refs, a)
        else:
            return 400, {"errores": [f"acción de edición desconocida: {accion!r}"]}
        return 200, r

    @staticmethod
    def _args_color(a):
        return {"cambios": a.get("cambios"), "quitar": bool(a.get("quitar")), "auto": bool(a.get("auto")), "igualar": a.get("igualar")}

    def _editar_fotos(self, edicion, accion, refs, a):
        """Las acciones de fotos nombran el segmento (`sid`) y la foto (`archivo`), o una ref `<sid>/<archivo>`."""
        sid, archivo = a.get("sid"), a.get("archivo")
        if len(refs) == 1 and "/" in refs[0] and (sid is None or archivo is None):
            sid, archivo = refs[0].split("/", 1)
        elif len(refs) > 1 and sid is None and "/" in refs[0]:
            sid = refs[0].split("/", 1)[0]
        if not isinstance(sid, str) or not sid:
            raise edicion.ErrorEdicion("falta «sid» (o una ref <sid>/<archivo>)")
        if accion == "fotos_orden":
            return edicion.fotos_ordenar(self.d, sid, a.get("archivos"))
        if accion == "fotos_compases":
            return edicion.fotos_compases(self.d, sid, a.get("n"))
        if accion == "foto_estado":
            if not isinstance(a.get("elegida"), bool):
                raise edicion.ErrorEdicion("«elegida» debe ser true o false")
            return edicion.foto_estado(self.d, sid, archivo, a["elegida"])
        if accion == "foto_giro":
            return edicion.foto_girar(self.d, sid, archivo, a.get("grados"))
        if accion in ("foto_zoom", "foto_fundido_imagen", "foto_color", "foto_encuadre", "foto_titulo", "foto_narracion", "foto_marcador"):
            # varias fotos del mismo segmento en un solo cambio: `archivos`, o todas las refs <sid>/<archivo>
            archivos = a.get("archivos")
            if archivos is None and len(refs) > 1:
                partes = [r.split("/", 1) for r in refs]
                if any(len(x) != 2 or x[0] != sid for x in partes):
                    raise edicion.ErrorEdicion("las refs de fotos deben ser <sid>/<archivo> del mismo segmento")
                archivos = [x[1] for x in partes]
            if archivos is None:
                archivos = archivo
            if accion == "foto_zoom":
                return edicion.foto_zoom(self.d, sid, archivos, a.get("modo"), pct=a.get("pct"))
            if accion == "foto_marcador":
                return edicion.foto_marcador(self.d, sid, archivos, a.get("s"), a.get("texto"), a.get("color"), bool(a.get("quitar")))
            if accion == "foto_narracion":
                return edicion.foto_narracion(self.d, sid, archivos, cambios=a.get("cambios"), quitar=bool(a.get("quitar")))
            if accion == "foto_titulo":
                return edicion.foto_titulo(self.d, sid, archivos, cambios=a.get("cambios"), quitar=bool(a.get("quitar")))
            if accion == "foto_encuadre":
                return edicion.foto_encuadre(self.d, sid, archivos, cambios=a.get("cambios"), quitar=bool(a.get("quitar")))
            if accion == "foto_color":
                return edicion.foto_color(self.d, sid, archivos, **self._args_color(a))
            return edicion.foto_fundido_imagen(self.d, sid, archivos, entrada_s=a.get("entrada_s"),
                                               salida_s=a.get("salida_s"), encadenado_s=a.get("encadenado_s"), transicion=a.get("transicion"))
        return edicion.foto_final(self.d, sid, archivo)

    def versiones(self, a):
        """Las versiones guardadas del montaje, después de lo que diga `accion` (ver versiones.py)."""
        from . import edicion, versiones
        accion, r = a.get("accion"), {}
        try:
            with self._escritura(), edicion.lote_propio():
                if accion == "guardar":
                    r = {"id": versiones.guardar(self.d, a.get("nombre"))}
                elif accion == "volver":
                    r = versiones.volver(self.d, a.get("id"))
                elif accion == "renombrar":
                    versiones.renombrar(self.d, a.get("id"), a.get("nombre"))
                elif accion == "borrar":
                    versiones.borrar(self.d, a.get("id"))
                elif accion is not None:
                    raise edicion.ErrorEdicion(f"acción no válida: {accion!r}")
                return 200, {"versiones": versiones.lista(self.d), **r}
        except edicion.ErrorEdicion as x:
            return 400, {"errores": x.errores}

    def deshacer(self, a):
        """{lote?, forzar?} -> 200 {lote, ficheros, pisados, hay_deshacer, hay_rehacer} | 400 {errores} | 409 {errores, necesita_forzar}."""
        from . import edicion
        try:
            with self._escritura():
                return 200, edicion.deshacer(self.d, lote=a.get("lote"), forzar=bool(a.get("forzar")))
        except edicion.ErrorEdicion as x:
            if any("usa forzar" in e for e in x.errores):
                return 409, {"errores": x.errores, "necesita_forzar": True}
            return 400, {"errores": x.errores}

    def rehacer(self, a):
        """{forzar?} -> 200 {lote, ficheros, pisados, hay_deshacer, hay_rehacer} | 400 {errores} |
        409 {errores, necesita_forzar}."""
        from . import edicion
        try:
            with self._escritura():
                return 200, edicion.rehacer(self.d, forzar=bool(a.get("forzar")))
        except edicion.ErrorEdicion as x:
            if any("usa forzar" in e for e in x.errores):
                return 409, {"errores": x.errores, "necesita_forzar": True}
            return 400, {"errores": x.errores}

    NOMBRE_BANCO = re.compile(r"[A-Za-z0-9_-]{1,60}")

    def banco_guardar(self, a):
        """Op `banco_guardar` {corrida, nivel, datos}: guarda el resultado de medir un nivel del banco de fluidez (lo manda
        banco.js) en <proyecto>/.cache/banco/<corrida>-<nivel>.json. Solo en un proyecto de banco (`banco: true` en
        proyecto.json, el que genera `montador banco crear`); nada más se escribe. -> {"ruta": relativa al proyecto}."""
        if self._proyecto().get("banco") is not True:
            raise ErrorApi("este proyecto no es un banco de fluidez (montador banco crear)")
        corrida, nivel, datos = a.get("corrida"), a.get("nivel"), a.get("datos")
        for etiqueta, v in (("corrida", corrida), ("nivel", nivel)):
            if not (isinstance(v, str) and self.NOMBRE_BANCO.fullmatch(v)):
                raise ErrorApi(f"«{etiqueta}» debe ser un texto de 1 a 60 letras, cifras, «-» o «_»")
        if not isinstance(datos, dict):
            raise ErrorApi("«datos» debe ser un objeto JSON")
        rel = os.path.join(".cache", "banco", f"{corrida}-{nivel}.json")
        try:
            elecciones._escribir_json(os.path.join(self.d, rel), datos)
        except (ValueError, TypeError) as x:
            raise ErrorApi(f"datos no válidos: {x}") from None
        return 200, {"ruta": rel.replace(os.sep, "/")}

    def previa_al_dia(self):
        """{al_dia, previa}: la previa más reciente de previas/ (vídeos sueltos, sin subcarpetas) es más nueva que lo
        último que se tocó en estudio/*.json y proyecto.json."""
        def mtimes(carpeta, ext):
            try:
                return [(os.path.getmtime(os.path.join(carpeta, f)), f) for f in os.listdir(carpeta)
                        if f.lower().endswith(ext) and os.path.isfile(os.path.join(carpeta, f))]
            except OSError:
                return []
        previas = [(t, f) for t, f in mtimes(os.path.join(self.d, "previas"), ".mp4") if ".en_curso." not in f]
        if not previas:
            return {"al_dia": False, "previa": None}
        t_previa, nombre = max(previas)
        fuentes = [t for t, _ in mtimes(os.path.join(self.d, "estudio"), ".json")]
        fuentes += [t for t, f in mtimes(self.d, ".json") if f == "proyecto.json"]
        return {"al_dia": all(t <= t_previa for t in fuentes), "previa": nombre}

    def tiempos_render(self):
        """{"4k": f|null, "1080": f|null, "4k-10": …, "1080-10": …} (los «-10», en 10 bits): segundos de render por segundo de vídeo del último render de cada perfil
        (.cache/tiempos.json, que escribe montaje.final). Lo que falte o no sea un número positivo es null."""
        try:
            with open(os.path.join(self.d, ".cache", "tiempos.json"), encoding="utf-8") as f:
                datos = json.load(f)
        except (OSError, ValueError):
            datos = {}
        if not isinstance(datos, dict):
            datos = {}

        def valor(k):
            v = datos.get(k)
            ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0
            return v if ok else None
        return {k: valor(k) for k in ("4k", "1080", "4k-10", "1080-10")}

    def api_estado(self):
        """{ficheros: {rel: rev}, conjuntos: {nombre: rev}}: la revisión de cada fichero que lee la página (el sondeo del
        estudio web la compara con la que leyó). `conjuntos.musica` es la de la pestaña Música (dos ficheros)."""
        from . import edicion       # edicion importa Api: aquí para evitar el import circular
        ficheros = ["proyecto.json", "frases.json", "musica.json", os.path.join(elecciones.DIR_ESTUDIO, elecciones.MUSICA_ESTUDIO)]
        try:
            segmentos = self._proyecto().get("segmentos", ())
        except (OSError, ValueError):
            segmentos = ()
        for s in segmentos:
            try:
                ficheros.append(elecciones.ruta_rel(s.get("id")))
            except (ValueError, AttributeError):
                continue
        try:
            propios = sorted(f for f in os.listdir(os.path.join(self.d, elecciones.DIR_ESTUDIO))
                             if f.endswith(".json") and not f.startswith("."))
        except OSError:
            propios = []
        ficheros += [os.path.join(elecciones.DIR_ESTUDIO, f) for f in propios]
        huellas = {}        # cada fichero se lee y se hashea una sola vez por sondeo
        revs = {rel: revision.rev_de(self.d, [rel], huellas) for rel in dict.fromkeys(ficheros)}
        return {"ficheros": revs,
                "conjuntos": {"musica": revision.rev_de(self.d, REV_MUSICA, huellas),
                              "proyecto": revision.rev_de(self.d, REV_PROYECTO, huellas)},
                "pila": {"hay_deshacer": edicion.hay_deshacer(self.d), "hay_rehacer": edicion.hay_rehacer(self.d)}}

    # --- despacho único (HTTP y rpc) ---
    def comprobar_segmento(self, op, sid):
        """Existe el segmento `sid` y su tipo es el que pide la operación (ErrorApi si no)."""
        if op in ("guardar", "vista", "guardar_fotos", "tramo"):
            self._segmento(sid, "clips" if op in ("guardar", "vista") else
                           "fotos" if op == "guardar_fotos" else None)

    def llamar(self, op, args):
        """Ejecuta la operación `op` con `args` -> (estado, cuerpo). Los ErrorApi son (estado, {"errores": [...]})."""
        try:
            return self._despachar(op, args if isinstance(args, dict) else {})
        except ErrorApi as x:
            return x.estado, {"errores": [str(x)]}

    def _despachar(self, op, a):
        if op in ("guardar", "vista", "guardar_fotos", "tramo"):
            self.comprobar_segmento(op, a.get("sid"))
        if op in ("frase", "guardar_fotos", "ajustar", "tramo") and not isinstance(a.get("cuerpo"), dict):
            return 400, {"errores": ["el cuerpo debe ser un objeto JSON"]}
        if op in ("guardar", "vista") and "trozos" not in a:
            return 400, {"errores": ["el cuerpo debe ser un JSON con {\"trozos\": [...]}"]}
        rev_base = forzar = None
        if op in OPS_CON_REV:
            # `rev_base` y `forzar` viajan en el cuerpo; no son campos del guardado
            origen = a if op == "guardar" else a["cuerpo"]
            rev_base, forzar = origen.get("rev_base"), origen.get("forzar", False)
            if rev_base is not None and not isinstance(rev_base, str):
                return 400, {"errores": ["«rev_base» debe ser un texto"]}
            if not isinstance(forzar, bool):
                return 400, {"errores": ["«forzar» debe ser true o false"]}
            if op != "guardar":
                a = dict(a, cuerpo={k: v for k, v in a["cuerpo"].items() if k not in ("rev_base", "forzar")})
        if op == "estado":
            return 200, self.api_estado()
        if op == "proyecto":
            return 200, self.api_proyecto()
        if op == "musica":
            return 200, self.api_musica()
        if op == "linea":
            return 200, self.api_linea()
        if op == "titulo":
            return 200, self.imagen_titulo(a)
        if op == "frases":
            if not a.get("segmento"):
                return 400, {"errores": ["falta ?segmento=<id>"]}
            return 200, self.api_frases(a["segmento"])
        if op == "segmento":
            return 200, self.api_segmento(a.get("sid"))
        if op == "catalogo":
            return 200, self.api_catalogo(a.get("sid"))
        if op == "archivos":
            return 200, self.api_archivos()
        if op == "material":
            return 200, self.api_material(a.get("sid"))
        if op == "fotos":
            return 200, self.api_fotos(a.get("sid"))
        if op == "vista_foto":
            return 200, {"ruta": "vistas/" + self.vista_foto(a.get("fid"))}
        if op == "vista_mini":
            return 200, {"ruta": "vistas/" + self.vista_mini(a.get("fid"))}
        if op == "fotograma_guardar":
            return 200, self.fotograma_guardar(a)
        if op == "fotograma":
            return 200, self.fotograma(a)
        if op == "corregir":
            return 200, self.corregir(a)
        if op == "mudas":
            rutas = a.get("rutas")
            if not isinstance(rutas, list) or not all(isinstance(r, str) for r in rutas):
                raise ErrorApi("«rutas» debe ser una lista de rutas")
            return 200, {"mudas": proxies.mudas(self.d, rutas)}
        if op == "luts":
            from . import color as mod_color
            return 200, {"luts": mod_color.luts(self.d)}
        if op == "lut":
            return 200, self.lut(a)
        if op in ("aspectos", "aspecto_guardar", "aspecto_quitar"):
            return 200, self.aspectos(op, a)
        if op == "lut_anadir":
            return 200, self.lut_anadir(a)
        if op == "revelado":
            return 200, self.revelado(a)
        if op == "seguir":
            return 200, self.seguir(a)
        if op == "revelar":
            return 200, self.revelar(a)
        if op == "grabar":
            return 200, self.grabar(a)
        if op == "narracion_anadir":
            return 200, self.narracion_anadir(a)
        if op == "picos":
            return 200, self.picos((a or {}).get("audio"))
        if op == "vista":
            return 200, self.vista(a["sid"], a["trozos"])
        if op == "guardar":
            return self.guardar_segmento(a["sid"], a["trozos"], rev_base, forzar)
        if op == "guardar_fotos":
            return self.guardar_fotos(a["sid"], a["cuerpo"], rev_base, forzar)
        if op == "frase":
            return self.guardar_frase(a.get("fid"), a["cuerpo"], rev_base, forzar)
        if op == "ajustar":
            return self.ajustar_musica(a["cuerpo"], rev_base, forzar)
        if op == "tramo":
            return self.elegir_tramo(a["sid"], a["cuerpo"], rev_base, forzar)
        if op == "editar":
            return self.editar(a)
        if op in ("versiones", "version"):
            return self.versiones(a if op == "version" else {})
        if op == "deshacer":
            return self.deshacer(a)
        if op == "rehacer":
            return self.rehacer(a)
        if op == "banco_guardar":
            return self.banco_guardar(a)
        if op == "previa_al_dia":
            return 200, self.previa_al_dia()
        if op == "tiempos_render":
            return 200, self.tiempos_render()
        return 404, {"errores": [f"operación desconocida: {op}"]}
