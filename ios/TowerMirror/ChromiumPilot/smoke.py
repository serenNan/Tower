"""Verify a hidden native split with two profiles on one origin, then restart."""
import http.server
import pathlib
import subprocess
import sys
import tempfile
import threading


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        path = self.path.removeprefix("/")
        previous = self.headers.get("Cookie", "")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if path in ("alpha", "beta"):
            self.send_header("Set-Cookie", f"account={path}; Max-Age=3600; HttpOnly; Path=/")
        self.end_headers()
        self.wfile.write(f"<title>received:{previous or 'empty'}</title>".encode())


def main():
    executable = pathlib.Path(sys.argv[1]).resolve(strict=True)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site) as server, tempfile.TemporaryDirectory() as profiles:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for phase in ["seed", "restore"]:
                result = subprocess.run([executable, profiles, f"http://127.0.0.1:{server.server_port}", phase],
                                        capture_output=True, text=True, timeout=45)
                if result.returncode:
                    raise RuntimeError(f"{phase} exited {result.returncode}: {result.stdout} {result.stderr}")
                expected = ["received:empty"] * 2 if phase == "seed" else ["received:account=alpha", "received:account=beta"]
                actual = [line for line in result.stdout.splitlines() if line.startswith("received:")]
                assert actual == expected, (phase, actual, expected)
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
