"""The build stamp: which commit this image is, written when it was built.

The stamp is a file baked into the image by the build, not a setting. A running
process has no way to change it, so /version cannot report a commit the process
was not built from. A checkout that was never built has no stamp, and this reader
says so instead of inventing one.
"""

import json
from pathlib import Path

STAMP_PATH = Path(__file__).resolve().parent.parent / "build_info.json"

EMPTY = {"sha": None, "built_at": None}


def read_build_stamp(path: Path | None = None) -> dict:
    """Return the baked-in sha and build time, or nulls when this tree was never built."""
    target = path or STAMP_PATH
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return dict(EMPTY)
    if not isinstance(raw, dict):
        return dict(EMPTY)
    return {"sha": raw.get("sha"), "built_at": raw.get("built_at")}
