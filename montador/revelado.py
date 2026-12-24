"""Revelado: pasar a color normal (Rec. 709) lo que una cámara graba con una curva logarítmica o en HDR.

Es del vídeo, no del corte: se guarda en su entrada del catálogo, `revelado`, y va lo primero de todo, así que las copias de la
vista previa ya salen reveladas y todo lo demás (miniaturas, correcciones, looks, LUT de estilo) trabaja sobre una imagen normal.

  perfil     uno de PERFILES, «lut:<nombre>» (una LUT de cámara del proyecto, luts/<nombre>.cube) o «ninguno»
  ev         −4 a 4: pasos de diafragma, sobre la luz de la escena y antes de comprimir las altas luces: recupera lo que la
             curva guardaba, cosa que la exposición de después ya no puede hacer

El camino es: valor grabado -> luz de la escena (la inversa de la curva, con el gris medio en 0,18) -> primarios de Rec. 709 ->
exposición -> hombro que hace sitio a las altas luces -> curva de Rec. 709. Todo cabe en una LUT 3D de TAMANO de lado.

Las curvas son las que publica cada fabricante, tal como las recoge la biblioteca colour-science; la de GP-Log2, la de GoPro Labs.
"""
import base64
import functools
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile

import numpy as np

from . import color

TAMANO = 65
EV_MAX = 4.0
NINGUNO = "ninguno"
RODILLA = 0.6             # desde este valor de señal se comprimen las altas luces
GRIS_GOPRO = 0.0517       # la luz que GoPro da al gris medio, con 1 en el blanco quemado

D65 = (0.3127, 0.3290)
PRIMARIOS = {
    "709": ((0.64, 0.33), (0.30, 0.60), (0.15, 0.06)),
    "2020": ((0.708, 0.292), (0.170, 0.797), (0.131, 0.046)),
    "sgamut3cine": ((0.766, 0.275), (0.225, 0.800), (0.089, -0.087)),
    "sgamut3": ((0.730, 0.280), (0.140, 0.855), (0.100, -0.050)),
    "vgamut": ((0.730, 0.280), (0.165, 0.840), (0.100, -0.030)),
    "canon": ((0.740, 0.270), (0.170, 1.140), (0.080, -0.100)),
    "dgamut": ((0.71, 0.31), (0.21, 0.88), (0.09, -0.08)),
    "awg3": ((0.6840, 0.3130), (0.2210, 0.8480), (0.0861, -0.1020)),
}


def _base(b):
    return lambda y: (np.power(b, y) - 1) / (b - 1) * 0.18 / GRIS_GOPRO


def _slog3(y):
    return np.where(y >= 171.2102946929 / 1023, 10 ** ((y * 1023 - 420) / 261.5) * 0.19 - 0.01,
                    (y * 1023 - 95) * 0.01125 / (171.2102946929 - 95))


def _slog2(y):
    v = (1023 * y - 64) / 876
    return 0.9 * 219 / 155 * np.where(v >= 0.030001222851889303, 10 ** ((v - 0.646596) / 0.432699) - 0.037584, (v - 0.030001222851889303) / 5)


def _vlog(y):
    return np.where(y < 0.181, (y - 0.125) / 5.6, 10 ** ((y - 0.598206) / 0.241514) - 0.00873)


def _clog3(y):
    return 0.9 * np.where(y < 0.097465473, -(10 ** ((0.12783901 - y) / 0.36726845) - 1) / 14.98325,
                          np.where(y <= 0.15277891, (y - 0.12512219) / 1.9754798, (10 ** ((y - 0.12240537) / 0.36726845) - 1) / 14.98325))


def _clog2(y):
    return 0.9 * np.where(y < 0.092864125, -(10 ** ((0.092864125 - y) / 0.24136077) - 1), 10 ** ((y - 0.092864125) / 0.24136077) - 1) / 87.09937546


def _dlog(y):
    return np.where(y <= 0.14, (y - 0.0929) / 6.025, (10 ** (3.89616 * y - 2.27752) - 0.0108) / 0.9892)


def _nlog(y):
    return np.where(y < 452 / 1023, (y / (650 / 1023)) ** 3 - 0.0075, np.exp((y - 619 / 1023) / (150 / 1023)))


def _flog(y):
    return np.where(y < 0.100537775223865, (y - 0.092864) / 8.735631, (10 ** ((y - 0.790453) / 0.344676) - 0.009468) / 0.555556)


def _flog2(y):
    return np.where(y < 0.100686685370811, (y - 0.092864) / 8.799461, (10 ** ((y - 0.384316) / 0.245281) - 0.064829) / 5.555556)


def _apple(y):
    corte = 47.28711236 * (0.01 + 0.05641088) ** 2
    return np.where(y >= corte, 2 ** ((y - 0.69336945) / 0.08550479) - 0.00964052, np.sqrt(np.maximum(y, 0) / 47.28711236) - 0.05641088)


def _logc3(y):
    return np.where(y > 5.367655 * 0.010591 + 0.092809, (10 ** ((y - 0.385537) / 0.247190) - 0.052272) / 5.555556, (y - 0.092809) / 5.367655)


def _hlg(y):
    # el blanco de una hoja está al 75 % de la señal, una luz de 0,265
    return np.where(y <= 0.5, y * y / 3, (np.exp((y - 0.55991073) / 0.17883277) + 0.28466892) / 12) / 0.265


def _pq(y):
    p = np.power(np.maximum(y, 0), 1 / 78.84375)
    nits = 10000 * np.power(np.maximum(p - 0.8359375, 0) / (18.8515625 - 18.6875 * p), 1 / 0.1593017578125)
    return np.power(nits / 203, 1 / 1.2)      # de la luz de la pantalla a la de la escena


# clave: (nombre, curva, primarios, si la curva cuenta sobre el código entero: 0 a 1023 aunque el vídeo solo use de 64 a 940)
PERFILES = {
    "hlg": ("HDR HLG (móviles)", _hlg, "2020", False),
    "pq": ("HDR10 / PQ", _pq, "2020", False),
    "gplog2": ("GoPro GP-Log2", _base(600.0), "2020", False),
    "protune": ("GoPro Flat (Protune)", _base(113.0), "709", False),
    "slog3": ("Sony S-Log3 · S-Gamut3.Cine", _slog3, "sgamut3cine", True),
    "slog3g": ("Sony S-Log3 · S-Gamut3", _slog3, "sgamut3", True),
    "slog2": ("Sony S-Log2 · S-Gamut", _slog2, "sgamut3", True),
    "dlog": ("DJI D-Log · D-Gamut (no D-Log M)", _dlog, "dgamut", True),
    "applelog": ("Apple Log (iPhone)", _apple, "2020", False),
    "vlog": ("Panasonic V-Log · V-Gamut", _vlog, "vgamut", True),
    "clog3": ("Canon Log 3 · Cinema Gamut", _clog3, "canon", True),
    "clog2": ("Canon Log 2 · Cinema Gamut", _clog2, "canon", True),
    "nlog": ("Nikon N-Log", _nlog, "2020", True),
    "flog": ("Fujifilm F-Log", _flog, "2020", True),
    "flog2": ("Fujifilm F-Log2", _flog2, "2020", True),
    "logc3": ("ARRI LogC3 (EI 800)", _logc3, "awg3", False),
}


def nombre(perfil):
    return PERFILES[perfil][0] if perfil in PERFILES else f"LUT «{perfil[4:]}»" if str(perfil).startswith("lut:") else "Sin revelar"


def invalido(r):
    """Texto del error si el revelado `r` no vale, o None."""
    if not isinstance(r, dict):
        return "revelado debe ser un objeto {perfil, ev}"
    raros = sorted(set(map(str, r)) - {"perfil", "ev"})
    if raros:
        return f"revelado: no existe {', '.join(raros)} (hay perfil y ev)"
    p = r.get("perfil")
    if not (p == NINGUNO or p in PERFILES or (isinstance(p, str) and p.startswith("lut:") and color.nombre_lut_valido(p[4:]))):
        return f"revelado: perfil debe ser uno de {', '.join(PERFILES)}, «lut:<nombre>» o «{NINGUNO}»"
    ev = r.get("ev", 0)
    if not isinstance(ev, (int, float)) or isinstance(ev, bool) or not math.isfinite(ev) or abs(ev) > EV_MAX:
        return f"revelado: ev debe ser un número entre -{EV_MAX:g} y {EV_MAX:g}"
    if ev and str(p).startswith("lut:"):
        return "revelado: una LUT de cámara no lleva ev: su exposición ya está hecha"
    return None


def limpio(r):
    """El revelado que se aplica, sin lo neutro; {} si no hay o es «ninguno»."""
    if not r or r.get("perfil") in (None, NINGUNO):
        return {}
    ev = round(float(r.get("ev") or 0), 2)
    return {"perfil": r["perfil"], **({"ev": ev} if ev else {})}


def con_lut(d, r):
    """El revelado limpio con la ruta de su LUT de cámara, si usa una. ValueError si no está en el proyecto."""
    r = limpio(r)
    return {**r, "lut_ruta": color.ruta_lut(d, r["perfil"][4:])} if r.get("perfil", "").startswith("lut:") else r


def huella(d, r):
    """Lo que distingue a la copia revelada de un vídeo, para su nombre; «» sin revelado."""
    r = con_lut(d, r)
    if not r:
        return ""
    if r.get("lut_ruta"):
        st = os.stat(r["lut_ruta"])
        r["lut_ruta"] = [st.st_size, st.st_mtime_ns]
    return hashlib.sha256(json.dumps([1, r], sort_keys=True).encode()).hexdigest()[:8]


# --- la fórmula -------------------------------------------------------------------------------------------------------

def _a_xyz(p):
    m = np.array([[x / y, 1.0, (1 - x - y) / y] for x, y in p]).T
    return m * np.linalg.solve(m, np.array([D65[0] / D65[1], 1.0, (1 - D65[0] - D65[1]) / D65[1]]))


def matriz(primarios):
    """De la luz en esos primarios a la luz en los de Rec. 709."""
    return np.linalg.solve(_a_xyz(PRIMARIOS["709"]), _a_xyz(PRIMARIOS[primarios]))


def _señal(x):
    return np.where(x < 0.018, 4.5 * x, 1.099 * np.power(np.maximum(x, 0.018), 0.45) - 0.099)


def _hombro(s, tope):
    """La señal `s` (1: blanco de una hoja) con las altas luces, que llegan a `tope`, metidas entre RODILLA y 1."""
    if tope <= 1:
        return s
    u, U = np.maximum(s - RODILLA, 0) / (1 - RODILLA), (tope - RODILLA) / (1 - RODILLA)
    return np.where(s <= RODILLA, s, RODILLA + (1 - RODILLA) * u * (1 + u / U ** 2) / (1 + u))


def revelar(rgb, r, entero=True):
    """Los colores `rgb` (…, 3) grabados, de 0 a 1, en Rec. 709. `entero`: el vídeo usa todo el rango de códigos."""
    _, curva, primarios, por_codigo = PERFILES[r["perfil"]]
    codigo = lambda v: (64 + 876 * v) / 1023 if por_codigo and not entero else v
    gana = 2.0 ** (r.get("ev") or 0)
    luz = curva(codigo(np.asarray(rgb, float))) @ matriz(primarios).T * gana
    # un color que no cabe en Rec. 709 pierde saturación, no un canal
    y = luz @ np.array([0.2126, 0.7152, 0.0722])
    y = np.maximum(y, 0)[..., None]
    menor = luz.min(axis=-1, keepdims=True)
    luz = np.where(menor < 0, y + (luz - y) * (y / np.maximum(y - menor, 1e-9)), luz)
    tope = float(_señal(curva(codigo(np.array(1.0))) * gana))
    return np.clip(_hombro(_señal(luz), tope), 0, 1)


# --- ffmpeg -----------------------------------------------------------------------------------------------------------

@functools.lru_cache(256)
def _formato(ruta, _mtime, _tam):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_space,color_range,pix_fmt",
                        "-of", "json", ruta], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    s = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
    m = str(s.get("color_space") or "")
    return ("bt2020" if m.startswith("bt2020") else "bt709", s.get("color_range") == "pc" or str(s.get("pix_fmt")).startswith("yuvj"))


def formato(ruta):
    """(matriz, si usa todo el rango de códigos) del vídeo."""
    st = os.stat(ruta)
    return _formato(ruta, st.st_mtime_ns, st.st_size)


def lut(r, entero):
    """La ruta del .cube del revelado, hecho una vez por proceso (en la carpeta temporal de las LUT)."""
    clave = hashlib.sha256(json.dumps([r["perfil"], r.get("ev") or 0, entero]).encode()).hexdigest()[:20]
    ruta = os.path.join(color._carpeta(), f"revelado_{clave}.cube")          # una ruta sin nada que escapar en el filtro
    if not os.path.isfile(ruta):
        e = np.linspace(0, 1, TAMANO)
        b, g, rj = np.meshgrid(e, e, e, indexing="ij")            # el rojo cambia más deprisa
        t = revelar(np.stack([rj, g, b], -1).reshape(-1, 3), r, entero)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(ruta))
        with os.fdopen(fd, "w") as f:
            f.write(f"LUT_3D_SIZE {TAMANO}\n")
            np.savetxt(f, t, fmt="%.6f")
        os.replace(tmp, ruta)
    return ruta


def _lut_de_camara(ruta):
    """Copia de la LUT `ruta` en la carpeta temporal, tal cual; si es de una dimensión o dice su propio rango, pasada a una tabla normal."""
    st = os.stat(ruta)
    destino = os.path.join(color._carpeta(), "camara_" + hashlib.sha256(f"{ruta}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()[:20] + ".cube")
    if not os.path.isfile(destino):
        with open(ruta, encoding="utf-8", errors="replace") as f:
            texto = f.read()
        if "LUT_1D_SIZE" in texto or "INPUT_RANGE" in texto:
            t = color.leer_lut(ruta)
            texto = f"LUT_3D_SIZE {color.TAMANO_LUT}\n" + "".join("%.6f %.6f %.6f\n" % tuple(t[i:i + 3]) for i in range(0, len(t), 3))
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(destino))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto.lstrip("\ufeff"))
        os.replace(tmp, destino)
    return destino


def filtros(ruta, r, rango_de_entrada=None):
    """Los filtros que revelan el vídeo `ruta` con `r` (ver `con_lut`), después de darle tamaño: dejan yuv de 10 bits, Rec. 709 y
    rango limitado. [] sin revelado. `rango_de_entrada`: «tv» si un filtro de antes ya lo ha pasado a rango limitado."""
    if not r:
        return []
    m, entero = formato(ruta)
    cubo = _lut_de_camara(r["lut_ruta"]) if r.get("lut_ruta") else lut(r, entero)
    return [f"scale=in_color_matrix={m}:in_range={rango_de_entrada or ('pc' if entero else 'tv')}:out_range=pc", "format=gbrp12le",
            f"lut3d=file='{cubo}':interp=tetrahedral", "setparams=color_primaries=bt709:color_trc=bt709",
            "scale=out_color_matrix=bt709:out_range=tv", "format=yuv420p10le", "setparams=colorspace=bt709:range=tv"]


# --- reconocerlo ------------------------------------------------------------------------------------------------------

DE_TRANSFERENCIA = {"arib-std-b67": "hlg", "smpte2084": "pq"}
_SONY = {b"s-log3-cine": "slog3", b"s-log3": "slog3g", b"s-log2": "slog2"}


def sugerido(e, luts):
    """La LUT de `luts` que parece hecha para el vídeo `e` del catálogo, como «lut:<nombre>», o None. Solo para proponerla: un vídeo de
    10 bits de un dron de DJI puede estar en D-Log M o en color normal, y el fichero no lo dice."""
    from . import catalogo
    camara = str(e.get("camara") or "")
    if catalogo.DIEZ_BITS not in (e.get("problemas") or ()) or not camara.upper().startswith("DJI"):
        return None
    suyas = [n for n in luts if re.search(r"d-?log[ _-]?m", n, re.I)]
    modelo = re.sub(r"[^a-z0-9]", "", camara.lower().removeprefix("dji"))
    del_modelo = [n for n in suyas if modelo and modelo in re.sub(r"[^a-z0-9]", "", n.lower())]
    return f"lut:{(del_modelo or suyas)[0]}" if suyas else None


def fotograma(ruta, t, r, ancho=480):
    """El fotograma de `ruta` en `t` s revelado con `r` (ver `con_lut`), como «data:image/jpeg;base64,…»: para elegir antes de aplicar."""
    vf = [f"scale={ancho}:-2:flags=bicubic", *filtros(ruta, r), "scale=out_color_matrix=bt601:out_range=pc", "format=yuvj444p"]
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-ss", f"{max(t, 0):.3f}", "-i", ruta, "-frames:v", "1", "-an",
                        "-vf", ",".join(vf), "-q:v", "3", "-f", "mjpeg", "-"], capture_output=True, stdin=subprocess.DEVNULL)
    if p.returncode != 0 or not p.stdout:
        raise RuntimeError("no se pudo leer el fotograma")
    return "data:image/jpeg;base64," + base64.b64encode(p.stdout).decode()


def detectar(transferencia, ruta=None):
    """El perfil que dice el propio vídeo, o None: el HDR va en su etiqueta de color, y Sony apunta la curva en sus metadatos."""
    if transferencia in DE_TRANSFERENCIA:
        return DE_TRANSFERENCIA[transferencia]
    try:
        with open(ruta, "rb") as f:
            tam = os.fstat(f.fileno()).st_size
            trozos = [f.read(1 << 18)]
            f.seek(max(tam - (1 << 20), 0))
            trozos.append(f.read())
    except (OSError, TypeError):
        return None
    for t in trozos:
        i = t.find(b'CaptureGammaEquation"')
        if i >= 0:
            v = t[i:i + 80].split(b'value="', 1)[-1].split(b'"', 1)[0].lower()
            if v == b"s-log3" and b"s-gamut3-cine" in t[i:i + 400].lower():
                return "slog3"
            return _SONY.get(v)
    return None
