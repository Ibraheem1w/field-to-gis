"""Plant small bugs in core.py one at a time and confirm the tests catch each one.

If a planted bug survives, the tests have a blind spot.

    python mutation_check.py
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent

# (what the bug is, text in core.py, what it gets replaced with)
MUTATIONS = [
    ("west longitude not made negative", 'ref in ("S", "W")', 'ref in ("S",)'),
    ("seconds counted wrong in GPS", "s / 3600", "s / 60"),
    ("impossible GPS accepted", "-90 <= lat <= 90", "-900 <= lat <= 900"),
    ("photos not shrunk", "img.thumbnail((MAX_SIDE_PX, MAX_SIDE_PX))", "pass"),
    ("extra fields allowed", 'ConfigDict(extra="forbid")', 'ConfigDict(extra="ignore")'),
    ("notes limit loosened", "max_length=250", "max_length=300"),
    ("serial number can be empty", "serial_number: str = Field(min_length=1", "serial_number: str = Field(min_length=0"),
    ("any condition accepted", 'condition: Literal["Good", "Needs Maintenance", "Damaged", "Critical"]', "condition: str"),
    ("JSON cut at the first }", 'end = text.find("{"), text.rfind("}")', 'end = text.find("{"), text.find("}")'),
    ("reviewer edits not counted", "if model_answer.get(k) != approved[k]", "if False"),
    ("removed records still counted", 'approved = [e for e in approved if e["object_id"] not in removed]', "pass"),
    ("latitude and longitude swapped", '"geometry": {"x": lon, "y": lat', '"geometry": {"x": lat, "y": lon'),
    ("wrong ArcGIS endpoint for undo", "/deleteFeatures", "/addFeatures"),
]


def main():
    source = (ROOT / "core.py").read_text()
    survived = []
    for name, old, new in MUTATIONS:
        if source.count(old) != 1:
            sys.exit(f"Can't plant '{name}': the text to replace was not found exactly once in core.py")
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(ROOT / "tests", Path(tmp) / "tests")
            (Path(tmp) / "core.py").write_text(source.replace(old, new))
            run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "tests"],
                                 cwd=tmp, capture_output=True, text=True)
        caught = run.returncode != 0
        print(("caught    " if caught else "SURVIVED  ") + name)
        if not caught:
            survived.append(name)
    print(f"\n{len(MUTATIONS) - len(survived)} of {len(MUTATIONS)} planted bugs caught")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
