"""mirror_open_workspace.py — POST /open-worktree：手机/看板在会话详情点「在 Lite 打开 worktree」，在这台 Mac 的 Lite 里打开该会话的工作目录。

只收 {"pane"} 一个键，多一个字段就 400（前端不能传 cwd、App 路径或命令）。工作目录复用 Git 面板的服务端会话解析
（手选、任务归属、会话证据），失效手选或归属未定拒绝打开，realpath 后必须是本机已存在的目录，取不到就报错，不回落仓库或台账旧路径。
Lite 只从 TOWER_LITE_APP 或标准安装位置找；旧版会把未知参数当普通启动开窗口，所以先看 App bundle 里的
协议标记，再跑 `--tower-capabilities` 确认 protocol。argv 固定 [可执行文件, realpath(cwd)]，不带 --file，
列表参数（shell=False）后台起；启动失败如实报错，不假装成功。
"""
import json
import os
import subprocess
import threading

from tower_app.features.web.core import fail_log, mirror_plugins

BAD = (400, "bad request")


def _app_paths():
    """受信位置：环境变量（真 .app）优先，其次用户目录安装、系统安装。前端不给路径。"""
    cands = []
    env = os.environ.get("TOWER_LITE_APP")
    if env:
        cands.append(env)
    home = os.path.expanduser("~")
    cands += [os.path.join(home, "Applications", "Lite.app"), "/Applications/Lite.app"]
    return [c for c in cands if c and c.endswith(".app") and os.path.isdir(c)]


def _exe(app):
    return os.path.join(app, "Contents", "MacOS", "lite")


MARKER = os.path.join("Contents", "Resources", "tower-open-protocol.json")


def _marked(app):
    """App bundle 里的协议标记：旧版 Lite 会把未知的 --tower-capabilities 当普通启动、直接开窗口，
    所以先看这个资源文件（Lite 打包时写入 {"protocol":1}），没有就判定为旧版，绝不启动它的二进制。"""
    try:
        with open(os.path.join(app, MARKER), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return False
    return isinstance(d, dict) and d.get("protocol") == 1


def _real_caps(app, exe):
    """已确认有标记后才跑 --tower-capabilities，只认单行 JSON 且 protocol==1；
    这里不要求 workspace_file_open，那是文件打开能力，与「用目录启动」无关。"""
    if not _marked(app):
        return None
    try:
        r = subprocess.run([exe, "--tower-capabilities"], capture_output=True, timeout=5)
        out = r.stdout or b""
        d = json.loads((out.decode("utf-8", "replace") if isinstance(out, bytes) else out).strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if r.returncode != 0 or not isinstance(d, dict):
        return None
    return d if d.get("protocol") == 1 else None


_CAPS = {}


def _caps(app, exe=None):
    """进程内缓存能力探测结果（键为 app + 标记/exe 大小与时间，升级后自然失效）。"""
    exe = exe or _exe(app)
    key = (app,)
    for f in (os.path.join(app, MARKER), exe):
        try:
            st = os.stat(f)
        except OSError:
            return None
        key += (st.st_size, st.st_mtime)
    if key not in _CAPS:
        _CAPS.clear()
        caps = _real_caps(app, exe)
        if caps is not None:
            _CAPS[key] = caps
        return caps
    return _CAPS[key]


def _spawn(args):
    p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         shell=False, start_new_session=True)
    threading.Thread(target=p.wait, daemon=True).start()
    return p


def _dir(cwd):
    """pane 的 cwd -> (真实目录, None) 或 (None, 错误响应)；不是现存的目录就失败，不猜别的目录。"""
    if not isinstance(cwd, str) or not cwd or "\0" in cwd or len(cwd) > 4096:
        return None, (409, "这个会话没有工作目录")
    try:
        real = os.path.realpath(cwd)
    except (OSError, ValueError):
        return None, (409, "这个会话的工作目录取不到")
    if not os.path.isdir(real):
        return None, (409, "这个会话的工作目录已不存在")
    return real, None


def _git_root(cwd):
    try:
        r = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd,
                           capture_output=True, timeout=3)
        root = (r.stdout or b"").decode("utf-8", "replace").strip()
        root = os.path.realpath(root) if r.returncode == 0 and root else ""
        if root and os.path.isdir(root):
            return root
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def _worktree(cwd):
    """打开 Git worktree 根目录；普通目录或 git 不可用时保留 pane 的 cwd。"""
    real, err = _dir(cwd)
    if err:
        return None, err
    return _git_root(real) or real, None


def _session_worktree(pane):
    """面板的查看回落不等于确定归属；启动 Lite 必须有明确且仍有效的选择。"""
    try:
        res = mirror_plugins.ask("git.session_worktree", pane)
        if res is None:
            return _worktree(pane.get("cwd"))
        kind, value = res
        if kind == "err":
            return None, value
        return _worktree(value)
    except Exception:
        fail_log.note()
        return None, (409, "这个会话的工作目录解析失败，请稍后重试")


def handle(payload, pane):
    """payload = POST body；pane = 服务端按 pane id 取的会话现状（含 cwd）。"""
    if not isinstance(payload, dict) or set(payload) != {"pane"} or not isinstance(payload["pane"], str) or not payload["pane"]:
        return BAD
    if not pane:
        return 404, "找不到这个会话"
    real, err = _session_worktree(pane)
    if err:
        return err
    ap = _app_paths()
    if not ap:
        return 409, "这台 Mac 上未安装 Lite（~/Applications/Lite.app）"
    app = ap[0]
    exe = _exe(app)
    if not _marked(app):
        return 409, "这台 Mac 上的 Lite 是旧版，需要联动版（支持按目录启动）"
    if not os.path.isfile(exe):
        return 409, "这台 Mac 上的 Lite 安装不完整（找不到 lite 可执行文件）"
    caps = _caps(app, exe)
    if not (isinstance(caps, dict) and caps.get("protocol") == 1):
        return 409, "Lite 版本过旧，请升级到联动版"
    try:
        _spawn([exe, real])
    except OSError as e:
        return 500, f"没能启动 Lite：{e.strerror or e}"
    return 200, f"已提交 Lite 启动请求：{real}"
