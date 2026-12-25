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
  cuch: null,         // la Cuchilla: {x, y, shift, raf, pista, raiz, linea, origen, top, bottom, sc, alScroll}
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
  const uno = tm.ancla === "apertura" ? 0.4 : duracionDeCompases(item, 1);            // antes de la música no hay compases (elecciones.MIN_APERTURA_S)
  const min_s = Number.isFinite(uno) ? uno : 0.2;
  let max_s = Infinity;
  if (anclar === "fin") {
    const fin = tm.trozo_salida_s != null ? tm.trozo_salida_s : tm.salida_s;   // el final del trozo, no el de la toma centrada
    if (fin != null) max_s = fin / velDe(tm);
  } else if (tm.duracion_clip_s) {
    max_s = (tm.duracion_clip_s - (tm.trozo_entrada_s != null ? tm.trozo_entrada_s : tm.entrada_s)) / velDe(tm);
  }
  return { min_s, max_s: Math.max(max_s, min_s) };
}

/** Lo que no cambia mientras se arrastra un borde: los límites y lo que duran 1, 2, 3… compases desde el sitio del
 * clip (los que caben en los límites). Se calcula una vez al empezar el arrastre. */
function tablaRecorte(item, anclar = "inicio") {
  const { min_s, max_s } = limitesRecorte(item, anclar);
  const spans = [];
  for (let n = 1; item.toma.ancla !== "apertura"; n++) {
    const span = duracionDeCompases(item, n);
    if (!Number.isFinite(span) || span > max_s + 1e-6) break;
    spans.push(span);
  }
  return { min_s, max_s, spans };
}

/** Como `duracionImanada`, con la tabla ya calculada: solo aritmética y una búsqueda sobre un array pequeño. */
function duracionConTabla(tabla, durDeseada, sinIman) {
  const { min_s, max_s, spans } = tabla;
  if (sinIman || !spans.length) {
    const d = limitar(durDeseada, min_s, max_s);
    return { dur_s: redondear(d), compases: null, visible_s: d };
  }
  let k = 0;
  for (let i = 1; i < spans.length; i++) {
    if (spans[i] - durDeseada >= durDeseada - spans[i - 1]) break;       // pasó la mitad entre dos: se queda el anterior
    k = i;
  }
  return { dur_s: redondear(Math.min(spans[k] + MARGEN_2C, max_s)), compases: k + 1, visible_s: spans[k] };
}

/** La duración que se manda al motor para una duración deseada: la de 1, 2, 3… compases más cercana en su sitio del
 * tramo (+ `MARGEN_2C`, como el resto del estudio), sin pasar de los límites. Con `sinIman`, la deseada tal cual (el
 * motor la cuadrará igualmente). -> {dur_s, compases, visible_s}: `visible_s` es lo que ocupará el clip en la línea. */
function duracionImanada(item, durDeseada, sinIman, anclar = "inicio") {
  return duracionConTabla(tablaRecorte(item, anclar), durDeseada, sinIman);
}

// --- el hueco de destino de un traslado ----------------------------------------------------------------------------

/** Los huecos de un traslado, calculados una vez al empezar a arrastrar: [{x, trasRef}] en px del lienzo (el borde de
 * cada clip y el inicio del primero) y el rango del segmento. `trasRef` es la ref del clip que queda justo antes sin
 * contar los que se mueven (null si va el primero). */
function huecosDe(g) {
  const s = g.item.seg, mueven = new Set(g.mueven.map(i => i.clave));
  const xs = L.items.filter(i => i.seg === s && i.tipo === g.item.tipo && !(i.toma && i.toma.ancla === "apertura"));
  const huecos = [];
  if (xs.length) {
    huecos.push({ x: x_(xs[0].ini), trasRef: null });
    let ref = null;
    for (const i of xs) {
      if (!mueven.has(i.clave)) ref = refDe(i);
      if (i.tipo === "foto" && i.foto.final) continue;        // la foto del cierre va siempre la última: nada tras ella
      huecos.push({ x: x_(i.fin), trasRef: ref });
    }
  }
  return { huecos, desde: x_(s.inicio_s), hasta: x_(s.inicio_s + s.duracion_s), sid: s.id };
}

/** El hueco más cercano a `x_px` (px dentro del lienzo) entre dos clips del segmento del clip arrastrado:
 * {sid, trasRef, x}; null si `x_px` cae fuera del segmento (o no hay arrastre). Genérico por segmento: las fotos
 * (Tarea 11) lo usarán con sus propios items. */
function huecoDestino(x_px) { return huecoDe(EDL.gesto, x_px); }

function huecoDe(g, x_px) {
  if (!g || g.tipo !== "mover") return null;
  const p = g.huecos || (g.huecos = huecosDe(g));
  if (x_px < p.desde || x_px > p.hasta || !p.huecos.length) return null;
  let mejor = p.huecos[0], d = Math.abs(mejor.x - x_px);
  for (let i = 1; i < p.huecos.length; i++) {
    const di = Math.abs(p.huecos[i].x - x_px);
    if (di < d) { d = di; mejor = p.huecos[i]; }
  }
  return { sid: p.sid, trasRef: mejor.trasRef, x: mejor.x };
}

/** El orden nuevo de los archivos de las fotos del segmento tras soltar `g.mueven` justo después de `trasRef`
 * (null: al principio). */
function ordenFotosTras(g, trasRef) {
  const mueven = new Set(g.mueven.map(i => i.clave));
  const resto = L.items.filter(i => i.seg === g.item.seg && i.tipo === "foto" && !mueven.has(i.clave));
  const k = trasRef == null ? 0 : resto.findIndex(i => refDe(i) === trasRef) + 1;
  return [...resto.slice(0, k), ...g.mueven, ...resto.slice(k)].map(i => i.foto.archivo);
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

/** Posición de un evento dentro del lienzo, con el origen (rect.left - scrollLeft) que se mide al empezar el arrastre y
 * al desplazarse la línea, no en cada movimiento. */
function origenLienzo() {
  const sc = $("#tl-scroll");
  return sc.getBoundingClientRect().left - sc.scrollLeft;
}
function xContenido(g, ev) { return ev.clientX - g.origen; }

/** `pointerdown` sobre un clip: prepara el arrastre. -> null si ese clip no se arrastra ni se recorta;
 * {borde: true} si es un recorte (sin scrub); {diferirSel: true} si el clic debe esperar al soltar (el clip ya
 * estaba elegido junto a otros: arrastrarlo los mueve a todos). */
function edicionPulsar(ev, clip) {
  EDL.gesto = null;
  if (EDL.ocupado) return null;
  const x = clip && L.items.find(i => i.clave === clip.dataset.clave);
  if (!x || (x.tipo !== "video" && x.tipo !== "foto") || (x.toma && x.toma.ancla === "apertura")) return null;
  const base = { item: x, x0: ev.clientX, y0: ev.clientY || 0, activo: false, ultimo: ev, pointerId: ev.pointerId };
  const asa = ev.target && typeof ev.target.closest === "function" ? ev.target.closest(".tl-asa") : null;
  if (x.tipo === "video" && asa && anchoAsa(x_(x.fin) - x_(x.ini)) > 0 && asa.dataset && (asa.dataset.lado === "izq" || asa.dataset.lado === "der")) {
    const par = L.herramienta === "recorte" ? parDelCorte(x, asa.dataset.lado) : null;
    EDL.gesto = par ? { ...base, tipo: "rodar", par } : { ...base, tipo: "borde", lado: asa.dataset.lado };
    return { borde: true };
  }
  if (L.herramienta === "cuchilla") {                                  // un clic corta: no elige ni mueve el cabezal (el asa de arriba sigue recortando)
    if (x.tipo === "video") dividirEn(x, ev);
    else estadoLinea("Las fotos no se dividen", true);
    return { cuchilla: true };
  }
  if (ev.ctrlKey || ev.metaKey || ev.shiftKey) return null;           // Ctrl y Mayús son para elegir
  if (L.herramienta === "recorte" && x.tipo === "video") {            // un tercio para cada borde y el del centro desliza el contenido
    const f = ((ev.clientX - origenLienzo()) / L.pps - x.ini) / (x.fin - x.ini);       // (una sola medida, al pulsar)
    EDL.gesto = f >= 1 / 3 && f <= 2 / 3 ? { ...base, tipo: "deslizar" } : { ...base, tipo: "borde", lado: f < 0.5 ? "izq" : "der" };
    return { borde: true };
  }
  const elegidos = L.seleccion.has(x.clave) ? itemsSeleccionados() : [];
  const mueven = elegidos.length > 1
    ? elegidos.filter(i => i.seg === x.seg && i.tipo === x.tipo && !(i.toma && i.toma.ancla === "apertura"))
    : [x];
  EDL.gesto = { ...base, tipo: "mover", mueven, colapsar: elegidos.length > 1 ? x.clave : null };
  return { diferirSel: elegidos.length > 1 };
}

/** `pointermove` del contenedor. -> true si el arrastre se queda el evento (el scrub no debe verlo). */
function edicionMover(ev) {
  const g = EDL.gesto;
  if (!g) {
    if (L.herramienta === "cuchilla" && !EDL.ocupado) cuchillaMover(ev);      // solo guarda la posición
    return false;
  }
  if (!g.activo) {
    if (Math.hypot(ev.clientX - g.x0, (ev.clientY || 0) - g.y0) < EDL.UMBRAL_PX) return g.tipo !== "mover";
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
  // todo lo que el fotograma necesita, de una vez: nada de recorrer la línea ni medir el DOM mientras se arrastra
  g.origen = origenLienzo();
  g.alScroll = () => { g.origen = origenLienzo(); };
  g.sc = $("#tl-scroll");
  g.sc.addEventListener("scroll", g.alScroll);
  if (g.tipo === "borde") {
    g.dur0 = g.item.fin - g.item.ini;
    g.tabla = tablaRecorte(g.item, g.lado === "der" ? "inicio" : "fin");
  } else if (g.tipo === "rodar") {
    g.cortes = cortesPosibles(g.par);
  } else if (g.tipo === "deslizar") {
    prepararDeslizar(g);
  } else {
    g.huecos = huecosDe(g);
    g.ancho = Math.max(g.mueven.reduce((a, i) => a + x_(i.fin - i.ini), 0), 1);
    g.etiquetaMover = g.mueven.length > 1 ? `${g.mueven.length} clips` : "";
  }
  if (g.tipo === "mover") for (const i of g.mueven) { const b = claseClip(i.clave); if (b) b.classList.add("arrastrado"); }
  fijarCursor(g.tipo === "borde" ? "ew-resize" : g.tipo === "rodar" ? "col-resize" : "grabbing");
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
  if (g && g.tipo === "deslizar") acabarDeslizar(g);
  if (g && g.sc && g.alScroll) g.sc.removeEventListener("scroll", g.alScroll);
}

// --- mover el corte entre dos clips (roll) y deslizar el contenido (slip), con la herramienta Recorte -------------------

/** Los dos clips seguidos del corte que hay en el borde `lado` de `x`, o null si ahí no hay otro clip que pueda ceder. */
function parDelCorte(x, lado) {
  const k = L.items.indexOf(x), otro = L.items[lado === "izq" ? k - 1 : k + 1];
  const vale = i => i && i.tipo === "video" && i.seg === x.seg && i.toma.ancla !== "apertura" && i.toma.compases > 0;
  return vale(x) && vale(otro) && compasInicio(x) >= 0 ? (lado === "izq" ? [otro, x] : [x, otro]) : null;
}

/** Los sitios a los que puede ir el corte: [{n, t}], `n` compases desde donde está y `t` en la Línea. Cada clip se queda con un
 * compás al menos, y ninguno pide más vídeo del que hay. */
function cortesPosibles([a, b]) {
  const g = tramoDeCompases(a.seg), k = compasInicio(b), ta = a.toma, tb = b.toma, res = [];
  for (let n = 1 - ta.compases; n <= tb.compases - 1; n++) {
    const t = b.ini + tCompasDe(g, k + n) - tCompasDe(g, k);
    if (n > 0 && ta.duracion_clip_s && ta.entrada_s + (t - a.ini) * velDe(ta) > ta.duracion_clip_s + 1e-6) continue;
    if (n < 0 && tb.salida_s - (b.fin - t) * velDe(tb) < -1e-6) continue;
    res.push({ n, t });
  }
  return res;
}

function corteDe(g, ev) {
  const t = g.par[1].ini + (ev.clientX - g.x0) / L.pps;
  return g.cortes.reduce((m, c) => Math.abs(c.t - t) < Math.abs(m.t - t) ? c : m);
}

/** Para ver qué se elige al deslizar, el vídeo de detrás se carga con el clip entero (la copia corregida es solo un trozo) y pasa
 * delante cuando tiene imagen: el de delante no se toca. */
function prepararDeslizar(g) {
  const tm = g.item.toma, ent = tm.trozo_entrada_s != null ? tm.trozo_entrada_s : tm.entrada_s,
    sal = tm.trozo_salida_s != null ? tm.trozo_salida_s : tm.salida_s;
  g.min = -ent; g.max = tm.duracion_clip_s ? Math.max(tm.duracion_clip_s - sal, 0) : 0;
  if (L.jugando) pausarLinea();
  const t = tiempoLinea();
  if (t < g.item.ini || t >= g.item.fin) buscarLinea(g.item.ini);
  g.s0 = segundoDe(g.item, limitar(t, g.item.ini, g.item.fin - 0.04));
  if (t < g.item.ini || t >= g.item.fin) g.s0 = tm.entrada_s;
  abandonarCambio(); abandonarAdelanto();
  const v = videosLinea().find(e => e !== L.delante), src = url(rutaMedio(proxyDe(tm)));
  g.v = v;
  L.cargado.delete(v);
  v.muted = true; v.hidden = false;
  if (v.dataset.src !== src) { v.dataset.src = src; v._desde = 0; v._vel = 1; v.src = src; }
  v.style.transform = transformVideo(g.item, null);
  g.alLlegar = () => {
    if (EDL.gesto !== g) return;
    const c = $("#lin-color");
    if (c) c.hidden = true;                 // el fotograma corregido es el de antes de deslizar
    if (L.delante !== v) ponerDelante(v);
    if (g.pide != null) verDeslizar(g, g.pide);
  };
  v.addEventListener("seeked", g.alLlegar);
}

/** Pide el fotograma `s` del original; si aún busca el anterior, espera a que llegue y pide el último. */
function verDeslizar(g, s) {
  if (g.v.seeking || g.v.readyState < 1) { g.pide = s; return; }
  g.pide = null;
  if (Math.abs(tiempoVideo(g.v) - s) > 0.02) llevarVideo(g.v, s);
}

function acabarDeslizar(g) {
  if (!g.v) return;
  g.v.removeEventListener("seeked", g.alLlegar);
  if (!L.jugando) pintarLinea();            // vuelve a su sitio, por el otro vídeo si hace falta
}

/** Cuánto se corre el contenido: hacia la derecha se ve lo de antes, como si se tirase de la película. */
function deslizDe(g, ev) { return limitar(-(ev.clientX - g.x0) / L.pps * velDe(g.item.toma), g.min, g.max); }

/** La duración que sale de arrastrar el borde hasta el evento `ev`. */
function recorteDe(g, ev) {
  const dx = (ev.clientX - g.x0) / L.pps;
  return duracionConTabla(g.tabla, g.lado === "der" ? g.dur0 + dx : g.dur0 - dx, !!ev.shiftKey);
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
  if (g.tipo === "rodar") {
    const c = corteDe(g, ev), [a, b] = g.par;
    capa.bloque.style.left = `${x_(a.ini)}px`;
    capa.bloque.style.width = `${Math.max(x_(b.fin - a.ini), 1)}px`;
    capa.etq.textContent = `${seg(c.t - a.ini)} | ${seg(b.fin - c.t)}`;
    capa.hueco.style.display = "block";
    capa.hueco.style.left = `${x_(c.t)}px`;
    return;
  }
  if (g.tipo === "deslizar") {
    const d = deslizDe(g, ev);
    capa.bloque.style.left = `${x_(g.item.ini)}px`;
    capa.bloque.style.width = `${Math.max(x_(g.item.fin - g.item.ini), 1)}px`;
    capa.etq.textContent = `${d < 0 ? "−" : "+"}${seg(Math.abs(d))} de vídeo`;
    capa.hueco.style.display = "none";
    verDeslizar(g, g.s0 + d);
    return;
  }
  const px = xContenido(g, ev), hueco = huecoDe(g, px), ancho = g.ancho;
  capa.bloque.style.left = `${px - ancho / 2}px`;
  capa.bloque.style.width = `${Math.max(ancho, 1)}px`;
  capa.etq.textContent = g.etiquetaMover;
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
  else if (g.tipo === "rodar") {
    const c = corteDe(g, g.ultimo), refs = g.par.map(refDe);
    if (c.n) aplicarEdicion({ accion: "rodar", refs, compases: c.n }, [refDe(g.item)]);
  } else if (g.tipo === "deslizar") {
    const d = redondear(deslizDe(g, g.ultimo)), ref = refDe(g.item);
    if (Math.abs(d) >= 0.02) aplicarEdicion({ accion: "deslizar", refs: [ref], delta_s: d }, [ref]);
  }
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
  const hueco = huecoDe(g, xContenido(g, g.ultimo));
  if (!hueco || traslado_sin_efecto(g, hueco.trasRef)) return;               // fuera del segmento o en su mismo sitio
  const refs = g.mueven.map(refDe);
  if (g.item.tipo === "foto" && g.mueven.some(i => i.foto.final)) {
    estadoLinea("La foto del cierre va siempre la última; cambia cuál es con «Foto del cierre».", true);
    return;
  }
  if (g.item.tipo === "foto") {                  // las fotos: se manda el orden entero de los archivos del segmento
    aplicarEdicion({ accion: "fotos_orden", sid: hueco.sid, archivos: ordenFotosTras(g, hueco.trasRef) }, refs);
    return;
  }
  aplicarEdicion(hueco.trasRef == null ? { accion: "mover", refs, inicio: true } : { accion: "mover", refs, tras: hueco.trasRef }, refs);
}

// --- el menú de una foto (clic derecho) ---------------------------------------------------------------------------

/** Las entradas del menú de una foto: las mismas acciones que el inspector. */
function entradasMenuFoto(x) {
  const ref = refDe(x);
  return [
    { texto: "Quitar del montaje", cuerpo: { accion: "foto_estado", refs: [ref], elegida: false } },
    { texto: "Girar a la izquierda", cuerpo: { accion: "foto_giro", refs: [ref], grados: -90 } },
    { texto: "Girar a la derecha", cuerpo: { accion: "foto_giro", refs: [ref], grados: 90 } },
    { texto: "Foto del cierre", cuerpo: { accion: "foto_final", refs: [ref] } },
  ];
}

const MENU_FOTO = { el: null, entradas: [] };

function cerrarMenuFoto() {
  if (MENU_FOTO.el) MENU_FOTO.el.remove();
  MENU_FOTO.el = null; MENU_FOTO.entradas = [];
}

/** Elige la entrada `i` del menú abierto: manda la edición y cierra el menú. */
function elegirMenuFoto(i) {
  const e = MENU_FOTO.entradas[i];
  cerrarMenuFoto();
  if (!e) return Promise.resolve(false);
  return aplicarEdicion(e.cuerpo, e.cuerpo.refs);
}

/** `contextmenu` sobre un clip: si es una foto, abre su menú en el puntero y devuelve true (el menú del navegador no
 * debe salir). La foto queda elegida (sola) si no lo estaba. */
function menuFotoAbrir(ev, clip) {
  cerrarMenuFoto();
  const x = clip && L.items.find(i => i.clave === clip.dataset.clave);
  if (!x || x.tipo !== "foto" || EDL.ocupado) return false;
  if (!L.seleccion.has(x.clave)) seleccionar(x.clave);
  MENU_FOTO.entradas = entradasMenuFoto(x);
  const m = document.createElement("div");
  m.className = "tl-menu"; m.style.left = `${ev.clientX}px`; m.style.top = `${ev.clientY}px`;
  MENU_FOTO.entradas.forEach((e, i) => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = e.texto;
    b.addEventListener("click", () => elegirMenuFoto(i));
    m.append(b);
  });
  (document.body || document.documentElement).append(m);
  MENU_FOTO.el = m;
  const r = typeof m.getBoundingClientRect === "function" ? m.getBoundingClientRect() : null;     // una sola medida
  const W = window.innerWidth, H = window.innerHeight;
  if (r && typeof W === "number" && typeof H === "number") {
    m.style.left = `${Math.max(0, Math.min(ev.clientX, W - r.width - 4))}px`;
    m.style.top = `${Math.max(0, Math.min(ev.clientY, H - r.height - 4))}px`;
  }
  return true;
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
    if (cuerpo.accion === "dividir" || cuerpo.accion === "nuevo" || (cuerpo.accion === "sustituir" && cuerpo.por_archivo)) {
      // se queda elegido lo nuevo (la segunda mitad, el trozo insertado, el que sustituye): la única entrada sin ref previa
      const nueva = (d.cambios || []).find(x => x.ref_antes == null);
      nuevas.clear(); if (nueva) nuevas.add(nueva.ref);
    }
    quitarCuchilla();
    EDL.porElegir = nuevas.size > 0;             // el inspector espera a la selección nueva en vez de vaciarse un instante
    limpiarSeleccion();                          // las claves son posicionales: tras recargar ya no valen
    await cargarLinea(null, st.seqNav);
    elegirPorRefs(nuevas);
    if (d.avisos && d.avisos.length) estadoLinea(d.avisos.join(" · "), false);
    return true;
  } finally {
    EDL.ocupado = false;
    if (EDL.porElegir) { EDL.porElegir = false; if (typeof pintarInspector === "function") pintarInspector(); }     // la recarga falló
  }
}

/** Elige en la línea recién cargada los clips con esas refs. */
function elegirPorRefs(refs) {
  EDL.porElegir = false;
  L.seleccion.clear(); L.ancla = null;
  for (const x of L.items) if (refs.has(refDe(x))) { L.seleccion.add(x.clave); L.ancla = L.ancla || x.clave; }
  pintarSeleccion();
}


// --- la columna de herramientas: Selección (V), Recorte (T) y Cuchilla (C) -------------------------------------------

const HERRAMIENTAS = ["seleccion", "recorte", "cuchilla"];
const CLAVE_HERRAMIENTA = "estudio.herramienta";
const AYUDA_HERRAMIENTA = {
  seleccion: "Elige, mueve arrastrando y recorta por los bordes.",
  recorte: "Arrastra el centro de un clip para enseñar otra parte del vídeo sin cambiar lo que dura, sus lados para recortarlo, "
    + "o el corte entre dos clips para moverlo sin mover lo demás.",
  cuchilla: "Un clic divide el clip en la línea vertical, ajustada al compás (Mayús: sin ajuste). "
    + "Las dos mitades se cuadran por separado: no se garantiza continuidad exacta de imagen.",
};

/** La herramienta guardada (o «seleccion» si no hay o no vale). */
function leerHerramienta() {
  try { const h = localStorage.getItem(CLAVE_HERRAMIENTA); if (HERRAMIENTAS.includes(h)) return h; } catch (e) { /* sin almacenamiento */ }
  return "seleccion";
}

/** Elige la herramienta activa, la recuerda y repinta la columna. */
function fijarHerramienta(h) {
  if (!HERRAMIENTAS.includes(h)) return;
  if (h !== L.herramienta) quitarCuchilla();
  L.herramienta = h;
  try { localStorage.setItem(CLAVE_HERRAMIENTA, h); } catch (e) { /* sin almacenamiento */ }
  pintarHerramientas();
}

function pintarHerramientas() {
  for (const b of $$("#tl-herr button")) b.setAttribute("aria-pressed", String(b.dataset.herramienta === L.herramienta));
  $("#tl-scroll").dataset.herramienta = L.herramienta;
}

/** El instante (de la línea y del original) en el que cortaría la Cuchilla sobre el clip `x` si el puntero está en el
 * instante `t` de la línea: el compás de su segmento más cercano que quede dentro del clip (sin ajuste con `sinIman`).
 * -> {t_linea, en_s}. Solo aritmética. */
function cuchillaEn(x, t, sinIman) {
  t = limitar(t, x.ini, x.fin);
  const compases = x.seg && x.seg.musica && x.seg.musica.compases;
  if (!sinIman && compases && compases.length > 1) {
    const base = x.seg.inicio_s + (x.seg.apertura_s || 0);
    let mejor = null;
    for (const b of compases) {
      const tb = base + b;
      if (tb <= x.ini + 1e-6 || tb >= x.fin - 1e-6) continue;          // el corte ha de quedar dentro del clip
      if (mejor === null || Math.abs(tb - t) < Math.abs(mejor - t)) mejor = tb;
    }
    if (mejor !== null) t = mejor;
  }
  // el clip dibujado va de toma.entrada_s a toma.salida_s (la toma va centrada en el trozo): el motor rechaza lo que caiga fuera del trozo
  return { t_linea: t, en_s: redondear(segundoDe(x, t)) };
}

/** Un clic de Cuchilla sobre el clip `x`: manda `dividir` (el rechazo del motor sale por la barra de estado). */
function dividirEn(x, ev) {
  const r = cuchillaEn(x, (ev.clientX - origenLienzo()) / L.pps, !!ev.shiftKey);
  aplicarEdicion({ accion: "dividir", refs: [refDe(x)], en_s: r.en_s }, []);
}

/** `pointermove` con la Cuchilla: solo se guarda el puntero y se pide un fotograma (nada de API ni de layout). */
function cuchillaMover(ev) {
  const c = EDL.cuch || (EDL.cuch = { x: 0, y: 0, shift: false, raf: 0, pista: null, raiz: null, linea: null, sc: null });
  c.x = ev.clientX; c.y = ev.clientY || 0; c.shift = !!ev.shiftKey;
  if (!c.raf) c.raf = requestAnimationFrame(() => { c.raf = 0; if (EDL.cuch === c) pintarCuchilla(c); });
}

/** La capa de la línea de corte, en la pista V1 (como el fantasma), con la geometría medida una sola vez. */
function prepararCuchilla(c, pista) {
  if (c.raiz) c.raiz.remove();
  if (c.sc && c.alScroll) c.sc.removeEventListener("scroll", c.alScroll);
  const raiz = document.createElement("div"), linea = document.createElement("div");
  raiz.className = "tl-fantasma"; linea.className = "tl-cuchilla";
  raiz.append(linea);
  pista.append(raiz);
  const r = pista.getBoundingClientRect();
  c.pista = pista; c.raiz = raiz; c.linea = linea; c.top = r.top; c.bottom = r.bottom;
  c.origen = origenLienzo();
  c.sc = $("#tl-scroll");
  c.alScroll = () => { c.origen = origenLienzo(); };
  c.sc.addEventListener("scroll", c.alScroll);
}

function pintarCuchilla(c) {
  const pista = $(".tl-p-video");
  if (!pista) return;
  if (c.pista !== pista) prepararCuchilla(c, pista);        // la línea se repinta al recargar: hay pista nueva
  EDL.pinturas++;
  const t = (c.x - c.origen) / L.pps;
  let x = null;
  if (c.y >= c.top && c.y <= c.bottom)
    for (const i of L.items) if (i.tipo === "video" && !(i.toma && i.toma.ancla === "apertura") && t >= i.ini && t < i.fin) { x = i; break; }
  if (!x) { c.linea.style.display = "none"; return; }
  c.linea.style.left = `${x_(cuchillaEn(x, t, c.shift).t_linea)}px`;
  c.linea.style.display = "block";
}

function quitarCuchilla() {
  const c = EDL.cuch;
  if (!c) return;
  EDL.cuch = null;
  if (c.raf && typeof cancelAnimationFrame === "function") cancelAnimationFrame(c.raf);
  if (c.raiz) c.raiz.remove();
  if (c.sc && c.alScroll) c.sc.removeEventListener("scroll", c.alScroll);
}

/** Lo que se instala al cargar: la herramienta recordada, los botones de la columna y salir de la línea de corte. */
function instalarHerramientas() {
  L.herramienta = leerHerramienta();
  for (const b of $$("#tl-herr button")) {
    const id = "herramienta_" + b.dataset.herramienta;
    b.title = `${tituloDe(id)}. ${AYUDA_HERRAMIENTA[b.dataset.herramienta]}`;
    b.addEventListener("click", () => ejecutar(id));
  }
  $("#tl-scroll").addEventListener("pointerleave", quitarCuchilla);
  pintarHerramientas();
}
instalarHerramientas();

// --- arrastrar las marcas de entrada y salida sobre la regla ------------------------------------------------------------

/** La rejilla de compases de todo el montaje, calculada una vez al empezar un arrastre: [{ini, fin, tb: [s de la línea, en orden]}]
 * por segmento con música (el compás 0 es el inicio de la música, tras la apertura). */
function rejillaMarcas() {
  const vistos = new Set(), rej = [];
  for (const x of L.items) {
    const s = x.seg;
    if (!s || vistos.has(s)) continue;
    vistos.add(s);
    const c = s.musica && s.musica.compases;
    if (!c || c.length < 2) continue;
    const base = s.inicio_s + (s.apertura_s || 0), fin = s.inicio_s + s.duracion_s;
    rej.push({ ini: s.inicio_s, fin, tb: c.map(b => base + b).filter(tb => tb <= fin + 1e-6) });
  }
  return rej;
}

/** El instante al que se ajusta una marca: el compás más cercano del segmento que cubre `t` (búsqueda binaria en la rejilla
 * precalculada); sin ajuste con `sinIman` o si el segmento no tiene rejilla. Solo aritmética. */
function ajustarMarca(t, sinIman, rej = rejillaMarcas()) {
  t = limitar(t, 0, L.total || 0);
  if (sinIman) return t;
  const tt = Math.min(t, (L.total || 0) - 1e-3);
  const g = rej.find(r => tt >= r.ini && tt < r.fin);
  if (!g || !g.tb.length) return t;
  let lo = 0, hi = g.tb.length - 1;
  while (lo < hi) { const m = (lo + hi) >> 1; if (g.tb[m] < t) lo = m + 1; else hi = m; }
  const d = g.tb[lo - 1] !== undefined && t - g.tb[lo - 1] < g.tb[lo] - t ? lo - 1 : lo;
  return g.tb[d];
}

/** `pointerdown` sobre un asa de la regla: empieza a arrastrar esa marca (con la rejilla de compases precalculada). */
function marcaPulsar(ev, asa) {
  if (!asa || !asa.dataset || !asa.dataset.marca) return false;
  L.arrastreMarca = { cual: asa.dataset.marca, origen: origenLienzo(), rej: rejillaMarcas(), raf: 0 };
  return true;
}

/** `pointermove`: mueve la marca (ajustada al compás; Mayús la suelta). Solo se toca el estado y, una vez por fotograma,
 * `left` y `width` de la franja y las asas; lo recordado, el `title` del 🔁 y el resto se actualizan al soltar. */
function marcaMover(ev) {
  const g = L.arrastreMarca;
  if (!g) return false;
  const t = ajustarMarca((ev.clientX - g.origen) / L.pps, !!ev.shiftKey, g.rej);
  ponerMarca(g.cual, t);
  g.cual = L.marcas.a === r3(t) ? "a" : "b";          // si se cruzaron, el valor arrastrado quedó en la otra marca
  if (!g.raf) g.raf = requestAnimationFrame(() => { g.raf = 0; if (L.arrastreMarca === g) colocarMarcas(); });
  return true;
}

/** Al soltar: se cancela el fotograma pendiente y se actualiza todo (botón 🔁, `title`, lo recordado). */
function marcaSoltar() {
  const g = L.arrastreMarca;
  if (!g) return;
  L.arrastreMarca = null;
  if (g.raf && typeof cancelAnimationFrame === "function") cancelAnimationFrame(g.raf);
  aplicarMarcas();
}
