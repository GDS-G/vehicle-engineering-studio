"""Private file that says how to read a set of drawings: scale, position and marked lines."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ves.assembly import Contract

# Image right and image down of each view in VES axes, the same as in ves.view.v1.
VIEWS = {
    "left": ((-1, 0, 0), (0, 0, -1)),
    "right": ((1, 0, 0), (0, 0, -1)),
    "front": ((0, 1, 0), (0, 0, -1)),
    "rear": ((0, -1, 0), (0, 0, -1)),
    "top": ((-1, 0, 0), (0, 1, 0)),
    "underside": ((-1, 0, 0), (0, -1, 0)),
}
SCALE_LIMIT = 0.01  # A second known length may differ by this share.
Pixel = tuple[
    Annotated[float, Field(ge=-20000, le=40000, allow_inf_nan=False)],
    Annotated[float, Field(ge=-20000, le=40000, allow_inf_nan=False)],
]
ViewName = Literal["left", "right", "front", "rear", "top", "underside"]
Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]


class Circle(Contract):
    """Points marked along a round edge, such as a wheel arch, to find its centre."""

    around: Annotated[list[Pixel], Field(min_length=5, max_length=200)]

    @model_validator(mode="after")
    def check(self):
        self.fit()
        return self

    def fit(self) -> tuple[tuple[float, float], float, float]:
        """Centre, radius, and the largest distance of a mark from the circle, in pixels."""
        n = len(self.around)
        mx, my = (sum(p[i] for p in self.around) / n for i in (0, 1))
        points = [(x - mx, y - my) for x, y in self.around]
        xx, yy, xy = (sum(p[i] * p[j] for p in points) for i, j in ((0, 0), (1, 1), (0, 1)))
        size = [x * x + y * y for x, y in points]
        xs, ys = (sum(p[i] * s for p, s in zip(points, size, strict=True)) / 2 for i in (0, 1))
        flat = xx * yy - xy * xy
        if flat < 1e-3 * (xx + yy) ** 2:
            raise ValueError("The marks cover too little of the circle to find its centre")
        cx, cy = (xs * yy - ys * xy) / flat, (ys * xx - xs * xy) / flat
        radius = math.sqrt(cx * cx + cy * cy + (xx + yy) / n)
        off = max(abs(math.hypot(x - cx, y - cy) - radius) for x, y in points)
        if off > max(3, 0.05 * radius):
            raise ValueError(f"The marks lie up to {off:.1f} pixels off any circle")
        return (cx + mx, cy + my), radius, off


class KnownLength(Contract):
    """Two marked points, or the centres of two marked circles, and their real distance."""

    a: Pixel | Circle
    b: Pixel | Circle
    length_mm: Annotated[float, Field(gt=0, le=20000, allow_inf_nan=False)]

    @model_validator(mode="after")
    def check(self):
        if self.pixels < 50:
            raise ValueError("The two points of a known length must be at least 50 pixels apart")
        return self

    @property
    def ends(self) -> tuple[tuple[float, float], tuple[float, float]]:
        return tuple(p.fit()[0] if isinstance(p, Circle) else p for p in (self.a, self.b))

    @property
    def pixels(self) -> float:
        return math.dist(*self.ends)


class Mark(Contract):
    """A few points that a person placed along one line of the drawing, in order."""

    name: Name
    kind: Literal["outline", "boundary", "crease"]
    drawn: Literal["line", "edge"] = "line"  # A drawn stroke, or the edge of a filled area.
    closed: bool = False
    points: Annotated[list[Pixel], Field(min_length=2, max_length=500)]
    confirmed_by: Annotated[str, Field(min_length=1, max_length=80)] | None = None

    @model_validator(mode="after")
    def check(self):
        if any(math.dist(a, b) < 2 for a, b in zip(self.points, self.points[1:], strict=False)):
            raise ValueError("Neighbouring marks must be at least 2 pixels apart")
        if self.closed and len(self.points) < 3:
            raise ValueError("A closed line needs at least three marks")
        return self


class DrawnView(Contract):
    view: ViewName
    image: Annotated[str, Field(min_length=1, max_length=255)]  # File beside the sheet.
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    scale: KnownLength
    vertical_scale: KnownLength | None = None  # Only for a drawing stretched in one direction.
    second_length: KnownLength | None = None  # Not used for the scale, only to check it.
    origin_px: Pixel  # The vehicle origin: ground below the front axle, on the centre plane.
    turn_deg: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] = 0.0
    marks: Annotated[list[Mark], Field(max_length=100)]

    @model_validator(mode="after")
    def check(self):
        if Path(self.image).name != self.image or self.image in (".", ".."):
            raise ValueError("The image must lie in the same folder as the sheet")
        names = [m.name for m in self.marks]
        if len(names) != len(set(names)):
            raise ValueError("Line names must be unique within a view")
        for length in (self.scale, self.vertical_scale, self.second_length):
            # Marks along the top of an arch place its centre well across, but not down.
            if length and any(isinstance(p, Circle) for p in (length.a, length.b)):
                if self._share(length, 0) < 0.98:
                    raise ValueError("A length between wheel arches must run across the drawing")
        if self.vertical_scale is not None:
            for length, axis, word in ((self.scale, 0, "across"), (self.vertical_scale, 1, "down")):
                if self._share(length, axis) < 0.98:
                    raise ValueError(f"With two scales, one length must run {word} the drawing")
        return self

    @property
    def mm_per_pixel(self) -> tuple[float, float]:
        """Across and down."""
        across = self.scale.length_mm / self.scale.pixels
        down = self.vertical_scale
        return across, across if down is None else down.length_mm / down.pixels

    def _share(self, length: KnownLength, axis: int) -> float:
        """How much of a length runs across (0) or down (1) the drawing."""
        a, b = (self._level(p) for p in length.ends)
        return abs(a[axis] - b[axis]) / length.pixels

    def scale_errors(self, mark_error_px: float) -> tuple[float, float]:
        """Share by which lengths across and down may be wrong."""
        errors = [
            math.sqrt(2) * mark_error_px / length.pixels
            for length in (self.scale, self.vertical_scale or self.scale)
        ]
        if (check := self.second_length_check()) is not None:
            off = abs(check["measured_mm"] / check["stated_mm"] - 1)
            for axis in (0, 1):
                if self._share(self.second_length, axis) > 0.2:
                    errors[axis] = max(errors[axis], off)
        return errors[0], errors[1]

    def second_length_check(self) -> dict | None:
        if self.second_length is None:
            return None
        measured = math.dist(*(self.to_mm(p) for p in self.second_length.ends))
        stated = self.second_length.length_mm
        return {
            "view": self.view,
            "measured_mm": round(measured, 1),
            "stated_mm": round(stated, 1),
            "off_mm": round(measured - stated, 1),
        }

    def _level(self, pixel) -> tuple[float, float]:
        turn = math.radians(self.turn_deg)
        dx, dy = pixel[0] - self.origin_px[0], pixel[1] - self.origin_px[1]
        return (
            dx * math.cos(turn) - dy * math.sin(turn),
            dx * math.sin(turn) + dy * math.cos(turn),
        )

    def to_mm(self, pixel) -> tuple[float, float]:
        """Millimetres to the right of and below the vehicle origin, as seen in the view."""
        (x, y), (across, down) = self._level(pixel), self.mm_per_pixel
        return x * across, y * down

    def to_vehicle(self, pixel) -> dict[str, float]:
        """The two vehicle coordinates that this view shows."""
        across, below = self.to_mm(pixel)
        right, down = VIEWS[self.view]
        return {
            axis: r * across + d * below
            for axis, r, d in zip("xyz", right, down, strict=True)
            if r or d
        }

    def stretch(self) -> list[str]:
        across, down = self.mm_per_pixel
        if abs(down / across - 1) <= SCALE_LIMIT:
            return []
        return [
            f"{self.view}: one pixel is {across:.3f} mm across and {down:.3f} mm down; "
            "the drawing is stretched and both scales are used"
        ]

    def scale_conflicts(self) -> list[str]:
        check = self.second_length_check()
        if check is None or abs(check["off_mm"]) <= SCALE_LIMIT * check["stated_mm"]:
            return []
        return [
            f"{self.view}: the second known length measures {check['measured_mm']:.1f} mm instead "
            f"of {check['stated_mm']:.1f} mm; the drawing may be in perspective or stretched"
        ]


class Sheet(Contract):
    schema_version: Literal["ves.tracing.v1"]
    views: Annotated[list[DrawnView], Field(min_length=1, max_length=6)]
    # Which view a person trusts for lengths (x), widths (y) and heights (z).
    governs: dict[Literal["x", "y", "z"], ViewName] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check(self):
        names = [v.view for v in self.views]
        if len(names) != len(set(names)):
            raise ValueError("Each view may appear once")
        for axis, view in self.governs.items():
            if view not in names:
                raise ValueError(f"The governing view {view} is not in the sheet")
            right, down = VIEWS[view]
            if not (right["xyz".index(axis)] or down["xyz".index(axis)]):
                raise ValueError(f"The {view} view does not show {axis}")
        return self
