"""仅生成待审批的 Windows 启动器及切换/回退命令，不执行它们。"""
LAUNCHER = '''"""Fixed controller entry; installed only after explicit approval."""
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import runpy
import sys

ROOT = Path(r"D:\\Tools\\AI-Tools\\remote_test")
if Path(__file__).resolve() != (ROOT / "launch.py").resolve():
    raise SystemExit("unexpected launcher path")
selection = json.loads((ROOT / "active-version.json").read_text("utf-8"))
version = selection["version"]
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version):
    raise SystemExit("invalid controller version")
base = ROOT / "versions" / version
inventory_path = base / "files.json"
raw = inventory_path.read_bytes()
if hashlib.sha256(raw).hexdigest() != selection["inventory_sha256"]:
    raise SystemExit("controller inventory mismatch")
inventory = json.loads(raw)
expected = {item["path"]: item for item in inventory}
package = base / "remote_test"
actual = set()
for path in package.rglob("*"):
    if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
        raise SystemExit("controller reparse point rejected")
    if path.is_file():
        relative = path.relative_to(base).as_posix()
        actual.add(relative)
        item = expected.get(relative)
        if not item or path.stat().st_size != item["size"]:
            raise SystemExit("controller inventory mismatch")
        if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            raise SystemExit("controller byte mismatch")
if actual != set(expected):
    raise SystemExit("controller file set mismatch")
os.environ["TOWER_REMOTE_TEST_TOOL_VERSION"] = version
os.environ["PYTHONPATH"] = str(base)
os.environ["PYTHONSAFEPATH"] = "1"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.dont_write_bytecode = True
sys.path.insert(0, str(base))
module = importlib.import_module("remote_test")
if Path(module.__file__).resolve() != (package / "__init__.py").resolve():
    raise SystemExit("controller import shadowed")
protocol = importlib.import_module("remote_test.protocol")
if protocol.VERSION != 2 or selection["protocol"] != 2:
    raise SystemExit("unsupported controller protocol")
runpy.run_module("remote_test", run_name="__main__")
'''

CMD = ('@echo off\r\n'
       'set "PYTHONPATH="\r\n'
       'set "PYTHONSAFEPATH=1"\r\n'
       '"C:\\Python312\\pythonw.exe" -I -P -X utf8 '
       '"D:\\Tools\\AI-Tools\\remote_test\\launch.py" gui %*\r\n')


def commands(version, archive_sha256):
    """PowerShell 文本仅供审批；参数由 builder 限制到内部版本和 SHA。"""
    return f'''# 禁止直接整段执行；先批准包、核对旧任务 stopped=true，再按阶段执行。
$ErrorActionPreference = 'Stop'
$tools = 'D:\\Tools\\AI-Tools'
$root = Join-Path $tools 'remote_test'
$version = '{version}'
$archive = Join-Path $root ('incoming-update-' + $version + '.zip')
$stage = Join-Path $root ('staging\\' + $version)
$backup = Join-Path $root ('backups\\' + $version)
# 授权后才将本地 controller-update.zip 复制到 $archive。不得下载或安装依赖。
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash.ToLowerInvariant() -ne '{archive_sha256}') {{ throw 'archive SHA256 mismatch' }}
if (Test-Path -LiteralPath $stage) {{ throw 'stage already exists' }}
Expand-Archive -LiteralPath $archive -DestinationPath $stage
# 必须先用旧入口 stop，并核实 stopped=true、worker已释放、旧GUI正常退出。
$oldStop = & 'C:\\Python312\\python.exe' -I -P -X utf8 -c "import json,pathlib,sys;sys.path.insert(0,r'D:\\Tools\\AI-Tools');import remote_test;assert pathlib.Path(remote_test.__file__).resolve()==pathlib.Path(r'D:\\Tools\\AI-Tools\\remote_test\\__init__.py').resolve();from remote_test import policy;p=policy.stop(reason='approved controller update',wait=5) if hasattr(policy,'stop') else dict(policy.update(stop=True),stopped=False,code='stop_requested',reason='legacy_has_no_stop_ack');print(json.dumps(p))"
if ($LASTEXITCODE -ne 0 -or (($oldStop | ConvertFrom-Json).stopped -ne $true)) {{ throw 'old controller stop unconfirmed' }}
# 若旧policy只有update(stop=True)，只写取消代次并返回stop_requested，以上guard必须暂停。
# 须人工用原生Job/完整进程树及worker锁确认清零后，才能经审批继续；无匹配GUI进程不能证明后代清零。
# stopped=true之外，还须人工核Windows原生进程树无后代、worker锁已释放、关闭旧GUI。
# 旧root模块尚未覆盖；禁止以新协议解析旧status，禁止杀不明PID。
# GUI关闭前不要切版本；核实任务及其子孙进程已清零后才进入以下备份/切换。
if (Test-Path -LiteralPath $backup) {{ throw 'backup already exists' }}
New-Item -ItemType Directory -Path $backup | Out-Null
$paths = @('remote_test\\launch.py','remote_test\\active-version.json','remote_test\\policy.json','为 Mac 分担测试.cmd')
$present = @()
foreach ($relative in $paths) {{
    $original = Join-Path $tools $relative
    if (Test-Path -LiteralPath $original) {{
        $saved = Join-Path $backup $relative
        New-Item -ItemType Directory -Force -Path (Split-Path $saved) | Out-Null
        Copy-Item -LiteralPath $original -Destination $saved
        $present += $relative
    }}
}}
ConvertTo-Json -InputObject @($present) -Compress | Set-Content -Encoding UTF8 -LiteralPath (Join-Path $backup 'present.json')
# 只新增不可变版本目录，旧控制器.py、registry.json、状态、快照、结果均保留。
$destination = Join-Path $root ('versions\\' + $version)
if (Test-Path -LiteralPath $destination) {{ throw 'version already exists' }}
New-Item -ItemType Directory -Force -Path (Split-Path $destination) | Out-Null
Copy-Item -LiteralPath (Join-Path $stage ('remote_test\\versions\\' + $version)) -Destination $destination -Recurse
Copy-Item -LiteralPath (Join-Path $stage 'remote_test\\launch.py') -Destination (Join-Path $root 'launch.py')
# 旧policy已备份；本次新schema默认关闭。registry.template.json只供批准，不覆盖真实注册表。
Copy-Item -LiteralPath (Join-Path $stage 'remote_test\\policy.default.json') -Destination (Join-Path $root 'policy.json')
Copy-Item -LiteralPath (Join-Path $stage 'remote_test\\active-version.json') -Destination (Join-Path $root 'active-version.next.json')
Move-Item -LiteralPath (Join-Path $root 'active-version.next.json') -Destination (Join-Path $root 'active-version.json') -Force
Copy-Item -LiteralPath (Join-Path $stage '为 Mac 分担测试.cmd') -Destination (Join-Path $tools '为 Mac 分担测试.cmd')
# 桌面快捷方式目标保持原cmd，不创建/改写桌面；新入口必须绝对路径，禁止cwd的-m remote_test。
& 'C:\\Python312\\python.exe' -I -P -X utf8 (Join-Path $root 'launch.py') status
# status必须显示protocol=2、tool_version、controller_file；未注册/协议错配拒绝，默认enabled=false。
# 经独立注册审批后才写真实registry.json；手动旧快捷方式打开GUI，仍默认关闭。
# rollback：先用新入口stop确认stopped=true并正常关闭新GUI，然后恢复本次覆盖的四项。
# 不删除results/snapshots/runs，不对旧业务源码目录做任何操作。
$present = @(Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $backup 'present.json') | ConvertFrom-Json)
foreach ($relative in $paths) {{
    $target = Join-Path $tools $relative
    if ($present -contains $relative) {{
        Copy-Item -LiteralPath (Join-Path $backup $relative) -Destination $target -Force
    }} elseif (Test-Path -LiteralPath $target) {{
        Remove-Item -LiteralPath $target
    }}
}}
# 旧cmd恢复后由用户重新打开；版本目录/证据保留，清理另行批准。
'''
