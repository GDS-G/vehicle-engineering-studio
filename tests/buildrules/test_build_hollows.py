"""Hollows of the outer skin, on invented sheets seen from the left."""

import numpy
import pytest

from ves.buildrules.hollows import hollows


def sheet(shape, wide=1200, high=900, step=10, hole=None):
    """Triangles of a skin y = shape(x, z)."""
    x, z = numpy.meshgrid(
        numpy.arange(0, wide + 1, step), numpy.arange(0, high + 1, step), indexing="ij"
    )
    p = numpy.stack([x, 800 + shape(x, z), z], axis=-1).astype(float)
    a, b, c, d = p[:-1, :-1], p[1:, :-1], p[1:, 1:], p[:-1, 1:]
    kept = numpy.ones(a.shape[:2], bool)
    if hole:
        kept[hole] = False
    return numpy.concatenate([numpy.stack(t, axis=2)[kept] for t in ((a, b, c), (a, c, d))])


def bulge(x, z):
    return -((z - 450) ** 2) / 4000.0 - (x - 600) ** 2 / 20000.0


def fold(deep):
    return lambda x, z: bulge(x, z) - deep * numpy.exp(-(((z - 450) / 60.0) ** 2))


def back(wide=1200):
    """A flat far side, so that nobody looks at the skin from behind."""
    return sheet(lambda x, z: 0 * x - 400, wide=wide)


def look(skin, wide=1200, ridges=()):
    body = numpy.concatenate([skin, back(wide)])
    return hollows({"body": body}, [], 3.0, 400.0, ridges)


def test_a_smooth_skin_has_no_hollow():
    assert look(sheet(bulge)) == []


def test_a_fold_is_found_with_its_depth_and_place():
    short = sheet(lambda x, z: bulge(x, z) + (fold(20)(x, z) - bulge(x, z)) * (abs(x - 600) < 300))
    (found,) = look(short)
    assert (found.part, found.view, found.way) == ("body", "left", "skin")
    assert 12 < found.depth <= 20
    assert found.at[2] == pytest.approx(450, abs=15)


def test_a_fold_along_the_whole_vehicle_shows_in_its_outline():
    (found,) = look(sheet(fold(20)))
    assert found.way == "outline"  # Only a drawing can tell whether it is meant.


def test_a_shallow_fold_is_let_pass():
    assert look(sheet(fold(3))) == []


def ridged(x, z):
    """Two ridges of 25 x 5 mm, 200 mm apart."""
    return sum(5 * numpy.clip(1 - abs(z - at) / 12.5, 0, 1) for at in (350, 550))


def test_the_strip_between_two_stated_ridges_is_no_hollow():
    skin = sheet(ridged, step=2.5, wide=300)
    crests = [[(0, 805, at), (300, 805, at)] for at in (350, 550)]
    assert look(skin, 300)  # Nobody stated them.
    assert look(skin, 300, crests) == []


def test_a_fold_between_two_stated_ridges_is_found():
    def both(x, z):
        return ridged(x, z) - 15 * numpy.exp(-(((z - 450) / 25.0) ** 2))

    crests = [[(0, 805, at), (300, 805, at)] for at in (350, 550)]
    (found,) = look(sheet(both, step=2.5, wide=300), 300, crests)
    assert found.depth > 8


def test_a_window_ends_the_line():
    def frame(x, z):  # The skin leans in towards the window from both sides.
        return -numpy.clip(200 - abs(z - 450), 0, 200) / 10.0

    assert look(sheet(frame))
    assert look(sheet(frame, hole=numpy.s_[:, 30:60])) == []


def test_a_skin_behind_another_does_not_count():
    inner = sheet(lambda x, z: fold(20)(x, z) - 100)
    body = numpy.concatenate([inner, back()])
    assert hollows({"body": body}, [], 3.0, 400.0)
    assert hollows({"body": body, "door": sheet(bulge)}, [], 3.0, 400.0) == []
