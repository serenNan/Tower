pub mod app;
pub mod core;
mod update;

use app::{App, STOP_KEY};
use std::sync::Arc;
use tauri::{AppHandle, Manager, State};
use tauri_plugin_deep_link::DeepLinkExt;
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

type St<'a> = State<'a, Arc<App>>;

fn bring_front(h: &AppHandle) {
    if let Some(w) = h.get_webview_window("main") {
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
        let _ = w.request_user_attention(Some(tauri::UserAttentionType::Critical));
    }
}

fn handle_urls(h: &AppHandle, urls: Vec<String>) {
    let app = h.state::<Arc<App>>().inner().clone();
    for u in urls.into_iter().filter(|u| u.starts_with("tower-visitor:")) {
        let a = app.clone();
        std::thread::spawn(move || a.open_link(&u));
    }
    bring_front(h);
}

fn opener() -> core::session::Opener {
    Box::new(|t: &str| {
        if t.starts_with("http://") || t.starts_with("https://") {
            tauri_plugin_opener::open_url(t, None::<&str>).map_err(|e| e.to_string())
        } else {
            tauri_plugin_opener::open_path(t, None::<&str>).map_err(|e| e.to_string())
        }
    })
}

fn on_top(h: &AppHandle, on: bool) {
    if let Some(w) = h.get_webview_window("main") {
        let _ = w.set_always_on_top(on);
    }
}

fn detect_portable() -> bool {
    option_env!("TOWER_HELPER_PORTABLE") == Some("1")
        || std::env::var("TOWER_HELPER_PORTABLE").is_ok_and(|v| v == "1")
        || std::env::args().any(|a| a == "--portable")
}

#[tauri::command]
fn state(app: St) -> serde_json::Value {
    app.state()
}

#[tauri::command]
async fn pair_manual(app: St<'_>, input: String) -> Result<(), String> {
    let a = app.inner().clone();
    tauri::async_runtime::spawn_blocking(move || a.open_input(&input)).await.map_err(|e| e.to_string())?
}

#[tauri::command]
fn pick_folders(h: AppHandle) -> Vec<String> {
    #[cfg(debug_assertions)] // 仅调试版：联调时系统选择框无法在后台操作
    if let Some(f) = std::env::args().skip_while(|a| a != "--test-folder").nth(1) {
        return vec![f];
    }
    h.dialog().file().set_title("选择要开放给对方的文件夹").blocking_pick_folders()
        .unwrap_or_default().into_iter().filter_map(|p| p.into_path().ok()).map(|p| p.to_string_lossy().to_string()).collect()
}

#[tauri::command]
async fn connect(app: St<'_>, folders: Vec<String>, full: bool, caps: Vec<String>) -> Result<(), String> {
    let a = app.inner().clone();
    tauri::async_runtime::spawn_blocking(move || a.connect(folders, full, caps, opener())).await.map_err(|e| e.to_string())?
}

#[tauri::command]
fn decide(app: St, id: u64, yes: bool) -> bool {
    app.consent.decide(id, yes)
}

#[tauri::command]
fn set_auto(app: St, on: bool) {
    app.set_auto(on);
}

#[tauri::command]
fn disconnect(h: AppHandle, app: St) {
    app.disconnect(false);
    on_top(&h, false);
}

#[tauri::command]
fn stop(h: AppHandle, app: St) {
    app.stop();
    on_top(&h, false);
}

#[tauri::command]
async fn installed_apps(app: St<'_>) -> Result<Vec<core::cua::AppPick>, String> {
    let a = app.inner().clone();
    tauri::async_runtime::spawn_blocking(move || a.installed_apps()).await.map_err(|e| e.to_string())?
}

#[tauri::command]
async fn start_control(h: AppHandle, app: St<'_>, apps: Vec<core::cua::AppPick>) -> Result<(), String> {
    let a = app.inner().clone();
    tauri::async_runtime::spawn_blocking(move || a.start_control(apps)).await.map_err(|e| e.to_string())??;
    on_top(&h, true);
    Ok(())
}

#[tauri::command]
async fn permissions(app: St<'_>) -> Result<serde_json::Value, String> {
    let a = app.inner().clone();
    tauri::async_runtime::spawn_blocking(move || a.permissions()).await.map_err(|e| e.to_string())?
}

#[tauri::command]
fn open_settings(which: String) -> Result<(), String> {
    let url = match which.as_str() {
        "accessibility" => "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
        _ => "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
    };
    tauri_plugin_opener::open_url(url, None::<&str>).map_err(|e| e.to_string())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = Arc::new(App::default());
    let portable = detect_portable();
    app.set_portable(portable);
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|h, argv, _| handle_urls(h, argv)))
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_global_shortcut::Builder::new().with_handler(|h, _, ev| {
            if ev.state() == ShortcutState::Pressed {
                h.state::<Arc<App>>().stop();
                on_top(h, false);
                bring_front(h);
            }
        }).build())
        .manage(app.clone())
        .setup(move |setup| {
            let h = setup.handle().clone();
            let res = h.path().resource_dir().unwrap_or_default().join("cua").join(if cfg!(windows) { "cua-driver.exe" } else { "cua-driver" });
            *app.cua_exe.lock().unwrap() = std::env::var_os("CUA_DRIVER_PATH").map(Into::into).unwrap_or(res);
            if portable {
                let tmp = std::env::temp_dir().join(format!("tower-visitor-portable-{}", std::process::id()));
                app.set_temp_dir(tmp.clone());
                *app.cua_home.lock().unwrap() = tmp.join("cua");
            } else {
                *app.cua_home.lock().unwrap() = h.path().app_local_data_dir().unwrap_or_else(|_| std::env::temp_dir()).join("cua");
            }
            let h2 = h.clone();
            app.consent.on_change(move || {
                let h3 = h2.clone();
                let _ = h2.run_on_main_thread(move || {
                    if !h3.state::<Arc<App>>().consent.pending().is_empty() {
                        bring_front(&h3);
                    }
                });
            });
            #[cfg(any(windows, target_os = "linux"))]
            if !portable {
                let _ = h.deep_link().register_all();
            }
            let h4 = h.clone();
            h.deep_link().on_open_url(move |e| handle_urls(&h4, e.urls().iter().map(|u| u.to_string()).collect()));
            if let Ok(Some(urls)) = h.deep_link().get_current() {
                handle_urls(&h, urls.iter().map(|u| u.to_string()).collect());
            }
            let _ = h.global_shortcut().register(STOP_KEY);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![state, pair_manual, pick_folders, connect, decide, set_auto, disconnect, stop, installed_apps, start_control, permissions, open_settings, update::check_update, update::install_update])
        .build(tauri::generate_context!())
        .expect("小软件启动失败")
        .run(|h, ev| {
            if let tauri::RunEvent::ExitRequested { .. } | tauri::RunEvent::Exit = ev {
                let a = h.state::<Arc<App>>();
                a.stop();
                a.disconnect(true);
                a.cleanup_portable();
            }
        });
}
