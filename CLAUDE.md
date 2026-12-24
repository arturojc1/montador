# Montador: contexto para Claude

Lo que hace cada parte y cómo se usa está en [README.md](README.md), la [guía](docs/GUIA.md) y
[app/README.md](app/README.md). Aquí va solo lo que no se deduce del código.

## Arturo y cómo trabajar
- Todo en **español**: código (nombres, comentarios), mensajes de commit, documentación e interfaz.
- Subagentes en **Sonnet** por defecto; Opus solo si una tarea se atasca o él lo pide.
- Los montajes se hacen con la skill `montaje-video` (en `skill/`, enlazada desde `~/.claude/skills/`). El contenido lo decide él (estructura, escenas, frases, fotos
  y música). Nunca `final --confirmado` sin un «sí, renderiza» explícito tras ver la versión en baja.
- Los **originales no se tocan**: ni se mueven, ni se renombran, ni se copian, ni se borran. Las pruebas con datos
  reales van sobre una **copia** del `montaje/` en el scratchpad, nunca sobre el proyecto real.
- Versiones de un montaje: «<Título> vN», nunca «(anterior)», nunca se sobrescribe.
- No instalar ni descargar nada sin permiso. Lo que necesita `sudo` (instalar el `.deb`, paquetes) lo lanza él.

## Estilo de la interfaz
- **Nada de bordes ni contornos del color de acento**, en ningún sitio (incluido el foco). El acento solo como
  texto o relleno puntual (cabezal, botón principal).
- **Minimalismo**: sin frases que expliquen lo que ya se ve; lo que haga falta contar va en el globo de ayuda (`title`). Un botón
  lleva solo su símbolo si lo entiende cualquiera (cerrar, quitar, copiar, girar…), con la palabra en `aria-label` y en el globo
  (`soloIcono`, `INS_ICONOS`); si no hay un símbolo claro, la palabra, corta.
- Paleta «Alpina» (D1), con tema claro y oscuro: usar los tokens de `estudio.css` (`--toma`, `--elegido`,
  `--estribillo`, `--hilo`, `--hilo-f`, `--suave`…), no colores sueltos.
- `estudio_web/` sirve a la vez el estudio web y la app (`EN_APP`): lo que solo tiene sentido en la app
  (panel de Claude, versión) se oculta en la web.

## Desarrollo
- Python: `.venv/bin/python` (3.14 con numpy). Tests:
  `.venv/bin/python -m unittest discover -s tests`. Tienen que pasar todos. Las voces las transcribe `montador/transcribe.py`
  (Cohere Transcribe) con otro Python: ver `PYTHONS_VOCES` en `voces.py`. Whisper no se usa.
- Rust: `cargo` no está en el PATH por defecto; usar `~/.cargo/bin/cargo` o
  `PATH=$HOME/.cargo/bin:$PATH`. Tests en `app/src-tauri` con `cargo test`; el `.deb` con
  `cargo tauri build --bundles deb` desde `app/`.
- La app es WebKitGTK + GStreamer: lo que funciona en Chromium puede no hacerlo ahí (vídeo, compositing).
  Comprobar los cambios de reproducción en la app real (`cargo tauri dev` con `MONTADOR_PROYECTO` apuntando a una
  copia).
- Trabajo grande: rama en un worktree (`~/Vídeos/montador-<tema>`), plan en `docs/superpowers/` y fusión en
  `master` solo con su visto bueno. Remoto: `origin` (GitHub, privado).
- No usar `pkill -f` con patrones que coincidan con la propia shell; parar procesos por PID. Los servidores de
  larga duración van con `systemd-run --user` para que no mueran con la sesión.

## El Claude de la app
- El panel lanza `claude -p --model sonnet` aislado: solo `montador linea/trozo/segmento/deshacer`, sin MCP, sin
  plugins, sin claves de API y **sin CLAUDE.md ni memoria** (`CLAUDE_CODE_DISABLE_CLAUDE_MDS`). Este fichero no le
  llega; sus instrucciones están en `montador/claude/linea.md`.
- Cualquier cambio en los argumentos o el entorno de `claude` (`argumentos_de`, `ENTORNO_QUITADO`,
  `ENTORNO_PUESTO` en `app/src-tauri/src/claude.rs`) se comprueba con el `claude` real sobre una copia (test
  ignorado `claude_de_verdad`): el aislamiento es la garantía principal.
