"""CLI del montador: `montador <subcomando> ...`."""
import argparse
import sys

from . import proyecto


def cmd_nuevo(args):
    d = proyecto.nuevo(args.titulo, args.carpetas, destino=args.destino, carpetas_musica=args.musica)
    print(f"Proyecto creado en {d}")


def construir_parser():
    ap = argparse.ArgumentParser(prog="montador", description="Montajes de vídeo a partir de carpetas de material.")
    sub = ap.add_subparsers(dest="comando", required=True, metavar="comando")

    p = sub.add_parser("nuevo", help="crea un proyecto en <carpeta>/montaje/ sin tocar los originales")
    p.add_argument("titulo", help="título del montaje (nombre de las salidas «<título> vN»)")
    p.add_argument("carpetas", nargs="+", help="carpetas con el material (vídeos, fotos, audio)")
    p.add_argument("--destino", help="carpeta donde crear montaje/ (por defecto, la primera carpeta)")
    p.add_argument("--musica", nargs="+", default=[], metavar="M", help="carpetas con la música disponible")
    p.set_defaults(func=cmd_nuevo)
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
