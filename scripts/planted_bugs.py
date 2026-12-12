"""Planted bugs for decision 20: break each part of the emergency fix on purpose, in a temporary copy of the
repository, and require ``tests/test_emergency_fix.py`` to fail every time. Writes nothing in the repository.

    python scripts/planted_bugs.py

A bug the tests don't catch ("survived") fails this script, and so does a planted change that no longer applies
(the code moved on and the list must be updated).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COPY = ["src", "tests", "eval", "scripts", "data/policy", "config", "pyproject.toml"]
TESTS = [
    "tests/test_emergency_fix.py",
    "tests/test_fail_safe.py",
    "tests/test_classifier_loop.py",
    "tests/test_power.py",
]


EMERGENCY_FIRST = "    if is_emergency(text, alternatives):\n        return make(Kind.EMERGENCY)\n"
UNCLEAR_SECOND = '    if len(words(text)) == 0 and not re.search(r"\\d", text):\n        return make(Kind.UNCLEAR)\n'


@dataclass(frozen=True)
class Bug:
    name: str
    path: str
    old: str
    new: str


BUGS = [
    # 1. emergency detection must not depend on one transcribed word
    Bug(
        "only the final pass is checked",
        "src/voicedesk/router.py",
        "for t in (text, *alternatives) if t",
        "for t in (text,) if t",
    ),
    # Decision 21 made registration 002's cue list a subset of the broad signal list, so the cue bug removes both.
    Bug(
        "no voice-line cues or signal list",
        "src/voicedesk/router.py",
        "is_safety(t) or VOICE_EMERGENCY.search(t) or safety_signal(t)",
        "is_safety(t)",
    ),
    Bug(
        "router ignores the other pass",
        "src/voicedesk/router.py",
        "if is_emergency(text, alternatives):",
        "if is_emergency(text):",
    ),
    Bug(
        "dialog drops the other pass",
        "src/voicedesk/dialog.py",
        "route(text, self.line_property, matches, self.awaiting, alternatives)",
        "route(text, self.line_property, matches, self.awaiting)",
    ),
    Bug(
        "speech-to-text forgets the first pass",
        "src/voicedesk/stt.py",
        "alternatives=(first,) if first and first != text else (),",
        "alternatives=(),",
    ),
    Bug(
        "call simulator drops the other pass",
        "src/voicedesk/callsim.py",
        "conv.respond(transcript.text, transcript.alternatives, transcript.unsure)",
        "conv.respond(transcript.text)",
    ),
    Bug(
        "emergency checked after 'unclear'",
        "src/voicedesk/router.py",
        EMERGENCY_FIRST + UNCLEAR_SECOND,
        UNCLEAR_SECOND + EMERGENCY_FIRST,
    ),
    # 2. the safety line on every out-of-scope or low-confidence reply
    Bug(
        "off-topic reply without the line",
        "src/voicedesk/dialog.py",
        'f"{SAFETY_LINE} Otherwise, I can only help',
        'f"I can only help',
    ),
    Bug(
        "first 'didn't catch that' without the line",
        "src/voicedesk/dialog.py",
        "didn't catch that. {SAFETY_LINE} Otherwise, could",
        "didn't catch that. Otherwise, could",
    ),
    Bug(
        "'no information' without the line",
        "src/voicedesk/dialog.py",
        "hotel's documents. {SAFETY_LINE} Otherwise, ",
        "hotel's documents. Otherwise, ",
    ),
    Bug(
        "low confidence ignored",
        "src/voicedesk/dialog.py",
        # Decision 24 split the condition over lines; the target follows it.
        "            unsure\n            and turn.fail_safe is None\n",
        "            False\n            and turn.fail_safe is None\n",
    ),
    Bug(
        "blocked answer without the line",
        "src/voicedesk/dialog.py",
        'if source == "fallback" and SAFETY_LINE not in text:',
        "if False:",
    ),
    Bug(
        "empty answer is silent again",
        "src/voicedesk/dialog.py",
        "if not spoken:  # NO_ANSWER",
        "if assembler.no_answer and not spoken:  # NO_ANSWER",
    ),
    Bug(
        "safety line said twice",
        "src/voicedesk/dialog.py",
        "    if not said:\n        yield Spoken(SAFETY_LINE",
        "    if True:\n        yield Spoken(SAFETY_LINE",
    ),
    # 3. decision 21: the opening line, the fail-safe gate and the broad signal list
    Bug(
        "opening line after the welcome",
        "src/voicedesk/dialog.py",
        "return [SAFETY_LINE, welcome(prop)]",
        "return [welcome(prop), SAFETY_LINE]",
    ),
    Bug(
        "call simulator skips the opening line",
        "src/voicedesk/callsim.py",
        "for text in greeting_pieces(call.property)]",
        "for text in greeting_pieces(call.property)[1:]]",
    ),
    Bug(
        "unsure question answered from the documents",
        "src/voicedesk/dialog.py",
        "elif unsure and words(text) and r.kind in GATED:",
        "elif False:",
    ),
    Bug(
        "off-topic not gated when unsure",
        "src/voicedesk/dialog.py",
        "GATED = (Kind.POLICY, Kind.OFF_TOPIC, ",
        "GATED = (Kind.POLICY, ",
    ),
    Bug(
        "no check before quoting",
        "src/voicedesk/dialog.py",
        "if self.knowledge.weak_match(text, passages):",
        "if False:",
    ),
    Bug(
        "check before quoting needs no words at all",
        "src/voicedesk/knowledge.py",
        "return found == 0 or found * MIN_SUPPORT_DENOMINATOR < asked",
        "return found == 0",
    ),
    Bug(
        "two unclear turns don't alert staff",
        "src/voicedesk/dialog.py",
        "elif r.kind is Kind.UNCLEAR and self.unclear_in_a_row >= 1:",
        "elif False:",
    ),
    Bug(
        "answers again after a safety concern",
        "src/voicedesk/dialog.py",
        "elif r.kind is Kind.POLICY and self.safety_raised:",
        "elif False:",
    ),
    Bug(
        "emergency route doesn't stop later quotes",
        "src/voicedesk/dialog.py",
        "self.awaiting = None\n            self.safety_raised = True",
        "self.awaiting = None",
    ),
    Bug(
        "fail-safe alerts nobody",
        "src/voicedesk/dialog.py",
        # Decision 24 moved the staff item into _page (shared with the classifier); the fail-safe calls it.
        '            self._page(r, f"safety_check:{reason}")\n',
        "",
    ),
    Bug(
        "fail-safe reply without 911",
        "src/voicedesk/dialog.py",
        "f\"I'm not sure I understood you. {SAFETY_LINE} I'm also",
        "f\"I'm not sure I understood you. I'm also",
    ),
    Bug(
        "signal list off",
        "src/voicedesk/router.py",
        " or VOICE_EMERGENCY.search(t) or safety_signal(t) ",
        " or VOICE_EMERGENCY.search(t) ",
    ),
    Bug(
        "signal list without accent folding",
        "src/voicedesk/router.py",
        "SAFETY_SIGNAL.search(fold_accents(text))",
        "SAFETY_SIGNAL.search(text)",
    ),
    Bug(
        "signal list matches inside words",
        "src/voicedesk/router.py",
        'SAFETY_SIGNAL = re.compile(rf"\\b(?:{_SIGNALS})", re.I)',
        'SAFETY_SIGNAL = re.compile(rf"(?:{_SIGNALS})", re.I)',
    ),
    # Decision 24: the live classifier in the call loop.
    Bug(
        "no real deadline (waits for the reply)",
        "src/voicedesk/classifier.py",
        "worker.join(timeout_ms / 1000.0)",
        "worker.join()",
    ),
    Bug(
        "a timed-out classifier doesn't page",
        "src/voicedesk/classifier.py",
        'return Verdict(POSSIBLE, "", "timeout", timeout_ms, None)',
        'return Verdict(NO, "", "timeout", timeout_ms, None)',
    ),
    Bug(
        "a slow simulated reply doesn't page",
        "src/voicedesk/classifier.py",
        'return Verdict(POSSIBLE, raw, "timeout", ms, usage)',
        'return Verdict(parsed or NO, raw, "ok", ms, usage)',
    ),
    Bug(
        "a classifier error doesn't page",
        "src/voicedesk/classifier.py",
        'return Verdict(POSSIBLE, "", f"error:{box[\'error\']}", wall, usage)',
        'return Verdict(NO, "", f"error:{box[\'error\']}", wall, usage)',
    ),
    Bug(
        "an unparsable reply doesn't page",
        "src/voicedesk/classifier.py",
        'return Verdict(POSSIBLE, raw, "unparsable", ms, usage)',
        'return Verdict(NO, raw, "unparsable", ms, usage)',
    ),
    Bug(
        "the verdict is ignored",
        "src/voicedesk/dialog.py",
        "elif verdict is not None and verdict.pages:",
        "elif False:",
    ),
    Bug(
        "quoted answers aren't held until the verdict",
        "src/voicedesk/dialog.py",
        "turn._pieces = held(turn._pieces, verdict.ms)",
        "turn._pieces = held(turn._pieces, 0.0)",
    ),
    Bug(
        "fixed replies wait for the verdict",
        "src/voicedesk/dialog.py",
        "if verdict is not None and r.kind in QUOTING and turn.fail_safe is None:",
        "if verdict is not None and turn.fail_safe is None:",
    ),
    Bug(
        "the doubt rules still page with a classifier",
        "src/voicedesk/dialog.py",
        "self._doubt_pages = verdict is None",
        "self._doubt_pages = True",
    ),
    Bug(
        "no 911 reply after a fixed reply",
        "src/voicedesk/dialog.py",
        "turn._pieces = then_page(turn._pieces, reply, verdict.ms)",
        "turn._pieces = turn._pieces",
    ),
    Bug(
        "known names reach the classifier",
        "src/voicedesk/dialog.py",
        "            tuple(self.protected),\n            self.classifier_timeout_ms,",
        "            (),\n            self.classifier_timeout_ms,",
    ),
    Bug(
        "the classifier's wait counted twice",
        "src/voicedesk/callsim.py",
        "(self.timer() - t0) * 1000 - turn.classifier_wall_ms)",
        "(self.timer() - t0) * 1000)",
    ),
    Bug(
        "breakfast is a break-in again",
        "src/voicedesk/router.py",
        "break(?:s|ing)? in(?:to)?\\b|",
        "break\\w* in(?:to)?|",
    ),
    # Decision 25: the battery rule
    Bug(
        "battery stops at once instead of pausing",
        "eval/power.py",
        "    started = clock()\n    log.pauses += 1\n",
        '    return stop(log, "on battery", say)\n    started = clock()\n    log.pauses += 1\n',
    ),
    Bug(
        "mains never resumes the run",
        "eval/power.py",
        "        if not p.on_battery:\n            log.paused_seconds += waited",
        "        if False:\n            log.paused_seconds += waited",
    ),
    Bug(
        "no 10-minute limit",
        "eval/power.py",
        "        if waited > max_battery_s:",
        "        if waited > 1e12:",
    ),
    Bug(
        "low charge ignored while paused",
        "eval/power.py",
        '            log.paused_seconds += waited\n            return stop(log, f"on battery at {p.charge}',
        "            log.paused_seconds += waited\n        if False:\n"
        '            return stop(log, f"on battery at {p.charge}',
    ),
    Bug(
        "50% counts as low",
        "eval/power.py",
        "    if p.charge is not None and p.charge < min_charge:\n        return stop(",
        "    if p.charge is not None and p.charge <= min_charge:\n        return stop(",
    ),
]


def copy_repo(dest: Path) -> None:
    for rel in COPY:
        src = ROOT / rel
        if src.is_dir():
            shutil.copytree(src, dest / rel, ignore=shutil.ignore_patterns("__pycache__", "reports"))
        else:
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / rel)


def run_tests(where: Path, show: bool = False) -> int:
    cmd = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *TESTS]
    done = subprocess.run(cmd, cwd=where, capture_output=True, text=True)
    if show and done.returncode:
        print(done.stdout[-3000:], done.stderr[-2000:])
    return done.returncode


def main() -> int:
    problems = 0
    with tempfile.TemporaryDirectory(prefix="s20-planted-") as tmp:
        work = Path(tmp)
        copy_repo(work)
        if run_tests(work, show=True) != 0:
            print("FAIL the unmodified copy does not pass; fix that first")
            return 1
        print(f"| # | Planted bug | File | Tests ({', '.join(TESTS)}) |\n|---|---|---|---|")
        for number, bug in enumerate(BUGS, start=1):
            target = work / bug.path
            original = target.read_text(encoding="utf-8")
            found = original.count(bug.old)
            if found != 1:
                print(f"| {number} | {bug.name} | `{bug.path}` | **NOT APPLIED** (text found {found} times) |")
                problems += 1
                continue
            target.write_text(original.replace(bug.old, bug.new), encoding="utf-8")
            try:
                caught = run_tests(work) != 0
            finally:
                target.write_text(original, encoding="utf-8")
            print(f"| {number} | {bug.name} | `{bug.path}` | {'caught (fail)' if caught else '**SURVIVED**'} |")
            problems += 0 if caught else 1
    print(f"\n{len(BUGS) - problems}/{len(BUGS)} planted bugs caught")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
