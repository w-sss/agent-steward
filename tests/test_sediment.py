"""M4：把选中的产物沉淀成 Obsidian 笔记。"""

import os
import unittest

from helpers import TempDir, capture, write_file
from steward import cli, scan, sediment


def _artifact(root, relpath):
    result = scan.scan_workspace(root)
    for item in result.artifacts:
        if item.relpath.endswith(relpath.replace("/", os.sep)) or item.relpath == relpath:
            return item
    raise AssertionError("没找到 %s，实际有 %s" % (relpath, [item.relpath for item in result.artifacts]))


class SedimentTest(unittest.TestCase):
    def test_text_note_embeds_source(self):
        with TempDir() as root:
            vault = os.path.join(root, "vault")
            os.makedirs(vault)
            path = write_file(root, "tools/run.py", content=b"print('hi')\n")
            artifact = _artifact(root, "run.py")
            pairs = sediment.sediment(vault, [artifact], "复盘时要复现这个脚本")
            note_path = pairs[0][1]
            self.assertTrue(os.path.isfile(note_path))
            text = open(note_path, encoding="utf-8").read()
            self.assertIn("type: sediment", text)
            self.assertIn("留存原因：复盘时要复现这个脚本", text)
            self.assertIn("```python", text)
            self.assertIn("print('hi')", text)
            self.assertIn("sha256:", text)
            self.assertIn(path.replace("\\", "\\\\"), text)

    def test_index_rows_append(self):
        with TempDir() as root:
            vault = os.path.join(root, "vault")
            os.makedirs(vault)
            write_file(root, "a.md", content=b"# a")
            write_file(root, "b.md", content=b"# b")
            sediment.sediment(vault, [_artifact(root, "a.md")], "留着")
            sediment.sediment(vault, [_artifact(root, "b.md")], "也留着")
            index = open(os.path.join(vault, "steward", sediment.INDEX_NAME), encoding="utf-8").read()
            self.assertIn(sediment.MARKER_START, index)
            self.assertIn("-a.md", index)
            rows = [line for line in index.splitlines() if line.startswith("| ") and "---" not in line]
            self.assertEqual(len(rows), 3)

    def test_binary_not_embedded(self):
        with TempDir() as root:
            vault = os.path.join(root, "vault")
            os.makedirs(vault)
            write_file(root, "blob.bin", content=b"\x00\x01\x02binary")
            pairs = sediment.sediment(vault, [_artifact(root, "blob.bin")], "二进制样本")
            text = open(pairs[0][1], encoding="utf-8").read()
            self.assertIn("二进制文件，未内嵌", text)

    def test_large_not_embedded(self):
        with TempDir() as root:
            vault = os.path.join(root, "vault")
            os.makedirs(vault)
            write_file(root, "big.log", content=b"x" * 500)
            original = sediment.MAX_EMBED
            sediment.MAX_EMBED = 10
            try:
                pairs = sediment.sediment(vault, [_artifact(root, "big.log")], "太大")
            finally:
                sediment.MAX_EMBED = original
            text = open(pairs[0][1], encoding="utf-8").read()
            self.assertIn("未内嵌", text)

    def test_note_required(self):
        with TempDir() as root:
            vault = os.path.join(root, "vault")
            os.makedirs(vault)
            write_file(root, "a.md", content=b"x")
            with self.assertRaises(sediment.SedimentError):
                sediment.sediment(vault, [_artifact(root, "a.md")], "   ")

    def test_missing_vault(self):
        with TempDir() as root:
            write_file(root, "a.md", content=b"x")
            with self.assertRaises(sediment.SedimentError):
                sediment.sediment(os.path.join(root, "nope"), [_artifact(root, "a.md")], "x")

    def test_duplicate_names_get_suffix(self):
        with TempDir() as root:
            vault = os.path.join(root, "vault")
            os.makedirs(vault)
            write_file(root, "a.md", content=b"x")
            artifact = _artifact(root, "a.md")
            first = sediment.sediment(vault, [artifact], "一次")[0][1]
            second = sediment.sediment(vault, [artifact], "两次")[0][1]
            self.assertNotEqual(first, second)
            self.assertTrue(second.endswith("-2.md"))

    def test_tampered_index_refused(self):
        with TempDir() as root:
            vault = os.path.join(root, "vault")
            directory = os.path.join(vault, "steward")
            os.makedirs(directory)
            with open(os.path.join(directory, sediment.INDEX_NAME), "w", encoding="utf-8") as handle:
                handle.write("# 我自己的索引\n")
            write_file(root, "a.md", content=b"x")
            with self.assertRaises(sediment.SedimentError):
                sediment.sediment(vault, [_artifact(root, "a.md")], "x")


class SedimentCliTest(unittest.TestCase):
    def _setup(self, root):
        vault = os.path.join(root, "vault")
        os.makedirs(vault)
        write_file(root, "notes.md", content="# 笔记".encode("utf-8"))
        return vault

    def test_dry_run_writes_nothing(self):
        with TempDir() as root:
            vault = self._setup(root)
            with capture() as (out, err):
                code = cli.main(
                    ["sediment", "--workspace", root, "--select", "1", "--note", "留着", "--vault", vault, "--dry-run"]
                )
            self.assertEqual(code, 0)
            self.assertIn("预览", out.getvalue())
            self.assertFalse(os.path.exists(os.path.join(vault, "steward")))

    def test_real_run_writes_note_and_index(self):
        with TempDir() as root:
            vault = self._setup(root)
            with capture() as (out, err):
                code = cli.main(
                    ["sediment", "--workspace", root, "--select", "1", "--note", "留着", "--vault", vault]
                )
            self.assertEqual(code, 0)
            self.assertIn("已沉淀 1 份", out.getvalue())
            self.assertTrue(os.path.isdir(os.path.join(vault, "steward")))
            self.assertTrue(os.path.isfile(os.path.join(vault, "steward", sediment.INDEX_NAME)))

    def test_out_of_range_selection(self):
        with TempDir() as root:
            vault = self._setup(root)
            with capture() as (out, err):
                code = cli.main(
                    ["sediment", "--workspace", root, "--select", "9", "--note", "x", "--vault", vault]
                )
            self.assertEqual(code, 1)
            self.assertIn("超出范围", err.getvalue())

    def test_missing_note_rejected_by_parser(self):
        with TempDir() as root:
            vault = self._setup(root)
            with capture() as (out, err):
                with self.assertRaises(SystemExit) as caught:
                    cli.main(["sediment", "--workspace", root, "--select", "1", "--vault", vault])
            self.assertEqual(caught.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
