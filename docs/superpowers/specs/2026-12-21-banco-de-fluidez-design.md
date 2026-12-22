# Banco de pruebas de fluidez: un montaje paralelo que acumula efectos

Fecha: 2026-12-21. Estado: Arturo lo pidió en paralelo a los efectos («diseña un montaje paralelo que acumule dichos efectos
para comprobar si es un factor limitante o podemos mantenerlos y añadir más»). Las decisiones marcadas **Decisión** las
tomé sin él; son provisionales.

## Intención

La prioridad de la edición es la fluidez: la Línea de tiempo debe reproducirse sin parpadeos, cortes ni saltos, también en
un portátil modesto. Los efectos nuevos (sonido ambiente, zoom, fundidos de imagen) se aproximan en el reproductor de
la Línea (`transform`, `opacity`, un segundo audio). Hay que **medir** si eso cuesta fluidez y **cuánto margen queda**
antes de añadir más cosas (herramientas nuevas, más efectos), en vez de suponerlo.

## Qué se mide (la reproducción en vivo de la Línea, no el render)

Dentro de la página, mientras la Línea reproduce el montaje de prueba de principio a fin:
- **Intervalo entre fotogramas presentados:** `requestVideoFrameCallback` del `<video>` delante (p50, p95, p99, máximo y
  cuántos superan 1,5× y 2× el nominal de 25 fps = 40 ms).
- **Fotogramas perdidos:** `getVideoPlaybackQuality()` (`droppedVideoFrames` / `totalVideoFrames`) por `<video>`.
- **Latencia de cada cruce de clip:** desde que el entrante recibe `play()` hasta que presenta su primer fotograma y pasa
  delante (la maquinaria de `L.cambio` de `pintarLinea`). Cuántos pasan de 80 ms y de 120 ms.
- **Jitter de `requestAnimationFrame`** (ms entre rAF) y **tareas largas** (`PerformanceObserver` de `longtask`, >50 ms):
  lo que el JS le quita al hilo principal.
- **Deriva audio/vídeo:** diferencia entre `#lin-audio.currentTime` (música) y el tiempo de la Línea, y entre el `<video>` y
  su tiempo esperado; máximo y p95 (el umbral audible está en ~40 ms).
- **Del sistema, desde fuera:** CPU del proceso web de la app (`WebKitWebProcess`) y del proceso GPU, muestreado cada 500 ms
  con `ps`/`/proc`; memoria residente.

## Aceptación (umbrales provisionales)

La reproducción se considera fluida si, en el nivel probado y con el límite de CPU «portátil modesto»:
- p99 del intervalo entre fotogramas ≤ 60 ms y ≤ 0,5 % de intervalos > 80 ms;
- fotogramas perdidos ≤ 0,5 %;
- ningún cruce de clip > 120 ms y p95 de cruces ≤ 80 ms;
- ninguna tarea larga > 100 ms (y < 5 de > 50 ms por minuto);
- deriva audio/vídeo máxima ≤ 80 ms y p95 ≤ 40 ms;
- CPU del proceso web ≤ 70 % de un núcleo de media (margen para tener la ventana abierta con otras cosas).

El **margen** de un efecto = cuánto sube cada métrica respecto a la línea base (N0). Un efecto «cabe» si su coste
marginal es < 10 % del presupuesto en cada métrica; si la suma de todos pasa el umbral, se mide cuántos clips con efecto
simultáneos soporta antes de pasarlo (curva de saturación).

## El montaje paralelo («Banco de fluidez»)

Un **proyecto de prueba generado**, copia de datos de una copia del proyecto real (nunca del original), con **un
segmento de clips de 60 s por nivel**, todos con el mismo material y la misma música para que la comparación sea justa:

| Nivel | Qué acumula |
|---|---|
| N0 | Línea base: cortes normales (clips de 3–6 s), sin efectos, sonido como hoy. |
| N1 | Solo **fundidos de imagen** (entrada y salida de 0,5 s en todos los clips). |
| N2 | Solo **zoom** (acercar/alejar 8 % alternando) en todos los clips. |
| N3 | Solo **sonido ambiente** en todos los clips (segundo audio sonando bajo la música). |
| N4 | **Todo a la vez** en todos los clips (fundidos + zoom + ambiente). |
| N5 | N4 con **cortes densos**: clips de 1 s (el peor caso de cruces por minuto). |
| N6 | N5 con la **interfaz cargada**: onda de música a máximo zoom, cajón de material abierto, inspector con un clip elegido, panel de Claude visible. |
| F0–F1 | Un segmento de **fotos** (60 s): sin efecto (como hoy) y con zoom + fundidos explícitos. |

**Decisión:** 60 s por nivel y un solo clip de cada vez en pantalla (no hay superposición de vídeos en el montaje, así que
«acumular» es acumular tipos de efecto y densidad de cortes, no capas de vídeo). **Decisión:** el material son los
proxies que ya existen de la copia (426×240); además se repite el N4 con **proxies de 540p** si existen, para ver el
efecto del tamaño del vídeo.

El banco se **genera con una orden** (`montador banco crear [--desde COPIA] [--niveles N0,N4,…]`) que escribe un proyecto
nuevo en una carpeta que se le da (por defecto en el scratchpad o `~/Vídeos/Montajes-prueba/`), con `proyecto.json`,
`estudio/<nivel>.json` (los trozos con los campos de efecto puestos por nivel) y la música de la copia, y **no toca**
el proyecto de origen. Los niveles con efectos exigen que los campos de efecto existan (rama `efectos`); mientras tanto
se pueden generar N0 y la parte de cortes densos y de interfaz cargada de N5/N6 **sin** efectos, que ya da una línea base
y un techo de saturación sin efectos.

## Cómo se ejecuta

- **Modo banco de la página** (`?banco=1` o la variable `MONTADOR_BANCO` en la app): pestaña Línea, reproduce cada
  segmento de nivel de principio a fin, uno tras otro, con 5 s de calentamiento descartados, y guarda un JSON por pasada.
  Sin interfaz para el usuario normal; no afecta a la app salvo con el flag. **Decisión:** los resultados los guarda una
  op nueva `banco_guardar` en `<proyecto>/.cache/banco/<fecha>-<nivel>.json`.
- **Ejecutor externo** (`tools/banco/ejecutar.sh` o una orden `montador banco ejecutar`): arranca la app (o el estudio
  en un navegador) con el banco, limita la CPU con `systemd-run --user --scope -p CPUQuota=200%` para emular un portátil
  modesto (y una pasada sin límite), muestrea CPU/memoria del proceso web, espera el JSON y genera un **informe** en
  Markdown con la tabla de métricas por nivel, el margen de cada efecto y el veredicto contra los umbrales.
- **Dónde:** la app real (`cargo tauri dev` con `MONTADOR_PROYECTO` en la copia, o la instalada). En un entorno
  sin pantalla los `<video>` de WebKitGTK no se ven y no sirve: hace falta la sesión gráfica de Arturo. La app abre una
  ventana durante ~10 minutos; se avisa antes de lanzarla.

## Qué decide el resultado

- Si todos los niveles pasan: los efectos se quedan tal cual y hay margen para más (se dice cuánto: la curva de saturación).
- Si un efecto es el limitante: se evalúa su alternativa (aplicarlo solo al pausar o al parar, pre-renderizar los proxies con
  el efecto incluido, bajar su resolución en la vista previa) y se repite el nivel.
- Si es la densidad de cortes o la interfaz cargada: se decide qué se simplifica durante la reproducción (p. ej. pausar
  repintados de onda y cajón mientras reproduce).

## No objetivos
- Medir el render de ffmpeg (tiene su propio informe de tiempos).
- Pruebas automáticas en CI: el banco necesita pantalla y un humano que lo lance.

## Anti-objetivos
- Tocar el proyecto real o sus originales.
- Que el modo banco añada trabajo cuando no está activo.
