"""ticket 04：agent 家目录扫描。"""

import unittest
from unittest import mock

from helpers import TempDir, fake_home, write_file
from steward import scan


class AgentScopeTest(unittest.TestCase):
    def test_runtime_tree_skipped_and_counted(self):
        with TempDir() as root:
            home = fake_home(
                root,
                ".codex",
                {
                    "sessions/2026/12/12/rollout-1.jsonl": {"size": 1024},
                    "cache/blob.bin": {"size": 2048},
                    "node_modules/pkg/index.js": {"size": 4096},
                    "logs/run.log": {"size": 512},
                },
            )
            with mock.patch.object(scan, "agent_home", lambda name: home):
                result = scan.scan_agent("codex")
            relpaths = [item.relpath.replace("\\", "/") for item in result.artifacts]
            self.assertFalse(any("node_modules" in relpath for relpath in relpaths))
            self.assertIn("sessions/2026/12/12/rollout-1.jsonl", relpaths)
            self.assertGreaterEqual(result.skipped_dirs, 1)
            self.assertGreaterEqual(result.skipped_bytes, 4096)

    def test_abandoned_agent_reported(self):
        with TempDir() as root:
            home = fake_home(root, ".lingma", {"cache/old.bin": {"age_days": 200}})
            with mock.patch.object(scan, "agent_home", lambda name: home):
                result = scan.scan_agent("lingma")
            self.assertTrue(result.meta["abandoned"])
            self.assertGreater(result.meta["agent_idle_days"], 90)

    def test_unknown_agent_rejected(self):
        with self.assertRaises(scan.ScanError) as raised:
            scan.scan_agent("no-such-agent")
        self.assertIn("支持", str(raised.exception))

    def test_zcode_home_registered(self):
        self.assertTrue(scan.agent_home("zcode").endswith(".zcode"))
        with TempDir() as root:
            home = fake_home(root, ".zcode", {"v2/sessions/a.jsonl": {"size": 2048}})
            with mock.patch.object(scan, "agent_home", lambda name: home):
                result = scan.scan_agent("zcode")
            self.assertEqual(result.meta["agent"], "zcode")
            self.assertEqual(len(result.artifacts), 1)

    def test_missing_home_is_error(self):
        with TempDir() as root:
            with mock.patch.object(scan, "agent_home", lambda name: root + "/nope"):
                with self.assertRaises(scan.ScanError) as raised:
                    scan.scan_agent("codex")
        self.assertIn("不存在", str(raised.exception))

    def test_clusters_group_by_top_dir(self):
        with TempDir() as root:
            home = fake_home(
                root,
                ".qoder",
                {"cache/a.bin": {"size": 100}, "logs/b.log": {"size": 200}},
            )
            with mock.patch.object(scan, "agent_home", lambda name: home):
                result = scan.scan_agent("qoder")
            names = [cluster["cluster"] for cluster in result.clusters]
            self.assertIn("cache", names)
            self.assertIn("logs", names)


if __name__ == "__main__":
    unittest.main()
