"""讲解页 ⌘F / Ctrl+F 打开页内查找：外层页面和正文 iframe 里按都生效；带 Shift/Alt 或没按修饰键不拦。"""
import json
import shutil
import subprocess
import unittest

import tower_plugins.docs.mirror_docs_find as find
import tower_plugins.docs.mirror_docs_js as js

NODE = shutil.which("node")


@unittest.skipUnless(NODE, "没装 node")
class FindKeyTest(unittest.TestCase):
    def test_is_find_key(self):
        cases = [({"metaKey": True, "key": "f"}, True), ({"ctrlKey": True, "key": "F"}, True),
                 ({"key": "f"}, False), ({"metaKey": True, "shiftKey": True, "key": "f"}, False),
                 ({"metaKey": True, "altKey": True, "key": "f"}, False), ({"metaKey": True, "key": "g"}, False),
                 ({"metaKey": True, "key": "f", "isComposing": True}, False)]
        code = find.API + "\nprocess.stdout.write(JSON.stringify(%s.map(function(c){return TnFind.isKey(c)})))" % json.dumps([c for c, _ in cases])
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [want for _, want in cases])


class WiringTest(unittest.TestCase):
    def test_outer_page_and_iframe_both_listen(self):
        src = js.JS if hasattr(js, "JS") else "".join(v for v in vars(js).values() if isinstance(v, str))
        self.assertIn('document.addEventListener("keydown",fndKey,true)', src)
        self.assertIn('doc.addEventListener("keydown",fndKey,true)', src)


if __name__ == "__main__":
    unittest.main()
