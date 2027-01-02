"""号段拆分的纯数据迁移与带乐观锁的回退；写台账仍走 tasks.py。"""
import copy
import hashlib
import json

PERSONAL_SPACES = frozenset(("w3J", "w3R", "w3N"))


def hub(task):
    explicit = task.get("hub")
    if explicit in ("work", "personal"):
        return explicit
    return "personal" if task.get("space") in PERSONAL_SPACES else "work"


def digest(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _validate_manifest(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("迁移清单必须是非空列表")
    panes, letters = set(), set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("迁移清单每项必须是对象")
        pane, letter = row.get("pane"), row.get("to")
        if not isinstance(pane, str) or not pane or pane in panes:
            raise ValueError("迁移清单 pane 缺失或重复")
        if not isinstance(row.get("from"), int) or isinstance(row["from"], bool) or row["from"] <= 0:
            raise ValueError("迁移清单 from 必须为旧整数编号")
        if not isinstance(letter, str) or not letter or not all("A" <= c <= "Z" for c in letter):
            raise ValueError("迁移清单 to 必须为大写字母")
        if letter in letters:
            raise ValueError("迁移清单字母重复")
        panes.add(pane)
        letters.add(letter)


def prepare(data, manifest):
    """所有验证通过才返回新副本；closed 与工作记录保持逐字段一致。"""
    _validate_manifest(manifest)
    rows = {row["pane"]: row for row in manifest}
    live = [t for t in data["tasks"] if t.get("state") != "closed" and hub(t) == "personal"]
    if len(live) != len(rows) or {t.get("pane") for t in live} != set(rows):
        raise ValueError("个人线集合已变化，请重新生成迁移清单")
    migrated = copy.deepcopy(data)
    changes = []
    for old, new in zip(data["tasks"], migrated["tasks"]):
        if old.get("state") == "closed" or hub(old) != "personal":
            continue
        row = rows[old["pane"]]
        if old["id"] == row["to"] and old.get("legacy_id") == row["from"]:
            continue
        if old["id"] != row["from"] or "legacy_id" in old:
            raise ValueError("个人线编号已变化或已有冲突 legacy_id")
        new["legacy_id"] = old["id"]
        new["id"] = row["to"]
        new["hub"] = "personal"
        changes.append(dict(row))
    return migrated, changes


def write_backup(path, before, after):
    """在台账锁内独占创建；失败则不允许继续写台账。"""
    envelope = {"version": 1, "before": before, "after_digest": digest(after)}
    with open(path, "x", encoding="utf-8") as stream:
        json.dump(envelope, stream, ensure_ascii=False, indent=2)
        stream.flush()
        import os
        os.fsync(stream.fileno())


def rollback(current, envelope):
    if envelope.get("version") != 1 or digest(current) != envelope.get("after_digest"):
        raise ValueError("迁移后台账有写入，拒绝整表回退；需按 pane 人工核对")
    before = envelope.get("before")
    if not isinstance(before, dict) or not isinstance(before.get("tasks"), list):
        raise ValueError("迁移备份格式错误")
    return copy.deepcopy(before)


def run(data, manifest, expected_digest, apply=False, backup_path=None):
    if digest(data) != expected_digest:
        raise ValueError("台账已变化，拒绝旧确认稿；重新 dry-run")
    migrated, changes = prepare(data, manifest)
    migrated["id_schema_version"] = 2
    for old, new in zip(data["tasks"], migrated["tasks"]):
        if (hub(old) == "work" or old.get("state") == "closed") and old != new:
            raise ValueError("迁移越界修改工作线或历史")
    result = {"apply": apply, "changes": changes, "before_digest": digest(data),
              "after_digest": digest(migrated)}
    if apply and digest(data) != digest(migrated):
        if not backup_path:
            raise ValueError("apply 必须指定不存在的备份文件路径")
        write_backup(backup_path, data, migrated)
        data.clear()
        data.update(migrated)
    return result


def restore(data, backup_path, apply=False):
    with open(backup_path, encoding="utf-8") as stream:
        restored = rollback(data, json.load(stream))
    before_digest = digest(data)
    if apply:
        data.clear()
        data.update(restored)
    return {"apply": apply, "before_digest": before_digest, "restore_digest": digest(restored)}
