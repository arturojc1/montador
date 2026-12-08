// Editar con el ratón en la línea de tiempo: recortar un clip arrastrando su borde (con imán al compás) y reordenar
// clips arrastrándolos a otro hueco del mismo segmento. Va después de estudio.js y usa sus globales (L, st, $, x_,
// refDe, pedirSeguro, cargarLinea…). El «Deshacer» común (`deshacerUltimo`) vive en estudio.js: el botón y Ctrl+Z lo llaman.
//
// Rendimiento: durante un arrastre no se llama al motor ni se repinta la línea; solo se mueve una capa «fantasma»
// (`.tl-fantasma`, dentro de la pista V1), una vez por fotograma (`requestAnimationFrame`, coalescido). Al soltar:
// una sola llamada a `/api/editar` y una sola recarga de la línea.
"use strict";

const EDL = {
  gesto: null,        // el arrastre en curso: {tipo: "borde"|"mover", item, x0, y0, activo, ultimo, …}
  raf: 0,             // fotograma pendiente (0 = ninguno)
  pinturas: 0,        // veces que se ha pintado el fantasma (lo comprueban los tests)
  capa: null,         // {raiz, bloque, etq, hueco}
  ocupado: false,     // hay una edición enviada y aún sin recargar
  UMBRAL_PX: 6,       // por debajo de esto, un clic
};

// --- el imán: duraciones de n compases en su sitio del tramo --------------------------------------------------------

/** La rejilla de compases del tramo de un segmento (tiempos desde el inicio del tramo), con la forma que esperan
 * `compasesDe` y `tCompasDe`: un pulso por compás. */
function tramoDeCompases(s) {
  const c = s && s.musica && s.musica.compases;
  return c && c.length > 1 ? { pulsos: c, tiempos_compas: 1 } : null;
}

/** Índice del compás en el que empieza el clip dentro de la rejilla de su tramo (el más cercano a su inicio), o -1. */
function compasInicio(item) {
  const t = tramoDeCompases(item.seg);
  if (!t) return -1;
  const t0 = item.ini - item.seg.inicio_s - (item.seg.apertura_s || 0);
  let k = 0;
  for (let i = 1; i < t.pulsos.length; i++) if (Math.abs(t.pulsos[i] - t0) < Math.abs(t.pulsos[k] - t0)) k = i;
  return k;
}

/** Lo que duran n compases seguidos desde el sitio del clip; Infinity si no caben en el tramo. */
function duracionDeCompases(item, n) {
  const t = tramoDeCompases(item.seg), k = compasInicio(item);
  if (!t || k < 0 || k + n > compasesDe(t)) return Infinity;
  return tCompasDe(t, k + n) - tCompasDe(t, k);
}

/** Límites de la duración de un trozo al recortar: un compás como mínimo y, como máximo, lo que queda de fichero
 * original (hacia delante desde la entrada del trozo con `anclar` "inicio"; hacia atrás desde la salida con "fin"). */
function limitesRecorte(item, anclar = "inicio") {
  const tm = item.toma;
  const uno = duracionDeCompases(item, 1);
  const min_s = Number.isFinite(uno) ? uno : 0.2;
  let max_s = Infinity;
  if (anclar === "fin") {
    if (tm.salida_s != null) max_s = tm.salida_s;
  } else if (tm.duracion_clip_s) {
    max_s = tm.duracion_clip_s - (tm.trozo_entrada_s != null ? tm.trozo_entrada_s : tm.entrada_s);
  }
  return { min_s, max_s: Math.max(max_s, min_s) };
}

/** La duración que se manda al motor para una duración deseada: la de 1, 2, 3… compases más cercana en su sitio del
 * tramo (+ `MARGEN_2C`, como el resto del estudio), sin pasar de los límites. Con `sinIman`, la deseada tal cual (el
 * motor la cuadrará igualmente). -> {dur_s, compases, visible_s}: `visible_s` es lo que ocupará el clip en la línea. */
function duracionImanada(item, durDeseada, sinIman, anclar = "inicio") {
  const { min_s, max_s } = limitesRecorte(item, anclar);
  let mejor = null;
  if (!sinIman) {
    for (let n = 1; ; n++) {
      const span = duracionDeCompases(item, n);
      if (!Number.isFinite(span) || span > max_s + 1e-6) break;
      const dif = Math.abs(span - durDeseada);
      if (!mejor || dif < mejor.dif - 1e-9) mejor = { n, span, dif };
    }
  }
  if (!mejor) {
    const d = limitar(durDeseada, min_s, max_s);
    return { dur_s: redondear(d), compases: null, visible_s: d };
  }
  return { dur_s: redondear(Math.min(mejor.span + MARGEN_2C, max_s)), compases: mejor.n, visible_s: mejor.span };
}

// --- el hueco de destino de un traslado ----------------------------------------------------------------------------

/** El hueco más cercano a `x_px` (px dentro del lienzo) entre dos clips del segmento del clip arrastrado:
 * {sid, trasRef, x}, con `trasRef` la ref del clip que queda justo antes (sin contar los que se mueven) o null si va
 * el primero; null si `x_px` cae fuera del segmento (o no hay arrastre). Genérico por segmento: las fotos (Tarea 11)
 * lo usarán con sus propios items. */
function huecoDestino(x_px) { return huecoDe(EDL.gesto, x_px); }

function huecoDe(g, x_px) {
  if (!g || g.tipo !== "mover") return null;
  const s = g.item.seg;
  if (x_px < x_(s.inicio_s) || x_px > x_(s.inicio_s + s.duracion_s)) return null;
  const mueven = new Set(g.mueven.map(i => i.clave));
  const xs = L.items.filter(i => i.seg === s && i.tipo === g.item.tipo && !(i.toma && i.toma.ancla === "apertura"));
  if (!xs.length) return null;
  let mejor = null, ref = null;
  const cand = (x, trasRef) => { const d = Math.abs(x - x_px); if (!mejor || d < mejor.d) mejor = { d, x, trasRef }; };
  cand(x_(xs[0].ini), null);
  for (const i of xs) {
    if (!mueven.has(i.clave)) ref = refDe(i);
    cand(x_(i.fin), ref);
  }
  return { sid: s.id, trasRef: mejor.trasRef, x: mejor.x };
}

/** ¿Dejaría el traslado todo como estaba? (soltar en el mismo sitio no llama al motor). */
function traslado_sin_efecto(g, trasRef) {
  const orden = L.items.filter(i => i.seg === g.item.seg && i.tipo === g.item.tipo && !(i.toma && i.toma.ancla === "apertura"));
  const mueven = new Set(g.mueven.map(i => i.clave));
  const resto = orden.filter(i => !mueven.has(i.clave));
  const k = trasRef == null ? 0 : resto.findIndex(i => refDe(i) === trasRef) + 1;
  const nuevo = [...resto.slice(0, k), ...g.mueven, ...resto.slice(k)];
  return nuevo.every((i, j) => i === orden[j]);
}

// --- el gesto ----------------------------------------------------------------------------------------------------

function xContenido(ev) {
  const sc = $("#tl-scroll");
  return ev.clientX - sc.getBoundingClientRect().left + sc.scrollLeft;
}

/** `pointerdown` sobre un clip: prepara el arrastre. -> null si ese clip no se arrastra ni se recorta;
 * {borde: true} si es un recorte (sin scrub); {diferirSel: true} si el clic debe esperar al soltar (el clip ya
 * estaba elegido junto a otros: arrastrarlo los mueve a todos). */
function edicionPulsar(ev, clip) {
  EDL.gesto = null;
  if (EDL.ocupado) return null;
  const x = clip && L.items.find(i => i.clave === clip.dataset.clave);
  if (!x || x.tipo !== "video" || (x.toma && x.toma.ancla === "apertura")) return null;
  const base = { item: x, x0: ev.clientX, y0: ev.clientY || 0, activo: false, ultimo: ev, pointerId: ev.pointerId };
  const asa = ev.target && typeof ev.target.closest === "function" ? ev.target.closest(".tl-asa") : null;
  if (asa && asa.dataset && (asa.dataset.lado === "izq" || asa.dataset.lado === "der")) {
    EDL.gesto = { ...base, tipo: "borde", lado: asa.dataset.lado };
    return { borde: true };
  }
  if (ev.ctrlKey || ev.metaKey || ev.shiftKey) return null;           // Ctrl y Mayús son para elegir
  const elegidos = L.seleccion.has(x.clave) ? itemsSeleccionados() : [];
  const mueven = elegidos.length > 1
    ? elegidos.filter(i => i.seg === x.seg && i.tipo === "video" && !(i.toma && i.toma.ancla === "apertura"))
    : [x];
  EDL.gesto = { ...base, tipo: "mover", mueven, colapsar: elegidos.length > 1 ? x.clave : null };
  return { diferirSel: elegidos.length > 1 };
}

/** `pointermove` del contenedor. -> true si el arrastre se queda el evento (el scrub no debe verlo). */
function edicionMover(ev) {
  const g = EDL.gesto;
  if (!g) return false;
  if (!g.activo) {
    if (Math.hypot(ev.clientX - g.x0, (ev.clientY || 0) - g.y0) < EDL.UMBRAL_PX) return g.tipo === "borde";
    g.activo = true;
    L.arrastrando = false;                  // ya no es un scrub
    arrancarFantasma(g);
  }
  g.ultimo = ev;
  if (!EDL.raf) EDL.raf = requestAnimationFrame(() => { EDL.raf = 0; if (EDL.gesto === g) pintarFantasma(g); });
  return true;
}

function claseClip(clave) { return $(`.tl-clip[data-clave="${clave}"]`); }

function arrancarFantasma(g) {
  const pista = $(".tl-p-video");
  const raiz = document.createElement("div"), bloque = document.createElement("div"),
    etq = document.createElement("div"), hueco = document.createElement("div");
  raiz.className = "tl-fantasma"; bloque.className = "tl-fantasma-bloque"; etq.className = "tl-fantasma-etq";
  hueco.className = "tl-fantasma-hueco";
  bloque.append(etq);
  raiz.append(bloque, hueco);
  pista.append(raiz);
  EDL.capa = { raiz, bloque, etq, hueco, cursor: null };
  if (g.tipo === "mover") for (const i of g.mueven) { const b = claseClip(i.clave); if (b) b.classList.add("arrastrado"); }
  fijarCursor(g.tipo === "borde" ? "ew-resize" : "grabbing");
}

function fijarCursor(c) {
  const capa = EDL.capa;
  if (capa && capa.cursor === c) return;
  if (capa) capa.cursor = c;
  $("#tl-scroll").style.cursor = c || "";
}

function quitarFantasma(g) {
  if (EDL.raf && typeof cancelAnimationFrame === "function") cancelAnimationFrame(EDL.raf);
  EDL.raf = 0;
  if (EDL.capa) EDL.capa.raiz.remove();
  EDL.capa = null;
  if (g && g.tipo === "mover") for (const i of g.mueven) { const b = claseClip(i.clave); if (b) b.classList.remove("arrastrado"); }
  $("#tl-scroll").style.cursor = "";
}

/** La duración que sale de arrastrar el borde hasta el evento `ev`. */
function recorteDe(g, ev) {
  const dx = (ev.clientX - g.x0) / L.pps, dur0 = g.item.fin - g.item.ini;
  const deseada = g.lado === "der" ? dur0 + dx : dur0 - dx;
  return duracionImanada(g.item, deseada, !!ev.shiftKey, g.lado === "der" ? "inicio" : "fin");
}

function textoRecorte(r) {
  return r.compases != null
    ? `${r.compases} ${r.compases === 1 ? "compás" : "compases"} · ${seg(r.visible_s)}`
    : `sin imán · ${seg(r.visible_s)} (el motor lo cuadrará a compases)`;
}

/** Lo único que se pinta mientras se arrastra: el fantasma (y su etiqueta o la línea del hueco). */
function pintarFantasma(g) {
  const capa = EDL.capa, ev = g.ultimo;
  if (!capa) return;
  EDL.pinturas++;
  if (g.tipo === "borde") {
    const r = recorteDe(g, ev), izq = g.lado === "izq";
    capa.bloque.style.left = `${x_(izq ? g.item.fin - r.visible_s : g.item.ini)}px`;
    capa.bloque.style.width = `${Math.max(x_(r.visible_s), 1)}px`;
    capa.etq.textContent = textoRecorte(r);
    capa.hueco.style.display = "none";
    return;
  }
  const px = xContenido(ev), hueco = huecoDe(g, px);
  const ancho = g.mueven.reduce((a, i) => a + x_(i.fin - i.ini), 0);
  capa.bloque.style.left = `${px - ancho / 2}px`;
  capa.bloque.style.width = `${Math.max(ancho, 1)}px`;
  capa.etq.textContent = g.mueven.length > 1 ? `${g.mueven.length} clips` : "";
  capa.hueco.style.display = hueco ? "block" : "none";
  if (hueco) capa.hueco.style.left = `${hueco.x}px`;
  fijarCursor(hueco ? "grabbing" : "not-allowed");
}

/** `pointerup`. -> true si hubo un arrastre (recorte o traslado) y no un simple clic. */
function edicionSoltar(ev) {
  const g = EDL.gesto;
  if (!g) return false;
  EDL.gesto = null;
  quitarFantasma(g);
  if (!g.activo) {
    if (g.colapsar) seleccionar(g.colapsar);       // clic sin arrastrar en uno de varios elegidos: solo ese
    return false;
  }
  g.ultimo = ev && ev.clientX != null ? ev : g.ultimo;
  if (g.tipo === "borde") soltarBorde(g);
  else soltarTraslado(g);
  return true;
}

/** Escape o `pointercancel`: el clip vuelve a su sitio sin llamar a nada. -> true si había un arrastre. */
function edicionCancelar() {
  const g = EDL.gesto;
  if (!g) return false;
  EDL.gesto = null;
  quitarFantasma(g);
  return g.activo;
}

function soltarBorde(g) {
  const r = recorteDe(g, g.ultimo);
  if (Math.abs(r.visible_s - (g.item.fin - g.item.ini)) < 0.005) return;      // mismo largo: nada que hacer
  const ref = refDe(g.item);
  aplicarEdicion({ accion: "ajustar", refs: [ref], duracion: r.dur_s, anclar: g.lado === "der" ? "inicio" : "fin" }, [ref]);
}

function soltarTraslado(g) {
  const hueco = huecoDe(g, xContenido(g.ultimo));
  if (!hueco || traslado_sin_efecto(g, hueco.trasRef)) return;               // fuera del segmento o en su mismo sitio
  const refs = g.mueven.map(refDe);
  aplicarEdicion(hueco.trasRef == null ? { accion: "mover", refs, inicio: true } : { accion: "mover", refs, tras: hueco.trasRef }, refs);
}

// --- aplicar y volver a la línea -----------------------------------------------------------------------------------

/** Manda la edición; si el motor la rechaza, el mensaje va a la barra de estado y no se recarga nada (la línea sigue
 * como estaba). Si la acepta, recarga la línea (una petición) y vuelve a elegir los clips por su ref nueva. */
async function aplicarEdicion(cuerpo, refsAElegir) {
  EDL.ocupado = true;
  try {
    const { status, d } = await pedirSeguro("POST", "/api/editar", cuerpo);
    if (status !== 200) { estadoLinea(errores(d, status).join(" · "), true); return false; }
    const nuevas = new Set(refsAElegir.map(r => { const c = (d.cambios || []).find(x => x.ref_antes === r); return c ? c.ref : r; }));
    limpiarSeleccion();                          // las claves son posicionales: tras recargar ya no valen
    await cargarLinea(null, st.seqNav);
    elegirPorRefs(nuevas);
    if (d.avisos && d.avisos.length) estadoLinea(d.avisos.join(" · "), false);
    return true;
  } finally {
    EDL.ocupado = false;
  }
}

/** Elige en la línea recién cargada los clips con esas refs. */
function elegirPorRefs(refs) {
  L.seleccion.clear(); L.ancla = null;
  for (const x of L.items) if (x.tipo === "video" && refs.has(refDe(x))) { L.seleccion.add(x.clave); L.ancla = L.ancla || x.clave; }
  pintarSeleccion();
}
