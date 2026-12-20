#!/usr/bin/env python3
"""`claude -p` falso para las pruebas de claude.rs: imita el stream-json de `claude -p --output-format stream-json
--verbose --include-partial-messages` (líneas `system`, `stream_event`, `assistant`, `user` y `result`).

Cada prueba lo enlaza (symlink) como `<carpeta>/claude` y deja sus opciones en `<carpeta>/opciones` (p. ej.
`--modo bucle`); también se pueden pasar delante de los argumentos de verdad. Además:
- anota en `<carpeta>/llamadas` una línea JSON por llamada: {"args", "stdin", "cwd", "lote", "pid"};
- las sesiones creadas con --session-id quedan en `<carpeta>/sesiones`; un --resume de una que no está acaba como el
  `claude` de verdad: «No conversation found with session ID: …» y un `result` con error.

Modos:
  texto         texto en trozos (text_delta) y el mensaje completo; result correcto.
  acciones      una llamada a Bash (`montador trozo duracion …`) con su resultado, crea la instantánea del lote
                (`.cache/deshacer/$MONTADOR_LOTE/lote.json`, como el CLI de verdad) y acaba con texto.
  pila          una llamada a `montador deshacer --json` (resultado ok) sin lote propio.
  error-sesion  cualquier --resume falla como sesión inexistente.
  bucle         llamadas a Bash sin fin (cada 0,05 s).
  lento         un trozo de texto y 30 s de espera antes de acabar.

Enlazado como `bin/montador`, hace de `montador deshacer --json --proyecto D [--forzar] [--lote L]`: deshace el lote
L o el más nuevo de `D/.cache/deshacer/` (lo borra) o, si existe `D/pisado` y no hay --forzar, sale con 2 y {"errores": [...]}.
"""
import argparse
import json
import os
import sys
import time
import uuid

carpeta = os.path.dirname(os.path.abspath(sys.argv[0]))

if os.path.basename(sys.argv[0]) == "montador":
    import shutil
    ap = argparse.ArgumentParser()
    ap.add_argument("orden", choices=["deshacer", "rehacer"])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--forzar", action="store_true")
    ap.add_argument("--proyecto", required=True)
    ap.add_argument("--lote")
    m = ap.parse_args()
    # el botón Deshacer no lleva el encierro de Claude: si llegara, el CLI de verdad rechazaría --forzar o el proyecto
    if os.environ.get("MONTADOR_SIN_FORZAR") or os.environ.get("MONTADOR_PROYECTO_FIJO"):
        print(json.dumps({"errores": ["el botón Deshacer lleva el entorno encerrado de Claude"]}))
        sys.exit(3)
    if m.orden == "rehacer":
        # rehace el último deshecho: lo anota en `D/rehechos` (las pruebas lo leen)
        if os.path.exists(os.path.join(m.proyecto, "pisado")) and not m.forzar:
            print(json.dumps({"errores": ["estudio/dia1.json: ha cambiado desde el deshacer; rehacer lo pisaría "
                                          "(usa forzar)"]}, ensure_ascii=False))
            sys.exit(2)
        hechos = os.path.join(m.proyecto, "deshechos")
        pila = open(hechos).read().split() if os.path.exists(hechos) else []
        if not pila:
            print(json.dumps({"errores": ["no hay nada que rehacer"]}))
            sys.exit(2)
        with open(hechos, "w") as f:
            f.write(" ".join(pila[:-1]))
        print(json.dumps({"lote": pila[-1], "ficheros": ["estudio/dia1.json"], "pisados": []}))
        sys.exit(0)
    base = os.path.join(m.proyecto, ".cache", "deshacer")
    lotes = sorted(os.listdir(base), key=lambda n: os.path.getmtime(os.path.join(base, n))) \
        if os.path.isdir(base) else []
    if not lotes:
        print(json.dumps({"errores": ["no hay nada que deshacer"]}))
        sys.exit(2)
    if os.path.exists(os.path.join(m.proyecto, "pisado")) and not m.forzar:
        print(json.dumps({"errores": ["estudio/dia1.json: ha cambiado desde la edición; deshacer lo pisaría "
                                      "(usa forzar)"]}, ensure_ascii=False))
        sys.exit(2)
    lote = m.lote or lotes[-1]
    if lote not in lotes:
        print(json.dumps({"errores": [f"no existe el lote {lote}"]}))
        sys.exit(2)
    shutil.rmtree(os.path.join(base, lote))
    with open(os.path.join(m.proyecto, "deshechos"), "a") as f:
        f.write(lote + " ")
    print(json.dumps({"lote": lote, "ficheros": ["estudio/dia1.json"],
                      "pisados": ["estudio/dia1.json"] if m.forzar else []}))
    sys.exit(0)
# Lanzado directamente (python3 claude_falso.py …, para grabar líneas), anota en el directorio actual.
if os.path.basename(sys.argv[0]) != "claude":
    carpeta = os.getcwd()
extra = []
opciones = os.path.join(carpeta, "opciones")
if os.path.basename(sys.argv[0]) == "claude" and os.path.exists(opciones):
    extra = open(opciones).read().split()

ap = argparse.ArgumentParser()
ap.add_argument("--modo", default="texto", choices=["texto", "acciones", "lote-vacio", "pila", "error-sesion", "bucle", "lento"])
ap.add_argument("-p", action="store_true")
ap.add_argument("--session-id")
ap.add_argument("--resume")
a, resto = ap.parse_known_args(extra + sys.argv[1:])

entrada = sys.stdin.read()
sid = a.session_id or a.resume or str(uuid.uuid4())
with open(os.path.join(carpeta, "llamadas"), "a") as f:
    f.write(json.dumps({"args": sys.argv[1:], "stdin": entrada, "cwd": os.getcwd(),
                        "lote": os.environ.get("MONTADOR_LOTE"),
                        "env_api": {k: os.environ.get(k) for k in os.environ.get("PRUEBA_CLAVES", "").split(",") if k}, "env_puesto": {k: os.environ.get(k) for k in ("CLAUDE_CODE_DISABLE_AUTO_MEMORY", "CLAUDE_CODE_DISABLE_CLAUDE_MDS")}, "pid": os.getpid()}) + "\n")


def sale(d):
    d.setdefault("session_id", sid)
    d.setdefault("uuid", str(uuid.uuid4()))
    print(json.dumps(d, ensure_ascii=False), flush=True)


def resultado(ok=True, texto="", errores=None, turnos=1):
    d = {"type": "result", "subtype": "success" if ok else "error_during_execution", "duration_ms": 1200,
         "duration_api_ms": 1000, "is_error": not ok, "num_turns": turnos, "stop_reason": "end_turn" if ok else None,
         "total_cost_usd": 0.0123 if ok else 0, "usage": {"input_tokens": 10, "output_tokens": 20},
         "modelUsage": {}, "permission_denials": []}
    if ok:
        d["result"] = texto
    else:
        d["errors"] = errores or []
    sale(d)


sesiones_f = os.path.join(carpeta, "sesiones")
sesiones = open(sesiones_f).read().split() if os.path.exists(sesiones_f) else []
if a.resume and (a.modo == "error-sesion" or a.resume not in sesiones):
    msg = f"No conversation found with session ID: {a.resume}"
    print(msg, file=sys.stderr, flush=True)
    resultado(ok=False, errores=[msg], turnos=0)
    sys.exit(1)
if a.session_id:
    with open(sesiones_f, "a") as f:
        f.write(a.session_id + "\n")

sale({"type": "system", "subtype": "init", "cwd": os.getcwd(), "tools": ["Bash"], "mcp_servers": [],
      "model": "claude-sonnet-4-6", "permissionMode": "dontAsk", "slash_commands": [], "apiKeySource": "none"})
n_msg = [0]


def mensaje(bloques):
    n_msg[0] += 1
    return {"type": "assistant", "message": {"id": f"msg_{n_msg[0]:03d}", "type": "message", "role": "assistant",
                                              "model": "claude-sonnet-4-6", "content": bloques,
                                              "stop_reason": None, "usage": {}},
            "parent_tool_use_id": None}


def texto(t, trozos):
    sale({"type": "stream_event", "event": {"type": "content_block_start", "index": 0,
                                            "content_block": {"type": "text", "text": ""}}})
    for tr in trozos:
        sale({"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
                                                "delta": {"type": "text_delta", "text": tr}}})
    sale({"type": "stream_event", "event": {"type": "content_block_stop", "index": 0}})
    sale(mensaje([{"type": "text", "text": t}]))


n_herr = [0]


def bash(orden, salida, error=False):
    n_herr[0] += 1
    tid = f"toolu_{n_herr[0]:04d}"
    sale({"type": "stream_event", "event": {"type": "content_block_start", "index": 0,
                                            "content_block": {"type": "tool_use", "id": tid, "name": "Bash",
                                                              "input": {}}}})
    sale(mensaje([{"type": "tool_use", "id": tid, "name": "Bash",
                   "input": {"command": orden, "description": "Ajusta el trozo"}}]))
    sale({"type": "user", "message": {"role": "user", "content": [
        {"tool_use_id": tid, "type": "tool_result", "content": salida, "is_error": error}]},
        "parent_tool_use_id": None, "tool_use_result": {"stdout": salida, "stderr": "", "interrupted": False}})


if a.modo in ("texto", "error-sesion"):
    texto("Hola: no hay nada seleccionado.", ["Hola: ", "no hay nada ", "seleccionado."])
    resultado(texto="Hola: no hay nada seleccionado.")
elif a.modo in ("acciones", "lote-vacio"):
    orden = "montador trozo duracion dia1/GX011147.MP4@11.9 2 --json"
    lote = os.environ.get("MONTADOR_LOTE")
    if lote:
        d = os.path.join(os.getcwd(), ".cache", "deshacer", lote)
        os.makedirs(d, exist_ok=True)
        # `acciones`: un fichero cambiado; `lote-vacio`: editado y devuelto a como estaba (hash igual)
        despues = "h1" if a.modo == "lote-vacio" else "h2"
        with open(os.path.join(d, "lote.json"), "w") as f:
            json.dump({"creado_ns": time.time_ns(), "ficheros": {"estudio/dia1.json": {"antes": "h1", "despues": despues}}}, f)
    bash(orden, json.dumps({"ref": "dia1/GX011147.MP4@11.9", "duracion_s": 2.0, "relleno": "x" * 400}))
    texto("Listo: el trozo dura ahora 2 s.", ["Listo: ", "el trozo dura ahora 2 s."])
    resultado(texto="Listo: el trozo dura ahora 2 s.", turnos=2)
elif a.modo == "pila":
    # Claude ejecuta `montador deshacer`: no crea lote propio, pero cambia ficheros de otro
    bash("montador deshacer --json", json.dumps({"lote": "otro", "ficheros": ["estudio/dia1.json"], "pisados": []}))
    texto("Deshecho.", ["Deshecho."])
    resultado(texto="Deshecho.", turnos=2)
elif a.modo == "bucle":
    i = 0
    while True:
        i += 1
        bash(f"montador linea --json  # {i}", '{"segmentos": []}')
        time.sleep(0.05)
elif a.modo == "lento":
    texto("Pensando…", ["Pensando…"])
    time.sleep(30)
    resultado(texto="Pensando…")
