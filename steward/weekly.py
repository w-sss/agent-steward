"""周报：把扫描历史压成"这一周该注意什么、该先清哪一簇"。"""

import json
import os
import time

from . import history, report, state


def _plans(state_dir):
    folder = state.plans_dir(state_dir)
    if not os.path.isdir(folder):
        return []
    found = []
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, name), "r", encoding="utf-8") as handle:
                found.append(json.load(handle))
        except (OSError, ValueError):
            continue
    return found


def _sum_bytes(records):
    return sum(record.get("total_bytes", 0) for record in records)


def _clearable_bytes(record):
    return sum(
        cluster.get("clearable_bytes", 0)
        for cluster in record.get("clusters") or []
    )


def summarize(records, days, state_dir, now=None):
    latest = history.latest_by_target(records)
    previous = {}
    for record in records:
        target = record.get("target") or record.get("root")
        if target not in previous:
            previous[target] = record

    hazards = []
    seen = set()
    for record in latest.values():
        for hazard in record.get("hazards") or []:
            key = (hazard.get("code"), hazard.get("path"))
            if key in seen:
                continue
            seen.add(key)
            hazard = dict(hazard)
            hazard["target"] = record.get("target")
            hazards.append(hazard)

    clusters = []
    for record in latest.values():
        for cluster in record.get("clusters") or []:
            if cluster.get("clearable_bytes", 0) <= 0:
                continue
            item = dict(cluster)
            item["target"] = record.get("target")
            clusters.append(item)
    clusters.sort(key=lambda item: item["clearable_bytes"], reverse=True)

    plans = {"planned": 0, "applied": 0, "restored": 0, "outstanding": []}
    stamp_now = now or time.time()
    for plan in _plans(state_dir):
        status = plan.get("status", "planned")
        plans[status] = plans.get(status, 0) + 1
        if status == "planned":
            created = history._parse_ts(plan.get("created", ""))
            age_days = int((stamp_now - created) // 86400) if created else 0
            plans["outstanding"].append(
                {
                    "id": plan.get("id"),
                    "path": os.path.join(state.plans_dir(state_dir), "%s.json" % plan.get("id")),
                    "items": len(plan.get("items") or []),
                    "age_days": age_days,
                }
            )
    plans["outstanding"].sort(key=lambda item: item["age_days"], reverse=True)
    plans["stale"] = len([item for item in plans["outstanding"] if item["age_days"] >= 7])

    injection = {"是": 0, "可能": 0}
    for record in latest.values():
        for key in injection:
            injection[key] += (record.get("injection") or {}).get(key, 0)

    return {
        "days": days,
        "live": False,
        "session_targets": len(
            [record for record in latest.values() if record.get("scope") == "session"]
        ),
        "scans": len(records),
        "targets": sorted(latest),
        "total_bytes": _sum_bytes(latest.values()),
        "clearable_bytes": sum(_clearable_bytes(record) for record in latest.values()),
        "baseline_bytes": _sum_bytes(previous.values()),
        "hazards": hazards,
        "clusters": clusters[:8],
        "plans": plans,
        "injection": injection,
    }


def render(summary, window_days=None):
    days = window_days or summary["days"]
    lines = ["# 周报（最近 %d 天）" % days, ""]
    lines.append(
        "窗口内 %d 次扫描，覆盖 %d 个范围。" % (summary["scans"], len(summary["targets"]))
    )
    if summary.get("live"):
        lines.append("数据已现场复扫（`--live`）。")
    else:
        lines.append("数据来自扫描历史快照；加 `--live` 会先复扫再汇总。")
    if summary["scans"] == 0:
        lines.append("")
        lines.append("还没有扫描记录。先跑一次 `python -m steward scan --workspace .`。")
        return "\n".join(lines)

    total = summary["total_bytes"]
    clearable = summary["clearable_bytes"]
    share = (100.0 * clearable / total) if total else 0.0
    trend = total - summary["baseline_bytes"]
    lines.append(
        "最新合计 %s，其中可清 %s（%.1f%%）；与窗口起点相比 %s。"
        % (
            report.human_bytes(total),
            report.human_bytes(clearable),
            share,
            ("+" if trend >= 0 else "-") + report.human_bytes(abs(trend)),
        )
    )
    lines.append(
        "注入口：自动进上下文 %d 处、可能进上下文 %d 处。"
        % (summary["injection"].get("是", 0), summary["injection"].get("可能", 0))
    )
    if summary.get("session_targets"):
        lines.append(
            "（合计含 %d 次会话登记；agent 家目录总量以 `audit` 为准。）"
            % summary["session_targets"]
        )

    hazards = summary["hazards"]
    lines.append("")
    lines.append("## 需要你注意")
    if not hazards:
        lines.append("- 无（0 字节注入口、超大注入口、凭据都对上了）")
    else:
        lines.append("- %d 项（去重后）：" % len(hazards))
        for hazard in hazards[:10]:
            lines.append(
                "- [%s] %s（%s）"
                % (hazard.get("code"), hazard.get("path"), report.human_bytes(hazard.get("size", 0)))
            )

    lines.append("")
    lines.append("## 可清的大头")
    if not summary["clusters"]:
        lines.append("- 无")
    else:
        lines.append("| 目录簇 | 范围 | 文件数 | 体积 | 其中可清 |")
        lines.append("| --- | --- | ---: | ---: | ---: |")
        for cluster in summary["clusters"]:
            lines.append(
                "| %s | %s | %d | %s | %s |"
                % (
                    cluster.get("cluster"),
                    cluster.get("target"),
                    cluster.get("files", 0),
                    report.human_bytes(cluster.get("bytes", 0)),
                    report.human_bytes(cluster.get("clearable_bytes", 0)),
                )
            )

    plans = summary["plans"]
    lines.append("")
    lines.append("## 计划")
    if not plans["planned"] and not plans["applied"] and not plans["restored"]:
        lines.append("- 没有计划文件")
    else:
        lines.append(
            "- 已起草 %d：执行 %d、还原 %d、待处理 %d"
            % (plans["planned"], plans["applied"], plans["restored"], len(plans["outstanding"]))
        )
        for plan in plans["outstanding"][:5]:
            lines.append(
                "- 待处理：%s（%d 项，%d 天前）%s"
                % (
                    plan["id"],
                    plan["items"],
                    plan["age_days"],
                    "（放太久：执行或作废）" if plan["age_days"] >= 7 else "",
                )
            )
        if plans.get("stale"):
            lines.append("- 其中 %d 个待处理计划已放 7 天以上，建议这周内处理或作废。" % plans["stale"])

    lines.append("")
    lines.append("## 建议")
    if summary["clusters"]:
        top = summary["clusters"][0]
        lines.append(
            "- 先处理最大的一簇：%s/%s，可清 %s"
            % (top.get("target"), top.get("cluster"), report.human_bytes(top.get("clearable_bytes", 0)))
        )
        lines.append("- 看完再 `plan --select` 起草，`apply --yes` 执行；原件进隔离区，随时 `restore`。")
    elif clearable:
        lines.append("- 有可清项但不成簇：用 `scan --full` 逐条看，再挑编号。")
    else:
        lines.append("- 这周没有可清的东西；保持注入口不超 20 KB 即可。")
    return "\n".join(lines)


def render_json(summary):
    payload = dict(summary)
    return json.dumps(payload, ensure_ascii=False, indent=2)
