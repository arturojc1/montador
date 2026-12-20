// Compilar desde la app: botón «Compilar ▾» en la cabecera (previa 540p o final), barra de progreso, cancelar y aviso
// de fin con «Abrir carpeta». «Exportar…» abre el diálogo de perfil, alcance y extras (`#exportar`). Solo existe en la app (EN_APP): en la web no hace nada. Va después de estudio.js y usa
// sus globales (EN_APP, pedir, st, $).
// Eventos de Rust: `tarea-progreso` {tipo, evento: {paso, i, n, id} | {hecho_s, total_s}} y
// `tarea-fin` {tipo, ok, resultado | error, incompleta?}. Comandos: compilar, cancelar_tarea, tarea_en_curso, abrir_carpeta.
"use strict";

const TIPOS_COMPILAR = ["previa", "final"];
const PASOS_COMPILAR = {
  unir: "uniendo", recortar: "recortando el tramo", copia1080: "copia 1080p", previa: "previsualización 540p",
  movil: "versión móvil", mlt: "proyecto de Shotcut", capitulos: "capítulos", miniaturas: "miniaturas",
};
const COMP = { instalado: false, enCurso: null, paso: null, hecho: 0, carpeta: null, consultando: false, vaciando: false };
/** Tramo (% de toda la tarea) de cada paso; `segmento` se reparte a partes iguales entre sus i de n. La barra no retrocede. */
const TRAMOS_COMPILAR = {
  previa: { segmento: [0, 90], unir: [90, 100] },
  final: { segmento: [0, 60], unir: [60, 72], recortar: [72, 78], copia1080: [78, 88], previa: [88, 93], movil: [93, 97],
           mlt: [97, 98], capitulos: [98, 99], miniaturas: [99, 100] },
};

function invocarCompilar(nombre, args) { return window.__TAURI__.core.invoke(nombre, args); }
function carpetaDe(ruta) { const i = String(ruta || "").lastIndexOf("/"); return i > 0 ? ruta.slice(0, i) : null; }
function nombreDe(ruta) { return String(ruta || "").split("/").pop(); }

/** «Compilando: segmento 2 de 4 · 38 %» y el porcentaje global de la barra (0–100) según el tipo, el paso y su avance. */
function textoProgreso(paso, hecho, tipo) {
  const frac = limitar(hecho || 0, 0, 1);
  const tramos = TRAMOS_COMPILAR[tipo] || TRAMOS_COMPILAR.previa;
  let etq = "preparando", pct = 0, conPct = false;
  if (paso && paso.paso) {
    const t = tramos[paso.paso];
    const parte = paso.paso === "segmento" ? (paso.i - 1 + frac) / paso.n : frac;
    etq = paso.paso === "segmento" ? `segmento ${paso.i} de ${paso.n}` : (PASOS_COMPILAR[paso.paso] || paso.paso);
    if (t) { pct = t[0] + (t[1] - t[0]) * parte; conPct = true; }
  }
  const p = Math.round(pct);
  return { texto: `Compilando: ${etq}${conPct ? ` · ${p} %` : ""}`, pct: p };
}

function pintarCompilar() {
  const en = !!COMP.enCurso;
  $("#compilar-boton").disabled = en;
  $("#compilar-menu").hidden = true;
  $("#compilar-barra").hidden = !en;
  $("#compilar-cancelar").hidden = !en;
  if (en) {
    const t = textoProgreso(COMP.paso, COMP.hecho, COMP.enCurso);
    $("#compilar-texto").textContent = t.texto;
    $("#compilar-relleno").style.width = t.pct + "%";
  }
}

function progresoCompilar(carga) {
  if (!carga || !TIPOS_COMPILAR.includes(carga.tipo)) return;
  const e = carga.evento || {};
  if (!COMP.enCurso) COMP.enCurso = carga.tipo;
  if (e.paso) { COMP.paso = e; COMP.hecho = 0; }
  else if (e.total_s > 0) COMP.hecho = e.hecho_s / e.total_s;
  pintarCompilar();
}

function mostrarFinCompilar(texto, { error = false, detalle = null, carpeta = null } = {}) {
  COMP.carpeta = carpeta;
  const fin = $("#compilar-fin");
  fin.hidden = false;
  fin.classList.toggle("error", error);
  $("#compilar-fin-texto").textContent = texto;
  const d = $("#compilar-fin-detalle");
  d.textContent = detalle || "";
  d.hidden = !detalle;
  $("#compilar-carpeta").hidden = !carpeta;
}

function finCompilar(carga) {
  if (!carga || !TIPOS_COMPILAR.includes(carga.tipo)) return;
  COMP.enCurso = null; COMP.paso = null; COMP.hecho = 0;
  $("#compilar-cancelar").disabled = false;
  pintarCompilar();
  if (carga.ok) {
    const r = carga.resultado || {};
    if (carga.tipo === "final") {
      const lista = archivosEscritos(r);
      const avisos = (r.avisos || []).map(a => `Aviso: ${a}`);
      const detalle = [lista.length > 1 ? "Archivos escritos:" : null, ...(lista.length > 1 ? lista.map(a => "  " + nombreDe(a)) : []), ...avisos]
        .filter(x => x !== null).join("\n");
      mostrarFinCompilar(`Exportación lista: ${nombreDe(lista[0])}`, { carpeta: carpetaDe(lista[0]), detalle: detalle || null });
    } else mostrarFinCompilar(`Previa lista: ${nombreDe(r.salida)}`, { carpeta: carpetaDe(r.salida) });
  } else if (carga.error === "cancelado") {
    mostrarFinCompilar("Compilación cancelada", { detalle: carga.incompleta || null, carpeta: carpetaDeAviso(carga.incompleta) });
  } else {
    mostrarFinCompilar(`No se pudo compilar: ${carga.error}`,
      { error: true, detalle: carga.incompleta || null, carpeta: carpetaDeAviso(carga.incompleta) });
  }
}

/** La carpeta de la primera ruta absoluta del aviso de «versión a medias», si lo hay. */
function carpetaDeAviso(aviso) {
  const m = /: (\/[^\n]+)/.exec(String(aviso || ""));
  return m ? carpetaDe(m[1]) : null;
}

/** Lo que devuelve `compilar` cuando Rust pregunta por la final y se contesta que no (no es un fallo). */
const FINAL_NO_CONFIRMADA = "la versión final no se ha confirmado";

async function lanzarCompilar(tipo, args) {
  if (COMP.enCurso || COMP.vaciando) return;
  COMP.vaciando = true;
  let motivo;
  try { motivo = await vaciarPendiente(); } finally { COMP.vaciando = false; }   // lo pendiente va a disco antes de compilar
  if (motivo) { mostrarFinCompilar(`No se pudo compilar: ${motivo}`, { error: true }); return; }
  if (COMP.enCurso) return;
  COMP.enCurso = tipo; COMP.paso = null; COMP.hecho = 0;
  $("#compilar-fin").hidden = true;
  $("#compilar-cancelar").disabled = false;
  pintarCompilar();
  try {
    await invocarCompilar("compilar", { tipo, ...(args || {}) });
  } catch (e) {
    // si Rust no la ha lanzado (otra tarea en curso, por ejemplo) no hay `tarea-fin`: se vuelve al reposo aquí
    if (COMP.enCurso === tipo && !COMP.paso) { COMP.enCurso = null; pintarCompilar(); }
    if (String(e) !== FINAL_NO_CONFIRMADA) mostrarFinCompilar(`No se pudo compilar: ${e}`, { error: true });
  }
}

async function compilarPrevia() { await lanzarCompilar("previa"); }

/** Los archivos que escribió la exportación, el máster primero: `rutas` del resultado de `montador final`. */
function archivosEscritos(r) {
  const rutas = (r && r.rutas) || {};
  const lista = [];
  for (const k of ["final", "copia1080", "previa", "movil", "mlt", "capitulos"]) if (rutas[k]) lista.push(rutas[k]);
  if (Array.isArray(rutas.miniaturas)) lista.push(...rutas.miniaturas);
  return lista;
}

// --- el diálogo «Exportar…» -------------------------------------------------------------------------------------------
const CLAVE_EXPORTAR = "estudio.exportar";
/** En el orden en que el motor los hace; los marcados se envían siempre como lista explícita. */
const EXTRAS_EXPORTAR = ["copia1080", "previa", "movil", "mlt", "capitulos", "miniaturas"];
const EXTRAS_EXPORTAR_DEFECTO = ["copia1080", "capitulos", "miniaturas"];
/** Lo elegido en el diálogo. `segmentos` y `total` salen de la Línea; `tiempos` de /api/tiempos_render. */
const EXP = { perfil: "4k", alcance: "todo", segmento: null, extras: new Set(EXTRAS_EXPORTAR_DEFECTO), segmentos: [], total: 0, tiempos: null, seq: 0 };

/** Perfil y extras recordados (el alcance no se recuerda); lo que falte o esté roto, los valores por defecto. */
function recordadoExportar() {
  let g = null;
  try { g = JSON.parse(localStorage.getItem(CLAVE_EXPORTAR)); } catch (e) { /* sin guardar o roto */ }
  const vale = g && typeof g === "object";
  EXP.perfil = vale && (g.perfil === "4k" || g.perfil === "1080") ? g.perfil : "4k";
  EXP.extras = new Set(vale && Array.isArray(g.extras) ? g.extras.filter(x => EXTRAS_EXPORTAR.includes(x)) : EXTRAS_EXPORTAR_DEFECTO);
}

function guardarExportar() {
  try { localStorage.setItem(CLAVE_EXPORTAR, JSON.stringify({ perfil: EXP.perfil, extras: EXTRAS_EXPORTAR.filter(x => EXP.extras.has(x)) })); }
  catch (e) { /* sin almacenamiento */ }
}

/** «1:40» o «0:12,5» (las décimas solo si las hay): el mismo formato que el diálogo nativo de Rust. */
function minutosSegundos(s) {
  const d = Math.round(Math.max(s || 0, 0) * 10), t = Math.floor(d / 10), dec = d % 10;
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}${dec ? "," + dec : ""}`;
}

/** «unos 4 min», «menos de 1 min», «1 h 5 min». */
function tiempoAproximado(s) {
  if (s < 30) return "menos de 1 min";
  const m = Math.round(s / 60);
  return m < 60 ? `unos ${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

/** Las marcas, si delimitan un tramo exportable (el motor exige al menos 1 s). */
function marcasExportar() {
  return typeof hayMarcas === "function" && hayMarcas() && L.marcas.b - L.marcas.a >= 1 ? { a: L.marcas.a, b: L.marcas.b } : null;
}

/** Lo que se puede elegir ahora: la copia solo con 4K, los capítulos solo con «todo», el tramo solo con marcas. */
function disponibleExportar() {
  return {
    segmento: EXP.segmentos.length > 0,
    tramo: !!marcasExportar(),
    copia1080: EXP.perfil === "4k",
    capitulos: EXP.alcance === "todo",
  };
}

/** El alcance que de verdad se exporta (si el elegido ya no está disponible, «todo»). */
function alcanceExportar() {
  const d = disponibleExportar();
  return (EXP.alcance === "segmento" && !d.segmento) || (EXP.alcance === "tramo" && !d.tramo) ? "todo" : EXP.alcance;
}

/** Lo que `compilar` espera en `opciones`; los extras desactivados no se envían. */
function opcionesExportar() {
  const alcance = alcanceExportar(), d = disponibleExportar();
  const o = { perfil: EXP.perfil, alcance };
  if (alcance === "segmento") o.segmento = EXP.segmento;
  if (alcance === "tramo") { const m = marcasExportar(); o.desde = m.a; o.hasta = m.b; }
  o.extras = EXTRAS_EXPORTAR.filter(x => EXP.extras.has(x) && (x !== "copia1080" || d.copia1080) && (x !== "capitulos" || d.capitulos));
  return o;
}

function duracionExportar() {
  const alcance = alcanceExportar();
  if (alcance === "segmento") { const s = EXP.segmentos.find(x => x.id === EXP.segmento); return s ? s.duracion_s : 0; }
  if (alcance === "tramo") { const m = marcasExportar(); return m.b - m.a; }
  return EXP.total || 0;
}

function textoEstimacion() {
  const dur = duracionExportar(), f = EXP.tiempos && EXP.tiempos[EXP.perfil];
  const partes = [];
  if (dur > 0) partes.push(`Duración: ${minutosSegundos(dur)}`);
  if (dur > 0 && typeof f === "number" && f > 0) partes.push(`el render tardará ${tiempoAproximado(dur * f)} (según el último)`);
  else partes.push("4K tarda unas 3-4 veces más que 1080p");
  return partes.join(" · ");
}

function pintarExportar() {
  const d = disponibleExportar(), alcance = alcanceExportar(), m = marcasExportar();
  $("#exp-perfil-4k").checked = EXP.perfil === "4k";
  $("#exp-perfil-1080").checked = EXP.perfil === "1080";
  $("#exp-alcance-todo").checked = alcance === "todo";
  $("#exp-alcance-segmento").checked = alcance === "segmento";
  $("#exp-alcance-segmento").disabled = !d.segmento;
  $("#exp-alcance-tramo").checked = alcance === "tramo";
  $("#exp-alcance-tramo").disabled = !d.tramo;
  $("#exp-segmento").disabled = alcance !== "segmento";
  $("#exp-tramo-texto").textContent = m ? `Entre las marcas (${minutosSegundos(m.a)}–${minutosSegundos(m.b)})` : "Entre las marcas (pon una entrada y una salida)";
  for (const x of EXTRAS_EXPORTAR) $("#exp-extra-" + x).checked = EXP.extras.has(x);
  $("#exp-extra-copia1080").disabled = !d.copia1080;
  $("#exp-extra-capitulos").disabled = !d.capitulos;
  $("#exp-estimacion").textContent = textoEstimacion();
}

/** Los segmentos que se pueden exportar solos: sin errores (falta material, sin tramo…) y con duración. */
function segmentosExportables(segmentos) {
  return (segmentos || []).filter(s => s && !(s.errores && s.errores.length) && s.duracion_s > 0);
}

function llenarSegmentosExportar() {
  const ids = EXP.segmentos.map(s => s.id);
  if (!ids.includes(EXP.segmento)) EXP.segmento = ids.length ? ids[0] : null;
  const ops = EXP.segmentos.map(s => { const o = document.createElement("option"); o.value = s.id; o.textContent = s.titulo || s.id; return o; });
  $("#exp-segmento").replaceChildren(...ops);
  $("#exp-segmento").value = EXP.segmento || "";
}

/** Abre el diálogo ya con lo recordado; los datos de la Línea y los tiempos llegan después y repintan (no se espera a nada). */
async function abrirExportar() {
  if (COMP.enCurso || COMP.consultando || COMP.vaciando) return;
  $("#compilar-menu").hidden = true;
  const seq = ++EXP.seq;
  recordadoExportar();
  EXP.alcance = "todo"; EXP.tiempos = null;
  const datos = (typeof L !== "undefined" && L.datos) || null;
  EXP.segmentos = datos ? segmentosExportables(datos.segmentos) : []; EXP.total = datos ? datos.duracion_s || 0 : 0;
  llenarSegmentosExportar();
  pintarExportar();
  const dlg = $("#exportar");
  if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
  const [t, l] = await Promise.all([pedirSeguro("GET", "/api/tiempos_render"), datos ? null : pedirSeguro("GET", "/api/linea")]);
  if (seq !== EXP.seq) return;                                         // se reabrió mientras llegaba
  if (t.status === 200) EXP.tiempos = t.d;
  if (l && l.status === 200 && l.d) { EXP.segmentos = segmentosExportables(l.d.segmentos); EXP.total = l.d.duracion_s || 0; llenarSegmentosExportar(); }
  pintarExportar();
}

function cerrarExportar() {
  const dlg = $("#exportar");
  if (typeof dlg.close === "function") dlg.close(); else dlg.removeAttribute("open");
}

/** «Exportar» del diálogo: recuerda perfil y extras, cierra y lanza. */
async function confirmarExportar() {
  const opciones = opcionesExportar();
  guardarExportar();
  cerrarExportar();
  await exportarAhora(opciones);
}

/** La final: el diálogo de confirmación lo muestra Rust dentro de `compilar` (esta página no puede saltárselo); aquí solo
 *  se averigua si hay una previa al día para que el diálogo lo avise. */
async function exportarAhora(opciones) {
  if (COMP.enCurso || COMP.consultando || COMP.vaciando) return;
  COMP.consultando = true;
  let avisoPrevia = true;
  try {
    const motivo = await vaciarPendiente();          // `previa_al_dia` se consulta con todo ya en disco
    if (motivo) { mostrarFinCompilar(`No se pudo compilar: ${motivo}`, { error: true }); return; }
    const r = await pedirSeguro("GET", "/api/previa");
    avisoPrevia = !(r.status === 200 && r.d && r.d.al_dia !== false);
  } catch (e) { avisoPrevia = true;   // sin saberlo, el diálogo avisa
  } finally { COMP.consultando = false; }
  await lanzarCompilar("final", { avisoPrevia, opciones });
}

/** Un cambio en una casilla o botón del diálogo: `aplicar` actualiza `EXP` y se repinta. */
function enlazarExportar(id, aplicar) {
  const el = $(id);
  el.addEventListener("change", () => { aplicar(el); pintarExportar(); });
}

function instalarExportar() {
  enlazarExportar("#exp-perfil-4k", el => { if (el.checked) EXP.perfil = "4k"; });
  enlazarExportar("#exp-perfil-1080", el => { if (el.checked) EXP.perfil = "1080"; });
  enlazarExportar("#exp-alcance-todo", el => { if (el.checked) EXP.alcance = "todo"; });
  enlazarExportar("#exp-alcance-segmento", el => { if (el.checked) EXP.alcance = "segmento"; });
  enlazarExportar("#exp-alcance-tramo", el => { if (el.checked) EXP.alcance = "tramo"; });
  enlazarExportar("#exp-segmento", el => { EXP.segmento = el.value || null; });
  for (const x of EXTRAS_EXPORTAR) enlazarExportar("#exp-extra-" + x, el => { if (el.checked) EXP.extras.add(x); else EXP.extras.delete(x); });
  $("#exp-ok").addEventListener("click", confirmarExportar);
  $("#exp-cancelar").addEventListener("click", cerrarExportar);
}

async function cancelarCompilar() {
  $("#compilar-cancelar").disabled = true;      // la cancelación tarda (TERM y, si hace falta, KILL); llega `tarea-fin`
  try { await invocarCompilar("cancelar_tarea"); } catch (e) { $("#compilar-cancelar").disabled = false; }
}

async function abrirCarpetaCompilar() {
  if (!COMP.carpeta) return;
  try { await invocarCompilar("abrir_carpeta", { ruta: COMP.carpeta }); }
  catch (e) { $("#compilar-fin-detalle").textContent = String(e); $("#compilar-fin-detalle").hidden = false; }
}

async function instalarCompilar() {
  if (!EN_APP || COMP.instalado) return;
  COMP.instalado = true;
  $("#compilar").hidden = false;
  $("#compilar-boton").addEventListener("click", () => {
    if (COMP.enCurso) return;
    const m = $("#compilar-menu"); m.hidden = !m.hidden;
  });
  $("#compilar-previa").addEventListener("click", compilarPrevia);
  $("#compilar-exportar").addEventListener("click", abrirExportar);
  instalarExportar();
  $("#compilar-cancelar").addEventListener("click", cancelarCompilar);
  $("#compilar-carpeta").addEventListener("click", abrirCarpetaCompilar);
  $("#compilar-fin-cerrar").addEventListener("click", () => { $("#compilar-fin").hidden = true; });
  document.addEventListener("click", e => {
    if (!(e.target && e.target.closest && e.target.closest(".compilar-selector"))) $("#compilar-menu").hidden = true;
  });
  document.addEventListener("keydown", e => { if (e.key === "Escape") $("#compilar-menu").hidden = true; });
  const ev = window.__TAURI__.event;
  if (ev && typeof ev.listen === "function") {
    ev.listen("tarea-progreso", e => progresoCompilar(e.payload));
    ev.listen("tarea-fin", e => finCompilar(e.payload));
  }
  pintarCompilar();
  try {
    const t = await invocarCompilar("tarea_en_curso");
    if (TIPOS_COMPILAR.includes(t) && !COMP.enCurso) { COMP.enCurso = t; pintarCompilar(); }
  } catch (e) { /* sin tarea */ }
}

instalarCompilar();
