"""番茄钟：设置分区（工作/休息/静止秒数）+ 迷你倒计时胶囊 + 休息遮罩，全部在网页里跑。
全局约定：
- 设置存 localStorage（tn-pomo-work/rest/idle，默认 25/5/5，范围 1-90/1-30/3-60），不走服务端；改完下一轮生效。
- 计时状态也存 localStorage（tn-pomo-state）：相位、phase 结束的绝对时间戳 deadline、running、剩余秒、轮数。
  每次换页都是整页导航，靠 deadline 用 Date.now() 推进；睡眠恢复后下一次 tick 自然补时。
  多标签用 storage 事件同步；谁也不主动「抢锁」，各页面按 deadline 算显示，切相位写入前先重读再合并，避免重复 +1 轮。
- 胶囊紧贴页面标题右边：一级页面插在 <b class="ttl"> 之后，会话页插进标题行 .hl 里的会话名 .nm 之后（窄屏会话名在 .swwrap，就插它后面）；
  /task 现在也带一条自己的标题栏（mirror_tasksite），实在没标题的页才浮在右上。
  只露细环 + mm:ss（无边框幽灵芯片；手机会话页收成只剩细环的圆点），点一下弹出 时间+状态+开始/暂停/重置（往下、往右展开：left:0 + top:100%，胶囊在左边不会被窗口右边裁；
  浮在右上角的 /task 才改成 right:0 往左展开）。
  顶栏会被会话页整块换掉（mirror_ui_ctl.py:36），所以不只挂载时放，计时循环里每轮都对一下锚点是否还在。
  为了零重叠，胶囊左边的标题不再吃满剩余宽度（:has() 限定），余量交给胶囊自己的 margin-right:auto——
  「标题 · 胶囊」贴在一起，右侧按钮照旧靠右；标题过长时自己省略，胶囊 flex:none 不会被挤掉。
  会话页的 .hl 是 overflow:hidden（mirror_ui_fold.py:10），放进去会把弹出面板裁掉，只在带胶囊时放开。
- 休息遮罩 fixed 全页，z-index 低于设置弹层 2147483000；blur 只在可见时开（全屏 blur 卡顿，见 mirror_ui_cc.py:108）。
  配色全用 var(--…)，跟着皮肤与深浅色走；字号走 --fz 阶梯，不写死 px。
- 休息态下 mousemove/mousedown/keydown/touchstart 都算活动：唤醒并续期，静止够 idle 秒重新压暗。
- 休息自然归零＝done 态（落盘，刷新/多标签/换顶栏都保持）：遮罩不再淡出，只给「下一轮」（开工并计时）和「暂停」（停在工作相位）；
  遮罩出现时焦点放到遮罩容器本身（tabindex=-1，不抢按钮，防正在打字时 Enter 误点下一轮），到点后 600ms 内忽略 next/hold 点击；
  focusin 把跑出遮罩的下层焦点拉回（更高 z-index 的弹层和 role=dialog 不拉），Tab 只在两个按钮间走。
- 逻辑在 mirror_ui_pomodoro_core.py（纯函数，node 可测），这里只管接线与 DOM。
"""
from tower_plugins.pomodoro import mirror_ui_pomodoro_core as core

WORK, REST, IDLE = 25, 5, 5
RAFT = "tn-pomo"  # localStorage 键前缀

PANEL = (
    '<h4>番茄钟</h4><div class="stg-pomo">'
    f'<label>工作分钟<input type="number" min="1" max="90" step="1" value="{WORK}" data-pomo="work"></label>'
    f'<label>休息分钟<input type="number" min="1" max="30" step="1" value="{REST}" data-pomo="rest"></label>'
    f'<label>静止秒数<input type="number" min="3" max="60" step="1" value="{IDLE}" data-pomo="idle"></label>'
    '</div><p class="stg-pomo-tip">休息时鼠标一动就淡出，停止移动这么多秒后重新遮住。</p>'
    '<p class="stg-pomo-tip">改动下一轮生效：运行中的这一轮时长不变。</p>'
)

PANEL_CSS = """
.stg-pomo{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:0 0 8px}
.stg-pomo label{display:flex;flex-direction:column;gap:4px;min-width:0;font-size:var(--fz-xs);color:var(--mute)}
.stg-pomo input{box-sizing:border-box;min-width:0;width:100%;padding:7px 8px;border:1px solid var(--line);border-radius:8px;
background:var(--sunk);color:var(--fg);font:inherit;font-size:var(--fz-s)}
.stg-pomo input:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
/* 触屏：输入框给到 44px 一行；iOS 对字号 <16px 的输入框聚焦时会自己放大页面，所以手机固定 16px。 */
@media (pointer:coarse){.stg-pomo input{min-height:44px;font-size:16px}}
/* 320 这种极窄屏三列每列不到 70px，写不下，改成一列三行。 */
@media (max-width:359px){.stg-pomo{grid-template-columns:1fr}}
.stg-pomo-tip{margin:0 0 8px;font-size:var(--fz-xs);color:var(--faint)}
"""

# ── 迷你浮层与休息遮罩 ──
# 用自己的类名（tn-pomo / tn-pomo-mask），避免被皮肤里「某层 backdrop-filter:none!important」误伤。
# 胶囊紧贴标题右边（margin:0 auto 0 0），不 fixed 压内容区。它左边的标题只占内容宽（见下面 :has() 规则），
# 余量由胶囊的 margin-right:auto 吃掉，右侧「打开整页」等按钮照旧靠右——都是顶栏的兄弟节点，由 flex 顺序排开。
CSS = """
/* 胶囊＝无边框「幽灵芯片」：透明底、细环 + 等宽数字，比页面标题小一号、颜色退一档，悬停/展开才出 --sunk 底。
   状态只靠环和颜色区分（render 写 data-run / data-fresh / data-rest）：
   未开始＝灰轨道 + 播放三角；跑着＝--acc 进度弧、数字转 --fg；暂停＝弧退成 --mute + 三角；休息＝淡 --acc 底。 */
.tn-pomo{position:relative;display:flex;align-items:center;box-sizing:border-box;flex:none;
margin:0 auto 0 0;color:var(--mute);font:var(--fz-s)/1.2 var(--sans)}
.tn-pomo[hidden]{display:none}.tn-pomo[data-host=""]{position:absolute;visibility:hidden}  /* 还没找到该挂哪儿：先不占位，免得把整页往下顶一下 */
/* 芯片＝[左图标 .tn-pomo-go][数字 .tn-pomo-main]：左图标一键 开始/暂停（休息中＝跳过休息），点数字展开面板（重置/跳过休息）。 */
.tn-pomo-chip{display:flex;align-items:center;height:1.95em;border-radius:999px;transition:background-color .15s}
.tn-pomo-chip:has(.tn-pomo-main[aria-expanded="true"]){background:var(--sunk)}
/* 只给真有悬停的指针：触屏点过后 :hover 会粘住，收起面板后芯片还留着灰底。 */
@media (hover:hover){.tn-pomo-chip:hover{background:var(--sunk)}}
.tn-pomo-go,.tn-pomo-main{position:relative;display:flex;align-items:center;height:100%;border:0;background:transparent;color:inherit;
font:inherit;cursor:pointer}
.tn-pomo-go{padding:0 .1em 0 .45em;border-radius:999px 0 0 999px;-webkit-user-select:none;user-select:none;-webkit-touch-callout:none;touch-action:manipulation}
.tn-pomo-main{padding:0 .6em 0 .35em;border-radius:0 999px 999px 0}
.tn-pomo-go:focus-visible,.tn-pomo-main:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.tn-pomo-ring{position:relative;flex:none;width:1.15em;height:1.15em}
.tn-pomo-ring svg{display:block;width:100%;height:100%;overflow:visible}
.tn-pomo-ring circle{fill:none;stroke-width:1.75}
.tn-pomo-ring .bg{stroke:var(--line)}
.tn-pomo-ring .fg{stroke:var(--acc);stroke-linecap:round;transition:stroke-dashoffset .3s linear}
.tn-pomo-ring .go{fill:currentColor;stroke:none}
.tn-pomo-ring .pz,.tn-pomo-ring .sk{display:none;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
.tn-pomo-ring .sk{fill:currentColor;stroke-width:1.4}
.tn-pomo-time{font-variant-numeric:tabular-nums;font-weight:500;letter-spacing:.01em;color:var(--mute)}
.tn-pomo[data-fresh="1"] .tn-pomo-ring .fg{stroke:transparent}
.tn-pomo[data-run="1"] .tn-pomo-ring .go{display:none}
.tn-pomo[data-run="1"] .tn-pomo-ring .pz{display:block}
.tn-pomo[data-rest="1"] .tn-pomo-ring .pz,.tn-pomo[data-rest="1"] .tn-pomo-ring .go{display:none}
.tn-pomo[data-rest="1"] .tn-pomo-ring .sk{display:block}
.tn-pomo[data-run="1"] .tn-pomo-time{color:var(--fg)}
.tn-pomo[data-run="0"]:not([data-fresh="1"]) .tn-pomo-ring .fg{stroke:var(--mute)}
.tn-pomo[data-rest="1"] .tn-pomo-chip{background:color-mix(in srgb,var(--acc) 13%,transparent);color:var(--acc)}
.tn-pomo[data-rest="1"] .tn-pomo-time{color:var(--acc)}
/* 弹出面板：玻璃底（只在打开时存在，blur 不常驻）。第一行大号时间 + 状态字，第二行 重置、跳过休息（非休息相位置灰）。
   胶囊在标题右边（页面左侧），所以往右、往下展开（left:0 + top:100%），不会被窗口右边裁；只有浮在右上的反向（right:0）。 */
.tn-pomo-pop{position:absolute;z-index:42;left:0;top:calc(100% + 6px);display:flex;flex-direction:column;gap:8px;
box-sizing:border-box;min-width:11em;padding:10px;border:1px solid var(--line);border-radius:14px;
background:color-mix(in srgb,var(--card) 84%,transparent);backdrop-filter:blur(16px) saturate(140%);
-webkit-backdrop-filter:blur(16px) saturate(140%);box-shadow:var(--sh)}
.tn-pomo-pop[hidden]{display:none}
.tn-pomo-pt{display:flex;align-items:baseline;justify-content:space-between;gap:12px;padding:0 4px}
.tn-pomo-pt b{font-size:var(--fz-t);font-weight:600;font-variant-numeric:tabular-nums;color:var(--fg)}
.tn-pomo-pt small{font-size:var(--fz-xs);color:var(--mute);white-space:nowrap}
.tn-pomo[data-rest="1"] .tn-pomo-pt b{color:var(--acc)}
.tn-pomo-btns{display:flex;gap:6px}
.tn-pomo-pop button{flex:1;display:grid;place-items:center;height:2.3em;padding:0 10px;border:0;border-radius:9px;
background:var(--sunk);color:var(--fg);font:inherit;font-size:var(--fz-s);white-space:nowrap;cursor:pointer}
.tn-pomo-pop button:hover{background:color-mix(in srgb,var(--fg) 9%,var(--sunk))}
.tn-pomo-pop button:disabled{opacity:.4;cursor:default}
.tn-pomo-pop button:disabled:hover{background:var(--sunk)}
.tn-pomo-pop button:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
@media (prefers-reduced-motion:reduce){.tn-pomo-ring .fg,.tn-pomo-chip{transition:none}}

/* 胶囊在标题右边（只在这条顶栏真有胶囊时生效，不影响别的页面）：
   标题 / 会话名原本吃满剩余宽度，现在只占内容宽，余量交给胶囊的 margin-right:auto；
   标题过长时它自己省略（min-width:0 + ellipsis），胶囊 flex:none 不会被挤掉，也压不到右侧控件。 */
.bar:has(>.tn-pomo)>.ttl,.bar:has(>.tn-pomo)>.swwrap{flex:0 1 auto;min-width:0}
.bar:has(>.tn-pomo)>.ttl{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bar:has(>.tn-pomo)>.swwrap{min-width:4em}
/* 会话页：胶囊插在标题块 .hl 里的会话名后面。.hl 平时 overflow:hidden（mirror_ui_fold.py:10），
   会把胶囊的弹出面板裁掉，只在有胶囊时放开；会话名改成可缩短 + 省略号（原本 flex:0 0 auto、
   靠 .hl 裁切，放开 overflow 后它会溢出去压胶囊和右侧按钮），最小留 4em 字。 */
.head .hl:has(>.tn-pomo){overflow:visible}
.head .hl>.tn-pomo{flex:none}
.head .hl:has(>.tn-pomo)>.nm{flex:0 1 auto;min-width:4em;overflow:hidden;text-overflow:ellipsis}
/* 手机会话页（锚在 .swwrap 后）：顶栏要放返回、会话名、状态和一排图标，完整芯片会把会话名挤成竖排。
   这里收成只剩细环的 2em 圆点（会话列表 body.home 也锚在 .swwrap，但右边空，照常显示完整芯片），环本身就显示进度；时间和按钮在点开的面板里看。 */
body:not(.home) .tn-pomo[data-host="sw"] .tn-pomo-main{display:none}
body:not(.home) .tn-pomo[data-host="sw"] .tn-pomo-go{justify-content:center;width:2em;padding:0;border-radius:999px}
body:not(.home) .tn-pomo[data-host="sw"] .tn-pomo-ring{width:1.25em;height:1.25em}
/* 圆点没有数字区可点：点一下=开始/暂停，长按 ≥500ms 展开面板（JS 用 pointer 事件）。
   圆点在顶栏右半边，面板改往左展开（right:0），不被屏幕右边裁；z-index 42 要盖过会话列表 .side（41）。 */
body:not(.home) .tn-pomo[data-host="sw"] .tn-pomo-pop{left:auto;right:0}
/* 手机会话页的顶栏留给标题：圆点也收起来，从「···」里的「番茄钟」点开面板，面板里补一个开始/暂停。 */
.tn-pomo-pgo{display:none!important}
@media (max-width:600px){html:not(.mac-browser-open) body:not(.home):has(.mproxy[data-m="pomo"]) .tn-pomo[data-host="sw"]{margin-left:0;
&>.tn-pomo-chip{display:none}
&>.tn-pomo-pop{position:fixed;top:calc(env(safe-area-inset-top) + 54px);right:10px;left:auto;background:var(--card);backdrop-filter:none;-webkit-backdrop-filter:none}
& .tn-pomo-pop button{width:auto;min-width:84px}
&:not([data-rest="1"]) .tn-pomo-pgo{display:grid!important}&:not([data-rest="1"]) .tn-pomo-pop [data-pomo-act="skip"]{display:none}}}
/* 实在没有标题可贴的页（整页被 iframe 占着那种），只能把胶囊浮在右上角。 */
.tn-pomo[data-host="float"]{position:fixed;top:calc(env(safe-area-inset-top) + 13px);right:10px;z-index:41;margin:0}
.tn-pomo[data-host="float"] .tn-pomo-pop{left:auto;right:0}
/* 浮在内容上方没有顶栏底色衬着：给一层不透明卡片底 + 发丝线（不用 blur：fixed 元素的模糊会在滚动时持续重算）。 */
.tn-pomo[data-host="float"] .tn-pomo-chip{background:var(--card);box-shadow:0 0 0 1px var(--line)}
.tn-pomo[data-host="float"] .tn-pomo-chip:hover{background:var(--sunk)}
/* 手机上浮着的页（雷达）顶栏已经排满：同样收成细环，点一下开始/暂停，长按展开。 */
@media (max-width:600px){.tn-pomo[data-host="float"] .tn-pomo-main{display:none}
.tn-pomo[data-host="float"] .tn-pomo-go{justify-content:center;width:2em;padding:0;border-radius:999px}
.tn-pomo[data-host="float"] .tn-pomo-ring{width:1.25em;height:1.25em}
.tn-pomo[data-host="float"] .tn-pomo-go::after{left:50%;right:auto;width:44px;margin-left:-22px}}

/* 手机上要照顾三件事：刘海/Home 条的安全区、横屏时内容比视口高、软键盘弹出后可视区变矮。
   所以不用 place-items:center（内容超高会被裁掉上面一截），改成 flex + 子元素 margin:auto，容器自己可滚；
   内边距走 env(safe-area-inset-*)，键盘弹起时 JS 把 top/height 对齐 visualViewport。 */
.tn-pomo-mask{position:fixed;inset:0;z-index:44;display:flex;align-items:center;justify-content:center;overflow:auto;
overscroll-behavior:contain;box-sizing:border-box;
padding:calc(24px + env(safe-area-inset-top)) 24px calc(24px + env(safe-area-inset-bottom));
background:color-mix(in srgb,var(--bg) 82%,transparent);backdrop-filter:blur(14px) saturate(120%);
-webkit-backdrop-filter:blur(14px) saturate(120%);color:var(--fg)}
.tn-pomo-mask[data-awake="1"]{pointer-events:none;background:transparent;backdrop-filter:none;-webkit-backdrop-filter:none}
/* 淡出（唤醒）态：遮罩自身不再降 opacity（降了会连「跳过休息」一起看不见，opacity 会继承），
   改成背景透明 + 中心内容逐个淡出；「跳过休息」落到右下角变成小条，一直可见可点，不挡工作区。
   整层仍穿透；别给 .tn-pomo-mask-box 开 pointer-events——它是 88vw 宽的大块，开了就在屏幕中心留个死区。 */
.tn-pomo-mask-box>*{transition:opacity .3s ease}
.tn-pomo-mask[data-awake="1"] .tn-pomo-mask-box>:not(.tn-pomo-skip){opacity:0}
.tn-pomo-mask[data-awake="1"] .tn-pomo-skip{pointer-events:auto;position:fixed;
right:calc(14px + env(safe-area-inset-right));bottom:calc(14px + env(safe-area-inset-bottom));
padding:7px 14px;font-size:var(--fz-s);box-shadow:var(--sh);
background:color-mix(in srgb,var(--card) 88%,transparent);backdrop-filter:blur(10px) saturate(120%);
-webkit-backdrop-filter:blur(10px) saturate(120%)}
/* 手机宽：右下角是会话页发送键/输入区、列表页底部导航，改放顶栏下方右侧，不挡它们，也不受软键盘影响。 */
@media (max-width:900px){.tn-pomo-mask[data-awake="1"] .tn-pomo-skip{top:calc(env(safe-area-inset-top,0px) + 56px);bottom:auto;right:14px}}
/* Mac 折起会话栏后，上方保留了导航行，把休息按钮放入这行。 */
@media (max-width:600px){
.mac-browser-open:not(.mac-session-float) .tn-pomo-mask[data-awake="1"] [data-pomo-act="skip"]{top:calc(env(safe-area-inset-top,0px) + 4px)}}
@media (min-width:601px) and (max-width:899px){
.mac-browser-open.browser-side-folded:not(.mac-session-float) .tn-pomo-mask[data-awake="1"] [data-pomo-act="skip"]{top:calc(env(safe-area-inset-top,0px) + 4px)}}
.tn-pomo-choice{display:none;flex-direction:column;align-items:center;gap:calc(var(--fz) * .9)}
.tn-pomo-choice span{display:flex;flex-wrap:wrap;justify-content:center;gap:10px}
.tn-pomo-dt{font-size:var(--fz);font-weight:500;color:var(--fg)}
.tn-pomo-mask[data-done="1"] .tn-pomo-choice{display:flex}
.tn-pomo-mask[data-done="1"] :is(.tn-pomo-big,.tn-pomo-sub,[data-pomo-act="skip"]){display:none}
.tn-pomo-skip-t{display:none;font-family:var(--mono);font-variant-numeric:tabular-nums;color:var(--mute)}
.tn-pomo-mask[data-awake="1"] .tn-pomo-skip-t{display:inline}
.tn-pomo-mask[hidden]{display:none}
.tn-pomo-mask:focus{outline:none}
.tn-pomo-mask-box{display:flex;flex-direction:column;align-items:center;gap:calc(var(--fz) * .9);max-width:min(520px,88vw);margin:auto;text-align:center}
.tn-pomo-mask-box svg{width:calc(var(--fz) * 3);height:calc(var(--fz) * 3);color:var(--acc);opacity:.9}
/* 倒计时字号跟着视口走：320 窄屏不再用到撑满边的 60px，横屏也不会把下面的字顶出去。 */
.tn-pomo-big{font-family:var(--mono);font-size:clamp(2.1rem,15vw,calc(var(--fz) * 4));font-weight:300;line-height:1;
font-variant-numeric:tabular-nums;letter-spacing:-.02em;color:var(--fg)}
.tn-pomo-sub{font-size:var(--fz-s);color:var(--mute)}
.tn-pomo-skip{padding:9px 20px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--fg);
font:inherit;font-size:var(--fz-s);cursor:pointer}
.tn-pomo-skip:hover{border-color:var(--acc);color:var(--acc)}
.tn-pomo-skip:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
/* 触屏：芯片视觉高度不变（不把顶栏撑高），点得到的区域用伪元素撑到 44px（圆点形态撑成 44×44）；
   弹出面板的按钮直接做成 44px 高。 */
@media (pointer:coarse){
.tn-pomo-go::after,.tn-pomo-main::after{content:"";position:absolute;top:50%;height:44px;margin-top:-22px}
.tn-pomo-go::after{left:-6px;right:0}
.tn-pomo-main::after{left:0;right:-6px}
/* 一级页面：左边是点不动的页名，往左右各借一点，开始钮也有 44px 宽；会话页左边是能点的会话名，不借 */
:is(.bar,.qh)>.tn-pomo .tn-pomo-go::after{left:-16px;right:-6px;z-index:1}
body:not(.home) .tn-pomo[data-host="sw"] .tn-pomo-go::after{left:50%;right:auto;width:44px;margin-left:-22px}
.tn-pomo-pop button{width:44px;height:44px;font-size:var(--fz)}
.tn-pomo-skip{min-height:44px;padding:11px 22px}
.tn-pomo-mask[data-awake="1"] .tn-pomo-skip{padding:11px 18px}
}
/* 横屏（或分屏）视口很矮时把咖啡图标收掉、字缩一点，倒计时 + 说明 + 按钮仍然一屏放得下。 */
@media (max-height:430px){
.tn-pomo-mask-box svg{display:none}
.tn-pomo-mask-box{gap:calc(var(--fz) * .55)}
.tn-pomo-big{font-size:clamp(1.6rem,11vh,3.2rem)}}
@media (prefers-reduced-motion:reduce){.tn-pomo-mask-box>*{transition:none}}
"""

# 遮罩图标：一杯咖啡（跟看板线性图标同一套画法：currentColor 描边、无填充）
CUP = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" '
       'stroke-linejoin="round" aria-hidden="true"><path d="M4 9h13v5a5 5 0 01-5 5H9a5 5 0 01-5-5V9z"/>'
       '<path d="M17 10h1.5a2.5 2.5 0 010 5H17"/><path d="M7 3.5c0 1-.8 1.1-.8 2M11 3.5c0 1-.8 1.1-.8 2"/>'
       '<path d="M3 21h15"/></svg>')

HTML = (
    '<div class="tn-pomo" id="tnPomo" data-rest="0" data-run="0" data-fresh="1" data-host="">'
    '<span class="tn-pomo-chip">'
    '<button type="button" class="tn-pomo-go" data-pomo-act="toggle" aria-label="开始" title="开始">'
    '<span class="tn-pomo-ring" aria-hidden="true"><svg viewBox="0 0 20 20">'
    '<circle class="bg" cx="10" cy="10" r="8"/><circle class="fg" cx="10" cy="10" r="8" transform="rotate(-90 10 10)" '
    'stroke-dasharray="50.27" stroke-dashoffset="0"/><path class="go" d="M8.3 6.9v6.2l5-3.1z"/>'
    '<path class="pz" d="M8.1 7v6M11.9 7v6"/><path class="sk" d="M7.3 7.1v5.8l4.2-2.9zM13 7.1v5.8"/>'
    '</svg></span></button>'
    '<button type="button" class="tn-pomo-main" aria-expanded="false" aria-label="番茄钟：未开始，展开面板" title="展开重置/跳过休息">'
    '<span class="tn-pomo-time" id="tnPomoTime">25:00</span>'
    '</button></span>'
    '<span class="tn-pomo-pop" id="tnPomoPop" hidden>'
    '<span class="tn-pomo-pt"><b id="tnPomoPopTime">25:00</b><small id="tnPomoPopLbl">未开始</small></span>'
    '<span class="tn-pomo-btns">'
    '<button type="button" class="tn-pomo-pgo" data-pomo-act="toggle">开始</button>'
    '<button type="button" data-pomo-act="reset" aria-label="重置" title="重置">↺ 重置</button>'
    '<button type="button" data-pomo-act="skip" aria-label="跳过休息" title="跳过休息" disabled>⏭ 跳过休息</button>'
    '</span></span></div>'
'<div class="tn-pomo-mask" id="tnPomoMask" data-awake="0" hidden role="dialog" aria-label="休息一下" aria-modal="false" tabindex="-1">'
    '<div class="tn-pomo-mask-box">' + CUP +
    '<div class="tn-pomo-big" id="tnPomoBig">05:00</div>'
    '<div class="tn-pomo-sub" aria-hidden="true">休息一下，起来走走</div>'
    '<button type="button" class="tn-pomo-skip" data-pomo-act="skip">跳过休息<span class="tn-pomo-skip-t" id="tnPomoSkipT"></span></button>'
    '<div class="tn-pomo-sub" id="tnPomoHint"></div>'
    '<div class="tn-pomo-choice"><b class="tn-pomo-dt">休息结束</b><span>'
    '<button type="button" class="tn-pomo-skip" data-pomo-act="next">下一轮</button>'
    '<button type="button" class="tn-pomo-skip" data-pomo-act="hold">暂停</button>'
    '</span></div></div></div>'
)

JS = r'''(function(){
// ?embed=1 的 iframe 页只放内容，导航与浮层都在父页；这里一个监听、一个定时器都不注册。
if(/[?&]embed=1/.test(location.search))return;
if(window.__tnPomo)return;window.__tnPomo=1;
var K={work:'tn-pomo-work',rest:'tn-pomo-rest',idle:'tn-pomo-idle'},SK='tn-pomo-state',P=window.PomoCore;
// 预览页把 window.__tnPomoNs 设成另一个前缀（/pomo-preview 用 tn-pomo-preview-），整组键换前缀，真实状态一点不碰。
var NS='tn-pomo-';if(window.__tnPomoNs){NS=String(window.__tnPomoNs);
 K={work:NS+'work',rest:NS+'rest',idle:NS+'idle'};SK=NS+'state'}
var st=null,lastWake=null,RAF=null,TPL=null,DONE_AT=0,seenDone=null,LOST,LOST_AT=0;
function ls(k){try{return localStorage.getItem(k)}catch(e){return null}}
function put(k,v){try{localStorage.setItem(k,v)}catch(e){}}
function readCfg(){return{work:+ls(K.work)||P.DEF.work,rest:+ls(K.rest)||P.DEF.rest,idle:+ls(K.idle)||P.DEF.idle}}
function readState(){var raw=ls(SK),o=null;try{o=raw?JSON.parse(raw):null}catch(e){}return P.normalize(o,readCfg())}
// 写操作前先重读：别的标签可能已经切过相位，以磁盘为准就能避免同一轮被重复 +1。
// 比较整份状态而不是只看 deadline：reset / 暂停这类不改 deadline 的操作也要能同步过来。
// 盘上还是自己上次写之前的那份（LOST）＝那次没存进去：别被旧记录拽回去（否则到点后在 0 和整段休息之间来回跳），照内存走，隔 5 秒补存。
function sync(){if(!st)return false;var disk=readState();
 if(LOST!==undefined&&disk.stamp<st.stamp&&ls(SK)===LOST){if(Date.now()-LOST_AT>5000)save();return false}
 // awake/awakeUntil 只活在本页内存（不落盘），所以同样相位下不能被盘上的旧 awake:false 盖回去，
 // 否则每 400ms 一次 tick 就把刚唤醒的遮罩按回去。相位/轮数/截止变了说明真换了轮，就以磁盘为准（会清 awake）。
 if(disk.phase===st.phase&&disk.rounds===st.rounds&&disk.deadline===st.deadline&&disk.done===st.done){disk.awake=st.awake;disk.awakeUntil=st.awakeUntil}
 if(JSON.stringify(disk)===JSON.stringify(st))return false;st=disk;return true}
function save(){LOST=ls(SK);LOST_AT=Date.now();put(SK,JSON.stringify(st))}
// 写完回读校验：两个标签同一个 deadline 同时到点，可能都算出 rest 而各写一次 +1 轮。
// tick 造成的相位推进可能跟别的标签撞车，先读盘 reconcile 再写；用户手动操作则本地优先（刚落盘的“重置”不能被盘上旧态拽回去）。
function saveChecked(soft){var disk=readState();
 if(soft)st=P.reconcile(st,disk);
 st=P.stamp(st);save();
 var back=readState();
 if((+back.stamp||0)>(+st.stamp||0)||(soft&&(+back.rounds||0)>(+st.rounds||0))){st=back;render();return false}
 return true}
function apply(ev,now){var ph=st.phase,dl=st.deadline,rd=st.rounds,t=(ev&&ev.type)||'';
 if(!st){st=readState();render();return}
 // 别的标签先动过：显示类事件（tick）直接跟它走，不再叠加一次自己的推进。
 if(t==='tick'&&sync()){render();return}
 st=P.reduce(st,ev,now===undefined?Date.now():now);
 // 唤醒只看内存，不落盘：mousemove 每动一下都 save() 会不停惊动别的标签重绘。
 if(t==='activity'){render();return}
 // tick 常态不写盘（显示全靠 deadline 算）；换相位、换轮、deadline 变了才写，免得每 400ms 惊动别的标签。
 if(t!=='tick'||st.phase!==ph||st.deadline!==dl||st.rounds!==rd){if(!saveChecked(t==='tick'))return}
 render()}
function mount(){
 var mini=document.querySelector('.tn-pomo'),mask=document.querySelector('.tn-pomo-mask');
 document.querySelectorAll('.tn-pomo').forEach(function(x){if(x!==mini)x.remove()});
 document.querySelectorAll('.tn-pomo-mask').forEach(function(x){if(x!==mask)x.remove()});
 // 会话页会整块换顶栏，遮罩必须在 body 末尾、且全页只有一份。
 if(mask&&mask.parentNode!==document.body)document.body.appendChild(mask);
 place(mini);
 return[mini,mask]}
// 胶囊的家：紧贴页面标题右边（锚点 after 是标题节点，胶囊插在它后面）。四级回退：
//   ① 会话页桌面：插在标题块 .hl 里的会话名 .nm 后面——胶囊在两行字中间、按钮之前，
//      .nm 有 min-width / 自己的省略号，胶囊 flex:none 不会被标题挤掉；.hl 本来是 overflow:hidden，
//      会把弹出面板裁掉，下面 CSS 只在有胶囊时把它放成 visible；
//   ② 会话页窄屏：.ttl 与 .hl 都隐藏（mirror_sessions_ui.py:140），会话名在 .swwrap 里，插它后面；
//   ③ 一般页：页面标题 .ttl 之后（额度页是 header.qh 里的 h1）；
//   ④ 没有任何标题的页（比如只嵌入上游 SPA 的页）：浮到右上。
// 会话页换页会整块换掉顶栏 DOM（mirror_ui_ctl.py:36），所以不只挂载时放，loop() 里每轮也对一下。
function anchor(){
 // on：元素真在显示（offsetParent 非空）。nm 还要求有实际宽度：会话页切会话瞬间会话名可能是空的。
 function on(el,needW){return !!el&&el.offsetParent!==null&&(!needW||el.getBoundingClientRect().width>0)}
 var head=document.querySelector('.head'),hl=head&&head.querySelector('.hl'),nm=hl&&hl.querySelector('.nm');
 if(on(nm,1))return{after:nm,host:'head'};
 var sw=document.querySelector('.bar>.swwrap');
 if(on(sw,1))return{after:sw,host:'sw'};
 // 看板页的 .ttl 在电脑上不写字，宽度 0 也要插在它后面。
 var bar=document.querySelector('header.bar')||document.querySelector('.bar'),ttl=bar&&bar.querySelector('.ttl');
 if(on(ttl))return{after:ttl,host:'ttl'};
 var qh=document.querySelector('header.qh'),h1=qh&&qh.querySelector('h1');
 if(qh)return{after:on(h1)?h1:qh,host:'qh'};
 return{after:null,host:'float'}}
function place(mini){
 mini=mini||document.querySelector('.tn-pomo');if(!mini)return;
 var a=anchor();
 if(!a.after){if(mini.parentNode!==document.body)document.body.appendChild(mini)}
 // 已经在标题后面就不动它（每 800ms 走一次，别每轮重建节点）。
 else if(mini.previousElementSibling!==a.after)a.after.insertAdjacentElement('afterend',mini);
 if(mini.dataset.host!==a.host)mini.dataset.host=a.host;
 // 留一份模板：会话页换页可能把整块顶栏（含胶囊）换掉，那时文档里一份都不剩，得照它补回来。
 if(!TPL&&a.after)TPL=mini.cloneNode(true);
 // 浮着的胶囊（没有 Tower 顶栏的页）：右上角固定放「待你指示」圆钮和铃铛，胶囊排在它们左边。
 if(a.host==='float'){var w=document.querySelector('.wlg[data-at="float"]'),r=w&&w.getBoundingClientRect();
  mini.style.right=(r&&r.width>10)?(Math.round(innerWidth-r.left)+8)+'px':''}
 else if(mini.style.right)mini.style.right=''}

function popEl(){return document.getElementById('tnPomoPop')}
// 平时只显示 左图标 + mm:ss；点数字（圆点形态长按）才展开 重置/跳过休息，不占常驻位置。
function openPop(on){
 var p=popEl(),b=document.querySelector('.tn-pomo-main');if(!p)return;
 p.hidden=!on;if(b)b.setAttribute('aria-expanded',on?'true':'false')}
function dash(el,frac){var c=el&&el.querySelector('.tn-pomo-ring .fg');if(c)c.setAttribute('stroke-dashoffset',(2*Math.PI*8*(1-frac)).toFixed(2))}
// 软键盘弹出后 fixed 层仍按布局视口铺，底部内容会被键盘顶到看不见：把遮罩对齐 visualViewport。
// 只改 top/height（并让 bottom 让位），不动 padding —— 安全区那部分还要留着。
function fitView(){
 var mask=document.getElementById('tnPomoMask'),vv=window.visualViewport;
 if(!mask)return;
 if(!vv||mask.hidden){mask.style.top='';mask.style.height='';mask.style.bottom='';return}
 mask.style.top=Math.round(vv.offsetTop)+'px';
 mask.style.height=Math.round(vv.height)+'px';
 mask.style.bottom='auto'}
function focusMask(){var m=document.getElementById('tnPomoMask');if(m)m.focus({preventScroll:true})}
function render(){
 var m=mount(),mini=m[0],mask=m[1];if(!mini||!mask||!st)return;
 var v=P.view(st,Date.now());
 var t=mini.querySelector('#tnPomoTime'),big=mask.querySelector('#tnPomoBig'),btn=mini.querySelector('.tn-pomo-go');
 if(t)t.textContent=v.text;if(big)big.textContent=v.text;
 var sk=mask.querySelector('#tnPomoSkipT');if(sk)sk.textContent=' · 剩 '+v.text;
 mini.dataset.rest=v.phase==='rest'?'1':'0';
 dash(mini,v.fraction);
 // 外观状态只给 CSS 用：跑着 / 刚开始（整轮没动过）。暂停 = 没跑且不是整轮。
 var rest=v.phase==='rest',fresh=!rest&&!v.running&&v.fraction>=1,lbl=v.done?'休息结束':rest?'休息中':(v.running?'专注 · 第 '+(v.rounds+1)+' 轮':(fresh?'未开始':'已暂停'));
 mini.dataset.run=v.running?'1':'0';mini.dataset.fresh=fresh?'1':'0';
 var pt=mini.querySelector('#tnPomoPopTime'),pl=mini.querySelector('#tnPomoPopLbl'),mb=mini.querySelector('.tn-pomo-main');
 if(pt)pt.textContent=v.text;if(pl)pl.textContent=lbl;
 if(mb)mb.setAttribute('aria-label','番茄钟：'+lbl+'，展开面板');
 if(btn){var act=v.done?'休息结束':rest?'跳过休息':(v.running?'暂停':(fresh?'开始':'继续'));
  btn.setAttribute('aria-label',act);btn.setAttribute('title',act);btn.disabled=!!v.done}
 var pg=mini.querySelector('.tn-pomo-pgo');if(pg)pg.textContent=v.running?'暂停':(fresh?'开始':'继续');
 var sb=mini.querySelector('.tn-pomo-pop [data-pomo-act="skip"]');if(sb)sb.disabled=!rest||v.done;
 var hint=mask.querySelector('#tnPomoHint');if(hint)hint.textContent=v.phase==='rest'&&!v.done?('动一下鼠标或按键即可继续使用 · 静止 '+v.idle+' 秒后重新遮住'):'';
 mask.hidden=!(v.overlay||(st.awake&&v.phase==='rest'));
 mask.dataset.awake=st.awake?'1':'0';mask.dataset.done=v.done?'1':'0';mask.setAttribute('aria-modal',v.done?'true':'false');
 // 刚走到 done（页面活着时）记个时间，600ms 内忽略 next/hold，防止正在打字的人一个回车就点了「下一轮」；刷新/首次渲染不算。
 if(v.done){if(seenDone===false)DONE_AT=Date.now();seenDone=true}else{seenDone=false;DONE_AT=0}
 // done 态遮罩出现时焦点交给遮罩容器本身（不是按钮，Enter/空格不会误触发）；之后 focusin 负责把跑出去的焦点拉回来。
 if(v.done&&!mask.hidden&&!mask.contains(document.activeElement)&&!above(mask,document.activeElement))focusMask();
 // 唤醒到期时间只在内存里，露在 DOM 上方便调试与回归读数（不落盘）。
 mask.dataset.awakeUntil=st.awakeUntil===null?'':String(st.awakeUntil);
 fitView()}
// 顶栏被整块换掉后胶囊会跟着旧节点消失（会话页切会话就是重写整个 topbar）。
// 文档里一份都没有就照模板补回来，有的话只重新定一次位——绝不多补第二份，否则一页两个倒计时。
function keepAlive(){var m=document.querySelector('.tn-pomo');
 if(!m){if(!TPL)return;document.body.appendChild(TPL.cloneNode(true));render();return}
 // 换顶栏会把服务端自带的一份塞进来、旧的不一定被清掉：idle 时 render 不跑，这里每轮也去重（render→mount 去重并定位）。
 if(document.querySelectorAll('.tn-pomo').length>1||document.querySelectorAll('.tn-pomo-mask').length>1)render();
 else place(m)}
// 一个循环管全部：running 时每 400ms 推进（tick 顺带清静止到期），否则只在别的标签改了状态时重绘。
// 顺手每轮（节流 800ms）对一下位置与存在性：会话页换页会整块换掉顶栏。
function loop(){RAF=setTimeout(loop,st.running?400:1000);
 if(Date.now()-(loop.at||0)>800){loop.at=Date.now();keepAlive()}
 if(sync()){render();return}
 if(st.running)apply({type:'tick'});}
function stopLoop(){if(RAF){clearTimeout(RAF);RAF=null}}
function activity(e){var now=Date.now();
 if(!st||st.phase!=='rest'||st.done)return;
 // 只豁免「跳过休息」按钮本身：鼠标停在遮罩框上也算想用页面，否则框覆盖的中间一片就成了点不动的死区。
 if(e&&e.target&&e.target.closest&&e.target.closest('[data-pomo-act="skip"]'))return;
 if(lastWake!==null&&now-lastWake<120)return;lastWake=now;
 apply({type:'activity'},now)}
function boots(){st=readState();render();loop()}
// 圆点形态（数字区被藏起来）没有地方点开面板：长按左图标 ≥500ms 展开；期间移动 >8px 取消；长按触发后紧跟的 click 吞掉。
var LP={t:null,x:0,y:0,fired:false};
function isDot(el){var m=el.closest('.tn-pomo').querySelector('.tn-pomo-main');return !!m&&m.offsetParent===null}
function lpClear(){if(LP.t){clearTimeout(LP.t);LP.t=null}}
document.addEventListener('pointerdown',function(e){var g=e.target.closest&&e.target.closest('.tn-pomo-go');if(!g||!isDot(g))return;
 if(e.pointerType==='mouse'&&e.button!==0)return;
 LP.fired=false;LP.x=e.clientX;LP.y=e.clientY;lpClear();
 LP.t=setTimeout(function(){LP.t=null;LP.fired=true;openPop(true)},500)},true);
document.addEventListener('pointermove',function(e){if(LP.t&&Math.hypot(e.clientX-LP.x,e.clientY-LP.y)>8)lpClear()},true);
['pointerup','pointercancel'].forEach(function(n){document.addEventListener(n,function(){lpClear();if(LP.fired)setTimeout(function(){LP.fired=false},400)},true)});
document.addEventListener('contextmenu',function(e){var g=e.target.closest&&e.target.closest('.tn-pomo-go');if(g&&isDot(g))e.preventDefault()},true);
document.addEventListener('click',function(e){var t=e.target;if(!t.closest)return;
 if(LP.fired){LP.fired=false;e.preventDefault();e.stopPropagation();return}
 var b=t.closest('[data-pomo-act]');if(b){e.preventDefault();
  var act=b.dataset.pomoAct;
  if((act==='next'||act==='hold')&&Date.now()-DONE_AT<600)return;
  sync();
  // 按点击时胶囊上看到的相位决定：另一标签刚结束休息时，「跳过休息」不能变成开始工作（反之亦然）。
  if(act==='toggle'){var seen=b.closest('.tn-pomo').dataset.rest==='1';
   if(seen===(st.phase==='rest'))apply({type:seen?'skip':'toggle'});else render()}
  else if(act==='reset')apply({type:'reset'}); // done 态下 core 有意忽略 reset：遮罩里只认 next/hold
  else if(act==='skip'||act==='next'||act==='hold')apply({type:act});
  if(act!=='toggle')openPop(false);
  return}
 if(t.closest('.tn-pomo-main')){var p=popEl();openPop(!!p&&p.hidden);return}
 if(t.closest('.tn-pomo-pop'))return;
 openPop(false);
 if(t.closest('#tnSet'))mark()},true);
document.addEventListener('input',function(e){var t=e.target;if(!t.matches||!t.matches('[data-pomo]'))return;
 var k=t.dataset.pomo,v=Math.round(+t.value||0),r=P.RANGE[k],d=P.DEF[k];
 v=Math.min(r[1],Math.max(r[0],v||d));put(K[k],v);
 sync();apply({type:'config',cfg:readCfg()})});
function mark(){var c=readCfg();document.querySelectorAll('[data-pomo]').forEach(function(i){i.value=c[i.dataset.pomo]})}
// 鼠标、键盘、触摸一动就唤醒并续期：只监听本地事件，不动权限；窗口不可见时不触发。
// keydown 很重要——原话「停止移动鼠标或没有按键盘 N 秒后重新息屏」，只看鼠标会让打字的人被反复遮住。
['mousemove','mousedown','keydown','wheel','touchstart'].forEach(function(n){
 window.addEventListener(n,function(e){if(document.visibilityState==='hidden')return;activity(e)},{passive:true})});
// 胶囊的键盘可达：左图标是原生按钮（Enter/Space＝开始/暂停）；数字区 Enter/Space 展开收起，Esc 关掉小弹出。
// 圆点形态数字区被藏起来：左图标上 ArrowDown / ContextMenu / Shift+Enter 展开面板（Enter/Space 仍是开始/暂停）。
document.addEventListener('keydown',function(e){var t=e.target;if(!t.closest)return;
 if(e.key==='Escape'){openPop(false);return}
 // done 态 Tab 只在「下一轮」「暂停」间转（焦点起点是遮罩容器，不在 Tab 序列里）。
 var dm=document.getElementById('tnPomoMask');
 var ae=document.activeElement; // 更高层弹层里的输入框按 Tab 放行，只在焦点在遮罩内/无焦点时接管
 if(e.key==='Tab'&&st&&st.done&&dm&&!dm.hidden&&(!ae||ae===document.body||dm.contains(ae))){var bs=dm.querySelectorAll('.tn-pomo-choice button'),i=Array.prototype.indexOf.call(bs,ae),n=bs.length;
  e.preventDefault();bs[e.shiftKey?(i<=0?n-1:i-1):(i+1)%n].focus({preventScroll:true});return}
 var g=t.closest('.tn-pomo-go');
 if(g&&isDot(g)&&(e.key==='ArrowDown'||e.key==='ContextMenu'||(e.key==='Enter'&&e.shiftKey))){e.preventDefault();openPop(true);return}
 if(t.closest('.tn-pomo-main')&&(e.key==='Enter'||e.key===' ')){e.preventDefault();var p=popEl();openPop(!!p&&p.hidden)}});
window.addEventListener('resize',function(){place();fitView()},{passive:true});
if(window.visualViewport){window.visualViewport.addEventListener('resize',fitView,{passive:true});
 window.visualViewport.addEventListener('scroll',fitView,{passive:true})}
// 首次挂载时底部输入区可能还没排版好，load 后再定一次位，免得胶囊先闪在输入框上面。
window.addEventListener('load',function(){place()},{once:true});
setTimeout(function(){place()},400);
document.addEventListener('tower-painted',function(){if(st)keepAlive()});  // 会话页刚换完：同一帧补上，标题不会先占满再被挤短
window.addEventListener('storage',function(e){if(e.key===SK||e.key===null){if(!st)st=readState();else sync();render()}
 else if(e.key===null||e.key.indexOf(NS)===0){var c=readCfg();if(st.cfg.work!==P.config(c).work||st.cfg.rest!==P.config(c).rest||st.cfg.idle!==P.config(c).idle){apply({type:'config',cfg:c})}mark()}});
// 只拉回遮罩下层的元素；设置弹层/离线条（z-index 更高）和 [role=dialog] 里的输入框要能正常聚焦。
function above(m,t){var z=+getComputedStyle(m).zIndex||0;
 for(var n=t;n&&n.nodeType===1;n=n.parentNode)if(n.getAttribute('role')==='dialog'||(+getComputedStyle(n).zIndex||0)>z)return true;
 return false}
document.addEventListener('focusin',function(e){var m=document.getElementById('tnPomoMask');
 if(st&&st.done&&m&&!m.hidden&&!m.contains(e.target)&&!above(m,e.target))focusMask()},true);
document.addEventListener('visibilitychange',function(){if(document.visibilityState==='hidden'){stopLoop()}else{if(!st)st=readState();else sync();apply({type:'tick'});loop()}});
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){mark();boots()},{once:true});
else{mark();boots()}
})()'''

HEAD = ('<script id="mirror-pomo-core">' + core.CORE_JS + '</script>'
        '<script id="mirror-pomo">' + JS + '</script>')
