# Compilar desde la app y control directo en la línea de tiempo: diseño

Fecha: 2026-12-08. Estado: borrador para la aprobación de Arturo.

## Intención

Hasta ahora, el montaje se ajusta en las pestañas del estudio o pidiéndoselo a Claude. Para compilar hay que
lanzar `montador montar --baja` o `montador final --confirmado` desde una terminal o a través de Claude.

Arturo quiere manejar el montaje desde la app como en un editor popular (Premiere, DaVinci, CapCut, Shotcut). Eso
significa compilar con un botón y tocar los clips directamente en la línea de tiempo.

El programa tiene que seguir **fluido en ordenadores poco potentes**.

De la lista de ideas, eligió estas:

- **Compilar** desde la app: previa y final.
- **1. Recortar arrastrando los bordes** de un clip, con imán al compás de la música.
- **2. Arrastrar clips para reordenarlos.**
- **4. Inspector:** los datos del clip seleccionado, editables.
- **9. Calidad de previsualización:** unos proxies más ligeros para equipos lentos.

## Objetivos y no objetivos

**Objetivos**

- Compilar la previa y la final sin salir de la app, con progreso, cancelación y la carpeta a mano al acabar.
- Recortar, reordenar y editar un clip con el ratón y con el inspector.
- Todo cambio se puede deshacer, igual que los encargos de Claude.
- Que un ordenador modesto reproduzca y edite sin tirones.

**No objetivos** (esta vez)

- Los atajos de editor (J/K/L, I/O, S, M), salvo Ctrl+Z.
- El color, el volumen por clip, los títulos y las transiciones.
- Mover clips de un segmento a otro. Cada segmento es un día con su canción.
- Recortar fotos. Las fotos se ordenan y se eligen en su pestaña.

**Anti-objetivos**

- Nada que haga ir más lento el programa en un equipo modesto. Por ejemplo: decodificar vídeo para miniaturas,
  repintar la línea entera en cada movimiento del ratón o llamar al motor mientras se arrastra.
- Que el arrastre o el inspector se salten las reglas del montaje. Las ediciones pasan por la misma capa que usa
  Claude (`montador/edicion.py`), que valida, guarda en lotes y permite deshacer.
- Una final sin confirmación explícita.

## Enfoques considerados

1. **Ediciones directas sobre `estudio/<seg>.json` desde la página**, como hacen hoy las pestañas. Es lo más
   simple, pero no deja lotes para deshacer y duplica la validación. Se descarta.
2. **Todo a través de `edicion.py`**, con una operación nueva de la API (`editar`) que expone `ajustar`, `mover`,
   `fijar_voz`, `fijar_estado`, `fijar_ancla` y `fijar_comentario`. Es la misma capa que usa Claude: deshacer
   gratis, una sola validación y refs coherentes. **Es el elegido.**
3. **Mandarle a Claude cada gesto del ratón.** Sería lento, gastaría la suscripción y no tiene sentido para un
   gesto directo. Se descarta.

Para compilar:

- **(a) Lanzar `bin/montador montar|final` como proceso aparte**, con salida de progreso. **Es el elegido.**
- **(b) Compilar dentro del motor `rpc`.** Lo bloquearía durante minutos y la app dejaría de responder. Se
  descarta.

## Diseño

### Compilar

- Un botón **«Compilar»** en la cabecera de la app, solo en `EN_APP`, que abre un menú con dos opciones:
  - **Previa (540p).** Hace `montar --baja` y deja «<Título> vN (baja).mp4» en `previas/`.
  - **Final…** Abre un diálogo con este texto: «Vas a renderizar la versión final (1080p, móvil y Shotcut) en
    Montajes/<Título>/. Tarda bastante. ¿Seguro?». Si hay cambios guardados después de la última previa, añade:
    «No has visto una previa con los últimos cambios.» Aceptar equivale al «sí, renderiza» y lanza
    `final --confirmado`.
- **Progreso.** `montar` y `final` aceptan `--progreso` y entonces escriben líneas JSON en stdout:
  - el paso en curso: `{"paso":"segmento","i":2,"n":4,"id":"dia2"}` y luego `unir`, `movil`, `mlt`…;
  - el avance dentro del paso, en segundos, a partir de `-progress pipe:` de ffmpeg (`{"hecho_s":…,"total_s":…}`);
  - al final, el resultado como JSON.

  La app muestra una barra en la cabecera («Compilando: segmento 2 de 4 · 38 %») y un botón «Cancelar».
- **Al terminar**, una notificación con «Abrir carpeta» y «Reproducir». Si falla, el mensaje del montador. Por
  ejemplo, el pico de más de −1 dBTP de la final.
- **Cancelar** mata el grupo de procesos (TERM y, si hace falta, KILL). El montador ya escribe en temporales y
  los mueve al final sin pisar nada, así que cancelar no deja ficheros a medias en `Montajes/`. Hay que
  comprobarlo con un test.
- **Fluidez.** El proceso se lanza con `nice -n 10` e `ionice -c 3` (prioridad baja), para que la app y la
  reproducción no se resientan mientras compila.
- **Una compilación a la vez.** Mientras dura se puede seguir editando: la compilación usa lo guardado al
  empezar.
- **Cerrar la app con una compilación en curso:** «Hay una compilación en curso: ¿cancelarla y salir?».

### 1. Recortar arrastrando los bordes, con imán al compás

- Al pasar el ratón por el borde izquierdo o derecho de un clip de V1, el cursor cambia a `↔`.
- Al arrastrar, solo se repinta un **fantasma** del clip con la duración nueva: una capa ligera encima del lienzo.
  No se llama al motor ni se repinta la línea entera.
- **Imán.** Las duraciones del montaje cuadran a compases enteros de la canción, así que el borde salta a la
  duración de 1, 2, 3… compases del tramo. Se usan los pulsos que ya tiene el JS (`tCompasDe`, `MARGEN_2C`).
  Una etiqueta junto al cursor dice «3 compases · 4,6 s».
  - Con **Mayús** pulsado no hay imán. El motor cuadrará la duración de todos modos, y la etiqueta lo avisa.
- **Límites.**
  - No se puede pasar del principio ni del final del fichero original.
  - El mínimo es un compás.
- **Al soltar**, una sola llamada:
  - el borde derecho hace `ajustar(ref, duracion=…, anclar="inicio")`;
  - el borde izquierdo hace `ajustar(ref, duracion=…, anclar="fin")`.

  Después se recarga la línea y se mantiene la selección del clip recortado por su ref nueva.
- **Si el motor rechaza la duración** («no caben los compases en su sitio del tramo»), el clip vuelve a su sitio
  y aparece el mensaje en la barra de estado. No queda un lote a medias.

### 2. Arrastrar clips para reordenarlos

- Arrastrar el cuerpo de un clip más de 6 px lo convierte en un traslado. Por debajo de eso es un clic de
  selección, y se mantiene el scrub de la regla.
- Mientras se arrastra:
  - una línea vertical marca el hueco de destino, siempre entre dos clips del **mismo segmento**;
  - fuera del segmento el cursor muestra que no se puede.
- Con varios clips seleccionados del mismo segmento, se mueven todos juntos, en su orden.
- **Al soltar**, se llama a `mover(refs, tras=<ref del clip anterior>)`, o con `inicio=True` si va el primero.
  Luego se recarga la línea.

### 4. Inspector

- La columna derecha de la pestaña Línea pasa a tener **dos pestañas: «Inspector» y «Claude»**. Así no se pierde
  ancho en pantallas pequeñas.
  - En el estudio web, sin Claude, la columna solo tiene el inspector.
  - El divisor y los mínimos de la Tarea 5 no cambian.
- **Con un clip seleccionado**, el inspector muestra:
  - el archivo y la descripción del catálogo;
  - una miniatura sacada de la hoja de contacto, que ya existe y no hay que decodificar;
  - entrada, salida y duración en el original, editables (Intro aplica, Esc deshace lo tecleado);
  - la duración real en el montaje, tras cuadrar al compás;
  - «Sonido» (voz) sí o no;
  - el estado (elegido o descartado);
  - el ancla (ninguna, apertura, estribillo, final);
  - la posición: «en su hora» o «tras X», con un botón «Volver a su hora»;
  - el comentario.

  Cada cambio se aplica con una llamada a `editar` y se puede deshacer.
- **Con varios seleccionados:** cuántos son y lo que se puede aplicar a todos (sonido, estado, «volver a su
  hora»).
- **Con una foto o sin selección:** un texto breve de ayuda.

### Deshacer, común a todo

- Las ediciones del ratón, del inspector y de Claude van en lotes de `edicion.py`.
- El botón **«Deshacer»** pasa a la barra de la línea de tiempo y deshace el último lote, venga de donde venga.
  También funciona con **Ctrl+Z** en la pestaña Línea, salvo cuando se está escribiendo en un campo. *(Decisión de
  Claude: Ctrl+Z no estaba en la lista elegida, pero sin él el arrastre se hace incómodo.)*
- **Las ediciones propias no levantan el aviso de «cambiado fuera».** Se reutiliza la guarda `Propia` de la app.
  En el estudio web el servidor **no** distingue sus escrituras (no hay equivalente a `Propia`): el sondeo de
  `GET /api/estado` compara la `rev` que leyó la pestaña con la actual, y un guardado propio adopta la `rev` nueva de
  su respuesta, así que solo avisa lo que cambió por fuera. Cada lectura trae `rev` (sha256 corto de los ficheros que
  la respaldan) y cada guardado manda `rev_base`: si ya no coincide, 409 `cambiado_fuera` sin escribir, y la pestaña
  ofrece «Recargar (perder mis cambios)» o «Guardar de todos modos» (`forzar`). Entre procesos, `estudio/.cerrojo`
  (`flock`, reentrante en el mismo hilo) serializa leer-modificar-escribir del estudio, del CLI y de la app.

### 9. Calidad de previsualización

- En el menú Ver: **«Calidad de previsualización: Normal | Ligera»**. La opción se guarda en los ajustes de la
  app, y en el estudio web en `localStorage`.
  - **Normal:** los proxies de hoy, 768×432.
  - **Ligera:** proxies de 426×240, `crf 30`, sin B-frames y con keyframe cada 12 fotogramas. Ocupan en
    disco ~60 % de los normales (medido en Picos: 79,5 MB frente a 132,9 MB). Se espera que decodifiquen
    con menos CPU y se salten más rápido (scrub y cambios de toma), pero no está medido. En el estudio web «Ligera»
    usa los que existan y no los genera (la interfaz avisa cuando faltan).
- **Los proxies ligeros se generan bajo demanda**, la primera vez que se elige «Ligera»:
  - se usa una orden nueva, `montador proxies --ligeros`, en segundo plano y con `nice`;
  - hay progreso en la barra de estado;
  - se guardan en `.cache/proxies-240/`;
  - mientras faltan, se usa el proxy normal de cada toma.
- `api_linea` da, por toma, `proxy` y `proxy_ligero` (si existe), y el reproductor elige según el ajuste.

### Fluidez (vale para todo lo anterior)

- Durante un arrastre solo se repinta la capa del fantasma, una vez por fotograma, con `requestAnimationFrame` y
  coalescido. No hay llamadas al motor hasta soltar.
- Tras una edición, la línea se recarga con una sola petición. Se reutiliza el lienzo, sin reconstruir el DOM.
- El inspector solo se repinta cuando cambia la selección o llega una recarga.
- La compilación va con prioridad baja.
- El presupuesto de rendimiento queda escrito en el plan, y la revisión lo comprueba: nada de trabajo por cada
  `pointermove` salvo el fantasma, y cero decodificaciones nuevas.

## Lo que queda para quien lo construya

- El aspecto exacto del fantasma, de la línea de inserción y de la barra de progreso, con los tokens de
  `estudio.css`. Sin bordes de acento.
- Cómo se reparte el JS. `estudio.js` es grande: lo nuevo puede ir en ficheros aparte
  (`estudio_web/edicion_linea.js` e `inspector.js`), cargados por `index.html`.
- Los nombres exactos de los eventos de Tauri para el progreso (por ejemplo `compilar-progreso` y `compilar-fin`).

## Riesgos

- **El cuadre al compás puede rechazar la duración elegida** en ciertos sitios (se vio en Día 1 con 2 s). El imán
  ayuda, pero el motor manda. El rechazo tiene que ser claro y no dejar nada a medias.
- **Los proxies ligeros ocupan disco.** Se calculó un 25 % de los normales; medido en Picos
  de Europa son 79,5 MB frente a 132,9 MB: un **60 %**, no un 25 %.
- **La compilación final puede tardar mucho en un equipo lento.** Con prioridad baja tarda más, pero la app sigue
  usable, y eso es lo que pide Arturo.

## Decisiones técnicas *(de Claude, tras la revisión de quien lo construiría)*

- **Rechazo de una duración.** `edicion._editar` ya compone el segmento (`vista`) antes de escribir, y un trozo
  cuyos compases no caben da `ErrorEdicion` sin guardar nada. Así se vio en la prueba real con «2 s». El arrastre
  se apoya en eso y no hace falta una comprobación aparte. La duración que se manda al soltar es la que el JS
  calcula para n compases en ese sitio del tramo (`tCompasDe` + `MARGEN_2C`, como hoy). El motor la vuelve a
  cuadrar.
- **La operación `editar`.** Es una sola operación de la API, `editar`, con
  `{accion: "ajustar"|"mover"|"voz"|"estado"|"ancla"|"comentario", refs, …}`.
  - Devuelve lo mismo que `edicion`: `{lote, cambios:[{ref_antes, ref, campos}], avisos}`. Con eso la página
    sigue la selección por la ref nueva.
  - Un error de edición da 400 con `{errores}`.
  - `deshacer` también pasa a ser una operación de la API (`{lote?, forzar?}`).
  - Las dos se añaden a `OPS_QUE_ESCRIBEN` de `puente.rs`, para que la guarda propia cubra sus escrituras.
- **Mover varios.** El ancla es el clip que queda justo antes del hueco, sin contar los que se mueven. Si no hay
  ninguno, se usa `inicio=True`. La interfaz solo permite huecos del mismo segmento. «Volver a su hora» usa
  `en_su_hora=True` por clip.
- **Proceso de compilación.**
  - Hay un módulo nuevo en la app, `compilar.rs`, con su propio estado (en curso, pid del grupo, cancelar). No
    pasa por el `rpc`.
  - `--progreso` hace que el montador escriba líneas JSON en stdout. El avance de ffmpeg sale de
    `-progress pipe:2` o de un fichero temporal, a elegir por quien lo construya. La última línea es
    `{"resultado": …}` o `{"error": …}`.
  - El estudio web no compila.
  - Los «cambios después de la última previa» se miden por fechas: el `mtime` más reciente de
    `estudio/*.json` y `proyecto.json` frente al de la previa más reciente en `previas/`.
- **Cancelar.**
  - Durante una previa no queda nada en `previas/`, porque se escribe en un temporal y se mueve al final.
  - En la final, el 1080p y luego cada salida se mueven al terminar cada una. Si se cancela entre medias, puede
    quedar una versión incompleta (el 1080p sin la de móvil, por ejemplo). Entonces la app muestra lo que dice
    `aviso_final_incompleto` y no borra nada. Un test lo comprueba.
- **Proxies ligeros.**
  - Uno por cada entrada del catálogo que tiene proxy, con el mismo nombre de fichero, en
    `.cache/proxies-240/`.
  - `proxy_ligero` existe en una toma si su fichero existe y es más reciente que el original. Si no, se usa el
    proxy normal de esa toma.
  - Hay que comprobar con la app real (WebKitGTK y GStreamer) que se reproducen y se saltan bien antes de cerrar la
    tarea.
- **Dónde se guarda la calidad.** En `Ajustes.calidad_previa` (`"normal"` o `"ligera"`, en `ajustes.rs`), con el
  menú Ver en `main.rs` y un evento a la página. En el estudio web, en `localStorage`.
- **Qué se arrastra y se recorta.** Las tomas de vídeo de V1 de cualquier segmento; las fotos no. Una compilación
  en curso usa lo guardado al empezar, así que editar mientras compila no le afecta.

## Añadidos de Arturo (08-12, segunda ronda)

### Las fotos en la línea de tiempo, editables
- El segmento de fotos ya está en los datos de la línea, al final, desde 4:36 en Picos. Pero con el zoom normal
  queda fuera de la vista, y en V1 no se distingue de los vídeos.
- **«Ajustar» es el zoom por defecto al abrir la pestaña:** todo el montaje cabe en el ancho.
- **Las fotos se ven como clips propios en V1:** con su miniatura (la vista `vistas/<id>.jpg`, que ya existe) y
  una banda de color distinta de la de los vídeos.
- **En la línea de tiempo y en el inspector se pueden editar:**
  - reordenarlas arrastrando, dentro del segmento de fotos;
  - quitarlas del montaje;
  - girarlas 90°;
  - marcar la foto del cierre;
  - cambiar los compases por foto (en el inspector, para todo el segmento).
- **Cada cambio pasa por `edicion.py`**, con lote y deshacer. Hacen falta ediciones nuevas:
  `fotos_ordenar(d, sid, archivos)`, `foto_estado(d, sid, archivo, elegida)`, `foto_girar(d, sid, archivo, grados)`,
  `foto_final(d, sid, archivo)` y `fotos_compases(d, sid, n)`.
- **Ref de una foto:** `<sid>/<archivo>`. Se pueden seleccionar y mandar a Claude igual que los clips.

### Todo se guarda solo
- **Ninguna pestaña tiene ya botón de guardar:** ni Escenas, ni Frases («Guardar límites»), ni Fotos, ni Música
  («Guardar tramo»). Cada cambio se guarda al aplicarlo:
  - los clics, al momento;
  - lo que se escribe y los deslizadores, 400 ms después del último cambio;
  - un recorte arrastrado, al soltar.
- **Todos los guardados crean un lote de deshacer**, incluidas las pestañas. Así el «Deshacer» común y Ctrl+Z
  deshacen cualquier cambio, venga de donde venga. Las operaciones `guardar`, `guardar_fotos`, `frase`, `tramo` y
  `ajustar` (de la canción) se envuelven en una instantánea de lote de `edicion.py`.
- **Un guardado rechazado no pierde nada.** Si el segmento no se puede montar, por ejemplo, el cambio se queda en
  pantalla marcado como «No guardado: <motivo>», y se reintenta en el siguiente cambio. No hay ningún diálogo.
- **Desaparece la pregunta de «¿guardar o descartar?»** antes de enviar a Claude, porque ya no hay cambios sin
  guardar. Lo que queda pendiente es solo un guardado rechazado, que se muestra.
- **Se mantiene el bloqueo de cambiar de pestaña durante un encargo de Claude.**

### Qué ve Claude: el contexto, a la vista
- **Encima de la caja de texto del chat**, una franja «Claude verá:»:
  - con fragmentos seleccionados, una ficha por cada uno: número, segmento, archivo y tramo. Por ejemplo:
    «1 · Día 1 · GX011193 0:12–0:15». Cada ficha tiene «×» para quitarla y la franja tiene «Quitar todos»;
  - sin selección: «Ningún fragmento: Claude verá todo el montaje».
- **En la línea de tiempo**, cada clip seleccionado lleva el mismo número que su ficha. Al pasar el ratón por una
  ficha, se resalta su clip, y al revés.
- **Cada mensaje enviado del historial** muestra debajo las fichas que llevaba («con 2 fragmentos: …»). Así queda
  claro qué contexto tuvo cada encargo.

### El panel de Claude, más compacto
- **Se quita la cabecera del panel** (el título «Claude» y la fila de botones):
  - «Deshacer» pasa a la barra de la línea de tiempo, como ya preveía el diseño;
  - «Nueva conversación» y «Terminal» van a un botón «⋯» pequeño junto a «Enviar».
- **El chat** (historial, fichas y caja de texto) **usa una letra más pequeña que el resto de la app:** el 87 %
  del tamaño base, sin bajar de 11 px. Así sigue respetando el zoom de la interfaz.
- **Se quita la línea de resumen de la pestaña Línea** (`#lin-info`: «Picos de Europa '26 · 391,6 s · Día 1: … ·
  con lo guardado en el estudio; los cambios sin guardar no salen»). Los segmentos y sus canciones ya se ven en la
  columna izquierda y en la línea de tiempo, y con el guardado automático la nota sobra. Los mensajes de carga y
  de error que usaban ese hueco pasan a la barra de estado.

## Añadido de Arturo (08-12, tercera ronda): el inspector en el lateral izquierdo, con volumen

- **Sustituye al contador de tiempo** (`#lin-contador`) en lo alto de la columna izquierda de la pestaña Línea.
  - El tiempo actual pasa a la fila de controles del visor, junto a «Reproducir», en tamaño normal.
  - La lista de segmentos sigue debajo del inspector.
  - **Esto corrige la sección «4. Inspector»:** ya no va en pestañas con Claude. La columna derecha queda solo
    para Claude, y en el estudio web no hay columna derecha.
- **Volumen del clip** (nuevo campo opcional del trozo, `volumen_db`):
  - Es un deslizador de −30 a 0 dB, a pasos de 1 dB, con «Silencio» al fondo. Por defecto vale 0, es decir, sin
    cambio.
  - Solo atenúa: el reproductor de la app no puede subir por encima del 100 % sin procesar audio, y la vista
    previa tiene que sonar como el render. *(Decisión de Claude.)*
  - Afecta al sonido propio del clip, cuando suena (voz activa o apertura).
- **Otras opciones del inspector** *(decisión de Claude)*:
  - **Música bajo el clip:** «Normal» (el ducking automático de −14 dB cuando habla), «Más baja» (−20 dB) o
    «Sin bajar» (0 dB). Es el nuevo campo opcional del trozo `duck_db`, con −14 por defecto.
  - **Fundido del sonido del clip:** al entrar y al salir, de 0 a 1 s cada uno (campos opcionales
    `fundido_entrada_s` y `fundido_salida_s`). Evita golpes al cortar una voz.
  - Lo que ya estaba previsto: archivo y descripción, miniatura, entrada, salida y duración, duración en el
    montaje, sonido sí/no, estado, ancla, posición (con «Volver a su hora») y comentario.
  - **«Ver en Escenas»:** abre la pestaña Escenas con ese trozo a la vista.
- **Todo se aplica y guarda al momento, con deshacer.**
  - Los deslizadores guardan 400 ms después del último movimiento.
  - La vista previa aplica el volumen al instante (`video.volume`) y lo mantiene mientras se reproduce. Los
    fundidos y el ducking se aproximan con rampas de volumen en el JS, sin Web Audio, para no cargar equipos
    modestos.
  - El render los aplica de verdad con ffmpeg.
- **Con varios clips seleccionados:** el volumen y la música bajo el clip se aplican a todos.
