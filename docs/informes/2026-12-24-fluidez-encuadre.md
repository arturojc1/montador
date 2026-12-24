# Fluidez con encuadres en movimiento (24 de diciembre de 2026)

Banco N9 (58 clips de ~1 s con texto y subtítulos) con un encuadre en todos los clips: uno de cada cuatro quieto y ampliado, y los otros tres
moviéndose de un encuadre a otro (uno de ellos, además, girado). Portátil enchufado, límite de dos núcleos, cinco rondas de 20 s alternando
con la 0.9.0 instalada, que no conoce el encuadre y enseña los mismos clips sin él. Medias; menos es mejor.

| Métrica | 0.9.0, sin encuadre | 0.10.0, con encuadre |
|---|---|---|
| Intervalo entre fotogramas, p99 (ms) | 116 | 109 |
| Intervalos de más de 80 ms (%) | 6,6 | 6,3 |
| Cambio de clip, p95 (ms) | 119 | 117 |
| Tareas largas por minuto | 153 | 151 |
| Deriva del vídeo, p95 (ms) | 60 | 44 |
| CPU del proceso web (% de un núcleo) | 82 | 83 |

El encuadre no cuesta nada que se pueda medir: al reproducir solo cambia la posición de la imagen, que ya cambiaba con el zoom lento. Las
diferencias están dentro de lo que baila cada versión de una ronda a otra (p99 de 101 a 126 ms; la deriva de la 0.9.0 sube por una ronda de 93).

El revelado, el ritmo (congelar, marcha atrás) y las zonas que siguen van hechos en la copia del clip, así que al reproducir es un vídeo
como cualquier otro: no se han medido aparte.
