# Reference drawings

`ves.references` traces lines from drawings and measures how far a rendered body is from them.

```
uv sync --locked --extra cad
uv run python -m ves.references --sheet FOLDER/sheet.json --output FOLDER/run-1 --render RENDER/left.json
```

Drawings, sheets and results are private. The command refuses folders inside a Git checkout. Tests
use invented drawings only.

## Steps

1. Write a sheet (`ves.tracing.v1`, see `src/ves/references/sheet.py`). For each view it names the
   image (PNG, JPEG, WebP or TIFF) and its SHA-256, two points with their real distance, and the
   vehicle origin. Instead of a
   point, mark at least five points around a wheel arch; its centre is used. That is exact across the
   drawing but not down, so a length between arches must run across. For a bare body shell
   take the wheelbase, because its length lacks the bumpers.
2. For each line, give its name, its kind and a few points along it. The program follows the stroke
   between them. It never chooses a name.
3. Look at `<view>.overlay.png`. Move or add marks where a traced line leaves the drawing.
4. When a line is right, a person puts their name in `confirmed_by`. Until then it is `proposed`.

A second known length in another direction shows whether the drawing is stretched or in perspective.
A drawing in perspective cannot be measured. For a stretched one, give `vertical_scale` as well; the
report then says that both scales are used. The difference is stated in `second_lengths` and counts
in the accuracy of the lines.

If two views disagree, name the view to trust for lengths, widths or heights in `governs`. The
conflict stays in the report.

## Result

`traced.json` holds each line in vehicle axes with its accuracy in mm. It also lists what was
refused, and lines whose ends lie at different places in two views. Nothing is averaged.

With `--render`, every line is compared with the edges of the same kind in the `ves.view.v1` image.

| Check | Limit |
| --- | --- |
| 95% of the line lies near an edge of its kind | 5 mm plus the accuracy of the line |
| Part of the line without such an edge within 60 mm | 5% |
| Closed outline: 95% of it, from drawing to render and back | 5 mm plus the accuracy of the line |
| Farthest place of any line | 10 mm plus the accuracy of the line |
| Longest stretch without such an edge | 30 mm |
| Control: the line moved sideways by 10 mm plus its accuracy is measured as moved, and fails | 2 mm |

`far` lists every place more than 10 mm off, with its position in vehicle axes and its length. Without
an edge near enough to measure, `off_mm` is null.

| `result` | Meaning | Exit code |
| --- | --- | --- |
| `pass` | Every render was compared, every line is confirmed and known to 10 mm or better, all checks hold | 0 |
| `fail` | A check failed, a line was refused, or two sources disagree | 1 |
| `incomplete` | Nothing failed, but `incomplete` says what is not shown yet | 3 |

Exit code 2 means that the run did not start.

## Known limits

- A line moved along itself is not noticed, because distances are measured square to the line.
- The nearest edge of the same kind is used. It can belong to another line that runs close by.
- Traced lines are not written into a blueprint yet.
- Closed outlines have no control yet.
