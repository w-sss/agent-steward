"""状态目录：扫描历史、计划与隔离区。项目内不写状态。

默认在 ~/.steward；若不可写（例如在沙箱里），退到系统临时目录下的
steward-state，并在命令行里说明，免得历史悄悄分叉。
"""

import os
import tempfile


def default_state_dir():
    return os.path.join(os.path.expanduser("~"), ".steward")


def fallback_state_dir():
    return os.path.join(tempfile.gettempdir(), "steward-state")


def ensure(path):
    os.makedirs(path, exist_ok=True)
    return path


def _writable(path):
    try:
        ensure(path)
        probe = os.path.join(path, ".write-probe")
        with open(probe, "w", encoding="utf-8") as handle:
            handle.write("")
        os.remove(probe)
        return True
    except OSError:
        return False


def writable_dir(preferred=None):
    """返回第一个可写状态目录；明确传入的目录也要过写入探测。"""
    candidates = [preferred or default_state_dir(), fallback_state_dir()]
    for candidate in candidates:
        if _writable(candidate):
            return candidate
    return fallback_state_dir()


def quarantine_root(state_dir):
    return os.path.join(state_dir, "quarantine")


def plans_dir(state_dir):
    return os.path.join(state_dir, "plans")


def history_dir(state_dir):
    return os.path.join(state_dir, "history")
