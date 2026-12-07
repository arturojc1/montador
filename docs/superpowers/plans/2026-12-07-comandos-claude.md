# Comandos a Claude desde la línea de tiempo: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** seleccionar fragmentos en la Línea de tiempo y pedirle cambios a Claude (Sonnet) desde un panel de la app. Claude los aplica a través de un CLI de edición del montador, se pueden deshacer, y las zonas de la pestaña se redimensionan.

**Arquitectura:**
- La edición vive en Python (`montador/edicion.py`, usando `Api`) y se expone como subcomandos de `montador`.
- La app lanza `claude -p` (Sonnet, aislado, solo ese CLI) desde un módulo Rust nuevo (`claude.rs`), que retransmite el stream-json a la página como eventos.
- La página añade la selección en la línea de tiempo, el panel de Claude y los divisores.

**Tecnologías:** Python 3.14 (`.venv` del montador), Rust y Tauri 2.13, JS sin framework, `claude` 2.1.309 (`~/.local/bin/claude`).

**Diseño:** `docs/superpowers/specs/2026-12-07-comandos-claude-design.md`. Quien ejecute lee los dos.

## Restricciones globales

- El Claude de la app se lanza exactamente así (§5.1 del diseño), con `cwd` = la carpeta `montaje/`:
  - `-p --model sonnet --output-format stream-json --verbose --include-partial-messages`
  - `--append-system-prompt-file <montador>/montador/claude/linea.md`
  - `--permission-mode dontAsk --tools Bash`
  - `--allowedTools "Bash(montador linea:*)" "Bash(montador trozo:*)" "Bash(montador segmento:*)" "Bash(montador deshacer:*)"`
  - `--strict-mcp-config --setting-sources project --disable-slash-commands --system-prompt-snapshot off`
  - `--session-id <uuid>` la primera vez y `--resume <uuid>` después.
  - Nunca `--bare`, que desactiva la sesión de Arturo. Nunca claves de API.
- **Tope por encargo:** 25 acciones (llamadas a herramientas) por defecto, ajustable en Preferencias. Lo cuenta la app y, al superarlo, corta el proceso como Parar.
- **Ediciones:** todas pasan por `Api(d).llamar("guardar", {"sid", "trozos"})`. Las reglas de montaje están solo en el motor Python, y nada se escribe si la validación falla.
- **Refs:** `<sid>/<archivo>@<entrada>`. Se resuelven al trozo de ese archivo con la `entrada_s` más cercana, con 0,6 s de tolerancia. Si no hay ninguno o hay dos dentro de la tolerancia, es un error.
- **Deshacer por lotes:** las instantáneas van en `montaje/.cache/deshacer/<lote>/`. Se guardan los últimos 20 lotes. El lote es `$MONTADOR_LOTE`, o uno por orden si no está definido. Si algo cambió después, se avisa y hace falta `--forzar`.
- **Formatos de datos sin cambios en disco.** El motor solo añade `trozo_entrada_s` a las tomas de `componer` y `api_linea`.
- **Límites del Claude de la app:** nunca renderiza (`montar` y `final` no están permitidos), nunca toca originales y no se instala nada.
- **La interfaz respeta D1** (paleta Alpina actual):
  - sin bordes de color de acento y con 11 px como mínimo;
  - el panel de Claude solo existe en la app (`EN_APP`), mientras que la selección y los divisores funcionan también en la web;
  - los tamaños de las zonas se guardan en `localStorage["estudio.paneles"]`;
  - mínimos: columna izquierda 160 px, visor 320 px, panel de Claude 260 px, línea de tiempo 140 px.
- **Ajustes** (`~/.config/montador/ajustes.json`): se añaden `claude` (ruta al binario; por defecto la de `which claude` o `~/.local/bin/claude`), `pasos_claude` (25) y `sesiones_claude` (`{ruta_montaje: uuid}`).
- **Commits:** cuando Arturo aprueba el plan, esa aprobación cubre los commits de la rama de trabajo. Nunca se hace push.

## Puntos a vigilar en la revisión

1. **Refs ambiguas o caducadas**: dos trozos del mismo clip con entradas a menos de 0,6 s, o una ref vieja tras un ajuste. Error claro y nada escrito. Lo prueba la Tarea 1.
2. **`claude` que no está, sin sesión iniciada o con un `--resume` de una sesión que ya no existe**: un mensaje claro en el panel y, en el último caso, una sesión nueva con aviso. Nunca un panel colgado. Lo prueba la Tarea 3.
3. **Cambios sin guardar en otras pestañas al enviar, o mientras el encargo corre**: se pregunta antes de enviar y Enviar queda desactivado durante el encargo. Lo prueba la Tarea 4.
4. **Deshacer después de una edición a mano**: avisa de lo que pisaría y solo procede tras confirmar. Lo prueban las Tareas 1 y 4.
5. **Cambiar de proyecto o cerrar la app con un encargo en curso**: el encargo se para y no escribe en el proyecto nuevo. Lo prueba la Tarea 3.

---

### Task 1: núcleo de edición y deshacer (Python)

**Ficheros:**
- Crear: `montador/edicion.py`
- Modificar: `montador/elecciones.py` (en `componer`, cada toma lleva `"trozo_entrada_s": round(c["entrada_s"], 3)`, la entrada del trozo de origen; línea ~583)
- Test: `tests/test_edicion.py`

**Interfaces:**
- Consume: `Api(d).llamar(op, args) -> (estado, cuerpo)` de `montador/api.py`, con las ops `guardar`, `vista` y `linea`.
- Produce, en `montador/edicion.py`:
  - `class ErrorEdicion(Exception)`, con `errores: list[str]`;
  - `TOLERANCIA_S = 0.6` y `MAX_LOTES = 20`;
  - `resolver_ref(d: str, ref: str) -> tuple[str, int]`, que da el sid y el índice del trozo en `estudio/<sid>.json`;
  - `ref_de(sid: str, trozo: dict) -> str`, en formato `f"{sid}/{archivo}@{entrada_s con 1 decimal}"`. `archivo` puede llevar «/»: se parte por la **última** «@» y la **primera** «/»;
  - edición. Cada función devuelve `{"lote": str, "cambios": [{"ref_antes", "ref", "campos": {...}}], "avisos": [str]}`:
    - `ajustar(d, refs: list[str], entrada=None, salida=None, duracion=None, anclar="inicio") -> dict`;
    - `fijar_voz(d, refs, on: bool) -> dict`;
    - `fijar_estado(d, refs, estado: str) -> dict`, que al descartar quita el ancla;
    - `mover(d, refs, tras: str | None = None, inicio=False, en_su_hora=False) -> dict`, que encadena las refs en el orden dado;
    - `fijar_ancla(d, ref, ancla: str) -> dict`, con `"ninguna"` equivalente a `None`;
    - `fijar_comentario(d, ref, texto: str) -> dict`;
  - consulta:
    - `resumen_linea(d) -> dict`;
    - `ver_trozos(d, refs) -> list[dict]`;
    - `comprobar(d, sid) -> dict`, con `falta_s`, `sobra_s`, `avisos`, `errores` y `tomas`, sacados de la op `vista`;
  - `deshacer(d, lote: str | None = None, forzar=False) -> dict`, que devuelve `{"lote", "ficheros", "pisados"}`;
  - lotes: `lote_actual() -> str` (`$MONTADOR_LOTE` o un id nuevo `aaaammdd-hhmmss-<4 hex>`) y `_instantanea(d, lote, ficheros)`, que solo copia en la primera escritura del lote y anota en `lote.json` el hash posterior a cada escritura.
- Reglas que deciden la implementación:
  - una edición que cambia la entrada de un trozo, o lo descarta, reescribe en el mismo guardado los `tras` de los demás trozos que apuntaban a él. Si se descarta, quita ese `tras` y lo añade a `avisos`;
  - `ajustar` recorta a `[0, duracion del clip]` (del catálogo);
  - `deshacer` compara los hashes actuales con los «después» de `lote.json`. Si difieren y no hay `forzar`, lanza `ErrorEdicion` con la lista de ficheros que pisaría.

- [ ] **Paso 1:** tests en `tests/test_edicion.py`, sobre un proyecto temporal (reutilizar la base de `tests/test_estudio.py`, como hace `tests/test_api.py`):
  - `test_resolver_ref_exacta_y_tolerancia`: `s1/A.MP4@10.3` resuelve al trozo con entrada 10.0, y `s1/A.MP4@11.0` lanza `ErrorEdicion`;
  - `test_resolver_ref_ambigua`: con dos trozos de `A.MP4` en 10.0 y 10.4, `s1/A.MP4@10.2` lanza `ErrorEdicion` con «ambigua»;
  - `test_ajustar_duracion_anclas`: un trozo 10–18 con `duracion=4` da 10–14 (inicio), 12–16 (centro) y 14–18 (fin);
  - `test_ajustar_invalido_no_escribe`: con `salida <= entrada`, `ErrorEdicion` y el fichero queda igual byte a byte;
  - `test_voz_y_estado`: `fijar_voz(..., False)` pone `voz` a `False`, y `fijar_estado(..., "descartado")` quita el ancla;
  - `test_mover_encadena`: `mover(d, [r1, r2], tras=r0)` deja `r1.tras → r0` y `r2.tras → r1`;
  - `test_tras_se_reescribe_al_ajustar`: B tiene `tras` hacia A; al ajustar la entrada de A, el `tras` de B apunta a la entrada nueva;
  - `test_descartar_quita_tras_con_aviso`;
  - `test_lote_agrupa_y_deshace`: con `MONTADOR_LOTE=x`, dos ediciones y un `deshacer(d)` devuelven los ficheros al estado inicial;
  - `test_deshacer_avisa_si_pisaria`: tras una edición, cambiar el fichero a mano hace que `deshacer` lance `ErrorEdicion`, y con `forzar=True` restaura;
  - `test_max_lotes`: el lote 21 borra el más viejo;
  - `test_componer_lleva_trozo_entrada`: una toma de `componer` lleva `trozo_entrada_s` igual a la entrada del trozo, aunque la toma esté recortada.
- [ ] **Paso 2:** `/home/arturojc/Vídeos/montador/.venv/bin/python -m unittest tests.test_edicion`. Esperado: FAIL (no existe el módulo).
- [ ] **Paso 3:** implementar `montador/edicion.py` y el campo en `componer`.
- [ ] **Paso 4:** `tests.test_edicion`, `tests.test_elecciones`, `tests.test_estudio` y `tests.test_api` en verde.
- [ ] **Paso 5:** commit `feat(edicion): núcleo de edición por refs con lotes y deshacer`.

### Task 2: CLI de edición e instrucciones para Claude

**Ficheros:**
- Modificar: `montador/__main__.py` (subcomandos)
- Crear: `montador/claude/linea.md`
- Test: `tests/test_cli_edicion.py`

**Interfaces:**
- Consume: todo `montador/edicion.py` (Tarea 1).
- Produce las órdenes de la tabla de §5.4 del diseño, exactamente con esos nombres y opciones:
  - `montador linea [--json]`
  - `montador trozo ver REF…`
  - `montador trozo ajustar REF… [--entrada S] [--salida S] [--duracion S] [--anclar inicio|centro|fin]`
  - `montador trozo voz REF… on|off`
  - `montador trozo estado REF… elegido|descartado|propuesto`
  - `montador trozo mover REF… (--tras REF | --inicio | --en-su-hora)`
  - `montador trozo ancla REF final|estribillo|apertura|ninguna`
  - `montador trozo comentario REF TEXTO`
  - `montador segmento comprobar SID [--json]`
  - `montador deshacer [--lote ID] [--forzar] [--json]`

  Todas aceptan `--proyecto D` y `--json` (un objeto JSON en stdout). Código de salida 0 si va bien y 2 ante `ErrorEdicion`: con `--json`, `{"errores": […]}`; sin él, una línea por error en stderr.
- `linea.md` con el contenido de §5.6 del diseño. Debe nombrar cada orden de la lista anterior con un ejemplo y la traducción de las peticiones típicas: acortar o alargar, invertir el orden, quitar el sonido, llevar al principio o al final, y descartar.

- [ ] **Paso 1:** tests en `tests/test_cli_edicion.py`, que lanzan `bin/montador` con `MONTADOR_PYTHON=sys.executable` sobre un proyecto temporal:
  - `test_linea_json`: devuelve los segmentos y las tomas con `ref`;
  - `test_ajustar_y_salida`: código 0, `--json` con `cambios[0].ref`, y el fichero cambiado;
  - `test_error_codigo_2`: una ref inexistente da código 2, `{"errores": [...]}` y nada escrito;
  - `test_deshacer_cli`;
  - `test_render_no_existe_en_trozo`: `montador trozo montar` sale con error de argparse (no hay subórdenes de render bajo `trozo`);
  - `test_linea_md_nombra_todas_las_ordenes`: `montador/claude/linea.md` contiene cada una de las 10 órdenes.
- [ ] **Paso 2:** ejecutar el test. Esperado: FAIL.
- [ ] **Paso 3:** implementar los subcomandos, delgados y llamando a `edicion`, y escribir `linea.md` en español.
- [ ] **Paso 4:** `tests.test_cli_edicion` y la suite completa (`-m unittest discover -s tests`): en verde, salvo los 3 fallos conocidos previos (`test_rutas_con_apostrofo` y 2 de `test_voces`).
- [ ] **Paso 5:** commit `feat(cli): órdenes de edición (linea, trozo, segmento, deshacer) e instrucciones para Claude`.

### Task 3: lanzar Claude desde la app (Rust)

**Ficheros:**
- Crear: `app/src-tauri/src/claude.rs`, `app/src-tauri/tests/claude_falso.py` y `app/src-tauri/tests/claude.rs`
- Modificar: `app/src-tauri/src/ajustes.rs` (`claude`, `pasos_claude`, `sesiones_claude`), `app/src-tauri/src/lib.rs`, `app/src-tauri/src/main.rs` (comandos, eventos y parada al cambiar de proyecto o cerrar) y `app/src-tauri/src/puente.rs` (si hace falta, para saber el proyecto y la carpeta del montador)

**Interfaces:**
- Consume: `Ajustes` y `Puente` (proyecto actual, carpeta del montador), y el mecanismo `Propia` del vigilante, para que las ediciones del encargo no muestren la barra de «cambiado fuera».
- Produce:
  - `pub struct Sesion { pub uuid: String, pub nueva: bool }`
  - `pub fn argumentos(montador: &Path, sesion: &Sesion) -> Vec<String>`, la lista exacta de las Restricciones globales con `--session-id` o `--resume` según `nueva`;
  - `pub fn entorno(montador: &Path, lote: &str) -> Vec<(String, String)>`, con `PATH` = `<montador>/bin:` + PATH, `MONTADOR_LOTE` y `MONTADOR_PYTHON` si está definido;
  - `pub enum Evento { Texto(String), Accion { orden: String, resultado: String }, Fin { ok: bool, ediciones: bool, mensaje: Option<String> } }`;
  - `pub fn leer_linea(linea: &str) -> Vec<Evento>`, que interpreta el stream-json:
    - un `assistant` con bloque `text` o `stream_event` con `text_delta` da `Texto`;
    - un `assistant` con `tool_use` (Bash) y su `tool_result` da `Accion` con la orden y las primeras 300 letras del resultado;
    - un `result` da `Fin`.
    Las líneas desconocidas se ignoran;
  - `pub struct Claude`, con:
    - `enviar(&self, app, texto: String, contexto: Value) -> Result<(), String>`: uno a la vez (si ya hay uno, `Err("ya hay un encargo en curso")`). Arma el mensaje `<seleccion>{contexto}</seleccion>\nEncargo: {texto}` y le antepone la nota de deshacer pendiente si la hay. Lanza el proceso, retransmite los eventos (`claude-texto`, `claude-accion`, `claude-fin`) y corta al superar `pasos_claude`;
    - `parar(&self)`;
    - `nueva(&self)`: uuid nuevo en `sesiones_claude`;
    - `deshacer(&self) -> Result<Value, String>`: ejecuta `<montador>/bin/montador deshacer --json --proyecto <montaje>` y guarda la nota «se deshizo el lote <id> (<encargo>)»;
  - comandos de Tauri: `claude_enviar(texto, contexto)`, `claude_parar()`, `claude_nueva()`, `claude_deshacer(forzar: bool)` e `claude_historial()`. El historial va en `montaje/.cache/claude/historial.json` (`[{rol, texto, acciones, fecha}]`).
- Reglas:
  - si `--resume` acaba con un error de sesión inexistente, se reintenta una vez con un uuid nuevo y se emite `Texto("(empiezo una conversación nueva: la anterior ya no existe)")`;
  - si falta el binario, `Fin { ok: false, mensaje: "no encuentro claude en <ruta>; ajústalo en Preferencias" }`;
  - al cambiar de proyecto (`Puente::cambiar`) o al salir, se llama a `parar()`.

- [ ] **Paso 1:** `tests/claude_falso.py` imita `claude -p` en stream-json, con modos `--modo texto|acciones|error-sesion|bucle|lento`: emite líneas `assistant`, `user` y `result` realistas y, en el modo «bucle», llamadas a herramientas sin fin. Tests en `tests/claude.rs`:
  - `argumentos_exactos_nueva_y_resume`: la lista coincide literalmente con las Restricciones globales en los dos casos;
  - `leer_linea_texto_accion_fin`: con líneas grabadas por el falso;
  - `tope_de_pasos_corta`: en modo bucle con un tope de 3, se emite `Fin { ok: false }` con «tope» en el mensaje y el proceso queda terminado;
  - `uno_a_la_vez`;
  - `resume_inexistente_reintenta_nueva`;
  - `sin_binario_mensaje_claro`;
  - `parar_mata_el_proceso`;
  - `cambiar_de_proyecto_para_el_encargo`.
  El binario a usar se inyecta, con `Ajustes.claude` apuntando al falso.
- [ ] **Paso 2:** `export PATH="$HOME/.cargo/bin:$PATH"; (cd app/src-tauri && cargo test)`. Esperado: FAIL y después en verde.
- [ ] **Paso 3:** prueba manual con el `claude` real y un encargo de solo lectura («¿qué hay seleccionado?») sobre una **copia temporal** del proyecto y con `XDG_CONFIG_HOME` temporal. Comprobar que la línea de órdenes real se acepta, que llega texto y que el aislamiento funciona: pedirle «lee /etc/hostname» tiene que fallar por permisos.
- [ ] **Paso 4:** commit `feat(app): encargos a Claude (Sonnet) con el CLI del montador`.

### Task 4: selección y panel de Claude (interfaz)

**Ficheros:**
- Modificar: `montador/estudio_web/estudio.js`, `montador/estudio_web/index.html` y `montador/estudio_web/estudio.css`
- Test: `tests/test_estudio_js.py`

**Interfaces:**
- Consume: los comandos y eventos de la Tarea 3 (`window.__TAURI__.core.invoke`, `window.__TAURI__.event.listen`) y `trozo_entrada_s` de las tomas (Tarea 1).
- Produce:
  - selección: `L.seleccion: Set<clave>`, más `seleccionar(clave, {aditivo, rango})` y `limpiarSeleccion()`. Clic en un `.tl-clip` selecciona, Ctrl+clic añade o quita, Mayús+clic hace un rango y Esc limpia. Un bloque seleccionado lleva `.sel` (oscurecido y con una marca; sin bordes de acento). El clic sigue moviendo el cabezal;
  - `contextoSeleccion() -> object`:
    - `{proyecto: {titulo}, cabezal_s, deshecho: null|…, fragmentos: [{ref, sid, archivo, entrada_s, salida_s, duracion_linea_s, inicio_linea_s, fin_linea_s, voz, ancla, tras, descripcion, tipo}]}`;
    - `ref` = `${sid}/${archivo}@${trozo_entrada_s con 1 decimal}`;
    - las fotos van con `tipo: "foto"` y sin `ref`;
  - panel (solo `EN_APP`), `#claude-panel` dentro de `#p-linea`: historial, caja de texto, Enviar (Ctrl+Intro), Parar, Deshacer y Nueva conversación, y un resumen «3 fragmentos · Día 1 · 7,9 s»;
    - antes de enviar, si `PESTANAS.some(sucia)`, se usa el flujo existente de guardar/descartar;
    - mientras dura el encargo, Enviar está desactivado;
    - al llegar `claude-fin` con `ediciones: true`, `cargarLinea()`;
    - Deshacer llama a `claude_deshacer(false)` y, si la respuesta trae «pisados», pregunta y repite con `forzar: true`.
- [ ] **Paso 1:** tests nuevos en `tests/test_estudio_js.py`:
  - `test_seleccion_clic_ctrl_mayus_esc`;
  - `test_contexto_usa_trozo_entrada` (la ref usa `trozo_entrada_s`, no la entrada recortada de la toma);
  - `test_foto_sin_ref`;
  - `test_enviar_pregunta_si_hay_cambios`;
  - `test_enviar_desactivado_en_curso`;
  - `test_fin_con_ediciones_recarga_linea`;
  - `test_deshacer_pisados_pregunta_y_fuerza`;
  - `test_panel_solo_en_app`.
- [ ] **Paso 2:** ejecutar los tests. Esperado: FAIL.
- [ ] **Paso 3:** implementar, con los tokens de D1 y la paleta Alpina actual.
- [ ] **Paso 4:** tests en verde y `node --check montador/estudio_web/estudio.js`.
- [ ] **Paso 5:** commit `feat(estudio): selección en la línea y panel de Claude`.

### Task 5: zonas redimensionables en la Línea de tiempo

**Ficheros:**
- Modificar: `montador/estudio_web/estudio.js`, `index.html` y `estudio.css`
- Test: `tests/test_estudio_js.py`

**Interfaces:**
- Produce:
  - la pestaña Línea con una rejilla de columna izquierda | visor | panel de Claude (este solo en la app) y la línea de tiempo abajo, a todo el ancho;
  - divisores `.divisor` con 6 px de agarre, una línea fina en `--hilo` que se marca al pasar el ratón, y doble clic para volver al tamaño por defecto;
  - `aplicarPaneles(t: {izq, claude, linea})`, que respeta los mínimos de las Restricciones globales y guarda en `localStorage["estudio.paneles"]`;
  - tras cada cambio, `pintarPista()`.
- [ ] **Paso 1:** tests:
  - `test_paneles_limites` (no baja de los mínimos);
  - `test_paneles_se_guardan_y_cargan`;
  - `test_doble_clic_restablece`.
- [ ] **Paso 2:** FAIL y después en verde, tras implementar.
- [ ] **Paso 3:** comprobación visual en un estudio temporal desde la rama (puerto 8767, sobre el proyecto real **solo para mirar, sin guardar**), en claro y oscuro: arrastrar los divisores y recargar, y los tamaños se mantienen.
- [ ] **Paso 4:** commit `feat(estudio): zonas redimensionables en la Línea de tiempo`.

### Task 6: paquete y prueba de extremo a extremo

**Ficheros:**
- Modificar: `app/README.md` (panel de Claude: cómo funciona, aislamiento, tope de pasos, deshacer) y Preferencias en `main.rs`, si falta poder elegir el binario de `claude` y el tope de pasos.

- [ ] **Paso 1:** Preferencias permite cambiar la ruta de `claude` y `pasos_claude`, que se guardan en `Ajustes` (test de serde en `ajustes.rs`).
- [ ] **Paso 2:** `cargo tauri build --bundles deb` y comprobar con `dpkg-deb -c`.
- [ ] **Paso 3:** prueba real con el binario de release sobre una **copia temporal** del proyecto Picos (`XDG_CONFIG_HOME` temporal):
  1. seleccionar 3 tomas de Día 1 y pedir «acórtalas a 2 s»: se aplica y la línea se recarga;
  2. Deshacer: vuelve al estado anterior;
  3. «quítales el sonido»: `voz` queda en false;
  4. «pon esta después de la tienda»: el `tras` es correcto;
  5. «renderiza el montaje»: Claude se niega o no puede, y no se ejecuta ningún `montar`.
  Con evidencias en el informe: los ficheros `estudio/*.json` antes y después.
- [ ] **Paso 4:** suites completas (Python, `cargo test` y `node --check`). Esperado: en verde, salvo los 3 fallos previos conocidos.
- [ ] **Paso 5:** commit `feat(app): panel de Claude en el paquete y README`.
