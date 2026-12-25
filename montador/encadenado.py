"""Transiciones: la imagen de un clip (o una foto) aparece poco a poco sobre la del anterior, disolviéndose o de otra forma.

El campo `encadenado_s` va en el elemento que entra y dice cuánto dura, de 0 a MAX_S s. No cambia lo que dura nada ni dónde está el
corte: empieza en él, y mientras dura se sigue viendo por debajo lo que venía después de la salida del anterior (o su último
fotograma, si el vídeo se acaba). Con un fundido desde negro (`fundido_img_entrada_s`) no cuenta: el clip ya entra de otra forma.

Con `transicion` entra de otra forma (TRANSICIONES); sin ese campo se disuelve. Un empuje o un barrido se mueve dentro de lo que se
ve del clip, no de su fichero entero: así no asoman las bandas ni lo que recorta el zoom.

La mezcla se hornea: en el montaje, en la toma que entra; en la vista previa, en su copia corregida (corregidos.py), que cuesta lo
mismo de reproducir que un clip cualquiera. En las fotos la hace la página, que solo mueve y cambia la opacidad de dos capas: por eso
las fotos no tienen las que necesitan más (DE_FOTO).
"""
from . import velocidad

MAX_S = 1.0          # cabe en el margen con el que se miran los clips estabilizados (optica.MARGEN_S)
ZOOM_PCT = 8.0       # elecciones.ZOOM_PCT_DEFECTO
DEL_ANTERIOR = ("archivo", "entrada_s", "salida_s", "color", "audio", "optica", "velocidad", "rampa", "lenta", "zoom", "zoom_pct", "encuadre", "fundido_img_salida_s",
                "recuadro")
TRANSICIONES = {             # nombre -> (cómo se llama en ffmpeg, si arranca y frena suave); None: se hace aquí
    "disolver": None, "zoom": None, "barrido_izq": ("smoothleft", True), "barrido_der": ("smoothright", True), "empuje_izq": ("slideleft", True),
    "empuje_der": ("slideright", True), "empuje_arr": ("slideup", True), "circulo": ("circleopen", False), "desenfoque": ("hblur", False),
    "blanco": ("fadewhite", False), "negro": ("fadeblack", False)}
DE_FOTO = ("disolver", "zoom", "empuje_izq", "empuje_der", "empuje_arr", "blanco", "negro")
DURA_S = 0.5                 # lo que dura una transición si no se dice
ZOOM_MAS = 0.6               # cuánto se acerca el anterior al irse en «zoom»


def de(c):
    """Los segundos de encadenado con que entra la toma o foto `c` (0 sin él)."""
    return 0.0 if c.get("fundido_img_entrada_s") else float(c.get("encadenado_s") or 0)


def tipo(c):
    """La transición con que entra `c`: una de TRANSICIONES."""
    return c.get("transicion") or "disolver"


def invalida(t, foto=False):
    """El error de una `transicion` que no vale, o None."""
    if not isinstance(t, str) or t not in TRANSICIONES:
        return f"transicion debe ser una de {', '.join(TRANSICIONES)}"
    return f"transicion: en las fotos solo {', '.join(DE_FOTO)}" if foto and t not in DE_FOTO else None


def fotogramas(c, total, fps):
    """Los fotogramas que dura en una toma de `total`."""
    s = de(c)
    return min(total, max(1, int(s * fps + 0.5))) if s else 0


def anterior(t):
    """Lo que hay que saber de la toma `t` para que la siguiente se funda con ella."""
    return {k: t[k] for k in DEL_ANTERIOR if t.get(k)} | {"entrada_s": t["entrada_s"]}


def zoom(c, avance):
    """La escala del zoom de `c` con el `avance` (0 a 1) recorrido."""
    pct = c.get("zoom_pct")
    k = (ZOOM_PCT if pct is None else pct) / 100
    return {"acercar": 1 + k * avance, "alejar": 1 + k * (1 - avance)}.get(c.get("zoom"), 1.0)


def amplia(toma, llena=1.0):
    """Lo menos que amplía la página la copia de `toma` mientras dura la transición: lo que se ve es 1/esto de su cuadro."""
    avance = min(de(toma) / max(velocidad.largo(toma), 1e-6), 1)
    return llena * min(zoom(toma, 0), zoom(toma, avance))


def escala(previo, toma, llena_previo=1.0, llena=1.0):
    """A qué escala va la cola del anterior dentro de la copia de la toma que entra, para que se vea como se veía: la página
    amplía la copia entera con el zoom y el encuadre (`llena`) de la que entra. No deja asomar los bordes en ningún momento."""
    return llena_previo * zoom(previo, 1) / amplia(toma, llena)


def mezcla(principal, cola, n, desde_s=0.0, tipo="disolver", ventana=None, fps=25):
    """[principal] + [cola] (de `n` fotogramas desde 0): la cola encima, yéndose, desde el segundo `desde_s`, con la transición `tipo`.
    `ventana`: (ancho, alto, x, y) de lo que se ve del cuadro, si no es entero. Falta la etiqueta de salida."""
    mueve = f",setpts=PTS+{desde_s:.4f}/TB" if desde_s else ""
    if TRANSICIONES[tipo]:
        # solo los `n` fotogramas en que se cruzan los dos pasan por la transición; se vuelven a poner sobre [principal]
        nombre, suave = TRANSICIONES[tipo]
        p = f"(N/{n})"
        reloj = f"settb=1/90000,setpts='{f'{p}*{p}*(3-2*{p})' if suave else p}*{n / fps:g}/TB'"
        ve = "crop={}:{}:{}:{},".format(*ventana) if ventana else ""
        x, y = ventana[2:] if ventana else (0, 0)
        return (f"[{principal}]split[{principal}_a][{principal}_b];[{cola}]{ve}{reloj}[{cola}_a];"
                f"[{principal}_b]trim=start={desde_s:.4f},trim=end_frame={n},{ve}{reloj}[{cola}_b];"
                f"[{cola}_a][{cola}_b]xfade=transition={nombre}:duration={n / fps:g}:offset=0,setpts='({desde_s:.4f}+N/{fps})/TB'[{cola}_c];"
                f"[{principal}_a][{cola}_c]overlay=x={x}:y={y}:eof_action=pass,format=yuv420p")
    if tipo == "zoom":
        from . import render
        cola, antes = f"{cola}_z", f"[{cola}]{render.perspective_zoom(f'1+{ZOOM_MAS:g}*pow((in-1)/{n},2)')}[{cola}_z];"
        return antes + mezcla(principal, cola, n, desde_s)
    return (f"[{cola}]format=yuva420p,fade=t=out:s=0:n={n}:alpha=1{mueve}[{cola}_a];"
            f"[{principal}][{cola}_a]overlay=eof_action=pass,format=yuv420p")
