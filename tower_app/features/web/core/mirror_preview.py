"""mirror_preview.py — 预览副本闸。`TOWER_PREVIEW=1` 时镜像服务只放行本功能的写接口，
其余 POST 在业务处理前拒掉，后台副作用线程不启动；正式模式（未设置）完全不受影响。

只认字面量 `1` / `true`（大小写不敏感）：拼错的值按正式模式对待太危险，宁可当成预览关掉写权限？
不——反过来也一样危险，所以只认精确值，其他一律当未设置，并在启动器里由我们显式写 1。
"""
import os
import re

from tower_app.features.web.core import background

# 预览副本里演练「在等你」回车直发：显式开 TOWER_PREVIEW_SEND 才放行 /s/<pane>/send，
# 且只做 dry-run——校验请求后直接回 202，一个字都不写终端，线上会话不受影响。
SEND_POST = re.compile(r"^/s/[^/]+/send$")
TICK_POST = re.compile(r"^/s/[^/]+/aw-done$")  # 「在等你」划掉一件：清单和状态文件都指到隔离目录才放行
SEND_LIVE_POST = re.compile(r"^/s/[^/]+/(?:send|stop|undo|send-dismiss|queue-take)$")


def active():
    return os.environ.get("TOWER_PREVIEW", "").strip().lower() in ("1", "true")


def send_dryrun():
    """预览副本里是否在演练发送（放行 /s/<pane>/send 但只回 202、不写终端）。"""
    return active() and os.environ.get("TOWER_PREVIEW_SEND", "").strip().lower() in ("1", "true")


def send_live():
    """预览副本里是否放行真实输入框发送及配套停止/撤回（TOWER_PREVIEW_SEND=real）。"""
    return active() and os.environ.get("TOWER_PREVIEW_SEND", "").strip().lower() == "real"


def post_allowed(path):
    """预览下这个 POST 路径是否放行；非预览恒 True（不改既有行为）。"""
    if not active():
        return True
    if TICK_POST.fullmatch(path) and os.environ.get("TOWER_AW_DONE") and os.environ.get("TOWER_BOARD_STATUS_DIR"):
        return True
    if path == "/themes/snippets" and (os.environ.get("TOWER_THEMES_DIR") or os.environ.get("TOWER_SNIPPETS_DIR")):
        return True
    if path == "/ui-prefs" and os.environ.get("TOWER_UI_PREFS"):
        return True
    from tower_app.features.web.core import mirror_plugins  # 用到才取，正式看板走不到这里
    one = mirror_plugins.route("POST", path)
    if one and one[1].preview and os.environ.get(one[1].preview):  # 插件写明：数据指到隔离目录才放行
        return True
    if send_live() and SEND_LIVE_POST.fullmatch(path):
        return True
    return send_dryrun() and bool(SEND_POST.fullmatch(path))


def starts_background_workers():
    """预览不起停放收口/提醒/推送/自动挂父/额度采集这些会动真实状态或外发的线程。"""
    return not active()


def exit_with_code(program, gap=30):
    """代码目录被删掉（工作树收掉了）就自己退出，免得没人管的预览一直占着内存和端口。
    连着两次都看不到才算，换文件的那一瞬不误判。"""
    program, gone = os.path.abspath(program), 0

    def look():
        nonlocal gone
        gone = 0 if os.path.exists(program) else gone + 1
        if gone >= 2:
            try:
                print("代码目录已删除，预览退出", flush=True)
            finally:  # 日志管道早断了也照样退
                os._exit(0)
    background.every(look, gap, first=gap, name="preview-exit")
