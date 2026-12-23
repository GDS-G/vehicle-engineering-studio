"""python -m ves.cad --recipe fixtures/cad/rim.json --output Build/rim"""

import argparse
import json
import sys
from pathlib import Path

from ves.cad.report import CadError
from ves.cad.worker import DEFAULT_TIMEOUT_S, run_recipe


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m ves.cad", description=__doc__)
    parser.add_argument("--recipe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    args = parser.parse_args()
    try:
        result = run_recipe(args.recipe, args.output, timeout_s=args.timeout)
    except CadError as error:
        failure = {
            "status": "fail",
            "code": error.code,
            "message": error.message,
            "step_id": error.step_id,
            "evidence": str(error.evidence) if error.evidence else None,
        }
        print(json.dumps(failure, indent=2), file=sys.stderr)
        return 1
    print(result.report.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
