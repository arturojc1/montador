// La voz en off en la Línea: cómo suena al reproducir, su bloque en la pista de voces, y grabarla y ajustarla en el inspector. La graba
// el motor (narracion.py) con el micrófono del sistema mientras la línea se reproduce. Va después de textos.js y usa sus globales.
//
// Fluidez: suena una copia ligera que ya lleva la limpieza y la sonoridad del montaje, en un <audio> propio que se prepara unos
// segundos antes. Por fotograma solo se mira cuál toca; el volumen se toca si cambia.
"use strict";

const NAR = {
  lista: [], de: null,            // las voces en off de la línea ({a, b, x, n, src}), y los `items` de los que salieron
  grabando: null,                 // {fase: "preparando" | "cuenta" | "grabando" | "guardando", ref, x, t0, entrada_s, ...}
  oir: false,                     // al grabar, oír el montaje (con auriculares)
  bucle: 0, voz: null,
  DURA_MIN: 0.3, FUNDIDO_S: 0.05, ANTES_S: 4, SILENCIO_S: 0.5, COLA_S: 0.25, REPOSO_S: 0.6, parada: null, DERIVA: 0.2, MAX_FICHERO: 45 * 1024 * 1024,
};

// --- cómo suena --------------------------------------------------------------------------------------------------------------

function narDe(x) { return (x && insDe(x).narracion) || null; }

/** Las voces en off de la línea, por orden; cada una se corta al acabar su segmento (como narracion.tramos). */
function narLista() {
  if (NAR.de === L.items && !NAR.sucia) return NAR.lista;
  NAR.de = L.items; NAR.sucia = false;
  NAR.lista = [];
  for (const x of L.items) {
    const n = narDe(x);
    if (!n) continue;
    const a = x.ini + (n.desde_s || 0), b = Math.min(a + n.dura_s, x.seg.inicio_s + x.seg.duracion_s);
    if (b - a >= NAR.DURA_MIN) NAR.lista.push({ a, b, x, n, src: insDe(x).narracion_audio ? url(insDe(x).narracion_audio) : null });
  }
  return NAR.lista;
}

/** La que suena en `t` (la que empezó la última, si se pisan), o null. */
function narEn(t) {
  let v = null;
  for (const y of narLista()) { if (y.a > t) break; if (t < y.b) v = y; }
  return v;
}

/** Cuánto deja la música (1: nada) la voz en off de `t`. Lo usa pintarMusicaLinea. */
function narBajada(t) {
  if (NAR.grabando) return 1;
  const v = narLista().length ? narEn(t) : null;
  if (!v) return 1;
  const db = v.n.duck_db == null ? -14 : v.n.duck_db;
  return db ? Math.pow(10, db / 20) : 1;
}

/** Lo llama `pintarLinea` en cada fotograma. Devuelve el nivel de la voz en off, para el medidor. */
function narAlPintar(t) {
  const a = $("#lin-narracion"), lista = narLista();
  if (!a || (!lista.length && a.paused)) return 0;
  const suena = NAR.grabando ? null : narEn(t);
  // en marcha un poco antes y un poco después, en silencio: encender o parar un audio justo en un corte retrasa la imagen que entra
  const v = suena || NAR.grabando || !L.jugando ? suena : lista.find(y => t >= y.a - NAR.SILENCIO_S && t < y.a) || lista.find(y => t >= y.b && t < y.b + NAR.COLA_S);
  if (!v || !v.src) {
    if (!a.paused) { a.pause(); NAR.parada = t; }
    // la siguiente, preparada en su entrada; no recién parada: buscar mientras se para deja la página unos 200 ms sin pintar (medido)
    const sig = L.jugando && !(Math.abs(t - NAR.parada) < NAR.REPOSO_S) && lista.find(y => y.a > t && y.a - t < NAR.ANTES_S && y.src);
    if (sig) narCargar(a, sig, Math.max(0, narPunto(sig, sig.a - NAR.SILENCIO_S)));
    return 0;
  }
  const desde = narPunto(v, t);
  narCargar(a, v, desde);
  const acabado = a.ended && desde > a.duration - 0.05;        // ya no queda grabación (si se vuelve atrás, sí)
  if (!acabado && a.readyState >= 1 && !a.seeking && Math.abs(a.currentTime - desde) > (L.jugando ? NAR.DERIVA : 0.05)) a.currentTime = desde;
  const sil = L.pistas.a1.silencio;
  if (a.muted !== sil) a.muted = sil;
  const f = Math.min(1, (t - v.a) / NAR.FUNDIDO_S, (v.b - t) / NAR.FUNDIDO_S), vol = limitar(gananciaDb(v.n.volumen_db || 0) * Math.max(f, 0), 0, 1);
  if (Math.abs(a.volume - vol) > 0.004) a.volume = vol;
  if (L.jugando && a.paused && !acabado && !L.arranque) a.play().catch(() => {});
  if (!L.jugando && !a.paused) a.pause();
  return sil ? 0 : vol;
}

/** El segundo de la copia que toca en `t`: lleva delante SILENCIO_S (narracion.py). */
function narPunto(v, t) { return NAR.SILENCIO_S + (v.n.entrada_s || 0) + t - v.a; }

function narCargar(a, v, desde) {
  if (a.dataset.src === v.src) { if (a.paused && a.readyState >= 1 && !a.seeking && Math.abs(a.currentTime - desde) > 0.05) a.currentTime = desde; return; }
  a.dataset.src = v.src; a.src = v.src;
  a.onloadedmetadata = () => { a.currentTime = desde; };
}

/** Los bloques de la pista de voces. */
function narPista(pista) {
  for (const v of narLista()) {
    const b = bloque("tl-voz tl-narracion", v.a, v.b, `Voz en off: ${nombreSinExt(v.n.archivo)} · ${seg(v.b - v.a, 1)}`
      + (v.b - v.a < v.n.dura_s - 0.05 ? `\nSe corta: el segmento se acaba ${seg(v.n.dura_s - (v.b - v.a), 1)} antes` : "") + (v.src ? "" : "\nNo se encuentra la grabación"));
    etiqueta(b, nombreSinExt(v.n.archivo));
    b.addEventListener("click", ev => { ev.stopPropagation(); L.seleccion = new Set([v.x.clave]); pintarSeleccion(); });
    pista.append(b);
  }
}

/** Los rangos en los que baja la música de `s`, para dibujar su onda. */
function narOndas(s) {
  return narLista().filter(v => v.x.seg === s).map(v => [v.a - s.inicio_s - s.apertura_s, v.b - s.inicio_s - s.apertura_s,
    Math.min(1, Math.pow(10, (v.n.duck_db == null ? -14 : v.n.duck_db) / 20) * 2.2)]);
}

// --- cambiarla ------------------------------------------------------------------------------------------------------------------

function narCuerpos(x, resto) { return insCuerpos([x], refs => ({ accion: "narracion", refs, ...resto }), (sid, archivos) => ({ accion: "foto_narracion", sid, archivos, ...resto })); }

function narLocal(x, cambios) {
  const d = insDe(x), antes = d.narracion, n = { ...antes, ...cambios };
  for (const k of Object.keys(n)) if (n[k] == null) delete n[k];
  d.narracion = n; NAR.sucia = true;
  return () => { d.narracion = antes; NAR.sucia = true; };
}

function narSecciones(xs, refs) {
  if (xs.length !== 1) return [];
  const x = xs[0], n = narDe(x), hijos = [], g = NAR.grabando;
  if (g) hijos.push(...narPanelGrabando(g));
  else {
    if (n) hijos.push(...narAjustes(x, n, refs));
    const fichero = ins("input"); fichero.type = "file"; fichero.accept = "audio/*,.wav,.mp3,.m4a,.ogg,.opus,.flac"; fichero.hidden = true;
    fichero.addEventListener("change", () => { const f = fichero.files && fichero.files[0]; if (f) narFichero(x, f); });
    const botones = ins("div", "ins-botones");
    botones.append(insBoton(n ? "Grabar otra" : "Grabar", () => narGrabar(x), { titulo: "Graba el micrófono mientras se reproduce la línea desde el cabezal" }),
      insBoton(n ? "Poner otro audio…" : "Añadir un audio…", () => fichero.click(), { titulo: "Pone un audio que ya tengas. Se copia en la carpeta del proyecto" }));
    if (n) botones.append(insBoton("Quitar", () => insEditarGrupos(narCuerpos(x, { quitar: true }), refs), { titulo: "La quita del montaje. La grabación se queda en la carpeta del proyecto" }));
    const oir = ins("input"); oir.type = "checkbox"; oir.checked = NAR.oir;
    oir.addEventListener("change", () => { NAR.oir = oir.checked; });
    const l = ins("label", "casilla"); l.append(oir);
    const f = insFila("Oír el montaje", l);
    f.title = "Mientras se graba. Solo con auriculares: si no, la música se cuela en la grabación";
    hijos.push(botones, fichero, f);
    if (!n) hijos.push(ins("p", "ins-ayuda", "Pon el cabezal donde quieras empezar a hablar y pulsa Grabar: hay una cuenta atrás de tres segundos. La voz va con este clip y puede seguir sobre los siguientes."));
  }
  return [insSubseccion("narracion", "Voz en off", ...hijos)];
}

function narAjustes(x, n, refs) {
  const filas = [], nombre = ins("span", "ins-valor", nombreSinExt(n.archivo)), v = narLista().find(y => y.x === x), d = insDe(x);
  nombre.title = n.archivo;
  filas.push(insFila("Suena", nombre));
  if (d.narracion_audio === null) filas.push(ins("p", "ins-ayuda", "No se encuentra la grabación en la carpeta «narraciones» del proyecto."));
  const rango = (etq, campo, op) => {
    const cambios = op.hacer || (w => ({ [campo]: op.valorDe ? op.valorDe(w) : w }));
    const [i, t] = insRango(`narracion_${campo}`, { ...op, refs, cuerpo: w => narCuerpos(x, { cambios: cambios(w) }), local: w => { const r = narLocal(x, cambios(w)); if (!L.jugando) pintarPista(); return r; } });
    i.title = op.ayuda; i.setAttribute("aria-label", etq);
    filas.push(insFila(etq, i, t));
  };
  const largo = Math.max(x.fin - x.ini, n.desde_s || 0);
  rango("Empieza a los", "desde_s", { min: 0, max: Math.ceil(largo * 10) / 10, paso: 0.1, texto: txtSegundos, valor: n.desde_s || 0, valorDe: w => w || null, ayuda: "Segundos desde que empieza el clip" });
  const fin = (n.entrada_s || 0) + n.dura_s;
  rango("Quitar del principio", "entrada_s", { min: 0, max: Math.max(0.1, Math.floor((fin - 0.5) * 10) / 10), paso: 0.1, texto: txtSegundos, valor: n.entrada_s || 0,
    hacer: w => ({ entrada_s: w || null, dura_s: Math.round((fin - w) * 1000) / 1000 }), ayuda: "Desde qué segundo de la grabación se oye; el final no se mueve" });
  rango("Dura", "dura_s", { min: 0.5, max: Math.max(1, Math.ceil(((d.narracion_largo_s || fin) - (n.entrada_s || 0)) * 10) / 10), paso: 0.1, texto: txtSegundos, valor: n.dura_s, ayuda: "Cuánto se oye, para cortar el final" });
  rango("Volumen", "volumen_db", { min: -30, max: 0, paso: 1, texto: w => w <= -30 ? "Silencio" : `${String(w).replace("-", "−")} dB`, valor: n.volumen_db || 0, valorDe: w => w || null,
    ayuda: "Sin tocar, suena como las voces de los clips" });
  const duck = insSelect([[-14, "Normal"], [-20, "Más baja"], [0, "Sin bajar"]], n.duck_db == null ? -14 : n.duck_db, w => narPoner(x, { duck_db: Number(w) }));
  duck.title = "Cuánto baja la música mientras se oye"; duck.setAttribute("aria-label", "Música bajo la voz en off");
  filas.push(insFila("Música", duck));
  const lim = ins("input"); lim.type = "checkbox"; lim.checked = !!n.limpiar;
  lim.addEventListener("change", () => narPoner(x, { limpiar: lim.checked }));
  const l = ins("label", "casilla"); l.append(lim);
  const f = insFila("Limpiar la voz", l); f.title = "Quita ruido de fondo y golpes, suaviza las eses e iguala lo flojo y lo fuerte";
  filas.push(f);
  if (v && v.b - v.a < n.dura_s - 0.05) filas.push(ins("p", "ins-ayuda", `Se corta ${txtSegundos(Math.round((n.dura_s - (v.b - v.a)) * 10) / 10)} antes de acabar, porque ahí termina el segmento.`));
  return filas;
}

function narPoner(x, cambios) {
  const restaurar = narDe(x) ? narLocal(x, cambios) : () => {}, mal = () => { restaurar(); pintarInspector(); };
  return insEditarGrupos(narCuerpos(x, { cambios }), [refDe(x)]).then(ok => { if (!ok) mal(); return ok; }, mal);
}

/** Dónde empieza en el clip `x` una voz puesta ahora: en el cabezal si está en el clip; si no, al principio. */
function narDesde(x, t) { return t >= x.ini && t < x.fin ? Math.round((t - x.ini) * 1000) / 1000 : 0; }

async function narFichero(x, f) {
  if (f.size > NAR.MAX_FICHERO) { estadoLinea(`${f.name} es demasiado grande: como mucho, ${Math.round(NAR.MAX_FICHERO / 1048576)} MB.`, true); return; }
  estadoLinea(`Añadiendo ${f.name}…`);
  const datos = await new Promise((bien, mal) => { const l = new FileReader(); l.onload = () => bien(String(l.result).split(",")[1] || ""); l.onerror = mal; l.readAsDataURL(f); });
  const { status, d } = await pedirSeguro("POST", "/api/narracion_anadir", { nombre: f.name, datos });
  if (status !== 200) { estadoLinea(`${f.name}: ${errores(d, status).join(" · ")}`, true); return; }
  estadoLinea("");
  return narPoner(x, { archivo: d.archivo, ...(narDe(x) ? {} : { desde_s: narDesde(x, tiempoLinea()) || null }) });
}

// --- grabar ------------------------------------------------------------------------------------------------------------------------

function narEspera(ms) { return new Promise(r => setTimeout(r, ms)); }

/** Prepara el micrófono, cuenta tres y reproduce la línea desde el cabezal mientras graba. */
async function narGrabar(x) {
  if (NAR.grabando) return;
  if (L.jugando) pausarLinea();
  await insVaciar();
  let t0 = tiempoLinea();
  if (t0 < x.ini || t0 >= x.fin - 0.05) { t0 = x.ini; buscarLinea(t0); }
  const g = NAR.grabando = { fase: "preparando", x, ref: refDe(x), t0, pistas: null };
  pintarInspector();
  const r = await pedirSeguro("POST", "/api/grabar", { accion: "empezar" });
  const recibido = performance.now();
  if (NAR.grabando !== g) { if (r.status === 200) pedirSeguro("POST", "/api/grabar", { accion: "cancelar" }); return; }
  if (r.status !== 200) { NAR.grabando = null; estadoLinea(errores(r.d, r.status).join(" · "), true); pintarInspector(); return; }
  g.fase = "cuenta";
  for (g.cuenta = 3; g.cuenta > 0; g.cuenta--) {
    pintarInspector();
    await narEspera(1000);
    if (NAR.grabando !== g) return;
  }
  g.fase = "grabando"; g.bucle = L.bucle; L.bucle = false;                 // que no vuelva atrás a media frase
  if (!NAR.oir) { g.pistas = [L.pistas.a1.silencio, L.pistas.a2.silencio]; L.pistas.a1.silencio = L.pistas.a2.silencio = true; }
  reproducirLinea();
  // la imagen no arranca hasta que la música suena de verdad: ahí empieza la voz que vale
  while (NAR.grabando === g && L.jugando && L.arranque) await narEspera(5);
  if (NAR.grabando !== g) return;
  g.inicio = performance.now() - (tiempoLinea() - t0) * 1000;
  g.entrada_s = r.d.grabado_s + (g.inicio - recibido) / 1000;
  pintarInspector();
  narMedir(g);
}

/** El nivel del micrófono y el tiempo que va; al pararse la línea (o acabarse), se acaba de grabar. */
async function narMedir(g) {
  while (NAR.grabando === g && g.fase === "grabando") {
    if (!L.jugando) { narParar(); return; }
    const r = await pedirSeguro("POST", "/api/grabar", { accion: "nivel" });
    if (NAR.grabando !== g || g.fase !== "grabando") return;
    if (r.status === 200 && r.d.parada) { narParar(); return; }
    if (r.status === 200) narPintarNivel(r.d.pico);
    await narEspera(150);
  }
}

function narPintarNivel(pico) {
  const b = $("#nar-nivel"), t = $("#nar-tiempo"), g = NAR.grabando;
  // de −50 a 0 dB, a lo ancho
  if (b) b.style.transform = `scaleX(${limitar(1 + 20 * Math.log10(Math.max(pico, 1e-5)) / 50, 0, 1).toFixed(3)})`;
  if (t && g) t.textContent = seg(tiempoLinea() - g.t0, 1);
}

function narPanelGrabando(g) {
  const est = ins("div", "ins-fila nar-estado"), botones = ins("div", "ins-botones");
  if (g.fase === "grabando") {
    const caja = ins("div", "nar-medidor"), nivel = ins("div", "nar-nivel"), t = ins("span", "ins-valor", "0,0 s");
    nivel.id = "nar-nivel"; t.id = "nar-tiempo"; caja.append(nivel); caja.title = "El nivel del micrófono";
    est.append(ins("span", "nar-punto"), ins("span", "", "Grabando"), caja, t);
    botones.append(insBoton("Terminar", narParar, { titulo: "Guarda lo grabado y lo pone en su sitio. También al pausar la línea", activo: true }));
  } else est.append(ins("span", "", g.fase === "cuenta" ? `Empieza en ${g.cuenta}…` : g.fase === "guardando" ? "Guardando…" : "Preparando el micrófono…"));
  if (g.fase !== "guardando") botones.append(insBoton("Cancelar", narCancelar, { titulo: "Tira lo grabado" }));
  return [est, botones];
}

function narSoltar(g) {
  if (g.pistas) { [L.pistas.a1.silencio, L.pistas.a2.silencio] = g.pistas; g.pistas = null; }
  if (g.bucle) L.bucle = true;
  if (L.jugando) pausarLinea();
}

async function narParar() {
  const g = NAR.grabando;
  if (!g || g.fase !== "grabando") return;
  const dura = tiempoLinea() - g.t0;
  g.fase = "guardando";
  narSoltar(g);
  pintarInspector();
  const r = await pedirSeguro("POST", "/api/grabar", { accion: "parar" });
  NAR.grabando = null;
  if (r.status !== 200) { estadoLinea(errores(r.d, r.status).join(" · "), true); pintarInspector(); return; }
  const x = L.items.find(y => refDe(y) === g.ref);
  if (!x) { estadoLinea(`El clip ya no está; la grabación se ha quedado en narraciones/${r.d.archivo}`, true); pintarInspector(); return; }
  const n3 = v => Math.round(v * 1000) / 1000, entrada = Math.min(Math.max(g.entrada_s || 0, 0), Math.max(r.d.dura_s - NAR.DURA_MIN, 0));
  const ok = await narPoner(x, { archivo: r.d.archivo, desde_s: narDesde(x, g.t0) || null, entrada_s: n3(entrada) || null, dura_s: n3(Math.max(NAR.DURA_MIN, Math.min(dura, r.d.dura_s - entrada))) });
  if (ok) {
    buscarLinea(g.t0);
    if (r.d.floja) estadoLinea("Casi no se oye nada en la grabación: mira que el micrófono elegido en el sistema sea el bueno y que no esté silenciado.", true);
  }
}

function narCancelar() {
  const g = NAR.grabando;
  if (!g || g.fase === "guardando") return;
  NAR.grabando = null;
  narSoltar(g);
  if (g.fase !== "preparando") pedirSeguro("POST", "/api/grabar", { accion: "cancelar" });
  pintarInspector();
}

// en `window`: antes que el Esc de la Línea, que quita la selección y también escucha en la captura del documento
window.addEventListener("keydown", ev => { if (ev.key === "Escape" && NAR.grabando) { ev.preventDefault(); ev.stopPropagation(); narCancelar(); } }, true);
window.addEventListener("pagehide", () => { if (NAR.grabando) narCancelar(); });
