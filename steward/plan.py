"""计划、执行、回滚：勾选 → 只读计划 → 移入隔离区 → 可逆恢复。"""

import hashlib
import json
import os
import shutil
import time
import uuid

from . import state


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
    quarantine = os.path.join(state.quarantine_root(_state_dir_of(plan_path)), plan["id"])
    manifest_path = os.path.join(quarantine, "manifest.json")
    if not os.path.isfile(manifest_path):
        raise PlanError("找不到隔离清单，可能没执行过该计划：%s" % manifest_path)
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)

    restored, failures = [], []
    for item in reversed(manifest["items"]):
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
        restored.append(item["path"])
    return restored, failures


def _state_dir_of(plan_path):
    """计划在 <state>/plans/ 下，由此推出状态目录。"""
    plans_dir = os.path.dirname(os.path.abspath(plan_path))
    return os.path.dirname(plans_dir)
