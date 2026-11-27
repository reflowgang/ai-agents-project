"""A sweep you can stop. Same reads and same scoring as 02_break.py --sweep.

Why this file exists: `02_break.py --sweep` prints nothing until the very end
(stdout is buffered when it is piped to `tee`) and writes its JSON only at the
end, so stopping it after two hours throws everything away. This one writes
every finished cell to a file the moment it is done, prints it at once, and
skips cells that are already in the file when you start it again.

    python -u 02c_sweep_live.py                      # all non-clean variants
    python -u 02c_sweep_live.py --variants "scale=0.4+jpeg=20"
    python -u 02c_sweep_live.py --docs INV-002,INV-003 --variants scale=0.4
    python 02c_sweep_live.py --summary               # table from the file, no model

A cell is one document under one variant (two model calls: identity and
amounts). Stop it with Ctrl-C at any time; what is finished is kept.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "project_spine"))

from checks import GROUPS, classify, run_checks, tally   # noqa: E402
from perturb import SWEEP                                # noqa: E402
from vision import read_group                            # noqa: E402

IMAGES = HERE.parent / "images"
DOCS = ["INV-001", "INV-002", "INV-003", "INV-004", "INV-005"]
CELLS = HERE / "w9_sweep_cells.jsonl"
SHORT = {"correct": "ok", "WRONG": "WRONG", "caught": "caught",
         "refused": "refuse", "false_alarm": "alarm"}


def truth_for(doc: str) -> dict:
    data = json.loads((IMAGES / "ground_truth.json").read_text())
    return next(r for r in data["documents"] if r["document_id"] == doc)


def load() -> dict:
    """{(variant, doc): record}. The last line for a cell wins."""
    cells = {}
    if CELLS.exists():
        for line in CELLS.read_text().splitlines():
            if line.strip():
                rec = json.loads(line)
                cells[(rec["variant"], rec["doc"])] = rec
    return cells


def has_transport_failure(rec: dict) -> bool:
    """A timeout or a refused connection says nothing about the model, so a
    cell that ended that way is run again instead of being kept."""
    return any((c.get("failure") or "").startswith("transport")
               for c in rec["calls"])


def run_cell(doc: str, variant: str) -> dict:
    fields, calls = {}, []
    for group, group_fields in GROUPS.items():
        res = read_group(IMAGES / f"{doc}.png", group, group_fields,
                         variant=variant)
        calls.append({"group": group, "ok": res.ok, "failure": res.failure,
                      "seconds": round(res.elapsed_s, 1),
                      "prompt_tokens": res.prompt_tokens,
                      "output_tokens": res.output_tokens,
                      "done_reason": res.done_reason})
        fields.update(res.fields if res.ok
                      else {f: None for f in group_fields})
    report = run_checks(fields)
    return {"doc": doc, "variant": variant,
            "outcome": classify(truth_for(doc), report),
            "parsed": report.parsed, "checks_fired": report.fired,
            "calls": calls, "seconds": round(sum(c["seconds"] for c in calls), 1),
            "when": time.strftime("%Y-%m-%d %H:%M")}


def summary(cells: dict, variants: list[str], docs: list[str]) -> None:
    print(f"\n{'variant':<22}" + "".join(f"{d[-3:]:>9}" for d in docs)
          + "     WRONG   seconds")
    print("-" * 90)
    for v in variants:
        row = [cells.get((v, d)) for d in docs]
        if not any(row):
            continue
        shown = "".join(f"{SHORT[r['outcome']] if r else '-':>9}" for r in row)
        done = [r for r in row if r]
        wrong = sum(r["outcome"] == "WRONG" for r in done)
        secs = sum(r["seconds"] for r in done)
        note = "" if len(done) == len(docs) else f"   ({len(done)} of {len(docs)} cells)"
        print(f"{v:<22}{shown}{wrong:>10}{secs:>9.0f}{note}")
    print("\n  '-' = not run yet. WRONG = wrong amount AND every check silent.")
    refusals = [r for r in cells.values() if r["outcome"] == "refused"]
    for r in refusals:
        why = next((c["failure"] for c in r["calls"] if c["failure"]), "")
        print(f"  refused: {r['variant']} {r['doc']}: {why[:90]}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", default=",".join(v for v in SWEEP if v != "clean"),
                    help="comma separated; default is every sweep variant but clean")
    ap.add_argument("--docs", default=",".join(DOCS))
    ap.add_argument("--summary", action="store_true",
                    help="print the table from the file and stop")
    ap.add_argument("--again", action="store_true",
                    help="run the named cells again even if they are in the "
                         "file (every run is appended; the table shows the last)")
    args = ap.parse_args()
    variants = [v for v in args.variants.split(",") if v]
    docs = [d for d in args.docs.split(",") if d]

    cells = load()
    if args.summary:
        summary(cells, variants, DOCS)
        return 0

    todo = [(v, d) for v in variants for d in docs
            if args.again or (v, d) not in cells
            or has_transport_failure(cells[(v, d)])]
    print(f"{len(todo)} cell(s) to run, {len(variants) * len(docs) - len(todo)} "
          f"already in {CELLS.name}. Ctrl-C keeps everything finished.\n")
    started = time.monotonic()
    try:
        for i, (variant, doc) in enumerate(todo, 1):
            rec = run_cell(doc, variant)
            with CELLS.open("a") as fh:
                fh.write(json.dumps(rec) + "\n")
            cells[(variant, doc)] = rec
            fired = "; ".join(rec["checks_fired"])[:60]
            print(f"[{i}/{len(todo)}] {variant:<20} {doc}  "
                  f"{SHORT[rec['outcome']]:<7} {rec['seconds']:>6.1f}s  "
                  f"total={rec['parsed'].get('total')}  {fired}", flush=True)
    except KeyboardInterrupt:
        print("\nstopped. Everything finished is in", CELLS.name)
    print(f"\nthis session: {time.monotonic() - started:.0f}s")
    summary(cells, variants, DOCS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
