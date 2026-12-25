// Lo que es del montaje entero: el nivel de la música, las voces y el ambiente, las bandas de cine y el color (su panel está en correccion.js). Sale en el inspector cuando no hay nada
// elegido. Los datos y sus límites son los de montador/mezcla.py; el nivel de cada pista lo pone mezGanancia (estudio.js), que se usa por fotograma.
"use strict";

const MEZ = {
  PISTAS: [["musica", "Música", "Toda la música del montaje. Cada canción ya sale a la misma altura: esto la sube o la baja entera"],
    ["voz", "Voces", "Lo que se dice en los clips, la apertura y la voz en off"], ["ambiente", "Ambiente", "El sonido de los clips que lo llevan de fondo"]],
  MIN_DB: -30, MAX_DB: 6,
  BANDAS: [1.85, 2, 2.2, 2.35, 2.39],
};

function mezTexto(v) { return v <= MEZ.MIN_DB ? "Silencio" : `${v > 0 ? "+" : ""}${String(v).replace("-", "−").replace(".", ",")} dB`; }

/** Un nivel: se oye al momento y se guarda al soltar. */
function mezFila([k, etq, ayuda]) {
  const valor = () => (L.datos.mezcla || {})[k] || 0, campo = `mezcla_${k}`;
  const poner = v => { const m = { ...(L.datos.mezcla || {}) }; if (v) m[k] = v; else delete m[k]; L.datos.mezcla = m; };
  const local = v => { const antes = valor(); poner(v); if (!L.jugando) pintarLinea(); return () => poner(antes); };
  const [r, t] = insRango(campo, { min: MEZ.MIN_DB, max: MEZ.MAX_DB, paso: 0.5, valor: valor(), texto: mezTexto, refs: [], local, cuerpo: v => ({ accion: "mezcla", refs: [], cambios: { [k]: v || null } }) });
  r.setAttribute("aria-label", etq);
  const f = insFila(etq, r, t);
  f.title = `${ayuda}. Doble clic: como sale sola`;
  f.addEventListener("dblclick", () => { r.value = "0"; r.dispatchEvent(new Event("input")); });
  return f;
}

function mezPanel() {
  const caja = ins("div", "ins-panel");
  const s = insSelect([["0", "Sin bandas"], ...MEZ.BANDAS.map(b => [String(b), `${String(b).replace(".", ",")}:1`])], String(L.datos.bandas || 0),
    v => insEditar({ accion: "bandas", refs: [], valor: Number(v) || null }, []));
  s.setAttribute("aria-label", "Bandas de cine");
  const f = insFila("Bandas de cine", s);
  f.title = "Tapa de negro lo de arriba y lo de abajo, como en una pantalla de cine. Al exportar en vertical no salen";
  caja.append(insSeccion("mezcla", "Mezcla", ...MEZ.PISTAS.map(mezFila)), insSeccion("cuadro", "Imagen", f));
  if (typeof corPanelMontaje === "function") {
    const s = insSeccion("color_montaje", "Color", corPanelMontaje());
    s.title = "El color de todo el montaje: va encima del de cada clip y cada foto";
    caja.append(s);
  }
  return caja;
}

/** Al cargar la Línea: las bandas como están guardadas. Son dos tiras quietas: al reproducir no hay nada que hacer. */
function mezAlCargar() {
  const c = $("#lin-bandas"), v = L.datos && L.datos.bandas;
  c.hidden = !v;
  if (v) c.style.setProperty("--franja", `${((1 - 16 / 9 / v) * 50).toFixed(3)}%`);
}
