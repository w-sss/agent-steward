"""ticket 08：会话层扫描。"""

import json
import os
import sys
import unittest
from unittest import mock

from helpers import TempDir, write_file
from steward import scan, session


def _make_dsh_session(home, project, session_id="abc"):
    folder = os.path.join(home, "sessions", "--proj--", "session-%s" % session_id)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "session.v4.jsonl")
    records = [
        {"type": "session", "id": session_id, "cwd": project},
        {
            "type": "tool/call",
            "data": {"name": "read", "arguments": json.dumps({"file_path": os.path.join(project, "a.py")})},
        },
        {
            "type": "tool/call",
            "data": {"name": "write", "arguments": json.dumps({"file_path": os.path.join(project, "b.py")})},
        },
        {"type": "tool/call", "data": {"name": "read", "arguments": json.dumps({"file_path": "C:/elsewhere/x.txt"})}},
    ]
    with open(path, "w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record) + "\n")
    return path


class SessionTest(unittest.TestCase):
    def test_only_touched_project_files_listed(self):
        with TempDir() as root:
            project = os.path.join(root, "proj")
            write_file(project, "a.py")
            write_file(project, "b.py")
            write_file(project, "c.py")
            path = _make_dsh_session(root, project)
            sessions_dir = os.path.dirname(os.path.dirname(os.path.dirname(path)))
            with mock.patch.object(session, "_dsh_home", lambda: sessions_dir):
                result = scan.scan_session("dsh", "abc", root=project)
            relpaths = sorted(item.relpath.replace("\\", "/") for item in result.artifacts)
            self.assertEqual(relpaths, ["a.py", "b.py"])
            actions = {item.relpath.replace("\\", "/"): item.action for item in result.artifacts}
            self.assertEqual(actions["a.py"], "读")
            self.assertEqual(actions["b.py"], "写")
            self.assertEqual(result.meta["touched_total"], 3)
            self.assertEqual(result.meta["touched_in_project"], 2)

    def test_unknown_session_lists_available(self):
        with TempDir() as root:
            project = os.path.join(root, "proj")
            write_file(project, "a.py")
            path = _make_dsh_session(root, project, "known")
            sessions_dir = os.path.dirname(os.path.dirname(os.path.dirname(path)))
            with mock.patch.object(session, "_dsh_home", lambda: sessions_dir):
                with self.assertRaises(session.SessionError) as raised:
                    scan.scan_session("dsh", "missing", root=project)
            self.assertIn("known", str(raised.exception))

    def test_missing_decoder_is_explicit(self):
        with TempDir() as root:
            folder = os.path.join(root, "sessions", "--p--", "session-x")
            os.makedirs(folder)
            with open(os.path.join(folder, "session.v4.jsonl.zstd"), "wb") as handle:
                handle.write(b"\x28\xb5\x2f\xfd")
            sessions_dir = os.path.join(root, "sessions")
            with mock.patch.object(session, "_dsh_home", lambda: sessions_dir):
                with mock.patch.object(
                    session,
                    "_decode_zstd",
                    side_effect=session.MissingDecoder("缺少解码器：安装 zstandard"),
                ):
                    with self.assertRaises(session.MissingDecoder) as raised:
                        session.load("dsh", "x")
            self.assertIn("zstandard", str(raised.exception))

    def test_report_shows_action_column(self):
        with TempDir() as root:
            project = os.path.join(root, "proj")
            write_file(project, "a.py")
            write_file(project, "b.py")
            path = _make_dsh_session(root, project)
            sessions_dir = os.path.dirname(os.path.dirname(os.path.dirname(path)))
            with mock.patch.object(session, "_dsh_home", lambda: sessions_dir):
                result = scan.scan_session("dsh", "abc", root=project)
            from steward import report

            text = report.render(result, full=True, session_scope=True)
            self.assertIn("动作", text)
            self.assertIn("读", text)


class _AbsentZstandard(object):
    """临时把 zstandard 模块变成"导入失败"，验证外部 zstd 回退。"""

    def __enter__(self):
        self._backup = sys.modules.get("zstandard", "_absent")
        sys.modules["zstandard"] = None
        return self

    def __exit__(self, *exc_info):
        if self._backup == "_absent":
            del sys.modules["zstandard"]
        else:
            sys.modules["zstandard"] = self._backup
        return False


class DecoderFallbackTest(unittest.TestCase):
    def test_env_override_wins(self):
        with mock.patch.dict(os.environ, {session._ZSTD_ENV: __file__}):
            self.assertEqual(session._zstd_candidates(), [__file__])

    def test_missing_override_yields_no_candidate(self):
        missing = os.path.join(os.sep, "nope", "zstd")
        with mock.patch.dict(os.environ, {session._ZSTD_ENV: missing}):
            self.assertEqual(session._zstd_candidates(), [])

    def test_fallback_uses_external_zstd(self):
        with _AbsentZstandard(), mock.patch.object(
            session, "_zstd_candidates", lambda: ["fake-zstd"]
        ), mock.patch.object(session, "_run_zstd", return_value=b"plain") as run:
            self.assertEqual(session._decode_zstd(b"zz"), b"plain")
            run.assert_called_once_with("fake-zstd", b"zz")

    def test_missing_decoder_names_env_var(self):
        with _AbsentZstandard(), mock.patch.object(session, "_zstd_candidates", lambda: []):
            with self.assertRaises(session.MissingDecoder) as raised:
                session._decode_zstd(b"zz")
        self.assertIn(session._ZSTD_ENV, str(raised.exception))

    def test_external_zstd_failure_is_explicit(self):
        class FakeProcess(object):
            returncode = 1

            def communicate(self, data, timeout=None):
                return b"", b"corrupt input"

            def kill(self):
                pass

        with mock.patch.object(session.subprocess, "Popen", lambda *a, **k: FakeProcess()):
            with self.assertRaises(session.MissingDecoder) as raised:
                session._run_zstd("zstd", b"zz")
        self.assertIn("corrupt input", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
