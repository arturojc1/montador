# Montador de escritorio: diseño

Fecha: 2026-12-06 · Estado: pendiente de aprobación por Arturo

## 1. Intención

Arturo monta los vídeos de sus viajes con el montador (`Vídeos/montador/`). El montador tiene dos partes:

- el **motor**: Python y ffmpeg, para catalogar, analizar la música, componer y renderizar;
- el **estudio**: una página web que el propio motor sirve en `127.0.0.1:8766`, donde Arturo revisa y decide el contenido. Tiene las pestañas Escenas, Frases, Fotos, Música y Línea de tiempo.

El estudio funciona, pero vive en una pestaña del navegador y depende de que el servidor esté arrancado: un `systemd-run` o una terminal. Arturo quiere lo mismo en un **sitio permanente**: una aplicación de Ubuntu que se abra desde el menú y le deje visualizar y decidir exactamente como ahora. Además quiere que sea más fluida (eficiencia) y que tenga un aspecto propio, no el genérico de una interfaz hecha con IA.

El trabajo se centra en la **interfaz**. El motor no se reescribe: Rust apenas lo aceleraría, porque su tiempo se va en ffmpeg y Whisper.

## 2. Objetivos, no objetivos y anti-objetivos

### Objetivos

1. **Aplicación nativa de Ubuntu** (Tauri 2, Rust), instalable como `.deb`. Tiene un icono en el menú de aplicaciones, ventana propia, «Abrir proyecto…» y lista de proyectos recientes.
2. **Paridad con el estudio**: las cinco pestañas con todo lo que hacen hoy:
   - Escenas: elegir, descartar, ajustar, anclas (incluida la apertura), orden «tras», comentario, añadir trozo, avisos plegables, vista en vivo y guardar.
   - Frases.
   - Fotos: elegir, ordenar, cierre, girar y zoom.
   - Música: canción, tramo, estribillo y metrónomo.
   - Línea de tiempo: reproducción con proxies sin renderizar.
   - También los atajos de teclado de hoy (espacio, ← →, Ctrl+S).
3. **La línea de tiempo, exactamente la actual**: la misma estructura, medidas, pistas, regla, cabezal, zoom, scrub, tira de miniaturas, voces, onda y curva de volumen. Solo cambian los colores, según el tema.
4. **Estética D1** (ver §6), con **tema claro y tema oscuro**. Por defecto sigue el del sistema; se puede fijar a mano.
5. **Más fluida que el estudio web**: arranque rápido, sin servidor HTTP de Python para los medios, y vídeo, miniaturas y audio leídos directamente de disco.
6. **Compatibilidad total con la línea de comandos.** Los datos siguen siendo los de siempre (`proyecto.json`, `estudio/*.json`, `catalogo.json`, `musica.json`, `frases.json`). Lo que se guarda en la app lo entiende `montador montar` y al revés.

### No objetivos (v1)

- Reescribir el motor en Rust, ni sustituir ffmpeg o Whisper.
- Lanzar `catalogar`, `montar` o `final` desde la app. En v1 se siguen lanzando como hoy; queda para después (§11).
- Windows y macOS.
- Edición libre de vídeo como la de un NLE, arrastrando clips por la línea de tiempo. La línea de tiempo sigue siendo para visualizar y navegar; el contenido se decide en las pestañas, como ahora.

### Anti-objetivos (aunque funcione, sería un fracaso)

- Una app con aspecto genérico de IA: Inter, degradados violetas, bordes laterales de color de acento, etiquetas numeradas «01 02 03», mayúsculas espaciadas, texto diminuto o tarjetas anidadas.
- Que la app y el estudio web acaben con **reglas de montaje distintas**. Componer, validar, cuadrar a compases y montar la línea de tiempo tienen una sola implementación: la del motor Python.
- Perder algo que el estudio ya hace.
- Que la app necesite un navegador o un servicio arrancado a mano.
- Tocar los originales. La regla del montador sigue vigente: los originales no se mueven, renombran, copian ni borran.

## 3. Restricciones

- **Sistema:** Ubuntu 26.04.1 LTS.
  - Ya instalado: `libwebkit2gtk-4.1-0` y GStreamer con `gstreamer1.0-libav`, `-good` y `-bad`, así que los proxies h264/aac se reproducen en WebKitGTK. También `build-essential`, Node 24 y npm 11.
  - **No instalado:** Rust (`rustc`/`cargo`) ni las cabeceras de desarrollo (`libwebkit2gtk-4.1-dev`, `libgtk-3-dev`, `librsvg2-dev`, `libayatana-appindicator3-dev`). Instalarlas **requiere el permiso explícito de Arturo**, porque es regla del montador no instalar nada sin permiso. El plan debe pedirlo como paso propio.
  - Cómo se instala, según decidió Arturo:
    - **Rust con rustup**, para su usuario y sin sudo, con una versión actual (la estable vigente);
    - **las cabeceras con apt**, que las instala Arturo con sudo;
    - **el `.deb`** también lo instala Arturo (`sudo apt install ./montador_*.deb`).
- **Python del motor:** `Vídeos/montador/.venv`, con Python 3.14, numpy y faster-whisper. Lo usa `bin/montador`.
- **Datos generados** que la app sirve: `proxies/*.mp4` (768×432, con bandas negras para las tomas 4:3), `hojas/*.jpg`, `audio/*.mp3` y `vistas/*.jpg`. Las vistas son las copias de 1600 px de las fotos que hace el servidor; la app las hace igual.
- **Fuentes:** las de §6 están instaladas en el sistema. Para no depender de él, el `.deb` las incluye (todas son libres).
- **Medidas de la máquina:** 15 GB de RAM y 8 núcleos. El render del motor ya va toma a toma para no agotar la memoria con los 5K HEVC; la app no debe abrir los originales.

## 4. Enfoques considerados

| Enfoque | Qué es | Coste y beneficio |
|---|---|---|
| **A · Tauri 2** (elegido) | Ventana nativa en Rust con el motor web del sistema (WebKitGTK + GStreamer). Reutiliza y rediseña la interfaz actual del estudio. | Unos 10 MB y `.deb`. Reaprovecha las ~2000 líneas de interfaz y la línea de tiempo. A cambio, la reproducción sigue pasando por un motor web. |
| B · Nativo (egui o GTK4 + GStreamer) | Rust de punta a punta, línea de tiempo pintada en GPU. | La máxima eficiencia, pero hay que reescribir toda la interfaz: semanas. GTK además empuja al aspecto GNOME, que choca con una estética propia. |
| C · Electron | Igual que A, con Chromium dentro. | Reutiliza la interfaz, pero pesa unos 150 MB y mucha memoria, en contra de la eficiencia pedida. Descartado. |

**Arturo eligió A.** Si algún día la línea de tiempo se queda corta, esa pieza se puede pasar a pintado nativo sin tocar el resto.

## 5. Arquitectura (decidida)

```
┌─────────────── Montador (Tauri 2) ───────────────┐
│ Interfaz: estudio_web (HTML/CSS/JS sin framework)│
│   · misma base de código que el estudio web      │
│   · capa «transporte»: fetch (web) | invoke (app)│
│                    │ invoke / protocolo montaje://│
│ Núcleo Rust                                       │
│   · medios: proxies, hojas, audio, vistas         │
│     (protocolo propio con Range, lectura directa) │
│   · proyecto: abrir, recientes, vigilar cambios   │
│   · puente al motor: proceso Python persistente   │
└────────────────────┬──────────────────────────────┘
                     │ JSON por líneas (stdin/stdout)
            ┌────────▼─────────┐
            │ montador rpc     │  Python (.venv): componer, validar,
            │ (motor actual)   │  guardar, línea, frases, música…
            └──────────────────┘
```

1. **Una sola interfaz para dos casas.** El código de `montador/estudio_web/` se convierte en la interfaz de la app y sigue sirviendo al estudio web (`montador estudio`). Todas las llamadas que hoy son `fetch("/api/…")` pasan por una pequeña capa de transporte:
   - en el navegador sigue siendo HTTP;
   - en la app es `invoke` de Tauri.
   Las URL de medios (`/proxies/…`, `/hojas/…`, `/audio/…`, `/vistas/…`) también pasan por esa capa: en la app usan el protocolo propio `montaje://`.
2. **Los medios los sirve Rust.** El protocolo `montaje://` lee de la carpeta del proyecto abierto con soporte de `Range` (206/416), igual que el servidor actual. Esto quita a Python del camino del vídeo y el audio, y es la mayor ganancia de fluidez. Tiene las mismas defensas que hoy: nada de `..`, rutas absolutas ni travesía codificada, solo las cuatro carpetas generadas, y nunca los originales.
3. **La lógica la sigue poniendo el motor.** Un comando nuevo, `montador rpc --proyecto D`, mantiene un proceso Python vivo que recibe peticiones JSON por stdin y responde por stdout.
   - Expone las mismas operaciones que la API HTTP actual: `proyecto`, `segmento`, `vista`, `guardar`, `catalogo`, `frases`, `frase`, `fotos`, `guardar_fotos`, `musica`, `ajustar`, `tramo` y `linea`, más `vista_foto`, que genera la copia de 1600 px.
   - Reutiliza las funciones del servidor actual (`Estudio.api_*`): la lógica sale de la clase HTTP y queda en una capa común que usan tanto el servidor como `rpc`.
   - Así hay **una sola implementación de las reglas**.
   - Rust arranca el proceso al abrir un proyecto, lo reinicia si muere y lo cierra al salir.
4. **El proyecto.**
   - «Abrir proyecto…» elige la carpeta `montaje/`, o la raíz del viaje si dentro hay un `montaje/proyecto.json`.
   - Se guardan los recientes. Al arrancar se abre el último proyecto, o una pantalla de inicio con los recientes.
   - Si `proyecto.json` o `estudio/*.json` cambian por fuera (por ejemplo, desde la línea de comandos), la app avisa y ofrece recargar, igual que hoy hace el botón «Recargar» de la línea.
5. **Sin servidor en la app.** El servicio `montaje-picos-estudio` deja de hacer falta para usar la app. El estudio web sigue disponible para quien lo quiera.
6. **El estudio web también lleva D1 y los dos temas** *(decisión de Claude: una sola base de código, un solo aspecto)*.
   - En el navegador, el tema se elige con un selector dentro de la página (Sistema / Claro / Oscuro) y se guarda en `localStorage`. En la app, con el menú «Ver › Tema».
   - Los atajos nuevos que chocan con el navegador (Ctrl+O, Ctrl+R) solo existen en la app.
7. **Primer paso, una prueba de reproducción** *(decisión de Claude)*. Reproducir vídeo desde un protocolo propio con peticiones `Range` es un punto delicado de WebKitGTK/GStreamer. El plan empieza con una prueba que reproduce un proxy, salta (seek) y precarga en un segundo `<video>`, como hace la línea de tiempo, y lee el audio con `fetch` para WebAudio, como hace la pestaña Música.
   - Si `montaje://` falla, el plan B aceptado es un **servidor HTTP mínimo en Rust**, en la propia app: solo en 127.0.0.1, puerto aleatorio, clave de acceso en la URL y sin Python. Sirve solo los medios.

## 6. Diseño visual: D1 «Rejilla» (decidido)

Se eligió tras comparar cuatro direcciones (A Cuaderno de campo, B Cuarto oscuro, C Consola de emisión, D Instrumento) y tres variaciones de D. Las maquetas aprobadas están en `.superpowers/brainstorm/209730-1796586782/content/estetica-temas.html`.

### Estructura de la ventana

- **Barra superior**, opaca, con un hilo de 1 px debajo: el título del proyecto (grotesca, negrita) y las pestañas. La activa es un bloque de tinta con texto claro, sin números ni subrayado de color. A la derecha, el estado («guardado 20:41») en mono.
- **Columna izquierda** (220 px):
  - un **contador** grande en mono con cifras de ancho fijo (`3:12` en ~52 px y los decimales `.4` en el acento);
  - debajo, «de 6:31.6 · día 2 · toma 9 de 19»;
  - después, la lista de segmentos, separados por hilos de 1 px, con nombre, canción y duración. El activo se marca con «▸» en el acento.
- **Visor central** con los controles debajo: ← / **Reproducir** (el único botón relleno, en el acento) / → y el dato de la toma en mono.
- **Línea de tiempo** a todo el ancho, abajo.
- **Este marco (columna izquierda con contador y lista de segmentos, visor central) es solo de la pestaña Línea de tiempo.** Lo decidió Arturo. Escenas, Frases, Fotos y Música conservan su disposición actual, incluido el selector de segmento de la cabecera, con los tokens y las letras de D1. La barra superior es común a todas.

### Tokens

| Token | Claro | Oscuro |
|---|---|---|
| fondo | `#eeefec` | `#151617` |
| papel / tarjeta | `#f7f7f5` | `#1e1f21` |
| tinta / texto | `#16181a` | `#ecebe7` |
| suave | `#5d6164` | `#9a9d9f` |
| hilo | tinta al 14 % | texto al 12 % |
| hilo fuerte | tinta al 85 % | texto al 55 % |
| borde (línea de tiempo) | `#d6d7d3` | `#34363a` |
| botón | `#e9eae6` | `#26282b` |
| acento | `#ff4f00` | `#ff5a1a` |
| vídeo (pista V1) | `#18191b` | `#0c0c0d` |
| segmento / tono 0 (pizarra) | `#4b6f8f` | `#6f97bd` |
| segmento / tono 1 (salvia) | `#5f7d5a` | `#86a97f` |
| segmento / tono 2 (malva) | `#8f5d70` | `#b88399` |
| voces | `#c08a2e` | `#d9a441` |
| onda | `#3f5f7c` | `#8fb0cf` |
| compás | tinta al 10 % | texto al 10 % |
| cabezal | = acento | = acento |

### Letra

- Interfaz: **Nimbus Sans** (grotesca), con Liberation Sans de reserva.
- Datos, tiempos y nombres de archivo: **JetBrains Mono**, con cifras de ancho fijo.
- Dos familias con contraste real de tamaño y peso. Nada por debajo de 11 px. Etiquetas en minúscula o en frase, nunca en mayúsculas espaciadas.

### Reglas (de la investigación: Impeccable, Taste Skill, Teenage Engineering)

- Interfaz neutra al 90–95 %. **Un solo acento**, que no pasa del ~3 % de la pantalla: cabezal, botón de reproducir, decimales del contador, curva de volumen y anillo de foco.
- Hilos de 1 px para estructurar (cerrar filas, separar zonas), nunca como decoración.
- **Sin bordes de color de acento** en tarjetas ni elementos: lo pidió Arturo expresamente. Estado y selección se muestran con fondo (elegido = fondo verde suave, como hoy), con «▸» o con la luz sobre la toma activa.
- Escala de espaciado de 4 px. Una sola curvatura de esquina: «casi rectas», 2 px.
- Foco visible: anillo de 2 px en el acento.
- Animaciones breves y sobrias, sin rebotes. Con «reducir movimiento» del sistema, nada se anima.
- Filas «etiqueta → valor», al estilo de una hoja de especificaciones, donde haya datos.
- Miniaturas **en color**: hacen falta para elegir tomas.

### Línea de tiempo

Es **la del estudio actual tal cual**: el código de `pintarPista`, `dibujarOndaLinea`, `moverCabezalLinea`, la precarga de vídeos y el resto, y el bloque CSS «la línea de tiempo, a lo editor» de `estudio.css`. **Solo cambian los colores**, mediante las variables de la tabla. Ese bloque CSS ya está hecho a base de variables, salvo unos pocos colores fijos (`#2a2a2e` de los bloques, `#000` de los cortes), que pasan también a tokens.

### Temas

- Claro y oscuro, intercambiables en caliente, desde el menú «Ver › Tema: Sistema / Claro / Oscuro».
- Por defecto se sigue `prefers-color-scheme`, es decir, el ajuste de Ubuntu.
- La elección se recuerda entre sesiones.

## 7. Comportamiento

- **Atajos:** los de hoy (espacio, ← → 5 s, Ctrl+S guardar), y además:
  - Ctrl+O abrir proyecto;
  - Ctrl+1…5 cambiar de pestaña;
  - Ctrl+R recargar del disco;
  - F11 pantalla completa.
  No se activan mientras se escribe en un campo.
- **Cambios sin guardar:** igual que hoy, se pregunta al cambiar de pestaña o de segmento. Al cerrar la ventana con cambios pendientes, un diálogo nativo ofrece guardar, descartar o cancelar.
- **Errores del motor:** se muestran donde hoy, en las listas de errores y avisos. Si el proceso `rpc` cae, una barra avisa y se reintenta. Nunca se pierde lo que hay en pantalla.

## 8. Empaquetado

- Un `.deb` con el binario, el icono, la entrada `.desktop` (categoría AudioVideo/Video) y las fuentes.
- La app localiza el montador:
  - en `~/Vídeos/montador` por defecto;
  - o en la ruta que se configure en «Preferencias», guardada en `~/.config/montador/ajustes.json`.
- Si no encuentra el venv o `bin/montador`, lo dice claramente al abrir un proyecto.

## 9. Pruebas

- **Python:** siguen todas las pruebas del motor. Se añaden pruebas de `montador rpc`: cada operación devuelve lo mismo que su ruta HTTP, y se prueban los errores y el cierre limpio.
- **Interfaz:** siguen `test_estudio_js`. La capa de transporte se prueba en sus dos modos.
- **Rust:**
  - pruebas del protocolo `montaje://`: Range y 206/416, rechazo de `..`, de rutas absolutas y de travesía, y que solo sirva las cuatro carpetas;
  - pruebas del ciclo de vida del proceso `rpc`.
- **Humo:** abrir el proyecto Picos de Europa ’26, recorrer las cinco pestañas, reproducir la línea de tiempo y cambiar de tema.

## 10. Queda a criterio de quien construya

- Cómo estructurar el crate de Rust y los comandos de Tauri.
- El formato exacto de los mensajes de `montador rpc` (id, operación, argumentos; respuesta u error).
- El icono: sobrio, en la línea de D1.
- Cómo vigilar cambios en el disco.
- La pantalla de inicio sin proyecto.
- El orden de los menús y el texto de los diálogos, siguiendo las reglas de redacción de §6: concreto y sin frases de marketing.

## 11. Después de v1 (no se construye ahora)

- Lanzar `montar --baja` y `final --confirmado` desde la app, con progreso. El «sí, renderiza» seguiría siendo explícito.
- Panel de ajustes de apariencia (densidad, letra) como el de las maquetas, si Arturo lo echa de menos.
- Pasar la línea de tiempo a pintado nativo si WebKitGTK no da la fluidez necesaria.
