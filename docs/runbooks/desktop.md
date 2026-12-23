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

Projects are stored in `Build/projects`. Options go after `--`:
`npm run studio -- --port 5200 --data-dir D:\ves-data`. Add `--preview` to serve the last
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
| Esc | Leave measuring or marking, or clear the selection |
| Arrows, + and − in the view | Orbit and zoom, or pan while a drawing is shown |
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
set its opacity. While it is shown, the view cannot rotate and Explode stays at 0. Drawings are read inside
the window and kept in its memory. They are never uploaded or saved.

## Start a job

1. Open the **Jobs** tab and press **New job**.
2. Choose the job. **Build CAD part** needs a recipe file such as `fixtures/cad/box.json`. **Export to GLB**
   takes two tolerances; smaller values give smoother surfaces and larger files.
3. Check the **Time limit**. It starts at 10 minutes and can be up to 60.
4. Press **Start job**. The list shows its progress, and **Cancel** stops it.

A job that reaches its time limit says so, and offers to try again with twice the time.

A finished recipe defines a part but does not place it. **Place at origin** puts one copy at the vehicle origin
so that you can see it. That is a placement for viewing, not a fitted position.

Jobs run on the latest revision, without unsaved moves. The service checks every setting. If no answer
arrives, **Check again** sends the same request, which cannot start the job twice. A job marked as not
available needs tools that this computer lacks: run `uv sync --locked --extra cad` for CAD parts, and see
[blender.md](blender.md) for exports.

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

The browser tests build real CAD parts, so they need the `cad` extra.

`npm run build` fails if `src/contracts.gen.ts` no longer matches `contracts/foundation-v1.json`. Run
`npm run types` after a contract change. If Playwright has no browser, run
`npx playwright install chromium`, or set `VES_CHROMIUM` to an existing executable.

`npm run native:build` and then `npm run native:smoke` test the real desktop window on Linux and Windows.
Linux also needs `webkit2gtk-driver`, a display or `xvfb-run`, and
`cargo install tauri-driver --version 2.2.0 --locked`. On Windows this test build opens debugging port 9222,
which lets any program on the computer control its window. Use it only for this test.
It is in `src-tauri/target/window-test`, apart from the normal build.

## Current limits

- The start page has no project dates, because the API does not return them. Projects cannot be renamed
  or deleted.
- Position is the only editable value. Rotation, parameters, sockets and joints are read-only.
- Drawings must be loaded again each time a project is opened. PDF files, mirroring and an automatic match
  score are not supported. Parts are still placeholder solids, so only their bounds can be compared.
- Findings cover socket fit at rest, not clearance, collision or motion.
- Joint axes and limits are shown, but joints do not move.
- The Generation tab is read-only. Steps, and jobs that build a step, are added through the command line or
  API.
- Results of a job cannot be opened in the window yet. Placed parts are still shown as placeholder solids.
- The API names the command behind each revision but not its values, so the change is described by comparing
  revisions. Older revisions can have no recorded time or command.
- On Windows, a registry policy for WebView2 can still open a debugging port in the normal app. The app
  ignores the environment variable that does the same.
- On Windows, only the automated test has run the desktop app. It has not run on macOS.
