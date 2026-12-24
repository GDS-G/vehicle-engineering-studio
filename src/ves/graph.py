"""Generation graph (schema 1.2): what must be regenerated, never where a part sits.

Dirty state is derived, not stored. Each node has a fingerprint over its generator, version,
parameters, the vehicle dimensions and materials it reads, and the fingerprints of its inputs.
A node is clean only when a finished build exists for its current fingerprint and its files exist.
"""

from __future__ import annotations

import hashlib
import heapq
import json
from collections.abc import Collection
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, StrictStr, model_validator

from ves.assembly import Contract, Finite, Slug, _unique

SpecField = Literal[
    "length_mm",
    "width_mm",
    "height_mm",
    "wheelbase_mm",
    "front_overhang_mm",
    "rear_overhang_mm",
    "track_mm",
    "rim_diameter_in",
    "front_track_mm",
    "rear_track_mm",
    "construction",
    "body_type",
    "tyre_diameter_mm",
    "tyre_width_mm",
]
SPEC_FIELDS_1_4 = {"front_track_mm", "rear_track_mm", "construction", "body_type"}
SPEC_FIELDS_1_5 = {"tyre_diameter_mm", "tyre_width_mm"}


class GraphNode(Contract):
    """One generation step. generator is a job type when the node is built by a job."""

    node_id: Slug
    kind: Slug
    generator: Slug
    generator_version: Annotated[str, Field(min_length=1, max_length=64)]
    parameters: Annotated[
        dict[Slug, StrictBool | StrictInt | Finite | StrictStr | None], Field(max_length=256)
    ] = Field(default_factory=dict)
    inputs: Annotated[list[Slug], Field(max_length=256)] = Field(default_factory=list)
    spec_fields: Annotated[list[SpecField], Field(max_length=14)] = Field(default_factory=list)
    material_ids: Annotated[list[UUID], Field(max_length=256)] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_unique(self):
        _unique(self.inputs, "node input")
        _unique(self.spec_fields, "spec field")
        _unique(self.material_ids, "material ID")
        return self

    def version(self) -> str:
        """The first schema version that can hold this node."""
        if not SPEC_FIELDS_1_5.isdisjoint(self.spec_fields):
            return "1.5"
        return "1.2" if SPEC_FIELDS_1_4.isdisjoint(self.spec_fields) else "1.4"


class NodeRef(Contract):
    node_id: Slug


class GenerationGraph(Contract):
    nodes: Annotated[list[GraphNode], Field(max_length=4096)] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_graph(self):
        _unique((n.node_id for n in self.nodes), "graph node")
        known = {n.node_id for n in self.nodes}
        for node in self.nodes:
            missing = [i for i in node.inputs if i not in known]
            if missing:
                raise ValueError(f"{node.node_id} has unknown inputs: {missing}")
        topological_order(self)
        return self


class GraphStatus(Contract):
    """All lists are topological, so dirty can be regenerated front to back.

    missing_outputs names the dirty nodes that were built but have lost an output file.
    """

    revision: int
    order: list[Slug]
    dirty: list[Slug]
    missing_outputs: list[Slug]


def topological_order(graph: GenerationGraph) -> list[str]:
    """Inputs before outputs. Ties break by node ID, so the order is reproducible."""
    waiting = {n.node_id: len(n.inputs) for n in graph.nodes}
    outputs: dict[str, list[str]] = {n.node_id: [] for n in graph.nodes}
    for node in graph.nodes:
        for source in node.inputs:
            outputs[source].append(node.node_id)
    ready = [node_id for node_id, count in waiting.items() if count == 0]
    heapq.heapify(ready)
    order = []
    while ready:
        node_id = heapq.heappop(ready)
        order.append(node_id)
        for target in outputs[node_id]:
            waiting[target] -= 1
            if waiting[target] == 0:
                heapq.heappush(ready, target)
    if len(order) != len(waiting):
        stuck = sorted(n for n, count in waiting.items() if count)
        raise ValueError(f"Generation graph contains a cycle involving {stuck}")
    return order


def fingerprints(graph: GenerationGraph, vehicle_spec=None, materials=()) -> dict[str, str]:
    """Node ID to digest, in topological order. Renaming a material does not change it."""
    nodes = {n.node_id: n for n in graph.nodes}
    paints = {m.material_id: m.model_dump(mode="json", exclude={"slug"}) for m in materials}
    result: dict[str, str] = {}
    for node_id in topological_order(graph):
        node = nodes[node_id]
        content = {
            "node_id": node_id,
            "kind": node.kind,
            "generator": node.generator,
            "generator_version": node.generator_version,
            "parameters": node.parameters,
            "inputs": {source: result[source] for source in node.inputs},
            "spec": {name: getattr(vehicle_spec, name, None) for name in node.spec_fields},
            "materials": {str(m): paints.get(m) for m in node.material_ids},
        }
        encoded = json.dumps(content, sort_keys=True, separators=(",", ":"), allow_nan=False)
        result[node_id] = hashlib.sha256(encoded.encode()).hexdigest()
    return result


def dirty_nodes(prints: dict[str, str], built: Collection[str]) -> list[str]:
    """Nodes with no finished build for their current fingerprint, still in topological order."""
    return [node_id for node_id, digest in prints.items() if digest not in built]
