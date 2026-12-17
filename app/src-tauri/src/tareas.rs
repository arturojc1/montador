//! Las tareas de fondo de la app: compilar la previa o la final y generar los proxies ligeros. Se lanza el CLI del
//! montador con `--progreso` (una línea JSON por evento en stdout; la última, `{"resultado": …}` o `{"error": …}`),
//! en baja prioridad (`nice` e `ionice`), con `cwd` = la carpeta `montaje/` y en su propio grupo de procesos.
//! No pasa por el motor `rpc`: este sigue libre mientras dura.
//!
//! - Una tarea a la vez (`YA_HAY`).
//! - Cancelar manda TERM al grupo entero (el montador mata su ffmpeg y borra sus temporales) y, a los 3 s, KILL.
//! - Cambiar de proyecto o de montador, y cerrar, cancelan la tarea (la app pregunta antes).
//! - Eventos a la página: `tarea-progreso` `{tipo, evento}` y `tarea-fin` `{tipo, ok, resultado | error, incompleta?}`.

use std::io::{BufRead, BufReader, Read};
use std::sync::mpsc;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex, Weak};
use std::time::Duration;

use serde_json::{json, Value};

use crate::claude::{Emisor, ENTORNO_QUITADO};
use crate::puente::Puente;

pub const YA_HAY: &str = "ya hay una tarea en curso";
/// Tras SIGTERM, lo que se espera antes de SIGKILL.
const ESPERA_TERM: Duration = Duration::from_secs(3);

/// La línea de órdenes de una tarea (`previa`, `final` o `ligeros`): prioridad baja y el CLI del montador.
pub fn orden_tarea(montador: &Path, tipo: &str) -> Option<Vec<String>> {
    let args: [&str; 3] = match tipo {
        "previa" => ["montar", "--baja", "--progreso"],
        "final" => ["final", "--confirmado", "--progreso"],
        "ligeros" => ["proxies", "--ligeros", "--progreso"],
        _ => return None,
    };
    let mut o: Vec<String> = ["nice", "-n", "10", "ionice", "-c", "3"].iter().map(|s| s.to_string()).collect();
    o.push(montador.join("bin").join("montador").to_string_lossy().into_owned());
    o.extend(args.iter().map(|s| s.to_string()));
    Some(o)
}

/// El texto del diálogo nativo que pide confirmar la versión final. `aviso_previa` (que dice la página) solo añade
/// una frase: no cambia que el diálogo se muestre siempre.
pub fn texto_confirmacion_final(titulo: &str, aviso_previa: bool) -> String {
    let mut t = format!(
        "Vas a renderizar la versión final (1080p, móvil y Shotcut) en Montajes/{titulo}/. Tarda bastante. ¿Seguro?"
    );
    if aviso_previa {
        t.push_str(" No has visto una previa con los últimos cambios.");
    }
    t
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
        || (o.contains_key("error") && o.keys().all(|k| k == "error" || k == "incompleta"))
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

pub struct Tareas {
    puente: Arc<Puente>,
    en_curso: Mutex<Option<Arc<Ejecucion>>>,
    /// Los eventos salen de uno en uno: el progreso de una tarea nueva espera a que acabe de emitirse el fin de la anterior.
    emision: Mutex<()>,
}

impl Tareas {
    /// Se apunta en el puente para cancelar al cambiar de proyecto o de montador y al cerrar.
    pub fn new(puente: Arc<Puente>) -> Arc<Tareas> {
        let t = Arc::new(Tareas { puente: puente.clone(), en_curso: Mutex::new(None), emision: Mutex::new(()) });
        let debil: Weak<Tareas> = Arc::downgrade(&t);
        puente.al_cambiar(Box::new(move || {
            if let Some(t) = debil.upgrade() {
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
    pub fn iniciar_confirmado(
        self: &Arc<Self>,
        emitir: Emisor,
        tipo: &str,
        titulo: &str,
        aviso_previa: bool,
        confirmar: &dyn Fn(&str) -> bool,
    ) -> Result<(), String> {
        if tipo == "final" {
            if self.en_curso().is_some() {
                return Err(YA_HAY.to_string());
            }
            if !confirmar(&texto_confirmacion_final(titulo, aviso_previa)) {
                return Err("la versión final no se ha confirmado".to_string());
            }
        }
        self.iniciar(emitir, tipo)
    }

    /// Lanza la tarea y vuelve enseguida; lo demás llega por eventos. Error si ya hay una o no se puede lanzar.
    pub fn iniciar(self: &Arc<Self>, emitir: Emisor, tipo: &str) -> Result<(), String> {
        let montaje = self.puente.proyecto().ok_or("no hay ningún proyecto abierto")?;
        let orden = orden_tarea(&self.puente.montador(), tipo).ok_or_else(|| format!("tarea desconocida: {tipo}"))?;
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
                    let _ = tx.send(Err(format!("no se pudo lanzar {}: {e}", orden.join(" "))));
                    let mut en_curso = yo.en_curso.lock().unwrap();
                    if en_curso.as_ref().is_some_and(|x| Arc::ptr_eq(x, &ej)) {
                        *en_curso = None;
                    }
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
            let carga = if ej.parado.load(Ordering::SeqCst) {
                json!({"tipo": ej.tipo, "ok": false, "error": "cancelado"})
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
