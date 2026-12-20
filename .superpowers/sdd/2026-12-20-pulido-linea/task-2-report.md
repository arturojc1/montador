# Tarea 2: picos de onda (informe)

## Formato `audio/<nombre>.picos` (little-endian)
`b"PICOS1"` + uint16 pares/s (200) + uint32 nº de pares, luego int8 [mín, máx] intercalados (±127 respecto al pico
absoluto del fichero; silencio total = ceros). 8 kHz mono s16 por ffmpeg, bloques de 40 muestras; nº de pares =
ceil(muestras/40). Cabecera de 12 bytes: `DataView.getUint16(6, true)`, `getUint32(8, true)`, datos desde el byte 12
(`new Int8Array(buf, 12)`).

## Cómo pide la página los picos
1. Pedir a la op: `{op: "picos", args: {audio: "audio/<f>.mp3"}}` -> `{"picos": "audio/<f>.picos"}`.
   - Web: `GET /api/picos?audio=<audio/f.mp3 con encodeURIComponent>`.
   - App: `invoke("api", {op: "picos", args: {audio}})` (el puente pasa cualquier op; no hay lista blanca en Rust).
   - IMPORTANTE: `rutaAOp` de `estudio.js` (que no he tocado) debe mapear `GET /api/picos?audio=...` a
     `{op: "picos", args: {audio}}`, igual que hace con `frases?segmento=`:
     `if (get && area === "picos") { const audio = new URLSearchParams(consulta).get("audio"); return audio == null ? null : { op: "picos", args: { audio } }; }`
     (dentro del bloque `p.length === 3`).
2. Descargar el binario: `fetch(url("audio/<f>.picos"))` -> `arrayBuffer()`. `url()` es el mismo que ya usa para el
   mp3 (web: `/audio/<f>.picos`, app: `<base de medios>/<clave>/audio/<f>.picos`), `Content-Type:
   application/octet-stream`, admite Range. Respuesta 404 si no existe: llamar antes a la op (la genera si falta o si
   la copia mp3 es más reciente; 422 si ffmpeg/numpy fallan; 404 si la ruta no es `audio/<f>.mp3` existente).
   Como `musica analizar` ya los deja, normalmente la op solo confirma la ruta.

## Cambios
- `montador/picos.py` (nuevo): `generar(ruta_audio, destino)` atómico, `ruta_de(audio)`.
- `montador/api.py`: op `picos` (valida `audio/<f>.mp3` sin subcarpetas ni `..`, existente; bajo `cerrojo_vistas`).
- `montador/musica.py`: `analizar_proyecto` deja `.picos` junto a la copia (si falta o es más vieja que el mp3); un
  fallo va a `avisos`, no a `errores`.
- `montador/estudio.py`: `/audio/` sirve `.mp3` y `.picos` (octet-stream, Range) y `GET /api/picos?audio=`.
- `app/src-tauri/src/medios.rs`: `audio/` admite `mp3` y `picos` (octet-stream); fuera de `audio/` no.
- Tests: `tests/test_picos.py` (nuevo), `test_musica.py`, `test_estudio.py`, test Rust del servidor de medios.
  `test_dos_canciones_con_el_mismo_nombre...` cuenta ahora 4 ficheros en `audio/` (2 mp3 + 2 picos).

## Medidas (copia del proyecto Picos, scratchpad)
Moncrieff 75 KB 0,8 s; Smashing Pumpkins 105 KB 0,8 s; twenty one pilots 77 KB 0,6 s; Your Hand in Mine 199 KB 1,7 s.
