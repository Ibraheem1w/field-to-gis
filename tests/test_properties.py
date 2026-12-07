"""Property tests: one rule checked against thousands of generated inputs.

Seeded, so any failure can be replayed with SEED=n python -m pytest tests/test_properties.py
"""

import json
import os
import random
import string
import sys
from pathlib import Path

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402

SEED = int(os.getenv("SEED", "1"))
RUNS = 3000
FIELDS = ["asset_type", "serial_number", "reading_value", "condition", "notes"]


def random_text(rng, longest):
    return "".join(rng.choice(string.printable) for _ in range(rng.randint(0, longest)))


def random_value(rng, field):
    """Sometimes a valid value for the field, often something that breaks a rule."""
    allowed = {"asset_type": core.ASSET_TYPES, "condition": core.CONDITIONS}
    roll = rng.random()
    if field in allowed and roll < 0.5:
        return rng.choice(allowed[field])
    if roll < 0.8:
        return random_text(rng, 300)
    return rng.choice([None, 7, 3.5, True, [], {}, "", " "])


def valid_answer(rng):
    return {"asset_type": rng.choice(core.ASSET_TYPES),
            "serial_number": random_text(rng, 49) + "A",
            "reading_value": random_text(rng, 49) + "1",
            "condition": rng.choice(core.CONDITIONS),
            "notes": random_text(rng, 250)}


def generated_answer(rng):
    """Half start valid and get zero to two fields broken; half are random from scratch."""
    if rng.random() < 0.5:
        answer = valid_answer(rng)
        for field in rng.sample(FIELDS, rng.randint(0, 2)):
            if rng.random() < 0.3:
                del answer[field]
            else:
                answer[field] = random_value(rng, field)
    else:
        answer = {f: random_value(rng, f) for f in FIELDS if rng.random() < 0.9}
    if rng.random() < 0.1:
        answer[random_text(rng, 8) or "x"] = "extra"
    return answer


def follows_rules(answer):
    """The rules, written separately from AssetRecord so the two can disagree."""
    if set(answer) - set(FIELDS):
        return False
    for field in ["asset_type", "serial_number", "reading_value", "condition"]:
        if field not in answer or not isinstance(answer[field], str):
            return False
    if answer["asset_type"] not in core.ASSET_TYPES or answer["condition"] not in core.CONDITIONS:
        return False
    if not 1 <= len(answer["serial_number"]) <= 50 or not 1 <= len(answer["reading_value"]) <= 50:
        return False
    notes = answer.get("notes", "")
    return isinstance(notes, str) and len(notes) <= 250


def test_an_answer_is_accepted_only_when_it_follows_every_rule():
    rng = random.Random(SEED)
    for i in range(RUNS):
        answer = generated_answer(rng)
        try:
            record = core.check_answer(json.dumps(answer))
            accepted = True
        except (ValueError, ValidationError):
            accepted = False
        assert accepted == follows_rules(answer), f"run {i}, seed {SEED}: {answer!r}"
        if accepted:
            # what passes is exactly what the model said, nothing changed on the way
            assert record.model_dump() == {"notes": "", **answer}


def test_gps_always_lands_on_the_right_side_of_the_world():
    rng = random.Random(SEED)
    for i in range(RUNS):
        d, m, s = rng.randint(0, 179), rng.randint(0, 59), rng.uniform(0, 59.99)
        ref = rng.choice(["N", "S", "E", "W"])
        deg = core.to_degrees((d, m, s), ref)
        assert abs(abs(deg) - (d + m / 60 + s / 3600)) < 1e-9
        assert (deg < 0) == (ref in ("S", "W") and deg != 0), f"run {i}: {d} {m} {s} {ref}"


def test_reviewer_edits_are_counted_exactly():
    rng = random.Random(SEED)
    base = {"asset_type": "Fire Hydrant", "serial_number": "H-1", "reading_value": "N/A",
            "condition": "Good", "notes": ""}
    for _ in range(RUNS):
        edited = dict(base)
        picked = [f for f in FIELDS if rng.random() < 0.4]
        for f in picked:
            edited[f] = base[f] + "x"
        assert core.changed_fields(base, edited) == picked
