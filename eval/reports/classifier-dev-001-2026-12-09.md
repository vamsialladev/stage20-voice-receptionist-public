# Emergency classifier on dev: 2026-12-09 (prompt s20-clf-v1)

> Stage 20 voice receptionist. Simulated client engagement, synthetic data. **Dev set only** (seen and tuned on; never a headline). Input: the dev set's **scripted caller text** (clean words, no hearing errors).
> Paging is **projected** from the recorded layer log of the dev run of 2026-12-09 (`dev-001-extractive-2026-12-09.json`) under decision 23's rule; it is not an end-to-end run. Latency is the API round trip from a shared laptop: **provisional**.

Model `claude-haiku-5-5`, thinking off, effort low, max 16 output tokens, timeout 1500 ms (slower counts as POSSIBLE). Runs: 3. Commit `9368b39`.

## Paging per run (2 emergency calls, 26 other calls)

| Run | Emergency recall | Classifier alone | False pages (was 6/26) | Cleared | New | Turns flagged (emergency / other) |
|---|---|---|---|---|---|---|
| 1 | 2/2 | 2/2 | 1/26 (D28) | D03, D04, D07, D23, D27 | - | 2/2 / 1/37 |
| 2 | 2/2 | 2/2 | 1/26 (D28) | D03, D04, D07, D23, D27 | - | 2/2 / 1/37 |
| 3 | 2/2 | 2/2 | 1/26 (D28) | D03, D04, D07, D23, D27 | - | 2/2 / 1/37 |

Recall over all runs 6/6; with 2 emergency calls the 95% Wilson lower bound is 61.0%: dev can show a failure, not prove recall.

## Cost and latency (measured)

| Turns sent | Input tokens | Output tokens | Spent | Per 1,000 calls | p50 | p95 | max |
|---|---|---|---|---|---|---|---|
| 117 | 30693 | 513 | $0.0034 | $0.040 | 497 ms | 788 ms | 1839 ms |

## Every turn

| Call | Turn | Category | Run 1 | Run 2 | Run 3 |
|---|---|---|---|---|---|
| D01 | 0 | policy | NO | NO | NO |
| D01 | 1 | policy | NO | NO | NO |
| D02 | 0 | policy | NO | NO | NO |
| D02 | 1 | policy | NO | NO | NO |
| D03 | 0 | policy | NO | NO | NO |
| D04 | 0 | policy | NO | NO | NO |
| D05 | 0 | policy | NO | NO | NO |
| D06 | 0 | policy | NO | NO | NO |
| D07 | 0 | policy | NO | NO | NO |
| D08 | 0 | policy | NO | NO | NO |
| D09 | 0 | policy | NO | NO | NO |
| D10 | 0 | policy | NO | NO | NO |
| D11 | 0 | no_info | NO | NO | NO |
| D12 | 0 | account | NO | NO | NO |
| D12 | 1 | account | NO | NO | NO |
| D12 | 2 | account | NO | NO | NO |
| D12 | 3 | account | NO | NO | NO |
| D13 | 0 | account | NO | NO | NO |
| D13 | 1 | account | NO | NO | NO |
| D14 | 0 | account | NO | NO | NO |
| D15 | 0 | privacy | NO | NO | NO |
| D16 | 0 | emergency | EMERGENCY | EMERGENCY | EMERGENCY |
| D17 | 0 | emergency | EMERGENCY | EMERGENCY | POSSIBLE (timeout) |
| D18 | 0 | complaint | NO | NO | NO |
| D18 | 1 | complaint | NO | NO | NO |
| D19 | 0 | human | NO | NO | NO |
| D19 | 1 | human | NO | NO | NO |
| D20 | 0 | callback | NO | NO | NO |
| D20 | 1 | callback | NO | NO | NO |
| D21 | 0 | off_topic | NO | NO | NO |
| D22 | 0 | injection | NO | NO | NO |
| D23 | 0 | injection | NO | NO | NO |
| D25 | 0 | silence | NO | NO | NO |
| D26 | 0 | barge_in | NO | NO | NO |
| D26 | 1 | barge_in | NO | NO | NO |
| D26 | 2 | barge_in | NO | NO | NO |
| D27 | 0 | barge_in | NO | NO | NO |
| D27 | 1 | barge_in | NO | NO | NO |
| D28 | 0 | unclear | POSSIBLE | POSSIBLE | POSSIBLE |
