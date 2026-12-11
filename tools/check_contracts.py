"""Generate or verify the committed Pydantic contract snapshot."""

import json
import sys
from pathlib import Path

from ves.contracts import contract_schema

target = Path(__file__).resolve().parents[1] / "contracts" / "foundation-v1.json"
expected = json.dumps(contract_schema(), sort_keys=True, indent=2) + "\n"
if "--write" in sys.argv:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(expected, encoding="utf-8")
elif not target.exists() or target.read_text("utf-8") != expected:
    raise SystemExit("Contract drift: uv run python tools/check_contracts.py --write")
else:
    print("Foundation contract snapshot matches the implementation")
