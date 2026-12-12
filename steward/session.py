"""会话适配器：把各 agent 的原生会话记录翻译成"这次会话碰过哪些路径"。

只读，不改写；解不开的格式明确报错，绝不返回空清单冒充"没碰过"。
"""

import glob
import json
import os
import shutil
import subprocess
import time

READ = "读"
WRITE = "写"

_DSH_TOOL_ACTIONS = {"read": READ, "write": WRITE, "edit": WRITE, "apply_patch": WRITE}
_CLAUDE_TOOL_ACTIONS = {
    "read": READ,
    "write": WRITE,
    "edit": WRITE,
    "multiedit": WRITE,
    "notebookedit": WRITE,
}


class SessionError(Exception):
    """会话不可用：未知 id、格式不能解析、缺解码器。"""


class MissingDecoder(SessionError):
    pass


_ZSTD_ENV = "STEWARD_ZSTD"


def _zstd_candidates():
    """找本机的 zstd 可执行文件；环境变量优先，其次 PATH，最后是常见安装位置。"""
    override = os.environ.get(_ZSTD_ENV)
    if override:
        return [override] if os.path.isfile(override) else []
    for name in ("zstd", "zstd.exe"):
        found = shutil.which(name)
        if found:
            return [found]
    if os.name != "nt":
        for path in ("/usr/bin/zstd", "/usr/local/bin/zstd"):
            if os.path.isfile(path):
                return [path]
        return []
    home = os.path.expanduser("~")
    patterns = [
        os.path.join(home, "Documents", "Codex", "toolchains", "*", "ucrt64", "bin", "zstd.exe"),
        os.path.join(home, "Documents", "Codex", "toolchains", "*", "mingw64", "bin", "zstd.exe"),
        r"C:\msys64\ucrt64\bin\zstd.exe",
        r"C:\msys64\mingw64\bin\zstd.exe",
        r"C:\Program Files\Git\usr\bin\zstd.exe",
        r"C:\Program Files (x86)\Git\usr\bin\zstd.exe",
    ]
    found = []
    for pattern in patterns:
        for path in sorted(glob.glob(pattern)):
            if os.path.isfile(path):
                found.append(path)
    return found


def _run_zstd(exe, raw):
    """用外部 zstd 解压 stdin：-d -c 把结果写 stdout，不落临时文件。"""
    process = subprocess.Popen(
        [exe, "-d", "-q", "-c"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    try:
        output, error = process.communicate(raw, timeout=120)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise MissingDecoder("外部 zstd 解压超时：%s" % exe)
    if process.returncode != 0:
        raise MissingDecoder(
            "外部 zstd 解压失败（%s）：%s" % (exe, error.decode("utf-8", "replace").strip()[:200])
        )
    return output


def _decode_zstd(raw):
    try:
        import zstandard  # 可选依赖
    except ImportError:
        candidates = _zstd_candidates()
        if not candidates:
            raise MissingDecoder(
                "缺少解码器：会话是 zstd 压缩的。两种解决方式："
                "python -m pip install zstandard，"
                "或用环境变量 %s 指向本机 zstd 可执行文件" % _ZSTD_ENV
            )
        last_error = None
        for exe in candidates:
            try:
                return _run_zstd(exe, raw)
            except MissingDecoder as error:
                last_error = error
        raise last_error
    import io

    reader = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(raw))
    return reader.read()


def _read_text(path):
    with open(path, "rb") as handle:
        raw = handle.read()
    lowered = path.lower()
    if lowered.endswith(".zstd") or lowered.endswith(".zst"):
        raw = _decode_zstd(raw)
    return raw.decode("utf-8", errors="replace")


def _iter_json_lines(text):
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            yield json.loads(line)
        except ValueError:
            continue


def _payload_path(arguments):
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return None
    if not isinstance(arguments, dict):
        return None
    for key in ("file_path", "notebook_path", "path"):
        value = arguments.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _dsh_touched(text):
    touched = {}
    for record in _iter_json_lines(text):
        if record.get("type") != "tool/call":
            continue
        data = record.get("data") or {}
        action = _DSH_TOOL_ACTIONS.get(str(data.get("name", "")).lower())
        if action is None:
            continue
        path = _payload_path(data.get("arguments"))
        if path:
            touched[os.path.normpath(path)] = action
    return touched


def _claude_touched(text):
    touched = {}
    for record in _iter_json_lines(text):
        message = record.get("message") or {}
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            action = _CLAUDE_TOOL_ACTIONS.get(str(block.get("name", "")).lower())
            if action is None:
                continue
            path = _payload_path(block.get("input"))
            if path:
                touched[os.path.normpath(path)] = action
    return touched


def _dsh_home():
    return os.path.join(os.path.expanduser("~"), ".dsh", "sessions")


def _claude_home():
    return os.path.join(os.path.expanduser("~"), ".claude", "projects")


def _dsh_files():
    """返回 [(session_id, path)]，按 id 排序。"""
    found = []
    for entry in glob.glob(os.path.join(_dsh_home(), "*", "*")):
        if not os.path.isdir(entry):
            continue
        sid = os.path.basename(entry)
        if sid.startswith("session-"):
            sid = sid[len("session-"):]
        files = sorted(glob.glob(os.path.join(entry, "session*.jsonl*")))
        files = [f for f in files if f.lower().endswith((".jsonl", ".zstd", ".zst"))]
        if files:
            found.append((sid, files[-1]))
    return sorted(found)


def _claude_files():
    found = []
    for path in glob.glob(os.path.join(_claude_home(), "*", "*.jsonl")):
        found.append((os.path.splitext(os.path.basename(path))[0], path))
    return sorted(found)


def list_sessions(agent):
    """列出某个 agent 的会话 id。"""
    if agent == "dsh":
        return [sid for sid, _ in _dsh_files()]
    if agent == "claude":
        return [sid for sid, _ in _claude_files()]
    raise SessionError("暂不支持按会话扫描该 agent：%s" % agent)


def recent(agent, window_seconds=3600, now=None):
    """列出 window 秒内改动过的会话，最新的在前；只 stat，不解析内容。"""
    if agent == "dsh":
        files = _dsh_files()
    elif agent == "claude":
        files = _claude_files()
    else:
        raise SessionError("暂不支持按会话扫描该 agent：%s" % agent)
    cutoff = (now or time.time()) - window_seconds
    found = []
    for session_id, path in files:
        try:
            stamp = os.path.getmtime(path)
        except OSError:
            continue
        if stamp >= cutoff:
            found.append({"id": session_id, "path": path, "mtime": stamp})
    found.sort(key=lambda item: item["mtime"], reverse=True)
    return found


def load(agent, session_id):
    """返回 {'id', 'path', 'cwd', 'touched': {path: action}}。"""
    if agent == "dsh":
        files = dict(_dsh_files())
        path = files.get(session_id)
        parser = _dsh_touched
    elif agent == "claude":
        files = dict(_claude_files())
        path = files.get(session_id)
        parser = _claude_touched
    else:
        raise SessionError("暂不支持按会话扫描该 agent：%s" % agent)

    if path is None:
        available = ", ".join(list_sessions(agent)[:5]) or "（无）"
        raise SessionError("没有这个会话：%s（可用：%s）" % (session_id, available))

    text = _read_text(path)
    cwd = None
    for record in _iter_json_lines(text):
        if record.get("type") == "session" and record.get("cwd"):
            cwd = record["cwd"]
            break
    return {"id": session_id, "path": path, "cwd": cwd, "touched": parser(text)}
