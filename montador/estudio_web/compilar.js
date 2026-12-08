// Compilar desde la app: botón «Compilar ▾» en la cabecera (previa 540p o final), barra de progreso, cancelar y aviso
// de fin con «Abrir carpeta». Solo existe en la app (EN_APP): en la web no hace nada. Va después de estudio.js y usa
// sus globales (EN_APP, pedir, st, $).
// Eventos de Rust: `tarea-progreso` {tipo, evento: {paso, i, n, id} | {hecho_s, total_s}} y
// `tarea-fin` {tipo, ok, resultado | error, incompleta?}. Comandos: compilar, cancelar_tarea, tarea_en_curso, abrir_carpeta.
"use strict";

const TIPOS_COMPILAR = ["previa", "final"];
const PASOS_COMPILAR = { unir: "uniendo", previa: "previsualización 540p", movil: "versión móvil", mlt: "proyecto de Shotcut" };
const COMP = { instalado: false, enCurso: null, paso: null, hecho: 0, carpeta: null };

function invocarCompilar(nombre, args) { return window.__TAURI__.core.invoke(nombre, args); }
function carpetaDe(ruta) { const i = String(ruta || "").lastIndexOf("/"); return i > 0 ? ruta.slice(0, i) : null; }
function nombreDe(ruta) { return String(ruta || "").split("/").pop(); }

/** «Compilando: segmento 2 de 4 · 38 %» y el porcentaje de la barra (0–100) a partir del paso y del avance dentro de él. */
function textoProgreso(paso, hecho) {
  const frac = limitar(hecho || 0, 0, 1);
  let etq = "preparando", pct = null;
  if (paso && paso.paso === "segmento") {
    etq = `segmento ${paso.i} de ${paso.n}`;
    pct = ((paso.i - 1 + frac) / paso.n) * 100;
  } else if (paso && paso.paso) {
    etq = PASOS_COMPILAR[paso.paso] || paso.paso;
    pct = frac * 100;
  }
  const p = pct == null ? null : Math.round(pct);
  return { texto: `Compilando: ${etq}${p == null ? "" : ` · ${p} %`}`, pct: p == null ? 0 : p };
}

function pintarCompilar() {
  const en = !!COMP.enCurso;
  $("#compilar-boton").disabled = en;
  $("#compilar-menu").hidden = true;
  $("#compilar-barra").hidden = !en;
  $("#compilar-cancelar").hidden = !en;
  $("#compilar-cancelar").disabled = false;
  if (en) {
    const t = textoProgreso(COMP.paso, COMP.hecho);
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
  pintarCompilar();
  if (carga.ok) {
    const r = carga.resultado || {};
    const ruta = carga.tipo === "final" ? (r.rutas || {}).final : r.salida;
    const que = carga.tipo === "final" ? "Versión final lista" : "Previa lista";
    mostrarFinCompilar(`${que}: ${nombreDe(ruta)}`, { carpeta: carpetaDe(ruta) });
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

async function lanzarCompilar(tipo) {
  if (COMP.enCurso) return;
  COMP.enCurso = tipo; COMP.paso = null; COMP.hecho = 0;
  $("#compilar-fin").hidden = true;
  pintarCompilar();
  try {
    await invocarCompilar("compilar", { tipo });
  } catch (e) {
    // si Rust no la ha lanzado (otra tarea en curso, por ejemplo) no hay `tarea-fin`: se vuelve al reposo aquí
    if (COMP.enCurso === tipo && !COMP.paso) { COMP.enCurso = null; pintarCompilar(); }
    mostrarFinCompilar(`No se pudo compilar: ${e}`, { error: true });
  }
}

async function compilarPrevia() { await lanzarCompilar("previa"); }

async function compilarFinal() {
  if (COMP.enCurso) return;
  const titulo = (st.proyecto && st.proyecto.titulo) || "el proyecto";
  let alDia = true;
  const r = await pedirSeguro("GET", "/api/previa");
  if (r.status === 200 && r.d) alDia = r.d.al_dia !== false; else alDia = false;
  let texto = `Vas a renderizar la versión final (1080p, móvil y Shotcut) en Montajes/${titulo}/. Tarda bastante. ¿Seguro?`;
  if (!alDia) texto += " No has visto una previa con los últimos cambios.";
  if (!confirm(texto)) return;
  await lanzarCompilar("final");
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
  $("#compilar-final").addEventListener("click", compilarFinal);
  $("#compilar-cancelar").addEventListener("click", cancelarCompilar);
  $("#compilar-carpeta").addEventListener("click", abrirCarpetaCompilar);
  $("#compilar-fin-cerrar").addEventListener("click", () => { $("#compilar-fin").hidden = true; });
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
