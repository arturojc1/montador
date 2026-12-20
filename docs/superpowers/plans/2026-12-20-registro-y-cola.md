# Registro de la compilación y cola: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** que la compilación cuente lo que hace en un registro plegable bajo la barra y que se puedan encolar compilaciones.

**Architecture:** el motor emite `{"mensaje"}` y memoria en su salida `--progreso`; Rust guarda la cola (y confirma la
final al encolar) y lanza la siguiente al acabar; `compilar.js` pinta el panel, el registro y la cola.

**Tech Stack:** Python 3.14 (`montador/`), Rust/Tauri 2 (`app/src-tauri`), JS sin dependencias (`montador/estudio_web`).

**Spec:** `docs/superpowers/specs/2026-12-20-registro-y-cola-design.md`

## Global Constraints

- Todo en español: nombres, comentarios, commits, textos.
- Nada de bordes ni contornos del color de acento; tokens de `estudio.css`.
- Una final nunca arranca sin un «Sí, renderiza» dado para esa tarea concreta (al encolarla).
- Panel cerrado: cero repintados; memoria leída como mucho cada 2 s; registro de 500 líneas como mucho; cola de 8.
- Tests: `.venv/bin/python -m unittest discover -s tests` (fallos conocidos: `test_rutas_con_apostrofo` y dos de
  `test_voces`); Rust: `cd app/src-tauri && PATH=$HOME/.cargo/bin:$PATH cargo test`.
- Nunca `final --confirmado` sobre un proyecto real; pruebas con datos reales solo en copias en el scratchpad.

## Review Focus

- Una línea no JSON o un `print` en stdout no rompe el flujo (`--progreso` y Rust la ignoran).
- Sin `systemd-run` (sin tope) el motor manda memoria sin `tope`, y fuera de Linux/cgroup v2 no manda memoria y no falla.
- Cancelar la tarea en curso arranca la siguiente de la cola; cambiar de proyecto o cerrar vacía la cola sin arrancar nada.
- Decir «No» al diálogo de una final encolada no la encola.
- Recargar la página con cola: `cola_de_tareas()` la devuelve y el panel la pinta.

---

### Task 1: Motor — mensajes y memoria

**Files:** `montador/render.py`, `montador/montaje.py`, `montador/fotos.py`, `montador/__main__.py`, `tests/test_montaje.py`
(o un `tests/test_registro.py` nuevo).

**Interfaces:**
- Produces: eventos de `--progreso`: `{"mensaje": str}`; los de avance `{"hecho_s","total_s"}` llevan a veces
  `"memoria": {"usada": int, "tope": int | null}` (bytes, como mucho uno cada 2 s).
- `render.MENSAJE = None` (global como `PROGRESO_CODIFICAR`); `render.mensaje(texto: str) -> None`.
- `render.memoria_grupo() -> dict | None`: lee `/proc/self/cgroup` (cgroup v2, línea `0::/ruta`) y de
  `/sys/fs/cgroup<ruta>/` el `anon` de `memory.stat` (usada) y `memory.max` (tope; `"max"` → `None`); `None` si algo falla.
- `__main__._con_progreso` fija `render.MENSAJE` mientras dura la tarea y añade la memoria a los eventos de avance.

**Mensajes** (textos del spec; los títulos de segmento entre «»; duraciones m:ss):
- `final`: «Empieza: exportación 4K|1080p · todo el montaje|segmento «T»|tramo de m:ss a m:ss · extras: a, b» (sin
  extras: sin esa parte). `montar`: «Empieza: previa 540p».
- `_render_segmentos`: «Segmento i de n: «T» (N tomas|fotos, m:ss)» antes de renderizar; si se reutiliza,
  «Segmento «T»: ya estaba hecho, se reutiliza».
- `render.video_por_tandas`: «Tomas a–b de N (tanda k de K)» (fotos: «Fotos …»; añade un parámetro `nombre="Tomas"`).
- `audio_sobre_video`: «Música y voces del segmento». `pico_real_db` en render_segmento: «Midiendo el pico de sonido».
- `unir`: «Uniendo N segmentos sin recodificar» / «Aviso: los fragmentos no tienen los mismos parámetros; se unen recodificando».
- avisos: el `print` de la última tanda y los `avisos` de cada EDL y de `resultado["avisos"]` → «Aviso: …».
- al acabar `final`: «Terminado en X min Y s · «nombre del máster», 1,2 GB»; `montar`: igual con la previa.

- [ ] Tests: con `render.MENSAJE` capturando, un `final`/`montar` de proyecto de prueba (como los tests existentes de
  `test_montaje.py`) produce en orden «Empieza…», «Segmento 1 de …», al menos una «Tomas 1–», y «Terminado en»;
  reutilizado da «ya estaba hecho»; `memoria_grupo` con ficheros falsos (parchea las rutas) da usada y tope, `max`
  → `None`, y ficheros ausentes → `None`; `_con_progreso` emite `{"mensaje"}` como línea JSON.
- [ ] Implementar, pasar la batería entera, commit.

### Task 2: Rust — cola de tareas

**Files:** `app/src-tauri/src/tareas.rs`, `app/src-tauri/src/main.rs`.

**Interfaces:**
- `Tareas` gana `cola: Mutex<VecDeque<Encolada>>`, `Encolada { id: u64, tipo: String, opciones: Option<OpcionesExportar>, texto: String }`.
  `texto`: «Previa 540p» o «Exportación 4K · segmento «dia1» · miniaturas» (reutiliza los nombres de `nombre_extra`).
- `iniciar_confirmado`: si hay tarea en curso y el tipo es `previa` o `final`, encola (la final, tras el diálogo, cuyo
  texto añade « Se compilará cuando acaben las N tareas de delante.»); si la cola tiene 8, error «la cola está llena
  (8 tareas)». Devuelve `Ok(())` en ambos casos. `ligeros` sigue con `YA_HAY`.
- Al emitir `tarea-fin` (en el hilo lector, tras liberar `en_curso`), si la cola no está vacía y no se está
  cancelando por cambio de proyecto, saca la primera y la lanza con `iniciar`; si falla al lanzar, emite `tarea-fin`
  con su error y prueba la siguiente.
- `quitar_de_cola(id) -> bool`, `cola() -> Vec<Value>` (`[{id, tipo, texto}]`); evento `tarea-cola` `{cola: [...]}` cada vez que cambia.
- Cambiar de proyecto o de montador y cerrar (`al_cambiar` / la pregunta de cierre): vaciar la cola **antes** de
  cancelar, para que no arranque la siguiente. El texto de la pregunta de cierre nombra «y N en cola» si las hay.
- Órdenes Tauri: `quitar_de_cola(id: u64) -> bool`, `cola_de_tareas() -> Vec<Value>`; registrar en `invoke_handler`.

- [ ] Tests unitarios: encolar con tarea en curso (usa el `montador` falso que ya usen los tests de `tareas.rs`, o
  un `sh` que duerma); orden de arranque FIFO al acabar; cancelar la en curso arranca la siguiente; vaciar al cambiar
  no arranca nada; final rechazada en el diálogo no encola; tope de 8; `quitar_de_cola`; texto de la confirmación con N delante.
- [ ] Implementar, `cargo test` verde, commit.

### Task 3: Página — panel, registro y cola

**Files:** `montador/estudio_web/compilar.js`, `index.html`, `estudio.css`, `tests/test_estudio_js.py`.

**Interfaces:** consume `tarea-progreso` (ahora con `mensaje` y `memoria`), `tarea-fin`, `tarea-cola`, y las órdenes
`quitar_de_cola`, `cola_de_tareas`.

- `#compilar-texto` pasa a `<button>` con ▸/▾ y `aria-expanded`; `#compilar-registro` (panel desplegable bajo la
  barra, ~420 px, alto máximo ~260 px con desplazamiento) con `#registro-cabecera`, `#registro-lineas` y
  `#registro-cola`. Estado abierto en `localStorage["estudio.registro"]`.
- Registro: `{hora "HH:MM", texto}`; mensajes del motor, más una línea por `paso` de extras/unir/recortar con
  `PASOS_COMPILAR` en mayúscula inicial, más la línea final (fin bien, error o «Cancelada»). Máx. 500. Desplazamiento
  automático solo si estaba al final.
- Cabecera: «Transcurrido m:ss · Quedan ~N min · Memoria 3,4 de 9,5 GB» (restante solo con pct ≥ 3 y ≥ 20 s;
  «Quedan menos de 1 min» por debajo; memoria con una cifra decimal en GB, sin tope «Memoria 3,4 GB»). El reloj se
  refresca cada segundo solo con el panel abierto y una tarea en curso.
- Al acabar, el registro de esa tarea se guarda; `#compilar-fin` gana «Ver registro» que muestra/oculta un `<pre>` con él.
- Cola: mientras hay tarea, el botón «Compilar ▾» no se desactiva; «Previa (540p)» y el diálogo de exportar
  («Añadir a la cola» en vez de «Exportar») invocan `compilar` igual que hoy (Rust decide encolar). «En cola» lista
  `texto` con un botón × (`quitar_de_cola`) y la nota gris «Cada una se compila tal como esté el montaje cuando le
  toque.». Al cargar en la app, pide `cola_de_tareas()`. Un `tarea-fin` seguido del arranque de la siguiente empieza un registro nuevo.
- Sin bordes de acento; tokens de `estudio.css`; tema claro y oscuro.

- [ ] Tests en `tests/test_estudio_js.py` con el arnés de compilar existente: mensaje → línea con hora; panel cerrado
  no pinta líneas; abrir recuerda en localStorage; cabecera con transcurrido, restante y memoria; tope 500; `tarea-cola`
  pinta filas y × llama a `quitar_de_cola`; con tarea en curso el botón sigue activo y el diálogo dice «Añadir a la
  cola»; «Ver registro» tras el fin.
- [ ] Implementar, batería entera, commit. Subir versión a 0.4.1 (`tauri.conf.json`, `Cargo.toml`) y compilar el `.deb`.
