# La pestaña Línea como editor, fase B (herramientas): diseño

Fecha: 2026-12-19. Estado: para la aprobación de Arturo. Sigue a la fase A
(`2026-12-18-linea-editor-design.md`), ya fusionada en 0.2.1.

## Intención

Arturo quiere manejar el montaje con las herramientas habituales de un editor de vídeo, tomando como referencia la
organización de FilmCraft (ArtCraft) sin copiar su aspecto. Pide además expresamente que los botones de reproducción sean
los habituales.

Se mantienen:

- la paleta Alpina y los tokens de `estudio.css`;
- ningún borde de color de acento;
- la fluidez en equipos modestos: nada por fotograma salvo lo imprescindible, y ninguna decodificación nueva.

## Alcance

### B1. Transporte con los botones habituales

- **Botones de reproducción**, de izquierda a derecha, con iconos SVG en línea de 16 px en `currentColor`:
  - ⏮ «Inicio del segmento»;
  - ⏪ «Corte anterior»;
  - ▶/⏸ «Reproducir/Pausa», el único con relleno de acento (como hoy) y un icono que cambia según el estado;
  - ⏩ «Corte siguiente»;
  - ⏭ «Fin del segmento»;
  - 🔁 «Repetir entre marcas», un conmutador que solo está activo si hay marcas.
- Cada botón tiene su `title` con el atajo y su `aria-label`.
- **Atajos:**
  - Espacio y ← → (5 s) siguen como hoy.
  - ↑ y ↓ van al corte anterior y al siguiente.
  - Inicio y Fin van al principio y al final del segmento.
- **Lectura de tiempo:** se mantiene «0:23,3 / 6:31,5». A la derecha queda el segmento y el clip, como en la fase A.

### B2. Columna de herramientas junto a la línea

- Columna estrecha de 32 px a la izquierda de las cabeceras de pista, con tres herramientas. Solo hay una activa a la vez,
  y la activa tiene relleno `--boton`, sin borde de acento:
  - **Selección (V):** el comportamiento actual. Seleccionar, mover arrastrando y recortar por los bordes.
  - **Recorte (T):** igual que Selección, pero todo el clip responde como borde. La mitad izquierda recorta la entrada y
    la derecha la salida. Sirve para recortar clips estrechos sin apuntar al borde.
  - **Cuchilla (C):** un clic en un clip lo divide en ese punto. Mientras se mueve el ratón, una línea vertical indica dónde
    cortará, ajustada al compás más cercano (con Mayús, sin ajuste).
- **Motor nuevo, `edicion.dividir(d, ref, en_s)`:** a partir de un trozo crea dos, cada uno con su parte del rango
  original. Usa un lote y se puede deshacer. Si alguna de las dos mitades no llega a un compás, lo rechaza e indica el
  mínimo.
  - Acción `dividir` de `editar` y orden `montador trozo dividir REF --en S`. La orden entra en el alcance del Claude de la
    app por el prefijo `trozo` que ya está permitido: se documenta en `linea.md` y se prueba con el `claude` real sobre una
    copia.
  - Las dos mitades se cuadran por separado: el corte no garantiza continuidad exacta de imagen. La interfaz lo dice en el
    `title` de la herramienta. *(Hallazgo de la auditoría PT-45.)*

### B3. Cabeceras de pista

- Cada pista (V1 Vídeo, A1 Voces, A2 Música) tiene en su cabecera botones pequeños:
  - V1: 👁 ocultar el vídeo;
  - A1 y A2: 🔇 silenciar.
- **Solo afectan a la vista previa, nunca al render.** La cabecera lo dice en el `title` y, cuando alguno está activo, la
  barra de transporte muestra «Vista previa: música silenciada».
- Se guardan en `localStorage` y no tocan el proyecto.

### B4. Marcas de entrada y salida y bucle

- **Marcas sobre la regla:** «Marcar entrada» (I) y «Marcar salida» (O) las ponen en el cabezal. Se arrastran con el
  ratón, se ajustan al compás (Mayús para soltarlas) y se quitan con «Quitar marcas» (Alt+X).
- **Franja:** entre las dos marcas, una franja de 10 px con relleno `--hilo` en la regla.
- **Bucle:** con 🔁 activo, la reproducción vuelve a la marca de entrada al llegar a la de salida. Hay un mecanismo de
  bucle único (`L.bucle`), como propone la auditoría (PT-26).
- **Claude:** el contexto que recibe incluye el rango marcado, si lo hay.
- *(Decisión de Claude: la spec 12-08 excluía las teclas I/O; esta fase las levanta porque Arturo pide las herramientas
  habituales. Ver «Riesgos».)*

### B5. Medidor de mezcla

- **Columna de 18 px a la derecha de las pistas** con dos barras verticales, Música y Voz, que muestran el nivel que el
  montaje le da a cada una en el cabezal:
  - ganancia de la música, el ducking de la toma y los fundidos del tramo;
  - volumen de la toma y sus fundidos.
- Se calcula con las mismas funciones que ya usa la vista previa (`volumenToma`, `duckToma`, `gananciaDb`), sin Web Audio
  ni análisis de la señal.
- Es una indicación de mezcla, no un vúmetro: su `title` dice «Nivel de mezcla (no mide el sonido)».

## Fuera de esta fase (fase C)

- El cajón con el material del segmento (insertar y sustituir arrastrando, alternativas en bucle, PT-45) y el resto de
  órdenes de motor que necesita (`trozo nuevo`, `sustituir`). Es lo más grande y merece su propio diseño.
- Los efectos visuales y sonoros (zooms, fundidos de imagen, giros), pendientes de la decisión D-f.

## Riesgos y decisiones

- **Atajos.** I, O, V, T, C, ↑ ↓, Inicio y Fin se añaden sin el registro único de órdenes que propone la auditoría
  (PT-25). Para no repetir el problema, esta fase crea un registro mínimo (`ordenes.js`: id, teclas, texto, hacer) que usan
  el teclado y los `title`, y el diálogo «?» de la fase A se genera desde él.
- **`dividir` cambia lo que puede hacer el Claude de la app.** La prueba real sobre una copia es obligatoria (CLAUDE.md).
- **Iconos.** Son SVG propios y sencillos, no una fuente de iconos externa: sin dependencias.
- **Comprobación en la app real (WebKitGTK).** Los iconos, la columna de herramientas, la línea de corte y el medidor se
  ven en `cargo tauri dev` sobre una copia, a 1280×720.
