"""Rails, crossmembers and mounts of a ladder frame: from the blueprint, or assumed when no drawing
shows them. Frame and body read them here, so that both know the same rail."""

from dataclasses import dataclass

from .curves import interpolate, spread
from .inputs import Inputs, MissingInput

Point = tuple[float, float, float]
RAIL_WIDTH, RAIL_HEIGHT = 75.0, 120.0
CROSS_WIDTH = 80.0
BESIDE_TYRE = 40.0  # Least space between tyre and rail.
BELOW_FLOOR = 65.0  # From a given floor down to the rail: floor, rubber mount and pad.
USUAL = "No drawing shows it; a usual place for a ladder frame"


@dataclass(frozen=True)
class Cross:
    """Like a member of the blueprint, but nobody drew it."""

    kind: str
    x: float
    y: float | None = None
    width: float | None = None


def rail_size(inputs: Inputs) -> tuple[float, float]:
    why = "No drawing shows it; a usual size for a ladder frame"
    return inputs.get("rail_width", RAIL_WIDTH, why), inputs.get("rail_height", RAIL_HEIGHT, why)


def rail_points(inputs: Inputs) -> list[Point]:
    """Centre line of the left rail, rear to front."""
    if (path := inputs.blueprint.rail_path) is not None:
        return path.points[::-1]
    front, rear = inputs.axles("ladder-frame")
    sizes = "front_overhang", "rear_overhang", "body_width", "ground_clearance"
    ahead, behind, wide, clearance = inputs.require("ladder-frame", *sizes)
    width, height = rail_size(inputs)
    y, half = 0.24 * wide, 0.0
    if (tyre := inputs.find("tyre_width")) is not None:
        half = tyre / 2
    for name in ("front_track", "rear_track"):
        if (track := inputs.find(name)) is not None:
            y = min(y, track / 2 - half - BESIDE_TYRE - width / 2)
    if y < width:
        raise MissingInput("ladder-frame", ["a track that leaves room for the rails"])
    diameter = inputs.find("tyre_diameter")
    z = clearance + 420 if diameter is None else 0.88 * diameter
    if (floor := inputs.find("floor_height")) is not None:
        z = min(z, floor - BELOW_FLOOR - height / 2)
    z = max(z, clearance + height / 2)
    inputs.assume(
        "rail_path",
        f"Straight, {y:.0f} mm from the centre plane and {z:.0f} mm above the ground",
        USUAL,
        "text",
    )
    return [(rear - 0.85 * behind, y, z), (front + 0.85 * ahead, y, z)]


def members(inputs: Inputs, kind: str, line: list[Point]) -> list:
    """Crossmembers or body mounts. line is the rail, rear to front."""
    if found := [m for m in inputs.blueprint.members if m.kind == kind]:
        return found
    front, rear = inputs.axles("ladder-frame")
    xs = [p[0] for p in line]
    if kind == "crossmember":
        inputs.assume("crossmembers", "Six, evenly from end to end", USUAL, "text")
        return [Cross(kind, x, width=CROSS_WIDTH) for x in spread(xs[-1] - 60, xs[0] + 60, 1, 6, 6)]
    inputs.assume("body_mounts", "Four on each rail, between the axles", USUAL, "text")
    places = spread(min(front, xs[-1]) - 450, max(rear, xs[0]) + 450, 1, 4, 4)
    return [Cross(kind, x, y=interpolate(xs, [p[1] for p in line], x)) for x in places]
