# Pulido de la Línea: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** bordes de clip claros, texto centrado en toda la app, deshacer/rehacer con iconos, confirmaciones al cancelar y quitar de la cola, y una onda de música precisa a cualquier zoom.

**Architecture:** rehacer y picos en el motor Python; la página (`montador/estudio_web/`) pinta clips, onda, botones y confirmaciones; `claude.rs` solo gana el permiso de `montador rehacer`.

**Tech Stack:** Python 3.14 + numpy + ffmpeg; JS sin dependencias; Rust/Tauri 2 (una línea).

**Spec:** `docs/superpowers/specs/2026-12-20-pulido-linea-design.md`

## Global Constraints

- Todo en español: nombres, comentarios, commits, textos de interfaz.
- Nada de bordes ni contornos del color de acento (ni en el foco); tokens de `estudio.css`; tema claro y oscuro.
- Fluidez: nada de trabajo nuevo por fotograma ni por `pointermove` salvo lo imprescindible del arrastre; redibujos de onda solo con cambios de zoom/desplazamiento/datos.
- Los originales no se tocan; pruebas con datos reales solo en copias en el scratchpad.
- Tests Python: `.venv/bin/python -m unittest discover -s tests` (si el worktree no tiene `.venv`, usar `/home/arturojc/Vídeos/montador/.venv/bin/python` solo para ejecutar). Fallos conocidos: dos errores de `test_voces` y a veces `test_rutas_con_apostrofo`. Rust: `cd app/src-tauri && PATH=$HOME/.cargo/bin:$PATH cargo test`.

## Review Focus

- Rehacer tras una edición nueva no debe resucitar el estado deshecho (la pila de rehacer se vacía).
- Una canción sin copia mp3 o con picos corruptos: la Línea dibuja la energía de hoy, sin errores.
- Zoom máximo y mínimo de la Línea: la onda no muestra bloques ni huecos y el desplazamiento sigue fluido.
- `text-box` no cambia la altura de los controles ni recorta letras con tilde («Á») ni descendentes («g», «ñ»).
- Las asas y la franja no impiden mover un clip muy estrecho.

---

### Task 1: Motor — rehacer

**Files:** `montador/edicion.py`, `montador/__main__.py`, `montador/api.py`, `montador/claude/linea.md`, `app/src-tauri/src/claude.rs`, tests (`tests/test_edicion.py` o el que tenga los de deshacer).

**Interfaces:**
- `edicion.rehacer(d, forzar=False) -> dict` (misma forma de resultado que `deshacer`); `edicion.hay_rehacer(d) -> bool`.
- `edicion.deshacer` guarda antes el estado actual de los ficheros del lote en `.cache/deshacer/<lote>/rehacer/` (con sus hashes) y apila el lote en la pila de rehacer; abrir un lote nuevo (cualquier edición) vacía la pila.
- CLI `montador rehacer [--forzar] [--json]`, que respeta `MONTADOR_SIN_FORZAR` igual que `deshacer`. Op `rehacer` en `api.py`; la respuesta de `deshacer`/`rehacer` (y donde la página consulte el estado, p. ej. `/api/linea` o una op `pila`) dice `{"hay_deshacer": bool, "hay_rehacer": bool}`.
- `claude.rs`: añadir `"Bash(montador rehacer:*)"` junto a deshacer. `linea.md`: «Rehaz eso»: `montador rehacer --json`.

- [ ] Tests: deshacer → rehacer devuelve los ficheros al estado de después; dos deshacer → dos rehacer en orden inverso; deshacer → edición nueva → rehacer da error «no hay nada que rehacer»; rehacer con ficheros cambiados desde el deshacer da error salvo `forzar`; `MONTADOR_SIN_FORZAR` rechaza `rehacer --forzar`; test Rust de los permisos si existe uno para la lista.
- [ ] Implementar, batería, commit. (La prueba con el `claude` real la hace el controlador.)

### Task 2: Motor — picos de onda

**Files:** `montador/musica.py` (o un `montador/picos.py` nuevo), `montador/api.py`, tests.

**Interfaces:**
- `picos.generar(ruta_audio, destino) -> None`: ffmpeg decodifica a PCM mono s16 (`-ac 1 -ar 8000 -f s16le -`), numpy agrupa en bloques de 40 muestras (200 pares/s) y escribe `destino`: cabecera `b"PICOS1"` + uint16 pares/s + uint32 número de pares, y luego int8 [mín, máx] intercalados (escala ±127 respecto al pico absoluto del fichero). Escritura atómica.
- Ruta: `audio/<nombre>.picos` junto a la copia `audio/<nombre>.mp3` (mismo nombre base). Se genera en `musica analizar` tras crear la copia, y bajo demanda con la op `picos` `{"audio": "audio/<f>.mp3"} -> {"picos": "audio/<f>.picos"}` (valida la ruta como `_audio`; si falta, la genera).
- La página debe poder descargar `audio/<f>.picos` por el mismo camino que la copia mp3 (estudio web y servidor de medios de la app: comprueba que sirven cualquier fichero de `audio/` o amplíalo con el tipo `application/octet-stream`).

- [ ] Tests: generar sobre un audio sintético corto (un seno con silencio: los pares del silencio ≈0 y los del seno cerca de ±127), cabecera correcta, longitud = duración×200; op `picos` genera si falta y rechaza rutas fuera de `audio/`; `musica analizar` lo deja junto a la copia.
- [ ] Implementar, batería, commit.

### Task 3: Página — onda nueva

**Files:** `montador/estudio_web/estudio.js` (`dibujarOndaLinea` y su carga), tests en `tests/test_estudio_js.py`.

**Interfaces:** consume `audio/<f>.picos` (Task 2) y la op `picos`; los datos de cada tramo de música (`s.musica.audio`, `desde_s`, `duracion_s`).

- [ ] `leerPicos(buffer) -> {porSeg, min: Int8Array, max: Int8Array}`; caché por ruta; petición única por canción.
- [ ] Dibujo de la parte visible: por píxel, mín y máx de los pares del intervalo (envolvente rellena); si el píxel abarca < 1 par, línea interpolada; realce `sqrt` de la amplitud; envolvente de volumen y compases como hoy; sin picos, la energía de hoy.
- [ ] Tests: `leerPicos` con un buffer construido; la reducción por píxel da el mín/máx correcto en un caso pequeño; a mucho zoom no hay rectángulos más anchos que 1 px (se usa la línea); sin picos cae a la energía.
- [ ] Batería, commit.

### Task 4: Página — bordes de clip y texto centrado

**Files:** `montador/estudio_web/estudio.css`, `estudio.js`/`edicion_linea.js` (lo mínimo para la franja, las asas y la línea de inserción), `index.html` si hace falta, tests.

- [ ] Clips: hueco de 2 px, franja superior con el nombre, asas visibles al pasar el ratón (agarre 10 px; 4 px si el clip mide < 30 px), línea de inserción al mover; sin acento.
- [ ] `text-box: trim-both cap alphabetic` en botones, pestañas, `select`, insignias, etiquetas y filas de una línea, ajustando rellenos para mantener alturas; no en párrafos.
- [ ] Tests de JS si cambia lógica (asas estrechas, línea de inserción); el resto es CSS.
- [ ] Batería, commit. Capturas de la Línea en claro y oscuro con el estudio web sobre la copia que dé el controlador.

### Task 5: Página — deshacer/rehacer y confirmaciones

**Files:** `montador/estudio_web/index.html`, `estudio.js`, `ordenes.js`, `compilar.js`, `estudio.css`, tests.

- [ ] Botones de icono ↶ ↷ (SVG propios en línea) en lugar de «Deshacer», con `title`/`aria-label` «Deshacer (Ctrl+Z)» y «Rehacer (Ctrl+Mayús+Z)»; en `ordenes.js`; atajos Ctrl+Z, Ctrl+Mayús+Z, Ctrl+Y; rehacer desactivado sin nada que rehacer (Task 1).
- [ ] «Cancelar» de la compilación pide confirmación en la página: «¿Cancelar la exportación? Lleva N min y se perderá lo hecho.» (previa: «¿Cancelar la previa? …»), botones «Sí, cancelar» y «No».
- [ ] La × de la cola pasa a «¿Quitar? Sí · No» en su fila; vuelve a la × a los 4 s.
- [ ] Tests de cada uno en `tests/test_estudio_js.py`. Versión de la app a 0.5.2 (`tauri.conf.json`, `Cargo.toml`, `Cargo.lock`).
- [ ] Batería, commit.

### Task 6: Nada cortado al 100 % en ninguna pestaña

Petición de Arturo: «Revisa que en todas las secciones, al 100 % de zoom, no se corten elementos que aparezcan en pantalla.»

**Files:** `montador/estudio_web/estudio.css` (y el HTML/JS mínimo que haga falta).

- [ ] Con el estudio web sobre la copia del controlador, recorrer Inicio, Escenas, Frases, Fotos, Música y Línea (con el panel de Claude visible y oculto, el diálogo Exportar, el menú Compilar, el panel de registro y la cola, y el inspector con un clip, una foto y varios elegidos) a 100 % de zoom en 1366×768, 1280×720 y 1920×1080, temas claro y oscuro.
- [ ] Buscar por script además de a ojo: elementos visibles con `scrollWidth > clientWidth` o `scrollHeight > clientHeight` sin desplazamiento previsto, textos recortados sin «…» ni `title`, controles fuera del viewport, botones partidos en dos líneas.
- [ ] Arreglar cada caso (envolver, «…» con `title`, `min-width`, desplazamiento donde toque), sin cambiar el diseño ni los colores. Lista de antes y después en el informe, con capturas.
- [ ] Batería, commit.
