# ADR-002: Units and frame

Status: implementation baseline from P17 section 3; consumer adapters unqualified.

Author in millimetres, kilograms, internal radians, right-handed X-forward/Y-left/Z-up.
Vehicle origin is ground midway between axle centers; rail may have a separately declared anchor.
No implicit scale. Future adapters convert once into their own explicit target frame and units.
There is no export operation in this foundation, so no consumer transform has been certified.
