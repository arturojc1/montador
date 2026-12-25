// Sin consola extra en Windows en las compilaciones de release.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use montador_app::ajustes::{self, Ajustes};
use montador_app::claude::{Claude, Emisor};
use montador_app::proyecto::{self, Vigilancia};
use montador_app::tareas::{self, Tareas};
use montador_app::puente::{Cambio, Puente};
use montador_app::{medios, navegacion};
use serde_json::{json, Value};
use tauri::menu::{CheckMenuItem, CheckMenuItemBuilder, Menu, MenuBuilder, MenuItemBuilder, Submenu, SubmenuBuilder};
use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Emitter, Manager, RunEvent, State, WebviewWindow, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind, MessageDialogResult};

/// Lo que se espera a que la página diga si hay cambios sin guardar; si no contesta (no ha cargado o ha fallado),
/// no hay nada que perder y se sigue.
const ESPERA_PAGINA: Duration = Duration::from_secs(2);
/// Lo más que se espera al «Guardar» del diálogo antes de olvidar la acción (no se hace: se puede volver a pedir).
const ESPERA_GUARDADO: Duration = Duration::from_secs(60);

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
    /// Compartidos con `Claude` (que guarda en ellos la conversación de cada proyecto).
    ajustes: Arc<Mutex<Ajustes>>,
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
    /// Los topes de pasos de Claude que se ofrecen, con su marca.
    pasos: Vec<(u32, CheckMenuItem<tauri::Wry>)>,
    /// Las calidades de previsualización (Ver), con su marca.
    calidades: Vec<(String, CheckMenuItem<tauri::Wry>)>,
}

/// Topes de acciones por encargo a Claude que ofrece Archivo › Pasos de Claude.
const OPCIONES_PASOS: [u32; 5] = [10, 25, 50, 100, 200];

fn construir_menu(app: &AppHandle) -> tauri::Result<(Menu<tauri::Wry>, Menus)> {
    let recientes = SubmenuBuilder::new(app, "Recientes").build()?;
    let mut pasos = Vec::new();
    let mut sub_pasos = SubmenuBuilder::new(app, "Pasos de Claude por encargo");
    for n in OPCIONES_PASOS {
        let item = CheckMenuItemBuilder::with_id(format!("pasos:{n}"), n.to_string()).build(app)?;
        sub_pasos = sub_pasos.item(&item);
        pasos.push((n, item));
    }
    let archivo = SubmenuBuilder::new(app, "Archivo")
        .item(&MenuItemBuilder::with_id("abrir", "Abrir proyecto…").accelerator("CmdOrCtrl+O").build(app)?)
        .item(&recientes)
        .separator()
        .item(&MenuItemBuilder::with_id("preferencias", "Preferencias…").build(app)?)
        .item(&MenuItemBuilder::with_id("claude_binario", "Binario de Claude…").build(app)?)
        .item(&MenuItemBuilder::with_id("claude_terminal", "Abrir conversación en terminal").build(app)?)
        .item(&sub_pasos.build()?)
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
    let mut calidades = Vec::new();
    let mut calidad = SubmenuBuilder::new(app, "Calidad de previsualización");
    for (id, texto) in [("normal", "Normal"), ("ligera", "Ligera")] {
        let item = CheckMenuItemBuilder::with_id(format!("calidad:{id}"), texto).build(app)?;
        calidad = calidad.item(&item);
        calidades.push((id.to_string(), item));
    }
    let ver = SubmenuBuilder::new(app, "Ver")
        .item(&tema.build()?)
        .item(&calidad.build()?)
        .separator()
        .item(&MenuItemBuilder::with_id("zoom:1", "Acercar (Ctrl++)").build(app)?)
        .item(&MenuItemBuilder::with_id("zoom:-1", "Alejar (Ctrl+−)").build(app)?)
        .item(&MenuItemBuilder::with_id("zoom:0", "Tamaño real (Ctrl+0)").build(app)?)
        .separator()
        .item(&MenuItemBuilder::with_id("recargar", "Recargar").accelerator("CmdOrCtrl+R").build(app)?)
        .item(&MenuItemBuilder::with_id("pantalla_completa", "Pantalla completa").accelerator("F11").build(app)?)
        .build()?;
    let menu = MenuBuilder::new(app).items(&[&archivo, &ver]).build()?;
    Ok((menu, Menus { recientes, temas, pasos, calidades }))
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
            for (n, item) in &m.pasos {
                item.set_checked(*n == a.pasos_claude)?;
            }
            for (id, item) in &m.calidades {
                item.set_checked(*id == a.calidad_previa)?;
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
        "claude_binario" => elegir_claude(app),
        "claude_terminal" => {
            if let Err(e) = app.state::<Arc<Claude>>().abrir_terminal() {
                aviso(app, "Conversación en terminal", e);
            }
        }
        "salir" => pedir(app, Accion::Cerrar),
        "recargar" => pedir(app, Accion::Recargar),
        "pantalla_completa" => {
            if let Some(w) = ventana(app) {
                let _ = w.set_fullscreen(!w.is_fullscreen().unwrap_or(false));
            }
        }
        _ => {
            if let Some(d) = id.strip_prefix("zoom:").and_then(|d| d.parse::<i32>().ok()) {
                let actual = estado(app).ajustes.lock().unwrap().zoom;
                aplicar_zoom(app, ajustes::paso_zoom(actual, d), true);
            } else if let Some(n) = id.strip_prefix("pasos:").and_then(|n| n.parse::<u32>().ok()) {
                fijar_pasos_claude(app, n);
            } else if let Some(c) = id.strip_prefix("calidad:") {
                fijar_calidad(app, c);
            } else if let Some(t) = id.strip_prefix("tema:") {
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

/// Ver › Calidad de previsualización: se guarda, se marca en el menú y la página recibe `calidad-previa`.
fn fijar_calidad(app: &AppHandle, calidad: &str) {
    if !ajustes::CALIDADES.contains(&calidad) {
        return;
    }
    {
        let est = estado(app);
        let mut a = est.ajustes.lock().unwrap();
        a.calidad_previa = calidad.to_string();
        guardar_ajustes(&a);
    }
    rehacer_menu(app);
    if let Err(e) = app.emit("calidad-previa", calidad) {
        eprintln!("[calidad] {e}");
    }
}

/// Pone el zoom de toda la interfaz (acotado), lo guarda y devuelve el aplicado. Con `avisar`, la página muestra
/// el indicador y repinta la línea de tiempo (cuando el cambio no viene de ella).
fn aplicar_zoom(app: &AppHandle, factor: f64, avisar: bool) -> f64 {
    let z = ajustes::limitar_zoom(factor);
    {
        let est = estado(app);
        let mut a = est.ajustes.lock().unwrap();
        if a.zoom != z {
            a.zoom = z;
            guardar_ajustes(&a);
        }
    }
    if let Some(w) = ventana(app) {
        if let Err(e) = w.set_zoom(z) {
            eprintln!("[zoom] no se pudo aplicar: {e}");
        }
        if avisar {
            let _ = w.eval(format!("typeof zoomAplicado === 'function' && zoomAplicado({z})"));
        }
    }
    z
}

/// El zoom que pide la página (Ctrl+rueda, Ctrl++, Ctrl+-, Ctrl+0): devuelve el aplicado.
#[tauri::command]
fn fijar_zoom(factor: f64, app: AppHandle) -> f64 {
    aplicar_zoom(&app, factor, false)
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
        let actual = estado(&app).puente.montador();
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

/// Archivo › Binario de Claude…: el ejecutable de `claude` que usa el panel de Claude.
fn elegir_claude(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        let actual = estado(&app).ajustes.lock().unwrap().claude.clone();
        let mut d = app.dialog().file().set_title("Binario de claude");
        if let Some(c) = actual.parent().filter(|c| c.is_dir()) {
            d = d.set_directory(c);
        }
        if let Some(w) = ventana(&app) {
            d = d.set_parent(&w);
        }
        let Some(elegido) = d.blocking_pick_file().and_then(|f| f.into_path().ok()) else { return };
        if !elegido.is_file() {
            aviso(&app, "Binario de Claude", format!("«{}» no es un fichero.", elegido.display()));
            return;
        }
        let est = estado(&app);
        let mut a = est.ajustes.lock().unwrap();
        a.claude = elegido;
        guardar_ajustes(&a);
    });
}

/// Archivo › Pasos de Claude por encargo: el tope de acciones, que se guarda y se marca en el menú.
fn fijar_pasos_claude(app: &AppHandle, n: u32) {
    {
        let est = estado(app);
        let mut a = est.ajustes.lock().unwrap();
        a.pasos_claude = n.max(1);
        guardar_ajustes(&a);
    }
    rehacer_menu(app);
}

/// Deja `m` como proyecto abierto: motor nuevo, medios, recientes, menú, vigilancia y título (sin recargar la página).
fn fijar_proyecto(app: &AppHandle, m: PathBuf) {
    let est = estado(app);
    est.puente.cambiar(Cambio::Proyecto(m.clone()));
    est.medios.fijar(Some(m.clone()));
    // el motor arranca mientras se prepara la ventana o se recarga la página
    let puente = est.puente.clone();
    tauri::async_runtime::spawn(async move { puente.precalentar().await });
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
    // Cerrar, abrir otro proyecto o cambiar de montador acaban con la tarea de fondo: se pregunta antes.
    if !matches!(accion, Accion::Recargar) {
        let tareas = app.state::<Arc<Tareas>>().inner().clone();
        if tareas.en_curso().is_some() {
            let en_cola = tareas.cola().len();
            let texto = if en_cola == 0 {
                "Hay una exportación en curso: ¿cancelarla y salir?".to_string()
            } else {
                format!("Hay una exportación en curso y {en_cola} en cola: ¿cancelarla y salir?")
            };
            let mut d = app
                .dialog()
                .message(texto)
                .title("Exportación en curso")
                .kind(MessageDialogKind::Warning)
                .buttons(MessageDialogButtons::OkCancelCustom("Sí".into(), "No".into()));
            if let Some(w) = ventana(app) {
                d = d.parent(&w);
            }
            if !d.blocking_show() {
                return;
            }
            // la cola primero: si no, al caer la en curso arrancaría la siguiente
            tareas.parar_cola();
            tareas.cancelar();
        }
    }
    if !matches!(accion, Accion::Cerrar) {
        // La página saliente deja de pedir nada antes del cambio (y aunque llegara a pedir, el cambio de
        // generación del puente la rechaza): no puede escribir en el proyecto nuevo.
        if let Some(w) = ventana(app) {
            let _ = w.eval("typeof cerrarPagina === 'function' && cerrarPagina()");
        }
    }
    match accion {
        Accion::Cerrar => {
            if let Some(w) = ventana(app) {
                let _ = w.destroy();
            }
            return;
        }
        Accion::Abrir(m) => fijar_proyecto(app, m),
        Accion::Recargar => {
            est.puente.cambiar(Cambio::Recargar);
            vigilar(app); // por si estudio/ no existía al abrir
        }
        Accion::Montador(m) => {
            {
                let mut a = est.ajustes.lock().unwrap();
                a.montador = m.clone();
                guardar_ajustes(&a);
            }
            est.puente.cambiar(Cambio::Montador(m));
        }
    }
    if let Some(w) = ventana(app) {
        if let Err(e) = w.reload() {
            eprintln!("[ventana] no se pudo recargar: {e}");
        }
    }
}

// --- encargos a Claude ---------------------------------------------------------------------------------------------

/// Los eventos del encargo (`claude-texto`, `claude-accion`, `claude-fin`) van a la página.
fn emisor(app: &AppHandle) -> Emisor {
    let app = app.clone();
    Arc::new(move |nombre: &str, carga: Value| {
        if let Err(e) = app.emit(nombre, carga) {
            eprintln!("[claude] {nombre}: {e}");
        }
    })
}

/// Enviar: lanza el encargo (vuelve enseguida; lo demás llega por eventos). Error si ya hay uno en curso.
#[tauri::command]
fn claude_enviar(
    texto: String,
    contexto: Value,
    fichas: Option<Value>,
    app: AppHandle,
    claude: State<'_, Arc<Claude>>,
) -> Result<(), String> {
    claude.enviar(emisor(&app), texto, contexto, fichas.unwrap_or(Value::Null))
}

/// Parar: mata el encargo en curso (en otro hilo: espera a que acabe). Llega `claude-fin`.
#[tauri::command]
fn claude_parar(claude: State<'_, Arc<Claude>>) {
    let c = claude.inner().clone();
    std::thread::spawn(move || c.parar());
}

/// Nueva conversación para el proyecto abierto.
#[tauri::command]
fn claude_nueva(claude: State<'_, Arc<Claude>>) {
    claude.nueva();
}

/// Abre la conversación del proyecto en la terminal del sistema.
#[tauri::command]
fn claude_terminal(claude: State<'_, Arc<Claude>>) -> Result<(), String> {
    claude.abrir_terminal()
}

/// Deshacer el último lote (o `lote`, el de un encargo concreto). Con `{"errores", "necesita_forzar": true}` la página pregunta y repite con `forzar`.
#[tauri::command]
async fn claude_deshacer(forzar: bool, lote: Option<String>, claude: State<'_, Arc<Claude>>) -> Result<Value, String> {
    let c = claude.inner().clone();
    tauri::async_runtime::spawn_blocking(move || c.deshacer(forzar, lote)).await.map_err(|e| format!("error interno: {e}"))?
}

/// Rehacer lo último que se deshizo (simétrico a `claude_deshacer`; sin `lote`).
#[tauri::command]
async fn claude_rehacer(forzar: bool, claude: State<'_, Arc<Claude>>) -> Result<Value, String> {
    let c = claude.inner().clone();
    tauri::async_runtime::spawn_blocking(move || c.rehacer(forzar)).await.map_err(|e| format!("error interno: {e}"))?
}

/// El historial del panel del proyecto abierto.
#[tauri::command]
fn claude_historial(claude: State<'_, Arc<Claude>>) -> Value {
    claude.historial()
}

// --- tareas de fondo: compilar y proxies ligeros --------------------------------------------------------------------

/// Los eventos de la tarea (`tarea-progreso`, `tarea-fin`) van a la página.
fn emisor_tarea(app: &AppHandle) -> Emisor {
    let app = app.clone();
    Arc::new(move |nombre: &str, carga: Value| {
        if let Err(e) = app.emit(nombre, carga) {
            eprintln!("[tareas] {nombre}: {e}");
        }
    })
}

/// Compila la previa (540p) o la final. La final la confirma aquí mismo el diálogo nativo (solo sigue con «Sí,
/// renderiza»), con las `opciones` (validadas aquí con listas cerradas) en el texto; `aviso_previa` es informativo (la página sabe si hay previa al día) y solo añade texto al diálogo.
/// Es `async` para poder esperar al diálogo sin bloquear el hilo principal. Vuelve en cuanto la tarea arranca.
#[tauri::command]
async fn compilar(
    tipo: String,
    aviso_previa: Option<bool>,
    opciones: Option<tareas::OpcionesExportar>,
    app: AppHandle,
    tareas: State<'_, Arc<Tareas>>,
) -> Result<(), String> {
    if tipo != "previa" && tipo != "final" {
        return Err(format!("tipo de compilación desconocido: {tipo}"));
    }
    // opciones inválidas: error antes de cualquier diálogo
    if let Some(o) = &opciones {
        tareas::validar_opciones(o)?;
    }
    // sin proyecto abierto, error antes de cualquier diálogo
    let montaje = estado(&app).puente.proyecto().ok_or("no hay ningún proyecto abierto")?;
    let titulo = tareas::titulo_del_proyecto(&montaje);
    let preguntar = |texto: &str| {
        let mut d = app
            .dialog()
            .message(texto)
            .title("Versión final")
            .kind(MessageDialogKind::Warning)
            .buttons(MessageDialogButtons::OkCancelCustom("Sí, renderiza".into(), "No".into()));
        if let Some(w) = ventana(&app) {
            d = d.parent(&w);
        }
        d.blocking_show()
    };
    tareas.iniciar_confirmado(emisor_tarea(&app), &tipo, &titulo, aviso_previa.unwrap_or(false), opciones.as_ref(), &preguntar)
}

/// Genera los proxies ligeros (426×240) que faltan. Vuelve enseguida.
#[tauri::command]
fn generar_ligeros(app: AppHandle, tareas: State<'_, Arc<Tareas>>) -> Result<(), String> {
    tareas.iniciar(emisor_tarea(&app), "ligeros", None)
}

/// Cancela la tarea en curso (en otro hilo: espera a que acabe). Llega `tarea-fin`.
#[tauri::command]
fn cancelar_tarea(tareas: State<'_, Arc<Tareas>>) {
    let t = tareas.inner().clone();
    std::thread::spawn(move || t.cancelar());
}

/// Quita una tarea de la cola. `false` si ya no estaba.
#[tauri::command]
fn quitar_de_cola(id: u64, tareas: State<'_, Arc<Tareas>>) -> bool {
    tareas.quitar_de_cola(id)
}

/// La cola de tareas: `[{id, tipo, texto}]`.
#[tauri::command]
fn cola_de_tareas(tareas: State<'_, Arc<Tareas>>) -> Vec<serde_json::Value> {
    tareas.cola()
}

/// El tipo de la tarea en curso, si hay una.
#[tauri::command]
fn tarea_en_curso(tareas: State<'_, Arc<Tareas>>) -> Option<String> {
    tareas.en_curso()
}

/// «Abrir carpeta»: `xdg-open` solo para rutas dentro del proyecto abierto o de la carpeta de Montajes.
#[tauri::command]
fn abrir_carpeta(ruta: String, app: AppHandle) -> Result<(), String> {
    let montaje = estado(&app).puente.proyecto().ok_or("no hay ningún proyecto abierto")?;
    let ruta = tareas::ruta_permitida(&montaje, &tareas::carpeta_montajes(), Path::new(&ruta))
        .ok_or("esa ruta no está en el proyecto ni en Montajes")?;
    let mut hijo = std::process::Command::new("xdg-open")
        .arg(&ruta)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .spawn()
        .map_err(|e| format!("no se pudo abrir {}: {e}", ruta.display()))?;
    // se recoge para no dejar un zombi
    std::thread::spawn(move || {
        let _ = hijo.wait();
    });
    Ok(())
}

// --- órdenes de la página ------------------------------------------------------------------------------------------

/// Lo que la página pide con `invoke("api", {op, args})`; devuelve `{estado, cuerpo}` (nunca un error de Tauri).
#[tauri::command]
/// `generacion` es la que la página leyó de `estado_app` al cargar: la de una página que se ha quedado atrás (la
/// del proyecto anterior, hasta que se recarga) da 409 y no llega al motor.
async fn api(op: String, args: Value, generacion: Option<u64>, estado: State<'_, Arc<Puente>>) -> Result<Value, String> {
    let (estado, cuerpo) = estado.llamar(&op, args, generacion).await;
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
        "zoom": a.zoom,
        "calidad_previa": a.calidad_previa,
        "version": env!("CARGO_PKG_VERSION"),
        "commit": env!("MONTADOR_COMMIT"),
        "proyecto": est.puente.proyecto().map(|p| p.to_string_lossy().into_owned()),
        "generacion": est.puente.generacion(),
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
    // Con `MONTADOR_BANCO` o `MONTADOR_PROYECTO` los ajustes son de solo lectura: una prueba no deja huella (ni recientes ni nada
    // en ajustes.json). Si la dejara, la app instalada se abriría luego con la copia de pruebas en vez de con el montaje.
    let (banco, al_arrancar) = (std::env::var_os("MONTADOR_BANCO"), std::env::var_os("MONTADOR_PROYECTO"));
    let ajustes = ajustes::cargar_sesion(&ajustes::ruta(), &[banco.as_deref(), al_arrancar.as_deref()]);
    // Para desarrollo: `MONTADOR_RAIZ` manda sobre la carpeta del montador de los ajustes (sin guardarla) y
    // `MONTADOR_PROYECTO` abre ese proyecto al arrancar.
    let montador = std::env::var_os("MONTADOR_RAIZ").map(PathBuf::from).unwrap_or_else(|| ajustes.montador.clone());
    let al_arrancar = al_arrancar.map(PathBuf::from);

    let puente = Arc::new(Puente::new(montador));
    let ajustes = Arc::new(Mutex::new(ajustes));
    // Se para al cambiar de proyecto o de montador y al salir (`Puente::cambiar` y `Puente::cerrar`).
    let claude = Claude::new(puente.clone(), ajustes.clone(), ajustes::ruta());
    // Igual con las tareas de fondo (compilar, proxies ligeros).
    let tareas = Tareas::new(puente.clone());
    let medios_proyecto = Arc::new(medios::Proyecto::new(None));
    let p = puente.clone();
    let pedir_vista: medios::PedirVista = Arc::new(move |fid: &str, mini: bool| {
        let op = if mini { "vista_mini" } else { "vista_foto" };
        let (estado, cuerpo) = tauri::async_runtime::block_on(p.llamar_interna(op, json!({"fid": fid})));
        if estado != 200 {
            eprintln!("[medios] {op} {fid}: {estado} {cuerpo}");
        }
    });
    let servidor =
        medios::arrancar(medios_proyecto.clone(), pedir_vista).expect("no se pudo abrir el servidor de medios");
    // `url()` del estudio lee esta base en cada llamada; tiene que estar antes que el código de la página.
    let mut base = format!("window.__MONTADOR_MEDIOS__ = {:?};", servidor.base);
    // Modo banco de fluidez (montador/estudio_web/banco.js): `MONTADOR_BANCO` (`1` o `banco=1&corrida=…&etiqueta=…`) lo
    // activa. Sin la variable, la página no recibe nada y se comporta como siempre.
    if let Some(banco) = std::env::var("MONTADOR_BANCO").ok().filter(|b| !b.is_empty()) {
        base.push_str(&format!(" window.__MONTADOR_BANCO__ = {banco:?};"));
    }

    let estado_app_ = Arc::new(Estado {
        ajustes,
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
        .manage(claude)
        .manage(tareas)
        .invoke_handler(tauri::generate_handler![
            api,
            estado_app,
            fijar_zoom,
            abrir_proyecto,
            abrir_reciente,
            cambios_respuesta,
            claude_enviar,
            claude_parar,
            claude_nueva,
            claude_terminal,
            claude_deshacer,
            claude_rehacer,
            claude_historial,
            compilar,
            generar_ligeros,
            cancelar_tarea,
            tarea_en_curso,
            quitar_de_cola,
            cola_de_tareas,
            abrir_carpeta
        ])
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
            // Spec §5.4: al arrancar se abre el último proyecto; si ya no está, la pantalla de inicio.
            let recientes = estado(&handle).ajustes.lock().unwrap().recientes.clone();
            if let Some(m) = proyecto::proyecto_inicial(al_arrancar, &recientes) {
                fijar_proyecto(&handle, m);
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
            let zoom = estado(&handle).ajustes.lock().unwrap().zoom;
            if zoom != 1.0 {
                aplicar_zoom(&handle, zoom, false);
            }
            Ok(())
        })
        .build(contexto)
        .expect("no se pudo arrancar Montador");
    app.run(move |app, evento| {
        if let RunEvent::Exit = evento {
            // Parar el encargo a Claude si lo hay; cerrar stdin del motor y darle 2 s antes de matarlo.
            estado(app).puente.cerrar();
        }
    });
}
