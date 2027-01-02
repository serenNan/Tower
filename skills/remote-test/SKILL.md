---
name: remote-test
description: 测试前用公共远程测试 preflight 静态判断 heavy/light/unsupported/unknown；bcrypt、Office、浏览器、长耗时目标：个人会话优先派 Windows，工作会话优先本机、负载高才派。必须显式当前 repo、完整分类清单，Windows 关闭/忙/离线或接近 CPU 上限时改在 Mac 本地跑；已派出的不在 Mac 重跑。
---

# 远程重测试

先看会话分类：

- 工作会话：先在本机跑（`tower-test`）；本机负载超过 20，才派 Windows。
- 个人会话：优先 Windows。Tower 的测试由 `tower-test` 自动送，不用自己派；用不了才回本机。

执行测试前先调用 `preflight(repo="当前任务真实绝对根路径", test="tests/x.py::test_x")`。
它只读批准的静态规则及完整远端历史，不在 Mac import/collect 目标。

- `heavy`：在哪跑按上面的会话分类；派 Windows 只通过公共 `test`。
- `light`：已批准规则明确秒级且无重依赖，可在 Mac 跑。
- `unsupported`：平台或环境不兼容，报告缺项，不能靠 skip 验证。
- `unknown`：可以显式保守选择 remote；需完整输入和获批 profile。若要认定 light，先申请补注册规则，不能先在 Mac 试跑判重。

公共 MCP 必须来自用户配置目录 `remote-test/versions/<版本>` 的独立工具副本，禁止指向 main 或临时开发 worktree。
每次调用仍显式提供当前任务的 repo；不读旧 `TOWER_REMOTE_TEST_REPO`，不修改宿主配置来切换源码。

## 派测与查询

1. 查 `status()`：有效 `enabled=true`、GUI 心跳健康、无 active/reservation，且 `cpu_actual`（有则看）离 `cpu_percent` 上限还有 10 个点以上才派；否则这次用 `tower-test` 在 Mac 本地跑（见全局规则「重测试分担到 Windows」）。不自己开开关、不改额度；用户说过口令后才可调 `enable`（见下节）。
2. `test(repo, test, sources, configs, fixtures, timeout=300, request_id="")`：
   - **git 同步项目**（配置里登记成 git 同步的业务仓库）：只传 `repo` 和一个 `test`（.py 或 nodeid），**不要传 sources/configs/fixtures**（传了返回 `git_mode_no_sources`）。Windows 按当前提交 + 未提交改动 + 未被忽略的未跟踪文件自动检出。未跟踪文件名带 secret/token/key/account 等会整单拒绝（`untracked_rejected`），把它加进 .gitignore、删掉或提交后再派，或改在 Mac 本地跑。多个测试文件分多次 `test`。
   - **快照项目**（tower）：源码、配置、数据分开显式列全。test 文件、包 init、各级 conftest 和生效 pytest 配置必须包含；目录仅按注册白名单展开。不传凭证、链接、本地状态。
3. 工具快速返回 `accepted/preparing` 和 `request_id`；扫描、上传、运行由 MCP 后台拥有。按同一 id 调 `result(request_id, wait=0..5)`。单次工具取消不停止后台，显式停止用 `stop_current_task(reason)`。
4. 仅完整身份及报告核验成功的 `passed/ok=true` 才可报告全部通过；原样报告真实计数、pytest 原退出码和非绿 code。0 passed、任何 skip/xfail/xpass、deselect、缺插件及缺附件都不能报绿。不重试到绿。

`disabled/busy/offline` 就改在 Mac 本地跑，回报说明原因。提交后断线是 `transport_unknown/ran=null`，只能按原 id 查，不新建请求重派、不退回 Mac。
停止会关闭接单并请求终止整个进程树；只有 `stopped=true` 才确认结束，重新接单须 Windows 用户勾选。

## 说「打开分担 / 关闭分担」

- 口令固定：用户在输入框说含「**打开分担**」的话，宿主 hook 落一枚授权（5 分钟内有效、只能用一次，文件在 `~/Library/Application Support/remote-test/grants/`，审计 `audit.jsonl`）。整句含「不/别/没/吗/?/怎么/会不会」不算（防「别打开分担」「说打开分担会怎样？」误触发）。随后调 `enable()` 才会远程置位；没授权返回 `not_authorized`，不连 Windows。模型不得自己编口令、不得在用户没说时调 `enable`。
- 「**关闭分担**」直接调 `disable(reason)`，不需要授权，已关闭返回 `already_disabled`。
- `enable` 返回 `grant_source`（宿主、会话前缀、原话摘录），回报时原样告诉用户是哪句话开的。CPU 档位沿用 Windows 上次保存值，远程不改额度。
- 可能的拒绝：`gui_required`（Windows 分担窗口没在跑：请用户打开窗口，可最小化，别关闭；窗口常驻只来自当前用户启动项，装不装另行授权）、`manual_off_wins`（用户在 Windows 手动关过，比授权新，须重新说口令）。
- GUI 重启会把开关抹回关闭，需重新说口令；这是既有「新实例默认关」，不是 bug。
- **可用宿主：仅 Claude、Codex，且须先装好 UserPromptSubmit hook（未装等于不可用）**。OpenCode、pi 未接入，只能回 Windows 勾选。TG、语音前台转来的话不是输入框原话，不产生授权，须用户在终端自己说。
- **局限**：hook 只防误开，不防恶意。同一 OS 用户下，模型理论上能自己写授权文件；靠审计（`audit.jsonl`、Windows `actions.jsonl`、`enable` 返回的原话摘录）事后核对。不是安全边界。
- **不在本机制内**：非 pytest 负载（eval 脚本、批量导出、任意命令行任务）。现有通道只认 manifest + pytest nodeid，要远程跑别的需另立 change。

## CLI

从已批准独立工具副本运行（示例 repo 必须替换为当前任务根）：

```sh
python3 -m tower_app.remote_test remote preflight tests/test_x.py --repo /absolute/current/worktree
python3 -m tower_app.remote_test remote run tests/test_x.py --repo /absolute/current/worktree \
  --source package/__init__.py --source package/x.py --source tests/__init__.py \
  --config pytest.ini --fixture tests/data/example.json --timeout 300 --wait
python3 -m tower_app.remote_test remote result --request-id '<原id>' --wait
python3 -m tower_app.remote_test remote enable    # 同样要求有效授权
python3 -m tower_app.remote_test remote disable --reason '用户说关闭分担'
```

CLI run 必须 `--wait` 持有进程及主 SSH lease；短命 CLI 不假装仍有后台任务。MCP 进程退出会关闭控制通道，Windows 最迟按 client lease 收尾。

## 接入与边界

未注册项目返回 `unregistered_project`：先单独批准 common-dir、真实 worktree 祖先目录、四类白名单、Windows profile/插件/工具和 heavy 规则。安装公共 MCP 不代表所有项目已接入。
三宿主配置安装、Windows 更新、业务仓库接入分别授权。安装前运行 `remote install-plan` 看具体路径、diff 和备份；当前命令只预览，不安装。
在跑会话须重载 MCP 或新建会话，并实际列出八个工具、调用 preflight/status 才算接入；未验收写“未接入/待重载”。
Skill 是模型遵守的选择层；受控入口强制注册、manifest、身份和额度。当前没有跨宿主全局 hook，无法阻止直接终端、嵌套 shell、Python API 或未接入宿主本地执行 pytest。未来 hook 须单独批准、逐宿主证明接口与覆盖范围。

只执行信任测试；Job Object 是资源限制，快照只读是防误写，均不是恶意代码安全沙箱。双遍扫描发现通常并发编辑，不保证跨文件同一时刻原子快照；严格场景暂停编辑再派。

控制器只保留私有 Python 命名空间 `_tower_remote_test_controller_v2`：输入不得为该名字的 `.py` 或位于同名目录（含 src 布局、Windows 大小写变体）；普通 `remote_test` 业务包允许测试。冲突报 unsupported_environment，先单独评估隔离方案，不静默执行/本地回退；其他包名与非 Python fixture 不受影响。

公共服务器只用 **`tower-remote-test-v2`**。旧项目 `remote-test` 仍可能指向 main，不能用于新版派测。重载/新会话后核 status 的 server_alias、client_controller_file/client_tool_version 和 Windows controller_file/tool_version/protocol；未确认则写“未接入/待重载”。新版独立 alias 不受旧项目同名 remote-test 覆盖；旧入口退役另行审批，不让模型手改项目配置。
