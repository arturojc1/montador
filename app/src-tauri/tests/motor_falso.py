"""Motor falso para las pruebas de motor.rs: imita el protocolo de `montador rpc` (una línea JSON por mensaje).

Uso: motor_falso.py [--morir-tras N] [--no-listo] [--contador F] [--fallar-desde K] rpc --proyecto D

Ops:
  eco {…}                 -> (200, {"op": "eco", "args": …, "proyecto": D})
  dormir {"s": x, …}      -> igual que eco, pero tras x segundos (en un hilo: las respuestas salen fuera de orden)
--morir-tras N   atiende N peticiones y, al recibir la siguiente, sale con 1 sin contestar.
--no-listo       nunca escribe {"listo": true}: se queda esperando.
--contador F     suma 1 en el fichero F en cada arranque; con --fallar-desde K, el arranque número K y los
                 siguientes escriben un error en stderr y salen con 1 antes de estar listos.
"""
import argparse
import json
import os
import sys
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument("--morir-tras", type=int)
ap.add_argument("--no-listo", action="store_true")
ap.add_argument("--contador")
ap.add_argument("--fallar-desde", type=int)
ap.add_argument("orden")
ap.add_argument("--proyecto", required=True)
a = ap.parse_args()

if a.contador:
    n = int(open(a.contador).read() or 0) + 1 if os.path.exists(a.contador) else 1
    with open(a.contador, "w") as f:
        f.write(str(n))
    if a.fallar_desde and n >= a.fallar_desde:
        print("Traceback (most recent call last):", file=sys.stderr)
        print("ModuleNotFoundError: No module named 'numpy'", file=sys.stderr)
        sys.exit(1)

if a.no_listo:
    print("cargando…", file=sys.stderr, flush=True)
    time.sleep(60)
    sys.exit(0)

cerrojo = threading.Lock()


def escribir(obj):
    with cerrojo:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def atender(p):
    args = p.get("args") or {}
    if p["op"] == "dormir":
        time.sleep(float(args.get("s", 0)))
    escribir({"id": p["id"], "estado": 200, "cuerpo": {"op": p["op"], "args": args, "proyecto": a.proyecto}})


escribir({"listo": True, "version": 1})
atendidas = 0
hilos = []
for linea in sys.stdin:
    p = json.loads(linea)
    if a.morir_tras is not None and atendidas >= a.morir_tras:
        print(f"motor falso: me muero tras {atendidas}", file=sys.stderr, flush=True)
        os._exit(1)
    atendidas += 1
    h = threading.Thread(target=atender, args=(p,))
    h.start()
    hilos.append(h)
for h in hilos:
    h.join()
sys.exit(0)
