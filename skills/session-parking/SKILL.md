---
name: session-parking
description: 会话停放（不是换代交接）：把一条任务线停到存档里，释放编号，之后由归属总管按原模型/档位/角色恢复。用户说「停放」「把这个会话停了腾地方」「回头再开」「parking」「批量停放」「把空闲的线都停了」「停掉 #N #M」时使用。网页「停放」按钮和总管用 park_start.py 都能发起；定稿、continue、恢复由上级/总管执行，不让用户手工跑命令。
---

# 会话停放

停放 = 把一条线整体存档、放掉编号，等需要时由归属总管原样恢复。
和「交接」不是一回事：交接是同一个编号换会话继续干，停放是这条线暂时退场，编号归还台账。

**用户不用手工跑命令。** 发起只有两条路：点会话页右上角「停放」按钮确认一次，或者让归属总管用 `park_start.py` 发起。之后定稿、`continue`、恢复都不是用户的手工活。

## 一条线的完整流程

阶段机（`park_service.run`）严格按这个顺序，任何一步失败就停在原地，保号保文档、可重试：

```
check → doc → verify → prepare → close_verified → release → parked
```

| 阶段 | 谁做 | 做什么 | 失败会怎样 |
|---|---|---|---|
| check | `park_evidence` | 三个运行时（claude/codex/pi）读记录，确认没有未回的工具调用、没有在跑的后台任务 | 判「证据不足」直接拒，不为难用户也不猜 |
| doc | 真实上级 | 上级亲自定稿 `handover.md`，跑 `ready` | 号还占着，等上级 |
| verify | `park_receipt` | 正文哈希 + 代次 + 上级身份三对一 | 拒 |
| prepare | `tasks.py park-prepare` | 台账标 `state=parked` 并钉死原锚点与任务身份 | 拒，不动台账 |
| close_verified | 关窗复核 | 真确认窗口关了才算过 | **窗口没确认关，绝不释放编号** |
| release | `tasks.py park-release` | 锁内重核锚点+身份+代次，写 `released[]`，号归还 | 文档保留、号仍占，可重试 |
| parked | — | 存档，等恢复 | — |

进程重启时跑到一半的作业标 `interrupted`，**不自动重跑**（重跑可能重复关窗、重复释放编号）。

## 总管批量停放

总管用 `skills/central-hub/scripts/park_start.py` 发起，流程跟网页按钮同一条（查资格 → 写交接 → 提交 → 确认 → 关窗放号）。

```bash
python3 skills/central-hub/scripts/park_start.py 5 19 21              # 按台账编号，2B 这种也行
python3 skills/central-hub/scripts/park_start.py --idle 24            # 超过 24 小时没更新且不在跑的线
python3 skills/central-hub/scripts/park_start.py 5 --hub work --apply
```

- 默认只预览，逐行打「编号 标题 → 会停 / 不能停：原因」；先把这份名单报给用户，用户同意了再加 `--apply` 发。
- 不动的线：本窗口、常驻台（名字不带 #）、在跑或等审批的。
- 认不出后台命令的会话默认跳过（预览里会写明原因）：先问用户，用户同意后只对这几条加 `--unknown-ok --apply` 再停。
- `--hub work|personal`：台账缺归属的线必须带，否则跳过。
- 总管只能停自己分类的线：工作总管停 hub=work，个人总管停 hub=personal，越界的跳过（原因「不归你管」）。
- `--as <总管会话名或 session_id>` 指发起人，不带就取调用方自己。总管发起的，审批回执由总管自动确认，不用用户再点。
- 挂在目标线下面的执行者 pane：空闲的一并关掉；还在干活的那条线整条跳过。
- 卡住先看镜像网页 `/parking`，作业状态在 `.local/parking-jobs/<id>.json`。

## 上级这一侧：ready 之后必须在非源窗口自动 continue

点按钮后，上级收到一条真实消息，里面直接给出两条填好参数的命令。**上级 ready 完必须自己接着跑
`continue`，不能只推进到文档就当成停好了，也不能等用户手工跑。**

```bash
# 1. 上级亲自定稿 handover.md 之后（--doc 必须是这条停放自己的那份文档）
python3 /绝对路径/skills/central-hub/scripts/park_receipt_cli.py ready \
    --park-id <uuid> --generation <代次> --doc <文档绝对路径> --session <上级自己的会话 SID>

# 2. 立刻接着跑（必须在非源窗口，被停放的窗口不能在关自己的同时写台账）
python3 /绝对路径/skills/central-hub/scripts/park_receipt_cli.py continue --park-id <uuid>
```

这条消息里也带 `--sha256` 之外的其余参数，上级只需填好正文再 `ready`。
`continue` 内部按序做 校验→保号→关窗复核→释放编号，任一步失败停在原地并给出原因，可原地重跑；
返回 `verdict: ok` 且 `status: parked` 才是真停好。**卡在 `awaiting_manager` / `awaiting_close` /
`closing` 都不是成功**，那是没做完。

## 恢复

恢复由**归属总管实际执行**，不是页面自己起会话；用户不手拼参数：

```bash
python3 /绝对路径/skills/central-hub/scripts/park_receipt_cli.py resume --park-id <uuid>
```

这一条命令内部依次做：

1. `tasks.py park-resume-claim`：**建新窗口之前**先把恢复代次写进台账，旧代次进 `superseded[]`
2. 起新 pane → `tasks.py add --pane` 拿新编号 → **`tasks.py park-resume-created` 把新 pane/新号登记进台账**
3. 按存档里的 model/effort/role/cwd 起会话，让它先读 `handover.md`
4. `accept` 核对：新 pane 真在、会话就是这一个、任务号与模型/档位/目录都对得上
5. `tasks.py park-resolved` 台账 CAS 成功才算收尾，然后才写作业文件

代次先绑定的理由：G1 超时后 G2 接管，迟到的 G1 必须永远被拒。accept 自己不能决定代次。

**并发保护**：如果上一次恢复已经建出新 pane/新号但没收尾，再发一次恢复会被拒（提示用同一个代次或先
清理那次失败的资源），不会开出第二个 pane、多占一个号。要重试就沿用台账里已绑的恢复代次。

**收尾只认台账**：`accept` 先验回执、再写台账；台账非零就什么都不留（不写 `restored`、不报成功），
原地重跑即可补提交，重复跑不会新建会话、不会多占号。

## 存储

- `.local/parking/<uuid>/handover.md`：一条停放一份文档，元信息用 JSON 块内嵌在文档里，别处不放副本
- `.local/parking-jobs/<uuid>.json`：阶段、回执、哈希、恢复代次等作业状态
- 文档里的哈希不放在文档自己身上（会自指），记在作业文件；校验按**正文**核（阶段推进会重写元信息块）
- 路径默认落 `<仓库根>/.local/`，root 目录、记录目录、文档本身都不接受符号链接

## 台账命令（脚本自己调，人一般不用手打）

```bash
python3 tower_app/tasks.py park-prepare <id> --park-id UUID --generation G ...
python3 tower_app/tasks.py park-release <id> --park-id UUID --generation G --handover 路径
python3 tower_app/tasks.py park-resume-claim --park-id UUID --generation G --resume-generation R
python3 tower_app/tasks.py park-resume-created --park-id UUID --resume-generation R --new-pane P --task N
python3 tower_app/tasks.py park-resolved --park-id UUID --resume-generation R --new-pane P --new-session S --task N
```

## 页面

- 会话页右上角「停放」按钮：用户一次确认，`POST /s/<pane>/park {"confirm":true}` → 202
- `/parking`：列表、状态、原因；`/parking/m` 轮询；`/parking/<uuid>/status` 只给安全字段
- 页面只推进到 `doc`：剩下四步必须在别的窗口跑（`continue`），HTTP 侧返回 `deferred` 是正常的中间态
- 状态路由不含 nonce、不含文档哈希、不含命令
- 停不了就显式写原因（在跑、有未结束子任务、拿不到真实上级、运行时是 OpenCode），不隐藏按钮

## 不要做的事

- 不按历史编号找任务，不按 pane 名字猜上级
- 不在窗口没确认关闭时释放编号
- 不手工改 `.local/tasks.json`，只经 `tasks.py`
- 不把停放和旧 `park/unpark` 混称；旧命令保留只做兼容
- 不在自审通过前宣布停好了；`awaiting_*` 一律不是成功
