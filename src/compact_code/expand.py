"""Deterministic readable view of compacted code: 4-space indentation and
blank lines between definitions. Instant, no LLM."""

import io
import tokenize


def _protected_lines(source):
    protected = set()
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.STRING and tok.end[0] > tok.start[0]:
            protected.update(range(tok.start[0] + 1, tok.end[0] + 1))
    return protected


def expand_source(source):
    """Return a human-readable view of *source* (does not modify logic)."""
    protected = _protected_lines(source)
    out = []
    prev_stripped = ""  # last non-blank source line emitted
    for lineno, line in enumerate(source.split("\n"), 1):
        if lineno in protected:
            out.append(line)
            continue
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if stripped.startswith(("def ", "async def ", "class ", "@")) and out:
            # blank line before a definition (two before a top-level one), but
            # never between a decorator and the def/class it decorates.
            if not prev_stripped.startswith("@"):
                out.extend([""] * (2 if indent == 0 else 1))
        out.append("    " * indent + stripped)
        if stripped:
            prev_stripped = stripped
    text = "\n".join(out)
    while "\n\n\n\n" in text:
        text = text.replace("\n\n\n\n", "\n\n\n")
    return text if text.endswith("\n") else text + "\n"
