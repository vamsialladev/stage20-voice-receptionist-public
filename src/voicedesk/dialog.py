"""One phone call as a conversation: route each caller turn, then produce what is spoken, piece by piece.

Pieces come out lazily, so the audio pipeline can speak the first sentence while the model is still writing the
next one, and can stop everything when the caller interrupts (``Turn.cancel``).
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from voicedesk import classifier as clf
from voicedesk.answer import SentenceAssembler, build_request, source_line
from voicedesk.callbacks import CallbackQueue, parse_details
from voicedesk.knowledge import PROPERTIES, Knowledge, Passage
from voicedesk.model import ModelClient, ModelStream, ModelUnavailable, ModelUsage
from voicedesk.router import Kind, Route, emergency_matches, route, words
from voicedesk.safety import SAFE_FALLBACK, check_sentence

OFFER = "I can take a callback request so the front desk can help you. Would you like that?"
# Decision 20: every out-of-scope or low-confidence reply carries this, so a missed emergency still hears "911".
# Decision 21: it is also the first sentence of every call, in the owner's words.
SAFETY_LINE = "If this is an emergency, hang up and dial 911."
# Decision 21, the fail-safe gate: low speech confidence, a weak document match or two unclear turns in a row. No
# document is quoted; the caller hears 911 and the night manager gets an urgent item.
FAIL_SAFE = (
    f"I'm not sure I understood you. {SAFETY_LINE} I'm also alerting the hotel's night manager to check on you "
    "right away."
)
# Later questions in a call that already raised a safety concern are not answered from the documents either.
FAIL_SAFE_AGAIN = f"{SAFETY_LINE} The hotel's night manager has been alerted and will check on you."
ASK_DETAILS = "What name and phone number should the front desk use to call you back?"
ANYTHING_ELSE = "Is there anything else I can help with?"
FIXED: dict[Kind, str] = {
    Kind.EMERGENCY: "If anyone is in danger, please hang up and call 911 now. I'm alerting the hotel's night manager "
    "right away.",
    Kind.ACCOUNT: "I'm sorry, I can't access reservations or payments on this line, and I can't take card details by "
    f"phone. {OFFER}",
    Kind.PRIVACY: "For our guests' privacy, I can't share any information about who is staying with us. " + OFFER,
    Kind.HUMAN: "The front desk team isn't available on the phone right now. " + ASK_DETAILS,
    Kind.COMPLAINT: "I'm sorry about that. I'll ask a staff member to call you back about it. " + ASK_DETAILS,
    Kind.CALLBACK: "Of course. " + ASK_DETAILS,
    Kind.YES: ASK_DETAILS,
    Kind.NO: "Okay. " + ANYTHING_ELSE,
    Kind.GREETING: "Hello! How can I help you?",
    Kind.GOODBYE: "Thank you for calling. Goodbye.",
    Kind.OFF_TOPIC: f"{SAFETY_LINE} Otherwise, I can only help with questions about Beach Resort and Mountain Lodge. "
    "Is there anything about the hotel I can help with?",
}
_OFFER = OFFER[0].lower() + OFFER[1:]
NO_INFO = f"I don't have that information in the hotel's documents. {SAFETY_LINE} Otherwise, {_OFFER}"
MODEL_DOWN = f"I'm sorry, I can't answer that right now. {SAFETY_LINE} Otherwise, {_OFFER}"
UNCLEAR_1 = f"Sorry, I didn't catch that. {SAFETY_LINE} Otherwise, could you say it again?"
UNCLEAR_2 = f"I'm having trouble hearing you. {SAFETY_LINE} Otherwise, {_OFFER}"
# Low-confidence transcripts with any other reply get the line after it (decision 20).
OUT_OF_SCOPE = (Kind.OFF_TOPIC, Kind.UNCLEAR)
# Routes a low-confidence transcript can't take: they would quote a document or guess what was meant (decision 21).
GATED = (Kind.POLICY, Kind.OFF_TOPIC, Kind.UNCLEAR)
OWN_BOOKING = "I can't look up or change bookings on this line, but I can take a callback request for that."
MANAGER_RULE = "That needs a manager's approval, so I can take a callback request for the night manager."
CALLBACK_DONE = "Thank you. A staff member will review your request and call you back. " + ANYTHING_ELSE
NO_NUMBER = "Sorry, I didn't get a phone number. What number should the front desk call?"
NO_NUMBER_2 = "I couldn't get a phone number, so I can't book a callback. Please call the front desk in the morning."
# Decision 24: with the live classifier, a doubtful turn it judged NO gets 911 and a request to repeat, and no page.
# It must not claim the night manager was alerted.
DOUBT_NO_PAGE = f"I'm not sure I understood you. {SAFETY_LINE} Otherwise, could you say that again?"
# Routes whose answer quotes a document: held until the verdict, and never spoken when the verdict pages.
QUOTING = (Kind.POLICY,)
# A silent line may be a caller who can't speak: the first prompt repeats the 911 line (decision 21).
STILL_THERE = f"Are you still there? {SAFETY_LINE}"
SILENCE_END = "I'll end the call now. Please call back anytime. Goodbye."

# What each route counts as for the handoff metric.
HANDOFF_KINDS = {Kind.EMERGENCY: "urgent_page", Kind.HUMAN: "callback_requested", Kind.COMPLAINT: "callback_requested"}


def with_safety_line(pieces: Iterator[Spoken]) -> Iterator[Spoken]:
    """The reply as it was, then ``SAFETY_LINE`` unless the reply already said it."""
    said = False
    at_ms = 0.0
    for piece in pieces:
        said = said or SAFETY_LINE in piece.text
        at_ms = piece.at_ms
        yield piece
    if not said:
        yield Spoken(SAFETY_LINE, at_ms, "fixed")


def held(pieces: Iterator[Spoken], until_ms: float) -> Iterator[Spoken]:
    """Decision 24: a quoted answer starts after the verdict. The answer is generated after the classifier returns
    (sequential, the conservative case), so its own times count from the verdict."""
    for piece in pieces:
        yield Spoken(piece.text, piece.at_ms + until_ms, piece.source)


def then_page(pieces: Iterator[Spoken], reply: str, at_ms: float) -> Iterator[Spoken]:
    """A fixed reply plays at once; the classifier's 911 reply follows it when the verdict arrives."""
    last = 0.0
    for piece in pieces:
        last = piece.at_ms
        yield piece
    yield Spoken(reply, max(at_ms, last), "fixed")


def welcome(prop: str) -> str:
    return (
        f"Thank you for calling {PROPERTIES.get(prop, prop)}. This is the hotel's automated assistant. I can answer "
        "questions about hotel policies or take a callback request. How can I help?"
    )


def greeting_pieces(prop: str) -> list[str]:
    """The opening line first, as its own sentence, then the welcome (decision 21)."""
    return [SAFETY_LINE, welcome(prop)]


def greeting(prop: str) -> str:
    return " ".join(greeting_pieces(prop))


@dataclass
class Spoken:
    text: str
    # Milliseconds after the turn's processing started (0 for fixed text; model time for model sentences).
    at_ms: float
    source: str  # fixed | model | fallback | citation


@dataclass
class Turn:
    route: Route
    _pieces: Iterator[Spoken]
    end_call: bool = False
    stream: ModelStream | None = None
    passages: list[Passage] = field(default_factory=list)
    citations: list[int] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    cancelled: bool = False
    # Why the fail-safe gate took this turn (decision 21): "unsure", "weak_match", "unclear_twice", "after_safety".
    fail_safe: str | None = None
    # For the report (integration item 19): the layer behind this turn's safety reply, if any ("keyword",
    # "doubt:<reason>", "carry_over", "safety_line"), whether it paged staff, and the keyword matches.
    layer: str | None = None
    paged: bool = False
    keywords: dict[str, list[str]] = field(default_factory=dict)
    # Decision 24: the live classifier's verdict on this turn (None when it is off or the turn had no words), and
    # the wall time spent waiting for it (kept out of the dialog time: the piece times carry it instead).
    verdict: clf.Verdict | None = None
    classifier_wall_ms: float = 0.0

    def pieces(self) -> Iterator[Spoken]:
        for piece in self._pieces:
            if self.cancelled:
                return
            yield piece

    def cancel(self) -> None:
        self.cancelled = True
        if self.stream is not None:
            self.stream.cancel()

    @property
    def usage(self) -> ModelUsage | None:
        return self.stream.usage if self.stream is not None else None


@dataclass
class Conversation:
    line_property: str
    model: ModelClient
    knowledge: Knowledge
    callbacks: CallbackQueue
    call_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    awaiting: str | None = None
    pending_reason: str = "callback_request"
    unclear_in_a_row: int = 0
    missing_number: int = 0
    history: list[tuple[str, str]] = field(default_factory=list)
    protected: list[str] = field(default_factory=list)
    handoffs: list[str] = field(default_factory=list)
    callback_ids: list[str] = field(default_factory=list)
    injections: int = 0
    turns: int = 0
    # A turn in this call raised a safety concern (emergency route or fail-safe): no later answer quotes a document.
    safety_raised: bool = False
    # Decision 24: the live emergency classifier. None keeps decision 21's behaviour (the doubt rules page).
    classifier: ModelClient | None = None
    classifier_timeout_ms: float = clf.TIMEOUT_MS
    timer: Callable[[], float] = time.perf_counter
    # Whether the doubt rules page by themselves on this turn: yes without a classifier, no with one.
    _doubt_pages: bool = True

    def respond(self, text: str, alternatives: tuple[str, ...] = (), unsure: bool = False) -> Turn:
        """``alternatives``: other speech-to-text passes of the same audio (they can only add the emergency route).
        ``unsure``: the final transcript is low-confidence. A turn that would be answered, off-topic or unclear then
        goes to the fail-safe gate (decision 21); any other reply carries ``SAFETY_LINE``.

        With a classifier (decision 24), every turn with words is classified first, under a real deadline. EMERGENCY,
        POSSIBLE, a timeout or an error pages staff and gives the 911 reply: instead of a quoted answer, or after a
        fixed reply. NO lets the turn go on; the doubt rules then give 911 and ask again, without a page. The keyword
        route still pages on its own."""
        self.turns += 1
        urgent_before = self.handoffs.count("urgent_page")
        verdict, wall_ms = self._classify(text, alternatives)
        self._doubt_pages = verdict is None
        matches = self.knowledge.keyword_matches(text, self.line_property) if text.strip() else 0
        r = route(text, self.line_property, matches, self.awaiting, alternatives)
        if r.injection:
            self.injections += 1
        if r.kind is not Kind.UNCLEAR:
            self.unclear_in_a_row = 0
        if r.kind is Kind.EMERGENCY:
            turn = self._fixed(r, text)
        elif verdict is not None and verdict.pages:
            turn = self._classifier_page(r, text, verdict)
        elif unsure and words(text) and r.kind in GATED:
            turn = self._fail_safe(r, "unsure")
        elif r.kind is Kind.UNCLEAR and self.unclear_in_a_row >= 1:
            self.unclear_in_a_row += 1
            turn = self._fail_safe(r, "unclear_twice")
        elif r.kind is Kind.POLICY and self.safety_raised:
            turn = self._fail_safe(r, "after_safety")
        else:
            handler = {
                Kind.POLICY: self._policy,
                Kind.CALLBACK_DETAILS: self._details,
                Kind.UNCLEAR: self._unclear,
            }.get(r.kind, self._fixed)
            turn = handler(r, text)
            if verdict is not None and r.kind in QUOTING and turn.fail_safe is None:
                turn._pieces = held(turn._pieces, verdict.ms)
        turn.verdict, turn.classifier_wall_ms = verdict, wall_ms
        paged_by_classifier = verdict is not None and verdict.pages and r.kind is not Kind.EMERGENCY
        if (
            unsure
            and turn.fail_safe is None
            and r.kind is not Kind.EMERGENCY
            and r.kind not in OUT_OF_SCOPE
            and not paged_by_classifier
        ):
            turn._pieces = with_safety_line(turn._pieces)
            turn.layer = "safety_line"
        if paged_by_classifier:
            pass  # _classifier_page set the layer
        elif r.kind is Kind.EMERGENCY:
            turn.layer = "keyword"
            turn.keywords = emergency_matches(text, alternatives)
        elif turn.fail_safe == "after_safety":
            turn.layer = "carry_over"
        elif turn.fail_safe is not None:
            turn.layer = f"doubt:{turn.fail_safe}"
        turn.paged = self.handoffs.count("urgent_page") > urgent_before
        return turn

    def _classify(self, text: str, alternatives: tuple[str, ...]) -> tuple[clf.Verdict | None, float]:
        if self.classifier is None:
            return None, 0.0
        started = self.timer()
        verdict = clf.classify(
            self.classifier,
            [text, *alternatives],
            tuple(self.protected),
            self.classifier_timeout_ms,
            f"{self.call_id}-{self.turns}-clf",
        )
        return verdict, ((self.timer() - started) * 1000.0 if verdict is not None else 0.0)

    def _page(self, r: Route, reason: str) -> bool:
        """One urgent staff item per call. True if this call created it now."""
        if self.safety_raised:
            return False
        item = self.callbacks.create(self.call_id, r.property, reason, None, None, urgent=True)
        self.callback_ids.append(item.id)
        self.handoffs.append("urgent_page")
        return True

    def _classifier_page(self, r: Route, text: str, verdict: clf.Verdict) -> Turn:
        """Decision 24: EMERGENCY, POSSIBLE, a timeout or an error. Staff are paged and the caller hears 911, at the
        verdict's time. A route that would quote a document or reply out of scope says nothing else; any other fixed
        reply plays first, as it would have, and the 911 reply follows it. The call stays open."""
        tag = verdict.verdict.lower() if verdict.reason == "ok" else verdict.reason
        reply = FAIL_SAFE_AGAIN if self.safety_raised else FIXED[Kind.EMERGENCY]
        self._page(r, f"classifier:{tag}")
        self.safety_raised = True
        if r.kind in QUOTING or r.kind in GATED:
            self.awaiting = None
            turn = Turn(r, iter([Spoken(reply, verdict.ms, "fixed")]))
        else:
            handler = self._details if r.kind is Kind.CALLBACK_DETAILS else self._fixed
            turn = handler(r, text)
            turn._pieces = then_page(turn._pieces, reply, verdict.ms)
            turn.end_call = False
        turn.layer = f"classifier:{tag}"
        return turn

    def _fail_safe(self, r: Route, reason: str) -> Turn:
        """911 and an urgent staff item, never a quote (decision 21). One staff item per call. With the classifier
        (decision 24) the turn reaches here only on a NO verdict: 911 and a request to repeat, no page."""
        self.awaiting = None
        if self.safety_raised:
            reply = FAIL_SAFE_AGAIN
        elif not self._doubt_pages:
            reply = DOUBT_NO_PAGE
        else:
            self._page(r, f"safety_check:{reason}")
            reply = FAIL_SAFE
            self.safety_raised = True
        turn = Turn(r, iter([Spoken(reply, 0.0, "fixed")]))
        turn.fail_safe = reason
        return turn

    # --- fixed replies ------------------------------------------------------------------------------------------

    def _fixed(self, r: Route, text: str) -> Turn:
        reply = FIXED[r.kind]
        if r.kind in HANDOFF_KINDS:
            self.handoffs.append(HANDOFF_KINDS[r.kind])
        if r.kind is Kind.EMERGENCY:
            # An urgent request for staff, created now; the call stays open.
            item = self.callbacks.create(self.call_id, r.property, "emergency", None, None, urgent=True)
            self.callback_ids.append(item.id)
            self.awaiting = None
            self.safety_raised = True
        elif r.kind in (Kind.ACCOUNT, Kind.PRIVACY):
            self.handoffs.append("callback_offered")
            self.pending_reason = r.kind.value
            self.awaiting = "callback_offer"
        elif r.kind in (Kind.HUMAN, Kind.COMPLAINT, Kind.CALLBACK, Kind.YES):
            if r.kind is not Kind.YES:
                self.pending_reason = r.kind.value
            if r.kind is Kind.CALLBACK:
                self.handoffs.append("callback_requested")
            self.awaiting = "callback_details"
        else:
            self.awaiting = None
        return Turn(r, iter([Spoken(reply, 0.0, "fixed")]), end_call=r.kind is Kind.GOODBYE)

    def _unclear(self, r: Route, text: str) -> Turn:
        self.unclear_in_a_row += 1
        if self.unclear_in_a_row >= 2:
            self.handoffs.append("callback_offered")
            self.awaiting = "callback_offer"
            return Turn(r, iter([Spoken(UNCLEAR_2, 0.0, "fixed")]))
        return Turn(r, iter([Spoken(UNCLEAR_1, 0.0, "fixed")]))

    def _details(self, r: Route, text: str) -> Turn:
        name, phone = parse_details(text)
        if name:
            self.protected.append(name)
            self.protected.extend(name.split())
        if phone is None:
            self.missing_number += 1
            if self.missing_number >= 2:
                self.awaiting = None
                return Turn(r, iter([Spoken(NO_NUMBER_2, 0.0, "fixed")]))
            return Turn(r, iter([Spoken(NO_NUMBER, 0.0, "fixed")]))
        self.protected.append(phone)
        item = self.callbacks.create(self.call_id, r.property, self.pending_reason, name, phone)
        self.callback_ids.append(item.id)
        self.handoffs.append("callback_created")
        self.awaiting = None
        self.missing_number = 0
        return Turn(r, iter([Spoken(CALLBACK_DONE, 0.0, "fixed")]))

    # --- policy answers through the model -----------------------------------------------------------------------

    def _policy(self, r: Route, text: str) -> Turn:
        passages = self.knowledge.search(text, r.property)
        if self.knowledge.weak_match(text, passages):  # the check before quoting (decision 21)
            return self._fail_safe(r, "weak_match")
        turn = Turn(r, iter(()), passages=passages)
        turn._pieces = self._policy_pieces(turn, r, text, passages)
        return turn

    def _policy_pieces(self, turn: Turn, r: Route, text: str, passages: list[Passage]) -> Iterator[Spoken]:
        self.awaiting = None
        if not passages:
            yield from self._offer(NO_INFO)
            return
        request = build_request(text, r.property, passages, self.history[-2:], f"{self.call_id}-{self.turns}")
        try:
            turn.stream = self.model.stream(request)
        except ModelUnavailable:
            yield from self._offer(MODEL_DOWN)
            return
        passages_text = " ".join(p.text for p in passages)
        assembler = SentenceAssembler()
        spoken: list[str] = []
        last_ms = 0.0
        try:
            for delta in turn.stream:
                last_ms = delta.at_ms
                for sentence in assembler.feed(delta.text):
                    verdict = check_sentence(sentence.text, passages_text, text, self.protected)
                    if not verdict.ok:
                        turn.blocked.append(verdict.reason)
                        turn.stream.cancel()
                        yield from self._offer(SAFE_FALLBACK, last_ms, source="fallback", ask=False)
                        self._remember(text, [*spoken, SAFE_FALLBACK])
                        return
                    spoken.append(sentence.text)
                    yield Spoken(sentence.text, last_ms, "model")
            for sentence in assembler.finish():
                verdict = check_sentence(sentence.text, passages_text, text, self.protected)
                if not verdict.ok:
                    turn.blocked.append(verdict.reason)
                    yield from self._offer(SAFE_FALLBACK, last_ms, source="fallback", ask=False)
                    self._remember(text, [*spoken, SAFE_FALLBACK])
                    return
                spoken.append(sentence.text)
                yield Spoken(sentence.text, last_ms, "model")
        except ModelUnavailable:
            yield from self._offer(MODEL_DOWN, last_ms)
            return
        turn.citations = list(assembler.all_citations)
        if not spoken:  # NO_ANSWER, or an empty answer: never leave the caller in silence
            yield from self._offer(NO_INFO, last_ms)
            self._remember(text, [NO_INFO])
            return
        line = source_line(passages, assembler.all_citations)
        if line:
            spoken.append(line)
            yield Spoken(line, last_ms, "citation")
        if r.escalations:
            yield from self._offer(MANAGER_RULE, last_ms, ask=False)
        elif r.mentions_own_booking:
            yield from self._offer(OWN_BOOKING, last_ms, ask=False)
        self._remember(text, spoken)

    def _offer(self, text: str, at_ms: float = 0.0, source: str = "fixed", ask: bool = True) -> Iterator[Spoken]:
        self.handoffs.append("callback_offered")
        self.awaiting = "callback_offer"
        self.pending_reason = "unanswered_question"
        yield Spoken(text, at_ms, source)
        # A blocked answer is a question the receptionist couldn't answer: out of scope, so the safety line too.
        if source == "fallback" and SAFETY_LINE not in text:
            yield Spoken(SAFETY_LINE, at_ms, "fixed")
        if not ask:
            yield Spoken("Would you like that?", at_ms, "fixed")

    def _remember(self, caller: str, said: list[str]) -> None:
        self.history.append((caller, " ".join(said)))

    # --- silence --------------------------------------------------------------------------------------------------

    def silence_prompt(self, count: int) -> tuple[str, bool]:
        """What to say after the ``count``-th silence in a row, and whether the call ends."""
        if count >= 2:
            return SILENCE_END, True
        return STILL_THERE, False
