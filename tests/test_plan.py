"""ticket 07：计划、执行、隔离与回滚。"""

import json
import os
import unittest

from helpers import TempDir, write_file
from steward import plan, scan


class SelectionTest(unittest.TestCase):
    def test_parse_list_and_range(self):
        self.assertEqual(plan.parse_selection("3,5-6"), [3, 5, 6])

    def test_deduplicates(self):
        self.assertEqual(plan.parse_selection("2,2,1"), [1, 2])

    def test_invalid_raises(self):
        for text in ("", "x", "0", "5-3", "1,,2"):
            with self.assertRaises(plan.PlanError):
                plan.parse_selection(text)


class PlanLifecycleTest(unittest.TestCase):
    def _setup(self, root, state_dir):
        write_file(root, "dump/a.txt", content=b"AAA", age_days=60)
        write_file(root, "dump/b.txt", content=b"BBB", age_days=60)
        result = scan.scan_workspace(root)
        anchors = {}
        for item in result.artifacts:
            anchors[item.relpath.replace("\\", "/")] = item.index
        return result, anchors

    def test_build_is_read_only(self):
        with TempDir() as root, TempDir() as state_dir:
            result, anchors = self._setup(root, state_dir)
            before = sorted(os.listdir(os.path.join(root, "dump")))
            plan_path, data = plan.build(result, str(anchors["dump/a.txt"]), state_dir=state_dir)
            after = sorted(os.listdir(os.path.join(root, "dump")))
            self.assertEqual(before, after)
            self.assertTrue(os.path.isfile(plan_path))
            self.assertEqual(len(data["items"]), 1)
            self.assertEqual(len(data["items"][0]["sha1"]), 40)

    def test_out_of_range_reports_available(self):
        with TempDir() as root, TempDir() as state_dir:
            result, _anchors = self._setup(root, state_dir)
            with self.assertRaises(plan.PlanError) as raised:
                plan.build(result, "99", state_dir=state_dir)
            self.assertIn("可用范围", str(raised.exception))

    def test_apply_requires_confirmation(self):
        with TempDir() as root, TempDir() as state_dir:
            result, anchors = self._setup(root, state_dir)
            plan_path, _data = plan.build(result, str(anchors["dump/a.txt"]), state_dir=state_dir)
            with self.assertRaises(plan.PlanError) as raised:
                plan.apply(plan_path, assume_yes=False)
            self.assertIn("--yes", str(raised.exception))
            self.assertTrue(os.path.isfile(os.path.join(root, "dump", "a.txt")))

    def test_apply_moves_and_restore_returns(self):
        with TempDir() as root, TempDir() as state_dir:
            result, anchors = self._setup(root, state_dir)
            plan_path, _data = plan.build(result, str(anchors["dump/a.txt"]), state_dir=state_dir)
            manifest = plan.apply(plan_path, assume_yes=True)
            original = os.path.join(root, "dump", "a.txt")
            self.assertFalse(os.path.exists(original))
            self.assertEqual(len(manifest["items"]), 1)
            quarantine = os.path.dirname(manifest["items"][0]["dest"])
            self.assertTrue(os.path.isfile(os.path.join(quarantine, "manifest.json")))

            restored, failures = plan.restore(plan_path, assume_yes=True)
            self.assertEqual(failures, [])
            self.assertEqual(restored, [original])
            with open(original, "rb") as handle:
                self.assertEqual(handle.read(), b"AAA")

    def test_restore_refuses_overwrite(self):
        with TempDir() as root, TempDir() as state_dir:
            result, anchors = self._setup(root, state_dir)
            plan_path, _data = plan.build(result, str(anchors["dump/a.txt"]), state_dir=state_dir)
            plan.apply(plan_path, assume_yes=True)
            write_file(root, "dump/a.txt", content=b"NEW")
            restored, failures = plan.restore(plan_path, assume_yes=True)
            self.assertEqual(restored, [])
            self.assertEqual(len(failures), 1)
            self.assertIn("拒绝覆盖", failures[0][1])

    def test_restore_refuses_tampered_copy(self):
        with TempDir() as root, TempDir() as state_dir:
            result, anchors = self._setup(root, state_dir)
            plan_path, _data = plan.build(result, str(anchors["dump/a.txt"]), state_dir=state_dir)
            manifest = plan.apply(plan_path, assume_yes=True)
            with open(manifest["items"][0]["dest"], "wb") as handle:
                handle.write(b"TAMPERED")
            restored, failures = plan.restore(plan_path, assume_yes=True)
            self.assertEqual(restored, [])
            self.assertIn("哈希校验失败", failures[0][1])

    def test_apply_rejects_changed_file(self):
        with TempDir() as root, TempDir() as state_dir:
            result, anchors = self._setup(root, state_dir)
            plan_path, _data = plan.build(result, str(anchors["dump/a.txt"]), state_dir=state_dir)
            write_file(root, "dump/a.txt", content=b"CHANGED")
            with self.assertRaises(plan.PlanError) as raised:
                plan.apply(plan_path, assume_yes=True)
            self.assertIn("拒绝执行", str(raised.exception))

    def test_plan_file_is_json(self):
        with TempDir() as root, TempDir() as state_dir:
            result, anchors = self._setup(root, state_dir)
            plan_path, _data = plan.build(result, str(anchors["dump/a.txt"]), state_dir=state_dir)
            with open(plan_path, encoding="utf-8") as handle:
                loaded = json.load(handle)
            self.assertEqual(loaded["status"], "planned")
            self.assertEqual(loaded["selection"], str(anchors["dump/a.txt"]))


if __name__ == "__main__":
    unittest.main()
