import { Box3, Matrix4, Quaternion, Vector3 } from 'three';
import { expect, test } from 'vitest';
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

type Fault = { scale?: number; shift?: number; id?: string; json?: object };
/** What the exporter writes: metres, Y up, nested nodes that carry their instance ID. */
function glb({ scale = 1, shift = 0, id = 'arm', json = {} }: Fault = {}) {
  const [x, y, z] = SIZE.map((v) => (v * scale) / 1000);
  // Two triangles that touch opposite corners: (x, y, z) becomes (x, z, -y).
  const points = new Float32Array([0, 0, 0, x, 0, 0, x, z, -y, 0, 0, 0, x, z, -y, 0, z, -y]);
  const node = (item: Instance, name: string, more: object) => {
    const [a, b, c] = item.transform.translation_mm;
    const [i, j, k, w] = item.transform.rotation_xyzw;
    return {
      ...{ translation: [(a + shift) / 1000, c / 1000, -b / 1000], rotation: [i, k, -j, w] },
      ...{ extras: { ves_instance_id: name }, ...more },
    };
  };
  const primitive = { attributes: { POSITION: 0 } };
  const document = {
    asset: { version: '2.0' },
    ...{ scene: 0, scenes: [{ nodes: [0] }] },
    nodes: [
      node(assembly.instances[0], 'frame', { mesh: 0, children: [1] }),
      node(assembly.instances[1], id, { mesh: 1 }),
    ],
    // The second part has two materials, which a loader splits into two meshes.
    meshes: [{ primitives: [primitive] }, { primitives: [{ ...primitive, material: 0 }, { ...primitive, material: 1 }] }],
    materials: [
      { pbrMetallicRoughness: { baseColorFactor: [0.5, 0.25, 0, 1] }, doubleSided: true, extras: { ves_material_id: 'paint' } },
      { extensions: { KHR_materials_transmission: { transmissionFactor: 0.9 } } },
    ],
    extensionsUsed: ['KHR_materials_transmission'],
    accessors: [{ bufferView: 0, componentType: 5126, count: 6, type: 'VEC3', min: [0, 0, -y], max: [x, z, 0] }],
    bufferViews: [{ buffer: 0, byteLength: points.byteLength }],
    buffers: [{ byteLength: points.byteLength }],
    ...json,
  };
  const text = new TextEncoder().encode(JSON.stringify(document));
  const length = Math.ceil(text.length / 4) * 4;
  const file = new Uint8Array(28 + length + points.byteLength).fill(0x20);
  const view = new DataView(file.buffer);
  const header = [0x46546c67, 2, file.length, length, 0x4e4f534a];
  header.forEach((value, i) => view.setUint32(i * 4, value, true));
  file.set(text, 20);
  view.setUint32(20 + length, points.byteLength, true);
  view.setUint32(24 + length, 0x004e4942, true);
  file.set(new Uint8Array(points.buffer), 28 + length);
  return file.buffer;
}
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
  await expect(read(glb({ id: 'other' }))).rejects.toThrow('not in the exported revision');
  await expect(read(glb({ json: { buffers: [{ byteLength: 72, uri: 'http://example.com/a.bin' }] } }))).rejects.toThrow('links');
  await expect(read(glb({ json: { images: [{ uri: 'a.png' }] } }))).rejects.toThrow('links');
  await expect(read(glb({ json: { scenes: [{ nodes: [] }] } }))).rejects.toThrow('It contains no shapes.');
});
