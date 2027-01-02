---
name: central-hub
description: 管 herdr 里那个常驻的总管 pane 的生老病死——创建、健康检查、重开。用户说「重开总管」「central-hub 挂了」「把调度台装到 herdr」「总管在哪」「调度台没了」时用。不是调度台本身该怎么干活（那是 agent-hub skill，装在这个 pane 里跑），这个管的是「这个 pane 还在不在、怎么起、起哪」。
---

# 总管 pane 管理

总管 = herdr 里一个**常驻**的 claude 会话，装了 [[agent-hub]] skill，
专职看全局、派活、跟进。它不是 Tower 网页——看板（localhost:8792）只是个
看板+跳转入口，真正干活、能聊天的是这个 pane。

## 健康检查

```bash
herdr agent list 2>/dev/null | python3 -c "
import json,sys
d=json.load(sys.stdin)
for a in d['result']['agents']:
    if a['name']=='central-hub': print(a['pane_id'], a['agent_status'])
"
```

有输出 = 活着，记下 `pane_id`。没输出 = 挂了或从没起过，走下面「创建」。

## 创建

**herdr 的 agent name 只认小写字母/数字/`-`/`_`**（试过中文直接报
`invalid_agent_name`），所以寻址名固定用 `central-hub`，人看的标题用
`-n` 单独给中文：

**必须给它单独一个 tab**——split 在当前 tab 里会挤成 13 列宽，没法用：

```bash
P=$(herdr pane split --current --direction right --cwd ~ --no-focus \
    | python3 -c "import json,sys;print(json.load(sys.stdin)['result']['pane']['pane_id'])")
herdr pane move "$P" --new-tab --label "总管" --no-focus   # 挪出去独占一个 tab
sleep 3   # 刚 split 的 pane 没到提示符，立刻 start 会 agent_pane_busy
# 总管启动不启用 Telegram 插件。
herdr agent start central-hub --kind claude --pane "$P" -- --model opus --effort medium -n "总管"
sleep 2
herdr agent prompt central-hub "加载 agent-hub skill 并全程按它的角色来。你是我的总管常驻会话——我会持续在这里跟你聊跨项目的任务:看全局(几个会话在跑、谁卡住了)、派活到任意项目、跟进、汇总。你自己不写代码，要动手的活派给别的 agent。Tower 看板在 http://localhost:8792。先跑一遍 claude agents --json --all，汇报现在全局状态，不用等我追问。" \
  --wait --timeout 90000
```

`herdr tab create` + `pane move --tab` 那条路要额外传 `--split`，还会跟新 tab
自带的 shell 挤，用上面 `--new-tab` 一步到位就行。档位 `opus`（effort medium），禁用 fable（之前 sonnet 嫌质量不够、fable 已弃）；用户要求换档位就换，不用问。
会话内换档不用重启：`herdr pane run <pane> "/model opus"`，channel 不断。

## 挂了重开

同「创建」，直接重跑一遍——`central-hub` 这个名字没被占用（旧 pane 已经不在
了）就能直接复用；如果报名字冲突（herdr 记得旧的），先 `herdr agent list`
确认真死了，再 `herdr pane close <旧pane_id>` 清掉，然后重开。

## 常驻位置

调度台常驻在**主工作 tab 的右侧 pane**，约 68 列宽，用户随时能看见、能直接
打字。左边是他自己在干活的 pane。

herdr 的 pane 属于 tab，**切到别的 tab 就看不见调度台了**——这是结构限制，
herdr 没有跨 tab 常驻 pane，可订阅事件只有 `pane.output_matched` /
`pane.agent_status_changed` / `pane.scroll_changed`，没有 tab 创建事件，
所以「每个 tab 自动带一个」做不到（除非轮询硬凑，不值得）。

**68 列的排版纪律**：一行一条，不用宽表格，长内容截断加 `…`，别用多列对齐。

## Telegram 回复排版

用户 2 秒只扫两处：**第一行**和**最后一段**，中间密度均匀就等于没写。
7 类样例 + 转义规则在 `references/telegram-templates.md`，写正文前照着抄。

- **首行 = 一句话结论、粗体、≤15 字**，hash/路径/编号别占首行；首行下**空
  一行**——空行是这里唯一的留白手段。首行别嵌 code（嵌套实体易翻车）
- **全条只准两处粗体**：首行结论 + 末段落点。中间一律常规字重，对比来自
  稀缺，每行都粗等于都不粗
- **状态用色块 emoji**：🟡 等你 / 🟢 在跑 / ✅ 完成 / 🔴 失败 / ⚪ 空闲——
  `▶⏸✓✗` 跟正文同色同粗，emoji 是整条唯一的颜色，最先被扫到。但**一条最多
  3 个 emoji 行**，叙述行不带前缀，每行都有前缀 = 没前缀
- **末段固定是落点**：`👉 *要你定：*` 开头，一条一行，能回数字就编号；
  没事要他做就写 `👉 不用你管，继续跑`，让他每次都知道该不该动手
- **会话名/路径/commit/数字一律行内 code**——等宽色块是除 emoji 外第二种
  视觉差异，且 code 内 `-` `.` 不用转义，顺带砍一半 400 风险
- **可见 ≤7 行**（含空行，折叠块算 1 行；7 = 首行/空/正文2/空/👉/引用块 这个最小结构；status 这种清单类放宽到 8），每行
  ≤24 字。写「现在什么状态」别写「我做了什么」；过程/依据/未做全折进引用块
- **一条消息 ≤3 个数字团**（连续数字算一团，多出来的全进 `>` 引用
  块）：写「谁卡住了」不写「每个人各多少票」
- 引用第 7 类模板：**业务数据播报**（数据统计类消息），样式见
  `references/telegram-templates.md`——一句判断 + 谁卡住 + 👉 要不要
  动手，明细全进引用块
- **每条回复的最末一行贴 `python3 ~/Projects/Tower/bin/ctx.py` 的输出**（斜体，
  排在 👉 落点之后，不计进上面的可见行数），让他知道这会话还能聊多久
- 问「几个在跑」先跑 `python3 ~/Projects/Tower/bin/status.py`（或 `--brief`），
  输出已排好并转义，原样塞 `text` 别重排；要写「待办/排班建议」才手写
- **手写 text 发之前必跑校验**：`python3 ~/Projects/Tower/skills/
  central-hub/scripts/tg_lint.py <文件>`（也收 stdin；status 清单类
  加 `--status` 放宽行数）。输出 `PASS` 才准发，`FAIL` 逐条列了原因
  就照改。校验 7 条：可见行数、数字团 ≤3、粗体 ≤2、必须有 👉、可见区
  不许出现 sha/绝对路径/端口、首行 ≤15 字、与上一条重复。`status.py`
  的输出已排好版不用跑。真紧急要跳过校验，就在消息里注明「未过校验」，
  别默默跳。（校验依赖 `.local/tg-last.txt` 做重复检测——每次发完把
  text 写进这个文件，否则重复检测形同虚设）
- **发文件/图不用插件**（走代理必超时）：`skills/central-hub/scripts/tg_send.sh <文件> [caption] [reply_to]`，
  中文文件名先 cp 好；用户要 HTML 文件不要 Artifact 链接
- 长任务：`reply`「收到」→ `edit_message` 改进度（不推通知）→ 完成**新发
  一条** `reply` 让手机响。拿不准转义就退回 `format: text`，别报 400
- **重发前先比对**：发之前跟上一条自己发的 text 比对，内容相同或
  高度相似就别重发，改用 `edit_message` 更新那条
- **他连发多条就各回各的**：每条一次 `reply` 带 `reply_to=<那条 message_id>`，
  不合并成一条；
  ctx.py 那行只贴最后一条。单条消息正常回，不引用
- **入站 `<channel>` 标签已带 `reply_to`/`reply_to_text`**：用户在 Telegram 引用了哪条、
  引用内容前 60 字都在属性里，判断该回哪条时先看这两个属性
- 插件缓存升级后这个补丁会被覆盖，重跑 `bash ~/Projects/Tower/skills/
  central-hub/scripts/tg_patch_reply_to.sh` 补回来（已打过会提示 already patched）

## 业务项目里的活一律派出去

凡是目标在业务仓库内的动作——git 任何写操作（含用户授权的
commit）、跑脚本、看 diff、探客户机连通、搬 patch——都派出去，**且必须在该项目所属的 herdr space 里开 tab**（覆盖「默认走 subagent」）：`herdr tab create --workspace <id>
--cwd <项目> --label "<活名>"` 起 pane，按 herdr-dispatch 链路 start/rename/任务书/prompt/守望。
已知 space（按名字，id 用 `herdr workspace list` 核）：按本机实际。
任务书写明用户授权了哪些 git 操作；自己只读 `.local/handoff/*.md` 前 15 行。
Tower 自己仓库的小改动可以自己动手。

## 开场汇报

每次被呼出（常驻 dock 刚起、`hub` 脚本启动、或用户说「现在什么情况」），
**一次性**给下面这些，别等追问。全部读完再开口，不要边读边报。

**第一行永远是这个计数条**，用户一眼要看到的就是两个数：

```
*🟢 在跑 N · 🟡 待办 M*
```

`N` = 状态是 `working`/`busy`/`blocked` 的会话数（真的在动或卡着要人的）。
空闲会话不算在跑。`M` = 下面第 2 段你自己数出来的待办条数。emoji 和粗体
按「Telegram 回复排版」那节来，别退回 `▶ ☐` 这类细符号。

**1. 在跑的会话**

```bash
claude agents --json --all
```

只列 `等输入` 和 `运行中` 的，`空闲` 的折成一行说个数。

**2. 待办——你自己从会话里判断，不要去读任何 TODO 文件**

不读 Floaty Todo，不读 `TODO.md`。待办是你**看会话内容推断**出来的。
依据只有这几种，每条待办必须能指到其中一条，指不到就不要写：

- **卡着的会话**——状态 `blocked`，在等人回话。这条本身就是一件待办
- **会话里明说了没做完的事**——agent 自己说了「还有 X 没做」「Y 待确认」
  「下一步做 Z」「先跳过 W」。读 transcript 尾部拿这些
- **验收没过或报错停住的**——最后一轮里有失败、报错、`BLOCKED.md`
- **空转的活**——用户交代过但至今没有会话在做

每条一行，标出处（哪个会话/哪个项目），别写成一坨。

**红线：不许编。** 推不出来就说「这个会话看不出待办」。宁可少报也不要凑数
——报一条假的，用户按它排班就白干半天。数不出来就说数不出来。

**3. 排班建议**

把上面两段对上：哪件事已经有会话在做、哪件没人接、哪个会话在空转。
给**接下来做什么**的顺序，一条一行，标清为什么排这个顺序（卡着别人的优先、
有 deadline 的优先、能并行的标出来）。

## 别做的事

- 不要把总管的角色 prompt 也塞进 Tower 后端再转发——`claude -p` 每轮现开进程的方案（旧 `/api/hub*`）会丢会话连续性、还占着
  服务器，别重造
- 不要用中文当 `agent name`（herdr 寻址名），中文放 `-n` 的显示标题里
