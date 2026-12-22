# Banco de fluidez: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** medir si los efectos y la interfaz cargada limitan la reproducción fluida de la Línea, con un montaje de prueba generado, instrumentación en la página y un ejecutor que genera el informe.

**Spec:** `docs/superpowers/specs/2026-12-21-banco-de-fluidez-design.md`

## Global Constraints
- Todo en español. No tocar el proyecto real ni sus originales: el banco se genera desde una COPIA.
- El modo banco no añade trabajo cuando no está activo (sin `?banco=1` ni `MONTADOR_BANCO`, la página se comporta igual).
- Tests Python: `/home/arturojc/Vídeos/montador/.venv/bin/python -m unittest discover -s tests` (fallos conocidos: dos de `test_voces`).

### Task B1: generador del montaje paralelo
**Files:** `montador/banco.py` (nuevo), `montador/__main__.py` (subcomando `banco crear`), `tests/test_banco.py`.
- [ ] `montador banco crear --desde COPIA --destino CARPETA [--niveles N0,N1,…,F1] [--proxies 540]`: proyecto nuevo en `CARPETA` con `proyecto.json`, `catalogo.json`/`musica.json`/`audio`/`proxies`/`frases.json` (enlaces simbólicos o copia ligera a los de la COPIA; nunca escribe en `--desde`), y `estudio/<nivel>.json` con un segmento de clips de 60 s por nivel (tabla del spec: N0 base, N1 fundidos, N2 zoom, N3 ambiente, N4 todo, N5 todo con clips de 1 s, N6 como N5 más marca `interfaz_cargada` en el proyecto de prueba, F0/F1 fotos). Los trozos salen de los clips de la COPIA con proxy, repartidos sin repetir mucho; la música es la de la COPIA.
- [ ] Los campos de efecto (`sonido`, `zoom`, `zoom_pct`, `fundido_img_entrada_s`, `fundido_img_salida_s`; ver `docs/superpowers/specs/2026-12-21-efectos-design.md`) se escriben solo si existen en `elecciones.CAMPOS`; si aún no existen, los niveles con efectos se generan sin ellos y se avisa («niveles con efectos pendientes de la rama efectos»).
- [ ] Tests: genera N0 y N5 desde un proyecto de prueba mínimo, no modifica el origen (hashes), cada segmento dura 60 s ± un compás, N5 tiene clips de ~1 s.

### Task B2: modo banco de la página
**Files:** `montador/estudio_web/banco.js` (nuevo), `index.html` (una línea de script), `api.py` (op `banco_guardar`), `estudio.py` si hace falta, tests.
- [ ] Con `?banco=1` (o `MONTADOR_BANCO` visible para la página en la app: mira cómo se pasa `MONTADOR_PROYECTO`), abre la Línea, y para cada segmento de nivel: salta al inicio, reproduce 5 s de calentamiento descartados y mide hasta el final del segmento: intervalos de `requestVideoFrameCallback` del `<video>` delante (p50/p95/p99/máx, cuántos > 60 y > 80 ms), `getVideoPlaybackQuality()`, latencia de cada cruce de clip (usa `L.cambio` de `pintarLinea` sin modificar su lógica; engancha medición con un hook mínimo), jitter de `requestAnimationFrame`, tareas largas (`PerformanceObserver` `longtask`), deriva `#lin-audio.currentTime` vs tiempo de la Línea.
- [ ] Guarda un JSON por nivel con la op `banco_guardar` en `<proyecto>/.cache/banco/<fecha>-<nivel>.json` (valida el nombre; solo en proyectos con la marca `banco: true` en `proyecto.json`).
- [ ] Sin el flag, la página se comporta exactamente igual (test).

### Task B3: ejecutor e informe
**Files:** `tools/banco/ejecutar.sh`, `tools/banco/informe.py`, `tests/test_banco_informe.py`.
- [ ] `ejecutar.sh PROYECTO_BANCO [--sin-limite]`: arranca el estudio/app sobre el banco con `MONTADOR_BANCO=1` bajo `systemd-run --user --scope -p CPUQuota=200%` (y una pasada sin límite), muestrea cada 500 ms CPU y memoria residente del proceso web (`WebKitWebProcess`, por PID, nunca `pkill -f`), espera a que estén los JSON y llama al informe.
- [ ] `informe.py`: lee los JSON y las muestras, escribe `docs/investigacion/…` un informe Markdown con la tabla por nivel, el margen de cada efecto respecto a N0 y el veredicto contra los umbrales del spec. Test con JSON de ejemplo.
- [ ] Documento breve `tools/banco/LEEME.md` con cómo lanzarlo (necesita la sesión gráfica; avisar antes de abrir la ventana).
