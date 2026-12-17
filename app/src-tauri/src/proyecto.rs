//! El proyecto abierto: qué carpeta es un proyecto de montaje y la vigilancia de lo que cambia fuera de la app.

use std::path::{Path, PathBuf};
use std::sync::mpsc::{self, RecvTimeoutError};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use notify::event::{EventKind, MetadataKind, ModifyKind};
use notify::{RecursiveMode, Watcher};

/// Espera sin cambios nuevos antes de avisar (una ráfaga de escrituras es un solo aviso).
pub const ESPERA_VIGILANCIA: Duration = Duration::from_millis(500);
/// Tras un guardado de la propia app, lo que llegue en este margen es suyo y no se avisa.
pub const MARGEN_PROPIO: Duration = Duration::from_millis(1500);

/// La carpeta `montaje/` de `p`: `p` misma si tiene `proyecto.json`, o `p/montaje` si es la raíz del viaje.
pub fn carpeta_montaje(p: &Path) -> Option<PathBuf> {
    let p = p.canonicalize().ok()?;
    [p.clone(), p.join("montaje")].into_iter().find(|m| m.join("proyecto.json").is_file())
}

/// Lo que escribe la propia app, para no tomarlo por un cambio de fuera.
#[derive(Default)]
pub struct Escrituras(Mutex<(usize, Option<Instant>)>);

impl Escrituras {
    pub fn empezar(&self) {
        self.0.lock().unwrap().0 += 1;
    }

    pub fn acabar(&self) {
        let mut e = self.0.lock().unwrap();
        e.0 = e.0.saturating_sub(1);
        e.1 = Some(Instant::now());
    }

    /// ¿Hay un guardado en marcha o acabó hace menos de `MARGEN_PROPIO`?
    pub fn propia(&self) -> bool {
        let e = self.0.lock().unwrap();
        e.0 > 0 || e.1.is_some_and(|t| t.elapsed() < MARGEN_PROPIO)
    }
}

/// Vigila los `VIGILADOS` y `estudio/` mientras viva.
pub struct Vigilancia {
    _vigilante: notify::RecommendedWatcher,
}

/// Los ficheros de `montaje/` que lee la página. Además de `proyecto.json`, `musica.json` (lo cambia
/// `montador musica ajustar`), `frases.json` y `catalogo.json`.
pub const VIGILADOS: [&str; 4] = ["proyecto.json", "musica.json", "frases.json", "catalogo.json"];

/// El cerrojo de fichero del montador (`estudio/.cerrojo`): crearlo o abrirlo no es un cambio de datos.
pub const CERROJO: &str = ".cerrojo";

/// ¿Es `ev` un cambio de uno de los `VIGILADOS` de `montaje/` o de algo de `montaje/estudio/` (salvo el `.cerrojo`)?
pub fn cuenta(ev: &notify::Event, montaje: &Path) -> bool {
    let cambio = match ev.kind {
        EventKind::Create(_) | EventKind::Remove(_) => true,
        EventKind::Modify(ModifyKind::Metadata(MetadataKind::AccessTime)) => false,
        EventKind::Modify(_) => true,
        _ => false,     // leer (Access) no cambia nada
    };
    let estudio = montaje.join("estudio");
    cambio
        && ev.paths.iter().any(|p| {
            (p.parent() == Some(montaje) && p.file_name().is_some_and(|n| VIGILADOS.iter().any(|v| n == *v)))
                || (p.starts_with(&estudio) && p != &estudio && p.file_name().is_some_and(|n| n != CERROJO))
        })
}

/// Empieza a vigilar `montaje`; `aviso` se llama tras `espera` sin cambios nuevos, una vez por ráfaga.
pub fn vigilar(montaje: &Path, espera: Duration, aviso: impl Fn() + Send + 'static) -> notify::Result<Vigilancia> {
    let (tx, rx) = mpsc::channel::<()>();
    let m = montaje.to_path_buf();
    let mut vigilante = notify::recommended_watcher(move |r: notify::Result<notify::Event>| {
        if let Ok(ev) = r {
            if cuenta(&ev, &m) {
                let _ = tx.send(());
            }
        }
    })?;
    // montaje/ sin bajar (proyecto.json se guarda renombrando otro fichero encima: se vigila la carpeta)
    vigilante.watch(montaje, RecursiveMode::NonRecursive)?;
    let estudio = montaje.join("estudio");
    if estudio.is_dir() {
        vigilante.watch(&estudio, RecursiveMode::Recursive)?;
    }
    // Al soltar el vigilante se suelta `tx` y el hilo acaba.
    std::thread::spawn(move || {
        while rx.recv().is_ok() {
            loop {
                match rx.recv_timeout(espera) {
                    Ok(()) => continue,
                    Err(RecvTimeoutError::Timeout) => break,
                    Err(RecvTimeoutError::Disconnected) => return,
                }
            }
            aviso();
        }
    });
    Ok(Vigilancia { _vigilante: vigilante })
}

/// El proyecto con el que arranca la app: el de `MONTADOR_PROYECTO` si vale; si no, el primer reciente que siga
/// siendo un proyecto de montaje; si no hay ninguno, `None` (pantalla de inicio). Devuelve la carpeta `montaje/`.
pub fn proyecto_inicial(entorno: Option<PathBuf>, recientes: &[PathBuf]) -> Option<PathBuf> {
    if let Some(ruta) = entorno {
        match carpeta_montaje(&ruta) {
            Some(m) => return Some(m),
            None => eprintln!("[proyecto] {} no es un proyecto de montaje", ruta.display()),
        }
    }
    recientes.iter().find_map(|r| carpeta_montaje(r))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Arc;

    fn carpeta(nombre: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("montador-proyecto-{}-{nombre}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d.canonicalize().unwrap()
    }

    #[test]
    fn carpeta_montaje_acepta_la_raiz_y_montaje() {
        let d = carpeta("acepta");
        let m = d.join("montaje");
        fs::create_dir_all(&m).unwrap();
        fs::write(m.join("proyecto.json"), "{}").unwrap();
        assert_eq!(carpeta_montaje(&d), Some(m.clone()));
        assert_eq!(carpeta_montaje(&m), Some(m.clone()));
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn carpeta_montaje_rechaza_una_carpeta_sin_proyecto_json() {
        let d = carpeta("rechaza");
        assert_eq!(carpeta_montaje(&d), None);
        fs::create_dir_all(d.join("montaje")).unwrap();
        assert_eq!(carpeta_montaje(&d), None);
        assert_eq!(carpeta_montaje(&d.join("montaje")), None);
        // proyecto.json que es una carpeta tampoco vale
        fs::create_dir_all(d.join("montaje").join("proyecto.json")).unwrap();
        assert_eq!(carpeta_montaje(&d), None);
        assert_eq!(carpeta_montaje(&d.join("no-esta")), None);
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn el_cerrojo_de_estudio_no_cuenta_como_cambio() {
        use notify::event::CreateKind;
        let m = Path::new("/p/montaje");
        let ev = |ruta: &str| notify::Event::new(EventKind::Create(CreateKind::File)).add_path(PathBuf::from(ruta));
        assert!(cuenta(&ev("/p/montaje/estudio/s1.json"), m));
        assert!(cuenta(&ev("/p/montaje/proyecto.json"), m));
        assert!(!cuenta(&ev("/p/montaje/estudio/.cerrojo"), m));
        let modif = notify::Event::new(EventKind::Modify(ModifyKind::Data(notify::event::DataChange::Any)))
            .add_path(PathBuf::from("/p/montaje/estudio/.cerrojo"));
        assert!(!cuenta(&modif, m));
    }

    #[test]
    fn escrituras_propias_con_margen() {
        let e = Escrituras::default();
        assert!(!e.propia());
        e.empezar();
        assert!(e.propia());
        e.acabar();
        assert!(e.propia());      // acaba de terminar
        *e.0.lock().unwrap() = (0, Some(Instant::now() - MARGEN_PROPIO - Duration::from_millis(10)));
        assert!(!e.propia());
    }

    fn esperar_a(n: &AtomicUsize, quiero: usize) -> usize {
        let fin = Instant::now() + Duration::from_secs(3);
        while Instant::now() < fin && n.load(Ordering::SeqCst) < quiero {
            std::thread::sleep(Duration::from_millis(20));
        }
        std::thread::sleep(Duration::from_millis(400));   // que no lleguen más
        n.load(Ordering::SeqCst)
    }

    #[test]
    fn vigilar_avisa_una_vez_por_rafaga_de_proyecto_y_estudio() {
        let m = carpeta("vigilar");
        fs::write(m.join("proyecto.json"), "{}").unwrap();
        fs::create_dir_all(m.join("estudio")).unwrap();
        fs::write(m.join("estudio").join("dia1.json"), "{}").unwrap();
        let n = Arc::new(AtomicUsize::new(0));
        let n2 = n.clone();
        let _v = vigilar(&m, Duration::from_millis(150), move || {
            n2.fetch_add(1, Ordering::SeqCst);
        })
        .unwrap();
        // leer no cuenta; otro fichero de montaje/ tampoco
        let _ = fs::read_to_string(m.join("proyecto.json")).unwrap();
        fs::write(m.join("notas.txt"), "x").unwrap();
        fs::create_dir_all(m.join("vistas")).unwrap();
        fs::write(m.join("vistas").join("f1.jpg"), "x").unwrap();
        assert_eq!(esperar_a(&n, 1), 0);
        // tres escrituras seguidas: un aviso
        for i in 0..3 {
            fs::write(m.join("estudio").join("dia1.json"), format!("{{\"v\": {i}}}")).unwrap();
            std::thread::sleep(Duration::from_millis(30));
        }
        assert_eq!(esperar_a(&n, 1), 1);
        // guardado atómico de proyecto.json (fichero aparte y renombrado): otro aviso
        fs::write(m.join(".proyecto.json.tmp"), "{\"a\": 1}").unwrap();
        fs::rename(m.join(".proyecto.json.tmp"), m.join("proyecto.json")).unwrap();
        assert_eq!(esperar_a(&n, 2), 2);
        // musica.json (montador musica ajustar): otro aviso
        fs::write(m.join("musica.json"), "{}").unwrap();
        assert_eq!(esperar_a(&n, 3), 3);
        let _ = fs::remove_dir_all(&m);
    }

    #[test]
    fn vigilar_sin_estudio_vigila_proyecto_json() {
        let m = carpeta("sin-estudio");
        fs::write(m.join("proyecto.json"), "{}").unwrap();
        let n = Arc::new(AtomicUsize::new(0));
        let n2 = n.clone();
        let v = vigilar(&m, Duration::from_millis(100), move || {
            n2.fetch_add(1, Ordering::SeqCst);
        })
        .unwrap();
        fs::write(m.join("proyecto.json"), "{\"b\": 2}").unwrap();
        assert_eq!(esperar_a(&n, 1), 1);
        drop(v);
        fs::write(m.join("proyecto.json"), "{\"b\": 3}").unwrap();
        assert_eq!(esperar_a(&n, 2), 1);       // ya no se vigila
        let _ = fs::remove_dir_all(&m);
    }

    #[test]
    fn proyecto_inicial_prefiere_el_entorno_y_luego_el_primer_reciente_valido() {
        let d = carpeta("inicial");
        let mk = |n: &str| {
            let m = d.join(n).join("montaje");
            fs::create_dir_all(&m).unwrap();
            fs::write(m.join("proyecto.json"), "{}").unwrap();
            m
        };
        let (a, b) = (mk("a"), mk("b"));
        let roto = d.join("borrado");
        assert_eq!(proyecto_inicial(Some(a.clone()), &[b.clone()]), Some(a.clone()));
        assert_eq!(proyecto_inicial(None, &[b.clone(), a.clone()]), Some(b.clone()));
        // un reciente que ya no existe se salta; el entorno inválido cae a los recientes
        assert_eq!(proyecto_inicial(None, &[roto.clone(), a.clone()]), Some(a.clone()));
        assert_eq!(proyecto_inicial(Some(roto.clone()), &[b.clone()]), Some(b.clone()));
        assert_eq!(proyecto_inicial(None, &[roto.clone()]), None);
        assert_eq!(proyecto_inicial(None, &[]), None);
        let _ = fs::remove_dir_all(&d);
    }
}
