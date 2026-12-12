"""机器级视图：把各 agent 家目录的注入口、可清体积与凭据合成一张图。

只做汇总，不重新判：每行数字都来自 scan_agent/scan_workspace 的结果。
"""

from . import report


def _row(result):
    meta = result.meta or {}
    artifacts = result.artifacts
    injection = meta.get("injection") or {}
    surface = sum(item.size for item in artifacts if item.injection in ("是", "可能"))
    return {
        "agent": meta.get("agent") or result.root,
        "scope": result.scope,
        "root": result.root,
        "files": len(artifacts),
        "bytes": sum(item.size for item in artifacts),
        "clearable_bytes": sum(item.size for item in artifacts if item.verdict == "可清"),
        "unknown_count": sum(1 for item in artifacts if item.verdict == "未知"),
        "surface_bytes": surface,
        "injection": dict(injection),
        "hazard_count": len(result.hazards),
    }


def summarize(results, skipped=None):
    rows = [_row(result) for result in results]
    rows.sort(key=lambda row: row["bytes"], reverse=True)

    hazards = {"credential": [], "huge_injection": [], "empty_injection": []}
    for result in results:
        agent = (result.meta or {}).get("agent") or result.root
        for hazard in result.hazards:
            hazards.setdefault(hazard["code"], []).append(
                {
                    "agent": agent,
                    "code": hazard["code"],
                    "path": hazard["path"],
                    "size": hazard["size"],
                }
            )

    injection = {"是": 0, "可能": 0, "否": 0}
    for row in rows:
        for key in injection:
            injection[key] += row["injection"].get(key, 0)

    return {
        "rows": rows,
        "skipped": list(skipped or []),
        "totals": {
            "files": sum(row["files"] for row in rows),
            "bytes": sum(row["bytes"] for row in rows),
            "clearable_bytes": sum(row["clearable_bytes"] for row in rows),
            "surface_bytes": sum(row["surface_bytes"] for row in rows),
            "unknown_count": sum(row["unknown_count"] for row in rows),
        },
        "injection": injection,
        "hazards": hazards,
        "hazard_count": sum(len(items) for items in hazards.values()),
    }


def render(summary, limit=20):
    totals = summary["totals"]
    clearable = totals["clearable_bytes"]
    share = (100.0 * clearable / totals["bytes"]) if totals["bytes"] else 0.0
    lines = ["# 机器级审计", ""]
    if not summary["rows"]:
        lines.append("没有扫到任何 agent 家目录。先确认对应客户端装过并跑过。")
        return "\n".join(lines)

    lines.append(
        "合计 %d 份 / %s；可清 %s（%.1f%%），未知 %d 份。"
        % (totals["files"], report.human_bytes(totals["bytes"]), report.human_bytes(clearable), share, totals["unknown_count"])
    )
    lines.append(
        "注入口 %d 处、合计 %s（自动进上下文 %d 处，可能进 %d 处）。"
        % (
            summary["injection"].get("是", 0) + summary["injection"].get("可能", 0),
            report.human_bytes(totals["surface_bytes"]),
            summary["injection"].get("是", 0),
            summary["injection"].get("可能", 0),
        )
    )
    if summary["skipped"]:
        lines.append("跳过（未安装）：%s" % "、".join(summary["skipped"]))
    lines.append("")

    lines.append("| agent | 文件数 | 体积 | 可清 | 注入口 | 注入口体积 | 未知 |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for row in summary["rows"]:
        surface_count = row["injection"].get("是", 0) + row["injection"].get("可能", 0)
        lines.append(
            "| %s | %d | %s | %s | %d | %s | %d |"
            % (
                row["agent"],
                row["files"],
                report.human_bytes(row["bytes"]),
                report.human_bytes(row["clearable_bytes"]),
                surface_count,
                report.human_bytes(row["surface_bytes"]),
                row["unknown_count"],
            )
        )

    def section(title, code, note):
        items = summary["hazards"].get(code) or []
        lines.append("")
        lines.append("## %s（%d）" % (title, len(items)))
        lines.append(note)
        for item in items[:limit]:
            lines.append("- [%s] %s（%s）" % (item["agent"], item["path"], report.human_bytes(item["size"])))
        if len(items) > limit:
            lines.append("- ……还有 %d 项，用 --limit 调大或看 JSON" % (len(items) - limit))

    section("超大注入口", "huge_injection", "超过 20 KB，每轮都会交给模型；拆小或移走。")
    section("空注入口", "empty_injection", "0 字节的 AGENTS.md / 记忆文件；要么写，要么删。")
    section("凭据", "credential", "只列路径，不读内容；确认权限与轮换。")

    lines.append("")
    lines.append("## 建议")
    if summary["hazards"].get("empty_injection"):
        lines.append("- 先处理空注入口：它们占着位置却什么也没告诉模型。")
    if summary["hazards"].get("huge_injection"):
        lines.append("- 再拆超大注入口：把细节挪到按需读的文档，注入口只留导航。")
    if clearable:
        lines.append("- 可清 %s：挑体积最大的 agent 跑 `scan --agent <名字>`，再 `plan --select`。" % report.human_bytes(clearable))
    if not summary["hazard_count"] and not clearable:
        lines.append("- 这轮没有要处理的；保持注入口在 6–20 KB 即可。")
    return "\n".join(lines)
