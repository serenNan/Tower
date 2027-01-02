"""批准环境的只读证据预检；不运行Chrome/Office版号命令或导入插件。"""
import hashlib
import json
import re
import subprocess
from pathlib import Path
from .registry import RegistryError,check_environment

AI_TOOLS=Path('D:/Tools/AI-Tools')
PROBE='''import importlib.metadata as m, json, sys
names=json.loads(sys.argv[1]); versions={}; packages=m.packages_distributions()
for name in names:
 try: versions[name]=m.version(name)
 except m.PackageNotFoundError:
  distributions=packages.get(name.split('.')[0],[])
  if len(distributions)==1:
   try: versions[name]=m.version(distributions[0])
   except m.PackageNotFoundError: pass
print(json.dumps({'versions':versions,'python':sys.version.split()[0]}))
'''


def approved_tools(profile,root):
    versions={};evidence={}
    for name,version in profile.get('tools',{}).items():
        definition=profile.get('tool_checks',{}).get(name,{})
        expected=definition.get('sha256','')
        if not isinstance(expected,str) or not re.fullmatch('[0-9a-f]{64}',expected):
            raise ValueError('工具需批准的sha256只读证据；version_args命令不再执行: '+name)
        path=Path(definition.get('path',''))
        if (not path.is_absolute() or not path.resolve().is_relative_to(root) or
                not path.is_file() or path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400):
            raise ValueError('工具必须是AI-Tools内非链接普通文件: '+name)
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            for data in iter(lambda:stream.read(1024*1024),b''):digest.update(data)
        if digest.hexdigest()!=expected:
            raise ValueError('工具sha256不符: '+name)
        versions[name]=version
        evidence[name]={'method':'approved_sha256','sha256':expected,'path':str(path)}
    return versions,evidence


def verify(profile):
    python=Path(profile.get('python',''));root=AI_TOOLS.resolve()
    if not python.is_absolute() or not python.is_file() or not python.resolve().is_relative_to(root):
        raise RegistryError('批准Python必须位于AI-Tools','unsupported_environment')
    if profile.get('memory_mb',2048)>2048:
        raise RegistryError('profile需要超过固定2GiB内存','unsupported_environment')
    try:
        tools,evidence=approved_tools(profile,root)
        names=set(profile.get('dependencies',{}))|{'pytest'}
        names.update(plugin if isinstance(plugin,str) else plugin['module'] for plugin in profile.get('plugins',[]))
        process=subprocess.run([str(python),'-I','-P','-X','utf8','-c',PROBE,json.dumps(sorted(names))],
                               stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding='utf-8',timeout=10,check=True)
        if len(process.stdout)>65536:raise ValueError('probe output limit')
        facts=json.loads(process.stdout)
        if 'pytest' not in facts['versions']:raise ValueError('pytest missing')
        check_environment(profile,facts['versions'],tools)
        return {**facts,'tools':tools,'tool_evidence':evidence}
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        raise RegistryError(str(exc),'unsupported_environment') from exc
