"""python -m ves.references: trace drawings and compare renders with them."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m ves.references", description=__doc__)
    parser.add_argument("--sheet", type=Path, required=True, help="ves.tracing.v1 file")
    parser.add_argument("--output", type=Path, required=True, help="new folder, outside Git")
    parser.add_argument(
        "--render", type=Path, action="append", default=[], help="ves.view.v1 file, repeatable"
    )
    args = parser.parse_args()
    try:
        from ves.references.report import run

        record = run(args.sheet, args.output, args.render)
    except ImportError as error:
        print(f"Missing package: {error.name}. Run uv sync --extra cad", file=sys.stderr)
        return 2
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 2
    short = {k: v for k, v in record.items() if k != "views"}
    short["lines"] = {
        view: {n["line"]: f"{n['state']}, within {n['accuracy_mm']} mm" for n in lines}
        for view, lines in record["views"].items()
    }
    print(json.dumps(short, indent=1))
    return {"pass": 0, "fail": 1, "incomplete": 3}[record["result"]]


if __name__ == "__main__":
    raise SystemExit(main())
