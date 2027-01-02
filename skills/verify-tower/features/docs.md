# 讲解页

**用户的看法**：给内部看的文档库。左边目录按「指定文件 / 日报 / 各分类」分组，
点一条右边出正文；正文里选中文字能批注。

## Sub-features

- 目录列表 `#lf`，里面有分类标题 `#lf .sec`（形如「指定文件 1 份」「日报 展开全部 36 份」）。
- 条目 `#lf li[data-a="d"]`，`data-key` 是文件相对路径（如 `daily/12.11 日报.html`、`pinned/<hash>`）。
- 搜索框是 `#lf .q`（在 `#lf` 里的 INPUT）。
- 阅读区：`#rd`（`SECTION.rd`）；目录侧还有 `#toc`、`#nv`（上一篇/下一篇）、`#fnd`（页内查找）、`#anbar`（批注条）。
- 顶栏「讲解页」入口，另有 `/docs/r?pane=|doc=&from=` 深链直接打开某篇。

## How to get to it (user POV)

左侧导航点「讲解页」，或开 `/docs`。从会话页的「讲解」按钮进来时会带 `pane=` 参数深链到 `/docs/r`。

## Driving it with Playwright（怎么驱动）

入口是 `scripts/drive.mjs .local/verify/<运行号> /docs`，截图 `02-docs.png`。看 `facts.json`：

| 键 | 期望 |
|---|---|
| `目录分组` | `#lf .sec` 的前 6 个分组标题，至少一个 |
| `目录条目数` | `#lf li[data-a="d"]` 条数，≥ 0（没写讲解页时可能是 0，如实记录） |
| `子页当前导航` / `子页标题` | 「讲解页」 |

## 可观察的终态

- `#lf .sec` 至少有一个分组，`#lf li[data-a="d"]` 至少一条（没写讲解页时可能是 0，要如实记录）。
- 页面标题「讲解页」，导航 `a[aria-current]` = 「讲解页」。
- 点条目后阅读区 `#rd` 出现正文（`#rd` 里 `innerText` 非空）。

## Gotchas

- **条目不是 `<a href>`**：是 `li[data-a="d"]` + `data-key`，前端 JS 处理跳转；想拿链接别找 `a[href*="docs/r"]`，会拿到 0 条。
- 目录是懒展开的（「展开全部 36 份」按钮 `button.dytog[data-a="dytog"]`），默认只渲染最近几份。
- 预览下文件白名单和路径校验照旧生效；`data-key` 里的中文与空格是正常的（`daily/12.11 日报.html`）。
- `#lf li` 里除了文档条目还有置顶条目（`ul.hl.pinl`），筛选条件写 `[data-a="d"]`。
- 「读过」记录默认写主仓库 `.local/docs-seen.json`；`launch.sh` 用 `TOWER_DOCS_SEEN` 改到本次证据目录，
  所以预览里点开会话页的「讲解」入口不会污染真已读清单。
