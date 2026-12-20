# Exportar con opciones: diseño

Fecha: 2026-12-19. Estado: para la aprobación de Arturo. Requiere la fase B de la Línea (marcas de entrada y salida, 0.3.0).

## Intención

Arturo quiere más opciones al exportar, como en los editores habituales. Sus vídeos terminan en dos sitios:

- **la tele 4K**, reproduciendo el archivo exportado directamente (no desde la app de YouTube);
- **YouTube**, donde los sube.

También los ve a menudo en este portátil, que es un equipo modesto.

Su material de origen es sobre todo de GoPro, a 5K y 4K y a 25 fps (por ejemplo, Picos de Europa: 45 tomas a 5120×3840). Hoy la final se queda en 1080p y desaprovecha esa resolución. El valor está en la **calidad** y en la **compatibilidad con la tele**, no en formatos nuevos.

## Cómo es hoy

- «Compilar ▾» ofrece dos opciones:
  - **previa:** 540p en `previas/`;
  - **final:** pasa por el diálogo nativo de confirmación en Rust (E-1) y escribe en `Montajes/<Título>/` cuatro cosas, siempre todas:
    - el vídeo a 1080p (H.264 CRF 18, AAC 192k, 25 fps);
    - la previsualización a 540p;
    - la versión de móvil a 720p;
    - el `.mlt` de Shotcut.
  - La versión es «<Título> vN» y nunca se pisa.
- El render va por segmentos (`render_segmento`, con caché por huella y alto) y después se unen (`unir`). Los filtros de realce ya se escalan con el tamaño del cuadro (`W`/`H`).

## Objetivos

1. **Perfil 4K (2160p)** para la tele y YouTube, además del 1080p de hoy.
2. **Qué exportar:** todo el montaje, un segmento o el tramo entre las marcas de la Línea.
3. **Extras que se pueden marcar o no:**
   - una copia a 1080p, para el portátil y como respaldo;
   - los capítulos de YouTube;
   - fotogramas candidatos para la miniatura;
   - la versión de móvil;
   - la previsualización a 540p;
   - el proyecto de Shotcut.
4. Que el archivo se reproduzca sin problemas en una tele por USB y en el portátil.

## Fuera de alcance (y por qué)

- **Vertical 9:16:** es casi otra edición, porque hay que decidir el encuadre de cada toma, y su uso no lo pide.
- **H.265, AV1, ProRes, GIF y exportar solo el audio:** H.265 falla en algunas teles por USB, y lo demás no encaja con su uso.
- **Más de 25 fps:** el material es de 25 fps.
- **Subir a YouTube desde la app:** no se pide, y supondría credenciales.

## Lo que no puede pasar

- Que la tele no reproduzca el archivo, o que se atasque por un pico de tasa de bits.
- Que el 4K se convierta en el render por defecto sin que él sepa lo que tarda.
- Que algo se escriba en `Montajes/` sin pasar por la confirmación nativa.
- Que se pise una versión anterior.
- Que la previa o las partes de la interfaz se vuelvan más pesadas.

## Enfoques considerados

- **A. El motor acepta un perfil, se renderiza una vez a la resolución mayor y las copias se reescalan desde ahí** (elegido). El 4K sale del pipeline actual (segmentos y unión) con el alto 2160. La copia a 1080p y la de móvil se recodifican desde ese máster, igual que hoy se hace la de móvil desde el 1080p (`recodificar`). Así hay un solo render caro.
- **B. Renderizar cada resolución por separado:** dobla el tiempo y no mejora nada.
- **C. Renderizar a 1080p y escalar a 4K:** no gana nitidez y solo ocupa más. YouTube premia el detalle real, no el tamaño.

## Diseño

### Perfiles

Son pocos, con nombre de destino y sin parámetros técnicos a la vista:

| Perfil | Vídeo | Audio | Para |
|---|---|---|---|
| **4K, para la tele y YouTube** (por defecto) | 3840×2160, 25 fps, H.264 High, `-level 5.1`, yuv420p, CRF 18 con techo `-maxrate 40M -bufsize 80M`, `+faststart` | AAC 192k 48 kHz | tele 4K por USB, YouTube |
| **1080p** (el de hoy) | 1920×1080, igual que hoy, con techo `-maxrate 20M -bufsize 40M` y `-level 4.1` | igual | si tiene prisa |

- El techo de tasa de bits y el nivel H.264 son los que mantienen la compatibilidad con la tele. Los valores exactos los valida el implementador con `ffprobe` y la decisión queda anotada. *(Decisión de Claude: H.264 y no H.265, por la compatibilidad USB.)*
- La sonoridad, el limitador a −3 dBFS y la parada por pico de más de −1 dBTP no cambian.
- Las fotos se renderizan también a 2160 con su mismo código: los filtros ya dependen de `W`/`H`.
- Las tomas intermedias a 2160 con CRF 10 ocupan mucho disco temporal. Se comprueba el espacio libre antes de empezar, y si no llega se avisa y no se arranca. *(Decisión de Claude.)*

### Qué exportar

- **Todo el montaje:** lo de hoy.
- **Un segmento:** se elige en una lista, por el título del segmento.
- **Entre marcas:** el tramo `a`–`b` de la Línea. Solo está disponible si hay marcas. Se recorta del máster unido, sin tocar la caché de segmentos, y con un fundido corto de sonido en los dos bordes para que no chasquee.
- **Nombres** *(decisión de Claude)*: la versión sigue siendo «<Título> vN». Una exportación parcial añade un sufijo:
  - «<Título> vN – <título del segmento>»;
  - «<Título> vN – tramo 1m30-2m55».

  Todo va a `Montajes/<Título>/` y nunca se pisa.

### Extras (casillas)

Se recuerdan entre sesiones en `localStorage`. Por defecto:

| Extra | Por defecto | Qué es |
|---|---|---|
| Copia 1080p | sí (con perfil 4K) | se reescala del máster; para el portátil y como respaldo |
| Capítulos de YouTube | sí (solo con «Todo») | `…vN – capítulos.txt`: `0:00 <título del segmento>`, uno por segmento, listo para pegar en la descripción |
| Fotogramas para la miniatura | sí | 4 JPG de 1280×720 sacados del máster, en los anclajes (apertura, estribillo, final) y en el centro de la toma más larga |
| Versión de móvil 720p | no | la de hoy |
| Previsualización 540p | no | la de hoy |
| Proyecto de Shotcut | no | el `.mlt` de hoy, que apunta al máster |

- Las reglas de YouTube para los capítulos son: el primero en 0:00, al menos 3 y cada uno de 10 s como mínimo. Si no se cumplen, el `.txt` se escribe igual, con una línea de aviso arriba.
- Cambiar lo que viene marcado por defecto respecto a hoy (móvil, 540p y Shotcut pasan a «no») es una decisión de Claude que Arturo puede corregir.

### Interfaz

- «Compilar ▾ → Final» pasa a ser **«Exportar…»** y abre un diálogo de la app con:
  - el perfil;
  - qué exportar;
  - los extras;
  - una línea con la duración del tramo y una estimación del tiempo de render.
- La estimación sale del tiempo medido en el último render del proyecto, si lo hay. Si no, se muestra «4K tarda unas 3-4 veces más que 1080p».
- El botón «Exportar» del diálogo llama a `compilar` con las opciones. **Rust valida las opciones con una lista cerrada** (perfil, alcance, extras) y las muestra en el diálogo nativo de confirmación: «Vas a exportar en 4K … con copia 1080p y capítulos … ¿Seguro?». La página no puede saltarse esa confirmación (E-1).
- El progreso usa los tramos de `compilar.js`, ampliados con los pasos nuevos (copia 1080p, miniaturas, capítulos).
- Al terminar se muestra la lista de archivos escritos, con «Mostrar en la carpeta».
- La previa (540p) no cambia.
- Estilo: tokens de `estudio.css` y ningún borde de color de acento.

### Motor y CLI

- `montador final --confirmado [--perfil 4k|1080] [--segmento ID | --desde S --hasta S] [--extras copia1080,capitulos,miniaturas,movil,previa,mlt] [--progreso]`.
- Sin opciones nuevas, el comportamiento es el de hoy: 1080p y las cuatro salidas. La skill y la guía siguen funcionando.
- El `tareas.rs` de la app construye esa línea a partir de las opciones validadas.
- Las salidas parciales y el aviso de lo que quedó escrito siguen las reglas actuales («…en_curso…» y no se borra el máster).
- La skill `montaje-video` y `docs/GUIA.md` documentan las opciones nuevas. La regla «nada en alta sin un sí, renderiza» se aplica igual a cualquier perfil.

### Memoria acotada: unión por fragmentos *(añadido el 2026-12-19 a petición de Arturo)*

Arturo quiere exportar vídeos largos en 4K sin que se sature la memoria del equipo. Hoy cada toma ya se recodifica sola,
pero la composición de un segmento y la unión de los segmentos abren todas sus entradas en una sola orden de ffmpeg.
En 4K, la memoria crece con el número de entradas.

- **Transición horneada.** El fundido a negro de los últimos `dur_s` y el hueco de negro en silencio se renderizan al
  final de cada segmento (y en las tarjetas). El resultado final es el mismo que hoy, pero sin que la unión tenga que
  mezclar nada.
- **Unión sin recodificar.**
  - Todos los fragmentos salen con los mismos parámetros: resolución, fps, códec, perfil, nivel, pix_fmt, `timebase`
    y AAC 48 kHz.
  - Se juntan con el demuxer `concat` y `-c copy`, con memoria casi constante.
  - Si los saltos de audio AAC en las uniones dan clics, el audio se recodifica entero en un paso aparte (es barato) y
    el vídeo sigue copiándose.
  - El techo de tasa de bits y las etiquetas bt709 se aplican a cada fragmento.
- **Tomas por tandas.** Dentro de un segmento, las tomas intermedias se componen en tandas de pocas entradas, como
  máximo N (lo fija la medida), y se juntan igual. La música y el ducking van en un paso solo de audio sobre el
  segmento entero.
- **Medida antes y después.** Se mide el pico de memoria (`/usr/bin/time -v`, «Maximum resident set size») de:
  - un export 1080p completo de la copia de prueba;
  - un tramo 4K de unos 30 s.

  Las cifras quedan en el informe. Objetivo: que el pico no dependa del número de segmentos ni de la duración.
- **Tope en la app.** Las tareas de exportar de la app se lanzan con
  `systemd-run --user --scope -p MemoryMax=<60 % de la RAM> -p MemorySwapMax=0`.
  - Si se supera, el proceso muere y la app dice: «La exportación se ha quedado sin memoria; prueba con 1080p o
    cierra otras aplicaciones».
  - Así no se cuelga el equipo.
  - Si no hay `systemd-run`, se lanza como hoy.
- La previa (540p) usa la misma unión: también gana.

### Decisiones de detalle *(de Claude, tras la revisión del diseño)*

- **Nombres de archivo:**
  - El máster, sea del perfil que sea, es «<Título> vN.mp4», como la final de hoy.
  - La copia es «<Título> vN (1080p).mp4».
  - Las demás siguen como hoy: previa, móvil y `.mlt`.
  - Los capítulos van en «<Título> vN – capítulos.txt» y las miniaturas en «<Título> vN – miniatura 1.jpg» a «… 4.jpg».
  - Una exportación parcial lleva el sufijo en todas sus salidas («<Título> vN – Día 1.mp4», «<Título> vN – Día 1 (1080p).mp4»…).
  - `rutas_salida` y la comprobación de que no existan se amplían a las salidas pedidas.
- **Una exportación parcial no renderiza todo el montaje.**
  - Solo se renderizan los segmentos que toca el tramo, con la misma caché por segmento y alto. Se unen esos segmentos, y el tramo se recorta **recodificando**, que es exacto al fotograma (sin copiar el flujo).
  - En `Montajes/` solo se guarda el tramo, no un máster entero.
  - Las marcas son solo de la interfaz (`localStorage`). Están en segundos de la Línea, que es el tiempo del montaje unido, con las transiciones incluidas. La app pasa `--desde` y `--hasta` en esa misma unidad.
  - «Un segmento» equivale a renderizar ese segmento solo, sin unir.
- **La CLI y sus valores por defecto:**
  - Sin opciones nuevas: lo de hoy (1080p más previa, móvil y `.mlt`).
  - Con `--perfil 4k` y sin `--extras`: copia 1080p, capítulos y miniaturas.
  - Si se pasa `--extras`, sustituye a los valores por defecto.
  - `copia1080` se ignora con el perfil 1080. `capitulos` solo se aplica a «todo»; en un export parcial se ignora y se avisa.
  - Las casillas de la app envían siempre `--extras` de forma explícita.
- **Pico de −1 dBTP:**
  - Se mide en el máster, como hoy.
  - La copia 1080p copia el audio del máster (`-c:a copy`), así que no hace falta volver a medirlo.
  - El tramo recortado sí se vuelve a medir, porque lleva fundidos nuevos.
- **Cancelar y estimación:**
  - Cancelar ya existe en las tareas de la app (`tareas.rs`); se reutiliza.
  - La duración del último render se guarda por perfil en `.cache/tiempos.json` (segundos de render por segundo de vídeo). Si no hay ninguna medida, se muestra la frase genérica.

## Riesgos

- **Tiempo y disco del 4K en un equipo modesto.** Se mitiga con la estimación, la comprobación de espacio libre, `nice`/`ionice` (como hoy) y la posibilidad de cancelar.
- **Reproducción del 4K en el portátil.** Por eso la copia 1080p viene marcada por defecto.
- **Compatibilidad con la tele.** H.264 High 5.1 a 25 fps con techo de 40 Mbps cubre la mayoría de teles 4K. No se puede comprobar en su tele desde aquí: lo confirma Arturo con el primer export.
- **El tramo entre marcas viene de la fase B.** Este trabajo empieza después de fusionar la 0.3.0.

## Lo que se deja al implementador

- Los valores finos del codificador dentro de los límites de arriba, comprobados con `ffprobe`.
- Cómo se elige exactamente el fotograma «central».
- La forma interna de pasar las opciones a `final()`.
