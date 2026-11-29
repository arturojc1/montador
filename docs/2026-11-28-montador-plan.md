# Montador — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Una caja de herramientas `montador` y una skill `montaje-video`. Con ellas, Arturo pasa carpetas de material y Claude cataloga, propone en un estudio interactivo, monta en baja y renderiza la versión final sin tocar código.

**Architecture:**
- Paquete Python `montador/` con un CLI de subcomandos (`nuevo`, `catalogar`, `musica`, `proponer`, `estudio`, `montar`, `final`).
- El estado de cada montaje vive en ficheros JSON dentro de `<viaje>/montaje/`, que tiene su propio repositorio git local.
- Se generalizan las herramientas de Suiza '26 (`Suiza '26/Montaje/herramientas/` y `Suiza '26/Catalogo/_scripts/`). Se leen como referencia y **no se modifican**.
- El estudio es un servidor de la librería estándar más una página HTML/JS sin librerías.

**Tech Stack:**
- Python 3 (stdlib), numpy y faster_whisper (`small`, desde la caché).
- ffmpeg y ffprobe.
- HTML/CSS/JS sin dependencias.
- `unittest`.

**Spec:** `docs/2026-11-28-montador-diseno.md`. Incluye la sección «Precisiones», que manda sobre el resto.

## Global Constraints
- La raíz de la caja es `/home/arturojc/Vídeos/montador/`, con su propio `git init`. Contiene:
  - el paquete `montador/`;
  - los tests en `tests/`;
  - el lanzador `bin/montador`, un script bash que ejecuta `"${MONTADOR_PYTHON:-/home/arturojc/Vídeos/Suiza '26/Montaje/.venv/bin/python}" -I -m montador "$@"` con `PYTHONPATH` apuntando a la raíz.
- **No se instala nada.** Sin Pillow y sin pip. Las imágenes se procesan con ffmpeg y ffprobe (EXIF de fotos con `ffprobe -show_entries format_tags:stream_tags`, más la fecha del nombre como respaldo). Whisper solo con el modelo `small` de la caché.
- **Los originales nunca se mueven, renombran, copian ni modifican.** Los proyectos los referencian por ruta absoluta.
- Proyecto en `<carpeta>/montaje/` con:
  - `proyecto.json`, `catalogo.json`, `musica.json`, `estudio/` y `edl/`, todos versionados;
  - `proxies/`, `hojas/`, `previas/`, `audio/` y `.cache/` en `.gitignore`.
- No se guarda GPS.
- `proyecto.json` (campos mínimos):
  - `titulo`;
  - `carpetas` (rutas);
  - `carpetas_musica`;
  - `idioma` (por defecto `"es"`);
  - `corte_dia` (por defecto `"06:00"`);
  - `desfases`: `{carpeta_o_camara: horas}`;
  - `transicion`: `{"tipo": "fundido"|"corte", "dur_s": 0.5}`;
  - `titulo_inicial` y `rotulo_final` (por defecto `""`);
  - `segmentos`: lista de `{id, tipo: "clips"|"fotos", titulo, dias|archivos, cancion, excluidos: []}`.
- Mezcla de audio:
  - voces con la música bajada **−14 dB**;
  - fundido de entrada de **0,4 s** y de salida de **3,0 s**, que acaba en `total`;
  - limitador a **−2 dBFS**;
  - la salida final debe dar un pico real ≤ −1 dBTP.
- Entre segmentos: fundido a negro en silencio de **0,5 s** (`transicion`).
- Segmento de fotos:
  - **2 compases** por foto por defecto;
  - zoom lento **subpíxel**, sin temblor;
  - la última foto se mantiene **~12 s**.
- Salidas en `/home/arturojc/Vídeos/Montajes/<titulo>/`:
  - «<titulo> vN.mp4» (1080p, 25 fps, yuv420p, AAC);
  - «<titulo> vN (previsualización 540p).mp4»;
  - «<titulo> vN (móvil).mp4» (720p, ~3,5 Mbps);
  - «<titulo> vN.mlt».

  N es la siguiente versión libre. Nunca se sobrescribe y nunca se usa «(anterior)». El movimiento final es exclusivo (`os.link` + `unlink`).
- `montar --baja` produce solo 540p dentro de `previas/`. `final` es el único comando que escribe en `Montajes/`, y lo hace solo con `--confirmado`.
- Estudio:
  - escucha solo en **127.0.0.1**, puerto **8766** por defecto;
  - comprueba la cabecera Host;
  - los POST van en JSON;
  - Range para los proxies y el audio;
  - rechaza `..`, rutas absolutas y travesía codificada;
  - sirve solo la página, `proxies/`, `audio/`, `hojas/` (solo jpg, para las miniaturas de las fotos) y la API.
- Interfaz, mensajes y commits en español. Los commits terminan con `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Tests con `python3 -I -m unittest discover -s tests` desde `montador/`. Los que necesitan numpy o whisper se saltan si no están. Para los de extremo a extremo hay una fixture sintética generada con ffmpeg (clips `testsrc` de 6 s con `sine`, dos fotos `color` y una canción `sine` con clics cada 0,5 s).

## Review Focus
1. **Material sin fecha o con fechas incoherentes**, por ejemplo una foto de WhatsApp sin EXIF o un móvil en UTC frente a una GoPro en hora local. Tiene que salir una fecha razonable y un aviso en el catálogo, nunca un fallo. Test en la Task 2.
2. **Ficheros que no son medios o están corruptos dentro de las carpetas** (.txt, .lrv, .thm, un mp4 truncado). Se ignoran o se marcan como `problema` y el resto se cataloga igual. Test en la Task 2.
3. **Nombres con espacios, tildes y apóstrofos** («Suiza '26», «Día 1»). Las rutas funcionan en el CLI, en ffmpeg (escapado de filtros y concat) y en el servidor. Test en las Tasks 1 y 6.
4. **Repetir un comando** (`catalogar` dos veces, `montar --baja` dos veces) no duplica entradas, no rehace proxies que ya existen y no pisa versiones. Test en las Tasks 2 y 6.
5. **Una canción con la rejilla dudosa o sin estribillo claro.** Queda marcada como `revisar` y se puede corregir con `musica ajustar`, sin que nada se rompa aguas abajo. Test en la Task 4.

---

### Task 1: Esqueleto, proyecto y versiones

**Files:**
- Create: `montador/__init__.py`, `montador/__main__.py` (CLI con argparse), `montador/proyecto.py`, `bin/montador`, `.gitignore` y `tests/test_proyecto.py`.

**Interfaces:**
- Produces:
  - `proyecto.nuevo(titulo: str, carpetas: list[str], destino: str|None=None, carpetas_musica: list[str]=()) -> str`: crea `<destino or carpetas[0]>/montaje/` con `proyecto.json` por defecto, `.gitignore` y `git init`, y devuelve la ruta. Si ya existe un `proyecto.json`, falla.
  - `proyecto.cargar(dir) -> dict` y `proyecto.guardar(dir, p) -> None` (atómico).
  - `proyecto.siguiente_version(salida_dir, titulo) -> int`.
  - `proyecto.rutas_salida(titulo, version, salida_dir=MONTAJES) -> dict` (`final`, `previa`, `movil`, `mlt`).
  - `proyecto.mover_sin_pisar(origen, destino) -> None`.
  - `MONTAJES = "/home/arturojc/Vídeos/Montajes"`.
  - CLI: `montador nuevo "<titulo>" <carpeta>... [--destino D] [--musica M...]`.

- [ ] **Step 1: Tests**
  - `test_nuevo_crea_estructura_y_git`: crea `proyecto.json` con los valores por defecto de las Global Constraints, `.gitignore` y `.git/`.
  - `test_nuevo_no_toca_los_originales`: compara el listado y los mtime de la carpeta de origen antes y después.
  - `test_nuevo_falla_si_ya_existe`.
  - `test_siguiente_version_salta_las_existentes`: existen v1 y v3, así que devuelve 4.
  - `test_mover_sin_pisar_falla_si_existe`.
  - `test_rutas_con_apostrofo_y_tildes`: con «Viaje 'Día 1'».
- [ ] **Step 2:** comprueba que fallan. Después implementa, y comprueba que pasan.
- [ ] **Step 3:** `git init` de la caja, primer commit.

### Task 2: Catálogo (metadatos, fechas, proxies y hojas)

**Files:**
- Create: `montador/catalogo.py` y `tests/test_catalogo.py`.
- Create: `tests/fixtures.py`, que genera el mini proyecto sintético con ffmpeg en un temporal.

**Interfaces:**
- Consumes: `proyecto.cargar` y `proyecto.guardar`.
- Produces:
  - `catalogo.escanear(p) -> list[dict]`: una entrada por fichero de las carpetas, con `archivo` (ruta relativa a su carpeta de origen), `ruta`, `carpeta`, `tipo` (`video`, `foto` o `audio`), `duracion_s`, `resolucion`, `fps`, `fecha` (ISO local, ya con el desfase), `fuente_fecha` (`exif`, `metadatos`, `nombre` o `mtime`), `dia` (entero desde 1, según `corte_dia`), `problemas: []`. Deja vacíos los campos que escribe Claude: `descripcion`, `momentos`, `calidad` y `etiquetas`.
  - `catalogo.desajustes(entradas) -> list[str]`: propuestas de desfase, por ejemplo una carpeta cuyas horas difieren en un número exacto de horas de otra el mismo día, o fechas UTC.
  - `catalogo.proxies(p, entradas) -> None`: 768×432 h264 con AAC en `proxies/<nombre>.mp4`. Si el proxy ya existe y es más reciente que el original, no lo rehace.
  - `catalogo.hojas(p, entradas) -> None`: `hojas/<nombre>.jpg`, 4×3 fotogramas repartidos con tiempos rotulados.
  - `catalogo.fusionar(viejo, nuevo) -> list[dict]`: al volver a catalogar, conserva los campos que escribió Claude.
  - CLI: `montador catalogar [--sin-proxies]` (en el directorio del proyecto o con `--proyecto`). Escribe `catalogo.json` e imprime el resumen y los desajustes.

- [ ] **Step 1: Tests**, con la fixture:
  - `test_escanear_tipos_y_duraciones`;
  - `test_ignora_no_medios_y_marca_corruptos`: un `.txt` y un `.lrv` se ignoran, y un mp4 truncado lleva `problemas`;
  - `test_fecha_del_nombre_si_no_hay_exif`: `IMG-20261111-WA0030.jpg` da 2026-11-11;
  - `test_corte_dia`: 02:00 cuenta como el día anterior;
  - `test_desfase_por_carpeta`;
  - `test_desajustes_detecta_horas_exactas`;
  - `test_catalogar_dos_veces_conserva_descripciones_y_no_duplica`;
  - `test_proxies_no_se_rehacen`, comparando el mtime.
- [ ] **Step 2:** comprueba que fallan. Implementa a partir de `Suiza '26/Catalogo/_scripts/metadatos.py` y `hojas.py`, sin GPS. Comprueba que pasan.
- [ ] **Step 3: Commit.**

### Task 3: Voces y frases destacadas

**Files:**
- Create: `montador/voces.py` y `tests/test_voces.py`.

**Interfaces:**
- Produces:
  - `voces.transcribir(p, entradas, modelo="small") -> None`: escribe `.cache/transcripciones/<nombre>.json` con segmentos `{inicio_s, fin_s, texto, confianza}` y palabras, en el idioma `p["idioma"]`. No transcribe lo que ya está en caché.
  - `voces.frases(transcripciones, catalogo) -> list[dict]`: candidatas con `{archivo, inicio_s, fin_s, texto, puntuacion}`, puntuadas por longitud de 2–15 s, confianza, signos de exclamación o interrogación y risas. Escribe `frases.json`, versionado.
  - CLI: `montador catalogar` también transcribe, salvo con `--sin-voces`.

- [ ] **Step 1: Tests:**
  - `test_frases_puntua_y_filtra`, con transcripciones sintéticas: una de 0,5 s y otra de 40 s salen fuera, y la exclamación puntúa más;
  - `test_transcribir_usa_cache`, con whisper simulado;
  - `test_transcribir_real_corto`: se salta sin faster_whisper; con un audio `sine`, no falla y devuelve una lista.
- [ ] **Step 2:** comprueba que fallan. Implementa a partir de `Suiza '26/Montaje/herramientas/voces.py`. Comprueba que pasan.
- [ ] **Step 3: Commit.**

### Task 4: Música (pulsos, compás, energía, estribillo y ajuste)

**Files:**
- Create: `montador/musica.py` y `tests/test_musica.py`.

**Interfaces:**
- Produces:
  - `musica.analizar(ruta) -> dict`: `{archivo, ruta, duracion_s, bpm, pulsos: [s], compas_s, fase_s, confianza, energia: [{t, rms}], estribillo_s|None, revisar: bool, bpm_forzado: None, ...}`. `revisar` es True si `confianza < 0.5`.
  - `musica.ajustar(entrada, bpm=None, fase=None, estribillo=None) -> dict`: rehace los pulsos con una rejilla fija si hay `bpm` y `fase`, guarda `bpm_forzado` y `fase_s`, marca `revisar=False` y fija `estribillo_s` ajustado al compás más cercano.
  - `musica.tramo(entrada, inicio_s, fin_s) -> dict`: el tramo de compás a compás que usa el montaje, con `inicio_s`, `fin_s`, `pulsos` relativos al inicio del tramo y `estribillo_s`. Es el mismo formato que `tramos.json` de Suiza.
  - `musica.metronomo(entrada, inicio_s, fin_s, salida) -> None`: mp3 con un clic en cada pulso, para comprobarlo de oído.
  - CLI:
    - `montador musica analizar` analiza todas las canciones de `carpetas_musica` y escribe `musica.json` (y `audio/` con copias mp3 ligeras para el estudio);
    - `montador musica ajustar "<cancion>" [--bpm X] [--fase S] [--estribillo S]`.

- [ ] **Step 1: Tests**, con la canción sintética de clics cada 0,5 s:
  - `test_analizar_detecta_120_bpm`;
  - `test_tramo_de_compas_a_compas`;
  - `test_ajustar_fija_rejilla_y_quita_revisar`;
  - `test_estribillo_se_ajusta_al_compas`;
  - `test_rejilla_dudosa_marca_revisar`: con ruido blanco.
- [ ] **Step 2:** comprueba que fallan. Implementa a partir de `compas.py` y `Catalogo/_scripts/musica.py`. Comprueba que pasan.
- [ ] **Step 3: Commit.**

### Task 5: Propuesta y elecciones por segmento

**Files:**
- Create: `montador/elecciones.py`, `montador/propuesta.py` y `tests/test_elecciones.py`.

**Interfaces:**
- Consumes: `musica.tramo`, `catalogo.json`, `frases.json` y `proyecto.json`.
- Produces:
  - `elecciones.py` es el de Suiza generalizado: `cuadrar`, `validar`, `componer` y `cargar`/`guardar(proyecto_dir, segmento_id, trozos)` en `estudio/<id>.json`, con los mismos campos y reglas. Diferencias:
    - las constantes `LEAD_VOZ=0.25`, `COLA_VOZ=0.25` y `MIN_FINAL=8` pulsos se definen en el propio módulo;
    - las frases elegidas en el estudio son trozos con `voz: true`.
  - `propuesta.proponer(p, catalogo, musica, frases) -> None`: para cada segmento `clips` sin `estudio/<id>.json` previo, crea la propuesta.
    - Toma el material de sus `dias` o `archivos`, quitando los `excluidos`.
    - Ordena por fecha.
    - La duración por energía del tramo: 1 compás si está por encima de la mediana y 2 si está por debajo.
    - Como mucho 2 usos por clip.
    - Mete las frases con puntuación ≥ un umbral como trozos con voz.
    - Ajusta hasta llenar el tramo exacto y lo deja todo `elegido`.
    - Añade además alternativas `propuesto`, a partir de los `momentos` del catálogo.

    Para los segmentos `fotos`, escribe `estudio/<id>.json` con `{"fotos": [archivos en orden de fecha], "final": ultima, "compases_por_foto": 2}`. No toca los ficheros que ya existen, salvo con `--rehacer`.
  - `elecciones.propuestas_del_segmento(...)` para el estudio. Equivale a `propuestas` de Suiza, leyendo del estudio guardado.
  - CLI: `montador proponer [--rehacer SEG]`.

- [ ] **Step 1: Tests:**
  - trasladar los tests de `Suiza '26/Montaje/tests/test_elecciones.py` que no dependen de los datos de Suiza;
  - `test_proponer_llena_el_tramo_exacto`, con la fixture: `componer` da `falta_s == 0` y `sobra_s == 0`;
  - `test_proponer_no_pisa_lo_elegido`;
  - `test_frases_entran_con_voz`;
  - `test_excluidos_no_aparecen`;
  - `test_fotos_en_orden_de_fecha`.
- [ ] **Step 2:** comprueba que fallan. Implementa y comprueba que pasan.
- [ ] **Step 3: Commit.**

### Task 6: Montaje (segmentos, fotos, unión, baja, final y MLT)

**Files:**
- Create: `montador/render.py`, `montador/fotos.py`, `montador/mlt.py`, `montador/montaje.py` y `tests/test_montaje.py`.

**Interfaces:**
- Consumes: `elecciones.componer`, `musica.tramo` y `proyecto.rutas_salida`/`mover_sin_pisar`.
- Produces:
  - `render.segmento_clips(p, seg, edl, tramo, salida, alto=540|1080) -> None`. Generaliza `render_bloque` de Suiza:
    - `realce_cara` y `corregir_luz` opcionales en el EDL;
    - ducking de −14 dB;
    - fundidos de 0,4 s y 3,0 s;
    - `alimiter` a −2 dBFS con `latency=1`.
  - `fotos.segmento_fotos(p, seg, eleccion, tramo, salida, alto) -> None`:
    - cada foto encajada sobre un fondo negro;
    - zoom lento subpíxel (escalado previo a 4× y `crop` en flotante con `eval=frame`, o el método de Suiza);
    - cambio en el compás;
    - la final, ~12 s.
  - `montaje.montar(p, baja=True) -> dict`:
    - escribe `edl/<id>.json`;
    - renderiza cada segmento en `previas/segmentos/<id>_540.mp4` y su hoja `previas/<id>.jpg`, solo si cambió su EDL o su tramo (huella en `.cache`);
    - une con la transición en `previas/<titulo> vN (baja).mp4`, con N el siguiente libre en `previas/`;
    - devuelve `{segmentos: {id: {dur_s, pico_db}}, salida}`.
  - `montaje.final(p, confirmado: bool) -> dict`:
    - se niega si `confirmado` es falso;
    - renderiza los segmentos a 1080p y los une;
    - mide el pico real (`ebur128=peak=true`) y para si supera −1 dBTP;
    - genera la previsualización a 540p, la versión de móvil y el MLT en `Montajes/<titulo>/`, con `mover_sin_pisar`.
  - `mlt.escribir(p, segmentos, salida) -> None`: un proyecto de Shotcut con los segmentos como clips en V1 y la música en A1, validable con melt.
  - CLI: `montador montar --baja` y `montador final --confirmado`.

- [ ] **Step 1: Tests**, con la fixture: un segmento de clips de unos 8 s y un segmento de 2 fotos.
  - `test_segmento_clips_duracion_y_pico`: la duración es la del tramo ±1 fotograma y el pico ≤ −1 dB.
  - `test_fotos_zoom_sin_temblor`: el desplazamiento entre fotogramas es monótono, como en el test de Suiza.
  - `test_montar_baja_une_con_transicion`: la duración es la suma de los segmentos más 0,5 s por transición.
  - `test_montar_dos_veces_no_rehace_segmentos_ni_pisa`.
  - `test_final_sin_confirmar_se_niega`.
  - `test_final_no_sobrescribe`.
  - `test_mlt_valida_con_melt`: se salta si no está `/snap/shotcut/current`. Usa las variables de entorno de melt de Suiza.
  - `test_rutas_con_apostrofo`.
- [ ] **Step 2:** comprueba que fallan. Implementa a partir de `render.py`, `mlt.py` y de la fase de fotos de `ensamblar.py`/`escritorio.py` (remuestreo Lanczos subpíxel) de Suiza. Comprueba que pasan.
- [ ] **Step 3: Commit.**

### Task 7: Servidor del estudio

**Files:**
- Create: `montador/estudio.py` y `tests/test_estudio.py`.

**Interfaces:**
- Consumes: `elecciones.*`, `propuesta`, `musica.*`, `catalogo.json` y `frases.json`.
- Produces: el servidor del selector de Suiza (`selector.py`) generalizado y ampliado, con la misma seguridad y Range. Además sirve `/audio/<f>.mp3`. API:
  - `GET /api/proyecto`: el título y los segmentos, con su tipo, canción, duración del tramo y si están guardados.
  - `GET /api/segmento/<id>` y `POST /api/segmento/<id>/vista`, `POST /api/segmento/<id>`: como `/api/bloque/N` de Suiza, para los segmentos `clips`.
  - `GET /api/catalogo/<id>`.
  - `GET /api/frases?segmento=<id>`: las candidatas con su estado, si están elegidas en ese segmento.
  - `GET /api/fotos/<id>` y `POST /api/fotos/<id>`: `{fotos, final, compases_por_foto}`. Valida que la final está entre las fotos y que no hay duplicados.
  - `GET /api/musica`: las canciones con su energía (reducida a unos 400 puntos), pulsos, estribillo y revisar.
  - `POST /api/musica/<id_segmento>`: `{cancion, inicio_s, fin_s}`. Lo ajusta de compás a compás y lo guarda en `estudio/musica.json`.
  - `POST /api/musica/ajustar`: `{cancion, estribillo_s}`, por `musica.ajustar`.
  - CLI: `montador estudio [--puerto 8766]`.

- [ ] **Step 1: Tests**, trasladando los de `test_selector.py` de Suiza:
  - seguridad, Range, 404/416, Host y JSON;
  - guardar dos veces sin duplicar;
  - `test_fotos_final_fuera_de_la_lista_400`;
  - `test_musica_tramo_ajustado_a_compas`;
  - `test_audio_con_range`;
  - `test_ruta_con_apostrofo`.
- [ ] **Step 2:** comprueba que fallan. Implementa y comprueba que pasan.
- [ ] **Step 3: Commit.**

### Task 8: Página del estudio (cuatro pestañas)

**Files:**
- Create: `montador/estudio_web/index.html`, `estudio.js` y `estudio.css`.

**Interfaces:**
- Consumes: la API de la Task 7.

- [ ] **Step 1: Página**, partiendo de `Suiza '26/Montaje/herramientas/selector/`, ya revisada, con pestañas:
  - **Escenas:** el selector de Suiza por segmento `clips`, tal cual, con su barra con zoom, contador, anclas y guardado.
  - **Frases:**
    - una lista por segmento con el texto, botones Escuchar, Elegir y Descartar, y ajuste de inicio y fin (±0,1 / ±1);
    - «Llevar a escena», que crea en ese segmento un trozo con voz y lo muestra en Escenas.
  - **Fotos:** una cuadrícula de miniaturas (las hojas o el proxy). Se elige con clic, se reordena arrastrando y se marca la «de cierre». El contador da cuántas fotos caben en el tramo a N compases.
  - **Música:**
    - por segmento, un desplegable con la canción;
    - una forma de onda (canvas) con la energía, los compases y el estribillo;
    - se arrastra para elegir el tramo, que se ajusta al compás;
    - botones para escuchar el tramo y escucharlo con metrónomo (los clics se generan en el navegador con WebAudio);
    - un clic con Mayúsculas marca el estribillo;
    - aviso visible si `revisar`.
  - Modo claro y oscuro, usable a ≥ 1280 px, todo en español. Avisa de los cambios sin guardar al cambiar de pestaña o de segmento.
- [ ] **Step 2:** `node --check estudio.js`. Comprobación en el navegador de la app (abriendo la URL, no por nombre) sobre el mini proyecto de la fixture en un temporal:
  - cada pestaña carga;
  - se elige un tramo de música y el contador de Escenas cambia;
  - se reordena una foto y se guarda;
  - al recargar, todo persiste.

  Capturas al scratchpad.
- [ ] **Step 3: Commit.**

### Task 9: Skill `montaje-video` y prueba de extremo a extremo

**Files:**
- Create: `~/.claude/skills/montaje-video/SKILL.md`.
- Create: `montador/docs/GUIA.md`, una guía corta para Arturo.
- Create: `tests/test_extremo.py`.

- [ ] **Step 1: `test_extremo`.** Sobre la fixture:
  - `nuevo`;
  - `catalogar --sin-voces`;
  - rellenar las descripciones a mano en el test;
  - `musica analizar`;
  - escribir `segmentos` en `proyecto.json`;
  - `proponer`;
  - `montar --baja`.

  Se comprueba que existen las previas, que cumplen las duraciones y que los originales no cambian. Después, `final` sin `--confirmado` se niega.
- [ ] **Step 2: RED de la skill** (superpowers:writing-skills).
  - Lanza un subagente **sin** la skill con el encargo: «Arturo te pasa `<fixture>` y quiere un montaje del viaje». Se le dan las herramientas del montador y la guía.
  - Anota qué hace mal: por ejemplo, renderizar en alta sin pedir permiso, saltarse la lluvia de ideas, inventarse descripciones sin mirar las hojas o tocar los originales.
- [ ] **Step 3: GREEN.** Escribe `SKILL.md`:
  - frontmatter con `name: montaje-video` y una `description` que empiece por «Use when…» con los disparadores («monta un vídeo con estas carpetas», «haz un montaje del viaje», «nuevo montaje»);
  - las fases con sus puntos de control;
  - las reglas que mandan: versiones vN, nada en alta sin un «sí, renderiza», no tocar los originales, no instalar ni descargar sin permiso, privacidad, preguntar el desfase de los relojes, no decir que ha escuchado la música;
  - una tabla de comandos del montador;
  - errores comunes, sacados del RED.
  - Repite el escenario **con** la skill hasta que cumpla. Anota las rondas en el informe.
- [ ] **Step 4:** `GUIA.md` para Arturo: cómo pedir un montaje nuevo, qué hace cada fase y cómo se usa el estudio.
- [ ] **Step 5:** suite completa. Commit en la caja; la skill no va en ese repositorio.
