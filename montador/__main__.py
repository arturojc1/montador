"""CLI del montador: `montador <subcomando> ...`."""
import argparse
import os
import sys

from . import catalogo, proyecto, voces


def cmd_nuevo(args):
    d = proyecto.nuevo(args.titulo, args.carpetas, destino=args.destino, carpetas_musica=args.musica)
    print(f"Proyecto creado en {d}")


def _dir_proyecto(args):
    """--proyecto, o el directorio actual, o su montaje/."""
    for d in ([args.proyecto] if args.proyecto else [os.getcwd(), os.path.join(os.getcwd(), "montaje")]):
        d = os.path.abspath(os.path.expanduser(d))
        if os.path.exists(os.path.join(d, "proyecto.json")):
            return d
    raise FileNotFoundError("no hay proyecto.json aquí: usa --proyecto <carpeta montaje/>")


def cmd_catalogar(args):
    d = _dir_proyecto(args)
    entradas, ignorados, avisos = catalogo.catalogar(d, sin_proxies=args.sin_proxies)
    print(f"Catálogo en {os.path.join(d, 'catalogo.json')}")
    for linea in catalogo.resumen(entradas):
        print(linea)
    if ignorados:
        print(f"{len(ignorados)} fichero(s) ignorados (no son medios).")
    if avisos:
        print("Desajustes y avisos:")
        for a in avisos:
            print(f"  - {a}")
    if args.sin_voces:
        return
    utiles = [e for e in entradas if voces.transcribible(e)]
    print(f"Voces: {len(utiles)} fichero(s) con audio (las transcripciones van a .cache/transcripciones/).")
    errores = []
    trans = voces.transcribir(d, entradas, progreso=lambda t: print(t, flush=True), errores=errores)
    if errores:
        catalogo.guardar(d, entradas, ignorados, avisos)  # con el aviso en `problemas` de cada fichero
        print(f"No se pudo transcribir {len(errores)} fichero(s) (anotado en sus problemas del catálogo):")
        for archivo, motivo in errores:
            print(f"  - {archivo}: {motivo}")
    lista = voces.frases(trans, entradas, d=d)
    buenas = sum(1 for f in lista if f["puntuacion"] >= voces.UMBRAL_SUGERIDO)
    print(f"Frases en {os.path.join(d, 'frases.json')}: {len(lista)} candidatas, "
          f"{buenas} con puntuación ≥ {voces.UMBRAL_SUGERIDO}")


def construir_parser():
    ap = argparse.ArgumentParser(prog="montador", description="Montajes de vídeo a partir de carpetas de material.")
    sub = ap.add_subparsers(dest="comando", required=True, metavar="comando")

    p = sub.add_parser("nuevo", help="crea un proyecto en <carpeta>/montaje/ sin tocar los originales")
    p.add_argument("titulo", help="título del montaje (nombre de las salidas «<título> vN»)")
    p.add_argument("carpetas", nargs="+", help="carpetas con el material (vídeos, fotos, audio)")
    p.add_argument("--destino", help="carpeta donde crear montaje/ (por defecto, la primera carpeta)")
    p.add_argument("--musica", nargs="+", default=[], metavar="M", help="carpetas con la música disponible")
    p.set_defaults(func=cmd_nuevo)

    p = sub.add_parser("catalogar", help="escanea el material: catalogo.json, proxies, hojas de contacto y frases (voces)")
    p.add_argument("--proyecto", help="carpeta del proyecto (montaje/); por defecto, la actual")
    p.add_argument("--sin-proxies", action="store_true", help="no genera proxies (las hojas sí)")
    p.add_argument("--sin-voces", action="store_true", help="no transcribe las voces ni propone frases")
    p.set_defaults(func=cmd_catalogar)
    return ap


def main(argv=None):
    args = construir_parser().parse_args(argv)
    try:
        args.func(args)
    except (FileExistsError, FileNotFoundError, NotADirectoryError, ValueError, RuntimeError) as e:
        print(f"montador: error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
