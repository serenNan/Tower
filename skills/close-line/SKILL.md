---
name: close-line
description: 用户在 Tower 任务会话说“关掉本会话／关掉／收尾关掉”时，把本线收尾证据自查清楚（worktree/分支/未提交/遗留交接逐项核实），再按归属把关线请求交给上级；真正关 pane 一律由上级用同一检查器 --apply 执行。本 skill 从不自己关线，因为台账 pane 就是当前 pane，自关必然被拒。用于任务收尾自查，不用于普通文件关闭或自动清理空闲 pane。
---

# 会话自查收尾

**本 skill 只做自查和请求，不做关闭。** 关线由上级执行：台账里的 pane 就是当前会话所在的 pane，检查器会以「拒绝自关当前 pane」拦住任何自关尝试，这不是限制而是设计。

自查收尾走 `tower.tasks.close-line/v1` 固定受信协议：本会话只读核实证据并输出请求行，上级用同一检查器 `--apply` 自持原台账锁完成全部关闭步骤。缺失/未知协议阻断，不以 help、用户 JSON 或独立锁替代原子保护，不降级旧 `set`。

自查到「请求行写出、请求按已核归属发出」（或如实报发送失败）即结束。此后本会话不再有任何关闭动作，只等上级复核结果；分支没合、worktree 还在、遗留没交接，都如实写成阻塞，不自己动手抹平。

## 本会话自查

1. 仅用户明确要求关闭本会话才启动自查。实现任务交付不等于关线授权；合并完成后给用户拍关线选项时，按钮写明「立即关线 / 先验收再关」，不用带时序歧义的「验收后关线」。直接读主树 `.local/tasks.json`，核对当前 pane 及 created；不要运行 tasks get/list：迁移后虽不再 _save，仍可能创建锁文件。有代码任务的 repo、worktree、branch、base 和收尾证据都要明确来源，不能由 cwd/标题猜。无代码任务用下面的 no-code 形态，不伪造 Git 字段。
2. 先建**身份专属**临时目录再准备 manifest v1（不要共用固定文件名，多个会话会互相覆盖）：

   ```sh
   base=$(python3 -c 'import tempfile,os;print(os.path.realpath(tempfile.gettempdir()))')  # TMPDIR 没设时退回系统临时根
   d=$(mktemp -d "$base/close-line.<id>.<pane>.<created>.XXXXXX") && echo "$d"
   python3 /绝对路径/Tower/skills/central-hub/scripts/close_line.py K --tower /绝对路径/Tower --manifest "$d/manifest.json" --check
   python3 /绝对路径/Tower/skills/central-hub/scripts/close_line.py K --tower /绝对路径/Tower --manifest "$d/manifest.json" --dry-run
   ```

   目录名里带上 id、pane 和 created，保证身份专属且可回溯。<id>/<pane>/<created> 换成台账里的真实值；created 里的冒号等字符按 shell 安全形式替换（如 `2026-11-12T21-01`）。manifest 里的每个路径都写**解析后的完整绝对路径**（先 `realpath` 再落笔，macOS 上 `/var/...` 要写成 `/private/var/...`），引用证据文件同样给全路径。

   默认是 check。两模式直接读 JSON，并调用固定代码根的纯只读 capabilities；零写入、零外部变更，不开浏览器。脚本在本地导入前禁用字节码写入。非零先完成既有授权内的正常收尾、补齐真实证据再重试；身份/资源归属不明、授权不足或同一验收连续失败 3 次时停止并报具体阻塞，不发请求。保护未提交/未合成果，不自行 commit、合并、安装、部署或删除 worktree/分支；实际 pane 关闭仍只由上级执行。
3. tasks.json 是唯一身份来源，退役个人 Markdown 不读不写，也不再用它映射编号。直接使用台账原生数字或字母 id，绑定 id+pane+created；零/多匹配、目标自身缺字段、pane 重复/复用、旧 closed 请求遇同号新线均拒绝。同号历史残缺项不挡唯一当前身份，不以“unknown”代替已确认不存在。
4. 删除前可用同一 manifest 的基础字段调用 `--snapshot`，只输出 JSON 到 stdout；需要留存时由调用方明确重定向到证据文件。采样不会删除任何资源。记录 tracked/untracked 干净状态及 ignored 文件清单；有未提交就停止。合并/清理必须走原来的授权流程。
5. 删除后再检查：worktree 注册和目录、分支都必须已无。旧 base/tip 要存在，每个提交需在 main 上或补丁等价；cherry-pick 不只看旧 tip 祖先。有快照走严格路径。
   - 旧线无快照的普通兼容路径：manifest 加 `legacy: {tip: 旧分支完整 tip sha, attest: 人工声明}`，并有 `review.by/source`。机械核提交已合 main 与资源已删；删除前干净/ignored 已处理是人工声明，输出标「未机器核」。用户明确授权作废脏工作树时用独立 `legacy.discard`：来源须含授权原话，并逐项记录 worktree、branch（无分支写空）、base/tip 和删除前 tracked/untracked/ignored 相对路径；检查器核资源已删、提交已合 main，输出明确「未机器核实删除前内容」。这不代表删除前干净；授权或清单不完整、资源仍在、提交未合入均阻断。有快照但不合格不回退到 legacy；不补造快照。
   - 共享主树：只有 `review.shared_main` 里本线明确声明（disposition 为未提交/未交接，或 owner=本线且未交接）且仍脏的路径硬阻；声明为已交接的需 source。其他脏文件（含与本线改动同名的）只提示数量、原样保留，不要求认领；`git status` 失败仍阻断。
6. 讲解页归档：发关线请求前，将本线已了结事项（合入 main 且台账写好）在 `.local/handoff/` 对应的讲解页移入 `.local/handoff/_archive/YYYY-MM/`；仍在等回复或待拍的不移。

快照和 manifest 是**人工可核对的记录，不是防篡改或自动合并证明**。人工复核人须核实本线来源、删除前干净状态、ignored 去向、清理操作及本线声明的主树路径；检查器仅机械核验 Git 对象/补丁及当前资源状态。来源文件必须存在且非空，其内容的真实性由复核人负责，无签名系统。旧 Git 对象被回收、squash 或无法逐提交证明时保守阻断。

## 请求给谁

只有共用检查器全部通过才请求。personal 优先个人总管；work 的明确修复来源归工作总管。cat=fix 不能单独证明来源，归属歧义必须提供来源文件。

请求正文用一行，稳定身份与证据路径在同轮说明另附。Codex/OpenCode 的末尾固定保留数字编号：

```text
AWAITING:
1. #N 标题 · 请求关线 · 已核：worktree/分支已删、无未提交、遗留：逐项交接摘要或无 · 用户原话：“关掉本会话”
```

N 用已核展示编号（包括字母），标题用台账原标题。仅免「你」开头，不免 `1. ` 数字编号，无编号续行会被既有 AWAITING parser 丢弃。检查不通过只列阻塞，不输出请求行。检查器保持只读，不代会话发消息；用户本次关线指令已授权，本会话检查通过后主动调用消息工具，无需用户再说报总管。

**check 与 dry-run 全通过后发一次，不只留 AWAITING。** Claude→Claude 用原生 SendMessage；Claude→Codex/DS 用 `python3 ~/Projects/Tower/bin/msg.py say <对方 pane 或 herdr agent 名> "<正文>"`（一条命令直发，不入库、无回执）；Codex/OpenCode/pi 之间仍可用 tower MCP `send_message`（默认直发，无队列，对方离线即丢）。AWAITING 编号行同时保留作看板展示。

- `to`：Claude 直发用对方 herdr pane id 或唯一 agent 名（`herdr agent list` 看）；只有走 MCP 时才用 `list_agents({})` 里的完整 session id 或唯一精确别名。对方离线即丢，直发不排队。
- `text`：一行请求，必须带稳定身份 id/pane/created、**manifest 绝对路径**、检查通过结果（逐项「通过」，机器核与人工声明分别标明）、用户关线原话。不要只发上面的 AWAITING 简写。
- 失败处理：直发命令非 0 才算失败，照实写进 AWAITING 并停在这里；命令成功但对方没回应，看对方终端确认，不重复盲发、不冒充已关线。

发送成功不等于已关线：实际关闭仍只由上级用 `--apply` 执行，本会话不因此关自己。Codex 的 hooks 仅 SessionStart、无 Stop；不改 hooks、不扩采集链，AWAITING 卡片仍由既有会话聊天渲染链显示，不把 parser 验证称为 hook 自动接通。

## 完成后的 pane 处置

本 skill 只自查本会话，不管别人的 pane。执行/审核 pane（Codex、DS 等）由其创建者收尾：

- **创建者核证后关**：关前核目标 pane 号、产物已交付且未被取走、无未提交改动或未合并提交要留；核不上就保留 pane，并在报告里写清剩余动作。
- **状态不盲关**：用 `herdr agent get` 看生命周期状态，`working` 不关；`idle`/`done` 还要再核产物与未提交；`blocked`/`unknown` 不关，先 `herdr agent read <名字> --source recent-unwrapped --lines 120` 看清是审批、提问还是普通等待。`idle`、`done`、`blocked` 都不是可关闭的凭据。
- **Keep / Escape 等退出确认先读再动**：读当前画面与选项，不猜快捷键、不默认 Enter；无法确认含义就保持现状并报告。按键通道（`herdr agent send-keys <名字> esc` / `ctrl+c`）只是把按键写进该 pane，触发什么由目标程序当前画面决定，不等于退出、也不是关闭授权。
- **产物要留就不关**：报告、讲解页、未合分支这类要留的东西，只在报告里写绝对路径，pane 原样保留，不动别人的会话。
- **父子登记不是关闭授权**：`msg.py set-pane-parent` / `set_parent` 只把 pane 挂到看板层级，不产生关闭权限，也不证明该 pane 已完成；反过来 pane 关掉也不代表登记被撤销。
- **不自关、不批量关**：本线不 `/exit` 自己也不 `/exit` 别人，个人线需要重启自己走 restart_mirror.py，合并可加 `merge_small.py --light-ok`（仅原生壳/文档小改，默认不变），手动合并后的清理顺序见 AGENTS.md 个人分类条，其他线告诉用户；不调 `herdr pane close` 关自己；不按名字、按 agent 类型或按 idle 状态批量 kill / close 一批 pane，`close_idle_codex.py` 这类脚本只由部署台在明确流程里跑，本 skill 不调用、不新增类似能力。被卡住（缺信息、缺授权、同一验收连败 3 次）写 `.local/handoff/<线名>.BLOCKED.md`，在 AWAITING 写清要什么决定，停下等批，不绕过验收。

## 上级复核

上级重跑同一检查器。真实入口形式为 `K --tower /数据根 --manifest … --apply --actor 个人总管`；`--actor` 是声明，不能作为认证。目标 pane 等于当前 `HERDR_PANE_ID` 或当前 pane 未核实一律拒绝。

实际 `ORDER` 只有四项，依次是：`公司` → `Markdown`（兼容用的空步骤，不读写退役文件） → `tasks` → `herdr`。第四项完成后复核目标 pane 已不在 `herdr pane list`。

`finish`（授权收尾归档 + 授权临时清理）是**进入这四步之前的前置阶段**，`close_line.py --dry-run` 把它打印在第一行，但它不属于 `ORDER`，也不出现在关闭进度里。所以完整说法是：前置 finish 阶段 → 公司 → Markdown（空） → tasks → herdr，箭头数是 4 段主步骤 + 1 段前置，不是五步流程。

关 Chrome 标签页的步骤已在 `868bbc5` 移除（讲解页改由看板查看），不要再关标签。历史进度中的 `Markdown` 步骤名只为重试兼容保留，不执行读写。

公司有其他未关闭线禁止 done；wait 须覆盖这些线的稳定身份并有人工依据。个人线（hub=personal）无公司动作，也不计入业务公司 peers。无公司记录的 done 为无须更新，不能把 CLI 失败当成功。归档失败不得删除资源；归档记录稳定身份、完整 manifest 与其 SHA-256 摘要、复核原文。仅同一 manifest 重试，已完成收尾有独立凭据；临时文件变化先恢复或核实原授权，不能以改manifest绕过既有摘要；失败如实列已做/未做，不冒称全部关闭。

代码根固定取当前 close_line_adapter.py / task_close_protocol.py 的 __file__，数据根只取显式 --tower / --data-root；两者可以不同。适配器调用代码根/tower_app/tasks.py，强制该次进程台账路径至数据根/.local/tasks.json；公司脚本取代码根、公司文件和TG状态取数据根。不要误调主树旧 CLI，也不要创建实现 worktree 的新 .local。

capabilities 纯只读端点返回精确协议、`company-through-tasks-lock` 范围、安装代码根及 schema v2；只接受固定安装路径的已审核协议（旧安装返回旧 scope 一律按不匹配阻断）。实际 tasks close-line 在原 tasks.json.lock 内核 id/pane/created，并调用固定内部流程；旧 add/set 争同一锁，直到 pane 关闭完成才可复用。scripts 不 import tower_app，不外持同锁再 CLI，不接受用户 manifest 提供回调、模块路径、shell 字符串或自称持锁。

锁内直接调用原 topic 删除，明确失败则 pending；pin 从锁内 data 渲染并同步运行固定 tg_board.sh，不运行会 sync/重入的 hub_board main、pin-refresh CLI、_refresh_pin 或任意 TOWER_PIN_CMD 字符串。公司 company_page 无 tasks CLI 重入。TG 配置未启用时按原配置跳过；不会把 pending 当全关。
失败报告已做/未做，停在失败步骤；不自动回滚共享公司状态。台账内 close_line 记录固定步骤前缀、稳定身份和 manifest 摘要；不用 manifest 提供的已完成清单。退出0仅表示全部确认完成；2为前置/协议阻断，3为身份/复用冲突，4为部分失败。重试必须使用相同 manifest，重读实际状态及同一稳定身份，已完成收尾和已关闭 pane 可续做；若原 closed 被重开则拒绝旧进度；编号复用或旧身份不明就停，不误关新线。

## 重开已关线

已关线要重新开：统一走 `tower_app/tasks.py reopen <id> --pane <新pane> [--session ..] [--runtime claude|codex|opencode] [--agent ..]`，**不用 `set --state open`，不手改 tasks.json**。reopen 持同一把台账锁，只接受 state=closed 的线；带 `reopened` 记录的线可再次执行（换 pane 复位、清残留），且受 id_schema v2 守卫，置 state=open、写入 pane/session/runtime/agent，清掉旧 `close_line` 进度、`outcome`、`closed_reason`、`finish_cleanup`，保留 `stages` 历史并追加一条 `重开` 流水事件（不改当前 `stage`，步骤条与线型推断不受影响），`reopened.count` 计数+1。旧关闭请求的 pane/manifest 因此失效（协议会以 exit 3 拒旧进度），新 pane 上重走 check/apply 即可再关一次。

## Manifest v1

所有路径显式给规范绝对路径（macOS 临时目录注意 `/private/var` 与 `/var` 的解析）。字段示例仅示格式，必须替换为现场事实：

```json
{
  "version": 1,
  "identity": {"id": 24, "pane": "w3J:p9C", "created": "实际创建时间"},
  "user_words": "关掉本会话",
  "repo": "/绝对路径/Tower",
  "worktree": "/绝对路径/Tower/.claude/worktrees/本线",
  "branch": "本线分支",
  "base": "完整base提交SHA",
  "snapshot": "/绝对路径/删除前快照.json",
  "review": {
    "by": "人工复核人",
    "source": "/绝对路径/人工收尾复核记录.md",
    "ignored": {"本线ignored相对文件": "去向与处理依据"},
    "shared_main": {
      "主树脏文件": {"owner": "所属会话或接收人", "disposition": "其他会话", "source": "/绝对路径/归属核实.md"}
    }
  },
  "origin": {"parent": "工作总管", "source": "/绝对路径/开线或移交来源.md"},
  "handoffs": {
    "reviewed_by": "逐项核查人",
    "source": "/绝对路径/遗留核查.md",
    "items": [{"kind": "未部署", "text": "待部署的明确内容", "to": "部署台", "accepted_source": "/绝对路径/部署台接受记录.md"}]
  },
  "company": {"action": "wait", "lamp": "黄", "text": "仍在等什么、谁接手", "reason": "本次共享状态核实理由", "source": "/绝对路径/公司复核.md", "covers": []}
}
```

- `legacy` 仅旧线无快照时用；其余字段见上。
- snapshot 模式只需 version、identity、repo、worktree、branch、base，仍会只读核对台账身份。示例24为旧数字形态；迁移后应填原生字母等现场身份，不沿用示例值。
- ignored/shared_main 无对应文件时用空对象；shared_main 只写本线自己声明的主树路径（owner/disposition/source，重命名覆盖新旧路径），无关脏路径不用写。
- 遗留类型限未部署/等客户/等用户；每项须有接收人及可读接受来源。已合未部署且尚无人接手时，如实在回报和 AWAITING 里列为未交接遗留并停在这里；本线自写的交接文档、“等用户说部”都不算接受。`to=用户` 须 `accepted_words`（用户明确接手的原话），任何 accepted_source/accepted_words 明说未接受/未接收即拒；不得清空 items 或伪造接受记录。确无遗留也要核查人、核查来源和显式 `items: []`，不能省略。
- work 必须有 origin 来源。personal 按 hub 路由，一律省 company；业务公司线必须明确 wait/done、reason/source。covers 按台账顺序列其他同公司未关闭线的 `{id,pane,created}`（id 写字符串）；停放线（无 pane）写 `{id,hub}`；无同公司在跑线用 `[]`。

## 无代码与自动收尾

纯诊断、调研等确无 Git 产物的任务显式用 `mode: "no-code"`，禁止出现 repo/worktree/branch/base/snapshot/legacy 字段（包括 null）。必须有 `review.by/source/no_code`，说明核查来源与无 Git 资源的事实；台账若带 worktree/branch/base 任一非空字段则不得跳过 Git 检查（当前 `tasks.py` 不写这三项，该闸实际靠下面的机器核验兜底）。检查器取台账 repo，核真实Git根、当前在 main、本线分支与 `review.shared_main` 声明的脏路径。本线分支按整段命名匹配：分支名整段就是裸编号 `9`/`14-xxx`，或按 `-` 切段后首个命名式正好是 `wt-#9`、`worktree-9-…`、`task9-…`、`task-9-…`、`#9-…`；不做 id 子串——`fix-9-login`、`worktree-10-…`、`task9-dump3`、`backup-…20260922` 都不算本线，多位编号也不互撞（`14` 不命中 `114-xxx`）。本线未提交/未交接仍阻断，其他会话脏文件保留提示。无本线Git产物仍是人工复核声明，不能称机器证明。

用户终止未解决诊断时用 `outcome: "terminated"`，保留原报告和“未解决”状态，不编造已修复或接受方。仍须 `handoffs.reviewed_by/source/items`；存在真实部署/客户/用户遗留时继续逐项真实交接，terminated 不能豁免。

`finish` 只支持两个固定列表（确无资源可用空列表或省略）：

```json
{
  "version": 1,
  "identity": {"id": "K", "pane": "wTEST:p1", "created": "台账里的实际创建时间"},
  "user_words": "关掉本会话",
  "mode": "no-code",
  "handoffs": {"reviewed_by": "逐项核查人", "source": "/绝对路径/遗留核查.md", "items": []},
  "outcome": "terminated",
  "review": {"by": "复核人", "source": "/绝对路径/核查记录.md", "no_code": "无本线代码、分支和worktree的核查依据"},
  "finish": {
    "background": [],
    "cleanup": [{"path": "/private/var/规范临时文件路径", "authorized": true, "sha256": "实际文件SHA256"}]
  }
}
```

- 上面是 no-code 的最小**完整**例子：`version`、`identity`、`user_words`、`handoffs`、`review` 都不可省，`mode: "no-code"` 下 repo/worktree/branch/base/snapshot/legacy 任一出现（含 null）即**阻断**，不是切换回 Git 检查；台账里若带 worktree/branch/base 非空同理阻断。`outcome` 省略即按 completed。确无临时文件时 `finish` 可整段省略或两个列表都写 `[]`。
- 当前生产没有可信机器父子归属字段或登记协议，`background` 非空一律阻断；自写 kind/parent_identity 或 manifest 不能证明归属，不新增虚假登记协议、不宣称能自动停止Codex内置子任务。使用原执行器现有的子任务/进程接口核实并停止已授权资源，确认结果后重新生成真实空清单；拿不准就保留并报告具体剩余动作，禁止按名称批量kill。
- 目标 pane 格式在check与锁内重检时先核，错误不得先把任务标closed。实际Herdr列表不可达/畸形/重复保守阻断，不能把unknown当不存在；这可能因无关畸形行而停止，须修复真实响应后同manifest重试。历史同pane重复也保守阻断，不猜归属。
- 临时清理必须有用户既有授权、规范绝对路径和实际 SHA-256；只支持系统临时目录内普通文件，不接受符号链接、Git 工作目录文件或任何来源/快照证据（含大小写和硬链接别名）。授权布尔值是调用方记录，不替代核实原授权；不自行扩展为目录递归删除或删代码。
- 报告保存、已授权临时收尾和证据补齐应主动做完，不每步问用户。commit、合并、安装、部署、未授权资源删除和真实身份歧义仍是边界。check/dry-run 零写入、零外部动作；实际动作仅由经核验的上级使用固定 --apply 完成，本会话不自关。
