# Interview notes

Plain-English answers to the common interview questions about this project. Numbers come from the full 100-call eval on Dec 7 2026 (`evals/results/full-20261207-201916/report.md`).

## 1. What happens from the moment someone dials until they hear the first word?

1. Twilio answers the toll-free number and sends an HTTP POST to `/voice`. The server checks Twilio's signature (so nobody else can fake a call), then answers with a short piece of XML, called TwiML. It tells Twilio: play the recording notice, then open a two-way audio WebSocket to `/media`.
2. Twilio opens the WebSocket and sends a `start` message with the call ID and the caller's number.
3. `CallSession.on_start` looks the number up. A returning restaurant gets greeted by name ("Is this another pickup from Sunrise Bagels on 112th?"). It builds the system prompt, opens a streaming connection to Deepgram for speech-to-text, and starts the greeting.
4. The greeting text goes to Deepgram Aura text-to-speech. We ask for 8 kHz mu-law, the exact format Twilio plays, so the audio bytes go straight from Deepgram to Twilio with no conversion. The first chunk is forwarded as soon as it arrives, about 170 ms after the request.

## 2. How does barge-in work, and how does the agent know what the caller actually heard?

- Each call runs a few concurrent asyncio tasks: one handles incoming audio, one reads transcripts, one is the agent's current reply.
- Every incoming 20 ms audio frame goes through the Silero voice activity detector. If it hears the caller start speaking while the agent is talking, that's a barge-in. The reply task is cancelled, which also stops the LLM stream and any TTS requests in flight, and Twilio gets a `clear` message that throws away audio it has queued but not yet played.
- **What was heard:** the LLM usually finishes writing long before the audio finishes playing, so its history claims it said everything. After each sentence we send Twilio a "mark", and Twilio echoes it back once the audio before it has actually played. On a barge-in, sentences whose mark came back were heard; the rest were not. The model gets a note: "They only heard X. They did NOT hear Y."
- **False starts:** we start replying after 224 ms of silence, which also fires at ordinary mid-sentence pauses. In one smoke run, 41% of replies were cancelled before making a sound. If the caller resumes before any audio went out, the turn is undone, and their two fragments are joined into one message, so the model sees "It's one sixty two Graham Avenue" instead of two scraps.
- Eval barge-in success rate: 91.3% of 23 interruptions; median 521 ms from the caller starting to talk to the agent going quiet.

## 3. Why stream everything, and where does each millisecond go?

A batch pipeline (record, then transcribe, then think, then speak) adds every stage's full time together. Streaming overlaps them: Deepgram transcribes while the caller is still talking, and TTS starts on the first sentence while the LLM is still writing the second.

Each reply logs every stage to the `turns` table. Medians from the 100-call eval (836 replies):

| Stage | Median | Notes |
|---|---|---|
| Endpointing (deciding the caller stopped) | 45 ms | VAD silence of 224 ms; at the first short pause we ask Deepgram to finalize, so the transcript is ready when we decide |
| Speech-to-text final | 180 ms | |
| LLM first token | 490 ms | the biggest stage; prompt caching saves about 150 ms when the prompt's start matches an earlier request, so per-call details go at the end of the prompt |
| TTS first byte | 146 ms | |
| Voice-to-voice, as the caller hears it | 936 ms median, 2,048 ms p95 | target was 800 ms / 1.5 s: missed. 32% of replies were under 800 ms, 85% under 1.5 s |

Honest answer on the miss: the LLM's first token alone is over half the budget. Next steps would be a smaller or faster model for simple turns, sending the reply to TTS at the first comma (already done) and starting the LLM request on a likely end of turn before the silence timer finishes, then throwing it away if the caller keeps talking.

## 4. What caused the Nov 5 eval failures and how did you fix them?

Two separate problems, found by reading the recordings and the eval database rather than guessing:

1. **Nov 5:** every call died after the greeting with `ReadError` or `ReadTimeout`. A Deepgram TTS request stalled, and the agent and the simulated caller shared one connection pool, so both sides were hit. The agent also waited forever for Twilio to confirm a sentence that never had any audio. Fixes: separate clients for the simulated caller, retries with exponential backoff in the simulated caller only, and no waiting on marks for silent sentences. Regression tests use a local server that accepts a request and never answers.
2. **Dec 5:** the first smoke run hung for two days on one call. Deepgram stopped reading audio, so `await ws.send()` blocked forever inside the call's main loop: no transcripts, no barge-in. Then the cleanup blocked on the same connection, and `asyncio.wait_for` waited, with no limit, for the cancelled session. Fixes: 1 s send and 2 s close limits on Deepgram, one reconnect and then a voicemail fallback, `asyncio.wait`-based shutdown in the harness, a per-call watchdog, and results saved as each call finishes.

3. **Dec 7, smoke run 2:** one call (S082) got stuck in both runs. It was the simulator, not the agent: kitchen clatter sounds longer than one 20 ms audio frame crashed the noise generator, which killed the simulated phone line, so the agent never heard a word. Fixed the generator, and the harness now fails a call immediately if its line dies.
4. **Dec 7, smoke run 3:** the home internet dropped after 4 calls and 16 calls failed to even look up api.openai.com. That measures the Wi-Fi, not the agent, so that run isn't counted. The runner now checks the connection every 5 seconds, pauses new calls while it is down, reruns any call that overlapped an outage (keeping both attempts on disk and counting reruns in the report), and has a `--max-cost` spending cap.

Lesson: every await on a network resource needs a time limit, including the ones in cleanup code.

**A race found by a flaky test.** A test that merges a caller's two sentence fragments failed about one time in four. The cause was real: when a turn started, the caller's line was saved to the database *before* the reply task was created. During that write the agent counted as "not busy", so if the caller started talking again right then, it wasn't treated as an interruption and the agent talked over them. The fix starts the reply first and saves the line alongside it. That also takes a database write out of every reply's latency. A new test with a deliberately slow database fails on the old code and passes on the new.

## 5. How does the eval score a call, and why no LLM judge?

Results of the full run: 100% caller classification, 92.1% of fields right, 95% task completion (97.5% English, 84.2% Spanish). All 5 failures were shelters; reading those transcripts led to four fixes (see `docs/PROGRESS.md`), and a rerun of just those 5 calls got 4 of them fully right.

- 100 fixed scenarios (50 restaurants, 25 shelters, 25 volunteers) with ground-truth facts and conditions: noise, mumbling, Spanish, interruptions, topic changes, returning callers.
- An LLM plays the caller from the facts, Aura voices it, noise is mixed in, and the audio streams through the real pipeline in real time. A fake Twilio plays the agent's audio at real speed and echoes marks like the real one.
- After the call, the database is compared field by field with exact rules: the quantity number must appear, the time must equal "18:00", the address must have the right house number and street, the dietary restrictions must match exactly.
- **Why no LLM judge:** a deterministic rule gives the same score every time, can be traced to the exact field that was wrong, and can't be talked into a pass. An LLM judge would add cost, noise between runs, and its own mistakes.

## 6. Greedy vs Hungarian matching: when does greedy fail?

- Each donation/shelter/volunteer combination gets a score: food fit plus time overlap, minus travel time. Hard rules (pork to a halal shelter, no room, volunteer unavailable) rule pairs out entirely.
- **Greedy:** each donation takes the best pair available right now. Instant, which is right for a live call.
- **Where it fails:** donation A comes first and takes Ana, who happens to be the only volunteer free for donation B's evening window. Ben could have done A, a little farther away. Greedy strands B; the Hungarian algorithm (`scipy.optimize.linear_sum_assignment`) solves the whole day's batch at once, gives A to Ben and B to Ana, and serves both. There's a test for exactly that case (`test_hungarian_beats_greedy_when_greedy_is_short_sighted`).

## 7. What would you change to handle 1,000 calls a day?

1,000 a day is about one call a minute on average, with peaks of maybe 10 at once. That's not a lot of load; the changes are about reliability more than scale.

- Run 2 or more server instances behind the load balancer, since one crash shouldn't drop every live call. Call state already lives in Redis, and the data in Postgres.
- Move the web form's rate limit and the SMS follow-up sweeper's state to Redis (they're in memory now and assume one server).
- Alerts on the per-stage latency logs and on reconnect and voicemail-fallback counts, so a provider having a bad day is noticed.
- Provider fallbacks: a second TTS voice provider, and a second LLM, for when one is down.
- A queue for matching and SMS, so a burst of donations doesn't slow down live calls.
- Cost: about $0.10 per call (calls average about 2 minutes; Twilio toll-free minutes are about a third of it), so 1,000 calls is about $100 a day.

## 8. How does sign-in work on the web app, and what stops someone taking over another person's account?

- **Passwords:** stored as scrypt hashes with a random salt (`hungercue/app/security.py`). scrypt costs about 50 ms and 16 MB per guess, which is nothing at sign-in but makes cracking a stolen database slow. The hash runs on a worker thread so a sign-in doesn't stall live calls on the same server.
- **Staying signed in:** the cookie is `account id . issue time . HMAC signature`. Change the id and the signature no longer matches; only the server has `SECRET_KEY`. It's HttpOnly, SameSite=Lax, Secure over https, and expires after 30 days. Deleting the account (a coordinator rejecting it) makes the cookie useless, because every request looks the account up again.
- **CSRF:** every form has a hidden token, an HMAC of the visitor's own cookie, and POSTs must come from our own origin. Another website can make a browser send our cookie, but can't read the token.
- **Guessing:** 10 sign-in tries per 15 minutes, per connection and per phone number. An unknown number still runs a full password check, so the response time doesn't reveal which numbers have accounts.
- **Claiming someone else's records:** nothing proves a phone number belongs to the person typing it (texting a code needs toll-free verification, which is pending). So if the number already has records, the account waits for a coordinator, who calls the number back and approves it on the dashboard. A brand-new number has no records, so it can start straight away.
- **Who can act on a pickup:** a volunteer can only accept, pass or complete a pickup assigned to them and in the right state. "Not yours" and "doesn't exist" give the same 404, so ids can't be probed.

