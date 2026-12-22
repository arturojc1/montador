// Registro mínimo de órdenes del estudio: una sola fuente para el teclado, los `title` de los botones y la lista del
// diálogo «?». Cada orden: {id, zona, texto, teclas: [string], hacer, disponible?}. Va antes de estudio.js, que registra
// las suyas (necesitan sus globales; `hacer` solo se llama al pulsar, así que no importa el orden de carga).
//
// Zonas: «linea» (solo actúa con la pestaña Línea visible) y «global». Los atajos nunca actúan si el foco está en un
// campo donde se escribe (input, textarea, select o contenteditable).
//
// Nombres de tecla: «Espacio», «←», «→», «↑», «↓», «Inicio», «Fin», letras en mayúscula, con los prefijos «Ctrl+»,
// «Alt+» y «Mayús+» (este último solo cuando va con Ctrl).

const ORDENES = [];

function registrar(orden) {
  const o = { teclas: [], ...orden };
  if (!o.id || !o.zona || typeof o.hacer !== "function") throw new Error(`orden mal formada: ${o.id}`);
  if (ORDENES.some(x => x.id === o.id)) throw new Error(`orden repetida: ${o.id}`);
  for (const t of o.teclas) {
    const otra = ORDENES.find(x => x.zona === o.zona && x.teclas.includes(t));
    if (otra) throw new Error(`la tecla ${t} ya es de ${otra.id} en la zona ${o.zona}`);
  }
  ORDENES.push(o);
  return o;
}

const NOMBRE_TECLA = { " ": "Espacio", ArrowLeft: "←", ArrowRight: "→", ArrowUp: "↑", ArrowDown: "↓", Home: "Inicio", End: "Fin" };

/** El nombre de la combinación que un evento de teclado representa («Ctrl+Z», «Espacio», «←»…), o "" si es solo un modificador. */
function teclaDe(ev) {
  let k = NOMBRE_TECLA[ev.key] || ev.key;
  if (typeof k !== "string" || ["Control", "Shift", "Alt", "Meta"].includes(k)) return "";
  const ctrl = ev.ctrlKey || ev.metaKey;
  if (k.length === 1) {
    if (ev.shiftKey && !ctrl) return "";          // Mayús + una letra no es la orden de esa letra
    k = k.toUpperCase();
  }
  return (ctrl ? "Ctrl+" : "") + (ev.altKey ? "Alt+" : "") + (ctrl && ev.shiftKey ? "Mayús+" : "") + k;
}

const SELECTOR_CAMPO = "input:not([type=checkbox]), textarea, select";   // el checkbox queda fuera a propósito: Espacio reproduce aunque el foco esté en «Seguir el cabezal»
const SELECTOR_PROPIO = '[role="separator"], [role="listbox"], #lin-segs, ul[tabindex], ol[tabindex]';   // controles que usan las flechas, Inicio y Fin

/** ¿El foco está en un campo donde se escribe? (Sin `instanceof`: este fichero va antes que nada.) */
function enCampo(el) {
  return !!el && typeof el.matches === "function" && (el.isContentEditable === true || el.matches(SELECTOR_CAMPO));
}

/** ¿El foco está en un control con sus propias teclas (divisores, listas desplazables)? Ahí no se consume el evento. */
function enControlPropio(el) {
  return !!el && typeof el.closest === "function" && !!el.closest(SELECTOR_PROPIO);
}

/** ¿Es una tecla propia de un control deslizante (← → Inicio Fin) con el foco en uno? El resto (Espacio, Ctrl+Z…) sigue siendo de la Línea. */
function teclaDeDeslizador(ev) {
  const el = ev.target;
  return !!el && typeof el.closest === "function" && !!el.closest('[role="slider"]') && !(ev.ctrlKey || ev.metaKey || ev.altKey)
    && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(ev.key);
}

/** Ejecuta la orden de `zona` (o global) cuyo atajo es el del evento. Devuelve si hubo una; el que llama hace `preventDefault`. */
function despachar(ev, zona) {
  if (enCampo(ev.target) || enControlPropio(ev.target) || teclaDeDeslizador(ev)) return false;
  const k = teclaDe(ev);
  if (!k) return false;
  const o = ORDENES.find(x => (x.zona === zona || x.zona === "global") && x.teclas.includes(k) && (!x.disponible || x.disponible()));
  if (!o) return false;
  o.hacer(ev);
  return true;
}

/** El atajo principal de una orden («Espacio»), o "" si no tiene. */
function atajoDe(id) {
  const o = ORDENES.find(x => x.id === id);
  return o && o.teclas.length ? o.teclas[0] : "";
}

/** «Corte anterior (↑)»: el texto de un botón, con su atajo. */
function tituloDe(id) {
  const o = ORDENES.find(x => x.id === id);
  if (!o) return "";
  const a = atajoDe(id);
  return a ? `${o.texto} (${a})` : o.texto;
}

/** Ejecuta una orden por su id (los botones), si está disponible. */
function ejecutar(id) {
  const o = ORDENES.find(x => x.id === id);
  if (o && (!o.disponible || o.disponible())) o.hacer();
}

/** Lo que lista el diálogo «?»: [{teclas: [..], texto}] de las órdenes de la zona (y las globales con teclas). */
function listaAyuda(zona) {
  return ORDENES.filter(x => (x.zona === zona || x.zona === "global") && x.teclas.length).map(x => ({ teclas: x.teclas.slice(), texto: x.texto }));
}
