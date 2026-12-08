"""Tests for the eval suite itself: scenarios, audio, scoring, report, and a full offline harness run."""

import asyncio
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import httpx
import numpy as np
import pytest

from evals import report
from evals.audio import FRAME, background_frame, degrade, make_noise, mulaw_frames, rms
from evals.caller import HANGUP, ScriptedCaller, persona_prompt
from evals.harness import caller_speech, failed_result, is_transient, line_event, run_scenario, settle
from evals.scenarios import Conditions, Scenario, generate, load, smoke_subset
from evals.score import (
    address_ok, completed, keywords_ok, numbers_in, score_restaurant, score_shelter, score_volunteer, street_key,
)
from hungercue.config import Settings
from hungercue.db.models import Pickup, Shelter, Volunteer
from hungercue.db.repo import Repo
from hungercue.pipeline.call_session import Services
from hungercue.state.session_store import SessionStore, make_redis
from hungercue.tts import aura
from hungercue.tts.aura import AuraTTS
from tests.fakes import LOUD, FakeOpenAI, FakeSTT, FakeTTS, loudness_vad, text_chunks, tool_chunks

CALL_DATE = datetime(2026, 11, 3, 10)


# ---------------------------------------------------------------- scenarios

def test_generation_is_deterministic_and_balanced() -> None:
    a, b = generate(), generate()
    assert [asdict(x) for x in a] == [asdict(x) for x in b]
    kinds = [s.caller_type for s in a]
    assert (kinds.count("restaurant"), kinds.count("shelter"), kinds.count("volunteer")) == (50, 25, 25)
    assert len({s.phone for s in a}) == 100
    assert 5 <= sum(s.language == "es" for s in a) <= 30
    assert sum(s.conditions.interrupt for s in a) >= 10 and sum(s.conditions.noise != "none" for s in a) >= 20


def test_committed_scenarios_match_generator() -> None:
    # The checked-in file is what CI replays; it must not drift from the code.
    assert [asdict(x) for x in load()] == [asdict(x) for x in generate()]


def test_smoke_subset_is_stratified() -> None:
    smoke = smoke_subset(generate())
    kinds = [s.caller_type for s in smoke]
    assert len(smoke) == 20 and (kinds.count("restaurant"), kinds.count("shelter"), kinds.count("volunteer")) == (10, 5, 5)


def test_persona_prompt_contains_facts_and_rules() -> None:
    s = next(x for x in generate() if x.caller_type == "restaurant" and x.language == "es")
    p = persona_prompt(s, CALL_DATE)
    assert "Spanish" in p and s.said["items"] in p and HANGUP in p and "one or two at a time" in p


# ---------------------------------------------------------------- audio

def test_noise_hits_target_snr() -> None:
    rng = np.random.default_rng(0)
    speech = (8000 * np.sin(np.linspace(0, 400, 16000))).astype(np.int16)
    noisy = degrade(speech, "cafe", 10.0, False, rng)
    noise = noisy.astype(float) - speech
    snr = 20 * np.log10(rms(speech) / rms(noise))
    assert 9.0 < snr < 11.0
    for kind in ("kitchen", "street", "cafe"):
        assert abs(rms(make_noise(kind, 8000, rng)) - 1.0) < 0.05  # unit loudness before scaling


def test_mumble_is_quieter_and_frames_are_twilio_sized() -> None:
    rng = np.random.default_rng(0)
    speech = (8000 * np.sin(np.linspace(0, 400, 1000))).astype(np.int16)
    assert rms(degrade(speech, "none", 30, True, rng)) < rms(speech) / 2
    frames = mulaw_frames(b"\x00" * 330)
    assert [len(f) for f in frames] == [FRAME, FRAME, FRAME] and frames[-1].endswith(b"\xff")
    assert len(background_frame("street", 15, rng)) == FRAME


# ---------------------------------------------------------------- scoring

def test_field_matchers() -> None:
    assert numbers_in("three trays") == {3} and numbers_in("tres bandejas") == {3} and numbers_in("10 boxes") == {10}
    assert street_key("West 112th Street") == "112" and street_key("Malcolm X Boulevard") == "malcolm"
    assert address_ok("212 W 112th St, New York", "212", "West 112th Street")
    assert not address_ok("213 W 112th St", "212", "West 112th Street")
    assert keywords_ok("Arroz y frijoles negros", [["rice", "arroz"], ["bean", "frijol"]])
    assert not keywords_ok("rice", [["rice"], ["bean"]])


def test_score_restaurant_fields() -> None:
    truth = {"business_name": "Casa Lupe", "item_keywords": [["rice", "arroz"], ["bean", "frijol"]],
             "quantity_number": 3, "pickup_day": "tomorrow", "pickup_start": "15:00", "pickup_end": "17:00",
             "address_number": "75", "address_street": "Lenox Avenue"}
    p = Pickup(items="rice and beans", quantity="three trays", address="75 Lenox Ave",
               pickup_start=datetime(2026, 11, 4, 15), pickup_end=datetime(2026, 11, 4, 16, 30))
    from hungercue.db.models import Restaurant
    fields = {f.field: f.ok for f in score_restaurant(truth, p, Restaurant(name="Casa Lupe"), CALL_DATE, False)}
    assert fields == {"items": True, "quantity": True, "pickup_date": True, "pickup_start": True,
                      "pickup_end": False, "address": True, "business_name": True}
    missing = score_restaurant(truth, None, None, CALL_DATE, True)
    assert not any(f.ok for f in missing) and "business_name" not in {f.field for f in missing}
    assert completed("restaurant", p, None, None) and not completed("restaurant", None, None, None)


def test_score_shelter_and_volunteer() -> None:
    truth = {"shelter_name": "Hope House", "capacity": 60, "needs": ["prepared meals"], "dietary_restrictions": ["halal"],
             "receiving_start": "10:00", "receiving_end": "19:00", "address_number": "38", "address_street": "Bedford Avenue"}
    s = Shelter(name="Hope House", capacity=60, needs=["hot food"], dietary_restrictions=["Halal"],
                receiving_start="10:00", receiving_end="19:00", address="38 Bedford Ave")
    assert all(f.ok for f in score_shelter(truth, s))  # "hot food" is a synonym for prepared meals
    s.dietary_restrictions = ["halal", "vegetarian"]  # an invented restriction is wrong too
    assert {f.field for f in score_shelter(truth, s) if not f.ok} == {"dietary_restrictions"}

    vt = {"availability_days": ["sat", "sun"], "availability_start": "09:00", "availability_end": "12:00",
          "neighborhoods": ["Bed Stuy"], "has_car": True}
    v = Volunteer(availability=[{"day": "sun", "start": "09:00", "end": "12:00"}, {"day": "sat", "start": "09:00", "end": "12:00"}],
                  neighborhoods=["Bedford-Stuyvesant"], has_car=True)
    assert all(f.ok for f in score_volunteer(vt, v))
    assert not any(f.ok for f in score_volunteer(vt, None))


# ---------------------------------------------------------------- report

def fake_result(sid: str, ok: list[bool], v2v: list[float], kind: str = "restaurant", **kw) -> dict:
    base = {"scenario_id": sid, "caller_type": kind, "language": "en", "classified_as": kind,
            "conditions": asdict(Conditions(voice="v")), "fields": [{"field": f"f{i}", "ok": o, "expected": 1, "got": 1} for i, o in enumerate(ok)],
            "completed": all(ok), "server_turns": [{"v2v_ms": x, "stt_ms": 100} for x in v2v], "client_v2v_ms": v2v,
            "barge_ins": [], "agent_cost_usd": 0.04, "eval_cost_usd": 0.01, "error": ""}
    return {**base, **kw}


def test_aggregate_and_compare() -> None:
    results = [fake_result("S1", [True, True, False], [600, 700]),
               fake_result("S2", [True, True, True], [800, 900], kind="shelter", classified_as="volunteer",
                           barge_ins=[{"reaction_ms": 300, "success": True}, {"reaction_ms": None, "success": False}])]
    m = report.aggregate(results)
    assert m["slot_accuracy"] == round(5 / 6, 4) and m["classification_accuracy"] == 0.5
    assert m["task_completion_rate"] == 0.5 and m["latency_ms"]["client_p50"] == 700
    assert m["barge_in"]["success_rate"] == 0.5 and m["cost_usd"]["agent_per_call"] == 0.04
    assert m["by_condition"]["shelter"]["calls"] == 1
    assert report.compare(m, m) == []
    worse = {**m, "slot_accuracy": m["slot_accuracy"] - 0.05,
             "latency_ms": {**m["latency_ms"], "client_p50": 700 * 1.2}}
    problems = report.compare(worse, m)
    assert len(problems) == 2 and "slot accuracy" in problems[0]
    md = report.to_markdown(m, results, "Test")
    assert "| Slot accuracy | 83.3% (5/6 fields) |" in md and "Missed fields" in md


# ---------------------------------------------------------------- the harness, end to end, offline

class CallerTTS:
    """Caller 'speech' is 0.5 s of loud audio, which the loudness VAD hears as speech."""

    async def synthesize(self, text: str, language: str = "en"):
        yield LOUD * 25


async def test_harness_runs_a_full_call_and_scores_it(repo: Repo, tmp_path: Path) -> None:
    scenario = Scenario(
        id="S900", caller_type="restaurant", language="en", phone="+15557000900", name="Maria",
        truth={"business_name": "Casa Lupe", "item_keywords": [["rice"], ["bean"]], "quantity_number": 3,
               "pickup_day": "today", "pickup_start": "15:00", "pickup_end": "17:00",
               "address_number": "75", "address_street": "Lenox Avenue"},
        conditions=Conditions(voice="v", interrupt=True),
    )
    donation = {"business_name": "Casa Lupe", "contact_name": "Maria", "items": "rice and beans", "quantity": "3 trays",
                "servings_estimate": 30, "food_tags": [], "pickup_date": f"{CALL_DATE:%Y-%m-%d}", "pickup_start": "15:00",
                "pickup_end": "17:00", "address": "75 Lenox Ave", "notes": None, "confirmed_by_caller": True}
    # Agent script: ask a question (long reply, so the caller can interrupt it),
    # answer the interruption, then book and say goodbye.
    agent = FakeOpenAI([
        text_chunks("Great, thank you so much for calling. What food do you have and where should we pick it up? "),
        text_chunks("Of course, take your time and tell me the food and the pickup details whenever you are ready. "),
        text_chunks("No problem at all. "),
        tool_chunks("log_donation", donation),
        text_chunks("You're all set, thanks! "),
    ])
    stt = FakeSTT()
    cfg = Settings(_env_file=None, recordings_dir=str(tmp_path / "rec"))
    store = SessionStore(make_redis(""))
    agent_tts = FakeTTS(chunks_per_text=100)  # 100 x 20 ms = 2 s per sentence, longer than the 1.2 s interrupt point

    def services(actions):
        return Services(cfg, repo, store, agent, agent_tts, lambda: stt, loudness_vad, actions=actions,
                        clock=lambda: CALL_DATE)

    async def hear(text, utt) -> None:  # "transcribe" each caller utterance once it's fully sent
        await utt.ended.wait()
        await asyncio.sleep(0.25)  # trailing silence, as a real STT endpoint would need
        stt.say(text)

    caller = ScriptedCaller(["Hi, I want to donate food.", "Rice and beans, three trays.", "Seventy five Lenox, three to five."])
    result = await asyncio.wait_for(
        run_scenario(scenario, services, caller, CallerTTS(), repo, CALL_DATE, on_utterance=hear), 60)

    assert result.error == "", result.error
    assert result.classified_as == "restaurant" and result.completed
    fields = {f["field"]: f["ok"] for f in result.fields}
    assert fields["items"] and fields["quantity"] and fields["address"] and fields["pickup_start"]
    assert len(result.client_v2v_ms) >= 2 and all(0 < v < 5000 for v in result.client_v2v_ms)
    assert result.barge_ins and result.barge_ins[0]["success"], result.barge_ins
    assert caller.heard[0].startswith("Hi, this is HungerCue")  # the caller heard the greeting first
    assert result.agent_cost_usd > 0


async def test_caller_says_words_before_hanging_up() -> None:
    from types import SimpleNamespace as NS
    from evals.caller import LLMCaller

    class Client:
        def __init__(self):
            self.chat = NS(completions=NS(create=self.create))

        async def create(self, **kw):
            return NS(usage=NS(prompt_tokens=10, completion_tokens=5),
                      choices=[NS(message=NS(content="Sí, es correcto. <hangup>"))])

    s = next(x for x in generate() if x.caller_type == "shelter")
    caller = LLMCaller(Client(), "m", s, CALL_DATE)
    assert await caller.reply("¿Es correcto?") == "Sí, es correcto."  # the agent hears the yes
    assert await caller.reply("Gracias") == HANGUP  # then the call ends


# ---------------------------------------------------------------- caller TTS: slow-service regression

class SlowThenOK:
    """A real local HTTP server standing in for Deepgram.

    The first `stall` requests are accepted and then never answered, exactly
    the "connected, but no bytes come back" stall that produced ReadTimeout in
    the Nov 5 2026 dry run. Later requests get 0.1 s of audio.
    """

    def __init__(self, stall: int) -> None:
        self.stall = stall
        self.requests = 0

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")  # request line and headers
        self.requests += 1
        if self.requests <= self.stall:
            await asyncio.sleep(3600)  # hang; the client's read timeout fires first
            return
        body = b"\x7f" * 800
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)
        await writer.drain()
        writer.close()

    async def __aenter__(self) -> str:
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        return f"http://127.0.0.1:{port}/v1/speak"

    async def __aexit__(self, *exc) -> None:
        self.server.close()


def slow_tts(url: str, monkeypatch) -> AuraTTS:
    monkeypatch.setattr(aura, "SPEAK_URL", url)
    # A short read timeout keeps the test fast; the stall is the same as the real one.
    return AuraTTS("key", "v", "v", client=httpx.AsyncClient(timeout=httpx.Timeout(0.3, connect=1.0)))


async def no_sleep(_: float) -> None:
    pass


async def test_stalled_tts_reproduces_the_read_timeout(monkeypatch) -> None:
    # Without caller retries (the old behaviour) a stall kills the utterance. AuraTTS
    # itself retries once, so two stalled requests in a row are enough to fail.
    async with SlowThenOK(stall=2) as url:
        tts = slow_tts(url, monkeypatch)
        with pytest.raises(httpx.ReadTimeout):
            await caller_speech(tts, "hello", "en", attempts=1)
        await tts.aclose()


async def test_caller_speech_retries_a_stalled_tts(monkeypatch) -> None:
    # Each caller attempt is up to 2 HTTP requests (AuraTTS retries once), so 4
    # stalls fail attempts 1 and 2, and attempt 3 succeeds.
    waits: list[float] = []

    async def record(d: float) -> None:
        waits.append(d)

    server = SlowThenOK(stall=4)
    async with server as url:
        tts = slow_tts(url, monkeypatch)
        audio = await caller_speech(tts, "hello", "en", attempts=4, backoff_s=0.5, sleep=record)
        await tts.aclose()
    assert audio == b"\x7f" * 800
    assert waits == [0.5, 1.0]  # exponential backoff between attempts
    assert server.requests == 5


async def test_caller_speech_gives_up_and_skips_permanent_errors() -> None:
    class Broken:
        def __init__(self, exc: Exception) -> None:
            self.exc, self.calls = exc, 0

        async def synthesize(self, text: str, language: str = "en"):
            self.calls += 1
            raise self.exc
            yield b""  # makes this an async generator

    flaky = Broken(httpx.ReadError("connection dropped"))
    with pytest.raises(httpx.ReadError):
        await caller_speech(flaky, "hi", "en", attempts=3, sleep=no_sleep)
    assert flaky.calls == 3

    request = httpx.Request("POST", "https://api.deepgram.com/v1/speak")
    bad_key = Broken(httpx.HTTPStatusError("401", request=request, response=httpx.Response(401, request=request)))
    with pytest.raises(httpx.HTTPStatusError):
        await caller_speech(bad_key, "hi", "en", attempts=3, sleep=no_sleep)
    assert bad_key.calls == 1  # a wrong API key is not worth retrying


def test_is_transient() -> None:
    request = httpx.Request("POST", "https://x")
    def status(code: int) -> httpx.HTTPStatusError:
        return httpx.HTTPStatusError(str(code), request=request, response=httpx.Response(code, request=request))
    assert is_transient(httpx.ReadTimeout("t")) and is_transient(httpx.ConnectError("c"))
    assert is_transient(status(429)) and is_transient(status(503))
    assert not is_transient(status(400)) and not is_transient(ValueError("x"))


# ---------------------------------------------------------------- stuck calls can't hang a run

async def test_settle_never_waits_for_a_task_that_refuses_to_stop() -> None:
    # Regression for the Dec 5 2026 smoke run, which hung for two days: asyncio.wait_for
    # waits without limit for a cancelled task whose cleanup is stuck. settle() doesn't.
    async def stubborn() -> None:
        while True:
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                continue  # stuck cleanup: keeps running after being cancelled

    task = asyncio.create_task(stubborn())
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    assert await settle(task, 0.05, cancel_grace_s=0.05) is False
    assert loop.time() - t0 < 1
    task.get_coro().close()  # tidy up the abandoned coroutine


async def test_settle_returns_true_for_normal_and_cancellable_tasks() -> None:
    quick = asyncio.create_task(asyncio.sleep(0))
    assert await settle(quick, 1) is True
    slow = asyncio.create_task(asyncio.sleep(3600))
    assert await settle(slow, 0.05, cancel_grace_s=1) is True and slow.cancelled()


async def test_failed_call_counts_every_field_as_missed(repo: Repo) -> None:
    s = generate()[0]
    r = await failed_result(s, repo, CALL_DATE, "watchdog: call stuck, abandoned")
    assert r.error.startswith("watchdog") and not r.completed
    assert r.fields and not any(f["ok"] for f in r.fields)


# ---------------------------------------------------------------- kitchen noise and a dead phone line

def test_every_noise_type_works_in_20_ms_frames() -> None:
    # Regression for eval call S082: kitchen clatter longer than a 160-sample frame
    # crashed background_frame, which silently killed the simulated phone line.
    for noise in ("kitchen", "street", "cafe", "none"):
        for seed in range(100):  # every scenario's seed
            rng = np.random.default_rng(seed)
            for _ in range(50):
                assert len(background_frame(noise, 20.0, rng)) == FRAME


def test_kitchen_clatter_is_about_once_a_second() -> None:
    rng = np.random.default_rng(1)
    minute = np.concatenate([make_noise("kitchen", FRAME, rng) for _ in range(3000)])  # 60 s of 20 ms frames
    loud_frames = sum(np.abs(minute[i:i + FRAME]).max() > 4 for i in range(0, len(minute), FRAME))
    assert 20 < loud_frames < 120  # roughly one burst a second, not fifty


async def test_dead_phone_line_fails_fast_instead_of_hanging() -> None:
    async def crashing_line() -> None:
        raise ValueError("operands could not be broadcast together")

    line = asyncio.create_task(crashing_line())
    never = asyncio.Event()
    with pytest.raises(RuntimeError, match="simulated phone line stopped"):
        await asyncio.wait_for(line_event(never, line), 2)


# --- Internet outages and the spending cap (evals/run.py) ---------------------

async def test_network_watch_pauses_while_down_and_counts_failures() -> None:
    from evals.run import NetworkWatch

    states = iter([True, False, False, True])  # up, then two failed checks, then back

    async def check() -> bool:
        return next(states, True)

    watch = NetworkWatch(check=check, poll_s=0.01)
    before = watch.failures
    watch.start()
    try:
        await asyncio.sleep(0.015)  # second check has run: the internet is "down"
        assert not watch.up.is_set()
        assert await watch.wait_until_up(max_wait_s=1.0)  # returns once it's back
        assert watch.failures - before == 2  # a call spanning this would be rerun
    finally:
        await watch.stop()


async def test_network_watch_gives_up_if_internet_never_returns() -> None:
    from evals.run import NetworkWatch

    async def check() -> bool:
        return False

    watch = NetworkWatch(check=check, poll_s=0.01)
    watch.start()
    try:
        await asyncio.sleep(0.02)
        assert not await watch.wait_until_up(max_wait_s=0.05)
    finally:
        await watch.stop()


async def test_hosts_resolve_is_false_for_an_unknown_host() -> None:
    from evals.run import hosts_resolve

    # ".invalid" is reserved and never resolves, so this needs no internet.
    assert await hosts_resolve(("nothing-here.invalid",), timeout_s=2.0) is False


def test_result_cost_adds_agent_and_caller() -> None:
    from evals.run import result_cost

    assert result_cost({"agent_cost_usd": 0.05, "eval_cost_usd": 0.01}) == pytest.approx(0.06)
    assert result_cost({}) == 0.0  # a failed call with no costs recorded
    # A 60 s call: the Twilio estimate (0.022 + 0.004 per minute) is not real eval spend.
    assert result_cost({"agent_cost_usd": 0.05, "eval_cost_usd": 0.01, "duration_s": 60}) == pytest.approx(0.034)


def test_report_counts_reruns() -> None:
    first = fake_result("S1", [True], [600])
    rerun = {**fake_result("S2", [True], [700]), "rerun_after_outage": True}
    m = report.aggregate([first, rerun])
    assert m["rerun_after_outage"] == 1
    assert "Calls rerun because the internet dropped | 1" in report.to_markdown(m, [first, rerun], "t")


def test_baselines_come_from_the_full_run(tmp_path: Path, monkeypatch) -> None:
    from evals import baseline
    from evals.scenarios import load

    monkeypatch.setattr(baseline, "baseline_path", lambda suite: tmp_path / f"baseline-{suite}.json")
    smoke_ids = {s.id for s in smoke_subset(load())}
    results = [fake_result(s.id, [s.id in smoke_ids], [700]) for s in load()]  # only smoke calls succeed
    (tmp_path / "results.json").write_text(json.dumps(results))
    full, smoke = baseline.write_baselines(tmp_path)
    assert full["calls"] == len(results) and smoke["calls"] == 20
    assert smoke["slot_accuracy"] == 1.0  # exactly the 20 CI scenarios, nothing else
    assert json.loads((tmp_path / "baseline-smoke.json").read_text())["calls"] == 20


def test_pick_only_runs_the_named_scenarios() -> None:
    from evals.run import pick

    assert [s.id for s in pick("full", "S048, S091")] == ["S048", "S091"]
    with pytest.raises(SystemExit):
        pick("full", "S999")
