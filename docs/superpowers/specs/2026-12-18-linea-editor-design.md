# La pestaña Línea como un editor de vídeo: diseño (fase A, distribución)

Fecha: 2026-12-18. Estado: para la aprobación de Arturo.

## Intención

Arturo ve la pestaña Línea mal distribuida:

- el inspector está apretado: las etiquetas se parten y los valores caen debajo de sus controles;
- se ven controles que no aplican, como el volumen y los fundidos en un clip sin sonido;
- el monitor deja zonas negras y arriba hay una banda vacía;
- la nota de atajos y la lectura del tiempo se cortan;
- la barra de la línea es una fila de botones sueltos.

Pide inspirarse en las herramientas de los editores de ArtCraft (FilmCraft).

Se toman la organización y las herramientas, no su aspecto: se mantienen la paleta Alpina, los tokens de `estudio.css` y
la regla de no usar bordes de acento. Coincide con el hallazgo PT-30 de la auditoría («la Línea a altura de ventana con una
sola barra de transporte»).

Se acordó el enfoque B en dos fases:

- **A (este documento):** la distribución.
- **B (diseño aparte, después):** las herramientas de editor.
  - columna de herramientas (Selección, Recorte y Cuchilla, que necesita la orden `dividir`);
  - cabeceras de pista con silenciar y ocultar;
  - marcas de entrada y salida con bucle;
  - medidor de nivel calculado con las ganancias conocidas;
  - cajón con el material del segmento.

## Objetivos

- **Sin desplazamiento de página.** La pestaña ocupa la altura de la ventana. Arriba van el inspector, el monitor y
  Claude, que solo existe en la app; abajo, la línea de tiempo a todo el ancho. Se conservan los divisores y los tamaños
  guardados (`estudio.paneles`).
- **Monitor.** Ocupa toda su celda con el vídeo en 16:9 centrado (`object-fit: contain`), sin márgenes fijos calculados
  con `100vh - 420px`.
- **Una sola barra de transporte de 36 px bajo el monitor:**
  - a la izquierda, el tiempo «0:23,3 / 6:31,5» en la tipografía de datos;
  - en el centro, ←, Reproducir y →;
  - a la derecha, el segmento y el clip actuales, recortados con «…» y el texto completo en `title`.
- **La nota fija de atajos desaparece.** Cada botón lleva su atajo en el `title`, y en la barra hay un botón «?» que muestra
  la lista.
- **El inspector, en dos columnas:** etiqueta de unos 7,5 em a la izquierda y valor a la derecha, en una sola línea. Las filas
  miden unos 28 px y los valores de los deslizadores («0 dB», «Automático») van a la derecha del deslizador, en la misma
  fila.
- **Secciones plegables con `<details>`, que recuerdan su estado en `localStorage`:**
  - **Clip:** miniatura de 96 px de ancho y, al lado, el archivo (en una línea con «…») y la descripción (dos líneas como
    mucho). Debajo: entrada, salida, duración y duración en el montaje.
  - **Sonido:** la casilla «Con sonido». Si el clip no suena, la sección muestra solo esa casilla y la nota «Este clip no
    lleva sonido», y se ocultan el volumen, la música bajo el clip y los fundidos (hoy solo se desactivan).
  - **Montaje:** estado, ancla, posición con «Volver a su hora», comentario y «Ver en Escenas».
  - Para fotos: Foto (giro, cierre, quitar) y Segmento (compases por foto).
  - Sin selección: una sola línea de ayuda.
- **Segmentos.** La lista pasa a ser una sección plegable más del lateral, al final, con filas de una línea: título con «…»
  a la izquierda y duración a la derecha. Hacer clic lleva el cabezal al segmento, como ahora.
- **La banda vacía de arriba desaparece.** La `.barra` con `#lin-estado` y «Recargar» solo se ve cuando hay un mensaje o un
  error. «Recargar» pasa a la barra de la línea.
- **La barra de la línea, en grupos de una sola fila separados por un hilo de 1 px:**
  - zoom: −, el texto de px/s o «Todo», + y Ajustar;
  - edición: Deshacer y Recargar;
  - vista: Seguir el cabezal y Calidad.

  Si no cabe, los grupos pasan a otra línea, pero nunca se corta un botón.
- **Tamaños.** Todo funciona sin recortes a 1280×720 y a 1440×900 con zoom de interfaz 1,2. El inspector mide como mínimo
  260 px.

## No objetivos (fase A)

- Herramientas nuevas: son la fase B.
- Cambiar el motor, la API o el comportamiento del reproductor.
- Tocar las demás pestañas.

## Anti-objetivos

- Perder fluidez:
  - nada de trabajo nuevo por fotograma ni por `pointermove`;
  - el inspector solo se repinta al cambiar la selección.
- Romper los tests existentes de los paneles redimensionables, del inspector y de Claude sin sustituirlos.

## Enfoques

- **A1, retocar el CSS actual (elegido).** Rejilla de pantalla completa para `#p-linea`, CSS del inspector a dos columnas
  y `<details>` en `inspector.js`. El HTML cambia poco: barra de transporte, segmentos dentro del lateral y grupos en la
  barra.
- **A2, reescribir la pestaña con un sistema de paneles acoplables.** Se descarta: es más que lo pedido y choca con los
  divisores que ya funcionan.

## Lo que queda a quien lo construya

- Los iconos o textos exactos de los botones (sin bordes de acento).
- El aspecto del diálogo de atajos «?» (`<div role="dialog">`, porque `<dialog>` no está comprobado en WebKitGTK).
- Comprobar en la app real con `cargo tauri dev` sobre una copia, con capturas a 1280×720 y 1440×900.
