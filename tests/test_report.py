"""v0.5：可视化报告、隔离区视图与引导。"""

import json
import os
import unittest
from unittest import mock

from helpers import TempDir, capture, write_file
from steward import cli, html_report, scan, state


def _write_plan(state_dir, plan_id, status="applied", item_path=None, size=100, dest="whatever"):
    folder = os.path.join(state_dir, "plans")
    os.makedirs(folder, exist_ok=True)
    plan = {
        "id": plan_id,
        "created": "2026-12-12T22:10:00",
        "status": status,
        "items": [{"index": 1, "path": item_path, "size": size, "dest": dest}],
    }
    with open(os.path.join(folder, plan_id + ".json"), "w", encoding="utf-8") as handle:
        json.dump(plan, handle, ensure_ascii=False)
    return plan


class ReportModelTest(unittest.TestCase):
    def test_collect_with_quarantine(self):
        with TempDir() as root:
            project = os.path.join(root, "proj")
            write_file(project, "AGENTS.md", content=b"")
            write_file(project, "docs/a.md", content=b"# a\n" * 50)
            state_dir = os.path.join(root, "state")
            quarantine = os.path.join(state.quarantine_root(state_dir), "20261212-221000-aaaa")
            os.makedirs(quarantine)
            dest = os.path.join(quarantine, "001_old.tmp")
            write_file(root, os.path.relpath(dest, root), content=b"x" * 100)
            _write_plan(
                state_dir,
                "20261212-221000-aaaa",
                item_path=os.path.join(project, "old.tmp"),
                size=100,
                dest=dest,
            )

            result = scan.scan_workspace(project)
            model = html_report.collect([result], state_dir, workspaces=[project])
            self.assertEqual(model["totals"]["files"], 2)
            self.assertEqual(len(model["quarantine"]), 1)
            self.assertGreater(model["quarantine_bytes"], 0)
            self.assertIn("restore", model["quarantine"][0]["restore"])
            self.assertEqual(model["hazards"]["empty_injection"][0]["path"], os.path.join(project, "AGENTS.md"))
            self.assertTrue(model["next_steps"])

    def test_render_escapes_html(self):
        with TempDir() as root:
            project = os.path.join(root, "proj")
            write_file(project, "a&b.md", content=b"x" * 2048)
            state_dir = os.path.join(root, "state")
            model = html_report.collect([scan.scan_workspace(project)], state_dir, workspaces=[project])
            model["injection_items"].append(
                {"agent": "<agent>", "path": "<script>alert(1)</script>", "size": 1, "injection": "是", "kind": "text"}
            )
            model["injection_items"].append(
                {"agent": "x", "path": "a&b.md", "size": 1, "injection": "可能", "kind": "text"}
            )
            text = html_report.render(model)
            self.assertIn("steward 报告", text)
            self.assertIn("a&amp;b.md", text)
            self.assertNotIn("<script>alert(1)</script>", text)
            self.assertIn("&lt;script&gt;", text)
            for section in ("各 agent 体积", "注入口与危险项", "隔离区是什么", "不能做什么", "下一步"):
                self.assertIn(section, text)

    def test_write_creates_html(self):
        with TempDir() as root:
            project = os.path.join(root, "proj")
            write_file(project, "notes.md", content=b"hi")
            state_dir = os.path.join(root, "state")
            model = html_report.collect([scan.scan_workspace(project)], state_dir)
            path = html_report.write(model, os.path.join(root, "reports"))
            self.assertTrue(os.path.isfile(path))
            self.assertTrue(path.endswith(".html"))
            with open(path, "r", encoding="utf-8") as handle:
                self.assertIn("steward 报告", handle.read())


class ReportCliTest(unittest.TestCase):
    def test_cli_report_json_and_html(self):
        with TempDir() as root:
            project = os.path.join(root, "proj")
            write_file(project, "AGENTS.md", content=b"")
            state_dir = os.path.join(root, "state")
            out_dir = os.path.join(root, "out")
            with capture() as (out, err):
                code = cli.main(
                    ["report", "--workspace", project, "--out", out_dir, "--state-dir", state_dir, "--json"]
                )
            self.assertEqual(code, 2)
            data = json.loads(out.getvalue())
            self.assertIn("rows", data)
            self.assertEqual(data["scope_label"], "项目 " + project)
            with capture() as (out, err):
                code = cli.main(
                    ["report", "--workspace", project, "--out", out_dir, "--state-dir", state_dir]
                )
            self.assertEqual(code, 2)
            self.assertIn("报告：", out.getvalue())
            files = [name for name in os.listdir(out_dir) if name.endswith(".html")]
            self.assertEqual(len(files), 1)

    def test_home_directory_not_scanned_as_workspace(self):
        with TempDir() as root:
            state_dir = os.path.join(root, "state")
            with mock.patch.object(cli.os.path, "expanduser", lambda path: root):
                with mock.patch.object(cli.os, "getcwd", lambda: root):
                    with capture() as (out, err):
                        code = cli.main(["report", "--agent", "copilot", "--json", "--state-dir", state_dir])
            self.assertEqual(code, 0)
            self.assertIn("用户主目录", err.getvalue())
            self.assertEqual(json.loads(out.getvalue())["workspaces"], [])

    def test_scope_session(self):
        with TempDir() as root:
            project = os.path.join(root, "proj")
            write_file(project, "a.py", content=b"x")
            state_dir = os.path.join(root, "state")
            fake = scan.scan_workspace(project)
            fake.scope = "session"
            fake.meta["session"] = "s-1"
            with mock.patch.object(cli.scan, "scan_session", return_value=fake):
                with capture() as (out, err):
                    code = cli.main(["report", "--session", "s-1", "--json", "--state-dir", state_dir])
            self.assertEqual(code, 0)
            data = json.loads(out.getvalue())
            self.assertEqual(data["scope_label"], "会话 s-1（dsh）")
            self.assertEqual(data["rows"][0]["agent"], "会话 s-1")

    def test_scope_guard_rejects_mixed(self):
        with capture() as (out, err):
            code = cli.main(["report", "--workspace", ".", "--agent", "codex", "--state-dir", os.path.join(os.getcwd(), "x")])
        self.assertEqual(code, 1)
        self.assertIn("三选一", err.getvalue())

    def test_cli_guide_exit_zero(self):
        with capture() as (out, err):
            self.assertEqual(cli.main(["guide"]), 0)
        self.assertIn("隔离区是什么", out.getvalue())
        with capture() as (out, err):
            self.assertEqual(cli.main([]), 0)
        self.assertIn("三步用法", out.getvalue())


class QuarantineTest(unittest.TestCase):
    def test_list_and_json(self):
        with TempDir() as root:
            state_dir = os.path.join(root, "state")
            folder = os.path.join(state.quarantine_root(state_dir), "p1")
            os.makedirs(folder)
            dest = os.path.join(folder, "001_a.tmp")
            with open(dest, "w", encoding="utf-8") as handle:
                handle.write("x" * 20)
            _write_plan(state_dir, "p1", item_path="C:/x/a.tmp", size=20, dest=dest)

            with capture() as (out, err):
                self.assertEqual(cli.main(["quarantine", "--state-dir", state_dir]), 0)
            self.assertIn("p1", out.getvalue())
            self.assertIn("restore", out.getvalue())

            with capture() as (out, err):
                self.assertEqual(cli.main(["quarantine", "--json", "--state-dir", state_dir]), 0)
            data = json.loads(out.getvalue())
            self.assertEqual(data["items"][0]["id"], "p1")

    def test_empty_quarantine(self):
        with TempDir() as root:
            with capture() as (out, err):
                self.assertEqual(cli.main(["quarantine", "--state-dir", root]), 0)
            self.assertIn("空的", out.getvalue())


if __name__ == "__main__":
    unittest.main()
