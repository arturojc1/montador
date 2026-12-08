# Comandos a Claude desde la línea de tiempo: diseño

Fecha: 2026-12-07 · Estado: pendiente de aprobación por Arturo

## 1. Intención

Arturo revisa el montaje en la pestaña **Línea de tiempo** de la app Montador (Tauri, en `montador/app/`). Hoy, para cambiar algo, tiene que ir a Escenas, buscar cada trozo y tocar números. Quiere hacer lo que haría con un ayudante a su lado:

1. **seleccionar** uno o varios fragmentos en la línea de tiempo;
2. **escribir** lo que quiere («acorta estos a 2 s», «ponlos al revés», «quítales el sonido», «este que vaya después de la tienda»);
3. que **Claude lo aplique**, que la línea se actualice sola y que pueda **deshacerlo** si no le gusta.

Todo ocurre dentro de la app, en un panel de chat. Por debajo, la app lanza el `claude` instalado en la máquina en modo no interactivo y con **Sonnet**, para ahorrar tokens. Ese Claude solo puede tocar el proyecto a través de un **CLI del montador** nuevo. El CLI también sirve para que Claude Code, desde el chat de siempre, edite proyectos sin la app.

Además, en la pestaña Línea de tiempo, las zonas de la pantalla (columna izquierda, visor, panel de Claude y línea de tiempo) se pueden **redimensionar arrastrando las líneas divisorias**, y la app recuerda los tamaños.

## 2. Objetivos, no objetivos y anti-objetivos

### Objetivos

1. **Selección en la línea de tiempo:**
   - clic selecciona un bloque de vídeo (toma o foto);
   - Ctrl+clic añade o quita;
   - Mayús+clic selecciona el rango desde el último elegido;
   - Esc vacía la selección;
   - los bloques seleccionados se distinguen sin bordes de color de acento: se oscurecen y llevan una marca;
   - el panel muestra «3 fragmentos · Día 1 · 7,9 s».
2. **Panel de Claude** (solo en la app):
   - una caja para escribir, el historial de la conversación con el proyecto y la respuesta mientras se escribe;
   - las acciones que va haciendo («ajusto GX011147: 4,2 → 2,1 s»);
   - botones **Deshacer** (todo lo que hizo el último encargo), **Parar** (corta el encargo en curso) y **Nueva conversación**.
3. **Aplicación directa con Deshacer:**
   - Claude guarda los cambios con el motor (las mismas reglas que el estudio);
   - la línea se recarga sola;
   - Deshacer devuelve los ficheros de `estudio/` al estado previo al encargo.
4. **CLI de edición `montador`**, la única vía por la que el Claude de la app toca el proyecto:
   - ver la línea y los trozos;
   - ajustar entrada, salida o duración;
   - activar o quitar la voz;
   - mover (orden);
   - cambiar el estado (elegido, descartado o propuesto);
   - poner o quitar anclas;
   - comprobar un segmento (si falta o sobra material frente a la música);
   - deshacer.
   Todo pasa por `Api` (montador/api.py), así que se aplica la misma validación.
5. **Sonnet** para estos encargos, una **conversación por proyecto** que sobrevive al cierre de la app, y un **tope de gasto por encargo**.
6. **Paneles redimensionables** en la pestaña Línea de tiempo, con los tamaños recordados.

### No objetivos

- Editar arrastrando bloques en la línea de tiempo (mover o recortar con el ratón). Lo hace Claude por encargo.
- Renderizar desde el panel: `montar` y `final` quedan fuera del alcance de ese Claude.
- Dictado por voz.
- Encargos sobre Frases, Fotos o Música. En v1 solo trozos de segmentos de clips. Las fotos se pueden seleccionar, pero el CLI solo edita trozos; si se piden cambios de fotos, Claude dice que aún no puede.
- El panel de Claude en el estudio web. La selección sí funciona allí, para ver qué está elegido.

### Anti-objetivos

- Que el Claude de la app pueda escribir ficheros a mano, ejecutar órdenes arbitrarias, tocar originales o renderizar.
- Que un encargo deje el proyecto a medias sin forma de volver atrás.
- Que se pierdan cambios sin guardar de otras pestañas por un encargo.
- Reglas de montaje duplicadas fuera del motor Python.
- Pedir o guardar claves de API: se usa la sesión de `claude` que Arturo ya tiene.

## 3. Restricciones

- `claude` 2.1.309 en `~/.local/bin/claude`, con la sesión de Arturo. Opciones disponibles y usadas:
  - `-p`
  - `--model sonnet`
  - `--output-format stream-json --verbose` (y `--include-partial-messages` para el texto en vivo)
  - `--session-id <uuid>` y `--resume <uuid>`
  - `--append-system-prompt-file <md>`
  - `--allowedTools` y `--disallowedTools`
  - `--permission-mode dontAsk` (lo que no está permitido se rechaza sin preguntar)
  - `--max-budget-usd`
  - `--add-dir`
- La app: Tauri 2. El motor va por `montador rpc` (puente `puente.rs`/`motor.rs`, con generaciones) y los medios por un servidor local en Rust. Tiene vigilancia de cambios externos que muestra la barra «Han cambiado los datos fuera de la app · Recargar». La línea de tiempo está en `estudio.js` (`pintarPista`, `L.items` con `clave`, `seg` y `toma`).
- Los datos de un trozo en `estudio/<seg>.json` son `archivo`, `entrada_s`, `salida_s`, `estado`, `ancla`, `voz` y `origen`, con `comentario` y `tras` opcionales. Un trozo no tiene id propio. Hoy se identifica por archivo y entrada, con tolerancia de 0,6 s, como hace `tras`.
- Reglas del montador que siguen vigentes:
  - nada en alta sin un «sí, renderiza»;
  - los originales no se tocan;
  - no se instala nada sin permiso.

## 4. Enfoques considerados

| Enfoque | Qué es | Por qué |
|---|---|---|
| **Lanzar `claude -p` desde la app** (elegido) | La app arranca el Claude Code instalado, sin interacción, con Sonnet, instrucciones en un md y solo el CLI permitido. | Usa la sesión de Arturo (sin claves) y sus permisos, sesiones y herramientas. No hay que instalar nada nuevo. |
| SDK de Anthropic dentro de la app | Agente propio con el SDK de Python o TypeScript. | Habría que instalar librerías nuevas y mantener otra integración para el mismo resultado. |
| API directa desde Rust | Llamadas a la API con un bucle de herramientas propio. | Exige guardar una clave de API en la app y reimplementar lo que ya da Claude Code. |

Arturo eligió además el **panel dentro de la app** (opción B), frente a escribir en el chat de Claude Code o copiar la selección al portapapeles, y **aplicar directamente con Deshacer**, frente a proponer y confirmar.

## 5. Mecánica (decidida)

```
 Línea de tiempo (estudio.js)          núcleo Rust (claude.rs)            claude -p (Sonnet)
 selección + texto ──invoke────────▶  arma el encargo:                    lee montador.md
   «acorta estos a 2 s»               · contexto JSON de la selección     ejecuta solo:
                                      · lote = id nuevo                   montador linea / trozo …
 ◀── eventos (texto, acción, fin) ──  · claude -p … --resume <sesión>  ──▶  (vía Api: valida y guarda)
 recarga la línea al terminar         · lee stream-json y lo reenvía      responde en español
 [Deshacer] ──invoke────────────────▶ montador deshacer --lote <id>
```

### 5.1 El encargo

Al pulsar **Enviar** (o Ctrl+Intro):

1. **Cambios sin guardar.** Si alguna pestaña tiene cambios sin guardar, la app lo pregunta antes con el diálogo «Guardar / Descartar / Cancelar» que ya existe. Así ningún encargo pisa nada.
2. **El mensaje para Claude** es el texto de Arturo con un bloque de contexto delante:
   ```
   <seleccion>{ JSON }</seleccion>
   Encargo: acorta estos a 2 s
   ```
   El JSON lleva: el proyecto (título y ruta de `montaje/`), el segmento de cada trozo, el instante del cabezal y, por cada fragmento seleccionado:
   - `ref` (ver §5.3), `archivo`, `entrada_s`, `salida_s`, duración en la línea, `voz`, `ancla`, `tras` y la descripción del catálogo;
   - su posición en la línea (inicio y fin en segundos del montaje).
   Si no hay selección, el contexto lo dice y el encargo puede referirse al segmento o al montaje en general.
3. **Lanzamiento.** Rust lanza, con `cwd` = la carpeta `montaje/` del proyecto:
   ```
   claude -p --model sonnet --output-format stream-json --verbose --include-partial-messages
     --append-system-prompt-file <montador>/montador/claude/linea.md
     --permission-mode dontAsk
     --tools Bash
     --allowedTools "Bash(montador linea:*)" "Bash(montador trozo:*)" "Bash(montador segmento:*)" "Bash(montador deshacer:*)"
     --strict-mcp-config --setting-sources project --disable-slash-commands
     --system-prompt-snapshot off
     (--session-id <uuid> la primera vez | --resume <uuid> después)
   ```
   - **Aislado** *(decisión de Claude, se sigue de los anti-objetivos)*:
     - el Claude de la app no carga los plugins, skills, ganchos, memoria ni conectores (Gmail, Notion…) de Arturo;
     - solo tiene la herramienta Bash, limitada a las órdenes del CLI;
     - sigue usando la sesión de `claude` de Arturo, así que no hace falta clave. No se usa `--bare`, que desactiva esa sesión.
   - **`--system-prompt-snapshot off`** *(decisión de Claude)*: al reanudar una conversación se usa el `linea.md` vigente, no el del primer encargo.
   El mensaje va por stdin. Al proceso se le pasa:
   - `PATH` con `<montador>/bin` delante, para que `montador` sea el del montador configurado;
   - `MONTADOR_PYTHON`, si está en el entorno de la app;
   - `MONTADOR_LOTE=<id del encargo>`, para que todas las ediciones del encargo queden en un mismo lote deshacible.
4. **Lectura de la respuesta.** Rust lee el stream-json línea a línea y emite eventos a la página:
   - `claude-texto` con los trozos de texto;
   - `claude-accion` con cada orden `montador …` que ejecuta y su resultado resumido;
   - `claude-fin` con el estado, el coste del encargo y si hubo ediciones.
   Al terminar, la página recarga la línea con `cargarLinea`. Las ediciones del propio encargo no disparan la barra de «cambiado fuera».
5. **Parar** mata el proceso. Lo ya aplicado queda aplicado y se puede deshacer con Deshacer.
6. **Encargos de uno en uno.** Mientras uno está en curso, Enviar queda desactivado.

### 5.2 Conversación y modelo

- **Una sesión por proyecto.** Su uuid se guarda en `Ajustes`, en el mapa `sesiones_claude: {ruta_montaje: uuid}`.
  - El primer encargo usa `--session-id <uuid nuevo>` y los siguientes `--resume <uuid>`, así que «ahora un poco más corto» entiende el contexto.
  - «Nueva conversación» crea un uuid nuevo.
  - Si `--resume` falla porque la sesión ya no existe, se crea otra y se avisa en el panel.
- **Modelo Sonnet**, como pidió Arturo.
- **Tope por encargo en pasos, no en dinero.** Arturo usa `claude` con su sesión (suscripción), sin API, así que un tope en dólares no aplica.
  - La app cuenta en el stream las acciones de Claude (llamadas a herramientas): 25 por encargo por defecto, ajustable en Preferencias.
  - Al superarlo, corta el proceso como con Parar y lo dice en el panel. Lo ya aplicado se puede deshacer.
  - Este `claude` no tiene una opción de «máximo de turnos», y por eso lo cuenta la app.
- **El historial** que muestra el panel se guarda en `montaje/.cache/claude/historial.json`: los mensajes de Arturo, las respuestas finales y las acciones. Es solo para verlo al reabrir; la memoria real la tiene la sesión de `claude`.

### 5.3 Referencias a trozos

Un trozo se nombra como **`<sid>/<archivo>@<entrada>`**, por ejemplo `dia1/GX011147.MP4@11.9`.

- **La ref se resuelve** buscando, en `estudio/<sid>.json`, el trozo de ese archivo cuya `entrada_s` esté más cerca, con 0,6 s de tolerancia, igual que `tras`.
- **Si no hay coincidencia**, o hay dos dentro de la tolerancia, el CLI da un error claro. Excepción: si una de ellas está a 0,05 s o menos de la ref, gana esa *(decisión de Claude en la ejecución: las refs que genera la app son exactas)*.
- **Tras cada edición** el CLI devuelve la ref nueva, porque si cambia la entrada, cambia la ref.
- **Los `tras` que apuntan a un trozo editado se reescriben en el mismo guardado** *(decisión de Claude)*: si un cambio mueve su entrada o lo descarta, el CLI actualiza, o quita con aviso si se descartó, los `tras` de los demás trozos que apuntaban a él. Así nada cambia de sitio en silencio.
- **De bloque a ref** *(decisión de Claude)*: el motor añade a cada toma de `componer` y de `api_linea` la entrada original del trozo del que sale (`trozo_entrada_s`). La página construye la ref con ella, no con la entrada recortada de la toma. Es un campo añadido a la salida; los ficheros en disco no cambian.

### 5.4 El CLI de edición

Subcomandos nuevos de `montador`. Todos admiten `--proyecto D`; por defecto, el directorio actual. Escriben JSON por stdout con `--json` y texto breve en español sin él. Todas las ediciones van por `Api.llamar("guardar", …)` del segmento afectado, así que se aplican las mismas validaciones que el estudio, y antes de escribir se guarda la instantánea del lote (§5.5).

| Orden | Qué hace |
|---|---|
| `montador linea [--json]` | Resumen del montaje: segmentos (canción, tramo, duración, si falta o sobra material) y, por segmento, las tomas elegidas en orden, con ref, duración, voz y ancla. |
| `montador trozo ver REF…` | Detalle de los trozos: todos sus campos, la descripción del catálogo, las frases que solapa y la toma resultante (compases y duración cuadrada). |
| `montador trozo ajustar REF --entrada S --salida S` | Cambia el rango. |
| `montador trozo ajustar REF… --duracion S [--anclar inicio\|centro\|fin]` | Fija la duración manteniendo el inicio (por defecto), el centro o el fin. Recorta a la duración del clip y avisa si la cuadratura a compases la cambia. |
| `montador trozo voz REF… on\|off` | Activa o quita «con voz». Quitar la voz no cambia el resto. |
| `montador trozo estado REF… elegido\|descartado\|propuesto` | Cambia el estado. Al descartar se quita el ancla. |
| `montador trozo mover REF… (--tras REF \| --inicio \| --en-su-hora)` | Orden. Con varios REF, los encadena en el orden dado: el primero tras el destino, el segundo tras el primero, y así. |
| `montador trozo ancla REF (final\|estribillo\|apertura\|ninguna)` | Pone o quita un ancla. Las reglas de «una por segmento» las aplica la validación. |
| `montador trozo comentario REF "texto"` | Cambia el comentario. |
| `montador segmento comprobar SID [--json]` | Usa la vista (`Api` op `vista`): falta o sobra material, avisos y tomas. Es la forma de comprobar el efecto de un cambio sin guardarlo. |
| `montador deshacer [--lote ID] [--json]` | Restaura la instantánea del lote: por defecto el último; con `--lote`, ese. |

**Errores:** si la validación falla, nada se escribe, el código de salida es distinto de 0 y los errores del motor se imprimen tal cual. Claude los lee y se lo explica a Arturo.

### 5.5 Deshacer

- **Antes de la primera escritura de un lote**, el CLI copia a `montaje/.cache/deshacer/<lote>/` los `estudio/*.json` y `estudio/musica.json` tal como están, con un `lote.json` que lleva la fecha, el texto del encargo si lo hay y la lista de ficheros.
  - El lote es `$MONTADOR_LOTE`.
  - Si no está definido, por ejemplo desde una terminal, cada orden de edición es un lote propio.
- **`montador deshacer`** restaura esos ficheros de forma atómica, con validación previa, y borra el lote.
- **Se guardan los últimos 20 lotes**, y los más viejos se borran.
- **El botón Deshacer del panel** deshace el último encargo con ediciones.
- **«Deshaz eso» también funciona escrito en el chat** *(decisión de Claude)*: el Claude de la app puede usar `montador deshacer`. Si Arturo deshace con el botón, el siguiente encargo lleva en su contexto la nota «se deshizo el lote <id> (<encargo>)», para que la conversación no razone sobre un estado que ya no existe.
- **Si alguien cambió esos ficheros después**, por ejemplo a mano en otra pestaña, `deshacer` avisa de lo que va a pisar y solo procede con `--forzar`. La app pregunta antes de pasarlo.

### 5.6 Instrucciones para el Claude de la app

En `montador/claude/linea.md` (versionado con el montador, no por proyecto). Contenido:

- **Su papel:** un ayudante que edita el montaje que Arturo ve en la línea de tiempo. Responde en español, breve, y dice siempre qué cambió.
- **La selección** que llega en `<seleccion>` y cómo leerla.
- **El CLI completo** con ejemplos, y cómo traducir peticiones típicas:
  - acortar o alargar;
  - invertir el orden;
  - quitar el sonido;
  - llevar algo al principio o al final;
  - descartar.
- **Sus límites:**
  - solo el CLI;
  - nunca renderiza, que es cosa de Arturo con «sí, renderiza»;
  - nunca toca originales;
  - si un cambio deja el segmento con falta o sobra de material, lo dice, con `segmento comprobar`;
  - ante una petición ambigua, pregunta antes de editar.
- **Cuadratura a compases:** la duración final de una toma la decide el motor, así que tras ajustar comprueba y cuenta la duración real.

### 5.7 Paneles redimensionables (pestaña Línea de tiempo)

- **La disposición** es una rejilla con cuatro zonas: columna izquierda (contador y segmentos), visor, panel de Claude (a la derecha y solo en la app) y línea de tiempo (abajo, a todo el ancho).
- **Entre zonas hay divisores** verticales u horizontales de 6 px de área de agarre: una línea fina de `--hilo` que se marca al pasar por encima. Se arrastran con el ratón y con doble clic vuelven al tamaño por defecto.
- **Mínimos:**
  - columna izquierda, 160 px;
  - visor, 320 px;
  - panel de Claude, 260 px;
  - línea de tiempo, 140 px de alto.
- **Al redimensionar** se repintan la línea de tiempo y la onda, igual que con `resize` de la ventana.
- **Los tamaños se recuerdan** en `localStorage["estudio.paneles"]`, que sirve tanto en el navegador como en la app.

## 6. Pruebas

- **Python (CLI):**
  - resolución de refs: exacta, tolerancia, inexistente y ambigua;
  - cada orden: el efecto en `estudio/*.json`, que la validación rechaza lo inválido sin escribir y la salida `--json`;
  - lotes y deshacer: varias órdenes en un lote se deshacen juntas, el límite de 20 y el aviso de `--forzar`;
  - `mover` con varias refs;
  - `ajustar --duracion` con cada ancla.
  Todo sobre proyectos temporales, como los tests actuales.
- **Rust (`claude.rs`):**
  - construcción de la línea de órdenes: modelo, permisos, `--resume` frente a `--session-id`, tope y variables de entorno;
  - lectura de stream-json con un «claude falso», un script de pruebas que imita el formato: texto, acciones, fin, error y corte por tope;
  - Parar mata el proceso;
  - un solo encargo a la vez.
- **JS:**
  - selección (clic, Ctrl, Mayús, Esc) y el JSON de contexto que se envía;
  - el panel pinta los eventos;
  - Deshacer llama a la orden;
  - divisores: límites y guardado en `localStorage`.
- **A mano, con una copia del proyecto Picos:**
  1. seleccionar tres tomas de Día 1 y pedir «acórtalas a 2 s»: se aplica, la línea se recarga y Deshacer lo devuelve;
  2. «quítales el sonido» y comprobar que `voz` queda en false;
  3. «pon esta después de la tienda»;
  4. pedir «renderiza» y comprobar que se niega.

## 7. Queda a criterio de quien construya

- La forma exacta del JSON de contexto, mientras lleve lo de §5.1.
- Los nombres internos de eventos y comandos de Tauri.
- El aspecto del panel de Claude dentro de D1 (sin bordes de acento y con 11 px como mínimo).
- El formato del historial.
- Cómo se marca un bloque seleccionado.
- Cómo se borran los lotes viejos.
