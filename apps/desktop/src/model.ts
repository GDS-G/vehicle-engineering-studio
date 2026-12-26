// Read-only helpers over API data. Nothing here stores or changes project state.
import { Euler, MathUtils, Matrix4, Quaternion, Vector3 } from 'three';
import type { AssemblyData, FindingData, Instance, Part, Project } from './api';
import type { VehicleSpec } from './contracts.gen';

export type Vec3 = [number, number, number];

export const EMPTY: AssemblyData = { materials: [], parts: [], instances: [], joints: [], mates: [] };

export const partOf = (assembly: AssemblyData, item: Instance): Part =>
  assembly.parts.find((p) => p.part_id === item.part_id && p.revision === item.part_revision)!;

export function localMatrix(t: { translation_mm: Vec3; rotation_xyzw: Vec3 | number[] }): Matrix4 {
  const [x, y, z, w] = t.rotation_xyzw;
  return new Matrix4().compose(
    new Vector3(...t.translation_mm),
    // Stored quaternions may be slightly off unit length. The API normalises them on use too.
    new Quaternion(x, y, z, w).normalize(),
    new Vector3(1, 1, 1),
  );
}

/** Rest pose of each instance in the vehicle frame, for display. The API owns fit checks. */
export function worldMatrices(
  instances: Instance[],
  moved?: { id: string; translation: Vec3 },
): Map<string, Matrix4> {
  const byId = new Map(instances.map((i) => [i.instance_id, i]));
  const world = new Map<string, Matrix4>();
  const resolve = (item: Instance): Matrix4 => {
    const known = world.get(item.instance_id);
    if (known) return known;
    const local = localMatrix(
      moved?.id === item.instance_id
        ? { ...item.transform, translation_mm: moved.translation }
        : item.transform,
    );
    const parent = item.parent_id ? byId.get(item.parent_id) : undefined;
    const result = parent ? resolve(parent).clone().multiply(local) : local;
    world.set(item.instance_id, result);
    return result;
  };
  instances.forEach(resolve);
  return world;
}

export function childrenOf(instances: Instance[]): Map<string | null, Instance[]> {
  const children = new Map<string | null, Instance[]>();
  for (const item of instances) {
    const list = children.get(item.parent_id);
    if (list) list.push(item);
    else children.set(item.parent_id, [item]);
  }
  return children;
}

export function subtree(instances: Instance[], root: string): Set<string> {
  const children = childrenOf(instances);
  const found = new Set<string>();
  const queue = [root];
  for (let id = queue.pop(); id; id = queue.pop()) {
    found.add(id);
    queue.push(...(children.get(id) ?? []).map((i) => i.instance_id));
  }
  return found;
}

/** Yaw, pitch, roll in degrees about Z, Y, X. */
export function yawPitchRoll(q: number[]): Vec3 {
  const e = new Euler().setFromQuaternion(new Quaternion(q[0], q[1], q[2], q[3]), 'ZYX');
  return [e.z, e.y, e.x].map(MathUtils.radToDeg) as Vec3;
}

export function number(value: number, digits = 2): string {
  const text = value.toFixed(digits).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
  return text === '-0' ? '0' : text.replace('-', '−');
}
/** How much space a file takes. */
export const fileSize = (bytes: number) => {
  const [unit, per] = bytes >= 1e9 ? ['GB', 1e9] : bytes >= 1e6 ? ['MB', 1e6] : ['kB', 1e3];
  return bytes > 0 && bytes < 100 ? 'less than 1 kB' : `${number(bytes / per, 1)} ${unit}`;
};
export const vector = (v: number[], digits = 2) => v.map((n) => number(n, digits)).join(', ');
export const degrees = (radians: number) => `${number(MathUtils.radToDeg(radians))}°`;

/** Strict decimal input. Returns null for anything the API would not accept as a coordinate. */
export function parseMm(text: string): number | null {
  const clean = text.trim().replace('−', '-');
  if (!/^[+-]?(\d+\.?\d*|\.\d+)$/.test(clean)) return null;
  const value = Number(clean);
  return Math.abs(value) <= 1_000_000 ? value : null;
}

// One part can miss several files. Only the message tells those findings apart.
export const findingKey = (f: FindingData) =>
  [f.rule, ...f.subject_ids, f.rule === 'artifact-missing' ? f.message : ''].join(':');

/**
 * Most findings name instances. A missing file names a part, so it concerns every instance of it, or only those
 * of one part revision if the finding has one.
 */
export const concerns = (f: FindingData, item: Instance) =>
  f.subject_ids.includes(item.instance_id) ||
  (f.subject_ids.includes(item.part_id) && (f.part_revision ?? item.part_revision) === item.part_revision);

export const when = (utc: string) =>
  new Date(utc).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'medium' });

export function measured(f: FindingData): string {
  if (f.measured === null || f.allowed === null) return '';
  return f.units === 'rad'
    ? `${degrees(f.measured)} (limit ${degrees(f.allowed)})`
    : `${number(f.measured)} mm (limit ${number(f.allowed)} mm)`;
}

/** What one revision changed, from two consecutive immutable snapshots. */
export function describeChange(before: Project | null, after: Project): string {
  if (!before) return 'Project created';
  const a = before.assembly ?? EMPTY;
  const b = after.assembly ?? EMPTY;
  const same = (x: unknown, y: unknown) => JSON.stringify(x) === JSON.stringify(y);
  const notes: string[] = [];
  for (const part of b.parts) {
    if (!a.parts.some((p) => p.part_id === part.part_id && p.revision === part.revision)) {
      notes.push(`Defined part ${part.slug}, part revision ${part.revision}`);
    }
  }
  for (const item of b.materials) {
    const old = a.materials.find((m) => m.material_id === item.material_id);
    if (!same(old, item)) notes.push(`${old ? 'Changed' : 'Defined'} material ${item.slug}`);
  }
  for (const item of b.instances) {
    const old = a.instances.find((i) => i.instance_id === item.instance_id);
    if (!old) notes.push(`Attached ${item.slug}`);
    else if (!same(old, item)) {
      const delta = item.transform.translation_mm.map(
        (v, i) => v - old.transform.translation_mm[i],
      );
      const onlyMoved = same({ ...old, transform: 0 }, { ...item, transform: 0 });
      const turned = !same(old.transform.rotation_xyzw, item.transform.rotation_xyzw);
      if (onlyMoved && !turned) notes.push(`Moved ${item.slug} by ${vector(delta)} mm`);
      else notes.push(`Changed ${item.slug}`);
    }
  }
  for (const item of a.instances) {
    if (!b.instances.some((i) => i.instance_id === item.instance_id)) {
      notes.push(`Detached ${item.slug}`);
    }
  }
  for (const item of b.joints) {
    const old = a.joints.find((j) => j.joint_id === item.joint_id);
    if (!same(old, item)) notes.push(`${old ? 'Changed' : 'Defined'} joint ${item.slug}`);
  }
  // Only a rollback removes parts or materials.
  for (const [kind, old, now] of [
    ['part', a.parts.map((p) => p.slug), b.parts.map((p) => p.slug)],
    ['material', a.materials.map((m) => m.slug), b.materials.map((m) => m.slug)],
  ] as const) {
    for (const slug of old) if (!now.includes(slug)) notes.push(`Removed ${kind} ${slug}`);
  }
  const name = (id: string) => b.instances.find((i) => i.instance_id === id)?.slug ?? 'unknown';
  for (const item of b.mates) {
    const old = a.mates.find((m) => m.mate_id === item.mate_id);
    if (!same(old, item)) {
      notes.push(`Connected ${name(item.a.instance_id)} to ${name(item.b.instance_id)}`);
    }
  }
  // Detaching an instance also removes its links, so only report links between surviving instances.
  const kept = (id: string) => b.instances.some((i) => i.instance_id === id);
  for (const item of a.joints) {
    if (kept(item.child_instance_id) && !b.joints.some((j) => j.joint_id === item.joint_id)) {
      notes.push(`Removed joint ${item.slug}`);
    }
  }
  for (const item of a.mates) {
    const [from, to] = [item.a.instance_id, item.b.instance_id];
    if (kept(from) && kept(to) && !b.mates.some((m) => m.mate_id === item.mate_id)) {
      notes.push(`Disconnected ${name(from)} from ${name(to)}`);
    }
  }
  const steps = before.graph?.nodes ?? [];
  const nextSteps = after.graph?.nodes ?? [];
  for (const node of nextSteps) {
    const old = steps.find((n) => n.node_id === node.node_id);
    if (!same(old, node)) notes.push(`${old ? 'Changed' : 'Defined'} generation step ${node.node_id}`);
  }
  for (const node of steps) {
    if (!nextSteps.some((n) => n.node_id === node.node_id)) {
      notes.push(`Removed generation step ${node.node_id}`);
    }
  }
  for (const item of after.checkpoints.slice(before.checkpoints.length)) {
    notes.push(`Checkpoint: ${item.label}`);
  }
  if (!same(before.vehicle_spec, after.vehicle_spec)) notes.push('Set vehicle specification');
  // One command changes one thing. A rollback can change everything at once.
  if (notes.length > 6) notes.splice(5, Infinity, `${notes.length - 5} more changes`);
  return notes.join('. ') || 'No visible change';
}

/** The sizes of the vehicle specification, in the order and the groups of the form. */
export const SIZES = {
  length_mm: 'Length',
  wheelbase_mm: 'Wheelbase',
  front_overhang_mm: 'Front overhang',
  rear_overhang_mm: 'Rear overhang',
  width_mm: 'Width',
  height_mm: 'Height',
  front_track_mm: 'Front track',
  rear_track_mm: 'Rear track',
  rim_diameter_in: 'Rim diameter',
  tyre_diameter_mm: 'Tyre diameter',
  tyre_width_mm: 'Tyre width',
} as const;
export type Size = keyof typeof SIZES;
export const sizes = Object.keys(SIZES) as Size[];
/** Sizes that may stay empty without a reason. */
export const isOptional = (size: Size) => size === 'tyre_diameter_mm' || size === 'tyre_width_mm';

/** What has no size. Nothing chosen means unknown, and needs no reason. */
export const CHOICES = {
  body_type: { label: 'Body type', values: { three_box: 'Three-box', two_box: 'Two-box', van: 'Van', pickup: 'Pickup' } },
  construction: { label: 'Construction', values: { ladder: 'Ladder frame', unibody: 'Unibody' } },
} as const;
export type Choice = keyof typeof CHOICES;
export const choices = Object.keys(CHOICES) as Choice[];
export const choiceName = (choice: Choice, value: string) =>
  (CHOICES[choice].values as Record<string, string>)[value] ?? value;

/** One track in the specification counts for both axles. */
const isTrack = (size: Size) => size === 'front_track_mm' || size === 'rear_track_mm';
export const sizeIn = (spec: VehicleSpec, size: Size) => spec[size] ?? (isTrack(size) ? spec.track_mm : null) ?? null;
export const reasonIn = (spec: VehicleSpec, size: Size): string | undefined =>
  spec.unknown_reasons[size] || (isTrack(size) ? spec.unknown_reasons.track_mm : undefined);

/** What stands in the form. An empty size is unknown, and then its reason counts. */
export type SpecForm = {
  name: string;
  /** Empty while unknown. */
  choice: Record<Choice, string>;
  provenance: string;
  text: Record<Size, string>;
  reasons: Record<Size, string>;
};
const NOT_ENTERED = 'Not entered yet';
const perSize = <T>(of: (size: Size) => T) => Object.fromEntries(sizes.map((s) => [s, of(s)])) as Record<Size, T>;

export const specForm = (spec: VehicleSpec | null): SpecForm => ({
  name: spec?.name ?? '',
  choice: { body_type: spec?.body_type ?? '', construction: spec?.construction ?? '' },
  provenance: spec?.provenance ?? '',
  text: perSize((s) => String((spec && sizeIn(spec, s)) ?? '')),
  reasons: perSize((s) => (spec && reasonIn(spec, s)) || NOT_ENTERED),
});

/** null for an empty size and for one that is not a usable number. */
export function sizeOf(form: SpecForm, size: Size): number | null {
  const value = parseMm(form.text[size]);
  return value !== null && value > 0 && value <= (size === 'rim_diameter_in' ? 40 : 100_000) ? value : null;
}

/** A length may be this far from its parts without a warning. Published sizes are rounded. */
const LENGTH_SLACK = 1;
const lengthParts = ['wheelbase_mm', 'front_overhang_mm', 'rear_overhang_mm'] as const;
type Known = (size: Size) => number | null;
/** How far the length is from its parts, or 0 while one of them is unknown. */
function lengthGap(of: Known) {
  const [length, ...parts] = (['length_mm', ...lengthParts] as const).map(of);
  if (length === null || parts.includes(null)) return 0;
  return Number((length - parts.reduce<number>((sum, each) => sum + each!, 0)).toFixed(6)); // 4500.1 - 4499.1 is not exactly 1.
}
const tooWide = (of: Known) => sizes.filter((s) => isTrack(s) && of('width_mm') !== null && (of(s) ?? 0) > of('width_mm')!);

/** Sizes that do not fit together. They can be saved, because the app points out flaws and does not refuse a design. */
export function specWarnings(form: SpecForm): Partial<Record<Size, string>> {
  const found: ReturnType<typeof specWarnings> = {};
  const of = (size: Size) => sizeOf(form, size);
  const mm = (value: number) => `${number(value, 3)} mm`;
  const length = of('length_mm');
  const parts = lengthParts.reduce((sum, s) => sum + (of(s) ?? 0), 0);
  const gap = lengthGap(of);
  if (Math.abs(gap) > LENGTH_SLACK) {
    found.length_mm = `The length is ${mm(length!)}, but wheelbase plus overhangs are ${mm(parts)}: ${mm(Math.abs(gap))} ${gap > 0 ? 'less' : 'more'}.`;
  } else if (length !== null && lengthParts.some((s) => of(s) === null) && parts >= length) {
    found.length_mm = `The length is ${mm(length)}, and its known parts are already ${mm(parts)}.`;
  }
  for (const s of tooWide(of)) found[s] = `The track is ${mm(of(s)!)}, wider than the vehicle with ${mm(of('width_mm')!)}.`;
  return found;
}

/** What the service would refuse, at the field where the person can solve it. */
export function specProblems(form: SpecForm): Partial<Record<Size | 'name' | 'provenance', string>> {
  const found: ReturnType<typeof specProblems> = {};
  const name = form.name.trim();
  if (!name) found.name = 'Give the vehicle a name.';
  else if (name.length > 160) found.name = 'At most 160 characters.';
  const provenance = form.provenance.trim();
  if (!provenance) found.provenance = 'Say where the sizes come from.';
  else if (provenance.length > 2000) found.provenance = 'At most 2,000 characters.';
  for (const s of sizes) {
    if (!form.text[s].trim()) {
      const reason = form.reasons[s].trim();
      if (isOptional(s)) continue;
      if (!reason) found[s] = 'Say why this is unknown.';
      else if (reason.length > 500) found[s] = 'A reason has at most 500 characters.';
    } else if (sizeOf(form, s) === null) {
      found[s] = s === 'rim_diameter_in' ? 'Enter inches above 0, up to 40.' : 'Enter millimetres above 0, up to 100,000.';
    }
  }
  const [length, wheelbase, rim, tyre] = (['length_mm', 'wheelbase_mm', 'rim_diameter_in', 'tyre_diameter_mm'] as const).map((s) => sizeOf(form, s));
  if (length !== null && wheelbase !== null && wheelbase >= length) found.wheelbase_mm = 'The wheelbase must be shorter than the length.';
  if (rim !== null && tyre !== null && tyre <= rim * 25.4) {
    found.tyre_diameter_mm = `The tyre must be larger than the rim, which is ${number(rim * 25.4, 3)} mm.`;
  }
  return found;
}

/** The one empty length that follows from the other three. It is only ever offered. */
export function fourthLength(form: SpecForm): { size: Size; value: number } | null {
  const parts = lengthParts;
  const all = ['length_mm', ...parts] as const;
  const empty = all.filter((s) => !form.text[s].trim());
  if (empty.length !== 1 || all.some((s) => s !== empty[0] && sizeOf(form, s) === null)) return null;
  const known = parts.reduce((sum, s) => sum + (sizeOf(form, s) ?? 0), 0);
  const value = empty[0] === 'length_mm' ? known : sizeOf(form, 'length_mm')! - known;
  // 0.001 mm is finer than any drawing, and hides the rounding of the sum.
  return value > 0.001 ? { size: empty[0], value: Math.round(value * 1000) / 1000 } : null;
}

/** A traced size beside the written one. The written one applies, so this is only for comparison. */
export function compareSize(form: SpecForm, size: Size, traced: number) {
  const written = sizeOf(form, size);
  const by = written === null ? null : traced - written;
  return { traced, written, by, percent: by === null ? null : (by / written!) * 100 };
}

/** The specification to save, or null while something is wrong. It keeps what the form does not show. */
export function toSpec(form: SpecForm, old: VehicleSpec | null, id: string): VehicleSpec | null {
  if (Object.keys(specProblems(form)).length) return null;
  const others = Object.entries(old?.unknown_reasons ?? {}).filter(
    ([key]) => (key in SIZES ? isOptional(key as Size) && sizeOf(form, key as Size) === null : key !== 'track_mm'),
  );
  const unknown = sizes.filter((s) => sizeOf(form, s) === null && !isOptional(s)).map((s) => [s, form.reasons[s].trim()]);
  const why = unknown.filter(([s]) => isTrack(s as Size));
  // The service asks for one reason under track_mm. The single ones are only needed if they differ.
  const reasons = why.every(([, reason]) => reason === why[0][1]) ? unknown.filter((each) => !why.includes(each)) : unknown;
  const [front, rear] = [sizeOf(form, 'front_track_mm'), sizeOf(form, 'rear_track_mm')];
  // One track for both axles stays one until somebody changes it.
  const both = front !== null && front === rear && front === old?.track_mm;
  return {
    ...old,
    vehicle_id: old?.vehicle_id ?? id,
    name: form.name.trim(),
    ...perSize((s) => (both && isTrack(s) ? null : sizeOf(form, s))),
    track_mm: both ? front : null,
    body_type: (form.choice.body_type || null) as VehicleSpec['body_type'],
    construction: (form.choice.construction || null) as VehicleSpec['construction'],
    unknown_reasons: Object.fromEntries([...others, ...reasons, ...(why.length ? [['track_mm', why[0][1]]] : [])]),
    provenance: form.provenance.trim(),
  };
}

/** The schema version that a specification needs. Older ones refuse the newer fields and sizes that do not fit together. */
export function specVersion(spec: VehicleSpec): '1.1' | '1.4' | '1.5' {
  const of = (size: Size) => sizeIn(spec, size);
  const gap = Math.abs(lengthGap(of));
  if (gap > LENGTH_SLACK || tooWide(of).length || sizes.some((s) => isOptional(s) && of(s) !== null)) return '1.5';
  const fields = [spec.construction, spec.body_type, spec.front_track_mm, spec.rear_track_mm];
  return gap > 0.01 || fields.some((each) => each != null) ? '1.4' : '1.1';
}

/** Whether two specifications say the same. */
export function sameSpec(a: VehicleSpec | null, b: VehicleSpec | null): boolean {
  const [one, two] = [a, b].map(
    (s) =>
      s &&
      JSON.stringify([
        ...[s.vehicle_id, s.name, s.provenance, s.track_mm ?? null],
        [...sizes, ...choices].map((k) => s[k] ?? null),
        Object.entries(s.unknown_reasons).sort(),
      ]),
  );
  return one === two;
}

/** One text from two: theirs, with what was changed in mine since the text that theirs goes on from. */
function joinSources(seen: string[], mine: string, theirs: string): string {
  // What was sent without an answer may be in the project, so theirs can go on from any of these.
  const from = seen.filter((each) => theirs === each || (each && theirs.startsWith(`${each} `)));
  const was = from.reduce((a, b) => (b.length > a.length ? b : a), from[0] ?? seen[0]);
  if (theirs === was) return mine;
  if (mine === was || mine === theirs) return theirs;
  const all = sizes.flatMap(origins);
  const strip = (text: string) => all.reduce((t, each) => t.replace(each, ''), text).replace(/\s+/g, ' ').trim();
  // They only added to the text, and I changed the part before it.
  if (strip(mine) !== strip(was) && from.length > 0 && !mine.startsWith(was)) {
    return `${mine.trim()}${theirs.slice(was.length)}`.trim();
  }
  // Both wrote something of their own. Nothing is dropped, and the person can edit the result.
  if (strip(mine) !== strip(was)) return `${theirs.trim()} ${mine.trim()}`;
  const gone = all.filter((each) => was.includes(each) && !mine.includes(each));
  const added = all.filter((each) => mine.includes(each) && !was.includes(each) && !theirs.includes(each));
  const kept = gone.reduce((t, each) => t.replace(each, '').replace(/ {2,}/g, ' '), theirs).trim();
  return [kept, ...added].join(' ').trim();
}

/**
 * The form on a newer version: what the person changed stays, everything else is taken from there. `seen` is the
 * version the form started from, and then what was sent since without a certain answer. A value that differs from
 * any of them was changed here, also when it was only put back. `both` names what the two sides changed differently.
 */
export function rebaseForm(form: SpecForm, seen: (VehicleSpec | null)[], newer: VehicleSpec | null) {
  const [was, ...sent] = seen.map(specForm);
  const now = specForm(newer);
  const both: string[] = [];
  const pick = (name: string, of: (f: SpecForm) => string) => {
    const mine = of(form);
    if ([was, ...sent].every((f) => of(f) === mine)) return of(now);
    if (of(now) !== mine && ![was, ...sent].some((f) => of(f) === of(now))) both.push(name);
    return mine;
  };
  const next: SpecForm = {
    name: pick('Name', (f) => f.name),
    choice: {
      body_type: pick(CHOICES.body_type.label, (f) => f.choice.body_type),
      construction: pick(CHOICES.construction.label, (f) => f.choice.construction),
    },
    provenance: joinSources([was, ...sent].map((f) => f.provenance), form.provenance, now.provenance),
    text: perSize((s) => pick(SIZES[s], (f) => f.text[s])),
    reasons: perSize((s) => pick(`Reason for ${SIZES[s].toLowerCase()}`, (f) => f.reasons[s])),
  };
  return { form: next, both };
}
export const sameForm = (a: SpecForm, b: SpecForm) => JSON.stringify(a) === JSON.stringify(b);

const origins = (size: Size) => [`${SIZES[size]} taken from the drawing.`, `${SIZES[size]} calculated from the other lengths.`];
/** A size is typed, or taken from somewhere. The text on where the sizes come from follows. */
export function setSize(form: SpecForm, size: Size, text: string, from?: 'drawing' | 'lengths'): SpecForm {
  const [drawing, lengths] = origins(size);
  const kept = [drawing, lengths].reduce((all, each) => all.replace(each, '').replace(/ {2,}/g, ' ').trim(), form.provenance);
  const named = form.provenance.includes(drawing) || form.provenance.includes(lengths);
  const added = from && (from === 'drawing' ? drawing : lengths);
  return {
    ...form,
    text: { ...form.text, [size]: text },
    provenance: added ? `${kept} ${added}`.trim() : named ? kept : form.provenance,
  };
}

/** Names for the kinds of checks. A newer service may know more, so none of them has to be here. */
const CHECKS: Partial<Record<string, string>> = {
  falls_between: 'The panel falls all the way between two places',
  ledge_width: 'Width of the ledge',
  bends_one_way: 'The edge bends one way',
  smooth_edge: 'The edge is smooth',
  free_opening: 'The opening is free from above',
  no_way_through: 'No way through from the side',
  hidden_by: 'Pressed shapes are covered',
  seam_width: 'Width of the gap',
  no_shared_volume: 'Parts do not overlap',
  valid_solid: 'Each part is one closed solid',
  joint_width: 'Width of the joint between two parts',
  sheet_thickness: 'Thickness of the sheet metal',
  no_hollow: 'The outer skin has no hollow',
};
/** The numbers of a check that a person can change, with a name and a unit. */
export const LIMITS: Record<string, [string, string]> = {
  longest_mm: ['at most', 'mm long'],
  flattest_degrees: ['at least', '° steep'],
  widest_mm: ['at most', 'mm wide'],
  dent_mm: ['no dent over', 'mm'],
  deepest_mm: ['at most', 'mm deep'],
  over_mm: ['below straight lines of', 'mm'],
  kink_degrees: ['no kink over', '°'],
  margin_mm: ['edge left out', 'mm'],
  spacing_mm: ['one line every', 'mm'],
  pressed_mm: ['counts from', 'mm'],
  gap_mm: ['gap', 'mm'],
  thick_mm: ['thickness', 'mm'],
  tolerance_mm: ['plus or minus', 'mm'],
  noise_mm3: ['ignored up to', 'mm³'],
};
const UNITS: [ending: string, unit: string][] = [['_mm3', ' mm³'], ['_mm2', ' mm²'], ['_mm', ' mm'], ['_degrees', '°']];
const NAMES: Partial<Record<string, string>> = { may_touch: 'may touch', covers: 'covered by', sheets: 'sheet metal', thicker: 'must be thicker', no_metal: 'not looked at', inside: 'not looked at' };
const spaced = (name: string) => (Object.hasOwn(NAMES, name) && NAMES[name]) || name.replaceAll('_', ' ');
export const limitsOf = (check: object) =>
  Object.entries(check).filter((entry): entry is [string, number] => Object.hasOwn(LIMITS, entry[0]) && typeof entry[1] === 'number');
/** What a check does and its limits. A kind or a limit without a name here is shown by its own, never left out. */
export function checkInWords(check: { kind?: string }): string {
  const { kind = 'unknown check', ...fields } = check;
  const words = Object.entries(fields).flatMap(([name, value]: [string, unknown]) => {
    if (typeof value === 'boolean') return `${spaced(name)}: ${value ? 'yes' : 'no'}`;
    // Parts by their roles. A list in a list offers a choice, as in "between frame and inner-fender or engine-bay".
    if (Array.isArray(value)) return value.length ? `${spaced(name)} ${value.map((each) => (Array.isArray(each) ? each.join(' or ') : each)).join(' and ')}` : [];
    if (value === null || value === undefined) return [];
    if (typeof value !== 'number') return `${spaced(name)} ${typeof value === 'string' ? spaced(value) : JSON.stringify(value)}`;
    if (Object.hasOwn(LIMITS, name)) return `${LIMITS[name][0]} ${number(value, 3)} ${LIMITS[name][1]}`.replace(' °', '°');
    const [ending, unit] = UNITS.find(([end]) => name.endsWith(end)) ?? ['', ''];
    return `${spaced(name.slice(0, name.length - ending.length))} ${number(value, 3)}${unit}`;
  });
  return [(Object.hasOwn(CHECKS, kind) && CHECKS[kind]) || spaced(kind), ...words].join(', ');
}
