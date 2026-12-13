"""本机交互页面：浏览产物、按簇起草计划、隔离与恢复。"""

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from . import plan, scan, session, state


_MAX_BODY = 1024 * 1024
_PLAN_ID = re.compile(r"^[A-Za-z0-9-]{1,80}$")
_ASSETS = {"/assets/app.css": "app.css", "/assets/app.js": "app.js"}


def _result_data(result):
    data = result.to_dict()
    by_index = {item.index: item for item in result.artifacts}
    for row in data["artifacts"]:
        artifact = by_index[row["index"]]
        row["evidence_items"] = [
            {"type": "clear", "code": code, "note": note}
            for code, note in artifact.clears
        ] + [
            {"type": "protect", "code": code, "note": note}
            for code, note in artifact.protects
        ]
    return data


def _plan_rows(state_dir):
    rows = []
    directory = state.plans_dir(state_dir)
    if not os.path.isdir(directory):
        return rows
    quarantine_root = state.quarantine_root(state_dir)
    for name in sorted(os.listdir(directory), reverse=True):
        if not name.endswith(".json"):
            continue
        path = os.path.join(directory, name)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                item = json.load(handle)
        except (OSError, ValueError):
            continue
        plan_id = item.get("id")
        if not plan_id:
            continue
        plan_items = item.get("items") or []
        status = item.get("status", "planned")
        manifest_items = {}
        manifest_path = os.path.join(quarantine_root, plan_id, "manifest.json")
        if os.path.isfile(manifest_path):
            try:
                with open(manifest_path, "r", encoding="utf-8") as handle:
                    manifest = json.load(handle)
                manifest_items = {
                    os.path.normcase(os.path.abspath(part.get("dest", ""))): part
                    for part in manifest.get("items") or []
                }
            except (OSError, ValueError):
                manifest_items = {}
        files = []
        recovery_files = []
        size = 0
        deleted_items = 0
        deleted_bytes = 0
        missing_items = 0
        for artifact in plan_items:
            dest = artifact.get("dest") or os.path.join(quarantine_root, plan_id, "")
            receipt = manifest_items.get(os.path.normcase(os.path.abspath(dest)), {})
            if artifact.get("deleted_at") or receipt.get("deleted_at"):
                deleted_items += 1
                deleted_bytes += artifact.get("size") or receipt.get("size") or 0
                continue
            if status == "planned":
                source = artifact.get("path", "")
                if not os.path.isfile(source):
                    missing_items += 1
                    continue
                try:
                    file_size = os.path.getsize(source)
                except OSError:
                    missing_items += 1
                    continue
                size += file_size
                files.append({"name": os.path.basename(source), "path": source, "size": file_size, "index": artifact.get("index")})
                continue
            if os.path.isfile(dest):
                try:
                    file_size = os.path.getsize(dest)
                except OSError:
                    file_size = 0
                size += file_size
                files.append({"name": os.path.basename(artifact.get("path", dest)), "path": artifact.get("path", ""), "size": file_size, "index": artifact.get("index"), "quarantine_path": dest})
            elif artifact.get("deletion_requested_at") or receipt.get("deletion_requested_at"):
                recovery_files.append({"name": os.path.basename(artifact.get("path", dest)), "path": artifact.get("path", ""), "size": artifact.get("size", 0), "index": artifact.get("index")})
        planned_items = plan_items
        inferred_clusters = {_plan_cluster(artifact, item.get("root", "")) for artifact in planned_items}
        inferred_clusters.discard("")
        cluster = item.get("cluster") or (next(iter(inferred_clusters)) if len(inferred_clusters) == 1 else "")
        same_cluster = bool(cluster) and inferred_clusters == {cluster}
        clearable_only = bool(planned_items) and all(artifact.get("verdict") == "可清" for artifact in planned_items)
        block_reason = ""
        if status == "planned" and missing_items:
            block_reason = "部分文件已不存在，请重新扫描。"
        elif not planned_items:
            block_reason = "计划里没有可执行文件。"
        elif len(inferred_clusters) > 1:
            block_reason = "此计划包含多个簇；请重新扫描，每次只对一个簇起草计划。"
        elif not clearable_only:
            verdicts = {artifact.get("verdict", "未记录") for artifact in planned_items}
            names = "、".join(sorted(verdicts))
            block_reason = "此计划包含%s产物；页面不会批量执行未知或受保护项。请重新扫描并选择可清簇。" % names
        elif not same_cluster:
            block_reason = "计划缺少可确认的簇信息；请重新扫描并选择一个簇。"
        if deleted_items and planned_items:
            status = "deleted" if deleted_items == len(planned_items) else "partially_deleted"
        elif status == "applied" and not files:
            # Preserve a recovery path if a confirmed delete was interrupted.
            status = "deleting" if recovery_files else "empty"
        elif status == "deleting":
            if deleted_items == len(planned_items) and planned_items:
                status = "deleted"
            elif deleted_items or files:
                status = "partially_deleted"
        if status in ("deleted", "empty", "restored") or not files:
            continue
        rows.append(
            {
                "id": plan_id,
                "created": item.get("created", ""),
                "status": status,
                "scope": item.get("scope", ""),
                "root": item.get("root", ""),
                "cluster": cluster,
                "agent": item.get("agent") or (scan.agent_name_for_home(item.get("root", "")) if item.get("scope") == "agent" else ""),
                "session": item.get("session", ""),
                "scope_label": _scope_label(item, scan),
                "location_key": _location_key(item, scan),
                "location_label": _location_label(item, scan),
                "ui_executable": status == "planned" and not missing_items and same_cluster and clearable_only,
                "ui_block_reason": block_reason,
                "items": len(files),
                "deleted_items": deleted_items,
                "deleted_bytes": deleted_bytes,
                "recovery_files": recovery_files,
                "bytes": size if status in ("planned", "applied", "partially_deleted", "deleting") else 0,
                "quarantine_items": len(files),
                "files": files,
            }
        )
    return rows


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def _cluster_name(relpath):
    parts = [part for part in str(relpath).replace("\\", "/").split("/") if part]
    return parts[0] if len(parts) > 1 else "(根目录)"


def _plan_cluster(item, root):
    relpath = item.get("relpath")
    if item.get("path") and root:
        try:
            relpath = os.path.relpath(item["path"], root)
        except (OSError, ValueError):
            return ""
        if relpath == os.pardir or relpath.startswith(os.pardir + os.sep):
            return ""
    if relpath:
        normalized = str(relpath).replace("\\", "/")
        if os.path.isabs(str(relpath)) or normalized == ".." or normalized.startswith("../"):
            return ""
    return _cluster_name(relpath) if relpath else ""


def _scope_label(item, scanner):
    scope = item.get("scope")
    if scope == "workspace":
        return "项目"
    if scope == "agent":
        return "Agent"
    if scope == "session":
        return "会话"
    return "范围未知"


def _location_key(item, scanner):
    scope = item.get("scope")
    root = item.get("root", "")
    if scope == "agent":
        agent = item.get("agent") or scanner.agent_name_for_home(root) or root
        return "agent:" + str(agent)
    if scope == "workspace":
        return "workspace:" + os.path.normcase(os.path.abspath(root))
    if scope == "session":
        session_id = item.get("session") or root
        return "session:" + str(session_id)
    return "unknown:" + str(root)


def _location_label(item, scanner):
    scope = item.get("scope")
    root = item.get("root", "")
    if scope == "agent":
        agent = item.get("agent") or scanner.agent_name_for_home(root)
        return "Agent · %s%s" % (agent or "未知", " · " + root if root else "")
    if scope == "workspace":
        return "项目 · %s" % root
    if scope == "session":
        session_id = item.get("session")
        return "会话%s · %s" % ((" " + session_id) if session_id else "", root)
    return root or "范围未知"


def _reveal_in_file_manager(path):
    path = os.path.abspath(path)
    if os.name == "nt":
        subprocess.Popen(["explorer.exe", "/select," + os.path.normpath(path)], close_fds=True)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path], close_fds=True)
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path) or os.curdir], close_fds=True)


class _UIHandler(BaseHTTPRequestHandler):
    server_version = "steward-ui"
    sys_version = ""

    def log_message(self, _format, *_args):
        return

    def _headers(self, content_type, length):
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        )
        self.end_headers()

    def _send(self, status, body, content_type="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self._headers(content_type, len(body))
        self.wfile.write(body)

    def _error(self, status, message):
        self._send(status, _json_bytes({"error": str(message)}))

    def _authority(self):
        host, port = self.server.server_address[:2]
        return "%s:%d" % (host, port)

    def _valid_local_request(self):
        return self.headers.get("Host", "").lower() == self._authority().lower()

    def _authorized_post(self):
        expected_origin = "http://%s" % self._authority()
        if not self._valid_local_request():
            self._error(403, "只接受本机页面请求")
            return False
        if self.headers.get("Origin") != expected_origin:
            self._error(403, "请求来源无效，请从 steward 页面重试")
            return False
        if self.headers.get("X-Steward-Token") != self.server.token:
            self._error(403, "页面会话已失效，请刷新后重试")
            return False
        return True

    def _read_body(self):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("请求格式无效")
        length_text = self.headers.get("Content-Length", "0")
        try:
            length = int(length_text)
        except ValueError:
            raise ValueError("请求长度无效")
        if length < 0 or length > _MAX_BODY:
            raise ValueError("请求内容过大")
        raw = self.rfile.read(length)
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ValueError("请求内容不是有效 JSON")
        if not isinstance(value, dict):
            raise ValueError("请求内容格式无效")
        return value

    def do_GET(self):
        if not self._valid_local_request():
            return self._error(403, "只接受本机页面请求")
        path = urlsplit(self.path).path
        if path == "/":
            root = os.path.join(os.path.dirname(__file__), "templates", "ui")
            try:
                with open(os.path.join(root, "index.html"), "r", encoding="utf-8") as handle:
                    page = handle.read().replace("__STEWARD_TOKEN__", self.server.token)
            except OSError:
                return self._error(500, "交互页面文件缺失")
            return self._send(200, page, "text/html; charset=utf-8")
        if path in _ASSETS:
            asset_path = os.path.join(os.path.dirname(__file__), "templates", "ui", _ASSETS[path])
            try:
                with open(asset_path, "rb") as handle:
                    content = handle.read()
            except OSError:
                return self._error(404, "页面资源不存在")
            content_type = "text/css; charset=utf-8" if path.endswith(".css") else "text/javascript; charset=utf-8"
            return self._send(200, content, content_type)
        if path == "/api/state":
            with self.server.data_lock:
                result = self.server.active_result
            return self._send(
                200,
                _json_bytes(
                    {
                        "default_workspace": self.server.default_workspace,
                        "agents": list(scan.AGENT_HOMES),
                        "result": _result_data(result) if result is not None else None,
                        "plans": _plan_rows(self.server.state_dir),
                    }
                ),
            )
        return self._error(404, "没有这个页面")

    def do_POST(self):
        if not self._authorized_post():
            return
        try:
            payload = self._read_body()
        except ValueError as error:
            return self._error(400, error)
        path = urlsplit(self.path).path
        try:
            if path == "/api/scan":
                with self.server.scan_lock:
                    with self.server.data_lock:
                        self.server.active_result = None
                    result = self._scan(payload)
                    with self.server.data_lock:
                        self.server.active_result = result
                return self._send(200, _json_bytes({"result": _result_data(result)}))
            if path == "/api/reveal":
                return self._reveal(payload)
            match = re.match(r"^/api/plans/([A-Za-z0-9-]+)/(apply|restore|delete)$", path)
            if match:
                plan_id, action = match.groups()
                if not _PLAN_ID.match(plan_id):
                    return self._error(400, "计划编号无效")
                if action == "delete" and payload.get("confirm_id") != plan_id:
                    return self._error(400, "请输入完整计划编号以确认永久删除")
                plan_path = os.path.join(state.plans_dir(self.server.state_dir), plan_id + ".json")
                with self.server.action_lock:
                    if action == "apply":
                        pending = plan.load(plan_path)
                        pending_items = pending.get("items") or []
                        if not pending_items:
                            raise plan.PlanError("计划里没有文件，无法执行")
                        if not all(item.get("verdict") == "可清" for item in pending_items):
                            raise plan.PlanError("计划包含未知或受保护产物；页面不会批量执行这类计划")
                        clusters = {_plan_cluster(item, pending.get("root", "")) for item in pending_items}
                        clusters.discard("")
                        cluster = pending.get("cluster") or (next(iter(clusters)) if len(clusters) == 1 else "")
                        if not cluster or clusters != {cluster}:
                            raise plan.PlanError("计划中的产物不属于同一个簇；请重新扫描并起草计划")
                        if not pending.get("cluster"):
                            pending["cluster"] = cluster
                            with open(plan_path, "w", encoding="utf-8") as handle:
                                json.dump(pending, handle, ensure_ascii=False, indent=2)
                        manifest = plan.apply(plan_path, assume_yes=True)
                        with self.server.data_lock:
                            self.server.active_result = None
                        return self._send(200, _json_bytes({"ok": True, "moved": len(manifest.get("items") or [])}))
                    if action == "restore":
                        restored, failures = plan.restore(plan_path, assume_yes=True)
                        with self.server.data_lock:
                            self.server.active_result = None
                        return self._send(200, _json_bytes({"ok": not failures, "restored": restored, "failures": failures}))
                    deleted = plan.delete_quarantine(plan_path, assume_yes=True)
                    return self._send(200, _json_bytes({"ok": not deleted["failures"], "deleted": deleted["deleted"], "failures": deleted["failures"], "status": deleted["status"]}))
            if path == "/api/plan":
                return self._create_plan(payload)
            return self._error(404, "没有这个操作")
        except (scan.ScanError, session.SessionError, plan.PlanError, OSError, ValueError) as error:
            return self._error(400, error)

    def _scan(self, payload):
        scope = payload.get("scope")
        if scope == "workspace":
            root = (payload.get("workspace") or self.server.default_workspace or os.getcwd()).strip()
            if not root:
                raise scan.ScanError("请输入工作区路径")
            result = scan.scan_workspace(root)
            result.meta["agent"] = "工作区"
            return result
        if scope == "agent":
            name = payload.get("agent")
            if name not in scan.AGENT_HOMES:
                raise scan.ScanError("请选择支持的 agent")
            result = scan.scan_agent(name)
            result.meta["agent"] = name
            return result
        if scope == "session":
            session_id = (payload.get("session") or "").strip()
            agent = payload.get("agent") or "dsh"
            if not session_id:
                raise session.SessionError("请输入会话 ID")
            if agent not in scan.AGENT_HOMES:
                raise scan.ScanError("请选择支持的 agent")
            return scan.scan_session(agent, session_id)
        raise scan.ScanError("请选择扫描范围")

    def _reveal(self, payload):
        location = payload.get("location")
        if location == "artifact":
            try:
                index = int(payload.get("index"))
            except (TypeError, ValueError):
                raise ValueError("产物编号无效")
            with self.server.data_lock:
                result = self.server.active_result
            artifact = next((item for item in result.artifacts if item.index == index), None) if result else None
            if artifact is None or not os.path.isfile(artifact.path):
                raise plan.PlanError("产物已不存在，请重新扫描")
            _reveal_in_file_manager(artifact.path)
            return self._send(200, _json_bytes({"ok": True}))
        if location == "quarantine":
            plan_id = payload.get("plan_id")
            if not isinstance(plan_id, str) or not _PLAN_ID.match(plan_id):
                raise plan.PlanError("计划编号无效")
            try:
                index = int(payload.get("index"))
            except (TypeError, ValueError):
                raise ValueError("产物编号无效")
            plan_path = os.path.join(state.plans_dir(self.server.state_dir), plan_id + ".json")
            stored_plan = plan.load(plan_path)
            item = next((row for row in stored_plan.get("items", []) if row.get("index") == index), None)
            if item is None or item.get("deleted_at") or not item.get("dest"):
                raise plan.PlanError("隔离副本不存在")
            quarantine = os.path.abspath(os.path.join(state.quarantine_root(self.server.state_dir), plan_id))
            dest = os.path.abspath(item["dest"])
            try:
                inside = os.path.normcase(os.path.commonpath([quarantine, dest])) == os.path.normcase(quarantine)
            except ValueError:
                inside = False
            if not inside or os.path.normcase(os.path.dirname(dest)) != os.path.normcase(quarantine) or os.path.islink(dest):
                raise plan.PlanError("隔离副本路径无效")
            if not os.path.isfile(dest):
                raise plan.PlanError("隔离副本已不在隔离区")
            _reveal_in_file_manager(dest)
            return self._send(200, _json_bytes({"ok": True}))
        if location == "planned":
            plan_id = payload.get("plan_id")
            if not isinstance(plan_id, str) or not _PLAN_ID.match(plan_id):
                raise plan.PlanError("计划编号无效")
            try:
                index = int(payload.get("index"))
            except (TypeError, ValueError):
                raise ValueError("产物编号无效")
            plan_path = os.path.join(state.plans_dir(self.server.state_dir), plan_id + ".json")
            stored_plan = plan.load(plan_path)
            if stored_plan.get("status", "planned") != "planned":
                raise plan.PlanError("此计划已执行；请从隔离区查看副本")
            item = next((row for row in stored_plan.get("items", []) if row.get("index") == index), None)
            source = item.get("path") if item else None
            if not source or not os.path.isfile(source):
                raise plan.PlanError("原文件已不存在")
            _reveal_in_file_manager(source)
            return self._send(200, _json_bytes({"ok": True}))
        raise ValueError("请选择要打开的产物")

    def _create_plan(self, payload):
        with self.server.data_lock:
            result = self.server.active_result
        if result is None:
            return self._error(400, "请先完成扫描")
        requested = payload.get("clusters")
        if not isinstance(requested, list) or len(requested) != 1 or any(not isinstance(value, str) for value in requested):
            return self._error(400, "一次只对一个簇起草计划")
        chosen = set(requested)
        available = {item.cluster for item in result.artifacts if item.verdict == "可清"}
        unknown = chosen - available
        if unknown:
            return self._error(400, "所选簇已变化，请重新扫描")
        indices = [item.index for item in result.artifacts if item.cluster in chosen and item.verdict == "可清"]
        if not indices:
            return self._error(400, "所选簇没有可清产物")
        selection_text = ",".join(str(index) for index in indices)
        plan_path, made = plan.build(result, selection_text, state_dir=self.server.state_dir)
        made["cluster"] = requested[0]
        if result.scope == "agent":
            made["agent"] = (result.meta or {}).get("agent")
        elif result.scope == "session":
            made["agent"] = (result.meta or {}).get("agent")
            made["session"] = (result.meta or {}).get("session")
        with open(plan_path, "w", encoding="utf-8") as handle:
            json.dump(made, handle, ensure_ascii=False, indent=2)
        return self._send(
            201,
            _json_bytes(
                {
                    "path": plan_path,
                    "plan": {
                        "id": made["id"],
                        "created": made["created"],
                        "cluster": made["cluster"],
                        "items": [
                            {"path": item["path"], "size": item["size"], "index": item["index"], "verdict": item["verdict"]}
                            for item in made["items"]
                        ],
                    },
                }
            ),
        )


def run(workspace=None, state_dir=None, open_browser=True):
    """在 loopback 上启动交互界面；按 Ctrl+C 停止。"""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _UIHandler)
    server.daemon_threads = True
    server.token = secrets.token_urlsafe(32)
    server.state_dir = os.path.abspath(state_dir or state.default_state_dir())
    server.default_workspace = os.path.abspath(workspace or os.getcwd())
    server.active_result = None
    server.data_lock = threading.Lock()
    server.scan_lock = threading.Lock()
    server.action_lock = threading.Lock()
    url = "http://%s:%d/" % server.server_address
    print("steward 交互页面：%s" % url)
    print("只监听本机；按 Ctrl+C 关闭页面服务。")
    if open_browser:
        try:
            webbrowser.open(url)
        except (OSError, webbrowser.Error):
            print("浏览器未能自动打开，请复制上面的地址。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nsteward 交互页面已关闭。")
    finally:
        server.server_close()
    return 0
