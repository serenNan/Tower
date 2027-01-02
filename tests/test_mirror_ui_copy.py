"""复制桥回执、浏览器回退和按钮接入；DOM/剪贴板/原生桥均用假对象。"""
import ctypes
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui
import tower_app.features.web.chat.mirror_ui_copy as copy
from tower_app.features.web.chat.mirror_ui_hs import HS_JS


@unittest.skipUnless(sys.platform == "darwin", "需要 macOS JavaScriptCore")
class CopyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = ctypes.CDLL('/System/Library/Frameworks/JavaScriptCore.framework/JavaScriptCore')
        p, size = ctypes.c_void_p, ctypes.c_size_t
        signatures = [
            ("JSGlobalContextCreate", p, [p]), ("JSGlobalContextRelease", None, [p]),
            ("JSStringCreateWithUTF8CString", p, [ctypes.c_char_p]), ("JSStringRelease", None, [p]),
            ("JSEvaluateScript", p, [p, p, p, p, ctypes.c_int, ctypes.POINTER(p)]),
            ("JSValueToStringCopy", p, [p, p, ctypes.POINTER(p)]),
            ("JSStringGetMaximumUTF8CStringSize", size, [p]),
            ("JSStringGetUTF8CString", size, [p, p, size]),
        ]
        for name, result, args in signatures:
            fn = getattr(cls.js, name)
            fn.restype, fn.argtypes = result, args

    def evaluate(self, context, source):
        script = self.js.JSStringCreateWithUTF8CString(source.encode())
        exception = ctypes.c_void_p()
        try:
            value = self.js.JSEvaluateScript(context, script, None, None, 1, ctypes.byref(exception))
            string = self.js.JSValueToStringCopy(context, exception.value or value, None)
            try:
                buffer = ctypes.create_string_buffer(self.js.JSStringGetMaximumUTF8CStringSize(string))
                self.js.JSStringGetUTF8CString(string, buffer, len(buffer))
                text = buffer.value.decode()
            finally:
                self.js.JSStringRelease(string)
            self.assertFalse(exception.value, text)
            return text
        finally:
            self.js.JSStringRelease(script)

    def run_js(self, actions, extra=""):
        setup = r'''
var __output=null,__error=null,console={log:s=>__output=s};
var window=globalThis,sent=[],writes=[],timers=new Map(),n=0,commands=0,removed=0,focused=0;
Object.defineProperty(globalThis,"navigator",{value:{userAgent:"TowerApp/1.0",
 clipboard:{writeText:t=>{writes.push(t);return Promise.resolve()}}},configurable:true});
window.isSecureContext=true;
window.webkit={messageHandlers:{tower:{postMessage:m=>sent.push(m)}}};
window.setTimeout=f=>{timers.set(++n,f);return n};window.clearTimeout=i=>timers.delete(i);
var selection={rangeCount:0,removeAllRanges:()=>{},addRange:()=>{}};
window.getSelection=()=>selection;
var document={activeElement:{focus:()=>focused++},body:{appendChild:()=>{}},
 createElement:()=>({style:{},focus:()=>{},select:()=>{},setSelectionRange:()=>{},remove:()=>removed++}),
 execCommand:()=>{commands++;return true},addEventListener:()=>{}};
function button(){return {textContent:"复制",classList:{add:()=>{},remove:()=>{}}}}
'''
        source = setup + copy.JS + extra + "\n(async()=>{" + actions + "})().catch(e=>{__error=String(e)});"
        context = self.js.JSGlobalContextCreate(None)
        try:
            self.evaluate(context, source)
            result = json.loads(self.evaluate(context, 'JSON.stringify({output:__output,error:__error})'))
            self.assertIsNone(result["error"], result["error"])
            return json.loads(result["output"])
        finally:
            self.js.JSGlobalContextRelease(context)

    def test_app_ignores_web_clipboard_and_waits_for_native_ack(self):
        data = self.run_js('''
var done=false,p=tnCopy("中文\\n`原文`").then(()=>done=true);
await Promise.resolve();if(done)throw Error("early success");
tnCopyResult(sent[0].id,true);await p;
console.log(JSON.stringify({sent,writes,commands,done,timers:timers.size}));
''')
        self.assertEqual(data["sent"][0]["type"], "copy")
        self.assertEqual(data["sent"][0]["text"], "中文\n`原文`")
        self.assertEqual((data["writes"], data["commands"], data["done"], data["timers"]), ([], 0, True, 0))

    def test_app_failure_timeout_and_throw_never_fall_back(self):
        for action in ["tnCopyResult(sent[0].id,false)", "[...timers.values()][0]()",
                       "tnCopyResult(sent[0].id,true)"]:
            with self.subTest(action=action):
                data = self.run_js('''
var p=tnCopy("x").then(()=>true,()=>false);
''' + action + ';console.log(JSON.stringify({ok:await p,writes,commands,timers:timers.size}));')
                self.assertEqual(data, dict(ok=action.endswith("true)"), writes=[], commands=0, timers=0))
        data = self.run_js('''
webkit.messageHandlers.tower.postMessage=()=>{throw Error("bridge")};
console.log(JSON.stringify(await tnCopy("x").then(()=>true,()=>false)));
''')
        self.assertFalse(data)

    def test_independent_requests_ignore_unknown_and_duplicate_acks(self):
        self.assertTrue(self.run_js('''
var a=tnCopy("a"),b=tnCopy("b");tnCopyResult("unknown",true);
tnCopyResult(sent[1].id,true);tnCopyResult(sent[0].id,true);tnCopyResult(sent[0].id,false);
await Promise.all([a,b]);console.log(JSON.stringify(timers.size===0&&sent[0].id!==sent[1].id));
'''))

    def test_non_app_uses_clipboard_even_when_bridge_exists(self):
        data = self.run_js('''
navigator.userAgent="Safari";await tnCopy("web");console.log(JSON.stringify({sent,writes,commands}));
''')
        self.assertEqual(data, dict(sent=[], writes=["web"], commands=0))

    def test_missing_bridge_uses_browser(self):
        data = self.run_js('''
delete window.webkit;await tnCopy("web");console.log(JSON.stringify(writes));
''')
        self.assertEqual(data, ["web"])

    def test_app_still_uses_native_when_insecure_or_without_clipboard(self):
        self.assertTrue(self.run_js('''
window.isSecureContext=false;delete navigator.clipboard;
var p=tnCopy("x");tnCopyResult(sent[0].id,true);await p;
console.log(JSON.stringify(sent.length===1&&commands===0));
'''))

    def test_browser_sync_throw_and_rejection_fall_back(self):
        for result in ['throw Error("denied")', 'return Promise.reject(Error("denied"))']:
            with self.subTest(result=result):
                data = self.run_js('''
navigator.userAgent="Safari";navigator.clipboard.writeText=()=>{''' + result + '''};
await tnCopy("web");console.log(JSON.stringify({commands,removed,focused}));
''')
                self.assertEqual(data, dict(commands=1, removed=1, focused=1))

    def test_insecure_or_missing_api_uses_exec_command(self):
        for change in ["window.isSecureContext=false", "delete navigator.clipboard",
                       "navigator.clipboard={}"]:
            with self.subTest(change=change):
                data = self.run_js('navigator.userAgent="Safari";' + change + ''';
await tnCopy("web");console.log(JSON.stringify({writes,commands,removed}));
''')
                self.assertEqual(data, dict(writes=[], commands=1, removed=1))

    def test_failed_exec_command_rejects_and_removes_textarea(self):
        for result in ["return false", 'throw Error("disabled")']:
            with self.subTest(result=result):
                data = self.run_js('''
navigator.userAgent="Safari";window.isSecureContext=false;
document.execCommand=()=>{''' + result + '''};
var ok=await tnCopy("web").then(()=>true,()=>false);
console.log(JSON.stringify({ok,removed,focused}));
''')
                self.assertEqual(data, dict(ok=False, removed=1, focused=1))

    def test_hs_success_only_after_ack_and_strips_markup(self):
        data = self.run_js('''
var b=button();hsCopy(b,"**标题** `中文`\\n1. 原文");await Promise.resolve();
if(b.textContent!=="复制")throw Error("early checkmark");
tnCopyResult(sent[0].id,true);await Promise.resolve();await Promise.resolve();
console.log(JSON.stringify({label:b.textContent,text:sent[0].text}));
''', HS_JS)
        self.assertEqual(data, dict(label="✓", text="标题 中文\n1. 原文"))

    def test_hs_failure_is_visible(self):
        data = self.run_js('''
var b=button();hsCopy(b,"x");tnCopyResult(sent[0].id,false);
await Promise.resolve();await Promise.resolve();console.log(JSON.stringify(b.textContent));
''', HS_JS)
        self.assertEqual(data, "请手动复制")

    def test_code_button_uses_exact_text_and_acknowledges_native_result(self):
        function = ui.JS[ui.JS.index("function copy(b)"):ui.JS.index("function gap()")]
        for ok in [True, False]:
            with self.subTest(ok=ok):
                data = self.run_js('''
var pre={innerText:"  code `原样`\\n"},b=button();b.parentNode={querySelector:()=>pre};
document.createRange=()=>({selectNodeContents:()=>{}});
copy(b);await Promise.resolve();if(b.textContent!=="复制")throw Error("early success");
tnCopyResult(sent[0].id,''' + json.dumps(ok) + ''');await Promise.resolve();await Promise.resolve();
console.log(JSON.stringify({label:b.textContent,text:sent[0].text}));
''', function)
                self.assertEqual(data, dict(label="✓" if ok else "请手动复制", text="  code `原样`\n"))

    def test_browser_fallback_restores_selection(self):
        self.assertEqual(self.run_js('''
navigator.userAgent="Safari";window.isSecureContext=false;var restored=[];
selection.rangeCount=1;selection.getRangeAt=()=>({cloneRange:()=>"old selection"});
selection.addRange=r=>restored.push(r);await tnCopy("x");console.log(JSON.stringify(restored));
'''), ["old selection"])

    def test_session_injects_helper_once_before_buttons(self):
        self.assertEqual(ui.JS.count(copy.JS), 1)
        self.assertLess(ui.JS.index(copy.JS), ui.JS.index("function copy(b)"))
        self.assertIn("tnCopy(txt)", ui.JS)
        self.assertIn("tnCopy(txt)", HS_JS)
        self.assertNotIn("navigator.clipboard", HS_JS)
        self.assertEqual(copy.JS.count('execCommand("copy")'), 1)
