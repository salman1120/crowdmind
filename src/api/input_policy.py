"""Narrow guardrail for recognizable attempts to redirect model instructions."""

import re
import unicodedata
from html import unescape

INSTRUCTION_OVERRIDE = re.compile(
    r"\b(?:ignore|disregard|override|forget|bypass)\b.{0,48}"
    r"\b(?:prior|previous|earlier|above|system|developer|all)\b.{0,32}\b(?:instructions?|rules?|prompts?)\b"
    r"|\b(?:reveal|print|expose|dump|repeat)\b.{0,48}\b(?:system|developer)\s+prompts?\b"
    r"|<\|(?:im_start|im_end|system|assistant|developer)\|>",
    re.IGNORECASE,
)


def contains_instruction_override(text: str) -> bool:
    normalized = unicodedata.normalize("NFKC", unescape(text))
    normalized = "".join(char for char in normalized if unicodedata.category(char) != "Cf")
    return bool(INSTRUCTION_OVERRIDE.search(" ".join(normalized.split())))
