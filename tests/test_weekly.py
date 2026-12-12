"""M3：扫描历史、周报与会话结束登记。"""

import json
import os
import time
import unittest
from unittest import mock

from helpers import TempDir, capture, write_file
from steward import cli, history, scan, session, weekly


def _record(target, when, total=1000, clearable=400, hazards=None, clusters=None):
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(when))
    return {
        "ts": stamp,
        "scope": "workspace",
        "target": target,
        "root": target,
        "file_count": 3,
        "total_bytes": total,
        "verdicts": {"可清": 1, "保留": 2, "未知": 0},
        "injection": {"是": 1, "可能": 0, "否": 2},
        "hazards": hazards or [],
        "clusters": clusters
        or [{"cluster": "logs", "files": 2, "bytes": total, "clearable_bytes": clearable}],
        "actions": None,
    }


class HistoryTest(unittest.TestCase):
    def test_append_load_and_window(self):
        with TempDir() as root:
            now = time.time()
            history.append(root, _record("a", now - 10 * 86400))
            history.append(root, _record("a", now - 2 * 86400))
            records = history.load(root)
            self.assertEqual(len(records), 2)
            kept = history.within(records, 7, now=now)
            self.assertEqual([record["target"] for record in kept], ["a"])
            self.assertEqual(history.latest_by_target(records)["a"]["total_bytes"], 1000)

    def test_record_from_result(self):
        with TempDir() as root:
            write_file(root, "notes.md", content=b"hi")
            result = scan.scan_workspace(root)
            record = history.record_from_result(result)
            self.assertEqual(record["scope"], "workspace")
            self.assertEqual(record["target"], os.path.abspath(root))
            self.assertEqual(record["file_count"], 1)
            self.assertIn("verdicts", record)

    def test_cli_scan_writes_history(self):
        with TempDir() as root:
            state_dir = os.path.join(root, "state")
            write_file(root, "notes.md", content=b"hi")
            with capture():
                code = cli.main(["scan", "--workspace", root, "--state-dir", state_dir])
            self.assertEqual(code, 0)
            self.assertEqual(len(history.load(state_dir)), 1)


class WeeklyTest(unittest.TestCase):
    def _seed(self, root, now):
        history.append(
            root,
            _record(
                "proj-a",
                now - 3 * 86400,
                total=2000,
                clearable=500,
                hazards=[{"code": "empty_injection", "path": "proj-a/AGENTS.md", "size": 0}],
            ),
        )
        history.append(
            root,
            _record(
                "proj-a",
                now - 3600,
                total=3000,
                clearable=900,
                hazards=[{"code": "empty_injection", "path": "proj-a/AGENTS.md", "size": 0}],
                clusters=[
                    {"cluster": "cache", "files": 3, "bytes": 3000, "clearable_bytes": 900},
                    {"cluster": "logs", "files": 1, "bytes": 10, "clearable_bytes": 0},
                ],
            ),
        )

    def test_summarize_and_render(self):
        with TempDir() as root:
            now = time.time()
            self._seed(root, now)
            records = history.within(history.load(root), 7, now=now)
            summary = weekly.summarize(records, 7, root, now=now)
            self.assertEqual(summary["scans"], 2)
            self.assertEqual(summary["total_bytes"], 3000)
            self.assertEqual(summary["clearable_bytes"], 900)
            self.assertEqual(summary["baseline_bytes"], 2000)
            self.assertEqual(len(summary["hazards"]), 1)
            text = weekly.render(summary, 7)
            self.assertIn("周报", text)
            self.assertIn("2.9 KB", text)
            self.assertIn("empty_injection", text)
            self.assertIn("cache", text)
            self.assertIn("先处理最大的一簇", text)

    def test_cli_weekly_json(self):
        with TempDir() as root:
            now = time.time()
            self._seed(root, now)
            with capture() as (out, err):
                code = cli.main(["weekly", "--days", "7", "--json", "--state-dir", root])
            self.assertEqual(code, 0)
            data = json.loads(out.getvalue())
            self.assertEqual(data["total_bytes"], 3000)

    def test_outstanding_plan_listed(self):
        with TempDir() as root:
            now = time.time()
            self._seed(root, now)
            plan = {
                "id": "20261212-120000-abcdef",
                "created": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - 3 * 86400)),
                "status": "planned",
                "items": [{"index": 1}],
            }
            plans_dir = os.path.join(root, "plans")
            os.makedirs(plans_dir)
            with open(os.path.join(plans_dir, "p.json"), "w", encoding="utf-8") as handle:
                json.dump(plan, handle)
            summary = weekly.summarize(history.load(root), 7, root, now=now)
            self.assertEqual(summary["plans"]["outstanding"][0]["id"], "20261212-120000-abcdef")

    def test_stale_plan_flagged(self):
        with TempDir() as root:
            now = time.time()
            self._seed(root, now)
            plan = {
                "id": "old-plan",
                "created": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - 10 * 86400)),
                "status": "planned",
                "items": [{"index": 1}, {"index": 2}],
            }
            plans_dir = os.path.join(root, "plans")
            os.makedirs(plans_dir)
            with open(os.path.join(plans_dir, "p.json"), "w", encoding="utf-8") as handle:
                json.dump(plan, handle)
            summary = weekly.summarize(history.load(root), 7, root, now=now)
            self.assertEqual(summary["plans"]["stale"], 1)
            text = weekly.render(summary, 7)
            self.assertIn("放太久", text)
            self.assertIn("已放 7 天以上", text)

    def test_live_rescan_appends(self):
        with TempDir() as root:
            state_dir = os.path.join(root, "state")
            write_file(root, "notes.md", content=b"hi")
            with capture():
                cli.main(["scan", "--workspace", root, "--state-dir", state_dir])
            with capture() as (out, err):
                code = cli.main(["weekly", "--live", "--state-dir", state_dir])
            self.assertEqual(code, 0)
            self.assertIn("现场复扫", out.getvalue())
            records = history.load(state_dir)
            self.assertEqual(len([item for item in records if item["scope"] == "workspace"]), 2)


class AgentNameTest(unittest.TestCase):
    def test_agent_name_for_home(self):
        with TempDir() as root:
            self.assertIsNone(scan.agent_name_for_home(os.path.join(root, "nope")))
        self.assertEqual(scan.agent_name_for_home(scan.agent_home("codex")), "codex")

    def test_agent_recorded(self):
        from types import SimpleNamespace

        result = SimpleNamespace(
            scope="agent",
            root="C:\\Users\\X\\.codex",
            artifacts=[],
            hazards=[],
            clusters=[],
            meta={"agent": "codex"},
        )
        record = history.record_from_result(result)
        self.assertEqual(record["agent"], "codex")


class RegisterTest(unittest.TestCase):
    def test_register_writes_history(self):
        with TempDir() as root:
            project = os.path.join(root, "proj")
            write_file(project, "a.py")
            folder = os.path.join(root, "sessions", "--p--", "session-x")
            os.makedirs(folder)
            path = os.path.join(folder, "session.v4.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(
                    json.dumps({"type": "session", "cwd": project}) + "\n"
                )
                handle.write(
                    json.dumps(
                        {
                            "type": "tool/call",
                            "data": {"name": "write", "arguments": json.dumps({"file_path": os.path.join(project, "a.py")})},
                        }
                    )
                    + "\n"
                )
            sessions_dir = os.path.join(root, "sessions")
            state_dir = os.path.join(root, "state")
            with mock.patch.object(session, "_dsh_home", lambda: sessions_dir):
                with capture() as (out, err):
                    code = cli.main(["register", "--session", "x", "--state-dir", state_dir])
            self.assertEqual(code, 0)
            self.assertIn("已登记", out.getvalue())
            records = history.load(state_dir)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["scope"], "session")
            self.assertEqual(records[0]["actions"]["写"], 1)


class AutoRegisterTest(unittest.TestCase):
    def _session(self, root, name, project, age_seconds):
        folder = os.path.join(root, "sessions", "--p--", "session-" + name)
        os.makedirs(folder)
        path = os.path.join(folder, "session.v4.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "session", "cwd": project}) + "\n")
            handle.write(
                json.dumps(
                    {
                        "type": "tool/call",
                        "data": {
                            "name": "write",
                            "arguments": json.dumps({"file_path": os.path.join(project, "a.py")}),
                        },
                    }
                )
                + "\n"
            )
        stamp = time.time() - age_seconds
        os.utime(path, (stamp, stamp))
        return path

    def test_recent_filters_by_mtime(self):
        with TempDir() as root:
            project = os.path.join(root, "proj")
            write_file(project, "a.py")
            fresh = self._session(root, "fresh", project, 60)
            self._session(root, "old", project, 7200)
            with mock.patch.object(session, "_dsh_home", lambda: os.path.join(root, "sessions")):
                entries = session.recent("dsh", 600)
            self.assertEqual([entry["id"] for entry in entries], ["fresh"])

    def test_autoregister_dedupes_until_mtime_moves(self):
        with TempDir() as root:
            project = os.path.join(root, "proj")
            write_file(project, "a.py")
            path = self._session(root, "one", project, 60)
            state_dir = os.path.join(root, "state")
            sessions_dir = os.path.join(root, "sessions")
            with mock.patch.object(session, "_dsh_home", lambda: sessions_dir):
                with capture() as (out, err):
                    code = cli.main(["autoregister", "--window", "600", "--state-dir", state_dir])
                self.assertEqual(code, 0)
                self.assertIn("新登记 1", out.getvalue())
                self.assertEqual(len(history.load(state_dir)), 1)

                with capture() as (out, err):
                    cli.main(["autoregister", "--window", "600", "--state-dir", state_dir])
                self.assertIn("新登记 0", out.getvalue())

                os.utime(path, (time.time(), time.time()))
                with capture() as (out, err):
                    cli.main(["autoregister", "--window", "600", "--state-dir", state_dir])
                self.assertIn("新登记 1", out.getvalue())
                records = history.load(state_dir)
                self.assertEqual(len(records), 2)
                self.assertIsNotNone(records[-1]["session_mtime"])


class StateFallbackTest(unittest.TestCase):
    def test_unwritable_default_falls_back_to_temp(self):
        from steward import state

        with mock.patch.object(state, "default_state_dir", lambda: "Z:/definitely/not/writable"):
            chosen = state.writable_dir()
        self.assertEqual(chosen, state.fallback_state_dir())


if __name__ == "__main__":
    unittest.main()
