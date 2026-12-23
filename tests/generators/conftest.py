"""An invented car as a person's first drawings show it."""

import json
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parents[2] / "fixtures/generators/invented-traced-sedan.json"


@pytest.fixture
def car_with_doors():
    """Door openings down to the sill, three sections, and windows traced a little unevenly."""
    data = json.loads(FIXTURE.read_text("utf-8"))
    lines = data["outlines"]
    data["slug"] = "invented-traced-doors"
    data["drawings"]["rear-view"] = data["drawings"]["front-view"] | {"view": "rear"}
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
