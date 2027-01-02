//! 与 Tower 的网络往来：POST <base>/share/_helper/<动作>，除 claim 外都带 Bearer 钥匙。
//! 钥匙只在内存里；小软件退出即作废，下次要从分享页重新点连接。
use serde_json::{json, Value};
use std::time::Duration;

pub struct Client {
    base: String,
    agent: ureq::Agent,
    key: String,
}

pub enum Poll {
    Job(Value),
    Idle,
    /// 分享失效、被管理员断开或钥匙作废：不要再重试
    Gone(String),
    /// Tower 那边没有这条连接了（重启过）：钥匙仍有效，用原来的开放范围重新 connect
    Reconnect,
}

fn agent() -> ureq::Agent {
    ureq::Agent::config_builder()
        .timeout_global(Some(Duration::from_secs(45)))
        .http_status_as_error(false)
        .user_agent("TowerVisitorHelper/0.1")
        .build()
        .into()
}

fn post(agent: &ureq::Agent, url: &str, key: &str, body: &Value) -> Result<(u16, Value), String> {
    post_within(agent, url, key, body, None)
}

fn post_within(agent: &ureq::Agent, url: &str, key: &str, body: &Value, limit: Option<Duration>) -> Result<(u16, Value), String> {
    let mut req = agent.post(url);
    if limit.is_some() {
        req = req.config().timeout_global(limit).build();
    }
    if !key.is_empty() {
        req = req.header("Authorization", &format!("Bearer {key}"));
    }
    let mut resp = req.send_json(body).map_err(|e| format!("连不上 Tower：{e}"))?;
    let code = resp.status().as_u16();
    // 正文读到一半断网算网络错误（可重试），不能当成「Tower 回了空内容」
    let text = resp.body_mut().with_config().limit(16 << 20).read_to_string().map_err(|e| format!("读取 Tower 回复中断：{e}"))?;
    let v: Value = serde_json::from_str(&text).unwrap_or_else(|_| json!({}));
    Ok((code, v))
}

fn err(v: &Value, code: u16) -> String {
    v["error"].as_str().map(String::from).unwrap_or_else(|| format!("Tower 返回 {code}"))
}

impl Client {
    /// 用配对码换钥匙 -> (客户端, 会话标题)。
    pub fn claim(base: &str, code: &str) -> Result<(Client, String), String> {
        let agent = agent();
        let (st, v) = post(&agent, &format!("{base}/share/_helper/claim"), "", &json!({"code": code}))?;
        let key = v["key"].as_str().filter(|_| st == 200).ok_or_else(|| err(&v, st))?.to_string();
        let title = v["title"].as_str().unwrap_or("Tower 会话").to_string();
        Ok((Client { base: base.into(), agent, key }, title))
    }

    fn call(&self, act: &str, body: &Value) -> Result<(u16, Value), String> {
        post(&self.agent, &format!("{}/share/_helper/{act}", self.base), &self.key, body)
    }

    pub fn connect(&self, info: &Value) -> Result<String, String> {
        let (st, v) = self.call("connect", info)?;
        v["conn"].as_str().filter(|_| st == 200).map(String::from).ok_or_else(|| err(&v, st))
    }

    /// 重连用：Ok(Ok(连接号))；Ok(Err) 是 Tower 明确拒绝（不再试）；Err 是网络或服务端临时故障（可再试）。
    pub fn reconnect(&self, info: &Value) -> Result<Result<String, String>, String> {
        let (st, v) = self.call("connect", info)?;
        match (st, v["conn"].as_str()) {
            (200, Some(c)) => Ok(Ok(c.to_string())),
            (s, _) if s >= 500 => Err(err(&v, st)),
            _ => Ok(Err(err(&v, st))),
        }
    }

    pub fn poll(&self, conn: &str) -> Result<Poll, String> {
        let (st, v) = self.call("poll", &json!({"conn": conn}))?;
        match st {
            200 if v["job"].is_object() => Ok(Poll::Job(v["job"].clone())),
            200 => Ok(Poll::Idle),
            409 if v["reconnect"] == true => Ok(Poll::Reconnect),
            401 | 403 | 404 | 410 => Ok(Poll::Gone(err(&v, st))),
            _ => Err(err(&v, st)),
        }
    }

    /// 回传结果：网络或服务端临时故障按同一任务号重试（不重跑操作）；Tower 明确不收（任务已超时或连接已换）不重试。
    pub fn result(&self, conn: &str, id: &str, payload: &Value) -> Result<(), String> {
        let body = json!({"conn": conn, "id": id, "payload": payload});
        let mut last = String::new();
        for wait in [0, 1, 3] {
            std::thread::sleep(Duration::from_secs(wait));
            match self.call("result", &body) {
                Ok((200, v)) if v["ok"] == true => return Ok(()),
                Ok((st, v)) if st < 500 => return Err(format!("Tower 没有收下结果：{}", err(&v, st))),
                Ok((st, v)) => last = err(&v, st),
                Err(e) => last = e,
            }
        }
        Err(last)
    }

    pub fn disconnect(&self, conn: &str) {
        self.disconnect_with_revoke(conn, false);
    }

    pub fn disconnect_with_revoke(&self, conn: &str, revoke: bool) {
        let body = if revoke { json!({"conn": conn, "revoke": true}) } else { json!({"conn": conn}) };
        let _ = post_within(&self.agent, &format!("{}/share/_helper/disconnect", self.base), &self.key, &body, Some(Duration::from_secs(5)));
    }

    pub fn base(&self) -> &str {
        &self.base
    }
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::sync::{Arc, Mutex};

    /// 读完整个 HTTP 请求（头 + Content-Length 正文）。提前关连接在 Windows 上会被对端当成重置。
    pub(crate) fn read_request(s: &mut std::net::TcpStream) -> String {
        let mut got = Vec::new();
        let mut buf = [0u8; 4096];
        loop {
            let n = s.read(&mut buf).unwrap_or(0);
            got.extend_from_slice(&buf[..n]);
            let text = String::from_utf8_lossy(&got).to_lowercase();
            if let Some(i) = text.find("\r\n\r\n") {
                let len = text.lines().find_map(|l| l.strip_prefix("content-length:")).and_then(|v| v.trim().parse::<usize>().ok()).unwrap_or(0);
                if got.len() >= i + 4 + len {
                    break;
                }
            }
            if n == 0 {
                break;
            }
        }
        String::from_utf8_lossy(&got).to_string()
    }

    /// 假 Tower：按顺序回给定的 (状态码, 正文)，记下收到几次请求。
    fn fake(replies: Vec<(u16, &'static str)>) -> (String, Arc<Mutex<usize>>) {
        let l = TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", l.local_addr().unwrap());
        let hits = Arc::new(Mutex::new(0));
        let h = hits.clone();
        std::thread::spawn(move || {
            for (st, body) in replies {
                let Ok((mut s, _)) = l.accept() else { return };
                read_request(&mut s);
                *h.lock().unwrap() += 1;
                let _ = write!(s, "HTTP/1.1 {st} X\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
            }
        });
        (base, hits)
    }

    fn client(base: String) -> Client {
        Client { base, agent: agent(), key: "k".repeat(40) }
    }

    #[test]
    fn result_retries_server_errors_only() {
        let (b, hits) = fake(vec![(500, "{}"), (200, r#"{"ok":true}"#)]);
        assert!(client(b).result("c", "j", &json!({})).is_ok());
        assert_eq!(*hits.lock().unwrap(), 2);
        let (b, hits) = fake(vec![(410, r#"{"error":"gone"}"#)]);
        assert!(client(b).result("c", "j", &json!({})).is_err());
        assert_eq!(*hits.lock().unwrap(), 1, "明确拒收不重试");
        let (b, _) = fake(vec![(200, r#"{"ok":false}"#)]);
        assert!(client(b).result("c", "j", &json!({})).is_err(), "200 但 ok=false 不算送达");
    }

    #[test]
    fn body_cut_midway_is_retried() {
        // 第一次只回头部、声称有正文就断开；第二次正常
        let l = TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", l.local_addr().unwrap());
        std::thread::spawn(move || {
            for i in 0..2 {
                let Ok((mut s, _)) = l.accept() else { return };
                read_request(&mut s);
                let r = if i == 0 { "HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\n{\"ok\"" } else { "HTTP/1.1 200 OK\r\nContent-Length: 11\r\nConnection: close\r\n\r\n{\"ok\":true}" };
                let _ = s.write_all(r.as_bytes());
            }
        });
        assert!(client(base).result("c", "j", &json!({})).is_ok(), "正文中断应按网络错误重试");
    }

    #[test]
    fn disconnect_is_bounded() {
        let l = TcpListener::bind("127.0.0.1:0").unwrap(); // 只接不回，模拟无响应
        let c = client(format!("http://{}", l.local_addr().unwrap()));
        let t = std::time::Instant::now();
        c.disconnect("c");
        assert!(t.elapsed() < Duration::from_secs(10));
        drop(l);
    }
}
