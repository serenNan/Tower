"""「在等你」顶部卡片折叠记忆：同一真实会话各自记（localStorage，按 pane+sess 分键），
新会话默认展开、不继承别的会话状态；内容更新/重绘/软切回/刷新后保持最后选择。
用 node 跑 mirror_decide 源码，配一个最小 DOM/localStorage 桩，只装被调到的接口。"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_decide as mirror_decide

DOM = r"""
var window={};global.window=window;var document=null;global.document=document;
function match(n,sel){var m=sel.match(/^\[data-dc="?([^"\]]*)"?\]$/);if(m)return n.dataset.dc===m[1];if(sel==="[data-dc]")return !!n.dataset.dc;if(sel[0]===".")return sel.slice(1).split(".").every(function(c){return n.className.split(" ").indexOf(c)>=0});if(sel[0]==="#")return n.id===sel.slice(1);return n.tagName===sel}
function alltext(n){var t=n._own!=null?String(n._own):"";n.children.forEach(function(c){if(c.tagName!=="#text")t+=alltext(c);else t+=c.textContent});return t}
function mkcls(el){return{add:function(c){if((el.className||"").split(" ").indexOf(c)<0)el.className=(el.className+" "+c).trim()},remove:function(c){el.className=(el.className||"").split(" ").filter(function(x){return x&&x!==c}).join(" ")},toggle:function(c,on){var has=(el.className||"").split(" ").indexOf(c)>=0,go=on===undefined?!has:!!on;if(go)this.add(c);else this.remove(c);return go},contains:function(c){return (el.className||"").split(" ").indexOf(c)>=0}}}
function El(tag){this.tagName=tag;this.children=[];this.parentNode=null;this.dataset={};this.className="";this._html="";this.value="";this.hidden=false;this._own="";this.classList=mkcls(this)}
El.prototype.appendChild=function(c){c.parentNode=this;this.children.push(c);return c};
El.prototype.querySelectorAll=function(sel){var o=[];(function w(n){n.children.forEach(function(c){if(match(c,sel))o.push(c);w(c)})})(this);return o};
El.prototype.querySelector=function(sel){var a=this.querySelectorAll(sel);return a.length?a[0]:null};
El.prototype.contains=function(x){var n=x;while(n){if(n===this)return true;n=n.parentNode}return false};
El.prototype.closest=function(sel){var n=this;while(n){if(match(n,sel))return n;n=n.parentNode}return null};
El.prototype.setAttribute=function(){};El.prototype.addEventListener=function(t,f){(this._ev=this._ev||{})[t]=(this._ev[t]||[]).concat(f)};El.prototype.fire=function(t,tgt){var b=tgt||this,e={target:b,type:t};(this._ev&&this._ev[t]||[]).forEach(function(f){f(e)})};
El.prototype.fireDeep=function(t){var n=this;(this._ev&&this._ev[t]||[]).forEach(function(f){f({target:n,type:t})})};El.prototype.getBoundingClientRect=function(){return{top:0,left:0,width:0,height:0,bottom:0}};El.prototype.scrollIntoView=function(){};El.prototype.focus=function(){};
Object.defineProperty(El.prototype,"textContent",{get:function(){return alltext(this)},set:function(v){this._own=v;this.children=[]}});
Object.defineProperty(El.prototype,"innerHTML",{get:function(){return this._html},set:function(v){this._html=v;this.children=[];parse(this,v)}});
function parse(root,html){var re=/<(\/?)([a-zA-Z]+)([^>]*?)(\/?)>|([^<]+)/g,stk=[root],t;
while((t=re.exec(html))){if(t[5]!=null){var tx=new El("#text");tx.textContent=t[5];var pn=stk[stk.length-1];if(pn.tagName==="textarea")pn.value=t[5];else pn.appendChild(tx);continue}
var close=t[1],tag=t[2].toLowerCase(),attrs=t[3]||"",selfc=t[4]==="/";
if(close){if(stk.length>1)stk.pop();continue}
var el=new El(tag);var cm=attrs.match(/class="([^"]*)"/);if(cm)el.className=cm[1];
var dm=attrs.match(/data-dc="([^"]*)"/);if(dm)el.dataset.dc=dm[1];var im=attrs.match(/data-v="([^"]*)"/);if(im)el.dataset.v=im[1];
stk[stk.length-1].appendChild(el);if(!selfc)stk.push(el)}return root}
function makeDoc(){var d={body:new El("body"),head:new El("head")};
d.getElementById=function(id){if(id==="dc-top")return d.body.querySelector(".dc-top");if(id==="dc-css")return null;return d.body.querySelector("#"+id)||d.body.querySelector("."+id)};
d.createElement=function(t){return new El(t)};d.activeElement=null;d.defaultView={_ev:{},addEventListener:function(t,f){(this._ev[t]=this._ev[t]||[]).push(f)},scrollY:0,fire:function(t){var self=this;(this._ev[t]||[]).forEach(function(f){f({})})}};
d.querySelector=function(s){return d.body.querySelector(s)};d.querySelectorAll=function(s){return d.body.querySelectorAll(s)};return d}
"""


def run(expr, store="{}", broken=False):
    src = mirror_decide.MAIN.replace("</script>", "")
    if broken:
        ls = "var localStorage={getItem:function(){throw new Error('no')},setItem:function(){throw new Error('no')}};"
    else:
        ls = "var LS=" + store + ";var localStorage={getItem:function(k){return k in LS?LS[k]:null},setItem:function(k,v){LS[k]=String(v)}};"
    r = subprocess.run(["node", "-e", DOM + "\n" + ls + "\n" + src + "\n" + expr], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


SETUP = '''
var D1=makeDoc();var h1=new El("div");h1.className="dc-top";D1.body.appendChild(h1);document=D1;global.document=D1;
window.DC_CSS=".dc-card";
window.Decide.attach({A:{items:[],loaded:false,pane:"w1:p7",sess:"#K 测试"},doc:function(){return D1},E:function(x){return String(x==null?"":x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 先做甲吗 2. 做乙吗"});
'''


class TestFoldMemory(unittest.TestCase):
    def test_new_session_defaults_expanded(self):
        out = run(SETUP + 'var c=D1.body.querySelector(".dc-card");console.log(JSON.stringify({open:c.classList.contains("open"),em:c.querySelector("em").textContent,bd:!!c.querySelector(".dc-bd")}));')
        self.assertEqual(json.loads(out), {"open": True, "em": "收起", "bd": True})

    def test_fold_then_redraw_and_switch_back_keeps_folded(self):
        expr = SETUP + '''
        h1.fire("click",D1.body.querySelector("[data-dc=fold]"));var A1=D1.body.querySelector(".dc-card").classList.contains("open");
        window.Decide.paint();var A2=D1.body.querySelector(".dc-card").classList.contains("open");
        var D2=makeDoc();var h2=new El("div");h2.className="dc-top";D2.body.appendChild(h2);document=D2;global.document=D2;
        window.Decide.attach({A:{items:[],loaded:false,pane:"w1:pB",sess:"#B"},doc:function(){return D2},E:function(x){return String(x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 另一个会话在等"});
        var B=D2.body.querySelector(".dc-card").classList.contains("open");
        document=D1;global.document=D1;
        window.Decide.attach({A:{items:[],loaded:false,pane:"w1:p7",sess:"#K 测试"},doc:function(){return D1},E:function(x){return String(x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 先做甲吗 2. 做乙吗"});
        var A3=D1.body.querySelector(".dc-card").classList.contains("open");
        console.log(JSON.stringify({A1:A1,A2:A2,B:B,A3:A3,keys:Object.keys(LS).sort()}));
        '''
        self.assertEqual(json.loads(run(expr)), {"A1": False, "A2": False, "B": True, "A3": False, "keys": ["tn-dc-w1:p7"]})

    def test_expand_then_switch_back_stays_expanded_and_survives_refresh(self):
        expr = SETUP + '''
        h1.fire("click",D1.body.querySelector("[data-dc=fold]"));h1.fire("click",D1.body.querySelector("[data-dc=fold]"));
        console.log(JSON.stringify({open:D1.body.querySelector(".dc-card").classList.contains("open"),store:LS}));
        '''
        out = json.loads(run(expr))
        self.assertTrue(out["open"])
        out2 = json.loads(run(SETUP + 'var c=D1.body.querySelector(".dc-card");console.log(JSON.stringify({open:c.classList.contains("open"),em:c.querySelector("em").textContent}));', store=json.dumps(out["store"])))
        self.assertEqual(out2, {"open": True, "em": "收起"})

    def test_folded_state_survives_refresh(self):
        st = json.loads(run(SETUP + 'h1.fire("click",D1.body.querySelector("[data-dc=fold]"));console.log(JSON.stringify(LS));'))
        out = json.loads(run(SETUP + 'var c=D1.body.querySelector(".dc-card");console.log(JSON.stringify({open:c.classList.contains("open"),em:c.querySelector("em").textContent,body:!!c.querySelector(".dc-bd")}));', store=json.dumps(st)))
        self.assertEqual(out, {"open": False, "em": "展开", "body": True})

    def test_same_pane_new_doc_keeps_choice(self):
        # 同 pane 同条目换文档/重attach：保持用户当前选择（pane 不复用，条目级记忆）
        expr = SETUP + '''
        h1.fire("click",D1.body.querySelector("[data-dc=fold]"));
        window.Decide.attach({A:{items:[],loaded:false,pane:"w1:p7",sess:"#同条目另一份文档"},doc:function(){return D1},E:function(x){return String(x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 另一文档在等"});
        console.log(JSON.stringify({open:D1.body.querySelector(".dc-card").classList.contains("open"),keys:Object.keys(LS)}));
        '''
        out = json.loads(run(expr))
        self.assertFalse(out["open"])
        self.assertEqual(out["keys"], ["tn-dc-w1:p7"])

    def test_no_pane_uses_no_key_and_defaults_expanded(self):
        # 没有 pane 就不记，默认展开，不拿标题/文档内容当 key
        expr = '''
        var D1=makeDoc();var h1=new El("div");h1.className="dc-top";D1.body.appendChild(h1);document=D1;global.document=D1;window.DC_CSS=".dc-card";
        window.Decide.attach({A:{items:[],loaded:false,pane:"",sess:"#无pane"},doc:function(){return D1},E:function(x){return String(x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 甲"});
        h1.fire("click",D1.body.querySelector("[data-dc=fold]"));
        window.Decide.attach({A:{items:[],loaded:false,pane:"",sess:"#无pane"},doc:function(){return D1},E:function(x){return String(x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 甲"});
        console.log(JSON.stringify({open:D1.body.querySelector(".dc-card").classList.contains("open"),keys:Object.keys(LS)}));
        '''
        out = json.loads(run(expr))
        self.assertTrue(out["open"])
        self.assertEqual(out["keys"], [])

    def test_scroll_does_not_override_manual_expand(self):
        # 手动展开 A -> 焦点进正文 -> scroll>60 -> 切 B -> 回 A 仍展开
        expr = SETUP + '''
        h1.fire("click",D1.body.querySelector("[data-dc=fold]"));  // 折
        h1.fire("click",D1.body.querySelector("[data-dc=fold]"));  // 展（手动选择=展开）
        D1.defaultView.scrollY=200;D1.activeElement=null;D1.defaultView.fire("scroll");
        var afterScroll=D1.body.querySelector(".dc-card").classList.contains("open");
        var stored=LS["tn-dc-w1:p7"];
        var D2=makeDoc();var h2=new El("div");h2.className="dc-top";D2.body.appendChild(h2);document=D2;global.document=D2;
        window.Decide.attach({A:{items:[],loaded:false,pane:"w1:pB",sess:"#B"},doc:function(){return D2},E:function(x){return String(x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 另一个会话在等"});
        document=D1;global.document=D1;
        window.Decide.attach({A:{items:[],loaded:false,pane:"w1:p7",sess:"#K 测试"},doc:function(){return D1},E:function(x){return String(x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 先做甲吗 2. 做乙吗"});
        console.log(JSON.stringify({afterScroll:afterScroll,stored:stored,back:A1open()}));
        function A1open(){return D1.body.querySelector(".dc-card").classList.contains("open")}
        '''
        out = json.loads(run(expr))
        self.assertTrue(out["afterScroll"])  # 滚动没把手动展开收掉
        self.assertEqual(out["stored"], "1")  # 存储记录仍是展开
        self.assertTrue(out["back"])  # 切回仍展开

    def test_scroll_autocollapses_then_back_defaults_expanded(self):
        # 无手动选择：滚动自动收起（不落盘）-> 切 B -> 回 A 仍默认展开，且存储无该键
        expr = SETUP + '''
        D1.defaultView.scrollY=200;D1.defaultView.fire("scroll");
        var afterScroll=D1.body.querySelector(".dc-card").classList.contains("open");
        var D2=makeDoc();var h2=new El("div");h2.className="dc-top";D2.body.appendChild(h2);document=D2;global.document=D2;
        window.Decide.attach({A:{items:[],loaded:false,pane:"w1:pB",sess:"#B"},doc:function(){return D2},E:function(x){return String(x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 乙"});
        document=D1;global.document=D1;
        window.Decide.attach({A:{items:[],loaded:false,pane:"w1:p7",sess:"#K 测试"},doc:function(){return D1},E:function(x){return String(x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 先做甲吗 2. 做乙吗"});
        console.log(JSON.stringify({afterScroll:afterScroll,back:D1.body.querySelector(".dc-card").classList.contains("open"),keys:Object.keys(LS)}));
        '''
        out = json.loads(run(expr))
        self.assertFalse(out["afterScroll"])  # 自动收起临时生效
        self.assertTrue(out["back"])  # 回来仍默认展开
        self.assertEqual(out["keys"], [])  # 自动收起没落盘

    def test_storage_unavailable_manual_fold_survives_reattach(self):
        # 存储不可用：A 手动折 -> 重新 attach（同 pane）仍折，靠按 pane 的内存兜底
        body = '''
        var D1=makeDoc();var h1=new El("div");h1.className="dc-top";D1.body.appendChild(h1);document=D1;global.document=D1;window.DC_CSS=".dc-card";
        window.Decide.attach({A:{items:[],loaded:false,pane:"w1:p7",sess:"#K"},doc:function(){return D1},E:function(x){return String(x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 甲"});
        h1.fire("click",D1.body.querySelector("[data-dc=fold]"));
        window.Decide.attach({A:{items:[],loaded:false,pane:"w1:p7",sess:"#K"},doc:function(){return D1},E:function(x){return String(x)},api:function(){return Promise.resolve({items:[]})},toast:function(){},aw:"1. 甲"});
        console.log(JSON.stringify({open:D1.body.querySelector(".dc-card").classList.contains("open")}));
        '''
        out = json.loads(run(body, broken=True))
        self.assertFalse(out["open"])

    def test_focus_opens_when_autocollapsed_without_writing_pref(self):
        # 默认展开 -> 无手动选择滚动临时收起 -> 偏好仍展开(无存储键) -> focus 应能打开且不落盘
        expr = SETUP + '''
        D1.defaultView.scrollY=200;D1.defaultView.fire("scroll");
        var collapsed=!D1.body.querySelector(".dc-card").classList.contains("open");
        window.Decide.focus({idx:0,text:"在等你"});
        var reopened=D1.body.querySelector(".dc-card").classList.contains("open");
        console.log(JSON.stringify({collapsed:collapsed,reopened:reopened,keys:Object.keys(LS)}));
        '''
        out = json.loads(run(expr))
        self.assertTrue(out["collapsed"])
        self.assertTrue(out["reopened"])
        self.assertEqual(out["keys"], [])

    def test_storage_unavailable_falls_back_expanded(self):
        out = run(SETUP + 'console.log(JSON.stringify({open:D1.body.querySelector(".dc-card").classList.contains("open")}));', broken=True)
        self.assertEqual(json.loads(out), {"open": True})

    def test_fold_does_not_post_and_keeps_form_values(self):
        expr = '''
        var D1=makeDoc();var h1=new El("div");h1.className="dc-top";D1.body.appendChild(h1);document=D1;global.document=D1;window.DC_CSS=".dc-card";var posted=[];
        window.Decide.attach({A:{items:[],loaded:false,pane:"w1:p7",sess:"#K"},doc:function(){return D1},E:function(x){return String(x)},api:function(b){posted.push(b);return Promise.resolve({items:[]})},toast:function(){},aw:"1. 甲 2. 乙"});
        var ta=D1.body.querySelector(".dc-t");if(ta)ta.value="还没发的补充";
        h1.fire("click",D1.body.querySelector("[data-dc=fold]"));
        var ta2=D1.body.querySelector(".dc-t");
        console.log(JSON.stringify({posted:posted.length,val:ta2?ta2.value:null,open:D1.body.querySelector(".dc-card").classList.contains("open")}));
        '''
        self.assertEqual(json.loads(run(expr)), {"posted": 0, "val": "还没发的补充", "open": False})


if __name__ == "__main__":
    unittest.main()
