"""CLI del montador: `montador <subcomando> ...`."""
import argparse
import os
import sys

from . import catalogo, musica, propuesta, proyecto, voces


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


def cmd_musica_analizar(args):
    d = _dir_proyecto(args)
    canciones, errores, avisos = musica.analizar_proyecto(d, rehacer=args.rehacer,
                                                           progreso=lambda t: print(t, flush=True))
    for a in avisos:
        print(f"AVISO: {a}")
    print(f"Música en {os.path.join(d, 'musica.json')} ({len(canciones)} canción(es); copias ligeras en audio/)")
    for c in canciones:
        est = "—" if c["estribillo_s"] is None else f"{c['estribillo_s']:.2f} s"
        forz = " (forzado)" if c.get("bpm_forzado") else ""
        if c.get("ausente"):
            forz += "  [AUSENTE: no está su carpeta]"
        print(f"  {c['cancion'][:40]:40} {c['duracion_s']:7.1f} s {c['bpm']:6.1f} bpm{forz}  "
              f"compás {c['compas_s']:.2f} s  confianza {c['confianza']:.2f}  estribillo {est}")
    dudosas = [c for c in canciones if c["revisar"]]
    if dudosas:
        print("AVISO: rejilla dudosa; hay que comprobarla de oído (montador musica metronomo \"<canción>\") "
              "y corregirla con montador musica ajustar:")
        for c in dudosas:
            alt = f" o {c['bpm_alternativo']}" if c.get("bpm_alternativo") else ""
            print(f"  - {c['cancion']}: {c['bpm']}{alt} bpm, confianza {c['confianza']}")
    sin_est = [c["cancion"] for c in canciones if c["estribillo_s"] is None]
    if sin_est:
        print("Sin estribillo claro (se puede marcar con --estribillo): " + ", ".join(sin_est))
    if errores:
        print(f"No se pudo analizar {len(errores)} canción(es):")
        for ruta, motivo in errores:
            print(f"  - {ruta}: {motivo}")


def cmd_musica_ajustar(args):
    d = _dir_proyecto(args)
    if (args.bpm is None and args.fase is None and args.estribillo is None and not args.sin_estribillo
            and args.tiempos is None):
        print("(sin opciones: la rejilla se da por comprobada de oído y se quita la marca «revisar»)")
    e = musica.ajustar_en_proyecto(d, args.cancion, bpm=args.bpm, fase=args.fase, estribillo=args.estribillo,
                                   sin_estribillo=args.sin_estribillo, tiempos=args.tiempos)
    est = "ninguno" if e["estribillo_s"] is None else f"{e['estribillo_s']} s"
    print(f"{e['cancion']}: {e['bpm']} bpm, compás de {e['tiempos_compas']} pulsos ({e['compas_s']} s) "
          f"desde {e['fase_s']} s, estribillo {est}; revisar = {'sí' if e['revisar'] else 'no'}")
    if e["revisar"]:
        print("La rejilla sigue pendiente de comprobar de oído (corrígela con --bpm/--fase, "
              "o confírmala con «montador musica ajustar» sin opciones).")


def cmd_musica_metronomo(args):
    d = _dir_proyecto(args)
    e = musica.buscar(musica.cargar(d), args.cancion)
    t = musica.tramo(e, args.desde, args.hasta)
    salida = os.path.join(d, "previas", "metronomo", f"{e['cancion'].replace('/', '_')}.mp3")
    musica.metronomo(e, t["inicio_s"], t["fin_s"], salida)
    print(f"Metrónomo de {t['inicio_s']} a {t['fin_s']} s en {salida}")


def cmd_proponer(args):
    d = _dir_proyecto(args)
    for linea in propuesta.proponer(d, rehacer=args.rehacer or ()):
        print(linea)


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

    p = sub.add_parser("musica", help="pulsos, compás, energía y estribillo de las canciones (musica.json)")
    sm = p.add_subparsers(dest="accion", required=True, metavar="accion")
    q = sm.add_parser("analizar", help="analiza las canciones de carpetas_musica: musica.json y audio/")
    q.add_argument("--proyecto", help="carpeta del proyecto (montaje/); por defecto, la actual")
    q.add_argument("--rehacer", action="store_true", help="reanaliza también las ya analizadas (conserva los ajustes)")
    q.set_defaults(func=cmd_musica_analizar)
    q = sm.add_parser("ajustar", help="corrige a mano la rejilla o el estribillo de una canción")
    q.add_argument("cancion", help="nombre de la canción (sin extensión) o del archivo")
    q.add_argument("--proyecto", help="carpeta del proyecto (montaje/); por defecto, la actual")
    q.add_argument("--bpm", type=float, help="tempo exacto: rejilla fija en toda la canción")
    q.add_argument("--fase", type=float, metavar="S", help="instante (s) de un inicio de compás")
    q.add_argument("--tiempos", type=int, metavar="N", help="pulsos por compás (por defecto 4; 3 para un 3/4)")
    g = q.add_mutually_exclusive_group()
    g.add_argument("--estribillo", type=float, metavar="S", help="inicio del estribillo (s); se lleva al compás")
    g.add_argument("--sin-estribillo", action="store_true", help="la canción no tiene estribillo claro")
    q.set_defaults(func=cmd_musica_ajustar)
    q = sm.add_parser("metronomo", help="mp3 del tramo con un clic en cada pulso (en previas/metronomo/)")
    q.add_argument("cancion", help="nombre de la canción (sin extensión) o del archivo")
    q.add_argument("--proyecto", help="carpeta del proyecto (montaje/); por defecto, la actual")
    q.add_argument("--desde", type=float, default=0.0, metavar="S", help="inicio (s); se lleva al compás")
    q.add_argument("--hasta", type=float, metavar="S", help="fin (s); por defecto, el final de la canción")
    q.set_defaults(func=cmd_musica_metronomo)
    p = sub.add_parser("proponer", help="propuesta automática de cada segmento en estudio/ (no pisa lo que ya hay)")
    p.add_argument("--proyecto", help="carpeta del proyecto (montaje/); por defecto, la actual")
    p.add_argument("--rehacer", action="append", metavar="SEG",
                   help="rehace la propuesta del segmento SEG aunque ya exista (se puede repetir)")
    p.set_defaults(func=cmd_proponer)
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
