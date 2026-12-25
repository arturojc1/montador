//! El puente con el motor del proyecto abierto. El motor se arranca con la primera llamada (las que llegan
//! mientras, esperan) y se vuelve a arrancar tras `cambiar` (abrir otro proyecto, otra carpeta del montador o
//! Recargar), también si el arranque anterior falló.
//!
//! Cada `cambiar` sube la generación, y la página manda con cada llamada la que leyó al cargar: una página que se
//! ha quedado atrás (la del proyecto anterior, hasta que se recarga) no puede llegar al motor nuevo.

use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use serde_json::{json, Value};

use crate::motor::Motor;
use crate::proyecto::Escrituras;

/// Lo que recibe una llamada de una página de otra generación.
pub const PROYECTO_CAMBIADO: &str = "el proyecto ha cambiado: recarga";
/// Operaciones del motor que escriben en el proyecto: lo que cambie mientras no es «de fuera».
pub const OPS_QUE_ESCRIBEN: [&str; 8] = ["guardar", "guardar_fotos", "frase", "tramo", "ajustar", "editar", "deshacer", "rehacer"];

pub enum Cambio {
    Proyecto(PathBuf),
    Montador(PathBuf),
    Recargar,
}

pub struct Puente {
    montador: Mutex<PathBuf>,
    proyecto: Mutex<Option<PathBuf>>,
    /// Solo cambia con el cerrojo de `motor` cogido: quien lo coge después ve la nueva.
    generacion: AtomicU64,
    motor: tokio::sync::Mutex<Option<Result<Arc<Motor>, String>>>,
    pub escrituras: Escrituras,
    /// Lo que se hace antes de cambiar de proyecto o de montador y al cerrar (parar el encargo a Claude).
    al_cambiar: Mutex<Vec<Box<dyn Fn() + Send + Sync>>>,
}

/// Cuenta una escritura de la app mientras vive (también si la llamada acaba antes de tiempo).
pub struct Propia<'a>(&'a Escrituras);

impl<'a> Propia<'a> {
    pub fn new(e: &'a Escrituras) -> Self {
        e.empezar();
        Propia(e)
    }
}

impl Drop for Propia<'_> {
    fn drop(&mut self) {
        self.0.acabar();
    }
}

impl Puente {
    pub fn new(montador: PathBuf) -> Self {
        Puente {
            montador: Mutex::new(montador),
            proyecto: Mutex::new(None),
            generacion: AtomicU64::new(1),
            motor: Default::default(),
            escrituras: Escrituras::default(),
            al_cambiar: Mutex::new(Vec::new()),
        }
    }

    /// `f` se llama (y se espera) antes de cambiar de proyecto o de montador y al cerrar.
    pub fn al_cambiar(&self, f: Box<dyn Fn() + Send + Sync>) {
        self.al_cambiar.lock().unwrap().push(f);
    }

    fn avisar_cambio(&self) {
        for f in self.al_cambiar.lock().unwrap().iter() {
            f();
        }
    }

    pub fn proyecto(&self) -> Option<PathBuf> {
        self.proyecto.lock().unwrap().clone()
    }

    pub fn montador(&self) -> PathBuf {
        self.montador.lock().unwrap().clone()
    }

    pub fn generacion(&self) -> u64 {
        self.generacion.load(Ordering::SeqCst)
    }

    /// Cambia el proyecto o el montador (o nada, para Recargar), sube la generación y cierra el motor viejo; el
    /// siguiente se arranca con la primera llamada. Devuelve la generación nueva. Bloquea: no se llama desde tokio
    /// ni desde el hilo principal.
    pub fn cambiar(&self, cambio: Cambio) -> u64 {
        if !matches!(cambio, Cambio::Recargar) {
            self.avisar_cambio();
        }
        let mut motor = self.motor.blocking_lock();
        let generacion = self.generacion.fetch_add(1, Ordering::SeqCst) + 1;
        match cambio {
            Cambio::Proyecto(p) => *self.proyecto.lock().unwrap() = Some(p),
            Cambio::Montador(m) => *self.montador.lock().unwrap() = m,
            Cambio::Recargar => {}
        }
        let viejo = motor.take();
        drop(motor);
        if let Some(Ok(m)) = viejo {
            m.cerrar();
        }
        generacion
    }

    /// `generacion`: la de la página que llama; `None` es una llamada de la propia app (sin comprobar).
    async fn motor(&self, generacion: Option<u64>) -> Result<Arc<Motor>, (u16, String)> {
        let mut motor = self.motor.lock().await;
        if generacion.is_some_and(|g| g != self.generacion()) {
            return Err((409, PROYECTO_CAMBIADO.to_string()));
        }
        if motor.is_none() {
            let r = match self.proyecto() {
                None => Err("no hay ningún proyecto abierto".to_string()),
                Some(proyecto) => {
                    let montador = self.montador();
                    tauri::async_runtime::spawn_blocking(move || Motor::arrancar(&montador, &proyecto))
                        .await
                        .map_err(|e| format!("error interno: {e}"))
                        .and_then(|r| r.map(Arc::new).map_err(|e| format!("{} {}", e.mensaje, crate::motor::PISTA_ARRANQUE)))
                }
            };
            *motor = Some(r);
        }
        motor.clone().unwrap().map_err(|e| (503, e))
    }

    async fn llamar_con(&self, op: &str, args: Value, generacion: Option<u64>) -> (u16, Value) {
        let _propia = OPS_QUE_ESCRIBEN.contains(&op).then(|| Propia::new(&self.escrituras));
        match self.motor(generacion).await {
            Ok(motor) => motor.llamar(op, args).await,
            Err((estado, e)) => (estado, json!({"errores": [e]})),
        }
    }

    /// Arranca ya el motor del proyecto abierto, sin esperar a que la página lo pida. Si falla, lo dirá la primera llamada.
    pub async fn precalentar(&self) {
        if self.proyecto().is_some() {
            let _ = self.motor(None).await;
        }
    }

    /// Una llamada de la página, con la generación que leyó al cargar. Sin generación o con otra: 409.
    pub async fn llamar(&self, op: &str, args: Value, generacion: Option<u64>) -> (u16, Value) {
        self.llamar_con(op, args, Some(generacion.unwrap_or(0))).await
    }

    /// Una llamada de la propia app (el servidor de medios), sobre el proyecto de ahora.
    pub async fn llamar_interna(&self, op: &str, args: Value) -> (u16, Value) {
        self.llamar_con(op, args, None).await
    }

    /// Cierra el motor al salir (sin cambiar la generación). Bloquea.
    pub fn cerrar(&self) {
        self.avisar_cambio();
        let viejo = self.motor.blocking_lock().take();
        if let Some(Ok(m)) = viejo {
            m.cerrar();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::OPS_QUE_ESCRIBEN;

    #[test]
    fn estado_no_escribe_y_el_sondeo_no_es_un_guardado_propio() {
        // `estado` es la lectura barata del sondeo del estudio web: no toca el disco ni debe contar como escritura propia.
        assert!(!OPS_QUE_ESCRIBEN.contains(&"estado"));
        for op in ["guardar", "guardar_fotos", "frase", "tramo", "ajustar", "editar", "deshacer", "rehacer"] {
            assert!(OPS_QUE_ESCRIBEN.contains(&op), "{op}");
        }
    }
}
