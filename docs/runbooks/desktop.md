# Desktop studio

The studio in `apps/desktop` shows and edits a project through the VES API. It draws placeholder
solids from part bounds. It does not show CAD or mesh geometry yet.

## Start it in a browser

You need Python 3.12 with uv, and Node 22.12 or later. From the repository root:

```
uv sync --locked
cd apps/desktop
npm ci
npm run studio
```

Open http://127.0.0.1:5173. Create a project, then choose **Load synthetic sample**. The sample is
made-up boxes for trying the tool, not a vehicle design. One wheel is seated 4 mm off on purpose, so
the findings list has something to fix.

Without `--data-dir` or `VES_DATA_DIR`, projects are stored in the same folder as those of the desktop
window, for example `%APPDATA%\studio.ves.desktop\projects` on Windows. If an older build left projects in
`Build/projects`, the studio goes on using them and says so at the start. [backup.md](backup.md) explains how to
change over. The studio prints the folder that it uses.

Options go after `--`: `npm run studio -- --port 5200 --data-dir D:\ves-data`. Add `--preview` to serve the last
`npm run build` instead of the live source.

## Start it as a desktop app

You also need Rust through [rustup](https://rustup.rs/), which installs the version pinned in
`apps/desktop/rust-toolchain.toml`, and the [Tauri system packages](https://tauri.app/start/prerequisites/).
On Ubuntu 24.04 those are `libwebkit2gtk-4.1-dev librsvg2-dev libxdo-dev`. In `apps/desktop`:

```
npm run tauri -- dev
npm run tauri -- build --debug --no-bundle
```

The second command writes `src-tauri/target/debug/ves-desktop`. The app runs the Python service from
this repository's `.venv`. Set `VES_REPO`, `VES_PYTHON` or `VES_DATA_DIR` to override the paths. There
is no installer. Bundling the Python service belongs to M12-01.

## First steps

The start page explains the way to a first body in three steps: sizes, drawings, build. It is open until there is a
project, then closed. **Open a sample car** makes a project with invented sizes and outlines, so a build can start
at once. If an answer is lost, pressing it again goes on where it stopped and makes nothing twice.

The sizes of the sample are sent last. A sample that was not finished has none, so it cannot be built.

A project without parts points to its next step: the sizes if it has only outlines, the side view if it has only
sizes, and the **Build** tab after that. While the vehicle is built, the view says so. The finished vehicle then appears
by itself, if the view is still empty. Otherwise press **Show in view** in the Build tab.

## Keys

| Key | Action |
| --- | --- |
| 0 to 6 | Iso, front, rear, left, right, top and under views |
| P | Switch perspective and orthographic |
| F | Fit the selection, or everything |
| H, Shift+H | Hide the selection, show everything |
| I | Isolate the selection |
| M | Measure |
| D | Open or close the drawing panel |
| Esc | Leave measuring, marking or the outline, or clear the selection |
| Arrows, + and − in the view | Orbit and zoom, or pan while a drawing is shown |
| Ctrl+Z, Ctrl+Y | Undo and redo while the outline is edited |
| Arrows in the tree | Move, open and close |
| Up, Down in a position field | Change by 1 mm, or 10 mm with Shift |

## Compare with a drawing

1. Press **Drawing**, choose Front, Rear, Left, Right, Top or Under, and load a PNG, JPEG or WebP file. Each
   view has its own drawing.
2. Press **Mark points** and click two points that are a known distance apart, such as the wheel centres. You
   can also type their pixels, counted from the top left.
3. Type the real distance and press **Set scale**.
4. Type where point A belongs in millimetres, or press **Pick on model** and click it.

| View | The nose points |
| --- | --- |
| Front | towards you |
| Rear | away from you |
| Left | left |
| Right | right |
| Top, Under | up |

If you have only one side drawing, use Left when its nose is on the left and Right when it is on the right.
Use **Turn 90° left** for a top or underside drawing with the nose on a side.

The panel says so until the drawing is to scale and in position. Put the drawing behind or over the model and
set its opacity. While it is shown, the view cannot rotate and Explode stays at 0.

## Keep drawings with the project

The project keeps a drawing as soon as you load it: the picture file with its name, scale and position. When you open
the project again, each view has its drawing. The two marked points are not kept, only the scale they gave.

- The line under the file name says whether the drawing is kept. After a move or a turn it is saved by itself.
- **Remove** takes the drawing out of the view. The project still has it, under **Kept, but in no view**. **Use here**
  puts it into the view you look at, and **Delete** removes its file after a question. An outline that was traced from it
  stays.
- If another window has changed the drawing of the view, the panel asks which one to keep.
- **AI may see the drawings of this project** is off at first. A picture that an AI reads goes to the company that runs
  that AI. Without it, an AI can still see the size, the dates and the use of a drawing, and can delete unused ones.
- Drawings are not kept if the project folder is inside a Git checkout, so that none is published by mistake. The panel
  says so, and everything else works as before.

**Settings and disk space** on the start page has the choice for all projects: keep a drawing **As soon as I load it**, or
**Only when I press "Keep with project"**. With the second one, a drawing stays in the window until you press the button.
Below it stands how much space everything takes. The clean-up lists the drawings that nothing uses: no view, no outline
of any revision, and not in the last 24 hours. It deletes only what the list shows and nothing has used since. Deleted
drawings cannot be brought back, but an earlier backup still has them. See [ADR-011](../adr/011-kept-drawings.md).

**Back up all projects** in the same place asks where to save and then writes one file with all projects, their
drawings and built files. It is the `ves backup` of [backup.md](backup.md): it reads the file again before it says
**Saved and checked** with the full path, and it never replaces a file. If something on the disk is damaged or
missing, it saves nothing, lists what, and offers to save everything else. You can go on working meanwhile. The window
says in every view how it ended. If a file with the name exists, choose another name, even if Windows offers to
replace it. If you close the window meanwhile, the backup still gets finished, but nothing tells you whether it went
well. The browser studio has no such button. On Linux, where only developers run the window, the file goes to
Downloads without a question.

**Restore a backup** reads and checks a whole backup first. Then the window says how many projects are in it and how
many the studio has now, and nothing changes until you press **Restore**. The backup takes the place of all projects,
settings and build rules. The two are never joined. The projects from before stay on this disk in a folder such as
`projects before 2026-12-25 15.30`, and the window shows its full path. VES never deletes that folder. To see those
projects again, close the window and exchange the names of the two folders.

- Jobs must have ended first. Cancel a waiting or running job in the Jobs tab of its project.
- It also works if the present projects are damaged, or the service cannot open them. The window then says that nobody
  can tell whether a job still runs. The damaged folder is kept as it is.
- Stop other programs that use the projects, such as an AI connection or `ves` commands. Windows refuses the change
  while one has a file open.
- If anything fails, or the window or the computer stops halfway, the projects from before are in place again, at the
  latest at the next start. The window counts them before it says that they are as before.
- While one window restores, a second one that starts then waits for its turn and says so.
- If the list of projects is empty and a restore has kept earlier projects, the start page names their folders.
- On Linux the button takes the newest `.zip` in Downloads.

What is on the disk at each point of a restore, and what the next start or the next press of **Restore** does. The work
folder is `projects.restoring`. Its note `before` names the folder that keeps the projects from before.

| Point | On the disk | At the next start | If **Restore** is pressed again |
|---|---|---|---|
| The backup is read and checked | nothing new | opens the projects | reads the file anew |
| It is being unpacked | work folder without a note | opens the projects, removes the work folder | empties the work folder and begins anew |
| The note is written | note, and nothing has moved | the same, once the projects were read | the same |
| The present projects got their new name | note, `projects before ...`, no `projects` | gives them their name back first | gives them their name back, says so, and stops |
| The restored ones are in place, but were not counted | note, `projects before ...`, `projects` | moves the restored ones into the work folder, then the same | the same |
| Another program holds a folder that must get its name back | as in the two rows above | starts no service, makes no empty store, and names the folder | says the same and changes nothing |
| They are back, but cannot be read | note, `projects` | tries to read them again, and keeps the note | restores, if the person agrees. The new note replaces the old one in one step |
| The folder that the note names is gone, and so is `projects` | note | starts no service and says what to do | the same |
| The restored projects were counted | no note, `projects before ...`, `projects` | opens the restored projects, removes the work folder | a new restore |

The note goes only after the projects in place were read. The tests in `restore.rs` stop a restore before each of its
changes, and the way back before each of its own. The window test does the main ones with the real service.

**What an AI looked at, and what was deleted** in the same place lists the last 100 entries, newest first: who, what, which
project, when and how large. The list never holds a picture.

## Trace the side outline

1. In the Left or Right view, set the scale and the position of a drawing as above.
2. Press **Trace outline** and click along the edge of the body. Zoom in for better accuracy; dragging beside a
   point still moves the view.
3. Click the first point again, or press **Close line**.
4. Mark each point where the line turns sharply as a **Corner**. The line is smooth everywhere else.

To correct the outline, drag a point or type its X and Z. Double-click the line to add a point. **Undo** takes
back up to 200 steps, and one drag is one step. Points are millimetres in the project's own frame: X forward
from the middle between the axles, Z up from the ground. The Left and Right views edit the same outline.

While the view has the focus and the outline is edited:

| Key | Action |
| --- | --- |
| [ and ] | Previous and next point |
| Arrows | Move the selected point by 1 mm, or 10 mm with Shift |
| C | Corner on or off |
| Delete | Delete the point |
| Enter | Close the line |

**Add point** needs no mouse: it adds a point that you can then move or type.

A smooth line can go past your outermost point, by up to 44 mm on an invented rounded box with 12 points. When
that is more than 2 mm at the nose, tail, top or bottom, the panel says so and marks the place. **Add point at
the nose** puts a point on the line there; then drag it onto the edge in the drawing. Checks inside the outline,
such as between hood and windshield, are yours.

If the vehicle specification has a length or height, the panel compares it with the outline. A difference of
more than 1 percent is marked and often means a wrong scale or position. Height counts from the ground.

The panel names a line that crosses itself, or two points in the same place.

If you scale, turn or move the drawing later, the points that were placed on it before keep their millimetres. The
panel says how many there are. **Move them with the drawing** puts them back on the same spots of the picture.
**Keep the millimetres** leaves them. Points placed since then, points from the other view's drawing and points
whose X or Z was typed stay where they are. A point that you only nudged with the arrow keys still counts as
placed before, so it moves too.

### Plan outline

The Top and Under views edit a second outline, the shape of the body from above. It works like the side outline,
with these differences:

- Trace the **left half** only, from the middle of the nose to the middle of the tail. The panel says on which side
  of the view it is. The other half is drawn as a thin mirrored line, so you can see whether the drawing sits in the
  middle.
- Click the last point again, or press **Finish line**, to finish. **Continue line** goes on after the last point.
- A click within 20 mm of the centre plane counts as on it.
- Each place along the vehicle has one width, so the line may not turn back. For a flat nose, start at its left end.
- You can also trace from tail to nose. The studio turns the line round when it saves it.
- The smooth line is cut at the X of its points, as in the generator. The panel names a line that swings more than
  100 mm past two points, or more than 10 mm across the centre plane.
- The panel compares length and width with the vehicle specification.

### Front and rear outline

The Front and Rear views each have an outline of their own, the shape of the body as seen from there. It is open like
the plan outline, with these differences:

- Trace the **left half** only, from the lower edge of the side up to the middle of the roof, or the other way round.
  The left side of the vehicle is on the **right** of the Front view and on the **left** of the Rear view. The panel says
  so, and names a point on the wrong half. The studio saves the line from bottom to top.
- Leave out the **mirrors**. The written width is without them, and the panel compares both.
- Leave out the **underside**, flat or gently rising. A build can leave out the whole body if the line begins with about
  130 mm of it or more. The panel warns from 100 mm on. A line that ends more than 100 mm beside the middle of the roof gets a warning too.
- Without a saved front outline, a build sets the width of the body by the rear outline. With one, the front outline
  counts, and the build only measures how far the body is from the rear one. The roof keeps to a section, if the project
  has one.
- No build makes a tailgate from the rear outline yet.

### Openings

An opening is a hole in the body: a window, a door opening, a grille, a lamp, the engine bay or the trunk. Trace it in
the view that shows it best, in any of the six.

1. Set the scale and the position of the drawing as above, and press **Add opening** under **Lines in this view**.
2. Give it a name in small letters and numbers. The name is only a label. A build decides by view and place what the
   opening is.
3. Press **Trace opening**, click along its edge and close the line. Points and corners work as in the side outline.
4. Press **Save opening**. Each save is one revision, as for the outlines.

Press a line in the list to edit it. The others stay in the view as thin lines. A view can have any number of
openings, and you can start the next one before the last is saved.

| View | What a build does with it |
| --- | --- |
| Left, Right | Cuts through both sides, so draw it once |
| Front, Rear | Cuts the glass above hood or trunk, and the nose or tail below it |
| Top, Under | Cuts only the skin, to show the engine bay or the trunk |

An opening in the front, the rear or the plan may lie across the middle. If it lies on one side only, a build cuts the
same one on the other side, and the view shows it thin. A half that ends in the middle stands for both halves. Its ends
may lie up to 10 mm beside the middle. If a point of a half lies further past it, the panel names it: set its Y to 0, or
a build makes the opening too narrow.

**Delete opening** clears it in the window, and **Remove from project** then removes it there. Until you choose another
line, **Undo** brings it back.

### Panel lines

A panel line is the gap between two parts of the body, such as the edge of a door or the hood. It does not cut the
body. A build does not use panel lines yet; they are kept with the project.

1. Press **Add panel line**, and choose the **Part** it belongs to. **Trunk or tailgate** counts for both. On a car
   with two doors, each door is a front door. A name that you did not type follows the part.
2. Trace the **middle of the gap**. The width of the gap is not part of the line.
3. Click the last point again, or press **Finish line**, for a line that ends at another edge. Click the first point,
   or press **Close line**, for one that goes all the way round. **Continue line** goes on after the last point.
4. Press **Save line**.

Doors are drawn from the side, hood and trunk from the side or above, and bumpers from any side that shows them. From
above, the front and the rear, trace the **left half** only. The other half is its mirror image and is drawn thin.
Draw one line for each part in a view. The panel names a second one, and you can still save it.

### Size and tilt of the drawing

With every outline the studio saves the width and height of its picture in pixels. **Tilt** is how many degrees
the drawing looks down on the vehicle, or up if it is below zero, and **±** how far off that may be. Leave them empty
if you do not know: empty is never taken as zero. The tilt belongs to the picture, so it is dropped when the outline is
traced on another one.

What another tool saved with an outline stays when you edit it. Only the accuracy of a line is dropped once the line
itself changes.

A project with a front or rear outline, with a panel line that names its part or is closed, or with the size or tilt of a
drawing, needs this version of the program or a later one. Older versions cannot open it.

### Save an outline

Press **Save outline** once the line is finished and nothing is wrong with it. Each save is one new revision, and
the outline keeps its ID. Nothing is saved without that press: **Not saved** stands beside the title until then, and
**All projects**, the Back button and a browser that closes the tab ask first. The desktop app's own window does not
ask.

- The project keeps the points, the corners, and where the drawing lay. An outline names its picture only by a
  digest. Load the same file again, and it goes back to its scale and position by itself.
- If all points come from one place of one drawing, that place is saved. Otherwise the project names no drawing.
- After a restart, the points you had typed count as placed on the drawing too, so **Move them with the drawing**
  moves them as well.
- A plan outline is kept from nose to tail and a front or rear outline from bottom to top, whichever way you traced it.
- **Clear outline** clears it in the window only. **Remove from project** then removes it there too.
- If somebody else saved another version while you changed yours, the panel asks which one to use. **Use the saved
  version** can be undone. **Keep mine** lets you save over it.
- If somebody else removed the outline, the panel says so and keeps your line. **Keep mine** then saves it as a new
  outline, and never over another one.
- If no answer arrives, press **Save outline** again. That cannot save it twice.
- An earlier revision shows the outline as it was then. You can edit only in the latest revision.
- The studio edits one side, one plan, one front and one rear outline: the first ones in the project with the use
  `silhouette`. It stays with that one, and names it if the project has more.

The curve is the one the generator uses, `chords()` between corners. The points decide how well it fits: on an
invented arch 4.2 m long and 1.15 m high, 17 evenly spread points leave 1.4 mm between the points. Traced by a
program that clicks exactly, on a drawing with 4 mm per pixel, the whole outline was within 2.4 mm. A person adds
their own error.

## Vehicle sizes

Select no part, then press **Set sizes** or **Edit sizes** under **Vehicle specification** in the inspector.

- The written sizes apply, and drawings are fitted to them. A finished outline shows its size below the written one,
  with the difference. The form does not suggest replacing a written size.
- An empty size is unknown and needs a reason. If an outline has that size, **Use** takes it, rounded to 1 mm. If three
  of the four lengths are known, **Use** takes the fourth.
- **Body type** and **Construction** stay **Not chosen** until you choose them, and need no reason.
- Front and rear track are separate. An older project with one track shows it at both, and keeps it as one until you
  change either.
- **Where the sizes come from** is one text for all sizes. A size taken with **Use** adds a sentence there, and
  typing another size removes that sentence again.
- **Tyre diameter** and **Tyre width** may stay empty without a reason. The form says what a build then leaves out.
- A length that differs from wheelbase plus overhangs by more than 1 mm, or a track wider than the vehicle, gets a
  warning with both numbers. You can save it like this. A smaller difference is only rounding.
- Two contradictions must be solved before you can save: a wheelbase that is not shorter than the length, and a tyre
  that is not larger than its rim.
- **Save sizes** or Enter saves everything as one revision. Typed sizes stay while you select parts. Leaving the
  project asks first, except when you close the desktop app's own window.
- If somebody else changed the sizes in the meantime, **Put my changes on them** keeps their other changes
  and their text on where the sizes come from. The form names what both of you changed; there yours counts.

## Build a vehicle

The **Build** tab turns the saved outlines and vehicle sizes into parts. It needs a service that has the `vehicle-build` job.
Without it, the tab says so.

1. Open the **Build** tab. It lists what is missing, where views and sizes disagree, and what will be assumed.
   **Go to input** leads to the field or the view. This check is quick and looks only
   at the plan. Whether the body holds shows only during the build, and the tab says so.
2. Save your outlines and sizes. A build uses only what is saved.
3. Press **Build revision N**. It takes several minutes, on a slow computer up to an hour, and you can go on working. A
   message tells how it ended, whatever the view shows.
   A build that runs out of time normally ends itself shortly before its limit. It then keeps the finished parts, names
   them, and says of the others that they took too long. If the limit stops it from outside, nothing is kept.
4. The result lists each part with its checks, then the difference from the drawings in each view. A build with a failed
   check still has its files, and is marked. Every build is a PRELIMINARY TEST.
   **Unclear in the drawing** lists what was built with an assumption, and **Design notes** lists flaws in the design,
   such as a tyre that touches the arch. Neither stops a build or changes whether it passed. Each entry says how large it
   is and where, as far as the build knows, and shows the place in your drawing and in the model. For that, show the
   build in the view, and have the drawing in its view with its scale and position. When the build names the part of the
   drawing itself, the drawing alone is enough.
   **Show the place** turns the view there and marks it with a box. **Remove the mark** takes the box away.
5. **Show in view** puts the built parts in the tree and the view in place of the project's. Nothing in the project
   changes. **Show project** goes back.
6. **Save** writes a file. The desktop app uses your Downloads folder and shows the full path. It never overwrites a
   file, and adds a number instead. A browser downloads the file as usual.
   Files of other jobs are saved in the **Jobs** tab, under **Save files** in the job's row.

If the build could not make a planned part, the window says **Not complete** and lists the **Missing parts** on top, each
with its reason, and then the finished ones. It can name only the parts that the report of the build names. Below them stand the build rules
that could not be checked because of that. Fewer faults in such a build do not mean a better vehicle.

**Noted by an AI** lists what an AI client added to a build. It stands apart from what the studio found, and the studio did
not check it. Only you can **Close** a note, with a reason if you like. Closed notes stay in a list below.

The build also names the rules that shaped it. Most rules cannot shape a build: they say how the finished car must be, and the
check below looks at them. They stand in a closed list, and so do rules that had no effect for another reason. A rule that you
added yourself and that had no effect is named openly, with the reason. A rule in plain words, without numbers, is measured by
nothing: a person has to look. If the build does not say this, or if something cannot be read, the window says so.

### Check the build rules

**Check the build rules** below a finished build compares its parts with the rules of how vehicles are built. The report
lists what is **Not met** first, with the size of each deviation and its place. **Show the place** marks it on the model while
the view shows that build. Then follow the rules that were not checked, each with its reason, and those that
are met. A rule that is not met stops nothing.

**Accept for this vehicle** needs a reason. It holds for that place and that size: if a later build is worse, or the rule
changes, it is reported again. The next check counts it, and **Withdraw** ends it. What an AI proposes to accept counts only
after you press **Confirm**. After a withdrawal the rule stands under **Not met** again at once.

If a part is missing, the report names it first. Every rule that needs the part stands under **Not checked, because a part is
missing**, also if everything that was built meets it. Such a rule never counts as met. This also holds when only the
build says that the part is missing and the check did not notice it. In doubt the window counts a rule as not checked.

A rule about places, such as the seams of the doors, says how many of them were measured. If some were not, it stands under
**Only partly checked** and never under **Met**. **Places still to measure** names each one with its reason.

The rules themselves are on the start page, under **Build rules**. You can add your own; they stay on this computer and hold
for all projects. A rule of yours is not measured by the studio: reports list it for a person to look at. Rules that an AI proposes
stand on top until you confirm or reject them. If a rule is new or changes while you read the list, press **I have read it**
before you can decide. The buttons also rest for a moment when the list moves, so that a double click cannot decide twice.
A proposal can switch off a public rule, for example for the doors only. The list says so and shows both texts before you confirm. Once you confirm it, it
counts for all vehicles, and if you withdraw it, the old rule applies again. A rule can also count for one vehicle
only. You choose that when you add it, and it cannot change later. The public rules can only be read here.

**History** below a rule of your own lists its last 20 versions: when, by a person or an AI, and in which way. "Not recorded"
means that the studio did not note it then. The list is a trace and no proof, because a script on this computer can write anything
there.

## Start a job

1. Open the **Jobs** tab and press **New job**.
2. Choose the job. **Build CAD part** needs a recipe file such as `fixtures/cad/box.json`. **Export to GLB**
   takes two tolerances; smaller values give smoother surfaces and larger files.
3. Check the **Time limit**. For these jobs it starts at 10 minutes, or higher if the service gives the job more, and can
   be up to 60 minutes. A vehicle build and a check of the rules have limits of their own, which the service sets.
4. Press **Start job**. The list shows its progress, and **Cancel** stops it.

A job that reaches its time limit says so, and offers to try again with twice the time.

A finished recipe defines a part but does not place it. **Place at origin** puts one copy at the vehicle origin
so that you can see it, and fits the view. That is a placement for viewing, not a fitted position.

Jobs run on the latest revision, without unsaved moves. The service checks every setting. If no answer
arrives, **Check again** sends the same request, which cannot start the job twice. A job marked as not
available needs tools that this computer lacks: run `uv sync --locked --extra cad` for CAD parts, and see
[blender.md](blender.md) for exports.

## Show an export

Press **Show in view** on a finished **Export to GLB** job. The exported shapes replace the placeholder solids
until you press **Show placeholders**.

- The note in the view names the exported revision and says if the project has changed since. Parts are always
  placed as in the revision that the window shows.
- **PRELIMINARY TEST** appears when the export contains parts that use values from drawings that are not final.
- A part that is not in the export, or whose definition has changed since, stays a see-through placeholder.
- Selecting, hiding, measuring, Explode and drawings work on the exported shapes too. Curved surfaces are made of
  flat facets within the export's tolerance, so measurements on them are approximate.

The file is kept in memory and is not written to disk. A file that is damaged, or that has images, links to other
files, or shapes that are not in the exported revision, is refused with a reason, and the placeholders stay.

## How edits behave

- Typing a position only previews it. **Apply move** sends one `attach_component` command with the
  revision you were looking at.
- If the project changed first, the API refuses the command. The studio loads the new revision, shows
  both positions, and waits for you to apply again or discard.
- If no answer arrives, **Check again** resends the same command with the same key. It cannot apply
  twice.
- Hide, isolate, explode and measure affect this window only. Nothing is written.
- An older revision opens read-only.

## Security

Both launchers start the API on a random local port with a new token each time. The page never
receives the token: the Vite proxy or the Rust shell adds it. The API stops when its launcher exits,
even after a crash.

In browser mode, any program on the same computer can use the proxy port while the studio runs. The
proxy refuses requests from other websites. Use the desktop app on a shared computer.

## Checks

```
uv sync --locked --extra cad
npm test
npm run build
npm run e2e
```

The browser tests build real CAD parts, so they need the `cad` extra. They run the last build, so run
`npm run build` after every change. One test makes a real export and is skipped unless `VES_BLENDER_PATH` and
`VES_GLTF_VALIDATOR_PATH` are set; see [blender.md](blender.md). CI runs it on Linux.

`npm run build` fails if `src/contracts.gen.ts` no longer matches `contracts/foundation-v1.json`. Run
`npm run types` after a contract change. If Playwright has no browser, run
`npx playwright install chromium`, or set `VES_CHROMIUM` to an existing executable.

`npm run native:build` and then `npm run native:smoke` test the real desktop window on Linux and Windows.
Linux also needs `webkit2gtk-driver`, a display or `xvfb-run`, and
`cargo install tauri-driver --version 2.2.0 --locked`. On Windows this test build opens debugging port 9222,
which lets any program on the computer control its window. Use it only for this test.
It is in `src-tauri/target/window-test`, apart from the normal build.

## Files left by failed jobs

A job that failed keeps its request, its log and what it had made so far, so that the cause can be found. The request
can hold a copy of the project. The start page shows below the projects how many jobs left files and how much space
they take, for all projects together. If there are none, it shows nothing.

Open the line to see each job with its revision, its time and the reason. **Delete** and **Delete all shown** ask once
and name the size. The files cannot be brought back; the job stays in the history. Only entries that you saw are
deleted. A file that another program still holds open is marked **In use** and goes when the studio starts again.

## Current limits

- The start page has no project dates, because the API does not return them. Projects cannot be renamed
  or deleted.
- Of a part, only the position can be edited. Rotation, parameters, sockets and joints are read-only.
- PDF files, mirroring and an automatic match
  score are not supported. Placeholder solids show only the bounds of a part. Show an export to compare its shape.
- The four outlines, openings and panel lines can be traced, each with at most 500 points. Sections at one place along
  the vehicle cannot be traced yet, and a build does not use panel lines yet.
- Findings cover socket fit at rest, not clearance, collision or motion.
- Joint axes and limits are shown, but joints do not move.
- The Generation tab is read-only. Steps, and jobs that build a step, are added through the command line or
  API.
- Only the GLB of an export can be shown, up to 16 MiB. Files of a job cannot be saved from the window, and an
  exploded export or a render cannot be made.
- The window stops responding while it opens a large export: about 0.7 s for 5 MiB (230,000 triangles), 1.4 s
  for 10 MiB and 2.4 s for 16 MiB (690,000 triangles), measured on a Linux machine with 4 cores and no
  graphics card. Every placed copy of a part counts, although the file stores its shape once. Choose larger
  tolerances if the view is slow.
- The API names the command behind each revision but not its values, so the change is described by comparing
  revisions. Older revisions can have no recorded time or command.
- On Windows, a registry policy for WebView2 can still open a debugging port in the normal app. The app
  ignores the environment variable that does the same.
- On Windows, only the automated test has run the desktop app. It has not run on macOS.
