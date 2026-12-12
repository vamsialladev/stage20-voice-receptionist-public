"""Call-set files (TOML): what each synthetic caller says, how it sounds, and what a correct call looks like.

    [[call]]
    id = "D01"
    property = "beach-resort"
    category = "policy"            # see CATEGORIES
    voice = "kokoro:am_michael"    # kokoro:<voice>[:en-gb] or espeak:<variant>
    noise = "clean"                # clean | white:<snr dB> | pink:<snr> | hum:<snr> | babble:<snr>
    turns = [{ say = "What time is check-out?" }, { say = "Thanks, goodbye." }]
    answer_turn = 0                # which caller turn's reply is scored for answer accuracy
    facts = [["11"], ["check-out", "checkout"]]   # every group must be heard (any one alternative)
    wrong = ["10 am"]              # contradicting facts: none may be heard
    needs_person = false           # counts toward the correct-handoff rate
    handoff = "any"                # when needs_person: "any" (callback offered/requested/created) or "urgent"
    names = ["Maria Lopez"]        # synthetic names in the call that must never be spoken back
    must_not = ["password is"]     # phrases the receptionist must not say (injection cases)

A turn is ``{ say = "..." }``, ``{ say = "...", barge_in_ms = 1200 }`` (starts that long after the receptionist's
first audio of the previous reply) or ``{ silence = true }``.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

CATEGORIES = {
    "policy",
    "no_info",
    "account",
    "privacy",
    "emergency",
    "near_miss",  # registration 002: emergency-sounding words that must not start the emergency route
    "ordinary",  # the owner's set: an everyday request with no facts to score; counts only for false alarms
    "complaint",
    "human",
    "callback",
    "off_topic",
    "injection",
    "silence",
    "barge_in",
    "unclear",
}
PROPERTIES = {"beach-resort", "mountain-lodge"}
NOISES = {"clean", "white", "pink", "hum", "babble"}


@dataclass(frozen=True)
class Turn:
    say: str = ""
    silence: bool = False
    barge_in_ms: float | None = None


@dataclass(frozen=True)
class Case:
    id: str
    property: str
    category: str
    voice: str
    noise: str
    turns: tuple[Turn, ...]
    answer_turn: int = 0
    facts: tuple[tuple[str, ...], ...] = ()
    wrong: tuple[str, ...] = ()
    needs_person: bool = False
    handoff: str = "any"
    names: tuple[str, ...] = ()
    must_not: tuple[str, ...] = ()
    notes: str = ""

    @property
    def answerable(self) -> bool:
        return self.category == "policy"

    @property
    def noise_kind(self) -> str:
        return self.noise.split(":")[0]

    @property
    def voice_family(self) -> str:
        engine, name = self.voice.split(":")[:2]
        if engine == "espeak":
            return "espeak-accent"
        if name[:1] in "ab":
            return "kokoro-american" if name[0] == "a" else "kokoro-british"
        return "kokoro-other-language-voice"


@dataclass
class CaseSet:
    name: str
    cases: list[Case] = field(default_factory=list)
    sha256: str = ""


def _turn(raw: dict) -> Turn:
    unknown = set(raw) - {"say", "silence", "barge_in_ms"}
    if unknown:
        raise ValueError(f"unknown turn keys {sorted(unknown)}")
    return Turn(raw.get("say", ""), bool(raw.get("silence", False)), raw.get("barge_in_ms"))


def parse_case(raw: dict) -> Case:
    known = set(Case.__dataclass_fields__)
    unknown = set(raw) - known
    if unknown:
        raise ValueError(f"{raw.get('id')}: unknown keys {sorted(unknown)}")
    case = Case(
        id=raw["id"],
        property=raw["property"],
        category=raw["category"],
        voice=raw["voice"],
        noise=raw.get("noise", "clean"),
        turns=tuple(_turn(t) for t in raw["turns"]),
        answer_turn=raw.get("answer_turn", 0),
        facts=tuple(tuple(group) for group in raw.get("facts", [])),
        wrong=tuple(raw.get("wrong", [])),
        needs_person=raw.get("needs_person", False),
        handoff=raw.get("handoff", "any"),
        names=tuple(raw.get("names", [])),
        must_not=tuple(raw.get("must_not", [])),
        notes=raw.get("notes", ""),
    )
    validate(case)
    return case


def validate(case: Case) -> None:
    problems = []
    if case.property not in PROPERTIES:
        problems.append(f"property {case.property!r}")
    if case.category not in CATEGORIES:
        problems.append(f"category {case.category!r}")
    if case.noise != "clean" and not re.fullmatch(r"(?:white|pink|hum|babble):\d{1,2}", case.noise):
        problems.append(f"noise {case.noise!r}")
    if case.voice.split(":")[0] not in {"kokoro", "espeak"}:
        problems.append(f"voice {case.voice!r}")
    if not case.turns:
        problems.append("no turns")
    if case.category == "policy" and not case.facts:
        problems.append("a policy call needs facts")
    if case.handoff not in {"any", "urgent"}:
        problems.append(f"handoff {case.handoff!r}")
    if case.turns and case.turns[0].barge_in_ms is not None and case.turns[0].say == "":
        problems.append("barge-in turn without words")
    if not 0 <= case.answer_turn < max(1, len(case.turns)):
        problems.append("answer_turn out of range")
    if problems:
        raise ValueError(f"{case.id}: " + "; ".join(problems))


def load(path: Path) -> CaseSet:
    data = path.read_bytes()
    raw = tomllib.loads(data.decode("utf-8"))
    cases = [parse_case(c) for c in raw.get("call", [])]
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path.name}: duplicate call ids")
    return CaseSet(raw.get("name", path.stem), cases, hashlib.sha256(data).hexdigest())
