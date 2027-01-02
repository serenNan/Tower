"""ui_theme.py — 看板、按公司、对话页、讲解页目录共用的设计 token（CSS 变量，亮/暗两套）与基础排版。
中性 ChatGPT/Codex 风：白底黑强调、紧凑，系统无衬线字体，无外部资源。规格见 Tower 镜像 UI 设计稿 design-spec.md。"""

TOKENS = """:root{color-scheme:light dark;
--bg:#fff;--card:#fff;--sunk:#f4f4f4;--fg:#0d0d0d;--mute:#5d5d5d;--faint:#8f8f8f;--line:#e5e5e5;
--acc:#0d0d0d;--acc-fg:#fff;--acc-soft:#fdecec;--me:#f1f1f1;--peer:#fff;--sel:#ececec;--side:#f9f9f9;--code:#f7f7f7;--codeh:#ececec;
--run:#10a37f;--done:#2f6fe4;--old:#e02e2a;--wait:#b35c00;--oth:#2f6fe4;--idle:#b4b4b4;--gone:#a39400;--waitbg:#fff4e0;
--btn:var(--acc);--sh:0 2px 12px rgba(0,0,0,.06);
--r-sm:8px;--r:10px;--r-lg:16px;--soft:.16s;--soft-ease:cubic-bezier(.2,.8,.2,1);--soft-wait:.4s;--sans:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB",sans-serif;
--serif:var(--sans);--mono:ui-monospace,"SF Mono",Menlo,monospace;
--you:#d9480f;--yousoft:#fff1e6;--youline:#ffc9a3;--hotline:#f6c4c2;
--ask:#a34bd6;
--ball-1:#4a84ff;--ball-2:#8a68ff;--ball-3:#3fd9c8;--ball-4:#f47fcb;--ball-lit:#fff;--ball-edge:#1c2f9e73;
--violet:var(--ball-2);--teal:var(--ball-3);--pink:var(--ball-4);
--add-bg:#e6f6ec;--add-fg:#116329;--del-bg:#fdecec;--del-fg:#b42318;--add-em:#b4e5c5;--del-em:#f7c1bd;--hunk:#eef2fb}
@media (prefers-color-scheme:dark){:root{
--bg:#212121;--card:#2f2f2f;--sunk:#2f2f2f;--fg:#ececec;--mute:#b4b4b4;--faint:#8a8a8a;--line:#3a3a3a;
--acc:#fff;--acc-fg:#0d0d0d;--acc-soft:#3a2323;--me:#303030;--peer:#212121;--sel:#2a2a2a;--side:#171717;--code:#171717;--codeh:#2a2a2a;
--run:#19c37d;--done:#7aa2f7;--old:#ff6b6b;--wait:#f5a524;--oth:#6ea8ff;--idle:#6f6f6f;--gone:#e2d14a;--waitbg:#2c2414;
--you:#ff922b;--yousoft:#33251a;--youline:#6b4325;--hotline:#5a3030;
--ask:#dba8ff;
--sh:none;--add-bg:#15301f;--add-fg:#7ee2a0;--del-bg:#3a1d1d;--del-fg:#ff9a94;--add-em:#25603b;--del-em:#6e2c2c;--hunk:#232a3a}}
/* 全站字号阶梯，只在这里定义：--fz 正文（手机 15px，宽屏 15~17px 随视口）× 设置倍率 --ui；其余各档是它的倍数，各页只引用不再写 px */
:root{--fz:calc(15px * var(--ui,1));--fz-t:calc(var(--fz) * 1.25);--fz-h:calc(var(--fz) * 1.1);--fz-s:calc(var(--fz) * .85);--fz-xs:calc(var(--fz) * .78);--fz-c:calc(var(--fz) * .87)}
@media (min-width:901px){:root{--fz:calc(clamp(15px,calc(15px + (100vw - 901px) * .0021),17px) * var(--ui,1))}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%;touch-action:manipulation}body{touch-action:manipulation}
body{margin:0;background:var(--bg);color:var(--fg);font-size:var(--fz);line-height:1.6;font-family:var(--sans);-webkit-font-smoothing:antialiased;letter-spacing:-.005em}
a{color:var(--acc)}
"""
