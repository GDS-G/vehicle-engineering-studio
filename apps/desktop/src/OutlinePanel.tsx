import { NumberField } from './DrawingPanel';
import type { Drawing, Point } from './drawing';
import { number } from './model';
import { basisOf, fromSide, halfway, MOST_POINTS, outdated, toSide, type SideView } from './outline';
import type { OutlineEditor } from './useOutlines';

type Props = {
  view: SideView;
  drawing: Drawing | undefined;
  /** The known size of the vehicle, if the project has one. */
  spec: { length_mm?: number | null; height_mm?: number | null } | null | undefined;
  editor: OutlineEditor;
  editing: boolean;
  onEdit: (on: boolean) => void;
};

/** A larger difference from the known size, as a share of it, points to a wrong scale or position. */
const TOLERATED = 0.01;

/** Trace and correct the outline of the side of the vehicle. */
export function OutlinePanel({ view, drawing: d, spec, editor, editing, onEdit }: Props) {
  const { outline, on, line, wrong, selected, act } = editor;
  const { points, corners, closed } = outline;
  const n = points.length;
  const ready = Boolean(d?.visible && d.scaled && d.placed);
  const old = d ? on.filter((was) => outdated(was, basisOf(view, d))).length : 0;
  const at = selected === null ? null : points[selected];
  const reach = (axis: 0 | 1, sign: 1 | -1) => line.reduce((m, p) => Math.max(m, p[axis] * sign), -Infinity);
  const [length, top] = [reach(0, 1) + reach(0, -1), reach(1, 1)];
  // Height counts from the ground, as it does for the vehicle.
  const known = [
    { name: 'Length', traced: length, real: spec?.length_mm },
    { name: 'Height', traced: top, real: spec?.height_mm },
  ].filter((row) => row.real);

  /** For the keyboard: a new point to be moved or typed. It goes on past the last one. */
  function add() {
    if (at && selected !== null && (closed || selected < n - 1)) {
      return act({ type: 'insert', index: selected + 1, at: halfway(outline, selected) });
    }
    if (closed || !d) return;
    const [a, b] = points.slice(-2);
    const next: Point = b ? [2 * b[0] - a[0], 2 * b[1] - a[1]] : a ? [a[0] + 100, a[1]] : toSide(view, d.at);
    act({ type: 'add', at: next, on: basisOf(view, d) });
  }
  const step = (by: number) => act({ type: 'select', index: selected === null ? 0 : (selected + by + n) % n });

  return (
    <section className="group outline" aria-labelledby="outline-title">
      <h3 id="outline-title">
        Side outline
        {n > 0 && <span className="badge">Not saved</span>}
      </h3>
      <p className="hint">
        {!ready && !n && 'Set the scale and the position of A first.'}
        {ready && !editing && !n && 'Click along the edge of the body on the drawing, then close the line.'}
        {editing && !closed && (n < 3 ? 'Click points along the edge.' : 'Click the first point again to close the line.')}
        {editing && closed && 'Drag a point to correct it. Double-click the line to add one.'}
        {!editing && n > 0 && 'Points cannot be changed until you edit the outline.'}
      </p>
      <div className="actions">
        <button
          className={n || !ready ? '' : 'primary'}
          aria-pressed={editing}
          disabled={!editing && !ready && !closed}
          onClick={() => onEdit(!editing)}
        >
          {closed ? 'Edit outline' : 'Trace outline'}
        </button>
        <button disabled={!editor.canUndo} onClick={() => act({ type: 'undo' })} title="Undo (Ctrl+Z)">
          Undo
        </button>
        <button disabled={!editor.canRedo} onClick={() => act({ type: 'redo' })} title="Redo (Ctrl+Y)">
          Redo
        </button>
      </div>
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
            <button disabled={n >= MOST_POINTS || (closed && !at)} onClick={add}>
              {at && (closed || selected! < n - 1) ? 'Add point after' : 'Add point'}
            </button>
            {!closed && (
              <button disabled={n < 3} onClick={() => act({ type: 'close' })} title="Close the line (Enter in the view)">
                Close line
              </button>
            )}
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
                {(['X', 'Z'] as const).map((axis, k) => (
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
              : `${n} points, ${corners.length} ${corners.length === 1 ? 'corner' : 'corners'}. ${number(length, 0)} mm long, top ${number(top, 0)} mm above the ground.`}
          </p>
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
          {closed && known.length > 0 && (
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
          <p className="unsaved">
            Outlines cannot be saved in the project yet. This one is lost when you close the
            project or the window.
          </p>
          <button onClick={() => act({ type: 'clear' })}>Clear outline</button>
        </>
      )}
    </section>
  );
}

/** The keys that work while the view has the focus. Returns whether the key was used. */
export function outlineKey(
  event: { key: string; shiftKey: boolean; ctrlKey: boolean; metaKey: boolean; altKey: boolean },
  view: SideView,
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
    const [r, u] = fromSide(view, points[selected]);
    act({
      type: 'move',
      index: selected,
      at: toSide(view, [r + nudge[0] * by, u + nudge[1] * by]),
      tag: `nudge ${selected}`,
    });
  } else if (event.key === 'Delete' || event.key === 'Backspace') act({ type: 'remove', index: selected });
  else if (event.key === 'c') act({ type: 'corner', index: selected });
  else return false;
  return true;
}
