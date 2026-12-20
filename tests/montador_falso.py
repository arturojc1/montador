#!/usr/bin/env python3
"""`montador` falso para las pruebas de tareas.rs: acepta los mismos argumentos que el de verdad
(`montar --baja --progreso`, `final --confirmado --progreso`, `proxies --ligeros --progreso`) y escribe una línea
JSON por evento en stdout, la última siempre `{"resultado": …}` o `{"error": …}`.

Cada prueba lo enlaza (symlink) como `<carpeta>/bin/montador` y deja el modo en `<carpeta>/bin/opciones`.
Además anota en `<carpeta>/bin/llamadas` una línea JSON por llamada: {"args", "cwd", "pid", "env"}.

Modos:
  ok       dos segmentos con avance, unir y resultado (por defecto).
  lento    un evento y 60 s de espera; con SIGTERM escribe {"error":"cancelado"} y sale con 1.
  nieto    como `lento`, pero antes lanza un `sleep 300` (nieto) y deja su pid en `nieto.pid` del cwd.
  terco    como `lento`, pero ignora SIGTERM (hay que llegar al KILL).
  sinmemoria  como `error`, pero con la marca `sin_memoria` (su ffmpeg murió por SIGKILL).
  error    un evento y {"error": …, "incompleta": …} con salida 1.
  sucio    una línea que no es UTF-8, una con `error` y otra clave (es progreso) y luego como `ok`.
  mudo     sale con 3 sin escribir ninguna línea final (y algo por stderr).
"""
import json
import os
import signal
import subprocess
import sys
import time

carpeta = os.path.dirname(os.path.abspath(sys.argv[0]))
try:
    modo = open(os.path.join(carpeta, "opciones")).read().split()[0]
except (OSError, IndexError):
    modo = "ok"

with open(os.path.join(carpeta, "llamadas"), "a") as f:
    f.write(json.dumps({"args": sys.argv[1:], "cwd": os.getcwd(), "pid": os.getpid(),
                        "env": {k: os.environ[k] for k in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_USE_BEDROCK")
                                if k in os.environ}}) + "\n")


def linea(o):
    print(json.dumps(o, ensure_ascii=False), flush=True)


orden = sys.argv[1] if len(sys.argv) > 1 else ""
if "--progreso" not in sys.argv:
    print("falta --progreso", file=sys.stderr)
    sys.exit(2)

if modo in ("lento", "nieto", "terco"):
    def cancelar(*_):
        linea({"error": "cancelado"})
        os._exit(1)

    signal.signal(signal.SIGTERM, signal.SIG_IGN if modo == "terco" else cancelar)
    if modo == "nieto":
        # el nieto hereda stdout: sigue vivo (y con la tubería abierta) si no se mata el grupo entero
        n = subprocess.Popen(["sleep", "300"])
        with open("nieto.pid", "w") as f:
            f.write(str(n.pid))
    linea({"paso": "segmento", "i": 1, "n": 2, "id": "dia1"})
    time.sleep(60)
    sys.exit(0)

if modo == "sucio":
    sys.stdout.buffer.write(b"\xff\xfe no es utf-8\n")
    sys.stdout.buffer.flush()
    linea({"error": "esto es progreso", "paso": "raro"})
    linea({"resultado": 1, "paso": "raro"})

if modo == "mudo":
    print("algo se ha roto", file=sys.stderr)
    sys.exit(3)

if modo == "sinmemoria":
    # el formato real de `--progreso` cuando muere su ffmpeg por SIGKILL (render.SinMemoria)
    linea({"paso": "segmento", "i": 1, "n": 1, "id": "dia1"})
    print("Killed", file=sys.stderr)
    linea({"error": "segmento dia1: ffmpeg falló (lo mató el sistema, probablemente por falta de memoria)",
           "sin_memoria": True})
    sys.exit(1)

if modo == "error":
    linea({"paso": "segmento", "i": 1, "n": 1, "id": "dia1"})
    linea({"error": "el pico de la final pasa de -1 dBTP", "incompleta": "queda el 1080p sin la de móvil"})
    sys.exit(1)

if orden == "proxies":
    linea({"paso": "proxy", "i": 1, "n": 1, "id": "a"})
    linea({"hecho_s": 2.0, "total_s": 4.0})
    linea({"resultado": {"generados": 1}})
    sys.exit(0)

linea({"paso": "segmento", "i": 1, "n": 2, "id": "dia1"})
linea({"hecho_s": 1.0, "total_s": 2.0})
linea({"paso": "segmento", "i": 2, "n": 2, "id": "dia2"})
linea({"paso": "unir"})
linea({"resultado": {"archivo": "previas/Titulo v1 (baja).mp4"}})
