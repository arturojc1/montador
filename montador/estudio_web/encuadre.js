// Encuadre: ampliar, mover y girar la imagen de un clip o de una foto, y pasar despacio de un encuadre a otro. Las cuentas son las de
// montador/encuadre.py. Va después de correccion.js y zonas.js; estudio.js usa encPartes para colocar la imagen.
//
// Fluidez: es una transformación del <video>, como el zoom: la hace la tarjeta gráfica y no hay que preparar ninguna copia. Solo va dentro
// de la copia corregida si el clip lleva un recuadro o un encadenado (la copia se llama entonces «…-encuadrada»).
"use strict";

const ENC = {
  RANGOS: { escala: [100, 400, 100], x: [-100, 100, 0], y: [-100, 100, 0], giro: [-15, 15, 0] },
  VISTA: ["escala", "x", "y"],
  CUADRO: 16 / 9, HORIZONTAL_MIN: 1.2,
  ACERCA: 20,                 // lo que se amplía de más, en %, el segundo encuadre recién puesto
  aspectos: new Map(),        // id de la foto -> ancho/alto, visto al cargarla
  tocando: null,              // {refs, fin}: qué encuadre se ajusta, si hay dos
  colocando: null,            // refs de los que se colocan arrastrando en el visor
  gesto: null,
  corte: false,               // se enseña por dónde se corta al exportar en vertical
  FORMATO_CORTE: 9 / 16,
};

// --- las cuentas -------------------------------------------------------------------------------------------------------

const encDe = (e, k) => { const v = (e || {})[k]; return v == null ? ENC.RANGOS[k][2] : v; };
const encSuave = u => { const k = limitar(u, 0, 1); return k * k * (3 - 2 * k); };

/** [ancho, alto] de la imagen en cuadros, sin encuadrar: como encuadre.imagen. */
function encImagen(a, foto) {
  const c = ENC.CUADRO;
  if (!a || Math.abs(a - c) < 0.02) return [1, 1];
  return !foto && a >= ENC.HORIZONTAL_MIN ? [Math.max(1, a / c), Math.max(1, c / a)] : [Math.min(1, a / c), Math.min(1, c / a)];
}

function encGira(e) {
  const g = Math.abs(encDe(e, "giro")) * Math.PI / 180;
  return [Math.cos(g) + Math.sin(g) / ENC.CUADRO, Math.sin(g) * ENC.CUADRO + Math.cos(g)];
}

/** {s, x, y, hx, hy}: la escala y el centro de lo que se ve (en cuadros) con `u` del clip recorrido, y cuánto se puede apartar. Como encuadre.vista. */
function encVista(e, ancho, alto, u = 0) {
  const [a, b] = encGira(e), llena = e.fondo === "llenar", k = encSuave(u);
  const base = Math.max(1, llena || ancho >= 1 ? a / ancho : 1, llena || alto >= 1 ? b / alto : 1);
  const [z, x, y] = ENC.VISTA.map(c => { const v = encDe(e, c); return e.hasta ? v + (encDe(e.hasta, c) - v) * k : v; });
  const s = base * z / 100, hx = Math.max(0, (ancho - a / s) / 2), hy = Math.max(0, (alto - b / s) / 2);
  return { s, x: x / 100 * hx, y: y / 100 * hy, hx, hy };
}

function encAspectoFoto(f) { return ENC.aspectos.get(f.id) || f.aspecto || null; }

/** Cómo se coloca la imagen de `x` con `u` del clip recorrido: gira `g` grados y se amplía `s` después de llevar (cx, cy) al centro, sobre
 *  la imagen ampliada `e` (lo que tarda en llenar el cuadro) y, en las fotos, con su `giro`. */
function encPartes(x, u) {
  const foto = x.tipo === "foto", d = foto ? x.foto : x.toma, e = d.encuadre || {}, giro = foto ? d.giro || 0 : 0;
  const a0 = foto ? encAspectoFoto(d) : d.aspecto, a = a0 && giro % 180 ? 1 / a0 : a0;
  let [an, al] = encImagen(a, foto);
  let k = foto ? 1 : Math.max(an, al);
  if (giro % 180) k = a0 ? Math.min(1, ENC.CUADRO * a0) / Math.min(ENC.CUADRO, a0) : 1 / ENC.CUADRO;       // tumbada, vuelve a caber entera
  if (e.fondo === "difuminado") { an = Math.max(an, 1); al = Math.max(al, 1); }
  const v = encVista(e, an, al, u);
  return { ...v, cx: v.x, cy: v.y, g: encDe(e, "giro"), e: k, giro };
}

const encPct = n => `${(n * 100).toFixed(4)}%`;

/** El `transform` de la imagen, con el zoom `z` encima. */
function encTransforma(x, u, z = 1) {
  const p = encPartes(x, u);
  return `rotate(${p.g}deg) scale(${(p.s * z).toFixed(6)}) translate(${encPct(-p.cx)}, ${encPct(-p.cy)}) rotate(${p.giro}deg) scale(${p.e.toFixed(6)})`;
}

/** Lo mismo en una matriz, para una caja de w×h px con el origen en su centro. */
function encMatriz(x, u, z, w, h) {
  const p = encPartes(x, u);
  return new DOMMatrix().rotate(p.g).scale(p.s * z).translate(-p.cx * w, -p.cy * h).rotate(p.giro).scale(p.e);
}

/** Pone en el lienzo `g` (de w×h) la transformación contraria: lo que se dibuje se verá sin el encuadre de `x`. */
function encDeshacer(g, x, u, w, h) {
  const p = encPartes(x, u);
  g.translate(w / 2, h / 2); g.scale(1 / p.e, 1 / p.e); g.translate(p.cx * w, p.cy * h);
  g.scale(1 / p.s, 1 / p.s); g.rotate(-p.g * Math.PI / 180); g.translate(-w / 2, -h / 2);
}

function encLimpio(e) {
  const vista = (v, ks) => Object.fromEntries(ks.filter(k => v[k] != null && Math.round(v[k] * 100) / 100 !== ENC.RANGOS[k][2]).map(k => [k, Math.round(v[k] * 100) / 100]));
  const r = vista(e, Object.keys(ENC.RANGOS));
  if (e.fondo && e.fondo !== "negro") r.fondo = e.fondo;
  if (Math.round((e.vertical || 0) * 100)) r.vertical = Math.round(e.vertical * 100) / 100;
  if (e.hasta) {
    const h = vista(e.hasta, ENC.VISTA);
    if (ENC.VISTA.some(k => encDe(h, k) !== encDe(r, k))) r.hasta = h;
  }
  return r;
}

/** Como encuadre.fundir: null quita el campo; en `hasta` se cambia solo lo que se da. */
function encFundir(e, cambios) {
  const r = { ...(e || {}) };
  for (const [k, v] of Object.entries(cambios)) {
    if (v === null) delete r[k];
    else if (k === "hasta") {
      const h = { ...(r.hasta || Object.fromEntries(ENC.VISTA.filter(c => c in r).map(c => [c, r[c]]))), ...v };
      for (const c of Object.keys(h)) if (h[c] === null) delete h[c];
      r.hasta = h;
    } else r[k] = v;
  }
  return encLimpio(r);
}

/** Si a `d` le hace falta otra copia al pasar del encuadre `antes` al que tiene. */
function encRehace(x, antes) {
  const d = insDe(x), dif = e => !!e && e.fondo === "difuminado";
  return dif(antes) !== dif(d.encuadre) || (x.tipo !== "foto" && !!(d.recuadro || d.previo));
}

// --- el inspector ------------------------------------------------------------------------------------------------------

const encRefs = refs => refs.join("|");
function encFin(refs) { return !!ENC.tocando && ENC.tocando.fin && ENC.tocando.refs === encRefs(refs); }
function encColoca(refs) { return ENC.colocando === encRefs(refs); }

/** Lleva el cabezal a donde se ve el encuadre que se ajusta. */
function encIr(xs, fin) {
  if (L.jugando) return;
  const t = tiempoLinea(), x = xs.find(y => t >= y.ini - 1e-3 && t < y.fin) || xs[0];
  buscarLinea(fin ? x.fin - 0.02 : x.ini);
}

function encSecciones(xs, refs) {
  const caja = ins("div", "ins-grupo"), de = x => insDe(x).encuadre || {}, mueve = xs.every(x => de(x).hasta), fin = mueve && encFin(refs);
  const cambiar = c => corCambiar("encuadre", xs, refs, fin && !("giro" in c) && !("fondo" in c) && !("vertical" in c) ? { hasta: c } : c);
  const ya = c => { corCambiar("encuadre", xs, refs, c); insVolcar(); pintarInspector(); };
  const coloca = insBoton("Colocar en el visor", () => {
    ENC.colocando = encColoca(refs) ? null : encRefs(refs);
    if (typeof ZON !== "undefined") { ZON.activa = null; ZON.viendo = false; }
    corVer(xs); pintarInspector(); pintarLinea();
  }, { titulo: "Arrastra la imagen en el visor para moverla y usa la rueda para ampliarla. Otro clic lo deja", activo: encColoca(refs) });
  coloca.setAttribute("aria-pressed", String(encColoca(refs)));
  const cab = ins("div", "ins-botones");
  cab.append(coloca);
  if (xs.some(x => Object.keys(de(x)).length)) cab.append(insBoton("Quitar el encuadre", () => {
    ENC.tocando = null;
    insAplicarSelect(corCuerpos("encuadre", xs, { quitar: true }), refs);
  }, { titulo: "La imagen vuelve a verse entera y quieta" }));
  caja.append(cab);
  const mov = ins("div", "ins-botones");
  if (mueve) {
    for (const [es, t] of [[false, "Al empezar"], [true, "Al acabar"]]) {
      const b = insBoton(t, () => { ENC.tocando = { refs: encRefs(refs), fin: es }; encIr(xs, es); pintarInspector(); },
        { titulo: es ? "Ajusta el encuadre al que llega" : "Ajusta el encuadre del que sale", activo: fin === es });
      b.setAttribute("aria-pressed", String(fin === es));
      mov.append(b);
    }
    mov.append(insBoton("Dejar quieta", () => { ENC.tocando = null; ya({ hasta: null }); }, { titulo: "Quita el movimiento y se queda con el encuadre del principio" }));
  } else {
    mov.append(insBoton("Ir a otro encuadre", () => {
      ENC.tocando = { refs: encRefs(refs), fin: true };
      ya({ hasta: { escala: Math.min(ENC.RANGOS.escala[1], encDe(de(xs[0]), "escala") + ENC.ACERCA) } });
      encIr(xs, true);
    }, { titulo: "La imagen va despacio, durante todo el clip, del encuadre que tiene a otro que eliges" }));
  }
  caja.append(insFila("Movimiento", mov));
  const rango = (k, etq, paso, texto, ayuda) => corRango("encuadre", xs, refs, k, etq, { min: ENC.RANGOS[k][0], max: ENC.RANGOS[k][1], paso, neutro: ENC.RANGOS[k][2], texto, ayuda,
    leer: x => encDe(fin && k !== "giro" ? de(x).hasta : de(x), k), cambiar: v => cambiar({ [k]: v === ENC.RANGOS[k][2] ? null : v }) });
  caja.append(rango("escala", "Ampliar", 1, textoPorcentaje, "Cuánto se acerca la imagen"),
    rango("x", "Horizontal", 1, textoSigno, "Hacia qué lado se mira. Solo hace algo si sobra imagen por los lados"),
    rango("y", "Vertical", 1, textoSigno, "Hacia arriba o hacia abajo. Solo hace algo si sobra imagen"));
  if (!fin) caja.append(rango("giro", "Enderezar", 0.1, v => `${textoSigno(v)}°`, "Gira la imagen para poner recto el horizonte y la amplía lo justo para no enseñar las esquinas"));
  const sinLlenar = x => { const a = x.tipo === "foto" ? encAspectoFoto(x.foto) : x.toma.aspecto; return x.tipo === "foto" ? !a || Math.abs(a - ENC.CUADRO) >= 0.02 || !!((x.foto.giro || 0) % 180) : !!a && a < ENC.HORIZONTAL_MIN; };
  if (xs.every(sinLlenar)) {
    const s = insSelectComun([["negro", "Negro"], ["difuminado", "La imagen, borrosa"], ["llenar", "Sin huecos"]], insComun(xs, x => de(x).fondo || "negro"), v => ya({ fondo: v === "negro" ? null : v }));
    s.title = "Qué se ve a los lados cuando la imagen no llena la pantalla. «Sin huecos» la amplía hasta llenarla";
    s.setAttribute("aria-label", "Fondo");
    caja.append(insFila("Fondo", s));
  }
  const quieto = xs.every(x => { const v = encVista(de(x), ...encImagen(x.tipo === "foto" ? encAspectoFoto(x.foto) : x.toma.aspecto, x.tipo === "foto"), fin ? 1 : 0); return v.hx < 1e-6 && v.hy < 1e-6; });
  if (quieto) caja.append(ins("p", "ins-ayuda", "Amplía la imagen para poder moverla."));
  const corte = insBoton("Ver el corte vertical", () => { ENC.corte = !ENC.corte; pintarInspector(); pintarLinea(); },
    { titulo: "Oscurece en el visor lo que se queda fuera al exportar en vertical, para elegir hacia qué lado se corta", activo: ENC.corte });
  corte.setAttribute("aria-pressed", String(ENC.corte));
  const pie = ins("div", "ins-botones"); pie.append(corte);
  caja.append(pie);
  if (ENC.corte) {
    if (xs.some(x => encCorte(x, 0))) caja.append(corRango("encuadre", xs, refs, "vertical", "Hacia dónde", { min: -100, max: 100, paso: 1, neutro: 0, texto: textoSigno,
      ayuda: "Hacia qué lado de lo que se ve se corta al exportar en vertical o en cuadrado", leer: x => de(x).vertical || 0, cambiar: v => cambiar({ vertical: v || null }) }));
    else caja.append(ins("p", "ins-ayuda", "Aquí no hay nada que elegir: en vertical, las fotos van enteras sobre un fondo borroso o, con «Sin huecos», cortadas por el centro."));
  }
  return [insSubseccion("encuadre", "Encuadre", caja)];
}

// --- colocarla en el visor ---------------------------------------------------------------------------------------------

/** El elemento a la vista, si es uno de los que se colocan. */
function encColocado(x) {
  if (!ENC.colocando || !x || L.jugando) return null;
  const xs = itemsSeleccionados(), refs = xs.map(refDe);
  return encColoca(refs) && xs.includes(x) ? { xs, refs, fin: encFin(refs) && !!(insDe(x).encuadre || {}).hasta } : null;
}

/** {izq, ancho} de lo que queda en vertical, en partes del visor, con `u` del clip recorrido; null si va entero (una foto). Como encuadre.en_formato. */
function encCorte(x, u) {
  if (x.tipo === "foto") return null;
  const d = insDe(x), e = d.encuadre || {}, [an, al] = encImagen(d.aspecto, false), v = encVista(e, an, al, u), hay = Math.min(1, an * v.s), ancho = Math.min(ENC.FORMATO_CORTE / ENC.CUADRO, hay);
  return { izq: 0.5 + (e.vertical || 0) / 100 * (hay - ancho) / 2 - ancho / 2, ancho };
}

/** El corte vertical, encima de la imagen; también al reproducir: solo cambia algo al pasar de un clip a otro. */
function encPintarCorte(x, t) {
  const c = $("#lin-corte");
  if (!c) return;
  const ef = ENC.corte && x ? efectoImagen(x, t) : null, q = ENC.corte && x ? encCorte(x, (ef && ef.u) || 0) : null;
  if (c.hidden !== !q) c.hidden = !q;
  if (!q) return;
  const tr = `translateX(${(q.izq * 100).toFixed(2)}%) scaleX(${q.ancho.toFixed(4)})`, i = c.firstElementChild;
  if (i.dataset.tr !== tr) { i.dataset.tr = tr; i.style.transform = tr; }
}

/** Lo llama corAlPintar: la rejilla solo está en pausa, con el cabezal en lo que se coloca. */
function encPintar(x) {
  const c = $("#lin-encuadre");
  if (!c) return;
  const falta = !encColocado(x);
  if (c.hidden !== falta) c.hidden = falta;
}

function encPulsar(ev) {
  const x = COR.visto && COR.visto.x, a = encColocado(x);
  if (!a || ev.button) return;
  ev.preventDefault(); ev.stopPropagation();
  const caja = $(".lin-pantalla").getBoundingClientRect(), alto = Math.min(caja.height, caja.width / ENC.CUADRO);
  ENC.gesto = { ...a, x, p: encPartes(x, a.fin ? 1 : 0), x0: ev.clientX, y0: ev.clientY, alto };
  ev.currentTarget.setPointerCapture(ev.pointerId);
}

/** El encuadre {x, y} al arrastrar la imagen (dx, dy) px desde como estaba (`p`: encPartes), en un cuadro de `alto` px. */
function encArrastra(p, dx, dy, alto) {
  const g = -p.g * Math.PI / 180, u = (dx * Math.cos(g) - dy * Math.sin(g)) / (alto * ENC.CUADRO), v = (dx * Math.sin(g) + dy * Math.cos(g)) / alto;
  const lado = (c, d, h) => h < 1e-6 ? null : Math.round(limitar((c - d / p.s) / h * 100, -100, 100));
  const x = lado(p.cx, u, p.hx), y = lado(p.cy, v, p.hy);
  return { ...(x === null ? {} : { x: x || null }), ...(y === null ? {} : { y: y || null }) };
}

function encMover(ev) {
  const g = ENC.gesto;
  if (!g) return;
  const c = encArrastra(g.p, ev.clientX - g.x0, ev.clientY - g.y0, g.alto);
  if (Object.keys(c).length) corCambiar("encuadre", g.xs, g.refs, g.fin ? { hasta: c } : c);
}

function encSoltar() {
  if (!ENC.gesto) return;
  ENC.gesto = null;
  pintarInspector();
}

function encRueda(ev) {
  const x = COR.visto && COR.visto.x, a = encColocado(x);
  if (!a) return;
  ev.preventDefault();
  const e = insDe(x).encuadre || {}, [min, max] = ENC.RANGOS.escala;
  const v = Math.round(limitar(encDe(a.fin ? e.hasta : e, "escala") * (ev.deltaY < 0 ? 1.04 : 1 / 1.04), min, max));
  corCambiar("encuadre", a.xs, a.refs, a.fin ? { hasta: { escala: v } } : { escala: v === 100 ? null : v });
  clearTimeout(ENC.repinta);
  ENC.repinta = setTimeout(pintarInspector, 300);
}

{ const c = $("#lin-encuadre");
  if (c) {
    c.addEventListener("pointerdown", encPulsar);
    c.addEventListener("pointermove", encMover);
    for (const ev of ["pointerup", "pointercancel"]) c.addEventListener(ev, encSoltar);
    c.addEventListener("wheel", encRueda, { passive: false });
  }
}
