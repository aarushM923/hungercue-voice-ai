# Full eval (100 calls)

100 simulated calls through the real pipeline (Deepgram STT and TTS, GPT-4.1-mini), real-time audio.

| Metric | Result |
|---|---|
| Caller classification accuracy | 100.0% |
| Slot accuracy | 92.1% (593/644 fields) |
| Task completion rate | 95.0% |
| Voice-to-voice latency p50 / p95 (caller side) | 936 ms / 2048 ms |
| Voice-to-voice latency p50 / p95 (server side) | 965 ms / 2006 ms |
| Barge-in success rate | 91.3% of 23 (median reaction 521 ms) |
| Cost per call (agent, incl. Twilio estimate) | $0.1013 |
| Calls with errors | 1 |
| Calls rerun because the internet dropped | 0 |

## Where the time goes (median per stage)

| Stage | Median |
|---|---|
| stt | 180 ms |
| endpoint | 45 ms |
| llm first token | 490 ms |
| tts first byte | 146 ms |

## Accuracy by condition

| Slice | Calls | Slot accuracy | Completion |
|---|---|---|---|
| clean audio | 54 | 91.8% | 94.4% |
| background noise | 37 | 94.9% | 97.3% |
| mumbling | 13 | 79.0% | 84.6% |
| interruptions | 23 | 96.5% | 100.0% |
| topic change | 18 | 84.5% | 88.9% |
| spanish | 19 | 73.8% | 84.2% |
| restaurant | 50 | 96.8% | 100.0% |
| shelter | 25 | 79.4% | 80.0% |
| volunteer | 25 | 96.8% | 100.0% |

## Accuracy by field

| Field | Accuracy |
|---|---|
| restaurant.address | 90.0% |
| restaurant.business_name | 88.6% |
| restaurant.items | 100.0% |
| restaurant.pickup_date | 98.0% |
| restaurant.pickup_end | 100.0% |
| restaurant.pickup_start | 100.0% |
| restaurant.quantity | 100.0% |
| shelter.address | 76.0% |
| shelter.capacity | 80.0% |
| shelter.dietary_restrictions | 80.0% |
| shelter.name | 80.0% |
| shelter.needs | 80.0% |
| shelter.receiving_end | 80.0% |
| shelter.receiving_start | 80.0% |
| volunteer.availability_days | 100.0% |
| volunteer.availability_end | 100.0% |
| volunteer.availability_start | 96.0% |
| volunteer.has_car | 100.0% |
| volunteer.neighborhoods | 88.0% |

## Missed fields

| Call | Field | Expected | Captured |
|---|---|---|---|
| S025 | address | 2210 Broadway | 2200 10 Broadway |
| S038 | neighborhoods | ['Bed Stuy', 'Jackson Heights'] | ['Bethdy', 'Jackson Heights'] |
| S041 | address | 301 Malcolm X Boulevard | 301, Macron Dix Mulhogar |
| S041 | business_name | Sunrise Bagels | Santa Isa Meghans |
| S043 | business_name | Green Leaf Deli | Greenleaf Deaddy |
| S045 | business_name | Nonna's Pasta | Nona |
| S048 | capacity | 80 | None |
| S048 | receiving_start | 08:00 | None |
| S048 | receiving_end | 14:00 | None |
| S048 | needs | ['bread'] | [] |
| S048 | dietary_restrictions | ['vegetarian'] | [] |
| S048 | name | St. Mark's Pantry | None |
| S048 | address | 47 Steinway Street | None |
| S053 | availability_start | 09:00 | ['06:00'] |
| S053 | neighborhoods | ['South Bronx', 'East Harlem'] | ['South Broggs', 'East Harlem'] |
| S058 | capacity | 150 | None |
| S058 | receiving_start | 10:00 | None |
| S058 | receiving_end | 19:00 | None |
| S058 | needs | ['dairy'] | [] |
| S058 | dietary_restrictions | ['nut free'] | [] |
| S058 | name | St. Mark's Pantry | None |
| S058 | address | 47 Steinway Street | None |
| S062 | pickup_date | 2026-12-08 | 2026-12-07 |
| S062 | address | 162 Graham Avenue | 162 Braham Avenue |
| S062 | business_name | Casa Lupe | Casalupe |
| S063 | address | 1410 Amsterdam Avenue | 1410 Ámsterdam Avenue |
| S063 | business_name | Green Leaf Deli | Ring Lift Delhi |
| S074 | neighborhoods | ['East Harlem', 'Washington Heights'] | ['Harlem', 'Washington Heights'] |
| S083 | address | 301 Malcolm X Boulevard | 301 Malcomb X Boulevard |
| S085 | capacity | 40 | None |
| S085 | receiving_start | 12:00 | None |
| S085 | receiving_end | 20:00 | None |
| S085 | needs | ['prepared meals'] | [] |
| S085 | dietary_restrictions | ['vegetarian'] | [] |
| S085 | name | Uptown Youth Shelter | None |
| S085 | address | 212 West 112th Street | None |
| S090 | address | 301 Malcolm X Boulevard | 0301 Malcolm X Boulevard |
| S091 | capacity | 80 | None |
| S091 | receiving_start | 09:00 | None |
| S091 | receiving_end | 17:00 | None |
| S091 | needs | ['prepared meals', 'produce'] | [] |
| S091 | dietary_restrictions | [] | [] |
| S091 | name | Hope House | None |
| S091 | address | 212 West 112th Street | None |
| S098 | capacity | 120 | None |
| S098 | receiving_start | 09:00 | None |
| S098 | receiving_end | 17:00 | None |
| S098 | needs | ['prepared meals'] | [] |
| S098 | dietary_restrictions | ['halal'] | [] |
| S098 | name | St. Mark's Pantry | None |
| S098 | address | 1410 Amsterdam Avenue | None |

## Errors

- S048: TimeoutError: call exceeded its time limit

Eval overhead (simulated caller LLM and voice): $0.0148 per call; whole run $11.62.
