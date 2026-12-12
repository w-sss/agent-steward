"""ticket 06：危险项与退出码 2。"""

import os
import unittest

from helpers import TempDir, capture, write_file
from steward import cli, report, scan


class HazardTest(unittest.TestCase):
    def test_credential_flagged_without_content(self):
        with TempDir() as root:
            write_file(root, "proj/auth.json", content=b'{"token": "sk-secret-value"}')
            result = scan.scan_workspace(root + "/proj")
            codes = [hazard["code"] for hazard in result.hazards]
            self.assertIn("credential", codes)
            text = report.render(result, full=True)
            self.assertNotIn("sk-secret-value", text)

    def test_huge_instruction_flagged(self):
        with TempDir() as root:
            write_file(root, "AGENTS.md", size=25 * 1024)
            result = scan.scan_workspace(root)
            codes = [hazard["code"] for hazard in result.hazards]
            self.assertIn("huge_injection", codes)

    def test_empty_instruction_flagged(self):
        with TempDir() as root:
            write_file(root, "AGENTS.md", content=b"")
            result = scan.scan_workspace(root)
            self.assertIn("empty_injection", [hazard["code"] for hazard in result.hazards])

    def test_exit_code_two_when_hazard(self):
        with TempDir() as root:
            write_file(root, "AGENTS.md", content=b"")
            with capture() as (out, err):
                code = cli.main(["scan", "--workspace", root, "--state-dir", os.path.join(root, "state")])
            self.assertEqual(code, 2)
            self.assertIn("需要你注意", out.getvalue())

    def test_exit_code_zero_without_hazard(self):
        with TempDir() as root:
            write_file(root, "notes.md", content=b"hi")
            with capture() as (out, err):
                code = cli.main(["scan", "--workspace", root, "--state-dir", os.path.join(root, "state")])
            self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
