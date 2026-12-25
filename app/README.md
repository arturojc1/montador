# Montador — app de escritorio

Envoltorio de Tauri 2 para el estudio de montaje. La interfaz es la misma del estudio web
(`montador/estudio_web`, sin bundler, que enlaza `estudio.css` y `estudio.js` con rutas relativas para que
carguen igual en `tauri://localhost/`); el núcleo en Rust sirve los medios y habla con el motor Python
(`montador rpc`). Abrir proyectos llega en una tarea siguiente.

## Requisitos

- Rust (rustup) y `tauri-cli` 2: `cargo install tauri-cli --version "^2" --locked`.
- En Linux: `libwebkit2gtk-4.1-dev libgtk-3-dev librsvg2-dev libayatana-appindicator3-dev`, y GStreamer con
  `gstreamer1.0-libav`, `-good` y `-bad` (WebKitGTK reproduce h264/aac con él).

## Compilar e instalar el `.deb`

```sh
export PATH="$HOME/.cargo/bin:$PATH"
cd app/src-tauri
cargo tauri build --bundles deb
```

El paquete queda en `app/src-tauri/target/release/bundle/deb/Montador_<versión>_amd64.deb`. Se instala con

```sh
bin/instalar-app
```

El script dice en una línea qué va a hacer («instalar», «actualizar de la 0.1.0 a la 0.2.0» o «reinstalar»), pide la
contraseña y termina con «Listo» o con la ruta del registro si algo falla. Cada versión que se publica sube el número de
`tauri.conf.json` y `Cargo.toml`, para que la actualización se distinga de una reinstalación.

(`apt` trae solas las dependencias: WebKitGTK 4.1, GTK 3 y los plugins de GStreamer.) «Montador» aparece en el
menú, en Sonido y vídeo.

**Primera vez:** la app necesita una carpeta del montador cuyo `bin/montador` tenga el subcomando `rpc` **y** un
Python que funcione (su `.venv/bin/python` o `MONTADOR_PYTHON`). Una vez fusionada esta rama en
`~/Vídeos/montador` (que tiene `.venv`), vale la carpeta por defecto sin tocar nada. Antes de fusionar, el
worktree `montador-app` no tiene `.venv`: si Preferencias apunta ahí, `bin/montador` cae a un Python sin numpy y
el motor no arranca. Hasta entonces, desde una terminal:

```sh
MONTADOR_RAIZ="$HOME/Vídeos/montador-app" MONTADOR_PYTHON="$HOME/Vídeos/montador/.venv/bin/python" montador-app
```

Después, Abrir proyecto y elige la carpeta `montaje/` del vídeo. Al arrancar, la app reabre el último proyecto
(si ya no existe, muestra la pantalla de inicio con los recientes).

El icono (`app/icono/generar.py`, solo numpy) se regenera con
`.venv/bin/python app/icono/generar.py app/icono/icono.png` y `cargo tauri icon ../icono/icono.png` desde
`app/src-tauri`; después se borran los tamaños de Android, iOS y Windows que no usa el `.deb`.

## Uso

```sh
cd app/src-tauri
cargo test                       # medios.rs, navegacion.rs y tests/motor.rs (con un motor falso; pide python3)
MONTADOR_PROYECTO="$HOME/Vídeos/Picos de Europa 26'/montaje" cargo tauri dev
```

Para desarrollo, `MONTADOR_PROYECTO` abre esa carpeta `montaje/` al arrancar (manda sobre el último proyecto, y esa sesión no guarda ajustes ni recientes) y
`MONTADOR_RAIZ` manda sobre la carpeta del montador de Preferencias, sin guardarla (por defecto, la de los
ajustes). `bin/montador` elige el Python (`MONTADOR_PYTHON`, si no `.venv/bin/python` de su carpeta).

`MONTADOR_BANCO` activa el modo banco de fluidez sobre un proyecto de `montador banco crear`: la Línea se mide sola y,
mientras la variable está puesta, la app no anota recientes ni escribe `ajustes.json` (ver
[tools/banco/LEEME.md](../tools/banco/LEEME.md)).

## Panel de Claude

El panel de Claude deja pedir cambios en lenguaje normal: se seleccionan tomas en la línea, se escribe el encargo
(«acórtalas a 2 s», «quítales el sonido», «pon esta después de la tienda») y Claude lo **aplica directamente**,
sin pedir confirmación; la línea se recarga con el resultado. Si no gusta, el botón **Deshacer** del encargo (o ↶) vuelve al estado
anterior al encargo, y ↷ (Ctrl+Mayús+Z, Ctrl+Y) lo vuelve a poner; Claude se entera de ambos en el siguiente encargo.

La onda de la música que dibuja la Línea sale de `audio/<f>.picos` (mínimo y máximo por trozo de audio), que se genera
al analizar la música o al abrir la Línea; si falta, la Línea dibuja la energía.

- **Aislamiento.** La app lanza el `claude` instalado (Sonnet) con `--tools Bash` y permisos cerrados
  (`--permission-mode dontAsk`): solo se autorizan `montador linea`, `montador trozo`, `montador segmento`,
  `montador foto`, `montador deshacer` y `montador rehacer`; cualquier otra orden se deniega. Verificado con el `claude` real (2.1.309): `cat /etc/hostname`,
  `ls ~` y `ls /etc` fueron denegados por el sistema de permisos («Permission to use Bash has been denied…») y no
  hay herramienta Read, Glob ni Grep (la sesión solo tiene `Bash`). Sin MCP, sin plugins y sin skills; no puede
  renderizar, borrar ni leer nada fuera de eso. El entorno del hijo lleva `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` y
  `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1`: sin ellos, la sesión veía el `CLAUDE.md` de una carpeta superior y la memoria
  automática de `~/.claude/projects/…`.
- **Sesión de Claude, nunca claves de API.** Usa el inicio de sesión de tu cuenta de Claude. Las variables de
  entorno con claves o desvíos de facturación (`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`,
  `CLAUDE_CODE_USE_BEDROCK`/`VERTEX`/`FOUNDRY`… y similares) se quitan del entorno del proceso hijo, así que nunca se
  factura por API.
- **Tope de pasos.** Cada encargo puede hacer 25 acciones (llamadas a herramientas) como máximo; al superarlo, la
  app corta el proceso. Se cambia en Archivo › Pasos de Claude por encargo (10, 25, 50, 100 o 200) y se guarda en
  `~/.config/montador/ajustes.json` (`pasos_claude`).
- **Binario.** Por defecto, el `claude` del `PATH` o `~/.local/bin/claude`; se cambia en Archivo › Binario de
  Claude… (`claude` en los ajustes).
- **Primera vez.** Hace falta iniciar sesión una vez en una terminal: `claude auth login`. Sin sesión, el panel
  avisa de que Claude no ha iniciado sesión.
- La conversación de cada proyecto se recuerda (`sesiones_claude` en los ajustes).
- **Conversación en terminal.** El botón «Terminal» del panel (o Archivo › Abrir conversación en terminal) abre
  esa misma conversación en la terminal del sistema, con las mismas restricciones y el mismo entorno; lo que se
  edite desde ahí sale como cambio externo en el estudio. No se abre mientras hay un encargo en curso. Si `claude`
  acaba con error, la ventana espera a Intro en vez de cerrarse. Ojo: al abrir la terminal la conversación se da por
  empezada (`--resume` la próxima vez); si esa ventana se cierra antes de que `claude` llegue a crearla, el siguiente
  encargo del panel lo detecta, empieza una conversación nueva y lo dice en el panel («la anterior ya no existe»).

## Compilar, edición directa y calidad de previsualización

- **Compilar ▾** (solo en la app): lanza `bin/montador` en segundo plano con `nice` (`src/tareas.rs`; una tarea a la
  vez, el resto en cola) y manda a la página `tarea-progreso` y `tarea-fin` (`{tipo, ok, resultado | error, incompleta?}`). La
  previa se escribe en un temporal y se mueve al acabar, así que cancelarla no deja nada. En la final, el 1080p y
  cada salida se mueven al terminar cada una; cancelar entre medias puede dejar una versión incompleta, que se
  avisa y no se borra. «Exportar…» abre un diálogo (perfil, alcance y extras; recuerda perfil y extras) y Rust valida las opciones y las muestra en la confirmación nativa. La carpeta de las versiones finales es `Montajes/` o `$MONTADOR_MONTAJES`.
- **Cola de compilación.** Con una tarea en curso, una previa o una final no dan error: se encolan (como mucho 8,
  `MAX_COLA`; la novena da «cola llena») y arrancan solas, de una en una y en orden, al acabar la anterior. La
  final se confirma al encolarla (el diálogo nativo avisa de cuántas tareas hay por delante), no al arrancar. Una
  previa ya esperando vale para otra que llegue: no se duplica. Los ligeros no se encolan: con una tarea en curso
  dan «ya hay una tarea en curso», y mientras corren tampoco se encola la previa ni la final (ni se pregunta). La
  página recibe `tarea-cola` (`{cola: [{id, tipo, texto}]}`) cada vez que la cola cambia; `cola_de_tareas` la
  devuelve al cargar y `quitar_de_cola(id)` quita una (`false` si ya había arrancado). Cambiar de proyecto o de
  montador, o cerrar la app, vacía la cola antes de cancelar la tarea en curso, para que no arranque nada en el
  proyecto que se deja.
- **Registro de la compilación.** El motor añade a los eventos de `--progreso` `mensaje` (una línea de texto: los
  avisos y el «Terminado en …» final) y `memoria` (`{usada, tope}`, la memoria `anon` del grupo y su tope, cada 2 s
  como mucho). La barra de Compilar es ahora un botón que despliega un panel con la cabecera (transcurrido, tiempo
  que queda y memoria), las líneas con su hora y la cola con un botón para quitar cada tarea; se recuerda si estaba
  abierto. Al acabar la tarea se queda disponible «Ver registro» con el de la última.
- **Tope de memoria:** la previa y la final se lanzan con `systemd-run --user --scope -p MemoryMax=<60 % de la RAM>
  -p MemorySwapMax=0 -p OOMPolicy=continue nice -n 10 …` (`tope_de_memoria`, en `src/tareas.rs`), para que un render
  que se dispare no deje el equipo colgado. Antes se prueba una vez que `systemd-run --user --scope` funciona (si
  no hay bus de usuario, se lanza sin tope y con `nice`). `OOMPolicy=continue` evita que systemd mate todo el ámbito,
  de modo que el montador llega a contar el fallo: si ffmpeg muere con SIGKILL (-9), el error es «La exportación se
  ha quedado sin memoria; prueba con 1080p o cierra otras aplicaciones» (`sin_memoria` en la línea final de
  `--progreso`). La CLI a mano no lleva tope: se pone igual, a mano (ver el README).
- **Edición directa:** recortar y reordenar tomas en la línea llaman a las operaciones `editar` y `deshacer` de la
  API (las mismas que usa Claude), y todo cambio se puede deshacer.
- **Cajón de material (0.6.0):** la operación `material {sid}` da los vídeos del segmento con sus rangos, y `editar` admite
  las acciones `nuevo` y `sustituir`. Arrastrar una ficha a un hueco o sobre un clip, y «Usar aquí» tras «Probar», las usan
  (sustituir; insertar con `nuevo`, o con `mover` y `elegir` si hay un trozo propuesto: un solo lote). Los gestos usan `pointer` events y no el arrastrar y
  soltar de HTML, que en WebKitGTK es poco fiable.
- **Visor «Fragmento» y efectos (0.7.0):** el cajón de material edita el trozo del vídeo elegido (asas, estado, voz, orden,
  comentario, «Añadir al montaje») con las mismas operaciones `editar`. El inspector tiene «Efectos» (sonido mudo, ambiente o
  voz; zoom; fundidos de imagen a negro), con las acciones `sonido`, `zoom`, `fundido_imagen`, `foto_zoom` y
  `foto_fundido_imagen`; el panel de Claude las usa con `montador trozo`/`foto`. La Línea los aproxima al reproducir y en pausa
  (`transform` y un velo negro; las constantes de JS se comparan en un test con las de Python); el render es la referencia.
- **Calidad de previsualización** (Ver ›): `calidad_previa` en los ajustes, `"normal"` o `"ligera"`; el menú manda
  el evento `calidad-previa` a la página. Los proxies ligeros (426×240, `crf 30`, sin B-frames, un keyframe cada
  12 fotogramas) están en `.cache/proxies-240/` y se generan al elegir «Ligera» (comando `generar_ligeros`, eventos
  `tarea-*` con `tipo: "ligeros"`); mientras faltan se usa el normal de cada toma. El servidor de medios los sirve
  como `proxies-240/<nombre>.mp4`. Cambiar la calidad en plena reproducción no corta el clip que suena: se aplica
  al siguiente. Ocupan ~60 % de los normales (en Picos: 79,5 MB frente a 132,9 MB); la mejora de fluidez al saltar no
  está medida. El estudio web no los genera: usa los que existan y avisa cuando faltan.

- **Clips mudos**: WebKit descodifica y sincroniza la pista de sonido aunque el `<video>` esté callado. Los clips que no suenan salen de su
  `<nombre>.mudo.mp4` (op `mudas`, `proxies.py`), el mismo vídeo sin pista; la página las pide en pausa (`corPedirMudas`) y hasta entonces usa
  la de siempre. Un clip al que se le pone sonido cambia al momento a su fichero con pista.
- **Repintado**: sonando y lejos de un corte, `pintarLinea` se salta uno de cada dos fotogramas de la pantalla (`sobraPintar`).

## Motor: `src/motor.rs`

- Al abrir un proyecto se lanza `<montador>/bin/montador rpc --proyecto <montaje>` a la vez que se prepara la ventana (`Puente::precalentar`);
  si no, lo hace la primera llamada a `invoke("api", {op, args})`, que
  espera su `{"listo": true}` 15 s como mucho; el comando devuelve siempre `{estado, cuerpo}`.
- Las respuestas se emparejan por `id` (el motor contesta en paralelo y fuera de orden).
- Si el motor muere, lo pendiente recibe 503 «el motor se ha reiniciado: vuelve a intentarlo» y la llamada
  siguiente lo rearranca una vez; si ese arranque falla, 503 «el motor no arranca: <última línea de stderr> Comprueba la carpeta del montador en Archivo › Preferencias.» (la misma pista acompaña al error del primer arranque).
- Al cerrar la app se cierra stdin del motor (acaba lo que tenga en curso y sale) y a los 2 s se mata.
- Una vista que falta (`vistas/<fid>.jpg`) la pide el servidor de medios al motor (`vista_foto`) antes de servirla.

## Navegación

La ventana solo navega por `tauri://localhost` (y, en desarrollo, el servidor de `cargo tauri dev`): la clave de
los medios va en la página y no debe llegar a una de fuera (`src/navegacion.rs`).

## Medios: plan B (servidor local), no `montaje://`

Los proxies, hojas, audio y vistas los sirve `src/medios.rs` con un servidor HTTP mínimo en Rust:

- solo escucha en `127.0.0.1`, con un puerto que elige el sistema;
- la URL lleva una clave aleatoria de 128 bits (`http://127.0.0.1:<puerto>/<clave>/proxies/…`) y se exige
  `Host: 127.0.0.1:<puerto>` (contra el rebinding de DNS);
- mismas reglas que el servidor web: `resolver` (solo `proxies/*.mp4`, `proxies-240/*.mp4` —los ligeros, que están en
  `.cache/proxies-240/`—, `hojas/*.jpg`, `audio/*.mp3`,
  `vistas/*.jpg`, nada de `..`, rutas absolutas, `\`, NUL ni travesía codificada, y el resultado canónico
  dentro de su propia carpeta) y `rango` (200, 206 con `Accept-Ranges: bytes`, 416; los errores, 404 sin cuerpo);
- 30 s de espera de lectura y de escritura por conexión, 32 conexiones a la vez como mucho (las de más se
  cierran) y, si `accept` falla, una pausa de 50 ms;
- la página recibe la base en `window.__MONTADOR_MEDIOS__` con un script de inicio, antes de que corra
  `estudio.js`, cuyo `url()` la lee en cada llamada.

### Por qué

La prueba de reproducción (6-12-2026, WebKitGTK 4.1 con GStreamer, Tauri 2.13, proyecto Picos de Europa ’26)
probó primero el protocolo propio `montaje://` registrado con `register_asynchronous_uri_scheme_protocol`:

| Prueba | `montaje://` | servidor local |
|---|---|---|
| `<video>` `proxies/GX011147.mp4` | `error` MediaError 4 (`MEDIA_ERR_SRC_NOT_SUPPORTED`) a los 2 ms; `play()` → `NotSupportedError` | `canplay` en 250 ms, 768×432, suena |
| salto a 14 s | — | `seeked` en 54 ms; a los 800 ms va por 14,81 s |
| segundo `<video>` precargado y cambio | `error` 4 | `readyState` 4 antes del cambio; primer cuadro a los 18 ms |
| `fetch` + `decodeAudioData` (Moncrieff, 3 MB) | bien: 200, 188,08 s, 2 canales, 44,1 kHz | igual, 32 ms |
| hoja `<img>`, 404 de vista que falta, `Range` con `fetch` | bien | bien |

Con `montaje://`, WebKit solo hacía una petición de sondeo (`Range: bytes=0-1445`, que el protocolo contestaba
con 206) y después rechazaba el vídeo: WebKitGTK solo deja pasar a GStreamer los esquemas de su lista
(`WEBKIT_GST_ALLOWED_URI_PROTOCOLS`) y GStreamer no tiene ningún elemento que lea un esquema propio. Añadir
`montaje` a esa lista no cambió nada (mismo error 4). Tauri lo resuelve para su `asset://` con un plugin de
GStreamer que lee los ficheros por su cuenta, saltándose el ámbito del protocolo; no sirve para `montaje://`
ni queremos esa puerta. El audio y las imágenes sí iban por `montaje://`, pero dos caminos para los medios
complicaban `url()` sin ganancia: todo va por el servidor local.

Con el servidor local, WebKit pidió los proxies enteros (200; son de 2-7 MB) y los `fetch` con `Range`
recibieron 206. Los mismos resultados salieron con `cargo tauri dev` (página en `http://127.0.0.1:1430`) y con
el binario de release (página en `tauri://localhost`): el salto, 49 ms; el cambio de `<video>`, 23 ms.
