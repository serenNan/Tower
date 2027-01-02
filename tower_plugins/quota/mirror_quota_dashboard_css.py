CSS = """
.qp{--qx:clamp(12px,2.2vw,36px);max-width:1420px;padding-inline:var(--qx);font-variant-numeric:tabular-nums}
.qp .qh{padding-right:72px}
/* 窄屏：让出刘海，并把页头吸在顶上垫底色——右上角的圈、铃铛、齿轮固定不动，不垫着就会压住滚上来的切换栏。 */
@media(max-width:899px){.qp{padding-top:0}.qp .qh{position:sticky;top:0;z-index:5;gap:8px;min-height:calc(52px + env(safe-area-inset-top));margin-inline:calc(-1*var(--qx));padding:env(safe-area-inset-top) calc(80px + var(--qx)) 0 calc(4px + var(--qx));background:var(--bg)}}
@media(max-width:389px){.qp .qh .tn-pomo-main{display:none}}@media(max-width:350px){.qp .qrf{font-size:0}.qp .qrf:after{content:"刷新";font-size:var(--fz-s)}}@media(max-width:600px){html:is([data-ui="130"],[data-ui="145"]) .qp .qh .tn-pomo-main{display:none}}@media(max-width:430px){html[data-ui="115"] .qp .qh .tn-pomo-main{display:none}html:is([data-ui="130"],[data-ui="145"]) .qp .qrf{font-size:0}html:is([data-ui="130"],[data-ui="145"]) .qp .qrf:after{content:"刷新";font-size:var(--fz-s)}}.qp .qtabs{margin:6px 0 14px}.qp .qst:empty{display:none}
.qd-title,.qd-meter,.qd-strip{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.qd-title{margin:16px 0 12px}.qd-title>.cr-bar{padding:0;margin-left:auto}.qd-title>small{margin-right:auto}
.qd-title>small:has(.qd-delta),.qd-delta{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.qd-delta span{white-space:nowrap}.qd-delta .more{color:var(--wait)}.qd-delta .less{color:light-dark(#08756a,#64c8b5)}
@media(max-width:420px){.qd-title>small:has(.qd-delta),.qd-delta{gap:8px;font-size:12px}}
.qd-grid,.qd-charts{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;align-items:start}
.qd-card,.qd-strip,.qd-all{min-width:0;padding:16px;background:var(--card);border:1px solid var(--line);border-radius:15px;overflow-wrap:anywhere}
.qd-card .qd-title{margin:0 0 10px}.qd-card .qd-title>small{margin:0}.qd-card .qd-title>b:before{content:'';display:inline-block;width:9px;height:9px;margin-right:8px;background:var(--tone);border-radius:50%}
.qd-card small,.qd-title small,.qd-foot,.qd-strip,.qd-all>summary,#qb>small{display:block;color:var(--mute);font-size:var(--fz-xs)}
.qd-meter{flex-wrap:nowrap;justify-content:flex-start;gap:12px}.qd-meter>div:last-child{min-width:0}.qd-meter b{font-size:var(--fz-h)}
.qd-ring{position:relative;flex:none;width:38%;max-width:136px}.qd-ring svg{display:block;width:100%}
.qd-ring>div{position:absolute;inset:0;display:grid;place-content:center;text-align:center;line-height:1.3}
.qd-foot{border-top:1px solid var(--line);padding-top:7px;margin-top:8px}
.qd-accounts>small{grid-column:1/-1}.qd-accounts>small:empty{display:none}
.qd-grid>.qd-card{align-self:stretch;min-height:0;position:relative}
.qd-toggle{font:inherit;color:inherit;border:0;background:none;cursor:pointer;padding:0}
.qd-toggle:after{content:' ›';display:inline-block;margin-left:5px}.qd-toggle[aria-expanded=true]:after{transform:rotate(90deg)}
.qd-toggle:before{content:'';position:absolute;inset:0;border-radius:15px}.qd-toggle:hover,.qd-toggle[aria-expanded=true]{color:var(--fg)}
.qd-accounts:not([hidden]){display:grid;grid-column:1/-1;order:1;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr));padding:14px 16px;background:var(--card);border:1px solid var(--line);border-radius:15px}
.qd-accounts>div{min-width:0;overflow-wrap:anywhere;border-left:3px solid var(--line);padding-left:12px;font-size:var(--fz-s)}
.qd-accounts>div.current{border-color:#46b8a4}.qd-accounts small{display:block;color:var(--mute);margin-top:4px;font-size:var(--fz-xs)}
@media(max-width:1220px){.qd-accounts:not([hidden]){order:0}}
.qd-all>summary{cursor:pointer;list-style:none}.qd-all>summary::-webkit-details-marker{display:none}
.qd-strip{margin-top:12px;padding:12px 16px}.qd-all{padding:10px 16px;margin-top:8px}.qd-all>summary:before{content:'▸　'}.qd-all[open]>summary:before{content:'▾　'}
.qd-charts{grid-template-columns:minmax(0,2fr) minmax(0,1fr);margin:14px 0 8px;align-items:stretch}
.qd-single{grid-template-columns:repeat(2,minmax(0,1fr))}
.qd-session{display:grid;align-items:center;grid-template-columns:1.3em minmax(0,1fr) 24% 5.2em 1em;gap:8px;width:100%;min-height:42px;padding:0 4px;border:0;border-radius:7px;background:none;color:var(--fg);font:inherit;font-size:var(--fz-s);text-align:left;cursor:pointer}
.qd-session:first-of-type{margin-top:8px}.qd-session:hover,.qd-session:focus-visible{background:var(--sunk)}
.qd-session>span:first-child,.qd-session>span:last-child{color:var(--mute);text-align:center}.qd-session b{text-align:right;white-space:nowrap}
.qd-name{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}.qd-session .qd-track i{background:#9698fa;border-radius:4px}
@media(max-width:520px){.qd-session{grid-template-columns:1.2em minmax(0,1fr) auto 1em;gap:5px;min-height:52px;padding:7px 0}.qd-session .qd-track{grid-area:2/2/3/4}.qd-session b{grid-area:1/3}.qd-session>span:last-child{grid-area:1/4/3/5}}
.qd-bars{display:flex;overflow:auto;gap:6px;padding-top:15px;scrollbar-width:thin}.qd-day{flex:1 0 60px;text-align:center}
.qd-day>div{height:155px;max-width:42px;display:flex;flex-direction:column-reverse;margin:5px auto;background:var(--sunk);border-radius:5px;overflow:hidden}
.qd-day i,.qd-track i{display:block;height:100%}.qd-track{height:6px;background:var(--line);border-radius:4px;overflow:hidden}
.qd-charts .qd-title{margin:13px 0 4px;font-size:var(--fz-s)}.qp .ut div{padding:14px 16px}.qp .ut b{font-size:calc(var(--fz) * 1.5)}
.qp .dr-scope{padding:18px;gap:14px}.qp .dr-row{padding-top:14px;gap:12px}.qp .dr-row[hidden]{display:none}.qp .dr-grid{gap:16px}
.qp .dr-expand,.qp .uh select{border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:8px;padding:8px 10px;font:inherit;font-size:var(--fz-s);cursor:pointer}
.qp .dr-expand{margin-left:auto}.qp .dr-expand[hidden]{display:none}.qp .ur>summary{padding-block:14px}.qp .ua{margin-bottom:18px}
@media(prefers-color-scheme:dark){body.tn-pad:has(.qp){--bg:#101216;--card:#191c23;--sunk:#222730;--line:#303641;--mute:#acb4c4;--sel:#282d38;--fg:#eff1f6}}
@media(max-width:1220px){.qd-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:760px){.qd-grid,.qd-charts{grid-template-columns:minmax(0,1fr)}.qd-card{padding:13px}.qd-ring{width:100px}.qd-meter{gap:22px}.qd-title>.cr-bar{margin:0;gap:4px}.qd-title>.cr-bar button{padding:0 7px}.qp .qtabs button{padding:0 11px}.qp .ut div{padding:10px}.qp .ut b{font-size:var(--fz-t)}.qp .dr-scope{padding:12px}.qd-day{flex-basis:44px}.qd-bars{gap:2px}.qd-day>div{max-width:28px}}
@media(max-width:520px){.qd-all .qtr{flex-wrap:wrap;gap:4px 8px}.qd-all .qtr-s{white-space:normal}.qd-all .qtr-l~.qtr-s{flex-basis:100%}.qp .ur .un b{white-space:normal;overflow-wrap:anywhere}.qp .ut small{white-space:normal}.qp .qd-day small{line-height:1.35}.qp .qh{flex-wrap:wrap;gap:6px}.qp .qh h1{white-space:nowrap}.qp .qrf{padding:0 10px;white-space:nowrap}}
@media(max-width:520px){.qp .qd-bars:has(.qd-day:nth-child(7):last-child){gap:0}.qp .qd-bars:has(.qd-day:nth-child(7):last-child) .qd-day{flex:1 1 0;min-width:0}.qd-day small{font-size:calc(var(--fz-xs) * .88);overflow-wrap:anywhere}.qp .uh select{min-height:40px;max-width:100%}.qp .uq{width:100%;min-height:40px}.qp .cr-bar button,.qp .qtabs button,.qp .dr-sync,.qp .dr-expand,.qp .dr-f select,.qp .qrf{min-height:40px}.qp .dr-grid{grid-template-columns:minmax(0,1fr)}.qp .qd-all{padding:10px}.qp .qd-meter{gap:12px}.qp .qd-ring{width:35%}.qp .qd-ring b{font-size:var(--fz)}.qp .qtabs{width:100%}.qp .qtabs button{flex:1;padding:0 5px}.qp .uz .cr-bar{flex-wrap:wrap;gap:4px}.qp .uz .cr-bar button{padding:0 7px}}
@media(max-width:360px){.qp .qd-title>.cr-bar{width:100%}.qp .qd-title>.cr-bar button{padding-inline:4px;flex:auto}}
"""
