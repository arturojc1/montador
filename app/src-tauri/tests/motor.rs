//! Pruebas del puente con el motor contra `tests/motor_falso.py`, que imita `montador rpc`.

use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use montador_app::motor::Motor;
use serde_json::{json, Value};

const REINICIADO: &str = "el motor se ha reiniciado: vuelve a intentarlo";

/// Carpeta temporal propia de cada prueba, con espacio y apóstrofo como un proyecto real.
fn temporal(nombre: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("montador-motor-{}-{nombre}", std::process::id())).join("Picos de Europa 26'");
    let _ = fs::remove_dir_all(&d);
    fs::create_dir_all(d.join("montaje")).unwrap();
    d
}

/// Un «montador» falso: `<d>/montador/bin/montador` es un enlace a `tests/lanzador_falso.sh`, que lanza
/// motor_falso.py con `opciones` (palabras de shell) delante de lo que reciba.
#[cfg(unix)]
fn montador_falso(d: &Path, opciones: &str) -> PathBuf {
    let raiz = d.join("montador");
    fs::create_dir_all(raiz.join("bin")).unwrap();
    fs::write(raiz.join("opciones"), opciones).unwrap();
    let lanzador = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/lanzador_falso.sh");
    std::os::unix::fs::symlink(lanzador, raiz.join("bin/montador")).unwrap();
    raiz
}

fn errores(cuerpo: &Value) -> Vec<String> {
    cuerpo["errores"].as_array().unwrap().iter().map(|e| e.as_str().unwrap().to_string()).collect()
}

#[tokio::test(flavor = "multi_thread")]
async fn ida_y_vuelta() {
    let d = temporal("ida");
    let motor = Motor::arrancar(&montador_falso(&d, ""), &d.join("montaje")).unwrap();
    let (estado, cuerpo) = motor.llamar("eco", json!({"sid": "s1", "acento": "Día"})).await;
    assert_eq!(estado, 200);
    assert_eq!(cuerpo["op"], "eco");
    assert_eq!(cuerpo["args"], json!({"sid": "s1", "acento": "Día"}));
}

#[tokio::test(flavor = "multi_thread")]
async fn respuestas_fuera_de_orden() {
    let d = temporal("orden");
    let motor = Motor::arrancar(&montador_falso(&d, ""), &d.join("montaje")).unwrap();
    let lenta = async {
        let r = motor.llamar("dormir", json!({"s": 0.6, "n": 1})).await;
        (r, Instant::now())
    };
    let rapida = async {
        tokio::time::sleep(Duration::from_millis(100)).await;
        let r = motor.llamar("dormir", json!({"s": 0, "n": 2})).await;
        (r, Instant::now())
    };
    let (((el, cl), tl), ((er, cr), tr)) = tokio::join!(lenta, rapida);
    assert_eq!((el, er), (200, 200));
    assert_eq!((cl["args"]["n"].as_i64(), cr["args"]["n"].as_i64()), (Some(1), Some(2)));
    assert!(tr + Duration::from_millis(300) < tl, "la rápida no debe esperar a la lenta");
}

#[tokio::test(flavor = "multi_thread")]
async fn muere_y_pendientes_reciben_503() {
    let d = temporal("muere");
    let motor = Motor::arrancar(&montador_falso(&d, "--morir-tras 1"), &d.join("montaje")).unwrap();
    // La primera queda pendiente (duerme 5 s); la segunda hace que el motor muera sin contestar a ninguna.
    let pendiente = motor.llamar("dormir", json!({"s": 5}));
    let asesina = async {
        tokio::time::sleep(Duration::from_millis(200)).await;
        motor.llamar("eco", json!({})).await
    };
    let t = Instant::now();
    let ((e1, c1), (e2, c2)) = tokio::join!(pendiente, asesina);
    assert!(t.elapsed() < Duration::from_secs(4), "las pendientes no deben esperar a la respuesta que no llega");
    assert_eq!((e1, e2), (503, 503));
    assert_eq!(errores(&c1), [REINICIADO]);
    assert_eq!(errores(&c2), [REINICIADO]);
}

#[tokio::test(flavor = "multi_thread")]
async fn rearranca_una_vez() {
    let d = temporal("rearranca");
    let contador = d.parent().unwrap().join("arranques"); // sin apóstrofo: va entre comillas simples en el guion
    let motor = Motor::arrancar(
        &montador_falso(&d, &format!("--morir-tras 1 --contador '{}'", contador.display())),
        &d.join("montaje"),
    )
    .unwrap();
    assert_eq!(motor.llamar("eco", json!({})).await.0, 200);
    let (e, c) = motor.llamar("eco", json!({})).await;
    assert_eq!((e, errores(&c)), (503, vec![REINICIADO.to_string()]));
    // Rearrancado: vuelve a contestar.
    let (e, c) = motor.llamar("eco", json!({"otra": "vez"})).await;
    assert_eq!((e, &c["args"]), (200, &json!({"otra": "vez"})));
    assert_eq!(fs::read_to_string(&contador).unwrap(), "2");
}

#[tokio::test(flavor = "multi_thread")]
async fn si_el_rearranque_falla_no_arranca_con_la_ultima_linea_de_stderr() {
    let d = temporal("roto");
    let contador = d.parent().unwrap().join("arranques"); // sin apóstrofo: va entre comillas simples en el guion
    let opciones = format!("--morir-tras 0 --contador '{}' --fallar-desde 2", contador.display());
    let motor = Motor::arrancar(&montador_falso(&d, &opciones), &d.join("montaje")).unwrap();
    let (e, c) = motor.llamar("eco", json!({})).await;
    assert_eq!((e, errores(&c)), (503, vec![REINICIADO.to_string()]));
    let esperado = "el motor no arranca: ModuleNotFoundError: No module named 'numpy' Comprueba la carpeta del montador en Archivo › Preferencias.".to_string();
    for _ in 0..2 {
        let (e, c) = motor.llamar("eco", json!({})).await;
        assert_eq!((e, errores(&c)), (503, vec![esperado.clone()]));
    }
    // Solo se rearranca una vez: el primer arranque y el que falló.
    assert_eq!(fs::read_to_string(&contador).unwrap(), "2");
}

#[test]
fn sin_montador_da_mensaje_claro() {
    let d = temporal("sin");
    let falta = d.join("no-esta");
    let error = Motor::arrancar(&falta, &d.join("montaje")).err().expect("debería fallar");
    assert_eq!(
        error.mensaje,
        format!("no encuentro el montador en {}; ajústalo en Preferencias", falta.display())
    );
}

#[test]
fn venv_roto_da_la_ultima_linea_de_stderr() {
    let d = temporal("venv");
    let contador = d.parent().unwrap().join("arranques"); // sin apóstrofo: va entre comillas simples en el guion
    let opciones = format!("--contador '{}' --fallar-desde 1", contador.display());
    let error = Motor::arrancar(&montador_falso(&d, &opciones), &d.join("montaje")).err().expect("debería fallar");
    assert_eq!(error.mensaje, "ModuleNotFoundError: No module named 'numpy'");
}

#[test]
fn no_listo_en_15s_error() {
    let d = temporal("nolisto");
    let t = Instant::now();
    let error = Motor::arrancar_con_espera(&montador_falso(&d, "--no-listo"), &d.join("montaje"), Duration::from_millis(500))
        .err()
        .expect("debería fallar");
    assert!(t.elapsed() < Duration::from_secs(5), "la espera debe ser la inyectada: {:?}", t.elapsed());
    assert!(error.mensaje.starts_with("el motor no ha arrancado en "), "{}", error.mensaje);
}

#[tokio::test(flavor = "multi_thread")]
async fn ruta_de_proyecto_con_apostrofo() {
    let d = temporal("apostrofo");
    let proyecto = d.join("montaje");
    assert!(proyecto.to_string_lossy().contains('\''));
    let motor = Motor::arrancar(&montador_falso(&d, ""), &proyecto).unwrap();
    let (estado, cuerpo) = motor.llamar("eco", json!({})).await;
    assert_eq!(estado, 200);
    assert_eq!(cuerpo["proyecto"].as_str(), Some(proyecto.to_str().unwrap()));
}

#[tokio::test(flavor = "multi_thread")]
async fn cerrar_cierra_stdin_y_el_motor_sale() {
    let d = temporal("cerrar");
    let motor = Motor::arrancar(&montador_falso(&d, ""), &d.join("montaje")).unwrap();
    assert_eq!(motor.llamar("eco", json!({})).await.0, 200);
    let t = Instant::now();
    motor.cerrar();
    // El falso sale solo al ver EOF: no hace falta llegar a los 2 s ni matarlo.
    assert!(t.elapsed() < Duration::from_millis(1500), "{:?}", t.elapsed());
    assert_eq!(motor.llamar("eco", json!({})).await.0, 503);
}
