# ADR 009: Build a vehicle from a project

Status: proposed. Work: VES-0036. Date: 2026-12-23. The generator side belongs to VES-0026.

## Decision

The job type `vehicle-build` builds the vehicle of one saved revision and checks it. It takes no
parameters: the sizes and outlines of that revision are the whole input. It never changes the project,
and its result is not part of the assembly.

The generator owns everything about vehicles: it turns a project into a blueprint, says what is missing or
assumed, builds, checks and writes the report and its summary. `src/ves/vehicle_job.py` only connects it to
the store, and nothing else may repeat its rules. The module `ves.generators.vehicle` must offer:

| Function | Returns |
| --- | --- |
| `project_blueprint(spec, outlines, slug)` | The blueprint, with its `purpose` |
| `quick_check(blueprint, plan)` | `buildable`, `missing`, `assumptions`, `assumptions_complete`, `conflicts`, `left_out`. No CAD kernel |
| `unsuitable_folder(purpose, folder)` | A sentence, or None |
| `build_vehicle(blueprint, output, timeout_s, progress)` | The report, also when a part or a check fails |
| `summary(report)` | At most 256 KB, with `result`, `parts` and `files` |

These functions refuse with `GeneratorError(code, message)` from `ves.generators.build` and with nothing
else. The code and message then reach the person: as a 422 answer of the check or the submission, or as the
error of the job. Any other exception is a defect: a 500 answer, or `worker_crashed`.

Without that module, `ves capabilities` shows the job type as not available and says why.

## A failed check is not a failed job

| Job status | `checks` | Meaning | Files |
| --- | --- | --- | --- |
| `succeeded` | `pass` | Built, and every check passed | All |
| `succeeded` | `incomplete` | What was built passed, but something is left out | What was built |
| `succeeded` | `fail` | A check failed or a part could not be built | What was built |
| `failed` | absent | The build broke or ran out of time; see `error` | None |

Only `pass` may be shown as passed. `checks` is the `result` of the summary. Other job types do not have it.
A summary with another result, or one that names a file that is not there, fails the job.

## Quality concerns

The summary can have a list `concerns`: places for a person to look at. Each entry is a `VehicleConcern` of
the contract. `unclear` is a place that was built with a marked assumption, `design` a flaw of the design
itself. The generator writes the entries, and `shortened.concerns` says how many it left out, as for the
other lists. Concerns never change `checks`, and the job does not check them, so an entry of the wrong form
does not lose a finished build. Two things still do, as anywhere in the summary: a number that is not finite
(`worker_crashed`) and more than 256 KB (`report_limit`). The generator must prevent both. `box_mm` is in the project frame of ADR 002. The studio window cuts the pictures of the
drawing and the model itself: there are no picture files, and no drawing leaves the project.

`severity` is `high` for what a person should look at first and `low` for the rest; null means not judged. The
generator decides: every flaw of the design is high, and so is a place that can be more than 50 mm off.
`outline` names the outline that a concern comes from. A conflict that is also a concern has an `id`, and the
concern gives it as `conflict`, so that the window shows it once.

`GET /v1/jobs/{id}/concerns`, the MCP tool `list_concerns` and `ves concerns` give only this list, high ones
first, without the rest of the report. `not_listed` counts what the shortened report left out and entries
that cannot be read. A build that has not succeeded gives an empty list and its status.

An AI client can add a concern to a finished build with the MCP tool `add_concern`. It stands in the list
`added`, apart from those of the report, and changes no check. Only a person can close it, in the studio
window, with the version that they read. Nothing is deleted: a closed concern stays in the list.

## Before the build

`GET /v1/projects/{id}/vehicle-check?revision=N`, the MCP tool `check_vehicle` and `ves vehicle-check` answer
what a build would lack or assume, without a job. The quick answer has `complete: false`, because planning
finds more. `plan=true` plans as well and can take several seconds.

Something `missing` does not always stop a build. Without the tyre sizes of schema 1.5 the generator leaves out
what needs them, such as the wheel openings, and the result is `incomplete`. It never assumes them. Only
`buildable` says whether a build can start.

The app reports flaws of a design and does not reject it. Only input from which nothing can be built is
refused. Since schema 1.5 a project can therefore hold a length that is not wheelbase plus overhangs, or a
track wider than the vehicle. The generator reports each as a conflict that names both numbers. Length and
wheelbase stay, and the overhangs give way, in the ratio of the side outline if there is one. A wheelbase that
is not shorter than the length, or a tyre that is not larger than its rim, is still refused.

Submitting asks the same quick question, before it takes the write lock of the store, and refuses a job that can only fail: `nothing_to_build`, or
`unsuitable_folder` when drawings of a real vehicle would end up inside a Git checkout.

## Build rules

A build gets every rule of the data folder as it is when the job is submitted, so a later change does not
reach a waiting job. Only confirmed rules count, and `ves.buildrules.rules.counting` alone decides which one
counts for a part. `report.rules_given` lists the confirmed rules with their versions. That the generator got
them does not say that it used each one: that is in its own `rules_used` and `rules_not_followed`. A
generator that cannot take rules yet builds with its fixed sizes. The build then says so: `rules_given` and
`rules_used` are empty, and `rules_not_followed` names each confirmed rule of the data folder with that reason.
Two rules that contradict each other end the build with `rules_contradict`. An accepted deviation is never a
value to build to.

The store keeps with each version of a rule or deviation who made it (`by`: person or ai) and the way in (`way`:
api, mcp, cli, or code for a script that uses the store itself, past the window). The service sets both; a
client cannot. api means the token of the service, which the window holds. Entries from before this say
nothing about the way, and that is never filled in. The list of rules names both for the last 20 versions of each
rule (`history`), with null for not recorded. It is a trace and no proof: a script on the same computer can
write anything into the store.

## Limits

- 1800 s unless the request says otherwise (at most 3600 s), 64 MiB for each file, and 5 GiB of memory (ADR 007). The parts are
  built one after the other. One real build of an invented sedan took 178 s, its largest process 637 MiB and
  its files 18 MB (Linux, 4 cores, 2026-12-24, with the generator of pull request 123).
- A graph node cannot run this job, because its fingerprint does not cover the outlines.

## Progress

The generator calls `progress(step, done, total)` before each step, for example `("Building the body", 1, 4)`.
A running job then has `progress` with these three values in REST, MCP and the command line. Steps differ in
length, so show the step and the count, not a percentage of the time. The worker writes it to its work
folder, not to the store, so it needs no store version and disappears with the attempt. Any job type may
report it through `JobContext.progress`.
