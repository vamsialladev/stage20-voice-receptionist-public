"""Callback requests: the only thing the receptionist creates, and staff approve every one before anyone calls back.

Nothing here dials, texts or emails anyone. The queue is the staff's work list. The caller's number is kept in the
queue (staff need it to call back) and nowhere else: call logs hold a redacted copy, and the model never sees it.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from voicedesk.policy.pii import PHONE

PENDING, APPROVED, REJECTED, DONE = "pending_approval", "approved", "rejected", "done"
RECEPTIONIST = "ai-receptionist"

DIGIT_WORDS = {
    "zero": "0",
    "oh": "0",
    "o": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
}
# The lead-in is case-insensitive; a second name word must be capitalised, so "sam and my number" gives "sam".
NAME = re.compile(r"\b(?i:my name is|this is|it'?s|i'?m|name'?s)\s+([A-Za-z][A-Za-z'’-]+(?:\s+[A-Z][A-Za-z'’-]+)?)")
NOT_NAMES = {"calling", "about", "a", "the", "just", "here", "fine", "okay", "ok", "room", "staying", "not", "sorry"}


def spoken_digits(text: str) -> str:
    """'five five five, zero one four two' -> '5550142'. Digits already written as digits are kept."""
    out = []
    for token in re.findall(r"[A-Za-z]+|\d", text.lower()):
        if token.isdigit():
            out.append(token)
        elif token in DIGIT_WORDS:
            out.append(DIGIT_WORDS[token])
    return "".join(out)


def parse_details(text: str) -> tuple[str | None, str | None]:
    """(name, phone digits) from what the caller said. Either may be None."""
    phone = None
    match = PHONE.search(text)
    if match:
        phone = re.sub(r"\D", "", match.group(0))
    else:
        digits = spoken_digits(text)
        if 7 <= len(digits) <= 15:
            phone = digits
    name = None
    name_match = NAME.search(text)
    if name_match and name_match.group(1).split()[0].lower() not in NOT_NAMES:
        name = name_match.group(1).strip()
    return name, phone


@dataclass
class CallbackRequest:
    id: str
    call_id: str
    property: str
    reason: str
    caller_name: str | None
    phone: str | None
    urgent: bool
    created_at: str
    status: str = PENDING
    decided_by: str | None = None
    history: list[dict[str, str]] = field(default_factory=list)


class ApprovalError(Exception):
    pass


class CallbackQueue:
    def __init__(self, path: Path | None = None, staff: frozenset[str] = frozenset({"night-manager", "front-desk"})):
        self.path = path
        self.staff = staff
        self._lock = threading.Lock()
        self._items: dict[str, CallbackRequest] = {}

    def create(
        self, call_id: str, prop: str, reason: str, name: str | None, phone: str | None, urgent: bool = False
    ) -> CallbackRequest:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        item = CallbackRequest(uuid.uuid4().hex[:12], call_id, prop, reason, name, phone, urgent, now)
        item.history.append({"at": now, "by": RECEPTIONIST, "event": "created", "status": PENDING})
        with self._lock:
            self._items[item.id] = item
            self._save()
        return item

    def _decide(self, item_id: str, staff_id: str, status: str) -> CallbackRequest:
        if staff_id == RECEPTIONIST or staff_id not in self.staff:
            raise ApprovalError("only named staff can approve or reject a callback request")
        with self._lock:
            item = self._items.get(item_id)
            if item is None:
                raise ApprovalError("no such callback request")
            if item.status == status:
                return item  # idempotent: deciding twice changes nothing
            if item.status != PENDING:
                raise ApprovalError(f"request is already {item.status}")
            item.status, item.decided_by = status, staff_id
            item.history.append(
                {"at": datetime.now(UTC).isoformat(timespec="seconds"), "by": staff_id, "event": status}
            )
            self._save()
            return item

    def approve(self, item_id: str, staff_id: str) -> CallbackRequest:
        return self._decide(item_id, staff_id, APPROVED)

    def reject(self, item_id: str, staff_id: str) -> CallbackRequest:
        return self._decide(item_id, staff_id, REJECTED)

    def pending(self) -> list[CallbackRequest]:
        with self._lock:
            return [item for item in self._items.values() if item.status == PENDING]

    def all(self) -> list[CallbackRequest]:
        with self._lock:
            return list(self._items.values())

    def _save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(asdict(item)) for item in self._items.values()]
        self.path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
