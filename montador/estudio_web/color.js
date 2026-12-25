// La corrección de color en la página: la misma fórmula que montador/color.py (tests/test_color.py las compara), para
// enseñar el ajuste al momento sobre el fotograma parado, y los scopes. Funciones puras: no toca el DOM.
"use strict";

const COLOR = {
  RANGOS: { exposicion: [-2, 2], contraste: [-100, 100], luces: [-100, 100], sombras: [-100, 100], temperatura: [-100, 100],
    tinte: [-100, 100], saturacion: [-100, 100], intensidad: [-100, 100], nitidez: [0, 100], ruido: [0, 100],
    vineta: [0, 100], grano: [0, 100], parpadeo: [0, 100], neblina: [0, 100], claridad: [-100, 100], resplandor: [0, 100] },
  RUEDAS: ["sombras", "medios", "luces"],
  CANALES: ["rojo", "verde", "azul"],
  FUERA_DE_LUT: ["nitidez", "ruido", "vineta", "grano", "parpadeo", "zonas", "neblina", "claridad", "resplandor", "montaje"],
  ALREDEDOR: ["neblina", "claridad", "resplandor"],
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
  ZONA_TAPAR: { desenfoque: [0, 100], pixelar: [0, 100] },
  DESENFOQUE: 0.045, PIXEL: [0.01, 0.07],                     // como en color.py, igual que todo lo de aquí abajo
  LINEAS_NEBLINA: 54, LINEAS_LUZ: 136, NEBLINA: [0.8, 0.7, 0.25], CLARIDAD_SUAVE: 0.156, RESPLANDOR: [0.55, 1.5],
  RADIOS: { neblina: 2.5, claridad: 5, resplandor: 6 },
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
function zonaHace(z) { return COLOR.ZONA_AJUSTES.some(k => z[k]) || zonaTapa(z); }
function zonaTapa(z) { return Object.keys(COLOR.ZONA_TAPAR).some(k => z[k]); }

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

/** Tapa lo de dentro de la zona `z` (desenfocado o a cuadros), después de sus ajustes de color (`t`, su tabla, o null), como color._zona. */
function taparZona(t, px, ancho, m, pesos, z) {
  const n = m.w * m.h, alto = Math.round(m.h * vistoDe(m)[1]), sal = [0, 1, 2].map(() => new Float32Array(n)), fila = new Uint8ClampedArray(m.w * 4);
  for (let y = 0, p = 0; y < m.h; y++) {
    const o = ((y + m.y) * ancho + m.x) * 4, de = px.subarray(o, o + m.w * 4), f = t ? aplicarTabla(t, de, fila) : de;
    for (let x = 0; x < m.w; x++, p++) for (let q = 0; q < 3; q++) sal[q][p] = f[x * 4 + q];
  }
  if (z.desenfoque) for (const q of sal) difuminar(q, m.w, m.h, Math.max(COLOR.DESENFOQUE * z.desenfoque / 100 * alto, 0.3));
  if (z.pixelar) {
    const L = Math.max(Math.floor((COLOR.PIXEL[0] + COLOR.PIXEL[1] * z.pixelar / 100) * alto + 0.5), 2);
    for (const q of sal) for (let y0 = 0; y0 < m.h; y0 += L) for (let x0 = 0; x0 < m.w; x0 += L) {
      const y1 = Math.min(y0 + L, m.h), x1 = Math.min(x0 + L, m.w);
      let s = 0;
      for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) s += q[y * m.w + x];
      s /= (y1 - y0) * (x1 - x0);
      for (let y = y0; y < y1; y++) q.fill(s, y * m.w + x0, y * m.w + x1);
    }
  }
  for (let y = 0, p = 0; y < m.h; y++) for (let x = 0, i = ((y + m.y) * ancho + m.x) * 4; x < m.w; x++, p++, i += 4) {
    const w = pesos[p];
    if (w) for (let q = 0; q < 3; q++) px[i + q] += (sal[q][p] - px[i + q]) * w;
  }
}

/** Desenfoca el plano `v` de w×h en el sitio: tres medias seguidas, que dan casi una campana de `sigma`. Los bordes se repiten. */
function difuminar(v, w, h, sigma) {
  const ideal = Math.sqrt(4 * sigma * sigma + 1), a = Math.floor(ideal) - (Math.floor(ideal) % 2 ? 0 : 1);
  const n = Math.round((12 * sigma * sigma - 3 * a * a - 12 * a - 9) / (-4 * a - 4)), linea = new Float32Array(Math.max(w, h));
  const pasar = (o, paso, largo, r) => {
    for (let i = 0; i < largo; i++) linea[i] = v[o + i * paso];
    let s = 0;
    for (let i = -r; i <= r; i++) s += linea[Math.min(Math.max(i, 0), largo - 1)];
    for (let i = 0; i < largo; i++) {
      v[o + i * paso] = s / (2 * r + 1);
      s += linea[Math.min(i + r + 1, largo - 1)] - linea[Math.max(i - r, 0)];
    }
  };
  for (let k = 0; k < 3; k++) {
    const r = ((k < n ? a : a + 2) - 1) / 2;
    if (r < 1) continue;
    for (let y = 0; y < h; y++) pasar(y * w, 1, w, r);
    for (let x = 0; x < w; x++) pasar(x, w, h, r);
  }
}

// --- lo que mira alrededor de cada punto: neblina, claridad y resplandor ------------------------------------------------------

/** La imagen `m` en pequeño, con `lineas` líneas en lo que se ve: {w, h, v: un plano por cada función de `que`(r, g, b)}, de 0 a 1. */
function enPequeno(px, ancho, m, lineas, que) {
  const h = Math.round(lineas / vistoDe(m)[1] / 2) * 2, w = Math.max(Math.round(m.w * h / m.h / 2) * 2, 2), v = que.map(() => new Float32Array(w * h));
  // cada punto es la media de los que tapa, contando los del borde por la parte que entra: primero a lo ancho y luego a lo alto
  const xs = tramosDe(w, m.w), ys = tramosDe(h, m.h), fila = new Float64Array(w * 3), suma = new Float64Array(w * 3);
  let hecha = -1;
  for (let y = 0; y < h; y++) {
    suma.fill(0);
    for (let n = ys.desde[y]; n < ys.desde[y + 1]; n++) {
      const j = ys.sitio[n], pj = ys.peso[n];
      if (j !== hecha) {                                     // la de la frontera vale para las dos
        const o = ((j + m.y) * ancho + m.x) * 4;
        for (let x = 0, f = 0; x < w; x++, f += 3) {
          let r = 0, g = 0, b = 0;
          for (let q = xs.desde[x]; q < xs.desde[x + 1]; q++) { const i = o + xs.sitio[q] * 4, k = xs.peso[q]; r += px[i] * k; g += px[i + 1] * k; b += px[i + 2] * k; }
          fila[f] = r; fila[f + 1] = g; fila[f + 2] = b;
        }
        hecha = j;
      }
      for (let f = 0; f < suma.length; f++) suma[f] += fila[f] * pj;
    }
    for (let x = 0, p = y * w, f = 0; x < w; x++, p++, f += 3) for (let q = 0; q < v.length; q++) v[q][p] = que[q](suma[f] / 255, suma[f + 1] / 255, suma[f + 2] / 255);
  }
  return { w, h, v };
}

/** Los puntos de una fila de `de` que tapa cada uno de los `n` en que se reduce, y cuánto pesa cada uno: los del i-ésimo van de `desde[i]` a `desde[i + 1]`. */
function tramosDe(n, de) {
  const desde = new Int32Array(n + 1), sitio = [], peso = [];
  for (let i = 0; i < n; i++) {
    const a = i * de / n, b = (i + 1) * de / n;
    for (let k = Math.floor(a); k < Math.min(Math.ceil(b - 1e-9), de); k++) { sitio.push(k); peso.push((Math.min(b, k + 1) - Math.max(a, k)) / (b - a)); }
    desde[i + 1] = sitio.length;
  }
  return { desde, sitio: Int32Array.from(sitio), peso: Float64Array.from(peso) };
}

/** Recorre la imagen `m` dando a `hacer(i, vs)` el sitio de cada punto en `px` y lo que vale ahí cada plano de `c` (ver enPequeno), sin escalones. */
function conAmpliada(c, ancho, m, hacer) {
  const n = c.v.length, vs = new Float32Array(n), X = new Int32Array(m.w), S = new Float64Array(m.w), filas = c.v.map(() => new Float64Array(c.w));
  for (let x = 0; x < m.w; x++) {
    const u = Math.min(Math.max((x + 0.5) * c.w / m.w - 0.5, 0), c.w - 1);
    X[x] = Math.min(Math.floor(u), c.w - 2); S[x] = u - X[x];
  }
  for (let y = 0; y < m.h; y++) {
    const u = Math.min(Math.max((y + 0.5) * c.h / m.h - 0.5, 0), c.h - 1), b = Math.min(Math.floor(u), c.h - 2), t = u - b, o = b * c.w;
    for (let q = 0; q < n; q++) { const v = c.v[q], f = filas[q]; for (let k = 0; k < c.w; k++) f[k] = v[o + k] + (v[o + c.w + k] - v[o + k]) * t; }
    for (let x = 0, i = ((y + m.y) * ancho + m.x) * 4; x < m.w; x++, i += 4) {
      const a = X[x], s = S[x];
      for (let q = 0; q < n; q++) { const f = filas[q]; vs[q] = f[a] + (f[a + 1] - f[a]) * s; }
      hacer(i, vs);
    }
  }
}

/** Aplica «neblina», «claridad» o «resplandor» con su valor a los píxeles `px` de la imagen `m`. Como color._alrededor. */
function aplicarAlrededor(clave, valor, px, ancho, m) {
  const k = valor / 100, [LR, LG, LB] = COLOR.LUMA;
  if (clave === "neblina") {
    const [quita, techo, luz] = COLOR.NEBLINA, c = enPequeno(px, ancho, m, COLOR.LINEAS_NEBLINA, [(r, g, b) => Math.min(r, g, b)]), v = c.v[0], e = new Float32Array(v.length);
    for (let y = 0, p = 0; y < c.h; y++) for (let x = 0; x < c.w; x++, p++) {           // lo más oscuro de los de al lado
      let n = 1;
      for (let j = Math.max(y - 1, 0); j <= Math.min(y + 1, c.h - 1); j++) for (let i = Math.max(x - 1, 0); i <= Math.min(x + 1, c.w - 1); i++) n = Math.min(n, v[j * c.w + i]);
      e[p] = n;
    }
    difuminar(e, c.w, c.h, COLOR.RADIOS.neblina);
    c.v[0] = e.map(x => 1 - quita * k * Math.min(x, techo));
    const sube = new Uint8ClampedArray(1024);
    for (let i = 0; i < 1024; i++) sube[i] = 255 * Math.pow(i / 1023, 1 - luz * k);
    conAmpliada(c, ancho, m, (i, vs) => { const e = 1023 / 255 / vs[0]; for (let q = 0; q < 3; q++) px[i + q] = sube[Math.max(1023 - (255 - px[i + q]) * e, 0) | 0]; });
    return;
  }
  if (clave === "claridad") {
    const luma = (r, g, b) => LR * r + LG * g + LB * b, c = enPequeno(px, ancho, m, COLOR.LINEAS_LUZ, [luma]);
    difuminar(c.v[0], c.w, c.h, COLOR.RADIOS.claridad);
    conAmpliada(c, ancho, m, (i, vs) => {
      const d = luma(px[i], px[i + 1], px[i + 2]) / 255 - vs[0], s = d / (1 + Math.abs(d) / COLOR.CLARIDAD_SUAVE) * k * 255;
      px[i] += s; px[i + 1] += s; px[i + 2] += s;
    });
    return;
  }
  const [desde, curva] = COLOR.RESPLANDOR, f = v => Math.pow(Math.min(Math.max((v - desde) / (1 - desde), 0), 1), curva);
  const c = enPequeno(px, ancho, m, COLOR.LINEAS_LUZ, [r => f(r), (r, g) => f(g), (r, g, b) => f(b)]);
  for (const v of c.v) difuminar(v, c.w, c.h, COLOR.RADIOS.resplandor);
  conAmpliada(c, ancho, m, (i, vs) => { for (let q = 0; q < 3; q++) px[i + q] += (255 - px[i + q]) * vs[q] * k; });
}

/** La corrección `c` en los píxeles `px` (de `ancho` por fila) de la imagen `m`, en el orden de color.filtros y sin la viñeta. `tabla`: la de su
 *  color, o null; `zonas`: quien las pone (con lo que ya tenga calculado). */
function corregirImagen(px, ancho, m, c, tabla = tieneColor(c) ? tablaColor(c) : null, zonas = () => ponerZonas(px, ancho, m, c.zonas || [])) {
  if (c.neblina) aplicarAlrededor("neblina", c.neblina, px, ancho, m);
  // por filas de la imagen: las bandas negras se quedan negras
  if (tabla) for (let y = m.y; y < m.y + m.h; y++) { const f = px.subarray((y * ancho + m.x) * 4, (y * ancho + m.x + m.w) * 4); aplicarTabla(tabla, f, f); }
  if (c.claridad) aplicarAlrededor("claridad", c.claridad, px, ancho, m);
  zonas();
  if (c.resplandor) aplicarAlrededor("resplandor", c.resplandor, px, ancho, m);
  return px;
}

/** Pone una zona detrás de otra. `peso` y `tabla` dan los pesos de una zona y la tabla de sus ajustes: por defecto, calculándolos. */
function ponerZonas(px, ancho, m, zonas, peso = z => pesosZona(z, m), tabla = tablaColor) {
  for (const z of zonas) {
    const ajustes = {};
    for (const k of COLOR.ZONA_AJUSTES) if (z[k]) ajustes[k] = z[k];
    const t = Object.keys(ajustes).length ? tabla(ajustes) : null;
    if (zonaTapa(z)) taparZona(t, px, ancho, m, peso(z), z);
    else if (t) aplicarZona(t, px, ancho, m, peso(z));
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
