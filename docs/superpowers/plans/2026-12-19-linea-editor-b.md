# La Línea como editor, fase B (herramientas): plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** dar a la pestaña Línea los botones de reproducción habituales, una columna de herramientas con Cuchilla, cabeceras
de pista con silenciar y ocultar, marcas de entrada y salida con bucle, y un medidor de mezcla.

**Architecture:**
- Un registro mínimo de órdenes (`ordenes.js`) es la fuente única de atajos, `title` y ayuda.
- La Cuchilla se apoya en una edición nueva del motor (`edicion.dividir`), con lote y deshacer.
- Las cabeceras, las marcas y el medidor solo tocan la vista previa, nunca el proyecto ni el render.

**Spec:** `docs/superpowers/specs/2026-12-19-linea-editor-b-design.md`

**Orden de ejecución:** 1 (motor; no depende del arreglo del parpadeo), y 2 a 5 cuando el arreglo del parpadeo esté en
master y se haya fusionado aquí, porque tocan `pintarLinea`.

## Global Constraints

- Todo en español.
- Tokens de `estudio.css`; ningún borde ni contorno de color de acento. El acento solo como relleno del botón Reproducir.
- Fluidez: por fotograma solo aritmética; ninguna decodificación nueva; los iconos son SVG en línea, sin fuentes externas.
- Las cabeceras de pista, las marcas y el bucle son solo de vista previa: se guardan en `localStorage` y no tocan
  `estudio/*.json` ni el render.
- Toda edición pasa por `edicion.py` (lote y deshacer).
- Tests:
  - `.venv/bin/python -m unittest discover -s tests`. Los fallos conocidos son `test_rutas_con_apostrofo` y 2 de
    `test_voces`.
  - `node --check` de cada JS.
  - `~/.cargo/bin/cargo test` en `app/src-tauri` si se toca Rust.

## Review Focus

1. Cuchilla cerca del borde de un clip: rechazo claro con el mínimo, sin lote (Tarea 1).
2. Atajos de una sola letra (V, T, C, I, O) mientras se escribe en un campo o en el chat de Claude: no deben actuar
   (Tarea 2).
3. Silenciar la música en la vista previa y compilar: el render sale con música (Tarea 4).
4. Bucle con marcas que caen en segmentos distintos o con la salida antes que la entrada: se ordenan o se rechazan
   (Tarea 5).

---

### Task 1: `edicion.dividir` y su orden

**Files:**
- Modificar: `montador/edicion.py`, `montador/api.py` (acción `dividir` de `editar`), `montador/__main__.py`
  (`trozo dividir`) y `montador/claude/linea.md`.
- Tests: `tests/test_edicion.py`, `tests/test_api.py` y `tests/test_cli_edicion.py`.

**Interfaces:**
- `edicion.dividir(d, ref, en_s: float) -> {lote, cambios, avisos}`.
  - `en_s` es un instante en el tiempo del original, dentro de `(entrada_s, salida_s)` del trozo.
  - Deja el trozo con `salida_s = en_s` y crea otro, justo detrás (`tras` = el primero), con `entrada_s = en_s` y la
    `salida_s` original. Copia `voz`, `volumen_db`, `duck_db` y `estado`.
  - El ancla y los `tras` que apuntaban al trozo se quedan en la primera mitad.
  - En `cambios`, la nueva mitad lleva `ref_antes: null`.
  - Si alguna mitad no llega a un compás de su sitio (la vista lo rechaza), lanza `ErrorEdicion` con «cada mitad necesita
    al menos N,N s». No deja lote.
- `editar` con `{accion: "dividir", refs: [ref], en_s}`.
- CLI: `montador trozo dividir REF --en S [--json]`.
- `linea.md`: documentar `trozo dividir`. Añadir que Claude divide solo por encargo y dice cómo quedaron las dos mitades.

- [ ] **Paso 1. Tests que fallan:**
  - `test_dividir_en_dos_y_deshacer`
  - `test_dividir_mitad_corta_rechaza_sin_lote`
  - `test_dividir_conserva_ancla_y_tras_en_la_primera`
  - `test_dividir_copia_sonido`
  - `test_api_editar_dividir`
  - `test_cli_trozo_dividir_json`
- [ ] **Paso 2:** comprobar que fallan.
- [ ] **Paso 3:** implementar. `_editar` ya admite trozos nuevos.
- [ ] **Paso 4:** ejecutar la suite completa.
- [ ] **Paso 5. Prueba real** (CLAUDE.md): `claude_de_verdad` sobre una copia del proyecto en el scratchpad, con un encargo:
  «divide en dos el clip X por la mitad». Que lo haga con `trozo dividir` y lo cuente. Como mucho 2 encargos reales.
  Deshacer después.
- [ ] **Paso 6. Commit:** `feat(edicion): dividir un trozo en dos`.

### Task 2: registro de órdenes y transporte con los botones habituales

**Files:**
- Crear: `montador/estudio_web/ordenes.js`.
- Modificar: `index.html` (transporte con SVG y carga de `ordenes.js` antes de `estudio.js`), `estudio.css` y
  `estudio.js` (manejadores de teclado y diálogo «?»).
- Test: `tests/test_estudio_js.py` (`TestOrdenes`, `TestTransporte`).

**Interfaces:**
- `registrar({id, zona, texto, teclas: [string], hacer, disponible?})`.
- `despachar(ev, zona) -> bool`.
- `atajoDe(id) -> string`.
- Zonas: `"linea"` y `"global"`. Ningún atajo actúa si el foco está en `input`, `textarea`, `select` o un
  `contenteditable`.
- Órdenes de la Línea: `reproducir` (Espacio), `atras5` (←), `adelante5` (→), `corte_anterior` (↑),
  `corte_siguiente` (↓), `inicio_segmento` (Inicio), `fin_segmento` (Fin) y `deshacer` (Ctrl+Z, ya existente).
  Las de las tareas siguientes se registran allí.
- Transporte: ⏮ ⏪ ▶/⏸ ⏩ ⏭ 🔁, con SVG en `currentColor`. Cada uno lleva `aria-label`, y su `title` sale de
  `atajoDe`. ▶ cambia a ⏸ al reproducir. 🔁 está desactivado sin marcas (lo activa la Tarea 5).

- [ ] **Paso 1. Tests que fallan:**
  - `test_registro_sin_teclas_duplicadas_por_zona`
  - `test_atajos_no_actuan_en_campos`
  - `test_title_sale_del_registro`
  - `test_ayuda_listada_desde_el_registro`
  - `test_play_cambia_a_pausa`
  - `test_corte_siguiente_y_anterior`, que llevan al inicio del clip siguiente o anterior
  - `test_inicio_y_fin_de_segmento`
- [ ] **Pasos 2 a 4.**
- [ ] **Paso 5. Commit:** `feat(estudio): registro de órdenes y transporte con los botones habituales`.

### Task 3: columna de herramientas y Cuchilla

**Files:**
- Modificar: `index.html`, `estudio.css` y `edicion_linea.js`.
- Test: `TestHerramientas`.

**Interfaces:**
- `L.herramienta ∈ {"seleccion", "recorte", "cuchilla"}`, guardada en `localStorage`.
- Órdenes V, T y C en el registro.
- En Recorte, un `pointerdown` en la mitad izquierda del clip recorta la entrada y en la derecha la salida. Usa la misma
  tabla precalculada de la fase de arrastre.
- La Cuchilla muestra una línea vertical en la capa del fantasma, ajustada al compás (sin ajuste con Mayús), sin trabajo
  extra por `pointermove`.
- Un clic de Cuchilla llama a `editar {accion: "dividir", refs, en_s}`, donde `en_s` es el instante del original bajo el
  puntero. Selecciona después la segunda mitad.

- [ ] **Paso 1. Tests:**
  - `test_herramienta_se_recuerda`
  - `test_v_t_c_cambian_herramienta`
  - `test_recorte_mitad_izquierda_entrada`
  - `test_cuchilla_llama_dividir_con_en_s_ajustado`
  - `test_cuchilla_mayus_sin_ajuste`
  - `test_cuchilla_rechazo_muestra_minimo`
  - `test_pointermove_sin_api_ni_layout`
- [ ] **Pasos 2 a 4.**
- [ ] **Paso 5. Commit:** `feat(estudio): columna de herramientas y cuchilla`.

### Task 4: cabeceras de pista y medidor de mezcla

**Files:**
- Modificar: `index.html` (cabeceras de pista y columna del medidor), `estudio.css` y `estudio.js` (`pintarLinea` aplica
  silencio y ocultación a la vista previa; el medidor se actualiza por fotograma con aritmética y solo escribe al cambiar).
- Test: `TestCabecerasYMedidor`.

**Interfaces:**
- `L.pistas = {v1: {oculta}, a1: {silencio}, a2: {silencio}}` en `localStorage["estudio.pistas"]`.
- Aviso en el transporte: «Vista previa: música silenciada» (o la combinación que corresponda).
- Medidor con dos barras, Música y Voz, en una escala de −40 a 0 dB, a partir de las funciones de nivel de la vista
  previa. Lleva el `title` «Nivel de mezcla (no mide el sonido)».

- [ ] **Paso 1. Tests:**
  - `test_silenciar_musica_solo_vista_previa`: el elemento `audio` queda en `muted` y no hay llamadas a la API.
  - `test_ocultar_v1`
  - `test_pistas_recordadas`
  - `test_aviso_en_transporte`
  - `test_medidor_sigue_duck_y_volumen`
  - `test_medidor_solo_escribe_al_cambiar`
- [ ] **Pasos 2 a 4.**
- [ ] **Paso 5. Commit:** `feat(estudio): cabeceras de pista y medidor de mezcla`.

### Task 5: marcas de entrada y salida, bucle, comprobación real y paquete

**Files:**
- Modificar: `index.html`, `estudio.css`, `estudio.js` (`L.bucle` único, comprobado en `pintarLinea`) y
  `edicion_linea.js` (arrastre de las marcas en la regla).
- Contexto de Claude: añadir `rango: {desde_s, hasta_s}` si hay marcas.
- Test: `TestMarcas`.

**Interfaces:**
- Órdenes I (entrada), O (salida) y Alt+X (quitar).
- `L.marcas = {a, b}`, siempre con `a < b` (se ordenan al fijar la segunda).
- Las marcas se ajustan al compás de la regla (sin ajuste con Mayús).
- Con 🔁 activo y marcas puestas, al llegar a `b` se salta a `a`. El bucle puede abarcar varios segmentos: el cabezal y
  la música se recolocan con el mismo `buscarLinea`.

- [ ] **Paso 1. Tests:**
  - `test_i_o_marcan_en_el_cabezal`
  - `test_marcas_se_ordenan`
  - `test_bucle_vuelve_a_la_entrada`
  - `test_quitar_marcas`
  - `test_arrastrar_marca_ajusta_al_compas`
  - `test_contexto_claude_lleva_rango`
- [ ] **Pasos 2 a 4.**
- [ ] **Paso 5. Comprobación real** en `cargo tauri dev` sobre una copia, a 1280×720:
  - iconos del transporte;
  - columna de herramientas y línea de la Cuchilla;
  - cabeceras;
  - medidor;
  - marcas y bucle.

  Con capturas si es posible (`gdbus` Screencast o capturas del navegador integrado del estudio web, diciendo cuál).
- [ ] **Paso 6. Commit:** `feat(estudio): marcas de entrada y salida con bucle`. Subir la versión a 0.3.0 en
  `tauri.conf.json` y `Cargo.toml`, y reconstruir el `.deb` sin instalar.
