# Montador de escritorio: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** una app de Ubuntu (Tauri 2) que hace todo lo que hace hoy el estudio web del montador, con la estética D1 en tema claro y oscuro, sin servidor de Python para los medios.

**Arquitectura:**
- La interfaz sigue siendo `montador/estudio_web/` y sirve a las dos casas, la web y la app, gracias a una capa de transporte.
- Rust sirve los medios (protocolo `montaje://` con Range) y gestiona el proyecto, los menús y los temas.
- La lógica sigue en el motor Python: un proceso persistente `montador rpc` que habla JSON por líneas y comparte código con el servidor HTTP.

**Tecnologías:** Tauri 2 y Rust estable (rustup), WebKitGTK 4.1 con GStreamer, Python 3.14 (`.venv` del montador), y JS/CSS sin framework.

**Diseño:** `docs/superpowers/specs/2026-12-06-app-escritorio-design.md`. Quien ejecute lee los dos.

## Restricciones globales

- Ubuntu 26.04.1 LTS, Tauri 2, Rust estable instalado con **rustup** para el usuario. Las cabeceras de desarrollo (`libwebkit2gtk-4.1-dev libgtk-3-dev librsvg2-dev libayatana-appindicator3-dev`) y el `.deb` los instala **Arturo** con `sudo apt`.
- **Nada se instala ni se descarga sin el permiso explícito de Arturo**, ni toolchain, ni crates, ni paquetes npm. La Tarea 5 lo pide como paso propio. No se añaden dependencias de Python.
- Los originales no se tocan: no se mueven, renombran, copian ni borran. `montaje://` solo sirve `proxies/`, `hojas/`, `audio/` y `vistas/`, nunca los originales.
- Los formatos de datos no cambian (`proyecto.json`, `estudio/*.json`, `catalogo.json`, `musica.json`, `frases.json`). Lo guardado en la app lo entiende `montador montar` y al revés.
- Las reglas de montaje tienen **una sola implementación**, la del motor Python. Rust y JS no componen, validan ni cuadran nada.
- Estética D1 con los tokens exactos de la tabla de §6 del diseño:
  - un solo acento (`#ff4f00` en claro, `#ff5a1a` en oscuro) que no pasa del ~3 % de la pantalla;
  - **ningún borde de color de acento**;
  - letra Nimbus Sans + JetBrains Mono, con nada por debajo de 11 px y sin mayúsculas espaciadas ni etiquetas numeradas;
  - esquinas de 2 px y escala de espaciado de 4 px.
- La línea de tiempo es el código actual (`pintarPista`, `dibujarOndaLinea`, `moverCabezalLinea`…) **sin cambios de lógica**. Solo pasan a variables los colores fijos.
- El marco D1 (contador grande, lista de segmentos, visor central) **solo va en la pestaña Línea de tiempo**.
- Commits: el plan los marca por tarea. La ejecución empieza solo cuando Arturo aprueba el plan, y esa aprobación cubre esos commits en la rama de trabajo. Nunca se hace push.

## Puntos a vigilar en la revisión

1. **Rutas con apóstrofos, espacios y tildes** (el proyecto real es `Picos de Europa 26'`). Deben funcionar en las URL `montaje://` y en los argumentos de `rpc`. Lo prueban la Tarea 5 (`resolver`) y la Tarea 6.
2. **El motor no arranca**: venv roto (como cuando el sistema pasó de Python 3.12 a 3.14) o `bin/montador` que no está. La app debe decir qué pasa, no quedarse en blanco. Lo prueba la Tarea 6.
3. **Operaciones lentas del motor** (`linea` mide la sonoridad con ffmpeg; `vista_foto` genera 1600 px) no deben bloquear las demás. `rpc` atiende en paralelo y responde fuera de orden. Lo prueba la Tarea 2.
4. **Cambios externos con la app abierta** (`montador montar`, el estudio web, un editor): se avisa y se ofrece recargar, sin pisar nada en silencio. Lo prueba la Tarea 7.
5. **El motor muere a mitad de una petición**: las llamadas pendientes reciben un error y no se cuelgan; el motor se reinicia. Lo prueba la Tarea 6.

---

### Tarea 1: la lógica de la API fuera del servidor HTTP

**Ficheros:**
- Crear: `montador/api.py`
- Modificar: `montador/estudio.py` (la clase `Estudio` pierde la lógica y delega; `Manejador` traduce rutas a operaciones)
- Test: `tests/test_api.py`

**Interfaces:**
- Produce `class Api` en `montador/api.py`:
  - `Api(d: str)` tiene los mismos atributos y métodos que hoy `Estudio`, excepto los de red: `_proyecto`, `_segmento`, `_tramo`, `_leer_estudio`, `api_proyecto`, `api_segmento`, `vista`, `guardar_segmento`, `api_catalogo`, `api_frases`, `guardar_frase`, `api_fotos`, `guardar_fotos`, `api_musica`, `elegir_tramo`, `ajustar_musica`, `api_linea` y `vista_foto`. También `cerrojo` y `cerrojo_vistas`.
  - `ErrorApi` y `NoEncontrado` pasan a `api.py`. `estudio.py` los reexporta, porque los tests los importan de ahí.
  - `Api.llamar(op: str, args: dict) -> tuple[int, dict]` es el despacho único. Cada operación va con sus argumentos y su equivalente HTTP de hoy:

| op | args | HTTP de hoy |
|---|---|---|
| `proyecto` | `{}` | `GET /api/proyecto` |
| `segmento` | `{sid}` | `GET /api/segmento/<sid>` |
| `vista` | `{sid, trozos}` | `POST /api/segmento/<sid>/vista` |
| `guardar` | `{sid, trozos}` | `POST /api/segmento/<sid>` |
| `catalogo` | `{sid}` | `GET /api/catalogo/<sid>` |
| `frases` | `{segmento}` | `GET /api/frases?segmento=` |
| `frase` | `{fid, cuerpo}` | `POST /api/frases/<fid>` |
| `fotos` | `{sid}` | `GET /api/fotos/<sid>` |
| `guardar_fotos` | `{sid, cuerpo}` | `POST /api/fotos/<sid>` |
| `musica` | `{}` | `GET /api/musica` |
| `ajustar` | `{cuerpo}` | `POST /api/musica/ajustar` |
| `tramo` | `{sid, cuerpo}` | `POST /api/musica/<sid>` |
| `linea` | `{}` | `GET /api/linea` |
| `vista_foto` | `{fid}` | `GET /vistas/<fid>.jpg` |

  - `vista_foto` devuelve `(200, {"ruta": "vistas/<fid>.jpg"})`.
  - Comprobaciones que van dentro de `llamar` (hoy están en `do_POST`): el tipo de segmento de `guardar`, `vista` y `guardar_fotos`, que exista `trozos`, y que `cuerpo` sea un objeto.
  - Errores: `ErrorApi` se convierte en `(x.estado, {"errores": [str(x)]})`, y una `op` desconocida en `(404, {"errores": ["operación desconocida: <op>"]})`.
- Consume: nada de tareas anteriores.

- [ ] **Paso 1:** escribir `tests/test_api.py`:
  - reutiliza el montaje de proyecto de `tests/test_estudio.py`: sacar `setUp` y los datos a `tests/fixtures.py` si hace falta, sin cambiar los tests existentes;
  - `test_cada_op_igual_que_http`: para cada fila de la tabla, `Api(d).llamar(op, args)` devuelve el mismo `(estado, cuerpo)` que la petición HTTP equivalente contra `Estudio` en un puerto libre;
  - `test_op_desconocida_404`;
  - `test_guardar_en_segmento_de_fotos_400`;
  - `test_vista_foto_devuelve_ruta`, con un JPEG generado por ffmpeg como en `test_vista_grande_de_una_foto`.
- [ ] **Paso 2:** `.venv/bin/python -m unittest tests.test_api`. Esperado: FAIL (`No module named montador.api`).
- [ ] **Paso 3:** crear `montador/api.py` moviendo la lógica, sin reescribirla. `Estudio.__init__` crea `self.api = Api(d)`. `Manejador._api_get`, `do_POST` y la ruta `/vistas/` llaman a `self.server.api.llamar(...)` con la `op` de la tabla. `Manejador` conserva Host, Content-Type, Content-Length, Range y el servido de ficheros.
- [ ] **Paso 4:** `.venv/bin/python -m unittest discover -s tests`. Esperado: `test_api` en verde y los demás como antes. El único fallo conocido es `test_montaje.test_rutas_con_apostrofo`, que ya fallaba antes de este plan.
- [ ] **Paso 5:** commit `refactor(estudio): la lógica de la API en montador/api.py, común a HTTP y rpc`.

### Tarea 2: `montador rpc`

**Ficheros:**
- Crear: `montador/rpc.py`
- Modificar: `montador/__main__.py` (subcomando `rpc`)
- Test: `tests/test_rpc.py`

**Interfaces:**
- Consume `Api.llamar` (Tarea 1).
- Produce el protocolo, una línea JSON UTF-8 por mensaje:
  - petición: `{"id": <int>, "op": <str>, "args": <obj>}`;
  - respuesta: `{"id": <int>, "estado": <int>, "cuerpo": <obj>}`;
  - una línea que no es JSON responde `{"id": null, "estado": 400, "cuerpo": {"errores": ["petición no válida"]}}`;
  - al arrancar, la primera línea es `{"listo": true, "version": 1}`;
  - con EOF en stdin termina con código 0 cuando acaban las peticiones en curso;
  - stdout es solo para el protocolo; los avisos van a stderr.
- Produce `rpc.servir(d: str, entrada=sys.stdin, salida=sys.stdout, hilos: int = 4) -> int`. Atiende con `ThreadPoolExecutor(hilos)` y escribe cada respuesta entera, protegida con un cerrojo, en cuanto termina, aunque sea fuera de orden.
- CLI: `montador rpc [--proyecto D]`, con la misma resolución de proyecto que `_dir_proyecto`.

- [ ] **Paso 1:** escribir `tests/test_rpc.py`, que lanza `bin/montador rpc --proyecto <tmp>` como subproceso:
  - `test_listo_primero`;
  - `test_proyecto_ida_y_vuelta`: `estado == 200` y el mismo `cuerpo` que `Api(d).llamar("proyecto", {})`;
  - `test_linea_no_json_400`;
  - `test_eof_sale_con_0`;
  - `test_respuestas_fuera_de_orden`: llamar a `servir` directamente con una `Api` cuya op `linea` tarda 0,5 s (con `mock.patch.object`). Se envían `linea` (id 1) y `proyecto` (id 2), y el id 2 llega antes.
  - `test_ruta_con_apostrofo`: proyecto en `…/Viaje 'Día 1'/montaje`, y `segmento` responde 200.
- [ ] **Paso 2:** ejecutar `tests.test_rpc`. Esperado: FAIL.
- [ ] **Paso 3:** implementar `montador/rpc.py` y el subcomando.
- [ ] **Paso 4:** ejecutar `tests.test_rpc` y `tests.test_estudio`. Esperado: en verde.
- [ ] **Paso 5:** commit `feat(rpc): motor por JSON en líneas para la app de escritorio`.

### Tarea 3: capa de transporte en la interfaz

**Ficheros:**
- Modificar: `montador/estudio_web/estudio.js` (las funciones `url`, `pedir` y la carga de audio de la línea 2244 con `fetch(url(c.audio))`)
- Test: `tests/test_estudio_js.py` (casos nuevos)

**Interfaces:**
- Produce en `estudio.js`:
  - `const EN_APP = !!(window.__TAURI__ && window.__TAURI__.core);`
  - `function rutaAOp(metodo: string, ruta: string, cuerpo?: object) -> {op: string, args: object} | null`, que es la tabla de la Tarea 1 al revés. Incluye `?segmento=` y los `decodeURIComponent` de sid y fid.
  - `pedir(metodo, ruta, cuerpo)`:
    - en la web, sin cambios (fetch);
    - en la app, `await window.__TAURI__.core.invoke("api", {op, args})`, que devuelve `{estado, cuerpo}` y se traduce al `{status, d}` de siempre;
    - si `rutaAOp` da `null`, devuelve `{status: 404, d: {errores: ["ruta desconocida"]}}`.
  - `url(ruta)`: en la web, sin cambios; en la app, `BASE_MEDIOS + ruta codificada`.
  - `BASE_MEDIOS = "montaje://localhost/"`. La Tarea 5 lo puede cambiar al plan B leyendo `window.__MONTADOR_MEDIOS__` si existe.
- Consume el nombre de las `op` de la Tarea 1.

- [ ] **Paso 1:** en `tests/test_estudio_js.py`, añadir `TestTransporte`, con un arnés que exporta `rutaAOp` y un `window.__TAURI__` falso que registra los `invoke`:
  - `rutaAOp("GET", "/api/segmento/dia%201")` da `{op: "segmento", args: {sid: "dia 1"}}`;
  - `rutaAOp("POST", "/api/segmento/dia1/vista", {trozos: []})` da `{op: "vista", args: {sid: "dia1", trozos: []}}`;
  - `rutaAOp("GET", "/api/frases?segmento=s1")` da `{op: "frases", args: {segmento: "s1"}}`;
  - `rutaAOp("POST", "/api/musica/ajustar", {cancion: "x"})` da `{op: "ajustar", args: {cuerpo: {cancion: "x"}}}`;
  - `rutaAOp("GET", "/api/nada")` da `null`;
  - en modo app, `pedir("GET", "/api/proyecto")` hace `invoke("api", {op: "proyecto", args: {}})` y devuelve `{status: 200, d: …}`;
  - en modo web, los tests actuales siguen pasando sin tocarlos.
- [ ] **Paso 2:** ejecutar `tests.test_estudio_js`. Esperado: FAIL en `TestTransporte`.
- [ ] **Paso 3:** implementar.
- [ ] **Paso 4:** `node --check montador/estudio_web/estudio.js` y `tests.test_estudio_js tests.test_estudio`. Esperado: en verde.
- [ ] **Paso 5:** commit `feat(estudio): capa de transporte web/app`.

### Tarea 4: D1 y temas claro y oscuro (web y app)

**Ficheros:**
- Modificar: `montador/estudio_web/estudio.css` (tokens, temas y colores fijos de la línea a variables), `index.html` (marco D1 de la pestaña Línea y selector de tema) y `estudio.js` (tema, contador y lista de segmentos de la Línea)
- Crear: `montador/estudio_web/fuentes/` con los `.ttf` de JetBrains Mono (OFL) y Nimbus Sans (URW, GPL con excepción de fuentes) **copiados de los que ya están instalados en el sistema** (`fc-list`), con sus licencias. Van en `@font-face` con `local()` primero. No se descarga nada.
- Test: `tests/test_estudio_js.py` (casos nuevos) y `tests/test_estudio.py` (comprobación del CSS)

**Interfaces:**
- Produce:
  - `:root[data-tema="claro"]` y `:root[data-tema="oscuro"]`, cada uno con todos los tokens de §6 del diseño, con los mismos nombres de variable que hoy usa `estudio.css` (`--fondo`, `--tarjeta`, `--texto`, `--suave`, `--borde`, `--boton`, `--acento`, `--video`, `--toma`, `--elegido`, `--estribillo`, `--frase-borde`, `--onda-tramo`, `--compas`, `--cabezal`) más los nuevos (`--papel`, `--tinta`, `--hilo`, `--hilo-f`, `--clip`, `--clip-raya`, `--corte`, `--clip-etq`, `--ui`, `--dato`);
  - `function aplicarTema(tema: "sistema"|"claro"|"oscuro") -> void`, que pone `document.documentElement.dataset.tema` (si es «sistema», según `matchMedia("(prefers-color-scheme: dark)")`, y lo sigue al cambiar), guarda en `localStorage["estudio.tema"]` y emite `tema-cambiado` para repintar la línea;
  - el selector `#tema` en la cabecera (solo en la web; en la app lo sustituye el menú de la Tarea 7).
- Marco D1 de la pestaña Línea: columna de 220 px con un contador (`#lin-contador`: minutos y segundos con `.d` y los decimales con `.f` en el acento) actualizado desde `pintarLinea`, el texto «de 6:31.6 · <segmento> · toma i de n» y la lista de segmentos (clic = `buscarLinea(s.inicio_s)`, activo con «▸»). El visor y los controles quedan en el centro y la línea `.tl` abajo, como en la maqueta `estetica-temas.html`.
- Consume las clases `.tl-*` actuales sin cambios de estructura.

- [ ] **Paso 1:** tests:
  - en `tests/test_estudio_js.py`, `TestTema`: `aplicarTema("oscuro")` pone `dataset.tema = "oscuro"` y `localStorage["estudio.tema"] = "oscuro"`; `aplicarTema("sistema")`, con un `matchMedia` falso que dice oscuro, da `"oscuro"`;
  - en `tests/test_estudio.py`, `test_css_tokens_en_los_dos_temas`: lee `estudio.css` y comprueba que cada token de la lista aparece en los dos bloques de tema;
  - `test_css_sin_colores_fijos_en_la_linea`: el bloque «la línea de tiempo, a lo editor» ya no contiene `#2a2a2e`, `#34343a` ni `#000`;
  - `test_css_sin_bordes_de_acento`: ninguna regla combina `border` con `var(--acento)`.
- [ ] **Paso 2:** ejecutar los tests. Esperado: FAIL.
- [ ] **Paso 3:** implementar tokens, temas, marco D1 de la Línea y selector. Las demás pestañas conservan su disposición y solo cambian tokens y letra. La cabecera no lleva números en las pestañas.
- [ ] **Paso 4:** tests en verde. Reiniciar el estudio web (`systemctl --user restart montaje-picos-estudio`), abrir `http://127.0.0.1:8766/#linea` en el panel del navegador y comparar con `.superpowers/brainstorm/209730-1796586782/content/estetica-temas.html`, en claro y en oscuro: marco, colores de la línea y botón de reproducir en el acento.
- [ ] **Paso 5:** commit `feat(estudio): estética D1 con temas claro y oscuro`.

### Tarea 5: toolchain, esqueleto de Tauri y prueba de reproducción

**Ficheros:**
- Crear: `app/src-tauri/Cargo.toml`, `app/src-tauri/tauri.conf.json`, `app/src-tauri/src/main.rs`, `app/src-tauri/src/medios.rs`, `app/src-tauri/capabilities/default.json` y `app/README.md`
- Modificar: `.gitignore` (`app/src-tauri/target/`)
- Test: `app/src-tauri/src/medios.rs` (`#[cfg(test)]`)

**Interfaces:**
- Produce en `medios.rs`:
  - `pub fn resolver(raiz: &Path, ruta: &str) -> Result<PathBuf, Rechazo>`: decodifica `%XX`; acepta solo `proxies/*.mp4`, `hojas/*.jpg`, `audio/*.mp3` y `vistas/*.jpg`; rechaza `..`, rutas absolutas, `\`, NUL y travesía codificada; exige que el resultado canónico quede dentro de `raiz`.
  - `pub fn rango(cabecera: Option<&str>, tam: u64) -> Result<Option<(u64, u64)>, ()>`: `bytes=a-b`, `a-` y `-n`. `Err` significa 416.
  - El protocolo `montaje` se registra con `register_asynchronous_uri_scheme_protocol`. Responde 200 o 206 con `Accept-Ranges: bytes`, 416, o 404 sin cuerpo HTML. Si falta `vistas/<fid>.jpg`, la pide antes al motor (`vista_foto`, Tarea 6). Hasta la Tarea 6 responde 404.
- `tauri.conf.json`:
  - `frontendDist: "../../montador/estudio_web"` (sin bundler);
  - `app.withGlobalTauri: true`;
  - identificador `es.arturo.montador`;
  - nombre de producto `Montador`.

- [ ] **Paso 1: pedir permiso a Arturo** (no seguir sin un «sí» explícito):
  - para instalar Rust con rustup en su usuario (`curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal`);
  - y para que Arturo ejecute `sudo apt install libwebkit2gtk-4.1-dev libgtk-3-dev librsvg2-dev libayatana-appindicator3-dev`;
  - avisar de que `cargo` descargará los crates de Tauri y de `tauri-cli` (`cargo install tauri-cli --version "^2" --locked`).
- [ ] **Paso 2:** tests de `medios.rs`:
  - `resolver` acepta `proxies/GX011137.mp4` y `hojas/fotos_01.jpg` dentro de una raíz temporal llamada `Picos de Europa 26'/montaje`;
  - rechaza `../catalogo.json`, `%2e%2e/x`, `/etc/passwd`, `proxies/../catalogo.json`, `catalogo.json`, `proxies/x.jpg` y `Videos/GX011137.MP4`;
  - `rango(Some("bytes=0-99"), 1000) == Ok(Some((0, 99)))`;
  - `rango(Some("bytes=900-"), 1000) == Ok(Some((900, 999)))`;
  - `rango(Some("bytes=-100"), 1000) == Ok(Some((900, 999)))`;
  - `rango(Some("bytes=2000-"), 1000) == Err(())`;
  - `rango(None, 1000) == Ok(None)`.
- [ ] **Paso 3:** `cargo test` en `app/src-tauri`. Esperado: FAIL y después en verde, tras implementar.
- [ ] **Paso 4: prueba de reproducción.** `cargo tauri dev` con el proyecto fijo `~/Vídeos/Picos de Europa 26'/montaje` (variable `MONTADOR_PROYECTO`) y una página de prueba temporal que:
  - reproduce `montaje://localhost/proxies/GX011147.mp4`;
  - salta a los 14 s;
  - precarga otro proxy en un segundo `<video>` y lo muestra;
  - hace `fetch` de `montaje://localhost/audio/<canción>.mp3` y lo decodifica con WebAudio.
  Resultado esperado: vídeo y audio suenan, el salto funciona y el cambio de `<video>` no deja hueco visible.
  - Si falla, se pasa al **plan B**: un servidor HTTP en Rust solo en `127.0.0.1`, puerto aleatorio, clave en la URL y mismas reglas de `resolver` y `rango`, con `window.__MONTADOR_MEDIOS__ = "http://127.0.0.1:<p>/<clave>/"`.
  - Se anota en `app/README.md` qué camino quedó y por qué.
- [ ] **Paso 5:** commit `feat(app): esqueleto Tauri y medios por montaje:// (o plan B)`, sin la página de prueba.

### Tarea 6: puente con el motor

**Ficheros:**
- Crear: `app/src-tauri/src/motor.rs` y `app/src-tauri/tests/motor_falso.py`
- Modificar: `app/src-tauri/src/main.rs` (estado, comando `api`, cierre) y `medios.rs` (pedir `vista_foto`)
- Test: `app/src-tauri/tests/motor.rs`

**Interfaces:**
- Consume el protocolo de la Tarea 2 y `resolver` de la Tarea 5.
- Produce:
  - `pub struct Motor`;
  - `Motor::arrancar(montador: &Path, proyecto: &Path) -> Result<Motor, ErrorMotor>`: lanza `<montador>/bin/montador rpc --proyecto <proyecto>` y espera `{"listo": true}` durante 15 s como mucho;
  - `pub async fn llamar(&self, op: &str, args: serde_json::Value) -> (u16, serde_json::Value)`: hace corresponder las respuestas por `id`. Si el proceso muere, las pendientes reciben `(503, {"errores": ["el motor se ha reiniciado: vuelve a intentarlo"]})`, se rearranca una vez y, si vuelve a morir, `(503, {"errores": ["el motor no arranca: <última línea de stderr>"]})`.
  - `ErrorMotor` lleva un mensaje para la persona. Si falta `bin/montador`: «no encuentro el montador en <ruta>; ajústalo en Preferencias». Si el venv falla: la última línea de stderr.
  - El comando de Tauri `#[tauri::command] async fn api(op: String, args: Value, estado: State<…>) -> Value` devuelve `{"estado": u16, "cuerpo": Value}`.
  - Al cerrar la app se cierra stdin del motor y se espera 2 s antes de matarlo.

- [ ] **Paso 1:** `tests/motor_falso.py` es un script de Python que imita el protocolo y acepta `--morir-tras N` y `--no-listo`. Tests en `tests/motor.rs`:
  - `ida_y_vuelta`;
  - `respuestas_fuera_de_orden`;
  - `muere_y_pendientes_reciben_503`;
  - `rearranca_una_vez`;
  - `sin_montador_da_mensaje_claro`;
  - `no_listo_en_15s_error`, con un tiempo de espera inyectable para que el test vaya rápido;
  - `ruta_de_proyecto_con_apostrofo`.
- [ ] **Paso 2:** `cargo test`. Esperado: FAIL y después en verde.
- [ ] **Paso 3:** conectar `medios.rs`: si `vistas/<fid>.jpg` no existe, se llama `motor.llamar("vista_foto", {fid})` antes de servirla.
- [ ] **Paso 4:** `cargo tauri dev` con el proyecto Picos y la interfaz real. Comprobar que cargan Escenas, Frases, Fotos, Música y Línea; que guardar en Escenas cambia `estudio/dia1.json` igual que el estudio web; y que el zoom de una foto genera su vista. Restaurar `dia1.json` desde la copia previa.
- [ ] **Paso 5:** commit `feat(app): puente con el motor (montador rpc)`.

### Tarea 7: proyecto, menús, temas y cambios externos

**Ficheros:**
- Crear: `app/src-tauri/src/proyecto.rs` y `app/src-tauri/src/ajustes.rs`
- Modificar: `main.rs` (menús, eventos y cierre) y `montador/estudio_web/estudio.js` (pantalla de inicio, Ctrl+1…5, barra «cambiado fuera», `hayCambiosSinGuardar()`)
- Test: `app/src-tauri/src/proyecto.rs` y `ajustes.rs` (`#[cfg(test)]`), y `tests/test_estudio_js.py`

**Interfaces:**
- Produce:
  - `ajustes.rs`:
    - `Ajustes { montador: PathBuf, recientes: Vec<PathBuf>, tema: String }` en `~/.config/montador/ajustes.json`;
    - `cargar() -> Ajustes`, que si falta el fichero o está roto devuelve los valores por defecto `~/Vídeos/montador`, `[]` y `"sistema"`;
    - `guardar(&Ajustes)`, atómico;
    - `anotar_reciente(&mut Ajustes, p)`: el último arriba, sin duplicados, 10 como mucho.
  - `proyecto.rs`: `pub fn carpeta_montaje(p: &Path) -> Option<PathBuf>`. Acepta la carpeta `montaje/` o la raíz del viaje con `montaje/proyecto.json`.
  - Menús:
    - Archivo: Abrir proyecto… (Ctrl+O), Recientes ›, Preferencias… (elige la carpeta del montador con el diálogo de carpetas; comprueba que dentro hay `bin/montador`, la guarda en `Ajustes.montador` y rearranca el motor), Salir;
    - Ver: Tema › Sistema / Claro / Oscuro (llama `aplicarTema` por `eval` o con un evento), Recargar (Ctrl+R), Pantalla completa (F11).
  - Vigilancia de `proyecto.json` y `estudio/` con el crate `notify` y una espera de 500 ms. Emite el evento `proyecto-cambiado`, y el JS muestra la barra «Han cambiado los datos fuera de la app · Recargar».
  - Cierre con cambios: en el evento de cierre, Rust pregunta a `window.hayCambiosSinGuardar()`. Si es `true`, un diálogo nativo ofrece «Guardar / Descartar / Cancelar». «Guardar» llama al guardado de la pestaña activa, que ya existe.
  - JS:
    - `function hayCambiosSinGuardar() -> boolean`, igual a `sucia(st.pestana)`;
    - Ctrl+1…5 cambia de pestaña solo si `EN_APP`;
    - la pantalla de inicio sin proyecto muestra los recientes y «Abrir proyecto…».

- [ ] **Paso 1:** tests:
  - `carpeta_montaje` acepta la raíz y `montaje/`, y rechaza una carpeta sin `proyecto.json`;
  - `anotar_reciente` deduplica, pone el último arriba y limita a 10;
  - `cargar` con un JSON roto devuelve los valores por defecto;
  - JS: `hayCambiosSinGuardar()` refleja `sucia()`, y el evento `proyecto-cambiado` muestra la barra.
- [ ] **Paso 2:** `cargo test` y `tests.test_estudio_js`. Esperado: FAIL y después en verde.
- [ ] **Paso 3:** prueba manual con `cargo tauri dev`:
  - abrir Picos con Ctrl+O y comprobar que aparece en Recientes;
  - cambiar el tema desde el menú (y comprobar que se recuerda al reabrir);
  - con la app abierta, ejecutar `montador musica ajustar …` o tocar `estudio/dia1.json` desde fuera y comprobar que aparece la barra;
  - cerrar con cambios sin guardar y comprobar que sale el diálogo.
- [ ] **Paso 4:** commit `feat(app): proyectos, menús, temas y cambios externos`.

### Tarea 8: paquete `.deb` y prueba de humo

**Ficheros:**
- Crear: `app/src-tauri/icons/` (icono sobrio en la línea de D1: una marca de tinta con el acento como cabezal; los tamaños que pide Tauri)
- Modificar: `tauri.conf.json` (`bundle.targets: ["deb"]`, categoría `AudioVideo;Video`, descripción corta en español) y `app/README.md` (cómo compilar e instalar)

- [ ] **Paso 1:** `cargo tauri build --bundles deb`. Esperado: un `.deb` en `app/src-tauri/target/release/bundle/deb/`.
- [ ] **Paso 2:** pedir a Arturo que lo instale (`sudo apt install ./Montador_*.deb`).
- [ ] **Paso 3:** prueba de humo de la app instalada:
  - abrir «Montador» desde el menú de Ubuntu;
  - abrir `Picos de Europa 26'`;
  - recorrer las cinco pestañas;
  - reproducir la Línea de tiempo, comprobando cortes, apertura sin música y fotos;
  - cambiar de tema;
  - cerrar y reabrir: vuelve al mismo proyecto y al mismo tema.
  - Comprobar también que `montador montar --baja` sigue aceptando lo guardado desde la app.
- [ ] **Paso 4:** ejecutar `.venv/bin/python -m unittest discover -s tests` y `cargo test`. Esperado: en verde, salvo el fallo previo conocido de las tarjetas.
- [ ] **Paso 5:** commit `feat(app): paquete .deb`.
