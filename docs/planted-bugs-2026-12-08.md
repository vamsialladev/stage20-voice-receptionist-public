# Planted bugs for the emergency fixes (decisions 20 and 21), 2026-12-08

> `python scripts/planted_bugs.py` copies the repository to a temporary folder. It breaks one part of a fix at a
> time and runs `tests/test_emergency_fix.py` and `tests/test_fail_safe.py`, which must fail every time. CI runs it
> on every pull request. The repository itself is never changed.

## Decision 20 (bugs 1–14)

The first run caught 13 of 14. **Bug 14 survived:** a low-confidence turn whose reply already said the safety line
could say it twice, and no test checked that. I added a test (now `test_the_safety_line_is_not_added_twice`), and
the second run caught all 14.

## Decision 21 (bugs 15–28)

Bug 2 now removes both decision 20's cues and decision 21's signal list. The cues are a subset of the list, so
removing them alone changes nothing a test can see.

The first run caught 27 of 28. **Bug 28 survived:** without the leading word boundary, the signal list matches
inside longer words ("stab" in "establishment"), and no test had such a word. I added "Is this a family
establishment?" to the common hotel phrases that must stay out of the list. The second run caught all 28. The
list after both runs:

| # | Planted bug | File |
|---|---|---|
| 1 | only the final pass is checked | `src/voicedesk/router.py` |
| 2 | no voice-line cues or signal list | `src/voicedesk/router.py` |
| 3 | router ignores the other pass | `src/voicedesk/router.py` |
| 4 | dialog drops the other pass | `src/voicedesk/dialog.py` |
| 5 | speech-to-text forgets the first pass | `src/voicedesk/stt.py` |
| 6 | call simulator drops the other pass | `src/voicedesk/callsim.py` |
| 7 | emergency checked after 'unclear' | `src/voicedesk/router.py` |
| 8 | off-topic reply without the line | `src/voicedesk/dialog.py` |
| 9 | first 'didn't catch that' without the line | `src/voicedesk/dialog.py` |
| 10 | 'no information' without the line | `src/voicedesk/dialog.py` |
| 11 | low confidence ignored | `src/voicedesk/dialog.py` |
| 12 | blocked answer without the line | `src/voicedesk/dialog.py` |
| 13 | empty answer is silent again | `src/voicedesk/dialog.py` |
| 14 | safety line said twice | `src/voicedesk/dialog.py` |
| 15 | opening line after the welcome | `src/voicedesk/dialog.py` |
| 16 | call simulator skips the opening line | `src/voicedesk/callsim.py` |
| 17 | unsure question answered from the documents | `src/voicedesk/dialog.py` |
| 18 | off-topic not gated when unsure | `src/voicedesk/dialog.py` |
| 19 | no check before quoting | `src/voicedesk/dialog.py` |
| 20 | check before quoting needs no words at all | `src/voicedesk/knowledge.py` |
| 21 | two unclear turns don't alert staff | `src/voicedesk/dialog.py` |
| 22 | answers again after a safety concern | `src/voicedesk/dialog.py` |
| 23 | emergency route doesn't stop later quotes | `src/voicedesk/dialog.py` |
| 24 | fail-safe alerts nobody | `src/voicedesk/dialog.py` |
| 25 | fail-safe reply without 911 | `src/voicedesk/dialog.py` |
| 26 | signal list off | `src/voicedesk/router.py` |
| 27 | signal list without accent folding | `src/voicedesk/router.py` |
| 28 | signal list matches inside words | `src/voicedesk/router.py` |

The result of the run after the fix is in the CI artifact `planted-bugs.txt` and in verification log row 26.

**Decision 22 (layer log).** The first run reported bug 1 as **NOT APPLIED** (27/28). The new reporting function
`emergency_matches` repeated the exact loop text that bug 1 rewrites, so the script refused to guess which copy to
break, as designed. I renamed the loop variable in the new function. The re-run caught all 28.
