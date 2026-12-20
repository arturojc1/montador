# Panel de Claude — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resumen de cambios por fragmento, Markdown, deshacer por encargo, estado en vivo, peticiones rápidas y
botón de previa en el panel de Claude.

**Architecture:** `claude.rs` estructura el resultado de cada orden `montador … --json` (`datos`) y emite
`claude-empieza`; la página pinta con funciones puras de un módulo nuevo `claude_panel.js`; `estudio.js` las engancha.

**Tech Stack:** Rust (Tauri 2), JS sin librerías, Python unittest + node para los tests de JS.

**Spec:** `docs/superpowers/specs/2026-12-20-chat-claude-design.md` (incluidas sus «Decisiones tomadas tras la revisión»).

## Global Constraints

- Todo en español (nombres, comentarios, textos, commits). Commits terminan con `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Sin bordes ni contornos del color de acento; solo tokens de `estudio.css`.
- No cambian `argumentos_de`, `ENTORNO_QUITADO` ni `ENTORNO_PUESTO`.
- No se tocan `compilar.js` ni `tareas.rs` (otra sesión trabaja ahí); la previa llama a `compilarPrevia()`.
- Nada de HTML del modelo en la página: el Markdown escapa todo y solo emite sus etiquetas.
- `cargo` es `~/.cargo/bin/cargo`; tests Python con `.venv/bin/python -m unittest discover -s tests`.

## Review Focus

- Texto con `<script>`, `<img onerror>` o `&` en el Markdown → se ve literal (test en Tarea 3).
- `tool_result` no JSON (orden denegada) o con `is_error: true` → `datos.ok = false`, sin romper (Tarea 1).
- Dividir + mover en el mismo encargo: la cadena de refs se sigue y no salen filas duplicadas (Tarea 3).
- Deshacer forzado de un encargo antiguo marca deshechos también los posteriores (Tarea 2).
- Historial viejo sin `datos` se pinta sin errores (Tarea 3: `resumenCambios` con acciones sin datos → sin filas).

---

### Task 1: Rust estructura cada acción y avisa al empezar

**Files:** Modify `app/src-tauri/src/claude.rs`; Test `app/src-tauri/tests/claude.rs`.

**Interfaces — Produces:**
- `Evento::Empieza { orden: String }` (al ver el `tool_use`), emitido como `claude-empieza` `{orden}`.
- `Evento::Accion { orden: String, resultado: String, datos: Value }`; `resultado` hasta `LETRAS_RESULTADO = 2000`.
- `pub fn datos_de(orden: &str, contenido: &str, es_error: bool) -> Value` →
  `{tipo, ok, cambios?, avisos?, errores?, comprobar?}`; `tipo` = primeros dos términos tras `montador` sin `--…`
  («trozo ajustar», «segmento comprobar», «linea», «deshacer»…). `comprobar` = `{sid, falta_s, sobra_s, errores, duracion_s}`
  (`duracion_s` = suma de `tomas[].duracion_s` si existe, si no null). `linea` y `trozo ver`: solo `{tipo, ok}`.
  No JSON → `{tipo, ok:false, errores:[contenido recortado a 300]}`.
- Acción guardada en historial: `{orden, resultado, datos}`. Entrada `claude` lleva `deshecho: false`.

- [ ] Tests: ajustar `leer_linea_texto_accion_fin` (patrón `Accion { orden, resultado, datos }`, ya no 300 sino el
  resultado entero si < 2000; el primer evento del modo `acciones` es ahora `Empieza`); nuevo `datos_de_ordenes`:
  - `datos_de("montador trozo ajustar a/B.MP4@1.0 --salida 3 --json", r#"{"lote":"x","cambios":[{"ref_antes":"a/B.MP4@1.0","ref":"a/B.MP4@1.0","campos":{"salida_s":{"antes":5,"despues":3}}}],"avisos":["ojo"]}"#, false)`
    → `tipo == "trozo ajustar"`, `ok == true`, `cambios[0].campos.salida_s.despues == 3`, `avisos == ["ojo"]`.
  - `{"errores":["no cabe"]}` → `ok false`, `errores == ["no cabe"]`.
  - `segmento comprobar dia1` con `{"falta_s":0,"sobra_s":1.2,"avisos":[],"errores":[],"tomas":[{"duracion_s":2},{"duracion_s":3}]}`
    → `ok true`, `comprobar == {sid:"dia1", falta_s:0, sobra_s:1.2, errores:[], duracion_s:5}`.
  - `linea --json` con JSON enorme → `{tipo:"linea", ok:true}` exactamente.
  - `"Permission denied…"` (no JSON) → `ok false`, `errores[0]` empieza por «Permission».
  - `es_error = true` con JSON válido sin errores → `ok false`.
- [ ] `cargo test --test claude` falla; implementar; pasa (los demás tests de `claude` también).
- [ ] Commit «claude: estructura el resultado de cada orden y avisa al empezar».

### Task 2: Deshacer por lote y marca «deshecho»

**Files:** Modify `app/src-tauri/src/claude.rs` (`deshacer`), `app/src-tauri/src/main.rs` (`claude_deshacer`); Test `app/src-tauri/tests/claude.rs`.

**Interfaces — Produces:** `Claude::deshacer(&self, forzar: bool, lote: Option<String>) -> Result<Value, String>`;
comando `claude_deshacer(forzar: bool, lote: Option<String>)`. Al deshacer con éxito el lote L: la entrada `claude`
con `lote == L` pasa a `deshecho: true`; si fue forzado, también todas las entradas `claude` posteriores con lote.

- [ ] Test `deshacer_un_lote_concreto_lo_marca_deshecho`: dos encargos con `--modo acciones` (lotes L1, L2); `deshacer(false, Some(L1))`
  → `necesita_forzar == true` si el falso toca el mismo fichero (si no, éxito directo; ajustar al comportamiento del
  falso); con `forzar` → historial: entradas de L1 y L2 con `deshecho == true`. Otro test: `deshacer(false, None)` del
  último marca solo ese. Adaptar llamadas existentes a `deshacer(x, None)`.
- [ ] Rojo, implementar (`--lote L` en la orden; marcar con el cerrojo de historial y escritura atómica existente), verde.
- [ ] Commit «claude: deshacer un encargo concreto y marcarlo deshecho».

### Task 3: `claude_panel.js` — funciones puras

**Files:** Create `montador/estudio_web/claude_panel.js`; Create `tests/test_claude_panel_js.py` (node vía subprocess,
`skipUnless(NODE)`, carga el fichero en `vm` y evalúa expresiones, como `test_estudio_js.py`).

**Interfaces — Produces (globales):**
- `mdAHtml(texto: string) -> string`: escapa `& < > " '`; luego `**x**`→`<strong>`, `*x*`/`_x_`→`<em>`, `` `x` ``→`<code>`,
  líneas `- `/`* `→`<ul><li>`, `1. `→`<ol><li>`, `#`…`###` → `<h4>`, tablas `|a|b|` con fila `|---|` → `<table>`, resto
  en `<p>` por párrafo (línea en blanco), saltos simples → `<br>`. Markdown sin cerrar se queda literal.
- `nombreCorto(ref) -> string`: `"dia1/sub/GX011193.MP4@11.9"` → `"GX011193"`; `"fotos/IMG_1.jpg"` → `"IMG_1"`.
- `resumenCambios(acciones: Array, fichas: Array) -> {filas: [{ref, n|null, nombre, cambios: [string], clic: bool}], comprobaciones: [string], avisos: [string], errores: [string]}` según las decisiones 3 y 5 del spec; filas en orden de primera aparición; un campo cuyo valor final iguala al inicial no sale; una fila sin cambios no sale.
- Textos (`textoCambio(campo, antes, despues)`): `entrada_s`/`salida_s` → «entrada 0:12,0 → 0:10,5»; duración cuando
  cambian ambos: «duración 6,0 → 3,5 s»; `voz` → «con voz»/«sin voz»; `estado` → «descartado»/«elegido»/«propuesto»;
  `tras` → «movido tras GX…» o «vuelve a su hora»; `ancla` → «ancla: final» / «sin ancla»; `volumen_db` → «volumen −8 dB»;
  `duck_db` → «música bajo la voz −20 dB»; `fundido_entrada_s`/`fundido_salida_s` → «fundido de entrada 0,5 s»; `comentario` → «comentario»;
  `giro` → «girada 90°»; `elegida` → «puesta»/«quitada»; `final` → «foto del cierre»; `compases_por_foto` → «4 compases por foto»;
  desconocido → «campo: a → b». Decimales con coma.
- Comprobación: «Día 1: dura 42,0 s · sobra 1,2 s» (el último `comprobar` de cada sid; «falta» si `falta_s > 0`; sin falta ni sobra: «cuadra»). El título del segmento lo resuelve quien pinta; aquí se usa el sid.
- `estadoDeOrden(orden: string) -> string` (decisión 7).
- `peticionesRapidas(fragmentos: Array) -> [string]`: vídeo → «Acorta 1 s», «Sin voz», «Comprueba el segmento»; solo fotos → «Gira a la derecha»; vacío → «¿Qué segmentos tienen falta o sobra?».

- [ ] Tests (uno por función, con los valores de arriba), incluidos: `mdAHtml("<script>x</script> **a**")` no contiene `<script>` y sí `<strong>a</strong>`; `mdAHtml("a & b")` contiene `&amp;`; tabla de 2×2; dividir+mover en un encargo da una sola fila con «dividido en 0:15,4» y «movido tras …»; acciones sin `datos` → `filas == []`; ajustar con `n` de fichas.
- [ ] Rojo, implementar, verde. Commit «panel de Claude: funciones de resumen y Markdown».

### Task 4: Pintar el panel nuevo

**Files:** Modify `montador/estudio_web/index.html` (cargar `claude_panel.js` antes de `estudio.js`; contenedor `#claude-rapidas` sobre el textarea), `estudio.js` (panel de Claude), `estudio.css`; Test: ampliar `tests/test_estudio_js.py` solo si hay una prueba barata del cableado (opcional).

**Interfaces — Consumes:** Task 1 (`claude-empieza`, `datos`), Task 2 (`claude_deshacer` con `lote`), Task 3.

- [ ] Texto de Claude: `t.innerHTML = mdAHtml(acumulado)` con re-render agrupado por `requestAnimationFrame`; se guarda el texto crudo en la burbuja.
- [ ] Acciones: ya no una línea por orden; se acumulan en la burbuja y al `claude-fin` (y al pintar el historial) se pinta el bloque: resumen (cabecera «Cambios» + «Deshacer» si lote y no deshecho), comprobaciones, avisos/errores, plegado `<details>` «N órdenes» con cada orden (✓/✗) y su resultado.
- [ ] Clic en fila: busca en `L.items` el que tiene `refDe(x) === ref`; selecciona solo ese, cabezal a su `ini`, `pintarSeleccion()`; si no está, nota de app «Ya no está en la línea».
- [ ] «Deshacer» del bloque: generaliza `deshacerUltimo` a `deshacerLote(lote|null)` con el texto de confirmación del spec (decisión 1); al acabar recarga el historial (`claude_historial`) para reflejar `deshecho`.
- [ ] Estado en vivo: `claude-empieza` → `#claude-estado` «<estadoDeOrden> · 0:12» con un intervalo de 1 s mientras `CL.enCurso`; burbuja vacía muestra el mismo texto en `--suave`.
- [ ] Peticiones rápidas en `#claude-rapidas` a partir de `contextoSeleccion().fragmentos`, repintadas en `pintarFichas`; clic rellena la caja y le da el foco.
- [ ] ↑ con la caja vacía: último texto de Arturo del historial. «Reintentar» bajo un encargo con `ok === false`: rellena la caja con el texto de su petición.
- [ ] Botón «Compilar previa 540p» (decisión 6) que llama a `compilarPrevia()` si existe.
- [ ] CSS con tokens (`--hilo`, `--suave`, `--boton`, `--elegido-fondo`); Markdown: márgenes compactos, `code` con `--dato`, tablas con `--hilo`. Ningún borde de acento.
- [ ] `.venv/bin/python -m unittest tests.test_estudio_js tests.test_claude_panel_js` en verde. Commit «panel de Claude: resumen de cambios, Markdown y utilidades».

### Task 5: Instrucciones de Claude

**Files:** Modify `montador/claude/linea.md`.
- [ ] Añadir «## Cómo escribes» (spec, sección Instrucciones). Commit.

### Task 6: Verificación y `.deb`

- [ ] Suite Python completa (fallos conocidos aparte) y `cargo test` en `app/src-tauri`.
- [ ] `claude_de_verdad` sobre una copia de un `montaje/` en el scratchpad con un encargo que edite; comprobar `claude-empieza` y `datos` en la traza.
- [ ] Prueba en la app (`cargo tauri dev`, `MONTADOR_PROYECTO` a la copia): captura del panel.
- [ ] Subir versión a 0.5.0 (`Cargo.toml`, `tauri.conf.json`), `cargo tauri build --bundles deb`. Commit.
