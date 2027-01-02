//! 什么时候必须弹同意框。原则：不靠关键词猜「危险」，只有白名单内的才可能被「本次连接自动放行」跳过。
//! 读文件从不问；写文件、打开、跑命令默认都问；自动放行只覆盖范围内写文件、打开网址和普通文档、白名单里的只读命令。
//! 操控软件和浏览器在开启时已单独授权，逐步不再问，但点到「付款、发送、删除」这类按钮一律再问。
use serde_json::Value;

/// 只读、不改东西、也不读任意文件的命令（cat/grep 这类能绕过文件范围，不放）；git 只放行查看类子命令。
const SAFE_PROGRAMS: &[&str] = &[
    "pwd", "whoami", "hostname", "uname", "sw_vers", "systeminfo", "ipconfig", "ifconfig", "ping", "nslookup", "where", "which", "date", "df",
];
const GIT_READ: &[&str] = &["status", "log", "diff", "show", "branch", "rev-parse", "ls-files", "blame", "remote", "describe", "shortlog"];
const GIT_RISKY_FLAGS: &[&str] = &["-d", "-D", "--delete", "-f", "--force", "-m", "-M", "--move", "add", "remove", "rm", "rename", "set-url", "prune"];
/// 打开这些扩展名等于运行程序，永远逐条问。
const RUNNABLE: &[&str] = &[
    "exe", "msi", "bat", "cmd", "com", "ps1", "vbs", "js", "jse", "wsf", "scr", "lnk", "reg", "app", "command", "sh", "pkg", "dmg",
    "jar", "py", "pl", "rb", "workflow", "scpt", "applescript", "url", "hta", "cpl", "msc",
];
const SENSITIVE: &[&str] = &[
    "付款", "支付", "购买", "下单", "发送", "删除", "提交", "转账", "确认支付", "清空", "注销", "退款",
    "pay", "purchase", "buy", "send", "delete", "remove", "submit", "transfer", "checkout", "place order", "erase", "wipe",
];

fn program(argv0: &str) -> String {
    let base = argv0.rsplit(['/', '\\']).next().unwrap_or(argv0).to_lowercase();
    base.strip_suffix(".exe").map(str::to_string).unwrap_or(base)
}

pub fn safe_command(argv: &[String], shell: bool) -> bool {
    if shell || argv.is_empty() {
        return false;
    }
    let p = program(&argv[0]);
    if p == "git" {
        return argv.get(1).is_some_and(|s| GIT_READ.contains(&s.as_str())) && !argv[2..].iter().any(|a| GIT_RISKY_FLAGS.contains(&a.as_str()));
    }
    SAFE_PROGRAMS.contains(&p.as_str())
}

pub fn safe_open(target: &str) -> bool {
    let t = target.to_lowercase();
    if t.starts_with("https://") || t.starts_with("http://") {
        return true;
    }
    if t.contains("://") || t.starts_with("file:") {
        return false;
    }
    let name = t.trim_end_matches(['/', '\\']).rsplit(['/', '\\']).next().unwrap_or("");
    match name.rsplit_once('.') {
        Some((_, ext)) => !RUNNABLE.contains(&ext),
        None => false, // 没扩展名：可能是程序或文件夹，问一下
    }
}

pub fn sensitive_label(label: &str) -> bool {
    let l = label.to_lowercase();
    SENSITIVE.iter().any(|w| l.contains(w))
}

/// 这个请求要不要弹同意框。auto=访客开了「本次连接自动放行」。
pub fn needs_consent(op: &str, args: &Value, auto: bool) -> bool {
    match op {
        "list" | "read" | "search" | "apps" | "look" => false,
        "write" => !auto,
        "open" => !(auto && safe_open(args["target"].as_str().unwrap_or(""))),
        "run" => {
            let argv: Vec<String> = args["argv"].as_array().map(|a| a.iter().filter_map(|v| v.as_str().map(String::from)).collect()).unwrap_or_default();
            !(auto && safe_command(&argv, args["shell"].as_bool().unwrap_or(false)))
        }
        _ => true,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn v(a: &[&str]) -> Vec<String> {
        a.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn whitelist_is_narrow() {
        assert!(safe_command(&v(&["git", "status"]), false));
        assert!(safe_command(&v(&["C:\\Program Files\\Git\\bin\\git.exe", "log", "-5"]), false));
        assert!(!safe_command(&v(&["git", "branch", "-D", "main"]), false));
        assert!(!safe_command(&v(&["git", "push"]), false));
        assert!(!safe_command(&v(&["git", "remote", "add", "x", "y"]), false));
        assert!(!safe_command(&v(&["ls"]), true), "shell 永远要问");
        for p in ["rm", "python", "python3", "node", "npm", "pip", "powershell", "sudo", "curl", "find", "del", "cat", "grep", "type"] {
            assert!(!safe_command(&v(&[p, "x"]), false), "{p}");
        }
    }

    #[test]
    fn opening_programs_always_asks() {
        assert!(safe_open("https://example.com") && safe_open("资料/报告.docx") && safe_open("C:/a/表.xlsx"));
        for t in ["C:/x/setup.exe", "a/run.BAT", "/Applications/Calculator.app", "a/x.lnk", "a/noext", "file:///etc", "ms-settings:privacy"] {
            assert!(!safe_open(t), "{t}");
        }
    }

    #[test]
    fn consent_matrix() {
        assert!(!needs_consent("read", &json!({}), false));
        assert!(needs_consent("write", &json!({}), false) && !needs_consent("write", &json!({}), true));
        assert!(needs_consent("run", &json!({"argv": ["git", "status"], "shell": false}), false));
        assert!(!needs_consent("run", &json!({"argv": ["git", "status"], "shell": false}), true));
        assert!(needs_consent("run", &json!({"argv": ["rm", "-rf", "x"], "shell": false}), true));
        assert!(needs_consent("unknown", &json!({}), true));
    }

    #[test]
    fn sensitive_buttons() {
        for l in ["立即付款", "Send", "删除文件", "Place order now", "提交订单"] {
            assert!(sensitive_label(l), "{l}");
        }
        assert!(!sensitive_label("下一页") && !sensitive_label("Open"));
    }
}
