"""裁定核心：类别、注入倾向、证据与三态建议。

三条规则都是纯函数，输入是路径、大小、修改时间与少量上下文，
不读文件内容，也不访问网络——这样结果稳定、可测。
"""

import os
import time

from . import kinds

CODE_EXTS = frozenset(
    (
        ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".ps1", ".sh",
        ".bat", ".cmd", ".go", ".rs", ".java", ".kt", ".c", ".h", ".cpp",
        ".hpp", ".cs", ".rb", ".lua", ".php", ".sql",
    )
)
DOC_EXTS = frozenset((".md", ".markdown", ".txt", ".rst", ".adoc", ".org"))
LOG_EXTS = frozenset((".log", ".out", ".err"))
TEMP_EXTS = frozenset((".tmp", ".bak", ".swp", ".swo", ".dump", ".old", ".orig", ".part"))
CONFIG_EXTS = frozenset(
    (
        ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".db",
        ".sqlite", ".sqlite3", ".wal", ".shm", ".lock", ".properties",
    )
)
TEMP_TOKENS = ("tmp", "temp", "dump", "scratch", "export", "备份", "副本")

INSTRUCTION_NAMES = frozenset(
    (
        "agents.md", "claude.md", "agents.local.md", "claude.local.md",
        "gemini.md", "copilot-instructions.md",
    )
)
MEMORY_NAMES = frozenset(("memory.md", "memory_summary.md", "memories.md"))
CREDENTIAL_NAMES = frozenset(
    ("credentials.json", ".credentials.yaml", "credentials.yml", "auth.json", ".netrc", ".env")
)

# 运行时树：安装产物，不是用户资料，整棵跳过。
AGENT_RUNTIME_DIRS = frozenset(
    ("node_modules", "electron", "bin", "vendor", "runtimes", "runtime", "dsh-runtimes",
     "plugins", "dist", "build", "obj", "target", "packages", ".sandbox-bin")
)
ALWAYS_SKIP_DIRS = frozenset((".git", "__pycache__", ".steward"))

# 适配器声明的注入口：这些位置的次级文件标"可能"。
INJECTION_DIRS = (("docs", "agents"), (".cursor", "rules"), ("rules",))
INJECTION_DIR_PREFIXES = frozenset(("skills", "memories"))


def _parts(relpath):
    relpath = relpath.replace("\\", "/").strip("/")
    return tuple(p for p in relpath.split("/") if p)


def classify(relpath, scope, agent_kind=None):
    """把相对路径归到 kinds 里的某一类。"""
    parts = _parts(relpath)
    name = (parts[-1] if parts else relpath).lower()
    stem, ext = os.path.splitext(name)
    if not scope == "agent":
        return _classify_workspace(parts, name, ext)
    return _classify_agent(parts, name, ext)


def _classify_workspace(parts, name, ext):
    if name in INSTRUCTION_NAMES:
        return "instruction"
    if ext in TEMP_EXTS or any(token in name for token in TEMP_TOKENS) or any(part in TEMP_TOKENS for part in parts):
        return "workspace_temp"
    if ext in LOG_EXTS:
        return "logs"
    if ext in CODE_EXTS:
        return "workspace_script"
    if ext in DOC_EXTS:
        return "workspace_doc"
    return "workspace_other"


def _classify_agent(parts, name, ext):
    if name in CREDENTIAL_NAMES or "secrets" in parts:
        return "credential"
    if "skills" in parts:
        return "skill"
    if "memories" in parts or name in MEMORY_NAMES:
        return "memory"
    if name in INSTRUCTION_NAMES:
        return "instruction"
    if (
        "sessions" in parts
        or "archived_sessions" in parts
        or name.startswith("session-")
        or name.startswith("rollout-")
    ):
        return "session"
    if "logs" in parts or ext in LOG_EXTS or name.startswith("logs_"):
        return "logs"
    if ext in TEMP_EXTS or ".tmp" in name or ".bak" in name:
        return "cache"
    if any(part in ("cache", "caches", ".tmp", "tmp", "temp", "index", "indexes", ".sandbox") for part in parts):
        return "cache"
    if "storages" in parts:
        return "config"
    if ext in CONFIG_EXTS:
        return "config"
    return "unknown"


def injection(relpath, scope, project_has_instruction=False):
    """返回 (倾向, 原因)；倾向为 是 / 可能 / 否。"""
    parts = _parts(relpath)
    name = (parts[-1] if parts else relpath).lower()
    ext = os.path.splitext(name)[1]

    if name in INSTRUCTION_NAMES or name in MEMORY_NAMES:
        return "是", "属于注入口本身"
    if any(prefix in parts for prefix in INJECTION_DIR_PREFIXES):
        return "是", "位于技能/记忆目录"
    if len(parts) >= 2 and parts[-2] == ".cursor" and name in ("rules",):
        return "是", "属于规则文件"

    for prefix in INJECTION_DIRS:
        if parts[: len(prefix)] == prefix:
            return "可能", "位于 %s 下，可能被一并读取" % "/".join(prefix)

    if scope == "workspace" and project_has_instruction:
        if ext in (".md", ".markdown") and "docs" in parts[:1]:
            return "可能", "项目文档，可能被一并读取"
    return "否", "不在注入口链上"


def is_huge_injection(kind, size, name=""):
    """只有"会被读进上下文"的文本才算超大；技能里的脚本不算。"""
    if kind in ("instruction", "memory"):
        return size > kinds.HUGE_INJECTION_BYTES
    if kind == "skill" and name.lower().endswith((".md", ".txt")):
        return size > kinds.HUGE_INJECTION_BYTES
    return False


def _age_days(mtime, now):
    return max(0.0, (now - mtime) / 86400.0)


def _temporary_path(relpath):
    lowered = relpath.lower().replace("\\", "/")
    return any("/%s/" % token in "/%s/" % lowered for token in ("tmp", "temp", ".tmp"))


def evidence(artifact, context):
    """收集证据。artifact 需要 kind/size/mtime/relpath/injection_verdict。

    context: now, git_tracked(bool/None), agent_idle_days(float/None), duplicates(set)
    返回 (可清证据列表, 保护证据列表)，每条是 (代码, 人话)。
    """
    now = context.get("now") or time.time()
    age = _age_days(artifact["mtime"], now)
    clears = []
    protects = []

    kind = artifact["kind"]
    if kind in kinds.DISPOSABLE_KINDS:
        clears.append(("disposable_kind", "类别本身是一次性产物"))
    retention = kinds.RETENTION_DAYS.get(kind)
    if retention and age > retention:
        clears.append(("expired", "超过 %d 天保留期" % retention))
    if _temporary_path(artifact["relpath"]):
        clears.append(("temporary_path", "路径在临时目录下"))
    if artifact["relpath"] in (context.get("duplicates") or set()):
        clears.append(("duplicate", "与另一文件内容相同"))
    idle = context.get("agent_idle_days")
    if idle is not None and idle > 90:
        clears.append(("abandoned_agent", "所属 agent 已停用 %d 天" % int(idle)))
    if artifact["size"] == 0:
        clears.append(("empty", "0 字节"))

    if kind in kinds.PROTECTED_KINDS:
        protects.append(("protected_kind", "记忆/注入口/凭据/配置不自动建议"))
    if age < 7:
        protects.append(("fresh", "7 天内修改过"))
    if context.get("git_tracked"):
        protects.append(("git_tracked", "被 git 跟踪"))
    if artifact.get("injection_verdict") in ("是", "可能") or artifact.get("injection") in ("是", "可能"):
        protects.append(("injected", "会进入后续会话"))
    return clears, protects


def verdict(clears, protects):
    """三态建议：有保护证据则保留；两条以上可清证据才建议清；其余未知。"""
    if protects:
        return "保留"
    if len(clears) >= 2:
        return "可清"
    return "未知"
