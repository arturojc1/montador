# Compilar desde la app y control directo en la línea de tiempo: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Compilar la previa y la final desde la app. Recortar y reordenar clips arrastrando. Inspector editable.
Calidad de previsualización «Ligera». Todo sin perder fluidez en ordenadores modestos.

**Architecture:**
- Las ediciones del ratón y del inspector pasan por `montador/edicion.py`, mediante una operación nueva de la
  API, `editar`, igual que las de Claude: validación, lotes y deshacer comunes.
- La compilación y la generación de proxies ligeros son procesos aparte de `bin/montador`, con prioridad baja.
  Los lanza un módulo nuevo de la app, `tareas.rs`, que retransmite su progreso a la página.
- La interfaz nueva va en ficheros JS propios, cargados por `index.html`.

**Tech Stack:**
- Python 3.14: unittest y ffmpeg.
- Rust con Tauri 2, sobre WebKitGTK y GStreamer.
- JS sin dependencias. Los tests de JS corren en Node, con el arnés de `tests/test_estudio_js.py`.

**Spec:** `docs/superpowers/specs/2026-12-08-control-edicion-design.md`. Sus secciones «Decisiones técnicas» y
«Añadidos de Arturo (08-12, segunda ronda)» mandan sobre el resto.

**Orden de ejecución:** 1, 8, 12, 2, 3, 9, 4, 10, 5, 11, 6, 7. *(La Tarea 12 y los cambios de la Tarea 6 cubren la tercera ronda.)* Las tareas 8 a 11 cubren la segunda ronda y se
intercalan donde las necesitan las demás.

## Global Constraints

- **Idioma:** todo en español (nombres, comentarios, commits e interfaz).
- **Sin color de acento en bordes ni contornos:** usar los tokens de `estudio.css`.
- **Pruebas con datos reales:** sobre una copia del `montaje/` en el scratchpad, nunca sobre el proyecto real.
- **Ediciones:** solo a través de `edicion.py`, nunca escribiendo `estudio/*.json` desde la página.
- **Final:** únicamente con `--confirmado`, y en la app solo tras aceptar el diálogo con el texto del diseño.
- **Prioridad de los procesos:** compilar y generar proxies se lanzan con `nice -n 10 ionice -c 3`.
- **Una tarea de fondo a la vez:** una compilación o una generación de proxies.
- **Fluidez durante un arrastre:**
  - en cada `pointermove`, solo repintar la capa del fantasma, con `requestAnimationFrame` y coalescido;
  - ninguna llamada a la API hasta soltar;
  - cero decodificaciones de vídeo nuevas para miniaturas, que salen de las hojas de contacto.
- **Proxies ligeros:** 426×240, `-crf 30`, `-bf 0`, `-g 12`, en `.cache/proxies-240/<mismo nombre>.mp4`.
- **Tests:**
  - Python: `.venv/bin/python -m unittest discover -s tests`. Son fallos conocidos y ajenos
    `test_rutas_con_apostrofo` y dos errores de `test_voces`.
  - Rust: `~/.cargo/bin/cargo test` en `app/src-tauri`.
  - JS: `node --check` de cada fichero.

## Review Focus

1. Arrastrar un borde más allá del principio o del final del fichero original: se detiene en el límite y no
   manda una duración imposible (Tarea 5).
2. Soltar un recorte que el motor rechaza: el clip vuelve a su sitio, sale el mensaje y no queda lote (Tareas 1
   y 5).
3. Cancelar una compilación a media final: no se borra nada y la app dice qué salidas quedaron (Tareas 2 y 3).
4. Cambiar de proyecto o cerrar la app con una compilación en curso: se pregunta, y si se acepta se cancela sin
   procesos huérfanos (Tarea 3).
5. Un guardado automático rechazado mientras se sigue editando: el cambio no se pierde, se ve «No guardado:
   <motivo>» y se reintenta en el siguiente cambio, sin diálogos (Tarea 9).
6. Elegir «Ligera» con los proxies ligeros a medias: cada toma usa el que exista, sin pantallazos en negro
   (Tareas 2 y 7).

---

### Task 1: operaciones `editar` y `deshacer` en la API

**Files:**
- Modify:
  - `montador/api.py` (`_despachar`)
  - `montador/estudio.py` (rutas POST y su lista de documentación)
  - `montador/estudio_web/estudio.js` (`rutaAOp`)
  - `app/src-tauri/src/puente.rs` (`OPS_QUE_ESCRIBEN`)
- Test:
  - `tests/test_api.py`
  - `tests/test_estudio.py`
  - `tests/test_estudio_js.py`

**Interfaces:**
- Produces:
  - op `editar` con
    `args = {accion: "ajustar"|"mover"|"voz"|"estado"|"ancla"|"comentario", refs: [str], …}`. Según la acción
    lleva `entrada|salida|duracion|anclar`, `tras|inicio|en_su_hora`, `on`, `estado`, `ancla` o `texto`.
    - Devuelve `200 {lote, cambios:[{ref_antes, ref, campos}], avisos}`.
    - Si `ErrorEdicion` falla, devuelve `400 {errores}`.
  - op `deshacer` con `args = {lote?: str, forzar?: bool}`.
    - Devuelve `200 {lote, ficheros, pisados}`.
    - Si hace falta forzar, devuelve `409 {errores, necesita_forzar: true}`.
  - op `previa_al_dia`, que devuelve `200 {al_dia: bool, previa: str|null}`. Compara el `mtime` más reciente de
    `estudio/*.json` y `proyecto.json` con el de la previa más reciente en `previas/`.
  - rutas HTTP: `POST /api/editar`, `POST /api/deshacer` y `GET /api/previa`, que `rutaAOp` traduce a esas tres
    ops.
  - `OPS_QUE_ESCRIBEN` añade `"editar"` y `"deshacer"`.

- [ ] **Step 1: Tests que fallan:**
  - `test_api.TestEditar`:
    - `test_ajustar_devuelve_ref_nueva`
    - `test_error_de_compases_es_400_sin_lote`: con una duración que no cabe, `estado == 400` y no se crea
      ningún lote nuevo en `.cache/deshacer/`.
    - `test_mover_y_voz`
    - `test_accion_desconocida_400`
    - `test_deshacer_409_si_pisado`
    - `test_previa_al_dia`: `False` sin previas; `True` tras crear un fichero en `previas/` más nuevo;
      `False` tras tocar `estudio/x.json`.
  - JS: `test_rutaAOp_editar_deshacer_previa`.
- [ ] **Step 2:** Ejecutar `.venv/bin/python -m unittest tests.test_api tests.test_estudio_js` y comprobar que
  falla.
- [ ] **Step 3: Implementar.** `api.py` importa `edicion` dentro de la función, para evitar el import circular.
  Además:
  - En `puente.rs`, el array pasa a `[&str; 7]`.
  - Un test de Rust comprueba que `editar` está en `OPS_QUE_ESCRIBEN`.
- [ ] **Step 4:** Ejecutar las suites de Python y `cargo test`, y comprobar que pasan.
- [ ] **Step 5: Commit** `feat(api): operaciones editar, deshacer y previa_al_dia`.

### Task 2: progreso de `montar` y `final`, y `proxies --ligeros`

**Files:**
- Modify:
  - `montador/render.py` (`ffmpeg`)
  - `montador/montaje.py` (`montar`, `final`)
  - `montador/__main__.py` (`--progreso` y la orden `proxies`)
  - `montador/api.py` (`api_linea`: `proxy_ligero` por toma)
- Create: `montador/proxies.py`
- Test: `tests/test_montaje.py`, `tests/test_proxies.py`

**Interfaces:**
- Produces:
  - `render.ffmpeg(args, que, progreso=None)`: si se le pasa `progreso`, un callable `(hecho_s: float) -> None`,
    añade `-progress pipe:1 -nostats` y lee `out_time_us`.
  - `montar(d, baja=True, progreso=None)` y `final(d, confirmado=False, …, progreso=None)`: `progreso` es un
    callable `(evento: dict) -> None`. Los eventos son:
    - `{"paso":"segmento","i":k,"n":n,"id":sid}`
    - `{"paso":"unir"}`
    - `{"paso":"previa"}`, `{"paso":"movil"}` y `{"paso":"mlt"}` (solo en la final)
    - `{"hecho_s":x,"total_s":y}` dentro de cada paso
  - CLI `montador montar --baja --progreso` y `montador final --confirmado --progreso`:
    - una línea JSON por evento en stdout;
    - al final, `{"resultado": <lo que devuelven hoy>}`, o `{"error": "<mensaje>"}` con código de salida 1;
    - si la final se queda a medias, la línea de error lleva también `"incompleta": <texto de aviso_final_incompleto>`.
  - `proxies.ligeros(d, progreso=None) -> {"hechos": int, "saltados": int, "fallos": [str]}` crea los que faltan
    o son más viejos que su original. CLI: `montador proxies --ligeros [--progreso]`.
  - `proxies.ruta_ligero(d, entrada_catalogo) -> str|None` da la ruta relativa si el ligero existe y está al
    día.
  - `api_linea`: cada toma lleva `proxy_ligero` (ruta relativa o `null`).

- [ ] **Step 1: Tests que fallan:**
  - `test_montaje`:
    - `test_progreso_montar_pasos`: con el proyecto de fixtures, los eventos incluyen un `segmento` por segmento,
      `unir` y algún `hecho_s`.
    - `test_cli_progreso_ultima_linea_resultado`
  - `test_proxies`:
    - `test_ligeros_crea_240p`: ffprobe da 426×240.
    - `test_ligeros_no_rehace`
    - `test_ruta_ligero_viejo_es_none`
    - `test_api_linea_proxy_ligero`
- [ ] **Step 2:** Ejecutar los tests y comprobar que fallan.
- [ ] **Step 3: Implementar.** Dos puntos:
  - `total_s` del paso es la duración que ya se conoce del segmento o del montaje.
  - Los proxies ligeros se hacen con `_escala(426, 240)`, `-c:v libx264 -preset veryfast -crf 30 -bf 0 -g 12`
    y audio AAC de 64k.
- [ ] **Step 4:** Ejecutar la suite de Python y comprobar que pasa.
- [ ] **Step 5: Commit** `feat(montaje): progreso de montar y final; proxies ligeros`.

### Task 3: tareas de fondo en la app (`tareas.rs`) y calidad en los ajustes

**Files:**
- Create: `app/src-tauri/src/tareas.rs`, `app/src-tauri/tests/tareas.rs` y un `bin/montador` falso
  (`tests/montador_falso.py`) que emite progreso.
- Modify:
  - `app/src-tauri/src/main.rs`: comandos, menú Ver, `abrir_carpeta` y confirmación al cerrar o cambiar de
    proyecto.
  - `app/src-tauri/src/ajustes.rs`: `calidad_previa`.
  - `app/src-tauri/src/lib.rs`
  - `app/src-tauri/src/puente.rs`: el gancho de cambio de proyecto, como el de `claude.rs`.

**Interfaces:**
- Consumes: la CLI de la Tarea 2.
- Produces:
  - comandos `compilar(tipo: "previa"|"final")` y `generar_ligeros()`. Error `"ya hay una tarea en curso"` si
    hay una en marcha.
  - comandos `cancelar_tarea()`, `tarea_en_curso() -> Option<String>` y `abrir_carpeta(ruta)`. Este último lanza
    `xdg-open` y solo acepta rutas dentro del proyecto abierto o de su `Montajes/`.
  - eventos `tarea-progreso`, con `{tipo, evento}`, y `tarea-fin`, con
    `{tipo, ok, resultado|error, incompleta?}`.
  - `Ajustes.calidad_previa: String`, por defecto `"normal"`. Menú Ver › «Calidad de previsualización» con
    Normal y Ligera, que guarda el ajuste y emite el evento `calidad-previa` con el valor. Además,
    `estado_app` incluye `calidad_previa`.
  - Lanzamiento: `nice -n 10 ionice -c 3 <montador>/bin/montador montar --baja --progreso`, o
    `final --confirmado --progreso`, o `proxies --ligeros --progreso`. Va con `cwd=<montaje>`, en su propio
    grupo de procesos y sin las variables de `claude::ENTORNO_QUITADO`.
  - Cancelar envía TERM al grupo y, a los 3 s, KILL. Luego espera al proceso para no dejar zombis.
  - Al cerrar la app o cambiar de proyecto con una tarea en curso, un diálogo nativo pregunta «Hay una
    compilación en curso: ¿cancelarla y salir?». Con Sí se cancela y se sigue; con No, se queda donde está.

- [ ] **Step 1: Tests que fallan** en `tests/tareas.rs`, con el montador falso:
  - `progreso_y_fin_ok`
  - `una_a_la_vez`
  - `cancelar_mata_el_grupo`: el falso deja un nieto `sleep`, y tras cancelar no queda ninguno.
  - `error_con_incompleta`
  - `lanza_con_nice_y_ionice`: comprueba los argumentos con una función pura `orden_tarea`.

  En `ajustes.rs`, añadir `calidad_por_defecto_y_guardada`.
- [ ] **Step 2:** Ejecutar `cargo test` y comprobar que falla.
- [ ] **Step 3: Implementar.** Seguir los patrones de `claude.rs`: `process_group(0)`, un hilo lector de stdout
  y `Emisor`.
- [ ] **Step 4:** Ejecutar `cargo test` y comprobar que pasa.
- [ ] **Step 5: Commit** `feat(app): compilar y generar proxies en segundo plano; calidad de previsualización`.

### Task 4: la interfaz de Compilar

**Files:**
- Create: `montador/estudio_web/compilar.js`
- Modify:
  - `montador/estudio_web/index.html`: botón en la cabecera, barra de progreso y aviso de fin.
  - `montador/estudio_web/estudio.css`
- Test: `tests/test_estudio_js.py` (`TestCompilar`)

**Interfaces:**
- Consumes: los comandos y eventos de la Tarea 3, y `GET /api/previa` de la Tarea 1.
- Produces:
  - `instalarCompilar()`, que solo hace algo si `EN_APP`.
  - En la cabecera, un botón «Compilar ▾» con «Previa (540p)» y «Final…».

- [ ] **Step 1: Tests que fallan** (en `TestCompilar`):
  - `test_oculto_en_web`
  - `test_previa_invoca_compilar`
  - `test_final_pide_confirmacion`: con `confirm` que devuelve false no se llama a `invoke`. El texto incluye
    «Vas a renderizar la versión final (1080p, móvil y Shotcut) en Montajes/<Título>/». Si `al_dia` es false,
    también «No has visto una previa con los últimos cambios.».
  - `test_progreso_pinta_barra`: «Compilando: segmento 2 de 4 · 38 %».
  - `test_fin_ok_muestra_abrir_carpeta`
  - `test_fin_error_muestra_mensaje_e_incompleta`
  - `test_cancelar`
  - `test_boton_desactivado_en_curso`
- [ ] **Step 2:** Ejecutar los tests y comprobar que fallan.
- [ ] **Step 3: Implementar.** La barra de progreso:
  - va en la cabecera, sin borde de acento;
  - su relleno usa `--elegido`;
  - el porcentaje es `hecho_s/total_s` del paso, combinado con `i/n`.
- [ ] **Step 4:** Ejecutar los tests y `node --check`, y comprobar que pasan.
- [ ] **Step 5: Commit** `feat(estudio): compilar desde la app`.

### Task 5: recortar y reordenar arrastrando; Deshacer común

**Files:**
- Create: `montador/estudio_web/edicion_linea.js`
- Modify:
  - `montador/estudio_web/estudio.js`: enganches en el `pointerdown` del lienzo (~2616), la capa del fantasma
    y la recarga que mantiene la selección.
  - `montador/estudio_web/index.html`: «Deshacer» en la barra de la línea; el panel de Claude deja de tener el
    suyo.
  - `montador/estudio_web/estudio.css`
- Test: `tests/test_estudio_js.py` (`TestEdicionLinea`)

**Interfaces:**
- Consumes: `POST /api/editar` y `POST /api/deshacer` (Tarea 1). Del JS actual:
  - los pulsos (`tCompasDe`, `MARGEN_2C`, `compasesDe`);
  - `L.items` y `contextoSeleccion`, para sacar la ref;
  - `limpiarSeleccion` y `seleccionar`.
- Produces:
  - `duracionImanada(item, durDeseada_s, sinIman) -> {dur_s, compases}`
  - `limitesRecorte(item) -> {min_s, max_s}`, donde `min_s` es un compás y `max_s` sale de la duración del
    original.
  - `huecoDestino(x_px) -> {sid, trasRef|null}|null`, que da `null` fuera del segmento del clip arrastrado.
  - `deshacerUltimo()`, compartido por el botón y Ctrl+Z.

- [ ] **Step 1: Tests que fallan** (en `TestEdicionLinea`):
  - `test_iman_a_compases`: 4,2 s pasa a 2 compases en un tramo de 120 bpm en 4/4, es decir `≈ 4,0 + MARGEN_2C`.
  - `test_mayus_sin_iman`
  - `test_limites_original`: no baja de un compás y no pasa del final del fichero.
  - `test_soltar_borde_derecho_llama_ajustar_anclar_inicio`
  - `test_soltar_borde_izquierdo_anclar_fin`
  - `test_rechazo_vuelve_y_avisa`: con un 400 aparece el mensaje en la barra de estado y no se recarga.
  - `test_pointermove_no_llama_api`: 50 `pointermove` dan 0 llamadas a `invoke` o `fetch`, y como mucho 1
    repintado por fotograma.
  - `test_arrastre_menor_6px_es_clic`
  - `test_mover_al_hueco`: llama a `mover` con `tras` igual a la ref anterior, o con `inicio` si va el primero.
  - `test_mover_varios_en_orden`
  - `test_hueco_fuera_de_segmento_es_null`
  - `test_ctrl_z_deshace_salvo_en_campo`
  - `test_seleccion_sigue_ref_nueva_tras_recarga`
- [ ] **Step 2:** Ejecutar los tests y comprobar que fallan.
- [ ] **Step 3: Implementar.** Indicaciones:
  - El fantasma va en una capa `<canvas>` o en un `div` absoluto encima del lienzo.
  - El cursor es `ew-resize` en los 6 px de cada borde.
  - La etiqueta dice «3 compases · 4,6 s».
  - La línea de inserción usa `--hilo-f`.
- [ ] **Step 4:** Ejecutar los tests y `node --check`, y comprobar que pasan.
- [ ] **Step 5: Commit** `feat(estudio): recortar y reordenar en la línea de tiempo; deshacer común`.

### Task 6: el inspector (en el lateral izquierdo, en lugar del contador)

> **Tercera ronda, manda sobre lo de abajo:**
> - El inspector sustituye a `#lin-contador` en lo alto de `.lin-lateral`, y el tiempo pasa a la fila de
>   controles del visor.
> - No hay pestañas «Inspector | Claude»: la columna derecha es solo Claude. Se quitan
>   `test_pestanas_inspector_claude_en_app` y `test_solo_inspector_en_web`.
> - Se añaden los controles de la Tarea 12: volumen (−30 a 0 dB, con «Silencio»), «Música bajo el clip»
>   (Normal, Más baja o Sin bajar), fundidos de entrada y salida (0 a 1 s) y «Ver en Escenas».
> - La vista previa aplica volumen, ducking y fundidos con `video.volume` y rampas en el JS.
> - Tests nuevos:
>   - `test_inspector_en_lugar_del_contador`
>   - `test_tiempo_en_controles_del_visor`
>   - `test_volumen_llama_editar_y_aplica_al_video`
>   - `test_volumen_a_400ms`
>   - `test_duck_y_fundidos`
>   - `test_varios_volumen_a_todos`
>   - `test_ver_en_escenas`


**Files:**
- Create: `montador/estudio_web/inspector.js`
- Modify:
  - `montador/estudio_web/index.html`: la columna derecha de `#p-linea` pasa a tener las pestañas
    «Inspector | Claude»; en la web, solo «Inspector».
  - `montador/estudio_web/estudio.css`
  - `montador/estudio_web/estudio.js`: avisar al inspector cuando cambia la selección o llega una recarga.
- Test: `tests/test_estudio_js.py` (`TestInspector`)

**Interfaces:**
- Consumes: `POST /api/editar` y `deshacerUltimo` (Tareas 1 y 5), y `L.seleccion`.
- Produces: `pintarInspector()`, que se llama solo cuando cambia la selección o se recarga la línea. Con una foto
  seleccionada muestra sus acciones (quitar, girar, cierre) y «compases por foto» del segmento. Usa las acciones
  de fotos de la Tarea 8.

- [ ] **Step 1: Tests que fallan** (en `TestInspector`):
  - `test_sin_seleccion_ayuda`
  - `test_un_clip_campos`: muestra archivo, descripción, entrada, salida, duración, duración en el montaje,
    sonido, estado, ancla, posición y comentario.
  - `test_miniatura_de_hoja`: es un `img` con la hoja de contacto, sin ningún `<video>` nuevo.
  - `test_intro_aplica_esc_restaura`
  - `test_sonido_llama_editar_voz`
  - `test_volver_a_su_hora`
  - `test_varios_acciones_comunes`
  - `test_foto_acciones`
  - `test_pestanas_inspector_claude_en_app`
  - `test_solo_inspector_en_web`
  - `test_no_repinta_en_pointermove`
- [ ] **Step 2:** Ejecutar los tests y comprobar que fallan.
- [ ] **Step 3: Implementar.** Seguir los estilos de formulario que ya hay, sin bordes de acento.
- [ ] **Step 4:** Ejecutar los tests y comprobar que pasan.
- [ ] **Step 5: Commit** `feat(estudio): inspector del clip`.

### Task 7: calidad «Ligera» en el reproductor, prueba real y paquete

**Files:**
- Modify:
  - `montador/estudio_web/estudio.js`: `cargarEn` elige `proxy_ligero` según la calidad.
  - `montador/estudio_web/index.html`: en la web, un selector de calidad en la barra de la línea.
  - `app/README.md` y `README.md`: compilar, edición directa y calidad.
- Test: `tests/test_estudio_js.py` (`TestCalidad`)

**Interfaces:**
- Consumes:
  - el evento `calidad-previa` y `estado_app.calidad_previa` (Tarea 3);
  - `proxy_ligero` (Tarea 2);
  - `generar_ligeros` (Tarea 3).

- [ ] **Step 1: Tests que fallan** (en `TestCalidad`):
  - `test_ligera_usa_proxy_ligero`
  - `test_ligera_sin_ligero_usa_normal`
  - `test_cambiar_calidad_no_corta_la_reproduccion`: el clip actual sigue; el cambio se aplica al siguiente.
  - `test_elegir_ligera_sin_ligeros_lanza_generar`
  - `test_web_guarda_en_localStorage`
- [ ] **Step 2:** Ejecutar los tests y comprobar que fallan.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4:** Ejecutar las suites completas de Python, Rust y JS.
- [ ] **Step 5: Prueba real** con `cargo tauri dev` y `MONTADOR_PROYECTO` apuntando a una copia en el
  scratchpad:
  - generar los ligeros y medir el disco que ocupan, en MB, frente a los normales;
  - reproducir 30 s con «Ligera» y anotar los cambios de toma, sin seeks en el vídeo de delante (instrumentación
    temporal que luego se quita);
  - compilar la previa;
  - cancelar una final a medias;
  - recortar y reordenar un clip y deshacerlo.

  Todo va al informe con números.
- [ ] **Step 6:** Ejecutar `cargo tauri build --bundles deb`, sin instalar.
- [ ] **Step 7: Commit** `feat(estudio): calidad ligera en el reproductor; documentación`.

### Task 8: ediciones de fotos y un lote en cada guardado

**Files:**
- Modify: `montador/edicion.py`, `montador/api.py` (`_despachar`: lote alrededor de `guardar`, `guardar_fotos`,
  `frase`, `tramo` y `ajustar`; acciones de fotos en `editar`) y `montador/__main__.py` (`trozo` acepta refs de foto
  donde tenga sentido; orden `foto`).
- Modify: `montador/claude/linea.md`: las refs de foto `<sid>/<archivo>` y las órdenes de fotos.
- Test: `tests/test_edicion.py`, `tests/test_api.py`, `tests/test_cli_edicion.py`

**Interfaces:**
- Produces:
  - `edicion.fotos_ordenar(d, sid, archivos: list[str])`
  - `edicion.foto_estado(d, sid, archivo, elegida: bool)`
  - `edicion.foto_girar(d, sid, archivo, grados: int)`, con `grados` en {-90, 90}, acumulando sobre `giro`
    módulo 360.
  - `edicion.foto_final(d, sid, archivo)`
  - `edicion.fotos_compases(d, sid, n: int)`, con n ≥ 1.

  Todas devuelven la misma forma que las de clips (`{lote, cambios, avisos}`). Hacen la instantánea de
  `estudio/<sid>.json` y validan con la misma vista que `guardar_fotos`.
  - `edicion.con_lote(d, ficheros: list[str], fn) -> resultado de fn`: el envoltorio que usan los guardados de
    las pestañas. Si `fn` falla, no queda lote.
  - Acciones de `editar` para fotos: `"fotos_orden"`, `"foto_estado"`, `"foto_giro"`, `"foto_final"` y
    `"fotos_compases"`.
  - En la CLI, `montador foto {orden,estado,girar,final,compases}` con `--json`, que entra en `allowedTools` por
    el patrón nuevo `Bash(montador foto:*)`. Añadirlo a `argumentos_de` en `claude.rs`, con su test literal.

- [ ] **Step 1: Tests que fallan:**
  - `test_edicion.TestFotos`:
    - `test_ordenar_y_deshacer`
    - `test_girar_acumula`
    - `test_final_unica`
    - `test_compases_minimo_1`
    - `test_foto_inexistente_error`
  - `test_api`:
    - `test_guardar_crea_lote_y_se_deshace`
    - `test_guardar_rechazado_sin_lote`
    - `test_editar_fotos_orden`
  - `test_cli_edicion.test_foto_girar_json`
  - En Rust, el test literal de argumentos actualizado con `Bash(montador foto:*)`.
- [ ] **Step 2:** Ejecutar los tests y comprobar que fallan.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4:** Ejecutar las suites de Python y de `cargo test`, y comprobar que pasan.
- [ ] **Step 5: Commit** `feat(edicion): ediciones de fotos y deshacer para todos los guardados`.

### Task 9: guardado automático en todas las pestañas

**Files:**
- Modify:
  - `montador/estudio_web/estudio.js`: Escenas, Frases, Fotos y Música.
  - `montador/estudio_web/index.html`: se quitan `#esc-guardar`, `#fra-guardar`, `#fot-guardar`,
    `#mus-guardar` y los «Guardar límites» por frase.
  - `montador/estudio_web/estudio.css`
- Test: `tests/test_estudio_js.py` (`TestGuardadoAutomatico`; se adaptan los tests que pulsaban los botones)

**Interfaces:**
- Consumes: los lotes en cada guardado (Tarea 8).
- Produces:
  - `programarGuardado(pestana, inmediato=false)`: guarda a los 400 ms del último cambio, o al momento si
    `inmediato`, y como mucho un guardado en vuelo por pestaña. Si llega otro cambio mientras hay uno en vuelo,
    se guarda después.
  - Estado visible por pestaña en su barra: «Guardado», «Guardando…» o «No guardado: <motivo>». Va en texto
    `--suave`, o en `--frase-texto` cuando hay error, sin borde.
  - `resolverCambiosAntesDeEnviar` desaparece: el envío a Claude solo espera a los guardados en vuelo.

- [ ] **Step 1: Tests que fallan:**
  - `test_clic_guarda_al_momento`
  - `test_escribir_guarda_a_los_400ms_una_vez`
  - `test_un_guardado_en_vuelo_y_uno_pendiente`
  - `test_rechazo_muestra_no_guardado_y_reintenta`
  - `test_sin_botones_guardar`
  - `test_enviar_a_claude_espera_guardados`
- [ ] **Step 2:** Ejecutar los tests y comprobar que fallan.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4:** Ejecutar los tests y comprobar que pasan.
- [ ] **Step 5: Commit** `feat(estudio): guardado automático en todas las pestañas`.

### Task 10: lo que ve Claude, a la vista; panel compacto

**Files:**
- Modify:
  - `montador/estudio_web/estudio.js`: el panel de Claude y la selección.
  - `montador/estudio_web/index.html`: se quita la cabecera del panel; la franja «Claude verá:» va encima de la
    caja de texto; el menú «⋯» va junto a Enviar.
  - `montador/estudio_web/estudio.css`
- Test: `tests/test_estudio_js.py` (`TestContextoVisible`)

**Interfaces:**
- Consumes: `L.seleccion` y `contextoSeleccion()`.
- Produces:
  - `pintarFichas()`, que se llama cuando cambia la selección.
  - El número de cada clip seleccionado, pintado en la capa de la línea con el mismo orden que las fichas.
  - Las entradas del historial de usuario guardan y muestran sus fichas. Va en un campo nuevo `fichas` del
    historial, en Rust (`claude.rs`, historial), con un test.
  - Letra del chat: `font-size: max(11px, 0.87em)` en `#claude-panel`.

- [ ] **Step 1: Tests que fallan:**
  - `test_sin_seleccion_dice_todo_el_montaje`
  - `test_fichas_numeradas_en_orden`: «1 · Día 1 · GX011193 0:12–0:15».
  - `test_quitar_ficha_quita_de_la_seleccion`
  - `test_quitar_todos`
  - `test_hover_ficha_resalta_clip`
  - `test_mensaje_enviado_muestra_sus_fichas`
  - `test_sin_cabecera_y_menu_mas`: no existe `.claude-cab`; en el «⋯» están «Nueva conversación» y «Terminal».
  - `test_letra_mas_pequena`
  - `test_sin_linea_de_resumen`: no se pinta el resumen de `#lin-info`, y «Cargando el montaje…» y los errores
    salen en la barra de estado.
- [ ] **Step 2:** Ejecutar los tests y comprobar que fallan.
- [ ] **Step 3: Implementar.** El «Deshacer» del panel se quita aquí. El de la barra de la línea llega en la
  Tarea 5; hasta entonces, Ctrl+Z en la pestaña Línea llama a `claude_deshacer` o a `deshacer`.
- [ ] **Step 4:** Ejecutar los tests y `cargo test`, y comprobar que pasan.
- [ ] **Step 5: Commit** `feat(estudio): el contexto de Claude a la vista; panel compacto`.

### Task 11: las fotos en la línea de tiempo

**Files:**
- Modify:
  - `montador/estudio_web/edicion_linea.js`: reordenar fotos y menú contextual de foto.
  - `montador/estudio_web/estudio.js`: el zoom «Ajustar» por defecto, las miniaturas de foto en V1 y la banda
    propia.
  - `montador/estudio_web/estudio.css`
- Test: `tests/test_estudio_js.py` (`TestFotosEnLinea`)

**Interfaces:**
- Consumes: las acciones de fotos de `editar` (Tarea 8) y `huecoDestino` (Tarea 5).
- Produces:
  - Las fotos son seleccionables, con ref `<sid>/<archivo>`.
  - Se arrastran dentro de su segmento (`fotos_orden`).
  - Tienen un menú contextual (clic derecho) con «Quitar del montaje», «Girar ↺», «Girar ↻» y «Foto del
    cierre». Son las mismas acciones que muestra el inspector en la Tarea 6.

- [ ] **Step 1: Tests que fallan:**
  - `test_ajustar_por_defecto_cabe_todo`: el último item, en px, es menor o igual que el ancho del scroll.
  - `test_foto_miniatura_de_vista`: no aparece ningún `<video>`.
  - `test_banda_fotos_distinta`
  - `test_arrastrar_foto_llama_fotos_orden`
  - `test_menu_foto_girar_quitar_final`
  - `test_seleccion_foto_en_contexto_claude`
- [ ] **Step 2:** Ejecutar los tests y comprobar que fallan.
- [ ] **Step 3: Implementar.** Las miniaturas se dibujan en el lienzo con imágenes cacheadas: un
  `Image` por foto, cargado una sola vez y pintado solo si está a la vista.
- [ ] **Step 4:** Ejecutar los tests y comprobar que pasan.
- [ ] **Step 5: Commit** `feat(estudio): las fotos en la línea de tiempo, editables`.

### Task 12: volumen, música bajo el clip y fundidos de sonido, de punta a punta

**Files:**
- Modify:
  - `montador/elecciones.py`: los campos opcionales del trozo y su validación; que las tomas los lleven.
  - `montador/edicion.py`: las acciones.
  - `montador/api.py`: `editar` y `api_linea`.
  - `montador/render.py` y `montador/montaje.py`: aplicar volumen, fundidos y ducking por toma.
  - `montador/__main__.py`: `trozo volumen|duck|fundidos`.
  - `montador/claude/linea.md`
- Test: `tests/test_elecciones.py`, `tests/test_edicion.py`, `tests/test_api.py`, `tests/test_montaje.py`

**Interfaces:**
- Produces:
  - Campos opcionales del trozo, que se añaden a `elecciones.OPCIONALES`:
    - `volumen_db`: número entre −30 y 0;
    - `duck_db`: uno de −20, −14 o 0;
    - `fundido_entrada_s` y `fundido_salida_s`: números entre 0 y 1.

    `validar` rechaza los valores fuera de rango, y cada toma de `componer` los lleva.
  - `edicion.fijar_volumen(d, refs, db)`, `edicion.fijar_duck(d, refs, db)` y
    `edicion.fijar_fundidos(d, refs, entrada_s=None, salida_s=None)`, con la forma de siempre:
    `{lote, cambios, avisos}`.
  - Acciones de `editar`: `"volumen"`, `"duck"` y `"fundidos"`.
  - En la CLI: `montador trozo volumen REF… --db X`, `trozo duck REF… --db {-20,-14,0}` y
    `trozo fundidos REF… [--entrada S] [--salida S]`.
  - En el render: el audio propio de la toma lleva `volume=<db>dB` y `afade` de entrada y salida con esas
    duraciones. El ducking de la música en los rangos de voz de esa toma usa su `duck_db` en lugar de `DUCK_DB`.
    Sin campos, el render sale idéntico al de hoy.
  - `api_linea`: cada toma lleva `volumen_db`, `duck_db`, `fundido_entrada_s` y `fundido_salida_s`, con sus
    valores por defecto si faltan.

- [ ] **Step 1: Tests que fallan:**
  - `test_elecciones`:
    - `test_volumen_fuera_de_rango`
    - `test_duck_valores`
    - `test_tomas_llevan_campos`
  - `test_edicion`:
    - `test_fijar_volumen_y_deshacer`
    - `test_fundidos_parciales`
  - `test_api.test_editar_volumen`
  - `test_montaje`:
    - `test_sin_campos_render_igual`: el grafo de filtros es idéntico al de hoy.
    - `test_volumen_y_fundidos_en_filtros`: el grafo contiene `volume=-6dB` y `afade=t=in:d=0.5`.
    - `test_duck_por_toma`
- [ ] **Step 2:** Ejecutar los tests y comprobar que fallan.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4:** Ejecutar las suites completas.
- [ ] **Step 5: Commit** `feat(montaje): volumen, ducking y fundidos de sonido por clip`.
