"""分享页文件下载：只放 AI 给出的文件和访客自己上传的；链接绑定分享、重启后仍有效；失败留日志。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_bubbles as mb  # noqa: E402
from tests.test_share_sandbox import Base, FakeHandler, Resp, sb  # noqa: E402
from tower_app.features.web.chat import mirror_chat_img, session_files  # noqa: E402
from tower_app.features.web.core import mirror_docs  # noqa: E402
from tower_plugins.share import api as share_api, guest_feed, guest_files, guest_files_ui, store, theme_ui  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16


class FilesBase(Base):
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for d in ("delivery", "uploads/20261225", "outside"):
            (self.tmp / d).mkdir(parents=True)
        (self.tmp / "delivery/报告 a.docx").write_bytes(b"PK-report")
        (self.tmp / "delivery/别的客户合同.pdf").write_bytes(b"%PDF-secret")
        (self.tmp / "delivery/图.png").write_bytes(PNG)
        (self.tmp / "outside/内部.docx").write_bytes(b"PK-outside")
        (self.tmp / "key").write_text("k" * 32)
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_MIRROR_KEY_FILE": str(self.tmp / "key"), "TOWER_SHARE_GUARD_DIR": str(self.tmp / "guard"),
            "TOWER_UPLOAD_DIR": str(self.tmp / "uploads"), "TOWER_SHARE_FILES_LOG": str(self.tmp / "files.log"),
            "TOWER_CHAT_IMG_ROOTS": json.dumps({"tmp": str(self.tmp / "delivery")})}))
        self.enterContext(mock.patch.object(session_files, "_roots", return_value={
            "delivery": self.tmp / "delivery", "uploads": self.tmp / "uploads"}))
        guest_feed.reset()

    def bubble(self, role, text):
        bid, html = mb._bubble(role, "", text, "2026-12-25T07:00:00Z", 0, "w1:p1", docs=role == "ai")
        self.feed = {"msgs": [{"id": bid, "v": "1", "html": html}], "tok": "T1"}

    def html(self, tok):
        return self.get(f"/share/{tok}/s/m")[0].json()["msgs"][0]["html"]

    def links(self, tok):
        return re.findall(r'(?:href|src)="(/share/[^"]+/session-file/[^"?]+)', self.html(tok))

    def log(self):
        p = self.tmp / "files.log"
        return p.read_text() if p.exists() else ""


class TestWhoCanDownload(FilesBase):
    def test_file_given_by_ai_downloads_with_name_and_bytes(self):
        self.bubble("ai", f"写好了\n{self.tmp}/delivery/报告 a.docx")
        _, tok = self.share()
        r = self.get(self.links(tok)[0])[0]
        self.assertEqual((r.code, r.body), (200, b"PK-report"))
        self.assertTrue(r.headers["Content-Disposition"].startswith("attachment; filename*=UTF-8''"))

    def test_readonly_share_can_download_too(self):
        self.bubble("ai", f"{self.tmp}/delivery/报告 a.docx")
        _, tok = self.share(mode="readonly")
        self.assertEqual(self.get(self.links(tok)[0])[0].code, 200)

    def test_visitor_typing_a_path_gets_no_link(self):
        for prefix in ("[外部访客] ", "[外部访客·沙箱 0a1b2c3d4e5f] ", "主人没发完的半句[外部访客] "):
            for name in ("别的客户合同.pdf", "图.png"):
                self.bubble("me", f"{prefix}看看\n{self.tmp}/delivery/{name}")
                self.assertIn("/session-file/", self.feed["msgs"][0]["html"])  # 主人那边照旧有卡片
                _, tok = self.share()
                html = self.html(tok)
                self.assertNotIn("/session-file/", html, prefix + name)
                self.assertNotIn("/i/", html, prefix + name)
                self.assertIn(name, html)

    def test_visitor_inline_image_path_is_not_registered(self):
        self.bubble("me", f"[外部访客] 看 `{self.tmp}/delivery/图.png` 这张")
        self.assertIn('class="shot si"', self.feed["msgs"][0]["html"])
        share, tok = self.share()
        self.assertNotIn("/i/", self.html(tok))
        self.assertFalse(guest_feed.img_allowed(share, "/i/tmp/图.png"))

    def test_visitor_gets_own_upload_but_not_someone_elses(self):
        mine, other = self.tmp / "uploads/20261225/101010-我的.pdf", self.tmp / "uploads/20261225/111111-别人的.pdf"
        mine.write_bytes(b"%PDF-mine")
        other.write_bytes(b"%PDF-other")
        share, tok = self.share()
        guest_files.record_upload(share["id"], json.dumps({"path": str(mine)}).encode())
        self.bubble("me", f"[外部访客] 附件\n{mine}\n{other}")
        links = self.links(tok)
        self.assertEqual({self.get(u)[0].body for u in links}, {b"%PDF-mine"})
        _, tok2 = self.share()
        self.assertEqual(self.links(tok2), [])

    def test_upload_on_full_share_is_recorded(self):
        share, tok = self.share()
        with mock.patch.object(FakeHandler, "_post_s", lambda h, say: h.reply(200, json.dumps({"path": "/x/uploads/a.png"}), "text/plain")), \
                mock.patch.object(guest_files, "record_upload") as rec:
            self.assertEqual(self.post(share, tok, "upload", raw=b"PNG").code, 200)
        self.assertEqual(rec.call_args[0][0], share["id"])

    def test_owner_photo_still_shows_but_owner_file_has_no_link(self):
        self.bubble("me", f"看下\n{self.tmp}/delivery/图.png\n{self.tmp}/delivery/别的客户合同.pdf")
        self.pane["cwd"] = str(self.tmp / "outside")
        for access in ("full", "turn"):
            _, tok = self.share(access=access)
            links = set(self.links(tok))
            self.assertEqual([self.get(u + "?preview=1")[0].body for u in links], [PNG], access)

    def test_file_outside_delivery_dirs_has_no_url(self):
        self.bubble("ai", f"在 {self.tmp}/outside/内部.docx")
        _, tok = self.share()
        self.assertIn('class="fcard"', self.html(tok))
        self.assertEqual(self.links(tok), [])


class TestLinkScope(FilesBase):
    def setUp(self):
        super().setUp()
        self.bubble("ai", f"{self.tmp}/delivery/报告 a.docx")
        self.share_, self.tok = self.share()
        self.url = self.links(self.tok)[0]

    def test_link_survives_service_restart(self):
        guest_feed.reset()  # 重启：进程里的名单全没了
        self.assertEqual(self.get(self.url)[0].code, 200)

    def test_link_of_one_share_is_useless_in_another(self):
        _, tok2 = self.share()
        self.assertEqual(self.get(self.url.replace(self.tok, tok2))[0].code, 404)

    def test_main_site_signature_is_never_shown_and_not_accepted(self):
        raw = re.search(r'/session-file/[^"?]+', self.feed["msgs"][0]["html"])[0]
        self.assertNotIn(raw.split("/")[2], self.html(self.tok))
        self.assertEqual(self.get(f"/share/{self.tok}{raw}")[0].code, 404)

    def test_forged_paths_are_refused(self):
        sig = self.url.split("/session-file/")[1].split("/")[0]
        base = f"/share/{self.tok}/session-file/{sig}"
        for bad in ("delivery/%E5%88%AB%E7%9A%84%E5%AE%A2%E6%88%B7%E5%90%88%E5%90%8C.pdf", "delivery/../key", "delivery/..%2Fkey", "delivery/%2e%2e/key",
                    "delivery//etc/passwd", "delivery/%2Fetc%2Fpasswd", "etc/passwd", "nope/x.docx", "delivery/", "delivery/a%00.docx"):
            self.assertEqual(self.get(f"{base}/{bad}")[0].code, 404, bad)

    def test_symlink_is_refused(self):
        (self.tmp / "delivery/软链.docx").symlink_to(self.tmp / "outside/内部.docx")
        self.bubble("ai", f"{self.tmp}/delivery/软链.docx")
        self.assertEqual(self.links(self.tok), [])

    def test_changed_file_and_revoked_share_stop_working(self):
        (self.tmp / "delivery/报告 a.docx").write_bytes(b"PK-report-v2")
        self.assertEqual(self.get(self.url)[0].code, 404)
        self.bubble("ai", f"{self.tmp}/delivery/报告 a.docx")
        new = self.links(self.tok)[0]
        self.assertEqual(self.get(new)[0].body, b"PK-report-v2")
        store.revoke_share(self.share_["id"])
        self.assertEqual(self.get(new)[0].code, 404)

    def test_log_records_success_and_failure_without_token(self):
        self.get(self.url)
        self.get(self.url + "x")
        lines = self.log().splitlines()
        self.assertEqual([ln.split("\t")[3] for ln in lines], ["ok", "refused"])
        self.assertTrue(all(self.share_["id"] in ln and "报告 a.docx" in ln for ln in lines))
        self.assertNotIn(self.tok, self.log())
        self.assertNotIn(self.url.split("/session-file/")[1].split("/")[0], self.log())

    def test_log_line_cannot_be_split_by_file_name(self):
        self.get(f"/share/{self.tok}/session-file/{'a' * 64}/delivery/a%0Afake%09x.docx")
        self.assertEqual(len(self.log().splitlines()), 1)


class TestDocDownload(FilesBase):
    DOC = "/f/handoff/r.md"

    def setUp(self):
        super().setUp()
        (self.tmp / "r.md").write_text("<!-- 讲解页 -->\n# 标题")
        self.feed = {"docs": [{"key": "handoff/r.md", "url": self.DOC, "title": "标题", "mt": 1}], "msgs": [], "tok": "T"}
        self.enterContext(mock.patch.object(mirror_docs, "locate", side_effect=lambda c, r: str(self.tmp / "r.md") if (c, r) == ("handoff", "r.md") else None))

    def test_doc_downloads_original_file(self):
        _, tok = self.share()
        self.get(f"/share/{tok}/s/m")
        r = self.get(f"/share/{tok}{self.DOC}?dl=1")[0]
        self.assertEqual((r.code, r.body), (200, (self.tmp / "r.md").read_bytes()))
        self.assertEqual(r.headers["Content-Disposition"], "attachment; filename*=UTF-8''r.md")

    def test_doc_not_in_this_session_is_refused(self):
        _, tok = self.share()
        self.get(f"/share/{tok}/s/m")
        for bad in ("/f/handoff/other.md?dl=1", "/f/kehu/r.md?dl=1", "/f/handoff/..%2Fr.md?dl=1"):
            self.assertEqual(self.get(f"/share/{tok}{bad}")[0].code, 404, bad)

    def test_doc_opens_after_restart_without_reload(self):
        _, tok = self.share()
        self.get(f"/share/{tok}/s/m")
        guest_feed.reset()
        self.assertEqual(self.get(f"/share/{tok}{self.DOC}?dl=1")[0].code, 200)
        self.assertEqual(self.get(f"/share/{tok}/f/kehu/x.md")[0].code, 404)


CLICK_STUB = r"""
var L={},log=[],opened=[],Q=[];
function el(tag){return {tagName:tag,attrs:{},style:{},dataset:{},children:[],classes:[],setAttribute:function(k,v){this.attrs[k]=v},getAttribute:function(k){return this.attrs[k]===undefined?null:this.attrs[k]},
  append:function(){this.children.push.apply(this.children,arguments)},appendChild:function(x){this.children.push(x);return x},remove:function(){},focus:function(){},click:function(){log.push('save '+this.href)}}}
global.window=global;
Object.defineProperty(global,'navigator',{value:{userAgent:process.env.UA||'Chrome'},configurable:true});
global.location={pathname:'/share/TOK'};
global.document={createElement:el,querySelector:function(){return null},body:Object.assign(el('BODY'),{classList:{remove:function(){}}}),removeEventListener:function(){},addEventListener:function(n,f){(L[n]=L[n]||[]).push(f)}};
window.__shToast=function(t){log.push('toast '+t)};
window.matchMedia=function(){return {matches:process.env.WIDE==='1'}};
window.tnDocPane={open:function(k,u){log.push('pane '+k+' '+u)}};
window.tnArts={list:function(){return [{id:'f:1',kind:'file',title:'r',path:'~/x/r.docx',url:'/share/TOK/session-file/S/delivery/r.docx'},{id:'c:2',kind:'file',path:'~/y/z.docx',url:''},{id:'i:3',kind:'image',url:'/i/x'}]}};
window.fetch=function(u,o){log.push(o.method+' '+u);var c=u.indexOf(process.env.ONLY||'')>=0?+(process.env.CODE||200):200;return Promise.resolve({ok:c!==404,status:c})};
function node(classes,attrs,data,parent){var e=el('A');e.classes=classes;e.attrs=attrs||{};e.dataset=data||{};e.parent=parent;e.classList={contains:function(c){return classes.indexOf(c)>=0}};
  e.closest=function(sel){for(var n=e;n;n=n.parent)if(sel.split(',').some(function(s){s=s.trim();return s==='[data-aopen]'?n.dataset.aopen:n.classes.indexOf(s.replace(/^a?\./,''))>=0}))return n;return null};
  e.querySelector=function(s){return s==='.sf-share'?e.share:{textContent:'标题'}};return e}
function click(t){var ev={target:t,stopped:false,preventDefault:function(){},stopImmediatePropagation:function(){this.stopped=true}};L.click.forEach(function(f){f(ev)});return ev.stopped}
var card=node(['session-file']);card.share=node(['sf-share'],{href:'/share/TOK/session-file/S/delivery/r.docx?share=1'},{},card);
"""


@unittest.skipUnless(shutil.which("node"), "no node")
class TestClicks(unittest.TestCase):
    """访客点文件：一律走下载/页内看，绝不落到原生的「在主人电脑上打开」。"""

    def click(self, body, **env):
        prog = CLICK_STUB + guest_files_ui.JS + "\nvar st=" + body + ";setTimeout(function(){console.log(JSON.stringify([st,log]))},20)"
        r = subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=20, env={**os.environ, **env})
        self.assertEqual(r.returncode, 0, r.stderr[:600])
        return json.loads(r.stdout)

    WORD = "click(node(['sf-file'],{href:'/share/TOK/session-file/S/delivery/r.docx'},{path:'~/x/r.docx'},card))"
    URL = "/share/TOK/session-file/S/delivery/r.docx"

    def test_word_card_downloads_and_native_handler_never_runs(self):
        self.assertEqual(self.click(self.WORD, WIDE="1"), [True, [f"HEAD {self.URL}?share=1", f"save {self.URL}?share=1"]])

    def test_panel_file_and_inline_card_of_same_file_download(self):
        want = [True, [f"HEAD {self.URL}", f"save {self.URL}"]]
        self.assertEqual(self.click("click(node(['art-main'],{},{aopen:'f:1'}))"), want)
        self.assertEqual(self.click("click(node(['fcard'],{},{path:'/Users/me/x/r.docx'}))"), want)

    def test_file_outside_delivery_dirs_tells_visitor_to_ask(self):
        for body in ("click(node(['art-main'],{},{aopen:'c:2'}))", "click(node(['fcard'],{},{path:'~/y/z.docx'}))"):
            st, log = self.click(body)
            self.assertEqual((st, len(log)), (True, 1))
            self.assertIn("联系管理员", log[0])

    def test_changed_file_explains_instead_of_leaving_page(self):
        st, log = self.click(self.WORD, CODE="404")
        self.assertEqual(log[0], f"HEAD {self.URL}?share=1")
        self.assertIn("刷新页面", log[1])

    def test_doc_card_opens_side_pane_on_wide_and_sheet_on_phone(self):
        doc = "click(node(['sf-file'],{href:'/docs/r?doc=tower%2Fa%20b.md'},{},card))"
        self.assertEqual(self.click(doc, WIDE="1")[1], ["HEAD /share/TOK/f/tower/a%20b.md?embed=1", "pane tower/a b.md /share/TOK/f/tower/a%20b.md"])
        self.assertEqual(self.click(doc)[1], ["HEAD /share/TOK/f/tower/a%20b.md?embed=1"])

    def test_doc_card_that_cannot_be_read_in_page_is_downloaded(self):
        """卡片太早、不在这份会话清单里时页内打不开：退回下载原文件，不能比以前少一条路。"""
        doc = "click(node(['sf-file'],{href:'/docs/r?doc=tower%2Fa%20b.md'},{},card))"
        self.assertEqual(self.click(doc, CODE="404", ONLY="/f/")[1],
                         ["HEAD /share/TOK/f/tower/a%20b.md?embed=1", f"HEAD {self.URL}?share=1", f"save {self.URL}?share=1"])

    def test_wechat_explains_before_saving(self):
        self.assertEqual(self.click(self.WORD, UA="x MicroMessenger/8.0")[1], [f"HEAD {self.URL}?share=1"])

    def test_images_stay_with_native_viewer(self):
        self.assertEqual(self.click("click(node(['art-main'],{},{aopen:'i:3'}))"), [False, []])
        self.assertEqual(self.click("click(node(['sf-photo'],{},{},card))"), [False, []])


class TestTightened(FilesBase):
    """审核查出的几条绕法：文字里写图片地址、哄沙箱档 AI 复述路径、并发上传漏登记、重启后几张图一起取。"""

    def test_image_address_typed_as_text_is_not_opened(self):
        addr = "/i/tmp/%E5%9B%BE.png"
        for role, text in (("me", f"[外部访客] 看 {addr} 吧"), ("me", "[外部访客] 看 /i/tmp/图.png 吧"), ("ai", f"你说的 {addr} 我看不了")):
            guest_feed.reset()
            self.bubble(role, text)
            share, tok = self.share()
            self.html(tok)
            guest_feed.clean_json({"list": [f"看 {addr} 吧"]}, share, f"/share/{tok}", "w1:p1")
            self.assertFalse(guest_feed.img_allowed(share, "/i/tmp/图.png"), text)
            self.assertEqual(self.get(f"/share/{tok}{addr}")[0].code, 404, text)

    def test_image_given_by_ai_is_opened(self):
        self.bubble("ai", f"画好了 `{self.tmp}/delivery/图.png`")
        share, tok = self.share()
        self.html(tok)
        self.assertTrue(guest_feed.img_allowed(share, "/i/tmp/图.png"))

    def test_sandboxed_ai_repeating_a_path_gives_nothing(self):
        text = f"我不能读 {self.tmp}/delivery/别的客户合同.pdf，图也不行 `{self.tmp}/delivery/图.png`\n{self.tmp}/delivery/别的客户合同.pdf"
        for access in ("turn", "session"):
            self.pane["cwd"] = str(self.tmp / "outside")
            self.bubble("ai", text)
            self.assertIn("/session-file/", self.feed["msgs"][0]["html"])
            card = re.search(r'/session-file/[^"?]+', self.feed["msgs"][0]["html"])[0]
            self.feed["arts"] = [{"id": "f:x", "url": card, "path": "x"}]
            share, tok = self.share(access=access)
            body = self.get(f"/share/{tok}/s/m")[0].text
            self.assertNotIn("/session-file/", body, access)
            self.assertFalse(guest_feed.img_allowed(share, "/i/tmp/图.png"))
            self.assertIn("别的客户合同.pdf", body)

    def test_sandboxed_ai_can_give_project_files_but_not_secrets(self):
        self.pane["cwd"] = str(self.tmp / "delivery")
        (self.tmp / "delivery/server.pem").write_bytes(b"k")
        self.bubble("ai", f"好了\n{self.tmp}/delivery/报告 a.docx\n{self.tmp}/delivery/server.pem")
        _, tok = self.share(access="turn")
        got = set(self.links(tok))
        self.assertEqual(len(got), 1)
        self.assertEqual(self.get(got.pop())[0].body, b"PK-report")

    def test_link_stops_when_share_is_tightened_to_sandbox(self):
        self.pane["cwd"] = str(self.tmp / "outside")
        self.bubble("ai", f"{self.tmp}/delivery/报告 a.docx")
        share, tok = self.share()
        link = self.links(tok)[0]
        self.assertEqual(self.get(link)[0].code, 200)
        store.update_share(share["id"], access="turn")
        self.assertEqual(self.get(link)[0].code, 404)

    def test_opened_images_are_forgotten_when_access_changes(self):
        self.pane["cwd"] = str(self.tmp / "outside")
        self.bubble("ai", f"画好了 `{self.tmp}/delivery/图.png`")
        share, tok = self.share()
        self.html(tok)
        self.assertEqual(guest_feed.img_allowed(share, "/i/tmp/图.png"), True)
        with mock.patch.object(share_api, "sandbox_not_ready", return_value=""):
            self.assertEqual(share_api.update({"id": share["id"], "access": "turn"})[0], 200)
        guest_feed.clean_feed(self.feed, share, f"/share/{tok}", "w1:p1")  # 切换前就挂着的长轮询，拿着旧档位的分享返回
        self.assertEqual(self.get(f"/share/{tok}/i/tmp/%E5%9B%BE.png")[0].code, 404)

    def test_parallel_uploads_are_all_recorded(self):
        paths = [str(self.tmp / f"uploads/20261225/{i}.pdf") for i in range(24)]
        with ThreadPoolExecutor(24) as ex:
            list(ex.map(lambda p: guest_files.record_upload("s1", p), paths))
        self.assertEqual([p for p in paths if guest_files.guard_state.upload_owner(p) != "s1"], [])

    def test_failed_record_does_not_fail_upload(self):
        with mock.patch.object(guest_files.guard_state, "record_upload", side_effect=OSError("full")):
            guest_files.record_upload("s1", "/x/a.pdf")
        self.assertIn("upload-register OSError", self.log())

    def test_requests_after_restart_wait_for_the_first_reload(self):
        order = []

        def read():
            time.sleep(0.2)
            order.append("read")
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(lambda _: (guest_feed.prime({"id": "s1"}, read), order.append("go")), range(4)))
        self.assertEqual(order, ["read"] + ["go"] * 4)


class TestTheme(FilesBase):
    """访客自选主题：只在访客自己的浏览器里生效，没选过的保持原样。"""

    def page(self):
        _, tok = self.share(mode="readonly")
        return self.get(f"/share/{tok}")[0].text

    def test_guest_page_carries_all_choices_and_every_script_has_nonce(self):
        t = self.page()
        for text in ("mirror-appearance", "mirror-themes", "观星台", "星空", "Tivano", "Breeze", "Aura Soft", "th-btn"):
            self.assertIn(text, t, text)
        self.assertEqual(re.findall(r"<script(?![^>]*nonce=)", t), [])
        self.assertLess(t.index("tnThemeDefault="), t.index('id="mirror-themes"'))

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_unset_palette_stays_default_for_guest_and_aura_for_owner(self):
        import tower_app.features.web.core.mirror_ui_themes as ui_themes
        stub = ("global.window=global;var R={};global.location={search:''};"
                "global.document={documentElement:{dataset:R},cookie:'',head:{appendChild(){}},createElement(){return{dataset:{},remove(){}}},getElementById(){return null},addEventListener(){},querySelectorAll(){return []}};"
                "window.addEventListener=function(){};var S=%s;global.localStorage={getItem:k=>S[k]===undefined?null:S[k],setItem:(k,v)=>{S[k]=v},removeItem:k=>{delete S[k]}};")
        for pre, saved, want in (('window.tnThemeDefault="default";', "{}", "default"), ("", "{}", "aura"), ('window.tnThemeDefault="default";', '{"tn-palette":"breeze"}', "breeze")):
            r = subprocess.run(["node", "-e", stub % saved + pre + ui_themes.HEAD_JS + ";console.log(R.palette)"], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.stdout.strip(), want, r.stderr[:300])

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_scripts_are_valid(self):
        from tests import jsguard
        for js in (theme_ui.JS, guest_files_ui.JS):
            self.assertEqual(jsguard.check_syntax(js), "")

    def test_guest_theme_csp_and_builtin_only_route(self):
        """问题 2：访客页允许同源加载自带主题样式和资源，且绝不读 .local/themes。"""
        import tower_app.features.web.core.mirror_themes as themes
        user_dir = self.tmp / "user-themes"
        (user_dir / "secret").mkdir(parents=True)
        (user_dir / "secret/theme.json").write_text('{"name":"私密"}', encoding="utf-8")
        (user_dir / "secret/theme.css").write_text("html{--bg:#123456}", encoding="utf-8")
        (user_dir / "opus").mkdir(parents=True)
        (user_dir / "opus/theme.json").write_text('{"name":"我的覆盖"}', encoding="utf-8")
        (user_dir / "opus/theme.css").write_text("html{--bg:#deadbe}", encoding="utf-8")
        with mock.patch.dict(os.environ, {"TOWER_THEMES_DIR": str(user_dir)}):
            themes.reset_cache()
            _, tok = self.share(mode="readonly")
            r_page = self.get(f"/share/{tok}")[0]
            self.assertIn("style-src 'self' 'unsafe-inline'", r_page.headers["Content-Security-Policy"])
            r_css = self.get(f"/share/{tok}/theme/opus/theme.css?v=1")[0]
            self.assertEqual(r_css.code, 200)
            self.assertIn("text/css", r_css.headers["Content-Type"])
            self.assertNotIn(b"#deadbe", r_css.body)
            self.assertIn(b"/*opus*/", r_css.body)
            r_svg = self.get(f"/share/{tok}/theme/opus/night.svg")[0]
            self.assertEqual(r_svg.code, 200)
            self.assertEqual(r_svg.headers["Content-Security-Policy"], "sandbox")
            # 访客绝不能读到 .local/themes 的私密主题或穿越路径
            self.assertEqual(self.get(f"/share/{tok}/theme/secret/theme.css")[0].code, 404)
            self.assertEqual(self.get(f"/share/{tok}/theme/opus/../aura/theme.css")[0].code, 404)

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_guest_page_never_touches_owner_theme_storage_or_cookie(self):
        """问题 2：主人打开自己的分享链接，无论选什么主题或加载失败，绝不改主人的 tn-theme / Cookie。"""
        import tower_app.features.web.core.mirror_ui_themes as ui_themes
        script = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const store = { 'tn-theme': 'opus', 'tn-theme-pal': 'breeze', 'tn-skin': 'opus' };
const cookies = [];
const links = [];
const root = { dataset: {}, style: {} };
const doc = {
  documentElement: root,
  readyState: 'interactive',
  head: {
    appendChild(el) {
      links.push(el);
      setTimeout(() => {
        if (el.dataset.themeId === 'broken') el.onerror && el.onerror();
        else el.onload && el.onload();
      }, 5);
    },
  },
  createElement() {
    return {
      dataset: {}, id: '', href: '',
      getAttribute(k) { return k === 'href' ? this.href : null; },
      addEventListener() {},
      remove() { const i = links.indexOf(this); if (i >= 0) links.splice(i, 1); },
    };
  },
  getElementById(id) { return links.find((x) => x.id === id) || null; },
  querySelector() { return null; },
  querySelectorAll() { return []; },
};
Object.defineProperty(doc, 'cookie', { get() { return ''; }, set(v) { cookies.push(v); } });
const ctx = {
  document: doc,
  location: { pathname: '/share/TOK123', search: '' },
  URLSearchParams, Promise, setTimeout,
  localStorage: {
    getItem(k) { return k in store ? store[k] : null; },
    setItem(k, v) { store[k] = String(v); },
    removeItem(k) { delete store[k]; },
  },
  addEventListener() {},
};
ctx.window = ctx;
vm.runInNewContext(
  'window.tnThemeDefault="default";window.tnThemeStorageKey="tn-share-theme";' +
  'window.tnThemeNoCookie=true;window.tnThemeNoMigrate=true;' +
  'window.tnThemeBase="/share/TOK123/theme";' + HEAD_JS,
  ctx
);
(async () => {
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(root.dataset.themeId, 'default');
  assert.equal(store['tn-theme'], 'opus');
  assert.equal(store['tn-theme-pal'], 'breeze');
  assert.equal(cookies.length, 0);

  await ctx.tnThemes.set('breeze');
  assert.equal(root.dataset.themeId, 'breeze');
  assert.equal(links[0].href, '/share/TOK123/theme/breeze/theme.css');
  assert.equal(store['tn-share-theme'], 'breeze');
  assert.equal(store['tn-theme'], 'opus');
  assert.equal(cookies.length, 0);

  await ctx.tnThemes.set('broken');
  assert.equal(root.dataset.themeId, 'default');
  assert.equal(store['tn-theme'], 'opus');
  assert.equal(cookies.length, 0);
})();
"""
        r = subprocess.run(["node", "-e", f"const HEAD_JS = {json.dumps(ui_themes.HEAD_JS)};\n{script}"],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[:600])


if __name__ == "__main__":
    unittest.main()
