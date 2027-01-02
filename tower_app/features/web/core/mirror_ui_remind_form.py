"""提醒时间表单的样式：待办编辑框和提醒插件共用，提醒关掉时待办照样能改。"""

CSS = r"""
:root{--remind:#d98016}@media(prefers-color-scheme:dark){:root{--remind:#f0a040}}
.td-editor input,.td-editor textarea{width:100%;min-width:0;box-sizing:border-box;background:var(--sunk);border:1px solid var(--line);color:var(--fg);border-radius:8px;padding:7px 8px;font:inherit;margin:4px 0}
.rm-when{display:flex;gap:6px}.rm-when input{flex:1 1 0;width:auto}.rm-when input[type=time]{flex:0 0 112px}
.rm-err{color:var(--old);font-size:13px;margin:5px 0 0}.rm-err:empty{display:none}
.rm-overlay{position:fixed;inset:0;z-index:100;background:#0007;display:flex;align-items:center;justify-content:center;padding:16px}
.rm-overlay[hidden]{display:none}
.rm-actions{display:flex;gap:8px;margin-top:12px}
.rm-actions button{flex:1;min-width:0;border:1px solid var(--line);background:none;color:var(--fg);border-radius:8px;padding:8px 4px;font:inherit;font-size:13px;cursor:pointer}.rm-actions button.primary{background:var(--remind);color:#111;border-color:transparent;font-weight:600}
.rm-actions button:disabled{opacity:.5;cursor:wait}
@media(max-width:600px){.rm-actions button{min-height:42px}}
"""
