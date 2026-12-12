"""ticket 05：注入列（是 / 可能 / 否 + 原因）。"""

import unittest

from helpers import TempDir, write_file
from steward import scan


def _by_rel(result, relpath):
    for item in result.artifacts:
        if item.relpath.replace("\\", "/") == relpath:
            return item
    raise AssertionError("清单里没有 %s" % relpath)


class InjectionTest(unittest.TestCase):
    def test_instruction_is_yes(self):
        with TempDir() as root:
            write_file(root, "AGENTS.md", content=b"hello")
            result = scan.scan_workspace(root)
            item = _by_rel(result, "AGENTS.md")
            self.assertEqual(item.injection, "是")
            self.assertIn("注入口", item.injection_reason)

    def test_skill_dir_is_yes(self):
        with TempDir() as root:
            write_file(root, "skills/demo/SKILL.md")
            result = scan.scan_workspace(root)
            self.assertEqual(_by_rel(result, "skills/demo/SKILL.md").injection, "是")

    def test_docs_agents_is_maybe(self):
        with TempDir() as root:
            write_file(root, "docs/agents/triage-labels.md")
            result = scan.scan_workspace(root)
            item = _by_rel(result, "docs/agents/triage-labels.md")
            self.assertEqual(item.injection, "可能")
            self.assertTrue(item.injection_reason)

    def test_script_is_no(self):
        with TempDir() as root:
            write_file(root, "tools/run.py")
            result = scan.scan_workspace(root)
            item = _by_rel(result, "tools/run.py")
            self.assertEqual(item.injection, "否")

    def test_counts_in_meta(self):
        with TempDir() as root:
            write_file(root, "AGENTS.md")
            write_file(root, "docs/agents/x.md")
            write_file(root, "tools/run.py")
            result = scan.scan_workspace(root)
            self.assertEqual(result.meta["injection"]["是"], 1)
            self.assertEqual(result.meta["injection"]["可能"], 1)
            self.assertEqual(result.meta["injection"]["否"], 1)


if __name__ == "__main__":
    unittest.main()
