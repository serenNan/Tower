# 额度与台账

**用户的看法**：两个查账页。额度看各账号剩多少、怎么分工；台账是所有任务的流水，能搜索。

## Sub-features

**额度 `/quota`**
- 标题 `h1`「额度总览」，摘要 `#qs`（`P.qst`），刷新按钮 `#qrf`。
- 三块面板 `#qb` / `#qu` / `#qr`（对应额度/用量/角色分工），另 `#qt-left` / `#qt-use` / `#qt-roles` 是切面板的按钮。
- 角色分工区可点按钮切换（写接口，预览里 403）。

**台账 `/ledger`**
- 搜索框 `#lg-q`，说明文字 `#lg-note`，列表容器 `#lg-list`。
- 标题改名入口**网页上已下线**（`mirror_ledger_title_ui.py` 只留样式）：台账行、会话页头都没有可点/可键盘触发的改名入口。
  写接口 `POST /ledger/title` 仍在，供脚本与单测调用。
- 待你指示列表里的紧急标签可人工改（`/ledger/tag`，预览 403）。

## How to get to it (user POV)

左侧导航「额度」→ `/quota`；「台账」→ `/ledger`。

## Driving it with Playwright（怎么驱动）

入口是 `scripts/drive.mjs .local/verify/<运行号> /quota`（或 `/ledger`），截图 `02-quota.png` / `02-ledger.png`。看 `facts.json`：

| 键 | 页 | 期望 |
|---|---|---|
| `额度标题` | `/quota` | 「额度总览」 |
| `额度面板` | `/quota` | `["qb","qu","qr"]` 三个 id 都在 |
| `台账搜索框` | `/ledger` | = 1（`#lg-q`） |
| `台账列表条目` | `/ledger` | `#lg-list > *` 条数，可能很小 |

标题写入想真跑一遍，用专门脚本（会真写台账，但写的是本次快照）：

```sh
python3 skills/verify-tower/scripts/ledger-drill.py .local/verify/<运行号>
```

它按服务端同一算法算 CSRF 令牌、POST 一条真标题，然后复核「快照标题变了 / 主仓库台账 mtime 没变 / 主仓库那条标题没变」。
这条链能跑通的前提是 `launch.sh` 清了 `TOWER_TG_CHAT`、`TOWER_PIN_CMD`——否则服务端隔离自检会回 503「预览进程没清空 TOWER_TG_CHAT」，
那是自检在生效，不是脚本坏了。

## 可观察的终态

- 额度页：`h1` 是「额度总览」，`#qb`/`#qu`/`#qr` 三个面板都在，`#qr` 里表格行数 > 0。
- 台账页：`#lg-q` 存在；`#lg-list` 条目数 = 台账里的任务数（可能很小，空台账也正常）。
- 导航 `a[aria-current]` 分别是「额度」「台账」。
- 无 JS 报错。

## Gotchas

- 台账首屏可能几乎为空（只有 `lg-note` 一段说明 + 一两个条目），**别把「列表很短」当 bug**；先对一下快照 `.local/tasks.json` 的规模。
  worktree 里台账默认读不到账本，原因和解决办法见 SKILL.md 的 Launch 一节。
- `POST /ledger/title` 在预览下**真的写**（`title` 侧写走 `TOWER_TASKS_FILE`），所以启动脚本把它指到快照；演练也只动快照。
  会话页上的改名入口已经下线，浏览器里点不到，别找按钮。
- 额度数字来自 `.local/agy-quota.json` 等采集文件，未采集时显示「未采集」，不是错误。
- `#qrf`（刷新）是写接口，预览 403。
