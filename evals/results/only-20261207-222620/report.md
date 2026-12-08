# Rerun of selected calls (S003,S007,S074,S093)

4 simulated calls through the real pipeline (Deepgram STT and TTS, GPT-4.1-mini), real-time audio.

| Metric | Result |
|---|---|
| Caller classification accuracy | 100.0% |
| Slot accuracy | 95.0% (19/20 fields) |
| Task completion rate | 100.0% |
| Voice-to-voice latency p50 / p95 (caller side) | 805 ms / 2007 ms |
| Voice-to-voice latency p50 / p95 (server side) | 984 ms / 1869 ms |
| Barge-in success rate | n/a of 0 (median reaction n/a) |
| Cost per call (agent, incl. Twilio estimate) | $0.0964 |
| Calls with errors | 0 |
| Calls rerun because the internet dropped | 0 |

## Where the time goes (median per stage)

| Stage | Median |
|---|---|
| stt | 138 ms |
| endpoint | 86 ms |
| llm first token | 502 ms |
| tts first byte | 104 ms |

## Accuracy by condition

| Slice | Calls | Slot accuracy | Completion |
|---|---|---|---|
| clean audio | 2 | 90.0% | 100.0% |
| background noise | 1 | 100.0% | 100.0% |
| mumbling | 1 | 100.0% | 100.0% |
| interruptions | 0 | n/a | n/a |
| topic change | 0 | n/a | n/a |
| spanish | 2 | 90.0% | 100.0% |
| restaurant | 0 | n/a | n/a |
| shelter | 0 | n/a | n/a |
| volunteer | 4 | 95.0% | 100.0% |

## Accuracy by field

| Field | Accuracy |
|---|---|
| volunteer.availability_days | 100.0% |
| volunteer.availability_end | 100.0% |
| volunteer.availability_start | 100.0% |
| volunteer.has_car | 100.0% |
| volunteer.neighborhoods | 75.0% |

## Missed fields

| Call | Field | Expected | Captured |
|---|---|---|---|
| S093 | neighborhoods | ['Jackson Heights', 'South Bronx'] | ['Jackson Heights', 'Bronx'] |

Eval overhead (simulated caller LLM and voice): $0.0131 per call; whole run $0.44.
