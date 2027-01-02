import os
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "ios/TowerMirror/Scripts/inject-ats-hosts.sh"
PB = "/usr/libexec/PlistBuddy"


@unittest.skipUnless(os.path.exists(PB), "需要 macOS PlistBuddy")
class InjectAtsHostsTest(unittest.TestCase):
    def run_script(self, hosts, files=()):
        with tempfile.TemporaryDirectory() as d:
            build = Path(d, "build")
            build.mkdir()
            with open(build / "Info.plist", "wb") as f:
                plistlib.dump({"CFBundleName": "x"}, f)
            cwd = Path(d, "cwd")
            cwd.mkdir()
            for n in files:
                (cwd / n).write_text("")
            env = dict(os.environ, TARGET_BUILD_DIR=str(build), INFOPLIST_PATH="Info.plist",
                       TOWER_ATS_HOSTS=hosts)
            r = subprocess.run(["sh", str(SCRIPT)], cwd=cwd, env=env, capture_output=True, text=True)
            with open(build / "Info.plist", "rb") as f:
                info = plistlib.load(f)
            return r, info.get("NSAppTransportSecurity", {}).get("NSExceptionDomains", {})

    def test_hosts_become_exception_domains(self):
        r, doms = self.run_script("example.test, 10.0.0.1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(doms), ["10.0.0.1", "example.test"])
        self.assertTrue(all(v["NSExceptionAllowsInsecureHTTPLoads"] for v in doms.values()))

    def test_bare_star_is_not_globbed(self):
        r, doms = self.run_script("*", files=("secret-a", "secret-b"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(doms, {})
        self.assertEqual(r.stderr.count("warning:"), 1)
        self.assertNotIn("secret-a", r.stderr)


if __name__ == "__main__":
    unittest.main()
