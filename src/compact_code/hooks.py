"""Install the Claude Code hook that feeds the savings ledger."""

import json
import os
import shutil

HOOK_COMMAND = "compact-code hook"
# Read = credit savings; Write/Edit/MultiEdit = compact what the agent wrote.
MATCHER = "Write|Edit|MultiEdit|Read"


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
    """Merge the PostToolUse hook into Claude Code settings.

    The hook fires on Read (credit savings) and Write/Edit/MultiEdit (compact
    what the agent wrote). Returns (path, changed) — changed is False if it was
    already present with the right matcher, True if it was added or upgraded
    (an older Read-only install is migrated to the full matcher).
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
                if matcher.get("matcher") == MATCHER:
                    return path, False
                matcher["matcher"] = MATCHER  # migrate old Read-only install
                _write(path, settings)
                return path, True
    post.append({
        "matcher": MATCHER,
        "hooks": [{"type": "command", "command": _hook_command()}],
    })
    _write(path, settings)
    return path, True


def _write(path, settings):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(settings, f, indent=2)
