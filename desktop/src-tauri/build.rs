// Listing the commands here puts them behind permissions. Without it every page in the window could call them.
fn main() {
    let manifest = tauri_build::AppManifest::new().commands(&["link_pair", "link_status"]);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(manifest))
        .expect("tauri-build failed");
}
