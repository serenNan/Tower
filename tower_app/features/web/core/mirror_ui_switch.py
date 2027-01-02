"""mirror_ui_switch.py — 滑动开关：给 <input type="checkbox" role="switch" class="tn-sw"> 用的一套样子，各页拼进自己的样式即可，不用另加元素。"""

CSS = """.tn-sw{appearance:none;-webkit-appearance:none;position:relative;flex:none;width:38px;height:22px;margin:0;border-radius:11px;background:var(--idle);cursor:pointer;transition:background .15s}
.tn-sw::before{content:"";position:absolute;top:2px;left:2px;width:18px;height:18px;border-radius:50%;background:var(--bg);box-shadow:var(--sh);transition:transform .15s}
.tn-sw:checked{background:var(--acc)}.tn-sw:checked::before{transform:translateX(16px);background:var(--acc-fg)}
.tn-sw:hover:not(:disabled){filter:brightness(1.08)}.tn-sw:disabled{opacity:.5;cursor:default}.tn-sw:focus-visible{outline:2px solid var(--done);outline-offset:2px}
@media(pointer:coarse){.tn-sw::after{content:"";position:absolute;inset:-11px -8px}}
@media(prefers-reduced-motion:reduce){.tn-sw,.tn-sw::before{transition:none}}"""
