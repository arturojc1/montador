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
    b.esperar("sin tarea", || b.tareas.en_curso().is_none());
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
fn el_texto_de_la_final_y_su_aviso() {
    let base = "Vas a renderizar la versión final (1080p, móvil y Shotcut) en Montajes/Picos/. Tarda bastante. ¿Seguro?";
    assert_eq!(tareas::texto_confirmacion_final("Picos", false), base);
    assert_eq!(
        tareas::texto_confirmacion_final("Picos", true),
        format!("{base} No has visto una previa con los últimos cambios.")
    );
}

#[test]
fn el_titulo_sale_de_proyecto_json_y_no_de_la_carpeta() {
    let d = std::env::temp_dir().join(format!("montador-titulo-{}", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    let m = d.join("Picos de Europa 26'/montaje");
    fs::create_dir_all(&m).unwrap();
    fs::write(m.join("proyecto.json"), r#"{"titulo": "Picos de Europa '26"}"#).unwrap();
    assert_eq!(tareas::titulo_del_proyecto(&m), "Picos de Europa '26");
    // sin título legible: el nombre de la carpeta del proyecto
    fs::write(m.join("proyecto.json"), "no es json").unwrap();
    assert_eq!(tareas::titulo_del_proyecto(&m), "Picos de Europa 26'");
    fs::write(m.join("proyecto.json"), "{}").unwrap();
    assert_eq!(tareas::titulo_del_proyecto(&m), "Picos de Europa 26'");
    let _ = fs::remove_dir_all(&d);
}

#[test]
fn la_final_sin_aceptar_no_lanza_nada() {
    let b = banco("final-no", "ok");
    let preguntas = Mutex::new(Vec::new());
    let r = b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", true, &|t| {
        preguntas.lock().unwrap().push(t.to_string());
        false
    });
    assert!(r.is_err());
    assert_eq!(preguntas.lock().unwrap().len(), 1);
    assert!(preguntas.lock().unwrap()[0].contains("No has visto una previa"));
    assert!(b.tareas.en_curso().is_none());
    std::thread::sleep(Duration::from_millis(300));
    assert!(b.llamadas().is_empty(), "no debe lanzarse el montador");
    assert!(b.de("tarea-fin").is_empty());
}

#[test]
fn la_final_aceptada_se_lanza_y_la_previa_no_pregunta() {
    let b = banco("final-si", "ok");
    b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", false, &|_| true).unwrap();
    assert_eq!(b.fin(1, 10)["tipo"], "final");
    assert_eq!(b.llamadas()[0]["args"], json!(["final", "--confirmado", "--progreso"]));
    b.esperar("sin tarea", || b.tareas.en_curso().is_none());
    b.tareas.iniciar_confirmado(b.emisor(), "previa", "Picos", false, &|_| panic!("la previa no pregunta")).unwrap();
    assert_eq!(b.fin(2, 10)["tipo"], "previa");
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
    b.esperar("sin tarea", || b.tareas.en_curso().is_none());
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
    b.esperar("sin tarea", || b.tareas.en_curso().is_none());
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

#[test]
fn abrir_carpeta_rechaza_ficheros() {
    let d = std::env::temp_dir().join(format!("montador-tareas-{}-ficheros", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    fs::create_dir_all(d.join("viaje/montaje")).unwrap();
    fs::create_dir_all(d.join("Montajes")).unwrap();
    let d = d.canonicalize().unwrap();
    let (montaje, montajes) = (d.join("viaje/montaje"), d.join("Montajes"));
    for f in ["a.txt", "lanzador.desktop", "script.sh"] {
        fs::write(montaje.join(f), "x").unwrap();
        assert!(tareas::ruta_permitida(&montaje, &montajes, &montaje.join(f)).is_none(), "{f}");
    }
    fs::write(montajes.join("v.mp4"), "x").unwrap();
    assert!(tareas::ruta_permitida(&montaje, &montajes, &montajes.join("v.mp4")).is_none());
    let _ = fs::remove_dir_all(&d);
}

#[test]
fn una_linea_no_utf8_y_lineas_casi_finales_no_cortan() {
    let b = banco("sucio", "sucio");
    b.lanzar("previa").unwrap();
    let f = b.fin(1, 10);
    assert_eq!(f["ok"], true, "{f}");
    assert_eq!(f["resultado"]["archivo"], "previas/Titulo v1 (baja).mp4");
    let prog = b.de("tarea-progreso");
    let eventos: Vec<&Value> = prog.iter().map(|p| &p["evento"]).collect();
    assert!(eventos.contains(&&json!({"error": "esto es progreso", "paso": "raro"})));
    assert!(eventos.contains(&&json!({"resultado": 1, "paso": "raro"})));
}

#[test]
fn se_puede_lanzar_otra_al_recibir_el_fin_y_el_fin_va_antes_que_su_progreso() {
    let b = banco("seguida", "ok");
    let t = b.tareas.clone();
    let ev = b.eventos.clone();
    let reenviado = Arc::new(Mutex::new(false));
    let r2 = reenviado.clone();
    // el emisor lanza otra tarea desde el propio tarea-fin
    let emisor: Emisor = Arc::new(move |n: &str, c: Value| {
        ev.lock().unwrap().push((n.to_string(), c));
        if n == "tarea-fin" && !std::mem::replace(&mut *r2.lock().unwrap(), true) {
            let ev2 = ev.clone();
            let e2: Emisor = Arc::new(move |n: &str, c: Value| ev2.lock().unwrap().push((n.to_string(), c)));
            t.iniciar(e2, "ligeros").expect("a tarea-fin ya se puede lanzar otra");
        }
    });
    b.tareas.iniciar(emisor, "previa").unwrap();
    assert_eq!(b.fin(2, 10)["tipo"], "ligeros");
    let nombres: Vec<(String, String)> =
        b.eventos.lock().unwrap().iter().map(|(n, c)| (n.clone(), c["tipo"].as_str().unwrap().to_string())).collect();
    let fin_previa = nombres.iter().position(|(n, t)| n == "tarea-fin" && t == "previa").unwrap();
    assert!(nombres[..fin_previa].iter().all(|(_, t)| t == "previa"), "{nombres:?}");
}

/// Hace de «la app» en `muere_la_app_y_la_tarea_con_ella`: lanza una tarea que se queda en espera y avisa.
#[test]
fn padre_de_la_tarea_ayudante() {
    let Some(d) = std::env::var_os("MONTADOR_TEST_PADRE").map(PathBuf::from) else { return };
    let puente = Arc::new(Puente::new(d.join("montador")));
    puente.cambiar(Cambio::Proyecto(d.join("A/montaje")));
    let t = Tareas::new(puente);
    let e: Emisor = Arc::new(|_: &str, _: Value| {});
    t.iniciar(e, "previa").unwrap();
    std::thread::sleep(Duration::from_secs(120));
}

#[test]
fn muere_la_app_y_la_tarea_con_ella() {
    let b = banco("pdeath", "nieto");
    let exe = std::env::current_exe().unwrap();
    let mut padre = std::process::Command::new(exe)
        .args(["--exact", "padre_de_la_tarea_ayudante", "--nocapture", "--test-threads=1"])
        .env("MONTADOR_TEST_PADRE", &b.d)
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .spawn()
        .unwrap();
    let pidf = b.d.join("A/montaje/nieto.pid");
    b.esperar("la tarea arranca", || pidf.is_file() && !b.llamadas().is_empty());
    let tarea = b.llamadas()[0]["pid"].as_i64().unwrap() as i32;
    assert!(vivo(tarea));
    padre.kill().unwrap(); // SIGKILL: no hay ocasión de cancelar
    let _ = padre.wait();
    // el falso recibe TERM, escribe {"error":"cancelado"} y sale; su grupo ya no tiene a nadie vivo en la tubería
    b.esperar("la tarea muere", || !vivo(tarea));
    let nieto: i32 = fs::read_to_string(&pidf).unwrap().trim().parse().unwrap();
    // el nieto (sleep) no recibe TERM del kernel, solo el hijo directo: se limpia aquí
    unsafe { libc::kill(nieto, libc::SIGKILL) };
}
