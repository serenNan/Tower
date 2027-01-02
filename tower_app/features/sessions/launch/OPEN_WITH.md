# 「打开方式」配置说明

会话页的文件卡片（Word/Excel/PPT/PDF/CSV）、顶栏「用 App 打开」按钮、链接点击、设置里的「打开方式」页，都读同一份配置：

    <主仓库>/.local/open-with.json      （环境变量 TOWER_OPEN_WITH_FILE 可改路径，调用时才读）

设置页读写的就是这个文件，人和 AI 都可以直接改文件。**改完即时生效**（按文件修改时间重读），不用重启 8792，刷新一下页面即可。

## 文件格式

```json
{
  "version": 1,
  "rules": [
    {"ext": ["doc", "docx", "xls", "xlsx", "csv", "ppt", "pptx", "pdf"], "how": "app", "app": "wps"},
    {"ext": ["md"], "how": "reader"},
    {"ext": ["html", "htm"], "how": "browser_in"},
    {"ext": ["url"], "how": "browser_in"},
    {"ext": ["*"], "how": "system"}
  ]
}
```

- 每条规则：`ext`（后缀列表，不带点，不分大小写）→ `how`（打开方式 id）；`how` 是 `app` 时必须再带 `app`（App id）。其它字段一律拒绝。
- 从上往下匹配，第一条含该后缀的生效；`url` 是伪后缀，表示网址；`*` 表示其余所有后缀。都没命中就当 `system`。
- 写了这个文件就以它为准，**不再叠加内置默认**（想保留的默认项要自己写进去）。没有这个文件时用上面这份默认值。设置页「恢复默认」就是写回这份默认值。
- 后缀只许字母数字 1~10 位，或 `url`、`*`；最多 60 条规则，每条最多 40 个后缀。
- 坏配置不会崩：整份读不出（JSON 坏了、结构不对、没有可用规则）回落内置默认；单条规则不合法只丢这一条，其余照用。每次都在服务日志（8792 的 stderr）里记一行 `[open-with] …` 说明丢了什么。

## 打开方式 id（固定这六个）

| id | 含义 |
|---|---|
| `reader` | 看板内部阅读器（Tower.app 的 `/docs` 阅读页，即 `open-in-board`）。只对在看板讲解页栏目里的文件有效，不在栏目里的退回 `system` |
| `browser_in` | 看板内部浏览器（Tower.app 里的浏览器面板）。网页版/普通浏览器里没有内部浏览器，按新标签页打开；服务端（如从终端按钮发起）当 `browser_out` 处理 |
| `browser_out` | 外部浏览器。网址交系统默认浏览器；文件（html/htm/md）用 Google Chrome（环境变量 `TOWER_OPEN_BROWSER` 可改 App 名） |
| `app` | 指定 App，要带 `app` 字段（下面的 App id）。App 没装时退回 `system` 并记日志 |
| `finder` | 在 Finder 里显示（选中该文件） |
| `system` | 系统默认打开（`open <文件>`） |

## App id（`app` 字段，白名单，按本机 /Applications 实际检测）

`wps`（WPS Office，`wpsoffice.app`）、`lite`、`vscode`、`cursor`、`zed`、`xcode`、`sublime`、`typora`、`textedit`、`terminal`、`iterm`、`ghostty`；`finder` 也是白名单 id（只用来在顶栏下拉里选 Finder，配置里想要 Finder 请用 `how: "finder"`）。
- 终端类（`terminal` / `iterm` / `ghostty`）打开的是文件**所在目录**；`lite` 按 CLI `lite <文件所在目录> --file <文件>` 打开。
- 查本机装了哪些：浏览器开 `http://localhost:8792/open-config`，看返回里的 `apps`（只列已装的）；设置页「打开方式」里选 App 的下拉也是这份清单，带 App 图标。
- 要加新 App 需要改代码里的白名单 `mirror_open_apps.REGISTRY`（不接受任意路径或任意 App 名，这是安全边界）。

## 安全边界

- 文件卡片/`file` 打开只认**已存在**且后缀在 `doc docx xls xlsx csv ppt pptx pdf` 里的文件（符号链接按真实路径再核一次），只交给白名单 App、`open`、`open-in-board`，从不执行文件本身。
- 网址只认 `http(s)://`；不接受 `file:`、`javascript:` 等。
- 手机窄屏（≤600px）的顶栏打开钮整枚隐藏；iPad/手机远程访问时点击卡片是让 Mac 去打开，不在本机下载。

## 示例

- csv 想用代码编辑器看：`{"ext": ["csv"], "how": "app", "app": "cursor"}`（放在含 csv 的那条之前）。
- md 想在 Cursor 里开：`{"ext": ["md"], "how": "app", "app": "cursor"}`。
- 网址默认在外部浏览器：`{"ext": ["url"], "how": "browser_out"}`。

右键（长按）网址或 HTML 链接可临时选「用内部浏览器打开 / 用外部浏览器打开」，只这一次，不改配置。
