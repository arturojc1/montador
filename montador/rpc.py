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


def _utf8(flujo, **k):
    """El protocolo es UTF-8 sea cual sea la configuración regional; los bytes ilegibles no paran el bucle."""
    if hasattr(flujo, "reconfigure"):
        flujo.reconfigure(encoding="utf-8", **k)
    return flujo


def servir(d, entrada=None, salida=None, hilos=4):
    """Atiende hasta EOF en `entrada`. Por defecto stdin/stdout del proceso (leídos al llamar, no al importar)."""
    if entrada is None:
        entrada = _utf8(sys.stdin, errors="replace")
    if salida is None:
        salida = _utf8(sys.stdout)
    api = Api(d)
    cerrojo = threading.Lock()

    def escribir_linea(linea):
        with cerrojo:
            salida.write(linea)
            salida.flush()

    def escribir(obj):
        escribir_linea(json.dumps(obj, ensure_ascii=False) + "\n")

    def atender(peticion):
        """Toda petición aceptada recibe respuesta, también si la de la API no se puede serializar."""
        try:
            estado, cuerpo = api.llamar(peticion["op"], peticion.get("args") or {})
        except Exception as e:  # un fallo de una petición no debe tumbar el motor
            traceback.print_exc(file=sys.stderr)
            estado, cuerpo = 500, {"errores": [f"error interno: {e}"]}
        try:
            linea = json.dumps({"id": peticion["id"], "estado": estado, "cuerpo": cuerpo}, ensure_ascii=False)
        except (TypeError, ValueError):
            traceback.print_exc(file=sys.stderr)
            linea = json.dumps({"id": peticion["id"], "estado": 500,
                                "cuerpo": {"errores": ["respuesta no serializable"]}}, ensure_ascii=False)
        escribir_linea(linea + "\n")

    escribir({"listo": True, "version": VERSION})
    with ThreadPoolExecutor(hilos) as pool:
        for linea in entrada:
            if not linea.strip():
                continue
            p = None
            try:
                p = json.loads(linea)
                if not (isinstance(p, dict) and isinstance(p.get("op"), str) and "id" in p
                        and isinstance(p.get("args", {}), dict)):
                    raise ValueError("forma")
            except ValueError:
                # Si al menos trae un id entero, se devuelve para que quien espera esa respuesta no se quede colgado.
                pid = p.get("id") if isinstance(p, dict) else None
                pid = pid if isinstance(pid, int) and not isinstance(pid, bool) else None
                escribir({"id": pid, "estado": 400, "cuerpo": {"errores": ["petición no válida"]}})
                continue
            pool.submit(atender, p)
    return 0
