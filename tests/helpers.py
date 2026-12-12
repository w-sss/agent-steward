"""测试辅助：临时目录树、改写 mtime、捕获 CLI 输出。"""

import contextlib
import io
import os
import shutil
import tempfile
import time


class TempDir:
    def __enter__(self):
        self.path = tempfile.mkdtemp(prefix="steward-test-")
        return self.path

    def __exit__(self, *exc_info):
        shutil.rmtree(self.path, ignore_errors=True)


def write_file(root, relpath, content=b"x", age_days=0.0, size=None):
    path = os.path.join(root, relpath.replace("/", os.sep))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if size is not None:
        content = b"x" * size
    with open(path, "wb") as handle:
        handle.write(content)
    if age_days:
        stamp = time.time() - age_days * 86400
        os.utime(path, (stamp, stamp))
    return path


def fake_home(root, agent_dir, files):
    """在 root 下造一个 agent 家目录并返回家目录路径。"""
    home = os.path.join(root, agent_dir)
    for relpath, kwargs in files.items():
        write_file(home, relpath, **kwargs)
    return home


@contextlib.contextmanager
def capture():
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        yield out, err
