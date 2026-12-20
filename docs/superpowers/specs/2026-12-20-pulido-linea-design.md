# Pulido de la Línea: bordes de clip, texto centrado, rehacer, confirmaciones y onda: diseño

Fecha: 2026-12-20. Estado: aprobado por Arturo en la conversación («Aprobado»).

## Intención

Arturo, usando la 0.5.1:

- «No quedan claros los límites entre los cortes para arrastrarlos o moverlos.»
- «Los textos nunca están centrados en sus recuadros», en toda la app.
- Quiere deshacer **y rehacer**, con iconos en vez de palabras.
- Cancelar una exportación o quitar algo de la cola debe pedir confirmación.
- La onda de la música «se ve muy cutre y poco precisa»: al hacer zoom salen bloques anchos.

## Objetivos

### 1. Bordes de clip (como Premiere, Resolve, Final Cut)
- Hueco de 2 px entre clips consecutivos (el clip se dibuja 1 px más estrecho por cada lado; no cambia su
  posición temporal).
- Franja superior sólida en cada clip (≈14 px, color de la pista algo más oscuro) con el nombre; las miniaturas
  van debajo. El borde se ve aunque las miniaturas sean parecidas.
- Al pasar el ratón: el clip se aclara y aparecen en sus bordes asas «[ » « ]» visibles (no solo al hover del asa),
  con el cursor de redimensionar. Zona de agarre del borde de 10 px (dentro del clip), y si el clip mide menos de
  30 px, asas de 4 px para que quede sitio para moverlo.
- Al arrastrar para mover, una línea vertical marca dónde caerá.
- Sin bordes ni contornos del color de acento; tokens de `estudio.css`; claro y oscuro.

### 2. Texto centrado en toda la app
- Causa: Nimbus Sans deja más hueco bajo las letras que encima (ascenso 72 %, descenso 28 %, altura de mayúscula
  73 %): todo texto queda ~2 px alto en botones, pestañas, insignias, selectores y etiquetas.
- Arreglo global: `text-box: trim-both cap alphabetic` en los elementos de una línea con caja (botones, pestañas,
  `select`, insignias, etiquetas de clip, filas de listas, barra de compilar…), con el relleno vertical ajustado para
  que la altura de los controles no cambie. Comprobado: WebKitGTK 2.52 lo soporta (`CSS.supports` verdadero);
  `ascent-override` no (descartado). Chromium también lo soporta (estudio web).
- No se toca el texto de párrafos de varias líneas.

### 3. Deshacer y rehacer
- Motor: `edicion.deshacer` guarda antes de restaurar el estado actual de los ficheros del lote como «rehacer»
  (en `.cache/deshacer/<lote>/rehacer/`); `edicion.rehacer(d, forzar=False)` restaura lo último deshecho si los
  ficheros no han cambiado desde el deshacer (si cambiaron, error como el de deshacer; `forzar` lo pisa). Cualquier
  edición nueva (lote nuevo) vacía la pila de rehacer. Varios deshacer seguidos se pueden rehacer en orden inverso.
- CLI `montador rehacer [--forzar] [--json]`; op `rehacer` en la API; `MONTADOR_SIN_FORZAR` también la limita.
- Claude de la app: `Bash(montador rehacer:*)` en `claude.rs` y una línea en `linea.md`; se comprueba con el
  test ignorado `claude_de_verdad`.
- Página: «Deshacer» pasa a dos botones de icono (SVG propios, sin dependencias) ↶ y ↷, con `title` y
  `aria-label` («Deshacer (Ctrl+Z)», «Rehacer (Ctrl+Mayús+Z)») y en el registro de órdenes (`ordenes.js`). Atajos
  Ctrl+Z, Ctrl+Mayús+Z y Ctrl+Y. Rehacer desactivado cuando no hay nada que rehacer (la API dice si hay).

### 4. Confirmaciones
- «Cancelar» la compilación: confirmación en la página («¿Cancelar la exportación? Lleva 12 min y se perderá lo
  hecho.» / «¿Cancelar la previa?…», con «Sí, cancelar» y «No»).
- La × de una fila de la cola: se convierte en la propia fila en «¿Quitar? Sí · No»; vuelve sola a la × a los 4 s.
- En la página, no diálogos nativos (`confirm` no es fiable en WebKitGTK de Tauri).

### 5. Onda de la música (como Audacity, Premiere, wavesurfer)
- Motor: por canción, un fichero de picos `audio/<nombre>.picos` junto a su copia mp3: 200 pares (mín, máx) por
  segundo, mono, int8, con una cabecera mínima (formato, frecuencia de pares, número). Se genera con ffmpeg
  (decodificar a PCM mono) y numpy al analizar la música y, si falta, bajo demanda (op `picos`). ~100 KB por canción
  de 4 min.
- La Línea pide los picos del tramo (o la canción) una vez y los guarda en memoria.
- Dibujo: solo la parte visible del canvas; por cada píxel, el mínimo y máximo de los pares que caen en él
  (envolvente rellena, sin bloques); si un píxel abarca menos de un par (mucho zoom), una línea continua interpolada.
  Escala lineal de amplitud con un realce suave (raíz) como hoy. La envolvente de volumen (fundidos y voces) sigue
  encima y multiplica la onda como hoy. Compases como hoy.
- Si aún no hay picos, se dibuja la energía de hoy (sin romper nada).
- Rendimiento: el redibujo se limita a cambios de zoom/desplazamiento (`requestAnimationFrame`), nada por fotograma.

## No objetivos
- Ondas de los clips de vídeo (sonido propio); onda estéreo por canal.
- Cambiar el comportamiento de arrastre o recorte (solo su aspecto y zona de agarre).

## Anti-objetivos
- Perder fluidez en PCs modestos.
- Bordes de color de acento.

## Enfoques
- Texto: `text-box` (elegido) frente a fuentes con métricas parcheadas (exige fontTools, y `local()` cargaría la del
  sistema) o rellenos asimétricos caso a caso (frágil).
- Onda: picos precalculados en el motor (elegido) frente a decodificar el mp3 en la página con Web Audio (más memoria
  y CPU en cada carga; WebKitGTK decodifica despacio) o más puntos de energía (sigue siendo RMS por bloques).
- Rehacer: pila en el motor junto a los lotes (elegido) para que valga también para lo que hace Claude.

## Lo que queda al constructor
- Tamaños exactos (franja, asas), los SVG de los iconos y el formato binario exacto de `.picos`, siguiendo lo de arriba.
