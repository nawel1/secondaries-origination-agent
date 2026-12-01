"""Fund and manager name normalization."""

UNICODE_DASHES = str.maketrans({"‐": "-", "‑": "-", "–": "-", "—": "-"})


def fund_key(name: str) -> str:
    """Normalize a fund name for grouping across quarters."""
    return " ".join(name.translate(UNICODE_DASHES).lower().split())
