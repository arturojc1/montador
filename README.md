# Montador

Montajes de vídeo de viajes y recuerdos a partir de carpetas de material: vídeos, fotos y canciones. El montador
cataloga el material, propone un montaje ajustado al compás de la música y lo renderiza con ffmpeg. Tú decides
el contenido (escenas, frases, fotos y música) en el **estudio** o en la **app de escritorio**.

Los originales nunca se tocan. Todo lo que se genera va a una carpeta `montaje/` dentro de la carpeta del viaje.

## Qué hay aquí

| Carpeta | Qué es |
|---|---|
| `montador/` | El motor en Python: catálogo, análisis de música, propuesta, render y la edición por órdenes |
| `montador/estudio_web/` | La interfaz (HTML, CSS y JS sin dependencias), compartida por el estudio web y la app |
| `montador/claude/linea.md` | Las instrucciones del Claude de la app |
| `app/` | La app de escritorio para Ubuntu (Tauri 2, Rust): ver [`app/README.md`](app/README.md) |
| `bin/montador` | El lanzador de la línea de órdenes |
| `skill/montaje-video/` | La skill de Claude que guía el proceso; se instala con `ln -s "$PWD/skill/montaje-video" ~/.claude/skills/` |
| `docs/` | La [guía de uso](docs/GUIA.md), y los diseños y planes de cada parte |
| `tests/` | Tests de Python y de la interfaz (con Node) |

## Requisitos

- Linux (probado en Ubuntu), **Python 3.12 o posterior** y **ffmpeg** (con `ffprobe`).
- Un entorno virtual en `.venv/` con `numpy`:

  ```sh
  python3 -m venv .venv
  .venv/bin/pip install numpy onnxruntime      # onnxruntime: solo para aislar la voz
  ```

- Para transcribir las voces (opcional), Cohere Transcribe 2.0 Nano en la caché de Hugging Face y un Python con PyTorch,
  torchaudio y una versión de Transformers que lo admita. Montador usa el de `MONTADOR_PYTHON_VOCES`; si no está puesta,
  `.venv-voces/` y, si no existe, el entorno de Bardia (`~/Documentos/Bardia/.venv-cohere-gpu`). Va en la tarjeta gráfica
  si hay 1,3 GB libres y, si no, en el procesador, que pide 4,5 GB de memoria libre.

  `bin/montador` usa ese `.venv`. Con `MONTADOR_PYTHON` se le puede indicar otro Python.
- Para la app de escritorio: Rust, `tauri-cli` 2 y las librerías de WebKitGTK y GStreamer (ver
  [`app/README.md`](app/README.md)).
- Para el panel de Claude de la app: el CLI `claude` con la sesión iniciada (`claude auth login`).

## Cómo se usa

Lo normal es pedírselo a Claude con la skill `montaje-video`: él lanza las órdenes y tú decides en el estudio. La
[guía](docs/GUIA.md) explica el proceso paso a paso. A mano, las órdenes se lanzan desde la carpeta `montaje/` del
proyecto (o con `--proyecto`):

| Paso | Orden |
|---|---|
| Crear el proyecto | `bin/montador nuevo "<Título>" <carpetas de material>… --destino <carpeta del viaje> --musica <carpeta>` |
| Catalogar | `bin/montador catalogar` (o `--sin-voces`, sin transcribir) |
| Analizar la música | `bin/montador musica analizar` |
| Propuesta automática | `bin/montador proponer` |
| Estudio web | `bin/montador estudio` (abre un servidor en `127.0.0.1`) |
| Versión en baja | `bin/montador montar --baja` (540p, en `previas/`) |
| Guardar un fotograma en 4K | `bin/montador fotograma S` (el segundo de la Línea; en `Montajes/<Título>/Fotogramas/`) |
| Versión final | `bin/montador final --confirmado` (1080p, 540p, móvil y `.mlt` de Shotcut); con `--perfil 4k\|1080\|sonido` (`sonido`: solo el audio, en `.m4a`), `--segmento ID` o `--desde S --hasta S` (un segmento o un tramo, en segundos de la Línea) y `--extras copia1080,capitulos,miniaturas,movil,previa,mlt,subtitulos` y `--volumen normal\|youtube\|tv` (ver la [guía](docs/GUIA.md#opciones-de-exportación)). Por la CLI no hay tope de memoria: ver la nota de abajo |

Un 4K gasta bastante memoria: la app lanza la final con un tope (ver [app/README.md](app/README.md)); por la CLI, lánzala
tú igual, con `systemd-run --user --scope -p MemoryMax=<~60 % de la RAM> -p MemorySwapMax=0 -p OOMPolicy=continue nice -n 10 bin/montador final --confirmado …`.

`bin/montador --help` lista todas, también las de edición (`linea`, `trozo`, `segmento`, `foto`, `deshacer` y `rehacer`), que son las
que usa el Claude de la app. Para el material que ya está grabado: `segmento material SID` lista los vídeos del segmento con sus
rangos, `trozo nuevo SID ARCHIVO --entrada S (--salida S | --duracion S | --compases N) [--tras REF | --inicio]` añade un trozo y
`trozo sustituir REF --por REF2` (o `--por ARCHIVO --entrada S`) cambia un clip por otro; `trozo mover … --elegir` además pasa lo movido a elegido.

El botón **Material** de la Línea abre una franja con el material: los vídeos del segmento que suena, con lo ya usado y un buscador;
se arrastran a un hueco entre clips (insertar) o sobre un clip (sustituir) y con un clip elegido se pueden probar las alternativas
(ver la [guía](docs/GUIA.md#material)).

Al elegir uno de esos vídeos se ve entero bajo el visor, con asas para marcar el fragmento, y en el inspector salen sus fragmentos
(estado, voz, sitio y nota). Cada clip tiene en el inspector una sección **«Efectos»**:
sonido (mudo, ambiente o voz), zoom, fundidos de imagen a negro y transición con el anterior (las fotos, lo mismo menos el sonido). Por la línea de órdenes:

```sh
bin/montador trozo sonido REF… mudo|ambiente|voz [--nivel-db N]        # −30 a 0 dB respecto a la música (−12)
bin/montador trozo zoom REF… ninguno|acercar|alejar [--pct N]          # 2 a 20 % (8)
bin/montador trozo fundido-imagen REF… [--entrada S] [--salida S] [--encadenado S] [--transicion T]   # 0 a 1 s; 0 lo quita
bin/montador foto zoom REF… ninguno|acercar|alejar|predeterminado [--pct N]
bin/montador foto fundido-imagen REF… [--entrada S] [--salida S] [--encadenado S] [--transicion T]
bin/montador trozo color REF… [--exposicion N] [--contraste N] … [--look cine] [--un-color azul giro=20] [--por-tonos saturacion "…"] [--parpadeo N] | --auto | --igualar REF2 | --quitar
bin/montador foto color REF… (igual que trozo color)
bin/montador trozo audio REF… [--graves-hz HZ] [--ruido N] … | --preset aislar|voz|viento|ambiente | --quitar
bin/montador trozo optica REF… [--estabilizar N] [--lente N] | --quitar            # de 0 a 100
bin/montador trozo velocidad REF… --a N [--rango] [--lenta fluida|mezcla]   # de 0.25 a 8; con --rango cambia la duración
bin/montador trozo volumen-puntos REF… --puntos S:DB…|ninguno          # el sonido del clip, a lo largo de él
bin/montador segmento musica SID [--duracion 1:30|clips|entera] [--volumen S:DB…|ninguno]   # la canción, a medida y por compases
bin/montador trozo color REF… --zona degradado y=30 exposicion=-0.6    # ajusta solo una parte: circulo, rectangulo o degradado
bin/montador trozo color REF… --zona circulo x=60 y=40 pixelar=70     # tapa una cara o una matrícula (o desenfoque=70)
bin/montador trozo color REF… [--neblina N] [--claridad N] [--resplandor N]
bin/montador trozo rampa REF… acelera|frena|lento_en_medio|rapido_en_medio|congela|atras|vaiven|ninguna [--cantidad N] [--en PCT]
bin/montador trozo encuadre REF… [--escala N] [--x N] [--y N] [--giro N] [--fondo negro|difuminado|llenar] [--hasta-escala N] … [--vertical N] | --quitar
bin/montador foto encuadre REF… (igual que trozo encuadre)
bin/montador trozo encuadre REF --seguir X Y [--tam PCT] [--desde S] | --sin-seguir   # el encuadre va detrás de algo
bin/montador trozo seguir REF [--zona N] [--desde S] [--quieta]       # la zona de color sigue a lo que tiene dentro
bin/montador trozo recuadro REF… --archivo A [--entrada S] [--posicion P] [--tam PCT] … | --quitar   # imagen dentro de imagen
bin/montador trozo narracion REF --archivo A [--desde S] [--entrada S] [--dura S] [--volumen DB] [--musica DB] [--limpiar on|off] | --quitar
bin/montador foto narracion REF (igual que trozo narracion)
bin/montador trozo titulo REF… --texto "Día 1\nLa Farfada" [--estilo grande|cine|rotulo|sencillo] [--posicion P] … | --quitar
bin/montador trozo titulo REF… --movimiento fundido|sube|lado|crece|corte   # cómo aparece
bin/montador foto titulo REF… (igual que trozo titulo)
bin/montador trozo frase ID --texto T                                 # corrige lo que se dice (los subtítulos)
bin/montador linea --subtitulos on|off                                # los subtítulos sobre la imagen
bin/montador linea [--musica DB] [--voz DB] [--ambiente DB]           # el nivel de cada pista en todo el montaje
bin/montador linea --bandas 2.39|2.35|2.2|2|1.85|ninguna              # bandas negras de cine
bin/montador trozo color montaje [--look cine] [--temperatura N] … | --quitar   # el color de todo el montaje, encima del de cada clip
bin/montador trozo silencios REF [--pausa S]                          # quita las pausas de la apertura
bin/montador trozo deslizar REF… --s S                                # otra parte del vídeo, sin cambiar duración ni sitio
bin/montador trozo rodar REF_A REF_B --compases N                     # mueve el corte entre dos clips seguidos
bin/montador revelar ARCHIVO… --perfil slog3|gplog2|hlg|lut:NOMBRE|ninguno [--ev N]   # vídeo logarítmico o HDR; sin --perfil, lo que hay
bin/montador trozo marcador REF --en S [--texto T] [--color C] | --quitar   # una nota en un instante (foto marcador, igual)
bin/montador version lista | guardar NOMBRE | volver ID | renombrar ID NOMBRE | borrar ID   # copias con nombre del montaje
bin/montador aspecto [--guardar NOMBRE --de REF]                      # correcciones de color para todos los proyectos
bin/montador lut [FICHERO.cube…]                                      # añade LUT al proyecto; sin ficheros, las lista
```

La corrección de color, de sonido y óptica (secciones **«Color»**, **«Mejorar el sonido»** y **«Estabilizar y objetivo»** del inspector) se reproduce desde copias ya
corregidas del proxy, en `.cache/corregidos/` (hasta 2 GB; se pueden borrar: se rehacen), y se exporta sobre el original. Los
clips mudos se reproducen de una copia sin pista de sonido (`*.mudo.mp4`, junto a la suya; también se rehacen): el mismo vídeo, y gasta mucho menos. Lo que cuesta medir de cada fichero
(la sonoridad de la música, las proporciones de las fotos) se guarda en `~/.cache/montador/medidas.json`, que también se puede borrar. La
lista de funciones de edición, con lo hecho y lo pendiente, está en
[docs/investigacion/2026-12-23-funciones-de-resolve.md](docs/investigacion/2026-12-23-funciones-de-resolve.md).

`REF` es `<segmento>/<archivo>@<entrada>` en un trozo y `<segmento>/<archivo>` en una foto.

`bin/montador banco crear --desde <copia de montaje/> --destino <carpeta>` genera un proyecto de prueba para medir la
fluidez de la Línea; la app lo mide con `MONTADOR_BANCO` puesto (ver [tools/banco/LEEME.md](tools/banco/LEEME.md)).

## App de escritorio

`app/` es una app de escritorio con la misma interfaz que el estudio web, más:

- una línea de tiempo con zonas redimensionables, para ver el montaje y reproducirlo sin renderizar, y **editable
  directamente**: recortas una toma arrastrando su borde (con imán al compás), reordenas arrastrando, y el
  inspector del lateral izquierdo ajusta voz, volumen, estado y comentarios; todo se guarda solo y se deshace
  y se rehace (botones ↶ ↷, con Ctrl+Z, Ctrl+Mayús+Z y Ctrl+Y);
- **Exportar ▾** en la cabecera: la previa (540p) o **Exportar…**, un diálogo con el perfil (4K, 1080p o solo el sonido), qué exportar (todo, un segmento o lo que hay entre las marcas) y los extras (copia 1080p, capítulos de YouTube, miniaturas, móvil, previa, Shotcut y subtítulos aparte) y el volumen (como sale, para YouTube o para televisión), en segundo plano y con
  prioridad baja, con barra de progreso y **Cancelar** (una previa cancelada no deja nada; una final a medias avisa
  de lo que haya quedado, sin borrar). Con una tarea en marcha las nuevas se ponen en cola (hasta 8) y arrancan
  solas; al pulsar la barra se abre el registro de la compilación (pasos, avisos, tiempo y memoria) con la cola;
- **Ver › Calidad de previsualización**: «Normal» o «Ligera». La ligera reproduce proxies de 426×240 (los crea la
  primera vez que se elige, en segundo plano), que ocupan en disco el 60 % de los normales (79,5 MB frente a
  132,9 MB en Picos de Europa; se espera que carguen menos al equipo y se salten más rápido, pero no está medido). El
  estudio web tiene el mismo ajuste como selector en la barra de la línea, pero allí «Ligera» usa los que ya
  existan y no los genera (lo indica cuando faltan; se crean desde la app o con `montador proxies --ligeros`);
- un **panel de Claude**: seleccionas trozos en la línea de tiempo y le pides cambios («acórtalas», «quítales el
  sonido», «pon esta después de la tienda»). Claude (Sonnet) los aplica con las órdenes del montador, aislado de
  todo lo demás, y cada encargo se puede deshacer;
- la misma conversación en una terminal, con las mismas restricciones.

Va con tu suscripción de Claude: nunca usa claves de API. Cómo compilarla, instalarla y cómo funciona el
aislamiento está en [`app/README.md`](app/README.md).

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -t .     # Python y la interfaz (los de la interfaz piden node)
cd app/src-tauri && cargo test                     # la app
```

Tienen que pasar todos: no hay fallos conocidos.
