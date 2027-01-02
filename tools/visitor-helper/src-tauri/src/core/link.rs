//! 分享页唤起小软件的链接：`tower-visitor://pair?host=<域名>&code=<一次性配对码>`。
//! 域名必须在构建时写死的白名单里，否则不发任何网络请求，防止别的网站拿它去连陌生服务器。
use url::Url;

/// 构建时用环境变量 TOWER_HELPER_HOSTS 写入（逗号分隔）；开发与测试可额外放行本机。
pub fn allowed_hosts() -> Vec<String> {
    let mut v: Vec<String> = option_env!("TOWER_HELPER_HOSTS").unwrap_or("").split(',').map(|s| s.trim().to_lowercase()).filter(|s| !s.is_empty()).collect();
    if cfg!(debug_assertions) || option_env!("TOWER_HELPER_ALLOW_LOCAL").is_some() {
        v.extend(["127.0.0.1".into(), "localhost".into()]);
    }
    v
}

#[derive(Debug, PartialEq)]
pub struct Pair {
    /// 访问 Tower 的根地址，例如 https://tower.example.com
    pub base: String,
    pub host: String,
    pub code: String,
}

fn host_only(h: &str) -> &str {
    h.rsplit_once(':').filter(|(_, p)| p.chars().all(|c| c.is_ascii_digit())).map(|x| x.0).unwrap_or(h)
}

pub fn parse(link: &str, allowed: &[String]) -> Result<Pair, String> {
    let u = Url::parse(link).map_err(|_| "链接格式不对".to_string())?;
    if u.scheme() != "tower-visitor" || u.host_str() != Some("pair") {
        return Err("不是 Tower 小软件的连接链接".into());
    }
    let q = |k: &str| u.query_pairs().find(|(a, _)| a == k).map(|(_, v)| v.into_owned());
    let host = q("host").ok_or("链接缺少域名")?.to_lowercase();
    let code = q("code").ok_or("链接缺少配对码")?;
    let bare = host_only(&host);
    if host.is_empty() || host.contains(['/', '@', '?', '#', ' ']) || !allowed.iter().any(|a| a == &host || a == bare) {
        return Err(format!("{host} 不是这个小软件信任的 Tower 地址，已拒绝连接"));
    }
    if !(10..=64).contains(&code.len()) || !code.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_') {
        return Err("配对码格式不对".into());
    }
    let local = matches!(bare, "127.0.0.1" | "localhost");
    Ok(Pair { base: format!("{}://{host}", if local { "http" } else { "https" }), host, code })
}

/// 支持粘贴完整 `tower-visitor://` 链接，或直接粘贴分享页生成的纯配对码（自动使用构建期首个信任域名）。
pub fn parse_input(raw: &str, allowed: &[String]) -> Result<Pair, String> {
    let s = raw.trim();
    if s.is_empty() {
        return Err("请输入配对码或连接链接".into());
    }
    if s.contains("://") {
        return parse(s, allowed);
    }
    if !(10..=64).contains(&s.len()) || !s.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_') {
        return Err("配对码格式不对，请回到分享页重新复制".into());
    }
    let host = allowed.iter()
        .find(|h| !matches!(host_only(h), "127.0.0.1" | "localhost"))
        .or_else(|| allowed.first())
        .ok_or("这个版本没有内置信任的 Tower 地址，请粘贴完整的连接链接")?
        .to_lowercase();
    let bare = host_only(&host);
    let local = matches!(bare, "127.0.0.1" | "localhost");
    Ok(Pair { base: format!("{}://{host}", if local { "http" } else { "https" }), host, code: s.to_string() })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn allow() -> Vec<String> {
        vec!["tower.example.com".into(), "127.0.0.1".into()]
    }

    #[test]
    fn accepts_known_host() {
        let p = parse("tower-visitor://pair?host=tower.example.com&code=abcDEF123_-xyz", &allow()).unwrap();
        assert_eq!(p.base, "https://tower.example.com");
        let p = parse("tower-visitor://pair?host=127.0.0.1:8899&code=abcDEF123_-xyz", &allow()).unwrap();
        assert_eq!(p.base, "http://127.0.0.1:8899");
    }

    #[test]
    fn parses_raw_code_and_full_link() {
        let p = parse_input("  abcDEF123_-xyz  ", &allow()).unwrap();
        assert_eq!(p, Pair { base: "https://tower.example.com".into(), host: "tower.example.com".into(), code: "abcDEF123_-xyz".into() });
        let p2 = parse_input("abcDEF123_-xyz", &["127.0.0.1:8899".into()]).unwrap();
        assert_eq!(p2.base, "http://127.0.0.1:8899");
        let p3 = parse_input("tower-visitor://pair?host=tower.example.com&code=abcDEF123_-xyz", &allow()).unwrap();
        assert_eq!(p3.host, "tower.example.com");
        assert!(parse_input("", &allow()).is_err());
        assert!(parse_input("short", &allow()).is_err());
        assert!(parse_input("abcDEF123_-xyz", &[]).is_err());
    }

    #[test]
    fn refuses_other_hosts_and_tricks() {
        for l in [
            "tower-visitor://pair?host=evil.com&code=abcDEF123_-xyz",
            "tower-visitor://pair?host=tower.example.com.evil.com&code=abcDEF123_-xyz",
            "tower-visitor://pair?host=evil.com/tower.example.com&code=abcDEF123_-xyz",
            "tower-visitor://pair?host=user@tower.example.com&code=abcDEF123_-xyz",
            "tower-visitor://other?host=tower.example.com&code=abcDEF123_-xyz",
            "https://pair?host=tower.example.com&code=abcDEF123_-xyz",
            "tower-visitor://pair?host=tower.example.com&code=short",
            "tower-visitor://pair?host=tower.example.com&code=bad%20code%20here",
        ] {
            assert!(parse(l, &allow()).is_err(), "{l}");
        }
    }
}
