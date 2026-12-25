// Corrección de color, de sonido y óptica (estabilizar, gran angular) en la Línea: los paneles del inspector, el fotograma corregido al momento mientras se ajusta
// en pausa, los scopes y la cola que prepara las copias corregidas. Va después de inspector.js; la fórmula está en color.js.
//
// Fluidez: reproduciendo no se calcula nada; cada clip corregido suena y se ve desde una copia ya hecha de su proxy
// (corregidos.py), que cuesta lo mismo que cualquier otro. El lienzo solo existe en pausa y las copias se piden de una en una,
// también solo en pausa.
"use strict";

const COR = {
  volando: false, timer: 0, fallos: new Set(),       // la cola de copias; `fallos`: las que el motor no pudo hacer (no se repiten)
  foto: null,                                        // {id, px: ImageData} el fotograma sin corregir que se está ajustando
  pidiendo: null, espera: 0, visto: null,            // id en vuelo · temporizador · {x, t, id} lo último que se pintó en pausa
  tabla: { clave: null, t: null }, tablaMontaje: { clave: null, t: null },        // la del clip y la de todo el montaje
  hecho: { clave: null, px: null },                  // la última imagen corregida: elegir otro clip o recargar la Línea no la recalcula
  recta: { id: null, px: null },                     // el fotograma de `foto` con el gran angular ya enderezado
  luts: null, pidiendoLut: new Set(),                // los nombres de las LUT que se pueden usar (null: sin pedir) · las que están en camino
  aspectos: null, guardando: null,                   // {nombre: corrección} guardadas por el usuario (null: sin pedir) · {nombre, existe} mientras se pone nombre a una
  canal: "todos",                                    // la curva que se está tocando: todos, rojo, verde o azul
  porTono: "saturacion",                             // la curva por tonos que se está tocando
  gotas: null,                                       // {xs, refs, hacer} mientras se elige un color con el cuentagotas en el visor
  ver: null,                                         // {refs, q}: se está viendo qué entra en esa selección de color
  borrador: null,                                    // {refs, lista}: las selecciones de color, también las que aún no cambian nada
  raf: 0, sinCorregir: false, portapapeles: null,
  ESPERA_COPIA_MS: 300, ESPERA_FOTOGRAMA_MS: 120,
};

// --- la cola de copias corregidas --------------------------------------------------------------------------------------

/** El color de todo el montaje que le toca a un elemento, o null: a las fotos el grano no les llega (como color.con_montaje). */
function corMontaje(x) {
  const m = L.datos && L.datos.color;
  if (!m) return null;
  return x.tipo === "foto" && Object.keys(m).every(k => k === "grano") ? null : m;
}

/** La petición de la copia que le falta a un elemento, o null si no le falta ninguna. */
function corPeticion(x) {
  const d = insDe(x);
  if (x.tipo === "foto") {
    const fondo = d.encuadre && d.encuadre.fondo === "difuminado", m = corMontaje(x);
    return d.id && (d.color || m || fondo) && !d.corregida && !d.local ? { archivo: d.archivo, ...(m ? { montaje: m } : {}), ...(d.color ? { color: d.color } : {}), ...(fondo ? { encuadre: { fondo: "difuminado" }, giro: d.giro || 0 } : {}) } : null;
  }
  const c = d.corregido, ligero = CAL.actual === "ligera";
  if (!c || c.local || !d.proxy || c[ligero ? "ligera" : "normal"]) return null;
  const p = { archivo: d.archivo, entrada_s: d.entrada_s, salida_s: d.salida_s, ligero };
  if (corMontaje(x)) p.montaje = corMontaje(x);         // el motor pone el suyo; aquí distingue la copia de la de otro color
  if (d.color) p.color = d.color;
  if (d.audio) p.audio = d.audio;
  if (d.optica) p.optica = d.optica;
  if (d.velocidad) p.velocidad = d.velocidad;
  if (d.rampa) p.rampa = d.rampa;
  if (d.lenta) p.lenta = d.lenta;
  if (d.recuadro) p.recuadro = d.recuadro;
  if (d.encuadre) p.encuadre = d.encuadre;
  if (d.previo) Object.assign(p, { previo: d.previo, encadenado_s: d.encadenado_s, ...(d.transicion ? { transicion: d.transicion } : {}) });
  if (d.previo || d.recuadro) Object.assign(p, { zoom: d.zoom, zoom_pct: d.zoom_pct });
  return p;
}

/** Las que faltan, empezando por el cabezal: [{x, p, id}]. */
function corFaltan() {
  const t = tiempoLinea(), k = Math.max(0, L.items.findIndex(x => t < x.fin)), res = [], vistas = new Set();
  for (const x of [...L.items.slice(k), ...L.items.slice(0, k)]) {
    const p = corPeticion(x), id = p && JSON.stringify(p);
    if (p && !vistas.has(id) && !COR.fallos.has(id)) { vistas.add(id); res.push({ x, p, id }); }
  }
  return res;
}

function corLanzar() {
  clearTimeout(COR.timer);
  COR.timer = setTimeout(corSiguiente, COR.ESPERA_COPIA_MS);
}

/** Las copias sin sonido que aún no se han pedido, de los clips que van mudos. */
function corFaltanMudas() {
  return [...new Set(L.items.filter(x => x.tipo === "video" && x.toma.proxy && !suenaToma(x.toma)).map(x => medioDe(x.toma).base))].filter(r => !(r in MUDAS));
}

async function corPedirMudas(rutas) {
  COR.volando = true;
  let r;
  try { r = await pedirSeguro("POST", "/api/mudas", { rutas }); } finally { COR.volando = false; }
  const hechas = (r.status === 200 && r.d.mudas) || {};
  for (const x of rutas) MUDAS[x] = hechas[x] || null;           // sin ella se reproduce la de siempre, callada
}

async function corSiguiente() {
  if (COR.volando || L.jugando || APP.cerrada) return;
  const mudas = corFaltanMudas();
  if (mudas.length) { await corPedirMudas(mudas); if (!L.jugando) pintarLinea(); return corSiguiente(); }
  const faltan = corFaltan();
  if (!CAL.generando) textoCalidad(faltan.length ? `Preparando ${faltan.length}…` : "", false, "Correcciones que faltan por preparar para reproducirlas");
  if (!faltan.length) return;
  const { p, id } = faltan[0];
  COR.volando = true;
  let r;
  try { r = await pedirSeguro("POST", "/api/corregir", p); } finally { COR.volando = false; }
  if (r.status === 200) {
    delete MUDAS[r.d.ruta];               // recién hecha: la muda que tuviera ya no vale
    // la línea puede haberse recargado mientras tanto: se le pone a quien siga pidiendo exactamente esta copia
    for (const x of L.items) {
      const q = corPeticion(x);
      if (!q || JSON.stringify(q) !== id) continue;
      if (x.tipo === "foto") x.foto.corregida = r.d.ruta;
      else { x.toma.corregido[p.ligero ? "ligera" : "normal"] = r.d.ruta; x.toma.corregido.desde_s = r.d.desde_s; x.toma.corregido.velocidad = r.d.velocidad; }
    }
    if (!L.jugando) pintarLinea();
  } else {
    COR.fallos.add(id);
    estadoLinea(`La corrección de ${p.archivo} no se puede enseñar al reproducir: ${errores(r.d, r.status).join(" · ")}`, true);
  }
  corSiguiente();
}

// --- el fotograma que se ajusta ----------------------------------------------------------------------------------------

function corLienzo() { return $("#lin-color"); }

/** Lo llama `pintarLinea` al acabar: reproduciendo solo esconde el lienzo; en pausa decide si hace falta. */
function corAlPintar(x, t) {
  const c = corLienzo();
  if (!c) return;
  if (typeof encPintarCorte === "function") encPintarCorte(x, t);
  const dibujos = () => {           // al final: miran qué instante se está viendo
    if (typeof zonPintar === "function") zonPintar(L.jugando ? null : x);
    if (typeof encPintar === "function") encPintar(L.jugando ? null : x);
  };
  if (L.jugando) { if (!c.hidden) c.hidden = true; COR.visto = null; dibujos(); if (COR.gotas) corSoltarGotas(); return; }
  const d = x && insDe(x), hay = x && (x.tipo === "foto" ? d.id : d.proxy);
  const seg_ = hay && x.tipo !== "foto" ? Math.round(segundoVisto(x, t) * 1000) / 1000 : null;
  COR.visto = hay ? { x, t: seg_, linea: t, id: `${d.archivo}@${seg_}` } : null;
  dibujos();
  corPedirPintado();
}

/** El vídeo o la foto que está a la vista. */
function corDelante(x) { return x.tipo === "foto" ? $("#lin-foto") : L.delante; }

/** Si lo que se ve ya lleva puesta la corrección que tiene ahora el elemento. */
function corAlDia(x) {
  const e = corDelante(x), d = insDe(x);
  if (!e) return false;
  if (x.tipo === "foto") return !((d.color || corMontaje(x) || (d.encuadre && d.encuadre.fondo === "difuminado")) && !d.corregida) && e.complete !== false;
  const m = medioDe(d);
  return !m.falta && !L.cambio && !e.seeking && e.dataset.src === url(rutaMedio(m.ruta));
}

/** Si lo que se ve no vale y hay que taparlo con el fotograma corregido aquí. */
function corHaceFalta(x) {
  if (COR.sinCorregir || corVerDe(x) || (typeof zonViendo === "function" && zonViendo(x))) return true;
  if (corAlDia(x)) return false;
  const e = corDelante(x);
  const d = insDe(x);
  return !!d.recuadro || !!corMontaje(x) || tieneColor(d.color) || !!(d.color && (d.color.vineta || d.color.zonas || corMiraAlrededor(d.color))) || !!(d.optica && d.optica.lente) || !!(e && (e.dataset.src || "").includes("corregidos/"));
}

/** Si la corrección lleva algo que mira alrededor de cada punto (neblina, claridad, resplandor). */
function corMiraAlrededor(c) { return COLOR.ALREDEDOR.some(k => c[k]); }

function corScope() { return document.getElementById("cor-scope"); }
function corScopeVisible() { const s = corScope(); return !!s && !s.hidden && s.offsetParent !== null; }

function corPedirPintado() {
  if (COR.raf) return;
  COR.raf = requestAnimationFrame(() => { COR.raf = 0; corPintar(); });
}

function corPintar() {
  const c = corLienzo(), v = COR.visto;
  if (!c) return;
  if (!v || L.jugando) { c.hidden = true; return; }
  const tapar = corHaceFalta(v.x);
  if (!tapar) c.hidden = true;
  if (!tapar && !corScopeVisible() && !COR.gotas) return;
  if (!COR.foto || COR.foto.id !== v.id) { c.hidden = true; corPedirFotograma(v); return; }
  const ent = COR.foto.px, sal = COR.sinCorregir ? ent : corCorregido(ent, v);
  if (tapar) {
    if (c.width !== ent.width || c.height !== ent.height) { c.width = ent.width; c.height = ent.height; }
    c.getContext("2d").putImageData(sal, 0, 0);
    if (!COR.sinCorregir && !corVerDe(v.x) && typeof recDibujar === "function") recDibujar(c, v.x, v.linea);
    const e = corDelante(v.x);
    // el fotograma viene sin encuadrar, aunque lo de debajo ya lo esté
    c.style.transform = insDe(v.x).encuadre || yaEncuadrado(e) ? corTransforma(v.x, v.linea) : e ? e.style.transform : "";
    c.hidden = false;
  }
  if (corScopeVisible()) corPintarScope(corScope(), sal);
}

/** Cómo se coloca la imagen sin corregir de `x` en el segundo `t` de la Línea. */
function corTransforma(x, t) {
  const ef = efectoImagen(x, t);
  return x.tipo === "foto" ? transformFoto(x, t, ef, true) : transformVideo(x, ef);
}

/** El fotograma `ent` con la corrección del elemento a la vista; el mismo de antes si no ha cambiado nada de lo que decide cómo se ve. */
function corCorregido(ent, v) {
  const d = insDe(v.x), mont = corMontaje(v.x);
  if (corVerDe(v.x) || (typeof zonViendo === "function" && zonViendo(v.x))) return corCorregir(ent, v);
  const lut = c => !!(c && c.lut && COLOR.LUTS[c.lut]);
  const clave = JSON.stringify([v.id, v.x.tipo, d.aspecto, d.color, mont, d.optica && d.optica.lente, lut(d.color), lut(mont)]);
  if (COR.hecho.clave !== clave || COR.hecho.ent !== ent) COR.hecho = { clave, ent, px: corCorregir(ent, v) };
  return COR.hecho.px;
}

/** Calcula ese fotograma: gran angular, color y viñeta, solo donde hay imagen. */
function corCorregir(ent, v) {
  const d = insDe(v.x), col = d.color || {}, mont = corVerDe(v.x) ? {} : corMontaje(v.x) || {}, lente = (d.optica && d.optica.lente) || 0, ver = corVerDe(v.x);
  const zonas = typeof zonAplicar === "function" && !ver && (!!col.zonas || zonViendo(v.x));
  if (!tieneColor(col) && !tieneColor(mont) && !lente && !col.vineta && !mont.vineta && !ver && !zonas && !corMiraAlrededor(col)) return ent;
  const w = ent.width, m = marcoImagen(w, ent.height, v.x.tipo === "foto" ? null : d.aspecto);
  if (v.x.tipo === "foto") m.esquina = 1;
  let px = ent.data;
  if (lente) {
    const id = `${v.id}|${lente}`;
    if (COR.recta.id !== id) COR.recta = { id, px: enderezar(px, w, m, lente) };
    px = COR.recta.px;
  }
  const sal = new ImageData(new Uint8ClampedArray(px), w, ent.height);
  const tabla = tieneColor(col) || ver ? corTabla("tabla", col, ver) : null;
  corregirImagen(sal.data, w, m, col, tabla, () => { if (zonas) zonAplicar(sal.data, w, m, v.x); });
  if (tieneColor(mont)) corregirImagen(sal.data, w, m, {}, corTabla("tablaMontaje", mont, null), () => {});
  const vineta = Math.max(col.vineta || 0, mont.vineta || 0);
  if (vineta) oscurecerBordes(sal.data, w, m, vineta);
  return sal;
}

/** La tabla de la corrección `col`, guardada en COR[donde] mientras no cambie. */
function corTabla(donde, col, ver) {
  if (col.lut && !COLOR.LUTS[col.lut]) corLeerLut(col.lut);
  // sin lo que va aparte: arrastrar una zona no rehace la tabla
  const clave = JSON.stringify([Object.entries(col).filter(([k]) => !COLOR.FUERA_DE_LUT.includes(k)), ver]) + !!(col.lut && COLOR.LUTS[col.lut]);
  if (COR[donde].clave !== clave) COR[donde] = { clave, t: tablaColor(col, ver) };
  return COR[donde].t;
}

/** Trae la tabla de una LUT del proyecto (una vez) y repinta. */
async function corLeerLut(nombre) {
  if (COR.pidiendoLut.has(nombre)) return;
  COR.pidiendoLut.add(nombre);
  const { status, d } = await pedirSeguro("POST", "/api/lut", { nombre });
  if (status !== 200) { estadoLinea(errores(d, status).join(" · "), true); return; }     // sigue en `pidiendoLut`: no se repite
  COLOR.LUTS[nombre] = Float32Array.from(d.tabla);
  corPedirPintado();
}

/** Pide el fotograma sin corregir cuando el cabezal se queda quieto (al arrastrarlo no se pide ninguno). */
function corPedirFotograma(v) {
  clearTimeout(COR.espera);
  if (COR.pidiendo === v.id) return;
  COR.espera = setTimeout(async () => {
    COR.pidiendo = v.id;
    const cuerpo = { archivo: insDe(v.x).archivo };
    if (v.t !== null) cuerpo.t_s = v.t;
    const { status, d } = await pedirSeguro("POST", "/api/fotograma", cuerpo);
    const px = status === 200 ? await corPixeles(d.imagen) : null;
    if (COR.pidiendo === v.id) COR.pidiendo = null;
    if (!px) return;
    COR.foto = { id: v.id, px };
    if (COR.visto && COR.visto.id === v.id) corPedirPintado();
  }, COR.ESPERA_FOTOGRAMA_MS);
}

function corPixeles(uri) {
  return new Promise(res => {
    const im = new Image();
    im.onload = () => {
      const c = document.createElement("canvas");
      c.width = im.naturalWidth; c.height = im.naturalHeight;
      const g = c.getContext("2d", { willReadFrequently: true });
      g.drawImage(im, 0, 0);
      res(g.getImageData(0, 0, c.width, c.height));
    };
    im.onerror = () => res(null);
    im.src = uri;
  });
}

// --- cambiar la corrección ---------------------------------------------------------------------------------------------

/** `c` con `cambios` encima, como color.fundir (null quita el campo; en `ruedas`, `curvas` y `tonos`, una a una). */
function fundirColor(c, cambios) {
  const res = { ...(c || {}) };
  for (const [k, v] of Object.entries(cambios)) {
    if (v === null) { delete res[k]; if (k === "look" || k === "lut") delete res[k + "_pct"]; }
    else if (k === "ruedas" || k === "curvas" || k === "tonos") {
      res[k] = { ...(res[k] || {}) };
      for (const [n, w] of Object.entries(v)) if (w === null) delete res[k][n]; else res[k][n] = w;
    } else res[k] = v;
  }
  return limpiarColor(res);
}

function fundirSonido(a, cambios) {
  const res = { ...(a || {}), ...cambios };
  for (const k of Object.keys(res)) if (!res[k]) delete res[k];
  return res;
}

/** Aplica el cambio a lo que hay en memoria (el fotograma cambia al momento) y devuelve cómo deshacerlo. */
function corLocal(campo, refs, cambios) {
  if (campo === "color_montaje") return corLocalMontaje(cambios);
  const fundir = campo === "color" ? fundirColor : campo === "encuadre" ? encFundir : fundirSonido, antes = [];
  for (const x of L.items) {
    if (!refs.includes(refDe(x))) continue;
    const d = insDe(x);
    antes.push([d, { color: d.color, audio: d.audio, optica: d.optica, encuadre: d.encuadre, corregido: d.corregido, corregida: d.corregida, local: d.local }]);
    const c = fundir(d[campo], cambios);
    if (Object.keys(c).length) d[campo] = c; else delete d[campo];
    // la copia que hubiera ya no vale; la nueva se pide cuando esté guardado
    if (campo === "encuadre" && !encRehace(x, antes[antes.length - 1][1].encuadre)) continue;          // solo se mueve: vale la misma
    if (x.tipo === "foto") { delete d.corregida; d.local = true; }
    else if (d.color || d.audio || d.optica || d.velocidad || d.rampa || d.recuadro || d.previo || d.encuadre) d.corregido = { normal: null, ligera: null, desde_s: 0, local: true };
    else delete d.corregido;
  }
  if (!L.jugando) pintarLinea();
  return () => {
    for (const [d, a] of antes) for (const k of Object.keys(a)) if (a[k] === undefined) delete d[k]; else d[k] = a[k];
    if (!L.jugando) pintarLinea();
  };
}

/** Lo mismo con el color de todo el montaje: ninguna copia vale ya. */
function corLocalMontaje(cambios) {
  const antes = L.datos.color, copias = L.items.map(x => insDe(x)).map(d => [d, d.corregido, d.corregida, d.local]), c = fundirColor(antes, cambios);
  L.datos.color = Object.keys(c).length ? c : null;
  for (const x of L.items) {
    const d = insDe(x);
    if (x.tipo === "foto") { delete d.corregida; d.local = true; } else if (!d.corregido || !d.corregido.local) d.corregido = { normal: null, ligera: null, desde_s: 0, local: true };
  }
  if (!L.jugando) pintarLinea();
  return () => {
    L.datos.color = antes;
    for (const [d, a, b, l] of copias) for (const [k, v] of [["corregido", a], ["corregida", b], ["local", l]]) if (v === undefined) delete d[k]; else d[k] = v;
    if (!L.jugando) pintarLinea();
  };
}

/** Un cambio de un control: se ve ya y se guarda, junto a los demás que haya pendientes, poco después del último. */
function corCambiar(campo, xs, refs, cambios) {
  if (xs[0].tipo === "montaje") campo = "color_montaje";
  const f = INS.campos[campo], sigue = f && f.sucio && f.refs.join("|") === refs.join("|");
  const todo = sigue ? { ...f.valor, ...cambios } : { ...cambios };
  for (const k of ["ruedas", "curvas", "tonos", "hasta"]) if (sigue && f.valor[k] && cambios[k]) todo[k] = { ...f.valor[k], ...cambios[k] };
  const restaurar = corLocal(campo, refs, cambios);
  if (campo !== "audio" && campo !== "color_montaje") corVer(xs);
  insProgramar(campo, todo, refs, v => corCuerpos(campo, xs, { cambios: v }), restaurar);
}

function corCuerpos(campo, xs, resto) {
  if (campo === "color_montaje") return [{ accion: campo, refs: [], ...resto }];
  if (campo === "encuadre") return insCuerpos(xs, r => ({ accion: "encuadre", refs: r, ...resto }), (sid, archivos) => ({ accion: "foto_encuadre", sid, archivos, ...resto }));
  return campo !== "color" ? [{ accion: campo, refs: xs.map(refDe), ...resto }]
    : insCuerpos(xs, r => ({ accion: "color", refs: r, ...resto }), (sid, archivos) => ({ accion: "foto_color", sid, archivos, ...resto }));
}

function corAplicar(campo, xs, refs, resto) { insAplicarSelect(corCuerpos(campo, xs, resto), refs); }

/** La corrección `c` para otro clip: las zonas, quietas, que lo que seguían no está ahí. */
function corSinSeguir(c) { return c && c.zonas ? { ...c, zonas: c.zonas.map(({ sigue, ...z }) => z) } : c; }

/** Al tocar el color de un clip que no está a la vista, el cabezal va a él: se ajusta lo que se ve. */
function corVer(xs) {
  if (L.jugando) return;
  const t = tiempoLinea();
  if (!xs.some(x => t >= x.ini - 1e-3 && t < x.fin)) buscarLinea((xs[0].ini + xs[0].fin) / 2);
}

// --- los paneles ---------------------------------------------------------------------------------------------------------

function textoSigno(v) { return v > 0 ? `+${String(v).replace(".", ",")}` : String(v).replace("-", "−").replace(".", ","); }

const COR_BASICOS = [["exposicion", "Exposición", 0.05], ["contraste", "Contraste", 1], ["luces", "Luces", 1], ["sombras", "Sombras", 1],
  ["temperatura", "Temperatura", 1], ["tinte", "Tinte", 1], ["saturacion", "Saturación", 1], ["intensidad", "Intensidad", 1]];
const COR_AYUDAS = {
  exposicion: "Aclara u oscurece toda la imagen, en pasos de diafragma", luces: "Recupera o levanta solo lo claro (cielos, nieve)",
  sombras: "Aclara u oscurece solo lo oscuro", temperatura: "De más frío (azul) a más cálido (naranja)",
  tinte: "De verde a magenta", intensidad: "Satura más lo apagado que lo que ya es vivo: no quema las pieles ni los cielos",
  neblina: "Quita el velo blanco de la distancia: montes, valles, vuelos con el dron", claridad: "Da cuerpo a la roca, las nubes y la hierba sin quemar nada; en negativo, suaviza",
  resplandor: "La luz de lo más claro se derrama un poco, como en un atardecer o con un filtro de cine",
  nitidez: "Marca los bordes. Se ve al acabar de preparar la copia", ruido: "Limpia el grano de las tomas con poca luz. Se ve al acabar de preparar la copia",
  vineta: "Oscurece los bordes para llevar la mirada al centro", grano: "Grano de película, solo en los clips. Se ve al acabar de preparar la copia",
  parpadeo: "Iguala la luz de un fotograma a otro: para los timelapses que parpadean. Se ve al acabar de preparar la copia",
};

/** Un deslizador que parte de cero (doble clic: vuelve a él). */
function corRango(campo, xs, refs, clave, etiqueta, { min, max, paso, texto = textoSigno, neutro = 0, ayuda, hacer, leer, cambiar, desactivado = false }) {
  const r = ins("input", "ins-rango"), t = ins("span", "ins-valor"), de = leer || (x => (insDe(x)[campo] || {})[clave] ?? neutro);
  const comun = insComun(xs, de);
  r.type = "range"; r.min = String(min); r.max = String(max); r.step = String(paso); r.disabled = desactivado;
  r.value = String(de(xs[0])); t.textContent = comun === undefined ? "Varios" : texto(comun);
  r.setAttribute("aria-label", etiqueta);
  const poner = v => { r.value = String(v); t.textContent = texto(v); if (cambiar) cambiar(v); else corCambiar(campo, xs, refs, hacer ? hacer(v) : { [clave]: v || null }); };
  r.addEventListener("input", () => poner(Number(r.value)));
  const f = insFila(etiqueta, r, t);
  f.title = desactivado ? ayuda : (ayuda ? `${ayuda}. ` : "") + "Doble clic: valor de partida";
  if (!desactivado) f.addEventListener("dblclick", () => poner(neutro));
  return f;
}

/** Las secciones que añade al inspector, para los clips y fotos elegidos. */
function corSecciones(xs, refs) {
  const res = [insSeccion("color", "Color", corPanelColor(xs, refs))], clips = xs.filter(x => x.tipo !== "foto");
  if (clips.length) res.push(insSubseccion("optica", "Estabilizar y objetivo", corPanelOptica(clips, clips.map(refDe))));
  const suenan = xs.filter(x => x.tipo !== "foto" && (x.toma.ancla === "apertura" || sonidoDe(x) !== "mudo"));
  if (suenan.length) res.push(insSubseccion("audio", "Mejorar el sonido", corPanelSonido(suenan, refs)));
  return res;
}

function corPanelColor(xs, refs) {
  const caja = ins("div", "ins-grupo cor"), hayColor = xs.some(x => insDe(x).color);
  const aplicar = resto => corAplicar("color", xs, refs, resto);
  // scope
  const tipo = insSelect([["ninguno", "Ninguno"], ["histograma", "Histograma"], ["onda", "Forma de onda"], ["parade", "RGB por separado"], ["vector", "Vectorscopio"]],
    corLeerScope(), v => { try { localStorage.setItem(COR_CLAVE_SCOPE, v); } catch (e) { /* sin almacenamiento */ } lienzo.hidden = v === "ninguno"; corPedirPintado(); });
  const lienzo = ins("canvas", "cor-scope");
  lienzo.id = "cor-scope"; lienzo.width = 256; lienzo.height = 128; lienzo.hidden = corLeerScope() === "ninguno";
  lienzo.setAttribute("role", "img"); lienzo.setAttribute("aria-label", "Medidor de la imagen que se ve en pausa");
  const fs = insFila("Medidor", tipo); fs.title = "Mide el fotograma que se ve en pausa";
  caja.append(fs, lienzo);
  // acciones
  const botones = ins("div", "ins-botones");
  const comparar = insBoton("Sin corregir", () => {
    COR.sinCorregir = !COR.sinCorregir;
    comparar.setAttribute("aria-pressed", String(COR.sinCorregir));
    comparar.classList.toggle("activo", COR.sinCorregir);
    corPedirPintado();
  }, { titulo: "Enseña el fotograma sin la corrección, para comparar. Otro clic vuelve", activo: COR.sinCorregir });
  comparar.setAttribute("aria-pressed", String(COR.sinCorregir));
  botones.append(
    insBoton("Automático", () => aplicar({ auto: true }), { titulo: "Mide la imagen y ajusta la exposición, el contraste y los blancos. Conserva el aspecto y el detalle" }),
    comparar,
    insBoton("Copiar", () => { COR.portapapeles = JSON.parse(JSON.stringify(insDe(xs[0]).color || {})); pintarInspector(); },
      { titulo: "Copia toda la corrección de color", desactivado: xs.length > 1 || !hayColor }),
    insBoton("Pegar", () => aplicar({ cambios: corCompleta(corSinSeguir(COR.portapapeles)) }), { titulo: "Pone la corrección copiada, en lugar de la que haya", desactivado: !COR.portapapeles }),
    insBoton("Quitar", () => aplicar({ quitar: true }), { titulo: "Quita toda la corrección de color", desactivado: !hayColor }));
  caja.append(botones);
  const vecinos = corVecinos(xs);
  if (vecinos.length) caja.append(insFila("Igualar con", insSelect([["", "Elige un clip…"], ...vecinos], "", v => { if (v) aplicar({ igualar: v }); })));
  caja.append(corFilaMisAspectos(xs, refs, aplicar));
  // aspecto
  const look = insComun(xs, x => (insDe(x).color || {}).look || "ninguno");
  caja.append(insFila("Aspecto", insSelectComun([["ninguno", "Ninguno"], ...Object.entries(COLOR.LOOKS).map(([k, l]) => [k, l.nombre])], look,
    v => { corCambiar("color", xs, refs, { look: v === "ninguno" ? null : v }); insVolcar(); })));
  if (look && look !== "ninguno") caja.append(corRango("color", xs, refs, "look_pct", "Cantidad", { min: 0, max: 100, paso: 1, neutro: COLOR.LOOK_PCT_DEFECTO,
    texto: v => `${v} %`, hacer: v => ({ look_pct: v }) }));
  caja.append(corFilaLut(xs, refs));
  const lut = insComun(xs, x => (insDe(x).color || {}).lut || "");
  if (lut) caja.append(corRango("color", xs, refs, "lut_pct", "Cantidad de LUT", { min: 0, max: 100, paso: 1, neutro: COLOR.LOOK_PCT_DEFECTO,
    texto: v => `${v} %`, hacer: v => ({ lut_pct: v }) }));
  for (const [k, etq, paso] of COR_BASICOS) caja.append(corRango("color", xs, refs, k, etq, { min: COLOR.RANGOS[k][0], max: COLOR.RANGOS[k][1], paso, ayuda: COR_AYUDAS[k] }));
  const ruedas = ins("div", "cor-ruedas");
  for (const [k, etq] of [["sombras", "Sombras"], ["medios", "Medios"], ["luces", "Luces"]]) ruedas.append(corRueda(xs, refs, k, etq));
  caja.append(insSubseccion("color_ruedas", "Ruedas de color", ruedas), insSubseccion("color_curva", "Curva", corCurva(xs, refs)),
    insSubseccion("color_uno", "Un solo color", corUnColor(xs, refs)), ...(typeof zonPanel === "function" ? [insSubseccion("color_zonas", "Zonas", zonPanel(xs, refs))] : []), insSubseccion("color_tonos", "Curvas por tonos", corCurvaTonos(xs, refs)),
    insSubseccion("color_detalle", "Detalle y película", ...[["neblina", "Quitar neblina"], ["claridad", "Claridad"], ["nitidez", "Nitidez"], ["ruido", "Reducir ruido"], ["resplandor", "Resplandor"], ["vineta", "Viñeta"],
      ...(xs.some(x => x.tipo !== "foto") ? [["grano", "Grano"], ["parpadeo", "Quitar parpadeo"]] : [])].map(([k, etq]) =>
      corRango("color", xs, refs, k, etq, { min: COLOR.RANGOS[k][0], max: 100, paso: 1, texto: COLOR.RANGOS[k][0] ? textoSigno : String, ayuda: COR_AYUDAS[k] }))));
  corPedirPintado();
  return caja;
}

/** El color de todo el montaje: va encima del de cada clip y de cada foto. */
function corPanelMontaje() {
  const xs = [{ tipo: "montaje", toma: { get color() { return L.datos.color || undefined; } } }], caja = ins("div", "ins-grupo cor"), c = L.datos.color || {};
  const rango = (k, etq, op) => corRango("color", xs, [], k, etq, { ayuda: COR_AYUDAS[k], ...op });
  caja.append(insFila("Aspecto", insSelect([["ninguno", "Ninguno"], ...Object.entries(COLOR.LOOKS).map(([k, l]) => [k, l.nombre])], c.look || "ninguno",
    v => { corCambiar("color", xs, [], { look: v === "ninguno" ? null : v }); insVolcar(); })));
  const pct = { min: 0, max: 100, paso: 1, neutro: COLOR.LOOK_PCT_DEFECTO, texto: v => `${v} %` };
  if (c.look) caja.append(rango("look_pct", "Cantidad", { ...pct, hacer: v => ({ look_pct: v }) }));
  caja.append(corFilaLut(xs, []));
  if (c.lut) caja.append(rango("lut_pct", "Cantidad de LUT", { ...pct, hacer: v => ({ lut_pct: v }) }));
  for (const [k, etq, paso] of COR_BASICOS) caja.append(rango(k, etq, { min: COLOR.RANGOS[k][0], max: COLOR.RANGOS[k][1], paso }));
  for (const [k, etq] of [["vineta", "Viñeta"], ["grano", "Grano"]]) caja.append(rango(k, etq, { min: 0, max: 100, paso: 1, texto: String }));
  const ruedas = ins("div", "cor-ruedas");
  for (const [k, etq] of [["sombras", "Sombras"], ["medios", "Medios"], ["luces", "Luces"]]) ruedas.append(corRueda(xs, [], k, etq));
  caja.append(insSubseccion("color_montaje_ruedas", "Ruedas de color", ruedas), insSubseccion("color_montaje_curva", "Curva", corCurva(xs, [])));
  const quitar = insBoton("Quitar", () => insAplicarSelect([{ accion: "color_montaje", refs: [], quitar: true }], []), { titulo: "Quita el color de todo el montaje. El de cada clip se queda", desactivado: !L.datos.color });
  const b = ins("div", "ins-botones"); b.append(quitar);
  caja.append(b);
  return caja;
}

function corPanelOptica(xs, refs) {
  const caja = ins("div", "ins-grupo");
  caja.append(corRango("optica", xs, refs, "estabilizar", "Estabilizar", { min: 0, max: 100, paso: 5, texto: v => v ? String(v) : "No",
    ayuda: "Suaviza el movimiento de la cámara; a cambio recorta un poco los bordes. Se ve al acabar de preparar la copia" }),
  corRango("optica", xs, refs, "lente", "Ojo de pez", { min: 0, max: 100, paso: 1, texto: v => v ? String(v) : "No",
    ayuda: "Endereza las líneas curvas del gran angular de la GoPro. Recorta un poco las esquinas" }));
  return caja;
}

/** Los aspectos guardados con nombre: elegir uno pone su corrección entera; «Guardar» apunta la de este clip. Valen en todos los proyectos. */
function corFilaMisAspectos(xs, refs, aplicar) {
  if (COR.aspectos === null) { COR.aspectos = {}; corPedirAspectos(); }
  const caja = ins("div", "ins-grupo"), nombres = Object.keys(COR.aspectos), color = xs.length === 1 && insDe(xs[0]).color;
  const puesto = insComun(xs, x => corAspectoDe(insDe(x).color)), OTRO = "\t";
  const sel = insSelectComun([...(puesto ? [] : [[OTRO, nombres.length ? "Elige uno…" : "Ninguno guardado"]]), ...nombres.map(n => [n, n])], puesto === undefined ? undefined : puesto || OTRO,
    n => { if (n !== OTRO && COR.aspectos[n]) aplicar({ cambios: corCompleta(COR.aspectos[n]) }); });
  sel.disabled = !nombres.length;
  sel.setAttribute("aria-label", "Mis aspectos");
  const fila = insFila("Mis aspectos", sel);
  fila.title = "Correcciones de color que has guardado con un nombre. Sirven en todos tus proyectos";
  const botones = ins("div", "ins-botones");
  botones.append(insBoton("Guardar como…", () => { COR.guardando = COR.guardando ? null : { nombre: puesto || "", existe: false }; pintarInspector(); },
    { titulo: "Guarda la corrección de color de este clip con un nombre", desactivado: !color, activo: !!(color && COR.guardando) }));
  if (puesto) botones.append(insBoton("Borrar", () => corMandarAspecto("aspecto_quitar", { nombre: puesto }), { titulo: `Borra «${puesto}» de la lista. Los clips que lo llevan no cambian` }));
  caja.append(fila, botones);
  if (color && COR.guardando) caja.append(...corNombrarAspecto(xs[0]));
  return caja;
}

/** El cuadro para dar nombre a la corrección de `x`. Con un nombre que ya existe, el mismo botón pasa a sustituirla. */
function corNombrarAspecto(x) {
  const g = COR.guardando, i = ins("input", "ins-texto"), b = ins("div", "ins-botones");
  i.type = "text"; i.maxLength = 80; i.value = g.nombre; i.placeholder = "Atardecer cálido"; i.setAttribute("aria-label", "Nombre del aspecto");
  const guardar = async () => {
    const nombre = i.value.trim();
    if (!nombre) { i.focus(); return; }
    g.nombre = nombre;
    if (COR.aspectos[nombre] && g.existe !== nombre) { g.existe = nombre; pintarInspector(); return; }
    if (await corMandarAspecto("aspecto_guardar", { nombre, color: insDe(x).color, sustituir: g.existe === nombre })) { COR.guardando = null; pintarInspector(); }
  };
  i.addEventListener("input", () => { g.nombre = i.value; });
  i.addEventListener("keydown", ev => {
    ev.stopPropagation();
    if (ev.key === "Enter") { ev.preventDefault(); guardar(); }
    if (ev.key === "Escape") { ev.preventDefault(); COR.guardando = null; pintarInspector(); }
  });
  b.append(insBoton(g.existe ? "Sustituir" : "Guardar", guardar), insBoton("Cancelar", () => { COR.guardando = null; pintarInspector(); }));
  return [insFila("Nombre", i), ...(g.existe ? [ins("p", "ins-ayuda", `«${g.existe}» ya existe.`)] : []), b];
}

/** El aspecto guardado que lleva puesto un clip, o "" (sin contar por dónde se mueven las zonas). */
function corAspectoDe(c) {
  if (!c || !COR.aspectos) return "";
  const texto = v => JSON.stringify(v, (k, o) => o && typeof o === "object" && !Array.isArray(o) ? Object.fromEntries(Object.entries(o).sort(([a], [b]) => a < b ? -1 : 1)) : o);
  const mio = texto(corSinSeguir(c));
  return Object.keys(COR.aspectos).find(n => texto(COR.aspectos[n]) === mio) || "";
}

async function corMandarAspecto(op, cuerpo) {
  const { status, d } = await pedirSeguro("POST", `/api/${op}`, cuerpo);
  if (status !== 200) { estadoLinea(errores(d, status).join(" · "), true); return false; }
  COR.aspectos = d.aspectos;
  COR.luts = null;                              // guardar uno puede llevar su LUT a la biblioteca
  pintarInspector();
  return true;
}

async function corPedirAspectos() {
  const { status, d } = await pedirSeguro("GET", "/api/aspectos");
  if (status === 200 && d.aspectos && Object.keys(d.aspectos).length) { COR.aspectos = d.aspectos; pintarInspector(); }
}

/** El selector de la LUT, con «Añadir…» para elegir un fichero .cube. */
function corFilaLut(xs, refs) {
  if (COR.luts === null) { COR.luts = []; corPedirLuts(); }
  const NINGUNA = "\t", OTRA = "\n";                     // ningún nombre de LUT puede llevarlos
  const actual = insComun(xs, x => (insDe(x).color || {}).lut || NINGUNA);
  const nombres = [...new Set([...COR.luts, ...xs.map(x => (insDe(x).color || {}).lut).filter(Boolean)])];
  const fichero = ins("input"); fichero.type = "file"; fichero.accept = ".cube"; fichero.hidden = true;
  fichero.addEventListener("change", async () => {
    const f = fichero.files && fichero.files[0];
    if (!f) return;
    const { status, d } = await pedirSeguro("POST", "/api/lut_anadir", { nombre: f.name, texto: await f.text() });
    if (status !== 200) { estadoLinea(`${f.name}: ${errores(d, status).join(" · ")}`, true); return; }
    COR.luts = d.luts;
    corCambiar("color", xs, refs, { lut: d.nombre }); insVolcar();
  });
  const sel = insSelectComun([[NINGUNA, "Ninguna"], ...nombres.map(n => [n, n]), [OTRA, "Añadir un fichero…"]], actual, v => {
    if (v === OTRA) { sel.value = actual || ""; fichero.click(); return; }
    corCambiar("color", xs, refs, { lut: v === NINGUNA ? null : v }); insVolcar();
  });
  const fila = insFila("LUT", sel, fichero);
  fila.title = "Un aspecto en un fichero .cube, como los de DaVinci Resolve. Va encima de todo lo demás. Las que añadas sirven en todos tus proyectos";
  return fila;
}

async function corPedirLuts() {
  const { status, d } = await pedirSeguro("GET", "/api/luts");
  if (status === 200 && d.luts && d.luts.length) { COR.luts = d.luts; pintarInspector(); }
}

/** La corrección copiada como cambios que sustituyen todo lo que hubiera. */
function corCompleta(c) {
  const res = { curva: null, look: null, lut: null, colores: null, zonas: null, ruedas: {}, curvas: {}, tonos: {} };
  for (const k of COLOR.CURVAS_TONO) res.tonos[k] = (c.tonos && c.tonos[k]) || null;
  for (const k of COLOR.CANALES) res.curvas[k] = (c.curvas && c.curvas[k]) || null;
  for (const k of Object.keys(COLOR.RANGOS)) res[k] = null;
  for (const k of COLOR.RUEDAS) res.ruedas[k] = (c.ruedas && c.ruedas[k]) || null;
  return { ...res, ...c, ruedas: res.ruedas, curvas: res.curvas, tonos: res.tonos };
}

/** Con qué se puede igualar: el de antes, el de después y, si hay varios, el primero de los elegidos. */
function corVecinos(xs) {
  const nombre = x => nombreSinExt(insDe(x).archivo), i = L.items.indexOf(xs[0]), j = L.items.indexOf(xs[xs.length - 1]), res = [];
  if (i > 0) res.push([refDe(L.items[i - 1]), `El anterior (${nombre(L.items[i - 1])})`]);
  if (j >= 0 && j + 1 < L.items.length) res.push([refDe(L.items[j + 1]), `El siguiente (${nombre(L.items[j + 1])})`]);
  return res;
}

/** Arrastra con el ratón: `mover(dx, dy, ev)` en px desde donde se apretó. */
function corArrastrar(el, empezar) {
  el.addEventListener("pointerdown", ev => {
    if (ev.button) return;
    const mover = empezar(ev);
    if (!mover) return;
    ev.preventDefault();
    el.focus({ preventScroll: true });
    el.setPointerCapture(ev.pointerId);
    const x0 = ev.clientX, y0 = ev.clientY, m = e => mover(e.clientX - x0, e.clientY - y0, e);
    const fin = () => { el.removeEventListener("pointermove", m); el.removeEventListener("pointerup", fin); el.removeEventListener("pointercancel", fin); };
    el.addEventListener("pointermove", m); el.addEventListener("pointerup", fin); el.addEventListener("pointercancel", fin);
  });
}

function corRueda(xs, refs, k, etiqueta) {
  const caja = ins("div", "cor-rueda"), disco = ins("div", "cor-disco"), punto = ins("span", "cor-punto"), nivel = ins("input", "ins-rango");
  let v = [...(((insDe(xs[0]).color || {}).ruedas || {})[k] || [0, 0, 0])];
  const pintar = () => { punto.style.left = `${50 + v[0] * 46}%`; punto.style.top = `${50 - v[1] * 46}%`; nivel.value = String(v[2]); };
  const poner = n => {
    const r = Math.hypot(n[0], n[1]), e = r > 1 ? 1 / r : 1;
    v = [n[0] * e, n[1] * e, limitar(n[2], -1, 1)].map(z => Math.round(z * 1000) / 1000);
    pintar();
    corCambiar("color", xs, refs, { ruedas: { [k]: v.some(z => z) ? v : null } });
  };
  disco.tabIndex = 0; disco.setAttribute("role", "group"); disco.setAttribute("aria-label", `Rueda de ${etiqueta.toLowerCase()}: flechas para mover el color`);
  disco.title = "Arrastra para teñir (con Mayús, más fino). Doble clic: al centro";
  corArrastrar(disco, () => { const a = v, radio = disco.clientWidth / 2 || 40; return (dx, dy, ev) => { const s = (ev.shiftKey ? 0.15 : 0.5) / radio; poner([a[0] + dx * s, a[1] - dy * s, a[2]]); }; });
  disco.addEventListener("dblclick", () => poner([0, 0, v[2]]));
  disco.addEventListener("keydown", ev => {
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[ev.key];
    if (!d) return;
    ev.preventDefault(); ev.stopPropagation();
    poner([v[0] + d[0] * 0.02, v[1] + d[1] * 0.02, v[2]]);
  });
  nivel.type = "range"; nivel.min = "-1"; nivel.max = "1"; nivel.step = "0.01"; nivel.title = "Más oscuro o más claro. Doble clic: a cero";
  nivel.setAttribute("aria-label", `Nivel de ${etiqueta.toLowerCase()}`);
  nivel.addEventListener("input", () => poner([v[0], v[1], Number(nivel.value)]));
  nivel.addEventListener("dblclick", () => poner([v[0], v[1], 0]));
  disco.append(punto); caja.append(disco, nivel, ins("span", "cor-rueda-etq", etiqueta));
  pintar();
  return caja;
}

const COR_SVG = "http://www.w3.org/2000/svg";
function corSvg(tag, atrs) { const e = document.createElementNS(COR_SVG, tag); for (const k of Object.keys(atrs)) e.setAttribute(k, atrs[k]); return e; }

/** La curva de tonos: clic en ella añade un punto, arrastrarlo lo mueve y doble clic lo quita. */
function corCurva(xs, refs) {
  const caja = ins("div", "cor-curva"), svg = corSvg("svg", { viewBox: "-4 -4 108 108", tabindex: "0", role: "group", "aria-label": "Curva de tonos" });
  const leer = () => { const c = insDe(xs[0]).color || {}; return ((COR.canal === "todos" ? c.curva : (c.curvas || {})[COR.canal]) || [[0, 0], [1, 1]]).map(q => [...q]); };
  let p = leer();
  for (const g of [25, 50, 75]) svg.append(corSvg("path", { d: `M${g} 0V100M0 ${g}H100`, class: "cor-rejilla" }));
  svg.append(corSvg("path", { d: "M0 100L100 0", class: "cor-rejilla" }));
  const linea = corSvg("path", { class: "cor-linea" }), puntos = corSvg("g", {});
  svg.append(linea, puntos);
  const pintar = () => {
    const m = pendientesCurva(p);
    let d = "";
    for (let i = 0; i <= 50; i++) d += `${i ? "L" : "M"}${i * 2} ${(100 - 100 * limitar(valorCurva(p, m, i / 50), 0, 1)).toFixed(2)}`;
    linea.setAttribute("d", d);
    puntos.textContent = "";
    p.forEach(q => puntos.append(corSvg("circle", { cx: q[0] * 100, cy: 100 - q[1] * 100, r: 3 })));
  };
  const guardar = () => {
    pintar();
    const v = p.map(q => q.map(z => Math.round(z * 1000) / 1000));
    corCambiar("color", xs, refs, COR.canal === "todos" ? { curva: v } : { curvas: { [COR.canal]: v } });
  };
  const en = ev => { const r = svg.getBoundingClientRect(); return [limitar(((ev.clientX - r.left) / r.width * 108 - 4) / 100, 0, 1), limitar(1 - ((ev.clientY - r.top) / r.height * 108 - 4) / 100, 0, 1)]; };
  const cerca = q => p.findIndex(z => Math.hypot(z[0] - q[0], z[1] - q[1]) < 0.07);
  corArrastrar(svg, ev => {
    const q = en(ev);
    let i = cerca(q);
    if (i < 0) {
      if (p.length >= COLOR.MAX_PUNTOS) return null;
      i = p.findIndex(z => z[0] > q[0]);
      if (i < 0) i = p.length;
      if ((i > 0 && q[0] - p[i - 1][0] < 0.02) || (i < p.length && p[i][0] - q[0] < 0.02)) return null;
      p.splice(i, 0, q);
      guardar();
    }
    const punto = p[i];
    return (dx, dy, e) => {
      const k = p.indexOf(punto), z = en(e);
      if (k < 0) return;
      punto[0] = limitar(z[0], k > 0 ? p[k - 1][0] + 0.02 : 0, k + 1 < p.length ? p[k + 1][0] - 0.02 : 1);
      punto[1] = z[1];
      guardar();
    };
  });
  svg.addEventListener("dblclick", ev => { const i = cerca(en(ev)); if (i > 0 && i < p.length - 1) { p.splice(i, 1); guardar(); } });
  svg.dataset.canal = COR.canal;
  const canal = insSelect([["todos", "Todos los colores"], ["rojo", "Rojo"], ["verde", "Verde"], ["azul", "Azul"]], COR.canal,
    v => { COR.canal = v; svg.dataset.canal = v; p = leer(); pintar(); });
  caja.append(insFila("Canal", canal), svg, insBoton("Curva recta", () => { p = [[0, 0], [1, 1]]; guardar(); }));
  caja.title = "Clic en la curva: punto nuevo. Doble clic en un punto: quitarlo";
  pintar();
  return caja;
}

// --- un solo color -----------------------------------------------------------------------------------------------------------

/** Una selección sin lo que vale lo de siempre, para compararla con la que guarda el motor. */
function corNormal(q) {
  const res = {};
  for (const [k, [, , neutro]] of Object.entries(COLOR.COLOR_CAMPOS)) if (q[k] != null && q[k] !== neutro) res[k] = q[k];
  return res;
}
function corIguales(a, b) { return JSON.stringify(a.map(corNormal)) === JSON.stringify(b.map(corNormal)); }

/** Las selecciones de color del primero de los elegidos. Las que aún no cambian nada no se guardan en el proyecto: viven en
 *  `COR.borrador` mientras lo demás siga como está guardado. */
function corColoresDe(xs, refs) {
  const c = (insDe(xs[0]).color || {}).colores || [], b = COR.borrador;
  return (b && b.refs.join("|") === refs.join("|") && corIguales(b.lista.filter(colorHace), c) ? b.lista : c).map(q => ({ ...q }));
}

/** La selección que se está viendo, si es la de este elemento. */
function corVerDe(x) { return COR.ver && COR.ver.refs.includes(refDe(x)) ? COR.ver.q : null; }

function corTonoCss(h) { return `hsl(${Math.round(h)} 75% 50%)`; }

const COR_UNO = [["giro", "Girar tono", -180, 180, 1, v => `${textoSigno(v)}°`, "Cambia ese color por otro"], ["saturacion", "Saturación", -100, 100, 1, textoSigno, ""],
  ["luz", "Luz", -100, 100, 1, textoSigno, "Aclara u oscurece solo ese color"], ["resto", "Apagar el resto", 0, 100, 1, String, "Quita el color a todo lo demás: a 100, solo queda el elegido"]];
const COR_UNO_AFINAR = [["tono", "Tono", 0, 360, 1, v => `${v}°`, "El centro del color elegido"], ["ancho", "Amplitud", 5, 90, 1, v => `${v}°`, "Cuántos tonos vecinos entran"],
  ["sat_min", "Viveza mínima", 0, 100, 1, String, "Deja fuera lo más apagado"], ["luz_min", "Desde la luz", 0, 95, 1, String, "Deja fuera lo más oscuro"],
  ["luz_max", "Hasta la luz", 5, 100, 1, String, "Deja fuera lo más claro"]];

function corUnColor(xs, refs) {
  const caja = ins("div", "ins-grupo cor-uno"), lista = corColoresDe(xs, refs), ids = refs.join("|");
  if (COR.ver && (COR.ver.refs.join("|") !== ids || !lista.some(q => corIguales([q], [COR.ver.q])))) COR.ver = null;
  const guardar = () => {
    COR.borrador = { refs: [...refs], lista: lista.map(q => ({ ...q })) };
    const hacen = lista.filter(colorHace);
    if (!corIguales(hacen, (insDe(xs[0]).color || {}).colores || [])) corCambiar("color", xs, refs, { colores: hacen.length ? hacen.map(q => ({ ...q })) : null });
    else corPedirPintado();
  };
  lista.forEach((q, i) => {
    const muestra = ins("span", "cor-muestra"), cab = ins("div", "ins-fila cor-uno-cab");
    muestra.style.background = corTonoCss(q.tono);
    const viendo = () => !!COR.ver && corIguales([COR.ver.q], [q]);
    const ver = insBoton("Ver qué entra", () => { COR.ver = viendo() ? null : { refs: [...refs], q: { ...q } }; corVer(xs); corPedirPintado(); pintarInspector(); },
      { titulo: "Enseña en el visor lo que se va a tocar; lo demás, en gris oscuro. Otro clic vuelve", activo: viendo() });
    ver.setAttribute("aria-pressed", String(viendo()));
    cab.append(muestra, ins("span", "ins-valor", lista.length > 1 ? `Color ${i + 1}` : "Color elegido"), ver,
      insBoton("Quitar", () => { if (viendo()) COR.ver = null; lista.splice(i, 1); guardar(); insVolcar(); pintarInspector(); }, { titulo: "Quita esta selección y lo que hacía" }));
    const fila = ([k, etq, min, max, paso, texto, ayuda]) => {
      const neutro = COLOR.COLOR_CAMPOS[k][2], r = ins("input", "ins-rango"), t = ins("span", "ins-valor"), de = () => q[k] == null ? neutro : q[k];
      r.type = "range"; r.min = String(min); r.max = String(max); r.step = String(paso); r.value = String(de()); t.textContent = texto(de());
      r.setAttribute("aria-label", etq);
      const poner = v => {
        const antes = viendo();
        if (k === "luz_min") v = Math.min(v, (q.luz_max == null ? 100 : q.luz_max) - 5);
        if (k === "luz_max") v = Math.max(v, (q.luz_min || 0) + 5);
        q[k] = v;
        // al afinar se sigue viendo qué entra; al cambiar el color, el resultado
        if (antes) COR.ver = COLOR.COLOR_EFECTOS.includes(k) ? null : { refs: [...refs], q: { ...q } };
        if (antes && !COR.ver) { ver.classList.remove("activo"); ver.setAttribute("aria-pressed", "false"); }
        r.value = String(v); t.textContent = texto(v);
        if (k === "tono") muestra.style.background = corTonoCss(v);
        guardar();
      };
      r.addEventListener("input", () => poner(Number(r.value)));
      const f = insFila(etq, r, t);
      f.title = (ayuda ? `${ayuda}. ` : "") + (neutro === null ? "" : "Doble clic: valor de partida");
      if (neutro !== null) f.addEventListener("dblclick", () => poner(neutro));
      return f;
    };
    caja.append(cab, ...COR_UNO.map(fila), insSubseccion("color_uno_afinar", "Afinar qué entra", ...COR_UNO_AFINAR.map(fila)));
  });
  if (lista.length < COLOR.MAX_COLORES) {
    const eligiendo = !!COR.gotas && COR.gotas.refs.join("|") === ids;
    const elegir = insBoton(lista.length ? "Elegir otro color en la imagen" : "Elegir en la imagen", () => {
      if (COR.gotas) { corSoltarGotas(); return; }
      corVer(xs);
      COR.gotas = { xs, refs: [...refs], hacer: q => { lista.push(q); COR.borrador = { refs: [...refs], lista: lista.map(z => ({ ...z })) }; } };
      $(".lin-pantalla").classList.add("gotas");
      estadoLinea("Haz clic en la imagen, sobre el color que quieras cambiar. Esc: cancelar.");
      corPedirPintado(); pintarInspector();
    }, { titulo: "Haz clic en la imagen del visor sobre el color que quieras cambiar", activo: eligiendo });
    elegir.setAttribute("aria-pressed", String(eligiendo));
    const b = ins("div", "ins-botones");
    b.append(elegir);
    caja.append(b);
  }
  return caja;
}

function corSoltarGotas() {
  COR.gotas = null;
  $(".lin-pantalla").classList.remove("gotas");
  estadoLinea("");
  pintarInspector();
}

/** El punto (x, y) de la ventana en píxeles del fotograma de w×h que enseña `e` (con su zoom o su giro), o null si cae fuera. */
function corPuntoEn(e, x, y, w, h) {
  const r = $(".lin-pantalla").getBoundingClientRect(), tr = getComputedStyle(e).transform;
  let p = { x: x - r.left - r.width / 2, y: y - r.top - r.height / 2 };
  if (tr && tr !== "none") p = new DOMMatrix(tr).inverse().transformPoint(p);
  const k = Math.min(r.width / w, r.height / h), ix = Math.floor(p.x / k + w / 2), iy = Math.floor(p.y / k + h / 2);
  return ix >= 0 && iy >= 0 && ix < w && iy < h ? [ix, iy] : null;
}

/** La selección que sale de tocar el píxel (ix, iy): el tono de lo que hay ahí (la media de 5×5) con los ajustes de antes ya puestos. */
function corColorEn(px, w, h, ix, iy, col) {
  const m = [0, 0, 0];
  let n = 0;
  for (let y = Math.max(0, iy - 2); y <= Math.min(h - 1, iy + 2); y++) for (let x = Math.max(0, ix - 2); x <= Math.min(w - 1, ix + 2); x++, n++) {
    for (let q = 0; q < 3; q++) m[q] += px[(y * w + x) * 4 + q];
  }
  const antes = { ...col };
  for (const k of ["tonos", "colores", "look", "lut"]) delete antes[k];
  const [t, c] = tonoDe(...funcionColor(antes)(m[0] / n / 255, m[1] / n / 255, m[2] / n / 255));
  if (c < 0.04) return null;
  const q = { tono: Math.round(t * 360) % 360 };
  if (c < 0.17) q.sat_min = 0;                          // un color apagado: que entre
  return q;
}

function corClicGotas(ev) {
  const g = COR.gotas, v = COR.visto;
  if (!g) return;
  ev.preventDefault(); ev.stopPropagation();
  if (!v || !COR.foto || COR.foto.id !== v.id) { estadoLinea("El fotograma se está preparando: prueba otra vez en un momento."); corPedirPintado(); return; }
  if (!g.refs.includes(refDe(v.x))) { estadoLinea("Pon el cabezal en el clip elegido para tomar su color.", true); return; }
  const f = COR.foto.px, d = insDe(v.x), p = corPuntoEn(corDelante(v.x), ev.clientX, ev.clientY, f.width, f.height);
  const px = d.optica && d.optica.lente && COR.recta.px ? COR.recta.px : f.data, q = p && corColorEn(px, f.width, f.height, ...p, d.color || {});
  if (!q) { estadoLinea(p ? "Ahí casi no hay color: prueba en una zona más viva." : "Haz clic dentro de la imagen."); return; }
  g.hacer(q);
  COR.ver = { refs: g.refs, q: { ...q } };               // se ve lo que entra hasta que se cambia algo
  corSoltarGotas();
  corPedirPintado();
}

/** Las curvas por tonos: cuánto cambia el tono, la saturación o la luz de cada color. Clic: punto nuevo; doble clic: quitarlo. */
function corCurvaTonos(xs, refs) {
  const caja = ins("div", "cor-curva cor-tonos"), svg = corSvg("svg", { viewBox: "-4 -4 208 108", tabindex: "0", role: "group", "aria-label": "Curva por tonos" });
  const leer = () => ((((insDe(xs[0]).color || {}).tonos || {})[COR.porTono]) || []).map(q => [...q]);
  let p = leer();
  for (const g of [25, 75]) svg.append(corSvg("path", { d: `M0 ${g}H200`, class: "cor-rejilla" }));
  svg.append(corSvg("path", { d: "M0 50H200", class: "cor-rejilla medio" }));
  const linea = corSvg("path", { class: "cor-linea" }), puntos = corSvg("g", {});
  svg.append(linea, puntos);
  const pintar = () => {
    const c = p.length ? curvaCiclica(p) : null;
    let d = "";
    for (let i = 0; i <= 100; i++) d += `${i ? "L" : "M"}${i * 2} ${(50 - 50 * (c ? limitar(valorCurva(c[0], c[1], i / 100), -1, 1) : 0)).toFixed(2)}`;
    linea.setAttribute("d", d);
    puntos.textContent = "";
    p.forEach(q => puntos.append(corSvg("circle", { cx: q[0] * 200, cy: 50 - q[1] * 50, r: 3 })));
  };
  const guardar = () => {
    pintar();
    const v = p.map(q => q.map(z => Math.round(z * 1000) / 1000));
    corCambiar("color", xs, refs, { tonos: { [COR.porTono]: v.length ? v : null } });
  };
  const en = ev => { const r = svg.getBoundingClientRect(); return [limitar(((ev.clientX - r.left) / r.width * 208 - 4) / 200, 0, 0.999), limitar(1 - ((ev.clientY - r.top) / r.height * 108 - 4) / 50, -1, 1)]; };
  const cerca = q => p.findIndex(z => Math.hypot((z[0] - q[0]) * 200, (z[1] - q[1]) * 50) < 7);
  const libre = x => p.every(z => { const d = Math.abs(z[0] - x); return Math.min(d, 1 - d) >= 0.02; });
  corArrastrar(svg, ev => {
    const q = en(ev), i = cerca(q);
    let punto = p[i];
    if (!punto) {
      if (p.length >= COLOR.MAX_PUNTOS || !libre(q[0])) return null;
      // el primero lleva dos a cero a los lados: se toca ese color y no toda la rueda
      if (!p.length) for (const d of [-0.12, 0.12]) p.push([(q[0] + d + 1) % 1, 0]);
      punto = q; p.push(q); p.sort((a, b) => a[0] - b[0]);
      guardar();
    }
    return (dx, dy, e) => {
      const k = p.indexOf(punto), z = en(e), n = p.length;
      if (k < 0) return;
      const min = k > 0 ? p[k - 1][0] + 0.02 : n > 1 ? Math.max(0, p[n - 1][0] - 0.98) : 0, max = k + 1 < n ? p[k + 1][0] - 0.02 : n > 1 ? Math.min(0.999, p[0][0] + 0.98) : 0.999;
      punto[0] = limitar(z[0], min, max); punto[1] = z[1];
      guardar();
    };
  });
  svg.addEventListener("dblclick", ev => { const i = cerca(en(ev)); if (i >= 0) { p.splice(i, 1); if (!p.some(q => q[1])) p = []; guardar(); } });
  const que = insSelect([["tono", "El tono"], ["saturacion", "La saturación"], ["luz", "La luz"]], COR.porTono, v => { COR.porTono = v; p = leer(); pintar(); });
  caja.append(insFila("Qué cambia", que), svg, insBoton("Quitar curva", () => { p = []; guardar(); }, { titulo: "Quita la curva que se ve" }));
  caja.title = "Clic sobre un color: punto nuevo. Arriba, más; abajo, menos. Doble clic en un punto: quitarlo";
  pintar();
  return caja;
}

const COR_SONIDO = [["ruido", "Reducir ruido", 0, 100, 1], ["eq_graves", "Graves", -12, 12, 0.5], ["eq_medios", "Medios", -12, 12, 0.5],
  ["eq_agudos", "Agudos", -12, 12, 0.5], ["sibilancia", "Suavizar las eses", 0, 100, 1], ["compresor", "Igualar volumen", 0, 100, 1]];
const COR_BAJADAS = [[-6, "−6 dB"], [-12, "−12 dB"], [-20, "−20 dB"], [-60, "Silencio"]];
const COR_PRESETS = [["aislar", "Solo la voz"], ["voz", "Voz clara"], ["viento", "Quitar viento"], ["ambiente", "Ambiente limpio"]];

/** Los trozos del clip que suenan más bajo (una tos, un golpe): uno por fila, y el botón que añade el que hay entre las marcas. */
function corBajadas(x, refs) {
  const caja = ins("div", "ins-grupo"), b = ((x.toma.audio || {}).bajadas || []).map(y => y.slice());
  const guardar = () => { corCambiar("audio", [x], refs, { bajadas: b.length ? b : null }); insVolcar(); };
  b.forEach((y, i) => {
    const t = s => mmss(limitar(mcdTiempo(x, { s }) ?? (s < x.toma.entrada_s ? x.ini : x.fin), x.ini, x.fin));
    const donde = ins("button", "ins-etq ins-ir", `${t(y[0])} – ${t(y[1])}`);
    donde.type = "button"; donde.title = "Ir a este trozo";
    donde.addEventListener("click", () => buscarLinea(limitar(mcdTiempo(x, { s: y[0] }) ?? x.ini, x.ini, x.fin)));
    const opciones = COR_BAJADAS.some(o => o[0] === y[2]) ? COR_BAJADAS : [[y[2], `${textoSigno(y[2])} dB`], ...COR_BAJADAS];
    const fila = ins("div", "ins-fila");
    fila.append(donde, insSelect(opciones, y[2], v => { y[2] = Number(v); guardar(); }), insBoton("Quitar", () => { b.splice(i, 1); guardar(); pintarInspector(); }));
    caja.append(fila);
  });
  const poner = ins("div", "ins-botones");
  poner.append(insBoton("Bajar entre marcas", () => {
    const m = L.marcas, a = Math.max(m.a ?? x.ini, x.ini), z = Math.min(m.b ?? x.fin, x.fin);
    if (!hayMarcas() || z - a < 0.04) { estadoLinea("Marca antes ese trozo del clip (I y O)", true); return; }
    b.push([mcdSegundo(x, a), mcdSegundo(x, z - 1e-3), -60]);
    guardar(); pintarInspector();
  }, { titulo: "Baja el sonido solo en el trozo marcado (I y O): una tos, un golpe" }));
  caja.append(poner);
  return caja;
}

function corPanelSonido(xs, refs) {
  const caja = ins("div", "ins-grupo"), hay = xs.some(x => x.toma.audio), botones = ins("div", "ins-botones");
  const sinRed = !L.datos.aislar, falta = "Falta el modelo que aísla la voz: ver la guía";
  for (const [k, nombre] of COR_PRESETS) {
    const no = k === "aislar" && sinRed;
    botones.append(insBoton(nombre, () => corAplicar("audio", xs, refs, { preset: k }), { titulo: no ? falta : "Un ajuste de partida: sustituye lo que haya", desactivado: no }));
  }
  botones.append(insBoton("Quitar", () => corAplicar("audio", xs, refs, { quitar: true }), { titulo: "Quita toda la corrección del sonido", desactivado: !hay }));
  caja.append(botones);
  caja.append(corRango("audio", xs, refs, "aislar", "Aislar la voz", { min: 0, max: 100, paso: 5, texto: v => `${v} %`, desactivado: sinRed,
    ayuda: sinRed ? falta : "Deja lo que se habla y baja todo lo demás" }));
  // el corte es 0 (sin corte) o de 40 a 300 Hz: el primer paso del deslizador es «sin corte»
  caja.append(corRango("audio", xs, refs, "graves_hz", "Cortar graves", { min: 30, max: 300, paso: 10, neutro: 30, texto: v => v < 40 ? "No" : `${v} Hz`,
    ayuda: "Quita el viento, los golpes y el motor", hacer: v => ({ graves_hz: v < 40 ? null : v }) }));
  caja.append(insFila("Zumbido eléctrico", insSelectComun([["0", "No quitar"], ["50", "50 Hz (Europa)"], ["60", "60 Hz (América)"]],
    insComun(xs, x => String((x.toma.audio || {}).zumbido || 0)), v => { corCambiar("audio", xs, refs, { zumbido: Number(v) || null }); insVolcar(); })));
  if (xs.length === 1 && !xs[0].toma.rampa) caja.append(corBajadas(xs[0], refs));
  for (const [k, etq, min, max, paso] of COR_SONIDO) caja.append(corRango("audio", xs, refs, k, etq, { min, max, paso, texto: min < 0 ? v => `${textoSigno(v)} dB` : String }));
  return caja;
}

// --- scopes ----------------------------------------------------------------------------------------------------------------

const COR_CLAVE_SCOPE = "estudio.cor.scope";
function corLeerScope() {
  try { const v = localStorage.getItem(COR_CLAVE_SCOPE); return ["ninguno", "histograma", "onda", "parade", "vector"].includes(v) ? v : "histograma"; }
  catch (e) { return "histograma"; }
}

function corPintarScope(lienzo, im) {
  const tipo = corLeerScope(), w = lienzo.width, h = lienzo.height, g = lienzo.getContext("2d");
  if (tipo === "ninguno") return;
  g.globalCompositeOperation = "source-over";
  g.fillStyle = "#0c0c0d"; g.fillRect(0, 0, w, h);
  const s = contarScope(tipo, im.data, im.width, w, h);
  if (tipo === "histograma") {
    let max = 1;
    for (let i = 1; i < w - 1; i++) max = Math.max(max, s.r[i], s.g[i], s.b[i]);     // sin los extremos: el negro de las bandas lo aplastaría
    g.globalCompositeOperation = "lighter";
    for (const [c, color] of [[s.r, "#b03030"], [s.g, "#2f9a3c"], [s.b, "#3a62d0"]]) {
      g.fillStyle = color; g.beginPath(); g.moveTo(0, h);
      // con la media de los vecinos: al aclarar quedan niveles vacíos y se vería un peine
      const media = i => (c[Math.max(0, i - 2)] + c[Math.max(0, i - 1)] + c[i] + c[Math.min(w - 1, i + 1)] + c[Math.min(w - 1, i + 2)]) / 5;
      for (let i = 0; i < w; i++) g.lineTo(i + 0.5, h - Math.min(1, Math.sqrt(media(i) / max)) * (h - 4));
      g.lineTo(w, h); g.fill();
    }
  } else {
    const d = g.getImageData(0, 0, w, h), total = im.data.length / 4, k = tipo === "vector" ? 0.35 : 9000 / total * (tipo === "parade" ? 1 : 1.6);
    const luz = n => n ? 60 + 195 * (1 - Math.exp(-n * k / 12)) : 0;
    for (let i = 0; i < w * h; i++) {
      if (!(s.r[i] || s.g[i] || s.b[i])) continue;
      if (tipo === "vector") {
        const m = Math.max(s.r[i], s.g[i], s.b[i]), l = luz(m / 60) / m;
        d.data[i * 4] = s.r[i] * l; d.data[i * 4 + 1] = s.g[i] * l; d.data[i * 4 + 2] = s.b[i] * l;
      } else {
        const r = luz(s.r[i]), v = luz(s.g[i]), b = luz(s.b[i]);
        d.data[i * 4] = r + (tipo === "parade" ? b * 0.3 : 0); d.data[i * 4 + 1] = v + (tipo === "parade" ? b * 0.4 : 0); d.data[i * 4 + 2] = b;
      }
    }
    g.putImageData(d, 0, 0);
  }
  g.globalCompositeOperation = "source-over";
  g.fillStyle = "rgba(255,255,255,.16)";
  if (tipo === "vector") { g.fillRect(w / 2, 0, 1, h); g.fillRect(0, h / 2, w, 1); }
  else if (tipo === "histograma") for (const q of [0.25, 0.5, 0.75]) g.fillRect(Math.round(w * q), 0, 1, h);
  else for (const q of [0.25, 0.5, 0.75]) g.fillRect(0, Math.round(h * q), w, 1);
}

$(".lin-pantalla").addEventListener("click", corClicGotas, true);
window.addEventListener("keydown", ev => { if (ev.key === "Escape" && COR.gotas) { ev.preventDefault(); ev.stopPropagation(); corSoltarGotas(); } }, true);

// al plegar o desplegar la sección, el medidor se pinta si hace falta
document.addEventListener("toggle", ev => { if (ev.target && ev.target.closest && ev.target.closest("#inspector")) corPedirPintado(); }, true);
