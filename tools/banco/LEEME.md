# Banco de fluidez

Mide si los efectos (fundidos de imagen, zoom, sonido ambiente) y la interfaz cargada limitan la reproducción de la Línea de
tiempo. Diseño: `docs/superpowers/specs/2026-12-21-banco-de-fluidez-design.md`; plan:
`docs/superpowers/plans/2026-12-21-banco-de-fluidez.md`.

Tres piezas:

| Pieza | Qué hace | Dónde |
|---|---|---|
| Generador | Escribe un proyecto de prueba con un segmento de ~60 s por nivel (N0 base … N6 interfaz cargada, N7 = N0 con el color corregido, N8 = N5 con color, viñeta, grano, sonido, estabilizado y ojo de pez, N9 = N5 con texto en todos los clips y subtítulos, N10 = clips de 1 s con color y un encadenado en cada corte, F0/F1/F2 fotos: sin efectos, con zoom y fundidos, encadenadas) | `montador/banco.py`, `montador banco crear` |
| Modo banco de la página | Reproduce cada nivel de principio a fin y mide; guarda un JSON por nivel | `montador/estudio_web/banco.js`, op `banco_guardar` |
| Ejecutor e informe | Lanza la app con el banco, muestrea CPU y memoria desde fuera y escribe el informe | `tools/banco/ejecutar.sh`, `muestrear.py`, `informe.py` |

## 1. Generar el banco (desde una COPIA del proyecto)

```
bin/montador banco crear --desde <copia de montaje/> --destino <carpeta del banco> [--niveles N0,N5] [--proxies 240]
```

- `--desde` solo se lee (nunca el proyecto real). `--destino` no puede estar dentro del origen.
- Todos los niveles usan el mismo material y la misma música (N5 y N6, una variante de la canción con compás de 2 pulsos para
  tener clips de ~1 s). Los proxies, el audio y las hojas se enlazan con enlace duro (o se copian si es otro sistema de
  ficheros): el servidor rechaza los enlaces simbólicos que salen de la carpeta.
- Los niveles con efectos llevan los campos `sonido`, `zoom` y `fundido_img_*`. Si un banco se generó sin ellos (con un motor
  anterior a los efectos), el generador lo avisó y el informe lo dice y no da por buenos esos márgenes.
- `--proxies 240` enlaza también los proxies ligeros (`.cache/proxies-240/`); sirve para la calidad «ligera».

## 2. Modo banco de la página

- Estudio web: `http://127.0.0.1:<puerto>/?banco=1&corrida=<id>&etiqueta=<texto>` (parámetros opcionales: `solo=N0,N5`,
  `calidad=ligera`, `calentamiento=5`, `max=<s>`). Con `bin/montador estudio --proyecto <banco> --puerto 8799`.
- App: la variable `MONTADOR_BANCO` (`1`, o `banco=1&corrida=…&etiqueta=…` con los mismos parámetros) y
  `MONTADOR_PROYECTO=<banco>`. La app tiene que llevar el modo banco (la página va dentro del binario): la instalada
  desde la 0.7.0 (`MONTADOR_APP=/usr/bin/montador-app`) o una compilada de tu rama:
  `cd app && cargo tauri build --no-bundle` (o `--debug --no-bundle`), y `MONTADOR_RAIZ=<esta carpeta>` para que use el motor
  de la rama (lo que escribe `ejecutar.sh`).
- Con `MONTADOR_BANCO` la app no anota el banco en recientes ni escribe `ajustes.json` (una app anterior a esto sí lo hace).
- Sin la marca `banco: true` en `proyecto.json` la op de guardado se niega; sin el flag, la página no cambia.
- Resultados: `<banco>/.cache/banco/<corrida>-<nivel>.json` y, al acabar, `<corrida>-fin.json`.
- Para comprobar sin pantalla que el modo se activa y guarda: `curl` a `/` (debe incluir `banco.js`) y un `POST
  /api/banco/guardar` con `{corrida, nivel, datos}`. Los `<video>` de WebKitGTK sin pantalla no se ven: **no sirve para medir**.

## 3. Ejecutar y sacar el informe (necesita la sesión gráfica de Arturo)

```
tools/banco/ejecutar.sh <banco> --si
```

Abre la ventana de la app unos 10 minutos por pasada (por eso no arranca sin `--si`: avisa antes a Arturo). Por defecto hace dos
pasadas: una con el límite de CPU de «portátil modesto» (`systemd-run --user --scope -p CPUQuota=200%`) y otra sin límite. Muestrea
cada 0,5 s la CPU y la memoria de los procesos de la app (`WebKitWebProcess` aparte, por PID; nunca `pkill`) y al final llama a
`informe.py`. Opciones: `--sin-limite`, `--solo-limite`, `--cpu N`, `--solo N0,N5`, `--calidad ligera`, `--max S` (probar sin
esperar 60 s por nivel), `--mas pintar=0` (repinta la Línea en todos los fotogramas de la pantalla, como antes de la 0.16.0), `--timeout S`, `--salida F.md`, `--web` (arranca el estudio web y dice qué URL abrir en un navegador).

El informe se escribe en `docs/investigacion/AAAA-MM-DD-banco-de-fluidez.md`: tabla de métricas por nivel, veredicto contra los
umbrales del diseño y margen de cada efecto respecto a su base. Se puede regenerar sin volver a medir:

```
python3 tools/banco/informe.py <banco> [--corrida ID] [--salida F.md|-]
```

## Qué mide la página (todo en ms)

Intervalo entre fotogramas presentados (`requestVideoFrameCallback` del vídeo de delante, con el hueco de cada cruce incluido),
fotogramas perdidos (`getVideoPlaybackQuality`), latencia de cada cruce de clip (lo que tarda en verse el entrante **desde el corte**;
hasta la 0.15.0 se contaba desde su `play()`, que se da ~0,1 s antes, y salían de 60 a 120 ms aunque no hubiera retraso; se mide envolviendo `armarCambio`, `ponerDelante` y `abandonarCambio` de `estudio.js` sin tocar su lógica), repintado (rAF), tareas
largas (`longtask`; si el navegador no las da, se aproximan con los intervalos de rAF) y deriva de la música y del vídeo respecto
al reloj de la Línea. Los primeros 5 s de cada nivel se descartan.
