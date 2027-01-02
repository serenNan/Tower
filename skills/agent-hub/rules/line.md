# 任务线细则（做到哪步读哪节）

## 派执行者
只在用户明确要求、或大范围纯搜索/已定稿讲解页排版时派。
1. 优先用统一入口同 tab 派生并自动登记父子：`python3 -m tower_app.features.coordination.spawn_child --hub personal|work --role worker|lead --name <slug>-<kind> --cwd <本线 worktree>`（自动按 `dispatch_roles` 选型、强制 `--pane "$HERDR_PANE_ID"` 保证同 tab、自动处理 agy 信任框并调用 `set-pane-parent`，失败自动关 pane）
2. 手动拆屏时**必须显式传 `--pane "$HERDR_PANE_ID"`**（不可省略 `--pane`，否则会拆到当前聚焦的别的 tab 导致 `set-pane-parent` 失败、副栏不显示子会话），再照 `dispatch_roles.py` 起 agent 并 `python3 ~/Projects/Tower/bin/msg.py set-pane-parent <新 pane>`
3. 派活和追问用 `msg.py say <名> "<任务>"`，看进度 `herdr pane read <pane> --source visible`；任务写清改哪、为什么、不许动什么、验收；不许 ssh、碰客户数据、回填
4. 用完立即 `herdr pane close`；不用 `codex exec`、OpenCode，不套 Claude subagent 中转

## 个人线组长模式
开线时若标了「组长」：先只读定根因、出 ≤40 行方案，用户批后派执行者改码，自己只审 diff 和测试、收口合并（≤10 行的小改动可顺手改）。标了「简单活直派」：自己做完，超出预期就停下写 AWAITING 申请升级。

## 交付前审核
- 工作线：干净上下文的 Sonnet high subagent（显式 `model: sonnet`），只给 diff、关键证据、测试结果
- 个人线：另起干净上下文的同类 pane 只读审（优先走 `python3 -m tower_app.features.coordination.spawn_child --hub personal --role lead --name <slug>-rev --cwd <worktree>` 保证同 tab 与副栏可见），不派 subagent
- 都审：根因是否坐实、有无越界、测试够不够；回报 ≤15 行；审不过改完重审，结论写进报告

## 合并（用户说「合」才动；Tower 仓库免批，见 `AGENTS.md`「Tower 免批合并」）
- 工作线：`python3 ~/Projects/Tower/skills/central-hub/scripts/merge_small.py --repo <主仓库> --branch <分支> --worktree <本线 worktree>`
  - 退 0：确认 worktree 和分支已删，AWAITING 写「已合 <sha>」
  - 退 2（大改动）：`SendMessage(to:"部署台")` 一条「#N 标题 · 待合 <分支> <sha> · 基于 <base> · 改动统计 · 测试 · 审核结论 · 有无迁移/接口变化」并附用户原话；AWAITING 写「待合，已交部署台 <分支> <sha>」
  - 其他：按打印原因处理，不盲目重试
- 个人线：自己合。`git log --oneline origin/main..main -- <改动文件>` 查撞车，主树有别人未提交的同文件改动就停下；否则主树 `git cherry-pick <sha>`，`git cherry main <分支>` 无 `+` 行再删 worktree 和分支；需要生效时只用 `restart_mirror.py` 重启 8792
- 只改原生壳或文档且 <15 个文件，可加 `--light-ok`
- 都不推送；部署要用户说「部」，交部署台

## 关线（用户说「关掉」）
按 `~/Projects/Tower/skills/close-line/SKILL.md` 自检通过后，给上级发一次关线请求（Claude 之间用 SendMessage，发给 Codex/DS 用 `msg.py say`），带 id/pane/created、manifest 路径、检查结果和用户原话；不重复盲发，上级复核后才算关。

## 本机测试
- pytest 最多 `-n 2`，重复最多 3 轮串行；soffice/x2t/headless Chrome 不并行；load >20 先等；跑完查残留进程；全量回归交部署台
- 模拟进程被杀用 `os.kill(os.getpid(), 9)`，不用 `os.abort()`（会弹窗）

## 做到这类活时才读
- 讲解页（用户要才写）：文件名和标题写「#会话编号 + 单号 + 会话标题」
- 项目有 `.claude/skills/` 先用；bug/规则修复做完跑 `fix-report`
- 问客户 → ask-client skill；发客户/领导成品 → Tower AGENTS.md「沟通与格式规范」和 `~/Desktop/发客户/分类依据.md`
- 客户资料归档 → `~/Desktop/工作文件/分类依据.md`（账密只进「账号」子目录，不进报告）
- 公司状态变化 → `python3 $T/.local/private/scripts/company_page.py --help`（本机有才用）
- 规则修复讲解页版式 → 该业务仓库 `.local/handoff/fix-html-spec/规范.md`
- 问题单看原件/dump → Tower AGENTS.md「问题单拉日志不用等批」，只读、不在客户机落文件
