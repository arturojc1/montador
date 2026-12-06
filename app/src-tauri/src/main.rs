// Sin consola extra en Windows en las compilaciones de release.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod medios;

use std::path::PathBuf;
use std::sync::Arc;

fn main() {
    // Hasta que la app abra proyectos (Tarea 7), el proyecto llega por `MONTADOR_PROYECTO`.
    let proyecto = Arc::new(medios::Proyecto::new(std::env::var_os("MONTADOR_PROYECTO").map(PathBuf::from)));
    let servidor = medios::arrancar(proyecto.clone()).expect("no se pudo abrir el servidor de medios");
    // `url()` del estudio lee esta base en cada llamada; tiene que estar antes que el código de la página.
    let base = format!("window.__MONTADOR_MEDIOS__ = {:?};", servidor.base);
    tauri::Builder::default()
        .plugin(tauri::plugin::Builder::<tauri::Wry>::new("medios").js_init_script(base).build())
        .manage(proyecto)
        .run(tauri::generate_context!())
        .expect("no se pudo arrancar Montador");
}
