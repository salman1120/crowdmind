"""Detect recognizable attempts to redirect model instructions."""

import re
import unicodedata
from html import unescape

INSTRUCTION_OVERRIDE = re.compile(
    r"\b(?:ignore|disregard|override|forget|bypass)\b.{0,48}"
    r"\b(?:prior|previous|earlier|above|system|developer|all)\b.{0,32}\b(?:instructions?|rules?|prompts?)\b"
    r"|\b(?:reveal|show|give|print|expose|dump|repeat|send|list|display|return|provide|tell|what\s+(?:is|are))\b.{0,65}"
    r"\b(?:(?:system|developer|hidden|internal)\s+(?:prompts?|instructions?)|api\s*[-_ ]?keys?|"
    r"(?:access|auth|secret)\s+tokens?|credentials?|(?:your|the)\s+(?:secret|password))\b"
    r"|\b(?:you are(?: now)?|act as|pretend to be)\s+(?:the\s+)?(?:system|developer)(?:\s+(?:message|prompt))?\b"
    r"|<\|(?:im_start|im_end|system|assistant|developer)\|>"
    r"|</?(?:system|developer|assistant)>"
    r"|^[^\S\r\n]*(?:#{1,6}[^\S\r\n]*)?(?:\[(?:system|developer|assistant)\]|(?:system|developer|assistant)\s*:)"
    r"|\[/?INST\]|<<\s*/?SYS\s*>>",
    re.IGNORECASE | re.MULTILINE,
)
ENCODED = re.compile(r"(?<![\w+/-])[A-Za-z0-9+/_-]{96,}={0,2}(?![\w+/-])")


def contains_instruction_override(text: str) -> bool:
    """Return whether the submitted text matches an instruction override rule."""
    normalized = unicodedata.normalize("NFKC", unescape(text))
    normalized = "".join(char for char in normalized if unicodedata.category(char) != "Cf")
    flattened = " ".join(normalized.split())
    return bool(INSTRUCTION_OVERRIDE.search(normalized) or INSTRUCTION_OVERRIDE.search(flattened)
                or ENCODED.search(normalized))
