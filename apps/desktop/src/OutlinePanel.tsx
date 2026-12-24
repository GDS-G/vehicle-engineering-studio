import { NumberField } from './DrawingPanel';
import type { Drawing, FixedView, Point } from './drawing';
import { number } from './model';
import { AXES, basisOf, fromFlat, halfway, lineSize, mirrored, MOST_POINTS, outdated, toFlat } from './outline';
import { leastPoints, type OutlineEditor } from './useOutlines';

type ListProps = {
  /** The side or the plan outline. Front and rear have none. */
  body: OutlineEditor | null;
  openings: OutlineEditor[];
  /** The line that is edited. */
  chosen: OutlineEditor | null;
  /** null stands for the side or plan outline. */
  onChoose: (id: string | null) => void;
  onAdd: () => void;
};

/** The lines of a view. One of them is edited at a time, and the others are drawn thin. */
export function OutlineList({ body, openings, chosen, onChoose, onAdd }: ListProps) {
  return (
    <section className="group" aria-labelledby="lines-title">
      <h3 id="lines-title">Lines in this view</h3>
      {body || openings.length ? (
        <ul className="lines">
          {[...(body ? [body] : []), ...openings].map((each) => (
            <li key={each.id}>
              <button aria-pressed={each === chosen} onClick={() => onChoose(each === body ? null : each.id)}>
                {each === body ? (each.kind === 'plan' ? 'Plan outline' : 'Side outline') : each.name || 'Without a name'}
              </button>
              {each.changed && each !== chosen && <span className="badge">Not saved</span>}
              {/* It stays while it is chosen, so that Undo can bring it back. */}
              {each.kind === 'opening' && !each.changed && each.canUndo && !each.outline.points.length && <span className="muted">Deleted</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="hint">No openings yet.</p>
      )}
      <button onClick={onAdd}>Add opening</button>
    </section>
  );
}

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
  editing: boolean;
  onEdit: (on: boolean) => void;
  /** Outlines of this kind in the project. The studio edits one of them. */
  total: number;
  busy: boolean;
  /** What is wrong with the name of an opening, or null. */
  badName: string | null;
  /** Why the last try to save failed. */
  refused: string | undefined;
  onSave: () => void;
};

/** A larger difference from the known size, as a share of it, points to a wrong scale or position. */
const TOLERATED = 0.01;

/** Trace and correct the outline of the vehicle from the side, of its left half in the plan, or an opening. */
export function OutlinePanel({ view, drawing: d, spec, editor, editing, onEdit, total, busy, badName, refused, onSave }: Props) {
  const { kind, plane, name, outline, done, on, line, wrong, selected, act, saved, changed, conflict } = editor;
  const { points, corners } = outline;
  const plan = kind === 'plan';
  const opening = kind === 'opening';
  const what = opening ? 'opening' : 'outline';
  const twin = opening && done ? mirrored(plane, line) : null;
  const least = leastPoints(kind);
  const n = points.length;
  const ready = Boolean(d?.visible && d.scaled && d.placed);
  const old = d ? on.filter((was) => outdated(was, basisOf(view, d))).length : 0;
  const at = selected === null ? null : points[selected];
  const [length, across] = lineSize(kind, line);
  const known = opening ? [] : [
    { name: 'Length', traced: length, real: spec?.length_mm },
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
        {opening ? 'Opening' : plan ? 'Plan outline' : 'Side outline'}
        {changed ? <span className="badge">Not saved</span> : n > 0 && <span className="muted">Saved</span>}
      </h3>
      {opening && (
        <>
          <label className="named">
            <span>Name</span>
            <input
              value={name}
              autoComplete="off"
              spellCheck={false}
              aria-invalid={badName !== null}
              aria-describedby={badName ? 'opening-name-note' : undefined}
              onChange={(e) => act({ type: 'name', name: e.target.value.toLowerCase().replace(/\s/g, '-') })}
            />
          </label>
          {badName && (
            <p id="opening-name-note" className="form-error">
              {badName}
            </p>
          )}
        </>
      )}
      <p className="hint">
        {!ready && !n && 'Set the scale and the position of A first.'}
        {ready && !editing && !n && !plan && `Click along the edge of the ${opening ? 'opening' : 'body'} on the drawing, then close the line.`}
        {(editing ? !done : ready && !n) &&
          plan &&
          `Trace the left half, from the middle of the nose to the middle of the tail. In this view it is on the ${view === 'top' ? 'left' : 'right'}. `}
        {editing && !done && n < least && 'Click points along the edge.'}
        {editing && !done && n >= least && `Click the ${plan ? 'last' : 'first'} point again to ${plan ? 'finish' : 'close'} the line.`}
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
            <button disabled={n >= MOST_POINTS || (done && (!at || (plan && selected === n - 1)))} onClick={add}>
              {at && (outline.closed || selected! < n - 1) ? 'Add point after' : 'Add point'}
            </button>
            {!done && (
              <button disabled={n < least} onClick={() => act({ type: 'close' })} title="Enter in the view">
                {plan ? 'Finish line' : 'Close line'}
              </button>
            )}
            {done && plan && <button onClick={() => act({ type: 'reopen' })}>Continue line</button>}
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
              : `${n} points, ${corners.length} ${corners.length === 1 ? 'corner' : 'corners'}. ${opening ? `${number(length, 0)} × ${number(across, 0)} mm` : `${number(length, 0)} mm long, ${plan ? `${number(across, 0)} mm wide` : `top ${number(across, 0)} mm above the ground`}`}.`}
          </p>
          {opening && done && <p className="hint">{EFFECT[plane]}{twin === 'apart' && ' The same opening is cut on the other side.'}</p>}
          {twin === 'half' &&
            (plane === 'plan' ? (
              <p className="hint">It ends at the middle of the vehicle, so it stands for both halves.</p>
            ) : (
              <p className="warn">
                It ends at the middle of the vehicle. From the front and the rear a build cannot join two halves yet, so trace
                the whole opening.
              </p>
            ))}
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
          {!opening && saved && (total > 1 || saved.slug !== `${kind}-outline`) && (
            <p className="hint">
              This is {saved.slug}.{total > 1 && ` The project has ${total} outlines of this kind. The studio edits only this one.`}
            </p>
          )}
        </>
      )}
      {n > 0 && <button onClick={() => act({ type: 'clear' })}>{opening ? 'Delete opening' : 'Clear outline'}</button>}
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
