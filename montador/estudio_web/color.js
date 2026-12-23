// La corrección de color en la página: la misma fórmula que montador/color.py (tests/test_color.py las compara), para
// enseñar el ajuste al momento sobre el fotograma parado, y los scopes. Funciones puras: no toca el DOM.
"use strict";

const COLOR = {
  RANGOS: { exposicion: [-2, 2], contraste: [-100, 100], luces: [-100, 100], sombras: [-100, 100], temperatura: [-100, 100],
    tinte: [-100, 100], saturacion: [-100, 100], intensidad: [-100, 100], nitidez: [0, 100], ruido: [0, 100] },
  RUEDAS: ["sombras", "medios", "luces"],
  MAX_PUNTOS: 8,
  LOOK_PCT_DEFECTO: 100,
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

/** La función [r, g, b] -> [r, g, b], de 0 a 1, de la corrección `c` (sin nitidez ni ruido). Como color.funcion. */
function funcionColor(c) {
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
  const look = c.look && COLOR.LOOKS[c.look] ? funcionColor(COLOR.LOOKS[c.look].color) : null;
  const mezcla = (c.look_pct == null ? COLOR.LOOK_PCT_DEFECTO : c.look_pct) / 100;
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
    const y = LR * r + LG * g + LB * b;
    const s = viva ? sat * (1 + viva * (1 - tope(Math.max(r, g, b) - Math.min(r, g, b)))) : sat;
    r = tope(y + (r - y) * s); g = tope(y + (g - y) * s); b = tope(y + (b - y) * s);
    if (look) { const l = look(r, g, b); r += (l[0] - r) * mezcla; g += (l[1] - g) * mezcla; b += (l[2] - b) * mezcla; }
    return [r, g, b];
  };
}

/** Si la corrección cambia el color (la nitidez y el ruido no van en la tabla). */
function tieneColor(c) { return !!c && Object.keys(c).some(k => k !== "nitidez" && k !== "ruido"); }

/** La tabla 3D de la corrección (33³ × rgb, de 0 a 255): corregir un fotograma entero cuesta unos milisegundos. */
function tablaColor(c) {
  const N = COLOR.TAMANO_LUT, f = funcionColor(c), t = new Float32Array(N * N * N * 3);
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

/** La corrección sin lo neutro (como color.limpio), para saber si queda algo. */
function limpiarColor(c) {
  const res = {};
  for (const k of Object.keys(COLOR.RANGOS)) if (c[k]) res[k] = c[k];
  const ruedas = {};
  for (const k of COLOR.RUEDAS) if (c.ruedas && c.ruedas[k] && c.ruedas[k].some(x => x)) ruedas[k] = c.ruedas[k];
  if (Object.keys(ruedas).length) res.ruedas = ruedas;
  if (c.curva && !(c.curva.every(p => Math.abs(p[0] - p[1]) < 1e-9) && c.curva[0][0] === 0 && c.curva[c.curva.length - 1][0] === 1)) res.curva = c.curva;
  if (c.look && c.look_pct !== 0) { res.look = c.look; if (c.look_pct != null && c.look_pct !== COLOR.LOOK_PCT_DEFECTO) res.look_pct = c.look_pct; }
  return res;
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
