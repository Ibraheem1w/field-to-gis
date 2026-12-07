# How I checked it works

The model's answers can't be trusted on their own, and passing tests only prove the code agrees with the tests. So I wrote down what must always be true first, then built checks from those rules.

## What must always be true

1. Nothing reaches the map unless a person approved it.
2. Every record written to the map has the five fields, allowed values only, within the length limits. This holds for the model's answer and for the reviewer's edits.
3. An answer that adds its own fields, or that isn't JSON, is refused, not trimmed or guessed at.
4. A record never gets a location nobody chose. Either the photo's GPS supplies it or the reviewer types it in. Impossible GPS values count as no GPS.
5. Text inside a photo can't change what the app does. It can only end up as the value of one of the five fields, which a person reviews.
6. Keys never appear in the code, the log or the screen.
7. Every read, approval and removal is logged with who did it, the model or a named person, plus the model and prompt version. Any approval can be undone.
8. Writes to the map can be stopped at once with one setting, without changing code.

## The checks

| Check | What it covers | Command |
| --- | --- | --- |
| Example tests | Photo shrinking, GPS, answers in code fences, refused answers, the ArcGIS payloads, the audit log | `python -m pytest -q tests` |
| Property tests | 3,000 generated answers checked against rules 2 and 3, written separately from the code; 3,000 GPS values for the west and south signs; reviewer edits counted exactly. Seeded, so a failure can be replayed with `SEED=n` | same |
| Mutation check | Plants 13 small bugs one at a time (west longitude left positive, extra fields allowed, latitude and longitude swapped, removed records still counted) and confirms the tests catch every one | `python mutation_check.py` |
| Benchmark | Real photos against answers written down before the run: fields read correctly, answers that passed the checks, time and cost | `python benchmark.py` |
| Live review rate | From the audit log: how often a reviewer had to change a field, and which fields | Results tab in the app |
| CI | Tests, mutation check, known vulnerabilities in dependencies, and secrets committed by mistake, on every push | GitHub Actions |

## What this can't prove

- The benchmark is a small set of my own photos. It shows how the model did on those, not how it will do on every meter or sign.
- The mocks can't show how ArcGIS or Bedrock behave under load or when they change. The first real run is the check for that.
- Rule 5 relies on the prompt plus the field checks plus a person. A photo can still put misleading text into a field, which is why every record is reviewed.

## When to rerun

The model or prompt can change behavior without any code changing. Whenever the prompt version or model ID changes, rerun the benchmark. The app warns when the benchmark is older than the current prompt.
