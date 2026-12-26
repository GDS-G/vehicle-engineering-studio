"""Cuts the measuring for the rules into shares that can run at the same time, and joins them.

The shares depend on the request alone, never on the number of processes. So the report is the
same whether they run one after the other or side by side.
"""

from __future__ import annotations

import math

from ves.cad.report import CadError

from .lines import WIDE

# These read the same edge, which takes long. So all rules about one edge are in one share.
EDGES = {"seam_width", "flush_seam", "smooth_edge", "seam_depth"}
# These need the triangles of the parts, which are made once for each share.
MESHED = {"sheet_thickness", "no_shared_volume", "valid_solid"}
NEED_ALL = {*MESHED, "free_opening"}  # The others look only at the parts of their places.
PAIRS = 200  # So many pairs of parts are worth a share of their own.
MOST_SHARES = 4  # For the pairs. Each makes the triangles of all parts again.


def shares(request: dict) -> list[dict]:
    """The request in pieces. Each piece has a number, and the pieces of a rule rise in it."""
    edges, whole, others = {}, [], {}
    number = 0

    def piece(asked: dict, **change) -> dict:
        nonlocal number
        number += 1
        return asked | change | {"piece": number - 1}

    for asked in request["asked"]:
        kind = asked["check"]["kind"]
        if kind in EDGES:
            for place in asked["places"]:
                own = edges.setdefault((place["name"], *place["parts"]), [])
                own.append(piece(asked, places=[place]))
        elif kind in MESHED:
            whole.append(asked)
        else:
            others[asked["rule_id"]] = [piece(asked)]
    names = {name for asked in whole for name in asked["parts"]}
    count = min(max(math.ceil(math.comb(len(names), 2) / PAIRS), 1), MOST_SHARES)
    meshed = [[] for _ in range(count)]
    for asked in whole:
        for i, own in enumerate(meshed):
            if asked["check"]["kind"] == "no_shared_volume":
                own.append(piece(asked, share=[i, count]))
            elif i == 0 or asked["parts"][i::count]:
                own.append(piece(asked, parts=asked["parts"][i::count]))
    made = [*(own for own in meshed if own), *edges.values(), *others.values()]
    return [{**request, "parts": _needed(request, own), "asked": own} for own in made]


def _needed(request: dict, pieces: list[dict]) -> list[dict]:
    """The parts that these pieces look at. Reading the others would only cost time."""
    if any(one["check"]["kind"] in ("no_hollow", "seam_depth") for one in pieces):
        return request["parts"]  # Any part can stand before the skin, or behind a seam.
    names = {n for p in pieces for place in p["places"] for n in place.get("parts", [])}
    for one in pieces:
        if one["check"]["kind"] in NEED_ALL:
            names.update(one["parts"])
    return [part for part in request["parts"] if part["name"] in names]


def joined(asked: list[dict], cut: list[dict], results: list[dict]) -> dict[str, list[dict]]:
    """The findings of each rule. A piece without an answer is an error, not a pass."""
    if len(cut) != len(results):
        raise CadError("worker_crashed", "A share of the rule check gave no answer")
    pieces, answers = {}, {}
    for own, result in zip(cut, results, strict=True):
        for one in own["asked"]:
            pieces.setdefault(one["rule_id"], []).append(one["piece"])
        given = [answer["piece"] for answer in result.get("answers", [])]
        if given != [one["piece"] for one in own["asked"]]:
            raise CadError("worker_crashed", "The rule check did not answer all that was asked")
        answers |= {answer["piece"]: answer for answer in result["answers"]}
    findings = {}
    for one in asked:
        own = [answers[number] for number in sorted(pieces[one["rule_id"]])]
        found = [finding for answer in own for finding in answer["findings"]]
        if tallies := [answer["tally"] for answer in own if answer["tally"]]:
            # In the order of the pairs, after what concerns one part alone.
            found.sort(key=lambda f: f["parts"] if len(f.get("parts") or []) > 1 else [])
            if len(tallies) == len(own):  # A share that failed has none, and says so itself.
                found = whole_answer(found, tallies, one["check"], one.get("kinds"))
        none = [{"status": "not_checked", "reason": "The build has no part of this kind"}]
        findings[one["rule_id"]] = found or none
    return findings


def whole_answer(found: list[dict], tallies: list[dict], check: dict, kinds=None) -> list[dict]:
    """The findings of all pairs of parts, with one more about the pairs that share nothing."""
    pairs, limit = tallies[0]["pairs"], check["noise_mm3"]
    if not pairs:  # Nothing was compared, and that is no pass.
        reason = "There are no two parts to compare"
        return found or [{"status": "not_checked", "reason": reason}]
    compared, apart = (sum(t[key] for t in tallies) for key in ("compared", "apart"))
    most, unseen, denied = (max(t[key] for t in tallies) for key in ("most", "unseen", "denied"))
    reason = f"{compared + apart} of {pairs} pairs were looked at, the boxes of the "
    reason += f"others are apart; {apart} of those looked at do not touch"
    if kinds:
        reason = f"Each part of the kind {' or '.join(kinds)} with every other part: {reason}"
    if unseen:
        reason += f". An overlap less than {math.ceil(unseen * 10) / 10:g} mm deep or less "
        reason += f"than {WIDE:g} mm wide can be missed, and a bump of a surface between the "
        reason += "places where its distance from the triangles was measured"
    if denied > limit:
        reason += f". Lines find up to {denied:.0f} mm3 between two parts, within the error of "
        reason += "their triangles; the solids deny it"
    met = {"status": "met", "reason": reason, "value": most, "unit": "mm3", "limit": limit}
    return [*found, met]
