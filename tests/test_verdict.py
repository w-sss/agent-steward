"""ticket 03：证据与三态建议。"""

import json
import shutil
import subprocess
import unittest
from unittest import mock

from helpers import TempDir, fake_home, write_file
from steward import report, scan


def _by_rel(result, relpath):
    for item in result.artifacts:
        if item.relpath.replace("\\", "/") == relpath:
            return item
    raise AssertionError("清单里没有 %s" % relpath)


class WorkspaceVerdictTest(unittest.TestCase):
    def test_expired_log_is_clearable(self):
        with TempDir() as root:
            write_file(root, "logs/old.log", age_days=60)
            result = scan.scan_workspace(root)
            item = _by_rel(result, "logs/old.log")
            self.assertEqual(item.verdict, "可清")
            codes = [code for code, _note in item.clears]
            self.assertIn("expired", codes)
            self.assertIn("disposable_kind", codes)

    def test_fresh_file_is_protected(self):
        with TempDir() as root:
            write_file(root, "notes.md", age_days=1)
            result = scan.scan_workspace(root)
            item = _by_rel(result, "notes.md")
            self.assertEqual(item.verdict, "保留")
            self.assertIn("fresh", [code for code, _note in item.protects])

    def test_unknown_when_only_one_evidence(self):
        with TempDir() as root:
            write_file(root, "data.bin", age_days=60)
            result = scan.scan_workspace(root)
            item = _by_rel(result, "data.bin")
            self.assertEqual(item.verdict, "未知")
            self.assertEqual(len(item.clears), 0)

    def test_duplicates_in_temp_dir_are_clearable(self):
        with TempDir() as root:
            body = b"y" * 8192
            write_file(root, "dump/a.txt", content=body, age_days=60)
            write_file(root, "dump/b.txt", content=body, age_days=60)
            result = scan.scan_workspace(root)
            for relpath in ("dump/a.txt", "dump/b.txt"):
                item = _by_rel(result, relpath)
                self.assertEqual(item.verdict, "可清")
                self.assertIn("duplicate", [code for code, _note in item.clears])

    def test_empty_instruction_is_hazard(self):
        with TempDir() as root:
            write_file(root, "AGENTS.md", content=b"")
            result = scan.scan_workspace(root)
            codes = [hazard["code"] for hazard in result.hazards]
            self.assertIn("empty_injection", codes)
            self.assertEqual(_by_rel(result, "AGENTS.md").verdict, "保留")

    def test_deterministic_results(self):
        with TempDir() as root:
            write_file(root, "logs/old.log", age_days=60)
            write_file(root, "notes.md", age_days=1)
            first = report.render_json(scan.scan_workspace(root))
            second = report.render_json(scan.scan_workspace(root))
            self.assertEqual(first, second)
            self.assertEqual(json.loads(first)["meta"]["file_count"], 2)

    def test_git_tracked_files_are_protected(self):
        if shutil.which("git") is None:
            self.skipTest("没有 git")
        with TempDir() as root:
            write_file(root, "tracked.bin", age_days=60)
            subprocess.run(["git", "-C", root, "init", "-q"], check=True)
            subprocess.run(["git", "-C", root, "add", "tracked.bin"], check=True)
            result = scan.scan_workspace(root)
            item = _by_rel(result, "tracked.bin")
            self.assertEqual(item.verdict, "保留")
            self.assertIn("git_tracked", [code for code, _note in item.protects])


class AgentVerdictTest(unittest.TestCase):
    def _scan(self, root, home):
        with mock.patch.object(scan, "agent_home", lambda name: home):
            return scan.scan_agent("codex")

    def test_stale_cache_clearable(self):
        with TempDir() as root:
            home = fake_home(root, ".codex", {"cache/blob.bin": {"age_days": 60, "size": 2048}})
            result = self._scan(root, home)
            item = _by_rel(result, "cache/blob.bin")
            self.assertEqual(item.verdict, "可清")
            self.assertIn("expired", [code for code, _note in item.clears])

    def test_memory_is_protected(self):
        with TempDir() as root:
            home = fake_home(root, ".codex", {"memories/MEMORY.md": {"age_days": 200, "size": 4096}})
            result = self._scan(root, home)
            item = _by_rel(result, "memories/MEMORY.md")
            self.assertEqual(item.verdict, "保留")
            self.assertIn("protected_kind", [code for code, _note in item.protects])


if __name__ == "__main__":
    unittest.main()
