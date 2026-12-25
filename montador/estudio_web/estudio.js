// Estudio del montador: página del servidor montador/estudio.py. Sin librerías.
// Cuatro pestañas sobre la API del estudio:
//   Escenas  el selector de Suiza '26 por segmento `clips` (barra con zoom, contador, anclas y guardado);
//   Frases   las frases destacadas del segmento: escuchar, elegir, descartar, ajustar los límites y llevar a escena;
//   Fotos    las fotos del segmento `fotos`: elegir, ordenar arrastrando y la «de cierre», con lo que cabe;
//   Música   canción y tramo de cada segmento sobre la forma de onda, con metrónomo (WebAudio) y el estribillo.
// Todo el texto de los datos se pone con textContent. Un solo reproductor activo en toda la página.
"use strict";

const CAMPOS = ["archivo", "entrada_s", "salida_s", "estado", "ancla", "voz", "origen", "comentario", "tras",
  "volumen_db", "volumen_puntos", "duck_db", "fundido_entrada_s", "fundido_salida_s",
  "sonido", "nivel_db", "zoom", "zoom_pct", "fundido_img_entrada_s", "fundido_img_salida_s", "encadenado_s", "transicion", "color", "encuadre", "audio", "optica", "velocidad", "rampa", "lenta", "recuadro", "titulo", "narracion", "marcadores"];     // lo que guarda el autoguardado de Escenas: lo que no esté aquí se borraría
const RETARDO_VISTA = 350;   // ms tras el último cambio antes de pedir /vista
const EPS = 0.005;
const MARGEN_2C = 0.05;      // s de holgura al dimensionar n compases (como elecciones.MARGEN_2C)
const LEAD_VOZ = 0.25, COLA_VOZ = 0.25;
const PESTANAS = ["escenas", "frases", "fotos", "musica", "linea"];
const AVISO_ENCARGO = "Espera a que acabe el encargo de Claude para cambiar de pestaña";
const NOMBRE_PESTANA = { escenas: "Escenas", frases: "Frases", fotos: "Fotos", musica: "Música", linea: "Línea de tiempo" };

const $ = (sel, raiz = document) => raiz.querySelector(sel);
const $$ = (sel, raiz = document) => Array.from(raiz.querySelectorAll(sel));

const st = {
  proyecto: null,        // GET /api/proyecto
  recientes: [],         // en la app: [{ruta, nombre}] de los ajustes, para la pantalla de inicio
  pestana: null,
  seg: { clips: null, fotos: null, todos: null },   // segmento elegido por clase de pestaña
  seqNav: 0,             // cada navegación invalida las cargas de la anterior
  activo: null,          // el reproductor activo: {parar(), tz?, ...}
  sigId: 1,
  esc: {                 // Escenas
    sid: null, datos: null, trozos: [], catalogo: null, sucio: false, seqVista: 0, seqCarga: 0,
    guardando: false, timerVista: null, ediciones: 0,
  },
  fra: { sid: null, datos: null, frases: [], seqCarga: 0, guardando: new Set() },
  fot: { sid: null, datos: null, fotos: [], final: null, cpf: 2, sucio: false, seqCarga: 0, guardando: false,
         arrastre: null, ediciones: 0 },
  mus: { sid: null, datos: null, cancion: null, ini: null, fin: null, saltos: [], midiendo: false, sucio: false, seqCarga: 0, guardando: false,
         ediciones: 0,
         seqAudio: 0, buffers: new Map(), ctx: null, gesto: null, cabezal: null, hover: null },
};

// --- tema (claro / oscuro / sistema) --------------------------------------------------------------------------------

const MEDIA_OSCURO = "(prefers-color-scheme: dark)";
const TEMA = { modo: "sistema", escuchando: false };

function temaDelSistema() {
  try { return window.matchMedia(MEDIA_OSCURO).matches ? "oscuro" : "claro"; } catch (e) { return "claro"; }
}

/** Pone el tema («sistema» sigue el del sistema y lo acompaña al cambiar), lo recuerda y avisa con `tema-cambiado`. */
function aplicarTema(tema) {
  TEMA.modo = tema === "claro" || tema === "oscuro" ? tema : "sistema";
  document.documentElement.dataset.tema = TEMA.modo === "sistema" ? temaDelSistema() : TEMA.modo;
  try { localStorage.setItem("estudio.tema", TEMA.modo); } catch (e) { /* sin almacenamiento */ }
  if (!TEMA.escuchando) {
    TEMA.escuchando = true;
    try {
      window.matchMedia(MEDIA_OSCURO).addEventListener("change", () => { if (TEMA.modo === "sistema") aplicarTema("sistema"); });
    } catch (e) { /* sin matchMedia */ }
  }
  if (typeof CustomEvent === "function") document.dispatchEvent(new CustomEvent("tema-cambiado", { detail: TEMA.modo }));
}

// --- formato -------------------------------------------------------------------------------------------------------

function num(x, dec = 1) { return Number(x).toFixed(dec).replace(".", ","); }
function seg(x, dec = 1) { return num(x, dec) + " s"; }
function hora(fecha) { return (fecha || "").slice(11, 19); }
function mmss(x) {
  const n = Math.round(x * 10), m = Math.floor(n / 600), s = (n - 600 * m) / 10;      // se redondea antes: 369,9999 es 6:10,0
  return `${m}:${s < 10 ? "0" : ""}${s.toFixed(1).replace(".", ",")}`;
}
/** Décimas enteras de segundo -> «m:ss» y la décima aparte (el contador de la Línea muestra los decimales en el acento). */
function relojLinea(t) {
  const n = Math.max(0, Math.floor(t * 10 + 1e-6)), ss = Math.floor(n / 10) % 60;
  return { cifras: `${Math.floor(n / 600)}:${ss < 10 ? "0" : ""}${ss}`, decima: n % 10 };
}
function redondear(x) { return Math.round(x * 1000) / 1000; }
function limitar(x, a, b) { return Math.min(Math.max(x, a), b); }
function plural(n, uno, varios) { return `${n} ${n === 1 ? uno : varios}`; }
function textoDia(d) { return d == null || d === "" ? "" : `Día ${d}`; }
/** Dentro de la app de escritorio (Tauri) no hay servidor HTTP: la API es `invoke("api")` y los medios van por montaje://. */
const EN_APP = !!(window.__TAURI__ && window.__TAURI__.core && typeof window.__TAURI__.core.invoke === "function");
/** Base de los medios en la app; `window.__MONTADOR_MEDIOS__` (plan B, servidor local) manda si existe, se lee en cada llamada. */
const BASE_MEDIOS = "montaje://localhost/";
/** «proxies/A B.mp4» -> «/proxies/A%20B.mp4» (en la app, «montaje://localhost/proxies/A%20B.mp4»): cada segmento codificado. */
function url(ruta) {
  const codificada = String(ruta).split("/").map(encodeURIComponent).join("/");
  return EN_APP ? (window.__MONTADOR_MEDIOS__ || BASE_MEDIOS) + codificada : "/" + codificada;
}
function ahora() {
  return new Date().toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
function lista(ul, mensajes) {
  ul.textContent = "";
  for (const m of mensajes) { const li = document.createElement("li"); li.textContent = m; ul.append(li); }
}

// --- red -----------------------------------------------------------------------------------------------------------

/** La tabla de la API al revés: (método, ruta HTTP) -> {op, args} de Api.llamar; null si la ruta no existe. */
function rutaAOp(metodo, ruta, cuerpo) {
  const [camino, consulta = ""] = String(ruta).split("?");
  const p = camino.split("/").map(decodeURIComponent);          // ["", "api", "segmento", sid, ...]
  const post = metodo === "POST", get = metodo === "GET";
  const c = cuerpo || {};
  const rev = c.rev_base !== undefined || c.forzar !== undefined ? { rev_base: c.rev_base, forzar: c.forzar } : {};   // `guardar` los lleva fuera de «cuerpo»
  if (p[0] !== "") return null;
  if (p[1] === "vistas" && p.length === 3 && get && /\.jpg$/.test(p[2])) return { op: "vista_foto", args: { fid: p[2].slice(0, -4) } };
  if (p[1] === "vistas" && p[2] === "mini" && p.length === 4 && get && /\.jpg$/.test(p[3])) return { op: "vista_mini", args: { fid: p[3].slice(0, -4) } };
  if (p[1] !== "api") return null;
  const [, , area, id, resto] = p;
  if (p.length === 3) {
    if (get && area === "proyecto") return { op: "proyecto", args: {} };
    if (get && area === "musica") return { op: "musica", args: {} };
    if (get && area === "linea") return { op: "linea", args: {} };
    if (get && area === "previa") return { op: "previa_al_dia", args: {} };
    if (get && area === "tiempos_render") return { op: "tiempos_render", args: {} };
    if (get && area === "estado") return { op: "estado", args: {} };
    if (get && area === "archivos") return { op: "archivos", args: {} };
    if (get && (area === "luts" || area === "aspectos" || area === "versiones")) return { op: area, args: {} };
    if (post && area === "editar") return { op: "editar", args: c };
    if (post && area === "deshacer") return { op: "deshacer", args: c };
    if (post && area === "rehacer") return { op: "rehacer", args: c };
    if (post && ["fotograma", "fotograma_guardar", "corregir", "mudas", "lut", "lut_anadir", "aspecto_guardar", "aspecto_quitar", "revelado", "revelar", "seguir", "titulo", "grabar", "narracion_anadir", "version"].includes(area)) return { op: area, args: c };
    if (get && area === "picos") {
      const audio = new URLSearchParams(consulta).get("audio");
      return audio == null ? null : { op: "picos", args: { audio } };
    }
    if (get && area === "material") {
      const sid = new URLSearchParams(consulta).get("sid");
      return sid == null ? null : { op: "material", args: { sid } };
    }
    if (get && area === "frases") {
      const segmento = new URLSearchParams(consulta).get("segmento");
      return segmento == null ? null : { op: "frases", args: { segmento } };
    }
  }
  if (p.length === 4 && id !== "") {
    if (get && area === "segmento") return { op: "segmento", args: { sid: id } };
    if (get && area === "catalogo") return { op: "catalogo", args: { sid: id } };
    if (get && area === "fotos") return { op: "fotos", args: { sid: id } };
    if (post && area === "segmento") return { op: "guardar", args: { sid: id, trozos: c.trozos, ...rev } };
    if (post && area === "frases") return { op: "frase", args: { fid: id, cuerpo: c } };
    if (post && area === "fotos") return { op: "guardar_fotos", args: { sid: id, cuerpo: c } };
    if (post && area === "musica" && id === "ajustar") return { op: "ajustar", args: { cuerpo: c } };
    if (post && area === "musica") return { op: "tramo", args: { sid: id, cuerpo: c } };
  }
  if (p.length === 5 && post && area === "segmento" && id !== "" && resto === "vista") return { op: "vista", args: { sid: id, trozos: c.trozos } };
  return null;
}

/** En la app: la generación del proyecto que dio `estado_app` al cargar la página. Va con cada llamada y Rust
 * rechaza (409) las de una página que se ha quedado atrás tras abrir otro proyecto o recargar. */
const APP = { generacion: null, cerrada: false };
const PROYECTO_CAMBIADO = "el proyecto ha cambiado: recarga";

/** Rust la llama antes de cambiar de proyecto, de montador o de recargar: la página ya no pide nada más. */
function cerrarPagina() {
  APP.cerrada = true;
  try { document.body.hidden = true; } catch (e) { /* sin DOM */ }
}

async function pedir(metodo, ruta, cuerpo) {
  if (EN_APP) {
    if (APP.cerrada) return { status: 409, d: { errores: [PROYECTO_CAMBIADO] } };
    const o = rutaAOp(metodo, ruta, cuerpo);
    if (!o) return { status: 404, d: { errores: ["ruta desconocida"] } };
    const r = await window.__TAURI__.core.invoke("api", { op: o.op, args: o.args, generacion: APP.generacion });
    return { status: r.estado, d: r.cuerpo };
  }
  const op = { method: metodo, headers: {} };
  if (cuerpo !== undefined) { op.headers["Content-Type"] = "application/json"; op.body = JSON.stringify(cuerpo); }
  const r = await fetch(ruta, op);
  let d = null;
  try { d = await r.json(); } catch (e) { d = { errores: [`respuesta no válida del servidor (${r.status})`] }; }
  return { status: r.status, d };
}

/** Como pedir, pero un fallo de red es un {status: 0, d: {errores}} en vez de una excepción. */
async function pedirSeguro(metodo, ruta, cuerpo) {
  try { return await pedir(metodo, ruta, cuerpo); }
  catch (e) { return { status: 0, d: { errores: ["sin conexión con el servidor"] } }; }
}

function errores(d, status) { return (d && d.errores && d.errores.length) ? d.errores : [`error ${status}`]; }

// --- rejilla de un tramo (pulsos relativos al inicio del tramo) ----------------------------------------------------

function tcDe(t) { return (t && t.tiempos_compas) || 4; }
function compasesDe(t) { return t && t.pulsos ? Math.floor((t.pulsos.length - 1) / tcDe(t)) : 0; }
function tCompasDe(t, k) { return t.pulsos[tcDe(t) * k]; }
/** Lo más que duran n compases seguidos en el tramo: un trozo de ese largo cuadra a n compases en cualquier sitio. */
function maxCompasesDe(t, n) {
  let m = 0;
  for (let k = 0; k + n <= compasesDe(t); k++) m = Math.max(m, tCompasDe(t, k + n) - tCompasDe(t, k));
  return m;
}
function minCompasesDe(t, n) {
  if (n > compasesDe(t)) return Infinity;
  let m = Infinity;
  for (let k = 0; k + n <= compasesDe(t); k++) m = Math.min(m, tCompasDe(t, k + n) - tCompasDe(t, k));
  return m;
}

// =================================================================================================================
// Navegación: pestañas, segmentos y cambios sin guardar
// =================================================================================================================

function clase(p) { return p === "fotos" ? "fotos" : p === "musica" || p === "linea" ? "todos" : "clips"; }
function segmentosDe(p) {
  const c = clase(p), segs = (st.proyecto && st.proyecto.segmentos) || [];
  return c === "todos" ? segs : segs.filter(s => s.tipo === c);
}

function sucia(p) {
  if (p === "escenas") return st.esc.sucio;
  if (p === "frases") return st.fra.frases.some(f => f._sucia || f._estadoPend !== undefined);   // un estado atascado (409) cuenta
  if (p === "fotos") return st.fot.sucio;
  if (p === "musica") return st.mus.sucio;
  return false;
}

// --- guardado automático ---------------------------------------------------------------------------------------------
// Cada pestaña tiene un temporizador (solo se reinicia con cada cambio) y a lo sumo un guardado en vuelo; si llega otro
// cambio con uno en vuelo, se guarda al acabar. Un guardado rechazado deja el cambio en pantalla y se reintenta con el
// siguiente cambio.
const RETARDO_GUARDADO = 400;
const AUTO = {};
const GUARDAR_DE = {};          // pestaña -> función que guarda (se rellena más abajo, con las funciones ya definidas)

function autoDe(p) { return AUTO[p] || (AUTO[p] = { timer: null, enVuelo: null, pendiente: false }); }

/** Guarda `pestana` a los 400 ms del último cambio, o ya mismo si `inmediato` (clics, soltar un recorte). */
function programarGuardado(pestana, inmediato = false) {
  const a = autoDe(pestana);
  clearTimeout(a.timer); a.timer = null;
  if (vistaDe(pestana) && vistaDe(pestana).conflicto) return;      // suspendido hasta que Arturo elija (cambiado fuera)
  if (inmediato) ejecutarGuardado(pestana);
  else a.timer = setTimeout(() => { a.timer = null; ejecutarGuardado(pestana); }, RETARDO_GUARDADO);
}

function ejecutarGuardado(pestana) {
  const a = autoDe(pestana), guardar = GUARDAR_DE[pestana];
  if (!guardar) return;
  if (vistaDe(pestana) && vistaDe(pestana).conflicto) return;
  if (a.enVuelo) { a.pendiente = true; return; }
  let pr;
  try { pr = Promise.resolve(guardar()); } catch (e) {
    pr = Promise.resolve();
    const el = $(`#${{ escenas: "esc", frases: "fra", fotos: "fot", musica: "mus" }[pestana]}-estado-guardado`);
    textoEstado(el, `No guardado: ${(e && e.message) || e}`);
  }
  a.enVuelo = pr.catch(() => {}).then(() => {
    a.enVuelo = null;
    if (a.pendiente) { a.pendiente = false; ejecutarGuardado(pestana); }
  });
}

/** Guarda ya lo que espera el temporizador y espera a que acaben los guardados en vuelo (también los pendientes). */
async function vaciarGuardados(pestana) {
  const a = autoDe(pestana);
  if (a.timer) programarGuardado(pestana, true);
  for (;;) {
    if (a.enVuelo) { await a.enVuelo; continue; }
    // las frases tienen además una cola por frase (estado y límites)
    const turnos = pestana === "frases" ? F.frases.map(f => f._turno).filter(Boolean) : [];
    if (!turnos.length) return;
    await Promise.all(turnos);
  }
}

/** El texto de estado de una pestaña; en rojo-oro (--frase-texto) si es «No guardado: …». */
function textoEstado(el, texto) {
  el.textContent = texto;
  el.classList.toggle("error", texto.startsWith("No guardado"));
}

// --- control de revisión ---------------------------------------------------------------------------------------------
// Cada pestaña guarda la `rev` que leyó (E.rev, F.rev, P.rev, M.rev) y la manda como `rev_base`; tras un 200 adopta la
// nueva. Si el servidor dice 409 `cambiado_fuera`, no se pierde nada local: se suspende el autoguardado de esa pestaña y
// su barra de estado ofrece «Recargar (perder mis cambios)» o «Guardar de todos modos» (reenvía con `forzar`).
const CAMBIADO_FUERA = "Ha cambiado fuera del estudio";
const ESTADO_DE = { escenas: "#esc-estado-guardado", frases: "#fra-estado-guardado", fotos: "#fot-estado-guardado", musica: "#mus-estado-guardado" };
const SONDEO_MS = 5000;

function vistaDe(p) { return p === "escenas" ? E : p === "frases" ? F : p === "fotos" ? P : p === "musica" ? M : null; }

const SIN_REV = "No guardado: recarga la pestaña";

/** `cuerpo` con la revisión que leyó la pestaña (y `forzar` si Arturo pidió «Guardar de todos modos»). Si la pestaña no
 *  conoce su `rev` (la lectura falló) y no se fuerza, -> null: guardar sin protección podría pisar cambios de fuera. */
function conRev(p, cuerpo) {
  const v = vistaDe(p), r = { ...cuerpo };
  if (!v.rev && !v.forzar) return null;
  if (v.rev) r.rev_base = v.rev;
  if (v.forzar) r.forzar = true;
  return r;
}

/** Una lectura nueva (la pestaña se recarga): se adopta su `rev` y se olvida un conflicto anterior. */
function adoptarRev(p, d) {
  const v = vistaDe(p);
  v.rev = (d && d.rev) || null; v.conflicto = false; v.forzar = false; v.soloRecargar = false;
  if (!EN_APP) $("#aviso-fuera").hidden = true;       // datos recién leídos: lo que avisó el sondeo ya no cuenta
}

/** La respuesta de un guardado: con 200 adopta la `rev` nueva; con 409 `cambiado_fuera` suspende la pestaña y -> true. */
function tratarRev(p, status, d) {
  const v = vistaDe(p);
  if (status === 409 && d && d.cambiado_fuera) {
    v.conflicto = true;
    const a = autoDe(p);
    clearTimeout(a.timer); a.timer = null; a.pendiente = false;
    pintarConflicto(p);
    return true;
  }
  if (status === 200 && d && d.rev) v.rev = d.rev;
  return false;
}

/** El estado de la pestaña: en conflicto, la barra con los dos botones manda sobre cualquier otro texto. */
function estadoPestana(p, texto) {
  if (vistaDe(p).conflicto) pintarConflicto(p);
  else textoEstado($(ESTADO_DE[p]), texto);
}

function pintarConflicto(p) {
  const el = $(ESTADO_DE[p]);
  el.textContent = `${CAMBIADO_FUERA} · `;
  el.classList.add("error");
  const recargar = document.createElement("button"), forzar = document.createElement("button");
  recargar.type = "button"; recargar.textContent = "Recargar (perder mis cambios)";
  forzar.type = "button"; forzar.textContent = "Guardar de todos modos";
  recargar.addEventListener("click", () => recargarTrasConflicto(p));
  forzar.addEventListener("click", () => guardarDeTodosModos(p));
  if (vistaDe(p).soloRecargar) el.append(recargar);       // lo que se perdió no es lo que guardaría «de todos modos»
  else el.append(recargar, forzar);
}

/** «Recargar (perder mis cambios)»: descarta lo local y vuelve a leer la pestaña. */
async function recargarTrasConflicto(p) {
  const v = vistaDe(p);
  v.conflicto = false; v.forzar = false;
  descartarCambios(p);
  limpiarSeleccion();
  $("#aviso-fuera").hidden = true;
  await irA(p, st.seg[clase(p)], { preguntar: false });
}

/** «Guardar de todos modos»: guarda lo de la pantalla con `forzar` (pisa lo que cambió fuera). */
async function guardarDeTodosModos(p) {
  const v = vistaDe(p);
  v.conflicto = false; v.forzar = true;
  textoEstado($(ESTADO_DE[p]), "Guardando…");
  try {
    programarGuardado(p, true);
    await vaciarGuardados(p);
  } finally {
    v.forzar = false;
    if (!v.conflicto) pintarPestanas();
  }
}

/** ¿Hay un guardado en vuelo o esperando su temporizador? (El sondeo no lo toma por un cambio de fuera.) */
function guardandoAhora(p) {
  const a = AUTO[p], v = vistaDe(p);
  const enviando = p === "frases" ? !!(F.guardando && F.guardando.size) : !!v.guardando;   // en Frases `guardando` es un Set
  return !!((a && (a.enVuelo || a.timer)) || enviando || v.marcando);
}

/** La rev que muestra la pestaña `p`, según `GET /api/estado` (o null si no se sabe). */
function revDeEstado(p, e) {
  if (!e || !e.ficheros) return null;
  if (p === "escenas") return E.sid ? e.ficheros[`estudio/${E.sid}.json`] : null;
  if (p === "fotos") return P.sid ? e.ficheros[`estudio/${P.sid}.json`] : null;
  if (p === "frases") return e.ficheros["frases.json"];
  if (p === "musica") return e.conjuntos ? e.conjuntos.musica : null;
  return null;
}

let sondeando = false;
/** Solo en el estudio web (en la app avisa el vigilante de Rust) y solo con la página visible: una petición barata
 * (`estado`: hashes de unos pocos JSON) cada SONDEO_MS. Si la rev de lo que muestra la pestaña cambió y no fue un
 * guardado propio, enseña la barra «cambiado fuera». */
async function sondearCambios() {
  if (EN_APP || sondeando || document.visibilityState !== "visible" || !st.proyecto) return;
  const p = st.pestana, v = vistaDe(p);
  if (!v || !v.rev || v.conflicto || !$("#aviso-fuera").hidden || guardandoAhora(p)) return;
  sondeando = true;
  try {
    const rev0 = v.rev;
    const { status, d } = await pedirSeguro("GET", "/api/estado");
    if (status !== 200 || st.pestana !== p || v.rev !== rev0 || guardandoAhora(p)) return;   // lo propio o ya viejo
    const actual = revDeEstado(p, d);
    if (actual && actual !== v.rev) $("#aviso-fuera").hidden = false;
    if (d && d.pila) refrescarPila(d.pila);          // ↶ ↷ al día tras ediciones por CLI
  } finally {
    sondeando = false;
  }
}

function pintarPestanas() {
  for (const b of $$(".pestanas button")) {
    const p = b.dataset.pestana;
    b.setAttribute("aria-selected", p === st.pestana ? "true" : "false");
    b.classList.toggle("sucio", sucia(p));
  }
  $(".seg-sel").hidden = st.pestana === "linea";   // la Línea tiene su propia lista de segmentos
}

function textoSegmento(s) {
  return [s.titulo || s.id, ...(!s.cancion ? ["sin canción"] : s.duracion_s == null ? ["sin tramo"] : [])].join(" · ");
}

function pintarSelectorSegmentos() {
  const sel = $("#segmento"), segs = segmentosDe(st.pestana), actual = st.seg[clase(st.pestana)];
  sel.textContent = "";
  if (!segs.length) {
    const o = document.createElement("option");
    o.value = ""; o.textContent = st.pestana === "fotos" ? "no hay segmentos de fotos" : "no hay segmentos de clips";
    sel.append(o); sel.disabled = true; return;
  }
  sel.disabled = false;
  for (const s of segs) {
    const o = document.createElement("option");
    o.value = s.id; o.textContent = textoSegmento(s);
    sel.append(o);
  }
  if (actual !== null) sel.value = actual;
}

async function cargarProyecto() {
  const { status, d } = await pedirSeguro("GET", "/api/proyecto");
  if (status !== 200) { lista($("#errores-globales"), ["No se pudo cargar el proyecto:"].concat(errores(d, status))); return false; }
  lista($("#errores-globales"), []);
  st.proyecto = d;
  $("#titulo-proyecto").textContent = d.titulo || "Estudio";
  document.title = `${d.titulo || "Proyecto"} · Estudio`;
  return true;
}

/** Pregunta `texto` en un cuadro de la app, con `si` en el botón de seguir. -> true si se acepta (Escape es que no). */
function consultar(texto, si) {
  const d = $("#consulta");
  if (!d || typeof d.showModal !== "function" || d.open) return Promise.resolve(confirm(texto));
  $("#consulta-texto").textContent = texto; $("#consulta-si").textContent = si;
  d.returnValue = "";
  d.onkeydown = ev => ev.stopPropagation();        // los atajos de la página, no mientras pregunta
  return new Promise(ok => {
    d.addEventListener("close", () => ok(d.returnValue === "si"), { once: true });
    d.showModal();
  });
}

/** ¿Se puede dejar la pestaña actual (o su segmento)? Primero acaba de guardar; solo si un guardado fue rechazado
 * y el cambio sigue en pantalla, lo pregunta. */
async function puedeDejar(que) {
  if (st.pestana) await vaciarGuardados(st.pestana);
  if (!st.pestana || !sucia(st.pestana)) return true;
  return consultar(`Hay cambios sin guardar en ${NOMBRE_PESTANA[st.pestana]}. ¿${que} y perderlos?`, que);
}

/** Olvida los cambios sin guardar de la pestaña `p` (al dejarla: se recarga del servidor al volver). */
function descartarCambios(p) {
  if (AUTO[p]) { clearTimeout(AUTO[p].timer); AUTO[p].timer = null; AUTO[p].pendiente = false; }
  if (p === "escenas") { st.esc.sucio = false; clearTimeout(st.esc.timerVista); st.esc.seqVista++; }
  if (p === "frases") for (const f of st.fra.frases) { f._sucia = false; f._estadoPend = undefined; }
  if (p === "fotos") st.fot.sucio = false;
  if (p === "musica") st.mus.sucio = false;
}

/** Va a la pestaña `p` y al segmento `sid` (o al último elegido de esa clase). Recarga sus datos del servidor:
 * las demás pestañas pueden haberlos cambiado (p. ej. el tramo de música cambia el contador de Escenas). */
async function irA(p, sid, { preguntar = true, alCargar } = {}) {
  // Con un encargo de Claude en marcha no se sale de la Línea: guardar en otra pestaña un segmento que Claude está
  // editando pisaría su cambio sin avisar (y la guarda de «cambiado fuera» calla durante el encargo).
  if (CL.enCurso && st.pestana === "linea" && p !== "linea") {
    $("#claude-estado").textContent = AVISO_ENCARGO;
    return false;
  }
  if (st.pestana === "linea" && p !== "linea" && typeof insVaciar === "function") await insVaciar();   // un valor por guardar no se pierde
  if (preguntar && p !== st.pestana && !(await puedeDejar(`Cambiar a ${NOMBRE_PESTANA[p]}`))) return false;
  if (st.pestana) await vaciarGuardados(st.pestana);
  const nav = ++st.seqNav;
  desactivar();
  pararLinea();
  if (p !== "linea") quitarEfectoLinea();
  if (st.pestana) descartarCambios(st.pestana);
  st.pestana = p;
  for (const q of PESTANAS) $(`#p-${q}`).hidden = q !== p;
  pintarPestanas();
  if (!(await cargarProyecto()) || nav !== st.seqNav) return false;
  const segs = segmentosDe(p), c = clase(p);
  let elegido = sid !== undefined && segs.some(s => s.id === sid) ? sid
    : segs.some(s => s.id === st.seg[c]) ? st.seg[c] : (segs[0] ? segs[0].id : null);
  st.seg[c] = elegido;
  if (elegido !== null) {
    // la misma elección vale para las demás pestañas que pueden mostrar ese segmento
    if (c !== "todos") st.seg.todos = elegido;
    else { const s = segs.find(x => x.id === elegido); if (s) st.seg[s.tipo === "fotos" ? "fotos" : "clips"] = elegido; }
  }
  pintarSelectorSegmentos();
  try { history.replaceState(null, "", `#${p}${elegido !== null ? "/" + encodeURIComponent(elegido) : ""}`); }
  catch (e) { /* sin historial */ }
  const cargar = { escenas: cargarEscenas, frases: cargarFrases, fotos: cargarFotos, musica: cargarMusica, linea: cargarLinea }[p];
  await cargar(elegido, nav);
  if (nav === st.seqNav && alCargar) alCargar();
  pintarPestanas();
  medirCabeza();
  return true;
}

function vigente(nav) { return nav === st.seqNav; }

function medirCabeza() {
  document.documentElement.style.setProperty("--alto-cabeza", `${$(".cabeza").offsetHeight}px`);
}

function vacioPanel(cont, texto) {
  cont.textContent = "";
  const p = document.createElement("p");
  p.className = "vacio-panel"; p.textContent = texto;
  cont.append(p);
}

// =================================================================================================================
// Reproductor (uno a la vez en toda la página)
// =================================================================================================================

/** Pone un <video> en `cont`. Solo hay uno activo: el anterior se para y se descarga.
 * `rango()` -> {a, b} (s del clip) para el bucle; `alParar` repinta el contenedor en reposo. */
function activarVideo({ cont, proxy, desde, rango, bucle = true, alTiempo, alParar, tz = null }) {
  desactivar();
  cont.textContent = "";
  cont.classList.remove("vacio", "sin-proxy");
  const v = document.createElement("video");
  v.controls = true; v.preload = "auto"; v.playsInline = true;
  v.src = url(proxy);
  cont.append(v);
  const a = { cont, video: v, tz, bucle: !!(rango && bucle), rango, alTiempo, alParar };
  if (rango) {
    const lab = document.createElement("label");
    lab.className = "bucle casilla";
    const c = document.createElement("input");
    c.type = "checkbox"; c.checked = a.bucle;
    c.addEventListener("change", () => { a.bucle = c.checked; });
    const rot = document.createElement("span"); rot.className = "rotulo"; rot.textContent = "bucle";
    lab.append(c, " ", rot);
    cont.append(lab);
  }
  v.addEventListener("loadedmetadata", () => {
    v.currentTime = desde;
    v.play().catch(() => { /* el navegador puede pedir un clic */ });
  });
  v.addEventListener("error", () => {
    if (st.activo !== a) return;
    desactivar();
    cont.textContent = "no se pudo cargar el proxy";
  });
  // Último instante visto al reproducir: el bucle solo salta cuando la reproducción cruza el fin del rango desde
  // dentro. Si Arturo salta a mano más allá del fin (barra, controles), sigue reproduciendo desde ahí.
  a.previo = null;
  const vigilar = () => {
    // vuelve al inicio del rango al pasar del fin (timeupdate solo llega ~4 veces por segundo: se mira también
    // en cada fotograma)
    const t = v.currentTime;
    if (a.rango && !v.paused && !v.seeking && a.previo != null) {
      const r = a.rango();
      if (r && r.b > r.a && a.previo >= r.a - 0.05 && a.previo < r.b && t >= r.b) {
        if (a.bucle) { v.currentTime = r.a; a.previo = null; } else v.pause();
      }
    }
    if (!v.seeking) a.previo = t;
    if (a.alTiempo) a.alTiempo(t);
  };
  v.addEventListener("timeupdate", vigilar);
  v.addEventListener("seeking", () => { a.previo = null; });
  v.addEventListener("seeked", () => { a.previo = v.currentTime; if (a.alTiempo) a.alTiempo(v.currentTime); });
  const bucleFotogramas = () => {
    if (st.activo !== a) return;
    vigilar();
    requestAnimationFrame(bucleFotogramas);
  };
  a.parar = () => {
    v.pause();
    v.removeAttribute("src");
    v.load();
    if (a.alParar) a.alParar();
  };
  st.activo = a;
  requestAnimationFrame(bucleFotogramas);
  return a;
}

// Teclado para el vídeo activo: espacio reproduce/para, ← y → retroceden/avanzan 5 s. No actúa mientras se escribe
// en un campo (los numéricos usan las flechas). Se captura antes que los controles del <video> y los botones, para
// que el espacio no reproduzca dos veces ni vuelva a pulsar el último botón.
const SALTO_TECLA_S = 5;
document.addEventListener("keydown", ev => {
  const a = st.activo;
  if (!a || ev.ctrlKey || ev.metaKey || ev.altKey) return;
  const el = ev.target;
  if (el instanceof HTMLElement && (el.isContentEditable || el.matches("input:not([type=checkbox]), textarea, select"))) return;
  const v = a.video;
  if (ev.key === " ") {
    if (v.paused) v.play().catch(() => {}); else v.pause();
  } else if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") {
    const d = ev.key === "ArrowLeft" ? -SALTO_TECLA_S : SALTO_TECLA_S;
    v.currentTime = limitar(v.currentTime + d, 0, Number.isFinite(v.duration) ? v.duration : Infinity);
  } else return;
  ev.preventDefault();
  ev.stopPropagation();
}, true);

function desactivar() {
  const a = st.activo;
  if (!a) return;
  st.activo = null;
  a.parar();
}

// =================================================================================================================
// Escenas (el selector de Suiza por segmento `clips`)
// =================================================================================================================

const E = st.esc;
function compases() { return compasesDe(E.datos); }
function maxCompases(n) { return maxCompasesDe(E.datos, n); }
function hayTramo() { return !!(E.datos && E.datos.pulsos && E.datos.pulsos.length > 1); }

function paraServidor() {
  return E.trozos.map(t => Object.fromEntries(CAMPOS.map(k => [k, t[k]])));
}

function pintarInfoEscenas() {
  const d = E.datos, info = $("#esc-info");
  info.textContent = "";
  const fuerte = document.createElement("b");
  fuerte.textContent = d.guardado ? "Guardado" : "Sin guardar";
  const partes = [];
  if (hayTramo()) {
    partes.push(`«${d.cancion}»`, `${mmss(d.inicio_s)}–${mmss(d.fin_s)}`, plural(compases(), "compás", "compases"));
    if (d.revisar) partes.push("ritmo por revisar");
  } else {
    partes.push(`sin tramo de música (${d.tramo_error || "no hay"})`);
  }
  info.append(fuerte, " · " + partes.join(" · "));
}

async function cargarEscenas(sid, nav) {
  const seq = ++E.seqCarga;
  if (sid === null) {
    E.sid = null; E.datos = null; E.trozos = []; E.sucio = false;
    $("#esc-info").textContent = ""; $("#suma").textContent = "—"; $("#balance").textContent = ""; $("#esc-ajustar").hidden = true;
    vacioPanel($("#lista"), "No hay segmentos de clips.");
    return;
  }
  const r = await pedirSeguro("GET", `/api/segmento/${encodeURIComponent(sid)}`);
  if (seq !== E.seqCarga || !vigente(nav)) return;          // se pidió otro segmento después: manda ese
  const { status, d } = r;
  if (status !== 200) {
    E.sid = null; E.datos = null; E.trozos = [];
    mensajesEscenas([`No se pudo cargar el segmento «${sid}»:`].concat(errores(d, status)), []);
    $("#esc-info").textContent = ""; $("#suma").textContent = "—"; $("#balance").textContent = ""; $("#esc-ajustar").hidden = true;
    vacioPanel($("#lista"), "No se puede mostrar este segmento.");
    return;
  }
  cerrarAnadir();
  E.seqVista++;                                       // una vista del segmento anterior ya no vale
  E.sid = sid; E.datos = d; E.catalogo = null;
  adoptarRev("escenas", d);
  E.trozos = d.trozos.map(t => ({ ...t, _id: st.sigId++ }));
  ordenar();
  pintarInfoEscenas();
  pintarListaEscenas();
  marcarGuardado(d.guardado ? "" : "Sin guardar", false);
  pedirVista();
}

/** El orden de componer: fecha del clip, archivo y entrada. */
function ordenar() {
  E.trozos.sort((a, b) => (a.fecha || "").localeCompare(b.fecha || "") || a.archivo.localeCompare(b.archivo)
    || a.entrada_s - b.entrada_s);
}

function pintarListaEscenas() {
  if (st.activo && st.activo.tz) desactivar();
  const cont = $("#lista");
  cont.textContent = "";
  if (!E.trozos.length) vacioPanel(cont, "No hay trozos.");
  E.trozos.forEach((tz, i) => {
    tz._el = crearTarjeta(tz);
    cont.append(tz._el);
    pintar(tz, i);
  });
  aplicarFiltro();
}

/** Lo que suena de un clip: `voz` manda sobre el ambiente (como el motor). */
function sonidoDe(x) { const t = x.toma; return t.voz ? "voz" : t.sonido === "ambiente" ? "ambiente" : "mudo"; }

function vocesDe(archivo) { return (E.datos.voces || []).filter(v => v.archivo === archivo); }
/** La velocidad de un trozo o una toma (1 la normal), lo que dura en el montaje y el segundo del original que toca en el instante
 * `t` de la Línea. Sus `entrada_s` y `salida_s` son siempre segundos del original. Como velocidad.py. */
function velDe(o) { return o.velocidad || 1; }
function largoDe(o) { return (o.salida_s - o.entrada_s) / velDe(o); }
function segundoDe(x, t) { return x.toma.entrada_s + (t - x.ini) * velDe(x.toma); }
/** Cómo cambia la velocidad en cada forma de rampa: [signo, vueltas, nombre]. Con FUERZA_RAMPA y `recorrido`, como velocidad.py. */
const RAMPAS = { acelera: [-1, 1, "Acelera"], frena: [1, 1, "Frena"], lento_en_medio: [1, 2, "Lento en medio"], rapido_en_medio: [-1, 2, "Rápido en medio"],
  congela: [0, 0, "Se congela"], atras: [0, 0, "Marcha atrás"], vaiven: [0, 0, "Ida y vuelta"] };
const FUERZA_RAMPA = 0.85, CANTIDAD_RAMPA = 60, EN_RAMPA = 50;
function recorrido(r, u) {
  if (r && r.forma === "atras") return 1 - u;
  if (r && r.forma === "vaiven") return Math.min(u, 1 - u);
  if (r && r.forma === "congela") {
    const en = (r.en == null ? EN_RAMPA : r.en) / 100, c = (r.cantidad == null ? CANTIDAD_RAMPA : r.cantidad) / 100;
    return u < en ? u : Math.max(en, u - c);
  }
  if (!r || !(u > 0 && u < 1)) return u;
  const [signo, n] = RAMPAS[r.forma], k = FUERZA_RAMPA * (r.cantidad == null ? CANTIDAD_RAMPA : r.cantidad) / 100;
  return u + signo * k * Math.sin(n * Math.PI * u) / (n * Math.PI);
}
/** True si en algún momento va a cámara lenta: ahí faltan fotogramas (velocidad.falta). */
function vaLenta(tm) {
  const r = tm.rampa && RAMPAS[tm.rampa.forma] && RAMPAS[tm.rampa.forma][0] ? FUERZA_RAMPA * (tm.rampa.cantidad == null ? CANTIDAD_RAMPA : tm.rampa.cantidad) / 100 : 0;
  return velDe(tm) * (1 - r) < 0.98;
}

/** El segundo del original que de verdad se ve en `t`, con la rampa. `segundoDe` es el de reproducir: la copia ya lleva la rampa puesta. */
function segundoVisto(x, t) {
  const tm = x.toma, dur = x.fin - x.ini;
  return tm.rampa && dur > 0 ? tm.entrada_s + recorrido(tm.rampa, (t - x.ini) / dur) * dur * velDe(tm) : segundoDe(x, t);
}
function textoVelocidad(v) { return `${String(v).replace(".", ",")}×`; }

function duracionClip(tz) { return tz.duracion_clip_s || Math.max(tz.salida_s + 5, 10); }

/** Lo que enseña la barra de tiempo: el rango con un margen de max(3 s, la mitad del rango) por lado, dentro del clip. */
function ventana(a0, b0, dur) {
  const largo = Math.max(0, b0 - a0);
  const m = Math.max(3, largo / 2);
  const a = Math.max(0, Math.min(a0, b0) - m), b = Math.min(dur, Math.max(a0, b0) + m);
  return b > a ? { a, b } : { a: 0, b: dur };
}

/** Coloca `div` entre x0 y x1 (s del clip) dentro del intervalo {a, b} de su barra; lo oculta si queda fuera. */
function situar(div, x0, x1, { a, b }) {
  const i = limitar((x0 - a) / (b - a) * 100, 0, 100), f = limitar((x1 - a) / (b - a) * 100, 0, 100);
  div.style.display = f > i ? "block" : "none";
  div.style.left = `${i}%`; div.style.width = `${f - i}%`;
}

function dibujarBarra(tz) {
  const el = tz._el;
  if (!el) return;
  const v = ventana(tz.entrada_s, tz.salida_s, duracionClip(tz)), clip = { a: 0, b: duracionClip(tz) };
  tz._ventana = v;
  situar($(".rango", el), tz.entrada_s, tz.salida_s, v);
  $(".rango", el).title = `Rango marcado ${num(tz.entrada_s, 2)}–${num(tz.salida_s, 2)} s`;
  const toma = $(".toma", el);
  if (tz._toma) {
    situar(toma, tz._toma.entrada_s, tz._toma.salida_s, v);
    toma.title = `Toma cuadrada ${num(tz._toma.entrada_s, 2)}–${num(tz._toma.salida_s, 2)} s`;
  } else toma.style.display = "none";
  for (const f of $$(".linea .franja-frase", el)) situar(f, Number(f.dataset.desde), Number(f.dataset.hasta), v);
  $(".l-ini", el).textContent = seg(v.a, 1);
  $(".l-fin", el).textContent = seg(v.b, 1);
  // mini-barra del clip entero: dónde está la ventana y el rango
  situar($(".mini-ventana", el), v.a, v.b, clip);
  situar($(".mini-rango", el), tz.entrada_s, tz.salida_s, clip);
  $(".mini", el).title = `Clip entero: ${tz.duracion_clip_s ? seg(tz.duracion_clip_s) : "duración desconocida"}`;
  if (st.activo && st.activo.tz === tz) moverCabezal(tz._el, tz._ventana, st.activo.video.currentTime);
}

/** Rellena el selector de orden de `tz` con los trozos elegidos (en su orden cronológico) y marca el actual. */
function opcionesTras(tz, sel) {
  sel.textContent = "";
  const op = (valor, texto) => { const o = document.createElement("option"); o.value = valor; o.textContent = texto; sel.append(o); return o; };
  op("", "En su hora");
  op("inicio", "Al principio del segmento");
  const otros = E.trozos.filter(o => o !== tz && o.estado === "elegido")
    .sort((a, b) => (a.fecha || "").localeCompare(b.fecha || "") || a.archivo.localeCompare(b.archivo) || a.entrada_s - b.entrada_s);
  let marcado = tz.tras === "inicio" ? "inicio" : "";
  for (const o of otros) {
    const v = JSON.stringify({ archivo: o.archivo, entrada_s: o.entrada_s });
    op(v, `Después de ${hora(o.fecha) || ""} ${o.archivo} (${num(o.entrada_s, 1)} s)`.replace(/\s+/g, " "));
    if (tz.tras && typeof tz.tras === "object" && tz.tras.archivo === o.archivo && Math.abs(tz.tras.entrada_s - o.entrada_s) < 0.6) marcado = v;
  }
  if (tz.tras && typeof tz.tras === "object" && !marcado) {
    marcado = JSON.stringify(tz.tras);
    op(marcado, `Después de ${tz.tras.archivo} (${num(tz.tras.entrada_s, 1)} s) · ya no está elegido`);
  }
  sel.value = marcado;
  sel.title = "Dónde va en el montaje: en su hora (orden cronológico) o fuera de orden";
}

function moverCabezal(el, v, t) {
  const c = $(".cabezal", el);
  c.style.display = t >= v.a && t <= v.b ? "block" : "none";
  c.style.left = `${limitar((t - v.a) / (v.b - v.a) * 100, 0, 100)}%`;
  $(".l-pos", el).textContent = seg(t, 2);
}

const ORIGENES = { propuesta: "propuesta", frase: "frase", catalogo: "catálogo", "añadido": "añadido" };

function crearTarjeta(tz) {
  const el = $("#tpl-trozo").content.firstElementChild.cloneNode(true);
  el.dataset.id = tz._id;
  $(".archivo", el).textContent = tz.archivo;
  $(".cuando", el).textContent = tz.en_catalogo === false ? "fuera del catálogo"
    : [textoDia(tz.dia), hora(tz.fecha)].filter(Boolean).join(" · ");
  $(".origen", el).textContent = ORIGENES[tz.origen] || tz.origen;
  $(".desc", el).textContent = tz.descripcion || "";
  $(".momento", el).textContent = tz.momento ? `Momento: ${tz.momento}` : "";
  const voces = vocesDe(tz.archivo);
  const dicho = $(".frase", el);
  dicho.hidden = !voces.length;
  $("summary", dicho).textContent = voces.length === 1 ? `Se oye: «${voces[0].texto}»` : `Se oyen ${voces.length} frases`;
  if (voces.length > 1) for (const v of voces) {
    const li = document.createElement("li"), t = document.createElement("span");
    t.textContent = `${num(v.inicio_s)}–${num(v.fin_s)} s`;
    li.append(t, `«${v.texto}»`);
    $("ul", dicho).append(li);
  }

  pintarReposo(tz, $(".reproductor", el));

  // orden: en su hora, al principio o detrás de otro trozo elegido (fuera del orden cronológico)
  const selTras = $(".orden select", el);
  opcionesTras(tz, selTras);
  selTras.addEventListener("focus", () => opcionesTras(tz, selTras));
  selTras.addEventListener("mousedown", () => opcionesTras(tz, selTras));
  selTras.addEventListener("change", () => {
    const v = selTras.value;
    cambiar(tz, { tras: v === "" ? undefined : v === "inicio" ? "inicio" : JSON.parse(v) });
  });

  // comentario libre: se guarda con el trozo, no cambia el montaje (no hace falta recalcular la vista)
  const com = $(".comentario textarea", el);
  com.value = tz.comentario || "";
  com.addEventListener("input", () => {
    tz.comentario = com.value;
    E.ediciones++;
    marcarGuardado("Guardando…", true);
    programarGuardado("escenas");
  });

  // barra de tiempo: franjas de las frases (lo que el trozo debe cubrir, con lead y cola)
  const linea = $(".linea", el);
  $(".franja-frase", el).remove();
  for (const v of voces) {
    const f = document.createElement("div");
    f.className = "franja-frase";
    f.dataset.desde = v.desde_s; f.dataset.hasta = v.hasta_s;
    f.title = `Frase con voz (${num(v.desde_s, 2)}–${num(v.hasta_s, 2)} s, con margen): «${v.texto}»`;
    linea.prepend(f);
  }
  linea.addEventListener("click", ev => {
    if (!tz.proxy) return;
    const r = linea.getBoundingClientRect(), v = tz._ventana || ventana(tz.entrada_s, tz.salida_s, duracionClip(tz));
    const t = v.a + limitar((ev.clientX - r.left) / r.width, 0, 1) * (v.b - v.a);
    if (st.activo && st.activo.tz === tz) st.activo.video.currentTime = t;
    else activarTrozo(tz, t);
  });

  // estado (sin elegir no hay ancla)
  for (const b of $$(".estado button", el)) {
    b.addEventListener("click", () => cambiar(tz, b.dataset.estado === "elegido" ? { estado: "elegido" }
      : { estado: b.dataset.estado, ancla: null }));
  }
  // tiempos
  for (const b of $$("[data-paso]", el)) {
    b.addEventListener("click", () => ajustar(tz, b.dataset.lado, tz[b.dataset.lado] + Number(b.dataset.paso)));
  }
  for (const inp of $$("input[data-campo]", el)) {
    inp.addEventListener("change", () => {
      const v = inp.valueAsNumber;
      if (Number.isFinite(v)) ajustar(tz, inp.dataset.campo, v, true, false); else pintar(tz);
    });
  }
  for (const b of $$("[data-aqui]", el)) {
    b.addEventListener("click", () => {
      if (st.activo && st.activo.tz === tz) ajustar(tz, b.dataset.aqui, st.activo.video.currentTime, false);
    });
  }
  // ancla
  for (const b of $$(".ancla button", el)) {
    if (b.dataset.ancla === "estribillo" && E.datos.estribillo_s == null) {
      b.disabled = true; b.title = "Este tramo no tiene estribillo (márcalo en la pestaña Música)";
    }
    b.addEventListener("click", () => fijarAncla(tz, b.dataset.ancla || null));
  }
  $(".voz", el).addEventListener("change", ev => cambiar(tz, { voz: ev.target.checked }));
  return el;
}

function pintarReposo(tz, cont) {
  cont.textContent = "";
  cont.classList.toggle("sin-proxy", !tz.proxy);
  if (!tz.proxy) { cont.textContent = "sin proxy"; return; }
  const b = document.createElement("button");
  b.type = "button"; b.className = "ver"; soloIcono(b, "play", "Ver en bucle");
  b.addEventListener("click", () => activarTrozo(tz));
  cont.append(b);
}

/** Refresca la tarjeta con el estado del trozo. */
function pintar(tz, i = E.trozos.indexOf(tz)) {
  const el = tz._el;
  if (!el) return;
  el.classList.remove("elegido", "propuesto", "descartado");
  el.classList.add(tz.estado);
  $(".num", el).textContent = `#${i + 1}`;
  for (const b of $$(".estado button", el)) b.classList.toggle("activo", b.dataset.estado === tz.estado);
  for (const b of $$(".ancla button", el)) b.classList.toggle("activo", (b.dataset.ancla || null) === tz.ancla);
  for (const inp of $$("input[data-campo]", el)) {
    if (document.activeElement !== inp) inp.value = tz[inp.dataset.campo].toFixed(2);
  }
  $(".voz", el).checked = !!tz.voz;
  const activo = !!(st.activo && st.activo.tz === tz);
  for (const b of $$("[data-aqui]", el)) {
    b.disabled = !activo;
    b.title = activo ? "Toma el punto actual del vídeo" : "Pulsa «Ver» para usar el punto del vídeo";
  }
  $(".largo", el).textContent = `Rango ${seg(largoDe(tz))}${tz.velocidad ? ` a ${textoVelocidad(tz.velocidad)}` : ""}`;
  dibujarBarra(tz);
  aplicarFiltro(tz);
}

function aplicarFiltro(solo) {
  const ocultar = $("#ocultar-descartados").checked;
  for (const tz of solo ? [solo] : E.trozos) {
    if (tz._el) tz._el.classList.toggle("oculto", ocultar && tz.estado === "descartado" && !(st.activo && st.activo.tz === tz));
  }
}

function cambiar(tz, cambios) {
  Object.assign(tz, cambios);
  // con voz no hay ambiente (el motor lo quita al guardar): que desmarcarla después no lo resucite desde la memoria
  if (cambios.voz === true) { delete tz.sonido; delete tz.nivel_db; }
  pintar(tz);
  tocado(true);
}

function ajustar(tz, campo, valor, mover = true, inmediato = true) {
  valor = redondear(limitar(valor, 0, tz.duracion_clip_s || Infinity));
  tz[campo] = valor;
  pintar(tz);
  if (mover && st.activo && st.activo.tz === tz) {
    // enseña el cambio: el principio del rango, o el último segundo y medio antes del fin
    st.activo.video.currentTime = campo === "entrada_s" ? tz.entrada_s : Math.max(tz.entrada_s, tz.salida_s - 1.5);
  }
  tocado(inmediato);
}

/** Como mucho un trozo con cada ancla: al ponerla en uno se quita de los demás. La apertura sí puede tener varios, uno tras otro. */
function fijarAncla(tz, ancla) {
  if (ancla && ancla !== "apertura") {
    for (const o of E.trozos) {
      if (o !== tz && o.ancla === ancla) { o.ancla = null; pintar(o); }
    }
  }
  cambiar(tz, ancla ? { ancla, estado: "elegido" } : { ancla });   // un ancla solo cuenta en un trozo elegido
}

// Contadores de ediciones (E/P/M.ediciones y f._ediciones): un guardado anota el valor al empezar y, al volver la
// respuesta, solo marca como guardado si no se ha tocado nada mientras tanto (si no, sigue «sin guardar» y no pisa
// los valores locales más nuevos con los de la respuesta).

function tocado(inmediato = false) {
  E.ediciones++;
  marcarGuardado("Guardando…", true);
  programarGuardado("escenas", inmediato);
  clearTimeout(E.timerVista);
  E.timerVista = setTimeout(pedirVista, RETARDO_VISTA);
}

function marcarGuardado(texto, sucio) {
  E.sucio = sucio;
  estadoPestana("escenas", texto);
  pintarPestanas();
}

async function pedirVista() {
  clearTimeout(E.timerVista);
  if (E.sid === null) return;
  const seq = ++E.seqVista, sid = E.sid;
  if (!hayTramo()) {
    pintarContador(null);
    repartirMensajes([`Sin tramo de música: ${E.datos.tramo_error || "elígelo en la pestaña Música"}`], []);
    return;
  }
  $("#estado-vista").textContent = "calculando…";
  const r = await pedirSeguro("POST", `/api/segmento/${encodeURIComponent(sid)}/vista`, { trozos: paraServidor() });
  if (seq !== E.seqVista || sid !== E.sid) return;        // llegó tarde: hay una vista más nueva
  $("#estado-vista").textContent = "";
  if (r.status !== 200) {
    pintarContador(null);
    repartirMensajes(errores(r.d, r.status), []);
    return;
  }
  pintarContador(r.d);
  repartirMensajes(r.d.errores || [], r.d.avisos || []);
  pintarTomas(r.d.tomas || []);
}

function pintarContador(v) {
  const suma = $("#suma"), bal = $("#balance");
  bal.className = "balance";
  $("#esc-ajustar").hidden = true;
  if (!hayTramo()) {
    suma.textContent = "Sin tramo de música";
    bal.textContent = "Elige el tramo en Música"; bal.classList.add("mal");
    pintarTomas([]);
    return;
  }
  const tramo = E.datos.fin_s - E.datos.inicio_s;
  if (!v || (v.errores && v.errores.length)) {
    suma.textContent = `— de ${seg(tramo)}`;
    bal.textContent = "No se puede montar"; bal.classList.add("mal");
    pintarTomas([]);
    return;
  }
  const conMusica = v.tomas.filter(t => t.ancla !== "apertura");
  const total = conMusica.reduce((s, t) => s + largoDe(t), 0);
  const n = E.trozos.filter(t => t.estado === "elegido").length;
  suma.textContent = `${plural(n, "elegido", "elegidos")} · ${seg(total)} de ${seg(tramo)}`
    + (v.apertura_s ? ` · apertura de ${seg(v.apertura_s)}` : "");
  if (v.falta_s > 0) { bal.textContent = `Faltan ${seg(v.falta_s)}`; bal.classList.add("falta"); }
  else if (v.sobra_s > 0) { bal.textContent = `Sobran ${seg(v.sobra_s)}`; bal.classList.add("sobra"); }
  else { bal.textContent = "Cuadra"; bal.classList.add("ok"); }
  $("#esc-ajustar").hidden = !n || !(v.falta_s > 0 || v.sobra_s > 0);
}

/** Alarga o acorta la música del segmento de Escenas o de Fotos (`p`) hasta lo que hay elegido, sin pasar por la pestaña Música. */
async function ajustarMusicaDe(p) {
  const foto = p === "fotos", sid = foto ? P.sid : E.sid, nav = st.seqNav, b = $(foto ? "#fot-ajustar" : "#esc-ajustar");
  if (sid === null || b.disabled) return;
  const decir = (mal, avisos) => { if (foto) { lista($("#fot-errores"), mal); lista($("#fot-avisos"), avisos); } else mensajesEscenas(mal, avisos); };
  b.disabled = true;
  try {
    await vaciarGuardados(p);
    const { status, d } = await pedirSeguro("POST", "/api/editar", { accion: "musica", sid, cambios: { duracion_s: "clips" } });
    if (!vigente(nav) || sid !== (foto ? P.sid : E.sid)) return;
    if (status !== 200) { decir(errores(d, status), []); return; }
    await (foto ? cargarFotos : cargarEscenas)(sid, nav);
    if ((d.avisos || []).length) decir([], d.avisos);
    if (await cargarProyecto()) pintarSelectorSegmentos();
  } finally { b.disabled = false; }
}

/** Indica en cada trozo elegido qué toma sale de él (la que cae dentro de su rango). */
function pintarTomas(tomas) {
  const libres = tomas.slice();
  for (const tz of E.trozos) {
    if (!tz._el) continue;
    const res = $(".resultado", tz._el);
    res.textContent = ""; res.title = ""; tz._toma = null;
    const j = tz.estado !== "elegido" ? -1 : libres.findIndex(t => t.archivo === tz.archivo
      && t.entrada_s >= tz.entrada_s - EPS && t.salida_s <= tz.salida_s + EPS);
    if (j < 0) { dibujarBarra(tz); continue; }
    const t = libres.splice(j, 1)[0];
    tz._toma = t;
    res.textContent = t.ancla === "apertura"
      ? `Antes de la música · ${seg(largoDe(t), 2)}`
      : `${plural(t.compases, "compás", "compases")} · ${seg(largoDe(t), 2)}`;
    res.title = `Usa ${num(t.entrada_s, 2)}–${num(t.salida_s, 2)} s del clip, a los ${seg(t.t_segmento_s)} del segmento`;
    dibujarBarra(tz);
  }
}

/** «trozo N (archivo a–b): …» o «trozo N: …»: el número del trozo y lo que va detrás. */
const RX_TROZO = /^trozo (\d+)(?: \(.*?–[-+\d.eE?]+\))?(?::\s*)?/;

/** Los mensajes que empiezan por «trozo N» van a la tarjeta N; el resto, a la barra. */
function repartirMensajes(errs, avisos) {
  const gen = { errores: [], avisos: [] };
  for (const tz of E.trozos) {
    if (!tz._el) continue;
    $(".trozo-errores", tz._el).textContent = ""; $(".trozo-avisos", tz._el).textContent = "";
    tz._el.classList.remove("con-error");
  }
  const poner = (msgs, clase, clave) => {
    for (const m of msgs) {
      const x = RX_TROZO.exec(m);
      const tz = x && E.trozos[Number(x[1]) - 1];
      if (tz && tz._el) {
        const li = document.createElement("li");
        li.textContent = m.slice(x[0].length) || m;
        $(clase, tz._el).append(li);
        if (clave === "errores") tz._el.classList.add("con-error");
      } else gen[clave].push(m);
    }
  };
  poner(errs, ".trozo-errores", "errores");
  poner(avisos, ".trozo-avisos", "avisos");
  const porTrozo = errs.length - gen.errores.length;
  if (porTrozo) gen.errores.unshift(`${porTrozo} error${porTrozo === 1 ? "" : "es"} en los trozos marcados en rojo`);
  mensajesEscenas(gen.errores, gen.avisos);
}

function mensajesEscenas(errs, avisos) {
  lista($("#esc-errores"), errs);
  listaDesplegable($("#esc-avisos-caja"), avisos);
}

const RX_SALTO = /^salto dentro del mismo vídeo/;

/** Avisos dentro de un <details> cerrado: el resumen dice cuántos hay, nombra los que no son saltos (falta o sobra
 * material…) y cuenta los saltos dentro del mismo vídeo. Conserva si Arturo lo dejó abierto. */
function listaDesplegable(caja, mensajes) {
  lista($("ul", caja), mensajes);
  caja.hidden = !mensajes.length;
  const saltos = mensajes.filter(m => RX_SALTO.test(m)).length;
  const partes = mensajes.filter(m => !RX_SALTO.test(m));
  if (saltos) partes.push(`${saltos} salto${saltos === 1 ? "" : "s"} dentro del mismo vídeo`);
  $("summary", caja).textContent = `${mensajes.length} aviso${mensajes.length === 1 ? "" : "s"}: ${partes.join(" · ")}`;
}

async function guardarEscenas() {
  if (E.sid === null || E.guardando) return;
  const sid = E.sid, ed = E.ediciones;
  E.guardando = true;
  try {
    const cuerpo = conRev("escenas", { trozos: paraServidor() });
    if (!cuerpo) { marcarGuardado(SIN_REV, true); return; }
    const { status, d } = await pedir("POST", `/api/segmento/${encodeURIComponent(sid)}`, cuerpo);
    if (sid !== E.sid) return;
    if (tratarRev("escenas", status, d)) return;                 // cambió fuera: nada se pierde, Arturo elige
    if (status === 200) {
      if (E.ediciones === ed) marcarGuardado("Guardado", false);
      else marcarGuardado("Guardando…", true);                 // lo tocado mientras tanto sale en el siguiente guardado
      E.datos.guardado = true;
      const s = st.proyecto && st.proyecto.segmentos.find(x => x.id === sid);
      if (s) s.guardado = true;
      pintarInfoEscenas();
      pedirVista();
    } else {
      marcarGuardado("No guardado: corrige los errores marcados", true);
      E.seqVista++;                                       // que una vista en curso no tape los errores
      repartirMensajes(errores(d, status), []);
      const primero = E.trozos.find(t => t._el && t._el.classList.contains("con-error"));
      if (primero) primero._el.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  } catch (e) {
    marcarGuardado("No guardado: sin conexión con el servidor", true);
  } finally {
    E.guardando = false;
  }
}

function activarTrozo(tz, desde = tz.entrada_s) {
  if (!tz.proxy) return;
  activarVideo({
    cont: $(".reproductor", tz._el), proxy: tz.proxy, desde, tz,
    rango: () => ({ a: tz.entrada_s, b: tz.salida_s }),
    alTiempo: t => moverCabezal(tz._el, tz._ventana || ventana(tz.entrada_s, tz.salida_s, duracionClip(tz)), t),
    alParar: () => {
      pintarReposo(tz, $(".reproductor", tz._el));
      $(".cabezal", tz._el).style.display = "none";
      $(".l-pos", tz._el).textContent = "";
      pintar(tz);
    },
  });
  pintar(tz);
}

// --- añadir trozo --------------------------------------------------------------------------------------------------

async function abrirAnadir() {
  if (E.sid === null) return;
  const panel = $("#panel-anadir"), sid = E.sid;
  panel.hidden = false;
  let fallo = "";
  if (!E.catalogo) {
    const { status, d } = await pedirSeguro("GET", `/api/catalogo/${encodeURIComponent(sid)}`);
    if (sid !== E.sid) return;
    if (status === 200) E.catalogo = d; else fallo = errores(d, status).join("; ");
  }
  const catalogo = E.catalogo || [];                  // si falló, se reintenta al volver a abrir
  const sel = $("#anadir-video");
  sel.textContent = "";
  const vacia = document.createElement("option");
  vacia.value = ""; vacia.textContent = fallo ? "no se pudo cargar el catálogo"
    : catalogo.length ? "— elige un vídeo —" : "no hay vídeos en este segmento";
  sel.append(vacia);
  catalogo.forEach((c, i) => {
    const o = document.createElement("option");
    o.value = i;
    o.textContent = `${[textoDia(c.dia), hora(c.fecha)].filter(Boolean).join(" ")} · ${c.archivo} · ${seg(c.duracion_s || 0)}`
      + (c.proxy ? "" : " · sin proxy") + (c.descripcion ? ` · ${c.descripcion.slice(0, 80)}` : "");
    sel.append(o);
  });
  $("#anadir-desc").textContent = fallo ? `No se pudo cargar el catálogo (${fallo}). Cierra y vuelve a abrir para reintentar.` : "";
  $("#anadir-pos").value = "0";
  panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function cerrarAnadir() {
  if (st.activo && st.activo.cont === $("#anadir-reproductor")) desactivar();
  $("#panel-anadir").hidden = true;
}

function videoAnadir() {
  const i = $("#anadir-video").value;
  return i === "" || !E.catalogo ? null : E.catalogo[Number(i)];
}

function elegirVideoAnadir() {
  const c = videoAnadir(), cont = $("#anadir-reproductor");
  if (st.activo && st.activo.cont === cont) desactivar();
  $("#anadir-desc").textContent = c ? c.descripcion || "" : "";
  $("#anadir-pos").value = "0";
  if (!c) return;
  if (!c.proxy) { cont.textContent = "sin proxy"; cont.classList.remove("vacio"); cont.classList.add("sin-proxy"); return; }
  activarVideo({
    cont, proxy: c.proxy, desde: 0,
    alTiempo: t => {
      const inp = $("#anadir-pos");
      if (document.activeElement !== inp) inp.value = t.toFixed(2);
    },
    alParar: () => { cont.textContent = "Elige un vídeo"; cont.classList.add("vacio"); },
  });
}

function anadirAqui() {
  const c = videoAnadir();
  if (!c) { $("#anadir-desc").textContent = "Elige primero un vídeo."; return; }
  const dur = c.duracion_s || Infinity;
  // 2 compases caben en cualquier punto del tramo (sin tramo, 4 s)
  const largo = redondear((hayTramo() && compases() >= 2 ? maxCompases(2) : 4) + MARGEN_2C);
  let ent = limitar($("#anadir-pos").valueAsNumber || 0, 0, dur);
  const sal = Math.min(dur, ent + largo);
  if (sal - ent < largo) ent = Math.max(0, sal - largo);
  const tz = nuevoTrozo(c, ent, sal, { voz: false, origen: "añadido" });
  E.trozos.push(tz);
  ordenar();
  pintarListaEscenas();
  tz._el.scrollIntoView({ behavior: "smooth", block: "center" });
  tocado(true);
}

function nuevoTrozo(c, ent, sal, { voz, origen }) {
  return {
    archivo: c.archivo, entrada_s: redondear(ent), salida_s: redondear(sal), estado: "elegido", ancla: null,
    voz, origen, descripcion: c.descripcion || "", momento: "", dia: c.dia, fecha: c.fecha || "",
    proxy: c.proxy, duracion_clip_s: c.duracion_s != null ? c.duracion_s : c.duracion_clip_s, en_catalogo: true,
    _id: st.sigId++,
  };
}

// =================================================================================================================
// Frases
// =================================================================================================================

const F = st.fra;

async function cargarFrases(sid, nav) {
  const seq = ++F.seqCarga;
  const cont = $("#fra-lista");
  lista($("#fra-errores"), []); lista($("#fra-avisos"), []);
  if (sid === null) {
    F.sid = null; F.frases = []; $("#fra-info").textContent = "";
    vacioPanel(cont, "No hay segmentos de clips.");
    return;
  }
  const r = await pedirSeguro("GET", `/api/frases?segmento=${encodeURIComponent(sid)}`);
  if (seq !== F.seqCarga || !vigente(nav)) return;
  if (r.status !== 200) {
    F.sid = null; F.frases = [];
    lista($("#fra-errores"), [`No se pudieron cargar las frases de «${sid}»:`].concat(errores(r.d, r.status)));
    vacioPanel(cont, "No se pueden mostrar las frases de este segmento.");
    return;
  }
  F.sid = sid; F.datos = r.d;
  adoptarRev("frases", r.d);
  F.frases = r.d.frases.map(f => ({ ...f, _id: st.sigId++, _ini: f.inicio_s, _fin: f.fin_s, _sucia: false,
                                    _lead: f.inicio_s - f.desde_s, _cola: f.hasta_s - f.fin_s }));
  pintarInfoFrases();
  pintarListaFrases();
  marcarFrasesGuardadas();
}

function pintarInfoFrases() {
  const n = F.frases.length, el = F.frases.filter(f => f.estado === "elegida").length;
  const esc = F.frases.filter(f => f.en_escena).length, desc = F.frases.filter(f => f.estado === "descartada").length;
  const info = $("#fra-info");
  info.textContent = "";
  info.append([plural(n, "frase", "frases"), plural(el, "elegida", "elegidas"), plural(desc, "descartada", "descartadas"), `${esc} en escena`].join(" · "));
}

function pintarListaFrases() {
  if (st.activo && st.activo.frase) desactivar();
  const cont = $("#fra-lista");
  cont.textContent = "";
  if (!F.frases.length) {
    vacioPanel(cont, "No hay frases.");
    return;
  }
  F.frases.forEach((f, i) => {
    f._el = crearTarjetaFrase(f, i);
    cont.append(f._el);
    pintarFrase(f);
  });
  filtrarFrases();
}

function filtrarFrases() {
  const ocultar = $("#ocultar-descartadas").checked;
  for (const f of F.frases) {
    if (f._el) f._el.classList.toggle("oculto", ocultar && f.estado === "descartada" && !(st.activo && st.activo.frase === f));
  }
}

function ventanaFrase(f) { return ventana(f._ini - f._lead, f._fin + f._cola, f.duracion_clip_s || Math.max(f._fin + 5, 10)); }

function crearTarjetaFrase(f, i) {
  const el = $("#tpl-frase").content.firstElementChild.cloneNode(true);
  $(".num", el).textContent = `#${i + 1}`;
  $(".archivo", el).textContent = f.archivo;
  $(".cuando", el).textContent = [textoDia(f.dia), hora(f.fecha)].filter(Boolean).join(" · ");
  $(".texto-frase", el).textContent = `«${f.texto}»`;
  const motivos = [];
  if (f.puntuacion != null) motivos.push(`puntuación ${num(f.puntuacion, 2)}`);
  if (f.confianza != null) motivos.push(`confianza ${num(f.confianza, 2)}`);
  if (f.motivos && f.motivos.length) motivos.push(f.motivos.join(", "));
  $(".texto-frase", el).title = motivos.join(" · ");
  reposoFrase(f, $(".reproductor", el));
  const linea = $(".linea", el);
  linea.addEventListener("click", ev => {
    if (!f.proxy) return;
    const r = linea.getBoundingClientRect(), v = ventanaFrase(f);
    const t = v.a + limitar((ev.clientX - r.left) / r.width, 0, 1) * (v.b - v.a);
    if (st.activo && st.activo.frase === f) st.activo.video.currentTime = t;
    else escucharFrase(f, t);
  });
  for (const b of $$("[data-estado]", el)) b.addEventListener("click", () => estadoFrase(f, b.dataset.estado));
  for (const b of $$("[data-paso]", el)) {
    b.addEventListener("click", () => limiteFrase(f, b.dataset.lado, (b.dataset.lado === "inicio_s" ? f._ini : f._fin) + Number(b.dataset.paso), true));
  }
  for (const inp of $$("input[data-campo]", el)) {
    inp.addEventListener("change", () => {
      const v = inp.valueAsNumber;
      if (Number.isFinite(v)) limiteFrase(f, inp.dataset.campo, v); else pintarFrase(f);
    });
  }
  $(".automaticos", el).addEventListener("click", () => {
    f._ini = f.inicio_auto_s; f._fin = f.fin_auto_s; tocadaFrase(f, true);
  });
  $(".llevar", el).addEventListener("click", () => llevarAEscena(f));
  return el;
}

function reposoFrase(f, cont) {
  cont.textContent = "";
  cont.classList.toggle("sin-proxy", !f.proxy);
  if (!f.proxy) { cont.textContent = "sin proxy"; return; }
  const b = document.createElement("button");
  b.type = "button"; b.className = "ver"; soloIcono(b, "play", "Escuchar");
  b.addEventListener("click", () => escucharFrase(f));
  cont.append(b);
}

function pintarFrase(f) {
  const el = f._el;
  if (!el) return;
  el.classList.remove("elegida", "propuesta", "descartada");
  el.classList.add(f.estado);
  el.classList.toggle("sin-guardar", f._sucia);
  for (const b of $$("[data-estado]", el)) b.classList.toggle("activo", b.dataset.estado === f.estado);
  for (const inp of $$("input[data-campo]", el)) {
    if (document.activeElement !== inp) inp.value = (inp.dataset.campo === "inicio_s" ? f._ini : f._fin).toFixed(2);
  }
  const ins = $(".insignias", el);
  ins.textContent = "";
  const insignia = (texto, clase, titulo) => {
    const s = document.createElement("span");
    s.className = "insignia" + (clase ? " " + clase : ""); s.textContent = texto; if (titulo) s.title = titulo;
    ins.append(s);
  };
  if (f.sugerida) insignia("sugerida", "fuerte", "La puntuación la propone para la escena");
  if (f.en_trozo_elegido) insignia("en el montaje", "fuerte");
  else if (f.en_escena) insignia("en escena (sin elegir)", "aviso");
  if (f.ajustada) insignia("límites ajustados", "aviso", `Automáticos: ${num(f.inicio_auto_s, 2)}–${num(f.fin_auto_s, 2)} s`);
  $(".largo", el).textContent = seg(f._fin - f._ini);
  const auto = f._ini !== f.inicio_auto_s || f._fin !== f.fin_auto_s;
  $(".automaticos", el).disabled = !auto;
  $(".automaticos", el).title = `Vuelve a ${num(f.inicio_auto_s, 2)}–${num(f.fin_auto_s, 2)} s`;
  const ef = $(".estado-fila", el);
  ef.classList.toggle("sucio", f._sucia);
  ef.classList.toggle("error", !!(f._sucia && f._error));
  if (f._sucia) ef.textContent = f._error ? `No guardado: ${f._error}` : "Guardando…";
  else if (!F.guardando.has(f) && !ef.dataset.fijo) ef.textContent = "";
  const llevar = $(".llevar", el);
  llevar.disabled = f.estado === "descartada";
  llevar.textContent = f.en_escena ? "Ver en escena" : "Llevar a escena";
  llevar.title = f.estado === "descartada" ? "Está descartada: elígela antes"
    : f.en_escena ? "Ya hay un trozo con voz que la cubre: lo muestra en Escenas"
      : "Crea en este segmento un trozo con voz que la cubre y lo muestra en Escenas";
  // barra
  const v = ventanaFrase(f);
  f._ventana = v;
  situar($(".rango", el), f._ini, f._fin, v);
  situar($(".auto", el), f.inicio_auto_s, f.fin_auto_s, v);
  $(".auto", el).title = `Límites automáticos ${num(f.inicio_auto_s, 2)}–${num(f.fin_auto_s, 2)} s`;
  $(".l-ini", el).textContent = seg(v.a, 1);
  $(".l-fin", el).textContent = seg(v.b, 1);
}

function escucharFrase(f, desde) {
  if (!f.proxy) return;
  const cont = $(".reproductor", f._el);
  const a = activarVideo({
    cont, proxy: f.proxy, desde: desde !== undefined ? desde : Math.max(0, f._ini - f._lead),
    rango: () => ({ a: Math.max(0, f._ini - f._lead), b: f._fin + f._cola }),
    alTiempo: t => moverCabezal(f._el, f._ventana || ventanaFrase(f), t),
    alParar: () => { reposoFrase(f, cont); $(".cabezal", f._el).style.display = "none"; $(".l-pos", f._el).textContent = ""; },
  });
  a.frase = f;
}

function limiteFrase(f, campo, valor, inmediato = false) {
  valor = redondear(limitar(valor, 0, f.duracion_clip_s || Infinity));
  if (campo === "inicio_s") f._ini = valor; else f._fin = valor;
  if (st.activo && st.activo.frase === f) {
    st.activo.video.currentTime = campo === "inicio_s" ? Math.max(0, f._ini - f._lead) : Math.max(f._ini, f._fin - 1.5);
  }
  tocadaFrase(f, inmediato);
}

function tocadaFrase(f, inmediato = false) {
  f._ediciones = (f._ediciones || 0) + 1;
  f._sucia = f._ini !== f.inicio_s || f._fin !== f.fin_s;
  delete f._el.querySelector(".estado-fila").dataset.fijo;
  pintarFrase(f);
  marcarFrasesGuardadas();
  if (f._sucia) programarGuardado("frases", inmediato);
}

function marcarFrasesGuardadas(texto) {
  const sucias = F.frases.filter(f => f._sucia || f._estadoPend !== undefined);
  const fallida = sucias.find(f => f._error);
  estadoPestana("frases", !sucias.length ? (texto || "") : fallida ? `No guardado: ${fallida._error}` : "Guardando…");
  pintarPestanas();
}

function mensajeFrase(f, errs, texto) {
  lista($(".trozo-errores", f._el), errs);
  const ef = $(".estado-fila", f._el);
  if (texto !== undefined) { ef.textContent = texto; ef.dataset.fijo = "1"; }
}

/** Los guardados de frases van de uno en uno en toda la pestaña: frases.json es un solo fichero con una sola `rev`, y
 * dos en vuelo a la vez harían que el segundo llegara con la `rev_base` del primero. */
async function enviarFrase(f, cuerpo) {
  const ed = f._ediciones || 0;                    // lo tocado desde aquí (ya se armó `cuerpo`) no está en el envío
  const espera = (F.enCola || 0) > 0 ? F.cadena : null;     // sin otro en vuelo, sale en el acto
  F.enCola = (F.enCola || 0) + 1;
  let soltar;
  F.cadena = new Promise(r => { soltar = r; });
  try {
    if (espera) await espera;
    return await enviarFraseYa(f, cuerpo, ed);
  } finally {
    F.enCola--;
    soltar();
  }
}

/** POST /api/frases/<id>; actualiza la frase con la respuesta. -> true si se guardó. */
async function enviarFraseYa(f, cuerpo, ed) {
  if (F.conflicto && !F.forzar) {                     // cambió fuera: se espera la decisión de Arturo
    if (cuerpo.estado !== undefined) f._estadoPend = cuerpo.estado;
    return false;
  }
  const conrev = conRev("frases", cuerpo);
  if (!conrev) {                                      // sin `rev` no se guarda sin protección
    if (cuerpo.estado !== undefined) f._estadoPend = cuerpo.estado;
    f._error = SIN_REV; mensajeFrase(f, [SIN_REV]);
    return false;
  }
  F.guardando.add(f); pintarFrase(f);
  try {
    const { status, d } = await pedir("POST", `/api/frases/${encodeURIComponent(f.id)}`, conrev);
    if (!F.frases.includes(f)) return false;          // se recargó la lista mientras tanto
    if (tratarRev("frases", status, d)) {
      f._error = CAMBIADO_FUERA;
      if (cuerpo.estado !== undefined) f._estadoPend = cuerpo.estado;      // sigue pendiente: «Guardar de todos modos» lo reenvía
      mensajeFrase(f, [CAMBIADO_FUERA]);
      return false;
    }
    if (status !== 200) { const es = errores(d, status); f._error = es.join("; "); mensajeFrase(f, es); return false; }
    f._error = null;
    const r = d.frase;
    f.estado = r.estado || "propuesta";
    const tocadaEntretanto = (f._ediciones || 0) !== ed;
    if ("inicio_s" in cuerpo || "fin_s" in cuerpo) {
      f.inicio_s = r.inicio_s; f.fin_s = r.fin_s;
      if (!tocadaEntretanto) { f._ini = r.inicio_s; f._fin = r.fin_s; }   // si no, se quedan los límites nuevos
      f.desde_s = redondear(f.inicio_s - f._lead); f.hasta_s = redondear(f.fin_s + f._cola);
      if (r.inicio_auto_s != null) f.inicio_auto_s = r.inicio_auto_s;
      if (r.fin_auto_s != null) f.fin_auto_s = r.fin_auto_s;
      f.ajustada = true;
      f._sucia = f._ini !== f.inicio_s || f._fin !== f.fin_s;
    }
    mensajeFrase(f, [], f._sucia ? "Guardando…" : "Guardado");
    return true;
  } catch (e) {
    f._error = "sin conexión con el servidor";
    mensajeFrase(f, [f._error]);
    return false;
  } finally {
    F.guardando.delete(f);
    if (f._el) { pintarFrase(f); filtrarFrases(); }
    pintarInfoFrases();
    marcarFrasesGuardadas();
  }
}

/** Cola por frase: estado y límites van de uno en uno; cada turno toma lo último (estado pedido y límites en pantalla). */
function colaFrase(f, estado) {
  if (estado !== undefined) f._estadoPend = estado;
  const previo = f._turno;
  const turno = (previo ? previo.then(() => turnoFrase(f)) : new Promise(r => r(turnoFrase(f)))).catch(() => false);
  f._turno = turno;
  turno.then(() => { if (f._turno === turno) f._turno = null; });
  return turno;
}

function turnoFrase(f) {
  const cuerpo = {};
  if (f._estadoPend !== undefined) {
    if (f._estadoPend !== f.estado) cuerpo.estado = f._estadoPend;
    f._estadoPend = undefined;
  }
  if (f._sucia) {
    if (!(f._fin > f._ini)) {
      f._error = "el fin tiene que ir después del inicio";
      mensajeFrase(f, [f._error]); pintarFrase(f); marcarFrasesGuardadas();
      return false;
    }
    cuerpo.inicio_s = f._ini; cuerpo.fin_s = f._fin;
  }
  if (!Object.keys(cuerpo).length) return true;
  return enviarFrase(f, cuerpo);
}

function estadoFrase(f, estado) {
  if (estado === f.estado && f._estadoPend === undefined) return;
  colaFrase(f, estado);
}

function guardarFrase(f) {
  if (!f._sucia && f._estadoPend === undefined) return f._turno || Promise.resolve(true);
  return colaFrase(f);
}

async function guardarFrases() {
  const sucias = F.frases.filter(f => f._sucia || f._estadoPend !== undefined);
  if (!sucias.length) return;
  let fallos = 0;
  for (const f of sucias) if (!(await guardarFrase(f))) fallos++;
  marcarFrasesGuardadas(fallos ? "" : "Guardado");
  lista($("#fra-errores"), []);
}

/** Trozo de voz que cubre la frase (y las que solape) con los compases justos, como propuesta._rango_voz.
 * -> {entrada_s, salida_s} o un mensaje de por qué no se puede. */
function rangoVoz(f, d) {
  const dur = f.duracion_clip_s;
  if (!dur) return "no se sabe cuánto dura el clip";
  const N = compasesDe(d);
  let fa = f.desde_s, fb = f.hasta_s;
  for (let it = 0; it < 10; it++) {
    let n = 1;
    while (n <= N && minCompasesDe(d, n) < fb - fa - EPS) n++;
    if (n > N) return "la frase no cabe en el tramo de música";
    const largo = maxCompasesDe(d, n) + MARGEN_2C;
    if (largo > dur + EPS) return `el clip (${seg(dur)}) es más corto que ${plural(n, "compás", "compases")} del tramo`;
    const e = limitar((fa + fb) / 2 - largo / 2, 0, dur - largo);
    const vs = (d.voces || []).filter(v => v.archivo === f.archivo && v.inicio_s < e + largo && v.fin_s > e);
    if (!vs.length) return { entrada_s: e, salida_s: e + largo };
    const ca = Math.min(...vs.map(v => v.desde_s)), cb = Math.max(...vs.map(v => v.hasta_s));
    if (ca >= fa - EPS && cb <= fb + EPS) return { entrada_s: e, salida_s: e + largo };
    fa = Math.min(fa, ca); fb = Math.max(fb, cb);
  }
  return "no se encuentra un rango que cubra la frase sin cortar otra";
}

/** Crea en el segmento un trozo con voz que cubre la frase y lo muestra en Escenas (sin guardar: el contador dice
 * cómo queda y se guarda allí). Si ya hay uno, solo lo muestra. */
async function llevarAEscena(f) {
  await vaciarGuardados("frases");                    // los límites retocados, antes
  if (f._sucia && !(await guardarFrase(f))) return;
  if (!(await puedeDejar("Ir a Escenas"))) return;
  const sid = F.sid;
  await irA("escenas", sid, {
    preguntar: false,
    alCargar: () => {
      if (E.sid !== sid || !E.datos) return;
      const cubre = tz => tz.archivo === f.archivo && tz.voz && tz.estado !== "descartado"
        && tz.entrada_s < f.fin_s && tz.salida_s > f.inicio_s;
      let tz = E.trozos.find(cubre);
      if (!tz) {
        if (!hayTramo()) { mensajesEscenas(["No se puede llevar la frase a escena: el segmento no tiene tramo de música."], []); return; }
        const r = rangoVoz(f, E.datos);
        if (typeof r === "string") { mensajesEscenas([`No se puede llevar «${f.texto}» a escena: ${r}.`], []); return; }
        tz = nuevoTrozo(f, r.entrada_s, r.salida_s, { voz: true, origen: "frase" });
        tz.texto = f.texto;
        E.trozos.push(tz);
        ordenar();
        pintarListaEscenas();
        tocado(true);
      }
      tz._el.classList.add("resaltado");                 // resalta un momento la tarjeta
      setTimeout(() => tz._el && tz._el.classList.remove("resaltado"), 2000);
      tz._el.scrollIntoView({ behavior: "smooth", block: "center" });
    },
  });
}

// =================================================================================================================
// Fotos
// =================================================================================================================

const P = st.fot;

async function cargarFotos(sid, nav) {
  const seq = ++P.seqCarga;
  lista($("#fot-errores"), []); lista($("#fot-avisos"), []);
  if (sid === null) {
    P.sid = null; P.datos = null; P.fotos = []; P.final = null;
    $("#fot-info").textContent = ""; $("#fot-suma").textContent = "—"; $("#fot-balance").textContent = ""; $("#fot-ajustar").hidden = true;
    vacioPanel($("#fot-elegidas"), "No hay segmentos de fotos."); $("#fot-libres").textContent = "";
    return;
  }
  const r = await pedirSeguro("GET", `/api/fotos/${encodeURIComponent(sid)}`);
  if (seq !== P.seqCarga || !vigente(nav)) return;
  if (r.status !== 200) {
    P.sid = null; P.datos = null;
    lista($("#fot-errores"), [`No se pudo cargar el segmento «${sid}»:`].concat(errores(r.d, r.status)));
    $("#fot-elegidas").textContent = ""; $("#fot-libres").textContent = "";
    return;
  }
  const d = r.d;
  P.sid = sid; P.datos = d;
  adoptarRev("fotos", d);
  P.porNombre = new Map(d.candidatas.map(c => [c.archivo, c]));
  P.fotos = d.fotos.slice(); P.final = d.final; P.cpf = d.compases_por_foto || 2;
  P.giros = Object.assign({}, d.giros || {});
  fijarFinal();
  $("#fot-cpf").value = P.cpf;
  lista($("#fot-avisos"), d.avisos || []);
  marcarFotos(d.guardado ? "" : "Sin guardar", false);
  pintarFotos();
}

/** La «de cierre» va siempre la última (como en fotos.plan); sin ella, la última elegida. */
function fijarFinal() {
  if (!P.fotos.length) { P.final = null; return; }
  if (!P.fotos.includes(P.final)) P.final = P.fotos[P.fotos.length - 1];
  P.fotos = P.fotos.filter(n => n !== P.final).concat([P.final]);
}

function marcarFotos(texto, sucio) {
  P.sucio = sucio;
  estadoPestana("fotos", texto);
  pintarPestanas();
}

function tocadoFotos(inmediato = true) {
  P.ediciones++;
  fijarFinal();
  marcarFotos("Guardando…", true);
  programarGuardado("fotos", inmediato);
  lista($("#fot-errores"), []);
  pintarFotos();
}

/** Cuántas fotos caben en el tramo a N compases: n caben si (n − 1)·N + 1 ≤ compases del tramo. */
function cabenFotos(compasesTramo, cpf) { return compasesTramo >= 1 ? Math.floor((compasesTramo - 1) / cpf) + 1 : 0; }

function pintarInfoFotos() {
  const d = P.datos, info = $("#fot-info");
  info.textContent = "";
  const partes = [];
  if (d.tramo_error) partes.push(`sin tramo de música (${d.tramo_error})`);
  else partes.push(`«${d.cancion}»`, `${mmss(d.inicio_s)}–${mmss(d.fin_s)}`, plural(d.compases_tramo, "compás", "compases"));
  partes.push(`${plural(d.candidatas.length, "candidata", "candidatas")}`);
  info.append(partes.join(" · "));
}

function pintarContadorFotos() {
  const d = P.datos, n = P.fotos.length, suma = $("#fot-suma"), bal = $("#fot-balance");
  bal.className = "balance"; bal.title = "";
  $("#fot-ajustar").hidden = true;
  if (d.tramo_error) {
    suma.textContent = `${plural(n, "foto elegida", "fotos elegidas")} · sin tramo de música`;
    bal.textContent = "Elige el tramo en Música"; bal.classList.add("mal");
    return Infinity;
  }
  const caben = cabenFotos(d.compases_tramo, P.cpf);
  const necesarios = n ? (n - 1) * P.cpf + 1 : 0;
  suma.textContent = `${n} de ${plural(caben, "foto", "fotos")}`;
  suma.title = `Ocupan ${plural(necesarios, "compás", "compases")} de ${d.compases_tramo}`;
  if (!n) { bal.textContent = "Elige alguna foto"; bal.classList.add("falta"); }
  else if (n > caben) { bal.textContent = `Sobran ${plural(n - caben, "foto", "fotos")}`; bal.classList.add("sobra"); }
  else {
    // la de cierre dura desde su compás hasta el final del tramo
    const durFinal = (d.compases_tramo - (n - 1) * P.cpf) * d.compas_s;
    bal.textContent = "Caben"; bal.title = `La de cierre dura unos ${seg(durFinal)}`; bal.classList.add("ok");
  }
  // sobran fotos, o la de cierre se queda mucho más que las demás
  $("#fot-ajustar").hidden = !n || (n <= caben && d.compases_tramo - necesarios < 2 * P.cpf);
  return caben;
}

function miniatura(c) {
  const m = document.createElement("div");
  m.className = "miniatura";
  if (c && c.hoja && c.celda) {
    const { col, fila, cols, filas } = c.celda;
    const img = document.createElement("div");          // capa aparte: se gira sin girar las etiquetas
    img.className = "mini-img";
    img.style.backgroundImage = `url("${url(c.hoja)}")`;
    img.style.backgroundSize = `${cols * 100}% ${filas * 100}%`;
    img.style.backgroundPosition = `${cols > 1 ? col / (cols - 1) * 100 : 0}% ${filas > 1 ? fila / (filas - 1) * 100 : 0}%`;
    img.style.transform = transformGiro(giroDe(c.archivo), 9 / 16);
    m.append(img);
  } else m.textContent = "sin miniatura";
  return m;
}

// --- giro y zoom de las fotos ----------------------------------------------------------------------------------------

function giroDe(nombre) { return (P.giros && P.giros[nombre]) || 0; }

/** rotate(g) y, si queda de lado, reducida por `escala` para que quepa en el mismo hueco. */
function transformGiro(g, escala) {
  return g % 180 ? `rotate(${g}deg) scale(${escala})` : (g ? `rotate(${g}deg)` : "");
}

function girar(nombre, paso) {
  P.giros = P.giros || {};
  P.giros[nombre] = ((giroDe(nombre) + paso) % 360 + 360) % 360;
  if (!P.giros[nombre]) delete P.giros[nombre];
  tocadoFotos();
  if (P.zoom === nombre) pintarZoom();
}

/** El nombre de un archivo sin carpeta ni extensión. */
function nombreSinExt(a) { return String(a).split("/").pop().replace(/\.[^.]+$/, ""); }

/** Un icono de estudio.css (`.ico.<nombre>`), del color del texto. */
function icono(nombre) {
  const i = document.createElement("span");
  i.className = `ico ${nombre}`;
  return i;
}

/** Deja un botón en su símbolo. La palabra se queda dentro, invisible, y en el globo de ayuda. */
function soloIcono(boton, dibujo, texto, titulo) {
  boton.className = `${boton.className || ""} solo-ico`.trim();
  boton.textContent = texto; boton.append(icono(dibujo));
  boton.setAttribute("aria-label", texto);
  boton.title = titulo ? `${texto}. ${titulo}` : texto;
  return boton;
}

/** El texto que acompaña a un icono: suelto dentro de un botón flex no se podría centrar (véase `.rotulo` en estudio.css). */
function rotulo(texto) {
  const s = document.createElement("span");
  s.className = "rotulo"; s.textContent = texto;
  return s;
}

/** Los botones de verla en grande y girarla de una tarjeta de foto (no la añaden ni la arrastran). */
function botonesVista(nombre, c) {
  const caja = document.createElement("div");
  caja.className = "botones-foto";
  const b = (dibujo, titulo, accion, desactivado) => {
    const x = document.createElement("button");
    x.type = "button"; x.className = "ico-btn"; x.append(icono(dibujo)); x.title = titulo; x.setAttribute("aria-label", titulo); x.disabled = !!desactivado;
    x.addEventListener("click", ev => { ev.stopPropagation(); accion(); });
    x.addEventListener("keydown", ev => ev.stopPropagation());
    x.draggable = false;
    caja.append(x);
  };
  b("lupa", "Verla en grande", () => abrirZoom(nombre), !(c && c.id && c.en_catalogo !== false));
  b("girar-izq", "Girar 90° a la izquierda", () => girar(nombre, -90));
  b("girar-der", "Girar 90° a la derecha", () => girar(nombre, 90));
  return caja;
}

function abrirZoom(nombre) {
  P.zoom = nombre;
  pintarZoom();
  $("#zoom-foto").hidden = false;
  $("#zoom-cerrar").focus();
}

function cerrarZoom() { P.zoom = null; $("#zoom-foto").hidden = true; }

/** Las fotos en el orden en que se ven en la pestaña (elegidas y luego el resto), para pasar con ← →. */
function ordenZoom() {
  return P.fotos.concat(P.datos.candidatas.map(c => c.archivo).filter(n => !P.fotos.includes(n)));
}

function pintarZoom() {
  const nombre = P.zoom, c = P.porNombre.get(nombre);
  if (!nombre || !c) return cerrarZoom();
  const img = $("#zoom-img"), g = giroDe(nombre);
  const src = url(`vistas/${c.id}.jpg`);
  if (img.dataset.src !== src) { img.dataset.src = src; img.src = src; }
  img.classList.toggle("de-lado", g % 180 !== 0);
  img.style.transform = g ? `rotate(${g}deg)` : "";
  const i = ordenZoom().indexOf(nombre);
  $("#zoom-titulo").textContent = `${nombre} · ${[textoDia(c.dia), hora(c.fecha)].filter(Boolean).join(" · ")}`
    + (P.fotos.includes(nombre) ? ` · elegida (${P.fotos.indexOf(nombre) + 1})` : "");
  $("#zoom-desc").textContent = c.descripcion || "";
  $("#zoom-ant").disabled = i <= 0;
  $("#zoom-sig").disabled = i >= ordenZoom().length - 1;
}

function pasarZoom(d) {
  const orden = ordenZoom(), i = orden.indexOf(P.zoom) + d;
  if (i >= 0 && i < orden.length) { P.zoom = orden[i]; pintarZoom(); }
}

document.addEventListener("keydown", ev => {
  if (!P.zoom || $("#zoom-foto").hidden) return;
  const acciones = { Escape: cerrarZoom, ArrowLeft: () => pasarZoom(-1), ArrowRight: () => pasarZoom(1) };
  if (acciones[ev.key]) { ev.preventDefault(); ev.stopPropagation(); acciones[ev.key](); }
}, true);

function tarjetaFoto(nombre, i, caben) {
  const c = P.porNombre.get(nombre) || { archivo: nombre, en_catalogo: false };
  const el = document.createElement("article");
  el.className = "foto";
  el.append(miniatura(c));
  const pie = document.createElement("div");
  pie.className = "pie";
  if (i !== null) { const n = document.createElement("span"); n.className = "n"; n.textContent = `${i + 1}.`; pie.append(n); }
  const nom = document.createElement("span"); nom.className = "nombre"; nom.textContent = nombre;
  const cuando = document.createElement("span"); cuando.className = "cuando";
  cuando.textContent = [textoDia(c.dia), hora(c.fecha)].filter(Boolean).join(" · ");
  pie.append(nom, cuando);
  el.append(pie);
  if (c.descripcion) { const p = document.createElement("p"); p.className = "desc"; p.textContent = c.descripcion; el.append(p); }
  const botones = botonesVista(nombre, c);
  const problemas = [];
  if (c.en_catalogo === false) problemas.push("no está en el catálogo");
  else if (c.en_material === false) problemas.push("ya no está en el material del segmento");
  if (problemas.length) { const p = document.createElement("p"); p.className = "problema"; p.textContent = problemas.join("; "); el.append(p); }
  el.append(botones);
  if (i === null) {
    el.classList.add("libre");
    el.title = "Clic: añadirla a las elegidas";
    el.tabIndex = 0;
    const anadir = () => { P.fotos.splice(Math.max(0, P.fotos.length - 1), 0, nombre); if (!P.final) P.final = nombre; tocadoFotos(); };
    el.addEventListener("click", anadir);
    el.addEventListener("keydown", ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); anadir(); } });
    return el;
  }
  el.classList.add("elegida");
  const esFinal = nombre === P.final;
  if (i >= caben) { el.classList.add("no-cabe"); el.title = "No cabe en el tramo"; }
  if (esFinal) {
    el.classList.add("de-cierre");
    const e = document.createElement("span"); e.className = "etiqueta-cierre"; e.textContent = "De cierre";
    $(".miniatura", el).append(e);
  }
  const boton = (texto, titulo, accion, desactivado, dibujo) => {
    const b = document.createElement("button");
    if (dibujo) { b.className = "ico-btn"; b.append(icono(dibujo)); b.setAttribute("aria-label", texto); } else b.textContent = texto;
    b.type = "button"; b.title = titulo; b.disabled = !!desactivado;
    b.addEventListener("click", ev => { ev.stopPropagation(); accion(); });
    botones.append(b);
  };
  const ultimaMovible = P.fotos.length - 2;           // la de cierre no se mueve
  boton("Antes", "Ponerla antes", () => mover(i, i - 1), esFinal || i === 0, "izquierda");
  boton("Después", "Ponerla después", () => mover(i, i + 1), esFinal || i >= ultimaMovible, "derecha");
  const hueco = document.createElement("span"); hueco.className = "hueco"; botones.append(hueco);
  if (!esFinal) boton("De cierre", "De cierre: la que se mantiene al final (~12 s)", () => { P.final = nombre; tocadoFotos(); }, false, "bandera");
  boton("Quitar", "Quitarla de las elegidas", () => {
    P.fotos = P.fotos.filter(n => n !== nombre);
    if (P.final === nombre) P.final = null;
    tocadoFotos();
  }, false, "cerrar");
  // arrastrar para ordenar (la de cierre se queda la última)
  el.draggable = !esFinal;
  el.dataset.i = i;
  el.addEventListener("dragstart", ev => {
    P.arrastre = i; el.classList.add("arrastrando");
    ev.dataTransfer.effectAllowed = "move";
    try { ev.dataTransfer.setData("text/plain", String(i)); } catch (e) { /* nada */ }
  });
  el.addEventListener("dragend", () => { P.arrastre = null; el.classList.remove("arrastrando"); limpiarSoltar(); });
  el.addEventListener("dragover", ev => {
    if (P.arrastre === null) return;
    ev.preventDefault();
    const r = el.getBoundingClientRect(), despues = !esFinal && ev.clientX > r.left + r.width / 2;
    limpiarSoltar();
    el.classList.add(despues ? "soltar-despues" : "soltar-antes");
  });
  el.addEventListener("dragleave", () => el.classList.remove("soltar-antes", "soltar-despues"));
  el.addEventListener("drop", ev => {
    if (P.arrastre === null) return;
    ev.preventDefault();
    const despues = el.classList.contains("soltar-despues"), de = P.arrastre;
    limpiarSoltar();
    let a = i + (despues ? 1 : 0);
    if (de < a) a--;
    P.arrastre = null;
    mover(de, a);
  });
  return el;
}

function limpiarSoltar() { for (const x of $$("#fot-elegidas .foto")) x.classList.remove("soltar-antes", "soltar-despues"); }

function mover(de, a) {
  a = limitar(a, 0, P.fotos.length - 1);
  if (de === a) return;
  const [n] = P.fotos.splice(de, 1);
  P.fotos.splice(a, 0, n);
  tocadoFotos();
}

/** Hace `fn` sin que lo que se está viendo se mueva del sitio: al elegir una foto crecen las elegidas y cambia el alto de la barra, y WebKitGTK no
 * lo compensa (Chromium sí). */
function sinSalto(fn) {
  const libres = $("#fot-libres"), sitio = e => e.getBoundingClientRect().top;
  if (st.pestana !== "fotos") return fn();
  const fijo = sitio(libres) < window.innerHeight * 0.7 ? libres : $("#fot-elegidas"), antes = sitio(fijo);
  fn();
  const salto = sitio(fijo) - antes;
  if (Math.abs(salto) >= 1) window.scrollBy(0, salto);
}

/** Deja en `caja` esas tarjetas y en ese orden, tocando solo las que cambian. */
function ponerTarjetas(caja, tarjetas) {
  const quedan = new Set(tarjetas);
  for (const el of [...caja.children]) if (!quedan.has(el)) el.remove();
  let sitio = caja.firstElementChild;
  for (const el of tarjetas) if (el === sitio) sitio = sitio.nextElementSibling; else caja.insertBefore(el, sitio);
}

/** Las tarjetas se guardan y solo se rehacen las que enseñan algo distinto: con cientos de fotos, rehacerlas todas paraba la pantalla en cada clic. */
function pintarFotos() {
  if (!P.datos) return;
  if (P.tarjetasDe !== P.datos) { P.tarjetasDe = P.datos; P.tarjetas = new Map(); }
  const elegidas = new Set(P.fotos);
  const tarjeta = (n, i, caben) => {
    const firma = i === null ? `${giroDe(n)}` : [giroDe(n), i, i >= caben, n === P.final, i >= P.fotos.length - 2].join();
    const clave = `${i === null ? "libre" : "elegida"} ${n}`, t = P.tarjetas.get(clave);
    if (t && t.firma === firma) return t.el;
    const el = tarjetaFoto(n, i, caben);
    P.tarjetas.set(clave, { firma, el });
    return el;
  };
  sinSalto(() => {
    pintarInfoFotos();
    const caben = pintarContadorFotos();
    ponerTarjetas($("#fot-elegidas"), P.fotos.map((n, i) => tarjeta(n, i, caben)));
    ponerTarjetas($("#fot-libres"), P.datos.candidatas.filter(c => !elegidas.has(c.archivo)).map(c => tarjeta(c.archivo, null, caben)));
  });
}

async function guardarFotos() {
  if (P.sid === null || P.guardando) return;
  const sid = P.sid, ed = P.ediciones;
  P.guardando = true;
  try {
    const giros = Object.fromEntries(Object.entries(P.giros || {}).filter(([, g]) => g));
    const cuerpo = { fotos: P.fotos.slice(), final: P.fotos.length ? P.final : null, compases_por_foto: P.cpf, giros };
    const conrev = conRev("fotos", cuerpo);
    if (!conrev) { marcarFotos(SIN_REV, true); return; }
    const { status, d } = await pedir("POST", `/api/fotos/${encodeURIComponent(sid)}`, conrev);
    if (sid !== P.sid) return;
    if (tratarRev("fotos", status, d)) return;
    if (status === 200) {
      if (P.ediciones === ed) marcarFotos("Guardado", false);
      else marcarFotos("Guardando…", true);
      sinSalto(() => { lista($("#fot-errores"), []); lista($("#fot-avisos"), d.avisos || []); });
    } else {
      const es = errores(d, status);
      marcarFotos(`No guardado: ${es[0] || "corrige los errores"}`, true);
      lista($("#fot-errores"), es);
    }
  } catch (e) {
    marcarFotos("No guardado: sin conexión con el servidor", true);
  } finally {
    P.guardando = false;
  }
}

// =================================================================================================================
// Línea de tiempo: el montaje con lo guardado, reproducido con los proxies (sin render)
// =================================================================================================================

const L = { pila: { hay_deshacer: undefined, hay_rehacer: false }, datos: null, items: [], total: 0, t: 0, jugando: false, t0: 0, reloj0: 0, raf: 0, cargado: new Map(),
            audioSeg: null, seqCarga: 0, seleccion: new Set(), ancla: null,
            delante: null, cambio: null, gracia: 0, forzar: false,
            adelanto: null,                  // el <video> del clip siguiente, ya en marcha detrás justo antes de su corte (será L.cambio)
            latencias: [],                   // s que tardaron en dar imagen los últimos vídeos adelantados
            arranque: null,                  // tras ▶ o un salto sonando: el reloj espera a que suene la música {desde, colocada, ref}
            musica: { seg: null, ct: NaN, visto: 0, muestras: [] },     // lo último leído de la música, para que el reloj la siga
            ajustado: true,       // «Ajustar» es el zoom por defecto: todo el montaje cabe en el ancho
            iconoJugando: undefined,         // el estado que muestra el botón ▶/⏸ (solo se toca el DOM al cambiar)
            pistas: { v1: { oculta: false }, a1: { silencio: false }, a2: { silencio: false } },   // solo la vista previa (nunca el render)
            marcas: { a: null, b: null },    // entrada y salida sobre la regla (s; siempre a < b); solo la vista previa
            bucle: false,                    // 🔁: al llegar a la marca de salida, vuelve a la de entrada (único mecanismo de bucle de la Línea)
            pintado: 0, PINTAR_MS: 28,       // cuándo se pintó por última vez y cada cuánto, como poco, sonando (ver sobraPintar)
            tPrev: null,                     // el instante del fotograma anterior al reproducir (para detectar que se cruza la salida)
            medidor: { musica: NaN, voz: NaN },              // lo último escrito en el medidor (solo se toca el DOM al cambiar)
            efNegro: 0, veloListo: false,                    // el negro puesto en el velo del fundido y si tiene `will-change`
            xDelante: null, relevo: null,                    // lo que enseña el elemento de delante, y el cambio a una foto o desde ella que aún carga
            espera: null };                                  // un salto en el clip de delante que aún no tiene su fotograma
const DUCK = Math.pow(10, -14 / 20);   // la música baja 14 dB bajo las voces (como el render)
const FUNDIDO_ENTRADA = 0.4, FUNDIDO_SALIDA = 3.0, DERIVA_MAX = 0.3;
const DERIVA_VIDEO = 0.5, GRACIA_MS = 1000, CAMBIO_MAX_MS = 1500;   // vídeo: deriva tolerada, arranque sin seeks, tope de espera del cambio
const ADELANTO_CORTE = { defecto: 0.1, min: 0.05, max: 0.16 };     // s: cuánto antes de su corte recibe play() el clip siguiente (ver adelantoCorte)
const ESPERA_VIDEO_MS = 40;           // con música, el vídeo arranca un poco después que ella, que tarda más en sonar
const ARRANQUE_MAX_MS = 600;          // lo que el reloj espera, como mucho, a que la música suene de verdad
const AJUSTE_RELOJ = 0.05, MUESTRAS_MUSICA = 15;     // el reloj se acerca a la música a un 5 % como mucho, según la mediana de sus lecturas

/** Ganancia lineal de un clip con el sonido en `db` (de −30 a 0; −30 es «Silencio»). */
function gananciaDb(db) { return db <= -30 ? 0 : Math.pow(10, db / 20); }

/** Los dB en el segundo `s` del volumen con puntos ([[s, dB], …], en orden): entre dos, en línea recta; fuera, el del extremo. Como volumen.en. */
function volDb(puntos, s) {
  if (!puntos || !puntos.length) return 0;
  if (s <= puntos[0][0]) return puntos[0][1];
  for (let k = 1; k < puntos.length; k++) {
    const b = puntos[k];
    if (s < b[0]) { const a = puntos[k - 1]; return a[1] + (b[1] - a[1]) * (s - a[0]) / (b[0] - a[0]); }
  }
  return puntos[puntos.length - 1][1];
}
function volPunto(puntos, s) { return puntos && puntos.length ? gananciaDb(volDb(puntos, s)) : 1; }

/** Lo que sube o baja la pista `k` (musica, voz, ambiente) en todo el montaje, como mezcla.py. Un <audio> no pasa de su volumen: si alguna sube, aquí
 * bajan las demás, que es lo mismo pero más flojo. */
const SIN_MEZCLA = {};
function mezGanancia(k) {
  const d = L.datos, m = (d && d.mezcla) || SIN_MEZCLA;
  if (mezGanancia.de !== m || mezGanancia.items !== L.items) {
    const sube = { musica: m.musica || 0, voz: m.voz || 0, ambiente: m.ambiente || 0 }, mas = { musica: 0, voz: 0, ambiente: 0 };
    const mira = (pista, puntos) => { for (const [, db] of puntos || []) mas[pista] = Math.max(mas[pista], db); };
    for (const s of (d && d.segmentos) || []) if (s.musica) mira("musica", s.musica.puntos);
    for (const x of L.items) if (x.toma) mira(x.toma.voz || x.toma.ancla === "apertura" ? "voz" : "ambiente", x.toma.volumen_puntos);
    mezGanancia.de = m; mezGanancia.items = L.items;
    mezGanancia.g = { sube: Math.max(0, ...Object.keys(sube).map(p => sube[p] + mas[p])) };
  }
  const c = mezGanancia.g;
  if (c[k] == null) c[k] = (m[k] || 0) <= -30 ? 0 : Math.pow(10, ((m[k] || 0) - c.sube) / 20);
  return c[k];
}

/** El volumen del sonido propio de una toma en el instante `desde` (s del clip original): su volumen_db con los
 * fundidos como rampas lineales, sobre lo que suena de verdad en el render: el rango de la voz (`voz_inicio_s`–
 * `voz_fin_s`) o, en la apertura (o sin rango de voz), toda la toma. Con el fundido en 0 («Automático») valen los de
 * siempre del render: 0,1 s al entrar y 0,4 al salir en la apertura, 0,05 s en la voz. Solo aritmética. */
function volumenToma(tm, desde) {
  const db = tm.volumen_db || 0;
  if (tm._db !== db) { tm._db = db; tm._g = gananciaDb(db); }
  const ap = tm.ancla === "apertura";
  const a = ap || tm.voz_inicio_s == null ? tm.entrada_s : tm.voz_inicio_s;
  const b = ap || tm.voz_fin_s == null ? tm.salida_s : tm.voz_fin_s;
  const vel = velDe(tm), dur = (b - a) / vel;
  const g = tm._g * volPunto(tm.volumen_puntos, desde);
  if (!(dur > 0)) return g;
  // entre dos trozos seguidos de la apertura no se apaga: se empalma, como render.JUNTA_S
  const fe = Math.min(tm.fundido_entrada_s > 0 ? tm.fundido_entrada_s : tm.junta && tm.junta !== "salida" ? 0.03 : ap ? 0.1 : 0.05, dur);
  const fs = Math.min(tm.fundido_salida_s > 0 ? tm.fundido_salida_s : tm.junta && tm.junta !== "entrada" ? 0.03 : ap ? 0.4 : 0.05, dur);
  return g * Math.min(1, Math.max(0, (desde - a) / vel / fe), Math.max(0, (b - desde) / vel / fs));
}

/** Cuánto baja la música mientras habla esta toma: su duck_db (−14 por defecto, como el render). */
function duckToma(tm) {
  const db = tm.duck_db == null ? -14 : tm.duck_db;
  if (tm._dk !== db) { tm._dk = db; tm._dg = Math.pow(10, db / 20); }
  return tm._dg;
}

// --- efectos de la vista previa: constantes y fórmulas del motor (montador/elecciones.py, fotos.py y render.py) --------
// Un test (tests/test_estudio_js.py) lee los valores de Python y comprueba que coinciden con éstos. La vista previa
// es una aproximación: el render es la referencia.
const EFECTOS_CONST = {
  NIVEL_DEFECTO_DB: -12,     // sonido ambiente: nivel respecto a la música si el trozo no dice otro (elecciones.NIVEL_DEFECTO_DB)
  NIVEL_MIN_DB: -30,         // y su rango, de −30 a 0 dB (elecciones.NIVEL_MIN_DB)
  FUNDIDO_AMBIENTE_S: 0.2,   // fundido del ambiente al entrar y al salir de la toma (render.FUNDIDO_AMBIENTE_S)
  ZOOM_PCT_DEFECTO: 8,       // zoom: escala final respecto a la inicial, en % (elecciones.ZOOM_PCT_DEFECTO)
  ZOOM_PCT_MIN: 2,
  ZOOM_PCT_MAX: 20,
  FUNDIDO_IMG_MAX_S: 1,      // fundido de imagen desde y hacia negro: de 0 a 1 s (elecciones.FUNDIDO_IMG_MAX_S)
  ZOOM_POR_S: 0.008,         // zoom lento de las fotos sin zoom propio (fotos.ZOOM_POR_S)
};

/** Factor de zoom de la imagen en el instante `t` de una toma de `d` s: acercar 1 → 1 + pct/100, alejar al revés;
 * «ninguno» (o cualquier otro) deja 1. */
function factorZoom(modo, pct, t, d) {
  const p = (pct > 0 ? pct : EFECTOS_CONST.ZOOM_PCT_DEFECTO) / 100, k = d > 0 ? limitar(t / d, 0, 1) : 0;
  return modo === "acercar" ? 1 + p * k : modo === "alejar" ? 1 + p * (1 - k) : 1;
}

/** Opacidad (0–1) de la imagen en el instante `t` de una toma de `d` s con fundidos desde y hacia negro: rampas lineales;
 * si entre los dos superan la toma, se acotan en proporción. */
function opacidadFundido(t, d, entrada, salida) {
  let fe = entrada > 0 ? entrada : 0, fs = salida > 0 ? salida : 0;
  if (fe + fs > d && fe + fs > 0) { const k = Math.max(d, 0) / (fe + fs); fe *= k; fs *= k; }
  return limitar(Math.min(1, fe > 0 ? t / fe : 1, fs > 0 ? (d - t) / fs : 1), 0, 1);
}

/** Ganancia lineal (0–1) del sonido «ambiente» en el instante `t` de una toma de `d` s: su nivel (dB respecto a la música,
 * que aquí vale `refMusica`) con fundidos de 0,2 s al entrar y al salir. */
function gananciaAmbiente(tm, t, d, refMusica) {
  const db = tm.nivel_db == null ? EFECTOS_CONST.NIVEL_DEFECTO_DB : tm.nivel_db;
  const f = Math.min(EFECTOS_CONST.FUNDIDO_AMBIENTE_S, d / 2);
  const rampa = f > 0 ? Math.min(1, Math.max(0, t / f), Math.max(0, (d - t) / f)) : 1;
  return limitar(refMusica * Math.pow(10, db / 20) * rampa * volPunto(tm.volumen_puntos, tm.volumen_puntos ? tm.entrada_s + t * velDe(tm) : 0), 0, 1);
}

/** El nivel de la música del segmento (lineal, sin sus fundidos ni el ducking): la referencia del ambiente. */
function nivelMusicaRef(seg) {
  const m = seg && seg.musica;
  return m && m.audio ? Math.min(1, Math.pow(10, (m.ganancia_db || 0) / 20)) : 1;
}

/** Los efectos de imagen de `x` (clip o foto) con el cabezal en `t`, o null si no tiene ninguno (un clip sin efectos no
 * hace nada nuevo por fotograma). Vale igual reproduciendo que en pausa: el monitor enseña el efecto en ese punto; en pausa
 * solo se calcula al parar o al mover el cabezal. `z` es null si no hay zoom propio (un vídeo sin zoom o una foto con el
 * zoom lento de siempre); `op` es la opacidad de la imagen. */
function efectoImagen(x, t) {
  const o = x.tipo === "foto" ? x.foto : x.toma;
  const modo = o.zoom || null;
  const conZoom = modo === "acercar" || modo === "alejar" || (modo === "ninguno" && x.tipo === "foto");
  const fe = o.fundido_img_entrada_s > 0 ? o.fundido_img_entrada_s : 0, fs = o.fundido_img_salida_s > 0 ? o.fundido_img_salida_s : 0;
  const mueve = !!(o.encuadre && (o.encuadre.hasta || o.encuadre.sigue));
  if (!conZoom && !fe && !fs && !mueve) return null;
  const d = x.fin - x.ini, tt = limitar(t - x.ini, 0, d);
  return { z: conZoom ? factorZoom(modo, o.zoom_pct, tt, d) : null, op: opacidadFundido(tt, d, fe, fs), ...(mueve ? { u: d > 0 ? tt / d : 0 } : {}) };
}

/** Si lo que tiene cargado `e` ya lleva puesto el encuadre (la copia de un clip) o el fondo y el giro (la vista de una foto): ver corregidos.py. */
function yaEncuadrado(e) { return !!e && !!e.dataset && /-(encuadrada|fondo)\./.test(e.dataset.src || ""); }

/** `v`: el vídeo al que se le va a poner; sin él, para una imagen sin encuadrar. */
function transformVideo(x, ef, v) {
  if (yaEncuadrado(v)) return `scale(${ef && ef.z != null ? ef.z : 1})`;
  if (x.toma.encuadre && typeof encTransforma === "function") return encTransforma(x, (ef && ef.u) || 0, ef && ef.z != null ? ef.z : 1);
  return `scale(${ef && ef.z != null ? escalaToma(x.toma) * ef.z : escalaToma(x.toma)})`;
}

/** `cruda`: para la foto sin el fondo puesto, aunque su vista ya lo lleve. */
function transformFoto(x, t, ef, cruda = false) {
  const f = x.foto, g = f.giro || 0, enc = f.encuadre, fondo = !cruda && /-fondo\./.test(f.corregida || "");
  // sin zoom propio, el lento de siempre (fotos.ZOOM_POR_S), salvo que ya vaya de un encuadre a otro
  const zoom = f.zoom ? (ef && ef.z != null ? ef.z : 1) : enc && enc.hasta ? 1 : 1 + EFECTOS_CONST.ZOOM_POR_S * limitar(t - x.ini, 0, x.fin - x.ini);
  if ((enc || (g % 180 && f.aspecto)) && typeof encTransforma === "function") {
    const u = (ef && ef.u) || 0;
    return encTransforma(fondo ? { tipo: "foto", foto: { encuadre: enc, aspecto: 16 / 9 } } : x, u, zoom);
  }
  return `rotate(${g}deg) scale(${(g % 180 ? 9 / 16 : 1) * zoom})`;
}

/** Los segundos que tarda en aparecer sobre el anterior (fundido encadenado); con un fundido desde negro no cuenta (como encadenado.de). */
function encadenadoDe(o) { return o.fundido_img_entrada_s > 0 ? 0 : o.encadenado_s || 0; }

/** Las formas de pasar del anterior a este (encadenado.TRANSICIONES) y si valen para las fotos (encadenado.DE_FOTO), que las mezcla la página. */
const TRANSICIONES = {
  disolver: ["Disolver", true],
  barrido_izq: ["Barrido hacia la izquierda", false], barrido_der: ["Barrido hacia la derecha", false],
  empuje_izq: ["Empuje hacia la izquierda", true], empuje_der: ["Empuje hacia la derecha", true], empuje_arr: ["Empuje hacia arriba", true],
  zoom: ["Zoom", true], circulo: ["Círculo que se abre", false], desenfoque: ["Desenfoque", false],
  blanco: ["Destello blanco", true], negro: ["Pasar por negro", true],
};
const ZOOM_TRANSICION = 0.6;            // cuánto se acerca la foto que se va en «zoom» (encadenado.ZOOM_MAS)

const suavizar = (a, b, v) => { const p = limitar((v - a) / (b - a), 0, 1); return p * p * (3 - 2 * p); };

/** Cómo están las dos fotos cuando ha pasado `p` (de 0 a 1) de la transición `tipo`: `op`, la opacidad de la capa de la anterior; `foto`, la
 * de su imagen dentro de la capa, que es del color `fondo`; `sale` y `entra`, lo que se mueve cada una. Las mismas cuentas que hace ffmpeg. */
function pasoTransicion(tipo, p) {
  const r = { op: 1, foto: 1, fondo: "#000", sale: "", entra: "" }, e = suavizar(0, 1, p), pct = v => `${Math.round(v * 1e4) / 100}%`;
  if (tipo === "empuje_izq") return { ...r, sale: `translate(${pct(-e)}, 0)`, entra: `translate(${pct(1 - e)}, 0) ` };
  if (tipo === "empuje_der") return { ...r, sale: `translate(${pct(e)}, 0)`, entra: `translate(${pct(e - 1)}, 0) ` };
  if (tipo === "empuje_arr") return { ...r, sale: `translate(0, ${pct(-e)})`, entra: `translate(0, ${pct(1 - e)}) ` };
  if (tipo === "blanco" || tipo === "negro") {
    const q = 1 - p, sale = suavizar(0.8, 1, q) * q, entra = (1 - suavizar(0.2, 1, q)) * p;
    return { ...r, op: 1 - entra, foto: entra < 1 ? sale / (1 - entra) : 0, fondo: tipo === "blanco" ? "#fff" : "#000" };
  }
  return { ...r, op: 1 - p, sale: tipo === "zoom" ? `scale(${Math.round((1 + ZOOM_TRANSICION * p * p) * 1e4) / 1e4})` : "" };
}

/** Por dónde va (de 0 a 1) la transición con que entra la foto `x` en el instante `t`; null si no hay o ya ha acabado. */
function avanceTransicion(x, t) {
  const s = encadenadoDe(x.foto);
  return s && t - x.ini < s && anteriorDe(x) ? Math.max(t - x.ini, 0) / Math.min(s, x.fin - x.ini) : null;
}

/** Lo que mueve a la foto `x` la transición con que entra: va delante de su propia transformación. */
function entradaFoto(x, t) {
  const p = avanceTransicion(x, t);
  return p == null ? "" : pasoTransicion(x.foto.transicion, p).entra;
}

/** El clip (o la foto) que va justo antes de `x` en su segmento, o null: con el que se puede fundir. */
function anteriorDe(x) {
  const a = L.items[L.items.indexOf(x) - 1];
  return a && a.seg === x.seg && a.tipo === x.tipo ? a : null;
}

function fuenteFoto(x) { return url(x.foto.corregida ? rutaMedio(x.foto.corregida) : `vistas/${x.foto.id}.jpg`); }

/** La transición entre fotos: la anterior, tal como acaba, encima de `x` y yéndose. Se carga mientras aún se ve, para que en el corte
 * ya esté lista; después solo cambian opacidades y desplazamientos. */
function pintarEncadenado(x, t) {
  const c = $("#lin-cola"), caja = c.firstElementChild, mil = v => Math.round(v * 1000) / 1000;
  let a = null, paso = null;
  if (x && x.tipo === "foto") {
    const p = avanceTransicion(x, t), sig = L.items[L.items.indexOf(x) + 1];
    if (p != null) { a = anteriorDe(x); paso = pasoTransicion(x.foto.transicion, p); }
    else if (sig && sig.seg === x.seg && sig.tipo === "foto" && encadenadoDe(sig.foto)) a = x;
  }
  if (a && a.foto.id) {
    const im = caja.firstElementChild, src = fuenteFoto(a), tr = transformFoto(a, a.fin, efectoImagen(a, a.fin));
    if (im.dataset.src !== src) { im.dataset.src = src; im.src = src; }
    if (im.style.transform !== tr) im.style.transform = tr;
    const negro = a.foto.fundido_img_salida_s > 0;
    if (im.hidden !== negro) im.hidden = negro;
  }
  const op = paso ? mil(paso.op) : 0, poner = (el, k, v) => { if ((el.style[k] || "") !== v) el.style[k] = v; };
  const capa = !!(a && L.jugando);
  if (capa !== !!L.capaCola) { L.capaCola = capa; c.style.willChange = capa ? "opacity" : ""; caja.style.willChange = capa ? "transform, opacity" : ""; }
  if (paso) {
    poner(caja, "transform", paso.sale);
    poner(caja, "opacity", String(mil(paso.foto)));
    // al empujar, la capa se va entera; si fuera de color taparía a la que entra
    poner(c, "backgroundColor", paso.entra ? "transparent" : paso.fondo);
  }
  if (L.cola !== op) { L.cola = op; c.style.opacity = String(op); }
}

function negroDe(ef) { return ef ? Math.round((1 - ef.op) * 1000) / 1000 : 0; }

/** `will-change` de la imagen (vídeo o foto): solo escribe si cambia. */
function prepararCapa(el, si) {
  const v = si ? "transform" : "";
  if ((el.style.willChange || "") !== v) el.style.willChange = v;
}

/** El fundido a negro es un velo negro encima (`#lin-negro`), para que no se asome el otro vídeo del doble búfer. Su
 * `will-change` se pone con el primer efecto y se queda mientras se reproduce (no va y viene en cada corte). */
function ponerVelo(negro, conEfecto) {
  const listo = L.jugando && (L.veloListo || conEfecto);
  if (listo !== L.veloListo) { L.veloListo = listo; $("#lin-negro").style.willChange = listo ? "opacity" : ""; }
  if (negro !== L.efNegro) { L.efNegro = negro; $("#lin-negro").style.opacity = String(negro); }
}

/** ¿Se pasa de `antes` a `x` por el corte, reproduciendo (y no por un salto del cabezal)? */
function cruceNatural(antes, x, forzar) {
  const i = L.jugando && !forzar && antes ? L.items.indexOf(antes) : -1;
  return i >= 0 && L.items.indexOf(x) === i + 1;
}

/** Mientras lo nuevo no se ve, lo de delante se queda como acaba su clip (cruce natural) o como estaba (salto). */
function negroSaliente(antes, natural) { return natural ? negroDe(efectoImagen(antes, antes.fin)) : L.efNegro; }

/** Al parar: sin `will-change` en ninguna capa (la imagen se queda como está). */
function quitarCapas() {
  for (const el of [...videosLinea(), $("#lin-foto")]) prepararCapa(el, false);
  if (L.veloListo) { L.veloListo = false; $("#lin-negro").style.willChange = ""; }
}

/** Todo neutro (al salir de la Línea): sin velo ni `will-change`. */
function quitarEfectoLinea() {
  quitarCapas();
  L.efNegro = 0; $("#lin-negro").style.opacity = "0";
  pintarEncadenado(null, 0);
}

// --- cabeceras de pista: ocultar el vídeo y silenciar voces o música (solo la vista previa, nunca el render) ---------

const CLAVE_PISTAS = "estudio.pistas";
const MEDIDOR_MIN_DB = -40;      // la escala del medidor va de −40 a 0 dB

/** Las pistas recordadas; cualquier valor que no sea un booleano cuenta como «no». */
function leerPistas() {
  let g = null;
  try { g = JSON.parse(localStorage.getItem(CLAVE_PISTAS)); } catch (e) { /* sin guardar o roto */ }
  const b = (o, k) => !!(o && typeof o === "object" && o[k] === true);
  return { v1: { oculta: b(g && g.v1, "oculta") }, a1: { silencio: b(g && g.a1, "silencio") }, a2: { silencio: b(g && g.a2, "silencio") } };
}

/** El aviso del transporte: «Vista previa: vídeo oculto, voces y música silenciadas» (vacío si no hay nada activo). */
function textoAvisoPistas(p) {
  const partes = [];
  if (p.v1.oculta) partes.push("vídeo oculto");
  const sil = [p.a1.silencio ? "voces" : null, p.a2.silencio ? "música" : null].filter(Boolean);
  if (sil.length) partes.push(`${sil.join(" y ")} ${sil.length === 1 && sil[0] === "música" ? "silenciada" : "silenciadas"}`);
  return partes.length ? `Vista previa: ${partes.join(", ")}` : "";
}

/** Pone al día botones, aviso, visor y audio de la música según `L.pistas`. Sin API. */
function aplicarPistas() {
  const p = L.pistas;
  for (const b of $$("#tl-nombres .tl-pista-btn")) {
    const id = b.dataset.pista;
    b.setAttribute("aria-pressed", p[id][id === "v1" ? "oculta" : "silencio"] ? "true" : "false");
  }
  const aviso = $("#lin-aviso"), texto = textoAvisoPistas(p);
  aviso.textContent = texto; aviso.title = texto; aviso.hidden = !texto;
  $(".lin-pantalla").classList.toggle("v1-oculta", p.v1.oculta);
  pintarLinea();
}

function fijarPista(id, valor) {
  if (!L.pistas[id]) return;
  L.pistas[id][id === "v1" ? "oculta" : "silencio"] = !!valor;
  try { localStorage.setItem(CLAVE_PISTAS, JSON.stringify(L.pistas)); } catch (e) { /* sin almacenamiento */ }
  aplicarPistas();
}

function instalarPistas() {
  L.pistas = leerPistas();
  for (const b of $$("#tl-nombres .tl-pista-btn")) {
    const id = b.dataset.pista, campo = id === "v1" ? "oculta" : "silencio";
    b.addEventListener("click", () => fijarPista(id, !L.pistas[id][campo]));
  }
  aplicarPistas();
}

// --- marcas de entrada y salida y bucle (solo la vista previa: nunca estudio/*.json ni el render) ----------------------

const CLAVE_MARCAS = "estudio.marcas";

/** ¿Hay las dos marcas? */
function hayMarcas() { const m = L.marcas; return m.a !== null && m.b !== null && m.a < m.b; }

function guardarMarcas() {
  try { localStorage.setItem(CLAVE_MARCAS, JSON.stringify({ proyecto: st.proyecto ? st.proyecto.titulo : null, a: L.marcas.a, b: L.marcas.b, bucle: L.bucle })); }
  catch (e) { /* sin almacenamiento */ }
}

/** Lo recordado, solo si es del mismo proyecto (lo que no cabe en el montaje lo recorta `recortarMarcas`); si no, sin marcas.
 * Anota de qué proyecto son las marcas que hay ahora (`L.marcasProyecto`). */
function leerMarcas() {
  let g = null;
  try { g = JSON.parse(localStorage.getItem(CLAVE_MARCAS)); } catch (e) { /* sin guardar o roto */ }
  const num_ = v => typeof v === "number" && isFinite(v);
  const titulo = st.proyecto ? st.proyecto.titulo : null;
  const vale = !!g && typeof g === "object" && g.proyecto === titulo && num_(g.a) && num_(g.b) && g.a >= 0 && g.a < g.b;
  L.marcas = vale ? { a: g.a, b: g.b } : { a: null, b: null };
  L.bucle = !!(vale && g.bucle === true);
  L.marcasProyecto = titulo;
}

/** Las marcas han de caber en el montaje: `b` se limita al total y, si la entrada ya no cabe, se descartan las dos.
 * -> si cambió algo (para repintar y guardar). */
function recortarMarcas() {
  const m = L.marcas, total = L.total || 0, a0 = m.a, b0 = m.b;
  if (m.b !== null && m.b > total) m.b = total;
  if (m.a !== null && (m.a >= total || (m.b !== null && m.a >= m.b))) { m.a = null; m.b = null; }
  return m.a !== a0 || m.b !== b0;
}

/** Pone la marca `cual` («a» entrada, «b» salida) en `t` sin tocar el DOM ni lo guardado (lo usa el arrastre); si quedan
 * cruzadas se ordenan, y si coinciden se quita la otra. */
function ponerMarca(cual, t) {
  const m = L.marcas;
  m[cual] = r3(limitar(t, 0, L.total || 0));
  const otra = cual === "a" ? "b" : "a";
  if (m[otra] !== null) {
    if (m.a > m.b) [m.a, m.b] = [m.b, m.a];
    else if (m.a === m.b) m[otra] = null;
  }
}

function fijarMarca(cual, t) { ponerMarca(cual, t); aplicarMarcas(); }

function quitarMarcas() { L.marcas = { a: null, b: null }; aplicarMarcas(); }

function alternarBucle() { if (hayMarcas()) { L.bucle = !L.bucle; aplicarMarcas(); } }

/** Coloca la franja y las asas (solo `hidden`, `left` y `width`: es lo único que se toca mientras se arrastra una marca). */
function colocarMarcas() {
  const e = L.marcaEls, m = L.marcas;
  if (!e) return;
  for (const k of ["a", "b"]) { e[k].hidden = m[k] === null; if (m[k] !== null) e[k].style.left = `${x_(m[k])}px`; }
  e.franja.hidden = !hayMarcas();
  if (hayMarcas()) { e.franja.style.left = `${x_(m.a)}px`; e.franja.style.width = `${x_(m.b) - x_(m.a)}px`; }
}

/** Pone al día franja, asas y botón 🔁, sin guardar (lo usa el repintado de la pista). Sin API. */
function colocarEstadoMarcas() {
  if (!hayMarcas()) L.bucle = false;
  colocarMarcas();
  const b = $("#lin-repetir");
  b.disabled = !hayMarcas();
  b.setAttribute("aria-pressed", String(L.bucle));
  b.title = hayMarcas() ? `${tituloDe("alternar_bucle")}${L.bucle ? " (activo)" : ""}` : "Repetir entre marcas (marca primero una entrada y una salida)";
}

/** Lo anterior más lo recordado: se llama solo cuando las marcas cambian. */
function aplicarMarcas() {
  colocarEstadoMarcas();
  if (L.marcasProyecto !== undefined) guardarMarcas();      // antes de leer lo recordado no se pisa
}

/** Las marcas son de un proyecto y de un largo de montaje: se releen al cambiar de proyecto y se recortan al cambiar el total. */
function sincronizarMarcas() {
  const titulo = st.proyecto ? st.proyecto.titulo : null;
  const otro = L.marcasProyecto !== titulo;
  if (otro) leerMarcas();
  if (recortarMarcas() || otro) aplicarMarcas();
}

/** Crea la franja y las dos asas dentro de la regla (se llama al pintar la línea). */
function pintarMarcas(regla) {
  const franja = document.createElement("div"); franja.className = "tl-franja"; franja.hidden = true;
  const mk = (k, cls, titulo) => { const d = document.createElement("div"); d.className = `tl-marca ${cls}`; d.dataset.marca = k; d.title = titulo; d.hidden = true; return d; };
  const a = mk("a", "entrada", "Marca de entrada: arrastra para moverla (Mayús: sin ajuste al compás)"),
        b = mk("b", "salida", "Marca de salida: arrastra para moverla (Mayús: sin ajuste al compás)");
  regla.append(franja, a, b);
  L.marcaEls = { franja, a, b };
  colocarEstadoMarcas();
}

/** Nivel lineal (0–1) a dB, acotado a la escala del medidor y redondeado a 0,5 dB. */
function dbMedidor(lineal) {
  if (!(lineal > 0)) return MEDIDOR_MIN_DB;
  return Math.round(limitar(20 * Math.log10(lineal), MEDIDOR_MIN_DB, 0) * 2) / 2;
}

/** Las dos barras del medidor de mezcla, con los niveles lineales que la vista previa da a la música y a la voz.
 * Solo aritmética, y solo se toca el DOM cuando el valor redondeado cambia. */
function pintarMedidorLinea(musica, voz) {
  const m = L.medidor;
  for (const [k, lin, id] of [["musica", musica, "#med-musica"], ["voz", voz, "#med-voz"]]) {
    const db = dbMedidor(lin);
    if (m[k] === db) continue;
    m[k] = db;
    $(id).style.transform = `scaleY(${((db - MEDIDOR_MIN_DB) / -MEDIDOR_MIN_DB).toFixed(3)})`;     // sin repintar el pie (ver .tl-med-barra)
  }
}

function tiempoLinea() { return !L.jugando ? L.t : L.arranque ? L.t0 : L.t0 + (performance.now() - L.reloj0) / 1000; }

/** El segundo de la música de `x.seg` que toca en el instante `t`, o −1 si ahí no suena ninguna. */
function musicaEn(x, t) {
  const m = x && x.seg.musica, tm = m && m.audio ? t - x.seg.inicio_s - x.seg.apertura_s : -1;
  return tm >= 0 && tm <= m.duracion_s ? tm : -1;
}

/** Pone el reloj en `t`, sonando: si ahí hay música, se queda en `t` hasta que se la oiga. */
function ponerReloj(t) {
  L.t0 = t; L.reloj0 = performance.now();
  L.arranque = musicaEn(itemEn(Math.min(t, L.total - 1e-3)), t) >= 0 ? { desde: L.reloj0, colocada: false, ref: null } : null;
  L.musica.muestras.length = 0;
}

/** El reloj de la Línea sigue a la música, que es lo que se oye: `a` lleva la del segmento `s`. Al arrancar espera a que
 * avance (tarda entre 40 y 140 ms, distinto cada vez) y sale desde donde ella esté; después corrige la diferencia poco a poco,
 * sin que el cabezal salte. Solo aritmética. */
function seguirMusica(a, s) {
  const M = L.musica, ahora = performance.now(), ct = a.currentTime, q = L.arranque;
  const pos = ct - s.musica.desde_s + s.inicio_s + s.apertura_s;         // en segundos de la Línea
  const suena = !a.paused && !a.seeking && a.readyState >= 2, avanza = ct !== M.ct;
  const dt = limitar(ahora - M.visto, 0, 100) / 1000;
  M.ct = ct; M.visto = ahora;
  if (M.seg !== s.id) { M.seg = s.id; M.muestras.length = 0; }
  if (q) {
    if (suena && q.ref === null) q.ref = ct;
    const ya = suena && ct > q.ref + 0.004;
    if (!ya && ahora - q.desde < ARRANQUE_MAX_MS) return;
    if (ya && Math.abs(pos - L.t0) < DERIVA_MAX) L.t0 = Math.max(L.t0, pos);
    L.reloj0 = ahora; L.arranque = null;
    return;
  }
  // una lectura repetida (música parada o posición sin refrescar) o disparatada no dice nada
  if (!suena || !avanza || Math.abs(pos - tiempoLinea()) > DERIVA_MAX) return;
  M.muestras.push(pos - ahora / 1000);
  if (M.muestras.length > MUESTRAS_MUSICA) M.muestras.shift();
  if (M.muestras.length < 5) return;
  const mediana = [...M.muestras].sort((x, y) => x - y)[M.muestras.length >> 1];
  L.t0 += limitar(mediana - (L.t0 - L.reloj0 / 1000), -AJUSTE_RELOJ * dt, AJUSTE_RELOJ * dt);
}

async function cargarLinea(sid, nav) {
  const seq = ++L.seqCarga;
  erroresLinea([]);
  estadoLinea("Cargando el montaje…");
  const { status, d } = await pedirSeguro("GET", "/api/linea");
  if (seq !== L.seqCarga || !vigente(nav)) return;
  if (status !== 200) { estadoLinea(errores(d, status).join(" · "), true); return; }
  estadoLinea("");
  const viejos = L.items;
  L.datos = d; L.total = d.duracion_s; L.items = [];
  for (const s of d.segmentos) {
    const fin = s.inicio_s + s.duracion_s;
    const xs = s.tipo === "fotos"
      ? s.fotos.map(f => ({ tipo: "foto", seg: s, ini: s.inicio_s + f.t_segmento_s, foto: f }))
      : s.tomas.map(tm => ({ tipo: "video", seg: s, ini: s.inicio_s + tm.t_segmento_s, toma: tm }));
    xs.forEach((x, k) => { x.fin = k + 1 < xs.length ? xs[k + 1].ini : fin; x.clave = `${s.id}#${k}`; x.k = k + 1; x.n = xs.length; });
    L.items.push(...xs);
  }
  const errs = d.segmentos.flatMap(s => s.errores.map(e => `${s.titulo || s.id}: ${e}`));
  erroresLinea(errs);
  const nuevaClave = remapearClaves(viejos);
  L.seleccion = new Set([...L.seleccion].map(nuevaClave).filter(k => k !== null));
  L.ancla = L.ancla && nuevaClave(L.ancla);
  L.resalta = L.resalta && nuevaClave(L.resalta);
  remapearMonitor(viejos, nuevaClave);
  pintarPista();
  pintarSeleccion();
  pintarListaSegmentos();
  lanzarLigeros();
  refrescarPila();
  if (typeof corLanzar === "function") corLanzar();
  if (typeof txtAlCargar === "function") txtAlCargar();
  if (typeof invalidarCajon === "function") invalidarCajon();
  // sonando no se busca nada: el reloj sigue y el repintado pone lo que haya ahora bajo el cabezal (si es el mismo clip no se
  // toca ni el vídeo ni la música; si la edición lo ha movido, la música no salta y la imagen cambia sin parpadeo)
  if (L.jugando) {
    if (tiempoLinea() < L.total) pintarLinea();
    else { pausarLinea(); buscarLinea(L.total); }      // la edición la ha dejado más corta que por donde iba: se para en su final
    return;
  }
  const s = d.segmentos.find(x => x.id === sid);
  buscarLinea(s && sid !== d.segmentos[0].id ? s.inicio_s : Math.min(L.t, L.total));
}

/** Qué clip o foto es, al margen de su posición (las claves `segmento#índice` son posicionales). */
function identidadDe(x) {
  if (x.tipo === "foto") return `f|${x.seg.id}|${x.foto.archivo}`;
  const tm = x.toma;
  return `v|${x.seg.id}|${tm.archivo}|${tm.trozo_entrada_s != null ? tm.trozo_entrada_s : tm.entrada_s}`;
}

/** Tras recargar: de la clave de antes a la que tiene ahora ese mismo clip (la más cercana si está repetido), o null. */
function remapearClaves(viejos) {
  return clave => {
    const antes = viejos.find(x => x.clave === clave);
    if (!antes) return null;
    const id = identidadDe(antes), iguales = L.items.filter(x => identidadDe(x) === id);
    iguales.sort((a, b) => Math.abs(a.k - antes.k) - Math.abs(b.k - antes.k));
    return iguales.length ? iguales[0].clave : null;
  };
}

/** Lo que el monitor recuerda por clave, al día tras recargar: cada <video> conserva su clip si sigue siendo el mismo (con
 * su clave nueva, sin recargarlo) y olvida el que ya no está, para que no se enseñe en el sitio de otro. */
function remapearMonitor(viejos, nuevaClave) {
  abandonarAdelanto();
  const nuevo = clave => L.items.find(x => x.clave === clave);
  for (const v of videosLinea()) {
    const clave = L.cargado.get(v);
    if (clave === undefined) continue;
    const antes = viejos.find(x => x.clave === clave), ahora = nuevo(nuevaClave(clave));
    // el de detrás espera en su entrada: si cambió, se vuelve a colocar (el de delante lo corrige la deriva)
    if (ahora && (v === L.delante || ahora.toma.entrada_s === antes.toma.entrada_s)) L.cargado.set(v, ahora.clave);
    else L.cargado.delete(v);
  }
  if (L.cambio) {
    if (L.cargado.has(L.cambio.v)) L.cambio.clave = L.cargado.get(L.cambio.v);
    else abandonarCambio();
  }
  if (L.xDelante) L.xDelante = nuevo(nuevaClave(L.xDelante.clave)) || { ...L.xDelante, clave: null };
  if (L.relevo) L.relevo.clave = nuevaClave(L.relevo.clave);
  L.espera = null;
}

/** La barra de estado de la pestaña Línea: «Cargando el montaje…» y los errores de carga (antes iban en el resumen). */
function estadoLinea(texto, error = false) {
  const el = $("#lin-estado");
  el.textContent = texto;
  el.classList.toggle("error", error);
  barraLinea();
}

/** Los errores de carga de la Línea, bajo el mensaje de estado. */
function erroresLinea(errs) {
  lista($("#lin-errores"), errs);
  L.nErrores = errs.length;
  barraLinea();
}

/** La franja de estado de la pestaña solo ocupa sitio si hay un mensaje o algún error. */
function barraLinea() {
  $("#lin-barra").hidden = !($("#lin-estado").textContent || L.nErrores);
}

/** Atajos de teclado: el botón «?» abre y cierra el cuadro; Escape lo cierra. */
function ayudaLinea(abrir) {
  const caja = $("#lin-ayuda");
  const ver = abrir === undefined ? caja.hidden : abrir;
  const estaba = !caja.hidden;
  caja.hidden = !ver;
  $("#lin-ayuda-btn").setAttribute("aria-expanded", ver ? "true" : "false");
  if (ver && !estaba) $("#lin-ayuda-cerrar").focus();          // el foco entra en el cuadro
  else if (!ver && estaba) $("#lin-ayuda-btn").focus();        // y vuelve al botón al cerrarlo
}
/** La lista del diálogo «?», generada desde el registro de órdenes, más los gestos con el ratón. */
function pintarAyudaLinea() {
  const ul = $("#lin-ayuda-lista");
  ul.textContent = "";
  const fila = (teclas, texto) => {
    const li = document.createElement("li");
    for (const t of teclas) { const k = document.createElement("kbd"); k.textContent = t; li.append(k, " "); }
    li.append(texto);
    ul.append(li);
  };
  for (const o of listaAyuda("linea")) fila(o.teclas, o.texto);
  fila(["Clic"], "o arrastrar en la línea: mover el cabezal");
  fila(["Ctrl + rueda"], "zoom de la línea");
}
/** Los botones del transporte: su `title` sale del registro y el clic ejecuta la orden. */
const BOTONES_TRANSPORTE = { "lin-inicio": "inicio_segmento", "lin-anterior": "corte_anterior", "lin-play": "reproducir",
  "lin-siguiente": "corte_siguiente", "lin-fin": "fin_segmento" };
function instalarTransporteLinea() {
  for (const [id, orden] of Object.entries(BOTONES_TRANSPORTE)) {
    const b = $("#" + id);
    b.title = tituloDe(orden);
    b.addEventListener("click", () => ejecutar(orden));
  }
  $("#lin-repetir").addEventListener("click", () => ejecutar("alternar_bucle"));
  aplicarMarcas();
  iconoPlayLinea();
}
function instalarAyudaLinea() {
  pintarAyudaLinea();
  instalarTransporteLinea();
  $("#lin-fotograma").addEventListener("click", () => ejecutar("guardar_fotograma"));
  $("#lin-ayuda-btn").addEventListener("click", () => ayudaLinea());
  $("#lin-ayuda-cerrar").addEventListener("click", () => ayudaLinea(false));
}

/** La lista de segmentos (sección «Segmentos» del lateral): una línea por segmento, con el título a la izquierda (recortado
 * con «…») y la duración a la derecha; un clic lleva el cabezal al principio. La canción va en el `title`. */
function pintarListaSegmentos() {
  const ul = $("#lin-segs");
  ul.textContent = "";
  L.segActivo = null;
  for (const s of L.datos.segmentos) {
    const li = document.createElement("li"), b = document.createElement("button");
    const n = document.createElement("span"), d = document.createElement("b");
    li.dataset.sid = s.id; b.type = "button";
    n.className = "n"; n.textContent = s.titulo || s.id;
    d.textContent = mmss(s.duracion_s);
    b.title = `${s.titulo || s.id}${s.musica && s.musica.cancion ? ` · ${s.musica.cancion}` : ""}`;
    b.append(n, d); li.append(b); ul.append(li);
    b.addEventListener("click", () => buscarLinea(s.inicio_s));
    b.addEventListener("dblclick", () => seleccionarSegmento(s.id));
  }
}

/** El segmento y el clip de la derecha del transporte: el CSS los recorta con «…» y el title lleva el texto completo. */
function pintarActualLinea(x) {
  const el = $("#lin-actual");
  const texto = x ? `${x.seg.titulo || x.seg.id} · ${x.tipo === "foto" ? x.foto.archivo : x.toma.archivo
    + (x.toma.ancla === "apertura" ? " · apertura sin música" : "")}` : "";
  if (L.actualTexto === texto) return;      // se llama en cada fotograma: solo se toca el DOM al cambiar
  L.actualTexto = texto;
  el.textContent = texto;
  el.title = texto;
}

/** El tiempo actual y el total junto a los controles del visor, y el segmento activo de la lista. */
function pintarMarcoLinea(t, x) {
  const r = relojLinea(t);
  const cifras = $("#lin-tiempo .d"), decima = $("#lin-tiempo .f");
  if (L.relojCifras !== r.cifras) { L.relojCifras = r.cifras; cifras.textContent = r.cifras; }
  if (L.relojDecima !== r.decima) { L.relojDecima = r.decima; decima.textContent = `,${r.decima}`; }
  if (L.relojTotal !== L.total) { const o = relojLinea(L.total); L.relojTotal = L.total; $("#lin-tiempo .t").textContent = ` / ${o.cifras},${o.decima}`; }
  const s = x ? x.seg : null;
  const sid = s ? s.id : null;
  if (L.segActivo !== sid) {
    L.segActivo = sid;
    for (const li of $$("#lin-segs li")) li.classList.toggle("on", li.dataset.sid === sid);
  }
}

// --- la línea de tiempo dibujada como en un editor: regla, pistas, tiras de miniaturas, onda y cabezal -------------

const HOJA_VIDEO = { cols: 4, filas: 3 };   // las hojas de los vídeos: 12 fotogramas repartidos (catalogo.py)
const PPS_MAX = 60;                          // zoom máximo: px por segundo
const ANCHO_ESTRECHO = 30;                  // un clip más estrecho que esto (px) lleva asas de 4 px en vez de 10
const ANCHO_MINIMO = 12;                    // y uno más estrecho que esto no lleva asas: todo él se agarra para moverlo (el recorte, con la herramienta Recorte)

/** El ancho de las asas de recorte (px) de un clip de `ancho` px: 10, 4 si es estrecho o 0 si es mínimo. Lo usan el dibujo
 * (clase `estrecho` o `minimo` y asas) y `edicionPulsar`, para que el agarre real coincida con lo que se ve. */
function anchoAsa(ancho) { return ancho < ANCHO_MINIMO ? 0 : ancho < ANCHO_ESTRECHO ? 4 : 10; }
function claseAsas(ancho) { return ancho < ANCHO_MINIMO ? "minimo" : ancho < ANCHO_ESTRECHO ? "estrecho" : ""; }
const ALTO_MINI = 42;                        // alto de las miniaturas de la pista de vídeo (el del bloque menos la franja de 14 px)

function ppsAjustado() { return Math.max(($("#tl-scroll").clientWidth - 2) / Math.max(L.total, 1), 0.5); }

function fijarZoom(pps, ancla) {
  if (L.arrastreMarca) return;                       // el zoom a mitad de arrastre desfasaría el origen de la marca
  const sc = $("#tl-scroll"), min = ppsAjustado();
  const t = ancla !== undefined ? (sc.scrollLeft + ancla) / L.pps : null;
  L.pps = limitar(pps, min, PPS_MAX);
  L.ajustado = L.pps <= min + 1e-6;
  pintarPista();
  if (t !== null) sc.scrollLeft = t * L.pps - ancla;
}

function x_(t) { return t * L.pps; }

/** Paso de la regla (s) para que las etiquetas no se pisen. */
function pasoRegla() {
  for (const p of [1, 2, 5, 10, 15, 30, 60, 120, 300]) if (p * L.pps >= 70) return p;
  return 600;
}

function bloque(cls, ini, fin, titulo) {
  const b = document.createElement("div");
  b.className = cls;
  b.style.left = `${x_(ini)}px`; b.style.width = `${Math.max(x_(fin) - x_(ini), 1)}px`;
  if (titulo) b.title = titulo;
  return b;
}

function celdaFondo(el, hoja, col, fila, cols, filas) {
  el.style.backgroundImage = `url("${url(hoja)}")`;
  el.style.backgroundSize = `${cols * 100}% ${filas * 100}%`;
  el.style.backgroundPosition = `${cols > 1 ? col / (cols - 1) * 100 : 0}% ${filas > 1 ? fila / (filas - 1) * 100 : 0}%`;
}

/** Fondo de una miniatura de `alto` px con la celda (col, fila) de una hoja de celdas 16:9, recortando las bandas
 * negras de la celda: solo se ve la imagen, de proporción `aspecto` (4:3 de la GoPro, vertical del móvil…). */
function celdaRecortada(el, hoja, col, fila, cols, filas, alto, aspecto) {
  const a = aspecto && aspecto < 16 / 9 ? aspecto : 16 / 9;
  const cw = alto * 16 / 9, mw = alto * a;                // ancho de la celda y de la imagen dentro de ella
  el.style.width = `${mw}px`;
  el.style.backgroundImage = `url("${url(hoja)}")`;
  el.style.backgroundSize = `${cols * cw}px ${filas * alto}px`;
  el.style.backgroundPosition = `${-(col * cw + (cw - mw) / 2)}px ${-(fila * alto)}px`;
}

/** Tira de miniaturas de una toma: tantos fotogramas como quepan, del momento del clip que cae en cada uno. */
function tiraVideo(b, x, ancho) {
  const tm = x.toma, dur = tm.duracion_clip_s;
  if (!tm.hoja || !dur) return;
  const alto = ALTO_MINI, a = tm.aspecto && tm.aspecto < 16 / 9 ? tm.aspecto : 16 / 9, w = alto * a;
  const n = Math.max(1, Math.ceil(ancho / w)), tira = document.createElement("div");
  tira.className = "tl-tira";
  const tramo = Math.max(tm.salida_s - tm.entrada_s, 0.01);
  for (let i = 0; i < n; i++) {
    const tc = tm.entrada_s + Math.min((i + 0.5) * w / ancho, 1) * tramo;
    const k = limitar(Math.floor(tc / dur * 12), 0, 11);
    const m = document.createElement("div");
    m.className = "tl-mini";
    celdaRecortada(m, tm.hoja, k % HOJA_VIDEO.cols, Math.floor(k / HOJA_VIDEO.cols), HOJA_VIDEO.cols, HOJA_VIDEO.filas, alto, a);
    tira.append(m);
  }
  b.append(tira);
}

function etiqueta(b, texto, sub) {
  const e = document.createElement("div");
  e.className = "tl-etq";
  const n = document.createElement("span"); n.className = "tl-etq-nombre"; n.textContent = texto;
  e.append(n);
  if (sub) { const s2 = document.createElement("span"); s2.className = "tl-etq-sub"; s2.textContent = sub; e.append(s2); }
  b.append(e);
}

function pintarPista() {
  const lienzo = $("#tl-lienzo");
  // lo ya dibujado que siga valiendo se aprovecha: una edición no cambia las miniaturas ni la onda de los demás
  const minis = new Map(MINIS_FOTO.filter(m => m.pintado).map(m => [m.pintado, m.cv])), ondas = new Map(ONDAS.map(o => [o.s.id, o.cv]));
  lienzo.textContent = "";
  if (!L.total) return;
  sincronizarMarcas();
  if (!L.pps || L.ajustado) L.pps = ppsAjustado();
  const W = x_(L.total);
  lienzo.style.width = `${W}px`;
  $("#tl-zoom").textContent = L.ajustado ? "Todo" : `${L.pps < 10 ? num(L.pps, 1) : Math.round(L.pps)} px/s`;

  // regla
  const regla = document.createElement("div"); regla.className = "tl-regla";
  const paso = pasoRegla(), menor = paso / 5;
  for (let t = 0; t <= L.total + 1e-6; t += menor) {
    const mayor = Math.abs(t / paso - Math.round(t / paso)) < 1e-6;
    const tk = document.createElement("div");
    tk.className = mayor ? "tl-tick mayor" : "tl-tick";
    tk.style.left = `${x_(t)}px`;
    if (mayor) { const l = document.createElement("span"); l.textContent = mmss(t); tk.append(l); if (x_(t) > W - 48) tk.classList.add("fin"); }
    regla.append(tk);
  }
  lienzo.append(regla);
  pintarMarcas(regla);
  if (typeof mcdPintar === "function") { mcdPintar(regla); mcdPintarLista(); }       // marcadores.js carga después

  const pista = cls => { const p = document.createElement("div"); p.className = `tl-pista ${cls}`; lienzo.append(p); return p; };
  ONDAS.length = 0;
  const pSeg = pista("tl-p-seg"), pVid = pista("tl-p-video"), pVoz = pista("tl-p-voz"), pMus = pista("tl-p-musica");

  L.datos.segmentos.forEach((s, k) => {
    const fin = s.inicio_s + s.duracion_s;
    const b = bloque(`tl-seg tono${k % 3}` + (s.errores.length ? " con-error" : ""), s.inicio_s, fin,
      `${s.titulo || s.id} · ${seg(s.duracion_s)}` + (s.errores.length ? `\n${s.errores.join("\n")}` : ""));
    etiqueta(b, s.titulo || s.id, seg(s.duracion_s));
    pSeg.append(b);

    // música: onda, compases, fundidos y bajadas bajo las voces
    if (s.musica) {
      const ini = s.inicio_s + s.apertura_s, m = s.musica;
      const mb = bloque(`tl-mus tono${k % 3}`, ini, ini + m.duracion_s, `«${m.cancion}» · ${seg(m.duracion_s)} desde ${mmss(m.desde_s)}`
        + ` · ${m.ganancia_db >= 0 ? "+" : ""}${num(m.ganancia_db, 1)} dB`);
      const cv = ondas.get(s.id) || document.createElement("canvas");
      mb.append(cv);
      etiqueta(mb, m.cancion);
      if (typeof volMusica === "function") volMusica(mb, s, cv);           // volumen.js carga después
      pMus.append(mb);
      ONDAS.push({ cv, s });
      requestAnimationFrame(() => dibujarOndaLinea(cv, s));
      pedirPicos(m.audio);
    }
  });

  const nums = numerosSeleccion();
  MINIS_FOTO.length = 0;
  for (const x of L.items) {
    const ancho = x_(x.fin) - x_(x.ini);
    if (x.tipo === "video") {
      const tm = x.toma, ap = tm.ancla === "apertura";
      const b = bloque("tl-clip" + (ap ? " apertura" : "") + (tm.voz ? " con-voz" : ""), x.ini, x.fin,
        `${tm.archivo} · ${num(tm.entrada_s, 2)}–${num(tm.salida_s, 2)} s del clip · ${seg(x.fin - x.ini, 2)}`
        + (tm.velocidad ? ` a ${textoVelocidad(tm.velocidad)}` : "")
        + (tm.recuadro ? `\nEncima: ${tm.recuadro.archivo}` : "")
        + (tm.titulo ? `\nTexto: ${tm.titulo.texto.replace(/\n/g, " · ")}` : "")
        + (ap ? "\nApertura: antes de la música, con su sonido" : "") + (tm.ancla === "final" ? "\nAncla: final" : "")
        + (tm.descripcion ? `\n${tm.descripcion}` : ""));
      tiraVideo(b, x, ancho);
      marcaEncadenado(b, x);
      const asas = claseAsas(ancho);
      if (asas) b.classList.add(asas);                           // estrecho: asas de 4 px; mínimo: sin asas (queda zona para mover)
      b.dataset.clave = x.clave;
      marcarSel(b, nums);
      const marcas = (ap ? "♪̸ " : "") + (tm.ancla === "final" ? "⚑ " : "") + (tm.titulo ? "T " : "") + (tm.recuadro ? "◳ " : "");
      etiqueta(b, marcas + (tm.velocidad ? `${textoVelocidad(tm.velocidad)} ` : "") + tm.archivo.replace(/\.[^.]+$/, ""), seg(x.fin - x.ini, 1));
      b.dataset.clave = x.clave;
      if (!ap && anchoAsa(ancho) > 0) for (const lado of ["izq", "der"]) {            // asas de recorte (cursor ↔; 10 px, 4 si es estrecho)
        const a = document.createElement("div"); a.className = `tl-asa ${lado}`; a.dataset.lado = lado; b.append(a);
      }
      pVid.append(b);
      // voces
      const conVol = (vb, a, z) => { if (typeof volClip === "function") volClip(vb, x, a, z); pVoz.append(vb); };
      if (ap) conVol(bloque("tl-voz apertura", x.ini, x.fin, "Sonido de la apertura"), tm.entrada_s, tm.salida_s);
      else if (tm.voz && tm.voz_inicio_s != null) {
        const a = x.ini + (tm.voz_inicio_s - tm.entrada_s) / velDe(tm), z = x.ini + (tm.voz_fin_s - tm.entrada_s) / velDe(tm);
        const vb = bloque("tl-voz", a, z, tm.voz_texto ? `«${tm.voz_texto}»` : "Voz");
        if (tm.voz_texto) etiqueta(vb, tm.voz_texto);
        conVol(vb, tm.voz_inicio_s, tm.voz_fin_s);
      } else if (!tm.voz && tm.sonido === "ambiente") conVol(bloque("tl-voz ambiente", x.ini, x.fin, "Sonido de fondo"), tm.entrada_s, tm.salida_s);
    } else {
      const f = x.foto;
      const b = bloque("tl-clip foto", x.ini, x.fin, `${f.archivo} · ${seg(x.fin - x.ini, 2)}`
        + (f.giro ? ` · girada ${f.giro}°` : "") + (f.descripcion ? `\n${f.descripcion}` : ""));
      if (f.id) {                                       // la miniatura es la vista de la foto, pintada en un lienzo
        const clave = claveMini(x), hecha = minis.get(clave), cv = hecha || document.createElement("canvas"); cv.className = "tl-foto-img";
        minis.delete(clave);
        b.append(cv);
        MINIS_FOTO.push({ cv, x, pintado: hecha ? clave : false });
      }
      marcaEncadenado(b, x);
      const banda = document.createElement("div"); banda.className = "tl-banda-foto";   // la banda propia de las fotos
      b.append(banda);
      etiqueta(b, f.archivo.split("/").pop().replace(/\.[^.]+$/, ""), seg(x.fin - x.ini, 1));
      b.dataset.clave = x.clave;
      marcarSel(b, nums);
      pVid.append(b);
    }
  }
  if (typeof narPista === "function") narPista(pVoz);                      // narracion.js carga después
  const activo = document.createElement("div"); activo.id = "tl-activo"; activo.className = "tl-activo";
  lienzo.append(activo);
  L.clipActivo = undefined;                          // lámina nueva (y quizá otro zoom): se vuelve a colocar
  const c = document.createElement("div"); c.id = "tl-cabezal"; c.className = "tl-cabezal";
  const mango = document.createElement("div"); mango.className = "tl-mango"; c.append(mango);
  lienzo.append(c);
  moverCabezalLinea(tiempoLinea());
  pintarFotosVisibles();
}

/** La rampa que enseña en el bloque `b` cuánto tarda el elemento en aparecer sobre el anterior. */
function marcaEncadenado(b, x) {
  const o = x.tipo === "foto" ? x.foto : x.toma, s = Math.min(encadenadoDe(o), x.fin - x.ini);
  if (!s || !anteriorDe(x)) return;
  const m = document.createElement("div"); m.className = "tl-encadenado";
  m.style.width = `${s * L.pps}px`;
  b.append(m);
  b.title += `\nTransición con el anterior: ${TRANSICIONES[o.transicion || "disolver"][0].toLowerCase()}, ${seg(s, 2)}`;
}

// --- miniaturas de las fotos: un Image por foto (una sola carga), pintado solo si está a la vista ----------------------

const MINIS_FOTO = [];                  // {cv, x, pintado: su claveMini, o false} de la pista actual
/** Lo que decide cómo queda dibujada la miniatura de la foto `x`. */
function claveMini(x) { return `${x.foto.id}|${x.foto.giro || 0}|${Math.max(Math.round(x_(x.fin) - x_(x.ini)), 1)}`; }
const IMGS_FOTO = new Map();            // id de foto -> {img, listo}
let rafMinis = 0;

function imagenFoto(id) {
  let e = IMGS_FOTO.get(id);
  if (!e && typeof Image === "function") {
    e = { img: new Image(), listo: false };
    e.img.onload = () => { e.listo = true; programarMinis(); };
    e.img.src = url(`vistas/mini/${id}.jpg`);       // la miniatura de ~96 px, no la vista grande
    IMGS_FOTO.set(id, e);
  }
  return e;
}

function programarMinis() {
  if (rafMinis || typeof requestAnimationFrame !== "function") return;
  rafMinis = requestAnimationFrame(() => { rafMinis = 0; pintarFotosVisibles(); });
}

/** Dibuja la foto `img` en el lienzo `cv` recortada a cubrir (centrada) y con su giro. */
function dibujarMiniFoto(cv, img, giro, ancho) {
  const w = Math.max(Math.round(ancho), 1), h = ALTO_MINI - 5;   // bajo la franja y sobre la banda de 5 px
  if (typeof cv.getContext !== "function") return false;
  const g = cv.getContext("2d");
  if (!g) return false;
  cv.width = w; cv.height = h;
  const vuelta = giro % 180 !== 0, bw = vuelta ? h : w, bh = vuelta ? w : h;
  const e = Math.max(bw / img.naturalWidth, bh / img.naturalHeight);
  g.save();
  g.translate(w / 2, h / 2); g.rotate(giro * Math.PI / 180);
  g.drawImage(img, -img.naturalWidth * e / 2, -img.naturalHeight * e / 2, img.naturalWidth * e, img.naturalHeight * e);
  g.restore();
  return true;
}

/** Pinta las miniaturas de las fotos que están a la vista y aún no se han pintado (la imagen se carga la primera vez). */
function pintarFotosVisibles() {
  const sc = $("#tl-scroll"), a = sc.scrollLeft - 200, b = sc.scrollLeft + (sc.clientWidth || 0) + 200;
  for (const m of MINIS_FOTO) {
    if (m.pintado) continue;
    const x = m.x;
    if (x_(x.fin) < a || x_(x.ini) > b) continue;
    const e = imagenFoto(x.foto.id);
    if (!e || !e.listo) continue;
    m.pintado = dibujarMiniFoto(m.cv, e.img, ((x.foto.giro || 0) % 360 + 360) % 360, x_(x.fin) - x_(x.ini)) && claveMini(x);
  }
}

function colorVar(nombre) { return getComputedStyle(document.documentElement).getPropertyValue(nombre).trim() || "#888"; }

// --- onda de la música: picos precalculados por el motor (`audio/<f>.picos`), como Audacity o Premiere ------------------

/** Los picos de cada canción por su ruta `audio/<f>.mp3`: {estado: "cargando" | "listo" | "fallo", datos}. Una sola
 * petición por canción y sesión: un fallo (404, 422, fichero raro) no se reintenta; entonces se pinta la energía. */
const PICOS = new Map();
const MARGEN_ONDA = 120;                    // px a cada lado de lo visible que ya se dejan pintados al desplazarse

/** Lee un `.picos` (little-endian): «PICOS1», uint16 pares/s, uint32 nº de pares y int8 [mín, máx] intercalados desde el
 * byte 12. Devuelve {porSeg, min, max} o null si la magia o la longitud (12 + 2n) no cuadran. */
function leerPicos(buffer) {
  if (!buffer || typeof buffer.byteLength !== "number" || buffer.byteLength < 12) return null;
  const b = new Uint8Array(buffer), dv = new DataView(buffer);
  if ("PICOS1".split("").some((c, k) => b[k] !== c.charCodeAt(0))) return null;
  const porSeg = dv.getUint16(6, true), n = dv.getUint32(8, true);
  if (!porSeg || buffer.byteLength !== 12 + 2 * n) return null;
  const datos = new Int8Array(buffer, 12, 2 * n), min = new Int8Array(n), max = new Int8Array(n);
  for (let i = 0; i < n; i++) { min[i] = datos[2 * i]; max[i] = datos[2 * i + 1]; }
  return { porSeg, min, max };
}

/** Por cada uno de los `w` píxeles entre los instantes `t0` y `t1` de la canción, el mínimo y el máximo (en -1…1) de los
 * pares que caen en él: la envolvente rellena. Si un píxel abarca menos de un par (mucho zoom) no hay bloques: `linea` es
 * true y los valores van interpolados entre los pares vecinos. */
function columnasOnda(picos, t0, t1, w) {
  const n = picos.min.length, mn = new Float32Array(w), mx = new Float32Array(w);
  const dt = t1 - t0, linea = dt * picos.porSeg / w < 1;
  for (let i = 0; i < w; i++) {
    if (linea) {
      const q = (t0 + (i + 0.5) / w * dt) * picos.porSeg - 0.5, k = Math.floor(q), f = q - k;
      const a = Math.min(Math.max(k, 0), n - 1), c = Math.min(Math.max(k + 1, 0), n - 1);
      if (n && q > -1 && q < n) {
        mn[i] = (picos.min[a] * (1 - f) + picos.min[c] * f) / 127;
        mx[i] = (picos.max[a] * (1 - f) + picos.max[c] * f) / 127;
      }
      continue;
    }
    const a = Math.max(Math.floor((t0 + i / w * dt) * picos.porSeg), 0);
    const b = Math.min(Math.max(Math.floor((t0 + (i + 1) / w * dt) * picos.porSeg), a + 1), n);
    let lo = 127, hi = -127;
    for (let k = a; k < b; k++) { if (picos.min[k] < lo) lo = picos.min[k]; if (picos.max[k] > hi) hi = picos.max[k]; }
    if (a < b) { mn[i] = lo / 127; mx[i] = hi / 127; }
  }
  return { mn, mx, linea };
}

/** Pide los picos de una canción (la op `picos` los genera si faltan) y los descarga como el mp3; después repinta. */
async function pedirPicos(audio) {
  if (!audio || PICOS.has(audio)) return;
  PICOS.set(audio, { estado: "cargando" });
  try {
    const r = await pedirSeguro("GET", `/api/picos?audio=${encodeURIComponent(audio)}`);
    if (r.status !== 200 || !r.d || typeof r.d.picos !== "string") throw new Error("sin picos");
    const resp = await fetch(url(r.d.picos));
    if (!resp.ok) throw new Error("sin picos");
    const datos = leerPicos(await resp.arrayBuffer());
    if (!datos) throw new Error("picos no válidos");
    PICOS.set(audio, { estado: "listo", datos });
  } catch (e) {
    PICOS.set(audio, { estado: "fallo" });
    return;
  }
  programarOndas();
}

const ONDAS = [];                           // {cv, s} de los bloques de música de la pista actual
let rafOndas = 0;

/** Repinta las ondas visibles en el próximo fotograma (una vez, aunque se pida muchas): zoom, desplazamiento o datos nuevos. */
function programarOndas() {
  if (rafOndas || typeof requestAnimationFrame !== "function") return;
  rafOndas = requestAnimationFrame(() => { rafOndas = 0; for (const o of ONDAS) dibujarOndaLinea(o.cv, o.s); });
}

/** Los rangos en los que baja la música de `s`, en tiempo de la canción: [desde, hasta, a cuánto]. */
function vocesDeOnda(s) {
  const voces = [];
  for (const x of L.items) {
    if (x.seg !== s || x.tipo !== "video" || !x.toma.voz || x.toma.voz_inicio_s == null) continue;
    const a = x.ini - s.inicio_s - s.apertura_s + (x.toma.voz_inicio_s - x.toma.entrada_s) / velDe(x.toma);
    voces.push([a, a + (x.toma.voz_fin_s - x.toma.voz_inicio_s) / velDe(x.toma), Math.min(1, duckToma(x.toma) * 2.2)]);
  }
  if (typeof narOndas === "function") voces.push(...narOndas(s));
  return voces;
}

/** Onda del tramo, compases, fundidos y bajadas bajo las voces, en el canvas de su bloque de música. El canvas solo cubre
 * la parte visible del bloque (más un margen): a mucho zoom el bloque mide miles de píxeles y no cabría en un canvas. Si ya tiene dibujado eso mismo, se queda. */
function dibujarOndaLinea(cv, s) {
  const m = s.musica, h = cv.clientHeight;
  const bw = m.duracion_s * L.pps, bx = x_(s.inicio_s + s.apertura_s);     // el bloque, en el lienzo
  const sc = $("#tl-scroll"), vi = sc.scrollLeft || 0, vf = vi + (sc.clientWidth || bw);
  const x0 = Math.max(bx, vi - MARGEN_ONDA), x1 = Math.min(bx + bw, vf + MARGEN_ONDA);
  const off = Math.floor(x0 - bx), w = Math.ceil(x1 - bx) - off;
  if (!h || w <= 0 || bw < 1) return;
  const dpr = window.devicePixelRatio || 1, voces = vocesDeOnda(s), pk = m.audio ? PICOS.get(m.audio) : null;
  const tintas = [colorVar("--compas"), colorVar("--onda-tramo")];
  const clave = JSON.stringify([off, w, bw, h, dpr, m.audio, m.desde_s, m.duracion_s, m.puntos, m.compases, voces, tintas, pk && pk.estado]);
  if (cv._clave === clave) return;
  cv._clave = clave;
  cv.style.left = `${off}px`; cv.style.right = "auto"; cv.style.width = `${w}px`;
  cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
  const g = cv.getContext("2d");
  g.scale(dpr, dpr);
  g.translate(-off, 0);                                                    // abajo, x es la del bloque entero
  const px = t => t / m.duracion_s * bw;
  // compases
  g.fillStyle = tintas[0];
  for (const c of m.compases || []) { const x = Math.round(px(c)); if (x >= off && x < off + w) g.fillRect(x, 0, 1, h); }
  // envolvente de volumen: fundidos y voces (en tiempo de la canción)
  const env = t => Math.max(0, Math.min(1, t / FUNDIDO_ENTRADA, (m.duracion_s - t) / FUNDIDO_SALIDA))
    * voces.reduce((k, [a, b, g]) => t >= a && t <= b ? Math.min(k, g) : k, 1) * Math.sqrt(volPunto(m.puntos, t));       // la onda ya va en raíz
  const mid = h / 2, alto = h / 2 - 3;
  g.fillStyle = tintas[1];
  g.globalAlpha = 0.75;
  if (pk && pk.estado === "listo") {
    // por píxel, de mín a máx (realce raíz); la envolvente de volumen multiplica la amplitud
    const t0 = (m.desde_s || 0) + off / bw * m.duracion_s, t1 = (m.desde_s || 0) + (off + w) / bw * m.duracion_s;
    const c = columnasOnda(pk.datos, t0, t1, w), raiz = v => v >= 0 ? Math.sqrt(v) : -Math.sqrt(-v);
    const arriba = new Float32Array(w), abajo = new Float32Array(w);
    for (let i = 0; i < w; i++) {
      const e = env((off + i + 0.5) / bw * m.duracion_s) * alto;
      arriba[i] = mid - raiz(c.mx[i]) * e; abajo[i] = mid - raiz(c.mn[i]) * e;
    }
    if (c.linea) {                                                          // mucho zoom: contorno continuo, relleno entre mín y máx
      g.beginPath();
      for (let i = 0; i < w; i++) i ? g.lineTo(off + i + 0.5, arriba[i]) : g.moveTo(off + 0.5, arriba[i]);
      for (let i = w - 1; i >= 0; i--) g.lineTo(off + i + 0.5, Math.max(abajo[i], arriba[i] + 1));
      g.closePath(); g.fill();
    } else {
      for (let i = 0; i < w; i++) g.fillRect(off + i, arriba[i], 1, Math.max(abajo[i] - arriba[i], 1));
    }
  } else {                                                                  // sin picos (aún o nunca): la energía de siempre
    const en = m.energia || [], max = Math.max(...en.map(p => p.rms), 1e-6);
    for (let i = 0; i < en.length; i++) {
      const p = en[i], sig = en[i + 1], xa = px(p.t), xb = sig ? px(sig.t) : px(p.t) + 2;
      if (xb < off || xa > off + w) continue;
      const a = Math.sqrt(p.rms / max) * alto * env(p.t);
      g.fillRect(xa, mid - a, Math.max(xb - xa - 0.5, 1), Math.max(a * 2, 1));
    }
  }
  g.globalAlpha = 1;
}

function moverCabezalLinea(t) {
  const c = $("#tl-cabezal");
  if (!c || !L.total) return;
  const x = x_(Math.min(t, L.total));
  c.style.transform = `translateX(${x}px)`;      // nunca `left`: se llama en cada fotograma y repintaría el pie (ver .tl-cabezal)
  const sc = $("#tl-scroll");
  if (L.jugando && $("#tl-seguir").checked && (x < sc.scrollLeft || x > sc.scrollLeft + sc.clientWidth - 40))
    sc.scrollLeft = x - 40;
  const act = itemEn(Math.min(t, L.total - 1e-3));
  if (L.clipActivo !== (act && act.clave)) {
    L.clipActivo = act && act.clave;
    situarActivo(act);
  }
}

/** El aclarado del clip bajo el cabezal: una lámina aparte que se coloca con `transform`, sin tocar el bloque del clip (cambiarle
 * la clase en cada corte repintaba la línea de tiempo entera y retrasaba el cambio de vídeo ~100 ms). */
const ANCHO_LAMINA = 100;             // px: el `width` de .tl-activo
function situarActivo(x) {
  const o = $("#tl-activo");
  if (!o) return;
  // 1 px por lado: el hueco entre bloques
  o.style.transform = x ? `translateX(${x_(x.ini) + 1}px) scaleX(${Math.max(x_(x.fin) - x_(x.ini) - 2, 0) / ANCHO_LAMINA})` : "scaleX(0)";
}

/** Arrastrar sobre la regla o las pistas mueve el cabezal (scrub). */
function scrubLinea(ev) {
  const sc = $("#tl-scroll"), r = sc.getBoundingClientRect();
  buscarLinea((ev.clientX - r.left + sc.scrollLeft) / L.pps);
}

function itemEn(t) {
  for (const x of L.items) if (t >= x.ini && t < x.fin) return x;
  return null;
}

function videosLinea() { return [$("#lin-va"), $("#lin-vb")]; }

// --- calidad de previsualización: «normal» (proxies 768×432) o «ligera» (426×240, si existen) ---
const CLAVE_CALIDAD = "montador.calidad_previa";
const CAL = { actual: "normal", generando: false, intentado: false, instalado: false };

/** El proxy que se reproduce de una toma: el ligero si la calidad es «ligera» y existe; si no, el normal. */
function proxyDe(tm) { return (CAL.actual === "ligera" && tm.proxy_ligero) || tm.proxy; }

/** Los ligeros viven en `.cache/proxies-240/` pero se sirven como `proxies-240/`, y las copias corregidas de
 * `.cache/corregidos/` como `corregidos/` (no se expone `.cache`). */
function rutaMedio(ruta) { return String(ruta).replace(/^\.cache\/(proxies-240|corregidos)\//, "$1/"); }

/** Las copias sin sonido de lo que se reproduce: {ruta: la muda, o null si no se pudo hacer}. Las pide `corSiguiente`. Un clip mudo que
 * no lleva pista de sonido le cuesta mucho menos a WebKit que uno con la pista callada. */
const MUDAS = {};
function suenaToma(tm) { return tm.ancla === "apertura" || !!tm.voz || tm.sonido === "ambiente"; }

/** Lo que se reproduce de una toma: su copia con el color y el sonido corregidos si ya está hecha, o su proxy. La copia es
 * solo un trozo del clip: empieza en su segundo `desde` y ya va a su velocidad (`vel`: segundos del clip por cada uno suyo). `falta`: tiene correcciones y la copia aún no está. */
function medioDe(tm) {
  const c = tm.corregido, r = c && (CAL.actual === "ligera" ? c.ligera || c.normal : c.normal || c.ligera);
  const m = r ? { ruta: r, desde: c.desde_s, vel: velDe(c), falta: false } : { ruta: proxyDe(tm), desde: 0, vel: 1, falta: !!c };
  m.base = m.ruta;
  if (!suenaToma(tm)) m.ruta = MUDAS[m.ruta] || m.ruta;
  return m;
}

/** El segundo del clip original en el que empieza el fichero que tiene `v`, y por dónde va, en segundos del clip. */
function desdeDe(v) { return v._desde || 0; }
function tiempoVideo(v) { return v.currentTime * (v._vel || 1) + desdeDe(v); }
function llevarVideo(v, s) { v.currentTime = Math.max(0, (s - desdeDe(v)) / (v._vel || 1)); }

/** El ritmo al que tiene que correr `v` para el clip `tm`: 1 con su copia; con el proxy (la copia aún no está), su velocidad. */
function ponerRitmo(v, tm) {
  const r = velDe(tm) / (v._vel || 1);
  if (v.playbackRate !== undefined && Math.abs(v.playbackRate - r) > 1e-6) { v.defaultPlaybackRate = r; v.playbackRate = r; }
}

/** Si el vídeo de delante, con el clip `tm` en el segundo `t`, debe pasar a otra copia: porque la suya no llega a `t` o porque
 * hay una corrección distinta ya lista (`libre`: en pausa o en un salto, que no corta nada). O porque la suya es muda y ahora tiene
 * que sonar. Un cambio de calidad no cuenta. */
function copiaVieja(v, tm, t, libre) {
  const tiene = v.dataset.src || "", m = medioDe(tm), src = url(rutaMedio(m.ruta)), corregida = s => s.includes("corregidos/");
  if (tiene.includes(".mudo.") && suenaToma(tm)) return true;
  if (tiene === src || !(corregida(tiene) || corregida(src))) return false;
  return (libre && !m.falta) || t < desdeDe(v) || t > desdeDe(v) + v.duration * (v._vel || 1) + 0.1;
}

function faltanLigeros() { return L.items.some(x => x.tipo === "video" && x.toma.proxy && !x.toma.proxy_ligero); }

function textoCalidad(t, error = false, titulo = "") {
  const e = $("#tl-calidad-estado");
  if (!e) return;
  e.textContent = t; e.hidden = !t; e.title = titulo; e.classList.toggle("error", error);
}

/** Genera (solo en la app, una vez por elección) los ligeros que faltan; en la web solo avisa de que faltan; se avisa con `tarea-progreso`/`tarea-fin`. */
async function lanzarLigeros() {
  if (!EN_APP) {
    // el estudio web no los genera: usa los que haya y avisa de que faltan
    if (CAL.actual === "ligera") textoCalidad(faltanLigeros()
      ? "Faltan proxies ligeros: esta vista usa los que haya y no los genera (créalos con la app o con «montador proxies --ligeros»)." : "");
    return;
  }
  if ( CAL.generando || CAL.intentado || CAL.actual !== "ligera" || !faltanLigeros()) return;
  CAL.generando = true; CAL.intentado = true;
  textoCalidad("Preparando la vista ligera…");
  try { await window.__TAURI__.core.invoke("generar_ligeros"); }
  catch (e) { CAL.generando = false; textoCalidad(`No se pudo preparar la vista ligera: ${e}`, true); }
}

async function fijarCalidad(c) {
  if (c !== "normal" && c !== "ligera") return;
  CAL.actual = c; CAL.intentado = false;
  if (!EN_APP) { try { localStorage.setItem(CLAVE_CALIDAD, c); } catch (e) { /* sin almacenamiento */ } }
  const sel = $("#tl-calidad");
  if (sel) sel.value = c;
  if (c === "normal") textoCalidad("");
  await lanzarLigeros();
}

/** Tras generar los ligeros, pone `proxy_ligero` en las tomas ya cargadas sin recargar la línea (no corta la reproducción). */
async function refrescarLigeros() {
  const { status, d } = await pedirSeguro("GET", "/api/linea");
  if (status !== 200 || !d || !L.datos) return;
  d.segmentos.forEach((s, i) => {
    const mio = L.datos.segmentos[i];
    if (!mio || mio.tipo === "fotos") return;
    (s.tomas || []).forEach((tm, j) => { const m = mio.tomas[j]; if (m && m.archivo === tm.archivo) m.proxy_ligero = tm.proxy_ligero; });
  });
}

function instalarCalidad(estado) {
  if (CAL.instalado) return;
  CAL.instalado = true;
  if (EN_APP) {
    if (estado && estado.calidad_previa === "ligera") CAL.actual = "ligera";
  } else {
    try { if (localStorage.getItem(CLAVE_CALIDAD) === "ligera") CAL.actual = "ligera"; } catch (e) { /* sin almacenamiento */ }
  }
  const etq = $("#tl-calidad-etq"), sel = $("#tl-calidad");
  if (etq) etq.hidden = EN_APP;           // en la app se elige en el menú Ver
  if (sel) { sel.value = CAL.actual; sel.addEventListener("change", () => fijarCalidad(sel.value)); }
  const ev = EN_APP && window.__TAURI__.event;
  if (ev && typeof ev.listen === "function") {
    ev.listen("calidad-previa", e => fijarCalidad(e.payload));
    ev.listen("tarea-progreso", e => {
      const c = e.payload;
      if (!c || c.tipo !== "ligeros") return;
      CAL.generando = true;
      const p = c.evento || {};
      if (p.n) textoCalidad(`Preparando la vista ligera: ${p.i} de ${p.n}`);
    });
    ev.listen("tarea-fin", async e => {
      const c = e.payload;
      if (!c || c.tipo !== "ligeros") return;
      CAL.generando = false;
      if (c.ok) { await refrescarLigeros(); textoCalidad(""); }
      else textoCalidad(c.error === "cancelado" ? "Vista ligera cancelada" : `No se pudo preparar la vista ligera: ${c.error}`, c.error !== "cancelado");
    });
  }
}

/** Carga en `v` el proxy de `x` en su entrada (si no lo tiene ya), o `antes` segundos antes de ella. */
function cargarEn(v, x, antes = 0) {
  const m = medioDe(x.toma), src = url(rutaMedio(m.ruta));
  // el de delante sigue con lo que tiene aunque cambie la calidad (no se corta); un precargado se recarga si cambió
  if (L.cargado.get(v) === x.clave && (v === L.delante || v.dataset.src === src)) return;
  L.cargado.set(v, x.clave);
  if (v.dataset.src !== src) { v.dataset.src = src; v._desde = m.desde; v._vel = m.vel; v.src = src; }
  ponerRitmo(v, x.toma);
  const fijar = () => {
    if (L.cargado.get(v) !== x.clave || (L.cambio && L.cambio.v === v && L.cambio.alineado)) return;      // ya colocado en su sitio por un salto
    llevarVideo(v, x.toma.entrada_s - antes * velDe(x.toma));
  };
  if (v.readyState >= 1) fijar(); else v.addEventListener("loadedmetadata", fijar, { once: true });
}

/** El <video> para el item `x` que no es el de delante: el que ya lo tiene (precargado) o, si ninguno, el otro
 *  (al de delante nunca se le cambia el `src`: se quedaría en negro). */
function videoPara(x) {
  const [va, vb] = videosLinea();
  let v = [va, vb].find(e => e !== L.delante && L.cargado.get(e) === x.clave);
  if (!v) { v = L.delante === va ? vb : va; cargarEn(v, x); }
  return v;
}

function escalaToma(tm) {
  const a = tm.aspecto;
  return a && a >= 1.2 && Math.abs(a - 16 / 9) >= 0.02 ? Math.max((16 / 9) / a, a / (16 / 9)) : 1;   // 4:3, 3:2 y los panorámicos llenan el cuadro (como el render)
}

/** `v` pasa al primer plano (z-index); el otro queda detrás, también pintado, con su último fotograma. */
function ponerDelante(v) {
  L.delante = v;
  for (const e of videosLinea()) e.classList.toggle("delante", e === v);
}

/** Olvida lo que había visto del cambio en curso (para volver a esperar un fotograma nuevo). */
function reiniciarCambio(c) {
  if (c.limpiar) { c.limpiar(); c.limpiar = null; }
  c.armado = false; c.presentado = false;
}

function abandonarCambio() {
  const c = L.cambio;
  if (!c) return;
  reiniciarCambio(c);
  c.v.pause();
  L.cambio = null;
}

/** Cuánto antes del corte (s) arranca el clip siguiente: lo que más tardaron en dar imagen los últimos, y un fotograma. Depende
 * del equipo y de su carga (de 30 a 130 ms); llegar pronto no se nota, llegar tarde retrasa el corte respecto a la música. */
function adelantoCorte() {
  return L.latencias.length ? limitar(Math.max(...L.latencias) + 0.016, ADELANTO_CORTE.min, ADELANTO_CORTE.max) : ADELANTO_CORTE.defecto;
}

/** Justo antes del corte: el clip siguiente, precargado en `v` ese mismo rato antes de su entrada, empieza a correr mudo y
 * detrás. Al cruzar el corte ya tiene imagen, la de su entrada, y pasa delante en ese mismo fotograma. */
function adelantarCambio(v, sig) {
  v.muted = true;
  const ahora = performance.now();
  L.adelanto = { v, clave: sig.clave, desde: ahora, play: ahora, alineado: true, armado: false, presentado: false, limpiar: null };
  v.play().catch(() => {});
  armarCambio(L.adelanto);
}

/** No se llegó al corte (pausa, salto o edición): se para, y la precarga lo devolverá a su entrada. */
function abandonarAdelanto() {
  const c = L.adelanto;
  if (!c) return;
  L.adelanto = null;
  reiniciarCambio(c);
  c.v.pause();
  if (L.cargado.get(c.v) === c.clave) L.cargado.delete(c.v);
}

/** Espera a que `c.v` (que acaba de recibir `play()`) haya presentado un fotograma tras empezar a reproducir. */
function armarCambio(c) {
  c.armado = true;
  const v = c.v;
  if (typeof v.requestVideoFrameCallback === "function") {
    v.requestVideoFrameCallback(() => {
      if ((L.cambio !== c && L.adelanto !== c) || !c.armado) return;
      c.presentado = true;
      if (c.play) { L.latencias.push((performance.now() - c.play) / 1000); if (L.latencias.length > 5) L.latencias.shift(); }
    });
    return;
  }
  const t0 = v.currentTime;
  const avanzo = () => { if (v.currentTime > t0 + 0.01) c.presentado = true; };
  const suena = () => { if (v.readyState >= 3) c.presentado = true; };
  v.addEventListener("timeupdate", avanzo); v.addEventListener("playing", suena);
  c.limpiar = () => { v.removeEventListener("timeupdate", avanzo); v.removeEventListener("playing", suena); };
}

/** Si este repintado se puede saltar: sonando y lejos de un corte, con uno de cada dos basta (el vídeo va a 25 o 30 por segundo) y la
 * página gasta mucho menos. En una foto, cerca del corte, con un cambio de clip a medias o tras un salto no se salta ninguno. */
function sobraPintar(ahora, t) {
  return L.jugando && !L.bucle && !L.forzar && !L.cambio && !L.adelanto && !L.relevo && !L.espera && !L.arranque && ahora - L.pintado < L.PINTAR_MS
    && !!L.xDelante && L.xDelante.tipo !== "foto" && t >= L.xDelante.ini && t < L.xDelante.fin - 0.05;
}

/** `marca`: la que da requestAnimationFrame; quien la llama a mano la quiere pintada ya. */
function pintarLinea(marca) {
  const t = tiempoLinea(), llega = performance.now();
  if (typeof marca === "number" && sobraPintar(llega, t)) { cancelAnimationFrame(L.raf); L.raf = requestAnimationFrame(pintarLinea); return; }
  L.pintado = llega;
  // el bucle (único): al cruzar la marca de salida, vuelve a la de entrada con el mismo salto que cualquier otro (también si es
  // un scrub del usuario más allá de la salida: con 🔁 activo, el cabezal no pasa de la marca de salida)
  if (L.jugando && L.bucle && hayMarcas() && L.tPrev !== null && L.tPrev < L.marcas.b && t >= L.marcas.b) { L.tPrev = null; buscarLinea(L.marcas.a); return; }
  L.tPrev = L.jugando ? t : null;
  if (L.jugando && t >= L.total) { pausarLinea(); L.t = L.total; }
  const x = itemEn(Math.min(t, L.total - 1e-3));
  const [va, vb] = videosLinea(), img = $("#lin-foto");
  const ahora = performance.now(), forzar = L.forzar;
  L.forzar = false;
  if (L.adelanto && (!L.jugando || forzar || !x || (x.clave !== L.adelanto.clave && x !== L.xDelante))) abandonarAdelanto();
  let vozActiva = false, nivelVoz = 0;
  if (x && x.tipo === "video" && x.toma.proxy) {
    img.hidden = true;
    // Sin parpadeo, como en un editor: al cruzar una frontera el entrante (precargado, detrás) empieza a reproducir
    // mientras el saliente sigue delante con su imagen; solo cuando el entrante ya ha presentado un fotograma pasa
    // delante, y entonces se para el saliente. Ningún <video> se mueve (seek) por deriva mientras arranca.
    let v;
    const desde = segundoDe(x, t), vel = velDe(x.toma);
    // otra copia del mismo clip (con su corrección nueva) entra como un clip más: por el vídeo de detrás, sin negro
    if (L.delante && !L.cambio && L.cargado.get(L.delante) === x.clave && copiaVieja(L.delante, x.toma, desde, !L.jugando || forzar)) L.cargado.delete(L.delante);
    if (L.delante && L.cargado.get(L.delante) === x.clave) { v = L.delante; if (L.cambio) abandonarCambio(); }
    else if (L.cambio && L.cambio.clave === x.clave) v = L.cambio.v;
    else {
      if (L.cambio) abandonarCambio();
      v = videoPara(x);
      const antes = L.xDelante, natural = cruceNatural(antes, x, forzar);
      if (!L.delante) {
        // desde una foto (o al empezar): el vídeo va delante ya, pero hasta que tenga imagen se mantiene el negro de antes
        ponerDelante(v); L.gracia = ahora + GRACIA_MS;
        L.relevo = antes ? { clave: x.clave, negro: negroSaliente(antes, natural), desde: ahora } : null;
      } else {
        L.relevo = null;
        // los efectos que se ven son los del vídeo de delante: el saliente se queda con los de su final hasta que se cambie
        if (natural && antes.tipo !== "foto") {
          const fin = efectoImagen(antes, antes.fin);
          if (fin) L.delante.style.transform = transformVideo(antes, fin, L.delante);
          ponerVelo(negroDe(fin), !!fin);
        }
        const listo = L.adelanto && L.adelanto.v === v ? L.adelanto : null;
        L.adelanto = null;
        L.cambio = listo || { v, clave: x.clave, desde: ahora, alineado: false, armado: false, presentado: false, limpiar: null };
        L.cambio.desde = ahora;
        L.delante.muted = true;
        L.gracia = ahora + GRACIA_MS;
      }
    }
    const cambio = L.cambio && L.cambio.v === v ? L.cambio : null;
    v.hidden = false;
    const ef = efectoImagen(x, t);
    prepararCapa(v, L.jugando && !!ef);
    prepararCapa(img, false);
    if (cambio) {
      // el entrante se coloca una sola vez (suele estar ya en su entrada, precargado)
      if (!cambio.alineado && v.readyState >= 1 && !v.seeking) {
        cambio.alineado = true;
        // en pausa, el cabezal manda con precisión (no el fotograma de la entrada, que puede estar a casi 0,5 s)
        const tol = L.jugando ? DERIVA_VIDEO : 0.05;
        if (Math.abs(tiempoVideo(v) - desde) / vel > tol) { llevarVideo(v, desde); reiniciarCambio(cambio); }
      }
    } else if (v.readyState >= 1) {
      // deriva en mitad de la toma: no durante el arranque (su latencia no es deriva), ni si ya está buscando; un
      // salto explícito (buscarLinea / scrub) siempre busca, y en pausa se sigue al cabezal con precisión
      const arrancando = L.jugando && !forzar && ahora < L.gracia;
      const tolerancia = L.jugando && !forzar ? DERIVA_VIDEO : 0.05;
      if (!arrancando && (forzar || !v.seeking) && Math.abs(tiempoVideo(v) - desde) / vel > tolerancia) {
        llevarVideo(v, desde); L.gracia = ahora + GRACIA_MS;
      }
    }
    // tras un salto dentro del clip que se ve, mientras busca sigue en pantalla el fotograma de antes: ni se baja el velo
    // ni se cambia la escala hasta que llegue el nuevo (o venza CAMBIO_MAX_MS). Sin efectos no se mira nada más.
    let retener = false;
    if ((ef || L.efNegro) && !cambio && v.seeking && L.xDelante && L.xDelante.clave === x.clave) {
      if (!L.espera || L.espera.v !== v || (forzar && ahora - L.espera.desde >= CAMBIO_MAX_MS)) L.espera = { v, desde: ahora };
      retener = ahora - L.espera.desde < CAMBIO_MAX_MS;
    } else L.espera = null;
    if (!retener) v.style.transform = transformVideo(x, ef, v);      // durante un cambio, `v` está detrás: se prepara sin verse
    vozActiva = x.toma.ancla === "apertura"
      || (x.toma.voz && x.toma.voz_inicio_s != null && desde >= x.toma.voz_inicio_s && desde <= x.toma.voz_fin_s);
    const silenciada = L.pistas.a1.silencio;
    // «ambiente»: suena todo el rango de la toma a su nivel bajo la música, sin ducking (vozActiva sigue en false)
    const ambiente = !vozActiva && !x.toma.voz && x.toma.sonido === "ambiente";
    v.muted = !(vozActiva || ambiente) || silenciada;
    if (vozActiva || ambiente) {
      const vol = vozActiva ? volumenToma(x.toma, desde) * mezGanancia("voz")
        : gananciaAmbiente(x.toma, t - x.ini, x.fin - x.ini, nivelMusicaRef(x.seg)) * mezGanancia("ambiente");
      if (Math.abs(v.volume - vol) > 0.004) v.volume = vol;
      nivelVoz = silenciada ? 0 : vol;
    }
    if (L.jugando && v.paused && !(L.arranque && ahora - L.arranque.desde < ESPERA_VIDEO_MS)) v.play().catch(() => {});
    if (!L.jugando && !v.paused) v.pause();
    if (cambio && L.jugando && !v.paused && !cambio.armado) armarCambio(cambio);
    if (cambio) {
      const listo = !v.seeking && v.readyState >= 2 && cambio.alineado && (!L.jugando || cambio.presentado);
      if (listo || ahora - cambio.desde > CAMBIO_MAX_MS) {
        const saliente = L.delante;
        reiniciarCambio(cambio); L.cambio = null;
        ponerDelante(v);
        // ya detrás, se puede limpiar sin recomponer lo que se ve
        if (saliente && saliente !== v) { saliente.pause(); saliente.muted = true; prepararCapa(saliente, false); }
        L.gracia = ahora + GRACIA_MS;
      }
    }
    if (!L.cambio) {
      // `v` es el de delante (quizá desde este mismo paso): sus efectos, ya en este instante
      L.xDelante = x;
      let negro = negroDe(ef);
      const r = L.relevo;
      if (r && r.clave === x.clave && L.jugando && (v.readyState < 2 || v.seeking) && ahora - r.desde < CAMBIO_MAX_MS) negro = Math.max(negro, r.negro);
      else L.relevo = null;
      ponerVelo(retener ? Math.max(negro, L.efNegro) : negro, !!ef);
    }
    // precarga la siguiente toma en el <video> de detrás (en su entrada), con tiempo; no durante un cambio
    const sig = L.items[L.items.indexOf(x) + 1];
    if (!L.cambio && L.delante === v && sig && sig.tipo === "video" && sig.toma.proxy) {
      const libre = v === va ? vb : va;
      if (!L.adelanto) {
        if (!libre.paused) libre.pause();
        const antes = adelantoCorte();
        cargarEn(libre, sig, L.jugando ? antes : 0);       // en pausa, justo en su entrada: ahí se le espera al saltar a él
        if (L.jugando && !L.arranque && x.fin - t <= antes && libre.readyState >= 2 && !libre.seeking) adelantarCambio(libre, sig);
      }
    }
  } else {
    abandonarAdelanto();
    L.cambio = null; L.delante = null; L.espera = null;
    for (const v of [va, vb]) { v.hidden = true; v.classList.remove("delante"); if (!v.paused) v.pause(); }
    for (const v of [va, vb]) prepararCapa(v, false);
    if (x && x.tipo === "foto" && x.foto.id) {
      const antes = L.xDelante, ef = efectoImagen(x, t);
      if (antes && antes.clave !== x.clave) {
        const natural = cruceNatural(antes, x, forzar);
        L.relevo = { clave: x.clave, negro: negroSaliente(antes, natural), foto: antes.tipo === "foto" };
        // de foto a foto, la anterior sigue en pantalla mientras carga la nueva: se queda como acaba
        if (natural && antes.tipo === "foto") img.style.transform = transformFoto(antes, antes.fin, efectoImagen(antes, antes.fin));
      }
      L.xDelante = x;
      const src = fuenteFoto(x);
      if (img.dataset.src !== src) {
        img.dataset.src = src; img.src = src;
        img.onload = img.onerror = () => { if (typeof ENC !== "undefined" && img.naturalWidth && !yaEncuadrado(img)) ENC.aspectos.set(x.foto.id, img.naturalWidth / img.naturalHeight); if (!L.jugando) pintarLinea(); };
      }
      const r = L.relevo && L.relevo.clave === x.clave && img.complete === false ? L.relevo : null;
      if (!r) L.relevo = null;
      if (!r || !r.foto) { const entra = entradaFoto(x, t); img.style.transform = entra + transformFoto(x, t, ef); prepararCapa(img, L.jugando && (!!ef || !!entra)); }
      ponerVelo(!r ? negroDe(ef) : r.foto ? r.negro : Math.max(r.negro, negroDe(ef)), !!ef);
      img.hidden = false;
    } else { img.hidden = true; prepararCapa(img, false); L.xDelante = null; L.relevo = null; ponerVelo(0, false); }
  }
  pintarEncadenado(x, t);
  const nivelMusica = pintarMusicaLinea(t, x, vozActiva);
  const nivelOff = typeof narAlPintar === "function" ? narAlPintar(t) : 0;         // narracion.js carga después
  pintarMedidorLinea(nivelMusica, Math.max(nivelVoz, nivelOff));
  pintarMarcoLinea(t, x);
  pintarActualLinea(x);
  moverCabezalLinea(t);
  if (typeof actualizarCajon === "function") actualizarCajon(x);     // cajon.js carga después
  iconoPlayLinea();
  if (typeof corAlPintar === "function") corAlPintar(x, t);         // correccion.js carga después
  if (typeof txtAlPintar === "function") txtAlPintar(x, t);         // textos.js, también
  // en pausa, un cambio de toma pendiente (seek del entrante sin acabar) se resuelve en los fotogramas siguientes; si no,
  // el visor se quedaría con la toma anterior hasta el siguiente gesto. Acaba al resolverse o al vencer CAMBIO_MAX_MS.
  // (lo mismo con un salto que aún busca, para acabar pintando su efecto)
  if (L.jugando || L.cambio || (L.espera && ahora - L.espera.desde < CAMBIO_MAX_MS)) { cancelAnimationFrame(L.raf); L.raf = requestAnimationFrame(pintarLinea); }
}

/** Pone la música del segmento y devuelve su nivel lineal en el cabezal (0 si no suena o está silenciada en la vista previa). */
function pintarMusicaLinea(t, x, voz) {
  const a = $("#lin-audio"), s = x ? x.seg : null, m = s && s.musica;
  const tm = musicaEn(x, t);
  const sil = L.pistas.a2.silencio;
  if (a.muted !== sil) a.muted = sil;
  if (tm < 0) { if (!a.paused) a.pause(); L.arranque = null; return 0; }
  const src = url(m.audio);
  if (a.dataset.src !== src) { a.dataset.src = src; a.src = src; }
  const desde = m.desde_s + tm;
  // al arrancar o saltar se coloca con precisión: si no, el reloj seguiría a una música que está en otro sitio
  const colocar = L.jugando && L.arranque && !L.arranque.colocada;
  if (a.readyState >= 1) {
    if (Math.abs(a.currentTime - desde) > (colocar ? 0.05 : DERIVA_MAX)) a.currentTime = desde;
    if (colocar) L.arranque.colocada = true;
  }
  const fundido = Math.min(1, tm / FUNDIDO_ENTRADA, (m.duracion_s - tm) / FUNDIDO_SALIDA);
  const nivel = limitar(Math.min(1, Math.pow(10, (m.ganancia_db || 0) / 20) * mezGanancia("musica")) * volPunto(m.puntos, tm) * Math.max(fundido, 0) * Math.min(voz && x && x.toma ? duckToma(x.toma) : voz ? DUCK : 1, typeof narBajada === "function" ? narBajada(t) : 1), 0, 1);
  a.volume = nivel;
  if (L.jugando && a.paused) a.play().catch(() => {});
  if (!L.jugando && !a.paused) a.pause();
  if (L.jugando) seguirMusica(a, s);
  return sil ? 0 : nivel;
}

function reproducirLinea() {
  if (!L.total) return;
  if (typeof cerrarPrevia === "function") cerrarPrevia();
  if (L.t >= L.total - 0.05) L.t = 0;
  L.jugando = true; ponerReloj(L.t); L.gracia = L.reloj0 + GRACIA_MS;
  // el clip siguiente, precargado en pausa justo en su entrada, se recoloca con su adelanto si da tiempo antes del corte
  const x = itemEn(L.t);
  if (!L.cambio && x && x.fin - L.t > 1) for (const v of videosLinea()) if (v !== L.delante) L.cargado.delete(v);
  iconoPlayLinea();
  cancelAnimationFrame(L.raf);
  L.raf = requestAnimationFrame(pintarLinea);
}

/** ▶ o ⏸ según el estado; solo toca el DOM cuando el estado cambia (no en cada fotograma). */
function iconoPlayLinea() {
  if (L.iconoJugando === L.jugando) return;
  L.iconoJugando = L.jugando;
  const b = $("#lin-play");
  b.dataset.estado = L.jugando ? "pausa" : "play";
  b.setAttribute("aria-label", L.jugando ? "Pausar" : "Reproducir");
}

function pausarLinea() {
  if (!L.jugando) return;
  L.t = tiempoLinea(); L.jugando = false; L.arranque = null;
  cancelAnimationFrame(L.raf);
  for (const v of videosLinea()) v.pause();
  quitarCapas();
  if (L.cambio) reiniciarCambio(L.cambio);
  $("#lin-audio").pause();
  if ($("#lin-narracion")) $("#lin-narracion").pause();
  pintarLinea();
  if (typeof corLanzar === "function") corLanzar();
  if (typeof txtLanzar === "function") txtLanzar();
}

function pararLinea() { if (L.jugando) pausarLinea(); }

function buscarLinea(t) {
  if (typeof cerrarPrevia === "function") cerrarPrevia();
  t = limitar(t, 0, L.total || 0);
  if (L.jugando) ponerReloj(t); else L.t = t;
  L.forzar = true;      // un salto explícito siempre mueve el vídeo, sin la tolerancia del arranque
  pintarLinea();
}

/** El segmento que suena (el del cabezal) y sus clips, en orden; null si no hay montaje. */
function segmentoQueSuena() {
  const x = itemEn(Math.min(tiempoLinea(), L.total - 1e-3));
  return x ? { seg: x.seg, clips: L.items.filter(i => i.seg === x.seg) } : null;
}
const TOLERANCIA_CORTE = 0.05;   // s: el cabezal que acaba de llegar a un corte no cuenta como «antes» ni «después» de él
/** Un corte es la frontera entre dos clips consecutivos del segmento que suena. ↑ sin corte antes: inicio del segmento. */
function corteAnterior() {
  const s = segmentoQueSuena(); if (!s) return;
  const t = tiempoLinea(), antes = s.clips.slice(1).map(c => c.ini).filter(i => i < t - TOLERANCIA_CORTE);
  buscarLinea(antes.length ? antes[antes.length - 1] : s.seg.inicio_s);
}
/** ↓ sin corte después: final del segmento (apenas antes, para no caer en el segmento siguiente). */
function corteSiguiente() {
  const s = segmentoQueSuena(); if (!s) return;
  const t = tiempoLinea(), despues = s.clips.slice(1).map(c => c.ini).find(i => i > t + TOLERANCIA_CORTE);
  buscarLinea(despues !== undefined ? despues : finDeSegmento(s.seg));
}
function finDeSegmento(seg) { return Math.max(seg.inicio_s, seg.inicio_s + seg.duracion_s - 1e-3); }
function inicioSegmento() { const s = segmentoQueSuena(); if (s) buscarLinea(s.seg.inicio_s); }
function finSegmento() { const s = segmentoQueSuena(); if (s) buscarLinea(finDeSegmento(s.seg)); }

// Las órdenes de la Línea (el teclado, los `title` del transporte y el diálogo «?» salen de este registro).
registrar({ id: "reproducir", zona: "linea", texto: "Reproducir o parar", teclas: ["Espacio"], hacer: () => (L.jugando ? pausarLinea() : reproducirLinea()) });
registrar({ id: "atras5", zona: "linea", texto: "5 s atrás", teclas: ["←"], hacer: () => buscarLinea(tiempoLinea() - 5) });
registrar({ id: "adelante5", zona: "linea", texto: "5 s adelante", teclas: ["→"], hacer: () => buscarLinea(tiempoLinea() + 5) });
registrar({ id: "corte_anterior", zona: "linea", texto: "Corte anterior", teclas: ["↑"], hacer: corteAnterior });
registrar({ id: "corte_siguiente", zona: "linea", texto: "Corte siguiente", teclas: ["↓"], hacer: corteSiguiente });
registrar({ id: "inicio_segmento", zona: "linea", texto: "Inicio del segmento", teclas: ["Inicio"], hacer: inicioSegmento });
registrar({ id: "fin_segmento", zona: "linea", texto: "Fin del segmento", teclas: ["Fin"], hacer: finSegmento });
registrar({ id: "deshacer", zona: "linea", texto: "Deshacer el último cambio", teclas: ["Ctrl+Z"], disponible: () => L.pila.hay_deshacer !== false, hacer: () => deshacerUltimo() });
registrar({ id: "rehacer", zona: "linea", texto: "Rehacer lo deshecho", teclas: ["Ctrl+Mayús+Z", "Ctrl+Y"], disponible: () => !!L.pila.hay_rehacer, hacer: () => rehacerUltimo() });
// las herramientas de la columna de la Línea (edicion_linea.js)
for (const [h, texto, tecla] of [["seleccion", "Herramienta Selección", "V"], ["recorte", "Herramienta Recorte", "T"], ["cuchilla", "Herramienta Cuchilla", "C"]])
  registrar({ id: "herramienta_" + h, zona: "linea", texto, teclas: [tecla], hacer: () => { if (typeof fijarHerramienta === "function") fijarHerramienta(h); } });

// las marcas de entrada y salida y el bucle (arriba)
registrar({ id: "marcar_entrada", zona: "linea", texto: "Marcar entrada", teclas: ["I"], hacer: () => { if (L.total) fijarMarca("a", tiempoLinea()); } });
registrar({ id: "marcar_salida", zona: "linea", texto: "Marcar salida", teclas: ["O"], hacer: () => { if (L.total) fijarMarca("b", tiempoLinea()); } });
registrar({ id: "elegir_segmento", zona: "linea", texto: "Elegir todo el segmento (otra vez: toda la línea)", teclas: ["Ctrl+A"], disponible: () => !!L.items.length,
  hacer: () => seleccionarSegmento() });
registrar({ id: "quitar_marcas", zona: "linea", texto: "Quitar marcas", teclas: ["Alt+X"], hacer: quitarMarcas });
registrar({ id: "guardar_fotograma", zona: "linea", texto: "Guardar este fotograma en 4K", teclas: ["Ctrl+Alt+F"], disponible: () => !!L.items.length, hacer: guardarFotograma });
registrar({ id: "alternar_bucle", zona: "linea", texto: "Repetir entre marcas", teclas: [], disponible: hayMarcas, hacer: alternarBucle });

document.addEventListener("keydown", ev => {
  if (st.pestana !== "linea") return;
  const sola = !(ev.ctrlKey || ev.metaKey || ev.altKey);
  if (sola && ev.key === "Escape" && !$("#lin-ayuda").hidden) { ayudaLinea(false); ev.preventDefault(); ev.stopPropagation(); return; }   // también desde un campo
  if (sola && !enCampo(ev.target) && ev.key === "Escape") {
    if (typeof MENU_FOTO !== "undefined" && MENU_FOTO.el) { cerrarMenuFoto(); return; }
    if (typeof MCD !== "undefined" && MCD.abierto) { mcdAbrir(false); return; }
    if (typeof VER !== "undefined" && VER.abierto) { verAbrir(false); return; }
    if (typeof cancelarGestoCajon === "function" && cancelarGestoCajon()) return;
    if (typeof edicionCancelar === "function" && edicionCancelar()) return;
    limpiarSeleccion(); return;
  }
  if (despachar(ev, "linea")) { ev.preventDefault(); ev.stopPropagation(); }
}, true);

/** Guarda la imagen del cabezal como saldrá en el montaje. El motor la hace desde el original: tarda unos segundos y se puede seguir editando. */
async function guardarFotograma() {
  const b = $("#lin-fotograma");
  if (b.disabled) return;
  if (L.jugando) pausarLinea();
  const t = Math.min(tiempoLinea(), L.total - 0.02);
  b.disabled = true; b.classList.add("ocupado");
  estadoLinea("Guardando el fotograma…");
  const { status, d } = await pedirSeguro("POST", "/api/fotograma_guardar", { t_s: t });
  b.disabled = false; b.classList.remove("ocupado");
  if (status !== 200) return estadoLinea(errores(d, status).join(" · "), true);
  if (EN_APP && typeof mostrarFinCompilar === "function") { estadoLinea(""); mostrarFinCompilar(d.ruta.split("/").pop(), { carpeta: d.ruta.replace(/\/[^/]*$/, "") }); }
  else estadoLinea(`Guardado: ${d.ruta}`);
}

// --- selección de fragmentos en la línea ----------------------------------------------------------------------------

/** Clic selecciona solo ese bloque; `aditivo` (Ctrl) lo añade o lo quita; `rango` (Mayús) va desde el último elegido. */
function seleccionar(clave, { aditivo = false, rango = false } = {}) {
  const claves = L.items.map(x => x.clave);
  if (!claves.includes(clave)) return;
  if (rango && L.ancla && claves.includes(L.ancla)) {
    const a = claves.indexOf(L.ancla), b = claves.indexOf(clave);
    if (!aditivo) L.seleccion.clear();
    for (const k of claves.slice(Math.min(a, b), Math.max(a, b) + 1)) L.seleccion.add(k);
  } else if (aditivo) {
    if (L.seleccion.has(clave)) L.seleccion.delete(clave); else L.seleccion.add(clave);
    L.ancla = clave;
  } else {
    L.seleccion.clear(); L.seleccion.add(clave);
    L.ancla = clave;
  }
  pintarSeleccion();
}

/** Elige todos los bloques del segmento (el del último elegido o el del cabezal); si ya lo estaban, los de toda la línea. */
function seleccionarSegmento(sid = null) {
  const otraVez = !sid;
  if (!sid) {
    const x = L.items.find(i => i.clave === L.ancla) || itemEn(Math.min(tiempoLinea(), L.total - 1e-3));
    if (!x) return;
    sid = x.seg.id;
  }
  const suyos = L.items.filter(x => x.seg.id === sid);
  const ya = otraVez && suyos.length === L.seleccion.size && suyos.every(x => L.seleccion.has(x.clave));
  L.seleccion.clear();
  for (const x of ya ? L.items : suyos) L.seleccion.add(x.clave);
  L.ancla = suyos.length ? suyos[0].clave : null;
  pintarSeleccion();
}

function limpiarSeleccion() {
  L.seleccion.clear(); L.ancla = null;
  pintarSeleccion();
}

/** Clave -> número (desde 1) de cada fragmento elegido, en el orden de la línea: el mismo de las fichas. */
function numerosSeleccion() { return new Map(itemsSeleccionados().map((x, i) => [x.clave, i + 1])); }

/** Marca `.sel` y el número (`--n`, que el CSS pinta como insignia) de un bloque de la línea. */
function marcarSel(b, nums) {
  const n = nums.get(b.dataset.clave);
  b.classList.toggle("sel", !!n);
  if (n) b.style.setProperty("--n", n); else b.style.removeProperty("--n");
}

/** Repinta los bloques elegidos (marca y número) y la franja «Claude verá:». */
function pintarSeleccion() {
  const nums = numerosSeleccion();
  for (const b of $$(".tl-clip")) marcarSel(b, nums);
  pintarFichas();
  if (typeof pintarInspector === "function") pintarInspector();
  if (typeof alternativasCajon === "function") alternativasCajon();      // cajon.js carga después: resalta las alternativas del clip elegido
}

function itemsSeleccionados() { return L.items.filter(x => L.seleccion.has(x.clave)); }

// --- el contexto, a la vista: las fichas de «Claude verá:» -------------------------------------------------------------

/** Minutos:segundos (redondeado) de un instante dentro del clip. */
function mss(t) { const s = Math.round(t); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }

/** La ref de un fragmento: `<sid>/<archivo>@<entrada del trozo>` para un clip (la de `edicion.ref_de`; la entrada del
 * trozo, no la de la toma recortada y centrada) y `<sid>/<archivo>` para una foto. */
function refDe(x) {
  if (x.tipo === "foto") return `${x.seg.id}/${x.foto.archivo}`;
  const tm = x.toma, entrada = tm.trozo_entrada_s != null ? tm.trozo_entrada_s : tm.entrada_s;
  return `${x.seg.id}/${tm.archivo}@${Number(entrada).toFixed(1)}`;
}

/** Una ficha por fragmento del contexto que se envía (los mismos, en el mismo orden): {n, clave, ref, texto},
 * p. ej. «1 · Día 1 · GX011193 0:12–0:15». */
function fichasSeleccion() {
  const xs = itemsSeleccionados();
  return contextoSeleccion().fragmentos.map((f, i) => {
    const nombre = f.archivo.split("/").pop().replace(/\.[^.]+$/, "");
    const tramo = f.tipo === "foto" ? "" : ` ${mss(f.entrada_s)}–${mss(f.salida_s)}`;
    return { n: f.n, clave: xs[i].clave, ref: f.ref, texto: `${f.n} · ${nombre}${tramo}`, titulo: xs[i].seg.titulo || f.sid };
  });
}

function quitarFicha(clave) {
  L.seleccion.delete(clave);
  if (L.ancla === clave) L.ancla = null;
  if (L.resalta === clave) L.resalta = null;
  pintarSeleccion();
}

/** Resalta a la vez la ficha y el clip de `clave` (o ninguno, con null): el ratón sobre uno marca el otro. */
function resaltar(clave) {
  if ((L.resalta ?? null) === (clave ?? null)) return;          // sin cambios: ni un solo recorrido
  const antes = L.resalta;
  L.resalta = clave ?? null;
  const toca = (k, on) => {
    if (k == null) return;
    for (const b of $$(`.tl-clip[data-clave="${k}"]`)) b.classList.toggle("resalta", on);
    for (const f of $$(`.ficha[data-clave="${k}"]`)) f.classList.toggle("resalta", on);
  };
  toca(antes, false); toca(L.resalta, true);
}

/** Reescribe la franja «Claude verá:»: una ficha por fragmento, o «todo el montaje» si no hay selección. */
function pintarFichas() {
  const caja = $("#claude-fichas"), vacio = $("#claude-vacio"), todos = $("#claude-quitar-todos");
  const fs = fichasSeleccion();
  caja.textContent = "";
  for (const f of fs) {
    const el = document.createElement("span"), txt = document.createElement("span"), x = document.createElement("button");
    el.className = "ficha"; el.dataset.clave = f.clave;
    txt.textContent = f.texto; txt.title = f.titulo;
    x.className = "ficha-x"; x.type = "button"; x.textContent = "×"; x.title = "Quitar de la selección";
    x.addEventListener("click", () => quitarFicha(f.clave));
    el.addEventListener("mouseenter", () => resaltar(f.clave));
    el.addEventListener("mouseleave", () => resaltar(null));
    el.append(txt, x);
    caja.append(el);
  }
  pintarRapidasClaude();
  vacio.textContent = "todo el montaje";
  vacio.hidden = fs.length > 0;
  todos.hidden = fs.length < 2;
  if (L.resalta != null) {              // las fichas son nuevas: se marca la que sigue resaltada (o se olvida)
    const k = L.resalta; L.resalta = null;
    if (fs.some(f => f.clave === k)) resaltar(k);
  }
}

/** Lo que Claude necesita saber de la selección: cada fragmento con su ref (`<sid>/<archivo>@<entrada del trozo>`,
 * la misma que `edicion.ref_de`; la entrada del trozo, no la de la toma recortada y centrada). */
function contextoSeleccion() {
  const fragmentos = itemsSeleccionados().map((x, i) => {
    const base = { sid: x.seg.id, duracion_linea_s: r3(x.fin - x.ini), inicio_linea_s: r3(x.ini), fin_linea_s: r3(x.fin) };
    if (x.tipo === "foto") {
      return { n: i + 1, ref: refDe(x), sid: base.sid, archivo: x.foto.archivo, ...base, descripcion: x.foto.descripcion || "", ...(x.foto.titulo ? { titulo: x.foto.titulo } : {}), ...(x.foto.narracion ? { narracion: x.foto.narracion } : {}), ...(x.foto.marcadores ? { marcadores: x.foto.marcadores } : {}), tipo: "foto" };
    }
    const tm = x.toma;
    return { n: i + 1, ref: refDe(x), sid: base.sid, archivo: tm.archivo,
             entrada_s: tm.entrada_s, salida_s: tm.salida_s, ...(tm.velocidad ? { velocidad: tm.velocidad } : {}), ...(tm.rampa ? { rampa: tm.rampa } : {}), ...(tm.lenta ? { lenta: tm.lenta } : {}), ...(tm.recuadro ? { recuadro: tm.recuadro } : {}), ...base, voz: !!tm.voz, ancla: tm.ancla || null,
             tras: tm.tras || null, descripcion: tm.descripcion || "", ...(tm.titulo ? { titulo: tm.titulo } : {}), ...(tm.narracion ? { narracion: tm.narracion } : {}), ...(tm.marcadores ? { marcadores: tm.marcadores } : {}),
             ...(tm.voz_frases && tm.voz_frases.length ? { frases: tm.voz_frases.map(([, , texto, id]) => ({ id, texto })) } : {}), tipo: "video" };
  });
  const ctx = { proyecto: { titulo: st.proyecto ? st.proyecto.titulo : null }, cabezal_s: r3(tiempoLinea()),
                deshecho: CL.deshecho, fragmentos };
  if (hayMarcas()) ctx.rango = { desde_s: r3(L.marcas.a), hasta_s: r3(L.marcas.b) };
  return ctx;
}
function r3(x) { return Math.round(x * 1000) / 1000; }

// --- panel de Claude (solo en la app) -----------------------------------------------------------------------------------

const CL = { enCurso: false, deshecho: null, burbuja: null, instalado: false, texto: "", acciones: [], fichas: [],
             peticion: "", estado: "", inicio: 0, reloj: null, pintar: 0, ultimoTexto: "" };

function pintarEstadoClaude() {
  $("#claude-enviar").disabled = CL.enCurso;
  $("#claude-parar").disabled = !CL.enCurso;
  $("#claude-nueva").disabled = CL.enCurso;
  $("#claude-terminal").disabled = CL.enCurso;
  pintarPila();
}

/** Una burbuja del chat. Lo de Claude va en Markdown (seguro: `mdAHtml` escapa todo); lo demás, texto tal cual. */
function mensajeClaude(rol, texto, fichas) {
  const m = document.createElement("div"), t = document.createElement("div");
  m.className = `claude-msg ${rol}`; t.className = "claude-texto";
  if (rol === "claude") { t.classList.add("md"); t.innerHTML = mdAHtml(texto || ""); }
  else t.textContent = texto || "";
  m.append(t);
  if (fichas && fichas.length) {          // el contexto que llevó este encargo
    const f = document.createElement("div");
    f.className = "claude-fichas";
    f.textContent = `con ${plural(fichas.length, "fragmento", "fragmentos")}: ${fichas.map(x => x.texto).join("; ")}`;
    m.append(f);
  }
  $("#claude-hist").append(m);
  avanzarHistorial();
  return { m, t };
}
function avanzarHistorial() { const h = $("#claude-hist"); h.scrollTop = h.scrollHeight; }

/** Título de un segmento por su id (el sid si no está en la línea). */
function tituloSegmento(sid) {
  const x = L.items.find(i => i.seg && i.seg.id === sid);
  return (x && x.seg.titulo) || sid;
}

function elemento(etiqueta, clase, texto) {
  const e = document.createElement(etiqueta);
  if (clase) e.className = clase;
  if (texto != null) e.textContent = texto;
  return e;
}

/** El bloque de un encargo bajo la respuesta de Claude: cambios por fragmento (con Deshacer), comprobaciones,
 * avisos, errores, las órdenes plegadas, «Reintentar» si falló y la previa si es el último con cambios.
 * `e`: la entrada del historial ({acciones, lote, deshecho, ok, mensaje}); `fichas` y `peticion`: los del encargo. */
function bloqueEncargo(m, e, fichas, peticion, ultimo) {
  const acciones = e.acciones || [];
  const r = resumenCambios(acciones, fichas || [], tituloSegmento);
  const conLote = !!e.lote, deshecho = !!e.deshecho;
  const caja = elemento("div", "claude-encargo");
  if (conLote || r.filas.length) {
    const c = elemento("div", "claude-cambios" + (deshecho ? " deshecho" : ""));
    const cab = elemento("div", "claude-cambios-cab");
    cab.append(elemento("span", "claude-cambios-titulo", deshecho ? "Cambios (deshechos)" : "Cambios"));
    if (conLote && !deshecho) {
      const b = elemento("button", "claude-deshacer", "Deshacer");
      b.type = "button"; b.title = "Devuelve el montaje a como estaba antes de este encargo";
      b.addEventListener("click", () => deshacerUltimo(e.lote));
      cab.append(b);
    }
    c.append(cab);
    for (const f of r.filas) {
      const fila = elemento(f.clic && !deshecho ? "button" : "div", "claude-fila");
      if (f.clic && !deshecho) {
        fila.type = "button"; fila.title = "Selecciónalo en la línea";
        fila.addEventListener("click", () => irARefClaude(f.ref));
      }
      fila.append(elemento("span", "claude-fila-nombre", (f.n != null ? `${f.n} · ` : "") + f.nombre),
                  elemento("span", "claude-fila-cambios", f.cambios.join(" · ")));
      c.append(fila);
    }
    caja.append(c);
  }
  for (const k of r.comprobaciones) caja.append(elemento("div", "claude-comprobado", `${k.titulo}: ${k.texto}`));
  if (r.avisos.length) {
    const a = elemento("ul", "claude-avisos");
    for (const x of r.avisos) a.append(elemento("li", null, x));
    if (r.avisos.length > 2) {          // muchos: plegados, para que no tapen la respuesta
      const d = elemento("details", "claude-avisos-plegados");
      d.append(elemento("summary", null, `${r.avisos.length} avisos del motor`), a);
      caja.append(d);
    } else caja.append(a);
  }
  for (const x of r.errores) caja.append(elemento("div", "claude-error", x));
  if (acciones.length) {
    const d = elemento("details", "claude-ordenes");
    d.append(elemento("summary", null, plural(acciones.length, "orden", "órdenes")));
    for (const a of acciones) {
      const fallo = a.datos && a.datos.ok === false;
      const o = elemento("div", "claude-orden" + (fallo ? " fallo" : ""));
      const orden = typeof a.orden === "string" ? a.orden : JSON.stringify(a.orden);
      o.append(elemento("div", "claude-orden-txt", `${fallo ? "✗" : "✓"} ${orden}`));
      if (a.resultado) o.append(elemento("pre", "claude-orden-res", typeof a.resultado === "string" ? a.resultado : JSON.stringify(a.resultado)));
      d.append(o);
    }
    caja.append(d);
  }
  if (e.ok === false) {
    caja.append(elemento("div", "claude-error", e.mensaje || "El encargo no terminó bien"));
    if (peticion) {
      const b = elemento("button", "claude-reintentar", "Reintentar");
      b.type = "button"; b.title = "Vuelve a poner esta petición en la caja";
      b.addEventListener("click", () => { const t = $("#claude-texto"); t.value = peticion; t.focus(); });
      caja.append(b);
    }
  }
  if (ultimo && conLote && !deshecho) {
    const b = elemento("button", "claude-previa", "Exportar previa 540p");
    b.type = "button"; b.title = "Compila la previsualización en baja (o la añade a la cola)";
    b.addEventListener("click", () => { if (typeof compilarPrevia === "function") compilarPrevia(); });
    caja.append(b);
  }
  if (caja.children.length) m.append(caja);
}

/** Clic en una fila del resumen: selecciona ese fragmento y lleva el cabezal a su inicio. */
function irARefClaude(ref) {
  const x = L.items.find(i => refDe(i) === ref);
  if (!x) { mensajeClaude("app", "Ya no está en la línea"); return; }
  L.seleccion.clear(); L.seleccion.add(x.clave); L.ancla = x.clave;
  pintarSeleccion();
  buscarLinea(x.ini);
}

function pintarHistorialClaude(h) {
  $("#claude-hist").textContent = "";
  const lista = h || [];
  // la previa va en el último encargo que cambió algo (aunque después haya preguntas sin cambios)
  const ultimaClaude = lista.map(e => e.rol === "claude" && !!e.lote).lastIndexOf(true);
  let fichas = [], peticion = "";
  lista.forEach((e, i) => {
    if (e.rol === "arturo") { fichas = e.fichas || []; peticion = e.texto || ""; CL.ultimoTexto = peticion; }
    const rol = e.rol === "arturo" ? "arturo" : e.rol === "app" ? "app" : "claude";
    const { m } = mensajeClaude(rol, e.texto, e.rol === "arturo" ? e.fichas : null);
    if (rol === "claude") bloqueEncargo(m, e, fichas, peticion, i === ultimaClaude);
  });
  avanzarHistorial();
}

/** Antes de lanzar un encargo solo se espera a los guardados en curso (Claude edita lo guardado). */
async function esperarGuardados() {
  await Promise.all(PESTANAS.map(vaciarGuardados));
}

async function enviarClaude() {
  if (CL.enCurso) return;
  const caja = $("#claude-texto"), texto = String(caja.value || "").trim();
  if (!texto) return;
  CL.enCurso = true; pintarEstadoClaude();     // antes de cualquier await: un segundo clic no se cuela
  let burbuja = null, usuario = null;
  try {
    await esperarGuardados();
    const contexto = contextoSeleccion();
    const fichas = fichasSeleccion().map(({ n, ref, texto }) => ({ n, ref, texto }));
    // los mensajes, antes del invoke: los eventos de Rust pueden llegar antes de que este vuelva
    usuario = mensajeClaude("arturo", texto, fichas);
    burbuja = CL.burbuja = mensajeClaude("claude", "");
    burbuja.m.classList.add("pensando");
    Object.assign(CL, { texto: "", acciones: [], fichas, peticion: texto, ultimoTexto: texto, estado: "", deshecho: null });
    arrancarRelojClaude();
    await window.__TAURI__.core.invoke("claude_enviar", { texto, contexto, fichas });
    caja.value = "";
  } catch (e) {
    if (usuario) usuario.m.remove();
    if (burbuja) { burbuja.m.remove(); if (CL.burbuja === burbuja) CL.burbuja = null; }
    // «ya hay un encargo» lo rechaza Rust: el que corre es otro, no se toca su estado
    if (!/en curso/.test(String(e))) { CL.enCurso = false; pararRelojClaude(); pintarEstadoClaude(); }
    mensajeClaude("app", String(e)).m.classList.add("error");
  }
}

/** El estado en vivo: «Ajustando GX011193… · 0:12» en la barra y en la burbuja vacía. */
function pintarRelojClaude() {
  const s = Math.floor((Date.now() - CL.inicio) / 1000);
  const txt = `${CL.estado || "Claude está trabajando…"} · ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  $("#claude-estado").textContent = txt;
  if (CL.burbuja) CL.burbuja.t.dataset.estado = CL.estado || "Pensando…";
}
function arrancarRelojClaude() {
  pararRelojClaude();
  CL.inicio = Date.now();
  pintarRelojClaude();
  CL.reloj = setInterval(pintarRelojClaude, 1000);
}
function pararRelojClaude() {
  if (CL.reloj) clearInterval(CL.reloj);
  CL.reloj = null;
  $("#claude-estado").textContent = "";
}

/** Repinta el Markdown de la burbuja en curso como mucho una vez por fotograma. */
function repintarTextoClaude() {
  if (CL.pintar) return;
  CL.pintar = requestAnimationFrame(() => {
    CL.pintar = 0;
    if (CL.burbuja) { CL.burbuja.t.innerHTML = mdAHtml(CL.texto); avanzarHistorial(); }
  });
}

function claudeTexto(p) {
  if (!CL.burbuja) { CL.burbuja = mensajeClaude("claude", ""); }
  CL.texto += (p && p.texto) || "";
  repintarTextoClaude();
}

function claudeEmpieza(p) {
  CL.estado = estadoDeOrden(p && p.orden);
  if (CL.enCurso) pintarRelojClaude();
}

function claudeAccion(p) {
  if (!CL.burbuja) CL.burbuja = mensajeClaude("claude", "");
  CL.acciones.push(p || {});
}

function claudeFin(p) {
  p = p || {};
  CL.enCurso = false;
  pararRelojClaude();
  if (!CL.burbuja) CL.burbuja = mensajeClaude("claude", "");
  const b = CL.burbuja;
  b.m.classList.remove("pensando");
  if (CL.pintar) { cancelAnimationFrame(CL.pintar); CL.pintar = 0; }
  b.t.innerHTML = mdAHtml(CL.texto);
  if (p.lote) for (const x of $$(".claude-previa")) x.remove();     // la previa solo va en el último encargo con cambios
  bloqueEncargo(b.m, { acciones: CL.acciones, lote: p.lote || null, deshecho: false, ok: p.ok, mensaje: p.mensaje },
                CL.fichas, CL.peticion, true);
  avanzarHistorial();
  CL.burbuja = null;
  // Sin «coste»: con la suscripción no se cobra nada (claude da el equivalente en precio de API).
  pintarEstadoClaude();
  if (p.ediciones) refrescarPila();                        // Claude añadió lotes a la pila
  if (p.ediciones) {
    if (st.pestana === "linea") cargarLinea(null, st.seqNav);      // el cabezal y lo elegido se quedan donde están
    else $("#aviso-fuera").hidden = false;                 // red de seguridad: los datos de otra pestaña pueden estar viejos
  }
}

/** Botones de petición rápida según la selección: rellenan la caja, no envían. */
function pintarRapidasClaude() {
  const caja = $("#claude-rapidas");
  if (!caja || !EN_APP) return;
  caja.textContent = "";
  for (const t of peticionesRapidas(contextoSeleccion().fragmentos)) {
    const b = elemento("button", "claude-rapida", t);
    b.type = "button";
    b.addEventListener("click", () => { const c = $("#claude-texto"); c.value = t; c.focus(); });
    caja.append(b);
  }
}

const ESPERA_EDICION_MS = 10000;     // tope de la espera a que acabe una edición de la línea en vuelo

/** Antes de compilar o deshacer: manda lo que esté por guardar (pestañas y deslizadores del inspector) y espera a que
 *  acabe la edición de la línea en vuelo (`EDL.ocupado`), con un tope. -> null si todo está en disco, o el motivo
 *  (texto) si no se pudo y no hay que seguir. */
async function vaciarPendiente() {
  try {
    await Promise.all(PESTANAS.map(vaciarGuardados));
    if (typeof insVaciar === "function") await insVaciar();
  } catch (e) { /* el error ya se ve en la pestaña */ }
  if (typeof EDL === "undefined") return null;
  for (let t = 0; EDL.ocupado && t < ESPERA_EDICION_MS; t += 50) await new Promise(r => setTimeout(r, 50));
  if (EDL.ocupado) return "Hay una edición sin terminar de guardar; espera un momento y vuelve a intentarlo.";
  if (typeof insVaciar === "function") await insVaciar();      // lo que se tocó mientras esperaba
  return null;
}

/** Deshace el último lote (de la línea, de otra pestaña o de Claude) y recarga la línea. Lo usan el botón ↶ y Ctrl+Z. En
 * la app va por Rust (`claude_deshacer`), que deja a Claude la nota «se deshizo el lote…» y la entrada del historial; en el
 * estudio web (sin Claude), por `/api/deshacer`. */
async function deshacerUltimo(lote = null) { return invertirUltimo("deshacer", lote); }

/** Rehace lo último deshecho (↷, Ctrl+Mayús+Z, Ctrl+Y). En la app va por Rust (`claude_rehacer`: nota para Claude y marca
 * del historial, simétrico a deshacer); en el estudio web, por `/api/rehacer`. */
async function rehacerUltimo() { return invertirUltimo("rehacer", null); }

/** Qué hay en la pila (de `GET /api/estado`) y a partir de ahí, qué botones ↶ ↷ se pueden pulsar. */
function pintarPila() {
  const p = L.pila || {};
  $("#lin-deshacer").disabled = CL.enCurso || p.hay_deshacer === false;     // con Claude trabajando no se deshace nada
  $("#lin-rehacer").disabled = CL.enCurso || !p.hay_rehacer;
}
let seqPila = 0;
async function refrescarPila(pila) {
  const mi = ++seqPila;
  if (!pila) {
    try { const { status, d } = await pedirSeguro("GET", "/api/estado"); pila = status === 200 && d ? d.pila : null; } catch (e) { pila = null; }
    if (mi !== seqPila) return;                  // llegó otra consulta después: esta respuesta es vieja
  }
  L.pila = pila ? { hay_deshacer: pila.hay_deshacer, hay_rehacer: pila.hay_rehacer } : { hay_deshacer: undefined, hay_rehacer: false };
  pintarPila();
}

async function invertirUltimo(sentido, lote) {
  if (CL.enCurso) return;
  const rehacer = sentido === "rehacer";
  const invocar = async forzar => {
    if (EN_APP) return window.__TAURI__.core.invoke(rehacer ? "claude_rehacer" : "claude_deshacer", rehacer ? { forzar } : { forzar, lote });
    const { status, d } = await pedirSeguro("POST", "/api/" + sentido, forzar ? { forzar: true } : {});
    return status === 200 ? d : { ...(d || {}), errores: errores(d, status) };
  };
  const aviso = (txt, error) => {
    if (EN_APP) mensajeClaude("app", txt).m.classList.toggle("error", error);
    else estadoLinea(txt, error);
  };
  const motivo = await vaciarPendiente();
  if (motivo) { aviso(`No se ${rehacer ? "rehizo" : "deshizo"} nada: ${motivo}`, true); return; }
  try {
    let r = await invocar(false);
    if (r && r.necesita_forzar) {
      const pregunta = lote
        ? "Después de este encargo hubo más cambios en los mismos segmentos (de Claude o tuyos). Deshacerlo los quita también. ¿Seguir?"
        : `${(r.errores || []).join("\n")}\n\nSi sigues, se pisan esos cambios. ¿${rehacer ? "Rehacer" : "Deshacer"} igualmente?`;
      if (!(await consultar(pregunta, rehacer ? "Rehacer" : "Deshacer"))) return;
      r = await invocar(true);
    }
    if (r && r.errores && !r.lote) { aviso(r.errores.join("\n"), true); refrescarPila(); return; }
    if (EN_APP) {
      // rehacer vuelve a dar por aplicado lo deshecho; deshacer lo guarda para el aviso del panel
      CL.deshecho = !rehacer && r && r.lote ? { lote: r.lote, ficheros: r.ficheros || [] } : null;
      // el historial ya trae la nota «se deshizo/rehízo…» y el encargo marcado (o desmarcado) como deshecho
      try { pintarHistorialClaude(await window.__TAURI__.core.invoke("claude_historial")); }
      catch (e) { aviso(`Se ${rehacer ? "rehízo" : "deshizo"} el lote ${r && r.lote ? r.lote : ""}`.trim(), false); }
    }
    await cargarLinea(null, st.seqNav);                // sin segmento: el cabezal y lo elegido se quedan donde están
    refrescarPila(r && typeof r.hay_deshacer === "boolean" ? { hay_deshacer: r.hay_deshacer, hay_rehacer: !!r.hay_rehacer } : undefined);
  } catch (e) {
    aviso(String(e), true);
  }
}

async function nuevaConversacionClaude() {
  if (CL.enCurso) return;
  try { await window.__TAURI__.core.invoke("claude_nueva"); } catch (e) { mensajeClaude("app", String(e)); return; }
  $("#claude-hist").textContent = "";
  CL.deshecho = null; CL.burbuja = null;
  pararRelojClaude();
}

async function terminalClaude() {
  if (CL.enCurso) return;
  try { await window.__TAURI__.core.invoke("claude_terminal"); } catch (e) { mensajeClaude("app", String(e)); }
}

/** Muestra el panel (solo en la app), engancha sus botones y los eventos de Rust y carga el historial. */
async function instalarPanelClaude() {
  $("#claude-panel").hidden = !EN_APP;
  $("#div-claude").hidden = !EN_APP;
  $("#p-linea").classList.toggle("con-claude", EN_APP);
  if (!EN_APP || CL.instalado) return;
  CL.instalado = true;
  $("#claude-enviar").addEventListener("click", enviarClaude);
  $("#claude-parar").addEventListener("click", () => window.__TAURI__.core.invoke("claude_parar"));
  $("#claude-quitar-todos").addEventListener("click", limpiarSeleccion);
  // el menú «⋯»: Nueva conversación y Terminal
  const menu = $("#claude-menu");
  $("#claude-mas").addEventListener("click", () => { menu.hidden = !menu.hidden; });
  $("#claude-nueva").addEventListener("click", () => { menu.hidden = true; nuevaConversacionClaude(); });
  $("#claude-terminal").addEventListener("click", () => { menu.hidden = true; terminalClaude(); });
  document.addEventListener("click", e => {
    if (!(e.target && typeof e.target.closest === "function" && e.target.closest(".claude-mas-caja"))) menu.hidden = true;
  });
  document.addEventListener("keydown", e => { if (e.key === "Escape") menu.hidden = true; });
  $("#claude-texto").addEventListener("keydown", ev => {
    if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); enviarClaude(); }
    // ↑ con la caja vacía: el último mensaje enviado
    else if (ev.key === "ArrowUp" && !ev.target.value && CL.ultimoTexto) { ev.preventDefault(); ev.target.value = CL.ultimoTexto; }
  });
  const ev = window.__TAURI__.event;
  if (ev && typeof ev.listen === "function") {
    ev.listen("claude-texto", e => claudeTexto(e.payload));
    ev.listen("claude-empieza", e => claudeEmpieza(e.payload));
    ev.listen("claude-accion", e => claudeAccion(e.payload));
    ev.listen("claude-fin", e => claudeFin(e.payload));
  }
  pintarEstadoClaude();
  pintarFichas();
  pintarRapidasClaude();
  try { pintarHistorialClaude(await window.__TAURI__.core.invoke("claude_historial")); } catch (e) { /* sin historial */ }
}

// =================================================================================================================
// Zoom de toda la interfaz (solo en la app; en el navegador manda el zoom del propio navegador)
// =================================================================================================================

const ZOOM = { actual: 1, min: 0.6, max: 2, paso: 0.1, temporizador: null };

/** El zoom un paso más cerca (dir > 0), más lejos (dir < 0) o el 100 % (dir === 0); acotado y a 2 decimales. */
function zoomSiguiente(actual, dir) {
  if (!dir) return 1;
  return Math.round(limitar(actual + (dir > 0 ? ZOOM.paso : -ZOOM.paso), ZOOM.min, ZOOM.max) * 100) / 100;
}

/** El cambio ya está hecho (lo llama también Rust, desde el menú Ver): indicador y repintado de la línea. */
function zoomAplicado(z) {
  ZOOM.actual = z;
  medirCabeza();                                   // el zoom cambia el alto de la cabecera, y con él el de la Línea
  if (st.pestana === "linea") aplicarPaneles({}, false);
  let el = document.getElementById("zoom-indicador");
  if (!el) {
    el = document.createElement("div");
    el.id = "zoom-indicador";
    el.setAttribute("role", "status");
    document.body.appendChild(el);
  }
  el.textContent = Math.round(z * 100) + " %";
  el.classList.add("visible");
  clearTimeout(ZOOM.temporizador);
  ZOOM.temporizador = setTimeout(() => el.classList.remove("visible"), 1000);
  // puede que el cambio de zoom no dispare «resize»: la línea se repinta por si acaso, ya con el tamaño nuevo
  setTimeout(() => { if (st.pestana === "linea" && L.total) pintarPista(); }, 60);
}

async function pedirZoom(dir) {
  const nuevo = zoomSiguiente(ZOOM.actual, dir);
  ZOOM.actual = nuevo;
  try {
    const z = await window.__TAURI__.core.invoke("fijar_zoom", { factor: nuevo });
    zoomAplicado(typeof z === "number" ? z : nuevo);
  } catch (e) { console.error("zoom:", e); }
}

function instalarZoomInterfaz() {
  // Ctrl+rueda en cualquier sitio menos en la línea de tiempo, que ya la usa para su propio zoom
  window.addEventListener("wheel", ev => {
    if (!(ev.ctrlKey || ev.metaKey)) return;
    if (ev.target && typeof ev.target.closest === "function" && ev.target.closest("#tl-scroll")) return;
    ev.preventDefault();
    if (ev.deltaY) pedirZoom(ev.deltaY < 0 ? 1 : -1);
  }, { passive: false, capture: true });
  document.addEventListener("keydown", ev => {
    if (!(ev.ctrlKey || ev.metaKey) || ev.altKey || enCampo(ev.target)) return;
    const dir = ev.key === "=" || ev.key === "+" ? 1 : ev.key === "-" || ev.key === "_" ? -1 : ev.key === "0" ? 0 : null;
    if (dir === null) return;
    ev.preventDefault();
    pedirZoom(dir);
  });
}

// =================================================================================================================
// Música
// =================================================================================================================

const M = st.mus;

function cancionDe(nombre) { return (M.datos && M.datos.canciones.find(c => c.cancion === nombre)) || null; }
function cancionActual() { return cancionDe(M.cancion); }
function barras(c) { return (c && c.compases) || []; }
function compasCercano(c, t) {
  const bs = barras(c);
  if (!bs.length) return t;
  return bs.reduce((m, b) => Math.abs(b - t) < Math.abs(m - t) ? b : m, bs[0]);
}
function compasesEntre(c, a, b) { return barras(c).filter(x => x >= a - 1e-6 && x <= b + 1e-6).length - 1; }

async function cargarMusica(sid, nav) {
  const seq = ++M.seqCarga;
  lista($("#mus-errores"), []); lista($("#mus-avisos"), []); lista($("#mus-revisar"), []);
  const r = await pedirSeguro("GET", "/api/musica");
  if (seq !== M.seqCarga || !vigente(nav)) return;
  if (r.status !== 200) {
    M.sid = null; M.datos = null;
    lista($("#mus-errores"), ["No se pudo cargar la música:"].concat(errores(r.d, r.status)));
    return;
  }
  M.datos = r.d;
  M.sid = sid;
  adoptarRev("musica", r.d);
  const s = st.proyecto.segmentos.find(x => x.id === sid);
  const elegido = (sid !== null && r.d.segmentos[sid]) || null;
  M.cancion = (elegido && elegido.cancion) || (s && s.cancion) || null;
  const c = cancionActual();
  if (!c && M.cancion) {
    // el nombre puede no ser el canónico (p. ej. con extensión): se busca por archivo o sin mayúsculas
    const x = M.datos.canciones.find(k => [k.archivo, k.cancion].some(n => n && n.toLowerCase() === M.cancion.toLowerCase()));
    if (x) M.cancion = x.cancion;
  }
  const tr = elegido && elegido.tramo;
  M.ini = tr ? tr.inicio_s : null; M.fin = tr ? tr.fin_s : null;
  M.saltos = (tr && tr.saltos) || [];
  M.auto = elegido ? elegido.auto : null;
  pintarSelectorCanciones();
  marcarMusica(sid === null ? "" : tr ? (M.auto === false ? "Tramo a mano" : "Tramo automático")
    : "Sin tramo: arrastra sobre la onda para elegirlo", false);
  pintarMusica();
}

function pintarSelectorCanciones() {
  const sel = $("#mus-cancion");
  sel.textContent = "";
  const cs = (M.datos && M.datos.canciones) || [];
  if (!cancionActual()) {
    const o = document.createElement("option");
    o.value = ""; o.textContent = cs.length ? (M.cancion ? `«${M.cancion}» no está analizada` : "— elige canción —")
      : "no hay canciones (montador musica analizar)";
    sel.append(o);
  }
  for (const c of cs) {
    const o = document.createElement("option");
    o.value = c.cancion;
    const extra = [c.duracion_s != null ? mmss(c.duracion_s) : null, c.bpm ? `${num(c.bpm, 0)} bpm` : null,
      c.revisar ? "por revisar" : null, c.ausente ? "ausente" : null].filter(Boolean);
    o.textContent = `${c.cancion}${extra.length ? " · " + extra.join(" · ") : ""}`;
    sel.append(o);
  }
  sel.value = cancionActual() ? M.cancion : "";
  sel.disabled = M.sid === null || !cs.length;
}

function marcarMusica(texto, sucio) {
  M.sucio = sucio;
  estadoPestana("musica", texto);
  pintarPestanas();
}

function pintarMusica() {
  const c = cancionActual(), info = $("#mus-info");
  info.textContent = "";
  if (c) {
    info.append(`${c.tiempos_compas} pulsos por compás`
      + ` · ${c.estribillo_s == null ? "sin estribillo" : "estribillo en " + mmss(c.estribillo_s)}`);
  }
  const revisar = [];
  if (c && c.revisar) {
    revisar.push(`Ritmo dudoso${c.bpm_alternativo ? ` (quizá ${num(c.bpm_alternativo, 1)} bpm)` : ""}: compruébalo con el metrónomo`);
  }
  if (c && c.ausente) revisar.push(`«${c.cancion}» no está en su carpeta de música`);
  if (c && !c.audio) revisar.push(`«${c.cancion}» no se puede escuchar: falta su copia en audio/`);
  if (c && !barras(c).length) revisar.push(`«${c.cancion}» no tiene compases: no se puede elegir tramo.`);
  lista($("#mus-revisar"), revisar);
  const hayTr = c && M.ini != null && M.fin != null && M.fin > M.ini;
  const tr = $("#mus-tramo"), partes = hayTr ? trozosMusica() : [], dura = partes.reduce((k, [a, b]) => k + b - a, 0);
  const s = st.proyecto && st.proyecto.segmentos.find(x => x.id === M.sid);
  tr.textContent = hayTr ? `Tramo ${mmss(M.ini)}–${mmss(M.fin)} · `
    + plural(partes.reduce((k, [a, b]) => k + compasesEntre(c, compasCercano(c, a), compasCercano(c, b)), 0), "compás", "compases")
    + (c.estribillo_s != null ? (c.estribillo_s >= M.ini && c.estribillo_s < M.fin ? " · con el estribillo dentro" : " · sin el estribillo")
      : "") : "Sin tramo";
  const campo = $("#mus-dura");
  if (document.activeElement !== campo || M.midiendo) campo.value = hayTr ? mmss(dura) : "";
  campo.disabled = $("#mus-clips").disabled = !hayTr || !!M.midiendo;
  $("#mus-clips .rotulo").textContent = s && s.tipo === "fotos" ? "A las fotos" : "A los clips";
  $("#mus-entera").hidden = !M.saltos.length;
  $("#mus-entera").disabled = !!M.midiendo;
  $("#mus-escuchar").disabled = !(hayTr && c.audio);
  $("#mus-metronomo").disabled = !(hayTr && c.audio && c.pulsos.length);
  $("#mus-parar").disabled = !(st.activo && st.activo.musica);
  $("#mus-sin-estribillo").disabled = !(c && c.estribillo_s != null);
  dibujarOnda();
}

/** Lo que suena, en segundos de la canción: [[a, b], …]. Sin saltos, el tramo entero (a_medida.trozos). */
function trozosMusica() {
  const res = [];
  let a = M.ini;
  for (const [desde, hasta] of M.saltos) { res.push([a, desde]); a = hasta; }
  return [...res, [a, M.fin]];
}

/** «1:30», «90» o «1:30,5» -> segundos; NaN si no se entiende. */
function leerDuracion(texto) {
  const m = /^\s*(?:(\d+):)?(\d+(?:[.,]\d+)?)\s*s?\s*$/.exec(texto);
  return m ? (m[1] ? Number(m[1]) * 60 : 0) + Number(m[2].replace(",", ".")) : NaN;
}

/** Alarga o acorta la música del segmento por compases: `dura` en segundos, "clips" (lo que pida lo elegido) o null (el tramo entero). */
async function musicaAMedida(dura) {
  if (M.sid === null || M.midiendo) return;
  if (Number.isNaN(dura)) { pintarMusica(); return; }
  const sid = M.sid, nav = st.seqNav;
  desactivar();
  M.midiendo = true;
  $("#mus-estado-audio").textContent = "Ajustando…";
  pintarMusica();
  let r;
  try {
    await vaciarGuardados("musica");
    r = await pedirSeguro("POST", "/api/editar", { accion: "musica", sid, cambios: { duracion_s: dura } });
  } finally {
    M.midiendo = false;
    $("#mus-estado-audio").textContent = "";
  }
  if (sid !== M.sid || !vigente(nav)) return;
  if (r.status === 200) await cargarMusica(sid, nav);
  lista($("#mus-errores"), r.status === 200 ? [] : errores(r.d, r.status));
  if (r.status === 200) lista($("#mus-avisos"), r.d.avisos || []);
  pintarMusica();
  if (await cargarProyecto()) pintarSelectorSegmentos();
}

function color(nombre) { return getComputedStyle(document.documentElement).getPropertyValue(nombre).trim() || "#888"; }

function dibujarOnda() {
  const cv = $("#mus-onda"), c = cancionActual();
  const ancho = cv.clientWidth || 1200, alto = cv.clientHeight || 200, dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(ancho * dpr) || cv.height !== Math.round(alto * dpr)) {
    cv.width = Math.round(ancho * dpr); cv.height = Math.round(alto * dpr);
  }
  const g = cv.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, ancho, alto);
  g.fillStyle = color("--linea"); g.fillRect(0, 0, ancho, alto);
  const dur = c && c.duracion_s;
  $("#mus-l-ini").textContent = dur ? "0:00,0" : "";
  $("#mus-l-fin").textContent = dur ? mmss(dur) : "";
  if (!dur) {
    g.fillStyle = color("--suave"); g.font = "14px system-ui, sans-serif";
    g.fillText(c ? "La canción no tiene duración" : "Elige una canción", 16, alto / 2);
    return;
  }
  const X = t => t / dur * ancho, ARRIBA = 16;
  const hayTr = M.ini != null && M.fin != null && M.fin > M.ini;
  // lo que suena del tramo: con saltos, puede haber partes que no
  const suena = hayTr ? trozosMusica() : [];
  g.fillStyle = color("--tramo-fondo");
  for (const [a, b] of sinRepetir(suena)) g.fillRect(X(a), 0, X(b) - X(a), alto);
  // energía
  const en = c.energia || [], max = Math.max(1e-9, ...en.map(p => p.rms));
  const onda = color("--onda"), ondaTramo = color("--onda-tramo");
  for (let i = 0; i < en.length; i++) {
    const t0 = en[i].t, t1 = i + 1 < en.length ? en[i + 1].t : Math.min(dur, t0 + (en.length > 1 ? en[1].t - en[0].t : 0.5));
    const h = (alto - ARRIBA - 4) * en[i].rms / max;
    const dentro = suena.some(([a, b]) => t0 >= a - 1e-6 && t0 < b);
    g.fillStyle = dentro ? ondaTramo : onda;
    g.fillRect(X(t0), alto - h, Math.max(1, X(t1) - X(t0) - (X(t1) - X(t0) > 3 ? 1 : 0)), h);
  }
  // compases (cada 4, más marcado y con su número)
  const bs = barras(c);
  const paso = Math.max(1, Math.ceil(28 / Math.max(1e-9, X(c.compas_s || 2))));   // que no se pisen los números
  g.font = "10px system-ui, sans-serif"; g.textBaseline = "top";
  const cFuerte = color("--compas-fuerte"), cDebil = color("--compas"), cSuave = color("--suave");
  bs.forEach((b, k) => {
    const fuerte = k % 4 === 0;
    g.fillStyle = fuerte ? cFuerte : cDebil;
    g.fillRect(Math.round(X(b)), fuerte ? 0 : ARRIBA, 1, alto);
    if (fuerte && k % (4 * Math.ceil(paso / 4)) === 0) { g.fillStyle = cSuave; g.fillText(String(k + 1), X(b) + 2, 2); }
  });
  // bordes del tramo
  if (hayTr) {
    g.fillStyle = ondaTramo;
    g.fillRect(X(M.ini) - 1, 0, 2, alto); g.fillRect(X(M.fin) - 1, 0, 2, alto);
  }
  // los saltos: de dónde a dónde
  g.strokeStyle = g.fillStyle = color("--texto"); g.lineWidth = 1.5;
  for (const [desde, hasta] of hayTr ? M.saltos : []) {
    const a = X(desde), b = X(hasta), y = alto * .62, pico = y - Math.min(alto * .4, 18 + Math.abs(b - a) * .25);
    g.beginPath(); g.moveTo(a, y); g.bezierCurveTo(a, pico, b, pico, b, y); g.stroke();
    g.beginPath(); g.moveTo(b, y + 6); g.lineTo(b - 4, y - 2); g.lineTo(b + 4, y - 2); g.closePath(); g.fill();
    g.fillRect(a - 1, y - 1, 2, 5);
  }
  // estribillo
  if (c.estribillo_s != null) {
    g.fillStyle = color("--estribillo");
    g.fillRect(X(c.estribillo_s) - 1, 0, 3, alto);
    g.font = "bold 11px system-ui, sans-serif";
    const txt = "estribillo", w = g.measureText(txt).width;
    g.fillText(txt, Math.min(X(c.estribillo_s) + 4, ancho - w - 2), ARRIBA);
  }
  // cabezal
  if (M.cabezal != null) {
    g.fillStyle = color("--cabezal");
    g.fillRect(X(M.cabezal) - 1, 0, 2, alto);
  }
  // posición del ratón
  if (M.hover != null) {
    g.fillStyle = color("--texto"); g.globalAlpha = .35;
    g.fillRect(X(M.hover), 0, 1, alto); g.globalAlpha = 1;
  }
}

/** Los trozos, unidos donde se pisan (al alargar, una parte suena dos veces). */
function sinRepetir(partes) {
  const res = [];
  for (const [a, b] of [...partes].sort((x, y) => x[0] - y[0])) {
    const u = res[res.length - 1];
    if (u && a <= u[1]) u[1] = Math.max(u[1], b); else res.push([a, b]);
  }
  return res;
}

function tDeEvento(ev) {
  const c = cancionActual(), cv = $("#mus-onda"), r = cv.getBoundingClientRect();
  return limitar((ev.clientX - r.left) / r.width, 0, 1) * ((c && c.duracion_s) || 0);
}

/** El tramo [a, b] llevado al compás más cercano, al menos de un compás. */
function tramoAlCompas(c, a, b) {
  let ini = compasCercano(c, Math.min(a, b)), fin = compasCercano(c, Math.max(a, b));
  if (fin <= ini) {
    const sig = barras(c).find(x => x > ini + 1e-6);
    if (sig === undefined) { const ant = [...barras(c)].reverse().find(x => x < ini - 1e-6); if (ant === undefined) return null; fin = ini; ini = ant; }
    else fin = sig;
  }
  return { ini, fin };
}

function instalarOnda() {
  const cv = $("#mus-onda");
  cv.addEventListener("pointerdown", ev => {
    const c = cancionActual();
    if (!c || !c.duracion_s || ev.button !== 0) return;
    const t = tDeEvento(ev);
    if (ev.shiftKey) { marcarEstribillo(t); return; }
    if (!barras(c).length) return;
    const r = cv.getBoundingClientRect(), px = s => s / c.duracion_s * r.width, x = ev.clientX - r.left;
    let modo = "nuevo", fijo = t;
    if (M.ini != null && M.fin != null) {
      if (Math.abs(x - px(M.ini)) <= 6) { modo = "borde"; fijo = M.fin; }
      else if (Math.abs(x - px(M.fin)) <= 6) { modo = "borde"; fijo = M.ini; }
    }
    M.gesto = { modo, fijo, x0: ev.clientX, movido: modo === "borde", t0: t };
    cv.setPointerCapture(ev.pointerId);
  });
  cv.addEventListener("pointermove", ev => {
    const c = cancionActual();
    if (!c || !c.duracion_s) return;
    const t = tDeEvento(ev);
    M.hover = t;
    const k = barras(c).filter(b => b <= t + 1e-6).length;
    $("#mus-l-pos").textContent = `${mmss(t)}${k ? ` · compás ${k}` : ""}`;
    const g = M.gesto;
    if (g) {
      if (!g.movido && Math.abs(ev.clientX - g.x0) > 3) g.movido = true;
      if (g.movido) {
        const tr = tramoAlCompas(c, g.fijo, t);
        if (tr) { M.ini = tr.ini; M.fin = tr.fin; M.saltos = []; M.ediciones++; }
        pintarMusica();
        return;
      }
    }
    dibujarOnda();
  });
  const soltar = ev => {
    const g = M.gesto;
    M.gesto = null;
    if (!g) return;
    try { cv.releasePointerCapture(ev.pointerId); } catch (e) { /* nada */ }
    if (g.movido) {
      desactivar();
      M.ediciones++;
      marcarMusica("Guardando…", true);
      lista($("#mus-avisos"), []);
      pintarMusica();
      programarGuardado("musica", true);                // al soltar el recorte
    } else if (st.activo && st.activo.musica && st.activo.saltar) {
      st.activo.saltar(g.t0);                           // clic durante la escucha: salta ahí (dentro del tramo)
    }
  };
  cv.addEventListener("pointerup", soltar);
  cv.addEventListener("pointercancel", soltar);
  cv.addEventListener("pointerleave", () => { M.hover = null; $("#mus-l-pos").textContent = ""; if (!M.gesto) dibujarOnda(); });
  window.addEventListener("resize", () => { if (st.pestana === "musica") dibujarOnda(); medirCabeza(); });
  try {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if (st.pestana === "musica") dibujarOnda(); });
  } catch (e) { /* navegador antiguo */ }
}

function cambiarCancion(nombre) {
  const c = cancionDe(nombre);
  if (!c) { pintarSelectorCanciones(); return; }
  desactivar();
  const largo = M.ini != null && M.fin != null ? M.fin - M.ini : null;
  M.cancion = c.cancion;
  M.saltos = [];
  const bs = barras(c);
  if (bs.length >= 2) {
    // el mismo largo desde el primer compás (o la canción entera si no llega)
    const tr = tramoAlCompas(c, bs[0], largo != null ? Math.min(bs[0] + largo, bs[bs.length - 1]) : bs[bs.length - 1]);
    M.ini = tr ? tr.ini : null; M.fin = tr ? tr.fin : null;
  } else { M.ini = null; M.fin = null; }
  M.ediciones++;
  marcarMusica("Guardando…", true);
  lista($("#mus-avisos"), []);
  pintarMusica();
  programarGuardado("musica", true);
}

async function marcarEstribillo(t, quitar = false) {
  const c = cancionActual();
  if (!c || M.marcando) return;
  const que = quitar ? `¿Quitar el estribillo de «${c.cancion}»?`
    : `¿Marcar el estribillo de «${c.cancion}» en ${mmss(compasCercano(c, t))} (al compás)?`;
  M.marcando = true;
  if (!(await consultar(`${que}\nVale para todos los segmentos que usan esta canción.`, quitar ? "Quitar" : "Marcar"))) { M.marcando = false; return; }
  try {
    const conrev = conRev("musica", { cancion: c.cancion, estribillo_s: quitar ? null : redondear(t) });
    if (!conrev) { lista($("#mus-errores"), [`${SIN_REV}: no se ${quitar ? "quitó" : "marcó"} el estribillo.`]); return; }
    const { status, d } = await pedir("POST", "/api/musica/ajustar", conrev);
    if (tratarRev("musica", status, d)) {
      M.soloRecargar = true; pintarConflicto("musica");     // «Guardar de todos modos» guardaría el tramo, no el estribillo
      lista($("#mus-errores"), [`${CAMBIADO_FUERA}: no se ${quitar ? "quitó" : "marcó"} el estribillo. Recarga y vuelve a intentarlo.`]);
      return;
    }
    if (status !== 200) { lista($("#mus-errores"), errores(d, status)); return; }
    const i = M.datos.canciones.findIndex(x => x.cancion === c.cancion);
    if (i >= 0) M.datos.canciones[i] = d.cancion;
    lista($("#mus-errores"), []);
    lista($("#mus-avisos"), [quitar ? "Estribillo quitado." : `Estribillo marcado en ${mmss(d.cancion.estribillo_s)}.`]);
    pintarSelectorCanciones();
    pintarMusica();
  } catch (e) {
    lista($("#mus-errores"), ["sin conexión con el servidor"]);
  } finally {
    M.marcando = false;
  }
}

async function guardarMusica() {
  const c = cancionActual();
  if (M.sid === null || M.guardando || !c || M.ini == null || M.fin == null) return;
  const sid = M.sid, ed = M.ediciones;
  M.guardando = true;
  try {
    const conrev = conRev("musica", { cancion: c.cancion, inicio_s: redondear(M.ini), fin_s: redondear(M.fin) });
    if (!conrev) { marcarMusica(SIN_REV, true); return; }
    const { status, d } = await pedir("POST", `/api/musica/${encodeURIComponent(sid)}`, conrev);
    if (sid !== M.sid) return;
    if (tratarRev("musica", status, d)) return;
    if (status === 200) {
      M.datos.segmentos[sid] = { cancion: d.cancion, tramo: { inicio_s: d.inicio_s, fin_s: d.fin_s }, auto: false };
      if (M.ediciones === ed) {
        M.ini = d.inicio_s; M.fin = d.fin_s; M.auto = false;
        marcarMusica("Guardado", false);
      } else {
        marcarMusica("Guardando…", true);               // lo tocado después sale en el siguiente guardado
      }
      lista($("#mus-errores"), []);
      lista($("#mus-avisos"), (d.avisos || []).map(a => `Con lo elegido del segmento: ${a}`));
      if (await cargarProyecto()) pintarSelectorSegmentos();
    } else {
      const es = errores(d, status);
      marcarMusica(`No guardado: ${es[0] || "corrige los errores"}`, true);
      lista($("#mus-errores"), es);
    }
  } catch (e) {
    marcarMusica("No guardado: sin conexión con el servidor", true);
  } finally {
    M.guardando = false;
    pintarMusica();
  }
}

// --- escucha con WebAudio (el metrónomo se genera en el navegador) ---------------------------------------------------

function contexto() {
  if (!M.ctx) {
    const C = window.AudioContext || window.webkitAudioContext;
    if (!C) throw new Error("este navegador no tiene WebAudio");
    M.ctx = new C();
  }
  return M.ctx;
}

async function bufferDe(c) {
  if (M.buffers.has(c.audio)) return M.buffers.get(c.audio);
  const r = await fetch(url(c.audio));
  if (!r.ok) throw new Error(`no se pudo cargar el audio (${r.status})`);
  const buf = await contexto().decodeAudioData(await r.arrayBuffer());
  M.buffers.set(c.audio, buf);
  return buf;
}

function clic(ctx, destino, cuando, fuerte) {
  const o = ctx.createOscillator(), g = ctx.createGain();
  o.frequency.value = fuerte ? 1760 : 1100;
  g.gain.setValueAtTime(0, cuando);
  g.gain.linearRampToValueAtTime(fuerte ? 0.9 : 0.5, cuando + 0.002);
  g.gain.exponentialRampToValueAtTime(0.001, cuando + 0.05);
  o.connect(g); g.connect(destino);
  o.start(cuando); o.stop(cuando + 0.06);
  return o;
}

const CRUCE_S = 0.04;       // lo que se pisan dos trozos en un salto (a_medida.CRUCE_S)

/** `desde`: el segundo de la canción por el que se empieza. Con saltos suena como saldrá: cada trozo a su hora, y se cruzan un instante. */
async function escucharTramo(conMetronomo, desde) {
  const c = cancionActual();
  if (!c || !c.audio || M.ini == null || M.fin == null) return;
  desactivar();
  const seq = ++M.seqAudio;
  let partes = trozosMusica();
  if (desde != null) {
    let k = partes.findIndex(([a, b]) => desde >= a && desde < b);
    if (k < 0) k = partes.findIndex(([a]) => a > desde);                   // en una parte que no suena: a la siguiente que sí
    if (k >= 0) partes = [[Math.max(desde, partes[k][0]), partes[k][1]], ...partes.slice(k + 1)];
  }
  let suma = 0;
  const a_su_hora = partes.map(([a, b]) => { const x = { a, b, t: suma }; suma += b - a; return x; });      // t: cuándo empieza
  const estado = $("#mus-estado-audio");
  estado.textContent = "cargando el audio…";
  let ctx, buf;
  try {
    ctx = contexto();
    await ctx.resume();
    buf = await bufferDe(c);
  } catch (e) {
    if (seq === M.seqAudio) estado.textContent = `No se puede escuchar: ${e.message || e}`;
    return;
  }
  if (seq !== M.seqAudio || st.pestana !== "musica" || cancionActual() !== c) { estado.textContent = ""; return; }
  const t0 = ctx.currentTime + 0.08;
  const general = ctx.createGain(); general.connect(ctx.destination);
  const musica = ctx.createGain(); musica.gain.value = conMetronomo ? 0.6 : 1;
  musica.connect(general);
  const nodos = [], inicios = new Set(barras(c).map(b => b.toFixed(3)));
  a_su_hora.forEach(({ a, b, t }, k) => {
    const src = ctx.createBufferSource(), g = ctx.createGain();
    src.buffer = buf; src.connect(g); g.connect(musica);
    const antes = k ? Math.min(CRUCE_S / 2, a) : 0, despues = k + 1 < a_su_hora.length ? CRUCE_S / 2 : 0;
    src.start(t0 + t - antes, a - antes, Math.max(0.01, b - a + antes + despues));
    if (k) { g.gain.setValueAtTime(0, t0 + t - antes); g.gain.linearRampToValueAtTime(1, t0 + t + antes); }
    if (despues) { g.gain.setValueAtTime(1, t0 + t + b - a - despues); g.gain.linearRampToValueAtTime(0, t0 + t + b - a + despues); }
    nodos.push(src);
    if (conMetronomo) for (const p of c.pulsos) {
      if (p >= a - 0.05 && p < b - 0.05) nodos.push(clic(ctx, general, t0 + Math.max(0, t + p - a), inicios.has(p.toFixed(3))));
    }
  });
  estado.textContent = conMetronomo ? "sonando con metrónomo" : "sonando";
  const a = { musica: true };
  let anim = 0;
  const paso = () => {
    if (st.activo !== a) return;
    const t = ctx.currentTime - t0;
    if (t >= suma) { desactivar(); return; }
    let k = a_su_hora.length - 1;
    while (k > 0 && a_su_hora[k].t > t) k--;
    M.cabezal = a_su_hora[k].a + Math.max(0, t - a_su_hora[k].t);
    $("#mus-l-pos").textContent = mmss(M.cabezal);
    dibujarOnda();
    anim = requestAnimationFrame(paso);
  };
  a.parar = () => {
    cancelAnimationFrame(anim);
    for (const n of nodos) { try { n.stop(); } catch (e) { /* ya parado */ } }
    try { general.disconnect(); } catch (e) { /* nada */ }
    M.cabezal = null;
    estado.textContent = "";
    if (st.pestana === "musica") pintarMusica();
  };
  a.saltar = t => escucharTramo(conMetronomo, t);
  st.activo = a;
  $("#mus-parar").disabled = false;
  anim = requestAnimationFrame(paso);
}

// =================================================================================================================
// Arranque
// =================================================================================================================

/** Guarda la pestaña activa; la promesa acaba cuando acaba el guardado (salga bien o no). */
async function guardarActual() {
  const p = st.pestana;
  if (!GUARDAR_DE[p]) return;
  programarGuardado(p, true);
  await vaciarGuardados(p);
}
Object.assign(GUARDAR_DE, { escenas: guardarEscenas, frases: guardarFrases, fotos: guardarFotos, musica: guardarMusica });

// --- app de escritorio: cierre, cambios de fuera y pantalla de inicio -----------------------------------------------

/** ¿Tiene la pestaña activa cambios sin guardar? (Rust lo pregunta antes de cerrar o de cambiar de proyecto.) */
function hayCambiosSinGuardar() { return sucia(st.pestana); }

/** Contesta a Rust (`cambios_respuesta`) si quedan cambios sin guardar; con `guardar`, antes intenta guardarlos. */
async function responderCambios(seq, guardar) {
  // Con guardado automático no hay nada «por guardar»: se acaba lo en curso (también el temporizador) y solo queda
  // sucia un guardado rechazado.
  try { await Promise.all(PESTANAS.map(vaciarGuardados)); } catch (e) { /* el error ya se ve en la pestaña */ }
  await window.__TAURI__.core.invoke("cambios_respuesta",
    { seq, sucia: hayCambiosSinGuardar(), pestana: NOMBRE_PESTANA[st.pestana] || "" });
}

/** Otro programa ha cambiado proyecto.json o estudio/ (Rust emite `proyecto-cambiado`): se ofrece recargar. */
function escucharCambiosDeFuera() {
  const ev = window.__TAURI__.event;
  if (!ev || typeof ev.listen !== "function") return;
  ev.listen("proyecto-cambiado", () => { if (st.proyecto) $("#aviso-fuera").hidden = false; });
}

/** «Recargar» de la barra: vuelve a leer los datos de la pestaña activa (preguntando si hay cambios sin guardar). */
async function recargarDatos() {
  if (!st.pestana || !(await puedeDejar("Recargar"))) return;
  descartarCambios(st.pestana);
  limpiarSeleccion();                       // las claves de la selección son posicionales: tras recargar ya no valen
  $("#aviso-fuera").hidden = true;
  await irA(st.pestana, st.seg[clase(st.pestana)], { preguntar: false });
}

/** Sin proyecto (o si no se ha podido abrir): «Abrir proyecto…» y los recientes, en lugar de las pestañas. */
function mostrarInicio() {
  $("#inicio").hidden = false;
  $(".pestanas").hidden = true;
  $(".seg-sel").hidden = true;
  for (const q of PESTANAS) $(`#p-${q}`).hidden = true;
  $("#titulo-proyecto").textContent = "Montador";
  document.title = "Montador";
  const ul = $("#inicio-recientes");
  ul.textContent = "";
  for (const r of st.recientes) {
    const li = document.createElement("li"), b = document.createElement("button"), ruta = document.createElement("span");
    b.type = "button"; b.textContent = r.nombre; b.title = r.ruta;
    b.addEventListener("click", () => window.__TAURI__.core.invoke("abrir_reciente", { ruta: r.ruta }));
    ruta.className = "nota"; ruta.textContent = r.ruta;
    li.append(b, ruta); ul.append(li);
  }
  $("#inicio-sin-recientes").hidden = st.recientes.length > 0;
}

// ---------------------------------------------------------------- zonas redimensionables de la Línea de tiempo
const PAN_DEF = { izq: 340, claude: 360, linea: null };        // linea null: la altura natural de la línea de tiempo
const PAN_MIN = { izq: 260, visor: 320, claude: 260, linea: 140 };
const PAN_AGARRE = 6;
const PAN = { izq: PAN_DEF.izq, claude: PAN_DEF.claude, linea: PAN_DEF.linea };   // lo elegido
const PAN_APL = { izq: PAN_DEF.izq, claude: PAN_DEF.claude };                      // lo que cabe ahora en la ventana
const PLEGADO = { izq: false, claude: false, linea: false };                       // las zonas plegadas, que dejan su sitio al visor
const PLEGADO_NOMBRE = { izq: "el inspector", claude: "el chat de Claude", linea: "la línea de tiempo" };

/** Aplica los tamaños (px) respetando los mínimos, los guarda y repinta la línea. PAN guarda lo que eligió quien usa la
 *  app (solo con mínimos); al CSS va ese valor acortado a la ventana actual (PAN_APL), así que al ensanchar vuelve el elegido. */
function aplicarPaneles(t, guardar = true) {
  const n = v => (typeof v === "number" && isFinite(v) ? v : null);
  let izq = n(t && t.izq) ?? PAN.izq, claude = n(t && t.claude) ?? PAN.claude;
  let linea = t && "linea" in t ? n(t.linea) : PAN.linea;
  izq = Math.round(Math.max(PAN_MIN.izq, izq));
  claude = Math.round(Math.max(PAN_MIN.claude, claude));
  if (linea !== null) linea = Math.round(Math.max(PAN_MIN.linea, linea));
  PAN.izq = izq; PAN.claude = claude; PAN.linea = linea;
  let aIzq = izq, aClaude = claude;
  const ancho = Number($(".lin-d1").clientWidth) || 0;         // sin medida (página oculta), solo valen los mínimos
  if (ancho > 0) {
    const resto = ancho - PAN_AGARRE - PAN_MIN.visor - (EN_APP ? PAN_AGARRE : 0);
    aIzq = Math.max(PAN_MIN.izq, Math.min(izq, resto - (EN_APP && !PLEGADO.claude ? PAN_MIN.claude : 0)));
    aClaude = Math.max(PAN_MIN.claude, Math.min(claude, resto - (PLEGADO.izq ? 0 : aIzq)));
  }
  PAN_APL.izq = aIzq; PAN_APL.claude = aClaude;
  const raiz = $("#p-linea").style;
  raiz.setProperty("--p-izq", (PLEGADO.izq ? 0 : aIzq) + "px");
  raiz.setProperty("--p-claude", (PLEGADO.claude ? 0 : aClaude) + "px");
  if (PLEGADO.izq) raiz.setProperty("--p-izq-plegada", aIzq + "px");
  if (PLEGADO.claude) raiz.setProperty("--p-claude-plegada", aClaude + "px");
  // la línea nunca pasa de lo que deja la ventana a la zona de trabajo (200 px) y al divisor (6 px); PAN conserva lo elegido
  const alto = Number(window.innerHeight) || 0;
  const tope = alto > 0 ? Math.max(PAN_MIN.linea, alto - (Number($(".cabeza").offsetHeight) || 0) - 206) : Infinity;
  if (linea === null) raiz.removeProperty("--p-linea"); else raiz.setProperty("--p-linea", Math.min(linea, tope) + "px");
  if (guardar) {
    try { localStorage.setItem("estudio.paneles", JSON.stringify({ izq, claude, linea, ...(plegadas().length ? { plegadas: plegadas() } : {}) })); } catch (e) { /* sin almacenamiento */ }
  }
  if (st.pestana === "linea" && L.total) pintarPista();
  return { izq, claude, linea };
}

/** Carga los tamaños guardados (si los hay) y los aplica. */
function cargarPaneles() {
  let t = null;
  try { t = JSON.parse(localStorage.getItem("estudio.paneles")); } catch (e) { /* sin guardar o roto */ }
  const p = t && Array.isArray(t.plegadas) ? t.plegadas : [];
  for (const z of Object.keys(PLEGADO)) PLEGADO[z] = p.includes(z);
  pintarPlegadas();
  return aplicarPaneles(t && typeof t === "object" ? t : {}, false);
}

/** Las zonas plegadas. La del chat no cuenta fuera de la app, donde no existe. */
function plegadas() { return Object.keys(PLEGADO).filter(z => PLEGADO[z]); }
const zonasPlegables = () => Object.keys(PLEGADO).filter(z => z !== "claude" || EN_APP);

function pintarPlegadas() {
  for (const z of Object.keys(PLEGADO)) {
    $("#p-linea").classList.toggle("sin-" + z, PLEGADO[z]);
    const b = $("#plegar-" + z), tecla = atajoDe("plegar_" + z);
    b.setAttribute("aria-expanded", PLEGADO[z] ? "false" : "true");
    b.title = `${PLEGADO[z] ? "Desplegar" : "Plegar"} ${PLEGADO_NOMBRE[z]} (${tecla})`;
    b.setAttribute("aria-label", b.title);
  }
}

/** Pliega o despliega zonas: {zona: true | false}. */
function plegar(cambios) {
  Object.assign(PLEGADO, cambios);
  pintarPlegadas();
  aplicarPaneles({});
}

/** Deja solo el visor y, si ya estaba solo, devuelve todas las zonas. */
function soloVisor() {
  const zs = zonasPlegables(), solo = zs.every(z => PLEGADO[z]);
  plegar(Object.fromEntries(zs.map(z => [z, !solo])));
}
registrar({ id: "plegar_izq", zona: "linea", texto: "Plegar o desplegar el inspector", teclas: ["Ctrl+Alt+I"], hacer: () => plegar({ izq: !PLEGADO.izq }) });
registrar({ id: "plegar_linea", zona: "linea", texto: "Plegar o desplegar la línea de tiempo", teclas: ["Ctrl+Alt+L"], hacer: () => plegar({ linea: !PLEGADO.linea }) });
registrar({ id: "plegar_claude", zona: "linea", texto: "Plegar o desplegar el chat de Claude", teclas: ["Ctrl+Alt+C"], disponible: () => EN_APP, hacer: () => plegar({ claude: !PLEGADO.claude }) });
registrar({ id: "solo_visor", zona: "linea", texto: "Dejar solo el visor, o devolver todas las zonas", teclas: ["Ctrl+Alt+V"], hacer: soloVisor });

/** Doble clic en un divisor: esa zona vuelve a su tamaño por defecto. */
function restablecerPanel(cual) {
  if (PLEGADO[cual]) { PLEGADO[cual] = false; pintarPlegadas(); }
  aplicarPaneles({ [cual]: PAN_DEF[cual] });
}

/** Engancha los tres divisores: arrastre con el ratón (coordenadas del puntero, valen con cualquier zoom), flechas y doble clic. */
function instalarDivisores() {
  // cual: la zona que se redimensiona; signo: hacia dónde crece al mover el puntero
  const defs = [["#div-izq", "izq", "x", 1], ["#div-claude", "claude", "x", -1], ["#div-linea", "linea", "y", -1]];
  for (const [sel, cual, eje, signo] of defs) {
    const d = $(sel), b = $("#plegar-" + cual);
    b.addEventListener("click", () => plegar({ [cual]: !PLEGADO[cual] }));
    for (const t of ["pointerdown", "dblclick", "keydown"]) b.addEventListener(t, ev => ev.stopPropagation());     // es un botón, no el agarre
    const actual = () => {
      if (cual in PAN_APL) return PAN_APL[cual];
      if (PAN[cual] !== null) return PAN[cual];
      const r = $(".lin-pie").getBoundingClientRect();        // altura natural, aún sin fijar
      return Math.round(r.height) || PAN_MIN.linea;
    };
    let ini = null;
    d.addEventListener("pointerdown", ev => {
      if (ev.button !== 0) return;
      ev.preventDefault();
      ini = { p: eje === "x" ? ev.clientX : ev.clientY, v: PLEGADO[cual] ? 0 : actual() };
      try { d.setPointerCapture(ev.pointerId); } catch (e) { /* nada */ }
      d.classList.add("arrastrando"); document.body.classList.add("arrastrando-panel");
    });
    d.addEventListener("pointermove", ev => {
      if (!ini) return;
      const p = eje === "x" ? ev.clientX : ev.clientY;
      const v = ini.v + signo * (p - ini.p), cierra = v < PAN_MIN[cual] / 2;
      if (cierra !== PLEGADO[cual]) { PLEGADO[cual] = cierra; pintarPlegadas(); }      // llevarlo casi al borde la pliega; tirar de él, la abre
      if (cierra) { aplicarPaneles({}, false); return; }
      aplicarPaneles({ [cual]: v }, false);
      if (cual in PAN_APL) PAN[cual] = PAN_APL[cual];          // arrastrar más allá de lo que cabe no se acumula
    });
    const soltar = () => {
      if (!ini) return;
      ini = null;
      d.classList.remove("arrastrando"); document.body.classList.remove("arrastrando-panel");
      aplicarPaneles({});                                       // guarda lo que quedó
    };
    d.addEventListener("pointerup", soltar);
    d.addEventListener("pointercancel", soltar);
    d.addEventListener("dblclick", () => restablecerPanel(cual));
    d.addEventListener("keydown", ev => {
      const k = eje === "x" ? { ArrowLeft: -1, ArrowRight: 1 } : { ArrowUp: -1, ArrowDown: 1 };
      if (!(ev.key in k)) return;
      ev.preventDefault();
      if (PLEGADO[cual]) return;
      aplicarPaneles({ [cual]: actual() + signo * k[ev.key] * (ev.shiftKey ? 80 : 20) });
    });
  }
}

async function iniciar() {
  let guardado = null;
  try { guardado = localStorage.getItem("estudio.tema"); } catch (e) { /* sin almacenamiento */ }
  aplicarTema(guardado);
  $("#tema-etq").hidden = EN_APP;       // en la app el tema se cambia desde el menú nativo
  $("#tema").value = TEMA.modo;
  $("#tema").addEventListener("change", ev => aplicarTema(ev.target.value));
  document.addEventListener("tema-cambiado", () => {
    $("#tema").value = TEMA.modo;
    if (st.pestana === "linea" && L.total) pintarPista();      // la onda del canvas lee los colores del tema
  });
  try {
    if (localStorage.getItem("estudio.ocultarDescartados") === "1") $("#ocultar-descartados").checked = true;
    if (localStorage.getItem("estudio.ocultarDescartadas") === "1") $("#ocultar-descartadas").checked = true;
  } catch (e) { /* sin almacenamiento */ }
  $("#ocultar-descartados").addEventListener("change", ev => {
    try { localStorage.setItem("estudio.ocultarDescartados", ev.target.checked ? "1" : "0"); } catch (e) { /* nada */ }
    aplicarFiltro();
  });
  $("#ocultar-descartadas").addEventListener("change", ev => {
    try { localStorage.setItem("estudio.ocultarDescartadas", ev.target.checked ? "1" : "0"); } catch (e) { /* nada */ }
    filtrarFrases();
  });
  for (const b of $$(".pestanas button")) {
    b.addEventListener("click", () => { if (b.dataset.pestana !== st.pestana) irA(b.dataset.pestana); });
  }
  $("#segmento").addEventListener("change", async ev => {
    const sid = ev.target.value, previo = st.seg[clase(st.pestana)];
    if (!(await puedeDejar("Cambiar de segmento"))) { ev.target.value = previo; return; }
    descartarCambios(st.pestana);
    st.seg[clase(st.pestana)] = sid;
    irA(st.pestana, sid, { preguntar: false });
  });
  // Escenas
  $("#anadir").addEventListener("click", abrirAnadir);
  $("#anadir-cerrar").addEventListener("click", cerrarAnadir);
  $("#anadir-video").addEventListener("change", elegirVideoAnadir);
  $("#anadir-ok").addEventListener("click", anadirAqui);
  $("#anadir-pos").addEventListener("change", () => {
    if (st.activo && st.activo.cont === $("#anadir-reproductor")) st.activo.video.currentTime = $("#anadir-pos").valueAsNumber || 0;
  });
  // Frases
  // Fotos
  // Línea de tiempo
  $("#lin-deshacer").addEventListener("click", () => deshacerUltimo());
  $("#lin-rehacer").addEventListener("click", () => rehacerUltimo());
  instalarAyudaLinea();
  instalarPistas();
  $("#lin-recargar").addEventListener("click", () => cargarLinea(null, st.seqNav));
  const sc = $("#tl-scroll");
  sc.addEventListener("pointerdown", ev => {
    if (ev.button !== 0 || !L.total) return;
    if (ev.target === sc) return;                      // la barra de desplazamiento
    const asa = ev.target && typeof ev.target.closest === "function" ? ev.target.closest(".tl-marca") : null;
    if (asa && typeof marcaPulsar === "function") { ev.preventDefault(); sc.setPointerCapture(ev.pointerId); marcaPulsar(ev, asa); return; }   // arrastrar una marca (edicion_linea.js)
    if (typeof volPulsar === "function" && volPulsar(ev)) { ev.preventDefault(); sc.setPointerCapture(ev.pointerId); return; }     // los puntos de volumen y el largo de la música (volumen.js)
    const clip = ev.target && typeof ev.target.closest === "function" ? ev.target.closest(".tl-clip") : null;
    const gesto = clip && typeof edicionPulsar === "function" ? edicionPulsar(ev, clip) : null;   // recortar o mover (edicion_linea.js)
    if (gesto && gesto.cuchilla) return;                 // la Cuchilla solo corta: ni elige ni mueve el cabezal
    if (clip && clip.dataset.clave && !(gesto && gesto.diferirSel))
      seleccionar(clip.dataset.clave, gesto && gesto.borde ? {} : { aditivo: ev.ctrlKey || ev.metaKey, rango: ev.shiftKey });
    sc.setPointerCapture(ev.pointerId);
    if (gesto && gesto.borde) return;                  // recortar un borde no mueve el cabezal
    L.arrastrando = true; scrubLinea(ev);
  });
  // el ratón sobre un clip elegido resalta su ficha (y al revés, desde la ficha)
  const clipDe = ev => (ev.target && typeof ev.target.closest === "function" ? ev.target.closest(".tl-clip") : null);
  sc.addEventListener("mouseover", ev => { const c = clipDe(ev); if (c && L.seleccion.has(c.dataset.clave)) resaltar(c.dataset.clave); });
  sc.addEventListener("mouseout", ev => {
    const c = clipDe(ev);
    if (!c) return;
    if (ev.relatedTarget && typeof c.contains === "function" && c.contains(ev.relatedTarget)) return;   // sigue dentro del clip
    resaltar(null);
  });
  sc.addEventListener("pointermove", ev => {
    if (typeof marcaMover === "function" && marcaMover(ev)) return;
    if (typeof volMover === "function" && volMover(ev)) return;
    if (typeof edicionMover === "function" && edicionMover(ev)) return;
    if (L.arrastrando) scrubLinea(ev);
  });
  sc.addEventListener("pointerup", ev => { if (typeof volSoltar === "function") volSoltar(true); if (typeof marcaSoltar === "function") marcaSoltar(); if (typeof edicionSoltar === "function") edicionSoltar(ev); L.arrastrando = false; });
  sc.addEventListener("pointercancel", () => { if (typeof volSoltar === "function") volSoltar(false); if (typeof marcaSoltar === "function") marcaSoltar(); if (typeof edicionCancelar === "function") edicionCancelar(); L.arrastrando = false; });
  sc.addEventListener("scroll", () => { programarMinis(); programarOndas(); if (typeof cerrarMenuFoto === "function") cerrarMenuFoto(); });
  sc.addEventListener("contextmenu", ev => {
    const clip = clipDe(ev);
    if (clip && typeof menuFotoAbrir === "function" && menuFotoAbrir(ev, clip)) ev.preventDefault();
  });
  document.addEventListener("pointerdown", ev => {          // un clic fuera cierra el menú de la foto
    if (typeof MENU_FOTO !== "undefined" && MENU_FOTO.el && !(ev.target && typeof ev.target.closest === "function" && ev.target.closest(".tl-menu"))) cerrarMenuFoto();
  }, true);
  sc.addEventListener("wheel", ev => {
    if (!(ev.ctrlKey || ev.metaKey) || !L.total) return;
    ev.preventDefault();
    const r = sc.getBoundingClientRect();
    fijarZoom(L.pps * (ev.deltaY < 0 ? 1.25 : 0.8), ev.clientX - r.left);
  }, { passive: false });
  const centro = () => x_(tiempoLinea()) - sc.scrollLeft;
  $("#tl-mas").addEventListener("click", () => fijarZoom(L.pps * 1.6, centro()));
  $("#tl-menos").addEventListener("click", () => fijarZoom(L.pps / 1.6, centro()));
  $("#tl-ajustar").addEventListener("click", () => { L.ajustado = true; fijarZoom(0); });
  window.addEventListener("resize", () => {
    if (typeof cerrarMenuFoto === "function") cerrarMenuFoto();
    if (st.pestana === "linea") aplicarPaneles({}, false);
  });   // reajusta a la ventana y repinta
  $("#zoom-cerrar").addEventListener("click", cerrarZoom);
  $("#zoom-izq").addEventListener("click", () => girar(P.zoom, -90));
  $("#zoom-der").addEventListener("click", () => girar(P.zoom, 90));
  $("#zoom-ant").addEventListener("click", () => pasarZoom(-1));
  $("#zoom-sig").addEventListener("click", () => pasarZoom(1));
  $("#zoom-foto").addEventListener("click", ev => { if (ev.target === ev.currentTarget || ev.target.classList.contains("zoom-cuerpo")) cerrarZoom(); });
  $("#fot-cpf").addEventListener("change", ev => {
    const v = Math.round(ev.target.valueAsNumber);
    if (!Number.isFinite(v) || v < 1) { ev.target.value = P.cpf; return; }
    P.cpf = v; ev.target.value = v;
    tocadoFotos(false);
  });
  // Música
  instalarOnda();
  $("#mus-cancion").addEventListener("change", ev => cambiarCancion(ev.target.value));
  $("#mus-escuchar").addEventListener("click", () => escucharTramo(false));
  $("#mus-metronomo").addEventListener("click", () => escucharTramo(true));
  $("#mus-parar").addEventListener("click", () => { M.seqAudio++; desactivar(); $("#mus-estado-audio").textContent = ""; });
  $("#mus-dura").addEventListener("change", ev => musicaAMedida(leerDuracion(ev.target.value)));
  $("#mus-dura").addEventListener("keydown", ev => { if (ev.key === "Enter") ev.target.blur(); });
  $("#mus-clips").addEventListener("click", () => musicaAMedida("clips"));
  $("#esc-ajustar").addEventListener("click", () => ajustarMusicaDe("escenas"));
  $("#fot-ajustar").addEventListener("click", () => ajustarMusicaDe("fotos"));
  $("#mus-entera").addEventListener("click", () => musicaAMedida(null));
  $("#mus-sin-estribillo").addEventListener("click", () => marcarEstribillo(null, true));

  // en la app pregunta Rust (con «Guardar / Descartar / Cancelar») antes de cerrar o de recargar la página
  if (!EN_APP) window.addEventListener("beforeunload", ev => {
    if (PESTANAS.some(sucia)) { ev.preventDefault(); ev.returnValue = ""; }
  });
  document.addEventListener("keydown", ev => {
    if ((ev.ctrlKey || ev.metaKey) && (ev.key === "s" || ev.key === "S")) { ev.preventDefault(); guardarActual(); }
    // Ctrl+1…5: las pestañas, en la app (en el navegador son las del navegador)
    else if (EN_APP && (ev.ctrlKey || ev.metaKey) && !ev.altKey && !ev.shiftKey && /^[1-5]$/.test(ev.key) && st.proyecto
             && !enCampo(ev.target)) {
      ev.preventDefault();
      const p = PESTANAS[Number(ev.key) - 1];
      if (p !== st.pestana) irA(p);
    }
  });

  instalarDivisores();
  instalarPanelClaude();
  cargarPaneles();
  $("#aviso-fuera-recargar").addEventListener("click", recargarDatos);
  if (!EN_APP) {
    instalarCalidad(null);
    window.setInterval(sondearCambios, SONDEO_MS);       // en la app avisa el vigilante de Rust
  }
  if (EN_APP) {
    $("#inicio-abrir").addEventListener("click", () => window.__TAURI__.core.invoke("abrir_proyecto"));
    escucharCambiosDeFuera();
    let estado = null;
    try { estado = await window.__TAURI__.core.invoke("estado_app"); } catch (e) { estado = null; }
    if (estado) {
      aplicarTema(estado.tema); APP.generacion = estado.generacion;
      if (typeof estado.zoom === "number") ZOOM.actual = estado.zoom;
      if (estado.version) { const el = $("#version-app"); el.textContent = `v${estado.version} · ${estado.commit || "?"}`; el.hidden = false; }
    }
    instalarZoomInterfaz();   // en la app manda el tema de los ajustes
    instalarCalidad(estado);
    st.recientes = (estado && estado.recientes) || [];
    if (!estado || !estado.proyecto) { mostrarInicio(); return; }
    // si el motor no arranca, el error queda en #errores-globales y se puede abrir otro proyecto o reintentar
    if (!(await cargarProyecto())) { mostrarInicio(); return; }
  }

  // #pestaña/segmento
  const [p, s] = location.hash.slice(1).split("/");
  let sid;
  try { sid = s !== undefined ? decodeURIComponent(s) : undefined; } catch (e) { sid = undefined; }
  await irA(PESTANAS.includes(p) ? p : "escenas", sid, { preguntar: false });
}

iniciar();
