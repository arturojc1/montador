// Compilar desde la app: botón «Compilar ▾» en la cabecera (previa 540p o final), barra de progreso, cancelar y aviso
// de fin con «Abrir carpeta». «Exportar…» abre el diálogo de perfil, alcance y extras (`#exportar`). Solo existe en la app (EN_APP): en la web no hace nada. Va después de estudio.js y usa
// sus globales (EN_APP, pedir, st, $).
// Eventos de Rust: `tarea-progreso` {tipo, evento: {paso, i, n, id} | {hecho_s, total_s}} y
// `tarea-fin` {tipo, ok, resultado | error, incompleta?}, `tarea-cola` {cola: [{id, tipo, texto}]}. Los de avance traen a veces
// `memoria` {usada, tope} y todos pueden traer `mensaje` (texto para el registro). Comandos: compilar (si hay una tarea en curso
// Rust la encola), cancelar_tarea, tarea_en_curso, abrir_carpeta, quitar_de_cola, cola_de_tareas.
"use strict";

const TIPOS_COMPILAR = ["previa", "final"];
const PASOS_COMPILAR = {
  unir: "uniendo", recortar: "recortando el tramo", copia1080: "copia 1080p", previa: "previsualización 540p",
  movil: "versión móvil", mlt: "proyecto de Shotcut", capitulos: "capítulos", subtitulos: "subtítulos", miniaturas: "miniaturas",
  volumen: "ajustando el volumen",
};
const COMP = { instalado: false, enCurso: null, paso: null, hecho: 0, carpeta: null, consultando: false, vaciando: false,
  registro: null, registroFinal: null, cola: [], reloj: null, quitando: null };
const CLAVE_REGISTRO = "estudio.registro";
const MAX_LINEAS_REGISTRO = 500;
/** Tramo (% de toda la tarea) de cada paso; `segmento` se reparte a partes iguales entre sus i de n. La barra no retrocede. */
const TRAMOS_COMPILAR = {
  previa: { segmento: [0, 90], unir: [90, 100] },
  final: { segmento: [0, 60], unir: [60, 72], recortar: [72, 76], volumen: [76, 78], copia1080: [78, 88], previa: [88, 93], movil: [93, 97],
           mlt: [97, 98], capitulos: [98, 99], subtitulos: [98, 99], miniaturas: [99, 100] },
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

// --- el registro de la tarea en curso ---------------------------------------------------------------------------------
function registroAbierto() {
  try { return localStorage.getItem(CLAVE_REGISTRO) === "1"; } catch (e) { return false; }
}

function guardarRegistroAbierto(abierto) {
  try { localStorage.setItem(CLAVE_REGISTRO, abierto ? "1" : "0"); } catch (e) { /* sin almacenamiento */ }
}

function dosCifras(n) { return String(n).padStart(2, "0"); }

/** Un registro nuevo para la tarea que empieza: sin líneas, reloj a cero. */
function nuevoRegistro() {
  COMP.registro = { lineas: [], inicio: Date.now(), fin: null, pct: 0, memoria: null };
  pintarRegistro();
}

function lineaDeRegistro(l) { return `${l.hora}  ${l.texto}`; }

/** Añade una línea con la hora de ahora (máx. 500) y repinta el panel si está abierto. */
function anadirLinea(texto) {
  const r = COMP.registro;
  if (!r || !texto) return;
  const d = new Date();
  r.lineas.push({ hora: `${dosCifras(d.getHours())}:${dosCifras(d.getMinutes())}`, texto: String(texto) });
  if (r.lineas.length > MAX_LINEAS_REGISTRO) r.lineas.splice(0, r.lineas.length - MAX_LINEAS_REGISTRO);
  pintarRegistro();
}

function gigas(bytes) { return (bytes / 1024 ** 3).toFixed(1).replace(".", ","); }

/** «Transcurrido 4:12 · Quedan ~8 min · Memoria 3,4 de 9,5 GB»; el restante solo con ≥ 3 % y ≥ 20 s (y la tarea en curso). */
function textoCabeceraRegistro(ahora) {
  const r = COMP.registro;
  if (!r) return "";
  const fin = r.fin !== null;
  const s = Math.max(((fin ? r.fin : ahora) - r.inicio) / 1000, 0), t = Math.floor(s);
  const partes = [`Transcurrido ${Math.floor(t / 60)}:${dosCifras(t % 60)}`];
  if (!fin && r.pct >= 3 && s >= 20) {
    const resto = s * (100 - r.pct) / r.pct;
    partes.push(resto < 60 ? "Quedan menos de 1 min" : `Quedan ~${Math.round(resto / 60)} min`);
  }
  const m = r.memoria;
  if (m && m.usada >= 0) partes.push(m.tope > 0 ? `Memoria ${gigas(m.usada)} de ${gigas(m.tope)} GB` : `Memoria ${gigas(m.usada)} GB`);
  return partes.join(" · ");
}

function pintarCabeceraRegistro() {
  if (COMP.registro) $("#registro-cabecera").textContent = textoCabeceraRegistro(Date.now());
}

/** El reloj solo corre con el panel abierto y una tarea en curso. */
function ajustarReloj() {
  const debe = registroAbierto() && !!COMP.enCurso;
  if (debe && COMP.reloj === null) COMP.reloj = setInterval(pintarCabeceraRegistro, 1000);
  else if (!debe && COMP.reloj !== null) { clearInterval(COMP.reloj); COMP.reloj = null; }
}

const ESPERA_QUITAR_MS = 4000;      // la pregunta «¿Quitar?» de una fila de la cola vuelve sola a la × pasado este tiempo

/** Cierra la pregunta «¿Quitar?» abierta (si hay) y para su temporizador. El estado vive en `COMP.quitando` ({id, t}) porque
 *  la cola se repinta entera con cada línea del registro, progreso o `tarea-cola`: la pregunta debe sobrevivir a eso. */
function cerrarPreguntaQuitar() {
  if (COMP.quitando && COMP.quitando.t !== null) clearTimeout(COMP.quitando.t);
  COMP.quitando = null;
}

function filaCola(item) {
  const fila = document.createElement("div");
  fila.className = "registro-fila-cola";
  const normal = () => {
    if (COMP.quitando && COMP.quitando.id === item.id) cerrarPreguntaQuitar();
    const texto = document.createElement("span");
    texto.textContent = item.texto;
    const quitar = document.createElement("button");
    quitar.type = "button";
    quitar.className = "registro-quitar";
    quitar.textContent = "×";
    quitar.setAttribute("aria-label", `Quitar de la cola: ${item.texto}`);
    quitar.addEventListener("click", preguntar);
    fila.replaceChildren(texto, quitar);
  };
  const pintarPregunta = () => {
    const texto = document.createElement("span");
    texto.textContent = "¿Quitar?";
    texto.className = "rotulo";
    const pregunta = document.createElement("span");
    pregunta.className = "registro-quitar-pregunta";
    const si = document.createElement("button");
    si.type = "button";
    si.className = "registro-quitar-si";
    si.textContent = "Sí";
    si.setAttribute("aria-label", `Sí, quitar de la cola: ${item.texto}`);
    si.addEventListener("click", () => { cerrarPreguntaQuitar(); quitarDeCola(item.id); });
    const no = document.createElement("button");
    no.type = "button";
    no.className = "registro-quitar-no";
    no.textContent = "No";
    no.addEventListener("click", normal);
    const punto = document.createElement("span");
    punto.textContent = "·";
    punto.setAttribute("aria-hidden", "true");
    pregunta.append(si, punto, no);
    fila.replaceChildren(texto, pregunta);
  };
  const preguntar = () => {
    const otraAbierta = !!COMP.quitando && COMP.quitando.id !== item.id;
    cerrarPreguntaQuitar();                       // solo una pregunta abierta a la vez
    const q = { id: item.id, t: null };
    q.t = setTimeout(() => { if (COMP.quitando === q) { COMP.quitando = null; pintarCola(); } }, ESPERA_QUITAR_MS);
    COMP.quitando = q;
    if (otraAbierta) pintarCola();                // la fila de la pregunta anterior vuelve a su ×
    else pintarPregunta();
  };
  if (COMP.quitando && COMP.quitando.id === item.id) pintarPregunta(); else normal();
  return fila;
}

function pintarCola() {
  const cola = $("#registro-cola"), hay = COMP.cola.length > 0;
  if (COMP.quitando && !COMP.cola.some(x => x.id === COMP.quitando.id)) cerrarPreguntaQuitar();   // la fila ya no está
  cola.hidden = !hay;
  if (!hay) { cola.replaceChildren(); return; }
  const tit = document.createElement("div");
  tit.className = "registro-cola-titulo";
  tit.textContent = "En cola";
  const nota = document.createElement("div");
  nota.className = "registro-cola-nota";
  nota.textContent = "Cada una se compila tal como esté el montaje cuando le toque.";
  cola.replaceChildren(tit, ...COMP.cola.map(filaCola), nota);
}

/** Pinta el panel (solo si está abierto: cerrado no cuesta nada) y mantiene el desplazamiento al final si ya estaba ahí. */
function pintarRegistro() {
  const abierto = registroAbierto(), visible = abierto && !!COMP.enCurso;
  $("#compilar-registro").hidden = !visible;
  $("#compilar-texto").setAttribute("aria-expanded", String(abierto));
  if (!visible || !COMP.registro) return;
  pintarCabeceraRegistro();
  const caja = $("#registro-lineas");
  const alFinal = caja.scrollTop + caja.clientHeight >= caja.scrollHeight - 4;
  caja.replaceChildren(...COMP.registro.lineas.map(l => {
    const d = document.createElement("div");
    d.className = "registro-linea";
    d.textContent = lineaDeRegistro(l);
    return d;
  }));
  if (alFinal) caja.scrollTop = caja.scrollHeight;
  pintarCola();
}

function alternarRegistro() {
  guardarRegistroAbierto(!registroAbierto());
  pintarCompilar();
}

async function quitarDeCola(id) {
  try { await invocarCompilar("quitar_de_cola", { id }); } catch (e) { /* ya no estaba */ }
}

function cambioCola(carga) {
  COMP.cola = carga && Array.isArray(carga.cola) ? carga.cola : [];
  pintarRegistro();
}

function pintarCompilar() {
  const en = !!COMP.enCurso;
  $("#compilar-boton").disabled = false;          // con una tarea en curso la nueva se encola
  $("#compilar-menu").hidden = true;
  $("#compilar-barra").hidden = !en;
  if (!en) $("#compilar-cancelar-confirma").hidden = true;      // la tarea acabó mientras se preguntaba
  $("#compilar-cancelar").hidden = !en || !$("#compilar-cancelar-confirma").hidden;
  if (en) {
    const t = textoProgreso(COMP.paso, COMP.hecho, COMP.enCurso);
    if (COMP.registro) COMP.registro.pct = t.pct;
    $("#compilar-texto").textContent = `${registroAbierto() ? "▾" : "▸"} ${t.texto}`;
    $("#compilar-texto").title = t.texto;
    $("#compilar-relleno").style.width = t.pct + "%";
    $("#compilar-pista").setAttribute("aria-valuenow", String(t.pct));
  }
  pintarRegistro();
  ajustarReloj();
}

function progresoCompilar(carga) {
  if (!carga || !TIPOS_COMPILAR.includes(carga.tipo)) return;
  const e = carga.evento || {};
  if (!COMP.enCurso) { COMP.enCurso = carga.tipo; COMP.paso = null; COMP.hecho = 0; nuevoRegistro(); }   // arranque de la siguiente de la cola
  if (!COMP.registro) nuevoRegistro();
  if (e.memoria && typeof e.memoria.usada === "number") COMP.registro.memoria = e.memoria;
  if (e.mensaje) anadirLinea(e.mensaje);
  if (e.paso) {
    COMP.paso = e; COMP.hecho = 0;
    const nombre = e.paso !== "segmento" && PASOS_COMPILAR[e.paso];
    if (nombre) anadirLinea(nombre.charAt(0).toUpperCase() + nombre.slice(1));
  } else if (e.total_s > 0) COMP.hecho = e.hecho_s / e.total_s;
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
  const hay = !!COMP.registroFinal;
  $("#compilar-ver-registro").hidden = !hay;
  $("#compilar-registro-ver").hidden = true;
  $("#compilar-registro-ver").textContent = hay ? COMP.registroFinal : "";
}

function verRegistroFinal() {
  const pre = $("#compilar-registro-ver");
  pre.hidden = !pre.hidden;
}

function finCompilar(carga) {
  if (!carga || !TIPOS_COMPILAR.includes(carga.tipo)) return;
  if (!COMP.enCurso || !COMP.registro) nuevoRegistro();   // un fin sin avance previo (falla al arrancar) es de una tarea nueva
  // el motor ya cierra una tarea bien hecha con su «Terminado en …»: no se repite (error y cancelación sí se añaden)
  const motorYaLoDijo = carga.ok && COMP.registro.lineas.some(l => l.texto.startsWith("Terminado en"));
  if (!motorYaLoDijo) anadirLinea(textoFinRegistro(carga));
  COMP.registro.fin = Date.now();
  COMP.registroFinal = COMP.registro.lineas.map(lineaDeRegistro).join("\n");
  COMP.enCurso = null; COMP.paso = null; COMP.hecho = 0;
  $("#compilar-cancelar").disabled = false;
  pintarCompilar();
  if (carga.ok) {
    const r = carga.resultado || {};
    if (carga.tipo === "final") {
      const lista = archivosEscritos(r);
      const avisos = (r.avisos || []).map(a => `Aviso: ${a}`);
      const detalle = [textoVolumenFinal(r), lista.length > 1 ? "Archivos escritos:" : null, ...(lista.length > 1 ? lista.map(a => "  " + nombreDe(a)) : []), ...avisos]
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

/** «Volumen: −14,1 LUFS, pico −1,3 dB», o null si el resultado no lo dice. */
function textoVolumenFinal(r) {
  const n = x => x.toFixed(1).replace(".", ",").replace("-", "−");
  return typeof r.lufs === "number" && typeof r.pico_db === "number" ? `Volumen: ${n(r.lufs)} LUFS, pico ${n(r.pico_db)} dB` : null;
}

/** La última línea del registro: «Terminado en 12 min 30 s · nombre», el error o «Cancelada». */
function textoFinRegistro(carga) {
  if (carga.ok) {
    const r = carga.resultado || {};
    const s = Math.round(Math.max(((COMP.registro && COMP.registro.inicio) ? Date.now() - COMP.registro.inicio : 0) / 1000, 0));
    const dur = s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`;
    const ruta = carga.tipo === "final" ? archivosEscritos(r)[0] : r.salida;
    return `Terminado en ${dur}${ruta ? ` · ${nombreDe(ruta)}` : ""}`;
  }
  return carga.error === "cancelado" ? "Cancelada" : `Error: ${carga.error}`;
}

/** La carpeta de la primera ruta absoluta del aviso de «versión a medias», si lo hay. */
function carpetaDeAviso(aviso) {
  const m = /: (\/[^\n]+)/.exec(String(aviso || ""));
  return m ? carpetaDe(m[1]) : null;
}

/** Lo que devuelve `compilar` cuando Rust pregunta por la final y se contesta que no (no es un fallo). */
const FINAL_NO_CONFIRMADA = "la versión final no se ha confirmado";

async function lanzarCompilar(tipo, args) {
  if (COMP.vaciando) return;
  COMP.vaciando = true;
  let motivo;
  try { motivo = await vaciarPendiente(); } finally { COMP.vaciando = false; }   // lo pendiente va a disco antes de compilar
  if (motivo) { mostrarFinCompilar(`No se pudo compilar: ${motivo}`, { error: true }); return; }
  // con una tarea en curso Rust la encola (la cola muestra el resultado vía `tarea-cola`); sin ella esta pasa a ser la actual
  const eraLibre = !COMP.enCurso;
  if (eraLibre) {
    COMP.enCurso = tipo; COMP.paso = null; COMP.hecho = 0;
    COMP.registroFinal = null;
    $("#compilar-fin").hidden = true;
    $("#compilar-cancelar").disabled = false;
    nuevoRegistro();
    pintarCompilar();
  }
  try {
    await invocarCompilar("compilar", { tipo, ...(args || {}) });
  } catch (e) {
    // si Rust no la ha lanzado no hay `tarea-fin`: se vuelve al reposo aquí
    if (eraLibre && COMP.enCurso === tipo && !COMP.paso) { COMP.enCurso = null; COMP.registro = null; pintarCompilar(); }
    if (String(e) !== FINAL_NO_CONFIRMADA) mostrarFinCompilar(`No se pudo compilar: ${e}`, { error: true });
  }
}

async function compilarPrevia() { await lanzarCompilar("previa"); }

/** Los archivos que escribió la exportación, el máster primero: `rutas` del resultado de `montador final`. */
function archivosEscritos(r) {
  const rutas = (r && r.rutas) || {};
  const lista = [];
  for (const k of ["final", "copia1080", "previa", "movil", "mlt", "capitulos", "subtitulos"]) if (rutas[k]) lista.push(rutas[k]);
  if (Array.isArray(rutas.miniaturas)) lista.push(...rutas.miniaturas);
  return lista;
}

// --- el diálogo «Exportar…» -------------------------------------------------------------------------------------------
const CLAVE_EXPORTAR = "estudio.exportar";
/** En el orden en que el motor los hace; los marcados se envían siempre como lista explícita. */
const EXTRAS_EXPORTAR = ["copia1080", "previa", "movil", "mlt", "capitulos", "subtitulos", "miniaturas"];
const EXTRAS_SONIDO = ["capitulos", "subtitulos"];               // los que no necesitan la imagen (como montaje.EXTRAS_SONIDO)
const PERFILES_EXPORTAR = ["4k", "1080", "sonido"];
const EXTRAS_EXPORTAR_DEFECTO = ["copia1080", "capitulos", "miniaturas"];
/** Lo elegido en el diálogo. `segmentos` y `total` salen de la Línea; `tiempos` de /api/tiempos_render. */
const VOLUMENES_EXPORTAR = ["normal", "youtube", "tv"];          // como montaje.VOLUMENES
const FORMATOS_EXPORTAR = ["horizontal", "vertical", "cuadrado"];      // como montaje.FORMATOS
const EXP = { perfil: "4k", formato: "horizontal", bits: 8, volumen: "normal", alcance: "todo", segmento: null, extras: new Set(EXTRAS_EXPORTAR_DEFECTO), segmentos: [], total: 0, tiempos: null, seq: 0 };

/** Perfil y extras recordados (el alcance no se recuerda); lo que falte o esté roto, los valores por defecto. */
function recordadoExportar() {
  let g = null;
  try { g = JSON.parse(localStorage.getItem(CLAVE_EXPORTAR)); } catch (e) { /* sin guardar o roto */ }
  const vale = g && typeof g === "object";
  EXP.perfil = vale && PERFILES_EXPORTAR.includes(g.perfil) ? g.perfil : "4k";
  EXP.formato = vale && FORMATOS_EXPORTAR.includes(g.formato) ? g.formato : "horizontal";
  EXP.bits = vale && g.bits === 10 ? 10 : 8;
  EXP.volumen = vale && VOLUMENES_EXPORTAR.includes(g.volumen) ? g.volumen : "normal";
  EXP.extras = new Set(vale && Array.isArray(g.extras) ? g.extras.filter(x => EXTRAS_EXPORTAR.includes(x)) : EXTRAS_EXPORTAR_DEFECTO);
}

function guardarExportar() {
  try { localStorage.setItem(CLAVE_EXPORTAR, JSON.stringify({ perfil: EXP.perfil, formato: EXP.formato, bits: EXP.bits, volumen: EXP.volumen, extras: EXTRAS_EXPORTAR.filter(x => EXP.extras.has(x)) })); }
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

/** Si el extra `x` se puede pedir con lo elegido. */
function extraDisponible(x, d = disponibleExportar()) {
  return (x !== "copia1080" || d.copia1080) && (x !== "mlt" || EXP.formato === "horizontal") && (x !== "capitulos" || d.capitulos) && (EXP.perfil !== "sonido" || EXTRAS_SONIDO.includes(x));
}

/** Lo que `compilar` espera en `opciones`; los extras desactivados no se envían. */
function opcionesExportar() {
  const alcance = alcanceExportar(), d = disponibleExportar();
  const o = { perfil: EXP.perfil, alcance };
  if (EXP.formato !== "horizontal" && EXP.perfil !== "sonido") o.formato = EXP.formato;
  if (EXP.bits === 10 && EXP.perfil !== "sonido") o.bits = 10;
  if (EXP.volumen !== "normal") o.volumen = EXP.volumen;
  if (alcance === "segmento") o.segmento = EXP.segmento;
  if (alcance === "tramo") { const m = marcasExportar(); o.desde = m.a; o.hasta = m.b; }
  o.extras = EXTRAS_EXPORTAR.filter(x => EXP.extras.has(x) && extraDisponible(x, d));
  return o;
}

function duracionExportar() {
  const alcance = alcanceExportar();
  if (alcance === "segmento") { const s = EXP.segmentos.find(x => x.id === EXP.segmento); return s ? s.duracion_s : 0; }
  if (alcance === "tramo") { const m = marcasExportar(); return m.b - m.a; }
  return EXP.total || 0;
}

function textoEstimacion() {
  const dur = duracionExportar(), diez = EXP.bits === 10 && EXP.perfil !== "sonido", f = EXP.tiempos && EXP.tiempos[EXP.perfil + (diez ? "-10" : "")];
  const partes = [];
  if (dur > 0) partes.push(`Duración: ${minutosSegundos(dur)}`);
  if (dur > 0 && typeof f === "number" && f > 0) partes.push(`el render tardará ${tiempoAproximado(dur * f)} (según el último)`);
  else if (EXP.perfil === "sonido") partes.push("tarda poco si ya has hecho la previa");
  else partes.push(diez ? "en 10 bits tarda el doble o más que en 8" : "4K tarda unas 3-4 veces más que 1080p");
  return partes.join(" · ");
}

function pintarExportar() {
  const d = disponibleExportar(), alcance = alcanceExportar(), m = marcasExportar();
  $("#exp-perfil-4k").checked = EXP.perfil === "4k";
  $("#exp-perfil-1080").checked = EXP.perfil === "1080";
  $("#exp-perfil-sonido").checked = EXP.perfil === "sonido";
  $("#exp-alcance-todo").checked = alcance === "todo";
  $("#exp-alcance-segmento").checked = alcance === "segmento";
  $("#exp-alcance-segmento").disabled = !d.segmento;
  $("#exp-alcance-tramo").checked = alcance === "tramo";
  $("#exp-alcance-tramo").disabled = !d.tramo;
  $("#exp-segmento").disabled = alcance !== "segmento";
  $("#exp-tramo-texto").textContent = m ? `Entre las marcas (${minutosSegundos(m.a)}–${minutosSegundos(m.b)})` : "Entre las marcas (pon una entrada y una salida)";
  for (const x of EXTRAS_EXPORTAR) { const c = $("#exp-extra-" + x); c.checked = EXP.extras.has(x); c.disabled = !extraDisponible(x, d); }
  $("#exp-formato").value = EXP.formato;
  $("#exp-formato").disabled = EXP.perfil === "sonido";
  $("#exp-bits").value = String(EXP.bits);
  $("#exp-bits").disabled = EXP.perfil === "sonido";
  $("#exp-volumen").value = EXP.volumen;
  $("#exp-estimacion").textContent = textoEstimacion();
  $("#exp-ok").textContent = COMP.enCurso ? "Añadir a la cola" : "Exportar";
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
  if (COMP.consultando || COMP.vaciando) return;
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
  if (COMP.consultando || COMP.vaciando) return;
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
  enlazarExportar("#exp-perfil-sonido", el => { if (el.checked) EXP.perfil = "sonido"; });
  enlazarExportar("#exp-alcance-todo", el => { if (el.checked) EXP.alcance = "todo"; });
  enlazarExportar("#exp-alcance-segmento", el => { if (el.checked) EXP.alcance = "segmento"; });
  enlazarExportar("#exp-alcance-tramo", el => { if (el.checked) EXP.alcance = "tramo"; });
  enlazarExportar("#exp-segmento", el => { EXP.segmento = el.value || null; });
  enlazarExportar("#exp-formato", el => { EXP.formato = el.value; });
  enlazarExportar("#exp-bits", el => { EXP.bits = Number(el.value); });
  enlazarExportar("#exp-volumen", el => { EXP.volumen = el.value; });
  for (const x of EXTRAS_EXPORTAR) enlazarExportar("#exp-extra-" + x, el => { if (el.checked) EXP.extras.add(x); else EXP.extras.delete(x); });
  $("#exp-ok").addEventListener("click", confirmarExportar);
  $("#exp-cancelar").addEventListener("click", cerrarExportar);
}

/** «Cancelar»: no cancela, pregunta en la propia barra («¿Cancelar la exportación? Lleva 12 min y se perderá lo hecho.»). */
function preguntarCancelarCompilar() {
  const s = COMP.registro && COMP.registro.inicio ? Math.max((Date.now() - COMP.registro.inicio) / 1000, 0) : 0;
  const min = Math.floor(s / 60);
  const que = COMP.enCurso === "previa" ? "la previa" : "la exportación";
  $("#compilar-cancelar-texto").textContent = `¿Cancelar ${que}? Lleva ${min < 1 ? "menos de 1 min" : min + " min"} y se perderá lo hecho.`;
  $("#compilar-cancelar").hidden = true;
  $("#compilar-cancelar-confirma").hidden = false;
}

function noCancelarCompilar() {
  $("#compilar-cancelar-confirma").hidden = true;
  $("#compilar-cancelar").hidden = !COMP.enCurso;
}

async function cancelarCompilar() {
  $("#compilar-cancelar-confirma").hidden = true;
  $("#compilar-cancelar").hidden = false;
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
    const m = $("#compilar-menu"); m.hidden = !m.hidden;
  });
  $("#compilar-previa").addEventListener("click", compilarPrevia);
  $("#compilar-exportar").addEventListener("click", abrirExportar);
  instalarExportar();
  $("#compilar-cancelar").addEventListener("click", preguntarCancelarCompilar);
  $("#compilar-cancelar-si").addEventListener("click", cancelarCompilar);
  $("#compilar-cancelar-no").addEventListener("click", noCancelarCompilar);
  $("#compilar-texto").addEventListener("click", alternarRegistro);
  $("#compilar-ver-registro").addEventListener("click", verRegistroFinal);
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
    ev.listen("tarea-cola", e => cambioCola(e.payload));
  }
  pintarCompilar();
  try {
    const t = await invocarCompilar("tarea_en_curso");
    if (TIPOS_COMPILAR.includes(t) && !COMP.enCurso) { COMP.enCurso = t; nuevoRegistro(); pintarCompilar(); }
  } catch (e) { /* sin tarea */ }
  try {
    const c = await invocarCompilar("cola_de_tareas");
    if (Array.isArray(c)) cambioCola({ cola: c });
  } catch (e) { /* sin cola */ }
}

instalarCompilar();
