"""M6：一键接入（pip 可安装 + init 生成 DSH 插件与 Claude 钩子）。"""

import json
import os
import unittest
from unittest import mock

from helpers import TempDir, capture, write_file
from steward import cli, install


class DetectTest(unittest.TestCase):
    def test_detect_only_existing_dirs(self):
        with TempDir() as root:
            os.makedirs(os.path.join(root, ".dsh"))
            os.makedirs(os.path.join(root, ".claude"))
            found = install.detect(root)
            self.assertTrue(found["dsh"])
            self.assertTrue(found["claude"])
            self.assertFalse(found["codex"])


class DshBundleTest(unittest.TestCase):
    def test_bundle_written_with_local_paths(self):
        with TempDir() as root:
            dest, status = install.write_dsh_bundle(root, python=r"C:\Python\python.exe", project_dir="")
            self.assertEqual(status, "written")
            self.assertTrue(os.path.isfile(os.path.join(dest, "package.json")))
            self.assertTrue(os.path.isfile(os.path.join(dest, "index.js")))
            with open(os.path.join(dest, "cordis.patch.yml"), encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("C:\\Python\\python.exe", text)
            self.assertIn("steward-autoregister", text)

    def test_second_write_keeps_existing_unless_forced(self):
        with TempDir() as root:
            install.write_dsh_bundle(root)
            _dest, status = install.write_dsh_bundle(root)
            self.assertEqual(status, "exists")
            _dest, status = install.write_dsh_bundle(root, force=True)
            self.assertEqual(status, "rewritten")

    def test_dry_run_creates_nothing(self):
        with TempDir() as root:
            dest, status = install.write_dsh_bundle(root, dry_run=True)
            self.assertTrue(status.startswith("would-"))
            self.assertFalse(os.path.isdir(dest))


class ClaudeHookTest(unittest.TestCase):
    def _settings(self, root):
        return os.path.join(root, ".claude", "settings.json")

    def test_install_merges_existing_settings_and_backs_up(self):
        with TempDir() as root:
            write_file(root, ".claude/settings.json", content=json.dumps({"env": {"A": "1"}}).encode())
            script, status = install.install_claude_hook(root, python=r"C:\Python\python.exe")
            self.assertEqual(status, "installed")
            self.assertTrue(os.path.isfile(script))
            with open(script, encoding="utf-8") as handle:
                self.assertIn(r"C:\Python\python.exe", handle.read())
            with open(self._settings(root), encoding="utf-8") as handle:
                data = json.load(handle)
            self.assertEqual(data["env"], {"A": "1"})
            commands = [hook["command"] for entry in data["hooks"]["SessionEnd"] for hook in entry["hooks"]]
            self.assertEqual(commands, [script])
            backups = [name for name in os.listdir(os.path.join(root, ".claude")) if ".bak-steward-" in name]
            self.assertEqual(len(backups), 1)

    def test_second_install_is_idempotent(self):
        with TempDir() as root:
            write_file(root, ".claude/settings.json", content=b"{}")
            install.install_claude_hook(root)
            _script, status = install.install_claude_hook(root)
            self.assertEqual(status, "exists")
            with open(self._settings(root), encoding="utf-8") as handle:
                data = json.load(handle)
            self.assertEqual(len(data["hooks"]["SessionEnd"]), 1)

    def test_remove_keeps_other_settings(self):
        with TempDir() as root:
            write_file(root, ".claude/settings.json", content=json.dumps({"env": {"A": "1"}}).encode())
            script, _status = install.install_claude_hook(root)
            self.assertTrue(install.remove_claude_hook(root))
            self.assertFalse(os.path.isfile(script))
            with open(self._settings(root), encoding="utf-8") as handle:
                data = json.load(handle)
            self.assertEqual(data, {"env": {"A": "1"}})


class InitCliTest(unittest.TestCase):
    def test_dry_run_reports_dsh(self):
        with TempDir() as root:
            os.makedirs(os.path.join(root, ".dsh"))
            with mock.patch.object(os.path, "expanduser", lambda value: root):
                with capture() as (out, err):
                    code = cli.main(["init", "--dry-run"])
            self.assertEqual(code, 0)
            text = out.getvalue()
            self.assertIn("DSH 插件", text)
            self.assertIn("would-written", text)
            self.assertFalse(os.path.isdir(os.path.join(root, ".steward", "dsh-plugin")))

    def test_init_without_agents_explains(self):
        with TempDir() as root:
            with mock.patch.object(os.path, "expanduser", lambda value: root):
                with capture() as (out, err):
                    code = cli.main(["init"])
            self.assertEqual(code, 0)
            self.assertIn("没有探测到", out.getvalue())


class SkillTest(unittest.TestCase):
    def test_install_skill_copies_into_both_homes(self):
        with TempDir() as root:
            results = install.install_skill(root)
            self.assertEqual(len(results), 2)
            for dest, status in results:
                self.assertEqual(status, "written")
                path = os.path.join(dest, "SKILL.md")
                self.assertTrue(os.path.isfile(path))
                with open(path, encoding="utf-8") as handle:
                    text = handle.read()
                self.assertIn("name: steward", text)
                self.assertIn("Never skip the plan step", text)

    def test_remove_skill_only_removes_own_dir(self):
        with TempDir() as root:
            others = os.path.join(root, ".claude", "skills", "other")
            os.makedirs(others)
            with open(os.path.join(others, "SKILL.md"), "w", encoding="utf-8") as handle:
                handle.write("other")
            install.install_skill(root, agents=("claude",))
            removed = install.remove_skill(root)
            self.assertEqual(len(removed), 1)
            self.assertFalse(os.path.isdir(os.path.join(root, ".claude", "skills", "steward")))
            self.assertTrue(os.path.isdir(others))

    def test_cli_init_skill_flag(self):
        with TempDir() as root:
            os.makedirs(os.path.join(root, ".dsh"))
            os.makedirs(os.path.join(root, ".claude"))
            with mock.patch.object(os.path, "expanduser", lambda value: root):
                with capture() as (out, err):
                    code = cli.main(["init", "--skill"])
            self.assertEqual(code, 0)
            self.assertIn("Skill", out.getvalue())
            self.assertTrue(
                os.path.isfile(os.path.join(root, ".dsh", "skills", "steward", "SKILL.md"))
            )


if __name__ == "__main__":
    unittest.main()
