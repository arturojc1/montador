//! La ventana del estudio solo navega por las páginas de la app: la clave de los medios que se inyecta en
//! `window.__MONTADOR_MEDIOS__` no debe llegar nunca a una página de fuera.

use tauri::Url;

/// `tauri://localhost` (y `http(s)://tauri.localhost`, su forma en Windows) o, en desarrollo, el origen del
/// servidor de `cargo tauri dev`.
pub fn permitida(url: &Url, desarrollo: Option<&Url>) -> bool {
    match (url.scheme(), url.host_str()) {
        ("tauri", Some("localhost")) => true,
        ("http" | "https", Some("tauri.localhost")) => true,
        _ => desarrollo.is_some_and(|d| url.origin() == d.origin()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn u(s: &str) -> Url {
        Url::parse(s).unwrap()
    }

    #[test]
    fn solo_las_paginas_de_la_app() {
        assert!(permitida(&u("tauri://localhost/index.html"), None));
        assert!(permitida(&u("tauri://localhost/"), None));
        assert!(permitida(&u("http://tauri.localhost/index.html"), None));
        for fuera in [
            "https://example.com/",
            "http://127.0.0.1:1430/",
            "http://127.0.0.1:45678/clave/proxies/a.mp4",
            "tauri://otro/",
            "file:///etc/passwd",
            "about:blank",
            "javascript:alert(1)",
        ] {
            assert!(!permitida(&u(fuera), None), "{fuera}");
        }
    }

    #[test]
    fn en_desarrollo_tambien_el_servidor_de_desarrollo() {
        let dev = u("http://127.0.0.1:1430");
        assert!(permitida(&u("http://127.0.0.1:1430/index.html"), Some(&dev)));
        assert!(permitida(&u("tauri://localhost/"), Some(&dev)));
        assert!(!permitida(&u("http://127.0.0.1:1431/"), Some(&dev)));
        assert!(!permitida(&u("http://localhost:1430/"), Some(&dev)));
        assert!(!permitida(&u("https://127.0.0.1:1430/"), Some(&dev)));
    }
}
