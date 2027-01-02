"""Codex 开线前清理 hooks 审核面板（hooks.json 改过时 Codex 会停在信任面板，吞掉任务书派发）。"""
import sys

HOOKS_TRIES, HOOKS_KEY_DELAY, HOOKS_SETTLE = 3, 0.4, 2.0
HOOKS_DIALOG_KEYS = ("2", "Enter")
HOOKS_BROWSER_KEYS = ("t", "esc")


def _squash(text):
    return "".join((text or "").split())


def panel_kind(screen):
    """Codex 是否停在 hooks 审核面板：'dialog' 启动选择面板 / 'browser' hooks 浏览器页 / None 没有。"""
    s = _squash(screen).lower()
    if "escclose" in s and ("trustall" in s or "enterreview" in s):
        return "browser"
    if "trustallandcontinue" in s or ("hooksneedreview" in s and "escskip" in s):
        return "dialog"
    return None


def plan_cmds(pane):
    """dry-run 展示用：信任面板的两条处理路径。"""
    read = ["herdr", "pane", "read", pane, "--source", "visible"]
    dialog = [["herdr", "pane", "send-keys", pane, k] for k in HOOKS_DIALOG_KEYS]
    browser = [["herdr", "pane", "send-keys", pane, k] for k in HOOKS_BROWSER_KEYS]
    return [read] + dialog + browser


def trust_hooks(pane, step, run_fn, sleep_fn, log_fn, tries=HOOKS_TRIES):
    """若停在 hooks 审核面板则自动信任并关掉；失败返回错误消息字符串，成功/无面板返回 None。"""
    def read_screen():
        rc, out, err = run_fn(["herdr", "pane", "read", pane, "--source", "visible"])
        if rc != 0:
            print(f"[open_line] {step}：herdr pane read 退出 {rc}（pane={pane}）：{err.strip()[:120]}", file=sys.stderr)
            log_fn(step, "pane read 失败", f"rc={rc}", err.strip()[:120])
            return None
        return out

    for attempt in range(tries):
        screen = read_screen()
        if screen is None:
            return None
        page = panel_kind(screen)
        if page is None:
            return None
        keys = HOOKS_DIALOG_KEYS if page == "dialog" else HOOKS_BROWSER_KEYS
        print(f"[open_line] {step}：Codex 停在 hooks 审核面板（{page}），自动信任（第 {attempt + 1} 轮）", file=sys.stderr)
        for i, key in enumerate(keys):
            if i:
                sleep_fn(HOOKS_KEY_DELAY)
            rc, out, err = run_fn(["herdr", "pane", "send-keys", pane, key])
            log_fn(step, "hooks 面板", page, f"第{attempt + 1}轮", f"key={key}", f"rc={rc}", (err or out).strip()[:80])
            if rc != 0:
                return f"发键 {key} 失败（herdr pane send-keys 退出 {rc}）：{err.strip()[:200]}"
        sleep_fn(HOOKS_SETTLE)
    screen = read_screen()
    if screen is not None and panel_kind(screen) is None:
        return None
    log_fn(step, "hooks 面板", f"{tries} 轮后仍在", f"pane={pane}")
    return (f"Codex 的 hooks 审核面板 {tries} 轮信任后仍在（pane={pane}），未派发任务书；"
            "可手动处理（面板里选 Trust all and continue，或改 ~/.codex/hooks.json 后重试）")
