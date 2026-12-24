"""Load the CAD library with the Python of a package, and see where its libraries came from.

    Build\\package\\python\\python.exe tools\\package\\check_loaded.py

A Visual C++ library from Windows' own folder is one that another computer may not have.
"""

import sys
from pathlib import Path

import build123d  # noqa: F401
import psutil

from ves.service import ArtifactStore  # noqa: F401

home = Path(sys.prefix).resolve()
own = [p for p in sys.path if p and not Path(p).resolve().is_relative_to(home)]
if own != [str(Path(__file__).parent)] and own:
    raise SystemExit(f"This Python looks outside its own folder: {own}")
loaded = [Path(m.path) for m in psutil.Process().memory_maps()]
runtime = [p for p in loaded if p.name.lower().startswith(("msvcp", "vcruntime", "vcomp"))]
foreign = [str(p) for p in runtime if not p.resolve().is_relative_to(home)]
print(f"{len(loaded)} files loaded. Visual C++: {', '.join(sorted(p.name for p in runtime))}")
if sys.platform == "win32" and (foreign or not runtime):
    raise SystemExit(f"Not from the package: {foreign or 'no Visual C++ library at all'}")
