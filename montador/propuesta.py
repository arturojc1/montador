"""Propuesta automática por segmento (`montador proponer`): llena estudio/<id>.json y estudio/musica.json.

Reglas (precisión 3 del diseño), sin las reglas a mano de Suiza:
- material: los vídeos (segmento `clips`) o las fotos (segmento `fotos`) de sus `dias` o `archivos`, sin los
  `excluidos`, en orden de fecha; se saltan los que no tienen duración, los ilegibles y los ausentes;
- cada toma dura según la energía de la canción donde cae: 1 compás si está por encima de la mediana del tramo y 2 si
  no; como mucho 2 usos por clip;
- las frases con puntuación ≥ voces.UMBRAL_SUGERIDO y las «elegida» en el estudio (sea cual sea su puntuación)
  entran como trozos con voz si caben (si no, un aviso); las «descartada», nunca;
- si las tomas no caben en el tramo, primero se acortan todas (hasta 1 compás) y solo después se quitan clips;
- se ajusta hasta llenar el tramo exacto (componer da falta_s = sobra_s = 0) y todo queda `elegido`; además se añaden
  alternativas `propuesto` de los `momentos` del catálogo.

El tramo de música de cada segmento se guarda en estudio/musica.json. Si no lo hay, se elige solo: alrededor del
estribillo (o de la zona de más energía), de la duración objetivo del segmento, de compás a compás.

Nunca se pisa un estudio/<id>.json que ya existe, salvo con `rehacer`.
"""
import os

from . import elecciones as el
from .revision import con_cerrojo

DURACION_CLIPS_S = 60.0     # duración objetivo de un segmento `clips` sin `duracion_s`
COMPASES_POR_FOTO = 2
FINAL_FOTO_S = 12.0         # la última foto se mantiene ~12 s
VENTANA_PICO_S = 16.0       # s: ventana para buscar la zona de más energía si no hay estribillo
ANTES_DEL_PICO = 1 / 3      # el estribillo (o el pico) cae a un tercio del tramo
MAX_USOS = 2
ILEGIBLE = "no se puede leer"


# --- material ------------------------------------------------------------------------------------------------------

def _nombres(e):
    a = e.get("archivo") or ""
    return {x for x in (a, e.get("id"), e.get("ruta"), os.path.basename(a)) if x}


def _usable(e, tipo):
    if e.get("tipo") != tipo or e.get("ausente"):
        return False
    if any(str(x).startswith(ILEGIBLE) for x in list(e.get("problemas") or ()) + list(e.get("problemas_auto") or ())):
        return False
    return tipo != "video" or bool(e.get("duracion_s"))


def material(seg, entradas, tipo):
    """Entradas del catálogo del segmento (`archivos` si los da, si no sus `dias`), sin `excluidos`, por fecha.
    Los nombres valen como `archivo`, `id`, ruta absoluta o nombre del fichero."""
    excluidos = set(seg.get("excluidos") or ())
    if seg.get("archivos"):
        quiero = set(seg["archivos"])
        res = [e for e in entradas if _nombres(e) & quiero]
    else:
        dias = set(seg.get("dias") or ())
        res = [e for e in entradas if e.get("dia") is not None and e.get("dia") in dias]
    res = [e for e in res if _usable(e, tipo) and not (_nombres(e) & excluidos)]
    return sorted(res, key=lambda e: (e.get("fecha") or "", e.get("ruta") or "", e.get("archivo") or ""))


# --- tramo de música -----------------------------------------------------------------------------------------------

def _pico_energia(cancion, ventana=VENTANA_PICO_S):
    """Centro (s de la canción) de la ventana de `ventana` s con más energía media, o None sin curva."""
    en = cancion.get("energia") or []
    if not en:
        return None
    mejor, centro = None, None
    j, suma = 0, 0.0
    for i, x in enumerate(en):                      # ventana [en[i].t, en[i].t + ventana)
        while j < len(en) and en[j]["t"] < x["t"] + ventana:
            suma += en[j]["rms"]; j += 1
        media = suma / max(1, j - i)
        if mejor is None or media > mejor:
            mejor, centro = media, x["t"] + ventana / 2
        suma -= x["rms"]
    return centro


def elegir_tramo(cancion, duracion_s):
    """(inicio_s, fin_s) de compás a compás de unos `duracion_s` s, con el estribillo (o el pico de energía) a un
    tercio. Si la canción es más corta, la canción entera (del primer al último inicio de compás)."""
    from . import musica
    bars = musica.compases(cancion)
    if len(bars) < 2:
        raise ValueError(f"{cancion.get('cancion')}: la rejilla no tiene compases")
    if duracion_s >= bars[-1] - bars[0]:
        return bars[0], bars[-1]
    centro = cancion.get("estribillo_s")
    if centro is None:
        centro = _pico_energia(cancion, min(VENTANA_PICO_S, duracion_s))
    ini = bars[0] if centro is None else centro - duracion_s * ANTES_DEL_PICO
    ini = min(max(ini, bars[0]), bars[-1] - duracion_s)
    t = musica.tramo(cancion, ini, ini + duracion_s)
    return t["inicio_s"], t["fin_s"]


def duracion_objetivo(seg, tipo, n_fotos=0, compas_s=2.0, compases_por_foto=COMPASES_POR_FOTO):
    if seg.get("duracion_s"):
        return float(seg["duracion_s"])
    if tipo == "fotos":
        return max(0, n_fotos - 1) * compases_por_foto * compas_s + FINAL_FOTO_S
    return DURACION_CLIPS_S


def energia_por_compas(cancion, tramo):
    """Energía media (rms) de cada compás del tramo; sin curva, todo 0."""
    en = cancion.get("energia") or []
    res = []
    for k in range(el._compases(tramo)):
        a, b = tramo["inicio_s"] + el._t(tramo, k), tramo["inicio_s"] + el._t(tramo, k + 1)
        xs = [x["rms"] for x in en if a <= x["t"] < b]
        if not xs and en:
            xs = [min(en, key=lambda x: abs(x["t"] - (a + b) / 2))["rms"]]
        res.append(sum(xs) / len(xs) if xs else 0.0)
    return res


def _mediana(xs):
    s = sorted(xs)
    if not s: return 0.0
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


# --- trozos --------------------------------------------------------------------------------------------------------

def _trozo(archivo, e, s, estado="elegido", voz=False, origen="propuesta"):
    return {"archivo": archivo, "entrada_s": round(e, 3), "salida_s": round(s, 3), "estado": estado, "ancla": None,
            "voz": voz, "origen": origen}


def _largo(tramo, n):
    """s de rango para que n compases quepan en cualquier punto del tramo."""
    return el._max_tramo(tramo, n) + el.MARGEN_2C


def _max_compases(tramo, dur):
    """Los compases más que caben en un clip de `dur` s en cualquier punto del tramo."""
    n = 0
    while n < el._compases(tramo) and _largo(tramo, n + 1) <= dur + el.EPS:
        n += 1
    return n


def _solapa(a, b, x, y):
    return a < y and b > x


def subclip(clip, duracion, uso=0, evitar=()):
    """(entrada, salida) de `duracion` s dentro del clip, centrado en un momento o en el centro (el `uso`-ésimo
    candidato primero), sin solapar `evitar`. None si no hay hueco."""
    d = clip["duracion_s"]
    duracion = min(duracion, d)
    cands = [t for t in (el.segundos(m) for m in clip.get("momentos") or ()) if t is not None and t < d]
    cands += [d / 2, d * 0.2, d * 0.8]
    uso = uso % len(cands)
    for c in cands[uso:] + cands[:uso]:
        ini = min(max(c - duracion / 2, 0.0), d - duracion)
        if not any(_solapa(ini, ini + duracion, a, b) for a, b in evitar):
            return ini, ini + duracion
    for k in range(int((d - duracion) / 0.25) + 1):
        ini = k * 0.25
        if not any(_solapa(ini, ini + duracion, a, b) for a, b in evitar):
            return ini, ini + duracion
    return None


def _rango_voz(f, clip, archivo, tramo, voces, segmento):
    """Trozo de voz que cubre la frase `f` (y las que solape) con los compases justos, o None si no se puede."""
    dur = clip["duracion_s"]
    fa, fb = f["inicio_s"] - f.get("lead_s", el.LEAD_VOZ), f["fin_s"] + el.COLA_VOZ
    for _ in range(10):
        n = 1
        while n <= el._compases(tramo) and el._min_tramo(tramo, n) < fb - fa - el.EPS:
            n += 1
        if n > el._compases(tramo):
            return None
        largo = _largo(tramo, n)
        if largo > dur + el.EPS:
            return None                          # el clip es más corto que n compases en algún sitio del tramo
        e = min(max((fa + fb) / 2 - largo / 2, 0.0), dur - largo)
        t = _trozo(archivo, e, e + largo, voz=True, origen="frase")
        cubre = el._frase(t, voces, segmento)
        if cubre is None:
            return None
        (ca, cb), _ = cubre
        if ca >= fa - el.EPS and cb <= fb + el.EPS:
            break
        fa, fb = min(fa, ca), max(fb, cb)
    else:
        return None
    if el.validar([t], tramo, voces):
        return None
    return t, el.cuadrar(t, tramo)["compases"]


def _repartidos(m, k):
    """k índices de range(m) repartidos por igual."""
    if k >= m: return list(range(m))
    if k <= 0: return []
    return sorted({int(i * m / k) for i in range(k)})


def _orden_repartido(m):
    """range(m) en un orden que va repartiendo por todo el intervalo (0, la mitad, los cuartos…)."""
    res, vistos, k = [], set(), 1
    while len(res) < m:
        for i in _repartidos(m, k):
            if i not in vistos:
                vistos.add(i); res.append(i)
        k *= 2
    return res


def proponer_clips(seg, tramo, cancion, clips, frases, idx, umbral=None):
    """Trozos de la propuesta de un segmento `clips` y avisos. `clips`: material (ya filtrado y por fecha)."""
    from . import voces as vc
    umbral = vc.UMBRAL_SUGERIDO if umbral is None else umbral
    sid = seg.get("id")
    avisos = []
    N = el._compases(tramo)
    voces = el.voces_del_proyecto(frases=frases)
    claves = {id(c): el.clave(c, idx) for c in clips}
    por_clave = {claves[id(c)]: c for c in clips}
    orden = {claves[id(c)]: i for i, c in enumerate(clips)}
    usos = {k: 0 for k in por_clave}
    usados = {k: [] for k in por_clave}          # rangos elegidos por clip

    # 1. frases: las «elegida» en el estudio (sea cual sea su puntuación) y las destacadas, de la mejor a la peor
    cand = [f for f in voces if (f.get("estado") == "elegida" or f.get("puntuacion", 0) >= umbral)
            and f.get("segmento") in (None, sid)]
    vozs = []                                    # (clave, trozo, compases)
    V = 0
    for f in sorted(cand, key=lambda f: (f.get("estado") != "elegida", -f.get("puntuacion", 0),
                                         f.get("fecha") or "", f["inicio_s"])):
        k = next((x for x in (f.get("archivo"), f.get("entrada")) if x in por_clave), None)
        if k is None:
            c = idx.get(f.get("entrada")) or idx.get(f.get("archivo"))
            k = claves.get(id(c)) if c is not None else None
        if k is None:
            continue                             # no es material del segmento
        if any(a <= f["inicio_s"] and f["fin_s"] <= b for a, b in usados[k]):
            continue                             # ya la cubre otra toma de voz
        r = _rango_voz(f, por_clave[k], k, tramo, voces, sid)
        texto = f"«{f.get('texto', '')[:40]}» ({k} {f['inicio_s']}–{f['fin_s']} s)"
        if r is None:
            avisos.append(f"la frase {texto} no cabe en una toma de voz cuadrada: no entra"); continue
        t, n = r
        if usos[k] >= MAX_USOS or any(_solapa(t["entrada_s"], t["salida_s"], a, b) for a, b in usados[k]):
            avisos.append(f"la frase {texto} se solapa con otra toma del clip: no entra"); continue
        if V + n > N:
            avisos.append(f"la frase {texto} no cabe en el tramo: no entra"); continue
        vozs.append((k, t, n)); V += n; usos[k] += 1; usados[k].append((t["entrada_s"], t["salida_s"]))

    # 2. tomas sin voz: un uso por clip y, si falta, un segundo
    energia = energia_por_compas(cancion, tramo)
    med = _mediana(energia)
    cabe = {k: _max_compases(tramo, c["duracion_s"]) for k, c in por_clave.items()}
    base = [k for k in por_clave if usos[k] == 0 and cabe[k] >= 1]
    extra = [k for k in por_clave if cabe[k] >= 1 and usos[k] < MAX_USOS]   # posibles segundos (o primeros con voz)

    def plan(items):
        """[(clave, n)] en orden de montaje con los compases por energía; -> (lista, total)."""
        seq = [(orden[k], 0, t["entrada_s"], k, n, True) for k, t, n in vozs]
        seq += [(orden[k], 1, j, k, None, False) for j, k in enumerate(items)]
        seq.sort()
        pos, res = 0, []
        for _, _, _, k, n, voz in seq:
            if not voz:
                n = 1 if pos < N and energia[pos] > med else 2
                n = min(n, cabe[k])
            res.append((k, n, voz)); pos += n
        return res, pos

    elegidos = list(base)
    _, T = plan(elegidos)
    if T > N:
        # antes de quitar clips enteros, se acortan todos (el ajuste del paso 3 los deja hasta en 1 compás);
        # solo si ni a 1 compás cada uno caben se quitan clips, repartidos, hasta que quepan con la regla de energía
        if V + len(base) > N:
            k = len(base)
            while k > 0:
                k -= 1
                elegidos = [base[i] for i in _repartidos(len(base), k)]
                if plan(elegidos)[1] <= N: break
    else:
        cuenta = {k: usos[k] + (1 if k in base else 0) for k in por_clave}
        segundos = [k for k in extra if cuenta[k] < MAX_USOS]
        for i in _orden_repartido(len(segundos)):
            if plan(elegidos)[1] >= N: break
            k = segundos[i]
            # el segundo uso tiene que caber sin solapar al primero
            if cabe[k] >= 1 and por_clave[k]["duracion_s"] >= _largo(tramo, 1) * (cuenta[k] + 1):
                elegidos.append(k); cuenta[k] += 1
    seq, T = plan(elegidos)
    largos = [n for _, n, _ in seq]
    muertos = set()                              # huecos sin trozo posible: no se alargan
    regla = list(largos)                         # lo que pide la energía en cada sitio

    # 3. ajuste exacto: alargar (antes las tomas de lo tranquilo) o acortar (antes las que ya se alargaron)
    def ajustar(largos, diff):
        libres = [i for i, (k, _, voz) in enumerate(seq) if not voz and i not in muertos]
        while diff > 0:
            cand = [i for i in libres if largos[i] < cabe[seq[i][0]]]
            if not cand: break
            i = min(cand, key=lambda i: (largos[i] - regla[i], -regla[i], largos[i], -i))
            largos[i] += 1; diff -= 1
        while diff < 0:
            cand = [i for i in libres if largos[i] > 1]
            if not cand: break
            i = max(cand, key=lambda i: (largos[i] - regla[i], largos[i], i))
            largos[i] -= 1; diff += 1
        return largos, diff

    largos, resto = ajustar(largos, N - T)
    if resto < 0:
        # ni a 1 compás caben: se quitan tomas sin voz del final hacia atrás
        while resto < 0:
            i = max((i for i, (_, _, voz) in enumerate(seq) if not voz and largos[i] > 0), default=None)
            if i is None: break
            resto += largos[i]; largos[i] = 0; muertos.add(i)
        largos, resto = ajustar(largos, resto)

    def construir(largos):
        evitar = {k: list(v) for k, v in usados.items()}
        uso = {}
        trozos = [t for _, t, _ in vozs]
        for i, ((k, _, voz), n) in enumerate(zip(seq, largos)):
            if voz or n <= 0 or i in muertos: continue
            c = por_clave[k]
            r = subclip(c, _largo(tramo, n), uso.get(k, 0), evitar[k])
            if r is None:
                muertos.add(i); largos[i] = 0      # no cabe sin solapar: el hueco desaparece
                continue
            uso[k] = uso.get(k, 0) + 1
            evitar[k].append(r)
            trozos.append(_trozo(k, *r))
        return trozos

    trozos = construir(largos)
    # la rejilla puede no ser regular: se comprueba con componer y se corrige compás a compás
    for _ in range(2 * N + 2):
        r = el.componer(trozos, tramo, list(por_clave.values()), voces)
        if not r["falta_s"] and not r["sobra_s"] and not any("recortado" in a for a in r["avisos"]):
            break
        total = sum(x["compases"] for x in r["tomas"])
        nuevos, _ = ajustar(list(largos), (N - total) or (-1 if r["sobra_s"] else 1))
        if nuevos == largos: break
        largos = nuevos
        trozos = construir(largos)

    # 4. alternativas de los momentos (y los clips que no han entrado)
    ocupados = {k: [(t["entrada_s"], t["salida_s"]) for t in trozos if t["archivo"] == k] for k in por_clave}
    largo2 = _largo(tramo, 2)
    for k, c in por_clave.items():
        n = 0
        for m in c.get("momentos") or ():
            t = el.segundos(m)
            if t is None or n >= el.MAX_ALTERNATIVAS: continue
            e, s = max(0.0, t - largo2 / 2), min(c["duracion_s"], t + largo2 / 2)
            if s - e <= 0 or el._n_compases(s - e, tramo) == 0: continue
            if any(_solapa(e, s, a, b) for a, b in ocupados[k]): continue
            ocupados[k].append((e, s)); n += 1
            trozos.append(_trozo(k, e, s, estado="propuesto", origen="catalogo"))
        if not ocupados[k] and cabe[k] >= 1:
            e, s = subclip(c, largo2)
            trozos.append(_trozo(k, e, s, estado="propuesto", origen="catalogo"))
    return trozos, avisos


# --- proyecto ------------------------------------------------------------------------------------------------------

@con_cerrojo        # lee estudio/ y lo escribe: un guardado del estudio no puede colarse en medio
def proponer(d, p=None, catalogo=None, musica=None, frases=None, rehacer=()):
    """Para cada segmento sin estudio/<id>.json (o en `rehacer`), crea su propuesta; elige y guarda el tramo de
    música que falte en estudio/musica.json. `p`, `catalogo` (lista de entradas), `musica` (canciones de
    musica.json) y `frases` (de frases.json) por defecto se leen del proyecto `d`. -> líneas de resumen."""
    from . import catalogo as cat, musica as mu, proyecto, voces as vc
    p = proyecto.cargar(d) if p is None else p
    entradas = el._entradas(cat.cargar(d) if catalogo is None else catalogo)
    canciones = mu.cargar(d) if musica is None else musica
    frases = vc.cargar_frases(d) if frases is None else frases
    segs = p.get("segmentos") or []
    ids = [s.get("id") for s in segs]
    for sid in ids: el.validar_id(sid)
    if len(set(ids)) != len(ids):
        raise ValueError("hay ids de segmento repetidos en proyecto.json")
    for sid in rehacer or ():
        if sid not in ids:
            raise ValueError(f"--rehacer {sid}: no hay ningún segmento con ese id")
    idx = el.indice(entradas)
    me = el.cargar_musica_estudio(d)
    lineas = []
    for seg in segs:
        sid = seg["id"]
        previo = me["segmentos"].get(sid)
        try:
            lineas += _proponer_segmento(d, p, seg, sid in (rehacer or ()), entradas, canciones, frases, idx, me)
        except ValueError as x:
            # un segmento que falla no para los demás ni deja estudio/musica.json a medias
            if previo is None:
                me["segmentos"].pop(sid, None)
            else:
                me["segmentos"][sid] = previo
            lineas.append(f"{sid}: AVISO: sin propuesta, no se pudo hacer ({x})")
    return lineas


def _proponer_segmento(d, p, seg, rehace, entradas, canciones, frases, idx, me):
    """Propuesta de un segmento. Solo escribe al final, cuando ya está todo calculado: primero el tramo en
    estudio/musica.json (si cambia) y después estudio/<id>.json. ValueError si no se puede."""
    from . import musica as mu
    sid, tipo = seg["id"], seg.get("tipo")
    if tipo not in ("clips", "fotos"):
        raise ValueError(f"tipo «{tipo}» no válido (clips o fotos)")
    existe = el.cargar_estudio(d, sid) is not None
    mat = material(seg, entradas, "video" if tipo == "clips" else "foto")
    cpf = int(seg.get("compases_por_foto") or COMPASES_POR_FOTO)
    avisos, lineas = [], []
    cambia_tramo = False

    # tramo de música: una entrada sin "auto": true es del autor y no se toca
    actual = me["segmentos"].get(sid)
    canonica = el.cancion_canonica(canciones, seg["cancion"]) if seg.get("cancion") else None
    if actual is None or (actual.get("auto") is True and (actual.get("cancion") != canonica or rehace)):
        if not seg.get("cancion"):
            avisos.append("sin canción en proyecto.json: no se elige tramo")
        elif tipo == "fotos" and not mat:
            avisos.append("sin fotos: no se elige tramo")
        else:
            try:
                c = mu.buscar(canciones, seg["cancion"])
                dur = duracion_objetivo(seg, tipo, len(mat), c.get("compas_s") or 2.0, cpf)
                ini, fin = elegir_tramo(c, dur)
                me["segmentos"][sid] = {"cancion": c["cancion"], "tramo": {"inicio_s": ini, "fin_s": fin},
                                        "auto": True}
                cambia_tramo = True
                avisos.append(f"tramo de «{c['cancion']}»: {ini}–{fin} s ({round(fin - ini, 1)} s)")
            except ValueError as x:
                avisos.append(f"no se puede elegir el tramo: {x}")

    def guardar_tramo():
        if cambia_tramo:
            el.guardar_musica_estudio(d, me)

    if existe and not rehace:
        guardar_tramo()
        lineas.append(f"{sid}: ya tiene estudio/{sid}.json; no lo toco (usa --rehacer {sid})")
    elif tipo == "fotos":
        fotos = [el.clave(e, idx) for e in mat]
        # --rehacer parte de cero: ni los giros ni los efectos de imagen (zoom, fundidos) de las fotos se conservan
        datos = {"fotos": fotos, "final": fotos[-1] if fotos else None, "compases_por_foto": cpf}
        errores = el.validar_fotos(datos)
        if errores: raise ValueError("; ".join(errores))
        guardar_tramo()
        el.guardar_fotos(d, sid, datos)
        lineas.append(f"{sid}: {len(fotos)} foto(s) en estudio/{sid}.json")
    else:
        try:
            tramo = el.tramo_del_segmento(d, sid, p=p, canciones=canciones, musica_estudio=me)
        except ValueError as x:
            guardar_tramo()
            return [f"{sid}: sin propuesta ({x})"] + [f"  - {a}" for a in avisos]
        cancion = mu.buscar(canciones, me["segmentos"][sid]["cancion"])
        trozos, av = proponer_clips(seg, tramo, cancion, mat, frases, idx)
        avisos += av
        voces = el.voces_del_proyecto(frases=frases)
        errores = el.validar(trozos, tramo, voces)
        if errores: raise ValueError("; ".join(errores))
        r = el.componer(trozos, tramo, entradas, voces)
        guardar_tramo()
        el.guardar(d, sid, trozos, tramo=tramo, voces=voces)
        n_el = sum(1 for t in trozos if t["estado"] == "elegido")
        n_voz = sum(1 for t in trozos if t["estado"] == "elegido" and t["voz"])
        lineas.append(f"{sid}: {n_el} trozo(s) elegidos ({n_voz} con voz) y "
                      f"{len(trozos) - n_el} alternativa(s) de {len(mat)} vídeo(s) en estudio/{sid}.json; "
                      f"falta {el._s(r['falta_s'])}, sobra {el._s(r['sobra_s'])}")
        avisos += r["avisos"]
    return lineas + [f"  - {a}" for a in avisos]
