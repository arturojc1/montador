//! Ajustes de la app en `~/.config/montador/ajustes.json`: la carpeta del montador, los proyectos recientes y el tema.

use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

/// Cuántos proyectos recientes se recuerdan.
pub const MAX_RECIENTES: usize = 10;
pub const TEMAS: [&str; 3] = ["sistema", "claro", "oscuro"];

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Ajustes {
    /// Carpeta del montador (la que tiene `bin/montador`).
    pub montador: PathBuf,
    /// Carpetas `montaje/` abiertas, la última arriba.
    pub recientes: Vec<PathBuf>,
    /// «sistema», «claro» u «oscuro».
    pub tema: String,
}

impl Default for Ajustes {
    fn default() -> Self {
        let casa = dirs::home_dir().unwrap_or_default();
        Ajustes { montador: casa.join("Vídeos").join("montador"), recientes: Vec::new(), tema: "sistema".into() }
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
        let a = Ajustes { montador: "/m".into(), recientes: vec!["/a".into(), "/b".into()], tema: "oscuro".into() };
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
}
