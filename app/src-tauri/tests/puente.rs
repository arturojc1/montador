//! El puente con el motor al cambiar de proyecto: una llamada de la página saliente (con la generación de antes)
//! no llega nunca al proyecto nuevo.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use montador_app::puente::{Cambio, Puente, PROYECTO_CAMBIADO};
use serde_json::json;

fn temporal(nombre: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("montador-puente-{}-{nombre}", std::process::id()));
    let _ = fs::remove_dir_all(&d);
    for p in ["A/montaje", "B/montaje"] {
        fs::create_dir_all(d.join(p)).unwrap();
    }
    d
}

/// Como en tests/motor.rs: `bin/montador` enlaza a lanzador_falso.sh; cada arranque suma 1 en `contador`.
fn montador_falso(d: &Path) -> PathBuf {
    let raiz = d.join("montador");
    fs::create_dir_all(raiz.join("bin")).unwrap();
    let contador = d.join("arranques");
    fs::write(raiz.join("opciones"), format!("--contador '{}'", contador.display())).unwrap();
    let lanzador = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/lanzador_falso.sh");
    std::os::unix::fs::symlink(lanzador, raiz.join("bin/montador")).unwrap();
    raiz
}

fn arranques(d: &Path) -> u32 {
    fs::read_to_string(d.join("arranques")).map(|s| s.trim().parse().unwrap()).unwrap_or(0)
}

async fn cambiar(p: &Arc<Puente>, c: Cambio) -> u64 {
    let p = p.clone();
    tokio::task::spawn_blocking(move || p.cambiar(c)).await.unwrap()
}

#[tokio::test(flavor = "multi_thread")]
async fn la_pagina_saliente_no_llega_al_proyecto_nuevo() {
    let d = temporal("cambio");
    let p = Arc::new(Puente::new(montador_falso(&d)));
    let ga = cambiar(&p, Cambio::Proyecto(d.join("A/montaje"))).await;
    let (estado, cuerpo) = p.llamar("eco", json!({"sid": "dia1"}), Some(ga)).await;
    assert_eq!(estado, 200);
    assert_eq!(cuerpo["proyecto"], json!(d.join("A/montaje")));
    assert_eq!(arranques(&d), 1);

    let gb = cambiar(&p, Cambio::Proyecto(d.join("B/montaje"))).await;
    assert_ne!(ga, gb);
    // Ctrl+S de la página de A después del cambio: se rechaza y no arranca ningún motor en B
    let (estado, cuerpo) = p.llamar("guardar", json!({"sid": "dia1", "trozos": []}), Some(ga)).await;
    assert_eq!(estado, 409);
    assert_eq!(cuerpo, json!({"errores": [PROYECTO_CAMBIADO]}));
    assert_eq!(arranques(&d), 1);
    // sin generación tampoco
    let (estado, _) = p.llamar("eco", json!({}), None).await;
    assert_eq!(estado, 409);
    assert_eq!(arranques(&d), 1);

    // la página nueva (con la generación de B) sí llega, y a B
    let (estado, cuerpo) = p.llamar("eco", json!({}), Some(gb)).await;
    assert_eq!(estado, 200);
    assert_eq!(cuerpo["proyecto"], json!(d.join("B/montaje")));
    assert_eq!(arranques(&d), 2);
    // Recargar también cambia la generación
    let gr = cambiar(&p, Cambio::Recargar).await;
    assert_ne!(gr, gb);
    assert_eq!(p.llamar("eco", json!({}), Some(gb)).await.0, 409);
    tokio::task::spawn_blocking(move || p.cerrar()).await.unwrap();
}

#[tokio::test(flavor = "multi_thread")]
async fn una_llamada_que_espera_al_motor_mientras_se_cambia_no_llega_al_nuevo() {
    let d = temporal("carrera");
    let p = Arc::new(Puente::new(montador_falso(&d)));
    let ga = cambiar(&p, Cambio::Proyecto(d.join("A/montaje"))).await;
    // Las llamadas de A esperan el cerrojo del motor mientras el cambio a B lo tiene; al soltarlo, la generación
    // ya es la de B: ninguna llega a B.
    let p2 = p.clone();
    let cambio = tokio::task::spawn_blocking(move || p2.cambiar(Cambio::Proyecto(d.join("B/montaje"))));
    let mut llamadas = Vec::new();
    for _ in 0..5 {
        let p = p.clone();
        llamadas.push(tokio::spawn(async move { p.llamar("eco", json!({}), Some(ga)).await }));
    }
    cambio.await.unwrap();
    for l in llamadas {
        let (estado, cuerpo) = l.await.unwrap();
        // o llegó a A antes del cambio, o se rechaza, o A se cerró sin contestarle (un error): nunca contesta B
        let de_a = cuerpo["proyecto"].as_str().is_some_and(|s| s.contains("/A/"));
        assert!(estado == 409 || de_a || (estado >= 500 && cuerpo["errores"].is_array()), "{estado} {cuerpo}");
    }
    tokio::task::spawn_blocking(move || p.cerrar()).await.unwrap();
}

#[test]
fn editar_y_deshacer_cuentan_como_escrituras_propias() {
    use montador_app::puente::OPS_QUE_ESCRIBEN;
    for op in ["editar", "deshacer"] {
        assert!(OPS_QUE_ESCRIBEN.contains(&op), "{op} debe estar en OPS_QUE_ESCRIBEN");
    }
}

#[tokio::test]
async fn el_motor_se_adelanta_y_no_arranca_otro_al_llegar_la_pagina() {
    let d = temporal("precalentar");
    let p = Arc::new(Puente::new(montador_falso(&d)));
    p.precalentar().await; // sin proyecto no hay nada que arrancar, y no se queda el fallo
    let g = cambiar(&p, Cambio::Proyecto(d.join("A/montaje"))).await;
    p.precalentar().await;
    assert_eq!(arranques(&d), 1);
    let (estado, cuerpo) = p.llamar("eco", json!({}), Some(g)).await;
    assert_eq!((estado, &cuerpo["proyecto"]), (200, &json!(d.join("A/montaje"))));
    assert_eq!(arranques(&d), 1);
}
