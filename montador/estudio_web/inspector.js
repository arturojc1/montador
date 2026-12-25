// El inspector de la pestaña Línea: en lo alto de la columna izquierda, con los datos editables del clip (o de la foto)
// elegido y lo que se puede aplicar a varios a la vez. Va después de estudio.js y edicion_linea.js y usa sus globales
// (L, $, url, num, refDe, itemsSeleccionados, aplicarEdicion, irA, E…).
//
// Rendimiento: `pintarInspector` solo corre cuando cambia la selección o llega una recarga de la línea (la llama
// `pintarSeleccion`), nunca por fotograma ni por `pointermove`. Los deslizadores solo mueven su etiqueta y el valor de la
// toma en memoria (la vista previa lo aplica al instante) y guardan 400 ms después del último movimiento; cada campo
// tiene como mucho una petición en vuelo y, si llegó un valor más nuevo mientras tanto, se manda después.
"use strict";

const INS = {
  campos: {},                  // por campo con deslizador: {valor, timer, volando, sucio, refs, construir, restaurar}
  cadena: Promise.resolve(),   // las ediciones del inspector van de una en una
  pinturas: 0,                 // veces que se ha repintado (lo comprueban los tests)
  ESPERA_MS: 400,
  bajado: 0,                   // hasta dónde está desplazado (px)
  pulsado: false,              // con el ratón apretado en el inspector: ni se guarda ni se repinta (se perdería lo que se arrastra)
  porPintar: false,
};

// --- construir el DOM --------------------------------------------------------------------------------------------

function ins(tag, clase, texto) {
  const e = document.createElement(tag);
  if (clase) e.className = clase;
  if (texto != null) e.textContent = texto;
  return e;
}

/** Una fila «etiqueta · control». */
function insFila(etiqueta, ...controles) {
  const f = ins("div", "ins-fila"), l = ins("span", "ins-etq", etiqueta);
  l.title = etiqueta;                                   // si la etiqueta se recorta con «…», aquí está entera
  f.append(l, ...controles);
  return f;
}

// --- secciones plegables que recuerdan su estado ----------------------------------------------------------------------

const INS_CLAVE = "estudio.ins.secciones";     // {clave: abierta} de las que no están como salen de partida

function insLeerSecciones() {
  try { const e = JSON.parse(localStorage.getItem(INS_CLAVE)); return e && typeof e === "object" ? e : {}; } catch (e) { return {}; }
}

/** Abre o pliega un `<details>` según lo guardado y guarda lo que haga quien lo use. De partida está abierto, o `plegada`. */
function insRecordar(det, clave, plegada = false) {
  const abierta = e => typeof e[clave] === "boolean" ? e[clave] : !plegada;
  det.open = abierta(insLeerSecciones());
  det.addEventListener("toggle", () => {
    const e = insLeerSecciones();
    if (abierta(e) === !!det.open) return;
    if (det.open === !plegada) delete e[clave]; else e[clave] = !!det.open;
    try { localStorage.setItem(INS_CLAVE, JSON.stringify(e)); } catch (err) { /* sin almacenamiento */ }
  });
}

/** Una sección plegable del inspector (`insSubseccion`: dentro de otra y plegada de partida). */
function insSeccion(clave, titulo, ...hijos) { return insPlegable(clave, titulo, false, hijos); }
function insSubseccion(clave, titulo, ...hijos) { return insPlegable(clave, titulo, true, hijos); }
function insPlegable(clave, titulo, plegada, hijos) {
  const d = ins("details", "ins-sec"), cuerpo = ins("div", "ins-sec-cuerpo");
  cuerpo.append(...hijos);
  d.append(ins("summary", "", titulo), cuerpo);
  insRecordar(d, clave, plegada);
  return d;
}

/** Los botones que se entienden con su símbolo. El mismo en toda la app: quien pone «Quitar» obtiene la papelera. */
const INS_ICONOS = { "Quitar": "papelera", "Quitar el encuadre": "papelera", "Quitar el recuadro": "papelera", "Quitar el texto": "papelera", "Quitar curva": "papelera",
  "Quitar del montaje": "papelera", "Borrar": "papelera", "Copiar": "copiar", "Pegar": "pegar", "Colocar": "mover", "Colocar en el visor": "mover", "Ver qué entra": "ojo",
  "Grabar": "grabar", "Grabar otra": "grabar", "Terminar": "parar", "Cancelar": "cerrar", "Cerrar la lista": "cerrar", "Girar a la izquierda": "girar-izq", "Girar a la derecha": "girar-der",
  "Elegir en la imagen": "gotero", "Elegir otro color en la imagen": "gotero", "Guardar": "guardar", "Guardar como…": "guardar", "Automático": "varita",
  "Añadir un audio…": "carpeta", "Poner otro audio…": "carpeta", "Círculo": "circulo", "Rectángulo": "rectangulo", "Degradado": "degradado" };

function insBoton(texto, clic, { titulo, activo = false, desactivado = false } = {}) {
  const b = ins("button", activo ? "activo" : "", texto);
  b.type = "button"; b.disabled = desactivado;
  if (INS_ICONOS[texto]) soloIcono(b, INS_ICONOS[texto], texto, titulo); else if (titulo) b.title = titulo;
  b.addEventListener("click", clic);
  return b;
}

function insSelect(opciones, valor, alCambiar) {
  const s = ins("select");
  for (const [v, t] of opciones) {
    const o = ins("option", "", t);
    o.value = String(v);
    s.append(o);
  }
  s.value = String(valor);
  s.addEventListener("change", () => alCambiar(s.value));
  return s;
}

function textoSegundos(v) { return String(Math.round(v * 100) / 100).replace(".", ","); }
function leerSegundos(t) { return Number(String(t).trim().replace(",", ".")); }
function textoVolumen(db) { return db <= -30 ? "Silencio" : db === 0 ? "0 dB" : `${String(db).replace("-", "−")} dB`; }
function textoFundido(s) { return s > 0 ? `${textoSegundos(s)} s` : "Automático"; }

/** La miniatura: la celda de la hoja de contacto del vídeo (a la mitad del trozo) o `vistas/mini/<id>.jpg` de la foto.
 * Siempre un `img`: nada de `<video>`. */
function insMiniatura(x) {
  const caja = ins("div", "ins-mini"), img = ins("img");
  img.alt = "";
  if (x.tipo === "foto") {
    const f = x.foto;
    if (!f.id) return caja;
    img.src = url(`vistas/mini/${f.id}.jpg`);
    img.className = "ins-foto";
    img.style.transform = `rotate(${f.giro || 0}deg)`;
  } else {
    const tm = x.toma, dur = tm.duracion_clip_s;
    if (!tm.hoja || !dur) return caja;
    const a = tm.trozo_entrada_s != null ? tm.trozo_entrada_s : tm.entrada_s;
    const b = tm.trozo_salida_s != null ? tm.trozo_salida_s : tm.salida_s;
    const k = limitar(Math.floor((a + b) / 2 / dur * 12), 0, 11), c = k % HOJA_VIDEO.cols, fila = Math.floor(k / HOJA_VIDEO.cols);
    img.src = url(tm.hoja);
    img.className = "ins-hoja";
    img.style.width = `${HOJA_VIDEO.cols * 100}%`; img.style.height = `${HOJA_VIDEO.filas * 100}%`;
    img.style.left = `${-c * 100}%`; img.style.top = `${-fila * 100}%`;
  }
  caja.append(img);
  return caja;
}

// --- aplicar ediciones ---------------------------------------------------------------------------------------------

/** Manda una edición ya (una a una, en cola) y recarga la línea; las refs se vuelven a elegir por su ref nueva. */
function insEditar(cuerpo, refs) {
  const p = INS.cadena.then(() => aplicarEdicion(cuerpo, refs));
  INS.cadena = p.catch(() => {});
  return p;
}

/** Varias ediciones seguidas (clips y fotos de una selección mezclada, o fotos de varios segmentos): cada una es un cambio
 * del motor con su propio «deshacer». Se recarga la línea tras cada una; si una falla, no se manda el resto. */
function insEditarGrupos(cuerpos, refs) {
  if (cuerpos.length === 1) return insEditar(cuerpos[0], refs);
  const p = INS.cadena.then(async () => {
    for (let i = 0; i < cuerpos.length; i++) if (!(await aplicarEdicion(cuerpos[i], refs))) {
      // lo anterior quedó hecho: que se sepa, junto al motivo del rechazo
      if (i) estadoLinea(`${$("#lin-estado").textContent} · ${i === 1 ? "La primera parte quedó hecha: se quita con un ↶." : `Las ${i} primeras partes quedaron hechas: se quitan con ${i} ↶.`}`, true);
      return false;
    }
    estadoLinea(`Aplicado en ${cuerpos.length === 2 ? "dos" : cuerpos.length} pasos: para deshacerlo hay que deshacer ${cuerpos.length === 2 ? "dos veces" : `${cuerpos.length} veces`}.`, false);
    return true;
  });
  INS.cadena = p.catch(() => {});
  return p;
}

/** Un valor de un deslizador: se aplica a la vista previa al momento y se guarda 400 ms después del último movimiento. */
function insProgramar(campo, valor, refs, construir, restaurar) {
  const f = INS.campos[campo] || (INS.campos[campo] = { volando: false, sucio: false, timer: 0 });
  f.valor = valor; f.refs = refs; f.construir = construir; f.sucio = true;
  if (!f.restaurar) f.restaurar = restaurar;
  clearTimeout(f.timer);
  f.timer = setTimeout(() => insEnviar(campo), INS.ESPERA_MS);
}

async function insEnviar(campo) {
  const f = INS.campos[campo];
  f.timer = 0;
  if (INS.pulsado) { f.timer = setTimeout(() => insEnviar(campo), INS.ESPERA_MS); return; }
  if (f.volando) return;                    // al terminar mira si llegó otro valor
  while (f.sucio && !f.timer) {
    f.sucio = false; f.volando = true;
    let ok = false;
    try {
      const c = f.construir(f.valor);
      ok = Array.isArray(c) ? await insEditarGrupos(c, f.refs) : await insEditar(c, f.refs);
    } finally { f.volando = false; }
    if (!ok && !f.sucio) { if (f.restaurar) f.restaurar(); f.restaurar = null; if (!f.timer) pintarInspector(); }
    else if (ok) f.restaurar = null;
  }
}

/** Antes de repintar (la selección cambia o llega una recarga): lo que esperaba su plazo se manda ya. */
function insVolcar() {
  for (const campo of Object.keys(INS.campos)) {
    const f = INS.campos[campo];
    if (f.timer) { clearTimeout(f.timer); insEnviar(campo); }
  }
}

/** Manda ya lo que espera su plazo y espera a que todo lo del inspector esté guardado (antes de salir de la Línea). */
async function insVaciar() {
  const ocupado = () => Object.values(INS.campos).some(f => f.timer || f.volando || f.sucio);
  for (let i = 0; i < 6 && ocupado(); i++) { insVolcar(); await INS.cadena; await Promise.resolve(); }
  await INS.cadena;
}

/** El valor que enseña un deslizador: el que está por guardar, solo si es de estos mismos clips (`refs`). */
function insValor(campo, real, refs) {
  const f = INS.campos[campo];
  return f && (f.sucio || f.volando) && f.refs.join("|") === refs.join("|") ? f.valor : real;
}

/** Un deslizador con etiqueta de valor. `local(v)` aplica el valor a las tomas en memoria y devuelve cómo deshacerlo. */
function insRango(campo, { min, max, paso, valor, texto, refs, cuerpo, local, varios = false }) {
  const r = ins("input", "ins-rango"), t = ins("span", "ins-valor");
  r.type = "range"; r.min = String(min); r.max = String(max); r.step = String(paso);
  const v0 = insValor(campo, valor, refs);
  const f = INS.campos[campo], pendiente = !!f && (f.sucio || f.volando) && f.refs.join("|") === refs.join("|");
  r.value = String(v0); t.textContent = varios && !pendiente ? "Varios" : texto(v0);
  r.addEventListener("input", () => {
    const v = Number(r.value);
    t.textContent = texto(v);
    const restaurar = local(v);
    insProgramar(campo, v, refs, v2 => cuerpo(v2, refs), restaurar);
  });
  return [r, t];
}

/** Aplica a las tomas en memoria un cambio de `campo` y devuelve la función que lo deshace. */
function insLocal(xs, campo) {
  const antes = xs.map(x => insDe(x)[campo]);
  return v => {
    for (const x of xs) insDe(x)[campo] = v;
    return () => xs.forEach((x, i) => { if (antes[i] === undefined) delete insDe(x)[campo]; else insDe(x)[campo] = antes[i]; });
  };
}

/** Los datos del clip (la toma) o de la foto de un elemento de la línea. */
function insDe(x) { return x.tipo === "foto" ? x.foto : x.toma; }

// --- los paneles ---------------------------------------------------------------------------------------------------

function insAyuda() {
  return ins("p", "ins-ayuda", "Elige un clip o una foto.");
}

/** Volumen, música bajo el clip y (con un solo clip) fundidos: son de la voz (y de la apertura). Un clip sin voz no tiene
 * nada de esto que ajustar: ni el mudo ni el «ambiente», que suena a su nivel (sección Efectos) con fundidos fijos. De varios
 * elegidos, solo se cambian los que llevan voz (`refs` son todos los elegidos, para que sigan elegidos). */
function insSonido(xs, refs, unico) {
  const caja = ins("div", "ins-grupo");
  const conVoz = xs.filter(x => x.toma.voz || x.toma.ancla === "apertura");
  if (!conVoz.length) {
    return caja;
  }
  const t0 = conVoz[0].toma, localVol = insLocal(conVoz, "volumen_db"), refsVoz = conVoz.map(refDe);
  const [rv, tv] = insRango("volumen", { min: -30, max: 0, paso: 1, valor: t0.volumen_db || 0, texto: textoVolumen, refs,
    cuerpo: v => ({ accion: "volumen", refs: refsVoz, db: v }), local: localVol });
  caja.append(insFila("Volumen", rv, tv));
  const duck = insSelect([[-14, "Normal"], [-20, "Más baja"], [0, "Sin bajar"]], t0.duck_db == null ? -14 : t0.duck_db, v => {
    const db = Number(v);
    const restaurar = insLocal(conVoz, "duck_db")(db);
    // si el motor lo rechaza, el valor local vuelve a lo que había (como los deslizadores)
    insEditar({ accion: "duck", refs: refsVoz, db }, refs).then(ok => { if (!ok) { restaurar(); pintarInspector(); } },
      () => { restaurar(); pintarInspector(); });
  });
  duck.title = "Cuánto baja la música mientras habla este clip";
  caja.append(insFila("Música bajo el clip", duck));
  if (unico) {
    const [re, te] = insRango("fundido_entrada", { min: 0, max: 1, paso: 0.05, valor: t0.fundido_entrada_s || 0, texto: textoFundido, refs,
      cuerpo: (v, r) => ({ accion: "fundidos", refs: r, entrada_s: v }), local: insLocal(xs, "fundido_entrada_s") });
    const [rs, ts] = insRango("fundido_salida", { min: 0, max: 1, paso: 0.05, valor: t0.fundido_salida_s || 0, texto: textoFundido, refs,
      cuerpo: (v, r) => ({ accion: "fundidos", refs: r, salida_s: v }), local: insLocal(xs, "fundido_salida_s") });
    caja.append(insFila("Fundido al entrar", re, te), insFila("Fundido al salir", rs, ts));
    if (t0.ancla === "apertura" && !t0.rampa) caja.append(insSilencios(refs));
  }
  return caja;
}

/** Quitar las pausas de la apertura: lo que se calla sale del montaje y lo demás se junta. Con música no, que los cortes van a compás. */
function insSilencios(refs) {
  const sel = insSelect([[0.5, "Más de 0,5 s"], [0.8, "Más de 0,8 s"], [1.2, "Más de 1,2 s"], [2, "Más de 2 s"]], INS.pausa || 0.8, v => { INS.pausa = Number(v); });
  sel.title = "Desde cuánto rato callado se quita";
  const quitar = insBoton("Quitar", () => insEditar({ accion: "silencios", refs, pausa_s: INS.pausa || 0.8 }, []), { titulo: "Quita del clip los ratos en que no se habla" });
  return insFila("Silencios", sel, quitar);
}

// --- Efectos: sonido, zoom y fundidos de imagen ------------------------------------------------------------------------

const INS_VELOCIDADES = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4, 6, 8];
const INS_ZOOMS = [["ninguno", "Ninguno"], ["acercar", "Acercar"], ["alejar", "Alejar"]];
const INS_SONIDOS = [["mudo", "Mudo"], ["ambiente", "Ambiente"], ["voz", "Voz"]];

function textoNivel(db) { return `${String(db).replace("-", "−")} dB`; }
function textoPorcentaje(p) { return `${String(Math.round(p * 10) / 10).replace(".", ",")} %`; }
function textoFundidoImagen(s) { return s > 0 ? `${textoSegundos(s)} s` : "Sin fundido"; }

/** El valor común de `f(x)` en todos los elegidos, o undefined si difieren. */
function insComun(xs, f) { const v = f(xs[0]); return xs.every(x => f(x) === v) ? v : undefined; }

/** Un selector que enseña «Varios» si los elegidos no coinciden (volver a elegir «Varios» no hace nada). */
function insSelectComun(opciones, comun, alCambiar) {
  const ops = comun === undefined ? [["", "Varios"], ...opciones] : opciones;
  return insSelect(ops, comun === undefined ? "" : comun, v => { if (v !== "") alCambiar(v); });
}

/** Las ediciones de una selección: una para los clips (`hacerClip(refs)`) y una por cada segmento de fotos
 * (`hacerFoto(sid, archivos)`); sin `hacerFoto`, las fotos se dejan como están. */
function insCuerpos(xs, hacerClip, hacerFoto) {
  const cuerpos = [], clips = xs.filter(x => x.tipo !== "foto");
  if (clips.length) cuerpos.push(hacerClip(clips.map(refDe)));
  if (!hacerFoto) return cuerpos;
  const porSegmento = new Map();
  for (const x of xs) if (x.tipo === "foto") {
    if (!porSegmento.has(x.seg.id)) porSegmento.set(x.seg.id, []);
    porSegmento.get(x.seg.id).push(x.foto.archivo);
  }
  for (const [sid, archivos] of porSegmento) cuerpos.push(hacerFoto(sid, archivos));
  return cuerpos;
}

/** Aplica ya los cuerpos de un selector; si el motor los rechaza, el selector vuelve a lo que había. */
function insAplicarSelect(cuerpos, refs) {
  insEditarGrupos(cuerpos, refs).then(ok => { if (!ok) pintarInspector(); }, () => pintarInspector());
}

/** «Ritmo»: que la velocidad cambie dentro del clip. Los que suenan con su voz no la llevan. */
function insRampa(caja, clips, refs) {
  const comun = insComun(clips, x => x.toma.rampa ? x.toma.rampa.forma : "ninguna"), suyas = clips.map(refDe);
  const cuantoDe = x => x.toma.rampa && x.toma.rampa.cantidad != null ? x.toma.rampa.cantidad : CANTIDAD_RAMPA;
  const sel = insSelectComun([["ninguna", "Constante"], ...Object.entries(RAMPAS).map(([k, r]) => [k, r[2]])], comun,
    forma => insAplicarSelect([{ accion: "rampa", refs: suyas, forma }], refs));
  sel.title = "Hace que la velocidad cambie dentro del clip, que la imagen se pare o que vaya hacia atrás. Dura lo mismo y enseña el mismo trozo de vídeo; se ve cuando la copia está lista";
  caja.append(insFila("Ritmo", sel));
  if (!comun || comun === "ninguna" || comun === "atras" || comun === "vaiven") return;
  const para = comun === "congela", poner = (x, c) => { x.toma.rampa = { ...(x.toma.rampa || {}), forma: comun, ...c }; };
  if (para) {
    const enDe = x => x.toma.rampa && x.toma.rampa.en != null ? x.toma.rampa.en : EN_RAMPA;
    const [re, te] = insRango("efecto_rampa_en", { min: 0, max: 100, paso: 1, texto: textoPorcentaje, refs, valor: enDe(clips[0]), varios: insComun(clips, enDe) === undefined,
      cuerpo: v => [{ accion: "rampa", refs: suyas, forma: comun, en: v }],
      local: v => { const antes = clips.map(x => x.toma.rampa); clips.forEach(x => poner(x, { en: v })); return () => clips.forEach((x, i) => { x.toma.rampa = antes[i]; }); } });
    re.title = "En qué punto del clip se para la imagen";
    caja.append(insFila("Se para en", re, te));
    const x = clips[0], t = tiempoLinea();
    if (clips.length === 1 && t > x.ini && t < x.fin) caja.append(insBoton("Congelar en el cabezal", () =>
      insAplicarSelect([{ accion: "rampa", refs: suyas, forma: comun, en: Math.round(limitar((tiempoLinea() - x.ini) / (x.fin - x.ini), 0, 1) * 1000) / 10 }], refs), { titulo: "Para la imagen en el instante que se ve" }));
  }
  const [r, t] = insRango("efecto_rampa", { min: 10, max: 100, paso: 5, texto: textoPorcentaje, refs, valor: cuantoDe(clips[0]),
    varios: insComun(clips, cuantoDe) === undefined, cuerpo: v => [{ accion: "rampa", refs: suyas, forma: comun, cantidad: v }],
    local: v => { const antes = clips.map(x => x.toma.rampa); for (const x of clips) poner(x, { cantidad: v });
      return () => clips.forEach((x, i) => { x.toma.rampa = antes[i]; }); } });
  r.title = para ? "Qué parte del clip está parada" : "Cuánto se nota el cambio de velocidad";
  caja.append(insFila(para ? "Parada" : "Cuánto cambia", r, t));
}

/** «Cámara lenta»: de dónde salen los fotogramas que faltan. Solo si alguno va lento. */
function insLenta(caja, clips, refs) {
  const lentos = clips.filter(x => vaLenta(x.toma));
  if (!lentos.length) return;
  const sel = insSelectComun([["fluida", "Fluida"], ["mezcla", "Mezcla"]], insComun(lentos, x => x.toma.lenta || "fluida"),
    modo => insAplicarSelect([{ accion: "lenta", refs: lentos.map(refDe), modo }], refs));
  sel.title = "Los fotogramas que faltan al ir despacio. Fluida: se inventan siguiendo el movimiento. Mezcla: se funden los vecinos; para cuando algo se deforme";
  caja.append(insFila("Cámara lenta", sel));
}

/** Efectos de los elegidos (clips, fotos o ambos): sonido (solo los clips), zoom y fundidos de imagen. */
function insEfectos(xs, refs) {
  const caja = ins("div", "ins-grupo");
  const clips = xs.filter(x => x.tipo !== "foto"), fotos = xs.filter(x => x.tipo === "foto");
  // la apertura suena siempre entera: no lleva «Sonido del clip»; si va elegida con otros, lo dice el globo
  const sonoros = clips.filter(x => x.toma.ancla !== "apertura");
  if (sonoros.length) {
    const comun = insComun(sonoros, sonidoDe);
    const sel = insSelectComun(INS_SONIDOS, comun, modo => insAplicarSelect(
      insCuerpos(sonoros, r => ({ accion: "sonido", refs: r, modo })), refs));
    sel.title = "Qué se oye del clip: nada, el sonido de fondo bajo la música o la voz de siempre"
      + (sonoros.length < clips.length ? ". La apertura no cambia: suena entera" : "");
    caja.append(insFila("Sonido del clip", sel));
    if (comun === "ambiente") {
      const nivelDe = x => x.toma.nivel_db == null ? EFECTOS_CONST.NIVEL_DEFECTO_DB : x.toma.nivel_db;
      const [rn, tn] = insRango("efecto_nivel", { min: EFECTOS_CONST.NIVEL_MIN_DB, max: 0, paso: 1, texto: textoNivel, refs,
        valor: nivelDe(sonoros[0]), varios: insComun(sonoros, nivelDe) === undefined,
        cuerpo: v => insCuerpos(sonoros, r => ({ accion: "sonido", refs: r, modo: "ambiente", nivel_db: v })),
        local: insLocal(sonoros, "nivel_db") });
      rn.title = "Cuánto suena el clip respecto a la música";
      caja.append(insFila("Nivel del ambiente", rn, tn));
    }
  }
  if (clips.length) {
    const vel = insComun(clips, x => String(velDe(x.toma))), extra = clips.map(x => velDe(x.toma)).filter(v => !INS_VELOCIDADES.includes(v));
    const sv = insSelectComun([...new Set([...INS_VELOCIDADES, ...extra])].sort((a, b) => a - b).map(v => [v, v === 1 ? "Normal" : textoVelocidad(v)]), vel,
      v => insAplicarSelect([{ accion: "velocidad", refs: clips.map(refDe), v: Number(v) }], refs));
    sv.title = "Cámara rápida o lenta. El clip sigue durando lo mismo y enseña más o menos trozo de vídeo; los que llevan voz conservan la frase entera y cambia lo que duran";
    caja.append(insFila("Velocidad", sv));
    const mudos = clips.filter(x => !x.toma.voz && x.toma.ancla !== "apertura");
    if (mudos.length) insRampa(caja, mudos, refs);
    insLenta(caja, clips, refs);
  }
  // zoom: «Predeterminado» (el lento de siempre) solo existe en las fotos
  const soloFotos = !clips.length;
  const modoDe = x => { const z = insDe(x).zoom; return z || (x.tipo === "foto" ? "predeterminado" : "ninguno"); };
  const modo = insComun(xs, modoDe);
  const opciones = soloFotos ? [["predeterminado", "Predeterminado (lento)"], ...INS_ZOOMS] : INS_ZOOMS;
  const zoom = insSelectComun(opciones, modo, m => insAplicarSelect(
    insCuerpos(xs, r => ({ accion: "zoom", refs: r, modo: m }),
      (sid, archivos) => ({ accion: "foto_zoom", sid, archivos, modo: m })), refs));
  zoom.title = "Acerca o aleja la imagen poco a poco durante todo el clip";
  caja.append(insFila("Zoom", zoom));
  if (modo === "acercar" || modo === "alejar") {
    const pctDe = x => insDe(x).zoom_pct == null ? EFECTOS_CONST.ZOOM_PCT_DEFECTO : insDe(x).zoom_pct;
    const [rz, tz] = insRango("efecto_zoom_pct", { min: EFECTOS_CONST.ZOOM_PCT_MIN, max: EFECTOS_CONST.ZOOM_PCT_MAX, paso: 1, texto: textoPorcentaje, refs,
      valor: pctDe(xs[0]), varios: insComun(xs, pctDe) === undefined,
      cuerpo: v => insCuerpos(xs, r => ({ accion: "zoom", refs: r, modo, pct: v }),
        (sid, archivos) => ({ accion: "foto_zoom", sid, archivos, modo, pct: v })),
      local: insLocal(xs, "zoom_pct") });
    rz.title = "Cuánto crece (o encoge) la imagen entre el principio y el final";
    caja.append(insFila("Cantidad de zoom", rz, tz));
  }
  // fundidos de imagen: desde y hacia negro
  for (const [clave, etq, campo, arg] of [["entrada", "Entra desde negro", "fundido_img_entrada_s", "entrada_s"],
                                         ["salida", "Sale a negro", "fundido_img_salida_s", "salida_s"]]) {
    const [rf, tf] = insRango(`efecto_fundido_${clave}`, { min: 0, max: EFECTOS_CONST.FUNDIDO_IMG_MAX_S, paso: 0.05, texto: textoFundidoImagen, refs,
      valor: insDe(xs[0])[campo] || 0, varios: insComun(xs, x => insDe(x)[campo] || 0) === undefined,
      cuerpo: v => insCuerpos(xs, r => ({ accion: "fundido_imagen", refs: r, [arg]: v }),
        (sid, archivos) => ({ accion: "foto_fundido_imagen", sid, archivos, [arg]: v })),
      local: insLocal(xs, campo) });
    rf.title = clave === "entrada" ? "La imagen aparece desde negro al empezar el clip" : "La imagen se funde a negro al acabar el clip";
    caja.append(insFila(etq, rf, tf));
  }
  // la transición: solo los que tienen otro delante en su segmento
  const enc = xs.filter(anteriorDe);
  if (enc.length) {
    const conFotos = enc.some(x => x.tipo === "foto"), deCual = x => encadenadoDe(insDe(x)) ? insDe(x).transicion || "disolver" : "corte";
    const cual = insComun(enc, deCual);
    const st = insSelectComun([["corte", "Ninguna (corte)"], ...Object.entries(TRANSICIONES).filter(([, [, foto]]) => foto || !conFotos).map(([k, [n]]) => [k, n])], cual,
      transicion => insAplicarSelect(insCuerpos(enc, r => ({ accion: "fundido_imagen", refs: r, transicion }),
        (sid, archivos) => ({ accion: "foto_fundido_imagen", sid, archivos, transicion })), refs));
    st.title = "Cómo se pasa del anterior a este, desde el corte. Sustituye al fundido desde negro; no cambia lo que dura nada";
    caja.append(insFila("Transición", st));
    if (cual === "corte") return caja;
    const [re, te] = insRango("efecto_encadenado", { min: 0, max: EFECTOS_CONST.FUNDIDO_IMG_MAX_S, paso: 0.05, texto: textoFundidoImagen, refs,
      valor: encadenadoDe(insDe(enc[0])), varios: insComun(enc, x => encadenadoDe(insDe(x))) === undefined,
      cuerpo: v => insCuerpos(enc, r => ({ accion: "fundido_imagen", refs: r, encadenado_s: v }),
        (sid, archivos) => ({ accion: "foto_fundido_imagen", sid, archivos, encadenado_s: v })),
      local: insLocal(enc, "encadenado_s") });
    re.title = "Cuánto dura la transición, desde el corte";
    caja.append(insFila("Dura", re, te));
  }
  return caja;
}

/** Las secciones de texto (textos.js), de revelado (revelado.js), de encuadre (encuadre.js), de corrección de color y de sonido (correccion.js) y de imagen dentro de imagen (recuadro.js), que cargan después. */
function insCorrecciones(xs, refs) {
  return [...(typeof txtSecciones === "function" ? txtSecciones(xs, refs) : []), ...(typeof narSecciones === "function" ? narSecciones(xs, refs) : []), ...(typeof revSecciones === "function" ? revSecciones(xs) : []), ...(typeof encSecciones === "function" ? encSecciones(xs, refs) : []), ...(typeof corSecciones === "function" ? corSecciones(xs, refs) : []),
    ...(typeof recSecciones === "function" ? recSecciones(xs, refs) : [])];
}

/** Un campo de segundos (entrada o salida): Intro aplica, Esc deshace lo tecleado. */
function insCampoTiempo(x, lado, ref) {
  const tm = x.toma;
  const orig = lado === "entrada" ? (tm.trozo_entrada_s != null ? tm.trozo_entrada_s : tm.entrada_s)
    : (tm.trozo_salida_s != null ? tm.trozo_salida_s : tm.salida_s);
  const i = ins("input", "ins-tiempo");
  i.type = "text"; i.value = textoSegundos(orig); i.inputMode = "decimal";
  let enviado = null;
  const aplicar = () => {
    const v = leerSegundos(i.value);
    if (!Number.isFinite(v)) { i.value = textoSegundos(orig); return; }
    if (Math.abs(v - orig) < 0.0005 || v === enviado) return;
    enviado = v;
    insEditar({ accion: "ajustar", refs: [ref], [lado]: v }, [ref]);
  };
  i.addEventListener("keydown", ev => {
    if (ev.key === "Enter") { ev.preventDefault(); aplicar(); }
    else if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); i.value = textoSegundos(orig); }
  });
  i.addEventListener("change", aplicar);
  return i;
}

function insPosicion(tm) {
  if (tm.tras === "inicio") return "Al principio del segmento";
  if (tm.tras && typeof tm.tras === "object") return `Tras ${nombreSinExt(tm.tras.archivo)} ${mss(tm.tras.entrada_s)}`;
  return "En su hora";
}

function insPanelClip(x) {
  const tm = x.toma, ref = refDe(x), refs = [ref], caja = ins("div", "ins-panel");
  const cab = ins("div", "ins-cab");
  const datos = ins("div", "ins-datos");
  const arch = ins("div", "ins-archivo", tm.archivo), desc = ins("div", "ins-desc", tm.descripcion || "");
  arch.title = tm.archivo; desc.title = tm.descripcion || "";
  datos.append(arch, desc);
  cab.append(insMiniatura(x), datos);
  const ent = tm.trozo_entrada_s != null ? tm.trozo_entrada_s : tm.entrada_s;
  const sal = tm.trozo_salida_s != null ? tm.trozo_salida_s : tm.salida_s;
  caja.append(insSeccion("clip", "Clip", cab,
    insFila("Entrada", insCampoTiempo(x, "entrada", ref), ins("span", "ins-unidad", "s")),
    insFila("Salida", insCampoTiempo(x, "salida", ref), ins("span", "ins-unidad", "s")),
    insFila("Duración", ins("span", "ins-valor", seg((sal - ent) / velDe(tm)))),
    insFila("En el montaje", ins("span", "ins-valor", seg(x.fin - x.ini)))));
  const voz = ins("input"); voz.type = "checkbox"; voz.checked = !!tm.voz;
  voz.addEventListener("change", () => insEditar({ accion: "voz", refs, on: voz.checked }, refs));
  const lv = ins("label", "casilla"); lv.append(voz);
  caja.append(insSeccion("sonido", "Sonido", insFila("Con voz", lv), insSonido([x], refs, true)));
  caja.append(insSeccion("efectos", "Efectos", insEfectos([x], refs)), ...insCorrecciones([x], refs));
  const pos = ins("span", "ins-valor", insPosicion(x.toma));
  pos.title = pos.textContent;
  const com = ins("textarea", "ins-comentario"); com.rows = 2; com.value = tm.comentario || "";
  com.placeholder = "";
  com.addEventListener("change", () => insEditar({ accion: "comentario", refs, texto: com.value }, refs));
  caja.append(insSeccion("montaje", "Montaje",
    insFila("Estado", insSelect([["elegido", "Elegido"], ["descartado", "Descartado"]], "elegido",
      v => insEditar({ accion: "estado", refs, estado: v }, refs))),
    insFila("Ancla", insSelect([["ninguna", "Ninguna"], ["apertura", "Apertura"], ["estribillo", "Estribillo"], ["final", "Final"]],
      tm.ancla || "ninguna", v => insEditar({ accion: "ancla", refs, ancla: v === "ninguna" ? null : v }, refs))),
    insFila("Posición", pos,
      insBoton("Volver a su hora", () => insEditar({ accion: "mover", refs, en_su_hora: true }, refs),
        { desactivado: !tm.tras, titulo: "Quita el «tras» y lo deja en su hora" })),
    insFila("Nota", com),
    insBoton("Ver en Escenas", () => insVerEnEscenas(x), { titulo: "Abre la pestaña Escenas con este trozo a la vista" })));
  return caja;
}

function insAccionesFotos(xs) {
  const refs = xs.map(refDe), unica = xs.length === 1 ? xs[0] : null, caja = ins("div", "ins-botones");
  caja.append(
    insBoton("Quitar del montaje", () => insEditar({ accion: "foto_estado", refs, elegida: false }, refs)),
    insBoton("Girar a la izquierda", () => insEditar({ accion: "foto_giro", refs, grados: -90 }, refs)),
    insBoton("Girar a la derecha", () => insEditar({ accion: "foto_giro", refs, grados: 90 }, refs)));
  if (unica) {
    caja.append(insBoton(unica.foto.final ? "Es la foto del cierre" : "Foto del cierre",
      () => insEditar({ accion: "foto_final", refs }, refs), { desactivado: !!unica.foto.final, activo: !!unica.foto.final }));
  }
  return caja;
}

function insCompasesPorFoto(s, refs) {
  const i = ins("input"); i.type = "number"; i.min = "1"; i.step = "1"; i.className = "corto";
  i.value = s.compases_por_foto != null ? String(s.compases_por_foto) : "";
  let enviado = null;
  const aplicar = () => {
    const n = Math.round(Number(i.value));
    if (!(n >= 1) || n === enviado || n === s.compases_por_foto) return;
    enviado = n;
    insEditar({ accion: "fotos_compases", sid: s.id, n }, refs);
  };
  i.addEventListener("keydown", ev => { if (ev.key === "Enter") { ev.preventDefault(); aplicar(); } });
  i.addEventListener("change", aplicar);
  return insFila("Compases por foto", i);
}

function insPanelFoto(xs) {
  const caja = ins("div", "ins-panel"), refs = xs.map(refDe), hijos = [];
  if (xs.length === 1) {
    const x = xs[0], cab = ins("div", "ins-cab"), datos = ins("div", "ins-datos");
    const arch = ins("div", "ins-archivo", x.foto.archivo), desc = ins("div", "ins-desc", x.foto.descripcion || "");
    arch.title = x.foto.archivo; desc.title = x.foto.descripcion || "";
    datos.append(arch, desc);
    cab.append(insMiniatura(x), datos);
    hijos.push(cab, insFila("En el montaje", ins("span", "ins-valor", seg(x.fin - x.ini))));
  } else hijos.push(ins("div", "ins-cuenta", `${xs.length} fotos elegidas`));
  hijos.push(insAccionesFotos(xs));
  caja.append(insSeccion("foto", "Foto", ...hijos), insSeccion("efectos", "Efectos", insEfectos(xs, refs)), ...insCorrecciones(xs, refs),
    insSeccion("segmento", "Segmento", insCompasesPorFoto(xs[0].seg, refs)));
  return caja;
}

function insPanelVarios(xs) {
  const caja = ins("div", "ins-panel");
  if (xs.every(x => x.tipo === "foto")) return insPanelFoto(xs);
  if (xs.some(x => x.tipo === "foto")) {
    caja.append(ins("div", "ins-cuenta", `${xs.length} elegidos`),
      ins("p", "ins-ayuda", "Clips y fotos: solo efectos."),
      insSeccion("efectos", "Efectos", insEfectos(xs, xs.map(refDe))), ...insCorrecciones(xs, xs.map(refDe)));
    return caja;
  }
  const refs = xs.map(refDe);
  caja.append(ins("div", "ins-cuenta", `${xs.length} clips elegidos`));
  const botones = (etq, pares) => { const c = ins("div", "ins-botones"); for (const [t, f] of pares) c.append(insBoton(t, f)); return insFila(etq, c); };
  caja.append(insSeccion("sonido", "Sonido",
    botones("Voz", [["Con voz", () => insEditar({ accion: "voz", refs, on: true }, refs)],
      ["Sin voz", () => insEditar({ accion: "voz", refs, on: false }, refs)]]),
    insSonido(xs, refs, false)));
  caja.append(insSeccion("efectos", "Efectos", insEfectos(xs, refs)), ...insCorrecciones(xs, refs));
  caja.append(insSeccion("montaje", "Montaje",
    botones("Estado", [["Elegidos", () => insEditar({ accion: "estado", refs, estado: "elegido" }, refs)],
      ["Descartados", () => insEditar({ accion: "estado", refs, estado: "descartado" }, refs)]]),
    botones("Posición", [["Volver a su hora", () => insEditar({ accion: "mover", refs, en_su_hora: true }, refs)]])));
  return caja;
}

// --- Ver en Escenas -----------------------------------------------------------------------------------------------------

/** Abre la pestaña Escenas en el segmento del clip y deja su trozo a la vista (resaltado y centrado). */
async function insVerEnEscenas(x) {
  await insVaciar();
  const tm = x.toma, sid = x.seg.id, ent = tm.trozo_entrada_s != null ? tm.trozo_entrada_s : tm.entrada_s;
  return irA("escenas", sid, {
    alCargar: () => {
      if (E.sid !== sid) return;
      const tz = E.trozos.find(t => t.archivo === tm.archivo && Math.abs(t.entrada_s - ent) < 0.05)
        || E.trozos.find(t => t.archivo === tm.archivo);
      if (!tz || !tz._el) return;
      tz._el.classList.add("resaltado");
      setTimeout(() => tz._el && tz._el.classList.remove("resaltado"), 2000);
      tz._el.scrollIntoView({ behavior: "smooth", block: "center" });
    },
  });
}

// --- pintar --------------------------------------------------------------------------------------------------------------

/** Repinta el inspector: solo cuando cambia la selección o llega una recarga de la línea. */
function pintarInspector() {
  const cont = $("#inspector");
  if (!cont) return;
  if (INS.pulsado) { INS.porPintar = true; return; }
  INS.porPintar = false;
  insVolcar();
  INS.pinturas++;
  const xs = itemsSeleccionados(), dejar = insSitio(cont);
  if (!xs.length && EDL.porElegir) return;        // recargando tras una edición: enseguida se vuelve a elegir lo mismo
  cont.textContent = "";
  if (!xs.length) cont.append(typeof mezPanel === "function" && L.datos ? mezPanel() : insAyuda());
  else if (xs.length > 1) cont.append(insPanelVarios(xs));
  else cont.append(xs[0].tipo === "foto" ? insPanelFoto(xs) : insPanelClip(xs[0]));
  dejar();
  if (typeof encPintar === "function") encPintar(L.jugando || !COR.visto ? null : COR.visto.x);       // la rejilla depende de lo elegido
}

/** Por dónde iba el inspector (desplazamiento y control con el foco): la función que lo devuelve ahí tras repintar. Cada
 * ajuste guardado repinta, y sin esto se volvería arriba en mitad de una corrección. */
function insSitio(cont) {
  const caja = $(".lin-lateral"), y = INS.bajado, act = document.activeElement;
  const etq = act && act !== cont && cont.contains(act) && typeof act.getAttribute === "function" ? act.getAttribute("aria-label") : null;
  return () => {
    if (caja && y) caja.scrollTop = y;
    const e = etq && [...cont.querySelectorAll("[aria-label]")].find(x => x.getAttribute("aria-label") === etq);
    if (e) e.focus({ preventScroll: true });
  };
}

// mientras se arrastra un control no se repinta el inspector: al soltar, lo que quedara pendiente
{ const cont = $("#inspector"), caja = $(".lin-lateral");
  // por dónde va se apunta al moverse: preguntarlo al repintar obliga a recolocar antes toda la página
  if (caja) caja.addEventListener("scroll", () => { INS.bajado = caja.scrollTop; }, { passive: true });
  if (cont) {
    cont.addEventListener("pointerdown", () => { INS.pulsado = true; });
    for (const ev of ["pointerup", "pointercancel", "blur"]) window.addEventListener(ev, () => {
      if (!INS.pulsado) return;
      INS.pulsado = false;
      if (INS.porPintar) setTimeout(() => { if (INS.porPintar) pintarInspector(); }, 0);     // después del «input» y del «click»
    });
  } }
// la sección «Segmentos» es fija (está en index.html): solo hay que engancharle la memoria del estado
{ const sec = $("#sec-segs"); if (sec) insRecordar(sec, "segmentos"); }
pintarInspector();
