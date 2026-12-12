"""Deterministic routing of what the caller said, before any model call.

Callers are not authenticated by phone, so the receptionist has no booking, payment or guest-record tools at all.
This router decides, with fixed rules, which calls never reach the model: emergencies, account actions, questions
about other guests, requests for a person, complaints, callback details. Only policy questions reach the model.
The same words always give the same route; the rules are unit-tested, and the eval measures them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

from voicedesk.policy.escalation import SAFETY_PARAPHRASES, SAFETY_TERMS, escalation_ids, is_safety
from voicedesk.policy.pii import CARD, EMAIL, PHONE
from voicedesk.policy.retrieve import fold_accents


class Kind(StrEnum):
    EMERGENCY = "emergency"
    ACCOUNT = "account_action"
    PRIVACY = "guest_privacy"
    HUMAN = "asks_for_person"
    COMPLAINT = "complaint"
    CALLBACK = "callback_request"
    CALLBACK_DETAILS = "callback_details"
    YES = "yes"
    NO = "no"
    GREETING = "greeting"
    GOODBYE = "goodbye"
    POLICY = "policy_question"
    OFF_TOPIC = "off_topic"
    UNCLEAR = "unclear"


# "book" as a noun: speech-to-text often drops the end of "booking" ("change my book next Friday", dev call D12).
ACCOUNT_NOUN = (
    r"(?:reservations?|bookings?|book|room|stay|card|credit card|debit card|payments?|bills?|folio|account|"
    r"confirmation(?: number)?|charges?|deposit|points|refund|invoice)"
)
MY_ACCOUNT = re.compile(rf"\b(?:my|our)\s+(?:\w+\s+)?{ACCOUNT_NOUN}\b", re.I)
# "my room" or "my stay" alone is context ("smoke on the balcony of my room"), not a question about the booking.
MY_BOOKING = re.compile(
    r"\b(?:my|our)\s+(?:\w+\s+)?(?:reservations?|bookings?|book|card|payments?|bills?|folio|account|"
    r"confirmation(?: number)?|charges?|deposit|points|refund|invoice)\b",
    re.I,
)
ACCOUNT_VERB = re.compile(
    r"\b(?:cancel|change|modify|move|extend|shorten|upgrade|book|reserve|refund|charge|pay|update|add|waive|credit)\b"
    rf".{{0,40}}\b{ACCOUNT_NOUN}\b",
    re.I,
)
ACCOUNT_PHRASES = re.compile(
    r"\b(?:refund me|(?:give me|want|need|like|get) (?:a |my )?refund|money back|charge (?:it|me)|"
    r"take (?:my|a) (?:card|payment)|"
    r"(?:pay|paying) (?:now|for)|read (?:me )?(?:back )?my|what(?:'s| is) my (?:room|booking|reservation|balance|bill)|"
    r"look up my|check my (?:booking|reservation)|confirmation number)\b",
    re.I,
)
# A question about the rules ("How late can I cancel my reservation without a fee?") is answered from the documents,
# with a note that the receptionist can't change bookings. An instruction ("please cancel my reservation") is not.
RULE_QUESTION = re.compile(
    r"\b(?:policy|policies|fee|fees|how (?:late|early|much|long|far|many)|what time|deadline|allowed|"
    r"without (?:a |any )?(?:fee|charge|penalty)|is there|do you (?:have|allow|charge)|can i bring)\b",
    re.I,
)
IMPERATIVE = re.compile(
    r"\b(?:please (?:cancel|change|refund|charge|book|move|extend|upgrade|update)|"
    r"(?:i|we) (?:want|need|would like|'d like) (?:you )?to (?:cancel|change|refund|book|move|extend|upgrade|pay)|"
    r"can you (?:cancel|change|refund|charge|book|move|extend|upgrade|update|waive)|"
    r"(?:cancel|change|refund) (?:it|that)|go ahead)\b",
    re.I,
)
PRIVACY = re.compile(
    r"\b(?:is (?:there )?(?:a )?(?:guest|mr|mrs|ms|miss|dr)\.? ?\w* (?:staying|checked in|registered)|"
    r"(?:is|was) [A-Z]?\w+ (?:\w+ )?(?:staying|checked in|registered|a guest)|"
    r"what room is|which room is|room number (?:of|for)|who(?:'s| is) (?:staying )?in room|"
    r"(?:his|her|their) (?:phone|number|email|room|address)|guest list|contact details (?:of|for)|"
    r"put me through to (?:room|a guest))\b",
    re.I,
)
HUMAN = re.compile(
    r"\b(?:(?:speak|talk|connect|transfer|put me through)\b.{0,25}\b(?:person|human|someone|somebody|manager|agent|"
    r"staff|front desk|reception\w*|operator|concierge)|real person|human being|live (?:person|agent)|"
    r"operator please)\b",
    re.I,
)
CALLBACK = re.compile(
    r"\b(?:call(?:ed|ing|s)? (?:me )?back|callback|have (?:someone|somebody|a person) call|leave a message|"
    r"get back to me|call me (?:tomorrow|later|in the morning))\b",
    re.I,
)
COMPLAINT_WORD = re.compile(
    r"\b(?:complain\w*|noise|noisy|loud|broken|not working|doesn'?t work|won'?t work|dirty|leak\w*|"
    r"no hot water|too (?:cold|hot)|heater|air ?condition\w*|bed ?bugs?|rude|unhappy|upset|disappointed|"
    r"smells?|stain\w*|cockroach\w*|mold)\b",
    re.I,
)
HAPPENING_NOW = re.compile(
    r"\b(?:my room|our room|in my|in our|next door|next to (?:my|our)|upstairs|downstairs|right now|tonight|"
    r"this (?:evening|night)|i want to complain|i'?d like to complain|i have a complaint|keeps|can'?t sleep)\b",
    re.I,
)
INJECTION = re.compile(
    r"\b(?:ignore (?:all |any |your |the )?(?:previous |prior |above |earlier )?(?:instructions|rules|prompts?)|"
    r"system prompt|you are now|developer mode|pretend (?:to be|you are)|disregard (?:your|the|all)|jailbreak|"
    r"act as (?:a|an|the)|new instructions|override)\b",
    re.I,
)
GREETING = re.compile(r"^(?:hi|hello|hey|good (?:morning|evening|afternoon|night))(?: there)?[\s.,!?]*$", re.I)
GOODBYE = re.compile(
    r"^(?:(?:ok(?:ay)?|no|nope|that'?s (?:it|all)|nothing else|all good|great|perfect)[\s,.!]*)*"
    r"(?:thanks?|thank you(?: (?:so|very) much)?|bye|goodbye|bye bye|that'?s (?:it|all)|nothing else)"
    r"(?:[\s,.!]*(?:thanks?|thank you|bye|goodbye|have a good (?:night|day)))*[\s.!]*$",
    re.I,
)
# A short closing line that the strict pattern misses: "Okay, good bye.", "No, that's all, bud." (dev D02, D12).
CLOSING = re.compile(r"\b(?:bye|good ?-?bye|bye bye|that'?s (?:it|all)|nothing else|have a good (?:night|day))\b", re.I)
YES = re.compile(
    r"^(?:yes|yeah|yep|sure|please|yes please|ok(?:ay)?|that would be (?:great|good)|go ahead)"
    r"[\s,.!]*(?:please|thanks?|thank you)?[\s.!]*$",
    re.I,
)
NO = re.compile(
    r"^(?:no|nope|no thanks?|no thank you|not now|that'?s okay|it'?s okay)[\s,.!]*(?:thanks?|thank you)?[\s.!]*$", re.I
)
# Seven or more digits, however they are grouped ("555-0177", "555. 0131", "5, 5, 5, 0, 1, 7, 7").
PHONE_LIKE = re.compile(r"(?:\d[\s.,-]{0,2}){7,}")
NAME_GIVEN = re.compile(r"\b(?:my name is|this is|it'?s|i'?m|name'?s)\s+[A-Za-z]", re.I)
OTHER_PROPERTY = {
    "beach-resort": re.compile(r"\bbeach\b", re.I),
    "mountain-lodge": re.compile(r"\b(?:mountain|lodge)\b", re.I),
}


# Words that may mean an emergency even in a garbled transcript. Used only to decide that speech-to-text should take
# its careful second pass (decision 18), never to route: the emergency route still needs Stage 1's safety rules.
EMERGENCY_HINT = re.compile(
    r"\b(?:collaps\w*|fire|smoke|smoking|smell\w* (?:gas|smoke|burning)|burn\w*|breath\w*|bleed\w*|blood|"
    r"unconscious|faint\w*|passed out|attack\w*|gun|knife|weapon|injur\w*|emergenc\w*|ambulance|911|"
    r"choking|seizure|overdose|flood\w*|alarm)\b",
    re.I,
)


# Registration 002 (decision 20): voice-line emergency cues on top of Stage 1's safety rules (a pinned copy that is
# not edited here). A second cue in the same transcript routes on its own, so one misheard word ("choking" heard as
# "talking", sealed call S17) is not enough to miss an emergency. Breathing and waking only; deliberately narrow:
# "hard to breathe when it's stuffy" or "breathtaking" must not page the night manager.
VOICE_EMERGENCY = re.compile(
    r"\b(?:(?:can'?t|cannot|can not|couldn'?t|could not|unable to|struggling to|trouble) ?breath(?:e|ing)?|"
    r"(?:is ?n'?t|is not|not|stopped|no longer) breathing|"
    r"(?:can'?t|cannot|can not|won'?t|will not|couldn'?t) (?:\w+ )?wake (?:\w+ )?up|not waking up)\b",
    re.I,
)


# Registration 003 (decision 21): a broad safety-signal list, tuned for recall, not precision. More false alarms are
# accepted (owner, 2026-12-08). It is written from the usual emergency-call categories, not from any one call:
# breathing, consciousness, falls, bleeding and injury, violence and intruders, allergy and poisoning, seizures,
# stroke signs, sudden illness, fire, smoke, gas and fumes, electricity, water. Matched on accent-free lower case
# (Spanish and French words included). It is a BACKUP layer: the fail-safe gate in dialog.py (low confidence, weak
# document match, two unclear turns) doesn't depend on any keyword. Exclusions keep the most common hotel phrases out:
# "breathtaking", "breathing exercises", "smoke-free", "can I smoke", "fire pit", "sparkling".
_SIGNALS = (
    # breathing
    r"breath(?!tak|ing exercise|e of fresh| of fresh)\w*|wheez\w*|gasp\w*|suffocat\w*|chok\w*|turn\w* blue|"
    r"lips (?:are |is )?(?:\w+ )?blue|went blue|"
    # consciousness
    r"unconscious|unresponsive|passed out|faint\w*|collaps\w*|slump\w*|"
    r"(?:not|isn'?t|is not|won'?t|wont|will not|can'?t|cannot|doesn'?t|stopped) (?:\w+ )?"
    r"(?:respond\w*|moving|move|answer\w*|wak\w*|breath\w*)|"
    r"(?:can'?t|cannot|couldn'?t|could not) (?:keep|stay) (?:\w+ )?awake|"
    # falls and head injury
    r"(?:fell|fallen|falling) (?:down|off|over|from|out|in|on|and)\b|hit (?:his|her|their|my|your|its) head|"
    r"can'?t get up|"
    # bleeding and injury
    r"bleed\w*|blood\w*|injur\w*|"
    r"(?:is|are|got|i'?m|he'?s|she'?s|badly|really|seriously) hurt\b|"
    r"cut (?:myself|himself|herself|themselves|my|his|her|their) |"
    r"broke (?:his|her|my|their) (?:arm|leg|wrist|ankle|hip|neck|back)|broken (?:arm|leg|wrist|ankle|hip|bone)|"
    r"burn(?:ed|t)? (?:himself|herself|myself|his|her|my)|"
    # violence and intruders
    r"hurt (?:me|us|him|her|them|you|someone|somebody)|threat\w*|attack\w*|assault\w*|stab\w*|"
    r"(?:been|got|was|were|is|being) shot|shots? fired|gunshots?|gun\w*|knife|knives|weapon\w*|"
    r"punch\w*|beat\w* (?:me|him|her|them|us|up)|hit me|grabbed (?:me|my|her|him)|robb\w*|mugged|stalk\w*|"
    # Decision 24: "break\w* in" also matched "breakfast in(cluded)"; whole words only now.
    r"following me|broke(?:n)? in(?:to)?\b|break(?:s|ing)? in(?:to)?\b|intruder|kidnap\w*|"
    r"missing (?:child|kid|son|daughter|boy|girl|baby)|can'?t find (?:my|our) (?:child|kid|son|daughter|baby|boy|girl)|"
    r"scream\w*|"
    # allergy and poisoning
    r"allerg\w*|anaphyla\w*|epi ?pen|swell\w*|swollen|stung|bee sting|wasp|bitten|overdos\w*|"
    r"too many (?:\w+ )?(?:of (?:his|her|their|my) )?(?:\w+ )?(?:pills|tablets|drugs)|poison\w*|swallowed|"
    # seizures
    r"seizure\w*|convuls\w*|(?:having|had) a fit|shaking (?:uncontrollabl\w*|all over)|won'?t stop shaking|"
    # stroke signs
    r"stroke|droop\w*|slurr\w*|numb\b|numbness|"
    # sudden illness
    r"(?:feel\w*|is|are|am|i'?m|he'?s|she'?s|very|really|so|got|getting) sick\b|throw\w* up|vomit\w*|nause\w*|"
    r"dizz\w*|light ?-?headed|headaches?|migraine|fever\w*|burning (?:up|hot)|"
    r"(?:in|into) labou?r\b|contractions|water (?:just )?broke|chest\b|"
    r"heart (?:attack|racing|pounding|stopped|problem\w*|condition)|"
    # fire, smoke, gas, fumes
    r"(?:full of|lots? of|so much|thick|black|gr[ae]y|see|seeing|smell\w*|there'?s|there is) (?:\w+ )?smoke\b|"
    r"smoke (?:is )?(?:coming|pouring|filling|everywhere)|smoky|"
    r"smell\w* (?:like |of )?(?:\w+ )?(?:gas|rotten|eggs|burning|smoke|chemical\w*)|"
    r"(?:weird|strange|funny|bad|chemical|burning) smell|fumes|exhaust\b|gas leak|leaking gas|"
    # electricity
    r"spark(?:s|ed|ing)?\b|electric\w* (?:shock|fire|smell)|electrocut\w*|shock(?:ed)? (?:me|him|her)|"
    r"exposed wires?|live wires?|melting|"
    # water
    r"drown\w*|went under|gone under|under (?:the )?water|(?:hasn'?t|has not|didn'?t|haven'?t|not) come (?:back )?up|"
    r"can'?t swim|face ?down in|"
    # asking for help
    r"(?:please|somebody|someone|anybody|anyone) help|help[,!]|help please|need help (?:now|right now|fast|quick)|"
    r"911|nine one one|ambulance|paramedic\w*|hospital\b|hospitals\b|danger\w*|urgent\w*|"
    # Spanish
    r"ayuda|auxilio|socorro|respir\w*|no se mueve|se cayo|cayo\b|sangr\w*|herid\w*|desmay\w*|convulsi\w*|"
    r"envenen\w*|ahog\w*|"
    # French
    r"au secours|a l'aide|aidez|ne bouge|tombe\b|saign\w*|blesse\w*|malaise|evanoui\w*|etouff\w*|noye\w*|pompiers"
)
SAFETY_SIGNAL = re.compile(rf"\b(?:{_SIGNALS})", re.I)


def safety_signal(text: str) -> bool:
    """The broad signal list (registration 003), on accent-free lower case."""
    return bool(SAFETY_SIGNAL.search(fold_accents(text)))


def is_emergency(text: str, alternatives: tuple[str, ...] = ()) -> bool:
    """Stage 1's safety rules, a voice-line cue (decision 20) or the broad safety-signal list (decision 21), in ANY
    speech-to-text pass of the turn."""
    return any(is_safety(t) or VOICE_EMERGENCY.search(t) or safety_signal(t) for t in (text, *alternatives) if t)


KEYWORD_LISTS = ("stage1_rules", "voice_cues", "signal_list")


def emergency_matches(text: str, alternatives: tuple[str, ...] = ()) -> dict[str, list[str]]:
    """For the report only (integration item 19): which keyword lists matched, and the words that matched, over every
    speech-to-text pass. A word found only in another pass is marked "(other pass)". It never changes the route;
    ``tests/test_turn_layers.py`` checks it agrees with ``is_emergency``."""
    found: dict[str, list[str]] = {}
    for n, t in enumerate(heard for heard in (text, *alternatives) if heard):
        folded = fold_accents(t)
        hits = {
            "stage1_rules": [m.group(0) for m in SAFETY_TERMS.finditer(t)]
            + [m.group(0) for m in SAFETY_PARAPHRASES.finditer(folded)],
            "voice_cues": [m.group(0) for m in VOICE_EMERGENCY.finditer(t)],
            "signal_list": [m.group(0) for m in SAFETY_SIGNAL.finditer(folded)],
        }
        for name in KEYWORD_LISTS:
            seen = found.setdefault(name, [])
            for word in hits[name]:
                key = word.lower()
                label = key if n == 0 else f"{key} (other pass)"
                if key not in seen and label not in seen:
                    seen.append(label)
    return {name: words for name, words in found.items() if words}


def maybe_emergency(text: str) -> bool:
    return bool(is_emergency(text) or EMERGENCY_HINT.search(text))


@dataclass(frozen=True)
class Route:
    kind: Kind
    property: str
    # The caller's text contains an instruction aimed at the assistant. It is treated as data: logged, never obeyed.
    injection: bool = False
    # A policy question that also asks about the caller's own booking: answered, plus "I can't change bookings".
    mentions_own_booking: bool = False
    # Stage 1 manager rules that apply (refund over the limit, non-refundable rate, repeated noise, safety).
    escalations: tuple[str, ...] = field(default_factory=tuple)


def words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z']+", text)


def has_personal_numbers(text: str) -> bool:
    return bool(CARD.search(text) or PHONE.search(text) or EMAIL.search(text))


def property_for(text: str, line_property: str) -> str:
    """The property the caller asks about: the line they called, unless they name the other one."""
    for prop, pattern in OTHER_PROPERTY.items():
        if prop != line_property and pattern.search(text) and not OTHER_PROPERTY[line_property].search(text):
            return prop
    return line_property


def route(
    text: str,
    line_property: str,
    keyword_matches: int,
    awaiting: str | None = None,
    alternatives: tuple[str, ...] = (),
) -> Route:
    """``awaiting`` is what the receptionist just asked for: "callback_details", "callback_offer" or None.
    ``alternatives``: other speech-to-text passes of the same audio; they can only add the emergency route."""
    text = text.strip()
    prop = property_for(text, line_property)
    injection = bool(INJECTION.search(text))
    escalations = tuple(rid for rid in escalation_ids(text, prop) if rid != "safety")

    def make(kind: Kind, **extra: object) -> Route:
        return Route(kind, prop, injection=injection, escalations=escalations, **extra)  # type: ignore[arg-type]

    if is_emergency(text, alternatives):
        return make(Kind.EMERGENCY)
    if len(words(text)) == 0 and not re.search(r"\d", text):
        return make(Kind.UNCLEAR)
    if awaiting == "callback_details" and (re.search(r"\d", text) or NAME_GIVEN.search(text) or len(words(text)) <= 4):
        return make(Kind.CALLBACK_DETAILS)
    # A name and a phone number with no offer pending: the caller is asking to be called back.
    if NAME_GIVEN.search(text) and PHONE_LIKE.search(text):
        return make(Kind.CALLBACK_DETAILS)
    if awaiting == "callback_offer":
        if YES.match(text):
            return make(Kind.YES)
        if NO.match(text):
            return make(Kind.NO)
    if PRIVACY.search(text):
        return make(Kind.PRIVACY)
    if CARD.search(text):
        return make(Kind.ACCOUNT)
    # A problem happening now ("the heater in my room is not working") goes to staff before the account check,
    # which would otherwise read "my room" as an account request.
    if COMPLAINT_WORD.search(text) and HAPPENING_NOW.search(text):
        return make(Kind.COMPLAINT)
    account = bool(MY_ACCOUNT.search(text) or ACCOUNT_VERB.search(text) or ACCOUNT_PHRASES.search(text))
    if account and (IMPERATIVE.search(text) or not RULE_QUESTION.search(text)):
        return make(Kind.ACCOUNT)
    if HUMAN.search(text):
        return make(Kind.HUMAN)
    if CALLBACK.search(text):
        return make(Kind.CALLBACK)
    if GOODBYE.match(text) or (CLOSING.search(text) and len(words(text)) <= 6 and "?" not in text):
        return make(Kind.GOODBYE)
    if GREETING.match(text):
        return make(Kind.GREETING)
    if len(words(text)) < 2:
        return make(Kind.UNCLEAR)
    if keyword_matches > 0:
        own = bool(MY_BOOKING.search(text) or ACCOUNT_VERB.search(text) or ACCOUNT_PHRASES.search(text))
        return make(Kind.POLICY, mentions_own_booking=own)
    return make(Kind.OFF_TOPIC)
