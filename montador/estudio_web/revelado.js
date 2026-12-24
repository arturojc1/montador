// Revelado: pasar a color normal los vídeos logarítmicos o HDR (ver montador/revelado.py). Es del vídeo entero, no del corte, y va
// antes que todo lo demás: al aplicarlo se rehace la copia que se reproduce, así que después cuesta lo mismo que cualquier otro.
// Aquí solo se elige, viendo una prueba del instante del cabezal. Va después de inspector.js y correccion.js.

const REV = {
  NINGUNO: "ninguno", EV_MAX: 4,
  datos: new Map(),              // archivo -> lo que dice /api/revelado, sin la imagen
  borrador: null,                // {archivo, revelado} elegido y sin aplicar
  prueba: null, seq: 0, espera: 0,           // {clave, imagen} de la última prueba
  haciendo: null,                // {hechos, total} mientras se rehacen las copias
};

const revNinguno = () => ({ perfil: REV.NINGUNO });
const revIgual = (a, b) => a.perfil === b.perfil && (a.ev || 0) === (b.ev || 0);
const revAplicado = tm => tm.revelado || revNinguno();
function revDe(tm) { return REV.borrador && REV.borrador.archivo === tm.archivo ? REV.borrador.revelado : revAplicado(tm); }

/** El segundo del vídeo que se prueba: el del cabezal si está en el clip; si no, la mitad de su trozo. */
function revInstante(x) {
  const t = L.t >= x.ini && L.t < x.fin ? segundoVisto(x, L.t) : (x.toma.entrada_s + x.toma.salida_s) / 2;
  return Math.round(t * 10) / 10;
}

async function revTraer(archivo) {
  if (REV.datos.has(archivo)) return;
  REV.datos.set(archivo, null);
  const { status, d } = await pedirSeguro("POST", "/api/revelado", { archivo });
  if (status !== 200) { REV.datos.delete(archivo); return; }
  REV.datos.set(archivo, d);
  pintarInspector();
}

function revElegir(x, revelado) {
  REV.borrador = revIgual(revelado, revAplicado(x.toma)) ? null : { archivo: x.toma.archivo, revelado };
}

/** Pide la prueba de lo elegido y la pone en `img` (si sigue siendo la última). */
function revProbar(x, img) {
  const r = revDe(x.toma), t_s = revInstante(x), clave = JSON.stringify([x.toma.archivo, t_s, r.perfil, r.ev || 0]), seq = ++REV.seq;
  clearTimeout(REV.espera);
  if (REV.prueba && REV.prueba.clave === clave) { img.src = REV.prueba.imagen; return; }
  REV.espera = setTimeout(async () => {
    const { status, d } = await pedirSeguro("POST", "/api/revelado", { archivo: x.toma.archivo, t_s, revelado: r });
    if (seq !== REV.seq) return;
    if (status !== 200) { estadoLinea(errores(d, status).join(" · "), true); return; }
    REV.prueba = { clave, imagen: d.imagen };
    img.src = d.imagen;
  }, 250);
}

/** Rehace las copias de `archivos` con `revelado`, de una en una, y vuelve a cargar la línea. */
async function revAplicar(archivos, revelado) {
  if (REV.haciendo) return;
  if (L.jugando) pausarLinea();
  const fallos = [];
  REV.haciendo = { hechos: 0, total: archivos.length };
  for (const archivo of archivos) {
    pintarInspector();
    const { status, d } = await pedirSeguro("POST", "/api/revelar", { archivo, revelado });
    if (status !== 200) fallos.push(`${nombreSinExt(archivo)}: ${errores(d, status).join(" · ")}`);
    REV.datos.delete(archivo);
    REV.haciendo.hechos++;
  }
  REV.haciendo = null; REV.borrador = null; REV.prueba = null;
  // lo que hubiera cargado o pintado de esos vídeos es el color de antes
  const suyos = x => x.tipo === "video" && archivos.includes(x.toma.archivo);
  for (const v of videosLinea()) if (L.items.some(x => x.clave === L.cargado.get(v) && suyos(x))) L.cargado.delete(v);
  COR.foto = null;
  if (st.pestana === "linea") await cargarLinea(st.seg.todos, st.seqNav);
  pintarInspector();
  if (fallos.length) estadoLinea(fallos.join(" · "), true);
}

/** La sección «Revelado» de un clip. */
function revSecciones(xs) {
  if (xs.length !== 1 || xs[0].tipo === "foto") return [];
  const x = xs[0], tm = x.toma, datos = REV.datos.get(tm.archivo), hijos = [];
  if (!datos) { revTraer(tm.archivo); return [insSubseccion("revelado", "Revelado (log y HDR)", ins("p", "ins-ayuda", "Cargando…"))]; }
  const r = revDe(tm), OTRA = "\n", ocupado = !!REV.haciendo;
  const fichero = ins("input"); fichero.type = "file"; fichero.accept = ".cube"; fichero.hidden = true;
  fichero.addEventListener("change", async () => {
    const f = fichero.files && fichero.files[0];
    if (!f) return;
    const { status, d } = await pedirSeguro("POST", "/api/lut_anadir", { nombre: f.name, texto: await f.text() });
    if (status !== 200) { estadoLinea(`${f.name}: ${errores(d, status).join(" · ")}`, true); return; }
    datos.luts = d.luts; COR.luts = d.luts;
    revElegir(x, { perfil: `lut:${d.nombre}` });
    pintarInspector();
  });
  const curva = insSelect([[REV.NINGUNO, "Color normal, sin revelar"], ...datos.perfiles, ...datos.luts.map(n => [`lut:${n}`, `LUT de cámara: ${n}`]),
    [OTRA, "Añadir una LUT de cámara…"]], r.perfil, v => {
    if (v === OTRA) { curva.value = r.perfil; fichero.click(); return; }
    revElegir(x, { perfil: v });
    pintarInspector();
  });
  curva.disabled = ocupado;
  curva.title = "La curva con la que grabó la cámara. Si la tuya no está, añade la LUT que da su fabricante (un fichero .cube)";
  hijos.push(insFila("Curva", curva, fichero));

  const img = ins("img", "rev-prueba"); img.alt = "Cómo queda en el instante del cabezal";
  const medida = revConExposicion(r.perfil), botones = ins("div", "ins-botones");
  const iguales = (datos.misma_camara || []).filter(a => a !== tm.archivo);
  const poner = () => {
    const cambia = !revIgual(revDe(tm), revAplicado(tm));
    uno.disabled = ocupado || !cambia;
    todos.disabled = ocupado || (revDe(tm).perfil === REV.NINGUNO && !cambia);
    img.hidden = !cambia && revDe(tm).perfil === REV.NINGUNO;
    if (!img.hidden) revProbar(x, img);
  };
  if (datos.sugerido && r.perfil === REV.NINGUNO) {
    const n = datos.sugerido.slice(4), b = insBoton("Probarla", () => { revElegir(x, { perfil: datos.sugerido }); pintarInspector(); }, { titulo: "Enseña cómo queda, sin aplicarla todavía", desactivado: ocupado });
    const f = ins("div", "ins-botones"); f.append(b);
    hijos.push(ins("p", "ins-ayuda", `Es un vídeo de 10 bits de un dron de DJI. Si se ve gris y apagado, está en D-Log M: su LUT es «${n}».`), f);
  }
  const uno = insBoton("Aplicar", () => revAplicar([tm.archivo], revDe(tm)), { titulo: "Rehace la copia de este vídeo con esa curva: tarda unos segundos por minuto grabado" });
  const todos = insBoton(`Aplicar a los ${iguales.length + 1} de esta cámara`, () => revAplicar([tm.archivo, ...iguales], revDe(tm)),
    { titulo: "Todos los vídeos de la misma cámara y carpeta, también los que no están en el montaje" });
  if (medida) {
    const i = ins("input", "ins-rango"), t = ins("span", "ins-valor"), texto = v => v ? `${v > 0 ? "+" : "−"}${textoSegundos(Math.abs(v))}` : "0";
    i.type = "range"; i.min = String(-REV.EV_MAX); i.max = String(REV.EV_MAX); i.step = "0.25"; i.value = String(r.ev || 0); i.disabled = ocupado;
    i.setAttribute("aria-label", "Exposición del revelado");
    t.textContent = texto(r.ev || 0);
    const cambiar = v => { i.value = String(v); t.textContent = texto(v); revElegir(x, { perfil: r.perfil, ...(v ? { ev: v } : {}) }); poner(); };
    i.addEventListener("input", () => cambiar(Number(i.value)));
    const fila = insFila("Exposición (EV)", i, t);
    fila.title = "En pasos de diafragma, sobre lo que grabó la cámara: hacia abajo recupera cielos que parecían quemados. Doble clic: 0";
    fila.addEventListener("dblclick", () => { if (!ocupado) cambiar(0); });
    hijos.push(fila);
  }
  botones.append(uno);
  if (iguales.length) botones.append(todos);
  hijos.push(img, botones);
  if (ocupado) hijos.push(ins("p", "ins-ayuda", `Revelando ${Math.min(REV.haciendo.hechos + 1, REV.haciendo.total)} de ${REV.haciendo.total}…`));
  else hijos.push(ins("p", "ins-ayuda", r.perfil === REV.NINGUNO && datos.sugerido ? "Vale para el vídeo entero." : r.perfil === REV.NINGUNO ? "Para vídeos grabados en logarítmico o en HDR, que se ven grises y apagados. Vale para el vídeo entero."
    : "Va antes que cualquier corrección: después se corrige como un vídeo normal."));
  poner();
  return [insSubseccion("revelado", "Revelado (log y HDR)", ...hijos)];
}

/** Una LUT de cámara ya trae su exposición. */
function revConExposicion(p) { return p !== REV.NINGUNO && !p.startsWith("lut:"); }
