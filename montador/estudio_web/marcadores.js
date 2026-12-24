// Los marcadores: notas con color en un instante de la línea (tecla M), con su lista para ir de una a otra. Van con su clip o su foto (`s` es
// el segundo del original, o desde que aparece la foto; ver marcadores.py), y no cambian nada del vídeo. Se dibujan en la regla.
"use strict";

const MCD_COLORES = { azul: "Azul", verde: "Verde", amarillo: "Amarillo", rojo: "Rojo", morado: "Morado" };
const MCD_JUNTOS_S = 0.02;              // marcadores.JUNTOS_S
const MCD = { abierto: false, cola: Promise.resolve() };

/** Dónde cae en la línea el marcador `m` de `x`, o null si se ha quedado fuera del recorte. La toma puede enseñar algo menos que el trozo
 * (se cuadra al compás): los que caen en ese poco se quedan en el borde. */
function mcdTiempo(x, m) {
  const d = x.fin - x.ini;
  if (x.tipo === "foto") return m.s < d ? x.ini + m.s : null;
  const tm = x.toma;
  const de = tm.trozo_entrada_s == null ? tm.entrada_s : tm.trozo_entrada_s, a = tm.trozo_salida_s == null ? tm.salida_s : tm.trozo_salida_s;
  if (m.s < de - 0.05 || m.s > a + 0.05) return null;
  if (!tm.rampa) return limitar(x.ini + (m.s - tm.entrada_s) / velDe(tm), x.ini, x.fin - 0.04);
  // con rampa, el primer instante en que se ve ese segundo (o el que más se acerca)
  let mejor = null, dif = 0.05 * velDe(tm);
  for (let t = x.ini; t < x.fin; t += 0.02) { const e = Math.abs(segundoVisto(x, t) - m.s); if (e < dif - 1e-9) { dif = e; mejor = t; } }
  return mejor === null ? x.ini : mejor;
}

/** El `s` del instante `t` de la línea, dentro de `x`. */
function mcdSegundo(x, t) { return r3(x.tipo === "foto" ? t - x.ini : segundoVisto(x, t)); }

/** Todos los que se ven, en orden: [{x, m, t}]. */
function mcdLista() {
  return L.items.flatMap(x => ((x.tipo === "foto" ? x.foto : x.toma).marcadores || []).map(m => ({ x, m, t: mcdTiempo(x, m) })))
    .filter(e => e.t !== null).sort((a, b) => a.t - b.t);
}

const mcdClave = e => `${refDe(e.x)}|${e.m.s}`;

/** Una edición de un marcador, detrás de las que estén en camino. */
function mcdEditar(x, cuerpo) {
  const ref = refDe(x), elegidas = itemsSeleccionados().map(refDe);
  const p = MCD.cola.then(() => aplicarEdicion({ accion: x.tipo === "foto" ? "foto_marcador" : "marcador", refs: [ref], ...cuerpo }, elegidas));
  MCD.cola = p.catch(() => {});
  return p;
}

/** M: pone un marcador en el cabezal. Parado, abre la lista para escribir la nota; sonando, no interrumpe nada. */
async function mcdPoner() {
  const t = tiempoLinea(), x = itemEn(t);
  if (!x) return;
  const ya = mcdLista().find(e => e.x === x && Math.abs(e.t - t) < 0.04);
  const s = ya ? ya.m.s : mcdSegundo(x, t), clave = `${refDe(x)}|${s}`, sonando = L.jugando;
  if (!ya && !(await mcdEditar(x, { s }))) return;
  if (sonando) { estadoLinea(`Marcador en ${mmss(t)}`); return; }
  mcdAbrir(true);
  const f = MCD.el.filas.get(clave);
  if (f) f.texto.focus();
}

/** Va al marcador siguiente (`d` = 1) o al anterior (−1). */
function mcdIr(d) {
  const t = tiempoLinea(), ts = mcdLista().map(e => e.t);
  const a = d > 0 ? ts.find(x => x > t + TOLERANCIA_CORTE) : ts.reverse().find(x => x < t - TOLERANCIA_CORTE);
  if (a !== undefined) buscarLinea(a);
}

/** Los dibuja en la regla recién pintada. */
function mcdPintar(regla) {
  for (const { x, m, t } of mcdLista()) {
    const b = document.createElement("button");
    b.type = "button"; b.className = `mcd-pin mcd-${m.color || "azul"}`; b.style.left = `${x_(t)}px`;
    b.title = `${m.texto || "Marcador"} · ${mmss(t)}`; b.setAttribute("aria-label", b.title);
    b.addEventListener("pointerdown", ev => ev.stopPropagation());
    b.addEventListener("click", () => { buscarLinea(t); mcdAbrir(true); const f = MCD.el.filas.get(`${refDe(x)}|${m.s}`); if (f) f.texto.focus(); });
    regla.append(b);
  }
}

function mcdFila(e) {
  const f = document.createElement("li"), color = e.m.color || "azul", nombres = Object.keys(MCD_COLORES);
  f.className = "mcd-fila";
  const c = document.createElement("button"); c.type = "button"; c.className = `mcd-color mcd-${color}`;
  c.title = `${MCD_COLORES[color]}: clic para cambiar el color`; c.setAttribute("aria-label", c.title);
  c.addEventListener("click", () => mcdEditar(e.x, { s: e.m.s, color: nombres[(nombres.indexOf(color) + 1) % nombres.length] }));
  const t = document.createElement("button"); t.type = "button"; t.className = "mcd-tiempo"; t.textContent = mmss(e.t); t.title = "Ir a este punto";
  t.addEventListener("click", () => buscarLinea(e.t));
  const i = document.createElement("input"); i.type = "text"; i.maxLength = 300; i.value = e.m.texto || ""; i.placeholder = "Nota";
  i.setAttribute("aria-label", `Nota del marcador de ${mmss(e.t)}`);
  i.addEventListener("change", () => { if (i.value.trim() !== (e.m.texto || "")) mcdEditar(e.x, { s: e.m.s, texto: i.value }); });
  i.addEventListener("keydown", ev => { if (ev.key === "Enter") i.blur(); });
  const q = document.createElement("button"); q.type = "button"; q.className = "ico-btn"; q.title = "Quitar el marcador"; q.setAttribute("aria-label", q.title);
  q.append(icono("cerrar"));
  q.addEventListener("click", () => mcdEditar(e.x, { s: e.m.s, quitar: true }));
  f.append(c, t, i, q);
  return { f, texto: i };
}

/** Rehace la lista sin perder lo que se está escribiendo. */
function mcdPintarLista() {
  const n = mcdLista(), b = $("#tl-marcadores");
  if (b) { b.title = `Marcadores${n.length ? ` (${n.length})` : ""}: ${tituloDe("poner_marcador").toLowerCase()}`; b.setAttribute("aria-pressed", String(MCD.abierto)); }
  if (!MCD.el || !MCD.abierto) return;
  const antes = [...MCD.el.filas].find(([, f]) => f.texto === document.activeElement), a = antes && antes[1].texto;
  const escrito = a && { clave: antes[0], valor: a.value, desde: a.selectionStart, hasta: a.selectionEnd };
  MCD.el.filas = new Map(n.map(e => [mcdClave(e), mcdFila(e)]));
  MCD.el.lista.replaceChildren(...[...MCD.el.filas.values()].map(f => f.f));
  MCD.el.vacia.hidden = n.length > 0;
  const f = escrito && MCD.el.filas.get(escrito.clave);
  if (f) { f.texto.value = escrito.valor; f.texto.focus(); f.texto.setSelectionRange(escrito.desde, escrito.hasta); }
}

function mcdCrear() {
  const caja = document.createElement("div"); caja.className = "tl-menu mcd-caja"; caja.id = "mcd-caja"; caja.hidden = true;
  caja.setAttribute("role", "dialog"); caja.setAttribute("aria-label", "Marcadores");
  const cab = document.createElement("div"); cab.className = "mcd-cab";
  const tit = document.createElement("b"); tit.textContent = "Marcadores";
  const poner = document.createElement("button"); poner.type = "button"; soloIcono(poner, "mas", "Poner aquí"); poner.title = tituloDe("poner_marcador");
  poner.addEventListener("click", () => mcdPoner());
  const cerrar = document.createElement("button"); cerrar.type = "button"; soloIcono(cerrar, "cerrar", "Cerrar"); cerrar.addEventListener("click", () => mcdAbrir(false));
  cab.append(tit, poner, cerrar);
  const vacia = document.createElement("p"); vacia.className = "nota"; vacia.textContent = "Tecla M";
  const lista = document.createElement("ul"); lista.className = "mcd-lista";
  caja.append(cab, vacia, lista);
  caja.addEventListener("keydown", ev => { if (ev.key === "Escape") { ev.stopPropagation(); mcdAbrir(false); } });
  document.body.append(caja);
  return { caja, vacia, lista, filas: new Map() };
}

/** Coloca un cuadro encima de su botón de la barra: la línea sigue a la vista. */
function ponerSobreBoton(caja, boton) {
  const r = boton.getBoundingClientRect(), c = caja.getBoundingClientRect();
  caja.style.left = `${Math.max(4, Math.min(r.left, window.innerWidth - c.width - 4))}px`;
  caja.style.bottom = `${window.innerHeight - r.top + 4}px`;
  caja.style.maxHeight = `${Math.max(120, r.top - 12)}px`;      // con la lista larga se desplaza la lista: la cabecera no se sale por arriba
}

function mcdAbrir(si) {
  if (si && typeof VER !== "undefined" && VER.abierto) verAbrir(false);
  if (!MCD.el) MCD.el = mcdCrear();
  if (!si && MCD.abierto && MCD.el.caja.contains(document.activeElement)) document.activeElement.blur();      // guarda lo que se estaba escribiendo
  MCD.abierto = si; MCD.el.caja.hidden = !si;
  mcdPintarLista();
  if (!si) return;
  ponerSobreBoton(MCD.el.caja, $("#tl-marcadores"));
}

registrar({ id: "poner_marcador", zona: "linea", texto: "Poner un marcador", teclas: ["M"], disponible: () => !!L.total, hacer: mcdPoner });
registrar({ id: "marcador_anterior", zona: "linea", texto: "Marcador anterior", teclas: ["Ctrl+↑"], hacer: () => mcdIr(-1) });
registrar({ id: "marcador_siguiente", zona: "linea", texto: "Marcador siguiente", teclas: ["Ctrl+↓"], hacer: () => mcdIr(1) });
if ($("#tl-marcadores")) $("#tl-marcadores").addEventListener("click", () => mcdAbrir(!MCD.abierto));
