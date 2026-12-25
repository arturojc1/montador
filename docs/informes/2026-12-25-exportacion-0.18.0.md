# Exportación: 0.17.0 frente a 0.18.0 (25-12-2026)

Medido con el portátil enchufado (i7-10510U, gráfica Intel UHD, 16 GB) sobre una copia de Picos de Europa: originales de GoPro de 5120×3840 en HEVC, todos
con el look del montaje. El mismo tramo de 20 s (seis clips), desde cero, con el tope de memoria de 4 GB y de uno en uno.

| Tramo de 20 s | 0.17.0 | 0.18.0 | |
|---|---|---|---|
| 4K, total | 498 s | 246 s | −51 % |
| 4K, solo los clips | 337 s | unos 150 s | −55 % |
| 1080p, total | 181 s | 138 s | −24 % |
| 1080p, solo los clips | 125 s | 74 s | −41 % |
| Memoria en una pieza de 4K (sin contar la caché de ficheros) | 2,1 GB | 1,6 GB | |

En una exportación completa casi todo son clips, así que ahí se nota más que en un tramo, que además se recorta y se vuelve a codificar.

## Lo que ha cambiado

- **El 4K de 8 bits lo codifica la gráfica**, si sabe. No admite un techo de tasa (el controlador solo tiene calidad constante), y los vídeos se ven en la tele
  desde un USB: cada pieza se saca de una vez en siete calidades, que cuesta lo mismo que en una, y se queda la mejor que cabe en 40 Mb/s con 30 Mb de holgura.
  A la misma tasa (48 Mb/s, una toma): PSNR 42,1 dB frente a 42,0 de x264 «faster», y SSIM 0,9837 frente a 0,9849.
- **El original se lee con la gráfica también a 1080p y en la versión en baja**; antes, solo en 4K. También la cámara lenta, la marcha atrás y las copias finales.
- **Que la gráfica da la misma imagen se comprueba una vez por clase de vídeo**, no por cada fichero: eran unos segundos cada vez (10 con batería).
- **Las LUT van a 16 bits y no a 10**: ffmpeg no tiene cuentas rápidas para 10 y el procesador trabajaba casi el triple. Diferencia: 59 dB, puro redondeo.
  Lo aprovechan también las copias corregidas y el revelado.
- **1080p en «faster» y no en «medium»**: a la misma tasa, SSIM 0,9802 frente a 0,9815, y la mitad de trabajo al codificar.
- **Aviso en el registro si el portátil no está enchufado**: con batería el procesador bajaba de 2,8 GHz a 1,6 y, con poca carga, a 0,4.

## Un fallo arreglado

Al exportar un tramo se perdía su primer fotograma y se repetía el segundo: las marcas de tiempo de un montaje hecho de piezas caen unas milésimas antes de su
sitio, y el corte se pedía al fotograma justo. Ahora se pide medio fotograma antes. El resto del tramo estaba bien. Comparado fotograma a fotograma en 4K y en 1080p.

## Lo que se ha medido y no compensa

- **Dos piezas a la vez**: 50 s en lugar de 54, y casi el doble de memoria.
- **Codificar 1080p con la gráfica**: 15,8 s frente a 16,6. Ahí ya manda leer y corregir, no codificar.
- **Bajar la imagen de la gráfica por Vulkan**: es más rápido, pero va en paralelo con lo demás y no acorta la pieza.
- **Escalar en la gráfica**: el controlador instalado no sabe, y por Vulkan se queda sin memoria.

## Límites de este equipo

La gráfica Intel, con el controlador instalado (`intel-media-va-driver`), no codifica HEVC: los 10 bits siguen con x265, en el procesador. La NVIDIA MX250 no
codifica vídeo.
