// Reads the GLB of an export job into one shape for each placed part.
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import type { AssemblyData, Instance } from './api';
import { worldMatrices } from './model';

/** Geometry is in millimetres in the part's own frame. A material index is a geometry group. */
export type Shape = {
  partId: string;
  partRevision: number;
  geometry: THREE.BufferGeometry;
  /** Finding the sharp edges is slow, so it is done once. */
  edges: THREE.BufferGeometry;
  /** color is null for a part without a material. */
  materials: { color: THREE.Color | null; seeThrough: boolean; side: THREE.Side }[];
};
export type Shapes = Map<string, Shape>;
const DAMAGED = 'The file is damaged or incomplete.';
export const SHARP = 25; // Degrees between two faces.

/** The exported shape of an instance, unless its part has another revision by now. */
export function shapeOf(shapes: Shapes | undefined, item: Instance): Shape | undefined {
  const shape = shapes?.get(item.instance_id);
  return shape?.partId === item.part_id && shape.partRevision === item.part_revision ? shape : undefined;
}

/** glTF is in metres with Y up: the point (x, y, z) mm is stored as (x, z, -y) / 1000. */
const TO_VEHICLE = new THREE.Matrix4().set(
  ...([1000, 0, 0, 0, 0, 0, -1000, 0, 0, 1000, 0, 0, 0, 0, 0, 1] as Parameters<THREE.Matrix4['set']>),
);

/** A reason that is written for the user. */
class Refused extends Error {}

/** Exports hold everything in one file. A link would make the window fetch something else. */
function refuseLinks(glb: ArrayBuffer) {
  const view = new DataView(glb);
  if (glb.byteLength < 20 || view.getUint32(0, true) !== 0x46546c67) throw new Refused('It is not a GLB file.');
  // The loader accepts any order of chunks. Only the first is checked here, so it must be the JSON.
  if (view.getUint32(8, true) !== glb.byteLength || view.getUint32(16, true) !== 0x4e4f534a) throw new Refused(DAMAGED);
  const text = new TextDecoder().decode(new Uint8Array(glb, 20, view.getUint32(12, true)));
  const { buffers = [], images = [] } = JSON.parse(text);
  if (images.length || buffers.some((b: { uri?: string }) => b.uri !== undefined)) {
    throw new Refused('It contains images or links to other files, which exports never do.');
  }
}

/**
 * assembly is the project revision that was exported. Shapes are taken from where the file puts them,
 * relative to where that revision puts the part, so a wrong scale or position in the file stays visible.
 */
export async function readExport(glb: ArrayBuffer, assembly: AssemblyData): Promise<Shapes> {
  try {
    return await read(glb, assembly);
  } catch (e) {
    throw e instanceof Refused ? e : new Refused(DAMAGED); // The loader's own messages are for programmers.
  }
}

async function read(glb: ArrayBuffer, assembly: AssemblyData): Promise<Shapes> {
  refuseLinks(glb);
  const { scene } = await new GLTFLoader().parseAsync(glb, '');
  scene.updateMatrixWorld(true);
  const world = worldMatrices(assembly.instances);
  const found = new Map<string, THREE.Mesh[]>();
  scene.traverse((node) => {
    if (!(node as THREE.Mesh).isMesh) return;
    // A mesh with several materials is loaded as children of the node that carries the ID.
    let owner: THREE.Object3D | null = node;
    while (owner && owner.userData.ves_instance_id === undefined) owner = owner.parent;
    const id = owner?.userData.ves_instance_id;
    if (!world.has(id)) throw new Refused('It contains a shape that is not in the exported revision.');
    found.set(id, [...(found.get(id) ?? []), node as THREE.Mesh]);
  });
  const shapes: Shapes = new Map();
  for (const item of assembly.instances) {
    const meshes = found.get(item.instance_id);
    if (!meshes) continue;
    const toPart = world.get(item.instance_id)!.clone().invert().multiply(TO_VEHICLE);
    const pieces = meshes.map((mesh) =>
      mesh.geometry.clone().applyMatrix4(toPart.clone().multiply(mesh.matrixWorld)),
    );
    // null when the pieces carry different data, such as one with normals and one without.
    const geometry = mergeGeometries(pieces, true);
    if (!geometry) throw new Refused('The pieces of one part do not fit together.');
    shapes.set(item.instance_id, {
      partId: item.part_id,
      partRevision: item.part_revision,
      geometry,
      edges: new THREE.EdgesGeometry(geometry, SHARP),
      materials: meshes.map((mesh) => {
        const { color, transmission = 0, side, userData } = mesh.material as THREE.MeshPhysicalMaterial;
        return { color: userData.ves_material_id ? color : null, seeThrough: transmission > 0.3, side };
      }),
    });
  }
  if (!shapes.size) throw new Refused('It contains no shapes.');
  return shapes;
}
