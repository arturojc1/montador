"""Encuadre de un clip o de una foto: ampliar, mover y girar la imagen dentro del cuadro, rellenar las bandas negras y pasar despacio de
un encuadre a otro (el «Transform» y el «Dynamic Zoom» de un editor).

El campo `encuadre` es un dict con solo lo que no es neutro:
  escala       100 a 400 (%): cuánto se amplía sobre como se ve sin encuadrar
  x, y         −100 a 100: hacia dónde se mira, en partes de lo que sobra por ese lado (100 = el borde derecho o el de abajo). Así
               nunca asoma un borde: si no sobra nada, moverlo no hace nada
  giro         −15 a 15 grados, como las agujas del reloj: endereza el horizonte; la imagen se amplía lo justo para no enseñar las esquinas
  fondo        lo que se ve donde no llega la imagen (un vídeo vertical, una foto): "negro" (sin campo), "difuminado" (la misma imagen,
               ampliada y borrosa) o "llenar" (se amplía hasta que no quede hueco)
  vertical     −100 a 100: al exportar en vertical o en cuadrado, hacia qué lado de lo que se ve en 16:9 se corta (ver `en_formato`)
  hasta        {escala, x, y}: el encuadre al que se llega al final del clip, saliendo del otro, con la arrancada y la frenada suaves

Al reproducir es una transformación del vídeo que hace la tarjeta gráfica, como el zoom: no cuesta nada. Solo va dentro de la copia
corregida cuando hay algo que no se mueve con la imagen (un recuadro) o que se mezcla con otra (un encadenado). encuadre.js hace las
mismas cuentas; el orden al exportar es: óptica y color sobre la imagen entera, fondo, encuadre, zoom, textos y fundidos."""
import math

RANGOS = {"escala": (100.0, 400.0, 100.0), "x": (-100.0, 100.0, 0.0), "y": (-100.0, 100.0, 0.0), "giro": (-15.0, 15.0, 0.0)}
VISTA = ("escala", "x", "y")
FONDOS = ("negro", "difuminado", "llenar")
LADO = (-100.0, 100.0)       # `vertical`
CAMPOS = (*RANGOS, "fondo", "hasta", "vertical")
CUADRO = 16 / 9
HORIZONTAL_MIN = 1.2         # como render.HORIZONTAL_MIN: desde aquí un vídeo llena el cuadro y se recorta; por debajo, entero con bandas
PIXELES_MAX = 3840 * 2880    # lo más grande en que se prepara la imagen antes de recortarla: la memoria
OSCURO = 0.55                # lo que queda de luz en el fondo difuminado


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _invalida(v, campos, donde):
    for k in campos:
        a, b, _ = RANGOS[k]
        if k in v and not (_num(v[k]) and a <= v[k] <= b):
            return f"{donde}: {k} debe ser un número entre {a:g} y {b:g}"
    return None


def invalido(e):
    """Texto del error si el encuadre `e` no vale, o None."""
    if not isinstance(e, dict):
        return "encuadre debe ser un objeto"
    if raros := sorted(set(map(str, e)) - set(CAMPOS)):
        return f"encuadre: no existe {', '.join(raros)} (hay {', '.join(CAMPOS)})"
    if error := _invalida(e, RANGOS, "encuadre"):
        return error
    if "fondo" in e and e["fondo"] not in FONDOS:
        return f"encuadre: el fondo debe ser {', '.join(FONDOS[:-1])} o {FONDOS[-1]}"
    if "vertical" in e and not (_num(e["vertical"]) and LADO[0] <= e["vertical"] <= LADO[1]):
        return f"encuadre: vertical debe ser un número entre {LADO[0]:g} y {LADO[1]:g}"
    if "hasta" in e:
        h = e["hasta"]
        if not isinstance(h, dict) or set(h) - set(VISTA):
            return f"encuadre: «hasta» debe ser {{{', '.join(VISTA)}}}"
        return _invalida(h, VISTA, "encuadre final")
    return None


def _numero(v):
    v = round(float(v), 2)
    return int(v) if v == int(v) else v


def limpio(e):
    """El encuadre sin lo neutro; {} si no queda nada. Un `hasta` igual que la salida no mueve nada: se quita."""
    e = e or {}
    vista = lambda v, campos: {k: _numero(v[k]) for k in campos if v.get(k) is not None and _numero(v[k]) != RANGOS[k][2]}
    res = vista(e, RANGOS)
    if e.get("fondo") not in (None, "negro"):
        res["fondo"] = e["fondo"]
    if e.get("hasta") is not None:
        h = vista(e["hasta"], VISTA)
        if h != {k: res[k] for k in VISTA if k in res}:
            res["hasta"] = h
    if _numero(e.get("vertical") or 0):
        res["vertical"] = _numero(e["vertical"])
    return res


def apaisado(e):
    """El encuadre `e` limpio y sin lo que solo cuenta en otros formatos."""
    return {k: v for k, v in limpio(e).items() if k != "vertical"}


def fundir(actual, cambios):
    """`actual` con `cambios` encima (None quita el campo; en `hasta` se cambia solo lo que se da), limpio. ValueError si no vale."""
    res = dict(actual or {})
    for k, v in cambios.items():
        if v is None:
            res.pop(k, None)
        elif k == "hasta" and isinstance(v, dict):
            # el que no estaba sale de como empieza: si no se dice otra cosa, no se mueve
            base = res["hasta"] if "hasta" in res else {c: res[c] for c in VISTA if c in res}
            res[k] = {c: w for c, w in {**base, **v}.items() if w is not None}
        else:
            res[k] = v
    if error := invalido(res):
        raise ValueError(error)
    return limpio(res)


def suave(u):
    u = min(max(u, 0.0), 1.0)
    return u * u * (3 - 2 * u)


# --- las cuentas ------------------------------------------------------------------------------------------------------
# Todo se mide en cuadros: la imagen, colocada como sale sin encuadrar, ocupa `ancho` × `alto` cuadros con su centro en el del cuadro.

def otro_formato(cuadro):
    """Si el cuadro (ancho/alto) no es el de 16:9 en el que se edita."""
    return cuadro < 1.7


def imagen(aspecto, foto=False, cuadro=CUADRO):
    """(ancho, alto) de la imagen en cuadros: un vídeo horizontal llena el cuadro y le sobra; uno vertical y las fotos van enteros."""
    if abs(aspecto - cuadro) < 0.02:
        return 1.0, 1.0
    if not foto and (aspecto >= HORIZONTAL_MIN or otro_formato(cuadro)):
        return max(1.0, aspecto / cuadro), max(1.0, cuadro / aspecto)
    return min(1.0, aspecto / cuadro), min(1.0, cuadro / aspecto)


def _gira(e, cuadro):
    """(ancho, alto) en cuadros de lo que abarca el cuadro girado."""
    g = math.radians(abs(e.get("giro") or 0))
    return math.cos(g) + math.sin(g) / cuadro, math.sin(g) * cuadro + math.cos(g)


def base(e, ancho, alto, cuadro=CUADRO):
    """Lo que se amplía siempre, antes de la escala elegida: para que el giro no enseñe las esquinas y para llenar el cuadro."""
    a, b = _gira(e, cuadro)
    llena = e.get("fondo") == "llenar"
    return max(1.0, a / ancho if llena or ancho >= 1 else 1.0, b / alto if llena or alto >= 1 else 1.0)


def vista(e, ancho, alto, u=0.0, cuadro=CUADRO):
    """(escala, cx, cy) con `u` (0 a 1) del clip recorrido: el cuadro enseña un trozo de 1/escala con su centro en (cx, cy), en cuadros
    desde el centro."""
    k, h = suave(u), e.get("hasta")
    v = [e.get(c, RANGOS[c][2]) for c in VISTA]
    if h is not None:
        v = [p + (h.get(c, RANGOS[c][2]) - p) * k for p, c in zip(v, VISTA)]
    s = base(e, ancho, alto, cuadro) * v[0] / 100
    a, b = _gira(e, cuadro)
    return s, v[1] / 100 * max(0.0, (ancho - a / s) / 2), v[2] / 100 * max(0.0, (alto - b / s) / 2)


def en_formato(e, aspecto, cuadro, foto=False):
    """El encuadre que enseña en un `cuadro` vertical o cuadrado lo mismo que `e` en 16:9: el mismo alto de imagen y, a lo ancho, la parte que
    diga `vertical`. Una foto que no llega a llenarlo va entera sobre ella misma borrosa, si no se eligió otro fondo."""
    e = limpio(e)
    lado = e.pop("vertical", 0) / 100
    if not otro_formato(cuadro):
        return e
    if foto and "fondo" not in e:
        e["fondo"] = "difuminado"
    an, al = imagen_tras_fondo(e, *imagen(aspecto, foto))
    res = {k: v for k, v in e.items() if k not in (*VISTA, "hasta")}
    an2, al2 = imagen_tras_fondo(res, *imagen(aspecto, foto, cuadro))
    minimo, (a, b), (a2, b2) = base(res, an2, al2, cuadro), _gira(e, CUADRO), _gira(e, cuadro)
    ia, il = imagen(aspecto, foto)
    ja, jl = imagen(aspecto, foto, cuadro)

    def pasar(u):
        s, cx, cy = vista(e, an, al, u)
        s2 = max(minimo, minimo * s / base(e, an, al) if foto else s * il / jl)        # las fotos, enteras; un vídeo, con el mismo alto
        medio, medio2 = min(a / s / ia, 1) / 2, min(a2 / s2 / ja, 1) / 2                     # medio ancho de lo que se ve, en partes de la imagen
        x = (cx / ia + lado * max(medio - medio2, 0)) * ja
        y = cy / il * jl
        hx, hy = max(0.0, (an2 - a2 / s2) / 2), max(0.0, (al2 - b2 / s2) / 2)
        parte = lambda v, h: min(max(v / h * 100, -100.0), 100.0) if h > 1e-9 else 0.0
        return {"escala": s2 / minimo * 100, "x": parte(x, hx), "y": parte(y, hy)}
    res.update(pasar(0.0))
    if e.get("hasta") is not None:
        res["hasta"] = pasar(1.0)
    return res


# --- ffmpeg -----------------------------------------------------------------------------------------------------------

def _par(x):
    return max(int(x / 2 + 0.5) * 2, 2)


def tamano(e, aspecto, W, H, origen, foto=False):
    """((ancho, alto) en px a los que se prepara la imagen, cuánto es eso respecto a como sale sin encuadrar). Se prepara más grande si se va
    a ampliar y el original (`origen`, sus px de ancho) lo tiene: ampliar un 5K a 1080p no pierde detalle."""
    an, al = imagen(aspecto, foto, W / H)
    pw, ph = W * an, H * al
    k = min(vista(e, *(imagen_tras_fondo(e, an, al)), u, W / H)[0] for u in (0.0, 1.0))
    k = max(1.0, min(k, origen / pw, math.sqrt(PIXELES_MAX / (pw * ph))))
    return (_par(pw * k), _par(ph * k)), k


def visto(aspecto, foto=False):
    """((parte del ancho, del alto) de la imagen que se ve en un cuadro de 16:9 sin encuadrar, su diagonal partida por la de esa parte): donde
    van la viñeta y las zonas (ver color.filtros)."""
    an, al = imagen(aspecto, foto)
    fx, fy = min(1.0, 1 / an), min(1.0, 1 / al)
    return (fx, fy), math.hypot(an * CUADRO, al) / math.hypot(an * fx * CUADRO, al * fy)


def imagen_tras_fondo(e, ancho, alto):
    """(ancho, alto) de la imagen con su fondo puesto: el difuminado llena el cuadro y se mueve con ella."""
    return (max(ancho, 1.0), max(alto, 1.0)) if e.get("fondo") == "difuminado" else (ancho, alto)


def difuminado(pw, ph, W, H, i=0, rgb=False):
    """El filtro que pone una imagen de pw×ph sobre ella misma ampliada y borrosa, de W×H."""
    luz = f"lutrgb=r=val*{OSCURO}:g=val*{OSCURO}:b=val*{OSCURO}" if rgb else f"lutyuv=y=(val-minval)*{OSCURO}+minval"
    a, b, c = (f"[enc{x}{i}]" for x in "abc")
    return (f"split{a}{b};{b}scale={W}:{H}:force_original_aspect_ratio=increase:flags=fast_bilinear,crop={W}:{H},scale=40:24:flags=area,gblur=sigma=1.2,"
            f"scale={W}:{H}:flags=bicubic,{luz},setsar=1{c};{a}setsar=1[encd{i}];{c}[encd{i}]overlay={'format=gbrp:' if rgb else ''}x=(W-w)/2:y=(H-h)/2")


def filtros(e, aspecto, pw, ph, W, H, avance="0", foto=False, i=0):
    """Los filtros que pasan la imagen entera, de pw×ph px, al cuadro de W×H con su fondo y su encuadre. `avance`: la expresión de ffmpeg
    (con `in`, el fotograma desde 1) que dice cuánto del clip se lleva, de 0 a 1. `i`: distingue las etiquetas si hay varios en un grafo."""
    cuadro = W / H
    an, al = imagen(aspecto, foto, cuadro)
    k = max(pw / (W * an), ph / (H * al))                       # px de la imagen preparada por px del cuadro
    cw, ch = _par(max(W * k, pw)), _par(max(H * k, ph))
    res = []
    if (cw, ch) != (pw, ph):
        res.append(difuminado(pw, ph, cw, ch, i, foto) if e.get("fondo") == "difuminado" else f"pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:color=black")
    if e.get("fondo") == "difuminado":
        an, al = imagen_tras_fondo(e, an, al)
    a, b = _gira(e, cuadro)
    # lo que se llega a ver en todo el clip, en cuadros desde el centro
    lados = [(cx - a / s / 2, cy - b / s / 2, cx + a / s / 2, cy + b / s / 2) for s, cx, cy in (vista(e, an, al, n / 16, cuadro) for n in range(17))]
    x0, y0, x1, y1 = min(v[0] for v in lados), min(v[1] for v in lados), max(v[2] for v in lados), max(v[3] for v in lados)
    ex, ey = W * k, H * k                                       # px por cuadro
    rw, rh = min(cw, _par((x1 - x0) * ex)), min(ch, _par((y1 - y0) * ey))
    # en posición par: el color va a la mitad de tamaño y, con más de un byte por muestra (10 bits, o lo que da la gráfica), `crop` se equivoca en
    # las impares y lo destroza. Lo que mueve la imagen (perspective) cuenta desde aquí, así que no se nota.
    rx = min(max(int(cw / 2 + x0 * ex + 0.5), 0), cw - rw) // 2 * 2
    ry = min(max(int(ch / 2 + y0 * ey + 0.5), 0), ch - rh) // 2 * 2
    if (rw, rh) != (cw, ch):
        res.append(f"crop={rw}:{rh}:{rx}:{ry}")
    if (rw, rh) != (W, H):
        res.append(f"scale={W}:{H}:flags=lanczos")
    res.append("setsar=1")
    if e.get("hasta") is not None or e.get("giro"):
        res.append(_perspectiva(e, an, al, avance, (rx - cw / 2) / ex, (ry - ch / 2) / ey, rw / ex, rh / ey, cuadro))
    return res


def _perspectiva(e, an, al, avance, x0, y0, rw, rh, cuadro):
    """El `perspective` que lleva al cuadro la vista de cada fotograma, desde un recorte que empieza en (x0, y0) y mide rw×rh cuadros."""
    h = e.get("hasta")
    v = [e.get(c, RANGOS[c][2]) for c in VISTA]
    w = v if h is None else [h.get(c, RANGOS[c][2]) for c in VISTA]
    f = base(e, an, al, cuadro)
    a, b = _gira(e, cuadro)
    g = math.radians(e.get("giro") or 0)
    # st(0): el avance, suavizado; st(1): la escala; st(2), st(3): el centro
    pre = (f"st(0,clip({avance},0,1));st(0,ld(0)*ld(0)*(3-2*ld(0)));st(1,{f / 100:.8f}*({v[0]:g}+{w[0] - v[0]:g}*ld(0)));"
           f"st(2,({v[1] / 100:.6f}+{(w[1] - v[1]) / 100:.6f}*ld(0))*max(0,({an:.8f}-{a:.8f}/ld(1))/2));"
           f"st(3,({v[2] / 100:.6f}+{(w[2] - v[2]) / 100:.6f}*ld(0))*max(0,({al:.8f}-{b:.8f}/ld(1))/2));")
    puntos = []
    for n, (sx, sy) in enumerate(((-0.5, -0.5), (0.5, -0.5), (-0.5, 0.5), (0.5, 0.5))):
        # la esquina del cuadro, girada al revés que la imagen (en altos, para que el giro no la deforme)
        qx = (sx * cuadro * math.cos(g) + sy * math.sin(g)) / cuadro
        qy = -sx * cuadro * math.sin(g) + sy * math.cos(g)
        puntos.append(f"x{n}='{pre}W*(ld(2)+({qx:.8f})/ld(1)-({x0:.8f}))/{rw:.8f}':y{n}='{pre}H*(ld(3)+({qy:.8f})/ld(1)-({y0:.8f}))/{rh:.8f}'")
    return f"perspective={':'.join(puntos)}:interpolation=cubic:sense=source:eval={'frame' if h is not None else 'init'}"


# --- otros usos -------------------------------------------------------------------------------------------------------

def final(e):
    """El encuadre quieto en el que acaba `e`."""
    if e.get("hasta") is None:
        return dict(e)
    return limpio({**{k: v for k, v in e.items() if k not in (*VISTA, "hasta")}, **e["hasta"]})


def partir(e, u):
    """Los encuadres de las dos mitades de un clip cortado cuando lleva `u` (0 a 1): se siguen, cada una con su arrancada y su frenada."""
    if e.get("hasta") is None:
        return dict(e), dict(e)
    k, h = suave(u), e["hasta"]
    medio = {c: e.get(c, RANGOS[c][2]) + (h.get(c, RANGOS[c][2]) - e.get(c, RANGOS[c][2])) * k for c in VISTA}
    quieto = {c: v for c, v in e.items() if c not in (*VISTA, "hasta")}
    return limpio({**e, "hasta": medio}), limpio({**quieto, **medio, "hasta": h})
