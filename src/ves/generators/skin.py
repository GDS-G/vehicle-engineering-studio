"""Builds the outer skin alone and reads where it really lies along the panel lines.

A smooth loft runs a few millimetres beside the planned surface between its sections. For a gap of
3 mm that is too much where the skin leans, so the skin is looked at before anything is cut.
"""

from pathlib import Path

from ves.generators.measure import run_worker, work

STEP_MM = 1.0  # To each side of a place, for the slope.
AROUND = ((0.0, 0.0), (STEP_MM, 0.0), (-STEP_MM, 0.0), (0.0, STEP_MM), (0.0, -STEP_MM))
FAR_MM = 1e5


def look(recipe: dict, places: dict[str, list], folder: Path, timeout_s: float) -> dict:
    """places: name to view and point. Gives height and slopes of the skin, None beside it."""
    request = {"recipe": recipe, "places": places}
    return run_worker("ves.generators.skin", "skin", request, folder, timeout_s)["places"]


def run(request: dict) -> dict:
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

    from ves.cad.kernel import evaluate
    from ves.cad.recipe import Recipe

    (skin,) = evaluate(Recipe.model_validate(request["recipe"]))
    rays = IntCurvesFace_ShapeIntersector()
    rays.Load(skin.wrapped, 1e-6)

    def height(view: str, a: float, b: float) -> float | None:
        """Of the outermost skin, on the left side or from above."""
        start, way = ((a, b, 0), (0, 0, 1)) if view == "plan" else ((a, 0, b), (0, 1, 0))
        rays.Perform(gp_Lin(gp_Pnt(*start), gp_Dir(*way)), 0.0, FAR_MM)
        return max((rays.WParameter(i) for i in range(1, rays.NbPnt() + 1)), default=None)

    found = {}
    for name, (view, (a, b)) in request["places"].items():
        middle, right, left, up, down = (height(view, a + i, b + k) for i, k in AROUND)
        if None in (middle, right, left, up, down):
            found[name] = None
        else:
            found[name] = [middle, (right - left) / (2 * STEP_MM), (up - down) / (2 * STEP_MM)]
    return {"places": found}


if __name__ == "__main__":
    raise SystemExit(work("skin", run))
