# Efectos del montaje y visor editable del cajón: diseño

Fecha: 2026-12-21. Estado: Arturo pidió seguir con los efectos («Zoom y fundidos», tras proponerle sonido ambiente primero y
efectos de imagen después) y que el visor de fragmentos del cajón de material se pueda editar como en Escenas. Las
decisiones marcadas **Decisión** las tomé sin él; son provisionales.

## Intención

Hoy el montaje solo corta (con un fundido a negro al final de cada segmento) y el sonido propio de un clip solo entra
si la toma tiene «voz» con frase transcrita. Arturo quiere (1) editar los fragmentos desde el visor del cajón como en
Escenas, (2) más control del sonido de cada toma, y (3) zoom y fundidos de imagen. Levanta parte de la decisión D-f de la
auditoría (no objetivos creativos de la spec 12-08) en lo que concierne al **sonido ambiente, el zoom y los fundidos de
imagen**; **color y títulos siguen fuera**.

## Objetivos

### A. Visor editable en el cajón
- Al elegir una ficha, bajo el monitor aparece un panel (franja «Fragmento») con: barra de tiempo del vídeo entero con el
  rango resaltado y asas de entrada y salida (arrastrables; el monitor salta al punto del asa), interruptor de voz,
  estado (elegido, propuesto, descartado), «tras…» y comentario: los mismos controles que la tarjeta de Escenas
  (`crearTarjeta` en `estudio.js`), con los mismos nombres.
- Si el vídeo ya tiene un trozo (elegido, propuesto o descartado) del segmento, se edita ese trozo con las órdenes que
  ya existen (`ajustar`, `voz`, `estado`, `mover`, `comentario`). Si no tiene ninguno, se define el rango y «Añadir al
  montaje» manda `nuevo`. Con varios trozos del mismo vídeo, un selector los lista (por entrada) y se elige cuál.
- Todo por la op `editar` (deshacible con ↶). **Decisión:** el panel vive en la franja del cajón, a la derecha de las
  fichas, no sobre el monitor.

### B. Sonido de cada toma
- Campo de trozo `sonido ∈ {mudo, ambiente, voz}` y opcional `nivel_db` (de −30 a 0, por defecto −12 respecto al nivel
  de la música). Sin `sonido`, se deduce como hoy: `voz: true` → `voz`, si no `mudo`. **Decisión:** no se cambia el
  tratamiento de las tomas con `voz` y sin frase (la decisión D-h sigue pendiente): `voz` se comporta como hoy.
- `mudo`: sin audio del clip. `ambiente`: audio del clip en todo el rango de la toma, a `nivel_db`, con fundidos de 0,2 s
  y sin ducking de la música. `voz`: como hoy (frase, ducking y fundidos propios `volumen_db`, `duck_db`,
  `fundido_entrada_s`, `fundido_salida_s`).
- CLI `montador trozo sonido REF mudo|ambiente|voz [--nivel-db N]`, acción `sonido` de la op `editar`.
- Entra en el EDL y en la huella; el reproductor de la Línea aplica la misma regla (paridad con constantes compartidas y
  un test que compara las de JS y las de Python).

### C. Zoom y fundidos de imagen
- Campos de trozo (vídeo y foto): `zoom ∈ {ninguno, acercar, alejar}` con `zoom_pct` (de 2 a 20, por defecto 8: la
  escala final respecto a la inicial a lo largo de la toma), y `fundido_img_entrada_s` y `fundido_img_salida_s` (de 0
  a 1 s, por defecto 0): fundido desde y hacia negro. **Decisión:** los fundidos son «a negro», que no cambian
  la duración de nada; el fundido cruzado entre tomas queda fuera (superpone tomas y cambia la aritmética de
  fotogramas de la Línea).
- Fotos: hoy todas llevan un zoom lento fijo (`fotos.ZOOM_POR_S`). **Decisión:** una foto sin `zoom` conserva ese
  comportamiento (no cambia ningún montaje existente); `zoom` explícito lo sustituye (`ninguno`, `acercar`, `alejar`).
  Vídeos: sin `zoom`, `ninguno`.
- El zoom es subpíxel y sin temblor, con la misma técnica que las fotos (`perspective`, no `zoompan`); en vídeos se
  aplica en la cadena de la toma (`_cadena_video`) sin tocar su duración en fotogramas.
- CLI `montador trozo zoom REF ninguno|acercar|alejar [--pct N]`, `montador trozo fundido-imagen REF [--entrada S]
  [--salida S]`; y las mismas en fotos (`montador foto …` si existe la familia, o la acción equivalente de `editar`).
- Entran en el EDL y en la huella. El reproductor de la Línea los aproxima: zoom con `transform: scale` del vídeo/foto
  y fundido con `opacity`, actualizados solo mientras se reproduce y con la misma fórmula (constantes compartidas).
  **Decisión:** vista previa aproximada, el render es la referencia.

### D. Interfaz de los efectos
- Inspector de la Línea (clip de vídeo y foto): sección «Efectos» plegable con Sonido (mudo / ambiente / voz y nivel),
  Zoom (ninguno / acercar / alejar y %) y Fundidos de imagen (entrada y salida). Con varios clips elegidos, se
  aplican a todos como el resto de controles del inspector.
- El Claude de la app puede usar las órdenes nuevas (ya permitidas por prefijo `montador trozo`/`montador foto`);
  `linea.md` las documenta. Prueba con el `claude` real sobre una copia.

## No objetivos
- Color, títulos, transiciones cruzadas, giros animados.
- Cambiar D-h.

## Anti-objetivos
- Cambiar el aspecto de un montaje existente (todo campo nuevo es opcional y su ausencia equivale a lo de hoy).
- Perder fluidez: efectos en el reproductor solo mientras se reproduce; render sin pasadas nuevas de recodificación
  (los efectos van dentro de la cadena de la toma).
- Bordes de acento.

## Enfoques
- Efectos como campos del trozo con órdenes de motor (elegido): una capa de edición (lotes, deshacer, Claude).
- Efectos solo en la página: no llegarían al render.
- Fundido cruzado: descartado por ahora (cambia la aritmética de fotogramas).
