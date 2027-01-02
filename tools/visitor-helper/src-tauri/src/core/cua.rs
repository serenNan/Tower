//! 电脑操控：随包的 cua-driver 作为子进程。两个独立进程：
//! - 软件操控：受限模式（bounded），能力清单只列访客勾选的软件，范围外的窗口它自己就会拒绝；
//! - 网页操控：标准模式 + 规则文件，只放行浏览器工具，独立浏览器不带访客的登录，网站不限。
//! Agent 碰不到 cua-driver，所有调用都经这里转发；停止时连同独立浏览器一起结束。
use base64::Engine;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use super::cua_proc::{call, kill_tree, pids_of, rand_tag, spawn, Driver, Killer, CALL_LIMIT, SESSION};

#[derive(Debug, Clone, serde::Serialize, serde::Deserialize, PartialEq)]
pub struct AppPick {
    pub name: String,
    /// Mac：bundle id；Windows：程序的完整路径
    pub id: String,
    /// Mac：.app 路径；Windows：程序的完整路径
    pub path: String,
}

const DESK_TOOLS: &str = "start_session, end_session, list_windows, get_window_state, click, double_click, right_click, type_text, press_key, hotkey, scroll, set_value";
const WEB_POLICY: &str = "allow:\n  tools: [start_session, end_session, get_session, browser_prepare, get_browser_state, browser_navigate, browser_click, browser_type, browser_select, browser_pointer, browser_dialog]\n  rules:\n    - tool: list_windows\n      constraints:\n        pid: { min: 1 }\n";

fn yaml_str(s: &str) -> String {
    format!("'{}'", s.replace('\'', "''"))
}

/// 访客勾选的软件 -> 受限模式能力清单。
pub fn manifest(apps: &[AppPick]) -> String {
    let mut y = format!("version: 3\nexpires_after: 2h\nidle_timeout: 10m\nallow:\n  tools: [{DESK_TOOLS}]\nresources:\n  apps:\n");
    for a in apps {
        let key = if cfg!(target_os = "macos") { "bundle_id" } else { "executable" };
        y += &format!("    - {key}: {}\n      windows: all\n", yaml_str(&a.id));
    }
    y + "  desktop:\n    display: false\n"
}

struct Web {
    drv: Driver,
    pid: u32,
    target: String,
    tab: String,
}

pub struct Cua {
    exe: PathBuf,
    home: PathBuf,
    pub apps: Vec<AppPick>,
    desk: Option<Driver>,
    web: Option<Web>,
    labels: HashMap<String, String>,
    /// 紧急停止用：不经操控锁直接结束全部相关进程
    pub killer: Arc<Killer>,
}

fn raw_call(exe: &Path, home: &Path, sock: &str, tool: &str, args: &Value) -> Result<Value, String> {
    call(exe, home, sock, tool, args, None, CALL_LIMIT)
}

/// 从控件树文本里记下「控件号 -> 名称」，点之前判断是不是付款、发送、删除这类按钮。
pub fn labels_from_tree(snapshot: &str, tree: &str) -> HashMap<String, String> {
    let mut m = HashMap::new();
    for line in tree.lines() {
        let t = line.trim_start().trim_start_matches("- ");
        let Some(rest) = t.strip_prefix('[') else { continue };
        let Some((n, after)) = rest.split_once(']') else { continue };
        if n.chars().all(|c| c.is_ascii_digit()) {
            let label = after.split('"').nth(1).unwrap_or(after).trim().to_string();
            m.insert(format!("{snapshot}:{n}"), label);
        }
    }
    m
}

/// 把行首的 `[N]` 改写成完整控件号 `[快照:N]`，Agent 照抄即可。
/// 是不是小软件自己（Mac 按 bundle id，Windows 按安装目录：本体和随包组件都算）。
/// Windows 软件的程序路径：开始菜单快捷方式常带参数（如 Edge 的 `"…msedge.exe" --source-shortcut-location=…`），
/// 要从 bundle_id 或带引号/参数的 launch_path 里取出 .exe 本身。
fn win_exe(a: &Value) -> String {
    let cut = |s: &str| -> Option<String> {
        let s = s.trim();
        let p = if let Some(r) = s.strip_prefix('"') { r.split('"').next().unwrap_or("") } else {
            let l = s.to_lowercase();
            l.find(".exe").map(|i| &s[..i + 4]).unwrap_or(s)
        };
        p.to_lowercase().ends_with(".exe").then(|| p.to_string())
    };
    [&a["path"], &a["executable"], &a["bundle_id"], &a["launch_path"]].iter().filter_map(|x| x.as_str()).find_map(cut).unwrap_or_default()
}

pub fn is_own_app(id: &str, path: &str) -> bool {
    if id == "com.tower.visitorhelper" {
        return true;
    }
    let Ok(me) = std::env::current_exe() else { return false };
    let Some(dir) = me.parent() else { return false };
    let norm = |p: &str| p.replace('\\', "/").to_lowercase();
    let d = norm(&dir.to_string_lossy());
    let d = d.split(".app/").next().unwrap_or(&d).to_string();
    !d.is_empty() && norm(path).starts_with(&d)
}

pub fn full_tokens(snapshot: &str, tree: &str) -> String {
    tree.lines().map(|line| {
        let indent = line.len() - line.trim_start().len();
        let body = &line[indent..];
        let (dash, rest) = body.strip_prefix("- ").map(|r| ("- ", r)).unwrap_or(("", body));
        match rest.strip_prefix('[').and_then(|r| r.split_once(']')) {
            Some((n, after)) if !n.is_empty() && n.chars().all(|c| c.is_ascii_digit()) => format!("{}{dash}[{snapshot}:{n}]{after}", &line[..indent]),
            _ => line.to_string(),
        }
    }).collect::<Vec<_>>().join("\n")
}

/// 浏览器语义快照 -> 给 Agent 看的简短文字，并记下「元素号 -> 名称」。
pub fn render_page(v: &Value, labels: &mut HashMap<String, String>) -> String {
    let mut out = String::new();
    for r in v["content_refs"].as_array().into_iter().flatten().chain(v["refs"].as_array().into_iter().flatten()) {
        let (rf, role, name) = (r["ref"].as_str().unwrap_or(""), r["role"].as_str().unwrap_or(""), r["name"].as_str().unwrap_or(""));
        let val = r["value"].as_str().map(|s| format!(" = {s}")).unwrap_or_default();
        if !rf.is_empty() {
            labels.insert(rf.to_string(), name.to_string());
        }
        out += &format!("[{rf}] {role} {name}{val}\n");
        if out.len() > 150_000 {
            out += "……（页面太长，只显示前面部分）\n";
            break;
        }
    }
    if out.is_empty() { serde_json::to_string_pretty(v).unwrap_or_default().chars().take(20_000).collect() } else { out }
}

impl Cua {
    pub fn new(exe: PathBuf, home: PathBuf) -> Cua {
        let _ = std::fs::create_dir_all(&home);
        Cua { exe, home, apps: Vec::new(), desk: None, web: None, labels: HashMap::new(), killer: Arc::new(Killer::default()) }
    }

    pub fn available(&self) -> bool {
        self.exe.is_file()
    }

    /// 给访客勾选用：本机的桌面软件（正在运行的排前面）。用一个临时的标准模式进程查，查完即关。
    pub fn installed_apps(&self) -> Result<Vec<AppPick>, String> {
        let d = spawn(&self.exe, &self.home, &[], None, &self.killer, self.killer.epoch())?;
        let v = raw_call(&self.exe, &self.home, &d.sock, "list_apps", &json!({"session": SESSION}))?;
        let mut rows: Vec<(bool, AppPick)> = Vec::new();
        for a in v["apps"].as_array().into_iter().flatten() {
            let name = a["name"].as_str().unwrap_or("").to_string();
            let launch = a["launch_path"].as_str().unwrap_or("").to_string();
            let pick = if cfg!(target_os = "macos") {
                let id = a["bundle_id"].as_str().unwrap_or("").to_string();
                if id.is_empty() || !launch.ends_with(".app") || launch.contains(".app/") { continue }
                AppPick { name, id, path: launch }
            } else {
                let exe = win_exe(a);
                if exe.is_empty() || exe.to_lowercase().starts_with(r"c:\windows\") { continue }
                AppPick { name, id: exe.clone(), path: exe }
            };
            if is_own_app(&pick.id, &pick.path) {
                continue; // 小软件自己不能被操控：否则 AI 能替访客点自己的「允许」
            }
            if !rows.iter().any(|(_, p)| p.id == pick.id) {
                rows.push((a["running"].as_bool().unwrap_or(false), pick));
            }
        }
        rows.sort_by(|a, b| b.0.cmp(&a.0).then(a.1.name.cmp(&b.1.name)));
        Ok(rows.into_iter().map(|x| x.1).collect())
    }

    /// 开启软件操控（小软件自己即使被传进来也剔除）：按勾选写能力清单，重启受限模式进程。
    pub fn start_desktop(&mut self, apps: Vec<AppPick>, epoch: u64) -> Result<(), String> {
        self.desk = None;
        self.apps = apps.into_iter().filter(|a| !is_own_app(&a.id, &a.path)).collect();
        if self.apps.is_empty() {
            return Ok(());
        }
        let m = self.home.join(format!("manifest-{}.yaml", rand_tag()));
        std::fs::write(&m, manifest(&self.apps)).map_err(|e| e.to_string())?;
        let ms = m.to_string_lossy().to_string();
        self.desk = Some(spawn(&self.exe, &self.home, &["--permission-mode", "bounded", "--capability-manifest", &ms, "--approve-capability-manifest"], None, &self.killer, epoch)?);
        Ok(())
    }

    /// 紧急停止 / 断开：两个进程和独立浏览器全部结束。
    pub fn stop(&mut self) {
        self.desk = None;
        if let Some(w) = self.web.take() {
            kill_tree(w.pid);
            self.killer.forget(w.pid);
        }
        self.labels.clear();
    }

    pub fn desktop_on(&self) -> bool {
        self.desk.is_some()
    }

    fn dcall(&self, tool: &str, args: Value) -> Result<Value, String> {
        let d = self.desk.as_ref().ok_or("访客没有开启软件操控")?;
        let mut a = args;
        a["session"] = json!(SESSION);
        raw_call(&self.exe, &self.home, &d.sock, tool, &a)
    }

    fn pick(&self, name: &str) -> Result<AppPick, String> {
        self.apps.iter().find(|a| a.name == name || a.id == name).cloned().ok_or_else(|| "notallowed".to_string())
    }

    fn windows(&self, app: &AppPick) -> Vec<(u32, Value)> {
        pids_of(&app.path).into_iter().flat_map(|pid| {
            self.dcall("list_windows", json!({"pid": pid})).ok().and_then(|v| v["windows"].as_array().cloned()).unwrap_or_default()
                .into_iter().map(move |w| (pid, w))
        }).collect()
    }

    pub fn list(&self) -> Value {
        let apps: Vec<Value> = self.apps.iter().map(|a| json!({"name": a.name, "windows": self.windows(a).iter()
            .map(|(_, w)| json!({"id": w["window_id"], "title": w["title"]})).collect::<Vec<_>>()})).collect();
        json!({"apps": apps})
    }

    fn target(&self, app: &str, window: u64) -> Result<(u32, u64), String> {
        let a = self.pick(app)?;
        let ws = self.windows(&a);
        let hit = if window == 0 { ws.first() } else { ws.iter().find(|(_, w)| w["window_id"].as_u64() == Some(window)) };
        hit.map(|(pid, w)| (*pid, w["window_id"].as_u64().unwrap_or(0))).ok_or_else(|| "这个软件没有打开的窗口，或窗口号不对".to_string())
    }

    pub fn look(&mut self, app: &str, window: u64, query: &str, shot: bool) -> Result<Value, String> {
        let (pid, wid) = self.target(app, window)?;
        let img = self.home.join(format!("shot-{}.png", rand_tag()));
        let mut a = json!({"pid": pid, "window_id": wid, "include_screenshot": shot});
        if !query.is_empty() {
            a["query"] = json!(query);
        }
        let d = self.desk.as_ref().ok_or("访客没有开启软件操控")?;
        a["session"] = json!(SESSION);
        let v = call(&self.exe, &self.home, &d.sock, "get_window_state", &a, shot.then_some(img.as_path()), CALL_LIMIT)?;
        let tree = v["tree_markdown"].as_str().unwrap_or("").to_string();
        let snap = v["snapshot_id"].as_str().unwrap_or("");
        self.labels.extend(labels_from_tree(snap, &tree));
        let image = if shot { std::fs::read(&img).ok().map(|b| base64::engine::general_purpose::STANDARD.encode(b)) } else { None };
        let _ = std::fs::remove_file(&img);
        Ok(json!({"tree": full_tokens(snap, &tree), "window": wid, "image": image}))
    }

    /// 这个动作点到的控件名（坐标点击认不出来，返回 None）。
    pub fn label_of(&self, args: &Value) -> Option<String> {
        args["element"].as_str().or(args["ref"].as_str()).and_then(|t| self.labels.get(t).cloned())
    }

    pub fn act(&self, a: &Value) -> Result<Value, String> {
        let (pid, wid) = self.target(a["app"].as_str().unwrap_or(""), a["window"].as_u64().unwrap_or(0))?;
        let mut args = json!({"pid": pid, "window_id": wid});
        if let Some(t) = a["element"].as_str() {
            args["element_token"] = json!(t);
        } else if a["x"].is_number() {
            args["x"] = a["x"].clone();
            args["y"] = a["y"].clone();
        }
        let action = a["action"].as_str().unwrap_or("");
        let tool = match action {
            "click" | "double_click" | "right_click" => action,
            "type" => { args["text"] = a["text"].clone(); "type_text" }
            "set_value" => { args["value"] = a["text"].clone(); "set_value" }
            "scroll" => {
                let n = a["amount"].as_i64().unwrap_or(3);
                args["direction"] = json!(if n < 0 { "up" } else { "down" });
                args["amount"] = json!(n.abs().max(1));
                "scroll"
            }
            "key" => {
                let k = a["key"].as_str().unwrap_or("");
                if k.contains('+') {
                    args["keys"] = json!(k.split('+').map(|s| s.trim().to_lowercase()).collect::<Vec<_>>());
                    "hotkey"
                } else {
                    args["key"] = json!(k.to_lowercase());
                    "press_key"
                }
            }
            _ => return Err("不支持的动作".into()),
        };
        let v = self.dcall(tool, args)?;
        let summary = v["summary"].as_str().or(v["message"].as_str()).map(String::from).unwrap_or_else(|| v["summary"].to_string());
        Ok(json!({"summary": summary, "effect": v["effect"].as_str().unwrap_or("")}))
    }

    fn web(&mut self, epoch: u64) -> Result<&Web, String> {
        if self.web.is_none() {
            let p = self.home.join("web-policy.yaml");
            std::fs::write(&p, WEB_POLICY).map_err(|e| e.to_string())?;
            let drv = spawn(&self.exe, &self.home, &["--permission-mode", "standard"], Some(&p), &self.killer, epoch)?;
            let call = |t: &str, a: Value| { let mut a = a; a["session"] = json!(SESSION); raw_call(&self.exe, &self.home, &drv.sock, t, &a) };
            let prep = call("browser_prepare", json!({"allow_launch": true, "profile": {"mode": "isolated_new"}}))?;
            let pid = prep["prepared_pid"].as_u64().ok_or("没能打开独立浏览器（需要电脑上装有 Chrome 或 Edge）")? as u32;
            if !self.killer.add_if(pid, epoch) {
                return Err("stopped".into());
            }
            let cleanup = |e: String| { kill_tree(pid); self.killer.forget(pid); e };
            let mut wid = 0;
            for _ in 0..30 {
                if let Some(w) = call("list_windows", json!({"pid": pid})).ok().and_then(|v| v["windows"][0]["window_id"].as_u64()) {
                    wid = w;
                    break;
                }
                std::thread::sleep(Duration::from_millis(300));
            }
            let g = call("get_browser_state", json!({"pid": pid, "window_id": wid})).map_err(cleanup)?;
            let (target, tab) = (g["target_id"].as_str().unwrap_or("").to_string(), g["tabs"][0]["tab_id"].as_str().unwrap_or("").to_string());
            if target.is_empty() {
                return Err(cleanup("独立浏览器打开了，但没能接上".into()));
            }
            self.web = Some(Web { drv, pid, target, tab });
        }
        Ok(self.web.as_ref().unwrap())
    }

    pub fn web_on(&self) -> bool {
        self.web.is_some()
    }

    pub fn web_act(&mut self, a: &Value, epoch: u64) -> Result<Value, String> {
        let action = a["action"].as_str().unwrap_or("");
        if action == "close" {
            if let Some(w) = self.web.take() {
                kill_tree(w.pid);
                self.killer.forget(w.pid);
            }
            return Ok(json!({"text": "独立浏览器已关闭", "url": ""}));
        }
        let (exe, home) = (self.exe.clone(), self.home.clone());
        let w = self.web(epoch)?;
        let (sock, ids) = (w.drv.sock.clone(), json!({"target_id": w.target, "tab_id": w.tab, "session": SESSION}));
        let call = |t: &str, extra: Value| {
            let mut x = ids.clone();
            for (k, v) in extra.as_object().into_iter().flatten() {
                x[k] = v.clone();
            }
            raw_call(&exe, &home, &sock, t, &x)
        };
        match action {
            "open" | "navigate" => { call("browser_navigate", json!({"url": a["url"]}))?; std::thread::sleep(Duration::from_millis(800)); }
            "click" => { call("browser_click", json!({"ref": a["ref"]}))?; }
            "type" => { call("browser_type", json!({"ref": a["ref"], "text": a["text"]}))?; }
            "select" => { call("browser_select", json!({"ref": a["ref"], "label": a["text"]}))?; }
            "scroll" => { call("browser_pointer", json!({"action": "scroll", "delta_y": a["amount"].as_i64().unwrap_or(3) * 120, "x": 400, "y": 300}))?; }
            "state" => {}
            _ => return Err("不支持的网页动作".into()),
        }
        let v = call("get_browser_state", json!({"snapshot_format": "semantic_v2"}))?;
        let mut labels = std::mem::take(&mut self.labels);
        let text = render_page(&v, &mut labels);
        self.labels = labels;
        let url = v["url"].as_str().or(v["tabs"][0]["url"].as_str()).unwrap_or("").to_string();
        Ok(json!({"text": text, "url": url}))
    }

    /// Mac 上操控需要「辅助功能」和「屏幕录制」；问的是小软件自己的授权（嵌入模式）。
    pub fn permissions(&self) -> Result<Value, String> {
        let d = spawn(&self.exe, &self.home, &[], None, &self.killer, self.killer.epoch())?;
        raw_call(&self.exe, &self.home, &d.sock, "check_permissions", &json!({"session": SESSION}))
    }
}

impl Drop for Cua {
    fn drop(&mut self) {
        self.stop();
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn edge_shortcut_with_args_is_listed() {
        let a = serde_json::json!({"bundle_id": "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
            "launch_path": "\"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe\" --source-shortcut-location=start-menu"});
        assert_eq!(super::win_exe(&a), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe");
        let b = serde_json::json!({"launch_path": "\"C:\\A\\b.exe\" --x"});
        assert_eq!(super::win_exe(&b), r"C:\A\b.exe");
        let c = serde_json::json!({"bundle_id": "Microsoft.X_8wekyb3d8bbwe", "launch_path": "shell:appsFolder\\X!App"});
        assert_eq!(super::win_exe(&c), "");
    }


    #[test]
    fn own_app_is_never_offered() {
        let me = std::env::current_exe().unwrap();
        let mine = me.to_string_lossy().to_string();
        assert!(is_own_app("x", &mine));
        assert!(is_own_app("com.tower.visitorhelper", "/Applications/Whatever.app"));
        let sib = me.parent().unwrap().join("cua").join("cua-driver.exe");
        assert!(is_own_app("x", &sib.to_string_lossy()), "随包组件也算自己");
        assert!(!is_own_app(r"C:\Program Files\CMake\bin\cmake-gui.exe", r"C:\Program Files\CMake\bin\cmake-gui.exe"));
        assert!(!is_own_app("com.apple.TextEdit", "/System/Applications/TextEdit.app"));
    }

    use super::*;

    #[test]
    fn manifest_lists_only_picked_apps() {
        let m = manifest(&[AppPick { name: "记事本".into(), id: "com.x.it's".into(), path: "/A.app".into() }]);
        assert!(m.contains("display: false") && m.contains("'com.x.it''s'") && m.contains("expires_after: 2h"));
        assert!(!m.contains("clipboard") && !m.contains("get_desktop_state") && !m.contains("launch_app"));
    }

    #[test]
    fn tree_labels() {
        let t = "- Window \"A\"\n  - [0] Edit \"input\" [id=input]\n  - [1] Button \"立即付款\" [actions=[invoke]]\n  - Text \"x\"";
        let m = labels_from_tree("s7", t);
        assert_eq!(m.get("s7:1").map(String::as_str), Some("立即付款"));
        assert_eq!(m.len(), 2);
    }

    #[test]
    fn tokens_written_in_full() {
        let t = "- [0] AXWindow \"A\"\n  - [2] AXButton \"AddOne\"\n  - AXStaticText = \"[3] x\"";
        assert_eq!(full_tokens("s9", t), "- [s9:0] AXWindow \"A\"\n  - [s9:2] AXButton \"AddOne\"\n  - AXStaticText = \"[3] x\"");
    }

    #[test]
    fn page_render_records_names() {
        let mut l = HashMap::new();
        let s = render_page(&json!({"content_refs": [{"ref": "p1:3", "role": "button", "name": "Pay now"}]}), &mut l);
        assert!(s.contains("[p1:3] button Pay now"));
        assert_eq!(l["p1:3"], "Pay now");
    }
}
