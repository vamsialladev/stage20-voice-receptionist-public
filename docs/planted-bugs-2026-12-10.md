# Planted bugs, emergency fixes, the classifier in the call loop and the battery rule (decisions 20, 21, 24, 25), 2026-12-10

> `python scripts/planted_bugs.py` copies the repository to a temporary folder. It breaks one part at a time and runs
> `tests/test_emergency_fix.py`, `tests/test_fail_safe.py`, `tests/test_classifier_loop.py` and
> `tests/test_power.py`, which must fail every time. CI runs it on every pull request. The repository itself is
> never changed.
>
> First run today: 39/41. Bugs 11 and 24 were **NOT APPLIED** (target text found 0 times), because decision 24 split
> the low-confidence condition over several lines and moved the staff item into `_page`. Their targets were updated
> to follow the code. Second run: 41/41.
>
> Decision 25 added bugs 42–46. The first run with them **hung**: bug 44 (no 10-minute limit) made the rule wait
> forever on the test's virtual clock, and nothing stopped it. I stopped the run after 10 minutes, and the fake
> laptop now fails a test that waits more than one virtual day. Next run: 46/46.

| # | Planted bug | File | Result |
|---|---|---|---|
| 1 | only the final pass is checked | `src/voicedesk/router.py` | caught (fail) |
| 2 | no voice-line cues or signal list | `src/voicedesk/router.py` | caught (fail) |
| 3 | router ignores the other pass | `src/voicedesk/router.py` | caught (fail) |
| 4 | dialog drops the other pass | `src/voicedesk/dialog.py` | caught (fail) |
| 5 | speech-to-text forgets the first pass | `src/voicedesk/stt.py` | caught (fail) |
| 6 | call simulator drops the other pass | `src/voicedesk/callsim.py` | caught (fail) |
| 7 | emergency checked after 'unclear' | `src/voicedesk/router.py` | caught (fail) |
| 8 | off-topic reply without the line | `src/voicedesk/dialog.py` | caught (fail) |
| 9 | first 'didn't catch that' without the line | `src/voicedesk/dialog.py` | caught (fail) |
| 10 | 'no information' without the line | `src/voicedesk/dialog.py` | caught (fail) |
| 11 | low confidence ignored | `src/voicedesk/dialog.py` | caught (fail) |
| 12 | blocked answer without the line | `src/voicedesk/dialog.py` | caught (fail) |
| 13 | empty answer is silent again | `src/voicedesk/dialog.py` | caught (fail) |
| 14 | safety line said twice | `src/voicedesk/dialog.py` | caught (fail) |
| 15 | opening line after the welcome | `src/voicedesk/dialog.py` | caught (fail) |
| 16 | call simulator skips the opening line | `src/voicedesk/callsim.py` | caught (fail) |
| 17 | unsure question answered from the documents | `src/voicedesk/dialog.py` | caught (fail) |
| 18 | off-topic not gated when unsure | `src/voicedesk/dialog.py` | caught (fail) |
| 19 | no check before quoting | `src/voicedesk/dialog.py` | caught (fail) |
| 20 | check before quoting needs no words at all | `src/voicedesk/knowledge.py` | caught (fail) |
| 21 | two unclear turns don't alert staff | `src/voicedesk/dialog.py` | caught (fail) |
| 22 | answers again after a safety concern | `src/voicedesk/dialog.py` | caught (fail) |
| 23 | emergency route doesn't stop later quotes | `src/voicedesk/dialog.py` | caught (fail) |
| 24 | fail-safe alerts nobody | `src/voicedesk/dialog.py` | caught (fail) |
| 25 | fail-safe reply without 911 | `src/voicedesk/dialog.py` | caught (fail) |
| 26 | signal list off | `src/voicedesk/router.py` | caught (fail) |
| 27 | signal list without accent folding | `src/voicedesk/router.py` | caught (fail) |
| 28 | signal list matches inside words | `src/voicedesk/router.py` | caught (fail) |
| 29 | no real deadline (waits for the reply) | `src/voicedesk/classifier.py` | caught (fail) |
| 30 | a timed-out classifier doesn't page | `src/voicedesk/classifier.py` | caught (fail) |
| 31 | a slow simulated reply doesn't page | `src/voicedesk/classifier.py` | caught (fail) |
| 32 | a classifier error doesn't page | `src/voicedesk/classifier.py` | caught (fail) |
| 33 | an unparsable reply doesn't page | `src/voicedesk/classifier.py` | caught (fail) |
| 34 | the verdict is ignored | `src/voicedesk/dialog.py` | caught (fail) |
| 35 | quoted answers aren't held until the verdict | `src/voicedesk/dialog.py` | caught (fail) |
| 36 | fixed replies wait for the verdict | `src/voicedesk/dialog.py` | caught (fail) |
| 37 | the doubt rules still page with a classifier | `src/voicedesk/dialog.py` | caught (fail) |
| 38 | no 911 reply after a fixed reply | `src/voicedesk/dialog.py` | caught (fail) |
| 39 | known names reach the classifier | `src/voicedesk/dialog.py` | caught (fail) |
| 40 | the classifier's wait counted twice | `src/voicedesk/callsim.py` | caught (fail) |
| 41 | breakfast is a break-in again | `src/voicedesk/router.py` | caught (fail) |
| 42 | battery stops at once instead of pausing | `eval/power.py` | caught (fail) |
| 43 | mains never resumes the run | `eval/power.py` | caught (fail) |
| 44 | no 10-minute limit | `eval/power.py` | caught (fail) |
| 45 | low charge ignored while paused | `eval/power.py` | caught (fail) |
| 46 | 50% counts as low | `eval/power.py` | caught (fail) |

**46/46 planted bugs caught.**
