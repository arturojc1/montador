// Las zonas del color (máscaras): una forma sobre la imagen y unos ajustes que solo se aplican dentro. Aquí están su panel, en el
// inspector, y su dibujo en el visor, que se arrastra. La fórmula está en color.js. Va después de correccion.js y usa sus globales.
//
// Fluidez: como todo el color, se ve en pausa sobre el fotograma y, al reproducir, ya va puesta en la copia corregida.
"use strict";

const ZON = {
  borrador: null,                 // {refs, lista}: las zonas del elemento, también las que aún no cambian nada
  activa: null,                   // {refs, i}: la que se está colocando en el visor
  viendo: false,                  // lo de fuera de la activa, apagado
  gesto: null,
  pesos: new Map(), tablas: new Map(),        // lo ya calculado, para no repetirlo al mover otra cosa
  MAX_CACHE: 6, PX_ASA: 11,
};
const ZON_FORMAS = { circulo: "Círculo", rectangulo: "Rectángulo", degradado: "Degradado" };
/** Las que se añaden de un clic: cada forma y, para tapar una cara o una matrícula, una ya a cuadros. */
const ZON_ANADIR = [["circulo", "Círculo", "Una elipse: para una cara o un objeto"], ["rectangulo", "Rectángulo", "Un rectángulo, que se puede girar"],
  ["degradado", "Degradado", "De un lado al otro: para el cielo o el suelo"], ["tapar", "Tapar", "Una elipse que tapa a cuadros lo que tenga dentro: una cara, una matrícula. Después puedes hacer que lo siga"]];
const ZON_TAPAR = [["desenfoque", "Desenfocar", "Deja borroso lo de dentro. Con «Al revés», lo de fuera"], ["pixelar", "Pixelar", "Tapa lo de dentro con cuadros"]];
const ZON_NUEVA = { tapar: { forma: "circulo", ancho: 14, alto: 32, borde: 15, pixelar: 50 }, circulo: { forma: "circulo" }, rectangulo: { forma: "rectangulo", ancho: 50, borde: 30 }, degradado: { forma: "degradado", y: 35, alto: 40 } };

function zonIguales(a, b) { return JSON.stringify(a.map(zonNormal)) === JSON.stringify(b.map(zonNormal)); }
function zonNormal(z) {
  const r = { forma: z.forma, invertir: !!z.invertir };
  for (const k of Object.keys(COLOR.ZONA_CAMPOS)) r[k] = zonaDe(z, k);
  for (const k of [...COLOR.ZONA_AJUSTES, ...Object.keys(COLOR.ZONA_TAPAR)]) r[k] = z[k] || 0;
  r.sigue = z.sigue || null;
  return r;
}

/** Cuánto se ha movido la zona `z`, en %, en el segundo `s` del original. Como color.movida. */
function zonMovida(z, s) {
  const q = z.sigue;
  if (!q || !q.length || s == null) return [0, 0];
  if (s <= q[0][0]) return [q[0][1], q[0][2]];
  for (let i = 1; i < q.length; i++) if (s <= q[i][0]) {
    const [a, xa, ya] = q[i - 1], [b, xb, yb] = q[i], u = (s - a) / (b - a);
    return [xa + (xb - xa) * u, ya + (yb - ya) * u];
  }
  return [q[q.length - 1][1], q[q.length - 1][2]];
}

/** La zona donde está en el segundo que se ve de `x`. */
function zonAhora(z, x) {
  if (!z.sigue || x.tipo === "foto") return z;
  const [dx, dy] = zonMovida(z, COR.visto && COR.visto.x === x ? COR.visto.t : segundoVisto(x, tiempoLinea()));
  return { ...z, x: zonaDe(z, "x") + dx, y: zonaDe(z, "y") + dy };
}

/** Las zonas de lo elegido, con las que aún no cambian nada (como `corColoresDe`). */
function zonDe(refs, color) {
  const c = (color || {}).zonas || [], b = ZON.borrador;
  return (b && b.refs.join("|") === refs.join("|") && zonIguales(b.lista.filter(zonaHace), c) ? b.lista : c).map(z => ({ ...z }));
}

/** La zona que se está colocando en el elemento `x`, o null: {z (donde está ahora), i, refs, lista}. */
function zonActivaDe(x) {
  const a = ZON.activa;
  if (!a || !x || !a.refs.includes(refDe(x))) return null;
  const lista = zonDe(a.refs, insDe(x).color);
  return lista[a.i] ? { z: zonAhora(lista[a.i], x), i: a.i, refs: a.refs, lista } : null;
}

// --- sobre el fotograma ------------------------------------------------------------------------------------------------

function zonGuardado(mapa, clave, hacer) {
  let v = mapa.get(clave);
  if (!v) { v = hacer(); if (mapa.size >= ZON.MAX_CACHE) mapa.delete(mapa.keys().next().value); mapa.set(clave, v); }
  return v;
}

/** Pone las zonas del elemento `x` en los píxeles `px` (de `ancho` por fila), solo en su imagen `m`. */
function zonAplicar(px, ancho, m, x) {
  const pesos = z => zonGuardado(ZON.pesos, JSON.stringify([z.forma, !!z.invertir, Object.keys(COLOR.ZONA_CAMPOS).map(k => zonaDe(z, k)), m]), () => pesosZona(z, m));
  ponerZonas(px, ancho, m, (insDe(x).color || {}).zonas || [], z => pesos(zonAhora(z, x)), a => zonGuardado(ZON.tablas, JSON.stringify(a), () => tablaColor(a)));
  const a = ZON.viendo && zonActivaDe(x);
  if (a) apagarFuera(px, ancho, m, pesos(a.z));
}

/** Si hay que tapar lo que se ve con el fotograma hecho aquí, aunque la copia esté al día: se está mirando qué entra. */
function zonViendo(x) { return ZON.viendo && !!zonActivaDe(x); }

// --- el dibujo en el visor -------------------------------------------------------------------------------------------------

/** La matriz de una imagen encuadrada, con su zoom, en un visor como `caja`. */
function zonEncuadre(x, caja) {
  const t = COR.visto ? COR.visto.linea : x.ini, ef = efectoImagen(x, t), foto = x.tipo === "foto", o = insDe(x);
  const lento = foto && !o.zoom && !(o.encuadre && o.encuadre.hasta) ? 1 + EFECTOS_CONST.ZOOM_POR_S * limitar(t - x.ini, 0, x.fin - x.ini) : 1;
  return encMatriz(x, (ef && ef.u) || 0, ef && ef.z != null ? ef.z : lento, caja.width, caja.height);
}

/** Cómo pasar de la imagen que se ve (de 0 a 1) al visor, en px, con el zoom o el giro que tenga: {a, de, alto}. */
function zonMarco(x) {
  const e = corDelante(x), caja = $(".lin-pantalla").getBoundingClientRect(), foto = x.tipo === "foto";
  const enc = typeof encMatriz === "function" && (!!insDe(x).encuadre || yaEncuadrado(e)), af = foto && yaEncuadrado(e) ? encAspectoFoto(x.foto) || 4 / 3 : 0;
  const w = af ? af * 1000 : (e && (e.videoWidth || e.naturalWidth)) || 768, h = af ? 1000 : (e && (e.videoHeight || e.naturalHeight)) || 432;
  const m = marcoImagen(w, h, foto ? null : insDe(x).aspecto);
  if (foto) m.esquina = 1;
  const [fx, fy] = vistoDe(m), k = Math.min(caja.width / w, caja.height / h), tr = e && !enc ? getComputedStyle(e).transform : "";
  const M = enc ? zonEncuadre(x, caja) : tr && tr !== "none" ? new DOMMatrix(tr) : new DOMMatrix(), inv = M.inverse();
  return {
    a: (u, v) => { const p = M.transformPoint({ x: (m.x + m.w * (0.5 + (u - 0.5) * fx) - w / 2) * k, y: (m.y + m.h * (0.5 + (v - 0.5) * fy) - h / 2) * k }); return [p.x + caja.width / 2, p.y + caja.height / 2]; },
    de: (cx, cy) => {
      const p = inv.transformPoint({ x: cx - caja.left - caja.width / 2, y: cy - caja.top - caja.height / 2 });
      return [((p.x / k + w / 2 - m.x) / m.w - 0.5) / fx + 0.5, ((p.y / k + h / 2 - m.y) / m.h - 0.5) / fy + 0.5];
    },
    aspecto: m.w * fx / (m.h * fy),
  };
}

/** El punto (p, q) de la zona, medido en sus propios ejes (±1 es su borde), en partes de la imagen. */
function zonPunto(z, asp, p, q) {
  const r = zonaDe(z, "giro") * Math.PI / 180, u = p * zonaDe(z, "ancho") / 200 * asp, v = q * zonaDe(z, "alto") / 200;
  return [zonaDe(z, "x") / 100 + (u * Math.cos(r) - v * Math.sin(r)) / asp, zonaDe(z, "y") / 100 + u * Math.sin(r) + v * Math.cos(r)];
}

/** Las líneas de la zona en el visor: el borde y, a rayas, hasta dónde llega entera. */
function zonTrazos(z, M) {
  const pt = (p, q) => M.a(...zonPunto(z, M.aspecto, p, q)).map(n => n.toFixed(1)).join(" ");
  if (z.forma === "degradado") return [`M${pt(-9, 1)}L${pt(9, 1)}`, `M${pt(-9, -1)}L${pt(9, -1)}`];
  const vuelta = s => z.forma === "circulo" ? "M" + Array.from({ length: 48 }, (_, i) => pt(s * Math.cos(i * Math.PI / 24), s * Math.sin(i * Math.PI / 24))).join("L") + "Z"
    : `M${pt(-s, -s)}L${pt(s, -s)}L${pt(s, s)}L${pt(-s, s)}Z`;
  const dentro = 1 - Math.max(zonaDe(z, "borde"), 1) / 100;
  return [vuelta(1), dentro > 0.02 && dentro < 0.97 ? vuelta(dentro) : ""];
}

/** Las asas: [qué mueve, en qué punto de la zona]. */
function zonAsas(z) {
  return z.forma === "degradado" ? [["mover", 0, 0], ["alto", 0, 1], ["giro", 0, -1]] : [["mover", 0, 0], ["ancho", 1, 0], ["alto", 0, 1], ["giro", 0, -1]];
}

/** Lo llama `corAlPintar`: el dibujo solo está en pausa, con el cabezal en el clip y con su zona elegida. */
function zonPintar(x) {
  const svg = $("#lin-zona"), a = !L.jugando && typeof DOMMatrix !== "undefined" ? zonActivaDe(x) : null;
  if (!svg) return;
  if (!a) { if (!svg.hidden) { svg.hidden = true; svg.style.display = "none"; } return; }
  const M = zonMarco(x), [fuera, dentro] = zonTrazos(a.z, M);
  svg.hidden = false; svg.style.display = "";
  for (const [clase, d] of [["sombra", fuera], ["borde", fuera], ["sombra2", dentro], ["dentro", dentro]]) svg.querySelector(`.${clase}`).setAttribute("d", d);
  const hay = new Map(zonAsas(a.z).map(([k, p, q]) => [k, M.a(...zonPunto(a.z, M.aspecto, p, q))]));
  for (const c of svg.querySelectorAll("circle")) {
    const p = hay.get(c.dataset.asa);
    c.style.display = p ? "" : "none";
    if (p) { c.setAttribute("cx", p[0].toFixed(1)); c.setAttribute("cy", p[1].toFixed(1)); }
  }
}

/** La zona `z` después de llevar el asa `que` al punto (u, v) de la imagen. */
function zonMover(z, que, u, v, asp) {
  const [a, b] = que === "mover" ? [-20, 120] : [2, 200], tope = (n, x, y) => Math.round(limitar(n, x, y) * 10) / 10;
  if (que === "mover") return { ...z, x: tope(u * 100, a, b), y: tope(v * 100, a, b) };
  const dx = (u - zonaDe(z, "x") / 100) * asp, dy = v - zonaDe(z, "y") / 100, r = zonaDe(z, "giro") * Math.PI / 180;
  if (que === "ancho") return { ...z, ancho: tope(Math.abs(dx * Math.cos(r) + dy * Math.sin(r)) * 200 / asp, a, b) };
  if (que === "alto") return { ...z, alto: tope(Math.abs(dy * Math.cos(r) - dx * Math.sin(r)) * 200, a, b) };
  let g = Math.atan2(dx, -dy) * 180 / Math.PI;                    // el asa de giro está arriba
  for (const recto of [-180, -90, 0, 90, 180]) if (Math.abs(g - recto) < 3) g = recto;
  return { ...z, giro: tope(g, -180, 180) };
}

function zonPulsar(ev) {
  const que = ev.target && ev.target.dataset && ev.target.dataset.asa, v = COR.visto, a = v && zonActivaDe(v.x);
  if (!que || !a || ev.button) return;
  ev.preventDefault(); ev.stopPropagation();
  const M = zonMarco(v.x), [u, w] = M.de(ev.clientX, ev.clientY);
  // al mover se conserva la distancia al centro: que la zona no salte al pulsarla
  ZON.gesto = { x: v.x, que, M, dx: que === "mover" ? u - zonaDe(a.z, "x") / 100 : 0, dy: que === "mover" ? w - zonaDe(a.z, "y") / 100 : 0 };
  ev.target.setPointerCapture(ev.pointerId);
}

function zonArrastrar(ev) {
  const g = ZON.gesto, a = g && zonActivaDe(g.x);
  if (!a) return;
  const [u, v] = g.M.de(ev.clientX, ev.clientY);
  // la que sigue a algo se dibuja donde está ahora: lo que se guarda es su sitio de partida
  const z = a.lista[a.i], ax = zonaDe(a.z, "x") - zonaDe(z, "x"), ay = zonaDe(a.z, "y") - zonaDe(z, "y"), r1 = n => Math.round(limitar(n, -20, 120) * 10) / 10;
  const q = zonMover(a.z, g.que, u - g.dx, v - g.dy, g.M.aspecto);
  a.lista[a.i] = g.que === "mover" ? { ...q, x: r1(q.x - ax), y: r1(q.y - ay) } : { ...q, x: z.x, y: z.y };
  zonGuardar(itemsSeleccionados(), a.refs, a.lista);
  zonPintar(g.x);
}

function zonSoltar() {
  if (!ZON.gesto) return;
  ZON.gesto = null;
  pintarInspector();             // los deslizadores de la posición, donde ha quedado
}

/** Busca por dónde va lo que hay dentro de la zona `i` en todo el clip, desde lo que se ve ahora, y la hace ir detrás. */
async function zonSeguir(xs, refs, i) {
  const x = xs[0], t = x.toma, ids = refs.join("|"), z = { ...zonAhora(zonDe(refs, insDe(x).color)[i], x) };
  delete z.sigue;
  ZON.siguiendo = `${ids}#${i}`; pintarInspector();
  try {
    const { status, d: r } = await pedirSeguro("POST", "/api/seguir", { archivo: t.archivo, entrada_s: t.entrada_s, salida_s: t.salida_s, optica: t.optica, velocidad: t.velocidad, zona: z,
      t_s: COR.visto && COR.visto.x === x ? COR.visto.t : segundoVisto(x, tiempoLinea()) });
    if (status !== 200) { estadoLinea(errores(r, status).join(" · "), true); return; }
    const xs2 = itemsSeleccionados();
    if (xs2.map(refDe).join("|") !== ids) return;                       // se ha elegido otra cosa mientras tanto
    const lista = zonDe(refs, insDe(xs2[0]).color);
    if (!lista[i]) return;
    lista[i] = { ...lista[i], x: Math.round(zonaDe(z, "x") * 10) / 10, y: Math.round(zonaDe(z, "y") * 10) / 10, sigue: r.sigue };
    ZON.activa = { refs: [...refs], i };
    zonGuardar(xs2, refs, lista); insVolcar();
    const [a, b] = r.perdido;
    if (a != null || b != null) estadoLinea("Se ha perdido de vista en parte del clip: ahí la zona se queda quieta. Prueba a colocarla en otro momento o sobre algo con más detalle", true);
  } finally {
    ZON.siguiendo = null; pintarInspector();
  }
}

// --- el panel --------------------------------------------------------------------------------------------------------------

/** Deja `lista` como las zonas de los elegidos; solo se guarda si cambia algo de lo que se ve. */
function zonGuardar(xs, refs, lista) {
  ZON.borrador = { refs: [...refs], lista: lista.map(z => ({ ...z })) };
  const hacen = lista.filter(zonaHace);
  if (!zonIguales(hacen, (insDe(xs[0]).color || {}).zonas || [])) corCambiar("color", xs, refs, { zonas: hacen.length ? hacen.map(z => ({ ...z })) : null });
  else { corPedirPintado(); if (COR.visto) zonPintar(COR.visto.x); }
}

const ZON_AJUSTES = COR_BASICOS;
const ZON_SITIO = [["x", "Horizontal", 1], ["y", "Vertical", 1], ["ancho", "Ancho", 1], ["alto", "Alto", 1], ["giro", "Giro", 1]];

function zonPanel(xs, refs) {
  const caja = ins("div", "ins-grupo cor-uno"), lista = zonDe(refs, insDe(xs[0]).color), ids = refs.join("|");
  if (ZON.activa && (ZON.activa.refs.join("|") !== ids || !lista[ZON.activa.i])) { ZON.activa = null; ZON.viendo = false; }
  lista.forEach((z, i) => {
    const es = () => !!ZON.activa && ZON.activa.i === i, cab = ins("div", "ins-fila cor-uno-cab");
    const colocar = insBoton("Colocar", () => {
      ZON.viendo = false;
      ZON.activa = es() ? null : { refs: [...refs], i };
      corVer(xs); pintarInspector(); pintarLinea();
    }, { titulo: "Enseña la zona en el visor para moverla, cambiar su tamaño y girarla, y aquí sus ajustes. Otro clic la esconde", activo: es() });
    const ver = insBoton("Ver qué entra", () => {
      const quitar = es() && ZON.viendo;
      ZON.activa = { refs: [...refs], i }; ZON.viendo = !quitar;
      corVer(xs); pintarInspector(); pintarLinea();
    }, { titulo: "Apaga en el visor lo que queda fuera de la zona. Otro clic vuelve", activo: es() && ZON.viendo });
    colocar.setAttribute("aria-pressed", String(es())); ver.setAttribute("aria-pressed", String(es() && ZON.viendo));
    cab.append(ins("span", "ins-valor", ZON_FORMAS[z.forma]), colocar, ver, insBoton("Quitar", () => {
      lista.splice(i, 1); ZON.activa = null; ZON.viendo = false;
      zonGuardar(xs, refs, lista); insVolcar(); pintarInspector(); pintarLinea();
    }, { titulo: "Quita esta zona y lo que hacía" }));
    caja.append(cab);
    // con varias, los ajustes de la que se está tocando: 24 deslizadores seguidos no hay quien los siga
    if (lista.length > 1 && i !== (ZON.activa ? ZON.activa.i : lista.length - 1)) return;
    const fila = (k, etq, min, max, paso, neutro, texto, ayuda) => {
      const r = ins("input", "ins-rango"), t = ins("span", "ins-valor"), de = () => z[k] == null ? neutro : z[k];
      r.type = "range"; r.min = String(min); r.max = String(max); r.step = String(paso); r.value = String(de()); t.textContent = texto(de());
      r.setAttribute("aria-label", `${etq} de la zona ${i + 1}`);
      const poner = v => { z[k] = v; r.value = String(v); t.textContent = texto(v); zonGuardar(xs, refs, lista); };
      r.addEventListener("input", () => poner(Number(r.value)));
      const f = insFila(etq, r, t);
      f.title = (ayuda ? `${ayuda}. ` : "") + "Doble clic: valor de partida";
      f.addEventListener("dblclick", () => poner(neutro));
      return f;
    };
    const inv = ins("input"); inv.type = "checkbox"; inv.checked = !!z.invertir;
    inv.addEventListener("change", () => { z.invertir = inv.checked; zonGuardar(xs, refs, lista); });
    const li = ins("label", "casilla"); li.append(inv);
    const alReves = insFila("Al revés", li); alReves.title = "Ajusta lo que queda fuera de la zona en lugar de lo de dentro";
    const campo = k => COLOR.ZONA_CAMPOS[k];
    if (xs.length === 1 && xs[0].tipo !== "foto" && z.forma !== "degradado") {
      const va = ZON.siguiendo === `${ids}#${i}`, b = ins("div", "ins-botones");
      b.append(insBoton(va ? "Buscando…" : z.sigue ? "Volver a seguir" : "Seguir lo de dentro", () => zonSeguir(xs, refs, i),
        { titulo: "Busca en todo el clip lo que ahora hay dentro de la zona, y la mueve con ello. Colócala antes sobre lo que quieras seguir", desactivado: !!ZON.siguiendo }));
      if (z.sigue) b.append(insBoton("Dejar quieta", () => {
        lista[i] = { ...zonAhora(z, xs[0]) }; delete lista[i].sigue;
        for (const k of ["x", "y"]) lista[i][k] = Math.round(limitar(lista[i][k], -20, 120) * 10) / 10;
        zonGuardar(xs, refs, lista); insVolcar(); pintarInspector();
      }, { titulo: "Deja la zona donde está ahora, sin moverse" }));
      caja.append(insFila("Movimiento", b));
    }
    caja.append(...ZON_AJUSTES.map(([k, etq, paso]) => fila(k, etq, ...COLOR.RANGOS[k], paso, 0, textoSigno, COR_AYUDAS[k])),
      ...ZON_TAPAR.map(([k, etq, ayuda]) => fila(k, etq, ...COLOR.ZONA_TAPAR[k], 1, 0, String, ayuda)),
      ...(z.forma === "degradado" ? [] : [fila("borde", "Borde suave", ...campo("borde").slice(0, 2), 1, campo("borde")[2], textoPorcentaje, "Lo que tarda en desaparecer el ajuste hacia el borde")]), alReves,
      insSubseccion("color_zona_sitio", "Posición exacta", ...ZON_SITIO.filter(([k]) => z.forma !== "degradado" || k !== "ancho").map(([k, etq, paso]) =>
        fila(k, etq, ...campo(k).slice(0, 2), paso, campo(k)[2], k === "giro" ? v => `${String(v).replace("-", "−").replace(".", ",")}°` : textoPorcentaje))));
  });
  if (lista.length < COLOR.MAX_ZONAS) {
    const b = ins("div", "ins-botones");
    for (const [cual, nombre, titulo] of ZON_ANADIR) b.append(insBoton(nombre, () => {
      lista.push({ ...ZON_NUEVA[cual] });
      ZON.activa = { refs: [...refs], i: lista.length - 1 }; ZON.viendo = false;
      zonGuardar(xs, refs, lista);                  // «Tapar» ya cambia algo; las demás, cuando se ajusten
      corVer(xs); pintarInspector(); pintarLinea();
    }, { titulo }));
    caja.append(insFila(lista.length ? "Añadir otra" : "Añadir", b));
  }
  return caja;
}

{ const svg = $("#lin-zona");
  if (svg) {
    svg.addEventListener("pointerdown", zonPulsar);
    svg.addEventListener("pointermove", zonArrastrar);
    for (const ev of ["pointerup", "pointercancel"]) svg.addEventListener(ev, zonSoltar);
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => { if (ZON.activa && COR.visto) zonPintar(COR.visto.x); }).observe($(".lin-pantalla"));
  }
}
