"""ticket 02：类别表与分类规则。"""

import os
import unittest

from steward import core, kinds, report, scan


class KindTableTest(unittest.TestCase):
    def test_every_kind_has_label_and_note(self):
        for kind_id, (label, note) in kinds.KINDS.items():
            self.assertTrue(label, kind_id)
            self.assertTrue(note, kind_id)

    def test_display_shows_label_and_note(self):
        text = kinds.display("cache")
        self.assertIn("缓存/索引", text)
        self.assertIn("（", text)

    def test_unknown_falls_back(self):
        self.assertEqual(kinds.label("nonsense"), "未知")
        self.assertEqual(kinds.display("nonsense"), "未知（未识别）")


class ClassifyWorkspaceTest(unittest.TestCase):
    def classify(self, relpath):
        return core.classify(relpath, "workspace")

    def test_instruction(self):
        self.assertEqual(self.classify("AGENTS.md"), "instruction")
        self.assertEqual(self.classify("sub/CLAUDE.md"), "instruction")

    def test_temp_before_doc(self):
        self.assertEqual(self.classify("dump/s12.txt"), "workspace_temp")
        self.assertEqual(self.classify("out.bak"), "workspace_temp")

    def test_script_and_doc(self):
        self.assertEqual(self.classify("tools/run.py"), "workspace_script")
        self.assertEqual(self.classify("docs/design.md"), "workspace_doc")

    def test_log(self):
        self.assertEqual(self.classify("logs/build.log"), "logs")


class ClassifyAgentTest(unittest.TestCase):
    def classify(self, relpath):
        return core.classify(relpath, "agent")

    def test_session(self):
        self.assertEqual(self.classify("sessions/--p--/session-a/session.v4.jsonl.zstd"), "session")
        self.assertEqual(self.classify("archived_sessions/rollout-1.jsonl"), "session")

    def test_skill_and_memory(self):
        self.assertEqual(self.classify("skills/foo/SKILL.md"), "skill")
        self.assertEqual(self.classify("memories/MEMORY.md"), "memory")
        self.assertEqual(self.classify("MEMORY.md"), "memory")

    def test_credential_and_config(self):
        self.assertEqual(self.classify("auth.json"), "credential")
        self.assertEqual(self.classify(".credentials.yaml"), "credential")
        self.assertEqual(self.classify("storages/settings.json"), "config")

    def test_cache(self):
        self.assertEqual(self.classify("cache/blob.bin"), "cache")


class KindsInReportTest(unittest.TestCase):
    def test_rows_carry_kind_display(self):
        with self._tempdir() as root:
            path = os.path.join(root, "notes.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("hi")
            result = scan.scan_workspace(root)
            text = report.render(result, full=True)
            self.assertIn("文档（项目说明）", text)
            self.assertIn("## 图例", text)

    def _tempdir(self):
        import tempfile

        class _Ctx:
            def __enter__(self):
                self.path = tempfile.mkdtemp()
                return self.path

            def __exit__(self, *exc):
                import shutil

                shutil.rmtree(self.path, ignore_errors=True)

        return _Ctx()


if __name__ == "__main__":
    unittest.main()
