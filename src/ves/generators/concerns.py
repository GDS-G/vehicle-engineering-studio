"""Places that a person should look at: built with an assumption, or a flaw of the design.

A concern never changes the result and never stops a build. Each has a box in the project frame, so
that the drawing and the model can be shown there side by side.
"""

import math
import re
from collections.abc import Iterable

from .blueprint import conflict_ids
from .fit import BESIDE, FRONT
from .outlines import (
    HOLLOW_MM,
    HOLLOW_OVER,
    NARROW_MM,
    OUTLINE_CLOSE_MM,
    PLANNED,
    clearance,
    hollow_along,
    nearest,
    section_line,
    unused_view,
    wall,
)
from .panels import BUILDER, NO_BODY, SHEET_MM, on_skin, thinnest
from .tilt import UNSURE_MM

Box = list[float]
FAR_OFF_MM = 10.0  # The accuracy that the owner wants. More than that is a miss.
NOT_OFF = {"panel_thin"}  # Its value is what is left of the sheet, not how far something is off.
MISSING = {"part_missing", "panel_open", "panel_unusable"}  # A drawn part is not there.
UNUSED = {"view_left_out"}  # A whole drawing was not used.
SEEN = {"section", "roof_section", "end_bow"}  # Assumptions that shape the visible skin.
THIN_SHARE = 0.6  # Of the sheet. Less than that at a panel edge is listed.
UNEVEN_LISTED_MM = 10.0  # Difference between left and right from which an opening is listed.
AROUND_MM = 150.0  # Shown to each side of a single place.
# Assumptions that shape something a person sees: what is unclear, and what settles it.
ASSUMED = {
    "tunnel_half_width": (
        "frame",
        "Width of the floor tunnel",
        "No drawing or size gives the width of the floor tunnel",
        "A drawing of the floor or the frame from below",
    ),
    "rail_path": (
        "frame",
        "Place of the frame rails",
        "No drawing shows where the rails of the frame run",
        "A drawing of the frame from the side and from above",
    ),
    "underside_straight": (
        "body",
        "Underside between points far apart",
        "The smooth line through the clicked points sinks below them, in places into the ground",
        "More points along the underside, or corners at its ends",
    ),
    "section": (
        "body",
        "Shape of the cabin seen from the front",
        "No section and no front view shows how the sides and the roof are curved",
        "A front view, or a section through the cabin",
    ),
    "roof_section": (
        "body",
        "Shape of the roof seen from the front",
        "No section shows how the pillars and the roof are curved",
        "A front view, or a section through the cabin",
    ),
    "end_bow": (
        "body",
        "Rounding of nose and tail seen from above",
        "No view from above shows how nose and tail are rounded",
        "A top view",
    ),
}


def _concern(ident: str, kind: str, code: str, title: str, **values) -> dict:
    empty = dict.fromkeys(
        ("part", "unclear", "assumed", "settle", "value", "field", "view", "box_mm", "picture")
        + ("outline", "conflict")
    )
    found = {"id": ident, "kind": kind, "code": code, "title": title} | empty | values
    # A number that is none would end the job that writes this list. The place is still shown.
    if found["value"] is not None and not math.isfinite(found["value"]["amount"]):
        found["value"] = None
    box = found["box_mm"]
    if box is not None:
        found["box_mm"] = [round(v, 1) for v in box] if all(map(math.isfinite, box)) else None
    return found | {"severity": _severity(found), "camera": None}


def _severity(concern: dict) -> str:
    """High for a person to look at first: a missing part, a rule or a design that is broken,
    a guess at a shape that everybody sees, and what is off by more than `FAR_OFF_MM`.

    Sources that disagree by less are low, or the important ones would drown among them."""
    code, value = concern["code"], concern["value"]
    if code == "assumed":
        return "high" if concern["id"].removeprefix("assumed-") in SEEN else "low"
    far = code not in NOT_OFF and value is not None and abs(value["amount"]) > FAR_OFF_MM
    # What was measured and is outside its limit is never low, whoever is the cause. Low is for
    # what could not be read.
    measured = code == "builder_limit"
    return "high" if _broken(concern) or code in MISSING | UNUSED or measured or far else "low"


def _broken(concern: dict) -> bool:
    """Whether a rule is not kept or the design has a flaw."""
    return concern["kind"] == "design" and concern["code"] != "sources_disagree"


def _traced(made, name: str | None) -> dict:
    """The outline that a concern comes from, by its name or its view, and its picture if known.

    The size of the picture is not known, so no place in it.
    """
    lines = made.placed.outlines
    if name not in lines:
        name = next(iter(made.placed.traced("silhouette", name)), None) if name else None
    picture = lines[name].picture_sha256 if name else None
    return {"outline": name, "picture": picture and {"sha256": picture, "box_px": None}}


def _mm(amount: float) -> dict:
    return {"amount": round(amount, 1), "unit": "mm"}


def _whole(made) -> Box | None:
    """The box around the vehicle as planned."""
    if (traced := made.body and made.body.traced) is None:
        size = made.placed.size
        known = [size(n) for n in ("wheelbase", "front_overhang", "rear_overhang", "body_width")]
        if None in known or size("height") is None:
            return None
        half, wide = known[0] / 2, known[3] / 2
        return [-half - known[2], -wide, 0, half + known[1], wide, size("height")]
    return [traced.tail, -traced.half, traced.low, traced.nose, traced.half, traced.high]


def _near(whole: Box, at: Iterable[float | None]) -> Box:
    """A box around a place. An unknown coordinate takes the whole vehicle in that direction."""
    low, high = [], []
    for i, v in enumerate(at):
        low.append(whole[i] if v is None else v - AROUND_MM)
        high.append(whole[i + 3] if v is None else v + AROUND_MM)
    return [*low, *high]


def _where(made, name: str, whole: Box | None) -> Box | None:
    """The place that an assumption shapes, for a person to look at."""
    if made.frame is not None and name in made.frame.boxes:
        return made.frame.boxes[name]
    if whole is None or made.body is None:
        return whole
    x0, y0, z0, x1, y1, z1 = whole
    if name in ("section", "roof_section") and made.body.windshield:
        foot, level = made.body.windshield[0]
        rear = made.body.backlight[0][0] if made.body.backlight else made.body.cab_end
        return [max(rear, x0), y0, min(level, z1 - 1), min(foot, x1), y1, z1]
    if name == "end_bow":
        return [x1 - 2 * AROUND_MM, y0, z0, x1, y1, z1]  # The nose; the tail is built alike.
    if name == "underside_straight":
        return [x0, y0, z0, x1, y1, z0 + AROUND_MM]
    return whole


def _assumed(made, whole: Box | None) -> list[dict]:
    found = []
    for part, inputs in made.inputs.items():
        for a in inputs.assumptions:
            if a.name not in ASSUMED or ASSUMED[a.name][0] != part or part in made.failed:
                continue
            _, title, unclear, settle = ASSUMED[a.name]
            number = isinstance(a.value, int | float)
            found.append(
                _concern(
                    f"assumed-{a.name}",
                    "unclear",
                    "assumed",
                    title,
                    part=part,
                    unclear=unclear,
                    assumed=f"{a.value:.0f} mm. {a.reason}" if number else f"{a.value}. {a.reason}",
                    settle=settle,
                    value=_mm(a.value) if number else None,
                    view="side" if a.name == "underside_straight" else "front",
                    box_mm=_where(made, a.name, whole),
                    **_traced(made, "side" if a.name == "underside_straight" else None),
                )
            )
    return found


def _moved(made, whole: Box | None, conflicts: Iterable) -> list[dict]:
    """Outlines that had to be moved further than the art may be off."""
    found, ids = [], {i for i, _ in conflict_ids(list(conflicts))}
    for m in made.moved:
        wanted = m.used_mm if m.asked_mm is None else m.asked_mm
        off = wanted - m.drawn_mm
        if abs(off) <= OUTLINE_CLOSE_MM or whole is None:
            continue
        x0, y0, z0, x1, y1, z1 = whole
        axle = (made.placed.size("wheelbase") or 0.0) / 2
        box = {
            "nose": [axle, y0, z0, x1, y1, z1],
            "tail": [x0, y0, z0, -axle, y1, z1],
            "roof": [x0, y0, (z0 + z1) / 2, x1, y1, z1],
            "underside": [x0, y0, z0, x1, y1, (z0 + z1) / 2],
        }.get(m.place, whole)
        if beside := m.place.startswith(BESIDE):
            section = m.place.removeprefix(BESIDE)
            at = made.placed.outlines[section].x
            box = [at - AROUND_MM, y0, z0, at + AROUND_MM, y1, z1]
        size = m.size.replace("_", " ")
        written = m.size != FRONT
        # The sizes that the drawings have, against the written ones: a conflict says the same.
        same = f"drawing-{'width' if m.size == 'body_width' else m.size}"
        if beside:
            same = f"section-{section}-plan"
        found.append(
            _concern(
                f"moved-{m.outline}-{m.place.replace(' ', '-')}",
                "unclear",
                "drawing_against_size",
                f"The {m.view} drawing and the {'written ' if written else ''}{size} disagree",
                part="body",
                unclear=f"There the plan drawing is {abs(off):.0f} mm "
                f"{'narrower' if off > 0 else 'wider'} on each side than the section"
                if beside
                else f"The {m.place} is drawn {abs(off):.0f} mm away from the "
                f"{'written size' if written else 'height in the front view'}",
                assumed=f"The {'written size' if written else size} counts, and the drawn line was "
                "moved to it"
                if m.asked_mm is None
                else f"The section is {2 * m.asked_mm:.0f} mm wide, more than the whole vehicle. "
                f"There the body gets the full width of the vehicle, {2 * m.used_mm:.0f} mm",
                settle=f"A {m.view} drawing at the written size, or another {size}"
                if m.asked_mm is None
                else "The outline of the body alone, without mirrors, at the scale of the vehicle",
                value=_mm(off),
                conflict=same if same in ids else None,
                field=f"outline:{m.view}",
                view=m.view,
                box_mm=box,
                **_traced(made, m.outline),
            )
        )
    return found


def _heights(made, whole: Box | None) -> list[dict]:
    """The height of the vehicle in the side drawing against the front one, both as drawn."""
    views = [list(made.straight.traced("silhouette", v).items()) for v in ("side", "front")]
    if not all(views) or whole is None:
        return []
    (name, side), (_, front) = (lines[0] for lines in views)
    ranges = [[p[1] for p in side.points], [p[1] for p in section_line(front)]]
    (low, high), (front_low, front_high) = ((min(r), max(r)) for r in ranges)
    if front_low < low / 2:  # Drawn down to the ground, so only the roof can be compared.
        low = front_low = 0.0
    off = (high - low) - (front_high - front_low)
    if abs(off) <= OUTLINE_CLOSE_MM:
        return []
    corrected = made.tilt is not None and made.tilt.corrected
    after = " after the correction of its tilt" if corrected else ""
    return [
        _concern(
            "side-against-front",
            "unclear",
            "heights_disagree",
            "The side and the front drawing show different heights",
            part="body",
            unclear=f"From the lowest place to the roof the side drawing shows {high - low:.0f} mm"
            f"{after}, the front drawing {front_high - front_low:.0f} mm"
            + ("" if corrected else ". If the side drawing looks down or up, part of it is depth"),
            assumed="Written heights count, then the front drawing",
            settle="Another angle of the side drawing"
            if corrected
            else "The angle of the side drawing",
            value=_mm(off),
            field="outline:side",
            view="side",
            box_mm=whole,
            **_traced(made, name),
        )
    ]


def _tilted(made, whole: Box | None) -> list[dict]:
    """A side drawing that looks down or up, by an angle that is not known well enough."""
    seen, found = made.tilt, []
    for view in ("plan", "front", "rear"):
        for name, line in made.placed.traced("silhouette", view).items():
            if line.tilt is None or whole is None:
                continue
            # What the drawing cannot show: height from above, length from the front or rear.
            axis = 2 if view == "plan" else 0
            reach = (whole[axis + 3] - whole[axis]) / 2
            off = reach * math.tan(math.radians(abs(line.tilt.degrees) + line.tilt.error_degrees))
            if off > UNSURE_MM:
                found.append(
                    _concern(
                        f"tilt-{name}",
                        "unclear",
                        "view_tilted",
                        f"The {view} drawing is tilted",
                        part="body",
                        unclear=f"It is tilted by {line.tilt.degrees:.1f} degrees, which can move "
                        f"what lies far from the middle by {off:.0f} mm",
                        assumed="It is used as drawn; only side drawings are corrected so far",
                        settle=f"A {view} drawing without tilt",
                        value=_mm(off),
                        view=view,
                        box_mm=whole,
                        **_traced(made, name),
                    )
                )
    found += _heights(made, whole)
    if seen is None:
        return found
    for i, (rear, front, off) in enumerate(seen.stretches if whole else ()):
        bottom = [made.body.traced.bottom(x) for x in (rear, front)] if made.body else [whole[2]]
        found.append(
            _concern(
                f"tilt-underside-{i + 1}",
                "unclear",
                "height_uncertain",
                "The underside is uncertain where it turns up",
                part="body",
                unclear="The side drawing is tilted, and it does not show where the flat underside "
                f"ends. Heights there can still be up to {off:.0f} mm off",
                assumed="The flat underside runs on as far as the drawing allows",
                settle="The height of the lower edge in the front or rear drawing, or a side "
                "drawing without tilt",
                value=_mm(off),
                field="outline:side",
                view="side",
                box_mm=[rear, whole[1], min(bottom) - AROUND_MM, front, whole[4]]
                + [max(bottom) + AROUND_MM],
                **_traced(made, seen.outline),
            )
        )
    if seen.alone and seen.alone_mm > UNSURE_MM:
        names = ", ".join(seen.alone)
        found.append(
            _concern(
                "tilt-alone",
                "unclear",
                "view_tilted",
                "Only some lines of the side drawing have a tilt",
                part="body",
                unclear=f"No tilt is given for {names}, while other side lines are corrected by "
                f"theirs. The two can be up to {seen.alone_mm:.0f} mm apart in height",
                assumed="Lines without a tilt are used as drawn",
                settle="The tilt of the drawing for each of its lines",
                value=_mm(seen.alone_mm),
                field="outline:side",
                view="side",
                box_mm=whole,
            )
        )
    if seen.stopped or seen.unsettled_mm > UNSURE_MM / 2:
        reason = (
            "With all of it the outline gives no body"
            if seen.stopped
            else "Its steps do not come to rest"
        )
        found.append(
            _concern(
                "tilt-unfinished",
                "unclear",
                "side_view_tilted",
                "The tilt of the side drawing is not fully corrected",
                part="body",
                unclear=f"{reason}, so heights can be another {seen.unsettled_mm:.0f} mm off",
                assumed="The last correction that gives a body is used",
                settle="A side drawing without tilt",
                value=_mm(seen.unsettled_mm),
                field="outline:side",
                view="side",
                box_mm=whole,
                **_traced(made, seen.outline),
            )
        )
    if seen.unsure_mm <= UNSURE_MM:
        return found
    known = "Heights were corrected by it" if seen.corrected else "Heights are used as drawn"
    return found + [
        _concern(
            "tilt-side",
            "unclear",
            "side_view_tilted",
            "The side drawing looks down or up by an uncertain angle",
            part="body",
            unclear=f"It is {seen.degrees:.1f} degrees, give or take {seen.error_degrees:.1f}. "
            f"Heights at the side of the body can be {seen.unsure_mm:.0f} mm off",
            assumed=known,
            settle="More edges marked in both the side and the front drawing",
            value=_mm(seen.unsure_mm),
            field="outline:side",
            view="side",
            box_mm=whole,
            **_traced(made, seen.outline),
        )
    ]


def _guessed(made, whole: Box | None, compared: list[dict]) -> list[dict]:
    """Outlines that nobody traced. The body is not wrong for missing them."""
    found = []
    away = {c["check"]: c for c in compared}
    for name, line in made.placed.traced("section").items():
        if line.basis != "proposed":
            continue
        far = away.get(f"body: distance to the {name} outline, largest")
        box = None if whole is None else [line.x - 100, *whole[1:3], line.x + 100, *whole[4:]]
        found.append(
            _concern(
                f"proposed-{name}",
                "unclear",
                "proposed_outline",
                f"The section {name} is a proposal",
                part="body",
                unclear="This section was not traced from a drawing",
                assumed="It shapes the body where no traced outline says otherwise",
                settle="A section or a front view traced from a drawing",
                value=_mm(far["measured"]) if far else None,
                view=line.view,
                box_mm=box,
                **_traced(made, name),
            )
        )
    return found


def _ends(made, whole: Box | None) -> list[dict]:
    """Front and rear drawing against each other. The front one counts."""
    views = [list(made.placed.traced("silhouette", v).values()) for v in ("front", "rear")]
    if not all(views) or whole is None:
        return []
    front, rear = (lines[0] for lines in views)
    # Between a few clicked points nobody knows the line. So the points of the coarser drawing are
    # compared with the line of the other one.
    fewer, other = (rear, front) if len(rear.points) <= len(front.points) else (front, rear)
    line = section_line(other)
    line += line[-2:0:-1]  # There and back, because the line is open.
    reach = min(wall(section_line(o), 0.0).reach for o in (front, rear))
    points = [p for p in fewer.points if whole[2] + 40 <= p[1] <= reach]
    if not points:
        return []
    away = {p: nearest(p, line) for p in points}
    worst = max(points, key=lambda p: away[p][0])
    off, near = away[worst]
    if off <= OUTLINE_CLOSE_MM:
        return []
    level = worst[1]
    # Further out or higher up than the other line counts as wider.
    outside = (worst[0] - near[0]) + (worst[1] - near[1]) > 0
    off = off if outside == (fewer is rear) else -off
    word = "wider" if off > 0 else "narrower"
    return [
        _concern(
            "front-against-rear",
            "unclear",
            "views_disagree",
            "The front and the rear drawing show different widths",
            part="body",
            unclear=f"At {level:.0f} mm above the ground the rear drawing is {abs(off):.0f} mm "
            f"{word} on each side",
            assumed="The front drawing counts",
            settle="Front and rear drawings of the same vehicle at the same scale",
            value=_mm(off),
            view="front",
            box_mm=_near(whole, (None, None, level)),
            **_traced(made, "front"),
        )
    ]


def _windows(made, whole: Box | None) -> list[dict]:
    """Openings drawn from above and from the front or rear, where the two edges differ."""
    found = []
    for name, (off, at) in (made.body.apart if made.body else {}).items():
        if off <= OUTLINE_CLOSE_MM or whole is None:
            continue
        if panel := made.body.closed_by.get(name):
            seam = next(s for s in made.body.seams if s.name == panel)
            opening = name.removeprefix("opening-")
            found.append(
                _concern(
                    f"views-{name}",
                    "unclear",
                    "panel_and_opening",
                    f"The panel {panel} and the opening {opening} differ",
                    part="body",
                    unclear=f"Their lines lie up to {off:.0f} mm apart",
                    assumed="The body ends at the line of the panel",
                    settle="One line for both, or the opening left out",
                    value=_mm(off),
                    view=seam.view,
                    box_mm=_near(whole, at),
                    **_traced(made, opening),
                )
            )
            continue
        found.append(
            _concern(
                f"views-{name}",
                "unclear",
                "views_disagree",
                f"Two views show the opening {name.removeprefix('opening-')} differently",
                part="body",
                unclear=f"Seen from above its edge lies {off:.0f} mm away from the one seen from "
                "the front or rear",
                assumed="It is cut once, as one opening",
                settle="The outline of this opening in both views",
                value=_mm(off),
                view="plan",
                box_mm=_near(whole, at),
                **_traced(made, name.removeprefix("opening-")),
            )
        )
    return found


def _sides(made, whole: Box | None) -> list[dict]:
    """Openings across the centre whose sides differ, and halves that do not end on it."""
    found = []
    if made.body is None or whole is None:
        return found
    for name, off in (made.body.uneven | made.body.halves).items():
        half, opening = name in made.body.halves, name.removeprefix("opening-")
        if name not in made.body.openings or (not half and off <= UNEVEN_LISTED_MM):
            continue
        if half:
            title = f"The opening {opening} was taken as the left or right half"
            unclear = f"Its line ends up to {off:.0f} mm beside the centre of the vehicle"
            assumed = "It is completed with its mirror image"
            settle = "Ends exactly on the centre for a half, or the line of the whole opening"
        else:
            title = f"Left and right side of the opening {opening} differ"
            unclear = f"They lie up to {off:.0f} mm apart"
            [cut, *_] = [c for c in made.body.cuts if c.name == name]
            ends = [p[1 if cut.view == "plan" else 0] for p in cut.ring]
            assumed = f"The mean of both sides is cut, {max(ends) - min(ends):.0f} mm wide"
            settle = "The line of the whole opening, or of one half that ends on the centre"
        line = made.placed.outlines.get(opening)
        found.append(
            _concern(
                f"sides-{name}",
                "unclear",
                "opening_half" if half else "opening_uneven",
                title,
                part="body",
                unclear=unclear,
                assumed=assumed,
                settle=settle,
                value=_mm(off),
                view=line.view if line else None,
                box_mm=_near(whole, made.body.openings[name]),
                **_traced(made, opening),
            )
        )
    return found


def _bars(made, whole: Box | None) -> list[dict]:
    """Skin between trunk and tail opening that was left out, because it would be a narrow bar."""
    found = []
    for name, (above, left, wider, at) in (made.body.bars if made.body else {}).items():
        if whole is None:
            continue
        tail, trunk = (n.removeprefix("opening-") for n in (name, above))
        word = "wider" if wider > 0 else "narrower"
        differ = f" It is {abs(wider):.0f} mm {word} on each side" if abs(wider) > 1 else ""
        found.append(
            _concern(
                f"bar-{name}",
                "unclear",
                "bar_left_out",
                f"The skin between {trunk} and {tail} was left out",
                part="body",
                unclear=f"The drawings show up to {left:.0f} mm of skin between the openings "
                f"{trunk} and {tail}.{differ and differ + ' than the one above.'}",
                assumed="Both are one trunk opening down to the rear sill, without a bar across",
                settle=f"One outline for the whole trunk, or {tail} drawn as a panel line if the "
                "skin above it stays",
                value=_mm(left),
                view="rear",
                box_mm=_near(whole, (at[0], None, at[2])),
                **_traced(made, tail),
            )
        )
    return found


def _is_off(check: dict, whole: Box | None) -> bool:
    """Whether this is the worst place of a drawn line and further off than the art allows."""
    return (
        whole is not None
        and check.get("at") is not None
        and "distance to the" in check["check"]
        and abs(check["measured"]) > OUTLINE_CLOSE_MM
    )


def _off(made, whole: Box | None, checks: list[dict]) -> list[dict]:
    """Where the finished body is further from a drawn line than the art allows."""
    found = []
    for c in checks:
        if not _is_off(c, whole):
            continue
        at, off = c["at"], c["measured"]
        line = c["check"].removeprefix("body: distance to the ").removesuffix(" outline, largest")
        view = getattr(made.placed.outlines.get(line), "view", None)
        view = line if line in ("side", "plan") else view
        found.append(
            _concern(
                f"off-{line.replace(' ', '-')}",
                "unclear",
                "off_the_drawing",
                "The body leaves the width that the drawings give together"
                if line == PLANNED
                else f"The body leaves the drawn line {line}",
                part="body",
                unclear=f"The body is {abs(off):.0f} mm {c['body_is']} at this place",
                settle="Compare the drawing with the model here",
                value=_mm(off),
                field=f"outline:{view}" if view in ("side", "plan") else None,
                view=view,
                box_mm=_near(whole, at),
                **_traced(made, line),
            )
        )
    return found


def _wheels(made, whole: Box | None, conflicts: Iterable) -> list[dict]:
    size, found, ids = made.placed.size, [], {i for i, _ in conflict_ids(list(conflicts))}
    for end, sign in (("front", 1), ("rear", -1)):
        track, width = size(f"{end}_track"), size("body_width")
        if track is None or width is None:
            continue
        x, radius = sign * (size("wheelbase") or 0.0) / 2, (size("tyre_diameter") or 700.0) / 2
        values = {
            "part": None,
            "conflict": f"{end}-track" if f"{end}-track" in ids else None,
            "settle": f"A smaller {end} track or a wider body",
            "field": f"{end}_track_mm",
            "view": "front",
            "box_mm": [x - radius, -track / 2 - 150, 0, x + radius, track / 2 + 150, 2 * radius],
        }
        tyre = size("tyre_width") or 0.0
        out = (track + tyre - width) / 2
        if track > width:
            values |= {
                "unclear": f"The {end} track is {track - width:.0f} mm wider than the vehicle",
                "value": _mm(track - width),
            }
            title = f"The {end} wheels stand outside the body"
            found.append(
                _concern(f"track-{end}", "design", "track_wider_than_body", title, **values)
            )
        elif out > OUTLINE_CLOSE_MM:
            values |= {
                "unclear": f"The {end} tyres reach {out:.0f} mm past the widest place of the body, "
                "on each side",
                "settle": f"A smaller {end} track, narrower tyres or wider fenders",
                "value": _mm(out),
            }
            title = f"The {end} tyres stand out of the body"
            found.append(_concern(f"tyres-{end}", "design", "tyres_outside_body", title, **values))
    return found


def _gaps(made, checks: list[dict]) -> list[dict]:
    """Gaps between panels that are too wide or narrow, and neighbours that are not flush."""
    found = {}
    for c in checks:
        if "seam_at" not in c or c["result"] == "pass":
            continue
        part, step = c["part"], c["seam"] == "step"
        off = c["measured"] - c["expected"]
        title = made.panels[part][0].title(made.panels[part][1])
        at = c["seam_at"]
        if c["result"] == "not_measured":
            if c.get("reason", "").startswith(NO_BODY):
                continue  # The missing body is a concern of its own, and the cause of this.
            # Right wherever it was read. The check says that this is the builder's limit, so
            # this must not call it a flaw of the design.
            what = "edges could not be compared" if step else "gap could not be read"
            right = "the edges are flush" if step else "the gap is as wide as it should be"
            found.setdefault(
                f"panel-{c['seam']}-unread-{part}",
                {
                    "off": 0.0,
                    "concern": _concern(
                        f"panel-{c['seam']}-unread-{part}",
                        "unclear",
                        f"panel_{c['seam']}_unread",
                        f"{title}: {what} everywhere",
                        part=part,
                        unclear=c.get("reason"),
                        assumed=f"Where it was read, {right}",
                        settle="Nothing in the drawing",
                        view=made.panels[part][0].view,
                        box_mm=[v - AROUND_MM for v in at] + [v + AROUND_MM for v in at],
                    ),
                },
            )
            continue
        key = f"panel-{c['seam']}-{part}"
        if key in found and abs(found[key]["off"]) >= abs(off):
            continue
        what = (
            f"Its neighbour lies {abs(off):.1f} mm higher or lower than its own edge"
            if step
            else f"The gap is {c['measured']:.1f} mm there instead of {c['expected']:.1f} mm"
        )
        if c["result"] == "fail" and c.get("reason"):  # Which rule gives another width here.
            what = f"{what}. {c['reason']}"
        found[key] = {
            "off": off,
            "concern": _concern(
                key,
                "design",
                f"panel_{c['seam']}",
                f"{title}: edges are not flush" if step else f"{title}: uneven gap",
                part=part,
                unclear=what,
                assumed="It is built this way",
                settle="A line that keeps clear of sharp bends in the skin",
                value=_mm(off),
                view=made.panels[part][0].view,
                box_mm=[v - AROUND_MM for v in at] + [v + AROUND_MM for v in at],
            ),
        }
    return [f["concern"] for f in found.values()]


def _twice(made) -> list[dict]:
    """Panels that were drawn more than once."""
    found = []
    for name, (used, seam) in (made.body.twice if made.body else {}).items():
        at = [on_skin(made.body, seam, p, side) for p in seam.ring for side in (1, -1)]
        same = used.kind == seam.kind and seam.kind not in (None, "other")
        found.append(
            _concern(
                f"panel-twice-{name}",
                "unclear",
                "panel_twice",
                f"Two lines for one panel: {used.name} and {name}",
                part="body",
                unclear="Both lines name the same panel"
                if same
                else "The middle of one panel lies inside the other",
                assumed=f"{used.name} is built and {name} is left out",
                settle="One closed line for each panel",
                view=seam.view,
                box_mm=_around(at),
                **_traced(made, name),
            )
        )
    return found


def _overlapping(made) -> list[dict]:
    """Two panels whose lines still overlap, so that one would lie inside the other."""
    found = []
    for (first, second), (deep, p) in (made.body.overlap if made.body else {}).items():
        if not (seam := next((s for s in made.body.seams if s.name == first), None)):
            continue
        found.append(
            _concern(
                f"panel-overlap-{first}-{second}",
                "unclear",
                "panel_overlap",
                f"{first} and {second} overlap",
                part="body",
                unclear=f"One panel reaches up to {deep:.0f} mm into the other",
                assumed="Both are built as drawn there and share that space",
                settle="One line for the edge between them",
                value=_mm(deep),
                view=seam.view,
                box_mm=_around([on_skin(made.body, seam, p, side) for side in (1, -1)]),
            )
        )
    return found


def _unused_views(made, whole: Box | None) -> list[dict]:
    """Views from the front or rear with which no body could be made."""
    found = []
    for name, (view, place) in made.unused.items():
        unclear, assumed = unused_view(name, view, place)
        z, _, others = place
        found.append(
            _concern(
                f"view-unused-{name}",
                "unclear",
                "view_left_out",
                f"The outline {name} is not used",
                part="body",
                unclear=unclear,
                assumed=assumed,
                settle="This outline traced again at that height, or a build without it",
                view=view,
                outline=name,
                box_mm=whole and [whole[0], -others, z - 50, whole[3], others, z + 50],
            )
        )
    return found


def _unusable(made) -> list[dict]:
    """Panels that were left out because of their line."""
    found = []
    for seam in made.body.unusable if made.body else ():
        at = [on_skin(made.body, seam, p, side) for p in seam.ring for side in (1, -1)]
        found.append(
            _concern(
                f"panel-unusable-{seam.name}",
                "unclear",
                "panel_unusable",
                f"The panel {seam.name} could not be cut out",
                part="body",
                unclear="Moved by half a gap, its line crosses itself or leaves hardly any panel",
                assumed="The body stays closed there, and the rest of the car is built",
                settle="A line without loops, and with more room between its edges",
                view=seam.view,
                box_mm=_around(at),
            )
        )
    return found


def _open_lines(made) -> list[dict]:
    """Lines that name a panel but do not close, so that no part can be made from them."""
    found = []
    for name, line in sorted(made.placed.traced("panel").items()):
        flat = line.view in ("side", "plan")
        if (flat and (line.closed or line.panel is None)) or made.body is None:
            continue
        found.append(
            _concern(
                f"panel-open-{name}",
                "unclear",
                "panel_open",
                f"The panel line {name} is open"
                if flat
                else f"No part can be made from the panel line {name} yet",
                part="body",
                unclear="Its two ends do not meet, so it does not say what belongs to the panel"
                if flat
                else f"It is drawn in the {line.view} view",
                assumed="No part is made from it, and the skin stays closed there",
                settle="One closed line round the whole panel"
                if flat
                else "Nothing in the drawing; the generator has to learn it",
                view=line.view,
                box_mm=_around([on_skin(made.body, line, p, 1) for p in line.points])
                if flat
                else None,
                **_traced(made, name),
            )
        )
    return found


def _narrow(made) -> list[dict]:
    """Skin between two panels that is too narrow to be made."""
    found = []
    for (first, second), wide in (made.body.narrow if made.body else {}).items():
        seams = {s.name: s for s in made.body.seams}
        near = [
            on_skin(made.body, seams[first], p, 1)
            for p in seams[first].ring
            if clearance(p, seams[second].ring) < 2 * NARROW_MM
        ]
        found.append(
            _concern(
                f"panel-narrow-{first}-{second}",
                "design",
                "panel_narrow",
                f"Narrow strip between {first} and {second}",
                part="body",
                unclear=f"Only up to {wide:.0f} mm of skin stay between the two panels",
                assumed="The strip is built as drawn",
                settle="One line for both panels, or more room between them",
                value=_mm(wide),
                view=seams[first].view,
                box_mm=_around(near) if near else None,
            )
        )
    return found


def _around(places) -> list[float]:
    """The box round some places."""
    return [f(p[i] for p in places) for f in (min, max) for i in range(3)]


def _thin(made, checks: list[dict]) -> list[dict]:
    """Panels that bend so far that their sheet gets much thinner at an edge, as planned.

    A finished panel is measured, and then the check says it.
    """
    checked = {
        c.get("part")
        for c in checks
        if ": thickness of its sheet" in c["check"] and c["result"] != "not_measured"
    }
    found = []
    for part, (seam, side) in made.panels.items():
        if (
            part in checked
            or seam.touching
            or (left := thinnest(made.body, seam, side)) >= THIN_SHARE
        ):
            continue
        title, sheet = seam.title(side), SHEET_MM
        found.append(
            _concern(
                f"panel-thin-{part}",
                "unclear",
                "panel_thin",
                f"{title}: sheet gets thin at an edge",
                part=part,
                unclear=f"The panel bends so far that {max(left, 0) * sheet:.1f} mm of the "
                f"{sheet:.1f} mm sheet is left at one place",
                assumed="The sheet is set back in one direction for the whole panel",
                settle="Nothing in the drawing. The inner part of the panel is still to come",
                value=_mm(max(left, 0) * sheet),
                view=seam.view,
                box_mm=_around([on_skin(made.body, seam, p, side) for p in seam.ring]),
            )
        )
    return found


def _touching(made, checks: list[dict]) -> list[dict]:
    """Parts that belong together but lie apart, or take the same space."""
    found = []
    for c in checks:
        if not c["check"].startswith("touch: ") or c["result"] != "fail":
            continue
        other, part = c["check"].removeprefix("touch: ").split("/")
        seam, side = made.panels[part]
        apart = c["gap_mm"] > 0
        at = [on_skin(made.body, seam, p, side) for p in seam.touching]
        found.append(
            _concern(
                f"touch-{part}",
                "design",
                "parts_apart" if apart else "parts_overlap",
                f"{seam.title(side)} does not touch the {other}"
                if apart
                else f"{seam.title(side)} and the {other} take the same space",
                part=part,
                unclear=f"They lie {c['gap_mm']:.1f} mm apart"
                if apart
                else f"They share {c['overlap_mm3'] / 1000:.1f} cubic centimetres",
                assumed="Both parts are built as planned",
                settle="A look at the edge that both parts share",
                value=_mm(c["gap_mm"]) if apart else None,
                view=seam.view,
                box_mm=_around(at),
            )
        )
    return found


def _missing_parts(made, failed: dict[str, str], whole: Box | None) -> list[dict]:
    """Planned parts that are not in the finished vehicle."""
    found = []
    for part, reason in failed.items():
        seam, side = made.panels.get(part, (None, None))
        found.append(
            _concern(
                f"missing-{part}",
                "unclear",
                "part_missing",
                f"{seam.title(side) if seam else part.capitalize()} is missing",
                part=part,
                unclear=f"It was planned, but {reason}"[:1000],
                assumed="The rest of the vehicle is built without it",
                settle="Another build after a change of its lines or sizes",
                view=seam.view if seam else None,
                box_mm=_around([on_skin(made.body, seam, p, side) for p in seam.ring])
                if seam
                else whole,
                **_traced(made, seam.name if seam else None),
            )
        )
    return found


def _overlaps(made, checks: list[dict]) -> list[dict]:
    """Parts that take the same space, or touch where a gap was planned."""
    found = []
    for c in checks:
        kind, _, pair = c["check"].partition(": ")
        if kind not in ("no overlap", "does not touch") or c["result"] != "fail":
            continue
        shared = kind == "no overlap"
        parts = pair.split("/")
        seam, side = next((made.panels[p] for p in parts if p in made.panels), (None, None))
        names = " and ".join(p.replace("-", " ") for p in parts)
        found.append(
            _concern(
                f"{'overlap' if shared else 'contact'}-{'-'.join(parts)}",
                "design",
                "parts_overlap" if shared else "parts_touch",
                f"{names.capitalize()} {'take the same space' if shared else 'touch'}",
                part=next((p for p in parts if p in made.panels), parts[0]),
                unclear=f"They share {c['overlap_mm3'] / 1000:.2f} cubic centimetres"
                if shared
                else "There is no gap between them at one place at least",
                assumed="Both parts are built as planned",
                settle="More room between the lines or sizes that shape them",
                view=seam.view if seam else None,
                box_mm=[v + s * AROUND_MM for s in (-1, 1) for v in c["at"]]
                if "at" in c
                else _around([on_skin(made.body, seam, p, side) for p in seam.ring])
                if seam
                else None,
            )
        )
    return found


def _failed(made, whole: Box | None, checks: list[dict]) -> list[dict]:
    """Checks that failed and that no concern with a place of its own names."""
    found, listed = [], {c["check"] for c in checks if _is_off(c, whole)}
    for c in checks:
        name = c["check"]
        if c["result"] != "fail" or "seam_at" in c:
            continue
        if name in listed or name.replace(", average", ", largest") in listed:
            continue  # `_off` names the worst place of this line.
        if name.startswith(("touch: ", "no overlap: ", "does not touch: ")):
            continue
        part, colon, text = name.partition(": ")
        part, text = (part, text) if colon and part in made.recipes else (c.get("part"), name)
        said = [
            f"{word} {c[key]:g} mm"
            for key, word in (
                ("measured", "It is"),
                ("expected", "not"),
                ("at_least", "not at least"),
                ("tolerance", "with a limit of"),
            )
            if isinstance(c.get(key), int | float)
        ]
        # What the check calls a limit of the builder is no flaw of the design here either.
        what = ", ".join(said) or "This check of the finished vehicle failed"
        if own := BUILDER in c.get("reason", ""):
            what = f"{what}. {c['reason'].removesuffix(f'. {BUILDER}')}"
        found.append(
            _concern(
                f"check-{re.sub('[^a-z0-9]+', '-', name.lower()).strip('-')}"[:128],
                "unclear" if own else "design",
                "builder_limit" if own else "check_failed",
                f"{text[:1].upper()}{text[1:]}"[:500],
                part=part,
                unclear=what,
                assumed="It is built this way",
                settle=f"Nothing in the drawing. {BUILDER}"
                if own
                else "A look at the lines and sizes that shape this place",
                box_mm=[*c["at"], *c["at"]] if None not in c.get("at", [None]) else whole,
            )
        )
    return found


def _disagreements(made, whole: Box | None, conflicts: Iterable, named: set[str]) -> list[dict]:
    """Sources that cannot all be right, but for those that another concern already names."""
    found = []
    for ident, c in conflict_ids(list(conflicts)):
        if ident in named:
            continue
        about = {"assumed": None, "settle": "One value for both"}
        name = c.subject.removeprefix("section-").removesuffix("-side")
        if c.subject == f"section-{name}-side" and name in made.placed.outlines and whole:
            line = made.placed.outlines[name]
            top = max(p[1] for p in line.points)
            higher = made.body.traced.top(line.x) - top
            # Two lines that disagree can leave the side between them hollow. Say how deep.
            deep, x, z = hollow_along(made.body.traced, line.x - HOLLOW_OVER, line.x + HOLLOW_OVER)
            hollow = (
                f". Beside it the planned side lies {deep:.0f} mm below a straight line along "
                f"the car, at x = {x:.0f} mm and z = {z:.0f} mm"
            )
            about = {
                "assumed": f"The side outline gives the height at x = {line.x:.0f} mm, and the "
                f"section {name} the shape of the side" + hollow * (deep > HOLLOW_MM),
                "settle": "Both lines traced again at this place, or another x for the section",
                "view": line.view,
                "box_mm": [
                    *(line.x - AROUND_MM, whole[1], min(top, top + higher) - AROUND_MM),
                    *(line.x + AROUND_MM, whole[4], max(top, top + higher) + AROUND_MM),
                ],
                **_traced(made, name),
            }
        found.append(
            _concern(
                f"conflict-{ident}",
                "design",
                "sources_disagree",
                "Two sources of the design disagree",
                unclear=c.detail,
                value=None if c.apart_mm is None else _mm(c.apart_mm),
                conflict=ident,
                **about,
            )
        )
    return found


def concerns(
    made,
    checks: list[dict] = (),
    compared: list[dict] = (),
    failed: dict[str, str] | None = None,
    conflicts: Iterable = (),
) -> list[dict]:
    """Everything to look at: missing parts, broken rules, then the largest differences.

    checks are those of the finished parts, compared what was measured against proposed outlines.
    failed has the reason for each planned part that is not there.
    """
    whole, conflicts = _whole(made), list(conflicts)
    moved = _moved(made, whole, conflicts)
    wheels = _wheels(made, whole, conflicts)
    found = [
        *_missing_parts(made, failed or {}, whole),
        *_disagreements(made, whole, conflicts, {c["conflict"] for c in (*moved, *wheels)}),
        *_overlaps(made, checks),
        *_failed(made, whole, checks),
        *wheels,
        *_off(made, whole, checks),
        *moved,
        *_gaps(made, checks),
        *_touching(made, checks),
        *_twice(made),
        *_open_lines(made),
        *_narrow(made),
        *_unusable(made),
        *_unused_views(made, whole),
        *_overlapping(made),
        *_thin(made, checks),
        *_tilted(made, whole),
        *_ends(made, whole),
        *_windows(made, whole),
        *_sides(made, whole),
        *_bars(made, whole),
        *_guessed(made, whole, compared),
        *_assumed(made, whole),
    ]

    def rank(concern: dict) -> tuple:
        off = abs((concern["value"] or {"amount": 0})["amount"])
        missing, high = concern["code"] in MISSING, concern["severity"] == "high"
        return not missing, not high, not _broken(concern), -off

    return sorted(found, key=rank)
