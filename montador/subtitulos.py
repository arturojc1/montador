"""Los subtítulos: las frases que se oyen en el montaje, repartidas en rótulos que se pueden leer, sobre la imagen o en un .srt."""
import math

LINEA = 42                  # letras por línea, y dos líneas por rótulo: lo normal en subtítulos
MIN_S = 0.8                 # lo menos que está un rótulo, si la frase da para eso
_FUERTE, _FLOJO = ".?!…", ",;:"


def _lineas(texto):
    """El texto en una línea, o en dos lo más parejas posible."""
    if len(texto) <= LINEA:
        return texto
    palabras = texto.split()
    cortes = [(" ".join(palabras[:k]), " ".join(palabras[k:])) for k in range(1, len(palabras))]
    if not cortes:
        return texto
    a, b = min(cortes, key=lambda c: (max(len(c[0]), len(c[1])) > LINEA, abs(len(c[0]) - len(c[1])) - (8 if c[0][-1] in _FUERTE + _FLOJO else 0)))
    return f"{a}\n{b}"


def _trozos(texto):
    """El texto en rótulos de dos líneas como mucho, cortando si se puede donde acaba una oración."""
    palabras, res = texto.split(), []
    while palabras:
        n = largo = 0
        while n < len(palabras) and largo + len(palabras[n]) + (n > 0) <= 2 * LINEA - 6:
            largo += len(palabras[n]) + (n > 0)
            n += 1
        n = max(n, 1)
        if n < len(palabras):
            # el mejor corte de la segunda mitad: punto, coma o, si no hay, donde llegue sin dejar suelta la última palabra
            for signos, desde in ((_FUERTE, 0.3), (_FLOJO, 0.5)):
                k = next((k for k in range(n, 0, -1) if palabras[k - 1][-1] in signos and len(" ".join(palabras[:k])) >= largo * desde), None)
                if k:
                    n = k
                    break
            else:
                if len(palabras) - n == 1 and n > 2:
                    n -= 1
        res.append(" ".join(palabras[:n]))
        palabras = palabras[n:]
    return res


VISTO_MIN_S = 0.5


def partir(a, b, texto):
    """[(desde, hasta, texto)]: la frase que se dice de `a` a `b`, en rótulos; el tiempo se reparte según las letras."""
    texto = " ".join(str(texto or "").split())
    if not texto or b <= a:
        return []
    trozos = _trozos(texto)
    while len(trozos) > 1 and (b - a) / len(trozos) < MIN_S:            # dicho muy deprisa: menos rótulos y más largos
        k = min(range(len(trozos) - 1), key=lambda k: len(trozos[k]) + len(trozos[k + 1]))
        trozos[k:k + 2] = [trozos[k] + " " + trozos[k + 1]]
    total, t, res = sum(len(x) for x in trozos), a, []
    for k, x in enumerate(trozos):
        fin = b if k == len(trozos) - 1 else t + (b - a) * len(x) / total
        res.append((round(t, 3), round(fin, 3), _lineas(x)))
        t = fin
    return res


def de_toma(toma):
    """[(desde, hasta, texto)] de lo que se oye en la toma, en segundos desde que empieza en el montaje. `voz_frases`: [[inicio, fin,
    texto, id]] en segundos del original; si la toma corta una frase, de ella queda la parte que se oye."""
    from . import velocidad
    v, e, s = velocidad.de(toma), toma["entrada_s"], toma["salida_s"]
    res = []
    for ini, fin, texto, *_ in toma.get("voz_frases") or ():
        partes = partir(ini, fin, texto)
        for a, b, x in partes:
            entera = b - a
            a, b = max(a, e), min(b, s)
            # lo que asoma de un rótulo cortado sin tiempo de leerse no se pone; una frase corta entera, sí
            if b - a > 0 and ((b - a) / v >= VISTO_MIN_S or b - a >= entera - 0.05):
                res.append((round((a - e) / v, 3), round((b - e) / v, 3), x))
    return res


def de_edl(edl):
    """Los de todo un segmento, en segundos desde su principio."""
    return [(round(t["t_segmento_s"] + a, 3), round(t["t_segmento_s"] + b, 3), x) for t in edl.get("tomas") or () for a, b, x in de_toma(t)]


def del_montaje(lista, edls, fps):
    """Los del vídeo entero: `lista`, las piezas de montaje.piezas (con `en_f` y, si es solo un tramo, ya recortadas); `edls`, {id: edl}."""
    res = []
    for p in lista:
        if p["tipo"] != "segmento":
            continue
        ini, fin = p["en_f"] / fps, (p["en_f"] + p["frames"]) / fps
        base = ini - p.get("desde_f", 0) / fps
        for a, b, x in de_edl(edls.get(p["id"]) or {}):
            a, b = max(base + a, ini), min(base + b, fin)
            if b - a > 0.15:
                res.append((round(a, 3), round(b, 3), x))
    return res


def _hora(s):
    ms = max(0, math.floor(s * 1000 + 0.5))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt(rotulos):
    return "".join(f"{k}\n{_hora(a)} --> {_hora(b)}\n{x}\n\n" for k, (a, b, x) in enumerate(rotulos, 1))
