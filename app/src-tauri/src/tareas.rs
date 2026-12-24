//! Las tareas de fondo de la app: compilar la previa o la final y generar los proxies ligeros. Se lanza el CLI del
//! montador con `--progreso` (una línea JSON por evento en stdout; la última, `{"resultado": …}` o `{"error": …}`),
//! en baja prioridad (`nice` e `ionice`), con `cwd` = la carpeta `montaje/` y en su propio grupo de procesos.
//! No pasa por el motor `rpc`: este sigue libre mientras dura.
//!
//! - Una tarea a la vez (`YA_HAY`). Con una en curso, la previa y la final se encolan (hasta `MAX_COLA`) y arrancan solas,
//!   por orden, al acabar la anterior; los ligeros no se encolan.
//! - Cancelar manda TERM al grupo entero (el montador mata su ffmpeg y borra sus temporales) y, a los 3 s, KILL.
//! - Cambiar de proyecto o de montador, y cerrar, vacían la cola y cancelan la tarea (la app pregunta antes).
//! - Eventos a la página: `tarea-progreso` `{tipo, evento}`, `tarea-fin` `{tipo, ok, resultado | error, incompleta?}` y
//!   `tarea-cola` `{cola: [{id, tipo, texto}]}` cada vez que cambia la cola.

use std::collections::VecDeque;
use std::io::{BufRead, BufReader, Read};
use std::sync::mpsc;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Condvar, Mutex, OnceLock, Weak};
use std::time::{Duration, Instant};

use serde::Deserialize;
use serde_json::{json, Value};

use crate::claude::{Emisor, ENTORNO_QUITADO};
use crate::puente::Puente;

pub const YA_HAY: &str = "ya hay una tarea en curso";
/// Cuántas tareas caben en la cola (sin contar la que está en curso).
pub const MAX_COLA: usize = 8;
/// El error al intentar encolar con la cola llena.
pub const COLA_LLENA: &str = "la cola está llena (8 tareas)";
/// Lo que se espera a la sonda de `systemd-run` antes de darla por mala.
const SONDA_LIMITE: Duration = Duration::from_secs(3);
/// Tras SIGTERM, lo que se espera antes de SIGKILL.
const ESPERA_TERM: Duration = Duration::from_secs(3);

/// Los extras que admite `montador final --extras` (la lista cerrada). Es una copia de `EXTRAS` de `montador/montaje.py`:
/// un test (`extras_coinciden_con_montaje_py`) la compara con el fichero para que no se desfasen.
pub const EXTRAS: [&str; 7] = ["copia1080", "capitulos", "miniaturas", "movil", "previa", "mlt", "subtitulos"];
/// Los volúmenes de `montador final --volumen` (`VOLUMENES` de `montaje.py`).
pub const VOLUMENES: [&str; 3] = ["normal", "youtube", "tv"];
/// Los formatos de `montador final --formato` (`FORMATOS` de `montaje.py`).
pub const FORMATOS: [&str; 3] = ["horizontal", "vertical", "cuadrado"];
/// El orden en que el montador los hace (`ORDEN_EXTRAS` de `montaje.py`) y en que se nombran en la confirmación.
const ORDEN_EXTRAS: [&str; 7] = ["copia1080", "previa", "movil", "mlt", "capitulos", "subtitulos", "miniaturas"];

/// Lo que la página pide al exportar. Rust lo valida con listas cerradas (`validar_opciones`) antes de pintar nada.
#[derive(Debug, Clone, Deserialize)]
pub struct OpcionesExportar {
    pub perfil: String,
    pub alcance: String,
    pub segmento: Option<String>,
    pub desde: Option<f64>,
    pub hasta: Option<f64>,
    pub extras: Vec<String>,
    /// Sin él (una página de antes), como sale de la mezcla.
    #[serde(default)]
    pub volumen: Option<String>,
    /// Bits por color, 8 o 10 (`BITS` de `montaje.py`). Sin él, 8.
    #[serde(default)]
    pub bits: Option<u8>,
    /// La forma del cuadro. Sin ella, horizontal.
    #[serde(default)]
    pub formato: Option<String>,
}

/// ¿Es un id de segmento aceptable? `^[A-Za-z0-9_-]{1,64}$`.
fn id_valido(s: &str) -> bool {
    (1..=64).contains(&s.len()) && s.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

/// Valida las opciones contra listas cerradas. Lo que sale de aquí es seguro de pasar como argumentos al CLI.
pub fn validar_opciones(o: &OpcionesExportar) -> Result<(), String> {
    if !["4k", "1080", "sonido"].contains(&o.perfil.as_str()) {
        return Err(format!("perfil no válido: {}", o.perfil));
    }
    match o.alcance.as_str() {
        "todo" => {
            if o.segmento.is_some() || o.desde.is_some() || o.hasta.is_some() {
                return Err("«todo» no admite segmento ni tramo".into());
            }
        }
        "segmento" => {
            let Some(id) = o.segmento.as_deref() else { return Err("falta el segmento".into()) };
            if !id_valido(id) {
                return Err("id de segmento no válido".into());
            }
            if o.desde.is_some() || o.hasta.is_some() {
                return Err("un segmento no admite tramo".into());
            }
        }
        "tramo" => {
            if o.segmento.is_some() {
                return Err("un tramo no admite segmento".into());
            }
            match (o.desde, o.hasta) {
                // como el motor: un tramo dura al menos 1 s (con la misma holgura de redondeo)
                (Some(d), Some(h)) if d.is_finite() && h.is_finite() && d >= 0.0 && h - d >= 1.0 - 1e-9 => {}
                _ => return Err("tramo no válido: hace falta 0 ≤ desde y que dure al menos 1 s".into()),
            }
        }
        otro => return Err(format!("alcance no válido: {otro}")),
    }
    if let Some(v) = o.volumen.as_deref().filter(|v| !VOLUMENES.contains(v)) {
        return Err(format!("volumen no válido: {v}"));
    }
    if let Some(b) = o.bits.filter(|b| ![8, 10].contains(b)) {
        return Err(format!("bits no válidos: {b}"));
    }
    if let Some(f) = o.formato.as_deref().filter(|f| !FORMATOS.contains(f)) {
        return Err(format!("formato no válido: {f}"));
    }
    for (i, e) in o.extras.iter().enumerate() {
        if !EXTRAS.contains(&e.as_str()) {
            return Err(format!("extra no válido: {e}"));
        }
        if o.extras[..i].contains(e) {
            return Err(format!("extra repetido: {e}"));
        }
    }
    Ok(())
}

/// La memoria total en bytes según el texto de `/proc/meminfo`.
fn memoria_total(meminfo: &str) -> Option<u64> {
    let l = meminfo.lines().find(|l| l.starts_with("MemTotal:"))?;
    let kb: u64 = l.split_whitespace().nth(1)?.parse().ok()?;
    Some(kb * 1024)
}

/// El tope de memoria de un render: el 60 % de la RAM, solo si `systemd-run --user --scope` funciona de verdad en este
/// equipo (existe y consigue abrir el ámbito; sin bus de usuario falla). Se prueba una vez. `None`: se lanza sin tope.
pub fn tope_de_memoria() -> Option<u64> {
    static TOPE: OnceLock<Option<u64>> = OnceLock::new();
    *TOPE.get_or_init(|| {
        let tope = memoria_total(&std::fs::read_to_string("/proc/meminfo").ok()?)? / 100 * 60;
        let Ok(mut hijo) = Command::new("systemd-run")
            .args(["--user", "--scope", "-q", "-p", &format!("MemoryMax={tope}"), "-p", "MemorySwapMax=0", "-p", "OOMPolicy=continue", "true"])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
        else {
            return None;
        };
        // con un tiempo límite: un bus colgado no debe dejar la app esperando
        let limite = Instant::now() + SONDA_LIMITE;
        loop {
            match hijo.try_wait() {
                Ok(Some(s)) => return s.success().then_some(tope),
                Ok(None) if Instant::now() < limite => std::thread::sleep(Duration::from_millis(20)),
                _ => {
                    let _ = hijo.kill();
                    let _ = hijo.wait();
                    return None;
                }
            }
        }
    })
}

/// La línea de órdenes de una tarea (`previa`, `final` o `ligeros`): prioridad baja y el CLI del montador. Con tope de
/// memoria disponible (`tope_de_memoria`), la previa y la final van en un ámbito de systemd con `MemoryMax`.
pub fn orden_tarea(montador: &Path, tipo: &str, opciones: Option<&OpcionesExportar>) -> Option<Vec<String>> {
    // la sonda solo para las tareas que llevan tope
    let tope = if matches!(tipo, "previa" | "final") { tope_de_memoria() } else { None };
    orden_tarea_con(montador, tipo, opciones, tope)
}

/// `orden_tarea` con el tope de memoria (bytes) dado: `None` es la línea de hoy, sin `systemd-run`.
pub fn orden_tarea_con(
    montador: &Path,
    tipo: &str,
    opciones: Option<&OpcionesExportar>,
    tope: Option<u64>,
) -> Option<Vec<String>> {
    let mut args: Vec<String> = match tipo {
        "previa" => vec!["montar".into(), "--baja".into(), "--progreso".into()],
        "final" => vec!["final".into(), "--confirmado".into(), "--progreso".into()],
        "ligeros" => vec!["proxies".into(), "--ligeros".into(), "--progreso".into()],
        _ => return None,
    };
    if let (Some(o), "final") = (opciones, tipo) {
        // tras `final --confirmado` y antes de `--progreso`
        let mut nuevas: Vec<String> = vec!["--perfil".into(), o.perfil.clone()];
        match o.alcance.as_str() {
            // `--opción=valor`: un valor que empiece por «-» no puede pasar por otra opción
            "segmento" => nuevas.push(format!("--segmento={}", o.segmento.as_deref().unwrap_or_default())),
            "tramo" => {
                nuevas.push(format!("--desde={}", sin_cero_negativo(o.desde.unwrap_or_default())));
                nuevas.push(format!("--hasta={}", sin_cero_negativo(o.hasta.unwrap_or_default())));
            }
            _ => {}
        }
        // siempre explícito, aunque esté vacío: `--extras ""` es «ninguno»; sin él el CLI pondría los de por defecto
        nuevas.extend(["--extras".into(), o.extras.join(",")]);
        if let Some(v) = volumen_pedido(o) {
            nuevas.extend(["--volumen".into(), v.into()]);
        }
        if diez_bits(o) {
            nuevas.extend(["--bits".into(), "10".into()]);
        }
        if let Some(f) = formato_pedido(o) {
            nuevas.extend(["--formato".into(), f.into()]);
        }
        let pos = args.len() - 1;
        args.splice(pos..pos, nuevas);
    }
    let mut o: Vec<String> = Vec::new();
    if let (Some(t), "previa" | "final") = (tope, tipo) {
        o.extend(
            ["systemd-run", "--user", "--scope", "-q", "-p"].iter().map(|s| s.to_string()),
        );
        o.push(format!("MemoryMax={t}"));
        // OOMPolicy=continue: si el kernel mata a ffmpeg, systemd no para el ámbito con TERM (carrera con el JSON de error)
        o.extend(["-p", "MemorySwapMax=0", "-p", "OOMPolicy=continue"].iter().map(|s| s.to_string()));
    }
    o.extend(["nice", "-n", "10", "ionice", "-c", "3"].iter().map(|s| s.to_string()));
    o.push(montador.join("bin").join("montador").to_string_lossy().into_owned());
    o.extend(args);
    Some(o)
}

/// El mensaje cuando el render muere por el tope de memoria.
pub const SIN_MEMORIA: &str = "La exportación se ha quedado sin memoria; prueba con 1080p o cierra otras aplicaciones";

/// `-0.0` pasa a `0.0` (si no, se escribiría «-0»).
fn sin_cero_negativo(x: f64) -> f64 {
    if x == 0.0 { 0.0 } else { x }
}

/// ¿Murió el render por falta de memoria? Solo con señales fiables: el propio proceso salió con 137 o por SIGKILL, o el
/// montador marcó su error con `"sin_memoria": true` (su ffmpeg murió por SIGKILL, lo normal cuando el ámbito de
/// systemd mata solo al hijo). Nada de buscar texto suelto en el log.
pub fn murio_sin_memoria(codigo: Option<i32>, senal: Option<i32>, marca_sin_memoria: bool) -> bool {
    codigo == Some(137) || senal == Some(libc::SIGKILL) || marca_sin_memoria
}

/// El volumen al que hay que llevar la final, si no es el de la mezcla.
fn volumen_pedido(o: &OpcionesExportar) -> Option<&str> {
    o.volumen.as_deref().filter(|v| *v != "normal")
}

/// La forma del cuadro, si no es la horizontal. El sonido solo no tiene.
fn formato_pedido(o: &OpcionesExportar) -> Option<&str> {
    o.formato.as_deref().filter(|f| *f != "horizontal" && o.perfil != "sonido")
}

/// ¿Con 10 bits por color? El sonido solo no tiene color.
fn diez_bits(o: &OpcionesExportar) -> bool {
    o.bits == Some(10) && o.perfil != "sonido"
}

fn nombre_volumen(v: &str) -> &str {
    match v {
        "youtube" => "volumen para YouTube",
        "tv" => "volumen para televisión",
        otro => otro,
    }
}

fn nombre_perfil(p: &str) -> &str {
    match p {
        "4k" => "4K",
        "sonido" => "del sonido",
        _ => "1080p",
    }
}

fn nombre_extra(e: &str) -> &str {
    match e {
        "copia1080" => "copia 1080p",
        "capitulos" => "capítulos",
        "miniaturas" => "miniaturas",
        "movil" => "versión de móvil",
        "previa" => "previsualización 540p",
        "mlt" => "proyecto de Shotcut",
        "subtitulos" => "subtítulos",
        otro => otro,
    }
}

/// `m:ss` de unos segundos; con décimas («1:30,1») solo si la parte fraccionaria no es 0.
fn minutos_segundos(s: f64) -> String {
    let d = (s.max(0.0) * 10.0).round() as u64;
    let (t, dec) = (d / 10, d % 10);
    let base = format!("{}:{:02}", t / 60, t % 60);
    if dec == 0 { base } else { format!("{base},{dec}") }
}

/// El texto del diálogo nativo que pide confirmar la versión final. `aviso_previa` (que dice la página) solo añade
/// una frase: no cambia que el diálogo se muestre siempre. Con `opciones` nombra el perfil, el alcance y los extras
/// (que se suponen ya validados); sin ellas, la final de siempre.
pub fn texto_confirmacion_final(titulo: &str, aviso_previa: bool, opciones: Option<&OpcionesExportar>) -> String {
    let mut t = match opciones {
        None => format!(
            "Vas a renderizar la versión final (1080p, previsualización 540p, móvil y Shotcut) en Montajes/{titulo}/. Tarda bastante. ¿Seguro?"
        ),
        Some(o) => {
            let sonido = o.perfil == "sonido";
            let alcance = match o.alcance.as_str() {
                "segmento" => format!("el segmento «{}»", o.segmento.as_deref().unwrap_or("")),
                "tramo" => format!(
                    "el tramo {}–{}",
                    minutos_segundos(o.desde.unwrap_or_default()),
                    minutos_segundos(o.hasta.unwrap_or_default())
                ),
                _ => "todo el montaje".to_string(),
            };
            let nombres: Vec<&str> = (diez_bits(o).then_some("10 bits por color").into_iter())
                .chain(volumen_pedido(o).map(nombre_volumen))
                .chain(ORDEN_EXTRAS.iter().filter(|e| o.extras.iter().any(|x| x == *e)).map(|e| nombre_extra(e)))
                .collect();
            let con = match nombres.as_slice() {
                [] => String::new(),
                [uno] => format!(", con {uno}"),
                [resto @ .., ultimo] => format!(", con {} y {ultimo}", resto.join(", ")),
            };
            // «de el segmento» se contrae
            let que = if sonido {
                format!("solo el sonido de {alcance}").replacen("de el ", "del ", 1)
            } else {
                format!("en {}{} {alcance}", nombre_perfil(&o.perfil), formato_pedido(o).map(|f| format!(" {f}")).unwrap_or_default())
            };
            let tarda = if sonido { "Tarda poco si ya has hecho la previa." } else { "Tarda bastante." };
            format!("Vas a exportar {que}{con}, en Montajes/{titulo}/. {tarda} ¿Seguro?")
        }
    };
    if aviso_previa {
        t.push_str(" No has visto una previa con los últimos cambios.");
    }
    t
}

/// Cómo se nombra una tarea en la cola: «Previa 540p», «Versión final» o, con opciones, «Exportación 4K · segmento
/// «dia1» · miniaturas» (perfil, alcance y extras en el orden en que el montador los hace). Las opciones se suponen validadas.
pub fn texto_de_tarea(tipo: &str, opciones: Option<&OpcionesExportar>) -> String {
    match (tipo, opciones) {
        ("previa", _) => "Previa 540p".to_string(),
        ("final", Some(o)) => {
            let mut partes = vec![
                format!("Exportación {}", nombre_perfil(&o.perfil)),
                match o.alcance.as_str() {
                    "segmento" => format!("segmento «{}»", o.segmento.as_deref().unwrap_or("")),
                    "tramo" => format!(
                        "tramo {}–{}",
                        minutos_segundos(o.desde.unwrap_or_default()),
                        minutos_segundos(o.hasta.unwrap_or_default())
                    ),
                    _ => "todo el montaje".to_string(),
                },
            ];
            partes.extend(formato_pedido(o).map(|f| f.to_string()));
            partes.extend(diez_bits(o).then(|| "10 bits".to_string()));
            partes.extend(volumen_pedido(o).map(|v| nombre_volumen(v).to_string()));
            partes.extend(ORDEN_EXTRAS.iter().filter(|e| o.extras.iter().any(|x| x == *e)).map(|e| nombre_extra(e).to_string()));
            partes.join(" · ")
        }
        ("final", None) => "Versión final".to_string(),
        (otro, _) => otro.to_string(),
    }
}

/// La frase que se añade al diálogo de la final cuando va a esperar a `delante` tareas (la en curso y las de la cola).
pub fn aviso_de_cola(delante: usize) -> String {
    if delante == 1 {
        "Se compilará cuando acabe la tarea de delante.".to_string()
    } else {
        format!("Se compilará cuando acaben las {delante} tareas de delante.")
    }
}

/// El título del proyecto (`titulo` de `<montaje>/proyecto.json`): la carpeta de la final es `Montajes/<titulo>/`. Si no se
/// puede leer, el nombre de la carpeta del proyecto (la del montaje, o su padre si se llama `montaje`).
pub fn titulo_del_proyecto(montaje: &Path) -> String {
    let leido = std::fs::read(montaje.join("proyecto.json"))
        .ok()
        .and_then(|b| serde_json::from_slice::<Value>(&b).ok())
        .and_then(|v| v["titulo"].as_str().map(str::to_string))
        .filter(|t| !t.is_empty());
    leido.unwrap_or_else(|| {
        let n = if montaje.file_name().is_some_and(|n| n == "montaje") { montaje.parent().unwrap_or(montaje) } else { montaje };
        n.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| montaje.display().to_string())
    })
}

/// La carpeta de Montajes: `$MONTADOR_MONTAJES` si está definida y no vacía; si no, `~/Vídeos/Montajes`.
pub fn carpeta_montajes() -> PathBuf {
    match std::env::var_os("MONTADOR_MONTAJES").filter(|v| !v.is_empty()) {
        Some(v) => PathBuf::from(v),
        None => dirs::home_dir().unwrap_or_default().join("Vídeos").join("Montajes"),
    }
}

/// `ruta` resuelta (sin `..` ni enlaces) si existe y está dentro del proyecto abierto o de la carpeta de Montajes.
pub fn ruta_permitida(montaje: &Path, montajes: &Path, ruta: &Path) -> Option<PathBuf> {
    let r = ruta.canonicalize().ok()?;
    // solo carpetas: un fichero (un .desktop, un script) lo ejecutaría o abriría xdg-open
    if !r.is_dir() {
        return None;
    }
    [montaje, montajes].iter().filter_map(|b| b.canonicalize().ok()).any(|b| r.starts_with(&b)).then_some(r)
}

/// ¿Es la línea final? Un objeto cuya única clave es `resultado`, o con `error` y, a lo sumo, `incompleta`.
fn es_final(v: &Value) -> bool {
    let Some(o) = v.as_object() else { return false };
    (o.len() == 1 && o.contains_key("resultado"))
        || (o.contains_key("error") && o.keys().all(|k| k == "error" || k == "incompleta" || k == "sin_memoria"))
}

/// Una tarea en marcha.
struct Ejecucion {
    tipo: String,
    /// Grupo de procesos mientras vive.
    pid: Mutex<Option<u32>>,
    parado: AtomicBool,
    hecho: Mutex<bool>,
    cv: Condvar,
    /// `tarea-fin` ya emitido: a efectos de «una a la vez» la tarea ya no cuenta.
    emitido: AtomicBool,
}

impl Ejecucion {
    fn senal(&self, s: i32) {
        if let Some(pid) = *self.pid.lock().unwrap() {
            // el grupo entero: el montador, su ffmpeg y lo que haya lanzado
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

/// Una tarea esperando turno. `texto` es lo que ve la página (`texto_de_tarea`).
pub struct Encolada {
    pub id: u64,
    pub tipo: String,
    pub opciones: Option<OpcionesExportar>,
    pub texto: String,
    /// El proyecto en el que se encoló: si al llegar su turno es otro, se descarta (nunca se lanza en un proyecto ajeno).
    pub proyecto: Option<PathBuf>,
}

fn cola_en_json(cola: &VecDeque<Encolada>) -> Value {
    json!({"cola": cola.iter().map(|e| json!({"id": e.id, "tipo": e.tipo, "texto": e.texto})).collect::<Vec<_>>()})
}

pub struct Tareas {
    puente: Arc<Puente>,
    en_curso: Mutex<Option<Arc<Ejecucion>>>,
    /// Las que esperan, por orden de llegada.
    cola: Mutex<VecDeque<Encolada>>,
    siguiente_id: AtomicU64,
    /// Generación del puente en la que se paró la cola (cambio de proyecto o de montador, o cierre en marcha): mientras
    /// siga siendo la actual no se encola ni arranca nada. Al cambiar de verdad la generación sube y se levanta sola.
    parada: Mutex<Option<u64>>,
    /// El último emisor que se usó: la cola avisa de sus cambios (también los de `al_cambiar`, que no traen emisor).
    emisor: Mutex<Option<Emisor>>,
    /// Los eventos salen de uno en uno: el progreso de una tarea nueva espera a que acabe de emitirse el fin de la anterior.
    emision: Mutex<()>,
}

impl Tareas {
    /// Se apunta en el puente para cancelar al cambiar de proyecto o de montador y al cerrar.
    pub fn new(puente: Arc<Puente>) -> Arc<Tareas> {
        let t = Arc::new(Tareas {
            puente: puente.clone(),
            en_curso: Mutex::new(None),
            cola: Mutex::new(VecDeque::new()),
            siguiente_id: AtomicU64::new(1),
            parada: Mutex::new(None),
            emisor: Mutex::new(None),
            emision: Mutex::new(()),
        });
        let debil: Weak<Tareas> = Arc::downgrade(&t);
        puente.al_cambiar(Box::new(move || {
            if let Some(t) = debil.upgrade() {
                // primero la cola: si no, al caer la en curso arrancaría la siguiente en el proyecto que se deja
                t.parar_cola();
                t.cancelar();
            }
        }));
        t
    }

    /// El tipo de la tarea en curso, si hay una.
    pub fn en_curso(&self) -> Option<String> {
        self.en_curso.lock().unwrap().as_ref().filter(|e| !e.emitido.load(Ordering::SeqCst)).map(|e| e.tipo.clone())
    }

    /// Como `iniciar`, pero la final solo se lanza si `confirmar(texto)` dice que sí (el diálogo nativo de la app): ningún
    /// script de la página puede saltárselo. La previa y los ligeros no preguntan. Bloquea mientras dura la pregunta.
    /// Con otra tarea en curso, la previa y la final no dan error: se encolan (`MAX_COLA` como mucho) y arrancan solas.
    pub fn iniciar_confirmado(
        self: &Arc<Self>,
        emitir: Emisor,
        tipo: &str,
        titulo: &str,
        aviso_previa: bool,
        opciones: Option<&OpcionesExportar>,
        confirmar: &dyn Fn(&str) -> bool,
    ) -> Result<(), String> {
        // opciones inválidas (o en una tarea que no las admite): error sin diálogo
        if let Some(o) = opciones {
            if tipo != "final" {
                return Err("solo la versión final admite opciones".to_string());
            }
            validar_opciones(o)?;
        }
        // los ligeros no cuentan como tarea en curso para la página: detrás de ellos nada se encola (ni se pregunta)
        if tipo != "ligeros" && self.en_curso().as_deref() == Some("ligeros") {
            return Err(YA_HAY.to_string());
        }
        if tipo == "final" {
            // OJO: `delante` se calcula antes del diálogo, que puede quedarse abierto mucho rato: el texto puede quedar
            // desfasado y la cola llenarse mientras tanto (`encolar` lo vuelve a comprobar y da `COLA_LLENA`).
            let delante = self.delante();
            // con la cola llena no se pregunta nada que luego no se pueda cumplir
            if delante > 0 && self.cola.lock().unwrap().len() >= MAX_COLA {
                return Err(COLA_LLENA.to_string());
            }
            let mut texto = texto_confirmacion_final(titulo, aviso_previa, opciones);
            if delante > 0 {
                texto.push(' ');
                texto.push_str(&aviso_de_cola(delante));
            }
            if !confirmar(&texto) {
                return Err("la versión final no se ha confirmado".to_string());
            }
        }
        if tipo == "ligeros" {
            return self.iniciar(emitir, tipo, opciones);
        }
        *self.emisor.lock().unwrap() = Some(emitir.clone());
        // Con algo delante, a la cola. Si la en curso acaba justo ahora, `arrancar_siguiente` la recoge.
        {
            // con la cola cogida: nadie se cuela entre mirar que no hay nada y lanzar
            let cola = self.cola.lock().unwrap();
            if cola.is_empty() && self.en_curso().is_none() && !self.parada_activa() {
                match self.iniciar(emitir.clone(), tipo, opciones) {
                    Err(e) if e == YA_HAY => {}
                    r => return r,
                }
            }
        }
        self.encolar(emitir, tipo, opciones)
    }

    /// Cuántas tareas hay por delante de una que llegue ahora: la en curso y las de la cola.
    fn delante(&self) -> usize {
        usize::from(self.en_curso().is_some()) + self.cola.lock().unwrap().len()
    }

    /// ¿Está la cola parada por un cambio de proyecto o de montador (o un cierre) que aún no ha terminado?
    fn parada_activa(&self) -> bool {
        *self.parada.lock().unwrap() == Some(self.puente.generacion())
    }

    /// Para la cola y la vacía: lo primero de un cambio, antes de cancelar la tarea en curso. Hasta que el puente cambie
    /// de generación, `encolar` rechaza y `arrancar_siguiente` no lanza nada.
    pub fn parar_cola(&self) {
        *self.parada.lock().unwrap() = Some(self.puente.generacion());
        self.vaciar_cola();
    }

    fn encolar(self: &Arc<Self>, emitir: Emisor, tipo: &str, opciones: Option<&OpcionesExportar>) -> Result<(), String> {
        if tipo != "previa" && tipo != "final" {
            return Err(YA_HAY.to_string());
        }
        {
            let mut cola = self.cola.lock().unwrap();
            if self.parada_activa() {
                return Err("se está cambiando de proyecto".to_string());
            }
            // el diálogo de la final pudo tardar y haber arrancado unos ligeros entretanto
            if self.en_curso().as_deref() == Some("ligeros") {
                return Err(YA_HAY.to_string());
            }
            // una previa ya esperando vale para la que llega: no se duplica
            if tipo == "previa" && cola.iter().any(|e| e.tipo == "previa") {
                return Ok(());
            }
            if cola.len() >= MAX_COLA {
                return Err(COLA_LLENA.to_string());
            }
            cola.push_back(Encolada {
                id: self.siguiente_id.fetch_add(1, Ordering::SeqCst),
                tipo: tipo.to_string(),
                opciones: opciones.cloned(),
                texto: texto_de_tarea(tipo, opciones),
                proyecto: self.puente.proyecto(),
            });
            self.emitir_cola(&cola, &emitir);
        }
        // si la en curso acabó entre medias, nadie más va a arrancar esta
        self.arrancar_siguiente(&emitir);
        Ok(())
    }

    /// La cola como la ve la página: `[{id, tipo, texto}]`.
    pub fn cola(&self) -> Vec<Value> {
        cola_en_json(&self.cola.lock().unwrap())["cola"].as_array().cloned().unwrap_or_default()
    }

    /// Quita una tarea de la cola. `false` si ya no estaba (arrancó, o se quitó antes).
    pub fn quitar_de_cola(&self, id: u64) -> bool {
        let mut cola = self.cola.lock().unwrap();
        let n = cola.len();
        cola.retain(|e| e.id != id);
        let quitada = cola.len() != n;
        if quitada {
            self.avisar_cola_guardado(&cola);
        }
        quitada
    }

    /// Vacía la cola (no toca la tarea en curso): antes de cancelar por un cambio de proyecto o al cerrar.
    pub fn vaciar_cola(&self) {
        let mut cola = self.cola.lock().unwrap();
        if !cola.is_empty() {
            cola.clear();
            self.avisar_cola_guardado(&cola);
        }
    }

    /// Emite `tarea-cola` con la cola tal como está. Orden de cerrojos: primero la cola y luego la emisión.
    fn emitir_cola(&self, cola: &VecDeque<Encolada>, emitir: &Emisor) {
        let _g = self.emision.lock().unwrap();
        emitir("tarea-cola", cola_en_json(cola));
    }

    fn avisar_cola_guardado(&self, cola: &VecDeque<Encolada>) {
        let emisor = self.emisor.lock().unwrap().clone();
        if let Some(e) = emisor {
            self.emitir_cola(cola, &e);
        }
    }

    /// Si no hay tarea en curso, lanza la primera de la cola (descartando antes las de otro proyecto). Si no se puede
    /// lanzar, emite su `tarea-fin` con el error y prueba la siguiente. Todo con la cola cogida: ni `vaciar_cola` ni otro
    /// `arrancar_siguiente` se meten a medias, así que no hace falta devolver nada al frente por la espalda.
    fn arrancar_siguiente(self: &Arc<Self>, emitir: &Emisor) {
        let mut cola = self.cola.lock().unwrap();
        loop {
            if self.parada_activa() || self.en_curso().is_some() {
                return;
            }
            let proyecto = self.puente.proyecto();
            let antes = cola.len();
            cola.retain(|e| e.proyecto == proyecto);
            if cola.len() != antes {
                self.emitir_cola(&cola, emitir);
            }
            let Some(e) = cola.pop_front() else { return };
            // la cola sin la que arranca, antes de lanzarla
            self.emitir_cola(&cola, emitir);
            match self.iniciar(emitir.clone(), &e.tipo, e.opciones.as_ref()) {
                Ok(()) => return,
                // alguien lanzó otra directa (los ligeros) entre medias: vuelve a su sitio y arrancará al acabar esa
                Err(m) if m == YA_HAY => {
                    cola.push_front(e);
                    self.emitir_cola(&cola, emitir);
                    return;
                }
                Err(m) => {
                    let _g = self.emision.lock().unwrap();
                    emitir("tarea-fin", json!({"tipo": e.tipo, "ok": false, "error": m}));
                }
            }
        }
    }

    /// Lanza la tarea y vuelve enseguida; lo demás llega por eventos. Error si ya hay una o no se puede lanzar.
    pub fn iniciar(
        self: &Arc<Self>,
        emitir: Emisor,
        tipo: &str,
        opciones: Option<&OpcionesExportar>,
    ) -> Result<(), String> {
        if let Some(o) = opciones {
            validar_opciones(o)?;
        }
        let montaje = self.puente.proyecto().ok_or("no hay ningún proyecto abierto")?;
        let orden = orden_tarea(&self.puente.montador(), tipo, opciones).ok_or_else(|| format!("tarea desconocida: {tipo}"))?;
        let mut en_curso = self.en_curso.lock().unwrap();
        if en_curso.as_ref().is_some_and(|e| !e.emitido.load(Ordering::SeqCst)) {
            return Err(YA_HAY.to_string());
        }
        let ej = Arc::new(Ejecucion {
            tipo: tipo.to_string(),
            pid: Mutex::new(None),
            parado: AtomicBool::new(false),
            hecho: Mutex::new(false),
            cv: Condvar::new(),
            emitido: AtomicBool::new(false),
        });
        *en_curso = Some(ej.clone());
        let (tx, rx) = mpsc::channel::<Result<(), String>>();
        let yo = self.clone();
        let ej2 = ej.clone();
        // Se lanza desde el hilo lector, que vive lo que la tarea: PR_SET_PDEATHSIG avisa cuando muere el
        // *hilo* que lanzó, no el proceso.
        std::thread::spawn(move || {
            let ej = ej2;
            let mut cmd = Command::new(&orden[0]);
            for k in ENTORNO_QUITADO {
                cmd.env_remove(k);
            }
            cmd.args(&orden[1..])
                .current_dir(&montaje)
                .stdin(Stdio::null())
                .stdout(Stdio::piped())
                .stderr(Stdio::piped())
                .process_group(0);
            // Si la app muere (también con SIGKILL), la tarea recibe TERM: el montador limpia y sale. Sobrevive al
            // exec de nice, ionice y el montador.
            unsafe {
                cmd.pre_exec(|| {
                    libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM as libc::c_ulong, 0, 0, 0);
                    Ok(())
                });
            }
            let mut hijo = match cmd.spawn() {
                Ok(h) => h,
                Err(e) => {
                    {
                        // primero se libera y luego se avisa: quien llama puede probar enseguida con otra
                        let mut en_curso = yo.en_curso.lock().unwrap();
                        if en_curso.as_ref().is_some_and(|x| Arc::ptr_eq(x, &ej)) {
                            *en_curso = None;
                        }
                    }
                    let _ = tx.send(Err(format!("no se pudo lanzar {}: {e}", orden.join(" "))));
                    return;
                }
            };
            *ej.pid.lock().unwrap() = Some(hijo.id());
            let _ = tx.send(Ok(()));
            let mut err = hijo.stderr.take().unwrap();
            let errores = std::thread::spawn(move || {
                let mut s = String::new();
                let _ = err.read_to_string(&mut s);
                s
            });
            let salida = hijo.stdout.take().unwrap();
            let mut fin: Option<Value> = None;
            let mut lector = BufReader::new(salida);
            let mut bruto = Vec::new();
            loop {
                bruto.clear();
                // por bytes: una línea que no es UTF-8 se salta, no corta la tubería (SIGPIPE al montador)
                match lector.read_until(b'\n', &mut bruto) {
                    Ok(0) | Err(_) => break,
                    Ok(_) => {}
                }
                let Ok(v) = serde_json::from_slice::<Value>(&bruto) else { continue };
                if es_final(&v) {
                    fin = Some(v);
                } else if v.is_object() {
                    let _g = yo.emision.lock().unwrap();
                    emitir("tarea-progreso", json!({"tipo": ej.tipo, "evento": v}));
                }
            }
            let estado = hijo.wait();
            *ej.pid.lock().unwrap() = None;
            let err = errores.join().unwrap_or_default();
            let (codigo, senal) = match &estado {
                Ok(e) => (e.code(), std::os::unix::process::ExitStatusExt::signal(e)),
                Err(_) => (None, None),
            };
            let carga = if ej.parado.load(Ordering::SeqCst) {
                json!({"tipo": ej.tipo, "ok": false, "error": "cancelado"})
            } else if !matches!(&fin, Some(v) if v.get("resultado").is_some())
                && murio_sin_memoria(
                    codigo,
                    senal,
                    fin.as_ref().is_some_and(|v| v.get("sin_memoria").and_then(Value::as_bool) == Some(true)),
                )
            {
                json!({"tipo": ej.tipo, "ok": false, "error": SIN_MEMORIA})
            } else {
                match fin {
                    Some(v) if v.get("error").is_some() => {
                        let mut c = json!({"tipo": ej.tipo, "ok": false, "error": v["error"]});
                        if let Some(i) = v.get("incompleta").filter(|i| !i.is_null()) {
                            c["incompleta"] = i.clone();
                        }
                        c
                    }
                    Some(v) => json!({"tipo": ej.tipo, "ok": true, "resultado": v["resultado"]}),
                    None => {
                        let codigo =
                            estado.ok().and_then(|e| e.code()).map(|c| c.to_string()).unwrap_or("señal".into());
                        let ultimas: Vec<&str> = err.trim().lines().rev().take(3).collect();
                        let detalle: Vec<&str> = ultimas.into_iter().rev().collect();
                        let e = format!("el montador acabó sin respuesta (código {codigo}) {}", detalle.join(" "));
                        json!({"tipo": ej.tipo, "ok": false, "error": e.trim()})
                    }
                }
            };
            // primero el fin y luego se libera: una tarea nueva no emite antes del fin de la anterior
            {
                let _g = yo.emision.lock().unwrap();
                // desde aquí se puede lanzar otra (la página lo hará al recibir el fin); su progreso espera al cerrojo
                ej.emitido.store(true, Ordering::SeqCst);
                emitir("tarea-fin", carga);
            }
            {
                let mut en_curso = yo.en_curso.lock().unwrap();
                if en_curso.as_ref().is_some_and(|e| Arc::ptr_eq(e, &ej)) {
                    *en_curso = None;
                }
            }
            // la siguiente de la cola, si la hay, antes de soltar a `cancelar`: un cambio de proyecto ya paró la cola
            // y no arranca nada; una cancelación suelta sí deja arrancar la siguiente
            yo.arrancar_siguiente(&emitir);
            ej.acabar();
        });
        drop(en_curso);
        rx.recv().unwrap_or_else(|_| Err("no se pudo lanzar la tarea".into()))
    }

    /// Cancela la tarea en curso (si hay) y espera a que acabe: TERM al grupo y, a los 3 s, KILL. Bloquea.
    pub fn cancelar(&self) {
        let Some(ej) = self.en_curso.lock().unwrap().clone() else { return };
        ej.parado.store(true, Ordering::SeqCst);
        ej.senal(libc::SIGTERM);
        if !ej.esperar(ESPERA_TERM) {
            ej.senal(libc::SIGKILL);
            if !ej.esperar(Duration::from_secs(5)) {
                eprintln!("[tareas] la tarea {} no acaba tras matarla", ej.tipo);
            }
        }
    }
}
