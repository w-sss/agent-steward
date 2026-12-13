"""计划、执行、回滚：勾选 → 只读计划 → 移入隔离区 → 可逆恢复。"""

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import uuid

from . import core, state


class PlanError(Exception):
    """用法或输入错误。"""


def parse_selection(text):
    """解析 "3,7,12-15"。非法输入抛 PlanError。"""
    numbers = []
    for chunk in str(text).split(","):
        chunk = chunk.strip()
        if not chunk:
            raise PlanError("选择列表里有空项：%r" % text)
        if "-" in chunk:
            left, _, right = chunk.partition("-")
            try:
                start, end = int(left), int(right)
            except ValueError:
                raise PlanError("无法解析编号范围：%s" % chunk)
            if start <= 0 or end < start:
                raise PlanError("编号范围不合法：%s" % chunk)
            numbers.extend(range(start, end + 1))
        else:
            try:
                number = int(chunk)
            except ValueError:
                raise PlanError("无法解析编号：%s" % chunk)
            if number <= 0:
                raise PlanError("编号必须大于 0：%s" % chunk)
            numbers.append(number)
    unique = sorted(set(numbers))
    if not unique:
        raise PlanError("没有选中任何编号")
    return unique


def _sha1(path):
    digest = hashlib.sha1()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_json_atomic(path, value):
    folder = os.path.dirname(os.path.abspath(path))
    descriptor, temporary = tempfile.mkstemp(prefix=".steward-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def _is_credential(item):
    path = item.get("path", "")
    relpath = item.get("relpath", "")
    parts = [part.lower() for part in str(relpath or path).replace("\\", "/").split("/") if part]
    name = os.path.basename(path).lower()
    return item.get("kind") == "credential" or name in core.CREDENTIAL_NAMES or "secrets" in parts


def _new_id(now=None):
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now or time.time()))
    return "%s-%s" % (stamp, uuid.uuid4().hex[:6])


def build(result, selection_text, state_dir=None):
    """根据扫描结果与选择生成计划文件，不改动任何被扫描的文件。"""
    selection = parse_selection(selection_text)
    by_index = {item.index: item for item in getattr(result, "artifacts", [])}
    if not by_index:
        raise PlanError("这份扫描结果里没有产物，无法生成计划")
    available = sorted(by_index)
    missing = [number for number in selection if number not in by_index]
    if missing:
        raise PlanError(
            "编号不存在：%s（可用范围 %d–%d）"
            % (", ".join(str(n) for n in missing), available[0], available[-1])
        )

    state_dir = state_dir or state.default_state_dir()
    plan_id = _new_id()
    quarantine = os.path.join(state.quarantine_root(state_dir), plan_id)
    items = []
    for number in selection:
        item = by_index[number]
        if not os.path.isfile(item.path):
            raise PlanError("文件已不存在：%s" % item.path)
        items.append(
            {
                "index": item.index,
                "path": item.path,
                "relpath": item.relpath,
                "size": item.size,
                "sha1": _sha1(item.path),
                "dest": os.path.join(quarantine, "%03d_%s" % (item.index, os.path.basename(item.path))),
                "kind": item.kind,
                "verdict": item.verdict,
            }
        )

    plan = {
        "version": 1,
        "id": plan_id,
        "created": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
        "scope": getattr(result, "scope", "workspace"),
        "root": getattr(result, "root", ""),
        "selection": selection_text,
        "status": "planned",
        "items": items,
    }
    plans = state.ensure(state.plans_dir(state_dir))
    plan_path = os.path.join(plans, "%s.json" % plan_id)
    with open(plan_path, "w", encoding="utf-8") as handle:
        json.dump(plan, handle, ensure_ascii=False, indent=2)
    return plan_path, plan


def load(plan_path):
    if not os.path.isfile(plan_path):
        raise PlanError("计划文件不存在：%s" % plan_path)
    with open(plan_path, "r", encoding="utf-8") as handle:
        try:
            return json.load(handle)
        except ValueError:
            raise PlanError("计划文件不是合法 JSON：%s" % plan_path)


def apply(plan_path, assume_yes=False):
    """执行计划：校验哈希后移入隔离区，写清单。"""
    plan = load(plan_path)
    if not assume_yes:
        raise PlanError("执行会移动文件；确认后加 --yes")
    for item in plan["items"]:
        if not os.path.isfile(item["path"]):
            raise PlanError("文件已不存在：%s" % item["path"])
        if _sha1(item["path"]) != item["sha1"]:
            raise PlanError("文件在计划之后被改动，拒绝执行：%s" % item["path"])

    moved = []
    for item in plan["items"]:
        os.makedirs(os.path.dirname(item["dest"]), exist_ok=True)
        shutil.move(item["path"], item["dest"])
        moved.append(dict(item))

    manifest = {
        "plan_id": plan["id"],
        "plan_path": os.path.abspath(plan_path),
        "applied_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
        "items": moved,
    }
    manifest_path = os.path.join(os.path.dirname(moved[0]["dest"]), "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)

    plan["status"] = "applied"
    with open(plan_path, "w", encoding="utf-8") as handle:
        json.dump(plan, handle, ensure_ascii=False, indent=2)
    return manifest


def restore(plan_path, assume_yes=False):
    """按清单逆序放回；哈希不符或目标已存在则拒绝覆盖该项。"""
    plan = load(plan_path)
    if not assume_yes:
        raise PlanError("恢复会把文件移回原位；确认后加 --yes")
    if plan.get("status") == "deleted":
        raise PlanError("这份计划的隔离副本已永久删除，无法恢复")
    if plan.get("status") == "deleting":
        raise PlanError("这份计划的删除状态待核对；请先确认隔离区的删除结果")
    if plan.get("status") == "restored":
        raise PlanError("这份计划已全部还原")
    quarantine = os.path.join(state.quarantine_root(_state_dir_of(plan_path)), plan["id"])
    manifest_path = os.path.join(quarantine, "manifest.json")
    if not os.path.isfile(manifest_path):
        raise PlanError("找不到隔离清单，可能没执行过该计划：%s" % manifest_path)
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)

    restored, failures = [], []
    for item in reversed(manifest["items"]):
        if item.get("deleted_at"):
            failures.append((item["path"], "隔离副本已永久删除，无法恢复"))
            continue
        if item.get("deletion_requested_at") and not os.path.isfile(item["dest"]):
            item["deleted_at"] = item["deletion_requested_at"]
            failures.append((item["path"], "隔离副本已按确认的删除请求移除，无法恢复"))
            continue
        if not os.path.isfile(item["dest"]):
            failures.append((item["path"], "隔离副本不存在"))
            continue
        if os.path.exists(item["path"]):
            failures.append((item["path"], "原路径已被占用，拒绝覆盖"))
            continue
        if _sha1(item["dest"]) != item["sha1"]:
            failures.append((item["path"], "哈希校验失败，隔离副本保留"))
            continue
        os.makedirs(os.path.dirname(item["path"]), exist_ok=True)
        shutil.move(item["dest"], item["path"])
        item["restored_at"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
        restored.append(item["path"])
    deleted_count = sum(1 for item in manifest["items"] if item.get("deleted_at"))
    if deleted_count:
        plan["status"] = "deleted" if deleted_count == len(manifest["items"]) else "partially_deleted"
    elif not failures:
        plan["status"] = "restored"
    else:
        plan["status"] = "applied"
    _write_json_atomic(manifest_path, manifest)
    _write_json_atomic(plan_path, plan)
    return restored, failures


def delete_quarantine(plan_path, assume_yes=False):
    """永久删除一份计划在隔离区里的副本；保留计划与 manifest 作为收据。"""
    plan = load(plan_path)
    if not assume_yes:
        raise PlanError("永久删除不可恢复；逐项检查并明确确认后才能执行")
    if plan.get("status") not in ("applied", "partially_deleted", "deleting"):
        raise PlanError("只有仍有隔离副本的计划可以永久删除")

    plan_id = plan.get("id")
    if not plan_id or not _SAFE_PLAN_ID.match(plan_id):
        raise PlanError("计划编号无效，拒绝删除")
    quarantine = os.path.abspath(os.path.join(state.quarantine_root(_state_dir_of(plan_path)), plan_id))
    manifest_path = os.path.join(quarantine, "manifest.json")
    if os.path.islink(state.quarantine_root(_state_dir_of(plan_path))) or os.path.islink(quarantine):
        raise PlanError("隔离计划目录是符号链接，拒绝删除")
    if os.path.islink(manifest_path):
        raise PlanError("隔离清单是符号链接，拒绝删除")
    if not os.path.isfile(manifest_path):
        raise PlanError("找不到隔离清单，拒绝删除")
    with open(manifest_path, "r", encoding="utf-8") as handle:
        try:
            manifest = json.load(handle)
        except ValueError:
            raise PlanError("隔离清单不是合法 JSON，拒绝删除")
    if manifest.get("plan_id") != plan_id:
        raise PlanError("隔离清单与计划编号不一致，拒绝删除")

    plan_items_list = plan.get("items") or []
    plan_items = {os.path.normcase(os.path.abspath(item.get("dest", ""))): item for item in plan_items_list}
    manifest_items = manifest.get("items") or []
    manifest_keys = [os.path.normcase(os.path.abspath(item.get("dest", ""))) for item in manifest_items]
    manifest_dests = set(manifest_keys)
    if not manifest_items or len(plan_items) != len(plan_items_list) or len(manifest_dests) != len(manifest_items) or manifest_dests != set(plan_items):
        raise PlanError("计划与隔离清单不一致，拒绝删除")
    for item in manifest_items:
        planned = plan_items[os.path.normcase(os.path.abspath(item.get("dest", "")))]
        if item.get("path") != planned.get("path") or item.get("sha1") != planned.get("sha1") or item.get("size") != planned.get("size"):
            raise PlanError("计划与隔离清单内容不一致，拒绝删除")

    pending = []
    for item in manifest_items:
        if item.get("deleted_at"):
            continue
        dest = item.get("dest")
        if not dest:
            raise PlanError("隔离清单缺少文件路径，拒绝删除")
        absolute_dest = os.path.abspath(dest)
        try:
            inside = os.path.normcase(os.path.commonpath([quarantine, absolute_dest])) == os.path.normcase(quarantine)
        except ValueError:
            inside = False
        if not inside or os.path.normcase(os.path.dirname(absolute_dest)) != os.path.normcase(quarantine):
            raise PlanError("隔离副本路径超出计划目录，拒绝删除")
        if os.path.islink(absolute_dest):
            raise PlanError("隔离副本是符号链接，拒绝删除：%s" % item.get("path", dest))
        if not os.path.isfile(absolute_dest):
            if item.get("deletion_requested_at"):
                pending.append((item, absolute_dest, False))
                continue
            raise PlanError("隔离副本不存在：%s" % item.get("path", dest))
        if _is_credential(item):
            if item.get("size") is not None and os.path.getsize(absolute_dest) != item["size"]:
                raise PlanError("隔离凭据副本的体积已变化，拒绝删除：%s" % item.get("path", dest))
        elif _sha1(absolute_dest) != item.get("sha1"):
            raise PlanError("隔离副本哈希已变化，拒绝删除：%s" % item.get("path", dest))
        pending.append((item, absolute_dest, True))

    if not pending:
        deleted_count = sum(1 for item in manifest_items if item.get("deleted_at"))
        if deleted_count == len(manifest_items):
            plan["status"] = "deleted"
            manifest.setdefault("deleted_at", time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()))
            _write_json_atomic(manifest_path, manifest)
            _write_json_atomic(plan_path, plan)
            return {"plan_id": plan_id, "deleted": [], "failures": [], "status": "deleted"}
        raise PlanError("这份计划没有尚未删除的隔离副本")

    requested_at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
    for item, _dest, _exists in pending:
        item.setdefault("deletion_requested_at", requested_at)
        target = plan_items[os.path.normcase(os.path.abspath(item["dest"]))]
        target.setdefault("deletion_requested_at", requested_at)
    plan["status"] = "deleting"
    _write_json_atomic(manifest_path, manifest)
    _write_json_atomic(plan_path, plan)

    deleted, failures = [], []
    for item, dest, exists in pending:
        try:
            if exists and os.path.isfile(dest):
                os.remove(dest)
            item["deleted_at"] = item.get("deletion_requested_at") or requested_at
            plan_items[os.path.normcase(os.path.abspath(item["dest"]))]["deleted_at"] = item["deleted_at"]
            deleted.append(item.get("path", dest))
            _write_json_atomic(manifest_path, manifest)
            _write_json_atomic(plan_path, plan)
        except OSError as error:
            failures.append((item.get("path", dest), str(error)))
            break

    deleted_count = sum(1 for item in manifest_items if item.get("deleted_at"))
    if deleted_count == len(manifest_items):
        plan["status"] = "deleted"
        manifest["deleted_at"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
    elif deleted_count:
        plan["status"] = "partially_deleted"
    else:
        plan["status"] = "applied"
    _write_json_atomic(manifest_path, manifest)
    _write_json_atomic(plan_path, plan)
    return {"plan_id": plan_id, "deleted": deleted, "failures": failures, "status": plan["status"]}


def _state_dir_of(plan_path):
    """计划在 <state>/plans/ 下，由此推出状态目录。"""
    plans_dir = os.path.dirname(os.path.abspath(plan_path))
    return os.path.dirname(plans_dir)


_SAFE_PLAN_ID = re.compile(r"^[A-Za-z0-9-]{1,80}$")
