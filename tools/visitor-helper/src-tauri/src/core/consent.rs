//! 本机同意框队列：工作线程提出请求后阻塞等待，界面列出待处理项由访客点「允许 / 拒绝」。
//! 5 分钟没人处理按拒绝；断开连接或紧急停止时全部按拒绝。网页和 Tower 都碰不到这里，只有本机界面能决定。
use serde::Serialize;
use std::collections::HashMap;
use std::sync::{Condvar, Mutex};
use std::time::{Duration, Instant};

pub const WAIT: Duration = Duration::from_secs(300);

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Decision {
    Yes,
    No,
    Expired,
}

#[derive(Debug, Clone, Serialize)]
pub struct Ask {
    pub id: u64,
    /// 写文件 / 跑命令 / 打开 / 敏感点击……
    pub kind: String,
    pub title: String,
    /// 差异、完整命令等
    pub detail: String,
    pub left_secs: u64,
}

#[derive(Default)]
struct State {
    next: u64,
    open: HashMap<u64, (Ask, Instant, Option<Decision>)>,
}

#[derive(Default)]
pub struct Consent {
    s: Mutex<State>,
    cv: Condvar,
    notify: Mutex<Option<Box<dyn Fn() + Send>>>,
}

impl Consent {
    pub fn on_change(&self, f: impl Fn() + Send + 'static) {
        *self.notify.lock().unwrap() = Some(Box::new(f));
    }

    fn changed(&self) {
        if let Some(f) = self.notify.lock().unwrap().as_ref() {
            f();
        }
    }

    /// 阻塞直到访客决定或超时。
    pub fn ask(&self, kind: &str, title: &str, detail: &str, wait: Duration) -> Decision {
        let id = {
            let mut s = self.s.lock().unwrap();
            s.next += 1;
            let id = s.next;
            let a = Ask { id, kind: kind.into(), title: title.into(), detail: detail.into(), left_secs: wait.as_secs() };
            s.open.insert(id, (a, Instant::now() + wait, None));
            id
        };
        self.changed();
        let mut s = self.s.lock().unwrap();
        let out = loop {
            let (_, end, dec) = s.open.get(&id).cloned().expect("请求只由本函数移除");
            if let Some(d) = dec {
                break d;
            }
            let now = Instant::now();
            if now >= end {
                break Decision::Expired;
            }
            s = self.cv.wait_timeout(s, end - now).unwrap().0;
        };
        s.open.remove(&id);
        drop(s);
        self.changed();
        out
    }

    pub fn pending(&self) -> Vec<Ask> {
        let s = self.s.lock().unwrap();
        let now = Instant::now();
        let mut v: Vec<Ask> = s.open.values().filter(|(_, _, d)| d.is_none())
            .map(|(a, end, _)| Ask { left_secs: end.saturating_duration_since(now).as_secs(), ..a.clone() }).collect();
        v.sort_by_key(|a| a.id);
        v
    }

    pub fn decide(&self, id: u64, yes: bool) -> bool {
        let mut s = self.s.lock().unwrap();
        let Some(e) = s.open.get_mut(&id) else { return false };
        if e.2.is_some() {
            return false;
        }
        e.2 = Some(if yes { Decision::Yes } else { Decision::No });
        self.cv.notify_all();
        true
    }

    /// 断开或紧急停止：所有没处理的都按拒绝。
    pub fn deny_all(&self) {
        let mut s = self.s.lock().unwrap();
        for e in s.open.values_mut() {
            e.2.get_or_insert(Decision::No);
        }
        self.cv.notify_all();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;

    #[test]
    fn decide_and_expire() {
        let c = Arc::new(Consent::default());
        let c2 = c.clone();
        let t = std::thread::spawn(move || c2.ask("run", "跑命令", "git status", Duration::from_secs(5)));
        while c.pending().is_empty() {
            std::thread::sleep(Duration::from_millis(5));
        }
        let id = c.pending()[0].id;
        assert!(c.decide(id, true));
        assert!(!c.decide(id, false), "决定过不能改");
        assert_eq!(t.join().unwrap(), Decision::Yes);
        assert_eq!(c.ask("write", "x", "", Duration::from_millis(30)), Decision::Expired);
        assert!(c.pending().is_empty());
    }

    #[test]
    fn deny_all_releases_waiters() {
        let c = Arc::new(Consent::default());
        let hs: Vec<_> = (0..3).map(|_| { let c = c.clone(); std::thread::spawn(move || c.ask("open", "x", "", Duration::from_secs(5))) }).collect();
        while c.pending().len() < 3 {
            std::thread::sleep(Duration::from_millis(5));
        }
        c.deny_all();
        assert!(hs.into_iter().all(|h| h.join().unwrap() == Decision::No));
    }
}
