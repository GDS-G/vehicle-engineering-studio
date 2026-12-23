// The form for the vehicle specification. The written sizes apply. Traced ones are shown beside them.
import { useEffect, useState, type FormEvent } from 'react';
import type { Project } from './api';
import type { VehicleSpec } from './contracts.gen';
import {
  compareSize,
  fourthLength,
  number,
  rebaseForm,
  sameForm,
  sameSpec,
  setSize,
  SIZES,
  specForm,
  specProblems,
  toSpec,
  type Size,
  type SpecForm as Form,
} from './model';
import type { useSave } from './useOutlines';

/** Sizes measured on the finished outlines of this window. */
export type TracedSizes = Partial<Record<Size, { from: string; value: number }[]>>;
type Open = { form: Form; base: VehicleSpec | null };

/** Lives in the studio, so that selecting a part does not lose what was typed. */
export function useSpec(project: Project | undefined, saver: ReturnType<typeof useSave>) {
  const [open, setOpen] = useState<Open | null>(null);
  const [fresh] = useState(() => crypto.randomUUID());
  const [last, setLast] = useState<{ revision: number; spec: VehicleSpec } | null>(null);
  /** Sent without a certain answer. */
  const [sent, setSent] = useState<VehicleSpec[]>([]);
  const [refused, setRefused] = useState('');
  // After a save, older project data does not know it yet.
  const saved = last && project && project.revision < last.revision ? last.spec : (project?.vehicle_spec ?? null);
  const changed = open !== null && !sameForm(open.form, specForm(open.base));
  const newer = open !== null && !sameSpec(open.base, saved);
  const conflict = changed && newer && !sent.some((each) => sameSpec(each, saved));

  useEffect(() => {
    if (!newer || conflict) return;
    setOpen((old) => old && { form: rebaseForm(old.form, old.base, saved), base: saved });
  }, [newer, conflict, saved]);

  async function save() {
    const spec = open && toSpec(open.form, saved, fresh);
    if (!spec || conflict) return;
    setSent((old) => [...old, spec]);
    const result = await saver.save({ operation: 'set_vehicle_spec', args: spec }, 'Saved the vehicle sizes', (now) =>
      sameSpec(now.vehicle_spec, spec),
    );
    if (typeof result === 'string') return setRefused(result);
    setLast({ revision: result, spec });
    close();
  }
  function close() {
    setOpen(null);
    setSent([]);
    setRefused('');
  }
  return {
    form: open?.form ?? null,
    saved,
    changed,
    conflict,
    refused,
    busy: saver.busy,
    start: () => setOpen({ form: specForm(saved), base: saved }),
    edit: (form: Form) => {
      setOpen((old) => old && { ...old, form });
      setRefused('');
    },
    /** Take the newer version, or put only the own changes on it. */
    settle: (mine: boolean) => {
      setOpen((old) => old && { form: mine ? rebaseForm(old.form, old.base, saved) : specForm(saved), base: saved });
      setRefused('');
    },
    save,
    close,
  };
}
export type SpecEditor = ReturnType<typeof useSpec>;

const GROUPS: [string, Size[]][] = [
  ['Length', ['length_mm', 'wheelbase_mm', 'front_overhang_mm', 'rear_overhang_mm']],
  ['Width and height', ['width_mm', 'height_mm', 'track_mm']],
  ['Wheels', ['rim_diameter_in']],
];
const signed = (value: number, digits: number) => `${value > 0 ? '+' : ''}${number(value, digits)}`;

export function SpecForm({ spec, traced }: { spec: SpecEditor; traced: TracedSizes }) {
  const { edit, conflict, refused, busy, changed } = spec;
  const form = spec.form!;
  const wrong = specProblems(form);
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
            inputMode="decimal"
            autoComplete="off"
            aria-label={`${label} in ${unit}`}
            aria-invalid={Boolean(wrong[size]) && !empty}
            aria-describedby={wrong[size] ? `spec-${size}-note` : undefined}
            value={form.text[size]}
            onChange={(e) => edit(setSize(form, size, e.target.value))}
          />
          <span>{unit === 'inches' ? 'in' : 'mm'}</span>
        </label>
        {empty && (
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
