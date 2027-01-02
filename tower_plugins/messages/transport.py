"""隔离镜像依赖的消息投递适配；提交回执不代表模型已读。"""
import http.client
import json
import subprocess
import sys
import urllib.request
from pathlib import Path


from tower_app.mcp_identity import RUNTIMES
STATUSES = {"submitted", "unknown", "failed", "queued"}
ROSTER = "http://127.0.0.1:8792/sessions/directory"
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 本机请求不走系统代理


class Transport:
    def __init__(self, bridge=None, timeout=45):
        self.bridge = Path(bridge) if bridge else (
            Path(__file__).resolve().parents[2] / "skills/central-hub/scripts/agent_message_bridge.py")
        self.timeout = timeout

    def _run(self, action, payload=None):
        return subprocess.run(
            [sys.executable, str(self.bridge), action],
            input=json.dumps(payload, ensure_ascii=False) if payload is not None else "",
            capture_output=True, text=True, timeout=self.timeout,
        )

    def snapshot(self):
        """发现失败返回 None，明确空列表才表示没有会话。"""
        try:
            result = self._run("snapshot")
            data = json.loads(result.stdout)
            if result.returncode or data is None:
                return None
            if not isinstance(data, list):
                return None
            peers = []
            for peer in data:
                if (not isinstance(peer, dict) or not all(
                        isinstance(peer.get(key), str) and peer[key]
                        for key in ("name", "runtime", "pane"))
                        or "session_id" not in peer
                        or peer["session_id"] is not None and (not isinstance(peer["session_id"], str) or not peer["session_id"])):
                    return None
                if peer["runtime"] in RUNTIMES:
                    peers.append(peer)
            return peers
        except (OSError, subprocess.TimeoutExpired, ValueError, TypeError):
            return None

    def roster(self):
        """哪个 pane 是哪个会话：问本机 Tower 服务的现成名单，十几毫秒，Mac App 认会话用的也是它。

        snapshot() 要另起进程现查，约半秒，服务答不上来时才用。名单可能晚两秒、不含嵌套的子会话，
        只用来认自己是谁；投递仍以 snapshot() 为准。"""
        try:
            with LOCAL.open(ROSTER, timeout=3) as reply:
                view = json.load(reply)["view"]
            peers = [{"session_id": row["sid"], "name": row["name"], "runtime": row["agent"], "pane": row["pane"]}
                     for row in (*view["candidates"], view["session"]) if row]
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            peers = []
        return peers or self.snapshot()

    def deliver(self, recipient, text):
        """调用最多一次；响应丢失后不推断未提交，也不自动重试。"""
        try:
            result = self._run("send", {"recipient": recipient, "text": text})
        except subprocess.TimeoutExpired:
            return {"status": "unknown", "detail": "投递响应超时，可能已提交；禁止自动重发"}
        except OSError:
            return {"status": "failed", "detail": "无法启动投递桥，尚未提交"}
        try:
            data = json.loads(result.stdout)
            if (isinstance(data, dict) and data.get("status") in STATUSES
                    and isinstance(data.get("detail"), str)):
                return data
        except (ValueError, TypeError):
            pass
        return {"status": "unknown", "detail": "投递桥未返回可信回执；禁止自动重发"}
