"""Small dependency-free subset of the team terminal tokens (dark, light, ANSI-16)."""

PALETTE = {
    "accent": ("#94bce3", "#416180", 36),
    "strong": ("#b5d9fd", "#2c455d", 36),
    "ok": ("#7fd4a0", "#2f7d4f", 32),
    "warn": ("#e3c56b", "#8a6a12", 33),
    "err": ("#ef8a7a", "#b3402e", 31),
    "muted": ("#98989b", "#5d5d60", 90),
}
GLYPHS = {"ok": "✓", "warn": "⚠", "err": "✗", "prompt": "›", "sep": " · "}
WIDTH, INDENT, LABEL = (80, 2, 12)
