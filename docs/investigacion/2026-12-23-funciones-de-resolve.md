# Funciones de DaVinci Resolve y cómo llegan a Montador

Fecha: 2026-12-23. La lista sale de las páginas oficiales de Resolve 21 (enlaces al final). Las páginas dicen **qué**
hace cada función, no cómo de bien. Las marcadas [Studio] son de la versión de pago.

## La regla que manda: reproducir no puede costar más

Resolve reproduce en la GPU. Aquí la vista previa son dos `<video>` de WebKitGTK, y las medidas (`docs/informes/2026-12-22-fluidez.md`)
dicen que durante la reproducción solo se pueden tocar `transform` y `opacity`. Se probó a corregir el color en vivo con un
lienzo WebGL encima del vídeo: los fotogramas llegan **negros** salvo que se cambie el sumidero de vídeo de toda la app
(`WEBKIT_GST_DISABLE_GL_SINK`), y eso pondría en riesgo lo que ya va fluido.

Por eso las correcciones siguen el camino de la *Smart Cache* de Resolve:

- **Reproduciendo**, un clip corregido usa una copia de su proxy con la corrección ya puesta (`.cache/corregidos/`, solo el
  trozo que se usa). Cuesta lo mismo que un clip sin corregir. Un clip sin correcciones sigue como hasta ahora.
- **Ajustando**, en pausa, el fotograma se corrige al momento en la página con la misma fórmula que el motor.
- **Exportando**, el motor aplica la corrección sobre el original.

## La lista

Coste al reproducir: **ninguno** = va en la copia corregida o no toca el vídeo.
Estado: ✅ ya estaba · 🟢 hecho en esta fase · 🔜 siguiente · ⏳ después · ✖ no encaja.

### Color

| Función de Resolve | En Montador | Coste al reproducir | Estado |
|---|---|---|---|
| Exposición, contraste, saturación, temperatura, tinte | Deslizadores en «Color» | ninguno | 🟢 |
| Color Boost (sube lo poco saturado) | «Intensidad» | ninguno | 🟢 |
| Sombras y luces | Deslizadores | ninguno | 🟢 |
| Ruedas Lift / Gamma / Gain | Tres ruedas con su nivel | ninguno | 🟢 |
| Curva a medida | Curva maestra con puntos | ninguno | 🟢 |
| Balance automático | «Automático» | ninguno | 🟢 |
| Shot Match (igualar con otra toma) | «Igualar con» el clip anterior o el siguiente, o con cualquiera desde la CLI | ninguno | 🟢 |
| Galería: copiar una corrección a otros | «Copiar» y «Pegar», también a varios | ninguno | 🟢 |
| Film Look Creator [Studio], LUT creativas | Aspectos con intensidad | ninguno | 🟢 |
| Scopes: histograma, forma de onda, parade, vectorscopio | En pausa, sobre el fotograma que se ajusta | ninguno | 🟢 |
| Antes / después | «Sin corregir» | ninguno | 🟢 |
| Importar LUT `.cube` | «LUT», con cantidad; carpeta `luts/` del proyecto | ninguno | 🟢 |
| Curvas por canal | Selector de canal en «Curva» | ninguno | 🟢 |
| Curvas Hue/Sat/Lum | «Curvas por tonos» | ninguno | 🟢 |
| Viñeta y grano | «Detalle y película» | ninguno | 🟢 |
| Cualificadores HSL (tocar solo un color) | «Un solo color», con cuentagotas y «Ver qué entra» | ninguno | 🟢 |
| Power Windows (ventanas) | «Zonas»: círculo, rectángulo y degradado, hasta tres | ninguno | 🟢 |
| Seguimiento de las ventanas | «Seguir lo de dentro»: la posición, no el tamaño ni el giro | ninguno | 🟢 |
| Desenfocar o pixelar una parte (caras, matrículas) | «Tapar» en «Zonas», con el seguimiento | ninguno | 🟢 |
| Dehaze, Midtone Detail, Glow | «Quitar neblina», «Claridad» y «Resplandor» | ninguno | 🟢 |
| Gestión de color: vídeo logarítmico y HDR | «Revelado»: la curva de la cámara, o la LUT del fabricante, antes de todo lo demás | ninguno | 🟢 |
| Nodos, salida en HDR, Color Warper, ACES, RAW | Para etalonaje de cine; el material es de GoPro y móvil | — | ✖ |

### Reparación de imagen

| Función de Resolve | En Montador | Coste al reproducir | Estado |
|---|---|---|---|
| Enfoque | «Nitidez» | ninguno | 🟢 |
| Reducción de ruido [Studio] | «Reducir ruido» (`hqdn3d`) | ninguno | 🟢 |
| Estabilización | «Estabilizar» (`vidstab`, en la copia corregida) | ninguno | 🟢 |
| Corrección de lente (ojo de pez de la GoPro) | «Ojo de pez» (`lenscorrection`) | ninguno | 🟢 |
| Deflicker | «Quitar parpadeo», para timelapses | ninguno | 🟢 |
| Super Scale, borrar objetos, retoque de cara [Studio] | Piden modelos de IA que no están instalados | — | ✖ |

### Audio

| Función de Resolve | En Montador | Coste al reproducir | Estado |
|---|---|---|---|
| Volumen, fundidos, ducking, normalizar | — | ninguno | ✅ |
| Ecualizador | Graves, medios y agudos | ninguno | 🟢 |
| Corte de graves (viento, golpes) | «Cortar graves» | ninguno | 🟢 |
| Noise Reduction | «Reducir ruido» (`afftdn`) | ninguno | 🟢 |
| De-Hummer | Zumbido de 50 o 60 Hz | ninguno | 🟢 |
| Compresor | «Igualar volumen» | ninguno | 🟢 |
| De-Esser | «Suavizar eses» | ninguno | 🟢 |
| Medidor de sonoridad del montaje | LUFS y pico al exportar, y ajuste a −14 (YouTube) o −23 (televisión) | ninguno | 🟢 |
| Bajar el volumen de un trozo (automatización) | «Bajar entre marcas» (en la copia corregida) | ninguno | 🟢 |
| Mezclador: el nivel de cada pista | «Mezcla», sin nada elegido: música, voces y ambiente | ninguno | 🟢 |
| Grabar voz en off | «Voz en off»: el micrófono o un audio, y la música baja debajo | un audio más | 🟢 |
| Music Editor: ajustar la duración | «Dura»: la canción se alarga o se acorta por compases, saltando donde menos se nota | ninguno | 🟢 |
| Volumen con fotogramas clave | La línea de volumen de la música y de los clips, con puntos | ninguno | 🟢 |
| Voice Isolation, Music Remixer [Studio] | Piden un modelo de IA que habría que descargar | — | ⏳ |

### Edición

| Función de Resolve | En Montador | Coste al reproducir | Estado |
|---|---|---|---|
| Insertar, sustituir, cuchilla, recortar, deshacer | — | ninguno | ✅ |
| Dynamic Zoom | Zoom lento, y «Ir a otro encuadre» para ir de un punto a otro | ninguno | 🟢 |
| Transform: ampliar, mover, girar, fondo borroso | «Encuadre», también arrastrando en el visor | solo la posición de la imagen | 🟢 |
| Seguir algo con el encuadre (Smart Reframe [Studio]) | «Seguir algo»: hay que marcarlo una vez | solo la posición de la imagen | 🟢 |
| Roll y slip | Herramienta «Recorte»: el corte entre dos clips y el centro de un clip | ninguno | 🟢 |
| Velocidad del clip | «Velocidad», de 0,25× a 8× (en la copia corregida) | ninguno | 🟢 |
| Optical Flow / Speed Warp | «Cámara lenta: Fluida»: los fotogramas que faltan se inventan siguiendo el movimiento, en numpy (en la copia corregida) | ninguno | 🟢 |
| Rampas de velocidad | «Ritmo»: acelera, frena, lento o rápido en medio, congelar, marcha atrás e ida y vuelta (en la copia corregida) | ninguno | 🟢 |
| Títulos | Textos sobre la imagen de clips y fotos, en cuatro estilos y con movimiento (los capítulos con rótulo, en la rama `rotulos`) | una imagen ya dibujada; solo cambian su opacidad y su sitio | 🟢 |
| Transiciones | Fundido a negro y encadenado, entre clips (en la copia) y entre fotos | ninguno | 🟢 |
| Imagen dentro de imagen | Un vídeo o una foto en pequeño sobre el clip (en la copia corregida) | ninguno | 🟢 |
| Buscar en el material, también en lo que se dice (IntelliSearch [Studio]) | La lupa de Material, sobre la descripción del catálogo y la transcripción | ninguno | 🟢 |
| Corrección de grupo | Ctrl+A elige el segmento y el inspector los cambia todos | ninguno | 🟢 |
| Color de toda la línea de tiempo (Timeline node) | «Color», sin nada elegido: encima del de cada clip (en las copias) | ninguno | 🟢 |
| Quitar silencios (Silence removal [Studio]) | «Silencios», en lo que va antes de la música | ninguno | 🟢 |
| Multicámara | Exige otra pista de vídeo | alto | ⏳ |

### Entrega

| Función de Resolve | En Montador | Coste al reproducir | Estado |
|---|---|---|---|
| Perfiles, cola, capítulos | — | ninguno | ✅ |
| Subtítulos (incrustados o SRT) | Salen de la transcripción y se corrigen en el inspector | cambia el texto al cambiar de frase | 🟢 |
| Exportar en 10 bits | HEVC de 10 bits | ninguno | 🟢 |
| Vertical y cuadrado (Smart Reframe [Studio] lo hace solo) | «Formato» al exportar; el corte se elige en cada clip o sigue a algo | ninguno | 🟢 |
| Bandas de cine (Output Blanking) | «Bandas de cine», para todo el montaje | dos tiras quietas | 🟢 |
| Smart Render: reutilizar lo ya renderizado | Se exporta por piezas, una por clip: solo se rehace lo que cambia, y un tramo solo renderiza lo suyo | ninguno | 🟢 |
| Descodificar con la gráfica [Studio en Linux] | Los originales, si da exactamente la misma imagen | ninguno | 🟢 |
| Grab Still, exportar un fotograma | La cámara del visor, en 4K | ninguno | 🟢 |
| Exportar solo el audio | «Solo el sonido (.m4a)» en Exportar | ninguno | 🟢 |

## Lo que se deja fuera, y por qué

| Límite | Por qué se queda así |
|---|---|
| Transiciones entre el último clip de un segmento y el primero del siguiente | Cada segmento tiene su canción y se exporta aparte; entre ellos va el fundido a negro o el corte de todo el montaje |
| Rampas, congelar y marcha atrás en los clips con voz | Dejarían la frase descolocada de la boca |
| Escenas y Material enseñan los clips sin sus correcciones | Ahí se elige, y hace falta el clip entero; el vídeo en log sí sale revelado |
| Un clip con voz o ambiente lleva su pista de sonido al reproducir | Los mudos ya no (0.16.0). Una pista ambiente aparte, por segmento, saldría más barata con muchos clips en ambiente; con voz se perdería la sincronía con la boca |
| Aislar la voz y multicámara | Las decide Arturo: la primera descarga un modelo de IA y la segunda exige otra pista de vídeo |

## Fuentes

- [Color](https://www.blackmagicdesign.com/products/davinciresolve/color)
- [Edit](https://www.blackmagicdesign.com/products/davinciresolve/edit)
- [Cut](https://www.blackmagicdesign.com/products/davinciresolve/cut)
- [Fairlight](https://www.blackmagicdesign.com/products/davinciresolve/fairlight)
- [Studio](https://www.blackmagicdesign.com/products/davinciresolve/studio)
- [Anuncio de Resolve 21](https://www.blackmagicdesign.com/media/partial/release/20260414-01)
- La investigación anterior: `2026-12-21-herramientas-de-edicion.md`
