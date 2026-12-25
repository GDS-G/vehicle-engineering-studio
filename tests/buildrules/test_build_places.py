"""Joints and lines that a build states for the rules."""

import pytest
from pydantic import ValidationError

from ves.buildrules.subject import Joint, Line, Subject

PART = {"role": "body", "sha256": "sha256:" + "0" * 64}
PARTS = [PART | {"name": n, "file": f"{n}.step"} for n in ("body", "frame")]
JOINT = {"name": "rear", "source": "test", "parts": ["body", "frame"]}
JOINT |= {"points": [(0, 0, 0), (0, 100, 0), (0, 100, 0.5)]}
LINE = {"name": "hip", "source": "test", "part": "body", "form": "crease"}
LINE |= {"points": [(0, 0, 0), (100, 0, 0)], "outward": (0, 1, 0)}


def test_a_build_states_joints_and_lines():
    places = [JOINT | {"kind": "joint"}, LINE | {"kind": "line"}]
    subject = Subject(vehicle="test-car", parts=PARTS, places=places)
    assert Subject.model_validate_json(subject.model_dump_json()) == subject
    assert [type(p) for p in subject.places] == [Joint, Line]


@pytest.mark.parametrize(
    "kind, base, change",
    [
        ("joint", JOINT, {"parts": ["body", "body"]}),
        ("joint", JOINT, {"parts": ["body"]}),
        ("joint", JOINT, {"parts": ["body", "door"]}),
        ("joint", JOINT, {"points": [(0, 0, 0), (0, 0, 0)]}),
        ("line", LINE, {"part": "door"}),
        ("line", LINE, {"form": "edge"}),
        ("line", LINE, {"outward": (0, 0, 0)}),
        ("line", LINE, {"points": [(0, 0, 0)]}),
    ],
)
def test_a_place_that_says_nothing_clear_is_refused(kind, base, change):
    with pytest.raises(ValidationError):
        Subject(vehicle="test-car", parts=PARTS, places=[base | change | {"kind": kind}])
