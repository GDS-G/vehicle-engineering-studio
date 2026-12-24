"""An invented car as a person's first drawings show it."""

import json
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parents[2] / "fixtures/generators/invented-traced-sedan.json"


def with_open_bays(data, merged):
    """The invented car without hood, trunk lid, lamps and grille; also without the rear window."""
    lines = data["outlines"]
    drawing = next(k for k, v in data["drawings"].items() if v["view"] == "plan")
    seen = {"windshield": "front", "backlight": "rear"}
    kept = {k: v for k, v in lines["windshield"].items() if k not in ("points", "view", "drawing")}

    def add(name, view, points, **more):
        source = next((lines[k]["drawing"] for k, v in seen.items() if v == view), drawing)
        lines[name] = kept | {"view": view, "drawing": source, "points": points} | more

    bay = [[-480, -610], [-480, 612], [300, 600], [690, 480], [740, 0], [690, -484], [300, -604]]
    add("engine-bay", "plan", bay, depth=450)
    rear = [[-3225, 600], [-3600, 560], [-3680, 300], [-3700, 0]]
    if merged:
        add("rear-bay", "plan", [[-2360, 0], [-2360, 380], [-2700, 480], *rear])
    else:
        add("trunk-bay", "plan", [[-3225, 0], *rear])
    add("grille", "front", [[-450, 420], [452, 420], [430, 600], [-428, 602]])
    add("lamp", "front", [[540, 480], [680, 480], [670, 590], [540, 590]])
    add("rear-panel", "rear", [[-420, 480], [420, 480], [420, 640], [-420, 640]])
    return data | {"slug": "invented-open-bays"}


ROUND_MM = 400.0  # How far the ends fall back at the sides of the car.


@pytest.fixture
def car_with_doors():
    """Door openings down to the sill, three sections, and windows traced a little unevenly."""
    data = json.loads(FIXTURE.read_text("utf-8"))
    lines = data["outlines"]
    data["slug"] = "invented-traced-doors"
    data["drawings"]["rear-view"] = data["drawings"]["front-view"] | {"view": "rear"}
    # Behind the rear wheels the underside rises 1 in 5 over 700 mm, up to the bumper.
    side = lines["side"]["points"]
    for i in range(80, 116):
        x, z = side[i]
        rise = min(max(0.2 * (-2860 - x), 0.0), 140.0)
        side[i] = [x, z + (rise if z < 217 else 140 * max(0.0, (600 - z) / 383))]
    # Seen from above, both ends are strongly rounded, and the line stops before the centre.
    nose, tail = max(p[0] for p in side), min(p[0] for p in side)
    middle = [p for p in lines["plan"]["points"] if tail + 430 < p[0] < nose - 430]
    round_end = [
        (ROUND_MM * (1 - (1 - (y / half) ** 2.2) ** (1 / 2.2)), y)
        for half in (middle[0][1], middle[-1][1])
        for y in (half * k / 20 for k in range(7, 20))
    ]
    front_end = [[round(nose - back, 1), round(y, 1)] for back, y in round_end[:13]]
    rear_end = [[round(tail + back, 1), round(y, 1)] for back, y in round_end[13:]]
    lines["plan"]["points"] = front_end + middle + rear_end[::-1]
    higher = [[y, 1.08 * z] for y, z in lines["hood"]["points"]]
    lines["trunk"] = lines["hood"] | {"x": -3400.0, "points": higher}
    side, front = lines.pop("front-window"), lines["windshield"]
    del lines["rear-window"]
    # fmt: off
    openings = {
        "front-door": [[-600, 230], [-610, 860], [-790, 960], [-1010, 1230], [-1180, 1310],
                       [-1360, 1310], [-1390, 230]],
        "rear-door": [[-1470, 230], [-1470, 1310], [-2020, 1290], [-2120, 950], [-2240, 600],
                      [-2330, 400], [-2330, 230]],
        "quarter": [[-2190, 970], [-2110, 1240], [-2230, 1200], [-2300, 970]],
    }
    # fmt: on
    for name, points in openings.items():
        lines[name] = side | {"points": points}
    front["points"] = [[-598, 975], [604, 982], [557, 1302], [-563, 1297]]
    # The rear window reaches below the trunk lid, as the opening of a bare body does.
    lines["backlight"] = front | {
        "view": "rear",
        "drawing": "rear-view",
        "points": [[-560, 870], [566, 872], [521, 1250], [-515, 1254]],
    }
    return data


@pytest.fixture
def open_car(car_with_doors):
    return with_open_bays(car_with_doors, merged=True)


@pytest.fixture
def car_with_trunk_open(car_with_doors):
    """The rear window and the trunk are two openings."""
    return with_open_bays(car_with_doors, merged=False)
