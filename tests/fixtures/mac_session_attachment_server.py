"""Render Mac XCTest's page with the real card, lightbox, Office and signed file handlers."""
import base64
import os
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "skills/central-hub/scripts")]
from tower_app.features.web.chat import mirror_ui_ctl, session_files
from tower_app.features.web.core import mirror_ui_viewer
from tower_app.features.sessions.launch import mirror_ui_openrt

PIXEL = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")
KEY = "local-test-key"


def page(directory, embed=False):
    uploads = directory / "uploads"
    uploads.mkdir()
    session_files._roots = lambda: {"uploads": uploads}
    keyfile = directory / "key"
    keyfile.write_text(KEY)
    os.environ["TOWER_MIRROR_KEY_FILE"] = str(keyfile)
    files = []
    for name in ["photo.png", "archive.zip", "voice.m4a", "脚本.command", "office.xlsx", "expired.bin"]:
        file = uploads / name
        file.write_bytes(PIXEL if name == "photo.png" else bytes([0, 255, 1, 2]))
        files.append(str(file))
    cards = session_files.cards("\n".join(files))
    (uploads / "expired.bin").unlink()
    style = ("<style>.session-file,.sf-share,.sf-file,.shot{display:inline-block} .session-file{display:block}\n"
             "    svg,img{width:32px;height:32px}</style>")
    chat = f"""{style}{mirror_ui_viewer.HEAD}<div class="chat"><div class="in">{cards}</div></div>
    <script>
    const $=id=>document.getElementById(id), c=document.querySelector('.chat'), mounts=[], hooks=[], sl=null;
    var gap=()=>0;
    window.fetch=async (u,o)=>{{
      if(u==='/open')window.openedFile=JSON.parse(o.body).file;
      return {{ok:true,json:async()=>({{apps:[],config:{{rules:[]}}}})}};
    }};
    {mirror_ui_ctl.CTL_JS}
    {mirror_ui_openrt.JS}
    mounts.forEach(fn=>fn());
    </script>""".encode()
    # `/steward` 页的会话区：同源 iframe 嵌 `/s/<pane>?embed=1`，附件点击发生在子帧内。
    host = ('<style>html,body{margin:0;height:100%}iframe{display:block;width:640px;height:560px;border:0}</style>'
            '<iframe id="st-chat-frame" src="/s/test?embed=1" title="管家对话"></iframe>').encode()
    return [chat, host] if embed else chat


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/s/test":
            self.reply(200, self.server.page, "text/html; charset=utf-8")
        elif path == "/steward":
            self.reply(200, self.server.host, "text/html; charset=utf-8")
        elif path.endswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "/redirect-target")
            self.end_headers()
        elif path == "/redirect-target":
            self.server.followed = True
            self.reply(200, "unexpected redirect", "text/plain")
        elif path == "/redirect-count":
            self.reply(200, str(int(self.server.followed)), "text/plain")
        else:
            session_files.send(self, path, KEY)

    def reply(self, status, body, mime):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        chat, host = page(Path(tmp), embed=True)
        if "--html" in sys.argv:
            sys.stdout.buffer.write(chat)
        elif "--host-html" in sys.argv:
            sys.stdout.buffer.write(host)
        else:
            with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
                server.page, server.host, server.followed = chat, host, False
                print(server.server_port, flush=True)
                server.serve_forever()
