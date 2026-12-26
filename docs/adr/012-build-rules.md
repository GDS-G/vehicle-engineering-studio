# ADR 012: Build rules that the studio stores and checks

Status: proposed. Work: VES-0038. Date: 2026-12-24.

## Decision

`docs/vehicle-build-rules.md` says how vehicles are built. `ves.buildrules` holds the same rules as data, checks
finished parts against them and keeps what a person adds or accepts. It reports. It never rejects a design, changes a
part or decides whether a build passes: `checks` of ADR 009 stays as it is.

## Rules

`src/ves/buildrules/rules.json` holds the public rules. A test compares ID, text, check and the mark (owner) with the page,
so neither can change alone. It also keeps the digest of every version, so a public rule cannot change under its old
version unnoticed. Somebody who replaces the digest as well gets past the test; the review of the change has to see that.

| Field | Meaning |
| --- | --- |
| `rule_id` | `T1`, `B3`; never used twice. Rules of the data folder have `L1`, `L2` and so on |
| `version` | A change of the rule makes a new version. The old ones are kept |
| `text`, `check_text` | As on the page |
| `decided_by` | `owner` or `team`. No names |
| `state` | `active`, `proposed`, `withdrawn` or `replaced` with `replaced_by` |
| `vehicle` | The ID of the only vehicle the rule is for, or null: every vehicle. Only for rules of the data folder |
| `replaces` | The public rule, with the version that the person has read, that this one counts instead of |
| `parts` | Roles of the parts it is about, such as `body`, `front-door`, `trunk-lid`. Empty: all |
| `check` | A kind from the list below with its limits, or null: a person looks |
| `limits_basis` | `decided` or `proposed`. A proposed limit is shown as such in every result |

A check is a kind from a fixed list with numbers. A rule can never bring code, a formula or a command.

## What is checked

A build is described by a `Subject`: its parts with role, STEP or BREP file and digest, and its named places. Every part
lies where it belongs in the vehicle. A place says where to look, such as an outline in one view, with its source. The vehicle
generator can fill in places from the blueprint. A part that was planned and is not in the build stands in `missing` with
the reason. S6 is then `not_met`, and what needs the part is `not_checked`, so a car without a body passes nothing. A place that the build could not state stands in
`left_out` with the reason, and each rule that looks at such places is `not_checked` there. For parts that were made in another way a person or an AI states them.
Without its place a rule is `not_checked`. Places are never guessed.
Nothing to look at is never a pass, for any kind of check: no such part, no pair, no place, nothing at the stated place, or a
part too small to look at gives `not_checked` with the reason. One test runs every kind like that, and a new kind has to join it.

The report says how many of the planned places were looked at, because "0 not met" also stands where nobody could measure.
`places` names them as `measured`, `partly` (something there stayed open) and `not_measured`, for each rule that is about
places and for the whole report. `open_places` has each one that is not measured in whole, with its parts and the reason. In the whole report a place counts as measured only if each rule that looks there could
measure it, and a place at which no rule looks yet is not measured. Rules about parts or pairs of parts have no such count.

| Rule | Kind | Measured | Needs |
| --- | --- | --- | --- |
| B2, B9 | `joint_width` | Gap between two parts along a stated line, every few millimetres; for B2 the parts may touch | The joint, stated by the build with both parts |
| B3 | `falls_between` | Height of the panel from the glass to the firewall, in several planes across the vehicle | Lines from the foot of the glass to the firewall |
| B4 | `ledge_width` | Width from the edge of the opening to where the metal leaves the plane of the ledge | Cuts across the ledge |
| B5 | `bends_one_way` | Direction of the bend along the edge seen from above, dents and kinks | A line drawn near the front edge of the roof |
| B6 | `free_opening` | Lines straight down through the opening that meet a part above a stated height; the trunk lid does not count. `not_checked` if no line meets a part at any depth | Trunk opening, height |
| B7 | `no_way_through` | Lines from the side that meet no part of the pillar | Outline of the pillar from the side, its parts |
| B8 | `hidden_by` | Places where the pillar is pressed in or out, against the outline of the closed doors | Pillar, door outlines |
| S1 | `seam_width` | Gap along the whole edge, with `measure_fit` | The part, those around it, its visible skin |
| S2 | `smooth_edge` | Dents and kinks along the edge, with `measure_fit` | The same |
| S4 | `sheet_thickness` | Thickness of the metal at places spread over the whole surface of a part | Nothing more |
| S5 | `no_shared_volume` | Shared volume of each pair whose boxes meet | Nothing more |
| S6 | `valid_solid` | One closed, valid solid for each part | Nothing more |
| S7 | `flush_seam` | Height and slope of the skin across the gap, against the skin of the part carried on to there | The same as S1 |
| S8 | `seam_depth` | Depth of the first surface below the skin, seen straight into the gap | The same as S1, and all other parts |
| S10 | `no_hollow` | Depth of the outer skin below straight lines on it, seen from five sides | Stated ridges, if any; their crest is no end of a line. Stated wheel arches |

S8 looks down the middle of the gap and at a quarter of its width to each side, because a flange can cover half of it. Any part
counts except a seal. A wall that leans across the gap is no surface behind it: what lies behind cannot be seen then, which is
`not_checked`, and so is a planned part that is missing, because it could lie there.

A line of S10 ends where the skin ends: at a window, a seam, a wheel arch. From the front and the rear, the round inner wall of
an arch looks like a hollow, so the build states each arch (`arch`: centre, radius, side). Only skin within 3 mm of that wall that faces its middle and not upward is left out, so a fold beside the arch still shows.
The report says how many places were left out at each arch. The parts of an arch together need
its wall over at least 120 of the 180 degrees above the middle of the wheel; if not, nothing is left out and the arch is `not_checked`. What only the outline of the whole vehicle
shows, such as the bend from the hood to the windshield, and what lies between steps or steep sides, such as
a groove or a sharp fold, is `not_checked`: only a drawing can tell whether it is meant. The outline goes straight
across a gap in the skin, such as the opening for the windshield: without its glass it would fall to the pillars beside it and show a wrong
bend. Up to 400 mm from such a gap, a bend beside it may lie 30 mm further along than in the outline, because it curves with the glass. On three
invented cars 30 mm was enough, and at 100 mm a real hollow was no longer `not_met`. The finding keeps its depth, and what sinks deeper than the
outline, or across it, stays `not_met`. A dent of 6 mm at the foot of a window is found, on the hood and in the bend. With the glass
there as a part, no gap is left and nothing is allowed for the curve of the bend yet. The straight way over a gap
in a skin that bulges can give the outline a shallow hollow of its own, up to about 11 mm. A dent near the limit there can then be `not_checked`
instead of `not_met`, still with its depth (2 of 38 tried). What lies more than 150 mm deep, or
where most ways out are blocked, is one `not_checked` for each part: it can be an open window or a deep fold. A hollow in
smooth skin is `not_met`. If a drawing shows it, it is accepted with the drawing as the reason. A part that others hide, or that could not be read, is `not_checked` too.

Parts that overlap in several places have a finding for each place, so that an accepted overlap cannot hide a new one.
The same goes for each wrong face of a part (S6, at most 20) and each stretch of a seam that is too narrow or too wide, with its length, and for each dent or kink of an
edge. A stretch that has grown by more than 50 mm is reported again. A stretch is known by its middle and
its length, because its worst place can jump to the other end after a tiny change.

S5 asks the kernel only about pairs that may meet. A pair is left out only if the boxes of both
parts are apart, and each box is proven to hold its part: from the poles, the axis and radius, or the outline. The boxes of the kernel are not
proven; they cut off bumps and the sides of tilted rings. Where nothing is proven the box is endless.
The boxes of the kernel are added to it as a second safety. Before that, both surfaces are covered with triangles, and
`near.py` looks for a proof that no two of them come near each other. How far the triangles lie off the surface is measured
on each face, in every piece between its knots, because the mesher can miss a narrow bump. A surface whose pieces cannot
be read gives no quick answer. The proof can fail for parts that are apart; then
the kernel looks as before. The time for each pair is in the log of the check, which `check_build` keeps as a file if asked.

The kernel's cut at times finds nothing shared although two parts overlap, and reports no error. So S5 never believes an
empty answer. `lines.py` runs lines 1 mm apart along X, Y and Z through the triangles of both parts and adds up where a line is in
both. Whether such a place lies in both is then asked of the solids themselves. If so, and the two volumes differ by more
than 10 percent, or the lines show more places than the kernel, the volume of the lines counts and the result says "about" with both. Where only a few lines meet an overlap, they are given more room. On an invented car the lines along X, Y and Z
agreed within 2 percent where the kernel found a third less. If the two looks contradict each other, or a surface is so uneven that an
overlap 1 mm deep could hide, the pair is `not_checked`. The solids are asked at several places of
each piece. What they do not confirm is a doubt with its place, unless all that the lines find for the pair stays below the limit of the
rule, or the error of the triangles explains it; then the result names it. The lines never replace a larger answer of the kernel if
the solids deny a part of what they find. The distance between triangles and surface is measured for each triangle, and
counts only where both surfaces come close to each other. A face without triangles is meshed alone, more finely.
Its triangles cover a face if only the sides along its edges belong to a single triangle; area is no measure, because a
narrow strip with round edges always loses some. Where there is a hole, or a triangle is more than 0.5 mm off, balls
surely hold the surface instead: each small piece lies within the hull of its own poles. They are about 0.5 mm wide, and wider only
if one face would need more than 150,000 of them. The balls only answer whether two parts
are apart. Lines do not see them, so what can hide from the lines follows from the whole distance of each triangle, also where the
surface is near it at that place, and a hole counts with its full size, also at its border. The distance is measured at places in each smooth piece of a surface. A
bump between these places can be missed, and the result says so. How deep and wide an overlap can be without being seen follows
from how far the triangles lie off the surface, and stands in the result.

S4 measures straight through the metal at up to 20,000 places. The rule names which roles are sheets, which are thicker and which are no
metal; a part of any other role is `not_checked`. Straight through a rim is the width of the sheet, so what looks too thick is measured again
on slanted lines all round. A wrong value counts if three places beside each other show it. Single ones can be where two sheets meet,
and the result says how many there were and how large an area can be missed. A single thin place is looked at again within 10 mm, because
a narrow strip has room for one place only. Where the line does not run square through both faces (more than 15 degrees off), it cuts off
the corner of a slanted rim if the metal goes on to one side only: that is no thin sheet. At a nick or a fold it goes on to two, and the place counts. Such places are left out and counted, and more than one percent of them is `not_checked`.
Where the rule is not met, the reason names the part, the worst value and its place, because an overview shows only the reason. For a body that is
too thick it adds that the vehicle generator cannot make thin sheet of it yet, so nobody takes a limit of the program for a fault of the design.

B2 and B9 look only at joints that the build states, and only between parts of the roles that the rule names. Touching and a gap of a set
width are two findings, so a mean of both cannot pass.

A kind of fault of the edge that the rules do not know is `not_checked`; left out, it would read as a good edge.
The same goes for each place where the round of an edge could not be read, however short, also beside a crease. Only a single place right at a sharp corner is a note.

S1 and S2 read the edge with `read_line` of `ves.cad`. It sees a bend along the wall of the part, so an edge that was cut
straight through a curved skin has no dent. A dent at a place without a wall is `not_checked`.
Pieces within 50 mm of a larger one count as one place with it, and one accepted deviation covers one finding. The doors
cannot be named as parts of a pillar.
For S2 an edge has a bend to the inside where it turns inward by 10 degrees or more within 300 mm. The generator counts the
bends of its plan in the same way. What is gentler is no bend, such as the rear edge of a hood. The kernel gives the most
that a stretch turns within 300 mm. Within half a degree of the border, a stretch is taken for a drawn bend, and without a drawn
one the edge is `not_checked`: the plan and the finished edge can lie on two sides of it.

The digest of a file is compared before the kernel reads the file again. A program that changes the file in between would
not be noticed; the studio runs on the user's own computer and accepts that.

The kernel runs in a worker process, as for `ves.generators.measure` and `ves.cad.fit`, and their measurements are used
where they fit. Lines through a part have a stated spacing. A hole smaller than that can be missed, so the spacing is part
of the result.

The measuring is cut into shares, and up to four processes work on them side by side. How it is cut depends on the
vehicle and the rules alone, never on the number of processes, so one process gives the same report as four. All rules
about one edge are in one share, because reading an edge takes the longest and serves them all. The pairs of parts are
divided only where there are many, because each share makes the triangles of all parts again. A process that fails ends
the check with an error, and so does a share that leaves one of its questions unanswered. The check reads the parts
itself and takes no measurement over from the build.

Known limit: on Windows the memory limit of the job (5 GiB) counts for all processes together. Whole invented cars
needed 2.0 to 2.3 GiB. A much larger vehicle could reach the limit, and then the check ends with an error.

All other rules are listed as `not_checked` with the reason, such as "needs the front view" or "a person looks".

## Result

One entry for each rule, and within it one finding for each place:

- `status`: `met`, `not_met` or `not_checked` with a `reason`. A rule is `met` only if every place it names was measured.
- `value`, `limit`, `unit`, `limits_basis`, `at_mm` (the worst place, in the frame of ADR 002), `parts` and `spacing_mm`.
- A value without a decided or proposed limit is reported, and the rule is `not_checked`: "no limit is decided".
- A rule lists at most 500 findings, the worst first. One more for each status says how many were left out.
- `accepted`: the accepted deviation that covers the finding. The status stays `not_met`.

The report holds the version and the text of each rule and the version of each accepted deviation, so an old report stays
readable after a rule changes. It also names the digest of each part and of the set of rules.

## Accepted deviations

For one vehicle and one rule: the place, the reason, `decided_by`, the date and the value that was accepted. It also keeps where the
fault was. If a later build is worse than that value, the fault lies elsewhere or more than 50 mm away, or the rule has a
new version, it is reported again. A fault without a value has to read the same, and if nothing says where it is, the
files of the parts have to be the same. A deviation has
versions like a rule. It can be withdrawn, not deleted. What an AI enters covers nothing until a person confirms it.
Who confirms a rule or a deviation names the version they have read.

## Adding a rule

A person's correction becomes a rule in the data folder, never in the repository: the writer refuses a folder inside a Git
checkout. What an AI adds is `proposed` until a person confirms it. A proposed rule is checked and shown as proposed.
A person can withdraw a rule of the data folder. It is then no longer checked or shown, and its number is not used again.
A rule keeps its kind of check; another kind is another rule.

A confirmed rule of the data folder can count instead of a public one, for its `parts` or for all. `counting` decides which
rule counts for a part, for the check and for the build: a rule for this vehicle, then a rule of the data folder for all,
then the public one, and on each level one with `parts` first. It never chooses between two confirmed rules of the same level
and the same parts; confirming the second is refused. The new rule has the same kind of check, so none is switched off. Checks that
look at several parts together (S5, S10, B6, B7) are replaced for all parts only, or the pairs between two groups would be left out.
A rule of S5's kind that replaces none can name its `parts`: then each pair with at least one of them counts, so "the frame shares
no volume with anything" looks at the frame and every other part.

One gap between two parts has one width. `seam_target` gives it to the build and to the check from the rules that count for the
two parts: the one with the higher rank, in the order above. Two of the same rank give the mean, with the smaller tolerance,
and the report names both. S1 measures each stretch of an edge against the width that counts beside the part that lies there.
The edge is measured once more with each group of parts alone to tell which one that is. Where it stays unclear and not
every width that could count is kept, the edge is `not_checked`.
A public rule that is replaced for everything in a build has no result; the other one says what it replaces. After a withdrawal it
counts again. An accepted deviation is a fault that a person lets pass and no value to build to.

To publish one, the owner of the page adds it there with a public ID, and the local rule becomes `replaced`.

Before a review is asked for, a new or changed check runs on whole invented cars (sedan, hatchback, van), and the pull
request gives every result that differs from before. Small test parts do not show a false alarm that needs a real body.

## Left to VES_Job_Engine

Storing local rules and deviations in the project store, REST, MCP and the window: list rules, add or confirm a rule, accept a
deviation, report of a build. This task gives them as values: a `Book` holds the local rules and deviations, and
`add_rule`, `change_rule`, `confirm_rule`, `replace_rule`, `withdraw_rule`, `accept` and `settle` return a new one. Each takes `by`, a person
or an AI; whoever offers access has to know which: the window is a person, MCP and the command line are an AI.
`decided_by` is kept as stated, not as proven. An AI with a shell or the token of the REST interface can get around this.
The functions never read the clock. A store that cannot read the newest version of an entry leaves out all its versions,
so that nothing withdrawn applies again. `load` and `save` keep a book in a file for use without the store.

## Order of work

1. Rules as data, the test against the page, results, deviations and local rules.
2. S5, S6, B6 and B7: they need the fewest places.
3. S1 and S2 with `measure_fit`; B3, B4 and B5.
4. B8, then the places that the vehicle generator can fill in.

Each check is proved on invented parts: one that keeps the rule, one that breaks it by a known amount, and one just inside
the limit.

## Open

| Question | Proposal |
| --- | --- |
| S1: tolerance of the 3 mm | 0.5 mm, as on the page, `proposed` |
| B4: how wide may the ledge be | The width is reported without a verdict. The pilot car gives a proposed limit once it is accepted |
| B3: what is short and steep | The same for length and angle. Only "falls all the way" is judged |
| S2, B5: what is smooth | The limits of `measure_fit`: no dent over 0.05 mm within 300 mm, no kink over 0.5 degrees |
