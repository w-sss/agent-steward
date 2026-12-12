"""M5：机器级视图。"""

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from helpers import TempDir, capture
from steward import audit, cli


def _item(size, verdict="保留", injection="否"):
    return SimpleNamespace(size=size, verdict=verdict, injection=injection, path="x", kind="state")


def _result(agent, items, hazards=None):
    injection = {"是": 0, "可能": 0, "否": 0}
    for item in items:
        injection[item.injection] += 1
    return SimpleNamespace(
        scope="agent",
        root="C:\\fake\\" + agent,
        artifacts=items,
        hazards=hazards or [],
        meta={"agent": agent, "injection": injection},
    )


class AuditSummarizeTest(unittest.TestCase):
    def test_totals_rows_and_injection(self):
        results = [
            _result("codex", [_item(100, "可清"), _item(50, "保留", "是"), _item(10, "未知", "可能")]),
            _result("lingma", [_item(300, "可清")]),
        ]
        summary = audit.summarize(results, skipped=["qoder"])
        self.assertEqual(summary["totals"]["files"], 4)
        self.assertEqual(summary["totals"]["bytes"], 460)
        self.assertEqual(summary["totals"]["clearable_bytes"], 400)
        self.assertEqual(summary["totals"]["surface_bytes"], 60)
        self.assertEqual(summary["injection"]["是"], 1)
        self.assertEqual(summary["injection"]["可能"], 1)
        self.assertEqual([row["agent"] for row in summary["rows"]], ["lingma", "codex"])
        self.assertEqual(summary["skipped"], ["qoder"])

    def test_hazards_grouped_by_code(self):
        results = [
            _result(
                "codex",
                [_item(1)],
                hazards=[
                    {"code": "empty_injection", "path": "a/AGENTS.md", "size": 0},
                    {"code": "credential", "path": "a/auth.json", "size": 10},
                ],
            )
        ]
        summary = audit.summarize(results)
        self.assertEqual(summary["hazard_count"], 2)
        self.assertEqual(len(summary["hazards"]["empty_injection"]), 1)
        self.assertEqual(summary["hazards"]["empty_injection"][0]["agent"], "codex")

    def test_empty_render(self):
        text = audit.render(audit.summarize([], skipped=["codex"]))
        self.assertIn("没有扫到任何 agent", text)

    def test_render_sections(self):
        summary = audit.summarize(
            [
                _result(
                    "codex",
                    [_item(1024, "可清")],
                    hazards=[{"code": "huge_injection", "path": "p/AGENTS.md", "size": 30000}],
                )
            ]
        )
        text = audit.render(summary)
        self.assertIn("机器级审计", text)
        self.assertIn("超大注入口（1）", text)
        self.assertIn("p/AGENTS.md", text)
        self.assertIn("凭据（0）", text)
        self.assertIn("再拆超大注入口", text)


class AuditCliTest(unittest.TestCase):
    def test_cli_exit_two_with_hazard_and_json(self):
        with TempDir() as root:
            fake = _result(
                "codex",
                [_item(1024, "可清")],
                hazards=[{"code": "empty_injection", "path": "a/AGENTS.md", "size": 0}],
            )
            with mock.patch.object(cli.scan, "agent_home", lambda name: root):
                with mock.patch.object(cli.scan, "scan_agent", lambda name: fake):
                    with capture() as (out, err):
                        code = cli.main(["audit", "--agent", "codex"])
            self.assertEqual(code, 2)
            self.assertIn("空注入口", out.getvalue())

    def test_cli_json_shape(self):
        with TempDir() as root:
            fake = _result("codex", [_item(1024, "可清")])
            with mock.patch.object(cli.scan, "agent_home", lambda name: root):
                with mock.patch.object(cli.scan, "scan_agent", lambda name: fake):
                    with capture() as (out, err):
                        code = cli.main(["audit", "--agent", "codex", "--json"])
            self.assertEqual(code, 0)
            data = json.loads(out.getvalue())
            self.assertEqual(data["totals"]["files"], 1)
            self.assertEqual(data["rows"][0]["agent"], "codex")

    def test_cli_missing_home_skipped(self):
        with TempDir() as root:
            missing = root + "-nope"
            with mock.patch.object(cli.scan, "agent_home", lambda name: missing):
                with capture() as (out, err):
                    code = cli.main(["audit", "--agent", "codex"])
            self.assertEqual(code, 0)
            self.assertIn("没有扫到任何 agent", out.getvalue())


if __name__ == "__main__":
    unittest.main()
