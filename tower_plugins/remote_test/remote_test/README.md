# Windows 远程测试控制器 v2

公共 MCP 采用版本化独立工具副本，测试源码每次显式传当前 repo。工具强制注册、真实 worktree 校验、分类白名单 manifest、Windows 重算、受限完整报告及 CPU/内存额度。仅 SSH 退出 0 不代表通过。

## 本地入口

```sh
python3 -m tower_app.remote_test remote status
python3 -m tower_app.remote_test remote preflight tests/test_x.py --repo /absolute/current/worktree
python3 -m tower_app.remote_test remote run tests/test_x.py --repo /absolute/current/worktree \
  --source package/__init__.py --source package/x.py --source tests/__init__.py \
  --config pytest.ini --timeout 300 --wait
python3 -m tower_app.remote_test remote result --request-id '<原id>' --wait
python3 -m tower_app.remote_test remote stop --reason '停止本轮'
python3 -m tower_app.remote_test remote actions
python3 -m tower_app.remote_test remote install-plan
```

示例只是参数形式；项目注册必须独立批准。CLI 不提供旧 `prepare/run --archive` 旁路；run 缺 repo 或 `--wait` 拒绝。不会读 cwd/旧环境变量默认 main，不自动注册/装依赖/本地重跑。

## 公共 MCP

`status`、`preflight(repo,test)`、`test(repo,test,sources,configs=[],fixtures=[],timeout=300,request_id='')`、`result(request_id,wait=0..5)`、`stop_current_task(reason)`、`actions(limit)`。

test 首先持久化 preparing/id，把扫描打包、预留、上传和执行交给 MCP 进程后台；每进程一个非终态槽。扫描/64MiB上传均不阻塞单次工具。主 SSH stdin 每2秒续约，单次调用结束或取消不关闭它；MCP 退出关闭通道，Windows client lease 10秒。CLI `--wait` 使用同一编排器。

本地私有账本位于 `~/Library/Application Support/remote-test/state`。先登记 $TEMP 路径/归属 token，再建立 staging；reserve 发送前原子持久 `reserve_sent=true` 和60秒发送窗口。恢复只查询原 id：未发送为 client_lost/false；权威 no_record、完整保留覆盖且远端超过发送窗口+5分钟才可确认 reservation_expired/false；其他情况 unknown/null，不假称未执行。已登记 TEMP 仅在 owner 锁释放后清理，失败标 cleanup_pending。

`preflight` 只读已批准静态规则/工具/依赖声明及同项目和 profile_revision 的完整真实远端历史，不 import/collect 目标。unknown 可保守 remote，light 须批准规则。完整结果先核协议/request_id/三digest，再完整下载 manifest/report 分页核 hash、来源身份及 pytest 分类。

## Windows 内部通道

私有 `channel` stdin 接收 reserve、heartbeat、execute JSON 帧；reserve 返回内部 token/upload_path 后才 scp，execute 后才解包。stdout 仅 JSON 控制结果，日志不是事实。`result --request-id` 与受限 attachment 分页用于恢复，无自动重派。

工具在 `D:\Tools\AI-Tools\remote_test`，新增状态在 `remote-test-state/{incoming,snapshots,runs,results}`；缓存不可作为 cwd，run 使用独立复制。旧 `D:\Projects\Tower-remote-test` 只读保留，不迁移或删除。Windows 用户控制默认关闭的20/50/80%及固定2GiB；GUI失联5秒停止、关闭窗口请求收尾。仅停止确认后才 `stopped=true`。

## 安装、逐项目接入与验证

[接入审批清单](integration-plan.md) 列具体路径、候选 profile/白名单和审批顺序。`remote install-plan` 只输出三宿主配置及 Skill diff/备份和独立安装副本路径，不写宿主配置、不联网、不改业务仓库。安装格式候选不能证明宿主已加载；在跑会话须重载或新会话后实际列工具、调用 preflight/status，分别记已验证/未接入。

当前 Skill 是选择层，受控入口是执行层；没有全局 hook。直接终端、嵌套 shell、Python API、未接入宿主均可能绕过。未来 hook 独立审批且必须逐宿主验证覆盖，不承诺全局硬拦截。

```sh
python3 -m unittest tests.test_remote_test_orchestrator tests.test_remote_test_client tests.test_remote_test_mcp
```

本地 mock 仅证明控制协议/失败分支，不替代 Windows Job、sshd断管/睡眠、真实浏览器/Office、三宿主长任务和业务项目接入验收；这些均须后续独立授权。字节双遍扫描不保证跨文件原子时刻，只执行信任的测试。

## 可审批安装包

`remote install-plan` 现在仅在 `$TEMP` 生成审批 bundle：`plan.json` 给逐项绝对 source/target/SHA256、精确配置 diff、原配置备份及内容 hash、实际 MCP 解释器 probe、封存版本副本和 apply/rollback 命令；`seal.sha256` 校验计划，`payload/inventory.json` 核源码完整性。不会安装到真实 home。批准前人工核清单及 diff；批准后才执行包内所列命令。

三宿主配置启动的是包内 `launch.sh`：一层约 1.7MB 的 bash 外壳，打招呼、列工具用装机时存好的固定答案回；第一次真用到工具才原地换成 `launch.py`（约 15MB）。改了工具清单或说明文字要重新出包，外壳里的答案才会跟着变。未完任务的恢复也推迟到这一刻。

安装函数用独立锁与写前内容 hash 守卫；配置已变化即拒绝。回退只还原与本包 after hash 一致的自有修改，保留无关配置，遇并发变更停止；备份原字节可核对。版本目录不覆盖已有不同内容，源码只读封存；启动先校文件清单和模块 `__file__`，缺副本直接拒绝，不回落开发 checkout。普通文件系统 CAS 检查与 replace 之间不能阻止不遵守锁的外部编辑器，审批后仍须避免同时编辑配置。

Windows 更新审批包由 `deployment_plan.build(temp_root, version=...)` 生成，只生成文件包与批准清单，不执行部署。Mac 通道改调 Windows 稳定 `remote_test/launch.py`，缺入口报不可用，不兼容回退旧 `-m remote_test`。

通道 reserve 的 manifest 限16MiB，其余元数据限64KiB；有界 UTF-8读取先拒绝超限再预留。10,000文件请求可超过256KiB；256KiB仅是结果 envelope 上限。

`_tower_remote_test_controller_v2` 是控制器保留的私有 Python 命名空间；所选 Python 输入不得命名为 `_tower_remote_test_controller_v2.py` 或位于同名目录，包含 src 布局和 Windows 大小写变体。普通 `remote_test` 业务包允许测试。冲突返回 unsupported_environment，须先单独评估隔离，不静默运行或本地回退；其他包名和非 Python fixture 不受此项影响。

公共 server alias 为 `tower-remote-test-v2`，与仓库历史项目级 `remote-test` 分开，避免全局入口被旧项目配置遮蔽。dry-run 列三个已知 Tower 项目配置的旧入口待退役，不自动修改它们；若已存在新版同名项目 alias 则拒绝计划并要求精确迁移。实际接入须重载后核 status 的两端控制器路径及版本。
