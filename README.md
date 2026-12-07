# Field to GIS

Field crews take photos of hydrants, signs, meters and other equipment, and someone later types each one into a GIS by hand. This app reads the photo with an AI model, drafts the record, and lets a person check and fix it before it is added to an ArcGIS map.

The model never writes to the map on its own. Every record is approved by a named person.

## How it works

1. A reviewer uploads a photo in the Streamlit app.
2. The photo is shrunk and sent to Amazon Nova Lite on AWS Bedrock, which returns the asset type, serial number, reading or sign text, condition and a short note.
3. The answer has to pass strict checks: only the allowed fields, only the allowed values, within length limits. Anything else is refused.
4. The reviewer sees the draft, fixes anything wrong, and enters their name.
5. The location comes from the photo's GPS. If the photo has none, the reviewer has to enter it before approving.
6. The approved record is added to a hosted feature layer in ArcGIS.
7. Every read, approval and removal is written to an audit log with who did it, what the model said, what was approved, which fields were changed, and the prompt version.

## Results

I took 18 photos of street signs, hydrants, utility boxes and a fire extinguisher around central New Jersey, wrote down the correct answer for each one before running anything, and compared the model's answers to mine.

| | Prompt v2 | Prompt v3 |
| --- | --- | --- |
| Fields correct (of 72) | 56 (78%) | 63 (88%) |
| Answers that passed the checks | 17 of 18 | 18 of 18 |
| Asset type | 14 of 18 | 18 of 18 |
| Reading or sign text | 15 of 18 | 17 of 18 |
| Serial number | 14 of 18 | 14 of 18 |
| Condition | 13 of 18 | 14 of 18 |
| Time per photo | 0.9 s | 0.9 s |
| Cost per photo | about $0.0001 | about $0.0001 |

Typing one record by hand takes roughly 90 seconds by my estimate.

What I learned from the misses:

- **Prompt v2** called transformers and utility cabinets "Electric Meter" because the list of types had no better fit, and it answered "Fire Extinguisher," which isn't an allowed type, so the checks refused that whole answer. That is the checks doing their job.
- **Prompt v3** spelled out what counts as "Other," what a serial number is and isn't, how to write sign text, and what each condition means. Asset type went to 18 of 18.
- **Serial numbers are the weak spot.** The model read a worn "T548" as "1548," took the casting year on a hydrant as its serial, and once made up a serial by mixing a tag number with digits from a phone number. Condition is also a judgment call it misses about 1 in 5 times.
- That is why a person approves every record. In my own test run, the model read the extinguisher's tag as "1276" instead of "P01276." I approved it once without catching it, removed it with the rollback script, and added it again with the right serial.

One honest caveat: I wrote the v3 rules after seeing the v2 misses on these same 18 photos, so part of the gain may be the rules fitting these photos. The fair test is new photos the model has never seen.

## Safeguards

- **Human approval:** nothing reaches the map without a named reviewer.
- **Strict checks:** answers with extra fields, wrong values or broken JSON are refused, not trimmed or guessed at.
- **Location:** a record never gets a location nobody chose. My first batch of photos had no GPS because camera location was off, and the app blocked every one until a location was entered.
- **Prompt injection:** text in a photo is treated only as something to read, and it can only end up as a field value that a person reviews.
- **Undo:** `python rollback.py <object id> "Your Name"` removes a record and logs who removed it.
- **Kill switch:** setting `WRITES_PAUSED=true` in `.env` stops all map writes without changing code.
- **Scoped keys:** the AWS user can only call one model. The ArcGIS key can only reach this one layer and expires after 90 days. Both live in local files that are never committed.
- **Reviewer correction rate:** the Results tab reads the audit log and shows how often reviewers had to change each field, so quality keeps being measured after the benchmark.

How the code itself is checked (rules, property tests, and a mutation check that plants 13 bugs and confirms the tests catch every one) is in [VERIFICATION.md](VERIFICATION.md).

## Run it yourself

You need Python 3.11 or newer, an AWS account with Bedrock access to Nova Lite in us-east-1, and an ArcGIS Location Platform account (the free tier is plenty).

```
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Fill in `.env`:

- `ARCGIS_LAYER_URL`: your hosted point layer's URL ending in `/FeatureServer/0`. The layer needs five string fields: `asset_type`, `serial_number`, `reading_value`, `condition`, `notes`, with Add and Delete editing turned on.
- `ARCGIS_API_KEY`: an API key with item access to that layer only.
- AWS credentials go through `aws configure`, not this file.

Then:

```
streamlit run app.py
```

To run the benchmark on your own photos, put them in `benchmark/photos/`, list the correct answers in `benchmark/labels.csv`, and run:

```
python benchmark.py --manual-seconds 90
```

Tests:

```
python -m pytest -q tests
python mutation_check.py
```

## Built with

Python, Streamlit, AWS Bedrock (Amazon Nova Lite), Pydantic, ArcGIS REST API, pytest, GitHub Actions.
