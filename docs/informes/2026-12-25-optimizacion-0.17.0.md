# Optimización: 0.16.0 frente a 0.17.0 (25-12-2026)

Medido con el portátil enchufado sobre una copia de Picos de Europa (119 clips y fotos en la Línea). Mediana, salvo que se diga otra cosa.

## Lo que ha cambiado

| Qué | 0.16.0 | 0.17.0 | Cómo |
|---|---|---|---|
| Primera carga de la Línea al abrir un proyecto, en el motor | 2204 ms | 84 ms | La sonoridad de la música y las proporciones de las fotos se guardan en `~/.cache/montador/medidas.json` |
| Una edición (zoom, color), en el motor | 81–83 ms | 52–59 ms | Las duraciones de los compases se calculan una vez por rejilla |
| Repintar la pista con sus ondas, en la página | 40 ms | 15 ms | Las miniaturas y las ondas se aprovechan si no han cambiado |
| Repintar en pausa un clip con neblina, claridad y una zona | 132 ms cada vez | 0 ms si no ha cambiado nada | Se guarda la última imagen corregida |
| Neblina, claridad y resplandor en la imagen en pausa | 100 % | 72–87 % | Mismo resultado punto por punto (diferencia máxima, 0) |
| Primera escena en la app, desde que se lanza | 1,60–1,69 s | 1,42–1,56 s | El motor arranca a la vez que la ventana, no cuando la página lo pide |

La página se midió en Chromium, con el estudio web y el mismo guion en las dos versiones (mediana de nueve). El arranque, en la app: dos y tres
veces. Elegir un clip cuesta lo mismo que antes (20 y 19 ms). La primera vez que se abre un proyecto hay que medirlo y tarda como siempre (2,7 s).

De paso se ha arreglado un fallo: si otro programa tenía llena la tarjeta NVIDIA, transcribir podía dar error en lugar de seguir con el procesador.

## Reproducción

Sin límite de procesador, 25 s por nivel, una pasada de cada versión. El camino de la reproducción no se ha tocado: las diferencias son el ruido
de una pasada a otra.

| Métrica | Umbral | N0 0.16 / 0.17 | N5 0.16 / 0.17 | N8 0.16 / 0.17 |
|---|---|---|---|---|
| Entre fotogramas, p99 (ms) | 60 | 59 / 63 | 70 / 67 | 74 / 71 |
| Más de 80 ms (%) | 0,5 | 0 / 0 | 0,48 / 0,16 | 0,80 / 0,16 |
| Corte, p95 (ms) | 80 | 1 / 1 | 35 / 7 | 35 / 36 |
| Deriva del vídeo, p95 (ms) | 40 | 76 / 77 | 64 / 49 | 44 / 46 |
| CPU del proceso web (%) | 70 | 58 / 62 | 78 / 82 | 81 / 82 |

- **Enchufado, los tirones casi desaparecen**: de más de 80 ms había del 5 al 6 % con batería en N5 y N8; ahora, menos del 1 %.
- La deriva es sobre todo la del primer clip tras pulsar reproducir: va unos 80 ms por detrás de la música hasta el corte siguiente. No afecta a las
  voces, que suenan desde su propio clip. Corregirla pide saltar o cambiar el ritmo del vídeo a media toma, que se ve más que el retraso.

## Lo que se ha medido y se queda como está

- **Copias corregidas**: 1,7–2,3 s cada una. Hacer dos a la vez ahorra un 22 % en total, pero retrasa la del clip que se está mirando.
- **Memoria** al reproducir: unos 870 MB la app entera.
- **Disco**: las copias (2 GB) y las piezas (10 GB) ya tienen tope.

## Pendiente de decidir: exportar con la gráfica

En 4K, 75 fotogramas:

| Codificador | Tiempo | Tasa | SSIM |
|---|---|---|---|
| Procesador, el actual (x264 «faster») | 19,9 s | 48 Mb/s | 0,9866 |
| Gráfica Intel, calidad 28 | 5,1–6,4 s | 43 Mb/s | 0,9814 |
| Gráfica Intel, calidad 24 | 5,5 s | 74 Mb/s | 0,9887 |

Solo admite calidad constante: la tasa no tiene techo, y con ese pico una tele puede atascarse al leerlo de un USB. Codificar es solo una parte de la
exportación, así que el ahorro total sería menor. No admite HEVC, o sea que no sirve para 10 bits.
