"""Run every photo in benchmark/photos through Bedrock and compare the answers to labels.csv.

Write the correct answers in labels.csv before you run this, so the check is fair.

    python benchmark.py
    python benchmark.py --manual-seconds 45   (your own timed average for typing one record by hand)

Writes benchmark/results.csv (one row per photo) and benchmark/results.json (the totals the app shows).
"""

import argparse
import csv
import json
import os
from datetime import date
from pathlib import Path

import boto3
from dotenv import load_dotenv
from pydantic import ValidationError

from core import PROMPT_VERSION, check_answer, cost, prepare_image, read_photo

FIELDS = ["asset_type", "serial_number", "reading_value", "condition"]
HERE = Path(__file__).parent / "benchmark"


def same(a, b):
    return " ".join(str(a).split()).casefold() == " ".join(str(b).split()).casefold()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manual-seconds", type=float, default=None)
    args = parser.parse_args()

    load_dotenv()
    region = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
    model_id = os.getenv("BEDROCK_MODEL_ID", "amazon.nova-lite-v1:0")
    client = boto3.client("bedrock-runtime", region_name=region)

    with open(HERE / "labels.csv", newline="") as f:
        labels = list(csv.DictReader(f))
    missing = [x["filename"] for x in labels if not (HERE / "photos" / x["filename"]).exists()]
    if missing:
        raise SystemExit(f"These photos are in labels.csv but not in benchmark/photos: {missing}")

    rows, correct, total, passed, seconds, dollars = [], 0, 0, 0, [], []
    for label in labels:
        photo = HERE / "photos" / label["filename"]
        image_bytes, gps = prepare_image(photo)
        text, secs, tokens_in, tokens_out = read_photo(client, model_id, image_bytes)
        seconds.append(secs)
        dollars.append(cost(tokens_in, tokens_out))

        row = {"filename": label["filename"], "seconds": round(secs, 2), "had_gps": gps is not None}
        try:
            record = check_answer(text).model_dump()
            passed += 1
            row["passed_checks"] = True
        except (ValueError, ValidationError):
            record = {}
            row["passed_checks"] = False

        for field in FIELDS:
            ok = same(record.get(field, ""), label[field])
            row[field] = "ok" if ok else f"got {record.get(field, '(none)')!r}, expected {label[field]!r}"
            correct += ok
            total += 1
        rows.append(row)
        print(label["filename"], "passed" if row["passed_checks"] else "FAILED checks", f"{secs:.1f}s")

    with open(HERE / "results.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    summary = {
        "photos": len(labels),
        "passed_checks": passed,
        "fields_correct": correct,
        "fields_total": total,
        "field_accuracy": correct / total,
        "avg_seconds": sum(seconds) / len(seconds),
        "avg_cost": sum(dollars) / len(dollars),
        "manual_seconds": args.manual_seconds,
        "model_id": model_id,
        "prompt_version": PROMPT_VERSION,
        "run_date": date.today().isoformat(),
    }
    (HERE / "results.json").write_text(json.dumps(summary, indent=2))
    print(f"\n{correct} of {total} fields correct ({correct / total:.0%}), "
          f"{passed} of {len(labels)} answers passed the checks, "
          f"{summary['avg_seconds']:.1f}s and ${summary['avg_cost']:.5f} per photo on average")


if __name__ == "__main__":
    main()
