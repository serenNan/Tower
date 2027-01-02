//! 程序内更新：向 Tower 下载页问有没有新版本，访客点「更新并重启」才下载安装。
//! 更新包用我们自己的密钥签名（公钥写在配置里），验签不过不会安装；不做后台静默更新。
use std::sync::Arc;

use serde_json::{json, Value};
use tauri::{AppHandle, Manager, State};
use tauri_plugin_updater::UpdaterExt;

use crate::app::App;
use crate::core::link;

/// 更新地址：编进安装包的第一个 Tower 域名；调试版可用环境变量 TOWER_HELPER_UPDATE_URL 指到本机。
fn endpoint() -> Result<String, String> {
    if cfg!(debug_assertions) {
        if let Ok(u) = std::env::var("TOWER_HELPER_UPDATE_URL") {
            return Ok(u);
        }
    }
    let host = link::allowed_hosts().into_iter().find(|h| h != "127.0.0.1" && h != "localhost").ok_or("这个版本没有配置 Tower 地址，无法检查更新")?;
    Ok(format!("https://{host}/share/_helper/update/{{{{target}}}}/{{{{arch}}}}/{{{{current_version}}}}"))
}

fn updater(h: &AppHandle) -> Result<tauri_plugin_updater::Updater, String> {
    let url = endpoint()?.parse().map_err(|e| format!("更新地址无效：{e}"))?;
    h.updater_builder().endpoints(vec![url]).map_err(|e| e.to_string())?.build().map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn check_update(h: AppHandle, app: State<'_, Arc<App>>) -> Result<Value, String> {
    if app.is_portable() {
        return Ok(json!({"portable": true}));
    }
    let cur = h.package_info().version.to_string();
    match updater(&h)?.check().await.map_err(|e| format!("检查更新失败：{e}"))? {
        Some(u) => Ok(json!({"current": cur, "version": u.version, "notes": u.body.unwrap_or_default()})),
        None => Ok(json!({"current": cur})),
    }
}

#[tauri::command]
pub async fn install_update(h: AppHandle, app: State<'_, Arc<App>>) -> Result<(), String> {
    let u = updater(&h)?.check().await.map_err(|e| format!("检查更新失败：{e}"))?.ok_or("已经是最新版")?;
    let bytes = u.download(|_, _| {}, || {}).await.map_err(|e| format!("下载更新失败：{e}"))?;
    // 下载并验签通过后才断开：先停掉正在跑的操作、通知 Tower，再替换程序
    app.stop();
    app.disconnect(true);
    // 安装要覆盖随包组件：本小软件目录下还在跑的组件进程（上次异常退出留下的也算）先结束，否则 Windows 写不进文件
    if let Ok(dir) = h.path().resource_dir() {
        for pid in own_cua_pids(&dir.join("cua")) {
            crate::core::cua_proc::kill_tree(pid);
        }
    }
    u.install(bytes).map_err(|e| format!("安装更新失败：{e}"))?;
    h.restart();
}

/// 去掉 Windows 的 \\?\ 长路径前缀、统一斜杠和大小写，方便比较。
fn norm(p: &std::path::Path) -> String {
    let s = p.to_string_lossy().replace('\\', "/");
    s.strip_prefix("//?/").unwrap_or(&s).to_lowercase()
}

/// 程序文件在这个目录下的进程（随包组件）。
fn own_cua_pids(dir: &std::path::Path) -> Vec<u32> {
    let want = norm(dir) + "/";
    let mut sys = sysinfo::System::new();
    sys.refresh_processes(sysinfo::ProcessesToUpdate::All, true);
    sys.processes().iter().filter(|(_, p)| p.exe().is_some_and(|e| norm(e).starts_with(&want))).map(|(pid, _)| pid.as_u32()).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn long_path_prefix_and_case_are_ignored() {
        assert_eq!(norm(std::path::Path::new(r"\\?\C:\Users\A\Tower\cua")), "c:/users/a/tower/cua");
        assert_eq!(norm(std::path::Path::new(r"C:\USERS\a\Tower\cua")), "c:/users/a/tower/cua");
    }

    #[test]
    fn finds_running_process_by_dir() {
        let me = std::env::current_exe().unwrap();
        assert!(own_cua_pids(me.parent().unwrap()).contains(&std::process::id()));
    }
}
