import { Vector3 } from 'three';
import { describe, expect, it } from 'vitest';
import type { FindingData, Instance, Project } from './api';
import {
  checkInWords,
  compareSize,
  concerns,
  describeChange,
  findingKey,
  fourthLength,
  limitsOf,
  number,
  parseMm,
  rebaseForm,
  sameSpec,
  setSize,
  specForm,
  specProblems,
  specVersion,
  specWarnings,
  subtree,
  toSpec,
  worldMatrices,
  type SpecForm,
  type Vec3,
} from './model';
import { sampleEdits } from './sample';

const item = (id: string, parent: string | null, at: Vec3, q: [number, number, number, number]): Instance => ({
  instance_id: id,
  slug: id,
  part_id: 'p',
  part_revision: 1,
  parent_id: parent,
  transform: { translation_mm: at, rotation_xyzw: q },
  visible: true,
  collision_role: 'none',
});
const h = Math.SQRT1_2;
// The child is listed first on purpose. Order must not matter.
const pair = [item('child', 'root', [50, 0, 7], [0, 0, 0, 1]), item('root', null, [100, 0, 0], [0, 0, h, h])];
const place = (all: Instance[], id: string, moved?: Parameters<typeof worldMatrices>[1]) =>
  new Vector3().setFromMatrixPosition(worldMatrices(all, moved).get(id)!).toArray();

describe('worldMatrices', () => {
  it('matches the API test case for compose()', () => {
    // Same numbers as test_compose_order_and_direction in tests/test_assembly.py.
    place(pair, 'child').forEach((v, i) => expect(v).toBeCloseTo([100, 50, 7][i], 9));
  });
  it('previews a parent move through its children', () => {
    const at = place(pair, 'child', { id: 'root', translation: [0, 0, 0] });
    at.forEach((v, i) => expect(v).toBeCloseTo([0, 50, 7][i], 9));
  });
});

it('collects a subtree', () => {
  expect(subtree(pair, 'root')).toEqual(new Set(['root', 'child']));
  expect(subtree(pair, 'child')).toEqual(new Set(['child']));
});

it.each([
  ['12.5', 12.5],
  [' -3 ', -3],
  ['.5', 0.5],
  ['', null],
  ['1e3', null],
  ['1,5', null],
  ['NaN', null],
  ['1000001', null],
])('parses %j as %s', (text, value) => expect(parseMm(text)).toBe(value));

it('formats without trailing zeros or a negative zero', () => {
  expect(number(100)).toBe('100');
  expect(number(3000, 0)).toBe('3000');
  expect(number(1.5)).toBe('1.5');
  expect(number(1.204, 3)).toBe('1.204');
  expect(number(1.2, 3)).toBe('1.2');
  expect(number(-0.001)).toBe('0');
});

it('describes a move between revisions', () => {
  const snapshot = (instances: Instance[], mates: unknown[] = []) =>
    ({ checkpoints: [], vehicle_spec: null, assembly: { parts: [], materials: [], joints: [], mates, instances } }) as unknown as Project;
  const moved = item('root', null, [100, 5, 0], [0, 0, h, h]);
  expect(describeChange(snapshot(pair), snapshot([pair[0], moved]))).toBe('Moved root by 0, 5, 0 mm');
  expect(describeChange(null, snapshot([]))).toBe('Project created');
  const mate = { mate_id: 'm', a: { instance_id: 'root' }, b: { instance_id: 'child' } };
  expect(describeChange(snapshot(pair, [mate]), snapshot(pair))).toBe('Disconnected root from child');
  // Detaching removes the mate as well, which is not a separate change.
  expect(describeChange(snapshot(pair, [mate]), snapshot([pair[1]]))).toBe('Detached child');
  const step = (kind: string) => ({ ...snapshot([]), graph: { nodes: [{ node_id: 'hull', kind }] } }) as unknown as Project;
  expect(describeChange(snapshot([]), step('mesh'))).toBe('Defined generation step hull');
  expect(describeChange(step('mesh'), step('solid'))).toBe('Changed generation step hull');
  expect(describeChange(step('mesh'), snapshot([]))).toBe('Removed generation step hull');
  // A rollback can change everything at once.
  const many = snapshot(Array.from({ length: 9 }, (_, i) => item(`i${i}`, null, [0, 0, 0], [0, 0, 0, 1])));
  expect(describeChange(many, snapshot([]))).toBe(
    'Detached i0. Detached i1. Detached i2. Detached i3. Detached i4. 4 more changes',
  );
});

it('ties a missing file to every instance of its part', () => {
  const missing = (file: string) =>
    ({ rule: 'artifact-missing', subject_ids: ['p'], message: `needs ${file}` }) as unknown as FindingData;
  expect(concerns(missing('a'), pair[0])).toBe(true);
  expect(concerns(missing('a'), { ...pair[0], part_id: 'other' })).toBe(false);
  // The same part is placed four times, twice in each of two revisions.
  const placed = [1, 2, 1, 2].map((part_revision, i) => ({ ...pair[0], instance_id: `i${i}`, part_revision }));
  const marked = (more: Partial<FindingData>) =>
    placed.filter((each) => concerns({ ...missing('a'), ...more }, each)).map((each) => each.instance_id);
  expect(marked({ part_revision: 2 })).toEqual(['i1', 'i3']);
  expect(marked({ part_revision: 3 })).toEqual([]);
  expect(marked({ part_revision: null })).toEqual(['i0', 'i1', 'i2', 'i3']);
  expect(marked({}), 'an older service does not send the field').toEqual(['i0', 'i1', 'i2', 'i3']);
  expect(marked({ subject_ids: ['i0'], part_revision: 2 }), 'an instance is named directly').toEqual(['i0']);
  expect(findingKey(missing('a'))).not.toBe(findingKey(missing('b')));
});

it('gives every sample instance a unique name', () => {
  const names = sampleEdits().flatMap((e) => (e.operation === 'attach_component' ? [e.args.slug] : []));
  expect(new Set(names).size).toBe(names.length);
});

describe('the vehicle sizes', () => {
  const fill = (text: Partial<SpecForm['text']>): SpecForm => {
    const form = specForm(null);
    return { ...form, name: 'Invented', provenance: 'Invented for a test', text: { ...form.text, ...text } };
  };
  const lengths = { length_mm: '4200', wheelbase_mm: '2500', front_overhang_mm: '800', rear_overhang_mm: '900' };

  it('keeps an empty size unknown, with its reason', () => {
    const spec = toSpec(fill({ length_mm: '4200' }), null, 'id')!;
    expect(spec).toMatchObject({ vehicle_id: 'id', length_mm: 4200, width_mm: null });
    expect(spec.unknown_reasons.width_mm).toBe('Not entered yet');
    expect(spec.unknown_reasons).not.toHaveProperty('length_mm');
    const blank = fill({});
    expect(specProblems({ ...blank, reasons: { ...blank.reasons, rear_track_mm: ' ' } })).toEqual({
      rear_track_mm: 'Say why this is unknown.',
    });
  });

  it('opens and saves a specification without changing it', () => {
    const old = {
      ...toSpec(fill(lengths), null, 'id')!,
      vehicle_class: 'passenger_car' as const,
      unknown_reasons: { width_mm: 'a', height_mm: 'b', track_mm: 'c', rim_diameter_in: 'd', later: 'kept' },
    };
    expect(toSpec(specForm(old), old, 'other')).toEqual(old);
  });

  it('names what the service would refuse at its field', () => {
    expect(specProblems(fill(lengths))).toEqual({});
    expect(specProblems(fill({ length_mm: '2500', wheelbase_mm: '2500' }))).toHaveProperty('wheelbase_mm');
    for (const tyre of ['508', '400']) {
      expect(specProblems(fill({ rim_diameter_in: '20', tyre_diameter_mm: tyre }))).toEqual({
        tyre_diameter_mm: 'The tyre must be larger than the rim, which is 508 mm.',
      });
    }
    expect(specProblems(fill({ rim_diameter_in: '20', tyre_diameter_mm: '508.1' }))).toEqual({});
    expect(specProblems(fill({ tyre_width_mm: '0' }))).toHaveProperty('tyre_width_mm');
    for (const text of ['0', '-5', '1,5', '100001']) expect(specProblems(fill({ height_mm: text }))).toHaveProperty('height_mm');
    expect(specProblems(fill({ rim_diameter_in: '41' }))).toHaveProperty('rim_diameter_in');
    expect(Object.keys(specProblems(specForm(null)))).toEqual(['name', 'provenance']);
  });

  it('warns of sizes that do not fit together, with both numbers, and lets them be saved', () => {
    const odd: [Partial<SpecForm['text']>, object, string][] = [
      [{ ...lengths, length_mm: '4203.5' }, { length_mm: 'The length is 4203.5 mm, but wheelbase plus overhangs are 4200 mm: 3.5 mm less.' }, '1.5'],
      [{ ...lengths, length_mm: '4190' }, { length_mm: 'The length is 4190 mm, but wheelbase plus overhangs are 4200 mm: 10 mm more.' }, '1.5'],
      [{ width_mm: '1700', rear_track_mm: '1701' }, { rear_track_mm: 'The track is 1701 mm, wider than the vehicle with 1700 mm.' }, '1.5'],
      // The service does not check a length with an unknown part.
      [{ length_mm: '4000', wheelbase_mm: '3000', front_overhang_mm: '1200' }, { length_mm: 'The length is 4000 mm, and its known parts are already 4200 mm.' }, '1.1'],
    ];
    for (const [text, words, version] of odd) {
      expect(specWarnings(fill(text))).toEqual(words);
      expect(specVersion(toSpec(fill(text), null, 'id')!)).toBe(version);
    }
    expect(specWarnings(fill({ ...lengths, width_mm: '1700', front_track_mm: '1700' }))).toEqual({});
    const single = { ...toSpec(fill({ width_mm: '1700' }), null, 'id')!, track_mm: 1800 };
    expect(Object.keys(specWarnings(specForm(single)))).toEqual(['front_track_mm', 'rear_track_mm']);
    expect(specVersion(single)).toBe('1.5');
  });

  it('needs no reason for an empty tyre size', () => {
    const none = toSpec(fill({}), null, 'id')!;
    expect(none).toMatchObject({ tyre_diameter_mm: null, tyre_width_mm: null });
    expect(Object.keys(none.unknown_reasons).filter((key) => key.startsWith('tyre'))).toEqual([]);
    expect(specVersion(none)).toBe('1.1');
    const given = toSpec(fill({ tyre_width_mm: '205' }), none, 'id')!;
    expect([given.tyre_width_mm, specVersion(given), sameSpec(given, none)]).toEqual([205, '1.5', false]);
    // A reason that somebody else wrote stays while the size is empty.
    const why = { ...none, unknown_reasons: { ...none.unknown_reasons, tyre_width_mm: 'No sheet' } };
    expect(toSpec(specForm(why), why, 'id')).toEqual(why);
    expect(toSpec(fill({ tyre_width_mm: '205' }), why, 'id')!.unknown_reasons).not.toHaveProperty('tyre_width_mm');
  });

  it('offers the fourth length only when three are known', () => {
    expect(fourthLength(fill({ ...lengths, length_mm: '' }))).toEqual({ size: 'length_mm', value: 4200 });
    expect(fourthLength(fill({ ...lengths, rear_overhang_mm: '' }))).toEqual({ size: 'rear_overhang_mm', value: 900 });
    expect(fourthLength(fill(lengths))).toBeNull();
    expect(fourthLength(fill({ ...lengths, length_mm: '', wheelbase_mm: '' }))).toBeNull();
    expect(fourthLength(fill({ ...lengths, length_mm: '', wheelbase_mm: 'x' }))).toBeNull();
    expect(fourthLength(fill({ ...lengths, length_mm: '3000', rear_overhang_mm: '' }))).toBeNull(); // Nothing is left.
  });

  it('puts a traced size beside the written one', () => {
    expect(compareSize(fill(lengths), 'length_mm', 4326)).toEqual({ traced: 4326, written: 4200, by: 126, percent: 3 });
    expect(compareSize(fill({}), 'height_mm', 1400)).toEqual({ traced: 1400, written: null, by: null, percent: null });
  });

  it('says where a size came from until another one is typed', () => {
    const taken = setSize(fill({}), 'height_mm', '1400', 'drawing');
    expect(taken.text.height_mm).toBe('1400');
    expect(taken.provenance).toBe('Invented for a test Height taken from the drawing.');
    expect(setSize(taken, 'height_mm', '1410').provenance).toBe('Invented for a test');
    expect(setSize(taken, 'width_mm', '1700').provenance).toBe(taken.provenance);
    // Text without such a sentence stays exactly as it was written.
    expect(setSize({ ...fill({}), provenance: 'a  b\n' }, 'width_mm', '1').provenance).toBe('a  b\n');
  });

  it('keeps both texts on where the sizes come from', () => {
    const base = toSpec(fill(lengths), null, 'id')!;
    const theirs = { ...base, provenance: 'Invented for a test. Width from sheet 7.', height_mm: 1300 };
    const taken = setSize(setSize(specForm(base), 'rear_overhang_mm', '900', 'lengths'), 'height_mm', '1400');
    const merged = rebaseForm(taken, [base], theirs);
    expect(merged.form.provenance).toBe(
      'Invented for a test. Width from sheet 7. Rear overhang calculated from the other lengths.',
    );
    expect(merged.both).toEqual(['Height']);
    const typed = rebaseForm({ ...specForm(base), provenance: 'Mine.' }, [base], theirs);
    expect(typed.form.provenance).toBe('Invented for a test. Width from sheet 7. Mine.');
    // A sentence that I removed is removed there too, and an untouched text is simply theirs.
    const from = { ...base, height_mm: 1400, provenance: 'A. Height taken from the drawing.' };
    const now = { ...from, provenance: 'B. A. Height taken from the drawing.' };
    expect(rebaseForm(setSize(specForm(from), 'height_mm', '1410'), [from], now).form.provenance).toBe('B. A.');
    expect(rebaseForm(specForm(base), [base], theirs).form.provenance).toBe(theirs.provenance);
  });

  it('keeps one track for both axles until somebody changes it', () => {
    const old = { ...toSpec(fill({ width_mm: '1700' }), null, 'id')!, track_mm: 1500 };
    const form = specForm(old);
    expect(form.text).toMatchObject({ front_track_mm: '1500', rear_track_mm: '1500' });
    const same = toSpec(form, old, 'id')!;
    expect(same).toMatchObject({ track_mm: 1500, front_track_mm: null, rear_track_mm: null });
    expect([specVersion(same), same.unknown_reasons.track_mm]).toEqual(['1.1', undefined]);
    const split = toSpec(setSize(form, 'rear_track_mm', '1510'), old, 'id')!;
    expect(split).toMatchObject({ track_mm: null, front_track_mm: 1500, rear_track_mm: 1510 });
    expect([specVersion(split), split.unknown_reasons.track_mm]).toEqual(['1.4', undefined]);
    const half = toSpec(setSize(form, 'rear_track_mm', ''), old, 'id')!;
    expect(half).toMatchObject({ front_track_mm: 1500, unknown_reasons: { track_mm: 'Not entered yet' } });
    const none = fill({});
    none.reasons.front_track_mm = 'No source';
    const read = specForm(toSpec(none, null, 'id')); // Different reasons come back as they were.
    expect([read.reasons.front_track_mm, read.reasons.rear_track_mm]).toEqual(['No source', 'Not entered yet']);
  });

  it('uses the new schema only for what needs it', () => {
    const form = fill({ ...lengths, length_mm: '4201' });
    expect(specProblems(form)).toEqual({});
    expect(specVersion(toSpec(form, null, 'id')!)).toBe('1.4');
    expect(specWarnings(form)).toEqual({});
    expect(specWarnings(fill({ ...lengths, length_mm: '4201.001' }))).toHaveProperty('length_mm');
    const plain = toSpec(fill(lengths), null, 'id')!;
    expect(specVersion(plain)).toBe('1.1');
    const van = toSpec({ ...fill(lengths), choice: { body_type: 'van', construction: '' } }, null, 'id')!;
    expect([specVersion(van), van.body_type, van.construction, sameSpec(van, plain)]).toEqual(['1.4', 'van', null, false]);
    const theirs = { ...plain, construction: 'ladder' as const };
    expect(rebaseForm(specForm(van), [plain], theirs).form.choice).toEqual({ body_type: 'van', construction: 'ladder' });
  });

  it('counts a value that was sent and put back as an own change', () => {
    const base = { ...toSpec(fill(lengths), null, 'id')!, track_mm: 1400 };
    const sent = { ...base, track_mm: 1500 };
    expect(rebaseForm(specForm(base), [base, sent], sent)).toMatchObject({ form: { text: { rear_track_mm: '1400' } }, both: [] });
    const newer = { ...sent, width_mm: 1700 }; // Somebody else went on from it.
    expect(rebaseForm(specForm(base), [base, sent], newer).form.text).toMatchObject({ rear_track_mm: '1400', width_mm: '1700' });
  });

  it('uses the own text as it stands on top of what was sent before', () => {
    const base = { ...toSpec(fill(lengths), null, 'id')!, provenance: 'Test.' };
    const join = (sent: string, mine: string, theirs: string) => {
      const form = { ...specForm(base), provenance: mine };
      return rebaseForm(form, [base, { ...base, provenance: sent }], { ...base, provenance: theirs }).form.provenance;
    };
    expect(join('Test. Data sheet 7', 'Test. Data sheet 7, page 3.', 'Test. Data sheet 7')).toBe('Test. Data sheet 7, page 3.');
    expect(join('Test. WRONG', 'Test.', 'Test. WRONG')).toBe('Test.');
    expect(join('Test. WRONG', 'Test.', 'Test. WRONG Width from sheet 7.')).toBe('Test. Width from sheet 7.');
    expect(join('Test. A.', 'Mine.', 'Test. Width from sheet 7.')).toBe('Mine. Width from sheet 7.');
    expect(join('Test. A.', 'Test. A. Mine.', 'Test. A. B.')).toBe('Test. A. B. Test. A. Mine.'); // Nothing is lost.
    expect(join('Test. A.', 'Test. A.', 'Test. A. B.')).toBe('Test. A. B.');
    expect(join('Test. WRONG', 'Test.', 'Test.')).toBe('Test.'); // It never arrived.
  });

  it('puts only the own changes on a newer version', () => {
    const base = toSpec(fill(lengths), null, 'id')!;
    const newer = { ...base, width_mm: 1700, name: 'Renamed', unknown_reasons: { ...base.unknown_reasons, track_mm: 'Later' } };
    const { form, both } = rebaseForm(setSize(specForm(base), 'height_mm', '1400'), [base], newer);
    expect(both).toEqual([]);
    expect(form.text).toMatchObject({ height_mm: '1400', width_mm: '1700' });
    expect([form.name, form.reasons.rear_track_mm]).toEqual(['Renamed', 'Later']);
    expect(sameSpec(base, { ...base, vehicle_class: 'passenger_car' })).toBe(true);
    expect(sameSpec(base, newer)).toBe(false);
    expect(sameSpec(null, base)).toBe(false);
  });
});

describe('the words for a check', () => {
  it('names a known kind and its limits', () => {
    expect(checkInWords({ kind: 'seam_width', gap_mm: 3, tolerance_mm: 0.5 } as object)).toBe('Width of the gap, gap 3 mm, plus or minus 0.5 mm');
    expect(checkInWords({ kind: 'valid_solid' })).toBe('Each part is one closed solid');
    const hollow = { kind: 'no_hollow', deepest_mm: 3, over_mm: 400, skin: ['body', 'hood'], inside: ['frame'] };
    expect(checkInWords(hollow)).toBe('The outer skin has no hollow, at most 3 mm deep, below straight lines of 400 mm, skin body and hood, not looked at frame');
  });
  it('names the parts that a check is about', () => {
    const joint = { kind: 'joint_width', gap_mm: 0, tolerance_mm: 0.5, may_touch: false, between: [['frame'], ['inner-fender', 'engine-bay']] };
    expect(checkInWords(joint)).toBe('Width of the joint between two parts, gap 0 mm, plus or minus 0.5 mm, may touch: no, between frame and inner-fender or engine-bay');
    const sheet = { kind: 'sheet_thickness', thick_mm: 1, tolerance_mm: 0.1, sheets: ['body', 'hood'], thicker: ['frame'], no_metal: [] };
    expect(checkInWords(sheet)).toBe('Thickness of the sheet metal, thickness 1 mm, plus or minus 0.1 mm, sheet metal body and hood, must be thicker frame');
  });
  it('shows a kind and limits that this version has no name for', () => {
    const check = { kind: 'corner_radius', gap_mm: 3, smallest_corner_mm: 10, lean_degrees: 2.5, count: 4, may_touch: true };
    expect(checkInWords(check)).toBe('corner radius, gap 3 mm, smallest corner 10 mm, lean 2.5°, count 4, may touch: yes');
    // The form offers only the limits that it can explain, and keeps the others as they are.
    expect(limitsOf(check)).toEqual([['gap_mm', 3]]);
    expect(checkInWords({ kind: 'a_b', side: 'inner_edge', within: { x: 1 }, widest_mm: null } as object)).toBe('a b, side inner edge, within {"x":1}');
    expect(checkInWords({ kind: 'constructor' })).toBe('constructor');
  });
});
