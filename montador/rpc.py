"""Motor por JSON en líneas para la app de escritorio: `montador rpc`.

Una línea JSON UTF-8 por mensaje. Petición `{"id": int, "op": str, "args": obj}`; respuesta
`{"id", "estado", "cuerpo"}` (lo que devuelve `Api.llamar`). Al arrancar escribe `{"listo": true, "version": 1}`.
Las peticiones se atienden en un pool de hilos y cada respuesta sale en cuanto está, aunque sea fuera de orden.
stdout es solo protocolo; los avisos van a stderr."""
import json
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor

from .api import Api

VERSION = 1


def servir(d, entrada=sys.stdin, salida=sys.stdout, hilos=4):
    api = Api(d)
    cerrojo = threading.Lock()

    def escribir(obj):
        linea = json.dumps(obj, ensure_ascii=False) + "\n"
        with cerrojo:
            salida.write(linea)
            salida.flush()

    def atender(peticion):
        try:
            estado, cuerpo = api.llamar(peticion["op"], peticion.get("args") or {})
        except Exception as e:  # un fallo de una petición no debe tumbar el motor
            traceback.print_exc(file=sys.stderr)
            estado, cuerpo = 500, {"errores": [f"error interno: {e}"]}
        escribir({"id": peticion["id"], "estado": estado, "cuerpo": cuerpo})

    escribir({"listo": True, "version": VERSION})
    with ThreadPoolExecutor(hilos) as pool:
        for linea in entrada:
            if not linea.strip():
                continue
            try:
                p = json.loads(linea)
                if not (isinstance(p, dict) and isinstance(p.get("op"), str) and "id" in p
                        and isinstance(p.get("args", {}), dict)):
                    raise ValueError("forma")
            except ValueError:
                escribir({"id": None, "estado": 400, "cuerpo": {"errores": ["petición no válida"]}})
                continue
            pool.submit(atender, p)
    return 0
