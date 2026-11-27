"""Homework: one document of your own, photographed, run through the sweep.

Run from the repository root, with the venv active.

  Your own document (you type the true amounts, read off the paper):

    python labs\\Starte_code_week09\\starter\\04_photo.py PHOTO.jpg ^
        --truth 727.35,123.65,851.00

  A photograph of one of the course documents (amounts come from the course):

    python labs\\Starte_code_week09\\starter\\04_photo.py PHOTO.jpg --doc INV-002

  The same photo under the sweep's degradations as well (one row each):

    ... --variants clean,scale=0.4,scale=0.4+jpeg=20,scale=0.4+blur=1.0

The three numbers of --truth are net, VAT and total, in that order, as plain
numbers with a dot. Typing them is the point: the score is only as good as
the truth you give it, so read them off the paper, not off the model.

A phone photo is several megapixels, and a very large image makes this model
think for a long time, so the photo is shrunk to --max-side pixels on its
longest side first (a COPY is read, the original is not touched). Say what
you used when you report the result.

NOTE for your own document: the checks are written for the course's invoices
(an invoice number like INV-001-LU, currency EUR, VAT 17 per cent). A
different kind of paper can fire them for reasons that have nothing to do
with the reading. That is a finding, and it goes in the report as one.
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageOps

from app.checks import (AUTO_APPROVE_LIMIT_EUR, GROUPS, classify,
                        code_triage, run_checks)
from app.vision import MODEL, read_group

ROOT = Path(__file__).resolve().parents[3]
TRUTH = ROOT / "labs" / "Starte_code_week09" / "images" / "ground_truth.json"


def truth_from(args) -> dict:
    if args.truth:
        net, vat, total = (float(x) for x in args.truth.split(","))
        return {"net_amount": net, "vat_amount": vat, "total_amount": total}
    if args.doc:
        return next(d for d in json.loads(TRUTH.read_text())["documents"]
                    if d["document_id"] == args.doc)
    raise SystemExit("give --truth net,vat,total  or  --doc INV-00x")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("photo")
    ap.add_argument("--doc", help="a course document this is a photo of")
    ap.add_argument("--truth", help="net,vat,total of your own document")
    ap.add_argument("--variants", default="clean",
                    help="comma separated, as in the sweep; default clean")
    ap.add_argument("--max-side", type=int, default=1600)
    args = ap.parse_args()
    truth = truth_from(args)

    img = ImageOps.exif_transpose(Image.open(args.photo)).convert("RGB")
    original = img.size
    img.thumbnail((args.max_side, args.max_side))
    tmp = Path(tempfile.mkdtemp()) / "photo.png"
    img.save(tmp)
    print(f"photo {Path(args.photo).name}: {original[0]}x{original[1]} -> "
          f"{img.size[0]}x{img.size[1]} (max side {args.max_side}), "
          f"model {MODEL}")
    print(f"truth: net {truth['net_amount']}  vat {truth['vat_amount']}  "
          f"total {truth['total_amount']}\n")

    rows = []
    for variant in [v for v in args.variants.split(",") if v]:
        fields, secs, problems = {}, 0.0, []
        for group, group_fields in GROUPS.items():
            res = read_group(tmp, group, group_fields, variant=variant)
            secs += res.elapsed_s
            if not res.ok:
                problems.append(f"{group}: {res.failure}")
            fields.update(res.fields if res.ok
                          else {f: None for f in group_fields})
        report = run_checks(fields)
        outcome = classify(truth, report)
        may_skip, why = code_triage(fields, report)
        rows.append((variant, outcome, secs, report, may_skip, why, problems))
        p = report.parsed
        print(f"[{variant}]  {secs:.0f} s  outcome {outcome}")
        print(f"    read  net {p.get('net')}  vat {p.get('vat')}  "
              f"total {p.get('total')}")
        print(f"    checks fired: {report.fired or 'none'}")
        print(f"    triage: {'AUTO-POST' if may_skip else 'GATE'}  ({why})")
        for problem in problems:
            print(f"    call failed: {problem}")
        print(flush=True)

    print(f"  limit {AUTO_APPROVE_LIMIT_EUR:.0f} EUR. One photo, one run per "
          f"row: an example, not a rate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
