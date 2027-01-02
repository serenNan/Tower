//! 一次连接里的任务分派：核能力与范围 → 该问的弹同意框 → 执行 → 回 {"ok":true,"data"} 或 {"ok":false,"error":代号}。
//! 本地操作记录只给访客看，不写文件内容、命令参数和输入的文字。
use super::consent::{Consent, Decision, WAIT};
use super::cua::Cua;
use super::cua_proc::Killer;
use super::scope::{display, Deny, Scope, Target};
use super::{exec, fsops, policy};
use serde::Serialize;
use serde_json::{json, Value};
use std::collections::VecDeque;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

pub type Opener = Box<dyn Fn(&str) -> Result<(), String> + Send + Sync>;

#[derive(Debug, Clone, Serialize)]
pub struct LogLine {
    pub ts: u64,
    pub what: String,
    pub target: String,
    pub result: String,
}

pub struct Session {
    pub scope: Scope,
    pub caps: Vec<String>,
    pub auto: AtomicBool,
    pub consent: Arc<Consent>,
    /// 正在跑的命令各自的停止开关；断开或紧急停止时全部置位
    running: Mutex<Vec<Arc<AtomicBool>>>,
    pub cua: Mutex<Option<Cua>>,
    /// 与 cua 共享：紧急停止不等操控锁
    killer: Option<Arc<Killer>>,
    log: Mutex<VecDeque<LogLine>>,
    opener: Opener,
}

fn fail(code: &str) -> Value {
    json!({"ok": false, "error": code})
}

fn detail(code: &str, msg: &str) -> Value {
    json!({"ok": false, "error": code, "detail": msg})
}

fn ok(data: Value) -> Value {
    json!({"ok": true, "data": data})
}

fn cap_of(op: &str) -> Option<&'static str> {
    Some(match op {
        "list" | "read" | "search" => "files",
        "write" => "write",
        "run" => "run",
        "open" => "open",
        "apps" | "look" | "act" => "control",
        "web" => "web",
        _ => return None,
    })
}

/// 操控动作执行前要不要再问：点到敏感按钮，或点击目标认不出来（坐标点击、没看过的控件）。
fn must_confirm(label: Option<&str>, act: &str, a: &Value) -> Option<(String, &'static str)> {
    let click = matches!(act, "click" | "double_click");
    match (label, click) {
        (Some(l), _) if policy::sensitive_label(l) => Some((format!("点「{l}」"), "看起来是付款、发送、删除或提交一类的操作。确认是你想做的再允许。")),
        (None, true) => Some((match (a["x"].as_i64(), a["y"].as_i64()) {
            (Some(x), Some(y)) => format!("点击窗口坐标 ({x}, {y})"),
            _ => "点击一个没识别出名字的控件".to_string(),
        }, "认不出点的是什么按钮，可能是付款、发送或删除。请看一眼窗口确认再允许。")),
        _ => None,
    }
}

fn program(argv: &[String]) -> String {
    argv.first().map(|a| a.rsplit(['/', '\\']).next().unwrap_or(a).to_string()).unwrap_or_default()
}

impl Session {
    pub fn new(scope: Scope, caps: Vec<String>, consent: Arc<Consent>, cua: Option<Cua>, opener: Opener) -> Session {
        Session { scope, caps, auto: AtomicBool::new(false), consent, running: Mutex::new(Vec::new()),
                  killer: cua.as_ref().map(|c| c.killer.clone()), cua: Mutex::new(cua), log: Mutex::new(VecDeque::new()), opener }
    }

    /// 当前的操控停止代次（没开操控为 None）。
    pub fn control_epoch(&self) -> Option<u64> {
        self.killer.as_ref().map(|k| k.epoch())
    }

    pub fn log(&self) -> Vec<LogLine> {
        self.log.lock().unwrap().iter().rev().cloned().collect()
    }

    pub fn note(&self, what: &str, target: &str, res: &Value) {
        let result = if res["ok"] == true { "完成" } else {
            match res["error"].as_str().unwrap_or("") {
                "refused" => "你拒绝了", "expired" => "超时未处理", "scope" => "超出范围", "exists" => "文件已存在",
                "stopped" => "已停止", "notallowed" => "软件未开放", "notstarted" => "未开启操控", "unsupported" => "未开放此能力",
                "missing" => "不存在", "secret" => "密钥文件不开放", "undelivered" => "结果没送回 Tower", _ => "失败",
            }
        }.to_string();
        let ts = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        let mut l = self.log.lock().unwrap();
        l.push_back(LogLine { ts, what: what.into(), target: target.chars().take(200).collect(), result });
        while l.len() > 300 {
            l.pop_front();
        }
    }

    fn ask(&self, kind: &str, title: &str, detail_text: &str, op: &str, args: &Value) -> Option<Value> {
        if !policy::needs_consent(op, args, self.auto.load(Ordering::SeqCst)) {
            return None;
        }
        self.decide(kind, title, detail_text)
    }

    fn decide(&self, kind: &str, title: &str, detail_text: &str) -> Option<Value> {
        match self.consent.ask(kind, title, detail_text, WAIT) {
            Decision::Yes => None,
            Decision::No => Some(fail("refused")),
            Decision::Expired => Some(fail("expired")),
        }
    }

    fn path(&self, args: &Value, key: &str, must_exist: bool) -> Result<Target, Value> {
        self.scope.resolve(args[key].as_str().unwrap_or(""), must_exist).map_err(|d: Deny| fail(d.code()))
    }

    /// 处理一个任务（在工作线程里调用，可能阻塞到访客点同意）。
    pub fn handle(&self, op: &str, args: &Value) -> Value {
        let Some(cap) = cap_of(op) else { return fail("op") };
        if !self.caps.iter().any(|c| c == cap) {
            return fail("unsupported");
        }
        let (what, target, res) = self.dispatch(op, args);
        self.note(what, &target, &res);
        res
    }

    fn dispatch(&self, op: &str, a: &Value) -> (&'static str, String, Value) {
        let p = a["path"].as_str().unwrap_or("").to_string();
        let res = |r: Result<Value, &'static str>| r.map(ok).unwrap_or_else(fail);
        match op {
            "list" => ("列目录", p, match self.path(a, "path", true) { Ok(t) => res(fsops::list(&self.scope, &t)), Err(e) => e }),
            "read" => ("读文件", p, match self.path(a, "path", true) { Ok(t) => res(fsops::read(&t)), Err(e) => e }),
            "search" => ("搜索", p, match self.path(a, "path", true) { Ok(t) => res(fsops::search(&self.scope, &t, a["query"].as_str().unwrap_or(""))), Err(e) => e }),
            "write" => ("写文件", p.clone(), self.write(a, &p)),
            "run" => {
                let argv: Vec<String> = a["argv"].as_array().map(|x| x.iter().filter_map(|v| v.as_str().map(String::from)).collect()).unwrap_or_default();
                let shown = if a["shell"] == true { "（shell 命令）".into() } else { program(&argv) };
                ("跑命令", shown, self.run(a, &argv))
            }
            "open" => ("打开", a["target"].as_str().unwrap_or("").to_string(), self.open(a)),
            "apps" | "look" | "act" | "web" => {
                let t = a["app"].as_str().map(String::from).unwrap_or_else(|| a["url"].as_str().unwrap_or("").to_string());
                let what = match op { "apps" => "看软件列表", "look" => "看窗口", "act" => "操作软件", _ => "操作浏览器" };
                (what, format!("{t} {}", a["action"].as_str().unwrap_or("")).trim().to_string(), self.control(op, a))
            }
            _ => ("未知", String::new(), fail("op")),
        }
    }

    fn write(&self, a: &Value, p: &str) -> Value {
        let t = match self.path(a, "path", false) { Ok(t) => t, Err(e) => return e };
        let text = a["text"].as_str().unwrap_or("");
        let over = a["overwrite"] == true;
        if let Target::Path(real) = &t {
            if real.exists() && !over {
                return fail("exists");
            }
        }
        let title = format!("{}「{p}」（{} 字节）", if over { "覆盖文件" } else { "新建文件" }, text.len());
        if let Some(r) = self.ask("写文件", &title, &fsops::write_preview(&t, text), "write", a) {
            return r;
        }
        fsops::write(&self.scope, &t, text, over).map(ok).unwrap_or_else(fail)
    }

    fn run(&self, a: &Value, argv: &[String]) -> Value {
        let cwd: PathBuf = match a["cwd"].as_str() {
            Some(c) => match self.scope.resolve(c, true) {
                Ok(Target::Path(d)) if d.is_dir() => d,
                Ok(_) => return fail("kind"),
                Err(d) => return fail(d.code()),
            },
            None => self.scope.roots.first().map(|r| r.path.clone()).or_else(|| std::env::home_dir()).unwrap_or_else(|| PathBuf::from(".")),
        };
        let shell = a["shell"] == true;
        let line = if shell { argv.join(" ") } else { argv.iter().map(|s| if s.contains(' ') { format!("\"{s}\"") } else { s.clone() }).collect::<Vec<_>>().join(" ") };
        let secs = a["timeout"].as_u64().unwrap_or(60).clamp(1, 600);
        let det = format!("{line}\n\n工作目录：{}\n最长运行：{secs} 秒\n{}以你的电脑账号运行，能访问的不限于所开放的文件夹。",
                          display(&cwd), if shell { "这是整条交给系统 shell 的命令，请逐字核对。\n" } else { "" });
        if let Some(r) = self.ask("跑命令", if shell { "运行 shell 命令" } else { "运行命令" }, &det, "run", a) {
            return r;
        }
        let flag = Arc::new(AtomicBool::new(false));
        self.running.lock().unwrap().push(flag.clone());
        let r = exec::run(argv, shell, Some(&cwd), Duration::from_secs(secs), &flag);
        self.running.lock().unwrap().retain(|f| !Arc::ptr_eq(f, &flag));
        match r {
            Ok(v) => ok(v),
            Err(e) if e == "stopped" => fail("stopped"),
            Err(e) => detail("failed", &e),
        }
    }

    fn open(&self, a: &Value) -> Value {
        let target = a["target"].as_str().unwrap_or("");
        let local = if target.starts_with("http://") || target.starts_with("https://") {
            target.to_string()
        } else {
            match self.scope.resolve(target, true) {
                Ok(Target::Path(p)) => p.to_string_lossy().to_string(),
                Ok(Target::Roots) => return fail("kind"),
                Err(d) => return fail(d.code()),
            }
        };
        let warn = if policy::safe_open(target) { "" } else { "\n\n这会运行一个程序或打开系统设置，请确认你认识它。" };
        if let Some(r) = self.ask("打开", &format!("打开「{target}」"), warn, "open", a) {
            return r;
        }
        (self.opener)(&local).map(|_| ok(json!({}))).unwrap_or_else(|e| detail("failed", &e))
    }

    fn control(&self, op: &str, a: &Value) -> Value {
        // 排队等操控锁之前先记下停止代次：等锁期间按了停止，拿到锁也不再启动任何东西
        let epoch = self.control_epoch().unwrap_or(0);
        let mut g = self.cua.lock().unwrap();
        if self.control_epoch().is_some_and(|e| e != epoch) {
            return fail("stopped");
        }
        let Some(c) = g.as_mut() else { return fail("notstarted") };
        if op != "web" && !c.desktop_on() {
            return fail("notstarted");
        }
        let act = a["action"].as_str().unwrap_or("");
        if (op == "act" && matches!(act, "click" | "double_click" | "set_value" | "key")) || (op == "web" && matches!(act, "click" | "select" | "type")) {
            let label = c.label_of(a);
            let ask = must_confirm(label.as_deref(), act, a);
            if let Some((what, why)) = ask {
                drop(g);
                if let Some(r) = self.decide("敏感操作", &what, why) {
                    return r;
                }
                g = self.cua.lock().unwrap();
                let Some(_) = g.as_mut() else { return fail("stopped") };
                if self.control_epoch().is_some_and(|e| e != epoch) {
                    return fail("stopped");
                }
            }
        }
        let c = g.as_mut().unwrap();
        if c.killer.take_stopped() {
            c.stop(); // 上次紧急停止留下的状态，先清掉
            if op != "web" {
                return fail("notstarted");
            }
        }
        let r = match op {
            "apps" => Ok(c.list()),
            "look" => c.look(a["app"].as_str().unwrap_or(""), a["window"].as_u64().unwrap_or(0), a["query"].as_str().unwrap_or(""), a["shot"] == true),
            "act" => c.act(a),
            _ => c.web_act(a, epoch),
        };
        if c.killer.take_stopped() {
            c.stop();
            return fail("stopped");
        }
        match r {
            Ok(v) => ok(v),
            Err(e) if e == "notallowed" => fail("notallowed"),
            Err(e) => detail("failed", &e),
        }
    }

    /// 紧急停止：拒绝所有待确认、结束命令、关掉操控进程和独立浏览器。
    pub fn stop_all(&self) {
        for f in self.running.lock().unwrap().drain(..) {
            f.store(true, Ordering::SeqCst);
        }
        self.consent.deny_all();
        if let Some(k) = &self.killer {
            k.kill_all(); // 操控调用可能正持锁等外部进程，这里不等锁
        }
        if let Ok(mut g) = self.cua.try_lock() {
            if let Some(c) = g.as_mut() {
                c.killer.take_stopped();
                c.stop();
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn setup(caps: &[&str]) -> (PathBuf, Arc<Session>) {
        let d = std::env::temp_dir().join(format!("tvh-sess-{}-{:?}", std::process::id(), std::thread::current().id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(d.join("work")).unwrap();
        fs::write(d.join("work/a.txt"), "old").unwrap();
        let scope = Scope::new(&[d.join("work")], false).unwrap();
        let opened = Box::new(|_: &str| Ok(()));
        let s = Session::new(scope, caps.iter().map(|c| c.to_string()).collect(), Arc::new(Consent::default()), None, opened);
        (d, Arc::new(s))
    }

    fn answer(s: &Arc<Session>, yes: bool) -> std::thread::JoinHandle<Vec<String>> {
        let s = s.clone();
        std::thread::spawn(move || {
            for _ in 0..400 {
                if let Some(a) = s.consent.pending().first() {
                    s.consent.decide(a.id, yes);
                    return vec![a.title.clone(), a.detail.clone()];
                }
                std::thread::sleep(Duration::from_millis(5));
            }
            vec![]
        })
    }

    #[test]
    fn stop_while_queued_for_control_lock_starts_nothing() {
        let (d, _) = setup(&[]);
        let scope = Scope::new(&[d.join("work")], false).unwrap();
        let cua = Cua::new(d.join("no-such-driver"), d.join("cuahome"));
        let s = Arc::new(Session::new(scope, vec!["web".into()], Arc::new(Consent::default()), Some(cua), Box::new(|_: &str| Ok(()))));
        let held = s.cua.lock().unwrap(); // 另一操控调用正持锁
        let s2 = s.clone();
        let t = std::thread::spawn(move || s2.handle("web", &json!({"action": "open", "url": "https://example.com"})));
        std::thread::sleep(Duration::from_millis(200)); // 让它排队等锁
        s.stop_all(); // 等锁期间按了停止（拿不到锁，只能靠代次）
        drop(held);
        assert_eq!(t.join().unwrap()["error"], "stopped", "排队中的请求拿到锁后不应再启动组件");
    }

    #[test]
    fn sensitive_or_unknown_clicks_confirm() {
        assert!(must_confirm(Some("立即付款"), "click", &json!({})).is_some());
        assert!(must_confirm(Some("立即付款"), "type", &json!({})).is_some());
        assert!(must_confirm(None, "click", &json!({"x": 10, "y": 20})).unwrap().0.contains("(10, 20)"));
        assert!(must_confirm(None, "double_click", &json!({"element": "s1:9"})).is_some());
        assert!(must_confirm(Some("下一页"), "click", &json!({})).is_none());
        assert!(must_confirm(None, "type", &json!({})).is_none());
    }

    #[test]
    fn capability_gate() {
        let (_, s) = setup(&["files"]);
        assert_eq!(s.handle("write", &json!({"path": "work/a.txt", "text": "x"}))["error"], "unsupported");
        assert_eq!(s.handle("read", &json!({"path": "work/a.txt"}))["data"]["text"], "old");
    }

    #[test]
    fn write_asks_and_shows_diff() {
        let (d, s) = setup(&["files", "write"]);
        let t = answer(&s, true);
        let r = s.handle("write", &json!({"path": "work/a.txt", "text": "new", "overwrite": true}));
        let shown = t.join().unwrap();
        assert_eq!(r["ok"], true, "{r}");
        assert!(shown[0].contains("覆盖文件") && shown[1].contains("-old") && shown[1].contains("+new"));
        assert_eq!(fs::read_to_string(d.join("work/a.txt")).unwrap(), "new");
        assert!(s.log().iter().all(|l| !l.target.contains("new")), "记录里不写内容");
    }

    #[test]
    fn refusal_and_auto_approve() {
        let (d, s) = setup(&["files", "write", "run"]);
        let t = answer(&s, false);
        assert_eq!(s.handle("write", &json!({"path": "work/b.txt", "text": "x"}))["error"], "refused");
        t.join().unwrap();
        assert!(!d.join("work/b.txt").exists());
        s.auto.store(true, Ordering::SeqCst);
        assert_eq!(s.handle("write", &json!({"path": "work/b.txt", "text": "x"}))["ok"], true);
        let t = answer(&s, false);
        let r = s.handle("run", &json!({"argv": ["rm", "work/b.txt"], "timeout": 5}));
        assert_eq!(r["error"], "refused", "自动放行不覆盖白名单外命令");
        t.join().unwrap();
        assert!(d.join("work/b.txt").exists());
    }

    #[test]
    fn run_in_scope_cwd_and_stop() {
        let (_, s) = setup(&["run"]);
        s.auto.store(true, Ordering::SeqCst);
        let r = s.handle("run", &json!({"argv": ["pwd"], "timeout": 5}));
        if cfg!(unix) {
            assert!(r["data"]["stdout"].as_str().unwrap().trim_end().ends_with("/work"), "{r}");
        }
        assert_eq!(s.handle("run", &json!({"argv": ["pwd"], "cwd": "work/../..", "timeout": 5}))["error"], "scope");
        let s2 = s.clone();
        std::thread::spawn(move || { std::thread::sleep(Duration::from_millis(300)); s2.stop_all(); });
        let t = answer(&s, true);
        let cmd = if cfg!(windows) { "ping -n 30 127.0.0.1" } else { "sleep 30" };
        assert_eq!(s.handle("run", &json!({"argv": [cmd], "shell": true, "timeout": 60}))["error"], "stopped");
        t.join().unwrap();
        assert_eq!(s.handle("run", &json!({"argv": ["whoami"], "timeout": 5}))["ok"], true, "停止后新命令照常可跑");
    }

    #[test]
    fn open_only_in_scope() {
        let (_, s) = setup(&["open"]);
        s.auto.store(true, Ordering::SeqCst);
        assert_eq!(s.handle("open", &json!({"target": "https://example.com"}))["ok"], true);
        assert_eq!(s.handle("open", &json!({"target": "work/a.txt"}))["ok"], true);
        let outside = if cfg!(windows) { "C:/Windows/win.ini" } else { "/etc/hosts" };
        assert_eq!(s.handle("open", &json!({"target": outside}))["error"], "scope");
    }

    #[test]
    fn control_without_runtime_is_not_started() {
        let (_, s) = setup(&["control"]);
        assert_eq!(s.handle("look", &json!({"app": "x"}))["error"], "notstarted");
    }
}
