"""会话 ID 白名单：herdr pane 或 Codex 桌面线程，支持 URL 编码冒号。"""

UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
PANE_RE = r"w[0-9A-Za-z]{1,8}:p[0-9A-Za-z]{1,8}"
SESSION_RE = rf"(?:{PANE_RE}|codex:{UUID_RE})"
URL_RE = rf"(?:w[0-9A-Za-z]{{1,8}}(?::|%3[Aa])p[0-9A-Za-z]{{1,8}}|codex(?::|%3[Aa]){UUID_RE})"
