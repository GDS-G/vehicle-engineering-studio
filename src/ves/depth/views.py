"""Pictures with their place in the project frame (ADR-002: X forward, Y left, Z up, mm)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Right, up and toward the viewer, as seen in each picture: axis number and direction.
FRAMES = {
    "top": ((0, 1), (1, 1), (2, 1)),
    "under": ((0, -1), (1, 1), (2, -1)),
    "left": ((0, -1), (2, 1), (1, 1)),
    "right": ((0, 1), (2, 1), (1, -1)),
    "front": ((1, 1), (2, 1), (0, 1)),
    "rear": ((1, -1), (2, 1), (0, -1)),
}


@dataclass(frozen=True)
class View:
    """One calibrated picture without perspective.

    `picture` holds brightness 0 (black) to 1 (white), rows from top to bottom. `centre_mm` gives
    the project coordinates of the middle of the picture along its horizontal and vertical axes.
    """

    name: str
    picture: np.ndarray
    mm_per_pixel: float
    centre_mm: tuple[float, float]

    def __post_init__(self):
        if self.name not in FRAMES:
            raise ValueError(f"Unknown view {self.name!r}; use one of {', '.join(FRAMES)}")
        if self.picture.ndim != 2 or min(self.picture.shape) < 16:
            raise ValueError("A picture is one grey layer of at least 16 by 16 pixels")
        if not np.isfinite(self.picture).all():
            raise ValueError("A picture may not hold NaN or infinite values")
        if self.picture.min() < 0 or self.picture.max() > 1:
            raise ValueError("Brightness runs from 0 to 1")
        if not (np.isfinite(self.mm_per_pixel) and self.mm_per_pixel > 0):
            raise ValueError("The scale must be positive")

    def across(self, column):
        """Project coordinate along the horizontal axis of the picture."""
        sign = FRAMES[self.name][0][1]
        middle = (self.picture.shape[1] - 1) / 2
        return self.centre_mm[0] + sign * (np.asarray(column) - middle) * self.mm_per_pixel

    def upward(self, row):
        """Project coordinate along the vertical axis of the picture."""
        sign = FRAMES[self.name][1][1]
        middle = (self.picture.shape[0] - 1) / 2
        return self.centre_mm[1] - sign * (np.asarray(row) - middle) * self.mm_per_pixel


def grey(colours: np.ndarray) -> np.ndarray:
    """Brightness of an RGB picture with values 0 to 1."""
    return np.clip(colours[..., :3] @ np.array([0.2126, 0.7152, 0.0722]), 0, 1)
