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

## Next
- Phase 2: smoke eval (20 calls), fix the biggest failure pattern, up to 3 iterations, then the full 100. **Waiting on gate H3 (spend approval).**
- Biggest known gap: latency. Median is about 1.0 s against an 800 ms target; the LLM's first token (about 520 ms) is the largest stage.

## Open questions
- Twilio auth token in `.env` is invalid; needed before live calls (Phase 3).
- Should there be a public web page or app as well as the phone line? `SPEC.md` has only the phone line and the coordinator dashboard.
- Should `FINISH_SPEC.md` be committed? It mentions resume plans and the repo is public, so it is left untracked for now.

## Spend

| Date | What | Cost |
|---|---|---|
| Nov 5 2026 | 5 dry runs (OpenAI + Deepgram) | $0.78 |
| Dec 5 2026 | 2 dry runs | $0.49 |
| **Eval total** | | **$1.27** of the $25 cap |
| Before v2 | Twilio (reported by owner, about $30; breakdown not checked because the token is invalid) | about $30 |

Measured eval cost is about $0.09 per call (agent $0.075 plus simulated caller $0.016): about $1.80 per smoke run and $9 per full run, more than the $3 estimate in `FINISH_SPEC.md`.
