"""
preprocess.py — Input normalization and scope/abstention checks for Arabic mental-health text assessment.

Preserves Arabic letter forms present in the trained TF-IDF vocabulary (أ/إ/آ, ة, ى)
while stripping diacritics (tashkeel) and tatweel, matching the bundle's trained token space.
"""
from __future__ import annotations

import re

_TASHKEEL_AND_TATWEEL_RE = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0640]")
_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
_CODE_OR_MARKUP_RE = re.compile(
    r"<[a-z][\s\S]*>|(\b(function|def|import|var|let|const|class|console\.log|SELECT|FROM|WHERE|INSERT|UPDATE|DELETE|curl|npm|git)\b)|(\{[\s\S]*\})",
    re.IGNORECASE,
)
_PURE_URL_RE = re.compile(r"^(https?://|www\.)\S+$", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")


def normalize_for_bundle(text: str) -> str:
    """Strip Arabic diacritics/tatweel and collapse whitespace without altering hamza/taa marbuta."""
    cleaned = _TASHKEEL_AND_TATWEEL_RE.sub("", text)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def is_out_of_scope_input(text: str) -> bool:
    """Return True for code snippets, markup, or bare URLs outside emotional reflection scope."""
    stripped = text.strip()
    if not stripped:
        return False
    return bool(_CODE_OR_MARKUP_RE.search(stripped) or _PURE_URL_RE.match(stripped))


def has_arabic_content(text: str) -> bool:
    """Return True when the text contains at least two Arabic script characters."""
    return len(_ARABIC_CHAR_RE.findall(text)) >= 2


def has_repetitive_characters(text: str) -> bool:
    """Return True if non-whitespace/punctuation text consists of fewer than 4 distinct characters."""
    alpha_chars = [ch.lower() for ch in text if ch.isalpha()]
    return len(alpha_chars) >= 10 and len(set(alpha_chars)) < 4
