//! cua-driver 子进程管理：启动、带时限的单次调用、整树结束，以及不经操控锁的紧急停止（Killer）。
use serde_json::{json, Value};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

pub const SESSION: &str = "visitor";
/// 单次操控调用的上限；外部组件卡住也不会让停止、断开一直等
pub const CALL_LIMIT: Duration = Duration::from_secs(60);

pub fn rand_tag() -> String {
    let mut b = [0u8; 6];
    let _ = getrandom::fill(&mut b);
    b.iter().map(|x| format!("{x:02x}")).collect()
}

/// 记下所有操控相关进程；紧急停止只碰这里，不用等正在进行的操控调用放锁。
#[derive(Default)]
pub struct Killer {
    /// (停止代次, 登记的进程)；停止时代次加一，按旧代次登记的进程立即回收
    pids: Mutex<(u64, Vec<u32>)>,
    stopped: AtomicBool,
}

impl Killer {
    pub fn epoch(&self) -> u64 {
        self.pids.lock().unwrap().0
    }

    /// 按启动时的代次登记；期间已紧急停止则立即结束它并返回 false。
    pub fn add_if(&self, pid: u32, epoch: u64) -> bool {
        let mut g = self.pids.lock().unwrap();
        if g.0 != epoch {
            drop(g);
            kill_tree(pid);
            return false;
        }
        g.1.push(pid);
        true
    }

    pub fn forget(&self, pid: u32) {
        self.pids.lock().unwrap().1.retain(|p| *p != pid);
    }

    pub fn kill_all(&self) {
        self.stopped.store(true, Ordering::SeqCst);
        let pids = {
            let mut g = self.pids.lock().unwrap();
            g.0 += 1;
            std::mem::take(&mut g.1)
        };
        for p in pids {
            kill_tree(p);
        }
    }

    /// 停止后第一次调用返回 true（由持锁方据此清理状态）。
    pub fn take_stopped(&self) -> bool {
        self.stopped.swap(false, Ordering::SeqCst)
    }
}

pub struct Driver {
    child: Child,
    pub sock: String,
    killer: Arc<Killer>,
}

impl Drop for Driver {
    fn drop(&mut self) {
        self.killer.forget(self.child.id());
        let _ = self.child.kill();
        let _ = self.child.wait();
        #[cfg(unix)]
        let _ = std::fs::remove_file(&self.sock);
    }
}

pub fn base_cmd(exe: &Path, home: &Path) -> Command {
    let mut c = Command::new(exe);
    for (k, v) in [("CUA_DRIVER_RS_TELEMETRY_ENABLED", "false"), ("CUA_TELEMETRY_ENABLED", "false"), ("CUA_DRIVER_RS_UPDATE_CHECK", "false"), ("CUA_DRIVER_EMBEDDED", "1")] {
        c.env(k, v);
    }
    c.env("CUA_DRIVER_RS_HOME", home).env("CUA_DRIVER_HOME", home).env_remove("CUA_DRIVER_POLICY_FILE");
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000);
    }
    c
}

fn sock_name() -> String {
    if cfg!(windows) { format!(r"\\.\pipe\tower-visitor-{}", rand_tag()) } else { format!("/tmp/tvh-{}.sock", rand_tag()) }
}

/// epoch：请求开始（排队等锁之前）取得的停止代次；期间按过停止，组件起来即回收。
pub fn spawn(exe: &Path, home: &Path, args: &[&str], policy: Option<&Path>, killer: &Arc<Killer>, epoch: u64) -> Result<Driver, String> {
    let sock = sock_name();
    let mut c = base_cmd(exe, home);
    c.arg("serve").arg("--embedded").arg("--socket").arg(&sock).args(args);
    if let Some(p) = policy {
        c.env("CUA_DRIVER_POLICY_FILE", p);
    }
    let log = std::fs::File::create(home.join(format!("driver-{}.log", rand_tag()))).map_err(|e| e.to_string())?;
    c.stdin(Stdio::null()).stdout(log.try_clone().map_err(|e| e.to_string())?).stderr(log);
    let child = c.spawn().map_err(|e| format!("操控组件启动失败：{e}"))?;
    let pid = child.id();
    let mut d = Driver { child, sock, killer: killer.clone() };
    if !killer.add_if(pid, epoch) {
        return Err("stopped".into()); // 启动途中访客按了停止
    }
    for _ in 0..100 {
        if let Ok(Some(st)) = d.child.try_wait() {
            return Err(format!("操控组件启动后退出（{st}）"));
        }
        if call(exe, home, &d.sock, "start_session", &json!({"session": SESSION}), None, Duration::from_secs(5)).is_ok() {
            return Ok(d);
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    Err("操控组件启动超时".into()) // d 析构时结束进程
}

/// 一次调用。shot：截图由调用端写到这个文件（受限模式不接受服务端写文件路径）。超时即结束这次调用进程。
pub fn call(exe: &Path, home: &Path, sock: &str, tool: &str, args: &Value, shot: Option<&Path>, limit: Duration) -> Result<Value, String> {
    let mut c = base_cmd(exe, home);
    c.arg("call").arg("--socket").arg(sock);
    if let Some(f) = shot {
        c.arg("--screenshot-out-file").arg(f);
    }
    let mut child = c.arg(tool).arg(args.to_string()).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped())
        .spawn().map_err(|e| e.to_string())?;
    let read = |r: Option<Box<dyn Read + Send>>| std::thread::spawn(move || {
        let mut s = Vec::new();
        if let Some(mut r) = r {
            let _ = r.read_to_end(&mut s);
        }
        s
    });
    let (o, e) = (read(child.stdout.take().map(|x| Box::new(x) as _)), read(child.stderr.take().map(|x| Box::new(x) as _)));
    let end = Instant::now() + limit;
    let status = loop {
        if let Some(st) = child.try_wait().map_err(|e| e.to_string())? {
            break st;
        }
        if Instant::now() > end {
            let _ = child.kill();
            let _ = child.wait();
            return Err("操控组件没有响应，已中止这次操作".into());
        }
        std::thread::sleep(Duration::from_millis(20));
    };
    // 继承了输出管道的子进程可能不退：读流收尾与调用共用同一截止时间
    while !(o.is_finished() && e.is_finished()) {
        if Instant::now() > end {
            return Err("操控组件没有响应，已中止这次操作".into());
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    let (out, err) = (o.join().unwrap_or_default(), e.join().unwrap_or_default());
    let text = String::from_utf8_lossy(if out.is_empty() { &err } else { &out }).to_string();
    let v: Value = serde_json::from_str(text.trim()).unwrap_or_else(|_| json!({"message": text.trim()}));
    if status.success() && v["status"] != "refused" {
        Ok(v)
    } else {
        Err(v["refusal"]["message"].as_str().or(v["message"].as_str()).unwrap_or("操控失败").chars().take(500).collect())
    }
}

/// 进程号 -> 能否在访客勾选的软件里找到。
pub fn pids_of(path: &str) -> Vec<u32> {
    let mut sys = sysinfo::System::new();
    sys.refresh_processes(sysinfo::ProcessesToUpdate::All, true);
    let want = PathBuf::from(path);
    sys.processes().iter().filter(|(_, p)| p.exe().is_some_and(|e| if cfg!(windows) {
        e.to_string_lossy().eq_ignore_ascii_case(path)
    } else {
        e.starts_with(&want)
    })).map(|(pid, _)| pid.as_u32()).collect()
}

/// 结束进程及其所有子进程（独立浏览器会开很多子进程）。
pub fn kill_tree(root: u32) {
    let mut sys = sysinfo::System::new();
    sys.refresh_processes(sysinfo::ProcessesToUpdate::All, true);
    let mut todo = vec![sysinfo::Pid::from_u32(root)];
    let mut all = Vec::new();
    while let Some(p) = todo.pop() {
        all.push(p);
        todo.extend(sys.processes().iter().filter(|(_, q)| q.parent() == Some(p)).map(|(c, _)| *c));
    }
    for p in all.iter().rev() {
        if let Some(q) = sys.process(*p) {
            q.kill();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// 假组件：一个只会睡觉的程序，模拟卡死的 cua-driver。
    fn hung() -> (PathBuf, PathBuf) {
        let d = std::env::temp_dir().join(format!("tvh-hung-{}-{:?}", std::process::id(), std::thread::current().id()));
        std::fs::create_dir_all(&d).unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let f = d.join("fake.sh");
            std::fs::write(&f, "#!/bin/sh\nsleep 30\n").unwrap();
            std::fs::set_permissions(&f, std::fs::Permissions::from_mode(0o755)).unwrap();
            (f, d)
        }
        #[cfg(windows)]
        {
            let f = d.join("fake.cmd");
            std::fs::write(&f, "@ping -n 30 127.0.0.1 >nul\r\n").unwrap();
            (f, d)
        }
    }

    #[test]
    fn hung_call_times_out() {
        let (exe, home) = hung();
        let t = Instant::now();
        assert!(call(&exe, &home, "x", "get_window_state", &json!({}), None, Duration::from_millis(500)).is_err());
        assert!(t.elapsed() < Duration::from_secs(5));
    }

    #[test]
    fn killer_stops_registered_processes_without_lock() {
        let (exe, _) = hung();
        let mut c = Command::new(&exe);
        let mut child = c.spawn().unwrap();
        let k = Killer::default();
        assert!(k.add_if(child.id(), k.epoch()));
        k.kill_all();
        let t = Instant::now();
        while child.try_wait().unwrap().is_none() {
            assert!(t.elapsed() < Duration::from_secs(5), "进程应被结束");
            std::thread::sleep(Duration::from_millis(20));
        }
        assert!(k.take_stopped() && !k.take_stopped());
    }

    #[test]
    fn late_registration_after_stop_is_reaped() {
        let (exe, _) = hung();
        let k = Killer::default();
        let epoch = k.epoch(); // 启动开始
        let mut child = Command::new(&exe).spawn().unwrap();
        k.kill_all(); // 启动途中按了停止
        assert!(!k.add_if(child.id(), epoch), "迟到的登记应被拒并回收");
        let t = Instant::now();
        while child.try_wait().unwrap().is_none() {
            assert!(t.elapsed() < Duration::from_secs(5), "迟到进程应被结束");
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    #[cfg(unix)]
    #[test]
    fn inherited_pipe_does_not_outlive_limit() {
        let d = std::env::temp_dir().join(format!("tvh-pipe-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        use std::os::unix::fs::PermissionsExt;
        let f = d.join("fake.sh");
        std::fs::write(&f, "#!/bin/sh\n(sleep 20) &\necho '{}'\n").unwrap(); // 自己马上退，孙进程占着输出
        std::fs::set_permissions(&f, std::fs::Permissions::from_mode(0o755)).unwrap();
        let t = Instant::now();
        let _ = call(&f, &d, "x", "t", &json!({}), None, Duration::from_millis(800));
        assert!(t.elapsed() < Duration::from_secs(4));
    }
}
