# Montador — app de escritorio

Envoltorio de Tauri 2 para el estudio de montaje. La interfaz es la misma del estudio web
(`montador/estudio_web`, sin bundler); el núcleo en Rust sirve los medios y, en tareas siguientes,
habla con el motor Python (`montador rpc`) y abre proyectos.

## Requisitos

- Rust (rustup) y `tauri-cli` 2: `cargo install tauri-cli --version "^2" --locked`.
- En Linux: `libwebkit2gtk-4.1-dev libgtk-3-dev librsvg2-dev libayatana-appindicator3-dev`, y GStreamer con
  `gstreamer1.0-libav`, `-good` y `-bad` (WebKitGTK reproduce h264/aac con él).

## Uso

```sh
cd app/src-tauri
cargo test                       # pruebas de medios.rs
MONTADOR_PROYECTO="$HOME/Vídeos/Picos de Europa 26'/montaje" cargo tauri dev
```

Hasta que la app abra proyectos, la carpeta `montaje/` llega por `MONTADOR_PROYECTO`.

## Medios: plan B (servidor local), no `montaje://`

Los proxies, hojas, audio y vistas los sirve `src/medios.rs` con un servidor HTTP mínimo en Rust:

- solo escucha en `127.0.0.1`, con un puerto que elige el sistema;
- la URL lleva una clave aleatoria de 128 bits (`http://127.0.0.1:<puerto>/<clave>/proxies/…`) y se exige
  `Host: 127.0.0.1:<puerto>` (contra el rebinding de DNS);
- mismas reglas que el servidor web: `resolver` (solo `proxies/*.mp4`, `hojas/*.jpg`, `audio/*.mp3`,
  `vistas/*.jpg`, nada de `..`, rutas absolutas, `\`, NUL ni travesía codificada, y el resultado canónico
  dentro del proyecto) y `rango` (200, 206 con `Accept-Ranges: bytes`, 416; los errores, 404 sin cuerpo);
- la página recibe la base en `window.__MONTADOR_MEDIOS__` con un script de inicio, antes de que corra
  `estudio.js`, cuyo `url()` la lee en cada llamada.

### Por qué

La prueba de reproducción (6-12-2026, WebKitGTK 4.1 con GStreamer, Tauri 2.13, proyecto Picos de Europa ’26)
probó primero el protocolo propio `montaje://` registrado con `register_asynchronous_uri_scheme_protocol`:

| Prueba | `montaje://` | servidor local |
|---|---|---|
| `<video>` `proxies/GX011147.mp4` | `error` MediaError 4 (`MEDIA_ERR_SRC_NOT_SUPPORTED`) a los 2 ms; `play()` → `NotSupportedError` | `canplay` en 250 ms, 768×432, suena |
| salto a 14 s | — | `seeked` en 54 ms; a los 800 ms va por 14,81 s |
| segundo `<video>` precargado y cambio | `error` 4 | `readyState` 4 antes del cambio; primer cuadro a los 18 ms |
| `fetch` + `decodeAudioData` (Moncrieff, 3 MB) | bien: 200, 188,08 s, 2 canales, 44,1 kHz | igual, 32 ms |
| hoja `<img>`, 404 de vista que falta, `Range` con `fetch` | bien | bien |

Con `montaje://`, WebKit solo hacía una petición de sondeo (`Range: bytes=0-1445`, que el protocolo contestaba
con 206) y después rechazaba el vídeo: WebKitGTK solo deja pasar a GStreamer los esquemas de su lista
(`WEBKIT_GST_ALLOWED_URI_PROTOCOLS`) y GStreamer no tiene ningún elemento que lea un esquema propio. Añadir
`montaje` a esa lista no cambió nada (mismo error 4). Tauri lo resuelve para su `asset://` con un plugin de
GStreamer que lee los ficheros por su cuenta, saltándose el ámbito del protocolo; no sirve para `montaje://`
ni queremos esa puerta. El audio y las imágenes sí iban por `montaje://`, pero dos caminos para los medios
complicaban `url()` sin ganancia: todo va por el servidor local.

Con el servidor local, WebKit pidió los proxies enteros (200; son de 2-7 MB) y los `fetch` con `Range`
recibieron 206. Los mismos resultados salieron con `cargo tauri dev` (página en `http://127.0.0.1:1430`) y con
el binario de release (página en `tauri://localhost`): el salto, 49 ms; el cambio de `<video>`, 23 ms.
