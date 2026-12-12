"""扫描：把目录树变成带裁定的产物清单。

作用域三种：workspace（项目）、agent（家目录）、session（某次会话碰过的项目文件）。
"""

import hashlib
import os
import subprocess
import time
from collections import OrderedDict
from dataclasses import dataclass, field

from . import core, kinds, session

AGENT_HOMES = OrderedDict(
    [
        ("dsh", ".dsh"),
        ("claude", ".claude"),
        ("codex", ".codex"),
        ("zcode", ".zcode"),
        ("copilot", ".copilot"),
        ("qoder", ".qoder-cn"),
        ("lingma", ".lingma"),
        ("cc-switch", ".cc-switch"),
        ("cursor", ".cursor"),
        ("gemini", ".gemini"),
    ]
)

DUP_MIN_BYTES = 4 * 1024
DUP_MAX_BYTES = 200 * 1024 * 1024
FRESH_DAYS = 7
ABANDONED_DAYS = 90


@dataclass
class Artifact:
    index: int
    path: str
    relpath: str
    size: int
    mtime: float
    kind: str
    injection: str
    injection_reason: str
    verdict: str
    clears: list = field(default_factory=list)
    protects: list = field(default_factory=list)
    cluster: str = ""
    action: str = ""

    def to_dict(self):
        return {
            "index": self.index,
            "path": self.path,
            "relpath": self.relpath,
            "size": self.size,
            "mtime": round(self.mtime, 3),
            "kind": self.kind,
            "kind_label": kinds.label(self.kind),
            "kind_note": kinds.describe(self.kind),
            "injection": self.injection,
            "injection_reason": self.injection_reason,
            "verdict": self.verdict,
            "evidence": [code for code, _ in self.clears] + [code for code, _ in self.protects],
            "cluster": self.cluster,
            "action": self.action,
        }


@dataclass
class ScanResult:
    scope: str
    root: str
    artifacts: list = field(default_factory=list)
    clusters: list = field(default_factory=list)
    skipped_dirs: int = 0
    skipped_bytes: int = 0
    hazards: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def to_dict(self):
        return {
            "meta": self.meta,
            "scope": self.scope,
            "root": self.root,
            "skipped": {"dirs": self.skipped_dirs, "bytes": self.skipped_bytes},
            "artifacts": [item.to_dict() for item in self.artifacts],
            "clusters": self.clusters,
            "hazards": self.hazards,
        }


class ScanError(Exception):
    pass


def agent_home(name):
    if name not in AGENT_HOMES:
        raise ScanError(
            "未知的 agent：%s（支持：%s）" % (name, ", ".join(AGENT_HOMES))
        )
    return os.path.join(os.path.expanduser("~"), AGENT_HOMES[name])


def agent_name_for_home(path):
    """从家目录路径反查 agent 名；认不出返回 None。"""
    if not path:
        return None
    target = os.path.normcase(os.path.abspath(path))
    for name in AGENT_HOMES:
        try:
            if os.path.normcase(os.path.abspath(agent_home(name))) == target:
                return name
        except (OSError, ValueError):
            continue
    return None


def _dir_size(path):
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path, onerror=lambda _e: None):
        for name in filenames:
            try:
                total += os.stat(os.path.join(dirpath, name)).st_size
            except OSError:
                continue
    return total


def _walk(base, skip_dirs):
    """产出 (dirpath, rel_dir, filenames, skipped)。skipped 是被剪掉的目录名与体积。"""
    for dirpath, dirnames, filenames in os.walk(base, topdown=True, followlinks=False):
        rel_dir = os.path.relpath(dirpath, base)
        rel_dir = "" if rel_dir == "." else rel_dir
        kept, skipped = [], []
        for name in sorted(dirnames):
            if name in skip_dirs or name in core.ALWAYS_SKIP_DIRS:
                skipped.append((os.path.join(dirpath, name), _dir_size(os.path.join(dirpath, name))))
            else:
                kept.append(name)
        dirnames[:] = sorted(kept)
        yield dirpath, rel_dir, sorted(filenames), skipped


def _git_tracked(root):
    if not os.path.isdir(os.path.join(root, ".git")):
        return None
    try:
        completed = subprocess.run(
            ["git", "-C", root, "ls-files", "-z"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    names = completed.stdout.decode("utf-8", errors="replace").split("\0")
    return {os.path.normpath(os.path.join(root, name)) for name in names if name}


def _head_digest(path):
    try:
        with open(path, "rb") as handle:
            return hashlib.sha1(handle.read(64 * 1024)).hexdigest()
    except OSError:
        return None


def _duplicates(artifacts):
    buckets = {}
    for item in artifacts:
        if DUP_MIN_BYTES <= item.size <= DUP_MAX_BYTES:
            buckets.setdefault(item.size, []).append(item)
    duplicates = set()
    for same_size in buckets.values():
        if len(same_size) < 2:
            continue
        digests = {}
        for item in same_size:
            digest = _head_digest(item.path)
            if digest:
                digests.setdefault(digest, []).append(item)
        for group in digests.values():
            if len(group) >= 2:
                duplicates.update(item.relpath for item in group)
    return duplicates


def _has_project_instruction(relpaths):
    return any(os.path.basename(rel.replace("\\", "/")).lower() in core.INSTRUCTION_NAMES for rel in relpaths)


def _cluster_name(relpath):
    parts = relpath.replace("\\", "/").split("/")
    return parts[0] if len(parts) > 1 else "(根目录)"


def scan_workspace(root):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ScanError("路径不存在或不是目录：%s" % root)
    now = time.time()
    raw = []
    skipped_dirs = 0
    skipped_bytes = 0
    for _dirpath, rel_dir, filenames, skipped in _walk(root, frozenset()):
        for _path, size in skipped:
            skipped_dirs += 1
            skipped_bytes += size
        for name in filenames:
            full = os.path.join(_dirpath, name)
            relpath = os.path.normpath(os.path.join(rel_dir, name)) if rel_dir else name
            try:
                stat = os.stat(full)
            except OSError:
                continue
            raw.append({"path": full, "relpath": relpath, "size": stat.st_size, "mtime": stat.st_mtime})

    instruction_present = _has_project_instruction([item["relpath"] for item in raw])
    tracked = _git_tracked(root)
    duplicates = _duplicates_records(raw, now)
    result = ScanResult(scope="workspace", root=root)
    result.skipped_dirs = skipped_dirs
    result.skipped_bytes = skipped_bytes

    for position, item in enumerate(sorted(raw, key=lambda entry: entry["relpath"].lower()), start=1):
        kind = core.classify(item["relpath"], "workspace")
        injection, reason = core.injection(item["relpath"], "workspace", instruction_present)
        artifact = Artifact(
            index=position,
            path=item["path"],
            relpath=item["relpath"],
            size=item["size"],
            mtime=item["mtime"],
            kind=kind,
            injection=injection,
            injection_reason=reason,
            verdict="未知",
            cluster=_cluster_name(item["relpath"]),
        )
        context = {
            "now": now,
            "git_tracked": bool(tracked and os.path.normpath(item["path"]) in tracked),
            "duplicates": duplicates,
        }
        artifact.clears, artifact.protects = core.evidence(artifact.__dict__, context)
        artifact.verdict = core.verdict(artifact.clears, artifact.protects)
        result.artifacts.append(artifact)

    result.clusters = _clusters(result.artifacts)
    result.hazards = _hazards(result.artifacts)
    result.meta = {
        "scanned_at": _iso(now),
        "file_count": len(result.artifacts),
        "total_bytes": sum(item.size for item in result.artifacts),
        "verdicts": _verdict_counts(result.artifacts),
        "injection": _injection_counts(result.artifacts),
        "git": "tracked" if tracked is not None else "unavailable",
    }
    return result


def scan_agent(name):
    home = agent_home(name)
    if not os.path.isdir(home):
        raise ScanError("%s 的家目录不存在：%s" % (name, home))
    now = time.time()
    raw = []
    skipped_dirs = 0
    skipped_bytes = 0
    for _dirpath, rel_dir, filenames, skipped in _walk(home, core.AGENT_RUNTIME_DIRS):
        for _path, size in skipped:
            skipped_dirs += 1
            skipped_bytes += size
        for fname in filenames:
            full = os.path.join(_dirpath, fname)
            relpath = os.path.normpath(os.path.join(rel_dir, fname)) if rel_dir else fname
            try:
                stat = os.stat(full)
            except OSError:
                continue
            raw.append({"path": full, "relpath": relpath, "size": stat.st_size, "mtime": stat.st_mtime})

    last_active = max((item["mtime"] for item in raw), default=None)
    idle_days = (now - last_active) / 86400.0 if last_active else None
    duplicates = _duplicates_records(raw, now)

    result = ScanResult(scope="agent", root=home)
    result.skipped_dirs = skipped_dirs
    result.skipped_bytes = skipped_bytes

    for position, item in enumerate(sorted(raw, key=lambda entry: entry["relpath"].lower()), start=1):
        kind = core.classify(item["relpath"], "agent")
        injection, reason = core.injection(item["relpath"], "agent")
        artifact = Artifact(
            index=position,
            path=item["path"],
            relpath=item["relpath"],
            size=item["size"],
            mtime=item["mtime"],
            kind=kind,
            injection=injection,
            injection_reason=reason,
            verdict="未知",
            cluster=_cluster_name(item["relpath"]),
        )
        context = {"now": now, "agent_idle_days": idle_days, "duplicates": duplicates}
        artifact.clears, artifact.protects = core.evidence(artifact.__dict__, context)
        artifact.verdict = core.verdict(artifact.clears, artifact.protects)
        result.artifacts.append(artifact)

    result.clusters = _clusters(result.artifacts)
    result.hazards = _hazards(result.artifacts)
    result.meta = {
        "scanned_at": _iso(now),
        "agent": name,
        "file_count": len(result.artifacts),
        "total_bytes": sum(item.size for item in result.artifacts),
        "verdicts": _verdict_counts(result.artifacts),
        "injection": _injection_counts(result.artifacts),
        "agent_idle_days": round(idle_days, 1) if idle_days is not None else None,
        "abandoned": bool(idle_days is not None and idle_days > ABANDONED_DAYS),
    }
    return result


def scan_session(agent, session_id, root=None):
    record = session.load(agent, session_id)
    base = os.path.abspath(root or record.get("cwd") or os.getcwd())
    result = scan_workspace(base)
    touched = record["touched"]
    kept = []
    for item in result.artifacts:
        path = os.path.normpath(item.path)
        if path in touched:
            item.action = touched[path]
            kept.append(item)
    for position, item in enumerate(kept, start=1):
        item.index = position
    result.artifacts = kept
    result.scope = "session"
    result.clusters = _clusters(kept)
    result.hazards = _hazards(kept)
    result.meta.update(
        {
            "session": session_id,
            "agent": agent,
            "session_file": record["path"],
            "touched_total": len(touched),
            "touched_in_project": len(kept),
            "file_count": len(kept),
            "total_bytes": sum(item.size for item in kept),
            "verdicts": _verdict_counts(kept),
            "injection": _injection_counts(kept),
            "actions": _action_counts(kept),
        }
    )
    try:
        result.meta["session_mtime"] = os.path.getmtime(record["path"])
    except OSError:
        result.meta["session_mtime"] = None
    return result


def _duplicates_records(raw, now):
    """给扫描时用：把记录转成带 index 的轻量对象做重复判定。"""
    proxy = []
    for position, item in enumerate(raw, start=1):
        proxy.append(
            Artifact(
                index=position,
                path=item["path"],
                relpath=item["relpath"],
                size=item["size"],
                mtime=item["mtime"],
                kind="unknown",
                injection="否",
                injection_reason="",
                verdict="未知",
            )
        )
    return _duplicates(proxy)


def _clusters(artifacts):
    grouped = OrderedDict()
    for item in artifacts:
        data = grouped.setdefault(item.cluster, {"cluster": item.cluster, "files": 0, "bytes": 0, "clearable_bytes": 0})
        data["files"] += 1
        data["bytes"] += item.size
        if item.verdict == "可清":
            data["clearable_bytes"] += item.size
    return sorted(grouped.values(), key=lambda entry: entry["bytes"], reverse=True)


def _hazards(artifacts):
    found = []
    for item in artifacts:
        name = os.path.basename(item.path).lower()
        if item.kind == "credential" or name in core.CREDENTIAL_NAMES:
            found.append(
                {
                    "code": "credential",
                    "path": item.path,
                    "size": item.size,
                    "note": "疑似凭据文件，报告不打印内容",
                }
            )
        elif item.kind in ("instruction", "memory") and item.size == 0:
            found.append({"code": "empty_injection", "path": item.path, "size": 0, "note": "0 字节注入口"})
        elif core.is_huge_injection(item.kind, item.size, os.path.basename(item.path)):
            found.append(
                {
                    "code": "huge_injection",
                    "path": item.path,
                    "size": item.size,
                    "note": "注入口超过 %d KB" % (kinds.HUGE_INJECTION_BYTES // 1024),
                }
            )
    return found


def _verdict_counts(artifacts):
    counts = OrderedDict((("可清", 0), ("保留", 0), ("未知", 0)))
    for item in artifacts:
        counts[item.verdict] = counts.get(item.verdict, 0) + 1
    return counts


def _injection_counts(artifacts):
    counts = OrderedDict((("是", 0), ("可能", 0), ("否", 0)))
    for item in artifacts:
        counts[item.injection] = counts.get(item.injection, 0) + 1
    return counts


def _action_counts(artifacts):
    counts = OrderedDict((("读", 0), ("写", 0), ("未定", 0)))
    for item in artifacts:
        key = item.action or "未定"
        counts[key] = counts.get(key, 0) + 1
    return counts


def _iso(timestamp):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(timestamp))
