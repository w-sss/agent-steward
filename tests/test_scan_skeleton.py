"""票 01 的验收测试：CLI 进程级，只断言外部可见行为。"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_steward(args, cwd=None, state_dir=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = REPO
    env["PYTHONIOENCODING"] = "utf-8"
    argv = [sys.executable, "-m", "steward"] + args
    if state_dir:
        argv += ["--state-dir", state_dir]
    return subprocess.run(
        argv,
        cwd=cwd or REPO,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


class ScanSkeletonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.state = os.path.join(self.root, "state")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, relpath, content="x"):
        full = os.path.join(self.root, relpath)
        os.makedirs(os.path.dirname(full), exist_ok=True) if os.path.dirname(full) else None
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(content)
        return full

    def test_chinese_paths_render_without_replacement(self):
        self.write("资料/报告.md", "内容")
        result = run_steward(["scan", "--workspace", self.root], state_dir=self.state)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout.decode("utf-8")
        self.assertIn("资料", out)
        self.assertIn("报告.md", out)
        self.assertNotIn("\ufffd", out)

    def test_rows_have_index_path_size_and_time(self):
        self.write("b.txt", "12345")
        self.write("a.txt", "")
        result = run_steward(["scan", "--workspace", self.root], state_dir=self.state)
        out = result.stdout.decode("utf-8")
        rows = [
            line for line in out.splitlines()
            if line.startswith("| ") and line.split("|")[1].strip().isdigit()
        ]
        self.assertEqual(len(rows), 2, out)
        indexes = [row.split("|")[1].strip() for row in rows]
        self.assertEqual(indexes, ["1", "2"])
        self.assertIn("5 B", rows[1])
        self.assertIn("0 B", rows[0])

    def test_empty_directory_reports_clearly(self):
        result = run_steward(["scan", "--workspace", self.root], state_dir=self.state)
        self.assertEqual(result.returncode, 0)
        out = result.stdout.decode("utf-8")
        self.assertIn("未发现产物", out)

    def test_missing_workspace_exits_one(self):
        missing = os.path.join(self.root, "不存在")
        result = run_steward(["scan", "--workspace", missing], state_dir=self.state)
        self.assertEqual(result.returncode, 1)
        self.assertIn("路径不存在", result.stderr.decode("utf-8"))

    def test_unknown_subcommand_exits_one(self):
        result = run_steward(["frobnicate"])
        self.assertEqual(result.returncode, 1)
        self.assertIn("错误", result.stderr.decode("utf-8"))

    def test_redirected_output_is_readable_utf8(self):
        self.write("子目录/文件.txt", "x")
        env = dict(os.environ)
        env["PYTHONPATH"] = REPO
        target = os.path.join(self.root, "out.md")
        with open(target, "wb") as handle:
            subprocess.run(
                [sys.executable, "-m", "steward", "scan", "--workspace", self.root, "--state-dir", self.state],
                cwd=REPO,
                env=env,
                stdout=handle,
                stderr=subprocess.PIPE,
                check=True,
            )
        with open(target, "r", encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("子目录", text)


if __name__ == "__main__":
    unittest.main()
