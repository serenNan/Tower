# Tower 访客助手

分享会话的访客装上它后，会话里的 AI 能在访客本机同意下读写文件、跑命令、打开和操控软件。服务端见 `tower_plugins/share/bridge_helper.py`、`bridge_ops.py`。

## 结构

- `src-tauri/src/core/`：不依赖界面、都有单测
  - `scope` 文件范围（多文件夹 / 整台电脑、符号链接、密钥文件）；`fsops` 读写搜索与差异备份；`text` 编码
  - `exec` 跑命令（超时、64KB 上限、Windows 作业对象 / Mac 进程组整树结束）
  - `policy` 何时必须弹框；`consent` 同意框队列（5 分钟超时按拒绝）
  - `link` 唤起链接与信任域名；`client` 与 Tower 的往来；`session` 任务分派与操作记录
  - `cua` 随包 cua-driver：软件操控走受限清单，网页走标准模式 + 规则文件
- `src-tauri/src/app.rs` 配对、连接、轮询、紧急停止；`lib.rs` Tauri 接线；`src/` 纯 HTML/JS 界面

## 开发

```bash
cd src-tauri && cargo test --lib            # 单测（Windows 与 Mac 都要跑）
cargo run --example headless <base> <配对码> <文件夹>   # 无界面联调（调试版信任 127.0.0.1）
```

## 出安装包与便携版

```bash
npm install
python3 build.py mac               # 安装版；Windows 上：python build.py windows
python3 build.py mac-portable      # 免安装便携版；Windows 上：python build.py windows-portable
```

便携版不写系统深链注册表、不启程序内自动更新，运行临时目录放在系统临时目录，关闭窗口即自动断开、吊销服务端钥匙并清理临时目录；访客从分享页复制配对码粘贴即可连接。

`build.py` 先用 `fetch_cua.py` 下载固定版本的 cua-driver 并校验 SHA256，再把本机分享公网域名（或 `TOWER_HELPER_HOSTS`）编进安装包；只有这些域名能唤起配对。下载页地址写 `.local/tower.env` 的 `TOWER_HELPER_DOWNLOAD`（https），分享页才显示下载链接。

第三方许可：`licenses/cua-driver/`（MIT），随包复制进安装包。

## 发新版（访客程序内更新）

1. 改代码，把 `src-tauri/tauri.conf.json` 的 `version` 加一（例如 0.2.0 → 0.2.1），可在主仓库 `.local/dist/notes-<版本>.txt` 写一句更新说明。
2. Mac 上跑 `python3 build.py mac`，Windows 上跑 `python3 build.py windows`（都要带签名私钥，见下）；安装包、更新包和 `.sig` 会放进 `.local/dist/`，Windows 出的包拷回 Tower 那台的 `.local/dist/`。
3. 访客的小软件启动时和每 6 小时问一次 Tower，有新版就提示「更新并重启」，点了才下载、验签、安装。

签名私钥在主仓库 `.local/visitor-helper-updater.key`（不进仓库），公钥写在 `tauri.conf.json`。私钥丢了就只能让访客手动重装一次换了新公钥的版本。
