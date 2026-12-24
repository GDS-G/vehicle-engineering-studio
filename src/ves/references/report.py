"""Runs a whole sheet: traces every mark, draws the lines over the drawing, and compares renders."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from ves.references import combine, compare
from ves.references.sheet import DrawnView, Sheet
from ves.references.trace import Traced, trace

COLOURS = {"outline": "#d62728", "boundary": "#1f77b4", "crease": "#2ca02c"}
WIDEST = 10_000  # Largest side of an overlay picture.


def check_folder(folder: Path) -> None:
    """Drawings and everything made from them are private and stay out of Git checkouts."""
    folder = folder.resolve()
    if any((parent / ".git").exists() for parent in (folder, *folder.parents)):
        raise ValueError(f"{folder} lies inside a Git checkout; drawings must stay outside")


def overlay(grey: np.ndarray, lines: list[Traced], path: Path) -> None:
    """The drawing in pale grey with each traced line and its name on top."""
    pale = Image.fromarray((255 - (255 - grey.astype(float)) * 0.45).astype(np.uint8))
    zoom = 2 if max(pale.size) * 2 <= WIDEST else 1
    picture = pale.resize([v * zoom for v in pale.size]).convert("RGB")
    pen = ImageDraw.Draw(picture)
    for line in lines:
        points = [tuple(p * zoom) for p in line.pixels]
        pen.line(points, fill=COLOURS[line.kind], width=zoom)
        state = "confirmed" if line.confirmed else "proposed"
        at = points[len(points) // 2]
        pen.text((at[0] + 6, at[1] + 6), f"{line.name} ({state})", fill=COLOURS[line.kind])
    picture.save(path)


def _line_record(view: DrawnView, line: Traced) -> dict:
    found = combine.coordinates(view.view, line)
    return {
        "line": line.name,
        "kind": line.kind,
        "state": "confirmed" if line.confirmed else "proposed",
        "accuracy_mm": line.accuracy_mm,
        "faint": line.faint,
        **{axis: [round(float(v), 2) for v in values] for axis, values in found.items()},
    }


def _unproven(record: dict, renders: list[compare.Render]) -> list[str]:
    """Why the run proves less than a pass would say, although nothing failed."""
    found = []
    if not renders:
        found.append("No render was compared")
    compared = {c["view"] for c in record["comparison"]}
    for render in renders:
        if render.view not in compared:
            found.append(f"{render.view}: no line was compared with the render")
    for view, lines in record["views"].items():
        for line in lines:
            if line["state"] != "confirmed":
                found.append(f"{view}: nobody has confirmed the line {line['line']}")
            if line["accuracy_mm"] > compare.FAR_MM:
                found.append(
                    f"{view}: the line {line['line']} is only known to {line['accuracy_mm']} mm, "
                    f"which cannot show {compare.FAR_MM:.0f} mm"
                )
    return found


def run(sheet_path: Path, output: Path, renders: list[Path]) -> dict:
    """output must not exist. Lines that cannot be traced are reported, not left out silently."""
    for folder in (sheet_path.parent, output.parent):
        check_folder(folder)
    sheet = Sheet.model_validate_json(sheet_path.read_text("utf-8"))
    shown = [compare.load_render(path) for path in renders]
    unknown = {r.view for r in shown} - {v.view for v in sheet.views}
    if unknown:
        raise ValueError(f"No drawing for the rendered view: {', '.join(sorted(unknown))}")
    output.mkdir(parents=True)
    traced, record = {}, {"schema_version": "ves.traced.v1", "views": {}, "refused": []}
    for view in sheet.views:
        grey = compare.load_grey(sheet_path.parent / view.image, view.sha256)
        lines = traced[view.view] = []
        for mark in view.marks:
            try:
                lines.append(trace(grey, view, mark))
            except ValueError as error:
                record["refused"].append({"view": view.view, "reason": str(error)})
        overlay(grey, lines, output / f"{view.view}.overlay.png")
        record["views"][view.view] = [_line_record(view, line) for line in lines]
    record["stretched"] = [note for v in sheet.views for note in v.stretch()]
    checks = [v.second_length_check() for v in sheet.views]
    record["second_lengths"] = [c for c in checks if c is not None]
    record["scale_conflicts"] = [c for v in sheet.views for c in v.scale_conflicts()]
    record["view_conflicts"] = combine.conflicts(traced, sheet.governs)
    record["comparison"], record["controls"] = [], []
    for render in shown:
        for line in traced[render.view]:
            if line.kind == "outline":
                closed = next(
                    m.closed
                    for v in sheet.views
                    if v.view == render.view
                    for m in v.marks
                    if m.name == line.name
                )
                if closed:
                    record["comparison"].append(compare.outline(line, render))
                    continue
            record["comparison"].append(compare.measure(line, render))
            record["controls"].append(compare.control(line, render))
    # A conflict stays in the report, but no longer stops a run once a person chose the view.
    open_conflicts = [c for c in record["view_conflicts"] if c["governing"] is None]
    checks = record["comparison"] + record["controls"]
    good = all(c["result"] == "pass" for c in checks) and not (
        record["refused"] or record["scale_conflicts"] or open_conflicts
    )
    record["incomplete"] = _unproven(record, shown)
    record["result"] = "fail" if not good else "incomplete" if record["incomplete"] else "pass"
    (output / "traced.json").write_text(json.dumps(record, indent=1) + "\n", "utf-8")
    return record
