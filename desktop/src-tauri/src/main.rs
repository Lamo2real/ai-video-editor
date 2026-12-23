// Cutline desktop: a native window around the live web app, so it is always up to date.
// It also runs Cutline Link, the Python helper that controls DaVinci Resolve (docs/RESOLVE.md).
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod link;

use std::sync::Arc;

use link::{Link, LinkStatus};
use tauri::{AppHandle, Manager, RunEvent};

#[tauri::command]
async fn link_pair(app: AppHandle, code: String) -> Result<(), String> {
    let link = app.state::<Arc<Link>>().inner().clone();
    tauri::async_runtime::spawn_blocking(move || link.pair(&code))
        .await
        .map_err(|_| "Cutline Link stopped unexpectedly. Try again.".to_string())?
}

#[tauri::command]
fn link_status(app: AppHandle) -> LinkStatus {
    app.state::<Arc<Link>>().status()
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![link_pair, link_status])
        .setup(|app| {
            let link = Arc::new(Link::new(app.path().resource_dir()?.join("cutline-link.pyz")));
            app.manage(link.clone());
            std::thread::spawn(move || link.supervise());
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("Cutline could not start")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                app.state::<Arc<Link>>().quit();
            }
        });
}
