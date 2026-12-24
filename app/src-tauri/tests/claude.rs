//! El Claude de la app con un `claude` falso (tests/claude_falso.py): la línea de órdenes exacta, la lectura del
//! stream-json, el tope de acciones, uno a la vez, la sesión que ya no existe, el binario que falta, Parar y el
//! cambio de proyecto.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use montador_app::ajustes::Ajustes;
use montador_app::claude::{self, Claude, Emisor, Evento, Lector, Sesion};
use montador_app::puente::{Cambio, Puente};
use serde_json::{json, Value};

const FALSO: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/claude_falso.py");

struct Banco {
    d: PathBuf,
    claude: Arc<Claude>,
    puente: Arc<Puente>,
    ajustes: Arc<Mutex<Ajustes>>,
    eventos: Arc<Mutex<Vec<(String, Value)>>>,
}

/// Una carpeta con dos proyectos (A y B), un montador y el `claude` falso enlazado con `opciones`.
fn banco(nombre: &str, opciones: &str, pasos: u32) -> Banco {
    let d = std::env::temp_dir().join(format!("montador-claude-{}-{nombre}", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    for p in ["A/montaje", "B/montaje", "montador/bin", "falso"] {
        fs::create_dir_all(d.join(p)).unwrap();
    }
    let d = d.canonicalize().unwrap();
    for p in ["A/montaje", "B/montaje"] {
        fs::write(d.join(p).join("proyecto.json"), "{}").unwrap();
    }
    fs::write(d.join("falso/opciones"), opciones).unwrap();
    std::os::unix::fs::symlink(FALSO, d.join("falso/claude")).unwrap();
    std::os::unix::fs::symlink(FALSO, d.join("montador/bin/montador")).unwrap();
    let ajustes = Arc::new(Mutex::new(Ajustes { claude: d.join("falso/claude"), pasos_claude: pasos, ..Ajustes::default() }));
    let puente = Arc::new(Puente::new(d.join("montador")));
    puente.cambiar(Cambio::Proyecto(d.join("A/montaje")));
    let claude = Claude::new(puente.clone(), ajustes.clone(), d.join("ajustes.json"));
    Banco { d, claude, puente, ajustes, eventos: Default::default() }
}

impl Banco {
    fn emisor(&self) -> Emisor {
        let ev = self.eventos.clone();
        Arc::new(move |nombre: &str, carga: Value| ev.lock().unwrap().push((nombre.to_string(), carga)))
    }

    fn enviar(&self, texto: &str) -> Result<(), String> {
        self.claude.enviar(self.emisor(), texto.to_string(), json!({"seleccion": []}), json!([]))
    }

    /// Espera al `n`-ésimo `claude-fin` (como mucho 10 s) y lo devuelve.
    fn fin(&self, n: usize) -> Value {
        let hasta = Instant::now() + Duration::from_secs(10);
        loop {
            let fines: Vec<Value> =
                self.eventos.lock().unwrap().iter().filter(|(e, _)| e == "claude-fin").map(|(_, c)| c.clone()).collect();
            if fines.len() >= n {
                return fines[n - 1].clone();
            }
            assert!(Instant::now() < hasta, "no llega claude-fin: {:?}", self.eventos.lock().unwrap());
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    fn de(&self, nombre: &str) -> Vec<Value> {
        self.eventos.lock().unwrap().iter().filter(|(e, _)| e == nombre).map(|(_, c)| c.clone()).collect()
    }

    fn llamadas(&self) -> Vec<Value> {
        fs::read_to_string(self.d.join("falso/llamadas"))
            .unwrap_or_default()
            .lines()
            .map(|l| serde_json::from_str(l).unwrap())
            .collect()
    }

    /// Espera a que el falso haya arrancado `n` veces.
    fn esperar_llamadas(&self, n: usize) -> Vec<Value> {
        let hasta = Instant::now() + Duration::from_secs(10);
        loop {
            let l = self.llamadas();
            if l.len() >= n {
                return l;
            }
            assert!(Instant::now() < hasta, "el falso no arranca");
            std::thread::sleep(Duration::from_millis(20));
        }
    }
}

fn vivo(pid: i64) -> bool {
    // un proceso zombi ya ha terminado
    fs::read_to_string(format!("/proc/{pid}/stat")).is_ok_and(|s| !s.split(' ').nth(2).is_some_and(|e| e == "Z"))
}

fn esperar_muerto(pid: i64) {
    let hasta = Instant::now() + Duration::from_secs(5);
    while vivo(pid) {
        assert!(Instant::now() < hasta, "el proceso {pid} sigue vivo");
        std::thread::sleep(Duration::from_millis(20));
    }
}

#[test]
fn argumentos_exactos_nueva_y_resume() {
    let m = Path::new("/opt/montador");
    let comun = |sesion: [&str; 2]| -> Vec<String> {
        let mut v = vec![
            "-p", "--model", "sonnet", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            "--append-system-prompt-file", "/opt/montador/montador/claude/linea.md",
            "--permission-mode", "dontAsk", "--tools", "Bash",
            "--allowedTools", "Bash(montador linea:*)", "Bash(montador trozo:*)", "Bash(montador segmento:*)",
            "Bash(montador deshacer:*)", "Bash(montador rehacer:*)", "Bash(montador foto:*)", "Bash(montador aspecto:*)",
            "Bash(montador version lista:*)", "Bash(montador version guardar:*)", "Bash(montador version volver:*)",
            "--strict-mcp-config", "--setting-sources", "project", "--disable-slash-commands",
            "--system-prompt-snapshot", "off",
        ];
        v.extend(sesion);
        v.into_iter().map(String::from).collect()
    };
    let u = "0b8f6a52-4c1e-4c7a-9d3e-2f1a0b9c8d7e";
    assert_eq!(claude::argumentos(m, &Sesion { uuid: u.into(), nueva: true }), comun(["--session-id", u]));
    assert_eq!(claude::argumentos(m, &Sesion { uuid: u.into(), nueva: false }), comun(["--resume", u]));
    let a = claude::argumentos(m, &Sesion { uuid: u.into(), nueva: true });
    assert!(!a.iter().any(|x| x == "--bare" || x.contains("dangerously") || x == "bypassPermissions"));
}

#[test]
fn argumentos_interactivos_exactos() {
    let m = Path::new("/opt/montador");
    let comun = |sesion: [&str; 2]| -> Vec<String> {
        let mut v = vec![
            "--model", "sonnet",
            "--append-system-prompt-file", "/opt/montador/montador/claude/linea.md",
            "--permission-mode", "dontAsk", "--tools", "Bash",
            "--allowedTools", "Bash(montador linea:*)", "Bash(montador trozo:*)", "Bash(montador segmento:*)",
            "Bash(montador deshacer:*)", "Bash(montador rehacer:*)", "Bash(montador foto:*)", "Bash(montador aspecto:*)",
            "Bash(montador version lista:*)", "Bash(montador version guardar:*)", "Bash(montador version volver:*)",
            "--strict-mcp-config", "--setting-sources", "project", "--disable-slash-commands",
            "--system-prompt-snapshot", "off",
        ];
        v.extend(sesion);
        v.into_iter().map(String::from).collect()
    };
    let u = "0b8f6a52-4c1e-4c7a-9d3e-2f1a0b9c8d7e";
    assert_eq!(claude::argumentos_interactivos(m, &Sesion { uuid: u.into(), nueva: true }), comun(["--session-id", u]));
    assert_eq!(claude::argumentos_interactivos(m, &Sesion { uuid: u.into(), nueva: false }), comun(["--resume", u]));
}

#[test]
fn eleccion_del_emulador_de_terminal() {
    assert_eq!(claude::elegir_terminal(&["ptyxis", "gnome-terminal", "x-terminal-emulator"]), Some("x-terminal-emulator"));
    assert_eq!(claude::elegir_terminal(&["ptyxis", "gnome-terminal"]), Some("gnome-terminal"));
    assert_eq!(claude::elegir_terminal(&["ptyxis", "xterm"]), Some("ptyxis"));
    assert_eq!(claude::elegir_terminal(&["xterm"]), None);
    assert_eq!(claude::elegir_terminal(&[]), None);
    let o = vec!["env".to_string(), "claude".to_string()];
    assert_eq!(claude::argumentos_terminal("x-terminal-emulator", &o), ["-e", "env", "claude"]);
    assert_eq!(claude::argumentos_terminal("gnome-terminal", &o), ["--", "env", "claude"]);
    assert_eq!(claude::argumentos_terminal("ptyxis", &o), ["--", "env", "claude"]);
}

#[test]
fn orden_de_la_conversacion_sin_claves_ni_lote() {
    let s = Sesion { uuid: "u".into(), nueva: false };
    let o = claude::orden_conversacion(Path::new("/bin/claude"), Path::new("/opt/montador"), Path::new("/p/montaje"), &s);
    assert_eq!(&o[..7], ["sh", "-c", claude::GUION_TERMINAL, "sh", "env", "-C", "/p/montaje"]);
    assert!(o.iter().any(|x| x == "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1"));
    assert!(o.iter().any(|x| x == "CLAUDE_CODE_DISABLE_CLAUDE_MDS=1"));
    for k in claude::ENTORNO_QUITADO {
        let i = o.iter().position(|x| x == k).expect(k);
        assert_eq!(o[i - 1], "-u");
    }
    assert!(o.iter().any(|x| x.starts_with("PATH=/opt/montador/bin:")));
    assert!(!o.iter().any(|x| x.contains("MONTADOR_LOTE")));
    // encerrado en su proyecto y sin poder forzar (la ruta no existe: se queda como está)
    assert!(o.iter().any(|x| x == "MONTADOR_PROYECTO_FIJO=/p/montaje"));
    assert!(o.iter().any(|x| x == "MONTADOR_SIN_FORZAR=1"));
    let i = o.iter().position(|x| x == "/bin/claude").unwrap();
    assert_eq!(o[i + 1..], claude::argumentos_interactivos(Path::new("/opt/montador"), &s)[..]);
    assert!(!o.iter().any(|x| x == "-p"));
}

#[test]
fn la_terminal_envuelve_a_claude_con_un_guion_constante() {
    let s = Sesion { uuid: "u".into(), nueva: false };
    // rutas con apóstrofos y comillas: solo pueden aparecer como parámetros, nunca en el guion
    let raro = Path::new("/p/Picos de Europa 26'/mon\"taje; rm -rf $HOME");
    let o = claude::orden_conversacion(Path::new("/bin/claude"), Path::new("/opt/mon'tador"), raro, &s);
    assert_eq!(o[..2], ["sh", "-c"]);
    assert_eq!(o[2], claude::GUION_TERMINAL);
    assert_eq!(o[3], "sh"); // $0
    assert_eq!(o[4], "env");
    assert!(claude::GUION_TERMINAL.contains("\"$@\""));
    assert!(claude::GUION_TERMINAL.contains("read _"));
    for dato in [raro.to_str().unwrap(), "/opt/mon'tador/bin", "/bin/claude"] {
        assert!(!o[2].contains(dato), "{dato} está en el guion");
        assert!(o[3..].iter().any(|x| x.contains(dato)), "{dato} no llega como argumento");
    }
    // y el guion de verdad funciona: pasa los argumentos tal cual, y avisa si falla
    let ok = Command::new("sh").args(["-c", claude::GUION_TERMINAL, "sh", "printf", "%s", "a b'c"]).output().unwrap();
    assert_eq!(String::from_utf8_lossy(&ok.stdout), "a b'c");
    let mal = Command::new("sh")
        .args(["-c", claude::GUION_TERMINAL, "sh", "sh", "-c", "exit 3"])
        .stdin(Stdio::null())
        .output()
        .unwrap();
    assert!(String::from_utf8_lossy(&mal.stdout).contains("claude terminó con error 3"));
}

#[test]
fn entorno_con_el_bin_del_montador_delante_y_el_lote() {
    let e = claude::entorno(Path::new("/opt/montador"), Path::new("/p/montaje"), "claude-1");
    let v = |k: &str| e.iter().find(|(n, _)| n == k).map(|(_, v)| v.clone());
    assert_eq!(v("MONTADOR_PROYECTO_FIJO").as_deref(), Some("/p/montaje"));
    assert_eq!(v("MONTADOR_SIN_FORZAR").as_deref(), Some("1"));
    assert!(v("PATH").unwrap().starts_with("/opt/montador/bin:"));
    assert_eq!(v("MONTADOR_LOTE").as_deref(), Some("claude-1"));
    assert_eq!(v("CLAUDE_CODE_DISABLE_AUTO_MEMORY").as_deref(), Some("1"));
    assert_eq!(v("CLAUDE_CODE_DISABLE_CLAUDE_MDS").as_deref(), Some("1"));
    assert_eq!(v("MONTADOR_PYTHON"), std::env::var("MONTADOR_PYTHON").ok());
}

#[test]
fn el_hijo_no_hereda_claves_de_api() {
    assert!(claude::ENTORNO_QUITADO.contains(&"ANTHROPIC_API_KEY"));
    assert!(claude::ENTORNO_QUITADO.contains(&"ANTHROPIC_AUTH_TOKEN"));
    for k in ["ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_FOUNDRY", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX"] {
        assert!(claude::ENTORNO_QUITADO.contains(&k), "{k}");
    }
    std::env::set_var("PRUEBA_CLAVES", claude::ENTORNO_QUITADO.join(","));
    for k in claude::ENTORNO_QUITADO {
        std::env::set_var(k, "valor-prueba");
    }
    let b = banco("sinclaves", "--modo texto", 25);
    b.enviar("hola").unwrap();
    b.fin(1);
    for k in claude::ENTORNO_QUITADO {
        std::env::remove_var(k);
    }
    std::env::remove_var("PRUEBA_CLAVES");
    let ll = b.llamadas();
    assert_eq!(ll.len(), 1);
    for k in claude::ENTORNO_QUITADO {
        assert!(ll[0]["env_api"][k].is_null(), "{k} llegó al hijo");
    }
}

#[test]
fn el_hijo_lleva_sin_memoria_ni_claude_md() {
    let b = banco("sinmemoria", "--modo texto", 25);
    b.enviar("hola").unwrap();
    b.fin(1);
    let ll = b.llamadas();
    assert_eq!(ll[0]["env_puesto"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"], json!("1"));
    assert_eq!(ll[0]["env_puesto"]["CLAUDE_CODE_DISABLE_CLAUDE_MDS"], json!("1"));
}

#[test]
fn un_lote_que_vuelve_a_como_estaba_no_cuenta_como_ediciones() {
    let b = banco("lotevacio", "--modo lote-vacio", 25);
    b.enviar("haz y deshaz").unwrap();
    let fin = b.fin(1);
    assert_eq!(fin["ok"], json!(true));
    assert_eq!(fin["ediciones"], json!(false), "{fin}");
    assert_eq!(fin["lote"], json!(null));
}

#[test]
fn lote_con_cambios_lee_el_lote_json() {
    let d = std::env::temp_dir().join(format!("montador-lotejson-{}", std::process::id()));
    fs::create_dir_all(&d).unwrap();
    let f = d.join("lote.json");
    assert!(!claude::lote_con_cambios(&f)); // no existe
    fs::write(&f, "no es json").unwrap();
    assert!(!claude::lote_con_cambios(&f));
    fs::write(&f, r#"{"ficheros": {}}"#).unwrap();
    assert!(!claude::lote_con_cambios(&f));
    fs::write(&f, r#"{"ficheros": {"a": {"antes": "x", "despues": "x"}, "b": {"antes": null, "despues": "y"}}}"#).unwrap();
    assert!(claude::lote_con_cambios(&f));
    fs::remove_dir_all(&d).unwrap();
}

#[test]
fn uuid_nuevo_es_un_v4() {
    let u = claude::uuid_nuevo();
    assert_eq!(u.len(), 36);
    assert_eq!(&u[14..15], "4");
    assert!(matches!(&u[19..20], "8" | "9" | "a" | "b"));
    assert_ne!(u, claude::uuid_nuevo());
}

fn grabar(modo: &str) -> Vec<String> {
    let d = std::env::temp_dir().join(format!("montador-claude-{}-grabar-{modo}", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    fs::create_dir_all(&d).unwrap();
    let out = Command::new("python3")
        .arg(FALSO)
        .args(["--modo", modo, "-p", "--session-id", "u-1"])
        .current_dir(&d)
        .env("MONTADOR_LOTE", "lote-grabado")
        .stdin(Stdio::null())
        .output()
        .unwrap();
    let _ = fs::remove_dir_all(&d);
    String::from_utf8(out.stdout).unwrap().lines().map(String::from).collect()
}

#[test]
fn leer_linea_texto_accion_fin() {
    // texto: los trozos (text_delta) una vez; el mensaje completo no lo repite
    let mut l = Lector::default();
    let ev: Vec<Evento> = grabar("texto").iter().flat_map(|x| l.leer_linea(x)).collect();
    assert_eq!(
        ev,
        vec![
            Evento::Texto("Hola: ".into()),
            Evento::Texto("no hay nada ".into()),
            Evento::Texto("seleccionado.".into()),
            Evento::Fin { ok: true, ediciones: false, mensaje: None },
        ]
    );
    assert_eq!(l.coste, Some(0.0123));
    assert_eq!(l.pasos, 0);

    // acciones: primero «empieza» con la orden; luego la orden, su resultado (entero si cabe) y sus datos
    let mut l = Lector::default();
    let ev: Vec<Evento> = grabar("acciones").iter().flat_map(|x| l.leer_linea(x)).collect();
    assert_eq!(ev[0], Evento::Empieza { orden: "montador trozo duracion dia1/GX011147.MP4@11.9 2 --json".into() });
    let Evento::Accion { orden, resultado, datos } = &ev[1] else { panic!("{ev:?}") };
    assert_eq!(orden, "montador trozo duracion dia1/GX011147.MP4@11.9 2 --json");
    assert!(resultado.chars().count() > 400 && resultado.chars().count() <= 2000);
    assert!(resultado.starts_with("{\"ref\": \"dia1/GX011147.MP4@11.9\""));
    assert_eq!(datos["tipo"], json!("trozo duracion"));
    assert_eq!(datos["ok"], json!(true));
    assert_eq!(l.pasos, 1);
    assert!(matches!(ev.last(), Some(Evento::Fin { ok: true, .. })));

    // forma real (claude 2.1.309): texto, acción y más texto en mensajes distintos: un párrafo entre medias
    let mut l = Lector::default();
    let delta = |t: &str| format!(r#"{{"type":"stream_event","event":{{"type":"content_block_delta","index":0,"delta":{{"type":"text_delta","text":{t:?}}}}}}}"#);
    let uso = r#"{"type":"assistant","message":{"content":[{"type":"tool_use","id":"toolu_1","name":"Bash","input":{"command":"montador linea --json"}}]}}"#;
    let mut ev = l.leer_linea(&delta("Miro la línea."));
    ev.extend(l.leer_linea(uso));
    ev.extend(l.leer_linea(&delta("Ya la veo")));
    ev.extend(l.leer_linea(&delta(".")));
    assert_eq!(
        ev,
        vec![
            Evento::Texto("Miro la línea.".into()),
            Evento::Empieza { orden: "montador linea --json".into() },
            Evento::Texto("\n\nYa la veo".into()),
            Evento::Texto(".".into())
        ]
    );

    // un mensaje sin text_delta (sin --include-partial-messages) sí da el texto
    let mut l = Lector::default();
    let t = r#"{"type":"assistant","message":{"content":[{"type":"text","text":"Hola"}]}}"#;
    assert_eq!(l.leer_linea(t), vec![Evento::Texto("Hola".into())]);

    // lo desconocido o roto se ignora
    let mut l = Lector::default();
    assert!(l.leer_linea("no es json").is_empty());
    assert!(l.leer_linea(r#"{"type":"system","subtype":"init"}"#).is_empty());
    assert!(l.leer_linea(r#"{"type":"rate_limit_event"}"#).is_empty());
    // result con error: Fin con el mensaje
    let r = r#"{"type":"result","subtype":"error_during_execution","is_error":true,"errors":["No conversation found with session ID: x"]}"#;
    assert_eq!(
        l.leer_linea(r),
        vec![Evento::Fin { ok: false, ediciones: false, mensaje: Some("No conversation found with session ID: x".into()) }]
    );
    assert!(l.sin_sesion);
}

#[test]
fn encargo_completo_mensaje_lote_ediciones_e_historial() {
    let b = banco("completo", "--modo acciones", 25);
    b.enviar("acorta esto a 2 s").unwrap();
    let fin = b.fin(1);
    assert_eq!(fin["ok"], json!(true));
    assert_eq!(fin["ediciones"], json!(true));
    assert_eq!(fin["coste"], json!(0.0123));
    let ll = b.llamadas();
    assert_eq!(ll.len(), 1);
    assert_eq!(ll[0]["stdin"], json!("<seleccion>{\"seleccion\":[]}</seleccion>\nEncargo: acorta esto a 2 s"));
    assert_eq!(ll[0]["cwd"], json!(b.d.join("A/montaje")));
    let lote = ll[0]["lote"].as_str().unwrap().to_string();
    assert_eq!(fin["lote"], json!(lote));
    let args: Vec<String> = serde_json::from_value(ll[0]["args"].clone()).unwrap();
    assert_eq!(args[args.len() - 2], "--session-id");
    // la sesión queda en los ajustes (y guardada)
    let uuid = b.ajustes.lock().unwrap().sesiones_claude[&b.d.join("A/montaje").to_string_lossy().into_owned()].clone();
    assert_eq!(args[args.len() - 1], uuid);
    let guardados: Value = serde_json::from_slice(&fs::read(b.d.join("ajustes.json")).unwrap()).unwrap();
    assert_eq!(guardados["sesiones_claude"][b.d.join("A/montaje").to_string_lossy().as_ref()], json!(uuid));
    assert_eq!(b.de("claude-accion").len(), 1);
    assert!(!b.de("claude-texto").is_empty());
    // historial: el encargo y la respuesta, con sus acciones
    let h = b.claude.historial();
    let h = h.as_array().unwrap();
    assert_eq!(h.len(), 2);
    assert_eq!(h[0]["rol"], json!("arturo"));
    assert_eq!(h[0]["texto"], json!("acorta esto a 2 s"));
    assert_eq!(h[1]["rol"], json!("claude"));
    assert_eq!(h[1]["texto"], json!("Listo: el trozo dura ahora 2 s."));
    assert_eq!(h[1]["acciones"].as_array().unwrap().len(), 1);
    assert!(h[1]["fecha"].as_str().unwrap().len() >= 19);
    assert!(b.d.join("A/montaje/.cache/claude/historial.json").is_file());
    // el segundo encargo reanuda la misma conversación
    b.enviar("ahora un poco más corto").unwrap();
    b.fin(2);
    let args: Vec<String> = serde_json::from_value(b.llamadas()[1]["args"].clone()).unwrap();
    assert_eq!(args[args.len() - 2..], ["--resume".to_string(), uuid.clone()]);
    // «Nueva conversación»: otro uuid y --session-id
    b.claude.nueva();
    b.enviar("otra cosa").unwrap();
    b.fin(3);
    let args: Vec<String> = serde_json::from_value(b.llamadas()[2]["args"].clone()).unwrap();
    assert_eq!(args[args.len() - 2], "--session-id");
    assert_ne!(args[args.len() - 1], uuid);
}

#[test]
fn tope_de_pasos_corta() {
    let b = banco("tope", "--modo bucle", 3);
    b.enviar("haz algo").unwrap();
    let fin = b.fin(1);
    assert_eq!(fin["ok"], json!(false));
    assert!(fin["mensaje"].as_str().unwrap().contains("tope"), "{fin}");
    assert!(fin["mensaje"].as_str().unwrap().contains("Archivo › Pasos de Claude por encargo"), "{fin}");
    // como mucho las 3 acciones permitidas llegan a la página
    assert!(b.de("claude-accion").len() <= 3);
    let pid = b.llamadas()[0]["pid"].as_i64().unwrap();
    esperar_muerto(pid);
    // y se puede volver a enviar
    assert!(b.claude.en_curso().is_none());
}

#[test]
fn uno_a_la_vez() {
    let b = banco("uno", "--modo lento", 25);
    b.enviar("primero").unwrap();
    assert_eq!(b.enviar("segundo"), Err("ya hay un encargo en curso".to_string()));
    b.esperar_llamadas(1);
    assert_eq!(b.enviar("tercero"), Err("ya hay un encargo en curso".to_string()));
    b.claude.parar();
    b.fin(1);
    assert_eq!(b.llamadas().len(), 1);
    // acabado el primero, se puede otro
    b.enviar("cuarto").unwrap();
    b.esperar_llamadas(2);
    b.claude.parar();
}

#[test]
fn resume_inexistente_reintenta_nueva() {
    let b = banco("resume", "--modo texto", 25);
    let clave = b.d.join("A/montaje").to_string_lossy().into_owned();
    // una conversación guardada que el `claude` ya no tiene
    b.ajustes.lock().unwrap().sesiones_claude.insert(clave.clone(), "11111111-2222-4333-8444-555555555555".into());
    b.enviar("hola").unwrap();
    let fin = b.fin(1);
    assert_eq!(fin["ok"], json!(true), "{fin}");
    assert_eq!(b.de("claude-fin").len(), 1);
    let ll = b.llamadas();
    assert_eq!(ll.len(), 2);
    let a0: Vec<String> = serde_json::from_value(ll[0]["args"].clone()).unwrap();
    let a1: Vec<String> = serde_json::from_value(ll[1]["args"].clone()).unwrap();
    assert_eq!(a0[a0.len() - 2..], ["--resume".to_string(), "11111111-2222-4333-8444-555555555555".to_string()]);
    assert_eq!(a1[a1.len() - 2], "--session-id");
    let nuevo = b.ajustes.lock().unwrap().sesiones_claude[&clave].clone();
    assert_eq!(a1[a1.len() - 1], nuevo);
    assert_ne!(nuevo, "11111111-2222-4333-8444-555555555555");
    assert_eq!(ll[0]["stdin"], ll[1]["stdin"]);
    let textos = b.de("claude-texto");
    assert_eq!(textos[0]["texto"], json!(claude::NOTA_NUEVA));
    assert!(claude::NOTA_NUEVA.contains("ya no existe"));

    // si la nueva también falla (error-sesion falla todo --resume, pero no --session-id) no hay bucle: un solo
    // reintento
    let b = banco("resume2", "--modo error-sesion", 25);
    b.ajustes.lock().unwrap().sesiones_claude.insert(clave_de(&b), "u-viejo".into());
    b.enviar("hola").unwrap();
    assert_eq!(b.fin(1)["ok"], json!(true));
    assert_eq!(b.llamadas().len(), 2);
}

fn clave_de(b: &Banco) -> String {
    b.d.join("A/montaje").to_string_lossy().into_owned()
}

#[test]
fn sin_binario_mensaje_claro() {
    let b = banco("sin", "--modo texto", 25);
    let ruta = b.d.join("no-esta/claude");
    b.ajustes.lock().unwrap().claude = ruta.clone();
    b.enviar("hola").unwrap();
    let fin = b.fin(1);
    assert_eq!(fin["ok"], json!(false));
    assert_eq!(fin["mensaje"], json!(format!("no encuentro claude en {}; ajústalo en Preferencias", ruta.display())));
    assert!(b.claude.en_curso().is_none());
}

#[test]
fn parar_mata_el_proceso() {
    let b = banco("parar", "--modo lento", 25);
    b.enviar("tarda").unwrap();
    let pid = b.esperar_llamadas(1)[0]["pid"].as_i64().unwrap();
    assert!(vivo(pid));
    let t = Instant::now();
    b.claude.parar();
    assert!(t.elapsed() < Duration::from_secs(5));
    esperar_muerto(pid);
    let fin = b.fin(1);
    assert_eq!(fin["ok"], json!(false));
    assert!(b.claude.en_curso().is_none());
    // parar sin encargo no hace nada
    b.claude.parar();
}

#[test]
fn cambiar_de_proyecto_para_el_encargo() {
    let b = banco("cambiar", "--modo lento", 25);
    b.enviar("tarda").unwrap();
    let pid = b.esperar_llamadas(1)[0]["pid"].as_i64().unwrap();
    b.puente.cambiar(Cambio::Proyecto(b.d.join("B/montaje")));
    // al volver de cambiar el encargo ya está parado: no puede escribir en B
    assert!(!vivo(pid));
    assert!(b.claude.en_curso().is_none());
    assert_eq!(b.fin(1)["ok"], json!(false));
    // el historial es el de A
    assert!(b.d.join("A/montaje/.cache/claude/historial.json").is_file());
    assert!(!b.d.join("B/montaje/.cache").exists());
    // y al salir también
    b.enviar("otro").unwrap();
    let pid = b.esperar_llamadas(2)[1]["pid"].as_i64().unwrap();
    assert_eq!(b.llamadas()[1]["cwd"], json!(b.d.join("B/montaje")));
    b.puente.cerrar();
    assert!(!vivo(pid));
}

#[test]
fn deshacer_avisa_si_pisa_y_deja_la_nota_para_el_siguiente_encargo() {
    let b = banco("deshacer", "--modo acciones", 25);
    b.enviar("acorta esto").unwrap();
    let lote = b.fin(1)["lote"].as_str().unwrap().to_string();
    // alguien cambió el fichero después: no se deshace sin forzar
    fs::write(b.d.join("A/montaje/pisado"), "").unwrap();
    // aunque la app se hubiera lanzado desde una terminal encerrada, el botón no hereda el encierro de Claude
    std::env::set_var("MONTADOR_SIN_FORZAR", "1");
    std::env::set_var("MONTADOR_PROYECTO_FIJO", "/otro/montaje");
    let r = b.claude.deshacer(false, None).unwrap();
    assert!(r["errores"][0].as_str().unwrap().contains("usa forzar"), "{r}");
    assert_eq!(r["necesita_forzar"], json!(true));
    assert!(b.d.join("A/montaje/.cache/deshacer").join(&lote).is_dir());
    let r = b.claude.deshacer(true, None).unwrap();
    std::env::remove_var("MONTADOR_SIN_FORZAR");
    std::env::remove_var("MONTADOR_PROYECTO_FIJO");
    assert_eq!(r["lote"], json!(lote));
    assert!(!b.d.join("A/montaje/.cache/deshacer").join(&lote).exists());
    // la nota va delante del siguiente encargo (y solo de ese)
    b.enviar("y ahora?").unwrap();
    b.fin(2);
    b.enviar("otra").unwrap();
    b.fin(3);
    let ll = b.llamadas();
    let nota = format!("Nota: se deshizo el lote {lote} (acorta esto)\n<seleccion>");
    assert!(ll[1]["stdin"].as_str().unwrap().starts_with(&nota), "{}", ll[1]["stdin"]);
    assert!(ll[2]["stdin"].as_str().unwrap().starts_with("<seleccion>"));
    // nada que deshacer (los encargos de después también editaron: se quitan sus lotes): errores, sin forzar
    fs::remove_dir_all(b.d.join("A/montaje/.cache/deshacer")).unwrap();
    let r = b.claude.deshacer(false, None).unwrap();
    assert_eq!(r["errores"][0], json!("no hay nada que deshacer"));
    assert_eq!(r["necesita_forzar"], json!(false));
    // historial: la nota de deshacer queda anotada
    let h = b.claude.historial();
    assert!(h.as_array().unwrap().iter().any(|e| e["rol"] == json!("app") && e["texto"].as_str().unwrap().contains(&lote)));
}

#[test]
fn datos_de_ordenes() {
    let d = claude::datos_de(
        "montador trozo ajustar a/B.MP4@1.0 --salida 3 --json",
        r#"{"lote":"x","cambios":[{"ref_antes":"a/B.MP4@1.0","ref":"a/B.MP4@1.0","campos":{"salida_s":{"antes":5,"despues":3}}}],"avisos":["ojo"]}"#,
        false,
    );
    assert_eq!(d["tipo"], json!("trozo ajustar"));
    assert_eq!(d["ok"], json!(true));
    assert_eq!(d["cambios"][0]["campos"]["salida_s"]["despues"], json!(3));
    assert_eq!(d["avisos"], json!(["ojo"]));

    let d = claude::datos_de("montador trozo ajustar a/B.MP4@1.0 --duracion 9 --json", r#"{"errores":["no cabe"]}"#, false);
    assert_eq!(d["ok"], json!(false));
    assert_eq!(d["errores"], json!(["no cabe"]));

    let d = claude::datos_de(
        "montador segmento comprobar dia1 --json",
        r#"{"falta_s":0,"sobra_s":1.2,"avisos":["del segmento"],"errores":[],"tomas":[{"entrada_s":1.5,"salida_s":3.5},{"entrada_s":10,"salida_s":13.05}]}"#,
        false,
    );
    assert_eq!(d["tipo"], json!("segmento comprobar"));
    assert_eq!(d["ok"], json!(true));
    assert_eq!(d["comprobar"], json!({"sid": "dia1", "falta_s": 0, "sobra_s": 1.2, "errores": [], "duracion_s": 5.05}));
    assert!(d.get("avisos").is_none());

    let grande = format!(r#"{{"segmentos":[{}]}}"#, vec!["{\"a\":1}"; 500].join(","));
    assert_eq!(claude::datos_de("montador linea --json", &grande, false), json!({"tipo": "linea", "ok": true}));
    assert_eq!(
        claude::datos_de("montador trozo ver a/B.MP4@1.0 --json", "{}", false),
        json!({"tipo": "trozo ver", "ok": true})
    );

    let d = claude::datos_de("montador trozo voz x on --json", "Permission denied: no está permitido", true);
    assert_eq!(d["ok"], json!(false));
    assert!(d["errores"][0].as_str().unwrap().starts_with("Permission"));

    let d = claude::datos_de("montador trozo voz a/B.MP4@1.0 off --json", r#"{"lote":"x","cambios":[],"avisos":[]}"#, true);
    assert_eq!(d["ok"], json!(false));

    let d = claude::datos_de("montador deshacer --json", r#"{"lote":"x","ficheros":[],"pisados":[]}"#, false);
    assert_eq!(d["tipo"], json!("deshacer"));
}

#[test]
fn deshacer_un_lote_concreto_lo_marca_deshecho() {
    let b = banco("deshacer-lote", "--modo acciones", 25);
    b.enviar("uno").unwrap();
    let l1 = b.fin(1)["lote"].as_str().unwrap().to_string();
    b.enviar("dos").unwrap();
    let l2 = b.fin(2)["lote"].as_str().unwrap().to_string();
    b.enviar("tres").unwrap();
    let l3 = b.fin(3)["lote"].as_str().unwrap().to_string();
    let deshecho = |lote: &str| -> Value {
        let h = b.claude.historial();
        h.as_array().unwrap().iter().find(|e| e["rol"] == json!("claude") && e["lote"] == json!(lote)).unwrap()["deshecho"].clone()
    };
    assert_eq!(deshecho(&l1), json!(false));
    // sin forzar: solo ese encargo
    let r = b.claude.deshacer(false, Some(l2.clone())).unwrap();
    assert_eq!(r["lote"], json!(l2));
    assert!(!b.d.join("A/montaje/.cache/deshacer").join(&l2).exists());
    assert!(b.d.join("A/montaje/.cache/deshacer").join(&l3).is_dir());
    assert_eq!((deshecho(&l1), deshecho(&l2), deshecho(&l3)), (json!(false), json!(true), json!(false)));
    // forzado: ese y todos los de después
    fs::write(b.d.join("A/montaje/pisado"), "").unwrap();
    let r = b.claude.deshacer(false, Some(l1.clone())).unwrap();
    assert_eq!(r["necesita_forzar"], json!(true));
    assert_eq!(deshecho(&l1), json!(false));
    let r = b.claude.deshacer(true, Some(l1.clone())).unwrap();
    assert_eq!(r["lote"], json!(l1));
    assert_eq!((deshecho(&l1), deshecho(&l2), deshecho(&l3)), (json!(true), json!(true), json!(true)));
}

#[test]
fn rehacer_quita_la_marca_y_deja_la_nota() {
    let b = banco("rehacer", "--modo acciones", 25);
    b.enviar("acorta esto").unwrap();
    let lote = b.fin(1)["lote"].as_str().unwrap().to_string();
    let deshecho = || -> Value {
        let h = b.claude.historial();
        h.as_array().unwrap().iter().find(|e| e["rol"] == json!("claude") && e["lote"] == json!(lote)).unwrap()["deshecho"].clone()
    };
    // sin nada deshecho: errores del CLI
    let r = b.claude.rehacer(false).unwrap();
    assert_eq!(r["errores"][0], json!("no hay nada que rehacer"));
    b.claude.deshacer(false, None).unwrap();
    assert_eq!(deshecho(), json!(true));
    // pisado: pide forzar
    fs::write(b.d.join("A/montaje/pisado"), "").unwrap();
    std::env::set_var("MONTADOR_SIN_FORZAR", "1");
    let r = b.claude.rehacer(false).unwrap();
    assert_eq!(r["necesita_forzar"], json!(true), "{r}");
    assert_eq!(deshecho(), json!(true));
    let r = b.claude.rehacer(true).unwrap();
    std::env::remove_var("MONTADOR_SIN_FORZAR");
    assert_eq!(r["lote"], json!(lote));
    assert_eq!(deshecho(), json!(false));
    // la nota del deshacer y la del rehacer van delante del siguiente encargo
    b.enviar("y ahora?").unwrap();
    b.fin(2);
    let stdin = b.llamadas()[1]["stdin"].as_str().unwrap().to_string();
    assert!(stdin.contains(&format!("se deshizo el lote {lote} (acorta esto)")), "{stdin}");
    assert!(stdin.contains(&format!("se rehízo el lote {lote} (acorta esto)")), "{stdin}");
    let h = b.claude.historial();
    assert!(h.as_array().unwrap().iter().any(|e| e["rol"] == json!("app") && e["texto"].as_str().unwrap().contains("se rehízo")));
}

#[test]
fn deshacer_de_claude_cuenta_como_edicion() {
    let b = banco("pila", "--modo pila", 25);
    b.enviar("deshaz lo último").unwrap();
    let fin = b.fin(1);
    assert_eq!(fin["ediciones"], json!(true), "{fin}");
    // el lote propio no existe: no hay nada que deshacer de este encargo
    assert_eq!(fin["lote"], Value::Null);
    let acc = [json!({"datos": {"tipo": "rehacer", "ok": true}})];
    assert!(claude::hizo_pila(&acc));
    assert!(!claude::hizo_pila(&[json!({"datos": {"tipo": "deshacer", "ok": false}})]));
    assert!(!claude::hizo_pila(&[json!({"datos": {"tipo": "trozo duracion", "ok": true}})]));
}

/// Prueba a mano con el `claude` de verdad (gasta de la suscripción: solo cuando se pide).
/// `MONTADOR_PRUEBA_PROYECTO=<montaje/ de una COPIA> MONTADOR_PRUEBA_ENCARGO=… MONTADOR_TRAZA_CLAUDE=1
///  [MONTADOR_PRUEBA_CONTEXTO=<fichero json con el contexto>] [MONTADOR_PRUEBA_PASOS=n]
///  [MONTADOR_PRUEBA_DESHACER=1 (en vez de un encargo, `Claude::deshacer`)] cargo test --test claude claude_de_verdad -- --ignored --nocapture`
#[test]
#[ignore]
fn claude_de_verdad() {
    let proyecto = PathBuf::from(std::env::var("MONTADOR_PRUEBA_PROYECTO").unwrap());
    let montador = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..").canonicalize().unwrap();
    let ajustes = Arc::new(Mutex::new(Ajustes {
        pasos_claude: std::env::var("MONTADOR_PRUEBA_PASOS").ok().and_then(|p| p.parse().ok()).unwrap_or(5),
        ..Ajustes::default()
    }));
    let puente = Arc::new(Puente::new(montador));
    puente.cambiar(Cambio::Proyecto(proyecto.clone()));
    let c = Claude::new(puente, ajustes, proyecto.join("../ajustes-prueba.json"));
    if std::env::var_os("MONTADOR_PRUEBA_DESHACER").is_some() {
        println!("deshacer {}", c.deshacer(false, None).unwrap());
        return;
    }
    let encargo = std::env::var("MONTADOR_PRUEBA_ENCARGO").unwrap();
    let contexto = match std::env::var("MONTADOR_PRUEBA_CONTEXTO") {
        Ok(f) => serde_json::from_slice(&fs::read(f).unwrap()).unwrap(),
        Err(_) => json!({"proyecto": {"ruta": proyecto}, "seleccion": [], "cabezal_s": 0}),
    };
    let fin = Arc::new(Mutex::new(None));
    let f2 = fin.clone();
    let emisor: Emisor = Arc::new(move |n: &str, v: Value| {
        println!("{n} {v}");
        if n == "claude-fin" {
            *f2.lock().unwrap() = Some(v);
        }
    });
    c.enviar(emisor, encargo, contexto, json!([])).unwrap();
    let hasta = Instant::now() + Duration::from_secs(180);
    while fin.lock().unwrap().is_none() {
        assert!(Instant::now() < hasta, "sin claude-fin");
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// Imprime (uno por línea, tras `ARG:`) los argumentos exactos del panel para una raíz del montador dada. Sirve para
/// lanzar `claude` de verdad con las mismas banderas en pruebas de aislamiento a mano:
/// `MONTADOR_PRUEBA_RAIZ=<dir> cargo test --test claude imprimir_argumentos_panel -- --ignored --nocapture`.
#[test]
#[ignore]
fn imprimir_argumentos_panel() {
    let raiz = PathBuf::from(std::env::var("MONTADOR_PRUEBA_RAIZ").unwrap());
    for a in claude::argumentos(&raiz, &Sesion { uuid: "11111111-2222-4333-8444-555555555555".into(), nueva: true }) {
        println!("ARG:{a}");
    }
}
