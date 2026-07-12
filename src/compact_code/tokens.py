"""Token counting.

Default: tiktoken (o200k_base) if available, chars/4 heuristic otherwise — fast,
offline, good enough for the live ledger. It is a *proxy*: validated against
Claude's real tokenizer it tracks the reduction % at ~0.90x and under-counts
absolute tokens (~0.65x) on code (see VALIDATION_TOKENIZER.md).

Exact: `count_claude()` calls Claude's `count_tokens` endpoint (needs the
`anthropic` package + ANTHROPIC_API_KEY). Use it for publishable / billing-grade
numbers, not in hot paths — it is a network call."""

_encoder = None
_exact = None
_claude_client = None
DEFAULT_MODEL = "claude-opus-4-8"


def _setup():
    global _encoder, _exact
    if _exact is not None:
        return
    try:
        import tiktoken

        _encoder = tiktoken.get_encoding("o200k_base")
        _exact = True
    except Exception:
        _exact = False


def count(text):
    _setup()
    if _exact:
        return len(_encoder.encode(text))
    return len(text) // 4


def is_exact():
    _setup()
    return _exact


def count_claude(text, model=DEFAULT_MODEL):
    """Exact token count from Claude's count_tokens endpoint.

    Raises RuntimeError with a clear message if the `anthropic` package or an
    API key is missing. Returns 0 for empty text (the API rejects empty input).
    """
    global _claude_client
    if not text:
        return 0
    if _claude_client is None:
        try:
            import anthropic
        except ImportError as e:
            raise RuntimeError(
                "exact counts need the 'anthropic' package: pip install "
                "compact-code[exact-claude]"
            ) from e
        try:
            _claude_client = anthropic.Anthropic()
        except Exception as e:
            raise RuntimeError(f"could not create Anthropic client: {e}") from e
    resp = _claude_client.messages.count_tokens(
        model=model, messages=[{"role": "user", "content": text}]
    )
    return resp.input_tokens
