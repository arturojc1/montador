# Investigación: herramientas de edición y reproducción fluida para Montador

Fecha: 2026-12-21. Alcance: solo lectura de páginas web y comprobaciones de solo lectura en este equipo. No se ha instalado, descargado ni modificado nada más que este archivo.

## 0. Cómo leer este documento

**Marcas de procedencia** (para separar lo comprobado de lo opinable):

| Marca | Significa |
|---|---|
| [DOC] | Documentación oficial del fabricante del programa (Adobe, Apple, Blackmagic, Kdenlive, Shotcut, ffmpeg...). |
| [REF] | Referencia técnica pública: MDN, W3C, caniuse, Bugzilla de WebKit. Fiable en lo que dice, pero Bugzilla recoge casos, no garantías. |
| [FORO] | Foro, hilo de usuarios, respuesta de Stack Overflow. Es opinión o anécdota: sirve de pista, no de prueba. |
| [MKT] | Página comercial o blog de un proveedor: dice qué ofrece, no cómo de bien funciona. |
| [LOCAL] | Comprobado en este equipo (versiones, filtros de ffmpeg, proxies existentes, informe de parpadeo). |
| [IDEA] | Razonamiento propio a partir de lo anterior. No verificado en ninguna fuente. |

**Escalas**:

- Coste en fluidez: **nulo** (no toca la reproducción), **render** (solo al renderizar o en una tarea de fondo), **vivo** (afecta a la reproducción en el monitor).
- Esfuerzo en nuestra arquitectura: **S** (días sueltos, un módulo), **M** (una semana, varios módulos), **L** (varias semanas o requiere investigación previa).
- Toca: **motor** (Python/ffmpeg: catálogo, análisis), **render** (compilación final), **línea** (modelo y UI de la línea de tiempo), **monitor** (el `<video>` y su sincronía).

**Límites de la investigación** (honestidad):

- No he podido abrir el manual oficial actual de Resolve (uso espejos del manual 18.6 de steakunderwater.com), ni las páginas de Final Cut Pro más allá del índice; las citas de Final Cut y Premiere vienen de resúmenes de buscador de páginas oficiales de Apple y Adobe, no de la lectura completa de cada página.
- La documentación de Kdenlive dio 404 en varias rutas; lo que cito de Kdenlive viene de resultados de búsqueda con el texto de su manual.
- No he ejecutado Montador ni medido nada en él en esta sesión. Las afirmaciones sobre WebKitGTK son de Bugzilla/MDN o del informe previo de parpadeo; ninguna está medida por mí.
- Para foros de «montajes de viaje» la búsqueda devolvió casi solo páginas comerciales; no he encontrado hilos de usuarios con peticiones concretas de ese tipo de montaje. Las necesidades de viaje/familia las infiero (marcadas [IDEA]).
- No inventé funciones: donde un programa no documentaba algo que busqué (por ejemplo «slide» y «roll» en Kdenlive), lo digo.

---

## 1. Punto de partida: lo que ya sabemos de nuestra propia pila [LOCAL]

Antes de mirar fuera, tres hechos comprobados en este equipo que condicionan todo lo demás:

1. **Versiones**: WebKitGTK 2.52.6 (`libwebkit2gtk-4.1`), GStreamer 1.28.2 (`gstreamer1.0-libav`), ffmpeg 8.0.1. Todas modernas; muchos fallos de Bugzilla de 2019-2022 pueden estar ya corregidos.
2. **Los proxies normales tienen un fotograma clave cada 10 s.** Sondeé `Picos de Europa 26'/montaje/proxies/*.mp4` con `ffprobe`: 768×432, 25 fps, 2 fotogramas B, claves en 0, 10, 20, 30 s. En cambio los proxies ligeros (`montador/proxies.py`) usan `-g 12 -bf 0` (clave cada medio segundo, sin B). El código del proxy normal (`montador/catalogo.py`, línea ~550) no fija `-g` ni `-bf`. Consecuencia [IDEA, derivada de la norma general de que un seek debe decodificar desde la clave anterior]: cada seek al azar dentro de un proxy normal puede obligar a decodificar hasta 10 s de vídeo; es una causa plausible de «saltos» al cambiar de toma, sin medirla aún.
3. **El parpadeo A-B-A medido el 19-12 no lo causaba el decodificador sino la composición**: `docs/informes/2026-12-19-parpadeo.md` concluye que el pintado de la franja inferior de la línea de tiempo, en la misma capa que el vídeo, intercalaba fotogramas viejos (~10 por 40 s), y que `will-change: transform` en `.lin-pie` lo bajaba a 0-2. Un `<video>` suelto daba 0. Esa es la evidencia más valiosa del proyecto: **lo que se pinta junto al vídeo importa más que el códec**.

Filtros de ffmpeg disponibles localmente [LOCAL] (comprobado con `ffmpeg -filters`): `vidstabdetect`, `vidstabtransform`, `deshake`, `minterpolate`, `framerate`, `tmix`, `loudnorm`, `afftdn`, `arnndn`, `atempo`, `silencedetect`, `blackdetect`, `freezedetect`, `blurdetect`, `scdet`, `cropdetect`, `zoompan`, `xfade`, `eq`, `colorbalance`, `lut3d`, `subtitles`, `ass`, `drawtext`, `reverse`, `areverse`, `tpad`. Es decir, casi todo lo del catálogo se puede hacer con el ffmpeg instalado, sin dependencias nuevas. Codificadores: `libx264`, `h264_vaapi`, `prores_ks`, `mjpeg`.

---

## 2. Catálogo de herramientas y funciones

Para cada fila: qué es y qué problema resuelve a Arturo, coste en fluidez, esfuerzo, qué parte toca, y de dónde sale (con URL en la sección 6).

### 2.1 Edición de la línea de tiempo (estructura)

| # | Función | Qué es / problema que resuelve | Fluidez | Esf. | Toca | Origen |
|---|---|---|---|---|---|---|
| E1 | **Edición por ondas (ripple): borrar y cerrar hueco; recortar con ondas** | Al quitar o acortar un clip, todo lo posterior se desplaza para no dejar hueco. Hoy, según el brief, hay Recorte y Cuchilla; si quitar un clip deja huecos, es el atajo que más trabajo ahorra al reordenar escenas. | nulo | S | línea | [DOC] Premiere (herramienta Ripple Edit, tecla B); Shotcut documenta «ripple trim y ripple delete»; Kdenlive tiene herramienta ripple (según búsqueda). |
| E2 | **Cerrar huecos automático** (gap removal) | Un botón que elimina todos los huecos vacíos de una pista. | nulo | S | línea | [MKT] Clipchamp lo anuncia («gap removal»); [IDEA] trivial sobre el modelo de datos. |
| E3 | **Rodar (roll / rolling edit)** | Mueve a la vez el final de un clip y el inicio del siguiente: cambia el punto de corte sin alterar la duración total. Ideal para «mover el corte un poco antes» sin descolocar la música. | nulo | S | línea (+monitor: mostrar los dos fotogramas del corte) | [DOC] Adobe: Rolling Edit (tecla N), «mantiene la duración total». Kdenlive: no he encontrado «roll» documentado (una nota de 2021 lo listaba como futuro; no verificado si existe ahora). |
| E4 | **Deslizar el contenido (slip)** | Cambia qué parte del vídeo se ve dentro del clip sin mover el clip ni cambiar su duración. Resuelve «el clip está en su sitio pero quiero otro trozo de la toma». | nulo (el monitor solo cambia el desplazamiento inicial del `<video>`) | S-M | línea, monitor | [DOC] Adobe (Slip, tecla Y; página «perform slip edits»); Kdenlive documenta slip («recorta in y out manteniendo posición y duración»). |
| E5 | **Deslizar el clip entre vecinos (slide)** | Mueve el clip a otra posición y ajusta los bordes de los vecinos para compensar; el contenido del clip no cambia. | nulo | M | línea | [DOC] Adobe (Slide, tecla U); en las fuentes que leí, poca descripción. Kdenlive: no verificado. Menos útil que E1-E4 en montajes sobre música. |
| E6 | **Insertar vs. sobrescribir al soltar** | Modo explícito para que el cajón de material desplace (insertar) o pise (sustituir). Ya tenéis «arrastrar para insertar y sustituir»; falta, si no está, un conmutador visible y que ripple sea coherente con él. | nulo | S | línea | [DOC] Kdenlive: modos Normal, Overwrite, Insert (manual de edición). |
| E7 | **Imanes (snap) y guías** | Los bordes se pegan al cabezal, a marcas, a los compases de la música y a otros cortes. Con música por compases es lo que evita cortes «casi en el tiempo». | nulo | S | línea | [IDEA] universal en editores; no he citado una página concreta. |
| E8 | **Enlazar vídeo y audio de una toma; selección múltiple y mover grupo** | Mover/cortar un clip arrastra su sonido; seleccionar varios y mover juntos. | nulo | M | línea | [IDEA]. Premiere/Resolve lo tienen, no verifiqué la página. |
| E9 | **Bloquear / silenciar / ocultar pista** | Interruptor por pista para trabajar sin tocar lo ya cerrado, o escuchar solo voces o solo música. | nulo en bloqueo; **vivo** (leve) al silenciar si se hace con `muted` (barato) | S | línea, monitor | [IDEA]. |
| E10 | **Marcadores con color y notas; capítulos** | Marcas en la línea de tiempo («aquí empieza el día 2»); se exportan como capítulos del MP4. Sirve para navegar un montaje largo y para que el vídeo final tenga índice. | nulo | S-M | línea, render (capítulos con ffmetadata) | [DOC] Shotcut: «marcadores y rangos exportables como capítulos incrustados»; [DOC/REF] LosslessCut: segmentos, marcadores, import/export de capítulos; ffmpeg soporta metadatos de capítulo [IDEA, conocimiento general]. |
| E11 | **Copiar/pegar atributos entre clips** | Pegar volumen, zoom, fundidos de un clip a varios. | nulo | S | línea | [IDEA]. |
| E12 | **Atajos tipo J/K/L, paso por fotograma, ir al corte anterior/siguiente** | Navegación sin ratón. El brief dice que ya hay «texto/atajos»; revisar cobertura. | nulo (si el paso por fotograma usa el seek ya existente) | S | línea, monitor | [IDEA]. |

### 2.2 Tiempo: velocidad, cámara lenta, congelar

| # | Función | Qué es / problema | Fluidez | Esf. | Toca | Origen |
|---|---|---|---|---|---|---|
| T1 | **Velocidad constante** (0,5×, 2×, 4×...) | Acelerar un tramo aburrido (carretera, subida) o ralentizar un gesto. | **vivo** si se hace con `playbackRate` del `<video>`: [REF] MDN dice que el audio se silencia fuera de un rango dependiente del navegador (da el ejemplo de Firefox, 0,25-4,0; no dice nada de WebKit) y que la corrección de tono está activada por defecto. Alternativa sin riesgo: usar un **proxy pre-renderizado a esa velocidad** (ver 3.6). | M | línea, monitor, render (`setpts`/`atempo`) | [REF] MDN `playbackRate`; Shotcut y CapCut tienen velocidad/curvas. |
| T2 | **Cámara lenta suave** | Ralentizar sin aspecto «a saltos» exige sintetizar fotogramas intermedios (`minterpolate`) o mezclar (`tmix`/`framerate`). | **render** (solo cálculo pesado en una tarea de fondo; en el monitor, ralentizar el proxy sin interpolación) | M-L | motor, render | [LOCAL] filtros presentes; el coste de `minterpolate` es alto en general [IDEA, no medido]. |
| T3 | **Rampa de velocidad (speed ramp / curva)** | Cambia la velocidad dentro de una misma toma (acelerar y luego frenar). Popular en CapCut. | **vivo** (cambios continuos de `playbackRate` son lo más arriesgado para sincronía) | L | línea, monitor, render | [MKT] CapCut: curva de velocidad con presets y curva libre; [DOC] Shotcut: «speed ramping». Recomiendo **no** hacerlo en vivo (sección 5). |
| T4 | **Congelar fotograma** (freeze frame) | Una imagen fija de N segundos a partir de un instante (típico en viajes: «foto» en pleno vídeo). | nulo/render: se resuelve con una imagen extraída; en el monitor es un `<img>` o un vídeo pausado. | S-M | línea, monitor, render | [DOC] Shotcut: «freeze frames»; [IDEA] encaja con la pestaña Fotos. |
| T5 | **Inversa** | Reproducir hacia atrás. | **vivo/renderizado**: [REF] MDN: `playbackRate` negativo «no está ampliamente soportado» (Firefox y Blink con bugs abiertos); no consta WebKit. En el monitor no confiar; pre-renderizar. | M | render, motor | [REF] MDN; [LOCAL] filtros `reverse`/`areverse`. Uso en viajes: raro. |

### 2.3 Imagen: encuadre, estabilización, color, superposición

| # | Función | Qué es / problema | Fluidez | Esf. | Toca | Origen |
|---|---|---|---|---|---|---|
| I1 | **Encuadre / recorte con punto de interés (reencuadre)** | Elegir qué zona del fotograma se ve (zoom + desplazamiento). Primera versión útil: *un único recorte por clip*, el mismo mecanismo que «zoom suave» que ya está en marcha. | **nulo/vivo-leve** si se aplica como `transform: scale/translate` del `<video>` (composición, sin filtros); render con `crop/scale/zoompan`. | S-M | línea, monitor, render | [DOC] Resolve: Reframe/Smart Reframe, [MKT] CapCut Auto Reframe, Clipchamp/Filmora similares; [IDEA] para nuestro caso. |
| I2 | **Formato vertical (9:16) de exportación** | Perfil de exportación vertical con encuadre, útil para compartir en móvil. | render | M | render, línea (encuadre por clip) | [DOC] Resolve: Smart Reframe automático (Resolve 20 añadió encuadre por orador; [MKT] una comparación dice que el automático añade movimientos innecesarios, opinión de un tercero). Mejor manual con un punto fijo por clip que automático. |
| I3 | **Estabilización** | Quitar temblor de cámara en mano (GoPro, caminando). Problema muy real en vídeos de viaje. | **render**, pero cuidado: tarda y debe aplicarse también al proxy para verla. Ver 3.6. | M-L | motor (análisis de 2 pasadas `vidstabdetect`+`vidstabtransform`), render, caché | [DOC] Shotcut tiene filtro Stabilize; [REF/FORO] un hilo del foro de Shotcut indica que Stabilize desactiva el *preview scaling* en ese clip (incompatibles) [FORO]. [LOCAL] vidstab presente en ffmpeg. |
| I4 | **Enderezar horizonte / rotar** | Corregir fotos o tomas torcidas. | nulo si es `transform: rotate` (composición) | S | línea, monitor, render (`rotate`) | [IDEA]. |
| I5 | **Color básico: brillo, contraste, saturación, balance de blancos; LUT** | Arreglar tomas apagadas o con dominante; uniformar entre cámaras. Hoy fuera de alcance (color); lo incluyo por si cambia. | **vivo** si se hace con CSS `filter` sobre varios `<video>` (riesgo de capas, sección 5). **Recomendado**: aplicar en proxy pre-renderizado (3.6) y en render con `eq`/`colorbalance`/`lut3d`. | M-L | motor, render, línea | [DOC] Shotcut: Levels, 3D LUT, White Balance; [MKT] media.io/Filmora anuncian corrección automática; [LOCAL] filtros presentes. |
| I6 | **Imagen en imagen (PiP) / superponer** | Segundo vídeo pequeño encima (p. ej. mapa, cara). | **vivo** (dos `<video>` decodificando a la vez, más composición) | L | línea, monitor, render | [DOC] Kdenlive «composiciones»; [IDEA]. En viajes de Arturo es poco frecuente: bajo valor frente al riesgo. |
| I7 | **Fundido a negro / entrada-salida** | Ya en marcha. | **nulo-leve** si es una capa negra con `opacity` | — | — | Ya previsto. Mantener implementación por `opacity`, no `filter`. |
| I8 | **Detección de barras negras, fotogramas congelados, tomas borrosas** | Avisar de tomas inútiles (dedo en el objetivo, pantalla negra, foco perdido) al catalogar. | nulo (análisis fuera de línea) | S-M | motor | [LOCAL] filtros `blackdetect`, `freezedetect`, `blurdetect`; LosslessCut detecta «fotogramas negros». |

### 2.4 Sonido

| # | Función | Qué es / problema | Fluidez | Esf. | Toca | Origen |
|---|---|---|---|---|---|---|
| S1 | **Silenciar fragmentos de una toma** (rango, no el clip entero) | Quitar el ruido de viento o una conversación ajena en un tramo concreto, sin cortar la imagen. | nulo/leve (puntos de volumen precalculados; el monitor aplica ganancia, ya existe volumen por clip) | S-M | línea, render | [IDEA]; ya tenéis volumen/fundidos por clip: se trata de extenderlo a tramos. |
| S2 | **Normalizar volumen por toma** (medir loudness y fijar ganancia) | Que todas las tomas suenen parecido sin tocar cada una. Para cámaras con volúmenes dispares. | nulo (se mide en el catálogo con `loudnorm` en modo análisis; en vivo es solo una ganancia) | S-M | motor, línea, render | [DOC] Premiere: Essential Sound > Loudness > Auto-Match por tipo de audio; [LOCAL] `loudnorm`. |
| S3 | **Reducción de ruido (viento, soplido)** | Limpiar voces grabadas con ruido de fondo. | **render** (se aplica al exportar o a un proxy de audio precalculado) | M | motor, render | [LOCAL] `afftdn`, `arnndn`; [MKT] Descript Studio Sound (IA «regenerativa», autoalabada). El resultado real de los filtros ffmpeg con viento no está verificado. |
| S4 | **Ducking automático** | Ya implementado. Referencia: Premiere «Auto Ducking», genera fotogramas clave y reemplaza los anteriores al regenerar [DOC]. | nulo | — | — | Comparar parámetros (sensibilidad, reducción, duración del fundido) con los vuestros. |
| S5 | **Eliminar silencios / pausas automáticas** (voz) | Recorta las pausas largas de una voz narrada. Poco útil para vídeos de viaje con música; más útil para pestaña Frases. | nulo (análisis) | S-M | motor, línea | [MKT] Gling (silencios, tomas malas, muletillas, «revisa y decide»); [DOC/MKT] Descript; [LOCAL] `silencedetect`; LosslessCut «detecta silencio». |
| S6 | **Sincronizar con el ritmo** (cortes en el compás) | Ya hay rejilla de compases. Añadir: «ajustar cortes al compás más cercano» y «poner marcas en cada N compases». | nulo | S-M | línea, motor (detección de pulso ya existe) | [MKT] CapCut: «Auto Beats» pone marcas de ritmo en la línea de tiempo (descrito en la ficha de la app para iPad; en escritorio no verificado). |

### 2.5 Asistentes de análisis y organización

| # | Función | Qué es / problema | Fluidez | Esf. | Toca | Origen |
|---|---|---|---|---|---|---|
| A1 | **Detección de escenas** dentro de un vídeo largo | Trocear una grabación continua (p. ej. 163 s de GoPro) en tomas candidatas. Alimenta la pestaña Escenas. | nulo | S-M | motor | [LOCAL] filtro `scdet`; LosslessCut la ofrece («detecta escenas y divide»); Premiere/Resolve tienen detección de cortes (título de comparación visto en buscador, contenido no leído). |
| A2 | **Puntuar/priorizar tomas** (estrellas, favoritos, «descartar») y filtrar | Marcar rápido lo mejor. | nulo | S | línea/catálogo | [IDEA]. |
| A3 | **Subtítulos automáticos** de las voces | Ya hay Frases (voces transcritas); falta mostrarlas como subtítulo en el vídeo final. | **render** (quemar con `subtitles`/`ass`); en monitor, texto HTML (riesgo de capa, sección 5) o solo vista previa en el render 540p. | M | render, monitor | [MKT] CapCut: generación de subtítulos desde el audio; [LOCAL] filtros `subtitles`/`ass`. |
| A4 | **Edición por texto** (borrar frase en la transcripción = cortar) | Ya parcialmente cubierto por la pestaña Frases. | nulo | S-M | línea | [MKT] Descript: «editas borrando palabras en la transcripción». |
| A5 | **Aviso de clips fuera de línea / proyecto «sano»** | Antes de exportar, comprobar que están todos los medios y los proxies. | nulo | S | motor | [IDEA]. |
| A6 | **Resumen por día/lugar** (agrupar clips por fecha EXIF/metadatos) | Propuesta automática por días del viaje. | nulo | S-M | motor | [IDEA]. Puede que la «propuesta automática» ya lo haga. |

### 2.6 Títulos, capítulos y exportación

| # | Función | Qué es / problema | Fluidez | Esf. | Toca | Origen |
|---|---|---|---|---|---|---|
| X1 | **Plantillas de título** (inicio, final, rótulo de lugar) | Rótulos sencillos tipo «Picos de Europa, día 2». Fuera de alcance hoy. Si se hace: renderizar el título a un clip/PNG en el motor y tratarlo como una foto (así no hay texto vivo sobre el vídeo). | nulo si se trata como foto/clip; **vivo** (riesgo de capa) si es DOM sobre el `<video>` | M | motor, render | [MKT] Movavi (plantillas), Magix (animación de ruta); [IDEA] el truco de «título = imagen pregenerada». |
| X2 | **Exportar rango I/O** y **exportar solo el audio** | Sacar un trozo concreto o la banda sonora. | render | S | render | [IDEA]; LosslessCut exporta segmentos [DOC]. |
| X3 | **Capítulos en el MP4 final** | Índice del vídeo (ver E10). | render | S | render | [DOC] Shotcut, LosslessCut. |
| X4 | **Exportar a EDL/XML para otro editor** | Salida de emergencia hacia Kdenlive/Resolve. | nulo | M | motor | [DOC] LosslessCut exporta CSV/EDL y Gling exporta XML (plan de pago) [MKT]. Valor bajo para Arturo salvo como «salvavidas». |
| X5 | **Copia de seguridad de versiones del proyecto** | Ya tenéis «Título vN». | nulo | S | motor | Ya hecho. |

---

## 3. Cómo consiguen otros editores la reproducción fluida y qué copiar

### 3.1 Qué dicen los editores de referencia

- **DaVinci Resolve.** Tiene dos mecanismos separados. *Optimized media* (proxy interno, resolución Original/Mitad/Cuarto/Octavo/Dieciseisavo, o «elegir Resolve») y *Proxy media* (desde Resolve 17, pueden crearse fuera). Aparte, la **caché de render** en modo *Smart* («configúralo y olvídate») cachea automáticamente efectos, velocidad y clips demasiado pesados para tiempo real, empieza **en periodos de inactividad** tras un retardo configurable, y guarda los ficheros en una carpeta de trabajo que conviene tener en SSD local; en modo *User* solo cachea lo que marcas. [DOC espejo del manual 18.6: https://www.steakunderwater.com/VFXPedia/__man/Resolve18-6/DaVinciResolve18_Manual_files/part250.htm ; resumen: https://workflow.frame.io/guide/resolve-proxies]. Un hilo del foro oficial cuenta un fallo con Smart cache («Media Offline» tras la barra azul) en Resolve 19/20 beta [FORO: https://forum.blackmagicdesign.com/viewtopic.php?f=21&t=221435]: lección, la caché es un sistema con invalidaciones y hay que poder reconstruirla.
- **Final Cut Pro.** Renderiza en segundo plano; por defecto empieza **5 s después de dejar de trabajar** (ajustable o desactivable), y los proxies son ProRes 422 Proxy o HEVC; hay que volver a medios originales/optimizados antes de compartir para no exportar con calidad de proxy [DOC, vía resumen de https://support.apple.com/guide/final-cut-pro/ver68a8c250/mac y https://support.apple.com/kb/PH12702; no leí las páginas completas].
- **Premiere Pro.** Flujo de «ingesta y proxy»: copias de menor resolución creadas por Media Encoder en segundo plano; un interruptor conmuta entre proxy y completo; los proxies se guardan junto al original en carpeta `Proxies` con sufijo `_Proxy` [DOC: https://helpx.adobe.com/premiere-pro-next/organize-media/ingest-proxy-workflow/create-proxies.html]. No verifiqué su caché de «Preview files».
- **Kdenlive.** Proxies activables por proyecto, anchura por defecto 640 px, el perfil de codificación define tamaño/códec/tasa, y se sustituyen por los originales al renderizar; incluye un **test de 60 s** que mide el tiempo y tamaño de cada perfil de proxy [DOC: https://docs.kdenlive.org/en/project_and_asset_management/project_settings/proxy_settings.html]. Idea copiable: medir perfiles en la máquina de Arturo en vez de suponerlos.
- **Shotcut.** Distingue *proxy* (acelera decodificación y búsqueda) de *preview scaling* (acelera el procesado de fotogramas) [DOC: https://www.shotcut.org/features/]. En su foro: ambos deben coincidir en resolución, si no se pierde el beneficio; **desactivar el decodificador por hardware** arregló tirones a un usuario; clips con VFR sin convertir dan problemas; añadir un filtro de texto hizo que un proxy 4K se atascara; y Stabilize y un cambio a 6× desactivaron el escalado en ese clip [FORO: https://forum.shotcut.org/t/choppy-playback-even-with-proxy-and-preview-scaling-on/51102 , https://forum.shotcut.org/t/settings-preview-scaling/15650 , https://forum.shotcut.org/t/shotcut-cant-playback-video-smoothly/30812 ; todo anecdótico, resumido por el buscador].

**Patrón común**: (1) medios de edición ligeros y fáciles de buscar, (2) lo caro (efectos, velocidad, estabilizar) se **precalcula en segundo plano en inactividad** y se sustituye en el monitor, (3) el render final vuelve a los originales.

### 3.2 Proxies y niveles de calidad (copiable ya)

Ya tenéis dos niveles (768×432 normal, 426×240 ligero). Lo que he encontrado:

- **GOP**: el proxy normal tiene clave cada 10 s y B-frames [LOCAL]; el ligero, cada 12 fotogramas y sin B. En [FORO] de 2011 en las listas de WHATWG se resume: si el seek es lento porque la codificación usa intervalo largo de claves, «no codifiques con intervalo largo» (https://lists.whatwg.org/pipermail/whatwg-whatwg.org/2011-January/072044.html). Es antiguo, pero consistente con lo que hace Kdenlive/Resolve al fabricar medios de edición intra.
- **Recomendación** [IDEA, medir antes]: regenerar el proxy normal con `-g 12 -bf 0` (o `-g 25` si el tamaño crece demasiado) y comparar tamaño y latencia de seek. `-g 1` (todo intra) es el límite: seek exacto en cualquier fotograma, a costa de mucho más disco; probablemente innecesario a 768×432 y quizá razonable solo en el nivel ligero si sigue habiendo saltos. Las opciones `prores_ks` y `mjpeg` existen en el ffmpeg local, pero **no he verificado** que WebKitGTK/GStreamer reproduzca ProRes/MJPEG en MP4 o MOV con fluidez; H.264 todo-intra es el camino seguro.
- **Mismo fotograma por segundo y fps constante**: forzar `-vsync cfr`/`-r` en el proxy (el foro de Shotcut atribuye problemas al VFR) [FORO] [IDEA]: así `mediaTime`, índice de fotograma y posición de la línea de tiempo coinciden.
- **Elegir nivel por equipo**: el selector «normal/ligera» ya existe; añadir una **autodetección** (medir deriva y fotogramas perdidos los primeros 10 s y proponer bajar de nivel) [IDEA].

### 3.3 Caché de render en segundo plano («render cache»)

Qué copiar: la idea de Resolve Smart / Final Cut de **renderizar en inactividad** lo que no se puede reproducir en vivo [DOC]. Diseño propuesto para nosotros [IDEA]:

1. Cada clip de la línea de tiempo tiene una **huella** (hash) = original + in/out + velocidad + estabilizado + color + zoom no vivo.
2. Si la huella pide algo que el monitor no puede hacer en vivo (estabilizar, cámara lenta interpolada, color, velocidad rampa), el motor genera en segundo plano un **proxy específico** (ligero, GOP corto) y lo guarda como `.cache/clips/<huella>.mp4`.
3. El monitor mira si existe; si sí, lo usa en lugar del proxy normal; si no, usa el proxy sin efecto y muestra una insignia «efecto no mostrado / calculando».
4. Se dispara tras N segundos sin edición (Final Cut: 5 s por defecto) y se pausa si el usuario reproduce.
5. Límite de disco y botón «limpiar caché»; ficheros reconstruibles (lección del fallo «Media Offline» de Resolve [FORO]).

Esto da efectos sin ningún coste en el monitor en vivo, y reutiliza el motor Python/ffmpeg ya existente (la cola de compilación). Esfuerzo L la primera vez; M las siguientes funciones.

### 3.4 Precarga del siguiente clip: doble búfer de `<video>`

- No existe API nativa para decirle al navegador qué viene después: una propuesta de W3C («let the browser know what's coming next, for gapless playback») se resolvió como WONTFIX [REF: https://www.w3.org/Bugs/Public/show_bug.cgi?id=7253 ; lista de resultados del buscador].
- La técnica habitual es **dos elementos**: uno reproduce, otro precarga el siguiente, y se intercambian; es la opinión de respuestas de Stack Overflow y la guía de Microsoft para listas de reproducción [FORO/DOC: https://msdn.microsoft.com/en-us/windows/apps/hh452805]. Lo que da «gapless de verdad» es **Media Source Extensions** (recortar relleno del codificador con `appendWindow`/`timestampOffset`) [REF: https://web.dev/articles/mse-seamless-playback], descrito para audio; para vídeo no encontré una fuente que lo confirme.
- **Vosotros ya lo hacéis** (el informe de parpadeo habla de «el de detrás» y de «precarga del siguiente»). Lo útil que aporta el informe: el elemento de detrás con `display:none` no arregló nada, con `visibility:hidden` trajo de vuelta fotogramas negros en los cambios; es decir, el elemento de detrás debe seguir «visible» para la composición [LOCAL].
- Hallazgo de Bugzilla de WebKitGTK [REF: https://bugs.webkit.org/show_bug.cgi?id=234666]: «tartamudeo al hacer seek salvo si hay un segundo elemento `<video>` en la página». Es un caso concreto de 2021, no verificado en 2.52, pero encaja con tener siempre dos elementos vivos.
- **Recomendación** [IDEA]: pre-seek del siguiente a su `in` con `preload="auto"` ≥1-2 s antes del corte, esperar `canplay` / primer `requestVideoFrameCallback` del siguiente antes de intercambiar; si no está listo, **retrasar el intercambio hasta 1-2 fotogramas** y mantener el último fotograma del anterior en vez de enseñar negro.

### 3.5 Reproducción por fotogramas con `requestVideoFrameCallback` (rVFC)

- [REF: https://developer.mozilla.org/en-US/docs/Web/API/HTMLVideoElement/requestVideoFrameCallback y https://web.dev/articles/requestvideoframecallback-rvfc] Se llama cada vez que un fotograma nuevo va al compositor, a la velocidad del vídeo (no de la pantalla). Metadatos: `mediaTime` (el mejor identificador de un fotograma), `presentedFrames` (contador: un salto >1 entre dos llamadas indica fotogramas saltados), `expectedDisplayTime` frente a `now` (si son casi iguales, el fotograma ya se ve; si hay ~16 ms de diferencia a 60 Hz, vas sincronizado), `processingDuration` (tiempo de decodificación).
- Limitaciones documentadas: sin garantía estricta, puede llegar un v-sync tarde, corre en el hilo principal, y el elemento `<video>` **no garantiza seek exacto por fotograma** (web.dev remite a WebCodecs para eso).
- En WebKit/GStreamer: soporte implementado (Bugzilla 233541, «RESOLVED FIXED»); hay un fallo abierto o dudoso con elementos en pausa (283457) [REF: https://bugs.webkit.org/show_bug.cgi?id=233541, https://bugs.webkit.org/show_bug.cgi?id=283457; estado actual no confirmado]. Vuestro informe ya usa rVFC en WebKitGTK 2.52 y el `mediaTime` salía monótono, así que funciona en la práctica [LOCAL].
- **Uso recomendado**: (a) como **sensor** (ver sección 4), (b) como **reloj de fotograma** para dibujar el cabezal solo cuando cambia el fotograma, y (c) para confirmar que el elemento entrante ya presentó su primer fotograma antes de mostrarlo.

### 3.6 Scrubbing con fotogramas clave

- **`fastSeek(t)`** busca la clave más cercana (rápido, impreciso); `currentTime` es exacto pero más lento. [REF https://developer.mozilla.org/en-US/docs/Web/API/HTMLMediaElement/fastSeek]: «disponibilidad limitada»; la página que leí no dice qué navegadores lo tienen, así que **no sé si WebKitGTK lo tiene**: comprobar `'fastSeek' in video` en la app.
- Existe una propuesta antigua de dos modos (rápido para arrastrar, exacto al soltar) [REF https://www.w3.org/Bugs/Public/show_bug.cgi?id=14851].
- **Recomendación** [IDEA]: durante el arrastre, usar el **proxy ligero todo-GOP corto**, lanzar un seek solo cuando termine el anterior (`seeked`) y colapsar los intermedios; al soltar, hacer un seek exacto con el proxy normal. Con GOP de 12 fotogramas el coste de un seek exacto es pequeño.
- Bugzilla de WebKitGTK recoge cuelgues al hacer seek mientras hay otro seek en curso (194499) y a scrubbing en MSE (245852); una respuesta de mantenedor dice que el rendimiento depende mucho del decodificador de GStreamer [REF https://bugs.webkit.org/show_bug.cgi?id=194499 , https://bugs.webkit.org/show_bug.cgi?id=245852]. Casos de 2019-2022; no verificado si persisten en 2.52.

### 3.7 WebCodecs

- [REF MDN https://developer.mozilla.org/en-US/docs/Web/API/WebCodecs_API] Da control por fotograma (`VideoDecoder`, `VideoFrame`, `EncodedVideoChunk`), hace falta **desmultiplexar el MP4 por tu cuenta** (WebCodecs no lee contenedores), no tiene integración directa de audio con Web Audio (`AudioData.copyTo`), y cada decodificador tiene una cola asíncrona; `flush()` frecuente perjudica al decodificador.
- Soporte [REF https://caniuse.com/webcodecs]: Safari 26+ completo; Chrome 94+; Firefox 130+. **No lista WebKitGTK.** En Bugzilla de WebKit hay trabajo de «[GStreamer][WebCodecs] soporte de codificación y decodificación» marcado como resuelto (249972) y validación de códec en VideoDecoder (260712), pero **no he podido comprobar si está activado en el WebKitGTK 2.52.6 de Ubuntu ni si usa aceleración**. Prueba barata, sin instalar nada: en la consola de la app, `typeof VideoDecoder`.
- Ventajas teóricas: seek exacto por fotograma y reproducción sin el pipeline interno de `<video>`. Costes: reescribir la reproducción, demux en JS, sincronía de audio manual, más CPU en el hilo principal o un worker. **No lo recomiendo como base** (sección 5).

### 3.8 mpv / GStreamer incrustado frente a `<video>`

- libmpv ofrece una API de render (`mpv_render_context_create`, `mpv_render_context_render` con FBO de OpenGL); la propia documentación dice que incrustar por ventana («wid») «puede dar problemas, especialmente con toolkits de GUI» [REF: https://www.ccoderun.ca/programming/doxygen/mpv/render_8h.html y mirror de `render_gl.h`].
- Para Tauri existen plugins; el más reciente que vi declara Linux como **experimental con la incrustación en ventana sin funcionar**, y pide libmpv del sistema; otro plugin controla un proceso mpv por JSON IPC con Linux «no probado» [REF: https://docs.rs/crate/tauri-plugin-libmpv/0.3.2 , https://docs.rs/crate/tauri-plugin-mpv/0.5.1]. Un comentario de discusión menciona una ventana hija con libmpv, sin verificación en Linux [FORO: https://github.com/orgs/tauri-apps/discussions/6343].
- Además, WebKitGTK **ya usa GStreamer** por dentro; vuestro propio informe muestra que el decodificador no era el problema, sino la composición de la página [LOCAL]. Cambiar de reproductor no ataca esa causa y añade el problema de sincronizar una ventana nativa con una interfaz web.
- Sobre un pipeline GStreamer/GES propio no he leído documentación: **no verificado**.

### 3.9 Efectos: CSS/WebGL en vivo frente a pre-renderizar proxies con efectos

| Opción | Pros | Contras / evidencia | Veredicto |
|---|---|---|---|
| `transform`/`opacity` sobre el `<video>` (zoom, fundidos, rotación, encuadre) | Se resuelven en composición, sin tocar el decodificador | [LOCAL] Cualquier cosa que se repinte junto al vídeo puede alterar la capa; el informe de parpadeo muestra que hay que aislar con `will-change: transform` lo que se anima por fotograma. | **Sí**, para efectos geométricos y fundidos. |
| CSS `filter` (brillo, saturación, blur) sobre `<video>` | Fácil | [IDEA] Los filtros se calculan por fotograma y por elemento; con dos `<video>` en transición el coste se duplica; no lo he medido en WebKitGTK. Un usuario de Shotcut notó tirones al añadir un filtro al proxy [FORO]. | **No en vivo**; pre-renderizar. |
| WebGL con el vídeo como textura | Control total (LUT, color) | [IDEA] Subir cada fotograma a textura copia memoria en cada frame; rendimiento en WebKitGTK sin medir. Más complejidad y riesgo en máquinas modestas. | **No** salvo que haya evidencia medida. |
| Pre-renderizar proxy con el efecto (sección 3.3) | El monitor reproduce un MP4 normal: coste en vivo cero | Hay latencia entre editar y ver (segundos o minutos); gasta disco | **Sí**, para estabilizar, color, velocidad no trivial, subtítulos quemados. |
| Aplicar el efecto solo al render final | Cero coste de proxies | El usuario no ve el efecto en el monitor | Como estado por defecto hasta que la caché esté lista. |

---

## 4. Cómo medir cortes, saltos y deriva

Un banco de medida integrado (modo depuración, desactivado por defecto) permite comparar cualquier cambio antes/después, que es lo que faltó para el parpadeo (el informe lo midió a mano con grabación de pantalla).

1. **Fotogramas saltados por rVFC** [REF MDN/web.dev]: en cada callback comparar `presentedFrames` con el anterior; un salto >1 son fotogramas no presentados. Registrar también `mediaTime` (debe ser monótono creciente salvo seek), y `expectedDisplayTime - now` para ver si se llega un v-sync tarde.
2. **`getVideoPlaybackQuality()`** [REF MDN: «Baseline ampliamente disponible desde 2020»]: devuelve `totalVideoFrames`, y según la especificación `droppedVideoFrames`, `corruptedVideoFrames`, `totalFrameDelay`. La página que leí solo documenta `totalVideoFrames` y advierte de que incluye los descartados; **no he comprobado que WebKitGTK rellene `droppedVideoFrames` con valores reales** (en otros motores a veces vale 0). Probarlo en la app antes de fiarse.
3. **Jitter de `requestAnimationFrame`** [IDEA, método estándar]: guardar la diferencia entre llamadas consecutivas; contar las que superan 1,5× el periodo de refresco; informar de percentiles (p95/p99) y del máximo. Es un indicador de que el hilo principal se atasca (por ejemplo, mutaciones de DOM por fotograma: el informe observó ~418 mutaciones por fotograma [LOCAL]).
4. **Long Tasks**: `PerformanceLongTaskTiming` (tareas ≥50 ms) está marcado como experimental y de disponibilidad limitada en MDN; el propio resumen sugiere que Safari/WebKit probablemente no lo implementa y propone `rAF` como alternativa [REF https://developer.mozilla.org/en-US/docs/Web/API/PerformanceLongTaskTiming]. Comprobar `PerformanceObserver.supportedEntryTypes` en la app; si no, usar el jitter de rAF.
5. **Deriva audio-vídeo**: comparar el reloj maestro (música) con `video.currentTime` o `mediaTime` de rVFC. Para convertir el reloj de audio a tiempo de pantalla existe `AudioContext.getOutputTimestamp()` (`contextTime`, `performanceTime`; «Baseline desde 2021») [REF https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/getOutputTimestamp]. Si la música se reproduce con un `<audio>` o un `AudioContext` queda por decidir cuál es el maestro [no lo sé: depende de vuestro código]. Registrar la deriva en el tiempo (mediana, p95, número de correcciones). Corregir con **ajuste fino de `playbackRate`** (p. ej. ±2-3 %) antes de recurrir a un seek que se nota [IDEA, técnica habitual no verificada en una fuente]; la constante `DERIVA_VIDEO` de 0,5 s del informe parece un umbral de seek.
6. **Medición externa y detección A-B-A**: ya habéis hecho una grabación del Screencast de GNOME y un detector (`flash.py`) de fotogramas intrusos [LOCAL]. Conviene guardarlo en `tests/` o `docs/` como **prueba de regresión de fluidez** con dos escenarios (en plena toma / con cambios) y 3+ corridas, porque la medida es ruidosa (3-25 con la misma configuración).
7. **Qué registrar siempre**: versión de WebKitGTK/GStreamer, si el decodificador es hardware (VA-API) o software, nivel de proxy, carga de CPU, resolución del monitor. El foro de Shotcut y varios bugs de WebKitGTK apuntan a que **desactivar la decodificación por hardware** o, al revés, tener `gstreamer-vaapi`, cambia el resultado [FORO/REF: https://forum.shotcut.org/t/settings-preview-scaling/15650 , https://bugs.webkit.org/show_bug.cgi?id=232925]; habría que medirlo en cada equipo, no suponerlo.
8. **Variables de entorno de WebKitGTK**: Tauri documenta `WEBKIT_DISABLE_COMPOSITING_MODE=1` como último recurso y `WEBKIT_DISABLE_DMABUF_RENDERER=1` para NVIDIA, a costa de rendimiento [DOC: https://v2.tauri.app/develop/debug/linux-graphics/]; un informe de WebKit dice que sin composición acelerada el vídeo puede no actualizarse (hilo de 2021+) [REF]. No recomiendo usarlas salvo para diagnosticar.

---

## 5. Riesgos: ideas que NO conviene incluir (o no en vivo)

| Idea | Por qué pone en peligro la fluidez |
|---|---|
| **Basar la reproducción en WebCodecs** | No verificado que esté activo en WebKitGTK 2.52.6; hay que desmultiplexar a mano, sincronizar audio a mano y llevar colas de decodificador. Cambia el problema en vez de resolver el real (composición). |
| **mpv/GStreamer en ventana nativa junto al WebView** | Plugins de Tauri con Linux experimental y sin incrustación [REF]; sincronizar dos pantallas, foco, escalado HiDPI. Riesgo alto de regresiones y de depender de libmpv del sistema. |
| **CSS `filter` / WebGL por clip en vivo** (color, desenfoque, estabilización por CSS) | Se multiplican por cada `<video>` activo (hay dos en cada cambio) y pueden perturbar la capa de composición, que ya demostró ser frágil [LOCAL]. |
| **Texto o subtítulos DOM encima del vídeo, actualizados por fotograma** | El pintado cerca del vídeo provocó los A-B-A [LOCAL]. Si se necesita, capa propia aislada (`will-change`) y medir; o quemarlo en el render. |
| **Rampas de velocidad y velocidad inversa en vivo** | `playbackRate` variable rompe la sincronía con la música; negativo no es fiable [REF MDN]; el audio se silencia fuera de rango en algunos motores [REF]. |
| **PiP, varias pistas de vídeo superpuestas, transiciones cruzadas en vivo** | N `<video>` decodificando a la vez; la línea ya tiene tres pistas y dos elementos. Fuera de alcance ya declarado. |
| **Estabilización o color «en tiempo real» sin caché** | Cálculo muy pesado; solo tiene sentido con la caché de 3.3. |
| **Cámara lenta con interpolación al renderizar el monitor** | `minterpolate` es lento [IDEA]; hacerlo siempre en segundo plano y sin tocar el monitor. |
| **Aceleración por hardware activada por defecto** | Reportes mixtos (puede arreglar o provocar el tirón según máquina) [FORO/REF]; ofrecer interruptor con medida. |
| **Proxies todo-intra a 1080p** | Disco y tiempo de generación; no hay evidencia de que haga falta por encima de 768×432. |
| **Escrituras de DOM por fotograma, `will-change` en todo, capas extra** | El informe encontró ~418 mutaciones/fotograma y usó `will-change` como remedio empírico sin causa demostrada; abusar crea capas y memoria. |
| **Claude integrado editando mientras suena la línea de tiempo** | [IDEA] Reconstruir el DOM de la línea en mitad de la reproducción provoca trabajo del hilo principal; aplicar los cambios en lote, con la reproducción en pausa o con un único repintado. |
| **Análisis pesado (transcripción, detección, estabilización) durante la reproducción** | Compite por CPU con el decodificador en portátiles modestos; pausar la cola mientras se reproduce. |

---

## 6. Lista priorizada: las 10 mejores incorporaciones

Criterio: ganancia para montajes de viaje/familia, bajo riesgo para la fluidez, encaje con lo que ya hay. Todas se pueden medir con el banco del punto 4.

| # | Incorporación | Por qué | Fluidez | Esf. |
|---|---|---|---|---|
| 1 | **Banco de medida de fluidez** (rVFC `presentedFrames`/`mediaTime`, `getVideoPlaybackQuality`, jitter de rAF, deriva) + prueba de regresión A-B-A | Sin medida no se puede mejorar ni proteger lo ya arreglado; el parpadeo se midió a mano. | nulo (solo en depuración) | M |
| 2 | **Proxies con GOP corto** (`-g 12 -bf 0`, fps constante) y comprobación de claves al catalogar | El proxy normal tiene claves cada 10 s [LOCAL]; mejora seek, scrubbing y cambios de toma con coste de disco. | **mejora** la reproducción | S |
| 3 | **Ripple (borrar con cierre, recorte por ondas) + cerrar huecos + imanes a compás** | Lo que más tiempo ahorra al reordenar escenas sin romper la música. | nulo | S |
| 4 | **Rodar (roll) y deslizar contenido (slip)** | Ajustar el punto de corte y el trozo usado sin tocar la duración. | nulo | S-M |
| 5 | **Marcadores y capítulos del MP4** | Navegar montajes largos y entregar un vídeo con índice. | nulo | S-M |
| 6 | **Análisis al catalogar**: escenas (`scdet`), negros, congelados, borrosos, silencios | Menos tomas basura y troceo automático de grabaciones continuas, todo fuera de línea. | nulo | S-M |
| 7 | **Normalizar volumen por toma** (medición `loudnorm` + ganancia) y silenciar tramos | Tomas de cámaras distintas con volumen parecido; viento localizado. | nulo | S-M |
| 8 | **Encuadre por clip** (zoom/desplazamiento como `transform`) y perfil de exportación vertical | Reutiliza el mecanismo del zoom suave; útil para compartir en móvil. | nulo-leve | M |
| 9 | **Caché de render en segundo plano** (tramos con efectos pesados precalculados, huella, inactividad) | Es la puerta para estabilizar, color y velocidad sin tocar el monitor en vivo [patrón de Resolve/Final Cut]. | nulo en vivo; usa CPU en inactividad | L |
| 10 | **Estabilización con vidstab sobre la caché** (opcional por clip) | Problema real de cámara en mano; solo viable apoyada en la 9. | render | M (tras la 9) |

Otras buenas candidatas fuera del top 10: velocidad constante con proxy pre-renderizado (T1), congelar fotograma (T4), subtítulos quemados desde Frases (A3), puntuar tomas (A2), título como imagen (X1).

---

## 7. Qué no he podido verificar (resumen)

- Estado de **WebCodecs** en el WebKitGTK 2.52.6 de este equipo y si usa aceleración.
- Si WebKitGTK implementa `fastSeek`, rellena `droppedVideoFrames` y expone `longtask`.
- El rendimiento de **CSS filter / WebGL** con `<video>` en WebKitGTK (todo [IDEA]).
- Si los bugs de WebKitGTK de seek/scrubbing (194499, 234666, 245852) siguen vigentes en 2.52.
- El texto íntegro del manual oficial de Resolve actual, de las páginas de Final Cut y de la caché de «Preview files» de Premiere; slide/roll en Kdenlive.
- Peticiones reales de usuarios para montajes de viaje: no aparecieron en la búsqueda (solo páginas comerciales).
- La eficacia real de `afftdn`/`arnndn` con viento, y el coste de `minterpolate`/`vidstab` en un portátil modesto.

## 8. Fuentes

**Documentación y referencias técnicas**
- MDN `requestVideoFrameCallback`: https://developer.mozilla.org/en-US/docs/Web/API/HTMLVideoElement/requestVideoFrameCallback
- web.dev rVFC: https://web.dev/articles/requestvideoframecallback-rvfc
- MDN `getVideoPlaybackQuality`: https://developer.mozilla.org/en-US/docs/Web/API/HTMLVideoElement/getVideoPlaybackQuality
- MDN WebCodecs: https://developer.mozilla.org/en-US/docs/Web/API/WebCodecs_API ; VideoFrame: https://developer.mozilla.org/en-US/docs/Web/API/VideoFrame ; caniuse: https://caniuse.com/webcodecs
- MDN `fastSeek`: https://developer.mozilla.org/en-US/docs/Web/API/HTMLMediaElement/fastSeek ; `playbackRate`: https://developer.mozilla.org/en-US/docs/Web/API/HTMLMediaElement/playbackRate
- MDN `getOutputTimestamp`: https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/getOutputTimestamp ; Long Tasks: https://developer.mozilla.org/en-US/docs/Web/API/PerformanceLongTaskTiming
- WebKit Bugzilla: 233541 (rVFC GStreamer) https://bugs.webkit.org/show_bug.cgi?id=233541 ; 283457 https://bugs.webkit.org/show_bug.cgi?id=283457 ; 249972 (WebCodecs GStreamer) https://bugs.webkit.org/show_bug.cgi?id=249972 ; 260712 https://bugs.webkit.org/show_bug.cgi?id=260712 ; 234666 (seek stutter) https://bugs.webkit.org/show_bug.cgi?id=234666 ; 194499 https://bugs.webkit.org/show_bug.cgi?id=194499 ; 245852 https://bugs.webkit.org/show_bug.cgi?id=245852 ; 232925 https://bugs.webkit.org/show_bug.cgi?id=232925
- W3C bug 7253 (gapless) https://www.w3.org/Bugs/Public/show_bug.cgi?id=7253 ; 14851 (scrub vs seek) https://www.w3.org/Bugs/Public/show_bug.cgi?id=14851 ; hilo WHATWG 2011 https://lists.whatwg.org/pipermail/whatwg-whatwg.org/2011-January/072044.html
- web.dev MSE gapless (audio) https://web.dev/articles/mse-seamless-playback ; guía Microsoft de transición de clips https://msdn.microsoft.com/en-us/windows/apps/hh452805
- libmpv render API: https://www.ccoderun.ca/programming/doxygen/mpv/render_8h.html ; plugins Tauri: https://docs.rs/crate/tauri-plugin-libmpv/0.3.2 , https://docs.rs/crate/tauri-plugin-mpv/0.5.1 , https://github.com/orgs/tauri-apps/discussions/6343
- Tauri en Linux (gráficos): https://v2.tauri.app/develop/debug/linux-graphics/
- ffmpeg códecs (opción `-g`, `intra-refresh`): https://ffmpeg.org/ffmpeg-codecs.html

**Editores (documentación oficial)**
- Resolve (espejo del manual 18.6): https://www.steakunderwater.com/VFXPedia/__man/Resolve18-6/DaVinciResolve18_Manual_files/part250.htm ; guía Frame.io: https://workflow.frame.io/guide/resolve-proxies
- Premiere proxies: https://helpx.adobe.com/premiere-pro-next/organize-media/ingest-proxy-workflow/create-proxies.html ; slip: https://helpx.adobe.com/premiere-pro-next/edit-project/trim-clips/perform-slip-edits.html ; recortes: https://helpx.adobe.com/premiere-pro/using/trimming-clips1.chromeless.html ; auto ducking: https://helpx.adobe.com/premiere-pro/using/video/auto-ducking-video.html
- Final Cut Pro: https://support.apple.com/guide/final-cut-pro/ver68a8c250/mac , https://support.apple.com/kb/PH12702
- Kdenlive: https://docs.kdenlive.org/en/project_and_asset_management/project_settings/proxy_settings.html , https://docs.kdenlive.org/en/cutting_and_assembling/editing.html
- Shotcut: https://www.shotcut.org/features/
- LosslessCut: https://github.com/mifi/lossless-cut

**Foros, blogs y páginas comerciales (opinión o marketing)**
- Foro Shotcut: https://forum.shotcut.org/t/choppy-playback-even-with-proxy-and-preview-scaling-on/51102 , https://forum.shotcut.org/t/settings-preview-scaling/15650 , https://forum.shotcut.org/t/shotcut-cant-playback-video-smoothly/30812
- Foro Blackmagic (fallo caché Smart): https://forum.blackmagicdesign.com/viewtopic.php?f=21&t=221435
- Gling: https://www.gling.ai ; Descript: https://www.descript.com/studio-sound ; CapCut escritorio: https://www.capcut.com/tools/desktop-ai-power ; Clipchamp viaje: https://clipchamp.com/en/blog/how-to-make-travel-highlight-video ; Movavi: https://www.movavi.com/support/how-to/travel-video-maker-with-templates/ ; comparativa reframe: https://elements.tv/?p=9804

**Local ([LOCAL])**: `/home/arturojc/Vídeos/montador-banco/docs/informes/2026-12-19-parpadeo.md`, `montador/proxies.py`, `montador/catalogo.py`, proxies en `/home/arturojc/Vídeos/Picos de Europa 26'/montaje/proxies/`, `ffmpeg -filters`, `dpkg -l`.
