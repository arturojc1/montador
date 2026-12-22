#!/usr/bin/env python3
"""Muestrea desde fuera la CPU y la memoria de una app (y de todos sus procesos hijos) mientras corre el banco de fluidez.

Uso: muestrear.py --pid PID --salida FICHERO.json [--corrida ID] [--etiqueta TXT] [--limite TXT] [--intervalo 0.5]

Cada `intervalo` s lee /proc y suma, por clase de proceso, el tiempo de CPU usado desde la muestra anterior (en % de un
núcleo: 200 = dos núcleos enteros). Clases: `web` (WebKitWebProcess: la página), `gpu` (WebKitGPUProcess), `red`
(WebKitNetworkProcess) y `app` (todo lo demás del árbol: el proceso principal de la app y su motor). Para al recibir SIGTERM
o SIGINT, o cuando PID desaparece, y escribe el JSON de una vez. Solo stdlib y Linux; nunca toca ningún proceso.
"""
import argparse
import json
import os
import signal
import sys
import time

TICKS = os.sysconf("SC_CLK_TCK")
PAGINA = os.sysconf("SC_PAGE_SIZE")
CLASES = (("WebKitWebProces", "web"), ("WebKitGPUProces", "gpu"), ("WebKitNetworkPr", "red"))   # `comm` se corta a 15 letras


def parsear_stat(texto):
    """{pid, comm, estado, ppid, ticks (utime + stime), rss_pag} de una línea de /proc/<pid>/stat. El nombre va entre paréntesis y
    puede tener espacios y paréntesis: se corta por el último «)». None si no se entiende."""
    try:
        pid, resto = texto.split(" (", 1)
        comm, campos = resto.rsplit(") ", 1)
        c = campos.split()
        # tras el nombre: estado(0) ppid(1) … utime(11) stime(12) … rss(21)
        return {"pid": int(pid), "comm": comm, "estado": c[0], "ppid": int(c[1]), "ticks": int(c[11]) + int(c[12]), "rss_pag": int(c[21])}
    except (ValueError, IndexError):
        return None


def clase_de(comm):
    for prefijo, nombre in CLASES:
        if comm.startswith(prefijo):
            return nombre
    return "app"


def leer_procesos(proc="/proc"):
    """{pid: parsear_stat(...)} de todos los procesos que se pueden leer."""
    res = {}
    try:
        nombres = os.listdir(proc)
    except OSError:
        return res
    for n in nombres:
        if not n.isdigit():
            continue
        try:
            with open(os.path.join(proc, n, "stat"), encoding="utf-8", errors="replace") as f:
                p = parsear_stat(f.read())
        except OSError:
            continue
        if p:
            res[p["pid"]] = p
    return res


def arbol(raiz, procesos):
    """Los procesos de `raiz` y todos sus descendientes vivos (vacío si `raiz` ya terminó)."""
    hijos = {}
    for p in procesos.values():
        hijos.setdefault(p["ppid"], []).append(p["pid"])
    vistos, pila = set(), [raiz]
    while pila:
        x = pila.pop()
        if x in vistos or x not in procesos or procesos[x].get("estado") == "Z":   # un zombi ya no es nada
            continue
        vistos.add(x)
        pila.extend(hijos.get(x, ()))
    return {x: procesos[x] for x in vistos}


def muestra(anterior, actual, dt):
    """Una muestra a partir de dos instantáneas {pid: proceso} separadas `dt` s: CPU (% de un núcleo) por clase, contando solo
    los procesos que estaban en las dos, y memoria residente (MB) ahora."""
    cpu = {"web": 0.0, "gpu": 0.0, "red": 0.0, "app": 0.0}
    rss = {"web": 0.0, "total": 0.0}
    for pid, p in actual.items():
        mb = p["rss_pag"] * PAGINA / 1048576
        rss["total"] += mb
        k = clase_de(p["comm"])
        if k == "web":
            rss["web"] += mb
        a = anterior.get(pid)
        if a and dt > 0:
            cpu[k] += max(0, p["ticks"] - a["ticks"]) / TICKS / dt * 100
    return {"cpu_web": round(cpu["web"], 1), "cpu_gpu": round(cpu["gpu"], 1), "cpu_red": round(cpu["red"], 1),
            "cpu_app": round(cpu["app"], 1), "rss_web_mb": round(rss["web"], 1), "rss_total_mb": round(rss["total"], 1)}


def correr(pid, intervalo=0.5, parar=lambda: False):
    """Muestrea hasta que `parar()` o hasta que `pid` desaparezca. -> lista de muestras ({t: epoch s, …})."""
    muestras = []
    previa, t_prev = arbol(pid, leer_procesos()), time.monotonic()
    while not parar():
        time.sleep(intervalo)
        ahora = arbol(pid, leer_procesos())
        t = time.monotonic()
        if not ahora:
            break
        m = muestra(previa, ahora, t - t_prev)
        m["t"] = round(time.time(), 3)
        muestras.append(m)
        previa, t_prev = ahora, t
    return muestras


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--salida", required=True)
    ap.add_argument("--corrida", default="")
    ap.add_argument("--etiqueta", default="")
    ap.add_argument("--limite", default="")
    ap.add_argument("--intervalo", type=float, default=0.5)
    a = ap.parse_args(argv)
    fin = []
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: fin.append(1))
    inicio = time.time()
    muestras = correr(a.pid, a.intervalo, lambda: bool(fin))
    datos = {"version": 1, "corrida": a.corrida, "etiqueta": a.etiqueta, "limite": a.limite or "sin límite", "pid_app": a.pid,
             "intervalo_s": a.intervalo, "inicio": round(inicio, 3), "nucleos": os.cpu_count(), "muestras": muestras}
    os.makedirs(os.path.dirname(os.path.abspath(a.salida)), exist_ok=True)
    tmp = a.salida + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, a.salida)
    return 0


if __name__ == "__main__":
    sys.exit(main())
