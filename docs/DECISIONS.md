# Decisions

Small decisions made while finishing v2, one line of reasoning each.

- **Dec 5 2026. The simulated caller gets its own HTTP and OpenAI clients.** The system under test should never share a connection pool with the test driver, or a problem on one side looks like a failure of the other.
- **Dec 5 2026. Retries live only in the simulated caller, at the whole-utterance level.** The caller's audio is downloaded in full before it plays, so retrying can't make it repeat half a sentence; the agent must handle failures by itself, which is what the eval measures.
- **Dec 5 2026. Only network errors, 429 and 5xx are retried.** A 400 or 401 means a bug or a wrong key, and retrying would only hide it.
- **Dec 5 2026. Timeouts were not raised.** The 15 s read timeout is already far longer than a normal Aura response (about 170 ms to the first byte); the Nov 5 failures were stalls, not slow-but-working responses.
- **Dec 5 2026. `FINISH_SPEC.md` left uncommitted.** It discusses resume wording and the repo is public; the owner decides.
