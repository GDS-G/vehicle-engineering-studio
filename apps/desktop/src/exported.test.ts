import { Box3, Matrix4, Quaternion, Vector3 } from 'three';
import { expect, test } from 'vitest';
import { glb as makeGlb } from '../e2e/glb';
import type { AssemblyData, Instance } from './api';
import { readExport } from './exported';

const TURN = [0, 0, Math.SQRT1_2, Math.SQRT1_2]; // A quarter turn to the left about Z.
const place = (id: string, parent: string | null, translation_mm: number[], rotation_xyzw: number[]) =>
  ({
    ...{ instance_id: id, slug: id, part_id: `part-${id}`, part_revision: 2, parent_id: parent },
    transform: { translation_mm, rotation_xyzw },
  }) as Instance;
const assembly = {
  instances: [
    place('frame', null, [500, 0, 300], TURN),
    place('arm', 'frame', [100, 20, 5], [0, 0, 0, 1]),
  ],
} as AssemblyData;
const SIZE = [100, 40, 10]; // Each part is a slab from its own origin to this corner, in millimetres.

type Fault = { scale?: number; shift?: number; id?: string; json?: object; second?: object };
const glb = ({ id = 'arm', json, ...fault }: Fault = {}) => {
  const [frame, arm] = assembly.instances.map((item) => ({ ...item, low: [0, 0, 0], high: SIZE }));
  const materials = [
    {
      ...{ pbrMetallicRoughness: { baseColorFactor: [0.5, 0.25, 0, 1] }, doubleSided: true },
      extras: { ves_material_id: 'paint' },
    },
    { extensions: { KHR_materials_transmission: { transmissionFactor: 0.9 } } },
  ];
  // The second part has two materials, which a loader splits into two meshes.
  return makeGlb([frame, { ...arm, instance_id: id, materials: [0, 1] }], {
    ...fault,
    json: { materials, extensionsUsed: ['KHR_materials_transmission'], ...json },
  });
};
const box = async (id: string, fault?: Fault) => {
  const { geometry } = (await readExport(glb(fault), assembly)).get(id)!;
  geometry.computeBoundingBox();
  const { min, max } = geometry.boundingBox!;
  return [...min.toArray(), ...max.toArray()];
};
const near = (found: number[], wanted: number[]) =>
  found.forEach((value, i) => expect(value).toBeCloseTo(wanted[i], 2));

test('each exported shape has its true size in the frame of its own part', async () => {
  near(await box('frame'), [0, 0, 0, ...SIZE]);
  near(await box('arm'), [0, 0, 0, ...SIZE]);
  const arm = (await readExport(glb(), assembly)).get('arm')!;
  expect(arm).toMatchObject({ partId: 'part-arm', partRevision: 2 });
  expect(arm.materials.map((m) => m.seeThrough)).toEqual([false, true]);
  expect(arm.materials[0].color!.toArray()).toEqual([0.5, 0.25, 0]);
  expect(arm.materials[1].color).toBeNull(); // The file names no material for it.
  expect(arm.geometry.groups).toHaveLength(2);
  // Placed again, it ends where two quarter-turned frames say: checked by hand, not with the reader's maths.
  const world = new Matrix4()
    .compose(new Vector3(500, 0, 300), new Quaternion(...TURN), new Vector3(1, 1, 1))
    .multiply(new Matrix4().makeTranslation(100, 20, 5));
  const placed = new Box3().setFromBufferAttribute(arm.geometry.getAttribute('position') as never).applyMatrix4(world);
  near([...placed.min.toArray(), ...placed.max.toArray()], [440, 100, 305, 480, 200, 315]);
});

test('a wrong scale or position in the file is not hidden', async () => {
  near(await box('frame', { scale: 1000 }), [0, 0, 0, ...SIZE.map((v) => v * 1000)]);
  // The file has the frame 30 mm too far forward, which is to the right in its own turned frame.
  near(await box('frame', { shift: 30 }), [0, -30, 0, 100, 10, 10]);
});

test('files that are not plain exports of the revision are refused', async () => {
  const read = (data: ArrayBuffer) => readExport(data, assembly);
  await expect(read(new ArrayBuffer(4))).rejects.toThrow('It is not a GLB file.');
  await expect(read(new TextEncoder().encode('<html>not a model</html>').buffer)).rejects.toThrow('not a GLB');
  const cut = glb();
  await expect(read(cut.slice(0, cut.byteLength - 100))).rejects.toThrow('The file is damaged or incomplete.');
  const primitive = { attributes: { POSITION: 0 } };
  const mixed = [{ primitives: [primitive, { attributes: { POSITION: 0, NORMAL: 0 } }] }, { primitives: [primitive] }];
  await expect(read(glb({ json: { meshes: mixed } }))).rejects.toThrow('The pieces of one part do not fit together.');
  const missing = [{ primitives: [{ attributes: { POSITION: 99 } }] }, { primitives: [primitive] }];
  await expect(read(glb({ json: { meshes: missing } }))).rejects.toThrow('The file is damaged or incomplete.');
  // An unknown chunk before the JSON would hide a link from the check, but not from the loader.
  const linked = new Uint8Array(glb({ json: { buffers: [{ byteLength: 72, uri: 'http://example.com/a.bin' }] } }));
  const hidden = new Uint8Array(linked.length + 12);
  hidden.set(linked.subarray(0, 12));
  hidden.set(linked.subarray(12), 24);
  new DataView(hidden.buffer).setUint32(8, hidden.length, true);
  new DataView(hidden.buffer).setUint32(12, 4, true);
  await expect(read(hidden.buffer)).rejects.toThrow('The file is damaged or incomplete.');
  // The loader would use the second JSON.
  const second = { buffers: [{ byteLength: 72, uri: 'http://example.com/a.bin' }] };
  await expect(read(glb({ second }))).rejects.toThrow('The file is damaged or incomplete.');
  await expect(read(glb({ id: 'other' }))).rejects.toThrow('not in the exported revision');
  await expect(read(glb({ json: { buffers: [{ byteLength: 72, uri: 'http://example.com/a.bin' }] } }))).rejects.toThrow('links');
  await expect(read(glb({ json: { images: [{ uri: 'a.png' }] } }))).rejects.toThrow('links');
  await expect(read(glb({ json: { scenes: [{ nodes: [] }] } }))).rejects.toThrow('It contains no shapes.');
});
