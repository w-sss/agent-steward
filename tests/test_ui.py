"""交互页面隔离区只列出仍存在的文件。"""

import json
import os
import unittest

from helpers import TempDir, write_file
from steward import state, ui


class QuarantineRowsTest(unittest.TestCase):
    def _plan(self, state_dir, workspace, items, status="planned"):
        plan_id = "20261213-120000-smoke"
        plan_dir = state.ensure(state.plans_dir(state_dir))
        plan_path = os.path.join(plan_dir, plan_id + ".json")
        with open(plan_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "id": plan_id,
                    "created": "2026-12-13T12:00:00",
                    "status": status,
                    "scope": "workspace",
                    "root": workspace,
                    "cluster": "cache",
                    "items": items,
                },
                handle,
                ensure_ascii=False,
            )
        return plan_id

    def _item(self, workspace, name, index, dest, verdict="可清", **extra):
        return {
            "index": index,
            "path": os.path.join(workspace, "cache", name),
            "relpath": os.path.join("cache", name),
            "dest": dest,
            "size": 4,
            "verdict": verdict,
            **extra,
        }

    def test_pending_plan_hides_missing_source_and_blocks_execution(self):
        with TempDir() as workspace, TempDir() as state_dir:
            live = write_file(workspace, "cache/live.log", content=b"live")
            plan_id = "20261213-120000-smoke"
            quarantine = os.path.join(state.quarantine_root(state_dir), plan_id)
            items = [
                self._item(workspace, "live.log", 1, os.path.join(quarantine, "001_live.log")),
                self._item(workspace, "gone.log", 2, os.path.join(quarantine, "002_gone.log")),
            ]
            self._plan(state_dir, workspace, items)

            rows = ui._plan_rows(state_dir)

            self.assertEqual(len(rows), 1)
            self.assertEqual([item["path"] for item in rows[0]["files"]], [live])
            self.assertEqual(rows[0]["items"], 1)
            self.assertFalse(rows[0]["ui_executable"])
            self.assertIn("文件已不存在", rows[0]["ui_block_reason"])

    def test_plan_with_only_missing_sources_is_hidden(self):
        with TempDir() as workspace, TempDir() as state_dir:
            plan_id = "20261213-120000-smoke"
            quarantine = os.path.join(state.quarantine_root(state_dir), plan_id)
            items = [self._item(workspace, "gone.log", 1, os.path.join(quarantine, "001_gone.log"))]
            self._plan(state_dir, workspace, items)

            self.assertEqual(ui._plan_rows(state_dir), [])

    def test_quarantine_rows_only_contain_existing_copies(self):
        with TempDir() as workspace, TempDir() as state_dir:
            plan_id = "20261213-120000-smoke"
            quarantine = os.path.join(state.quarantine_root(state_dir), plan_id)
            live_dest = write_file(state_dir, os.path.join("quarantine", plan_id, "001_live.log"), content=b"live")
            items = [
                self._item(workspace, "live.log", 1, live_dest),
                self._item(workspace, "gone.log", 2, os.path.join(quarantine, "002_gone.log")),
            ]
            self._plan(state_dir, workspace, items, status="applied")

            rows = ui._plan_rows(state_dir)

            self.assertEqual(len(rows), 1)
            self.assertEqual([item["quarantine_path"] for item in rows[0]["files"]], [live_dest])
            self.assertEqual(rows[0]["items"], 1)

    def test_empty_or_deleted_plans_are_hidden(self):
        with TempDir() as workspace, TempDir() as state_dir:
            plan_id = "20261213-120000-smoke"
            quarantine = os.path.join(state.quarantine_root(state_dir), plan_id)
            items = [
                self._item(workspace, "gone.log", 1, os.path.join(quarantine, "001_gone.log"), deleted_at="2026-12-13T12:30:00"),
            ]
            self._plan(state_dir, workspace, items, status="deleted")

            self.assertEqual(ui._plan_rows(state_dir), [])


if __name__ == "__main__":
    unittest.main()
