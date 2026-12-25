// La línea de volumen de la música y del sonido de los clips en la Línea de tiempo, y el largo de la música. Como en Resolve: se arrastra la
// línea; donde se pulsa queda un punto. Un doble clic en un punto lo quita. La cuenta (volDb, volPunto) está en estudio.js; en el motor, volumen.py.
"use strict";

const VOL = { MIN: -30, MAX: 6, CERCA: 6, JUNTOS_S: 0.05, DOBLE_MS: 400, g: null, ultimo: null };
const volAlto = db => (VOL.MAX - db) / (VOL.MAX - VOL.MIN);                       // 0 arriba, 1 abajo
const volTexto = db => db <= VOL.MIN ? "Silencio" : `${db > 0 ? "+" : ""}${num(db, 1).replace("-", "−")} dB`;

/** Pone en `b` la línea de volumen. `v`: {puntos, a, z (los segundos que abarca el bloque), cambia(puntos), guardar(puntos)}. */
function volPoner(b, v) {
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), linea = document.createElementNS(NS, "polyline");
  svg.setAttribute("class", "tl-vol"); svg.setAttribute("viewBox", "0 0 1000 100"); svg.setAttribute("preserveAspectRatio", "none");
  linea.setAttribute("vector-effect", "non-scaling-stroke");
  svg.append(linea);
  const caja = document.createElement("div"); caja.className = "tl-vol-caja";
  caja.append(svg);
  b.append(caja);
  b._vol = { ...v, puntos: (v.puntos || []).map(p => [...p]), caja, svg, linea };
  volPintar(b._vol);
}

function volPintar(v) {
  const x = s => (s - v.a) / (v.z - v.a), dentro = v.puntos.filter(p => p[0] > v.a && p[0] < v.z);
  const pares = [[v.a, volDb(v.puntos, v.a)], ...dentro, [v.z, volDb(v.puntos, v.z)]];
  v.linea.setAttribute("points", pares.map(([s, db]) => `${(x(s) * 1000).toFixed(2)},${(volAlto(db) * 100).toFixed(2)}`).join(" "));
  v.caja.textContent = ""; v.caja.append(v.svg);
  v.puntos.forEach(([s, db], k) => {
    if (s < v.a - 1e-6 || s > v.z + 1e-6) return;
    const p = document.createElement("div");
    p.className = "tl-vol-p"; p.dataset.k = k; p.title = volTexto(db);
    p.style.left = `clamp(5px, ${x(s) * 100}%, 100% - 5px)`; p.style.top = `${volAlto(db) * 100}%`;
    v.caja.append(p);
  });
}

const volElegidos = () => L.items.filter(x => L.seleccion.has(x.clave)).map(refDe);

/** El volumen de la música del segmento `s`, y el borde con el que se alarga o se acorta. `cv`: su onda, que se repinta al cambiarlo. */
function volMusica(b, s, cv) {
  const m = s.musica;
  volPoner(b, { puntos: m.puntos, a: 0, z: m.duracion_s,
    cambia: p => { m.puntos = p; dibujarOndaLinea(cv, s); },
    guardar: p => aplicarEdicion({ accion: "musica", sid: s.id, cambios: { puntos: p } }, volElegidos()) });
  const asa = document.createElement("div"); asa.className = "tl-mus-asa"; asa.title = "Alargar o acortar la música";
  asa._largo = { b, s };
  b.append(asa);
}

/** El del sonido del clip `x`, en segundos de su original: el bloque va de `a` a `z`. */
function volClip(b, x, a, z) {
  volPoner(b, { puntos: x.toma.volumen_puntos, a, z, cambia: p => { x.toma.volumen_puntos = p; },
    guardar: p => aplicarEdicion({ accion: "volumen_puntos", refs: [refDe(x)], puntos: p }, volElegidos()) });
}

/** Dónde está el ratón en el bloque `b`: su punto (k) si lo pisa, y los segundos y dB del sitio. */
function volDonde(ev, b) {
  const v = b._vol, r = v.caja.getBoundingClientRect(), s = v.a + limitar((ev.clientX - r.left) / r.width, 0, 1) * (v.z - v.a);
  const p = ev.target.closest(".tl-vol-p"), y = ev.clientY - r.top;
  return { s, r, k: p ? Number(p.dataset.k) : -1, cerca: Math.abs(y - volAlto(volDb(v.puntos, s)) * r.height) <= VOL.CERCA };
}

function volPulsar(ev) {
  const asa = ev.target && ev.target.closest && ev.target.closest(".tl-mus-asa");
  if (asa) {
    if (EDL.ocupado) return true;
    const { b, s } = asa._largo;
    VOL.g = { largo: true, b, s, x: ev.clientX, dura: s.musica.duracion_s, quiere: s.musica.duracion_s };
    return true;
  }
  const b = ev.target && ev.target.closest && ev.target.closest(".tl-mus, .tl-voz");
  if (!b || !b._vol) return false;
  const v = b._vol, d = volDonde(ev, b);
  if (d.k < 0 && !d.cerca) return false;
  if (EDL.ocupado) return true;                                            // se está guardando el anterior
  const antes = v.puntos.map(p => [...p]);
  let k = d.k;
  // el doble clic se mira aquí: con el puntero capturado, `dblclick` no dice en qué punto fue. El que lo acaba de poner no lo quita
  if (k >= 0 && VOL.ultimo && VOL.ultimo.v === v && VOL.ultimo.k === k && ev.timeStamp - VOL.ultimo.cuando < VOL.DOBLE_MS) {
    VOL.ultimo = null;
    v.puntos.splice(k, 1);
    volPintar(v); v.cambia(v.puntos); volGuardar(v, antes);
    return true;
  }
  VOL.ultimo = { v, k, cuando: ev.timeStamp };
  if (k < 0) {
    k = v.puntos.filter(p => p[0] < d.s).length;
    v.puntos.splice(k, 0, [redondear(d.s), redondear(volDb(v.puntos, d.s))]);
    volPintar(v);
  }
  VOL.g = { v, k, antes, r: d.r, x: ev.clientX, y: ev.clientY, de: [...v.puntos[k]], movido: d.k < 0 };
  volNumero(ev, volTexto(v.puntos[k][1]));
  return true;
}

function volMover(ev) {
  const g = VOL.g;
  if (!g) { volCursor(ev); return false; }
  if (g.largo) {
    const compas = (g.s.musica.compases || []).length > 1 ? g.dura / (g.s.musica.compases.length - 1) : 1;
    g.quiere = Math.max(4 * compas, g.dura + Math.round((ev.clientX - g.x) / L.pps / compas) * compas);
    g.b.style.width = `${g.quiere * L.pps}px`;
    volNumero(ev, mmss(g.quiere));
    return true;
  }
  const { v, k, r } = g, ps = v.puntos;
  if (!g.movido && Math.hypot(ev.clientX - g.x, ev.clientY - g.y) < 3) return true;
  g.movido = true;
  const min = k ? ps[k - 1][0] + VOL.JUNTOS_S : 0, max = k + 1 < ps.length ? ps[k + 1][0] - VOL.JUNTOS_S : Infinity;
  let db = g.de[1] - (ev.clientY - g.y) / r.height * (VOL.MAX - VOL.MIN) * (ev.shiftKey ? 0.2 : 1);       // Mayús: más fino
  if (!ev.shiftKey && Math.abs(db) < 0.8) db = 0;
  const s = Math.abs(ev.clientX - g.x) < 3 ? g.de[0] : g.de[0] + (ev.clientX - g.x) / r.width * (v.z - v.a);
  ps[k] = [redondear(limitar(limitar(s, v.a, v.z), min, max)), Math.round(limitar(db, VOL.MIN, VOL.MAX) * 10) / 10];
  volPintar(v);
  v.cambia(ps);
  volNumero(ev, volTexto(ps[k][1]));
  return true;
}

function volSoltar(vale) {
  const g = VOL.g;
  VOL.g = null;
  volNumero(null);
  if (!g) return;
  if (g.largo) {
    if (vale && Math.abs(g.quiere - g.dura) > 0.1) {
      g.b.classList.add("ajustando");
      aplicarEdicion({ accion: "musica", sid: g.s.id, cambios: { duracion_s: g.quiere } }, volElegidos())
        .then(ok => { if (!ok) { g.b.classList.remove("ajustando"); g.b.style.width = `${g.dura * L.pps}px`; } });
    } else g.b.style.width = `${g.dura * L.pps}px`;
    return;
  }
  if (!g.movido) return;
  if (vale) volGuardar(g.v, g.antes);
  else { g.v.puntos = g.antes; volPintar(g.v); g.v.cambia(g.antes); }
}

/** Guarda los puntos de `v`; si no se puede, vuelven los de antes. */
function volGuardar(v, antes) {
  Promise.resolve(v.guardar(v.puntos)).then(ok => { if (!ok) { v.puntos = antes; volPintar(v); v.cambia(antes); } });
}

/** Cerca de la línea, el cursor dice que se puede arrastrar. */
function volCursor(ev) {
  const b = ev.target && ev.target.closest && ev.target.closest(".tl-mus, .tl-voz"), si = !!b && !!b._vol && !ev.buttons && volDonde(ev, b).cerca;
  if (VOL.sobre && (VOL.sobre !== b || !si)) { VOL.sobre.classList.remove("en-volumen"); VOL.sobre = null; }
  if (si && !VOL.sobre) { VOL.sobre = b; b.classList.add("en-volumen"); }
}

/** El valor, junto al ratón, mientras se arrastra. */
function volNumero(ev, texto) {
  let el = $("#tl-vol-num");
  if (!ev) { if (el) el.hidden = true; return; }
  if (!el) { el = document.createElement("div"); el.id = "tl-vol-num"; el.className = "tl-vol-num"; document.body.append(el); }
  el.hidden = false;
  el.textContent = texto;
  el.style.transform = `translate(${ev.clientX + 12}px, ${ev.clientY - 30}px)`;
}
