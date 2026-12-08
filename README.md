# HungerCue Voice v2

A real-time phone agent for food rescue in New York. A restaurant calls, talks
to the agent like they would to a dispatcher, and the call ends with a booked
pickup matched to a shelter and a volunteer, confirmed by text. Shelters and
volunteers call the same number to update their capacity and availability.

> **Status:** built and tested end to end in simulation: 229 automated tests (CI green) and a
> 100-call evaluation through the real speech and language services (results below), plus five live
> test calls from real phones on Dec 7 2026. Texting is built but **switched off until Twilio toll-free verification is
> approved**; texts are logged as "pending verification" until then.

## The app

Restaurants, shelters and volunteers can also use HungerCue from their phones at `/app`, instead of calling. It does the same jobs as the phone line and uses the same matching. These screens are from a local run with made-up data: a bakery posts bread, the matching picks a shelter and asks a volunteer, the volunteer says yes, and everyone sees the same pickup.

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/1-start.jpg" width="200" alt="Start screen: pick restaurant, shelter or volunteer"><br><sub><b>Start</b>: pick your role</sub></td>
    <td align="center"><img src="docs/screenshots/2-new-donation.jpg" width="200" alt="Restaurant posting a donation of bagels and bread"><br><sub><b>Restaurant</b>: post food</sub></td>
    <td align="center"><img src="docs/screenshots/3-restaurant-home.jpg" width="200" alt="Restaurant home showing the donation with a volunteer confirmed"><br><sub><b>Restaurant</b>: track it</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/4-volunteer-offer.jpg" width="200" alt="Volunteer being offered the pickup, with yes and not now buttons"><br><sub><b>Volunteer</b>: take the pickup</sub></td>
    <td align="center"><img src="docs/screenshots/5-shelter-home.jpg" width="200" alt="Shelter home showing capacity, needs and the delivery coming"><br><sub><b>Shelter</b>: see what's coming</sub></td>
    <td></td>
  </tr>
</table>

To try it yourself, see [Running it locally](#running-it-locally) and open http://127.0.0.1:8000/app. More detail in [Phone web app](#phone-web-app).

## How a call works

```mermaid
flowchart LR
    caller([Caller]) -- phone --> twilio[Twilio<br/>+1 888 958 3920]
    twilio -- "POST /voice" --> notice["Recording notice,<br/>then &lt;Connect&gt;&lt;Stream&gt;"]
    twilio <-- "WebSocket /media<br/>8 kHz mu-law, 20 ms frames" --> session

    subgraph server [FastAPI server, one CallSession per call]
        session[CallSession] --> vad[Silero VAD<br/>speech start/end]
        session --> stt[Deepgram Nova-3<br/>streaming STT]
        stt --> llm[GPT-4.1-mini<br/>streaming + tools]
        llm -- "sentence by sentence" --> tts[Deepgram Aura<br/>streaming TTS]
        tts --> session
        vad -- "caller talks over agent" --> bargein[cancel reply,<br/>send Twilio 'clear']
    end

    llm -- "log_donation" --> db[(Postgres:<br/>restaurants, shelters,<br/>volunteers, pickups, calls)]
    session -.-> redis[(Redis:<br/>live call state)]
    db --> match[Matching engine<br/>greedy + Hungarian]
    match --> sms[SMS follow-up<br/>offer, YES/NO, reminder]
    db --> sheets[Google Sheets<br/>coordinator log]
    db --> dash[Coordinator dashboard]
```

1. **Twilio** answers, plays a short recording notice, and opens a two-way audio WebSocket.
2. **Voice activity detection** (Silero, run with onnxruntime) tracks when the caller starts and stops talking.
3. **Deepgram** transcribes while the caller is still speaking and detects English or Spanish.
4. **GPT-4.1-mini** streams its reply and calls tools: `set_caller_type`, `log_donation` (only after reading the details back and hearing "yes"), `update_shelter`, `update_volunteer`, `transfer_to_human`, `take_voicemail`, `end_call`.
5. Each finished sentence goes straight to **Aura text-to-speech**, so the caller hears sentence one while sentence two is still being written.
6. **Barge-in:** if the caller talks over the agent, the reply is cancelled mid-stream, Twilio is told to drop queued audio, and the model is told exactly which sentences the caller actually heard (Twilio "marks" after every sentence report what has played).
7. After a booking, the **matching engine** picks a shelter and volunteer, the volunteer gets a "Reply YES" text, a NO or 15 minutes of silence passes it to the next-best volunteer, the restaurant gets a confirmation with the volunteer's name, and the volunteer gets a reminder 30 minutes before pickup.

Returning callers are recognised by phone number ("Hi, is this another pickup from Sunrise Bagels on 112th?"). Pressing 0 at any point reaches a person.

## Latency budget

Voice-to-voice latency = time from the caller finishing speaking to the first byte of the reply. Target: **under 800 ms median, under 1.5 s at p95**.

| Stage | Budget | How it's kept small |
|---|---|---|
| Endpointing (deciding they've finished) | 200 ms | VAD silence of 224 ms or Deepgram's 200 ms endpoint, whichever comes first, and only once every word is final |
| Speech-to-text | 100 ms | streaming: the transcript is ready as they stop |
| LLM first token | 300 ms | streaming, short prompts, one tool at a time |
| TTS first byte | 150 ms | streamed per sentence, first chunk cut early at a comma; mu-law 8 kHz straight from Aura, no conversion |
| Network | 50 ms | |

Every agent reply logs each stage to the `turns` table, so the dashboard shows where the time goes.

## Matching engine

For each donation *d*, every shelter *s* and volunteer *v* pair is scored:

    score(s, v) = w1·fit(d, s) + w2·overlap(d, s) − w3·dist(d, v) − w4·dist(v, s)

- **fit:** does the shelter need this kind of food (with synonyms, so "bagels" counts as bread), and does it have room?
- **overlap:** hours shared by the pickup window and the shelter's receiving hours.
- **dist:** estimated travel minutes (straight-line distance with a city detour factor; slower and with a wait for volunteers without a car).

Before scoring, **hard rules** rule pairs out entirely: dietary conflicts (pork to a halal shelter, nuts to a nut-free one), no overlap with receiving hours, a volunteer unavailable or already booked, or a shelter without room for at least half the food.

**Live matching is greedy** (best pair, instantly, right after the call). The dashboard's **Re-optimize** button batches the day's unconfirmed pickups and solves the assignment with the **Hungarian algorithm** (`scipy.optimize.linear_sum_assignment`). A test shows the case where greedy fails: an early donation grabs the only volunteer a later one could use, while Hungarian serves both.

## Evaluation

`evals/` replays 100 fixed scenarios (50 restaurants, 25 shelters, 25 volunteers; Spanish speakers, returning callers, kitchen, street and cafe noise, mumbling, interruptions, topic changes). An LLM plays each caller from a fact sheet, Aura voices it in varied voices, and the audio goes through the **real pipeline in real time**. A simulated Twilio plays the agent's audio and echoes marks the way the real one does. No phone calls are made.

```bash
.venv/bin/python -m evals.run --suite dry     # 3 calls, one of each caller type
.venv/bin/python -m evals.run --suite smoke   # 20 calls (CI runs this on every pull request)
.venv/bin/python -m evals.run --suite full    # all 100
.venv/bin/python -m evals.run --suite full --only S048,S091   # just these calls, to check a fix
```

`--max-cost 8` stops starting new calls once a run has spent $8. If the internet drops, the runner pauses new calls until it's back and reruns any call that overlapped the outage (both attempts are kept, and the report counts reruns).

Each run writes `metrics.json`, `results.json` and `report.md` under `evals/results/`.

Results of the full 100-call run on Dec 7 2026 (`evals/results/full-20261207-201916/report.md`):

| Metric | Result | Target |
|---|---|---|
| Caller classification accuracy | 100% | |
| Slot accuracy (items, quantity, time, address, ...) | 92.1% (593 of 644 fields) | |
| Task completion | 95% (97.5% of 81 English calls, 84.2% of 19 Spanish calls) | |
| Voice-to-voice latency, median / p95 (as the caller hears it) | 936 ms / 2,048 ms | under 800 ms / under 1,500 ms: **missed** |
| Barge-in success | 91.3% of 23 interruptions (median 521 ms to go quiet) | |
| Cost per call (about 2 minutes, including Twilio toll-free minutes) | about $0.10 | |
| Calls with errors | 1 of 100 | |
| Live phone calls (5 real calls, server side) | 1,115 ms median / 2,122 ms p95; all 5 saved their details | |

Where the time goes (median per reply): speech-to-text 180 ms, endpointing 45 ms, **LLM first token 490 ms**, text-to-speech first byte 146 ms. The LLM is the biggest piece, and the main reason the 800 ms target was missed. 32% of replies came in under 800 ms and 85% under 1.5 s.

**All 5 failed calls were shelters.** Two were Spanish callers whose English shelter name the speech-to-text kept mangling, so the agent read it back again and again and never saved. One collected everything but the name, and the caller hung up. Two had a save rejected for a missing address, and the agent then told the caller "I updated your details" without saving again. The prompt and tool fixes are in commit "Fix the shelter call failures found by the full eval". Rerunning just those 5 calls with the fixes: 4 now get every field right. The fifth (Spanish, cafe noise, mumbling, spelling an English name letter by letter) now saves a record, but with the name and street garbled. The table above is the run as measured, before these fixes.

Slot accuracy uses exact, deterministic rules per field (no LLM judge), so a score can always be traced to a specific miss; see `evals/score.py`.

## Running it locally

```bash
python3.11 -m venv .venv                      # make an isolated Python environment
.venv/bin/pip install -r requirements-dev.txt # install libraries
cp .env.example .env                          # then fill in keys (see below)
.venv/bin/python -m pytest -q                 # run the test suite
.venv/bin/uvicorn hungercue.main:app --reload # start the server on http://localhost:8000
```

Without AI keys the server still starts; calls then just echo the caller's audio back (the milestone-one test).

| `.env` variable | What it is | Needed for |
|---|---|---|
| `OPENAI_API_KEY` | OpenAI API key | the agent and the eval's simulated callers |
| `DEEPGRAM_API_KEY` | Deepgram API key | speech-to-text and text-to-speech |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | Twilio credentials | real calls, transfers, texts, signature checks |
| `TWILIO_PHONE_NUMBER` | defaults to +18889583920 | sending texts |
| `SMS_ENABLED` | `0` until toll-free verification is approved | actually sending texts |
| `PUBLIC_BASE_URL` | the public https URL Twilio reaches (tunnel or deploy) | real calls |
| `COORDINATOR_PHONE` | where "talk to a person" forwards | transfers |
| `GOOGLE_CREDENTIALS_JSON`, `GOOGLE_SHEET_ID` | service-account file and sheet | coordinator Sheets log |
| `DASHBOARD_USER`, `DASHBOARD_PASSWORD` | dashboard login (no password = dashboard off) | `/dashboard` |
| `SECRET_KEY` | long random string that signs web app sign-ins (empty = web app off) | `/app` |
| `DATABASE_URL`, `REDIS_URL` | Postgres and Redis in production; SQLite and in-memory by default | production |

## Public web page

`/` is the public home page: what HungerCue is, a tap-to-call button for the number, and what restaurants, shelters and volunteers say when they call. Restaurants that would rather type can book a pickup with the form on the same page (`POST /donate`). A web booking goes through the same code as a phone booking (`hungercue/booking.py`), then the same matching and follow-up, so it shows up on the dashboard like any other pickup; its source id starts with `web-` and its notes with `[web form]`.

Because the form is public and has no login, it has two simple guards against abuse: a hidden "honeypot" field that people never see but spam bots fill in, and a limit of 5 bookings per hour from one connection. Until texting is switched on, the page says a coordinator will confirm, instead of promising a text.

## Phone web app

`/app` is a web app for phones that does the same jobs as the phone line, for people who'd rather tap than talk. It can be installed to the home screen like a normal app (it's a PWA: a web page with an install manifest and a service worker).

- **Restaurants** post a donation and follow its status: finding a volunteer, volunteer confirmed, delivered.
- **Shelters** keep their capacity, needs, food rules and receiving hours current, and see what's coming to them.
- **Volunteers** set their neighbourhoods and weekly hours, accept or pass on the pickup they've been offered, and mark it delivered. Until texting is approved, this is how a volunteer sees an offer at all.

Everything goes through the same code as a call: `book_donation()`, the same matching engine, and the same follow-up (`accept`, `offer_next`). The app only adds sign-in on top.

How sign-in is kept safe, using only Python's standard library (`hungercue/app/security.py`):

- Passwords are stored as salted scrypt hashes, never as text. scrypt is slow and memory-hungry on purpose, so a stolen database can't be cracked quickly.
- The sign-in cookie is the account id plus a time, signed with HMAC and `SECRET_KEY`, so it can't be forged or edited. It's HttpOnly (page scripts can't read it), SameSite=Lax, Secure over https, and expires after 30 days.
- A cookie issued before its account was created is refused. Account numbers can be reused after an account is deleted, and an old cookie must not open someone else's new account.
- Every form carries a token derived from the visitor's own cookie, and must come from our own pages (Origin check), so other websites can't submit forms as a signed-in user (CSRF).
- Sign-in is limited to 10 tries per 15 minutes per connection and per phone number. A wrong number and a wrong password get the same message and take the same time, so the page can't be used to find out who has an account.
- Anyone could type someone else's phone number into the sign-up form. So if that number already has records (from a phone call), the account waits until a coordinator approves it on the dashboard. A new number has nothing to see and starts straight away. Once texting is approved, sign-up can send a one-time code instead.
- Pages send a strict Content Security Policy (no inline scripts), can't be framed by other sites, and aren't cached, so a shared phone's back button can't show someone's pickups after they sign out. The offline page and styles are the only things the service worker stores.

## Coordinator dashboard

`/dashboard` (HTTP Basic login): the day's pickups and match status, recent calls with transcripts and stereo recordings (caller left, agent right), the SMS log, a stacked chart of where each reply's response time went, a button to re-optimize the day's matches, and web app accounts waiting for approval.

## Privacy

- Every call starts with a recording notice.
- Transcripts and recordings are only reachable through the password-protected dashboard; audio is never served as a public file.
- Raw audio (our recordings and Twilio voicemails) is deleted after 30 days by an hourly job, unless a coordinator records that the caller agreed to keep it.

## Project layout

```
hungercue/
  main.py              FastAPI routes: /voice, /media, /sms, /voicemail, /dashboard, /app, public pages
  booking.py           saving a donation, shared by the phone agent and the web form
  services.py          builds and wires all real services at startup
  pipeline/            CallSession (the per-call orchestrator), latency, cost
  telephony/           Twilio Media Streams protocol, call control
  audio/               mu-law codec, Silero VAD, call recorder
  stt/, tts/, llm/     Deepgram streaming STT, Aura TTS, agent + tools + prompts
  matching/            scoring, greedy and Hungarian assignment, geocoding
  notify/              SMS sending and the follow-up flow (offers, replies, reminders)
  sheets/              Google Sheets coordinator log
  privacy/             30-day audio retention
  dashboard/           coordinator pages
  web/                 public home page and online donation form
  app/                 phone web app: sign-in, role screens, install files
  db/, state/          Postgres models and queries, Redis call state
evals/                 100-call evaluation suite
tests/                 pytest suite (all external services faked)
```

## How to demo it

About five minutes. The phone line has to reach your server first: either the deployed app or a tunnel to your laptop (see `docs/RUNBOOK.md`).

1. **Home page.** Open `/`. Point out the tap-to-call number and the online donation form, which books through the same code as the phone agent.
2. **A restaurant call.** Call the number and say something like: *"Hi, this is Fresh Bowl at 162 Graham Avenue. We have about 30 servings of rice and beans, can someone pick up between 4 and 6 today?"* While the agent is reading the details back, cut in with *"actually, make it 40"*. It stops mid-word, and its next sentence uses 40.
3. **Dashboard.** Open `/dashboard` (password from `.env`). Show the call with its transcript and stereo recording (caller left, agent right), the pickup it booked with the shelter and volunteer it was matched to, and the latency chart that splits each reply into speech-to-text, LLM and text-to-speech time.
4. **A volunteer call.** Call again: *"I'm a volunteer, I'm free Mondays and Tuesdays from 10 to 4 around Park Slope."* Refresh the dashboard: the availability is updated and used for the next match.
5. **The web app.** Open `/app` on a phone (or a narrow browser window), sign up as a restaurant and post a donation. Sign up as the volunteer it was offered to and accept it; the restaurant's screen then shows "Volunteer confirmed".
6. **No phone handy?** `.venv/bin/python -m evals.run --suite dry` runs three simulated calls through the real pipeline (about $0.20 of API use). Open the `report.md` it writes.

## Deploying (Fly.io)

`Dockerfile` and `fly.toml` are ready but **nothing has been deployed**. Deploying and pointing the phone number at it are deliberate, manual steps (see `fly.toml` comments).

## Explaining it in an interview

- **Why streaming everywhere?** A batch pipeline (record, transcribe, think, speak) adds every stage's full time together. Streaming overlaps them: transcription finishes as the caller stops, and TTS starts on the first sentence while the model is still writing. That's how the reply starts in about a second (936 ms median in the 100-call eval).
- **How does barge-in work?** Three concurrent asyncio tasks per call (listening, transcribing, speaking). When VAD hears the caller during the agent's turn, the speaking task is cancelled. Python's task cancellation stops the LLM stream and TTS requests in flight, and a Twilio `clear` drops audio already queued. Because the LLM usually finishes writing long before the audio finishes playing, per-sentence Twilio marks tell us what was really heard, and the model is told what was cut off.
- **How do you know it works?** Unit tests for every module with every external service faked, an offline end-to-end call test, and an eval that pushes 100 realistic simulated calls through the real pipeline in real time and scores each captured field against ground truth. CI runs a 20-call version on every pull request (once the API keys are added as repository secrets) and fails on regressions.
- **Hardest bug?** An intermittent test hang. Shutdown cancelled a background task mid-database-query without waiting for it, so SQLAlchemy's connection cleanup was left waiting on a driver thread that had already exited. It was found by instrumenting the event loop to print the stuck task, reproduced, then fixed by awaiting cancelled tasks before closing the database, with a regression test that fails without the fix.
- **Why greedy and Hungarian?** Greedy is instant and right for a single new donation; Hungarian is optimal for a batch. There's a test showing a case where greedy strands a donation and Hungarian doesn't.
