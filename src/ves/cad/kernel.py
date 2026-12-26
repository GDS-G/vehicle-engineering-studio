"""Evaluates a validated recipe with build123d/OCP. Imported only inside the worker process."""

from __future__ import annotations

import hashlib
import math
import random
import time
from collections import deque
from collections.abc import Sequence
from contextlib import suppress
from functools import partial
from importlib.metadata import PackageNotFoundError, version
from itertools import chain, product
from pathlib import Path

import numpy as np
from build123d import (
    Axis,
    Compound,
    Edge,
    Face,
    GeomType,
    Kind,
    Location,
    Plane,
    Shape,
    Solid,
    Transition,
    Vector,
    Vertex,
    Wire,
    export_brep,
    export_step,
    import_brep,
    import_step,
)
from OCP.Bnd import Bnd_Box
from OCP.BOPAlgo import BOPAlgo_ArgumentAnalyzer
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import (
    BRepAlgoAPI_Check,
    BRepAlgoAPI_Common,
    BRepAlgoAPI_Cut,
    BRepAlgoAPI_Fuse,
)
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_Copy,
    BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakeSolid,
    BRepBuilderAPI_MakeVertex,
    BRepBuilderAPI_MakeWire,
    BRepBuilderAPI_Sewing,
)
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepFill import BRepFill
from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
from OCP.BRepGProp import BRepGProp, BRepGProp_Domain, BRepGProp_Face, BRepGProp_Vinert
from OCP.BRepLib import BRepLib
from OCP.BRepLProp import BRepLProp_SLProps
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
from OCP.collections import Array1_double, Array1_int, Array2_gp_Pnt, List_TopoDS_Shape
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.Geom import Geom_BSplineSurface
from OCP.GeomAbs import (
    GeomAbs_BezierCurve,
    GeomAbs_BezierSurface,
    GeomAbs_BSplineCurve,
    GeomAbs_BSplineSurface,
    GeomAbs_C0,
    GeomAbs_Circle,
    GeomAbs_CN,
    GeomAbs_Cone,
    GeomAbs_Cylinder,
    GeomAbs_Ellipse,
    GeomAbs_Line,
    GeomAbs_Plane,
    GeomAbs_Sphere,
    GeomAbs_SurfaceOfExtrusion,
    GeomAbs_SurfaceOfRevolution,
    GeomAbs_Torus,
)
from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Pnt2d, gp_Quaternion, gp_Trsf, gp_Vec, gp_Vec2d
from OCP.GProp import GProp_GProps
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.IntTools import IntTools_FClass2d
from OCP.ShapeBuild import ShapeBuild_Edge
from OCP.ShapeExtend import ShapeExtend_FAIL
from OCP.ShapeFix import ShapeFix_Edge, ShapeFix_Face
from OCP.ShapeUpgrade import (
    ShapeUpgrade_ShapeDivideArea,
    ShapeUpgrade_ShapeDivideContinuity,
    ShapeUpgrade_UnifySameDomain,
)
from OCP.Standard import Standard_NullObject
from OCP.StdFail import StdFail_NotDone
from OCP.TopAbs import (
    TopAbs_EDGE,
    TopAbs_FACE,
    TopAbs_FORWARD,
    TopAbs_IN,
    TopAbs_OUT,
    TopAbs_REVERSED,
    TopAbs_VERTEX,
)
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound, TopoDS_Wire
from scipy.interpolate import BSpline, PchipInterpolator
from scipy.optimize import linear_sum_assignment
from scipy.spatial import cKDTree

from ves.cad.recipe import Recipe, has_corner, recipe_digest
from ves.cad.report import TOLERANCES, CadError

ROUND_GRID = 6  # places per direction on each round
ROUND_TOLERANCE = 0.05  # of the radius
MAX_FACES = 5000
MIN_VOLUME_MM3 = 1e-6
STEP_TIMESTAMP = "1970-01-01T00:00:00"  # Fixed so that it never adds digest noise.
MANY_PATCHES = 1000  # of a face; from here on the sums run along its border
BORDER_BATCH = 200  # places on a border at once
BORDER_NODES = 12  # in each row of patches
BORDER_SPOTS = 6  # between two knots
SIMPLE_PARTS, SIMPLE_SPOTS = 4, 16  # the same around a plane, cylinder or cone
SIMPLE_GAP_MM = 0.1  # between two edges of its border
_SIMPLE = (GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone)
INTEGRATION_PRECISION = 1e-12  # 1e-7 was 2e-5 off for an ellipse
DIVIDE_MM = 1e-7
SWEPT_PARTS = 8
STRIP_MM = 0.01  # a narrower face is not cut into equal parts
# Cutting at the knots moves the border of a face by rounding: 1.2e-5 mm at most on five invented
# bodies and on beads. A lost piece that changed the volume of a car by 0.1% was like 0.5 mm.
CUT_BORDER_MM = 1e-4
CUT_RELATIVE = 1e-4  # for small faces, whose border is long for their area
CUT_STARTS = 4
CUT_MORE_PARTS = 2
GAUSS = tuple(map(tuple, np.polynomial.legendre.leggauss(12)))
# Deviation as a share of the size of the part, and angle; the first that fits.
MESH_CHECKS = ((1e-3, 0.3), (1e-4, 0.1), (1e-5, 0.05))
AREA_RELATIVE = 0.01
CROSSING_PIECES = 16  # between two knots
CLOSED_MM = 1e-6
BOUNDS_STARTS = 12
BOUNDS_MORE = 50
BOUNDS_CHECK_MM = 0.01
MERGE_VOLUME_RELATIVE = 1e-8
MERGE_BOUNDS_MM = 1e-5
NEAR_FACE_MM = 0.01
BOX_SLACK_MM = 0.05  # on top of the tolerances of the part
ENDLESS = ((-math.inf,) * 3, (math.inf,) * 3)
CHECK_RAY_TRIES = 5
CHECK_SEED = 22
CHECK_VOLUME_POINTS = 1000
CHECK_FACE_POINTS = 300
CHECK_MIN_FACE_POINTS = 4
CHECK_EDGE_POINTS = 2
CHECK_OFFSET_MM = 0.0137
CHECK_RAY_START_MM = 1.0
# On a car body the kernel found a crossing only with 0.01 mm, the tolerance of its own edges there.
# The check sees anything out of place by more than about 0.014 mm.
RETRY_MM = 0.01
# How many pairs of crossing faces an error names, of how many looked at, and in how many seconds.
# The clock is read between two pairs. Four boxes took 0.2 s on a car body.
MAX_CROSSINGS, PLACES_TRIED, PLACES_S = 4, 20, 10
EXACT_EDGE_MM = 1e-7  # tolerance of an edge that the kernel holds for exact
# What drawing the borders of the faces anew may change. The centre is the stricter one on a large
# part, volume and area on a small one.
REDRAWN = {**TOLERANCES, "volume_relative": 2e-4, "area_relative": 2e-4, "centroid_mm": 1e-3}
CHECK_CONFIRM_RAYS = 5  # that show no error of the kernel
# At 60 bad points clear rays never disagreed, and the others were up to 99% wrong. Clear rays were
# at least 2.2% of all, or at most 0.15% where the extension of a face runs through the point. This
# number of tries tells the two apart: only in the second case do the others decide.
CHECK_CLEAR_TRIES = 800
CHECK_PLAIN_RAYS = 15
CHECK_PAST_FACE_MM = 1e-4
BEAD_POINTS = (33, 65, 129, 257)  # along each side; the first that is close enough
BEAD_DEVIATION_MM = 0.0002  # between the skin and the edge of a bead, tried first
BEAD_LARGEST_DEVIATION_MM = 0.001  # still accepted, on a skin that bends sharply
BEAD_REACH_MM = 1.0  # how far the tool passes through the skin at most
BEAD_VOLUME_RELATIVE = 2e-3
BEAD_MIN_TOP_MM = 0.1
# Sections along the line, and what is left of the depth and widths at the very ends. The first try
# that passes all checks counts. On 60 random lines 65 sections made wavy walls and failed often.
# The last ones have straight walls: a smooth floor cannot follow a skin across a sharp line.
SHEET_STEEPEST = math.tan(math.radians(65))
SHEET_GAP_MM = 6.0  # between the points of a sheet's surface, at most
SHEET_CELLS = 4  # of them across the narrowest ramp
SHEET_ERROR_MM = 0.3  # between the stated and the built height
SHEET_CORNER_MM = (
    1.0  # the same within a ramp of a sharp corner of a panel, which comes out rounder
)
SHEET_BEND = 0.7  # thickness against the radius of a bend towards it
SHEET_THIN = 0.1  # of the thickness, up or down
SHEET_PLACES = 400
SHEET_CLOSER = 400  # of the places with the largest errors get a closer look
SHEET_WORST = 60  # places where height or thickness should be worst are measured too, each
SHEET_TRIES = 4
SHEET_FINER = 0.7  # the grid is made finer by this while the heights are too far off
SHEET_AREA_RELATIVE = 1e-4
MAX_SHEET_POINTS = 120_000  # 150,000 took 2.2 of the 4 GB that a worker may use
CREASE_TRIES = (
    (17, 0.01, True),
    (25, 0.01, True),
    (29, 0.01, True),
    (33, 0.03, True),
    (17, 0.01, False),
    (17, 0.03, False),
    (33, 0.03, False),
)
CREASE_CLEAR = 1.25  # what a straight wall may take away at most, as a share of the depth
CREASE_ERROR_MM = 0.2  # between the tool and the stated section
CREASE_PAST = 0.15  # how far the walls run on past the skin, as a share of their width
CREASE_WALL_POINTS = (7, 7, 17)  # across the steep wall, the round and the flat wall
CREASE_ACROSS = 24
CREASE_BAND = 1.6  # half width of the dense strip of points, in tangent lengths of the round
CREASE_POINTS = 41  # across that strip
CREASE_BASE_POINTS = (25, 49, 97)  # over the whole run; the first that is close enough
CREASE_GROWTH = 1.35  # between neighbouring gaps outside the strip
CREASE_DEVIATION_MM = 0.005  # between the drawn section and the curve through the points
CREASE_TURN = math.radians(2)  # below this the crease has faded out and has no radius to check
CREASE_TOLERANCE = 0.2  # of the radius, at a section
CREASE_SHARPEST = 0.5  # of the asked radius, anywhere between two sections
ALONG_SHARES = tuple((i + 0.5) / 9 for i in range(9))
ALONG_MM = 0.001
# An edge that bends less is smooth: a seam, or where an earlier round meets its sides.
SMOOTH_DEG = 0.5
SLIGHT_DEG = 6
RECESS_GRID = 12  # rays per direction over the outline
RECESS_CLEAR_MM = 1.0  # how far the cutter reaches out of the skin
ISLAND_FLOOR_MM = 2.0  # flat floor that has to stay between two borders of a recess
ISLAND_SPOTS = 120  # places around an island where that is measured
DEPTH_SPOTS = 600  # places inside and around a recess where its depth is measured
DEPTH_BESIDE_MM = 0.05  # and as close as this to its walls, on both sides
DEPTH_ERROR_MM = 1e-3


_KNOWN_PROPERTIES: deque = deque(maxlen=32)


def location(transform) -> Location:
    trsf = gp_Trsf()
    trsf.SetTransformation(
        gp_Quaternion(*transform.rotation_xyzw), gp_Vec(*transform.translation_mm)
    )
    return Location(trsf)


def _profile_wire(profile) -> Wire:
    if profile.kind == "rectangle":
        x, y = profile.center
        w, h = profile.width / 2, profile.height / 2
        corners = [(x - w, y - h), (x + w, y - h), (x + w, y + h), (x - w, y + h)]
        return Wire.make_polygon([Vector(*p, 0) for p in corners], close=True)
    if profile.kind == "circle":
        return Wire([Edge.make_circle(profile.radius, Plane((*profile.center, 0)))])
    if profile.kind == "ellipse":
        plane = Plane((*profile.center, 0))
        return Wire([Edge.make_ellipse(profile.x_radius, profile.y_radius, plane)])
    if profile.kind == "closed_spline":
        return Wire([Edge.make_spline([Vector(*p, 0) for p in profile.points], periodic=True)])
    if profile.kind == "polygon":
        return Wire.make_polygon([Vector(*p, 0) for p in profile.points], close=True)
    return Wire(_segment_edges(profile))


def _segment_edges(profile) -> list[Edge]:
    edges, current = [], profile.start
    for segment in profile.segments:
        if segment.kind == "corner":
            continue
        a, b = Vector(*current, 0), Vector(*segment.to, 0)
        if segment.kind == "line":
            edges.append(Edge.make_line(a, b))
        elif segment.kind == "arc":
            edges.append(Edge.make_three_point_arc(a, Vector(*segment.through, 0), b))
        else:
            edges.append(Edge.make_spline([a, *(Vector(*p, 0) for p in segment.through), b]))
        current = segment.to
    return edges


def _crosses_itself(wire: Wire) -> bool:
    """The kernel does not compare a spline with itself, so follow it in short straight pieces."""
    spots = []
    for edge in wire.edges():
        if edge.geom_type != GeomType.BSPLINE:
            continue
        curve = BRepAdaptor_Curve(edge.wrapped)
        first, last = curve.FirstParameter(), curve.LastParameter()
        count = CROSSING_PIECES * curve.NbKnots()
        run = [_xyz(curve.Value(float(u)))[:2] for u in np.linspace(first, last, count + 1)]
        spots.append(np.array(run))
    for run in spots:
        start, step = run[:-1], np.diff(run, axis=0)
        closed = math.dist(run[0], run[-1]) < CLOSED_MM
        for i in range(len(step) - 2):
            # The first and the last piece of a closed line meet in one point.
            end = len(step) - (closed and i == 0)
            others, moves = start[i + 2 : end], step[i + 2 : end]
            side = step[i][0] * (others[:, 1] - start[i][1]) - step[i][1] * (
                others[:, 0] - start[i][0]
            )
            after = side + step[i][0] * moves[:, 1] - step[i][1] * moves[:, 0]
            own = moves[:, 0] * (start[i][1] - others[:, 1]) - moves[:, 1] * (
                start[i][0] - others[:, 0]
            )
            ahead = own + moves[:, 0] * step[i][1] - moves[:, 1] * step[i][0]
            if np.any((side * after < 0) & (own * ahead < 0)):
                return True
    return False


def profile_face(profile) -> Face:
    wire = _profile_wire(profile)
    if not wire.is_closed:
        raise CadError("invalid_profile", "Profile is not closed")
    if _crosses_itself(wire):  # the kernel can fail on such a wire, or change it
        raise CadError("invalid_profile", "Profile crosses itself")
    face = Face(wire)
    if not face.is_valid or face.area < MIN_VOLUME_MM3:
        raise CadError("invalid_profile", "Profile crosses itself or encloses no area")
    if not BRepAlgoAPI_Check(face.wrapped, False, True).IsValid():
        raise CadError("invalid_profile", "Profile crosses itself")
    return face


class _Run:
    """Segments joined by corners, as one smooth line of points in the plane of the section.

    Within the tangent length of a corner the two sides are bent onto a circle. A side that is
    itself curved keeps its own bend on top of that.
    """

    def __init__(self, edges: list[Edge], radii: list[float]):
        lengths = [edge.length for edge in edges]
        self.turns, self.reach, bends = [], [], []
        for one, other, radius in zip(edges, edges[1:], radii, strict=False):
            before, after = one.tangent_at(1), other.tangent_at(0)
            turn = math.acos(max(-1.0, min(1.0, before.dot(after))))
            if turn > math.radians(150):
                raise CadError("invalid_profile", "A corner turns back too sharply for a radius")
            self.turns.append(turn)
            self.reach.append(radius * math.tan(turn / 2))
            bends.append((before, after, turn, radius))
        points, along, passed = [], [], 0.0
        for index, (edge, length) in enumerate(zip(edges, lengths, strict=True)):
            ends = [(index - 1, 0.0, 1), (index, length, -1)]
            ends = [end for end in ends if 0 <= end[0] < len(bends)]
            if sum(self.reach[k] for k, _, _ in ends) >= length:
                raise CadError("invalid_profile", "The corner radius is too large for a segment")
            stops = [np.linspace(0, length, 400)]
            stops += [at + side * np.linspace(0, 3 * self.reach[k], 120) for k, at, side in ends]
            for stop in np.unique(np.clip(np.concatenate(stops), 0, length)):
                point = edge.position_at(stop / length)
                for k, at, _ in ends:
                    point += self._bend(*bends[k], self.reach[k], stop - at)
                points.append((point.X, point.Y))
                along.append(passed + stop)
            passed += length
        points, along = np.array(points), np.array(along)
        gaps = np.linalg.norm(np.diff(points, axis=0), axis=1)
        keep = np.concatenate(([True], gaps > 1e-9))
        self.points = points[keep]
        self.along = np.concatenate(([0.0], np.cumsum(gaps[gaps > 1e-9])))
        self.length = self.along[-1]
        self.corners = np.interp(np.cumsum(lengths)[:-1], along[keep], self.along)

    @staticmethod
    def _bend(before, after, turn, radius, reach, distance) -> Vector:
        """From the straight side to the circle, at this distance from the corner."""
        if abs(distance) >= reach or turn < 1e-9:
            return Vector()
        inner, forward = (after - before).normalized(), (after + before).normalized()
        angle = turn / 2 * distance / reach
        circle = forward * (radius * math.sin(angle))
        circle += inner * (radius / math.cos(turn / 2) - radius * math.cos(angle))
        return circle - (after if distance >= 0 else before) * distance

    def at(self, distances) -> np.ndarray:
        return np.stack(
            [np.interp(distances, self.along, self.points[:, axis]) for axis in (0, 1)], axis=1
        )


def _crease_shares(places: list[float], bands: list[float], base: int) -> np.ndarray:
    """Shares of the run for its points: dense across each crease, then wider and wider."""
    shares = [0.0, 1.0]
    for place, band in zip(places, bands, strict=True):
        shares += [place + band * v for v in np.linspace(-1, 1, CREASE_POINTS)]
        gap = 2 * band / (CREASE_POINTS - 1) * CREASE_GROWTH
        reach = band + gap
        while band > 0 and gap < 1 / (base - 1):
            shares += [place - reach, place + reach]
            gap *= CREASE_GROWTH
            reach += gap
    for share in np.linspace(0, 1, base):
        near = zip(places, bands, strict=True)
        if all(abs(share - place) > 1.2 * band for place, band in near):
            shares.append(share)
    shares = np.unique([s for s in shares if 0 <= s <= 1])
    finest = min([2 * b / (CREASE_POINTS - 1) for b in bands if b > 0], default=1 / base) * 0.7
    kept = [0.0]
    for share in shares[1:-1]:
        if share - kept[-1] > finest and 1 - share > finest:
            kept.append(share)
    return np.array([*kept, 1.0])


def _run_edges(runs: list[_Run]) -> tuple[list[Edge], np.ndarray, np.ndarray]:
    """One spline per section, all with the same shares, so that the loft gets one smooth face."""
    count = len(runs[0].corners)
    places = [float(np.mean([r.corners[k] / r.length for r in runs])) for k in range(count)]
    # The strip is equally wide in every section. A width that changes makes the loft overshoot.
    widths = [CREASE_BAND * max(r.reach[k] for r in runs) for k in range(count)]
    mean = float(np.mean([r.length for r in runs]))
    bands = [width / mean for width in widths]
    for run in runs:
        stops = [0.0]
        for corner, width in zip(run.corners, widths, strict=True):
            stops += [corner - width, corner + width]
        if any(b < a for a, b in zip(stops, [*stops[1:], run.length], strict=True)):
            raise CadError("invalid_profile", "The corner radius is too large for a segment")
    for base in CREASE_BASE_POINTS:
        shares, edges, worst = _crease_shares(places, bands, base), [], 0.0
        for run in runs:
            known, stops = [0.0], [0.0]
            for place, band, corner, width in zip(places, bands, run.corners, widths, strict=True):
                known += [place - band, place + band] if band > 0 else [place]
                stops += [corner - width, corner + width] if band > 0 else [corner]
            pace = PchipInterpolator([*known, 1.0], [*stops, run.length])
            points = [Vector(*p, 0) for p in run.at(pace(shares))]
            edge = Edge.make_spline(points, parameters=[float(s) for s in shares])
            curve, between = BRepAdaptor_Curve(edge.wrapped), (shares[1:] + shares[:-1]) / 2
            found = np.array([_xyz(curve.Value(float(s)))[:2] for s in between])
            line = np.linalg.norm(found[:, None, :] - run.points[None, :, :], axis=2)
            nearest = np.argmin(line, axis=1)
            for spot, index in zip(found, nearest, strict=True):
                worst = max(worst, _line_distance(spot, run.points, index))
            edges.append(edge)
        if worst <= CREASE_DEVIATION_MM:
            break
    else:
        raise CadError(
            "too_complex", f"The section with a corner is only met within {worst:.3f} mm"
        )
    return edges, np.array(places), np.array(bands)


def _line_distance(spot, line, index: int) -> float:
    """Distance from a spot to the two pieces of a line of points beside the given point."""
    best = math.inf
    for a, b in ((index - 1, index), (index, index + 1)):
        if a < 0 or b >= len(line):
            continue
        piece = line[b] - line[a]
        share = min(1.0, max(0.0, float((spot - line[a]) @ piece / (piece @ piece))))
        best = min(best, float(np.linalg.norm(spot - line[a] - share * piece)))
    return best


def _creased_loft(step, notes: dict) -> Solid:
    """A loft whose corners get a radius inside the skin itself, with no seam along the crease."""
    layout = step.sections[0].profile.segments
    drawn = [_segment_edges(s.profile) for s in step.sections]
    for section in step.sections:
        profile_face(section.profile)
    groups, index = [[0]], 0
    for segment, following in zip(layout, layout[1:], strict=False):
        if segment.kind == "corner":
            continue
        index += 1
        if following.kind == "corner":
            groups[-1].append(index)
        else:
            groups.append([index])
    radii = [[s.radius for s in x.profile.segments if s.kind == "corner"] for x in step.sections]
    wires, checks, crease = [[] for _ in drawn], [], 0
    for group in groups:
        if len(group) == 1:
            for wire, edges in zip(wires, drawn, strict=True):
                wire.append(edges[group[0]])
            continue
        size = len(group) - 1
        runs = [
            _Run([edges[i] for i in group], own[crease : crease + size])
            for edges, own in zip(drawn, radii, strict=True)
        ]
        edges, places, bands = _run_edges(runs)
        for wire, edge in zip(wires, edges, strict=True):
            wire.append(edge)
        checks.append((crease, runs, edges, places, bands))
        crease += size
    spots = [location(s.placement) for s in step.sections]
    solid = Solid.loft([Wire(w).moved(at) for w, at in zip(wires, spots, strict=True)])
    for first, runs, edges, places, bands in checks:
        for k, (place, band) in enumerate(zip(places, bands, strict=True)):
            if band > 0:
                asked = [own[first + k] for own in radii]
                turns = [run.turns[k] for run in runs]
                middles = [
                    Vector(*_xyz(BRepAdaptor_Curve(edge.moved(at).wrapped).Value(float(place))))
                    for edge, at in zip(edges, spots, strict=True)
                ]
                found = _check_crease(solid, middles, asked, turns, place, band)
                if found:
                    notes["creases"].append({"step": step.id, "crease": first + k, **found})
    return solid


def _check_crease(solid, middles, asked, turns, place, band) -> dict | None:
    """Follow a crease along the skin and compare its sharpest radius with the one asked for."""
    skin = min(solid.faces(), key=lambda f: max(Vertex(*m).distance_to(f) for m in middles))
    surface = BRepAdaptor_Surface(skin.wrapped)
    whole = BRep_Tool.Surface_s(skin.wrapped)
    spots = [
        GeomAPI_ProjectPointOnSurf(gp_Pnt(*m), whole).LowerDistanceParameters() for m in middles
    ]
    # One of the two directions of the face runs along the crease; the other keeps the share.
    along = 0 if abs(spots[-1][0] - spots[0][0]) > abs(spots[-1][1] - spots[0][1]) else 1
    across = float(np.mean([s[1 - along] for s in spots]))
    if max(abs(s[1 - along] - across) for s in spots) > 1e-4:
        raise CadError("wrong_round", "The crease cannot be followed along the skin")
    ends = (
        (surface.FirstVParameter(), surface.LastVParameter())
        if along == 0
        else (surface.FirstUParameter(), surface.LastUParameter())
    )
    width = band * (ends[1] - ends[0])

    def sharpest(at: float) -> tuple[float, tuple]:
        best = (math.inf, None)
        for value in np.linspace(max(ends[0], across - width), min(ends[1], across + width), 161):
            spot = (at, float(value)) if along == 0 else (float(value), at)
            local = BRepLProp_SLProps(surface, *spot, 2, 1e-9)
            if not local.IsCurvatureDefined():
                return 1e-6, _xyz(local.Value())
            bend = max(abs(local.MaxCurvature()), abs(local.MinCurvature()))
            if bend * best[0] > 1:
                best = 1 / bend, _xyz(local.Value())
        return best

    seen = []
    for i, (spot, radius, turn) in enumerate(zip(spots, asked, turns, strict=True)):
        if turn >= CREASE_TURN:
            found, at = sharpest(spot[along])
            seen.append((found, radius, at))
            if abs(found / radius - 1) > CREASE_TOLERANCE:
                raise CadError(
                    "wrong_round",
                    f"The crease has a radius of {found:.2f} mm at section {i}; "
                    f"asked for {radius:g} mm",
                )
        if i + 1 == len(spots) or max(turn, turns[i + 1]) < CREASE_TURN:
            continue
        for share in (0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875):
            turning = [
                r for r, t in ((radius, turn), (asked[i + 1], turns[i + 1])) if t >= CREASE_TURN
            ]
            wanted = min(turning)
            found, at = sharpest(spot[along] + share * (spots[i + 1][along] - spot[along]))
            seen.append((found, wanted, at))
            if found < CREASE_SHARPEST * wanted:
                raise CadError(
                    "wrong_round",
                    f"The crease narrows to a radius of {found:.2f} mm between sections {i} and "
                    f"{i + 1}; asked for {wanted:g} mm. Add a section there, or let the "
                    "radius grow where the crease fades",
                )
    if not seen:
        return None
    found, wanted, at = min(seen)
    return {"asked_mm": wanted, "sharpest_mm": found, "sharpest_at_mm": at}


def _revolve(step) -> Solid:
    face = profile_face(step.profile).moved(location(step.placement))
    origin, direction = Vector(*step.axis.origin), Vector(*step.axis.direction)
    normal = face.normal_at()
    offset = abs((origin - face.center()).dot(normal))
    if abs(direction.dot(normal)) > 1e-6 or offset > 1e-4:
        raise CadError("invalid_axis", "Revolve axis must lie in the profile plane")
    # Measure in a frame whose Z is the axis and X is radial within the profile plane.
    frame = Plane(origin, x_dir=direction.cross(normal), z_dir=direction)
    box = face.moved(frame.location.inverse()).bounding_box()
    if box.min.X < -1e-4 and box.max.X > 1e-4:
        raise CadError("invalid_axis", "Profile crosses the revolve axis")
    return Solid.revolve(face, math.degrees(step.angle_rad), Axis(origin, direction))


def _sweep(step) -> Solid:
    points = [Vector(*p) for p in step.path.points]
    if step.path.kind == "polyline":
        path = Wire.make_polygon(points, close=False)
    else:
        path = Wire([Edge.make_spline(points)])
    tangent, x_axis = path.tangent_at(0), Vector(*step.x_axis)
    across = x_axis - tangent * x_axis.dot(tangent)
    if across.length < 1e-3:
        raise CadError("invalid_axis", "Sweep x_axis is parallel to the path start")
    plane = Plane(points[0], x_dir=across, z_dir=tangent)
    face = profile_face(step.profile).moved(plane.location)
    return Solid.sweep(face, path, transition=Transition.RIGHT)


def _properties(solid: Solid) -> tuple[float, np.ndarray, float]:
    """Volume, its centre, and area. Integrate copies of the faces that are cut at every knot.

    The kernel's integration, the adaptive one too, takes too few points on a curve with many
    knots: the volume of a plate inside one closed spline was 2.6% off, one with strong waves 62%.
    Between two knots everything is one polynomial, and the result is exact. Each face is cut on
    its own: cutting a whole car body at once gave broken faces without any error.
    A face with very many knots, or a simple one with splines around it, is integrated along its
    border instead.
    """
    for shape, *known in _KNOWN_PROPERTIES:
        if shape.IsEqual(solid.wrapped):
            return tuple(known)
    builder, pieces, areas = BRep_Builder(), TopoDS_Compound(), []
    builder.MakeCompound(pieces)
    volume, moment, box = 0.0, np.zeros(3), solid.bounding_box()
    # Seen from the middle of the part, small gaps between its faces matter least.
    middle = np.array([(a + b) / 2 for a, b in zip(box.min, box.max, strict=True)])
    for face in solid.faces():
        sums = _border_sums if _has_many_knots(face) else _simple_sums if _is_simple(face) else None
        found = sums and sums(face, middle)
        if found:
            own, volume_there, moment_there = found
            areas.append(own)
            volume, moment = volume + volume_there, moment + moment_there
            continue
        divided, area = _cut_at_knots(face), GProp_GProps()
        builder.Add(pieces, divided)
        BRepGProp.SurfaceProperties_s(divided, area, False)
        areas.append(abs(area.Mass()))
    # Cutting can lose a piece of a face without an error, so compare with the uncut faces. Their
    # own area can be wrong on a curve with many knots, and then a mesh decides.
    area = sum(areas)
    for source in (_uncut_areas, *(partial(_mesh_areas, *check) for check in MESH_CHECKS)):
        off = sum(abs(a - b) for a, b in zip(areas, source(solid), strict=True))
        if off <= AREA_RELATIVE * area:
            break
    else:
        raise CadError(
            "kernel_error",
            f"The measurement is uncertain: {off:.1f} of {area:.1f} mm2 differ from a mesh",
        )
    if volume or moment.any():
        # For part of a skin the kernel measures from a point of its own choice, so ask by face.
        for piece in Shape.cast(pieces).faces():
            there = BRepGProp_Face(piece.wrapped)
            own = BRepGProp_Vinert(
                there, BRepGProp_Domain(piece.wrapped), gp_Pnt(*middle), INTEGRATION_PRECISION
            )
            if own.Mass():
                moment += own.Mass() * (np.array(_xyz(own.CentreOfMass())) - middle)
                volume += own.Mass()
    else:
        whole = GProp_GProps()
        BRepGProp.VolumeProperties_s(pieces, whole, INTEGRATION_PRECISION, False, False)
        volume = whole.Mass()
        moment = volume * (np.array(_xyz(whole.CentreOfMass())) - middle)
    _KNOWN_PROPERTIES.append((solid.wrapped, volume, middle + moment / volume, area))
    return volume, middle + moment / volume, area


def _has_many_knots(face: Face) -> bool:
    surface = BRepAdaptor_Surface(face.wrapped)
    if surface.GetType() != GeomAbs_BSplineSurface:
        return False
    spline = surface.BSpline()
    plain = not (
        spline.IsURational() or spline.IsVRational() or spline.IsUPeriodic() or spline.IsVPeriodic()
    )
    return plain and (spline.NbUKnots() - 1) * (spline.NbVKnots() - 1) > MANY_PATCHES


def _border_sums(face: Face, middle: np.ndarray) -> tuple[float, float, np.ndarray]:
    """Area, volume and first moment of a spline face, as cones from middle like the kernel's. The
    moment is about middle too.

    A sum over the face is a sum along its border of what lies between a fixed line and the
    border, by Green's theorem. That part runs from knot to knot, where all is one polynomial.
    """
    spline = BRepAdaptor_Surface(face.wrapped).BSpline()
    degrees = spline.UDegree(), spline.VDegree()
    poles = (
        np.array(
            [
                [_xyz(spline.Pole(i + 1, j + 1)) for j in range(spline.NbVPoles())]
                for i in range(spline.NbUPoles())
            ]
        )
        - middle
    )
    knots = [
        np.repeat([at(i + 1) for i in range(n)], [times(i + 1) for i in range(n)])
        for at, times, n in (
            (spline.UKnot, spline.UMultiplicity, spline.NbUKnots()),
            (spline.VKnot, spline.VMultiplicity, spline.NbVKnots()),
        )
    ]
    acting = [BSpline(k, np.eye(len(k) - d - 1), d) for k, d in zip(knots, degrees, strict=True)]
    lines = np.unique(knots[0])
    spots, weights = (np.array(x) for x in np.polynomial.legendre.leggauss(BORDER_SPOTS))
    half = np.diff(lines) / 2
    # Between two knots only a few points of the surface count.
    first = np.searchsorted(knots[0], lines[:-1], "right") - 1 - degrees[0]
    near = first[:, None] + np.arange(degrees[0] + 1)

    def across(u, cell):
        """How much the near points count at u, of shape (places, spots), and the slopes."""
        return (
            np.take_along_axis(
                acting[0](u.ravel(), slope).reshape(*u.shape, -1), near[cell][:, None, :], axis=2
            )
            for slope in (0, 1)
        )

    def sums(value, slope, v_value, v_slope, how):
        """Area, volume and moment per unit of both parameters."""
        at, along_u, along_v = (
            np.einsum(how, a, b, optimize=True)
            for a, b in ((value, v_value), (slope, v_value), (value, v_slope))
        )
        normal = np.cross(along_u, along_v)
        height = (at * normal).sum(-1)[..., None]
        size = np.linalg.norm(normal, axis=-1)[..., None]
        return np.concatenate([size, height / 3, at * height / 4], axis=-1)

    def v_poles(v):
        return [
            np.einsum("kb,abd->kad", acting[1](v, slope), poles, optimize=True) for slope in (0, 1)
        ]

    source, places, steps = TopoDS.Face(face.wrapped.Oriented(TopAbs_FORWARD)), [], []
    walk = TopExp_Explorer(source, TopAbs_EDGE)
    while walk.More():
        edge = TopoDS.Edge(walk.Current())
        at, step = _border_places(BRepAdaptor_Curve2d(edge, source), knots, spots, weights)
        places.append(at)
        steps.append(-step if edge.Orientation() == TopAbs_REVERSED else step)
        walk.Next()
    (u, v), steps = np.vstack(places).T, np.concatenate(steps)
    rows = np.unique(knots[1])
    u, v = np.clip(u, lines[0], lines[-1]), np.clip(v, rows[0], rows[-1])
    cell = np.clip(np.searchsorted(lines, u, "right") - 1, 0, len(half) - 1)
    row = np.clip(np.searchsorted(rows, v, "right") - 1, 0, len(rows) - 2)

    # Whole patches, from the first line on, are summed at a few places of each row only. In v
    # these sums are one polynomial, which so many places fix.
    nodes = np.cos((np.arange(BORDER_NODES) + 0.5) * math.pi / BORDER_NODES)
    factors = np.array([1 / np.prod(n - np.delete(nodes, k)) for k, n in enumerate(nodes)])
    used, index = np.unique(row, return_inverse=True)
    size = np.diff(rows)[used] / 2
    at = (rows[used][:, None] + size[:, None] * (1 + nodes)).ravel()
    whole = tuple(across(lines[:-1, None] + half[:, None] * (1 + spots), np.arange(len(half))))
    upto = np.zeros((len(at), len(lines), 5))
    for low in range(0, len(at), BORDER_BATCH):
        both = (q[:, near] for q in v_poles(at[low : low + BORDER_BATCH]))
        found = sums(*whole, *both, "csa,kcad->kcsd")
        cells = np.einsum("kcsd,s,c->kcd", found, weights, half, optimize=True)
        upto[low : low + BORDER_BATCH, 1:] = np.cumsum(cells, axis=1)
    upto = upto.reshape(len(used), BORDER_NODES, len(lines), 5)
    apart = ((v - rows[row]) / size[index] - 1)[:, None] - nodes
    apart = np.where(np.abs(apart) < 1e-14, 1e-14, apart)
    share = factors / apart
    share /= share.sum(1, keepdims=True)
    total = steps @ np.einsum("kn,knd->kd", share, upto[index, :, cell])

    # And the patch that holds the place, from its first line to the place.
    left = (u - lines[cell]) / 2
    for low in range(0, len(u), BORDER_BATCH):
        now = slice(low, low + BORDER_BATCH)
        there = across(lines[cell[now]][:, None] + left[now, None] * (1 + spots), cell[now])
        own = (np.take_along_axis(q, near[cell[now]][:, :, None], axis=1) for q in v_poles(v[now]))
        part = sums(*there, *own, "ksa,kad->ksd")
        total += np.einsum("ksd,s,k,k->d", part, weights, left[now], steps[now], optimize=True)
    # The border may run round the face either way; the area says which.
    total *= math.copysign(1, total[0])
    turned = -1 if face.wrapped.Orientation() == TopAbs_REVERSED else 1
    return total[0], turned * total[1], turned * total[2:]


def _is_simple(face: Face) -> bool:
    """A plane, cylinder or cone with a spline in its border."""
    if BRepAdaptor_Surface(face.wrapped).GetType() not in _SIMPLE:
        return False
    curves = (BRepAdaptor_Curve2d(edge.wrapped, face.wrapped) for edge in face.edges())
    return any(curve.GetType() == GeomAbs_BSplineCurve for curve in curves)


def _simple_sums(face: Face, middle: np.ndarray) -> tuple[float, float, np.ndarray] | None:
    """The same as _border_sums, for a plane, cylinder or cone.

    The edges of a border can miss each other by some 0.01 mm. The kernel counts each gap times
    the way to one side of the face, and was 2 mm2 off on a skin of 1,400 mm; the same skin read
    from a file was 2 mm2 off the other way. So the gaps are closed here, each in its place. A
    wider one is no matter of tolerances; then nothing is returned.
    """
    surface = BRepAdaptor_Surface(face.wrapped)
    source = TopoDS.Face(face.wrapped.Oriented(TopAbs_FORWARD))
    spots, weights = (np.array(x) for x in np.polynomial.legendre.leggauss(SIMPLE_SPOTS))
    places, steps, starts, ends = [], [], [], []
    walk = TopExp_Explorer(source, TopAbs_EDGE)
    while walk.More():
        edge = TopoDS.Edge(walk.Current())
        curve = BRepAdaptor_Curve2d(edge, source)
        way = -1 if edge.Orientation() == TopAbs_REVERSED else 1
        cuts = Array1_double(1, curve.NbIntervals(GeomAbs_CN) + 1)
        curve.Intervals(cuts, GeomAbs_CN)
        cuts = [cuts.Value(i + 1) for i in range(cuts.Length())]
        for low, high in zip(cuts, cuts[1:], strict=False):
            half = (high - low) / 2 / SIMPLE_PARTS
            for part, (spot, weight) in product(
                range(SIMPLE_PARTS), zip(spots, weights, strict=True)
            ):
                point, along = gp_Pnt2d(), gp_Vec2d()
                curve.D1(float(low + half * (2 * part + 1 + spot)), point, along)
                places.append((point.X(), point.Y()))
                steps.append(way * half * weight * along.Y())
        tips = [(p.X(), p.Y()) for p in (curve.Value(cuts[0]), curve.Value(cuts[-1]))]
        starts.append(tips[0 if way > 0 else 1])
        ends.append(tips[1 if way > 0 else 0])
        walk.Next()
    starts, ends = np.array(starts), np.array(ends)
    apart = np.linalg.norm(ends[:, None] - starts, axis=2)
    one, other = linear_sum_assignment(apart)
    joined = zip(ends[one], starts[other], strict=True)
    if any(surface.Value(*a).Distance(surface.Value(*b)) > SIMPLE_GAP_MM for a, b in joined):
        return None
    places = np.vstack([places, (ends[one] + starts[other]) / 2])
    steps = np.concatenate([steps, starts[other][:, 1] - ends[one][:, 1]])

    u, v = places.T
    first = (u.min() + u.max()) / 2
    left = (u - first) / 2
    across = first + left[:, None] * (1 + spots)
    v = np.broadcast_to(v[:, None], across.shape)
    kind = surface.GetType()
    if kind == GeomAbs_Plane:
        own, lean = surface.Plane(), None
    elif kind == GeomAbs_Cone:
        own = surface.Cone()
        radius, lean = own.RefRadius(), own.SemiAngle()
    else:
        own = surface.Cylinder()
        radius, lean = own.Radius(), 0.0
    frame = own.Position()
    x, y, z = (
        np.array([d.X(), d.Y(), d.Z()])
        for d in (frame.XDirection(), frame.YDirection(), frame.Direction())
    )
    origin = np.array(_xyz(frame.Location())) - middle
    across, v = across[..., None], v[..., None]
    if lean is None:
        at = origin + across * x + v * y
        normal = np.broadcast_to(np.cross(x, y), at.shape)
    else:
        out = np.cos(across) * x + np.sin(across) * y
        round_it = np.cos(across) * y - np.sin(across) * x
        far = radius + v * math.sin(lean)
        at = origin + far * out + v * math.cos(lean) * z
        normal = far * np.cross(round_it, math.sin(lean) * out + math.cos(lean) * z)
    height = (at * normal).sum(-1)[..., None]
    size = np.linalg.norm(normal, axis=-1)[..., None]
    found = np.concatenate([size, height / 3, at * height / 4], axis=-1)
    total = np.einsum("ksd,s,k,k->d", found, weights, left, steps, optimize=True)
    total *= math.copysign(1, total[0])
    turned = -1 if face.wrapped.Orientation() == TopAbs_REVERSED else 1
    return total[0], turned * total[1], turned * total[2:]


def _border_places(curve, knots, spots, weights) -> tuple[np.ndarray, np.ndarray]:
    """Places along one edge in the parameters of its face, and the step in v each stands for.

    The edge is cut where it crosses a knot line, so that each piece belongs to one patch.
    """
    ends = Array1_double(1, curve.NbIntervals(GeomAbs_CN) + 1)
    curve.Intervals(ends, GeomAbs_CN)
    ends = [ends.Value(i + 1) for i in range(ends.Length())]
    places, steps = [], []
    knots = [np.unique(k) for k in knots]
    cell = [np.diff(k).min() for k in knots]

    def at(share):
        point = curve.Value(float(share))
        return point.X(), point.Y()

    def crossing(one, other, axis, line):
        below = at(one)[axis] < line
        for _ in range(50):
            middle = (one + other) / 2
            if (at(middle)[axis] < line) == below:
                one = middle
            else:
                other = middle
        return (one + other) / 2

    for one, other in zip(ends, ends[1:], strict=False):
        spread = np.array([at(s) for s in np.linspace(one, other, 9)])
        count = math.ceil((np.abs(np.diff(spread, axis=0)).sum(0) / cell).max() * 2) or 1
        shares = np.linspace(one, other, count + 1)
        spread = np.array([at(s) for s in shares])
        cuts = list(shares)
        for axis, lines in enumerate(knots):
            for k in range(count):
                low, high = sorted((spread[k, axis], spread[k + 1, axis]))
                for line in lines[
                    np.searchsorted(lines, low, "right") : np.searchsorted(lines, high)
                ]:
                    cuts.append(crossing(shares[k], shares[k + 1], axis, line))
        cuts = np.unique(cuts)
        for low, high in zip(cuts, cuts[1:], strict=False):
            half = (high - low) / 2
            for spot, weight in zip(spots, weights, strict=True):
                point, along = gp_Pnt2d(), gp_Vec2d()
                curve.D1(float(low + half * (1 + spot)), point, along)
                places.append((point.X(), point.Y()))
                steps.append(half * weight * along.Y())
    return np.array(places), np.array(steps)


def _uncut_areas(solid: Solid) -> list[float]:
    areas = []
    for face in solid.faces():
        area = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face.wrapped, area, False)
        areas.append(abs(area.Mass()))
    return areas


def _mesh_areas(deviation: float, angle: float, solid: Solid) -> list[float]:
    # A mesh stays on its shape, so it needs a copy.
    copy, size = Shape.cast(BRepBuilderAPI_Copy(solid.wrapped).Shape()), solid.bounding_box()
    BRepMesh_IncrementalMesh(copy.wrapped, size.diagonal * deviation, False, angle, True)
    areas = []
    for face in copy.faces():
        area = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face.wrapped, area, False, True)
        areas.append(abs(area.Mass()))
    return areas


def _cut_at_knots(face: Face):
    """Cut a face at its knots, in the first way that loses none of it.

    The kernel can drop pieces without an error, depending on the edge at which a border starts.
    """
    whole = _parameter_area(face.wrapped)
    border = sum(edge.length for edge in face.edges())
    limit = min(CUT_BORDER_MM * border / face.area, CUT_RELATIVE)
    # A swept face has no knots, but the side of a flat ellipse was 0.8% off in one piece.
    swept = BRepAdaptor_Surface(face.wrapped).GetType() in (
        GeomAbs_SurfaceOfExtrusion,
        GeomAbs_SurfaceOfRevolution,
    )
    # Equal parts of a strip 960 mm long and 0.0001 mm wide would be millions, without an end.
    strip = 2 * face.area / border < STRIP_MM
    parts = SWEPT_PARTS if swept and not strip else 1
    ways = [(start, parts) for start in range(CUT_STARTS)]
    ways += [(0, parts + more) for more in range(1, CUT_MORE_PARTS + 1) if not strip]
    best, nearest = math.inf, None
    for start, count in ways:
        divided = _divide(_started_at(face, start), count)
        pieces = sum(_parameter_area(piece.wrapped) for piece in Shape.cast(divided).faces())
        miss = abs(pieces / whole - 1)
        if miss <= limit:
            return divided
        if miss < best:
            best, nearest = miss, divided
    # The kernel can make an edge that lies up to 0.6 mm off its face; no cut fits that exactly.
    if best <= CUT_RELATIVE:
        return nearest
    raise CadError(
        "kernel_error", f"The kernel changed {best:.2g} of a face when it was cut to measure it"
    )


def _divide(shape, count: int):
    if count > 1:
        parts = ShapeUpgrade_ShapeDivideArea(shape)
        parts.SetSplittingByNumber(True)
        parts.NbParts = count
        if parts.Perform():
            shape = parts.Result()
    divide = ShapeUpgrade_ShapeDivideContinuity(shape)
    divide.SetBoundaryCriterion(GeomAbs_CN)
    divide.SetSurfaceCriterion(GeomAbs_CN)
    # Lines in the parameters of a face stay whole: cutting them can fail, and changed nothing.
    divide.SetPCurveCriterion(GeomAbs_C0)
    divide.SetTolerance(DIVIDE_MM)
    divide.Perform()
    if divide.Status(ShapeExtend_FAIL):
        raise CadError("kernel_error", "The kernel could not divide a face to measure it")
    return divide.Result()


def _started_at(face: Face, index: int):
    """The same face, with borders that start at another edge."""
    if not index:
        return face.wrapped
    builder, source = BRep_Builder(), TopoDS.Face(face.wrapped.Oriented(TopAbs_FORWARD))
    copy = source.EmptyCopied()
    for wire in Shape.cast(source).wires():
        walk, edges, border = BRepTools_WireExplorer(wire.wrapped, source), [], TopoDS_Wire()
        while walk.More():
            edges.append(walk.Current())
            walk.Next()
        start = index % len(edges)
        builder.MakeWire(border)
        for edge in edges[start:] + edges[:start]:
            builder.Add(border, edge)
        border.Closed(True)
        builder.Add(copy, border.Oriented(wire.wrapped.Orientation()))
    return copy.Oriented(face.wrapped.Orientation())


def _parameter_area(shape) -> float:
    """The area of a face in its own two parameters, from its border alone.

    A cut keeps the parameters, so the pieces of a face have the same sum but for rounding.
    """
    face, total = TopoDS.Face(shape.Oriented(TopAbs_FORWARD)), 0.0
    surface = BRepAdaptor_Surface(face)
    middle = (surface.FirstUParameter() + surface.LastUParameter()) / 2
    walk = TopExp_Explorer(face, TopAbs_EDGE)
    while walk.More():
        edge = TopoDS.Edge(walk.Current())
        curve = BRepAdaptor_Curve2d(edge, face)
        knots = Array1_double(1, curve.NbIntervals(GeomAbs_CN) + 1)
        curve.Intervals(knots, GeomAbs_CN)
        side = 0.0
        for i in range(1, knots.Length()):
            half = (knots.Value(i + 1) - knots.Value(i)) / 2
            for at, weight in zip(*GAUSS, strict=True):
                point, along = gp_Pnt2d(), gp_Vec2d()
                curve.D1(knots.Value(i) + half * (1 + at), point, along)
                side += half * weight * (point.X() - middle) * along.Y()
        total += -side if edge.Orientation() == TopAbs_REVERSED else side
        walk.Next()
    return abs(total)


def _solid_volume(solid: Solid) -> float:
    return _properties(solid)[0]


def _solid_area(solid: Solid) -> float:
    return _properties(solid)[2]


def _volume(solids: list[Solid]) -> float:
    return sum(_solid_volume(s) for s in solids)


def _merge_faces(solid: Solid) -> Solid:
    """Join split faces on a copy; keep the unmerged solid unless the merge changed nothing else.

    The merge step can break sphere and torus faces, and it edits the shapes it is given.
    """
    try:
        copy = BRepBuilderAPI_Copy(solid.wrapped).Shape()
        merge = ShapeUpgrade_UnifySameDomain(copy, True, True, True)
        merge.AllowInternalEdges(False)
        merge.Build()
        merged = Compound([Shape.cast(merge.Shape())]).solids()
        if len(merged) != 1 or not merged[0].is_valid:
            return solid
        if len(merged[0].faces()) == len(solid.faces()) and len(merged[0].edges()) == len(
            solid.edges()
        ):
            return solid  # nothing was joined, and measuring both takes seconds
        old, new = solid.bounding_box(), merged[0].bounding_box()
        shift = max(
            abs(a - b) for a, b in zip((*old.min, *old.max), (*new.min, *new.max), strict=True)
        )
        change = abs(_solid_volume(merged[0]) / _solid_volume(solid) - 1)
        return merged[0] if change <= MERGE_VOLUME_RELATIVE and shift <= MERGE_BOUNDS_MM else solid
    except Exception:  # any kernel failure here only costs the optional merge
        return solid


def _outer_box(faces: list[Face]) -> tuple[tuple, tuple]:
    """Low and high corner of a box proven to hold the faces, and so a solid that they bound.

    The kernel's own boxes can be too small: AddOptimal on smooth lofts, Add on tilted rings.
    Where no bound is proven the box is endless, so it can cost time but never hide a point.
    """
    corners = [corner for face in faces for corner in _face_corners(face)]
    if not corners:
        return ENDLESS
    low, high = (tuple(pick(axis) for axis in zip(*corners, strict=True)) for pick in (min, max))
    return low, high


def _face_corners(face: Face) -> list[tuple]:
    surface = BRepAdaptor_Surface(face.wrapped)
    kind = surface.GetType()
    slack = BOX_SLACK_MM + BRep_Tool.Tolerance_s(face.wrapped)
    if kind == GeomAbs_Sphere:
        ball = surface.Sphere()
        return _around(_xyz(ball.Location()), [ball.Radius() + slack] * 3)
    if kind == GeomAbs_Torus:
        ring = surface.Torus()
        axis = _xyz(ring.Axis().Direction())
        reach = [ring.MajorRadius() * math.sqrt(max(0.0, 1 - a * a)) for a in axis]
        return _around(_xyz(ring.Location()), [r + ring.MinorRadius() + slack for r in reach])
    if kind in (GeomAbs_BSplineSurface, GeomAbs_BezierSurface):
        # The surface lies in the convex hull of its control points.
        net = surface.BSpline() if kind == GeomAbs_BSplineSurface else surface.Bezier()
        rows, columns = range(1, net.NbUPoles() + 1), range(1, net.NbVPoles() + 1)
        return _hull([_xyz(net.Pole(i, j)) for i in rows for j in columns], slack)
    if kind in (GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_SurfaceOfExtrusion):
        # A straight line through any point of the face ends on its outline at both sides.
        corners = []
        for edge in face.edges():
            found = _edge_corners(edge)
            if not found:
                return list(ENDLESS)
            corners += found
        return corners or list(ENDLESS)
    return list(ENDLESS)


def _edge_corners(edge: Edge) -> list[tuple]:
    """Corners of a box proven to hold the edge, or nothing."""
    ends = [BRep_Tool.Pnt_s(v.wrapped) for v in edge.vertices()]
    slack = BOX_SLACK_MM + BRep_Tool.Tolerance_s(edge.wrapped)
    slack += max((BRep_Tool.Tolerance_s(v.wrapped) for v in edge.vertices()), default=0.0)
    if BRep_Tool.Degenerated_s(edge.wrapped):
        return _hull([_xyz(p) for p in ends], slack)
    curve = BRepAdaptor_Curve(edge.wrapped)
    kind = curve.GetType()
    if kind == GeomAbs_Line:
        ends = [curve.Value(curve.FirstParameter()), curve.Value(curve.LastParameter())]
        return _hull([_xyz(p) for p in ends], slack)
    if kind in (GeomAbs_Circle, GeomAbs_Ellipse):
        whole = curve.Circle() if kind == GeomAbs_Circle else curve.Ellipse()
        radius = whole.Radius() if kind == GeomAbs_Circle else whole.MajorRadius()
        return _around(_xyz(whole.Location()), [radius + slack] * 3)
    if kind in (GeomAbs_BSplineCurve, GeomAbs_BezierCurve):
        line = curve.BSpline() if kind == GeomAbs_BSplineCurve else curve.Bezier()
        return _hull([_xyz(line.Pole(i + 1)) for i in range(line.NbPoles())], slack)
    return []


def _around(centre, reach) -> list[tuple]:
    pairs = list(zip(centre, reach, strict=True))
    return [tuple(c - r for c, r in pairs), tuple(c + r for c, r in pairs)]


def _hull(points: list[tuple], slack: float) -> list[tuple]:
    if not points:
        return []
    axes = list(zip(*points, strict=True))
    return [tuple(min(a) - slack for a in axes), tuple(max(a) + slack for a in axes)]


def _boxes_meet(first, second, margin: float = 0.0) -> bool:
    return all(
        a <= d + margin and c <= b + margin for a, b, c, d in zip(*first, *second, strict=True)
    )


class _Probe:
    """Tells whether a point is inside a solid by counting surface crossings along rays.

    Only the rays decide. A box here that is too small hides the same strip of the inputs and of
    the result, so a wrong result would agree with them.
    """

    def __init__(self, solids: list[Solid]):
        self.parts = []
        for solid in solids:
            rays = IntCurvesFace_ShapeIntersector()
            rays.Load(solid.wrapped, 1e-7)
            self.parts.append(rays)

    def holders(self, point, rng: random.Random, count: int) -> int:
        """How many of the solids contain the point."""
        return sum(self._holds(rays, point, rng, count) for rays in self.parts)

    def _holds(self, rays, point, rng: random.Random, count: int) -> bool:
        if count == 1:
            return self._odd(rays, point, rng)
        clear, repaired = [], []
        for _ in range(CHECK_CLEAR_TRIES):
            odd, is_clear = self._checked_odd(rays, point, rng)
            if odd is not None:
                (clear if is_clear else repaired).append(odd)
            if len(clear) == count:
                return 2 * sum(clear) > count
        votes = repaired or [self._odd(rays, point, rng) for _ in range(CHECK_PLAIN_RAYS)]
        return 2 * sum(votes) > len(votes)

    @staticmethod
    def _shoot(rays, point, rng: random.Random, start: float):
        """Send a ray in a random direction."""
        for left in reversed(range(CHECK_RAY_TRIES)):
            direction = gp_Dir(*(rng.gauss(0, 1) for _ in range(3)))
            try:
                rays.Perform(gp_Lin(gp_Pnt(*point), direction), start, 1e7)
                break
            except Standard_NullObject:  # rare, and tied to this direction
                if not left:
                    raise

    @staticmethod
    def _crossings(hits, start: float) -> int:
        """How often a ray crosses the skin after the start. Two faces can share a crossing."""
        hits = sorted(hit for hit in hits if hit > start)
        return sum(b - a > 1e-7 for a, b in zip([start - 1.0, *hits], hits, strict=False))

    @classmethod
    def _odd(cls, rays, point, rng: random.Random) -> bool:
        # The kernel can miss a crossing at the very start of a ray, so start behind it.
        cls._shoot(rays, point, rng, -CHECK_RAY_START_MM)
        hits = [rays.WParameter(i + 1) for i in range(rays.NbPnt())]
        return cls._crossings(hits, 0.0) % 2 == 1

    @classmethod
    def _checked_odd(cls, rays, point, rng: random.Random) -> tuple[bool | None, bool]:
        """The same, or None for a ray that misses a face, and whether the ray had no error.

        Beside an edge of curved faces the kernel lets a face reach up to 0.05 mm too far, or misses
        one or both faces there. Most rays from a point close to such an edge can then count wrong.
        Hits past a face are left out. A whole line crosses a closed skin an even number of times,
        so an odd count shows a miss; two misses can stay hidden behind a hit that was left out.
        """
        cls._shoot(rays, point, rng, -1e7)
        found = range(1, rays.NbPnt() + 1)
        past = {i for i in found if _is_past_face(rays, i)}
        hits = [rays.WParameter(i) for i in found if i not in past]
        if cls._crossings(hits, -math.inf) % 2 == 1:
            return None, False
        return cls._crossings(hits, 0.0) % 2 == 1, not past


def _is_past_face(rays, i: int) -> bool:
    at = BRepBuilderAPI_MakeVertex(rays.Pnt(i)).Vertex()
    return BRepExtrema_DistShapeShape(at, rays.Face(i)).Value() > CHECK_PAST_FACE_MM


def _bounds_points(solids: list[Solid], rng: random.Random):
    """Points spread through each solid's bounds."""
    for solid in solids:
        box = solid.bounding_box()
        for _ in range(max(50, CHECK_VOLUME_POINTS // len(solids))):
            yield tuple(rng.uniform(a, b) for a, b in zip(box.min, box.max, strict=True))


def _face_points(solids: list[Solid], rng: random.Random):
    """Pairs of points just inside and just outside each face."""
    return _points_beside([f for s in solids for f in s.faces()], rng)


def _points_beside(faces: list[Face], rng: random.Random):
    wanted = max(CHECK_MIN_FACE_POINTS, CHECK_FACE_POINTS // max(1, len(faces)))
    for face in faces:
        u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
        surface, found = BRepAdaptor_Surface(face.wrapped), 0
        for _ in range(wanted * 5):
            u, v = rng.uniform(u0, u1), rng.uniform(v0, v1)
            if BRepClass_FaceClassifier(face.wrapped, gp_Pnt2d(u, v), 1e-7).State() != TopAbs_IN:
                continue
            at, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
            surface.D1(u, v, at, du, dv)
            normal = du.Crossed(dv)
            if normal.Magnitude() < 1e-12:
                continue
            normal.Normalize()
            for side in (-CHECK_OFFSET_MM, CHECK_OFFSET_MM):
                moved = at.Translated(normal.Multiplied(side))
                yield moved.X(), moved.Y(), moved.Z()
            found += 1
            if found == wanted:
                break


def _edge_points(solids: list[Solid], rng: random.Random):
    """Pairs of points just inside and just outside along each edge and near both its ends.

    A part can reach into another with a corner or a ridge only, where points on its faces rarely
    fall. Points that no other part can hold are left out.
    """
    boxes = [_outer_box(solid.faces()) for solid in solids]
    for i, solid in enumerate(solids):
        others = boxes[:i] + boxes[i + 1 :]
        for point in _beside_edges(solid, rng):
            if any(_boxes_meet((point, point), box) for box in others):
                yield point


def _beside_edges(solid: Solid, rng: random.Random):
    normals, found = {}, {}
    for face in solid.faces():
        surface = BRepAdaptor_Surface(face.wrapped)
        for edge in face.edges():
            if BRep_Tool.Degenerated_s(edge.wrapped):
                continue
            if edge not in found:
                curve = BRepAdaptor_Curve(edge.wrapped)
                first, last = curve.FirstParameter(), curve.LastParameter()
                near = min(0.01, 2 * CHECK_OFFSET_MM / max(edge.length, 1e-9))
                parts = [near, 1 - near, *(rng.random() for _ in range(CHECK_EDGE_POINTS))]
                at = [first + (last - first) * part for part in parts]
                found[edge] = [(t, _xyz(curve.Value(t)), _tangent(curve, t)) for t in at]
            on_face = BRepAdaptor_Curve2d(edge.wrapped, face.wrapped)
            for i, (t, _, _) in enumerate(found[edge]):
                uv, at, du, dv = on_face.Value(t), gp_Pnt(), gp_Vec(), gp_Vec()
                surface.D1(uv.X(), uv.Y(), at, du, dv)
                normal = du.Crossed(dv)
                if normal.Magnitude() < 1e-12:
                    continue
                normal.Normalize()
                if face.wrapped.Orientation() == TopAbs_REVERSED:
                    normal.Reverse()
                total = normals.setdefault((edge, i), gp_Vec())
                total.Add(normal)
    for (edge, i), normal in normals.items():
        if normal.Magnitude() < 0.1:  # the faces fold back on each other
            continue
        normal.Normalize()
        _, at, tangent = found[edge][i]
        across = normal.Crossed(tangent)
        for side in (-CHECK_OFFSET_MM, CHECK_OFFSET_MM):
            # A tool's face often runs through an edge, halfway between its faces. A point exactly
            # on that face is neither inside nor outside, so move it off by a random part.
            aside = CHECK_OFFSET_MM * rng.uniform(0.1, 0.4) * rng.choice((-1, 1))
            move = normal.Multiplied(side).Added(across.Multiplied(aside))
            yield tuple(a + b for a, b in zip(at, _xyz(move), strict=True))


def _tangent(curve, t: float) -> gp_Vec:
    at, along = gp_Pnt(), gp_Vec()
    curve.D1(t, at, along)
    return along.Normalized() if along.Magnitude() > 1e-12 else gp_Vec()


def _check_boolean(op: str, target: list[Solid], tools: list[Solid], result: list[Solid]) -> bool:
    """Compare points of the result with the inputs; return whether target and tools overlap.

    The kernel can return a valid solid of the wrong shape, for example from two equal rings.
    """
    if any(not s.is_valid for s in result):
        raise CadError("invalid_solid", "The kernel reports an invalid solid")
    rng = random.Random(CHECK_SEED)
    first, second, after = _Probe(target), _Probe(tools), _Probe(result)
    overlap, both, count, wrong = False, False, 0, []

    def agrees(point, rays: int) -> bool:
        nonlocal overlap, both
        a, b = (bool(p.holders(point, rng, rays)) for p in (first, second))
        both = a and b
        overlap = overlap or (both and rays == CHECK_CONFIRM_RAYS)
        expected = {"union": a or b, "cut": a and not b, "intersect": a and b}[op]
        # A count of two means overlapping solids that the kernel failed to join.
        return after.holders(point, rng, rays) == int(expected)

    inputs = [*target, *tools]
    # The result's own faces show stray or missing pieces that points on the inputs can miss.
    points = (
        _bounds_points(inputs, rng),
        _face_points(inputs, rng),
        _face_points(result, rng),
        _edge_points(inputs, rng),
    )
    for point in chain(*points):
        count += 1
        # One ray can graze an edge, so a difference counts only if a vote of fresh rays repeats it.
        if not agrees(point, 1) and not agrees(point, CHECK_CONFIRM_RAYS):
            wrong.append(point)
        elif not overlap and both and not agrees(point, CHECK_CONFIRM_RAYS):
            wrong.append(point)
    if wrong:
        where = ", ".join(f"{v:.3f}" for v in wrong[0])
        raise CadError(
            "boolean_mismatch",
            f"The {op} result disagrees with its inputs at {len(wrong)} of {count} "
            f"sample points, first at ({where}) mm",
        )
    return overlap


def _face_key(face):
    """Equal for a face that a step left alone. Rounding can only make a face look changed."""
    sums = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face.wrapped, sums)
    center = tuple(round(v, 5) + 0.0 for v in _xyz(sums.CentreOfMass()))
    corners = sorted(tuple(round(v, 6) + 0.0 for v in corner) for corner in face.vertices())
    return face.geom_type, round(sums.Mass(), 5), center, tuple(corners), len(face.edges())


def _is_clean(solids: list[Solid], checked: list[Solid] = (), faults: list | None = None) -> bool:
    """Whether no face crosses another. Faces shared with `checked` are compared only with new ones.

    `checked` must have passed this check as one set. Never add the tools of a Boolean to it: a
    union that failed to join its inputs has only old faces, which cross each other.
    What crosses is added to `faults`, as the kernel names it.
    """
    shape = Compound(solids).wrapped
    if checked:
        known = {_face_key(face) for solid in checked for face in solid.faces()}
        faces = [face for solid in solids for face in solid.faces()]
        is_new = [_face_key(face) not in known for face in faces]
        boxes = [_outer_box([face]) for face in faces]
        new_boxes = [box for box, new in zip(boxes, is_new, strict=True) if new]

        def near_new(box) -> bool:
            return any(_boxes_meet(box, other, NEAR_FACE_MM) for other in new_boxes)

        chosen = [
            f for f, box, new in zip(faces, boxes, is_new, strict=True) if new or near_new(box)
        ]
        if not chosen:
            return True
        shape = Compound(chosen).wrapped
    check = BOPAlgo_ArgumentAnalyzer()
    check.SetShape1(shape)
    check.ArgumentTypeMode = check.SelfInterMode = check.SmallEdgeMode = True
    check.SetRunParallel(True)
    check.Perform()
    if faults is not None:
        faults += check.GetCheckResult()
    return not check.HasFaulty()


class _Crossing(CadError):
    """A self_intersection with what the kernel named. `_located` turns that into places."""

    faults: Sequence = ()


def _place(pair) -> tuple[list, list, list] | None:
    """The boxes of two shapes that cross and the room both share. None if they give no place."""
    boxes = []
    for shape in pair:
        if shape.ShapeType() == TopAbs_VERTEX:  # It has no edge or face to measure.
            at = list(_xyz(BRep_Tool.Pnt_s(TopoDS.Vertex(shape))))
            boxes.append((at, at))
        else:
            boxes.append(exact_bounds(Shape.cast(shape)))
    low, high = np.max([b[0] for b in boxes], axis=0), np.min([b[1] for b in boxes], axis=0)
    # Shapes that only touch can miss each other by the accuracy of their edges.
    if not np.isfinite(boxes).all() or (low > high + RETRY_MM).any():
        return None
    return boxes, np.minimum(low, high).tolist(), np.maximum(low, high).tolist()


def _least_dimension(pair) -> int:
    """2 if both are faces, less with an edge or a corner, and -1 with a whole solid."""
    kinds = (TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE)
    return min(kinds.index(s.ShapeType()) if s.ShapeType() in kinds else -1 for s in pair)


def _located(error: CadError, step_id: str) -> CadError:
    """The error of a step, and where faces cross if that is what it says.

    The verdict stands already. Whatever fails here only leaves out a place, never the verdict.
    """
    crossings, message, end = [], error.message, time.monotonic() + PLACES_S
    with suppress(Exception):  # OCP raises many unrelated exception types.
        pairs = [list(fault.GetFaultyShapes1()) for fault in getattr(error, "faults", ())]
        pairs = [pair for pair in pairs if len(pair) == 2 and _least_dimension(pair) >= 0]
        pairs.sort(key=_least_dimension, reverse=True)
        for pair in pairs[:PLACES_TRIED]:
            if len(crossings) == MAX_CROSSINGS or time.monotonic() > end:
                break
            with suppress(Exception):
                if found := _place(pair):
                    boxes, low, high = found
                    if not crossings:
                        low, high = (", ".join(f"{v:.1f}" for v in at) for at in (low, high))
                        message += f" between ({low}) and ({high}) mm"
                    crossings.append(boxes)
    return CadError(error.code, message, step_id, crossings=crossings)


def _combine(op: str, target: list[Solid], tools: list[Solid], fuzzy: float = 0) -> list[Solid]:
    """One Boolean straight from the kernel, without changing the input shapes."""
    call = {"union": BRepAlgoAPI_Fuse, "cut": BRepAlgoAPI_Cut, "intersect": BRepAlgoAPI_Common}[
        op
    ]()
    arguments, others = List_TopoDS_Shape(), List_TopoDS_Shape()
    for solid in target:
        arguments.Append(solid.wrapped)
    for solid in tools:
        others.Append(solid.wrapped)
    call.SetArguments(arguments)
    call.SetTools(others)
    call.SetNonDestructive(True)
    call.SetRunParallel(True)
    if fuzzy:
        call.SetFuzzyValue(fuzzy)
    call.Build()
    if not call.IsDone():
        raise CadError("kernel_error", f"The kernel could not complete the {op}")
    plain = list(Compound([Shape.cast(call.Shape())]).solids())
    merged = [_merge_faces(s) for s in plain]
    # Merging can drop a vertex where two solids touch, which then reads as an intersection.
    result = merged if len(merged) < 2 or _is_clean(merged) else plain
    for solid in result:
        # A crease left a loose line of 0.4 mm inside a face, which bounds nothing.
        BRepTools.RemoveInternals_s(solid.wrapped, True)
    return result


def _checked(
    op: str,
    target: list[Solid],
    tools: list[Solid],
    step=None,
    notes: dict | None = None,
    again: bool = False,
) -> tuple[list[Solid], bool]:
    """A Boolean that passed the check, and whether the inputs overlap.

    On a wavy skin the kernel can miss where two faces cross, and so cut nothing. If the check
    refuses, a second try joins what is closer than RETRY_MM, and has to pass the same check.
    With `again` only that second try is made.
    """

    def attempt(fuzzy: float = 0):
        if op == "union":
            result = _combine(op, target, tools, fuzzy)
        elif op == "cut":
            result = [part for body in target for part in _combine(op, [body], tools, fuzzy)]
        else:
            pairs = [(body, tool) for body in target for tool in tools]
            result = [part for a, b in pairs for part in _combine(op, [a], [b], fuzzy)]
        return result, _check_boolean(op, target, tools, result)

    if again:
        found = attempt(RETRY_MM)
    else:
        try:
            return attempt()
        except CadError as error:
            if error.code not in ("boolean_mismatch", "kernel_error"):
                raise
            try:
                found = attempt(RETRY_MM)
            except CadError:
                raise error from None
    if notes is not None:
        notes.setdefault("retries", []).append({"step": step.id, "tolerance_mm": RETRY_MM})
    return found


def _union(solids: list[Solid], step=None, notes: dict | None = None) -> list[Solid]:
    if len(solids) == 1:
        return solids
    return _checked("union", solids[:1], solids[1:], step, notes)[0]


def _shared_point(target: list[Solid], tool: list[Solid], others: list[Solid]):
    """A confirmed point inside the target and this tool but no other tool, or None."""
    rng = random.Random(CHECK_SEED)
    body, own, rest = _Probe(target), _Probe(tool), _Probe(others)
    boxes = [_outer_box(solid.faces()) for solid in tool]

    def shared(point, rays: int) -> bool:
        return bool(
            own.holders(point, rng, rays)
            and body.holders(point, rng, rays)
            and not rest.holders(point, rng, rays)
        )

    faces = [face for solid in target for face in solid.faces()]
    faces = [f for f in faces if any(_boxes_meet(_outer_box([f]), box) for box in boxes)]
    points = (
        _points_beside(faces, rng),
        _face_points(tool, rng),
        _bounds_points(tool, rng),
    )
    for point in chain(*points):
        if shared(point, 1) and shared(point, CHECK_CONFIRM_RAYS):
            return point
    return None


def _removes_material(
    target: list[Solid], tool: list[Solid], others: list[Solid], result: list[Solid]
) -> bool:
    """Whether this tool of a cut took material away. Fail if the cut left some that it should have.

    A point that only this tool covers, and that the result lacks, proves it without a Boolean.
    """
    point = _shared_point(target, tool, others)
    if point:
        if _Probe(result).holders(point, random.Random(CHECK_SEED), CHECK_CONFIRM_RAYS):
            where = ", ".join(f"{v:.3f}" for v in point)
            raise CadError("boolean_mismatch", f"The cut left material at ({where}) mm")
        return True
    left, overlap = _checked("cut", target, tool)
    return overlap or _volume(target) - _volume(left) > MIN_VOLUME_MM3


def _boolean(step, bodies, notes: dict | None = None, again: bool = False) -> list[Solid]:
    target = bodies[step.target]
    if step.op == "union":
        tools = [s for name in step.tools for s in bodies[name]]
        return _checked("union", target[:1], [*target[1:], *tools], step, notes, again)[0]
    if step.op == "intersect":
        result = target
        for name in step.tools:
            result, _ = _checked("intersect", result, bodies[name], step, notes, again)
    else:
        tools = [s for name in step.tools for s in bodies[name]]
        result, _ = _checked("cut", target, tools, step, notes, again)
        for name in step.tools:
            others = [s for other in step.tools if other != name for s in bodies[other]]
            if not _removes_material(target, bodies[name], others, result):
                raise CadError("no_effect", f"Cut tool {name} does not touch {step.target}")
    if not result:
        raise CadError("empty_result", f"The {step.op} left no solid")
    return result


def _round_places(face) -> list:
    """Places on a grid inside the face, with the two main curvatures and the normal."""
    for finer in (1, 4, 16):  # a narrow face can lie between the lines of the first grid
        places = list(_grid_places(face, finer * ROUND_GRID))
        if places:
            break
    return places


def _grid_places(face, count: int):
    surface, trim = BRepAdaptor_Surface(face.wrapped), IntTools_FClass2d(face.wrapped, 1e-7)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
    shares = [(i + 0.5) / count for i in range(count)]
    for u, v in ((u0 + a * (u1 - u0), v0 + b * (v1 - v0)) for a in shares for b in shares):
        if trim.Perform(gp_Pnt2d(u, v)) != TopAbs_IN:
            continue
        local = BRepLProp_SLProps(surface, u, v, 2, 1e-9)
        if local.IsNormalDefined():
            bends = (math.inf, math.inf)
            if local.IsCurvatureDefined():
                bends = abs(local.MaxCurvature()), abs(local.MinCurvature())
            yield Vector(*_xyz(local.Value())), bends, Vector(*_xyz(local.Normal()))


def _slant(faces: list[Face], direction: Vector) -> float:
    """The largest angle between the direction and the normals of the faces, edges included."""
    normals = [normal for face in faces for _, _, normal in _round_places(face)]
    for face in faces:
        for edge in face.edges():
            normals += [face.normal_at(edge.position_at(i / 24)) for i in range(25)]
    return max(math.acos(min(1.0, abs(normal.dot(direction)))) for normal in normals)


def _round_miss(radius: float, place, pairs) -> float:
    """How far a place is from a true round, as a share of the radius.

    A ball of the radius rolls along both sides of the edge. One main curvature is then 1 / radius,
    and the centre of the ball is one radius away from both sides. The kernel only approximates
    some rounds, so their curvature is off by up to 5% although the shape is right; and at a sharp
    end the ball leaves the sides although the round is right. So one of the two has to hold.
    Each pair holds the two sides of one edge that the round runs along.
    """
    point, bends, normal = place
    miss = min(abs(bend * radius - 1) for bend in bends)
    if miss <= ROUND_TOLERANCE:
        return miss
    for sign in (1, -1):
        center = Vertex(*(point + normal * (sign * radius)))
        for sides in pairs:
            miss = min(miss, max(abs(center.distance_to(side) / radius - 1) for side in sides))
    return miss


def _round_edges(radius: float, body: Solid, edges: list) -> tuple[list[Solid], float | None]:
    """Round the edges and check each round. The second value is the sharpest radius in a corner.

    The kernel continues a round along every edge that joins smoothly, and may count the face of
    one such edge as made by its neighbour. So the whole run of edges is checked together.

    Where rounds meet, the kernel fills the corner with a patch. No limit tells a good patch from
    a crumpled one: between inner and outer corners nearly sharp patches are common.
    """
    builder = BRepFilletAPI_MakeFillet(body.wrapped)
    for edge in edges:
        builder.Add(radius, edge.wrapped)
    edges = _bending(body, builder, edges)
    builder.Build()
    if not builder.IsDone():
        return list(body.fillet(radius, edges).solids()), None  # raises with the kernel's reason

    def made_by(part):
        return [Face(f) for f in builder.Generated(part.wrapped) if f.ShapeType() == TopAbs_FACE]

    borders = [(face, face.edges()) for face in body.faces()]
    for index in range(1, builder.NbContours() + 1):
        run = [Edge(builder.Edge(index, i + 1)) for i in range(builder.NbEdges(index))]
        pairs = [[f for f, own in borders if any(e.is_same(edge) for e in own)] for edge in run]
        places = [p for edge in run for face in made_by(edge) for p in _round_places(face)]
        if not places:
            raise CadError("wrong_round", "A round has no place where it can be measured")
        for place in places:
            miss = _round_miss(radius, place, pairs)
            if miss > ROUND_TOLERANCE:
                at = ", ".join(f"{v:.2f}" for v in place[0])
                raise CadError(
                    "wrong_round", f"The round is off by {miss:.0%} of its radius at ({at}) mm"
                )
    corners = [
        1 / max(bends)
        for vertex in body.vertices()
        for face in made_by(vertex)
        for _, bends, _ in _round_places(face)
        if 0 < max(bends) < math.inf
    ]
    return list(Shape.cast(builder.Shape()).solids()), min(corners, default=None)


def _bend_along(body: Solid, edge: Edge) -> float:
    """The largest angle, in degrees, between the two sides of an edge.

    A seam has the same face on both sides, so each side is read on its own curve in the face.
    """
    sides = []
    for face in body.faces():
        flip = -1 if face.wrapped.Orientation() == TopAbs_REVERSED else 1
        surface, walk = (
            BRepAdaptor_Surface(face.wrapped),
            TopExp_Explorer(face.wrapped, TopAbs_EDGE),
        )
        while walk.More():
            if walk.Current().IsSame(edge.wrapped):
                curve = BRepAdaptor_Curve2d(TopoDS.Edge(walk.Current()), face.wrapped)
                first, last = curve.FirstParameter(), curve.LastParameter()
                normals = []
                for share in ALONG_SHARES:
                    spot = curve.Value(first + share * (last - first))
                    local = BRepLProp_SLProps(surface, spot.X(), spot.Y(), 1, 1e-9)
                    if local.IsNormalDefined():
                        normals.append(Vector(*_xyz(local.Normal())) * flip)
                sides.append(normals)
            walk.Next()
    if len(sides) != 2 or not sides[0] or len(sides[0]) != len(sides[1]):
        return 180.0
    return max(one.get_angle(other) for one, other in zip(*sides, strict=True))


def _bending(body: Solid, builder, edges: list[Edge]) -> list[Edge]:
    """The edges without those that are smooth already. Fail where the kernel would skip a bend.

    It leaves out an edge that bends by less than 0.1 rad, without an error.
    """
    bending = []
    for edge in edges:
        if builder.Contour(edge.wrapped):
            bending.append(edge)
            continue
        bend = _bend_along(body, edge)
        if bend <= SMOOTH_DEG:
            continue
        at = ", ".join(f"{v:.2f}" for v in edge.position_at(0.5))
        if bend > SLIGHT_DEG:
            raise ValueError(f"The kernel cannot round or chamfer the edge at ({at}) mm")
        raise CadError(
            "edge_selection",
            f"The edge at ({at}) mm, {edge.length:.1f} mm long, bends by only {bend:.1f} degrees. "
            f"The kernel cannot round or chamfer less than about {SLIGHT_DEG}. It is a soft line "
            "in the skin, not a hole or a fault. Leave it out of this step, or draw the outline "
            "with a corner of a large radius there to make it smooth",
        )
    if not bending:
        raise CadError("edge_selection", "All chosen edges are smooth already")
    return bending


def _note_rounds(notes: dict, step, radius: float, sharpest: float | None):
    if sharpest is not None:
        note = {"step": step.id, "radius_mm": radius, "sharpest_corner_mm": sharpest}
        notes["rounds"].append(note)


def _runs_along(edge: Edge, skin: Shape) -> bool:
    """Whether the edge lies on these faces all along."""
    return all(Vertex(*edge.position_at(s)).distance_to(skin) <= ALONG_MM for s in ALONG_SHARES)


def _skin(solids) -> Compound:
    """Only the faces: a point inside a solid has no distance to it."""
    return Compound([face for solid in solids for face in solid.faces()])


def _first_wall(rays, start: Vector, inward: Vector) -> tuple[float, float] | None:
    """Where a ray enters the part for the first time, and where it leaves it again."""
    rays.Perform(gp_Lin(gp_Pnt(*start), gp_Dir(*inward)), -1e7, 1e7)
    hits = sorted(rays.WParameter(i + 1) for i in range(rays.NbPnt()))
    if not hits:
        return None
    return hits[0], next((h for h in hits if h - hits[0] > ALONG_MM), hits[0])


def _islands(step, rim: Wire, skin) -> list[Face]:
    """The outlines of the islands, checked for room between all borders down at the floor.

    skin gives the height of the skin over a place of the outline's plane.
    """
    islands = [profile_face(island) for island in step.islands]
    outline = Face(rim)
    borders = [rim, *(island.outer_wire() for island in islands)]
    closer = 2 * math.tan(max(0.0, math.pi / 2 - step.wall_angle_rad))
    # A round reaches r * tan(half the turn) along the floor.
    rounds = 2 * (step.foot_radius or 0.0) * math.tan(step.wall_angle_rad / 2)
    for index, island in enumerate(islands):
        ring = borders[index + 1]
        around = [ring.position_at(i / ISLAND_SPOTS) for i in range(ISLAND_SPOTS)]
        around += [vertex.center() for vertex in ring.vertices()]
        if not all(outline.is_inside(at) for at in around) or any(
            other.is_inside(at) for other in islands if other is not island for at in around
        ):
            raise CadError(
                "invalid_recess",
                f"Island {index} must lie inside the outline and outside the other islands",
            )
        needs = [closer * (skin(at) + step.depth) + rounds + ISLAND_FLOOR_MM for at in around]
        for number, border in enumerate(borders):
            if number == index + 1:
                continue
            room = [(border.distance_to(at), need) for at, need in zip(around, needs, strict=True)]
            (apart, need), at = min(
                zip(room, around, strict=True), key=lambda found: found[0][0] - found[0][1]
            )
            if apart < need - 1e-6:
                name = f"island {number - 1}" if number else "the outline"
                raise CadError(
                    "invalid_recess",
                    f"Island {index} is {apart:.2f} mm from {name} at ({at.X:.2f}, {at.Y:.2f}) of "
                    f"its plane. With these walls and rounds it needs {need:.2f} mm there",
                )
    return islands


def _recess_tool(step, body: Solid, notes: dict) -> tuple[Solid, list[Face], Vector]:
    """The outline as a solid that starts outside the skin and ends inside the part's floor."""
    plane = Plane(location(step.placement))
    inward, outline = plane.z_dir, profile_face(step.profile)
    box = outline.bounding_box()
    shares = [(i + 0.5) / RECESS_GRID for i in range(RECESS_GRID)]
    spots = [
        Vector(box.min.X + a * box.size.X, box.min.Y + b * box.size.Y, 0)
        for a in shares
        for b in shares
    ]
    spots = [spot for spot in spots if outline.is_inside(spot)]
    rim = outline.outer_wire()
    # A ray in a wall that is already there would be read as the thickness, so stay just inside.
    for index in range(8 * RECESS_GRID):
        share = (index + 0.5) / (8 * RECESS_GRID)
        at, along = rim.position_at(share), rim.tangent_at(share)
        beside = Vector(along.Y, -along.X) * DEPTH_BESIDE_MM
        spots += [spot for spot in (at + beside, at - beside) if outline.is_inside(spot)]
    rays = IntCurvesFace_ShapeIntersector()
    rays.Load(body.wrapped, 1e-7)
    walls = [_first_wall(rays, plane.from_local_coords(spot), inward) for spot in spots]
    if None in walls:
        raise CadError("invalid_recess", "The outline reaches past the edge of the part")
    near, far = [w[0] for w in walls], [w[1] for w in walls]
    thinnest = min(b - a for a, b in walls)
    if thinnest <= step.depth:
        raise CadError(
            "invalid_recess",
            f"The recess is {step.depth:g} mm deep, but the part only {thinnest:.2f} mm there",
        )
    if max(near) >= min(far):
        raise CadError("invalid_recess", "The skin falls off too far inside the outline")
    # Rays can miss the highest and lowest place of the skin, so leave some room at both ends.
    room = RECESS_CLEAR_MM + 0.1 * (max(near) - min(near))
    start = min(near) - room
    end = max(near) + step.depth + min(room, (min(far) - max(near)) / 2)
    lean = math.pi / 2 - step.wall_angle_rad
    if lean > 1e-9:
        # The outline has its size at the placement's plane, so it is wider where the tool starts.
        try:
            outline = Face(rim.offset_2d(-start * math.tan(lean), kind=Kind.INTERSECTION))
        except (RuntimeError, ValueError, StdFail_NotDone) as error:
            raise CadError(
                "invalid_recess",
                f"Leaning walls change the outline by {abs(start * math.tan(lean)):.2f} mm between "
                "the placement's plane and the skin, which the kernel cannot do here. Put the "
                "plane at the skin, draw an ellipse as a closed_spline, or use upright walls",
            ) from error

    def reaching(face: Face, lean: float) -> Solid:
        base = plane.from_local_coords(face).moved(Location(inward * start))
        if abs(lean) > 1e-9:
            return Solid.extrude_taper(base, inward * (end - start), math.degrees(lean))
        return Solid.extrude(base, inward * (end - start))

    try:
        tool = reaching(outline, lean)
    except RuntimeError as error:
        raise CadError("invalid_recess", "The leaning walls meet above the floor") from error
    if step.islands:
        islands = _islands(
            step,
            rim,
            lambda at: _first_wall(rays, plane.from_local_coords(at), inward)[0],
        )
        try:
            if lean > 1e-9:
                inset = start * math.tan(lean)
                islands = [
                    Face(island.outer_wire().offset_2d(inset, kind=Kind.INTERSECTION))
                    for island in islands
                ]
            kept = [reaching(island, -lean) for island in islands]
        except (RuntimeError, ValueError, StdFail_NotDone) as error:
            raise CadError(
                "invalid_recess",
                "The leaning walls of an island meet above the skin, or the kernel cannot build "
                "them. Make the island wider, draw an ellipse as a closed_spline, or use upright "
                "walls",
            ) from error
        (tool,), _ = _checked("cut", [tool], kept, step, notes)
    caps = [Plane(plane.origin + inward * at, z_dir=inward) for at in (start, end)]
    sides = [
        face
        for face in tool.faces()
        if not any(
            all(abs(cap.to_local_coords(v.center()).Z) < 1e-6 for v in face.vertices())
            for cap in caps
        )
    ]
    return tool, sides, inward


def _check_depth(
    plane: Plane, body: Solid, tool: Solid, depth: float, result: Solid, name: str = "recess"
):
    """Measure along straight lines what a step took away, inside its walls and around them.

    A negative depth is the height of material that was added.

    A volume cannot show this on a vehicle body: its error, some millionths of the whole, is more
    than a wrong recess would change.
    """
    rays = []
    for solid in (body, tool, result):
        rays.append(IntCurvesFace_ShapeIntersector())
        rays[-1].Load(solid.wrapped, 1e-7)
    local = tool.moved(plane.location.inverse())
    low, size = local.bounding_box().min, local.bounding_box().size
    rng = random.Random(CHECK_SEED)
    spots = [
        Vector(low.X + rng.uniform(-0.1, 1.1) * size.X, low.Y + rng.uniform(-0.1, 1.1) * size.Y)
        for _ in range(DEPTH_SPOTS)
    ]
    rim = [edge for edge in local.edges() if abs(edge.center().Z - low.Z) < 1e-6]
    for edge in rim:
        for index in range(max(3, DEPTH_SPOTS // 4 // len(rim))):
            share = (index + 0.5) / max(3, DEPTH_SPOTS // 4 // len(rim))
            at, along = edge.position_at(share), edge.tangent_at(share)
            beside = Vector(along.Y, -along.X) * DEPTH_BESIDE_MM
            spots += [Vector(at.X, at.Y) + beside, Vector(at.X, at.Y) - beside]
    for spot in spots:
        at = plane.from_local_coords(spot)
        before, cutter, after = (_first_wall(ray, at, plane.z_dir) for ray in rays)
        expected = before
        if before and cutter and cutter[0] < before[0] < cutter[1]:
            wall = min(before[0] + depth, cutter[1]) if depth > 0 else cutter[0]
            expected = wall, before[1]
        if (after is None) != (expected is None) or (
            after and max(abs(a - b) for a, b in zip(after, expected, strict=True)) > DEPTH_ERROR_MM
        ):
            place = f"({spot.X:.2f}, {spot.Y:.2f}) of its plane"
            if before and not after:
                code = "invalid_bead" if name == "bead" else "invalid_recess"
                raise CadError(code, f"The {name} goes through the part at {place}")
            deep = after[0] - before[0] if before else 0.0
            wanted = expected[0] - before[0] if before else 0.0
            if after and expected and abs(after[0] - expected[0]) <= DEPTH_ERROR_MM:
                raise CadError(
                    "boolean_mismatch",
                    f"The {name} moved the far side of the part at {place} by "
                    f"{after[1] - expected[1]:.3f} mm",
                )
            raise CadError(
                "boolean_mismatch",
                f"The {name} is {deep:.3f} mm deep at {place}; expected {wanted:.3f} mm",
            )


def _closed_lines(edges: list[Edge], count: int = 1) -> bool:
    """Whether the edges form exactly this many closed lines."""
    wires = Wire.combine(edges, ALONG_MM) if edges else []
    return len(wires) == count and all(wire.is_closed for wire in wires)


def _open_floor(solid: Solid, walls: Shape, floor: Shape, inward: Vector) -> tuple[list, list]:
    """The faces of the floor that are seen from outside, and their edges with no wall or floor."""
    rays, faces = IntCurvesFace_ShapeIntersector(), []
    rays.Load(solid.wrapped, 1e-7)

    def seen(place) -> bool:
        wall = _first_wall(rays, Vector(*place), inward)
        return wall is not None and abs(wall[0]) <= DEPTH_ERROR_MM

    for face in solid.faces():
        if all(_runs_along(edge, floor) for edge in face.edges()) and any(
            seen(at) for at, _, _ in _round_places(face)
        ):
            faces.append(face)
    edges = [edge for face in faces for edge in face.edges()]
    alone = [edge for edge in edges if sum(edge.is_same(other) for other in edges) == 1]
    return faces, [edge for edge in alone if not _runs_along(edge, walls)]


def _is_walled(solid: Solid, foot: list[Edge], sides: list[Face], inward: Vector) -> bool:
    """Whether material stands beside the floor all along. At the edge of a part it would not."""
    probe, rng = _Probe([solid]), random.Random(CHECK_SEED)
    for edge in foot:
        for share in ALONG_SHARES:
            at = Vertex(*edge.position_at(share))
            side = min(sides, key=at.distance_to)
            beside = Vector(*at) + (side.normal_at(Vector(*at)) - inward) * CHECK_OFFSET_MM
            if not probe.holders(beside, rng, CHECK_CONFIRM_RAYS):
                return False
    return True


def _keeps_walls(solid: Solid, walls: Shape, sides: list[Face]) -> bool:
    """Whether every wall still has a straight strip between the rounds of its rim and foot."""
    strips = [
        edge
        for face in solid.faces()
        if all(_runs_along(edge, walls) for edge in face.edges())
        for edge in face.edges()
    ]
    middles = [Vertex(*edge.position_at(0.5)) for edge in strips]
    return all(any(m.distance_to(side) <= ALONG_MM for m in middles) for side in sides)


def _recess(step, solids: list[Solid], notes: dict) -> list[Solid]:
    """Cut away what lies between the skin and a copy of it that is moved straight in.

    A floor set in square to the skin would fold over itself below a crease; a moved copy cannot.
    """
    if len(solids) != 1:
        raise CadError("invalid_target", "A recess needs a target with exactly one solid")
    body = solids[0]
    tool, sides, inward = _recess_tool(step, body, notes)
    moved = body.moved(Location(inward * step.depth))
    cutter, _ = _checked("cut", [tool], [moved], step, notes)
    result, _ = _checked("cut", [body], cutter, step, notes)
    if len(cutter) != 1 or len(result) != 1:
        raise CadError("invalid_recess", "The recess would cut the part into pieces")
    _check_depth(Plane(location(step.placement)), body, tool, step.depth, result[0])
    walls, skin, floor = Compound(sides), _skin([body]), _skin([moved])
    borders = 1 + len(step.islands)

    def lines(solid, other):
        return [e for e in solid.edges() if _runs_along(e, walls) and _runs_along(e, other)]

    foot = lines(result[0], floor)
    if not (
        _closed_lines(lines(result[0], skin), borders)
        and _closed_lines(foot, borders)
        and _is_walled(result[0], foot, sides, inward)
    ):
        raise CadError(
            "invalid_recess",
            "The recess has no closed rim and floor in the skin. Its outline may touch the edge of "
            "the part or a wall that is already there",
        )
    ground, gaps = _open_floor(result[0], walls, floor, inward)
    if gaps:
        at = ", ".join(f"{v:.2f}" for v in gaps[0].position_at(0.5))
        raise CadError("invalid_recess", f"The floor opens into a hole of the part at ({at}) mm")
    slant = _slant(ground, inward)
    notes["recesses"].append(
        {
            "step": step.id,
            "depth_mm": step.depth,
            "steepest_slant_rad": slant,
            "square_depth_mm": step.depth * math.cos(slant),
        }
    )
    rounds = [
        (name, radius, other)
        for name, radius, other in (
            ("rim", step.rim_radius, skin),
            ("foot", step.foot_radius, floor),
        )
        if radius is not None
    ]

    def rounded(order) -> tuple[Solid, list]:
        solid, corners = result[0], []
        for name, radius, other in order:
            try:
                (solid,), sharpest = _round_edges(radius, solid, lines(solid, other))
            except CadError:
                raise
            except Exception as error:
                raise CadError(
                    "invalid_recess",
                    f"The {name} radius of {radius:g} mm does not fit the recess. If the outline "
                    "crosses a line where the skin bends, first round that line with a fillet of "
                    f"at least {2 * radius:g} mm. Corners of the outline need a radius of more "
                    f"than {radius:g} mm"
                    + (". Or leave more room around the islands" if step.islands else ""),
                ) from error
            corners.append((radius, sharpest))
            if not _keeps_walls(solid, walls, sides):
                # Beside a skin that slants, a round reaches further down the wall.
                need = sum(r for _, r, _ in rounds) * math.tan(math.pi / 4 + slant / 2)
                way_out = (
                    f"Where the skin slants most, by {math.degrees(slant):.1f} degrees, the rounds "
                    f"need a depth of more than {need:.1f} mm"
                    if step.depth <= need
                    else "The depth is enough. Give the corners of the outline a radius of more "
                    f"than {max(r for _, r, _ in rounds):g} mm"
                )
                raise CadError(
                    "invalid_recess",
                    f"The {name} radius leaves nothing of a wall. {way_out}",
                )
        return solid, corners

    # Across a sharp line of the skin the kernel can often do only one of the two orders.
    try:
        solid, corners = rounded(rounds)
    except CadError:
        if len(rounds) < 2:
            raise
        try:
            solid, corners = rounded(rounds[::-1])
        except CadError:
            solid = None
        if solid is None:
            raise
    for radius, sharpest in corners:
        _note_rounds(notes, step, radius, sharpest)
    return [solid]


class _Centre:
    """The middle line of a bead, with points beside it."""

    def __init__(self, line, code: str = "invalid_bead"):
        self.edges = _segment_edges(line)
        self.length = sum(edge.length for edge in self.edges)
        for index, (one, other) in enumerate(zip(self.edges, self.edges[1:], strict=False)):
            if one.tangent_at(1).dot(other.tangent_at(0)) < math.cos(1e-4):
                raise CadError(
                    code,
                    f"The line has a corner after segment {index}. Put an arc there that leaves "
                    "both segments without a corner",
                )

    def check_width(self, width: float):
        spots = [e.position_at(s) for e in self.edges for s in np.linspace(0, 1, 200)]
        spots = np.array([(p.X, p.Y) for p in spots])
        along = np.concatenate(([0], np.cumsum(np.linalg.norm(np.diff(spots, axis=0), axis=1))))
        apart = np.linalg.norm(spots[:, None] - spots[None], axis=2)
        # On a bend of radius width / 2, points half a turn apart are exactly one width apart.
        near = apart[np.abs(along[:, None] - along[None]) >= math.pi / 2 * width]
        if near.size and near.min() < width:
            raise CadError(
                "invalid_bead",
                f"The line comes within {near.min():.2f} mm of itself, less than the width of "
                f"{width:g} mm. Make the width smaller or the bend wider",
            )
        for edge in self.edges:
            curve = BRepAdaptor_Curve(edge.wrapped)
            for at in np.linspace(curve.FirstParameter(), curve.LastParameter(), 200):
                point, first, second = gp_Pnt(), gp_Vec(), gp_Vec()
                curve.D2(float(at), point, first, second)
                bend = first.Crossed(second).Magnitude() / first.Magnitude() ** 3
                if bend * width / 2 > 0.98:
                    raise CadError(
                        "invalid_bead",
                        f"The line bends with a radius of {1 / bend:.2f} mm; a width of "
                        f"{width:g} mm needs more than {width / 2 / 0.98:.2f} mm",
                    )

    def area(self, width: float) -> float:
        return self.length * width + math.pi / 4 * width * width

    def outline(self, width: float) -> list:
        """The sides and round ends, in order, each as a function of a share from 0 to 1."""
        half = width / 2

        def side(edge, way):
            def at(share):
                share = share if way > 0 else 1 - share
                forward = edge.tangent_at(share)
                return edge.position_at(share) + Vector(forward.Y, -forward.X) * half * way

            return at

        def end(point, forward):
            right = Vector(forward.Y, -forward.X)

            def at(share):
                turn = math.pi * share
                return point + (right * math.cos(turn) + forward * math.sin(turn)) * half

            return at

        first, last = self.edges[0], self.edges[-1]
        return [
            *(side(edge, 1) for edge in self.edges),
            end(last.position_at(1), last.tangent_at(1)),
            *(side(edge, -1) for edge in reversed(self.edges)),
            end(first.position_at(0), first.tangent_at(0) * -1),
        ]


def _bead_skin(body: Solid, plane: Plane, spots: list[Vector]) -> tuple[Face, float]:
    """The one smooth face below all these places, and the part's smallest thickness there."""
    rays = IntCurvesFace_ShapeIntersector()
    rays.Load(body.wrapped, 1e-7)
    skin, thinnest = None, math.inf
    for spot in spots:
        wall = _first_wall(rays, plane.from_local_coords(spot), plane.z_dir)
        if wall is None:
            raise CadError(
                "invalid_bead",
                f"At ({spot.X:.2f}, {spot.Y:.2f}) of the line's plane the bead reaches past the "
                "edge of the part. Make the line shorter or the width smaller",
            )
        thinnest = min(thinnest, wall[1] - wall[0])
        hits = range(1, rays.NbPnt() + 1)
        first = min(hits, key=rays.WParameter)
        face = Face(rays.Face(first))
        if skin is not None and not face.is_same(skin):
            raise CadError(
                "invalid_bead",
                f"At ({spot.X:.2f}, {spot.Y:.2f}) of the line's plane the bead crosses an edge of "
                "the skin. Move it, or give a crease a radius with `corner` in the loft",
            )
        skin = face
    return skin, thinnest


def _bead_cap(skin: Face, plane: Plane, outline: list, shift: float) -> tuple[Face, list[Edge]]:
    """The skin moved straight in by shift and trimmed to the outline, and its edges in order."""
    moved = skin.moved(Location(plane.z_dir * shift))
    rays, inward = IntCurvesFace_ShapeIntersector(), plane.z_dir
    rays.Load(moved.wrapped, 1e-9)

    def drop(spot: Vector) -> Vector:
        wall = _first_wall(rays, plane.from_local_coords(spot), inward)
        if wall is None:
            raise CadError("invalid_bead", "The bead reaches past the edge of the skin")
        return plane.from_local_coords(spot) + inward * wall[0]

    # Neighbouring edges must start and end at the very same points.
    corners = [drop(at(0)) for at in outline]
    edges = []
    for index, at in enumerate(outline):
        for count in BEAD_POINTS:
            shares = [i / (count - 1) for i in range(count)]
            points = [corners[index], *(drop(at(s)) for s in shares[1:-1])]
            points.append(corners[(index + 1) % len(corners)])
            edge = Edge.make_spline(points, parameters=shares)
            curve = BRepAdaptor_Curve(edge.wrapped)
            middles = [(i + 0.5) / (count - 1) for i in range(count - 1)]
            worst = max((Vector(*_xyz(curve.Value(s))) - drop(at(s))).length for s in middles)
            if worst <= BEAD_DEVIATION_MM:
                break
        if worst > BEAD_LARGEST_DEVIATION_MM:
            raise CadError("too_complex", f"An edge of the bead is off the skin by {worst:.4f} mm")
        edges.append(edge)
    builder, joined = BRepBuilderAPI_MakeWire(), []
    for edge in edges:
        builder.Add(edge.wrapped)
        joined.append(Edge(builder.Edge()))
    face = BRepBuilderAPI_MakeFace(BRep_Tool.Surface_s(moved.wrapped), builder.Wire(), True)
    fix = ShapeFix_Face(face.Face())
    fix.Perform()
    fix.FixOrientation()
    return Face(fix.Face()), joined


def _bead_tool(near: tuple, top: tuple) -> tuple[Solid, list[Face]]:
    """A closed solid from two caps and the straight walls between their edges."""
    walls = []
    for one, other in zip(near[1], top[1], strict=True):
        walls.append(Face(BRepFill.Face_s(one.wrapped, other.wrapped)))
    sewing = BRepBuilderAPI_Sewing(ALONG_MM)
    for face in (near[0], top[0], *walls):
        sewing.Add(face.wrapped)
    sewing.Perform()
    shells = Shape.cast(sewing.SewedShape()).shells()
    if sewing.NbFreeEdges() or len(shells) != 1:
        raise CadError("invalid_bead", "The walls of the bead do not close")
    solid = BRepBuilderAPI_MakeSolid(shells[0].wrapped).Solid()
    BRepLib.OrientClosedSolid_s(solid)
    return Solid(solid), walls


def _bead(step, solids: list[Solid], notes: dict) -> list[Solid]:
    """Add or take away what lies between the skin and a copy of it, moved straight out or in.

    The tool ends in two copies of the skin, one on each side of it, so its walls follow the skin
    and no face of the tool lies in the skin.
    """
    if len(solids) != 1:
        raise CadError("invalid_target", "A bead needs a target with exactly one solid")
    body, plane = solids[0], Plane(location(step.placement))
    lean = 1 / math.tan(step.wall_angle_rad) if step.wall_angle_rad < math.pi / 2 - 1e-9 else 0.0
    top_width = step.width - 2 * lean * step.height
    if top_width < BEAD_MIN_TOP_MM:
        raise CadError(
            "invalid_bead",
            f"The leaning walls meet below the top. With this wall angle, {step.height:g} mm of "
            f"height needs a width of more than {2 * lean * step.height + BEAD_MIN_TOP_MM:.2f} mm, "
            f"or this width a height of less than "
            f"{(step.width - BEAD_MIN_TOP_MM) / 2 / lean if lean else 0:.2f} mm",
        )
    centre = _Centre(step.line)
    reach = min(BEAD_REACH_MM, step.height / 2)
    centre.check_width(step.width + 2 * lean * reach)

    def spots(width):
        return [at(i / 24) for at in centre.outline(width) for i in range(24)]

    inside = [edge.position_at(i / 24) for edge in centre.edges for i in range(25)]
    skin, thinnest = _bead_skin(body, plane, [*inside, *spots(step.width + 2 * lean * reach)])
    if step.direction == "in" and thinnest <= step.height:
        raise CadError(
            "invalid_bead",
            f"The bead is {step.height:g} mm deep, but the part only {thinnest:.2f} mm there. "
            "Make the height smaller",
        )
    reach = min(reach, thinnest / 2)
    way = 1 if step.direction == "in" else -1
    near = _bead_cap(skin, plane, centre.outline(step.width + 2 * lean * reach), -way * reach)
    top = _bead_cap(skin, plane, centre.outline(top_width), way * step.height)
    tool, walls = _bead_tool(near, top)
    if not tool.is_valid:
        raise CadError("invalid_bead", "The bead's own shape is not valid")
    # The tool is small, so its volume is exact enough to show a wall in the wrong place.
    wide, tall = step.width + 2 * lean * reach, step.height + reach
    middle = centre.area((wide + top_width) / 2)
    expected = tall / 6 * (centre.area(wide) + 4 * middle + centre.area(top_width))
    if abs(_volume([tool]) / expected - 1) > BEAD_VOLUME_RELATIVE:
        raise CadError(
            "boolean_mismatch",
            f"The bead's own shape has {_volume([tool]):.3f} mm3; expected {expected:.3f} mm3",
        )
    kind = "cut" if way > 0 else "union"
    result, _ = _checked(kind, [body], [tool], step, notes)
    if len(result) != 1:
        raise CadError("invalid_bead", "The bead would cut the part into pieces")
    _check_depth(plane, body, tool, way * step.height, result[0], "bead")
    sides, ground = Compound(walls), _skin([body])

    def lines(solid, other):
        return [e for e in solid.edges() if _runs_along(e, sides) and _runs_along(e, other)]

    if not (_closed_lines(lines(result[0], ground)) and _closed_lines(lines(result[0], top[0]))):
        raise CadError("invalid_bead", "The bead has no closed line at the skin and at its top")
    slant = _slant([top[0]], plane.z_dir)
    notes["beads"].append(
        {
            "step": step.id,
            "direction": step.direction,
            "height_mm": step.height,
            "top_width_mm": top_width,
            "steepest_slant_rad": slant,
        }
    )
    # A round takes radius * tan(angle / 2) of the wall, and as much of the top or the skin.
    share = math.tan(min(step.wall_angle_rad + slant, 0.9 * math.pi) / 2)
    wall = step.height / math.sin(step.wall_angle_rad)
    advice = (
        f"On this skin both radii together should stay below {wall / share:.2f} mm, "
        f"and top_radius below {top_width / 2 / share:.2f} mm"
    )
    for name, radius, other in (
        ("top_radius", step.top_radius, top[0]),
        ("skin_radius", step.skin_radius, ground),
    ):
        if radius is None:
            continue
        try:
            result, sharpest = _round_edges(radius, result[0], lines(result[0], other))
        except CadError as error:
            raise CadError(error.code, f"{error.message}. {advice}") from error
        except Exception as error:
            raise CadError(
                "invalid_bead", f"A {name} of {radius:g} mm does not fit the bead. {advice}"
            ) from error
        _note_rounds(notes, step, radius, sharpest)
        if not _keeps_walls(result[0], sides, walls):
            raise CadError("invalid_bead", f"The {name} leaves nothing of a wall. {advice}")
    return result


def _treat_edges(step, bodies, notes: dict) -> list[Solid]:
    solids = bodies[step.target]
    if len(solids) != 1:
        raise CadError("invalid_target", f"A {step.op} needs a target with exactly one solid")
    rule, chosen, slack = step.edges, [], 1e-4
    kinds = {"line": GeomType.LINE, "circle": GeomType.CIRCLE}
    for edge in solids[0].edges():
        if rule.curve != "any" and edge.geom_type != kinds[rule.curve]:
            continue
        box = edge.bounding_box()
        low, high = tuple(box.min), tuple(box.max)
        if all(a - slack <= v for a, v in zip(rule.minimum_mm, low, strict=True)) and all(
            v <= b + slack for b, v in zip(rule.maximum_mm, high, strict=True)
        ):
            chosen.append(edge)
    for name in rule.on or ():
        skin = _skin(bodies[name])
        chosen = [edge for edge in chosen if _runs_along(edge, skin)]
    if len(chosen) != rule.expected_count:
        raise CadError(
            "edge_selection", f"Selected {len(chosen)} edges; expected {rule.expected_count}"
        )
    body = solids[0]
    if step.op == "fillet":
        result, sharpest = _round_edges(step.size, body, chosen)
        _note_rounds(notes, step, step.size, sharpest)
        return result
    builder = BRepFilletAPI_MakeChamfer(body.wrapped)
    for edge in chosen:
        builder.Add(step.size, edge.wrapped)
    chosen = _bending(body, builder, chosen)
    return list(body.chamfer(step.size, None, chosen).solids())


class _Crease:
    """The section of a crease line at any share of its length.

    Heights are measured along the placement's +Z, so a larger one lies deeper in the part.
    """

    def __init__(self, step, body: Solid):
        self.step, self.plane = step, Plane(location(step.placement))
        centre = _Centre(step.line, "invalid_crease")
        self.edges, self.length = centre.edges, centre.length
        self.ends = np.cumsum([edge.length for edge in self.edges]) / self.length
        self.way = 1 if step.side == "right" else -1
        self.width = step.steep_width + step.run_out_width
        _, self.tip, self.follows = CREASE_TRIES[0]
        self.rays = IntCurvesFace_ShapeIntersector()
        self.rays.Load(body.wrapped, 1e-7)

    def size(self, share: float) -> float:
        """What is left of the depth and widths there, from almost 0 at an end to 1."""
        near = min(share, 1 - share) * self.length / self.step.fade_length
        return self.tip + (1 - self.tip) * math.sin(math.pi / 2 * min(1.0, near))

    def spot(self, share: float, across: float) -> Vector:
        index = min(int(np.searchsorted(self.ends, share)), len(self.edges) - 1)
        first = self.ends[index - 1] if index else 0.0
        at = min(1.0, max(0.0, (share - first) / (self.ends[index] - first)))
        edge = self.edges[index]
        forward = edge.tangent_at(at)
        # Seen along +Z, the right of a way along +X is +Y.
        return edge.position_at(at) + Vector(-forward.Y, forward.X) * self.way * across

    def wall(self, share: float, across: float) -> tuple[float, float]:
        spot = self.spot(share, across)
        wall = _first_wall(self.rays, self.plane.from_local_coords(spot), self.plane.z_dir)
        if wall is None:
            raise CadError(
                "invalid_crease",
                f"At ({spot.X:.2f}, {spot.Y:.2f}) of the line's plane the hollow reaches past the "
                "edge of the part or into an opening. Make the line shorter or the widths smaller",
            )
        return wall

    def depths(self, share: float) -> list[tuple[float, float]]:
        """Across and depth below the skin at the walls' corners: start, the round's ends, end."""
        step, size = self.step, self.size(share)
        steep, wide = step.steep_width * size, self.width * size
        radius, extra = (step.bottom_radius or 0.0) * size, 0.0
        for _ in range(4):  # The round takes some of the depth, so the walls meet deeper.
            bottom = np.array([steep, step.depth * size + extra])
            to_line, to_end = -bottom, np.array([wide, 0]) - bottom
            one, other = np.linalg.norm(to_line), np.linalg.norm(to_end)
            half = math.acos(np.clip(to_line @ to_end / one / other, -1, 1)) / 2
            extra = radius * (1 / math.sin(half) - 1)
        taken = radius / math.tan(half)
        if taken > 0.8 * min(one, other):
            fits = 0.8 * min(one, other) * math.tan(half) / size
            raise CadError("invalid_crease", f"The bottom radius must be below {fits:.1f} mm")
        corners = [bottom + to_line * (1 + CREASE_PAST)]
        if radius:
            corners += [bottom + to_line / one * taken, bottom + to_end / other * taken]
        else:
            corners += [bottom]
        corners += [bottom + to_end * (1 + CREASE_PAST)]
        return [(float(a), float(d)) for a, d in corners]

    def below(self, share: float, across: float, corners: list) -> float:
        """The stated depth there, counted from the skin."""
        if len(corners) == 4 and corners[1][0] < across < corners[2][0]:
            (ax, ad), (bx, bd) = corners[:2]
            # The centre lies square to the first wall, one radius away from its end.
            along = np.array([bx - ax, bd - ad]) / math.hypot(bx - ax, bd - ad)
            radius = self.step.bottom_radius * self.size(share)
            middle = np.array([bx, bd]) + np.array([along[1], -along[0]]) * radius
            return float(middle[1] + math.sqrt(radius**2 - (across - middle[0]) ** 2))
        return float(np.interp(across, *zip(*corners, strict=True)))

    def height(self, share: float, across: float, corners: list) -> float:
        """The floor of the hollow as it is to be built: the stated depth below the skin.

        If it does not follow the skin, straight lines join its places at the line, at the bottom
        and where the hollow ends.
        """
        depth = self.below(share, across, corners)
        if self.follows:
            return self.wall(share, across)[0] + depth
        size = self.size(share)
        places = [0.0, self.step.steep_width * size, self.width * size]
        if across > places[1]:
            places = places[1:]
        low, high = (self.wall(share, place)[0] for place in places[:2])
        return low + (high - low) * (across - places[0]) / (places[1] - places[0]) + depth

    def section(self, share: float) -> Wire:
        corners = self.depths(share)

        def at(across, height):
            spot = self.spot(share, across)
            return self.plane.from_local_coords(Vector(spot.X, spot.Y, height))

        edges, high = [], math.inf
        counts = CREASE_WALL_POINTS if len(corners) == 4 else CREASE_WALL_POINTS[::2]
        for (one, _), (other, _), count in zip(corners, corners[1:], counts, strict=False):
            shares = [i / (count - 1) for i in range(count)]
            places = [one + s * (other - one) for s in shares]
            heights = [self.height(share, across, corners) for across in places]
            high = min(high, *heights, *(self.wall(share, across)[0] for across in places))
            points = [at(*place) for place in zip(places, heights, strict=True)]
            edges.append(Edge.make_spline(points, parameters=shares))
        high -= 10 * self.size(share)
        outer = [edges[-1] @ 1, at(corners[-1][0], high), at(corners[0][0], high), edges[0] @ 0]
        edges += [Edge.make_line(a, b) for a, b in zip(outer, outer[1:], strict=False)]
        return Wire(edges)


def _crease_tool(crease: _Crease, count: int) -> tuple[Solid, float, float]:
    """The hollow as a solid that ends outside the skin, the most that it takes away, and the most
    by which it is deeper or shallower anywhere than stated.
    """
    # Closer together at the ends, where the sizes change fastest.
    shares = [(1 - math.cos(math.pi * i / (count - 1))) / 2 for i in range(count)]
    tool = Solid.loft([crease.section(share) for share in shares])
    if not tool.is_valid:
        raise CadError("invalid_crease", "The hollow's own shape is not valid. Make the bend wider")
    rays, worst, deepest, off = IntCurvesFace_ShapeIntersector(), 0.0, 0.0, 0.0
    rays.Load(tool.wrapped, 1e-7)
    for one, other in zip(shares, shares[1:], strict=False):
        share = (one + other) / 2
        wide, corners = crease.width * crease.size(share), crease.depths(share)
        places = [(index + 0.5) / CREASE_ACROSS * wide for index in range(CREASE_ACROSS)]
        for across in (*places, crease.step.steep_width * crease.size(share)):
            spot = crease.spot(share, across)
            stated, (near, far) = crease.height(share, across, corners), crease.wall(share, across)
            start = crease.plane.from_local_coords(spot)
            found = _first_wall(rays, start, crease.plane.z_dir)
            floor = found[1] if found else math.inf
            if abs(floor - stated) > CREASE_ERROR_MM:
                # Rays missed strips up to 1 mm wide beside an edge that was in the right place.
                point = Vertex(*(start + crease.plane.z_dir * stated))
                if min(face.distance_to(point) for face in tool.faces()) <= CREASE_ERROR_MM:
                    floor = stated
            worst = max(worst, abs(floor - stated))
            deep = (floor if found else stated) - near
            deepest = max(deepest, deep)
            off = max(off, abs(deep - crease.below(share, across, corners)))
            at = f"({spot.X:.2f}, {spot.Y:.2f}) of the line's plane"
            if deep >= far - near:
                raise CadError(
                    "invalid_crease",
                    f"The hollow goes through the part at {at}, where it is only "
                    f"{far - near:.2f} mm thick",
                )
            if stated <= near:
                raise CadError("invalid_crease", f"The hollow would end and start again at {at}")
    if deepest > CREASE_CLEAR * crease.step.depth + CREASE_ERROR_MM:
        raise CadError(
            "invalid_crease",
            f"The hollow would be {deepest:.2f} mm deep instead of {crease.step.depth:g}, because "
            "the skin bends across it",
        )
    if worst > CREASE_ERROR_MM:
        raise CadError(
            "invalid_crease",
            f"The hollow does not follow the skin: it is off by {worst:.2f} mm. It may cross "
            "a line where the skin bends sharply, or the line itself bends too tightly. Move or "
            "shorten the line, or round that bend in the skin first",
        )
    return tool, deepest, off


def _crease_line(step, solids: list[Solid], notes: dict) -> list[Solid]:
    """Cut a hollow whose depth and widths shrink together, so its walls meet the skin clearly.

    Walls that only get shallower towards the ends meet the skin at almost no angle there. The
    kernel then gave invalid solids, or took away the wrong amount without an error.

    The first refusal is the one that is told: later tries differ only in how the tool is built.
    """
    if len(solids) != 1:
        raise CadError("invalid_target", "A crease line needs a target with exactly one solid")
    crease = _Crease(step, solids[0])
    if 2 * step.fade_length > crease.length:
        raise CadError(
            "invalid_crease",
            f"The line is {crease.length:.1f} mm long, so fade_length must be at most "
            f"{crease.length / 2:.1f} mm",
        )
    for share in np.linspace(0, 1, 400):
        beside = crease.width * (1 + CREASE_PAST) * crease.size(float(share))
        ahead = min(1.0, float(share) + 1e-4)
        step_on = crease.spot(ahead, 0) - crease.spot(ahead - 1e-4, 0)
        if (crease.spot(ahead, beside) - crease.spot(ahead - 1e-4, beside)).dot(step_on) <= 0:
            raise CadError(
                "invalid_crease",
                f"The line bends towards the hollow with a radius below {beside:.0f} mm, the width "
                "of the hollow. Make the bend wider or the widths smaller",
            )
    first = None
    for count, crease.tip, crease.follows in CREASE_TRIES:
        tried = {}
        try:
            tool, deepest, off = _crease_tool(crease, count)
            result, _ = _checked("cut", solids, [tool], step, tried)
            if len(result) != 1:
                raise CadError("invalid_crease", "The crease would cut the part into pieces")
            check_solids(result, solids)
            break
        except CadError as error:
            first = first or error
    else:
        raise first
    notes["retries"] += tried.get("retries", [])
    notes["crease_lines"].append(
        {
            "step": step.id,
            "depth_mm": step.depth,
            "deepest_mm": deepest,
            "largest_error_mm": off,
            "follows_skin": crease.follows,
            "length_mm": crease.length,
        }
    )
    return result


def _trail(edges: list[Edge]) -> np.ndarray:
    """Points along the edges, close enough to take the straight lines between them."""
    spots = []
    for edge in edges:
        count = 1 if edge.geom_type == GeomType.LINE else max(32, math.ceil(edge.length))
        # By the curve's own parameter: finding a share of the length can fail on a long spline.
        curve = BRepAdaptor_Curve(edge.wrapped)
        ends = curve.FirstParameter(), curve.LastParameter()
        if edge.wrapped.Orientation() == TopAbs_REVERSED:
            ends = ends[::-1]
        points = [curve.Value(float(at)) for at in np.linspace(*ends, count + 1)]
        spots += [(p.X(), p.Y()) for p in points[bool(spots) :]]
    return np.array(spots)


def _distances(places: np.ndarray, trail: np.ndarray) -> np.ndarray:
    """How far each place is from the nearest point of the trail."""
    least = np.full(len(places), np.inf)
    for one, other in zip(trail, trail[1:], strict=False):
        way = other - one
        share = np.clip((places - one) @ way / (way @ way), 0, 1)
        least = np.minimum(least, np.hypot(*(places - one - share[:, None] * way).T))
    return least


def _is_inside(places: np.ndarray, trail: np.ndarray) -> np.ndarray:
    inside, (x, y) = np.zeros(len(places), bool), places.T
    for (ax, ay), (bx, by) in zip(trail, trail[1:], strict=False):
        if ay != by:
            inside ^= ((ay > y) != (by > y)) & (x < ax + (y - ay) * (bx - ax) / (by - ay))
    return inside


class _Heights:
    """The stated height of a sheet at any places of its plan."""

    def __init__(self, step, low, high):
        self.step, self.bases, self.trails, self.corners = step, [], [], []
        for axis, name in enumerate(("along", "across")):
            line = getattr(step, name)
            if line is None:
                continue
            trail = _trail(_Centre(line, "invalid_sheet").edges)
            trail = trail if trail[-1, 0] > trail[0, 0] else trail[::-1]
            steps = np.diff(trail, axis=0)
            if (steps[:, 0] <= 0).any() or np.abs(steps[:, 1] / steps[:, 0]).max() > SHEET_STEEPEST:
                raise CadError(
                    "invalid_sheet",
                    f"{name} must run on in one direction and rise by at most 65 degrees",
                )
            if trail[0, 0] > low[axis] + 1e-6 or trail[-1, 0] < high[axis] - 1e-6:
                raise CadError(
                    "invalid_sheet",
                    f"{name} runs from {trail[0, 0]:g} to {trail[-1, 0]:g} mm, but the outline "
                    f"from {low[axis]:g} to {high[axis]:g} mm",
                )
            # It runs on straight beyond its ends, where the sheet is cut off later.
            ends = [
                trail[0] - steps[0] / steps[0, 0] * 1e3,
                trail[-1] + steps[-1] / steps[-1, 0] * 1e3,
            ]
            self.bases.append((axis, np.vstack([ends[0], trail, ends[1]])))
        for index, pressing in enumerate(step.pressings):
            if pressing.kind == "rib":
                trail = _trail(_Centre(pressing.line, "invalid_sheet").edges)
            elif pressing.kind == "panel":
                trail = _trail(list(profile_face(pressing.profile).outer_wire().order_edges()))
            else:
                trail = None
            if pressing.kind != "panel" and pressing.width <= pressing.ramp:
                raise CadError(
                    "invalid_sheet",
                    f"Pressing {index} reaches its depth only if its width is above its ramp of "
                    f"{pressing.ramp:g} mm",
                )
            if 1.5 * abs(pressing.depth) / pressing.ramp > SHEET_STEEPEST:
                raise CadError(
                    "invalid_sheet",
                    f"The wall of pressing {index} is steeper than 65 degrees. A depth of "
                    f"{abs(pressing.depth):g} mm needs a ramp of at least "
                    f"{1.5 * abs(pressing.depth) / SHEET_STEEPEST:.1f} mm",
                )
            self.trails.append(trail)
            if pressing.kind == "panel":
                ways = np.diff(trail, axis=0)
                ways /= np.linalg.norm(ways, axis=1)[:, None]
                bent = (ways * np.roll(ways, 1, 0)).sum(1) < math.cos(math.radians(5))
                self.corners.append((trail[:-1][bent], pressing.ramp))

    def by_corners(self, places: np.ndarray) -> np.ndarray:
        """Which places lie within a ramp of a sharp corner of a panel."""
        near = np.zeros(len(places), bool)
        for corners, ramp in self.corners:
            for corner in corners:
                near |= np.hypot(*(places - corner).T) < ramp
        return near

    def at(self, places: np.ndarray) -> np.ndarray:
        base, pressed = np.zeros(len(places)), np.zeros(len(places))
        for axis, trail in self.bases:
            base += np.interp(places[:, axis], *trail.T)
        for pressing, trail in zip(self.step.pressings, self.trails, strict=True):
            if pressing.kind == "ring":
                off = np.abs(np.hypot(*(places - pressing.center).T) - pressing.radius)
                off -= pressing.width / 2
            else:
                reach = pressing.ramp + getattr(pressing, "width", 0)
                near = ((places > trail.min(0) - reach) & (places < trail.max(0) + reach)).all(1)
                off = np.full(len(places), np.inf)
                off[near] = _distances(places[near], trail)
                if pressing.kind == "rib":
                    off -= pressing.width / 2
                else:
                    off[_is_inside(places, trail)] *= -1
            share = np.clip(0.5 - off / pressing.ramp, 0, 1)
            share = share * share * (3 - 2 * share)
            pressed = pressed * (1 - share) + pressing.depth * share
        return base + pressed


class _Cubic:
    """One direction of a cubic spline surface with even knots, ending in its outer points."""

    def __init__(self, low: float, high: float, cells: int):
        self.count, self.low, self.gap = cells + 3, low, (high - low) / cells
        self.knots = np.concatenate([[0] * 3, np.arange(cells + 1), [cells] * 3]).astype(float)
        self.own = np.array([self.knots[i + 1 : i + 4].mean() for i in range(self.count)])
        # Places where the points act, and how much each point counts there, and its slope.
        self.places = low + self.own * self.gap
        self.acting = acting = BSpline(self.knots, np.eye(self.count), 3)
        self.value, self.slope, self.bend = (acting(self.own, order) for order in range(3))
        # The surface is worst between its points, so look at each half cell too.
        between = np.arange(2 * cells + 1) / 2
        self.fine_places = low + between * self.gap
        self.fine_value, self.fine_slope = acting(between), acting(between, 1)


def _spline_surface(points: np.ndarray) -> Geom_BSplineSurface:
    poles = Array2_gp_Pnt(1, points.shape[0], 1, points.shape[1])
    for i, row in enumerate(points.tolist()):
        for j, point in enumerate(row):
            poles.SetValue(i + 1, j + 1, gp_Pnt(*point))
    knots = []
    for count in points.shape[:2]:
        at, times = Array1_double(1, count - 2), Array1_int(1, count - 2)
        for i in range(count - 2):
            at.SetValue(i + 1, float(i))
            times.SetValue(i + 1, 4 if i in (0, count - 3) else 1)
        knots.append((at, times))
    (u, times_u), (v, times_v) = knots
    return Geom_BSplineSurface(poles, u, v, times_u, times_v, 3, 3)


class _SheetGrid:
    """The heights of a sheet on even places, and how far a surface through them is off between."""

    def __init__(self, step, heights: _Heights, low, high, gap: float, plan: list[np.ndarray]):
        # The rim goes away with the trimming; it also takes up what leans outwards there.
        rim = 3 * gap + 3 * step.thickness
        self.gap = gap
        self.u, self.v = u, v = tuple(
            _Cubic(a - rim, b + rim, math.ceil((b - a + 2 * rim) / gap))
            for a, b in zip(low, high, strict=True)
        )
        self.x, self.y = x, y = np.meshgrid(u.places, v.places, indexing="ij")
        z = heights.at(np.column_stack([x.ravel(), y.ravel()])).reshape(x.shape)
        # The surface passes through these heights. With the heights as its own control points,
        # ribs of 25 mm were up to 1.4 mm too low.
        self.z = np.linalg.solve(u.value, np.linalg.solve(v.value, z.T).T)
        spots = np.meshgrid(u.fine_places, v.fine_places, indexing="ij")
        self.fine = np.stack(spots, axis=2).reshape(-1, 2)
        self.off = np.abs((u.fine_value @ self.z @ v.fine_value.T).ravel() - heights.at(self.fine))
        self.plan, self.clear = plan, 2 * step.thickness

    def worst(self, errors: np.ndarray, count: int) -> np.ndarray:
        """The numbers of the places inside the plan with the largest errors, the largest first."""
        found, order = [], np.argsort(-errors)
        for start in range(0, len(order), 2000):
            some = order[start : start + 2000]
            found.extend(some[_in_plan(self.fine[some], self.plan, self.clear)])
            if len(found) >= count:
                break
        return np.array(found[:count], dtype=int)

    def furthest_off(self, heights: _Heights) -> tuple[np.ndarray, float]:
        """Where the surface is furthest from the stated height, and how far. Sharp corners of
        panels count for the places, not for how far.

        At the corner of a panel the largest error lies on a small spot between the places, so
        look closely around the worst of them, and at the corners themselves.
        """
        near = self.fine[self.worst(self.off, SHEET_CLOSER)]
        steps = np.linspace(-0.4, 0.4, 5) * self.gap
        around = np.stack(np.meshgrid(steps, steps), axis=2).reshape(-1, 2)
        near = np.vstack(
            [(near[:, None] + around).reshape(-1, 2), *(c for c, _ in heights.corners)]
        )
        near = near[_in_plan(near, self.plan, self.clear)]
        if not len(near):
            return near, 0.0
        u, v = (
            line.acting(np.clip((near[:, axis] - line.low) / line.gap, 0, line.knots[-1]))
            for axis, line in enumerate((self.u, self.v))
        )
        off = np.abs(((u @ self.z) * v).sum(1) - heights.at(near))
        order, corner = np.argsort(-off), heights.by_corners(near)
        others = order[~corner[order]][:SHEET_WORST]
        chosen = np.concatenate([others, order[corner[order]][:SHEET_WORST]])
        return near[chosen], float(off[others].max(initial=0))


def _in_plan(places: np.ndarray, plan: list[np.ndarray], clear: float) -> np.ndarray:
    """Whether places are inside the outline, outside the holes, and clear of every border."""
    inside = np.logical_xor.reduce([_is_inside(places, trail) for trail in plan])
    return inside & (np.min([_distances(places, trail) for trail in plan], axis=0) > clear)


def _sheet_blank(step, grid: _SheetGrid, low, high) -> tuple[Solid, dict, np.ndarray]:
    """The sheet before it is trimmed, where its drawn side bends most, and where its thickness is
    furthest off."""
    u, v, x, y = grid.u, grid.v, grid.x, grid.y
    points = np.stack([x, y, grid.z], axis=2)

    def read(one, other, values=points):
        return np.einsum("ia,jb,abk->ijk", one, other, values, optimize=True)

    along, across = read(u.slope, v.value), read(u.value, v.slope)
    normals = np.cross(along, across)
    normals /= np.linalg.norm(normals, axis=2, keepdims=True)
    way = step.thickness if step.thickness_side == "above" else -step.thickness
    # Bends of the drawn side; above zero it bends towards its own normal.
    e, f, g = ((a * b).sum(2) for a, b in ((along, along), (along, across), (across, across)))
    bends = (read(u.bend, v.value), read(u.slope, v.slope), read(u.value, v.bend))
    ll, mm, nn = ((b * normals).sum(2) for b in bends)
    mean = (e * nn - 2 * f * mm + g * ll) / (e * g - f * f) / 2
    root = np.sqrt(np.maximum(mean**2 - (ll * nn - mm * mm) / (e * g - f * f), 0))
    inside = ((x >= low[0]) & (x <= high[0]) & (y >= low[1]) & (y <= high[1]))[..., None]
    bends = np.stack([mean - root, mean + root], axis=2) * inside
    sharpest = np.abs(bends).max()
    spot = np.unravel_index(np.abs(bends).max(axis=2).argmax(), x.shape)
    towards = (bends * math.copysign(1, way)).max()
    tight = np.unravel_index((bends * math.copysign(1, way)).max(axis=2).argmax(), x.shape)
    if towards * step.thickness > SHEET_BEND:
        raise CadError(
            "invalid_sheet",
            f"At ({x[tight]:.1f}, {y[tight]:.1f}) the sheet bends with a radius of "
            f"{1 / towards:.2f} mm towards its thickness of {step.thickness:g} mm; it needs at "
            f"least {step.thickness / SHEET_BEND:.2f} mm. Make the ramps there wider, the depths "
            "smaller, or round the corners of a panel",
        )
    wanted, moved = read(u.value, v.value) + way * normals, points + way * normals
    for _ in range(3):
        moved = moved + wanted - read(u.value, v.value, moved)
    turned = np.cross(read(u.slope, v.value, moved), read(u.value, v.slope, moved))[..., 2]
    if (turned <= 0).any():
        raise CadError("invalid_sheet", "The far side of the sheet folds over itself")
    fine = np.cross(read(u.fine_slope, v.fine_value), read(u.fine_value, v.fine_slope))
    apart = read(u.fine_value, v.fine_value, moved - points)
    thick = np.abs((apart * fine).sum(2)) / np.linalg.norm(fine, axis=2)
    thin = grid.fine[grid.worst(np.abs(thick - step.thickness).ravel(), SHEET_WORST)]
    faces = [
        Face(BRepBuilderAPI_MakeFace(_spline_surface(p), 1e-6).Face()) for p in (points, moved)
    ]
    sewing = BRepBuilderAPI_Sewing(1e-3)
    for face in faces:
        sewing.Add(face.wrapped)
    for edge in faces[0].edges():
        other = min(faces[1].edges(), key=lambda o, e=edge: (o @ 0.5 - e @ 0.5).length)
        sewing.Add(BRepFill.Face_s(edge.wrapped, other.wrapped))
    sewing.Perform()
    shells = Shape.cast(sewing.SewedShape()).shells()
    if sewing.NbFreeEdges() or len(shells) != 1:
        raise CadError("invalid_sheet", "The sides of the sheet do not close")
    solid = BRepBuilderAPI_MakeSolid(TopoDS.Shell(shells[0].wrapped)).Solid()
    BRepLib.OrientClosedSolid_s(solid)
    bent = sharpest > 1e-6
    return (
        Solid(solid),
        {
            "smallest_radius_mm": float(1 / sharpest) if bent else None,
            "smallest_radius_at_mm": (float(x[spot]), float(y[spot])) if bent else None,
        },
        thin,
    )


def _sheet(step, notes: dict) -> list[Solid]:
    outline = profile_face(step.outline)
    box = outline.bounding_box()
    low, high = (box.min.X, box.min.Y), (box.max.X, box.max.Y)
    plan, holes = outline, [profile_face(hole) for hole in step.holes]
    for hole in holes:
        plan = plan - hole
    plan = plan.faces()
    room = outline.area - sum(hole.area for hole in holes)
    if len(plan) != 1 or abs(plan[0].area - room) > 1e-6 * outline.area:
        raise CadError("invalid_sheet", "A hole reaches the outline or another hole")
    heights = _Heights(step, low, high)
    ramp = min([math.inf, *(p.ramp for p in step.pressings)])
    # A large sheet gets a wider grid; what that costs shows in the measured heights.
    least = math.sqrt((high[0] - low[0]) * (high[1] - low[1]) / MAX_SHEET_POINTS)
    if least > ramp / 2:
        raise CadError(
            "too_complex",
            f"For a sheet of this size each ramp must be at least {2 * least:.1f} mm wide; the "
            f"narrowest is {ramp:g} mm. Make it wider, or divide the sheet",
        )
    gap = max(least, min(SHEET_GAP_MM, ramp / SHEET_CELLS))
    trails = [_trail(list(wire.order_edges())) for wire in plan[0].wires()]
    for _ in range(SHEET_TRIES):
        grid = _SheetGrid(step, heights, low, high, gap, trails)
        spots, worst = grid.furthest_off(heights)
        if gap <= least or worst < 0.95 * SHEET_ERROR_MM:
            break
        gap = max(least, SHEET_FINER * gap)
    blank, bend, thin = _sheet_blank(step, grid, low, high)
    box = blank.bounding_box()
    cutter = Solid.extrude(
        plan[0].moved(Location((0, 0, box.min.Z - 1))), Vector(0, 0, box.max.Z - box.min.Z + 2)
    )
    # The check of a Boolean takes a minute on such a face, so the sheet is measured instead.
    result = Shape.cast(BRepAlgoAPI_Common(blank.wrapped, cutter.wrapped).Shape()).solids()
    if len(result) != 1 or not result[0].is_valid:
        raise CadError("invalid_solid", "The kernel could not trim the sheet")
    found = _measure_sheet(step, heights, plan[0], result[0], trails, np.vstack([spots, thin]))
    notes["sheets"].append({"step": step.id, **found, **bend, "grid_mm": grid.gap})
    return [result[0].moved(location(step.placement))]


class _SheetSide:
    """One side of a sheet, to find where a straight line meets it.

    The kernel's own search missed the crest of a rib at most places on a sheet 1.7 m wide, and a
    good sheet was refused. Seen from above a side covers each place once, so a few Newton steps
    from the nearest of many known places find it.
    """

    def __init__(self, face: Face):
        self.surface = BRepAdaptor_Surface(face.wrapped)
        self.inside = IntTools_FClass2d(face.wrapped, 1e-7)
        shape = self.surface.BSpline()

        def some(count, knot):
            knots = np.array([knot(i + 1) for i in range(count)])
            return knots[:: max(1, count // 400)]

        across = some(shape.NbVKnots(), shape.VKnot)
        self.known = [(u, v) for u in some(shape.NbUKnots(), shape.UKnot) for v in across]
        points = [self.surface.Value(u, v) for u, v in self.known]
        self.nearest = cKDTree([(p.X(), p.Y()) for p in points])

    def along(self, start: np.ndarray, way: np.ndarray) -> tuple[float, np.ndarray] | None:
        """How far it is from start along way, of length 1, and the normal there."""
        (u, v), reach = self.known[self.nearest.query(start[:2])[1]], 0.0
        for _ in range(30):
            at, one, other = gp_Pnt(), gp_Vec(), gp_Vec()
            self.surface.D1(float(u), float(v), at, one, other)
            off = np.array(_xyz(at)) - start - reach * way
            one, other = np.array(_xyz(one)), np.array(_xyz(other))
            if np.linalg.norm(off) < 1e-7:
                if self.inside.Perform(gp_Pnt2d(float(u), float(v))) != TopAbs_IN:
                    return None
                normal = np.cross(one, other)
                return reach, normal / np.linalg.norm(normal)
            try:
                step = np.linalg.solve(np.column_stack([one, other, -way]), -off)
            except np.linalg.LinAlgError:
                return None
            u, v, reach = u + step[0], v + step[1], reach + step[2]
        return None


def _measure_sheet(
    step, heights: _Heights, plan: Face, sheet: Solid, trails: list, suspects: np.ndarray
) -> dict:
    """Compare the finished sheet with what the step states: extent, heights and thickness.

    trails are the borders of plan; suspects are places where the sheet should be worst.
    """
    sides = sorted(sheet.faces(), key=lambda face: -face.area)[:2]
    for side in sides:
        seen = _seen_area(side)
        if abs(seen / plan.area - 1) > SHEET_AREA_RELATIVE:
            raise CadError(
                "invalid_sheet",
                f"The trimmed sheet covers {seen:.1f} mm2 seen from above; expected "
                f"{plan.area:.1f} mm2",
            )
    rng, box = np.random.default_rng(CHECK_SEED), plan.bounding_box()
    places = rng.uniform((box.min.X, box.min.Y), (box.max.X, box.max.Y), (SHEET_PLACES, 2))
    # A rib is narrow, so look along the middle of each pressing too.
    for pressing, trail in zip(step.pressings, heights.trails, strict=True):
        if pressing.kind == "ring":
            turn = np.linspace(0, 2 * math.pi, 12, endpoint=False)
            ring = np.column_stack([np.cos(turn), np.sin(turn)]) * pressing.radius
            places = np.vstack([places, ring + pressing.center])
        elif pressing.kind == "rib":
            along = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(trail, axis=0).T))])
            at = np.linspace(0, along[-1], 12)
            places = np.vstack(
                [places, np.column_stack([np.interp(at, along, c) for c in trail.T])]
            )
    places = np.vstack([places, suspects])
    places = places[_in_plan(places, trails, 2 * step.thickness)]
    sides = [_SheetSide(side) for side in sides]
    pick = max if step.thickness_side == "below" else min
    # The largest error and its place: elsewhere, and at the sharp corners of panels.
    worst, thicknesses = [(0.0, None), (0.0, None)], []
    for (x, y), stated, corner in zip(
        places, heights.at(places), heights.by_corners(places).tolist(), strict=True
    ):
        found = [side.along(np.array([x, y, 0.0]), np.array([0.0, 0.0, 1.0])) for side in sides]
        if None in found:
            raise CadError("invalid_sheet", f"The sheet has a gap at ({x:.2f}, {y:.2f})")
        drawn = pick((0, 1), key=lambda one: found[one][0])
        height, normal = found[drawn]
        if abs(height - stated) >= worst[corner][0]:
            worst[corner] = abs(height - stated), (float(x), float(y))
        across = sides[1 - drawn].along(np.array([x, y, height]), normal)
        if across is None:
            raise CadError(
                "invalid_sheet", f"The thickness of the sheet is unclear at ({x:.2f}, {y:.2f})"
            )
        thicknesses.append(abs(float(across[0])))
    if not thicknesses:
        raise CadError("invalid_sheet", "The sheet is too small to measure it anywhere")
    for (off, where), limit, cause in (
        (
            worst[0],
            SHEET_ERROR_MM,
            "A sharp bend in along or across, or borders that cross within a narrow ramp can "
            "do that",
        ),
        (worst[1], SHEET_CORNER_MM, "Round the corner of the panel there"),
    ):
        if off > limit:
            raise CadError(
                "invalid_sheet",
                f"The sheet is {off:.2f} mm off the stated height at ({where[0]:.2f}, "
                f"{where[1]:.2f}). {cause}",
            )
    if max(abs(t - step.thickness) for t in thicknesses) > SHEET_THIN * step.thickness:
        raise CadError(
            "invalid_sheet",
            f"The sheet is {min(thicknesses):.3f} to {max(thicknesses):.3f} mm thick instead of "
            f"{step.thickness:g} mm. Make the ramps wider or the depths smaller",
        )
    largest, (corner, where) = max(worst, key=lambda one: one[0]), worst[1]
    assumed = []
    if corner > SHEET_ERROR_MM:
        assumed.append(
            f"A sharp corner of a panel may come out rounder: at ({where[0]:.1f}, {where[1]:.1f}) "
            f"the sheet is {corner:.2f} mm off the stated height"
        )
    return {
        "assumptions": assumed,
        "largest_error_mm": float(largest[0]),
        "largest_error_at_mm": largest[1],
        "thinnest_mm": min(thicknesses),
        "thickest_mm": max(thicknesses),
    }


def _seen_area(face: Face) -> float:
    """The area that a face covers seen along Z, from its border alone."""
    total = 0.0
    walk = TopExp_Explorer(face.wrapped.Oriented(TopAbs_FORWARD), TopAbs_EDGE)
    while walk.More():
        curve = BRepAdaptor_Curve(TopoDS.Edge(walk.Current()))
        ends = Array1_double(1, curve.NbIntervals(GeomAbs_CN) + 1)
        curve.Intervals(ends, GeomAbs_CN)
        side = 0.0
        for i in range(1, ends.Length()):
            half = (ends.Value(i + 1) - ends.Value(i)) / 2
            for at, weight in zip(*GAUSS, strict=True):
                point, along = gp_Pnt(), gp_Vec()
                curve.D1(ends.Value(i) + half * (1 + at), point, along)
                side += half * weight * (point.X() * along.Y() - point.Y() * along.X()) / 2
        total += -side if walk.Current().Orientation() == TopAbs_REVERSED else side
        walk.Next()
    return abs(total)


def _evaluate(step, bodies, notes: dict) -> list[Solid]:
    if step.op == "extrude":
        placed = location(step.placement)
        face = profile_face(step.profile).moved(placed)
        return [Solid.extrude(face, Plane(placed).z_dir * step.distance)]
    if step.op == "revolve":
        return [_revolve(step)]
    if step.op == "loft" and has_corner(step.sections[0].profile):
        return [_creased_loft(step, notes)]
    if step.op == "loft":
        wires = [
            profile_face(s.profile).outer_wire().moved(location(s.placement)) for s in step.sections
        ]
        return [Solid.loft(wires, ruled=step.ruled)]
    if step.op == "sweep":
        return [_sweep(step)]
    if step.op == "sheet":
        return _sheet(step, notes)
    if step.op in ("union", "cut", "intersect"):
        return _boolean(step, bodies, notes)
    if step.op in ("fillet", "chamfer"):
        return _treat_edges(step, bodies, notes)
    if step.op == "recess":
        return _recess(step, bodies[step.target], notes)
    if step.op == "crease_line":
        return _crease_line(step, bodies[step.target], notes)
    if step.op == "bead":
        return _bead(step, bodies[step.target], notes)
    if step.op == "place":
        return [s.moved(location(step.transform)) for s in bodies[step.target]]
    axis = Axis(step.axis.origin, step.axis.direction)
    turn = 360 / step.count
    return _union(
        [
            s.rotate(axis, turn * i) if i else s
            for i in range(step.count)
            for s in bodies[step.target]
        ],
        step,
        notes,
    )


def check_solids(solids: list[Solid], checked: list[Solid] = ()):
    """Refuse a bad result. With `checked`, the last input that passed, look only at the changes."""
    if not solids:
        raise CadError("empty_result", "The step produced no solid")
    faces = sum(len(s.faces()) for s in solids)
    if faces > MAX_FACES:
        raise CadError("too_complex", f"The step has {faces} faces; the limit is {MAX_FACES}")
    if any(not s.is_valid for s in solids):
        raise CadError("invalid_solid", "The kernel reports an invalid solid")
    # Only the sign matters here, so the quick volume is enough.
    if any(s.volume < MIN_VOLUME_MM3 for s in solids):
        raise CadError("invalid_solid", "The step has a solid with no positive volume")
    # is_valid accepts some self-intersecting sweeps, so run the Boolean argument checker too.
    faults: list = []
    if not _is_clean(solids, checked, faults):
        error = _Crossing("self_intersection", "The solid intersects itself or another solid")
        error.faults = faults
        raise error


def _joined_again(step, bodies, notes: dict, before, error: CadError) -> list[Solid]:
    """The Boolean once more, joining what is closer than RETRY_MM. Raise `error` if that fails.

    On a skin of one very large face the edge of a cut can lie further from that face than the
    checker allows. It then reports that the two faces of the edge cross, though they only meet.
    The join can also close a small real crossing at that edge: one of 0.02 mm on a box. So every
    input must be free of any.
    """
    done = any(note["step"] == step.id for note in notes["retries"])
    if error.code != "self_intersection" or step.op not in ("union", "cut", "intersect") or done:
        raise error
    if not all(_is_clean(bodies[name]) for name in (step.target, *step.tools)):
        raise error
    tried: dict = {}
    try:
        solids = _boolean(step, bodies, tried, again=True)
        check_solids(solids, before)
    except CadError:
        raise error from None
    notes["retries"].append(tried["retries"][0])
    return solids


def evaluate(recipe: Recipe, notes: dict | None = None) -> list[Solid]:
    """The solids of the last step. notes collects what the report lists for single steps."""
    notes = {} if notes is None else notes
    notes.update(rounds=[], recesses=[], creases=[], beads=[], crease_lines=[], sheets=[])
    notes.update(retries=[])
    bodies: dict[str, list[Solid]] = {}
    for step in recipe.steps:
        try:
            solids = _evaluate(step, bodies, notes)
            # The last step gets the full check; it is the slow part of a large body.
            last = step is recipe.steps[-1]
            before = () if last else bodies.get(getattr(step, "target", None), ())
            # Both sides of a sheet are heights over one plane and a measured distance apart, so
            # they cannot cross. The kernel took minutes to compare them.
            try:
                check_solids(solids, solids if step.op == "sheet" else before)
            except CadError as error:
                solids = _joined_again(step, bodies, notes, before, error)
        except CadError as error:
            raise _located(error, step.id) from error
        except Exception as error:  # OCP raises many unrelated exception types.
            detail = str(error).strip().splitlines()[:1] or ["no detail"]
            raise CadError(
                "kernel_error", f"{step.op} failed: {type(error).__name__}: {detail[0]}", step.id
            ) from error
        bodies[step.id] = solids
    result = bodies[recipe.steps[-1].id]
    if len(result) != recipe.expected_solids:
        raise CadError(
            "solid_count",
            f"The result has {len(result)} solids; expected {recipe.expected_solids}",
            recipe.steps[-1].id,
        )
    return result


def _xyz(point) -> tuple[float, float, float]:
    return point.X(), point.Y(), point.Z()


def _climb_edge(height, before: float, at: float, after: float) -> float:
    """Highest value between the neighbours of a sampled edge point, by golden section."""
    ratio = (math.sqrt(5) - 1) / 2
    low, high = before, after
    a, b = high - ratio * (high - low), low + ratio * (high - low)
    at_a, at_b = height(a), height(b)
    best = max(height(at), at_a, at_b)
    for _ in range(45):
        if at_a >= at_b:
            high, b, at_b = b, a, at_a
            a = high - ratio * (high - low)
            at_a = height(a)
        else:
            low, a, at_a = a, b, at_b
            b = low + ratio * (high - low)
            at_b = height(b)
        best = max(best, at_a, at_b)
    return best


def _climb_face(surface, inside, axis: int, sign: int, at: tuple[float, float]) -> float:
    """Height of the peak that Newton steps reach uphill from a face point.

    Minus infinity if the edge of the face stops the climb. The kernel's edges are approximate, so
    a point beside one may lie off the part, and the edges are searched as well.
    """
    point, du, dv, duu, dvv, duv = gp_Pnt(), *(gp_Vec() for _ in range(5))
    best = sign * surface.Value(*at).Coord(axis)
    for _ in range(40):
        surface.D2(*at, point, du, dv, duu, dvv, duv)
        # Slope and curvature per millimetre along the face, then one step per curvature direction.
        size_u, size_v = max(du.Magnitude(), 1e-9), max(dv.Magnitude(), 1e-9)
        gu, gv = sign * du.Coord(axis) / size_u, sign * dv.Coord(axis) / size_v
        huu, hvv = sign * duu.Coord(axis) / size_u**2, sign * dvv.Coord(axis) / size_v**2
        huv = sign * duv.Coord(axis) / (size_u * size_v)
        turn = math.atan2(2 * huv, huu - hvv) / 2
        step_u = step_v = 0.0
        for a, b in ((math.cos(turn), math.sin(turn)), (-math.sin(turn), math.cos(turn))):
            slope = gu * a + gv * b
            bend = huu * a * a + 2 * huv * a * b + hvv * b * b
            if abs(slope) < 1e-11:
                continue
            # Without a peak in this direction go far uphill; the loop below shortens the move.
            move = slope / -bend if bend < -1e-12 else math.copysign(50.0, slope)
            step_u, step_v = step_u + move * a / size_u, step_v + move * b / size_v
        if not step_u and not step_v:
            return best
        scale, stopped = 1.0, False
        while scale > 1e-6:
            tried = at[0] + scale * step_u, at[1] + scale * step_v
            value = sign * surface.Value(*tried).Coord(axis)
            if value > best:
                if inside(*tried):
                    break
                stopped = True
            scale /= 2
        else:
            return -math.inf if stopped else best
        gain, at, best = value - best, tried, value
        if gain < 1e-10:
            return best
    if stopped:  # still creeping along the edge
        return -math.inf
    raise CadError("kernel_error", "The bounds of a curved face could not be measured")


def exact_bounds(shape) -> tuple[list[float], list[float]]:
    """Bounds from points on the part itself, each moved uphill to its local extreme.

    The kernel's box can reach past a trimmed curved face, and its distance search can miss the
    farthest point of a smooth one. A mesh finds every candidate within its own deviation, and
    only points on the part count, so the result cannot be too large.
    """
    rough = Bnd_Box()
    BRepBndLib.Add_s(shape.wrapped, rough)
    size = math.sqrt(rough.SquareExtent())
    deviation = min(max(0.05, size * 1e-4), size * 1e-3)
    copy = Shape.cast(BRepBuilderAPI_Copy(shape.wrapped).Shape())  # a mesh stays on its shape
    curved = [
        (face, BRepAdaptor_Surface(face.wrapped))
        for face in copy.faces()
        if BRepAdaptor_Surface(face.wrapped).GetType() != GeomAbs_Plane
    ]
    if curved:
        faces = Compound([face for face, _ in curved]).wrapped
        BRepMesh_IncrementalMesh(faces, deviation, False, 0.3, True)

    # The kernel stores a curved edge only approximately, so read it from the faces it bounds.
    on_faces = {}
    for face, _ in curved:
        for edge in face.edges():
            on_faces.setdefault(edge, []).append(BRepAdaptor_Curve(edge.wrapped, face.wrapped))
    edges = []
    for edge in copy.edges():
        if BRep_Tool.Degenerated_s(edge.wrapped):
            continue
        curve = BRepAdaptor_Curve(edge.wrapped)
        first, last = curve.FirstParameter(), curve.LastParameter()
        at = {first, last}
        if curve.GetType() != GeomAbs_Line:
            at.update(first + (last - first) * i / 16 for i in range(1, 16))
            spread = GCPnts_QuasiUniformDeflection(curve, deviation)
            if spread.IsDone():
                at.update(spread.Parameter(i + 1) for i in range(spread.NbPoints()))
        # Two points in almost the same place would hide a peak beside them.
        at, step = sorted(at), 1e-6 * (last - first)
        at = [t for i, t in enumerate(at) if i == 0 or t - at[i - 1] > step]
        curves = on_faces.get(edge, [curve])
        edges.append((curves, at, [[_xyz(c.Value(t)) for c in curves] for t in at]))
    surfaces = []
    for face, surface in curved:
        mesh = BRep_Tool.Triangulation_s(face.wrapped, TopLoc_Location())
        if mesh is None or not mesh.HasUVNodes():
            raise CadError("kernel_error", "The kernel could not mesh a face to find the bounds")
        nodes = [mesh.UVNode(i + 1) for i in range(mesh.NbNodes())]
        nodes = [(n.X(), n.Y()) for n in nodes]
        spans = [max(n[i] for n in nodes) - min(n[i] for n in nodes) for i in (0, 1)]
        near = [2 * span / max(2, math.sqrt(len(nodes))) for span in spans]
        trim = IntTools_FClass2d(face.wrapped, 1e-7)

        def inside(u, v, trim=trim):
            return trim.Perform(gp_Pnt2d(u, v)) != TopAbs_OUT

        surfaces.append((surface, nodes, [_xyz(surface.Value(*n)) for n in nodes], near, inside))

    def extreme(axis, sign):
        heights = [[min(sign * p[axis] for p in at) for at in points] for *_, points in edges]
        best = max((max(h) for h in heights), default=-math.inf)
        for (curves, at, _), values in zip(edges, heights, strict=True):

            def height(t, curves=curves):
                return min(sign * c.Value(t).Coord(axis + 1) for c in curves)

            if max(values) - min(values) < 1e-9:  # a level edge has no peak to look for
                continue
            for i, value in enumerate(values):  # every local peak that could be the highest
                before, after = max(i - 1, 0), min(i + 1, len(at) - 1)
                peak = value >= values[before] and value >= values[after]
                if len(at) > 2 and peak and value >= best - 2 * deviation:
                    best = max(best, _climb_edge(height, at[before], at[i], at[after]))
        for surface, nodes, points, near, inside in surfaces:
            values, starts = [sign * p[axis] for p in points], []
            if max(values) < best - 2 * deviation:
                continue
            for i in sorted(range(len(nodes)), key=values.__getitem__, reverse=True):
                if values[i] < best - 2 * deviation or len(starts) == BOUNDS_STARTS:
                    break
                u, v = nodes[i]
                known = any(abs(u - a) <= near[0] and abs(v - b) <= near[1] for a, b in starts)
                if known or not inside(u, v):  # a mesh can have a stray node off the face
                    continue
                starts.append((u, v))
                best = max(best, _climb_face(surface, inside, axis + 1, sign, (u, v)))
        # Of two peaks close together only one was a start, so go on from any higher point.
        for _ in range(BOUNDS_MORE):
            higher = [
                (sign * point[axis], surface, inside, node)
                for surface, nodes, points, _, inside in surfaces
                for node, point in zip(nodes, points, strict=True)
                if sign * point[axis] > best + BOUNDS_CHECK_MM
            ]
            higher = [h for h in higher if h[2](*h[3])]
            if not higher:
                break
            value, surface, inside, node = max(higher, key=lambda h: h[0])
            best = max(value, _climb_face(surface, inside, axis + 1, sign, node))
        else:
            raise CadError("kernel_error", "A point of the part lies outside its bounds")
        if not math.isfinite(best):
            raise CadError("kernel_error", "No point was found to measure the bounds")
        return sign * best

    return [extreme(axis, -1) for axis in range(3)], [extreme(axis, 1) for axis in range(3)]


def measure(shape) -> dict:
    solids = list(shape.solids())
    if not solids:
        raise CadError("empty_result", "No solid was found")
    props = [_properties(s) for s in solids]
    volume = sum(p[0] for p in props)
    minimum, maximum = exact_bounds(shape)
    return {
        "valid": bool(shape.is_valid) and all(s.is_valid for s in solids),
        "solids": len(solids),
        "faces": len(shape.faces()),
        "volume_mm3": float(volume),
        "area_mm2": float(sum(p[2] for p in props)),
        "centroid_mm": [float(sum(v * c[i] for v, c, _ in props) / volume) for i in range(3)],
        "bounds": {"minimum_mm": minimum, "maximum_mm": maximum},
    }


def compare(source: dict, restored: dict, limits: dict = TOLERANCES) -> dict:
    """Deviation of a file read back from disk. Raises when a stated tolerance is exceeded."""
    if not restored["valid"]:
        raise CadError("roundtrip_mismatch", "The file read back as an invalid solid")
    for key in ("solids", "faces"):
        if restored[key] != source[key]:
            raise CadError(
                "roundtrip_mismatch", f"{key} changed from {source[key]} to {restored[key]}"
            )
    a, b = source["bounds"], restored["bounds"]
    found = {
        "volume_relative": abs(restored["volume_mm3"] / source["volume_mm3"] - 1),
        "area_relative": abs(restored["area_mm2"] / source["area_mm2"] - 1),
        "centroid_mm": math.dist(source["centroid_mm"], restored["centroid_mm"]),
        "bounds_mm": max(abs(x - y) for k in a for x, y in zip(a[k], b[k], strict=True)),
    }
    for key, value in found.items():
        if not value <= limits[key]:
            raise CadError(
                "roundtrip_mismatch", f"{key} deviates by {value:.3g}; limit {limits[key]:.3g}"
            )
    return found


def _kernel_version() -> str:
    for name in ("cadquery-ocp-novtk", "cadquery-ocp"):
        try:
            return f"{name} {version(name)}"
        except PackageNotFoundError:
            continue
    return "unknown"


def _with_exact_borders(solids: list[Solid]) -> list[Solid] | None:
    """Copies whose faces end exactly at their edges, or None if that changes nothing or fails.

    An edge has a curve in space and one on each of its two faces. After cuts and unions the ones
    on the faces can lie some 0.001 mm beside it, within the tolerance of the edge. Volume and
    centre are summed up to there. The STEP reader draws them anew, exactly, and so reads another
    volume. Here they are drawn anew too; no surface and no curve in space changes.
    """
    found, changed = [], False
    for solid in solids:
        copy = Solid(TopoDS.Solid(BRepBuilderAPI_Copy(solid.wrapped).Shape()))
        coarse = max(BRep_Tool.Tolerance_s(edge.wrapped) for edge in copy.edges())
        drawn = []
        for face in copy.faces():
            for edge in face.edges():
                edge = edge.wrapped
                if (
                    BRep_Tool.Tolerance_s(edge) > 1.01 * EXACT_EDGE_MM
                    and not BRep_Tool.Degenerated_s(edge)
                    and not BRep_Tool.IsClosed_s(edge, face.wrapped)  # it has two there
                ):
                    ShapeBuild_Edge().RemovePCurve(edge, face.wrapped)
                    ShapeFix_Edge().FixAddPCurve(edge, face.wrapped, False, EXACT_EDGE_MM)
                    drawn.append(edge)
        for edge in drawn:
            ShapeFix_Edge().FixSameParameter(edge, EXACT_EDGE_MM)
        coarser = any(BRep_Tool.Tolerance_s(edge) > coarse * 1.001 for edge in drawn)
        if coarser or not copy.is_valid:
            return None
        found.append(copy if drawn else solid)
        changed = changed or bool(drawn)
    return found if changed else None


def build(recipe: Recipe, output: Path) -> dict:
    notes: dict = {}
    solids = evaluate(recipe, notes)
    try:
        source, artifacts = _write(recipe, solids, output)
    except CadError as error:
        exact = _with_exact_borders(solids) if error.code == "roundtrip_mismatch" else None
        if exact is None:
            raise
        source, artifacts = _write(recipe, exact, output)
        try:
            compare(measure(_as_one(solids)), source, REDRAWN)
        except CadError as change:
            raise CadError(
                "roundtrip_mismatch",
                f"{error.message}. With the borders of its faces drawn anew the part fits its "
                f"file, but is another one than before: {change.message}",
            ) from change
    return {
        "recipe_digest": recipe_digest(recipe),
        "purpose": recipe.purpose,
        "build123d": version("build123d"),
        "kernel": _kernel_version(),
        "measured": source,
        **notes,
        "artifacts": artifacts,
    }


def _as_one(solids: list[Solid]) -> Shape:
    return solids[0] if len(solids) == 1 else Compound(solids)


def _write(recipe: Recipe, solids: list[Solid], output: Path) -> tuple[dict, list[dict]]:
    """Write the files, read them back and compare. Gives the measured part and its files."""
    shape = _as_one(solids)
    shape.label = recipe.slug
    source = measure(shape)
    artifacts = []
    for role, writer, reader in (
        ("step", lambda s, p: export_step(s, p, timestamp=STEP_TIMESTAMP), import_step),
        ("brep", lambda s, p: export_brep(s, p, triangulation=False), import_brep),
    ):
        path = output / f"part.{role}"
        try:
            written = writer(shape, path)
        except Exception as error:  # OCP raises many unrelated exception types.
            raise CadError(
                "export_failed", f"Writing {path.name} failed: {type(error).__name__}"
            ) from error
        if not written:
            raise CadError("export_failed", f"The kernel did not write {path.name}")
        restored = measure(reader(path))
        artifacts.append(
            {
                "role": role,
                "file": path.name,
                "sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
                "size_bytes": path.stat().st_size,
                "measured": restored,
                "deviation": compare(source, restored),
            }
        )
    return source, artifacts
