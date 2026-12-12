"""内容指纹：只读文件头部一小段，回答"这是什么"，不读全文、不联网。

指纹只用于展示与建议，不参与"可清/保留"的安全裁定。
凭据类文件一律不读。
"""

import os
import re

MAX_READ = 4096
ERROR_WORDS = (b"error", b"exception", b"traceback", b"fatal", b"failed")
KEY_RE = re.compile(r'"([^"]{1,40})"\s*:')
MAGIC = (
    (b"\x28\xb5\x2f\xfd", "压缩包（zstd）"),
    (b"\x1f\x8b", "压缩包（gzip）"),
    (b"PK\x03\x04", "压缩包（zip）"),
    (b"\xfd7zXZ\x00", "压缩包（xz）"),
    (b"BZh", "压缩包（bzip2）"),
    (b"SQLite format 3\x00", "数据库（SQLite）"),
    (b"\x89PNG", "图片（PNG）"),
    (b"\xff\xd8\xff", "图片（JPEG）"),
    (b"%PDF", "PDF 文档"),
    (b"RIFF", "多媒体文件"),
)

TYPE_BY_EXT = {
    ".py": "Python 源码",
    ".js": "JavaScript 源码",
    ".mjs": "JavaScript 源码",
    ".cjs": "JavaScript 源码",
    ".ts": "TypeScript 源码",
    ".tsx": "TypeScript 界面代码",
    ".jsx": "JavaScript 界面代码",
    ".ps1": "PowerShell 脚本",
    ".sh": "Shell 脚本",
    ".bat": "批处理脚本",
    ".cmd": "批处理脚本",
    ".go": "Go 源码",
    ".rs": "Rust 源码",
    ".java": "Java 源码",
    ".c": "C 源码",
    ".h": "C 头文件",
    ".cpp": "C++ 源码",
    ".cs": "C# 源码",
    ".sql": "SQL",
    ".md": "Markdown 文档",
    ".markdown": "Markdown 文档",
    ".txt": "纯文本",
    ".rst": "文档",
    ".json": "JSON 数据",
    ".jsonl": "JSON 行记录",
    ".yaml": "YAML 配置",
    ".yml": "YAML 配置",
    ".toml": "TOML 配置",
    ".ini": "INI 配置",
    ".cfg": "配置文件",
    ".conf": "配置文件",
    ".log": "日志",
    ".out": "日志",
    ".err": "错误输出",
    ".csv": "CSV 数据",
    ".tsv": "TSV 数据",
    ".html": "网页",
    ".htm": "网页",
    ".css": "样式表",
    ".xml": "XML",
    ".png": "图片",
    ".jpg": "图片",
    ".jpeg": "图片",
    ".gif": "图片",
    ".webp": "图片",
    ".svg": "矢量图",
    ".ico": "图标",
    ".pdf": "PDF 文档",
    ".zip": "压缩包",
    ".gz": "压缩包",
    ".tar": "压缩包",
    ".7z": "压缩包",
    ".zst": "压缩包",
    ".exe": "可执行文件",
    ".dll": "动态库",
    ".so": "动态库",
    ".db": "数据库",
    ".sqlite": "数据库",
    ".sqlite3": "数据库",
    ".wal": "数据库日志",
    ".shm": "数据库共享内存",
    ".lock": "锁文件",
    ".tmp": "临时文件",
    ".bak": "备份文件",
    ".zst": "压缩包",
}


def _read_head(path, limit=MAX_READ):
    try:
        with open(path, "rb") as handle:
            return handle.read(limit)
    except OSError:
        return None


def _first_line(text):
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            line = line.lstrip("#").strip()
        return line[:120]
    return ""


def _type_label(ext, head_text, binary):
    label = TYPE_BY_EXT.get(ext)
    if label:
        return label
    if binary:
        return "二进制文件"
    stripped = head_text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        return "JSON 数据"
    if stripped[:15].lower().startswith("<!doctype") or stripped[:5].lower() == "<html":
        return "网页"
    return "文本"


def _head_text(text):
    """给人看的一句话：JSON 给字段名，其他给首行。"""
    stripped = text.lstrip()
    if stripped[:1] in ("{", "["):
        keys = []
        for key in KEY_RE.findall(stripped[:MAX_READ]):
            if key not in keys:
                keys.append(key)
        if keys:
            return "字段：" + "、".join(keys[:4])
        return "JSON 数据"
    return _first_line(text)


def fingerprint(path, size, kind=None):
    """返回指纹 dict；凭据不读，读不出来返回 None。"""
    if kind == "credential":
        return None
    head = _read_head(path)
    if head is None:
        return None

    ext = os.path.splitext(path)[1].lower()
    magic_label = ""
    for magic, label in MAGIC:
        if head.startswith(magic):
            magic_label = label
            break
    binary = b"\x00" in head[:512] or bool(magic_label)
    text = "" if binary else head.decode("utf-8", "replace")
    lowered = head.lower()
    error_hits = sum(lowered.count(word) for word in ERROR_WORDS)

    return {
        "type_label": magic_label or _type_label(ext, text, binary),
        "head": "" if binary else _head_text(text),
        "head_lines": 0 if binary else head.count(b"\n"),
        "binary": binary,
        "error_hits": error_hits,
        "truncated": size > len(head),
    }
