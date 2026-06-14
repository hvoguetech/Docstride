"""Token counting for the context budget (context supply chain, Phase 1).

The retrieval budget is a *token* ceiling — what the model actually consumes — so we
count with tiktoken's cl100k_base encoding rather than guessing from characters.

tiktoken downloads its encoding file on first use; the Docker image warms that cache at
build time (TIKTOKEN_CACHE_DIR). If the encoding can't be loaded for any reason (offline,
cache miss), we fall back to a chars/4 heuristic so assembly never hard-fails — counts are
then approximate but the contract still holds.
"""

import logging

logger = logging.getLogger(__name__)

_ENCODER = None
_TRIED = False
_AVG_CHARS_PER_TOKEN = 4  # English-prose heuristic for the fallback path


def _get_encoder():
    """Lazily load and cache the tiktoken encoder; return None if unavailable."""
    global _ENCODER, _TRIED
    if _TRIED:
        return _ENCODER
    _TRIED = True
    try:
        import tiktoken
        _ENCODER = tiktoken.get_encoding("cl100k_base")
    except Exception as e:  # network/cache/import failure -> heuristic fallback
        logger.warning("tiktoken unavailable, using chars/4 token heuristic: %s", e)
        _ENCODER = None
    return _ENCODER


def count_tokens(text: str) -> int:
    """Return the token count for text (exact via tiktoken, else approximate)."""
    if not text:
        return 0
    enc = _get_encoder()
    if enc is not None:
        try:
            return len(enc.encode(text))
        except Exception:
            pass
    return max(1, len(text) // _AVG_CHARS_PER_TOKEN)


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    """Return the longest prefix of text that fits within max_tokens."""
    if max_tokens <= 0 or not text:
        return ""
    enc = _get_encoder()
    if enc is not None:
        try:
            toks = enc.encode(text)
            if len(toks) <= max_tokens:
                return text
            return enc.decode(toks[:max_tokens])
        except Exception:
            pass
    approx_chars = max_tokens * _AVG_CHARS_PER_TOKEN
    return text[:approx_chars]


def is_exact() -> bool:
    """True when real tokenization is in use (not the heuristic)."""
    return _get_encoder() is not None
