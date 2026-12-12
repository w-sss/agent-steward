"""沉淀：把值得留的产物写成 Obsidian 笔记，原文内嵌，来源可追。

人用 `--note` 说明为什么留——这句就是“人确认来源”的凭据，也写进笔记。
"""

import datetime
import hashlib
import os
import re

MAX_EMBED = 200 * 1024
INDEX_NAME = "INDEX.md"
MARKER_START = "<!-- steward:index -->"
MARKER_END = "<!-- /steward:index -->"
TEXT_EXTENSIONS = "md markdown txt py js ts json yaml yml toml ini ps1 sh bat zsh cpp h c hpp java go rs sql html css csv log cfg conf".split()


class SedimentError(Exception):
    """沉淀目标或输入不对。"""


def folder(vault):
    return os.path.join(vault, "steward")


def slugify(name):
    stem = os.path.splitext(os.path.basename(name))[0]
    cleaned = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "-", stem).strip("-")
    return (cleaned or "artifact")[:40]


def _read_bytes(path):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as error:
        raise SedimentError("读不了 %s：%s" % (path, error))


def _decodes(data):
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _looks_binary(data):
    head = data[:8192]
    if b"\x00" in head:
        return True
    return not _decodes(head)


def _fence_language(name):
    ext = os.path.splitext(name)[1].lstrip(".").lower()
    aliases = {"md": "markdown", "markdown": "markdown", "py": "python", "js": "javascript", "ts": "typescript", "ps1": "powershell", "yml": "yaml", "bat": "bat", "sh": "bash"}
    if ext in aliases:
        return aliases[ext]
    return ext if ext in TEXT_EXTENSIONS else "text"


def _fence(text, language):
    ticks = "```"
    while ticks in text:
        ticks += "`"
    return ticks + language


def build_note(artifact, note, today=None, now=None):
    """返回 (文件名, Markdown 正文)。"""
    stamp = now or datetime.datetime.now()
    date = (today or stamp.date()).isoformat()
    name = os.path.basename(artifact.path)
    data = _read_bytes(artifact.path)
    digest = hashlib.sha256(data).hexdigest()

    lines = [
        "---",
        "date: %s" % date,
        "type: sediment",
        "tags: [steward, sediment, %s]" % (artifact.kind or "unknown"),
        "source: %s" % artifact.path.replace("\\", "\\\\"),
        "size: %d" % len(data),
        "sha256: %s" % digest,
        "kind: %s" % (artifact.kind or "unknown"),
        "verdict: %s" % (artifact.verdict or "未知"),
        "---",
        "",
        "# %s" % name,
        "",
        "> 留存原因：%s" % note.strip(),
        "",
        "- 原路径：`%s`" % artifact.path,
        "- 体积：%d 字节" % len(data),
        "- SHA-256：`%s`" % digest,
        "",
    ]

    if artifact.verdict == "可清":
        lines += [
            "> 注意：这份产物在扫描里被判为可清；留存后可以按原计划清理原位置。",
            "",
        ]

    lines.append("## 原文")
    lines.append("")
    if _looks_binary(data):
        lines.append("*二进制文件，未内嵌；按上面的原路径与 SHA-256 找回。*")
    elif len(data) > MAX_EMBED:
        lines.append("*文件超过 %d KB，未内嵌；按上面的原路径与 SHA-256 找回。*" % (MAX_EMBED // 1024))
    else:
        text = data.decode("utf-8", "replace")
        fence = _fence(text, _fence_language(name))
        lines += [fence, text.rstrip(), fence]
    lines.append("")

    filename = "%s-%s.md" % (date, slugify(name))
    return filename, "\n".join(lines)


def _unique_path(directory, filename):
    candidate = os.path.join(directory, filename)
    if not os.path.exists(candidate):
        return candidate
    stem, ext = os.path.splitext(filename)
    index = 2
    while True:
        candidate = os.path.join(directory, "%s-%d%s" % (stem, index, ext))
        if not os.path.exists(candidate):
            return candidate
        index += 1


def _index_skeleton():
    return "\n".join(
        [
            "# steward 沉淀索引",
            "",
            "由 `steward sediment` 追加；每行对应一份内嵌了原文的笔记。",
            "",
            MARKER_START,
            "",
            "| 日期 | 笔记 | 来源 | 原因 |",
            "| --- | --- | --- | --- |",
            MARKER_END,
            "",
        ]
    )


def append_index(vault, rows):
    target = os.path.join(folder(vault), INDEX_NAME)
    if os.path.exists(target):
        with open(target, "r", encoding="utf-8") as handle:
            text = handle.read()
    else:
        text = _index_skeleton()

    if MARKER_START not in text or MARKER_END not in text:
        raise SedimentError("%s 存在但不是 steward 写的索引（缺标记），没有动它" % target)

    additions = "".join(
        "| %s | %s | %s | %s |\n" % (row["date"], row["name"], row["source"], row["reason"])
        for row in rows
    )
    text = text.replace(MARKER_END, additions + MARKER_END)

    temp = target + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temp, target)


def sediment(vault, artifacts, note, now=None):
    """把 artifacts 写进 vault，返回 [(artifact, 笔记路径)]。"""
    if not note or not note.strip():
        raise SedimentError("需要 --note 说明为什么值得留（人确认来源）")
    if not os.path.isdir(vault):
        raise SedimentError("vault 目录不存在：%s" % vault)
    if not artifacts:
        raise SedimentError("没有选中任何产物")
    directory = folder(vault)
    os.makedirs(directory, exist_ok=True)

    stamp = now or datetime.datetime.now()
    results = []
    rows = []
    for artifact in artifacts:
        filename, body = build_note(artifact, note, now=stamp)
        target = _unique_path(directory, filename)
        temp = target + ".tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            handle.write(body)
        os.replace(temp, target)
        results.append((artifact, target))
        rows.append(
            {
                "date": stamp.date().isoformat(),
                "name": os.path.basename(target),
                "source": artifact.path,
                "reason": note.strip().replace("|", "\\|"),
            }
        )

    append_index(vault, rows)
    return results
