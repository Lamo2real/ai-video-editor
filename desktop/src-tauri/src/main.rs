// Cutline desktop: a native window around the live web app, so it is always up to date.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    tauri::Builder::default()
        .run(tauri::generate_context!())
        .expect("Cutline could not start");
}
