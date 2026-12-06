// Sin consola extra en Windows en las compilaciones de release.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use montador_app::ajustes::{self, Ajustes};
use montador_app::proyecto::{self, Escrituras, Vigilancia};
use montador_app::{medios, motor::Motor, navegacion};
use serde_json::{json, Value};
use tauri::menu::{CheckMenuItem, CheckMenuItemBuilder, Menu, MenuBuilder, MenuItemBuilder, Submenu, SubmenuBuilder};
use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Emitter, Manager, RunEvent, State, WebviewWindow, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind, MessageDialogResult};

/// Operaciones del motor que escriben `proyecto.json` o `estudio/`: lo que cambie mientras no es «de fuera».
const OPS_QUE_ESCRIBEN: [&str; 5] = ["guardar", "guardar_fotos", "frase", "tramo", "ajustar"];
/// Lo que se espera a que la página diga si hay cambios sin guardar; si no contesta (no ha cargado o ha fallado),
/// no hay nada que perder y se sigue.
const ESPERA_PAGINA: Duration = Duration::from_secs(2);
/// Lo más que se espera al «Guardar» del diálogo antes de olvidar la acción (no se hace: se puede volver a pedir).
const ESPERA_GUARDADO: Duration = Duration::from_secs(60);

/// El motor del proyecto abierto. Se arranca con la primera llamada (las que llegan mientras, esperan) y se vuelve a
/// arrancar tras `reiniciar` (al abrir otro proyecto, cambiar la carpeta del montador o Recargar), también si falló.
struct Puente {
    montador: Mutex<PathBuf>,
    proyecto: Mutex<Option<PathBuf>>,
    motor: tokio::sync::Mutex<Option<Result<Arc<Motor>, String>>>,
    escrituras: Escrituras,
}

/// Cuenta una escritura de la app mientras vive (también si la llamada acaba antes de tiempo).
struct Propia<'a>(&'a Escrituras);

impl Drop for Propia<'_> {
    fn drop(&mut self) {
        self.0.acabar();
    }
}

impl Puente {
    fn proyecto(&self) -> Option<PathBuf> {
        self.proyecto.lock().unwrap().clone()
    }

    async fn motor(&self) -> Result<Arc<Motor>, String> {
        let mut motor = self.motor.lock().await;
        if motor.is_none() {
            let r = match self.proyecto() {
                None => Err("no hay ningún proyecto abierto".to_string()),
                Some(proyecto) => {
                    let montador = self.montador.lock().unwrap().clone();
                    tauri::async_runtime::spawn_blocking(move || Motor::arrancar(&montador, &proyecto))
                        .await
                        .map_err(|e| format!("error interno: {e}"))
                        .and_then(|r| r.map(Arc::new).map_err(|e| e.mensaje))
                }
            };
            *motor = Some(r);
        }
        motor.clone().unwrap()
    }

    async fn llamar(&self, op: &str, args: Value) -> (u16, Value) {
        let _propia = OPS_QUE_ESCRIBEN.contains(&op).then(|| {
            self.escrituras.empezar();
            Propia(&self.escrituras)
        });
        match self.motor().await {
            Ok(motor) => motor.llamar(op, args).await,
            Err(e) => (503, json!({"errores": [e]})),
        }
    }

    /// Cierra el motor (si lo hay) y olvida cómo fue su arranque: la siguiente llamada arranca otro con el proyecto
    /// y el montador de ese momento. Bloquea: no se llama desde el hilo principal.
    fn reiniciar(&self) {
        let viejo = tauri::async_runtime::block_on(self.motor.lock()).take();
        if let Some(Ok(motor)) = viejo {
            motor.cerrar();
        }
    }
}

/// Lo que se hace después de preguntar a la página por los cambios sin guardar.
#[derive(Clone, Debug)]
enum Accion {
    Cerrar,
    Abrir(PathBuf),
    Recargar,
    Montador(PathBuf),
}

#[derive(Clone, Copy, PartialEq)]
enum Fase {
    /// Esperando a `cambios_respuesta`.
    Pregunta,
    /// El diálogo «Guardar / Descartar / Cancelar» está abierto.
    Dialogo,
    /// Se ha pedido a la página que guarde; se espera otra `cambios_respuesta`.
    Guardando,
}

struct Pendiente {
    seq: u64,
    accion: Accion,
    fase: Fase,
}

/// Estado de la app: ajustes, medios, motor, vigilancia y la acción que espera respuesta de la página.
struct Estado {
    ajustes: Mutex<Ajustes>,
    medios: Arc<medios::Proyecto>,
    puente: Arc<Puente>,
    vigilancia: Mutex<Option<Vigilancia>>,
    menus: Mutex<Option<Menus>>,
    generacion: AtomicU64,
    pendiente: Mutex<Option<Pendiente>>,
    siguiente: AtomicU64,
}

fn estado(app: &AppHandle) -> Arc<Estado> {
    app.state::<Arc<Estado>>().inner().clone()
}

fn ventana(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window("main")
}

/// El nombre que se ve de un proyecto: la carpeta del viaje (la de encima de `montaje/`).
fn nombre_proyecto(m: &Path) -> String {
    let n = if m.file_name().is_some_and(|n| n == "montaje") { m.parent().unwrap_or(m) } else { m };
    n.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| m.display().to_string())
}

fn guardar_ajustes(a: &Ajustes) {
    if let Err(e) = ajustes::guardar(a) {
        eprintln!("[ajustes] no se pudieron guardar en {}: {e}", ajustes::ruta().display());
    }
}

fn aviso(app: &AppHandle, titulo: &str, texto: String) {
    let mut d = app.dialog().message(texto).title(titulo).kind(MessageDialogKind::Error);
    if let Some(w) = ventana(app) {
        d = d.parent(&w);
    }
    d.show(|_| {});
}

// --- menús ---------------------------------------------------------------------------------------------------------

/// Lo del menú que cambia con los ajustes: los recientes y la marca del tema.
struct Menus {
    recientes: Submenu<tauri::Wry>,
    temas: Vec<(String, CheckMenuItem<tauri::Wry>)>,
}

fn construir_menu(app: &AppHandle) -> tauri::Result<(Menu<tauri::Wry>, Menus)> {
    let recientes = SubmenuBuilder::new(app, "Recientes").build()?;
    let archivo = SubmenuBuilder::new(app, "Archivo")
        .item(&MenuItemBuilder::with_id("abrir", "Abrir proyecto…").accelerator("CmdOrCtrl+O").build(app)?)
        .item(&recientes)
        .separator()
        .item(&MenuItemBuilder::with_id("preferencias", "Preferencias…").build(app)?)
        .separator()
        .item(&MenuItemBuilder::with_id("salir", "Salir").accelerator("CmdOrCtrl+Q").build(app)?)
        .build()?;
    let mut temas = Vec::new();
    let mut tema = SubmenuBuilder::new(app, "Tema");
    for (id, texto) in [("sistema", "Sistema"), ("claro", "Claro"), ("oscuro", "Oscuro")] {
        let item = CheckMenuItemBuilder::with_id(format!("tema:{id}"), texto).build(app)?;
        tema = tema.item(&item);
        temas.push((id.to_string(), item));
    }
    let ver = SubmenuBuilder::new(app, "Ver")
        .item(&tema.build()?)
        .separator()
        .item(&MenuItemBuilder::with_id("recargar", "Recargar").accelerator("CmdOrCtrl+R").build(app)?)
        .item(&MenuItemBuilder::with_id("pantalla_completa", "Pantalla completa").accelerator("F11").build(app)?)
        .build()?;
    let menu = MenuBuilder::new(app).items(&[&archivo, &ver]).build()?;
    Ok((menu, Menus { recientes, temas }))
}

/// Pone en el menú los recientes y la marca del tema de los ajustes.
fn rehacer_menu(app: &AppHandle) {
    let app2 = app.clone();
    // los menús se tocan en el hilo principal
    let _ = app.run_on_main_thread(move || {
        let est = estado(&app2);
        let a = est.ajustes.lock().unwrap().clone();
        let menus = est.menus.lock().unwrap();
        let Some(m) = menus.as_ref() else { return };
        let r = (|| -> tauri::Result<()> {
            while m.recientes.remove_at(0)?.is_some() {}
            if a.recientes.is_empty() {
                m.recientes.append(&MenuItemBuilder::with_id("ninguno", "Ninguno").enabled(false).build(&app2)?)?;
            }
            for (i, r) in a.recientes.iter().enumerate() {
                // `&` marca la tecla de acceso en los menús: se dobla para que salga tal cual
                let texto = nombre_proyecto(r).replace('&', "&&");
                m.recientes.append(&MenuItemBuilder::with_id(format!("reciente:{i}"), texto).build(&app2)?)?;
            }
            for (id, item) in &m.temas {
                item.set_checked(*id == a.tema)?;
            }
            Ok(())
        })();
        if let Err(e) = r {
            eprintln!("[menú] {e}");
        }
    });
}

fn al_menu(app: &AppHandle, id: &str) {
    match id {
        "abrir" => dialogo_abrir(app),
        "preferencias" => preferencias(app),
        "salir" => pedir(app, Accion::Cerrar),
        "recargar" => pedir(app, Accion::Recargar),
        "pantalla_completa" => {
            if let Some(w) = ventana(app) {
                let _ = w.set_fullscreen(!w.is_fullscreen().unwrap_or(false));
            }
        }
        _ => {
            if let Some(t) = id.strip_prefix("tema:") {
                fijar_tema(app, t);
            } else if let Some(i) = id.strip_prefix("reciente:").and_then(|i| i.parse::<usize>().ok()) {
                let r = estado(app).ajustes.lock().unwrap().recientes.get(i).cloned();
                if let Some(r) = r {
                    abrir_ruta(app, r);
                }
            }
        }
    }
}

/// Ajustes.tema manda: se guarda, se marca en el menú y se pone en la página.
fn fijar_tema(app: &AppHandle, tema: &str) {
    if !ajustes::TEMAS.contains(&tema) {
        return;
    }
    {
        let est = estado(app);
        let mut a = est.ajustes.lock().unwrap();
        a.tema = tema.to_string();
        guardar_ajustes(&a);
    }
    rehacer_menu(app);
    if let Some(w) = ventana(app) {
        let _ = w.eval(format!("typeof aplicarTema === 'function' && aplicarTema({})", json!(tema)));
    }
}

// --- abrir proyecto y Preferencias ---------------------------------------------------------------------------------

/// Archivo › Abrir proyecto…: el diálogo de carpetas (en otro hilo: bloquea hasta que se elige).
fn dialogo_abrir(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        let ultimo = estado(&app).ajustes.lock().unwrap().recientes.first().cloned();
        let mut d = app.dialog().file().set_title("Abrir proyecto");
        if let Some(carpeta) = ultimo.as_deref().map(|m| if m.ends_with("montaje") { m.parent().unwrap_or(m) } else { m })
            .and_then(Path::parent)
        {
            d = d.set_directory(carpeta);
        }
        if let Some(w) = ventana(&app) {
            d = d.set_parent(&w);
        }
        if let Some(elegida) = d.blocking_pick_folder().and_then(|f| f.into_path().ok()) {
            abrir_ruta(&app, elegida);
        }
    });
}

fn abrir_ruta(app: &AppHandle, ruta: PathBuf) {
    match proyecto::carpeta_montaje(&ruta) {
        Some(m) => pedir(app, Accion::Abrir(m)),
        None => aviso(
            app,
            "No es un proyecto",
            format!("En «{}» no hay un proyecto de montaje: falta montaje/proyecto.json.", ruta.display()),
        ),
    }
}

/// Archivo › Preferencias…: la carpeta del montador (la que tiene bin/montador).
fn preferencias(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        let actual = estado(&app).puente.montador.lock().unwrap().clone();
        let mut d = app.dialog().file().set_title("Carpeta del montador (la que tiene bin/montador)");
        if actual.is_dir() {
            d = d.set_directory(&actual);
        }
        if let Some(w) = ventana(&app) {
            d = d.set_parent(&w);
        }
        let Some(elegida) = d.blocking_pick_folder().and_then(|f| f.into_path().ok()) else { return };
        if elegida.join("bin").join("montador").is_file() {
            pedir(&app, Accion::Montador(elegida));
        } else {
            aviso(&app, "Carpeta del montador", format!("En «{}» no está bin/montador.", elegida.display()));
        }
    });
}

/// Deja `m` como proyecto abierto: motor nuevo, medios, recientes, menú, vigilancia y título (sin recargar la página).
fn fijar_proyecto(app: &AppHandle, m: PathBuf) {
    let est = estado(app);
    *est.puente.proyecto.lock().unwrap() = Some(m.clone());
    est.puente.reiniciar();
    est.medios.fijar(Some(m.clone()));
    {
        let mut a = est.ajustes.lock().unwrap();
        ajustes::anotar_reciente(&mut a, &m);
        guardar_ajustes(&a);
    }
    rehacer_menu(app);
    vigilar(app);
    if let Some(w) = ventana(app) {
        let _ = w.set_title(&format!("{} · Montador", nombre_proyecto(&m)));
    }
}

// --- vigilancia de cambios de fuera ----------------------------------------------------------------------------------

/// Vigila proyecto.json y estudio/ del proyecto abierto; un cambio que no sea de la app emite `proyecto-cambiado`.
fn vigilar(app: &AppHandle) {
    let est = estado(app);
    let generacion = est.generacion.fetch_add(1, Ordering::SeqCst) + 1;
    let mut vigilancia = est.vigilancia.lock().unwrap();
    *vigilancia = None;
    let Some(m) = est.puente.proyecto() else { return };
    let (app2, est2) = (app.clone(), est.clone());
    let r = proyecto::vigilar(&m, proyecto::ESPERA_VIGILANCIA, move || {
        if est2.generacion.load(Ordering::SeqCst) != generacion || est2.puente.escrituras.propia() {
            return;
        }
        if let Err(e) = app2.emit("proyecto-cambiado", ()) {
            eprintln!("[vigilancia] {e}");
        }
    });
    match r {
        Ok(v) => *vigilancia = Some(v),
        Err(e) => eprintln!("[vigilancia] no se puede vigilar {}: {e}", m.display()),
    }
}

// --- cambios sin guardar antes de cerrar, abrir otro proyecto o recargar --------------------------------------------

/// Pregunta a la página si hay cambios sin guardar y, según la respuesta (o el diálogo), hace `accion`.
fn pedir(app: &AppHandle, accion: Accion) {
    let est = estado(app);
    let seq = est.siguiente.fetch_add(1, Ordering::SeqCst) + 1;
    {
        let mut p = est.pendiente.lock().unwrap();
        if p.as_ref().is_some_and(|p| p.fase != Fase::Pregunta) {
            return; // hay un diálogo abierto o un guardado en marcha: primero eso
        }
        *p = Some(Pendiente { seq, accion, fase: Fase::Pregunta });
    }
    if let Some(w) = ventana(app) {
        let _ = w.eval(format!("responderCambios({seq}, false)"));
    }
    let app = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(ESPERA_PAGINA);
        if let Some(a) = tomar(&app, seq, Fase::Pregunta) {
            eprintln!("[cierre] la página no contesta; se sigue con {a:?}");
            ejecutar(&app, a);
        }
    });
}

/// Saca la acción pendiente si es la `seq` y está en `fase`.
fn tomar(app: &AppHandle, seq: u64, fase: Fase) -> Option<Accion> {
    let est = estado(app);
    let mut p = est.pendiente.lock().unwrap();
    if p.as_ref().is_some_and(|p| p.seq == seq && p.fase == fase) {
        p.take().map(|p| p.accion)
    } else {
        None
    }
}

/// La página contesta a `responderCambios(seq, guardar)`.
#[tauri::command]
fn cambios_respuesta(seq: u64, sucia: bool, pestana: String, app: AppHandle) {
    let est = estado(&app);
    let mut g = est.pendiente.lock().unwrap();
    let Some(p) = g.as_mut().filter(|p| p.seq == seq) else { return };
    match (p.fase, sucia) {
        (Fase::Pregunta | Fase::Guardando, false) => {
            let a = g.take().unwrap().accion;
            drop(g);
            std::thread::spawn(move || ejecutar(&app, a));
        }
        // no se ha podido guardar: los errores se ven en la pestaña y no se hace nada más
        (Fase::Guardando, true) => *g = None,
        (Fase::Pregunta, true) => {
            p.fase = Fase::Dialogo;
            let accion = p.accion.clone();
            drop(g);
            dialogo_cambios(&app, seq, &pestana, &accion);
        }
        (Fase::Dialogo, _) => {}
    }
}

fn dialogo_cambios(app: &AppHandle, seq: u64, pestana: &str, accion: &Accion) {
    let donde = if pestana.is_empty() { String::new() } else { format!(" en {pestana}") };
    let antes = match accion {
        Accion::Cerrar => "salir",
        Accion::Abrir(_) => "abrir otro proyecto",
        Accion::Recargar => "recargar",
        Accion::Montador(_) => "cambiar la carpeta del montador",
    };
    let mut d = app
        .dialog()
        .message(format!("Hay cambios sin guardar{donde}. ¿Quieres guardarlos antes de {antes}?"))
        .title("Cambios sin guardar")
        .kind(MessageDialogKind::Warning)
        .buttons(MessageDialogButtons::YesNoCancelCustom("Guardar".into(), "Descartar".into(), "Cancelar".into()));
    if let Some(w) = ventana(app) {
        d = d.parent(&w);
    }
    let app = app.clone();
    d.show_with_result(move |r| {
        let boton = match r {
            MessageDialogResult::Custom(s) => s,
            MessageDialogResult::Yes => "Guardar".into(),
            MessageDialogResult::No => "Descartar".into(),
            _ => "Cancelar".into(),
        };
        responder_dialogo(&app, seq, &boton);
    });
}

/// «Guardar» pide a la página que guarde (y vuelve a contestar), «Descartar» sigue sin guardar y lo demás cancela.
fn responder_dialogo(app: &AppHandle, seq: u64, boton: &str) {
    match boton {
        "Guardar" => {
            if let Some(p) = estado(app).pendiente.lock().unwrap().as_mut().filter(|p| p.seq == seq) {
                p.fase = Fase::Guardando;
            }
            if let Some(w) = ventana(app) {
                let _ = w.eval(format!("responderCambios({seq}, true)"));
            }
            // si el guardado no acaba nunca (el motor no contesta), se olvida para poder volver a cerrar
            let app = app.clone();
            std::thread::spawn(move || {
                std::thread::sleep(ESPERA_GUARDADO);
                if tomar(&app, seq, Fase::Guardando).is_some() {
                    eprintln!("[cierre] el guardado no ha terminado en {} s", ESPERA_GUARDADO.as_secs());
                }
            });
        }
        "Descartar" => {
            if let Some(a) = tomar(app, seq, Fase::Dialogo) {
                let app = app.clone();
                std::thread::spawn(move || ejecutar(&app, a));
            }
        }
        _ => {
            tomar(app, seq, Fase::Dialogo);
        }
    }
}

/// Hace la acción ya sin preguntar. Bloquea (cierra el motor): no se llama desde el hilo principal.
fn ejecutar(app: &AppHandle, accion: Accion) {
    let est = estado(app);
    match accion {
        Accion::Cerrar => {
            if let Some(w) = ventana(app) {
                let _ = w.destroy();
            }
            return;
        }
        Accion::Abrir(m) => fijar_proyecto(app, m),
        Accion::Recargar => {
            est.puente.reiniciar();
            vigilar(app); // por si estudio/ no existía al abrir
        }
        Accion::Montador(m) => {
            {
                let mut a = est.ajustes.lock().unwrap();
                a.montador = m.clone();
                guardar_ajustes(&a);
            }
            *est.puente.montador.lock().unwrap() = m;
            est.puente.reiniciar();
        }
    }
    if let Some(w) = ventana(app) {
        if let Err(e) = w.reload() {
            eprintln!("[ventana] no se pudo recargar: {e}");
        }
    }
}

// --- órdenes de la página ------------------------------------------------------------------------------------------

/// Lo que la página pide con `invoke("api", {op, args})`; devuelve `{estado, cuerpo}` (nunca un error de Tauri).
#[tauri::command]
async fn api(op: String, args: Value, estado: State<'_, Arc<Puente>>) -> Result<Value, String> {
    let (estado, cuerpo) = estado.llamar(&op, args).await;
    Ok(json!({"estado": estado, "cuerpo": cuerpo}))
}

/// Lo que la página necesita al arrancar: el tema, el proyecto abierto (o null) y los recientes.
#[tauri::command]
fn estado_app(app: AppHandle) -> Value {
    let est = estado(&app);
    let a = est.ajustes.lock().unwrap().clone();
    let recientes: Vec<Value> = a
        .recientes
        .iter()
        .map(|r| json!({"ruta": r.to_string_lossy(), "nombre": nombre_proyecto(r)}))
        .collect();
    json!({
        "tema": a.tema,
        "proyecto": est.puente.proyecto().map(|p| p.to_string_lossy().into_owned()),
        "recientes": recientes,
    })
}

/// «Abrir proyecto…» de la pantalla de inicio.
#[tauri::command]
fn abrir_proyecto(app: AppHandle) {
    dialogo_abrir(&app);
}

/// Un reciente de la pantalla de inicio (solo los que están en los ajustes).
#[tauri::command]
fn abrir_reciente(ruta: String, app: AppHandle) {
    let ruta = PathBuf::from(ruta);
    if estado(&app).ajustes.lock().unwrap().recientes.contains(&ruta) {
        abrir_ruta(&app, ruta);
    }
}

fn main() {
    let ajustes = ajustes::cargar();
    // Para desarrollo: `MONTADOR_RAIZ` manda sobre la carpeta del montador de los ajustes (sin guardarla) y
    // `MONTADOR_PROYECTO` abre ese proyecto al arrancar.
    let montador = std::env::var_os("MONTADOR_RAIZ").map(PathBuf::from).unwrap_or_else(|| ajustes.montador.clone());
    let al_arrancar = std::env::var_os("MONTADOR_PROYECTO").map(PathBuf::from);

    let puente = Arc::new(Puente {
        montador: Mutex::new(montador),
        proyecto: Mutex::new(None),
        motor: Default::default(),
        escrituras: Escrituras::default(),
    });
    let medios_proyecto = Arc::new(medios::Proyecto::new(None));
    let p = puente.clone();
    let pedir_vista: medios::PedirVista = Arc::new(move |fid: &str| {
        let (estado, cuerpo) = tauri::async_runtime::block_on(p.llamar("vista_foto", json!({"fid": fid})));
        if estado != 200 {
            eprintln!("[medios] vista_foto {fid}: {estado} {cuerpo}");
        }
    });
    let servidor =
        medios::arrancar(medios_proyecto.clone(), pedir_vista).expect("no se pudo abrir el servidor de medios");
    // `url()` del estudio lee esta base en cada llamada; tiene que estar antes que el código de la página.
    let base = format!("window.__MONTADOR_MEDIOS__ = {:?};", servidor.base);

    let estado_app_ = Arc::new(Estado {
        ajustes: Mutex::new(ajustes),
        medios: medios_proyecto.clone(),
        puente: puente.clone(),
        vigilancia: Mutex::new(None),
        menus: Mutex::new(None),
        generacion: AtomicU64::new(0),
        pendiente: Mutex::new(None),
        siguiente: AtomicU64::new(0),
    });

    let contexto = tauri::generate_context!();
    let desarrollo = if cfg!(debug_assertions) { contexto.config().build.dev_url.clone() } else { None };
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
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
        .manage(medios_proyecto)
        .manage(puente.clone())
        .manage(estado_app_)
        .invoke_handler(tauri::generate_handler![api, estado_app, abrir_proyecto, abrir_reciente, cambios_respuesta])
        .on_menu_event(|app, ev| al_menu(app, ev.id().as_ref()))
        .on_window_event(|w, ev| {
            if let WindowEvent::CloseRequested { api, .. } = ev {
                // se pregunta a la página por los cambios sin guardar; `ejecutar(Cerrar)` la destruye
                api.prevent_close();
                pedir(w.app_handle(), Accion::Cerrar);
            }
        })
        .setup(move |app| {
            let handle = app.handle().clone();
            if let Some(ruta) = al_arrancar {
                match proyecto::carpeta_montaje(&ruta) {
                    Some(m) => fijar_proyecto(&handle, m),
                    None => eprintln!("[proyecto] {} no es un proyecto de montaje", ruta.display()),
                }
            }
            let (menu, menus) = construir_menu(&handle)?;
            app.set_menu(menu)?;
            *estado(&handle).menus.lock().unwrap() = Some(menus);
            rehacer_menu(&handle);
            // La ventana se crea aquí (en tauri.conf.json va con "create": false) para negarle ventanas nuevas
            // (window.open, target=_blank): la navegación ya la filtra `on_navigation`.
            let config = app.config().app.windows.iter().find(|w| w.label == "main").cloned().ok_or("falta la ventana main")?;
            let titulo = estado(&handle).puente.proyecto().map(|m| format!("{} · Montador", nombre_proyecto(&m)));
            let mut b = WebviewWindowBuilder::from_config(&handle, &config)?.on_new_window(|url, _| {
                eprintln!("[navegación] ventana nueva bloqueada: {url}");
                NewWindowResponse::Deny
            });
            if let Some(t) = titulo {
                b = b.title(t);
            }
            b.build()?;
            Ok(())
        })
        .build(contexto)
        .expect("no se pudo arrancar Montador");
    app.run(move |app, evento| {
        if let RunEvent::Exit = evento {
            // Cerrar stdin del motor y darle 2 s antes de matarlo.
            estado(app).puente.reiniciar();
        }
    });
}
