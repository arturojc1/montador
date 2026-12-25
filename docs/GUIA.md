# Guía del montador

Esta guía explica cómo pedirle a Claude un montaje de vídeo y cómo usar el estudio para retocarlo. No hace falta
saber programar: Claude lanza los comandos y tú decides.

## Cómo pedir un montaje

Dile a Claude algo como:

> Haz un montaje del viaje a Suiza con estas carpetas: `~/Vídeos/Suiza '26/GoPro` y `~/Vídeos/Suiza '26/Móvil`.
> La música está en `~/Música/Viaje`.

Conviene decirle también:
- el **título** del vídeo (será el nombre de los ficheros);
- qué **canciones** te gustan para cada parte, si ya lo sabes;
- si algún aparato tenía la **hora mal** (por ejemplo, «la GoPro iba una hora atrasada»). Si no lo sabes, Claude te
  lo preguntará al ver desajustes entre cámaras.

Tus ficheros originales **nunca se tocan**: no se mueven, no se renombran y no se borran. Todo lo que se genera va a
una carpeta nueva, `montaje/`, **en la carpeta del viaje** (por ejemplo `~/Vídeos/Suiza '26/montaje/`): Claude la crea
ahí aunque el material esté repartido en varias subcarpetas (o donde tú le digas).

## Las fases

### 1. Entrada
Claude crea el proyecto (`montaje/proyecto.json`, en la carpeta del viaje) con el título, las carpetas de material y
las de música. No instala ni descarga nada sin preguntarte.

### 2. Catálogo
Se repasa todo el material: vídeos, fotos y audio. De cada fichero se saca la fecha, el día del viaje (el día
empieza a las 06:00, así que lo de las 2 de la madrugada cuenta como el día anterior) y la duración. Se hacen copias
ligeras para verlas rápido y «hojas de contacto» (unas cuantas imágenes de cada vídeo en una sola foto).

Claude mira esas hojas y escribe una descripción corta de cada vídeo y foto. Si hay voces, se transcriben en tu
ordenador (nada sale a internet) y se proponen las frases más interesantes.

Si algo no cuadra (una cámara con la fecha equivocada, un fichero roto), Claude te lo dice.

### 3. Hilo narrativo
Antes de montar nada, Claude te propone cómo contar la historia: en qué partes (segmentos) dividir el vídeo, por
ejemplo «Día 1», «Día 2» y «Fotos», con qué canción va cada parte y cuánto debe durar. Aquí es donde más cuenta tu
opinión: cámbialo todo lo que quieras.

Las canciones se analizan para encontrar el ritmo (los compases) y el estribillo, de modo que los cortes caigan a
tiempo con la música. Claude no puede oír la música: si el ritmo detectado es dudoso, te pedirá que lo compruebes
escuchando el metrónomo.

### 4. Propuesta en el estudio
Claude hace una primera propuesta de cada segmento (qué trozos de vídeo, qué fotos y qué tramo de la canción) y te
abre el **estudio**, una página en tu navegador donde lo revisas y lo cambias a tu gusto. Ver más abajo.

### 5. Montaje en baja
Con lo que hayas guardado en el estudio, se monta una versión en **baja resolución** (540p) para verla rápido. Va a
`montaje/previas/«<Título> vN (baja).mp4»`. Puedes volver al estudio, cambiar cosas y pedir otra versión en baja
tantas veces como quieras; solo se rehacen los segmentos que han cambiado.

Ojo: el vídeo 540p de **cada segmento** termina con la transición ya horneada (el fundido a negro y el negro
posterior, o nada si la transición es «corte»), porque así se une luego sin recodificar. Para ver cómo queda el
montaje con sus transiciones, mira el **montaje completo** en baja.

### 6. Final
**Nada se renderiza en alta resolución sin que tú lo digas expresamente** (por ejemplo, «sí, renderiza la final»).
Esto vale para cualquier perfil (1080p o 4K) y para cualquier alcance (todo el montaje, un segmento o un tramo):
cada exportación necesita su propio «sí».

Cuando das el visto bueno, se crea en `Vídeos/Montajes/<Título>/`. Sin más indicaciones, es lo de siempre:
- `<Título> vN.mp4`: el vídeo final en 1080p;
- `<Título> vN (previsualización 540p).mp4`;
- `<Título> vN (móvil).mp4`: más ligero, para enviar;
- `<Título> vN.mlt`: el proyecto para abrirlo y retocarlo en Shotcut.

Cada vez que se rehace la final se crea una **versión nueva** (v1, v2, v3…). Las anteriores nunca se sobrescriben
ni se borran.

#### Opciones de exportación
Se piden a Claude («renderiza en 4K», «exporta solo el día 1») o desde la app. La orden es
`montador final --confirmado` más estas opciones:

| Opción | Qué hace |
|---|---|
| `--perfil 4k`, `1080` o `sonido` | El alto del máster (por defecto, 1080) o solo el sonido, sin imagen. |
| `--segmento ID` | Exporta solo ese segmento. |
| `--desde S --hasta S` | Exporta un tramo, en segundos de la Línea (el tiempo del montaje unido). Van juntas y no se combinan con `--segmento`. |
| `--extras a,b,…` | Qué salidas se hacen además del máster. Valen `copia1080`, `capitulos`, `miniaturas`, `movil`, `previa`, `mlt` y `subtitulos`. `--extras ""` no hace ninguna. |
| `--volumen normal`, `youtube` o `tv` | A qué volumen sale: como en la mezcla (lo de siempre), a −14 LUFS o a −23 LUFS. |
| `--formato horizontal`, `vertical` o `cuadrado` | La forma del cuadro: 16:9 (lo de siempre), 9:16 o 1:1. |
| `--bits 8` o `10` | Los bits por color: 8 en H.264 (lo de siempre) o 10 en HEVC. |
| `--progreso` | Una línea JSON por evento; la usa la app. |

Valores por defecto de los extras:
- Sin `--perfil` ni `--extras`: previsualización 540p, móvil y `.mlt` (lo de siempre).
- Con `--perfil 4k` y sin `--extras`: copia 1080p, capítulos y miniaturas.
- Con `--perfil sonido`: ninguno; valen `capitulos` y `subtitulos`, los demás necesitan la imagen y no se hacen.
- Si pasas `--extras`, sustituye a esos valores por defecto.

Salidas nuevas:
- `<Título> vN.mp4` es siempre el máster del perfil elegido (2160p con `--perfil 4k`);
- `<Título> vN.m4a`: solo el sonido, con `--perfil sonido`. Sale de los segmentos de la versión en baja, que suenan igual, así que
  tarda poco si ya la has hecho;
- `<Título> vN (1080p).mp4`: copia del máster a 1080p (con el perfil 1080 se ignora);
- `<Título> vN – capítulos.txt`: los capítulos con su tiempo;
- `<Título> vN.srt`: los subtítulos en un fichero aparte (YouTube y muchas teles lo leen si está junto al vídeo);
- `<Título> vN – miniatura 1.jpg` a `4.jpg`: cuatro fotogramas de 1280×720.

**El volumen.** Al acabar, la app dice cómo ha quedado el sonido: el volumen medio (en LUFS, como lo miden YouTube y las televisiones) y el
pico. YouTube baja lo que pasa de −14 LUFS y no sube lo que no llega, así que un vídeo a −16 se oye algo más flojo que los demás. En
**Volumen** puedes pedir que se ajuste; solo se rehace el sonido, la imagen no se toca y el pico se queda por debajo de −1 dB.

**Vertical y cuadrado.** Para el móvil y las historias. Cada clip se vuelve a encuadrar desde el original, así que no pierde calidad: se ve
la misma altura de imagen que en horizontal y se cortan los lados, por el centro si no dices otra cosa (ver «Encuadre»). Los vídeos
grabados en vertical llenan el cuadro y las fotos van enteras sobre un fondo borroso. El fichero se llama «<Título> vN – vertical.mp4» y no
hay proyecto de Shotcut.

**Color de 10 bits.** Los cielos y los degradados salen sin escalones; se nota sobre todo si grabas en logarítmico o en HDR. Tarda más
que en 8. Lo leen las teles y los móviles de los últimos años y YouTube; si algún aparato no lo abre, usa 8 bits. La copia de 1080p, la del
móvil y la previa van siempre en 8 bits, y los clips con viñeta, grano, cámara lenta en «Mezcla», zoom o encuadre en movimiento
pasan por 8 bits en ese paso.

En una exportación parcial el nombre lleva el segmento o el tramo («<Título> vN – Día 1.mp4», «<Título> vN – tramo
1m05-2m10.mp4»). Los capítulos solo se hacen con todo el montaje; en un parcial se ignoran y se avisa.

**Se hace por piezas.** Cada clip y cada foto es una pieza que se guarda en el proyecto (`.cache/piezas`, hasta 10 GB: se borran solas las
que hace más que no se usan). Si paras una exportación o se corta, la siguiente sigue donde iba; si cambias un clip, solo se rehace el suyo
(y el que se funde con él); y un tramo solo renderiza los clips que caen dentro.

**Cuánto tarda:** el 4K tarda unas 2 veces más que el 1080p (3-4 si no codifica la gráfica), y un montaje largo puede ser cuestión de horas. **Enchufa el
portátil**: con la batería el procesador va mucho más despacio (si lo olvidas, el registro de la exportación lo dice). Los originales de 4K o más
los lee la tarjeta gráfica, si sabe hacerlo sin cambiar ni un píxel, y en 4K de 8 bits también codifica: tarda la mitad, y se queda en cada
clip con la mejor calidad que puede leer una tele desde un USB. (`MONTADOR_SIN_GRAFICA=1` lo deja todo al procesador.) Las piezas se unen sin recodificar, así que no hace falta mucha memoria, pero sí disco libre (un 4K ocupa unos 30 MB por
segundo de vídeo mientras se hace). Si falta espacio, se para antes de empezar. Si a un clip le falta memoria, se repite en dos pasos, que gastan menos; si aun así no llega, la exportación se detiene con un aviso
(prueba con 1080p o cierra otras aplicaciones). Tras un primer render, la app
estima el tiempo con lo que tardó el anterior de cada perfil (solo cuenta el render del máster, y solo si en
ese render no se reutilizó nada de una vez anterior).

**Por la línea de órdenes** no hay tope de memoria (la app sí lo pone). Al lanzar `final` a mano, y sobre todo un
4K, hazlo así, con un tope de en torno al 60 % de tu RAM:

```
systemd-run --user --scope -p MemoryMax=<~60 % de la RAM> -p MemorySwapMax=0 -p OOMPolicy=continue \
  nice -n 10 /home/arturojc/Vídeos/montador/bin/montador final --confirmado …
```

## El estudio

Para abrir el estudio, **pídeselo a Claude** («ábreme el estudio») y abre en el navegador la dirección que te
indique (normalmente `http://127.0.0.1:8766`). Solo se ve desde tu ordenador. (Si alguna vez lo quieres abrir tú
desde una terminal, dentro de la carpeta `montaje/`, la orden completa es
`/home/arturojc/Vídeos/montador/bin/montador estudio`.)

En la Línea puedes **plegar** el inspector, la línea de tiempo y el chat con las flechas que hay en sus bordes, o con Ctrl+Alt+I,
Ctrl+Alt+L y Ctrl+Alt+C, para dejar más sitio al vídeo. Ctrl+Alt+V deja solo el visor, y otra vez lo devuelve todo.

Los botones que se entienden solos llevan solo su símbolo (papelera: quitar; ×: cerrar; ojo: ver qué entra; cuatro flechas: colocar en
el visor; varita: automático; cuentagotas: elegir un color de la imagen). Al pasar el ratón por encima sale su nombre y qué hace.

Arriba están las pestañas y un selector con el segmento que estás editando.

### Escenas
La lista de trozos de vídeo del segmento. Cada trozo tiene una barra para elegir dónde empieza y dónde acaba
(se puede ampliar con el zoom), y botones para reproducirlo en bucle.

- **Elegido / Propuesto / Descartado:** solo entran en el vídeo los *elegidos*. Los propuestos son sugerencias;
  los descartados se pueden ocultar.
- **Anclas:** marca un trozo como el del *estribillo* (empezará justo cuando entra el estribillo) o como el *final*
  (cerrará el segmento).
- **+ Trozo:** para meter un vídeo del segmento que no estaba en la propuesta.
- **El contador** de arriba suma lo elegido y lo compara con el tramo de música: «Faltan X s» (hay que elegir más),
  «Sobran X s» (se recortarán los trozos más largos, o hay que quitar alguno) o «Cuadra con el tramo». Los trozos se
  ajustan solos a compases enteros. El botón **↔** de al lado hace que sea la música la que se alargue o se acorte hasta lo elegido.

### Frases
Las frases dichas en los vídeos. Puedes escucharlas, **elegirlas** o **descartarlas**, ajustar
dónde empiezan y acaban, y con **«Llevar a escena»** añadir el trozo de vídeo con esa frase a
Escenas. En el montaje, la música baja mientras suena la frase para que se entienda.

### Fotos
Para los segmentos de fotos. Arriba están las **elegidas**, en orden (arrástralas o usa sus
flechas para cambiarlo; los demás botones la giran, la ponen de cierre o la quitan); abajo, las demás (un clic las añade). La foto **«de cierre»** va siempre la última y se queda en pantalla unos 12 s.
Puedes cambiar cuántos compases dura cada foto. El contador dice si **caben** en el tramo de música o cuántas
**sobran** (las que no caben se marcan); el botón **↔** ajusta la música a las fotos.

### Música
Eliges la canción del segmento y, **arrastrando** sobre el dibujo de la canción, el tramo que suena (se ajusta solo
a los compases). Puedes **escuchar el tramo**, o escucharlo **con metrónomo** para comprobar que el ritmo está bien.
Con **Mayúsculas + clic** marcas dónde empieza el estribillo (vale para todos los segmentos con esa canción).
Si sale el aviso **«Revisar»**, el ritmo detectado es dudoso: escúchalo con el metrónomo y díselo a Claude.

**Que dure lo que tú quieras.** En **Dura** escribes cuánto tiene que durar («1:30» o «90») y la canción se alarga o se acorta por
compases enteros, saltando por donde menos se nota; el dibujo enseña cada salto con un arco. **A los clips** (o **A las fotos**) la deja en
lo que pide lo que has elegido, y la **×** vuelve al tramo entero. En la Línea se hace lo mismo arrastrando el borde derecho de la música.
Si avisa de que puede notarse el salto, escúchalo: a veces basta con un compás más o menos.

### Material
El botón **Material** de la barra de la Línea abre una franja con los vídeos grabados del segmento que suena, uno por ficha y en
orden de grabación, con su miniatura, la hora, la duración y una raya con sus fragmentos: verde, *elegido* (está en el montaje);
amarillo, *propuesto*; gris, *descartado*. La ✓ marca los que ya están en el montaje, y arriba puedes ver **Todos**, los **Sin usar** o
los que están **En el montaje**. La **lupa** busca en el nombre, en lo que se ve (la descripción, los momentos y las etiquetas del catálogo) y
en lo que se dice, sin que importen las tildes: el vídeo se abre en el momento encontrado y, si lo arrastras a la Línea, entra desde ahí.

Un clic en una ficha pone el vídeo en el visor, con una **barra debajo** que lo enseña entero:

- **Arrastra las asas** para elegir dónde empieza y dónde acaba el fragmento (o usa ← →, con Mayús de segundo en segundo). Se guarda
  al soltar; Esc cancela.
- **«Añadir al montaje»** lo mete en la Línea.
- A la izquierda, el inspector lista los **fragmentos** de ese vídeo. Elige uno para cambiarle el estado (*Elegido*, *Propuesto* o
  *Descartado*), su **Sonido** (*Mudo*, *Ambiente* o *Voz*), su **Sitio** (en su hora o detrás de otro) y una **Nota**. El **+** marca otro trozo del mismo vídeo.
- La **×** vuelve a la línea de tiempo.

También se puede arrastrar:

- **Insertar:** arrastra una ficha a un hueco entre dos clips (la línea blanca marca el sitio). Si el vídeo tiene un fragmento
  propuesto, se elige y se mueve ahí; si no, se crea uno nuevo de 2 compases desde el principio de su primera parte sin usar.
- **Sustituir:** suelta la ficha sobre un clip. El clip viejo pasa a propuesto y lo nuevo hereda su sitio y su duración.
- **Alternativas:** con un clip elegido, **«Probar en su lugar»** reproduce el vídeo en bucle, lo que dura el clip y con su música.
  Nada cambia hasta pulsar **«Usar en su lugar»**; la **×**, Esc o mover el cabezal lo dejan.
- Insertar hace sobrar material y el motor acorta otros clips: el aviso sale en la barra de estado. Todo se deshace con ↶.

### El sonido, el zoom y los fundidos
Al elegir un clip en la Línea, el inspector tiene una sección **Efectos** (con varios elegidos, se aplican a todos; con
clips y fotos a la vez, son dos cambios y hay que deshacer dos veces).

- **Sonido del clip:** *Mudo* (solo la música), *Ambiente* (se oye el sonido del vídeo durante todo el clip, por debajo
  de la música y sin bajarla) o *Voz* (como «Con voz»: se oye la frase y la música baja). Las fotos no tienen sonido.
  La apertura suena siempre entera: ahí no se elige. En ambiente solo cuenta su **nivel** (−30 a 0 dB respecto a la música, −12 por defecto) y entra y sale con 0,2 s de
  fundido (menos en clips muy cortos); el volumen, la música bajo el clip y los fundidos de sonido son de la voz y no
  se usan.
- **Zoom:** *Acercar* o *Alejar*, poco a poco durante todo el clip; la **cantidad** (2 a 20 %, 8 por defecto) es cuánto
  crece la imagen. Las fotos sin zoom propio tienen el zoom lento de siempre (**Predeterminado**); *Ninguno* las deja
  quietas.
- **Entra desde negro** y **Sale a negro:** fundidos de imagen de 0 a 1 s. No cambian la duración de nada.

La Línea lo enseña aproximado, reproduciendo y también en pausa (la imagen del punto donde está el cabezal); el montaje
en baja es la referencia. Por la línea de órdenes: `trozo sonido`, `trozo zoom`, `trozo fundido-imagen`, `foto zoom` y
`foto fundido-imagen` (ver el README).

### Transiciones
Lo normal entre dos clips es el corte. En **Efectos**, **Transición** cambia cómo se pasa del anterior a este, y **Dura** dice cuánto
(hasta 1 s):

- **Disolver:** uno se funde con el otro.
- **Barrido** (izquierda o derecha): el nuevo descubre al viejo con un borde suave. **Empuje** (izquierda, derecha o arriba): lo saca del cuadro.
- **Zoom**, **Círculo que se abre**, **Desenfoque**, **Destello blanco** y **Pasar por negro**.

En la pista se ve como una rampa al principio del clip. Nada cambia de sitio ni de duración: el anterior sigue un poco más por debajo
mientras entra el nuevo; si su vídeo ya no tiene más, se queda en el último fotograma. Entre clips se prepara por detrás, como el color.
Es solo de imagen (el sonido lleva sus fundidos), no pasa de un segmento a otro y sustituye al fundido desde negro del mismo clip. Las
fotos no tienen el barrido, el círculo ni el desenfoque. Por la línea de órdenes: `trozo fundido-imagen REF --transicion zoom`.

### Elegir varios
Ctrl + clic añade o quita un clip y Mayús + clic elige hasta él. **Ctrl+A** elige todo el segmento (otra vez, toda la línea), igual que el
doble clic en su nombre: lo que cambies en el inspector, como el aspecto de color, se aplica a todos de una vez.

### Guardar un fotograma
La **cámara** de debajo del visor (o Ctrl+Alt+F) guarda la imagen del cabezal en 4K en `Vídeos/Montajes/<Título>/Fotogramas/`, tal como
saldrá en el vídeo, con su color y sus textos. Sale del original, así que tarda unos segundos; puedes seguir editando. Por la línea de
órdenes: `montador fotograma S`, con el segundo de la Línea.

### Marcadores
La tecla **M** pone una marca de color en el cabezal, parado o mientras se reproduce, para acordarte de algo: «aquí el título», «buscar
otra toma». El botón de la bandera, al lado de Material, abre la lista: ahí escribes la nota, cambias el color (clic en el círculo),
saltas a cada una y las quitas. **Ctrl+↑** y **Ctrl+↓** van a la anterior y a la siguiente. Van con su clip o su foto aunque los muevas o
los recortes, y no salen en el vídeo. Claude las ve: puedes pedirle «haz lo que dicen los marcadores».

### Versiones del montaje
El botón de las capas, junto a ↶ ↷, guarda el montaje con un nombre para probar otra cosa sin miedo. Con **Volver** queda como estaba
en esa versión; si lo que tenías no estaba guardado, se guarda solo antes. También se deshace con ↶. Guarda los clips, las fotos, la
música, los textos y las correcciones de cada segmento; no copia los vídeos, así que casi no ocupa. No tiene que ver con los vídeos
exportados, que siguen llamándose «Título vN». Por la línea de órdenes: `version lista`, `version guardar`, `version volver`.

### Volumen con puntos
En la Línea, la música y los clips que suenan llevan encima la **línea de volumen**. Arrástrala para subir o bajar todo; un clic en ella
pone un punto, que se arrastra (con Mayúsculas, más fino) y se quita con doble clic. Arriba son 6 dB más; abajo del todo, silencio.

### Velocidad: cámara rápida y lenta
En **Efectos**, **Velocidad** va de 0,25× (cuatro veces más lento) a 8×. El clip sigue durando lo mismo en el montaje y enseña
menos o más trozo de vídeo; los que llevan voz conservan la frase entera y lo que cambia es su duración. El nombre del clip lleva
delante su velocidad («2× GX011137»). En cámara lenta, si el vídeo no tiene fotogramas de sobra, los que faltan se inventan al
seguir el movimiento entre los dos vecinos (**Cámara lenta**: *Fluida*). Si algo se deforma (agua, ramas, ruedas, algo que cruza muy
deprisa), *Mezcla* funde los vecinos: menos nítida, sin deformar. La voz cambia de ritmo, no de tono.

**Ritmo** hace que la velocidad cambie dentro del clip: *Acelera*, *Frena*, *Lento en medio* o *Rápido en medio*, con su cantidad. El
clip dura lo mismo y enseña el mismo trozo de vídeo. También puedes **Congelar** la imagen (donde esté el cabezal, y el rato que digas),
ponerlo **Marcha atrás** o de **Ida y vuelta**; el sonido ambiente sigue hacia delante. Nada de esto vale para los clips con voz.

### Imagen dentro de imagen
En **Imagen dentro de imagen** (solo en los clips) eliges otro vídeo o una foto del proyecto y sale en pequeño encima: su sitio, su
tamaño, su forma, el borde blanco, desde qué segundo se enseña y cuánto rato se ve. Va sin sonido y sin las correcciones de color del
clip; el color de todo el montaje sí le llega. Al reproducir se ve cuando la copia está lista; si el clip lleva zoom, el recuadro crece con él.

### Encuadre
En **Encuadre** eliges qué parte de la imagen se ve: **Ampliar** (hasta 4 veces), moverla en **Horizontal** y **Vertical**, y **Enderezar** el
horizonte. Con **Colocar en el visor** la arrastras directamente y la rueda la amplía. Si el vídeo no llena el cuadro (los grabados en
vertical, por ejemplo), **Fondo** deja las franjas negras, las rellena con la propia imagen borrosa o amplía hasta que no haya huecos.

- **Ir a otro encuadre** mueve la imagen despacio de un sitio a otro mientras dura el clip: ajusta cómo está **Al empezar** y **Al acabar**.
- **Seguir algo** hace que la imagen vaya detrás de una persona o de lo que marques: pulsa y márcalo en el visor. Si no estaba ampliada, la amplía
  un poco para tener por dónde moverse. Al exportar en vertical, el corte también va detrás. Si lo pierde de vista, te dice en qué momento, y
  desde ahí se queda quieta.
- **Ver el corte vertical** oscurece lo que se perdería al exportar en vertical, también al reproducir, y **Hacia dónde** elige el lado.

Ampliar mucho se ve blando aquí porque se trabaja con una copia pequeña; al exportar se usa el original.

### Voz en off
Elige un clip o una foto y abre **Voz en off**. Pon el cabezal donde quieras empezar a hablar y pulsa **Grabar**: hay una cuenta atrás de
tres segundos, la línea se reproduce y se graba el micrófono que tengas elegido en el sistema. **Terminar** (o pausar la línea) la guarda
y la deja en su sitio; **Cancelar** o Esc la tira. Mientras grabas el montaje está callado; marca **Oír el montaje** solo si llevas
auriculares, o la música se colará en la grabación.

También puedes traer un audio que ya tengas con **Añadir un audio…**. La voz sale en la pista de voces, empieza con ese clip, se mueve
con él y puede seguir sobre los siguientes, hasta que acabe el segmento. Debajo se ajusta cuándo empieza, qué parte se oye, el volumen,
cuánto baja la música y **Limpiar la voz**. Suena igual de fuerte que las voces de los clips. Hay una por clip, y las grabaciones se
quedan en la carpeta `narraciones` del proyecto aunque las quites del montaje.

### Texto sobre la imagen
Elige un clip o una foto y escribe en la sección **Texto** del inspector. La primera línea va más grande que las demás. Se ve mientras
escribes (con un instante de retraso) y se guarda al salir del cuadro o con Ctrl+Intro; si lo dejas vacío, se quita. Debajo eliges:

- **Estilo**: Grande (para abrir), Cine (mayúsculas separadas), Rótulo con caja y Sencillo (del tamaño de un subtítulo);
- **Sitio**, **Color del texto** y **Tamaño**;
- **Movimiento**: cómo aparece. Con un fundido (lo de siempre), subiendo, entrando de lado, creciendo despacio mientras se ve o de golpe;
- **Aparece a los** y **Se ve**: a qué segundo del clip sale y cuánto se queda. En pausa se ve entero y en su sitio.

Lo que ves en el visor es lo mismo que saldrá en el vídeo. Los clips con texto llevan una «T» delante del nombre.

### Subtítulos
La casilla **Subtítulos**, encima de la línea de tiempo, escribe sobre la imagen lo que se dice en los clips con voz, aquí y en el vídeo que
se exporte. Salen de las frases transcritas: si alguna está mal, elige el clip y corrígela en la sección **Subtítulos** del inspector. Para
tenerlos en un fichero aparte (se pueden encender y apagar al verlo), marca **Subtítulos en un fichero aparte (.srt)** al exportar; no
hace falta que la casilla esté puesta.

### Quitar los silencios
Lo que va antes de la música (el ancla **Apertura**) puede ser uno o varios trozos seguidos. Elige uno y, en la sección **Sonido** del
inspector, **Silencios** quita los ratos en que no se habla: eliges desde cuánto rato callado y pulsas la papelera. El clip queda partido en
los trozos en que se habla, uno tras otro, y se deshace de una vez. Con música no se puede: ahí los cortes van a compás.

### Afinar los cortes
Con la herramienta **Recorte** (tecla T):

- **El centro de un clip** desliza su contenido: el clip se queda donde está y con lo que dura, y enseña otra parte del vídeo.
  Mientras arrastras, el visor enseña el fotograma con el que empezaría (sin las correcciones de color, que vuelven al soltar).
- **El corte entre dos clips** se mueve de compás en compás: lo que gana uno lo pierde el otro y el resto no se mueve.
- **Los lados de un clip** lo recortan o lo alargan, como con la herramienta Selección, y lo de detrás se corre.

### Vídeo logarítmico y HDR
El vídeo logarítmico sale gris y apagado de la cámara a propósito: guarda más luces y más sombras. **Revelado (log y HDR)**, en el
inspector, lo convierte antes de cualquier corrección. Vale para el vídeo entero, no solo para ese clip.

1. Elige la **curva** con la que grabaste. El HDR de los móviles y el logarítmico de Sony se detectan solos.
2. Ajusta la **exposición** mirando la muestra: aquí se recuperan las luces que en la corrección ya estarían quemadas.
3. **Aplicar**, a ese vídeo o a todos los de la misma cámara. Montador rehace su copia de trabajo; a partir de ahí se edita igual.

**Drones y cámaras pequeñas de DJI** (Mini 5 Pro, Mini 4 Pro, Osmo…): graban en **D-Log M**, que no es el D-Log de la lista y cuya fórmula
DJI no publica. Usa su LUT oficial, «D-Log M to Rec.709», que está en [dji.com/lut](https://www.dji.com/lut); hay una para cada modelo. Es
un fichero `.cube`, que vale igual en Linux. Añádela una vez y la tendrás en todos los proyectos; cuando un vídeo de DJI venga en 10
bits, Montador la propondrá solo. Mira la muestra antes de aplicarla: si grabaste en color normal, no la necesitas. HLG se detecta solo.

Si tu cámara no está en la lista (Samsung Log, por ejemplo), descarga la LUT de conversión a Rec.709 que da el fabricante y añádela ahí
mismo como **LUT de cámara**. No uses para esto la LUT de la sección Color, que va al final. Para no perder lo que ganas al grabar así,
exporta en 10 bits.

### Corregir el color
Elige un clip o una foto (o varios) y abre la sección **Color** del inspector. En pausa, el cambio se ve al momento en el
visor; al soltar se guarda y Montador prepara por detrás una copia corregida de ese trozo («Preparando», con los que quedan;
unos segundos por clip) para que al reproducir vaya igual de fluido que siempre. Si das al play antes de que acabe, ese clip
se ve como estaba y la copia se prepara al parar.

- **Medidor:** histograma, forma de onda, RGB por separado o vectorscopio del fotograma que se ve en pausa.
- **Automático** mide la imagen y ajusta exposición, contraste y blancos. **Igualar con** acerca el color al del clip
  anterior o al siguiente. **Sin corregir** enseña el original para comparar. **Copiar** y **Pegar** llevan la corrección a
  otros clips.
- **Aspecto:** cine, cálido, frío, vivo, película, atardecer, noche o blanco y negro, con su cantidad.
- **LUT:** un aspecto en un fichero `.cube`, como los que se usan en DaVinci Resolve. «Añadir un fichero…» lo deja
  listo para todos tus proyectos; va encima de todo lo demás, con su cantidad.
- **Mis aspectos:** guarda con un nombre la corrección de un clip y úsala en otros, también en otros proyectos.
- **Exposición, contraste, luces, sombras, temperatura, tinte, saturación e intensidad.** Doble clic en cualquiera lo
  devuelve a cero.
- **Ruedas de color** para sombras, medios y luces (arrastra el punto; con Mayús, más fino) con su nivel debajo; **Curva**
  (clic añade un punto, doble clic lo quita), para todos los colores o solo para el rojo, el verde o el azul.
- **Un solo color:** elige un color (o tómalo de la imagen con el cuentagotas) y cambia su tono, su saturación o su luz sin tocar
  los demás; también puedes quitar el color a todo lo que no sea él. **Ver qué entra** enseña en el visor la parte de la imagen que
  se va a cambiar mientras la afinas. Hasta tres colores por clip.
- **Zonas:** ajusta solo una parte de la imagen, con un **círculo**, un **rectángulo** o un **degradado** (para cielos). Con **Colocar**
  la mueves, la giras y le cambias el tamaño sobre el visor; **Ver qué entra** apaga lo que queda fuera. Cada una tiene su exposición,
  contraste, luces, sombras, temperatura, tinte, saturación e intensidad, y **Al revés** ajusta lo de fuera. Hasta tres por clip o foto.
  Para que no se reconozca una cara o una matrícula, añade una con **Tapar** (o usa **Desenfocar** y **Pixelar** en cualquiera) y haz que la siga.
  **Seguir lo de dentro** hace que un círculo o un rectángulo acompañe a lo que tiene debajo: pon el cabezal donde esté bien
  colocada y púlsalo. Sigue la posición, no el tamaño ni el giro; si lo pierde de vista, te dice en qué momento.
- **Curvas por tonos:** una curva de tono, saturación o luz que recorre todos los colores, del rojo al rojo. Sube o baja el que quieras.
- **Detalle y película:** quitar neblina (el velo de los montes lejanos), claridad (relieve en los detalles), resplandor (las luces
  fuertes brillan alrededor), nitidez, reducir ruido, quitar parpadeo (los saltos de luz de los timelapses), viñeta (oscurece los bordes)
  y grano. La nitidez, el ruido, el parpadeo y el grano se ven cuando la copia está lista. El grano y el parpadeo son solo para los clips.

### Estabilizar y corregir el objetivo
En la misma parte del inspector, solo para los clips:

- **Estabilizar** suaviza el movimiento de la cámara. Recorta un poco los bordes, más cuanto más subas; entre 30 y 60 suele
  bastar. Se ve cuando la copia está lista, y al exportar esos clips tardan bastante más, porque se leen dos veces.
- **Ojo de pez** endereza las líneas curvas del gran angular de la GoPro y recorta las esquinas. Se ve al momento.

### Mejorar el sonido
Un clip con voz, en ambiente o en la apertura tiene la sección **Mejorar el sonido**: cuatro ajustes ya hechos (*Solo la voz*, *Voz clara*,
*Quitar viento*, *Ambiente limpio*) y los controles sueltos: cortar graves, zumbido eléctrico, reducir ruido, graves, medios y
agudos, suavizar las eses e igualar volumen. Se oye al reproducir, en cuanto la copia está lista. No cambia cuánto suena el
clip en el montaje: eso sigue siendo el volumen o el nivel.

**Aislar la voz.** Deja lo que se habla y baja lo demás: el viento, el agua, el tráfico, la gente de detrás. *Solo la voz* lo pone al 50 %, que deja
el fondo muy bajo y respeta las palabras; al 100 % desaparece del todo, y vale para una voz cercana: si es floja o lejana, se come sílabas. La primera vez que lo pones en un clip tarda en oírse; después, recortarlo o cambiar la
cantidad es inmediato. Quita también los aplausos, la música y las risas de lejos: no lo pongas en un clip que quieras por su ambiente. Lo hace este
ordenador, sin enviar nada. Necesita el modelo `dpdfnet8_48khz_hr.onnx` (14 MB, licencia Apache 2.0, del proyecto DPDFNet) en
`~/.local/share/montador/modelos/`; Montador no lo descarga solo, y sin él el control sale apagado.

**Bajar un trozo.** Para una tos, un golpe o una palabra que no quieres que se oiga: marca dónde empieza y dónde acaba (I y O) y pulsa
**Bajar entre marcas**. Queda en silencio; en su fila puedes dejarlo solo más bajo, ir a él o quitarlo. Va con el vídeo: sigue en su sitio
aunque muevas o recortes el clip.

El montaje aplica todas las correcciones sobre el vídeo original, no sobre la copia. Por la línea de órdenes: `trozo color`,
`foto color`, `trozo audio`, `trozo optica` y `lut` (añade ficheros `.cube`).

### Mezcla, bandas de cine y color de todo el montaje
Sin ningún clip elegido, el inspector enseña lo que es de todo el montaje:

- **Mezcla:** el nivel de la **Música**, las **Voces** (las de los clips, la apertura y la voz en off) y el **Ambiente**, de silencio a +6 dB. Se
  suma a lo que tenga cada clip. Doble clic: como sale sola. Si subes una pista, al reproducir oirás las demás más bajas; la proporción es la
  del vídeo exportado.
- **Bandas de cine:** tapa de negro arriba y abajo para que se vea a 2,39:1, 2,35:1… No salen al exportar en vertical o cuadrado.
- **Color:** un aspecto, una LUT o unos ajustes para todo el vídeo. Van encima de lo que lleve cada clip y cada foto, que no cambia: iguala
  primero los clips entre sí y pon aquí el aire general. Al cambiarlo se vuelven a preparar las copias de todos los clips; mientras tanto, lo
  que falte se reproduce sin él y en pausa se ve bien.

Por la línea de órdenes: `linea --musica -3 --voz 2`, `linea --bandas 2.39` y `trozo color montaje --look cine`.

### Guardar
Todo se guarda solo: los clics, al momento; lo que escribes, 400 ms después del último cambio, y un recorte
arrastrado, al soltarlo. Cada pestaña dice «Guardado», «Guardando…» o «No guardado: motivo». Si un guardado se
rechaza, el cambio se queda en pantalla y se reintenta con el siguiente. Cada guardado se puede deshacer y rehacer
con los botones ↶ ↷ de la Línea o con Ctrl+Z, Ctrl+Mayús+Z y Ctrl+Y. Lo guardado es lo que se usa para el montaje en baja.

### Avisos y errores
- **Avisos:** no impiden montar, pero conviene mirarlos, por ejemplo «sobra material» o «la foto de
  cierre dura poco».
- **Errores:** hay que corregirlos antes de montar, por ejemplo un trozo que corta una frase por la mitad
  o un segmento sin tramo de música. El montaje en baja también se niega y dice qué segmento hay que arreglar.
- **Un trozo que ya no se encuentra:** si añades una carpeta nueva con un fichero que se llama igual que otro que ya
  usabas (por ejemplo dos `GX010001.MP4` de dos GoPro), un trozo guardado puede dejar de saber a cuál de los dos se
  refiere. Claude te lo dirá, y se arregla en el estudio: en Escenas, vuelve a elegir ese trozo del vídeo correcto y
  guarda.

Cuando termines, díselo a Claude y montará una nueva versión en baja para que la veas.
