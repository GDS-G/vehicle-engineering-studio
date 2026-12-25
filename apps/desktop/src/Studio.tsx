import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from 'react';
import type { Hold } from './App';
import { NextBuild, useBuildEnd } from './BuildPanel';
import { Dock, type Tab } from './Dock';
import {
  flatten,
  placeA,
  readDrawing,
  setMark,
  toPixel,
  type Drawing,
  type FixedView,
  type Point,
} from './drawing';
import { DrawingPanel, type DrawingTask } from './DrawingPanel';
import { shapeOf } from './exported';
import { Inspector } from './Inspector';
import { EMPTY, number, subtree, vector, worldMatrices, type Vec3 } from './model';
import { OutlineList, OutlinePanel, outlineKey } from './OutlinePanel';
import { acrossOf, basisOf, freeName, fromFlat, hasTwin, isExtra, lineSize, mirror, nameProblem, planeOf, storedOutlines, toFlat, toStored, type Part, type Kind, type Outline, type Plane } from './outline';
import { laid, useKept } from './kept';
import { remember } from './recent';
import type { OutlineEvent, Pick, SceneState, StudioScene, View } from './scene';
import { useSpec, type TracedSizes } from './SpecForm';
import { Tree } from './Tree';
import { useBuild } from './useBuild';
import { useExport } from './useExport';
import { drawn as drawnLine, extrasOf, sameStored, undoKey, useExtras, useOutline, useSave, type OutlineEditor } from './useOutlines';
import { draftValue, useProject } from './useProject';
import { Viewport } from './Viewport';

const VIEWS: [View, string, string][] = [
  ['iso', 'Iso', '0'],
  ['front', 'Front', '1'],
  ['rear', 'Rear', '2'],
  ['left', 'Left', '3'],
  ['right', 'Right', '4'],
  ['top', 'Top', '5'],
  ['under', 'Under', '6'],
];

/** A press this near the centre plane means the centre plane, in millimetres. */
const CENTRE = 20;

const PLANE_NAMES: Record<Plane, string> = {
  side: 'Side outline',
  plan: 'Plan outline',
  front: 'Lines from the front',
  rear: 'Lines from the rear',
};

type Props = { projectId: string; hold: RefObject<Hold>; onClose: () => void };

export function Studio({ projectId, hold, onClose }: Props) {
  const state = useProject(projectId);
  const { latest, past, shown: data, draft } = state;
  const exports = useExport(projectId, state.setNotice);
  const { opened } = exports;
  const build = useBuild(state, exports.close);
  const built = build.opened;
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>('findings');
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [isolated, setIsolated] = useState<string | null>(null);
  const [ortho, setOrtho] = useState(false);
  const [explode, setExplode] = useState(0);
  const [placed, setPlaced] = useState(0);
  const [measuring, setMeasuring] = useState(false);
  const [points, setPoints] = useState<Pick[]>([]);
  // The fixed view the camera is in. The scene reports it, so a rotated view has none.
  const [view, setView] = useState<FixedView | null>(null);
  const [drawings, setDrawings] = useState<Partial<Record<FixedView, Drawing>>>({});
  /** Views whose next picture is still being read. */
  const [reading, setReading] = useState<Partial<Record<FixedView, boolean>>>({});
  const [drawingOpen, setDrawingOpen] = useState(false);
  const [drawingTask, setDrawingTask] = useState<DrawingTask>(null);
  const sheet = view ? drawings[view] : undefined;
  const drawn = sheet?.visible ? sheet : undefined;
  const [sideOutline, planOutline] = [
    useOutline('side', latest?.project),
    useOutline('plan', latest?.project),
  ];
  const saver = useSave(projectId, state);
  const spec = useSpec(latest?.project, saver);
  /** Sizes or outlines are saved, so a build is the next step. */
  const begun = !!latest && (!!latest.project.vehicle_spec || !!latest.project.outlines?.length);
  /** What a build needs first. */
  const missing = !latest?.project.vehicle_spec
    ? 'sizes'
    : latest.project.outlines?.some((o) => o.view === 'side' && o.use === 'silhouette')
      ? null
      : 'side';
  /** Why the last try to save an outline failed. It counts only for the line that was sent, over the same saved one. */
  const [refused, setRefused] = useState<{ line: Outline; over: OutlineEditor['saved']; why: string } | null>(null);
  const extras = useExtras(latest?.project);
  const plane = view && planeOf(view);
  const body = plane === 'side' ? sideOutline : plane === 'plan' ? planOutline : null;
  const inPlane = extras.editors.filter((e) => e.plane === plane);
  /** The line that is edited in this view. Front and rear have none until somebody chooses or adds one. */
  const editor = (plane && extras.chosen(plane)) ?? body;
  const outline = editor?.outline;
  const editing = drawingTask === 'outline';
  /** What to do if the person leaves without saving. */
  const [leaving, setLeaving] = useState<{ leave: () => void } | null>(null);
  const lines = [sideOutline, planOutline, ...extras.editors].filter((e) => e.changed).length;
  const unsaved = lines + Number(spec.changed);
  const scene = useRef<StudioScene | null>(null);
  const asked = useRef<Partial<Record<FixedView, number>>>({});

  const project = data?.project;
  // While a build is shown, its parts take the place of the project's in the tree and the view.
  const assembly = built?.assembly ?? project?.assembly ?? EMPTY;
  const instances = assembly.instances;
  const selected = instances.find((i) => i.instance_id === selectedId);
  const nameOf = useCallback(
    (id: string) => instances.find((i) => i.instance_id === id)?.slug ?? '',
    [instances],
  );

  useEffect(() => {
    if (latest) remember(projectId);
  }, [latest, projectId]);
  useEffect(() => {
    document.title = project ? `${project.name} · Vehicle Engineering Studio` : 'Vehicle Engineering Studio';
  }, [project]);
  // A measurement belongs to the revision or build it was taken on.
  /** The place of a concern that is marked in the built vehicle. */
  const [spot, setSpot] = useState<{ id: number; box: number[] } | null>(null);
  useEffect(() => setSpot(null), [built]);
  useEffect(() => setPoints([]), [project?.revision, built]);
  // The parts of a build and those of the project have nothing in common.
  useEffect(() => {
    setSelectedId(null);
    showAll();
    scene.current?.fit();
  }, [built]);
  // A new part can surround the camera, so show everything. The viewport's own effect runs before
  // this one, so the scene already has the part.
  useEffect(() => {
    if (placed) scene.current?.fit();
  }, [placed]);

  const tracedSizes = useMemo(() => {
    const found: TracedSizes = {};
    for (const { kind, line, wrong } of [sideOutline, planOutline]) {
      if (wrong || !line.length) continue;
      const from = kind === 'side' ? 'Side outline' : 'Plan outline';
      const [length, across] = lineSize(kind, line);
      (found.length_mm ??= []).push({ from, value: length });
      found[kind === 'side' ? 'height_mm' : 'width_mm'] = [{ from, value: across }];
    }
    return found;
  }, [sideOutline.line, sideOutline.wrong, planOutline.line, planOutline.wrong]);

  useEffect(() => {
    if (!unsaved) return setLeaving(null);
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener('beforeunload', warn);
    hold.current = (leave) => setLeaving({ leave });
    return () => {
      window.removeEventListener('beforeunload', warn);
      hold.current = null;
    };
  }, [unsaved > 0, hold]);

  useEffect(() => setDrawingTask(null), [view, drawn?.visible, drawn?.image, past, editor?.id]);

  // Hiding and isolating are view choices for this window. They are never written to the project.
  const shown = useMemo(() => {
    const only =
      isolated && instances.some((i) => i.instance_id === isolated) ? subtree(instances, isolated) : null;
    return new Set(
      instances
        .filter((i) => i.visible && !hidden.has(i.instance_id) && (!only || only.has(i.instance_id)))
        .map((i) => i.instance_id),
    );
  }, [instances, hidden, isolated]);

  const preview = !past && !built && draft ? draftValue(draft) : null;
  const previewKey = preview?.join();
  const tracedLine = useMemo<SceneState['outline']>(() => {
    if (!view || !plane || !drawingOpen) return undefined;
    const flat = (p: Point) => fromFlat(view, p);
    /** A line as it is drawn, and its other half if it has one. */
    const both = (kind: Kind, line: Point[]) => {
      return { line: line.map(flat), mirror: hasTwin(kind, plane, line) ? mirror(plane, line).map(flat) : [] };
    };
    const nothing = { view, points: [], corners: [], done: true, line: [], mirror: [], doubts: [], selected: null, editing: false };
    if (past) {
      const { outlines } = past.project;
      const all = body ? storedOutlines(outlines, body.kind) : [];
      const old = all.find((o) => o.outline_id === body?.saved?.outline_id) ?? all[0];
      const rest = extrasOf(outlines).filter((o) => o.view === plane);
      if (!old && !rest.length) return undefined;
      const others = rest.flatMap((o) => {
        const kind = o.use as Kind;
        return Object.values(both(kind, drawnLine(kind, o)));
      });
      if (!old || !body) return { ...nothing, others };
      return { ...nothing, points: old.points.map(flat), corners: old.corners, ...both(body.kind, drawnLine(body.kind, old)), others };
    }
    const others = inPlane.filter((e) => e !== editor).flatMap((e) => Object.values(both(e.kind, e.line)));
    if (body && body !== editor) others.push(...Object.values(both(body.kind, body.line)));
    if (!editor || (!editor.outline.points.length && !editing)) {
      return others.some((each) => each.length) ? { ...nothing, others } : undefined;
    }
    const at = editor.wrong?.at;
    return {
      view,
      points: editor.outline.points.map(flat),
      corners: editor.outline.corners,
      done: editor.done,
      ...both(editor.kind, editor.line),
      others,
      wrong: at && flat(at),
      doubts: editing ? editor.bulges.map((b) => flat(b.at)) : [],
      selected: editing ? editor.selected : null,
      editing,
    };
  }, [view, plane, drawingOpen, past, editing, body, editor, extras.editors]);
  /** Nothing to look at, so the view says what comes next. */
  const empty = instances.length === 0 && !past && !drawn && !tracedLine && !built;
  const jobs = useBuildEnd(projectId, state, build, empty && begun && !missing);
  const sceneState = useMemo<SceneState>(
    () => ({
      assembly,
      shapes: built?.shapes ?? opened?.shapes,
      selectedId,
      shown,
      explode: drawn ? 0 : explode, // An exploded model cannot be compared with a drawing.
      ortho,
      moved: preview && draft ? { id: draft.instanceId, translation: preview } : undefined,
      aiming: measuring || drawingTask === 'place',
      points,
      drawing: view && drawn ? { view, sheet: drawn, marking: drawingTask === 'mark' } : undefined,
      outline: tracedLine,
      spot: built ? spot?.box : undefined,
    }),
    // eslint-disable-next-line -- previewKey stands for the preview values
    [assembly, built, opened, selectedId, shown, explode, ortho, previewKey, draft?.instanceId, measuring, points, view, drawn, drawingTask, tracedLine, spot],
  );

  const onPick = useCallback(
    (pick: Pick | null) => {
      if (drawingTask === 'place' && view && drawn) {
        if (!pick) return;
        changeDrawing(view, placeA(drawn, flatten(view, pick.point)));
        return setDrawingTask(null);
      }
      if (!measuring) return setSelectedId(pick?.instanceId ?? null);
      if (pick) setPoints((old) => (old.length === 2 ? [pick] : [...old, pick]));
    },
    [measuring, drawingTask, view, drawn],
  );
  const onMark = useCallback(
    (at: Point) => {
      if (!view || !drawn) return;
      changeDrawing(view, setMark(drawn, drawn.marks.length, toPixel(drawn, at)));
      if (drawn.marks.length === 1) setDrawingTask(null);
    },
    [view, drawn],
  );
  const onOutline = useCallback(
    (event: OutlineEvent) => {
      if (!view || !editor) return;
      const { kind, outline, done, act } = editor;
      const spotOf = (at: Point): Point => {
        const flat = toFlat(view, at);
        const axis = acrossOf(planeOf(view));
        if (axis !== null && Math.abs(flat[axis]) <= CENTRE) flat[axis] = 0;
        return flat;
      };
      if (event.type === 'point') {
        const last = outline.points.length - 1;
        const ends = kind === 'plan' || kind === 'panel';
        if (!done && ends && last >= 1 && event.index === last) act({ type: 'close' });
        else if (!done && kind !== 'plan' && last >= 2 && event.index === 0) act({ type: 'close', ring: true });
        else act({ type: 'select', index: event.index });
      } else if (event.type === 'drag') {
        act({
          type: 'move',
          index: event.index,
          at: spotOf(event.at),
          tag: `drag ${event.index}`,
          on: drawn ? basisOf(view, drawn) : null,
        });
        if (event.done) act({ type: 'settle' });
      } else if (event.type === 'double') {
        const spot = done ? editor.nearest(toFlat(view, event.at)) : null;
        if (spot && spot.gap <= event.reach) act({ type: 'insert', index: spot.after + 1, at: spot.at });
      } else if (done) act({ type: 'select', index: null });
      else if (drawn) act({ type: 'add', at: spotOf(event.at), on: basisOf(view, drawn) });
    },
    [view, drawn, editor],
  );
  function changeDrawing(of: FixedView, next: Drawing | null) {
    setDrawings((old) => ({ ...old, [of]: next ?? undefined }));
  }
  /** Reads a picture into a view, and returns it if nobody chose another one meanwhile. */
  async function bringDrawing(of: FixedView, read: () => Promise<{ file: Blob; name: string; sheet: (d: Drawing) => Drawing }>) {
    // A large file can take longer than the next one, so only the latest request for a view counts.
    const request = askDrawing(of);
    setReading((old) => ({ ...old, [of]: true }));
    try {
      const { file, name, sheet } = await read();
      const next = sheet(await readDrawing(file, name, scene.current?.extent(of) ?? null));
      if (request !== asked.current[of]) return null;
      changeDrawing(of, next);
      return next;
    } catch (error) {
      if (request === asked.current[of]) throw error;
      return null;
    } finally {
      if (request === asked.current[of]) setReading((old) => ({ ...old, [of]: false }));
    }
  }
  /** The same picture as for a saved outline goes back to where it lay then. */
  function fitted(of: FixedView, d: Drawing): Drawing {
    const was = latest?.project.outlines?.find((o) => o.drawing?.view === of && o.drawing.sha256 === d.sha256)?.drawing;
    if (!was) return d;
    state.setNotice({ text: 'The drawing has the scale and position that were saved with the outline.' });
    return { ...d, scale: was.mm_per_pixel, at: was.position_mm, turns: was.quarter_turns, scaled: true, placed: true };
  }
  async function loadDrawing(of: FixedView, file: File) {
    const sheet = (d: Drawing): Drawing => {
      const place = kept.placeIn(of, d.sha256);
      if (!place) return { ...fitted(of, d), file };
      state.setNotice({ text: 'The drawing has the scale and position that the project kept.' });
      return { ...laid(d, place), file };
    };
    const next = await bringDrawing(of, async () => ({ file, name: file.name, sheet }));
    if (next) void kept.loaded(of, next);
  }
  function askDrawing(of: FixedView) {
    return (asked.current[of] = (asked.current[of] ?? 0) + 1);
  }
  function removeDrawing(of: FixedView) {
    askDrawing(of);
    setReading((old) => ({ ...old, [of]: false }));
    void kept.remove(of);
  }
  const kept = useKept({
    projectId,
    drawings,
    put: changeDrawing,
    bring: bringDrawing,
    fitted,
    untouched: (of) => asked.current[of] === undefined,
    onNotice: state.setNotice,
  });
  async function saveOutline({ kind, plane, name, id, outline: line, on, panel, tilt, saved, act: tell }: OutlineEditor) {
    const own = isExtra(kind) ? { plane, name } : undefined;
    const next = line.points.length ? toStored(kind, { ...line, on, panel, tilt }, saved, latest?.project.outlines, id, own) : null;
    const key = next?.outline_id ?? saved!.outline_id;
    tell({ type: 'sent', saved: next });
    const result = await saver.save(
      next ? { operation: 'define_outline', args: next } : { operation: 'remove_outline', args: { outline_id: key } },
      `${next ? 'Saved' : 'Removed'} the ${own ? `${kind === 'panel' ? 'panel line' : 'opening'} ${next?.slug ?? saved!.slug}` : `${kind} outline`}`,
      ({ outlines }) => {
        const there = outlines?.find((o) => o.outline_id === key);
        return next ? there !== undefined && sameStored(there, next) : !there;
      },
    );
    // The line may have changed again while it was sent. The version in the project is still this window's own.
    if (typeof result === 'number') tell({ type: 'saved', id: key, saved: next, revision: result });
    setRefused(typeof result === 'string' ? { line, over: saved, why: result } : null);
  }
  /** Names that an added line cannot take: those of the other lines, here and in the project. */
  const namesBeside = (own: OutlineEditor) => [
    ...extras.editors.filter((e) => e !== own).map((e) => e.name),
    ...(latest?.project.outlines ?? []).filter((o) => o.outline_id !== (own.saved?.outline_id ?? own.id)).map((o) => o.slug),
  ];
  /** A name that nobody typed follows the part. */
  function nameWith(own: OutlineEditor, part: Part | null): string {
    const start = (of: Part | null) => (of && of !== 'other' ? `${of.replace('_', '-')}-line` : 'panel-line');
    const given = own.name.replace(/-\d+$/, '') === start(own.panel) || !own.name;
    return given ? freeName(start(part), namesBeside(own)) : own.name;
  }
  function startDrawingTask(task: DrawingTask) {
    setMeasuring(false);
    setPoints([]);
    setDrawingTask(task);
  }

  function toggleHidden(id: string) {
    setHidden((old) => {
      const next = new Set(old);
      // A parent hides and shows with everything it carries.
      const group = subtree(instances, id);
      const show = old.has(id);
      for (const each of group) {
        if (show) next.delete(each);
        else next.add(each);
      }
      return next;
    });
  }
  function toggleIsolate() {
    if (isolated) return setIsolated(null);
    if (!selected) return;
    setIsolated(selected.instance_id);
    // Fit after the scene has received the new visibility.
    const group = subtree(instances, selected.instance_id);
    requestAnimationFrame(() => scene.current?.fit(group));
  }
  function showAll() {
    setHidden(new Set());
    setIsolated(null);
  }
  /** From something a build lacks to the input that solves it. */
  function goTo(field: string) {
    if (past) void state.view(null);
    if (field.startsWith('outline:')) {
      setDrawingOpen(true);
      return look(field === 'outline:plan' ? 'top' : 'left');
    }
    setSelectedId(null);
    if (!spec.form) spec.start();
    // The form appears first. One track in the specification has two inputs.
    const id = `spec-${field === 'track_mm' ? 'front_track_mm' : field}`;
    setTimeout(() => document.getElementById(id)?.focus());
  }
  /** From a concern to its place in the built vehicle, and marks it there. */
  function showPlace(id: number, from: FixedView | null, box: number[] | null, part: string | null) {
    setSpot(box && { id, box });
    showAll();
    setExplode(0);
    setSelectedId(part);
    if (from) setOrtho(true);
    requestAnimationFrame(() => {
      if (from) scene.current?.look(from);
      if (box) scene.current?.show(box);
      else if (part) scene.current?.fit([part]);
    });
  }
  function look(view: View) {
    if (view !== 'iso') setOrtho(true);
    // Wait for the projection change to reach the scene.
    requestAnimationFrame(() => {
      scene.current?.look(view);
      scene.current?.fit();
    });
  }
  const fit = () => scene.current?.fit(selected ? subtree(instances, selected.instance_id) : undefined);
  function toggleMeasure() {
    setDrawingTask(null);
    setMeasuring((on) => !on);
    setPoints([]);
  }

  const keys = useRef<(event: KeyboardEvent) => void>(() => {});
  keys.current = (event) => {
    const target = event.target as HTMLElement;
    if (event.defaultPrevented || target.closest('input:not([type=checkbox]), textarea, select, dialog')) return;
    const step = editing && editor && undoKey(event);
    if (step) {
      editor.act({ type: step });
      return event.preventDefault();
    }
    if (event.ctrlKey || event.metaKey || event.altKey || target.closest('input')) return;
    const view = VIEWS.find(([, , key]) => key === event.key);
    if (view) look(view[0]);
    else if (event.key === 'f') fit();
    else if (event.key === 'h' && selected) toggleHidden(selected.instance_id);
    else if (event.key === 'H') showAll();
    else if (event.key === 'i') toggleIsolate();
    else if (event.key === 'm') toggleMeasure();
    else if (event.key === 'd') setDrawingOpen((on) => !on);
    else if (event.key === 'p') setOrtho((on) => !on);
    else if (event.key === 'Escape') {
      if (drawingTask) setDrawingTask(null);
      else if (measuring) toggleMeasure();
      else setSelectedId(null);
    } else return;
    event.preventDefault();
  };
  useEffect(() => {
    const listen = (event: KeyboardEvent) => keys.current(event);
    window.addEventListener('keydown', listen);
    return () => window.removeEventListener('keydown', listen);
  }, []);

  if (!data || !project) {
    return (
      <main className="browser">
        <h1>{state.failure ? 'This project could not be opened' : 'Opening project'}</h1>
        {state.failure && (
          <>
            <p role="alert">{state.failure}</p>
            <div className="actions">
              <button className="primary" onClick={() => void state.refresh()}>
                Try again
              </button>
              <button onClick={onClose}>All projects</button>
            </div>
          </>
        )}
      </main>
    );
  }

  const delta = points.length === 2 ? points[1].point.map((v, i) => v - points[0].point[i]) : null;
  const originOf = (): Vec3 | null => (selected ? sceneOrigin(assembly, selected.instance_id) : null);
  const unexported = opened && !built ? instances.filter((i) => !shapeOf(opened.shapes, i)).length : 0;
  const concealed = instances.length - shown.size;

  return (
    <div className="studio">
      <header className="topbar">
        <button onClick={() => (unsaved ? setLeaving({ leave: onClose }) : onClose())}>All projects</button>
        {leaving && (
          <span className="past" role="alert">
            {!spec.changed ? (lines > 1 ? 'The outlines are' : 'The outline is') : lines ? 'Outlines and sizes are' : 'The vehicle sizes are'} not saved and will be lost.
            <button onClick={leaving.leave}>Leave anyway</button>
            <button autoFocus onClick={() => setLeaving(null)}>
              Stay
            </button>
          </span>
        )}
        <h1>{project.name}</h1>
        <span className="revision" data-testid="revision">
          Revision {project.revision}
        </span>
        {past && (
          <span className="past" role="status">
            Read-only. The latest is revision {latest!.project.revision}.
            <button onClick={() => void state.view(null)}>Return to latest</button>
          </span>
        )}
        <span className="spacer" />
        {state.failure && (
          <span className="bad" role="alert">
            {state.failure} Showing revision {latest!.project.revision} from earlier.
          </span>
        )}
        <button onClick={() => void state.refresh()}>Refresh</button>
      </header>

      <Tree
        assembly={assembly}
        findings={built ? [] : data.findings}
        selectedId={selectedId}
        shown={shown}
        hidden={hidden}
        onSelect={setSelectedId}
        onToggle={toggleHidden}
      />

      <main className="stage">
        <div className="toolbar" role="group" aria-label="View tools">
          <div className="set">
            {VIEWS.map(([each, name, key]) => (
              <button key={each} aria-pressed={each === view} onClick={() => look(each)} title={`${name} view (${key})`}>
                {name}
              </button>
            ))}
          </div>
          <button aria-pressed={ortho} onClick={() => setOrtho(!ortho)} aria-label="Orthographic" title="Orthographic projection (P)">
            Ortho
          </button>
          <button onClick={fit} title="Fit the selection, or everything (F)">
            Fit
          </button>
          <button aria-pressed={isolated !== null} disabled={!selected && !isolated} onClick={toggleIsolate} title="Show only the selection and its children (I)">
            Isolate
          </button>
          <button disabled={!concealed} onClick={showAll} title="Show everything (Shift+H)">
            Show all
          </button>
          <button aria-pressed={measuring} onClick={toggleMeasure} title="Measure between two points (M)">
            Measure
          </button>
          <button aria-pressed={drawingOpen} onClick={() => setDrawingOpen(!drawingOpen)} title="Compare with a drawing (D)">
            Drawing
          </button>
          <label className="slider" title={drawn && 'Hide the drawing to explode the model'}>
            Explode
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              disabled={Boolean(drawn)}
              value={drawn ? 0 : explode}
              aria-valuetext={`${Math.round(drawn ? 0 : explode * 100)} percent`}
              onChange={(e) => setExplode(Number(e.target.value))}
            />
          </label>
        </div>
        <div className="stage-body">
          <div className="view">
            <Viewport
              state={sceneState}
              sceneRef={scene}
              onPick={onPick}
              onMark={onMark}
              onOutline={onOutline}
              onKey={(event) => Boolean(view && editor && editing && outlineKey(event, view, editor))}
              onView={setView}
              onBroken={built ? build.fail : exports.fail}
              nameOf={nameOf}
            />
            {(instances.length > 0 || drawn) && (
              <p className="legend">
                {instances.length > 0 && !opened && !built && <b>Placeholder solids</b>}
                {instances.length > 0 && !opened && !built && `${drawn ? ', ' : ' drawn from part bounds, '}not real geometry. `}
                {drawn ? 'View fixed for the drawing.' : 'Grid 500 mm.'}
              </p>
            )}
            {built && (
              <div className="export" role="status" aria-label="Build in the view">
                <b>PRELIMINARY TEST</b>
                <span>Build of revision {built.revision}.</span>
                <span className={built.result === 'pass' ? undefined : 'warn'}>{built.words}</span>
                {built.absent.length > 0 && <span className="warn">Not in the 3D model: {built.absent.join(', ')}.</span>}
                {project.revision !== built.revision && (
                  <span className="warn">The window is at revision {project.revision}, not the one that was built.</span>
                )}
                <button onClick={build.close}>Show project</button>
              </div>
            )}
            {opened && !built && (
              <div className="export" role="status" aria-label="Export in the view">
                {opened.preliminary > 0 && (
                  <>
                    <b>PRELIMINARY TEST</b>
                    <span>
                      {opened.preliminary === 1 ? '1 part uses' : `${opened.preliminary} parts use`} values from drawings
                      that are not final.
                    </span>
                  </>
                )}
                <span>Export of revision {opened.revision}.</span>
                {project.revision !== opened.revision && (
                  <span className="warn">
                    {project.revision > opened.revision && 'The project has changed since. '}
                    Parts are placed as in revision {project.revision}.
                  </span>
                )}
                {unexported > 0 && (
                  <span className="warn">
                    See-through placeholders: {unexported}. This export has no shape for them.
                  </span>
                )}
                <button onClick={exports.close}>Show placeholders</button>
              </div>
            )}
            {measuring && (
              <div className="measure" role="status" aria-label="Measurement">
                {delta ? (
                  <>
                    <b>{number(Math.hypot(...delta))} mm</b>
                    <span>X, Y, Z: {vector(delta)} mm</span>
                    <span>
                      {nameOf(points[0].instanceId)} to {nameOf(points[1].instanceId)}
                      {explode > 0 && !drawn && ', as assembled'}
                    </span>
                  </>
                ) : (
                  <span>{points.length ? 'Pick the second point.' : 'Pick two points. Corners snap.'}</span>
                )}
                <button
                  disabled={!selected}
                  onClick={() => {
                    const point = originOf();
                    if (point) onPick({ instanceId: selected!.instance_id, point, snapped: true });
                  }}
                >
                  Use selected part’s origin
                </button>
              </div>
            )}
          </div>
          {drawingOpen && (
            <DrawingPanel
              view={view}
              drawings={drawings}
              reading={Boolean(view && reading[view])}
              task={drawingTask}
              onTask={startDrawingTask}
              onLoad={loadDrawing}
              onChange={changeDrawing}
              onRemove={removeDrawing}
              kept={kept}
            >
              {plane && past && (
                <section className="group">
                  <h3>{PLANE_NAMES[plane]}</h3>
                  <p className="hint">
                    {tracedLine ? 'As it was saved in this revision.' : 'This revision has no such outline.'} Outlines are
                    edited in the latest revision.
                  </p>
                </section>
              )}
              {plane && !past && (sheet || inPlane.length > 0 || body?.saved || (body && body.outline.points.length > 0)) && (
                <OutlineList
                  body={body}
                  extras={inPlane}
                  chosen={editor}
                  onChoose={(id) => extras.choose(plane, id)}
                  onAdd={(kind) => extras.add(kind, plane)}
                />
              )}
              {view && editor && !past && (sheet || isExtra(editor.kind) || editor.outline.points.length > 0 || editor.saved) && (
                <OutlinePanel
                  key={editor.id}
                  view={view}
                  drawing={sheet}
                  spec={project.vehicle_spec}
                  editor={editor}
                  editing={editing}
                  total={isExtra(editor.kind) ? 1 : storedOutlines(latest?.project.outlines, editor.kind).length}
                  badName={isExtra(editor.kind) ? nameProblem(editor.name, namesBeside(editor)) : null}
                  double={
                    (editor.panel && editor.panel !== 'other' && inPlane.find((e) => e !== editor && e.panel === editor.panel && e.outline.points.length)?.name) || null
                  }
                  nameFor={(part) => nameWith(editor, part)}
                  busy={saver.busy}
                  refused={refused && refused.line === outline && sameStored(refused.over, editor.saved) ? refused.why : undefined}
                  onSave={() => void saveOutline(editor)}
                  onEdit={(on) => startDrawingTask(on ? 'outline' : null)}
                />
              )}
            </DrawingPanel>
          )}
        </div>
        {empty && (
          <div className="start">
            {begun && !state.loading ? (
              missing ? (
                <>
                  <h2>{missing === 'sizes' ? 'Next: set the sizes' : 'Next: trace the side view'}</h2>
                  <p>
                    {missing === 'sizes'
                      ? 'A build fits the outlines to the sizes of the vehicle. Type the ones you know.'
                      : 'A body needs the outline of the side view. Load a drawing of the side, place it, and mark the outline on it.'}
                  </p>
                  <button className="primary" onClick={() => goTo(missing === 'sizes' ? 'length_mm' : 'outline:side')}>
                    {missing === 'sizes' ? 'Set sizes' : 'Open the side view'}
                  </button>
                </>
              ) : (
                <NextBuild
                  revision={latest.project.revision}
                  jobs={jobs}
                  build={build}
                  onBuild={() => {
                    setTab('build');
                    document.getElementById('tab-build')?.focus();
                  }}
                />
              )
            ) : (
              <>
                <h2>{state.loading ? 'Loading the synthetic sample' : 'This project has no parts yet'}</h2>
                {state.loading && state.busy ? (
                  <>
                    <progress max={state.loading.total} value={state.loading.done} aria-label="Sample commands sent" />
                    <p>
                      {state.loading.done} of {state.loading.total} commands sent
                    </p>
                  </>
                ) : (
                  <>
                    <p>
                      The synthetic sample is a set of made-up boxes for trying the studio. It is not a vehicle
                      design. Each part, joint and connection is saved as its own revision.
                    </p>
                    <button className="primary" onClick={() => void state.loadSample()} disabled={state.busy}>
                      Load synthetic sample
                    </button>
                  </>
                )}
              </>
            )}
          </div>
        )}
        {instances.length > 0 && state.loading && !state.busy && (
          <div className="start low">
            <p>
              The sample is incomplete: {state.loading.done} of {state.loading.total} commands were saved.
            </p>
            <button className="primary" onClick={() => void state.loadSample()}>
              Continue loading
            </button>
          </div>
        )}
      </main>

      <Inspector state={state} selectedId={selectedId} onSelect={setSelectedId} spec={spec} traced={tracedSizes} />
      <Dock
        tab={tab}
        setTab={setTab}
        state={state}
        selectedId={selectedId}
        onSelect={setSelectedId}
        onPlaced={() => setPlaced((n) => n + 1)}
        exports={{ ...exports, show: (job) => (build.close(), exports.show(job)) }}
        build={build}
        unsaved={unsaved}
        onField={goTo}
        compare={{ drawings, traced: (latest?.project.outlines ?? []).flatMap((o) => o.drawing ?? []), scene, goTo: showPlace, marked: spot?.id ?? null, unmark: () => setSpot(null) }}
      />

      <footer className="statusbar">
        <span role="status" className={state.notice.bad ? 'bad' : ''} data-testid="notice">
          {state.notice.text}
        </span>
        <span className="spacer" />
        {concealed > 0 && <span>{concealed} hidden</span>}
        <span>Millimetres. X forward, Y left, Z up.</span>
      </footer>
    </div>
  );
}

function sceneOrigin(assembly: typeof EMPTY, id: string): Vec3 {
  const e = worldMatrices(assembly.instances).get(id)!.elements;
  return [e[12], e[13], e[14]];
}
