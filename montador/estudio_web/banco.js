// Modo banco de fluidez (docs/superpowers/specs/2026-12-21-banco-de-fluidez-design.md): con `?banco=1` (o `MONTADOR_BANCO`
// en la app, que la app pasa como `window.__MONTADOR_BANCO__`) la página abre la Línea de un proyecto generado con
// `montador banco crear` y reproduce, uno tras otro, los segmentos de nivel (N0…N10, F0…F2) de principio a fin midiendo la
// fluidez; guarda un JSON por nivel con la op `banco_guardar` (`<proyecto>/.cache/banco/<corrida>-<nivel>.json`).
// Sin el flag no hace nada: ni cambia funciones, ni toca el DOM, ni registra observadores (test_banco_pagina.py).
//
// Va después de estudio.js y cajon.js y usa sus globales (L, st, CAL, irA, buscarLinea, reproducirLinea, pausarLinea,
// tiempoLinea, itemEn, videosLinea…). No cambia ninguna de sus funciones: las envuelve (armarCambio, ponerDelante,
// abandonarCambio, rutaAOp) solo en modo banco, para medir sin tocar la lógica de la Línea.
//
// Parámetros (en la URL, o en `MONTADOR_BANCO` con la misma forma «a=b&c=d»; con un valor suelto, solo activa el modo):
//   banco=1           activa el modo
//   corrida=<id>      identificador de la pasada (por defecto, la fecha; el ejecutor pone <fecha>-<etiqueta>)
//   etiqueta=<texto>  nombre de la condición medida (p. ej. cpu200, sin_limite); va dentro de cada JSON
//   solo=N0,N5        solo esos niveles
//   calidad=ligera    calidad de la vista previa (normal por defecto)
//   calentamiento=5   s descartados al principio de cada nivel
//   max=<s>           límite de s medidos por nivel (para probar el modo sin esperar 60 s)

const BANCO_VERSION = 1;
const BANCO_CALENTAMIENTO_S = 5;
const BANCO_NIVELES = /^[NF]\d+$/;
const BANCO_FIN_MARGEN_S = 0.2;        // se para un poco antes del final del segmento (no entra el fundido final de la música)

// --- estadística (pura) ---------------------------------------------------------------------------------------------

/** Percentil `p` (0–100) por el rango más cercano de una lista ya ordenada de menor a mayor; NaN si está vacía. */
function bancoPorcentil(ordenado, p) {
  const n = ordenado.length;
  if (!n) return NaN;
  const i = Math.min(n - 1, Math.max(0, Math.ceil(p / 100 * n) - 1));
  return ordenado[i];
}

function bancoRedondear(x, d = 2) { return Number.isFinite(x) ? Math.round(x * 10 ** d) / 10 ** d : null; }

/** {n, min, media, p50, p95, p99, max, mayor_<u>…}: cuántos valores superan cada umbral de `umbrales`. Sin valores,
    solo n y los contadores a 0 (el resto null: el JSON no admite NaN). */
function bancoEstadisticas(valores, umbrales = []) {
  const v = valores.filter(Number.isFinite).sort((a, b) => a - b);
  const r = { n: v.length };
  r.min = bancoRedondear(v[0]);
  r.media = bancoRedondear(v.length ? v.reduce((s, x) => s + x, 0) / v.length : NaN);
  r.p50 = bancoRedondear(bancoPorcentil(v, 50));
  r.p95 = bancoRedondear(bancoPorcentil(v, 95));
  r.p99 = bancoRedondear(bancoPorcentil(v, 99));
  r.max = bancoRedondear(v.length ? v[v.length - 1] : NaN);
  for (const u of umbrales) r[`mayor_${u}`] = v.filter(x => x > u).length;
  return r;
}

/** Lo mismo sobre los valores absolutos, más la media con signo (adelanto o retraso medio). */
function bancoEstadisticasAbs(valores, umbrales = []) {
  const v = valores.filter(Number.isFinite);
  const r = bancoEstadisticas(v.map(Math.abs), umbrales);
  r.media_con_signo = bancoRedondear(v.length ? v.reduce((s, x) => s + x, 0) / v.length : NaN);
  return r;
}

// --- parámetros ------------------------------------------------------------------------------------------------------

/** {activo, corrida, etiqueta, solo, calidad, calentamiento_s, max_s} de la URL y de `window.__MONTADOR_BANCO__`. */
function bancoParametros(busqueda, entorno) {
  const q = new URLSearchParams(busqueda || "");
  if (typeof entorno === "string" && entorno) {
    if (entorno.includes("=")) { for (const [k, v] of new URLSearchParams(entorno)) if (!q.has(k)) q.set(k, v); }
    else if (!q.has("banco")) q.set("banco", entorno);
  } else if (entorno === true && !q.has("banco")) q.set("banco", "1");
  const num = (k, defecto) => { const x = parseFloat(q.get(k)); return Number.isFinite(x) && x >= 0 ? x : defecto; };
  const b = q.get("banco");
  const solo = (q.get("solo") || "").split(",").map(s => s.trim().toUpperCase()).filter(Boolean);
  const fecha = new Date();
  const dos = n => String(n).padStart(2, "0");
  const marca = `${fecha.getFullYear()}${dos(fecha.getMonth() + 1)}${dos(fecha.getDate())}-${dos(fecha.getHours())}${dos(fecha.getMinutes())}${dos(fecha.getSeconds())}`;
  return {
    activo: !!b && b !== "0" && b !== "false",
    corrida: (q.get("corrida") || marca).replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 60),
    etiqueta: (q.get("etiqueta") || "").slice(0, 60),
    solo: solo.length ? solo : null,
    calidad: q.get("calidad") === "ligera" ? "ligera" : "normal",
    calentamiento_s: num("calentamiento", BANCO_CALENTAMIENTO_S),
    max_s: num("max", 0),
    pintar_ms: q.has("pintar") ? num("pintar", 0) : null,          // para comparar: 0 repinta la Línea en todos los fotogramas de la pantalla
  };
}

// --- el medidor ------------------------------------------------------------------------------------------------------

/** Acumula las muestras de un nivel. `ahora()` es el reloj (performance.now). No toca la página: los ganchos llaman a sus
    métodos. Con `midiendo` a false solo mantiene lo necesario para empezar sin huecos (el último fotograma visto…). */
function bancoMedidor(ahora) {
  const m = {
    midiendo: false, t0: 0, t1: 0,
    intervalos: [], saltos: 0, huecosCruce: [],          // intervalos entre fotogramas presentados (ms)
    cruces: [], abandonados: 0,                          // [{lat: tras el corte, total: desde su play()}] (ms)
    raf: [], rafPrev: null,
    tareas: [],                                          // duraciones de tareas largas (ms)
    derivaAudio: [], derivaVideo: [],
    calidad: new Map(), perdidos: 0, total: 0,
    prev: new Map(), ultimo: null, armado: null,
  };
  /** Un fotograma presentado por `v` (callback de requestVideoFrameCallback). `delante`: v es el de delante y suena. */
  m.fotograma = function (v, now, meta, delante) {
    const src = v.currentSrc || v.src;
    const p = m.prev.get(v);
    const u = m.ultimo;
    if (delante) {
      if (m.midiendo) {
        if (u && u.v !== v) { const d = now - u.now; m.intervalos.push(d); m.huecosCruce.push(d); }
        else if (p && p.delante && p.src === src && now > p.now) {
          m.intervalos.push(now - p.now);
          if (meta && p.frames != null && meta.presentedFrames - p.frames > 1) m.saltos += meta.presentedFrames - p.frames - 1;   // fotogramas no presentados
        }
      }
      m.ultimo = { v, now, src };
    }
    m.prev.set(v, { now, delante, src, frames: meta && Number.isFinite(meta.presentedFrames) ? meta.presentedFrames : null });
  };
  /** El entrante `c` (L.adelanto o L.cambio) acaba de recibir play(): empieza a esperar su primer fotograma. */
  m.armado_ = function (c) { m.armado = { v: c.v, c, tPlay: ahora(), cerrado: false }; };
  /** `v` pasa delante: si era el entrante armado, el cruce termina ahora. */
  m.delante = function (v) {
    const a = m.armado;
    if (!a || a.cerrado || a.v !== v) return;
    a.cerrado = true;
    const t = ahora(), u = m.ultimo, p = m.prev.get(v);
    // si ya tenía imagen de este arranque, al pasar delante se ve: es un fotograma más, y el siguiente se cuenta desde aquí
    if (u && u.v !== v && p && p.now >= a.tPlay && t > u.now) {
      if (m.midiendo) { m.intervalos.push(t - u.now); m.huecosCruce.push(t - u.now); }
      m.ultimo = { v, now: t, src: p.src };
      p.delante = true; p.now = t;
    }
    // lo que se ve es el retraso sobre el corte (`c.desde`, que se pone al llegar a él): el entrante suele arrancar antes, detrás
    if (m.midiendo && a.tPlay >= m.t0) m.cruces.push({ lat: t - a.c.desde, total: t - a.tPlay });
  };
  m.abandonado = function () { const a = m.armado; if (m.midiendo && a && !a.cerrado) m.abandonados++; if (a) a.cerrado = true; };
  /** Un repintado (rAF): ms desde el anterior. */
  m.pintado = function (t) {
    if (m.midiendo && m.rafPrev !== null) m.raf.push(t - m.rafPrev);
    m.rafPrev = t;
  };
  /** Fotogramas perdidos: `calidades` = [[v, {totalVideoFrames, droppedVideoFrames}]…]; suma lo que creció cada uno
      desde la muestra anterior (si el contador bajó, el <video> cargó otra fuente y cuenta lo que tiene). */
  m.calidades = function (calidades) {
    for (const [v, q] of calidades) {
      const tot = q.totalVideoFrames || 0, per = q.droppedVideoFrames || 0, p = m.calidad.get(v);
      if (m.midiendo && p) {
        const d = tot < p.tot ? { tot, per } : { tot: tot - p.tot, per: per - p.per };
        m.total += Math.max(0, d.tot); m.perdidos += Math.max(0, d.per);
      }
      m.calidad.set(v, { tot, per });
    }
  };
  m.deriva = function (audioMs, videoMs) {
    if (!m.midiendo) return;
    if (Number.isFinite(audioMs)) m.derivaAudio.push(audioMs);
    if (Number.isFinite(videoMs)) m.derivaVideo.push(videoMs);
  };
  m.empezar = function () {
    m.midiendo = true; m.t0 = ahora();
    m.intervalos = []; m.huecosCruce = []; m.saltos = 0; m.cruces = []; m.abandonados = 0; m.raf = []; m.rafPrev = null;
    m.tareas = []; m.derivaAudio = []; m.derivaVideo = []; m.perdidos = 0; m.total = 0;
  };
  m.parar = function () { m.midiendo = false; m.t1 = ahora(); };
  /** El resultado del nivel (ms por todas partes). */
  m.resultado = function (tareasSoportado) {
    const dur = (m.t1 - m.t0) / 1000;
    const lat = m.cruces.map(c => c.lat);
    const largas = m.tareas;
    return {
      medido_s: bancoRedondear(dur, 2),
      fotogramas: Object.assign(bancoEstadisticas(m.intervalos, [60, 80]), { saltos_presentados: m.saltos }),
      perdidos: { total: m.total, perdidos: m.perdidos, pct: m.total ? bancoRedondear(100 * m.perdidos / m.total, 3) : null },
      cruces: Object.assign(bancoEstadisticas(lat, [80, 120]), {
        por_minuto: dur > 0 ? bancoRedondear(lat.length / dur * 60, 1) : null,
        total_ms: bancoEstadisticas(m.cruces.map(c => c.total)),
        hueco_ms: bancoEstadisticas(m.huecosCruce, [80]),
        abandonados: m.abandonados, por_tiempo: m.cruces.filter(c => c.lat > 1500).length,
      }),
      raf: bancoEstadisticas(m.raf, [20, 33, 50, 100]),
      tareas_largas: {
        soportado: !!tareasSoportado, n: largas.length, mayor_50: largas.filter(x => x > 50).length,
        mayor_100: largas.filter(x => x > 100).length, max_ms: bancoRedondear(largas.length ? Math.max(...largas) : 0, 1),
        por_minuto: dur > 0 ? bancoRedondear(largas.filter(x => x > 50).length / dur * 60, 1) : null,
        raf_mayor_100: m.raf.filter(x => x > 100).length,        // lo que se ve aunque el navegador no dé longtask
      },
      deriva_audio_ms: bancoEstadisticasAbs(m.derivaAudio, [40, 80]),
      deriva_video_ms: bancoEstadisticasAbs(m.derivaVideo, [40, 80]),
    };
  };
  return m;
}

// --- ganchos sobre la Línea (solo en modo banco) -----------------------------------------------------------------------

/** Envuelve `armarCambio`, `ponerDelante` y `abandonarCambio` de estudio.js (funciones globales: estudio.js las llama por su
    nombre, así que se ve el cambio) para que `med` vea los cruces de clip sin tocar la lógica. Devuelve cómo deshacerlo. */
function bancoInstalarGanchos(g, med) {
  const viejos = { armarCambio: g.armarCambio, ponerDelante: g.ponerDelante, abandonarCambio: g.abandonarCambio };
  g.armarCambio = function (c) { const r = viejos.armarCambio.apply(this, arguments); med.armado_(c); return r; };
  g.ponerDelante = function (v) { const r = viejos.ponerDelante.apply(this, arguments); med.delante(v); return r; };
  g.abandonarCambio = function () { med.abandonado(); return viejos.abandonarCambio.apply(this, arguments); };
  return () => { Object.assign(g, viejos); };
}

// --- ejecución en la página --------------------------------------------------------------------------------------------

const BANCO = { par: null, med: null, vivo: false, resultados: {}, texto: null, observador: null, tareasSoportado: false };

function bancoEsperar(ms) { return new Promise(r => setTimeout(r, ms)); }

async function bancoEsperarHasta(cond, tope_ms, paso_ms = 100) {
  const fin = performance.now() + tope_ms;
  while (performance.now() < fin) { try { if (cond()) return true; } catch (e) { /* aún no */ } await bancoEsperar(paso_ms); }
  try { return !!cond(); } catch (e) { return false; }
}

function bancoMensaje(t, error = false) {
  if (!BANCO.texto) {
    const e = document.createElement("div");
    e.id = "banco-estado";
    e.setAttribute("role", "status");
    // arriba a la derecha, sobre la cabecera (no sobre el visor ni las pistas); sin bordes, con los tokens de la paleta
    e.style.cssText = "position:fixed;top:6px;right:8px;z-index:99999;padding:3px 8px;font:12px var(--dato, monospace);"
      + "background:var(--papel);color:var(--texto);pointer-events:none;max-width:60vw;white-space:nowrap;overflow:hidden;text-overflow:ellipsis";
    document.body.append(e);
    BANCO.texto = e;
  }
  BANCO.texto.textContent = t;
  BANCO.texto.style.color = error ? "var(--error)" : "var(--texto)";
}

/** El nivel (segmento) de la Línea; solo los de id N0…N6 y F0…F9 (o los de `solo`). */
function bancoNiveles(par) {
  return (L.datos ? L.datos.segmentos : []).filter(s => BANCO_NIVELES.test(s.id) && (!par.solo || par.solo.includes(s.id)));
}

/** Los subtítulos de N9: dos rótulos de dos líneas por clip, distintos en cada uno (el banco no tiene voces). */
function bancoSubtitulos(linea) {
  const suyos = linea.items.filter(x => x.seg.id === "N9" && x.tipo === "video");
  if (suyos.length) linea.datos.subtitulos = true;
  suyos.forEach((x, i) => {
    const m = (x.fin - x.ini) / 2;
    x.toma.rotulos = [0, 1].map(k => [k * m, (k + 1) * m, `Subtítulo ${2 * i + k + 1} del banco de fluidez,\ncon sus dos líneas de texto`]);
  });
}

function bancoVigilarFotogramas() {
  for (const v of videosLinea()) {
    if (typeof v.requestVideoFrameCallback !== "function") continue;
    const cb = (now, meta) => {
      if (!BANCO.vivo) return;
      BANCO.med.fotograma(v, now, meta, v === L.delante && !v.paused);
      v.requestVideoFrameCallback(cb);
    };
    v.requestVideoFrameCallback(cb);
  }
}

function bancoVigilarTareas() {
  try {
    BANCO.tareasSoportado = typeof PerformanceObserver !== "undefined"
      && (PerformanceObserver.supportedEntryTypes || []).includes("longtask");
    if (!BANCO.tareasSoportado) return;
    BANCO.observador = new PerformanceObserver(lista => {
      for (const e of lista.getEntries()) if (BANCO.med.midiendo) BANCO.med.tareas.push(e.duration);
    });
    BANCO.observador.observe({ entryTypes: ["longtask"] });
  } catch (e) { BANCO.tareasSoportado = false; }
}

/** Deriva en ms (con signo) del audio de la música y del vídeo de delante respecto al tiempo `t` de la Línea. */
function bancoDeriva(t) {
  let audio = NaN, video = NaN;
  const x = itemEn(Math.min(t, L.total - 1e-3));
  const a = document.getElementById("lin-audio"), m = x && x.seg.musica;
  if (a && m && m.audio) {
    const tm = t - x.seg.inicio_s - x.seg.apertura_s;
    if (tm >= 0 && tm <= m.duracion_s && !a.paused && !a.seeking && a.readyState >= 2) audio = (a.currentTime - (m.desde_s + tm)) * 1000;
  }
  const v = L.delante;
  if (x && x.tipo === "video" && v && L.cargado.get(v) === x.clave && !v.paused && !v.seeking && v.readyState >= 2)
    video = (tiempoVideo(v) - segundoDe(x, t)) / velDe(x.toma) * 1000;
  return [audio, video];
}

function bancoCalidades() {
  return videosLinea().filter(v => typeof v.getVideoPlaybackQuality === "function").map(v => [v, v.getVideoPlaybackQuality()]);
}

/** Cuántas tomas con cada efecto lleva el segmento (lo que dice la API de la Línea: ya verá si existen los campos). */
function bancoEfectosDe(seg) {
  const tomas = seg.tomas || [];
  return {
    zoom: tomas.filter(t => t.zoom && t.zoom !== "ninguno").length,
    fundido_img: tomas.filter(t => (t.fundido_img_entrada_s || 0) > 0 || (t.fundido_img_salida_s || 0) > 0).length,
    ambiente: tomas.filter(t => t.sonido === "ambiente").length,
    texto: tomas.filter(t => t.titulo && typeof TXT !== "undefined" && TXT.dibujos.has(txtClave(t.titulo))).length,
    color: tomas.filter(t => t.color && t.corregido && (t.corregido.normal || t.corregido.ligera)).length,
    audio: tomas.filter(t => t.audio && t.corregido && (t.corregido.normal || t.corregido.ligera)).length,
    encadenado: tomas.filter(t => t.encadenado_s > 0 && t.corregido && (t.corregido.normal || t.corregido.ligera)).length,
    fotos_encadenadas: (seg.fotos || []).filter(f => f.encadenado_s > 0).length,
    fotos_con_efecto: (seg.fotos || []).filter(f => f.zoom || f.fundido_img_entrada_s || f.fundido_img_salida_s).length,
  };
}

/** La interfaz «cargada» del nivel N6: la onda a máximo zoom, el cajón de material abierto, el inspector con un clip
    elegido y (solo en la app) el panel de Claude. Devuelve lo que ha puesto y cómo deshacerlo. */
function bancoCargarInterfaz(seg) {
  const puesto = { onda_zoom: false, cajon: false, inspector: false, claude: false };
  const antes = { pps: L.pps, cajon: typeof CJ !== "undefined" ? CJ.abierto : false };
  try { fijarZoom(PPS_MAX); puesto.onda_zoom = L.pps >= PPS_MAX - 1e-6; } catch (e) { /* sin zoom */ }
  try { if (typeof alternarCajon === "function") { alternarCajon(true, false); puesto.cajon = true; } } catch (e) { /* sin cajón */ }
  try {
    const x = L.items.find(i => i.seg === seg && i.tipo === "video");
    if (x) { seleccionar(x.clave); puesto.inspector = true; }
  } catch (e) { /* sin selección */ }
  puesto.claude = !!EN_APP && !$("#claude-panel").hidden;
  const deshacer = () => {
    try { if (typeof alternarCajon === "function") alternarCajon(antes.cajon, false); } catch (e) { /* nada */ }
    try { limpiarSeleccion(); } catch (e) { /* nada */ }
    try { fijarZoom(antes.pps || ppsAjustado()); } catch (e) { /* nada */ }
  };
  return { puesto, deshacer };
}

async function bancoGuardar(nivel, datos) {
  const r = await pedirSeguro("POST", "/api/banco/guardar", { corrida: BANCO.par.corrida, nivel, datos });
  if (r.status !== 200) {
    bancoMensaje(`No se pudo guardar ${nivel}: ${errores(r.d, r.status).join(" · ")}`, true);
    console.error("banco_guardar", nivel, r.status, r.d);
    return false;
  }
  return true;
}

/** Mide un nivel de principio a fin y devuelve su resultado. */
async function bancoMedirNivel(seg, nivel_n, total_n) {
  const par = BANCO.par, med = BANCO.med;
  const etq = `${seg.id} (${nivel_n}/${total_n})`;
  bancoMensaje(`Banco: ${etq}, preparando…`);
  let interfaz = null;
  if (seg.id === "N6") interfaz = bancoCargarInterfaz(seg);
  pausarLinea();
  buscarLinea(seg.inicio_s);
  // el primer vídeo cargado y colocado, y un respiro para que acabe la precarga del siguiente
  await bancoEsperarHasta(() => seg.tipo === "fotos" || (L.delante && L.delante.readyState >= 2 && !L.delante.seeking && !L.cambio), 8000);
  await bancoEsperar(1000);
  const fin = seg.inicio_s + seg.duracion_s - BANCO_FIN_MARGEN_S;
  const tope = par.max_s ? Math.min(fin, seg.inicio_s + par.calentamiento_s + par.max_s) : fin;
  med.parar(); med.prev.clear(); med.ultimo = null; med.armado = null; med.calidad.clear(); med.rafPrev = null;
  let fecha_ini = new Date();
  reproducirLinea();
  const reloj0 = performance.now(), maximo_ms = (seg.duracion_s + 30) * 1000;
  let aviso_ms = 0;
  await new Promise(fin_ => {
    const paso = ts => {
      const t = tiempoLinea(), ahora = performance.now();
      if (!med.midiendo && t >= seg.inicio_s + par.calentamiento_s) { med.empezar(); med.calidades(bancoCalidades()); }
      med.pintado(ts);
      if (med.midiendo) {
        med.calidades(bancoCalidades());
        const [da, dv] = bancoDeriva(t);
        med.deriva(da, dv);
      }
      if (ahora - aviso_ms > 500) { aviso_ms = ahora; bancoMensaje(`Banco: ${etq}, ${med.midiendo ? "midiendo" : "calentando"} ${Math.max(0, t - seg.inicio_s).toFixed(0)}/${seg.duracion_s.toFixed(0)} s`); }
      if (!L.jugando || t >= tope || ahora - reloj0 > maximo_ms) { fin_(); return; }
      requestAnimationFrame(paso);
    };
    requestAnimationFrame(paso);
  });
  if (med.midiendo) med.calidades(bancoCalidades());
  med.parar();
  const completo = tiempoLinea() >= tope - 0.5;
  pausarLinea();
  const r = med.resultado(BANCO.tareasSoportado);
  const datos = Object.assign({
    version: BANCO_VERSION, nivel: seg.id, corrida: par.corrida, etiqueta: par.etiqueta, fecha: fecha_ini.toISOString(),
    completo, calidad: CAL.actual, en_app: !!EN_APP, calentamiento_s: par.calentamiento_s,
    segmento: { id: seg.id, tipo: seg.tipo, titulo: seg.titulo, duracion_s: seg.duracion_s,
                n_tomas: (seg.tomas || []).length, n_fotos: (seg.fotos || []).length, errores: seg.errores || [],
                efectos: bancoEfectosDe(seg) },
    interfaz: interfaz ? interfaz.puesto : null,
    navegador: { ua: navigator.userAgent, dpr: window.devicePixelRatio, ancho: window.innerWidth, alto: window.innerHeight,
                 nucleos: navigator.hardwareConcurrency || null, rvfc: typeof HTMLVideoElement !== "undefined"
                   && typeof HTMLVideoElement.prototype.requestVideoFrameCallback === "function" },
  }, r);
  if (interfaz) interfaz.deshacer();
  BANCO.resultados[seg.id] = datos;
  await bancoGuardar(seg.id, datos);
  return datos;
}

async function bancoArrancar(par) {
  BANCO.par = par;
  if (par.pintar_ms !== null) L.PINTAR_MS = par.pintar_ms;
  bancoMensaje("Banco de fluidez: esperando a la página…");
  // la página de siempre acaba de arrancar (iniciar() es asíncrona): espera a que haya proyecto y pestaña
  const listo = await bancoEsperarHasta(() => typeof st !== "undefined" && st.proyecto && st.pestana, 60000, 200);
  if (!listo) { bancoMensaje("Banco: la página no ha abierto ningún proyecto", true); return; }
  if (par.calidad !== CAL.actual) await fijarCalidad(par.calidad);
  if (!(await irA("linea", undefined, { preguntar: false }))) { bancoMensaje("Banco: no se pudo abrir la Línea", true); return; }
  if (!(await bancoEsperarHasta(() => L.total > 0 && L.datos, 30000))) { bancoMensaje("Banco: la Línea está vacía", true); return; }
  const niveles = bancoNiveles(par);
  if (!niveles.length) { bancoMensaje("Banco: el proyecto no tiene segmentos de nivel (N0…F2): ¿es un banco?", true); return; }
  // las copias corregidas se preparan antes de medir, como cuando se deja la Línea quieta
  if (typeof corFaltan === "function" && (corFaltan().length || corFaltanMudas().length)) {
    bancoMensaje("Banco de fluidez: preparando las correcciones…");
    corLanzar();
    await bancoEsperarHasta(() => !COR.volando && !corFaltan().length && !corFaltanMudas().length, 600000, 500);
  }
  if (typeof txtSiguiente === "function") {
    bancoSubtitulos(L);
    bancoMensaje("Banco de fluidez: dibujando los textos…");
    txtLanzar();
    const falta = () => L.items.some(x => { const t = txtDe(x); return t && !TXT.dibujos.has(txtClave(t)) && !TXT.fallos.has(txtClave(t)); });
    await bancoEsperarHasta(() => !TXT.volando && !falta(), 300000, 500);
    TXT.para = null;
  }
  BANCO.med = bancoMedidor(() => performance.now());
  BANCO.vivo = true;
  // la ruta de la op de guardado (la app y el servidor la conocen; la tabla de rutas de estudio.js, no)
  const rutaAOp0 = window.rutaAOp;
  window.rutaAOp = (metodo, ruta, cuerpo) => (metodo === "POST" && ruta === "/api/banco/guardar"
    ? { op: "banco_guardar", args: cuerpo } : rutaAOp0(metodo, ruta, cuerpo));
  bancoInstalarGanchos(window, BANCO.med);
  bancoVigilarFotogramas();
  bancoVigilarTareas();
  for (let i = 0; i < niveles.length; i++) await bancoMedirNivel(niveles[i], i + 1, niveles.length);
  BANCO.vivo = false;
  await bancoGuardar("fin", { version: BANCO_VERSION, corrida: par.corrida, etiqueta: par.etiqueta,
                             fecha: new Date().toISOString(), niveles: niveles.map(s => s.id) });
  bancoMensaje(`Banco terminado: ${niveles.map(s => s.id).join(" ")} (corrida ${par.corrida})`);
}

// Solo con el flag: sin él, esta línea es lo único que se ejecuta.
(function () {
  if (typeof location === "undefined") return;
  const par = bancoParametros(location.search, typeof window !== "undefined" ? window.__MONTADOR_BANCO__ : undefined);
  if (par.activo) bancoArrancar(par).catch(e => { console.error("banco", e); try { bancoMensaje(`Banco: error ${e && e.message || e}`, true); } catch (x) { /* sin DOM */ } });
})();
