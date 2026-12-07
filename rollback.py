"""Remove an approved record from the ArcGIS layer and note it in the audit log.

    python rollback.py 42 "Your Name"
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from core import log_event, remove_from_arcgis

AUDIT_LOG = Path(__file__).parent / "logs" / "audit.jsonl"


def main():
    if len(sys.argv) != 3 or not sys.argv[1].isdigit() or not sys.argv[2].strip():
        sys.exit(__doc__)
    load_dotenv()
    object_id = int(sys.argv[1])
    result = remove_from_arcgis(os.environ["ARCGIS_LAYER_URL"], os.environ["ARCGIS_API_KEY"], object_id)
    removed = (result.get("deleteResults") or [{}])[0]
    if removed.get("success"):
        log_event(AUDIT_LOG, event="removed", actor=sys.argv[2].strip(), object_id=object_id)
        print(f"Removed object {object_id}")
    else:
        sys.exit(f"ArcGIS did not remove it: {result}")


if __name__ == "__main__":
    main()
