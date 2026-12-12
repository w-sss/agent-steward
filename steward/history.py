"""扫描历史：只追加的 JSONL，是周报的数据来源。

每次 scan / register 都写一行；写失败不影响扫描结果本身。
"""

import json
import os
import sys
import time

from . import state

STAMP = "%Y-%m-%dT%H:%M:%S"


def history_path(state_dir):
    return os.path.join(state_dir, "history", "scans.jsonl")


def record_from_result(result, now=None):
    """把一次扫描压成一行记录：够周报用，不含完整清单。"""
    meta = result.meta or {}
    stamp = time.strftime(STAMP, time.localtime(now or time.time()))
    record = {
        "ts": stamp,
        "scope": result.scope,
        "target": meta.get("session") or result.root,
        "root": result.root,
        "agent": meta.get("agent") or None,
        "file_count": len(result.artifacts),
        "total_bytes": sum(item.size for item in result.artifacts),
        "verdicts": dict(meta.get("verdicts") or {}),
        "injection": dict(meta.get("injection") or {}),
        "hazards": [
            {"code": hazard["code"], "path": hazard["path"], "size": hazard["size"]}
            for hazard in result.hazards
        ],
        "clusters": [dict(cluster) for cluster in result.clusters[:10]],
        "actions": dict(meta.get("actions") or {}) or None,
    }
    if result.scope == "session":
        record["session_mtime"] = meta.get("session_mtime")
    return record


def append(state_dir, record):
    path = history_path(state_dir)
    state.ensure(os.path.dirname(path))
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def load(state_dir):
    path = history_path(state_dir)
    if not os.path.isfile(path):
        return []
    records = []
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except ValueError:
                continue
    return records


def _parse_ts(text):
    try:
        return time.mktime(time.strptime(text, STAMP))
    except (TypeError, ValueError):
        return None


def within(records, days, now=None):
    cutoff = (now or time.time()) - days * 86400
    kept = []
    for record in records:
        stamp = _parse_ts(record.get("ts"))
        if stamp is not None and stamp >= cutoff:
            kept.append(record)
    return kept


def latest_by_target(records):
    latest = {}
    for record in records:
        target = record.get("target") or record.get("root")
        if target not in latest or _parse_ts(record["ts"]) >= _parse_ts(latest[target]["ts"]):
            latest[target] = record
    return latest


def try_append(state_dir, result):
    """历史写不进去时只提示，不影响扫描结果。"""
    try:
        return append(state_dir, record_from_result(result))
    except OSError as error:
        sys.stderr.write("提示：扫描历史没写进去（%s），不影响本次结果。\n" % error)
        return None
