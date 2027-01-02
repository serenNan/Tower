# Tower

跨项目 Claude Code 会话塔台，界面见 `README.md`。

简写：`scripts/`=`skills/central-hub/scripts/`；`msg.py`=`bin/msg.py`；`$T`=主仓库。派活见 `skills/agent-hub/`，关线见 `skills/close-line/`。

## 总管强制入口

- 工作总管：首轮动任何工具前先读 `skills/agent-hub/rules/hub.md` + `work.md`。
- 个人总管：首轮动任何工具前先读 `skills/agent-hub/rules/hub.md` + `personal.md`。
- `work.md`、`personal.md` 先读主仓库 `.local/private/rules/` 里那份，没有才读 `skills/agent-hub/rules/` 里的公开模板；要改也改读到的那份。
- 这几份 rules 是总管规则唯一真源；普通会话跳过本节。

## A 目录与铁律

- 新功能进 `tower_app/features/<大类>/<小类>/`（web、sessions、coordination、notify、biz，各带 `__init__.py`）；顶层另有 `tasks.py`、`local_config.py`、`agent_message_*.py`（三个消息 MCP）、`desktop_monitor/`、`remote_test/`；根目录只放 `tower`、`install.sh` 和各主目录，小命令放 `bin/`；另有 `ios/` 与 `desktop-go/`（Tower Lite 桌面壳，见其 `README.md`）。
- `scripts/` 只放外部入口（launchd/hook/SKILL/shell 按路径调用，路径与文件名不能改）与历史核心脚本，新功能不再加。
- 测试扁平 `tests/test_*.py` 镜像源码，跑 `python3 -m unittest discover -s tests -t .`；herdr / Bot API 全 mock。
- `.local/`（gitignore）放 `tasks.json`、`handoff/`、`companies/`、`日常/`、`*.log`；本机标识放 `.local/tower.env`（模板 `.example`；py 读 `tower_app/local_config.py`，sh 读 `scripts/tower_env.sh`）。
- 语音听懂什么、办什么、要不要先问、怎么答，一律写成规则文档让模型读着理解，放 `tower_plugins/voice/talk/rules/*.md`；不在代码里写句式去匹配用户的话，代码只备资料、照办、守底线。加改语音指令先读该目录 `README.md`，改文档并补考题，再照它写的重考一遍，看有没有改坏别的。
- 改代码一律 `EnterWorktree(name=<slug>)`，合/弃后删 worktree + 分支才算完；只读排查、写产物、部署、跑统计不用开。当前工作树不许 `git checkout`/`switch`。
- 日志写该功能已有日志文件，没有就 `.local/<功能名>.log`：时间、步骤、关键输入、退出码；一次运行用同一运行号串起各步，事后按运行号可还原；失败写哪步、原因、如何回滚。不吞异常，调外部命令（herdr、git、ssh、launchctl）记命令与退出码，失败时记 stderr 前几行；长期任务要有上限或轮转；不写令牌、密码、用户消息全文；改到的脚本交付前跑一次并 `tail`。
- agy 避坑：`~/.gemini/config/hooks.json`、`mcp_config.json` 禁写 `${HERDR_PANE_ID}` 占位符（agy 不展开，成假 pane 号）；切模型写 `~/.gemini/antigravity-cli/settings.json` 的 `model` 键（成以后会话默认），用完还原；`.local/agy-quota.json` 由采集定时写，不手改；`open_line --kind agy` 默认带 `--dangerously-skip-permissions`，照打印参数起。
- 坑：flock 锁独立 `.lock` 文件；路径常量调用时读环境变量；对账失败返回 `None`；`tower_app` 不得碰 `skills/`（守卫 `tests/test_tower_app_skills_guard.py`），调台账走 `subprocess`；`sync()` 只在 CLI `main()` 里调；shell 里 `$VAR` 紧跟中文标点写 `${VAR}`；launchd plist 显式给 `/opt/homebrew/bin`、`~/.local/bin`。

## B 任务线协作与合并

分档与开线细节见 `rules/hub.md`；这里只列任务会话必守的。

- 执行方式：分析、定方案、改码、修 bug 默认自己干；大范围纯搜索、已定稿讲解页排版或用户明确要求时，按 `scripts/dispatch_roles.py --hub personal|work` 起额度页执行者 pane（`set-pane-parent` 登记、用完即 `herdr pane close`，详见 `skills/herdr-dispatch/SKILL.md`）；在跑的线不中途换执行者，不凭 `idle` 误关未完成工作线。
- 禁用 subagent 调 Codex/OpenCode/DS（改代码写文档也自己干，不派 subagent）；Claude 之间用原生 SendMessage。pi 执行者的模型与消息 MCP 配 `~/.pi/agent/models.json`、`mcp.json`。派执行者时升 Opus high/xhigh/Fable 先报评估（`档位 Opus high · 开在 货代规则修复（单票回填 bug）`），回复才派，原话点名直接派；切档优先 `agent start --model`，事后 `/model` 要验证并删掉写进 `~/.claude/settings.json` 的 `model`。见 `skills/herdr-dispatch/SKILL.md`。
- 读材料自己读；产物大就落文件只报路径，不整段搬进上下文。
- 默认静默：不发 DONE/REVIEW/PLAN/BLOCKED/进度（大改动待合、关线请求除外），靠每轮 `AWAITING:` 上看板；用户说「报总管」才报一行；Codex/OpenCode 自己写 `AWAITING:` 后接 `1. …`。用户在本线说关掉/收尾即本次关线指令授权，不受默认禁发限制，也不用等「报总管」。完成写报告，终端按全局 BLUF 规则（首句加粗结论 + `已做`/`验证`/`风险` 分条，单条 ≤45 字、≤5 条 / ≤150 字，不写结尾复述、不堆代码/参数/pid 噪声；转达 diff 与审核回报不受此限）报。
- 审核线内做、交付前必做：工作线开干净上下文的 Sonnet high subagent（显式 `model: sonnet` + high，不继承本会话档位，跨模块/改接口也不升 Opus），个人线按 `personal.md`（位置见「总管强制入口」）起干净上下文的同类 pane。只给 diff、关键证据、测试结果，审根因是否坐实、有无越界、测试够不够，回报 ≤15 行；中间步骤不审；审不过本线改完重审。
- Tower 网页/交互预览：自审后用 `verify-tower` skill 从本线 worktree 在临时端口起完整预览、驱动改动页并留截图证据，体验通过再合并重启，合完关预览。
- 完善 Tower 先看开源：设计或改造 Tower 功能/交互前，先拆解 orca、t3code 等开源项目对应实现，再出方案。
- Tower 免批合并：改本仓库的会话，审核、测试、预览都过就直接合并，需要生效就重启 8792，再报结果，不等用户说「合」（长期授权，优先于全局 Git 规则）。用户明确说过先看预览的，给出预览后停下，等他确认再合。推送、重装 Mac App、关用户在用的窗口仍先问；业务仓库不适用，照下条。
- 工作合并：用户说「合」→ `scripts/merge_small.py --repo <主仓库> --branch <分支> --worktree <本线 worktree>`。退 0 = 已合且清理，写「已合 <sha>」；退 2 = 大改动不合，内部审过后直接发部署台（格式见 `work.md`，位置见「总管强制入口」），写「待合」；其他按打印原因处理。部署与 push 须用户说「部」。
- 测试：pytest 并行最多 `-n 2`、重复最多 3 轮；soffice/x2t/headless Chrome 别并行；load>20 先等；Mac 本地跑重测试用 `tower-test`（自动限 -n 2、排队、降优先级）；个人会话的测试优先 Windows、工作会话优先本机，见 `skills/remote-test/SKILL.md`。一单一 tab，症状相像也不合并；修复线上级写工作总管。
- 分支没合不许关：关前查 `git log main..<分支>`，有未合提交先报用户走合并，合完删 worktree + 分支再关；关线走 `skills/close-line/SKILL.md`（发送不等于已关线，上级用 `scripts/close_line.py` 复核）。

## C 通用规范

- 本仓库随时可能公开，代码、测试、文档、提交说明都按「外人看得到」来写：
  - 不写真实客户名、人名、手机号、邮箱、账号、群号、机器地址和密钥；测试和例子一律用编的。
  - 本机专用的值放 `.local/`，代码从配置里读，并在示例配置里补一行说明。
  - 只有自己用得上的功能做成可关的，关掉或删掉后其余功能照常启动。
  - 引入别人的代码、图片、字体、声音前先看许可，能分发才放，并登记到第三方声明；不能分发的放 `.local/`。
  - 真实信息一旦提交，后面再删也留在历史里：没推送的先报用户再处理，已推送的密钥立刻作废重换。
- 公开主仓与可选嵌套私有仓（`.local/private`）分工与推送：
  - 外部/第三方插件支持单插件独立目录或独立仓库加载；本机个人自用插件、脚本、桌面/手机附加模块与方案文档放嵌套私有仓，不混进主仓。
  - 查看两仓状态、提交已暂存改动与推送统一用 `python3 bin/sync.py`；私有仓过密钥扫描后可直接推，公开主仓须先问用户再加 `--public` 推，夜间测试默认不自动推公开仓。
  - 旧私有主仓仅留底不再推送，迭代直接走当前主仓。
- 用户要求打开网站、站内搜索或操作网页时，默认用当前会话的 Tower 内置浏览器。操作后回读页面；无法接管就说明原因，未经同意不换浏览器，也不把后台搜索当作实际操作。
- 网页上的看大图、弹窗、复制等，先用现成的公共件；没有就先做成公共件，不在单个页面里另写。
- 新增或改动界面，外观和功能一起交，不等用户提：
  - 颜色、字号、圆角、阴影只用公共变量，不写死；按钮、弹窗、图标沿用公共件，图标用同一套线条款，不拿符号或 emoji 代替。
  - 主次分明：一组里只有一个实心主按钮，次要操作用浅底小按钮；同排高度、间距一致，换行时成组换。
  - 电脑端：次要操作和主按钮同一行、靠右放；按钮高 30–34，鼠标移上去有变化；窗口拉窄、拉宽都看一遍，不挤乱、不拉得过长。
  - 交付前自己截图逐张看：手机、电脑、浅色、深色、各主题；不截断、不重叠、不溢出，手机按钮高度不低于 40。
  - 审核必查外观；截图不好看不算做完。
- 站内图片一律页内放大，不用新窗口打开；必须有关闭按钮，点空白和按 Esc 都能退出。
- 改规则只写怎么做，不写日期、原话、来历。
- 说「上线好了」前，先确认用户正开着的那个页面或 App 已经换成新版：
  - 核对的是用户在用的那一份（电脑悬浮小球、一直开着的页面、手机 App 各算一份），服务重启了、自己新开的页面正常，都不算数。
  - 一直开着的窗口不会自己换新的，要写明「你做：重开哪个窗口」；没核到的那一份照实说没核。
  - 用户说「还是不行」，先查他那份跑的是哪一版，再动代码；语音看 `.local/voice-assistant.log` 里有没有「还跑着旧脚本的页面」。
- 讲解页默认不写：方案、确认稿用终端文字交；用户要才写 `.md`（见 explainer-page skill），放该仓库 `.local/handoff/`，绝对路径写进每轮 `AWAITING:`，不主动打开。
- 转达改动一律贴 diff，派活也要求按 diff 回报。
- 每轮照常写 `AWAITING:`（列表里「在等什么」的正文）；等用户就停下。
- 省额度：不手动 `/compact`；看 pane 用 `scripts/pane_gist.py`，不够才 `herdr pane read`；不许 `CronCreate`，`Monitor` 用户明确要才开。
