# Panel de Claude: resumen de cambios, formato y utilidades — diseño

Fecha: 2026-12-20. Estado: para la aprobación de Arturo. Rama `chat`, worktree `~/Vídeos/montador-chat`.

## Intención

Arturo usa el panel de Claude de la pestaña Línea para editar el montaje con palabras. Hoy **no ve bien qué ha hecho
cada orden**: cada una sale como una línea cruda `montador trozo …` y su resultado (recortado a 300 letras) solo
aparece en un `title` al pasar el ratón. El texto de Claude es plano (los `**` y las listas se ven tal cual). Pide:

- ver con claridad qué cambió, **agrupado por fragmento** (opción «B» elegida), con las órdenes plegadas;
- texto mejor formateado;
- las utilidades que se le propusieron (todas aprobadas) y un botón «Compilar previa 540p» que pulsa él.

Inspiración: Descript Underlord (revertir cada respuesta), Premiere AI Assistant (deshacer el turno), Cursor
(checkpoints en el chat), y la pauta general de mostrar las acciones como tarjetas plegables con un resumen legible.

## Objetivos

1. **Formato del texto** de Claude: negritas, cursivas, `código`, listas (con viñetas y numeradas), párrafos,
   encabezados pequeños y tablas sencillas (`| a | b |`). Renderizador propio mínimo, sin librerías, que **escapa todo
   el HTML** y solo produce las etiquetas que él genera. Durante el streaming se re-renderiza el texto acumulado
   (como mucho una vez por fotograma).
2. **Resumen de cambios por encargo** (bloque al final de la respuesta, solo si el encargo cambió algo):
   - Cabecera «Cambios» y a la derecha **Deshacer**.
   - Una fila por fragmento tocado (agrupando todas las órdenes por su ref, siguiendo la cadena `ref_antes → ref`),
     con su número en pantalla si lo tenía en la selección enviada, el nombre corto del archivo y los cambios en
     castellano: «duración 6,0 → 3,5 s», «salida 0:18,5 → 0:16,0», «sin voz», «movido tras GX011190», «descartado»,
     «volumen −8 dB», «dividido en 0:15,4», etc. Si un campo vuelve a su valor inicial, no se muestra.
   - Fotos: «girada 90°», «quitada», «puesta», «foto del cierre», «nuevo orden de fotos (Día 2)», «4 compases por foto».
   - Las órdenes de solo lectura (`linea`, `trozo ver`, `segmento comprobar`) no son filas; el último
     `segmento comprobar` de cada segmento añade una línea «Día 1: dura 42,0 s · sobra 1,2 s» (o falta).
   - Plegado «▸ N órdenes»: al abrirlo, cada orden cruda con su estado (✓ / error) y su resultado completo legible.
3. **Avisos del motor** (`avisos` de cada orden) y **errores** de órdenes fallidas: bloque propio bajo el resumen,
   discreto (`--suave`, sin color de acento en bordes; el error como texto).
4. **Deshacer este encargo**, aunque no sea el último: `montador deshacer --lote <lote>` por Rust; con el mismo flujo
   de «necesita forzar» (confirmación) que el deshacer actual. Tras deshacer, el resumen queda marcado «Deshecho» (y
   el botón desaparece), también al recargar el historial.
5. **Clic en una fila del resumen**: selecciona ese fragmento en la línea (por su ref actual) y lleva el cabezal a su
   inicio. Si ya no existe (deshecho, descartado), nota «Ya no está en la línea».
6. **Estado en vivo** mientras trabaja: en lugar de «…», «Ajustando GX011193…», «Comprobando Día 1…», «Leyendo la
   línea…» (de la orden en cuanto empieza, no de su resultado) y el tiempo transcurrido («0:12») en la barra de estado.
7. **Peticiones rápidas**: botones pequeños sobre la caja, según la selección: con fragmentos de vídeo, «Acorta 1 s»,
   «Sin voz», «Comprueba el segmento»; con fotos, «Gira a la derecha»; sin selección, «¿Qué segmentos tienen falta o
   sobra?». Rellenan la caja (no envían).
8. **↑ con la caja vacía** recupera el último mensaje enviado; **Reintentar** en un encargo que terminó mal
   (rellena la caja con su texto).
9. **Botón «Compilar previa 540p»** al final de cualquier encargo que cambió algo (lo pone la app, no Claude). Llama a
   `compilarPrevia()` de `compilar.js`, igual que «Compilar ▾ › Previa (540p)»: con la cola de la rama `registro`
   fusionada, se encola; sin ella, si hay tarea en curso sale el aviso de siempre. Solo en el último encargo y si no
   se ha deshecho.

## No objetivos

- Que Claude compile, encole o lance nada nuevo: no cambia `--allowedTools`, ni los argumentos ni el entorno de
  `claude`. La final queda fuera como hoy.
- Editar mensajes pasados y re-ejecutar desde ahí (como Copilot); ramas de conversación.
- Markdown completo (enlaces, imágenes, HTML incrustado, bloques anidados).

## Anti-objetivos

- Que el panel diga que cambió algo que no cambió: el resumen sale **solo** de los JSON de `montador`, nunca del texto
  de Claude.
- Perder fluidez: nada de re-renderizar el historial entero por cada trozo de texto; el render de Markdown se agrupa
  por fotograma y solo toca la burbuja en curso.
- Bordes o contornos del color de acento.
- Inyectar HTML del modelo en la página.

## Enfoques

1. **Rust estructura, la página pinta (elegido).** `claude.rs` ya lee cada `tool_result`: deja de recortarlo, parsea el
   JSON de `montador … --json` y emite/guarda `{orden, tipo, ok, cambios, avisos, errores, comprobar}` por acción. La
   página agrupa y pone nombres. Testeable en Rust con líneas de stream-json grabadas; el historial guarda datos, así
   que los encargos viejos también se ven bien.
2. Rust pasa el resultado completo y la página lo interpreta: menos Rust, historial con JSON crudo y la lógica solo en
   JS (menos tests).
3. Que Claude escriba el resumen en un bloque fijo: caro, poco fiable y no verificable. Descartado.

## Cómo se construye (lo decidido)

### Rust (`app/src-tauri/src/claude.rs`, `main.rs`)

- `Lector`: al ver `tool_use`, además de guardar la orden, emite `Evento::Empieza { orden }` → evento
  `claude-empieza` (para el estado en vivo).
- `tool_result`: si la orden empieza por `montador ` y el contenido es JSON, `Evento::Accion` lleva
  `datos: {tipo, ok, cambios, avisos, errores, comprobar}`:
  - `tipo`: los dos primeros términos de la orden («trozo ajustar», «foto girar», «segmento comprobar», «linea»…).
  - `ok`: `is_error` del bloque falso y sin `errores` no vacíos (en `comprobar`, `errores` es del segmento, no de la
    orden: va dentro de `comprobar`).
  - `cambios`, `avisos`: tal cual del JSON. `comprobar`: `{sid, falta_s, sobra_s, errores, duracion_s}` (sid sacado
    de la orden; duración = suma de `salida_s − entrada_s` de las `tomas`).
  - `linea` y `trozo ver`: sin cuerpo (solo `tipo` y `ok`), para no inflar el historial.
  - El `resultado` de texto se mantiene, ampliado a 2000 letras, para el plegado de órdenes.
  Si no es JSON (orden denegada, error de shell): `ok: false` y el texto como error.
- `claude-fin` y la entrada del historial ya llevan `lote`; se añade `deshecho: false`.
- `deshacer(forzar, lote: Option<String>)`: pasa `--lote` si viene; al deshacer un lote, marca `deshecho: true` en la
  entrada `claude` de ese lote en el historial (además de la nota «app» de hoy). El comando Tauri `claude_deshacer`
  acepta `lote` opcional (Ctrl+Z sigue sin él).
- Ni `argumentos_de`, ni `ENTORNO_QUITADO`, ni `ENTORNO_PUESTO` cambian; aun así se pasa `claude_de_verdad` al final
  sobre una copia, por tocar el lector del stream.

### Página (`estudio_web/`)

- Módulo nuevo `claude_panel.js` (el de `estudio.js` ya tiene 4000 líneas): Markdown, resumen, estado en vivo,
  peticiones rápidas. `estudio.js` conserva el envío, el historial y los eventos, y delega el pintado.
- El Markdown y el resumen como funciones puras (`mdAHtml(texto)`, `resumenCambios(acciones, fichas)`), probadas
  como el resto del JS: con node desde Python, siguiendo `tests/test_estudio_js.py` (se saltan si no hay node).
- Nombres de campo → castellano en una tabla (`entrada_s`, `salida_s`, `voz`, `estado`, `tras`, `ancla`, `volumen_db`,
  `duck_db`, `fundido_*`, `giro`, `orden`, `compases_por_foto`…); los desconocidos salen como «campo: a → b».
- CSS en `estudio.css` con los tokens existentes: filas del resumen como lista compacta con `--hilo` de separador;
  peticiones rápidas como botones fantasma pequeños; el botón de la previa, secundario (no `primario`).

### Instrucciones (`montador/claude/linea.md`)

- Sección «Cómo escribes»: frases cortas; fragmentos por su número («el 2»); cifras en **negrita**; listas solo si
  hay varias cosas; nada de repetir las órdenes ni las refs (el panel ya enseña los cambios: tu texto dice el porqué y
  lo que Arturo debe mirar).

## Lo que queda al constructor

- Nombres exactos de funciones y estructura interna del módulo JS.
- Redacción concreta de cada cambio en castellano, siguiendo los ejemplos.
- Cómo encontrar en la línea el fragmento de una ref (las claves son posicionales; buscar por `refDe(x)`).

## Decisiones tomadas tras la revisión del constructor (llamadas mías, para que Arturo las revise)

1. **Deshacer un encargo antiguo.** No hay reversión selectiva: `deshacer --lote` devuelve los ficheros a como
   estaban antes de ese encargo. Si después hubo otros cambios en los mismos ficheros (`necesita_forzar`), la app pide
   confirmación con este texto: «Después de este encargo hubo más cambios en los mismos segmentos (de Claude o
   tuyos). Deshacerlo los quita también. ¿Seguir?». Si se fuerza, Rust marca `deshecho: true` en esa entrada **y en
   todas las entradas `claude` posteriores con lote** (sus cambios se han ido con él). Un encargo `deshecho` no
   enseña «Deshacer» (así no se intenta un lote ya borrado).
2. **«Cambió algo»** = la entrada tiene `lote` (Rust ya lo pone a `null` si `lote_con_cambios` es falso). Sin lote:
   ni resumen, ni Deshacer, ni previa. Con lote pero sin filas que mostrar (todo volvió a su valor): solo «Deshacer» y
   la previa, sin lista. Las órdenes fallidas salen en el bloque de errores aunque haya lote.
3. **Agrupar por fragmento.** Clave de grupo = la ref actual; al ver `ref_antes → ref` se renombra el grupo de
   `ref_antes`. Un cambio con `ref_antes: null` (la segunda mitad de `dividir`) no hace fila propia: se cuelga del
   otro cambio de la misma orden con el mismo archivo como «dividido en m:ss,s». Fotos: grupo por `<sid>/<archivo>`;
   si en una orden solo cambia `orden` en varias fotos, una sola fila «Nuevo orden de fotos · <segmento>».
   `compases_por_foto` (ref = sid): fila del segmento, sin clic.
4. **Historial viejo** (acciones sin `datos`): se pinta sin resumen, solo con el plegado de órdenes; `deshecho`
   ausente = `false`; «Deshacer» sí, si tiene lote.
5. **Número y nombre.** El número sale de las `fichas` del encargo, por la `ref_antes` del primer eslabón; si el
   fragmento no estaba en la selección, sin número. El nombre corto, del archivo de la ref sin carpeta ni extensión.
6. **Previa.** Solo en la última entrada `claude` **con lote** del historial, si no está deshecha; en vivo y al recargar.
   Cuando termina un encargo nuevo con cambios, se quita de la anterior (una pregunta sin cambios no la quita).
7. **Estado en vivo.** Verbo por `tipo` («trozo ajustar» → «Ajustando», «trozo voz» → «Cambiando la voz de», «trozo
   mover» → «Moviendo», «segmento comprobar» → «Comprobando», «linea» → «Leyendo la línea», «trozo ver» → «Mirando»,
   «foto …» → «Cambiando la foto», «deshacer» → «Deshaciendo»…) y objeto: el nombre corto de la primera ref de la orden
   (o el título del segmento si es un sid conocido). Desconocido: «Trabajando…».
