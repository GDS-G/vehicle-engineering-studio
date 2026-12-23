# Generator fixtures

Every number and name in this folder is invented for tests. Do not add data of a real or planned
vehicle here: this repository is public.

- `invented-*.json`: blueprints in the `ves.blueprint.v1` format, one per body type.
- `invented-source.json` and `invented-outlines.json`: input files for the importer.
- `invented-recipe.json`: the first steps of an earlier wagon body. The CAD kernel refused this
  correct shape by chance (`boolean_mismatch` at 1 point); kept as a case for VES-0022.
