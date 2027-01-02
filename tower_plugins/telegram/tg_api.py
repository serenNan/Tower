#!/usr/bin/env python3
"""tg_api.py — Telegram Bot API 最小封装,只给 tasks.py 的话题生命周期调用。
token 只在进程内存里走一趟:不打印、不写日志、不出现在异常信息里(异常信息去掉 URL)。
"""
import json
import os
import urllib.error
import urllib.request

from tower_app import local_config

TOKEN_ENV = "TELEGRAM_BOT_TOKEN"
CHAT_ENV = "TOWER_TG_CHAT"
ENV_FILE_VAR = "TOWER_TG_ENV"
DEFAULT_ENV_FILE = os.path.expanduser("~/.claude/channels/telegram/.env")


class TgApiError(RuntimeError):
    """`retryable=True`：没收到 HTTP 响应的网络性失败(超时/连接被断/SSL 错误等)，或
    5xx/429；`retryable=False`：收到了响应但是客户端错误(4xx，如 TOPIC_ID_INVALID)
    或 `ok:false`，重试也不会好。仍是 RuntimeError 子类，旧的 `except RuntimeError`/
    `except Exception` 调用点不用改。"""

    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


def _read_env_file(path):
    """极简 KEY=VALUE 解析,兼容 shell 可 source 的 .env(忽略注释/空行,去掉引号)。"""
    values = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                values[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def _token():
    """调用时读:先环境变量,再 .env 文件(路径可由 TOWER_TG_ENV 覆盖)。"""
    tok = os.environ.get(TOKEN_ENV)
    if tok:
        return tok
    path = os.environ.get(ENV_FILE_VAR) or DEFAULT_ENV_FILE
    return _read_env_file(path).get(TOKEN_ENV)


def tg_chat():
    """调用时读 TOWER_TG_CHAT(环境变量 > .local/tower.env);未配置返回空字符串,调用方据此整体跳过话题动作。"""
    return local_config.get(CHAT_ENV)


def tg_api(method, **params):
    """POST 到 Bot API,返回 result;失败抛 TgApiError(信息不含 URL/token,带
    retryable 分类见类注释)。HTTPError 要先于 URLError 捕获(它是子类):有 HTTP
    状态码就按状态码判重试性,没收到响应(纯 URLError,如 SSL/超时/连接被断)一律
    当值得重试。"""
    token = _token()
    if not token:
        raise TgApiError(f"telegram token 未配置,无法调用 {method}")
    url = f"https://api.telegram.org/bot{token}/{method}"
    body = json.dumps(params).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        retryable = e.code >= 500 or e.code == 429
        raise TgApiError(f"telegram API {method} 请求失败: HTTP {e.code}", retryable=retryable) from None
    except urllib.error.URLError as e:
        raise TgApiError(f"telegram API {method} 请求失败: {e.reason}", retryable=True) from None
    if not data.get("ok"):
        raise TgApiError(f"telegram API {method} 失败: {data.get('description', data)}")
    return data["result"]
