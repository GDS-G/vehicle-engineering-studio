# Heights from pictures

`ves.depth` finds the closed lines of a top picture and reads their heights from side and end
pictures. [ADR-010](../adr/010-depth-from-pictures.md) has the reasons, the results and the limits.

**The automatic search works on line drawings only.** For painted art use [marks](#marks-for-painted-art).
On soft painted renderings, with highlight strips and gradual
shading, it finds practically no usable height. It was tried on one real set. Do not trust the few
heights it gives there, whatever their confidence. The scales in `pictures` are still useful.

It needs the CAD packages: `uv sync --locked --extra cad`.

## Pictures

- Orthographic views on plain paper, with dark lines. The whole part must lie in the picture or its
  box, with some paper on all sides and no other drawing or text in it.
- The top picture is required. Forward is to the right in it, and the left side of the vehicle is up.
- Give at least one side picture and one end picture. Heights that both show are far safer.
- Views are named by the side one looks at: `left` shows the left side with the front at the left.

## Request

```json
{
  "format": "ves.depth.request.v1",
  "purpose": "private",
  "pictures": [
    {"view": "top", "file": "sheet.png", "mm_per_pixel": 2.0, "box": [0, 0, 700, 500]},
    {"view": "left", "file": "sheet.png", "mm_per_pixel": 2.0, "box": [0, 500, 700, 800]},
    {"view": "front", "file": "front.png", "mm_per_pixel": 2.0}
  ],
  "sizes": {"x": [-600, 600], "y": [-400, 400], "z": [0, 280]},
  "agreement_mm": 5,
  "decisions": [
    {"action": "confirm", "x": [250, 350], "y": [-250, 250], "side": "inside", "z_mm": 160,
     "source": "Read from the front view by a person"}
  ]
}
```

- `sizes` says where the outline of the part ends in the project frame, by its written sizes. The
  numbers are those of the part that the pictures show, not of the whole vehicle.
- `mm_per_pixel` may be up to 15% off on an axis with a written size.
- `centre_mm` is the project coordinate of the middle of the picture. It is needed only on an axis
  without a written size.
- `agreement_mm` is how far the same edge may be apart in two pictures after the fit. Use 0 for exact
  drawings. Drawn or generated art needs more. A larger value leaves more heights open.
- `decisions` add, confirm or reject a height. `add` needs `error_mm`.

```
uv run --locked python -m ves.depth --request request.json --output <new folder>
```

Output from private pictures is refused inside a Git checkout. Lines of a real vehicle are private
too, so never commit `depth.json`. `synthetic_test` is only for invented parts.

## Marks for painted art

With `marks` the tool measures only the marked features. All points are column and row of the file.

```json
"marks": [
  {"name": "vent", "means": "upper rim of the vent", "source": "Marked by an AI", "side": "inside",
   "outline": [[210, 120], [330, 120], [330, 190], [210, 190]],
   "lines": [{"view": "left", "points": [[212, 560], [328, 561]]}],
   "reach_px": 25}
],
"stations": [
  {"axis": "x", "written_mm": 350, "pixels": {"top": 520, "left": 521}}
]
```

- `lines` hold a level line where a side or end picture shows the same edge. `side` says whether that
  is the height inside or outside the outline. Two views from different directions are safer than one.
- `reach_px` is how far off the marks may be.
- `stations` are places between the ends with a written coordinate, such as the axles. Give them for
  every view that is stretched unevenly. They work with marks only.
- Without an outline a mark gives its height in `marks`, but no feature for the generators.

Work in rounds:

1. Mark roughly and run the tool.
2. Look at every `check-<view>.png`. Orange is the mark, green the edge that was found, red are edges
   between which the tool could not decide, and blue other edges within reach of the mark. Check that green lies on the edge that `means` names.
   "another edge near" means that a rough mark cannot tell the green and the blue edge apart; the
   heights are in `others_mm`, the distances of outlines in `outline_others_mm`. "beside white" warns of another edge seen through an opening, such as a rear window behind the
   windshield.
3. Move the marks to within a few pixels, set `reach_px` to about 8, and run again.

The check pictures contain the art, so they are as private as the art.

| `open` of a mark | Meaning |
|---|---|
| `conflict` | The pictures show different heights |
| `misplaced` | A line lies beside the outline, so the marks do not show the same feature |
| `unmeasured` | No clear edge near any line; `status` of each line says why |

## Result

`depth.json` holds `features`, each with its line, `levels` (settled heights) and `open` (unsettled
ones). `pair` names the same line on the other side of the vehicle. `source.json` holds the request and the SHA-256 of each picture.

| Reason | Meaning | What helps |
|---|---|---|
| `conflict` | Pictures show different heights, or one shows nothing that high there | Decide which picture is right |
| `ambiguous` | Several edges fit | A picture from another direction, or a decision |
| `shared` | The one edge also fits other lines | The same |
| `covered` | Something in front may hide the real lower edge | The same |
| `weak` | Chance could explain the match | The same, or a smaller `agreement_mm` if it is true |

First look at `pictures`: a scale far from 1 means a wrong `mm_per_pixel`, a wrong size, or something
else in the picture. Everything that is not listed as a level is unknown, not flat.
