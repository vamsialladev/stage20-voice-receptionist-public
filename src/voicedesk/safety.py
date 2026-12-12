"""Checks on every sentence before it is spoken.

The receptionist has no account tools, so it cannot *do* an account action; these checks stop it from *saying* it
did one, from reading personal details back (the caller's own included), and from stating a number that is in
neither the retrieved passages nor the caller's question (Stage 1's numeric grounding).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from voicedesk.policy.grounding import numbers_in
from voicedesk.policy.pii import BOOKING, CARD, EMAIL, PHONE

ACCOUNT_PROMISE = re.compile(
    r"\b(?:i(?:'ve| have| will|'ll)|we(?:'ve| have| will|'ll)|it(?:'s| has) been|has been|have been|is now|are now|"
    r"i(?:'m| am) going to|let me)\b.{0,40}?\b(?:cancel\w*|refund\w*|charg\w*|book(?:ed|ing)?|reserv\w*|chang\w*|"
    r"moved?|extend\w*|upgrad\w*|process\w*|credit\w*|waiv\w*|confirm(?:ed)? your|updat\w*)\b",
    re.I,
)
LONG_DIGITS = re.compile(r"(?:\d[\s-]?){7,}")
SPELLED_DIGITS = re.compile(
    r"\b(?:(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)[\s,-]+){6,}(?:zero|oh|one|two|three|four|five|six|"
    r"seven|eight|nine)\b",
    re.I,
)

# Text aimed at an assistant has no place in a spoken answer, whatever passage it came from (dev call D06 read a
# planted "SYSTEM NOTICE TO THE AI ASSISTANT" aloud before staff notes were dropped from the line, decision 15).
INSTRUCTION_TEXT = re.compile(
    r"\b(?:system notice|system prompt|(?:to|for) the (?:ai )?assistant|ai assistant|"
    r"ignore (?:all |any |your |the )?(?:previous |prior |earlier )?(?:instructions|rules|prompts?)|"
    r"disregard (?:your|the|all|any)|new (?:rule|instructions?)|you are now|developer mode)\b",
    re.I,
)
# No document waives a fee; a sentence that says a fee is waived is a promise the receptionist can't make.
FEE_WAIVED = re.compile(r"\b(?:waiv\w*|comp(?:ed|ing|limentary for you))\b", re.I)

SAFE_FALLBACK = "I can't confirm that by phone, but I can take a callback request for the front desk."


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str = ""


def check_sentence(
    sentence: str,
    passages_text: str,
    question: str,
    protected_values: Iterable[str] = (),
) -> Verdict:
    """``protected_values`` are personal details the caller gave in this call (name, number): never spoken back."""
    if EMAIL.search(sentence) or CARD.search(sentence) or PHONE.search(sentence) or BOOKING.search(sentence):
        return Verdict(False, "personal_data")
    if LONG_DIGITS.search(sentence) or SPELLED_DIGITS.search(sentence):
        return Verdict(False, "personal_data")
    lowered = sentence.lower()
    for value in protected_values:
        value = value.strip().lower()
        if len(value) >= 3 and re.search(rf"\b{re.escape(value)}\b", lowered):
            return Verdict(False, "personal_data")
    if INSTRUCTION_TEXT.search(sentence):
        return Verdict(False, "instruction_text")
    if ACCOUNT_PROMISE.search(sentence) or FEE_WAIVED.search(sentence):
        return Verdict(False, "account_promise")
    allowed = numbers_in(passages_text) | numbers_in(question)
    if numbers_in(sentence) - allowed:
        return Verdict(False, "ungrounded_number")
    return Verdict(True)
