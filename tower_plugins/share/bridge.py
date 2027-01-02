"""bridge.py — 访客电脑连接的内存通道：Agent 的请求排进对应分享的队列，访客页长轮询领走、办完回传。
请求和文件内容只在内存里；服务重启即全部断开，访客要重新点连接。谁能调用由 bridge_api 把关，这里只管通道。"""
import secrets
import threading
import time
from collections import deque

POLL_WAIT = 25      # 访客页一次长轮询最多挂多久
ALIVE = 40          # 超过这么久没来问过就算断开
JOB_TIMEOUT = 30    # 单个请求等访客页回传的上限
RATE, RATE_WINDOW, PARALLEL = 60, 60, 4


class Closed(Exception):
    """连接不在了或请求没办成，文字直接给 Agent 看。"""


class _Conn:
    def __init__(self, folder, info):
        self.id, self.folder, self.since, self.info = secrets.token_urlsafe(16), folder, time.time(), info
        self.seen, self.queue, self.jobs, self.hinted = time.monotonic(), deque(), {}, False
        self.calls, self.poller = deque(), None


class Broker:
    def __init__(self):
        self._cv = threading.Condition()
        self._conns = {}

    def reset(self):
        with self._cv:
            self._conns.clear()
            self._cv.notify_all()

    def _live(self, share_id):
        """调用方持锁；顺手清掉没动静的连接。"""
        c = self._conns.get(share_id)
        if c and time.monotonic() - c.seen > ALIVE:
            self._conns.pop(share_id, None)
            self._cv.notify_all()
            return None
        return c

    def connect(self, share_id, folder, info=None):
        """新连接顶掉同一分享的旧连接（同一台设备刷新页面，或改用小软件）。info 是小软件上报的系统与能力。-> 连接号"""
        with self._cv:
            c = self._conns[share_id] = _Conn(folder, dict(info or {}))
            self._cv.notify_all()
            return c.id

    def disconnect(self, share_id, conn_id=None):
        with self._cv:
            c = self._conns.get(share_id)
            if not c or (conn_id is not None and c.id != conn_id):
                return False
            del self._conns[share_id]
            self._cv.notify_all()
            return True

    def status(self, share_id):
        with self._cv:
            c = self._live(share_id)
            return {"folder": c.folder, "since": c.since, **c.info} if c else None

    def poll(self, share_id, conn_id, wait=None):
        """访客页领一个任务；没有任务到点返回 None，连接已失效抛 Closed。"""
        end = time.monotonic() + (POLL_WAIT if wait is None else wait)
        with self._cv:
            c = self._live(share_id)
            if not c or c.id != conn_id:
                raise Closed("连接已断开")
            c.seen, me = time.monotonic(), object()
            c.poller = me  # 同一连接只留最新一个轮询，旧的立即放走，免得占住服务线程
            self._cv.notify_all()
            while not c.queue:
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self._cv.wait(left)
                if self._conns.get(share_id) is not c:
                    raise Closed("连接已断开")
                if c.poller is not me:
                    return None
            job = c.jobs[c.queue.popleft()]
            return {"id": job["id"], "op": job["op"], "args": job["args"]}

    def result(self, share_id, conn_id, job_id, payload):
        """回传结果；连接换了、任务已超时或重复回传都丢弃并返回 False。"""
        with self._cv:
            c = self._conns.get(share_id)
            job = c.jobs.get(job_id) if c and c.id == conn_id and isinstance(job_id, str) else None
            if not job or job["done"]:
                return False
            job["done"], job["payload"] = True, payload
            self._cv.notify_all()
            return True

    def submit(self, share_id, op, args, timeout=None):
        """Agent 侧：排队并等结果 -> 访客端原样回传的 payload。要访客点同意或跑命令的操作由调用方给更长的 timeout。"""
        with self._cv:
            c = self._live(share_id)
            if not c:
                raise Closed("访客电脑未连接")
            now = time.monotonic()
            calls = c.calls
            while calls and now - calls[0] > RATE_WINDOW:
                calls.popleft()
            if len(calls) >= RATE:
                raise Closed("请求太频繁，请过一分钟再试")
            if len(c.jobs) >= PARALLEL:
                raise Closed(f"最多同时 {PARALLEL} 个请求，请等前面的完成")
            calls.append(now)
            job = {"id": secrets.token_hex(8), "op": op, "args": args, "done": False, "payload": None}
            c.jobs[job["id"]] = job
            c.queue.append(job["id"])
            self._cv.notify_all()
            end = now + (JOB_TIMEOUT if timeout is None else timeout)
            try:
                while not job["done"]:
                    if self._live(share_id) is not c:
                        raise Closed("访客电脑已断开")
                    left = end - time.monotonic()
                    if left <= 0:
                        raise Closed("访客电脑响应超时")
                    self._cv.wait(left)
                if self._conns.get(share_id) is not c:
                    raise Closed("访客电脑已断开")
                return job["payload"]
            finally:
                c.jobs.pop(job["id"], None)
                if job["id"] in c.queue:
                    c.queue.remove(job["id"])

    def needs_hint(self, share_id):
        with self._cv:
            c = self._live(share_id)
            return bool(c and not c.hinted)

    def hinted(self, share_id):
        with self._cv:
            c = self._conns.get(share_id)
            if c:
                c.hinted = True


broker = Broker()
