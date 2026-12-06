//! Puente con el motor Python: `<montador>/bin/montador rpc --proyecto <proyecto>`.
//!
//! Protocolo (Tarea 2): una línea JSON UTF-8 por mensaje. El motor saluda con `{"listo": true, "version": 1}`;
//! cada petición `{"id", "op", "args"}` recibe `{"id", "estado", "cuerpo"}`, en paralelo y fuera de orden, así
//! que las respuestas se emparejan por `id`.
//!
//! Si el motor muere, las peticiones pendientes reciben 503 «reiniciado» y la siguiente llamada lo rearranca una
//! vez; si ese rearranque falla, el motor queda roto y todas las llamadas reciben 503 con la última línea de
//! stderr. Hilos normales para leer stdout y stderr; las respuestas viajan por canales `oneshot`.

use std::collections::HashMap;
use std::fmt;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tokio::sync::oneshot;

/// Lo que se espera el saludo del motor al arrancar.
pub const ESPERA_ARRANQUE: Duration = Duration::from_secs(15);
/// Al cerrar: tras cerrar stdin, lo que se espera a que el motor salga solo antes de matarlo.
const ESPERA_CIERRE: Duration = Duration::from_secs(2);
/// Se añade a los errores de arranque que se enseñan a la persona.
pub const PISTA_ARRANQUE: &str = "Comprueba la carpeta del montador en Archivo › Preferencias.";
const REINICIADO: &str = "el motor se ha reiniciado: vuelve a intentarlo";

/// Por qué no arranca el motor, con un mensaje para la persona.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ErrorMotor {
    pub mensaje: String,
}

impl ErrorMotor {
    fn new(mensaje: impl Into<String>) -> Self {
        ErrorMotor { mensaje: mensaje.into() }
    }
}

impl fmt::Display for ErrorMotor {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.mensaje)
    }
}

impl std::error::Error for ErrorMotor {}

type Respuesta = (u16, Value);

/// Peticiones en vuelo de un proceso. `muerto` se marca con el cerrojo cogido, así que nadie añade una
/// pendiente a un proceso que ya no va a contestar.
#[derive(Default)]
struct Pendientes {
    mapa: HashMap<u64, oneshot::Sender<Respuesta>>,
    muerto: bool,
}

/// Un proceso del motor en marcha.
struct Proceso {
    hijo: Child,
    stdin: Option<ChildStdin>,
    pendientes: Arc<Mutex<Pendientes>>,
}

impl Proceso {
    fn muerto(&self) -> bool {
        self.pendientes.lock().map(|p| p.muerto).unwrap_or(true)
    }

    /// Cierra stdin (el motor acaba lo que tiene en curso y sale con 0); si en `espera` no ha salido, lo mata.
    fn terminar(&mut self, espera: Duration) {
        self.stdin.take();
        let limite = Instant::now() + espera;
        while Instant::now() < limite {
            if let Ok(Some(_)) = self.hijo.try_wait() {
                return;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        let _ = self.hijo.kill();
        let _ = self.hijo.wait();
    }
}

enum Estado {
    Vivo(Proceso),
    /// El rearranque falló: el mensaje es la última línea de stderr (o por qué no arrancó).
    Roto(String),
    Cerrado,
}

/// El motor de un proyecto. Se puede compartir entre tareas (`Arc<Motor>`): `llamar` solo pide `&self`.
pub struct Motor {
    montador: PathBuf,
    proyecto: PathBuf,
    espera: Duration,
    estado: tokio::sync::Mutex<Estado>,
    siguiente_id: AtomicU64,
}

impl Motor {
    /// Lanza `<montador>/bin/montador rpc --proyecto <proyecto>` y espera su saludo 15 s como mucho.
    pub fn arrancar(montador: &Path, proyecto: &Path) -> Result<Motor, ErrorMotor> {
        Self::arrancar_con_espera(montador, proyecto, ESPERA_ARRANQUE)
    }

    /// Como `arrancar`, con otra espera del saludo (para las pruebas).
    pub fn arrancar_con_espera(montador: &Path, proyecto: &Path, espera: Duration) -> Result<Motor, ErrorMotor> {
        let proceso = lanzar(montador, proyecto, espera)?;
        Ok(Motor {
            montador: montador.to_path_buf(),
            proyecto: proyecto.to_path_buf(),
            espera,
            estado: tokio::sync::Mutex::new(Estado::Vivo(proceso)),
            siguiente_id: AtomicU64::new(1),
        })
    }

    /// Manda `op` con `args` y espera su respuesta `(estado, cuerpo)`. Nunca falla: los problemas del motor
    /// llegan como 503 con `{"errores": [...]}`.
    pub async fn llamar(&self, op: &str, args: Value) -> Respuesta {
        let recibir = {
            let mut estado = self.estado.lock().await;
            if matches!(&*estado, Estado::Vivo(p) if p.muerto()) {
                // Murió desde la última llamada: un solo intento de rearrancarlo.
                let (montador, proyecto, espera) = (self.montador.clone(), self.proyecto.clone(), self.espera);
                let nuevo = tokio::task::spawn_blocking(move || lanzar(&montador, &proyecto, espera))
                    .await
                    .unwrap_or_else(|e| Err(ErrorMotor::new(format!("error interno: {e}"))));
                if let Estado::Vivo(viejo) = &mut *estado {
                    let _ = viejo.hijo.kill();
                    let _ = viejo.hijo.wait();
                }
                *estado = match nuevo {
                    Ok(p) => Estado::Vivo(p),
                    Err(e) => Estado::Roto(e.mensaje),
                };
            }
            let proceso = match &mut *estado {
                Estado::Vivo(p) => p,
                Estado::Roto(m) => return error(format!("el motor no arranca: {m} {PISTA_ARRANQUE}")),
                Estado::Cerrado => return error("el motor está cerrado".to_string()),
            };
            let id = self.siguiente_id.fetch_add(1, Ordering::Relaxed);
            let (tx, rx) = oneshot::channel();
            {
                let mut pend = proceso.pendientes.lock().unwrap();
                if pend.muerto {
                    return error(REINICIADO.to_string());
                }
                pend.mapa.insert(id, tx);
            }
            let linea = json!({"id": id, "op": op, "args": args}).to_string() + "\n";
            let escrito = proceso.stdin.as_mut().map(|s| s.write_all(linea.as_bytes()).and_then(|_| s.flush()));
            if !matches!(escrito, Some(Ok(()))) {
                // La tubería está rota: el lector verá el EOF y contestará a las pendientes, esta incluida.
                proceso.pendientes.lock().unwrap().mapa.remove(&id);
                return error(REINICIADO.to_string());
            }
            rx
        };
        recibir.await.unwrap_or_else(|_| error(REINICIADO.to_string()))
    }

    /// Cierra stdin del motor y le da 2 s para salir antes de matarlo. Las llamadas siguientes dan 503.
    pub fn cerrar(&self) {
        // Si hay una llamada a medias (un rearranque), se espera un poco a que suelte el cerrojo; no se usa
        // `blocking_lock` porque `cerrar` puede llamarse desde dentro de tokio.
        let limite = Instant::now() + ESPERA_ARRANQUE + ESPERA_CIERRE;
        let viejo = loop {
            match self.estado.try_lock() {
                Ok(mut e) => break std::mem::replace(&mut *e, Estado::Cerrado),
                Err(_) if Instant::now() < limite => std::thread::sleep(Duration::from_millis(20)),
                Err(_) => return,
            }
        };
        if let Estado::Vivo(mut p) = viejo {
            p.terminar(ESPERA_CIERRE);
        }
    }
}

impl Drop for Motor {
    fn drop(&mut self) {
        if let Estado::Vivo(p) = self.estado.get_mut() {
            p.terminar(ESPERA_CIERRE);
        }
    }
}

fn error(mensaje: String) -> Respuesta {
    (503, json!({"errores": [mensaje]}))
}

/// Última línea no vacía de stderr del motor (que también se copia a la stderr de la app).
type Ultima = Arc<Mutex<String>>;

fn leer_stderr(stderr: impl std::io::Read + Send + 'static, ultima: Ultima) -> std::io::Result<JoinHandle<()>> {
    std::thread::Builder::new().name("motor-stderr".into()).spawn(move || {
        let mut lector = BufReader::new(stderr);
        let mut buf = Vec::new();
        while matches!(lector.read_until(b'\n', &mut buf), Ok(n) if n > 0) {
            let linea = String::from_utf8_lossy(&buf).trim_end().to_string();
            buf.clear();
            eprintln!("[motor] {linea}");
            if !linea.trim().is_empty() {
                *ultima.lock().unwrap() = linea.trim().to_string();
            }
        }
    })
}

/// Lee stdout: avisa del saludo por `listo` y reparte las respuestas por `id`. En el EOF marca el proceso
/// como muerto y contesta 503 a todas las pendientes.
fn leer_stdout(
    stdout: impl std::io::Read + Send + 'static,
    pendientes: Arc<Mutex<Pendientes>>,
    listo: mpsc::Sender<()>,
) -> std::io::Result<JoinHandle<()>> {
    std::thread::Builder::new().name("motor-stdout".into()).spawn(move || {
        let mut lector = BufReader::new(stdout);
        let mut buf = Vec::new();
        let mut listo = Some(listo);
        while matches!(lector.read_until(b'\n', &mut buf), Ok(n) if n > 0) {
            let msg: Option<Value> = serde_json::from_slice(&buf).ok();
            buf.clear();
            let Some(msg) = msg else {
                eprintln!("[motor] línea que no es JSON en stdout");
                continue;
            };
            if msg.get("listo") == Some(&Value::Bool(true)) {
                if let Some(tx) = listo.take() {
                    let _ = tx.send(());
                }
                continue;
            }
            let Some(id) = msg.get("id").and_then(Value::as_u64) else {
                eprintln!("[motor] respuesta sin id: {msg}");
                continue;
            };
            let estado = msg.get("estado").and_then(Value::as_u64).and_then(|e| u16::try_from(e).ok()).unwrap_or(500);
            let cuerpo = msg.get("cuerpo").cloned().unwrap_or(Value::Null);
            if let Some(tx) = pendientes.lock().unwrap().mapa.remove(&id) {
                let _ = tx.send((estado, cuerpo));
            }
        }
        let mut p = pendientes.lock().unwrap();
        p.muerto = true;
        for (_, tx) in p.mapa.drain() {
            let _ = tx.send(error(REINICIADO.to_string()));
        }
    })
}

/// Lanza el proceso y espera el saludo. Si no llega, lo mata y explica por qué con la última línea de stderr.
fn lanzar(montador: &Path, proyecto: &Path, espera: Duration) -> Result<Proceso, ErrorMotor> {
    let programa = montador.join("bin").join("montador");
    if !programa.is_file() {
        return Err(ErrorMotor::new(format!(
            "no encuentro el montador en {}; ajústalo en Preferencias",
            montador.display()
        )));
    }
    let mut hijo = Command::new(&programa)
        .arg("rpc")
        .arg("--proyecto")
        .arg(proyecto)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| ErrorMotor::new(format!("no puedo lanzar {}: {e}", programa.display())))?;
    let pendientes = Arc::new(Mutex::new(Pendientes::default()));
    let ultima: Ultima = Arc::default();
    let (tx, rx) = mpsc::channel();
    let hilos = (|| {
        let err = leer_stderr(hijo.stderr.take().unwrap(), ultima.clone())?;
        leer_stdout(hijo.stdout.take().unwrap(), pendientes.clone(), tx)?;
        Ok::<_, std::io::Error>(err)
    })();
    let resultado = match &hilos {
        Ok(_) => rx.recv_timeout(espera),
        Err(_) => Err(mpsc::RecvTimeoutError::Disconnected),
    };
    match resultado {
        Ok(()) => Ok(Proceso { stdin: hijo.stdin.take(), hijo, pendientes }),
        Err(motivo) => {
            let _ = hijo.kill();
            let _ = hijo.wait();
            // Muerto el proceso, stderr se cierra: esperar a su hilo para tener la última línea entera.
            if let Ok(h) = hilos {
                let _ = h.join();
            }
            let ultima = ultima.lock().unwrap().clone();
            Err(ErrorMotor::new(match motivo {
                mpsc::RecvTimeoutError::Timeout => {
                    format!("el motor no ha arrancado en {} s", espera.as_secs_f32().ceil() as u64)
                }
                mpsc::RecvTimeoutError::Disconnected if !ultima.is_empty() => ultima,
                mpsc::RecvTimeoutError::Disconnected => "el motor se ha cerrado al arrancar".to_string(),
            }))
        }
    }
}
