# Rerun of selected calls (S048,S058,S085,S091,S098)

5 simulated calls through the real pipeline (Deepgram STT and TTS, GPT-4.1-mini), real-time audio.

| Metric | Result |
|---|---|
| Caller classification accuracy | 100.0% |
| Slot accuracy | 91.4% (32/35 fields) |
| Task completion rate | 100.0% |
| Voice-to-voice latency p50 / p95 (caller side) | 909 ms / 1786 ms |
| Voice-to-voice latency p50 / p95 (server side) | 1095 ms / 1910 ms |
| Barge-in success rate | n/a of 0 (median reaction n/a) |
| Cost per call (agent, incl. Twilio estimate) | $0.1337 |
| Calls with errors | 1 |
| Calls rerun because the internet dropped | 0 |

## Where the time goes (median per stage)

| Stage | Median |
|---|---|
| stt | 156 ms |
| endpoint | 69 ms |
| llm first token | 497 ms |
| tts first byte | 158 ms |

## Accuracy by condition

| Slice | Calls | Slot accuracy | Completion |
|---|---|---|---|
| clean audio | 3 | 100.0% | 100.0% |
| background noise | 1 | 57.1% | 100.0% |
| mumbling | 2 | 78.6% | 100.0% |
| interruptions | 0 | n/a | n/a |
| topic change | 2 | 78.6% | 100.0% |
| spanish | 3 | 85.7% | 100.0% |
| restaurant | 0 | n/a | n/a |
| shelter | 5 | 91.4% | 100.0% |
| volunteer | 0 | n/a | n/a |

## Accuracy by field

| Field | Accuracy |
|---|---|
| shelter.address | 80.0% |
| shelter.capacity | 100.0% |
| shelter.dietary_restrictions | 100.0% |
| shelter.name | 80.0% |
| shelter.needs | 80.0% |
| shelter.receiving_end | 100.0% |
| shelter.receiving_start | 100.0% |

## Missed fields

| Call | Field | Expected | Captured |
|---|---|---|---|
| S058 | needs | ['dairy'] | ['y'] |
| S058 | name | St. Mark's Pantry | STENUA I STE NEE |
| S058 | address | 47 Steinway Street | 47 Stein Uai Stenee |

## Errors

- S058: TimeoutError: call exceeded its time limit

Eval overhead (simulated caller LLM and voice): $0.0177 per call; whole run $0.76.
