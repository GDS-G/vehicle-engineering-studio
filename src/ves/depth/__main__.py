"""python -m ves.depth --request request.json --output folder"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

from .match import DepthError
from .request import run, run_grids


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m ves.depth")
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="a new folder")
    parser.add_argument(
        "--grids", action="store_true", help="only write enlarged pictures with a grid, for marking"
    )
    args = parser.parse_args()
    try:
        if args.grids:
            written = run_grids(args.request, args.output)
            print(json.dumps({"status": "pass", "pictures": written}, indent=1))
            return 0
        found = run(args.request, args.output)
    except (DepthError, ValidationError, OSError) as error:
        print(json.dumps({"status": "fail", "message": str(error)}), file=sys.stderr)
        return 1
    proposed = Counter((s.name, s.view) for s in found.suggestions)
    summary = {
        "status": "pass",
        "lines": len(found.features),
        "heights": sum(len(f.levels) for f in found.features),
        "open": Counter(o.reason for f in found.features for o in f.open),
        "marks": {m.name: m.open or round(m.z_mm, 1) for m in found.marks},
        "steps": {s.name: s.open or {"unknown_depths": s.unknown} for s in found.steps},
        "ridges": {r.name: r.open or r.direction or "direction unknown" for r in found.ridges},
        "seams": {s.name: s.status for s in found.seams},
        "concerns": Counter(c.reason for c in found.concerns),
        "pictures": {p.view: p.reason for p in found.pictures},
        # Before each picture was stretched to the written sizes. Look at any above 10 mm.
        "warnings": {p.view: p.warnings for p in found.pictures if p.warnings},
        "tilts": {
            t.view: {
                "degrees": round(t.degrees, 1),
                "error": round(t.error_degrees, 1),
                "across_mm": round(t.across_mm),
                "corrected": t.corrected,
                "left_out": t.left_out,
            }
            for t in found.tilts
        },
        "shifts": {
            s.view: {
                "bottom_mm": round(s.bottom_mm, 1) if s.checked else None,
                "top_mm": round(s.top_mm, 1) if s.checked else None,
                "checked": s.checked,
                "corrected": s.corrected,
                "left_out": s.left_out,
            }
            for s in found.shifts
        },
        "suggestions": {f"{n} in {v}": k for (n, v), k in proposed.items()},
        "size_differences_mm": {
            p.view: {f.axis: round(f.size_difference_mm, 1) for f in p.fits if f.size_difference_mm}
            for p in found.pictures
        },
    }
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
