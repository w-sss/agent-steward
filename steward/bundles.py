"""合集：按 agent 与一级目录把产物压成"文件夹 + 概览"。

合集是报告里的中间层：上接 agent，下接文件。安全裁定不变，这里只负责
"这是什么、有多大、该不该看"。
"""

import os
import time

from . import fingerprint

PURPOSE_BY_KIND = {
    "workspace_script": "项目代码",
    "workspace_doc": "项目文档",
    "workspace_temp": "临时产物",
    "workspace_other": "项目杂项",
    "logs": "日志",
    "cache": "缓存/索引",
    "session": "会话记录",
    "memory": "记忆",
    "instruction": "指令/规则",
    "skill": "技能包",
    "credential": "凭据",
    "config": "配置/数据库",
    "state": "状态数据",
    "unknown": "未分类",
}

SAMPLE_LIMIT = 3
FILES_SAMPLE_LIMIT = 40


def _bucket(relpath):
    parts = [part for part in relpath.replace("\\", "/").split("/") if part]
    if len(parts) <= 1:
        return "（根目录）"
    return parts[0]


def _purpose(collection):
    kinds = collection["kinds"]
    if not kinds:
        return "未分类"
    dominant = max(kinds.items(), key=lambda pair: pair[1])[0]
    label = PURPOSE_BY_KIND.get(dominant)
    if label and not label.startswith("未分类"):
        return label
    for sample in collection.get("samples") or []:
        text = sample.get("type_label", "")
        if "数据库" in text or text in (
            "JSON 数据", "YAML 配置", "TOML 配置", "INI 配置", "配置文件",
        ):
            return "配置/数据库"
        if "压缩包" in text:
            return "归档"
        if "图片" in text or "图像" in text or "媒体" in text or "矢量图" in text or "图标" in text:
            return "附件/媒体"
        if "日志" in text or text == "错误输出":
            return "日志"
    return "未分类"


def _action(collection):
    agent = collection["agent"]
    if collection["scope"] == "agent":
        return "steward scan --agent %s" % agent
    if collection["scope"] == "session":
        return "steward scan --session %s --agent %s" % (agent, collection.get("agent_name") or "dsh")
    return 'steward scan --workspace "%s"' % collection["root"]


def _samples(artifacts):
    picks = sorted(artifacts, key=lambda item: item.size, reverse=True)[:SAMPLE_LIMIT]
    samples = []
    for item in picks:
        data = fingerprint.fingerprint(item.path, item.size, item.kind)
        if not data:
            continue
        samples.append(
            {
                "name": os.path.basename(item.path),
                "size": item.size,
                "type_label": data["type_label"],
                "head": data["head"],
                "error_hits": data["error_hits"],
            }
        )
    return samples


def _top_files(artifacts, limit=12):
    picks = sorted(artifacts, key=lambda item: item.size, reverse=True)[:limit]
    rows = []
    for item in picks:
        data = fingerprint.fingerprint(item.path, item.size, item.kind) or {}
        rows.append(
            {
                "name": os.path.basename(item.path),
                "size": item.size,
                "verdict": item.verdict,
                "injection": item.injection,
                "type_label": data.get("type_label", ""),
                "head": data.get("head", ""),
            }
        )
    return rows


def build(results):
    """把多份扫描结果压成合集列表，按体积从大到小。"""
    buckets = {}
    for result in results:
        meta = result.meta or {}
        agent = meta.get("agent") or result.root
        scope = result.scope
        for item in result.artifacts:
            key = (agent, scope, result.root, _bucket(item.relpath))
            entry = buckets.get(key)
            if entry is None:
                entry = buckets[key] = {
                    "agent": agent,
                    "agent_name": meta.get("agent_name"),
                    "scope": scope,
                    "root": result.root,
                    "name": key[3],
                    "path": result.root if key[3] == "（根目录）" else os.path.join(result.root, key[3]),
                    "files": 0,
                    "bytes": 0,
                    "clearable_bytes": 0,
                    "verdicts": {"可清": 0, "保留": 0, "未知": 0},
                    "kinds": {},
                    "injection": {"是": 0, "可能": 0},
                    "newest": 0.0,
                    "oldest": None,
                    "artifacts": [],
                }
            entry["files"] += 1
            entry["bytes"] += item.size
            entry["verdicts"][item.verdict] = entry["verdicts"].get(item.verdict, 0) + 1
            if item.verdict == "可清":
                entry["clearable_bytes"] += item.size
            entry["kinds"][item.kind] = entry["kinds"].get(item.kind, 0) + 1
            if item.injection in ("是", "可能"):
                entry["injection"][item.injection] += 1
            entry["newest"] = max(entry["newest"], item.mtime)
            entry["oldest"] = item.mtime if entry["oldest"] is None else min(entry["oldest"], item.mtime)
            if len(entry["artifacts"]) < FILES_SAMPLE_LIMIT:
                entry["artifacts"].append(item)

    collections = []
    for entry in buckets.values():
        entry["samples"] = _samples(entry["artifacts"])
        entry["purpose"] = _purpose(entry)
        entry["top_files"] = _top_files(entry["artifacts"])
        entry["action"] = _action(entry)
        entry["newest_text"] = time.strftime("%Y-%m-%d", time.localtime(entry["newest"]))
        entry["oldest_text"] = time.strftime("%Y-%m-%d", time.localtime(entry["oldest"]))
        entry["is_empty_content"] = all(
            sample.get("head") == "" and not sample.get("type_label") for sample in entry["samples"]
        )
        entry.pop("artifacts", None)
        collections.append(entry)
    collections.sort(key=lambda item: item["bytes"], reverse=True)
    return collections


def by_agent(collections):
    """按 agent 分组，保持合集列表内部的体积顺序。"""
    groups = {}
    for collection in collections:
        agent = collection["agent"]
        group = groups.get(agent)
        if group is None:
            group = groups[agent] = {
                "agent": agent,
                "files": 0,
                "bytes": 0,
                "clearable_bytes": 0,
                "collections": [],
            }
        group["files"] += collection["files"]
        group["bytes"] += collection["bytes"]
        group["clearable_bytes"] += collection["clearable_bytes"]
        group["collections"].append(collection)
    return sorted(groups.values(), key=lambda group: group["bytes"], reverse=True)
