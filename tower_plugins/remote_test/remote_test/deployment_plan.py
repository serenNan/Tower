"""生成本地 TEMP 审批包与精确 Windows 更新计划；从不连接或修改 Windows。"""
import hashlib
import json
import re
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from . import deployment_templates, policy

TOOLS = PureWindowsPath(r'D:\Tools\AI-Tools')
MAX_BYTES = 64 * 1024 * 1024


def _json(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf-8')


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _record(path,data):
    return {'path':path,'size':len(data),'sha256':_hash(data)}


def _package(source):
    result={}
    for path in sorted(source.rglob('*.py')):
        if '__pycache__' in path.parts:
            continue
        if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400:
            raise ValueError('controller source links are forbidden')
        before=path.stat();data=path.read_bytes();after=path.stat()
        if (before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns):
            raise ValueError('controller source changed during packaging')
        relative=path.relative_to(source).as_posix()
        if any(part.startswith('.') for part in PurePosixPath(relative).parts):
            raise ValueError('hidden controller source is forbidden')
        result['remote_test/'+relative]=data
    if not {'remote_test/__init__.py','remote_test/__main__.py','remote_test/protocol.py'}<=result.keys():
        raise ValueError('controller entry/protocol files missing')
    if sum(map(len,result.values()))>MAX_BYTES:
        raise ValueError('controller package exceeds 64 MiB')
    return result


def profile_template():
    return {'schema':1,'approval_required':True,'projects':[{
        'project_id':'REQUIRES_INDEPENDENT_APPROVAL',
        'profile':{'profile_id':'APPROVED_PROJECT_PROFILE','revision':1,
          'python':r'D:\Tools\AI-Tools\venvs\APPROVED_PROFILE\Scripts\python.exe',
          'memory_mb':2048,'plugins':[], 'dependencies':{'pytest':'MEASURE_EXACT_VERSION'},
          'tools':{},'tool_checks':{},
          'allowlists':{'test':['tests'],'source':['APPROVED_PACKAGE'],
                       'config':['pytest.ini'],'fixture':{'paths':[],'extensions':[]}},
          'required_files':{}}}]}


def _payload(package,version,inventory):
    prefix='remote_test/versions/'+version+'/'
    payload={prefix+path:data for path,data in package.items()}
    payload[prefix+'files.json']=inventory
    payload['remote_test/launch.py']=deployment_templates.LAUNCHER.encode('utf-8')
    payload['remote_test/active-version.json']=_json({
        'version':version,'protocol':2,'inventory_sha256':_hash(inventory)})
    payload['remote_test/policy.default.json']=_json(policy.DEFAULT)
    payload['remote_test/registry.template.json']=_json(profile_template())
    payload['为 Mac 分担测试.cmd']=deployment_templates.CMD.encode('utf-8')
    return payload


def _archive(path,payload):
    with zipfile.ZipFile(path,'x',compression=zipfile.ZIP_DEFLATED) as archive:
        for name,data in sorted(payload.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.create_system=3;info.external_attr=(stat.S_IFREG|0o644)<<16
            info.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(info,data)
    if path.stat().st_size>MAX_BYTES:
        raise ValueError('controller archive exceeds 64 MiB')


def build(output,version='v2',*,source=None):
    """output 必须是 TEMP 内尚不存在的目录；返回 plan，所有文件保留供审。"""
    if not isinstance(version,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,55}',version):
        raise ValueError('invalid version label')
    output=Path(output).resolve();temporary=Path(tempfile.gettempdir()).resolve()
    if output==temporary or not output.is_relative_to(temporary):
        raise ValueError('review artifacts must be under TEMP')
    source=Path(source or Path(__file__).parent).resolve()
    if output.is_relative_to(source) or output.exists():
        raise ValueError('output must be a new TEMP directory outside controller source')
    package=_package(source)
    inventory=_json([_record(path,data) for path,data in sorted(package.items())])
    selected=version+'-'+_hash(inventory)[:16]
    payload=_payload(package,selected,inventory)
    if sum(map(len,payload.values()))>MAX_BYTES:
        raise ValueError('update payload exceeds 64 MiB')
    output.mkdir(parents=True)
    archive=output/'controller-update.zip';_archive(archive,payload)
    plan=_plan(selected,payload,archive)
    (output/'plan.json').write_bytes(_json(plan))
    (output/'review-plan.md').write_text(_review(plan),encoding='utf-8')
    (output/'commands-for-review.ps1.txt').write_text(
        deployment_templates.commands(selected,plan['archive']['sha256']),encoding='utf-8')
    return plan


def _plan(version,payload,archive):
    files=[{**_record(name,data),'target':str(TOOLS.joinpath(*PurePosixPath(name).parts))}
           for name,data in sorted(payload.items())]
    return {'schema':1,'protocol':2,'approval_required':True,'executed':False,
        'version':version,'windows_root':str(TOOLS/'remote_test'),
        'version_root':str(TOOLS/'remote_test'/'versions'/version),
        'archive':{'path':str(archive),'sha256':_hash(archive.read_bytes()),'size':archive.stat().st_size},
        'file_count':len(files),'uncompressed_bytes':sum(f['size'] for f in files),'files':files,
        'backup_root':str(TOOLS/'remote_test'/'backups'/version),
        'overwritten':['remote_test/launch.py','remote_test/active-version.json',
                       'remote_test/policy.json','为 Mac 分担测试.cmd'],
        'retained':['old controller Python files','registry.json','remote-test-state',
                    r'D:\Projects\Tower-remote-test','desktop shortcut target'],
        'new_entry':r'C:\Python312\python.exe -I -P -X utf8 D:\Tools\AI-Tools\remote_test\launch.py',
        'unverified':['Windows update','old/new GUI handoff','OpenSSH disconnect',
                      'Job limits and descendants','sleep/reboot','registered project execution']}


def _review(plan):
    return f'''# Windows 控制器更新审批包（尚未执行）

版本：`{plan['version']}`；协议：2。包 SHA256：`{plan['archive']['sha256']}`。
精确文件清单和每项 SHA256 见 plan.json；{plan['file_count']} 个文件，解包 {plan['uncompressed_bytes']} 字节。
版本目录：`{plan['version_root']}`。所有写入目标均在 D:\\Tools\\AI-Tools。

1. 审批本包/文件清单、窗口切换与备份/回退命令；不包含依赖安装或项目注册授权。
2. 批准后才上传并验证 SHA256，展开到自有 staging；保留旧源码和状态。
3. 从旧入口 stop，确认 stopped=true、worker释放、后代清零；用户正常关闭旧GUI。
4. 备份四项实际覆盖文件和存在性清单；新增版本目录，写入默认关闭的新policy。
5. 最后切 active-version.json；原桌面快捷方式仍指原cmd，cmd使用绝对路径隔离启动器。
6. 先 status 验协议/版本/入口位置及 enabled=false，再开GUI；逐项目审批registry模板。
7. 验收失败：先新入口stop并确认清零、关闭GUI，再按存在性清单恢复四项备份。

commands-for-review.ps1.txt 仅为逐阶段人工审阅的PowerShell命令稿，不可整段执行（含回退段）。
启动器 -I/-P/-X utf8 固定UTF-8并清除cwd/用户包干扰，固定PYTHONPATH到版本副本，逐文件核hash及入口__file__；
旧、新协议不得混用；旧run旁路、新manifest缺协议2均拒绝，不自动降级。
Windows实际更新、GUI/Job/SSH/睡眠及业务注册均未验证。未经独立批准不执行任何Windows命令。
'''
