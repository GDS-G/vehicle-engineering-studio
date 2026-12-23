// Read-only helpers over API data. Nothing here stores or changes project state.
import { Euler, MathUtils, Matrix4, Quaternion, Vector3 } from 'three';
import type { AssemblyData, FindingData, Instance, Part, Project } from './api';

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
