# Fluidez con la voz en off (24 de diciembre de 2026)

Banco N9 (58 clips de ~1 s con texto y subtítulos) con diez voces en off de 4 s repartidas en un minuto. Portátil enchufado, límite de dos
núcleos, rondas de 40 s alternando con la 0.8.0 instalada, que no toca la voz. Medias; menos es mejor.

| Métrica | 0.8.0 | Nueva, sin voz | Nueva, con voz |
|---|---|---|---|
| Intervalo entre fotogramas, p99 (ms) | 111 | 115 | 124 |
| Intervalos de más de 80 ms (%) | 5,1 | 5,4 | 6,4 |
| Cambio de clip, p95 (ms) | 133 | 148 | 130 |
| Deriva del vídeo, p95 (ms) | 47 | 48 | 53 |
| CPU del proceso web (% de un núcleo) | 82 | 83 | 85 |

(«Sin voz» son tres rondas de una tanda anterior del mismo día; el cambio de clip baila entre 107 y 167 ms de una ronda a otra en las tres.)

Dos cosas que frenaban y cómo se evitan en `narracion.js`:

- **Encender el audio en el mismo instante que un corte** retrasaba ~100 ms el clip que entraba (deriva p95 de 100 ms). La copia que suena lleva
  medio segundo de silencio delante y se pone en marcha antes; al acabar sigue un cuarto de segundo, callada.
- **Buscar la siguiente voz justo al parar la anterior** dejaba la página unos 200 ms sin pintar. Se busca 0,6 s después. Por separado, parar
  y buscar no cuestan nada.
