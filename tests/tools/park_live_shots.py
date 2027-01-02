"""隔离服务链路截图：隔离端口 + 临时目录起 mirror_server，headless Chrome 截真视口。

隔离边界（三处都不许漏）：
1. 环境变量全部指向临时目录，含 TOWER_PARKING_ROOT —— 否则 park_store.root() 会落到真仓库 .local/parking；
2. 所有外边界（herdr 命令、herdr CLI、读屏）在 serve 时打补丁，覆盖服务器整个请求生命周期；
3. 补丁装好后才允许任何请求进来，装之前断言过边界没被真实调用。

不连 8792、不碰真实会话、不写仓库 .local；进程退出即销毁临时目录。
用法：python3 tests/tools/park_live_shots.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SD = ROOT / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
OUT = ROOT / ".local/handoff/park-shots"
DESKTOP, MOBILE = (1280, 900), (390, 844)
UUID = "0f9c4a3f-1b2c-4d5e-8f90-123456789abc"
BAD = "11111111-2222-3333-4444-555555555555"
def ago(minutes):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - minutes * 60))


META = {
    "schema": 1, "id": UUID, "created": ago(47), "stage": "doc",
    "generation": "gen-abc123", "evidence": {"captured_at": ago(47)},
    "task": {"id": 7, "title": "货代规则修复（单票回填 bug）", "hub": "work", "space": "货代规则修复",
             "company": "乙方", "cat": "fix", "model": "opus", "effort": "medium"},
    "origin": {"pane": "w1:p1", "session": "sid-7", "runtime": "claude", "model": "opus",
               "effort": "medium", "role": "执行者", "cwd": "/tmp/x", "parent_pane": "w3J:pFT",
               "transcript": "/tmp/x/sid-7.jsonl"},
}
BODY = """## 目标
把单票回填的号位对齐规则修好。

## 已完成
- 复现脚本跑通
- 定位到列偏移

## 下一步
- 改 parse 里的列宽常量
"""


def seed(parking_root):
    """用真 park_store 写两条记录：一条正常、一条坏档。

    必须在 TOWER_PARKING_ROOT 指向临时目录之后调用：park_store.root() 调时才读环境变量，
    漏设就会把假记录写进真仓库的 .local/parking（真事故），所以这里先自证落点。
    """
    import tower_plugins.parking.park_store as park_store
    root = Path(park_store.root()).resolve()
    want = parking_root.resolve()
    if root != want:
        raise RuntimeError(f"停放记录根跑到隔离区外了：{root} != {want}")
    parking_root.mkdir(parents=True, exist_ok=True)
    meta = dict(META, origin=dict(META["origin"]))
    park_store.write(meta, BODY)
    bad = dict(META, id=BAD, origin=dict(META["origin"]))
    park_store.write(bad, BODY)
    rec = park_store.record_dir(BAD) / "handover.md"
    rec.write_text("这不是合法交接文档，没有元信息块", encoding="utf-8")
    got = sorted(p.name for p in parking_root.iterdir())
    if got != sorted([UUID, BAD]):
        raise RuntimeError(f"记录没落进隔离区：{got}")
    # 作业目录同理：写作业前先自证落点在隔离区，别等真写脏了才发现。
    # 两侧都必须 resolve 后再比：/var/... 与 /private/var/... 是同一条路径的不同写法，
    # 一边 resolve 一边不 resolve 会假失败（反过来写就是假通过，那种更危险）。
    jobs = Path(park_store.jobs_root()).resolve()
    if jobs.parent != want.parent:
        raise RuntimeError(f"作业根跑到隔离区外了：{jobs} 的父目录 != {want.parent}")


def serve(tmp):
    os.environ.update({
        "TOWER_BOARD_OUT": str(tmp / "out"), "TOWER_MIRROR_KEY_FILE": str(tmp / "key"),
        "TOWER_MIRROR_ROOTS": "{}", "TOWER_TASKS_FILE": str(tmp / "tasks.json"),
        "TOWER_BOARD_STATUS_DIR": str(tmp / "nostatus"), "TOWER_MIRROR_PINS": str(tmp / "pins.json"),
        "TOWER_USAGE_CACHE": str(tmp / "q.json"), "TOWER_MIRROR_TIMING": str(tmp / "t.log"),
        "TOWER_DOCS_SEEN": str(tmp / "seen.json"), "TOWER_ISSUES_DIR": str(tmp / "issues"),
        "TOWER_COMPANIES_FILE": str(tmp / "c.md"), "TOWER_COMPANIES_DIR": str(tmp / "c"),
        "TOWER_PARKING_ROOT": str(tmp / "parking"), "TOWER_PARKING_JOBS": str(tmp / "jobs"),
        "TOWER_AGENT_MESSAGES_DB": str(tmp / "none.sqlite3"),
    })
    for d in ("out", "jobs", "c"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "key").write_text("live-key", encoding="utf-8")
    (tmp / "tasks.json").write_text(json.dumps({"version": 1, "next_id": 9, "tasks": [
        {"id": 7, "title": "货代规则修复（单票回填 bug）", "state": "running", "hub": "work",
         "space": "w3J", "company": "乙方", "cat": "fix", "pane": "w1:p1",
         "model": "opus", "effort": "medium"}]}), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("mirror_server", SD / "mirror_server.py")
    srv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(srv)
    REAL["herdr"] = srv.sess.pb._herdr      # 记下真函数身份，用来断言补丁确实替掉了它
    REAL["screen"] = srv.sess.appr.read_screen
    # 边界补丁装在整个服务器生命周期里：serve_forever 跑在后台线程，with 块退出后才开始收请求，
    # 补丁不能只包住构造那一下（旧版就是在这里漏的，实测拉进了 74 个真实 pane）。
    # 两个入口都要堵：_herdr 是 CLI 出口，_list 是它上面的包装（模块内闭包引用，只打 _herdr 会漏）
    patch = mock.patch.multiple(srv.sess.pb, _herdr=mock.MagicMock(side_effect=fake_herdr))
    patch.start()
    patch2 = mock.patch.multiple(
        srv.sess.pb, _list=mock.MagicMock(side_effect=lambda *a, **k: json.loads(fake_herdr(*a, **k))["result"]))
    patch2.start()
    screen = mock.patch.object(srv.sess.appr, "read_screen", side_effect=_no_screen)
    screen.start()
    cache = mock.patch.object(srv.sess, "_SESSION_CACHE", None)
    cache.start()
    try:
        s = srv.ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        host = f"127.0.0.1:{s.server_address[1]}"
        s.hosts = {host}
        threading.Thread(target=s.serve_forever, daemon=True).start()
        _wait_ready(host)
    except Exception:
        patch.stop(); screen.stop(); cache.stop()
        raise
    s._park_patches = (patch, patch2, screen, cache)   # 交给调用方在 finally 里收
    return s, host, srv


REAL = {}   # 真边界函数身份（补丁前），给断言对照
HITS = []   # 真 CLI 被撞到的痕迹：补丁之外若还有别的入口漏出去，就在这里现形

FAKE_PANES = {"result": {"panes": [{
    "pane_id": "w1:p1", "workspace_id": "w1", "tab_id": "w1:t1", "agent": "claude",
    "agent_status": "idle", "label": "#7 货代规则修复", "terminal_title_stripped": "#7 货代规则修复",
    "cwd": "/tmp/x", "terminal_id": "t7", "scroll": 0,
    "agent_session": {"value": "sid-7"},
}]}}
FAKE_SPACES = {"result": {"workspaces": [{"workspace_id": "w1", "number": 1, "label": "货代规则修复"}]}}


def fake_herdr(*a, **k):
    """只认隔离数据：pane list / workspace list 给假 pane，其余一律留痕。

    真 herdr 在这里被调到 = 隔离漏了（会拉进本机真实 pane 列表），所以留痕 + 抛。
    """
    if a[:2] == ("pane", "list"):
        return json.dumps(FAKE_PANES)
    if a[:2] == ("workspace", "list"):
        return json.dumps(FAKE_SPACES)
    HITS.append(a)
    raise AssertionError(f"隔离失效：真 herdr 被调用 {a!r}")


def _no_screen(*a, **k):
    """读屏也不许碰真 pane：给 None（页面显示读屏失败），并留痕。"""
    HITS.append(("read_screen",) + a)
    return None


def _wait_ready(host, tries=200):
    """等端口真正能应答，避免首请求撞上未就绪。"""
    import urllib.request
    for _ in range(tries):
        try:
            urllib.request.urlopen(f"http://{host}/mirror/version", timeout=2).read()
            return
        except Exception:
            time.sleep(0.05)
    raise RuntimeError("隔离服务没起来")


def stop(s):
    """收尾：先停服务器，再摘边界补丁。"""
    s.shutdown()
    s.server_close()
    for p in getattr(s, "_park_patches", ()):
        p.stop()


SHOT_CDP = Path(__file__).with_name("shot_cdp.mjs")


def shot(url, name, size):
    """真视口截图：headless 窗口最小 500px，一律走 CDP 的 Emulation.setDeviceMetricsOverride。

    缺 node 属于工具依赖缺失，软失败：跳过并显式写「未出图」，不静默当成功。
    """
    w, h = size
    png = OUT / f"{name}.png"
    if not shutil.which("node"):
        print(f"  {name}: 未出图（未找到 node，跳过截图；页面结构结论不受影响）")
        return None
    r = subprocess.run(["node", str(SHOT_CDP), url, str(png), str(w), str(h)],
                       capture_output=True, text=True, timeout=180)
    if r.returncode != 0 or not png.exists():
        print(f"  {name}: 未出图（截图失败 rc={r.returncode}；{r.stderr.strip()[:120]}）")
        return None
    print(f"  {name}: {r.stdout.strip()}")
    return png


def probe(host, path):
    """取状态、缓存头、CSP、正文。CSP 要一起回，否则页面自己的 fetch 会被浏览器挡。"""
    import urllib.request
    with urllib.request.urlopen(f"http://{host}{path}", timeout=10) as r:
        return (r.status, r.headers.get("Cache-Control"),
                r.headers.get("Content-Security-Policy") or "", r.read().decode())


def assertions(code, csp, html):
    """把「该成立的」全部变成断言；返回失败清单，空清单才算过。

    CSP 必须断言响应头：`connect-src 'self'` 在、`'none'` 不在。旧版只 grep 正文，
    命中 0 也不影响退出码，等于没查。
    """
    miss = []
    want = [("HTTP 200", code == 200),
            ("CSP 含 connect-src 'self'", "connect-src 'self'" in csp),
            ("CSP 不含 connect-src 'none'", "connect-src 'none'" not in csp),
            ("记录在（原#7）", "原#7" in html),
            ("模型档位在", "opus" in html),
            ("归属在", "乙方" in html),
            ("坏档单行降级", "记录读不出来" in html),
            ("空/坏档说明不占号", "不占号" in html),
            ("无 nonce 泄漏", "nonce" not in html)]
    for label, ok in want:
        print(("OK   " if ok else "MISS ") + label)
        if not ok:
            miss.append(label)
    return miss


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="park-live-"))
    s = None
    try:
        # 必须先于 seed：park_store.root()/jobs_root() 都是调用时才读环境变量，
        # 只绑 ROOT 不绑 JOBS 的话，作业文件会落进真仓库 .local/parking-jobs（已经踩过一次）。
        os.environ["TOWER_PARKING_ROOT"] = str(tmp / "parking")
        os.environ["TOWER_PARKING_JOBS"] = str(tmp / "jobs")
        seed(tmp / "parking")
        s, host, srv_mod = serve(tmp)
        code, cc, csp, html = probe(host, "/parking")
        print(f"GET /parking -> {code}  Cache-Control: {cc}  bytes={len(html)}")
        miss = assertions(code, csp, html)
        tok = srv_mod.csrf("live-key")
        inline = html.count(f'tok=\'{tok}\'')  # remind 运行时的内联常量，既有模块
        ntok = html.count(tok)
        print(f"csrf: body 1 处 + remind 注入 2 处 = {ntok}（remind 内联 {inline}）")
        if ntok != 3:
            miss.append(f"csrf 披露次数 {ntok} != 3")
        if len(tool_hits := _hits(s)):
            miss.append(f"隔离失效：外边界被调用 {len(tool_hits)} 次 {tool_hits[:2]}")
        made = []
        for name, size in {"parking-live-desktop": DESKTOP, "parking-live-mobile": MOBILE}.items():
            p = shot(f"http://{host}/parking", name, size)
            if p:
                made.append(p)
                print(f"{name}: {p} {p.stat().st_size // 1024}KB")
        if not made:
            print("截图: 未出图（缺 node 或截图失败）；上面文本结论照常有效，"
                  "但「截图已验证」不成立")
        if miss:
            print("失败项:", "；".join(miss))
            return 1
        print("文本断言：全部通过")
        return 0
    finally:
        if s:
            stop(s)
        shutil.rmtree(tmp, ignore_errors=True)
        print("临时目录已删:", not tmp.exists())


def _hits(s):
    """隔离留痕：撞到真边界就非空。"""
    return list(HITS)


if __name__ == "__main__":
    sys.exit(main())
