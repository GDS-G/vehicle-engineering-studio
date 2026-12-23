"""python -m ves.generators build --blueprint fixtures/generators/ladder.json --output Build/x"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ves.cad.report import CadError
from ves.generators import commonworlds
from ves.generators.blueprint import BlueprintError, blueprint_text, load_blueprint
from ves.generators.build import (
    DEFAULT_TIMEOUT_S,
    GeneratorError,
    build,
    check_output,
    plan,
    write_plan,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m ves.generators")
    commands = parser.add_subparsers(dest="command", required=True)
    names = commands.add_parser("list", help="names of the vehicles in a source file")
    names.add_argument("--source", type=Path, required=True)
    read = commands.add_parser("import", help="turn one vehicle into a blueprint")
    read.add_argument("--source", type=Path, required=True)
    read.add_argument("--outlines", type=Path)
    read.add_argument("--vehicle", required=True)
    read.add_argument("--output", type=Path, required=True)
    for name, text in (
        ("plan", "write the recipes and what was assumed, without the CAD kernel"),
        ("build", "build the parts and check them"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("--blueprint", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        if name == "build":
            command.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    return parser


def _run(args) -> int:
    if args.command == "list":
        print("\n".join(commonworlds.vehicle_names(args.source)))
        return 0
    if args.command == "import":
        blueprint = commonworlds.import_vehicle(args.source, args.vehicle, args.outlines)
        check_output(blueprint, args.output)
        args.output.write_text(blueprint_text(blueprint), "utf-8", newline="\n")
        return 0
    blueprint = load_blueprint(args.blueprint)
    if args.command == "plan":
        print(json.dumps(write_plan(plan(blueprint), args.output), indent=1))
        return 0
    record = build(blueprint, args.output, args.timeout)
    short = {
        k: record.get(k) for k in ("result", "left_out", "build", "checks", "measuring_failed")
    }
    print(json.dumps(short, indent=1))
    return 0 if record["result"] == "pass" else 1


def main() -> int:
    try:
        return _run(_parser().parse_args())
    except (BlueprintError, GeneratorError, CadError, OSError) as error:
        code = getattr(error, "code", "invalid_blueprint")
        code = code if isinstance(code, str) else "file_error"
        if isinstance(error, OSError):
            code = "file_error"
        print(json.dumps({"status": "fail", "code": code, "message": str(error)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
