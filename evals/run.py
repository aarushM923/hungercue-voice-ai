"""Run the evaluation suite.

  .venv/bin/python -m evals.run --suite dry     # 3 calls: check everything works, measure cost
  .venv/bin/python -m evals.run --suite smoke   # 20 calls (what CI runs on every pull request)
  .venv/bin/python -m evals.run --suite full    # all 100 calls

Options:
  --concurrency N     calls in parallel (default 6; each call runs in real time)
  --check-baseline    exit with an error if results regress vs evals/baseline-<suite>.json (CI uses this)
  --write-baseline    save this run's metrics as the new baseline
  --max-cost USD      stop starting new calls once the run has spent this much
  --only S048,S091    run only these scenarios (to check a fix cheaply)

Needs OPENAI_API_KEY and DEEPGRAM_API_KEY in .env. Makes no phone calls and
sends no texts; it only uses those two APIs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path

import httpx

from evals import report
from evals.caller import LLMCaller
from evals.harness import EvalActions, failed_result, run_scenario, settle
from evals.scenarios import SCENARIO_FILE, generate, load, save, smoke_subset
from hungercue.llm.classify import make_classifier
from hungercue.audio.vad import SileroVAD, VadSegmenter, load_session
from hungercue.config import Settings
from hungercue.db.repo import Repo
from hungercue.db.session import Database
from hungercue.pipeline.call_session import Services
from hungercue.pipeline.costs import TWILIO_STREAM_PER_MIN, TWILIO_VOICE_PER_MIN
from hungercue.services import missing_call_keys
from hungercue.state.session_store import SessionStore, make_redis
from hungercue.stt.deepgram import DeepgramSTT
from hungercue.timeutil import now_local
from hungercue.tts.aura import AuraTTS

EVAL_DIR = Path(__file__).parent
# A call is cut off after 300 s and gets 25 s to shut down; past this, it's stuck.
CALL_WATCHDOG_S = 360.0

# --- Internet outages -------------------------------------------------------
# Smoke run 3 was ruined when the home internet dropped: 16 of 20 calls failed
# because api.openai.com could not even be looked up. That measures the Wi-Fi,
# not the agent, and it wastes the eval budget. So a background check looks
# up the API hosts every few seconds. New calls wait while it is failing, and a
# call that overlapped an outage is run once more. Both attempts are kept on
# disk, and the report says how many calls were rerun, so nothing is hidden.
API_HOSTS = ("api.openai.com", "api.deepgram.com")
NETWORK_POLL_S = 5.0
NETWORK_MAX_WAIT_S = 1800.0  # give up on the run after 30 minutes offline


async def hosts_resolve(hosts: tuple[str, ...] = API_HOSTS, timeout_s: float = 5.0) -> bool:
    """True if every API host can be looked up (DNS) and reached (TCP connect on 443).

    Smoke 3 failed at the lookup step. The connect step catches the case where a
    cached DNS answer hides that the internet is actually gone.
    """
    try:
        for host in hosts:
            _, writer = await asyncio.wait_for(asyncio.open_connection(host, 443), timeout_s)
            writer.close()  # we only wanted to know the connection could be made
        return True
    except (OSError, asyncio.TimeoutError):
        return False


class NetworkWatch:
    """Polls the network in the background and counts failed checks.

    A call reads `failures` when it starts and again when it ends; if the
    count went up, the internet was down at some point during that call.
    """

    def __init__(self, check=hosts_resolve, poll_s: float = NETWORK_POLL_S) -> None:
        self.check = check
        self.poll_s = poll_s
        self.failures = 0
        self.up = asyncio.Event()  # set while the internet works; calls wait on it
        self.up.set()
        self._task: asyncio.Task | None = None

    async def _loop(self) -> None:
        while True:
            if await self.check():
                if not self.up.is_set():
                    print("Internet is back: resuming calls", flush=True)
                self.up.set()
            else:
                self.failures += 1
                if self.up.is_set():
                    print("Internet down: pausing new calls until it is back", flush=True)
                self.up.clear()
            await asyncio.sleep(self.poll_s)

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            await settle(self._task, 0)

    async def wait_until_up(self, max_wait_s: float = NETWORK_MAX_WAIT_S) -> bool:
        """Wait (up to max_wait_s) for the internet. False means it never came back."""
        try:
            await asyncio.wait_for(self.up.wait(), max_wait_s)
            return True
        except asyncio.TimeoutError:
            return False


def result_cost(r: dict) -> float:
    """What one finished eval call really cost us (agent plus simulated caller).

    agent_cost_usd includes an estimate of Twilio's per-minute charge, because
    that is what a real phone call would cost. An eval call never touches
    Twilio, so that part is taken back out here: --max-cost counts real money.
    """
    twilio = (TWILIO_VOICE_PER_MIN + TWILIO_STREAM_PER_MIN) * float(r.get("duration_s") or 0.0) / 60
    agent = max(0.0, float(r.get("agent_cost_usd") or 0.0) - twilio)
    return agent + float(r.get("eval_cost_usd") or 0.0)


def baseline_path(suite: str) -> Path:
    """One baseline per suite: a smoke run must be compared with a smoke run (same 20 calls)."""
    return EVAL_DIR / f"baseline-{suite}.json"


def pick(suite: str, only: str = "") -> list:
    if not SCENARIO_FILE.exists():
        save(generate())
    scenarios = load()
    if only:
        # e.g. --only S048,S091: rerun just these calls to check a fix cheaply.
        wanted = {x.strip() for x in only.split(",") if x.strip()}
        unknown = wanted - {s.id for s in scenarios}
        if unknown:
            raise SystemExit(f"Unknown scenario ids: {', '.join(sorted(unknown))}")
        return [s for s in scenarios if s.id in wanted]
    if suite == "dry":
        # One of each caller type, so the dry run touches every scoring path.
        return [next(s for s in scenarios if s.caller_type == t) for t in ("restaurant", "shelter", "volunteer")]
    if suite == "smoke":
        return smoke_subset(scenarios)
    return scenarios


async def main(args: argparse.Namespace) -> int:
    settings = Settings()
    missing = missing_call_keys(settings)
    if missing:
        print(f"Missing in .env: {', '.join(missing)}")
        return 2
    stamp = now_local(settings.timezone).strftime("%Y%m%d-%H%M%S")
    name = "only" if args.only else args.suite
    out = Path(args.out) if args.out else EVAL_DIR / "results" / f"{name}-{stamp}"
    raw = EVAL_DIR / "results" / "raw" / f"{name}-{stamp}"
    raw.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    from openai import AsyncOpenAI

    db = Database(f"sqlite+aiosqlite:///{raw / 'eval.db'}")
    await db.create_tables()
    repo = Repo(db)
    store = SessionStore(make_redis(""))
    openai = AsyncOpenAI(api_key=settings.openai_api_key)
    http = httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0))
    # The simulated caller gets its OWN connection pool and OpenAI client. In the
    # failed Nov 5 run both sides shared one pool, so a stalled Deepgram request
    # hit the caller and the agent at the same moment and every call died. Keeping
    # them apart means a caller-side problem can't disturb the system under test.
    caller_http = httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0))
    caller_openai = AsyncOpenAI(api_key=settings.openai_api_key, timeout=30.0, max_retries=3)
    agent_tts = AuraTTS(settings.deepgram_api_key, settings.tts_voice_en, settings.tts_voice_es, client=http)
    vad_session = load_session()
    call_settings = settings.model_copy(update={"recordings_dir": str(raw / "recordings")})
    classifier = make_classifier(openai, settings.llm_model)

    # Every simulated call happens at 9:00 AM on the run date. Scenarios book pickups
    # for "today" between 1 and 8 PM; the agent now refuses windows that have already
    # ended, so a run started in the evening would otherwise fail those calls.
    sim_morning = now_local(settings.timezone).replace(hour=9, minute=0, second=0, microsecond=0)

    def services_factory(actions: EvalActions) -> Services:
        return Services(
            settings=call_settings, repo=repo, store=store, llm_client=openai, tts=agent_tts,
            stt_factory=lambda: DeepgramSTT(settings.deepgram_api_key, settings.stt_model,
                                            endpointing_ms=settings.stt_endpointing_ms),
            vad_factory=lambda: VadSegmenter(SileroVAD(session=vad_session), min_speech_ms=settings.vad_min_speech_ms,
                                             min_silence_ms=settings.vad_min_silence_ms),
            actions=actions,
            classifier=classifier,
            clock=lambda: sim_morning,
        )

    scenarios = pick(args.suite, args.only)
    sem = asyncio.Semaphore(args.concurrency)
    results: list[dict] = []

    progress = out / "results.jsonl"  # one line per finished call, written as it finishes
    outage_log = out / "outage_attempts.jsonl"  # first attempts of calls that were rerun
    watch = NetworkWatch()
    watch.start()
    spent = 0.0  # running total, for --max-cost
    skipped: list[str] = []

    async def attempt(s) -> dict:
        """Run one call with the watchdog. Always returns a result, never raises."""
        caller_tts = AuraTTS(settings.deepgram_api_key, s.conditions.voice, s.conditions.voice, client=caller_http)
        brain = LLMCaller(caller_openai, settings.llm_model, s, sim_morning)
        call_date = sim_morning
        task = asyncio.create_task(run_scenario(s, services_factory, brain, caller_tts, repo, call_date))
        # Watchdog: one stuck call must not hold up (or lose) the other 99.
        await asyncio.wait({task}, timeout=CALL_WATCHDOG_S)
        if not task.done():
            await settle(task, 0)  # cancel it; settle() never waits long for that
            r = await failed_result(s, repo, call_date, "watchdog: call stuck, abandoned")
        elif task.cancelled() or task.exception() is not None:
            err = "cancelled" if task.cancelled() else f"{type(task.exception()).__name__}: {task.exception()}"
            r = await failed_result(s, repo, call_date, f"crashed: {err}")
        else:
            r = task.result()
        return asdict(r)

    async def one(s) -> None:
        nonlocal spent
        async with sem:
            if args.max_cost is not None and spent >= args.max_cost:
                skipped.append(s.id)  # budget used up: don't start more calls
                return
            if not await watch.wait_until_up():
                skipped.append(s.id)
                return
            before = watch.failures
            r = await attempt(s)
            spent += result_cost(r)
            if watch.failures > before:
                # The internet dropped during this call, so its result says nothing
                # about the agent. Keep it on disk, wait for the network, run it again.
                with outage_log.open("a") as f:
                    f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
                print(f"{s.id} overlapped an internet outage: running it again", flush=True)
                if await watch.wait_until_up():
                    r = await attempt(s)
                    spent += result_cost(r)
                    r["rerun_after_outage"] = True
            results.append(r)
            with progress.open("a") as f:
                f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
            ok = sum(f["ok"] for f in r["fields"])
            print(f"{s.id} {s.caller_type:<10} {s.language} slots {ok}/{len(r['fields'])} "
                  f"done={r['completed']} v2v={r['client_v2v_ms'][:3]} {r['error']} (spent ${spent:.2f})",
                  flush=True)

    try:
        await asyncio.gather(*(one(s) for s in scenarios))
    finally:
        await watch.stop()
    if skipped:
        print(f"Not run (budget reached or internet never came back): {', '.join(skipped)}")
    await http.aclose()
    await caller_http.aclose()
    await db.close()

    results.sort(key=lambda r: r["scenario_id"])
    metrics = report.aggregate(results)
    (out / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str))
    (out / "metrics.json").write_text(json.dumps(metrics, indent=1))
    title = {"dry": "Eval dry run", "smoke": "Smoke eval (20 calls)", "full": "Full eval (100 calls)"}[args.suite]
    if args.only:
        title = f"Rerun of selected calls ({args.only})"
    (out / "report.md").write_text(report.to_markdown(metrics, results, title))
    print(f"\nReport: {out / 'report.md'}")
    print(json.dumps({k: metrics[k] for k in ("slot_accuracy", "classification_accuracy", "task_completion_rate",
                                              "latency_ms", "barge_in", "cost_usd")}, indent=1))

    baseline = baseline_path(args.suite)
    if args.write_baseline:
        baseline.write_text(json.dumps(metrics, indent=1))
        print(f"Baseline updated: {baseline}")
    if args.check_baseline:
        if not baseline.exists():
            print(f"No baseline yet ({baseline.name}); nothing to compare against.")
            return 0
        problems = report.compare(metrics, json.loads(baseline.read_text()))
        for p in problems:
            print(f"REGRESSION: {p}")
        return 1 if problems else 0
    return 0


def cli() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--suite", choices=["dry", "smoke", "full"], default="dry")
    p.add_argument("--concurrency", type=int, default=6)
    p.add_argument("--out", default="")
    p.add_argument("--check-baseline", action="store_true")
    p.add_argument("--write-baseline", action="store_true")
    p.add_argument("--only", default="", help="comma-separated scenario ids to run, e.g. S048,S091")
    p.add_argument("--max-cost", type=float, default=None,
                   help="stop starting new calls once this many dollars are spent")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    sys.exit(asyncio.run(main(p.parse_args())))


if __name__ == "__main__":
    cli()
