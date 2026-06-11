"""Install the Claude Code hook that feeds the savings ledger."""

import json
import os
import shutil

HOOK_COMMAND = "compact-code hook"


def _hook_command():
    """Absolute path to the executable: hooks run in shells whose PATH may differ."""
    exe = shutil.which("compact-code")
    if exe:
        return f'"{exe.replace(os.sep, "/")}" hook'
    return HOOK_COMMAND


def settings_path(project=False):
    if project:
        return os.path.join(".claude", "settings.json")
    return os.path.join(os.path.expanduser("~"), ".claude", "settings.json")


def install(project=False):
    """Merge the PostToolUse/Read hook into Claude Code settings.

    Returns (path, installed) — installed is False if it was already there.
    """
    path = settings_path(project)
    settings = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            content = f.read().strip()
        if content:
            settings = json.loads(content)
    post = settings.setdefault("hooks", {}).setdefault("PostToolUse", [])
    for matcher in post:
        for hook in matcher.get("hooks", []):
            cmd = hook.get("command", "")
            if "compact-code" in cmd and cmd.endswith(" hook"):
                return path, False
    post.append({
        "matcher": "Read",
        "hooks": [{"type": "command", "command": _hook_command()}],
    })
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(settings, f, indent=2)
    return path, True
