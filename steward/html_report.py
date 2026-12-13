"""可视化报告：把一次扫描 + 隔离区现状渲染成一个自包含 HTML 文件。

不引第三方库、不联网：所有样式内联，数字全部来自已有结果，图表是 CSS 条。
"""

import html
import json
import os
import time

from . import __version__, report, state


def _esc(text):
    return html.escape(str(text), quote=True)


def _plans(state_dir):
    folder = state.plans_dir(state_dir)
    if not os.path.isdir(folder):
        return []
    plans = []
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, name), "r", encoding="utf-8") as handle:
                plans.append(json.load(handle))
        except (OSError, ValueError):
            continue
    return plans


def _dir_stats(path):
    files = 0
    size = 0
    for root, _dirs, names in os.walk(path):
        for name in names:
            try:
                size += os.path.getsize(os.path.join(root, name))
                files += 1
            except OSError:
                continue
    return files, size


def collect(results, state_dir, skipped=None, workspaces=None, days=7, now=None, scope_label=""):
    """把扫描结果、计划和隔离区合成一份渲染模型。"""
    from . import audit, bundles

    summary = audit.summarize(results, skipped=skipped)
    plans = _plans(state_dir)

    applied = [plan for plan in plans if plan.get("status") in ("applied", "partially_deleted", "deleting")]
    moved_items = 0
    moved_bytes = 0
    for plan in applied:
        for item in plan.get("items") or []:
            if item.get("deleted_at") or not os.path.isfile(item.get("dest", "")):
                continue
            moved_items += 1
            try:
                moved_bytes += os.path.getsize(item["dest"])
            except OSError:
                continue
    pending = [plan for plan in plans if plan.get("status") == "planned"]

    quarantine_root = state.quarantine_root(state_dir)
    quarantine = []
    for plan in applied:
        folder = os.path.join(quarantine_root, plan.get("id", ""))
        if not os.path.isdir(folder):
            continue
        active = [
            item
            for item in plan.get("items") or []
            if not item.get("deleted_at") and os.path.isfile(item.get("dest", ""))
        ]
        if not active:
            continue
        size = sum(os.path.getsize(item["dest"]) for item in active if os.path.isfile(item["dest"]))
        quarantine.append(
            {
                "id": plan.get("id"),
                "created": plan.get("created", ""),
                "items": len(active),
                "bytes": size,
                "files_on_disk": len(active),
                "restore": 'steward restore "%s" --yes'
                % os.path.join(state.plans_dir(state_dir), "%s.json" % plan.get("id")),
            }
        )
    quarantine_bytes = sum(item["bytes"] for item in quarantine)

    injection_items = []
    unknown_items = []
    for result in results:
        agent = (result.meta or {}).get("agent") or result.root
        for item in result.artifacts:
            if item.injection in ("是", "可能"):
                injection_items.append(
                    {
                        "agent": agent,
                        "path": item.path,
                        "size": item.size,
                        "injection": item.injection,
                        "kind": item.kind,
                    }
                )
            if item.verdict == "未知":
                unknown_items.append(
                    {"agent": agent, "path": item.path, "size": item.size}
                )
    injection_items.sort(key=lambda item: item["size"], reverse=True)
    unknown_items.sort(key=lambda item: item["size"], reverse=True)

    history = _history_points(state_dir, days, now)
    totals = summary["totals"]
    collections = bundles.build(results)
    model = {
        "generated": time.strftime("%Y-%m-%d %H:%M", time.localtime(now or time.time())),
        "version": __version__,
        "scope_label": scope_label,
        "workspaces": list(workspaces or []),
        "rows": summary["rows"],
        "collections": collections,
        "collection_groups": bundles.by_agent(collections),
        "totals": totals,
        "injection": summary["injection"],
        "hazards": summary["hazards"],
        "injection_items": injection_items[:40],
        "unknown_items": unknown_items[:12],
        "plans": {
            "applied": len(applied),
            "moved_items": moved_items,
            "moved_bytes": moved_bytes,
            "pending": len(pending),
            "pending_items": sum(len(plan.get("items") or []) for plan in pending),
        },
        "quarantine": quarantine,
        "quarantine_bytes": quarantine_bytes,
        "history": history,
        "skipped": summary["skipped"],
        "next_steps": _next_steps(summary, quarantine_bytes, pending),
    }
    return model


def _history_points(state_dir, days, now):
    from . import history

    records = history.within(history.load(state_dir), days, now=now)
    latest = {}
    for record in records:
        stamp = history._parse_ts(record.get("ts"))
        if stamp is None:
            continue
        key = time.strftime("%m-%d", time.localtime(stamp))
        latest[key] = max(latest.get(key, 0), record.get("total_bytes", 0))
    return [{"date": key, "bytes": value} for key, value in sorted(latest.items())]


def _next_steps(summary, quarantine_bytes, pending):
    steps = []
    if summary["hazards"].get("empty_injection"):
        steps.append("先处理空注入口：占着位置却什么也没告诉模型。")
    if summary["hazards"].get("huge_injection"):
        steps.append("拆超大注入口：细节挪到按需读的文档，注入口只留导航。")
    if summary["hazards"].get("credential"):
        steps.append("确认凭据文件的权限，必要时轮换；工具只列路径，不读内容。")
    clearable = summary["totals"]["clearable_bytes"]
    if clearable:
        steps.append(
            "还有 %s 可清：挑最大的 agent 跑 scan --agent，再 plan --select。"
            % report.human_bytes(clearable)
        )
    if quarantine_bytes:
        steps.append(
            "隔离区里有 %s：可还原某一份，或在 steward ui 中逐计划确认永久删除。"
            % report.human_bytes(quarantine_bytes)
        )
    if pending:
        steps.append("有 %d 份计划还没执行，确认后 apply。" % len(pending))
    if not steps:
        steps.append("这轮没有要处理的；保持注入口在 6–20 KB 即可。")
    return steps


def _bar(value, maximum, color):
    width = 0 if not maximum else max(2, int(round(100.0 * value / maximum)))
    return (
        '<div class="bar"><span style="width:%d%%;background:%s"></span></div>'
        % (width, color)
    )


def table(model):
    """给 agent 读的紧凑表格：只到合集层，几百字，不落盘。"""
    totals = model["totals"]
    hazards = model.get("hazards") or {}
    lines = ["范围：%s · 生成于 %s" % (model.get("scope_label") or "全部", model["generated"])]
    lines.append(
        "共 %d 件 / %s；可清 %s；注入口 %d 处；隔离区 %s"
        % (
            totals["files"],
            report.human_bytes(totals["bytes"]),
            report.human_bytes(totals["clearable_bytes"]),
            model["injection"].get("是", 0) + model["injection"].get("可能", 0),
            report.human_bytes(model["quarantine_bytes"]),
        )
    )
    lines.append("")
    lines.append("| agent | 合集 | 用途 | 件数 | 体积 | 可清 | 最近 |")
    lines.append("| --- | --- | --- | ---: | ---: | ---: | --- |")
    for group in model.get("collection_groups") or []:
        for collection in group["collections"]:
            lines.append(
                "| %s | %s | %s | %d | %s | %s | %s |"
                % (
                    group["agent"],
                    collection["name"],
                    collection["purpose"],
                    collection["files"],
                    report.human_bytes(collection["bytes"]),
                    report.human_bytes(collection["clearable_bytes"]),
                    collection["newest_text"],
                )
            )
    counts = {code: len(items or []) for code, items in hazards.items()}
    if any(counts.values()):
        lines.append("")
        lines.append(
            "危险项：空注入口 %d、超大注入口 %d、凭据 %d（路径见 HTML 或 --json）"
            % (counts.get("empty_injection", 0), counts.get("huge_injection", 0), counts.get("credential", 0))
        )
    lines.append("")
    lines.append("文件明细与操作命令：steward report（HTML），或 --json 取机器数据。")
    return "\n".join(lines)


def render(model):
    totals = model["totals"]
    clearance = totals["clearable_bytes"]
    share = (100.0 * clearance / totals["bytes"]) if totals["bytes"] else 0.0
    max_agent = max([row["bytes"] for row in model["rows"]] or [1])
    max_hist = max([point["bytes"] for point in model["history"]] or [1])

    parts = []
    parts.append(
        """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>steward 报告 · %(generated)s</title>
<style>
:root{color-scheme:light dark;--bg:#0f1216;--fg:#e8ecf1;--muted:#9aa5b1;--card:#171c23;--line:#2a323d;
--ok:#3fb950;--warn:#d29922;--bad:#f85149;--accent:#58a6ff}
@media (prefers-color-scheme:light){:root{--bg:#f6f8fa;--fg:#1f2328;--muted:#57606a;--card:#fff;--line:#d0d7de;--ok:#1a7f37;--warn:#9a6700;--bad:#cf222e;--accent:#0969da}}
*{box-sizing:border-box}body{margin:0;padding:32px;background:var(--bg);color:var(--fg);
font:15px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
h1{font-size:26px;margin:0 0 4px}h2{font-size:19px;margin:32px 0 12px}
.sub{color:var(--muted);font-size:13px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-top:20px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}
.kpi b{display:block;font-size:22px}.kpi span{color:var(--muted);font-size:12px}
table{width:100%%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
th,td{text-align:left;padding:8px 12px;border-bottom:1px solid var(--line);font-size:13px;vertical-align:top}
th{color:var(--muted);font-weight:500;background:rgba(127,127,127,.06)}
tr:last-child td{border-bottom:0}code{font-family:Consolas,monospace;font-size:12px}
.bar{height:8px;background:rgba(127,127,127,.18);border-radius:4px;overflow:hidden;min-width:90px}
.bar span{display:block;height:100%%;border-radius:4px}
.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}
.spark{display:flex;align-items:flex-end;gap:6px;height:90px;margin-top:8px}
.spark div{flex:1;background:var(--accent);opacity:.75;border-radius:3px 3px 0 0;min-height:3px}
.note{color:var(--muted);font-size:12px;margin-top:6px}
ul{margin:8px 0;padding-left:20px}li{margin:4px 0}
</style></head><body>
"""
        % {"generated": _esc(model["generated"])}
    )

    parts.append("<h1>steward 报告</h1>")
    scope = []
    if model.get("scope_label"):
        scope.append("范围：" + _esc(model["scope_label"]))
    if model["workspaces"]:
        scope.append("工作区：" + "、".join(_esc(item) for item in model["workspaces"]))
    scope.append("agent 家目录：%d 个" % len(model["rows"]))
    if model["skipped"]:
        scope.append("未安装：" + "、".join(_esc(item) for item in model["skipped"]))
    parts.append('<div class="sub">%s · 生成于 %s · v%s</div>' % (" · ".join(scope), _esc(model["generated"]), _esc(model["version"])))

    parts.append('<div class="kpis">')
    cards = [
        ("扫描总量", "%d 件 / %s" % (totals["files"], report.human_bytes(totals["bytes"])), ""),
        ("可清", "%s（%.1f%%）" % (report.human_bytes(clearance), share), "ok"),
        ("未知（不动）", "%d 件" % totals["unknown_count"], "warn"),
        ("注入口", "%d 处 / %s" % (model["injection"].get("是", 0) + model["injection"].get("可能", 0), report.human_bytes(totals["surface_bytes"])), ""),
        ("已移入隔离区", "%s（%d 件）" % (report.human_bytes(model["quarantine_bytes"]), sum(item["items"] for item in model["quarantine"])), ""),
        ("待执行计划", "%d 份 / %d 件" % (model["plans"]["pending"], model["plans"]["pending_items"]), ""),
    ]
    for label, value, tone in cards:
        parts.append('<div class="kpi"><b class="%s">%s</b><span>%s</span></div>' % (tone, _esc(value), _esc(label)))
    parts.append("</div>")

    parts.append("<h2>各 agent 体积</h2>")
    parts.append("<table><tr><th>agent</th><th>体积</th><th style='width:32%'>占比</th><th>可清</th><th>注入口</th><th>未知</th></tr>")
    for row in model["rows"]:
        surface = row["injection"].get("是", 0) + row["injection"].get("可能", 0)
        parts.append(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%d</td><td>%d</td></tr>"
            % (
                _esc(row["agent"]),
                report.human_bytes(row["bytes"]),
                _bar(row["bytes"], max_agent, "var(--accent)"),
                report.human_bytes(row["clearable_bytes"]),
                surface,
                row["unknown_count"],
            )
        )
    parts.append("</table>")

    parts.append("<h2>合集：先看这一层</h2>")
    parts.append(
        '<div class="note">合集 = 同一 agent 下、同一个一级目录（或根目录）的一组产物。'
        "安全裁定不变。文件明细默认折叠。</div>"
    )
    groups = model.get("collection_groups") or []
    if not groups:
        parts.append('<div class="note">这次没有产物。</div>')
    for group in groups:
        parts.append(
            "<details open><summary style='cursor:pointer;margin:12px 0 6px'><b>%s</b>"
            " · %d 个合集 · %s · 可清 %s</summary>"
            % (
                _esc(group["agent"]),
                len(group["collections"]),
                report.human_bytes(group["bytes"]),
                report.human_bytes(group["clearable_bytes"]),
            )
        )
        parts.append(
            "<table><tr><th>合集</th><th>用途</th><th>文件</th><th>体积</th>"
            "<th>可清</th><th>最近</th></tr>"
        )
        for collection in group["collections"]:
            parts.append(
                "<tr><td><code>%s</code><br><span class='note'>%s</span></td>"
                "<td>%s</td><td>%d</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                % (
                    _esc(collection["name"]),
                    _esc(collection["path"]),
                    _esc(collection["purpose"]),
                    collection["files"],
                    report.human_bytes(collection["bytes"]),
                    report.human_bytes(collection["clearable_bytes"]),
                    _esc(collection["newest_text"]),
                )
            )
        parts.append("</table>")
        for collection in group["collections"]:
            files = collection.get("top_files") or []
            if not files:
                continue
            parts.append(
                "<details><summary style='cursor:pointer;color:var(--muted);font-size:13px'>"
                "文件明细：%s（%d 件，按体积取前 %d）</summary>"
                % (_esc(collection["name"]), collection["files"], len(files))
            )
            parts.append("<table><tr><th>文件</th><th>类型</th><th>大小</th><th>裁定</th><th>注入</th></tr>")
            for item in files:
                tone = "ok" if item["verdict"] == "可清" else ""
                parts.append(
                    "<tr><td><code>%s</code></td><td>%s</td><td>%s</td>"
                    "<td class='%s'>%s</td><td>%s</td></tr>"
                    % (
                        _esc(item["name"]),
                        _esc(item["type_label"]),
                        report.human_bytes(item["size"]),
                        tone,
                        _esc(item["verdict"]),
                        _esc(item["injection"]),
                    )
                )
            parts.append("</table>")
            parts.append("<div class='note'>只读复查：<code>%s</code></div>" % _esc(collection["action"]))
            parts.append("</details>")
        parts.append("</details>")

    if model["history"]:
        parts.append("<h2>最近 %d 天扫描体积</h2>" % 7)
        parts.append('<div class="spark">')
        for point in model["history"]:
            height = max(4, int(round(100.0 * point["bytes"] / max_hist)))
            parts.append(
                '<div style="height:%d%%" title="%s：%s"></div>'
                % (height, _esc(point["date"]), _esc(report.human_bytes(point["bytes"])))
            )
        parts.append("</div>")
        parts.append('<div class="note">按天取当天最大一次扫描的体积；空白天表示那天没扫。</div>')

    hazards = model["hazards"]
    parts.append("<h2>注入口与危险项</h2>")
    parts.append(
        '<div class="note">注入口 = 新会话会自动交给模型的文件。空文件占位、超大文件吃 token、明文凭据会泄露。</div>'
    )
    for title, code, hint in (
        ("空注入口", "empty_injection", "0 字节，占着位置却什么也没说"),
        ("超大注入口", "huge_injection", "超过 20 KB，每轮都交给模型"),
        ("凭据（只列路径，不读内容）", "credential", "确认权限并考虑轮换"),
    ):
        items = hazards.get(code) or []
        parts.append("<h3>%s（%d）</h3>" % (_esc(title), len(items)))
        if not items:
            parts.append('<div class="note">无</div>')
            continue
        parts.append("<table><tr><th>agent</th><th>路径</th><th>大小</th></tr>")
        for item in items[:20]:
            parts.append(
                "<tr><td>%s</td><td><code>%s</code></td><td>%s</td></tr>"
                % (_esc(item.get("agent")), _esc(item.get("path")), report.human_bytes(item.get("size", 0)))
            )
        parts.append("</table>")

    if model["injection_items"]:
        parts.append("<h3>会进上下文的文件（按体积）</h3>")
        parts.append("<table><tr><th>agent</th><th>路径</th><th>大小</th><th>判定</th></tr>")
        for item in model["injection_items"][:25]:
            tone = "warn" if item["injection"] == "可能" else ""
            parts.append(
                "<tr><td>%s</td><td><code>%s</code></td><td>%s</td><td class='%s'>%s</td></tr>"
                % (_esc(item["agent"]), _esc(item["path"]), report.human_bytes(item["size"]), tone, _esc(item["injection"]))
            )
        parts.append("</table>")

    parts.append("<h2>隔离区是什么</h2>")
    parts.append(
        '<div class="note">apply 会把文件移入 <code>~/.steward/quarantine/&lt;计划号&gt;/</code>，'
        "并保留 manifest（原路径、大小、SHA1）。之后可还原；也可在 steward ui 中逐计划检查并确认永久删除，计划和 manifest 会保留为收据。</div>"
    )
    if model["quarantine"]:
        parts.append("<table><tr><th>计划</th><th>时间</th><th>件数</th><th>仍在盘上</th><th>恢复命令</th></tr>")
        for item in model["quarantine"]:
            parts.append(
                "<tr><td><code>%s</code></td><td>%s</td><td>%d</td><td>%s</td><td><code>%s</code></td></tr>"
                % (
                    _esc(item["id"]),
                    _esc(item["created"]),
                    item["items"],
                    report.human_bytes(item["bytes"]),
                    _esc(item["restore"]),
                )
            )
        parts.append("</table>")
    else:
        parts.append('<div class="note">现在隔离区是空的（还没有执行过 apply）。</div>')

    if model["unknown_items"]:
        parts.append("<h2>未知项（默认不动）</h2>")
        parts.append("<table><tr><th>agent</th><th>路径</th><th>大小</th></tr>")
        for item in model["unknown_items"]:
            parts.append(
                "<tr><td>%s</td><td><code>%s</code></td><td>%s</td></tr>"
                % (_esc(item["agent"]), _esc(item["path"]), report.human_bytes(item["size"]))
            )
        parts.append("</table>")

    parts.append("<h2>这个工具能做什么 / 不能做什么</h2>")
    parts.append(
        """<div class="grid">
<div class="kpi"><b>能</b><span>扫描工作区、agent 家目录、单次会话碰过的文件；给每份产物带证据的裁定（可清/保留/未知）；按簇给清理计划；移入隔离区后可恢复；周报、会话结束自动登记、沉淀成笔记。</span></div>
<div class="kpi"><b>不能</b><span>不会自动删文件；隔离区的永久删除必须由人逐计划确认；不会改记忆或指令文件的内容；不会向页面展示凭据内容；不会拦在 agent 的 LLM 请求链路上（只能管输入文件、查回执）。</span></div>
</div>"""
    )

    parts.append("<h2>下一步</h2><ul>")
    for step in model["next_steps"]:
        parts.append("<li>%s</li>" % _esc(step))
    parts.append("</ul>")

    parts.append(
        """<h2>命令速查</h2>
<table><tr><th>命令</th><th>做什么</th></tr>
<tr><td><code>steward scan --workspace .</code></td><td>只读扫描当前项目</td></tr>
<tr><td><code>steward scan --agent codex</code></td><td>只读扫描某个 agent 家目录</td></tr>
<tr><td><code>steward plan --select 3,7-12</code></td><td>按编号起草清理计划（不动文件）</td></tr>
<tr><td><code>steward apply 计划.json --yes</code></td><td>执行：移入隔离区</td></tr>
<tr><td><code>steward restore 计划.json --yes</code></td><td>把隔离区里的东西放回原位</td></tr>
<tr><td><code>steward report --open</code></td><td>重新扫描并打开这份可视化报告</td></tr>
<tr><td><code>steward weekly</code></td><td>最近 7 天的周报</td></tr>
<tr><td><code>steward audit</code></td><td>机器级盘点</td></tr></table>"""
    )
    parts.append('<div class="note" style="margin-top:24px">steward · 只读扫描 → 计划 → 确认 → 隔离区 → 可恢复</div>')
    parts.append("</body></html>")
    return "\n".join(parts)


def write(model, out_dir, now=None):
    os.makedirs(out_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now or time.time()))
    path = os.path.join(out_dir, "report-%s.html" % stamp)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(render(model))
    return path
