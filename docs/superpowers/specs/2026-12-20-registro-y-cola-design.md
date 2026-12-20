# Registro de la compilación y cola de compilación: diseño

Fecha: 2026-12-20. Estado: para la aprobación de Arturo.

## Intención

Arturo compila en 4K segmentos largos y la barra solo dice «Compilando: segmento 1 de 1 · 38 %»: dentro de un
segmento el motor pasa minutos callado y no se sabe qué hace, cuánto falta ni cuánta memoria gasta. Pide:

- **más mensajes sobre el estado**, en un recuadro que se abre y se cierra desde la zona del porcentaje (aprobado:
  registro con hora, tiempo transcurrido y restante, memoria, y «Ver registro» al acabar);
- **poder añadir compilaciones a una cola** mientras otra está en marcha.

## Objetivos

### Registro

- El texto de la barra lleva una flecha (▸/▾) y es un botón: abre un panel bajo la barra. Empieza cerrado y recuerda
  si se dejó abierto (`localStorage["estudio.registro"]`).
- Cabecera del panel, en una línea: «Transcurrido 4:12 · Quedan ~8 min · Memoria 3,4 de 9,5 GB».
  - El tiempo restante sale del porcentaje global y del tiempo transcurrido; no se muestra hasta pasar el 3 % y los
    20 s (antes sería ruido).
  - La memoria es la del grupo de la tarea (el ámbito de systemd con su tope); sin tope se muestra solo la usada.
- Debajo, el registro: una línea por evento con su hora («11:41»), la última abajo y con desplazamiento automático
  mientras se esté al final. Como mucho 500 líneas.
- Mensajes (los escribe el motor; la interfaz solo los pinta):
  - al empezar: «Empieza: exportación 4K · segmento «Día 1» · extras: miniaturas» / «Empieza: previa 540p»;
  - por segmento: «Segmento 1 de 3: «Día 1» (14 tomas, 3:12)» o «Segmento «Día 2»: ya estaba hecho, se reutiliza»;
  - por tanda: «Tomas 1–4 de 14 (tanda 1 de 4)»; en fotos, «Fotos 1–4 de 20 (tanda 1 de 5)»;
  - «Música y voces del segmento», «Midiendo el pico de sonido»;
  - unir: «Uniendo 3 segmentos sin recodificar» o el aviso de que se recodifica; recortar el tramo;
  - cada extra lo apunta la interfaz con el nombre del paso que ya llega («Copia 1080p», «Miniaturas»…);
  - avisos («Aviso: …») en cuanto se producen, incluidos los de capítulos y el de la última tanda;
  - al acabar: «Terminado en 12 min 30 s · «Picos v3 (Día 1).mp4», 1,2 GB»; si falla o se cancela, el motivo.
- Al terminar, el aviso de fin lleva «Ver registro», que despliega el registro de esa tarea en el propio aviso.

### Cola

- Mientras compila, el menú «Compilar ▾» sigue activo: «Previa (540p)» y «Exportar…» **añaden a la cola** (en el
  diálogo de exportar, el botón pasa a decir «Añadir a la cola»).
- **La final se confirma al añadirla**, con el mismo diálogo nativo («Sí, renderiza»), no cuando le llega el turno:
  así la cola puede seguir sola con Arturo fuera. El diálogo añade «Se compilará cuando acaben las N tareas de
  delante.».
- La cola vive en Rust (`tareas.rs`): sobrevive a recargar la página y nadie desde la página puede meter una final
  sin el diálogo. Al acabar una tarea (bien, mal o cancelada), arranca la siguiente.
- En el panel del registro, sección «En cola» con una fila por tarea («Exportación 4K · Día 1 · miniaturas»,
  «Previa 540p») y una × para quitarla. «Cancelar» de la barra cancela solo la tarea en curso; la cola sigue. Si no
  hay nada en marcha pero sí en cola (imposible salvo carrera), arranca.
- Cada tarea compila **el montaje tal como esté cuando le toca**, no como estaba al añadirla. El panel lo dice en una
  línea gris bajo «En cola».
- Cambiar de proyecto o de montador y cerrar la app vacían la cola, igual que hoy cancelan la tarea (la pregunta de
  la app ya existe; su texto nombra las tareas en cola si las hay).
- Los proxies ligeros no entran en la cola (siguen como hoy: «ya hay una tarea en curso»).
- Tope de 8 tareas en cola.

## No objetivos

- Que el Claude de la app maneje la cola o compile (se decide en la sesión del chat).
- Reordenar la cola arrastrando. Pausar.
- Guardar el registro en un fichero.

## Anti-objetivos

- Perder fluidez: el panel cerrado no repinta nada; abierto, repinta como mucho una vez por evento y la memoria se
  lee como mucho cada 2 s.
- Que una final empiece sin un «Sí, renderiza» dado para esa tarea concreta.

## Enfoques

1. **Mensajes desde el motor y cola en Rust (elegido).** Los textos nacen donde se sabe lo que pasa (tandas,
   reutilizados, pico); Rust ya es quien confirma la final y lanza las tareas, así que la cola y su confirmación
   quedan juntas y protegidas.
2. Cola en la página (JS): más sencilla, pero la confirmación de la final llegaría al empezar (con Arturo quizá
   fuera) o habría que separar confirmar de lanzar, y recargar la página perdería la cola.
3. Mensajes deducidos en la interfaz a partir de los eventos de hoy: no hay información de tandas ni de reutilizados;
   seguiría callado dentro de cada segmento.

## Cómo se construye (lo decidido)

- **Motor.** Un evento nuevo `{"mensaje": texto}` en la salida `--progreso`. `render.MENSAJE` (como
  `PROGRESO_CODIFICAR`) lo fija la CLI; `render.mensaje(texto)` no hace nada sin él. Los `print("Aviso…")` actuales
  siguen y además van como mensaje. La memoria la lee el propio motor de su grupo (`/proc/self/cgroup` →
  `memory.stat` y `memory.max`; la memoria usada es la fila `anon` de `memory.stat`, no `memory.current`, que cuenta también la caché de ficheros y daría una cifra inflada), y va en los eventos de avance como `"memoria": {"usada", "tope"}` cada 2 s como
  mucho. Rust no cambia para esto.
- **Rust.** `Tareas` gana una cola (`VecDeque`) de `{id, tipo, opciones, texto}`; `compilar` encola si hay tarea
  (tras el diálogo en la final); órdenes nuevas `quitar_de_cola(id)` y `cola_de_tareas()`; evento `tarea-cola` con la
  lista cada vez que cambia. Al emitir `tarea-fin`, se lanza la siguiente.
- **Página.** `compilar.js`: el panel, el registro de la tarea en curso y el de la última acabada, la cola.

## Lo que queda al constructor

- Textos exactos de los mensajes que no están arriba, siguiendo el mismo tono.
- Detalles de maquetación del panel con los tokens de `estudio.css` (sin bordes de acento).
