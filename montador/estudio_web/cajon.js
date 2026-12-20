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
  const b = document.createElement("button");
  b.type = "button";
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
  b.addEventListener("click", () => previsualizarFicha(v));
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

function previsualizarFicha(v, desde = inicioDePrevia(v)) {
  if (!v.proxy) { const a = $("#lin-aviso"); if (a) { a.textContent = `${v.archivo}: sin proxy`; a.hidden = false; } return; }
  pausarLinea();
  const vm = videoPrevia(), src = url(v.proxy);
  CJ.previa = v.archivo;                  // por clave: sigue marcada la ficha aunque la lista se recargue
  marcarActiva();
  if (vm.dataset.src !== src) { vm.dataset.src = src; vm.src = src; }
  vm.muted = false; vm.loop = false;
  const ir = () => { vm.currentTime = desde; vm.play().catch(() => {}); };
  if (vm.readyState >= 1) ir(); else vm.addEventListener("loadedmetadata", ir, { once: true });
  vm.hidden = false;
  const a = $("#lin-aviso");
  if (a) { a.textContent = v.archivo; a.title = `Material: ${v.archivo}`; a.hidden = false; }
  const t = $("#cajon-titulo");
  if (t) t.textContent = `Material · ${v.archivo}`;            // el nombre entero, aunque el aviso del monitor se recorte
}

/** Quita la previsualización del material (al mover el cabezal, reproducir o cerrar el cajón). */
function cerrarPrevia() {
  if (!CJ.previa) return;
  CJ.previa = null;
  const vm = videoPrevia();
  vm.pause(); vm.hidden = true;
  if (CJ.segmento) $("#cajon-titulo").textContent = `Material · ${CJ.segmento.titulo || CJ.segmento.id}`;
  const a = $("#lin-aviso");
  if (a) { a.textContent = ""; a.hidden = true; }
  marcarActiva();
}

function marcarActiva() {
  for (const e of CJ.els.values()) e.classList.toggle("activa", CJ.previa !== null && e.dataset.archivo === CJ.previa);
}

/** Resalta (como alternativas) las fichas de estos archivos; la Tarea 3 lo llama con el clip elegido. */
function resaltarFichas(archivos) {
  CJ.resaltadas = new Set(archivos || []);
  for (const e of CJ.els.values()) e.classList.toggle("alternativa", CJ.resaltadas.has(e.dataset.archivo));
}

function iniciarCajon() {
  const b = $("#tl-cajon"), lista = $("#cajon-lista");
  if (!b || !lista) return;
  b.addEventListener("click", () => alternarCajon());
  const repintar = () => {                    // un solo repintado por fotograma, aunque lleguen muchos eventos
    if (!CJ.abierto || CJ.raf) return;
    CJ.raf = requestAnimationFrame(() => { CJ.raf = 0; if (CJ.abierto) pintarFichasVisibles(); });
  };
  lista.addEventListener("scroll", repintar);
  window.addEventListener("resize", repintar);
  alternarCajon(leerCajon(), false);
}
iniciarCajon();
