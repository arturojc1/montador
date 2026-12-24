//! Los encargos a Claude desde la app (§5.1, §5.2 y §5.5 del diseño): se lanza `claude -p` con Sonnet, aislado
//! (solo Bash y solo las órdenes de edición del CLI del montador), con `cwd` = la carpeta `montaje/` del proyecto.
//! El stream-json se lee línea a línea y se retransmite a la página (`claude-texto`, `claude-accion`, `claude-fin`).
//!
//! - Un encargo a la vez. Parar mata el grupo de procesos (claude y lo que haya lanzado).
//! - La app cuenta las acciones (llamadas a herramientas) y corta al superar `pasos_claude`: `claude` no tiene un
//!   máximo de turnos.
//! - Una conversación por proyecto (`sesiones_claude`): `--session-id` la primera vez y `--resume` después. Si la
//!   sesión ya no existe, se reintenta una vez con otra nueva y se avisa.
//! - Todas las ediciones de un encargo van en un lote (`MONTADOR_LOTE`), deshacible con `montador deshacer`.
//! - Mientras dura el encargo, lo que cambie en el proyecto es de la app (no sale la barra de «cambiado fuera»).

use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex, Weak};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde_json::{json, Value};

use crate::ajustes::{self, Ajustes};
use crate::puente::{Propia, Puente};

pub const EN_CURSO: &str = "ya hay un encargo en curso";
pub const NOTA_NUEVA: &str = "(empiezo una conversación nueva: la anterior ya no existe en Claude; por ejemplo, la de la \
terminal se cerró antes de empezar)";
/// Lo que escribe `claude` cuando `--resume` apunta a una sesión que no tiene.
const SIN_SESION: &str = "No conversation found with session ID";
/// Letras del resultado de una acción que llegan a la página.
const LETRAS_RESULTADO: usize = 2000;
/// Tras SIGTERM, lo que se espera antes de SIGKILL.
const ESPERA_TERM: Duration = Duration::from_secs(2);

/// La conversación de `claude` de un proyecto: `nueva` lanza con `--session-id`; si no, `--resume`.
#[derive(Debug, Clone, PartialEq)]
pub struct Sesion {
    pub uuid: String,
    pub nueva: bool,
}

/// La línea de órdenes de `claude` del panel (sin el binario), exactamente la de las Restricciones globales del plan.
pub fn argumentos(montador: &Path, sesion: &Sesion) -> Vec<String> {
    argumentos_de(montador, sesion, false)
}

/// La misma línea para la conversación en una terminal: interactiva (sin `-p`, `--output-format`, `--verbose` ni
/// `--include-partial-messages`) y con las mismas restricciones.
pub fn argumentos_interactivos(montador: &Path, sesion: &Sesion) -> Vec<String> {
    argumentos_de(montador, sesion, true)
}

fn argumentos_de(montador: &Path, sesion: &Sesion, interactivo: bool) -> Vec<String> {
    let instrucciones = montador.join("montador").join("claude").join("linea.md");
    let mut a: Vec<String> = Vec::new();
    if !interactivo {
        a.extend(
            ["-p", "--model", "sonnet", "--output-format", "stream-json", "--verbose", "--include-partial-messages"]
                .iter()
                .map(|s| s.to_string()),
        );
    } else {
        a.extend(["--model", "sonnet"].iter().map(|s| s.to_string()));
    }
    a.push("--append-system-prompt-file".to_string());
    a.push(instrucciones.to_string_lossy().into_owned());
    a.extend(
        [
            "--permission-mode", "dontAsk", "--tools", "Bash",
            "--allowedTools", "Bash(montador linea:*)", "Bash(montador trozo:*)", "Bash(montador segmento:*)",
            "Bash(montador deshacer:*)", "Bash(montador rehacer:*)", "Bash(montador foto:*)", "Bash(montador aspecto:*)",
            "Bash(montador version lista:*)", "Bash(montador version guardar:*)", "Bash(montador version volver:*)",
            "--strict-mcp-config", "--setting-sources", "project", "--disable-slash-commands",
            "--system-prompt-snapshot", "off",
        ]
        .iter()
        .map(|s| s.to_string()),
    );
    a.push(if sesion.nueva { "--session-id" } else { "--resume" }.to_string());
    a.push(sesion.uuid.clone());
    a
}

/// Emuladores de terminal, por orden de preferencia.
pub const TERMINALES: [&str; 3] = ["x-terminal-emulator", "gnome-terminal", "ptyxis"];

/// El primer emulador de `TERMINALES` que está en `disponibles`.
pub fn elegir_terminal<'a>(disponibles: &[&'a str]) -> Option<&'a str> {
    TERMINALES.iter().find_map(|t| disponibles.iter().find(|d| *d == t).copied())
}

/// Los argumentos del emulador para ejecutar `orden` (programa y argumentos) dentro de la terminal.
pub fn argumentos_terminal(emulador: &str, orden: &[String]) -> Vec<String> {
    let sep = if emulador == "gnome-terminal" || emulador == "ptyxis" { "--" } else { "-e" };
    std::iter::once(sep.to_string()).chain(orden.iter().cloned()).collect()
}

/// El guion (constante) con el que `sh -c` envuelve a `claude` en la terminal: si acaba con error, la ventana espera
/// a Intro en vez de cerrarse con el mensaje. Todo lo variable (rutas, uuid…) va como parámetros posicionales, `"$@"`,
/// nunca dentro del guion: una ruta con apóstrofos no lo rompe.
pub const GUION_TERMINAL: &str = "\"$@\"; ec=$?; if [ $ec -ne 0 ]; then printf \"\\nclaude terminó con error %s. \
Pulsa Intro para cerrar.\" $ec; read _; fi";

/// El programa que arranca la terminal: `sh -c GUION_TERMINAL sh env …`; `env` fija cwd, entorno quitado y añadido (así
/// vale aunque el emulador sea un servidor que no hereda el entorno de quien lo lanza) y después `claude` interactivo.
pub fn orden_conversacion(bin: &Path, montador: &Path, montaje: &Path, sesion: &Sesion) -> Vec<String> {
    let mut o: Vec<String> = vec!["sh".into(), "-c".into(), GUION_TERMINAL.into(), "sh".into()];
    o.extend(["env".to_string(), "-C".into(), montaje.to_string_lossy().into_owned()]);
    for k in ENTORNO_QUITADO {
        o.push("-u".into());
        o.push(k.to_string());
    }
    let path = std::env::var("PATH").unwrap_or_default();
    o.push(format!("PATH={}:{path}", montador.join("bin").display()));
    if let Ok(py) = std::env::var("MONTADOR_PYTHON") {
        o.push(format!("MONTADOR_PYTHON={py}"));
    }
    for (k, v) in ENTORNO_PUESTO {
        o.push(format!("{k}={v}"));
    }
    for (k, v) in entorno_encerrado(montaje) {
        o.push(format!("{k}={v}"));
    }
    o.push(bin.to_string_lossy().into_owned());
    o.extend(argumentos_interactivos(montador, sesion));
    o
}

fn en_path(nombre: &str) -> bool {
    std::env::var_os("PATH")
        .is_some_and(|p| std::env::split_paths(&p).any(|d| d.join(nombre).is_file()))
}

/// Variables del entorno del padre que el `claude` de la app NO debe heredar: con ellas `claude -p` facturaría a la
/// API (o a Bedrock/Vertex) en vez de usar la suscripción.
///
/// Lista sacada de las variables que reconoce `claude` 2.1.309 (claves, rutas alternativas de la API y selectores de
/// proveedor).
pub const ENTORNO_QUITADO: [&str; 15] = [
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_FOUNDRY_API_KEY",
    "ANTHROPIC_FOUNDRY_AUTH_TOKEN",
    "AWS_BEARER_TOKEN_BEDROCK",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "CLAUDE_CODE_USE_MANTLE",
    "CLAUDE_CODE_USE_ANTHROPIC_AWS",
    "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
    "CLAUDE_CODE_USE_GATEWAY",
    "ANTHROPIC_AWS_API_KEY",
    "CLAUDE_CODE_API_KEY_FILE_DESCRIPTOR",
];

/// Lo que se fija en el entorno de `claude` para que la sesión vea solo lo del montador: sin la memoria automática
/// (`~/.claude/projects/…/memory`) y sin los `CLAUDE.md` de las carpetas de arriba. Verificado con el binario real:
/// sin esto veía las claves de un `CLAUDE.md` en la carpeta padre y de una memoria; con esto, ninguna.
pub const ENTORNO_PUESTO: [(&str, &str); 2] =
    [("CLAUDE_CODE_DISABLE_AUTO_MEMORY", "1"), ("CLAUDE_CODE_DISABLE_CLAUDE_MDS", "1")];

/// Lo que encierra al `claude` del panel y de la terminal en su proyecto: `MONTADOR_PROYECTO_FIJO` (la ruta canónica del
/// montaje; el CLI rechaza cualquier otro `--proyecto`) y `MONTADOR_SIN_FORZAR` (el CLI rechaza `deshacer --forzar`: solo
/// el botón Deshacer de la app, que no lleva estas variables, puede forzar).
pub fn entorno_encerrado(montaje: &Path) -> [(String, String); 2] {
    let fijo = montaje.canonicalize().unwrap_or_else(|_| montaje.to_path_buf());
    [
        ("MONTADOR_PROYECTO_FIJO".to_string(), fijo.to_string_lossy().into_owned()),
        ("MONTADOR_SIN_FORZAR".to_string(), "1".to_string()),
    ]
}

/// Lo que se añade al entorno de `claude`: `PATH` con `<montador>/bin` delante (así `montador` es el del montador
/// configurado), `MONTADOR_LOTE`, el encierro en el proyecto (`entorno_encerrado`) y `MONTADOR_PYTHON` si la app lo tiene.
pub fn entorno(montador: &Path, montaje: &Path, lote: &str) -> Vec<(String, String)> {
    let path = std::env::var("PATH").unwrap_or_default();
    let mut e = vec![
        ("PATH".to_string(), format!("{}:{path}", montador.join("bin").display())),
        ("MONTADOR_LOTE".to_string(), lote.to_string()),
    ];
    e.extend(ENTORNO_PUESTO.iter().map(|(k, v)| (k.to_string(), v.to_string())));
    e.extend(entorno_encerrado(montaje));
    if let Ok(py) = std::env::var("MONTADOR_PYTHON") {
        e.push(("MONTADOR_PYTHON".to_string(), py));
    }
    e
}

/// El mensaje para Claude: las notas pendientes (lo deshecho con el botón), la selección y el encargo.
pub fn mensaje(texto: &str, contexto: &Value, notas: &[String]) -> String {
    let mut m: String = notas.iter().map(|n| format!("Nota: {n}\n")).collect();
    m.push_str(&format!("<seleccion>{contexto}</seleccion>\nEncargo: {texto}"));
    m
}

/// ¿El lote (su `lote.json`) cambió algo? Hay `lote.json` en cuanto se escribe un fichero, pero si una edición
/// posterior del mismo encargo lo devolvió a como estaba (hash de antes = hash de después), el encargo no cambió
/// nada y no hay nada que deshacer.
pub fn lote_con_cambios(lote_json: &Path) -> bool {
    let Ok(bytes) = fs::read(lote_json) else { return false };
    let Ok(v) = serde_json::from_slice::<Value>(&bytes) else { return false };
    v["ficheros"].as_object().is_some_and(|f| f.values().any(|x| x["antes"] != x["despues"]))
}

/// ¿Alguna de las acciones es un `deshacer` o `rehacer` que acabó bien?
pub fn hizo_pila(acciones: &[Value]) -> bool {
    acciones.iter().any(|a| {
        matches!(a["datos"]["tipo"].as_str(), Some("deshacer" | "rehacer")) && a["datos"]["ok"] == json!(true)
    })
}

/// Un uuid v4 (para `--session-id`).
pub fn uuid_nuevo() -> String {
    let mut b = [0u8; 16];
    getrandom::fill(&mut b).expect("sin aleatoriedad del sistema");
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    let h: String = b.iter().map(|x| format!("{x:02x}")).collect();
    format!("{}-{}-{}-{}-{}", &h[0..8], &h[8..12], &h[12..16], &h[16..20], &h[20..32])
}

#[derive(Debug, Clone, PartialEq)]
pub enum Evento {
    Texto(String),
    /// Claude va a ejecutar `orden` (para el estado en vivo del panel).
    Empieza { orden: String },
    /// `datos`: lo que la orden hizo, estructurado (ver `datos_de`).
    Accion { orden: String, resultado: String, datos: Value },
    Fin { ok: bool, ediciones: bool, mensaje: Option<String> },
}

/// El tipo de una orden `montador …`: sus dos primeros términos sin opciones («trozo ajustar», «segmento comprobar»);
/// las órdenes de un término («linea», «deshacer») lo dan solo. Para otra cosa, su primer término.
fn tipo_de(orden: &str) -> String {
    let mut p = orden.split_whitespace();
    let primero = p.next().unwrap_or_default();
    if primero != "montador" {
        return primero.to_string();
    }
    let t: Vec<&str> = p.filter(|x| !x.starts_with("--")).take(2).collect();
    match t.as_slice() {
        [a, b] if matches!(*a, "trozo" | "segmento" | "foto") => format!("{a} {b}"),
        [a, ..] => a.to_string(),
        [] => "montador".into(),
    }
}

/// Lo que una orden hizo, a partir de su salida `--json`: `{tipo, ok, cambios?, avisos?, errores?, comprobar?}`.
/// `linea` y `trozo ver` solo leen: `{tipo, ok}` (su salida no se guarda). Una salida que no es JSON (orden denegada,
/// error de la shell) es un error con su texto. `es_error`: el `is_error` del `tool_result`.
pub fn datos_de(orden: &str, contenido: &str, es_error: bool) -> Value {
    let tipo = tipo_de(orden);
    let Ok(v) = serde_json::from_str::<Value>(contenido.trim()) else {
        let e: String = contenido.trim().chars().take(300).collect();
        return json!({"tipo": tipo, "ok": false, "errores": [e]});
    };
    let lista = |k: &str| v[k].as_array().cloned().unwrap_or_default();
    // `comprobar` describe el segmento entero: sus avisos no son de este encargo (siguen en `resultado`)
    if tipo == "segmento comprobar" {
        let sid = orden.split_whitespace().skip(3).find(|x| !x.starts_with("--")).unwrap_or_default();
        let tomas = lista("tomas");
        let duracion = if tomas.is_empty() {
            Value::Null
        } else {
            // cada toma ya cuadrada a compases: su duración en el segmento es salida − entrada
            let d: f64 = tomas.iter().filter_map(|t| Some(t["salida_s"].as_f64()? - t["entrada_s"].as_f64()?)).sum();
            json!((d * 1000.0).round() / 1000.0)
        };
        return json!({"tipo": tipo, "ok": !es_error, "comprobar": {"sid": sid, "falta_s": v["falta_s"],
                      "sobra_s": v["sobra_s"], "errores": lista("errores"), "duracion_s": duracion}});
    }
    let errores = lista("errores");
    let ok = !es_error && errores.is_empty();
    if tipo == "linea" || tipo == "trozo ver" {
        return json!({"tipo": tipo, "ok": ok});
    }
    let mut d = json!({"tipo": tipo, "ok": ok});
    for k in ["cambios", "avisos"] {
        if v[k].is_array() {
            d[k] = v[k].clone();
        }
    }
    if !errores.is_empty() {
        d["errores"] = json!(errores);
    }
    if tipo == "deshacer" || tipo == "rehacer" {
        d["lote"] = v["lote"].clone();
    }
    d
}

/// Lee el stream-json de `claude -p --output-format stream-json --verbose --include-partial-messages`.
///
/// Tiene estado porque la orden (en el `tool_use` de un `assistant`) y su resultado (en el `tool_result` de la
/// línea `user` siguiente) llegan en líneas distintas, y porque con `--include-partial-messages` el texto llega dos
/// veces: en trozos (`text_delta`) y en el mensaje completo; si han llegado trozos, el mensaje completo no se repite.
/// `Fin.ediciones` siempre sale `false`: lo decide quien lanza, mirando si el lote tiene instantánea.
#[derive(Debug, Default)]
pub struct Lector {
    ordenes: HashMap<String, String>,
    trozos: bool,
    /// Ya salió texto y después una acción: el siguiente texto va separado con un párrafo.
    hay_texto: bool,
    separar: bool,
    /// Acciones (llamadas a herramientas) vistas.
    pub pasos: usize,
    /// `total_cost_usd` del `result`.
    pub coste: Option<f64>,
    /// El texto final del `result` correcto.
    pub respuesta: Option<String>,
    /// El `result` dice que la sesión de `--resume` no existe.
    pub sin_sesion: bool,
    /// Se ha leído alguna línea válida (la sesión ya existe en `claude`).
    pub arrancado: bool,
}

fn texto_de(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Array(a) => a.iter().filter_map(|b| b["text"].as_str()).collect::<Vec<_>>().join("\n"),
        Value::Null => String::new(),
        otro => otro.to_string(),
    }
}

impl Lector {
    /// El texto tal cual, salvo el primero tras una acción: Claude escribe «…la línea.» y, tras ejecutar, «No veo…»
    /// sin salto entre medias; en el panel iría pegado.
    fn texto(&mut self, t: &str) -> String {
        if t.is_empty() {
            return String::new();
        }
        let sep = std::mem::take(&mut self.separar);
        self.hay_texto = true;
        if sep { format!("\n\n{t}") } else { t.to_string() }
    }

    pub fn leer_linea(&mut self, linea: &str) -> Vec<Evento> {
        let Ok(v) = serde_json::from_str::<Value>(linea) else { return Vec::new() };
        if v.is_object() {
            self.arrancado = true;
        }
        let mut ev = Vec::new();
        match v["type"].as_str() {
            Some("stream_event") => {
                let e = &v["event"];
                if e["type"] == "content_block_delta" && e["delta"]["type"] == "text_delta" {
                    if let Some(t) = e["delta"]["text"].as_str() {
                        self.trozos = true;
                        ev.push(Evento::Texto(self.texto(t)));
                    }
                }
            }
            Some("assistant") => {
                for b in v["message"]["content"].as_array().into_iter().flatten() {
                    match b["type"].as_str() {
                        Some("text") if !self.trozos => {
                            if let Some(t) = b["text"].as_str() {
                                ev.push(Evento::Texto(self.texto(t)));
                            }
                        }
                        Some("tool_use") => {
                            let id = b["id"].as_str().unwrap_or_default().to_string();
                            let orden = b["input"]["command"]
                                .as_str()
                                .map(String::from)
                                .unwrap_or_else(|| b["name"].as_str().unwrap_or("?").to_string());
                            self.separar = self.hay_texto;
                            if self.ordenes.insert(id, orden.clone()).is_none() {
                                self.pasos += 1;
                                ev.push(Evento::Empieza { orden });
                            }
                        }
                        _ => {}
                    }
                }
            }
            Some("user") => {
                for b in v["message"]["content"].as_array().into_iter().flatten() {
                    if b["type"] != "tool_result" {
                        continue;
                    }
                    let Some(orden) = b["tool_use_id"].as_str().and_then(|id| self.ordenes.get(id)) else { continue };
                    let completo = texto_de(&b["content"]);
                    let datos = datos_de(orden, &completo, b["is_error"] == true);
                    let resultado: String = completo.chars().take(LETRAS_RESULTADO).collect();
                    ev.push(Evento::Accion { orden: orden.clone(), resultado, datos });
                }
            }
            Some("result") => {
                self.coste = v["total_cost_usd"].as_f64();
                let ok = v["is_error"] == false && v["subtype"] == "success";
                let mensaje = if ok {
                    self.respuesta = v["result"].as_str().map(String::from);
                    None
                } else {
                    let errores: Vec<String> =
                        v["errors"].as_array().into_iter().flatten().map(texto_de).filter(|s| !s.is_empty()).collect();
                    let m = if errores.is_empty() { texto_de(&v["result"]) } else { errores.join("; ") };
                    self.sin_sesion |= m.contains(SIN_SESION);
                    Some(if m.is_empty() { format!("claude acabó con error ({})", v["subtype"]) } else { m })
                };
                ev.push(Evento::Fin { ok, ediciones: false, mensaje });
            }
            _ => {}
        }
        ev
    }
}

/// Quien recibe los eventos para la página: (nombre, carga). En la app, `AppHandle::emit`.
pub type Emisor = Arc<dyn Fn(&str, Value) + Send + Sync>;

/// Un encargo en marcha.
struct Ejecucion {
    lote: String,
    /// Grupo de procesos de `claude` mientras vive.
    pid: Mutex<Option<u32>>,
    parado: AtomicBool,
    hecho: Mutex<bool>,
    cv: Condvar,
}

impl Ejecucion {
    fn senal(&self, s: i32) {
        if let Some(pid) = *self.pid.lock().unwrap() {
            // el grupo entero: claude y las órdenes que tenga en marcha
            unsafe {
                libc::kill(-(pid as i32), s);
            }
        }
    }

    /// Espera a que acabe, como mucho `t`. ¿Ha acabado?
    fn esperar(&self, t: Duration) -> bool {
        let g = self.hecho.lock().unwrap();
        let (g, _) = self.cv.wait_timeout_while(g, t, |h| !*h).unwrap();
        *g
    }

    fn acabar(&self) {
        *self.hecho.lock().unwrap() = true;
        self.cv.notify_all();
    }
}

/// Cómo acabó un intento.
enum Salida {
    Fin { ok: bool, mensaje: Option<String> },
    /// `--resume` de una sesión que `claude` ya no tiene.
    SinSesion,
}

#[derive(Default)]
struct Recogido {
    texto: String,
    acciones: Vec<Value>,
    coste: Option<f64>,
    respuesta: Option<String>,
}

pub struct Claude {
    puente: Arc<Puente>,
    ajustes: Arc<Mutex<Ajustes>>,
    ruta_ajustes: PathBuf,
    en_curso: Mutex<Option<Arc<Ejecucion>>>,
    /// Notas «se deshizo el lote …» que van delante del siguiente encargo de cada proyecto.
    notas: Mutex<HashMap<PathBuf, Vec<String>>>,
    /// Uuids de `sesiones_claude` que `claude` aún no conoce (se lanzan con `--session-id`).
    nuevas: Mutex<HashSet<String>>,
    /// Escrituras del historial, de una en una.
    historial: Mutex<()>,
}

impl Claude {
    /// `ruta_ajustes`: dónde se guardan los ajustes al cambiar `sesiones_claude`. Se apunta en el puente para
    /// pararse al cambiar de proyecto o de montador y al cerrar.
    pub fn new(puente: Arc<Puente>, ajustes: Arc<Mutex<Ajustes>>, ruta_ajustes: PathBuf) -> Arc<Claude> {
        let c = Arc::new(Claude {
            puente: puente.clone(),
            ajustes,
            ruta_ajustes,
            en_curso: Mutex::new(None),
            notas: Mutex::new(HashMap::new()),
            nuevas: Mutex::new(HashSet::new()),
            historial: Mutex::new(()),
        });
        let debil: Weak<Claude> = Arc::downgrade(&c);
        puente.al_cambiar(Box::new(move || {
            if let Some(c) = debil.upgrade() {
                c.parar();
            }
        }));
        c
    }

    /// El lote del encargo en curso, si hay uno.
    pub fn en_curso(&self) -> Option<String> {
        self.en_curso.lock().unwrap().as_ref().map(|e| e.lote.clone())
    }

    fn guardar_ajustes(&self, a: &Ajustes) {
        if let Err(e) = ajustes::guardar_en(&self.ruta_ajustes, a) {
            eprintln!("[claude] no se pudieron guardar los ajustes en {}: {e}", self.ruta_ajustes.display());
        }
    }

    fn clave(montaje: &Path) -> String {
        montaje.to_string_lossy().into_owned()
    }

    /// Un uuid nuevo como conversación de `montaje`.
    fn sesion_nueva(&self, montaje: &Path) -> Sesion {
        let uuid = uuid_nuevo();
        self.nuevas.lock().unwrap().insert(uuid.clone());
        let mut a = self.ajustes.lock().unwrap();
        a.sesiones_claude.insert(Self::clave(montaje), uuid.clone());
        self.guardar_ajustes(&a);
        Sesion { uuid, nueva: true }
    }

    fn sesion(&self, montaje: &Path) -> Sesion {
        let guardada = self.ajustes.lock().unwrap().sesiones_claude.get(&Self::clave(montaje)).cloned();
        match guardada {
            Some(uuid) => {
                let nueva = self.nuevas.lock().unwrap().contains(&uuid);
                Sesion { uuid, nueva }
            }
            None => self.sesion_nueva(montaje),
        }
    }

    /// «Nueva conversación»: otro uuid para el proyecto abierto.
    pub fn nueva(&self) {
        if let Some(m) = self.puente.proyecto() {
            self.sesion_nueva(&m);
        }
    }

    /// Abre la conversación del proyecto en la terminal del sistema. Sin la guarda `Propia`: lo que se edite desde
    /// ahí es un cambio externo más. No se abre con un encargo del panel en curso.
    pub fn abrir_terminal(&self) -> Result<(), String> {
        let montaje = self.puente.proyecto().ok_or("no hay ningún proyecto abierto")?;
        if self.en_curso().is_some() {
            return Err("espera a que acabe el encargo".into());
        }
        let bin = self.ajustes.lock().unwrap().claude.clone();
        if !bin.is_file() {
            return Err(format!("no encuentro claude en {}; ajústalo en Preferencias", bin.display()));
        }
        let disponibles: Vec<&str> = TERMINALES.iter().copied().filter(|t| en_path(t)).collect();
        let emulador = elegir_terminal(&disponibles).ok_or("no encuentro ninguna terminal (x-terminal-emulator, gnome-terminal o ptyxis)")?;
        let sesion = self.sesion(&montaje);
        let orden = orden_conversacion(&bin, &self.puente.montador(), &montaje, &sesion);
        Command::new(emulador)
            .args(argumentos_terminal(emulador, &orden))
            .current_dir(&montaje)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .process_group(0)
            .spawn()
            .map_err(|e| format!("no se pudo abrir {emulador}: {e}"))?;
        // desde aquí `claude` conoce la sesión: la próxima vez es `--resume`
        self.nuevas.lock().unwrap().remove(&sesion.uuid);
        Ok(())
    }

    /// Lanza un encargo; vuelve enseguida y lo demás llega por `emitir`. Uno a la vez.
    pub fn enviar(self: &Arc<Self>, emitir: Emisor, texto: String, contexto: Value, fichas: Value) -> Result<(), String> {
        let montaje = self.puente.proyecto().ok_or("no hay ningún proyecto abierto")?;
        let ej = {
            let mut en_curso = self.en_curso.lock().unwrap();
            if en_curso.is_some() {
                return Err(EN_CURSO.to_string());
            }
            let ej = Arc::new(Ejecucion {
                lote: id_lote(),
                pid: Mutex::new(None),
                parado: AtomicBool::new(false),
                hecho: Mutex::new(false),
                cv: Condvar::new(),
            });
            *en_curso = Some(ej.clone());
            ej
        };
        let notas = self.notas.lock().unwrap().remove(&montaje).unwrap_or_default();
        let msg = mensaje(&texto, &contexto, &notas);
        self.anotar(&montaje, entrada_usuario(&texto, &fichas));
        let yo = self.clone();
        std::thread::spawn(move || {
            let propia = Propia::new(&yo.puente.escrituras);
            let mut r = Recogido::default();
            let salida = yo.correr(&ej, &emitir, &montaje, &msg, &mut r);
            drop(propia);
            let (ok, mensaje) = match salida {
                Salida::Fin { ok, mensaje } => (ok, mensaje),
                Salida::SinSesion => (false, Some("la conversación de claude no existe".into())),
            };
            let con_lote = lote_con_cambios(&montaje.join(".cache/deshacer").join(&ej.lote).join("lote.json"));
            // `montador deshacer` / `rehacer` ejecutados por Claude cambian ficheros de otros lotes: la página recarga
            let pila = hizo_pila(&r.acciones);
            let ediciones = con_lote || pila;
            let lote = con_lote.then(|| ej.lote.clone());
            let texto = r.respuesta.clone().filter(|t| !t.is_empty()).unwrap_or(r.texto.clone());
            yo.anotar(
                &montaje,
                json!({"rol": "claude", "texto": texto, "acciones": r.acciones, "fecha": fecha(), "ok": ok,
                       "mensaje": mensaje, "lote": lote, "deshecho": false}),
            );
            {
                let mut en_curso = yo.en_curso.lock().unwrap();
                if en_curso.as_ref().is_some_and(|e| Arc::ptr_eq(e, &ej)) {
                    *en_curso = None;
                }
            }
            emitir(
                "claude-fin",
                json!({"ok": ok, "ediciones": ediciones, "mensaje": mensaje, "coste": r.coste, "lote": lote}),
            );
            ej.acabar();
        });
        Ok(())
    }

    /// El encargo entero: un intento y, si la sesión ya no existe, otro con una nueva.
    fn correr(&self, ej: &Ejecucion, emitir: &Emisor, montaje: &Path, msg: &str, r: &mut Recogido) -> Salida {
        let (bin, pasos) = {
            let a = self.ajustes.lock().unwrap();
            (a.claude.clone(), a.pasos_claude.max(1) as usize)
        };
        let montador = self.puente.montador();
        let mut sesion = self.sesion(montaje);
        for intento in 0..2 {
            let s = self.lanzar(ej, emitir, &bin, &montador, montaje, &sesion, msg, pasos, r);
            match s {
                Salida::SinSesion if intento == 0 && !sesion.nueva && !ej.parado.load(Ordering::SeqCst) => {
                    sesion = self.sesion_nueva(montaje);
                    emitir("claude-texto", json!({"texto": NOTA_NUEVA}));
                    r.texto.push_str(NOTA_NUEVA);
                    r.texto.push('\n');
                }
                otra => return otra,
            }
        }
        Salida::SinSesion
    }

    #[allow(clippy::too_many_arguments)]
    fn lanzar(
        &self,
        ej: &Ejecucion,
        emitir: &Emisor,
        bin: &Path,
        montador: &Path,
        montaje: &Path,
        sesion: &Sesion,
        msg: &str,
        pasos: usize,
        r: &mut Recogido,
    ) -> Salida {
        let no_esta = || Salida::Fin {
            ok: false,
            mensaje: Some(format!("no encuentro claude en {}; ajústalo en Preferencias", bin.display())),
        };
        if !bin.is_file() {
            return no_esta();
        }
        let mut pid = ej.pid.lock().unwrap();
        if ej.parado.load(Ordering::SeqCst) {
            return Salida::Fin { ok: false, mensaje: Some("parado".into()) };
        }
        let mut orden = Command::new(bin);
        for k in ENTORNO_QUITADO {
            orden.env_remove(k);
        }
        let hijo = orden
            .args(argumentos(montador, sesion))
            .current_dir(montaje)
            .envs(entorno(montador, montaje, &ej.lote))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .process_group(0)
            .spawn();
        let mut hijo = match hijo {
            Ok(h) => h,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return no_esta(),
            Err(e) => return Salida::Fin { ok: false, mensaje: Some(format!("no se pudo lanzar {}: {e}", bin.display())) },
        };
        *pid = Some(hijo.id());
        drop(pid);

        let mut entrada = hijo.stdin.take().unwrap();
        let m = msg.to_string();
        std::thread::spawn(move || {
            let _ = entrada.write_all(m.as_bytes());
        });
        let mut salida_err = hijo.stderr.take().unwrap();
        let errores = std::thread::spawn(move || {
            let mut s = String::new();
            let _ = salida_err.read_to_string(&mut s);
            s
        });

        // MONTADOR_TRAZA_CLAUDE=1: el stream-json tal cual por stderr (para depurar)
        let traza = std::env::var_os("MONTADOR_TRAZA_CLAUDE").is_some();
        let mut lector = Lector::default();
        let mut fin = None;
        let mut tope = false;
        for linea in BufReader::new(hijo.stdout.take().unwrap()).lines() {
            let Ok(linea) = linea else { break };
            if traza {
                eprintln!("[claude] {linea}");
            }
            let eventos = lector.leer_linea(&linea);
            if lector.arrancado && sesion.nueva {
                self.nuevas.lock().unwrap().remove(&sesion.uuid);
            }
            if tope || ej.parado.load(Ordering::SeqCst) {
                continue;
            }
            if lector.pasos > pasos {
                tope = true;
                ej.senal(libc::SIGTERM);
                continue;
            }
            for e in eventos {
                match e {
                    Evento::Texto(t) => {
                        r.texto.push_str(&t);
                        emitir("claude-texto", json!({"texto": t}));
                    }
                    Evento::Empieza { orden } => emitir("claude-empieza", json!({"orden": orden})),
                    Evento::Accion { orden, resultado, datos } => {
                        let a = json!({"orden": orden, "resultado": resultado, "datos": datos});
                        r.acciones.push(a.clone());
                        emitir("claude-accion", a);
                    }
                    Evento::Fin { ok, mensaje, .. } => fin = Some((ok, mensaje)),
                }
            }
        }
        if tope {
            // si no muere con SIGTERM, a la fuerza
            let hasta = std::time::Instant::now() + ESPERA_TERM;
            while matches!(hijo.try_wait(), Ok(None)) && std::time::Instant::now() < hasta {
                std::thread::sleep(Duration::from_millis(20));
            }
            if matches!(hijo.try_wait(), Ok(None)) {
                ej.senal(libc::SIGKILL);
            }
        }
        let estado = hijo.wait();
        *ej.pid.lock().unwrap() = None;
        let err = errores.join().unwrap_or_default();
        r.coste = lector.coste.or(r.coste);
        r.respuesta = lector.respuesta.clone();

        if tope {
            return Salida::Fin {
                ok: false,
                mensaje: Some(format!(
                    "parado: se ha llegado al tope de {pasos} acciones por encargo (se cambia en Archivo › Pasos de Claude por encargo); lo ya \
                     hecho se puede deshacer"
                )),
            };
        }
        if ej.parado.load(Ordering::SeqCst) {
            return Salida::Fin { ok: false, mensaje: Some("parado".into()) };
        }
        if !sesion.nueva && (lector.sin_sesion || err.contains(SIN_SESION)) {
            return Salida::SinSesion;
        }
        match fin {
            Some((ok, mensaje)) => Salida::Fin { ok, mensaje },
            None => {
                let codigo = estado.ok().and_then(|e| e.code()).map(|c| c.to_string()).unwrap_or("señal".into());
                let ultimas: Vec<&str> = err.trim().lines().rev().take(3).collect();
                let detalle: Vec<&str> = ultimas.into_iter().rev().collect();
                Salida::Fin {
                    ok: false,
                    mensaje: Some(format!("claude acabó sin respuesta (código {codigo}) {}", detalle.join(" ")).trim().to_string()),
                }
            }
        }
    }

    /// Para el encargo en curso (si hay) y espera a que acabe. Lo ya aplicado queda aplicado. Bloquea.
    pub fn parar(&self) {
        let Some(ej) = self.en_curso.lock().unwrap().clone() else { return };
        ej.parado.store(true, Ordering::SeqCst);
        ej.senal(libc::SIGTERM);
        if !ej.esperar(ESPERA_TERM) {
            ej.senal(libc::SIGKILL);
            if !ej.esperar(Duration::from_secs(5)) {
                eprintln!("[claude] el encargo {} no acaba tras matarlo", ej.lote);
            }
        }
    }

    /// Deshace el último lote con `montador deshacer --json`. Devuelve lo que dice el CLI: `{"lote", "ficheros",
    /// "pisados"}` si se deshizo, o `{"errores", "necesita_forzar"}` si no (con `necesita_forzar`, la página
    /// pregunta y repite con `forzar`). Deja la nota «se deshizo el lote …» para el siguiente encargo.
    pub fn deshacer(&self, forzar: bool, lote: Option<String>) -> Result<Value, String> {
        self.pila("deshacer", forzar, lote)
    }

    /// Vuelve a poner lo último que se deshizo con `montador rehacer --json`; simétrico a `deshacer`: deja la nota «se
    /// rehízo el lote …» para el siguiente encargo y quita la marca de deshecho del historial.
    pub fn rehacer(&self, forzar: bool) -> Result<Value, String> {
        self.pila("rehacer", forzar, None)
    }

    fn pila(&self, orden: &str, forzar: bool, lote: Option<String>) -> Result<Value, String> {
        if self.en_curso.lock().unwrap().is_some() {
            return Err(EN_CURSO.to_string());
        }
        let rehaciendo = orden == "rehacer";
        let montaje = self.puente.proyecto().ok_or("no hay ningún proyecto abierto")?;
        let montador = self.puente.montador();
        let mut c = Command::new(montador.join("bin").join("montador"));
        c.args([orden, "--json", "--proyecto"]).arg(&montaje).env_remove("MONTADOR_LOTE")
            // el botón es quien puede forzar y quien sale del proyecto abierto: sin el encierro de Claude, aunque la app
            // se haya lanzado desde una terminal que lo tuviera
            .env_remove("MONTADOR_PROYECTO_FIJO")
            .env_remove("MONTADOR_SIN_FORZAR");
        if forzar {
            c.arg("--forzar");
        }
        if let Some(l) = &lote {
            c.args(["--lote", l]);
        }
        let salida = {
            let _propia = Propia::new(&self.puente.escrituras);
            c.output().map_err(|e| format!("no se pudo lanzar {}: {e}", montador.join("bin/montador").display()))?
        };
        let json: Option<Value> = serde_json::from_slice(&salida.stdout).ok();
        match (salida.status.code(), json) {
            (Some(0), Some(v)) => {
                let lote = v["lote"].as_str().unwrap_or("?").to_string();
                let verbo = if rehaciendo { "rehízo" } else { "deshizo" };
                let nota = match self.encargo_del_lote(&montaje, &lote) {
                    Some(e) => format!("se {verbo} el lote {lote} ({e})"),
                    None => format!("se {verbo} el lote {lote}"),
                };
                self.notas.lock().unwrap().entry(montaje.clone()).or_default().push(nota.clone());
                if rehaciendo {
                    self.marcar_rehecho(&montaje, &lote);
                } else {
                    self.marcar_deshecho(&montaje, &lote, forzar);
                }
                self.anotar(&montaje, json!({"rol": "app", "texto": nota, "acciones": [], "fecha": fecha(), "lote": lote}));
                Ok(v)
            }
            (Some(2), Some(mut v)) if v["errores"].is_array() => {
                let pisaria = !forzar
                    && v["errores"].as_array().unwrap().iter().any(|e| e.as_str().is_some_and(|s| s.contains("usa forzar")));
                v["necesita_forzar"] = json!(pisaria);
                Ok(v)
            }
            (codigo, _) => {
                let err = String::from_utf8_lossy(&salida.stderr).trim().to_string();
                Err(if err.is_empty() { format!("montador {orden} falló (código {codigo:?})") } else { err })
            }
        }
    }

    // --- historial -----------------------------------------------------------------------------------------------

    fn ruta_historial(montaje: &Path) -> PathBuf {
        montaje.join(".cache").join("claude").join("historial.json")
    }

    fn leer_historial(montaje: &Path) -> Vec<Value> {
        fs::read(Self::ruta_historial(montaje))
            .ok()
            .and_then(|b| serde_json::from_slice::<Vec<Value>>(&b).ok())
            .unwrap_or_default()
    }

    /// El historial del proyecto abierto: `[{rol, texto, acciones, fecha, …}]`.
    pub fn historial(&self) -> Value {
        let _g = self.historial.lock().unwrap();
        Value::Array(self.puente.proyecto().map(|m| Self::leer_historial(&m)).unwrap_or_default())
    }

    fn anotar(&self, montaje: &Path, entrada: Value) {
        let _g = self.historial.lock().unwrap();
        let mut h = Self::leer_historial(montaje);
        h.push(entrada);
        Self::escribir_historial(montaje, &h);
    }

    /// Escribe el historial entero (atómico). Quien llama tiene el cerrojo `historial`.
    fn escribir_historial(montaje: &Path, h: &[Value]) {
        let ruta = Self::ruta_historial(montaje);
        let r = (|| -> std::io::Result<()> {
            let carpeta = ruta.parent().unwrap();
            fs::create_dir_all(carpeta)?;
            let tmp = carpeta.join(format!(".historial.json.{}.tmp", std::process::id()));
            fs::write(&tmp, serde_json::to_vec_pretty(h).map_err(std::io::Error::other)?)?;
            fs::rename(&tmp, &ruta)
        })();
        if let Err(e) = r {
            eprintln!("[claude] no se pudo guardar el historial en {}: {e}", ruta.display());
        }
    }

    /// Marca `deshecho` la respuesta de Claude que hizo `lote` y, si se forzó (se pisaron cambios de después), también
    /// las posteriores con lote: sus cambios se fueron con él.
    fn marcar_deshecho(&self, montaje: &Path, lote: &str, forzar: bool) {
        let _g = self.historial.lock().unwrap();
        let mut h = Self::leer_historial(montaje);
        let Some(i) = h.iter().rposition(|e| e["rol"] == "claude" && e["lote"] == lote) else { return };
        for (j, e) in h.iter_mut().enumerate().skip(i) {
            if j == i || (forzar && e["rol"] == "claude" && e["lote"].is_string()) {
                e["deshecho"] = json!(true);
            }
        }
        Self::escribir_historial(montaje, &h);
    }

    /// Quita la marca `deshecho` de la respuesta de Claude que hizo `lote` (se rehízo).
    fn marcar_rehecho(&self, montaje: &Path, lote: &str) {
        let _g = self.historial.lock().unwrap();
        let mut h = Self::leer_historial(montaje);
        let Some(i) = h.iter().rposition(|e| e["rol"] == "claude" && e["lote"] == lote) else { return };
        h[i]["deshecho"] = json!(false);
        Self::escribir_historial(montaje, &h);
    }

    /// El texto del encargo que hizo `lote` (la entrada de Arturo de antes de la respuesta con ese lote).
    fn encargo_del_lote(&self, montaje: &Path, lote: &str) -> Option<String> {
        let _g = self.historial.lock().unwrap();
        let h = Self::leer_historial(montaje);
        let i = h.iter().rposition(|e| e["rol"] == "claude" && e["lote"] == lote)?;
        h[..i].iter().rev().find(|e| e["rol"] == "arturo").and_then(|e| e["texto"].as_str()).map(String::from)
    }
}

/// La entrada de Arturo en el historial: el texto y las fichas (el contexto visible) que llevaba el encargo.
fn entrada_usuario(texto: &str, fichas: &Value) -> Value {
    let fichas = if fichas.is_array() { fichas.clone() } else { json!([]) };
    json!({"rol": "arturo", "texto": texto, "acciones": [], "fichas": fichas, "fecha": fecha()})
}

fn ahora() -> (i64, u32) {
    let d = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    (d.as_secs() as i64, d.subsec_millis())
}

/// Año, mes y día de un número de días desde 1970-01-01 (calendario civil).
fn civil(dias: i64) -> (i64, u32, u32) {
    let z = dias + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    (yoe + era * 400 + i64::from(m <= 2), m, d)
}

/// La fecha de ahora en ISO 8601 (UTC).
pub fn fecha() -> String {
    let (s, _) = ahora();
    let (a, m, d) = civil(s.div_euclid(86_400));
    let r = s.rem_euclid(86_400);
    format!("{a:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z", r / 3600, r % 3600 / 60, r % 60)
}

/// Id de lote para un encargo: `claude-AAAAMMDD-HHMMSS-xxxx`.
fn id_lote() -> String {
    let (s, _) = ahora();
    let (a, m, d) = civil(s.div_euclid(86_400));
    let r = s.rem_euclid(86_400);
    let mut b = [0u8; 2];
    let _ = getrandom::fill(&mut b);
    format!("claude-{a:04}{m:02}{d:02}-{:02}{:02}{:02}-{:02x}{:02x}", r / 3600, r % 3600 / 60, r % 60, b[0], b[1])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn civil_de_fechas_conocidas() {
        assert_eq!(civil(0), (1970, 1, 1));
        assert_eq!(civil(20_453), (2025, 12, 31));
        assert_eq!(civil(11_016), (2000, 2, 29));
        assert!(id_lote().starts_with("claude-"));
        assert_eq!(fecha().len(), 20);
    }

    #[test]
    fn entrada_de_usuario_guarda_sus_fichas() {
        let f = json!([{"n": 1, "ref": "d1/A.mp4@10.0", "texto": "1 · Día 1 · A 0:12–0:15"}]);
        let e = entrada_usuario("acorta", &f);
        assert_eq!((e["rol"].as_str(), e["texto"].as_str()), (Some("arturo"), Some("acorta")));
        assert_eq!(e["fichas"], f);
        // sin fichas (o con algo que no es una lista) queda una lista vacía: el historial viejo y el nuevo se leen igual
        assert_eq!(entrada_usuario("x", &Value::Null)["fichas"], json!([]));
        assert_eq!(entrada_usuario("x", &json!({"a": 1}))["fichas"], json!([]));
    }

    #[test]
    fn mensaje_con_notas() {
        let m = mensaje("hazlo", &json!({"a": 1}), &["se deshizo el lote x (algo)".into()]);
        assert_eq!(m, "Nota: se deshizo el lote x (algo)\n<seleccion>{\"a\":1}</seleccion>\nEncargo: hazlo");
    }
}
