// Panel de Claude: funciones puras (sin DOM) para pintar sus respuestas. Las usa estudio.js.
// - mdAHtml: el Markdown sencillo de Claude a HTML, escapando todo lo demás (nunca entra HTML del modelo).
// - resumenCambios: los `datos` de cada orden (los estructura claude.rs) agrupados por fragmento y en castellano.
// - estadoDeOrden: «Ajustando GX011193…» para el estado en vivo.
// - peticionesRapidas: sugerencias según lo seleccionado.

// --- Markdown ---------------------------------------------------------------------------------------------------------

function escaparHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/** Lo de dentro de una línea: `código`, **negrita**, *cursiva* y _cursiva_. Recibe texto sin escapar. */
function mdEnLinea(s) {
  const partes = String(s).split(/(`[^`\n]+`)/);
  return partes.map((p, i) => {
    if (i % 2 === 1) return `<code>${escaparHtml(p.slice(1, -1))}</code>`;
    return escaparHtml(p)
      .replace(/\*\*(\S(?:[^*]*?\S)?)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*\w])\*(\S(?:[^*]*?\S)?)\*(?!\w)/g, "$1<em>$2</em>")
      .replace(/(^|[^\w])_(\S(?:[^_]*?\S)?)_(?!\w)/g, "$1<em>$2</em>");
  }).join("");
}

function celdasTabla(linea) {
  return linea.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(c => c.trim());
}

/** Markdown sencillo -> HTML seguro: párrafos, saltos, listas, encabezados (todos como <h4>), tablas y lo de en línea. */
function mdAHtml(texto) {
  const lineas = String(texto || "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let parrafo = [];
  const cerrarParrafo = () => {
    if (parrafo.length) out.push(`<p>${parrafo.map(mdEnLinea).join("<br>")}</p>`);
    parrafo = [];
  };
  for (let i = 0; i < lineas.length; i++) {
    const l = lineas[i];
    if (!l.trim()) { cerrarParrafo(); continue; }
    const enc = /^\s{0,3}#{1,6}\s+(.*)$/.exec(l);
    if (enc) { cerrarParrafo(); out.push(`<h4>${mdEnLinea(enc[1].replace(/\s+#+\s*$/, ""))}</h4>`); continue; }
    const esTabla = /^\s*\|.*\|\s*$/.test(l) && i + 1 < lineas.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lineas[i + 1]);
    if (esTabla) {
      cerrarParrafo();
      const cab = celdasTabla(l).map(c => `<th>${mdEnLinea(c)}</th>`).join("");
      const filas = [];
      i += 2;
      while (i < lineas.length && /^\s*\|.*\|\s*$/.test(lineas[i])) {
        filas.push(`<tr>${celdasTabla(lineas[i]).map(c => `<td>${mdEnLinea(c)}</td>`).join("")}</tr>`);
        i++;
      }
      i--;
      out.push(`<table><thead><tr>${cab}</tr></thead><tbody>${filas.join("")}</tbody></table>`);
      continue;
    }
    const vin = /^\s*[-*•]\s+(.*)$/, num = /^\s*\d+[.)]\s+(.*)$/;
    if (vin.test(l) || num.test(l)) {
      cerrarParrafo();
      const re = vin.test(l) ? vin : num, etiqueta = re === vin ? "ul" : "ol";
      const items = [];
      while (i < lineas.length && re.test(lineas[i])) { items.push(`<li>${mdEnLinea(re.exec(lineas[i])[1])}</li>`); i++; }
      i--;
      out.push(`<${etiqueta}>${items.join("")}</${etiqueta}>`);
      continue;
    }
    parrafo.push(l);
  }
  cerrarParrafo();
  return out.join("");
}

// --- formatos -------------------------------------------------------------------------------------------------------

/** Un número con coma decimal y `dec` decimales (sin «-0»). */
function numeroComa(x, dec = 1) {
  const n = Number(x);
  if (!Number.isFinite(n)) return String(x);
  const s = (Math.abs(n) < Math.pow(10, -dec) / 2 ? 0 : n).toFixed(dec);
  return s.replace("-", "−").replace(".", ",");
}

/** Instante del clip como m:ss,s («0:18,5»). */
function tiempoComa(s) {
  const t = Math.max(0, Math.round(Number(s) * 10) / 10);
  const m = Math.floor(t / 60), r = t - m * 60;
  return `${m}:${r < 10 ? "0" : ""}${numeroComa(r, 1)}`;
}

/** «dia1/sub/GX011193.MP4@11.9» -> «GX011193»; «fotos/IMG_1.jpg» -> «IMG_1»; un sid se queda igual. */
function nombreCorto(ref) {
  const sinEntrada = String(ref || "").replace(/@[^@/]*$/, "");
  const nombre = sinEntrada.split("/").pop();
  return nombre.replace(/\.[^.]+$/, "") || sinEntrada;
}

const NOMBRES_COLOR = { exposicion: "exposición", contraste: "contraste", luces: "luces", sombras: "sombras", temperatura: "temperatura",
  tinte: "tinte", saturacion: "saturación", intensidad: "intensidad", nitidez: "nitidez", ruido: "menos ruido", vineta: "viñeta", grano: "grano", parpadeo: "sin parpadeo",
  neblina: "menos neblina", claridad: "claridad", resplandor: "resplandor" };
const NOMBRES_LOOK = { cine: "cine", calido: "cálido", frio: "frío", vivo: "vivo", pelicula: "película", atardecer: "atardecer", noche: "noche", bn: "blanco y negro" };
const NOMBRES_SONIDO = { aislar: "voz aislada", graves_hz: "corte de graves", zumbido: "sin zumbido", ruido: "menos ruido", eq_graves: "graves", eq_medios: "medios",
  eq_agudos: "agudos", sibilancia: "eses más suaves", compresor: "volumen igualado" };
function conSigno(v) { const d = Number.isInteger(v) ? 0 : Number.isInteger(v * 10) ? 1 : 2; return `${v > 0 ? "+" : ""}${numeroComa(v, d)}`; }

/** Lo que lleva una corrección de color, en una línea: «aspecto cine, contraste +12, ruedas». */
function textoColor(c) {
  const xs = c.look ? [`aspecto ${NOMBRES_LOOK[c.look] || c.look}${c.look_pct != null ? ` al ${numeroComa(c.look_pct, 0)} %` : ""}`] : [];
  for (const k of Object.keys(NOMBRES_COLOR)) if (c[k]) xs.push(`${NOMBRES_COLOR[k]} ${conSigno(c[k])}`);
  if (c.ruedas) xs.push("ruedas");
  if (c.curva) xs.push("curva");
  if (c.curvas) xs.push(`curva del ${Object.keys(c.curvas).join(" y del ")}`);
  if (c.zonas) xs.push(c.zonas.length > 1 ? `${c.zonas.length} zonas` : "una zona");
  if (c.lut) xs.push(`LUT «${c.lut}»${c.lut_pct != null ? ` al ${numeroComa(c.lut_pct, 0)} %` : ""}`);
  return xs.join(", ");
}

function textoSonido(a) {
  return Object.keys(NOMBRES_SONIDO).filter(k => a[k]).map(k => NOMBRES_SONIDO[k]
    + (k === "graves_hz" ? ` a ${a[k]} Hz` : k.startsWith("eq_") ? ` ${conSigno(a[k])} dB` : "")).join(", ");
}

/** Texto de un cambio de campo (antes -> después), o null si no se cuenta. */
function textoCambio(campo, antes, despues) {
  const dB = v => `${numeroComa(v, 0)} dB`;
  switch (campo) {
    case "entrada_s": return `entrada ${tiempoComa(antes)} → ${tiempoComa(despues)}`;
    case "salida_s": return `salida ${tiempoComa(antes)} → ${tiempoComa(despues)}`;
    case "voz": return despues ? "con voz" : "sin voz";
    case "estado": return { descartado: "descartado", elegido: "elegido", propuesto: "propuesto" }[despues] || `estado: ${despues}`;
    case "tras": return despues ? `movido tras ${nombreCorto(despues.archivo || despues)}` : "vuelve a su hora";
    case "ancla": return despues ? `ancla: ${despues}` : "sin ancla";
    case "volumen_puntos": case "puntos": return despues ? `volumen con ${despues.length} ${despues.length === 1 ? "punto" : "puntos"}` : "volumen siempre igual";
    case "duracion_s": return `dura ${tiempoComa(antes)} → ${tiempoComa(despues)}`;
    case "lenta": return despues === "mezcla" ? "cámara lenta mezclando fotogramas" : "cámara lenta fluida";
    case "volumen_db": return `volumen ${dB(despues == null ? 0 : despues)}`;
    case "duck_db": return `música bajo la voz ${dB(despues == null ? -14 : despues)}`;
    case "fundido_entrada_s": return despues ? `fundido de entrada ${numeroComa(despues)} s` : "sin fundido de entrada";
    case "fundido_salida_s": return despues ? `fundido de salida ${numeroComa(despues)} s` : "sin fundido de salida";
    case "sonido": return despues ? `sonido: ${despues}` : null;                // al volver a «voz»/«mudo» ya lo dice «voz»
    case "nivel_db": return `sonido ambiente a ${dB(despues == null ? -12 : despues)}`;
    case "zoom": return despues && despues !== "ninguno" ? `zoom: ${despues}` : "sin zoom";
    case "zoom_pct": return `zoom ${numeroComa(despues == null ? 8 : despues, Number.isInteger(despues == null ? 8 : despues) ? 0 : 1)} %`;
    case "fundido_img_entrada_s": return despues ? `fundido de imagen de entrada ${numeroComa(despues)} s` : "sin fundido de imagen de entrada";
    case "fundido_img_salida_s": return despues ? `fundido de imagen de salida ${numeroComa(despues)} s` : "sin fundido de imagen de salida";
    case "encadenado_s": return despues ? `encadenado con el anterior ${numeroComa(despues)} s` : "sin encadenar con el anterior";
    case "marcadores": return despues ? `${despues.length === 1 ? "un marcador" : `${despues.length} marcadores`}` : "sin marcadores";
    case "transicion": return `transición: ${TRANSICIONES[despues || "disolver"][0].toLowerCase()}`;
    case "color": return despues ? `color: ${textoColor(despues)}` : "sin corrección de color";
    case "encuadre": return despues ? `encuadre: ${[despues.escala && `ampliado al ${numeroComa(despues.escala, 0)} %`, (despues.x || despues.y) && "movido", despues.giro && `girado ${numeroComa(despues.giro, 1)}°`,
      despues.fondo && { difuminado: "fondo borroso", llenar: "sin huecos" }[despues.fondo], despues.hasta && "va a otro encuadre", despues.sigue && "sigue a algo", despues.vertical && "corte vertical movido"].filter(Boolean).join(", ")}` : "sin encuadre";
    case "audio": return despues ? `sonido corregido: ${textoSonido(despues)}` : "sin corrección de sonido";
    case "velocidad": return despues ? `a velocidad ${textoVelocidad(despues)}` : "a velocidad normal";
    case "mezcla": return Object.entries(despues || {}).map(([k, v]) => `${{ musica: "música", voz: "voces", ambiente: "ambiente" }[k]} a ${dB(v)}`).join(", ") || "niveles como salen";
    case "subtitulos": return despues ? "con subtítulos" : "sin subtítulos";
    case "bandas": return despues ? `bandas de cine de ${numeroComa(despues)}:1` : "sin bandas de cine";
    case "recuadro": return despues ? `${nombreSinExt(despues.archivo)} en un recuadro` : "sin recuadro";
    case "narracion": return despues ? `voz en off: ${nombreSinExt(despues.archivo)}` : "sin voz en off";
    case "rampa": return despues ? `ritmo: ${RAMPAS[despues.forma][2].toLowerCase()}` + (["atras", "vaiven"].includes(despues.forma) ? "" : ` al ${numeroComa(despues.cantidad == null ? CANTIDAD_RAMPA : despues.cantidad, 0)} %`) : "a ritmo constante";
    case "optica": return despues ? [despues.estabilizar && `estabilizado al ${numeroComa(despues.estabilizar, 0)} %`,
      despues.lente && `ojo de pez corregido al ${numeroComa(despues.lente, 0)} %`].filter(Boolean).join(", ") : "sin estabilizar ni corregir el objetivo";
    case "comentario": return despues ? "comentario" : "sin comentario";
    case "giro": return `girada ${despues || 0}°`;
    case "elegida": return despues ? "puesta" : "quitada";
    case "final": return despues ? "foto del cierre" : "ya no es la del cierre";
    case "orden": return antes == null || despues == null ? null : `posición ${antes + 1} → ${despues + 1}`;
    case "compases_por_foto": return `${despues} compases por foto`;
    default: return `${campo}: ${JSON.stringify(antes)} → ${JSON.stringify(despues)}`;
  }
}

const igual = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

// --- resumen de cambios -----------------------------------------------------------------------------------------------

/** Agrupa los cambios de un encargo por fragmento. `acciones`: [{orden, resultado, datos}] (las de un historial viejo
 * no traen `datos` y no cuentan); `fichas`: [{n, ref}] de la selección enviada; `titulo`: sid -> título del segmento.
 * -> {filas: [{ref, n, nombre, cambios: [texto], clic}], comprobaciones: [{sid, titulo, texto}], avisos: [texto],
 *     errores: [texto]} */
function resumenCambios(acciones, fichas, titulo = s => s) {
  const grupos = [], vivos = new Map(), comprobados = new Map(), avisos = [], errores = [];
  const grupo = (refAntes, ref) => {
    let g = refAntes != null ? vivos.get(refAntes) : null;
    if (!g) { g = { inicial: refAntes ?? ref, ref, primeros: {}, ultimos: {}, extras: [], dividido: false }; grupos.push(g); }
    if (refAntes != null) vivos.delete(refAntes);
    vivos.set(ref, g);
    g.ref = ref;
    return g;
  };
  const sinEntrada = r => String(r || "").replace(/@[^@/]*$/, "");
  for (const a of acciones || []) {
    const d = a && a.datos;
    if (!d) continue;
    for (const e of d.errores || []) errores.push(String(e));
    if (d.ok === false && !(d.errores || []).length) errores.push(`Falló: ${a.orden}`);
    for (const x of d.avisos || []) if (!avisos.includes(String(x))) avisos.push(String(x));
    if (d.comprobar) comprobados.set(d.comprobar.sid, d.comprobar);
    const cambios = d.cambios || [];
    if (!cambios.length) continue;
    if (d.tipo === "foto orden" && cambios.every(c => Object.keys(c.campos || {}).every(k => k === "orden"))) {
      const sid = String(cambios[0].ref).split("/")[0];
      const g = grupo(`orden:${sid}`, `orden:${sid}`);
      g.extras.push("nuevo orden de fotos"); g.nombre = `Fotos de ${titulo(sid)}`; g.sinClic = true;
      continue;
    }
    for (const c of cambios) {
      if (c.ref_antes != null) continue;
      const campos = c.campos || {};
      const en = campos.entrada_s ? campos.entrada_s.despues : Number(String(c.ref).split("@").pop());
      // la segunda mitad de un `dividir`: su madre es el trozo del mismo vídeo cuya salida acaba de pasar a ser su entrada
      const madre = cambios.find(o => o.ref_antes != null && sinEntrada(o.ref) === sinEntrada(c.ref)
        && o.campos && o.campos.salida_s && Math.abs(Number(o.campos.salida_s.despues) - Number(en)) < 0.002);
      if (madre) {
        const g = grupo(madre.ref_antes, madre.ref);
        g.extras.push(`dividido en ${tiempoComa(en)}`); g.dividido = true;
      } else {                                                  // un trozo añadido (`trozo nuevo`, `sustituir --por ARCHIVO`): fila propia
        const g = grupo(null, c.ref), sal = campos.salida_s ? campos.salida_s.despues : null;
        g.extras.push(sal != null ? `añadido ${tiempoComa(en)}–${tiempoComa(sal)}` : "añadido");
      }
    }
    for (const c of cambios) {
      if (c.ref_antes == null) continue;
      const g = grupo(c.ref_antes, c.ref);
      for (const [campo, v] of Object.entries(c.campos || {})) {
        if (!(campo in g.primeros)) g.primeros[campo] = v.antes;
        g.ultimos[campo] = v.despues;
      }
    }
  }
  const filas = [];
  for (const g of grupos) {
    const cambiado = Object.keys(g.ultimos).filter(k => !igual(g.primeros[k], g.ultimos[k]));
    const textos = [];
    const ambos = cambiado.includes("entrada_s") && cambiado.includes("salida_s") && !g.dividido;
    if (ambos) {
      const d0 = g.primeros.salida_s - g.primeros.entrada_s, d1 = g.ultimos.salida_s - g.ultimos.entrada_s;
      textos.push(`duración ${numeroComa(d0)} → ${numeroComa(d1)} s`);
    }
    const fotoElegida = cambiado.includes("elegida");
    for (const k of cambiado) {
      if (ambos && (k === "entrada_s" || k === "salida_s")) continue;
      if (g.dividido && (k === "salida_s" || k === "fundido_salida_s" || k === "fundido_img_salida_s")) continue;
      if (fotoElegida && k === "orden") continue;
      if (k === "voz" && cambiado.includes("sonido") && g.ultimos.sonido) continue;    // «sonido: ambiente» ya lo cuenta
      const conZoom = cambiado.includes("zoom") && g.ultimos.zoom && g.ultimos.zoom !== "ninguno";
      if (k === "zoom_pct" && conZoom) continue;                                       // va junto al zoom
      const sinZoom = cambiado.includes("zoom") && (g.ultimos.zoom == null || g.ultimos.zoom === "ninguno");
      if (k === "zoom_pct" && sinZoom) continue;                                       // el porcentaje se va con el zoom
      // en una foto (ref sin @entrada), sin campo no es «quieta» sino el zoom lento de siempre
      const esFoto = String(g.ref).includes("/") && !String(g.ref).includes("@");
      if (k === "zoom" && g.ultimos.zoom == null && esFoto) { textos.push("zoom lento de siempre"); continue; }
      if (k === "zoom" && conZoom && cambiado.includes("zoom_pct")) {
        const pct = g.ultimos.zoom_pct == null ? 8 : g.ultimos.zoom_pct;
        textos.push(`zoom: ${g.ultimos.zoom} ${numeroComa(pct, Number.isInteger(pct) ? 0 : 1)} %`);
        continue;
      }
      const sinAmbiente = cambiado.includes("sonido") && g.ultimos.sonido == null;
      if (k === "nivel_db" && sinAmbiente && g.ultimos.nivel_db == null) continue;    // el nivel se va con el ambiente
      if (k === "sonido" && sinAmbiente && !cambiado.includes("voz")) { textos.push("sin sonido ambiente"); continue; }
      const t = textoCambio(k, g.primeros[k], g.ultimos[k]);
      if (t) textos.push(t);
    }
    textos.push(...g.extras);
    if (!textos.length) continue;
    const f = (fichas || []).find(x => x && x.ref === g.inicial);
    const esSid = !String(g.ref).includes("/");
    filas.push({ ref: g.ref, n: f ? f.n : null, nombre: g.nombre || (esSid ? `Fotos de ${titulo(g.ref)}` : nombreCorto(g.ref)),
                 cambios: textos, clic: !g.sinClic && !esSid });
  }
  const comprobaciones = [...comprobados.values()].map(c => {
    if ((c.errores || []).length) return { sid: c.sid, titulo: titulo(c.sid), texto: `no se puede montar: ${c.errores.join("; ")}` };
    const partes = [];
    if (c.duracion_s != null) partes.push(`dura ${numeroComa(c.duracion_s)} s`);
    if (c.falta_s > 0) partes.push(`falta ${numeroComa(c.falta_s)} s`);
    else if (c.sobra_s > 0) partes.push(`sobra ${numeroComa(c.sobra_s)} s`);
    else partes.push("cuadra");
    return { sid: c.sid, titulo: titulo(c.sid), texto: partes.join(" · ") };
  });
  return { filas, comprobaciones, avisos, errores };
}

// --- estado en vivo ---------------------------------------------------------------------------------------------------

const VERBOS_ORDEN = {
  "trozo ajustar": "Ajustando", "trozo voz": "Cambiando la voz de", "trozo estado": "Cambiando el estado de",
  "trozo mover": "Moviendo", "trozo dividir": "Dividiendo", "trozo ancla": "Anclando", "trozo comentario": "Comentando", "trozo marcador": "Marcando", "foto marcador": "Marcando",
  "trozo volumen": "Ajustando el volumen de", "trozo duck": "Ajustando la música bajo", "trozo fundidos": "Ajustando los fundidos de",
  "trozo sonido": "Ajustando el sonido de", "trozo zoom": "Ajustando el zoom de", "trozo fundido-imagen": "Ajustando los fundidos de imagen de",
  "trozo color": "Corrigiendo el color de", "foto color": "Corrigiendo el color de", "trozo encuadre": "Encuadrando", "foto encuadre": "Encuadrando", "trozo audio": "Corrigiendo el sonido de", "trozo optica": "Estabilizando", "trozo velocidad": "Cambiando la velocidad de", "trozo rampa": "Cambiando el ritmo de", "trozo seguir": "Siguiendo una zona de", "trozo recuadro": "Poniendo un recuadro sobre",
  "trozo narracion": "Poniendo voz en off desde", "foto narracion": "Poniendo voz en off desde",
  "trozo titulo": "Escribiendo sobre", "foto titulo": "Escribiendo sobre", "trozo frase": "Corrigiendo la frase",
  "trozo deslizar": "Buscando otro momento de", "trozo rodar": "Moviendo el corte de",
  "foto zoom": "Ajustando el zoom de", "foto fundido-imagen": "Ajustando los fundidos de imagen de",
  "trozo ver": "Mirando", "trozo nuevo": "Añadiendo", "trozo sustituir": "Sustituyendo", "segmento material": "Mirando el material de", "segmento comprobar": "Comprobando", "segmento musica": "Ajustando la música de", "trozo volumen-puntos": "Ajustando el volumen de", "foto orden": "Ordenando las fotos de",
  "foto estado": "Cambiando la foto", "foto girar": "Girando", "foto final": "Eligiendo la foto del cierre:",
  "foto compases": "Cambiando los compases por foto de", "linea": "Leyendo la línea", "deshacer": "Deshaciendo el último cambio",
};

/** «montador trozo ajustar dia1/GX011193.MP4@11.9 --salida 3 --json» -> «Ajustando GX011193…». */
function estadoDeOrden(orden) {
  const t = String(orden || "").trim().split(/\s+/);
  if (t[0] !== "montador") return "Trabajando…";
  const resto = t.slice(1).filter(x => !x.startsWith("--"));
  const dos = ["trozo", "segmento", "foto"].includes(resto[0]) ? resto.slice(0, 2).join(" ") : resto[0];
  const verbo = VERBOS_ORDEN[dos];
  if (!verbo) return "Trabajando…";
  const args = resto.slice(dos.split(" ").length);
  const ref = dos === "trozo nuevo" ? (args[1] || args[0]) : args.find(x => x.includes("/")) || args[0];     // `trozo nuevo SID ARCHIVO`: el archivo
  return `${verbo}${ref && dos !== "linea" && dos !== "deshacer" ? " " + nombreCorto(ref) : ""}…`;
}

// --- peticiones rápidas -----------------------------------------------------------------------------------------------

/** Sugerencias para la caja según los fragmentos de la selección ({tipo: "video"|"foto"}). */
function peticionesRapidas(fragmentos) {
  const fs = fragmentos || [];
  if (!fs.length) return ["¿Qué segmentos tienen falta o sobra?"];
  if (fs.some(f => f.tipo !== "foto")) return ["Acorta 1 s", "Sin voz", "Comprueba el segmento"];
  return ["Gira a la derecha"];
}
