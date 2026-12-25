"""CLI del montador: `montador <subcomando> ...`."""
import argparse
import json
import os
import signal
import subprocess
import sys
import time

from . import (audio, banco, biblioteca, catalogo, color, edicion, elecciones, encadenado, encuadre, estudio, marcadores, mezcla, montaje, musica, narracion, optica, propuesta, proxies, proyecto, recuadro, render, revelado, rpc,
               voces, titulos, velocidad)


def cmd_nuevo(args):
    d = proyecto.nuevo(args.titulo, args.carpetas, destino=args.destino, carpetas_musica=args.musica)
    print(f"Proyecto creado en {d}")


ENCERRADO = "este Claude solo puede trabajar en el proyecto abierto"


def _canonica(ruta):
    return os.path.realpath(os.path.expanduser(ruta))


def _dir_proyecto(args):
    """--proyecto, o el directorio actual, o su montaje/. Con `MONTADOR_PROYECTO_FIJO` (el Claude de la app) solo vale ese
    proyecto: no se mira el directorio actual y cualquier `--proyecto` de otra ruta canónica se rechaza (código 2)."""
    fijo = os.environ.get("MONTADOR_PROYECTO_FIJO")
    if fijo:
        fijo = _canonica(fijo)
        if args.proyecto and _canonica(args.proyecto) != fijo:
            raise edicion.ErrorEdicion(ENCERRADO)
        if not os.path.exists(os.path.join(fijo, "proyecto.json")):
            raise FileNotFoundError(f"no hay proyecto.json en {fijo}")
        return fijo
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
    lista = voces.frases(trans, entradas, d=d, fallidos=[a for a, _ in errores])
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


def _db(x):
    return f"{x:+.1f}".replace(".", ",") + " dBTP"


def _seg(x):
    return f"{x:.1f}".replace(".", ",") + " s"


def _lineas_segmentos(d, segmentos):
    for sid, s in segmentos.items():
        estado = "reutilizado" if s["reutilizado"] else "renderizado"
        print(f"  {sid}: {_seg(s['dur_s'])}, pico {_db(s['pico_db'])} ({estado}) -> "
              f"{os.path.relpath(s['ruta'], d)}" + (f", hoja {os.path.relpath(s['hoja'], d)}" if s["hoja"] else ""))
        for a in s["avisos"]:
            print(f"    AVISO: {a}")


def _evento(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def _cancelar(*_):
    raise KeyboardInterrupt


def _con_progreso(args, tarea):
    """Con --progreso: una línea JSON por evento en stdout y, al final, {"resultado": …} o {"error": …} (salida 1).
    SIGTERM cancela: se corta el ffmpeg en curso y se da el error «cancelado»."""
    anterior = signal.signal(signal.SIGTERM, _cancelar)
    mensaje_anterior = render.MENSAJE
    render.MENSAJE = lambda texto: _evento({"mensaje": texto})
    ultima_memoria = [float("-inf")]

    def emisor(ev):
        # la memoria del grupo va en los eventos de avance, como mucho cada 2 s
        if "hecho_s" in ev:
            ahora = time.monotonic()
            if ahora - ultima_memoria[0] >= 2:
                ultima_memoria[0] = ahora
                memoria = render.memoria_grupo()
                if memoria:
                    ev = dict(ev, memoria=memoria)
        _evento(ev)
    try:
        _evento({"resultado": tarea(emisor)})
        return 0
    except (KeyboardInterrupt, Exception) as e:
        msg = "cancelado" if isinstance(e, KeyboardInterrupt) else str(e)
        linea = {"error": msg}
        if getattr(e, "incompleta", None):
            linea["incompleta"] = e.incompleta
        if isinstance(e, render.SinMemoria) or (isinstance(e, subprocess.CalledProcessError) and e.returncode == -9):
            linea["sin_memoria"] = True
        _evento(linea)
        return 1
    finally:
        render.MENSAJE = mensaje_anterior
        signal.signal(signal.SIGTERM, anterior)


def cmd_montar(args):
    if not args.baja:
        raise ValueError("montar solo hace la versión en baja: usa «montador montar --baja» "
                         "(la final es «montador final --confirmado»)")
    if args.progreso:
        return _con_progreso(args, lambda ev: montaje.montar(_dir_proyecto(args), baja=True, progreso=ev))
    d = _dir_proyecto(args)
    print("Segmentos (540p):", flush=True)
    r = montaje.montar(d, baja=True)
    _lineas_segmentos(d, r["segmentos"])
    print(f"Montaje en baja v{r['version']} ({_seg(r['dur_s'])}): {r['salida']}")


def cmd_fotograma(args):
    print(montaje.fotograma(_dir_proyecto(args), args.segundo))


def _opciones_final(args):
    """(perfil, alcance, extras) de `final` a partir de las opciones; None donde no se pidió nada (los valores por
    defecto los resuelve montaje.final). ValueError en español si las opciones se contradicen."""
    if args.segmento is not None and (args.desde is not None or args.hasta is not None):
        raise ValueError("--segmento y --desde/--hasta son excluyentes: o un segmento o un tramo")
    if (args.desde is None) != (args.hasta is None):
        raise ValueError("un tramo necesita --desde y --hasta a la vez")
    if args.perfil is not None and args.perfil not in montaje.PERFILES:
        raise ValueError(f"perfil no válido: {args.perfil!r} (vale {montaje.TEXTO_PERFILES})")
    alcance = None
    if args.segmento is not None:
        alcance = {"tipo": "segmento", "id": args.segmento}
    elif args.desde is not None:
        alcance = {"tipo": "tramo", "desde": args.desde, "hasta": args.hasta}
    extras = None
    if args.extras is not None:
        extras = [e.strip() for e in args.extras.split(",") if e.strip()]
        malos = [e for e in extras if e not in montaje.EXTRAS]
        if malos:
            raise ValueError(f"extra no válido: {', '.join(malos)} (valen {', '.join(montaje.EXTRAS)})")
    if args.volumen is not None and args.volumen not in montaje.VOLUMENES:
        raise ValueError(f"volumen no válido: {args.volumen!r} (vale {', '.join(montaje.VOLUMENES)})")
    return args.perfil, alcance, extras


def cmd_final(args):
    if not args.confirmado:
        raise ValueError("la versión final solo se renderiza con --confirmado, "
                         "después de revisar la versión en baja (montador montar --baja)")

    def lanzar(progreso=None):
        perfil, alcance, extras = _opciones_final(args)
        return montaje.final(_dir_proyecto(args), confirmado=True, progreso=progreso, perfil=perfil,
                             alcance=alcance, extras=extras, volumen=args.volumen, bits=args.bits, formato=args.formato)
    if args.progreso:
        return _con_progreso(args, lanzar)
    d = _dir_proyecto(args)
    _opciones_final(args)
    print("Segmentos y unión; puede tardar…", flush=True)
    r = lanzar()
    _lineas_segmentos(d, r["segmentos"])
    print(f"Versión final v{r['version']} ({_seg(r['dur_s'])}), volumen {montaje.texto_volumen(r)}:")
    for ruta in r["rutas"].values():
        for una in ruta if isinstance(ruta, list) else [ruta]:
            print(f"  {una}")
    for a in r.get("avisos") or ():
        print(f"AVISO: {a}")
    if "mlt" in r["rutas"]:
        if r["mlt_validado"]:
            print("El .mlt se ha validado con melt.")
        else:
            print("AVISO: no está el melt de Shotcut (/snap/shotcut/current): el .mlt no se ha validado.")


def cmd_proxies(args):
    if not args.ligeros:
        raise ValueError("de momento solo hay «montador proxies --ligeros»")
    if args.progreso:
        return _con_progreso(args, lambda ev: proxies.ligeros(_dir_proyecto(args), progreso=ev))
    d = _dir_proyecto(args)
    r = proxies.ligeros(d)
    print(f"Proxies ligeros: {r['hechos']} hechos, {r['saltados']} al día.")
    for f in r["fallos"]:
        print(f"  FALLO: {f}")


def cmd_rpc(args):
    sys.exit(rpc.servir(_dir_proyecto(args)))


def cmd_estudio(args):
    d = _dir_proyecto(args)
    estudio.servir(d, args.puerto)


# --- edición (las órdenes que usa Claude dentro de la app: no renderizan nada) ---------------------------------

def _salida(args, datos, texto):
    """Con --json, un objeto JSON en stdout; sin él, el texto breve en español."""
    if args.json:
        print(json.dumps(datos, ensure_ascii=False))
    else:
        print(texto)


def _s(x):
    return "—" if x is None else f"{x:.2f} s"


def _texto_edicion(r):
    lineas = [f"Lote {r['lote']}: {len(r['cambios'])} trozo(s) cambiado(s)."]
    for c in r["cambios"]:
        lineas.append(f"  {c['ref_antes']}" + (f" -> {c['ref']}" if c["ref"] != c["ref_antes"] else ""))
        for campo, v in c["campos"].items():
            lineas.append(f"    {campo}: {v['antes']} -> {v['despues']}")
    lineas += [f"AVISO: {a}" for a in r["avisos"]]
    return "\n".join(lineas)


def _editar(args, funcion):
    r = funcion(_dir_proyecto(args))
    _salida(args, r, _texto_edicion(r))


def cmd_linea(args):
    if args.subtitulos:
        return _editar(args, lambda d: edicion.subtitulos(d, args.subtitulos == "on"))
    if niveles := {k: v for k in mezcla.PISTAS if (v := getattr(args, k)) is not None}:
        return _editar(args, lambda d: edicion.mezcla(d, niveles))
    if args.bandas:
        return _editar(args, lambda d: edicion.bandas(d, None if args.bandas == "ninguna" else float(args.bandas)))
    r = edicion.resumen_linea(_dir_proyecto(args))
    lineas = [f"{r['titulo']} ({_s(r['duracion_s'])})"]
    for s in r["segmentos"]:
        lineas.append(f"{s['id']} [{s['tipo']}] {s.get('titulo') or ''} desde {_s(s['inicio_s'])}, {_s(s['duracion_s'])}")
        lineas += [f"  ! {e}" for e in s.get("errores") or ()]
        lineas += [f"  {t['ref']}  {_s(t['salida_s'])}  ERROR: {t['error']}" if t.get("error") else f"  {t['ref']}"
                   for t in s.get("trozos", ())]
        for t in s.get("tomas", ()):
            lineas.append(f"  {t['ref']}  {_s(velocidad.largo(t))}"
                          + ("  con voz" if t["voz"] else "") + (f"  ancla {t['ancla']}" if t.get("ancla") else ""))
        for f in s.get("fotos", ()):
            lineas.append(f"  {f['ref']}  {_s(f['dur_s'])}")
    _salida(args, r, "\n".join(lineas))


def cmd_trozo_ver(args):
    if args.todos:
        if len(args.refs) != 1 or "/" in args.refs[0]:
            raise edicion.ErrorEdicion("con --todos se da un solo id de segmento (SID), no refs")
        r = edicion.trozos_del_segmento(_dir_proyecto(args), args.refs[0])
        lineas = [f"! {e}" for e in r["errores"]]
        lineas += [f"{t['ref']}  {_s(t['entrada_s'])}-{_s(t['salida_s'])}  {t['estado']}"
                   + (f"  ERROR: {t['error']}" if t["error"] else "") for t in r["trozos"]]
        _salida(args, r, "\n".join(lineas))
        return
    r = edicion.ver_trozos(_dir_proyecto(args), args.refs)
    lineas = []
    for t in r:
        lineas.append(f"{t['ref']}  {_s(t['entrada_s'])}-{_s(t['salida_s'])}  {t['estado']}"
                      + ("  con voz" if t.get("voz") else "") + (f"  ancla {t['ancla']}" if t.get("ancla") else ""))
        if t.get("descripcion"):
            lineas.append(f"  {t['descripcion']}")
    _salida(args, {"trozos": r}, "\n".join(lineas))


def cmd_trozo_ajustar(args):
    _editar(args, lambda d: edicion.ajustar(d, args.refs, entrada=args.entrada, salida=args.salida,
                                            duracion=args.duracion, anclar=args.anclar))


def _refs_y_valor(args, validos):
    *refs, v = args.refs_y_valor
    if not refs:
        raise edicion.ErrorEdicion("falta al menos una REF antes del valor")
    if v not in validos:
        raise edicion.ErrorEdicion(f"valor no válido «{v}»: use " + " o ".join(validos))
    return refs, v


def cmd_trozo_voz(args):
    refs, v = _refs_y_valor(args, ("on", "off"))
    _editar(args, lambda d: edicion.fijar_voz(d, refs, v == "on"))


def cmd_trozo_estado(args):
    refs, v = _refs_y_valor(args, ("elegido", "descartado", "propuesto"))
    _editar(args, lambda d: edicion.fijar_estado(d, refs, v))


def cmd_trozo_mover(args):
    _editar(args, lambda d: edicion.mover(d, args.refs, tras=args.tras, inicio=args.inicio,
                                          en_su_hora=args.en_su_hora, elegir=args.elegir))


def cmd_trozo_silencios(args):
    _editar(args, lambda d: edicion.quitar_silencios(d, args.ref, args.pausa))


def cmd_trozo_dividir(args):
    _editar(args, lambda d: edicion.dividir(d, args.ref, args.en))


def cmd_trozo_nuevo(args):
    _editar(args, lambda d: edicion.nuevo(d, args.sid, args.archivo, args.entrada, salida_s=args.salida,
                                          duracion_s=args.duracion, compases=args.compases, voz=args.voz,
                                          tras=args.tras, inicio=args.inicio))


def cmd_trozo_sustituir(args):
    # con --entrada, --por es un archivo del material; sin ella, la ref de un trozo existente
    por_archivo = args.por if args.entrada is not None else None
    por_ref = None if args.entrada is not None else args.por
    _editar(args, lambda d: edicion.sustituir(d, args.ref, por_ref=por_ref, por_archivo=por_archivo,
                                              entrada_s=args.entrada))


def cmd_trozo_ancla(args):
    _editar(args, lambda d: edicion.fijar_ancla(d, args.ref, args.ancla))


def cmd_trozo_comentario(args):
    _editar(args, lambda d: edicion.fijar_comentario(d, args.ref, args.texto))


def _opciones_marcador(q, que):
    q.add_argument("ref", metavar="REF")
    q.add_argument("--en", type=float, metavar="S", help=que)
    q.add_argument("--texto", metavar="T", help="la nota")
    q.add_argument("--color", choices=marcadores.COLORES, help=f"por defecto, {marcadores.DEFECTO}")
    q.add_argument("--quitar", action="store_true", help="quita el de --en, o todos los del clip o la foto si no se da")


def cmd_trozo_marcador(args):
    _editar(args, lambda d: edicion.marcador(d, args.ref, args.en, args.texto, args.color, args.quitar))


def cmd_foto_marcador(args):
    sid, archivo = _foto_de_ref(args.ref)
    _editar(args, lambda d: edicion.foto_marcador(d, sid, archivo, args.en, args.texto, args.color, args.quitar))


def cmd_trozo_volumen(args):
    _editar(args, lambda d: edicion.fijar_volumen(d, args.refs, args.db))


def cmd_trozo_duck(args):
    _editar(args, lambda d: edicion.fijar_duck(d, args.refs, args.db))


def cmd_trozo_fundidos(args):
    _editar(args, lambda d: edicion.fijar_fundidos(d, args.refs, entrada_s=args.entrada, salida_s=args.salida))


def cmd_trozo_sonido(args):
    refs, modo = _refs_y_valor(args, elecciones.SONIDOS)
    _editar(args, lambda d: edicion.sonido(d, refs, modo, nivel_db=args.nivel_db))


def cmd_trozo_zoom(args):
    refs, modo = _refs_y_valor(args, elecciones.ZOOMS)
    _editar(args, lambda d: edicion.zoom(d, refs, modo, pct=args.pct))


def cmd_trozo_fundido_imagen(args):
    _editar(args, lambda d: edicion.fundido_imagen(d, args.refs, entrada_s=args.entrada, salida_s=args.salida, encadenado_s=args.encadenado, transicion=args.transicion))


def _opciones_color(q):
    """Las opciones de `trozo color` y `foto color`."""
    for k, (a, b) in color.RANGOS.items():
        q.add_argument("--" + k, type=float, metavar="N", help=f"de {a:g} a {b:g} (0 lo quita)")
    q.add_argument("--rueda", action="append", nargs=4, metavar=("CUAL", "X", "Y", "NIVEL"),
                   help="sombras, medios o luces: el punto de la rueda (X, Y: rojo arriba, verde abajo a la izquierda, azul abajo a "
                        "la derecha) y su nivel, de -1 a 1 (0 0 0 la quita)")
    q.add_argument("--curva", metavar="PUNTOS", help='de 2 a 8 puntos «x,y» de 0 a 1: "0,0 0.25,0.2 0.75,0.8 1,1" (o «ninguna»)')
    q.add_argument("--curva-canal", action="append", nargs=2, metavar=("CANAL", "PUNTOS"),
                   help="la curva de un solo canal (rojo, verde o azul), con puntos como los de --curva (o «ninguna»)")
    q.add_argument("--un-color", action="append", nargs="+", metavar=("COLOR", "CAMPO=N"),
                   help=f"corrige un solo color: su tono en grados (0 a 360) o su nombre ({', '.join(color.NOMBRES_TONO)}) y qué se le hace: "
                        "giro=N (grados), saturacion=N, luz=N, resto=N (quita color a todo lo demás); para afinar qué entra: ancho=N, "
                        "sat_min=N, luz_min=N, luz_max=N. Hasta 3 veces; sustituye a los que hubiera («ninguno» los quita)")
    q.add_argument("--zona", action="append", nargs="+", metavar=("FORMA", "CAMPO=N"),
                   help=f"ajusta solo una parte de la imagen: {', '.join(color.FORMAS_ZONA)}. Dónde, en %% de lo que se ve: x=N, y=N (el centro; 50), ancho=N, "
                        "alto=N, giro=N (grados), borde=N (suavidad); «invertir» la cambia por lo de fuera. Un degradado va de arriba (entra) abajo "
                        f"en `alto`. Qué se le hace: {', '.join(k + '=N' for k in color.ZONA_HACE)}. Hasta 3 veces; sustituye a las que hubiera («ninguna» las quita)")
    q.add_argument("--por-tonos", action="append", nargs=2, metavar=("QUÉ", "PUNTOS"),
                   help='cambia el tono, la saturacion o la luz de cada color según su tono: puntos «x,v» con x de 0 a 1 (rojo 0, verde '
                        '0.33, azul 0.67) y v de -1 a 1: saturacion "0.33,0 0.6,0.5 0.8,0" (o «ninguna»)')
    q.add_argument("--aspecto", metavar="NOMBRE", help="un aspecto guardado (ver `montador aspecto`), en lugar de la corrección que tenga")
    q.add_argument("--lut", metavar="NOMBRE", help="una LUT (ver `montador lut`), o «ninguna»")
    q.add_argument("--lut-pct", type=float, metavar="N", help="su intensidad, de 0 a 100")
    q.add_argument("--look", choices=[*color.LOOKS, "ninguno"], help="un aspecto ya hecho")
    q.add_argument("--look-pct", type=float, metavar="N", help="su intensidad, de 0 a 100")
    g = q.add_mutually_exclusive_group()
    g.add_argument("--auto", action="store_true", help="balance automático: mide la imagen")
    g.add_argument("--igualar", metavar="REF", help="acerca el color al de este otro clip o foto")
    g.add_argument("--quitar", action="store_true", help="quita toda la corrección")


def _una_zona(forma, *campos):
    """Una zona de `--zona FORMA CAMPO=N…`."""
    if forma not in color.FORMAS_ZONA:
        raise edicion.ErrorEdicion(f"--zona: la forma debe ser {', '.join(color.FORMAS_ZONA)}")
    z = {"forma": forma}
    for c in campos:
        k, _, v = c.partition("=")
        if c == "invertir":
            z["invertir"] = True
        else:
            z[k] = float(v)
    return z


def _un_color(tono, *campos):
    if tono in color.NOMBRES_TONO:
        res = {"tono": color.NOMBRES_TONO[tono]}
    else:
        try:
            res = {"tono": float(tono)}
        except ValueError:
            raise edicion.ErrorEdicion(f"--un-color: no conozco el color «{tono}» (hay {', '.join(color.NOMBRES_TONO)}, o su tono de 0 a 360)") from None
    for x in campos:
        k, _, v = x.partition("=")
        res[k] = float(v)
    return res


def _args_color(args):
    """Lo que piden las opciones de color, como argumentos de edicion.color."""
    cambios = {k: v or None for k in color.RANGOS if (v := getattr(args, k)) is not None}
    puntos = lambda x: None if x.strip() == "ninguna" else [[float(v) for v in p.split(",")] for p in x.split()]
    try:
        if args.rueda:
            cambios["ruedas"] = {k: [float(x) for x in v] for k, *v in args.rueda}
        if args.curva is not None:
            cambios["curva"] = puntos(args.curva)
        if args.curva_canal:
            cambios["curvas"] = {k: puntos(v) for k, v in args.curva_canal}
        if args.por_tonos:
            cambios["tonos"] = {k: puntos(v) for k, v in args.por_tonos}
        if args.un_color:
            cambios["colores"] = None if args.un_color == [["ninguno"]] else [_un_color(*x) for x in args.un_color]
        if args.zona:
            cambios["zonas"] = None if args.zona == [["ninguna"]] else [_una_zona(*x) for x in args.zona]
    except ValueError:
        raise edicion.ErrorEdicion("--rueda, --curva, --por-tonos, --un-color y --zona llevan números (con punto decimal)") from None
    if args.look is not None:
        cambios["look"] = None if args.look == "ninguno" else args.look
    if args.look_pct is not None:
        cambios["look_pct"] = args.look_pct
    if args.lut is not None:
        cambios["lut"] = None if args.lut == "ninguna" else args.lut
    if args.lut_pct is not None:
        cambios["lut_pct"] = args.lut_pct
    if args.aspecto:
        if cambios:
            raise edicion.ErrorEdicion("--aspecto pone la corrección entera: va solo; ajústala después con otro comando")
        if not (cambios := biblioteca.aspectos().get(args.aspecto)):
            raise edicion.ErrorEdicion(f"no hay ningún aspecto que se llame «{args.aspecto}»: míralos con «montador aspecto»")
        cambios = color.completa(cambios)
    r = {"cambios": cambios or None, "quitar": args.quitar, "auto": args.auto, "igualar": args.igualar}
    if not any(r.values()):
        raise edicion.ErrorEdicion("di qué cambiar: un control, --un-color, --zona, --look, --lut, --aspecto, --auto, --igualar o --quitar")
    return r


def cmd_trozo_color(args):
    if args.refs == ["montaje"]:
        a = _args_color(args)
        if a.get("auto") or a.get("igualar"):
            raise edicion.ErrorEdicion("--auto e --igualar miden un clip: en todo el montaje no valen")
        return _editar(args, lambda d: edicion.color_montaje(d, a.get("cambios"), bool(a.get("quitar"))))
    _editar(args, lambda d: edicion.color(d, args.refs, **_args_color(args)))


def cmd_foto_color(args):
    sid, archivos = _fotos_de_refs(args.refs)
    _editar(args, lambda d: edicion.foto_color(d, sid, archivos, **_args_color(args)))


def cmd_trozo_optica(args):
    cambios = {k: v or None for k in optica.CAMPOS if (v := getattr(args, k)) is not None}
    if not (cambios or args.quitar):
        raise edicion.ErrorEdicion("di qué cambiar: --estabilizar, --lente o --quitar")
    _editar(args, lambda d: edicion.optica(d, args.refs, cambios=cambios or None, quitar=args.quitar))


def _args_encuadre(args):
    cambios = {k: v for k in (*encuadre.RANGOS, "fondo", "vertical") if (v := getattr(args, k)) is not None}
    hasta = {k: v for k in encuadre.VISTA if (v := getattr(args, "hasta_" + k)) is not None}
    if args.quieto and hasta:
        raise edicion.ErrorEdicion("--quieto quita el movimiento: no va con --hasta-…")
    if hasta or args.quieto:
        cambios["hasta"] = hasta or None
    if bool(cambios) == args.quitar:
        raise edicion.ErrorEdicion("di qué cambiar (--escala, --x, --y, --giro, --fondo, --vertical, --hasta-escala…, --quieto) o --quitar")
    return {"cambios": cambios or None, "quitar": args.quitar}


def _opciones_encuadre(q):
    q.add_argument("refs", nargs="+", metavar="REF")
    for k, ayuda in (("escala", "cuánto se amplía, de 100 a 400 %%"), ("x", "hacia los lados, de -100 (izquierda) a 100 (derecha)"),
                     ("y", "en vertical, de -100 (arriba) a 100 (abajo)"), ("giro", "de -15 a 15 grados, como las agujas del reloj")):
        q.add_argument("--" + k, type=float, metavar="N", help=ayuda)
        if k in encuadre.VISTA:
            q.add_argument("--hasta-" + k, type=float, metavar="N", help="lo mismo, al final: la imagen va despacio de un encuadre a otro")
    q.add_argument("--fondo", choices=encuadre.FONDOS, help="lo que se ve donde no llega la imagen")
    q.add_argument("--vertical", type=float, metavar="N", help="al exportar en vertical o cuadrado, hacia qué lado de lo que se ve se corta, de -100 a 100 (0, el centro)")
    q.add_argument("--quieto", action="store_true", help="quita el movimiento")
    q.add_argument("--quitar", action="store_true")


def cmd_trozo_encuadre(args):
    if args.seguir:
        if len(args.refs) != 1 or args.quitar or args.quieto or any(getattr(args, k) is not None for k in ("x", "y", "giro", "fondo", "vertical", "hasta_escala", "hasta_x", "hasta_y")):
            raise edicion.ErrorEdicion("--seguir va con un solo clip y, si acaso, --escala, --tam y --desde")
        return _editar(args, lambda d: edicion.seguir_encuadre(d, args.refs[0], *args.seguir, tam=args.tam, desde_s=args.desde, escala=args.escala))
    if args.sin_seguir:
        return _editar(args, lambda d: edicion.encuadre(d, args.refs, cambios={"sigue": None}))
    _editar(args, lambda d: edicion.encuadre(d, args.refs, **_args_encuadre(args)))


def cmd_foto_encuadre(args):
    sid, archivos = _fotos_de_refs(args.refs)
    _editar(args, lambda d: edicion.foto_encuadre(d, sid, archivos, **_args_encuadre(args)))


def _args_titulo(args):
    cambios = {k: v for k, v in (("texto", args.texto and args.texto.replace("\\n", "\n")), ("estilo", args.estilo), ("posicion", args.posicion),
                                 ("tam", args.tam), ("color", args.color and "#" + args.color.lstrip("#")), ("movimiento", args.movimiento), ("desde_s", args.desde), ("dura_s", args.dura)) if v is not None}
    if bool(cambios) == args.quitar:
        raise edicion.ErrorEdicion("di qué texto poner (--texto) o qué cambiarle, o --quitar")
    return {"cambios": cambios or None, "quitar": args.quitar}


def _opciones_titulo(q):
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--texto", metavar="T", help="lo que dice; \\n separa las líneas (la primera va más grande)")
    q.add_argument("--estilo", choices=titulos.ESTILOS)
    q.add_argument("--posicion", choices=tuple(titulos.POSICIONES))
    q.add_argument("--movimiento", choices=titulos.MOVIMIENTOS, help="cómo aparece (fundido)")
    q.add_argument("--tam", type=float, metavar="PCT", help=f"tamaño, de {titulos.TAM_MIN} a {titulos.TAM_MAX} %% (100)")
    q.add_argument("--color", metavar="RRGGBB", help="el de las letras, p. ej. ffcc00")
    q.add_argument("--desde", type=float, metavar="S", help="segundos desde que empieza el clip (0)")
    q.add_argument("--dura", type=float, metavar="S", help="segundos que se ve (sin esto, hasta el final del clip)")
    q.add_argument("--quitar", action="store_true", help="quita el texto")


def cmd_trozo_titulo(args):
    _editar(args, lambda d: edicion.titulo(d, args.refs, **_args_titulo(args)))


def cmd_trozo_recuadro(args):
    cambios = {k: v for k, v in (("archivo", args.archivo), ("entrada_s", args.entrada), ("posicion", args.posicion), ("tam", args.tam), ("forma", args.forma),
                                 ("borde", args.borde and args.borde == "on"), ("desde_s", args.desde), ("dura_s", args.dura)) if v is not None}
    if bool(cambios) == args.quitar:
        raise edicion.ErrorEdicion("di qué poner (--archivo) o qué cambiarle, o --quitar")
    _editar(args, lambda d: edicion.recuadro(d, args.refs, cambios=cambios or None, quitar=args.quitar))


def _opciones_narracion(q):
    """Las opciones de `trozo narracion` y `foto narracion`."""
    q.add_argument("ref", metavar="REF")
    q.add_argument("--archivo", metavar="A", help=f"un audio de la carpeta {narracion.CARPETA}/ del proyecto, o la ruta de otro (se copia ahí)")
    q.add_argument("--desde", type=float, metavar="S", help="segundos desde que empieza el clip (0)")
    q.add_argument("--entrada", type=float, metavar="S", help="desde qué segundo del audio (0)")
    q.add_argument("--dura", type=float, metavar="S", help="cuánto suena (sin esto, hasta el final del audio)")
    q.add_argument("--volumen", type=float, metavar="DB", help="de -30 a 0 dB (0)")
    q.add_argument("--musica", type=int, choices=narracion.DUCKS_DB, help="cuánto baja la música debajo, en dB (-14)")
    q.add_argument("--limpiar", choices=("on", "off"), help="quita ruido de fondo y golpes, y la iguala")
    q.add_argument("--quitar", action="store_true", help="la quita del montaje; el audio se queda en su carpeta")


def _narracion(args, editar):
    cambios = {k: v for k, v in (("archivo", args.archivo), ("desde_s", args.desde), ("entrada_s", args.entrada), ("dura_s", args.dura), ("volumen_db", args.volumen),
                                 ("duck_db", args.musica), ("limpiar", args.limpiar and args.limpiar == "on")) if v is not None}
    if bool(cambios) == args.quitar:
        raise edicion.ErrorEdicion("di qué audio poner (--archivo) o qué cambiarle, o --quitar")

    def hacer(d):
        a = cambios.get("archivo")
        if a and (os.sep in a or not os.path.isfile(os.path.join(d, narracion.CARPETA, a))) and os.path.isfile(a):
            try:
                cambios["archivo"] = narracion.anadir(d, a)
            except (ValueError, OSError) as x:
                raise edicion.ErrorEdicion(str(x)) from None
        return editar(d, cambios or None)
    _editar(args, hacer)


def cmd_trozo_narracion(args):
    _narracion(args, lambda d, c: edicion.narracion(d, args.ref, cambios=c, quitar=args.quitar))


def cmd_foto_narracion(args):
    sid, archivos = _fotos_de_refs([args.ref])
    _narracion(args, lambda d, c: edicion.foto_narracion(d, sid, archivos, cambios=c, quitar=args.quitar))


def cmd_foto_titulo(args):
    sid, archivos = _fotos_de_refs(args.refs)
    _editar(args, lambda d: edicion.foto_titulo(d, sid, archivos, **_args_titulo(args)))


def cmd_trozo_frase(args):
    _editar(args, lambda d: edicion.frase(d, args.id, args.texto))


def cmd_trozo_velocidad(args):
    if args.a is None and not args.lenta:
        raise edicion.ErrorEdicion("velocidad: di cuánta (--a) o cómo se ve la cámara lenta (--lenta)")
    if args.lenta:
        refs = args.refs
        _editar(args, lambda d: edicion.lenta(d, refs, args.lenta) if args.a is None else edicion.lenta(d, [c["ref"] for c in edicion.velocidad(d, refs, args.a, rango=args.rango)["cambios"]] or refs, args.lenta))
    else:
        _editar(args, lambda d: edicion.velocidad(d, args.refs, args.a, rango=args.rango))


def cmd_trozo_seguir(args):
    _editar(args, lambda d: edicion.seguir_zona(d, args.id, args.zona, args.desde, args.quieta))


def cmd_trozo_rampa(args):
    refs, forma = _refs_y_valor(args, (*velocidad.TODAS, "ninguna"))
    _editar(args, lambda d: edicion.rampa(d, refs, forma, args.cantidad, args.en))


def cmd_trozo_deslizar(args):
    _editar(args, lambda d: edicion.deslizar(d, args.refs, args.s))


def cmd_trozo_rodar(args):
    _editar(args, lambda d: edicion.rodar(d, args.ref_a, args.ref_b, args.compases))


def cmd_lut(args):
    if args.para_todos:
        if not args.ficheros or os.environ.get("MONTADOR_PROYECTO_FIJO"):
            raise edicion.ErrorEdicion("di qué ficheros .cube se añaden" if not args.ficheros else "desde aquí no se añaden LUT: se añaden en el estudio, en Color")
        nuevas = []
        for f in args.ficheros:
            try:
                nuevas.append(color.anadir_a_la_biblioteca(f))
            except (OSError, ValueError) as err:
                raise edicion.ErrorEdicion(f"{f}: {err}") from None
        _salida(args, {"nuevas": nuevas}, "\n".join(f"Añadida para todos los proyectos: {n}" for n in nuevas))
        return
    d = _dir_proyecto(args)
    if args.ficheros and os.environ.get("MONTADOR_PROYECTO_FIJO"):
        raise edicion.ErrorEdicion("desde aquí no se añaden LUT: se añaden en el estudio, en Color")
    nuevas = []
    for f in args.ficheros:
        try:
            with open(f, encoding="utf-8", errors="replace", newline="") as x:
                nuevas.append(color.anadir_lut(d, os.path.basename(f), x.read()))
        except (OSError, ValueError) as err:
            raise edicion.ErrorEdicion(f"{f}: {err}") from None
    r = {"luts": color.luts(d), **({"nuevas": nuevas} if nuevas else {})}
    _salida(args, r, "\n".join([f"Añadida: {n}" for n in nuevas] or r["luts"] or ["No hay ninguna LUT."]))


def cmd_revelar(args):
    d = _dir_proyecto(args)
    idx = elecciones.indice(catalogo.cargar(d))
    if not args.archivos:
        con = [(e["archivo"], e["revelado"]) for e in catalogo.cargar(d) if revelado.limpio(e.get("revelado"))]
        r = {"perfiles": {k: v[0] for k, v in revelado.PERFILES.items()}, "luts": color.luts(d), "revelados": dict(con)}
        _salida(args, r, "\n".join([*(f"{a}: {revelado.nombre(x['perfil'])}" + (f", {x['ev']:+g}" if x.get("ev") else "") for a, x in con),
                                    "Perfiles:", *(f"  {k:10} {v[0]}" for k, v in revelado.PERFILES.items())]))
        return
    if not args.perfil and args.ev is None:
        raise edicion.ErrorEdicion("di qué cambiar: --perfil o --ev")
    hechos = []
    for a in args.archivos:
        antes = (idx.get(a) or {}).get("revelado") or {"perfil": revelado.NINGUNO}
        perfil = args.perfil or antes["perfil"]
        ev = args.ev if args.ev is not None else antes.get("ev", 0) if perfil == antes["perfil"] else 0
        try:
            e = catalogo.revelar(d, a, {"perfil": perfil, **({"ev": ev} if ev else {})})
        except (ValueError, RuntimeError, OSError) as err:
            raise edicion.ErrorEdicion(f"{a}: {err}") from None
        hechos.append({"archivo": e["archivo"], "revelado": e["revelado"]})
    _salida(args, {"hechos": hechos}, "\n".join(f"{h['archivo']}: {revelado.nombre(h['revelado']['perfil'])}" for h in hechos))


def cmd_aspecto(args):
    if args.guardar or args.quitar:
        try:
            if args.quitar:
                biblioteca.quitar_aspecto(args.quitar)
            else:
                if not args.de:
                    raise edicion.ErrorEdicion("di de qué clip o foto se toma: --de REF")
                d = _dir_proyecto(args)
                biblioteca.guardar_aspecto(d, args.guardar, edicion.color_de(d, args.de), sustituir=args.sustituir)
        except FileExistsError as x:
            raise edicion.ErrorEdicion(f"{x}; con --sustituir se cambia") from None
        except (ValueError, OSError) as x:
            raise edicion.ErrorEdicion(str(x)) from None
    todos = biblioteca.aspectos()
    _salida(args, {"aspectos": todos}, "\n".join(f"{n}: {', '.join(c)}" for n, c in todos.items()) or "No hay ningún aspecto guardado.")


def cmd_version(args):
    from . import versiones
    d = _dir_proyecto(args)
    r = {}
    if args.accion == "guardar":
        r = {"id": versiones.guardar(d, args.nombre)}
    elif args.accion == "volver":
        r = versiones.volver(d, args.id)
    elif args.accion == "renombrar":
        versiones.renombrar(d, args.id, args.nombre)
    elif args.accion == "borrar":
        versiones.borrar(d, args.id)
    todas = versiones.lista(d)
    lineas = [f"{v['id']}  {v['nombre']}{'  (la de ahora)' if v['actual'] else ''}" for v in todas]
    _salida(args, {"versiones": todas, **r}, "\n".join(lineas) or "No hay ninguna versión guardada.")


def cmd_trozo_audio(args):
    cambios = {k: v or None for k in audio.CAMPOS if (v := getattr(args, k)) is not None}
    if args.sin_bajadas:
        cambios["bajadas"] = None
    if not (cambios or args.preset or args.quitar or args.bajar):
        raise edicion.ErrorEdicion("di qué cambiar: un control, --preset, --bajar o --quitar")
    _editar(args, lambda d: edicion.audio(d, args.refs, cambios=cambios or None, preset=args.preset, quitar=args.quitar, bajar=args.bajar))


def cmd_segmento_comprobar(args):
    r = edicion.comprobar(_dir_proyecto(args), args.sid)
    lineas = [f"{args.sid}: falta {_s(r['falta_s'])}, sobra {_s(r['sobra_s'])}"]
    lineas += [f"  AVISO: {a}" for a in r["avisos"]] + [f"  ERROR: {e}" for e in r["errores"]]
    lineas += [f"  {t['ref']}  {_s(t['salida_s'] - t['entrada_s'])}" for t in r["tomas"]]
    _salida(args, r, "\n".join(lineas))


def _duracion(texto):
    """«1:30», «90», «90,5» o «clips» → segundos o "clips"."""
    if texto in ("clips", "entera"):
        return None if texto == "entera" else texto
    try:
        *m, s = texto.replace(",", ".").split(":")
        if len(m) > 1:
            raise ValueError
        return (int(m[0]) * 60 if m else 0) + float(s)
    except ValueError:
        raise edicion.ErrorEdicion(f"duración no válida: {texto!r} (1:30, 90, clips o entera)") from None


def _puntos_de(texto):
    """«0:-6 10:0» → [[0, -6], [10, 0]]; «ninguno» → None."""
    if texto == ["ninguno"]:
        return None
    try:
        return [[float(x) for x in p.replace(",", ".").split(":", 1)] for p in texto]
    except ValueError:
        raise edicion.ErrorEdicion("volumen: puntos SEGUNDO:DB, p. ej. 0:-6 10:0, o «ninguno»") from None


def cmd_segmento_musica(args):
    cambios = {**({"duracion_s": _duracion(args.duracion)} if args.duracion else {}), **({"puntos": _puntos_de(args.volumen)} if args.volumen else {})}
    _editar(args, lambda d: edicion.musica(d, args.sid, cambios))


def cmd_trozo_volumen_puntos(args):
    _editar(args, lambda d: edicion.volumen_puntos(d, args.refs, _puntos_de(args.puntos)))


def cmd_segmento_material(args):
    r = edicion.material(_dir_proyecto(args), args.sid)
    lineas = []
    for v in r:
        lineas.append(f"{v['archivo']}  {v['hora']}  {_s(v['duracion_s'])}"
                      + (f"  {v['descripcion']}" if v.get("descripcion") else "") + ("" if v["rangos"] else "  (sin usar)"))
        lineas += [f"  {g['ref']}  {_s(g['entrada_s'])}-{_s(g['salida_s'])}  {g['estado']}" for g in v["rangos"]]
    _salida(args, {"sid": args.sid, "material": r}, "\n".join(lineas))


def _foto_de_ref(ref):
    sid, _, archivo = ref.partition("/")
    if not sid or not archivo:
        raise edicion.ErrorEdicion(f"ref de foto no válida: {ref!r} (formato <sid>/<archivo>)")
    return sid, archivo


def cmd_foto_orden(args):
    _editar(args, lambda d: edicion.fotos_ordenar(d, args.sid, args.archivos))


def cmd_foto_estado(args):
    sid, archivo = _foto_de_ref(args.ref)
    _editar(args, lambda d: edicion.foto_estado(d, sid, archivo, args.estado == "elegida"))


def cmd_foto_girar(args):
    sid, archivo = _foto_de_ref(args.ref)
    _editar(args, lambda d: edicion.foto_girar(d, sid, archivo, args.grados))


def _fotos_de_refs(refs):
    """(sid, [archivos]) de refs <sid>/<archivo> que han de ser del mismo segmento."""
    partes = [_foto_de_ref(r) for r in refs]
    if len({sid for sid, _ in partes}) != 1:
        raise edicion.ErrorEdicion("las fotos deben ser del mismo segmento")
    return partes[0][0], [a for _, a in partes]


def cmd_foto_zoom(args):
    refs, modo = _refs_y_valor(args, elecciones.ZOOMS + ("predeterminado",))
    sid, archivos = _fotos_de_refs(refs)
    _editar(args, lambda d: edicion.foto_zoom(d, sid, archivos, modo, pct=args.pct))


def cmd_foto_fundido_imagen(args):
    sid, archivos = _fotos_de_refs(args.refs)
    _editar(args, lambda d: edicion.foto_fundido_imagen(d, sid, archivos, entrada_s=args.entrada,
                                                       salida_s=args.salida, encadenado_s=args.encadenado, transicion=args.transicion))


def cmd_foto_final(args):
    sid, archivo = _foto_de_ref(args.ref)
    _editar(args, lambda d: edicion.foto_final(d, sid, archivo))


def cmd_foto_compases(args):
    _editar(args, lambda d: edicion.fotos_compases(d, args.sid, args.n))


def cmd_banco_crear(args):
    niveles = [n.strip().upper() for n in args.niveles.split(",") if n.strip()] if args.niveles else None
    banco.crear(args.desde, args.destino, niveles=niveles, proxies=args.proxies)


def cmd_deshacer(args):
    if args.forzar and os.environ.get("MONTADOR_SIN_FORZAR"):
        raise edicion.ErrorEdicion("forzar solo se puede desde el botón Deshacer")
    r = edicion.deshacer(_dir_proyecto(args), lote=args.lote, forzar=args.forzar)
    texto = f"Deshecho el lote {r['lote']}: {len(r['ficheros'])} fichero(s) restaurados."
    if r.get("pisados"):
        texto += "\nPisados (cambiados después): " + ", ".join(r["pisados"])
    _salida(args, r, texto)


def cmd_rehacer(args):
    if args.forzar and os.environ.get("MONTADOR_SIN_FORZAR"):
        raise edicion.ErrorEdicion("forzar solo se puede desde el botón Rehacer")
    r = edicion.rehacer(_dir_proyecto(args), forzar=args.forzar)
    texto = f"Rehecho el lote {r['lote']}: {len(r['ficheros'])} fichero(s) restaurados."
    if r.get("pisados"):
        texto += "\nPisados (cambiados después): " + ", ".join(r["pisados"])
    _salida(args, r, texto)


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

    p = sub.add_parser("estudio", help="abre el estudio (servidor local en 127.0.0.1): escenas, frases, fotos y música")
    p.add_argument("--proyecto", help="carpeta del proyecto (montaje/); por defecto, la actual")
    p.add_argument("--puerto", type=int, default=estudio.PUERTO, help=f"puerto (por defecto {estudio.PUERTO})")
    p.set_defaults(func=cmd_estudio)

    p = sub.add_parser("rpc", help="motor por JSON en líneas (stdin/stdout) para la app de escritorio")
    p.add_argument("--proyecto", help="carpeta montaje/ (por defecto, la del directorio actual)")
    p.set_defaults(func=cmd_rpc)

    p = sub.add_parser("montar", help="versión en baja (540p) en previas/: segmentos, hojas y montaje «vN (baja)»")
    p.add_argument("--proyecto", help="carpeta del proyecto (montaje/); por defecto, la actual")
    p.add_argument("--baja", action="store_true", help="obligatorio: solo se monta en baja (la final es «final»)")
    p.add_argument("--progreso", action="store_true", help="una línea JSON por evento en stdout y, al final, el resultado")
    p.set_defaults(func=cmd_montar)

    p = sub.add_parser("fotograma", help="guarda en Montajes/<título>/Fotogramas la imagen del montaje en un instante, en 4K")
    p.add_argument("--proyecto", help="carpeta del proyecto (montaje/); por defecto, la actual")
    p.add_argument("segundo", type=float, metavar="S", help="el segundo de la línea de tiempo")
    p.set_defaults(func=cmd_fotograma)

    p = sub.add_parser("final", help="versión final en Montajes/<título>/ (por defecto 1080p, 540p, móvil y .mlt; 4K y tramos con opciones); "
                                     "solo con --confirmado")
    p.add_argument("--proyecto", help="carpeta del proyecto (montaje/); por defecto, la actual")
    p.add_argument("--confirmado", action="store_true",
                   help="el autor ha visto la versión en baja y ha dado el visto bueno al render en alta")
    p.add_argument("--perfil", metavar="4k|1080|sonido",
                   help="alto del máster (por defecto 1080; con 4k, sin --extras: copia1080,capitulos,miniaturas), o solo el sonido, en un .m4a")
    p.add_argument("--segmento", metavar="ID", help="exporta solo ese segmento")
    p.add_argument("--desde", type=float, metavar="S", help="inicio del tramo (s de la Línea); pide --hasta")
    p.add_argument("--hasta", type=float, metavar="S", help="fin del tramo (s de la Línea); pide --desde")
    p.add_argument("--extras", metavar="a,b,…",
                   help="salidas además del máster: " + ", ".join(montaje.EXTRAS) +
                        " (sustituye a las de por defecto; «» = ninguna)")
    p.add_argument("--volumen", metavar="V", help="normal (como sale de la mezcla), youtube (−14 LUFS) o tv (−23 LUFS)")
    p.add_argument("--formato", choices=montaje.FORMATOS, default="horizontal",
                   help="vertical (9:16) o cuadrado (1:1), para el móvil: cada toma se vuelve a encuadrar desde el original (por defecto, horizontal)")
    p.add_argument("--bits", type=int, default=8, choices=montaje.BITS,
                   help="bits por color: 8 (H.264, por defecto) o 10 (HEVC: degradados más limpios, tarda más)")
    p.add_argument("--progreso", action="store_true", help="una línea JSON por evento en stdout y, al final, el resultado")
    p.set_defaults(func=cmd_final)

    p = sub.add_parser("proxies", help="proxies ligeros de 240p en .cache/proxies-240/ (los que falten)")
    p.add_argument("--proyecto", help="carpeta del proyecto (montaje/); por defecto, la actual")
    p.add_argument("--ligeros", action="store_true", help="hace los proxies ligeros (426×240)")
    p.add_argument("--progreso", action="store_true", help="una línea JSON por evento en stdout y, al final, el resultado")
    p.set_defaults(func=cmd_proxies)

    # Edición. Los nombres de estos cuatro comandos son los que la app permite a Claude: no añadir aquí nada que renderice.
    def comun(q):
        q.add_argument("--proyecto", help="carpeta del proyecto (montaje/); por defecto, la actual")
        q.add_argument("--json", action="store_true", help="un objeto JSON por stdout")
        return q

    p = comun(sub.add_parser("linea", help="resumen del montaje: segmentos y tomas con su ref"))
    p.add_argument("--subtitulos", choices=("on", "off"), help="pone o quita los subtítulos de las voces sobre la imagen, en todo el montaje")
    for k, que in (("musica", "la música"), ("voz", "las voces"), ("ambiente", "el sonido ambiente")):
        p.add_argument("--" + k, type=float, metavar="DB", help=f"sube o baja {que} en todo el montaje, de {mezcla.MIN_DB:g} (silencio) a {mezcla.MAX_DB:g} dB (0, como sale)")
    p.add_argument("--bandas", choices=[f"{b:g}" for b in mezcla.BANDAS] + ["ninguna"], help="bandas negras de cine, en todo el montaje")
    p.set_defaults(func=cmd_linea)

    p = comun(sub.add_parser("lut", help="las LUT .cube que se pueden usar; con ficheros, los añade al proyecto y a los demás"))
    p.add_argument("ficheros", nargs="*", metavar="FICHERO.cube")
    p.add_argument("--para-todos", action="store_true", help="las guarda para todos los proyectos sin estar en ninguno")
    p.set_defaults(func=cmd_lut)

    p = comun(sub.add_parser("aspecto", help="los aspectos de color guardados con nombre, para cualquier proyecto; se ponen con «trozo color --aspecto»"))
    g = p.add_mutually_exclusive_group()
    g.add_argument("--guardar", metavar="NOMBRE", help="guarda la corrección de color de --de")
    g.add_argument("--quitar", metavar="NOMBRE", help="lo borra; los clips que lo llevan no cambian")
    p.add_argument("--de", metavar="REF", help="el clip o la foto de donde se toma")
    p.add_argument("--sustituir", action="store_true", help="si ya hay uno con ese nombre, lo cambia")
    p.set_defaults(func=cmd_aspecto)

    p = sub.add_parser("version", help="guardar el montaje con un nombre y volver a él")
    vt = p.add_subparsers(dest="accion", required=True, metavar="accion")
    for accion, args_, ayuda in (("lista", (), "las que hay"), ("guardar", ("nombre",), "guarda el montaje como está"),
                                 ("volver", ("id",), "deja el montaje como en esa versión (se puede deshacer)"),
                                 ("renombrar", ("id", "nombre"), "le cambia el nombre"), ("borrar", ("id",), "la borra (no se puede deshacer)")):
        q = comun(vt.add_parser(accion, help=ayuda))
        for x in args_:
            q.add_argument(x, metavar=x.upper())
        q.set_defaults(func=cmd_version)

    p = comun(sub.add_parser("revelar", help="pasar a color normal los vídeos logarítmicos o HDR; sin archivos, dice cuáles lo llevan y qué perfiles hay"))
    p.add_argument("archivos", nargs="*", metavar="ARCHIVO")
    p.add_argument("--perfil", help="la curva de la cámara (slog3, gplog2, hlg…), «lut:NOMBRE» para una LUT de cámara del proyecto, o «ninguno»")
    p.add_argument("--ev", type=float, help="exposición, de -4 a 4 pasos, antes de comprimir las altas luces")
    p.set_defaults(func=cmd_revelar)

    p = sub.add_parser("trozo", help="ver y editar trozos por ref (<sid>/<archivo>@<entrada>)")
    st = p.add_subparsers(dest="accion", required=True, metavar="accion")
    q = comun(st.add_parser("ver", help="detalle de uno o varios trozos"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--todos", action="store_true", help="REF es un id de segmento: lista todos sus trozos con su ref y su error")
    q.set_defaults(func=cmd_trozo_ver)
    q = comun(st.add_parser("ajustar", help="cambia el rango (--entrada/--salida) o la duración"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--entrada", type=float, metavar="S")
    q.add_argument("--salida", type=float, metavar="S")
    q.add_argument("--duracion", type=float, metavar="S")
    q.add_argument("--anclar", choices=edicion.ANCLAJES, default="inicio", help="qué se mantiene con --duracion")
    q.set_defaults(func=cmd_trozo_ajustar)
    q = comun(st.add_parser("voz", help="activa o quita «con voz»"))
    q.add_argument("refs_y_valor", nargs="+", metavar="REF… on|off")
    q.set_defaults(func=cmd_trozo_voz)
    q = comun(st.add_parser("estado", help="elegido, descartado o propuesto"))
    q.add_argument("refs_y_valor", nargs="+", metavar="REF… estado")
    q.set_defaults(func=cmd_trozo_estado)
    q = comun(st.add_parser("mover", help="cambia el orden"))
    q.add_argument("refs", nargs="+", metavar="REF")
    g = q.add_mutually_exclusive_group(required=True)
    g.add_argument("--tras", metavar="REF", help="colócalo(s) tras este trozo")
    g.add_argument("--inicio", action="store_true", help="al principio del segmento")
    g.add_argument("--en-su-hora", action="store_true", help="vuelve al orden por hora de rodaje")
    q.add_argument("--elegir", action="store_true", help="además los pasa a «elegido» (un propuesto entra en el montaje de una vez)")
    q.set_defaults(func=cmd_trozo_mover)
    q = comun(st.add_parser("silencios", help="quita las pausas de la apertura (lo que se dice antes de la música): la parte por ellas"))
    q.add_argument("ref", metavar="REF")
    q.add_argument("--pausa", type=float, metavar="S", help="desde cuántos segundos es una pausa (0.8)")
    q.set_defaults(func=cmd_trozo_silencios)

    q = comun(st.add_parser("dividir", help="parte un trozo en dos en un instante del original"))
    q.add_argument("ref", metavar="REF")
    q.add_argument("--en", type=float, required=True, metavar="S", help="instante del clip original (dentro del trozo)")
    q.set_defaults(func=cmd_trozo_dividir)
    q = comun(st.add_parser("nuevo", help="añade al segmento un trozo de un vídeo de su material"))
    q.add_argument("sid", metavar="SID")
    q.add_argument("archivo", metavar="ARCHIVO", help="un vídeo del material del segmento (`segmento material`)")
    q.add_argument("--entrada", type=float, required=True, metavar="S", help="instante del vídeo donde empieza")
    g = q.add_mutually_exclusive_group(required=True)
    g.add_argument("--salida", type=float, metavar="S", help="instante del vídeo donde acaba")
    g.add_argument("--duracion", type=float, metavar="S")
    g.add_argument("--compases", type=int, metavar="N", help="lo que ocupan N compases del tramo (4 s sin tramo)")
    q.add_argument("--voz", action="store_true", help="con su voz")
    g = q.add_mutually_exclusive_group()
    g.add_argument("--tras", metavar="REF", help="colócalo tras este trozo")
    g.add_argument("--inicio", action="store_true", help="al principio del segmento")
    q.set_defaults(func=cmd_trozo_nuevo)
    q = comun(st.add_parser("sustituir", help="otro rango ocupa el sitio de un trozo (que queda propuesto)"))
    q.add_argument("ref", metavar="REF")
    q.add_argument("--por", required=True, metavar="REF2|ARCHIVO",
                   help="la ref de un trozo existente, o un ARCHIVO del material junto con --entrada")
    q.add_argument("--entrada", type=float, metavar="S", help="con --por ARCHIVO: dónde empieza")
    q.set_defaults(func=cmd_trozo_sustituir)
    q = comun(st.add_parser("ancla", help="pone o quita un ancla"))
    q.add_argument("ref", metavar="REF")
    q.add_argument("ancla", choices=["final", "estribillo", "apertura", "ninguna"])
    q.set_defaults(func=cmd_trozo_ancla)
    q = comun(st.add_parser("comentario", help="cambia el comentario"))
    q.add_argument("ref", metavar="REF")
    q.add_argument("texto")
    q.set_defaults(func=cmd_trozo_comentario)
    q = comun(st.add_parser("marcador", help="pone una nota con color en un instante del clip (no cambia el vídeo)"))
    _opciones_marcador(q, "segundo del original, dentro del clip")
    q.set_defaults(func=cmd_trozo_marcador)
    q = comun(st.add_parser("volumen", help="volumen del sonido propio (de -30 a 0 dB)"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--db", type=float, required=True, metavar="DB", help="de -30 a 0 (0 = sin cambio)")
    q.set_defaults(func=cmd_trozo_volumen)
    q = comun(st.add_parser("volumen-puntos", help="el volumen a lo largo del clip: puntos en segundos del vídeo original"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--puntos", nargs="+", required=True, metavar="S:DB", help="p. ej. 12.5:0 14:-12 (de -30, silencio, a 6 dB), o «ninguno»")
    q.set_defaults(func=cmd_trozo_volumen_puntos)
    q = comun(st.add_parser("duck", help="cuánto baja la música bajo la voz del trozo"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--db", type=float, required=True, choices=[-20.0, -14.0, 0.0],
                   help="-14 normal, -20 más baja, 0 sin bajar")
    q.set_defaults(func=cmd_trozo_duck)
    q = comun(st.add_parser("fundidos", help="fundido del sonido al entrar y al salir (0 a 1 s)"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--entrada", type=float, metavar="S")
    q.add_argument("--salida", type=float, metavar="S")
    q.set_defaults(func=cmd_trozo_fundidos)
    q = comun(st.add_parser("sonido", help="qué se oye del clip: mudo, ambiente (todo el rango, a --nivel-db) o voz"))
    q.add_argument("refs_y_valor", nargs="+", metavar="REF… mudo|ambiente|voz")
    q.add_argument("--nivel-db", type=float, metavar="DB",
                   help="solo con ambiente: de -30 a 0 dB respecto a la música (por defecto -12)")
    q.set_defaults(func=cmd_trozo_sonido)
    q = comun(st.add_parser("zoom", help="zoom lento de la imagen: ninguno, acercar o alejar"))
    q.add_argument("refs_y_valor", nargs="+", metavar="REF… ninguno|acercar|alejar")
    q.add_argument("--pct", type=float, metavar="N", help="de 2 a 20: cuánto cambia la escala en la toma (por defecto 8)")
    q.set_defaults(func=cmd_trozo_zoom)
    q = comun(st.add_parser("fundido-imagen", help="fundido de la imagen desde y hacia negro, o encadenado con el clip anterior (0 a 1 s)"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--entrada", type=float, metavar="S")
    q.add_argument("--salida", type=float, metavar="S")
    q.add_argument("--encadenado", type=float, metavar="S", help="aparece sobre el clip anterior, en vez de desde negro")
    q.add_argument("--transicion", metavar="T", help=f"cómo entra sobre el anterior: corte (ninguna), {', '.join(encadenado.TRANSICIONES)} (sin --encadenado dura {encadenado.DURA_S:g} s)")
    q.set_defaults(func=cmd_trozo_fundido_imagen)
    q = comun(st.add_parser("color", help="corrección de color, enfoque y ruido de la imagen"))
    q.add_argument("refs", nargs="+", metavar="REF")
    _opciones_color(q)
    q.set_defaults(func=cmd_trozo_color)
    q = comun(st.add_parser("optica", help="estabilizar la imagen y enderezar el gran angular (ojo de pez)"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--estabilizar", type=float, metavar="N", help="de 0 a 100 (0 lo quita): recorta un poco los bordes")
    q.add_argument("--lente", type=float, metavar="N", help="de 0 a 100 (0 lo quita): endereza la curvatura del gran angular")
    q.add_argument("--quitar", action="store_true", help="quita las dos cosas")
    q.set_defaults(func=cmd_trozo_optica)
    q = comun(st.add_parser("encuadre", help="ampliar, mover y girar la imagen, y pasar despacio de un encuadre a otro"))
    _opciones_encuadre(q)
    q.add_argument("--seguir", nargs=2, type=float, metavar=("X", "Y"), help="que el encuadre vaya detrás de lo que hay en ese punto (en %% de lo que se ve, desde arriba a la izquierda)")
    q.add_argument("--tam", type=float, default=20, metavar="PCT", help="con --seguir, lo que ocupa eso, en %% del alto (20)")
    q.add_argument("--desde", type=float, metavar="S", help="con --seguir, el segundo del original en que está en ese punto (por defecto, la mitad del clip)")
    q.add_argument("--sin-seguir", action="store_true", help="que deje de seguirlo")
    q.set_defaults(func=cmd_trozo_encuadre)
    q = comun(st.add_parser("titulo", help="un texto sobre la imagen del clip"))
    _opciones_titulo(q)
    q.set_defaults(func=cmd_trozo_titulo)
    q = comun(st.add_parser("recuadro", help="otro vídeo o una foto en pequeño sobre la imagen del clip"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--archivo", metavar="A", help="el vídeo o la foto, como sale en el catálogo")
    q.add_argument("--entrada", type=float, metavar="S", help="desde qué segundo se enseña, si es un vídeo (0)")
    q.add_argument("--posicion", choices=tuple(titulos.POSICIONES), help=f"({recuadro.POSICION})")
    q.add_argument("--tam", type=float, metavar="PCT", help=f"de {recuadro.TAM_MIN} a {recuadro.TAM_MAX} %% del cuadro ({recuadro.TAM})")
    q.add_argument("--forma", choices=recuadro.FORMAS)
    q.add_argument("--borde", choices=("on", "off"), help="el borde blanco (on)")
    q.add_argument("--desde", type=float, metavar="S", help="segundos desde que empieza el clip (0)")
    q.add_argument("--dura", type=float, metavar="S", help="segundos que se ve (sin esto, hasta el final del clip)")
    q.add_argument("--quitar", action="store_true", help="quita el recuadro")
    q.set_defaults(func=cmd_trozo_recuadro)
    q = comun(st.add_parser("narracion", help="una voz en off que empieza en el clip y puede seguir sobre los siguientes"))
    _opciones_narracion(q)
    q.set_defaults(func=cmd_trozo_narracion)
    q = comun(st.add_parser("frase", help="corregir lo que se dice en una frase (lo que sale en los subtítulos)"))
    q.add_argument("id", metavar="ID", help="el de la frase (`linea --json`, en `frases`)")
    q.add_argument("--texto", required=True, metavar="T", help="lo que se dice («»: el de la transcripción)")
    q.set_defaults(func=cmd_trozo_frase)
    q = comun(st.add_parser("velocidad", help="cámara rápida o lenta"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--a", type=float, metavar="N", help="de 0.25 a 8: 2 es el doble de rápido, 0.5 cámara lenta, 1 lo normal")
    q.add_argument("--rango", action="store_true", help="conserva el trozo de vídeo y cambia lo que dura el clip (sin esto, dura lo mismo)")
    q.add_argument("--lenta", choices=("fluida", "mezcla"), help="los fotogramas que faltan a cámara lenta: inventados con el movimiento (lo normal) o mezclando los vecinos")
    q.set_defaults(func=cmd_trozo_velocidad)
    q = comun(st.add_parser("rampa", help="que la velocidad cambie dentro del clip, se pare la imagen o vaya hacia atrás (dura lo mismo)"))
    q.add_argument("refs_y_valor", nargs="+", metavar="REF… FORMA", help=f"los clips y, al final, la forma: {', '.join(velocidad.TODAS)} o ninguna")
    q.add_argument("--cantidad", type=float, metavar="N", help=f"de 1 a 100 (por defecto {velocidad.CANTIDAD}); con «congela», qué parte del clip está parada")
    q.add_argument("--en", type=float, metavar="PCT", help="con «congela», dónde se para la imagen: de 0 a 100 %% del clip")
    q.set_defaults(func=cmd_trozo_rampa)
    q = comun(st.add_parser("seguir", help="que una zona de color vaya detrás de lo que tiene dentro (ver «trozo color --zona»)"))
    q.add_argument("id", metavar="REF")
    q.add_argument("--zona", type=int, default=1, metavar="N", help="cuál de sus zonas (por defecto, la primera)")
    q.add_argument("--desde", type=float, metavar="S", help="el segundo del original en que está puesta sobre lo que hay que seguir (por defecto, la mitad del clip)")
    q.add_argument("--quieta", action="store_true", help="que deje de moverse")
    q.set_defaults(func=cmd_trozo_seguir)
    q = comun(st.add_parser("deslizar", help="enseñar otra parte del vídeo sin cambiar la duración ni el sitio del clip"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--s", type=float, required=True, metavar="S", help="segundos del original: positivo, más adelante")
    q.set_defaults(func=cmd_trozo_deslizar)
    q = comun(st.add_parser("rodar", help="mover el corte entre dos clips seguidos sin mover lo demás"))
    q.add_argument("ref_a", metavar="REF_A")
    q.add_argument("ref_b", metavar="REF_B")
    q.add_argument("--compases", type=int, required=True, metavar="N", help="positivo, el corte va más tarde; negativo, antes")
    q.set_defaults(func=cmd_trozo_rodar)
    q = comun(st.add_parser("audio", help="corrección del sonido propio: ruido, ecualizador, compresor…"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--graves-hz", type=float, metavar="HZ", help="corte de graves, de 40 a 300 Hz (0 lo quita): viento, golpes")
    q.add_argument("--zumbido", type=int, choices=audio.ZUMBIDOS, help="quita el zumbido eléctrico de 50 o 60 Hz")
    for k, (a, b) in audio.RANGOS.items():
        q.add_argument("--" + k.replace("_", "-"), type=float, metavar="N", help=f"de {a:g} a {b:g} (0 lo quita)")
    g = q.add_mutually_exclusive_group()
    g.add_argument("--preset", choices=list(audio.PRESETS), help="un ajuste ya hecho (sustituye lo que hubiera)")
    g.add_argument("--bajar", type=float, nargs=3, metavar=("DESDE", "HASTA", "DB"),
                   help="baja el sonido entre dos segundos del vídeo (de -60, silencio, a 0): una tos, un golpe")
    g.add_argument("--sin-bajadas", action="store_true", help="quita los trozos bajados")
    g.add_argument("--quitar", action="store_true", help="quita toda la corrección")
    q.set_defaults(func=cmd_trozo_audio)

    p = sub.add_parser("foto", help="editar las fotos de un segmento de fotos (ref <sid>/<archivo>)")
    st = p.add_subparsers(dest="accion", required=True, metavar="accion")
    q = comun(st.add_parser("orden", help="nuevo orden de las fotos elegidas (todas, una vez cada una)"))
    q.add_argument("sid", metavar="SID")
    q.add_argument("archivos", nargs="+", metavar="ARCHIVO")
    q.set_defaults(func=cmd_foto_orden)
    q = comun(st.add_parser("estado", help="elegida (al final) o quitada del montaje"))
    q.add_argument("ref", metavar="REF")
    q.add_argument("estado", choices=["elegida", "quitada"])
    q.set_defaults(func=cmd_foto_estado)
    q = comun(st.add_parser("girar", help="gira 90 (derecha) o -90 (izquierda) grados"))
    q.add_argument("ref", metavar="REF")
    q.add_argument("grados", type=int, choices=[-90, 90])
    q.set_defaults(func=cmd_foto_girar)
    q = comun(st.add_parser("zoom", help="zoom de la foto: ninguno, acercar, alejar o predeterminado (el zoom lento de siempre)"))
    q.add_argument("refs_y_valor", nargs="+", metavar="REF… ninguno|acercar|alejar|predeterminado")
    q.add_argument("--pct", type=float, metavar="N", help="de 2 a 20: cuánto cambia la escala (por defecto 8)")
    q.set_defaults(func=cmd_foto_zoom)
    q = comun(st.add_parser("marcador", help="pone una nota con color en un instante de la foto (no cambia el vídeo)"))
    _opciones_marcador(q, "segundos desde que aparece la foto")
    q.set_defaults(func=cmd_foto_marcador)
    q = comun(st.add_parser("fundido-imagen", help="fundido de la foto desde y hacia negro, o encadenado con la anterior (0 a 1 s)"))
    q.add_argument("refs", nargs="+", metavar="REF")
    q.add_argument("--entrada", type=float, metavar="S")
    q.add_argument("--salida", type=float, metavar="S")
    q.add_argument("--encadenado", type=float, metavar="S", help="aparece sobre la foto anterior, en vez de desde negro")
    q.add_argument("--transicion", metavar="T", help=f"cómo entra sobre la anterior: corte (ninguna), {', '.join(encadenado.DE_FOTO)} (sin --encadenado dura {encadenado.DURA_S:g} s)")
    q.set_defaults(func=cmd_foto_fundido_imagen)
    q = comun(st.add_parser("color", help="corrección de color de una o varias fotos del mismo segmento"))
    q.add_argument("refs", nargs="+", metavar="REF")
    _opciones_color(q)
    q.set_defaults(func=cmd_foto_color)
    q = comun(st.add_parser("encuadre", help="ampliar y mover la foto, y pasar despacio de un encuadre a otro"))
    _opciones_encuadre(q)
    q.set_defaults(func=cmd_foto_encuadre)
    q = comun(st.add_parser("titulo", help="un texto sobre la foto"))
    _opciones_titulo(q)
    q.set_defaults(func=cmd_foto_titulo)
    q = comun(st.add_parser("narracion", help="una voz en off que empieza en la foto y puede seguir sobre las siguientes"))
    _opciones_narracion(q)
    q.set_defaults(func=cmd_foto_narracion)
    q = comun(st.add_parser("final", help="la foto del cierre"))
    q.add_argument("ref", metavar="REF")
    q.set_defaults(func=cmd_foto_final)
    q = comun(st.add_parser("compases", help="compases por foto de todo el segmento (≥ 1)"))
    q.add_argument("sid", metavar="SID")
    q.add_argument("n", type=int)
    q.set_defaults(func=cmd_foto_compases)

    p = sub.add_parser("segmento", help="comprobar un segmento y ajustar su música")
    st = p.add_subparsers(dest="accion", required=True, metavar="accion")
    q = comun(st.add_parser("comprobar", help="falta o sobra material, avisos y tomas"))
    q.add_argument("sid", metavar="SID")
    q.set_defaults(func=cmd_segmento_comprobar)
    q = comun(st.add_parser("material", help="los vídeos del segmento por hora de rodaje, con lo que ya se usa de cada uno"))
    q.add_argument("sid", metavar="SID")
    q.set_defaults(func=cmd_segmento_material)
    q = comun(st.add_parser("musica", help="cuánto dura la música del segmento, por compases, y su volumen a lo largo de él"))
    q.add_argument("sid", metavar="SID")
    q.add_argument("--duracion", metavar="T", help="1:30 o 90 (al compás más cercano), «clips» (lo que pida lo elegido) o «entera» (el tramo tal cual)")
    q.add_argument("--volumen", nargs="+", metavar="S:DB", help="puntos de volumen, en segundos desde que empieza la música, p. ej. 0:-6 10:0; o «ninguno»")
    q.set_defaults(func=cmd_segmento_musica)

    p = sub.add_parser("banco", help="banco de pruebas de fluidez de la Línea de tiempo (proyecto de prueba generado)")
    st = p.add_subparsers(dest="accion", required=True, metavar="accion")
    q = st.add_parser("crear", help="genera el banco en --destino desde una COPIA del proyecto (solo se lee)")
    q.add_argument("--desde", required=True, metavar="COPIA", help="carpeta montaje/ de una copia del proyecto real")
    q.add_argument("--destino", required=True, metavar="CARPETA", help="carpeta del banco (no debe existir como proyecto)")
    q.add_argument("--niveles", metavar="N0,N1,…", help=f"niveles a generar ({', '.join(banco.NIVELES)}); por defecto todos")
    q.add_argument("--proxies", choices=banco.PROXIES, default="normal",
                   help="240: enlaza también los proxies ligeros (calidad «ligera»); 540 es otro nombre de «normal»")
    q.set_defaults(func=cmd_banco_crear)

    p = comun(sub.add_parser("deshacer", help="restaura la instantánea del último lote (o de --lote)"))
    p.add_argument("--lote", help="id del lote; por defecto, el último")
    p.add_argument("--forzar", action="store_true", help="aunque alguien haya cambiado los ficheros después")
    p.set_defaults(func=cmd_deshacer)

    p = comun(sub.add_parser("rehacer", help="vuelve a poner lo último que se deshizo"))
    p.add_argument("--forzar", action="store_true", help="aunque alguien haya cambiado los ficheros después")
    p.set_defaults(func=cmd_rehacer)
    return ap


def main(argv=None):
    args = construir_parser().parse_args(argv)
    anterior = signal.signal(signal.SIGTERM, _cancelar)          # parar con kill corta también el ffmpeg en curso y borra lo que deja a medias
    try:
        return args.func(args) or 0
    except KeyboardInterrupt:
        print("montador: cancelado", file=sys.stderr)
        return 130
    except (FileExistsError, FileNotFoundError, NotADirectoryError, ValueError, RuntimeError) as e:
        print(f"montador: error: {e}", file=sys.stderr)
        return 1
    except edicion.ErrorEdicion as e:
        if getattr(args, "json", False):
            print(json.dumps({"errores": e.errores}, ensure_ascii=False))
        else:
            for linea in e.errores:
                print(linea, file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as e:
        detalle = (e.stderr or b"").decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        ultima = (detalle.strip().splitlines() or [""])[-1]
        print(f"montador: error: falló {e.cmd[0]} ({ultima or f'código {e.returncode}'})", file=sys.stderr)
        return 1
    finally:
        signal.signal(signal.SIGTERM, anterior)
    return 0


if __name__ == "__main__":
    sys.exit(main())
