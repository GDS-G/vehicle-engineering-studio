# ADR-005: Build an executable foundation before a full monorepo

Status: reversible implementation decision under P17.1's small-task sequencing.

Start with src/ves modules and contracts/tests rather than empty apps and packages for every future
service. Extract these into the P17 monorepo layout when actual frontends/generator packs require
stable package boundaries. No product requirement, coordinate compatibility or milestone gate is
removed. Python lockfile covers actual dependencies; frontend/Rust locks arrive with their code.
This keeps M00–M03 progress inspectable while clearly retaining unimplemented milestones.
