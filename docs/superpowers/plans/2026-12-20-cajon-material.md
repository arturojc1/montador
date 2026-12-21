# Fase C: cajón de material: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** ver todo el material del segmento en la Línea e insertar, sustituir y probar tomas desde ahí.

**Architecture:** órdenes de motor nuevas (`segmento material`, `trozo nuevo`, `trozo sustituir`) sobre `_editar` (lotes y deshacer); la página pinta el cajón y llama a la op `editar`.

**Tech Stack:** Python 3.14 (`montador/`), JS sin dependencias (`montador/estudio_web/`), Tauri 2.

**Spec:** `docs/superpowers/specs/2026-12-20-cajon-material-design.md`

## Global Constraints

- Todo en español. Nada de bordes ni contornos del color de acento; tokens de `estudio.css`; claro y oscuro.
- Toda edición por `_editar`/lotes: deshacible y rehacible.
- Fluidez: cajón cerrado = coste cero; nada por fotograma; miniaturas perezosas; DOM virtualizado con muchas fichas.
- Los originales no se tocan; pruebas con datos reales en la copia del scratchpad.
- Tests Python con `/home/arturojc/Vídeos/montador/.venv/bin/python -m unittest discover -s tests` (fallos conocidos: dos de `test_voces`); Rust con `cd app/src-tauri && PATH=$HOME/.cargo/bin:$PATH cargo test`.
- Versión de la app 0.6.0 al final.

## Review Focus

- Insertar en un segmento ya lleno: el motor acorta otros clips y lo dice; no rompe el cuadre con la música.
- Sustituir por un vídeo más corto que el hueco: aviso y duración posible, sin error.
- Un vídeo cuyo trozo elegido ya cubre todo: «nuevo» rechaza el solape con un mensaje claro.
- Cambiar de segmento con el cajón abierto: las fichas cambian sin parpadeo ni peticiones repetidas.
- Deshacer tras insertar o sustituir devuelve exactamente lo de antes.

---

### Task 1: Motor — material, nuevo y sustituir

**Files:** `montador/edicion.py`, `montador/api.py`, `montador/__main__.py`, `montador/claude/linea.md`, tests (`tests/test_edicion.py`, `tests/test_cli_edicion.py`, `tests/test_api.py`).

**Interfaces:**
- `edicion.material(d, sid) -> list[dict]` (forma del spec); op `material {sid}`; CLI `montador segmento material SID --json`.
- `edicion.nuevo(d, sid, archivo, entrada_s, salida_s=None, duracion_s=None, compases=None, voz=False, tras=None, inicio=False) -> dict` (resultado como las demás ediciones).
- `edicion.sustituir(d, ref, por_ref=None, por_archivo=None, entrada_s=None) -> dict`.
- Acciones `nuevo` y `sustituir` en la op `editar` (mismos campos).
- CLI `montador trozo nuevo …` y `montador trozo sustituir …` como en el spec.

- [ ] Tests: material ordenado, con rangos por estado y vídeos sin trozos; nuevo con salida/duración/compases, en su hora/tras/inicio, rechazos (fuera del material, fuera del vídeo, solape con elegido); sustituir por ref y por archivo, conserva sitio y ancla, el viejo queda propuesto, vídeo corto con aviso; deshacer y rehacer de ambos; op `editar` con las dos acciones; CLI.
- [ ] Implementar, batería, commit. (El controlador hace la prueba con el `claude` real.)

### Task 2: Página — el cajón

**Files:** `montador/estudio_web/index.html`, `estudio.js` (o un `cajon.js` nuevo cargado tras `estudio.js`), `estudio.css`, `tests/test_estudio_js.py`.

**Interfaces:** consume la op `material` (añadir a `rutaAOp`: `GET /api/material?sid=` → `{op:"material", args:{sid}}`, y la ruta en `estudio.py`).

- [ ] Franja plegable bajo la barra de la Línea (estado guardado), fichas del segmento bajo el cabezal, miniatura perezosa, hora, duración, barra de rangos por estado, atenuado si está en el montaje, «sin usar» si no; virtualizado con > 40 fichas; clic previsualiza en el monitor.
- [ ] Tests con el arnés: pinta fichas y barras; cambia al cruzar de segmento sin repetir peticiones; cerrado no pide nada.
- [ ] Batería, commit; capturas en WebKitGTK (claro y oscuro).

### Task 3: Página — insertar, sustituir, alternativas y probar

**Files:** `estudio.js`/`cajon.js`, `edicion_linea.js`, `estudio.css`, tests.

- [ ] Arrastrar ficha a un hueco → inserta (propuesto existente: estado + mover; si no, `nuevo` con 2 compases desde la primera parte libre); soltar sobre clip → `sustituir`; línea de inserción; recarga y avisos como en las demás ediciones.
- [ ] Alternativas resaltadas con un clip elegido (mismo vídeo o ±2 min de grabación).
- [ ] «Probar»: el candidato en bucle en el monitor durante lo que dura el hueco (con la música si es viable) y «Usar aquí» que sustituye.
- [ ] Tests: cada gesto manda la acción correcta con los campos correctos; alternativas; probar no edita nada.
- [ ] Batería, commit; versión 0.6.0 (`tauri.conf.json`, `Cargo.toml`, `Cargo.lock`); documentación de usuario (`README.md`, `docs/GUIA.md`, `app/README.md`) con el cajón.
