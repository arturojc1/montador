//! Las tareas de fondo de la app con un `montador` falso (tests/montador_falso.py): la línea de órdenes, el progreso
//! que llega a la página, una a la vez, cancelar (el grupo entero, también con TERM ignorado), el error con
//! `incompleta` y las rutas que deja abrir `abrir_carpeta`.

use std::fs;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use montador_app::claude::Emisor;
use montador_app::puente::{Cambio, Puente};
use montador_app::tareas::{self, Tareas};
use serde_json::{json, Value};

const FALSO: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/montador_falso.py");

struct Banco {
    d: PathBuf,
    tareas: Arc<Tareas>,
    puente: Arc<Puente>,
    eventos: Arc<Mutex<Vec<(String, Value)>>>,
}

fn banco(nombre: &str, modo: &str) -> Banco {
    let d = std::env::temp_dir().join(format!("montador-tareas-{}-{nombre}", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    for p in ["A/montaje", "montador/bin"] {
        fs::create_dir_all(d.join(p)).unwrap();
    }
    let d = d.canonicalize().unwrap();
    fs::write(d.join("A/montaje/proyecto.json"), "{}").unwrap();
    fs::write(d.join("montador/bin/opciones"), modo).unwrap();
    std::os::unix::fs::symlink(FALSO, d.join("montador/bin/montador")).unwrap();
    let puente = Arc::new(Puente::new(d.join("montador")));
    puente.cambiar(Cambio::Proyecto(d.join("A/montaje")));
    let tareas = Tareas::new(puente.clone());
    Banco { d, tareas, puente, eventos: Default::default() }
}

impl Banco {
    fn emisor(&self) -> Emisor {
        let ev = self.eventos.clone();
        Arc::new(move |nombre: &str, carga: Value| ev.lock().unwrap().push((nombre.to_string(), carga)))
    }

    fn lanzar(&self, tipo: &str) -> Result<(), String> {
        self.tareas.iniciar(self.emisor(), tipo)
    }

    fn de(&self, nombre: &str) -> Vec<Value> {
        self.eventos.lock().unwrap().iter().filter(|(e, _)| e == nombre).map(|(_, c)| c.clone()).collect()
    }

    /// Espera al `n`-ésimo `tarea-fin` (como mucho `s` segundos) y lo devuelve.
    fn fin(&self, n: usize, s: u64) -> Value {
        let hasta = Instant::now() + Duration::from_secs(s);
        loop {
            let f = self.de("tarea-fin");
            if f.len() >= n {
                return f[n - 1].clone();
            }
            assert!(Instant::now() < hasta, "no llega tarea-fin: {:?}", self.eventos.lock().unwrap());
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    fn esperar<F: Fn() -> bool>(&self, que: &str, f: F) {
        let hasta = Instant::now() + Duration::from_secs(10);
        while !f() {
            assert!(Instant::now() < hasta, "no ocurre: {que}: {:?}", self.eventos.lock().unwrap());
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    fn llamadas(&self) -> Vec<Value> {
        fs::read_to_string(self.d.join("montador/bin/llamadas"))
            .unwrap_or_default()
            .lines()
            .map(|l| serde_json::from_str(l).unwrap())
            .collect()
    }
}

impl Drop for Banco {
    fn drop(&mut self) {
        self.tareas.cancelar();
        self.puente.cerrar();
        let _ = fs::remove_dir_all(&self.d);
    }
}

fn vivo(pid: i32) -> bool {
    // un zombi (sin recoger) ya no cuenta como vivo
    match fs::read_to_string(format!("/proc/{pid}/stat")) {
        Ok(s) => s.rsplit(')').next().map(|r| r.trim_start().starts_with(|c| c != 'Z')).unwrap_or(false),
        Err(_) => false,
    }
}

#[test]
fn progreso_y_fin_ok() {
    let b = banco("ok", "ok");
    b.lanzar("previa").unwrap();
    let f = b.fin(1, 10);
    assert_eq!(f["tipo"], "previa");
    assert_eq!(f["ok"], true);
    assert_eq!(f["resultado"]["archivo"], "previas/Titulo v1 (baja).mp4");
    let prog = b.de("tarea-progreso");
    assert!(prog.iter().all(|p| p["tipo"] == "previa"));
    let eventos: Vec<&Value> = prog.iter().map(|p| &p["evento"]).collect();
    assert_eq!(eventos[0], &json!({"paso": "segmento", "i": 1, "n": 2, "id": "dia1"}));
    assert!(eventos.contains(&&json!({"hecho_s": 1.0, "total_s": 2.0})));
    assert!(eventos.contains(&&json!({"paso": "unir"})));
    // el resultado va en tarea-fin, no como progreso
    assert!(eventos.iter().all(|e| e.get("resultado").is_none()));
    // se lanzó en el montaje, sin las variables de claude, y ya no hay tarea
    let l = b.llamadas();
    assert_eq!(l.len(), 1);
    assert_eq!(l[0]["cwd"], json!(b.d.join("A/montaje")));
    assert_eq!(l[0]["args"], json!(["montar", "--baja", "--progreso"]));
    assert!(b.tareas.en_curso().is_none());
    // y se puede lanzar otra
    b.lanzar("ligeros").unwrap();
    let f = b.fin(2, 10);
    assert_eq!(f["tipo"], "ligeros");
    assert_eq!(b.llamadas()[1]["args"], json!(["proxies", "--ligeros", "--progreso"]));
}

#[test]
fn la_final_lleva_confirmado() {
    let b = banco("final", "ok");
    b.lanzar("final").unwrap();
    assert_eq!(b.fin(1, 10)["ok"], true);
    assert_eq!(b.llamadas()[0]["args"], json!(["final", "--confirmado", "--progreso"]));
    assert!(b.lanzar("otra").is_err());
}

#[test]
fn una_a_la_vez() {
    let b = banco("una", "lento");
    b.lanzar("previa").unwrap();
    assert_eq!(b.tareas.en_curso().as_deref(), Some("previa"));
    assert_eq!(b.lanzar("final").unwrap_err(), "ya hay una tarea en curso");
    assert_eq!(b.lanzar("ligeros").unwrap_err(), "ya hay una tarea en curso");
    b.esperar("primer evento", || !b.de("tarea-progreso").is_empty());
    assert_eq!(b.llamadas().len(), 1);
    b.tareas.cancelar();
    let f = b.fin(1, 10);
    assert_eq!(f["ok"], false);
    assert_eq!(f["error"], "cancelado");
    assert!(b.tareas.en_curso().is_none());
}

#[test]
fn cancelar_mata_el_grupo() {
    let b = banco("grupo", "nieto");
    b.lanzar("previa").unwrap();
    let pidf = b.d.join("A/montaje/nieto.pid");
    b.esperar("el nieto arranca", || pidf.is_file() && !b.de("tarea-progreso").is_empty());
    let nieto: i32 = fs::read_to_string(&pidf).unwrap().trim().parse().unwrap();
    assert!(vivo(nieto));
    let t = Instant::now();
    b.tareas.cancelar();
    assert!(t.elapsed() < Duration::from_secs(2), "con TERM basta: {:?}", t.elapsed());
    b.esperar("el nieto muere", || !vivo(nieto));
    let f = b.fin(1, 10);
    assert_eq!(f["ok"], false);
    assert_eq!(f["error"], "cancelado");
    assert!(b.tareas.en_curso().is_none());
}

#[test]
fn cancelar_con_term_ignorado_acaba_a_los_3_s_con_kill() {
    let b = banco("terco", "terco");
    b.lanzar("final").unwrap();
    b.esperar("primer evento", || !b.de("tarea-progreso").is_empty());
    let pid = b.llamadas()[0]["pid"].as_i64().unwrap() as i32;
    let t = Instant::now();
    b.tareas.cancelar();
    let e = t.elapsed();
    assert!(e >= Duration::from_secs(3) && e < Duration::from_secs(8), "{e:?}");
    assert!(!vivo(pid));
    let f = b.fin(1, 10);
    assert_eq!(f["ok"], false);
    assert_eq!(f["error"], "cancelado");
}

#[test]
fn error_con_incompleta() {
    let b = banco("error", "error");
    b.lanzar("final").unwrap();
    let f = b.fin(1, 10);
    assert_eq!(f["tipo"], "final");
    assert_eq!(f["ok"], false);
    assert_eq!(f["error"], "el pico de la final pasa de -1 dBTP");
    assert_eq!(f["incompleta"], "queda el 1080p sin la de móvil");
    assert!(f.get("resultado").is_none());
    assert!(b.tareas.en_curso().is_none());
}

#[test]
fn sin_linea_final_es_un_error_con_el_codigo_y_stderr() {
    let b = banco("mudo", "mudo");
    b.lanzar("previa").unwrap();
    let f = b.fin(1, 10);
    assert_eq!(f["ok"], false);
    let e = f["error"].as_str().unwrap();
    assert!(e.contains("código 3") && e.contains("algo se ha roto"), "{e}");
}

#[test]
fn cambiar_de_proyecto_para_la_tarea() {
    let b = banco("cambio", "nieto");
    fs::create_dir_all(b.d.join("B/montaje")).unwrap();
    b.lanzar("previa").unwrap();
    b.esperar("primer evento", || !b.de("tarea-progreso").is_empty());
    b.puente.cambiar(Cambio::Proyecto(b.d.join("B/montaje")));
    assert!(b.tareas.en_curso().is_none());
    assert_eq!(b.fin(1, 10)["error"], "cancelado");
}

#[test]
fn sin_proyecto_o_tipo_raro_da_error() {
    let b = banco("raro", "ok");
    assert!(b.lanzar("ver").is_err());
    let d2 = std::env::temp_dir().join(format!("montador-tareas-{}-sinproy", std::process::id()));
    let p = Arc::new(Puente::new(d2));
    let t = Tareas::new(p);
    assert_eq!(t.iniciar(b.emisor(), "previa").unwrap_err(), "no hay ningún proyecto abierto");
}

#[test]
fn lanza_con_nice_y_ionice() {
    let m = std::path::Path::new("/m");
    let o = |t| tareas::orden_tarea(m, t).unwrap();
    assert_eq!(
        o("previa"),
        ["nice", "-n", "10", "ionice", "-c", "3", "/m/bin/montador", "montar", "--baja", "--progreso"]
    );
    assert_eq!(
        o("final"),
        ["nice", "-n", "10", "ionice", "-c", "3", "/m/bin/montador", "final", "--confirmado", "--progreso"]
    );
    assert_eq!(
        o("ligeros"),
        ["nice", "-n", "10", "ionice", "-c", "3", "/m/bin/montador", "proxies", "--ligeros", "--progreso"]
    );
    assert!(tareas::orden_tarea(m, "otra").is_none());
}

#[test]
fn abrir_carpeta_solo_dentro_del_proyecto_o_de_montajes() {
    let d = std::env::temp_dir().join(format!("montador-tareas-{}-ruta", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    for p in ["viaje/montaje/previas", "Montajes/T v1", "otro"] {
        fs::create_dir_all(d.join(p)).unwrap();
    }
    let d = d.canonicalize().unwrap();
    let montaje = d.join("viaje/montaje");
    let montajes = d.join("Montajes");
    let ok = |r: PathBuf| tareas::ruta_permitida(&montaje, &montajes, &r);
    assert!(ok(montaje.join("previas")).is_some());
    assert!(ok(montaje.clone()).is_some());
    assert!(ok(montajes.join("T v1")).is_some());
    assert!(ok(montajes.join("T v1/../../otro")).is_none());
    assert!(ok(d.join("otro")).is_none());
    assert!(ok(montaje.join("previas/../../../otro")).is_none());
    assert!(ok(montaje.join("no_existe")).is_none());
    // un enlace que sale del proyecto no vale
    std::os::unix::fs::symlink(d.join("otro"), montaje.join("fuga")).unwrap();
    assert!(ok(montaje.join("fuga")).is_none());
    let _ = fs::remove_dir_all(&d);
}
