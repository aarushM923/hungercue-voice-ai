# Smoke eval (20 calls)

20 simulated calls through the real pipeline (Deepgram STT and TTS, GPT-4.1-mini), real-time audio.

| Metric | Result |
|---|---|
| Caller classification accuracy | 65.0% |
| Slot accuracy | 18.5% (24/130 fields) |
| Task completion rate | 20.0% |
| Voice-to-voice latency p50 / p95 (caller side) | 1218 ms / 2416 ms |
| Voice-to-voice latency p50 / p95 (server side) | 1100 ms / 2240 ms |
| Barge-in success rate | 100.0% of 4 (median reaction 494 ms) |
| Cost per call (agent, incl. Twilio estimate) | $0.0351 |
| Calls with errors | 6 |

## Where the time goes (median per stage)

| Stage | Median |
|---|---|
| stt | 220 ms |
| endpoint | 6 ms |
| llm first token | 623 ms |
| tts first byte | 121 ms |

## Accuracy by condition

| Slice | Calls | Slot accuracy | Completion |
|---|---|---|---|
| clean audio | 12 | 6.2% | 8.3% |
| background noise | 6 | 31.6% | 33.3% |
| mumbling | 3 | 36.8% | 33.3% |
| interruptions | 7 | 11.6% | 14.3% |
| topic change | 4 | 19.2% | 25.0% |
| spanish | 4 | 0.0% | 0.0% |
| restaurant | 10 | 20.0% | 20.0% |
| shelter | 5 | 0.0% | 0.0% |
| volunteer | 5 | 40.0% | 40.0% |

## Accuracy by field

| Field | Accuracy |
|---|---|
| restaurant.address | 20.0% |
| restaurant.business_name | 20.0% |
| restaurant.items | 20.0% |
| restaurant.pickup_date | 20.0% |
| restaurant.pickup_end | 20.0% |
| restaurant.pickup_start | 20.0% |
| restaurant.quantity | 20.0% |
| shelter.address | 0.0% |
| shelter.capacity | 0.0% |
| shelter.dietary_restrictions | 0.0% |
| shelter.name | 0.0% |
| shelter.needs | 0.0% |
| shelter.receiving_end | 0.0% |
| shelter.receiving_start | 0.0% |
| volunteer.availability_days | 40.0% |
| volunteer.availability_end | 40.0% |
| volunteer.availability_start | 40.0% |
| volunteer.has_car | 40.0% |
| volunteer.neighborhoods | 40.0% |

## Missed fields

| Call | Field | Expected | Captured |
|---|---|---|---|
| S001 | items | [['pastr', 'pastel', 'pastri'], ['muffin']] | None |
| S001 | quantity | 2 | None |
| S001 | pickup_date | 2026-12-08 | None |
| S001 | pickup_start | 18:00 | None |
| S001 | pickup_end | 20:00 | None |
| S001 | address | 2210 Broadway | None |
| S001 | business_name | Sunrise Bagels |  |
| S004 | capacity | 80 | None |
| S004 | receiving_start | 12:00 | None |
| S004 | receiving_end | 20:00 | None |
| S004 | needs | ['prepared meals'] | [] |
| S004 | dietary_restrictions | [] | [] |
| S004 | name | Bridge Women's Center | None |
| S004 | address | 212 West 112th Street | None |
| S030 | capacity | 80 | None |
| S030 | receiving_start | 08:00 | None |
| S030 | receiving_end | 14:00 | None |
| S030 | needs | ['prepared meals'] | [] |
| S030 | dietary_restrictions | ['halal'] | [] |
| S030 | name | Uptown Youth Shelter | None |
| S030 | address | 301 Malcolm X Boulevard | None |
| S034 | items | [['pastr', 'pastel', 'pastri'], ['muffin']] | None |
| S034 | quantity | 6 | None |
| S034 | pickup_date | 2026-12-08 | None |
| S034 | pickup_start | 18:00 | None |
| S034 | pickup_end | 20:00 | None |
| S034 | address | 162 Graham Avenue | None |
| S034 | business_name | Harlem Kitchen |  |
| S036 | availability_days | ['tue', 'fri'] | [] |
| S036 | availability_start | 13:00 | [] |
| S036 | availability_end | 17:00 | [] |
| S036 | neighborhoods | ['Washington Heights', 'East Harlem'] | [] |
| S036 | has_car | False | None |
| S043 | items | [['soup', 'sopa'], ['chicken', 'pollo']] | None |
| S043 | quantity | 10 | None |
| S043 | pickup_date | 2026-12-08 | None |
| S043 | pickup_start | 18:00 | None |
| S043 | pickup_end | 20:00 | None |
| S043 | address | 1410 Amsterdam Avenue | None |
| S043 | business_name | Green Leaf Deli |  |
| S048 | capacity | 80 | None |
| S048 | receiving_start | 08:00 | None |
| S048 | receiving_end | 14:00 | None |
| S048 | needs | ['bread'] | [] |
| S048 | dietary_restrictions | ['vegetarian'] | [] |
| S048 | name | St. Mark's Pantry | None |
| S048 | address | 47 Steinway Street | None |
| S052 | items | [['pastr', 'pastel', 'pastri'], ['muffin']] | None |
| S052 | quantity | 10 | None |
| S052 | pickup_date | 2026-12-08 | None |
| S052 | pickup_start | 14:00 | None |
| S052 | pickup_end | 16:00 | None |
| S052 | address | 301 Malcolm X Boulevard | None |
| S052 | business_name | Casa Lupe |  |
| S053 | availability_days | ['sun'] | [] |
| S053 | availability_start | 09:00 | [] |
| S053 | availability_end | 12:00 | [] |
| S053 | neighborhoods | ['South Bronx', 'East Harlem'] | [] |
| S053 | has_car | True | None |
| S063 | items | [['pastr', 'pastel', 'pastri'], ['muffin']] | None |

## Errors

- S036: APIConnectionError: Connection error.
- S043: APIConnectionError: Connection error.
- S048: APIConnectionError: Connection error.
- S052: APIConnectionError: Connection error.
- S053: APIConnectionError: Connection error.
- S063: APIConnectionError: Connection error.

Eval overhead (simulated caller LLM and voice): $0.0073 per call; whole run $0.85.
