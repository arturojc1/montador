// Sin consola extra en Windows en las compilaciones de release.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::PathBuf;
use std::sync::Arc;

use montador_app::{medios, motor::Motor, navegacion};
use serde_json::{json, Value};
use tauri::{Manager, RunEvent, State};

/// El motor del proyecto abierto, que se arranca con la primera llamada (y las que llegan mientras, esperan).
struct Puente {
    montador: PathBuf,
    proyecto: Option<PathBuf>,
    motor: tokio::sync::OnceCell<Result<Arc<Motor>, String>>,
}

impl Puente {
    async fn motor(&self) -> Result<Arc<Motor>, String> {
        self.motor
            .get_or_init(|| async {
                let proyecto = self.proyecto.clone().ok_or("no hay ningún proyecto abierto")?;
                let montador = self.montador.clone();
                tauri::async_runtime::spawn_blocking(move || Motor::arrancar(&montador, &proyecto))
                    .await
                    .map_err(|e| format!("error interno: {e}"))?
                    .map(Arc::new)
                    .map_err(|e| e.mensaje)
            })
            .await
            .clone()
    }

    async fn llamar(&self, op: &str, args: Value) -> (u16, Value) {
        match self.motor().await {
            Ok(motor) => motor.llamar(op, args).await,
            Err(e) => (503, json!({"errores": [e]})),
        }
    }

    fn cerrar(&self) {
        if let Some(Ok(motor)) = self.motor.get() {
            motor.cerrar();
        }
    }
}

/// Lo que la página pide con `invoke("api", {op, args})`; devuelve `{estado, cuerpo}` (nunca un error de Tauri).
#[tauri::command]
async fn api(op: String, args: Value, estado: State<'_, Arc<Puente>>) -> Result<Value, String> {
    let (estado, cuerpo) = estado.llamar(&op, args).await;
    Ok(json!({"estado": estado, "cuerpo": cuerpo}))
}

fn main() {
    // Hasta que la app abra proyectos y tenga Preferencias (Tarea 7), el proyecto llega por `MONTADOR_PROYECTO`
    // y el montador por `MONTADOR_RAIZ` (por defecto, la caja en la que está esta app).
    let proyecto_dir = std::env::var_os("MONTADOR_PROYECTO").map(PathBuf::from);
    let montador = std::env::var_os("MONTADOR_RAIZ")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(concat!(env!("CARGO_MANIFEST_DIR"), "/../..")));
    let puente = Arc::new(Puente { montador, proyecto: proyecto_dir.clone(), motor: Default::default() });

    let proyecto = Arc::new(medios::Proyecto::new(proyecto_dir));
    let p = puente.clone();
    let pedir_vista: medios::PedirVista = Arc::new(move |fid: &str| {
        let (estado, cuerpo) = tauri::async_runtime::block_on(p.llamar("vista_foto", json!({"fid": fid})));
        if estado != 200 {
            eprintln!("[medios] vista_foto {fid}: {estado} {cuerpo}");
        }
    });
    let servidor = medios::arrancar(proyecto.clone(), pedir_vista).expect("no se pudo abrir el servidor de medios");
    // `url()` del estudio lee esta base en cada llamada; tiene que estar antes que el código de la página.
    let base = format!("window.__MONTADOR_MEDIOS__ = {:?};", servidor.base);

    let contexto = tauri::generate_context!();
    let desarrollo = if cfg!(debug_assertions) { contexto.config().build.dev_url.clone() } else { None };
    let app = tauri::Builder::default()
        .plugin(
            tauri::plugin::Builder::<tauri::Wry>::new("medios")
                .js_init_script(base)
                .on_navigation(move |_, url| {
                    let si = navegacion::permitida(url, desarrollo.as_ref());
                    if !si {
                        eprintln!("[navegación] bloqueada: {url}");
                    }
                    si
                })
                .build(),
        )
        .manage(proyecto)
        .manage(puente.clone())
        .invoke_handler(tauri::generate_handler![api])
        .build(contexto)
        .expect("no se pudo arrancar Montador");
    app.run(move |app, evento| {
        if let RunEvent::Exit = evento {
            // Cerrar stdin del motor y darle 2 s antes de matarlo.
            app.state::<Arc<Puente>>().cerrar();
        }
    });
}
