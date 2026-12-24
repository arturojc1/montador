// La corrección de color en la página: la misma fórmula que montador/color.py (tests/test_color.py las compara), para
// enseñar el ajuste al momento sobre el fotograma parado, y los scopes. Funciones puras: no toca el DOM.
"use strict";

const COLOR = {
  RANGOS: { exposicion: [-2, 2], contraste: [-100, 100], luces: [-100, 100], sombras: [-100, 100], temperatura: [-100, 100],
    tinte: [-100, 100], saturacion: [-100, 100], intensidad: [-100, 100], nitidez: [0, 100], ruido: [0, 100],
    vineta: [0, 100], grano: [0, 100], parpadeo: [0, 100] },
  RUEDAS: ["sombras", "medios", "luces"],
  CANALES: ["rojo", "verde", "azul"],
  FUERA_DE_LUT: ["nitidez", "ruido", "vineta", "grano", "parpadeo", "zonas"],
  MAX_PUNTOS: 8,
  CURVAS_TONO: ["tono", "saturacion", "luz"],
  GIRO_CURVA: 60,
  MAX_COLORES: 3,
  COLOR_CAMPOS: { tono: [0, 360, null], ancho: [5, 90, 25], sat_min: [0, 100, 5], luz_min: [0, 100, 0], luz_max: [0, 100, 100],
    giro: [-180, 180, 0], saturacion: [-100, 100, 0], luz: [-100, 100, 0], resto: [0, 100, 0] },
  COLOR_EFECTOS: ["giro", "saturacion", "luz", "resto"],
  LOOK_PCT_DEFECTO: 100,
  MAX_ZONAS: 3,
  ZONA_CAMPOS: { x: [-20, 120, 50], y: [-20, 120, 50], ancho: [2, 200, 40], alto: [2, 200, 60], giro: [-180, 180, 0], borde: [0, 100, 50] },
  ZONA_AJUSTES: ["exposicion", "contraste", "luces", "sombras", "temperatura", "tinte", "saturacion", "intensidad"],
  LOOKS: {
    cine: { nombre: "Cine", color: { contraste: 14, saturacion: -8, luces: -12, ruedas: { sombras: [0.18, -0.16, 0], luces: [-0.14, 0.12, 0] } } },
    calido: { nombre: "Cálido", color: { temperatura: 28, contraste: 6, intensidad: 15 } },
    frio: { nombre: "Frío", color: { temperatura: -28, contraste: 8, saturacion: -6 } },
    vivo: { nombre: "Vivo", color: { contraste: 16, saturacion: 14, intensidad: 30 } },
    pelicula: { nombre: "Película", color: { saturacion: -18, temperatura: 8, curva: [[0, 0.07], [0.25, 0.25], [0.75, 0.79], [1, 0.95]] } },
    atardecer: { nombre: "Atardecer", color: { temperatura: 38, tinte: 12, intensidad: 20, luces: -15 } },
    noche: { nombre: "Noche", color: { exposicion: -0.35, temperatura: -40, saturacion: -20, contraste: 12 } },
    bn: { nombre: "Blanco y negro", color: { saturacion: -100, contraste: 18 } },
  },
  TAMANO_LUT: 33,
  PIVOTE: 0.435,
  LUMA: [0.2126, 0.7152, 0.0722],
  LUTS: {},                       // nombre -> Float32Array (33³ × rgb, de 0 a 1): las del proyecto que ya se han leído
  LENTE: [-0.30, -0.03],          // como optica.K1 y K2
};

/** Pendientes de Fritsch-Carlson: la curva pasa por los puntos sin ondular entre ellos. */
function pendientesCurva(p) {
  const n = p.length, d = [], m = [];
  for (let i = 0; i < n - 1; i++) d.push((p[i + 1][1] - p[i][1]) / (p[i + 1][0] - p[i][0]));
  for (let i = 0; i < n; i++) m.push(i === 0 ? d[0] : i === n - 1 ? d[n - 2] : d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2);
  for (let i = 0; i < n - 1; i++) {
    if (d[i] === 0) { m[i] = m[i + 1] = 0; continue; }
    const a = m[i] / d[i], b = m[i + 1] / d[i], s = a * a + b * b;
    if (s > 9) { const t = 3 / Math.sqrt(s); m[i] = t * a * d[i]; m[i + 1] = t * b * d[i]; }
  }
  return m;
}

function valorCurva(p, m, x) {
  const n = p.length;
  if (x <= p[0][0]) return p[0][1];
  if (x >= p[n - 1][0]) return p[n - 1][1];
  let i = 0;
  while (x > p[i + 1][0]) i++;
  const h = p[i + 1][0] - p[i][0], t = (x - p[i][0]) / h, t2 = t * t, t3 = t2 * t;
  return (2 * t3 - 3 * t2 + 1) * p[i][1] + (t3 - 2 * t2 + t) * h * m[i] + (-2 * t3 + 3 * t2) * p[i + 1][1] + (t3 - t2) * h * m[i + 1];
}

/** El desplazamiento de cada canal del punto de una rueda: rojo arriba, verde abajo a la izquierda, azul abajo a la derecha. */
function rgbRueda(v) { return [v[1], -0.8660254 * v[0] - 0.5 * v[1], 0.8660254 * v[0] - 0.5 * v[1]]; }

/** Los puntos de una curva por tonos repetidos a los dos lados, para que dé la vuelta sin escalón, y sus pendientes. */
function curvaCiclica(p) {
  const q = [...p.map(([x, y]) => [x - 1, y]), ...p, ...p.map(([x, y]) => [x + 1, y])];
  return [q, pendientesCurva(q)];
}

function suaveColor(a, b, x) { const t = Math.min(Math.max((x - a) / (b - a), 0), 1); return t * t * (3 - 2 * t); }

/** [tono de 0 a 1, croma] de un color. */
function tonoDe(r, g, b) {
  const mx = Math.max(r, g, b), c = mx - Math.min(r, g, b);
  if (c <= 0) return [0, 0];
  const h = mx === r ? (g - b) / c : mx === g ? (b - r) / c + 2 : (r - g) / c + 4;
  return [(h < 0 ? h + 6 : h) / 6, c];
}

/** El color puro (máximo 1, mínimo 0) del tono `h`. */
function delTono(h) {
  const x = ((h * 6) % 6 + 6) % 6, tope = v => v < 0 ? 0 : v > 1 ? 1 : v;
  return [tope(Math.abs(x - 3) - 1), tope(2 - Math.abs(x - 2)), tope(2 - Math.abs(x - 4))];
}

/** Cuánto entra (0 a 1) en la selección `q` un color de tono `h`, croma `c` y luma `y`. Como color._peso_color. */
function pesoColor(q, h, c, y) {
  const v = k => q[k] == null ? COLOR.COLOR_CAMPOS[k][2] : q[k];
  const d = Math.abs((((h * 360 - q.tono + 180) % 360) + 360) % 360 - 180);
  const ancho = v("ancho"), s0 = v("sat_min") / 100, a = v("luz_min") / 100, b = v("luz_max") / 100;
  let w = (1 - suaveColor(ancho, 1.5 * ancho + 10, d)) * suaveColor(s0, s0 + 0.12, c);
  if (a > 0) w *= suaveColor(a - 0.1, a + 0.05, y);
  if (b < 1) w *= 1 - suaveColor(b - 0.05, b + 0.1, y);
  return w;
}

/** Las curvas por tonos y los colores elegidos, o null si no hay. Como color._por_tonos. Con `ver` (una selección), en vez de
 *  corregir enseña qué entra en ella: lo demás queda gris y oscuro. */
function porTonos(c, ver) {
  const [LR, LG, LB] = COLOR.LUMA, tope = x => x < 0 ? 0 : x > 1 ? 1 : x;
  if (ver) return (r, g, b) => {
    const [h, cr] = tonoDe(r, g, b), y = LR * r + LG * g + LB * b, w = pesoColor(ver, h, cr, y), o = 0.25 * y * (1 - w);
    return [r * w + o, g * w + o, b * w + o];
  };
  const curvas = COLOR.CURVAS_TONO.map(k => { const q = c.tonos && c.tonos[k]; return q ? curvaCiclica(q) : null; }), colores = c.colores || [];
  if (!curvas.some(Boolean) && !colores.length) return null;
  const resto = Math.max(0, ...colores.map(q => q.resto || 0)) / 100;
  return (r, g, b) => {
    const [h, cr] = tonoDe(r, g, b), y = LR * r + LG * g + LB * b, w = suaveColor(0, 0.12, cr);
    const de = q => q ? valorCurva(q[0], q[1], h) * w : 0;
    let giro = de(curvas[0]) * COLOR.GIRO_CURVA / 360, sat = 1 + de(curvas[1]), luz = de(curvas[2]), dentro = 0;
    for (const q of colores) {
      const p = pesoColor(q, h, cr, y);
      giro += p * (q.giro || 0) / 360;
      sat *= 1 + p * (q.saturacion || 0) / 100;
      luz += p * (q.luz || 0) / 100;
      if (q.resto) dentro = Math.max(dentro, p);
    }
    sat *= 1 - resto * (1 - dentro);
    if (giro) {
      const p = delTono(h + giro), y0 = LR * p[0] + LG * p[1] + LB * p[2];
      r = y + (p[0] - y0) * cr; g = y + (p[1] - y0) * cr; b = y + (p[2] - y0) * cr;
    }
    const k = 2 ** luz;
    return [tope((y + (r - y) * sat) * k), tope((y + (g - y) * sat) * k), tope((y + (b - y) * sat) * k)];
  };
}

/** La función [r, g, b] -> [r, g, b], de 0 a 1, de la corrección `c` (sin nitidez ni ruido). Como color.funcion.
 *  Con `ver` (una selección de `colores`), enseña lo que entra en ella en lugar de lo que va después. */
function funcionColor(c, ver) {
  const [LR, LG, LB] = COLOR.LUMA, P = COLOR.PIVOTE, de = k => c[k] || 0;
  const te = de("temperatura") / 100, ti = de("tinte") / 100;
  const g0 = [2 ** (0.35 * te), 2 ** (-0.25 * ti), 2 ** (-0.35 * te)];
  const k0 = 2 ** de("exposicion") / (LR * g0[0] + LG * g0[1] + LB * g0[2]);
  const mul = g0.map(g => (g * k0) ** (1 / 2.2));
  const ruedas = c.ruedas || {}, [so, me, lu] = COLOR.RUEDAS.map(n => ruedas[n] || [0, 0, 0]);
  const lift = rgbRueda(so).map(o => 0.25 * o + 0.25 * so[2]);
  const gama = rgbRueda(me).map(o => 2 ** -(0.5 * o + me[2]));
  const gain = rgbRueda(lu).map(o => 1 + 0.5 * o + 0.5 * lu[2]);
  const con = 2 ** (de("contraste") / 100), hl = 0.9 * de("luces") / 100, sh = 0.9 * de("sombras") / 100;
  const puntos = c.curva || null, pend = puntos ? pendientesCurva(puntos) : null;
  const sat = 1 + de("saturacion") / 100, viva = de("intensidad") / 100;
  const tonos = porTonos(c, ver);
  const look = !ver && c.look && COLOR.LOOKS[c.look] ? funcionColor(COLOR.LOOKS[c.look].color) : null;
  const mezcla = (c.look_pct == null ? COLOR.LOOK_PCT_DEFECTO : c.look_pct) / 100;
  const canales = COLOR.CANALES.map(n => { const q = c.curvas && c.curvas[n]; return q ? [q, pendientesCurva(q)] : null; }), [qr, qg, qb] = canales;
  const lut = (!ver && c.lut && COLOR.LUTS[c.lut]) || null, mezclaLut = (c.lut_pct == null ? COLOR.LOOK_PCT_DEFECTO : c.lut_pct) / 100;
  const canal = (v, i) => {
    let x = v * mul[i];
    x = x * gain[i] + lift[i] * (1 - x);
    x = x > 0 ? x ** gama[i] : 0;
    return P + (x - P) * con;
  };
  const tope = x => x < 0 ? 0 : x > 1 ? 1 : x;
  return (r, g, b) => {
    r = canal(r, 0); g = canal(g, 1); b = canal(b, 2);
    if (hl || sh) {
      const y = tope(LR * r + LG * g + LB * b), q = 1 + sh * (1 - y) ** 3 + hl * (1 - y) * y * y;
      r *= q; g *= q; b *= q;
    }
    if (puntos) { r = valorCurva(puntos, pend, r); g = valorCurva(puntos, pend, g); b = valorCurva(puntos, pend, b); }
    if (qr) r = valorCurva(qr[0], qr[1], r);
    if (qg) g = valorCurva(qg[0], qg[1], g);
    if (qb) b = valorCurva(qb[0], qb[1], b);
    const y = LR * r + LG * g + LB * b;
    const s = viva ? sat * (1 + viva * (1 - tope(Math.max(r, g, b) - Math.min(r, g, b)))) : sat;
    r = tope(y + (r - y) * s); g = tope(y + (g - y) * s); b = tope(y + (b - y) * s);
    if (tonos) [r, g, b] = tonos(r, g, b);
    if (look) { const l = look(r, g, b); r += (l[0] - r) * mezcla; g += (l[1] - g) * mezcla; b += (l[2] - b) * mezcla; }
    if (lut) { const l = enTabla(COLOR.TAMANO_LUT, lut, r, g, b); r += (l[0] - r) * mezclaLut; g += (l[1] - g) * mezclaLut; b += (l[2] - b) * mezclaLut; }
    return [r, g, b];
  };
}

/** El valor de la tabla `t` (n³ × rgb) en (r, g, b), con interpolación tetraédrica. Como color._en_tabla. */
function enTabla(n, t, r, g, b) {
  r *= n - 1; g *= n - 1; b *= n - 1;
  const i = Math.min(r | 0, n - 2), j = Math.min(g | 0, n - 2), k = Math.min(b | 0, n - 2);
  const pasos = [[r - i, 3], [g - j, 3 * n], [b - k, 3 * n * n]].sort((x, y) => y[0] - x[0]);
  const res = [0, 0, 0];
  let p = 3 * (i + n * (j + n * k)), antes = 1;
  for (const [f, paso] of [...pasos, [0, 0]]) {
    const w = antes - f;
    for (let q = 0; q < 3; q++) res[q] += w * t[p + q];
    antes = f; p += paso;
  }
  return res;
}

/** Si la corrección cambia el color (lo de FUERA_DE_LUT no va en la tabla). */
function tieneColor(c) { return !!c && Object.keys(c).some(k => !COLOR.FUERA_DE_LUT.includes(k)); }

/** La tabla 3D de la corrección (33³ × rgb, de 0 a 255): corregir un fotograma entero cuesta unos milisegundos. */
function tablaColor(c, ver) {
  const N = COLOR.TAMANO_LUT, f = funcionColor(c, ver), t = new Float32Array(N * N * N * 3);
  let i = 0;
  for (let b = 0; b < N; b++) for (let g = 0; g < N; g++) for (let r = 0; r < N; r++) {
    const v = f(r / (N - 1), g / (N - 1), b / (N - 1));
    t[i++] = v[0] * 255; t[i++] = v[1] * 255; t[i++] = v[2] * 255;
  }
  return t;
}

/** Aplica la tabla a los píxeles RGBA `ent` y los deja en `sal`, con interpolación tetraédrica (como lut3d de ffmpeg). */
function aplicarTabla(t, ent, sal) {
  const N = COLOR.TAMANO_LUT, e = (N - 1) / 255, dr = 3, dg = 3 * N, db = 3 * N * N;
  for (let i = 0; i < ent.length; i += 4) {
    const r = ent[i] * e, g = ent[i + 1] * e, b = ent[i + 2] * e;
    const r0 = r >= N - 1 ? N - 2 : r | 0, g0 = g >= N - 1 ? N - 2 : g | 0, b0 = b >= N - 1 ? N - 2 : b | 0;
    const fr = r - r0, fg = g - g0, fb = b - b0, o = r0 * dr + g0 * dg + b0 * db, z = o + dr + dg + db;
    let p, q, x, y, w;                       // los dos vértices intermedios y las fracciones, de mayor a menor
    if (fr >= fg) {
      if (fg >= fb) { p = o + dr; q = p + dg; x = fr; y = fg; w = fb; }
      else if (fr >= fb) { p = o + dr; q = p + db; x = fr; y = fb; w = fg; }
      else { p = o + db; q = p + dr; x = fb; y = fr; w = fg; }
    } else if (fb > fg) { p = o + db; q = p + dg; x = fb; y = fg; w = fr; }
    else if (fb > fr) { p = o + dg; q = p + db; x = fg; y = fb; w = fr; }
    else { p = o + dg; q = p + dr; x = fg; y = fr; w = fb; }
    const a0 = 1 - x, a1 = x - y, a2 = y - w;
    sal[i] = a0 * t[o] + a1 * t[p] + a2 * t[q] + w * t[z];
    sal[i + 1] = a0 * t[o + 1] + a1 * t[p + 1] + a2 * t[q + 1] + w * t[z + 1];
    sal[i + 2] = a0 * t[o + 2] + a1 * t[p + 2] + a2 * t[q + 2] + w * t[z + 2];
    sal[i + 3] = ent[i + 3];
  }
  return sal;
}

/** Si una selección de `colores` cambia algo. */
function colorHace(q) { return COLOR.COLOR_EFECTOS.some(k => q[k]); }

/** Si una zona cambia algo. */
function zonaHace(z) { return COLOR.ZONA_AJUSTES.some(k => z[k]); }

/** La corrección sin lo neutro (como color.limpio), para saber si queda algo. */
function limpiarColor(c) {
  const res = {};
  for (const k of Object.keys(COLOR.RANGOS)) if (c[k]) res[k] = c[k];
  const ruedas = {};
  for (const k of COLOR.RUEDAS) if (c.ruedas && c.ruedas[k] && c.ruedas[k].some(x => x)) ruedas[k] = c.ruedas[k];
  if (Object.keys(ruedas).length) res.ruedas = ruedas;
  const recta = p => p.every(q => Math.abs(q[0] - q[1]) < 1e-9) && p[0][0] === 0 && p[p.length - 1][0] === 1;
  if (c.curva && !recta(c.curva)) res.curva = c.curva;
  const curvas = {};
  for (const k of COLOR.CANALES) if (c.curvas && c.curvas[k] && !recta(c.curvas[k])) curvas[k] = c.curvas[k];
  if (Object.keys(curvas).length) res.curvas = curvas;
  const tonos = {};
  for (const k of COLOR.CURVAS_TONO) if (c.tonos && c.tonos[k] && c.tonos[k].some(q => q[1])) tonos[k] = c.tonos[k];
  if (Object.keys(tonos).length) res.tonos = tonos;
  const colores = (c.colores || []).filter(colorHace);
  if (colores.length) res.colores = colores;
  const zonas = (c.zonas || []).filter(zonaHace);
  if (zonas.length) res.zonas = zonas;
  for (const k of ["look", "lut"]) {
    const pct = c[k + "_pct"];
    if (c[k] && pct !== 0) { res[k] = c[k]; if (pct != null && pct !== COLOR.LOOK_PCT_DEFECTO) res[k + "_pct"] = pct; }
  }
  return res;
}

// --- la imagen: gran angular y viñeta ----------------------------------------------------------------------------------

/** Dónde está la imagen de proporción `a` en un fotograma de w×h que la lleva entera con bandas negras: {x, y, w, h, esquina}.
 *  `esquina`: su diagonal partida por la de lo que se ve de ella (un 4:3 se ve recortado a 16:9). Como corregidos._marco. */
function marcoImagen(w, h, a) {
  const todo = { x: 0, y: 0, w, h, esquina: 1 };
  if (!a || Math.abs(a - 16 / 9) < 0.02) return todo;
  const par = x => Math.floor(x / 2 + 0.01) * 2;          // hacia dentro: que no entre una columna de la banda
  const r = a < w / h ? { w: par(h * a), h } : { w, h: par(w / a) };
  r.x = Math.round((w - r.w) / 2); r.y = Math.round((h - r.h) / 2);
  r.esquina = a < 1.2 ? 1 : Math.hypot(r.w, r.h) / Math.hypot(Math.min(r.w, r.h * 16 / 9), Math.min(r.h, r.w * 9 / 16));
  return r;
}

/** Endereza el gran angular (`lente`, de 0 a 100) de la imagen `m` (ver marcoImagen) de los píxeles RGBA `ent`, de `ancho` por fila,
 *  como el lenscorrection de ffmpeg. Devuelve píxeles nuevos. */
function enderezar(ent, ancho, m, lente) {
  const sal = new Uint8ClampedArray(ent), k1 = COLOR.LENTE[0] * lente / 100, k2 = COLOR.LENTE[1] * lente / 100;
  const cx = m.w >> 1, cy = m.h >> 1, inv = 4 / (m.w * m.w + m.h * m.h);
  for (let y = 0; y < m.h; y++) for (let x = 0; x < m.w; x++) {
    const dx = x - cx, dy = y - cy, r2 = (dx * dx + dy * dy) * inv, q = 1 + k1 * r2 + k2 * r2 * r2;
    const sx = Math.min(cx + dx * q + 0.5, m.w - 1), sy = Math.min(cy + dy * q + 0.5, m.h - 1);      // el medio píxel lo pone ffmpeg
    const x0 = Math.min(sx | 0, m.w - 2), y0 = Math.min(sy | 0, m.h - 2), fx = sx - x0, fy = sy - y0;
    const o = ((y0 + m.y) * ancho + x0 + m.x) * 4, i = ((y + m.y) * ancho + x + m.x) * 4, d = ancho * 4;
    const a = (1 - fx) * (1 - fy), b = fx * (1 - fy), c = (1 - fx) * fy, e = fx * fy;
    for (let p = 0; p < 3; p++) sal[i + p] = a * ent[o + p] + b * ent[o + 4 + p] + c * ent[o + d + p] + e * ent[o + d + 4 + p];
  }
  return sal;
}

/** Oscurece los bordes de la imagen `m` en los propios píxeles `px`: la luz cae con cos⁴. Como el filtro de color.py. */
function oscurecerBordes(px, ancho, m, pct) {
  const ang = Math.min(0.9 * Math.sqrt(pct / 100) * m.esquina, Math.PI / 2), dmax = Math.hypot(m.w / 2, m.h / 2);
  for (let y = 0; y < m.h; y++) for (let x = 0; x < m.w; x++) {
    const c = Math.cos(ang * Math.min(1, Math.hypot(x - m.w / 2, y - m.h / 2) / dmax)), f = c * c * c * c, i = ((y + m.y) * ancho + x + m.x) * 4;
    px[i] *= f; px[i + 1] *= f; px[i + 2] *= f;
  }
}

// --- las zonas (máscaras) ------------------------------------------------------------------------------------------------

/** El valor de un campo de la zona, o el de partida. */
function zonaDe(z, k) { return z[k] == null ? COLOR.ZONA_CAMPOS[k][2] : z[k]; }

/** La parte del ancho y del alto de la imagen `m` (ver marcoImagen) que se ve, centrada: un 4:3 se ve recortado a 16:9. */
function vistoDe(m) { return m.esquina !== 1 ? [Math.min(1, m.h * 16 / 9 / m.w), Math.min(1, m.w * 9 / 16 / m.h)] : [1, 1]; }

/** Cuánto entra (0 a 1) en la zona `z` cada punto de la imagen `m`. Como color.peso_zona. */
function pesosZona(z, m) {
  const [fx, fy] = vistoDe(m), A = m.w * fx / (m.h * fy), res = new Float32Array(m.w * m.h), rad = zonaDe(z, "giro") * Math.PI / 180;
  const cos = Math.cos(rad), sen = Math.sin(rad), x0 = zonaDe(z, "x") / 100, y0 = zonaDe(z, "y") / 100;
  const a = zonaDe(z, "ancho") / 200 * A, b = zonaDe(z, "alto") / 200, s = Math.max(zonaDe(z, "borde"), 1) / 100;
  for (let j = 0, i = 0; j < m.h; j++) {
    const dy = ((j + 0.5) / m.h - 0.5) / fy + 0.5 - y0;
    for (let k = 0; k < m.w; k++, i++) {
      const dx = (((k + 0.5) / m.w - 0.5) / fx + 0.5 - x0) * A, u = dx * cos + dy * sen, v = dy * cos - dx * sen;
      let t = z.forma === "degradado" ? 0.5 - v / (2 * b) : (1 - (z.forma === "circulo" ? Math.sqrt(u * u / (a * a) + v * v / (b * b)) : Math.max(Math.abs(u) / a, Math.abs(v) / b))) / s;
      t = t < 0 ? 0 : t > 1 ? 1 : t;
      const w = t * t * (3 - 2 * t);
      res[i] = z.invertir ? 1 - w : w;
    }
  }
  return res;
}

/** Aplica la tabla `t` (ver tablaColor) a los píxeles `px` de la imagen `m`, cada uno según su peso. */
function aplicarZona(t, px, ancho, m, pesos) {
  const fila = new Uint8ClampedArray(m.w * 4);
  for (let y = 0; y < m.h; y++) {
    const o = ((y + m.y) * ancho + m.x) * 4;
    aplicarTabla(t, px.subarray(o, o + m.w * 4), fila);
    for (let x = 0, i = 0, p = y * m.w; x < m.w; x++, i += 4, p++) {
      const w = pesos[p];
      if (w) for (let q = 0; q < 3; q++) px[o + i + q] += (fila[i + q] - px[o + i + q]) * w;
    }
  }
}

/** Para ver qué entra en una zona: lo de fuera, en gris oscuro. */
function apagarFuera(px, ancho, m, pesos) {
  for (let y = 0, p = 0; y < m.h; y++) for (let x = 0; x < m.w; x++, p++) {
    const i = ((y + m.y) * ancho + x + m.x) * 4, w = pesos[p], g = (px[i] * 0.2126 + px[i + 1] * 0.7152 + px[i + 2] * 0.0722) * 0.35;
    for (let q = 0; q < 3; q++) px[i + q] = g + (px[i + q] - g) * w;
  }
}

// --- scopes ---------------------------------------------------------------------------------------------------------

/** Cuenta lo que dibuja cada scope en una rejilla `w`×`h` por canal (Uint32Array): `px` son los píxeles RGBA (`ancho` por fila).
 *  histograma: columnas = nivel, solo la primera fila; onda: x = columna de la imagen, y = luma; parade: lo mismo con r, g y b
 *  en tres tercios; vector: x = Cb, y = Cr. */
function contarScope(tipo, px, ancho, w, h) {
  const n = px.length / 4, r = new Uint32Array(w * h), g = new Uint32Array(w * h), b = new Uint32Array(w * h);
  const [LR, LG, LB] = COLOR.LUMA, tercio = Math.floor(w / 3), col = v => Math.min(w - 1, (v * w) >> 8), fila = v => h - 1 - Math.min(h - 1, (v * h) >> 8);
  for (let i = 0; i < n; i++) {
    const R = px[i * 4], G = px[i * 4 + 1], B = px[i * 4 + 2];
    if (tipo === "histograma") { r[col(R)]++; g[col(G)]++; b[col(B)]++; continue; }
    if (tipo === "vector") {
      const y = LR * R + LG * G + LB * B, cb = (B - y) / 1.8556, cr = (R - y) / 1.5748;
      const x = Math.min(w - 1, Math.max(0, Math.floor(w / 2 + cb / 255 * w))), z = Math.min(h - 1, Math.max(0, Math.floor(h / 2 - cr / 255 * h)));
      const k = z * w + x;
      r[k] += R; g[k] += G; b[k] += B;
      continue;
    }
    const x = (i % ancho) / ancho;
    if (tipo === "onda") { const k = fila(LR * R + LG * G + LB * B) * w + Math.floor(x * w); r[k]++; g[k]++; b[k]++; }
    else { const c = Math.floor(x * tercio); r[fila(R) * w + c]++; g[fila(G) * w + tercio + c]++; b[fila(B) * w + 2 * tercio + c]++; }
  }
  return { r, g, b };
}
