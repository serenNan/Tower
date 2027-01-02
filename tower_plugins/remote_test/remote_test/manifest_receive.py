"""Windows 独立白名单验证与安全解包；不信任发送方路径策略。"""
import hashlib
import shutil
import stat
import zipfile
from pathlib import Path

from .manifest import digest
from .manifest_paths import MAX_BYTES, MAX_FILES, ManifestError, approved, name, regular


def _validate(manifest, profile):
    if (not isinstance(manifest, dict) or manifest.get('schema') != 1
            or manifest.get('tool_protocol') != 2
            or manifest.get('profile_id') != profile.get('profile_id')
            or manifest.get('profile_revision') != profile.get('revision')):
        raise ManifestError('manifest/profile schema 不匹配', 'identity_mismatch')
    files = manifest.get('files')
    if not isinstance(files, list) or not 0 < len(files) <= MAX_FILES:
        raise ManifestError('manifest 文件数量无效', 'identity_mismatch')
    seen, total = set(), 0
    for item in files:
        if not isinstance(item, dict) or set(item) != {'path', 'kind', 'size', 'sha256'}:
            raise ManifestError('文件 schema 无效', 'identity_mismatch')
        value = approved(item['path'], item['kind'], profile['allowlists'])
        if value.casefold() in seen:
            raise ManifestError('文件路径冲突', 'identity_mismatch')
        seen.add(value.casefold())
        if (type(item['size']) is not int or item['size'] < 0
                or not isinstance(item['sha256'], str) or len(item['sha256']) != 64):
            raise ManifestError('文件大小/hash 无效', 'identity_mismatch')
        total += item['size']
    if total > MAX_BYTES:
        raise ManifestError('manifest 超过 64 MiB', 'identity_mismatch')
    for kind, paths in profile.get('required_files', {}).items():
        if any(not any(i['path'] == p and i['kind'] == kind for i in files) for p in paths):
            raise ManifestError('缺少 profile 必需文件', 'identity_mismatch')
    if not isinstance(manifest.get('test'), str):
        raise ManifestError('测试目标 schema 无效', 'identity_mismatch')
    target = manifest['test'].split('::')[0]
    if not any(i['path'] == target and i['kind'] == 'test' for i in files):
        raise ManifestError('manifest 测试目标缺失', 'identity_mismatch')
    if manifest.get('config_set') != [i['path'] for i in files if i['kind'] == 'config']:
        raise ManifestError('配置集合不匹配', 'identity_mismatch')
    return {i['path']: i for i in files}


def verify_tree(dest, manifest, profile):
    expected = _validate(manifest, profile)
    dest = Path(dest).resolve()
    actual = set()
    for path in dest.rglob('*'):
        if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0) & 0x400:
            raise ManifestError('拒绝链接或重解析点', 'identity_mismatch')
        if path.is_dir() and not path.is_symlink():
            continue
        rel = path.relative_to(dest).as_posix()
        name(rel)
        regular(dest, rel)
        actual.add(rel)
    if actual != set(expected):
        raise ManifestError('缺少或多出文件', 'identity_mismatch')
    for rel, item in expected.items():
        path = regular(dest, rel)
        if path.stat().st_size != item['size']:
            raise ManifestError('文件大小不符', 'identity_mismatch')
        if hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
            raise ManifestError('文件字节不符', 'identity_mismatch')


def receive(archive, dest, manifest, *, archive_digest, identity_digest, content_digest, profile):
    archive, dest = Path(archive), Path(dest)
    if (archive.stat().st_size > MAX_BYTES
            or hashlib.sha256(archive.read_bytes()).hexdigest() != archive_digest
            or digest(manifest) != identity_digest
            or digest(manifest.get('files')) != content_digest):
        raise ManifestError('归档/来源 digest 不符', 'identity_mismatch')
    expected = _validate(manifest, profile)
    if dest.exists():
        raise ManifestError('解包目录必须是新的独占目录')
    try:
        dest.mkdir(parents=True)
        with zipfile.ZipFile(archive) as source:
            entries = source.infolist()
            if (len(entries) != len(expected) or len(entries) > MAX_FILES
                    or sum(i.file_size for i in entries) > MAX_BYTES):
                raise ManifestError('归档数量/大小不符', 'identity_mismatch')
            seen = set()
            for info in entries:
                rel = str(name(info.filename))
                mode = info.external_attr >> 16
                if (info.is_dir() or stat.S_ISLNK(mode)
                        or (stat.S_IFMT(mode) not in (0, stat.S_IFREG))
                        or rel not in expected or rel.casefold() in seen
                        or info.file_size != expected[rel]['size']):
                    raise ManifestError('归档文件不合法', 'identity_mismatch')
                seen.add(rel.casefold())
                path = dest / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                with source.open(info) as incoming, path.open('xb') as output:
                    remaining = expected[rel]['size']
                    while remaining:
                        data = incoming.read(min(1024 * 1024, remaining))
                        if not data:
                            raise ManifestError('归档截断', 'identity_mismatch')
                        output.write(data)
                        remaining -= len(data)
                    if incoming.read(1):
                        raise ManifestError('归档额外字节', 'identity_mismatch')
        verify_tree(dest, manifest, profile)
        return manifest
    except (zipfile.BadZipFile, EOFError) as exc:
        shutil.rmtree(dest)
        raise ManifestError('归档损坏', 'identity_mismatch') from exc
    except BaseException:
        shutil.rmtree(dest)
        raise
