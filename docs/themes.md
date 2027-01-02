# 编写 Tower 外观主题

Tower 的外观主题与 Obsidian 类似：一个主题就是一个文件夹，里面只有声明文件和纯 CSS 样式（没有代码），改完文件刷新网页即生效，不需要重启服务。

## 目录位置

- **自带主题**：`tower_themes/<主题名>/`（随 Tower 分发）
- **自定义主题**：`.local/themes/<主题名>/`（同名时优先于自带主题）
- **自定义样式片段**：`.local/themes/snippets/*.css`（每个 `.css` 单独开关，可叠在任意主题之上）

主题文件夹名即主题 ID，只能使用小写字母、数字、`-` 和 `_`（1–41 位），且不能命名为 `default` 或 `snippets`。

现成的示例主题在 `docs/theme-example/paper/`，复制到 `.local/themes/` 即可在「设置 → 外观 → 主题」里看到：

```sh
mkdir -p .local/themes && cp -R docs/theme-example/paper .local/themes/
```

## 文件夹结构

```text
.local/themes/paper/
├── theme.json      # 必填：主题说明
├── theme.css       # 必填：主题样式
└── bg.svg          # 可选：图片、字体等静态资源（通过相对路径 url("bg.svg") 引用）
```

### theme.json

| 字段 | 必填 | 类型 | 说明 |
|---|---|---|---|
| `name` | 是 | string | 显示名称（≤60 字） |
| `author` | 否 | string | 作者名称（≤60 字） |
| `modes` | 否 | string[] | 支持的外观模式：`["light"]`、`["dark"]` 或 `["light", "dark"]`（默认两者都支持） |
| `description` | 否 | string | 一句话说明（≤200 字） |
| `note` | 否 | string | 补充提示（如仅深色显示的说明，≤120 字） |
| `background` | 否 | bool / string | 是否带背景图并支持「背景透明度」滑块：`true`（浅深都支持）、`"dark"`、`"light"` 或 `false`（默认） |
| `preview` | 否 | object / array | 设置页卡片上的预览色块，例如 `{"light": ["#faf6ee", "#2c251d", "#9a5b25"], "dark": ["#1d1914", "#ece3d5", "#e09c5a"]}` |

### theme.css

页面只在选中该主题时才加载它的 `theme.css`。优先通过覆盖下方的公共 CSS 变量来定制外观，这样核心升级改版时主题不易损坏。

切换浅色/深色模式时，`<html data-theme="light">` 或 `<html data-theme="dark">` 会同步更新，推荐按以下方式区分明暗：

```css
html[data-theme="light"], html[data-theme="light"] body {
  --bg: #faf6ee !important;
  --fg: #2c251d !important;
  --acc: #9a5b25 !important;
}

html[data-theme="dark"], html[data-theme="dark"] body {
  --bg: #1d1914 !important;
  --fg: #ece3d5 !important;
  --acc: #e09c5a !important;
}
```

## 公共变量清单

核心默认样式（`ui_theme.py`）定义了一套固定公共变量，所有页面均基于这些变量渲染。

### 1. 基础背景与表面

| 变量 | 用途 | 浅色默认 | 深色默认 |
|---|---|---|---|
| `--bg` | 页面主背景 | `#fff` | `#212121` |
| `--card` | 卡片、弹层、输入区表面 | `#fff` | `#2f2f2f` |
| `--sunk` | 凹陷/次级底色（侧栏、表头、预览块） | `#f4f4f4` | `#2f2f2f` |
| `--side` | 左侧会话栏底色 | `#f9f9f9` | `#171717` |
| `--sel` | 选中项/悬停高亮底色 | `#ececec` | `#2a2a2a` |
| `--me` | 对话页用户消息底色 | `#f1f1f1` | `#303030` |
| `--peer` | 对话页助手消息底色 | `#fff` | `#212121` |
| `--code` | 代码块与行内代码底色 | `#f7f7f7` | `#171717` |
| `--codeh` | 代码块顶栏底色 | `#ececec` | `#2a2a2a` |

### 2. 文字、边框与强调色

| 变量 | 用途 | 浅色默认 | 深色默认 |
|---|---|---|---|
| `--fg` | 主文字颜色 | `#0d0d0d` | `#ececec` |
| `--mute` | 次级说明文字 | `#5d5d5d` | `#b4b4b4` |
| `--faint` | 弱提示/时间戳文字 | `#8f8f8f` | `#8a8a8a` |
| `--line` | 分割线与边框颜色 | `#e5e5e5` | `#3a3a3a` |
| `--acc` | 主强调色（链接、激活态） | `#0d0d0d` | `#fff` |
| `--acc-fg` | 强调色按钮上的文字色 | `#fff` | `#0d0d0d` |
| `--acc-soft` | 柔和强调底色 | `#fdecec` | `#3a2323` |
| `--btn` | 主按钮背景色 | `var(--acc)` | `var(--acc)` |

### 3. 会话与任务状态色

| 变量 | 用途 | 浅色默认 | 深色默认 |
|---|---|---|---|
| `--run` | 运行中 / 成功 | `#10a37f` | `#19c37d` |
| `--done` | 已完成 / 链接信息 | `#2f6fe4` | `#7aa2f7` |
| `--old` | 错误 / 紧急告警 | `#e02e2a` | `#ff6b6b` |
| `--wait` | 等待 / 警告 | `#b35c00` | `#f5a524` |
| `--waitbg` | 等待状态浅底 | `#fff4e0` | `#2c2414` |
| `--you` | 待你指示 / 轮到用户 | `#d9480f` | `#ff922b` |
| `--yousoft` | 待你指示柔和底色 | `#fff1e6` | `#33251a` |
| `--youline` | 待你指示边框色 | `#ffc9a3` | `#6b4325` |
| `--hotline` | 紧急项边框色 | `#f6c4c2` | `#5a3030` |
| `--ask` | 提问 / 待确认 | `#a34bd6` | `#dba8ff` |
| `--oth` | 等别人 | `#2f6fe4` | `#6ea8ff` |
| `--idle` | 空闲 | `#b4b4b4` | `#6f6f6f` |
| `--gone` | 已离线 / 失效 | `#a39400` | `#e2d14a` |

### 4. 代码 Diff 颜色

| 变量 | 用途 | 浅色默认 | 深色默认 |
|---|---|---|---|
| `--add-bg` / `--add-fg` / `--add-em` | 新增行底色 / 字色 / 行内强调 | `#e6f6ec` / `#116329` / `#b4e5c5` | `#15301f` / `#7ee2a0` / `#25603b` |
| `--del-bg` / `--del-fg` / `--del-em` | 删除行底色 / 字色 / 行内强调 | `#fdecec` / `#b42318` / `#f7c1bd` | `#3a1d1d` / `#ff9a94` / `#6e2c2c` |
| `--hunk` | Diff 区块头底色 | `#eef2fb` | `#232a3a` |

### 5. 圆角、阴影、字体与字号阶梯

| 变量 | 用途 | 默认值 |
|---|---|---|
| `--r-sm` / `--r` / `--r-lg` | 小 / 中 / 大圆角 | `8px` / `10px` / `16px` |
| `--sh` | 卡片阴影 | 浅色 `0 2px 12px rgba(0,0,0,.06)`；深色 `none` |
| `--sans` | 正文无衬线字体栈 | `-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB",sans-serif` |
| `--serif` | 衬线字体栈 | `var(--sans)` |
| `--mono` | 等宽代码字体栈 | `ui-monospace,"SF Mono",Menlo,monospace` |
| `--ui` | 用户在设置页选择的字号倍率 | `1`（范围 `0.9`–`1.45`） |
| `--fz` | 正文字号 | `calc(15px * var(--ui,1))`（宽屏 15–17px） |
| `--fz-t` / `--fz-h` | 页面标题 / 小节标题 | `1.25×` / `1.1×` `--fz` |
| `--fz-s` / `--fz-xs` / `--fz-c` | 次级 / 极小 / 代码字号 | `0.85×` / `0.78×` / `0.87×` `--fz` |
| `--tn-bg-wash` | 背景透明度滑块值（带背景图的主题消费） | `0.5`（0–1；拖到最右会加 `html[data-bg-off]`） |

## 自定义样式片段

将任意 `.css` 文件放进 `.local/themes/snippets/`（例如 `compact-sidebar.css`），然后在「设置 → 外观 → 自定义样式片段」中独立开启或关闭。片段会叠在当前选中的主题之后加载，改完文件刷新即可生效。

## 安全限制

为防止他人分享的主题窃取信息或破坏页面，Tower 会在加载前检查所有 `theme.css` 和片段文件：

- 禁止 `@import`（不允许引入外部样式表）
- 禁止外站或危险协议地址：`url(http://...)`、`url(https://...)`、`url(//...)`、`url(javascript:...)` 等
- 禁止跨目录路径（`../`、绝对路径 `/`）及指向主题目录外部的软链接
- 禁止 `</style>`、`<script>`、`expression()`、`behavior:`、`-moz-binding:` 以及含脚本的 SVG
- 仅允许引用同主题文件夹内的图片与字体文件（`.svg`、`.png`、`.jpg`、`.webp`、`.gif`、`.avif`、`.woff`、`.woff2`、`.ttf`、`.otf`）和安全的图片/字体 `data:` URI

触发拦截的主题或片段不会被加载，具体原因会直接显示在「设置 → 外观」里。

## 主题写坏了怎么办

- **临时恢复默认外观**：在任意页面网址后加上 `?theme=default`（如 `/s?theme=default` 或 `/b?theme=default`），页面会跳过自定义主题与样式片段以默认外观打开，不会覆盖原有配置，方便打开设置切换回其他主题。
- **删除主题文件夹**：直接删掉正在使用的主题目录并刷新，Tower 会自动退回默认外观。
