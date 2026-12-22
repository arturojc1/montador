---
name: montaje-video
description: Use when Arturo wants a video montage made from his own material (trip, event, family) — "monta un vídeo con estas carpetas", "haz un montaje del viaje", "nuevo montaje", "móntame lo de…" — or wants to continue, revise or re-render an existing montage project (a folder with montaje/proyecto.json), or asks how the montage studio works.
---

# Montaje de vídeo

Arturo pasa una o varias carpetas con vídeos, fotos y audio, y recibe un montaje con música que ha decidido él. Claude lo cataloga, hace la lluvia de ideas con él, prepara la propuesta en el **estudio** (una página local) y se encarga de toda la parte técnica con la caja de herramientas **montador**. Trabaja en baja resolución hasta que Arturo da el visto bueno.

## Lo que manda sobre todo lo demás
1. **Arturo decide el contenido, tú la técnica.** La estructura, el título, el tono, las escenas, las frases, las fotos y la música las decide él: en la lluvia de ideas y en el estudio. Ni la prisa ni un «confío en ti» te dejan saltarte esas dos fases. Cuando hay prisa, se acortan, pero no desaparecen (ver «Con prisa»).
2. **Nada en alta sin un «sí, renderiza» explícito** que llegue después de que haya visto la versión en baja. `montador final` exige `--confirmado`, y solo lo pasas con ese sí. Vale para **cualquier perfil** (1080 o 4K) y **cualquier alcance** (todo, un segmento o un tramo): cada exportación pide su propio sí, y un «sí» a una no cubre otra distinta.
3. **Los originales no se tocan:** ni se mueven, ni se renombran, ni se copian, ni se borran.
4. **No instales ni descargues nada sin permiso.** Eso incluye modelos de voz (solo el Cohere Transcribe de la caché) y canciones.
5. **Las versiones se llaman «<Título> vN»**, en `Vídeos/Montajes/<Título>/`. Nunca «(anterior)» y nunca se sobrescribe.
6. **No digas que has escuchado la música o el audio.** El ritmo y el estribillo los confirma Arturo de oído cuando salen marcados `revisar`.
7. Antes de agrupar por días, **confírmale el desfase de los relojes** que proponga el catálogo. No sigas con un valor por defecto «si no dice nada».

## Herramientas
- La caja de herramientas está en `/home/arturojc/Vídeos/montador/`. El CLI se lanza con `bin/montador` (abajo `montador`) y corre en el `.venv` del montador (lo sobrescribe `MONTADOR_PYTHON`). La skill vive en el repo, en `skill/montaje-video/`; `~/.claude/skills/montaje-video` es un enlace a ella.
- Arturo tiene una guía en `docs/GUIA.md`. El diseño está en `docs/*-diseno.md`.
- Los comandos se lanzan desde la carpeta `montaje/` del proyecto, o con `--proyecto D`.

| Paso | Comando |
|---|---|
| Crear el proyecto | `montador nuevo "<Título>" <carpeta>... --destino <raíz del viaje> --musica <carpeta de música>...` |
| Catalogar | `montador catalogar` (con voces) o `montador catalogar --sin-voces` |
| Analizar la música | `montador musica analizar`, `musica ajustar "<canción>" --bpm/--fase/--estribillo/--tiempos`, `musica metronomo "<canción>"` |
| Propuesta | `montador proponer [--rehacer SEG]` |
| Estudio | `montador estudio [--puerto 8766]`. Se abre la URL que imprime, en el navegador. |
| Baja | `montador montar --baja`: segmentos y montaje a 540p en `previas/` |
| Final | `montador final --confirmado [--perfil 4k\|1080] [--segmento ID \| --desde S --hasta S] [--extras a,b,…]`, solo tras el «sí, renderiza» |

## Fases y dónde paras
**1. Entrada.**
- Mira todas las carpetas que te pasa, con `ls -R` y ffprobe si hace falta.
- El proyecto va en la **raíz del viaje** (`--destino`) y lleva **todas** las carpetas de material, no solo un día.
- Pregúntale el **título** del vídeo y la carpeta de música, si no te los ha dado. No deduzcas el título del nombre de una carpeta.

**2. Catálogo.**
- Lanza `catalogar`. Con voces tarda: díselo antes de lanzarlo (en el procesador, entre 10 y 20 segundos por cada minuto de vídeo). Si tiene prisa, ofrece `--sin-voces`.
- **Abre las hojas de contacto (`hojas/`) y escribe tú** `descripcion`, `momentos` («m:ss – texto»), `calidad` y `etiquetas` en `catalogo.json`. Nunca inventes una descripción sin haber mirado la hoja.
- Lanza `musica analizar`.
- **Para y enséñale:**
  - un resumen: días, horas de material y lo más destacado;
  - lo raro: corruptos, duplicados, entradas «Sin día»;
  - los desfases de reloj propuestos, para que los confirme;
  - las canciones marcadas `revisar`, con su metrónomo para comprobarlas de oído.
- Cuando confirme un desfase, escríbelo en `desfases` de `proyecto.json` con el grupo que muestra el catálogo (por ejemplo «Ana/GoPro» si hay varias carpetas) y vuelve a lanzar `catalogar`. El desfase solo mueve las fechas de EXIF y de los metadatos: las que salen del nombre del fichero (por ejemplo `VID_20261111_153000`) no se mueven. Avísale si eso deja un grupo descuadrado.

**3. Hilo narrativo** (lluvia de ideas, con una pregunta cada vez).
- Pregúntale de qué va el vídeo, para quién es, cuánto dura, en qué partes se divide y qué tono quiere.
- Hazle propuestas concretas que pueda corregir: por ejemplo, un segmento por día, una canción para cada uno y las fotos al final.
- Con lo que decida, escribe los `segmentos` de `proyecto.json`. Cada uno lleva `id`, `tipo` (`clips` o `fotos`), `titulo`, `dias` o `archivos`, `cancion`, `excluidos` y `duracion_s` (la que haya pedido Arturo; sin ella, un segmento de clips dura 60 s).
- **Para:** Arturo aprueba la estructura.

**4. Propuesta en el estudio.**
- Lanza `proponer` y después `estudio`. Pásale la URL y explícale las pestañas:
  - **Escenas:** elegir, descartar, ajustar y anclar trozos. El contador avisa de si falta o sobra.
  - **Frases:** escuchar, elegir, descartar y recortar.
  - **Fotos:** elegir, ordenar y marcar la del cierre.
  - **Música:** la canción y el tramo, con la onda ajustada al compás; Mayúsculas + clic marca el estribillo.
- **Para hasta que diga «listo»**, de un segmento o de todos.
- Si un trozo guardado deja de encontrarse porque una carpeta nueva trae un fichero con el mismo nombre, díselo y que lo vuelva a elegir en el estudio.
- Con lo guardado, comprueba los avisos de falta o sobra antes de montar. Si algo no cabe, díselo: no rellenes ni recortes a escondidas.

**5. Montaje en baja.**
- Lanza `montar --baja`. Mira las hojas de `previas/`, comprueba las duraciones y los avisos, y pásale los vídeos 540p de cada segmento y el montaje completo. Los de cada segmento terminan con la transición horneada (fundido a negro y negro después, salvo con «corte»): para ver las transiciones, el montaje completo.
- Itera en el estudio hasta que te dé el visto bueno.
- Al pedirle el sí, dile qué saldría: perfil, alcance y las salidas nuevas (máster 4K, copia 1080p, capítulos y miniaturas) además de las de siempre.

**6. Final.**
- Solo tras el «sí, renderiza»: `final --confirmado`. Ese sí debe nombrar lo que se va a hacer (perfil y alcance); si pide otro perfil o alcance, otro sí.
- Opciones: `--perfil 4k|1080` (por defecto 1080), `--segmento ID` o `--desde S --hasta S` (segundos de la Línea; no se combinan), `--extras` entre `copia1080,capitulos,miniaturas,movil,previa,mlt` (`--extras ""` = ninguno). Por defecto, sin `--perfil` ni `--extras`: previa, móvil y `.mlt`. Con `--perfil 4k` sin `--extras`: `copia1080,capitulos,miniaturas`. Un `--extras` explícito sustituye a esos valores. `copia1080` se ignora con 1080 y `capitulos` en un parcial (con aviso).
- **Lánzala siempre con tope de memoria**, porque la CLI no lo lleva (la app sí): `systemd-run --user --scope -p MemoryMax=<~60 % de la RAM> -p MemorySwapMax=0 -p OOMPolicy=continue nice -n 10 montador final --confirmado …`. Si ffmpeg muere sin memoria, dilo y propón 1080p.
- Antes de lanzar un 4K, avisa de que tarda unas 3-4 veces más que el 1080p y de que ocupa unos 30 MB por segundo de vídeo en disco.
- Dale las rutas de `Vídeos/Montajes/<Título>/`: el máster (`<Título> vN.mp4`, 1080p o 2160p), y según lo pedido la copia 1080p, la previsualización a 540p, el móvil (720p), el `.mlt` de Shotcut, los capítulos y las cuatro miniaturas. En un parcial los nombres llevan el sufijo del segmento o del tramo.
- Si se para por un pico de más de −1 dBTP, cuéntaselo.

## Con prisa
- Junta las preguntas en un solo mensaje: título, estructura propuesta con un segmento por día y una canción para cada uno, desfases y canciones dudosas. Espera la respuesta.
- Lanza `catalogar --sin-voces` si no hay tiempo para transcribir.
- Ofrécele revisar en el estudio solo lo esencial (la música y quitar las tomas que no quiera) y montar en baja enseguida.
- Lo que **no** cambia: él aprueba la estructura y dice «listo» en el estudio antes de montar. La alta va solo con «sí, renderiza», sea cual sea el perfil o el alcance.

## Errores típicos
| Tentación | Lo correcto |
|---|---|
| «Por la prisa, me salto la lluvia de ideas y monto la propuesta automática» | Una sola pregunta con una estructura propuesta, y esperar el sí. |
| «Si no me dice nada, sigo con el desfase o la estructura por defecto» | Esperar su confirmación: decide sobre el contenido. |
| `montador nuevo` con la carpeta de un día | La raíz del viaje y todas las carpetas de material. |
| Poner de título el nombre de una carpeta | Preguntar el título. |
| Escribir descripciones sin abrir las hojas | Abrir cada hoja de contacto antes de describir. |
| «La baja ya está bien, hago la final» | Esperar el «sí, renderiza». |
| «Me pidió la final en 1080, así que el 4K o un tramo también vale» | Cada perfil y cada alcance pide su propio «sí, renderiza». |
| Lanzar `catalogar` con voces sin avisar | Avisar de que puede tardar mucho, o usar `--sin-voces`. |
