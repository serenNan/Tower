---
name: verify-tower
description: 在隔离端口起一份 Tower 网页预览，用 Playwright 驱动会话/待办等页面并留截图证据，用来验证 Tower 网页改动。改完界面或交互后自审、排查网页问题时用。
---

# verify-tower

给 Tower 网页看板做「真跑一遍」的验收：从当前仓库（含 worktree）在临时端口起一份**独立的预览副本**，
用 Playwright 像用户一样点进去、截图、留下证据，然后关掉预览。全程不碰正跑的 **8792** 和 **Tower.app**。

## 0. 铁律

- **绝不** 在 8792 上驱动，**绝不** 调 `skills/central-hub/scripts/restart_mirror.py`（那是重启线上服务，会让正在用的手机和 App 断线）。
- **只关自己起的进程**：按 `run.env` 里的 pid 杀，不按进程名杀；不 `pkill python3`。
- **预览里的发送默认是真的**：没设 `TOWER_PREVIEW_SEND` 就用 `launch.sh` 起的预览，在会话页点发送、停止、撤回会直接作用到用户正在用的终端。
  不打算真发就用 `TOWER_PREVIEW_SEND=1`（只演练）或 `TOWER_PREVIEW_SEND=0`（全拦）起；要真发，只对自己开的测试会话。
- 预览副本会打断会写真实状态的能力（`TOWER_PREVIEW=1`）：写入默认 403，只有 `POST /ledger/title`（写快照）和会话页的发送/停止/撤回例外、不跑提醒/推送/停放/额度后台线程。
- **数据隔离**：台账、耗时日志、讲解页已读记录都改到本次证据目录（`launch.sh` 用环境变量指过去），跑预览不往主仓库 `.local/` 落任何东西。
- 证据是 `.local/verify/<运行号>/`，teardown 只关进程，**不删证据**。

## 1. Launch —— 起一份隔离预览

```sh
TOWER_PREVIEW_SEND=1 sh skills/verify-tower/scripts/launch.sh   # 平时用这个：发送只演练，不进终端
sh skills/verify-tower/scripts/launch.sh          # 发送/停止/撤回会真的作用到终端；默认从 18792 起，被占就往后挪
sh skills/verify-tower/scripts/launch.sh 18795    # 指定起始端口（同样是真发）
```

脚本做五件事：选空端口 → 为本次运行生成**独立 CSRF 密钥**（不借主仓库那把）→
把主仓库 `.local/tasks.json` 拷一份快照到证据目录 → 注入隔离环境变量 → 起
`python3 skills/central-hub/scripts/mirror_server.py --port <port> --bind 127.0.0.1`，
等到「日志出现 `镜像 http://127.0.0.1:<port>/`」**且** `/s` 返回 200 才算就绪。

注入的环境变量（台账快照、耗时、已读这几个路径记在 `run.env`，便于事后核对）：

| 变量 | 值 | 为什么 |
|---|---|---|
| `TOWER_PREVIEW` | `1` | 预览闸 |
| `TOWER_PREVIEW_SEND` | 外部没设就是 `real` | 发送是否真进终端，三种取值见下文；不记进 `run.env`，报告里自己写明用了哪种 |
| `TOWER_MIRROR_KEY_FILE` | 证据目录的 `ipad-mirror.key` | 不借线上令牌 |
| `TOWER_TASKS_FILE` | 证据目录的 `tasks.json` 快照 | 台账能读，写也只写快照 |
| `TOWER_TG_CHAT` | 空串 | `POST /ledger/title` 的自检要求，防发 TG |
| `TOWER_PIN_CMD` | 空串 | 同上，防刷生产置顶 |
| `TOWER_MIRROR_TIMING` | 证据目录的 `mirror-timing.log` | 耗时流水别写主仓库 |
| `TOWER_DOCS_SEEN` | 证据目录的 `docs-seen.json` | 讲解页已读别写主仓库 |
| `TOWER_UI_PREFS` | 证据目录的 `ui-prefs.json` | 外观偏好多端同步写到隔离文件，别改用户正在用的 |
| `TOWER_SESSION_SEEN` | 证据目录的 `session-seen.json`（外部已设则沿用） | 会话列表未读的已看记录别写主仓库 |

就绪后打印：

```
RUN_ID=20261214-160219-93804
RUN_PORT=18792
EVID=/…/.claude/worktrees/<name>/.local/verify/20261214-160219-93804
READY 镜像 http://127.0.0.1:18792/ (pid 93817)
```

后面每个命令都用 **`EVID` 那个目录**（相对路径 `.local/verify/<RUN_ID>` 也行，脚本自己 cd 到仓库根）。

为什么这样起：
- 用 worktree 里的 `mirror_server.py`，验证的就是当前分支的代码；会话、待办、讲解页仍读主仓库 `.local/`（`mirror_docs.main_repo()` 会把 worktree 截回主仓库），所以看到的是真实数据。
- **台账是例外**：`tower_app/tasks.py` 读的是「本仓库」的 `.local/tasks.json`，worktree 里没有，台账页会直接报「台账文件不存在」。
  启动脚本把主仓库那份拷成快照并用 `TOWER_TASKS_FILE` 指过去：页面能真看台账，改也只改快照。
- 绑 `127.0.0.1`，不对外网/局域网开放，`Host` 白名单自动带本端口。

写操作的实测边界（`tower_app/features/web/core/mirror_preview.py`）：

- `POST /ledger/title` 始终放行，且它会**真的写台账**（写的是 `TOWER_TASKS_FILE` 那份快照）。
  写前先过 `mirror_ledger_title_api.preview_ready()` 自检：`TOWER_TASKS_FILE` 非空、`TOWER_TG_CHAT` 为空串、`TOWER_PIN_CMD` 为空串，缺一样回 503 而不是写。
- 其余 POST（`/todo` 的增改删、`/quota` 刷新、`/ledger/tag`、新建会话……）一律 **403**，文案里写「预览副本只放行台账标题编辑」（`TOWER_PREVIEW_SEND=1` 时是「…台账标题编辑和演练发送」）。
- 会话页的发送由 `TOWER_PREVIEW_SEND` 决定：
  - `real`（`launch.sh` 的默认）：`/s/<pane>/send`、`stop`、`undo` 放行且**真的作用到终端**；`send-dismiss` 也放行，只删发送回执、不碰终端。
  - `1`：只放行 `send`，做 dry-run 回 202，一个字都不写终端；停止、撤回仍 403。
  - `0` 等其他值：全部 403。
- 网页上已经没有标题改名按钮（`mirror_ledger_title_ui.py` 只留样式），所以这条放行路径只能在浏览器控制台/脚本里调。

## 2. Doctor —— 值不值得驱动

```sh
sh skills/verify-tower/scripts/doctor.sh .local/verify/<RUN_ID>
```

只读六项，任何一项 FAIL 就别驱动、先修：

| 检查 | 判据 |
|---|---|
| 进程 | `run.env` 里的 pid 还在 |
| 端口归属 | 监听该端口的就是这个 pid（不是别人的镜像） |
| 首页 | `/s` 返回 200 |
| 预览模式 | 日志里有「预览模式」那行 |
| 写闸生效 | 不带令牌 `POST /todo` 返回 403 |
| 线上未受影响 | 8792 的 pid 跟启动时记的一样 |

末尾打印 `PASS 可以驱动` 或 `FAIL 别驱动`（并退 1）。它还会打一行 `/mirror/version`，冻结证据时可对比。

## 3. Drive —— 像用户一样走一遍

```sh
node skills/verify-tower/scripts/drive.mjs .local/verify/<RUN_ID>            # 默认子页 /todo
node skills/verify-tower/scripts/drive.mjs .local/verify/<RUN_ID> /ledger    # 换子页
```

浏览器从哪来：脚本自己按 `$PLAYWRIGHT_PKG` → 仓库 `node_modules` → `~/.npm/_npx/*/node_modules/playwright`（取版本最高的）→
全局 `node_modules`（这套顺序在 `scripts/find-playwright.sh` 里，`drive.mjs` 直接调它，别抄两处）；
起浏览器时按「`~/Library/Caches/ms-playwright/chromium-<版本号>` 里的 Chrome for Testing 快照（版本高的先用）→
本机 Edge（`channel: 'msedge'`）→ playwright 自带 chromium」逐个真起，起得来就用。
本机 `ms-playwright/chromium-1234` 有 Chrome for Testing，所以实际走的是这个快照；用哪个会写进 `facts.json` 的 `浏览器` 键。
自己写脚本也不许 `channel: 'chrome'` 跑无窗口（hook 会拦）：它占住用户的 Chrome 图标，被掐断还会残留；`executablePath` 取 `node tests/tools/playwright_shell.mjs` 打印的 `shell`。

走的三段（选择器都是仓库里真实的）：

1. `/` → 应 302 到 `/s`；数 `[data-pid]`（会话条数），取 `a[aria-label]` 的导航项，再按 ⌘P 打第一个会话的名字，看结果变少。
2. 会话列表截图 `01-list.png`。
3. 子页：`/todo` 用 `#ta`（输入框）、`#tl`（列表）、当前导航 `a[aria-current]`；其他子页断言标题和 `a[aria-current]`。
   截图 `02-<子页>.png`。
4. 从列表取第一行 `data-pid` 打开会话页：`#main` 是主区，`.nm` 是标题栏，`#st` 是状态文字，`#txt` 是回复框。
   截图 `03-session.png`。

跑完把本次结果落 `facts-<子页>.json`，同时按轮累加进同目录的 `facts.json`（每轮的键合在一起看），
并把页面 JS 报错收集进 `页面 JS 报错`；非空则退 1。

常用断言（改界面时直接抄）：

| 想证明的 | 看哪里 |
|---|---|
| 首页还能进 | `根路径落点` = `/s` |
| 列表/详情跳转通 | `会话页标题栏` 非空、`会话页状态` 是「在跑/待你指示/空闲」之一 |
| 待办页可读 | `待办条目数` ≥ 0（含已完成项）且 `待办输入框` = 1 |
| 前端没炸 | `页面 JS 报错` 为空数组 |

## 4. Evidence —— 证据标准与位置

全部落在 `.local/verify/<RUN_ID>/`（已在 `.gitignore` 的 `.local/` 下面，不进版本库）：

| 文件 | 是什么 |
|---|---|
| `run.env` | 本次运行的端口、pid、起始时间、启动时 8792 的 pid、台账快照与耗时/已读路径、隔离变量记录 |
| `tasks.json` | 启动时从主仓库拷的台账快照（`/ledger/title` 演练写的就是这一份） |
| `server.log` | 预览服务自己的 stdout/stderr（就绪那行、「预览模式」那行都在这） |
| `mirror-timing.log` / `docs-seen.json` | 本次运行的耗时流水与讲解页已读，跑完应只在证据目录里 |
| `01-list.png` / `02-<子页>.png` / `03-session.png` | 用户视角的截图，1440×900，非全页 |
| `facts.json` / `facts-<子页>.json` | 上面那些计数、标题、状态的机器可读版（前者跨轮合并，后者是当轮） |
| `ipad-mirror.key` | 本次运行专用的 CSRF 密钥（一次性，别外传） |

证据标准：
- **走真实用户路径**：点 `tr[data-href]` 进会话页，不调内部 setter，不用测试专用接口。
- **动作 + 结果都要**：截「打开后看到的这一屏」，同时断言标题/条数/状态，不只是最后一张图。
- **副作用跟可见的一起看**：除改台账标题和上面放行的发送/停止/撤回外，预览里写接口本来就该 403，报告里要写清「被预览闸挡住」而不是「功能没实现」。
- **不拿预览的 403 当功能 bug**：`TOWER_PREVIEW=1` 下 `/todo` 添加、新建会话都返回 403，这是设计如此；发送在 `TOWER_PREVIEW_SEND=0` 时 403，停止/撤回在 `1` 和 `0` 时都 403。
- **台账写入单独演练**：`python3 skills/verify-tower/scripts/ledger-drill.py .local/verify/<RUN_ID>`
  会真 POST 一条标题，然后复核快照变了、主仓库 `.local/tasks.json` 的 mtime 与那条标题都没变。
- 要证明「真发出去」：用默认的 `real` 起预览，只发给自己开的测试会话，验完关掉；不对着 8792 验，发进用户的会话要用户明确授权。

## 5. Teardown —— 关掉预览，保留证据

```sh
sh skills/verify-tower/scripts/teardown.sh .local/verify/<RUN_ID>
```

按 `run.env` 的 pid 关进程（最多等 15 秒，再 `kill -9`），然后确认端口已释放、列出证据文件。
`FAIL 端口 <port> 仍被占` 说明有别的东西在听——别乱杀，先 `lsof` 看看是谁。

**跑完一定要 teardown**，包括跑失败的迭代：`drive.mjs` 退 1 时也要关，不然脏端口会挡住下一次。

## 6. 页面之外还要跑什么

预览只能证明「页面渲染和跳转」，以下**必须另跑**：

```sh
python3 -m unittest discover -s tests -t .
```

改的是 `tower_app/features/web/` 下某个模块时，先跑对应镜像测试：

```sh
python3 -m unittest tests.test_mirror_git_ui tests.test_mirror_nav_perf
```

重测试走 `tower-test`，别在会话里直接压满机器（见 `skills/remote-test/SKILL.md`）。

## 7. 功能地图

页面清单与「每页看 `facts.json` 哪几个键」见 [`features/README.md`](features/README.md)（那里是唯一一张页面表）。
一个证明只驱动一个入口是不够的：地图列了哪几页，验收就跑哪几页。

## 8. 已知坑

- 验收完再跑一次 `doctor.sh` 会 FAIL（进程已关、端口已释放），这是**正常**：doctor 只回答「现在这实例值不值得驱动」。想知道那轮结果就看 `facts.json`。
- `/task`（任务中控）在浏览器里是 **401 空壳**：内嵌的是上游 SPA `/task/site/`，它要单独的登录态，服务端渲染的 `#main` 是空的。想验任务中控，走 `/task` 的 JSON 接口或单测，别指望截图。
- `/ledger` 首屏基本是空列表（`lg-list` 里没数据就是没数据），文字只有 150 字左右；要验台账得有对应条目。
- 会话页 300KB 以上（未压缩），首屏慢是正常的；`goto` 别用 `networkidle`（长轮询永不 idle），用 `domcontentloaded` + 等选择器。
- 本机没 `playwright-cli`、没 `python playwright`，只有 npx 缓存里的包；`npx playwright` 会因为缺自带 chromium 报版本缺失，所以 `drive.mjs` 直接用 `ms-playwright` 里的 Chrome for Testing 快照。
- 起服务时日志里会先刷两条 `SyntaxWarning: "\/"`，来自 `mirror_ui_attach` / `mirror_ui_ctl` 的长 JS 字符串，**不影响启动**，别当失败。
- 预览不跑 `log_rotate.rotate_all()`（它只认 `com.tower.*` 的 launchd 服务），所以不会动主仓库 `ipad-mirror.log`。
- 台账演练改的是 `.local/verify/<RUN_ID>/tasks.json` 快照，真台账（主仓库那份）不会被改；证据目录就是快照本身，删了没影响。
