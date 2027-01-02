//! 文件操作：列目录、读、搜索、写（覆盖前备份，并给同意框一份差异）。路径都已由 Scope 核过。
use super::scope::{secret_name, Scope, Target};
use super::text::decode_file;
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const MAX_FILE: u64 = 1 << 20;
pub const MAX_LIST: usize = 500;
pub const MAX_HITS: usize = 100;
pub const MAX_FILES: usize = 2000;
pub const SEARCH_TIME: Duration = Duration::from_secs(25);
const MAX_DIFF: usize = 20_000;

/// 失败时的错误代号（服务端翻成固定文字）。
pub type Res = Result<Value, &'static str>;

fn io_code(e: &std::io::Error) -> &'static str {
    match e.kind() {
        std::io::ErrorKind::NotFound => "missing",
        std::io::ErrorKind::PermissionDenied => "denied",
        _ => "failed",
    }
}

pub fn list(scope: &Scope, t: &Target) -> Res {
    let Target::Path(p) = t else {
        let entries: Vec<Value> = scope.roots.iter().map(|r| json!({"name": r.name, "kind": "dir", "size": 0})).collect();
        return Ok(json!({"entries": entries, "truncated": false}));
    };
    if !p.is_dir() {
        return Err("kind");
    }
    let mut rows: Vec<(bool, String, u64)> = Vec::new();
    let mut cut = false;
    for e in fs::read_dir(p).map_err(|e| io_code(&e))?.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        if secret_name(&name) {
            continue;
        }
        if rows.len() >= MAX_LIST {
            cut = true;
            break;
        }
        let md = e.metadata().ok();
        let dir = md.as_ref().map(|m| m.is_dir()).unwrap_or(false);
        rows.push((dir, name, md.map(|m| if m.is_dir() { 0 } else { m.len() }).unwrap_or(0)));
    }
    rows.sort_by(|a, b| b.0.cmp(&a.0).then(a.1.cmp(&b.1)));
    let entries: Vec<Value> = rows.into_iter().map(|(d, n, s)| json!({"name": n, "kind": if d {"dir"} else {"file"}, "size": s})).collect();
    Ok(json!({"entries": entries, "truncated": cut}))
}

fn read_text(p: &Path) -> Result<String, &'static str> {
    let md = fs::metadata(p).map_err(|e| io_code(&e))?;
    if md.is_dir() {
        return Err("kind");
    }
    if md.len() > MAX_FILE {
        return Err("big");
    }
    decode_file(&fs::read(p).map_err(|e| io_code(&e))?).ok_or("binary")
}

pub fn read(t: &Target) -> Res {
    let Target::Path(p) = t else { return Err("kind") };
    Ok(json!({"text": read_text(p)?}))
}

pub fn search(scope: &Scope, t: &Target, query: &str) -> Res {
    let q = query.to_lowercase();
    let starts: Vec<PathBuf> = match t {
        Target::Roots => scope.roots.iter().map(|r| r.path.clone()).collect(),
        Target::Path(p) => vec![p.clone()],
    };
    let end = Instant::now() + SEARCH_TIME;
    let (mut hits, mut files, mut cut) = (Vec::new(), 0usize, false);
    let mut stack = starts;
    'walk: while let Some(cur) = stack.pop() {
        let Ok(rd) = fs::read_dir(&cur) else { continue };
        for e in rd.flatten() {
            if Instant::now() > end || hits.len() >= MAX_HITS || files >= MAX_FILES {
                cut = true;
                break 'walk;
            }
            let name = e.file_name().to_string_lossy().to_string();
            let Ok(ft) = e.file_type() else { continue };
            if secret_name(&name) || ft.is_symlink() {
                continue;
            }
            let path = e.path();
            if ft.is_dir() {
                stack.push(path);
                continue;
            }
            files += 1;
            let shown = scope.agent_path(&path);
            if name.to_lowercase().contains(&q) {
                hits.push(json!({"path": shown, "line": 0, "text": ""}));
            }
            if let Ok(text) = read_text(&path) {
                for (i, line) in text.lines().enumerate() {
                    if line.to_lowercase().contains(&q) {
                        hits.push(json!({"path": shown, "line": i + 1, "text": line.chars().take(300).collect::<String>()}));
                        if hits.len() >= MAX_HITS {
                            cut = true;
                            break 'walk;
                        }
                    }
                }
            }
        }
    }
    Ok(json!({"hits": hits, "truncated": cut}))
}

/// 给同意框看的写入预览：新文件给前几行，覆盖给差异。
pub fn write_preview(t: &Target, text: &str) -> String {
    let Target::Path(p) = t else { return String::new() };
    let old = if p.exists() { read_text(p).ok() } else { None };
    let mut out = match old {
        None if p.exists() => "（覆盖一个不是文本的文件）\n".to_string(),
        None => text.lines().take(60).map(|l| format!("+ {l}\n")).collect(),
        Some(old) => similar::TextDiff::from_lines(old.as_str(), text).unified_diff().context_radius(2).header("原文件", "新内容").to_string(),
    };
    if out.len() > MAX_DIFF {
        let mut cut = MAX_DIFF;
        while !out.is_char_boundary(cut) {
            cut -= 1;
        }
        out.truncate(cut);
        out.push_str("\n……（差异太长，只显示前面部分）");
    }
    out
}

pub fn write(scope: &Scope, t: &Target, text: &str, overwrite: bool) -> Res {
    let Target::Path(p) = t else { return Err("kind") };
    let exists = p.exists();
    if exists && !overwrite {
        return Err("exists");
    }
    if p.is_dir() {
        return Err("kind");
    }
    let backup = if exists {
        let ts = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        let name = format!("{}.bak-{ts}", p.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default());
        let b = p.with_file_name(name);
        fs::copy(p, &b).map_err(|e| io_code(&e))?;
        Some(scope.agent_path(&b))
    } else {
        None
    };
    fs::write(p, text.as_bytes()).map_err(|e| io_code(&e))?;
    Ok(json!({"bytes": text.len(), "created": !exists, "backup": backup}))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn setup() -> (PathBuf, Scope) {
        let d = std::env::temp_dir().join(format!("tvh-fs-{}-{:?}", std::process::id(), std::thread::current().id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(d.join("docs/deep")).unwrap();
        fs::write(d.join("docs/a.txt"), "第一行\r\n含关键词的一行\r\n").unwrap();
        fs::write(d.join("docs/deep/b.md"), "关键词 again").unwrap();
        fs::write(d.join("docs/.env"), "关键词=secret").unwrap();
        fs::write(d.join("docs/big.bin"), vec![0u8; 10]).unwrap();
        let s = Scope::new(&[d.join("docs")], false).unwrap();
        (d, s)
    }

    #[test]
    fn list_hides_secrets_and_roots_listing() {
        let (_, s) = setup();
        let v = list(&s, &s.resolve("docs", true).unwrap()).unwrap();
        let names: Vec<&str> = v["entries"].as_array().unwrap().iter().map(|e| e["name"].as_str().unwrap()).collect();
        assert_eq!(names, vec!["deep", "a.txt", "big.bin"]);
        assert_eq!(list(&s, &Target::Roots).unwrap()["entries"][0]["name"], "docs");
    }

    #[test]
    fn search_finds_lines_skips_secrets() {
        let (_, s) = setup();
        let v = search(&s, &Target::Roots, "关键词").unwrap();
        let paths: Vec<String> = v["hits"].as_array().unwrap().iter().map(|h| format!("{}:{}", h["path"].as_str().unwrap(), h["line"])).collect();
        assert!(paths.contains(&"docs/a.txt:2".to_string()) && paths.contains(&"docs/deep/b.md:1".to_string()), "{paths:?}");
        assert!(!paths.iter().any(|p| p.contains(".env")));
    }

    #[test]
    fn read_rejects_binary() {
        let (_, s) = setup();
        assert_eq!(read(&s.resolve("docs/big.bin", true).unwrap()), Err("binary"));
        assert_eq!(read(&s.resolve("docs/deep", true).unwrap()), Err("kind"));
    }

    #[test]
    fn write_creates_then_backs_up() {
        let (d, s) = setup();
        let t = s.resolve("docs/new.txt", false).unwrap();
        assert!(write_preview(&t, "x\ny").contains("+ x"));
        assert_eq!(write(&s, &t, "v1", false).unwrap()["created"], true);
        assert_eq!(write(&s, &t, "v2", false), Err("exists"));
        assert!(write_preview(&t, "v2").contains("-v1"));
        let v = write(&s, &t, "v2", true).unwrap();
        let backup = v["backup"].as_str().unwrap();
        assert!(backup.starts_with("docs/new.txt.bak-"));
        assert_eq!(fs::read_to_string(d.join(backup)).unwrap(), "v1");
        assert_eq!(fs::read_to_string(d.join("docs/new.txt")).unwrap(), "v2");
    }
}
