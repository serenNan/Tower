"""父会话子卡片公共样式与脚本：桌面右栏页签与手机资料抽屉切换（所有工具父会话共用，不依赖具体 AI 插件）。"""

CSS = """.codexsub-running{color:var(--run)}
.codexsub-card{min-width:0;margin-bottom:12px;padding:12px;border:1px solid var(--line);border-radius:14px;background:var(--card);font-size:var(--fz);line-height:1.6;overflow-wrap:anywhere}
.codexsub-card>b{display:block;font-size:calc(var(--fz)*.93);line-height:1.4}
.codexsub-meta{display:flex;flex-wrap:wrap;gap:6px 12px;margin:6px 0;color:var(--mute);font-size:calc(var(--fz)*.78)}
.codexsub-card .in{margin-top:10px;font-size:calc(var(--fz)*.9)}.codexsub-card .in pre{white-space:pre-wrap;overflow-wrap:anywhere}
.codexsub-tabs{flex:none;margin:4px 14px 10px}.codexsub-tabs[hidden],.codexsub-body[hidden],#matbody[hidden]{display:none}
.codexsub-body{min-height:0}.rtab button{min-width:0;font-size:calc(var(--fz)*.85)}"""

JS = r"""
var CXHTML="",CXVIEW="mat";
function codexTabs(){var h='<div class="rtab"><button type="button" data-rt="work" class="'+(RT==="work"?"on":"")+'">任务和改动</button>';
if(CXHTML)h+='<button type="button" data-rt="codex" class="'+(RT==="codex"?"on":"")+'">Codex</button>';
return CXHTML?h+'</div>':""}  // 只剩「任务和改动」一个页签时整条页签栏不画
function codexSheet(){var tabs=$("codexsub-tabs"),mat=$("matbody"),body=$("codexsub-body");
if(!CXHTML){CXVIEW="mat";if(RT==="codex")RT="work"}if(tabs){tabs.hidden=!CXHTML;tabs.querySelectorAll("button").forEach(function(b){b.classList.toggle("on",b.dataset.codexView===CXVIEW)})}
if(mat)mat.hidden=CXVIEW==="codex";if(body)body.hidden=CXVIEW!=="codex"}
mounts.push(function(){var b=$("codexsub-body");CXHTML=b?b.innerHTML:"";CXVIEW="mat";codexSheet();rail()});
hooks.push(function(d){if(d.codex===undefined)return;var b=$("codexsub-body");if(b&&CXHTML!==d.codex)b.innerHTML=d.codex;CXHTML=d.codex;codexSheet();rail()});
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest("[data-codex-view]");if(!b)return;CXVIEW=b.dataset.codexView;codexSheet()});
"""
