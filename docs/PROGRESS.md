# Progress

Tracks the work in `FINISH_SPEC.md`: what is done, what is next, open questions, and every dollar spent.

## Done

### Phase 0: baseline (Dec 5 2026)
- On branch `v2`, in sync with `origin/v2`. Only untracked file: `FINISH_SPEC.md`.
- `.venv/` and `.env` are not tracked on `v2` (`.venv/` is still tracked on the old `main`; the merge in Phase 5 removes it).
- Unit tests: 145 passed before any change.
- Secret scan: gitleaks 8.30.1 over all 24 commits on every branch found **no leaks**. A manual check agrees: `google-credentials.json` and `.env` were never committed (the "removed secrets" commits only edited `.gitignore`). Nothing needs rotating.
- Keys (gate H1): OpenAI and Deepgram keys work. **The Twilio auth token in `.env` is rejected** (401; it is 15 characters, real tokens are 32). Not needed until Phase 3.

### Phase 1: eval errors fixed (Dec 5 2026)
What happened on Nov 5: in the 19:05 dry run every call died right after the greeting. The recordings show it: in S003 the caller spoke four times over almost two minutes and the agent never answered; S001 and S004 died on the simulated caller's own speech request (`ReadError`, then `ReadTimeout` after 15 s with no bytes back from Deepgram).

Causes, and fixes:
1. **Agent stuck after a failed sentence.** When a TTS request failed, the agent still waited for Twilio to confirm that sentence had played, which never happens for audio that was never sent, so it believed it was still talking and ignored the caller. Fixed in the Nov 5 commit `18a8656`, but with no test for this exact case. Added `test_agent_recovers_after_tts_timeout`; checked that it fails when that fix is removed.
2. **Caller and agent shared one connection pool**, so one Deepgram stall hit both sides at once. The simulated caller now has its own HTTP client and OpenAI client (`evals/run.py`).
3. **No retry for the simulated caller's speech**, so one stalled request ended the whole call. Added `caller_speech()` in `evals/harness.py`: up to 4 attempts with exponential backoff (0.5 s, 1 s, 2 s), only for network errors, 429 and 5xx. Retries are only in the simulated caller; the agent gets none from the eval.
4. Regression tests with a real local server that accepts a request and never answers: one reproduces the `ReadTimeout`, one shows the retry recovering.

Acceptance: dry run `dry-20261205-191758`: 3/3 calls, **0 errors**, slot accuracy 94.7%, completion 100%, latency p50 975 ms / p95 2298 ms (caller side). 150 unit tests pass.

### Public web page (Dec 5 2026)
Owner asked for an app; agreed on a simple public page instead of a mobile app. `/` shows the number with tap to call and how each caller type uses it; restaurants can book online through the same booking and matching code as the phone agent. See README.

### Phase 2: evals (done Dec 7 2026)
- Smoke run 1 (Dec 5, `smoke-20261205-192256`): 19 of 20 calls finished, then the run **hung for two days** on call S082 and was killed; its results were only in memory and were lost. Cause: Deepgram stopped reading audio, every send to it then waited forever inside the call loop (the call froze right after the greeting), and the cleanup blocked on the same connection while `asyncio.wait_for` waited without limit for the cancelled session. Fixed in the product (send and close time limits, one reconnect, then a voicemail fallback) and in the harness (`settle()` with `asyncio.wait`, a per-call watchdog, results written to `results.jsonl` as each call finishes). Regression tests for each.
- From that run's database: S034 (restaurant, cafe noise, mumbling) failed because the house number "162" was misheard many ways and the agent read back a wrong address ten times without changing approach.
- Latency: the LLM's first token is the largest stage (about 530 ms median). Moved the per-call details to the end of the system prompt so OpenAI's prompt cache covers the shared instructions from the first turn of every call (measured 360 ms cached vs 514 ms uncached).

- Smoke run 2 (Dec 7, `smoke-20261207-192849`), before the turn-taking fixes: classification 95%, slot accuracy 89.2%, completion 95%, latency p50 1055 ms / p95 2196 ms (server), barge-in 71% (5 of 7), cost $0.061 per call, 1 errored call. One line per failure category:
  - **S082 stuck (both runs):** kitchen clatter longer than a 20 ms frame crashed the simulated line's noise generator, so no audio ever reached the agent. Eval bug, fixed in `evals/audio.py`; the harness now fails fast if the line dies.
  - **Shelter address missing (3 of 5):** the model skipped it despite the prompt. `update_shelter` now refuses to save a new shelter without a name and street address.
  - **Barge-in "failures" (2 of 7):** the harness fetched the interjection audio only at the moment to cut in, so short agent sentences had finished before the caller spoke. Eval measurement bug: audio is now prepared in advance and only real interruptions count. Separately, barge-in now clears Twilio's audio before the reply's bookkeeping.
  - **Business name:** one never asked (Spanish call), now enforced in `log_donation` for new restaurants; one misheard in cafe noise ("Harlan Cichen"); one written as "Freshbowl" for "Fresh Bowl" (strict scorer, left as is).
  - **False starts:** 41% of agent replies in smoke run 1 were cancelled before any audio because the caller was mid-sentence. Turns are now undone and merged (see commit "Keep a caller's sentence together").

- Smoke run 3 (Dec 7, `smoke-20261207-194440`), after the fixes above: **not usable as a measurement.** The home internet dropped after the 4th call (DNS lookups failed: "nodename nor servname provided"), so 16 of 20 calls hit connection errors. The 4 calls before the outage all completed with every field right. Useful side result: when OpenAI or Deepgram could not be reached mid-call, the agent apologised and fell back to voicemail instead of hanging, and the watchdog never fired. Its numbers are left out of every summary.
- Also added: a new restaurant can't be saved without a business name; the "trouble hearing you" line is now said in Spanish on Spanish calls.
- Before the full run: fixed a real race found by a flaky test (the caller's line was saved before the reply started, so for a moment a caller who resumed talking wasn't treated as interrupting); the runner now pauses during internet outages and has a `--max-cost` cap; Twilio voice is priced at the toll-free rate.

**Full run (Dec 7, `full-20261207-201916`), the Phase 2 result.** 100 calls, 1 errored (a call that hit the 5 minute limit), 0 reruns for outages, $6.44 real spend.

| Metric | Result | Target | Met? |
|---|---|---|---|
| Caller classification | 100% | | |
| Slot accuracy | 92.1% (593/644) | | |
| Task completion | 95% (English 97.5% of 81, Spanish 84.2% of 19) | | |
| Latency median, caller side | 936 ms | under 800 ms | no |
| Latency p95, caller side | 2,048 ms | under 1.5 s | no |
| Barge-in success | 91.3% of 23, median 521 ms to go quiet | | |
| Errored calls | 1 | 0 (spec checklist) | no |
| Cost per call | $0.10 (about 2 minutes, incl. Twilio toll-free estimate) | | |

Latency by stage (median): STT 180 ms, endpointing 45 ms, LLM first token 490 ms, TTS first byte 146 ms. 32% of replies under 800 ms, 85% under 1.5 s.

The 5 failures were all shelters:
- **S048, S085 (Spanish):** speech-to-text mangled an English shelter name ("St. Mark's Pantry" heard as "FT Max Pantry"); the agent read it back five or more times and never saved. S048 hit the time limit (the one errored call).
- **S058 (Spanish, cafe noise, mumbling):** collected and confirmed everything except the name; the save was rejected for the missing name and the caller hung up before it could be asked.
- **S091, S098 (English):** the save was rejected for the missing address; the agent asked for it, then told the caller "I updated your details" **without saving again**. The worst kind of failure, because the caller is told something false.

Fixes (commit "Fix the shelter call failures found by the full eval"): ask a new shelter's name and address first; after a spelling attempt or three corrections, save the best version with an "UNCONFIRMED" note; a rejected save says "NOT SAVED ... call the tool again"; the prompt forbids saying something is saved unless the tool returned ok. Rerun of just those 5 calls (`only-20261207-205428`, $0.41): S048, S085, S091, S098 now 7/7 fields; S058 now saves a record but with the name and street garbled (4/7), and hit the time limit after asking for spellings many times. Spelled-out letters in noisy Spanish audio are a known limit of the speech-to-text.

Other misses worth knowing: restaurant business name 88.6% and address 90% (misheard names like "Greenleaf Deaddy" in Spanish calls); volunteer neighborhoods 88% ("Bethdy" for Bed-Stuy).

### Phase 3: live calls (Dec 7 2026, evening)
Setup: server on the laptop (port 8001, because another project was using 8000), a Cloudflare quick tunnel, and the number's voice webhook pointed at the tunnel with the owner's OK. Texting stayed off. Five calls from real phones, about $0.43 in total:

| Call | Type | Result | Notes |
|---|---|---|---|
| 1 | Restaurant | Pickup booked, every detail right after one correction (162 heard as 152) | Booked 4 to 6 PM **today** at 9:15 PM, a window already over (fixed, see below) |
| 2 | Volunteer | Saved: Park Slope, Mon and Tue 10:00 to 16:00, has a car | Same phone as call 1, so it was greeted as the restaurant; switched as soon as told. Answered "how does HungerCue work?" |
| 3 | Restaurant with interruptions | Pickup booked; talking over the agent with "make it 40" stopped it and changed the quantity | Phone audio garbled "Fresh Bowl" and "four and six PM" ("four and six a."), so it read back and booked 4 to 6 AM, and the caller said yes |
| 4 | Volunteer in a noisy room | Saved, but with messy hours and neighbourhood; background talk triggered many interruptions | The agent offered a transfer, the caller talked over it, so no transfer happened, yet the call was saved as "transferred" (fixed) |
| 5 | Volunteer (another phone) | Saved: Sat and Sun 9 to 5, has a car | Heard "New Jersey or Jersey City" as "New Jersey City", outside the service area |

Latency over 48 live replies (server side, so the phone network adds a little on top): **1,115 ms median, 2,122 ms p95**. Stages: speech-to-text 172 ms, endpointing 56 ms, LLM first token 544 ms, text-to-speech 166 ms. That's about 150 ms slower than the eval median, mostly a slower LLM first token.

Fixes from these calls (commit "Fix problems found on the first live test calls"): `log_donation` refuses a window that has already ended and tells the model the current time; the prompt asks "morning or afternoon?" for early times; a cancelled transfer no longer marks the call "transferred". Evals now run at a fixed simulated 9 AM so this check doesn't depend on the hour they're started. `scripts/seed_demo.py` loads made-up shelters and volunteers (555-01xx numbers) so demo bookings can be matched; neither live pickup matched because of the wrong times above.

The number's voice webhook still points at the tunnel. It was `https://hungercue-voice-ai.onrender.com/voice` before; restore it or leave it, owner's choice (the tunnel address stops working when the laptop session ends).

### Phase 4: CI (Dec 7 2026)
Repository secrets `OPENAI_API_KEY` and `DEEPGRAM_API_KEY` added by the owner. On pull request #1 both jobs passed: unit tests, and the 20-call smoke eval on GitHub's machines (slot accuracy 93.1%, completion 100%, latency median 967 ms), compared against `evals/baseline-smoke.json`.

### Phase 5: merge (Dec 7 2026)
Owner approved. Tagged the old Flask app as `v1-flask` (commit 273d28f), then merged pull request #1 into `main` (merge commit 957e97a). GitHub's default branch `main` now shows v2; `.venv` and `.env` are not tracked.

### After the merge (Dec 7 2026)
Fixes from live calls 5 and 6: `update_volunteer` now needs `confirmed_by_caller=true` (the agent must read the details back first, as for donations), and refuses places outside New York City such as New Jersey or Jersey City, while still accepting Long Island City and misheard NYC names. Checked with 4 simulated volunteer calls (`only-20261207-222620`, $0.24): all 4 completed and all read the details back before saving.

### Phone web app (Dec 7 2026)
Added `/app`, an installable web app for phones: restaurants post donations and follow their status, shelters update capacity, needs and hours, volunteers set availability and accept, pass on or complete their offered pickup. It uses the same booking, matching and follow-up code as the phone line. Sign-in is phone number and password (scrypt hashes, HMAC-signed cookies, form tokens, rate limits). Accounts for numbers that already have records wait for coordinator approval on the dashboard. Checked in the browser at phone size: sign-up, a donation matched to a demo shelter and volunteer, the waiting page, and the volunteer accepting the offer.

Also archived the old `hunger-cue-agent` repository on GitHub (owner's choice).

Then redesigned it at the owner's request: each role now has two tabs at the bottom of the screen (for example a volunteer's Pickups and Availability), pickup cards show the route from restaurant to shelter, choices are tap-to-toggle chips and switches, times read "Tomorrow · 3 – 5 PM", and light and dark themes were both checked at phone size.

Then gave it the "market fresh" colours the owner picked (cream, forest green, tomato orange, solid role tiles) and dropped dark mode, so it looks the same on every phone. Added five phone screenshots to the README, taken from a separate demo database with made-up people only. Fixed a sign-in bug found while taking them: a cookie from a deleted account could open a newer account that reused the same number. Cookies older than their account are now refused, with a test.

## Next
- Phase 6 (optional): host on Fly.io only when someone needs the number to work around the clock (owner's call, Dec 7: not yet).
- Biggest known gap: latency. The LLM's first token (490 ms median) alone is over half the 800 ms budget.

## Open questions
- Twilio credentials fixed Dec 7 2026 (account active). Before any change, the number +1 (888) 958-3920 had: voice webhook `POST https://hungercue-voice-ai.onrender.com/voice` (the old v1 deployment), SMS webhook `POST https://demo.twilio.com/welcome/sms/reply/` (Twilio's placeholder). Restore these values if the live-call test is undone.
- Should `FINISH_SPEC.md` be committed? It mentions resume plans and the repo is public, so it is left untracked for now.

## Spend

| Date | What | Cost |
|---|---|---|
| Nov 5 2026 | 5 dry runs (OpenAI + Deepgram) | $0.78 |
| Dec 5 2026 | 2 dry runs | $0.49 |
| Dec 5 2026 | Smoke run 1 (19 calls done, then hung; results lost) | about $1.70 |
| Dec 5 2026 | LLM latency measurement (7 requests) | under $0.01 |
| Dec 7 2026 | Smoke run 2 | $1.48 |
| Dec 7 2026 | Smoke run 3 (spoiled by an internet outage) | $0.58 |
| Dec 7 2026 | Full 100-call run | $6.44 |
| Dec 7 2026 | Rerun of the 5 failed calls after fixes | $0.41 |
| Dec 7 2026 | 5 live test calls (Twilio, OpenAI, Deepgram) | about $0.43 |
| Dec 7 2026 | CI smoke eval on pull request #1 (GitHub) | about $1.06 |
| Dec 7 2026 | 4 volunteer calls to check the read-back fix | $0.24 |
| **Eval total** | | **about $13.60 at most** (owner approved up to $15 for Phase 2 on Dec 5) |
| Before v2 | Twilio (reported by owner, about $30; breakdown not checked because the token is invalid) | about $30 |

Rows before Dec 7 counted the agent cost including an estimate of Twilio's per-minute charge, which evals never pay, so they are upper bounds (smoke run 2 really cost about $1.06). From Dec 7 the runner counts real spend only and `--max-cost` stops new calls at a limit. Measured eval cost was about $0.09 per call (agent $0.075 plus simulated caller $0.016): about $1.80 per smoke run and $9 per full run, more than the $3 estimate in `FINISH_SPEC.md`.
