//! 无界面联调：headless <base> <配对码> <文件夹>。自动同意所有请求，处理到被断开为止。只用于开发联调。
use serde_json::json;
use std::sync::Arc;
use std::sync::atomic::Ordering;
use visitor_helper_lib::core::{client::{Client, Poll}, consent::Consent, scope::Scope, session::Session};

fn main() {
    let a: Vec<String> = std::env::args().collect();
    let (c, title) = Client::claim(&a[1], &a[2]).expect("claim");
    eprintln!("配对成功：{title}");
    let scope = Scope::new(&[a[3].clone().into()], false).unwrap();
    let caps: Vec<String> = ["files", "write", "run", "open"].iter().map(|s| s.to_string()).collect();
    let conn = c.connect(&json!({"os": if cfg!(windows) {"windows"} else {"macos"}, "roots": scope.names(), "full": false, "caps": caps})).expect("connect");
    let consent = Arc::new(Consent::default());
    let s = Arc::new(Session::new(scope, caps, consent.clone(), None, Box::new(|t: &str| { eprintln!("打开 {t}"); Ok(()) })));
    s.auto.store(true, Ordering::SeqCst);
    let cs = consent.clone();
    std::thread::spawn(move || loop {
        for p in cs.pending() { eprintln!("同意框：{} | {}", p.title, p.detail.lines().next().unwrap_or("")); cs.decide(p.id, !p.detail.contains("拒绝我")); }
        std::thread::sleep(std::time::Duration::from_millis(50));
    });
    let c = Arc::new(c);
    loop {
        match c.poll(&conn) {
            Ok(Poll::Job(job)) => {
                let (c2, s2, cn) = (c.clone(), s.clone(), conn.clone());
                std::thread::spawn(move || {
                    let r = s2.handle(job["op"].as_str().unwrap_or(""), &job["args"]);
                    c2.result(&cn, job["id"].as_str().unwrap(), &r).unwrap();
                });
            }
            Ok(Poll::Idle) => {}
            Ok(Poll::Gone(m)) => { eprintln!("结束：{m}"); break; }
            Err(e) => { eprintln!("轮询出错：{e}"); std::thread::sleep(std::time::Duration::from_secs(1)); }
        }
    }
    for l in s.log() { eprintln!("记录：{} {} {}", l.what, l.target, l.result); }
}
