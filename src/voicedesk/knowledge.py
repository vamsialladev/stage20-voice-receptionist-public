"""Stage 1's keyword search over the synthetic hotel documents, as the voice receptionist uses it."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from rank_bm25 import BM25Okapi

from voicedesk.policy import ingest
from voicedesk.policy.config import INDEX_DIR, SHARED
from voicedesk.policy.ingest import contextual_text
from voicedesk.policy.retrieve import Retriever, expand_query, tokenize

PROPERTIES = {"beach-resort": "Beach Resort", "mountain-lodge": "Mountain Lodge"}

# The check before quoting (decision 21): the best of the top passages must contain at least a third of the
# question's content words. Tuned on the dev calls and the retired emergency-002 calls only: every clearly heard dev
# question covers a third or more; the off-topic and emergency questions that were quoted at score 0.12 to 0.20.
SUPPORT_PASSAGES = 3
MIN_SUPPORT_DENOMINATOR = 3  # found * 3 >= asked
UNINFORMATIVE = frozenset(
    tokenize(
        "beach resort mountain lodge hotel group there have has get got tell know want like need please could would "
        "should will tonight today tomorrow now right just really also time anyone someone thing okay ok hi hello yes "
        "no thank thanks bye wait actually"
    )
)

# Documents written for staff, not guests, are never read to a caller (decision 15). Stage 1 keeps them for its staff
# assistant. Over a public line they leaked staff names, a room number and a planted instruction (dev call D06).
STAFF_ONLY_SOURCES = frozenset({"mountain-lodge/front_desk_notes.txt"})


def is_public(chunk: dict) -> bool:
    return chunk["source"] not in STAFF_ONLY_SOURCES and not chunk["source"].endswith("_notes.txt")


@dataclass(frozen=True)
class Passage:
    id: str
    text: str
    property: str
    title: str
    section: str

    def label(self) -> str:
        where = "brand-wide" if self.property == SHARED else PROPERTIES.get(self.property, self.property)
        return f"{self.title} ({where}) > {self.section}"

    def spoken_source(self) -> str:
        """How the source is said on the phone: 'the Beach Resort policies', 'the brand-wide loyalty program'."""
        title = self.title
        if self.property == SHARED and "brand" not in title.lower():
            return f"the brand-wide {title[:1].lower() + title[1:]}"
        if self.property in PROPERTIES and PROPERTIES[self.property].lower() not in title.lower():
            return f"the {PROPERTIES[self.property]} {title[:1].lower() + title[1:]}"
        return f"the {title}"


def ensure_index() -> None:
    if not ingest.index_is_current(False):
        ingest.build_index(use_embeddings=False)


def public_only(retriever: Retriever) -> Retriever:
    """Drop staff-only chunks and rebuild the keyword index over what is left (embeddings are not used here)."""
    retriever.chunks = [c for c in retriever.chunks if is_public(c)]
    retriever.bm25 = BM25Okapi([tokenize(contextual_text(c)) for c in retriever.chunks])
    return retriever


@lru_cache(maxsize=1)
def _retriever() -> Retriever:
    ensure_index()
    return public_only(Retriever(use_embeddings=False))


class Knowledge:
    def __init__(self, retriever: Retriever | None = None) -> None:
        self._retriever = retriever

    @property
    def retriever(self) -> Retriever:
        if self._retriever is None:
            self._retriever = _retriever()
        return self._retriever

    def keyword_matches(self, question: str, prop: str) -> int:
        return int(self.retriever.signals(question, prop)["keyword_matches"])

    def search(self, question: str, prop: str) -> list[Passage]:
        return [_passage(chunk) for chunk in self.retriever.search(question, prop)]

    @staticmethod
    def support(question: str, passages: list[Passage]) -> tuple[int, int]:
        """How much of the question the best passage covers: (content words found, content words asked).

        The check before quoting (decision 21). Place names and everyday phone words say nothing about which passage
        answers, so they don't count. A keyword match on one word ("night" in "who won the game last night") let the
        offline answerer quote "$35 per night plus tax" to an off-topic caller (emergency-002, O01)."""
        wanted = [t for t in dict.fromkeys(tokenize(expand_query(question))) if t not in UNINFORMATIVE]
        best = 0
        for p in passages[:SUPPORT_PASSAGES]:
            have = set(tokenize(f"{p.text} {p.title} {p.section}"))
            best = max(best, sum(1 for t in wanted if t in have))
        return best, len(wanted)

    def weak_match(self, question: str, passages: list[Passage]) -> bool:
        found, asked = self.support(question, passages)
        return found == 0 or found * MIN_SUPPORT_DENOMINATOR < asked

    def all_passages(self) -> list[Passage]:
        """Every indexed passage (used to pre-synthesize the spoken source lines)."""
        return [_passage(chunk) for chunk in self.retriever.chunks]


def _passage(chunk: dict) -> Passage:
    return Passage(
        id=chunk["id"],
        text=chunk["text"],
        property=chunk["property"],
        title=chunk.get("title") or chunk["source"],
        section=chunk["section"],
    )


def index_dir() -> str:
    return str(INDEX_DIR)
