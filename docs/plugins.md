# 写一个插件

把一个文件夹放进 `.local/plugins/`（也可以是指向别处的链接），重启看板就能用。现成的例子在 `docs/plugin-example/hello/`，照抄改名即可：

```sh
mkdir -p .local/plugins && cp -R docs/plugin-example/hello .local/plugins/
python3 skills/central-hub/scripts/restart_mirror.py
```

打开「设置 → 插件」能看到它，关掉后页面、数字、后台任务都停下，数据不动。写错了只有它自己不启用，原因也写在那里。

插件和 Tower 在同一个进程里，权限一样大，只装信得过的。

文件夹里必须有 `plugin.json` 和一个 `__init__.py`（空的就行）。

## plugin.json

| 项 | 写什么 |
|---|---|
| `id` | 和文件夹同名，小写字母、数字、下划线 |
| `name` / `version` / `description` | 给人看的名字、版本、一句话说明 |
| `api` | 插件接口版本，现在是 `1` |
| `icon` | 图标名，从 [Lucide](https://lucide.dev/icons) 里挑，如 `"mic"`；不收自己画的 |
| `category` | 分类：`chat` 对话与 AI、`tasks` 任务与派活、`docs` 文档与代码、`notify` 通知与提醒、`voice` 语音、`theme` 外观主题、`link` 连接与设备、`other` 其他 |
| `permissions` | 它会做什么，一条一句，原样显示给用户 |
| `nav` | 导航入口：`path`、`after`（排在哪个地址后面）、`group`（「全部」里的分组）、`group_after`（在分组里紧跟哪个入口后）、`embed`（默认 `true` 在右侧小窗打开，写 `false` 始终整页打开）、`reload`（默认 `true` 服务重启自动刷新，写 `false` 不自动重载，写 `"all"` 连 `pages` 里的子页面一起）、`spare`（默认 `false`，写 `true` 可在常用位空缺时兜底补位）、`words`（搜索词）、`pages`（入口页下面的子页面）、`frames`（入口页内嵌的同源沙盒 iframe 地址，允许向右侧小窗递出 Esc，不进资源外置）、`warm`（打开快，可以先取）、`usual`（默认放进常用位：`wide` 电脑、`phone` 手机底栏）、`rank`（几个插件都要常用位时谁在前，整数，小的在前，默认 50） |
| `badge` | 入口上的标记：`call` 指向函数。默认是数字，返回整数，`unit` 写单位，如「张新单」；`style` 写 `"dot"` 就是红点，返回 `{"dot": 有没有, "hot": 急不急}` |
| `routes` | `"GET /hello": "web:page"`；一类地址末尾写 `/*`，如 `"GET /hello/files/*"`（不含 `/hello/files/` 本身，要的话单写一条）；POST 要放大正文上限时写成 `{"call": "web:save", "max": 120000}`，其余写法见下 |
| `public` | 登录前公开前缀：`{"prefix": "/share", "get": "web:public_get", "post": "web:public_post"}`；只在路径等于前缀或以「前缀/」开头时交给插件，不走网页登录，由插件自己核对凭证，前缀与 `routes` 统一查重 |
| `start` / `stop` | 打开、关掉时各调一次；`start` 自己开线程，不能卡住；重复调用要没有副作用 |
| `guest` | 可选，默认 `true`；只给主人用的插件写 `false`，它的 `chat.css`、`chat.js` 不发给打开分享链接的访客 |
| `requires` | 离不开的别的插件，写它们的 `id`；会一起开、一起关 |
| `provides` | 给核心提供的能力，`{"口子名": "文件:函数"}`；没人提供时核心照常运行 |
| `ai` | 接入一种 AI 工具时写，见「AI 接入」 |
| `notify` | 手机推送类别，`{"hello": ["名称", "什么时候推"]}`，键以 `id` 开头；可选第 3 项写历史旧键名，保持用户升级前关掉的设置 |

- 除 `id`、`name`、`api` 外都可以不写。地址的第一段不能用 Tower 或别的插件已有的。
- `web:page` 指本文件夹里 `web.py` 的 `page` 函数。它收到 `Request`，返回 `Reply`，两者在 `tower_app/plugin_api.py`。
- 插件内部互相引用写 `from tower_plugins.hello import web`。
- POST 已经由 Tower 验过来源和令牌；页面发请求时把 `ask.csrf` 放进 `X-Board-Token`。
- 数据写到 `.local/<id>/`，不要写进插件文件夹。
- 推手机前先问 `bark_switch.allowed("hello")`，用户关掉就别发。

地址写成对象时还可以加：

- `"raw": true`：函数自己读请求、自己回，收到 `(handler, 地址, csrf)`，POST 的第三项是 `None`。能用 `Reply` 就别用它。
- `"open": true`：不走 Tower 的网页登录和来源校验，给手表这类没有登录的设备用；要和 `raw` 一起写，插件必须自己认凭证。插件页会向用户标明。
- `"device": true`：登录照查，但来的是手机快捷指令这类没有网页来源的设备；只用在 `raw` 的 POST，凭证由插件核对。
- `"origin_only": true`：登录、Host 与同源 Origin 照查，只跳过 `X-Board-Token`（用于同源反代自带 XSRF 校验的上游 SPA）；只用在 `raw` 的 POST。
- `"preview": "TOWER_某变量"`：预览副本默认拦下所有写操作，设了这个环境变量（数据已指到隔离目录）才放行。

正常地拒绝一件事（条件不满足）抛 `plugin_api.Refused`，不会记成插件出错。

## 核心会问的口子

在 `provides` 里登记后，核心会在对应位置询问插件（全部为 `ask_all` 或 `safe` 语义，单个插件出错不会拖累整页）：

| 口子 | 参数 | 返回 | 没人答时 |
|---|---|---|---|
| `page.head` | 无 | 插入 `<head>` 开头的脚本/标签字符串（`ask_all`） | 不插入 |
| `page.head_end` | 无 | 插在 `</head>` 前的样式/脚本，要用到页面宽度时放这里（`ask_all`） | 不插入 |
| `page.css` | 无 | CSS 字符串（拼入带导航的页面样式） | 不追加 |
| `page.html` | 无 | HTML 片段（拼入带导航的页面） | 不追加 |
| `page.js` | 无 | JS 字符串（拼入带导航的页面脚本） | 不追加 |
| `page.inject` | 无 | 返回 `fn(page, csrf) -> page`，在非侧边嵌页的 HTML 回包里注入脚本/样式（`ask_all`） | 不注入 |
| `notify.list_state` | `(groups)` | `{pane_id: (line_root_or_None, bell_html)}`（会话列表静音标记，`ask`，`safe=True`） | 不显示静音标记 |
| `notify.move_pane` | `(old_pane, new_pane)` | 接管会话时迁移通知开关，返回结果字典（`ask`，`off=True, safe=True`） | 返回 `not_applicable` |
| `notify.allowed` | `(kind)` | 查询某推送类别是否允许发送（`ask`，`safe=True`） | 返回 `False` |
| `notify.push_start` | `(base_url, push_url)` | 启动手动 `--push` 轮询线程（`ask`，`safe=True`） | 忽略 |
| `remind.stamp` | 无 | 提醒内存快照版本号（`ask`，`safe=True`） | 返回 `"0"` |
| `remind.snapshot` | 无 | 当前提醒快照字典 `{"items", "tok"}`（`ask`，`safe=True`） | 返回空快照 |
| `remind.publish` | `(now=None)` | 刷新并发布提醒快照（`ask`，`safe=True`） | 忽略 |
| `remind.details` | `(text)` | 解析待办行中的提醒时间与会话关联（`ask`，`safe=True`） | 返回 `None` |
| `remind.todo_change` | `(op, idx, text, today)` | 待办增删改同步提醒元数据（`ask`，`safe=True`） | 退回纯 Markdown 读写 |
| `remind.edit_todo` | `(idx, original, text, at, pane)` | 编辑待办及提醒时间（`ask`，`safe=True`） | 退回纯文本编辑 |
| `remind.move_pane` | `(old_pane, new_pane)` | 接管会话时迁移提醒关联（`ask`，`off=True`） | 返回 `not_applicable` |
| `remind.parse_time` / `refresh` / `create` / `apply` | 对应参数 | 语音等模块读写定时提醒（`ask`） | 返回默认空值 |
| `telegram.api` | `(method, params)` | 调用 Telegram Bot API（`ask`） | 返回 `None` |
| `telegram.chat` | 无 | 读取 Telegram 话题群号（`ask`，`safe=True`） | 返回空串 |
| `remote.allow_public` | 无 | 外网连接是否开启；核心鉴权在插件关掉或删掉时强制拒绝所有公网请求（`ask`，`safe=True`） | 返回 `False`（一律拒绝） |
| `remote.public_base` | 可选 `current_first`（先用隧道刚报上来的地址） | 当前公网基础地址（命名隧道或 `.local/tunnel-url`，`ask`，`safe=True`） | 返回空串 |
| `chat.css` | 无 | CSS 字符串（拼入会话页样式，按启用插件缓存） | 不追加 |
| `chat.js` | 无 | JS 字符串（拼入会话页主脚本闭包，按启用插件缓存） | 不追加 |
| `chat.buttons` | `(pane, tok, guest)` | 会话标题栏按钮 HTML（不显示返回空串）；要排位次就返回 `(位次, HTML)`，默认 50，负数排在核心按钮前面。右键隐藏、收进「···」、拖动排序自动就有，不用登记；给按钮写好 `id` 和 `aria-label`（显示名）即可 | 不追加 |
| `chat.menu_items` | `(pane, tok)` | 会话窄屏「更多」菜单项 HTML（不显示返回空串） | 不追加 |
| `chat.more_tiles` | 无 | 手机「更多」面板里的一个大格子：`{"rank": 位次, "key": 短名, "label": 字, "for": 点了转给哪个原按钮的选择器, "icon": 图标名}`；可加 `count`（数字取自哪个元素）、`dot`（红点跟哪个元素）、`live`（在跑时拿哪个元素的字顶替标签）。原按钮不在就不显示；手机上收起原按钮用 `mirror_ui_morebtn.tuck()` | 没有这一格 |
| `window.tnViewerActs`（页面脚本） | `{icon, label, show(当前图), run(当前图)}` | 不是钩子：插件脚本往这个数组里放一项，看大图窗口右上角就多一个图标按钮；`show` 返回假就藏起来 | 没有多出来的按钮 |
| `chat.data_buttons` | `(pane, tok, guest, data)` | 依赖会话装配数据 `data` 的顶栏按钮 HTML（`ask_all`） | 不追加 |
| `chat.data_menu_items` | `(pane, tok, data)` | 依赖会话装配数据 `data` 的窄屏「更多」菜单项 HTML（`ask_all`） | 不追加 |
| `chat.dialogs` | `(pane, tok, guest, data)` | 挂在顶栏末尾的确认弹层 HTML（`ask_all`） | 不追加 |
| `chat.list_marks` | 无 | `{pane_id: HTML}`（会话列表行尾小标记） | 不显示标记 |
| `chat.list_top` | `(groups, marks)` | 会话列表最上面的一块：`{"html", "panes": 已经放进这块、下面不再重复列的 pane, "waiting": 有人等用户的归属}`（`ask`，`safe=True`） | 不显示这块 |
| `chat.new_items` | 无 | 列表顶上「+」菜单里多出来的条目 HTML（按启用插件缓存） | 菜单里只有「新建会话」，「+」直接开新建窗口 |
| `chat.list_tail` | 无 | `{"tab": (key, 标题, 条数), "html": HTML}`（会话列表尾部的附加分组与页签） | 不追加分组与页签 |
| `chat.feed` | `(pane, part)` | 追加到 `/s/<pane>/m` 增量 JSON 的键值对字典（`ask_all`） | 不追加字段 |
| `chat.action.<名>` | `(handler, pane_id)` | 处理 `POST /s/<pane>/<名>`（连字符转下划线），直接通过 `handler.reply` 返回 | 路由未命中，回 404 |
| `sessions.action.<名>` | `(handler, path)` | 处理 `POST /sessions/<名>`（连字符转下划线），直接通过 `handler.reply` 返回 | 路由未命中，回 404 |
| `ledger.parked_page` | `(raw, csrf, filters)` | 台账已停放视图整页 HTML（`ask`，`safe=True`） | 显示占位提示页 |
| `session.parked_records` | 无 | 停放存档记录列表（`ask`，`safe=True`） | 返回空元组 |
| `session.parked_status` | `(pane_id)` | 这个会话的停放作业状态列表（`ask`，`off=True`） | 返回空元组 |
| `handover.log` | `(event, fields)` | 追加交接过程日志（`ask`，`safe=True`） | 忽略不写 |
| `session.sleep_exempt_names` | 无 | 不提示休眠的会话名集合（`ask`，`safe=True`） | 返回 `None`，机器人页不给这个开关 |
| `session.set_sleep_exempt` | 会话名、是否不提示 | 改这份名单（`ask`，`safe=True`） | 什么都不做 |
| `resident.daily_names` | 无 | 每天早上自动交接重启的常驻台 `{名字: agent 标识}`（`ask`，`safe=True`） | 当作一个都没有 |
| `session.sleep_suggested` | 无 | 判断函数 `(row) -> bool`：这一行要不要标「建议休眠」；没有就给 `None`（`ask`，`safe=True`） | 都不标 |
| `session.activity_touch` | `(pane_id)` | 记录会话活跃时间戳（`ask`，`safe=True`） | 忽略不写 |
| `session.private` | `(session_id)` | 这条会话的话不往上级会话转（`ask`，`off=True`，`safe=True`） | 照常转 |
| `settings.panel` | 无 | `{"cat": 设置分类键, "html": HTML, "aliases"?: {词: 搜索别名}, "name"?: 分类名, "after"?: 排在哪类后面}`（`ask_all`）；分类键不在内置的里面时，写了 `name` 就单独成一类 | 该分类不追加内容，空分类自动隐藏 |
| `docs.panel_section` | `(pane, line, bubbles)` | `(讲解页区块 HTML, 有未读, 有讲解页, reveal_body, 讲解页清单)` | 返回空资料五元组（核心保留公司与工作目录） |
| `docs.panel_buttons` | `(pane_id, dot, has, body, items)` | 会话页顶栏方案/打开目录按钮 HTML | 不追加（核心保留资料与产物按钮） |
| `docs.doclink_cards` | `(rendered_html, frm)` | 将正文里的讲解页路径转为阅读器卡片 HTML | 保持原文（落回普通文件卡片） |
| `docs.locate_pinned` | `(item_id)` | 指定文件真实路径或 `None` | 返回 `None` |
| `docs.file_enhance` | `(handler, col, rel, real, data, ctype, embed, chat_url_fn)` | `(data, ctype, csp)`（标已读并注入阅读脚本）或 `None` | 按普通只读文件返回 |
| `docs.pinned_file` | `(handler, item_id, embed)` | 直接通过 `handler.reply` 返回指定文件内容 | 回 404 |
| `docs.author_paths` | `(pane)` | 该会话写出的讲解页路径列表 | 返回空元组 |
| `docs.author_pane_for` | `(pane_id, refresh=True)` | 窗格信息字典或 `None` | 返回 `None` |
| `docs.seen_load` | 无 | 已读记录字典 | 返回 `{}` |
| `docs.seen_unread` | `(key, mt, seen_map)` | 是否未读（bool） | 返回 `False` |
| `docs.reader_url` | `(key)` | 阅读器地址 `/docs/r?doc=...` | 返回 `None`（退回普通文件查看） |
| `warm.caches` | 无 | `[(模块路径, 缓存变量名), ...]`（重启交接预热缓存列表） | 不追加 |
| `warm.wait` | `(timeout)` | 等待插件预热后台线程结束 | 不等待 |
| `keys.group` | 无 | `{"group": 组名（跟已有的同名就接在它末尾）, "rank"?: 位次（默认 50）, "items": [{"id", "label", "keys"?, "app"?, "click"?, "skip_if_attr"?}]}` 或其列表（`ask_all`） | 不追加快捷键组 |
| `nav.dock_btn` | 无 | 导航底部「全部」旁的快捷按钮 HTML（`ask_all`） | 只显示「全部」按钮 |
| `nav.banner_css` | 无 | 顶栏横幅样式字符串（`ask_all`） | 不插入横幅样式 |
| `nav.banner_js` | 无 | 顶栏横幅脚本字符串（`ask_all`） | 不插入横幅脚本 |
| `nav.banner_data` | 无 | 顶栏横幅轮询数据列表（`ask_all`） | 横幅为空并自动收起 |
| `machine.sim_asked` | 无 | 近期被用户查看过的模拟器设备列表（`ask`，`safe=True`） | 返回空列表，空闲清理照常 |
| `machine.preview_start` | 无 | 预览副本开启 `TOWER_PREVIEW_PERF=1` 时启动采集（`ask`，`safe=True`） | 忽略，不启动采集 |
| `radar.worth` | `style`（默认样式字符串） | 热点报告顶部「值得写的」HTML 片段（`ask`） | 报告正文照常显示，不插入该区块 |
| `mcp.tools` | `(server, ctx)` | 向三合一 `tower` MCP 壳登记插件工具，返回可选的 `instructions` 字符串；关掉插件时壳拦截调用并返回「没打开」 | 不追加该插件工具 |
| `mcp.service` | `(fixed, db, scratch, pane_fn, parent_pid)` | 构造供 MCP 工具和关联校验共用的会话服务对象 | 返回 `None`（核心用轻量 roster 兜底） |
| `mcp.transport` | 无 | 构造会话发现传输对象（提供 `snapshot()` / `roster()`） | 返回 `None` |
| `mcp.assignee_resolver` | `(service)` | 返回 `task_add`/`task_assignee` 校验子 pane 归属的解析函数 | 不提供子 pane 归属校验 |
| `sessions.parent_graph` | `(groups, explicit, path, detected)` | 把显式 SID/pane 父子登记与自动检测合并回会话分组 | 跳过显式父子图（只保留原生自动检测） |
| `sessions.inherit_hubs` | `(groups)` | 按最终父子图向下继承会话归属分组 | 不继承 |
| `sessions.pane_parents` | `(path)` | 只读返回当前 `{child_pane: record}` 登记表 | 返回 `{}` |
| `sessions.parent_cache_clear` | 无 | 清除父子登记只读缓存 | 忽略 |
| `peer.deliver` | `(target, sender_pane, sender_name, text, run?)` | 直发信封到目标终端，返回 `(是否提交, 失败原因)` | 返回 `(False, "会话互发消息插件未打开")` |
| `hub.title_map` | 无 | 返回台账未关任务线 `{pane_id: {id, pane, created, title}}` | 返回 `{}`（核心回落 `session_meta` 显示名） |
| `hub.sync_tag` | `body`（`{id, pane, created, tag}`） | 把核心标急同步回台账，返回 `(状态码, json)` | 不同步台账（仅写核心 `session_meta`） |
| `hub.ledger` | 无 | 读整份台账 `{"ok", "error", "tasks"}`（停放页列旧保号行用） | 返回 `None`（没有台账，不列） |
| `hub.by_pane` | 无 | 返回台账未关任务线 `{pane_id: task}` | 返回 `{}` |
| `quota.roles_panel` | `summary` | 返回额度页「派活分工」面板 `{"css", "card", "js"}` | 隐藏「派活分工」标签页 |
| `quota.roles_post` | `body` | 处理 `POST /quota/roles` 保存分工，返回 `(状态码, json)` | 回 404 |
| `git.badge_html` | `(git)` | 会话输入框上方 Git 胶囊 HTML（`ask`，`safe=True`） | 返回空串，不渲染胶囊 |
| `git.session_badge` | `(pane, path, rows=None)` | 会话 Git 摘要与工作树裁决字典（`ask`，`safe=True`） | 返回 `None` |
| `git.info` | `(path, cwd="")` | 按目录读取的 Git 摘要字典（`ask`，`safe=True`） | 返回 `None` |
| `git.session_info` | `(pane, path)` | 会话页脚用的 Git 摘要，不带 Git 徽标的工具返回 `None`（`ask`，`safe=True`） | 返回 `None` |
| `git.warm` | `(pane, path)` | 会话预热时提前刷新 Git 摘要（`ask`，`safe=True`） | 忽略，不预热 |
| `git.get_route` | `(handler, path, pane_fn)` | 处理 `/s/<pane>/gitchanges*` 与 `/s/<pane>/gitlog*`，命中并回复返回 `True` | 返回 `False`（核心回 404） |
| `git.post_route` | `(handler, pid, act, pane)` | 处理 `POST /s/<pane>/gitwt`，命中并回复返回 `True` | 返回 `False`（核心回 404） |
| `git.session_worktree` | `(pane)` | 供 `/open-worktree` 解析会话工作目录，返回 `("ok", cwd)` 或 `("err", (code, msg))` | 返回 `None`（退回直接打开 `pane["cwd"]`） |
| `git.turn_workspace_changes` | `(pane, ms)` | 读取本会话各轮次落盘的工作区变化 `{序号: [diff]}`（`ask`，`safe=True`） | 返回 `{}`（仅显示工具编辑「本轮改动」） |
| `browser.add_tools` | `(server, service)` | 向 Tower MCP 注册 `browser_control` 工具（`ask`，`off=True`，`safe=True`；调用时检查插件开关，关着返回「没打开」） | 不注册该 MCP 工具 |
| `browser.cli_parser` | `(commands)` | 向 `msg.py` 子命令解析器注册 `browser` 子命令（`ask`，`off=True`，`safe=True`） | 不注册该子命令 |
| `browser.cli_run` | `(service, args)` | 执行 `msg.py browser` 子命令（`ask`，`off=True`；插件关着返回「没打开」） | 返回未安装错误字典 |
| `chat.notice` | `(pane, data, tok, guest)` | 夹在对话和输入框之间的提示条 HTML（`ask_all`） | 不显示 |
| `chat.no_waitlist` | `(pane)` | 这个会话的回复里不摆「在等你」卡就给真（`ask`，`safe=True`） | 照常显示 |
| `chat.said` | `(text)` | 这条「你」发的话是插件代发的：`{"text": 去掉记号的正文, "sender": 谁代发, "icon": HTML, "cls": 气泡样式名}`，不是给 `None`（`ask`，`safe=True`） | 按原文显示 |
| `chat.tail` | `(pane, data, tok, guest)` | 拼在会话视图末尾的隐藏模板或弹层 HTML（`ask_all`） | 不追加 |
| `task.render` | `(pane, line, plan=None)` | 会话右栏任务卡 HTML（`ask`，`safe=True`） | 返回空串，右栏不显示任务区 |
| `task.read` | `(pane, line=None)` | 会话任务数据字典 `{"updated","main","goals"}` 或 `None`（`ask`，`safe=True`） | 返回 `None` |
| `task.waits_on_user` | `(goal)` | 等待中的任务是否在等用户本人操作（bool，`ask`，`safe=True`） | 返回 `False` |
| `task.goals_dir` | 无 | 任务数据目录 Path（`ask`，`off=True`，`safe=True`，供接管迁移） | 返回 `None`，跳过迁移 |
| `task.mcp_instructions` | 无 | MCP 合并入口的任务工具使用说明字符串（`ask`，`safe=True`） | 不追加说明 |
| `task.mcp_register` | `(server, resolve, service=None)` | 向 MCP server 注册 `task_*` 工具（`ask`，`off=True`，`safe=True`） | 不注册任务工具 |
| `task.mcp_key` | `(pane_id, session_id)` | 任务存储 key 字符串（`ask`，`off=True`） | 返回 `None` |
| `progress.card` | `(sid, replayed, act=None, turn=None)` | 实时进度卡片数据字典或 `None`（`ask`，`safe=True`） | 返回 `None`，不渲染进度清单 |
| `progress.load` | `(sid)` | 读取实时进度清单文件字典或 `None`（`ask`，`safe=True`） | 返回 `None` |
| `progress.stamp` | `(sid)` | 长轮询指纹片段字符串（`ask`，`safe=True`） | 返回空串 |
| `progress.turn` | `(path)` | 当前轮耗时与清单时刻字典或 `None`（`ask`，`safe=True`） | 返回 `None` |
| `progress.replay` | `(events, whole)` | 从工具事件回放出的清单字典或 `None`（`ask`，`safe=True`） | 返回 `None` |
| `progress.item` | `(content, status, active_form="", owner=None)` | 归一化单条进度项字典或 `None`（`ask`，`safe=True`） | 返回 `None` |
| `progress.owner_panes` | 无 | 子会话名/pane 到忙闲状态字典（`ask`，`safe=True`） | 返回 `{}` |
| `progress.kick` | `(sid, transcript, agent=None)` | 轮末异步触发后台小模型写实时步骤（`ask`，`safe=True`） | 返回 `False`，不触发 |
| `progress.writer_mode` | `(sid=None)` | 实时进度写手模式 `"ds"` 或 `"self"`（`ask`，`safe=True`） | 返回 `"self"` |
| `progress.mcp_instructions` | `(session_id=None)` | MCP 合并入口的实时进度工具说明字符串（`ask`，`safe=True`） | 不追加说明 |
| `progress.mcp_register` | `(server, resolve)` | 向 MCP server 注册 `todo_write` / `todo_read`（`ask`，`off=True`，`safe=True`） | 不注册进度工具 |
| `forecast.html` | 无 | 会话页与看板注入的进度预测样式与轮询脚本 HTML（`ask`，`safe=True`） | 不注入，页面不轮询 `/observer/m` |
| `forecast.form_attrs` | `(pane, guest=False)` | 会话输入框 `<form>` 上的预测锚点属性字符串（`ask`，`safe=True`） | 返回空串 |
| `todo.head` | 无 | 待办事项 markdown 文件头字符串（`ask`，`safe=True`，供提醒插件建文件用） | 返回默认 `# 待办事项\n\n` |
| `todo.items` | 无 | 待办列表 `[(序号, 是否完成, 内容)]`（`ask`，`safe=True`） | 返回空列表 |
| `todo.change` | `(op, idx=None, text="", today=None)` | 增改删待办，返回 bool（`ask`，`safe=True`） | 返回 `False` |
| `todo.post` | `(data)` | 处理待办写请求，返回 `(status, body)`（`ask`，`safe=True`） | 返回 `(404, "not found")` |
| `home.go_redirect` | `(go)` | `/s?go=...` 的 302 跳转目标路径或空串（`ask`，`safe=True`） | 不跳转，正常返回会话首页 |
| `handover.switch_blocked` | `(pane)` | 这个会话不能一键换工具的原因，能换返回空串（`ask`，`safe=True`） | 当作能换 |
| `quota.claude` | `(now=None)` | Claude 5h/7d 额度缓存字典或 `None`（`ask`，`safe=True`） | 返回 `None`，上下文环与状态行不填缓存额度 |
| `quota.agy_for_model` | `(model, now=None)` | 指定模型对应的 Antigravity 额度缓存或 `None`（`ask`，`safe=True`） | 返回 `None`，不显示该组额度 |
| `quota.workbuddy` | 无 | WorkBuddy 额度快照字典或 `{}`（`ask`，`safe=True`） | 返回空字典，不显示积分余额 |
| `quota.line_cost_annotate` | `(groups, now=None)` | 给会话列表分组里的每条线挂 `line_cost`（`ask`，`safe=True`） | 不挂消费与启动时长字段 |
| `quota.line_cost_of` | `(task_id, created, now=None)` | 台账线的 `line_cost` 缓存字典或 `None`（`ask`，`safe=True`） | 返回 `None`，不显示消费金额 |
| `quota.line_cost_pieces` | `(d, now=None)` | `(启动时长, 金额, 分档, tooltip)`（`ask`，`safe=True`） | 返回 `None` |
| `quota.note_live` | `(groups)` | 标记当前仍在线的会话供消耗排行跳转（`ask`，`safe=True`） | 不标记 |
| `wechat.dock_unread` | 无 | `(角标字符串或 None, 说明文字)`（`ask`，`safe=True`） | 返回 `None`，语音提示微信插件未开启 |
| `wechat.overview` | `(query='', limit=10)` | 微信只读概览结果字典（`ask`，`safe=True`） | 返回 `None`，语音提示微信插件未开启 |
| `wechat.format_spoken` | `(result)` | 微信查询结果口播文字（`ask`，`safe=True`） | 返回空串 |
| `feishu.dock_unread` | 无 | `(角标字符串或 None, 说明文字)`（`ask`，`safe=True`） | 返回 `None`，语音提示飞书消息插件未开启 |
| `feishu.overview` | `(limit=8)` | 飞书只读概览结果字典（`ask`，`safe=True`） | 返回 `None`，语音提示飞书消息插件未开启 |
| `feishu.search_messages` | `(query, limit=6)` | 飞书消息搜索结果字典（`ask`，`safe=True`） | 返回 `None`，语音提示飞书消息插件未开启 |
| `feishu.chat_messages` | `(query, limit=6)` | 飞书指定会话最新消息字典（`ask`，`safe=True`） | 返回 `None`，语音提示飞书消息插件未开启 |
| `feishu.format_spoken` | `(result)` | 飞书查询结果口播文字（`ask`，`safe=True`） | 返回空串 |
| `feishu.prepare_send` | `(target, text, identity='user')` | 飞书发送预检与待确认信息字典（`ask`，`safe=True`） | 返回 `None`，语音提示飞书消息插件未开启 |
| `feishu.execute_send` | `(target_kind, target_id, text, idempotency_key, identity, confirmed)` | 确认后执行飞书发送的结果字典（`ask`，出错照抛：半路出错不能当没发） | 返回 `None`，语音拒绝并提示插件未开启 |
| `offload.run` | `(argv, hub, urgent, log)` | 个人会话测试分担到 Windows，返回 `(剩下要在本机跑的命令或 None, 额外环境变量)`（`ask`，`safe=True`） | 返回 `(argv, {})`，直接走本机排队限流 |
| `offload.view` | 无 | 机器状态面板的 Windows 分担与内存快照字典（`ask`，`safe=True`） | 返回 `None`，面板隐藏 Windows 分担与 Windows 页 |
| `offload.action` | `(action, body, run_id, log)` | 处理 `offload_on`/`offload_off`/`offload_limit`/`win_close`，返回 `(状态码, 响应字典)`（`ask`） | 返回 `None`，接口返回 404 |
| `offload.enabled` | 无 | 是否启用 Windows 分担（`ask`，`safe=True`） | 返回 `False` |
| `iosbuild.enabled` | 无 | 是否启用手机 App 安装与签名提醒（`ask`，`safe=True`） | 返回 `False`，机器页隐藏手机证书与续签入口 |

## 事件口（`tell`）

核心或插件只管往外发事件，不管谁收：调 `mirror_plugins.tell(事件名, 数据)`，框架依次调用所有开着且在 `provides` 里登记了 `events.<事件名>` 的插件函数（每个插件收到一份独立浅拷贝字典，返回成功投递的插件数；有插件返回 `False` 或出错时整体返回 `False`，要重试的调用方据此再发，收件方要自己防重复）。

- 没人收就什么都不发生（不导入任何插件）；单个插件抛异常只记日志和 `trouble`，不连累别的插件和调用方；抛 `Refused` 按正常拒绝忽略。
- 绝不阻塞页面请求和钩子：发送网络推送、弹窗、写慢存储等耗时操作必须由收件插件自己放后台线程或脱钩子进程。
- 命令行和钩子进程（没起看板服务、系统自带 Python 3.9）也能直接调，插件的 `events.*` 入口须兼容 Python 3.9 语法且启动轻量。

标准事件名（在 `provides` 中登记 `events.<事件名>`）。目前真正在发的只有 `remind_due` 和 `session_viewed`，会话类的推送由通知插件自己看会话状态判断；其余名字先占好，谁要发就按这张表发：

| 事件名 | 什么时候发 | 常见字段 | 没人收时 |
|---|---|---|---|
| `session_done` | 会话做完（一轮或整任务完成） | `pane_id`、`session_id`、`name`、`text`、`cwd`、`path` | 无事发生 |
| `session_waiting` | 会话等用户拍板（审批、提问、等回复） | `pane_id`、`session_id`、`name`、`kind`、`text`、`path` | 无事发生 |
| `session_viewed` | 用户打开看过一条已停下的会话 | `pane_id` | 无事发生 |
| `session_stuck` | 会话卡住或超时无进展 | `pane_id`、`session_id`、`name`、`reason`、`path` | 无事发生 |
| `session_error` | 会话或常驻任务报错、异常退出/重启 | `pane_id`、`session_id`、`name`、`title`、`body`、`kind`、`path` | 无事发生 |
| `bgtask_done` | 后台任务完成 | `task_id`、`pane_id`、`title`、`status`、`body`、`path` | 无事发生 |
| `remind_due` | 定时提醒或待办提醒到点 | `id`、`title`、`at`、`body`、`kind`、`path` | 页面仍显示提醒，不外推 |
| `notify` | 通用或插件自己的通知（夜间测试、外网通道、TG、插件告警等） | `kind`、`title`、`body`、`path`、`source` | 静默忽略 |

## AI 接入

Tower 自带的几家（Claude Code、Codex、Agy、OpenCode、Pi）算内置：代码各占 `tower_plugins/ai_*` 一个文件夹，坏了只影响自己；不进插件列表，也关不掉。登没登录在「设置 → AI 工具」里看。要接别的 AI 工具，写一个插件，在 `plugin.json` 写：

```json
"ai": {"key": "hello", "module": "tool", "scheme": "hello:"}
```

- `key`：herdr 报的工具名。同一个工具只能有一个插件接。
- `module`：接入口文件，这里是 `tool.py`。核心要用什么能力，就到这个文件里找同名函数。
- `scheme`：记录不是普通文件时才写，如存在数据库里；固定是 `key` 加冒号。会话记录的位置写成 `hello:会话编号`，读、判断有没有新内容都交给下面的 `messages`、`stamp`。
- `plain_send`：可选布尔值，默认 `true`（插件关着时仍允许从网页给终端发普通文字）；写 `false` 时插件关着则拒绝网页发文字并提示打开对应插件。

下面的能力都可以不写，没写、插件关着或坏了，核心都按「不支持」处理，不会拿别的工具的按键去套：会话仍在列表里，仍能看终端画面、发文字。`窗格` 是一个字典，常用 `id`、`sid`、`agent`。

| 名字 | 收到 | 返回 |
|---|---|---|
| `find` | 会话编号 | 记录是一行一条的普通文件时写它：返回文件路径，读法用 Tower 现成的 |
| `locate` | 窗格、会话编号 | 定位记录需要看窗格附加字段（如路径提示）时写它，优先于 `find` |
| `chain` | 路径、根目录、缓存秒数 | 记录是分页段落链时写它：返回链对象，否则给 `None` |
| `candidates` | 根目录 | 列出该工具根目录下的全部候选记录文件路径（跨插件扫描作者等场景用） |
| `backing_file` | 虚拟记录位置 | 虚拟记录源（如回退后的会话）对应的底层记录文件路径，没有给 `None`（供 Git 改动证据扫描） |
| `prepare_plan`、`prepare_pane` | 窗格（`prepare_pane` 多收步骤、运行/休眠/日志函数、重试次数） | 开线派发前清理启动审核面板的演练步骤与执行逻辑 |
| `source` | 窗格 | 记录存在别处（配合 `scheme`）时写它：返回记录的位置，没有给 `None` |
| `messages` | 位置、最多几条 | 对话列表 |
| `stamp` | 位置 | 变了就不同的值，用来判断有没有新内容 |
| `cwd` | 位置 | 会话所在目录 |
| `card` | 窗格、位置、现在时间 | 上下文用量卡片 |
| `status` | 窗格 | 状态行：模型、思考档位、额度 |
| `fill` | 已读出的状态行、窗格、位置 | 状态行从画面上读不全时，补全后的一份 |
| `question` | 窗格 | 正在问用户的问题 |
| `asking` | 窗格、终端画面 | 是不是停在提问上 |
| `ask_screen` | 终端画面 | 画面里认出的提问 |
| `shows` | 终端画面、问题 | 画面上是不是这一题 |
| `answered` | 问题 | 答完了没有 |
| `launch` | 新建会话的内容、现有窗格、执行命令的函数、开窗格的函数 | 新建结果；自己管整个启动过程时写 |
| `start_args` | 无 | 启动命令后面的参数；启动过程用 Tower 现成的就只写它。`launch`、`start_args` 至少有一个，新建会话里才有这个工具 |
| `PROGRAM`、`GUIDE`、`LOGIN` | 常量 | 命令名、官网安装说明的 https 地址、登录用的命令；写了 `PROGRAM`，电脑上没装时新建会话里就不列它 |
| `login` | 无 | 登没登录：`True`、`False`，看不出来给 `None`；只回答有没有，不读出账号和令牌 |
| `input_text` | 终端画面 | 输入框里现在的字，认不出给 `None`；写了它，发送前会核对输入框，也能撤回 |
| `rewind_open`、`rewind_pick`、`rewind_act`、`rewind_cancel` | 窗格（`pick`/`act` 多收选中项） | 回退的打开、选定、确认动作、退出，返回 `(状态码, 内容)`；`rewind_act` 可省（缺省复用 `rewind_pick`） |
| `slash` | 窗格 | 可用的指令 |
| `started` | 位置、挑选函数 | 它派出过的会话 |
| `line` | 会话编号、目录、额度提醒线 | 终端状态行文字 |
| `board`、`session_start` | 无 | 自己的钩子在一轮结束、刚启动时调用，把结果记到看板、记下会话号 |
| `sid` | 窗格号、herdr 报的会话号 | 会话号由工具自己生成、herdr 报不出时写它；插件关着时认不出是哪条会话，只能在终端发文字 |
| `live_sid` | 窗格号 | 这个窗格里眼下真正在跑的会话号，不看任务台账；语音和接管会话用 |
| `new_session` | 起始时间、一段文字 | 刚启动的会话还没报会话号时，按记录内容找到它 |
| `root` | 无 | 记录所在的总目录，换了目录就重新找 |
| `mine` | 记录文件 | 这份记录是不是自己的格式；写了它，下面几项和 `AGENTS` 才会按文件来问 |
| `cwd_stamp` | 记录文件 | 目录记在另一个文件里时写它，返回那个文件的变动标记 |
| `latest` | 记录文件 | 最近一次用的模型和档位，接管会话时用 |
| `model_args` | 模型、档位 | 按指定模型启动时的参数，一键开线和派活用 |
| `resume_args` | 会话号、模型、档位 | 恢复停放会话的启动参数 |
| `mode` | 终端画面 | 当前权限模式 `{"mode", "label"}` |
| `status_bar` | 终端画面各行 | 从底栏读出的模型、档位、额度 |
| `busy` | 终端画面 | 会话是不是在跑 |
| `receipt` | 记录文件、发送记录、比对函数、空正文的标记、已认领的位置 | 在记录里认出刚发的那条，返回 `(要更新的字段, 是不是整条对上)` |
| `receipt_waiting` | 记录文件、当前字节长度、比对函数、已证实集合 | 发送前记录队列中等待的同文条目（可选） |
| `bg_state`、`bg_footer`、`bg_run` | 窗格 | 长命令转后台提示识别、底栏后台计数、执行转后台动作 |
| `composer_disabled` | 终端画面 | 输入框眼下是否被禁用（如停在回退浏览），返回 bool |
| `model_name` | 记录文件 | 从记录文件读出模型名（子会话卡片展示用） |
| `title_sid` | 窗格元数据 | `agent_session` 为空时从终端标题兜底提取会话号 |
| `with_profile` | 启动参数 | 本机配了默认 profile 就带上，换工具时用 |
| `rewind_edit` | 窗格、消息哈希、核对当前窗格的函数 | 按消息身份回退编辑，返回 `(状态码, 内容)` |
| `merge_sessions` | 窗格列表、分组列表 | 并入非终端来源（如桌面端）的活跃会话 |
| `desktop_post`、`desktop_send`、`desktop_stop`、`desktop_approval`、`desktop_input`、`wait_stamp`、`form_attrs`、`desktop_menu` | 窗格及各自动作参数 | 桌面端会话的原生路由、发送、停止、审批、输入提示、长轮询戳、表单属性与菜单项 |
| `cheap_model` | 无（或常量 `CHEAP_MODEL`） | 核心未配小模型设置时，该 AI 工具最便宜的模型配置 `{"url", "model", "key"?}` 或 `None`；不给就不跑、不猜 |

另外可以写几个常量：`NO_STOP`（不能从网页停，写给用户看的原因；不写就是能停，网页会替用户按一下 Esc）、`REVIEW_KEY`（多题确认页按哪个键提交）、`FIRST_MESSAGE`（新建时必须有首条消息）、`MODEL_NOTE`（新建时显示的模型说明）、`TITLE`（新建列表里显示的名字，不写用插件名）、`ORDER`（新建列表排序权重，默认 50，小的在前）、`LIKE_CLAUDE = True`（确认框、选项和指令跟 Claude Code 一样，直接用 Tower 现成的读法）、`STEADY = True`（记录文件建好就不挪位置，少扫几次目录）、`KEYS = True`（网页可以替用户按 Esc、方向键这类按键）、`SEND_NOW_KEY = True`（在跑时支持 `ctrl+enter` 立即发送）、`QUEUE`（一个模块：终端能把排队消息整批退回输入框的才写，给出退回按键 `KEY` 和 `box`、`waiting`、`mark`、`given` 四个读法，网页就会在排队消息旁显示编辑和删除；写法见 `tower_plugins/ai_pi/waitline.py`）、`ASKS = True`（提问写在记录里、格式跟 Claude Code 一样）、`FREE_TEXT_ASK = True`（支持实测过的提问框自由输入按键驱动）、`WAIT_ATTACH = True`（发附件后等待终端占位出现）、`CLEAR_UNSENT = True`（未提交时自动清输入框残留）、`NO_SESSION_ID = True`（herdr 报不出会话号）、`NOT_READY`（启动后没就绪时给用户看的原因）、`NO_5H = True`（状态行不显示 5h 额度）、`BG_FOREGROUND = True`（在跑时转后台算前台不显示后台按钮）、`VIRTUAL_PREFIX`（部分会话切到虚拟记录源时的前缀，如 `"codex-canonical:"`）。

还有两项是整个文件：`SWITCH`（网页切模型和档位，写法照 `ai_agy/switch.py`；有 `snapshot`、`restore` 的，切完会把全局默认改回原样；有 `LIST_COMMAND`、`parse_list` 的，菜单里的模型问工具自己要）和 `AGENTS`（它派出的子代理，照 `ai_agy/subagents.py`）。

现成的例子：记录在数据库里、自己管启动的看 `tower_plugins/ai_opencode/`；记录是普通文件、大多用现成读法的看 `tower_plugins/ai_pi/`；底栏、指令、切模型、子代理都自己一套的看 `tower_plugins/ai_agy/`。
