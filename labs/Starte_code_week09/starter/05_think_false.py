"""Checklist item: try think=False once, see what comes back, then leave it out.

    python labs\\Starte_code_week09\\starter\\05_think_false.py

Two calls on the same page (INV-002, the amounts group), identical except
for the `think` key. Nothing here is written to any file or fixture.
"""

from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

from app import vision
from app.checks import GROUPS

ROOT = Path(__file__).resolve().parents[3]
IMAGE = ROOT / "labs" / "Starte_code_week09" / "images" / "INV-002.png"
FIELDS = GROUPS["amounts"]


def call(think) -> None:
    body = {
        "model": vision.MODEL, "stream": False,
        "format": vision.flat_schema(FIELDS),
        "options": {"temperature": 0.0},
        "messages": [
            {"role": "system", "content": vision.SYSTEM},
            {"role": "user",
             "content": "Read these fields from the document: "
                        + ", ".join(FIELDS) + ".",
             "images": [vision.encode(IMAGE)]},
        ],
    }
    label = "think key left out (what the application does)"
    if think is not None:
        body["think"] = think
        label = f"think={think}"
    started = time.perf_counter()
    request = urllib.request.Request(
        vision.ENDPOINT, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=vision.TIMEOUT_S) as r:
        data = json.loads(r.read())
    seconds = time.perf_counter() - started
    msg = data.get("message") or {}
    content, thinking = msg.get("content") or "", msg.get("thinking") or ""
    parsed, why = vision.guard(content, thinking, data.get("done_reason") or "",
                               FIELDS)
    print(f"\n=== {label}")
    print(f"  seconds        {seconds:.1f}")
    print(f"  done_reason    {data.get('done_reason')}")
    print(f"  output tokens  {data.get('eval_count')}")
    print(f"  content        {content[:200]!r}")
    print(f"  thinking       {thinking[:120]!r}{' ...' if len(thinking) > 120 else ''}")
    print(f"  guard          {'ACCEPTED ' + str(parsed) if why is None else 'REFUSED: ' + why}")


if __name__ == "__main__":
    call(None)
    call(False)
