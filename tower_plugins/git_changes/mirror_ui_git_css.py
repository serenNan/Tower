"""Git 面板样式：全部 .tg- 前缀，颜色只用页面主题变量，不带动画。
右栏 320px 里一行一个文件；非右栏布局（手机 / 窄屏全屏页）行高放到 44px 好点按。"""

CSS = r"""
.tg-panel{border:1px solid var(--line);border-radius:10px;background:var(--card);margin-bottom:12px;font-size:13px;min-width:0;overflow:clip}
.tg-id{display:flex;align-items:center;gap:6px;padding:6px 4px 4px 12px;min-width:0}
.tg-repo{flex:0 0 auto;max-width:58%;font-size:13px;font-weight:650;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tg-ref{flex:0 1 auto;min-width:2em;font:500 11px var(--mono);color:var(--run);border:1px solid color-mix(in srgb,var(--run) 40%,transparent);border-radius:5px;padding:1px 6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tg-ref.tg-warn{color:var(--wait);border-color:color-mix(in srgb,var(--wait) 45%,transparent)}
.tg-up{flex:none;font:11px var(--mono);color:var(--mute);white-space:nowrap}
/* 工作树选择器：跟着分支信息后面，长名字省略，自动/手选一眼分得开 */
.tg-panel{position:relative}
.tg-panel:has(.tg-wtp){overflow:visible}
.tg-wt{flex:0 1 auto;display:inline-flex;align-items:center;gap:4px;min-width:0;max-width:100%;padding:1px 5px;
border:1px dashed var(--line);border-radius:5px;background:none;color:var(--mute);font:500 11px var(--mono);text-align:left}
.tg-wtl{position:relative;display:flex;flex-wrap:wrap;min-width:0;padding:0 12px 5px}.tg-wtl .tg-wtp{top:100%}  /* 选择器单独一行：标题行只留仓库、分支和按钮 */
.tg-wt:hover{background:var(--sunk);color:var(--fg)}
.tg-wt.is-man{border-style:solid;border-color:color-mix(in srgb,var(--done) 45%,transparent);color:var(--fg)}
.tg-wt-n{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tg-wt-t{flex:none;font-size:10px;color:var(--faint)}
.tg-wt.is-man .tg-wt-t{color:var(--done)}
.tg-wt.is-todo{border-color:color-mix(in srgb,var(--wait) 50%,transparent);color:var(--fg)}
.tg-wt.is-todo .tg-wt-t{color:var(--wait)}
.tg-id.is-todo .tg-ref{color:var(--mute);border-color:var(--line)}
.tg-wt-hint{padding:0 12px 5px;color:var(--mute);font-size:11px;line-height:1.4;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tg-wt-hint.is-wrap{white-space:normal}
.tg-wtp{position:absolute;left:8px;right:8px;top:34px;z-index:20;max-height:60vh;overflow:auto;
background:var(--card);border:1px solid var(--line);border-radius:8px;padding:4px;box-shadow:0 6px 18px rgba(0,0,0,.25)}
.tg-wtp-h{padding:5px 8px 6px;color:var(--faint);font-size:11px;line-height:1.45}
.tg-wtsel{display:flex;flex-wrap:wrap;align-items:center;gap:2px 8px;box-sizing:border-box;width:100%;min-width:0;padding:5px 8px;border:0;
border-radius:6px;background:none;color:var(--fg);font-size:12px;text-align:left}
.tg-wtsel:hover{background:var(--sunk)}
.tg-wtsel:focus-visible{outline:2px solid var(--done);outline-offset:-2px}
.tg-wtsel.is-cur{background:var(--sel)}
.tg-wtsel-b{flex:0 0 auto;max-width:100%;font:500 11.5px var(--mono);color:var(--run);overflow-wrap:anywhere}
.tg-wtsel-d{flex:1 1 4em;min-width:0;color:var(--faint);font-size:10.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tg-wtp-g{padding:6px 8px 2px;color:var(--faint);font-size:10.5px;border-top:1px solid var(--line);margin-top:4px}
.tg-wtsel.is-dim .tg-wtsel-b,.tg-wtsel.is-off .tg-wtsel-b{color:var(--faint)}
.tg-wtsel.is-off{opacity:.55;cursor:not-allowed}
.tg-wterr{padding:4px 12px 6px;color:var(--del-fg);font-size:11.5px;line-height:1.4}
@media (max-width:390px){.tg-id{gap:4px;padding-right:2px}.tg-repo{max-width:44%}.tg-wt{font-size:10.5px}.tg-wt-t{display:none}.tg-id.is-todo .tg-ref{color:var(--mute);border-color:var(--line)}
.tg-wt-hint{white-space:normal;font-size:10.5px;padding-bottom:4px}}
.tg-btn{flex:none;margin-left:8px;padding:3px 10px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--fg);font-size:12px}
.tg-btn:hover{background:var(--sunk)}
.tg-btn.tg-ic{margin-left:auto;width:28px;height:28px;padding:0;border:0;background:none;color:var(--mute);font-size:15px}
.tg-btn.tg-ic.is-busy{opacity:.4}
.tg-btn.tg-adv{margin-left:auto;padding:3px 8px;border:0;background:none;color:var(--mute)}.tg-btn.tg-adv:hover{background:var(--sunk);color:var(--fg)}.tg-btn.tg-adv+.tg-ic{margin-left:0}
.tg-sumb{min-width:2em;overflow:hidden;text-overflow:ellipsis}
.tg-sub{display:flex;flex-wrap:wrap;gap:2px 10px;padding:0 12px 6px;font-size:11.5px;color:var(--faint)}
.tg-add{color:var(--add-fg)}.tg-del{color:var(--del-fg)}.tg-dim{color:var(--faint)}.tg-bad{color:var(--del-fg);font-weight:600}
.tg-tabs{display:flex;padding:0 6px;border-bottom:1px solid var(--line)}
.tg-tabs button{border:0;border-bottom:2px solid transparent;background:none;color:var(--mute);font-size:12.5px;font-weight:500;padding:6px 8px 5px}
.tg-tabs button.on{color:var(--fg);font-weight:650;border-bottom-color:var(--done)}
.tg-b{padding:2px 0 6px}
.tg-q{display:block;box-sizing:border-box;width:calc(100% - 16px);height:28px;margin:8px 8px 4px;padding:0 8px;border:1px solid var(--line);border-radius:6px;background:var(--sunk);color:var(--fg);font-size:12.5px;outline:0;-webkit-appearance:none;appearance:none}
.tg-q:focus{border-color:var(--faint)}
.tg-em{padding:14px 12px;color:var(--mute);font-size:12.5px;line-height:1.55}
.tg-em.tg-none{padding:4px 12px 6px 32px;color:var(--faint)}
.tg-ban{margin:8px 8px 4px;padding:6px 8px;border-radius:6px;background:var(--waitbg);color:var(--wait);font-size:12px;line-height:1.5}
.tg-grp{position:sticky;top:-12px;z-index:1;display:flex;align-items:center;gap:6px;width:100%;padding:6px 10px 5px 12px;border:0;background:var(--card);color:var(--mute);font-size:11.5px;text-align:left}
.tg-grp b{flex:none;color:var(--fg);font-weight:650}
.tg-car{flex:none;width:5px;height:5px;border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;transform:rotate(45deg);margin:-3px 3px 0 1px}
.tg-grp[aria-expanded=false] .tg-car{transform:rotate(-45deg);margin-top:0}
.tg-base{flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--faint)}
.tg-cnt{flex:none;font:600 10.5px var(--mono);background:var(--sunk);border-radius:8px;padding:1px 6px;color:var(--mute)}
.tg-row{display:flex;align-items:center;gap:6px;box-sizing:border-box;width:100%;min-width:0;min-height:26px;padding:2px 10px;border:0;border-left:2px solid transparent;background:none;color:inherit;text-align:left;font-size:12.5px}
.tg-row:hover{background:var(--sunk)}
.tg-row.is-sel{background:var(--sel);border-left-color:var(--done)}
.tg-row:focus-visible,.tg-grp:focus-visible,.tg-btn:focus-visible,.tg-more:focus-visible,.tg-tabs button:focus-visible{outline:2px solid var(--done);outline-offset:-2px}
.tg-st{flex:none;width:14px;text-align:center;font:600 11px var(--mono);color:var(--mute)}
.tg-st-M,.tg-st-T{color:var(--wait)}.tg-st-A,.tg-st-q{color:var(--run)}.tg-st-D,.tg-st-U{color:var(--del-fg)}.tg-st-R,.tg-st-C{color:var(--done)}
.tg-name{flex:0 1 auto;min-width:2em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tg-path{flex:1 1 0;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;direction:rtl;text-align:left;color:var(--faint);font-size:11px}
.tg-tag{flex:none;font-size:10px;color:var(--mute);border:1px solid var(--line);border-radius:4px;padding:0 4px}
.tg-stat{flex:none;font:500 11px var(--mono);white-space:nowrap}
.tg-more{display:block;box-sizing:border-box;width:calc(100% - 16px);margin:4px 8px;padding:5px;border:1px dashed var(--line);border-radius:6px;background:none;color:var(--mute);font-size:12px}
.tg-more:hover{background:var(--sunk);color:var(--fg)}
.tg-commit{align-items:flex-start;padding-top:5px;padding-bottom:5px}
.tg-dot{flex:none;box-sizing:border-box;width:7px;height:7px;border-radius:50%;background:var(--done);margin:5px 2px 0 3px}
.tg-mg .tg-dot{background:none;border:1.5px solid var(--faint)}.tg-mg .tg-subj{color:var(--mute)}
.tg-hd .tg-dot{box-shadow:0 0 0 3px color-mix(in srgb,var(--done) 30%,transparent)}
.tg-cm{flex:1 1 0;min-width:0;display:flex;flex-direction:column;gap:1px}
.tg-subj{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tg-meta{display:flex;align-items:center;gap:8px;min-width:0;overflow:hidden;white-space:nowrap;font:10.5px var(--mono);color:var(--faint)}
.tg-meta>span{flex:none}.tg-meta>.tg-au{flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis}
.tg-chip{flex:0 1 auto;min-width:0;max-width:12em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font:500 10px var(--mono);border:1px solid var(--line);border-radius:4px;padding:0 4px;color:var(--run)}
.tg-meta>.tg-chip{flex:0 100 auto;max-width:9em}.tg-meta>.tg-chip-n{flex:none}
.tg-chip-tag{color:var(--wait)}.tg-chip-rem{color:var(--done)}.tg-chip-n{color:var(--faint);border:0;padding:0}
.tg-fl{padding:0 0 24px}
.tg-fl .tg-panel{border:0;border-radius:0;background:none;margin:0;font-size:14px}
.tg-fl .tg-grp{top:0;background:var(--bg)}
.tg-work .tg-em{text-align:center;padding:48px 20px}
.tg-work .hk .r i{width:44px}
.tg-fnav{align-items:center}
.tg-fnav button:disabled{opacity:.35;cursor:default}
.tg-pos{flex:none;min-width:6em;padding:0 4px;text-align:center;font-size:12px;color:var(--mute);white-space:nowrap}
.tg-cv{max-width:760px;margin:0 auto;padding:4px 4px 24px}
.tg-cv h3{margin:4px 0 8px;font-size:17px;line-height:1.4;overflow-wrap:anywhere}
.tg-kv{display:flex;flex-wrap:wrap;gap:4px 12px;margin-bottom:8px;font-size:12.5px;color:var(--mute)}
.tg-kv code{font:12px var(--mono);color:var(--faint);overflow-wrap:anywhere;user-select:all;-webkit-user-select:all}
.tg-refs{display:flex;flex-wrap:wrap;gap:4px;margin-bottom:8px}
.tg-cv .tg-ban{margin:0 0 10px}
.tg-msg{margin:0 0 12px;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);font:13px/1.6 var(--sans);white-space:pre-wrap;overflow-wrap:anywhere}
.tg-sum{margin:0 0 6px;padding:0 2px;font-size:12.5px;color:var(--mute)}
.tg-flist{border:1px solid var(--line);border-radius:10px;overflow:hidden;background:var(--card)}
.tg-flist .tg-row{min-height:32px;font-size:13px}
@media (min-width:1100px) and (orientation:landscape){.tg-fnav{justify-content:center}.tg-fnav button{flex:0 0 132px;min-height:34px;border-radius:8px;font-size:12.5px}}
@media (max-width:1099px),(orientation:portrait){
.tg-row{min-height:44px;padding:4px 14px;font-size:14px}.tg-path{font-size:12px}.tg-st{font-size:12.5px}
.tg-grp{min-height:40px;padding:8px 14px;font-size:12.5px}.tg-tabs button{min-height:44px;padding:8px 14px;font-size:14px}
.tg-btn.tg-ic{width:44px;height:44px;font-size:18px}.tg-btn{min-height:36px;font-size:13.5px}.tg-btn.tg-adv{min-height:44px;padding:3px 12px}.tg-id{padding:6px 2px 4px 14px}.tg-repo{font-size:15px}.tg-ref{font-size:12px}
.tg-sub{padding:0 14px 8px;font-size:12.5px}.tg-q{height:40px;margin:10px 12px 6px;width:calc(100% - 24px);font-size:16px}
.tg-more{min-height:44px;font-size:13.5px}.tg-meta{font-size:11.5px}.tg-flist .tg-row{min-height:44px}.tg-pos{min-width:0;font-size:11.5px}}
"""
