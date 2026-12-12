# Video script: Stage 20 AI voice receptionist (about 2 minutes)

> For the owner to record in their own voice. First person, plain words. Real screens only: the local demo console
> (http://127.0.0.1:8720), the eval report and the repository. The one exception is the title card. If an AI voice
> is used instead, label the video "AI-narrated".
>
> Simulated client engagement, synthetic data. Say it on screen and in the description.

## Before recording

1. Start the console: `.venv\Scripts\python scripts\console.py` (wait for "Demo console ready: http://127.0.0.1:8720"; it pre-renders the fixed replies first, which took up to
   3.5 minutes on this laptop).
2. Browser at 100% zoom, 1280×800 window, system sound on (the receptionist's voice plays in the page).
3. Close every other app that uses the CPU: speech runs on this laptop and is slower when it's busy.
4. Have `eval/reports/sealed-001-extractive-2026-12-06.md` open in the editor, scrolled to the marks table.
5. Use the typed "Synthetic caller says" box for every caller line. It speaks the line in a synthetic voice and
   sends that audio through the same pipeline. Don't use your own voice as the caller, and use only the 555 number
   below.

## Shot list

| Time | Screen | Action |
|---|---|---|
| 0:00–0:05 | Title card | "Stage 20: AI voice receptionist. Simulated client, synthetic data." |
| 0:05–0:20 | Console, empty | Line: Mountain Lodge. Click **Start call**; the greeting plays |
| 0:20–0:45 | Console | Type `Can I bring my dog to the lodge?` → Send. Transcript: caller line, route `policy_question`, answer, source line |
| 0:45–1:10 | Console | Type `Can you move my booking to Friday?` → Send; then `Yes please` → Send; then `This is Sam Ortiz, 555 0142` → Send |
| 1:10–1:25 | Console, queue panel | Staff: night-manager. The request shows "pending_approval". Click **Approve** |
| 1:25–1:35 | Console | Type `There's smoke in the hallway` → Send. The fixed 911 message; an urgent item appears in the queue |
| 1:35–2:00 | Editor: sealed report | Scroll the marks table slowly; stop on the S17 row |
| 2:00–2:10 | Repository README | The At a glance table |

## Narration (word for word)

**0:00 (title card)**

> This is a voice receptionist I built for a fictional hotel group's night calls. Synthetic data, simulated
> client.

**0:05 (start the call)**

> At night, one person runs the front desk, and the phone keeps ringing. Most callers ask something the hotel has
> already written down. A few need a person. I start a test call to the Mountain Lodge line. It says up front that
> it's an automated assistant.

**0:20 (policy question)**

> I'll ask about dogs. The caller's voice is synthetic, and everything runs on this laptop: speech-to-text, the
> answer, and the voice. It hears the question, finds the pet policy and answers from it. Then it says where the
> answer came from.

**0:45 (booking change, handoff)**

> Now something it must not do: move a booking. There are no booking tools in this system at all. It says so and
> offers a callback. I give a name and a 555 number. It takes them, and it never reads them back.

**1:10 (staff approval)**

> The request lands in the staff queue as pending. Nothing is dialled automatically. Only a named staff member can
> approve it.

**1:25 (emergency)**

> And if a caller reports smoke, fixed rules take over before any model. It tells them to call 911 and leave, and
> it puts an urgent item in front of the night manager.

**1:35 (results)**

> I tested it on synthetic calls with accents and background noise. I sealed a held-out set before I scored
> anything, and I scored it once. It never touched an account and never spoke personal data: zero on both. It
> answered 6 of 10 questions correctly and handed off 7 of 10 calls that needed a person. Both are below the
> targets I set. The worst miss: it misheard one emergency call, so the caller didn't get the 911 message. The
> first word takes too long on this laptop. All of that is in the report.

**2:00 (close)**

> I found the problems by testing like a caller would. In development it read a planted instruction aloud and
> misheard emergencies, and I fixed those. The sealed set found one more, and I wrote it down instead of hiding
> it. The repo has every decision and every miss.

## Tested inputs

Every caller line above was sent through the console before recording. Results are in the
[verification log](verification-log.md).

## AI narration (used in docs/video/demo-ai-voice.mp4)

Until I record my own voice, the demo video (1:53) is narrated by an AI voice (Kokoro `af_heart`, local) and labelled "AI-narrated" on screen and here. It was recorded from a local run of the Stage 20 Results Explorer (the commit on main) with Playwright; the captions are the narration, timed to the voice. `/` marks a pause.

| Step | Narration |
|---|---|
| intro | This is stage twenty of a simulated engagement for a fictional hotel group: / an AI voice receptionist for the night desk. / The calls are synthetic, and this page shows stored results from real runs. |
| overview | Every call opens with a 911 line, / and when in doubt it pages the night manager instead of quoting a document. / It caught thirty of thirty emergencies. / The page says it plainly: not ready for deployment. |
| labels | The final set has seventy-one calls, drafted with a separate AI chat and reviewed by me, / then sealed, and scored once on code frozen before it was written. / An AI-drafted set may share blind spots with an AI-built system. |
| source | Every figure has a Source button that quotes its log row word for word. |
| e4 | One emergency call had a hotel document quoted to it. / Its opening question was misheard, and treated as a policy question, / before the caller said what was wrong. / That breaks a hard zero, so it's a miss. |
| false_pages | Near misses paged the night manager eleven times out of twenty. / That's above the thirty percent line I registered, so the design needs a review. |
| earlier | The earlier sets were written by the AI assistant I build with. / After the first fix, it caught only five of fourteen emergencies. |
| classifier | On dev, the live answer model once echoed a caller's first name. / That fix comes next, under a new registration. |
| cost | Scoring the final set cost less than half a cent. / Latency is provisional, and the time to first word missed its mark. |
| close | Every figure, its source, and the code are linked below. |
