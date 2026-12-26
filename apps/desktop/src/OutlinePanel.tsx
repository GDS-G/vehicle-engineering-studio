import { useEffect, useState } from 'react';
import { NumberField } from './DrawingPanel';
import type { Drawing, FixedView, Point } from './drawing';
import { number } from './model';
import { AXES, basisOf, BODY_NAMES, fromFlat, halfway, isExtra, isHalf, lineSize, mirrored, MOST_POINTS, outdated, pastMiddle, toFlat, topBeside, underside, type Extra, type Part, type Plane } from './outline';
import { leastPoints, type OutlineEditor } from './useOutlines';

type ListProps = {
  /** The outline of the body. */
  body: OutlineEditor;
  /** Openings and panel lines. */
  extras: OutlineEditor[];
  /** The line that is edited. */
  chosen: OutlineEditor | null;
  /** null stands for the outline of the body. */
  onChoose: (id: string | null) => void;
  onAdd: (kind: Extra) => void;
};

/** The parts that a panel line can belong to, and the planes that show them. */
const PARTS: Record<Part, { name: string; planes: Plane[] }> = {
  hood: { name: 'Hood', planes: ['side', 'plan'] },
  trunk: { name: 'Trunk or tailgate', planes: ['side', 'plan'] },
  front_door: { name: 'Front door', planes: ['side'] },
  rear_door: { name: 'Rear door', planes: ['side'] },
  front_bumper: { name: 'Front bumper', planes: ['side', 'plan', 'front'] },
  rear_bumper: { name: 'Rear bumper', planes: ['side', 'plan', 'rear'] },
  other: { name: 'Another part', planes: ['side', 'plan', 'front', 'rear'] },
};

/** The lines of a view. One of them is edited at a time, and the others are drawn thin. */
export function OutlineList({ body, extras, chosen, onChoose, onAdd }: ListProps) {
  return (
    <section className="group" aria-labelledby="lines-title">
      <h3 id="lines-title">Lines in this view</h3>
      <ul className="lines">
        {[body, ...extras].map((each) => (
          <li key={each.id}>
            <button aria-pressed={each === chosen} onClick={() => onChoose(each === body ? null : each.id)}>
              {isExtra(each.kind) ? each.name || 'Without a name' : BODY_NAMES[each.kind]}
            </button>
            {each.kind === 'panel' && <span className="muted">{each.panel ? PARTS[each.panel].name : 'Panel line'}</span>}
            {each.changed && each !== chosen && <span className="badge">Not saved</span>}
            {/* It stays while it is chosen, so that Undo can bring it back. */}
            {isExtra(each.kind) && !each.changed && each.canUndo && !each.outline.points.length && <span className="muted">Deleted</span>}
          </li>
        ))}
      </ul>
      <div className="actions">
        <button onClick={() => onAdd('opening')}>Add opening</button>
        <button onClick={() => onAdd('panel')}>Add panel line</button>
      </div>
    </section>
  );
}

/** What a build makes of a finished outline from the front or the rear. */
const SHAPES = {
  front: 'A build sets the width of the body by this line. The roof keeps to a section, if the project has one.',
  rear: 'Without a front outline, a build sets the width of the body by this line. The roof keeps to a section, if the project has one. No build makes a tailgate from this line yet.',
  /** Of a rear outline beside a saved one from the front. */
  measured: 'The front outline sets the width of the body. A build only measures how far the body is from this line, and makes no tailgate from it yet.',
} as const;
/** An upper end further from the middle than this is a line that stops too early, in millimetres. */
const BESIDE = 100;
/** More flat underside than this at the start of the line, in millimetres, can cost the whole body. */
const UNDERSIDE = 150;

/** What an opening does in the built vehicle, by the plane it is drawn in. */
const EFFECT = {
  side: 'It cuts through both sides of the vehicle.',
  plan: 'It cuts only the skin from above, to show the engine bay or the trunk.',
  front: 'It cuts the windshield if it lies above the hood, and the nose if it lies lower.',
  rear: 'It cuts the rear window if it lies above the trunk, and the tail if it lies lower.',
} as const;

type Props = {
  view: FixedView;
  drawing: Drawing | undefined;
  /** The known size of the vehicle, if the project has one. */
  spec: { length_mm?: number | null; width_mm?: number | null; height_mm?: number | null } | null | undefined;
  editor: OutlineEditor;
  /** The project has an outline from the front. It counts before the one from the rear. */
  frontCounts: boolean;
  editing: boolean;
  onEdit: (on: boolean) => void;
  /** Outlines of this kind in the project. The studio edits one of them. */
  total: number;
  busy: boolean;
  /** What is wrong with the name of an added line, or null. */
  badName: string | null;
  /** Another panel line of this view that belongs to the same part. */
  double: string | null;
  /** The name that a panel line gets with its part. */
  nameFor: (part: Part | null) => string;
  /** Why the last try to save failed. */
  refused: string | undefined;
  onSave: () => void;
};

/** A larger difference from the known size, as a share of it, points to a wrong scale or position. */
const TOLERATED = 0.01;

/** An angle that may be unknown. Empty means not known, never zero. */
function Angle({ label, name, value, least, onValue, disabled }: {
  label: string;
  name: string;
  value: number | null;
  least: number;
  onValue: (v: number | null) => void;
  disabled?: boolean;
}) {
  const read = (text: string) => (text.trim() ? Number(text.trim().replace(',', '.')) : null);
  const [text, setText] = useState(value === null ? '' : String(value));
  useEffect(() => setText((old) => (read(old) === value ? old : value === null ? '' : String(value))), [value]);
  const typed = read(text);
  const bad = typed !== null && !(typed >= least && typed <= 15);
  return (
    <label>
      <span>{label}</span>
      <input
        inputMode="decimal"
        autoComplete="off"
        aria-label={name}
        aria-invalid={bad}
        disabled={disabled}
        value={text}
        title={`${least} to 15`}
        onChange={(e) => {
          setText(e.target.value);
          const next = read(e.target.value);
          if (next === null || (next >= least && next <= 15)) onValue(next);
        }}
        onBlur={() => bad && setText(value === null ? '' : String(value))}
      />
    </label>
  );
}

/** Trace and correct the outline of the vehicle from the side, of its left half in the other views, an opening or a panel line. */
export function OutlinePanel({ view, drawing: d, spec, editor, frontCounts, editing, onEdit, total, busy, badName, double, nameFor, refused, onSave }: Props) {
  const { kind, plane, name, panel, drawing: lay, outline, done, on, line, wrong, selected, act, saved, changed, conflict } = editor;
  const { points, corners } = outline;
  const plan = kind === 'plan';
  /** From the front or the rear. */
  const end = kind === 'front' || kind === 'rear' ? kind : null;
  const opening = kind === 'opening';
  const gap = kind === 'panel';
  const extra = isExtra(kind);
  /** The line may keep two ends. */
  const ends = isHalf(kind) || gap;
  const what = opening ? 'opening' : gap ? 'line' : 'outline';
  const twin = opening && done ? mirrored(plane, line) : null;
  const past = opening && done ? pastMiddle(plane, outline.points) : null;
  const least = leastPoints(kind);
  const n = points.length;
  const ready = Boolean(d?.visible && d.scaled && d.placed);
  const old = d ? on.filter((was) => outdated(was, basisOf(view, d))).length : 0;
  const at = selected === null ? null : points[selected];
  const [length, across] = lineSize(kind, line);
  const beside = end && done && n > 1 ? topBeside(outline) : 0;
  const flat = end && done && n > 1 ? underside(line) : 0;
  const known = extra ? [] : [
    end ? { name: 'Width', traced: length, real: spec?.width_mm } : { name: 'Length', traced: length, real: spec?.length_mm },
    plan
      ? { name: 'Width', traced: across, real: spec?.width_mm }
      : { name: 'Height', traced: across, real: spec?.height_mm },
  ].filter((row) => row.real);

  /** For the keyboard: a new point to be moved or typed. It goes on past the last one. */
  function add() {
    if (at && selected !== null && (outline.closed || selected < n - 1)) {
      return act({ type: 'insert', index: selected + 1, at: halfway(outline, selected) });
    }
    if (done || !d) return;
    const [a, b] = points.slice(-2);
    const next: Point = b ? [2 * b[0] - a[0], 2 * b[1] - a[1]] : a ? [a[0] + (plan ? -100 : 100), a[1]] : toFlat(view, d.at);
    act({ type: 'add', at: next, on: basisOf(view, d) });
  }
  const step = (by: number) => act({ type: 'select', index: selected === null ? 0 : (selected + by + n) % n });

  return (
    <section className="group outline" aria-labelledby="outline-title">
      <h3 id="outline-title">
        {isExtra(kind) ? (opening ? 'Opening' : 'Panel line') : BODY_NAMES[kind]}
        {changed ? <span className="badge">Not saved</span> : n > 0 && <span className="muted">Saved</span>}
      </h3>
      {gap && (
        <>
          <label className="named">
            <span>Part</span>
            <select
              value={panel ?? ''}
              onChange={(e) => {
                const part = (e.target.value || null) as Part | null;
                act({ type: 'part', panel: part, name: nameFor(part) });
              }}
            >
              <option value="">Not given</option>
              {(Object.keys(PARTS) as Part[])
                .filter((part) => part === panel || PARTS[part].planes.includes(plane))
                .map((part) => (
                  <option key={part} value={part}>
                    {PARTS[part].name}
                  </option>
                ))}
            </select>
          </label>
          {panel === 'front_door' && <p className="hint">On a car with two doors, each door is a front door.</p>}
          {double && <p className="warn">The line {double} is for the same part in this view. A build needs one line, so remove one of them.</p>}
        </>
      )}
      {extra && (
        <>
          <label className="named">
            <span>Name</span>
            <input
              value={name}
              autoComplete="off"
              spellCheck={false}
              aria-invalid={badName !== null}
              aria-describedby={badName ? 'line-name-note' : undefined}
              onChange={(e) => act({ type: 'name', name: e.target.value.toLowerCase().replace(/\s/g, '-') })}
            />
          </label>
          {badName && (
            <p id="line-name-note" className="form-error">
              {badName}
            </p>
          )}
        </>
      )}
      <p className="hint">
        {!ready && !n && 'Set the scale and the position of A first.'}
        {ready && !editing && !n && !ends && `Click along the edge of the ${opening ? 'opening' : 'body'} on the drawing, then close the line.`}
        {(editing ? !done : !n) && gap && 'Trace the middle of the gap. The line may go all the way round, or end at another edge. '}
        {(editing ? !done : !n) && gap && plane !== 'side' && `Trace the left half only. In this view it is on the ${view === 'top' || view === 'rear' ? 'left' : 'right'}. `}
        {(editing ? !done : ready && !n) &&
          plan &&
          `Trace the left half, from the middle of the nose to the middle of the tail. In this view it is on the ${view === 'top' ? 'left' : 'right'}. `}
        {(editing ? !done : ready && !n) && end && (
          <>
            Trace the <strong>left half</strong> only, from the lower edge of the side up to the middle of the roof. Leave out the flat
            underside. The left side of the vehicle is on the <strong>{end === 'rear' ? 'left' : 'right'}</strong> of this view. Go{' '}
            <strong>without mirrors</strong>: the written width does not count them.{' '}
          </>
        )}
        {editing && !done && n < least && 'Click points along the edge.'}
        {editing && !done && n >= least && `Click the ${ends ? 'last' : 'first'} point again to ${ends ? 'finish' : 'close'} the line${gap && n > 2 ? ', or the first one to close it' : ''}.`}
        {editing && done && 'Drag a point to correct it. Double-click the line to add one.'}
        {!editing && n > 0 && `Points cannot be changed until you edit the ${what}.`}
      </p>
      <div className="actions">
        <button
          className={n || !ready ? '' : 'primary'}
          aria-pressed={editing}
          disabled={!editing && !ready && !done}
          onClick={() => onEdit(!editing)}
        >
          {done ? `Edit ${what}` : `Trace ${what}`}
        </button>
        <button disabled={!editor.canUndo} onClick={() => act({ type: 'undo' })} title="Undo (Ctrl+Z)">
          Undo
        </button>
        <button disabled={!editor.canRedo} onClick={() => act({ type: 'redo' })} title="Redo (Ctrl+Y)">
          Redo
        </button>
      </div>
      {conflict && (
        <div className="notice">
          <p className="warn">
            {saved
              ? `Somebody else saved another version of this ${what} while you changed yours.`
              : `Somebody else removed this ${what} from the project.`}
          </p>
          <button onClick={() => act({ type: 'take', saved })}>{saved ? 'Use the saved version' : 'Remove mine too'}</button>
          <button onClick={() => act({ type: 'rebase', saved })}>Keep mine</button>
        </div>
      )}
      {changed && !conflict && (
        <>
          {n === 0 && <p>The project still has this {what}. Undo brings it back here.</p>}
          {refused && (
            <p className="form-error" role="alert">
              {refused}
            </p>
          )}
          <button className="primary" disabled={busy || (n > 0 && (wrong !== null || badName !== null))} onClick={onSave}>
            {n > 0 ? `Save ${what}` : 'Remove from project'}
          </button>
        </>
      )}
      {d && old > 0 && (
        <div className="notice">
          <p className="warn">
            The drawing was scaled or moved after {old === 1 ? '1 point was' : `${old} points were`} placed on it.{' '}
            {old === 1 ? 'It keeps its' : 'They keep their'} millimetres for now.
          </p>
          <button onClick={() => act({ type: 'follow', to: basisOf(view, d) })}>
            Move {old === 1 ? 'it' : 'them'} with the drawing
          </button>
          <button onClick={() => act({ type: 'keep', to: basisOf(view, d) })}>Keep the millimetres</button>
        </div>
      )}
      {editing && (
        <>
          <div className="actions">
            <button disabled={n >= MOST_POINTS || (done && (!at || (!outline.closed && selected === n - 1)))} onClick={add}>
              {at && (outline.closed || selected! < n - 1) ? 'Add point after' : 'Add point'}
            </button>
            {!done && (
              <button disabled={n < least} onClick={() => act({ type: 'close' })} title="Enter in the view">
                {ends ? 'Finish line' : 'Close line'}
              </button>
            )}
            {!done && gap && (
              <button disabled={n < 3} onClick={() => act({ type: 'close', ring: true })}>
                Close line
              </button>
            )}
            {done && ends && <button onClick={() => act({ type: 'reopen' })}>Continue line</button>}
          </div>
          {n > 0 && (
            <div className="pair stepper">
              <button aria-label="Previous point" title="Previous point ([ in the view)" onClick={() => step(-1)}>
                ‹
              </button>
              <span role="status" aria-label="Selected point">
                {selected === null ? 'No point selected' : `Point ${selected + 1} of ${n}`}
              </span>
              <button aria-label="Next point" title="Next point (] in the view)" onClick={() => step(1)}>
                ›
              </button>
            </div>
          )}
          {at && selected !== null && (
            <>
              <div className="pair" key={selected}>
                {AXES[plane].map((axis, k) => (
                  <NumberField
                    key={axis}
                    label={axis}
                    name={`Outline point ${axis} in millimetres`}
                    value={at[k]}
                    onValue={(v) => {
                      if (v === at[k]) return;
                      const next: Point = [at[0], at[1]];
                      next[k] = v;
                      act({ type: 'move', index: selected, at: next, tag: `type ${selected} ${axis}`, on: null });
                    }}
                  />
                ))}
                <span className="muted">mm</span>
              </div>
              <label className="check">
                <input
                  type="checkbox"
                  checked={corners.includes(selected)}
                  onChange={() => act({ type: 'corner', index: selected })}
                />
                Corner
              </label>
              <button onClick={() => act({ type: 'remove', index: selected })} title="Delete point (Delete in the view)">
                Delete point
              </button>
            </>
          )}
        </>
      )}
      {n > 0 && (
        <>
          <p role="status" aria-label="Outline state" className={wrong ? 'warn' : ''}>
            {wrong
              ? wrong.text
              : `${n} points, ${corners.length} ${corners.length === 1 ? 'corner' : 'corners'}. ${extra ? `${number(length, 0)} × ${number(across, 0)} mm` : `${number(length, 0)} mm ${end ? 'wide' : 'long'}, ${plan ? `${number(across, 0)} mm wide` : `top ${number(across, 0)} mm above the ground`}`}.`}
          </p>
          {end && done && (
            <p className="hint">
              The right half is its mirror image. {SHAPES[end === 'rear' && frontCounts ? 'measured' : end]}
            </p>
          )}
          {flat > UNDERSIDE && (
            <p className="warn">
              The line begins with {number(flat, 0)} mm of flat underside. A build can lose the whole body over that. Delete those points,
              so that the line begins at the lower edge of the side.
            </p>
          )}
          {beside > BESIDE && (
            <p className="warn">
              The line ends {number(beside, 0)} mm beside the middle at the top. Continue it to the middle of the roof.
            </p>
          )}
          {opening && done && <p className="hint">{EFFECT[plane]}{twin === 'apart' && ' The same opening is cut on the other side.'}</p>}
          {gap && done && (
            <p className="hint">
              {plane === 'side' ? 'It stands for both sides of the vehicle.' : 'The right half is its mirror image.'} A build does not use
              panel lines yet.
            </p>
          )}
          {lay && (
            <div className="tilt">
              <div className="pair">
                <Angle
                  label="Tilt"
                  name="Tilt of the drawing in degrees"
                  value={lay.tilt_degrees ?? null}
                  least={-15}
                  onValue={(degrees) =>
                    act({
                      type: 'tilt',
                      tilt: degrees === null ? null : { sha256: lay.sha256, view: lay.view, degrees, error: lay.tilt_error_degrees ?? null },
                      tag: 'tilt',
                    })
                  }
                />
                <Angle
                  label="±"
                  name="Accuracy of the tilt in degrees"
                  value={lay.tilt_error_degrees ?? null}
                  least={0}
                  disabled={lay.tilt_degrees == null}
                  onValue={(error) =>
                    act({ type: 'tilt', tilt: { sha256: lay.sha256, view: lay.view, degrees: lay.tilt_degrees!, error }, tag: 'tilt error' })
                  }
                />
                <span className="muted">°</span>
              </div>
              <p className="hint">How many degrees the drawing looks down on the vehicle, or up if below zero. Leave it empty if you do not know.</p>
            </div>
          )}
          {twin === 'half' && <p className="hint">It ends at the middle of the vehicle, so it stands for both halves.</p>}
          {past && (
            <p className="warn">
              Point {past.index + 1} lies {number(past.by, 1)} mm past the middle, too far for a half. A build would make the
              opening too narrow. Set its Y to 0.
            </p>
          )}
          {editor.bulges.map(({ side, by, after, at: place }) => (
            <div className="notice" key={side}>
              <p className="warn">
                The smooth line goes {number(by, 0)} mm past your outermost point at the {side}. Add a point there and
                put it on the edge.
              </p>
              {editing && n < MOST_POINTS && (
                <button onClick={() => act({ type: 'insert', index: after + 1, at: place })}>Add point at the {side}</button>
              )}
            </div>
          ))}
          {done && known.length > 0 && (
            <table className="compare" aria-label="Traced size against the vehicle">
              <thead>
                <tr>
                  <th>mm</th>
                  <th>Traced</th>
                  <th>Vehicle</th>
                  <th>Differs</th>
                </tr>
              </thead>
              <tbody>
                {known.map(({ name, traced, real }) => (
                  <tr key={name}>
                    <th scope="row">{name}</th>
                    <td>{number(traced, 0)}</td>
                    <td>{number(real!, 0)}</td>
                    <td className={Math.abs(traced - real!) > real! * TOLERATED ? 'warn' : ''}>
                      {traced > real! ? '+' : ''}
                      {number(traced - real!, 0)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {!extra && saved && (total > 1 || saved.slug !== `${kind}-outline`) && (
            <p className="hint">
              This is {saved.slug}.{total > 1 && ` The project has ${total} outlines of this kind. The studio edits only this one.`}
            </p>
          )}
        </>
      )}
      {n > 0 && <button onClick={() => act({ type: 'clear' })}>{extra ? `Delete ${what}` : 'Clear outline'}</button>}
    </section>
  );
}

/** The keys that work while the view has the focus. Returns whether the key was used. */
export function outlineKey(
  event: { key: string; shiftKey: boolean; ctrlKey: boolean; metaKey: boolean; altKey: boolean },
  view: FixedView,
  { outline: { points }, selected, act }: OutlineEditor,
): boolean {
  if (event.ctrlKey || event.metaKey || event.altKey) return false;
  const n = points.length;
  const nudge = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[event.key];
  if (event.key === 'Enter') act({ type: 'close' });
  else if (n && (event.key === '[' || event.key === ']')) {
    act({ type: 'select', index: selected === null ? 0 : (selected + (event.key === ']' ? 1 : -1) + n) % n });
  } else if (selected === null) return false;
  else if (nudge) {
    const by = event.shiftKey ? 10 : 1;
    const [r, u] = fromFlat(view, points[selected]);
    act({
      type: 'move',
      index: selected,
      at: toFlat(view, [r + nudge[0] * by, u + nudge[1] * by]),
      tag: `nudge ${selected}`,
    });
  } else if (event.key === 'Delete' || event.key === 'Backspace') act({ type: 'remove', index: selected });
  else if (event.key === 'c') act({ type: 'corner', index: selected });
  else return false;
  return true;
}
