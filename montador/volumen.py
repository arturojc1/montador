"""El volumen que cambia a lo largo de un sonido: puntos [segundo, dB] unidos por rectas. Antes del primero y después del último se queda igual.

En un clip van en `volumen_puntos`, con los segundos del original: si se recorta o se acelera, siguen donde estaban. En la música de un segmento, en
`puntos` (estudio/musica.json), contando desde que empieza a sonar. Se suman a lo demás: el nivel del clip o de la pista, los fundidos y lo que baja
la música con las voces. estudio.js hace la misma cuenta al reproducir (volPunto).
"""
import math

MIN_DB, MAX_DB = -30.0, 6.0         # en MIN_DB, silencio
MAXIMO = 60


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def invalidos(puntos):
    """Texto del error si `puntos` no vale, o None."""
    if not isinstance(puntos, (list, tuple)) or not all(isinstance(p, (list, tuple)) and len(p) == 2 and _num(p[0]) and _num(p[1]) for p in puntos):
        return "los puntos de volumen deben ser una lista de [segundo, dB]"
    if len(puntos) > MAXIMO:
        return f"no caben más de {MAXIMO} puntos de volumen"
    if any(p[0] < 0 or not MIN_DB <= p[1] <= MAX_DB for p in puntos):
        return f"los puntos de volumen van de {MIN_DB:g} (silencio) a {MAX_DB:g} dB, en un segundo a partir de 0"
    return None


def limpios(puntos):
    """En orden, a la centésima y sin dos en el mismo sitio (manda el último); None si no cambian nada."""
    por_s = {round(float(s), 2): round(float(db), 1) for s, db in puntos or ()}
    res = [[s, por_s[s]] for s in sorted(por_s)]
    return res if any(db for _, db in res) else None


def en(puntos, s):
    """Los dB en el segundo `s`."""
    if not puntos:
        return 0.0
    if s <= puntos[0][0]:
        return puntos[0][1]
    for (a, x), (b, y) in zip(puntos, puntos[1:]):
        if s < b:
            return x + (y - x) * (s - a) / (b - a)
    return puntos[-1][1]


def filtro(puntos, desde=0.0, v=1.0):
    """El filtro de ffmpeg, con su coma detrás, para un sonido que empieza en el segundo `desde` de los puntos y va a `v` veces su velocidad; "" si no hay."""
    if not puntos:
        return ""
    p = [((s - desde) / v, db) for s, db in puntos]
    cad = f"{p[-1][1]:g}"
    for (a, x), (b, y) in reversed(list(zip(p, p[1:]))):
        cad = f"if(lt(t,{b:.3f}),{x:g}+({y - x:g})*(t-({a:.3f}))/{b - a:.3f},{cad})"
    db = f"if(lt(t,{p[0][0]:.3f}),{p[0][1]:g},{cad})"
    mudo = any(d <= MIN_DB for _, d in puntos)
    return f"asetnsamples=n=256:p=0,volume='st(0,{db});" + (f"if(lte(ld(0),{MIN_DB:g}),0,pow(10,ld(0)/20))" if mudo else "pow(10,ld(0)/20)") + "':eval=frame,"
