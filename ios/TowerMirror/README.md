# Tower（iOS 与原生 Mac App）

SwiftUI + WKWebView，把 Mac 上的镜像服务（`mirror_server.py`，端口 8792）包成一个真 App。iPhone / iPad 通用，iOS 17+；原生 Mac 版 macOS 14+，只用系统框架。

## iPhone 分享文件

升级后先在 Tower 打开一次会话列表。系统分享菜单选「存到 Tower」，搜索或点选会话后回到 Tower，解锁后会自动追加到指定草稿。选「用 Tower 打开」则在应用内选会话。不会自动发送。列表来自上次打开的 Tower，最长保留一天。没有列表时可稍后在 Tower 选择。会话已关闭或身份不符时保留文件供重选。

每次一个非空文件，最大 20 MiB，最多暂存 10 个。未导入的副本满 24 小时后下次检查时清理。加入草稿后与普通附件一样，刷新页面前请先发送。签名时 TowerShare 与主应用需要使用同一个 App Group。

## 第一次安装（免费 Apple ID，7 天重装一次）

1. 装依赖并生成工程（工程已提交，可跳过；改了 `project.yml` 才需要）：
   ```bash
   brew install xcodegen && cd ios/TowerMirror && Scripts/project.sh --public
   ```
2. 打开工程：
   ```bash
   open ios/TowerMirror/TowerMirror.xcodeproj
   ```
3. Xcode → Settings → Accounts，登录你的 Apple ID。
4. 把 `Local.xcconfig.example` 复制成 `Local.xcconfig`，填好团队号；或在工程 TowerMirror → Signing & Capabilities：Team 选「Personal Team」，Bundle Identifier 如被占用，改成 `com.<你的名字>.towermirror`。
5. iPhone / iPad 用数据线连 Mac（或 Xcode → Window → Devices and Simulators 勾选「Connect via network」走同一 Wi-Fi 配对）。设备上点「信任此电脑」。
6. 设备打开「设置 → 隐私与安全性 → 开发者模式」，开启并重启。
7. Xcode 顶部选你的设备，点 Run。
8. 首次打开 App 前：「设置 → 通用 → VPN 与设备管理」，信任你的开发者账号。
9. 7 天后证书过期：Xcode 里再点一次 Run 即可重装。

命令行编译验证（需已装 iOS 平台/模拟器运行时）：
```bash
cd ios/TowerMirror
xcodebuild -project TowerMirror.xcodeproj -scheme TowerMirror -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' build CODE_SIGNING_ALLOWED=NO
xcodebuild -project TowerMirror.xcodeproj -scheme TowerMirror -sdk iphoneos -destination 'generic/platform=iOS' build CODE_SIGNING_ALLOWED=NO
```

### 附加功能

自己用的功能可以不放进仓库：写一个 `@objc(TowerExtras)` 的类，遵循 `Sources/iOS/AppExtras.swift` 里的 `AppExtras`，和它的 `project.yml`（要加的源码、权限、小组件）一起放在主仓库的 `.local/private/ios/`。`Scripts/project.sh` 会把两边叠成 `TowerOwn.xcodeproj`（不进仓库）；没有这个目录就用仓库里的工程，其余功能照常。自动续签走同一个脚本。带了附加功能的电脑，手动往手机上装也要用 `TowerOwn.xcodeproj`，用仓库里那份会装成不带的；并在 `.local/tower.env` 写 `TOWER_IOS_EXTRAS=1`，附加源码找不到时续签会报错停下。

播种公网地址与令牌（免手输）：启动参数 `-TOWER_SEED_SERVER <地址>`、`-TOWER_SEED_TOKEN <令牌>`（或同名环境变量），非空才生效；地址放到最前并成为当前使用地址，令牌存 Keychain：
```bash
xcrun devicectl device process launch --device <设备> <bundle id> -TOWER_SEED_SERVER "$(cat .local/tunnel-url)" -TOWER_SEED_TOKEN "$(cat .local/tunnel-token)"
```

### 手机上的听写模型

说完的一句先在手机上听：iPhone 17 起用千问小号，更早的用 X-ASR；没送模型、没听成就交给电脑。库和模型都不进仓库，放 `~/Library/Application Support/Tower/voice-asr/`，换电脑时按下表重新下：

| 放哪 | 从哪来 | 校验 |
|---|---|---|
| `ios-lib/sherpa-onnx.xcframework`、`ios-lib/onnxruntime.xcframework` | sherpa-onnx 发布页 `sherpa-onnx-v1.13.4-ios-no-tts.tar.bz2`（再旧的认不了 X-ASR，一听就闪退） | sha256 `dcc5f174…73b1a` |
| `phone/xasr/`：`encoder.onnx` `decoder.onnx` `joiner.onnx` `tokens.txt` `bpe.vocab` | sherpa-onnx 模型页 `sherpa-onnx-x-asr-zipformer-transducer-zh-en-punct-int8-2026-06-03.tar.bz2`，前三个改成短名；`bpe.vocab` 由包里的 `bpe.model` 导出，一行一个「字、制表符、分数」 | sha256 `5d02c36d7b44…` |
| `phone/qwen/`：四个 `.mlmodelc`、`config.json`、`vocab.json` `merges.txt` `tokenizer_config.json` | Hugging Face `aufklarer/Qwen3-ASR-CoreML`，后三个取自 `Qwen/Qwen3-ASR-0.6B` | — |
| 两个文件夹里各一份 `silero_vad.onnx` | sherpa-onnx 模型页 | — |

装机脚本装完 App 会把合适的那份送进手机，已经有的不重送；单独送：`python3 -m tower_plugins.ios_build.ios_voice_model <UDID> <机型号>`。删了 App 模型也没了，要重送。

## Mac 版（原生 macOS，TowerMac target）

使用 AppKit + SwiftUI，默认连 `http://127.0.0.1:8792`（本机地址排第一）。窗口可缩放，最小 400x600，首次打开 1400x900。Mac 上没有震动；解锁开启时走 Touch ID / 登录密码（默认关）。iOS 的 TowerMirror target 不再支持 Mac Catalyst。

合并后的 Mac 构建流程（只生成产物，不安装、不启动 App）：

```bash
cd ios/TowerMirror
bash Scripts/build-chromium.sh
```

产物为 `ios/TowerMirror/build/chromium/Tower.app`（相对仓库根目录），正式 bundle id 为 `com.serennan.towermirror`。安装由组长合并时处理；退出旧版后执行：

```bash
cd ios/TowerMirror
bash Scripts/build-chromium.sh --install
```

脚本做四件事：取出自己编的内核并核对校验和（见下面「内核自己编」）、编译 CEF 胶水层与 Chromium 桥、用 Release 构建并装好框架与四个子进程 helper、逐层重签并做结构自检。构建完默认拉起内嵌浏览器实测页面加载、脚本求值、加载态、页内查找（含环绕双向）、并发求值与内容区像素，任何一项不通就非零退出；自检用本机临时端口起的固定页面，不访问外网，离线也能跑。像素自检走真实面板路径、加载整页纯色页后抓窗口截图比对中心颜色——前几项只看标题与求值，网页「加载成功但内容区整片黑」时只有它拦得住；它需要已登录的图形会话（屏幕锁着、纯 SSH 里抓不到像素会如实失败）。确实要跳过运行时自检时加 `--no-verify`。

要点：

- 内核是 Chromium（CEF 156）。右侧浏览器走 Chromium，主网页仍是 WebKit。
- 内核自己编：官方成品不带 H.264、AAC，B 站、抖音这类网站放不了视频，这两样只能编进去，没有开关可补。用 `Scripts/build-cef.sh` 依次跑 `sync`、`build`、`pack`，官方源码一行不改，只多开两个编译开关；要约 100GB 临时空间、几个小时，断了重跑会接着做，做完可以把 `~/Library/Caches/tower-cef/src.noindex` 删掉。成品在 `~/Library/Caches/tower-cef/`，另存一份在主仓库 `.local/cef/`。
  - 换内核版本：改 `build-cef.sh` 开头三行，重编一遍，再把它打印的名字、校验和写进 `build-chromium.sh`（官方同版的校验和也一起换）。等不及就 `build-chromium.sh --stock` 先用官方成品，只是放不了视频。
  - 网站登录按内核版本各存一份，换版本后第一次启动会把上一版的带过来；旧的留着，退回旧版还能用。装上之前别在旧版开着时直接打开 `build/` 里的 App：它会提前把登录复制走，之后在旧版里新登的就带不过来了。
  - 带这两样的内核只装在自己电脑上，别往外发（有专利授权）。
- 内核在程序启动第一步就装好（平时约 20 毫秒，换新版后第一次约 2.5 秒），不要挪回「第一次开网页时」：它会接管全进程的内存分配，那时别的线程正在释放内存就会整个闪退。
- 不能再用 `xcodebuild -scheme TowerMac` 直接出正式包：那样只会得到 WebKit 调试壳，功能与正式包不一致。
- 脚本会用 `security find-identity` 挑第一个 codesigning 身份，也可用 `TOWER_CODESIGN_IDENTITY` 指定。框架、helper、主程序必须同 Team 同签，否则硬化运行时下会被拒载。
- 网页要和在 Chrome 里打开一样：
  - 身份用内核自己的 `Chrome/版本号`，不要设 `user_agent_product`——它会整个顶替掉 Chrome 字样，网站认不出就拦下。语言列表全局和每个登录空间都要设，请求头和网页脚本读到的才一致；没选公司的临时空间等于无痕，两边都只给第一种语言。
  - 网页的新窗口由内核直接建在新标签里，和原网页保持联系（登录回跳、提交到新窗口、先开空白页再写都要用）。用户点开的切到前台，会话 AI 点开的、按着 Command 点的留在后台；网页关掉窗口就回到打开它的那一页。
  - 下载直接存进「下载」目录，重名加序号，右上角提示，点一下在访达里显示。网站自带的账号密码框、PDF 预览、证书警告里的「继续前往」都可用；后台标签里的网站要登录，切过去会再弹一次。
  - 打不开时的说明、右键菜单等内核文字跟系统语言走；右键点链接可在新标签页打开或复制地址。
  - 白底网页由内核直接画成深色，一出来就是深的；网站自己支持深色的不动，网页自己读到的颜色也不变。内核只看单个颜色，不看字底下是什么，`BrowserDarkPage` 给它补三件事：黄按钮、灰表头、深色页头、铺满的图片连底带字保持原样；深色的标志、图表、横条、深蓝小图标（内核只换 64 以内的矢量图和灰黑小图标）反成浅的，反不了的垫白底；网站没写的字色、输入框底色补回网页本来的。盖在视频、照片上的透明小框（弹幕、特效、弹窗）不垫白底，里外还要算成一样的深浅，不然内核会在中间垫一张不透明的底，整块变白或变黑。内核的阈值写死在里面调不了；别的网站嵌进来的框架在另一个进程，要单独通知（`Darken`）；系统是浅色时另外告诉网页「用户要深色」，系统是深色时不说，免得自带深色的网站打印成黑底；正在编辑的正文不加标记，照它自己的写法套样式。改了这几处就跑 `verify_agent_input.py` 的 `dark` 步骤：规则跟着内核版本走，别的浏览器上测过不算。
  - 网页点全屏由 `BrowserTheater` 占满整块屏幕，把网页视图搬过去、退出再搬回来；按 Esc、网页自己退出、切回主窗口、网页刷新都会退回原处。会话 AI 操作时点到的只铺满右侧，不占用户的屏幕；用户全屏看着的标签，会话 AI 动不了。
  - 仍有差别：不带版权保护组件（Widevine），Netflix 和部分付费剧集放不了；浏览器品牌只报 Chromium，不冒充 Google Chrome；点邮件地址不会打开邮件 App。
- CEF SDK 只有 arm64 切片，构建固定 `ARCHS=arm64`。
- 像素自检退 2 表示「自己拿不到窗口像素」（锁屏、无图形会话、截图被拒），构建脚本只跳过这一项、不挡安装；只有真抓到像素却不是洋红才算黑屏失败；接着还会放一小段 HDR 视频，看整页和视频那块都在不在。
- 网页由显卡来画，但要关掉 `RemoteCoreAnimationAPI` 和 `CoreAnimationHDRUnderlays`：内核平时让显卡进程把图层直接挂到窗口上，嵌在我们的窗口里（macOS 27 + Apple M5）时窗口收不到——网页加载成功、标题也对，右侧却整片空白。关掉前一个，每帧把画布交给窗口，画面就出来了；窗口一帧只收一块画布，HDR 视频默认会单独占一层，那块变空洞、整页也常跟着没，所以后一个也要关。同一份代码跑 `--verify-chromium-pixels`（内容区中心色，洋红=正常）和放 1080p60：

  | 画法 | 出不出画面 | 占满屏幕（1920×1080、两倍像素） |
  | --- | --- | --- |
  | 显卡画，关掉这两个（现在用的） | 4/4 洋红 | 每秒 60 帧、不丢，几个进程加起来约 0.2 个核 |
  | 显卡画，什么都不关 | 4/4 不出 | — |
  | 处理器画（`--disable-gpu-compositing`） | 4/4 洋红 | 每秒只显示 25–28 帧，加起来约 1.3 个核 |

  `TOWER_CHROMIUM_GPU_COMPOSITING=0` 退回处理器画，只认这一个值。右侧又变空白时，先看这两个开关还在不在：它们是内核自己的，升级可能拿掉，打包时的像素自检会拦住。
- 网站登录用系统钥匙串里 Tower 自己的钥匙锁着（「钥匙串访问」里叫「Tower 内置浏览器」，条目 `TowerWeb Safe Storage`），只授权给 Tower。内核原来找的 `Chromium Safe Storage` 本机所有 Chromium 共用、命令行也读得到，所以打包时用 `Scripts/rename_keychain_item.py` 原地改名。启动内核前把还用老口令锁着的换成自己的（`BrowserLock`），原样留一份 `Cookies.before-lock`，下次启动删；还没换过时，钥匙取不到、资料正被占用、写不进磁盘或包没有开发者签名，都照旧用内核写死的口令（`--use-mock-keychain`），什么都不动；换过以后一直用自己的钥匙。自检的一次性目录不碰钥匙串。
- 正式运行时启动参数不传给内核（免得别的程序带着远程调试口启动 Tower 读走登录），只有 `--verify-chromium-*` 自检收。

- 签名：只用个人免费团队 `ABCDE12345`（Xcode 自动签 Apple Development 证书，需已在 Xcode 登录该 Apple ID）。证书过期（约 1 年）后 App 打不开，重新构建并安装；签名报错时加 `-allowProvisioningUpdates`。
- 深链：`open "towermirror://open?path=<编码后的路径>"`，path 必须 URL 编码，只放行 `/`、`/s`、`/docs` 及 `/s/` `/f/` `/docs/` 前缀。App 没开会冷启动并打开那一页，已开着在原窗口跳转。讲解页例：`/docs/r?doc=<栏目/文件名，整体编码>` 再整体编码一次。`~/.local/bin/open-in-board` 已改走这条，没装 `~/Applications/Tower.app` 才退回 Chrome 网页应用。
- Mac 壳不开 App Sandbox：内嵌 Chromium 的多进程要在 Mach 服务上交换句柄，沙盒下会被内核拒绝，页面上不来。`TowerMac.entitlements` 只保留联网与 JIT 两项最小权限（由 `project.yml` 生成）。
- 数据目录随沙盒一起变：不再重定向到 `~/Library/Containers/<bundle id>/Data`，直接用 `~/Library`。首次以新构建启动会一次性搬移登录态和导入目录（`SandboxDataMigration`），缓存不搬。

定时提醒的 Mac 系统通知需要安装本次新构建，并正常打开一次 Tower，允许系统通知。
镜像服务的提醒线程通过固定路径 `~/Applications/Tower.app/Contents/MacOS/Tower`
调用 `--reminder-notify <JSON>` 无窗口辅助模式；辅助模式不请求权限，不创建网页、窗口或常驻服务。
收到系统接受调度的回执后辅助进程退出，App 没开时通知仍由系统投递。
点击通知由主 App 的通知 delegate 打开对应会话；未关联会话的提醒打开 `/todo`。
通知点击附带经过校验的 `reminder` 和 `reminder_at` 查询参数，网页使用现有 CSRF 接口确认该次到期提醒，使其他端弹框同步消失；旧通知不确认稍后提醒后的新一次到期。
辅助模式有 7 秒上限，Python 调用有 10 秒上限；未授权、旧 App 或失败不记作已通知，留给提醒线程重试。
桥通过 `Info.plist` 的 `TowerReminderNotifyVersion=1` 识别新 App，避免旧 App 被误启动。
编译与纯逻辑测试不会弹通知；通知外观、系统权限和点击冷启动需安装后在真实桌面验证。

## 交互说明

### 会话 AI 操作网页（Mac Chromium 版）

会话 AI 用 Tower 的 `browser_control` 操作本会话选中的网页，直接说任务即可，例如「把件数改成 34，保存草稿，刷新后核对」。操作在后台进行：不占用键盘鼠标，不抢会话输入框的焦点，不碰剪贴板；会话没显示在 Mac 上，或从没在 Mac 上点开过，也能用。网页标签栏显示「收回控制」时点一下就停用，之后要点「允许 AI」才恢复；停用期间 AI 又想操作，网页上方和聊天卡片会出现「允许」，并写明什么时候停的；AI 归还或十分钟没有新操作会自动结束。控制期间网页四周有蓝色边光，底部提示条写着正在做什么；十几秒没有下一步就收成右下角的小按钮，边光变淡，不挡网页，下次操作时再展开。

- **读**：`snapshot` 返回控件、当前值、能否输入和公司登录空间，网页组件（含封闭组件）内部也能读；同名的勾选框和按钮带上所在那一行的文字；最多 400 项，多了用 `text` 筛选。`screenshot` 把图片存到 `~/.tower-browser/shots/`（留一天、最多 40 张），图上像素就是点击坐标。
- **改**：`fill` 全选替换并读回；`clear` 清空；`select` 选原生、联想和自绘下拉，只选唯一匹配的，否则返回候选；`click`、`hover` 用 `ref` 或坐标；`press` 只支持导航类按键和全选、撤销；`scroll` 滚动。
- **传文件**：`upload` 把本机文件交给网页的上传按钮，不弹系统选文件框；隐藏文件、`~/Library`、钥匙和凭据类文件、像记着账号密码的表格和文档、看不出内容的 Numbers 表格、Tower 的账号文件不传，确实要传的由你自己在网页上选。AI 直接点上传按钮时也不弹框，会提示它改用 `upload`。
- **连做**：`steps` 一次交一串动作按顺序做，遇错即停，填的被网页改了样会在点击、按键前停下来核对；`select` 打全名搜不到会换短词再搜，仍只选和全名对得上的。
- **等与换页**：`wait`、`wait_gone` 等文字出现或消失；`navigate`、`new_tab`、`back`、`forward`、`reload` 返回实际网址；`tabs`、`tab` 查看和切换标签。换页或重新 `snapshot` 后旧 `ref` 失效。
- **下载**：点了会下载的按钮或直接打开下载链接，返回 `downloaded`，里面是存好的文件路径；没下完先给 `downloading`，之后读取时补报；断了给 `download_failed`。只为下载弹出的新标签下完自己关掉。没接管时用户自己下的不告诉会话 AI。
- **登录**：会话 AI 用你存过的账号登录网站，看不到密码。第一次要登录时网页上方出现「存账号」，点它填一次账号密码；以后要改、要删，在地址栏点右键（或按 ⌘⇧D）打开「公司、账号与常用站…」，点钥匙。账号存在这台 Mac 的钥匙串里，每个公司登录空间、每个网站一份，换了公司、网站、端口都不会拿去用。8090 系统直接用已选的账号文件，公司框一起填。密码填过之后，网页把它显示成明文、写进正文、弹窗、网址或别的框，换到新窗口、别的会话里看也一样，会话 AI 读到的和截到的都是遮住的，直到退出 Tower。同一份账号半小时最多填三次密码（打到一半停下的也算），免得被锁；你重新存过就重新算。验证码、滑块仍由你自己填。
- **真人验证**：网站拦下来要滑块或勾选时返回 `verify`，由用户在右侧网页里自己完成，会话 AI 不代做也不反复刷新。
- **公司**：`company` 列出或切换公司登录空间。没选公司时每次读取都会提醒：用的是临时空间（登录不保留）或默认登录空间。
- **旧会话**：工具清单里没有 `browser_control` 时，用 `python3 bin/msg.py browser <动作> [--ref …] [--text …] [--url …] [--x … --y …]`，身份核对相同。
- **换了会话**：同一个窗口 `/clear`、`/resume` 或另开会话后自动跟着换；上一个会话在这里留着网页的，要用户点「允许 AI」才接手。
- **用不了时看提示**：「还没接上本会话」是 Mac 上的 Tower 没开、窗口关了或没连上服务；「Tower 锁着」要用户解锁；「AI 操作已停用」要用户点「允许」（聊天里、网页上方）或「允许 AI」；「暂时连不上 Tower 服务」多半是服务在重启，控制还在，过几秒重新读取就能接着做。

密码、验证码、口令和银行卡字段只标 `sensitive`，不返回值和选项，不接受填写和会改内容的按键（登录密码只能用上面的「登录」由 Tower 代填）；截图时这些字段、正文里回显的同一个值，以及其他网站的内嵌框架都留白。其他输入框的当前值会给到会话 AI。网页弹出确认框、网站自带的账号密码框、选整个文件夹都要用户自己操作。提交、支付、删除等由会话 AI 先问用户。页面里其他网站的内嵌框架读不到，截图里也看不到，需要用户自己操作。授权按本机当前用户隔离，不是对同一系统账户下不可信本机程序的安全沙箱。提示未确认时先核对页面，避免重复提交。

原生集成自检（隔离构建、临时目录、模拟会话、自建页面，不连正式看板），在仓库根目录运行：

- 接管、收回、切换与活动卡：`tower-test --solo -- python3 ios/TowerMirror/ChromiumPilot/verify_agent.py ios/TowerMirror/build/chromium/Tower.app/Contents/MacOS/Tower`
- 读取、输入、下拉、保存刷新、后台并行、焦点：同上，脚本换成 `verify_agent_input.py`；后面可加步骤名只跑一段，几段可以同时跑（`saving` 要和 `editing` 一起选）。
- 登录上锁、从 Chrome 带登录、书签跟随：`tower-test --solo -- python3 ios/TowerMirror/ChromiumPilot/verify_logins.py ios/TowerMirror/build/chromium/Tower.app`。用假 Chrome、假登录，复制一份包、换成单独的测试钥匙，不碰用户的 Chrome 和正在用的钥匙。
- 重装后存过的网站账号还能用、能改、能删，不弹窗：`ios/TowerMirror/ChromiumPilot/verify_keychain.sh`，几秒钟，不用出包；改了存账号的代码就跑一次。

### 从 Chrome 带登录和书签（Mac Chromium 版）

- **带登录**：第一次打开右侧浏览器时问一次「可以把 Chrome 里的登录带过来」；以后在地址栏点右键（或按 ⌘⇧D）打开「公司、账号与常用站…」，点「从 Chrome 带登录过来…」，可以重复带。每家公司从自己对应的 Chrome 身份带（对应关系在 `~/Library/Application Support/TowerProfileHistory/profiles.json`），互不混用。系统会弹框要这台 Mac 的开机密码，Tower 看不到密码，点「允许」只管这一次。
- **系统开关**：macOS 27 起默认不让别的程序读 Chrome 存的东西，也不弹框问，书签和登录都读不到。要在系统设置「隐私与安全性 → 文件与文件夹」里展开 Tower、打开「Google Chrome」，开一次就行，不用重启。没打开时提示行会说明并带到那一页，打开后自己接着带。
- **怎么取舍**：按网站整份换成 Chrome 的；Tower 里登得更全的（Chrome 有的都有，还多）整份留着。防爬虫发的通行记录绑着原来的浏览器，不带。写完读回来核对，没写全的网站不清旧登录；只报几家公司、几个网站，登录内容不显示、不进日志；会话 AI 没有读登录的命令。
- **带不过来的**：把登录放在网页存储里的少数网站、没勾「记住我」只留在 Chrome 内存里的，要重新登一次；Google 等认浏览器的也可能要重登。两边是同一次登录，一边退出另一边也会掉。
- **书签**：书签栏只读 Chrome 默认身份的书签栏，在 Chrome 里改了两秒内跟上，每家公司都一样。「把当前页加入常用站」仍存在 Tower 自己这里，不改 Chrome。手机读不到电脑里的 Chrome，由 Mac 上的 Tower 送：一分钟看一次，书签变了就送进每台已配对的 iPhone / iPad，手机下次打开浏览器时显示；手机不在同一网络就每十分钟再试，新配对的一小时内补上，Tower 重开会重送一次。没送到先看 `/usr/bin/log show --last 1h --predicate 'category == "PhoneBookmarks"'`。

网页没人看得见时不再画：窗口收起、切到别的桌面或被全挡住十秒后停，露出来马上接着画，键盘焦点还在原处（期间点开了会话输入框就不抢）；切标签、关掉查找框后键盘直接回到网页；收起右侧浏览器、切到别的会话立即停。会话 AI 控制期间照常工作，归还后停。

### 其他交互

- **服务器地址**：仓库里不放真实地址。默认地址来自构建时的 `Local.xcconfig`（复制 `Local.xcconfig.example`，不进仓库）里的 `TOWER_DEFAULT_SERVERS`（空格或逗号分隔的 `host:port`，写进 Info.plist 的 `TowerDefaultServers`）；没配则为空，到设置页自己填。Mac 版另内置 `http://127.0.0.1:8792`。Bonjour 名用 Mac 的 `LocalHostName` + `.local`，`LocalHostName` 改了要同步改设置里的地址，服务端 Host 白名单自动认 `<LocalHostName>.local`。ATS 对 `ts.net` 及其子域放行 HTTP（覆盖任意 tailnet 的 MagicDNS 名）。启动和回前台时并发探测 `/manifest.webmanifest`（2 秒超时），先通的先用；当前地址仍通就不换。都不通显示「连不上 Mac」页：重试、打开 Tailscale、设置；一个地址都没有时该页会提示去设置里添加。
  - **ATS（明文 HTTP）**：`NSAllowsLocalNetworking` 不覆盖 Tailscale 的 100.64/10 地址，不放行会被拦（-1022）。仓库里不写具体主机，`Local.xcconfig` 的 `TOWER_ATS_HOSTS`（空格或逗号分隔的主机名/IP，不带端口）由构建后脚本 `Scripts/inject-ats-hosts.sh` 写成产物 Info.plist 的 `NSExceptionDomains`（每个主机 `NSExceptionAllowsInsecureHTTPLoads=true`），只放行列出的具体主机。
  - **旧版默认地址迁移**：`TOWER_LEGACY_DEFAULT_SERVERS`（可选）与 App 里已存的地址列表完全相同时换成新默认；没配则不迁移，已存地址原样保留。
  - **合并前必须就位**：`com.tower.ios-reinstall` 会自动重装 App，`Local.xcconfig` 要在合并前放进主仓库 `ios/TowerMirror/`，否则装出来的 App 没有默认地址、Tailscale 被 ATS 拦。
- **设置入口**：App 不再在网页上盖悬浮按钮。启动后由 `WebScripts` 往网页注入入口，点了经 `tower` 桥（`type:"settings"`）打开原生设置页：对话页放进 ⋯ 菜单（「App 设置」），看板首页放在顶栏右侧（齿轮图标）；网页结构变了找不到挂点就静默跳过。另有：「连不上」页的设置按钮；外接键盘 ⌘,。
- **设置内容**：候选地址（可增删改）、当前使用的地址、Face ID 锁（默认关）、清除网页缓存。
- **Face ID 锁**：开启后冷启动、离开超过 5 分钟回来时验证；失败显示锁屏和「解锁」按钮。设备没设密码时视为通过。
- **加载反馈**：顶部细进度条；首次加载中央菊花，不白屏。
- **断线**：使用中请求失败或系统网络断开，顶部出橙色横幅「连接已断开，正在重连…」，每 3 秒重探两个地址，恢复后自动切到能通的地址并刷新当前页，横幅消失；不弹整页错误。
- **启动落点**：打开 App 一律进会话列表，不再被上次那个会话强行定位；关窗再开、换服务器也不回上次那个会话，只有深链/`-TOWER_RUNTIME_PATH` 才精确跳转。沿用当前位置的只有刷新与回前台（刷新当前页，不改落点）。点左栏某个会话进去后，返回列表会退回那条列表历史，按后退或重开也落在列表，不会回到刚才的会话。回前台超过 30 秒自动刷新当前页。
- **返回**：左边缘右滑返回上一页（网页 pushState 的会话切换也在历史里）；没有可返回时不触发。下拉刷新。
- **键盘快捷键（iPad）**：⌘R 刷新、⌘[ 返回、⌘] 前进、⌘, 设置、⌘⇧B 开关会话右侧浏览器。布局随分屏、台前调度、旋转自适应（网页自己处理 safe-area，WKWebView 不加内边距）。
- **去网页味**：注入 CSS 关掉点击高亮、按钮/链接的长按菜单与选中、双击缩放；输入框和正文仍可选中复制；关闭链接预览。
- **震动**（1 秒内不重复）：确认卡出现（warning）、点确认选项/停止（light）、提交发送（success）。网页也可发 `webkit.messageHandlers.tower.postMessage({type:"haptic",style:"success|warning|light"})`。
- **外链**：同源镜像链接保持原行为；其他 http(s) 在右侧独立浏览器打开。主镜像的其他 scheme 仍交系统，右侧浏览器拒绝所有非 http(s) / about:blank 导航。
- **右侧浏览器**：仅 Tower.app 会话页顶栏显示图标，点击或 ⌘⇧B 开关；原生分栏会缩窄主网页，拖动分隔条调整宽度并记住。顶部支持网址/Google 搜索、后退、前进、刷新、系统浏览器打开和关闭；窄面板可横向滚动工具条。常用站默认空，「+」加入当前页，长按或右键删除。iOS 网址按 pane id 保存，切会话恢复网址并清除导航历史；Mac 在同一公司内切会话保留标签组；切公司保留未过期活标签与导航历史，其他公司闲置超过 15 分钟时释放网页，返回按保存状态恢复。普通网页和 iPad Safari 不创建入口、不拦外链。
- **浏览器隔离**：右侧单独创建 WKWebView/configuration，不装 Tower user script 或 message handler，不带 TowerApp UA；iOS 的 `target=_blank` 在面板本页打开，Mac 则在来源公司的后台新标签打开。网页桥接只发 `{type:"browser",op:"toggle"|"open",url?,pane}`，原生校验镜像主 frame 来源、当前会话和 http(s) URL。镜像主页面数据存储与服务端安全校验保持原样。
- **Mac 公司浏览器**：公司下拉选择独立登录存储；每家公司和「默认」各有标签组。组内共享登录、各标签保留独立导航与缩放；恢复保存列表时只创建并加载选中标签，其他页选中才加载。网址列表、当前标签及缩放按公司在内存立即更新，0.3 秒防抖后后台写 UserDefaults，正常退出排空保存；重启或闲置回收后恢复网址，无需恢复历史。公司常用站后台读取并解析看板 `GET /tenant-sites`（主仓库 `.local/tenant-sites.json`，可用 `TOWER_TENANT_SITES_FILE` 覆盖）；首次同步后 10 分钟内重复显示不再请求，重新授权账号可强制同步；接口不可用时按已授权账号文件的公司生成 8090 入口，公司站点与原收藏合并为地址栏下方的书签栏，放不下进入末尾「»」菜单；「+」添加收藏，书签右键或溢出子菜单可打开/删除收藏。公司与账号标题可省略，下拉菜单保留全文，长文案不撑大面板。
- **Mac 标签页与快捷键**：标签栏位于地址栏上方，支持点击、关闭和末尾「+」新建；命令点击/中键链接及新窗口进入当前来源公司的后台标签，关闭最后一页会留下新空白页；正常新导航清旧标题，实际空标题按网址显示，网站真实 title 保持原样。仅浏览器或其地址/查找框有焦点时接管快捷键：⌘T/W 新建/关闭，⌘1…8 选序号、⌘9 最后，⌃Tab/⌃⇧Tab 前后切换，⌘R 刷新，⌘[/⌘] 导航，⌘L 选中地址，⌘F 页内查找，⌘+/⌘-/⌘0 当前页缩放；左侧会话和其他应用保留原按键。
- **Mac 自动登录**：首次打开先展开面板，再选择 `tenant-accounts.json`。自动填写提交只允许当前公司选中标签、面板可见、窗口为前台；地址栏确认/候选选择、书签/公司常用站的显式打开，只有本次匹配公司 8090 导航及同链重定向到登录页才有意图。恢复旧页、后台标签、公司切换、网页自身跳转与加载结束后的 SPA 改址不授予意图，只显示红条「检测到登录页，点“登录”自动填写」。若当前已是匹配的已完成登录文档，再次显式打开同一地址或配置的公司入口会直接确认当前文档，省去根壳重载与 SPA didFinish 依赖；其他目标仍正常导航。新「登录」不重置每家公司本次运行一次的限制；人工「重试」保留明确重置次数的例外。切页/公司/账号、隐藏、失焦或开始其他导航立即撤销等待；异步探测、凭据读取及提交前复验。失败即停；账号文件按钮可重新授权，密码只在有效提交时读取，不缓存、不复制。
- **Mac 地址联想**：首次选择 Chrome 目录后立即强制后台同步；普通显示距上次开始至少 10 分钟才后台同步其 Default、Profile 1…7 的 History 及其 WAL/journal（尚未合入主库的记录文件）临时副本；按网址或标题包含匹配，依访问次数、最近时间排序；聚焦地址栏输入命中即显示候选，异步读完会刷新当前输入，选择后才访问。读取计数或固定错误阶段可见，不记录网址、标题或输入内容。时钟按钮可重选目录并强制同步；读取失败也节流，不读取 Chrome 登录数据。两处授权用只读 security-scoped bookmark 保存，取消授权仍可手动浏览。iOS 不引入公司切换或自动登录。
- **浏览器呈现**：入口和 Mac 收起按钮使用系统 globe。Mac 打开浏览器时保留左侧会话列表，临时收起 Git 栏。左右两条分隔线都可拖动。窗口不足以容纳分栏时会扩宽，点全屏按钮后，左上角的圆形三横线按钮可切换会话，旁边的「会话」按钮直接打开或收起当前聊天浮窗。浮窗标题栏可拖动，边缘和四角可调大小。切换会话会恢复各自的全幅和浮窗开关；这两项在本次运行期间记忆。分栏时把左栏拖到底或把右侧浏览器拉宽，会话列表收成圆形三横线按钮，点开即选会话。iPhone 默认从底部弹出，占可用高度的 85%，点击工具栏「全屏」铺满，再点「弹窗」恢复；点露出的会话区域，浏览器收到底部按钮，点回后保留原网页；关闭后下次默认弹窗。iPad 横向 compact 全幅，regular 保持分栏。
- **Mac 镜像字号**：正文固定为 16px × 用户既有字号倍率，分栏缩放与地址栏聚焦不再改变字号；原 `100vw` 公式在提交 `6ddc546` 已存在，此次不改普通网页、iOS 或外站浏览器的字体。
- **深色模式**：背景、加载页、错误页、锁屏都跟随系统。
- **通知跳转（towermirror://）**：App 注册了 `towermirror://open?path=/s/w2M%3ApBH`，点开直接进 App 里对应页面。path 须以 `/` 开头，只放行 `/`、`/s`、`/f/`、`/docs` 前缀，其余忽略；拼到当前选中的服务器地址后加载。冷启动会等地址探测完再加载，后台唤醒立即跳。Bark 推送带 `url=towermirror://open?path=...` 参数，点开通知就进 App；需要在 Bark App 里允许打开 URL（点通知跳转链接）。
- **一按就说话**：系统控件「语音助手」（iOS 18 起）按一下打开 App 就开始听，和点圆钮一样；要先解锁手机，App 上着锁就等解锁，一分钟内没好不算数。锁屏底部：长按锁屏 →「自定」→ 锁定屏幕 → 点掉手电筒或相机 → 加「语音助手」。侧边按钮（15 Pro 起）：「设置 → 操作按钮 → 控制」里选它。没有侧边按钮的：在「快捷指令」里用「跟语音助手说话」建一条，再到「设置 → 辅助功能 → 触控 → 轻点背面」选它。
- **识别**：UA 追加 `TowerApp/1.0`，网页以后可据此区分。

## 目录

- `project.yml`：XcodeGen 配置（含 Info.plist 键、ATS 例外、测试 target）
- `Config/Base.xcconfig`：构建配置，`TOWER_DEFAULT_SERVERS`、`TOWER_ATS_HOSTS`、`TOWER_LEGACY_DEFAULT_SERVERS` 默认为空，可选 include `../Local.xcconfig`
- `Scripts/inject-ats-hosts.sh`：构建后把 `TOWER_ATS_HOSTS` 写成 ATS 例外（签名在所有构建阶段之后，不破坏签名）
- `Local.xcconfig.example`：本机默认地址、ATS 主机、旧版默认地址的模板，复制为 `Local.xcconfig` 填自己的
- `Sources/Shared/`：共用状态、设置、网络探测、网页脚本与消息桥、浏览器存储、解锁及 SwiftUI 视图
- `Sources/iOS/`：iOS 入口、UIKit 网页与浏览器控制器、震动
- `Sources/Mac/`：Mac 入口、AppKit 网页与分栏浏览器、窗口、菜单快捷键及文件选择
- `Resources/Assets.xcassets`：图标 1024（由 `mirror_pwa.py` 的 512 图放大）
- `Tests/`：地址选择、外链分类与深链白名单、浏览器地址规整/白名单、分会话存取/常用站/宽度的单元测试

浏览器编译验证（仓库根目录执行，只在临时目录构建，不安装、不启动 App）：
```bash
xcodebuild -project ios/TowerMirror/TowerMirror.xcodeproj -scheme TowerMac -destination 'platform=macOS' -derivedDataPath "${TMPDIR%/}/tower-browser-dd" -jobs 2 build-for-testing
NO_COLOR=1 python3 -m unittest discover -s tests -t . -p 'test_mirror_*.py'
```
Mac XCTest 会启动使用正式 bundle id 的测试宿主；退出正在运行的 Tower 后，才把 `build-for-testing` 改为 `build test` 执行。iOS XCTest 使用 TowerMirror scheme 和 iOS 模拟器目的地。
签名不可用时加 `CODE_SIGNING_ALLOWED=NO` 验证编译；受限环境的嵌套编译插件沙箱报错时，可额外加 `OTHER_SWIFT_FLAGS='$(inherited) -disable-sandbox'`。这两个参数只用于本地验证，不写进工程签名配置。
