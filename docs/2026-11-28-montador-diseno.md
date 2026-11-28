# Montador: proceso y herramientas para montajes de viaje

## Para qué
Arturo quiere repetir con cualquier material lo que hicimos con Suiza '26 sin volver a construirlo cada vez. Él pasa una o varias carpetas con vídeos, fotos y audio. Claude:
1. lo ordena, lo revisa y lo cataloga;
2. hace con él una lluvia de ideas sobre el hilo narrativo;
3. le propone en una página interactiva qué escenas, frases, fotos y música entran;
4. se encarga de toda la parte técnica, trabajando en baja resolución hasta que Arturo da el visto bueno.

En Suiza aprendimos que corregir después de ver el render cuesta rondas enteras, y que decidir antes de montar con el selector funciona. Esto convierte ese aprendizaje en el camino por defecto.

## Piezas
1. **Skill `montaje-video`**, en `~/.claude/skills/montaje-video/`. Describe el proceso por fases, los puntos de control con Arturo y las reglas. No lleva código.
2. **Caja de herramientas `montador`**, en `/home/arturojc/Vídeos/montador/`. Es un CLI de Python con su repositorio git, generalizado a partir de las herramientas de Suiza. La skill lo usa igual en cada montaje.

## Fases del proceso (la skill)
| Fase | Qué hace Claude | Punto de control con Arturo |
|---|---|---|
| 0. Entrada | `montador nuevo "<Proyecto>" <carpeta>...` crea el proyecto sin mover ni copiar los originales: solo los referencia. | Confirma qué carpetas y qué música hay disponibles. |
| 1. Catálogo | `montador catalogar`: metadatos, fecha y hora real (EXIF, nombre o metadatos de cámara), orden cronológico y agrupación por días, proxies ligeros, hojas de contacto, transcripción de las voces y análisis de la música (pulsos, compás, energía, estribillo). Después Claude **mira las hojas** y escribe la descripción de cada vídeo, los momentos destacados, la calidad y los problemas. | Le enseña un resumen del catálogo (días, horas de material, lo destacado) y le avisa de lo raro: duplicados o vídeos sin fecha. |
| 2. Hilo narrativo | Lluvia de ideas en conversación, una pregunta cada vez: de qué va el vídeo, para quién es, cuánto dura, en qué partes se divide y qué tono tiene. El resultado es `proyecto.json`: los segmentos en orden, cada uno con su tipo, el material que le toca, la canción y la duración objetivo. | Arturo aprueba la estructura. |
| 3. Propuesta | `montador proponer` llena el estudio con la propuesta automática. `montador estudio` abre la página interactiva. | Arturo elige y ajusta en el estudio y dice «listo». |
| 4. Montaje en baja | `montador montar --baja`: cada segmento a 540p, más el montaje entero a 540p. Hojas de contacto por segmento. | Arturo revisa los segmentos. Se itera en el estudio. |
| 5. Final | Solo con un «sí, renderiza» explícito: `montador final`. Genera el 1080p, la versión de móvil y el proyecto de Shotcut en `Vídeos/Montajes/<Proyecto>/`, con nombres «<Título> vN». | — |

## El estudio (página interactiva)
Es el selector de Suiza ampliado. Es una página local servida solo en 127.0.0.1, con un servidor de la librería estándar y los proxies con Range. Tiene una pestaña por tipo de decisión:
- **Escenas:** por segmento, igual que el selector actual. Hay trozos propuestos que se eligen, se descartan o se ajustan, con anclas (estribillo o final), «con voz» y «añadir trozo». El contador muestra lo que falta o sobra frente a la duración del tramo de música.
- **Frases:** las frases destacadas que salen de la transcripción, con su texto, para escucharlas, quedárselas o descartarlas, ajustar su inicio y su fin y asignarlas a un segmento. Van al mismo modelo que «con voz».
- **Fotos:** las fotos del segmento de fotos, para elegirlas, reordenarlas arrastrando y marcar la de cierre.
- **Música:** por segmento, la canción (de las carpetas de música que indique Arturo) y su tramo. Se elige en una forma de onda con la curva de energía, los compases y el estribillo marcado, y se escucha el tramo.

Las elecciones se guardan en el proyecto, en `estudio/<segmento>.json` y `estudio/musica.json`. Van versionadas en git.

## Tipos de segmento
- **`clips`:** tomas de vídeo sobre un tramo de canción, cortadas al compás, con las voces con la música bajada 14 dB, fundido de entrada de 0,4 s y fundido de salida de 3 s, y limitador a −2 dBFS. También el realce de luz opcional por toma (`realce_cara` / `corregir_luz`). Es la lógica de `seleccion`, `elecciones` y `render` de Suiza.
- **`fotos`:** fotos sobre un tramo de canción, N compases cada una (2 por defecto). Llevan un zoom lento subpíxel, sin temblor, y la última se mantiene ~12 s.
- **Transición entre segmentos:** un fundido a negro corto, de 0,5 s, por defecto. Se puede configurar en `proyecto.json` (`corte` o `fundido`).

## Estructura de un proyecto
```
<carpeta del viaje>/montaje/        (o la que diga Arturo)
  proyecto.json     título, carpetas de origen, carpetas de música, segmentos
  catalogo.json     un registro por fichero: tipo, fecha, día, duración, descripción, momentos, calidad, proxy, hoja
  musica.json       análisis de cada canción
  estudio/          lo que decide Arturo
  edl/              EDL por segmento (generados)
  proxies/  hojas/  previas/        (generados, fuera de git)
```
El estado vive en ficheros: cualquier sesión de Claude puede retomar un montaje leyendo `proyecto.json`.

## Objetivos
- Funciona con cualquier mezcla de material: vídeos de GoPro o del móvil, fotos con o sin EXIF, audios sueltos y varias carpetas.
- Todo se hace en baja resolución hasta el final. El render completo en alta solo se hace con un visto bueno explícito.
- Las versiones van numeradas: «<Título> vN». Nunca se sobrescribe una salida y nunca se usa «(anterior)».
- Lo que Arturo decide en el estudio llega tal cual al montaje. Si no cabe, se avisa y se para, sin rellenar ni recortar en silencio.

## Fuera de alcance
- El estilo de escritorio de Ubuntu de Suiza: compositor, capturas, cámara y automatización de X.
- Migrar Suiza '26 al montador. Suiza se queda como está.
- Procesar en la nube, publicar o subir nada.
- Editar color de forma avanzada, más allá del realce y la corrección de luz que ya existen.

## Lo que sería un fracaso
- Tocar los originales: moverlos, renombrarlos o borrarlos.
- Gastar una hora de render en alta antes de que Arturo haya visto el contenido en baja.
- Que la propuesta no sirva para decidir: por ejemplo, sin vídeo que se pueda ver o sin forma de escuchar la música.
- Que cada montaje nuevo obligue a tocar código.

## Restricciones
- No se instala nada sin permiso de Arturo. El montador necesita ffmpeg/ffprobe (ya instalados), numpy y faster_whisper. El plan lo resuelve reutilizando un venv que ya los tenga (el de `Suiza '26/Montaje/.venv`) o creando uno propio. Crear uno propio requiere pedir permiso, porque descarga paquetes.
- El modelo de whisper es el que haya en la caché (`small`). No se descarga uno mayor sin permiso.
- Privacidad: el servidor escucha solo en 127.0.0.1, los proxies no salen del ordenador y no se escribe ningún dato personal en los ficheros versionados.
- Los commits van en español, con el trailer de coautoría que toque.
- La interfaz y los mensajes van en español.

## Enfoques considerados
- **A. Caja de herramientas general + skill (elegido por Arturo).** Costará más ahora, pero cada montaje arranca sin tocar código.
- **B. Solo la skill, copiando y adaptando las herramientas de Suiza en cada montaje.** Es rápido hoy, pero frágil, y cada montaje empieza adaptando código.

## Decisiones mías (Arturo puede corregirlas)
- **Ubicación:** la caja de herramientas va en `Vídeos/montador/` y el proyecto de cada montaje en `<carpeta del viaje>/montaje/`.
- **Descripciones:** las escribe Claude mirando las hojas de contacto. El código solo extrae los datos objetivos.
- **Frases destacadas:** la propuesta inicial sale de la transcripción, puntuando la longitud, la confianza y si hay risas o exclamaciones. Arturo las filtra en el estudio.
- **Música:** las carpetas de música las indica Arturo en la fase 0 y nada se descarga. La propuesta de canción por segmento la hace Claude según la energía y el tono que se hable en la fase 2.
- **Transición por defecto:** un fundido a negro de 0,5 s.
- **Salida:** «<Título> vN.mp4», la previsualización a 540p, la versión de móvil (720p, ~3,5 Mbps) y «<Título> vN.mlt» en `Vídeos/Montajes/<Proyecto>/`.

## Lo que queda al constructor
- Cómo se divide el código en módulos y cómo se generalizan las funciones de Suiza.
- La maquetación de las pestañas nuevas del estudio.
- El formato exacto de los JSON, siempre que cubran los campos de arriba.
- Los tests:
  - unitarios de la lógica pura;
  - de extremo a extremo, con un mini proyecto sintético de pocos segundos generado con ffmpeg.
- **Prueba de la skill** (writing-skills): primero un escenario base sin la skill, y después con ella, sobre una carpeta de ejemplo, para comprobar que el agente sigue las fases y no renderiza en alta antes de tiempo.

## Precisiones tras la revisión del constructor (decisiones mías)
1. **Git por proyecto.**
   - `montador nuevo` hace `git init` en `<viaje>/montaje/`. Es un repositorio local, sin remoto.
   - Se versionan `proyecto.json`, `catalogo.json`, `musica.json`, `estudio/` y `edl/`. Proxies, hojas, previas y audio quedan en `.gitignore`.
   - No se guarda la posición GPS: no hace falta para montar.
   - La caja `montador/` tiene su propio repositorio.
2. **Corregir la rejilla y el estribillo sin tocar código.**
   - `musica.json` tiene, por canción, campos editables: `bpm_forzado`, `fase_s`, `estribillo_s` y `revisar`.
   - En la pestaña Música, Arturo puede marcar el estribillo pulsando en la forma de onda y escuchar el tramo con un clic de metrónomo superpuesto.
   - Claude cambia esos campos con `montador musica ajustar <cancion> --bpm/--fase/--estribillo`, nunca editando código.
   - Si la confianza es baja, se avisa a Arturo para que lo compruebe de oído.
3. **Reglas a mano de Suiza.** No se trasladan. La propuesta automática es simple:
   - orden cronológico;
   - duración de cada toma según la energía de la canción (1 compás en partes intensas, 2 en las tranquilas);
   - como mucho 2 usos por clip;
   - las voces de las frases elegidas.

   Lo demás lo decide Arturo en el estudio. En `proyecto.json` solo queda, por segmento, `excluidos`, una lista de ficheros.
4. **Unión de segmentos.**
   - Cada canción hace su fundido de salida de 3 s dentro de su segmento. Después hay 0,5 s de fundido a negro y en silencio, y empieza el siguiente segmento.
   - El vídeo «<Título> vN» es la sucesión de los segmentos, sin cabecera ni rótulo final por defecto. En `proyecto.json` se pueden añadir `titulo_inicial` y `rotulo_final`, que por defecto están vacíos.
5. **Relojes de las cámaras.**
   - `proyecto.json` lleva un desfase por carpeta o cámara (`desfase_h`) y la hora de cambio de día (`corte_dia`, por defecto 06:00).
   - En la fase 0, `montador catalogar` detecta los desajustes probables: fechas UTC frente a locales, o días con material de dos cámaras separado por horas exactas. Los propone y Claude se los confirma a Arturo antes de agrupar por días.
6. **Entorno.**
   - Se usa el venv de Suiza (`Suiza '26/Montaje/.venv`), que ya tiene numpy y faster_whisper, a través de una variable `MONTADOR_PYTHON`.
   - Se evita Pillow: las hojas de contacto y los proxies se hacen con ffmpeg.
   - Crear un venv propio solo se hace con el permiso de Arturo.
   - El idioma de la transcripción va en `proyecto.json` (`idioma`, por defecto `es`).
