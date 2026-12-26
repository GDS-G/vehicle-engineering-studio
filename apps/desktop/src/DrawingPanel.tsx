import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import {
  axisOf,
  pixelsApart,
  placeA,
  PLANES,
  setMark,
  setScale,
  toPlane,
  turn,
  type Drawing,
  type FixedView,
  type Point,
} from './drawing';
import type { Drawing as KeptDrawing } from './contracts.gen';
import type { Kept } from './kept';
import { fileSize, number, parseMm } from './model';

export type DrawingTask = 'mark' | 'place' | 'outline' | null;
type Props = {
  view: FixedView | null;
  drawings: Partial<Record<FixedView, Drawing>>;
  /** A new picture for this view is on its way, so changes to the old one would be lost. */
  reading: boolean;
  task: DrawingTask;
  onTask: (task: DrawingTask) => void;
  onLoad: (view: FixedView, file: File) => Promise<void>;
  onChange: (view: FixedView, drawing: Drawing) => void;
  onRemove: (view: FixedView) => void;
  /** What the project keeps of the drawings. */
  kept: Kept;
  children?: ReactNode;
};
const NAMES: Record<FixedView, string> = {
  front: 'Front',
  rear: 'Rear',
  left: 'Left',
  right: 'Right',
  top: 'Top',
  under: 'Under',
};
const NOSE: Record<FixedView, string> = {
  front: 'The nose points towards you in this view.',
  rear: 'The nose points away from you in this view.',
  left: 'The nose points left in this view. Use Right for a drawing with the nose on the right.',
  right: 'The nose points right in this view. Use Left for a drawing with the nose on the left.',
  top: 'The nose points up in this view. Turn the drawing if it differs.',
  under: 'The nose points up in this view. Turn the drawing if it differs.',
};

/** Keeps half-typed text, and follows the value when it changes elsewhere. */
export function NumberField({
  label,
  name,
  value,
  onValue,
}: {
  label: string;
  name: string;
  value: number | null;
  onValue: (v: number) => void;
}) {
  const show = (v: number | null) => (v === null ? '' : String(Number(v.toFixed(2))));
  const [text, setText] = useState(show(value));
  const typed = parseMm(text);
  useEffect(() => {
    setText((old) => {
      const now = parseMm(old);
      return now !== null && value !== null && Math.abs(now - value) < 0.006 ? old : show(value);
    });
  }, [value]);
  return (
    <label>
      <span>{label}</span>
      <input
        inputMode="decimal"
        autoComplete="off"
        aria-label={name}
        aria-invalid={text !== '' && typed === null}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          const next = parseMm(e.target.value);
          if (next !== null) onValue(next);
        }}
      />
    </label>
  );
}

const READ_MS = 3000;

export function DrawingPanel({ view, drawings, reading, task, onTask, onLoad, onChange, onRemove, kept, children }: Props) {
  const drawing = view && drawings[view];
  // Another window may let an AI in, so what the panel says about it is read again while it is open.
  const { reload, list } = kept;
  const known = list !== null;
  useEffect(() => {
    if (!known) return;
    let live = true;
    let timer = 0;
    const read = async () => {
      window.clearTimeout(timer);
      await reload().catch(() => {}); // The panel says it.
      window.clearTimeout(timer); // Of another read that ended meanwhile.
      if (live) timer = window.setTimeout(read, READ_MS);
    };
    const now = () => void read();
    now();
    window.addEventListener('focus', now);
    return () => {
      live = false;
      window.clearTimeout(timer);
      window.removeEventListener('focus', now);
    };
  }, [known, reload]);
  return (
    <aside className="drawing panel" aria-label="Drawing">
      <header>
        <h2>Drawing{view && `, ${NAMES[view].toLowerCase()} view`}</h2>
      </header>
      <div className="scroll">
        {view ? (
          <Load key={view} view={view} name={drawing?.name} brief={task === 'outline'} onLoad={onLoad} onRemove={() => onRemove(view)}>
            <KeepLine view={view} drawing={drawing ?? undefined} kept={kept} />
          </Load>
        ) : (
          <div className="group">
            <p>Choose Front, Rear, Left, Right, Top or Under. Each view has its own drawing.</p>
          </div>
        )}
        {reading && (
          <p className="group" role="status">
            Reading the drawing…
          </p>
        )}
        <fieldset className="plain" disabled={reading}>
          {view && drawing && (
            <Adjust
              key={`${view} ${drawing.name}`}
              view={view}
              drawing={drawing}
              task={task}
              onTask={onTask}
              onChange={(next) => onChange(view, next)}
            />
          )}
          {children}
        </fieldset>
        {kept.list && task !== 'outline' && <KeptDrawings view={view} kept={kept} busy={reading} />}
        <p className="hint">
          {kept.lost
            ? 'Whether an AI may see the drawings could not be read just now.'
            : kept.list?.ai_may_see
              ? 'Drawings leave this computer only when an AI reads them.'
              : (kept.list || kept.none) && 'Drawings stay on this computer.'}
          {(kept.none || kept.unsuitable) && ' This project does not keep them, so load them again each time you open it.'}
        </p>
      </div>
    </aside>
  );
}

/** Whether the project keeps the drawing in this view, and what to do if not. */
function KeepLine({ view, drawing, kept }: { view: FixedView; drawing?: Drawing; kept: Kept }) {
  const state = kept.states[view];
  if (kept.none) return null;
  if (!kept.list && !kept.lost) return <p className="hint" role="status">Reading the kept drawings…</p>;
  if (state?.step === 'busy') return <p className="hint" role="status">Keeping it with the project…</p>;
  if (state?.step === 'changed') {
    return (
      <div className="notice" role="alert">
        <p className="warn">Another window changed the drawing of this view in the project.</p>
        <button onClick={() => void kept.takeSaved(view)}>Use the saved one</button>
        {drawing && <button onClick={() => void kept.keep(view, drawing)}>Keep this one</button>}
      </div>
    );
  }
  if (state?.step === 'failed') {
    return (
      <div role="alert">
        <p className="form-error">{state.why}</p>
        {!state.final && (
          <button onClick={() => void (drawing ? kept.keep(view, drawing) : kept.takeSaved(view))}>Try again</button>
        )}
      </div>
    );
  }
  if (!kept.list) {
    return (
      <div role="alert">
        <p className="form-error">The drawings that the project keeps could not be read. {kept.lost}</p>
        <button onClick={() => void kept.start()}>Try again</button>
      </div>
    );
  }
  if (!drawing) return null;
  if (kept.isKept(view)) return <p className="hint">Kept with the project, with its scale and position.</p>;
  if (kept.unsuitable) return <p className="warn">Not kept. {kept.unsuitable}</p>;
  return (
    <>
      <p className="hint">Only in this window. It is gone when you close the project.</p>
      <button onClick={() => void kept.keep(view, drawing)}>Keep with project</button>
    </>
  );
}

/** Drawings of the project that lie in no view, and who may see the drawings. */
function KeptDrawings({ view, kept, busy }: { view: FixedView | null; kept: Kept; busy: boolean }) {
  const { drawings, ai_may_see, unreadable_drawings } = kept.list!;
  const [asked, setAsked] = useState<string | null>(null);
  const rest = drawings.filter((d) => !d.views.length);
  if (!drawings.length && !unreadable_drawings && !ai_may_see) return null;
  const uses = ({ outlines }: KeptDrawing) =>
    outlines.some((o) => o.current)
      ? `Used by ${outlines.filter((o) => o.current).map((o) => o.slug).join(', ')}.`
      : outlines.length
        ? `Used by ${outlines.map((o) => o.slug).join(', ')} in an earlier revision.`
        : '';
  return (
    <section className="group" aria-label="Kept drawings">
      {rest.length > 0 && (
        <>
          <h3>Kept, but in no view</h3>
          <ul className="kept-drawings">
            {rest.map((d) => (
              <li key={d.sha256}>
                <b>{d.name}</b>
                <span className="muted">
                  {fileSize(d.size_bytes)}. {uses(d)}
                  {d.file !== 'ok' && ` Its file is ${d.file}.`}
                </span>
                {asked === d.sha256 ? (
                  <div className="notice" role="group" aria-label={`Delete ${d.name}`}>
                    <p className="warn">
                      Delete {d.name}? The project cannot bring it back.
                      {d.state === 'in_use' && !d.outlines.length && ' A revision cannot be read, so an outline there may use it.'}
                      {d.outlines.length > 0 && ' The outlines stay, but nobody can compare them with it again.'}
                    </p>
                    <button
                      onClick={() => {
                        setAsked(null);
                        void kept.discard(d, d.state === 'in_use');
                      }}
                    >
                      Delete it
                    </button>
                    <button autoFocus onClick={() => setAsked(null)}>
                      Keep
                    </button>
                  </div>
                ) : (
                  <span className="actions">
                    {view && d.file === 'ok' && (
                      <button disabled={busy} onClick={() => void kept.use(view, d)}>
                        Use here<span className="sr"> {d.name}</span>
                      </button>
                    )}
                    <button onClick={() => setAsked(d.sha256)}>
                      Delete<span className="sr"> {d.name}</span>
                    </button>
                  </span>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
      {unreadable_drawings > 0 && (
        <p className="warn">
          {unreadable_drawings === 1 ? 'The record of 1 drawing' : `The records of ${unreadable_drawings} drawings`} cannot be read.
        </p>
      )}
      <label className="check">
        <input type="checkbox" checked={ai_may_see} onChange={(e) => void kept.share(e.target.checked)} />
        AI may see the drawings of this project
      </label>
      <p className="hint">A picture that an AI reads goes to the company that runs that AI.</p>
    </section>
  );
}

function Load({
  view,
  name,
  brief,
  onLoad,
  onRemove,
  children,
}: {
  view: FixedView;
  name?: string;
  brief: boolean;
  onLoad: Props['onLoad'];
  onRemove: () => void;
  children?: ReactNode;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState('');
  async function read(file: File) {
    setError('');
    try {
      await onLoad(view, file);
    } catch {
      setError(`${file.name} could not be read as a picture. Use a PNG, JPEG or WebP file.`);
    }
  }
  return (
    <div className="group">
      {name && <p className="file">{name}</p>}
      {children}
      {!brief && <p className="hint">{NOSE[view]}</p>}
      <input
        ref={input}
        type="file"
        hidden
        accept="image/png,image/jpeg,image/webp"
        aria-label="Drawing file"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = ''; // So the same file can be chosen again.
          if (file) void read(file);
        }}
      />
      <div className="actions">
        <button className={name ? '' : 'primary'} onClick={() => input.current!.click()}>
          {name ? 'Replace' : 'Load drawing'}
        </button>
        {name && <button onClick={onRemove}>Remove</button>}
      </div>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

function Adjust({
  view,
  drawing: d,
  task,
  onTask,
  onChange,
}: {
  view: FixedView;
  drawing: Drawing;
  task: DrawingTask;
  onTask: Props['onTask'];
  onChange: (next: Drawing) => void;
}) {
  const [distance, setDistance] = useState('');
  const tracing = task === 'outline'; // Keep the outline tools within reach.
  const apart = pixelsApart(d);
  const millimetres = parseMm(distance);
  const ready = apart >= 2 && millimetres !== null && millimetres > 0;
  const a = d.marks[0] && toPlane(d, d.marks[0]);
  const plane = PLANES[view];
  const axes = [axisOf(plane.right), axisOf(plane.up)];

  function scale(event: FormEvent) {
    event.preventDefault();
    if (ready) onChange(setScale(d, millimetres));
  }
  function move(index: 0 | 1, value: number) {
    const target: Point = [a[0], a[1]];
    target[index] = value * axes[index].sign;
    onChange(placeA(d, target));
  }
  return (
    <>
      <div className="group">
        <label className="check">
          <input type="checkbox" checked={d.visible} onChange={() => onChange({ ...d, visible: !d.visible })} />
          Show drawing
        </label>
        <div className="set" role="group" aria-label="Drawing order">
          <button aria-pressed={!d.over} onClick={() => onChange({ ...d, over: false })}>
            Behind
          </button>
          <button aria-pressed={d.over} onClick={() => onChange({ ...d, over: true })}>
            Over
          </button>
        </div>
        <label className="slider">
          Opacity
          <input
            type="range"
            min={0.05}
            max={1}
            step={0.05}
            value={d.opacity}
            aria-valuetext={`${Math.round(d.opacity * 100)} percent`}
            onChange={(e) => onChange({ ...d, opacity: Number(e.target.value) })}
          />
        </label>
        {!tracing && <button onClick={() => onChange(turn(d))}>Turn 90° left</button>}
      </div>

      <form className="group" onSubmit={scale} hidden={tracing}>
        <h3>Scale</h3>
        <p className="hint">
          {task === 'mark'
            ? `Click point ${d.marks.length ? 'B' : 'A'} on the drawing. Scroll to zoom in first.`
            : 'Mark two points that are a known distance apart, such as the wheel centres.'}
        </p>
        <button
          type="button"
          aria-pressed={task === 'mark'}
          disabled={!d.visible}
          onClick={() => {
            if (task === 'mark') return onTask(null);
            onChange({ ...d, marks: [], scaled: false, placed: false });
            onTask('mark');
          }}
        >
          {d.marks.length ? 'Mark points again' : 'Mark points'}
        </button>
        {['A', 'B'].map((letter, i) => {
          const mark = d.marks[i];
          if (!mark && i > d.marks.length) return null;
          return (
            <div className="pair" key={letter}>
              <b>{letter}</b>
              {['X', 'Y'].map((axis, j) => (
                <NumberField
                  key={axis}
                  label={axis}
                  name={`Point ${letter} ${axis} in pixels`}
                  value={mark?.[j] ?? null}
                  onValue={(v) => {
                    const next: Point = [mark?.[0] ?? 0, mark?.[1] ?? 0];
                    if (mark && v === next[j]) return;
                    next[j] = v;
                    onChange(setMark(d, i, next));
                  }}
                />
              ))}
              <span className="muted">px</span>
            </div>
          );
        })}
        <div className="pair">
          <label>
            <span className="nowrap">A to B</span>
            <input
              inputMode="decimal"
              autoComplete="off"
              aria-label="Distance from A to B in millimetres"
              aria-invalid={distance !== '' && !(millimetres !== null && millimetres > 0)}
              value={distance}
              onChange={(e) => setDistance(e.target.value)}
            />
          </label>
          <span className="muted">mm</span>
          <button className="primary" disabled={!ready}>
            Set scale
          </button>
        </div>
      </form>

      {a && !tracing && (
        <div className="group">
          <h3>Position of A</h3>
          <p className="hint">
            {task === 'place'
              ? 'Click where A belongs on the model. Corners snap.'
              : 'Type where A belongs in millimetres, or pick it on the model.'}
          </p>
          <div className="pair">
            {([0, 1] as const).map((i) => (
              <NumberField
                key={axes[i].name}
                label={axes[i].name}
                name={`Point A ${axes[i].name} in millimetres`}
                value={a[i] * axes[i].sign}
                onValue={(v) => move(i, v)}
              />
            ))}
            <span className="muted">mm</span>
          </div>
          <button
            aria-pressed={task === 'place'}
            disabled={!d.visible}
            onClick={() => onTask(task === 'place' ? null : 'place')}
          >
            Pick on model
          </button>
        </div>
      )}
      <p className={`fit-state ${d.scaled && d.placed ? '' : 'warn'}`} role="status" aria-label="Drawing accuracy">
        {!d.scaled
          ? 'Not to scale yet.'
          : `1 px is ${number(d.scale, 3)} mm.${d.placed ? '' : ' Not positioned yet.'}`}
      </p>
    </>
  );
}
