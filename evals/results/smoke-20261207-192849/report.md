# Smoke eval (20 calls)

20 simulated calls through the real pipeline (Deepgram STT and TTS, GPT-4.1-mini), real-time audio.

| Metric | Result |
|---|---|
| Caller classification accuracy | 95.0% |
| Slot accuracy | 89.2% (116/130 fields) |
| Task completion rate | 95.0% |
| Voice-to-voice latency p50 / p95 (caller side) | 1075 ms / 2411 ms |
| Voice-to-voice latency p50 / p95 (server side) | 1055 ms / 2196 ms |
| Barge-in success rate | 71.4% of 7 (median reaction 521 ms) |
| Cost per call (agent, incl. Twilio estimate) | $0.0609 |
| Calls with errors | 1 |

## Where the time goes (median per stage)

| Stage | Median |
|---|---|
| stt | 185 ms |
| endpoint | 39 ms |
| llm first token | 546 ms |
| tts first byte | 124 ms |

## Accuracy by condition

| Slice | Calls | Slot accuracy | Completion |
|---|---|---|---|
| clean audio | 12 | 91.2% | 100.0% |
| background noise | 6 | 81.6% | 83.3% |
| mumbling | 3 | 94.7% | 100.0% |
| interruptions | 7 | 93.0% | 100.0% |
| topic change | 4 | 88.5% | 100.0% |
| spanish | 4 | 89.3% | 100.0% |
| restaurant | 10 | 95.7% | 100.0% |
| shelter | 5 | 85.7% | 100.0% |
| volunteer | 5 | 76.0% | 80.0% |

## Accuracy by field

| Field | Accuracy |
|---|---|
| restaurant.address | 100.0% |
| restaurant.business_name | 70.0% |
| restaurant.items | 100.0% |
| restaurant.pickup_date | 100.0% |
| restaurant.pickup_end | 100.0% |
| restaurant.pickup_start | 100.0% |
| restaurant.quantity | 100.0% |
| shelter.address | 20.0% |
| shelter.capacity | 100.0% |
| shelter.dietary_restrictions | 100.0% |
| shelter.name | 100.0% |
| shelter.needs | 80.0% |
| shelter.receiving_end | 100.0% |
| shelter.receiving_start | 100.0% |
| volunteer.availability_days | 80.0% |
| volunteer.availability_end | 80.0% |
| volunteer.availability_start | 60.0% |
| volunteer.has_car | 80.0% |
| volunteer.neighborhoods | 80.0% |

## Missed fields

| Call | Field | Expected | Captured |
|---|---|---|---|
| S003 | availability_start | 10:00 | ['09:00'] |
| S004 | address | 212 West 112th Street | 212 West 12 East Street |
| S030 | address | 301 Malcolm X Boulevard |  |
| S034 | business_name | Harlem Kitchen | Harlan Cichen |
| S043 | business_name | Green Leaf Deli |  |
| S048 | needs | ['bread'] | ['vegetarian'] |
| S072 | address | 47 Steinway Street |  |
| S078 | business_name | Fresh Bowl | Freshbowl |
| S082 | availability_days | ['mon', 'thu', 'fri'] | [] |
| S082 | availability_start | 09:00 | [] |
| S082 | availability_end | 12:00 | [] |
| S082 | neighborhoods | ['Astoria', 'Washington Heights'] | [] |
| S082 | has_car | False | None |
| S089 | address | 162 Graham Avenue |  |

## Errors

- S082: crashed: cancelled

Eval overhead (simulated caller LLM and voice): $0.013 per call; whole run $1.48.
