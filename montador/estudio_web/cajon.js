// El cajón de material: una franja bajo la barra de la Línea con los vídeos grabados del segmento que suena (el del
// cabezal), uno por ficha y en orden de grabación. Cada ficha lleva su miniatura, la hora, la duración y una barra con
// el vídeo entero y sus rangos pintados por estado. Cerrado no cuesta nada (no pide, no pinta); abierto, solo trabaja
// cuando el cabezal cambia de segmento o la lista se desplaza. Carga tras estudio.js (usa $, url, pedirSeguro, L…).

const ALTO_FICHA_MINI = 52;      // alto de la miniatura de una ficha (px)
const CLAVE_CAJON = "montador.cajon";
const FICHA_ANCHO = 132, FICHA_HUECO = 6, FICHA_PASO = FICHA_ANCHO + FICHA_HUECO, FICHA_MARGEN = 3;   // fichas de colchón a cada lado
const CJ = {
  abierto: false, sid: null,
  cache: new Map(),          // sid -> { estado: "cargando" | "listo" | "error", fichas: [...], error }
  els: new Map(),            // índice de ficha -> su elemento (solo las del tramo visible)
  previa: null,              // el archivo (clave de la ficha) que se previsualiza en el monitor, o null
  filtro: "todos",           // qué vídeos se enseñan: todos, libres (nada en el montaje) o montaje
  busca: [],                 // las palabras que se buscan, sin acentos (vacío: no se busca)
  resaltadas: new Set(),     // archivos resaltados como alternativas
  peticiones: 0,
  finArrastre: -1e9,         // cuándo acabó el último arrastre de una ficha (para que su clic no previsualice)
  clipClave: null,           // el clip elegido de la Línea del que se resaltan alternativas
  token: 0,                  // cada previsualización lleva el suyo; cerrarla o cambiarla invalida a las anteriores
  gesto: null,               // el arrastre de una ficha en curso
  prueba: null,              // la prueba en el monitor: {clave del clip, archivo, s0, dur}
  timer: 0,                  // el bucle de la prueba
  raf: 0,                    // repintado pendiente del tramo visible (0 = ninguno)
  frag: null,                // el panel «Fragmento»: {archivo, entrada (del trozo que se edita), borrador (sin trozos), otros}
  asa: null,                 // el arrastre de un asa del panel en curso
  finAsa: -1e9,              // cuándo acabó el último arrastre de un asa (para que su clic no mueva el monitor)
  conservar: false,          // una edición del panel está en marcha: recargar la Línea no cierra la previsualización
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
  if (!CJ.abierto) { CJ.conservar = false; cerrarPrevia(); return; }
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
  $("#cajon-titulo").textContent = `Material de «${s.titulo || s.id}»`;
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
  if (CJ.previa !== null) {                   // sin fichas no hay nada que previsualizar ni editar: se cierra todo, también el monitor
    const c = CJ.conservar;
    CJ.conservar = false;
    cerrarPrevia();
    CJ.conservar = c;
  }
}

/** Las fichas del segmento actual; mientras se vuelve a pedir, las de antes. */
function fichasActuales() {
  const c = CJ.cache.get(CJ.sid);
  return c && c.estado !== "error" ? c.fichas : [];
}

function sinAcentos(t) { return String(t || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, ""); }

/** ¿Está cada palabra buscada en algún sitio del vídeo (nombre, descripción, etiquetas, lo que pasa o lo que se dice)? */
function fichaCasa(v) {
  const todo = sinAcentos([v.archivo, v.descripcion, ...(v.etiquetas || []), ...(v.hitos || []).map(h => h.texto)].join(" "));
  return CJ.busca.every(p => todo.includes(p));
}

/** El primer momento o frase del vídeo con todo lo buscado, o null: ahí empieza a verse. */
function hitoBuscado(v) {
  if (!CJ.busca.length) return null;
  return (v.hitos || []).filter(h => typeof h.s === "number" && h.s < (v.duracion_s || 0))
    .map(h => ({ ...h, s: Math.max(0, Math.min(h.s, (v.duracion_s || 0) - 4)) }))        // que quede vídeo para un par de compases
    .find(h => { const t = sinAcentos(h.texto); return CJ.busca.every(p => t.includes(p)); }) || null;
}

/** ¿Se busca un momento de este vídeo que no está en ninguno de sus trozos? */
function hitoLibre(v) {
  const h = hitoBuscado(v);
  return !!h && !(v.rangos || []).some(r => r.entrada_s <= h.s && h.s < r.salida_s);
}

function buscarEnCajon(texto) {
  CJ.busca = sinAcentos(texto).split(/\s+/).filter(Boolean);
  $("#cajon-lista").scrollLeft = 0;
  CJ.pintadoDe = null;                 // las miniaturas y los globos dependen de lo buscado
  pintarCajon();
}

/** Las fichas que pasan el filtro y la búsqueda. La que se está viendo no desaparece aunque deje de pasarlos. */
function fichasVistas() {
  const filtro = CJ.filtro === "libres" ? v => !enMontaje(v) : CJ.filtro === "montaje" ? enMontaje : null;
  const pasa = CJ.busca.length ? v => (!filtro || filtro(v)) && fichaCasa(v) : filtro;
  return pasa ? fichasActuales().filter(v => pasa(v) || v.archivo === CJ.previa) : fichasActuales();
}

function filtrarCajon(filtro) {
  CJ.filtro = filtro;
  for (const b of $("#cajon-filtro").children) {
    const si = b.dataset.filtro === filtro;
    b.classList.toggle("activo", si); b.setAttribute("aria-pressed", String(si));
  }
  $("#cajon-lista").scrollLeft = 0;
  CJ.pintadoDe = null;
  pintarCajon();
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
  const vistas = fichasVistas(), firma = vistas.map(v => v.archivo).join("|");
  if (CJ.pintadoDe !== c.fichas || CJ.firma !== firma) { for (const e of CJ.els.values()) e.remove(); CJ.els.clear(); CJ.pintadoDe = c.fichas; CJ.firma = firma; }   // otra lista (otro segmento o recién llegada): fichas nuevas
  if (c.estado === "listo") $("#cajon-estado").textContent = vistas.length === c.fichas.length ? `${vistas.length} vídeo${vistas.length === 1 ? "" : "s"}` : `${vistas.length} de ${c.fichas.length}`;
  $("#cajon-lienzo").style.width = `${vistas.length * FICHA_PASO}px`;
  pintarFichasVisibles();
  alternativasCajon();
  if (CJ.previa !== null) pintarFragmento();        // llegó material nuevo (tras una edición, por ejemplo): el panel lo enseña
}

/** Virtualizado: solo hay en el DOM las fichas del tramo visible más un colchón; el resto no existe. */
function pintarFichasVisibles() {
  const fichas = fichasVistas(), lista = $("#cajon-lista"), lienzo = $("#cajon-lienzo");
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

function crearFicha(v, i) {
  const b = document.createElement("div");       // no es un botón: dentro lleva dos (abrir y Probar) y no se anidan
  b.className = "ficha";
  b.dataset.archivo = v.archivo;
  b.dataset.i = String(i);
  b.style.left = `${i * FICHA_PASO}px`;
  b.style.width = `${FICHA_ANCHO}px`;
  const hito = hitoBuscado(v);
  b.title = [v.archivo, hito ? hito.texto : v.descripcion].filter(Boolean).join(" · ");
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
  if (enMontaje(v)) { const t = document.createElement("span"); t.className = "ficha-marca"; t.textContent = "✓"; t.title = "Está en el montaje"; m.append(t); }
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

/** Desde dónde se previsualiza una ficha: el momento que se busca o, si no, lo primero que ofrece. */
function inicioDePrevia(v) { const h = hitoBuscado(v); return h ? h.s : primeroLibre(v); }

/** Lo primero que ofrece un vídeo: su trozo propuesto; si no, el primer hueco libre del vídeo; si no hay, el principio. */
function primeroLibre(v) {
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

function previsualizarFicha(v, desde = null, prueba = null) {
  if (desde == null) desde = prueba || hitoBuscado(v) ? inicioDePrevia(v) : desdeDeFicha(v);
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
  if (a) { a.textContent = ""; a.hidden = true; }                 // el nombre ya se lee debajo del visor
  mostrarUsar();
  if (prueba) ocultarFragmento(); else abrirFragmento(v);       // probar es solo mirar: sin panel; elegir una ficha lo abre
}

/** Quita la previsualización del material (al mover el cabezal, reproducir o cerrar el cajón). Mientras el panel edita, recargar la
 * Línea (que mueve el cabezal) no la quita. */
function cerrarPrevia() {
  if (!CJ.previa || CJ.conservar) return;
  CJ.previa = null;
  ocultarFragmento();
  CJ.token++;
  detenerPrueba();
  const vm = videoPrevia();
  vm.pause(); vm.hidden = true;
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
    const v = fichaDe(e.dataset.archivo);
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
/** De dónde sale lo que se mete en el montaje: el momento que se busca, si ningún trozo lo tiene ya; si no, su trozo propuesto (ref); si no, el primer hueco libre del vídeo (entrada). */
function rangoDeFicha(v) {
  if (hitoLibre(v)) return { ref: null, entrada_s: hitoBuscado(v).s };
  const prop = (v.rangos || []).filter(r => r.estado === "propuesto").sort((a, b) => a.entrada_s - b.entrada_s)[0];
  return prop ? { ref: prop.ref, entrada_s: prop.entrada_s } : { ref: null, entrada_s: primeroLibre(v) };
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

/** La barra de la prueba, debajo del visor: solo con una en marcha. */
function mostrarUsar() {
  const u = $("#cajon-usar"), q = $("#cajon-parar"), p = $("#prueba");
  if (p) {
    const x = CJ.prueba && L.items.find(i => i.clave === CJ.prueba.clave);
    p.hidden = !CJ.prueba;
    $("#prueba-texto").textContent = x ? `Probando ${nombreSinExt(CJ.prueba.archivo)} en lugar de ${nombreSinExt(x.toma.archivo)}` : "";
  }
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
  if (CJ.asa) { cancelarAsa(); return true; }                               // Esc con un asa del panel agarrada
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

// --- el panel «Fragmento»: edita el trozo del vídeo que se previsualiza ---------------------------------------------------------
// Al elegir una ficha aparece a la derecha de las fichas, con los mismos controles y textos que la tarjeta de Escenas: la barra
// del vídeo entero con asas de inicio y fin y el botón de añadir o quitar, debajo del visor (#frag); y en el inspector (#frag-mas),
// sus fragmentos, y el estado, la voz, el sitio y la nota del que se edita. Todo va por la op `editar` (un
// gesto = una edición, deshacible con ↶). Una lista dice qué fragmento se edita; si no hay ninguno, o con «Nuevo fragmento», el
// panel define un rango (borrador, solo en memoria) y «Añadir al montaje» lo manda como `nuevo`. Durante un arrastre solo se
// mueve la barra y el monitor, una vez por fotograma; el motor se llama una vez, al soltar.

const FRAG_MIN_S = 0.2;                         // lo más corto de un trozo cuando el segmento no tiene rejilla de compases
const FRAG_PASO_S = 0.1, FRAG_PASO_GRANDE_S = 1;
const FRAG_ESTADOS = ["elegido", "descartado", "propuesto"];
const FRAG_SIN_DATOS = "Disponible cuando está en el montaje";
const FRAG_AYUDAS = { elegido: "Está en el montaje", propuesto: "Montador lo propone, pero no está en el montaje", descartado: "No está en el montaje" };

function trozosDe(v) { return (v.rangos || []).slice().sort((a, b) => a.entrada_s - b.entrada_s); }

/** El trozo que se edita al abrir el panel: el propuesto (donde empieza la previsualización); si no, el primero elegido; si no, el primero. */
function trozoInicial(v) {
  const rs = trozosDe(v);
  return rs.find(r => r.estado === "propuesto") || rs.find(r => r.estado === "elegido") || rs[0] || null;
}

/** Desde dónde se previsualiza al elegir una ficha: el trozo que el panel va a editar; sin trozos, el primer hueco libre. */
function desdeDeFicha(v) {
  const r = trozoInicial(v);
  return r ? r.entrada_s : inicioDePrevia(v);
}

function fichaDe(archivo) { return fichasActuales().find(f => f.archivo === archivo) || null; }

/** Lo menos que puede durar un trozo: un compás (el más corto del tramo del segmento) o, sin rejilla, FRAG_MIN_S; sin pasar del vídeo. */
function minimoFragmento(dur) {
  const t = tramoDeCompases(CJ.segmento), m = t ? minCompasesDe(t, 1) : Infinity;
  const min = Number.isFinite(m) && m > 0 ? m : FRAG_MIN_S;
  return dur ? Math.min(min, dur) : min;
}

/** El primer hueco del vídeo sin fragmentos en el que cabe uno: [inicio, fin]. null si no queda ninguno. */
function huecoLibre(v, min) {
  let cursor = 0;
  for (const r of [...trozosDe(v), { entrada_s: v.duracion_s || 0, salida_s: 0 }]) {
    if (r.entrada_s - cursor >= Math.max(min, 0.5)) return [cursor, r.entrada_s];
    cursor = Math.max(cursor, r.salida_s);
  }
  return null;
}

/** El rango con el que empieza «Añadir al montaje»: dos compases (como al soltar una ficha en la Línea) desde su primer hueco libre. */
function borradorInicial(v) {
  const dur = v.duracion_s || 0, t = tramoDeCompases(CJ.segmento);
  const m = t ? maxCompasesDe(t, 2) : 0, largo = m > 0 ? m + MARGEN_2C : 4, min = minimoFragmento(dur);
  const libre = trozosDe(v).length && !hitoLibre(v) ? huecoLibre(v, min) : null;       // «Nuevo fragmento»: que no pise los que ya hay
  let e = libre ? libre[0] : hitoLibre(v) ? hitoBuscado(v).s : primeroLibre(v);
  const s = libre ? Math.min(libre[1], e + largo) : dur ? Math.min(dur, e + largo) : e + largo;
  if (dur && s - e < min) e = Math.max(0, s - min);
  return { entrada_s: redondear(e), salida_s: redondear(s), voz: false, tras: "" };
}

/** Lo que el panel edita ahora: {v, rs, r, dur, min, entrada, salida}. `r` es el trozo del motor (con su ref) o null si el vídeo no
 * tiene ninguno (entonces manda el borrador). null si no hay panel. El trozo se sigue por su entrada: la ref cambia al recortar. */
function estadoFragmento() {
  const f = CJ.frag, v = f && fichaDe(f.archivo);
  if (!v) return null;
  const rs = trozosDe(v), dur = v.duracion_s || 0;
  let r = null;
  if (rs.length && !f.nuevo) {
    if (f.entrada == null) f.entrada = trozoInicial(v).entrada_s;
    r = rs.reduce((a, b) => Math.abs(b.entrada_s - f.entrada) < Math.abs(a.entrada_s - f.entrada) ? b : a);
    f.borrador = null;
  } else if (!f.borrador) f.borrador = borradorInicial(v);
  return { v, rs, r, dur, min: minimoFragmento(dur), entrada: r ? r.entrada_s : f.borrador.entrada_s, salida: r ? r.salida_s : f.borrador.salida_s };
}

/** Sonido, orden y comentario del trozo: los de su clip en la Línea si está elegido (el material solo trae el rango y el estado). */
function datosDelTrozo(r) {
  const x = L.items.find(i => i.tipo === "video" && i.seg.id === CJ.sid && refDe(i) === r.ref);
  if (x) return { conocido: true, sonido: sonidoDe(x), tras: x.toma.tras == null ? null : x.toma.tras, comentario: x.toma.comentario || "" };
  if ("voz" in r) return { conocido: true, sonido: sonidoDe({ toma: r }), tras: r.tras == null ? null : r.tras, comentario: r.comentario || "" };
  return { conocido: false, sonido: "mudo", tras: null, comentario: "" };
}

function abrirFragmento(v) {
  cambiarComentarioFragmento();                  // un comentario tecleado y sin confirmar no se pierde al cambiar de ficha
  const r = trozoInicial(v);
  CJ.frag = { archivo: v.archivo, entrada: r ? r.entrada_s : null, borrador: null, nuevo: false, otros: [] };
  pintarFragmento();
}

function ocultarFragmento() {
  cancelarAsa();
  cambiarComentarioFragmento();                  // ni al cerrar el panel (mover el cabezal cierra antes de que el campo pierda el foco)
  CJ.frag = null;
  verFragmento(false);
}

/** Enseña u oculta las dos partes del panel; con él, el inspector deja su sitio a los fragmentos. */
function verFragmento(si) {
  for (const id of ["#frag", "#frag-mas"]) { const p = $(id); if (p) p.hidden = !si; }
  for (const id of ["#inspector", "#sec-segs"]) { const p = $(id); if (p) p.hidden = si; }
}

function pct(x, dur) { return `${(dur ? limitar(x / dur * 100, 0, 100) : 0).toFixed(2)}%`; }

/** Coloca el rango, las asas y el texto de los tiempos (lo único que se mueve mientras se arrastra). */
function situarFragmento(entrada, salida, dur) {
  const rg = $("#frag-rango"), a1 = $("#frag-asa-entrada"), a2 = $("#frag-asa-salida");
  const e = pct(entrada, dur), s = pct(salida, dur);
  rg.style.left = e; rg.style.width = `${(Math.max(0, (salida - entrada) / (dur || 1)) * 100).toFixed(2)}%`;
  a1.style.left = e; a2.style.left = s;
  for (const [a, v] of [[a1, entrada], [a2, salida]]) {
    a.setAttribute("aria-valuemin", "0"); a.setAttribute("aria-valuemax", String(dur));
    a.setAttribute("aria-valuenow", String(v)); a.setAttribute("aria-valuetext", seg(v, 2));
  }
  $("#frag-tiempos").textContent = `De ${num(entrada, 2)} a ${num(salida, 2)} s · dura ${seg(salida - entrada, 2)}`;
}

function opcion(valor, texto) {
  const o = document.createElement("option");
  o.value = valor; o.textContent = texto;
  return o;
}

/** Rellena «Orden» con los clips del segmento (como `opcionesTras` de Escenas): en su hora, al principio o tras otro clip. */
function opcionesTrasFragmento(e, datos) {
  const sel = $("#frag-tras");
  sel.textContent = "";
  sel.append(opcion("", "En su hora"), opcion("inicio", "Al principio del segmento"));
  const propia = e.r ? e.r.ref : null;
  const otros = L.items.filter(i => i.tipo === "video" && i.seg.id === CJ.sid && !(i.toma && i.toma.ancla === "apertura") && refDe(i) !== propia);
  const actual = e.r ? datos.tras : CJ.frag.borrador.tras;
  const objeto = actual && typeof actual === "object" ? actual : null;
  let marcado = actual === "inicio" ? "inicio" : "";
  for (const i of otros) {
    const tm = i.toma, ref = refDe(i), ent = tm.trozo_entrada_s != null ? tm.trozo_entrada_s : tm.entrada_s;
    const f = fichaDe(tm.archivo);
    sel.append(opcion(ref, `Después de ${f && f.hora || ""} ${tm.archivo} (${num(ent, 1)} s)`.replace(/\s+/g, " ")));
    if (typeof actual === "string" && actual === ref) marcado = ref;
    if (objeto && objeto.archivo === tm.archivo && Math.abs(objeto.entrada_s - ent) < 0.6) marcado = ref;
  }
  if (objeto && !marcado) {                       // va tras un trozo que ya no está elegido
    marcado = `fuera:${objeto.archivo}`;
    sel.append(opcion(marcado, `Después de ${objeto.archivo} (${num(objeto.entrada_s, 1)} s) · ya no está elegido`));
  }
  if (!e.r && typeof actual === "string" && actual && actual !== "inicio" && actual !== marcado) CJ.frag.borrador.tras = "";   // el clip ya no está
  sel.value = marcado;
  sel.disabled = e.r ? !(e.r.estado === "elegido" && datos.conocido) : !e.dur;
  sel.title = e.r && sel.disabled ? "Solo un trozo elegido tiene sitio en el montaje" : "Dónde va en el montaje: en su hora (orden cronológico) o fuera de orden";
}

/** Una fila de la lista de fragmentos: su estado, de dónde a dónde va y lo que dura. */
function filaFragmento(z, elegida) {
  const b = document.createElement("button"), nombre = { elegido: "Elegido", propuesto: "Propuesto", descartado: "Descartado", borrador: "Sin añadir" }[z.estado];
  b.type = "button"; b.className = `frag-item${elegida ? " activo" : ""}`; b.dataset.ref = z.ref || "";
  b.setAttribute("role", "option"); b.setAttribute("aria-selected", String(elegida));
  for (const [clase, texto] of [[`punto ${z.estado}`, ""], ["rango-s", `${num(z.entrada_s, 1)} – ${num(z.salida_s, 1)} s`], ["dura", seg(z.salida_s - z.entrada_s, 1)], ["que", nombre]]) {
    const s = document.createElement("span"); s.className = clase; s.textContent = texto; b.append(s);
  }
  if (z.ref) b.addEventListener("click", () => elegirTrozoFragmento(z.ref));
  return b;
}

/** «Nuevo fragmento»: un rango por añadir de un vídeo que ya tiene otros. */
function nuevoFragmento() {
  const e = estadoFragmento();
  if (!e || !e.r) return;
  cambiarComentarioFragmento();
  CJ.frag.nuevo = true; CJ.frag.borrador = borradorInicial(e.v);
  irEnMonitor(CJ.frag.borrador.entrada_s, true);
  pintarFragmento();
}

/** Repinta el panel con el trozo que toca (o el borrador). Solo corre al elegir una ficha, al cambiar de trozo y al llegar material. */
function pintarFragmento() {
  const p = $("#frag");
  if (!p) return;
  const e = CJ.previa === null ? null : estadoFragmento();
  if (!e) { verFragmento(false); return; }
  verFragmento(true);
  const f = CJ.frag, c = CJ.cache.get(CJ.sid), { r, rs, dur } = e;
  const ocupado = (typeof EDL !== "undefined" && EDL.ocupado) || !!(c && c.estado === "cargando");
  p.classList.toggle("ocupado", ocupado); $("#frag-mas").classList.toggle("ocupado", ocupado);
  $("#frag-nombre").textContent = $("#frag-archivo").textContent = nombreSinExt(e.v.archivo);
  $("#frag-nombre").title = $("#frag-archivo").title = e.v.archivo;
  $("#frag-ficha").textContent = [e.v.hora, duracionFicha(dur), e.v.descripcion].filter(Boolean).join(" · ");
  $("#frag-ficha").title = e.v.descripcion || "";
  const datos = r ? datosDelTrozo(r) : null;
  // qué fragmento: los del vídeo y, si se está marcando otro, el nuevo
  const lista = $("#frag-trozo");
  lista.textContent = "";
  for (const z of rs) lista.append(filaFragmento(z, z === r));
  if (!r) lista.append(filaFragmento({ entrada_s: e.entrada, salida_s: e.salida, estado: "borrador" }, true));
  $("#frag-nuevo").disabled = !dur || !r;
  // la barra: el trozo que se edita y, más tenues, los demás del mismo vídeo
  const barra = $("#frag-barra"), rango = $("#frag-rango");
  barra.classList.toggle("sin-duracion", !dur);
  for (const x of f.otros) x.remove();
  f.otros = [];
  if (dur) {
    for (const z of rs) {
      if (z === r) continue;
      const i = document.createElement("i");
      i.className = `frag-otro ${z.estado}`;
      i.style.left = pct(z.entrada_s, dur); i.style.width = pct(z.salida_s - z.entrada_s, dur);
      i.title = `Otro fragmento (${z.estado}): clic para editarlo`;
      i.addEventListener("click", ev => { ev.stopPropagation(); if (performance.now() - CJ.finAsa > 150) elegirTrozoFragmento(z.ref); });
      barra.append(i); f.otros.push(i);
    }
  }
  rango.className = `frag-rango ${r ? r.estado : "borrador"}`;
  rango.title = r ? `${r.ref} · ${r.estado}` : "Rango por añadir al montaje";
  situarFragmento(e.entrada, e.salida, dur);
  // los controles
  const puesto = !!r && r.estado === "elegido", poner = $("#frag-anadir");
  poner.textContent = puesto ? "Quitar del montaje" : "Añadir al montaje";
  poner.title = puesto ? "Lo saca del montaje (queda descartado; se puede volver a añadir)" : r ? "Lo pone en el montaje, en su sitio" : "Pone este trozo en el montaje, en el sitio elegido";
  poner.classList.toggle("primario", !puesto);
  poner.disabled = !dur;
  const clip = clipElegidoDelCajon(), hayClip = itemsSeleccionados().length === 1 && itemsSeleccionados()[0].tipo !== "foto";
  $("#frag-probar").disabled = !clip; $("#frag-encima").disabled = !hayClip || !dur;
  $("#frag-probar").title = "Reproduce este vídeo en bucle con el largo del clip elegido y su música, sin cambiar nada todavía";
  $("#frag-encima").title = "Lo pone en pequeño, desde el inicio del fragmento, sobre el clip elegido (imagen dentro de imagen)";
  $("#frag-clip").textContent = clip ? `Elegido: ${nombreSinExt(clip.toma.archivo)}` : hayClip ? "El clip elegido es de otro segmento: solo se puede poner encima." : "Elige antes un clip en la línea de tiempo.";
  for (const est of FRAG_ESTADOS) {
    const b = $(`#frag-estado-${est}`);
    b.classList.toggle("activo", !!r && r.estado === est);
    b.setAttribute("aria-pressed", String(!!r && r.estado === est));
    b.disabled = !r;
    b.title = r ? FRAG_AYUDAS[est] : "Añádelo antes al montaje";
  }
  const voz = $("#frag-voz"), com = $("#frag-comentario");
  voz.value = r ? datos.sonido : f.borrador.voz ? "voz" : "mudo";
  voz.disabled = r ? !datos.conocido : !dur;
  if (voz.options) voz.options[1].disabled = !r;          // el ambiente es de lo que ya está en el montaje
  voz.title = r && !datos.conocido ? FRAG_SIN_DATOS : "Qué se oye del fragmento: nada, lo de alrededor bajo la música, o su voz (cuenta para las frases)";
  com.value = r ? datos.comentario : "";
  com.disabled = !r || !datos.conocido;
  com.title = !r ? "Disponible cuando el fragmento esté en el montaje" : !datos.conocido ? FRAG_SIN_DATOS : "Nota sobre este fragmento (no cambia el montaje)";
  opcionesTrasFragmento(e, datos);
}

/** Manda una edición del panel por la op `editar` y recarga la Línea; mientras tanto, la previsualización se queda. Si el motor la
 * rechaza, el mensaje sale en la barra de estado de la Línea (lo dice `aplicarEdicion`) y el panel vuelve a lo que hay. */
async function editarFragmento(cuerpo, entrada = null) {
  const f = CJ.frag;
  if (!f || (typeof EDL !== "undefined" && EDL.ocupado)) return false;
  const antes = f.entrada, nuevo = f.nuevo;
  if (cuerpo.accion === "nuevo") f.nuevo = false;
  if (entrada != null) f.entrada = entrada;          // por adelantado: el material nuevo puede llegar enseguida y ha de encontrar el trozo; si el motor no acepta, vuelve
  CJ.conservar = true;
  $("#frag").classList.add("ocupado");
  let ok = false;
  try { ok = await aplicarEdicion(cuerpo, cuerpo.refs || []); }
  finally { CJ.conservar = false; }
  if (!ok && CJ.frag === f) { f.nuevo = nuevo; if (entrada != null) f.entrada = antes; }
  if (CJ.frag) pintarFragmento();          // rechazado: lo de antes; aceptado: lo de antes hasta que llegue el material nuevo
  return ok;
}

/** El monitor, a un punto del vídeo (y reproduciendo si se pide). */
function irEnMonitor(t, reproducir = false) {
  const vm = videoPrevia();
  vm.currentTime = t;
  if (reproducir) vm.play().catch(() => {});
}

function elegirTrozoFragmento(ref) {
  const e = estadoFragmento(), z = e && e.rs.find(x => x.ref === ref);
  if (!z) return;
  CJ.frag.entrada = z.entrada_s; CJ.frag.nuevo = false;
  irEnMonitor(z.entrada_s, true);
  pintarFragmento();
}

function cambiarEstadoFragmento(estado) {
  const e = estadoFragmento();
  if (!e || !e.r || e.r.estado === estado) return false;
  return editarFragmento({ accion: "estado", refs: [e.r.ref], estado });
}

function cambiarVozFragmento() {
  const e = estadoFragmento();
  if (!e) return false;
  const modo = $("#frag-voz").value;
  if (!e.r) { CJ.frag.borrador.voz = modo === "voz"; return false; }
  return editarFragmento({ accion: "sonido", refs: [e.r.ref], modo });
}

function cambiarTrasFragmento() {
  const e = estadoFragmento(), valor = String($("#frag-tras").value || "");
  if (!e) return false;
  if (valor.startsWith("fuera:")) { pintarFragmento(); return false; }       // «ya no está elegido»: no es un destino
  if (!e.r) { CJ.frag.borrador.tras = valor; return false; }
  const refs = [e.r.ref];
  return editarFragmento(valor === "" ? { accion: "mover", refs, en_su_hora: true }
    : valor === "inicio" ? { accion: "mover", refs, inicio: true } : { accion: "mover", refs, tras: valor });
}

function cambiarComentarioFragmento() {
  const e = estadoFragmento();
  if (!e || !e.r) return false;
  const texto = String($("#frag-comentario").value || ""), datos = datosDelTrozo(e.r);
  if (!datos.conocido || texto.trim() === datos.comentario.trim()) return false;
  return editarFragmento({ accion: "comentario", refs: [e.r.ref], texto });
}

/** El botón principal: añade lo que no está en el montaje y quita lo que está. */
function anadirFragmento() {
  const e = estadoFragmento();
  if (!e || !e.dur) return false;
  if (e.r) return cambiarEstadoFragmento(e.r.estado === "elegido" ? "descartado" : "elegido");
  const b = CJ.frag.borrador, cuerpo = { accion: "nuevo", sid: CJ.sid, archivo: e.v.archivo, entrada_s: b.entrada_s, salida_s: b.salida_s };
  if (b.voz) cuerpo.voz = true;
  if (b.tras === "inicio") cuerpo.inicio = true; else if (b.tras) cuerpo.tras = b.tras;
  return editarFragmento(cuerpo, b.entrada_s);
}

// --- las asas ---------------------------------------------------------------------------------------------------------------
/** Entre qué valores se mueve el asa: el inicio no pasa del fin menos el mínimo, y el fin no baja del inicio más el mínimo (ni del vídeo). */
function limitesDeAsa(lado, e) {
  const [lo, hi] = lado === "entrada" ? [0, Math.max(0, e.salida - e.min)] : [Math.min(e.dur, e.entrada + e.min), e.dur];
  return [Math.ceil(lo * 100 - 1e-6) / 100, Math.floor(hi * 100 + 1e-6) / 100];       // las centésimas hacia dentro: ni menos del mínimo ni más allá del vídeo
}

const aCentesimas = t => Math.round(t * 100) / 100;

/** Dónde estaba el monitor (y si sonaba), para devolverlo ahí si el gesto se cancela o el motor lo rechaza. */
function monitorAhora() {
  const vm = videoPrevia();
  return { t: vm.currentTime, sonando: !vm.paused };
}

function restaurarMonitor(m) {
  const vm = videoPrevia();
  vm.currentTime = m.t;
  if (m.sonando) vm.play().catch(() => {}); else vm.pause();
}

function asaPulsar(ev, lado) {
  if (ev.button !== 0 || CJ.asa || (typeof EDL !== "undefined" && EDL.ocupado)) return;
  const e = estadoFragmento();
  if (!e || !e.dur) return;
  const el = $(`#frag-asa-${lado}`), r = $("#frag-barra").getBoundingClientRect();
  const g = { lado, el, e, sid: CJ.sid, archivo: e.v.archivo, x0: ev.clientX, ancho: r.width || 1, ini: lado === "entrada" ? e.entrada : e.salida, t: null, activo: false, id: ev.pointerId, raf: 0, previo: monitorAhora() };
  g.mover = x => asaMover(g, x);
  g.soltar = x => asaSoltar(g, x);
  g.cancelar = () => { if (CJ.asa === g) cancelarAsa(); };
  if (el && typeof el.addEventListener === "function") el.addEventListener("lostpointercapture", g.cancelar);
  CJ.asa = g;
  document.addEventListener("pointermove", g.mover);
  document.addEventListener("pointerup", g.soltar);
  document.addEventListener("pointercancel", g.cancelar);
  try { if (el && typeof el.setPointerCapture === "function") el.setPointerCapture(ev.pointerId); } catch (x) { /* sin captura */ }
}

function valorDeAsa(g, x) {
  const [lo, hi] = limitesDeAsa(g.lado, g.e);
  return aCentesimas(limitar(g.ini + (x - g.x0) / g.ancho * g.e.dur, lo, hi));
}

function asaMover(g, ev) {
  if (CJ.asa !== g) return;
  if (ev.buttons === 0 || CJ.sid !== g.sid || CJ.previa !== g.archivo) { cancelarAsa(); return; }      // sin botón pulsado, o ya es otro segmento o vídeo
  if (!g.activo) {
    if (Math.abs(ev.clientX - g.x0) < 1) return;
    g.activo = true;
    videoPrevia().pause();
  }
  g.t = valorDeAsa(g, ev.clientX);
  if (!g.raf) g.raf = requestAnimationFrame(() => { g.raf = 0; if (CJ.asa === g) pintarAsa(g); });
}

/** Lo único que se hace por fotograma al arrastrar: mover rango, asa y texto, y llevar el monitor al punto del asa. */
function pintarAsa(g) {
  situarFragmento(g.lado === "entrada" ? g.t : g.e.entrada, g.lado === "salida" ? g.t : g.e.salida, g.e.dur);
  videoPrevia().currentTime = g.t;
}

function limpiarAsa(g) {
  document.removeEventListener("pointermove", g.mover);
  document.removeEventListener("pointerup", g.soltar);
  document.removeEventListener("pointercancel", g.cancelar);
  if (g.el && typeof g.el.removeEventListener === "function") g.el.removeEventListener("lostpointercapture", g.cancelar);
  if (g.raf && typeof cancelAnimationFrame === "function") cancelAnimationFrame(g.raf);
  g.raf = 0;
  try { if (g.el && typeof g.el.releasePointerCapture === "function") g.el.releasePointerCapture(g.id); } catch (x) { /* ya soltada */ }
  if (g.el && typeof g.el.blur === "function") g.el.blur();       // el foco es para el teclado: tras arrastrar con el puntero, Espacio y Ctrl+Z vuelven a la Línea
  if (CJ.asa === g) CJ.asa = null;
}

/** Escape, `pointercancel` o captura perdida: el asa vuelve a su sitio sin llamar a nada. */
function cancelarAsa() {
  const g = CJ.asa;
  if (!g) return false;
  limpiarAsa(g);
  if (g.activo) { restaurarMonitor(g.previo); pintarFragmento(); }
  return true;
}

function asaSoltar(g, ev) {
  if (CJ.asa !== g) return;
  if (g.activo && ev && ev.clientX != null) g.t = valorDeAsa(g, ev.clientX);
  const mismo = CJ.sid === g.sid && CJ.previa === g.archivo;
  limpiarAsa(g);
  CJ.finAsa = performance.now();
  if (!g.activo || !mismo || Math.abs(g.t - g.ini) < 0.005) {                    // sin moverse o sin cambio: nada que mandar
    if (g.activo) { if (mismo) restaurarMonitor(g.previo); pintarFragmento(); }
    return;
  }
  confirmarAsa(g.lado, g.t, g.previo);
}

/** Aplica un valor nuevo de inicio o fin: un `ajustar` (una sola edición) o, sin trozos, el borrador. El monitor enseña el cambio:
 * el principio del rango, o el último segundo y medio antes del fin (como Escenas). */
async function confirmarAsa(lado, t, previo = monitorAhora()) {
  const e = estadoFragmento();
  if (!e) return false;
  const ent = lado === "entrada" ? t : e.entrada, sal = lado === "salida" ? t : e.salida;
  irEnMonitor(lado === "entrada" ? ent : Math.max(ent, sal - 1.5), true);
  if (!e.r) {
    CJ.frag.borrador.entrada_s = ent; CJ.frag.borrador.salida_s = sal;
    pintarFragmento();
    return true;
  }
  const ok = await editarFragmento({ accion: "ajustar", refs: [e.r.ref], [lado]: t }, ent);
  if (!ok && CJ.previa !== null) restaurarMonitor(previo);               // el motor no lo acepta: el monitor vuelve a donde estaba
  return ok;
}

/** ← y → con el asa enfocada: 0,1 s (con Mayús, 1 s); Inicio y Fin, hasta el límite. Cada pulsación es una edición. */
function asaTecla(ev, lado) {
  const d = ev.key === "ArrowLeft" ? -1 : ev.key === "ArrowRight" ? 1 : 0, extremo = ev.key === "Home" ? 0 : ev.key === "End" ? 1 : -1;
  if ((!d && extremo < 0) || CJ.asa || ev.ctrlKey || ev.metaKey || ev.altKey || (typeof EDL !== "undefined" && EDL.ocupado)) return;
  const e = estadoFragmento();
  if (!e || !e.dur) return;
  if (typeof ev.preventDefault === "function") ev.preventDefault();
  const [lo, hi] = limitesDeAsa(lado, e), actual = lado === "entrada" ? e.entrada : e.salida;
  const t = extremo >= 0 ? (extremo ? hi : lo) : aCentesimas(limitar(actual + d * (ev.shiftKey ? FRAG_PASO_GRANDE_S : FRAG_PASO_S), lo, hi));
  if (Math.abs(t - actual) >= 0.005) confirmarAsa(lado, t);
}

/** Clic en la barra: el monitor va a ese punto del vídeo (no tras soltar un asa). */
function clicBarraFragmento(ev) {
  if (performance.now() - CJ.finAsa < 150) return;
  const e = estadoFragmento();
  if (!e || !e.dur) return;
  const r = $("#frag-barra").getBoundingClientRect();
  if (!r.width) return;
  irEnMonitor(limitar((ev.clientX - r.left) / r.width, 0, 1) * e.dur);
}

function iniciarFragmento() {
  const ap = (id, tipo, f) => { const e = $(id); if (e) e.addEventListener(tipo, f); };
  for (const est of FRAG_ESTADOS) ap(`#frag-estado-${est}`, "click", () => cambiarEstadoFragmento(est));
  ap("#frag-voz", "change", cambiarVozFragmento);
  ap("#frag-tras", "change", cambiarTrasFragmento);
  ap("#frag-comentario", "change", cambiarComentarioFragmento);
  ap("#frag-nuevo", "click", nuevoFragmento);
  ap("#frag-cerrar", "click", () => cerrarPrevia());
  ap("#frag-play", "click", () => { const vm = videoPrevia(); if (vm.paused) vm.play().catch(() => {}); else vm.pause(); });
  ap("#frag-probar", "click", () => { const e = estadoFragmento(); if (e) probarFicha(e.v); });
  ap("#frag-anadir", "click", anadirFragmento);
  ap("#frag-barra", "click", clicBarraFragmento);
  for (const lado of ["entrada", "salida"]) {
    ap(`#frag-asa-${lado}`, "pointerdown", ev => asaPulsar(ev, lado));
    ap(`#frag-asa-${lado}`, "keydown", ev => asaTecla(ev, lado));
  }
}

function iniciarCajon() {
  const b = $("#tl-cajon"), lista = $("#cajon-lista");
  if (!b || !lista) return;
  b.addEventListener("click", () => alternarCajon());
  const usar = $("#cajon-usar"), parar = $("#cajon-parar");
  if (usar) usar.addEventListener("click", () => usarAqui());
  if (parar) parar.addEventListener("click", () => cerrarPrevia());
  const filtro = $("#cajon-filtro");
  if (filtro) for (const x of Array.from(filtro.children)) x.addEventListener("click", () => filtrarCajon(x.dataset.filtro));
  const busca = $("#cajon-buscar");
  if (busca) {
    busca.addEventListener("input", () => buscarEnCajon(busca.value));
    busca.addEventListener("keydown", ev => {
      if (ev.key !== "Escape") return;
      if (busca.value) { busca.value = ""; buscarEnCajon(""); } else busca.blur();
      ev.preventDefault(); ev.stopPropagation();
    });
  }
  const repintar = () => {                    // un solo repintado por fotograma, aunque lleguen muchos eventos
    if (!CJ.abierto || CJ.raf) return;
    CJ.raf = requestAnimationFrame(() => { CJ.raf = 0; if (CJ.abierto) pintarFichasVisibles(); });
  };
  lista.addEventListener("scroll", repintar);
  window.addEventListener("resize", repintar);
  iniciarFragmento();
  alternarCajon(leerCajon(), false);
}
iniciarCajon();
