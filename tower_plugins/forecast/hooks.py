"""进度预测插件给核心提供的口子（对应 plugin.json 的 provides 与 stop）。"""

CHAT_CSS = (
    ".say .obs-estimate{display:flex;flex:none;order:3;align-self:flex-end;"
    "height:32px;margin-bottom:4px;align-items:center;white-space:nowrap;"
    "font-size:var(--fz-xs);color:var(--mute)}"
    "#say:not(.st-say-main) .obs-estimate{order:2;align-self:center;height:30px;margin:0;padding:0 6px;"
    "border-radius:8px;display:inline-flex;align-items:center;color:var(--faint);font-size:12px;"
    "transition:background-color .12s,color .12s}"
    "#say:not(.st-say-main) .obs-estimate:hover{background:var(--sunk);color:var(--fg)}"
    "#say:not(.st-say-main) .obs-estimate .obs-ring{width:auto;height:auto;aspect-ratio:auto;"
    "display:inline-flex;align-items:center;gap:5px;font:500 12px/1 var(--sans);color:inherit;letter-spacing:0}"
    "#say:not(.st-say-main) .obs-estimate .obs-ring::before{position:static;inset:auto;width:6px;height:6px;"
    "border-radius:50%;flex:none;background:var(--acc);mask:none;-webkit-mask:none}"
    "#say:not(.st-say-main) .obs-estimate .obs-ring[data-slow]::before{background:var(--wait)}"
    "#act .obs-estimate{margin-left:auto;order:9;flex:none;display:inline-flex;align-items:center;"
    "height:22px;padding:0 8px;border-radius:999px;"
    "background:color-mix(in srgb,var(--fg) 7%,transparent);border:1px solid var(--line);"
    "color:var(--mute);font:500 11.5px/1 var(--sans);font-variant-numeric:tabular-nums;white-space:nowrap}"
    "#act .obs-estimate .obs-ring{width:auto;height:auto;aspect-ratio:auto;display:inline-flex;align-items:center;gap:4px;"
    "font:inherit;color:inherit;letter-spacing:0}"
    "#act .obs-estimate .obs-ring::before{content:'进度';position:static;inset:auto;width:auto;height:auto;"
    "border-radius:0;background:none;mask:none;-webkit-mask:none;color:var(--faint);font-weight:500}"
    "#act .obs-estimate .obs-ring[data-slow]{color:var(--wait)}"
    "@media (max-width:899px),(pointer:coarse){#say:not(.st-say-main) .obs-estimate{height:40px;padding:0 6px}}"
)


def chat_css():
    return CHAT_CSS


def html():
    from tower_plugins.forecast import observer_ui
    return observer_ui.HTML


def form_attrs(pane, guest=False):
    if guest:
        return ""
    from tower_plugins.forecast import observer_ui
    return f' data-observer="{observer_ui.anchor(pane)}"'


def stop():
    from tower_plugins.forecast import session_observer
    session_observer.SERVICE.stop()
