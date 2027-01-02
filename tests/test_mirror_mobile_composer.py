"""手机输入框 grow：主动换行或超宽时表单切到多行态，清空后恢复，不依赖具体 class 名。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_chat as chat


NODE_HARNESS = r"""const vm=require("vm");
const GROW=__GROW__;
const t={value:"",clientHeight:38,selectionStart:0,selectionEnd:0,selectionDirection:"forward",
  style:{height:""},wrapped:false,form:null,
  get scrollHeight(){return this.wrapped?76:38}};
const cls=new Set();
const btn={disabled:false};
const f={dataset:{},classList:{add:c=>cls.add(c),remove:c=>cls.delete(c),toggle:(c,on)=>{if(on===undefined)on=!cls.has(c);on?cls.add(c):cls.delete(c);return on},contains:c=>cls.has(c)},
  querySelector:sel=>sel==="button[type=submit]"?btn:null,requestSubmit(){},addEventListener(){}};
t.form=f;
const ctx={t,f,c:null,esBusy:false,atts:[],matchMedia:q=>({matches:/width\s*<=?\s*600px|max-width:\s*600px|pointer:\s*coarse/.test(q),media:q}),
  Math,document:{activeElement:t},window:{innerWidth:390,visualViewport:{height:800}}};
vm.createContext(ctx);
vm.runInContext(GROW,ctx);
const snap=()=>[...cls].sort().join(",");
const out={initial:snap()};
t.value="一行";t.wrapped=false;ctx.grow();
out.single=snap();out.singleHeight=t.style.height;
t.value="第一行\n第二行";t.wrapped=true;ctx.grow();
out.wrapped=snap();out.wrappedHeight=t.style.height;out.wrappedBtn=btn.disabled;
t.value="";t.wrapped=false;ctx.grow();
out.cleared=snap();out.clearedHeight=t.style.height;out.clearedBtn=btn.disabled;
t.value="一行超宽超长文本";t.wrapped=false;ctx.grow();
out.afterShortAgain=snap();out.afterShortAgainHeight=t.style.height;
t.value="一行超宽超长文本";t.wrapped=true;ctx.grow();
out.overflow=snap();out.overflowHeight=t.style.height;
t.value="";t.wrapped=false;ctx.grow();
out.final=snap();
out.btnDisabled=btn.disabled;
console.log(JSON.stringify(out));
"""


class MobileComposerGrowTest(unittest.TestCase):
    def run_grow(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("没有 node")
        js = chat.EXT_JS
        seg = js[js.index("function ready(){"):js.index("function cxUnknown(")]
        self.assertIn("function grow(", seg)
        r = subprocess.run([node, "-e", NODE_HARNESS.replace("__GROW__", json.dumps(seg))],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_wrap_and_overflow_toggle_form_class_and_clear_restores(self):
        out = self.run_grow()
        self.assertEqual(out["single"], out["initial"], "单行时不应切到多行态")
        self.assertNotEqual(out["wrapped"], out["initial"], "主动换行后表单 class 应变化")
        self.assertEqual(out["overflow"], out["wrapped"], "超宽和换行走同一个多行态")
        self.assertEqual(out["cleared"], out["initial"], "清空后表单 class 应恢复")
        self.assertEqual(out["final"], out["initial"], "再次清空仍恢复")

    def test_wrapped_height_applied_and_ready_called_each_time(self):
        out = self.run_grow()
        self.assertEqual(out["singleHeight"], "", "单行不设内联高度")
        self.assertEqual(out["wrappedHeight"], "76px", "多行按 scrollHeight 撑开")
        self.assertEqual(out["overflowHeight"], "76px", "超宽同样撑开")
        self.assertEqual(out["clearedHeight"], "", "清空清掉内联高度")
        self.assertFalse(out["wrappedBtn"], "有内容时 ready 应放开提交钮")
        self.assertTrue(out["clearedBtn"], "清空后 ready 应禁用提交钮")


if __name__ == "__main__":
    unittest.main()
