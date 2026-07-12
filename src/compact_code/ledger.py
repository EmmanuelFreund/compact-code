"""Cumulative savings ledger: records real agent reads of compacted files."""

import json
import os

MANIFEST = ".compact-code.json"


def find_manifest(start_dir):
    """Walk up from start_dir looking for a manifest. Returns its path or None."""
    current = os.path.abspath(start_dir)
    while True:
        candidate = os.path.join(current, MANIFEST)
        if os.path.isfile(candidate):
            return candidate
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent


def record_compaction(file_path, before, after):
    """Refresh a file's before/after token counts in its project manifest.

    Used by the compact-on-write hook so later reads get credited. Returns
    True if a manifest was found and updated, False otherwise (the file is not
    inside a compact-code project).
    """
    file_path = os.path.abspath(file_path)
    manifest_path = find_manifest(os.path.dirname(file_path))
    if manifest_path is None:
        return False
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    root = os.path.dirname(manifest_path)
    key = os.path.relpath(file_path, root).replace("\\", "/")
    manifest.setdefault("files", {})[key] = {"before": before, "after": after}
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=1)
    return True


def record_read(file_path, limit=None):
    """Credit the savings of one agent read of file_path, if it was compacted.

    Returns the tokens credited (0 if the file is not in any manifest).
    """
    file_path = os.path.abspath(file_path)
    manifest_path = find_manifest(os.path.dirname(file_path))
    if manifest_path is None:
        return 0
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    root = os.path.dirname(manifest_path)
    key = os.path.relpath(file_path, root).replace("\\", "/")
    entry = manifest.get("files", {}).get(key)
    if entry is None:
        return 0
    saved = entry["before"] - entry["after"]
    if limit is not None:
        try:
            with open(file_path, encoding="utf-8", errors="replace") as f:
                total_lines = sum(1 for _ in f)
            if total_lines > 0:
                saved = saved * min(1.0, limit / total_lines)
        except OSError:
            pass
    ledger = manifest.setdefault("ledger", {"reads": 0, "tokens_saved": 0})
    ledger["reads"] += 1
    ledger["tokens_saved"] = round(ledger["tokens_saved"] + saved, 1)
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=1)
    return saved
