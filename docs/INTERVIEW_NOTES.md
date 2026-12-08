# Interview notes

Plain-English answers to the questions in `FINISH_SPEC.md` section 8. Numbers marked **[full eval]** are filled in from the final 100-call run.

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
- Eval barge-in success rate: **[full eval]**.

## 3. Why stream everything, and where does each millisecond go?

A batch pipeline (record, then transcribe, then think, then speak) adds every stage's full time together. Streaming overlaps them: Deepgram transcribes while the caller is still talking, and TTS starts on the first sentence while the LLM is still writing the second.

Each reply logs every stage to the `turns` table. Typical medians from the dry runs:

| Stage | Median | Notes |
|---|---|---|
| Endpointing (deciding the caller stopped) | about 80 ms | VAD silence of 224 ms; at the first short pause we ask Deepgram to finalize, so the transcript is ready when we decide |
| Speech-to-text final | about 150 ms | |
| LLM first token | about 530 ms | the biggest stage; prompt caching saves about 150 ms when the prompt's start matches an earlier request, so per-call details go at the end of the prompt |
| TTS first byte | about 170 ms | |
| Voice-to-voice, server side | about 1,000 ms median (dry runs); **[full eval]** | target was 800 ms |

## 4. What caused the Nov 5 eval failures and how did you fix them?

Two separate problems, found by reading the recordings and the eval database rather than guessing:

1. **Nov 5:** every call died after the greeting with `ReadError` or `ReadTimeout`. A Deepgram TTS request stalled, and the agent and the simulated caller shared one connection pool, so both sides were hit. The agent also waited forever for Twilio to confirm a sentence that never had any audio. Fixes: separate clients for the simulated caller, retries with exponential backoff in the simulated caller only, and no waiting on marks for silent sentences. Regression tests use a local server that accepts a request and never answers.
2. **Dec 5:** the first smoke run hung for two days on one call. Deepgram stopped reading audio, so `await ws.send()` blocked forever inside the call's main loop: no transcripts, no barge-in. Then the cleanup blocked on the same connection, and `asyncio.wait_for` waited, with no limit, for the cancelled session. Fixes: 1 s send and 2 s close limits on Deepgram, one reconnect and then a voicemail fallback, `asyncio.wait`-based shutdown in the harness, a per-call watchdog, and results saved as each call finishes.

Lesson: every await on a network resource needs a time limit, including the ones in cleanup code.

## 5. How does the eval score a call, and why no LLM judge?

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
- Cost: about **[full eval]** per call, so 1,000 calls is about **[full eval]** a day.
