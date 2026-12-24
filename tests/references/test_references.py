"""Tracing and comparing on invented drawings whose true lines are known."""

import hashlib
import json
import math

import pytest

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")
pytest.importorskip("scipy")
from PIL import ImageDraw  # noqa: E402

from ves.references import combine, compare  # noqa: E402
from ves.references.sheet import DrawnView, Sheet  # noqa: E402
from ves.references.trace import trace  # noqa: E402

ORIGIN, MM = (520.0, 740.0), 2.0  # Drawing pixels, millimetres per drawing pixel.
SIZE = (2500, 880)


def crease(x):
    """Invented side crease: height above the ground at a station."""
    return 700 + 60 * np.sin((x + 400) / 900) - 0.012 * x


def body_outline():
    x = np.linspace(900, -3700, 400)
    roof = 820 + 560 * np.exp(-(((x + 1500) / 1050) ** 4))
    return np.concatenate([np.stack([x, roof], 1), [(-3700, 210), (900, 210)]])


def to_px(points, mm=MM, origin=ORIGIN):
    points = np.asarray(points, float)
    return np.stack([origin[0] - points[:, 0] / mm, origin[1] - points[:, 1] / mm], 1)


def drawing(lines, size=SIZE, noise=4.0, width=3.0, seed=3):
    """Strokes drawn four times larger and reduced, so that they have soft sides."""
    big = Image.new("L", (size[0] * 4, size[1] * 4), 255)
    pen = ImageDraw.Draw(big)
    for points in lines:
        pen.line([tuple(p * 4) for p in points], fill=40, width=int(width * 4), joint="curve")
    grey = np.asarray(big.resize(size, Image.Resampling.BOX), float)
    grey = grey + np.random.default_rng(seed).normal(0, noise, grey.shape)
    return np.clip(grey, 0, 255).astype(np.uint8)


def view(**extra):
    wheelbase = {"a": ORIGIN, "b": (ORIGIN[0] + 1400, ORIGIN[1]), "length_mm": 2800}
    base = {
        "view": "left",
        "image": "side.png",
        "sha256": "0" * 64,
        "scale": wheelbase,
        "origin_px": ORIGIN,
        "marks": [],
    }
    return DrawnView.model_validate(base | extra)


def marked(points, off=(0, 5, -5, 4, 0), **extra):
    """Marks placed by hand: some of them a few pixels beside the line."""
    points = [
        (float(x), float(y) + off[i % len(off)]) for i, (x, y) in enumerate(np.asarray(points))
    ]
    return {"name": "side-crease", "kind": "crease", "points": points, **extra}


STATIONS = np.linspace(500, -3300, 300)
CREASE = np.stack([STATIONS, crease(STATIONS)], 1)


def traced_crease(**extra):
    near = to_px(CREASE + [0, 62])  # A second stroke 31 pixels above.
    grey = drawing([to_px(CREASE), near, to_px([(-1000, 300), (-1000, 1300)])])
    sheet = view(marks=[marked(to_px(CREASE)[::60], **extra)])
    return trace(grey, sheet, sheet.marks[0])


def test_line_is_followed_within_its_stated_accuracy():
    line = traced_crease()
    x = -line.mm[:, 0]
    error = np.abs(-line.mm[:, 1] - crease(x))
    assert np.percentile(error, 95) <= line.accuracy_mm
    assert np.median(error) < 0.5 and error.max() < 4
    assert line.accuracy_mm < 6 and line.faint < 0.02 and not line.confirmed
    assert traced_crease(confirmed_by="A person").confirmed


def test_marks_beside_nothing_are_refused():
    sheet = view(marks=[marked([(100, 60), (400, 60)], off=(0,))])
    for noise in (0, 4, 12):
        grey = drawing([to_px(CREASE)], noise=noise)
        with pytest.raises(ValueError, match="nothing is drawn"):
            trace(grey, sheet, sheet.marks[0])
    outside = view(marks=[marked([(100, 60), (9000, 60)], off=(0,))])
    with pytest.raises(ValueError, match="outside the image"):
        trace(grey, outside, outside.marks[0])


def test_trace_that_leaves_the_stroke_is_refused():
    grey = drawing([to_px([*body_outline(), body_outline()[0]])])
    few = view(marks=[marked(to_px(body_outline())[[0, 60, 130, 200]], off=(0,))])
    with pytest.raises(ValueError, match="place more marks"):
        trace(grey, few, few.marks[0])


def test_edge_of_a_filled_area_is_followed():
    big = Image.new("L", (SIZE[0], SIZE[1]), 255)
    ImageDraw.Draw(big).polygon([tuple(p) for p in to_px(body_outline())], fill=120)
    grey = np.asarray(big)
    corners = to_px(body_outline())[[*range(0, 400, 21), 400, 401]]
    data = marked(corners, off=(0,), drawn="edge", closed=True) | {"kind": "outline"}
    sheet = view(marks=[data])
    line = trace(grey, sheet, sheet.marks[0])
    assert abs(np.ptp(line.mm[:, 0]) - 4600) < 8
    assert abs(np.ptp(line.mm[:, 1]) - np.ptp(body_outline()[:, 1])) < 8


def test_scale_turn_and_views():
    sheet = view(second_length={"a": (0, 0), "b": (0, 500), "length_mm": 1000})
    assert sheet.scale_conflicts() == []
    bent = view(second_length={"a": (0, 0), "b": (0, 500), "length_mm": 1100})
    assert "measures 1000.0 mm instead of 1100.0" in bent.scale_conflicts()[0]
    assert sheet.to_vehicle((ORIGIN[0] + 100, ORIGIN[1] - 50)) == {"x": -200.0, "z": 100.0}
    top = view(view="top").to_vehicle((ORIGIN[0], ORIGIN[1] - 10))
    assert top == {"x": 0.0, "y": -20.0}
    turned = view(turn_deg=90).to_mm((ORIGIN[0] + 10, ORIGIN[1]))
    assert np.allclose(turned, (0, 20))
    with pytest.raises(ValueError, match="same folder"):
        view(image="../side.png")
    with pytest.raises(ValueError, match="once"):
        Sheet(schema_version="ves.tracing.v1", views=[sheet, sheet])


def render(tmp_path, shift=0.0, bump=0.0, name="left", bumped=slice(150, 250), step=None):
    """A ves.view.v1 render of the invented shape at 1 mm per pixel, moved up by shift."""
    origin, size = (1050.0, 1500.0), (5000, 1700)
    edges = Image.new("L", size, 0)
    line = CREASE + [0, shift]
    if step is not None:  # A short stretch of the crease lies this much higher.
        line[100:106, 1] += step
    line = to_px(line, 1.0, origin)
    ImageDraw.Draw(edges).line([tuple(p - 0.5) for p in line], fill=85)
    shape = body_outline()
    shape[bumped, 1] += bump
    shape = [tuple(p - 0.5) for p in to_px(shape, 1.0, origin)]
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).polygon(shape, fill=255)
    images = {}
    for kind, image in (("edges", edges), ("mask", mask)):
        file = tmp_path / f"{name}.{kind}.png"
        image.save(file)
        images[kind] = {
            "file": file.name,
            "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
        }
    data = {
        "schema_version": "ves.view.v1",
        "view": "left",
        "mm_per_pixel": 1.0,
        "width_px": size[0],
        "height_px": size[1],
        "origin_px": origin,
        "right": [-1, 0, 0],
        "down": [0, 0, -1],
        "edge_values": {"outline": 255, "boundary": 170, "crease": 85},
        "images": images,
    }
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(data), "utf-8")
    return path


def test_comparison_measures_the_distance_and_its_control_fails(tmp_path):
    line = traced_crease()
    same = compare.load_render(render(tmp_path))
    result = compare.measure(line, same)
    assert result["result"] == "pass" and result["median_mm"] < 1 and result["missing"] < 0.01
    assert compare.control(line, same)["result"] == "pass"
    off = compare.measure(line, compare.load_render(render(tmp_path, shift=25)))
    assert off["result"] == "fail" and abs(off["median_mm"] - 25) < 1
    far = compare.measure(line, compare.load_render(render(tmp_path, shift=90)))
    assert far["result"] == "fail" and far["missing"] == 1 and far["median_mm"] is None
    assert result["far"] == [] and len(far["far"]) == 1 and far["far"][0]["off_mm"] is None
    # A render without the line cannot satisfy the control either.
    assert (
        compare.control(line, compare.load_render(render(tmp_path, shift=90)))["result"] == "fail"
    )


WAYS = ("drawing_to_render", "render_to_drawing")


def test_outline_is_compared_both_ways(tmp_path):
    grey = drawing([to_px([*body_outline(), body_outline()[0]])])
    corners = to_px(body_outline())[[*range(0, 400, 21), 400, 401]]
    sheet = view(marks=[marked(corners, off=(0,), closed=True) | {"kind": "outline"}])
    line = trace(grey, sheet, sheet.marks[0])
    good = compare.outline(line, compare.load_render(render(tmp_path)))
    assert good["result"] == "pass" and good["render_to_drawing"]["median_mm"] < 2
    bad = compare.outline(line, compare.load_render(render(tmp_path, bump=40)))
    assert bad["result"] == "fail" and bad["render_to_drawing"]["largest_mm"] > 30
    assert good["drawing_to_render"]["far"] == good["render_to_drawing"]["far"] == []
    # Too short to move the 95 % value, and still 80 mm off.
    short = compare.load_render(render(tmp_path, bump=80, bumped=slice(170, 200)))
    result = compare.outline(line, short)
    assert max(result[k]["p95_mm"] for k in WAYS) <= result["limit_mm"]
    assert result["result"] == "fail"
    station = body_outline()[185, 0]
    for way in WAYS:
        (place,) = result[way]["far"]
        assert abs(place["at"]["x"] - station) < 200 and 60 < place["off_mm"] < 85


def test_short_stretch_of_a_line_that_is_far_off_fails_and_is_listed(tmp_path):
    line = traced_crease()
    for step in (25, 90):  # Measured there, and too far away to be measured.
        result = compare.measure(line, compare.load_render(render(tmp_path, step=step)))
        assert result["p95_mm"] <= result["limit_mm"] and result["missing"] <= 0.05
        assert result["result"] == "fail" and result["far"]
        assert all(abs(p["at"]["x"] - CREASE[103, 0]) < 60 for p in result["far"])


def test_changed_or_mislabelled_render_is_refused(tmp_path):
    path = render(tmp_path)
    data = json.loads(path.read_text("utf-8"))
    path.write_text(json.dumps(data | {"right": [1, 0, 0]}), "utf-8")
    with pytest.raises(ValueError, match="does not face"):
        compare.load_render(path)
    path.write_text(json.dumps(data), "utf-8")
    (tmp_path / "left.mask.png").write_bytes((tmp_path / "left.edges.png").read_bytes())
    with pytest.raises(ValueError, match="has changed"):
        compare.load_render(path)


def test_views_are_joined_by_station_and_conflicts_reported():
    line = traced_crease()
    found = combine.by_station("left", line, [0, -1500, 2000])
    assert set(found) == {"z"} and found["z"][2] is None
    assert math.isclose(found["z"][1], crease(-1500), abs_tol=line.accuracy_mm)
    top = combine.by_station("top", line, [0])
    assert set(top) == {"y"}
    short = type(line)(**(vars(line) | {"mm": line.mm * [0.98, 1]}))
    assert combine.conflicts({"left": [line], "top": [line]}, {}) == []
    (conflict,) = combine.conflicts({"left": [line], "top": [short]}, {"x": "left"})
    assert conflict["governing"] == "left"
    assert conflict["axis"] == "x" and max(map(abs, conflict["off_mm"])) > 50
    # As long as before, but drawn from a wrong origin.
    beside = type(line)(**(vars(line) | {"mm": line.mm + [120, 0]}))
    (conflict,) = combine.conflicts({"left": [line], "top": [beside]}, {})
    assert conflict["off_mm"] == pytest.approx([-120, -120], abs=0.2)
    # The left half in one view and the right half in the other are the same line.
    other = type(line)(**(vars(line) | {"mm": line.mm * [1, -1]}))
    assert combine.conflicts({"top": [line], "underside": [line]}, {}) == []
    assert combine.conflicts({"top": [line], "underside": [other]}, {}) == []


def test_whole_sheet_with_overlay_and_comparison(tmp_path, monkeypatch):
    from ves.references import report

    with pytest.raises(ValueError, match="Git checkout"):
        report.check_folder(tmp_path)
    monkeypatch.setattr(report, "check_folder", lambda folder: None)
    image = tmp_path / "side.png"
    Image.fromarray(drawing([to_px(CREASE)])).save(image)
    good = marked(to_px(CREASE)[::60], confirmed_by="A person")
    lost = marked([(100, 60), (400, 60)], off=(0,)) | {"name": "lost"}
    digest = hashlib.sha256(image.read_bytes()).hexdigest()

    def sheet(*marks):
        path = tmp_path / "sheet.json"
        data = Sheet(schema_version="ves.tracing.v1", views=[view(marks=marks, sha256=digest)])
        path.write_text(data.model_dump_json(), "utf-8")
        return path

    first = report.run(sheet(good), tmp_path / "one", [render(tmp_path)])
    assert first["result"] == "pass" and len(first["controls"]) == 1
    (line,) = first["views"]["left"]
    assert line["state"] == "confirmed" and set(line) >= {"x", "z", "accuracy_mm"}
    with Image.open(tmp_path / "one/left.overlay.png") as picture:
        assert picture.size == (SIZE[0] * 2, SIZE[1] * 2)
    assert first["incomplete"] == []
    # Nothing failed in these, but they prove nothing.
    empty = report.run(sheet(), tmp_path / "empty", [render(tmp_path)])
    assert empty["result"] == "incomplete" and "no line was compared" in empty["incomplete"][0]
    alone = report.run(sheet(good), tmp_path / "alone", [])
    assert alone["result"] == "incomplete" and alone["incomplete"] == ["No render was compared"]
    unread = report.run(sheet(good | {"confirmed_by": None}), tmp_path / "p", [render(tmp_path)])
    assert unread["result"] == "incomplete" and "nobody has confirmed" in unread["incomplete"][0]
    second = report.run(sheet(good, lost), tmp_path / "two", [])
    assert second["result"] == "fail" and "lost: nothing is drawn" in second["refused"][0]["reason"]


def arch(centre, radius=170, start=20, end=160, stretch=1.0):
    """Marks along a wheel arch, each a little off, as placed by hand."""
    angles = np.radians(np.linspace(start, end, 9))
    wobble = np.array([0.6, -0.5, 0.3, -0.7, 0.5, 0.2, -0.4, 0.6, -0.3])
    x = centre[0] + (radius + wobble) * np.cos(angles)
    y = centre[1] - (radius + wobble) * np.sin(angles) * stretch
    return {"around": [(float(a), float(b)) for a, b in zip(x, y, strict=True)]}


def test_scale_from_wheel_arch_centres():
    rear = (ORIGIN[0] + 1400, ORIGIN[1])
    sheet = view(scale={"a": arch(ORIGIN), "b": arch(rear), "length_mm": 2800})
    assert sheet.mm_per_pixel == pytest.approx((2.0, 2.0), rel=2e-3)
    with pytest.raises(ValueError, match="too little"):
        flat = {"around": [(float(i), 0.0) for i in range(5)]}
        view(scale={"a": flat, "b": rear, "length_mm": 2800})
    with pytest.raises(ValueError, match="off any circle"):
        view(scale={"a": arch(ORIGIN, stretch=0.6, start=0, end=350), "b": rear, "length_mm": 9})


def test_stretched_drawing_uses_two_scales_and_says_so():
    down = {"a": (0, 0), "b": (0, 500), "length_mm": 1020}
    sheet = view(vertical_scale=down, second_length=down)
    assert sheet.to_mm((ORIGIN[0] + 100, ORIGIN[1] + 100)) == pytest.approx((200, 204))
    assert sheet.scale_conflicts() == []
    (note,) = sheet.stretch()
    assert "stretched" in note and "2.040 mm down" in note
    with pytest.raises(ValueError, match="must run down"):
        view(vertical_scale={"a": (0, 0), "b": (400, 500), "length_mm": 1020})


def test_governing_view_must_show_the_axis():
    def sheet(**governs):
        return Sheet(schema_version="ves.tracing.v1", views=[view()], governs=governs)

    assert sheet(x="left").governs == {"x": "left"}
    with pytest.raises(ValueError, match="does not show y"):
        sheet(y="left")
    with pytest.raises(ValueError, match="not in the sheet"):
        sheet(x="top")


def test_lengths_down_the_drawing_need_points_and_not_arches():
    for name in ("vertical_scale", "second_length"):
        down = {"a": arch(ORIGIN), "b": (ORIGIN[0], ORIGIN[1] - 500), "length_mm": 1000}
        with pytest.raises(ValueError, match="between wheel arches must run across"):
            view(**{name: down})


def test_accuracy_knows_the_error_of_both_scales_and_of_the_second_length():
    grey = drawing([to_px(CREASE)])

    def accuracy(**extra):
        sheet = view(marks=[marked(to_px(CREASE)[::60])], **extra)
        return trace(grey, sheet, sheet.marks[0]).accuracy_mm

    plain = accuracy()
    # Each end 0.7 pixels wrong, over 60 pixels: heights near 760 mm are then 18 mm off.
    short = {"a": (0, 0), "b": (0, 60), "length_mm": 120}
    assert accuracy(vertical_scale=short) > 760 * 1.4 / 60 > plain
    # 0.9 % is no conflict yet, but it is known, so it must be stated: 22 mm at 2500 mm.
    second = {"a": (0, 700), "b": (2300, 700), "length_mm": 4600 * 1.009}
    assert accuracy(second_length=second) > 0.0088 * 2500
    check = view(second_length=second).second_length_check()
    assert check["off_mm"] == pytest.approx(-41.4, abs=0.1)
    assert view(second_length=second).scale_conflicts() == []


def test_drawing_with_16_bits_is_read_like_one_with_8(tmp_path):
    grey = drawing([to_px(CREASE)])
    path = tmp_path / "deep.png"
    Image.fromarray(grey.astype(np.uint16) * 257).save(path)
    with Image.open(path) as image:
        assert image.mode.startswith("I")
    read = compare.load_grey(path, hashlib.sha256(path.read_bytes()).hexdigest())
    assert (read == grey).all()


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "WEBP", "TIFF", "BMP", "GIF", "PPM"])
def test_only_expected_picture_formats_are_read(kind, tmp_path):
    # The name says PNG each time: what counts is what the file holds.
    path = tmp_path / "side.png"
    Image.new("L", (40, 30), 128).save(path, kind)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if kind in compare.FORMATS:
        assert compare.load_grey(path, digest).shape == (30, 40)
    else:
        with pytest.raises(ValueError, match="side.png is not a picture in one of PNG, JPEG"):
            compare.load_grey(path, digest)
