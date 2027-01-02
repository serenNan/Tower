//! 应用层：接分享页的链接 → 配对 → 访客选范围后连接 → 长轮询领任务交给 Session → 回传。
//! 界面每秒取一次 state()；有新的同意请求时把窗口拉到前面。
use crate::core::client::{Client, Poll};
use crate::core::consent::Consent;
use crate::core::cua::{AppPick, Cua};
use crate::core::link;
use crate::core::scope::Scope;
use crate::core::session::{Opener, Session};
use serde_json::{json, Value};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

pub const STOP_KEY: &str = "CommandOrControl+Alt+Shift+X";

#[derive(Default)]
pub struct App {
    pub consent: Arc<Consent>,
    phase: Mutex<String>,
    error: Mutex<String>,
    host: Mutex<String>,
    title: Mutex<String>,
    client: Mutex<Option<Arc<Client>>>,
    session: Mutex<Option<Arc<Session>>>,
    conn: Mutex<String>,
    /// 每次连接一个代号：旧的轮询线程看到代号变了就退出
    epoch: AtomicU64,
    /// 连接与清理改会话状态时互斥，旧轮询线程不会清掉新连接
    gate: Mutex<()>,
    /// 上次取到的操控状态，记着是哪个会话的，换了连接不沿用
    ctl_seen: Mutex<(std::sync::Weak<Session>, (bool, Vec<String>, bool))>,
    stopped_note: AtomicBool,
    /// 处理过的配对码：Windows 上同一次唤起会经单实例和深链两条路各到一次，第二次不能再兑换（会失败并冲掉确认页）
    seen_codes: Mutex<Vec<String>>,
    portable: AtomicBool,
    temp_dir: Mutex<Option<PathBuf>>,
    pub cua_exe: Mutex<PathBuf>,
    pub cua_home: Mutex<PathBuf>,
}

/// 连续网络失败多少次（每次隔 2 秒）才放弃：要撑过 Tower 重启
const MAX_FAILS: u32 = 60;

fn os_name() -> &'static str {
    if cfg!(windows) { "windows" } else { "macos" }
}

impl App {
    pub fn set_portable(&self, on: bool) {
        self.portable.store(on, Ordering::SeqCst);
    }

    pub fn is_portable(&self) -> bool {
        self.portable.load(Ordering::SeqCst)
    }

    pub fn set_temp_dir(&self, dir: PathBuf) {
        *self.temp_dir.lock().unwrap() = Some(dir);
    }

    /// 便携模式退出时清理本次运行创建的临时目录。
    pub fn cleanup_portable(&self) {
        if let Some(dir) = self.temp_dir.lock().unwrap().take() {
            let _ = std::fs::remove_dir_all(dir);
        }
    }

    fn set_err(&self, e: impl Into<String>) {
        *self.error.lock().unwrap() = e.into();
    }

    pub fn state(&self) -> Value {
        let sess = self.session.lock().unwrap().clone();
        // 操控调用可能正持锁等外部组件：界面刷新不等锁，拿不到就沿用上次看到的
        let mut ctl_busy = false;
        let (control, apps, web) = match sess.as_ref() {
            None => (false, vec![], false),
            Some(s) => {
                let id = Arc::downgrade(s); // 弱引用占住这块内存，地址不会被新会话复用
                match s.cua.try_lock() {
                    Ok(g) => {
                        let now = g.as_ref().map(|c| (c.desktop_on(), c.apps.iter().map(|a| a.name.clone()).collect::<Vec<_>>(), c.web_on())).unwrap_or((false, vec![], false));
                        *self.ctl_seen.lock().unwrap() = (id, now.clone());
                        now
                    }
                    Err(_) => {
                        ctl_busy = true;
                        let seen = self.ctl_seen.lock().unwrap();
                        if seen.0.ptr_eq(&id) { seen.1.clone() } else { (false, vec![], false) }
                    }
                }
            }
        };
        json!({
            "phase": if self.phase.lock().unwrap().is_empty() { "idle".to_string() } else { self.phase.lock().unwrap().clone() },
            "error": *self.error.lock().unwrap(), "host": *self.host.lock().unwrap(), "title": *self.title.lock().unwrap(),
            "roots": sess.as_ref().map(|s| s.scope.names()).unwrap_or_default(), "full": sess.as_ref().map(|s| s.scope.full).unwrap_or(false),
            "caps": sess.as_ref().map(|s| s.caps.clone()).unwrap_or_default(), "auto": sess.as_ref().map(|s| s.auto.load(Ordering::SeqCst)).unwrap_or(false),
            "pending": self.consent.pending(), "log": sess.as_ref().map(|s| s.log()).unwrap_or_default(),
            "control": control, "apps": apps, "web": web, "ctlBusy": ctl_busy, "stopKey": STOP_KEY, "os": os_name(),
            "cuaReady": self.cua_exe.lock().unwrap().is_file(), "stoppedNote": self.stopped_note.swap(false, Ordering::SeqCst),
            "portable": self.is_portable(),
        })
    }

    /// 分享页唤起：校验域名后立刻用配对码换钥匙（码只有 2 分钟）。
    pub fn open_link(&self, url: &str) {
        match link::parse(url, &link::allowed_hosts()) {
            Ok(p) => self.open_pair(p),
            Err(e) => self.set_err(e),
        }
    }

    /// 手动粘贴配对码或完整链接（便携版无需系统深链注册）。
    pub fn open_input(&self, raw: &str) -> Result<(), String> {
        let pair = match link::parse_input(raw, &link::allowed_hosts()) {
            Ok(p) => p,
            Err(e) => {
                self.set_err(e.clone());
                return Err(e);
            }
        };
        self.open_pair(pair);
        let err = self.error.lock().unwrap().clone();
        if err.is_empty() { Ok(()) } else { Err(err) }
    }

    fn open_pair(&self, pair: link::Pair) {
        {
            let mut seen = self.seen_codes.lock().unwrap();
            if seen.contains(&pair.code) {
                return;
            }
            seen.push(pair.code.clone());
            if seen.len() > 16 {
                seen.remove(0);
            }
        }
        if *self.phase.lock().unwrap() == "connected" {
            return self.set_err("已经连着一个会话；要换请先断开");
        }
        self.set_err("");
        *self.phase.lock().unwrap() = "claiming".into();
        match Client::claim(&pair.base, &pair.code) {
            Ok((c, title)) => {
                *self.client.lock().unwrap() = Some(Arc::new(c));
                *self.host.lock().unwrap() = pair.host;
                *self.title.lock().unwrap() = title;
                *self.phase.lock().unwrap() = "confirm".into();
            }
            Err(e) => {
                *self.phase.lock().unwrap() = "idle".into();
                self.set_err(e);
            }
        }
    }

    pub fn connect(self: &Arc<Self>, folders: Vec<String>, full: bool, caps: Vec<String>, opener: Opener) -> Result<(), String> {
        // 客户端和代次在同一把锁里一起取：之后任何时刻的断开都会让代次变化
        let (client, before) = {
            let _gate = self.gate.lock().unwrap();
            (self.client.lock().unwrap().clone().ok_or("请先从分享页点「用小软件连接」")?, self.epoch.load(Ordering::SeqCst))
        };
        let dirs: Vec<PathBuf> = folders.iter().map(PathBuf::from).collect();
        let scope = Scope::new(&dirs, full)?;
        let caps: Vec<String> = ["files", "write", "run", "open", "control", "web"].iter().filter(|c| caps.iter().any(|x| x == *c)).map(|c| c.to_string()).collect();
        if caps.iter().any(|c| c == "files" || c == "write") && scope.roots.is_empty() && !full {
            return Err("要开放文件，请至少选一个文件夹".into());
        }
        let cua = (caps.iter().any(|c| c == "control" || c == "web")).then(|| Cua::new(self.cua_exe.lock().unwrap().clone(), self.cua_home.lock().unwrap().clone()));
        let info = json!({"os": os_name(), "roots": scope.names(), "full": full, "caps": caps});
        let conn = client.connect(&info)?;
        let sess = Arc::new(Session::new(scope, caps, self.consent.clone(), cua, opener));
        let gate = self.gate.lock().unwrap();
        // 等 Tower 回复期间访客点了「不连了」或断开：这条迟到的连接只通知 Tower 收掉，不装回来
        if self.epoch.load(Ordering::SeqCst) != before {
            drop(gate);
            std::thread::spawn(move || client.disconnect(&conn));
            return Err("连接已取消".into());
        }
        let epoch = self.epoch.fetch_add(1, Ordering::SeqCst) + 1;
        *self.session.lock().unwrap() = Some(sess.clone());
        *self.conn.lock().unwrap() = conn.clone();
        *self.phase.lock().unwrap() = "connected".into();
        self.set_err("");
        drop(gate);
        let me = self.clone();
        std::thread::spawn(move || me.poll_loop(client, conn, sess, epoch, info));
        Ok(())
    }

    fn poll_loop(self: Arc<Self>, client: Arc<Client>, mut conn: String, sess: Arc<Session>, epoch: u64, info: Value) {
        let (mut fails, mut rejoin) = (0, false);
        while self.epoch.load(Ordering::SeqCst) == epoch {
            if rejoin {
                // Tower 重启过：钥匙还在，用原来的开放范围重新登记，本机的会话、勾选和操控状态都不变
                match client.reconnect(&info) {
                    Ok(Ok(c)) => {
                        let _gate = self.gate.lock().unwrap();
                        if self.epoch.load(Ordering::SeqCst) != epoch {
                            drop(_gate);
                            client.disconnect(&c);
                            return;
                        }
                        *self.conn.lock().unwrap() = c.clone();
                        conn = c;
                        rejoin = false;
                        fails = 0;
                        sess.note("重新连上 Tower", "", &json!({"ok": true}));
                    }
                    Ok(Err(msg)) => {
                        self.drop_session(Some(epoch), &format!("连接已结束：{msg}"));
                        return;
                    }
                    Err(e) => {
                        fails += 1;
                        if fails >= MAX_FAILS {
                            self.drop_session(Some(epoch), &format!("网络断了太久，已断开：{e}"));
                            return;
                        }
                        std::thread::sleep(Duration::from_secs(2));
                    }
                }
                continue;
            }
            match client.poll(&conn) {
                Ok(Poll::Job(job)) => {
                    fails = 0;
                    let (c, s, cn) = (client.clone(), sess.clone(), conn.clone());
                    std::thread::spawn(move || {
                        let payload = s.handle(job["op"].as_str().unwrap_or(""), &job["args"]);
                        if let Err(e) = c.result(&cn, job["id"].as_str().unwrap_or(""), &payload) {
                            s.note("回传结果", "", &json!({"ok": false, "error": "undelivered", "detail": e}));
                        }
                    });
                }
                Ok(Poll::Idle) => fails = 0,
                Ok(Poll::Reconnect) => rejoin = true,
                Ok(Poll::Gone(msg)) => {
                    self.drop_session(Some(epoch), &format!("连接已结束：{msg}"));
                    return;
                }
                Err(e) => {
                    fails += 1;
                    if fails >= MAX_FAILS {
                        self.drop_session(Some(epoch), &format!("网络断了太久，已断开：{e}"));
                        return;
                    }
                    std::thread::sleep(Duration::from_secs(2));
                }
            }
        }
    }

    /// only：只在仍是这一代连接时才清（旧轮询线程用）；None 为本机主动断开。返回被取下的连接。
    fn drop_session(&self, only: Option<u64>, why: &str) -> Option<(Arc<Client>, String)> {
        let gate = self.gate.lock().unwrap();
        if only.is_some_and(|e| self.epoch.load(Ordering::SeqCst) != e) {
            return None;
        }
        self.epoch.fetch_add(1, Ordering::SeqCst);
        let sess = self.session.lock().unwrap().take();
        let client = self.client.lock().unwrap().take();
        let conn = std::mem::take(&mut *self.conn.lock().unwrap());
        *self.phase.lock().unwrap() = "idle".into();
        self.set_err(why);
        drop(gate);
        if let Some(s) = sess {
            s.stop_all();
        }
        client.map(|c| (c, conn))
    }

    /// 先在本机停下并取下连接，再通知 Tower（限时、不阻塞界面）。wait：退出时等它发完；便携版退出同时吊销服务端钥匙。
    pub fn disconnect(&self, wait: bool) {
        let revoke = self.is_portable() && wait;
        if let Some((c, conn)) = self.drop_session(None, "已断开") {
            let t = std::thread::spawn(move || c.disconnect_with_revoke(&conn, revoke));
            if wait {
                let _ = t.join();
            }
        }
    }

    /// 紧急停止：不依赖网络，本机直接结束命令、操控进程和独立浏览器，拒绝所有待确认。
    pub fn stop(&self) {
        if let Some(s) = self.session.lock().unwrap().clone() {
            s.stop_all();
        }
        self.consent.deny_all();
        self.stopped_note.store(true, Ordering::SeqCst);
    }

    pub fn set_auto(&self, on: bool) {
        if let Some(s) = self.session.lock().unwrap().as_ref() {
            s.auto.store(on, Ordering::SeqCst);
        }
    }

    pub fn installed_apps(&self) -> Result<Vec<AppPick>, String> {
        Cua::new(self.cua_exe.lock().unwrap().clone(), self.cua_home.lock().unwrap().clone()).installed_apps()
    }

    pub fn start_control(&self, apps: Vec<AppPick>) -> Result<(), String> {
        let s = self.session.lock().unwrap().clone().ok_or("还没连接")?;
        if !s.caps.iter().any(|c| c == "control") {
            return Err("连接时没有勾选「操控软件」".into());
        }
        let epoch = s.control_epoch().ok_or("操控组件不可用")?; // 等锁前记下，期间按停止则不启动
        let mut g = s.cua.lock().unwrap();
        if s.control_epoch() != Some(epoch) {
            return Err("已停止".into());
        }
        g.as_mut().ok_or("操控组件不可用")?.start_desktop(apps, epoch)
    }

    pub fn permissions(&self) -> Result<Value, String> {
        Cua::new(self.cua_exe.lock().unwrap().clone(), self.cua_home.lock().unwrap().clone()).permissions()
    }

    pub fn controlling(&self) -> bool {
        self.session.lock().unwrap().as_ref().is_some_and(|s| s.cua.lock().unwrap().as_ref().is_some_and(|c| c.desktop_on() || c.web_on()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stale_poller_cannot_drop_new_connection() {
        let app = App::default();
        *app.phase.lock().unwrap() = "connected".into();
        app.epoch.store(5, Ordering::SeqCst);
        assert!(app.drop_session(Some(4), "旧线程").is_none());
        assert_eq!(*app.phase.lock().unwrap(), "connected", "新连接不受影响");
        app.drop_session(Some(5), "本代结束");
        assert_eq!(*app.phase.lock().unwrap(), "idle");
    }

    #[test]
    fn rejoins_after_tower_restart() {
        use std::io::Write;
        let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = l.local_addr().unwrap().port();
        let acts = Arc::new(Mutex::new(Vec::<String>::new()));
        let h = acts.clone();
        std::thread::spawn(move || {
            let mut polls = 0;
            loop {
                let Ok((mut s, _)) = l.accept() else { return };
                let req = crate::core::client::tests::read_request(&mut s);
                let act = req.split_whitespace().nth(1).unwrap_or("").rsplit('/').next().unwrap_or("").to_string();
                let n = { let mut g = h.lock().unwrap(); g.push(act.clone()); g.iter().filter(|a| *a == "connect").count() };
                let (code, body) = match act.as_str() {
                    "claim" => ("200 OK", format!(r#"{{"ok":true,"key":"{}","title":"t"}}"#, "k".repeat(40))),
                    "connect" => ("200 OK", format!(r#"{{"ok":true,"conn":"c{n}"}}"#)),
                    "poll" => {
                        polls += 1;
                        if polls == 1 { ("409 Conflict", r#"{"ok":false,"reconnect":true}"#.to_string()) } else { std::thread::sleep(Duration::from_millis(200)); ("200 OK", r#"{"ok":true,"job":null}"#.to_string()) }
                    }
                    _ => ("200 OK", r#"{"ok":true}"#.to_string()),
                };
                let _ = write!(s, "HTTP/1.1 {code}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
            }
        });
        let app = Arc::new(App::default());
        app.open_link(&format!("tower-visitor://pair?host=127.0.0.1:{port}&code=abcdefghijkl"));
        app.connect(vec![], false, vec![], Box::new(|_: &str| Ok(()))).unwrap();
        let t = std::time::Instant::now();
        while *app.conn.lock().unwrap() != "c2" {
            assert!(t.elapsed() < Duration::from_secs(5), "应自动重连拿到新连接号，实际 {:?}", acts.lock().unwrap());
            std::thread::sleep(Duration::from_millis(50));
        }
        assert_eq!(*app.phase.lock().unwrap(), "connected");
        app.disconnect(false);
    }

    #[test]
    fn same_link_delivered_twice_claims_once() {
        use std::io::Write;
        let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = l.local_addr().unwrap().port();
        let hits = Arc::new(Mutex::new(0));
        let h = hits.clone();
        std::thread::spawn(move || {
            for i in 0..2 {
                let Ok((mut s, _)) = l.accept() else { return };
                crate::core::client::tests::read_request(&mut s);
                *h.lock().unwrap() += 1;
                let body = if i == 0 { format!(r#"{{"ok":true,"key":"{}","title":"t"}}"#, "k".repeat(40)) } else { r#"{"ok":false,"error":"配对码无效"}"#.to_string() };
                let code = if i == 0 { "200 OK" } else { "403 Forbidden" };
                let _ = write!(s, "HTTP/1.1 {code}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
            }
        });
        let app = Arc::new(App::default());
        let url = format!("tower-visitor://pair?host=127.0.0.1:{port}&code=abcdefghijkl");
        let (a1, a2, u1, u2) = (app.clone(), app.clone(), url.clone(), url.clone());
        let t1 = std::thread::spawn(move || a1.open_link(&u1));
        let t2 = std::thread::spawn(move || a2.open_link(&u2));
        t1.join().unwrap();
        t2.join().unwrap();
        assert_eq!(*app.phase.lock().unwrap(), "confirm");
        assert_eq!(*app.error.lock().unwrap(), "");
        assert_eq!(*hits.lock().unwrap(), 1, "同一个配对码只兑换一次");
    }

    #[test]
    fn late_connect_after_cancel_is_dropped() {
        use std::io::Write;
        let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = l.local_addr().unwrap().port();
        let hits = Arc::new(Mutex::new(Vec::<String>::new()));
        let h = hits.clone();
        std::thread::spawn(move || {
            for _ in 0..3 {
                let Ok((mut s, _)) = l.accept() else { return };
                let head = crate::core::client::tests::read_request(&mut s);
                let act = head.split_whitespace().nth(1).unwrap_or("").rsplit('/').next().unwrap_or("").to_string();
                h.lock().unwrap().push(act.clone());
                let body = match act.as_str() {
                    "claim" => format!(r#"{{"ok":true,"key":"{}","title":"t"}}"#, "k".repeat(40)),
                    "connect" => { std::thread::sleep(Duration::from_millis(600)); r#"{"ok":true,"conn":"c1"}"#.to_string() }
                    _ => r#"{"ok":true}"#.to_string(),
                };
                let _ = write!(s, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
            }
        });
        let app = Arc::new(App::default());
        app.open_link(&format!("tower-visitor://pair?host=127.0.0.1:{port}&code=abcdefghijkl"));
        assert_eq!(*app.phase.lock().unwrap(), "confirm");
        let a2 = app.clone();
        let t = std::thread::spawn(move || a2.connect(vec![], false, vec![], Box::new(|_: &str| Ok(()))));
        std::thread::sleep(Duration::from_millis(200));
        app.disconnect(false); // 访客在等回复时点了「不连了」
        assert_eq!(t.join().unwrap(), Err("连接已取消".to_string()));
        assert_eq!(*app.phase.lock().unwrap(), "idle");
        assert!(app.session.lock().unwrap().is_none());
        std::thread::sleep(Duration::from_millis(300));
        assert!(hits.lock().unwrap().iter().any(|a| a == "disconnect"), "迟到的连接要通知 Tower 收掉");
    }

    #[test]
    fn state_does_not_wait_for_busy_control() {
        let app = Arc::new(App::default());
        let consent = Arc::new(crate::core::consent::Consent::default());
        let scope = Scope::new(&[], false).unwrap();
        let sess = Arc::new(Session::new(scope, vec!["control".into()], consent, None, Box::new(|_: &str| Ok(()))));
        *app.session.lock().unwrap() = Some(sess.clone());
        let held = sess.cua.lock().unwrap(); // 模拟操控调用卡住持锁
        let (a2, (tx, rx)) = (app.clone(), std::sync::mpsc::channel());
        std::thread::spawn(move || { let _ = tx.send(a2.state()); });
        assert!(rx.recv_timeout(Duration::from_secs(2)).is_ok(), "界面刷新不应等操控锁");
        drop(held);
    }

    #[test]
    fn portable_exit_revokes_and_cleans_temp_dir() {
        use std::io::Write;
        let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = l.local_addr().unwrap().port();
        let last_body = Arc::new(Mutex::new(String::new()));
        let b = last_body.clone();
        std::thread::spawn(move || {
            for _ in 0..3 {
                let Ok((mut s, _)) = l.accept() else { return };
                let req = crate::core::client::tests::read_request(&mut s);
                let act = req.split_whitespace().nth(1).unwrap_or("").rsplit('/').next().unwrap_or("").to_string();
                if act == "disconnect" {
                    *b.lock().unwrap() = req.split("\r\n\r\n").nth(1).unwrap_or("").to_string();
                }
                let body = match act.as_str() {
                    "claim" => format!(r#"{{"ok":true,"key":"{}","title":"t"}}"#, "k".repeat(40)),
                    "connect" => r#"{"ok":true,"conn":"c1"}"#.to_string(),
                    _ => r#"{"ok":true}"#.to_string(),
                };
                let _ = write!(s, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
            }
        });
        let tmp = std::env::temp_dir().join(format!("tvh-port-test-{}", std::process::id()));
        std::fs::create_dir_all(&tmp).unwrap();
        std::fs::write(tmp.join("x"), "1").unwrap();
        let app = Arc::new(App::default());
        app.set_portable(true);
        app.set_temp_dir(tmp.clone());
        assert_eq!(app.state()["portable"], true);
        app.open_input(&format!("tower-visitor://pair?host=127.0.0.1:{port}&code=abcdefghijkl")).unwrap();
        app.connect(vec![], false, vec![], Box::new(|_: &str| Ok(()))).unwrap();
        app.disconnect(true);
        app.cleanup_portable();
        let sent: Value = serde_json::from_str(&last_body.lock().unwrap()).unwrap_or_default();
        assert_eq!(sent["revoke"], true, "便携版退出应吊销服务端钥匙: {sent}");
        assert!(!tmp.exists(), "便携版退出应删除临时目录");
    }
}
