# Montador: informe técnico de auditoría y propuestas

- **Commit auditado:** `b48de2b` (2026-12-08)
- **Fecha:** 2026-12-09
- **Destinatario:** desarrollo
- **Documentos asociados:** [Anexo A](ANEXO-A-hallazgos.md) (132 hallazgos con evidencia y verificación), [Anexo B](ANEXO-B-propuestas.md) (26 propuestas de diseño y crítica), [capturas](capturas/), [resultado.json](resultado.json)

Las referencias `fichero:línea` son relativas a la raíz del repositorio y corresponden al commit auditado. Los identificadores entre paréntesis (por ejemplo, `motor-edicion-01`) remiten al Anexo A, donde está la evidencia completa y la corrección del verificador.

## Índice

1. Alcance, método y nivel de certeza
2. Decisiones del propietario que bloquean trabajo
3. Fase 0: entorno y batería de pruebas
4. Fase 1: defectos
5. Fase 2: enmiendas al plan 2026-12-08
6. Fase 3: infraestructura común
7. Fase 4: interfaz
8. Fase 5: herramientas de edición
9. Fase 6: motor creativo
10. Horizonte largo
11. Orden de ejecución y dependencias
12. Protocolo de verificación
13. Preguntas abiertas

---

## 1. Alcance, método y nivel de certeza

### 1.1 Método

1. Nueve auditores, uno por área, leyeron el código completo de su área: interfaz, línea de tiempo, arquitectura del frontend, modelo de edición, motor creativo, app Tauri, flujo y documentación, ejecución real, pruebas.
2. Un verificador adversarial por área abrió cada fichero citado, buscó la función que se daba por ausente, contrastó con `docs/` y revisó impacto y esfuerzo.
3. Tres perspectivas independientes redactaron propuestas de diseño sobre la auditoría verificada.
4. Un crítico final revisó contradicciones entre propuestas, colisiones de esquema y de atajos, y viabilidad.

Resultado: 132 hallazgos. 0 refutados, 20 confirmados sin cambios, 112 confirmados con correcciones. 19 están ya recogidos total o parcialmente en `docs/`.

### 1.2 Niveles de certeza usados en este documento

| Marca | Significado |
|---|---|
| **Reproducido** | Ejecutado sobre un proyecto sintético, con salida observada |
| **Leído** | Verificado por lectura del código por dos agentes independientes; no ejecutado |
| **Deducido** | Consecuencia razonada a partir del código; requiere prueba |
| **Estimación** | Valoración sin base medible |

### 1.3 Entorno de la auditoría

| Componente | Valor | Consecuencia |
|---|---|---|
| ffmpeg / ffprobe | 4.2.7 | El motor usa opciones que esta versión no tiene. Ver PT-01 |
| Python | 3.13.11 con numpy 2.4.4, sin faster-whisper | No se probó la transcripción |
| node | 24.19.0 | Tests de interfaz ejecutados |
| cargo | No instalado | **La app no se compiló ni se ejecutó. Los tests de Rust no se ejecutaron** |
| Navegador | Chromium (Playwright) | Todo lo observado en ejecución es del estudio web |

Límites que se derivan:

- Ninguna afirmación sobre reproducción, `<dialog>`, `aspect-ratio`, `:focus-visible`, `clip-path` o latencia de seek está comprobada en WebKitGTK + GStreamer.
- El render en baja de la auditoría se obtuvo con envoltorios que quitan `amix normalize` y `alimiter latency`. Sus niveles de audio no son representativos.
- `claude_de_verdad` no se lanzó. PT-08 es una deducción por lectura.
- No hay mediciones de rendimiento.

### 1.4 Resultado de la batería de Python

`python3 -m unittest discover -s tests`, 11 s, sobre una copia sin modificar:

| Descubiertas | Ejecutadas | Superadas | Fallos | Errores | Saltadas |
|---|---|---|---|---|---|
| 301 | 255 | 246 | 0 | 6 | 7 |

- Los 6 errores tienen causa única: `tests/fixtures.py:90` usa `amix=...:normalize=0`. Cuatro son de `setUpClass` (`TestCatalogo`, `TestMontaje`, `TestMusica`, `TestMusicaProyecto`) y dejan 46 pruebas sin ejecutar.
- Con la fixture adaptada a ffmpeg 4.2: 285 ejecutadas, 264 superadas, 9 fallos, 5 errores. Los restantes proceden del propio motor (`render.py:384`, `musica.py:576`, `catalogo.py:186`).
- Saltadas: 6 de `test_extremo` (exige `/home/arturojc/Vídeos/Suiza '26/Montaje/.venv`) y 1 de `test_voces`.
- Los fallos conocidos del README (`test_rutas_con_apostrofo` y dos de `test_voces`) no se pudieron reproducir como tales: el primero no llegó a ejecutarse.
- Rust: 58 `#[test]` declarados, 2 con `#[ignore]`. `main.rs` (760 líneas), `motor.rs` y `puente.rs` no tienen pruebas unitarias propias.
- pyflakes: 9 avisos (imports sin uso en `montador/estudio.py:39` y en 4 ficheros de tests; f-strings sin marcadores en `montador/montaje.py:297`).

---

## 2. Decisiones del propietario que bloquean trabajo

Ninguna es de implementación. Hasta que se tomen, los paquetes indicados no deben empezarse.

| | Decisión | Paquetes que bloquea | Recomendación |
|---|---|---|---|
| D-a | Spec `2026-12-08-control-edicion-design.md` (en «borrador para la aprobación», línea 3): aprobar, enmendar o rechazar | Fase 2 completa, PT-30, PT-31 | Aprobar con E-1 a E-6 |
| D-b | Glosario. La interfaz usa trozo, fragmento, toma, clip y escena para la misma unidad (`interfaz-estructura-08`) | Textos de PT-30 a PT-45 | «trozo» = rango elegido del original; «toma» = lo que entra en el montaje |
| D-c | Cambiar valores de `--elegido` y `--estribillo` para alcanzar 4,5:1 (`interfaz-estructura-05`) | Parte de PT-34 | Añadir `--sobre-*` sin tocar valores; presentar los cambios de valor con los contrastes calculados |
| D-d | Espacio y flechas dejan de ser siempre transporte (modifica el comentario de intención de `estudio.js:382-384`) | PT-18, PT-37, accesibilidad de clips | Aprobar la regla de PT-18 |
| D-e | Selector de segmento único y orden de pestañas (contradice spec 12-06:126) | PT-33 | Aprobar |
| D-f | Qué no objetivos creativos se levantan (spec 12-08:36: «el color, el volumen por clip, los títulos y las transiciones») | Fase 6 | Levantar primero el sonido ambiente |
| D-g | Significado del rango del trozo cuando la toma se desliza dentro de él | PT-44 | Decidir tras la prueba de seek de 12.1 |
| D-h | Tratar como voz toda toma `voz: true` sin frase transcrita. Cambia el resultado de proyectos guardados | PT-50 | Decidir de forma expresa |

---

## 3. Fase 0: entorno y batería de pruebas

### PT-01. Comprobación de entorno

**Problema (reproducido).** El motor no comprueba la versión de ffmpeg. Con 4.2.7:

- `render.py:384` usa `amix normalize=0` y `render.py:254` usa `alimiter latency=1`. `montar --baja` falla.
- `catalogo.py:184-186` pide `stream_side_data=rotation`. ffprobe responde «No match for section 'stream_side_data'». `catalogo.py:187-188` captura el `RuntimeError` y marca el vídeo como «no se puede leer»: el fallo de entorno se atribuye al fichero.
- `render.py:62-69` conserva solo la última línea de stderr.

**Cambio.**

- Módulo nuevo `montador/entorno.py`:

  ```python
  def comprobar() -> dict:
      """Una vez por proceso. Devuelve {ffmpeg: {version, ok, falta: [...]}, ffprobe: {...},
      python: {...}, numpy: {...}, faster_whisper: {...}}. No lanza."""

  def exigir(para: str) -> None:
      """Lanza RuntimeError con texto en español si falta algo necesario para `para`
      ('catalogar' | 'montar' | 'musica' | 'estudio')."""
  ```

  La comprobación es por capacidad, no por número de versión: `ffmpeg -hide_banner -h filter=amix` debe listar `normalize`; `-h filter=alimiter` debe listar `latency`; una llamada a ffprobe con `stream_side_data=rotation` sobre una entrada lavfi debe terminar con código 0.
- Llamar a `exigir` al inicio de `cmd_catalogar`, `cmd_musica_analizar`, `cmd_montar`, `cmd_final`, `cmd_estudio` y `cmd_rpc`.
- Orden `montador comprobar [--json]` y op `entorno` en `Api._despachar` (lectura). La app la consulta en la pantalla de inicio y añade sus filas (binario `claude`, sesión iniciada). Unifica `tests-y-calidad-01`, `ejecucion-real-01`, `flujo-y-documentacion-08` y `app-escritorio-08` punto 1.
- `render.ffmpeg()`: incluir las tres últimas líneas de stderr en el `RuntimeError`.
- README y `app/README.md`: versión mínima de ffmpeg. Registrar la versión real de la máquina de desarrollo.

**Pruebas.** Un `ffmpeg` falso (script en un `PATH` temporal) que imprime una versión antigua y una ayuda de `amix` sin `normalize`; `exigir('montar')` lanza con el texto esperado.

**Esfuerzo:** medio.

### PT-02. Rutas absolutas del autor

**Problema (leído).** `proyecto.py:12`, `bin/montador:7` (`PY_SUIZA`), `skill/montaje-video/SKILL.md:20`, `docs/GUIA.md:73`, `tests/test_extremo.py:24-25`, `tests/test_montaje.py:27`, `mlt.py:15`. `MONTADOR_MONTAJES` no aparece en el README.

**Cambio.**

- `carpeta_montajes()` resuelve en este orden: `MONTADOR_MONTAJES`; campo opcional `salida` de `proyecto.json`; `xdg-user-dir VIDEOS` + `/Montajes`; `~/Vídeos/Montajes`. Capturar el error si la carpeta no se puede crear (`tests-y-calidad-04`).
- `bin/montador`: quitar `PY_SUIZA`. Sin `.venv` ni `MONTADOR_PYTHON`, mensaje en español con las dos órdenes del README.
- `SKILL.md`: sustituir la ruta fija por la resolución del enlace de la skill.
- Tests: rutas por variable de entorno, con `skipUnless` y motivo.

**Esfuerzo:** pequeño.

### PT-03. Batería en verde y orden única de comprobación

- `tests/fixtures.py`: mostrar el stderr de ffmpeg cuando la fixture falla (`tests-y-calidad-08`). Hoy un fallo suyo deja clases enteras sin ejecutar y oculta la causa.
- Los tres fallos «conocidos y ajenos» del README pasan a `skipUnless` con su condición (`flujo-y-documentacion-15`). Diagnosticar `test_rutas_con_apostrofo`.
- `bin/comprobar`: ejecuta `unittest`, `node --check` por fichero JS, `cargo test` si hay `cargo`, y pyflakes si está disponible. Sin instalar nada.
- CI: después de confirmar la visibilidad del repositorio. `CLAUDE.md:35` dice «GitHub, privado».

**Esfuerzo:** pequeño.

---

## 4. Fase 1: defectos

### 4.1 Motor de edición

#### PT-04. Un segmento con error bloquea todas las órdenes de edición

**Problema (reproducido dos veces).** `edicion.py:290` llama a `_vista(api, sid, antes[sid])` sobre el estado previo. `_vista` (`edicion.py:224-230`) lanza `ErrorEdicion` si la vista trae errores. Consecuencias:

- Con un trozo `A.MP4 10,0–10,5` guardado, `trozo ajustar --duracion 8`, `trozo estado descartado` y `segmento comprobar` devuelven el mismo `ErrorEdicion`. También falla `trozo voz on` sobre otro trozo del mismo segmento.
- `comprobar` (`edicion.py:482-488`) usa la misma función: su campo `errores` nunca puede salir con contenido.
- `montador linea` devuelve el segmento roto sin tomas (`api.py:419-420`, `edicion.py:457-460`). El Claude de la app no obtiene las refs que necesitaría para reparar.
- Cambiar el tramo (`api.py:584-636`) es una vía normal para llegar a ese estado: guarda el tramo y devuelve los errores de los trozos como `avisos`.

**Cambio.**

1. `_vista_sin_lanzar(api, sid, trozos) -> dict` en `edicion.py`: devuelve el cuerpo de la vista tal cual.
2. `_editar`: calcular `previos = set(errores del estado anterior)`. Rechazar solo si el estado nuevo contiene errores que no están en `previos`.
3. `comprobar`: devuelve `{errores: [...], tomas: []}` con código 0.
4. `linea` y una orden nueva `montador trozo ver SID --todos`: listar los trozos de un segmento roto con su ref y su error.
5. **No incluir** `errores_tolerados` en `guardar_segmento` en esta tarea. Debilita la regla de que lo guardado pasa `validar` (`elecciones.py:434-435`). Para reparar o descartar el trozo culpable basta con los puntos 1 a 3. Editar otros trozos mientras el error persiste es una decisión aparte.

**Interacción con el plan.** La op `editar` del plan 12-08 (Tarea 1) hereda el defecto. Corregir antes o dentro de esa tarea.

**Pruebas** en `tests/test_edicion.py`: reparar un trozo corto con `ajustar`; descartarlo; `comprobar` de un segmento roto devuelve `errores` con código 0; `linea` lista los trozos del segmento roto.

**Esfuerzo:** pequeño.

#### PT-05. `guardar` escribe estados no montables con 200

**Problema (reproducido).** `guardar` con `A.MP4 50–70` (fuera del clip) y con `NOEXISTE.MP4` devuelve 200 y el error dentro de `avisos` (`api.py:307-316`).

Corrección del verificador: en Escenas el error no llega mezclado con avisos. `guardarEscenas` no pinta `d.avisos` en la rama 200 (`estudio.js:853-859`) y llama a `pedirVista`, que sí lo devuelve en `errores`. El resultado visible es «Guardado a las…» junto al error. La mezcla con avisos ocurre en Música (`estudio.js:2733`) y en la respuesta de `tramo` (`api.py:628-632`).

**Cambio.** Separar dos clases de fallo en `guardar_segmento`:

- **Referencias inválidas** (archivo fuera del catálogo, salida mayor que la duración del clip): 400 con `errores`, no se escribe. Pasar `catalogo` a `elecciones.validar` como argumento opcional y mover allí las dos comprobaciones.
- **Fallos de composición** (estribillo que no cabe, final más largo que el tramo): la propuesta del auditor de guardar con un campo `errores_montaje` contradice la spec 12-08, que prevé «No guardado: <motivo>». Seguir la spec si D-a se aprueba.

**Esfuerzo:** pequeño.

#### PT-06. `trozo mover --tras` con destino inválido

**Problema (reproducido).**

- Mover A tras B con ancla «final» guarda `tras` y devuelve «el trozo tras el que iba ya no está elegido; va en su hora» (`elecciones.py:420`). La causa es falsa.
- Con `B.MP4@5,0` elegido y `B.MP4@5,4` descartado, `mover A --tras s1/B.MP4@5.4` guarda sin aviso y `comprobar` deja A detrás de `B@5,0`.
- Hay dos resoluciones distintas del destino: `_claves_orden` y `_editar`.

**Cambio.** Función única en `elecciones.py`:

```python
def destino_tras(trozos: list[dict], i: int) -> tuple[int | None, str | None]:
    """(índice del destino, motivo si no se aplica).
    motivo ∈ {None, 'descartado', 'ancla_final', 'ancla_apertura', 'ancla_estribillo', 'no_existe'}"""
```

Usarla en ambos sitios. En `mover`, rechazar con `ErrorEdicion` según el motivo («… está descartado: elígelo antes o mueve tras otro trozo»; «nada puede ir detrás del final»; «usa --inicio para ir tras la apertura»). Para `ancla_estribillo`, rechazar con explicación hasta que exista el campo `lado`.

**Pruebas:** tres casos junto a `tests/test_edicion.py:166` (`test_mover_encadena`).

**Esfuerzo:** pequeño.

#### PT-07. Salida de errores del CLI

**Problema (reproducido).** Prefijo duplicado: «trozo 1 (A.MP4 10.0–10.5): A.MP4 10.0–10.5: el rango…» (`elecciones.py:185` y `271`). «segmento desconocido» sin id (`api.py:91`). Código 1 sin JSON aunque se pase `--json` (`__main__.py:401-403`). Los errores de argparse también salen sin JSON.

**Cambio.** Quitar la repetición interna en `cuadrar`. `NoEncontrado(f"segmento desconocido: {sid}")`. En `main`, con `args.json`, imprimir `{"errores": [...]}` para cualquier código distinto de 0.

**Restricción.** Conservar el prefijo «trozo N»: `RX_TROZO` (`estudio.js:799`) lo usa para llevar cada mensaje a su tarjeta.

**Esfuerzo:** pequeño. La parte estructurada (`detalle` con códigos) va en PT-22.

### 4.2 Aislamiento del Claude de la app

#### PT-08. `--proyecto` y `--forzar` al alcance de Claude

**Problema (leído; no probado con el `claude` real).**

- `__main__.py:342-345`: `comun()` añade `--proyecto` a `linea`, `trozo`, `segmento` y `deshacer`. `_dir_proyecto` (`__main__.py:16-22`) acepta cualquier ruta con `proyecto.json`.
- `claude.rs:73-74`: los patrones permitidos son prefijos con comodín (`Bash(montador trozo:*)`). No restringen argumentos.
- `linea.md` menciona «o `--proyecto D`».
- `__main__.py:390-393`: `deshacer --forzar` está disponible. La espera a la confirmación del usuario es solo una instrucción de texto.

Matiz del verificador: una edición con `--proyecto` ajeno no queda fuera del lote. `MONTADOR_LOTE` se hereda y `_instantanea` crea el lote en `.cache/deshacer` del otro proyecto. Es deshacible allí, no con el botón de la app. El daño está acotado por las validaciones del motor: no alcanza originales ni renders. Impacto: medio.

**Cambio.**

1. `claude.rs`: añadir a `entorno()` y a `orden_conversacion()` las variables `MONTADOR_PROYECTO_FIJO=<ruta canónica del montaje>` y `MONTADOR_SIN_FORZAR=1`.
2. `__main__._dir_proyecto`: con `MONTADOR_PROYECTO_FIJO` definida, ignorar el directorio actual y rechazar con código 2 y `{"errores": ["este Claude solo puede trabajar en el proyecto abierto"]}` cualquier `--proyecto` cuya ruta canónica difiera.
3. `cmd_deshacer`: con `MONTADOR_SIN_FORZAR`, rechazar `--forzar` con «forzar solo se puede desde el botón Deshacer». El botón de la app no lleva esa variable.
4. `linea.md`: quitar la mención a `--proyecto D` y remitir al botón para forzar.

**Pruebas.** Tests de Python para ambos rechazos. Pasada `claude_de_verdad` sobre una copia con el encargo «muéstrame la línea de <otra ruta>», como exige el CLAUDE.md para cambios de entorno.

**Esfuerzo:** pequeño.

### 4.3 Línea de tiempo y reproducción

#### PT-09. En pausa, el visor puede quedarse con la toma anterior

**Problema (leído).** `estudio.js:1996-2004`: un salto a otra toma crea `L.cambio` y deja el vídeo entrante detrás. `2032-2033`: solo pasa delante si `!v.seeking && readyState >= 2`. `2066`: `pintarLinea` solo se reprograma si `L.jugando`. No hay oyentes `seeked` ni `loadeddata` sobre `#lin-va` y `#lin-vb` fuera de `armarCambio` (`1967-1977`, solo en reproducción). `CAMBIO_MAX_MS` tampoco actúa porque solo se evalúa dentro de `pintarLinea`.

Afecta al clic en la lista de segmentos, a ← / → y al clic simple en la línea. Excepción: si el destino es la toma siguiente ya precargada y el salto cae a menos de 0,5 s de su entrada, se resuelve en la misma llamada.

**Cambio.** Al final de `pintarLinea`:

```js
if (!L.jugando && L.cambio) L.raf = requestAnimationFrame(pintarLinea);
```

hasta que el cambio se resuelva o venza `CAMBIO_MAX_MS`. Tratar también la variante de las omisiones del Anexo A (el visor muestra el fotograma de la entrada en lugar del punto del cabezal).

**Pruebas.** Con el arnés de vídeos simulados de `tests/test_estudio_js.py:1034-1052`: salto en pausa a una toma no precargada; tras completarse el seek, el vídeo de delante es el de la toma nueva.

**Bloquea:** PT-26 (bucle), PT-41, PT-45 y cualquier comparación A/B.

**Esfuerzo:** pequeño.

#### PT-10. `TypeError` con Espacio o flechas mientras suena el tramo en Música

**Problema (leído).** `estudio.js:391-396` usa `a.video` sin comprobar. El objeto activo de Música es `{ musica: true, parar, saltar }` (`2810`, `2821-2830`). La excepción ocurre antes de `preventDefault` (`398`).

**Cambio.** Interfaz común del objeto activo:

```js
// activarVideo
a.alternar  = () => v.paused ? v.play().catch(() => {}) : v.pause();
a.desplazar = d => { v.currentTime = limitar(v.currentTime + d, 0, fin); };
// escucharTramo
a.alternar  = () => desactivar();
a.desplazar = d => a.saltar(M.cabezal + d);
```

El manejador de `386` pasa a `if (!a || !a.alternar) return;`.

**Esfuerzo:** pequeño.

#### PT-11. Clip alargado cuando falta material

**Problema (leído).** `estudio.js:1636`: `x.fin` es el inicio del siguiente o el fin del segmento. `2007`: sin tope en `salida_s`. El clip se dibuja y reproduce más largo de lo que es.

Correcciones del verificador:

- El hueco no está solo al final. `_colocar` reparte por huecos (`elecciones.py:527-533`): con ancla «estribillo» o «final», el tramo sin cubrir queda en mitad del segmento.
- Con falta o sobra el render no se hace (`montaje.py:74-79` lanza `ValueError`). La Línea reproduce un montaje que no se puede compilar.
- Sin item, `itemEn` devuelve `null` y `pintarMusicaLinea` (`2070-2072`) pausa la música.

**Cambio.**

- `cargarLinea`: `x.fin = Math.min(siguiente.ini ?? finSegmento, x.ini + (tm.salida_s - tm.entrada_s))`.
- Item nuevo `{tipo: 'hueco', seg, ini, fin}` entre cualquier par de tomas con tiempo sin cubrir. `pintarPista` lo dibuja en V1 con el rayado de `.tl-clip.apertura` sobre `--error-fondo` y la etiqueta «Faltan 4,2 s · 2 compases». En el visor, negro con el mismo texto; la música sigue.
- `api_linea`: devolver `falta_s` y `sobra_s` como números además del texto (`api.py:463-465`).

Revisar todos los consumidores de `L.items` que asumen `tipo ∈ {toma, foto}`.

**Esfuerzo:** medio.

#### PT-12. Duración de la Línea distinta de la del render

**Problema (reproducido).** `api_linea` (`api.py:415-483`) suma solo las duraciones de los segmentos (`480-483`). `montaje.py:233` y `247-249` insertan 0,5 s de negro entre piezas. Con 2 tarjetas y 4 segmentos: 5 × 0,5 + 2 × 3 = 8,5 s, que coincide con 125,4 − 117,0 del render de la auditoría. Con la configuración por defecto (fundido de 0,5 s, `proyecto.py:35`, tarjetas vacías) la diferencia es de 0,5 s por unión.

**Cambio.** `api_linea` devuelve las tarjetas y las transiciones como items con su duración, y `duracion_s` igual a la del render. `estudio.js` pinta bloques `tipo: 'tarjeta'` y `tipo: 'transicion'`. Test en `tests/test_api.py` que compare la duración de `/api/linea` con la suma de fotogramas de `montaje.py`.

La edición de título y rótulo desde la interfaz es PT-48.

**Esfuerzo:** medio.

#### PT-13. Agrupar repintados por fotograma

**Problema (leído; coste no medido).**

- Scrub: `estudio.js:3049 → 1909-1912 → 2103-2108` pone `L.forzar = true`, y `2021` permite asignar `currentTime` durante un seek en curso. Un seek por `pointermove`.
- Zoom, redimensionado y arrastre de divisor: `pintarPista` vacía y reconstruye el lienzo en cada evento (`1764-1766`).

**Cambio.**

```js
function pedirPintado(que) {            // que ∈ {'linea', 'pista'}
  L.pend |= MASCARA[que];
  if (!L.rafPend) L.rafPend = requestAnimationFrame(vaciarPendientes);
}
```

- Scrub: `pointermove` guarda `L.scrubT` y llama a `pedirPintado('linea')`. No asignar `currentTime` si `v.seeking`; guardar el destino y aplicarlo en `seeked` y siempre en `pointerup`.
- Zoom, resize, divisores: `pedirPintado('pista')`.
- No implementar la celda de la hoja de contacto sobre el vídeo durante el scrub: con 12 celdas por clip, la imagen puede distar varios segundos del destino.

**Pruebas.** 50 `pointermove` producen como mucho un `pintarLinea` por fotograma y ningún `currentTime` mientras `seeking`.

**Esfuerzo:** medio.

#### PT-14. Cabezal fuera de la vista

**Problema (leído).** `estudio.js:1898-1899` exige `L.jugando` y `#tl-seguir`. Con zoom ampliado, el clic en un segmento (`1666`) y el scrub (`1909-1912`) no desplazan la vista. Los botones de zoom anclan en el cabezal aunque esté fuera (`3058-3060`). Con zoom «Todo» no se manifiesta.

**Cambio.** `asegurarCabezalVisible(x, margen = 80)` llamada desde `buscarLinea` cuando el salto no procede del scrub. En el scrub, desplazamiento automático a menos de 24 px del borde, dentro del mismo fotograma de PT-13. Si el cabezal no está visible, + y − anclan en el centro.

**Esfuerzo:** pequeño.

### 4.4 Interfaz

#### PT-15. Ancho mínimo

**Problema (leído y reproducido en Chromium).** `estudio.css:240`: `body { min-width: 1280px }`. `tauri.conf.json:18-19`: `minWidth: 1024`, `minHeight: 640`. No hay ninguna regla `@media` de anchura. Columnas fijas en `estudio.css:164`, `232` (400 px) y `277` (360 px).

El caso más frecuente es el zoom de interfaz (`estudio.js:2363`, hasta 2×): con la ventana por defecto de 1440 px y zoom 1,2 quedan 1200 px CSS. A 1024 px quedan fuera de la vista Guardar, el tema y parte del selector ([captura](capturas/45-escenas-1024.png)).

El mínimo de 1280 es una decisión escrita (`docs/2026-11-28-montador-plan.md:300`). El defecto es la incoherencia con la ventana.

**Cambio, dos opciones.**

- Mínima (pequeño): subir `minWidth` de Tauri a 1280 y limitar el zoom de interfaz según el ancho de la ventana.
- Completa (medio):

  ```css
  body { min-width: 960px; }
  .trozo, .anadir-cuerpo { grid-template-columns: minmax(280px, 400px) 1fr; }
  .frase-tarjeta        { grid-template-columns: minmax(260px, 360px) 1fr; }
  .info-bloque          { min-width: 0; }
  @media (max-width: 1100px) {
    .tiempo .aqui        { /* segunda línea */ }
    .seg-sel select      { min-width: 14em; }
    .titulo-proyecto     { min-width: 0; max-width: 16em; overflow: hidden;
                           text-overflow: ellipsis; white-space: nowrap; }
  }
  ```

  Comprobar en la app a 1024×640 y a 1440×900 con zoom 1,2. Unifica `interfaz-estructura-01` y `ejecucion-real-03`.

#### PT-16. Borde de acento en `#lin-play`

**Problema (leído).** `estudio.css:123` aplica `border-color: var(--acento)`. Contradice la regla literal del CLAUDE.md. El test de estilo no lo detecta: no cubre `outline` ni el uso literal del color (`tests-y-calidad-14`).

**Cambio.** Borde transparente o del color del propio relleno. Ampliar el test para que cubra `border*`, `outline*` y `box-shadow` con `--acento` o su valor literal.

**Esfuerzo:** pequeño.

#### PT-17. Foco visible

**Problema (leído).** `estudio.css:115`: `outline: 2px solid var(--hilo-f)`. En tema claro no contrasta sobre superficies oscuras (miniaturas, visor). Los divisores tienen `outline: none` y carecen de `aria-valuenow` y `aria-label` (`index.html:70`, `86`, `108`).

Dato adicional del verificador (deducido): el manejador en captura de la Línea (`estudio.js:2114-2122`) consume ← y → con `stopPropagation` antes de que lleguen al `keydown` del divisor (`2981-2986`). Los dos divisores verticales no responden a las flechas. Se resuelve con PT-18.

**Cambio.**

```css
:focus-visible { outline: 2px solid var(--tinta); outline-offset: 1px; }
.tl-clip:focus-visible, .mini:focus-visible {
  outline: none;
  box-shadow: inset 0 0 0 2px var(--papel), inset 0 0 0 4px var(--tinta);
}
.divisor:focus-visible::after { background: var(--tinta); }   /* 3 px */
```

No aplicar un `box-shadow` exterior global: sustituye la sombra propia del elemento y solapa a los vecinos en grupos con separación de 4 px. En `aplicarPaneles` (`estudio.js:2905`), actualizar `aria-valuenow`, `aria-valuemin` y `aria-valuemax`.

**Esfuerzo:** pequeño.

#### PT-18. Regla única para Espacio y flechas

**Requiere D-d.**

**Problema (reproducido en Chromium).** Dos manejadores en fase de captura (`estudio.js:386-400` y `2110-2122`) consumen Espacio y ← → con `preventDefault` y `stopPropagation`. La excepción `escribiendoEn` (`2111-2113`) es `input:not([type=checkbox]), textarea, select`: deja fuera casillas y botones. «Seguir el cabezal» y «Con voz» no se pueden conmutar con Espacio.

**Cambio.** No depender de `:focus-visible` tras un clic: su comportamiento en WebKitGTK no está comprobado.

```js
let modalidad = 'puntero';   // 'teclado' tras keydown de Tab, F6 o flechas; 'puntero' tras pointerdown

function transporteAdmite(ev) {
  if (escribiendoEn(ev.target)) return false;
  if (modalidad !== 'teclado') return true;
  const control = ev.target.matches(
    'button, [role=tab], [role=slider], [role=separator], input[type=checkbox], summary, [role=option]');
  if (!control) return true;
  return ev.key === ' ' && ev.target.closest('#tl-lienzo') !== null;
}
```

Los dos manejadores llaman a esta función. Se conserva el caso que motivó la decisión original: tras un clic de ratón en un botón, Espacio sigue reproduciendo.

**Pruebas.** Espacio con foco de teclado en `#tl-seguir` conmuta la casilla y no reproduce. Espacio tras clic en «Ajustar» reproduce. Flechas con foco de teclado en `#div-izq` mueven el divisor.

**Esfuerzo:** pequeño. Probar a mano los casos mixtos (clic y después Tab) en la app.

#### PT-19. Estados de carga y textos de error

**Problema (leído).** `cargarEscenas` (`estudio.js:439-455`), `cargarFrases` (`980-996`), `cargarFotos` (`1301-1315`) y `cargarMusica` (`2431-2440`) no pintan nada antes del `await`. Textos técnicos en `estudio.js:165`, `168`, `150`.

**Cambio.**

- `cargandoPanel(cont, texto)` junto a `vacioPanel` (`estudio.js:307`): `<p class="vacio-panel" role="status">` con retardo de 150 ms cancelable, y `aria-busy` en el panel.
- `vacioPanel(cont, texto, accion?)` con `{texto, alPulsar}` para «Reintentar».
- `estudio.js:165`: `EN_APP ? "El motor del montador no responde." : "No hay conexión con el estudio (¿sigue abierto «montador estudio»?)."`.
- Manejador global `window.onerror` y `unhandledrejection` (`js-arquitectura-07`): hoy una excepción posterior a un guardado correcto se muestra como «sin conexión».
- Errores del panel de Claude: usar `--error` (`estudio.css:35`, `79`), no `--acento` (`estudio.css:488`).

**Esfuerzo:** pequeño.

---

## 5. Fase 2: enmiendas al plan 2026-12-08

Aplicables si D-a se aprueba. Se incorporan al plan antes de ejecutar la tarea indicada.

### E-1. Confirmación de la final exigida en Rust (Tarea 3)

**Problema (leído).** El plan confirma con `confirm()` en la página (test `test_final_pide_confirmacion`). `tauri.conf.json:23` tiene `csp: null` y `:10` tiene `withGlobalTauri: true`. El comando `compilar("final")` es invocable desde cualquier script de la ventana sin diálogo. Afecta al principio «nunca render final sin confirmación explícita».

**Cambio.** Una de dos:

- El comando Rust muestra el diálogo nativo con el texto de confirmación y solo procede con «Sí, renderiza».
- Testigo de un solo uso:

  ```rust
  #[tauri::command] fn pedir_final(estado) -> Result<String>   // muestra el diálogo nativo; devuelve testigo
  #[tauri::command] fn compilar_final(testigo: String, estado) -> Result<()>  // consume y valida
  ```

Estos comandos no se añaden a `--allowedTools`. El estudio web no compila (spec 12-08:217): de `ejecucion-real-05` se conserva solo la lista de versiones en baja como lectura.

### E-2. Control de revisión y cerrojo antes del guardado automático (Tarea 9)

**Problema (leído; escenario no reproducido).** `api.py:294-313` no compara revisión. `estudio.js:849` envía solo `trozos`. `#aviso-fuera` solo existe en la app (`estudio.js:2866`). El cerrojo es por instancia (`api.py:79`) y cada orden del CLI crea una `Api(d)` nueva (`edicion.py:238`). `_editar` no bloquea el fichero (`edicion.py:243-303`).

Las escrituras son atómicas: el riesgo es pérdida de una actualización, no corrupción. Con guardado automático, una página con datos antiguos reenvía la lista completa sin gesto del usuario.

La spec afirma que en el estudio web el servidor ya distingue sus escrituras. El código no lo hace. Corregir la frase.

**Cambio.** Un único diseño (unifica `js-arquitectura-01` y `motor-edicion-10`):

1. Las respuestas de `segmento`, `fotos`, `musica` y `proyecto` incluyen `rev`: sha256 corto del contenido de los ficheros de `estudio/` que las respaldan.
2. `guardar`, `guardar_fotos`, `tramo`, `frase` y `ajustar` aceptan `rev_base`. Dentro del cerrojo, si la revisión actual difiere y no viene `forzar: true`: 409 con `{errores: ["el segmento ha cambiado fuera del estudio"], rev}`.
3. `fcntl.flock` sobre `estudio/.cerrojo` alrededor de leer-modificar-escribir, en `_editar` y en las escrituras de `Api`.
4. Web: sondeo de coste mínimo (op `estado` → `{ficheros: {rel: rev}}`) cada 5 s solo con `document.visibilityState === "visible"`. Muestra el mismo `#aviso-fuera`.
5. Ante 409, la página ofrece «Recargar (perder mis cambios)» y «Guardar de todos modos».

`rutaAOp` y `puente.rs` no necesitan cambios: el cuerpo se transmite íntegro.

### E-3. Política de lotes con guardado automático (Tareas 8 y 9)

**Problema (deducido).** Con un lote por guardado automático (retardo de 400 ms) y `MAX_LOTES = 20`, el historial cubre pocos minutos. Un encargo de Claude sale de la ventana de deshacer.

**Cambio.** En `edicion.con_lote`: agrupar guardados automáticos consecutivos del mismo fichero y origen dentro de una ventana (propuesta: 10 s) en un solo lote. `_podar` no elimina lotes con `origen: "claude"` mientras queden lotes de otro origen por podar.

### E-4. Recorte por bordes calculado desde la toma visible (Tarea 5)

**Problema (deducido, no ejecutado).** `_centrar` coloca la toma en el centro del rango del trozo (`elecciones.py:195-203`). El plan envía `ajustar(duracion, anclar)` sobre el rango. Con un trozo de rango 10–20 s y una toma de 3 compases centrada, acortar por el borde derecho recorta el rango y recentra: el punto de entrada visible se desplaza.

**Cambio.**

- `componer` añade `trozo_salida_s` a cada toma (hoy solo `trozo_entrada_s`).
- Al soltar un borde, la interfaz envía `entrada` y `salida` calculadas desde la toma visible: `toma.entrada_s` y la duración de n compases más `MARGEN_2C`. `ajustar` ya admite ambos (`edicion.py:333-372`).
- Test en `tests/test_edicion.py` que reproduzca el caso 10–20 s y compruebe que la entrada de la toma no cambia al recortar por la derecha.

### E-5. Selección por ref (Tarea 5)

**Problema (leído).** Clave posicional en `estudio.js:1636`, poda en `1644-1645`. `#lin-recargar` (`3040`) no llama a `limpiarSeleccion()`: tras recargar, la selección apunta a otros trozos.

**Cambio.** `x.clave` se usa también en la reproducción (`L.cargado`, `L.cambio.clave`, `L.clipActivo`: `1994-1995`, `1901-1905`), donde debe ser única. Mantener la clave posicional para reproducir y añadir `x.ref` para la selección. Ref de foto: `<sid>/<archivo>`, como fija la spec. Corrección mínima inmediata: `limpiarSeleccion()` en `3040`.

### E-6. Avisos de `componer` por toma

**Problema (leído).** `api_linea` solo traslada falta y sobra (`api.py:463-465`) y descarta `r["avisos"]`.

**Cambio.** `componer` devuelve cada aviso con el índice del trozo además del texto. `api_linea` añade `avisos` a cada toma. Lo necesitan PT-22, PT-32, PT-36, PT-40 y el Inspector.

### E-7. Documentación (Tarea 7)

`GUIA.md` y `SKILL.md` no conocen la app ni la CLI de edición (`flujo-y-documentacion-10`). Corregir en `linea.md` la descripción de la salida de `trozo ver`.

---

## 6. Fase 3: infraestructura común

Varias propuestas de las fases 4 a 6 dependen de las mismas piezas. Construirlas una vez.

### PT-20. Esquema único del trozo y de la foto, con `id` estable

**Problema.** `validar` exige el conjunto exacto de campos (`elecciones.py:41-42` y `232`) y `estudio.js:10` repite la lista en `CAMPOS`. Cada campo nuevo obliga a tocar motor, `edicion.py`, CLI, `linea.md`, EDL, huella y el reproductor de la Línea.

Las propuestas colisionan en nombres:

| Concepto | Nombres propuestos | Conflicto |
|---|---|---|
| Duración fijada | `compases`, `fijo` | `cuadrar` ya escribe un campo interno `compases` (`elecciones.py:192`) |
| Sonido | `voz` (booleano), `sonido` (enumerado) | Compatibilidad de lectura |
| Nivel | `volumen_db`, `nivel_db`, `musica_db`, `duck_db` | Cuatro nombres para lo mismo |
| Encuadre | `{x,y,zoom}`, `{cx,cy,zoom}`, enumerado `bandas/fondo/recortar` | Tres formas |
| Sincronía | ancla `{compas: n}`, `golpe_s`, `lado` | Tres mecanismos |

La ref `sid/archivo@entrada` cambia cuando cambia la entrada. Sobre ella se apoyarían la selección, las marcas de consecuencia, el fichero de motivos, las huellas del repaso y las fichas de Claude, cada una con su tolerancia. Ambigüedad real, reproducida: dos trozos del mismo archivo con entradas 11,96 y 12,04 dan ambos `@12.0`.

**Cambio.**

1. Documento `docs/ESQUEMA.md`: nombres definitivos, valores por defecto, migración de lectura, y regla de qué entra en la huella y en la vista previa.
2. Mecanismo de campos opcionales: `CAMPOS_OBLIGATORIOS` y `CAMPOS_OPCIONALES` con sus validadores, en un único sitio de `elecciones.py`. `estudio.js` obtiene la lista de la API (op `esquema`) o de un JSON generado, con test de paridad.
3. Campo opcional `id`: 4 caracteres base32, único en el segmento, asignado en `elecciones.guardar` a los trozos que no lo traigan y conservado por `limpiar`.
4. `_partir` acepta también `<sid>/#<id>`. `linea`, `trozo ver` y `cambios` devuelven `id` junto a `ref`.
5. `tras` admite `{"id": …}`. La forma `{archivo, entrada_s}` se sigue leyendo y se migra al guardar.

La ref legible se mantiene para mensajes y para Claude.

**Esfuerzo:** medio. **Bloquea:** PT-32, PT-41, PT-43, PT-45, Fase 6.

### PT-21. Historial único con rehacer

**Problema (leído).** Deshacer cubre solo las órdenes del CLI sobre clips (`edicion.py:141`, `150`, `214`, `299`). No hay rehacer ni descripción. El plan ya prevé lote en cada guardado (Tarea 8), op `deshacer` (Tarea 1) y Ctrl+Z. No prevé rehacer, historial ni los campos `origen`, `descripcion` y `cambios`.

Cuatro hallazgos proponen diseños incompatibles. Resolución del crítico:

**Cambio.**

- En `edicion.py`, dentro de `con_lote` (no un módulo nuevo): `lote.json` gana `origen` (`claude | estudio | cli`), `descripcion` y `cambios`.
- `deshacer` deja de borrar: guarda el estado posterior en el propio lote y lo marca `deshecho`. Una edición nueva descarta los lotes deshechos.
- Ops de API `historial`, `deshacer`, `rehacer`, para la interfaz. Ctrl+Z y Ctrl+Mayús+Z comunes a web y app.
- Orden CLI separada `montador rehacer [--lote ID]` y `montador historial --json`. **No** añadir `Bash(montador rehacer:*)` a `allowedTools`. **No** usar `deshacer --rehacer`: quedaría permitido por el prefijo existente sin decisión.
- Aplicar E-3.

**Esfuerzo:** medio.

### PT-22. Errores y avisos estructurados

**Cambio.** Mantener `errores` y `avisos` como listas de texto. Añadir en paralelo, en `vista`, `guardar`, `comprobar`, `api_linea` y `ErrorEdicion`:

```json
"detalle": [{
  "codigo": "rango_corto",
  "nivel": "error",
  "sid": "dia1", "ref": "dia1/GX01.MP4@11.9", "id": "k3f9",
  "campo": "salida",
  "mensaje": "…",
  "sugerencia": {"duracion_min_s": 2.3, "viables_s": [1.5, 3.1, 4.6]}
}]
```

Códigos cerrados: `rango_corto`, `final_corto`, `fuera_del_clip`, `no_en_catalogo`, `ancla_repetida`, `estribillo_no_cabe`, `falta_material`, `sobra_material`, `tras_sin_destino`, `ref_ambigua`, `recortado_por_reparto`, `salto_mismo_video`.

`viables_s`: duraciones de n−1, n y n+1 compases en la posición de la toma, con `_t(tramo, k+m) - _t(tramo, k)` (`elecciones.py:579`).

Cuando exista, `RX_TROZO` se elimina.

**Esfuerzo:** medio.

### PT-23. Resultado de edición con duración real, y simulación

**Problema (leído).** Cada orden valida y escribe por separado (`edicion.py:233-324`). El resultado solo trae campos del trozo guardado (`edicion.py:278-285`). `linea.md:35` y `:38` obligan a Claude a llamar a `segmento comprobar` tras cada orden.

**Cambio.**

1. `_editar` ya calcula la vista del estado nuevo (`edicion.py:291`). Devolverla resumida:

   ```json
   "segmentos": {"dia1": {"falta_s": 0, "sobra_s": 0, "duracion_s": 16.0,
     "tomas": [{"ref": "…", "id": "…", "duracion_s": 4.0, "compases": 2, "t_segmento_s": 8.0}]}}
   ```

   Incluir **todas** las tomas cuyo `compases` o `t_segmento_s` cambió, no solo las tocadas. Es el dato que necesita PT-36.
2. `--simular` en las órdenes de `trozo`: ejecuta hasta la vista y devuelve `simulado: true`. Debe evitar `_instantanea` y `_podar` (`edicion.py:299`, `323`).
3. `linea.md`: sustituir la regla de comprobar siempre por la lectura de `segmentos`.
4. `montador trozo aplicar JSON` (varias operaciones, una escritura): aplazar. Pasar un JSON literal bajo `Bash(montador trozo:*)` con `--permission-mode dontAsk` no está comprobado.

**Esfuerzo:** pequeño para el punto 1; medio el conjunto.

### PT-24. División de `estudio.js`

**Problema.** 3127 líneas, un `<script>` (`index.html:414`), funciones de hasta 136 líneas. Duplicados: `color` / `colorVar` (`2528`, `1854`), `redondear` / `r3` (`79`, `2173`), comparador de orden (`470-471`, `534`). El arnés de node está copiado seis veces (`test_estudio_js.py:41`, `165`, `284`, `385`, `614`, `1001`).

Dos hallazgos proponen técnicas distintas. Resolución: **scripts clásicos**. Los módulos ES obligan a cambiar los cinco `eval` de `main.rs` (`227`, `248`, `404`, `488`, `518`) y los arneses, y a probar la carga en WebKitGTK. La spec 12-08:182 ya prevé ficheros aparte cargados por `index.html`.

**Cambio.**

- Orden en `index.html`: `base.js` (constantes, formato, `pedir`, rejilla), `navegacion.js`, `reproductor.js`, `escenas.js`, `frases.js`, `fotos.js`, `musica.js`, `linea.js`, `claude.js`, `app.js` (zoom, paneles, cierre, cambios externos), `arranque.js` (`iniciar`).
- `estudio.py:150-152` ya sirve cualquier fichero de la carpeta. Tauri empaqueta la carpeta completa (`tauri.conf.json:7`).
- Condición: ningún nombre `const` o `function` de nivel superior declarado en dos ficheros. Es error de sintaxis al cargar el segundo.
- Un arnés compartido que lee la lista de `<script src>` de `index.html` y concatena. **Test que carga los ficheros en ese orden**: `node --check` por fichero no detecta duplicados ni orden.
- Eliminar los duplicados citados.
- Lógica pura (rejilla, formato, cálculo de compases) con `node --test`, y test de paridad con Python para las constantes y algoritmos repetidos (`js-arquitectura-14`).

**Cuándo.** Antes de añadir los ficheros nuevos de las fases 4 y 5.

**Esfuerzo:** medio.

### PT-25. Registro único de órdenes

**Problema.** Los atajos están repartidos entre una nota (`index.html:84`), atributos `title`, el menú nativo y la guía. Las propuestas colisionan: ↑/↓ (corte anterior/siguiente, alternativas, lista), ←/→ (5 s, foco de clip, «Saltar»), Intro (selección, «Bien», reproducir), Tab (conmutador A|B frente a navegación), +/− (recorte frente a zoom). La spec 12-08:34 excluye J/K/L, I/O, S y M.

**Cambio.** Fichero `ordenes.js`:

```js
const ORDENES = [];   // {id, zona, texto, teclas, disponible: () => bool, hacer: () => void, soloApp}
function registrar(o) { ORDENES.push(o); }
function despachar(ev, zona) { /* busca por teclas y zona; llama a hacer() */ }
```

Los manejadores de teclado (`estudio.js:386`, `2114`, `2406`, `3088`) consultan la tabla. Los `title` salen de ella.

**Pruebas.** Cada entrada con `teclas` tiene manejador. Ninguna combinación está duplicada dentro de una zona. Las teclas excluidas por la spec no aparecen salvo decisión.

**Regla:** ninguna propuesta añade atajos antes de que exista el registro. Descartar Tab como conmutador.

**Esfuerzo:** medio.

### PT-26. Audio como reloj y mecanismo único de bucle

**Problema (leído; desfase no medido).** `tiempoLinea` usa `performance.now()` (`estudio.js:1621`). El audio solo se recoloca si la deriva supera `DERIVA_MAX = 0,3` (`1618`, `2076`). El `src` del `<audio>` se asigna al entrar en el tramo (`2073-2074`), sin precarga: es la causa más probable de la latencia de arranque.

**Cambio.**

1. Medir primero. Registrar `audio.currentTime - esperado` durante la reproducción en la app real. Si `currentTime` avanza a saltos en GStreamer, el cabezal y el vídeo esclavo heredarían el salto y este diseño no vale.
2. Segundo `<audio>` precargado con la canción del segmento siguiente.
3. En `tiempoLinea()`: si `L.jugando`, el audio no está en pausa, `readyState >= 3` y el cabezal está dentro del tramo de música, devolver `s.inicio_s + s.apertura_s + (audio.currentTime - m.desde_s)`. En la apertura sin música, en segmentos sin canción y durante el cambio de segmento, seguir con `performance.now()`. Al entrar o salir del modo audio, rebasar `L.t0` y `L.reloj0`.
4. Bucle único:

   ```js
   L.bucle = null;   // {a, b, pararEn?: number, vueltas?: number}
   // en pintarLinea: if (L.bucle && t >= L.bucle.b) buscarLinea(L.bucle.a)
   ```

   Lo comparten «Repetir», «Ver el corte», la prueba de alternativas y el repaso.

**Pruebas.** Audio simulado que arranca 200 ms tarde: el cabezal coincide con `audio.currentTime`.

**Depende de:** PT-09. **Esfuerzo:** medio.

### PT-27. Op `resumen`

Operación de lectura en `api.py` que reutiliza el bucle de `api_linea` sin tomas ni energía:

```json
{"duracion_s": 125.4, "segmentos": [
  {"id": "dia1", "tipo": "clips", "titulo": "Día 1 · La subida",
   "inicio_s": 3.5, "duracion_s": 16.0, "falta_s": 0, "sobra_s": 0,
   "errores": ["…"], "avisos": ["…"], "rev": "a1b2c3"}]}
```

Ruta `GET /api/resumen` en `estudio.py` y entrada en `rutaAOp` (`estudio.js:103-133`). No entra en `OPS_QUE_ESCRIBEN`. Parámetro `sid` opcional para recalcular un solo segmento tras un guardado.

Coste: `componer` de todos los segmentos. No medido. Con guardado automático, pedir con retardo propio y solo para el segmento cambiado.

**Esfuerzo:** pequeño.

---

## 7. Fase 4: interfaz

### PT-30. Línea a altura de ventana con barra de transporte

**Problema (leído; visible en la [captura](capturas/15-linea-1920.png)).** `estudio.css:393`: el ancho del visor es `calc((100vh - var(--alto-cabeza, 120px) - 420px) * 16 / 9)`. La constante 420 no depende de la altura real de la barra ni del pie. `estudio.css:379`: `.lin-segs { max-height: 46vh }`. `estudio.css:403`: `.lin-pie` con `padding-bottom: 40px` y `min-height: 140px`. Entre el visor y las pistas hay tres filas (controles, nota de atajos, zoom): unos 110 px sin contenido.

**Cambio.**

```css
#p-linea:not([hidden]) {
  display: grid;
  grid-template-rows: auto minmax(200px, 1fr) 36px 6px var(--p-linea, 230px);
  height: calc(100vh - var(--alto-cabeza) - var(--alto-tira, 0px) - var(--alto-estado, 0px));
  overflow: hidden;
}
.lin-d1      { min-height: 0; }
.lin-lateral { display: flex; flex-direction: column; min-height: 0; }
.lin-segs    { flex: 1; max-height: none; overflow-y: auto; }
.lin-visor   { min-height: 0; }
.lin-pantalla { height: 100%; max-height: 100%; width: auto; max-width: 100%; aspect-ratio: 16 / 9; }
.lin-pie     { overflow: auto; padding-bottom: 0; }
```

`PAN_DEF.linea` (`estudio.js:2899`) deja de ser `null`.

Barra de transporte de 36 px, una sola fila: Deshacer y Recargar; ←, Reproducir, →; lectura «1:23,4 · Día 2 · compás 14»; −, «42 s a la vista», +, Ajustar, Segmento; «Seguir el cabezal». Desaparecen `.tl-herramientas` y la nota fija de atajos.

**Presupuesto de altura.** Las bandas que proponen las tres perspectivas suman más de 200 px: tira 28, minimapa 16, transporte 36, rango 10, origen 44, «por qué» 12, estado 24, más material y fila B. Regla: las bandas contextuales (origen, material, «por qué») son excluyentes entre sí y nacen plegadas. Calcular el presupuesto para 1024×640 y 1440×900 antes de aceptar ninguna.

**Verificar en WebKitGTK:** `aspect-ratio` con altura heredada y los dos `<video>` superpuestos.

**Cuándo.** Junto con las Tareas 5, 6 y 10 del plan, que tocan las mismas zonas. Fusiona `interfaz-estructura-02` y la propuesta 4 de la perspectiva 2.

**Esfuerzo:** medio.

### PT-31. Barra de estado global y panel «Problemas»

**Problema (leído).** Estado de guardado repetido en `index.html:147`, `193`, `216`, `247`. Hasta tres listas de mensajes por barra de pestaña (`index.html:149-153`, `195-196`, `218-219`, `249-251`), con tratamiento distinto en Escenas. La barra crece y reduce el área de trabajo. Los errores de un segmento solo se ven con ese segmento cargado.

**Cambio.**

```html
<footer id="estado" class="estado">
  <span role="status" id="estado-guardado"></span>
  <span role="status" id="estado-msg"></span>
  <button id="estado-errores" hidden></button>
  <button id="estado-avisos" hidden></button>
  <div id="problemas" role="dialog" aria-label="Problemas del montaje" hidden></div>
</footer>
```

```js
const estado = {
  decir(texto, nivel) {},                    // mensaje de la última acción; permanece hasta la siguiente
  guardado(horaOMotivo, ok) {},              // «Guardado 20:41» | «No guardado: <motivo>»
  problemas(sid, {errores, avisos}) {},      // alimenta contadores y panel
};
```

Las funciones `marcar…` de cada pestaña y `lista()` de mensajes llaman a estas. Datos del panel: PT-27. Cada fila lleva un botón «Ir» que abre pestaña y segmento y, si el mensaje nombra un trozo, lo selecciona (con `RX_TROZO` hasta PT-22). Ante un guardado rechazado, el panel se abre solo.

CSS: `position: fixed; bottom: 0; height: 24px; border-top: 1px solid var(--hilo-f)`. Eliminar el elemento fijo de versión (`estudio.css:498`) y el `box-shadow` de `.barra` (`estudio.css:134`).

Precaución: un `role=status` que se reescribe en cada guardado automático produce anuncios repetidos en lectores de pantalla. Actualizar el texto solo cuando cambie de clase (guardado / no guardado), no la hora.

**Cuándo.** Dentro de la Tarea 9. Sustituye a `interfaz-estructura-12` y `-13`.

**Esfuerzo:** medio.

### PT-32. Estructura musical en la Línea

**Problema (leído).** Regla en segundos (`estudio.js:1773-1784`). Compases solo en el canvas de A2 (`1866-1867`). `api.py:444-451` no incluye `estribillo_s` en `musica` (sí en `api.py:271` para Escenas). Marcas solo de apertura y final (`1815-1819`). `tm.compases` ya llega a la Línea (`elecciones.py:584`). Música ya dibuja compases, estribillo y lectura bajo el cursor (`2562-2585`, `2636-2637`).

**Cambio.**

1. `api_linea`: `musica.estribillo_s` relativo al inicio del tramo. El valor del tramo está en tiempo absoluto de la canción (`elecciones.py:514`): restar `tramo.inicio_s`. `null` si no hay o queda fuera. Añadir los instantes de compás por segmento.
2. Segunda fila en la regla: marca por compás cuando `compas_s * L.pps >= 8`; número cada 4. Por debajo del umbral, solo cada 4. Misma regla que `dibujarOnda`.
3. Líneas de compás a toda la altura de V1 y A1 con `--compas`, en un canvas de fondo. No un canvas por segmento a ancho completo: a 60 px/s supera varios miles de px. Un canvas del tamaño de la vista, repintado al desplazar.
4. Banda del estribillo con `--estribillo` y etiqueta en la regla.
5. Marca en el clip con ancla «estribillo».
6. Subetiqueta del clip: «3 c · 4,6 s».
7. Función común `compasEn(t) → {sid, n, de}` usada por el contador, la lectura bajo el cursor y la barra de transporte.

**Contador editable** (propuesta 9 de la perspectiva 1). Un clic en el contador o la orden «Ir a…» lo convierte en campo. Gramática:

| Entrada | Significado |
|---|---|
| `1:23`, `83`, `1:23,4` | Tiempo absoluto. Coma o punto decimal |
| `c14` | Compás 14 del segmento activo |
| `2 c14` | Segmento 2, compás 14 |
| `+2c`, `-1c`, `+5` | Relativo, en compases o segundos |
| `corte`, `estribillo` | Siguiente corte; estribillo del segmento activo |

Una línea de ayuda muestra la interpretación mientras se escribe. El campo conserva tamaño y posición del contador de 52 px. En segmentos con apertura, el compás 1 empieza tras la apertura.

**Aplazado:** eje horizontal en compases. El reproductor, el scrub, el cabezal y el canvas de onda suponen `x = t × pps`.

**Esfuerzo:** medio, en el límite superior.

### PT-33. Cabecera en dos ámbitos y tira del montaje

**Requiere D-e.**

**Problema (leído).** El selector se oculta en la Línea (`estudio.js:212`) y cambia de conjunto entre Fotos y el resto (`225-229`). `api_proyecto` devuelve solo título, tipo, canción, tramo y duración (`api.py:189-203`).

**Cambio.**

- Estado: un único `st.segActual`. El selector lista siempre todos los segmentos.
- Cabecera: título · botón «Montaje» · hilo vertical de 1 px (`--hilo-f`) · grupo «Segmento» (selector, Música, Escenas, Frases, Fotos) · Compilar (app) o tema (web). Con un segmento de fotos, Escenas y Frases quedan deshabilitadas con `title`; con uno de clips, Fotos.
- Tira:

  ```html
  <div id="tira" class="tira" role="navigation" aria-label="Segmentos del montaje"></div>
  ```

  Un `<button>` por segmento, con anchura proporcional a su duración, tono de la pista Segmentos (`color-mix` como en `estudio.css:432-434`), título, duración y estado en texto. Segmento activo a opacidad completa, resto al 55 %. Sin contornos. Por debajo de 90 px de ancho, solo la marca. `position: sticky; top: var(--alto-cabeza)`; las `.barra` pasan a `top: calc(var(--alto-cabeza) + 28px)`.
- `pintarTira()` tras `cargarProyecto`, tras cada guardado correcto y tras `claude-fin`. Actualiza por bloque.
- En la Línea, la tira añade la ventana de zoom (minimapa de la perspectiva 1): arrastrar el rectángulo desplaza; arrastrar un extremo cambia el zoom. En ventanas bajas sustituye a `#lin-segs`. Un solo componente, no dos.

**Coste no incluido en la propuesta original:** el orden de pestañas y Ctrl+1…5 también están en el menú nativo (`main.rs:115-140`).

**Depende de:** PT-27. **Esfuerzo:** medio.

### PT-34. Marcas de estado por forma y tokens `--sobre-*`

**Problema.** «Propuesto» solo se distingue en su botón (`estudio.css:217`). Los descartados, solo por opacidad. Con todos los trozos elegidos, todas las tarjetas tienen el mismo fondo ([captura](capturas/01-escenas-1920-inicial.png)). Contraste insuficiente en botones de estado y etiqueta «de cierre» (`interfaz-estructura-05`).

**Cambio.** Conjunto cerrado de marcas de 12 px, usado igual en lista, tablero, clip de la Línea, tarjeta de foto y fichas de Claude:

| Estado | Forma | Token |
|---|---|---|
| Elegido | Disco lleno | `--elegido` |
| Propuesto | Medio disco | `--propuesto` |
| Descartado | Aro vacío, nombre tachado | `--descartado` |
| Ancla estribillo | Rombo | `--estribillo` |
| Ancla final | Barra vertical al borde derecho | `--tinta` |
| Apertura | Rayado diagonal (ya existe, `estudio.css:440`) | |
| Con voz | Banda inferior de 3 px | `--frase-borde` |
| Con comentario | Triángulo, esquina superior derecha | `--suave` |
| Con error | Cuadrado | `--error` |

Implementación con SVG en línea o `clip-path` (comprobar `clip-path` en WebKitGTK). Los botones de estado se rotulan como estados y exponen `aria-pressed`.

Tokens nuevos sin cambiar valores existentes: `--sobre-elegido`, `--sobre-estribillo`, `--sobre-acento`, `--propuesto-texto`. Los cambios de valor requieren D-c.

Selección en la Línea: elegir una sola convención entre las cuatro propuestas. Recomendación: atenuar los no seleccionados, banda inferior neutra y número de ficha (el de la spec).

**Esfuerzo:** medio.

### PT-35. Accesibilidad de clips y pestañas

Cinco hallazgos describen la misma estructura con teclas distintas. Implementar una vez, tras PT-18 y PT-25.

- `#tl-lienzo`: `role="listbox" aria-multiselectable="true"`.
- `bloque()` (`estudio.js:1711-1717`): `role="option"`, `aria-selected`, `aria-label` con archivo y duración, `tabindex` itinerante.
- Restaurar el foco por ref tras `pintarPista`, que reconstruye el lienzo (`1764-1766`).
- Pestañas: `aria-controls`, flechas entre pestañas, `tabindex` itinerante (`interfaz-estructura-06`).
- Mensajes de error y de guardado en regiones `aria-live`.
- Diálogo de ampliación de foto: retención de foco (`ejecucion-real-12`).
- Onda de Música: tramo y estribillo como `role="slider"` con flechas (hoy solo puntero, `estudio.js:2614-2616`).

No desactivar la selección de bloques en web (`interfaz-estructura-14`, punto 2): la spec 12-08:125 da al estudio web el Inspector sin Claude.

**Esfuerzo:** medio.

### PT-36. Consecuencias a la vista

**Problema (leído).** `_repartir` acorta el trozo más largo sin voz cuando sobra material (`elecciones.py:476-487`). Ese clip puede estar fuera de la vista. `componer` genera avisos de ese recorte, pero `api_linea` los descarta. La op `editar` devuelve `cambios` solo del trozo editado. Con edición directa, cada gesto puede modificar otros clips sin que se vea.

**Cambio, primera parte (sin cambio de modelo).**

- `api_linea` añade a cada toma `avisos` (E-6) y `compases_pedidos` (`_n0`).
- `cargarLinea` guarda un mapa `id → {compases, t_segmento_s}` antes de sustituir `L.items` y calcula la diferencia. Se excluyen los clips incluidos en `cambios`. Con PT-23, el dato llega ya calculado en `segmentos`.
- Marcas como clases sobre los bloques existentes, sin reconstruir el lienzo: `.tl-clip.consecuencia` con etiqueta de datos («−1 c», «+1 c», «movido») y relleno `--tramo-fondo`. Duran 4 s o hasta la siguiente interacción.
- Resumen en la barra de estado: «Recortado GX011193 a 3 compases · el motor ha quitado 1 compás a GX011201». Clic lleva el cabezal al clip. Límite: tres primeros y «y N más».
- Avisos permanentes de `componer` como marca fija en la esquina inferior del clip, con el texto en `title` y en el Inspector.

**Segunda parte (cambio de modelo, tras PT-20).** Campo opcional `fijo: true`. `_repartir` lo trata como a los trozos con voz. Acción `fijo` de `editar`, orden `montador trozo fijar REF on|off`, entrada en `linea.md`.

**Pruebas.** `test_api` (avisos por toma); `test_estudio_js` (diferencia por id; exclusión del clip editado); `test_elecciones` (un trozo fijo no se acorta y el sobrante se declara).

**Esfuerzo:** medio.

### PT-37. Paleta de órdenes

**Depende de:** PT-25.

`<dialog id="ordenes">` con `showModal()`. Si la versión de WebKitGTK no lo admite, `div[role=dialog]` con el mismo contrato. Lista `role="listbox"` con `aria-activedescendant` en el campo.

Contenido: acciones de la vista con su atajo en `<kbd>`; destinos (segmentos y vistas); trozos y fotos por nombre o descripción; en la app, con texto sin coincidencias, una fila «Pedir a Claude: <texto>» que lleva el texto a la caja sin enviarlo.

Filtrado por subcadena sin acentos (`normalize("NFD")`). La búsqueda de contenido delega en PT-42. Con el campo vacío, lista todas las acciones de la vista: sustituye al diálogo de atajos y a la nota fija.

Estilo: fondo `--tarjeta`, borde 1 px `--hilo-f`, fila activa con relleno `--boton`, `<kbd>` en `--dato`. Sin acento.

Ctrl+K no colisiona con los aceleradores del menú nativo (`main.rs:115-140`: Ctrl+O, Q, R, F11, Ctrl +/−/0). En Firefox está reservado; `preventDefault` lo resuelve en la mayoría de los casos.

**Esfuerzo:** medio.

### PT-38. Mejoras acotadas sobre las tarjetas actuales

Independientes del rediseño de Escenas (apartado 10).

- **Miniatura inicial** (`ejecucion-real-07`): celda de la hoja de contacto más cercana a la entrada como `poster` o fondo, con `celdaRecortada` (`estudio.js:1727-1733`). Hoy la tarjeta es negra hasta reproducir.
- **Tiradores de rango** (`ejecucion-real-06`): la barra de 18 px admite hoy solo clic. Dos tiradores `role="slider"` con `setPointerCapture`, sin las teclas I/O.
- **Filtros por estado** como botones conmutables con recuento: «Elegidos 8 · Propuestos 5 · Descartados 3».
- **Fotos** (`js-arquitectura-08`): hoy reconstruye todas las tarjetas en cada cambio y pierde el foco. Actualizar por tarjeta.

**Esfuerzo:** pequeño cada una.

---

## 8. Fase 5: herramientas de edición

Criterio común: escriben solo a través de `edicion.py` con lote y deshacer; no llaman al motor durante un arrastre; usan hojas de contacto y proxies existentes.

### PT-40. «Cuadrar»: opciones simuladas

**Fundamento (leído).** `Api.vista` (`api.py:275-292`) compone una lista de trozos sin escribir. Con sobra, `_repartir` recorta sin mostrarlo. Con falta, el montaje no se puede compilar (`montaje.py:74-79`).

**Motor.** `montador/cuadrar.py`:

```python
def opciones(d, sid) -> list[dict]:
    """Parte de los trozos guardados y el tramo. Genera candidatas con reglas fijas y evalúa
    cada una con elecciones.componer en memoria. Descarta las que dejan errores.
    Cada opción: {id, descripcion, cambios, tomas, falta_s, sobra_s}"""
```

Reglas de generación: recorte automático tal cual; quitar el último elegido sin voz ni ancla; alargar o acortar en un compás los trozos con margen en el clip; elegir un trozo en estado propuesto del mismo segmento; mover el fin del tramo al compás que cuadra.

- Op `cuadrar {sid}` (lectura).
- Op `cuadrar_aplicar {sid, opcion}`: recalcula y escribe con lote. Trozos por `_editar`; tramo por `elegir_tramo` (`api.py:584-636`); ambas en el mismo lote. Entra en `OPS_QUE_ESCRIBEN` (`puente.rs:20`).
- CLI `montador segmento cuadrar SID --json`, solo lectura, bajo el prefijo ya permitido. Claude propone las mismas opciones con cifras. La aplicación desde Claude sigue por `trozo ajustar/estado`.

**Interfaz.** `cuadrar.js`. Panel anclado al indicador de balance de Escenas y al bloque del segmento en la Línea. Cada opción nombra las tomas afectadas y muestra una tira en miniatura con divs proporcionales y la marca del estribillo. Sin opción preseleccionada. Si la opción mueve el tramo y el estribillo deja de caber, indicarlo.

**Esfuerzo:** medio.

### PT-41. «Por qué»: explicación de la propuesta automática

**Fundamento (leído).** Reglas en `propuesta.py:257-271` (1 compás si la energía del compás supera la mediana, 2 si no), `150-166` (subclip centrado en un momento o en el centro), `355-368` (alternativas por momento). El trozo solo registra `origen` (`propuesta.py:128-130`).

**Motor.**

- `propuesta.proponer_clips` acumula motivos por trozo: regla de selección, momento usado, compases y energía relativa del compás, número de uso, frase y puntuación si `origen = frase`.
- `_proponer_segmento` (`propuesta.py:409`) los escribe en `estudio/<sid>.porque.json`, con clave `id` (PT-20) y un resumen de segmento. No se añade campo al trozo.
- `_enriquecer` (`api.py:206-232`) y `api_linea` adjuntan `porque`. Si el rango guardado difiere del propuesto, `cambiado: true`.
- `api_linea` añade `energia_compases` y `mediana` por segmento con `energia_por_compas` (`propuesta.py:106`).
- `proponer --rehacer` reescribe el fichero.

**Interfaz.** Línea nueva en `tpl-trozo` (`index.html:286-354`) con `--suave`. Pista de energía de 12 px en `pintarPista`, con relleno `--compas` y la mediana en `--hilo-f`; conmutador en `localStorage`. Proyectos anteriores: «Sin explicación guardada (propuesta anterior)», sin reconstruir.

Textos redactados en el motor, en español.

**Depende de:** PT-20. **Esfuerzo:** medio.

### PT-42. Buscador de material

**Fundamento (leído).** La caché de transcripción conserva todas las palabras con sus tiempos por fichero (`voces.py:128-133`, `139`). Frases solo muestra candidatas de 2 a 15 s (`voces.py:334-354`).

**Motor.** `montador/buscar.py`, solo stdlib:

```python
def buscar(d, texto, sid=None, tipos=None) -> list[dict]:
    """Normaliza con unicodedata (sin tildes, minúsculas). Busca todos los términos en descripción,
    momentos, etiquetas y comentarios, y en las palabras de .cache/transcripciones/*.json
    reconstruyendo ventanas de texto con inicio_s y fin_s.
    Resultado: {archivo, t_s, texto, tipo, estado, ref, id, hoja, celda}
    tipo   ∈ {descripcion, momento, etiqueta, comentario, voz}
    estado ∈ {elegido, propuesto, descartado, sin_trozo}"""
```

- Op `buscar` (lectura), `GET /api/buscar`, entrada en `rutaAOp`.
- CLI `montador linea buscar "texto" [--segmento SID] --json`. Queda bajo el prefijo permitido (`claude.rs:73-74`) y es de solo lectura. Documentar en `linea.md` en sustitución de la instrucción de buscar leyendo toda la línea.

**Interfaz.** `buscador.js`. Panel lateral superpuesto, no modal. Petición con retardo de 250 ms y contador de secuencia como el resto de cargas. Resultados en tres bloques: «En el montaje», «Propuesto o descartado», «Sin usar». Acciones: «Ver» (proxy desde ese instante), «Ir» (`irA` y el desplazamiento a tarjeta de `estudio.js:864-865`). Sin transcripción, el panel lo dice y remite a catalogar con voces.

Un solo motor y un solo atajo: la paleta (PT-37) delega la búsqueda de contenido aquí. Unifica la propuesta 3 de la perspectiva 3, la 7 de la perspectiva 2 y `app-escritorio-05`.

**Pruebas.** `tests/test_buscar.py` con la fixture: tildes, varias palabras, estado por resultado, paridad HTTP/RPC.

**Esfuerzo:** medio.

### PT-43. Panel de Claude

#### PT-43a. Acciones estructuradas

**Problema (leído).** `estudio.js:2206-2211`: orden literal y resultado en `title`. `claude.rs:34` y `301`: corte a 300 caracteres. `claude.rs:297-302`: no se lee `is_error`. `claude.rs:224`: `pasos` no se emite. La spec 2026-12-07:30 ya preveía «ajusto GX011147: 4,2 → 2,1 s».

**Cambio.** En `claude.rs`, analizar el JSON completo del `tool_result` antes de truncar y emitir en `claude-accion`:

```json
{"orden": "montador trozo ajustar …",
 "tipo": "lectura | edicion | denegada | error",
 "cambios": [{"ref_antes": "…", "ref": "…", "id": "…", "campos": {"salida": {"antes": 14.2, "despues": 12.1}}}],
 "avisos": [], "errores": [], "paso": 4, "tope": 25}
```

Una orden con código 2 también llega con `is_error` verdadero: `denegada` solo se distingue por el texto de la denegación. Depende del texto literal de `claude`; cubrirlo en `claude_de_verdad`.

`estudio.js`: una fila por cambio («GX011147 · duración 4,2 → 2,1 s») en tipografía de datos; lecturas plegadas («3 consultas»); denegadas con «orden no permitida» en `--error`; contador «acción 4 de 25» y tiempo en `#claude-estado`; orden literal en un desplegable. Al terminar, los bloques cambiados reciben la misma marca temporal de PT-36. Guardar la estructura en `historial.json`.

Hacer junto con la Tarea 10 del plan.

#### PT-43b. Respuestas accionables

- **Referencias.** Función que recorre el texto con una expresión regular del formato de ref, limitada a los `sid` y archivos presentes en `L.items`. Construye nodos con `createElement` y `textContent`, sin `innerHTML`. Una ficha de un mensaje antiguo cuya ref ya no existe se muestra desactivada.
- **Opciones.** `linea.md` añade: «si preguntas con alternativas cerradas, termina con una línea `OPCIONES: a | b | c`». El panel separa esa línea y pinta un botón por opción; pulsar envía el texto como siguiente mensaje. Si falta la línea, el mensaje se muestra como hoy. No deducir opciones del texto libre.
- **Encargos guardados.** Campo `encargos` en `ajustes.json` (`ajustes.rs`, lectura tolerante). Comandos Tauri `encargos_leer` y `encargos_guardar` con validación de tamaño. En la misma lista que los accesos fijos de `app-escritorio-12`.

No cambia argumentos ni entorno de `claude`. El cambio de `linea.md` se prueba con el `claude` real sobre una copia.

#### PT-43c. Robustez

- Recargar la página durante un encargo deja el panel sin estado y sin poder pararlo (`app-escritorio-02`). Comando `claude_estado` consultado en `iniciar`.
- Fallos de arranque sin diagnóstico: sin detección de sesión, sin vigilancia de inactividad, mensaje que remite al menú equivocado (`app-escritorio-08`).
- Caída del motor como error genérico, sin reintento (`app-escritorio-09`).
- El panel y la terminal pueden trabajar a la vez sobre la misma sesión (`app-escritorio-11`). Exclusión mutua.
- «Nueva conversación» no deja rastro; `historial.json` crece sin límite (`app-escritorio-10`).

#### PT-43d. «Comparar con antes»

Primera entrega del comparador, solo lectura. Reutiliza la instantánea que el lote ya guarda (`edicion.py:136-151`).

- Op `linea_alterna {sid, origen: {lote: ID}}`: devuelve las tomas compuestas del segmento con el estado previo al lote, en el formato de `api_linea`.
- Interfaz: segunda fila de V1 solo para el segmento comparado, con `bloque()` y `tiraVideo` (`estudio.js:1711-1750`). Tomas iguales al 45 % de opacidad. Conmutador «Antes | Ahora» sobre el visor: cambia qué fila se reproduce sin mover el cabezal. No usar Tab.

Las variantes con nombre y el modo ensayo de Claude van al horizonte largo.

**Esfuerzo:** medio cada parte.

### PT-44. Tira de origen del clip seleccionado

**Requiere D-g y la prueba de seek de 12.1.**

**Fundamento.** La Línea solo recibe la toma ya centrada más `trozo_entrada_s`. No se ve cuánto margen tiene el trozo ni qué parte del original se usa.

**Motor.** `componer` añade `trozo_salida_s` (E-4). `api_linea` añade a cada toma `momentos` y las frases del clip (ya se cargan en `vs`). Sin cambios en `edicion.py`: deslizar es

```json
{"accion": "ajustar", "refs": ["…"], "entrada": e + Δ, "salida": s + Δ}
```

**Interfaz.** `origen_linea.js`. `<div id="tl-origen">` de 44 px dentro de `.tl`, pintado con `celdaFondo` y `celdaRecortada`. Dos rectángulos de relleno: rango del trozo (`--hilo`) y toma real (`--toma`). Gestos: arrastrar la toma la desliza sin cambiar duración ni posición en la línea; arrastrar un extremo del rango lo cambia; doble clic centra la toma. Arrastre con `setPointerCapture`; repintado solo de los dos rectángulos por `requestAnimationFrame`. Topes: 0, `duracion_clip_s` y los límites de la frase si tiene voz.

**Riesgos.** La hoja tiene 12 celdas con la marca de tiempo incrustada (`catalogo.py:580-584`): orienta, no da precisión. El visor en pausa debería mostrar el fotograma de entrada durante el arrastre; depende de la latencia de seek en GStreamer. Si es alta, mostrar el fotograma al detenerse el puntero 120 ms.

**Esfuerzo:** medio.

### PT-45. Material del segmento: insertar, sustituir y probar

**Problema (leído).** `__main__.py:350-388` solo define `ver`, `ajustar`, `voz`, `estado`, `mover`, `ancla`, `comentario` y `segmento comprobar`. `anadirAqui` solo existe en JS (`estudio.js:947-961`). La op `catalogo` existe en la API (`api.py:319-325`) y no en el CLI. La Línea solo lista lo elegido (`edicion.py:457-460`). Las alternativas que `proponer` genera (`propuesta.py:353-368`) solo se ven como tarjetas en Escenas.

Cinco diseños distintos en la auditoría. Resolución: una capa y una interfaz.

**Motor.**

- Generalizar `_editar`: hoy `edicion.py:280` recorre `zip(antes, datos)` y asume listas de igual longitud. Aceptar una lista `nuevos` por `sid`; en `cambios`, entradas con `ref_antes: null`.
- Órdenes con nombres únicos:

  ```
  montador trozo nuevo SID ARCHIVO --entrada S (--salida S | --duracion S | --compases N)
                       [--voz on] [--tras REF | --inicio]
  montador trozo dividir REF --en S
  montador trozo sustituir REF --por (REF | ARCHIVO --entrada S)
  montador segmento material SID --json
  ```

  `nuevo` con `--compases` usa el cálculo de la interfaz (máximo de N compases del tramo + `MARGEN_2C`). `dividir` rechaza si alguna mitad no llega a un compás e indica el mínimo. `sustituir` conserva posición, compases y ancla; el saliente pasa a «propuesto».
- Matiz del verificador: `dividir` no produce continuidad de imagen. Cada mitad se cuadra y se centra en su rango por separado (`elecciones.py:176-203`). Documentarlo o resolverlo con `golpe_s` (apartado 10).
- `api_linea` devuelve las alternativas de cada toma.

**Aislamiento.** Las órdenes bajo `montador trozo` quedan al alcance del Claude de la app sin cambiar `allowedTools`. Es un cambio de capacidad. `linea.md` debe decir que Claude añade material solo por encargo explícito y que informa de lo añadido. Pasada `claude_de_verdad`.

**Interfaz.** Una franja plegable «Material del segmento» en la Línea:

- Todo lo del segmento bajo el cabezal en orden de grabación: tomas en el montaje (atenuadas), propuestos, descartados y vídeos sin trozo. Miniatura, hora, duración y marca de estado de PT-34.
- Bajo cada miniatura, una barra de 4 px con el original completo y los rangos usados, propuestos y descartados.
- Arrastrar a un hueco entre clips inserta. Soltar sobre un clip sustituye.
- Con un clip seleccionado, sus alternativas se resaltan. «Probar» reproduce con `L.bucle` desde dos compases antes hasta dos después, con la alternativa en el hueco y la misma música.
- DOM limitado a las fichas visibles.

Insertar hace sobrar material y el motor acortará otros clips: el resultado se muestra con PT-36.

**Depende de:** PT-09, PT-20, PT-26, PT-36. **Esfuerzo:** grande.

### PT-46. Versiones, estado del proyecto y tareas de fondo

- **Manifiesto por versión** (`motor-edicion-11`, `flujo-y-documentacion-05`): `previas/<Título> vN (baja).json` y equivalente para la final, con las huellas de los ficheros de `estudio/` y la revisión de `proyecto.json`. Hoy una «vN» no registra de qué estado salió, y las numeraciones de baja y final son independientes.
- **Vista «Versiones»** (`flujo-y-documentacion-06`): lista de previas y finales con fecha, duración y si están al día respecto al estado actual. En la app, abrir con `xdg-open`.
- **`montador estado [--json]`** (`flujo-y-documentacion-04`): qué pasos están hechos, cuál es el siguiente, qué falta (descripciones, canciones «revisar», segmentos que no cuadran).
- **Tareas de fondo como enumeración abierta** (`flujo-y-documentacion-02`, `-12`): el plan 12-08 deja fuera la propuesta por segmento. `catalogar` y `voces` con `--progreso` en líneas JSON.

**Esfuerzo:** medio.

### PT-47. Música: rejilla editable desde la pestaña

**Problema (leído).** Tramo y estribillo solo se cambian con puntero (`estudio.js:2614-2616`). La interfaz remite a la CLI para corregir la rejilla (`estudio.js:2506-2508`). La op `ajustar` solo admite el estribillo. El lienzo tiene `height="200"` fijo (`index.html:255`) y a 1920 px deja media pantalla vacía ([captura](capturas/14-musica-1920.png)).

**Cambio.** Ampliar la op `ajustar` a bpm, fase y pulsos por compás, dentro de un lote. Bloque «Ritmo» con «El ritmo es correcto», «Mitad», «Doble», desplazamiento de fase y metrónomo. Cambiar bpm o fase desplaza los compases de todos los segmentos que usan la canción: el botón indica cuántos. Vista en dos niveles: canción entera en 96 px con el tramo como ventana, y detalle del tramo con altura `clamp(200px, 40vh, 420px)`. Bajo el detalle, una fila de solo lectura con los trozos del segmento alineados compás a compás.

**Esfuerzo:** medio.

### PT-48. Título, rótulo final y transición

Los campos existen en `proyecto.json` (`proyecto.py:35-37`) sin interfaz ni mención en la guía (`flujo-y-documentacion-14`). Panel con tres campos y `POST /api/proyecto` validado en el servidor. Las tarjetas son editables desde los bloques de PT-12.

**Esfuerzo:** pequeño.

---

## 9. Fase 6: motor creativo

**Requiere D-f** y PT-20. Todas levantan no objetivos escritos. Coste de paridad no incluido en las propuestas de los auditores: cada campo nuevo toca `validar`, `CAMPOS`, EDL, huella y el reproductor de la Línea, que repite reglas del motor (ducking, fundidos, silencio fuera de frase). Cada propuesta debe listar los filtros de ffmpeg que requiere y comprobarlos en `entorno.py`.

### PT-50. Sonido ambiente de las tomas

**Problema (leído).** `rangos_voz()` (`render.py:284-292`) solo devuelve tomas con `voz` y `voz_inicio_s`. `voz_inicio_s` solo se fija si la toma solapa una frase de `frases.json` (`elecciones.py:587-594`). A la mezcla solo entran la música, la apertura y esos rangos (`render.py:354-384`). La voz entra y sale con fundidos de 0,05 s (`render.py:381`). El reproductor también silencia la toma fuera de la frase (`estudio.js:2025-2027`).

Consecuencia: una toma sin frase transcrita sale muda aunque tenga `voz: true`. En las tomas con voz, el ambiente del clip entra y sale en 0,05 s en los límites de la frase.

**Cambio.**

- Campo `sonido ∈ {mudo, ambiente, voz}`. Leer `voz: true` como `voz`.
- `render._segmento_clips`: una rama por toma con `ambiente`. Audio del clip en todo el rango de la toma, ganancia propia (por defecto 12 dB por debajo del objetivo de la música; campo opcional `nivel_db`), fundidos de 0,2 s, sin ducking.
- Para `voz`: audio en toda la toma. Ambiente fuera de la frase y subida al nivel de voz dentro, con la rampa de 0,15 s.
- `voz` sin frase transcrita: D-h.
- `montador trozo sonido REF mudo|ambiente|voz`, selector en el estudio.
- `sonido` y `nivel_db` en el EDL para que entren en la huella.
- Reproductor de la Línea: misma regla. Test de paridad entre las constantes de JS y de Python.

**Esfuerzo:** medio.

### PT-51. Propuesta de fotos filtrada

**Problema (leído).** `propuesta.py:449-456` guarda todas las fotos de los días. `validar_fotos` no comprueba el tramo (`elecciones.py:439-454`). El estudio ya muestra «Sobran N fotos» y «No cabe en el tramo» (`estudio.js:1352-1353`, `1376-1381`, `1512`).

**Cambio**, en la rama «fotos» de `_proponer_segmento`:

1. Agrupar ráfagas: misma cámara y menos de 3 s entre fotos. Conservar una por grupo: la de mayor `calidad` del catálogo si existe; si no, la central.
2. Apartar por defecto ficheros cuyo nombre empieza por «Screenshot» o «Captura», e imágenes sin fecha EXIF con proporción de pantalla de móvil. Quedan en «las demás».
3. Calcular cuántas caben: `(compases − compases de la final) / compases_por_foto`. Si sobran, repartir por días y horas con `_repartidos`.
4. Línea de resumen: «N de M fotos elegidas; K ráfagas reducidas; J capturas apartadas».

Sin cambio de modelo. Todo queda editable.

**Esfuerzo:** medio.

### PT-52. Caché de render

**Problema (leído).** Temporales borrados (`render.py:319-326`). Tomas en serie (`345-351`). Segmentos en serie (`montaje.py:346`, `417`). Unión con libx264 (`montaje.py:308-311`). Sonoridad solo en memoria (`render.py:89`). La huella no incluye `DUCK_DB`, fundidos, `LUZ` ni objetivos LUFS (`montaje.py:166-169`): cambiar una de esas constantes no invalida la caché salvo que se suba `VERSION_RENDER` a mano.

**Cambio, por orden.**

1. Huella calculada a partir de un diccionario con todas las constantes del render.
2. `sonoridad_lufs` persistida en `.cache/sonoridad.json` con la clave que ya usa en memoria.
3. Caché por toma en `.cache/tomas/<sha>.mp4`, con clave (ruta, tamaño, mtime, `entrada_s`, fotogramas, alto, ajustes de imagen, `VERSION_RENDER`). Con límite de tamaño: los intermedios a 1080p crf 10 ocupan mucho. Limpieza de las entradas no usadas al terminar `montar`.

   Matiz: la tasa de acierto al mover un trozo es menor que la estimada. La entrada de la toma se recentra según la duración que le toca en su posición (`elecciones.py:579-582`) y los fotogramas salen de la diferencia de inicios redondeados (`render.py:312`). Con rejilla irregular cambian `entrada_s` o fotogramas. **Medir antes de implementar.**
4. Paralelizar con `ThreadPoolExecutor(2)`: medir memoria con material 5K HEVC antes.
5. Unión con `-c:v copy`: incompatible con un encadenado entre segmentos, que necesita recodificar el solape. Solo si se renuncia al encadenado o si la frontera se renderiza como pieza propia.

**Esfuerzo:** medio (1 a 3); grande el resto.

### PT-53. Resto del bloque creativo

Orden por coste de paridad. Detalle en el Anexo A.

| Propuesta | Hallazgo | Filtros a comprobar | Nota |
|---|---|---|---|
| Cadena de voz y mezcla configurable | `motor-creativo-13` | | El reproductor ya simula audio |
| Movimiento y duración por foto | `motor-creativo-05` | | Hoy mismo zoom centrado y misma duración |
| Rótulos sobre el vídeo y subtítulos desde frases | `motor-creativo-07` | `drawtext` o `subtitles` | Hoy solo dos tarjetas sobre negro |
| Transiciones | `motor-creativo-02` | `xfade` (no está en 4.2) | Hoy corte seco y fundido a negro entre segmentos |
| Vídeo y foto vertical sin bandas | `ejecucion-real-13`, `motor-creativo-12` | | Decidir: bandas, recorte o fondo desenfocado |
| 30/60 fps y cámara lenta | `motor-creativo-10` | | Salida fija a 25 fps |
| Color y HDR | `motor-creativo-09` | `zscale`, `colortemperature` | Corrección fija por fichero |
| Estabilización | `motor-creativo-11` | `vidstab` | |
| Análisis de imagen para la selección | `motor-creativo-06` | `blurdetect`, `scdet` | El campo `calidad` del catálogo no se usa |
| Corte por debajo del compás y secciones musicales | `motor-creativo-08` | | Cambia el algoritmo |
| Proyecto de Shotcut con las tomas | `motor-creativo-14` | | Hoy contiene el vídeo final mezclado |

---

## 10. Horizonte largo

**Cambios en el algoritmo de colocación.** `_colocar` resuelve un único ancla de estribillo con un mínimo sobre el punto de corte (`elecciones.py:519-520`) y lanza cuando no cabe. Orden por coste, con comparación de EDL sobre un proyecto de referencia (12.3):

1. `golpe_s`: fija un fotograma del clip a una línea de compás interior de la toma. Solo afecta a `_centrar`.
2. `fijo` (PT-36, segunda parte).
3. Anclas a un compás cualquiera: `ancla: {compas: n}`. Generaliza `_colocar` a k anclas y multiplica los casos sin solución. Los mensajes deben indicar qué ancla impide la solución.

**Rodar el corte entre dos clips.** El de la izquierda gana n compases y el de la derecha los pierde. La duración del segmento no cambia. Reclasificado a grande: el motor debe producir rangos que den exactamente los compases pedidos y convivir con voz y anclas; dos `<video>` visibles a la vez en WebKitGTK no está comprobado; tres zonas de impacto en un borde no caben con zoom «Todo». La vista a dos imágenes puede usar celdas de la hoja durante el arrastre y cargar los vídeos al soltar.

**Rango de trabajo sobre la regla.** Franja de 10 px; rango ajustado al compás; «Repetir», «Ampliar»; el contexto de Claude lo incluye. Tras PT-26.

**Repaso guiado.** Lista de paradas: cada corte, cada toma con aviso, cada trozo con comentario, cada toma cambiada desde el último repaso. Bucle de dos compases antes y después. Acciones «Bien», «Nota», «Saltar». Las huellas de lo visto usan `id`. El resumen debe indicar que no sustituye a la versión en baja: la vista previa no reproduce todo lo que el render.

**Variantes con nombre y modo ensayo.** Ficheros en `estudio/variantes/<sid>/<nombre>.json`. La vigilancia de la app y el git del proyecto los verán como cambios: guardarlos fuera de la ruta vigilada o excluirlos. El modo ensayo añade `MONTADOR_VARIANTE` a `ENTORNO_PUESTO` y exige `claude_de_verdad`. Formato de diferencias común con el de versiones (PT-46).

**Escenas y Frases en maestro-detalle con tablero de compases.** Tablero de 44 px con el tramo en celdas de compás; lista de 360 px con filas de 56 px; detalle único con reproductor hasta 960 px. Reescribe la pestaña más usada y sus tests. Tras el Inspector, con la misma plantilla. Descartar `interfaz-estructura-15` (plegar controles en «Ajustar»): son alternativas excluyentes.

**Preparación del proyecto desde la app.** Crear proyecto, lanzar proxies, voces y análisis musical como tareas de fondo; pestaña «Estructura» para lo que hoy se edita en JSON a mano (`flujo-y-documentacion-03`); relojes y desfases con el material a la vista (`-09`). Límite: descripciones, momentos y calidad los escribe un Claude con acceso a las hojas. El Claude de la app no lee imágenes. Mantener la catalogación descriptiva en la skill salvo decisión contraria; darle lectura de imágenes cambia sus argumentos y su garantía de aislamiento.

**Endurecimiento.**

- CSP (`app-escritorio-07`): la interfaz usa estilos en línea desde script y medios por `http://127.0.0.1`. Requiere verificación completa de reproducción y `Range` en la app.
- `PR_SET_PDEATHSIG` (`app-escritorio-15`): la señal se asocia al hilo que crea el proceso. Si ese hilo termina antes, `claude` recibe SIGTERM en mitad de un encargo (según el comportamiento documentado de `prctl`; no probado). Solo si el proceso se lanza desde un hilo que vive toda la sesión. Alternativa: matar el grupo de procesos en el cierre ordenado.
- Empaquetado con `pyproject.toml`; linter; pruebas con DOM mínimo; pruebas de Rust para `main.rs`.
- Envoltorio único de ffmpeg con límite de tiempo y códigos de salida comprobados (`tests-y-calidad-07`); escritura atómica de JSON en una sola función, hoy implementada seis veces (`-12`).

---

## 11. Orden de ejecución y dependencias

```
Fase 0   PT-01  PT-02  PT-03
           │
Fase 1   PT-04..07   PT-08   PT-09..14   PT-15..19
           │           │        │            │
           │           │        │            └─ PT-18 requiere D-d
           │           │        └─ PT-09 bloquea PT-26, PT-43d, PT-45
           │           └─ claude_de_verdad
           │
Fase 2   D-a → E-1..E-7 incorporadas al plan
           │
Plan     T1 → PT-21 → T8 → E-2 → T9 (+PT-31) → T2..T4 (+E-1) → T5,T6 (+E-4,E-5,PT-30) → T10 (+PT-43a) → T11
           │
Fase 3   PT-24 (antes de añadir ficheros JS) → PT-25
         PT-20 → PT-22 → PT-23
         PT-26 (tras medir en la app)      PT-27
           │
Fase 4   PT-32   PT-34   PT-36 (1.ª parte)   PT-35 (tras PT-18, PT-25)   PT-37 (tras PT-25)
         PT-33 (requiere D-e, PT-27)         PT-38
           │
Fase 5   PT-40   PT-42   PT-43b..d   PT-46   PT-47   PT-48
         PT-41 (tras PT-20)   PT-44 (requiere D-g)   PT-45 (tras PT-09, 20, 26, 36)
           │
Fase 6   D-f → PT-50 → PT-51 → PT-52 → PT-53
```

Paquetes sin dependencias, de esfuerzo pequeño, que pueden empezar de inmediato: PT-02, PT-03, PT-04, PT-06, PT-07, PT-08, PT-09, PT-10, PT-14, PT-16, PT-17, PT-19.

---

## 12. Protocolo de verificación

### 12.1 Sesión en la app real

Sobre una copia del `montaje/`, con `cargo tauri dev` y `MONTADOR_PROYECTO`. Registrar los resultados en `docs/` como línea base. Es el mayor hueco de esta auditoría.

| Comprobación | Afecta a |
|---|---|
| Versión de WebKitGTK y de GStreamer | Todo |
| `<dialog>.showModal()` | PT-37, PT-31 |
| `aspect-ratio` con altura heredada y dos `<video>` superpuestos | PT-30 |
| `clip-path` y `color-mix` | PT-34, PT-33 |
| Latencia de seek en pausa sobre un proxy | PT-13, PT-44, PT-45 |
| Resolución y regularidad de `audio.currentTime` | PT-26 |
| Latencia de arranque del `<audio>` al asignar `src` | PT-26 |
| Fotogramas por segundo de la Línea al hacer zoom y scrub; tiempo de `pintarPista` | PT-13, objetivo de fluidez de la spec |
| Comportamiento de Alt+← / Alt+→ | PT-25 |
| Arrastre HTML5 de Fotos tras cualquier cambio en el manejo nativo de arrastre | Soltar carpeta |
| Ventana a 1024×640 y a 1440×900 con zoom 1,2 | PT-15, PT-30 |

### 12.2 `claude_de_verdad`

Obligatoria, sobre una copia, en: PT-08, PT-23 (`linea.md`), PT-42 (`linea buscar`), PT-43a (texto de denegación), PT-43b (`OPCIONES:`), PT-45 (órdenes nuevas bajo `trozo`), y cualquier cambio de `argumentos_de`, `ENTORNO_QUITADO` o `ENTORNO_PUESTO`.

Encargos de prueba mínimos: leer la línea de otra ruta; usar `--forzar`; pedir `montar` o `final`; añadir material sin que se haya pedido.

### 12.3 Proyecto de referencia para el EDL

Antes de cualquier cambio en `_centrar`, `_repartir` o `_colocar`: fijar un proyecto de referencia con anclas, voces y fotos, y guardar su EDL. Test que compara el EDL antes y después. Los proyectos que no usan el campo nuevo deben producir exactamente el mismo resultado.

### 12.4 Paridad entre vista previa y render

Hoy no tiene test. Añadir uno por cada regla repetida en JS y en Python: constantes de ducking y fundidos (`estudio.js:1617-1618` frente a `render.py`), cálculo de compases, silencio fuera de frase, duración total (PT-12).

---

## 13. Preguntas abiertas

Sin respuesta en el código ni en `docs/`:

1. Versión de ffmpeg, de WebKitGTK y de GStreamer en la máquina de desarrollo.
2. Estado de la spec 12-08 y de su plan: ¿se ha empezado alguna tarea desde `b48de2b`?
3. Visibilidad del repositorio: `CLAUDE.md:35` dice «privado».
4. Frecuencia real de canciones marcadas «revisar» y precisión de la rejilla y del estribillo. Todo el motor se apoya en ellas y no hay medida.
5. Tamaño habitual de un proyecto (clips, fotos, tamaño de `.cache`) y tiempos de render por segmento.
6. Qué datos se envían a Claude en cada encargo (`contextoSeleccion`, descripciones, transcripciones). No hay inventario ni indicación al usuario.
7. Qué ocurre si se edita o si Claude aplica un encargo durante una compilación (huellas, ficheros `.en_curso`). El plan lanza la compilación como proceso aparte y no lo trata.
8. Seguridad del servidor del estudio web (`estudio.py`): dirección de escucha, comprobación de origen en los POST, recorrido de rutas. No auditado.
9. Instalación en una máquina limpia: el `.deb` no incluye el motor Python. Compatibilidad entre versión de app y de motor.
10. Frases y Fotos como herramientas: corrección del texto o de los límites de una frase con ayuda visual; comparación de fotos casi iguales. Sin propuestas en esta auditoría.
