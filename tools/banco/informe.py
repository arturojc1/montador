#!/usr/bin/env python3
"""Informe del banco de fluidez: lee los JSON que guarda el modo banco de la página (`<banco>/.cache/banco/<corrida>-<nivel>.json`,
montador/estudio_web/banco.js) y las muestras de CPU y memoria del ejecutor (`sistema-<corrida>.json`, muestrear.py) y escribe
un informe en Markdown: la tabla de métricas por nivel, el veredicto de cada uno contra los umbrales del diseño
(docs/superpowers/specs/2026-12-21-banco-de-fluidez-design.md) y el margen que cuesta cada efecto respecto a su base.

Uso: informe.py BANCO [--corrida ID]... [--salida FICHERO.md|-]
Sin --salida escribe docs/investigacion/AAAA-MM-DD-banco-de-fluidez.md (junto a este repositorio) y dice dónde. Solo stdlib.
"""
import argparse
import datetime
import json
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NIVELES = ("N0", "N1", "N2", "N3", "N4", "N5", "N6", "N7", "N8", "N9", "N10", "F0", "F1", "F2")
FRACCION_CABE = 0.10          # un efecto «cabe» si cada métrica sube menos de este tanto de su umbral

# Cada métrica: (clave, etiqueta, umbral, estricto). El valor sale de `metricas()`. «Cumple» es valor <= umbral
# (valor < umbral si es estricto).
METRICAS = (
    ("p99_ms", "Intervalo entre fotogramas, p99 (ms)", 60.0, False),
    ("pct_80", "Intervalos de más de 80 ms (%)", 0.5, False),
    ("perdidos_pct", "Fotogramas perdidos (%)", 0.5, False),
    ("cruce_p95_ms", "Cruce de clip, p95 (ms)", 80.0, False),
    ("cruce_max_ms", "Cruce de clip, máximo (ms)", 120.0, False),
    ("tarea_max_ms", "Tarea larga máxima (ms)", 100.0, False),
    ("tareas_min", "Tareas largas de más de 50 ms por minuto", 5.0, True),
    ("deriva_audio_p95_ms", "Deriva de la música, p95 (ms)", 40.0, False),
    ("deriva_audio_max_ms", "Deriva de la música, máxima (ms)", 80.0, False),
    ("deriva_video_p95_ms", "Deriva del vídeo, p95 (ms)", 40.0, False),
    ("deriva_video_max_ms", "Deriva del vídeo, máxima (ms)", 80.0, False),
    ("cpu_web", "CPU del proceso web (% de un núcleo, media)", 70.0, False),
)
INFORMATIVAS = (          # se muestran, pero no entran en el veredicto
    ("p50_ms", "Intervalo entre fotogramas, p50 (ms)"),
    ("max_ms", "Intervalo entre fotogramas, máximo (ms)"),
    ("saltos", "Fotogramas no presentados (rVFC)"),
    ("cruces_n", "Cruces de clip medidos"),
    ("cruce_hueco_max_ms", "Mayor hueco entre fotogramas en un cruce (ms)"),
    ("raf_p99_ms", "Repintado (rAF), p99 (ms)"),
    ("cpu_gpu", "CPU del proceso gráfico (% de un núcleo)"),
    ("cpu_app", "CPU del proceso principal de la app (% de un núcleo)"),
    ("rss_web_mb", "Memoria del proceso web, máxima (MB)"),
)
# (nivel, base, qué añade): el margen de cada efecto o carga respecto a su base
COMPARACIONES = (
    ("N1", "N0", "fundidos de imagen"), ("N2", "N0", "zoom"), ("N3", "N0", "sonido ambiente"),
    ("N4", "N0", "los tres efectos a la vez"), ("N5", "N4", "cortes densos (clips de ~1 s)"),
    ("N6", "N5", "interfaz cargada"), ("N7", "N0", "corrección de color"),
    ("N8", "N5", "corrección de color y de sonido"), ("N9", "N5", "textos y subtítulos"), ("N10", "N8", "un encadenado en cada corte"),
    ("F1", "F0", "zoom y fundidos en las fotos"), ("F2", "F1", "fotos encadenadas"),
)
EFECTOS_ESPERADOS = {   # lo que debe haber aplicado el nivel (segmento.efectos de cada JSON) para que valga como medida
    "N1": ("fundido_img",), "N2": ("zoom",), "N3": ("ambiente",), "N4": ("fundido_img", "zoom", "ambiente"),
    "N5": ("fundido_img", "zoom", "ambiente"), "N6": ("fundido_img", "zoom", "ambiente"),
    "N7": ("color",), "N8": ("fundido_img", "zoom", "ambiente", "color", "audio"),
    "N9": ("fundido_img", "zoom", "ambiente", "texto"), "N10": ("zoom", "ambiente", "color", "encadenado"),
    "F1": ("fotos_con_efecto",), "F2": ("fotos_con_efecto", "fotos_encadenadas")}
DESCRIPCION = {
    "N0": "base (cortes de 3 a 6 s)", "N1": "fundidos de imagen", "N2": "zoom", "N3": "sonido ambiente",
    "N4": "todo a la vez", "N5": "todo, clips de 1 s", "N6": "N5 + interfaz cargada", "N7": "color corregido",
    "N8": "N5 + color y sonido corregidos", "N9": "N5 + textos y subtítulos", "F0": "fotos sin efecto",
    "F1": "fotos con zoom y fundidos", "N10": "clips de 1 s encadenados y con color", "F2": "fotos encadenadas"}


# --- lectura -----------------------------------------------------------------------------------------------------------

def cargar(banco):
    """{corrida: {"niveles": {nivel: datos}, "sistema": datos|None, "etiqueta": texto}} de <banco>/.cache/banco/*.json."""
    carpeta = os.path.join(banco, ".cache", "banco")
    res = {}
    if not os.path.isdir(carpeta):
        return res
    for f in sorted(os.listdir(carpeta)):
        if not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(carpeta, f), encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or not isinstance(d.get("corrida"), str):
            continue
        c = res.setdefault(d["corrida"], {"niveles": {}, "sistema": None, "etiqueta": ""})
        if "muestras" in d:
            c["sistema"] = d
            c["etiqueta"] = c["etiqueta"] or d.get("etiqueta", "")
        elif d.get("nivel") in NIVELES and "fotogramas" in d:
            c["niveles"][d["nivel"]] = d
            c["etiqueta"] = c["etiqueta"] or d.get("etiqueta", "")
    return {k: v for k, v in res.items() if v["niveles"]}


# --- métricas ----------------------------------------------------------------------------------------------------------

def _g(d, *ruta):
    for k in ruta:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d if isinstance(d, (int, float)) and not isinstance(d, bool) else None


def _epoch(fecha):
    return datetime.datetime.fromisoformat(fecha.replace("Z", "+00:00")).timestamp()


def sistema_del_nivel(sistema, datos):
    """Las muestras del ejecutor que caen en lo medido del nivel -> {cpu_web, cpu_gpu, cpu_app (medias), rss_web_mb
    (máximo)}; {} si no hay."""
    if not sistema or not datos.get("fecha") or not datos.get("medido_s"):
        return {}
    try:
        ini = _epoch(datos["fecha"]) + (datos.get("calentamiento_s") or 0)
    except ValueError:
        return {}
    fin = ini + datos["medido_s"]
    ms = [m for m in sistema.get("muestras", ()) if ini <= m.get("t", -1) <= fin]
    if not ms:
        return {}

    def media(k):
        # sin proceso web en la muestra (aún no abierto o ya cerrado) no hay CPU de la página que contar
        v = [m[k] for m in ms if isinstance(m.get(k), (int, float)) and (k == "cpu_app" or m.get("rss_web_mb"))]
        return sum(v) / len(v) if v else None
    rss = [m["rss_web_mb"] for m in ms if isinstance(m.get("rss_web_mb"), (int, float))]
    return {"cpu_web": media("cpu_web"), "cpu_gpu": media("cpu_gpu"), "cpu_app": media("cpu_app"),
            "rss_web_mb": max(rss) if rss else None, "muestras": len(ms)}


def metricas(datos, sistema=None):
    """{clave: valor|None} de un nivel (METRICAS e INFORMATIVAS). Las tareas largas, si el navegador no las da, salen de los
    intervalos de rAF (aproximadas: `tareas_aprox`)."""
    f, c, t, r = datos.get("fotogramas") or {}, datos.get("cruces") or {}, datos.get("tareas_largas") or {}, datos.get("raf") or {}
    m = {"p99_ms": _g(f, "p99"), "p50_ms": _g(f, "p50"), "max_ms": _g(f, "max"), "saltos": _g(f, "saltos_presentados"),
         "pct_80": (100.0 * f["mayor_80"] / f["n"]) if f.get("n") and "mayor_80" in f else None,
         "perdidos_pct": _g(datos, "perdidos", "pct"),
         "cruce_p95_ms": _g(c, "p95"), "cruce_max_ms": _g(c, "max"), "cruces_n": _g(c, "n"),
         "cruce_hueco_max_ms": _g(c, "hueco_ms", "max"), "raf_p99_ms": _g(r, "p99")}
    dur = datos.get("medido_s") or 0
    if t.get("soportado"):
        m["tarea_max_ms"], m["tareas_min"] = _g(t, "max_ms"), _g(t, "por_minuto")
        m["tareas_aprox"] = False
    else:
        m["tarea_max_ms"] = _g(r, "max")
        m["tareas_min"] = (r["mayor_50"] / dur * 60.0) if dur and "mayor_50" in r else None
        m["tareas_aprox"] = True
    for a, b in (("audio", "deriva_audio_ms"), ("video", "deriva_video_ms")):
        d = datos.get(b) or {}
        m[f"deriva_{a}_p95_ms"], m[f"deriva_{a}_max_ms"] = (_g(d, "p95") if d.get("n") else None), (_g(d, "max") if d.get("n") else None)
    if f.get("n", 0) == 0:                  # niveles de fotos: sin vídeo no hay intervalos que medir
        for k in ("p99_ms", "p50_ms", "max_ms", "saltos", "pct_80", "perdidos_pct", "cruce_p95_ms", "cruce_max_ms",
                  "cruce_hueco_max_ms"):
            m[k] = None
    if not c.get("n"):
        m["cruce_p95_ms"] = m["cruce_max_ms"] = None
    m.update({k: v for k, v in (sistema or {}).items() if k != "muestras"})
    for k in [x[0] for x in METRICAS + INFORMATIVAS]:
        m.setdefault(k, None)
    return m


def cumple(valor, umbral, estricto):
    return None if valor is None else (valor < umbral if estricto else valor <= umbral)


def veredicto(m):
    """(texto, [claves que fallan]): «PASA», «NO PASA» o «SIN DATOS» si no hay ninguna métrica medida."""
    res = [(k, cumple(m.get(k), u, e)) for k, _, u, e in METRICAS]
    medidas = [x for x in res if x[1] is not None]
    if not medidas:
        return "SIN DATOS", []
    fallan = [k for k, ok in medidas if not ok]
    return ("NO PASA" if fallan else "PASA"), fallan


def margen(m, base):
    """Lo que cuesta pasar de `base` a `m`: [(clave, delta, fracción del umbral)] de las métricas con valor en las dos."""
    res = []
    for k, _, u, _e in METRICAS:
        a, b = m.get(k), base.get(k)
        if a is not None and b is not None:
            res.append((k, a - b, (a - b) / u))
    return res


# --- texto -------------------------------------------------------------------------------------------------------------

def num(x, d=1):
    if x is None:
        return "—"
    s = f"{x:.{d}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".") if d > 0 and abs(x) >= 10 ** 3 else s
    return s.replace(".", ",")


def _celda(valor, clave, d=1):
    u = next(((u, e) for k, _, u, e in METRICAS if k == clave), None)
    t = num(valor, d)
    if u and cumple(valor, *u) is False:
        return f"**{t}**"
    return t


def _etiqueta_cond(c):
    return c["etiqueta"] or "sin etiqueta"


def informe_corrida(id_, c, banco):
    """El texto Markdown de una corrida."""
    niveles = [n for n in NIVELES if n in c["niveles"]]
    ms = {n: metricas(c["niveles"][n], sistema_del_nivel(c["sistema"], c["niveles"][n])) for n in niveles}
    vs = {n: veredicto(ms[n]) for n in niveles}
    primero = c["niveles"][niveles[0]]
    nav = primero.get("navegador") or {}
    l = [f"## Corrida {id_} ({_etiqueta_cond(c)})", ""]
    l.append(f"- Fecha: {primero.get('fecha', '?')}. Calidad de la vista previa: {primero.get('calidad', '?')}. "
             f"{'App de escritorio' if primero.get('en_app') else 'Estudio web'}; ventana {nav.get('ancho', '?')}×{nav.get('alto', '?')}; "
             f"{nav.get('nucleos', '?')} núcleos visibles.")
    if c["sistema"]:
        s = c["sistema"]
        l.append(f"- Entorno: {s.get('limite', '?')}; CPU y memoria muestreadas cada {num(s.get('intervalo_s'), 1)} s "
                 f"({len(s.get('muestras', ()))} muestras).")
    else:
        l.append("- Sin muestras de CPU del ejecutor (la fila de CPU queda vacía y no entra en el veredicto).")
    l.append(f"- Cada nivel: {num(primero.get('medido_s'), 0)} s medidos tras {num(primero.get('calentamiento_s'), 0)} s de calentamiento.")
    l.append("")
    notas = []
    for n in niveles:
        d = c["niveles"][n]
        if not d.get("completo", True):
            notas.append(f"{n}: la pasada no llegó al final del segmento (se midió {num(d.get('medido_s'))} s).")
        falta = [e for e in EFECTOS_ESPERADOS.get(n, ()) if not ((d.get("segmento") or {}).get("efectos") or {}).get(e)]
        if falta:
            notas.append(f"{n}: sin efectos aplicados ({', '.join(falta)}): la rama de efectos no estaba al generar el banco; "
                         "este nivel mide lo mismo que su base y no vale como coste del efecto.")
        if (d.get("segmento") or {}).get("errores"):
            notas.append(f"{n}: el segmento tiene errores en la Línea: {'; '.join(d['segmento']['errores'])}")
        if ms[n].get("tareas_aprox"):
            notas.append(f"{n}: el navegador no da tareas largas (`longtask`): se aproximan con los intervalos de repintado (rAF).")
    # --- tabla
    l.append("### Métricas por nivel")
    l.append("")
    l.append("Las cifras en **negrita** incumplen el umbral. Sin dato: —.")
    l.append("")
    l.append("| Métrica | Umbral | " + " | ".join(niveles) + " |")
    l.append("|---|---|" + "---|" * len(niveles))
    l.append("| *Nivel* | | " + " | ".join(DESCRIPCION[n] for n in niveles) + " |")
    for k, etq, u, e in METRICAS:
        d = 2 if k in ("pct_80", "perdidos_pct") else 1
        l.append(f"| {etq} | {'<' if e else '≤'} {num(u, d)} | " + " | ".join(_celda(ms[n].get(k), k, d) for n in niveles) + " |")
    for k, etq in INFORMATIVAS:
        d = 0 if k in ("saltos", "cruces_n") else 1
        l.append(f"| {etq} | | " + " | ".join(num(ms[n].get(k), d) for n in niveles) + " |")
    l.append("| **Veredicto** | | " + " | ".join(f"**{vs[n][0]}**" for n in niveles) + " |")
    l.append("")
    etq_m = dict((k, etq) for k, etq, _, _ in METRICAS)
    for n in niveles:
        if vs[n][1]:
            l.append(f"- {n} no pasa por: " + "; ".join(etq_m[k] for k in vs[n][1]) + ".")
    l.append("")
    # --- márgenes
    l.append("### Margen de cada efecto")
    l.append("")
    l.append(f"Cuánto sube cada métrica al añadir el efecto a su base, como parte de su umbral. Un efecto «cabe» si ninguna "
             f"métrica sube más del {num(FRACCION_CABE * 100, 0)} % de su umbral y el nivel pasa.")
    l.append("")
    l.append("| Efecto | Nivel | Base | Métrica que más sube | Sube | % del umbral | Cabe |")
    l.append("|---|---|---|---|---|---|---|")
    algun = False
    for n, b, etq in COMPARACIONES:
        if n not in ms or b not in ms:
            continue
        algun = True
        mg = margen(ms[n], ms[b])
        sin = [e for e in EFECTOS_ESPERADOS.get(n, ()) if not ((c["niveles"][n].get("segmento") or {}).get("efectos") or {}).get(e)]
        if not mg:
            l.append(f"| {etq} | {n} | {b} | — | — | — | sin datos |")
            continue
        k, delta, frac = max(mg, key=lambda x: x[2])
        cabe = "no vale (sin efecto aplicado)" if sin else ("sí" if frac < FRACCION_CABE and vs[n][0] == "PASA" else "no")
        u = next(u for kk, _, u, _e in METRICAS if kk == k)
        l.append(f"| {etq} | {n} | {b} | {etq_m[k]} | {'+' if delta >= 0 else ''}{num(delta, 2 if abs(delta) < 10 else 1)} | "
                 f"{num(frac * 100, 0)} % (de {num(u)}) | {cabe} |")
    if not algun:
        l.append("| (no hay pares de niveles medidos) | | | | | | |")
    l.append("")
    # --- conclusión
    l.append("### Conclusión")
    l.append("")
    medidos = [n for n in niveles if vs[n][0] != "SIN DATOS"]
    fallan = [n for n in medidos if vs[n][0] == "NO PASA"]
    if not medidos:
        l.append("Ningún nivel tiene datos.")
    elif not fallan:
        l.append("Todos los niveles medidos pasan los umbrales: los efectos se quedan tal cual y hay margen para más (el de cada "
                 "efecto está en la tabla anterior).")
    elif "N0" in fallan:
        l.append("La línea base (N0) ya no pasa: el límite es la reproducción actual de la Línea, no los efectos. "
                 f"Fallan: {', '.join(fallan)}.")
    else:
        l.append(f"Fallan {', '.join(fallan)}. Pasan: {', '.join(n for n in medidos if n not in fallan) or 'ninguno'}. "
                 "El primer nivel que falla marca qué lo provoca: " +
                 {"N1": "los fundidos de imagen", "N2": "el zoom", "N3": "el sonido ambiente", "N4": "la suma de los efectos",
                  "N5": "la densidad de cortes", "N6": "la interfaz cargada", "N7": "la corrección de color",
                  "N8": "la corrección de color y de sonido", "N9": "los textos y los subtítulos", "F1": "los efectos en las fotos",
                  "N10": "los fundidos encadenados", "F2": "las fotos encadenadas",
                  "F0": "las fotos"}.get(next(n for n in NIVELES if n in fallan), "?") +
                 ". Alternativas: aplicarlo solo al pausar, pre-renderizar los proxies con el efecto, bajar su resolución en la vista previa "
                 "o pausar repintados de onda y cajón mientras reproduce.")
    if notas:
        l += ["", "### Notas", ""] + [f"- {x}" for x in notas]
    l.append("")
    return "\n".join(l)


def informe(banco, corridas=None):
    """El informe completo (Markdown) de las corridas pedidas (por defecto, todas) del banco `banco`."""
    todas = cargar(banco)
    ids = sorted(todas) if not corridas else [c for c in corridas if c in todas]
    if not ids:
        raise ValueError(f"no hay resultados en {os.path.join(banco, '.cache', 'banco')}" +
                         (f" para la corrida {', '.join(corridas)}" if corridas else ""))
    l = [f"# Banco de fluidez: informe ({datetime.date.today().isoformat()})", "",
         f"Proyecto de prueba: `{os.path.abspath(banco)}`. Diseño: `docs/superpowers/specs/2026-12-21-banco-de-fluidez-design.md`; "
         "los umbrales son los de ese documento (provisionales). Todas las cifras de tiempo, en milisegundos.", ""]
    for i in ids:
        l.append(informe_corrida(i, todas[i], banco))
    return "\n".join(l)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Informe Markdown del banco de fluidez")
    ap.add_argument("banco", help="carpeta del proyecto de banco (la que tiene .cache/banco/)")
    ap.add_argument("--corrida", action="append", help="solo esa corrida (se puede repetir); por defecto, todas")
    ap.add_argument("--salida", help="fichero .md de salida, o - para la salida estándar "
                                     "(por defecto docs/investigacion/AAAA-MM-DD-banco-de-fluidez.md)")
    a = ap.parse_args(argv)
    try:
        texto = informe(a.banco, a.corrida)
    except ValueError as e:
        print(f"informe: {e}", file=sys.stderr)
        return 1
    if a.salida == "-":
        print(texto)
        return 0
    salida = a.salida or os.path.join(RAIZ, "docs", "investigacion", f"{datetime.date.today().isoformat()}-banco-de-fluidez.md")
    os.makedirs(os.path.dirname(os.path.abspath(salida)), exist_ok=True)
    with open(salida, "w", encoding="utf-8") as f:
        f.write(texto + "\n")
    print(f"Informe en {salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
