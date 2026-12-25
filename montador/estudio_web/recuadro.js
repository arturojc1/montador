// Imagen dentro de imagen: otro vídeo o una foto, en pequeño, sobre un clip de la Línea. Va después de correccion.js y usa los
// globales de estudio.js, inspector.js, correccion.js y cajon.js.
//
// Fluidez: reproduciendo no hace nada, porque el recuadro ya va puesto en la copia corregida del clip (recuadro.py). En pausa, y hasta
// que esa copia está, se dibuja en el lienzo del fotograma que se ajusta.
"use strict";

const REC = {
  TAM: 30, POSICION: "arriba-derecha", MARGEN: 0.05, BORDE: 0.005, RADIO: 0.012, DURA_MIN: 0.5,       // como en recuadro.py
  POSICIONES: ["abajo-izquierda", "abajo", "abajo-derecha", "izquierda", "centro", "derecha", "arriba-izquierda", "arriba", "arriba-derecha"],
  foto: null,                 // {id, im}: la última imagen pedida
  tenida: { clave: null, im: null },         // esa imagen con el color de todo el montaje
  pidiendo: null, espera: 0,
  archivos: null, trayendo: null,       // todo lo que se puede poner: [{archivo, tipo, dia, duracion_s, descripcion...}]
  buscando: null,             // la ref del clip para el que está abierto el buscador
  ESPERA_MS: 120, MAX_LISTA: 60,
};

/** [desde, hasta] en segundos del clip: como recuadro.ventana. */
function recVentana(r, largo, queda) {
  const a = Math.max(0, Math.min(r.desde_s || 0, largo - REC.DURA_MIN)), b = r.dura_s ? Math.min(largo, a + r.dura_s) : largo;
  return [a, queda == null ? b : Math.min(b, a + Math.max(queda, 0))];
}

/** [x, y, ancho, alto] en partes del cuadro: como recuadro.sitio. */
function recSitio(r, aspecto, zoom = 1) {
  const t = (r.tam || REC.TAM) / 100, a = ((r.forma || "entera") !== "entera" ? 1 : aspecto) * 9 / 16;
  const [w, h] = a >= 1 ? [t, t / a] : [t * a, t], n = REC.POSICIONES.indexOf(r.posicion || REC.POSICION);
  const ex = (0.5 - REC.MARGEN * 9 / 16) / zoom, ey = (0.5 - REC.MARGEN) / zoom;
  return [[0.5 - ex, 0.5 - w / 2, 0.5 + ex - w][n % 3], [0.5 + ey - h, 0.5 - h / 2, 0.5 - ey][Math.floor(n / 3)], w, h];
}

// --- en pausa ----------------------------------------------------------------------------------------------------------

function recDe(x) { return x && x.tipo !== "foto" && x.toma.recuadro && x.toma.recuadro.archivo ? x.toma.recuadro : null; }
function recArchivo(nombre) { return (REC.archivos || []).find(a => a.archivo === nombre) || null; }

/** Lo que se ve en el recuadro de `x` en el segundo `t` de la Línea: {archivo, t_s} (sin t_s, una foto), o null si ahí no sale. */
function recMomento(x, t) {
  const r = recDe(x), e = r && recArchivo(r.archivo);
  if (!r) return null;
  const [a, b] = recVentana(r, x.fin - x.ini, e && e.duracion_s ? e.duracion_s - (r.entrada_s || 0) : null), s = t - x.ini;
  if (s < a - 1e-6 || s > b + 1e-6) return null;
  return { archivo: r.archivo, t_s: Math.round(((r.entrada_s || 0) + s - a) * 25) / 25 };
}

/** Lo dibuja en el lienzo `c`, que lleva el fotograma del clip `x` tal como sale de su proxy. */
function recDibujar(c, x, t) {
  const m = recMomento(x, t);
  if (!m) return;
  const id = `${m.archivo}@${m.t_s}`;
  if (!REC.foto || REC.foto.id !== id) recPedir(id, m);
  // al mover el cabezal se queda el de antes hasta que llega el suyo; el de otro archivo, no
  if (!REC.foto || REC.foto.archivo !== m.archivo) return;
  const { marco } = REC.foto, im = recTenida(x), r = recDe(x), tm = x.toma, g = c.getContext("2d"), enc = tm.encuadre && typeof encDeshacer === "function", llena = enc ? 1 : escalaToma(tm);
  const zoom = tm.zoom === "acercar" || tm.zoom === "alejar" ? 1 + (tm.zoom_pct || 8) / 100 : 1;
  const W = c.width / llena, H = c.height / llena, [x0, y0, w0, h0] = recSitio(r, marco.w / marco.h, zoom);
  const w = w0 * W, h = h0 * H, px = (c.width - W) / 2 + x0 * W, py = (c.height - H) / 2 + y0 * H;
  const radio = r.forma === "circulo" ? w / 2 : REC.RADIO * H, borde = r.borde === false ? 0 : REC.BORDE * H;
  const camino = d => { g.beginPath(); g.roundRect(px + d, py + d, w - 2 * d, h - 2 * d, Math.max(radio - d, 0)); };
  g.save();
  if (enc) encDeshacer(g, x, limitar((t - x.ini) / (x.fin - x.ini), 0, 1), c.width, c.height);       // no se mueve con la imagen
  camino(0); g.clip();
  const k = Math.max(w / marco.w, h / marco.h), sw = w / k, sh = h / k;          // llena la forma, recortando lo que sobre
  g.drawImage(im, marco.x + (marco.w - sw) / 2, marco.y + (marco.h - sh) / 2, sw, sh, px, py, w, h);
  g.restore();
  if (!borde) return;
  g.save();
  if (enc) encDeshacer(g, x, limitar((t - x.ini) / (x.fin - x.ini), 0, 1), c.width, c.height);
  camino(borde / 2); g.lineWidth = borde; g.strokeStyle = "#fff"; g.stroke();
  g.restore();
}

/** La imagen del recuadro con el color de todo el montaje, que también le toca (no la viñeta ni el grano, que son del cuadro). */
function recTenida(x) {
  const { im, id } = REC.foto, mont = corMontaje(x);
  if (!mont || !tieneColor(mont)) return im;
  const tabla = corTabla("tablaMontaje", mont, null), clave = `${id}|${COR.tablaMontaje.clave}`;
  if (REC.tenida.clave !== clave) {
    const c = document.createElement("canvas"), w = c.width = im.naturalWidth, h = c.height = im.naturalHeight, g = c.getContext("2d", { willReadFrequently: true });
    g.drawImage(im, 0, 0);
    const px = g.getImageData(0, 0, w, h);
    corregirImagen(px.data, w, { x: 0, y: 0, w, h, esquina: 1 }, {}, tabla, () => {});
    g.putImageData(px, 0, 0);
    REC.tenida = { clave, im: c };
  }
  return REC.tenida.im;
}

function recPedir(id, m) {
  clearTimeout(REC.espera);
  if (REC.pidiendo === id) return;
  REC.espera = setTimeout(async () => {
    REC.pidiendo = id;
    await recTraerArchivos();                                    // si es una foto se sabe por la lista
    const e = recArchivo(m.archivo), foto = !!e && e.tipo === "foto";
    const { status, d } = await pedirSeguro("POST", "/api/fotograma", foto ? { archivo: m.archivo } : m);
    const im = status === 200 ? await recImagen(d.imagen) : null;
    if (REC.pidiendo === id) REC.pidiendo = null;
    if (!im) return;
    const marco = foto ? { x: 0, y: 0, w: im.naturalWidth, h: im.naturalHeight } : marcoImagen(im.naturalWidth, im.naturalHeight, e && e.aspecto);
    REC.foto = { id, archivo: m.archivo, im, marco };
    corPedirPintado();
  }, REC.ESPERA_MS);
}

function recImagen(uri) {
  return new Promise(res => { const im = new Image(); im.onload = () => res(im); im.onerror = () => res(null); im.src = uri; });
}

// --- el inspector ------------------------------------------------------------------------------------------------------

/** Trae la lista de vídeos y fotos del proyecto; `otra_vez`: aunque ya esté (puede haber material nuevo). */
function recTraerArchivos(otra_vez = false) {
  if (REC.archivos && !otra_vez) return Promise.resolve();
  if (!REC.trayendo) {
    REC.trayendo = pedirSeguro("GET", "/api/archivos").then(({ status, d }) => {
      REC.trayendo = null;
      if (status === 200) REC.archivos = d.archivos || REC.archivos; else estadoLinea(errores(d, status).join(" · "), true);
    });
  }
  return REC.trayendo;
}

function recCuerpos(xs, cambios) { return [{ accion: "recuadro", refs: xs.map(refDe), cambios }]; }

/** Cambia el recuadro en memoria, para verlo al momento; devuelve cómo deshacerlo. */
function recLocal(xs, cambios) {
  const antes = xs.map(x => [x.toma.recuadro, x.toma.corregido]);
  for (const x of xs) {
    const r = { ...(x.toma.recuadro || {}), ...cambios };
    for (const k of Object.keys(r)) if (r[k] == null) delete r[k];
    x.toma.recuadro = r;
    x.toma.corregido = { normal: null, ligera: null, desde_s: 0, local: true };          // la copia que hubiera ya no vale
  }
  if (!L.jugando) pintarLinea();
  return () => {
    xs.forEach((x, i) => ["recuadro", "corregido"].forEach((k, j) => { if (antes[i][j] === undefined) delete x.toma[k]; else x.toma[k] = antes[i][j]; }));
    if (!L.jugando) pintarLinea();
  };
}

function recGuardar(xs, refs, cambios) {
  const restaurar = recLocal(xs, cambios), mal = () => { restaurar(); pintarInspector(); };
  return insEditarGrupos(recCuerpos(xs, cambios), refs).then(ok => { if (!ok) mal(); return ok; }, mal);
}

/** Pone `archivo` desde `entrada_s` en el clip `x`. */
function recPoner(x, archivo, entrada_s = 0) {
  REC.buscando = null;
  corVer([x]);
  return recGuardar([x], [refDe(x)], { archivo, entrada_s: entrada_s || null });
}

/** «Imagen dentro de imagen», para un clip; de varios elegidos, solo el aspecto, si todos lo llevan. */
function recSecciones(xs, refs) {
  const uno = xs.length === 1, x = xs[0];
  if (xs.some(y => y.tipo === "foto") || (!uno && !xs.every(recDe))) return [];
  const hijos = [];
  if (uno) {
    const r = recDe(x);
    const nombre = r ? ins("span", "ins-valor", nombreSinExt(r.archivo)) : null;
    if (nombre) nombre.title = r.archivo;
    const abierto = REC.buscando === refDe(x);
    const b = insBoton(abierto ? "Cerrar la lista" : r ? "Cambiar" : "Elegir un vídeo o una foto", () => { REC.buscando = abierto ? null : refDe(x); pintarInspector(); },
      { titulo: "Pone otro vídeo u otra foto en pequeño sobre este clip. También puedes hacerlo desde Material, con «Poner encima»" });
    hijos.push(r ? insFila("Se ve", nombre, b) : b);
    if (abierto) hijos.push(recBuscador(x));
  }
  if (xs.every(recDe)) hijos.push(...recAspecto(xs, refs, uno));
  return [insSubseccion("recuadro", "Imagen dentro de imagen", ...hijos)];
}

/** La lista de lo que se puede poner, con un cuadro para buscar por nombre, día o descripción. */
function recBuscador(x) {
  const caja = ins("div", "rec-buscador"), q = ins("input"), lista = ins("div", "rec-lista");
  q.type = "search"; q.placeholder = "Buscar"; q.setAttribute("aria-label", "Buscar un vídeo o una foto");
  const pintar = () => {
    const todos = (REC.archivos || []).filter(a => a.tipo === "foto" || a.proxy), palabras = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    const valen = todos.filter(a => { const s = `${a.archivo} ${a.dia || ""} ${a.descripcion}`.toLowerCase(); return palabras.every(p => s.includes(p)); });
    lista.textContent = "";
    for (const a of valen.slice(0, REC.MAX_LISTA)) {
      const b = ins("button", "rec-ficha"); b.type = "button"; b.title = a.descripcion || a.archivo;
      b.append(ins("span", "rec-nombre", `${a.tipo === "foto" ? "Foto" : seg(a.duracion_s || 0)} · ${nombreSinExt(a.archivo)}`), ins("span", "rec-desc", a.descripcion || ""));
      b.addEventListener("click", () => recPoner(x, a.archivo));
      lista.append(b);
    }
    if (valen.length > REC.MAX_LISTA) lista.append(ins("p", "ins-ayuda", `Y ${valen.length - REC.MAX_LISTA} más.`));
    else if (!valen.length) lista.append(ins("p", "ins-ayuda", !REC.archivos ? "Cargando…" : "Nada."));
  };
  q.addEventListener("input", pintar);
  caja.append(q, lista);
  pintar();
  recTraerArchivos(true).then(pintar);
  return caja;
}

function recAspecto(xs, refs, uno) {
  const de = (k, defecto) => x => { const v = recDe(x)[k]; return v == null ? defecto : v; }, r = recDe(xs[0]), filas = [];
  const sel = (etq, ops, campo, defecto, ayuda, valorDe = v => v) => {
    const s = insSelectComun(ops, insComun(xs, x => String(de(campo, defecto)(x))), v => recGuardar(xs, refs, { [campo]: valorDe(v) }));
    s.title = ayuda; s.setAttribute("aria-label", etq);
    filas.push(insFila(etq, s));
  };
  const rango = (etq, campo, op) => {
    const cambios = v => ({ [campo]: op.valorDe ? op.valorDe(v) : v });
    const [i, t] = insRango(`recuadro_${campo}`, { ...op, refs, cuerpo: v => recCuerpos(xs, cambios(v)), local: v => recLocal(xs, cambios(v)) });
    i.title = op.ayuda; i.setAttribute("aria-label", etq);
    filas.push(insFila(etq, i, t));
  };
  const e = recArchivo(r.archivo), video = !e || e.tipo !== "foto";
  if (uno && video && e && e.duracion_s > 1) {
    rango("Empieza en", "entrada_s", { min: 0, max: Math.floor((e.duracion_s - REC.DURA_MIN) * 10) / 10, paso: 0.1, texto: txtSegundos, valor: r.entrada_s || 0, valorDe: v => v || null,
      ayuda: "Desde qué segundo de ese vídeo se enseña" });
  }
  sel("Sitio", TXT_POSICIONES, "posicion", REC.POSICION, "En qué parte de la imagen va");
  sel("Forma", [["entera", "Como es"], ["cuadrada", "Cuadrada"], ["circulo", "Círculo"]], "forma", "entera", "Cuadrada y círculo recortan los lados");
  sel("Borde", [["true", "Blanco"], ["false", "Sin borde"]], "borde", true, "Una línea fina que lo separa de la imagen", v => v === "true");
  rango("Tamaño", "tam", { min: 10, max: 60, paso: 1, texto: textoPorcentaje, valor: r.tam || REC.TAM, varios: insComun(xs, de("tam", REC.TAM)) === undefined, ayuda: "Lo que ocupa del cuadro" });
  if (uno) {
    const dur = Math.round((xs[0].fin - xs[0].ini) * 10) / 10, [a, b] = recVentana(r, dur);
    if (dur > REC.DURA_MIN) {
      rango("Aparece a los", "desde_s", { min: 0, max: Math.round((dur - REC.DURA_MIN) * 10) / 10, paso: 0.1, texto: txtSegundos, valor: a, valorDe: v => v || null,
        ayuda: "Segundos desde que empieza el clip" });
      rango("Dura", "dura_s", { min: REC.DURA_MIN, max: dur, paso: 0.1, texto: v => v >= dur - 0.05 ? "Todo" : txtSegundos(v), valor: r.dura_s ? b - a : dur,
        valorDe: v => v >= dur - 0.05 ? null : v, ayuda: "Cuánto tiempo se queda: a tope, hasta el final del clip" });
    }
  }
  filas.push(insBoton("Quitar el recuadro", () => insEditarGrupos([{ accion: "recuadro", refs: xs.map(refDe), quitar: true }], refs)));
  if (!REC.archivos) recTraerArchivos().then(() => { if (REC.archivos) pintarInspector(); });
  return filas;
}

// --- el cajón de Material ------------------------------------------------------------------------------------------------

/** «Poner encima»: el fragmento que se está viendo, en pequeño sobre el clip elegido en la Línea. */
function recDesdeMaterial() {
  const e = estadoFragmento(), xs = itemsSeleccionados();
  if (!e || !e.dur) return;
  if (xs.length !== 1 || xs[0].tipo === "foto") { estadoLinea("Elige en la línea el clip sobre el que va el recuadro", true); return; }
  recPoner(xs[0], e.v.archivo, Math.round(e.entrada * 1000) / 1000);
}
if ($("#frag-encima")) $("#frag-encima").addEventListener("click", recDesdeMaterial);
