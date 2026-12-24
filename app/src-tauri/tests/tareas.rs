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
        self.tareas.iniciar(self.emisor(), tipo, None)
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
        self.tareas.vaciar_cola();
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
    let base = "Vas a renderizar la versión final (1080p, previsualización 540p, móvil y Shotcut) en Montajes/Picos/. Tarda bastante. ¿Seguro?";
    assert_eq!(tareas::texto_confirmacion_final("Picos", false, None), base);
    assert_eq!(
        tareas::texto_confirmacion_final("Picos", true, None),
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
    let r = b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", true, None, &|t| {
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
    b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", false, None, &|_| true).unwrap();
    assert_eq!(b.fin(1, 10)["tipo"], "final");
    assert_eq!(b.llamadas()[0]["args"], json!(["final", "--confirmado", "--progreso"]));
    b.esperar("sin tarea", || b.tareas.en_curso().is_none());
    b.tareas.iniciar_confirmado(b.emisor(), "previa", "Picos", false, None, &|_| panic!("la previa no pregunta")).unwrap();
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
    assert_eq!(t.iniciar(b.emisor(), "previa", None).unwrap_err(), "no hay ningún proyecto abierto");
}

#[test]
fn lanza_con_nice_y_ionice() {
    let m = std::path::Path::new("/m");
    let o = |t| tareas::orden_tarea_con(m, t, None, None).unwrap();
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
    assert!(tareas::orden_tarea_con(m, "otra", None, None).is_none());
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
            t.iniciar(e2, "ligeros", None).expect("a tarea-fin ya se puede lanzar otra");
        }
    });
    b.tareas.iniciar(emisor, "previa", None).unwrap();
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
    t.iniciar(e, "previa", None).unwrap();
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


// --- exportar con opciones (Task 6) -------------------------------------------------------------------------------

use tareas::OpcionesExportar;

fn op(perfil: &str, alcance: &str, extras: &[&str]) -> OpcionesExportar {
    OpcionesExportar {
        perfil: perfil.into(),
        alcance: alcance.into(),
        segmento: None,
        desde: None,
        hasta: None,
        extras: extras.iter().map(|s| s.to_string()).collect(),
        volumen: None,
        bits: None,
        formato: None,
    }
}

fn tramo(d: f64, h: f64) -> OpcionesExportar {
    OpcionesExportar { desde: Some(d), hasta: Some(h), ..op("1080", "tramo", &[]) }
}

fn segmento(id: &str) -> OpcionesExportar {
    OpcionesExportar { segmento: Some(id.into()), ..op("1080", "segmento", &[]) }
}

#[test]
fn valida_lista_cerrada() {
    assert!(tareas::validar_opciones(&op("4k", "todo", &["copia1080", "capitulos", "miniaturas"])).is_ok());
    assert!(tareas::validar_opciones(&op("1080", "todo", &[])).is_ok());
    assert!(tareas::validar_opciones(&op("1080", "todo", &tareas::EXTRAS)).is_ok());
    assert!(tareas::validar_opciones(&segmento("dia_1-b")).is_ok());
    assert!(tareas::validar_opciones(&tramo(90.0, 175.5)).is_ok());
    assert!(tareas::validar_opciones(&op("8k", "todo", &[])).is_err());
    assert!(tareas::validar_opciones(&op("4k", "mitad", &[])).is_err());
    for malo in ["", "a b", "a;b", "../x", "ñ", &"a".repeat(65)] {
        assert!(tareas::validar_opciones(&segmento(malo)).is_err(), "{malo:?}");
    }
    assert!(tareas::validar_opciones(&OpcionesExportar { segmento: None, ..segmento("x") }).is_err());
    for (d, h) in [(5.0, 5.0), (6.0, 5.0), (-1.0, 5.0), (f64::NAN, 5.0), (0.0, f64::INFINITY)] {
        assert!(tareas::validar_opciones(&tramo(d, h)).is_err(), "{d} {h}");
    }
    assert!(tareas::validar_opciones(&OpcionesExportar { hasta: None, ..tramo(1.0, 2.0) }).is_err());
    // como el motor: al menos 1 s
    assert!(tareas::validar_opciones(&tramo(0.0, 0.5)).is_err());
    assert!(tareas::validar_opciones(&tramo(10.0, 10.99)).is_err());
    assert!(tareas::validar_opciones(&tramo(10.0, 11.0)).is_ok());
    assert!(tareas::validar_opciones(&tramo(0.0, 1.0)).is_ok());
    // repetidos
    assert!(tareas::validar_opciones(&op("4k", "todo", &["mlt", "mlt"])).is_err());
}

#[test]
fn rechaza_segmento_con_tramo() {
    // segmento fuera de su alcance
    assert!(tareas::validar_opciones(&OpcionesExportar { segmento: Some("dia1".into()), ..op("4k", "todo", &[]) }).is_err());
    assert!(tareas::validar_opciones(&OpcionesExportar { segmento: Some("dia1".into()), ..tramo(1.0, 2.0) }).is_err());
    // tramo fuera de su alcance
    assert!(tareas::validar_opciones(&OpcionesExportar { desde: Some(1.0), ..op("4k", "todo", &[]) }).is_err());
    assert!(tareas::validar_opciones(&OpcionesExportar { desde: Some(1.0), hasta: Some(2.0), ..segmento("dia1") }).is_err());
}

#[test]
fn rechaza_extra_desconocido() {
    let e = tareas::validar_opciones(&op("4k", "todo", &["capitulos", "$(rm -rf)"])).unwrap_err();
    assert!(e.contains("extra no válido"), "{e}");
    assert!(tareas::validar_opciones(&op("4k", "todo", &["", "mlt"])).is_err());
    assert!(tareas::validar_opciones(&op("4k", "todo", &["MLT"])).is_err());
}

#[test]
fn extras_coinciden_con_montaje_py() {
    let py = fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../../montador/montaje.py")).unwrap();
    let lista = |nombre: &str| -> Vec<String> {
        let l = py.lines().find(|l| l.starts_with(&format!("{nombre} = ("))).expect(nombre);
        let dentro = &l[l.find('(').unwrap() + 1..l.find(')').unwrap()];
        dentro.split(',').map(|s| s.trim().trim_matches('"').to_string()).filter(|s| !s.is_empty()).collect()
    };
    assert_eq!(lista("EXTRAS"), tareas::EXTRAS);
    let mut a = lista("ORDEN_EXTRAS");
    let mut b = lista("EXTRAS");
    a.sort();
    b.sort();
    assert_eq!(a, b);
}

#[test]
fn formato_de_la_final() {
    let con = |p: &str, f: &str| OpcionesExportar { formato: Some(f.into()), ..op(p, "todo", &["subtitulos"]) };
    let orden = |o: &OpcionesExportar| tareas::orden_tarea_con(std::path::Path::new("/m"), "final", Some(o), None).unwrap().join(" ");
    assert!(orden(&con("1080", "vertical")).ends_with("--extras subtitulos --formato vertical --progreso"));
    assert!(!orden(&con("4k", "horizontal")).contains("--formato"));
    assert!(!orden(&con("sonido", "vertical")).contains("--formato"));
    assert!(tareas::validar_opciones(&con("4k", "redondo")).is_err());
    assert!(tareas::validar_opciones(&con("4k", "cuadrado")).is_ok());
    assert!(tareas::texto_confirmacion_final("X", false, Some(&con("4k", "vertical"))).contains("en 4K vertical todo el montaje"));
    assert!(tareas::texto_de_tarea("final", Some(&con("4k", "cuadrado"))).contains("· cuadrado"));
}

#[test]
fn bits_de_la_final() {
    let con = |p: &str, b: u8| OpcionesExportar { bits: Some(b), ..op(p, "todo", &["subtitulos"]) };
    let orden = |o: &OpcionesExportar| tareas::orden_tarea_con(std::path::Path::new("/m"), "final", Some(o), None).unwrap().join(" ");
    assert!(orden(&con("4k", 10)).ends_with("--extras subtitulos --bits 10 --progreso"));
    assert!(!orden(&con("4k", 8)).contains("--bits"));
    assert!(!orden(&con("sonido", 10)).contains("--bits"));
    assert!(tareas::validar_opciones(&con("4k", 12)).is_err());
    assert_eq!(tareas::texto_de_tarea("final", Some(&con("4k", 10))), "Exportación 4K · todo el montaje · 10 bits · subtítulos");
}

#[test]
fn volumen_de_la_final() {
    let py = fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../../montador/montaje.py")).unwrap();
    let l = py.lines().find(|l| l.starts_with("VOLUMENES = {")).unwrap();
    for v in tareas::VOLUMENES {
        assert!(l.contains(&format!("\"{v}\":")), "{v}");
    }
    assert_eq!(l.matches(':').count(), tareas::VOLUMENES.len());
    let con = |v: &str| OpcionesExportar { volumen: Some(v.into()), ..op("1080", "todo", &["subtitulos"]) };
    let orden = |o: &OpcionesExportar| tareas::orden_tarea_con(std::path::Path::new("/m"), "final", Some(o), None).unwrap().join(" ");
    assert!(orden(&con("youtube")).ends_with("--extras subtitulos --volumen youtube --progreso"));
    assert_eq!(orden(&con("normal")), orden(&op("1080", "todo", &["subtitulos"])));
    assert!(tareas::validar_opciones(&con("tv")).is_ok());
    assert!(tareas::validar_opciones(&con("--x")).is_err());
    assert!(tareas::texto_confirmacion_final("P", false, Some(&con("youtube"))).contains(", con volumen para YouTube y subtítulos, en"));
    assert_eq!(tareas::texto_de_tarea("final", Some(&con("tv"))), "Exportación 1080p · todo el montaje · volumen para televisión · subtítulos");
    // una página de antes no lo manda
    let o: OpcionesExportar = serde_json::from_str(r#"{"perfil":"4k","alcance":"todo","extras":[]}"#).unwrap();
    assert!(o.volumen.is_none());
}

#[test]
fn orden_final_con_opciones() {
    let m = std::path::Path::new("/m");
    let base = ["nice", "-n", "10", "ionice", "-c", "3", "/m/bin/montador", "final", "--confirmado"];
    let o = |o: &OpcionesExportar| tareas::orden_tarea_con(m, "final", Some(o), None).unwrap();
    let con = |extra: &[&str]| -> Vec<String> {
        base.iter().chain(extra.iter()).chain(["--progreso"].iter()).map(|s| s.to_string()).collect()
    };
    assert_eq!(o(&op("4k", "todo", &["copia1080", "capitulos"])), con(&["--perfil", "4k", "--extras", "copia1080,capitulos"]));
    // sin extras: --extras vacío y explícito
    assert_eq!(o(&op("1080", "todo", &[])), con(&["--perfil", "1080", "--extras", ""]));
    assert_eq!(
        o(&OpcionesExportar { extras: vec!["mlt".into()], ..segmento("dia1") }),
        con(&["--perfil", "1080", "--segmento=dia1", "--extras", "mlt"])
    );
    assert_eq!(
        o(&tramo(90.0, 175.5)),
        con(&["--perfil", "1080", "--desde=90", "--hasta=175.5", "--extras", ""])
    );
    // las opciones solo afectan a la final
    assert_eq!(
        tareas::orden_tarea_con(m, "previa", Some(&op("4k", "todo", &[])), None).unwrap(),
        tareas::orden_tarea_con(m, "previa", None, None).unwrap()
    );
}

#[test]
fn orden_final_sin_opciones_igual_que_hoy() {
    let m = std::path::Path::new("/m");
    assert_eq!(
        tareas::orden_tarea_con(m, "final", None, None).unwrap(),
        ["nice", "-n", "10", "ionice", "-c", "3", "/m/bin/montador", "final", "--confirmado", "--progreso"]
    );
}

#[test]
fn orden_con_tope_de_memoria() {
    let m = std::path::Path::new("/m");
    let o = tareas::orden_tarea_con(m, "final", None, Some(9_000_000_000)).unwrap();
    assert_eq!(
        o,
        [
            "systemd-run", "--user", "--scope", "-q", "-p", "MemoryMax=9000000000", "-p", "MemorySwapMax=0", "-p", "OOMPolicy=continue", "nice", "-n",
            "10", "ionice", "-c", "3", "/m/bin/montador", "final", "--confirmado", "--progreso"
        ]
    );
    assert_eq!(tareas::orden_tarea_con(m, "previa", None, Some(1)).unwrap()[0], "systemd-run");
    // los proxies ligeros no llevan tope
    assert_eq!(tareas::orden_tarea_con(m, "ligeros", None, Some(1)).unwrap()[0], "nice");
}

#[test]
fn orden_sin_systemd_run_como_hoy() {
    let m = std::path::Path::new("/m");
    for t in ["previa", "final", "ligeros"] {
        let o = tareas::orden_tarea_con(m, t, None, None).unwrap();
        assert_eq!(&o[..6], ["nice", "-n", "10", "ionice", "-c", "3"], "{t}");
        assert!(!o.iter().any(|a| a.contains("systemd")), "{t}");
    }
}

#[test]
fn mensaje_sin_memoria() {
    assert_eq!(
        tareas::SIN_MEMORIA,
        "La exportación se ha quedado sin memoria; prueba con 1080p o cierra otras aplicaciones"
    );
    assert!(tareas::murio_sin_memoria(Some(137), None, false));
    assert!(tareas::murio_sin_memoria(None, Some(9), false));
    // la marca que pone el montador cuando muere su ffmpeg (formato real de `--progreso`)
    assert!(tareas::murio_sin_memoria(Some(1), None, true));
    assert!(!tareas::murio_sin_memoria(Some(1), None, false));
    assert!(!tareas::murio_sin_memoria(Some(0), None, false));
    assert!(!tareas::murio_sin_memoria(None, Some(15), false));
}

#[test]
fn confirmacion_nombra_perfil_alcance_y_extras() {
    let t = |o: &OpcionesExportar| tareas::texto_confirmacion_final("Picos", false, Some(o));
    assert_eq!(
        t(&op("4k", "todo", &["miniaturas", "copia1080", "capitulos"])),
        "Vas a exportar en 4K todo el montaje, con copia 1080p, capítulos y miniaturas, en Montajes/Picos/. Tarda bastante. ¿Seguro?"
    );
    assert_eq!(
        t(&tramo(90.0, 175.0)),
        "Vas a exportar en 1080p el tramo 1:30–2:55, en Montajes/Picos/. Tarda bastante. ¿Seguro?"
    );
    assert_eq!(
        t(&OpcionesExportar { extras: vec!["movil".into(), "previa".into(), "mlt".into()], ..segmento("dia1") }),
        "Vas a exportar en 1080p el segmento «dia1», con previsualización 540p, versión de móvil y proyecto de Shotcut, en Montajes/Picos/. Tarda bastante. ¿Seguro?"
    );
    assert_eq!(
        t(&op("sonido", "todo", &["capitulos"])),
        "Vas a exportar solo el sonido de todo el montaje, con capítulos, en Montajes/Picos/. Tarda poco si ya has hecho la previa. ¿Seguro?"
    );
    let suelto = OpcionesExportar { perfil: "sonido".into(), ..segmento("dia1") };
    assert!(t(&suelto).starts_with("Vas a exportar solo el sonido del segmento «dia1», en"));
    assert!(tareas::validar_opciones(&suelto).is_ok());
    assert_eq!(tareas::texto_de_tarea("final", Some(&suelto)), "Exportación del sonido · segmento «dia1»");
    assert!(t(&op("1080", "todo", &[])).contains("todo el montaje, en Montajes/"));
    assert!(!t(&op("1080", "todo", &[])).contains("con "));
    assert!(t(&op("1080", "todo", &["mlt"])).contains("con proyecto de Shotcut,"));
    assert!(tareas::texto_confirmacion_final("Picos", true, Some(&tramo(0.0, 61.0))).ends_with("No has visto una previa con los últimos cambios."));
    assert!(tareas::texto_confirmacion_final("Picos", false, Some(&tramo(0.0, 61.0))).contains("0:00–1:01"));
}

#[test]
fn opciones_invalidas_no_preguntan_ni_lanzan() {
    let b = banco("opc-mal", "ok");
    let mala = op("4k", "todo", &["rm"]);
    let r = b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", false, Some(&mala), &|_| panic!("sin diálogo"));
    assert!(r.unwrap_err().contains("extra no válido"));
    // la previa no admite opciones
    let r = b.tareas.iniciar_confirmado(b.emisor(), "previa", "Picos", false, Some(&op("4k", "todo", &[])), &|_| panic!());
    assert!(r.is_err());
    assert!(b.llamadas().is_empty());
}

#[test]
fn la_final_con_opciones_llega_al_cli_y_el_texto_al_dialogo() {
    let b = banco("opc-ok", "ok");
    let o = op("4k", "todo", &["copia1080", "capitulos", "miniaturas"]);
    let textos = Mutex::new(Vec::new());
    b.tareas
        .iniciar_confirmado(b.emisor(), "final", "Picos", false, Some(&o), &|t| {
            textos.lock().unwrap().push(t.to_string());
            true
        })
        .unwrap();
    assert_eq!(b.fin(1, 10)["ok"], true);
    assert!(textos.lock().unwrap()[0].starts_with("Vas a exportar en 4K todo el montaje, con copia 1080p"));
    assert_eq!(
        b.llamadas()[0]["args"],
        json!(["final", "--confirmado", "--perfil", "4k", "--extras", "copia1080,capitulos,miniaturas", "--progreso"])
    );
}

#[test]
fn con_el_tope_activo_cancelar_y_el_entorno_siguen_funcionando() {
    // El banco ya usa orden_tarea real: si systemd-run funciona aquí, esto pasa por el ámbito (y el pid del montador
    // es el del grupo que se mata). Con el tope activo se comprueba además que el ámbito deja pasar el entorno.
    if tareas::tope_de_memoria().is_some() {
        let o = std::process::Command::new("systemd-run")
            .args(["--user", "--scope", "-q", "sh", "-c", "echo $MONTADOR_PYTHON"])
            .env("MONTADOR_PYTHON", "/py")
            .output()
            .unwrap();
        assert_eq!(String::from_utf8_lossy(&o.stdout).trim(), "/py");
    }
    eprintln!("tope de memoria: {:?}", tareas::tope_de_memoria());
    let b = banco("tope-cancelar", "lento");
    b.lanzar("previa").unwrap();
    b.esperar("primer evento", || !b.de("tarea-progreso").is_empty());
    let pid = b.llamadas()[0]["pid"].as_i64().unwrap() as i32;
    let t0 = Instant::now();
    b.tareas.cancelar();
    assert_eq!(b.fin(1, 10)["error"], "cancelado");
    assert!(t0.elapsed() < Duration::from_secs(5));
    assert!(!vivo(pid));
}

#[test]
fn el_tramo_muestra_decimas_solo_si_hacen_falta() {
    let t = |d, h| tareas::texto_confirmacion_final("P", false, Some(&tramo(d, h)));
    assert!(t(90.1, 90.3).contains("el tramo 1:30,1–1:30,3,"));
    assert!(t(90.0, 175.0).contains("el tramo 1:30–2:55,"));
    assert!(t(0.0, 0.5).contains("el tramo 0:00–0:00,5,"));
}

#[test]
fn menos_cero_se_escribe_cero() {
    let m = std::path::Path::new("/m");
    let o = tareas::orden_tarea_con(m, "final", Some(&tramo(-0.0, 5.0)), None).unwrap();
    assert!(o.contains(&"--desde=0".to_string()), "{o:?}");
    assert!(tareas::texto_confirmacion_final("P", false, Some(&tramo(-0.0, 5.0))).contains("0:00–0:05"));
}

#[test]
fn un_error_del_montador_con_sin_memoria_da_el_mensaje() {
    let b = banco("sin-mem", "sinmemoria");
    b.lanzar("previa").unwrap();
    let f = b.fin(1, 10);
    assert_eq!(f["ok"], false);
    assert_eq!(f["error"], tareas::SIN_MEMORIA);
}

// --- la cola ---

impl Banco {
    fn encolar(&self, tipo: &str) -> Result<(), String> {
        self.tareas.iniciar_confirmado(self.emisor(), tipo, "Picos", false, None, &|_| true)
    }

    /// Cambia el modo del montador falso para las tareas que arranquen desde ahora.
    fn modo(&self, modo: &str) {
        fs::write(self.d.join("montador/bin/opciones"), modo).unwrap();
    }
}

#[test]
fn con_una_en_curso_la_previa_y_la_final_se_encolan() {
    let b = banco("cola-encola", "lento");
    b.lanzar("previa").unwrap();
    b.encolar("previa").unwrap();
    b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", false, Some(&OpcionesExportar { extras: vec!["miniaturas".into()], ..segmento("dia1") }), &|_| true).unwrap();
    // solo se lanzó la primera
    b.esperar("primera lanzada", || b.llamadas().len() == 1);
    std::thread::sleep(Duration::from_millis(200));
    assert_eq!(b.llamadas().len(), 1);
    let cola = b.tareas.cola();
    assert_eq!(cola.len(), 2);
    assert_eq!(cola[0]["tipo"], "previa");
    assert_eq!(cola[0]["texto"], "Previa 540p");
    assert_eq!(cola[1]["tipo"], "final");
    assert_ne!(cola[0]["id"], cola[1]["id"]);
    // y cada cambio de la cola se avisa a la página
    let avisos = b.de("tarea-cola");
    assert_eq!(avisos.len(), 2);
    assert_eq!(avisos[1]["cola"], json!(cola));
}

#[test]
fn los_ligeros_no_se_encolan() {
    let b = banco("cola-ligeros", "lento");
    b.lanzar("previa").unwrap();
    assert_eq!(b.encolar("ligeros").unwrap_err(), "ya hay una tarea en curso");
    assert!(b.tareas.cola().is_empty());
}

#[test]
fn con_ligeros_en_curso_la_previa_y_la_final_no_se_encolan_ni_preguntan() {
    let b = banco("cola-tras-ligeros", "lento");
    b.lanzar("ligeros").unwrap();
    assert_eq!(b.encolar("previa").unwrap_err(), "ya hay una tarea en curso");
    let preguntado = Mutex::new(false);
    let r = b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", false, None, &|_| {
        *preguntado.lock().unwrap() = true;
        true
    });
    assert_eq!(r.unwrap_err(), "ya hay una tarea en curso");
    assert!(!*preguntado.lock().unwrap(), "no debe mostrar el diálogo");
    assert!(b.tareas.cola().is_empty());
    assert!(b.de("tarea-cola").is_empty());
}

#[test]
fn al_acabar_arranca_la_siguiente_en_orden() {
    let b = banco("cola-fifo", "lento");
    b.lanzar("previa").unwrap();
    b.encolar("previa").unwrap();
    let o = OpcionesExportar { segmento: Some("dia1".into()), ..op("4k", "segmento", &["miniaturas"]) };
    b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", false, Some(&o), &|_| true).unwrap();
    assert_eq!(b.tareas.cola()[1]["texto"], "Exportación 4K · segmento «dia1» · miniaturas");
    // las que quedan acaban solas; la primera, cancelándola
    b.esperar("primer evento", || !b.de("tarea-progreso").is_empty());
    b.modo("ok");
    b.tareas.cancelar();
    assert_eq!(b.fin(1, 10)["error"], "cancelado");
    // cancelar la en curso arranca la siguiente, y esa la otra
    let f2 = b.fin(2, 10);
    assert_eq!((f2["tipo"].as_str(), f2["ok"].as_bool()), (Some("previa"), Some(true)));
    let f3 = b.fin(3, 10);
    assert_eq!((f3["tipo"].as_str(), f3["ok"].as_bool()), (Some("final"), Some(true)));
    let l = b.llamadas();
    assert_eq!(l.len(), 3);
    assert_eq!(l[1]["args"], json!(["montar", "--baja", "--progreso"]));
    assert_eq!(
        l[2]["args"],
        json!(["final", "--confirmado", "--perfil", "4k", "--segmento=dia1", "--extras", "miniaturas", "--progreso"])
    );
    b.esperar("sin tarea", || b.tareas.en_curso().is_none());
    assert!(b.tareas.cola().is_empty());
    assert_eq!(b.de("tarea-cola").last().unwrap()["cola"], json!([]));
}

#[test]
fn cambiar_de_proyecto_vacia_la_cola_sin_arrancar_nada() {
    let b = banco("cola-cambio", "lento");
    b.lanzar("previa").unwrap();
    b.encolar("previa").unwrap();
    b.encolar("previa").unwrap();
    b.esperar("primer evento", || !b.de("tarea-progreso").is_empty());
    b.puente.cambiar(Cambio::Proyecto(b.d.join("B/montaje")));
    assert_eq!(b.fin(1, 10)["error"], "cancelado");
    std::thread::sleep(Duration::from_millis(500));
    assert_eq!(b.llamadas().len(), 1, "no debe arrancar la siguiente");
    assert!(b.tareas.cola().is_empty());
    assert!(b.tareas.en_curso().is_none());
    assert_eq!(b.de("tarea-fin").len(), 1);
}

#[test]
fn la_final_rechazada_no_se_encola_y_el_texto_cuenta_las_de_delante() {
    let b = banco("cola-no", "lento");
    b.lanzar("previa").unwrap();
    let textos = Mutex::new(Vec::new());
    let r = b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", false, None, &|t| {
        textos.lock().unwrap().push(t.to_string());
        false
    });
    assert!(r.is_err());
    assert!(b.tareas.cola().is_empty());
    // con una en curso hay una de delante; con otra en cola, dos
    b.encolar("previa").unwrap();
    let _ = b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", true, None, &|t| {
        textos.lock().unwrap().push(t.to_string());
        false
    });
    let t = textos.lock().unwrap().clone();
    assert!(t[0].ends_with("Tarda bastante. ¿Seguro? Se compilará cuando acabe la tarea de delante."), "{}", t[0]);
    assert!(t[1].ends_with("Se compilará cuando acaben las 2 tareas de delante."), "{}", t[1]);
    assert!(t[1].contains("No has visto una previa"));
    assert_eq!(b.tareas.cola().len(), 1);
    // sin nada en marcha, el texto es el de siempre
    let b2 = banco("cola-no2", "ok");
    let _ = b2.tareas.iniciar_confirmado(b2.emisor(), "final", "Picos", false, None, &|t| {
        assert!(!t.contains("Se compilará"));
        false
    });
}

#[test]
fn la_cola_tiene_tope_de_ocho() {
    let b = banco("cola-tope", "lento");
    b.lanzar("previa").unwrap();
    for _ in 0..8 {
        b.encolar("final").unwrap();
    }
    assert_eq!(b.tareas.cola().len(), 8);
    assert_eq!(b.encolar("previa").unwrap_err(), "la cola está llena (8 tareas)");
    // la final ni siquiera pregunta
    let r = b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", false, None, &|_| panic!("sin diálogo"));
    assert_eq!(r.unwrap_err(), "la cola está llena (8 tareas)");
    assert_eq!(b.tareas.cola().len(), 8);
}

#[test]
fn quitar_de_cola_quita_solo_esa() {
    let b = banco("cola-quitar", "lento");
    b.lanzar("previa").unwrap();
    b.encolar("previa").unwrap();
    b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", false, None, &|_| true).unwrap();
    let cola = b.tareas.cola();
    let (id_previa, id_final) = (cola[0]["id"].as_u64().unwrap(), cola[1]["id"].as_u64().unwrap());
    assert!(b.tareas.quitar_de_cola(id_previa));
    assert!(!b.tareas.quitar_de_cola(id_previa), "ya no está");
    assert!(!b.tareas.quitar_de_cola(9999));
    let cola = b.tareas.cola();
    assert_eq!(cola.len(), 1);
    assert_eq!(cola[0]["id"].as_u64().unwrap(), id_final);
    assert_eq!(b.de("tarea-cola").last().unwrap()["cola"], json!(cola));
    // al acabar la primera arranca la final y no la previa quitada
    b.esperar("primer evento", || !b.de("tarea-progreso").is_empty());
    b.modo("ok");
    b.tareas.cancelar();
    assert_eq!(b.fin(1, 10)["error"], "cancelado");
    assert_eq!(b.fin(2, 10)["tipo"], "final");
    assert_eq!(b.llamadas().len(), 2);
}

#[test]
fn si_la_siguiente_no_se_puede_lanzar_se_avisa_y_se_prueba_la_otra() {
    let b = banco("cola-falla", "lento");
    b.lanzar("previa").unwrap();
    b.encolar("previa").unwrap();
    b.encolar("final").unwrap();
    b.esperar("primer evento", || !b.de("tarea-progreso").is_empty());
    // sin ejecutable ninguna sale bien: cada una da su error y la cola se vacía
    fs::remove_file(b.d.join("montador/bin/montador")).unwrap();
    b.tareas.cancelar();
    assert_eq!(b.fin(1, 10)["error"], "cancelado");
    let f2 = b.fin(2, 10);
    assert_eq!((f2["tipo"].as_str(), f2["ok"].as_bool()), (Some("previa"), Some(false)));
    assert!(!f2["error"].as_str().unwrap().is_empty());
    assert_eq!(b.fin(3, 10)["ok"], false);
    assert!(b.tareas.cola().is_empty());
    assert!(b.tareas.en_curso().is_none());
}

#[test]
fn el_texto_de_una_tarea_en_la_cola() {
    assert_eq!(tareas::texto_de_tarea("previa", None), "Previa 540p");
    assert_eq!(tareas::texto_de_tarea("final", None), "Versión final");
    assert_eq!(tareas::texto_de_tarea("final", Some(&op("1080", "todo", &[]))), "Exportación 1080p · todo el montaje");
    assert_eq!(
        tareas::texto_de_tarea("final", Some(&op("1080", "todo", &["movil", "copia1080"]))),
        "Exportación 1080p · todo el montaje · copia 1080p · versión de móvil"
    );
    assert_eq!(tareas::texto_de_tarea("final", Some(&tramo(0.0, 61.0))), "Exportación 1080p · tramo 0:00–1:01");
}

#[test]
fn encolar_mientras_cancela_un_cambio_de_proyecto_no_arranca_nada() {
    // con TERM ignorado el cambio espera ~3 s a la en curso: en ese rato la página aún puede pedir compilar
    let b = Arc::new(banco("cola-carrera", "terco"));
    fs::create_dir_all(b.d.join("B/montaje")).unwrap();
    b.lanzar("previa").unwrap();
    b.esperar("primer evento", || !b.de("tarea-progreso").is_empty());
    let b2 = b.clone();
    let cambio = std::thread::spawn(move || b2.puente.cambiar(Cambio::Proyecto(b2.d.join("B/montaje"))));
    std::thread::sleep(Duration::from_millis(500));
    assert!(b.encolar("previa").is_err(), "con el cambio en marcha no se encola");
    assert!(b.tareas.iniciar_confirmado(b.emisor(), "final", "Picos", false, None, &|_| true).is_err());
    cambio.join().unwrap();
    assert_eq!(b.fin(1, 10)["error"], "cancelado");
    std::thread::sleep(Duration::from_millis(500));
    assert_eq!(b.llamadas().len(), 1, "no debe arrancar nada tras el cambio");
    assert!(b.tareas.cola().is_empty());
    assert!(b.tareas.en_curso().is_none());
    // y ya en el proyecto nuevo se vuelve a poder
    b.modo("ok");
    b.lanzar("previa").unwrap();
    assert_eq!(b.fin(2, 10)["ok"], true);
}

#[test]
fn una_previa_esperando_no_se_duplica() {
    let b = banco("cola-previa-unica", "lento");
    b.lanzar("previa").unwrap();
    b.encolar("previa").unwrap();
    b.encolar("previa").unwrap();
    assert_eq!(b.tareas.cola().len(), 1);
    // la final sí se añade, y otra previa tampoco si ya hay una esperando delante
    b.encolar("final").unwrap();
    b.encolar("previa").unwrap();
    assert_eq!(b.tareas.cola().len(), 2);
}

#[test]
fn el_aviso_de_cola_sale_sin_la_que_arranca() {
    let b = banco("cola-aviso", "lento");
    b.lanzar("previa").unwrap();
    b.encolar("previa").unwrap();
    b.esperar("primer evento", || !b.de("tarea-progreso").is_empty());
    b.modo("ok");
    b.tareas.cancelar();
    assert_eq!(b.fin(2, 10)["tipo"], "previa");
    let avisos = b.de("tarea-cola");
    assert_eq!(avisos.last().unwrap()["cola"], json!([]));
}
