"""一键接入：把 steward 装成 DSH 插件和 Claude Code 钩子。

所有路径都由本机探测得出，不假设代码放在哪个目录；重装会覆盖自己写过的东西，
但不会动别人写进配置的其它项。
"""

import json
import os
import shutil
import sys

TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", "dsh")
SKILL_TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", "skill")
SKILL_NAME = "steward"

CORDIS_TEMPLATE = """- insert:
    - id: steward-autoregister
      name: '@local/steward-autoregister'
      config:
        projectDir: {project_dir}
        python: {python}
        windowSeconds: 7200
        debounceSeconds: 20
"""


def home_of(home=None):
    return home or os.path.expanduser("~")


def detect(home=None):
    """看这台机器上装了哪些 agent；只看目录在不在。"""
    base = home_of(home)
    return {
        "dsh": os.path.isdir(os.path.join(base, ".dsh")),
        "claude": os.path.isdir(os.path.join(base, ".claude")),
        "codex": os.path.isdir(os.path.join(base, ".codex")),
        "zcode": os.path.isdir(os.path.join(base, ".zcode")),
    }


def dsh_bundle_dir(home=None):
    return os.path.join(home_of(home), ".steward", "dsh-plugin")


def write_dsh_bundle(home=None, python=None, project_dir="", force=False, dry_run=False):
    """生成一份属于本机的 DSH 插件目录；返回 (目录, 状态)。"""
    dest = dsh_bundle_dir(home)
    python = python or sys.executable
    status = "written"
    if os.path.isdir(dest):
        if not force:
            return dest, "exists"
        status = "rewritten"
    if dry_run:
        return dest, "would-" + status

    if os.path.isdir(dest):
        shutil.rmtree(dest)
    shutil.copytree(TEMPLATE_DIR, dest)
    with open(os.path.join(dest, "cordis.patch.yml"), "w", encoding="utf-8") as handle:
        handle.write(
            CORDIS_TEMPLATE.format(
                project_dir=_yaml_quote(project_dir),
                python=_yaml_quote(python),
            )
        )
    return dest, status


def _yaml_quote(value):
    return "'%s'" % str(value).replace("'", "''")


def claude_hook_path(home=None):
    name = "steward-hook.cmd" if os.name == "nt" else "steward-hook.sh"
    return os.path.join(home_of(home), ".claude", name)


def hook_script(python=None):
    python = python or sys.executable
    if os.name == "nt":
        return (
            "@echo off\r\n"
            "rem steward: this file is generated; delete it to uninstall.\r\n"
            'set PYTHONIOENCODING=utf-8\r\n'
            '"%s" -X utf8 -m steward autoregister --quiet '
            '>> "%%USERPROFILE%%\\.steward\\hooks.log" 2>&1\r\n'
            "exit /b 0\r\n" % python
        )
    return (
        "#!/bin/sh\n"
        "# steward: generated; delete to uninstall.\n"
        'export PYTHONIOENCODING=utf-8\n'
        '"%s" -X utf8 -m steward autoregister --quiet '
        '>> "$HOME/.steward/hooks.log" 2>&1\n'
        "exit 0\n" % python
    )


def _read_settings(path):
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read().strip()
    return json.loads(text) if text else {}


def _same_hook(entry, command):
    for hook in entry.get("hooks") or []:
        if os.path.normcase(str(hook.get("command", ""))) == os.path.normcase(command):
            return True
    return False


def install_claude_hook(home=None, python=None, dry_run=False):
    """把 SessionEnd 钩子合并进 ~/.claude/settings.json；返回 (脚本路径, 状态)。"""
    base = home_of(home)
    claude_dir = os.path.join(base, ".claude")
    os.makedirs(claude_dir, exist_ok=True)
    script = claude_hook_path(base)
    settings_path = os.path.join(claude_dir, "settings.json")
    try:
        data = _read_settings(settings_path)
    except ValueError as error:
        raise ValueError("settings.json 不是合法 JSON（%s），先手工修好再跑 init" % error)

    hooks = data.setdefault("hooks", {})
    entries = hooks.setdefault("SessionEnd", [])
    if any(_same_hook(entry, script) for entry in entries):
        status = "exists"
    else:
        entries.append({"hooks": [{"type": "command", "command": script}]})
        status = "installed" if os.path.isfile(settings_path) else "created"

    if dry_run:
        return script, "would-" + status

    if not os.path.isfile(settings_path):
        _write_settings(settings_path, data)
    elif status != "exists":
        _backup(settings_path)
        _write_settings(settings_path, data)
    with open(script, "w", encoding="utf-8", newline="") as handle:
        handle.write(hook_script(python))
    if os.name != "nt":
        os.chmod(script, 0o755)
    return script, status


def _write_settings(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def _backup(path):
    stamp = __import__("time").strftime("%Y%m%d-%H%M%S")
    shutil.copy2(path, "%s.bak-steward-%s" % (path, stamp))


def remove_claude_hook(home=None):
    """只摘掉 init 加的那一项，其它设置原样保留。"""
    base = home_of(home)
    settings_path = os.path.join(base, ".claude", "settings.json")
    script = claude_hook_path(base)
    removed = False
    try:
        data = _read_settings(settings_path)
    except (OSError, ValueError):
        data = None
    if data:
        entries = (data.get("hooks") or {}).get("SessionEnd") or []
        kept = [entry for entry in entries if not _same_hook(entry, script)]
        if len(kept) != len(entries):
            if kept:
                data["hooks"]["SessionEnd"] = kept
            else:
                data["hooks"].pop("SessionEnd", None)
            if not data.get("hooks"):
                data.pop("hooks", None)
            _backup(settings_path)
            _write_settings(settings_path, data)
            removed = True
    if os.path.isfile(script):
        os.remove(script)
        removed = True
    return removed


def remove_dsh_bundle(home=None):
    dest = dsh_bundle_dir(home)
    if not os.path.isdir(dest):
        return None
    shutil.rmtree(dest)
    return dest


def skill_dirs(home=None):
    """skill 的安装位置：每个 agent 自己认的目录，不混放。"""
    base = home_of(home)
    return {
        "claude": os.path.join(base, ".claude", "skills", SKILL_NAME),
        "dsh": os.path.join(base, ".dsh", "skills", SKILL_NAME),
    }


def install_skill(home=None, agents=("claude", "dsh"), dry_run=False):
    """把 SKILL.md 拷到 agent 的 skills 目录；返回 [(目录, 状态)]。

    只写 SKILL_NAME 这一层目录，不碰 skills 目录里别的东西。
    """
    found = skill_dirs(home)
    results = []
    source = os.path.join(SKILL_TEMPLATE, "SKILL.md")
    for name in agents:
        dest = found[name]
        status = "written"
        if dry_run:
            results.append((dest, "would-written"))
            continue
        os.makedirs(dest, exist_ok=True)
        shutil.copy2(source, os.path.join(dest, "SKILL.md"))
        results.append((dest, status))
    return results


def remove_skill(home=None):
    """删掉 init 装的那两个 skill 目录；返回删掉的路径。"""
    removed = []
    for dest in skill_dirs(home).values():
        if os.path.isdir(dest):
            shutil.rmtree(dest)
            removed.append(dest)
    return removed
