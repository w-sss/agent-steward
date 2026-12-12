"""渲染：给人看的 Markdown、给机器的 JSON。两者同源，数字一致。"""

import json
import time

from . import kinds


def human_bytes(size):
    units = ("B", "KB", "MB", "GB", "TB")
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return "%d B" % value if unit == "B" else "%.1f %s" % (value, unit)
        value /= 1024.0
    return "%d B" % size


def human_time(timestamp):
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(timestamp))
    except (OSError, ValueError, OverflowError):
        return "未知"


def _evidence_text(item):
    codes = [note for _code, note in item.clears] + [note for _code, note in item.protects]
    return "；".join(codes) if codes else "无"


def render(result, full=False, limit=50, why=False, session_scope=False):
    lines = []
    meta = result.meta
    scope_label = {"workspace": "项目", "agent": "agent 家目录", "session": "会话"}[result.scope]
    lines.append("扫描范围：%s（%s）" % (scope_label, result.root))
    lines.append(
        "共 %d 个文件，合计 %s。"
        % (len(result.artifacts), human_bytes(sum(item.size for item in result.artifacts)))
    )
    if result.skipped_dirs:
        lines.append(
            "跳过 %d 个运行时目录，合计 %s（未计入清单）。"
            % (result.skipped_dirs, human_bytes(result.skipped_bytes))
        )
    verdicts = meta.get("verdicts") or {}
    if verdicts:
        lines.append(
            "建议：可清 %d · 保留 %d · 未知 %d。"
            % (verdicts.get("可清", 0), verdicts.get("保留", 0), verdicts.get("未知", 0))
        )
    injection = meta.get("injection") or {}
    if injection:
        lines.append(
            "注入：是 %d · 可能 %d · 否 %d。"
            % (injection.get("是", 0), injection.get("可能", 0), injection.get("否", 0))
        )
    if result.hazards:
        lines.append("有 %d 项需要注意（见下）。" % len(result.hazards))
    if session_scope:
        lines.append(
            "本次会话碰过 %d 个路径，其中 %d 个在项目内。"
            % (meta.get("touched_total", 0), meta.get("touched_in_project", 0))
        )
        actions = meta.get("actions") or {}
        if actions:
            lines.append(
                "动作：写 %d · 读 %d。" % (actions.get("写", 0), actions.get("读", 0))
            )

    if result.hazards:
        lines.append("")
        lines.append("## 需要你注意")
        for hazard in result.hazards:
            lines.append("- [%s] %s（%s）：%s" % (hazard["code"], hazard["path"], human_bytes(hazard["size"]), hazard["note"]))

    lines.append("")
    if not result.artifacts:
        lines.append("未发现产物：%s" % result.root)
        return "\n".join(lines)

    lines.append("## 清单")
    heads = ["编号", "大小", "修改时间", "类别", "注入", "建议"]
    aligns = ["---:", "---:", "---", "---", "---", "---"]
    if session_scope:
        heads.append("动作")
        aligns.append("---")
    if why:
        heads.append("证据")
        aligns.append("---")
    heads.append("路径")
    aligns.append("---")
    lines.append("| " + " | ".join(heads) + " |")
    lines.append("| " + " | ".join(aligns) + " |")

    shown = result.artifacts if full else result.artifacts[:limit]
    for item in shown:
        cells = [
            str(item.index),
            human_bytes(item.size),
            human_time(item.mtime),
            kinds.display(item.kind),
            item.injection,
            item.verdict,
        ]
        if session_scope:
            cells.append(item.action or "-")
        if why:
            cells.append(_evidence_text(item))
        cells.append(item.path)
        lines.append("| " + " | ".join(cells) + " |")
    if len(shown) < len(result.artifacts):
        lines.append("")
        lines.append(
            "（只显示前 %d 行，共 %d 行；用 --full 看全部，或用 --json 取机器可读结果。）"
            % (len(shown), len(result.artifacts))
        )

    if result.clusters and len(result.clusters) > 1:
        lines.append("")
        lines.append("## 目录簇")
        lines.append("| 目录 | 文件数 | 体积 | 其中可清 |")
        lines.append("| --- | ---: | ---: | ---: |")
        for cluster in result.clusters[:10]:
            lines.append(
                "| %s | %d | %s | %s |"
                % (
                    cluster["cluster"],
                    cluster["files"],
                    human_bytes(cluster["bytes"]),
                    human_bytes(cluster["clearable_bytes"]),
                )
            )

    lines.append("")
    lines.append("## 图例")
    for kind_id, (label, note) in kinds.KINDS.items():
        if any(item.kind == kind_id for item in result.artifacts):
            lines.append("- %s（%s）" % (label, note))
    return "\n".join(lines)


def render_json(result):
    return json.dumps(result.to_dict(), ensure_ascii=False, indent=2)
