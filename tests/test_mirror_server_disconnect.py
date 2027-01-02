"""mirror_server.Handler.reply：客户端中途断开（BrokenPipe/ConnectionReset）属正常，吞掉不抛、不打堆栈。"""
import io
import unittest
from unittest import mock

from tests.test_mirror_sessions import ms  # noqa: F401  初始化 scripts 导入路径
import mirror_server as srv


class Broken(io.BytesIO):
    def __init__(self, exc):
        super().__init__()
        self.exc = exc

    def write(self, b):
        raise self.exc


class TestDisconnect(unittest.TestCase):
    def _reply(self, exc):
        h = srv.Handler.__new__(srv.Handler)
        h.command, h.path, h.wfile = "GET", "/x", Broken(exc)
        h.headers = {}
        h.client_address = ("127.0.0.1", 1)
        h.send_response = h.send_header = h.end_headers = lambda *a, **k: None
        with mock.patch.object(srv.timing, "server"):
            h.reply(200, b"data", "application/octet-stream")

    def test_broken_pipe_and_reset_are_swallowed(self):
        for exc in (BrokenPipeError(), ConnectionResetError()):
            self._reply(exc)  # 不抛即通过


if __name__ == "__main__":
    unittest.main()
