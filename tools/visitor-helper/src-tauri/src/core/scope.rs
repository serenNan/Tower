//! 访客开放的文件范围：一个或多个文件夹，或整台电脑。Agent 的路径一律用 `/`：
//! 文件夹模式写「文件夹名/子路径」，整台电脑模式可写绝对路径（Windows 写 `C:/Users/...`）。
//! 每个路径都逐段检查，再把最深的已存在祖先解析成真实路径，确认没有经符号链接跑出范围。
use std::path::{Component, Path, PathBuf};

/// 密钥、证书、凭据类文件名（与服务端 bridge_rules.SECRET 保持一致）。
const SECRET: &[&str] = &[
    ".env", ".env.*", "*.env", ".envrc", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", ".netrc", ".npmrc", ".pypirc", ".git-credentials", ".git",
    ".ssh", ".aws", ".gnupg", ".kube", ".docker", "*.ppk", "*.keychain-db", "*.tfvars", "*.tfstate", "*.tfstate.*",
    ".pgpass", ".htpasswd", "credentials", "credentials*.json", ".*_history",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Deny {
    /// 路径写法不对
    Bad,
    /// 密钥类文件
    Secret,
    /// 不在开放范围内
    Scope,
    /// 不存在
    Missing,
}

impl Deny {
    pub fn code(&self) -> &'static str {
        match self {
            Deny::Bad | Deny::Scope => "scope",
            Deny::Secret => "secret",
            Deny::Missing => "missing",
        }
    }
}

#[derive(Debug, Clone)]
pub struct Root {
    pub name: String,
    pub path: PathBuf,
}

#[derive(Debug, Clone, Default)]
pub struct Scope {
    pub roots: Vec<Root>,
    pub full: bool,
}

#[derive(Debug, PartialEq)]
pub enum Target {
    /// "."：列出开放的文件夹
    Roots,
    Path(PathBuf),
}

fn glob(pat: &str, s: &str) -> bool {
    match pat.split_once('*') {
        None => pat == s,
        Some((pre, rest)) => {
            if !s.starts_with(pre) {
                return false;
            }
            let tail = &s[pre.len()..];
            (0..=tail.len()).filter(|i| tail.is_char_boundary(*i)).any(|i| glob(rest, &tail[i..]))
        }
    }
}

pub fn secret_name(name: &str) -> bool {
    let n = name.to_lowercase();
    SECRET.iter().any(|p| glob(p, &n))
}

pub fn secret_path(p: &str) -> bool {
    p.split('/').any(secret_name)
}

fn is_abs(p: &str) -> bool {
    p.starts_with('/') || (p.len() >= 3 && p.as_bytes()[0].is_ascii_alphabetic() && &p[1..3] == ":/")
}

/// 去掉 Windows 真实路径的 `\\?\` 前缀，给 Agent 看统一用 `/`。
pub fn display(p: &Path) -> String {
    let s = p.to_string_lossy().replace('\\', "/");
    s.strip_prefix("//?/UNC/").map(|r| format!("//{r}")).or_else(|| s.strip_prefix("//?/").map(str::to_string)).unwrap_or(s)
}

/// 解析成真实路径：最深的已存在祖先用 canonicalize，其余段原样接上（都已确认不是 . 或 ..）。
fn real(p: &Path) -> Option<PathBuf> {
    let mut tail = Vec::new();
    let mut cur = p.to_path_buf();
    loop {
        if let Ok(c) = cur.canonicalize() {
            return Some(tail.iter().rev().fold(c, |acc: PathBuf, s: &std::ffi::OsString| acc.join(s)));
        }
        tail.push(cur.file_name()?.to_os_string());
        cur = cur.parent()?.to_path_buf();
    }
}

impl Scope {
    /// 文件夹名重复时加序号，免得 Agent 分不清。
    pub fn new(dirs: &[PathBuf], full: bool) -> Result<Scope, String> {
        let mut roots: Vec<Root> = Vec::new();
        for d in dirs {
            let path = d.canonicalize().map_err(|e| format!("{}: {e}", d.display()))?;
            if !path.is_dir() {
                return Err(format!("{} 不是文件夹", d.display()));
            }
            let base = path.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_else(|| display(&path));
            let mut name = base.replace('/', "_");
            let mut i = 2;
            while roots.iter().any(|r| r.name == name) {
                name = format!("{base} ({i})");
                i += 1;
            }
            roots.push(Root { name, path });
        }
        Ok(Scope { roots, full })
    }

    pub fn names(&self) -> Vec<String> {
        self.roots.iter().map(|r| r.name.clone()).collect()
    }

    fn inside(&self, p: &Path) -> bool {
        self.full || self.roots.iter().any(|r| p.starts_with(&r.path))
    }

    /// Agent 路径 -> 本机路径。must_exist=false 用于写新文件：此时上级文件夹必须已存在。
    pub fn resolve(&self, p: &str, must_exist: bool) -> Result<Target, Deny> {
        if p.is_empty() || p.contains('\\') || p.contains('\0') || p.len() > 1000 {
            return Err(Deny::Bad);
        }
        if p == "." {
            return Ok(Target::Roots);
        }
        if secret_path(p) {
            return Err(Deny::Secret);
        }
        let body = if is_abs(p) { p.trim_start_matches('/').split_once(":/").map(|x| x.1).unwrap_or(p.trim_start_matches('/')) } else { p };
        if !body.is_empty() && body.split('/').any(|s| s.is_empty() || s == "." || s == "..") {
            return Err(Deny::Bad);
        }
        let cand = if is_abs(p) {
            let pb = PathBuf::from(if cfg!(windows) { p.replace('/', "\\") } else { p.to_string() });
            if pb.components().any(|c| matches!(c, Component::ParentDir | Component::CurDir)) {
                return Err(Deny::Bad);
            }
            // 先按字面判范围，免得「不存在 / 越界」两种回答泄露范围外文件是否存在
            if !self.full && !self.roots.iter().any(|r| pb.starts_with(&r.path)) {
                return Err(Deny::Scope);
            }
            pb
        } else {
            let (head, rest) = p.split_once('/').unwrap_or((p, ""));
            let root = self.roots.iter().find(|r| r.name == head).ok_or(Deny::Scope)?;
            rest.split('/').filter(|s| !s.is_empty()).fold(root.path.clone(), |acc, s| acc.join(s))
        };
        let exists = cand.symlink_metadata().is_ok();
        if must_exist && !exists {
            return Err(Deny::Missing);
        }
        if !must_exist && !exists && !cand.parent().map(|d| d.is_dir()).unwrap_or(false) {
            return Err(Deny::Missing);
        }
        let r = real(&cand).ok_or(Deny::Missing)?;
        if !self.inside(&r) {
            return Err(Deny::Scope);
        }
        if r.iter().any(|c| secret_name(&c.to_string_lossy())) && !self.roots.iter().any(|root| root.path == r) {
            return Err(Deny::Secret);
        }
        Ok(Target::Path(r))
    }

    /// 本机路径 -> 给 Agent 看的路径（文件夹名/相对路径；整台电脑模式下范围外的给绝对路径）。
    pub fn agent_path(&self, p: &Path) -> String {
        for r in &self.roots {
            if let Ok(rel) = p.strip_prefix(&r.path) {
                let rel = display(rel);
                return if rel.is_empty() { r.name.clone() } else { format!("{}/{}", r.name, rel) };
            }
        }
        display(p)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn tmp() -> PathBuf {
        let d = std::env::temp_dir().join(format!("tvh-scope-{}-{:?}", std::process::id(), std::thread::current().id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(d.join("a/sub")).unwrap();
        fs::create_dir_all(d.join("outside")).unwrap();
        fs::write(d.join("a/sub/x.txt"), "hi").unwrap();
        fs::write(d.join("outside/secret.txt"), "no").unwrap();
        d
    }

    #[test]
    fn folder_paths_resolve_and_stay_inside() {
        let d = tmp();
        let s = Scope::new(&[d.join("a")], false).unwrap();
        assert_eq!(s.resolve(".", true), Ok(Target::Roots));
        let Target::Path(p) = s.resolve("a/sub/x.txt", true).unwrap() else { panic!() };
        assert_eq!(fs::read_to_string(&p).unwrap(), "hi");
        assert_eq!(s.agent_path(&p), "a/sub/x.txt");
        for bad in ["a/../outside/secret.txt", "a//x", "a/./x", "a\\x"] {
            assert_eq!(s.resolve(bad, true), Err(Deny::Bad), "{bad}");
        }
        assert_eq!(s.resolve("nope/x", true), Err(Deny::Scope));
        assert_eq!(s.resolve(&display(&d.join("outside/secret.txt").canonicalize().unwrap()), true), Err(Deny::Scope));
        assert_eq!(s.resolve("a/sub/missing.txt", true), Err(Deny::Missing));
        let ghost = if cfg!(windows) { "C:/no/such/thing.txt" } else { "/no/such/thing.txt" };
        assert_eq!(s.resolve(ghost, true), Err(Deny::Scope), "范围外不存在的文件也只答越界");
        assert!(s.resolve("a/sub/new.txt", false).is_ok());
        assert_eq!(s.resolve("a/nodir/new.txt", false), Err(Deny::Missing));
    }

    #[test]
    fn secrets_blocked_even_in_full_mode() {
        let d = tmp();
        fs::write(d.join("a/.env"), "K=1").unwrap();
        let s = Scope::new(&[d.join("a")], true).unwrap();
        assert_eq!(s.resolve("a/.env", true), Err(Deny::Secret));
        assert_eq!(s.resolve("a/sub/server.PEM", false), Err(Deny::Secret));
        let outside = display(&d.join("outside/secret.txt").canonicalize().unwrap());
        assert!(s.resolve(&outside, true).is_ok(), "整台电脑模式可以访问范围外");
    }

    #[cfg(unix)]
    #[test]
    fn symlink_escape_refused() {
        let d = tmp();
        std::os::unix::fs::symlink(d.join("outside"), d.join("a/link")).unwrap();
        let s = Scope::new(&[d.join("a")], false).unwrap();
        assert_eq!(s.resolve("a/link/secret.txt", true), Err(Deny::Scope));
        assert_eq!(s.resolve("a/link/new.txt", false), Err(Deny::Scope));
    }

    #[test]
    fn duplicate_names_numbered() {
        let d = tmp();
        fs::create_dir_all(d.join("b/a")).unwrap();
        let s = Scope::new(&[d.join("a"), d.join("b/a")], false).unwrap();
        assert_eq!(s.names(), vec!["a".to_string(), "a (2)".to_string()]);
    }

    #[test]
    fn glob_matches_like_server() {
        assert!(secret_name("prod.env") && secret_name(".env.local") && secret_name("id_rsa.pub") && secret_name(".bash_history"));
        assert!(secret_name("credentials-dev.json") && !secret_name("notes.md") && !secret_name("environment.txt"));
    }
}
