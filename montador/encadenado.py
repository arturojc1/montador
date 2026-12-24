"""Fundido encadenado: la imagen de un clip (o una foto) aparece poco a poco sobre la del anterior.

El campo `encadenado_s` va en el elemento que entra y dice cuánto dura, de 0 a MAX_S s. No cambia lo que dura nada ni dónde está el
corte: empieza en él, y mientras dura se sigue viendo por debajo lo que venía después de la salida del anterior (o su último
fotograma, si el vídeo se acaba). Con un fundido desde negro (`fundido_img_entrada_s`) no cuenta: el clip ya entra de otra forma.

La mezcla se hornea: en el montaje, en la toma que entra; en la vista previa, en su copia corregida (corregidos.py), que cuesta lo
mismo de reproducir que un clip cualquiera. En las fotos la hace la página, que solo tiene que cambiar una opacidad.
"""
from . import velocidad

MAX_S = 1.0          # cabe en el margen con el que se miran los clips estabilizados (optica.MARGEN_S)
ZOOM_PCT = 8.0       # elecciones.ZOOM_PCT_DEFECTO
DEL_ANTERIOR = ("archivo", "entrada_s", "salida_s", "color", "audio", "optica", "velocidad", "rampa", "zoom", "zoom_pct", "encuadre", "fundido_img_salida_s",
                "recuadro")


def de(c):
    """Los segundos de encadenado con que entra la toma o foto `c` (0 sin él)."""
    return 0.0 if c.get("fundido_img_entrada_s") else float(c.get("encadenado_s") or 0)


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


def escala(previo, toma, llena_previo=1.0, llena=1.0):
    """A qué escala va la cola del anterior dentro de la copia de la toma que entra, para que se vea como se veía: la página
    amplía la copia entera con el zoom y el encuadre (`llena`) de la que entra. No deja asomar los bordes en ningún momento."""
    avance = min(de(toma) / max(velocidad.largo(toma), 1e-6), 1)
    return llena_previo * zoom(previo, 1) / (llena * min(zoom(toma, 0), zoom(toma, avance)))


def mezcla(principal, cola, n, desde_s=0.0):
    """[principal] + [cola] (de `n` fotogramas desde 0): la cola encima, yéndose, desde el segundo `desde_s`. Falta la etiqueta de salida."""
    mueve = f",setpts=PTS+{desde_s:.4f}/TB" if desde_s else ""
    return (f"[{cola}]format=yuva420p,fade=t=out:s=0:n={n}:alpha=1{mueve}[{cola}_a];"
            f"[{principal}][{cola}_a]overlay=eof_action=pass,format=yuv420p")
