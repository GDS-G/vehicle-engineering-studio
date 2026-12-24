"""Pressed slots in the pillar between two doors.

No drawing shows them: a pillar is covered while the doors are closed. They are a marked
assumption, never go through the wall, and lean with the pillar.
"""

import math

from ves.generators import outlines, panels, steps
from ves.generators.body_shape import PANEL_GAP_MM, WALL, BodyShape
from ves.generators.inputs import Inputs

WIDE, HIGH, DEEP = 30.0, 110.0, 15.0
ROUND_MM = 10.0  # Of the edge where a slot begins.
WALL_LEAN = math.radians(30)  # Of its side walls, away from straight in.
RIM_MM = 12.0  # Flat skin between the round of a slot and the edge of the pillar.
APART_MM = 50.0
MOST_SLOTS = 4
STEEP = 0.25  # Upward share of the skin's direction from which the pillar turns into the roof.
LEAST_LEFT_MM = 5.0  # Of the wall behind a slot.


def _ends(ring, z: float) -> tuple[float, float] | None:
    """Rearmost and foremost place of a panel line at one height."""
    found = [
        a[0] + (b[0] - a[0]) * (z - a[1]) / (b[1] - a[1])
        for a, b in zip(ring, ring[1:] + ring[:1], strict=True)
        if (a[1] <= z) != (b[1] <= z)
    ]
    return (min(found), max(found)) if found else None


def _reach(depth: float) -> float:
    """How far a slot is wider at this depth than where its round ends."""
    low = ROUND_MM * (1 - math.sin(WALL_LEAN))
    if depth >= low:
        return -(depth - low) * math.tan(WALL_LEAN)
    down = ROUND_MM - depth
    return ROUND_MM * math.cos(WALL_LEAN) - math.sqrt(ROUND_MM**2 - down**2)


def slots(body: BodyShape) -> list[tuple]:
    """Seam, middle on the skin seen from the side, and lean of the pillar for each slot."""
    doors = [s for s in body.seams if s.view == "side"]
    doors.sort(key=lambda s: -math.fsum(p[0] for p in s.ring) / len(s.ring))
    needed = WIDE + 2 * (_reach(0.5) + RIM_MM) + PANEL_GAP_MM
    own = {f"opening-{s.name}" for s in doors}
    windows = [c.ring for c in body.cuts if c.view == "side" and c.name not in own]
    found = []
    for front, rear in zip(doors, doors[1:], strict=False):

        def middle(z, front=front, rear=rear) -> tuple[float, float] | None:
            ahead, behind = _ends(front.ring, z), _ends(rear.ring, z)
            if ahead is None or behind is None:
                return None
            return (ahead[0] + behind[1]) / 2, ahead[0] - behind[1]

        def fits(z, front=front) -> bool:
            at = middle(z)
            if at is None or not needed <= at[1] <= 6 * needed:
                return False
            p = at[0], z
            if any(outlines.clearance(p, ring) < needed / 2 for ring in windows):
                return False
            return abs(panels.normal(body, front, p, 1)[2]) < STEEP

        low = max(min(z for _, z in s.ring) for s in (front, rear))
        high = min(max(z for _, z in s.ring) for s in (front, rear))
        run = []
        for k in range(int((high - low) / 10)):
            z = low + 10 * (k + 0.5)
            if fits(z):
                run.append(z)
            elif run:
                break
        if not run:
            continue
        low, high = run[0] + RIM_MM + _reach(0.5), run[-1] - RIM_MM - _reach(0.5)
        count = min(MOST_SLOTS, int((high - low + APART_MM) // (HIGH + APART_MM)))
        for k in range(count):
            z = low + (high - low) * (k + 0.5) / count
            (x, _), up, down = middle(z), middle(z + 40), middle(z - 40)
            if up and down:
                found.append((front, (x, z), (up[0] - down[0]) / 80))
    return found


def _outline(half: float, straight: float) -> dict:
    return {
        "kind": "curve",
        "start": [round(half, 4), -straight],
        "segments": [
            {"kind": "line", "to": [round(half, 4), straight]},
            {
                "kind": "arc",
                "through": [0.0, round(straight + half, 4)],
                "to": [round(-half, 4), straight],
            },
            {"kind": "line", "to": [round(-half, 4), -straight]},
            {
                "kind": "arc",
                "through": [0.0, round(-straight - half, 4)],
                "to": [round(half, 4), -straight],
            },
        ],
    }


def recipe_steps(inputs: Inputs, body: BodyShape) -> tuple[list[dict], list[str]]:
    """One tool for each slot, wider outward, and the IDs of what has to be cut."""
    made, places = [], slots(body)
    if len([s for s in body.seams if s.view == "side"]) > 1 and not places:
        room = WIDE + 2 * (_reach(0.5) + RIM_MM) + PANEL_GAP_MM
        inputs.skip(
            "pillar-slots", [f"a pillar at least {room:.0f} mm wide between two doors"], False
        )
    if places:
        why = "Pressed slots in the pillar between the doors, which no drawing shows"
        inputs.assume("pillar_slots", DEEP, why)
    # The round begins half a millimetre deep, where the skin's own curve no longer matters.
    depths = [0.5, 1.5, 3.0, ROUND_MM * (1 - math.sin(WALL_LEAN)), DEEP]
    for i, (seam, p, lean) in enumerate(places, 1):
        for side, word in ((1, "left"), (-1, "right")):
            at = panels.on_skin(body, seam, p, side)
            into = [-v for v in panels.normal(body, seam, p, side)]
            ends = [
                panels.on_skin(body, seam, (p[0] + lean * h, p[1] + h), side) for h in (-40, 40)
            ]
            along = [b - a for a, b in zip(*ends, strict=True)]
            off = math.sumprod(along, into)
            along = [a - off * n for a, n in zip(along, into, strict=True)]
            along = [v / math.hypot(*along) for v in along]
            across = [
                along[1] * into[2] - along[2] * into[1],
                along[2] * into[0] - along[0] * into[2],
                along[0] * into[1] - along[1] * into[0],
            ]
            turned = steps.quaternion([list(r) for r in zip(across, along, into, strict=True)])
            sections = []
            for depth in (-3.0, *depths):
                half = WIDE / 2 + _reach(max(depth, depths[0]))
                place = [round(a + depth * n, 4) for a, n in zip(at, into, strict=True)]
                sections.append(
                    {
                        "profile": _outline(half, HIGH / 2 - WIDE / 2),
                        "placement": {"translation_mm": place, "rotation_xyzw": turned},
                    }
                )
            name = f"pillar-slot-{i}-{word}"
            made.append({"op": "loft", "id": name, "sections": sections, "ruled": True})
    return made, [s["id"] for s in made]


def rays(body: BodyShape) -> dict[str, tuple]:
    """Through the middle of each slot on the left side, from outside."""
    return {
        f"slot {i}": (panels.on_skin(body, seam, p, 1), panels.normal(body, seam, p, 1))
        for i, (seam, p, _) in enumerate(slots(body), 1)
    }


def most_left() -> float:
    """Thicker than this behind a slot, the slot was not cut."""
    return WALL - DEEP / 2
