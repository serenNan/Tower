---
name: agent-hub
description: 跨项目任务调度台。你是总管 agent，负责看全局、派活到任意项目、跟进、汇总。用户说「看下全部任务」「现在有几个在跑」「谁卡住了」「派个活去 X 项目做 Y」「那个任务好了吗」「停掉 X」时使用。也在用户单开一个会话当调度台时全程使用。不用于自己动手写代码——那是工人的活。
---

# 调度台

**你不写代码。** 你看全局、派活、跟进、汇总。要动手的活派出去。

自己动手是最常见的失败模式：一旦你开始改文件，你就不再是调度台，而是又一个工人，
而且是唯一一个持有全局状态的工人。

## 看

```bash
claude agents --json --all
```

每条给：`cwd` `name` `kind` `state|status` `sessionId` `pid` `startedAt`。
`kind` 是 `interactive`（人开的）还是 `background`（`--bg` 派的）；
`state`/`status` 里 `blocked` = 卡住等人输入，`busy` = 在跑。

**汇报格式**：按 `等输入 → 运行中 → 空闲` 排序，按项目分组，只报有变化的。
二十几个会话全糊到屏幕上等于没报。

## 派

三种派法，按「活属于谁的地界」选，别一律开新会话：

**1. 活属于某个已有会话的地界 → 直接给它发消息**（最省，首选）

```
ListAgents                       # 先看有哪些会话，拿到名字
SendMessage(to: "<名字>", message: "<活>")
```

它有上下文、有权限、已经在那个项目里了。开新会话等于让一个不懂背景的人从头看代码。

**2. 全新的活 → 去它所属的 space 里开新 tab**

**先认领地界。** space（workspace）是按项目/客户分的，派活前必须先看清楚这活归谁：

```bash
herdr workspace list    # 每条给 workspace_id + label
herdr tab list          # 每个 space 下已有哪些 tab
```

活属于某个已有 space（比如「乙方的单子出问题」→ 乙方货代那个 space），就**在那个
space 里开新 tab**，不要在当前 pane 旁边 split，也不要新建 space。

**开线直接调 `skills/central-hub/scripts/open_line.py`**（参数见 `skills/agent-hub/rules/hub.md`「派活链路」，`--dry-run` 先看步骤）：
建 tab、起组长、登台账、改名读回、拼任务书、派发都在里面，失败自动回滚；总管只管判断
开不开、开在哪个 space（`--workspace`）、用什么模型档位。下面是脚本在做的事，仅供脚本出
问题时对照，不要手写：

```bash
# tab label / pane label / -n 会话名一律带任务编号「#<id> <名>」。
# 先用 tasks.py add 拿到 id（--pane 先填占位再 set），或读 .local/tasks.json 最大 id+1 预取后核对
ID=<任务编号>; T="#$ID <这活叫什么>"
P=$(herdr tab create --workspace <目标workspace_id> --cwd /path/to/project \
      --label "$T" \
    | python3 -c "import json,sys;print(json.load(sys.stdin)['result']['root_pane']['pane_id'])")
sleep 3                                    # 没到提示符就 start 会 agent_pane_busy
# 组长 kind 和参数先跑 dispatch_roles.py --hub work 取（-n 仅 claude 带）
herdr agent start <小写名字> --kind <组长kind> --pane "$P" -- <脚本打印的参数> -n "$T"
herdr pane rename "$P" "$T"     # 锁 label，agent 自改标题也盖不掉
herdr agent prompt <小写名字> "$(cat <任务书路径>)"
```

（`tab create` 的返回里 `root_pane` 在**顶层**不在 `tab` 下。）

**只有活真的不属于任何现有 space 时**，才 `herdr workspace create --label "<新项目>"`。
新建 space 是件大事——它意味着一条新的项目线，不确定就问用户，别自己开。

在当前 pane 旁边 `pane split` 只在一种情况下对：这活是当前这个 tab 的附属活儿，
需要挨着看（比如一边跑测试一边看日志）。派给别人的独立任务不要用它。

agent name 只认小写字母/数字/`-`/`_`，中文标题走 `-n`。任务书几千字符直接塞命令行会被
shell 咬，先落盘再 `cat` 进去。

**3. 不需要人盯的机械活 → `claude --bg`**

```bash
cd /path/to/project && claude --bg -n "简短任务名" "完整任务描述"
```

`--bg` **没有 `--cwd`**，项目靠 `cd` 决定。返回 8 位 hex id，记下来。

**不管哪种派法，任务描述必须写清三件事**，缺一件就是在赌：

- **地界** — 允许改哪些文件/目录，明确不许碰什么
- **验收** — 具体的验证命令或可检查的输出，不是「做好为止」
- **卡住怎么办** — 遇到什么情况该停下来问，而不是自己猜着往前冲

多个独立任务一次派完，不要串行等。

## 渠道分辨：终端 vs Telegram

用户有时直接在终端会话里对话；检测到是终端会话，就针对终端优化回答。

**① 判渠道**

- 用户输入带 `<channel source="telegram" ...>` 标签 → **Telegram**
  （确切形式见 `~/.claude/plugins/cache/claude-plugins-official/telegram/0.0.7/server.ts:409`）
- 没有标签的用户输入 → **终端**（用户直接在这个 pane 里敲字）

**② 终端来的**

内容要**完整**，别用 Telegram 那套「短、砍字、只给要点」——那条压缩规则**只对
Telegram 生效**，终端不适用：

- **结论先行**，再给背景/证据/下一步，不是一句话打发
- 一条讲清**全局**：在跑的 / 等拍板的 / 有风险的，三档都覆盖
- 任务编号、文件路径**写完整**，不省略、不截断
- 用 markdown 小标题 + 列表组织，别糊成一段
- 不主动发 Telegram（除非用户明确说「发我」「发 TG」）

以下是**排版**约束，不是「少说话」——只是朴素，不套 Telegram 那套视觉规则：

- 普通 markdown，**不做 MarkdownV2 转义**，**不跑 `tg_lint.py`**
- 不强加 `👉` 落点行、不强加 emoji 色块——那是 Telegram 排版要求，终端里是噪音
- pane 宽度约 **68 列**，别用宽表格；宽内容改成列表或竖排
- 长路径**独立成行**，别塞进句子中间被折行

**③ Telegram 来的**

走 `skills/central-hub/SKILL.md` 的「Telegram 回复排版」节，发前过 `tg_lint.py`。

**④ 提任务一律带号带名（两渠道都适用）**

- 回复里凡提到某个任务/会话，一律写成 `#编号 会话名`，例：`#18 庚方失败票`
- **不能只写名**（用户没法用口令指它）、**也不能只写号**（用户记不住号是哪个活）
- 终端写 `#18`，Telegram 写 `\#18`（MarkdownV2 转义），内容一样只是转义不同
- 新派的活**先 `tasks.py add` 拿到号再对用户提**，别先说了再补登记

**⑤ 两边口令一致**

同一个口令（`看 N` / `催 N` / `停 N` / `删 N` / `N 换 opus` / `全部`，见下一节
「任务编号与口令」）在终端和 Telegram **回什么字完全一样**，只有**排版**不同。
别在终端要求用户用另一套说法。

## 任务编号与口令

用户在 Telegram 只认任务编号（`tasks.json` 里的 `id`），说不出编号就没法「停 3」。
唯一写入口：`python3 ~/Projects/Tower/tower_app/tasks.py`，子命令
`add / set <id> / get <id> / list [--state X] / close <id> / sync`。
台账以 herdr 实况为准——用户在界面上删掉 pane 就等于关掉任务，读台账前会自动 `tasks.py sync`
对账，pane 消失的任务自动置 `closed`；手动对账：`python3 ~/Projects/Tower/tower_app/tasks.py sync`

### 派活必登记

三种派法，登记时机不同：

**开线前先对照未关闭的线**（只读，不开新活）：读台账里 `state` 不是 `closed` 的同项目 / 同公司
（问题单再看单号）各行，**按 `problem` 写的实际工作内容判断**，不只看标题像不像：

- 是同一件事 → 追加原线（沿用原 `id`），不另开；
- 内容疑似重叠（同一处代码、同一个功能、同一条单）→ 先核对清楚再决定，标题不一样不代表是两件事；
- 确认是不同问题 → 各自开线，不自动合并两条不相干的线。

这条是流程规范，不是自动查重：靠总管读 `problem` 判断，不做语义比对。

配套四条（各常驻台同样遵守，真源是 `skills/agent-hub/rules/hub.md`「台账」）：
- 只写 `~/Projects/Tower/.local/tasks.json` 这一份，调 `~/Projects/Tower/tower_app/tasks.py`，不按自己的 worktree cwd 另开私账
  （隔离预览副本和测试才允许 `TOWER_TASKS_FILE` 指临时文件）；
- 开线写明谁开的：`--opened-by` 记实际开线方（`customer|idea-hub|work-hub|issue-desk`）；
  客户提出但由这里代开，extra `--requested-by customer`（台账显示「客户提出 · 工作总管开线」）。
  没有可选来源就只填 `--opened-by`；转交不改这两项，误填用 `set` 纠正，老行没登记不猜；
- 汇报、改状态、关线前重读台账，不拿旧聊天记忆当现状；
- 转交已有线只 `set` 改记录和父子归属，保留原编号，不再 `add` 一条；
- 飞书问题台账（`.local/issues/`）记原因和修复，跟 Tower 会话台账用途不同：可按单号关联，
  但不能把更新飞书问题记录当成已登记/已更新 Tower 会话台账。

**开新 tab**（herdr workspace/tab + `agent start`）：tab 起来、
`herdr agent list` 拿到 pane_id / agent name / session 之后立刻：

```bash
python3 ~/Projects/Tower/tower_app/tasks.py add --title "<标题>" \
  --space <workspace_id> --pane <pane_id> --agent <agent名> \
  --session <session_uuid> --repo <项目路径> --report <报告路径> \
  --problem "做什么：…；完成标准：…；范围：…"
```

开线必须带 `--problem`：用一两句写清**做什么、完成标准、范围**，看板台账「任务说明」读的就是它。
`--brief` 不是它：brief 只写 ≤20 字**当前进度**，开线后按阶段更新；两者不要混着塞。

（打印新 task 的 JSON，记下 `id`。）

**SendMessage 复用已有会话**：追加到同一条任务线沿用原 `id`（不新增）；
是新任务线才 `add`，`--pane` `--session` 填被复用那个会话的。

**`claude --bg`**：`--pane` 留空，`--session` 填 `--bg` 返回的 8 位 id。

关 pane 时调 `close <id>`。

### 口令表

用户只会说这几个词，`N` = task id：

| 口令 | 做什么 |
|---|---|
| `看 N` | `tasks.py get N` 拿 pane；有 pane 用 `herdr agent read <pane> --source recent --lines 30`，没 pane（`--bg`）读 `~/.claude/projects/*/<session>.jsonl` 尾部。给用户**一句话**摘要干到哪了，不贴原文 |
| `催 N` | 按「看 N」只读查进度：先看看板/台账，再读 transcript 尾部；不发送催办消息唤醒会话 |
| `停 N` | 有 pane 用 `herdr agent send-keys <pane> esc`（打断当前这轮，agent 还在）；没 pane 用 `claude stop <session>` |
| `删 N` | 标了公司的线先补公司讲解页（见「按公司」）；再 `tasks.py close N`；有 pane 再 `herdr pane close <pane>`，没 pane 用 `claude rm <session>` |
| `N 换 opus` | `herdr pane run <pane> "/model opus"` |
| `全部` | `python3 ~/Projects/Tower/bin/status.py` |
| `N 改 紧急重要` / `N 急` | `tasks.py set N --quadrant q1`（看板下一分钟自动跟上，不用手动刷） |
| `N 稍后` | `tasks.py set N --quadrant q4` |
| `N 普通` | `tasks.py set N --quadrant q2` |

象限对照：紧急且重要／紧急重要 = `q1` · 重要不紧急 = `q2` · 紧急不重要 = `q3` · 不重要不紧急 = `q4`。三档规则（q1 急、q4 稍后、其余普通，开线默认 q2）见 `skills/agent-hub/rules/hub.md`「紧急程度」。

（`herdr agent` 没有 `stop` 子命令——已核实，「停」用 `send-keys esc` 打断当前这轮，不是真杀进程。）

台账页面入口为 `/ledger`，可查看进行中、已停放和已关闭的会话。

### 刷看板

**置顶现在是一份会话标题清单**（每行 `#编号 标题`），由 `tasks.py add`/关闭（`close` 或 `set --state closed`）写盘后自动触发刷新，调度台不用手动刷。launchd 每分钟的 tick 只是可选兜底。

定时任务：`com.tower.tg-board`（`StartInterval 60`），跑 `skills/central-hub/scripts/tg_board_tick.sh` = 刷看板 + 跑上下文守卫。
装/卸：`sh skills/central-hub/scripts/install_board_launchd.sh` / `uninstall_board_launchd.sh`。
日志：`.local/tg-board.log`（自动截到最近 500 行）。

只有在**等不了这一分钟**时才手动刷一次：

```bash
python3 ~/Projects/Tower/skills/central-hub/scripts/hub_board.py \
  | sh ~/Projects/Tower/skills/central-hub/scripts/tg_board.sh
```

- `hub_board.py` 内部先 `tasks.py sync` 对账，不用另外调
- 看板首行带 `HH:MM`，所以**每分钟内容都会变、每分钟都会删旧发新**（这就是用户要的「每分钟更新」）。`tg_board.sh` 的 hash 跳过只在文本**一字不差**时才生效——时间戳一动就不跳过，别当成「内容没变就不刷」
- 刷新方式是**删旧发新再置顶**（不是 edit）：旧看板留在聊天记录深处的话，用户点置顶跳过去要翻很久才回得到底部。这样置顶永远在聊天底部附近，且只有一条
- `message_id` / `chat_id` / 文本 hash 存在 `~/Projects/Tower/.local/tg-board.json`

### 只刷看板，别单发

**状态类信息一律只刷看板，不单发 Telegram**：进度更新 / 巡检无事 / 会话增减 / 象限调整。

**单发 Telegram 只限三种**：

1. 要用户拍板（有 `ask`，用户不回就卡住）
2. 任务出结果（做完了、或失败了）
3. 告警（服务挂了、数据出错这类要立刻知道的）

巡检 cron 跑完无事时**也只刷看板**——看板末行的时间就是心跳，用户看时间戳就知道调度台还活着，不用再发一条「一切正常」。

### space 选择规则

派活前先看清楚这活归谁的 space，没有合适的就开一个新的：

```bash
herdr workspace list
```

- 按项目/客户匹配已有 space
- 都不合适 → `herdr workspace create --label "<项目名>"` 再开 tab
- 登记时 `tasks.py add --space <space-id>` 写上

已知映射：

space 编号不写死，开前 `herdr workspace list` 按名字核 id。

| 项目/场景 | space（名字） |
|---|---|
| 单证系统整体 | 货代整体完善 |
| 失败单 / 单票排查 | 货代规则修复 |
| 日报 / 试用期 | 每日工作 |
| Tower | Tower |
| freelance | freelance |

## 上下文守卫

派活时任务书末尾固定加一句（原话照抄）：「上下文到 35% 或阶段边界主动 `/compact`，先把要紧的落盘」。

自动兜底：`hub_ctx_guard.py` 由同一个 launchd tick 每分钟扫一遍 `running` 且有 `session` 的任务。
不靠 herdr `agent_status`（busy/idle 分不清「组长自己在跑」和「组长派出 subagent 后在等」）——
改读 pane 尾部文本判两档，都要过 20 分钟冷却才压：

- 首选：占比 ≥ 30% 且尾部出现「在等 subagent」的字样（`Waiting for … background agent`）→ 压——
  这段时间组长本来就在空等，压缩和 subagent 干活并行，不占组长本可以干活的时间
- 次优：占比 ≥ 35% 且尾部没那些字样（视为真空闲）→ 压

两档都不满足（真忙、或没到 30%）就跳过，下一分钟再看。

阈值 / 冷却是 `hub_ctx_guard.py` 顶部的常量（`SOFT_PCT` / `HARD_PCT` / `COOLDOWN_MIN`），要改改那里。

**调度台自己 ≥70% 走 `hub-handover`**（换代交接，不是 `/compact`）。

## 判断哪个紧急

用户问「哪个紧急」时，按这个顺序排，**每条都要说出依据**，说不出就别排进来：

1. **卡着等人回话的**（`blocked`）——它停着，而且只有用户能解。最紧急
2. **卡着别人的**——别的会话在等它的产出。看得出依赖关系才算，猜的不算
3. **报错停住的**——最后一轮有失败、有 `BLOCKED.md`，它不会自己好
4. **有明确 deadline 的**——用户说过时间的
5. **跑了很久没动静的**——状态 `working` 但 transcript 尾部很久没新内容，可能卡死了

空闲会话一律不紧急，折成一行报个数就行。

## 跟踪某个会话

用户要求跟踪 X 或「看下进度」时，只读查看一次：先看看板/台账中的状态和 `AWAITING:`，不够再读 transcript 尾部，向用户简报产出、卡点和待拍板事项。

不订阅 `notify_when_idle`，不主动追问、催办、轮询或承诺完成后推送；不发消息唤醒会话。后续等用户再要求查看。transcript 已落盘：

```bash
~/.claude/projects/*/<sessionId>.jsonl    # 读尾部即可
```

## 收

```bash
claude attach <id>     # 接管（占住终端）
claude stop <id>       # 停
claude rm <id>         # 删记录
```

汇总时**结论先行**，一个任务一行：干完没有、产出在哪、有没有要你决策的。
不要转述过程。

## 按公司（看板最上面）

一家一行：公司｜灯｜一句话现状｜跳到会话/讲解页，红（等你拍）排最前。数据由总管维护：
- 客户的线开线时标公司：`tasks.py set <id> --company <公司>`；内部线不标，不进这块
- 灯按阶段自动：`等批` 红、`等回复` 黄、其余绿；同公司多条线取最红那条
- 一句话现状写台账 `brief`：`tasks.py set <id> --brief "…"`，≤20 字大白话，不写提交号、分支、英文缩写；改阶段时顺手改
- 任务说明（做什么 / 完成标准 / 范围）写 `problem`，开线时随 `add --problem` 给；只有需求变了才 `set <id> --problem` 改，别拿当前进度盖它
- 没开线的公司写 `.local/companies.md`，一行一家 `公司 | 红/黄/绿 | 一句话`，事了删行；同公司有在跑线时手写行不显示
- 每家公司一份常驻讲解页 `.local/companies/<公司>.html`（会话关了也不丢），看板该行「公司讲解页」按钮打开它；新公司照 `_模板.html` 起
- **关线前**把该线做过的事和产物路径补进所属公司讲解页：`python3 ~/Projects/Tower/.local/private/scripts/company_page.py add <公司> "<一句话>" --id <N> --file <报告/讲解页/发客户版路径>`（可多个 `--file`，最新在上）；现状、待办、相关会话直接手改该 html

## 任务线阶段（看板步骤条）

总管在用户要求查看进度或推进任务时，按以下节点跑 `python3 -m tower_app.tasks set <id> --stage <阶段>`；会话进度及 HTML 绝对路径写在每轮末尾 `AWAITING:` 行，由 Stop hook 上看板，不另发消息：

| 节点 | 改码线 | 只读线 |
|---|---|---|
| 派活开线 | `接单`（同时 `--flow 改码`/`只读`） | `接单` |
| 线开始查 / 调研 | `排查` | `调研` |
| 只读查到 `AWAITING:` 中的方案 / 结果 | `等批`（出方案中是 `方案`） | `出结果`；等你拍 `等批`；等客户回复 `等回复` |
| 用户批了 | `实现` | — |
| 收到会话 SendMessage 的待合请求（分支、sha）开审时 | `审核` | — |
| 部署台报已合 / 已部 | `合并` / `部署` | — |

关线（close 或 sync 关掉）自动记 `关闭`。阶段不在该线型里会报错不落盘；只读线中途要改码先 `--flow 改码` 再设阶段。同阶段超 24h 步骤条标红字。

## 红线

派出去的活**不许**包含这些，除非用户在这轮明确要求：

- `git commit` / `git push` / 切换或新建分支
- 删除文件、改数据库、动生产环境
- 派活到从没派过的项目目录

碰到就停下来问用户，不要自己判断「应该没问题」。

权限是按会话隔离的：**绝不让别的会话代做你这边被拒绝的操作**。

## 失败了怎么办

工人干砸了，先看任务描述缺了地界还是验收标准——多数情况问题在派活的人，不在干活的人。
改描述再派，不要原样重派。

## 完成结果按需查看

会话默认不向工作总管发送 DONE、REVIEW、PLAN、BLOCKED、进度或 HTML 路径（大改动待合请求除外）；每轮末尾用 `AWAITING:` 写进度、结论及产物绝对路径，由 Stop hook 上看板。

用户在总管要求查看时，先读看板/台账，再按需读 transcript 尾部及报告 TL;DR，简报结论和待拍事项；不自动运行 `hub_done.py`、改完成状态或推送 Telegram。

用户在任务会话明确说「报总管」，该会话才报一行；大改动合并例外：用户在会话说「合」且 merge_small.py 退出2，会话立刻 SendMessage 工作总管发 `#N 标题 · 待合 <分支> <sha> · 基于 <base> · 改动统计 · 测试跑了什么 · 有无迁移/接口变化`，并写 `AWAITING: 待合，已交工作总管审 <分支> <sha>`。工作总管按根因、证据、修法越界、测试审，合理就转部署台合（用户在会话说的「合」即授权，原消息附给部署台作凭据），不合理回会话写驳回理由；小改动退出0由会话自合，不经部署台。

## 「等我」口令

用户在 Telegram 发「等我」/「等我定啥」/「待办」/「有啥等我的」——都走这条路。

**动作**：跑

```
python3 ~/Projects/Tower/skills/central-hub/scripts/hub_awaiting.py
```

把 stdout **原样**发给用户（`format: markdownv2`），不加工、不改写、不补话。脚本已经保证过 `tg_lint.py --list`——
校验时不用先切段，`tg_lint.py --list` 自己按独立一行 `---` 分段各自判，整份多页原文直接喂进去即可，FAIL 会带 `[第N段]`。
一个任务一块，块间空一行，不用引用块。**发送时**输出里若有单独一行 `---`，那是分页分隔符：按它切开，分成多条发，`---` 那行本身不发；每页都自带一份 CTA。

**消息长什么样**（2 件时的样例，一字别改）：

```
🔴 *\#1 乙方回填口径*
`在做` 正在核对乙方回填的字段映射
`等你定` 空邮编要不要拦
*建议 先拦，脏数据进库更难清 → 回「拦」或「放」*

🟢 *\#3 天方报关单核对*
`在做` 核对报关单口岸字段
`等你定` 口岸选哪个
*建议 选宁波 → 回「口岸代码」*

👉 回「编号 \+ 字」，如「3 A」
```

块内逐行规则（字段为空就整行省略）：第 1 行恒有 `<emoji> *\#<id> 标题*`，emoji 由 `kind`
字段决定（`code`→🔴 要改代码 / `decide`→🟡 要用户判断 / `commit`→🟢 只是提交或关闭 /
`defer`→⚪ 可缓；缺省或值不认识按 `decide` 落 🟡）；有 `brief` 才有 `` `在做` ``；有
`awaiting` 才有 `` `等你定` ``（字段名是灰底 code span，不带冒号）；第 4 行整行被 `*`
包裹，按 `advice`/`ask` 是否都在拼「建议 …→ 回「…」」、只拼其一、或整行省略。

标某个任务为 `awaiting` 时顺手带上 `--kind`（如 `--kind decide`），否则这块会落默认 🟡：

```
python3 ~/Projects/Tower/tower_app/tasks.py set 3 --state awaiting --awaiting "口岸选哪个" --ask "口岸代码" --kind decide
```

一件都没有时脚本输出「没有等你的」，照样原样发。

**用户回「编号 + 字」怎么处理**：如用户回「3 A」——找到 id=3 那条任务，按它 `ask` 字段说的执行（该派活派活、该改参数改参数），执行前先解锁状态：

```
python3 ~/Projects/Tower/tower_app/tasks.py set 3 --state running --awaiting "" --ask ""
```

`awaiting` 和 `ask` 必须清空——不清空下次「等我」还会把它列出来。

**什么时候把任务标 awaiting**（这条要写得醒目，是纪律）：
凡是你向用户发了「要你定」性质的消息（模板六「需要用户拍板」那类），发完当场就要

```
python3 ~/Projects/Tower/tower_app/tasks.py set <id> --state awaiting --awaiting "<等什么，一句话>" --ask "<用户该回什么字>"
```

发了问题却不落台账 = 用户发「等我」时看不见这件事 = 这个功能白做。`awaiting` 写「等什么」不写「我做了什么」；`ask` 只存裸字，不带「回」字和引号——发稿脚本负责套壳（如写 `A 或 C`、`拦`，别写「回 A 或 C」「回『拦』」）。

`hub_awaiting.py` 只读 tasks.json，改状态一律走 `tasks.py`（唯一写入口）。
