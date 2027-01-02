"""mirror_macbtn.py — 各页统一的「Mac 上打开」按钮（笔记本图标）：HTML、CSS、点击处理脚本。
按钮只带要打开什么（data-body，对应 POST /open 的四种 body）；CSRF token 取页面 <body data-csrf>，点了不改按钮内容：成功只闪 0.3s 按下态（.mb-ok），失败把 title 改成「没打开（状态码）」并红描边 1.5s（.mb-err）。"""
import html, json

LAPTOP = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h14v10H5zM2.5 19h19"/></svg>'

CSS = """.macbtn{display:inline-flex;align-items:center;gap:6px;cursor:pointer}.macbtn svg{flex:none;width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.macbtn[disabled]{opacity:.6}.macbtn.mb-ok{transform:scale(.92)}.macbtn.mb-err{border-color:#d33!important;color:#d33}
.macbtn.ibtn{justify-content:center;width:36px;height:36px;padding:0;border:1px solid var(--line);border-radius:10px;background:none;color:var(--faint)}.macbtn.ibtn:hover{color:var(--fg)}
html.onmac .macbtn[data-body*='"web"']{display:none}"""

JS = """<script>if(/^(localhost|127\\.0\\.0\\.1)$/.test(location.hostname))document.documentElement.classList.add("onmac");  // 本来就在 Mac 上，「在 Mac 打开网页」没意义
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest(".macbtn");if(!b||b.disabled)return;e.preventDefault();e.stopPropagation();
var t=b.dataset.tok||document.body.dataset.csrf||"",T=b.title,fl=function(c,ms){b.classList.add(c);setTimeout(function(){b.classList.remove(c)},ms)},
bad=function(m){b.title=m;fl("mb-err",1500);setTimeout(function(){b.title=T},1500)};b.disabled=true;
fetch("/open",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":t},body:b.dataset.body})
.then(function(r){r.ok?fl("mb-ok",300):bad("没打开（"+r.status+"）")}).catch(function(){bad("没打开")})
.then(function(){setTimeout(function(){b.disabled=false},600)})},true)</script>"""


FOLDER = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7V5h6l2 2h10v12H3z"/></svg>'
TERM = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3.5 5h17v14h-17zM7 9.5l3 2.5-3 2.5M12.5 15h4.5"/></svg>'


def btn(body, label="Mac 上打开", cls="mi", title="在 Mac 上打开", icon=LAPTOP):
    """body: {"pane": id} / {"doc": "栏目/相对路径"} / {"reveal": "栏目/相对路径"} / {"folder": 公司} / {"web": 路径}；cls 给各页按自己的按钮样式。"""
    return (f'<button type="button" class="{cls} macbtn" title="{title}" data-body="{html.escape(json.dumps(body, ensure_ascii=False))}">'
            f'{icon}{html.escape(label)}</button>')
