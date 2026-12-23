// The form for the vehicle specification. The written sizes apply. Traced ones are shown beside them.
import { useEffect, useState, type FormEvent } from 'react';
import { api, type Project } from './api';
import type { VehicleSpec } from './contracts.gen';
import {
  CHOICES,
  choices,
  compareSize,
  fourthLength,
  isOptional,
  number,
  rebaseForm,
  sameForm,
  sameSpec,
  setSize,
  SIZES,
  specForm,
  specProblems,
  specWarnings,
  toSpec,
  type Size,
  type SpecForm as Form,
} from './model';
import type { useSave } from './useOutlines';

/** Sizes measured on the finished outlines of this window. */
export type TracedSizes = Partial<Record<Size, { from: string; value: number }[]>>;
type Open = {
  form: Form;
  /** The version the form started from, and then what was sent since without a certain answer. */
  seen: [VehicleSpec | null, ...VehicleSpec[]];
};

/** A project keeps its vehicle ID for good, also after a rollback to a revision without sizes. */
async function vehicleId(project: Project): Promise<string | null> {
  const all = await api.revisions(project.project_id, project.revision + 1);
  // Old projects did not record their commands.
  for (const { revision, operation } of all) {
    if (operation !== 'set_vehicle_spec' && operation !== null) continue;
    const { vehicle_spec } = await api.snapshot(project.project_id, revision);
    if (vehicle_spec) return vehicle_spec.vehicle_id;
  }
  return null;
}

/** Lives in the studio, so that selecting a part does not lose what was typed. */
export function useSpec(project: Project | undefined, saver: ReturnType<typeof useSave>) {
  const [open, setOpen] = useState<Open | null>(null);
  const [fresh] = useState(() => crypto.randomUUID());
  const [last, setLast] = useState<{ revision: number; spec: VehicleSpec } | null>(null);
  const [looking, setLooking] = useState(false);
  const [refused, setRefused] = useState('');
  // After a save, older project data does not know it yet.
  const saved = last && project && project.revision < last.revision ? last.spec : (project?.vehicle_spec ?? null);
  const changed = open !== null && open.seen.some((each) => !sameForm(open.form, specForm(each)));
  const newer = open !== null && !sameSpec(open.seen[0], saved);
  const conflict = changed && newer && !open.seen.some((each) => sameSpec(each, saved));

  /** Goes on from the version in the project. What was sent on an older one can no longer arrive. */
  const rebase = (old: Open | null): Open | null =>
    old && { form: rebaseForm(old.form, old.seen, saved).form, seen: [saved] };
  useEffect(() => {
    if (newer && !conflict) setOpen(rebase);
  }, [newer, conflict, saved]);

  async function save() {
    if (!open || !project || conflict || looking) return;
    let id = saved?.vehicle_id;
    if (!id) {
      setLooking(true);
      try {
        id = (await vehicleId(project)) ?? fresh;
      } catch (e) {
        return setRefused(`The sizes were not saved. ${(e as Error).message}`);
      } finally {
        setLooking(false);
      }
    }
    const spec = toSpec(open.form, saved, id);
    if (!spec) return;
    setOpen((old) => old && { ...old, seen: [...old.seen, spec] });
    const result = await saver.save({ operation: 'set_vehicle_spec', args: spec }, 'Saved the vehicle sizes', (now) =>
      sameSpec(now.vehicle_spec, spec),
    );
    if (typeof result === 'string') return setRefused(result);
    setLast({ revision: result, spec });
    close();
  }
  function close() {
    setOpen(null);
    setRefused('');
  }
  return {
    form: open?.form ?? null,
    saved,
    changed,
    conflict,
    /** What somebody else changed differently from here. */
    both: open && conflict ? rebaseForm(open.form, open.seen, saved).both : [],
    refused,
    busy: saver.busy || looking,
    start: () => setOpen({ form: specForm(saved), seen: [saved] }),
    edit: (form: Form) => {
      setOpen((old) => old && { ...old, form });
      setRefused('');
    },
    /** Take the newer version, or put only the own changes on it. */
    settle: (mine: boolean) => {
      setOpen((old) => (mine ? rebase(old) : { form: specForm(saved), seen: [saved] }));
      setRefused('');
    },
    save,
    close,
  };
}
export type SpecEditor = ReturnType<typeof useSpec>;

const GROUPS: [string, Size[]][] = [
  ['Length', ['length_mm', 'wheelbase_mm', 'front_overhang_mm', 'rear_overhang_mm']],
  ['Width and height', ['width_mm', 'height_mm', 'front_track_mm', 'rear_track_mm']],
  ['Wheels', ['rim_diameter_in', 'tyre_diameter_mm', 'tyre_width_mm']],
];
const signed = (value: number, digits: number) => `${value > 0 ? '+' : ''}${number(value, digits)}`;

export function SpecForm({ spec, traced }: { spec: SpecEditor; traced: TracedSizes }) {
  const { edit, conflict, both, refused, busy, changed } = spec;
  const form = spec.form!;
  const wrong = specProblems(form);
  const odd = specWarnings(form);
  const fourth = fourthLength(form);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (changed && !conflict && !busy && !Object.keys(wrong).length) void spec.save();
  };
  /** An empty text is only not filled in yet. Anything else is a mistake. */
  const note = (key: 'name' | 'provenance') =>
    wrong[key] && (
      <p id={`spec-${key}-note`} className={form[key].trim() ? 'form-error' : 'hint'}>
        {wrong[key]}
      </p>
    );

  function field(size: Size) {
    const label = SIZES[size];
    const unit = size === 'rim_diameter_in' ? 'inches' : 'millimetres';
    const empty = !form.text[size].trim();
    return (
      <div className="size" key={size}>
        <label>
          <span>{label}</span>
          <input
            id={`spec-${size}`}
            inputMode="decimal"
            autoComplete="off"
            aria-label={`${label} in ${unit}`}
            aria-invalid={Boolean(wrong[size]) && !empty}
            aria-describedby={wrong[size] || odd[size] || (empty && isOptional(size)) ? `spec-${size}-note` : undefined}
            value={form.text[size]}
            onChange={(e) => edit(setSize(form, size, e.target.value))}
          />
          <span>{unit === 'inches' ? 'in' : 'mm'}</span>
        </label>
        {empty && isOptional(size) && (
          <p id={`spec-${size}-note`} className="hint">
            Not given. A build then leaves out the wheel openings{form.choice.construction === 'ladder' ? '' : ' and the frame'}.
          </p>
        )}
        {empty && !isOptional(size) && (
          <label className="why">
            <span>Unknown</span>
            <input
              aria-label={`Why ${label.toLowerCase()} is unknown`}
              aria-invalid={Boolean(wrong[size])}
              value={form.reasons[size]}
              onChange={(e) => edit({ ...form, reasons: { ...form.reasons, [size]: e.target.value } })}
            />
          </label>
        )}
        {wrong[size] && (
          <p id={`spec-${size}-note`} className="form-error">
            {wrong[size]}
          </p>
        )}
        {!wrong[size] && odd[size] && (
          <p id={`spec-${size}-note`} className="warn">
            {odd[size]} You can save it like this.
          </p>
        )}
        {empty && fourth?.size === size && (
          <p className="offer">
            The other lengths leave {number(fourth.value, 3)} mm.
            <button type="button" onClick={() => edit(setSize(form, size, String(fourth.value), 'lengths'))}>
              Use {number(fourth.value, 3)} mm
            </button>
          </p>
        )}
        {traced[size]?.map(({ from, value }) => {
          const { by, percent } = compareSize(form, size, value);
          const round = Math.round(value);
          return (
            <p className="offer" key={from}>
              {from}: {number(value, 0)} mm{by !== null && `, ${signed(by, 0)} mm (${signed(percent!, 1)} %)`}
              {empty && (
                <button type="button" onClick={() => edit(setSize(form, size, String(round), 'drawing'))}>
                  Use {number(round, 0)} mm
                </button>
              )}
            </p>
          );
        })}
      </div>
    );
  }

  return (
    <form className="spec" onSubmit={submit} aria-label="Vehicle sizes" autoComplete="off">
      <fieldset className="plain" disabled={busy}>
        <label className="wide">
          <span>Name</span>
          <input
            value={form.name}
            aria-describedby={wrong.name ? 'spec-name-note' : undefined}
            onChange={(e) => edit({ ...form, name: e.target.value })}
          />
        </label>
        {note('name')}
        {choices.map((choice) => (
          <label key={choice}>
            <span>{CHOICES[choice].label}</span>
            <select
              id={`spec-${choice}`}
              value={form.choice[choice]}
              onChange={(e) => edit({ ...form, choice: { ...form.choice, [choice]: e.target.value } })}
            >
              <option value="">Not chosen</option>
              {Object.entries(CHOICES[choice].values).map(([value, name]) => (
                <option key={value} value={value}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        ))}
        {GROUPS.map(([title, group]) => (
          <div role="group" aria-label={title} key={title}>
            <h4>{title}</h4>
            {group.map(field)}
          </div>
        ))}
        <label className="wide">
          <span>Where the sizes come from</span>
          <textarea
            rows={3}
            value={form.provenance}
            aria-describedby={wrong.provenance ? 'spec-provenance-note' : undefined}
            onChange={(e) => edit({ ...form, provenance: e.target.value })}
          />
        </label>
        {note('provenance')}
        {conflict && (
          <div className="notice">
            <p className="warn">Somebody else changed the vehicle sizes while you changed yours.</p>
            {both.length > 0 && <p>Both changed: {both.join(', ')}. Yours would replace theirs there.</p>}
            <button type="button" onClick={() => spec.settle(false)}>
              Use the saved sizes
            </button>
            <button type="button" onClick={() => spec.settle(true)}>
              Put my changes on them
            </button>
          </div>
        )}
        {refused && !conflict && (
          <p className="form-error" role="alert">
            {refused}
          </p>
        )}
        <div className="actions">
          <button className="primary" disabled={!changed || conflict || Object.keys(wrong).length > 0}>
            Save sizes
          </button>
          <button type="button" onClick={spec.close}>
            {changed ? 'Discard changes' : 'Close'}
          </button>
        </div>
      </fieldset>
    </form>
  );
}
