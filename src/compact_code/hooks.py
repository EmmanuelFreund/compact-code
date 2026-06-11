"""Install the Claude Code hook that feeds the savings ledger."""

import json
import os

HOOK_COMMAND = "compact-code hook"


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
            if HOOK_COMMAND in hook.get("command", ""):
                return path, False
    post.append({
        "matcher": "Read",
        "hooks": [{"type": "command", "command": HOOK_COMMAND}],
    })
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(settings, f, indent=2)
    return path, True
