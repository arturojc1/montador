// El cajón de material: una franja bajo la barra de la Línea con los vídeos grabados del segmento que suena (el del
// cabezal), uno por ficha y en orden de grabación. Cada ficha lleva su miniatura, la hora, la duración y una barra con
// el vídeo entero y sus rangos pintados por estado. Cerrado no cuesta nada (no pide, no pinta); abierto, solo trabaja
// cuando el cabezal cambia de segmento o la lista se desplaza. Carga tras estudio.js (usa $, url, pedirSeguro, L…).

const ALTO_FICHA_MINI = 36;      // alto de la miniatura de una ficha (px)
const CLAVE_CAJON = "montador.cajon";
const FICHA_ANCHO = 132, FICHA_HUECO = 6, FICHA_PASO = FICHA_ANCHO + FICHA_HUECO, FICHA_MARGEN = 3;   // fichas de colchón a cada lado
const CJ = {
  abierto: false, sid: null,
  cache: new Map(),          // sid -> { estado: "cargando" | "listo" | "error", fichas: [...], error }
  els: new Map(),            // índice de ficha -> su elemento (solo las del tramo visible)
  previa: null,              // el archivo (clave de la ficha) que se previsualiza en el monitor, o null
  resaltadas: new Set(),     // archivos resaltados como alternativas (Tarea 3)
  peticiones: 0,
  finArrastre: -1e9,         // cuándo acabó el último arrastre de una ficha (para que su clic no previsualice)
  clipClave: null,           // el clip elegido de la Línea del que se resaltan alternativas
  token: 0,                  // cada previsualización lleva el suyo; cerrarla o cambiarla invalida a las anteriores
  gesto: null,               // el arrastre de una ficha en curso
  prueba: null,              // la prueba en el monitor: {clave del clip, archivo, s0, dur}
  timer: 0,                  // el bucle de la prueba
  raf: 0,                    // repintado pendiente del tramo visible (0 = ninguno)
};

function guardarCajon() { try { localStorage.setItem(CLAVE_CAJON, CJ.abierto ? "1" : "0"); } catch (e) { /* sin almacenamiento */ } }
function leerCajon() { try { return localStorage.getItem(CLAVE_CAJON) === "1"; } catch (e) { return false; } }

/** Abre o cierra el cajón (y recuerda el estado). Al abrir pide el material del segmento actual si no lo tiene. */
function alternarCajon(abrir = !CJ.abierto, guardar = true) {
  CJ.abierto = !!abrir;
  if (guardar) guardarCajon();
  const caj = $("#cajon"), b = $("#tl-cajon");
  if (caj) caj.hidden = !CJ.abierto;
  if (b) b.setAttribute("aria-pressed", CJ.abierto ? "true" : "false");
  if (!CJ.abierto) { cerrarPrevia(); return; }
  CJ.sid = null;                       // fuerza a re-evaluar el segmento bajo el cabezal
  const x = L.items.length ? itemEn(Math.min(tiempoLinea(), L.total - 1e-3)) : null;
  actualizarCajon(x);
}

/** El segmento que suena cambió (o no): llamada barata por fotograma desde pintarLinea. */
function actualizarCajon(x) {
  if (!CJ.abierto || !x) return;
  const s = x.seg;
  if (s.id === CJ.sid) return;
  CJ.sid = s.id;
  CJ.segmento = s;
  $("#cajon-lista").scrollLeft = 0;           // otro segmento: la lista empieza por el principio
  $("#cajon-titulo").textContent = `Material · ${s.titulo || s.id}`;
  if (s.tipo !== "clips") { vaciarCajon("Segmento de fotos: sin vídeos."); return; }
  const c = CJ.cache.get(s.id);
  if (c && c.estado !== "error") { pintarCajon(); return; }
  cargarMaterial(s.id);
}

/** Tras recargar la Línea el material puede haber cambiado (estados, elegidos): se vuelve a pedir el del segmento actual
 * sin vaciar el cajón. Las fichas y el desplazamiento se quedan hasta que llega la respuesta (y se repinta). */
function invalidarCajon() {
  const viejo = CJ.cache;
  CJ.cache = new Map();
  if (!CJ.abierto || CJ.sid === null) return;
  const sid = CJ.sid;
  const x = L.items.find(i => i.seg.id === sid) || null;
  if (!x) { CJ.sid = null; vaciarCajon(""); return; }
  CJ.segmento = x.seg;
  if (x.seg.tipo !== "clips") return;
  const previo = viejo.get(sid);
  cargarMaterial(sid, previo && previo.estado !== "error" ? previo.fichas : []);
}

async function cargarMaterial(sid, previas = []) {
  const c = { estado: "cargando", fichas: previas, error: "" };      // `previas`: las fichas de antes, que siguen a la vista mientras llega lo nuevo
  CJ.cache.set(sid, c);
  pintarCajon();
  CJ.peticiones++;
  const { status, d } = await pedirSeguro("GET", `/api/material?sid=${encodeURIComponent(sid)}`);
  if (CJ.cache.get(sid) !== c) return;                     // la Línea se recargó mientras tanto
  const lista = Array.isArray(d) ? d : d && Array.isArray(d.material) ? d.material : null;   // el motor responde {sid, material: [...]}
  if (status === 200 && lista) { c.estado = "listo"; c.fichas = lista; }
  else { c.estado = "error"; c.error = errores(d, status).join(" · "); c.fichas = []; }
  if (CJ.sid === sid) pintarCajon();
}

function vaciarCajon(texto) {
  CJ.pintadoDe = null;
  $("#cajon-lista").classList.remove("cargando");
  for (const e of CJ.els.values()) e.remove();
  CJ.els.clear();
  $("#cajon-lienzo").style.width = "0px";
  $("#cajon-estado").textContent = texto;
}

/** Las fichas del segmento actual; mientras se vuelve a pedir, las de antes. */
function fichasActuales() {
  const c = CJ.cache.get(CJ.sid);
  return c && c.estado !== "error" ? c.fichas : [];
}

/** Pinta el estado del segmento actual y las fichas del tramo visible. */
function pintarCajon() {
  const c = CJ.cache.get(CJ.sid);
  if (!c) return vaciarCajon("");
  $("#cajon-lista").classList.toggle("cargando", c.estado === "cargando");     // atenuada y sin gestos mientras llega lo nuevo
  if (c.estado === "cargando" && !c.fichas.length) {
    $("#cajon-estado").textContent = "Cargando…";           // primera visita: la lista de antes (de otro segmento) se queda atenuada
    return;
  }
  if (c.estado === "cargando") $("#cajon-estado").textContent = "Actualizando…";
  if (c.estado === "error") return vaciarCajon(`No se pudo cargar el material: ${c.error}`);
  if (!c.fichas.length) return vaciarCajon("Este segmento no tiene vídeos.");
  if (CJ.pintadoDe !== c.fichas) { for (const e of CJ.els.values()) e.remove(); CJ.els.clear(); CJ.pintadoDe = c.fichas; }   // otra lista (otro segmento o recién llegada): fichas nuevas
  if (c.estado === "listo") $("#cajon-estado").textContent = `${c.fichas.length} vídeo${c.fichas.length === 1 ? "" : "s"}`;
  $("#cajon-lienzo").style.width = `${c.fichas.length * FICHA_PASO}px`;
  pintarFichasVisibles();
  alternativasCajon();
}

/** Virtualizado: solo hay en el DOM las fichas del tramo visible más un colchón; el resto no existe. */
function pintarFichasVisibles() {
  const fichas = fichasActuales(), lista = $("#cajon-lista"), lienzo = $("#cajon-lienzo");
  const ancho = Number(lista.clientWidth) || 800, izq = Number(lista.scrollLeft) || 0;
  const desde = Math.max(0, Math.floor(izq / FICHA_PASO) - FICHA_MARGEN);
  const hasta = Math.min(fichas.length - 1, Math.ceil((izq + ancho) / FICHA_PASO) + FICHA_MARGEN);
  for (const [i, e] of [...CJ.els]) if (i < desde || i > hasta) { e.remove(); CJ.els.delete(i); }
  for (let i = desde; i <= hasta; i++) {
    if (CJ.els.has(i)) continue;
    const e = crearFicha(fichas[i], i);
    CJ.els.set(i, e);
    lienzo.append(e);
  }
}

/** Mm:ss para lo largo, «12 s» para lo corto. */
function duracionFicha(s) {
  s = Math.round(s || 0);
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Cuánto del vídeo está elegido en el montaje (s). */
function usoDeFicha(v) { return (v.rangos || []).filter(r => r.estado === "elegido").reduce((a, r) => a + (r.salida_s - r.entrada_s), 0); }
function enMontaje(v) { return (v.rangos || []).some(r => r.estado === "elegido"); }
function sinUsar(v) { return !(v.rangos || []).length; }

function crearFicha(v, i) {
  const b = document.createElement("div");       // no es un botón: dentro lleva dos (abrir y Probar) y no se anidan
  b.className = "ficha";
  b.dataset.archivo = v.archivo;
  b.dataset.i = String(i);
  b.style.left = `${i * FICHA_PASO}px`;
  b.style.width = `${FICHA_ANCHO}px`;
  b.title = [v.archivo, v.descripcion].filter(Boolean).join(" · ");
  b.classList.toggle("en-montaje", enMontaje(v));
  b.classList.toggle("alternativa", CJ.resaltadas.has(v.archivo));
  b.classList.toggle("activa", CJ.previa === v.archivo);
  // miniatura perezosa (solo existe mientras la ficha está en el tramo visible): el fotograma de la hoja que cae en el
  // trozo que se previsualizaría; sin hoja, el primer fotograma del proxy
  const m = document.createElement("div");
  m.className = "ficha-mini";
  if (v.hoja && v.duracion_s) {
    const k = Math.max(0, Math.min(11, Math.floor(inicioDePrevia(v) / v.duracion_s * 12)));
    const col = k % HOJA_VIDEO.cols, fila = Math.floor(k / HOJA_VIDEO.cols);
    m.style.backgroundImage = `url("${url(v.hoja)}")`;
    // celdas 16:9 que cubren el ancho de la ficha; se recorta por arriba y abajo
    const cw = FICHA_ANCHO, ch = Math.round(cw * 9 / 16);
    m.style.backgroundSize = `${HOJA_VIDEO.cols * cw}px ${HOJA_VIDEO.filas * ch}px`;
    m.style.backgroundPosition = `${-col * cw}px ${-fila * ch - Math.round((ch - ALTO_FICHA_MINI) / 2)}px`;
    m.style.backgroundRepeat = "no-repeat";
  } else if (v.proxy) {
    const vid = document.createElement("video");
    vid.preload = "metadata"; vid.muted = true; vid.tabIndex = -1;
    vid.src = `${url(v.proxy)}#t=0.1`;
    m.append(vid);
  } else m.textContent = "sin proxy";
  if (sinUsar(v)) { const t = document.createElement("span"); t.className = "ficha-marca"; t.textContent = "sin usar"; m.append(t); }
  b.append(m);
  const datos = document.createElement("div");
  datos.className = "ficha-datos";
  const h = document.createElement("span"); h.className = "ficha-hora"; h.textContent = v.hora || "";
  const d = document.createElement("span"); d.className = "ficha-dur"; d.textContent = duracionFicha(v.duracion_s);
  datos.append(h, d);
  b.append(datos);
  b.append(barraDeRangos(v));
  const abrir = document.createElement("button");        // cubre la ficha: foco, Intro y Espacio previsualizan
  abrir.type = "button"; abrir.className = "ficha-abrir"; abrir.setAttribute("aria-label", `Previsualizar ${v.archivo}`);
  b.append(abrir);
  if (CJ.resaltadas.has(v.archivo)) ponerProbar(b, true);
  b.addEventListener("click", () => { if (performance.now() - CJ.finArrastre > 150) previsualizarFicha(v); });   // soltar tras arrastrar no previsualiza
  b.addEventListener("pointerdown", ev => fichaPulsar(ev, v, b));
  return b;
}

/** La barra de 4 px: el vídeo entero y sus rangos (elegido / propuesto / descartado) sobre él. */
function barraDeRangos(v) {
  const barra = document.createElement("div");
  barra.className = "ficha-barra";
  const dur = v.duracion_s || 0;
  if (!dur) return barra;
  for (const r of v.rangos || []) {
    const s = document.createElement("i");
    s.className = `rango ${r.estado}`;
    const a = Math.max(0, Math.min(1, r.entrada_s / dur)), z = Math.max(a, Math.min(1, r.salida_s / dur));
    s.style.left = `${(a * 100).toFixed(2)}%`;
    s.style.width = `${Math.max((z - a) * 100, 1.5).toFixed(2)}%`;
    barra.append(s);
  }
  return barra;
}

/** Desde dónde se previsualiza una ficha: su trozo propuesto; si no, el primer hueco libre del vídeo; si no hay, el principio. */
function inicioDePrevia(v) {
  const rs = (v.rangos || []).slice().sort((a, b) => a.entrada_s - b.entrada_s);
  const prop = rs.find(r => r.estado === "propuesto");
  if (prop) return prop.entrada_s;
  const dur = v.duracion_s || 0;
  let cursor = 0;
  for (const r of rs) {
    if (r.entrada_s - cursor >= 0.5) return cursor;
    cursor = Math.max(cursor, r.salida_s);
  }
  return dur - cursor >= 0.5 ? cursor : 0;
}

// --- previsualizar en el monitor ----------------------------------------------------------------------------------
/** El vídeo del monitor reservado al material (encima de los de la Línea). */
function videoPrevia() { return $("#lin-vm"); }

function previsualizarFicha(v, desde = inicioDePrevia(v), prueba = null) {
  if (!v.proxy) { const a = $("#lin-aviso"); if (a) { a.textContent = `${v.archivo}: sin proxy`; a.hidden = false; } return; }
  pausarLinea();
  const vm = videoPrevia(), src = url(v.proxy);
  detenerPrueba();
  const mia = ++CJ.token;                 // una llamada vieja (metadatos que llegan tarde) no toca lo de la nueva
  CJ.previa = v.archivo;                  // por clave: sigue marcada la ficha aunque la lista se recargue
  CJ.prueba = prueba;
  marcarActiva();
  if (vm.dataset.src !== src) { vm.dataset.src = src; vm.src = src; }
  vm.muted = false; vm.loop = false;
  const ir = () => {
    if (CJ.token !== mia) return;
    vm.currentTime = desde; vm.play().catch(() => {});
    if (prueba) { if (musicaDeLaPrueba(prueba)) vm.muted = true; armarBucle(prueba); }
  };
  if (vm.readyState >= 1) ir(); else vm.addEventListener("loadedmetadata", ir, { once: true });
  vm.hidden = false;
  const a = $("#lin-aviso");
  if (a) { a.textContent = v.archivo; a.title = `Material: ${v.archivo}`; a.hidden = false; }
  const t = $("#cajon-titulo");
  if (t) t.textContent = `${prueba ? "Probando" : "Material"} · ${v.archivo}`;            // el nombre entero, aunque el aviso del monitor se recorte
  mostrarUsar();
}

/** Quita la previsualización del material (al mover el cabezal, reproducir o cerrar el cajón). */
function cerrarPrevia() {
  if (!CJ.previa) return;
  CJ.previa = null;
  CJ.token++;
  detenerPrueba();
  const vm = videoPrevia();
  vm.pause(); vm.hidden = true;
  if (CJ.segmento) $("#cajon-titulo").textContent = `Material · ${CJ.segmento.titulo || CJ.segmento.id}`;
  const a = $("#lin-aviso");
  if (a) { a.textContent = ""; a.hidden = true; }
  marcarActiva();
}

/** Para el bucle de la prueba y la música que sonaba con ella. */
function detenerPrueba() {
  clearTimeout(CJ.timer); CJ.timer = 0;
  if (CJ.prueba && CJ.prueba.audio) { const a = $("#lin-audio"); if (a) a.pause(); }
  CJ.prueba = null;
  mostrarUsar();
}

function marcarActiva() {
  for (const e of CJ.els.values()) e.classList.toggle("activa", CJ.previa !== null && e.dataset.archivo === CJ.previa);
}

/** Resalta (como alternativas) las fichas de estos archivos; con «Probar» en cada una. */
function resaltarFichas(archivos) {
  CJ.resaltadas = new Set(archivos || []);
  for (const e of CJ.els.values()) {
    const si = CJ.resaltadas.has(e.dataset.archivo);
    e.classList.toggle("alternativa", si);
    ponerProbar(e, si);
  }
}

/** Pone o quita el «Probar» de una ficha (un `button` dentro de la miniatura, por encima del botón que cubre la ficha). */
function ponerProbar(e, si) {
  const mini = e.children[0];
  if (!mini) return;
  const hay = Array.from(mini.children).find(c => c.className === "ficha-probar" && !c.quitado);
  if (!si) { if (hay) hay.remove(); return; }
  if (hay) return;
  const b = document.createElement("button");
  b.type = "button"; b.className = "ficha-probar"; b.textContent = "Probar";
  b.title = "Reproduce esta ficha en el monitor, en bucle, con el largo del clip elegido";
  b.addEventListener("click", ev => {
    if (typeof ev.stopPropagation === "function") ev.stopPropagation();
    const v = fichasActuales()[Number(e.dataset.i)];
    if (v) probarFicha(v);
  });
  mini.append(b);
}

// --- alternativas: con un clip elegido, las fichas del mismo vídeo y las grabadas a ±2 min ----------------------------------
const VENTANA_ALTERNATIVAS_S = 120;

/** El clip de vídeo elegido del segmento del cajón, o null (ninguno, varios, de fotos o de otro segmento). */
function clipElegidoDelCajon() {
  const xs = L.items.filter(i => L.seleccion.has(i.clave));
  return xs.length === 1 && xs[0].tipo === "video" && xs[0].seg.id === CJ.sid ? xs[0] : null;
}

/** Los archivos de las fichas que valen como alternativa al clip `x`: su mismo vídeo y los grabados a menos de 2 min
 * (el instante del clip es la grabación de su vídeo más la entrada del trozo). */
function alternativasDe(x, fichas) {
  const tm = x.toma, propia = fichas.find(f => f.archivo === tm.archivo);
  const entrada = tm.trozo_entrada_s != null ? tm.trozo_entrada_s : tm.entrada_s;
  const t0 = propia && propia.fecha ? Date.parse(propia.fecha) + (entrada || 0) * 1000 : NaN;
  const ventana = VENTANA_ALTERNATIVAS_S * 1000;
  return fichas.filter(f => {
    if (f.archivo === tm.archivo) return true;
    const a = Date.parse(f.fecha);
    if (!Number.isFinite(t0) || !Number.isFinite(a)) return false;
    const b = a + (f.duracion_s || 0) * 1000;
    return a - ventana <= t0 && t0 <= b + ventana;
  }).map(f => f.archivo);
}

/** Se llama al cambiar la selección de la Línea (y al llegar el material): resalta las alternativas del clip elegido. */
function alternativasCajon() {
  if (!CJ.abierto) return;
  const x = clipElegidoDelCajon();
  CJ.clipClave = x ? x.clave : null;
  resaltarFichas(x ? alternativasDe(x, fichasActuales()) : []);
  if (CJ.prueba && (!x || x.clave !== CJ.prueba.clave)) cerrarPrevia();      // eligió otro clip: la prueba ya no es suya
}

// --- el rango que se usa de una ficha ---------------------------------------------------------------------------------------
/** De dónde sale lo que se mete en el montaje: su trozo propuesto (ref); si no, el primer hueco libre del vídeo (entrada). */
function rangoDeFicha(v) {
  const prop = (v.rangos || []).filter(r => r.estado === "propuesto").sort((a, b) => a.entrada_s - b.entrada_s)[0];
  return prop ? { ref: prop.ref, entrada_s: prop.entrada_s } : { ref: null, entrada_s: inicioDePrevia(v) };
}

/** Inserta la ficha tras el clip `trasRef` (null: al principio del segmento). Con trozo propuesto: se elige y se mueve ahí
 * (una sola edición: `mover` con `elegir`); si no, trozo nuevo de 2 compases desde su primera parte libre. */
async function insertarFicha(v, trasRef, sid = CJ.sid) {
  const r = rangoDeFicha(v), pos = trasRef == null ? { inicio: true } : { tras: trasRef };
  if (!r.ref) return aplicarEdicion({ accion: "nuevo", sid, archivo: v.archivo, entrada_s: r.entrada_s, compases: 2, ...pos }, []);
  return aplicarEdicion({ accion: "mover", refs: [r.ref], elegir: true, ...pos }, [r.ref]);      // elegir + mover: un lote, un deshacer
}

/** Sustituye el clip `refViejo` por la ficha (el viejo queda propuesto). */
function sustituirConFicha(v, refViejo) {
  const r = rangoDeFicha(v);
  return aplicarEdicion(r.ref ? { accion: "sustituir", refs: [refViejo], por_ref: r.ref }
    : { accion: "sustituir", refs: [refViejo], por_archivo: v.archivo, entrada_s: r.entrada_s }, r.ref ? [r.ref] : []);
}

// --- probar: el candidato en bucle durante lo que dura el clip elegido ---------------------------------------------------
/** «Probar» en una ficha resaltada: nada se edita hasta pulsar «Usar aquí». */
function probarFicha(v) {
  const x = L.items.find(i => i.clave === CJ.clipClave);
  if (!x) return;
  const s0 = rangoDeFicha(v).entrada_s, dur = Math.max(0.2, Math.min(x.fin - x.ini, (v.duracion_s || Infinity) - s0));
  previsualizarFicha(v, s0, { clave: x.clave, archivo: v.archivo, s0, dur, item: x, audio: false });
}

/** Pone a sonar la música de la Línea en el tramo del clip (sin tocar el reproductor: solo su `<audio>`); false si no hay. */
function musicaDeLaPrueba(p) {
  const a = $("#lin-audio"), x = p.item, s = x.seg, m = s.musica;
  if (!a || !m || !m.audio) return false;
  const tm = x.ini - s.inicio_s - (s.apertura_s || 0);
  if (tm < 0 || tm > m.duracion_s) return false;
  const src = url(m.audio);
  if (a.dataset.src !== src) { a.dataset.src = src; a.src = src; }
  p.audio = true; p.musica_s = m.desde_s + tm;
  a.volume = limitar(Math.min(1, Math.pow(10, (m.ganancia_db || 0) / 20)), 0, 1);
  a.currentTime = p.musica_s;
  a.play().catch(() => {});
  return true;
}

/** Cada vuelta (lo que dura el clip) el candidato y la música vuelven a su principio; un solo temporizador, nada por fotograma. */
function armarBucle(p) {
  clearTimeout(CJ.timer);
  CJ.timer = setTimeout(() => {
    if (CJ.prueba !== p) return;
    const vm = videoPrevia();
    vm.currentTime = p.s0;
    if (p.audio) { const a = $("#lin-audio"); a.currentTime = p.musica_s; if (a.paused) a.play().catch(() => {}); }
    if (vm.paused) vm.play().catch(() => {});
    armarBucle(p);
  }, p.dur * 1000);
}

/** El botón «Usar aquí» de la cabecera: solo con una prueba en marcha. */
function mostrarUsar() {
  const u = $("#cajon-usar"), q = $("#cajon-parar");
  if (u) u.hidden = !CJ.prueba;
  if (q) q.hidden = !CJ.prueba;
}

async function usarAqui() {
  const p = CJ.prueba;
  if (!p || (typeof EDL !== "undefined" && EDL.ocupado)) return false;           // un doble clic no manda dos ediciones
  const v = fichasActuales().find(f => f.archivo === p.archivo), x = L.items.find(i => i.clave === p.clave);
  if (!v || !x) { cerrarPrevia(); return false; }
  return sustituirConFicha(v, refDe(x));
}

// --- arrastrar una ficha a la Línea: hueco entre clips = insertar, sobre un clip = sustituir ------------------------------
const HUECO_PX = 12;                  // lo más que se agarra un hueco (px a cada lado del corte), sin pasar de un cuarto del clip

/** `pointerdown` en una ficha: prepara el arrastre (no hace nada hasta moverse UMBRAL_PX). */
function fichaPulsar(ev, v, el) {
  if (ev.button !== 0 || CJ.gesto || (typeof EDL !== "undefined" && EDL.ocupado)) return;
  if (ev.target && typeof ev.target.closest === "function" && ev.target.closest(".ficha-probar")) return;
  const g = { v, el, sid: CJ.sid, x0: ev.clientX, y0: ev.clientY || 0, activo: false, ultimo: ev, id: ev.pointerId, raf: 0 };
  g.mover = e => fichaMover(g, e);
  g.soltar = e => fichaSoltar(g, e);
  g.cancelar = () => cancelarGestoCajon();
  g.perdida = () => { if (CJ.gesto === g) cancelarGestoCajon(); };        // el puntero se perdió (otra ventana, soltado fuera)
  if (el && typeof el.addEventListener === "function") el.addEventListener("lostpointercapture", g.perdida);
  CJ.gesto = g;
  document.addEventListener("pointermove", g.mover);
  document.addEventListener("pointerup", g.soltar);
  document.addEventListener("pointercancel", g.cancelar);
  try { if (el && typeof el.setPointerCapture === "function") el.setPointerCapture(ev.pointerId); } catch (e) { /* sin captura */ }
}

/** Todo lo que el fotograma necesita, calculado una vez al empezar a arrastrar: los cortes del segmento (con su tolerancia),
 * los clips y el alto de la pista V1. */
function geometriaDeArrastre() {
  const s = CJ.segmento, pista = $(".tl-p-video");
  const xs = L.items.filter(i => i.seg === s && i.tipo === "video" && !(i.toma && i.toma.ancla === "apertura"));
  const clips = xs.map(i => ({ item: i, ref: refDe(i), x0: x_(i.ini), x1: x_(i.fin) }));
  const huecos = [];
  const tol = (...cs) => Math.max(3, Math.min(HUECO_PX, Math.min(...cs.map(z => z.x1 - z.x0)) / 4));      // un cuarto del clip más corto de los dos lados
  clips.forEach((c, k) => {
    if (k === 0) huecos.push({ x: c.x0, trasRef: null, tol: tol(c) });
    huecos.push({ x: c.x1, trasRef: c.ref, tol: tol(c, clips[k + 1] || c) });
  });
  const r = pista && typeof pista.getBoundingClientRect === "function" ? pista.getBoundingClientRect() : { top: -Infinity, bottom: Infinity };
  return { clips, huecos, top: r.top, bottom: r.bottom, desde: x_(s.inicio_s), hasta: x_(s.inicio_s + s.duracion_s), pista };
}

/** Qué pasaría al soltar en (px, py): {tipo: "hueco", trasRef, x} | {tipo: "clip", item, ref} | null. Solo aritmética. */
function destinoDeArrastre(geo, px, py) {
  if (py < geo.top || py > geo.bottom || px < geo.desde || px > geo.hasta) return null;
  let mejor = null, d = Infinity;
  for (const h of geo.huecos) { const di = Math.abs(h.x - px); if (di <= h.tol && di < d) { mejor = h; d = di; } }
  if (mejor) return { tipo: "hueco", trasRef: mejor.trasRef, x: mejor.x };
  const c = geo.clips.find(z => px >= z.x0 && px < z.x1);
  return c ? { tipo: "clip", item: c.item, ref: c.ref } : null;
}

function fichaMover(g, ev) {
  if (CJ.gesto !== g) return;
  if (ev.buttons === 0 || CJ.sid !== g.sid) { cancelarGestoCajon(); return; }     // sin botón pulsado, o el cabezal cambió de segmento
  if (!g.activo) {
    if (Math.hypot(ev.clientX - g.x0, (ev.clientY || 0) - g.y0) < (typeof EDL !== "undefined" ? EDL.UMBRAL_PX : 6)) return;
    g.activo = true;
    cerrarPrevia();
    arrancarArrastreFicha(g);
  }
  g.ultimo = ev;
  if (!g.raf) g.raf = requestAnimationFrame(() => { g.raf = 0; if (CJ.gesto === g) pintarArrastreFicha(g); });
}

function arrancarArrastreFicha(g) {
  g.geo = geometriaDeArrastre();
  g.origen = origenLienzo();
  g.sc = $("#tl-scroll");
  g.alScroll = () => { g.origen = origenLienzo(); };
  g.sc.addEventListener("scroll", g.alScroll);
  const fan = document.createElement("div"), etq = document.createElement("span"), que = document.createElement("span");
  fan.className = "ficha-fantasma"; etq.className = "ficha-fantasma-nombre"; que.className = "ficha-fantasma-que";
  etq.textContent = `${g.v.hora || ""} ${g.v.archivo}`.trim();
  fan.append(etq, que);
  (document.body || document.documentElement).append(fan);
  g.fan = fan; g.que = que;
  g.capa = null; g.linea = null; g.destino = undefined;
}

/** Lo único que se pinta al arrastrar: el chip junto al puntero y, solo si cambia el destino, la línea de inserción o el clip. */
function pintarArrastreFicha(g) {
  const ev = g.ultimo;
  if (typeof EDL !== "undefined") EDL.pinturas++;
  g.fan.style.transform = `translate(${ev.clientX + 14}px, ${(ev.clientY || 0) + 14}px)`;
  const d = destinoDeArrastre(g.geo, ev.clientX - g.origen, ev.clientY || 0);
  const clave = d ? (d.tipo === "hueco" ? `h${d.x}` : `c${d.ref}`) : "";
  if (clave === g.destino) return;
  g.destino = clave;
  quitarDestinoArrastre(g);
  if (d && d.tipo === "hueco") {
    if (!g.capa) {
      g.capa = document.createElement("div"); g.capa.className = "tl-fantasma";
      g.linea = document.createElement("div"); g.linea.className = "tl-insercion";
      g.capa.append(g.linea); g.geo.pista.append(g.capa);
    }
    g.linea.style.left = `${d.x}px`; g.linea.style.display = "block";
  } else if (d) {
    const b = claseClip(d.item.clave);
    if (b) { b.classList.add("destino-sustituir"); g.marcado = b; }
  }
  g.que.textContent = !d ? "Suelta en un hueco o sobre un clip del segmento" : d.tipo === "hueco" ? "Insertar aquí" : "Sustituir este clip";
}

function quitarDestinoArrastre(g) {
  if (g.linea) g.linea.style.display = "none";
  if (g.marcado) { g.marcado.classList.remove("destino-sustituir"); g.marcado = null; }
}

function limpiarGestoCajon(g) {
  document.removeEventListener("pointermove", g.mover);
  document.removeEventListener("pointerup", g.soltar);
  document.removeEventListener("pointercancel", g.cancelar);
  if (g.el && typeof g.el.removeEventListener === "function") g.el.removeEventListener("lostpointercapture", g.perdida);
  if (g.raf && typeof cancelAnimationFrame === "function") cancelAnimationFrame(g.raf);
  g.raf = 0;
  if (g.activo) {
    quitarDestinoArrastre(g);
    if (g.capa) g.capa.remove();
    if (g.fan) g.fan.remove();
    if (g.sc && g.alScroll) g.sc.removeEventListener("scroll", g.alScroll);
    CJ.finArrastre = performance.now();
  }
  try { if (g.el && typeof g.el.releasePointerCapture === "function") g.el.releasePointerCapture(g.id); } catch (e) { /* ya soltada */ }
  if (CJ.gesto === g) CJ.gesto = null;
}

/** Escape o `pointercancel`: la ficha vuelve al cajón sin llamar a nada. -> true si había un gesto (aunque no se hubiera movido) o una prueba que cancelar. */
function cancelarGestoCajon() {
  const g = CJ.gesto;
  if (!g) { if (!CJ.prueba) return false; cerrarPrevia(); return true; }       // sin arrastre, Escape deja de probar
  limpiarGestoCajon(g);
  return true;
}

function fichaSoltar(g, ev) {
  if (CJ.gesto !== g) return;
  g.ultimo = ev && ev.clientX != null ? ev : g.ultimo;
  if (CJ.sid !== g.sid) { cancelarGestoCajon(); return; }
  const activo = g.activo, d = activo ? destinoDeArrastre(g.geo, g.ultimo.clientX - g.origen, g.ultimo.clientY || 0) : null;
  const dentro = activo && (g.ultimo.clientY || 0) >= g.geo.top && (g.ultimo.clientY || 0) <= g.geo.bottom;
  limpiarGestoCajon(g);
  if (!activo) return;                                       // un clic: lo atiende el `click` de la ficha
  if (!d) { if (dentro) estadoLinea("Suelta la ficha en un hueco entre clips (insertar) o sobre un clip (sustituir), dentro del segmento del cajón", true); return; }
  if (d.tipo === "hueco") insertarFicha(g.v, d.trasRef, g.sid);
  else sustituirConFicha(g.v, d.ref);
}

function iniciarCajon() {
  const b = $("#tl-cajon"), lista = $("#cajon-lista");
  if (!b || !lista) return;
  b.addEventListener("click", () => alternarCajon());
  const usar = $("#cajon-usar"), parar = $("#cajon-parar");
  if (usar) usar.addEventListener("click", () => usarAqui());
  if (parar) parar.addEventListener("click", () => cerrarPrevia());
  const repintar = () => {                    // un solo repintado por fotograma, aunque lleguen muchos eventos
    if (!CJ.abierto || CJ.raf) return;
    CJ.raf = requestAnimationFrame(() => { CJ.raf = 0; if (CJ.abierto) pintarFichasVisibles(); });
  };
  lista.addEventListener("scroll", repintar);
  window.addEventListener("resize", repintar);
  alternarCajon(leerCajon(), false);
}
iniciarCajon();
