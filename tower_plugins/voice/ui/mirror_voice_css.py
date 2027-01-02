"""语音页样式：中间一颗光球加当前这一问一答，底下三个按钮；待机时没有任何动画。小球本身在 mirror_voice_look.py。"""
from .mirror_voice_look import BALL, HALO, when

NEEDY = ('denied', 'gesture', 'elsewhere')      # 要用户动手才听得成的
TELL = ('phone', 'lost', *NEEDY)                # 光看球看不出该怎么办的，才写一句；和脚本里的 TELL 一致

MIC = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6a3 3 0 016 0v6a3 3 0 01-6 0zM5 11v1a7 7 0 0014 0v-1M12 19v3M9 22h6"/>'
       '<path class="cut" d="M4 4l16 16"/></svg>')
SPEAKER = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M11 5L6 9H3v6h3l5 4z"/>'
           '<path class="wave" d="M15.5 8.5a5 5 0 010 7M18.5 6a8.5 8.5 0 010 12"/>'
           '<path class="cut" d="M16 9l6 6M22 9l-6 6"/></svg>')
DESK_SPEAKER = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 5h18a1 1 0 011 1v10a1 1 0 01-1 1H3a1 1 0 01-1-1V6a1 1 0 011-1zM8 21h8M12 17v4"/>'
                '<path class="cut" d="M4 4l16 16"/></svg>')

ORB = BALL+'''#orb{position:relative;display:grid;place-items:center;flex:none;min-height:0;padding:0;border:0;border-radius:50%;background:none;color:var(--mute);cursor:pointer;touch-action:manipulation}
#orb .ball{width:var(--full,100%);height:var(--full,100%)}
'''

CSS = '''
.voice{position:relative;display:flex;flex-direction:column;height:100dvh;max-width:760px;margin:auto;padding:0 24px;box-sizing:border-box;color:var(--fg);font:15px/1.6 var(--sans);--lift:194px}
.voice [hidden]{display:none!important}
.voice header{display:flex;gap:4px;padding:14px 164px 6px 0;margin-left:-10px}
.voice button,.voice select,.voice input{font:inherit;color:inherit}
.voice button{cursor:pointer;min-height:44px;padding:8px 18px;border:1px solid var(--line);border-radius:22px;background:var(--card);font-weight:500}
.voice button:hover{background:var(--sel)}.voice button:disabled{opacity:.45;cursor:default}
.voice button.primary{border-color:var(--acc);background:var(--acc);color:var(--acc-fg)}.voice button.primary:hover{filter:brightness(1.08)}
.voice :focus-visible{outline:2px solid var(--done);outline-offset:2px}
.voice svg{fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.voice .ico{display:grid;place-items:center;width:44px;padding:0;border:0;border-radius:50%;background:none;color:var(--mute)}.voice .ico:hover,.voice .ico[aria-expanded=true]{background:var(--sunk);color:var(--fg)}.ico svg{width:22px;height:22px}
.mute-bar{flex:none;display:flex;align-items:center;justify-content:center;gap:10px;flex-wrap:wrap;padding:4px 0 8px}
.voice .mute-bar button{display:inline-flex;align-items:center;justify-content:center;gap:6px;min-height:34px;padding:0 14px;border:1px solid var(--line);border-radius:17px;background:var(--card);color:var(--fg);font-size:13px;font-weight:500;line-height:1;white-space:nowrap;transition:background .15s,border-color .15s,color .15s}
.voice .mute-bar button:hover{background:var(--sel)}
.voice .mute-bar button[aria-pressed=true]{border-color:var(--fg);background:var(--fg);color:var(--bg)}
@media(hover:hover){.voice .mute-bar button[aria-pressed=true]:hover{opacity:.86}}
.mute-bar svg{width:16px;height:16px;flex:none}.mute-bar .cut{display:none}.mute-bar [aria-pressed=true] .cut{display:inline}.mute-bar [aria-pressed=true] .wave{display:none}
.launch{flex:none;display:flex;align-items:center;justify-content:center;min-height:108px}.voice .launch button{min-height:50px;padding:10px 32px;font-size:16px;border-radius:25px}
.stage{--size:150px;flex:1;min-height:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:28px;padding:8px 0}
.stage.said{--size:92px;gap:16px}
'''+ORB+'''.voice #orb{width:var(--size);height:var(--size);--halo:0 10px 34px '''+HALO+'''}
@media(prefers-reduced-motion:no-preference){.sheet,#confirm{transition:opacity .15s}@starting-style{.sheet,#confirm{opacity:0}}}
.stage p{margin:0;overflow-wrap:anywhere;white-space:pre-line}.stage p:empty{display:none}
#mine,#answer{flex:0 1 auto;min-height:1.6em;max-width:100%;overflow:auto;overscroll-behavior:contain}
#mine{max-height:50%;font-size:22px;line-height:1.45;font-weight:500;text-align:center}.said #mine{flex:none;max-height:4.8em;font-size:15px;line-height:1.6;font-weight:400;color:var(--mute)}
#answer{width:fit-content;max-width:min(100%,30em);font-size:20px;line-height:1.6}
.voice .asks #mine{flex:none;max-height:1.6em;font-size:15px;line-height:1.6;font-weight:400;color:var(--mute)}.asks #answer{flex-shrink:99}
.news #answer:before{content:"结果";display:block;color:var(--run);font-size:13px;font-weight:600}
#confirm{flex:0 1 auto;min-height:0;grid-template:auto minmax(44px,1fr) auto/1fr 1fr;width:100%;max-width:440px;box-sizing:border-box;padding:16px;border:1px solid var(--line);border-radius:22px;background:var(--card);box-shadow:0 10px 30px #0002;display:grid;gap:10px}
#confirm>small,#confirmText{grid-column:1/-1;color:var(--mute);font-size:13px}#confirmText{box-sizing:border-box;min-height:0;overflow:auto;padding:10px 14px;border-radius:14px;background:var(--sunk);background:color-mix(in srgb,var(--fg) 7%,transparent);color:var(--fg);font-size:15px}
#confirm button{padding:0 10px;border:0;background:color-mix(in srgb,var(--fg) 8%,transparent)}#confirm button:hover{background:color-mix(in srgb,var(--fg) 15%,transparent)}#confirm button.primary{background:var(--acc);font-weight:600}#confirm button.primary:hover{filter:brightness(1.08)}
.voice .status{flex:none;display:flex;flex-wrap:wrap;justify-content:center;gap:0 8px;min-height:calc(1.6em + 12px);padding:6px 0;font-size:14px;text-align:center}
.status b{font-weight:500;color:var(--mute)}.status small{color:var(--mute);font-size:14px;overflow-wrap:anywhere}.status #draft{flex:1 0 100%}.status small:empty{display:none}'''+when(NEEDY, '.status b')+'''{color:var(--fg)}
/* 状态只给读屏听，不写在屏幕上 */
.voice'''+''.join(f':not([data-phase={name}])' for name in TELL)+''' :is(#phase,#hint){position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
#typed{flex:none;width:100%;max-width:520px;margin:6px auto 0}
.voice input[type=text]{width:100%;min-height:44px;box-sizing:border-box;padding:8px 16px;border:1px solid var(--line);border-radius:22px;background:var(--bg);font-size:16px}
.ctl{flex:none;display:flex;justify-content:center;gap:22px;padding:12px 0 20px}
.voice .ctl button{display:flex;flex-direction:column;align-items:center;gap:5px;min-width:64px;padding:0;border:0;border-radius:18px;background:none;color:var(--mute);font-size:12px;font-weight:400;line-height:1.4}
.ctl svg{box-sizing:border-box;width:54px;height:54px;padding:16px;border-radius:50%;background:var(--sunk);color:var(--fg)}.ctl button:hover svg{background:var(--sel)}.ctl .cut{display:none}
.ctl button[aria-pressed=true] svg,.ctl button[aria-expanded=true] svg{background:var(--fg);color:var(--bg)}.ctl [aria-pressed=true] .cut{display:inline}
.ctl #end svg,.ctl #end:hover svg{background:var(--old);color:var(--old-fg,#fff)}.ctl #end:hover svg{filter:brightness(1.08)}
.phoneOnly{flex:none;display:flex;justify-content:center;gap:10px;padding-top:6px}
.sheet{position:absolute;z-index:42;top:64px;left:24px;right:24px;max-height:calc(100% - 84px);box-sizing:border-box;overflow:auto;overscroll-behavior:contain;padding:0 18px 14px;border:1px solid var(--line);border-radius:var(--r,16px);background:var(--card);box-shadow:0 14px 40px #0003}
.sheet .top{position:sticky;z-index:2;top:0;display:flex;align-items:center;justify-content:space-between;padding:8px 0;margin-bottom:8px;border-bottom:1px solid var(--line);background:inherit}.sheet .top .ico{margin-right:-10px}.sheet .top svg{width:18px;height:18px}
.sheet .grp{margin:14px 0 0}.sheet .grp h4{margin:0 0 6px 2px;font-size:12px;font-weight:600;color:var(--mute);letter-spacing:.02em}
.sheet .card{border-radius:var(--r,12px);background:var(--sunk);padding:2px 14px}
.sheet .row{display:flex;align-items:center;justify-content:space-between;gap:8px 12px;flex-wrap:wrap;min-height:42px;padding:8px 0;border-bottom:1px solid var(--line)}.sheet .card>:last-child,.sheet>:last-child{border-bottom:0}
.sheet .row>span{flex:none;color:var(--fg);font-size:14px;font-weight:500}.sheet .row>small{flex:1 0 100%;color:var(--mute);font-size:12px;line-height:1.5;margin-top:-2px}.sheet .row>small:empty{display:none}
.sheet .ctrl{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-left:auto}
.sheet #micNow{font-weight:500;font-size:13px;color:var(--mute)}
.sheet button,.sheet select{min-height:32px;padding:4px 12px;border-radius:var(--r-sm,8px);font-size:13px}
.sheet .top .ico{min-height:36px;width:36px;padding:0;border-radius:50%}
.sheet .sw{position:relative;display:inline-flex;align-items:center;cursor:pointer;margin-left:auto}
.sheet .sw input{position:absolute;opacity:0;width:1px;height:1px}
.sheet .sw i{position:relative;display:block;width:40px;height:24px;border-radius:12px;background:var(--line);transition:background .16s}
.sheet .sw i:after{content:"";position:absolute;top:2px;left:2px;width:20px;height:20px;border-radius:50%;background:var(--card);box-shadow:0 1px 3px rgba(0,0,0,.22);transition:transform .16s}
.sheet .sw input:checked+i{background:var(--acc)}.sheet .sw input:checked+i:after{transform:translateX(16px)}
.sheet .sw input:focus-visible+i{outline:2px solid var(--done);outline-offset:2px}
#log{display:flex;flex-direction:column;gap:14px;padding:16px 0}#log:empty:before{content:"这次还没说过话";color:var(--mute)}
#log p{margin:0;max-width:88%;overflow-wrap:anywhere;white-space:pre-line}
#log .me{align-self:flex-end;padding:8px 15px;border-radius:18px 18px 5px 18px;background:var(--me);color:var(--fg)}
#log .me.live{color:var(--mute)}#log .me.ignored{background:none;box-shadow:inset 0 0 0 1px var(--line);color:var(--faint)}
#log .news{padding-left:14px;border-left:3px solid var(--run)}#log .news:before{content:"结果";display:block;color:var(--run);font-size:12px;font-weight:600}
#log .other{align-self:center;color:var(--faint);font-size:12px}
.sheet .more{display:block;padding:12px 0;border-top:1px solid var(--line);color:inherit}
.voice .channels{display:inline-flex;padding:3px;border-radius:var(--r,10px);background:var(--bg);border:1px solid var(--line);gap:2px;margin-left:auto}
.sheet .channels.four{display:flex;flex:1 0 100%;max-width:none;margin-left:0}.voice .four button{flex:1;padding:0 6px;white-space:nowrap}
.voice .channels button{min-height:30px;padding:0 12px;border:0;border-radius:var(--r-sm,8px);background:none;color:var(--mute);font-size:13px}.voice .channels button:hover{color:var(--fg)}.voice .channels button[aria-pressed=true]{background:var(--card);color:var(--fg);box-shadow:0 1px 3px #0002;opacity:1}
.voice select{min-height:32px;padding:4px 10px;border:1px solid var(--line);border-radius:var(--r-sm,8px);background:var(--bg);font-size:13px}.voice input[type=checkbox]{width:20px;height:20px;accent-color:var(--acc)}
#pace,#gate{flex:1 1 120px;max-width:240px;height:30px;margin:0;accent-color:var(--acc)}#paceNote,#gateNote{min-width:3.6em;font-size:13px;font-weight:500;color:var(--mute);text-align:right;font-variant-numeric:tabular-nums}#paceHint,#gateHint{flex:1 0 100%}#paceBack:disabled,#gateBack:disabled{display:none}
#styleNames{flex-wrap:wrap;width:fit-content;margin:12px 0}#styleNames .edited:after{content:"";display:inline-block;width:6px;height:6px;margin-left:5px;border-radius:50%;background:var(--run);vertical-align:middle}
#styleText{display:block;box-sizing:border-box;width:100%;min-height:200px;max-height:50dvh;padding:12px 14px;border:1px solid var(--line);border-radius:14px;background:var(--bg);color:inherit;font:16px/1.7 var(--sans);resize:vertical;field-sizing:content}
.acts{display:flex;flex-wrap:wrap;gap:10px;padding:12px 0 6px}#styleNote{display:block;min-height:1.6em;padding-bottom:8px;color:var(--mute)}
#ruleNote{display:block;padding:12px 0 4px;color:var(--mute)}#ruleList{padding-bottom:6px}
.voice #ruleList button{display:block;width:100%;padding:12px 14px;margin:8px 0;border-radius:14px;background:var(--bg);text-align:left;font-weight:400}.voice #ruleList button:hover{background:var(--sel)}
#ruleList b{display:block;font-weight:600}#ruleList small{color:var(--mute)}
#ruleText{padding:4px 0 14px;outline:0;overflow-wrap:anywhere;cursor:auto}#ruleText :is(h4,h5,h6){margin:18px 0 6px;font-size:15px;font-weight:600}#ruleText p{margin:8px 0}#ruleText :is(ul,ol){margin:6px 0;padding-left:1.4em}#ruleText li{margin:5px 0}
#panel label{display:inline-flex;align-items:center;gap:8px;min-height:32px}#panel a{color:var(--acc);font-size:13px;text-decoration:none}#panel a:hover{text-decoration:underline}
#panel summary{cursor:pointer;padding:12px 0;font-weight:500;font-size:14px}#rows article{padding:9px 0;border-top:1px solid var(--line);font-size:13px;overflow-wrap:anywhere}
.voice output:not(:empty){position:absolute;z-index:50;left:50%;bottom:var(--lift,150px);pointer-events:none;width:max-content;box-sizing:border-box;transform:translateX(-50%);max-width:80vw;padding:10px 18px;border-radius:18px;background:var(--fg);color:var(--bg)}
/* 按钮和打字框都要露着 */
#typed:not([hidden])~output:not(:empty),#phoneDock:not([hidden])~output:not(:empty){bottom:calc(var(--lift,150px) + 56px)}
/* 等他点头时挪到上面，别盖住确认框的按钮 */
#stage.asks~output:not(:empty){top:var(--drop,calc(env(safe-area-inset-top) + 60px));bottom:auto}
/* 顶上挂着掉登录提醒条：往下让开，别挡住光球 */
@media(min-height:441px){body:has(.tn-wl:not([hidden])) .stage{padding-top:52px}}
/* 手机、平板上空白处的点击要这样才传得到，点外面才收得起设置 */
@media(hover:none){body{cursor:pointer;-webkit-tap-highlight-color:transparent}}
@media(max-height:640px){.voice{--lift:168px}.stage{--size:104px;gap:16px}.stage.said{--size:60px;gap:10px}.launch{min-height:84px}.asks{--size:44px!important}.ctl{padding:6px 0 10px}.ctl svg{width:46px;height:46px;padding:13px}}
/* 手机横着拿：要点头时先保住要发的话和两个按钮；静音栏移到顶栏同排，不占回答区高度 */
@media(max-height:440px){.voice{--lift:104px;--drop:4px}.asks #orb,.asks~.status,.asks~#typed,.voice .asks #mine{display:none}.voice .said #mine{max-height:1.6em}.stage.said{--size:44px;gap:4px}.stage,#typed{padding:0;margin-top:0}.voice .status{padding:0;min-height:1.6em}#confirm{padding:12px}.mute-bar{position:absolute;z-index:2;top:calc(env(safe-area-inset-top) + 4px);left:50%;transform:translateX(-50%);padding:0}.voice .mute-bar button{min-height:34px;font-size:13px}.ctl{padding:4px 0 8px}.ctl button{position:relative}.ctl span{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}}
@media(max-width:899px){
 .voice{height:calc(100dvh - 54px - env(safe-area-inset-bottom));padding:0 calc(env(safe-area-inset-right) + 20px) 0 calc(env(safe-area-inset-left) + 20px)}
 .voice header{padding:calc(env(safe-area-inset-top) + 4px) 120px 4px 0}
 .voice .mute-bar button{min-height:42px;padding:0 16px;border-radius:21px;font-size:14px}.mute-bar svg{width:18px;height:18px}
 .sheet{top:calc(env(safe-area-inset-top) + 54px);left:12px;right:12px;max-height:calc(100% - env(safe-area-inset-top) - 64px)}
 .sheet button,.sheet select,.voice .channels button{min-height:42px;font-size:14px}
 .sheet .sw{min-height:44px}
 #pace,#gate{height:40px}
 #answer{font-size:19px}
}
'''
