# La Línea como editor, fase A (distribución): plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** que la pestaña Línea ocupe la ventana sin huecos ni recortes, con el inspector en dos columnas y secciones plegables,
una sola barra de transporte bajo el monitor y la barra de la línea agrupada.

**Architecture:** solo interfaz: `montador/estudio_web/{index.html, estudio.css, estudio.js, inspector.js}`. Sin cambios en el
motor ni en Rust.

**Spec:** `docs/superpowers/specs/2026-12-18-linea-editor-design.md`

## Global Constraints

- Todo en español; tokens de `estudio.css`; ningún borde ni contorno de color de acento.
- Sin trabajo nuevo por fotograma ni por `pointermove`; el inspector se repinta solo al cambiar la selección o recargar.
- Se conservan los divisores, sus mínimos y `localStorage["estudio.paneles"]`.
- Sin recortes a 1280×720 ni a 1440×900 con zoom de interfaz 1,2; inspector ≥ 260 px.
- Tests: `.venv/bin/python -m unittest tests.test_estudio_js` (el resto de la suite igual que antes) y `node --check`.

## Review Focus

1. Ventana estrecha (1280 px, zoom 1,2) con Claude abierto: nada se corta y la línea de tiempo sigue usable (Tarea 1).
2. Arrastrar los divisores tras el cambio de rejilla: los mínimos y lo guardado siguen funcionando (Tarea 1).
3. Un clip sin sonido: la sección Sonido muestra solo la casilla y la nota (Tarea 2).
4. Secciones plegadas que se recuerdan entre recargas y entre clips (Tarea 2).

---

### Task 1: rejilla a pantalla completa, monitor, barra de transporte y barra de la línea

**Files:** `index.html`, `estudio.css`, `estudio.js` · Test: `tests/test_estudio_js.py` (`TestDistribucionLinea`)

- [ ] **Paso 1: tests que fallan.**
  - `test_barra_de_estado_oculta_sin_mensaje`: la `.barra` de `#p-linea` está oculta sin mensaje y se ve con un error.
  - `test_transporte_una_fila`: `#lin-tiempo` muestra «m:ss,d / m:ss,d»; el segmento y el clip están en `#lin-actual` con
    `title` completo.
  - `test_sin_nota_de_atajos_y_boton_ayuda`: no existe la `.nota` de atajos; «?» abre `role=dialog` con la lista y Escape
    la cierra.
  - `test_barra_linea_agrupada`: tres `.grupo` (zoom; Deshacer + Recargar; Seguir + Calidad) y «Recargar» ya no está
    en la barra superior.
  - `test_paneles_siguen_funcionando`: los tests de divisores existentes, adaptados si cambian los selectores.
- [ ] **Paso 2:** comprobar que fallan.
- [ ] **Paso 3: implementar.**
  - `#p-linea` como rejilla de altura de ventana: zona de trabajo (`minmax(200px,1fr)`), divisor y línea
    (`var(--p-linea)`).
  - `.lin-pantalla` llena su celda (`object-fit: contain`), sin la fórmula `100vh - …`.
  - Transporte de 36 px en una fila.
  - Grupos con hilo de 1 px (`--hilo-f`) que pasan a otra línea si no caben.
- [ ] **Paso 4:** tests y `node --check` en verde.
- [ ] **Paso 5: commit** `feat(estudio): la Línea a pantalla completa con una barra de transporte`.

### Task 2: inspector en dos columnas con secciones plegables, y segmentos en el lateral

**Files:** `inspector.js`, `index.html`, `estudio.css`, `estudio.js` (lista de segmentos) · Test: `tests/test_estudio_js.py`
(`TestInspector`, adaptado)

- [ ] **Paso 1: tests que fallan.**
  - `test_filas_de_dos_columnas`: cada campo es una fila con etiqueta y valor; los valores de los deslizadores están en la
    misma fila.
  - `test_secciones_plegables_recordadas`: Clip, Sonido, Montaje y Segmentos son `<details>`; plegar una se guarda en
    `localStorage` y se respeta al cambiar de clip y al recargar.
  - `test_sin_sonido_oculta_controles`: un clip sin sonido muestra solo «Con sonido» y «Este clip no lleva sonido»; no
    existen en el DOM los deslizadores de volumen y fundidos ni «Música bajo el clip».
  - `test_clip_cabecera`: miniatura de 96 px con el archivo en una línea con «…» y el `title` completo.
  - `test_segmentos_en_seccion`: la lista de segmentos está dentro de la sección «Segmentos»; un clic lleva el cabezal
    como antes.
  - Los tests existentes del inspector siguen pasando, adaptados solo en selectores.
- [ ] **Paso 2:** comprobar que fallan.
- [ ] **Paso 3: implementar.**
- [ ] **Paso 4:** tests en verde.
- [ ] **Paso 5: comprobación real.**
  - Arrancar `cargo tauri dev` con `MONTADOR_PROYECTO` apuntando a una copia en el scratchpad.
  - Hacer capturas a 1280×720 y a 1440×900 con zoom 1,2, con un clip con sonido seleccionado, uno sin sonido y una foto.
  - Guardar las capturas en el scratchpad y anotar en el informe lo que se ve.
  - Si no se pueden hacer capturas de la app, sustituir por el estudio web en el navegador y decirlo.
- [ ] **Paso 6: commit** `feat(estudio): inspector en dos columnas con secciones plegables`; reconstruir el `.deb` sin
  instalar.
