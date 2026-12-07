//! Ajustes de la app en `~/.config/montador/ajustes.json`: la carpeta del montador, los proyectos recientes y el tema.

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
}

impl Default for Ajustes {
    fn default() -> Self {
        let casa = dirs::home_dir().unwrap_or_default();
        Ajustes { montador: casa.join("Vídeos").join("montador"), recientes: Vec::new(), tema: "sistema".into(), zoom: 1.0 }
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
    a
}

/// Guarda los ajustes de una vez: se escribe un fichero aparte y se renombra encima.
pub fn guardar(a: &Ajustes) -> io::Result<()> {
    guardar_en(&ruta(), a)
}

pub fn guardar_en(ruta: &Path, a: &Ajustes) -> io::Result<()> {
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
        let a = Ajustes { montador: "/m".into(), recientes: vec!["/a".into(), "/b".into()], tema: "oscuro".into(), zoom: 1.3 };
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
