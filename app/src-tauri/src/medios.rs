//! Medios del proyecto abierto (proxies, hojas, audio y vistas) para la ventana del estudio.
//!
//! Los sirve un servidor HTTP mínimo, solo en 127.0.0.1, con puerto aleatorio y una clave en la URL
//! (`http://127.0.0.1:<puerto>/<clave>/proxies/…`): es el plan B, porque WebKitGTK no reproduce
//! `<video>` desde un protocolo propio (ver `app/README.md`).
//!
//! Mismas defensas que el servidor web del estudio: solo las cuatro carpetas generadas, nada de `..`,
//! rutas absolutas ni travesía codificada, y nunca los originales.

use std::fs::File;
use std::io::{self, BufRead, BufReader, Read, Seek, SeekFrom, Write};
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, RwLock};
use std::time::Duration;

/// Conexiones atendidas a la vez como mucho; las que pasan de aquí se cierran nada más aceptarlas.
pub const MAX_CONEXIONES: usize = 32;
const ESPERA_RED: Duration = Duration::from_secs(30);

/// Pide al motor la vista de una foto (`vista_foto`; con `true`, su miniatura `vista_mini`) y vuelve cuando ha
/// acabado, haya salido bien o no.
pub type PedirVista = Arc<dyn Fn(&str, bool) + Send + Sync>;

/// Carpetas que se sirven y la extensión que se admite en cada una.
/// En `audio/` van la copia ligera (`mp3`) y sus picos de onda (`picos`, binario).
const CARPETAS: [(&str, &[&str]); 6] = [
    ("proxies", &["mp4"]),
    ("proxies-240", &["mp4"]),
    ("corregidos", &["mp4", "jpg"]),
    ("hojas", &["jpg"]),
    ("audio", &["mp3", "picos"]),
    ("vistas", &["jpg"]),
];

/// Carpeta real (relativa al proyecto) de una carpeta de la URL: los proxies ligeros y las copias corregidas viven en
/// `.cache/`.
fn carpeta_real(carpeta: &str) -> &str {
    match carpeta {
        "proxies-240" => ".cache/proxies-240",
        "corregidos" => ".cache/corregidos",
        _ => carpeta,
    }
}

/// Por qué no se sirve una ruta. Las dos acaban en 404; `NoExiste` deja pedir una vista al motor.
#[derive(Debug, PartialEq, Eq)]
pub enum Rechazo {
    Prohibida,
    NoExiste,
}

/// Decodifica `%XX`. Una secuencia mal formada o un resultado que no es UTF-8 no se aceptan.
fn decodificar(ruta: &str) -> Option<String> {
    let b = ruta.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' {
            let hex = std::str::from_utf8(b.get(i + 1..i + 3)?).ok()?;
            out.push(u8::from_str_radix(hex, 16).ok()?);
            i += 3;
        } else {
            out.push(b[i]);
            i += 1;
        }
    }
    String::from_utf8(out).ok()
}

/// Ruta de la URL (`proxies/GX011137.mp4`, con `%XX`) → fichero dentro de `raiz`.
pub fn resolver(raiz: &Path, ruta: &str) -> Result<PathBuf, Rechazo> {
    let ruta = decodificar(ruta).ok_or(Rechazo::Prohibida)?;
    // `%` tras decodificar sería una doble codificación (`%252e`): no hay medios con ese nombre.
    if ruta.contains(['\\', '\0', '%']) {
        return Err(Rechazo::Prohibida);
    }
    let (carpeta, mut nombre) = ruta.split_once('/').ok_or(Rechazo::Prohibida)?;
    // Las miniaturas de las fotos viven en `vistas/mini/`, la única subcarpeta que se sirve.
    let sub = match nombre.strip_prefix("mini/") {
        Some(resto) if carpeta == "vistas" => {
            nombre = resto;
            "mini"
        }
        _ => "",
    };
    let exts = CARPETAS.iter().find(|(c, _)| *c == carpeta).ok_or(Rechazo::Prohibida)?.1;
    let (base, e) = nombre.rsplit_once('.').ok_or(Rechazo::Prohibida)?;
    if nombre.contains('/') || nombre.starts_with('.') || base.is_empty() || !exts.iter().any(|x| e.eq_ignore_ascii_case(x)) {
        return Err(Rechazo::Prohibida);
    }
    let raiz = raiz.canonicalize().map_err(|_| Rechazo::NoExiste)?;
    let real = carpeta_real(carpeta);
    let fichero = raiz.join(real).join(sub).join(nombre);
    if fichero.symlink_metadata().is_err() {
        return Err(Rechazo::NoExiste);
    }
    // El resultado canónico (con enlaces resueltos) tiene que quedar dentro de su propia carpeta del proyecto.
    let canon = fichero.canonicalize().map_err(|_| Rechazo::Prohibida)?;
    if !canon.starts_with(raiz.join(real)) || !canon.is_file() {
        return Err(Rechazo::Prohibida);
    }
    Ok(canon)
}

/// `vistas/<fid>.jpg` o `vistas/mini/<fid>.jpg` (con `%XX`) → `(fid, es_miniatura)`; cualquier otra ruta, `None`.
fn fid_de_vista(ruta: &str) -> Option<(String, bool)> {
    let ruta = decodificar(ruta)?;
    let nombre = ruta.strip_prefix("vistas/")?;
    let (mini, nombre) = match nombre.strip_prefix("mini/") {
        Some(resto) => (true, resto),
        None => (false, nombre),
    };
    let (fid, ext) = nombre.rsplit_once('.')?;
    (ext.eq_ignore_ascii_case("jpg") && !fid.is_empty()).then(|| (fid.to_string(), mini))
}

/// Cabecera `Range` → bytes `(desde, hasta)` inclusivos. `Ok(None)`: servir entero (sin cabecera, o una
/// que no se entiende o pide varios trozos, que se ignora como permite HTTP). `Err(())`: 416.
pub fn rango(cabecera: Option<&str>, tam: u64) -> Result<Option<(u64, u64)>, ()> {
    let Some(espec) = cabecera.and_then(|c| c.trim().strip_prefix("bytes=")) else {
        return Ok(None);
    };
    let Some((a, b)) = espec.trim().split_once('-') else {
        return Ok(None);
    };
    let num = |s: &str| if s.is_empty() || !s.bytes().all(|c| c.is_ascii_digit()) { None } else { s.parse::<u64>().ok() };
    match (a.trim(), b.trim()) {
        ("", n) => match num(n) {
            None => Ok(None),
            Some(0) => Err(()),
            Some(_) if tam == 0 => Err(()),
            Some(n) => Ok(Some((tam.saturating_sub(n), tam - 1))),
        },
        (a, "") => match num(a) {
            None => Ok(None),
            Some(a) if a >= tam => Err(()),
            Some(a) => Ok(Some((a, tam - 1))),
        },
        (a, b) => match (num(a), num(b)) {
            (Some(a), Some(b)) if a <= b => if a >= tam { Err(()) } else { Ok(Some((a, b.min(tam - 1)))) },
            _ => Ok(None),
        },
    }
}

/// La carpeta `montaje/` del proyecto abierto; `None` mientras no hay ninguno.
pub struct Proyecto(RwLock<Option<PathBuf>>);

impl Proyecto {
    pub fn new(raiz: Option<PathBuf>) -> Self {
        Proyecto(RwLock::new(raiz))
    }

    pub fn raiz(&self) -> Option<PathBuf> {
        self.0.read().map(|r| r.clone()).unwrap_or(None)
    }

    /// Cambia la carpeta que se sirve (al abrir otro proyecto).
    pub fn fijar(&self, raiz: Option<PathBuf>) {
        if let Ok(mut r) = self.0.write() {
            *r = raiz;
        }
    }
}

/// El servidor de medios en marcha: `base` es lo que la página recibe en `window.__MONTADOR_MEDIOS__`.
pub struct Servidor {
    pub base: String,
}

/// Resta una conexión del contador al acabar su hilo, pase lo que pase.
struct Plaza(Arc<AtomicUsize>);

impl Drop for Plaza {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Ordering::SeqCst);
    }
}

/// Abre el servidor en 127.0.0.1 con un puerto que elige el sistema y una clave aleatoria de 128 bits.
/// Si falta una vista (`vistas/<fid>.jpg`), se la pide a `pedir_vista` antes de contestar.
pub fn arrancar(proyecto: Arc<Proyecto>, pedir_vista: PedirVista) -> io::Result<Servidor> {
    let oyente = TcpListener::bind(("127.0.0.1", 0))?;
    let puerto = oyente.local_addr()?.port();
    let mut azar = [0u8; 16];
    getrandom::fill(&mut azar).map_err(|e| io::Error::other(e.to_string()))?;
    let clave: String = azar.iter().map(|b| format!("{b:02x}")).collect();
    let base = format!("http://127.0.0.1:{puerto}/{clave}/");
    let anfitrion = format!("127.0.0.1:{puerto}");
    std::thread::Builder::new().name("medios".into()).spawn(move || {
        let abiertas = Arc::new(AtomicUsize::new(0));
        for conexion in oyente.incoming() {
            let conexion = match conexion {
                Ok(c) => c,
                // Sin descriptores libres, p. ej.: esperar un poco en vez de dar vueltas en vacío.
                Err(_) => {
                    std::thread::sleep(Duration::from_millis(50));
                    continue;
                }
            };
            if abiertas.fetch_add(1, Ordering::SeqCst) >= MAX_CONEXIONES {
                abiertas.fetch_sub(1, Ordering::SeqCst);
                drop(conexion);
                continue;
            }
            let plaza = Plaza(abiertas.clone());
            let (proyecto, clave, anfitrion, pedir_vista) =
                (proyecto.clone(), clave.clone(), anfitrion.clone(), pedir_vista.clone());
            let lanzado = std::thread::Builder::new().name("medios-conexion".into()).spawn(move || {
                let _plaza = plaza;
                let _ = atender(conexion, &proyecto, &clave, &anfitrion, &pedir_vista);
            });
            if lanzado.is_err() {
                std::thread::sleep(Duration::from_millis(50));
            }
        }
    })?;
    Ok(Servidor { base })
}

/// Una conexión, con varias peticiones seguidas si el cliente la mantiene abierta.
fn atender(conexion: TcpStream, proyecto: &Proyecto, clave: &str, anfitrion: &str, pedir_vista: &PedirVista) -> io::Result<()> {
    conexion.set_read_timeout(Some(ESPERA_RED))?;
    conexion.set_write_timeout(Some(ESPERA_RED))?;
    let mut salida = conexion.try_clone()?;
    let mut entrada = BufReader::new(conexion);
    loop {
        let Some(peticion) = leer_peticion(&mut entrada)? else { return Ok(()) };
        let seguir = !peticion.cerrar;
        responder(&mut salida, &peticion, proyecto, clave, anfitrion, pedir_vista)?;
        salida.flush()?;
        if !seguir {
            return Ok(());
        }
    }
}

struct Peticion {
    metodo: String,
    ruta: String,
    host: Option<String>,
    range: Option<String>,
    cerrar: bool,
}

/// Lee la cabecera de una petición (sin cuerpo: solo hay GET, HEAD y OPTIONS). `None` si se cerró.
fn leer_peticion(entrada: &mut BufReader<TcpStream>) -> io::Result<Option<Peticion>> {
    let mut linea = String::new();
    let mut leido = 0;
    let mut siguiente = |linea: &mut String| -> io::Result<usize> {
        linea.clear();
        let n = entrada.by_ref().take(8192).read_line(linea)?;
        leido += n;
        if leido > 16384 {
            return Err(io::Error::other("cabecera demasiado larga"));
        }
        Ok(n)
    };
    if siguiente(&mut linea)? == 0 {
        return Ok(None);
    }
    let mut partes = linea.split_whitespace();
    let (Some(metodo), Some(ruta), Some(version)) = (partes.next(), partes.next(), partes.next()) else {
        return Err(io::Error::other("petición mal formada"));
    };
    let mut p = Peticion {
        metodo: metodo.to_string(),
        ruta: ruta.to_string(),
        host: None,
        range: None,
        cerrar: version != "HTTP/1.1",
    };
    loop {
        if siguiente(&mut linea)? == 0 {
            return Ok(None);
        }
        let l = linea.trim_end();
        if l.is_empty() {
            return Ok(Some(p));
        }
        let Some((nombre, valor)) = l.split_once(':') else { continue };
        let valor = valor.trim().to_string();
        match nombre.trim().to_ascii_lowercase().as_str() {
            "host" => p.host = Some(valor),
            "range" => p.range = Some(valor),
            "connection" => p.cerrar |= valor.eq_ignore_ascii_case("close"),
            _ => {}
        }
    }
}

fn tipo(fichero: &Path) -> &'static str {
    match fichero.extension().and_then(|e| e.to_str()).map(str::to_ascii_lowercase).as_deref() {
        Some("mp4") => "video/mp4",
        Some("mp3") => "audio/mpeg",
        Some("picos") => "application/octet-stream",
        _ => "image/jpeg",
    }
}

/// Escribe la línea de estado y las cabeceras comunes; `extra` ya trae su `\r\n` por línea.
fn cabecera(salida: &mut impl Write, estado: &str, largo: u64, extra: &str) -> io::Result<()> {
    write!(
        salida,
        "HTTP/1.1 {estado}\r\nContent-Length: {largo}\r\nCache-Control: no-store\r\n\
         Access-Control-Allow-Origin: *\r\nAccess-Control-Expose-Headers: Content-Range, Accept-Ranges\r\n{extra}\r\n"
    )
}

fn responder(
    salida: &mut impl Write,
    p: &Peticion,
    proyecto: &Proyecto,
    clave: &str,
    anfitrion: &str,
    pedir_vista: &PedirVista,
) -> io::Result<()> {
    // Host distinto: otra web que apunta su nombre a 127.0.0.1 (rebinding de DNS).
    if p.host.as_deref() != Some(anfitrion) {
        return cabecera(salida, "403 Forbidden", 0, "");
    }
    let ruta = p.ruta.split(['?', '#']).next().unwrap_or("");
    let Some(ruta) = ruta.strip_prefix('/').and_then(|r| r.strip_prefix(clave)).and_then(|r| r.strip_prefix('/')) else {
        return cabecera(salida, "404 Not Found", 0, "");
    };
    match p.metodo.as_str() {
        "GET" | "HEAD" => {}
        // Un `fetch` con `Range` desde la página puede pedir permiso CORS antes.
        "OPTIONS" => {
            return cabecera(
                salida,
                "204 No Content",
                0,
                "Access-Control-Allow-Methods: GET, HEAD\r\nAccess-Control-Allow-Headers: Range\r\n",
            )
        }
        _ => return cabecera(salida, "405 Method Not Allowed", 0, "Allow: GET, HEAD, OPTIONS\r\n"),
    }
    let Some(raiz) = proyecto.raiz() else {
        return cabecera(salida, "404 Not Found", 0, "");
    };
    let fichero = match resolver(&raiz, ruta) {
        Ok(f) => f,
        // Falta la vista de una foto: la hace el motor (`vista_foto`) y se vuelve a mirar.
        Err(Rechazo::NoExiste) => match fid_de_vista(ruta) {
            Some((fid, mini)) => {
                pedir_vista(&fid, mini);
                match resolver(&raiz, ruta) {
                    Ok(f) => f,
                    Err(_) => return cabecera(salida, "404 Not Found", 0, ""),
                }
            }
            None => return cabecera(salida, "404 Not Found", 0, ""),
        },
        Err(Rechazo::Prohibida) => return cabecera(salida, "404 Not Found", 0, ""),
    };
    let Ok(mut f) = File::open(&fichero) else {
        return cabecera(salida, "404 Not Found", 0, "");
    };
    let tam = f.metadata()?.len();
    let tipo = tipo(&fichero);
    let (estado, desde, largo, extra) = match rango(p.range.as_deref(), tam) {
        Err(()) => {
            return cabecera(
                salida,
                "416 Range Not Satisfiable",
                0,
                &format!("Accept-Ranges: bytes\r\nContent-Range: bytes */{tam}\r\n"),
            )
        }
        Ok(None) => ("200 OK", 0, tam, String::new()),
        Ok(Some((a, b))) => ("206 Partial Content", a, b - a + 1, format!("Content-Range: bytes {a}-{b}/{tam}\r\n")),
    };
    cabecera(salida, estado, largo, &format!("Content-Type: {tipo}\r\nAccept-Ranges: bytes\r\n{extra}"))?;
    if p.metodo == "GET" {
        f.seek(SeekFrom::Start(desde))?;
        let enviado = io::copy(&mut f.take(largo), salida)?;
        if enviado != largo {
            // El fichero encogió mientras se enviaba: cortar la conexión para no mentir en Content-Length.
            return Err(io::Error::other("fichero truncado"));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::io::{Read, Write};
    use std::net::TcpStream;

    /// Raíz temporal con la forma de un proyecto real, con espacio y apóstrofo en el nombre.
    fn raiz_de_prueba(nombre: &str) -> PathBuf {
        let base = std::env::temp_dir().join(format!("montador-medios-{}-{}", std::process::id(), nombre));
        let _ = fs::remove_dir_all(&base);
        let raiz = base.join("Picos de Europa 26'").join("montaje");
        for carpeta in ["proxies", "hojas", "audio", "vistas"] {
            fs::create_dir_all(raiz.join(carpeta)).unwrap();
        }
        fs::create_dir_all(base.join("Picos de Europa 26'").join("Videos")).unwrap();
        fs::write(raiz.join("proxies/GX011137.mp4"), b"mp4").unwrap();
        fs::write(raiz.join("proxies/x.jpg"), b"jpg").unwrap();
        fs::create_dir_all(raiz.join(".cache/proxies-240")).unwrap();
        fs::write(raiz.join(".cache/proxies-240/GX011137.mp4"), b"lig").unwrap();
        fs::write(raiz.join("hojas/fotos_01.jpg"), b"jpg").unwrap();
        fs::write(raiz.join("audio/Moncrieff - Stubborn (Official Video).mp3"), b"mp3").unwrap();
        fs::write(raiz.join("audio/Moncrieff - Stubborn (Official Video).picos"), b"PICOS1").unwrap();
        fs::write(raiz.join("catalogo.json"), b"{}").unwrap();
        fs::write(base.join("Picos de Europa 26'").join("catalogo.json"), b"{}").unwrap();
        fs::write(base.join("Picos de Europa 26'").join("Videos/GX011137.MP4"), b"orig").unwrap();
        fs::write(raiz.join("Videos_GX011137.MP4"), b"orig").unwrap();
        raiz
    }

    #[test]
    fn sirve_los_proxies_ligeros_de_cache() {
        let raiz = raiz_de_prueba("ligeros");
        let canon = raiz.canonicalize().unwrap();
        assert_eq!(resolver(&raiz, "proxies-240/GX011137.mp4"), Ok(canon.join(".cache/proxies-240/GX011137.mp4")));
        assert_eq!(resolver(&raiz, "proxies-240/otro.mp4"), Err(Rechazo::NoExiste));
        // las copias corregidas (vídeo y foto), igual
        fs::create_dir_all(raiz.join(".cache/corregidos")).unwrap();
        fs::write(raiz.join(".cache/corregidos/ab12.mp4"), b"cor").unwrap();
        assert_eq!(resolver(&raiz, "corregidos/ab12.mp4"), Ok(canon.join(".cache/corregidos/ab12.mp4")));
        assert_eq!(resolver(&raiz, "corregidos/ab12.jpg"), Err(Rechazo::NoExiste));
        assert_eq!(resolver(&raiz, "corregidos/ab12.json"), Err(Rechazo::Prohibida));
        assert_eq!(resolver(&raiz, ".cache/proxies-240/GX011137.mp4"), Err(Rechazo::Prohibida));
    }

    #[test]
    fn resolver_acepta_las_cuatro_carpetas() {
        let raiz = raiz_de_prueba("acepta");
        let canon = raiz.canonicalize().unwrap();
        assert_eq!(resolver(&raiz, "proxies/GX011137.mp4"), Ok(canon.join("proxies/GX011137.mp4")));
        assert_eq!(resolver(&raiz, "hojas/fotos_01.jpg"), Ok(canon.join("hojas/fotos_01.jpg")));
        assert_eq!(
            resolver(&raiz, "audio/Moncrieff%20-%20Stubborn%20(Official%20Video).mp3"),
            Ok(canon.join("audio/Moncrieff - Stubborn (Official Video).mp3"))
        );
    }

    #[test]
    fn resolver_rechaza_travesias_y_lo_que_no_es_medio() {
        let raiz = raiz_de_prueba("rechaza");
        for ruta in [
            "../catalogo.json",
            "%2e%2e/x",
            "%2E%2E/catalogo.json",
            "proxies/%2e%2e/catalogo.json",
            "proxies%2f..%2fcatalogo.json",
            "%252e%252e/catalogo.json",
            "/etc/passwd",
            "%2fetc/passwd",
            "proxies/../catalogo.json",
            "proxies\\..\\catalogo.json",
            "proxies/GX011137.mp4%00.jpg",
            "catalogo.json",
            "proxies/x.jpg",
            "Videos/GX011137.MP4",
            "../Videos/GX011137.MP4",
            "proxies/",
            "proxies/.mp4",
            "proxies/sub/GX011137.mp4",
            "",
        ] {
            assert_eq!(resolver(&raiz, ruta), Err(Rechazo::Prohibida), "debería rechazar {ruta:?}");
        }
    }

    #[test]
    fn resolver_distingue_lo_que_falta() {
        let raiz = raiz_de_prueba("falta");
        assert_eq!(resolver(&raiz, "vistas/GX011137.jpg"), Err(Rechazo::NoExiste));
        assert_eq!(resolver(&raiz, "proxies/GX099999.mp4"), Err(Rechazo::NoExiste));
    }

    #[cfg(unix)]
    #[test]
    fn resolver_no_sigue_enlaces_que_salen_de_la_raiz() {
        let raiz = raiz_de_prueba("enlace");
        let fuera = raiz.parent().unwrap().join("Videos/GX011137.MP4");
        std::os::unix::fs::symlink(&fuera, raiz.join("proxies/fuera.mp4")).unwrap();
        assert_eq!(resolver(&raiz, "proxies/fuera.mp4"), Err(Rechazo::Prohibida));
    }

    #[cfg(unix)]
    #[test]
    fn resolver_exige_que_el_fichero_quede_en_su_carpeta() {
        let raiz = raiz_de_prueba("carpeta");
        let canon = raiz.canonicalize().unwrap();
        // Dentro del proyecto pero en otra carpeta (y en una que no se sirve): no.
        std::os::unix::fs::symlink("../audio/Moncrieff - Stubborn (Official Video).mp3", raiz.join("proxies/audio.mp4")).unwrap();
        std::os::unix::fs::symlink("../catalogo.json", raiz.join("hojas/catalogo.jpg")).unwrap();
        assert_eq!(resolver(&raiz, "proxies/audio.mp4"), Err(Rechazo::Prohibida));
        assert_eq!(resolver(&raiz, "hojas/catalogo.jpg"), Err(Rechazo::Prohibida));
        // Un enlace a otro fichero de la misma carpeta sí.
        std::os::unix::fs::symlink("GX011137.mp4", raiz.join("proxies/alias.mp4")).unwrap();
        assert_eq!(resolver(&raiz, "proxies/alias.mp4"), Ok(canon.join("proxies/GX011137.mp4")));
    }

    #[test]
    fn fid_de_vista_solo_para_vistas_jpg() {
        assert_eq!(fid_de_vista("vistas/F12.jpg"), Some(("F12".to_string(), false)));
        assert_eq!(fid_de_vista("vistas/F%2012.JPG"), Some(("F 12".to_string(), false)));
        assert_eq!(fid_de_vista("vistas/mini/F12.jpg"), Some(("F12".to_string(), true)));
        assert_eq!(fid_de_vista("hojas/F12.jpg"), None);
        assert_eq!(fid_de_vista("vistas/F12.png"), None);
        assert_eq!(fid_de_vista("vistas/.jpg"), None);
    }

    #[test]
    fn rango_entiende_las_tres_formas() {
        assert_eq!(rango(Some("bytes=0-99"), 1000), Ok(Some((0, 99))));
        assert_eq!(rango(Some("bytes=900-"), 1000), Ok(Some((900, 999))));
        assert_eq!(rango(Some("bytes=-100"), 1000), Ok(Some((900, 999))));
        assert_eq!(rango(Some("bytes=0-5000"), 1000), Ok(Some((0, 999))));
        assert_eq!(rango(Some("bytes=-5000"), 1000), Ok(Some((0, 999))));
    }

    #[test]
    fn rango_insatisfacible_es_416() {
        assert_eq!(rango(Some("bytes=2000-"), 1000), Err(()));
        assert_eq!(rango(Some("bytes=1000-1001"), 1000), Err(()));
        assert_eq!(rango(Some("bytes=-0"), 1000), Err(()));
        assert_eq!(rango(Some("bytes=0-"), 0), Err(()));
    }

    #[test]
    fn rango_ausente_o_ilegible_sirve_entero() {
        assert_eq!(rango(None, 1000), Ok(None));
        assert_eq!(rango(Some("bytes=5-2"), 1000), Ok(None));
        assert_eq!(rango(Some("bytes=0-1,5-6"), 1000), Ok(None));
        assert_eq!(rango(Some("items=0-1"), 1000), Ok(None));
        assert_eq!(rango(Some("bytes=a-b"), 1000), Ok(None));
    }

    /// Manda `peticion` tal cual y devuelve la respuesta entera (la conexión se cierra al acabar).
    fn pedir(base: &str, peticion: &str) -> String {
        let anfitrion = base.trim_start_matches("http://").split('/').next().unwrap();
        let mut c = TcpStream::connect(anfitrion).unwrap();
        c.write_all(peticion.as_bytes()).unwrap();
        let mut r = String::new();
        c.read_to_string(&mut r).unwrap();
        r
    }

    fn servidor(nombre: &str) -> (String, String, String) {
        servidor_con(raiz_de_prueba(nombre), Arc::new(|_: &str, _: bool| {}))
    }

    fn servidor_con(raiz: PathBuf, pedir_vista: PedirVista) -> (String, String, String) {
        let s = arrancar(Arc::new(Proyecto::new(Some(raiz))), pedir_vista).unwrap();
        let sin_esquema = s.base.trim_start_matches("http://");
        let (anfitrion, clave) = sin_esquema.trim_end_matches('/').split_once('/').unwrap();
        (s.base.clone(), anfitrion.to_string(), clave.to_string())
    }

    fn get(base: &str, anfitrion: &str, ruta: &str, extra: &str) -> String {
        pedir(base, &format!("GET {ruta} HTTP/1.1\r\nHost: {anfitrion}\r\n{extra}Connection: close\r\n\r\n"))
    }

    #[test]
    fn servidor_solo_en_127_con_clave_larga() {
        let (base, anfitrion, clave) = servidor("base");
        assert!(base.starts_with("http://127.0.0.1:") && base.ends_with('/'));
        assert!(anfitrion.starts_with("127.0.0.1:"));
        assert_eq!(clave.len(), 32);
        let (_, _, otra) = servidor("base2");
        assert_ne!(clave, otra);
    }

    #[test]
    fn servidor_entero_parcial_y_416() {
        let (base, a, k) = servidor("rangos");
        let r = get(&base, &a, &format!("/{k}/proxies/GX011137.mp4"), "");
        assert!(r.starts_with("HTTP/1.1 200 OK\r\n"), "{r}");
        assert!(r.contains("Accept-Ranges: bytes\r\n") && r.contains("Content-Type: video/mp4\r\n"), "{r}");
        assert!(r.ends_with("\r\n\r\nmp4"), "{r}");
        let r = get(&base, &a, &format!("/{k}/proxies/GX011137.mp4"), "Range: bytes=1-\r\n");
        assert!(r.starts_with("HTTP/1.1 206 Partial Content\r\n"), "{r}");
        assert!(r.contains("Content-Range: bytes 1-2/3\r\n") && r.contains("Content-Length: 2\r\n"), "{r}");
        assert!(r.ends_with("\r\n\r\np4"), "{r}");
        let r = get(&base, &a, &format!("/{k}/proxies/GX011137.mp4"), "Range: bytes=10-\r\n");
        assert!(r.starts_with("HTTP/1.1 416 ") && r.contains("Content-Range: bytes */3\r\n"), "{r}");
        let r = get(&base, &a, &format!("/{k}/audio/Moncrieff%20-%20Stubborn%20(Official%20Video).mp3"), "");
        assert!(r.starts_with("HTTP/1.1 200 OK\r\n") && r.contains("Content-Type: audio/mpeg\r\n"), "{r}");
        let r = get(&base, &a, &format!("/{k}/audio/Moncrieff%20-%20Stubborn%20(Official%20Video).picos"), "");
        assert!(r.starts_with("HTTP/1.1 200 OK\r\n") && r.contains("Content-Type: application/octet-stream\r\n"), "{r}");
        assert!(r.ends_with("\r\n\r\nPICOS1"), "{r}");
        // los picos solo se sirven desde audio/
        let r = get(&base, &a, &format!("/{k}/hojas/x.picos"), "");
        assert!(r.starts_with("HTTP/1.1 404 "), "{r}");
    }

    #[test]
    fn servidor_rechaza_sin_clave_otro_host_y_travesias() {
        let (base, a, k) = servidor("rechazos");
        let estado = |r: String| r.lines().next().unwrap_or("").to_string();
        assert_eq!(estado(get(&base, &a, "/proxies/GX011137.mp4", "")), "HTTP/1.1 404 Not Found");
        assert_eq!(estado(get(&base, &a, "/0123456789abcdef0123456789abcdef/proxies/GX011137.mp4", "")), "HTTP/1.1 404 Not Found");
        assert_eq!(estado(get(&base, "malo.example:80", &format!("/{k}/proxies/GX011137.mp4"), "")), "HTTP/1.1 403 Forbidden");
        for ruta in ["../catalogo.json", "%2e%2e/catalogo.json", "catalogo.json", "proxies/x.jpg", "vistas/NOEXISTE.jpg"] {
            let r = get(&base, &a, &format!("/{k}/{ruta}"), "");
            assert!(r.starts_with("HTTP/1.1 404 Not Found\r\n") && r.ends_with("\r\n\r\n"), "{ruta}: {r}");
        }
        let r = pedir(&base, &format!("POST /{k}/proxies/GX011137.mp4 HTTP/1.1\r\nHost: {a}\r\nConnection: close\r\n\r\n"));
        assert!(r.starts_with("HTTP/1.1 405 "), "{r}");
    }

    #[test]
    fn servidor_head_sin_cuerpo_y_conexion_reutilizada() {
        let (base, a, k) = servidor("vivo");
        let r = pedir(
            &base,
            &format!(
                "HEAD /{k}/hojas/fotos_01.jpg HTTP/1.1\r\nHost: {a}\r\n\r\n\
                 GET /{k}/proxies/GX011137.mp4 HTTP/1.1\r\nHost: {a}\r\nRange: bytes=0-0\r\nConnection: close\r\n\r\n"
            ),
        );
        let (primera, segunda) = r.split_at(r.find("HTTP/1.1 206").expect("segunda respuesta"));
        assert!(primera.starts_with("HTTP/1.1 200 OK\r\n") && primera.contains("Content-Length: 3\r\n"), "{primera}");
        assert!(primera.ends_with("\r\n\r\n"), "HEAD no lleva cuerpo: {primera}");
        assert!(segunda.ends_with("\r\n\r\nm"), "{segunda}");
    }

    #[test]
    fn servidor_pide_la_vista_que_falta_y_la_sirve() {
        let raiz = raiz_de_prueba("vistas");
        let pedidas = Arc::new(std::sync::Mutex::new(Vec::<String>::new()));
        let (r, p) = (raiz.clone(), pedidas.clone());
        let pedir: PedirVista = Arc::new(move |fid: &str, mini: bool| {
            p.lock().unwrap().push(format!("{fid}{}", if mini { " mini" } else { "" }));
            if fid == "F1" && mini {
                fs::create_dir_all(r.join("vistas/mini")).unwrap();
                fs::write(r.join("vistas/mini/F1.jpg"), b"mini").unwrap();
            } else if fid == "F1" {
                fs::write(r.join("vistas/F1.jpg"), b"vista").unwrap();
            }
        });
        let (base, a, k) = servidor_con(raiz, pedir);
        let r = get(&base, &a, &format!("/{k}/vistas/F1.jpg"), "");
        assert!(r.starts_with("HTTP/1.1 200 OK\r\n") && r.ends_with("\r\n\r\nvista"), "{r}");
        // La miniatura, en su subcarpeta.
        let r = get(&base, &a, &format!("/{k}/vistas/mini/F1.jpg"), "");
        assert!(r.starts_with("HTTP/1.1 200 OK\r\n") && r.ends_with("\r\n\r\nmini"), "{r}");
        // Ya existe: no se vuelve a pedir.
        let r = get(&base, &a, &format!("/{k}/vistas/F1.jpg"), "");
        assert!(r.starts_with("HTTP/1.1 200 OK\r\n"), "{r}");
        // El motor no la hace (no es una foto): 404.
        let r = get(&base, &a, &format!("/{k}/vistas/NADA.jpg"), "");
        assert!(r.starts_with("HTTP/1.1 404 Not Found\r\n"), "{r}");
        // Lo que falta fuera de vistas/ o lo prohibido no llega al motor.
        for ruta in ["proxies/NOEXISTE.mp4", "vistas/..%2fcatalogo.jpg", "hojas/F2.jpg", "vistas/mini/..%2fF1.jpg", "hojas/mini/F1.jpg", "vistas/mini/mini/F1.jpg"] {
            let r = get(&base, &a, &format!("/{k}/{ruta}"), "");
            assert!(r.starts_with("HTTP/1.1 404 Not Found\r\n"), "{ruta}: {r}");
        }
        assert_eq!(*pedidas.lock().unwrap(), ["F1", "F1 mini", "NADA"]);
    }

    #[test]
    fn servidor_cierra_las_conexiones_de_mas() {
        let (base, a, k) = servidor("muchas");
        // Conexiones abiertas que no piden nada: ocupan todas las plazas.
        let ocupadas: Vec<TcpStream> = (0..MAX_CONEXIONES).map(|_| TcpStream::connect(&a).unwrap()).collect();
        std::thread::sleep(Duration::from_millis(200));
        let mut c = TcpStream::connect(&a).unwrap();
        let _ = c.write_all(format!("GET /{k}/proxies/GX011137.mp4 HTTP/1.1\r\nHost: {a}\r\n\r\n").as_bytes());
        let mut r = String::new();
        // Se cierra sin respuesta: EOF, o un reset porque la petición quedó sin leer.
        match c.read_to_string(&mut r) {
            Ok(_) => assert_eq!(r, "", "la conexión de más no debe recibir respuesta"),
            Err(e) => assert_eq!(e.kind(), io::ErrorKind::ConnectionReset, "{e}"),
        }
        drop(ocupadas);
        std::thread::sleep(Duration::from_millis(200));
        let r = get(&base, &a, &format!("/{k}/proxies/GX011137.mp4"), "");
        assert!(r.starts_with("HTTP/1.1 200 OK\r\n"), "al liberarse vuelve a atender: {r}");
    }
}
