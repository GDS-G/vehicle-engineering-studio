// Generated from contracts/foundation-v1.json, schema 1.1. Do not edit.
// Run `npm run types` after a contract change.

export interface Contracts {
  Artifact: Artifact;
  Assembly: Assembly;
  Bounds: Bounds;
  Checkpoint: Checkpoint;
  CheckpointArgs: CheckpointArgs;
  Command: Command;
  CommandResult: CommandResult;
  CreateProject: CreateProject;
  Finding: Finding;
  InstanceRef: InstanceRef;
  Joint: Joint;
  JointRef: JointRef;
  Mate: Mate;
  MateRef: MateRef;
  Material: Material;
  MaterialSlot: MaterialSlot;
  PartDefinition: PartDefinition;
  PartInstance: PartInstance;
  Snapshot: Snapshot;
  Socket: Socket;
  SocketRef: SocketRef;
  SourceArtifact: SourceArtifact;
  Transform: Transform;
  VehicleSpec: VehicleSpec;
}
export interface Artifact {
  artifact_id: string;
  sha256: string;
  size_bytes: number;
}
export interface Assembly {
  /**
   * @maxItems 4096
   */
  instances?: PartInstance[];
  /**
   * @maxItems 4096
   */
  joints?: Joint[];
  /**
   * @maxItems 1024
   */
  materials?: Material[];
  /**
   * @maxItems 8192
   */
  mates?: Mate[];
  /**
   * @maxItems 4096
   */
  parts?: PartDefinition[];
}
/**
 * transform is the rest pose in the parent instance frame, or the vehicle frame at root.
 */
export interface PartInstance {
  collision_role?: "none" | "static" | "dynamic" | "trigger";
  instance_id: string;
  parent_id?: string | null;
  part_id: string;
  part_revision: number;
  slug: string;
  transform: Transform;
  visible?: boolean;
}
export interface Transform {
  /**
   * @minItems 4
   * @maxItems 4
   */
  rotation_xyzw?: [number, number, number, number];
  /**
   * @minItems 3
   * @maxItems 3
   */
  translation_mm?: [number, number, number];
}
/**
 * Motion of child relative to its parent. Units: rad for revolute, mm for prismatic.
 */
export interface Joint {
  axis?: [number, number, number] | null;
  child_instance_id: string;
  drive_channel?: string | null;
  joint_id: string;
  kind: "fixed" | "revolute" | "prismatic";
  maximum?: number | null;
  minimum?: number | null;
  /**
   * @minItems 3
   * @maxItems 3
   */
  origin_mm?: [number, number, number];
  rest?: number | null;
  slug: string;
}
/**
 * Metallic-roughness definition. Colours are linear, not sRGB.
 */
export interface Material {
  /**
   * @minItems 4
   * @maxItems 4
   */
  base_color_rgba: [number, number, number, number];
  /**
   * @minItems 3
   * @maxItems 3
   */
  emissive_rgb?: [number, number, number];
  material_id: string;
  metallic?: number;
  roughness?: number;
  slug: string;
  transmission?: number;
}
export interface Mate {
  a: SocketRef;
  b: SocketRef;
  mate_id: string;
}
export interface SocketRef {
  instance_id: string;
  socket_id: string;
}
export interface PartDefinition {
  /**
   * @maxItems 32
   */
  artifacts?: SourceArtifact[];
  bounds?: Bounds | null;
  family: string;
  generator: string;
  generator_version: string;
  geometry_kind: "cad" | "mesh_native";
  mass_kg?: number | null;
  /**
   * @maxItems 64
   */
  material_slots?: MaterialSlot[];
  parameters?: {
    /**
     * This interface was referenced by `undefined`'s JSON-Schema definition
     * via the `patternProperty` "^[a-z0-9]+(?:[-_.][a-z0-9]+)*$".
     */
    [k: string]: boolean | number | string | null;
  };
  part_id: string;
  provenance: string;
  revision: number;
  slug: string;
  /**
   * @maxItems 256
   */
  sockets?: Socket[];
  unknown_reasons?: {
    [k: string]: string;
  };
}
export interface SourceArtifact {
  artifact_id: string;
  role: "step" | "brep" | "mesh_source" | "runtime_mesh" | "reference" | "report";
}
export interface Bounds {
  /**
   * @minItems 3
   * @maxItems 3
   */
  maximum_mm: [number, number, number];
  /**
   * @minItems 3
   * @maxItems 3
   */
  minimum_mm: [number, number, number];
}
export interface MaterialSlot {
  material_id?: string | null;
  name: string;
}
/**
 * Part-local mounting datum. A mated pair is coincident with identical orientation.
 */
export interface Socket {
  angle_tolerance_rad: number;
  interface_type: string;
  /**
   * @minItems 1
   * @maxItems 16
   */
  mates_with: string[];
  name: string;
  position_tolerance_mm: number;
  role: string;
  socket_id: string;
  transform: Transform;
}
export interface Checkpoint {
  checkpoint_id: string;
  label: string;
  source_revision: number;
}
export interface CheckpointArgs {
  label: string;
}
export interface Command {
  args:
    | VehicleSpec
    | CheckpointArgs
    | Material
    | PartDefinition
    | PartInstance
    | InstanceRef
    | Joint
    | Mate
    | MateRef
    | JointRef;
  base_revision: number;
  dry_run?: boolean;
  idempotency_key: string;
  operation:
    | "set_vehicle_spec"
    | "create_checkpoint"
    | "define_material"
    | "define_part"
    | "attach_component"
    | "detach_component"
    | "define_joint"
    | "connect_sockets"
    | "disconnect_sockets"
    | "remove_joint";
  project_id: string;
  schema_version?: "1.0" | "1.1";
}
export interface VehicleSpec {
  front_overhang_mm?: number | null;
  height_mm?: number | null;
  length_mm?: number | null;
  name: string;
  provenance: string;
  rear_overhang_mm?: number | null;
  rim_diameter_in?: number | null;
  track_mm?: number | null;
  unknown_reasons: {
    [k: string]: string;
  };
  vehicle_class?: "passenger_car";
  vehicle_id: string;
  wheelbase_mm?: number | null;
  width_mm?: number | null;
}
export interface InstanceRef {
  instance_id: string;
}
export interface MateRef {
  mate_id: string;
}
export interface JointRef {
  joint_id: string;
}
export interface CommandResult {
  approval_required?: boolean;
  new_revision: number;
  project_id: string;
  replayed?: boolean;
  snapshot: Snapshot;
  status: "applied" | "dry_run";
}
export interface Snapshot {
  assembly?: Assembly | null;
  authoring_units?: "mm";
  checkpoints?: Checkpoint[];
  frame?: "right-handed:X-forward,Y-left,Z-up";
  name: string;
  project_id: string;
  revision: number;
  schema_version?: "1.0" | "1.1";
  status?: "draft";
  vehicle_spec?: VehicleSpec | null;
}
export interface CreateProject {
  creation_key: string;
  name: string;
}
export interface Finding {
  allowed?: number | null;
  measured?: number | null;
  message: string;
  rule: string;
  severity: "error" | "warning";
  subject_ids: string[];
  units?: ("mm" | "rad") | null;
}
