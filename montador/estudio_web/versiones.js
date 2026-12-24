// Las versiones del montaje: guardarlo con un nombre, probar otra cosa y volver (versiones.py). Un cuadro junto a deshacer y rehacer.
"use strict";

const VER = { abierto: false, lista: [] };

const verFecha = s => { const [f, h = ""] = String(s || "").split("T"), [, m, d] = f.split("-"); return d ? `${Number(d)}/${Number(m)} ${h.slice(0, 5)}` : ""; };

/** Lo que distingue a una versión de otra: cuándo se guardó, cuánto dura y qué lleva. */
function verDatos(v) {
  const r = v.resumen || {};
  return [verFecha(v.creada), r.duracion_s != null && mmss(r.duracion_s), r.clips && `${r.clips} clip${r.clips === 1 ? "" : "s"}`, r.fotos && `${r.fotos} foto${r.fotos === 1 ? "" : "s"}`].filter(Boolean).join(" · ");
}

function verAviso(texto, error = false) { VER.el.aviso.textContent = texto; VER.el.aviso.classList.toggle("error", error); VER.el.aviso.hidden = !texto; }

/** Manda una orden y se queda con la lista nueva. -> la respuesta, o null si no se pudo. */
async function verPedir(cuerpo) {
  const { status, d } = cuerpo ? await pedirSeguro("POST", "/api/version", cuerpo) : await pedirSeguro("GET", "/api/versiones");
  if (status !== 200) { verAviso(errores(d, status).join(" · "), true); return null; }
  VER.lista = d.versiones; verPintar();
  return d;
}

async function verGuardar() {
  const n = VER.el.nombre, nombre = n.value.trim();
  if (!nombre) { n.focus(); return; }
  const motivo = await vaciarPendiente();
  if (motivo) { verAviso(`No se guardó: ${motivo}`, true); return; }
  if (await verPedir({ accion: "guardar", nombre })) { n.value = ""; verAviso(`Guardada «${nombre}».`); }
}

/** Vuelve a la versión `v`: es un cambio más, que se deshace con ↶. */
async function verVolver(v) {
  if (CL.enCurso) { verAviso("Espera a que Claude acabe.", true); return; }
  const motivo = await vaciarPendiente();
  if (motivo) { verAviso(`No se cambió nada: ${motivo}`, true); return; }
  const r = await verPedir({ accion: "volver", id: v.id });
  if (!r) return;
  limpiarSeleccion();
  await cargarLinea(null, st.seqNav);
  verAviso(`El montaje está como en «${v.nombre}».${r.guardada ? " Lo que tenías se ha guardado como otra versión." : ""}`);
}

function verFila(v) {
  const f = document.createElement("li"); f.className = "ver-fila";
  const datos = document.createElement("span"); datos.className = "ver-datos"; datos.textContent = verDatos(v);
  const n = document.createElement("input"); n.type = "text"; n.maxLength = 80; n.value = v.nombre; n.title = "Nombre de la versión: se puede cambiar"; n.setAttribute("aria-label", n.title);
  n.addEventListener("change", () => { const nombre = n.value.trim(); if (nombre && nombre !== v.nombre) verPedir({ accion: "renombrar", id: v.id, nombre }); else n.value = v.nombre; });
  n.addEventListener("keydown", ev => { if (ev.key === "Enter") n.blur(); });
  const b = document.createElement("button"); b.type = "button"; b.textContent = v.actual ? "Es la de ahora" : "Volver"; b.disabled = v.actual;
  b.title = v.actual ? "El montaje está como en esta versión" : "Deja el montaje como en esta versión. Se puede deshacer";
  b.addEventListener("click", () => verVolver(v));
  const q = document.createElement("button"); q.type = "button"; q.className = "ico-btn"; q.title = "Borrar la versión"; q.setAttribute("aria-label", q.title); q.append(icono("cerrar"));
  q.addEventListener("click", () => { VER.borrar = v.id; verPintar(); });
  const pregunta = document.createElement("span"); pregunta.className = "ver-pregunta";
  if (VER.borrar === v.id) {
    const t = document.createElement("span"); t.textContent = "¿Borrarla? No se puede deshacer.";
    const no = document.createElement("button"); no.type = "button"; no.textContent = "No"; no.addEventListener("click", () => { VER.borrar = null; verPintar(); });
    const si = document.createElement("button"); si.type = "button"; si.textContent = "Borrar";
    si.addEventListener("click", () => { VER.borrar = null; verPedir({ accion: "borrar", id: v.id }); });
    pregunta.append(t, no, si);
  } else pregunta.append(datos, b, q);
  f.append(n, pregunta);
  return f;
}

function verPintar() {
  VER.el.lista.replaceChildren(...VER.lista.map(verFila));
  VER.el.vacia.hidden = VER.lista.length > 0;
}

function verCrear() {
  const el = (tag, clase, texto) => { const e = document.createElement(tag); if (clase) e.className = clase; if (texto) e.textContent = texto; return e; };
  const caja = el("div", "tl-menu mcd-caja ver-caja"); caja.hidden = true;
  caja.setAttribute("role", "dialog"); caja.setAttribute("aria-label", "Versiones del montaje");
  const cab = el("div", "mcd-cab"), cerrar = el("button", "", "Cerrar"); cerrar.type = "button"; cerrar.addEventListener("click", () => verAbrir(false));
  cab.append(el("b", "", "Versiones del montaje"), cerrar);
  const alta = el("form", "ver-alta"), nombre = el("input"), guardar = el("button", "", "Guardar esta");
  nombre.type = "text"; nombre.maxLength = 80; nombre.placeholder = "Nombre: «Con más fotos»…"; nombre.setAttribute("aria-label", "Nombre de la versión nueva");
  guardar.type = "submit"; guardar.title = "Guarda el montaje como está ahora";
  alta.append(nombre, guardar);
  alta.addEventListener("submit", ev => { ev.preventDefault(); verGuardar(); });
  const aviso = el("p", "nota"); aviso.hidden = true; aviso.setAttribute("role", "status");
  const vacia = el("p", "nota", "Guarda el montaje con un nombre antes de probar algo distinto: después podrás volver a él cuando quieras."), lista = el("ul", "mcd-lista");
  caja.append(cab, alta, aviso, vacia, lista);
  caja.addEventListener("keydown", ev => { if (ev.key === "Escape") { ev.stopPropagation(); verAbrir(false); } });
  document.body.append(caja);
  return { caja, nombre, aviso, vacia, lista };
}

async function verAbrir(si) {
  if (!VER.el) VER.el = verCrear();
  if (si && MCD.abierto) mcdAbrir(false);
  VER.abierto = si; VER.borrar = null; VER.el.caja.hidden = !si;
  $("#tl-versiones").setAttribute("aria-pressed", String(si));
  if (!si) return;
  verAviso("");
  ponerSobreBoton(VER.el.caja, $("#tl-versiones"));
  await verPedir();
}

if ($("#tl-versiones")) $("#tl-versiones").addEventListener("click", () => verAbrir(!VER.abierto));
