# Fase C: el cajón con el material del segmento: diseño

Fecha: 2026-12-20. Estado: Arturo pidió seguir con «la siguiente fase» y que no se parase hasta tener todo hecho; no
contestó a la pregunta de qué echaba en falta, así que este diseño parte del que dejó la auditoría (PT-45,
`docs/auditoria-2026-12-09/INFORME-TECNICO.md`) y marca como **Decisión** cada cosa decidida sin él.

## Intención

En la Línea solo se ve lo elegido. Para meter una toma que no entró, cambiar una por otra o probar alternativas hay
que ir a Escenas, que no muestra el montaje. El cajón pone en la Línea todo el material del segmento y deja insertar,
sustituir y probar sin salir de ella. Es lo que más cambia la forma de editar (por eso va antes que los efectos).

## Objetivos

### Motor
- `montador segmento material SID --json` y op `material {sid}` → los vídeos del material del segmento
  (`propuesta.material`) por orden de grabación, cada uno con `archivo`, `proxy`, `duracion_s`, `fecha`, `hora`,
  `descripcion`, `dia` y `rangos`: sus trozos del estudio `[{ref, entrada_s, salida_s, estado}]` (elegido, propuesto,
  descartado); un vídeo sin trozos va con `rangos: []`. Barato: sin componer el segmento.
- `montador trozo nuevo SID ARCHIVO --entrada S (--salida S | --duracion S | --compases N) [--voz] [--tras REF | --inicio]`
  → un trozo `elegido`, `origen: "añadido"`. `--compases N`: la duración que ocupan N compases del tramo a partir del
  punto donde cae (como `maxCompases` de la página) más `MARGEN_2C`; sin tramo, 4 s. Sin `--tras`/`--inicio`, en su hora.
  Rechaza: archivo fuera del material del segmento, rango fuera del vídeo, solape con otro trozo `elegido` del mismo
  vídeo (el mensaje dice con cuál).
- `montador trozo sustituir REF --por REF2` y `--por ARCHIVO --entrada S`: lo nuevo ocupa el sitio de REF (su `tras`
  y su ancla) con la misma duración (si el vídeo nuevo no da para tanto, lo que dé, con aviso); REF pasa a `propuesto`.
  Si `--por` es un trozo existente, se reutiliza (pasa a `elegido` y se ajusta su salida a la duración).
- Ambos por la vía de edición con lotes (`_editar`), deshacibles; acciones `nuevo` y `sustituir` en la op `editar`.
- El Claude de la app ya puede usar `montador trozo` y `montador segmento`: `linea.md` dice que solo añade o
  sustituye material por encargo explícito y que cuenta qué añadió. Prueba con el `claude` real sobre una copia.

### Página: el cajón
- Franja plegable «Material del segmento» entre el monitor y la línea de tiempo (o sobre ella), con su estado
  abierto/cerrado guardado. **Decisión:** debajo de la barra de la Línea, encima de las pistas, de 96 px de alto, con
  desplazamiento horizontal.
- Muestra el segmento bajo el cabezal (cambia al cruzar a otro segmento). Una ficha por vídeo, en orden de grabación:
  miniatura (la del proxy o la hoja), hora, duración, y una barra de 4 px con el vídeo entero y sus rangos pintados por
  estado (elegido / propuesto / descartado, con los tokens de estado ya existentes). Los vídeos con algo en el montaje
  salen atenuados; los que no tienen nada, normales con la marca «sin usar».
- DOM limitado a las fichas visibles (virtualizado) si hay más de ~40.
- Clic en una ficha: el monitor la previsualiza (proxy) desde su primer rango libre o su propuesto.

### Página: insertar, sustituir, probar
- **Arrastrar una ficha a un hueco entre dos clips** del segmento → inserta tras el clip de la izquierda (o al
  principio): si el vídeo tiene un trozo `propuesto`, se elige ese y se mueve ahí (estado + mover); si no, `nuevo`
  con `--compases 2` desde el principio de su primera parte sin usar. La línea de inserción de la Tarea 4 marca el sitio.
- **Soltar sobre un clip** → `sustituir` (con la misma regla para elegir el rango).
- **Alternativas:** con un clip elegido en la Línea, se resaltan las fichas del mismo vídeo y las grabadas a menos de
  2 min de él. **Decisión** (la auditoría no las define; `proponer` deja alternativas como trozos `propuesto`).
- **Probar:** botón en la ficha resaltada: reproduce en el monitor, en bucle, el clip candidato durante lo que dura el
  hueco, con la música de la Línea en ese tramo si el reproductor lo permite sin reescribirlo; si no, el clip solo en
  bucle. **Decisión:** no se sustituye nada hasta que se suelte o se pulse «Usar aquí».
- Insertar hace sobrar material y el motor acorta otros clips: tras la edición, la Línea se recarga y el aviso del
  motor sale en la barra de estado, como en las demás ediciones.

## No objetivos
- Fotos (el segmento de fotos ya tiene su pestaña).
- Material de otros segmentos o de días no incluidos.
- Efectos (D-f).

## Anti-objetivos
- Perder fluidez: el cajón cerrado no cuesta nada; abierto, nada por fotograma; miniaturas perezosas.
- Bordes de acento.
- Que Claude añada material sin que se lo pidan.

## Enfoques
- **Cajón en la Línea con órdenes de motor nuevas (elegido):** una sola capa de edición (lotes, deshacer, Claude).
- Reutilizar Escenas incrustada: no ve el montaje ni la posición.
- Editar los JSON desde la página sin órdenes de motor: se salta lotes y deshacer.
