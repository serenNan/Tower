fn main() {
    println!("cargo:rerun-if-env-changed=TOWER_HELPER_PORTABLE");
    println!("cargo:rerun-if-env-changed=TOWER_HELPER_HOSTS");
    println!("cargo:rerun-if-env-changed=TOWER_HELPER_ALLOW_LOCAL");
    tauri_build::build()
}
