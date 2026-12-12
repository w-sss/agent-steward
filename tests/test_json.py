"""ticket 09：JSON 输出与参数护栏。"""

import json
import os
import unittest

from helpers import TempDir, capture, write_file
from steward import cli


class JsonOutputTest(unittest.TestCase):
    def test_json_shape_and_consistency(self):
        with TempDir() as root:
            write_file(root, "AGENTS.md", content=b"hello")
            write_file(root, "dump/s12.txt", size=2048, age_days=60)
            write_file(root, "中文 文档.md", content=b"hi")
            with capture() as (out, err):
                code = cli.main(["scan", "--workspace", root, "--json", "--state-dir", os.path.join(root, "state")])
            self.assertEqual(code, 0)
            data = json.loads(out.getvalue())
            for key in ("meta", "scope", "root", "skipped", "artifacts", "clusters", "hazards"):
                self.assertIn(key, data)
            self.assertEqual(data["scope"], "workspace")
            self.assertEqual(data["meta"]["file_count"], len(data["artifacts"]))
            self.assertEqual(data["meta"]["total_bytes"], sum(item["size"] for item in data["artifacts"]))
            paths = [item["path"] for item in data["artifacts"]]
            self.assertTrue(any("中文 文档.md" in path for path in paths))
            for item in data["artifacts"]:
                for key in ("index", "path", "size", "mtime", "kind", "injection", "verdict"):
                    self.assertIn(key, item)

    def test_json_with_hazard_exits_two(self):
        with TempDir() as root:
            write_file(root, "AGENTS.md", content=b"")
            with capture() as (out, err):
                code = cli.main(["scan", "--workspace", root, "--json", "--state-dir", os.path.join(root, "state")])
            self.assertEqual(code, 2)
            data = json.loads(out.getvalue())
            self.assertGreaterEqual(len(data["hazards"]), 1)


class GuardTest(unittest.TestCase):
    def _code(self, argv):
        with capture() as (out, err):
            return cli.main(argv), out.getvalue(), err.getvalue()

    def test_agent_with_workspace_rejected(self):
        code, _out, err = self._code(["scan", "--agent", "codex", "--workspace", "."])
        self.assertEqual(code, 1)
        self.assertIn("只能选一个", err)

    def test_unknown_agent_rejected(self):
        code, _out, err = self._code(["scan", "--agent", "nope"])
        self.assertEqual(code, 1)
        self.assertIn("未知的 agent", err)

    def test_bad_session_rejected(self):
        code, _out, err = self._code(["scan", "--session", "does-not-exist"])
        self.assertEqual(code, 1)
        self.assertIn("没有这个会话", err)

    def test_missing_subcommand_prints_guide(self):
        code, out, err = self._code([])
        self.assertEqual(code, 0)
        self.assertIn("三步用法", out)

    def test_bad_directory(self):
        code, _out, err = self._code(["scan", "--workspace", "Z:/definitely/not/here"])
        self.assertEqual(code, 1)

    def test_bad_plan_path(self):
        code, _out, err = self._code(["apply", "Z:/nope/plan.json", "--yes"])
        self.assertEqual(code, 1)
        self.assertIn("计划文件不存在", err)


if __name__ == "__main__":
    unittest.main()
