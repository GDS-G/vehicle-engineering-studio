import { Vector3 } from 'three';
import { describe, expect, it } from 'vitest';
import type { FindingData, Instance, Project } from './api';
import { concerns, describeChange, findingKey, number, parseMm, subtree, worldMatrices, type Vec3 } from './model';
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
