"""状态色单色图标：类型兜底、无障碍、遮罩素材与轮询。"""
import base64
import importlib
import json
import re
import shutil
import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_list as listing
import tower_app.features.web.chat.mirror_sessions_ui as ui


class Tags(HTMLParser):
    def handle_starttag(self, tag, attrs):
        self.attrs = dict(attrs)


class TestAgentIcons(unittest.TestCase):
    def test_known_agents_and_board_states(self):
        for agent in ("claude", "codex", None, "opencode"):
            for state, label in (("run", "在跑"), ("you", "待你指示"),
                                 ("oth", "等别人"), ("idle", "空闲")):
                with self.subTest(agent=agent, state=state):
                    tags = Tags()
                    tags.feed(listing.dot(dict(agent=agent, status="做完"), state))
                    expected = {"class": "dot", "style": f"background:var(--{state})",
                                "role": "img", "title": label, "aria-label": label}
                    if agent in ("claude", "codex", "opencode"):
                        expected["data-k"] = agent
                    self.assertEqual(tags.attrs, expected)

    def test_unknown_agents_keep_original_dot_and_escape_labels(self):
        for agent in (None, "other", 'claude" onclick="x'):
            pane = dict(agent=agent, status='空闲"<&', color="#abc")
            self.assertEqual(listing.dot(pane), '<span class="dot" style="background:#abc" '
                'role="img" title="空闲&quot;&lt;&amp;" aria-label="空闲&quot;&lt;&amp;"></span>')

    def test_header_states_and_blocked_priority(self):
        for agent in ("claude", "codex", None, "opencode"):
            for status, color in (("在跑", "#1f9d55"), ("做完", "#2f6fdb"),
                                  ("空闲", "#8b8d98"), ("不在", "#8b8d98")):
                markup = listing.dot(dict(agent=agent, status=status, color=color))
                self.assertIn(f'style="background:{color}"', markup)
                self.assertIn(f'title="{status}" aria-label="{status}"', markup)
                self.assertNotIn('data-s=', markup)
            for state in (None, "run", "you", "oth", "idle"):
                markup = listing.dot(dict(agent=agent, status="等确认"), state)
                self.assertIn('style="background:var(--old)"', markup)
                self.assertNotIn('data-s=', markup)
                self.assertIn('title="等你点选" aria-label="等你点选"', markup)

    def test_embedded_bold_svg_masks(self):
        icons = importlib.import_module("tower_app.features.web.home.mirror_agent_icons")
        for agent in ("claude", "codex", "opencode"):
            asset = icons.icon(agent)
            self.assertTrue(asset.startswith("data:image/svg+xml;base64,"))
            root = ET.fromstring(base64.b64decode(asset.split(",", 1)[1]))
            path = root.find("{http://www.w3.org/2000/svg}path")
            self.assertEqual(path.get("fill"), "black")
            if agent == "claude":
                self.assertEqual(path.get("stroke-width"), ".55")
                self.assertEqual(path.get("stroke"), "black")
                self.assertEqual(root.get("viewBox"), "-.3 -.3 24.6 24.6")
            elif agent == "codex":
                cut = root.find(".//{http://www.w3.org/2000/svg}mask/{http://www.w3.org/2000/svg}path")
                self.assertEqual(cut.get("stroke-width"), "2.25")
                self.assertEqual(path.get("mask"), "url(#cut)")
            else:
                self.assertEqual(root.get("viewBox"), "0 0 24 24")
                self.assertEqual(root.find("{http://www.w3.org/2000/svg}title").text, "DeepSeek")
            self.assertIn(f'-webkit-mask-image:url("{asset}")', ui.CSS)
            self.assertIn(f';mask-image:url("{asset}")', ui.CSS)
        self.assertIsNone(icons.icon(None))
        self.assertIsNone(icons.icon("other"))

    def test_opencode_rows_use_deepseek_whale(self):
        icons = importlib.import_module("tower_app.features.web.home.mirror_agent_icons")
        asset = icons.icon("opencode")
        self.assertIsNotNone(asset)
        self.assertIn('.dot[data-k="opencode"]{', ui.CSS)
        rule = ui.CSS.split('.dot[data-k="opencode"]{', 1)[1].split("}", 1)[0]
        self.assertIn(asset, rule)
        markup = listing.dot(dict(agent="opencode", status="在跑"), "run")
        self.assertIn('data-k="opencode"', markup)
        self.assertIn('style="background:var(--run)"', markup)
        self.assertNotIn("agent-sheen", markup)

    def test_plain_twenty_pixel_icons_and_aligned_fallback_dots(self):
        rule = ui.CSS.split('.dot[data-k]{', 1)[1].split('}', 1)[0]
        for declaration in ('width:20px', 'height:20px', 'margin:0', 'border:0',
                            'border-radius:0', 'box-shadow:none', 'opacity:1', 'filter:none',
                            '-webkit-mask-size:contain', 'mask-size:contain'):
            self.assertIn(declaration, rule)
        self.assertIn('.side a>.dot:not([data-k]),.hl>.dot:not([data-k]),#sw>.dot:not([data-k]){margin:0 6.5px}', ui.CSS)
        for removed in ('agent-sheen', 'icons-paused', '.dot[data-k][data-s=', '--art-cut'):
            self.assertNotIn(removed, ui.CSS + ui.JS)
        self.assertIsNone(re.search(r'\.dataset\.s\b', ui.JS))


@unittest.skipUnless(shutil.which("node"), "需要 node 执行轮询脚本")
class TestIconPolling(unittest.TestCase):
    def run_js(self, source):
        result = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_visibility_resumes_polling_without_animation_classes(self):
        code = ui.JS.split('document.addEventListener("visibilitychange",', 1)[1].split('window.addEventListener("pageshow"', 1)[0]
        source = """
var listener,polls=0,out=[];
var document={hidden:true,
addEventListener:(k,fn)=>{listener=fn}};function poll(){polls++}
""" + 'document.addEventListener("visibilitychange",' + code + """
listener();out.push(polls);document.hidden=false;listener();out.push(polls);
console.log(JSON.stringify(out));
"""
        self.assertEqual(self.run_js(source), [0, 1])
