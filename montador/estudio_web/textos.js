// Los textos sobre la imagen en la Línea: el título de cada clip o foto y los subtítulos de las voces, en el visor y en el
// inspector. Va después de correccion.js y usa los globales de estudio.js e inspector.js.
//
// Fluidez: el título es una imagen transparente que dibuja el motor (la misma letra y el mismo sitio que en el montaje) y se pide en
// pausa, una vez; reproduciendo solo cambia su opacidad. Hay dos: mientras se ve una, la otra ya tiene cargada la del título
// siguiente. El subtítulo es texto de la página y solo cambia al cambiar de frase.
"use strict";

const TXT = {
  dibujos: new Map(),          // clave del título -> su imagen (data:)
  fallos: new Set(),
  para: null, sonando: null,   // el elemento de la Línea para el que están preparadas las dos imágenes, y si era reproduciendo
  volando: false, timer: 0,
  rotulo: "",                  // el subtítulo que se ve
  ESPERA_MS: 250, MAX_DIBUJOS: 120,
};
const TXT_FUNDIDO_S = 0.4, TXT_DURA_MIN = 0.5;                  // como titulos.FUNDIDO_S y titulos.DURA_MIN
const TXT_POSICION = { grande: "centro", cine: "centro", rotulo: "abajo-izquierda", sencillo: "abajo" };        // como titulos.POSICION
const TXT_ESTILOS = [["grande", "Grande"], ["cine", "Cine"], ["rotulo", "Rótulo con caja"], ["sencillo", "Sencillo"]];
const TXT_POSICIONES = [["arriba-izquierda", "Arriba, a la izquierda"], ["arriba", "Arriba"], ["arriba-derecha", "Arriba, a la derecha"],
  ["izquierda", "A la izquierda"], ["centro", "En el centro"], ["derecha", "A la derecha"],
  ["abajo-izquierda", "Abajo, a la izquierda"], ["abajo", "Abajo"], ["abajo-derecha", "Abajo, a la derecha"]];
const TXT_COLORES = [["#ffffff", "Blanco"], ["#f3e6c8", "Crema"], ["#ffd34d", "Amarillo"], ["#ff9b45", "Naranja"], ["#ff6b60", "Rojo"],
  ["#8fd694", "Verde"], ["#7fb4ff", "Azul"], ["#000000", "Negro"]];

// --- el título en el visor ---------------------------------------------------------------------------------------------

/** El título de un elemento de la Línea, o null. */
function txtDe(x) { const t = x && insDe(x).titulo; return t && String(t.texto || "").trim() ? t : null; }

/** Lo que cambia el dibujo (cuándo sale no lo cambia). */
function txtDibujo(t) {
  const d = { texto: t.texto };
  for (const k of ["estilo", "posicion", "tam", "color"]) if (t[k]) d[k] = t[k];
  return d;
}
function txtClave(t) { return JSON.stringify(txtDibujo(t)); }

/** [desde, hasta] del título en un clip que dura `dur` segundos: como titulos.ventana. */
function txtVentana(t, dur) {
  const a = Math.max(0, Math.min(t.desde_s || 0, dur - TXT_DURA_MIN));
  return [a, t.dura_s ? Math.min(dur, a + t.dura_s) : dur];
}

/** Cuánto se ve en el segundo `s` del clip. En pausa se ve entero mientras le toca (si no, al empezar el clip no se vería nada). */
function txtOpacidad(t, dur, s, jugando) {
  const [a, b] = txtVentana(t, dur);
  if (s < a - 1e-6 || s > b + 1e-6) return 0;
  if (!jugando) return 1;
  const f = Math.min(TXT_FUNDIDO_S, (b - a) / 2);
  return Math.round(limitar(Math.min((s - a) / f, (b - s) / f), 0, 1) * 1000) / 1000;
}

function txtCapas() { return [$("#lin-titulo-a"), $("#lin-titulo-b")]; }

function txtPonerOpacidad(img, op) {
  const v = String(op);
  if (img.style.opacity !== v) img.style.opacity = v;
}

/** Deja en las dos imágenes el título de `x` y el siguiente que venga. */
function txtPreparar(x) {
  const capas = txtCapas(), k = L.items.indexOf(x), quiero = [];
  for (let i = Math.max(k, 0); i < L.items.length && quiero.length < 2; i++) {
    const t = txtDe(L.items[i]), c = t && txtClave(t);
    if (c && TXT.dibujos.has(c) && !quiero.includes(c)) quiero.push(c);
  }
  // mientras se escribe, el dibujo anterior se queda hasta que llega el nuevo
  const t = txtDe(x), esperando = !L.jugando && t && !TXT.dibujos.has(txtClave(t)) && !TXT.fallos.has(txtClave(t));
  for (const c of quiero) {
    if (capas.some(img => img.dataset.clave === c)) continue;
    const libre = capas.find(img => !quiero.includes(img.dataset.clave) && !(esperando && Number(img.style.opacity) > 0));
    if (!libre) break;
    txtPonerOpacidad(libre, 0);
    libre.dataset.clave = c; libre.src = TXT.dibujos.get(c);
    if (typeof libre.decode === "function") libre.decode().catch(() => {});        // lista antes de que le toque
  }
  for (const img of capas) {
    const v = L.jugando && img.dataset.clave ? "opacity" : "";
    if ((img.style.willChange || "") !== v) img.style.willChange = v;
  }
  return esperando;
}

/** Lo llama `pintarLinea` al acabar, en cada fotograma. */
function txtAlPintar(x, t) {
  if (TXT.para !== x || TXT.sonando !== L.jugando) { TXT.para = x; TXT.sonando = L.jugando; TXT.esperando = txtPreparar(x); }
  const tit = txtDe(x), c = tit && txtClave(tit), op = tit ? txtOpacidad(tit, x.fin - x.ini, t - x.ini, L.jugando) : 0;
  for (const img of txtCapas()) {
    if (c && img.dataset.clave === c) txtPonerOpacidad(img, op);
    else if (!TXT.esperando) txtPonerOpacidad(img, 0);
  }
  txtSubtitular(x, t);
}

/** Lo cambiado aquí (un texto a medio escribir) o recién dibujado: se vuelve a preparar y a pintar. */
function txtRepintar() { TXT.para = null; if (!L.jugando) pintarLinea(); }

function txtLanzar() {
  clearTimeout(TXT.timer);
  TXT.timer = setTimeout(txtSiguiente, TXT.ESPERA_MS);
}

/** Pide los dibujos que faltan, de uno en uno, empezando por el cabezal; reproduciendo, ninguno. */
async function txtSiguiente() {
  if (TXT.volando || L.jugando || APP.cerrada) return;
  const t = tiempoLinea(), k = Math.max(0, L.items.findIndex(x => t < x.fin));
  const falta = [...L.items.slice(k), ...L.items.slice(0, k)].map(txtDe).find(x => x && !TXT.dibujos.has(txtClave(x)) && !TXT.fallos.has(txtClave(x)));
  if (!falta) return;
  const titulo = txtDibujo(falta), clave = txtClave(falta);
  TXT.volando = true;
  let r;
  try { r = await pedirSeguro("POST", "/api/titulo", { titulo }); } finally { TXT.volando = false; }
  if (r.status === 200) {
    if (TXT.dibujos.size >= TXT.MAX_DIBUJOS) {                  // los de textos a medio escribir ya no hacen falta
      const usadas = new Set(L.items.map(txtDe).filter(Boolean).map(txtClave));
      for (const c of [...TXT.dibujos.keys()]) if (!usadas.has(c)) TXT.dibujos.delete(c);
    }
    TXT.dibujos.set(clave, r.d.imagen);
  } else {
    TXT.fallos.add(clave);
    estadoLinea(`El texto no se puede enseñar: ${errores(r.d, r.status).join(" · ")}`, true);
  }
  txtRepintar();
  txtSiguiente();
}

// --- los subtítulos en el visor ----------------------------------------------------------------------------------------

function txtSubtitular(x, t) {
  let texto = "";
  if (L.datos && L.datos.subtitulos && x && x.tipo === "video") {
    const s = t - x.ini, r = (x.toma.rotulos || []).find(([a, b]) => s >= a && s < b);
    if (r) texto = r[2];
  }
  if (texto === TXT.rotulo) return;
  TXT.rotulo = texto;
  $("#lin-rotulo").textContent = texto;
}

/** Al cargar la Línea: la casilla como está guardada y los dibujos que falten. */
function txtAlCargar() {
  $("#tl-subtitulos").checked = !!(L.datos && L.datos.subtitulos);
  TXT.para = null;
  txtLanzar();
}

async function txtCambiarSubtitulos() {
  const c = $("#tl-subtitulos");
  const ok = await insEditar({ accion: "subtitulos", refs: [], on: c.checked }, itemsSeleccionados().map(refDe));
  if (!ok) c.checked = !!(L.datos && L.datos.subtitulos);
}

// --- el inspector ------------------------------------------------------------------------------------------------------

function txtTam(v) { return `${Math.round(v)} %`; }
function txtSegundos(v) { return `${textoSegundos(Math.round(v * 10) / 10)} s`; }

/** Las ediciones que ponen `cambios` en el título de los elegidos. */
function txtCuerpos(xs, cambios) {
  return insCuerpos(xs, refs => ({ accion: "titulo", refs, cambios }), (sid, archivos) => ({ accion: "foto_titulo", sid, archivos, cambios }));
}

/** Cambia el título en memoria, para verlo al momento; devuelve cómo deshacerlo. */
function txtLocal(xs, cambios) {
  const antes = xs.map(x => insDe(x).titulo);
  for (const x of xs) {
    const t = { ...(insDe(x).titulo || {}), ...cambios };
    for (const k of Object.keys(t)) if (t[k] == null) delete t[k];
    insDe(x).titulo = t;
  }
  txtRepintar(); txtLanzar();
  return () => { xs.forEach((x, i) => { if (antes[i] === undefined) delete insDe(x).titulo; else insDe(x).titulo = antes[i]; }); txtRepintar(); };
}

/** Guarda ya `cambios`; si el motor no los quiere, vuelve lo de antes. */
function txtGuardar(xs, refs, cambios) {
  const restaurar = txtLocal(xs, cambios), mal = () => { restaurar(); pintarInspector(); };
  return insEditarGrupos(txtCuerpos(xs, cambios), refs).then(ok => { if (!ok) mal(); }, mal);
}

/** Un cuadro de texto que se guarda al salir de él (o con Ctrl+Intro); Esc vuelve a lo guardado. */
function txtCuadro(valor, filas, etiqueta, guardar, alEscribir) {
  const c = ins("textarea", "ins-comentario");
  c.rows = filas; c.value = valor;
  c.setAttribute("aria-label", etiqueta);
  let enviado = valor;
  const aplicar = () => { if (c.value.trim() !== enviado.trim()) { enviado = c.value; guardar(c.value); } };
  if (alEscribir) c.addEventListener("input", () => alEscribir(c.value));
  c.addEventListener("change", aplicar);
  c.addEventListener("keydown", ev => {
    if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); aplicar(); }
    else if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); c.value = enviado; if (alEscribir) alEscribir(enviado); }
  });
  return c;
}

/** «Texto»: lo que se escribe sobre la imagen y, si el clip habla, lo que dice (los subtítulos). De varios elegidos, solo el aspecto. */
function txtSecciones(xs, refs) {
  const uno = xs.length === 1, x = xs[0], hijos = [];
  if (!uno && !xs.every(txtDe)) return [];
  if (uno) {
    const cuadro = txtCuadro((insDe(x).titulo || {}).texto || "", 2, "Texto sobre la imagen",
      v => txtGuardar(xs, refs, { texto: v }),
      v => txtLocal(xs, { texto: v }));
    cuadro.placeholder = "Escribe algo sobre la imagen";
    cuadro.title = "La primera línea va más grande que las demás. Se guarda al salir del cuadro o con Ctrl+Intro; vacío, se quita";
    cuadro.maxLength = 200;
    hijos.push(cuadro);
  }
  if (xs.every(txtDe)) hijos.push(...txtAspecto(xs, refs, uno));
  const res = [insSeccion("texto", "Texto", ...hijos)];
  const frases = uno && x.tipo !== "foto" ? x.toma.voz_frases || [] : [];
  if (frases.length) {
    const nota = ins("p", "ins-ayuda", "Lo que se dice en el clip. Corrígelo aquí si la transcripción se equivoca; vacío, vuelve la suya.");
    res.push(insSeccion("subtitulos", "Subtítulos", nota, ...frases.map(([, , texto, id], i) =>
      txtCuadro(texto, limitar(Math.ceil(texto.length / 32), 1, 6), `Frase ${i + 1}`, v => insEditar({ accion: "frase", refs, id, texto: v }, refs).then(ok => { if (!ok) pintarInspector(); })))));
  }
  return res;
}

function txtAspecto(xs, refs, uno) {
  const de = k => x => txtDe(x)[k], t = txtDe(xs[0]);
  const estilo = x => txtDe(x).estilo || "grande";
  const sel = (etq, ops, f, campo, ayuda) => {
    const s = insSelectComun(ops, insComun(xs, f), v => txtGuardar(xs, refs, { [campo]: v }));
    s.title = ayuda; s.setAttribute("aria-label", etq);
    return insFila(etq, s);
  };
  const colores = [...TXT_COLORES];
  for (const x of xs) { const c = txtDe(x).color; if (c && !colores.some(([v]) => v === c)) colores.push([c, c]); }
  const filas = [
    sel("Estilo", TXT_ESTILOS, estilo, "estilo", "Grande, para abrir; Cine, en mayúsculas separadas; Rótulo, con una caja detrás; Sencillo, del tamaño de un subtítulo"),
    sel("Sitio", TXT_POSICIONES, x => txtDe(x).posicion || TXT_POSICION[estilo(x)], "posicion", "En qué parte de la imagen va"),
    sel("Color del texto", colores, x => txtDe(x).color || "#ffffff", "color", "El color de las letras")];
  const rango = (etq, campo, op) => {
    const [r, v] = insRango(`titulo_${campo}`, { ...op, refs, cuerpo: n => txtCuerpos(xs, { [campo]: op.valorDe ? op.valorDe(n) : n }),
      local: n => txtLocal(xs, { [campo]: op.valorDe ? op.valorDe(n) : n }) });
    r.title = op.ayuda; r.setAttribute("aria-label", etq);
    filas.push(insFila(etq, r, v));
  };
  rango("Tamaño", "tam", { min: 50, max: 200, paso: 5, texto: txtTam, valor: t.tam || 100, varios: insComun(xs, x => de("tam")(x) || 100) === undefined,
    ayuda: "Tamaño de las letras" });
  if (uno) {
    const dur = Math.round((xs[0].fin - xs[0].ini) * 10) / 10, [a, b] = txtVentana(t, dur);
    if (dur > TXT_DURA_MIN) {
      rango("Aparece a los", "desde_s", { min: 0, max: Math.round((dur - TXT_DURA_MIN) * 10) / 10, paso: 0.1, texto: txtSegundos, valor: a, valorDe: n => n || null,
        ayuda: "Segundos desde que empieza el clip" });
      rango("Se ve", "dura_s", { min: TXT_DURA_MIN, max: dur, paso: 0.1, texto: n => n >= dur - 0.05 ? "Todo" : txtSegundos(n),
        valor: t.dura_s ? b - a : dur, valorDe: n => n >= dur - 0.05 ? null : n, ayuda: "Cuánto tiempo se queda el texto: a tope, hasta el final del clip" });
    }
  }
  filas.push(insBoton("Quitar el texto", () => insEditarGrupos(insCuerpos(xs, r => ({ accion: "titulo", refs: r, quitar: true }),
    (sid, archivos) => ({ accion: "foto_titulo", sid, archivos, quitar: true })), refs)));
  return filas;
}

$("#tl-subtitulos").addEventListener("change", txtCambiarSubtitulos);
