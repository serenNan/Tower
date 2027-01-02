//! 在访客电脑上跑命令：参数数组直接执行（不经 shell），或访客同意后整条交给系统 shell。
//! 有超时和每路 64KB 输出上限；超时、取消或断开时结束整个进程树（Windows 作业对象，Mac 进程组）。
use super::text::decode_output;
use serde_json::{json, Value};
use std::io::Read;
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

pub const MAX_OUT: usize = 64 << 10;

pub fn shell_command(cmd: &str) -> Command {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let mut c = Command::new("cmd.exe");
        c.raw_arg("/D /S /C \"").raw_arg(cmd).raw_arg("\"");
        c
    }
    #[cfg(not(windows))]
    {
        let mut c = Command::new("/bin/sh");
        c.arg("-c").arg(cmd);
        c
    }
}

struct Tree {
    #[cfg(windows)]
    job: isize,
    #[cfg(unix)]
    pgid: i32,
}

impl Tree {
    /// 子进程以挂起状态创建：先绑进作业再恢复运行，它派生的所有进程都在作业里。任何一步失败都返回错误，由调用方结束子进程。
    #[cfg(windows)]
    fn attach(child: &Child) -> Result<Tree, String> {
        use std::os::windows::io::AsRawHandle;
        use windows_sys::Win32::System::JobObjects::*;
        // SAFETY: 标准作业对象用法；句柄失败时立即关闭。
        unsafe {
            let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if job.is_null() {
                return Err("无法创建进程组".into());
            }
            let tree = Tree { job: job as isize };
            let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            if SetInformationJobObject(job, JobObjectExtendedLimitInformation, &info as *const _ as _, std::mem::size_of_val(&info) as u32) == 0
                || AssignProcessToJobObject(job, child.as_raw_handle() as _) == 0
            {
                return Err("无法把命令放进进程组".into());
            }
            resume(child.id())?;
            Ok(tree)
        }
    }

    #[cfg(unix)]
    fn attach(child: &Child) -> Result<Tree, String> {
        Ok(Tree { pgid: child.id() as i32 })
    }

    fn kill(&self) {
        #[cfg(windows)]
        // SAFETY: 句柄由 attach 创建且未关闭。
        unsafe {
            windows_sys::Win32::System::JobObjects::TerminateJobObject(self.job as _, 1);
        }
        #[cfg(unix)]
        // SAFETY: 子进程以自己为组长启动，向整组发信号。
        unsafe {
            libc::killpg(self.pgid, libc::SIGKILL);
        }
    }
}

/// 恢复挂起创建的进程的主线程。
#[cfg(windows)]
fn resume(pid: u32) -> Result<(), String> {
    use windows_sys::Win32::Foundation::{CloseHandle, INVALID_HANDLE_VALUE};
    use windows_sys::Win32::System::Diagnostics::ToolHelp::*;
    use windows_sys::Win32::System::Threading::{OpenThread, ResumeThread, THREAD_SUSPEND_RESUME};
    // SAFETY: 遍历线程快照，只恢复属于该进程的线程；句柄用完即关。
    unsafe {
        let snap = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
        if snap == INVALID_HANDLE_VALUE {
            return Err("无法启动命令".into());
        }
        let mut te: THREADENTRY32 = std::mem::zeroed();
        te.dwSize = std::mem::size_of::<THREADENTRY32>() as u32;
        let mut resumed = false;
        let mut more = Thread32First(snap, &mut te) != 0;
        while more {
            if te.th32OwnerProcessID == pid {
                let h = OpenThread(THREAD_SUSPEND_RESUME, 0, te.th32ThreadID);
                if !h.is_null() {
                    resumed |= ResumeThread(h) != u32::MAX;
                    CloseHandle(h);
                }
            }
            more = Thread32Next(snap, &mut te) != 0;
        }
        CloseHandle(snap);
        if resumed { Ok(()) } else { Err("无法启动命令".into()) }
    }
}

impl Drop for Tree {
    fn drop(&mut self) {
        #[cfg(windows)]
        // SAFETY: 关闭作业句柄；KILL_ON_JOB_CLOSE 会顺带结束残留进程。
        unsafe {
            windows_sys::Win32::Foundation::CloseHandle(self.job as _);
        }
    }
}

fn pump(mut r: impl Read + Send + 'static, buf: Arc<Mutex<(Vec<u8>, bool)>>) -> std::thread::JoinHandle<()> {
    std::thread::spawn(move || {
        let mut chunk = [0u8; 8192];
        while let Ok(n) = r.read(&mut chunk) {
            if n == 0 {
                break;
            }
            let mut b = buf.lock().unwrap();
            let room = MAX_OUT.saturating_sub(b.0.len());
            b.0.extend_from_slice(&chunk[..n.min(room)]);
            if n > room {
                b.1 = true;
            }
        }
    })
}

/// 跑一条命令 -> {code, stdout, stderr, truncated, timed_out, ms}。cancel 置位时立即结束进程树。
pub fn run(argv: &[String], shell: bool, cwd: Option<&Path>, timeout: Duration, cancel: &AtomicBool) -> Result<Value, String> {
    let mut cmd = if shell {
        shell_command(argv.first().ok_or("空命令")?)
    } else {
        let mut c = Command::new(argv.first().ok_or("空命令")?);
        c.args(&argv[1..]);
        c
    };
    cmd.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    if let Some(d) = cwd {
        cmd.current_dir(d);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000 | 0x0000_0004); // CREATE_NO_WINDOW | CREATE_SUSPENDED
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    let start = Instant::now();
    let mut child = cmd.spawn().map_err(|e| format!("启动失败：{e}"))?;
    let tree = match Tree::attach(&child) {
        Ok(t) => t,
        Err(e) => {
            let _ = child.kill();
            let _ = child.wait();
            return Err(e);
        }
    };
    let out = Arc::new(Mutex::new((Vec::new(), false)));
    let err = Arc::new(Mutex::new((Vec::new(), false)));
    let pumps = [pump(child.stdout.take().unwrap(), out.clone()), pump(child.stderr.take().unwrap(), err.clone())];
    let (mut code, mut timed_out) = (None, false);
    loop {
        if let Some(st) = child.try_wait().map_err(|e| e.to_string())? {
            code = st.code();
            break;
        }
        if start.elapsed() > timeout || cancel.load(Ordering::SeqCst) {
            timed_out = start.elapsed() > timeout;
            tree.kill();
            let _ = child.kill();
            let _ = child.wait();
            break;
        }
        std::thread::sleep(Duration::from_millis(30));
    }
    tree.kill(); // 主进程已退出也要清掉它留下的后台子进程
    // 逃出进程组的后台进程可能一直占着输出管道：最多再等 2 秒，之后不再等读取线程
    let end = Instant::now() + Duration::from_secs(2);
    while pumps.iter().any(|p| !p.is_finished()) && Instant::now() < end {
        std::thread::sleep(Duration::from_millis(20));
    }
    let (o, e) = (out.lock().unwrap(), err.lock().unwrap());
    if cancel.load(Ordering::SeqCst) && !timed_out {
        return Err("stopped".into());
    }
    Ok(json!({"code": code, "stdout": decode_output(&o.0), "stderr": decode_output(&e.0), "truncated": o.1 || e.1,
              "timed_out": timed_out, "ms": start.elapsed().as_millis() as u64}))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sh(cmd: &str, secs: u64) -> Value {
        run(&[cmd.to_string()], true, None, Duration::from_secs(secs), &AtomicBool::new(false)).unwrap()
    }

    #[test]
    fn argv_runs_without_shell() {
        let v = run(&["echo".into(), "a;b".into()], false, None, Duration::from_secs(5), &AtomicBool::new(false));
        #[cfg(unix)]
        assert_eq!(v.unwrap()["stdout"], "a;b\n");
        #[cfg(windows)]
        let _ = v; // Windows 的 echo 是 cmd 内建命令，参数数组跑不了，属预期
    }

    #[test]
    fn output_capped_and_exit_code() {
        let v = if cfg!(windows) { sh("for /L %i in (1,1,20000) do @echo 0123456789", 30) } else { sh("yes 0123456789 | head -c 200000; exit 3", 10) };
        assert_eq!(v["truncated"], true);
        assert!(v["stdout"].as_str().unwrap().len() <= MAX_OUT);
        if cfg!(unix) {
            assert_eq!(v["code"], 3);
        }
    }

    #[cfg(windows)]
    #[test]
    fn timeout_kills_whole_tree_windows() {
        let marker = std::env::temp_dir().join(format!("tvh-grandchild-{}", std::process::id()));
        let _ = std::fs::remove_file(&marker);
        let cmd = format!("start /b cmd /c \"ping -n 3 127.0.0.1 >nul & echo x > {}\" & ping -n 30 127.0.0.1 >nul", marker.display());
        let v = sh(&cmd, 1);
        assert_eq!(v["timed_out"], true);
        std::thread::sleep(Duration::from_secs(4));
        assert!(!marker.exists(), "孙进程应随作业一起结束");
    }

    #[cfg(unix)]
    #[test]
    fn escaped_background_process_does_not_hang() {
        let t = Instant::now();
        let v = sh("perl -e 'setpgrp; sleep 20' & echo done", 10);
        assert_eq!(v["code"], 0);
        assert!(t.elapsed() < Duration::from_secs(6), "占着输出管道的逃逸进程不应让命令卡住");
    }

    #[cfg(unix)]
    #[test]
    fn timeout_kills_whole_tree() {
        let marker = std::env::temp_dir().join(format!("tvh-grandchild-{}", std::process::id()));
        let _ = std::fs::remove_file(&marker);
        let cmd = format!("(sleep 2; touch {}) & sleep 30", marker.display());
        let v = sh(&cmd, 1);
        assert_eq!(v["timed_out"], true);
        std::thread::sleep(Duration::from_secs(3));
        assert!(!marker.exists(), "孙进程应随进程组一起结束");
    }

    #[test]
    fn cancel_stops() {
        let flag = Arc::new(AtomicBool::new(false));
        let f = flag.clone();
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(300));
            f.store(true, Ordering::SeqCst);
        });
        let cmd = if cfg!(windows) { "ping -n 30 127.0.0.1" } else { "sleep 30" };
        let t = Instant::now();
        assert_eq!(run(&[cmd.into()], true, None, Duration::from_secs(60), &flag), Err("stopped".into()));
        assert!(t.elapsed() < Duration::from_secs(5));
    }
}
