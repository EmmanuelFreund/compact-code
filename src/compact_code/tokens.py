"""Token counting: tiktoken (o200k_base) if available, chars/4 heuristic otherwise."""

_encoder = None
_exact = None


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
