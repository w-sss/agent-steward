"""命令行入口：参数解析、错误信息与退出码。

退出码：0 正常；1 用法或输入错误；2 扫描完成但有需要人注意的发现。
"""

import argparse
import json
import os
import sys
from types import SimpleNamespace

from . import (
    audit,
    history,
    html_report,
    install,
    plan as planner,
    report,
    scan,
    sediment,
    session,
    state,
    weekly,
    ui,
)


class _Parser(argparse.ArgumentParser):
    """argparse 默认用 2 表示用法错误；本项目统一为 1，2 留给"有发现"。"""

    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("错误：%s\n" % message)
        raise SystemExit(1)


def build_parser():
    parser = _Parser(prog="steward", description="跨 agent 资料管家")
    parser.add_argument("--state-dir", default=None, help="状态目录，默认 ~/.steward")
    sub = parser.add_subparsers(dest="command", parser_class=_Parser)

    def allow_state_after(subparser):
        """--state-dir 放子命令后面也认；没给就沿用顶层值。"""
        subparser.add_argument("--state-dir", default=argparse.SUPPRESS, help="状态目录，默认 ~/.steward")
        return subparser

    scan_cmd = allow_state_after(sub.add_parser("scan", help="扫描产物"))
    scan_cmd.add_argument("--workspace", default=None, help="项目目录，默认当前目录")
    scan_cmd.add_argument("--agent", default=None, help="扫描某个 agent 的家目录")
    scan_cmd.add_argument("--session", default=None, help="扫描某次会话碰过的项目文件")
    scan_cmd.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON")
    scan_cmd.add_argument("--full", action="store_true", help="打印全部行")
    scan_cmd.add_argument("--limit", type=int, default=50, help="默认只打印前 N 行")
    scan_cmd.add_argument("--why", action="store_true", help="在清单里附上证据")

    plan_cmd = allow_state_after(sub.add_parser("plan", help="按编号生成清理计划（只读）"))
    plan_cmd.add_argument("--select", required=True, help="编号列表，如 3,7,12-15")
    plan_cmd.add_argument("--from", dest="from_json", default=None, help="读取 scan --json 的结果")
    plan_cmd.add_argument("--workspace", default=None, help="重新扫描的项目目录")
    plan_cmd.add_argument("--agent", default=None, help="重新扫描的 agent 家目录")

    apply_cmd = allow_state_after(sub.add_parser("apply", help="执行计划：移入隔离区"))
    apply_cmd.add_argument("plan", help="计划文件路径")
    apply_cmd.add_argument("--yes", action="store_true", help="确认执行")

    restore_cmd = allow_state_after(sub.add_parser("restore", help="把隔离区里的东西放回原位"))
    restore_cmd.add_argument("plan", help="计划文件路径")
    restore_cmd.add_argument("--yes", action="store_true", help="确认恢复")

    weekly_cmd = allow_state_after(sub.add_parser("weekly", help="最近 N 天的周报"))
    weekly_cmd.add_argument("--days", type=int, default=7, help="窗口天数，默认 7")
    weekly_cmd.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON")
    weekly_cmd.add_argument("--live", action="store_true", help="先现场复扫各范围，再汇总")

    register_cmd = allow_state_after(sub.add_parser("register", help="登记一次会话碰过的文件（供会话结束钩子调用）"))
    register_cmd.add_argument("--session", required=True, help="会话 id")
    register_cmd.add_argument("--agent", default="dsh", help="会话所属 agent，默认 dsh")

    init_cmd = allow_state_after(sub.add_parser("init", help="把 steward 装成 DSH 插件、Claude Code 钩子和 agent skill"))
    init_cmd.add_argument("--dsh", action="store_true", help="生成 DSH 插件目录")
    init_cmd.add_argument("--claude", action="store_true", help="装 Claude Code SessionEnd 钩子")
    init_cmd.add_argument("--skill", action="store_true", help="把 SKILL.md 装进 Claude Code / DSH 的 skills 目录")
    init_cmd.add_argument("--all", action="store_true", dest="all_agents", help="全部装（插件、钩子、skill）")
    init_cmd.add_argument("--remove", action="store_true", help="撤掉 init 装的东西")
    init_cmd.add_argument("--python", default=None, help="钩子/插件用的 python 路径，默认当前解释器")
    init_cmd.add_argument("--force", action="store_true", help="覆盖已生成的插件目录")
    init_cmd.add_argument("--dry-run", action="store_true", help="只打印会做什么")

    auto_cmd = allow_state_after(sub.add_parser("autoregister", help="登记最近改动过的会话（供会话结束钩子调用）"))
    auto_cmd.add_argument(
        "--agent",
        action="append",
        dest="agents",
        default=None,
        help="只看某个 agent，可重复；默认 dsh、claude",
    )
    auto_cmd.add_argument("--window", type=int, default=3600, help="只看最近 N 秒改动过的会话，默认 3600")
    auto_cmd.add_argument("--quiet", action="store_true", help="只写历史，不打印")

    sediment_cmd = allow_state_after(sub.add_parser("sediment", help="把选中的产物沉淀进 Obsidian 库"))
    sediment_cmd.add_argument("--select", required=True, help="编号列表，如 3,7,12-15")
    sediment_cmd.add_argument("--note", required=True, help="为什么值得留（写进笔记的留存原因）")
    sediment_cmd.add_argument("--vault", default=None, help="Obsidian 库目录，默认 ~/ObsidianMemory")
    sediment_cmd.add_argument("--workspace", default=None, help="重新扫描的项目目录")
    sediment_cmd.add_argument("--agent", default=None, help="重新扫描的 agent 家目录")
    sediment_cmd.add_argument("--dry-run", action="store_true", help="只预览，不写文件")
    sediment_cmd.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON")

    audit_cmd = allow_state_after(sub.add_parser("audit", help="机器级视图：所有 agent 的注入口与凭据"))
    audit_cmd.add_argument("--agent", action="append", dest="agents", default=None, help="只看某个 agent，可重复")
    audit_cmd.add_argument("--workspace", action="append", dest="workspaces", default=None, help="额外纳入的项目目录，可重复")
    audit_cmd.add_argument("--limit", type=int, default=20, help="每类最多列 N 项，默认 20")
    audit_cmd.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON")

    report_cmd = allow_state_after(sub.add_parser("report", help="生成可视化报告（自包含 HTML）"))
    report_cmd.add_argument("--workspace", default=None, help="工作区，默认当前目录")
    report_cmd.add_argument("--no-workspace", action="store_true", help="只扫 agent 家目录，不扫工作区")
    report_cmd.add_argument("--agent", action="append", dest="agents", default=None, help="只看某个 agent，可重复")
    report_cmd.add_argument("--session", default=None, help="只看某次会话碰过的项目文件")
    report_cmd.add_argument("--out", default=None, help="报告输出目录，默认 <状态目录>/reports")
    report_cmd.add_argument("--days", type=int, default=7, help="趋势窗口天数，默认 7")
    report_cmd.add_argument("--open", action="store_true", dest="open_after", help="生成后用默认浏览器打开")
    report_cmd.add_argument("--table", action="store_true", help="输出紧凑表格（给 agent 读，不落盘）")
    report_cmd.add_argument("--json", action="store_true", dest="as_json", help="只打印模型 JSON，不写 HTML")

    quarantine_cmd = allow_state_after(sub.add_parser("quarantine", help="看隔离区：有哪些、怎么恢复"))
    quarantine_cmd.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON")

    ui_cmd = allow_state_after(sub.add_parser("ui", help="启动本机交互页面"))
    ui_cmd.add_argument("--workspace", default=None, help="初始工作区，默认当前目录")
    ui_cmd.add_argument("--no-open", action="store_true", help="启动后不自动打开浏览器")

    sub.add_parser("guide", help="一分钟看懂 steward 能做什么")
    return parser


def _ensure_utf8_stdout():
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def _result_from_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    artifacts = [
        SimpleNamespace(
            index=item["index"],
            path=item["path"],
            relpath=item.get("relpath", ""),
            size=item["size"],
            kind=item.get("kind", "unknown"),
            verdict=item.get("verdict", "未知"),
        )
        for item in data.get("artifacts", [])
    ]
    return SimpleNamespace(scope=data.get("scope", "workspace"), root=data.get("root", ""), artifacts=artifacts)


def _do_scan(args):
    if args.session:
        agent = args.agent or "dsh"
        return scan.scan_session(agent, args.session, root=args.workspace)
    if args.agent:
        if args.workspace:
            raise scan.ScanError("--agent 与 --workspace 只能选一个")
        return scan.scan_agent(args.agent)
    return scan.scan_workspace(args.workspace or os.getcwd())


def _state_dir(args):
    wanted = args.state_dir or state.default_state_dir()
    chosen = state.writable_dir(wanted)
    if os.path.normcase(chosen) != os.path.normcase(wanted):
        sys.stderr.write("提示：%s 不可写，状态改用 %s。\n" % (wanted, chosen))
    return chosen


def _cmd_scan(args):
    try:
        result = _do_scan(args)
    except (scan.ScanError, session.SessionError) as error:
        sys.stderr.write("错误：%s\n" % error)
        return 1

    history.try_append(_state_dir(args), result)

    if args.as_json:
        sys.stdout.write(report.render_json(result) + "\n")
    else:
        session_scope = result.scope == "session"
        sys.stdout.write(
            report.render(
                result,
                full=args.full,
                limit=max(1, args.limit),
                why=args.why,
                session_scope=session_scope,
            )
            + "\n"
        )
    return 2 if result.hazards else 0


def _cmd_plan(args):
    try:
        if args.from_json:
            result = _result_from_json(args.from_json)
        elif args.agent:
            result = scan.scan_agent(args.agent)
        else:
            result = scan.scan_workspace(args.workspace or os.getcwd())
    except (scan.ScanError, session.SessionError, OSError, ValueError) as error:
        sys.stderr.write("错误：%s\n" % error)
        return 1

    try:
        plan_path, plan = planner.build(result, args.select, state_dir=args.state_dir)
    except planner.PlanError as error:
        sys.stderr.write("错误：%s\n" % error)
        return 1

    total = sum(item["size"] for item in plan["items"])
    sys.stdout.write("计划 %s：%d 项，合计 %s。\n" % (plan["id"], len(plan["items"]), report.human_bytes(total)))
    for item in plan["items"]:
        sys.stdout.write("  #%d %s → %s\n" % (item["index"], item["path"], item["dest"]))
    sys.stdout.write("计划文件：%s\n" % plan_path)
    sys.stdout.write("确认后执行：steward apply %s --yes\n" % plan_path)
    return 0


def _cmd_apply(args):
    try:
        manifest = planner.apply(args.plan, assume_yes=args.yes)
    except (planner.PlanError, OSError) as error:
        sys.stderr.write("错误：%s\n" % error)
        return 1
    sys.stdout.write("已移动 %d 项到隔离区，清单在：%s\n" % (len(manifest["items"]), os.path.dirname(manifest["items"][0]["dest"])))
    sys.stdout.write("隔离区里的东西仍占磁盘，随时可 restore；看全貌：steward quarantine\n")
    sys.stdout.write("可视化回顾：steward report --open\n")
    return 0


def _cmd_restore(args):
    try:
        restored, failures = planner.restore(args.plan, assume_yes=args.yes)
    except (planner.PlanError, OSError) as error:
        sys.stderr.write("错误：%s\n" % error)
        return 1
    sys.stdout.write("已恢复 %d 项。\n" % len(restored))
    for path, reason in failures:
        sys.stderr.write("未恢复 %s：%s\n" % (path, reason))
    return 1 if failures else 0


def _refresh_live(state_dir):
    """按最近一次记录的范围现场复扫；失败就沿用历史，不中断周报。"""
    latest = history.latest_by_target(history.load(state_dir))
    refreshed = 0
    for target, record in latest.items():
        scope = record.get("scope")
        try:
            if scope == "agent":
                name = record.get("agent") or scan.agent_name_for_home(target)
                if not name:
                    continue
                result = scan.scan_agent(name)
            elif scope == "workspace":
                result = scan.scan_workspace(target)
            else:
                continue
            history.try_append(state_dir, result)
            refreshed += 1
        except (scan.ScanError, session.SessionError, OSError) as error:
            sys.stderr.write("提示：%s 现场复扫失败（%s），沿用历史记录。\n" % (target, error))
    return refreshed


def _cmd_weekly(args):
    state_dir = _state_dir(args)
    days = max(1, args.days)
    if args.live:
        count = _refresh_live(state_dir)
        if count == 0:
            sys.stderr.write("提示：没有可复扫的历史范围。\n")
    records = history.within(history.load(state_dir), days)
    summary = weekly.summarize(records, days, state_dir)
    summary["live"] = bool(args.live)
    if args.as_json:
        sys.stdout.write(weekly.render_json(summary) + "\n")
    else:
        sys.stdout.write(weekly.render(summary, days) + "\n")
    return 0


def _cmd_register(args):
    try:
        result = scan.scan_session(args.agent, args.session)
    except (scan.ScanError, session.SessionError) as error:
        sys.stderr.write("错误：%s\n" % error)
        return 1
    history.try_append(_state_dir(args), result)
    actions = result.meta.get("actions") or {}
    sys.stdout.write(
        "已登记会话 %s：项目内 %d 个文件（写 %d / 读 %d）。\n"
        % (
            args.session,
            result.meta.get("touched_in_project", 0),
            actions.get("写", 0),
            actions.get("读", 0),
        )
    )
    return 0


def _cmd_autoregister(args):
    state_dir = _state_dir(args)
    agents = args.agents or ["dsh", "claude"]
    known = {}
    for record in history.load(state_dir):
        if record.get("scope") == "session":
            known[record.get("target")] = record.get("session_mtime") or 0

    counts = {"registered": 0, "skipped": 0, "failed": 0}
    for agent in agents:
        try:
            entries = session.recent(agent, max(60, args.window))
        except session.SessionError:
            continue
        for entry in entries:
            stamp = entry["mtime"]
            if known.get(entry["id"], 0) >= stamp - 1:
                counts["skipped"] += 1
                continue
            try:
                result = scan.scan_session(agent, entry["id"])
            except (scan.ScanError, session.SessionError) as error:
                counts["failed"] += 1
                if not args.quiet:
                    sys.stderr.write("跳过会话 %s：%s\n" % (entry["id"], error))
                continue
            history.try_append(state_dir, result)
            known[entry["id"]] = stamp
            counts["registered"] += 1

    if not args.quiet:
        sys.stdout.write(
            "会话登记：新登记 %d，已登记 %d，失败 %d。\n"
            % (counts["registered"], counts["skipped"], counts["failed"])
        )
    return 0


def _cmd_sediment(args):
    try:
        if args.agent:
            result = scan.scan_agent(args.agent)
        else:
            result = scan.scan_workspace(args.workspace or os.getcwd())
        picks = planner.parse_selection(args.select)
    except (scan.ScanError, session.SessionError, planner.PlanError) as error:
        sys.stderr.write("错误：%s\n" % error)
        return 1

    by_index = {item.index: item for item in result.artifacts}
    missing = [index for index in picks if index not in by_index]
    if missing:
        sys.stderr.write("错误：编号超出范围：%s\n" % ", ".join(str(index) for index in missing))
        return 1
    artifacts = [by_index[index] for index in picks]

    vault = args.vault or os.environ.get("STEWARD_VAULT") or os.path.join(os.path.expanduser("~"), "ObsidianMemory")

    if args.dry_run:
        if args.as_json:
            sys.stdout.write(
                json.dumps(
                    {
                        "vault": vault,
                        "dry_run": True,
                        "items": [
                            {"index": item.index, "path": item.path, "note": args.note.strip()}
                            for item in artifacts
                        ],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            )
        else:
            sys.stdout.write("预览：会把 %d 份产物写进 %s\n" % (len(artifacts), sediment.folder(vault)))
            for item in artifacts:
                sys.stdout.write("  #%d %s\n" % (item.index, item.path))
            sys.stdout.write("确认后去掉 --dry-run 再跑一次。\n")
        return 0

    try:
        pairs = sediment.sediment(vault, artifacts, args.note)
    except sediment.SedimentError as error:
        sys.stderr.write("错误：%s\n" % error)
        return 1

    if args.as_json:
        sys.stdout.write(
            json.dumps(
                {
                    "vault": vault,
                    "index": os.path.join(sediment.folder(vault), sediment.INDEX_NAME),
                    "items": [
                        {"index": item.index, "path": item.path, "note": note}
                        for item, note in pairs
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
        return 0

    sys.stdout.write("已沉淀 %d 份到 %s\n" % (len(pairs), sediment.folder(vault)))
    for item, note_path in pairs:
        sys.stdout.write("  #%d %s → %s\n" % (item.index, item.path, os.path.basename(note_path)))
    sys.stdout.write("索引：%s\n" % os.path.join(sediment.folder(vault), sediment.INDEX_NAME))
    return 0


def _cmd_audit(args):
    targets = args.agents if args.agents else sorted(scan.AGENT_HOMES)
    results = []
    skipped = []
    errors = []
    for name in targets:
        try:
            home = scan.agent_home(name)
        except scan.ScanError as error:
            errors.append(str(error))
            continue
        if not os.path.isdir(home):
            skipped.append(name)
            continue
        try:
            results.append(scan.scan_agent(name))
        except (scan.ScanError, session.SessionError) as error:
            errors.append("%s：%s" % (name, error))
    for workspace in args.workspaces or []:
        try:
            results.append(scan.scan_workspace(workspace))
        except (scan.ScanError, session.SessionError) as error:
            errors.append("%s：%s" % (workspace, error))

    for message in errors:
        sys.stderr.write("跳过：%s\n" % message)

    summary = audit.summarize(results, skipped)
    if args.as_json:
        sys.stdout.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(audit.render(summary, limit=max(1, args.limit)) + "\n")
    return 2 if summary["hazard_count"] else 0


def _open_path(path):
    try:
        if os.name == "nt":
            os.startfile(path)  # noqa: S606 - 用户在本地主动要求打开
        else:
            import subprocess

            subprocess.Popen(["xdg-open", path])
    except (OSError, AttributeError):
        sys.stderr.write("提示：没打开浏览器，报告在 %s\n" % path)


def _scan_cwd_workspace(args, results, workspaces, errors):
    """没显式指定范围时，顺带扫当前目录；主目录不当作工作区。"""
    if args.no_workspace:
        return
    workspace = os.getcwd()
    home = os.path.abspath(os.path.expanduser("~"))
    if os.path.normcase(os.path.abspath(workspace)) == os.path.normcase(home):
        sys.stderr.write(
            "提示：当前目录是用户主目录，不当作工作区扫；要扫项目请用 --workspace 指定。\n"
        )
        return
    try:
        results.append(scan.scan_workspace(workspace))
        workspaces.append(workspace)
    except (scan.ScanError, session.SessionError, OSError) as error:
        errors.append("%s：%s" % (workspace, error))


def _cmd_report(args):
    state_dir = _state_dir(args)
    if args.workspace and (args.agents or args.session):
        sys.stderr.write("错误：--workspace 不能和 --agent / --session 一起用；三选一。\n")
        return 1
    if args.session and args.agents and len(args.agents) > 1:
        sys.stderr.write("错误：--session 只能配一个 --agent。\n")
        return 1

    results = []
    skipped = []
    errors = []
    workspaces = []

    if args.session:
        agent = (args.agents or ["dsh"])[0]
        session_id = args.session
        if session_id == "current":
            session_id = history.current_session(state_dir, os.getcwd())
            if not session_id:
                sys.stderr.write(
                    "错误：找不到当前目录最近的会话记录。先在新会话里说一句让 steward 登记，\n"
                    "或从这些最近的会话里选一个：\n"
                )
                for found_id, root, stamp in history.recent_sessions(state_dir):
                    sys.stderr.write("  %s  %s  %s\n" % (found_id, stamp, root))
                return 1
        try:
            result = scan.scan_session(agent, session_id)
        except (scan.ScanError, session.SessionError) as error:
            sys.stderr.write("错误：%s\n" % error)
            return 1
        result.meta["agent"] = "会话 %s" % session_id
        results.append(result)
        scope_label = "会话 %s（%s）" % (session_id, agent)
    elif args.agents:
        for name in args.agents:
            try:
                home = scan.agent_home(name)
            except scan.ScanError as error:
                errors.append(str(error))
                continue
            if not os.path.isdir(home):
                skipped.append(name)
                continue
            try:
                results.append(scan.scan_agent(name))
            except (scan.ScanError, session.SessionError) as error:
                errors.append("%s：%s" % (name, error))
        _scan_cwd_workspace(args, results, workspaces, errors)
        scope_label = "agent：" + "、".join(args.agents) + (" + 当前目录" if workspaces else "")
    elif args.workspace:
        try:
            result = scan.scan_workspace(args.workspace)
            result.meta["agent"] = "工作区"
            results.append(result)
            workspaces.append(args.workspace)
        except (scan.ScanError, session.SessionError, OSError) as error:
            sys.stderr.write("错误：%s\n" % error)
            return 1
        scope_label = "项目 %s" % args.workspace
    else:
        for name in sorted(scan.AGENT_HOMES):
            try:
                home = scan.agent_home(name)
            except scan.ScanError as error:
                errors.append(str(error))
                continue
            if not os.path.isdir(home):
                skipped.append(name)
                continue
            try:
                results.append(scan.scan_agent(name))
            except (scan.ScanError, session.SessionError) as error:
                errors.append("%s：%s" % (name, error))
        _scan_cwd_workspace(args, results, workspaces, errors)
        scope_label = "全部 agent" + (" + 当前目录" if workspaces else "")

    for message in errors:
        sys.stderr.write("跳过：%s\n" % message)

    model = html_report.collect(
        results,
        state_dir,
        skipped=skipped,
        workspaces=workspaces,
        days=max(1, args.days),
        scope_label=scope_label,
    )
    if args.as_json:
        sys.stdout.write(json.dumps(model, ensure_ascii=False, indent=2) + "\n")
        return 2 if model["hazards"] and any(model["hazards"].values()) else 0

    if getattr(args, "table", False):
        sys.stdout.write(html_report.table(model) + "\n")
        return 2 if any(model["hazards"].values()) else 0

    out_dir = args.out or os.path.join(state_dir, "reports")
    path = html_report.write(model, out_dir)
    sys.stdout.write("报告：%s\n" % path)
    totals = model["totals"]
    sys.stdout.write(
        "共 %d 件 / %s；可清 %s；隔离区 %s。\n"
        % (
            totals["files"],
            report.human_bytes(totals["bytes"]),
            report.human_bytes(totals["clearable_bytes"]),
            report.human_bytes(model["quarantine_bytes"]),
        )
    )
    if args.open_after:
        _open_path(path)
    return 2 if any(model["hazards"].values()) else 0
def _quarantine_items(state_dir):
    items = []
    for plan in html_report._plans(state_dir):
        if plan.get("status") not in ("applied", "partially_deleted", "deleting"):
            continue
        folder = os.path.join(state.quarantine_root(state_dir), plan.get("id", ""))
        if not os.path.isdir(folder):
            continue
        active = [
            item
            for item in plan.get("items") or []
            if not item.get("deleted_at") and os.path.isfile(item.get("dest", ""))
        ]
        if not active:
            continue
        files = len(active)
        size = sum(os.path.getsize(item["dest"]) for item in active if os.path.isfile(item["dest"]))
        items.append(
            {
                "id": plan.get("id"),
                "created": plan.get("created", ""),
                "items": files,
                "bytes": size,
                "files_on_disk": files,
                "plan": os.path.join(state.plans_dir(state_dir), "%s.json" % plan.get("id")),
            }
        )
    return items


def _cmd_quarantine(args):
    state_dir = _state_dir(args)
    items = _quarantine_items(state_dir)
    if args.as_json:
        sys.stdout.write(json.dumps({"items": items, "root": state.quarantine_root(state_dir)}, ensure_ascii=False, indent=2) + "\n")
        return 0
    if not items:
        sys.stdout.write("隔离区是空的。执行过 apply 之后，被移走的文件会出现在这里，随时可以 restore。\n")
        return 0
    total = sum(item["bytes"] for item in items)
    sys.stdout.write("隔离区：%s\n" % state.quarantine_root(state_dir))
    sys.stdout.write("共 %d 份计划 / %d 件 / %s（仍占磁盘）。\n\n" % (len(items), sum(item["items"] for item in items), report.human_bytes(total)))
    for item in items:
        sys.stdout.write("- %s（%s，%d 件，%s）\n" % (item["id"], item["created"], item["items"], report.human_bytes(item["bytes"])))
        sys.stdout.write('  恢复：steward restore "%s" --yes\n' % item["plan"])
    sys.stdout.write("在交互页面中可逐计划确认永久删除：steward ui\n")
    return 0


def _guide_text():
    return """steward —— 跨 agent 的资料管家

它解决什么：agent 用久了，工作区里、各家目录里会堆下临时文件、缓存、日志、
过期会话、越来越大或空着的 AGENTS.md。你记不住它们，也不知道新会话会继承什么。

三步用法：
  1. 看      steward audit                  机器级盘点：所有 agent 的体积、注入口、凭据
             steward scan --workspace .     只读扫描当前项目
             steward scan --agent codex     只读扫描某个 agent 家目录
  2. 定      steward plan --select 3,7-12   按编号起草计划（只是文件，不动任何东西）
  3. 做      steward apply 计划.json --yes  移入隔离区；随时 steward restore 计划.json --yes

想先看结论：steward report --open         生成一份自包含的 HTML 报告，浏览器直接打开
想在页面里操作：steward ui --workspace . 按簇检查、预览计划、隔离与还原

隔离区是什么：被"清掉"的文件先原样放在 ~/.steward/quarantine/<计划号>/，
每份带 manifest（原路径、大小、SHA1）。可随时恢复；也可在 steward ui 中检查一个计划、
输入计划编号并确认永久删除。计划和 manifest 会保留作为收据；删除后的副本无法恢复。

能做什么：带证据的裁定（可清/保留/未知）、按簇的计划、可逆的隔离区、周报、
会话结束自动登记、把任务沉淀成 Obsidian 笔记、机器级可视化报告。

不能做什么：不会自动删文件；不会改记忆/指令文件的内容；不会展示凭据内容；
不会拦在 agent 的 LLM 请求链路上（只能管输入文件、查回执）。

装 hook / skill：steward init --dsh --claude --skill
"""


def _cmd_guide(args):
    sys.stdout.write(_guide_text())
    return 0


def _cmd_init(args):
    home = os.path.expanduser("~")
    found = install.detect(home)
    marks = "  ".join(
        "%s %s" % (name, "✓" if found.get(name) else "✗") for name in ("dsh", "claude", "codex", "zcode")
    )
    sys.stdout.write("本机探测：%s\n\n" % marks)

    if args.remove:
        bundle = install.remove_dsh_bundle(home)
        hook = install.remove_claude_hook(home)
        skills = install.remove_skill(home)
        if bundle:
            sys.stdout.write("已删除 DSH 插件目录：%s（插件列表里如还留着，请在插件页移除）\n" % bundle)
        else:
            sys.stdout.write("没有 init 生成的 DSH 插件目录。\n")
        sys.stdout.write("Claude 钩子：%s\n" % ("已移除" if hook else "没有装过"))
        sys.stdout.write("Skill：%s\n" % ("已删除 %d 个目录" % len(skills) if skills else "没有装过"))
        return 0

    explicit = args.dsh or args.claude or args.skill or args.all_agents
    want_dsh = args.dsh or args.all_agents or (not explicit and found["dsh"])
    want_claude = args.claude or args.all_agents or (not explicit and found["claude"])
    skill_agents = [name for name in ("claude", "dsh") if found[name]]
    if explicit and not skill_agents:
        skill_agents = ["claude", "dsh"]
    want_skill = bool(skill_agents) and (args.skill or args.all_agents or not explicit)
    python = args.python or sys.executable
    steps = int(want_dsh) + int(want_claude) + int(want_skill)
    index = 0

    if want_dsh:
        index += 1
        dest, status = install.write_dsh_bundle(
            home, python=python, project_dir="", force=args.force, dry_run=args.dry_run
        )
        sys.stdout.write("[%d/%d] DSH 插件：%s（%s）\n" % (index, steps, dest, status))
        sys.stdout.write("      到 DSH 的「设置 > 插件 > 添加插件」选这个目录\n")
    if want_claude:
        index += 1
        try:
            script, status = install.install_claude_hook(home, python=python, dry_run=args.dry_run)
        except ValueError as error:
            sys.stderr.write("错误：%s\n" % error)
            return 1
        sys.stdout.write("[%d/%d] Claude 钩子：%s（%s）\n" % (index, steps, script, status))
    if want_skill:
        index += 1
        results = install.install_skill(home, agents=skill_agents, dry_run=args.dry_run)
        for offset, (dest, status) in enumerate(results):
            if offset == 0:
                sys.stdout.write("[%d/%d] Skill：%s（%s）\n" % (index, steps, dest, status))
            else:
                sys.stdout.write("        %s（%s）\n" % (dest, status))
        sys.stdout.write("      新会话里 agent 会自己发现 steward，不用记命令\n")

    if not steps:
        sys.stdout.write("没有探测到 DSH 或 Claude，可以用 --dsh / --claude / --skill 手动指定。\n")
    else:
        sys.stdout.write("\n下一步：steward scan --workspace .\n")
    return 0


def main(argv=None):
    _ensure_utf8_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        sys.stdout.write(_guide_text())
        return 0
    if args.command == "guide":
        return _cmd_guide(args)
    if args.command == "scan":
        return _cmd_scan(args)
    if args.command == "plan":
        return _cmd_plan(args)
    if args.command == "apply":
        return _cmd_apply(args)
    if args.command == "restore":
        return _cmd_restore(args)
    if args.command == "weekly":
        return _cmd_weekly(args)
    if args.command == "register":
        return _cmd_register(args)
    if args.command == "init":
        return _cmd_init(args)
    if args.command == "autoregister":
        return _cmd_autoregister(args)
    if args.command == "sediment":
        return _cmd_sediment(args)
    if args.command == "audit":
        return _cmd_audit(args)
    if args.command == "report":
        return _cmd_report(args)
    if args.command == "quarantine":
        return _cmd_quarantine(args)
    if args.command == "ui":
        return ui.run(args.workspace, _state_dir(args), open_browser=not args.no_open)
    parser.error("未知子命令：%s" % args.command)
    return 1
