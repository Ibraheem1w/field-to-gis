import io
import json
import sys
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402

GOOD = {"asset_type": "Fire Hydrant", "serial_number": "H-1043", "reading_value": "N/A",
        "condition": "Good", "notes": "Red hydrant on a corner."}


class FakeBedrock:
    def __init__(self, text):
        self.text = text

    def converse(self, **kwargs):
        return {"output": {"message": {"content": [{"text": self.text}]}},
                "usage": {"inputTokens": 1500, "outputTokens": 80}}


def photo_bytes(size=(4032, 3024), gps=True):
    img = Image.new("RGB", size, "red")
    exif = Image.Exif()
    if gps:
        exif[0x8825] = {1: "N", 2: (40.0, 30.0, 3.0), 3: "W", 4: (74.0, 26.0, 50.0)}
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    buf.seek(0)
    return buf


def test_big_photo_is_shrunk_and_gps_is_read():
    data, gps = core.prepare_image(photo_bytes())
    assert max(Image.open(io.BytesIO(data)).size) <= core.MAX_SIDE_PX
    assert gps == pytest.approx((40.500833, -74.447222), abs=1e-5)


def test_photo_without_gps():
    assert core.prepare_image(photo_bytes(gps=False))[1] is None


def test_answer_in_code_fences_is_accepted():
    text = "```json\n" + json.dumps(GOOD) + "\n```"
    assert core.check_answer(text).serial_number == "H-1043"


@pytest.mark.parametrize("change", [{"condition": "Excellent"}, {"serial_number": ""},
                                    {"asset_type": "Tree"}, {"notes": "x" * 251}])
def test_bad_answers_are_blocked(change):
    with pytest.raises(ValidationError):
        core.check_answer(json.dumps({**GOOD, **change}))


def test_no_json_is_blocked():
    with pytest.raises(ValueError):
        core.check_answer("I could not read this photo.")


def test_read_photo_returns_text_time_and_tokens():
    text, secs, tin, tout = core.read_photo(FakeBedrock(json.dumps(GOOD)), "m", b"img")
    assert json.loads(text) == GOOD and secs >= 0 and (tin, tout) == (1500, 80)


def test_cost_uses_token_prices():
    assert core.cost(1000, 1000) == pytest.approx(core.PRICE_IN + core.PRICE_OUT)


def test_arcgis_payload(monkeypatch):
    sent = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"addResults": [{"success": True, "objectId": 7}]}

    def fake_post(url, data, timeout):
        sent.update(url=url, data=data)
        return Resp()

    monkeypatch.setattr(core.requests, "post", fake_post)
    core.add_to_arcgis("https://x/FeatureServer/0/", "KEY", core.AssetRecord(**GOOD), 40.5, -74.4)
    feature = json.loads(sent["data"]["features"])[0]
    assert sent["url"] == "https://x/FeatureServer/0/addFeatures"
    assert sent["data"]["token"] == "KEY"
    assert feature["geometry"] == {"x": -74.4, "y": 40.5, "spatialReference": {"wkid": 4326}}
    assert feature["attributes"]["serial_number"] == "H-1043"


def test_answer_with_extra_fields_is_blocked():
    # e.g. text in a photo talked the model into adding its own field
    with pytest.raises(ValidationError):
        core.check_answer(json.dumps({**GOOD, "approved": True}))


def test_impossible_gps_is_treated_as_missing():
    img = Image.new("RGB", (10, 10))
    exif = img.getexif()
    exif[0x8825] = {1: "N", 2: (95.0, 0.0, 0.0), 3: "W", 4: (74.0, 0.0, 0.0)}
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    buf.seek(0)
    assert core.prepare_image(buf)[1] is None


def test_changed_fields():
    edited = {**GOOD, "serial_number": "H-1044"}
    assert core.changed_fields(GOOD, edited) == ["serial_number"]
    assert core.changed_fields(GOOD, dict(GOOD)) == []


def test_audit_log_and_review_summary(tmp_path):
    log = tmp_path / "logs" / "audit.jsonl"
    core.log_event(log, event="approved", object_id=1, changed_fields=[])
    core.log_event(log, event="approved", object_id=2, changed_fields=["serial_number"])
    core.log_event(log, event="approved", object_id=3, changed_fields=["serial_number", "condition"])
    core.log_event(log, event="removed", object_id=3)
    events = core.read_log(log)
    assert all("time" in e for e in events)
    assert core.review_summary(events) == {"approved": 2, "edited": 1,
                                           "edits_by_field": {"serial_number": 1}}
    assert core.review_summary([]) is None


def test_remove_payload(monkeypatch):
    sent = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"deleteResults": [{"success": True}]}

    monkeypatch.setattr(core.requests, "post",
                        lambda url, data, timeout: sent.update(url=url, data=data) or Resp())
    core.remove_from_arcgis("https://x/FeatureServer/0", "KEY", 42)
    assert sent["url"] == "https://x/FeatureServer/0/deleteFeatures"
    assert sent["data"]["objectIds"] == "42"
