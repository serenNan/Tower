"""访客轮命令沙箱：生成官方沙箱运行器（@anthropic-ai/sandbox-runtime，即 Claude Code 自己用的那套）的配置与包裹命令。

读：整个主目录与 /private/tmp 拒读，只放回项目根、本轮登记的访客上传、Tower 代码（其私有目录另拒）、工具链、git 配置、
    本会话命令输出目录、会话专属临时目录与系统用户临时目录（git 等离不开）；项目里与主目录下的密钥类文件另行拒读。
写：只放行项目根、上述临时目录与本会话命令输出目录；项目里任何层级的 AI 配置、指令文件、git 钩子与配置拒写。
网：外网全拒，本机套接字只放行访客电脑桥。环境变量清空，只留运行所需的几项（防 env 读出主人会话里的令牌）。
已知残余：git 远程地址或 ~/.gitconfig 里若嵌了令牌，git 需要读它们，沙箱里读得到；项目脚本（package.json、Makefile）访客可改。"""
import json
import os
import shlex
import subprocess
from pathlib import Path

from . import state

TOOLCHAIN = (".cargo", ".rustup", ".nvm", ".pyenv", ".bun", ".deno", "go", ".local/share/uv", ".local/bin", ".npm")
SECRET_GLOBS = (".local", ".env", ".env.*", "**/.env", "**/.env.*", "**/*.key", "**/*.pem", "**/*.p12", "**/*.pfx",
                "**/id_rsa*", "**/id_ed25519*", "**/.netrc", "**/.npmrc", "**/.pypirc", "**/credentials*")
HOME_SECRETS = (".cargo/credentials", ".cargo/credentials.toml", ".git-credentials", ".config/git/credentials", ".npmrc", ".netrc")
PROTECT_WRITE = (".git/hooks", ".git/config", ".local", "**/.husky", "**/.vscode", "**/.idea",
                 "**/.claude", "**/.codex", "**/.gemini", "**/.agents", "**/.mcp.json", "**/.envrc",
                 "**/CLAUDE.md", "**/AGENTS.md", "**/GEMINI.md")
KEEP_ENV = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TMPDIR")


def srt_cli():
    return Path(os.environ.get("TOWER_SRT_CLI") or state.main_root() / "tools" / "share-guard" / "node_modules" / "@anthropic-ai" / "sandbox-runtime" / "dist" / "cli.js")


def node_bin():
    for p in (os.environ.get("TOWER_NODE") or "", "/opt/homebrew/bin/node", "/usr/local/bin/node"):
        if p and os.access(p, os.X_OK):
            return p
    return ""


def tmp_dir(sid):
    d = Path(state.scratch(sid)) / "tmp"
    d.mkdir(parents=True, exist_ok=True)
    return str(d)


def user_tmp():
    """系统按用户分配的临时目录（git、mktemp 等不看 TMPDIR，直接写这里）。"""
    try:
        out = subprocess.run(["/usr/bin/getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        out = ""
    return os.path.realpath(out) if out else ""


def own_outputs(sid):
    """Claude 把本会话命令输出写到 /private/tmp/claude-<uid>/<项目>/<会话号>/ 下；只放这一处（别的会话的输出不放）。"""
    return [str(p) for p in Path(f"/private/tmp/claude-{os.getuid()}").glob(f"*/{sid}") if p.is_dir()] if sid else []


def git_worktree(root):
    """项目是 git worktree 时 -> (主仓库 .git, 本 worktree 的管理目录, 当前分支名)；否则 None。"""
    g = Path(root) / ".git"
    try:
        line = g.read_text().strip() if g.is_file() else ""
        if line.startswith("gitdir:"):
            wt = Path(os.path.realpath(os.path.join(root, line[7:].strip())))
            if wt.parent.name == "worktrees":
                head = (wt / "HEAD").read_text().strip()
                return str(wt.parent.parent), str(wt), head[16:] if head.startswith("ref: refs/heads/") else ""
    except OSError:
        pass
    return None


def git_paths(root):
    """-> (放读, 放写, 拒写)。worktree：读整个主仓库 .git；写只放对象库、本 worktree 管理目录、本分支的引用与日志
    （改不了主人别的分支）；.git 指针文件本身拒写（改指针可把 git 引到访客伪造的仓库，借 fsmonitor 等在主人那边执行命令）。"""
    deny = [os.path.join(root, ".git")] if (Path(root) / ".git").is_file() else []
    w = git_worktree(root)
    if not w:
        return [], [], deny
    common, admin, branch = w
    writes = [os.path.join(common, "objects"), admin]
    for ref in ([os.path.join("refs", "heads", branch), os.path.join("logs", "refs", "heads", branch)] if branch else []):
        writes += [os.path.join(common, ref), os.path.join(common, ref + ".lock")]
    return [common], writes, deny + [os.path.join(admin, f) for f in ("commondir", "gitdir", "config.worktree")]


def build(st, tmp, sid=""):
    home = Path(os.path.expanduser("~"))
    root, tower = st["root"], str(state.main_root())
    outs, sys_tmp = own_outputs(sid), [t for t in (user_tmp(),) if t]
    git_r, git_w, git_deny = git_paths(root)
    reads = [root, tmp, *sys_tmp, *outs, *git_r, *st.get("uploads", []), tower, str(home / ".config" / "git")]
    reads = [r for r in reads if os.path.exists(r)] + [str(home / t) for t in TOOLCHAIN if (home / t).exists()]
    reads += [str(home / ".gitconfig*")]  # git 配置及其 include 的分文件；读不到 git 直接报错
    sock = os.environ.get("TOWER_BRIDGE_SOCK") or os.path.join(tower, ".local", "share-bridge.sock")
    deny_files = ([os.path.join(root, g) for g in SECRET_GLOBS] + [os.path.join(tower, g) for g in (".local", ".env", ".claude", ".git")]
                  + [str(home / f) for f in HOME_SECRETS])
    return {
        "filesystem": {
            "denyRead": ["~", "/private/tmp", "/Volumes"],
            "allowRead": reads,
            "allowWrite": [root, tmp, *sys_tmp, *outs, *git_w],
            "denyWrite": [os.path.join(root, p) for p in PROTECT_WRITE] + git_deny,
        },
        "network": {"allowedDomains": [], "deniedDomains": [], "allowUnixSockets": [sock], "allowLocalBinding": False},
        "credentials": {"files": [{"path": p, "mode": "deny"} for p in deny_files]},
    }


def wrap(sid, st, command):
    """-> 包裹后的命令（清空环境变量后交沙箱运行器执行）；缺运行器返回 None（调用方据此拒绝，不裸跑）。"""
    cli, node = srt_cli(), node_bin()
    if not cli.is_file() or not node:
        return None
    cfg = state.state_dir() / f"{sid}.srt.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    tmp = cfg.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(build(st, tmp_dir(sid), sid), ensure_ascii=False))
    os.chmod(tmp, 0o600)
    os.replace(tmp, cfg)
    keep = " ".join(f"{k}={shlex.quote(os.environ[k])}" for k in KEEP_ENV if k in os.environ and k != "TMPDIR")
    return (f"/usr/bin/env -i {keep} TMPDIR={shlex.quote(tmp_dir(sid))} {shlex.quote(node)} {shlex.quote(str(cli))} "
            f"--settings {shlex.quote(str(cfg))} -c {shlex.quote(command)}")
