import json
import os
from pathlib import Path

import boto3
import streamlit as st
from dotenv import load_dotenv
from pydantic import ValidationError

from core import (ASSET_TYPES, CONDITIONS, PROMPT_VERSION, AssetRecord, add_to_arcgis,
                  changed_fields, check_answer, cost, log_event, photo_id, prepare_image,
                  read_log, read_photo, review_summary)

load_dotenv()
AWS_REGION = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
MODEL_ID = os.getenv("BEDROCK_MODEL_ID", "amazon.nova-lite-v1:0")
LAYER_URL = os.getenv("ARCGIS_LAYER_URL", "")
ARCGIS_KEY = os.getenv("ARCGIS_API_KEY", "")
# Kill switch: set WRITES_PAUSED=true in .env to stop all map writes at once.
WRITES_PAUSED = os.getenv("WRITES_PAUSED", "").lower() == "true"
RESULTS_FILE = Path(__file__).parent / "benchmark" / "results.json"
AUDIT_LOG = Path(__file__).parent / "logs" / "audit.jsonl"

st.set_page_config(page_title="Field to GIS", layout="wide")
st.title("Field to GIS: photo inspection prototype")
st.caption("A photo goes to AWS Bedrock, the answer is checked, a person approves it, "
           "then it is added to an ArcGIS map.")

with st.sidebar:
    st.header("Settings")
    st.write(f"Region: {AWS_REGION}")
    st.write(f"Model: {MODEL_ID}")
    st.write(f"Prompt version: {PROMPT_VERSION}")
    st.write("ArcGIS layer: " + ("set" if LAYER_URL else "missing, add it to .env"))
    st.write("ArcGIS key: " + ("set" if ARCGIS_KEY else "missing, add it to .env"))
    if WRITES_PAUSED:
        st.error("Map writes are paused (WRITES_PAUSED=true).")

for key in ("record", "raw_text", "seconds", "cost", "file_id", "photo_gps", "photo_id"):
    st.session_state.setdefault(key, None)

demo_tab, results_tab = st.tabs(["Demo", "Results and FAQ"])

with demo_tab:
    left, right = st.columns(2)

    with left:
        st.subheader("1. Upload a photo")
        uploaded = st.file_uploader("Photo of a meter, sign or hydrant", type=["jpg", "jpeg", "png"])

        if uploaded:
            # A new photo clears the last result so old fields never show for it.
            if st.session_state.file_id != uploaded.file_id:
                st.session_state.update(record=None, raw_text=None, seconds=None, cost=None,
                                        file_id=uploaded.file_id, photo_gps=None, photo_id=None)
            st.image(uploaded)

            if st.button("Read photo with Bedrock", type="primary"):
                with st.spinner("Reading the photo..."):
                    try:
                        image_bytes, st.session_state.photo_gps = prepare_image(uploaded)
                        st.session_state.photo_id = photo_id(image_bytes)
                        client = boto3.client("bedrock-runtime", region_name=AWS_REGION)
                        text, seconds, tokens_in, tokens_out = read_photo(client, MODEL_ID, image_bytes)
                        st.session_state.update(raw_text=text, seconds=seconds,
                                                cost=cost(tokens_in, tokens_out))
                        st.session_state.record = check_answer(text).model_dump()
                        log_event(AUDIT_LOG, event="read", actor="model", photo=st.session_state.photo_id,
                                  model_id=MODEL_ID, prompt_version=PROMPT_VERSION, passed=True,
                                  seconds=round(seconds, 2), cost=st.session_state.cost, answer=text)
                    except (ValueError, ValidationError) as err:
                        # json.JSONDecodeError is a ValueError, so bad JSON lands here too.
                        st.session_state.record = None
                        log_event(AUDIT_LOG, event="read", actor="model", photo=st.session_state.photo_id,
                                  model_id=MODEL_ID, prompt_version=PROMPT_VERSION, passed=False,
                                  answer=st.session_state.raw_text, error=str(err)[:300])
                        st.error(f"The model's answer did not pass the checks, so nothing was saved. {err}")
                    except Exception as err:
                        st.session_state.record = None
                        st.error(f"Bedrock call failed: {err}")

            if st.session_state.seconds:
                st.caption(f"Bedrock took {st.session_state.seconds:.1f} seconds, "
                           f"about ${st.session_state.cost:.5f} for this photo")

    with right:
        st.subheader("2. Review and approve")
        data = st.session_state.record

        if not data:
            st.write("Read a photo first. The fields will show up here for you to check.")
        else:
            st.info("Check every field against the photo. Nothing is saved until you approve.")
            gps = st.session_state.photo_gps
            if gps:
                st.caption("Location taken from the photo's GPS data.")
            else:
                st.warning("This photo has no GPS data. Enter the location before approving.")

            with st.form("review"):
                asset_type = st.selectbox("Asset type", ASSET_TYPES, index=ASSET_TYPES.index(data["asset_type"]))
                serial = st.text_input("Serial number or asset ID", value=data["serial_number"])
                reading = st.text_input("Reading or sign text", value=data["reading_value"])
                condition = st.selectbox("Condition", CONDITIONS, index=CONDITIONS.index(data["condition"]))
                notes = st.text_area("Notes", value=data["notes"])
                reviewer = st.text_input("Your name (recorded as the approver)")
                c1, c2 = st.columns(2)
                lat = c1.number_input("Latitude", value=gps[0] if gps else None,
                                      min_value=-90.0, max_value=90.0, format="%.6f")
                lon = c2.number_input("Longitude", value=gps[1] if gps else None,
                                      min_value=-180.0, max_value=180.0, format="%.6f")
                approved = st.form_submit_button("Approve and add to map", type="primary")

            if approved:
                if WRITES_PAUSED:
                    st.warning("Map writes are paused. Remove WRITES_PAUSED from .env to turn them back on.")
                elif not LAYER_URL or not ARCGIS_KEY:
                    st.warning("Add ARCGIS_LAYER_URL and ARCGIS_API_KEY to your .env file first.")
                elif lat is None or lon is None:
                    st.warning("Enter a latitude and longitude first.")
                elif not reviewer.strip():
                    st.warning("Enter your name so the log shows who approved this record.")
                else:
                    try:
                        # The reviewer's edits go through the same checks as the model's answer.
                        final = AssetRecord(asset_type=asset_type, serial_number=serial.strip(),
                                            reading_value=reading.strip(), condition=condition,
                                            notes=notes.strip())
                        result = add_to_arcgis(LAYER_URL, ARCGIS_KEY, final, lat, lon)
                        added = (result.get("addResults") or [{}])[0]
                        if added.get("success"):
                            log_event(AUDIT_LOG, event="approved", actor=reviewer.strip(),
                                      photo=st.session_state.photo_id,
                                      object_id=added["objectId"], model_id=MODEL_ID,
                                      prompt_version=PROMPT_VERSION,
                                      changed_fields=changed_fields(data, final.model_dump()),
                                      location="photo GPS" if gps else "entered by reviewer")
                            st.success(f"Added to the map. Object ID {added['objectId']}. "
                                       f"To undo it, run: python rollback.py {added['objectId']} \"{reviewer.strip()}\"")
                        else:
                            st.error(f"ArcGIS did not accept the record: {result}")
                    except ValidationError as err:
                        st.error(f"Fix these fields before saving: {err}")
                    except Exception as err:
                        st.error(f"ArcGIS request failed: {err}")

            with st.expander("What the model returned"):
                st.code(st.session_state.raw_text or "", language="json")

with results_tab:
    st.subheader("Benchmark")
    if RESULTS_FILE.exists():
        r = json.loads(RESULTS_FILE.read_text())
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Fields read correctly", f"{r['field_accuracy']:.0%}",
                  f"{r['fields_correct']} of {r['fields_total']}", delta_color="off")
        c2.metric("Answers that passed the checks", f"{r['passed_checks']} of {r['photos']}")
        c3.metric("Average Bedrock time", f"{r['avg_seconds']:.1f} s")
        c4.metric("Average cost per photo", f"${r['avg_cost']:.5f}")
        if r.get("manual_seconds"):
            st.write(f"Typing one record into ArcGIS by hand took me about {r['manual_seconds']:.0f} seconds, "
                     f"against {r['avg_seconds']:.1f} seconds for Bedrock plus the time to review it.")
        if r.get("prompt_version") != PROMPT_VERSION:
            st.warning("The prompt changed since this benchmark ran. Rerun benchmark.py before quoting these numbers.")
        st.caption(f"{r['photos']} of my own photos, run on {r['run_date']} with {r['model_id']}, "
                   f"prompt version {r.get('prompt_version', '?')}. "
                   "Accuracy is checked against answers I wrote down before running them.")
    else:
        st.write("Not measured yet. Run benchmark.py on your photos to fill this in.")

    st.subheader("How often reviewers corrected the model")
    summary = review_summary(read_log(AUDIT_LOG))
    if summary:
        st.write(f"{summary['edited']} of {summary['approved']} approved records needed at least one "
                 "change from the reviewer.")
        if summary["edits_by_field"]:
            st.write("Fields changed most: " + ", ".join(
                f"{k} ({v})" for k, v in sorted(summary["edits_by_field"].items(), key=lambda x: -x[1])))
        st.caption("From the audit log in logs/audit.jsonl. This keeps measuring after the benchmark, "
                   "on real use.")
    else:
        st.write("No approved records yet.")

    st.subheader("Common questions")
    with st.expander("Can a wrong AI answer end up on the map?"):
        st.write("Every answer is checked for the right fields, allowed values and lengths. "
                 "Then a person reviews and approves it, and their edits are checked the same way. "
                 "Nothing is written to ArcGIS before approval.")
    with st.expander("Are photos stored?"):
        st.write("The app keeps the photo in memory while it runs and does not save it to disk. "
                 "It is sent to Bedrock over HTTPS. AWS says Bedrock does not use prompts or "
                 "images to train its models.")
    with st.expander("What can the ArcGIS key do?"):
        st.write("It is limited to this one layer, and it is kept in a .env file that is never "
                 "committed. The app writes as itself, not as a person's account, and the log records "
                 "which person approved each record. Setting WRITES_PAUSED=true stops all writes at once.")
    with st.expander("What if text in a photo tries to trick the model?"):
        st.write("The prompt tells the model that text in a photo is something to read, not an "
                 "instruction. The answer can only fill the five fields with allowed values, extra "
                 "fields are refused, and a person still approves every record.")
    with st.expander("Can an approved record be undone, and is there a record of who approved what?"):
        st.write("Every read, approval and removal is written to an audit log with the time, who did it "
                 "(the model or the named reviewer), the model and prompt version, and which fields the "
                 "reviewer changed. Any approved record can be removed "
                 "with rollback.py and its object ID.")
    with st.expander("Do we need to replace our ArcGIS setup?"):
        st.write("No. It writes to an existing hosted feature layer through the standard ArcGIS REST API.")
