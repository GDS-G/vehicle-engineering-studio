"""Commands: install pinned tools, or run the synthetic bridge smoke test."""

import argparse
import json
import sys
from pathlib import Path

from ves.mesh.toolchain import BLENDER_VERSION, install


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m ves.mesh")
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("install", help=f"download Blender {BLENDER_VERSION} and validator")
    setup.add_argument("--dest", type=Path, default=Path("Build/toolchain"))
    smoke = commands.add_parser("smoke", help="export and read back the synthetic assembly")
    smoke.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "install":
        print(f"VES_BLENDER_PATH={install('blender', args.dest)}")
        print(f"VES_GLTF_VALIDATOR_PATH={install('gltf-validator', args.dest)}")
        return 0
    from ves.mesh.bridge import export_assembly
    from ves.mesh.fixture import synthetic_assembly, synthetic_shapes

    report = export_assembly(synthetic_assembly(), synthetic_shapes(), args.output)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
