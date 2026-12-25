//! Ajustes de la app en `~/.config/montador/ajustes.json`: la carpeta del montador, los proyectos recientes, el tema
//! y lo del Claude de la app (el binario, el tope de acciones por encargo y la conversación de cada proyecto).

use std::collections::BTreeMap;
use std::ffi::OsStr;
use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

/// Cuántos proyectos recientes se recuerdan.
pub const MAX_RECIENTES: usize = 10;
pub const TEMAS: [&str; 3] = ["sistema", "claro", "oscuro"];
pub const ZOOM_MIN: f64 = 0.6;
pub const ZOOM_MAX: f64 = 2.0;
pub const ZOOM_PASO: f64 = 0.1;
/// Acciones (llamadas a herramientas) por encargo a Claude, si no se dice otra cosa.
pub const PASOS_CLAUDE: u32 = 25;
/// Calidades de previsualización que ofrece Ver › Calidad de previsualización.
pub const CALIDADES: [&str; 2] = ["normal", "ligera"];

/// Deja `z` entre `ZOOM_MIN` y `ZOOM_MAX`, con 2 decimales; lo que no es un número da 1.0.
pub fn limitar_zoom(z: f64) -> f64 {
    if !z.is_finite() {
        return 1.0;
    }
    ((z.clamp(ZOOM_MIN, ZOOM_MAX)) * 100.0).round() / 100.0
}

/// El zoom un paso (10 %) más cerca (`dir` > 0), más lejos (`dir` < 0) o el 100 % (`dir` == 0).
pub fn paso_zoom(actual: f64, dir: i32) -> f64 {
    match dir {
        0 => 1.0,
        d => limitar_zoom(actual + ZOOM_PASO * f64::from(d.signum())),
    }
}


#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Ajustes {
    /// Carpeta del montador (la que tiene `bin/montador`).
    pub montador: PathBuf,
    /// Carpetas `montaje/` abiertas, la última arriba.
    pub recientes: Vec<PathBuf>,
    /// «sistema», «claro» u «oscuro».
    pub tema: String,
    /// Zoom de toda la interfaz (1.0 = 100 %), entre `ZOOM_MIN` y `ZOOM_MAX`.
    pub zoom: f64,
    /// El binario de `claude`.
    pub claude: PathBuf,
    /// Tope de acciones por encargo a Claude: al superarlo, la app corta el proceso.
    pub pasos_claude: u32,
    /// La conversación de Claude de cada proyecto: `{ruta de montaje/: uuid}`.
    pub sesiones_claude: BTreeMap<String, String>,
    /// Calidad de los proxies de previsualización: «normal» o «ligera».
    pub calidad_previa: String,
    /// Sesión que no deja huella (modo banco o proyecto puesto por el entorno): no anota recientes ni se escribe nunca. No va al fichero.
    #[serde(skip)]
    pub solo_lectura: bool,
}

/// `claude` del PATH si está; si no, `~/.local/bin/claude`.
pub fn claude_por_defecto() -> PathBuf {
    let en_path = std::env::var_os("PATH")
        .and_then(|p| std::env::split_paths(&p).map(|d| d.join("claude")).find(|c| c.is_file()));
    en_path.unwrap_or_else(|| dirs::home_dir().unwrap_or_default().join(".local").join("bin").join("claude"))
}

impl Default for Ajustes {
    fn default() -> Self {
        let casa = dirs::home_dir().unwrap_or_default();
        Ajustes {
            montador: casa.join("Vídeos").join("montador"),
            recientes: Vec::new(),
            tema: "sistema".into(),
            zoom: 1.0,
            claude: claude_por_defecto(),
            pasos_claude: PASOS_CLAUDE,
            sesiones_claude: BTreeMap::new(),
            calidad_previa: "normal".into(),
            solo_lectura: false,
        }
    }
}

/// `~/.config/montador/ajustes.json` (o bajo `$XDG_CONFIG_HOME`).
pub fn ruta() -> PathBuf {
    dirs::config_dir()
        .unwrap_or_else(|| dirs::home_dir().unwrap_or_default().join(".config"))
        .join("montador")
        .join("ajustes.json")
}

/// Los ajustes guardados; si falta el fichero o está roto, los de por defecto.
pub fn cargar() -> Ajustes {
    cargar_de(&ruta())
}

pub fn cargar_de(ruta: &Path) -> Ajustes {
    let mut a: Ajustes = fs::read(ruta).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
    if !TEMAS.contains(&a.tema.as_str()) {
        a.tema = "sistema".into();
    }
    if !a.zoom.is_finite() || !(ZOOM_MIN..=ZOOM_MAX).contains(&a.zoom) {
        a.zoom = 1.0;
    }
    a.recientes.truncate(MAX_RECIENTES);
    if !CALIDADES.contains(&a.calidad_previa.as_str()) {
        a.calidad_previa = "normal".into();
    }
    if a.pasos_claude == 0 {
        a.pasos_claude = PASOS_CLAUDE;
    }
    a
}

/// Los ajustes de una sesión de la app. `de_prueba` son `MONTADOR_BANCO` y `MONTADOR_PROYECTO`: con alguna puesta se leen como
/// siempre, pero quedan de solo lectura, para que un proyecto de banco o una copia de pruebas no pase a ser «el último abierto».
pub fn cargar_sesion(ruta: &Path, de_prueba: &[Option<&OsStr>]) -> Ajustes {
    let mut a = cargar_de(ruta);
    a.solo_lectura = de_prueba.iter().flatten().any(|v| !v.is_empty());
    a
}

/// Guarda los ajustes de una vez: se escribe un fichero aparte y se renombra encima.
pub fn guardar(a: &Ajustes) -> io::Result<()> {
    guardar_en(&ruta(), a)
}

pub fn guardar_en(ruta: &Path, a: &Ajustes) -> io::Result<()> {
    if a.solo_lectura {
        return Ok(());
    }
    let carpeta = ruta.parent().ok_or_else(|| io::Error::other("ruta de ajustes sin carpeta"))?;
    fs::create_dir_all(carpeta)?;
    let temporal = carpeta.join(format!(".ajustes.json.{}.tmp", std::process::id()));
    let escribir = || -> io::Result<()> {
        let mut f = fs::File::create(&temporal)?;
        f.write_all(&serde_json::to_vec_pretty(a).map_err(io::Error::other)?)?;
        f.write_all(b"\n")?;
        f.sync_all()?;
        fs::rename(&temporal, ruta)
    };
    let r = escribir();
    if r.is_err() {
        let _ = fs::remove_file(&temporal);
    }
    r
}

/// Pone `p` el primero de los recientes, sin repetirlo y con 10 como mucho.
pub fn anotar_reciente(a: &mut Ajustes, p: &Path) {
    if a.solo_lectura {
        return;
    }
    a.recientes.retain(|r| r != p);
    a.recientes.insert(0, p.to_path_buf());
    a.recientes.truncate(MAX_RECIENTES);
}

#[cfg(test)]
mod tests {
    use super::*;

    fn carpeta(nombre: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("montador-ajustes-{}-{nombre}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn anotar_reciente_deduplica_pone_el_ultimo_arriba_y_limita_a_10() {
        let mut a = Ajustes::default();
        for i in 0..12 {
            anotar_reciente(&mut a, Path::new(&format!("/p/{i}")));
        }
        assert_eq!(a.recientes.len(), MAX_RECIENTES);
        assert_eq!(a.recientes[0], PathBuf::from("/p/11"));
        assert_eq!(a.recientes[9], PathBuf::from("/p/2"));
        anotar_reciente(&mut a, Path::new("/p/5"));
        assert_eq!(a.recientes[0], PathBuf::from("/p/5"));
        assert_eq!(a.recientes.iter().filter(|p| **p == PathBuf::from("/p/5")).count(), 1);
        assert_eq!(a.recientes.len(), MAX_RECIENTES);
        assert_eq!(a.recientes[1], PathBuf::from("/p/11"));
    }

    #[test]
    fn cargar_con_json_roto_da_los_de_por_defecto() {
        let d = carpeta("roto");
        let f = d.join("ajustes.json");
        fs::write(&f, "{ esto no es json").unwrap();
        let a = cargar_de(&f);
        assert_eq!(a, Ajustes::default());
        assert!(a.montador.ends_with("Vídeos/montador"));
        assert!(a.recientes.is_empty());
        assert_eq!(a.tema, "sistema");
        // tipos que no cuadran: también los de por defecto
        fs::write(&f, r#"{"recientes": 3}"#).unwrap();
        assert_eq!(cargar_de(&f), Ajustes::default());
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn cargar_sin_fichero_da_los_de_por_defecto() {
        let d = carpeta("falta");
        assert_eq!(cargar_de(&d.join("no-esta.json")), Ajustes::default());
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn guardar_y_cargar_ida_y_vuelta_sin_restos() {
        let d = carpeta("ida");
        let f = d.join("sub").join("ajustes.json");
        let a = Ajustes { montador: "/m".into(), recientes: vec!["/a".into(), "/b".into()], tema: "oscuro".into(), zoom: 1.3, ..Ajustes::default() };
        guardar_en(&f, &a).unwrap();
        assert_eq!(cargar_de(&f), a);
        let restos: Vec<_> = fs::read_dir(f.parent().unwrap()).unwrap().flatten().map(|e| e.file_name()).collect();
        assert_eq!(restos, vec![std::ffi::OsString::from("ajustes.json")]);
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn campos_que_faltan_o_tema_raro_toman_el_de_por_defecto() {
        let d = carpeta("parcial");
        let f = d.join("ajustes.json");
        fs::write(&f, r#"{"tema": "morado", "recientes": ["/x"]}"#).unwrap();
        let a = cargar_de(&f);
        assert_eq!(a.tema, "sistema");
        assert_eq!(a.recientes, vec![PathBuf::from("/x")]);
        assert_eq!(a.montador, Ajustes::default().montador);
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn zoom_por_defecto_1_y_fuera_de_rango_o_roto_vuelve_a_1() {
        let d = carpeta("zoom");
        let f = d.join("ajustes.json");
        assert_eq!(Ajustes::default().zoom, 1.0);
        fs::write(&f, r#"{"tema": "claro"}"#).unwrap();
        assert_eq!(cargar_de(&f).zoom, 1.0);
        fs::write(&f, r#"{"zoom": 1.5}"#).unwrap();
        assert_eq!(cargar_de(&f).zoom, 1.5);
        for malo in ["0.1", "5", "-1", "0", r#""grande""#] {
            fs::write(&f, format!(r#"{{"zoom": {malo}, "tema": "oscuro"}}"#)).unwrap();
            let a = cargar_de(&f);
            // un valor roto no tira los demás ajustes: solo el zoom vuelve a 1.0 (o todo, si el tipo no cuadra)
            assert_eq!(a.zoom, 1.0, "{malo}");
        }
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn ajustes_de_claude_por_defecto_y_guardados() {
        let d = carpeta("claude");
        let f = d.join("ajustes.json");
        // un ajustes.json de antes (sin los campos de Claude): los de por defecto
        fs::write(&f, r#"{"tema": "claro"}"#).unwrap();
        let a = cargar_de(&f);
        assert_eq!(a.pasos_claude, 25);
        assert!(a.sesiones_claude.is_empty());
        assert!(a.claude.ends_with("claude"));
        fs::write(&f, r#"{"pasos_claude": 0}"#).unwrap();
        assert_eq!(cargar_de(&f).pasos_claude, 25);
        let mut a = Ajustes { claude: "/x/claude".into(), pasos_claude: 7, ..Ajustes::default() };
        a.sesiones_claude.insert("/v/montaje".into(), "u-1".into());
        guardar_en(&f, &a).unwrap();
        assert_eq!(cargar_de(&f), a);
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn calidad_por_defecto_y_guardada() {
        let d = carpeta("calidad");
        let f = d.join("ajustes.json");
        assert_eq!(Ajustes::default().calidad_previa, "normal");
        // un ajustes.json de antes: normal
        fs::write(&f, r#"{"tema": "claro"}"#).unwrap();
        assert_eq!(cargar_de(&f).calidad_previa, "normal");
        // un valor raro: normal, sin tirar los demás ajustes
        fs::write(&f, r#"{"calidad_previa": "ultra", "tema": "oscuro"}"#).unwrap();
        let a = cargar_de(&f);
        assert_eq!((a.calidad_previa.as_str(), a.tema.as_str()), ("normal", "oscuro"));
        let a = Ajustes { calidad_previa: "ligera".into(), ..Ajustes::default() };
        guardar_en(&f, &a).unwrap();
        assert_eq!(cargar_de(&f).calidad_previa, "ligera");
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn con_un_proyecto_de_prueba_no_se_anota_ni_se_escribe_nada() {
        let d = carpeta("banco");
        let f = d.join("ajustes.json");
        let de_arturo = r#"{"tema": "claro", "recientes": ["/de/verdad"]}"#;
        fs::write(&f, de_arturo).unwrap();
        assert!(cargar_sesion(&f, &[None, Some(OsStr::new("/la/copia/montaje"))]).solo_lectura);          // MONTADOR_PROYECTO sin banco
        let mut a = cargar_sesion(&f, &[Some(OsStr::new("banco=1&corrida=x")), None]);
        assert_eq!(a.recientes, vec![PathBuf::from("/de/verdad")]);
        anotar_reciente(&mut a, Path::new("/el/banco"));
        assert_eq!(a.recientes, vec![PathBuf::from("/de/verdad")]);
        a.tema = "oscuro".into();
        a.zoom = 1.5;
        a.sesiones_claude.insert("/el/banco".into(), "u".into());
        guardar_en(&f, &a).unwrap();
        assert_eq!(fs::read_to_string(&f).unwrap(), de_arturo);
        // sin fichero tampoco se crea
        let nuevo = d.join("sub").join("ajustes.json");
        guardar_en(&nuevo, &cargar_sesion(&nuevo, &[Some(OsStr::new("1"))])).unwrap();
        assert!(!nuevo.parent().unwrap().exists());
        // sin la variable (o vacía), como siempre
        for banco in [None, Some(OsStr::new(""))] {
            let mut a = cargar_sesion(&f, &[banco, None]);
            anotar_reciente(&mut a, Path::new("/otro"));
            guardar_en(&f, &a).unwrap();
            assert_eq!(cargar_de(&f).recientes[0], PathBuf::from("/otro"));
        }
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn limitar_y_pasar_el_zoom() {
        assert_eq!(limitar_zoom(0.1), 0.6);
        assert_eq!(limitar_zoom(9.0), 2.0);
        assert_eq!(limitar_zoom(f64::NAN), 1.0);
        assert_eq!(limitar_zoom(1.234), 1.23);
        assert_eq!(paso_zoom(1.0, 1), 1.1);
        assert_eq!(paso_zoom(1.1, 1), 1.2);
        assert_eq!(paso_zoom(1.0, -1), 0.9);
        assert_eq!(paso_zoom(2.0, 1), 2.0);
        assert_eq!(paso_zoom(0.6, -1), 0.6);
        assert_eq!(paso_zoom(1.7, 0), 1.0);
        let mut z = 1.0;
        for _ in 0..30 {
            z = paso_zoom(z, 1);
        }
        assert_eq!(z, 2.0);
    }
}
