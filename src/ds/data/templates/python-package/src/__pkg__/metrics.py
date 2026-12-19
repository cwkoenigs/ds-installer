"""An example public function. Keep callers independent of internal storage."""


def fraction(part, total):
    """Return the share, or None when the denominator is zero."""
    return part / total if total else None
