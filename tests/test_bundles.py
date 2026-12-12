"""v0.6：内容指纹与合集（展示层，不参与安全裁定）。"""

import json
import os
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from helpers import TempDir, capture, write_file
from steward import bundles, cli, fingerprint, history, scan


class FingerprintTest(unittest.TestCase):
    def test_markdown_title(self):
        with TempDir() as root:
            path = os.path.join(root, "note.md")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("# 交付说明\n\n正文\n")
            data = fingerprint.fingerprint(path, os.path.getsize(path))
            self.assertEqual(data["type_label"], "Markdown 文档")
            self.assertEqual(data["head"], "交付说明")
            self.assertFalse(data["binary"])

    def test_json_and_binary(self):
        with TempDir() as root:
            json_path = os.path.join(root, "a.json")
            with open(json_path, "w", encoding="utf-8") as handle:
                handle.write('{"a": 1, "b": 2}')
            self.assertEqual(fingerprint.fingerprint(json_path, 16)["head"], "字段：a、b")

            bin_path = os.path.join(root, "b.db")
            with open(bin_path, "wb") as handle:
                handle.write(b"\x00\x01\x02binary")
            data = fingerprint.fingerprint(bin_path, 9)
            self.assertTrue(data["binary"])
            self.assertEqual(data["head"], "")

    def test_credential_never_read(self):
        with TempDir() as root:
            path = os.path.join(root, "auth.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('{"token": "secret"}')
            self.assertIsNone(fingerprint.fingerprint(path, 20, kind="credential"))

    def test_error_hits(self):
        with TempDir() as root:
            path = os.path.join(root, "app.log")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("ok\nTraceback: Error\nfailed\n")
            data = fingerprint.fingerprint(path, os.path.getsize(path))
            self.assertEqual(data["type_label"], "日志")
            self.assertGreaterEqual(data["error_hits"], 2)

    def test_missing_file(self):
        self.assertIsNone(fingerprint.fingerprint("Z:/nope.txt", 10))


class BundleTest(unittest.TestCase):
    def test_workspace_bundles(self):
        with TempDir() as root:
            write_file(root, "logs/app.log", content=b"line\n")
            write_file(root, "src/a.py", content=b"print(1)\n")
            write_file(root, "README.md", content=b"# hi\n")
            result = scan.scan_workspace(root)
            result.meta["agent"] = "项目"
            built = bundles.build([result])
            names = {item["name"]: item for item in built}
            self.assertEqual(names["logs"]["purpose"], "日志")
            self.assertEqual(names["src"]["purpose"], "项目代码")
            self.assertEqual(names["（根目录）"]["purpose"], "项目文档")
            self.assertEqual(names["src"]["files"], 1)
            self.assertEqual(len(names["src"]["top_files"]), 1)
            self.assertEqual(names["src"]["top_files"][0]["type_label"], "Python 源码")
            groups = bundles.by_agent(built)
            self.assertEqual(groups[0]["agent"], "项目")
            self.assertEqual(groups[0]["files"], 3)

    def test_credential_bundle_keeps_type_hidden(self):
        item = SimpleNamespace(
            path="Z:/secret/auth.json",
            relpath="auth.json",
            size=20,
            kind="credential",
            verdict="保留",
            injection="否",
            mtime=1.0,
        )
        result = SimpleNamespace(
            scope="agent",
            root="Z:/secret",
            artifacts=[item],
            meta={"agent": "codex"},
        )
        built = bundles.build([result])
        self.assertEqual(built[0]["purpose"], "凭据")
        self.assertEqual(built[0]["top_files"][0]["type_label"], "")
        self.assertIn("steward scan --agent codex", built[0]["action"])


class ReportTableTest(unittest.TestCase):
    def test_table_output_is_compact_and_does_not_write_html(self):
        with TempDir() as root:
            write_file(root, "logs/a.log", content=b"x\n")
            write_file(root, "src/a.py", content=b"print(1)\n")
            state_dir = os.path.join(root, "state")
            with capture() as (out, err):
                code = cli.main(
                    ["report", "--workspace", root, "--table", "--state-dir", state_dir]
                )
            text = out.getvalue()
            self.assertEqual(code, 0)
            self.assertIn("| agent | 合集 |", text)
            self.assertIn("日志", text)
            self.assertNotIn("是什么", text)
            self.assertFalse(os.path.isdir(os.path.join(state_dir, "reports")))


class CurrentSessionTest(unittest.TestCase):
    def test_current_resolves_from_history(self):
        with TempDir() as root:
            state_dir = os.path.join(root, "state")
            project = os.path.join(root, "proj")
            os.makedirs(project)
            write_file(project, "a.py", content=b"print(1)\n")
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            history.append(
                state_dir,
                {
                    "ts": now,
                    "scope": "session",
                    "target": "abc",
                    "root": project,
                    "file_count": 1,
                    "total_bytes": 9,
                },
            )
            real = scan.scan_workspace(project)
            real.scope = "session"
            real.meta["session"] = "abc"
            with mock.patch.object(cli.scan, "scan_session", lambda agent, sid: real):
                with mock.patch.object(cli.os, "getcwd", lambda: project):
                    with capture() as (out, err):
                        code = cli.main(
                            ["report", "--session", "current", "--json", "--state-dir", state_dir]
                        )
            self.assertEqual(code, 0)
            data = json.loads(out.getvalue())
            self.assertIn("会话 abc", data["scope_label"])
            self.assertEqual(len(data["collections"]), 1)


if __name__ == "__main__":
    unittest.main()
