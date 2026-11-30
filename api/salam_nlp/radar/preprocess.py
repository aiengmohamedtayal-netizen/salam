"""
preprocess.py — Minimal Arabic text normalization for the Radar engine.

CRITICAL SAFETY RULE:
  Never strip Arabic negation particles: لا  لم  لن  مش  غير  بدون
  Negation fundamentally changes the meaning of a health claim.
  Only remove diacritical marks (tashkeel) and collapse whitespace.
"""
from __future__ import annotations

import re

# Unicode range for Arabic tashkeel (harakat) + tatweel
_TASHKEEL = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_MULTI_WS = re.compile(r"\s+")


def normalize_arabic_minimal(text: str) -> str:
    """
    Strip tashkeel and collapse whitespace.
    Does NOT remove stop words, negation, or any semantic tokens.
    """
    text = _TASHKEEL.sub("", text)
    text = _MULTI_WS.sub(" ", text).strip()
    return text
