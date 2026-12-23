import type { Instance } from '../src/api';

type Box = Pick<Instance, 'instance_id' | 'parent_id' | 'transform'> & {
  /** Opposite corners in the part's own frame, in millimetres. */
  low: number[];
  high: number[];
  /** Indices into the materials of the document. One primitive is written for each. */
  materials?: number[];
};
type Fault = { scale?: number; shift?: number; json?: object };

/** What the exporter writes for plain boxes: metres, Y up, and nested nodes that carry their instance ID. */
export function glb(boxes: Box[], { scale = 1, shift = 0, json = {} }: Fault = {}): ArrayBuffer {
  // Two triangles for each side: the axis it faces, and the side of the box it is on.
  const corners = [0, 1, 2].flatMap((axis) =>
    [0, 1].flatMap((side) => {
      const at = (u: number, v: number) => [side, u, v].map((_, i) => [side, u, v][(i - axis + 3) % 3]);
      const [a, b, c, d] = [at(0, 0), at(1, 0), at(1, 1), at(0, 1)];
      return side ? [a, b, c, a, c, d] : [a, c, b, a, d, c];
    }),
  );
  const toFile = ([x, y, z]: number[]) => [x / 1000, z / 1000, -y / 1000];
  const solids = boxes.map(({ low, high }) =>
    corners.map((corner) => toFile(corner.map((end, i) => (end ? high : low)[i] * scale))),
  );
  const points = new Float32Array(solids.flat(2));
  const size = corners.length * 12;
  const ends = (solid: number[][], pick: typeof Math.min) => [0, 1, 2].map((i) => Math.fround(pick(...solid.map((p) => p[i]))));
  const children = (id: string | null) => boxes.flatMap((box, i) => (box.parent_id === id ? [i] : []));
  const document = {
    asset: { version: '2.0' },
    ...{ scene: 0, scenes: [{ nodes: children(null) }] },
    nodes: boxes.map(({ instance_id, transform }, mesh) => {
      const [x, y, z] = transform.translation_mm;
      const [i, j, k, w] = transform.rotation_xyzw;
      const inside = children(instance_id);
      return {
        ...{ mesh, translation: toFile([x + shift, y, z]), rotation: [i, k, -j, w] },
        ...{ extras: { ves_instance_id: instance_id }, ...(inside.length && { children: inside }) },
      };
    }),
    meshes: boxes.map(({ materials = [undefined] }, i) => ({
      primitives: (materials as (number | undefined)[]).map((material) => ({ attributes: { POSITION: i }, material })),
    })),
    accessors: solids.map((solid, i) => ({
      ...{ bufferView: 0, byteOffset: i * size, componentType: 5126, count: corners.length, type: 'VEC3' },
      ...{ min: ends(solid, Math.min), max: ends(solid, Math.max) },
    })),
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
