"""Offline answerer: quote the passage sentence that best matches the question. No model, no cost.

Used as the "extractive" mode of the scripted model client, for the offline eval and the offline demo. It answers
in the same format the real model is asked for ("sentence [n]."), so the same checks and sentence splitting apply.
It is weaker than the model (no rephrasing, no follow-up context) and is reported as its own mode.
"""

from __future__ import annotations

import re
from collections import Counter

from voicedesk.answer import NO_ANSWER
from voicedesk.model import ModelRequest
from voicedesk.policy.retrieve import expand_query, tokenize

QUESTION = re.compile(r"<<<(.*?)>>>", re.S)
PASSAGE = re.compile(r"^\[(\d+)\] \(((?:[^()\n]|\([^()\n]*\))*)\) ", re.M)
# Words in every passage of a property say nothing about which sentence answers (dev D11: "Does the beach resort have
# a kids club?" matched a menu heading "Main Restaurant - Beach Resort").
PLACE_WORDS = frozenset(tokenize("beach resort mountain lodge hotel group"))
HEADING_WEIGHT = 0.5
HEADING = re.compile(r"^\s*#+\s.*$", re.M)
BULLET = re.compile(r"^\s*(?:[-*•]|\d+\.)\s+", re.M)
PIECE = re.compile(r"(?<=[.!?])\s+|\n+")
MIN_WORDS = 4
MAX_WORDS = 40


def passages_from(request: ModelRequest) -> tuple[str, list[tuple[int, str]]]:
    question, found = labelled_passages(request)
    return question, [(number, text) for number, _, text in found]


def labelled_passages(request: ModelRequest) -> tuple[str, list[tuple[int, str, str]]]:
    """(number, section heading, text) per passage; the heading is the label's last part ("... > Wi-Fi")."""
    user = request.messages[-1][1]
    match = QUESTION.search(user)
    question = match.group(1) if match else ""
    body = user.split("Passages:\n", 1)[-1]
    starts = list(PASSAGE.finditer(body))
    found = []
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(body)
        heading = m.group(2).rsplit(">", 1)[-1].strip()
        found.append((int(m.group(1)), heading, body[m.end() : end].strip()))
    return question, found


def sentences(text: str) -> list[str]:
    text = BULLET.sub("", HEADING.sub("", text)).replace("**", "").replace("__", "")
    out = []
    for piece in PIECE.split(text):
        piece = re.sub(r"\s+", " ", piece).strip(" -|:")
        if "|" in piece:  # a table row is not a sentence anyone can say (dev D23 spoke "Platinum | 40+ | …")
            continue
        if MIN_WORDS <= len(piece.split()) <= MAX_WORDS:
            out.append(piece)
    return out


def extractive_answer(request: ModelRequest) -> str:
    question, passages = labelled_passages(request)
    wanted = Counter(t for t in tokenize(expand_query(question)) if t not in PLACE_WORDS)
    if not wanted:
        return NO_ANSWER
    scored = []
    for number, heading, text in passages:
        topic = set(tokenize(heading)) - PLACE_WORDS
        for rank, sentence in enumerate(sentences(text)):
            have = set(tokenize(sentence))
            # Matched question words (half weight if only in the section heading), a small bonus for a number
            # (times, fees), then search rank and sentence order.
            score = (
                sum(1.0 if t in have else HEADING_WEIGHT if t in topic else 0.0 for t in wanted)
                + (0.5 if re.search(r"\d", sentence) else 0)
                - 0.1 * (number - 1)
                - 0.01 * rank
            )
            scored.append((score, -number, sentence, number))
    scored.sort(reverse=True)
    if not scored or scored[0][0] < 1.2:
        return NO_ANSWER
    best = scored[0]
    sentence = best[2].rstrip(".!?;,")
    return f"{sentence} [{best[3]}]."
