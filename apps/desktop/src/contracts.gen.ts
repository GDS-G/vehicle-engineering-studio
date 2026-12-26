// Generated from contracts/foundation-v1.json, schema 1.6. Do not edit.
// Run `npm run types` after a contract change.

export interface Contracts {
  AcceptDeviation: AcceptDeviation;
  Accepted: Accepted;
  ActivateRule: ActivateRule;
  Activity: Activity;
  ActivityList: ActivityList;
  AddedConcern: AddedConcern;
  Amount: Amount;
  Artifact: Artifact;
  Assembly: Assembly;
  BendsOneWay: BendsOneWay;
  Bounds: Bounds;
  BuildRules: BuildRules;
  BuildRulesReport: BuildRulesReport;
  ChangeRule: ChangeRule;
  Checkpoint: Checkpoint;
  CheckpointArgs: CheckpointArgs;
  CloseConcern: CloseConcern;
  Command: Command;
  CommandResult: CommandResult;
  ConcernPicture: ConcernPicture;
  ConcernValue: ConcernValue;
  ConfirmRule: ConfirmRule;
  CreateProject: CreateProject;
  Deviation: Deviation;
  Deviations: Deviations;
  Drawing: Drawing;
  DrawingDeleted: DrawingDeleted;
  DrawingList: DrawingList;
  DrawingOutline: DrawingOutline;
  DrawingSummary: DrawingSummary;
  DrawingsDeleted: DrawingsDeleted;
  FallsBetween: FallsBetween;
  Finding: Finding;
  FlushSeam: FlushSeam;
  FreeOpening: FreeOpening;
  GenerationGraph: GenerationGraph;
  GraphNode: GraphNode;
  GraphStatus: GraphStatus;
  HiddenBy: HiddenBy;
  InstanceRef: InstanceRef;
  Job: Job;
  JobArtifact: JobArtifact;
  JobError: JobError;
  JobProgress: JobProgress;
  JobRequest: JobRequest;
  Joint: Joint;
  JointRef: JointRef;
  JointWidth: JointWidth;
  KeptFiles: KeptFiles;
  KeptFilesCleared: KeptFilesCleared;
  KeptFilesDeleted: KeptFilesDeleted;
  KeptFilesList: KeptFilesList;
  LedgeWidth: LedgeWidth;
  Mate: Mate;
  MateRef: MateRef;
  Material: Material;
  MaterialSlot: MaterialSlot;
  MissingPart: MissingPart;
  NoHollow: NoHollow;
  NoSharedVolume: NoSharedVolume;
  NoWayThrough: NoWayThrough;
  NodeRef: NodeRef;
  NumberedFinding: NumberedFinding;
  OpenPlace: OpenPlace;
  Outline: Outline;
  OutlineDrawing: OutlineDrawing;
  OutlineRef: OutlineRef;
  PartDefinition: PartDefinition;
  PartInstance: PartInstance;
  PartRole: PartRole;
  PlaceDrawing: PlaceDrawing;
  PlacedDrawing: PlacedDrawing;
  Places: Places;
  ProjectStorage: ProjectStorage;
  ProjectSummary: ProjectSummary;
  ProposeRule: ProposeRule;
  ReplaceRule: ReplaceRule;
  Replaces: Replaces;
  RevisionSummary: RevisionSummary;
  RollbackArgs: RollbackArgs;
  Rule: Rule;
  RuleEntry: RuleEntry;
  RuleFinding: RuleFinding;
  RuleFindings: RuleFindings;
  RuleProject: RuleProject;
  RuleStep: RuleStep;
  RuleSummary: RuleSummary;
  SeamDepth: SeamDepth;
  SeamWidth: SeamWidth;
  SetDrawingAccess: SetDrawingAccess;
  SetSettings: SetSettings;
  Settings: Settings;
  SettleDeviation: SettleDeviation;
  SharedDrawings: SharedDrawings;
  SheetThickness: SheetThickness;
  SmoothEdge: SmoothEdge;
  Snapshot: Snapshot;
  Socket: Socket;
  SocketRef: SocketRef;
  SourceArtifact: SourceArtifact;
  Storage: Storage;
  Transform: Transform;
  ValidSolid: ValidSolid;
  VehicleCheck: VehicleCheck;
  VehicleConcern: VehicleConcern;
  VehicleConcerns: VehicleConcerns;
  VehicleItem: VehicleItem;
  VehicleSpec: VehicleSpec;
}
/**
 * One finding of a report. What it says is taken from the report and never from the client.
 */
export interface AcceptDeviation {
  decided_by: "owner" | "team";
  deviation_id: string;
  finding: number;
  idempotency_key: string;
  job_id: string;
  reason: string;
  rule_id: string;
  rule_version: number;
}
export interface Accepted {
  deviation_id: string;
  reason: string;
  version: number;
}
/**
 * replaces and vehicle are those of the rule. They say that the person has seen that it counts
 * instead of a public rule, or for one vehicle only. A rule with one that is not named here is
 * not confirmed.
 */
export interface ActivateRule {
  expected_version: number;
  idempotency_key: string;
  replaces?: Replaces | null;
  vehicle?: string | null;
}
/**
 * The public rule that a rule counts instead of, in the version that the person has read.
 */
export interface Replaces {
  rule_id: string;
  version: number;
}
/**
 * One picture that an AI client read, or one deletion. It never holds the picture.
 *
 * build_picture_read is a picture of a built vehicle, all others are about drawings or job files.
 */
export interface Activity {
  action: "drawing_read" | "build_picture_read" | "drawing_deleted" | "job_files_deleted";
  at: string;
  by: "person" | "ai" | "command_line";
  name: string | null;
  project_id: string | null;
  size_bytes: number;
  subject: string;
}
/**
 * Newest first. Only the last 10,000 reads and the last 10,000 deletions are kept.
 */
export interface ActivityList {
  entries: Activity[];
  unreadable: number;
}
/**
 * A concern from an AI client and not from the studio. Only a person can close it.
 *
 * concern.id is made by the store and is a UUID, so no concern of the report has it.
 */
export interface AddedConcern {
  added_at: string;
  by: "ai";
  closed_at?: string | null;
  concern: VehicleConcern;
  job_id: string;
  reason?: string | null;
  state?: "open" | "closed";
  version?: number;
}
/**
 * An entry of "concerns" in the report of a vehicle build, for a person to look at.
 *
 * unclear is a place that was built with an assumption, design a flaw of the design itself.
 * A concern never changes checks, whatever its severity: high is for a person to look at first,
 * and null means not judged. conflict is the id of the entry of "conflicts" that says the same, so
 * that it is shown once. box_mm has the lowest and then the highest x, y and z in the
 * project frame of ADR-002.
 */
export interface VehicleConcern {
  assumed?: string | null;
  box_mm?: [number, number, number, number, number, number] | null;
  camera?: {
    [k: string]: unknown;
  } | null;
  code: string;
  conflict?: string | null;
  field?: string | null;
  id: string;
  kind: "unclear" | "design";
  outline?: string | null;
  part?: string | null;
  picture?: ConcernPicture | null;
  settle?: string | null;
  severity?: ("high" | "low") | null;
  title: string;
  unclear?: string | null;
  value?: ConcernValue | null;
  view?: ("side" | "plan" | "front" | "rear") | null;
}
/**
 * The drawing that a concern is about. box_px is left, top, right and bottom in it.
 */
export interface ConcernPicture {
  box_px?: [number, number, number, number] | null;
  sha256: string;
}
export interface ConcernValue {
  amount: number;
  unit: string;
}
export interface Amount {
  count: number;
  size_bytes: number;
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
/**
 * Here a stretch of any length counts. For `smooth_edge` it is one shorter than 300 mm.
 */
export interface BendsOneWay {
  dent_mm?: number;
  kind?: "bends_one_way";
  kink_degrees?: number;
}
/**
 * unreadable names entries that are damaged or come from a newer build.
 */
export interface BuildRules {
  rules: RuleEntry[];
  unreadable: string[];
}
/**
 * projects are those with the vehicle of the rule, or null for a rule for every vehicle.
 *
 * More than one can have the same vehicle. None is left if its vehicle was changed.
 */
export interface RuleEntry {
  history?: RuleStep[];
  local: boolean;
  projects?: RuleProject[] | null;
  recorded_at: string | null;
  rule: Rule;
}
/**
 * One version of a rule: who made it and by which way, as the service noted it.
 *
 * by is person or ai. way is api (the window, or another program with the token of this service),
 * mcp, cli, or code for a script past the service. null means that it was not recorded. This is a
 * trace and no proof: a script on this computer can write anything here.
 */
export interface RuleStep {
  by: string | null;
  recorded_at: string;
  state: string;
  version: number;
  way: string | null;
}
export interface RuleProject {
  name: string;
  project_id: string;
}
/**
 * One version of a rule. A change makes a new version; the old ones are kept.
 */
export interface Rule {
  check?:
    | (
        | FallsBetween
        | LedgeWidth
        | BendsOneWay
        | SmoothEdge
        | FreeOpening
        | NoWayThrough
        | HiddenBy
        | SeamWidth
        | FlushSeam
        | SeamDepth
        | JointWidth
        | SheetThickness
        | NoSharedVolume
        | ValidSolid
        | NoHollow
      )
    | null;
  check_text?: string | null;
  decided_by: "owner" | "team";
  limits_basis?: ("decided" | "proposed") | null;
  /**
   * @maxItems 32
   */
  parts?: string[];
  replaced_by?: string | null;
  replaces?: Replaces | null;
  rule_id: string;
  state?: "proposed" | "active" | "replaced" | "withdrawn";
  text: string;
  unchecked?: string | null;
  vehicle?: string | null;
  version?: number;
}
/**
 * The panel falls all the way from one place to another. Without limits only that counts.
 */
export interface FallsBetween {
  flattest_degrees?: number | null;
  kind?: "falls_between";
  longest_mm?: number | null;
}
export interface LedgeWidth {
  kind?: "ledge_width";
  widest_mm?: number | null;
}
export interface SmoothEdge {
  dent_mm?: number;
  kind?: "smooth_edge";
  kink_degrees?: number;
}
/**
 * Lines straight down through an opening meet no part above a height that the place states.
 *
 * Parts with these roles close the opening and do not count.
 */
export interface FreeOpening {
  /**
   * @maxItems 32
   */
  closed_by?: string[];
  kind?: "free_opening";
  margin_mm?: number;
  spacing_mm?: number;
}
/**
 * Lines from the side always meet metal. A hole smaller than the spacing can be missed.
 */
export interface NoWayThrough {
  kind?: "no_way_through";
  spacing_mm?: number;
}
/**
 * What is pressed in or out by more than this lies where these parts cover it.
 */
export interface HiddenBy {
  /**
   * @minItems 1
   * @maxItems 32
   */
  covers: string[];
  kind?: "hidden_by";
  pressed_mm?: number;
}
export interface SeamWidth {
  gap_mm: number;
  kind?: "seam_width";
  tolerance_mm: number;
}
/**
 * Both skins beside a seam have the same height and the same slope there.
 */
export interface FlushSeam {
  kind?: "flush_seam";
  slope_degrees: number;
  step_mm: number;
}
/**
 * How far one looks into a seam before a surface comes. Parts of `may_fill` do not count.
 */
export interface SeamDepth {
  clear_mm: number;
  kind?: "seam_depth";
  /**
   * @maxItems 32
   */
  may_fill?: string[];
}
/**
 * The gap along each joint between two parts with these roles.
 */
export interface JointWidth {
  /**
   * @minItems 2
   * @maxItems 2
   */
  between: string[][];
  gap_mm: number;
  kind?: "joint_width";
  may_touch?: boolean;
  tolerance_mm: number;
}
/**
 * Sheets are this thick, and the parts of `thicker` are thicker everywhere.
 *
 * A role in none of the three lists is `not_checked`, so that a new kind of part is noticed.
 */
export interface SheetThickness {
  kind?: "sheet_thickness";
  /**
   * @maxItems 64
   */
  no_metal?: string[];
  /**
   * @minItems 1
   * @maxItems 32
   */
  sheets: string[];
  thick_mm: number;
  /**
   * @maxItems 32
   */
  thicker?: string[];
  tolerance_mm: number;
}
export interface NoSharedVolume {
  kind?: "no_shared_volume";
  noise_mm3?: number;
}
export interface ValidSolid {
  kind?: "valid_solid";
}
/**
 * How far the outer skin sinks below a straight line that lies on it at both ends.
 *
 * A line ends where the skin ends. The crest of a stated ridge is no end of a line. Parts of
 * `inside` are no outer skin. A role in neither list is `not_checked`, as in `SheetThickness`.
 */
export interface NoHollow {
  deepest_mm: number;
  /**
   * @maxItems 64
   */
  inside?: string[];
  kind?: "no_hollow";
  over_mm?: number;
  /**
   * @minItems 1
   * @maxItems 32
   */
  skin: string[];
}
/**
 * What a build does about each rule. It judges no build: that is Job.checks of the build.
 *
 * unreadable names rules and deviations of this data folder that could not be used. missing are
 * planned parts that the build does not have. No rule that is not met says little while places
 * were not measured: open_places names them with the reason.
 */
export interface BuildRulesReport {
  build_job_id: string;
  build_revision: number;
  counts: {
    [k: string]: number;
  };
  job_id: string;
  missing?: MissingPart[];
  open_places?: OpenPlace[];
  parts?: PartRole[];
  places?: Places | null;
  rules: RuleSummary[];
  unreadable: string[];
  vehicle: string;
}
/**
 * A part that was planned and is not in the build. No rule that needs it can be met.
 */
export interface MissingPart {
  name: string;
  reason: string;
  role: string;
}
/**
 * A place that was measured partly or not at all, for a person to read.
 */
export interface OpenPlace {
  kind: string;
  name: string;
  /**
   * @maxItems 32
   */
  parts?: string[];
  reason: string;
}
export interface PartRole {
  name: string;
  role: string;
}
/**
 * The planned places, such as the seams of the doors, by how far they were measured.
 *
 * Without it "0 not met" reads as good, even if nobody could look at the places.
 */
export interface Places {
  measured?: string[];
  not_measured?: string[];
  partly?: string[];
}
/**
 * One rule in a report, with the number of findings of each kind.
 */
export interface RuleSummary {
  accepted: number;
  limits_basis: ("decided" | "proposed") | null;
  met: number;
  not_checked: number;
  not_met: number;
  places?: Places | null;
  proposed: boolean;
  reasons?: string[];
  replaces?: Replaces | null;
  rule_id: string;
  status: "met" | "not_met" | "not_checked";
  text: string;
  version: number;
}
/**
 * A field that the request leaves out stays as it is. Only an explicit null clears it.
 *
 * So a client that does not know a field cannot end it by accident. With replaces null, the public
 * rule counts again. The vehicle of a rule never changes.
 */
export interface ChangeRule {
  check?:
    | (
        | FallsBetween
        | LedgeWidth
        | BendsOneWay
        | SmoothEdge
        | FreeOpening
        | NoWayThrough
        | HiddenBy
        | SeamWidth
        | FlushSeam
        | SeamDepth
        | JointWidth
        | SheetThickness
        | NoSharedVolume
        | ValidSolid
        | NoHollow
      )
    | null;
  check_text?: string | null;
  decided_by: "owner" | "team";
  expected_version: number;
  idempotency_key: string;
  limits_basis?: ("decided" | "proposed") | null;
  /**
   * @maxItems 32
   */
  parts?: string[];
  replaces?: Replaces | null;
  text: string;
  unchecked?: string | null;
}
export interface Checkpoint {
  checkpoint_id: string;
  label: string;
  source_revision: number;
}
export interface CheckpointArgs {
  label: string;
}
/**
 * expected_version is the version that the person has read.
 */
export interface CloseConcern {
  expected_version: number;
  idempotency_key: string;
  reason?: string | null;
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
    | JointRef
    | GraphNode
    | NodeRef
    | RollbackArgs
    | Outline
    | OutlineRef;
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
    | "remove_joint"
    | "define_node"
    | "remove_node"
    | "rollback"
    | "define_outline"
    | "remove_outline";
  project_id: string;
  schema_version?: "1.0" | "1.1" | "1.2" | "1.3" | "1.4" | "1.5" | "1.6";
}
export interface VehicleSpec {
  body_type?: ("three_box" | "two_box" | "van" | "pickup") | null;
  construction?: ("ladder" | "unibody") | null;
  front_overhang_mm?: number | null;
  front_track_mm?: number | null;
  height_mm?: number | null;
  length_mm?: number | null;
  name: string;
  provenance: string;
  rear_overhang_mm?: number | null;
  rear_track_mm?: number | null;
  rim_diameter_in?: number | null;
  track_mm?: number | null;
  tyre_diameter_mm?: number | null;
  tyre_width_mm?: number | null;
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
/**
 * One generation step. generator is a job type when the node is built by a job.
 */
export interface GraphNode {
  generator: string;
  generator_version: string;
  /**
   * @maxItems 256
   */
  inputs?: string[];
  kind: string;
  /**
   * @maxItems 256
   */
  material_ids?: string[];
  node_id: string;
  parameters?: {
    /**
     * This interface was referenced by `undefined`'s JSON-Schema definition
     * via the `patternProperty` "^[a-z0-9]+(?:[-_.][a-z0-9]+)*$".
     */
    [k: string]: boolean | number | string | null;
  };
  /**
   * @maxItems 14
   */
  spec_fields?: (
    | "length_mm"
    | "width_mm"
    | "height_mm"
    | "wheelbase_mm"
    | "front_overhang_mm"
    | "rear_overhang_mm"
    | "track_mm"
    | "rim_diameter_in"
    | "front_track_mm"
    | "rear_track_mm"
    | "construction"
    | "body_type"
    | "tyre_diameter_mm"
    | "tyre_width_mm"
  )[];
}
export interface NodeRef {
  node_id: string;
}
/**
 * Restore the design of an earlier revision as a new revision. History is kept.
 */
export interface RollbackArgs {
  revision: number;
}
/**
 * Flat line in one view. Side is (x, z), plan is (x, y), front and rear are (y, z).
 *
 * - reference: only kept;
 * - silhouette in the side view: closed, on the centre plane;
 * - silhouette in the plan view: half width along the vehicle, front to rear, y from 0 up;
 * - silhouette in the front or rear view: half width from bottom to top, y from 0 up;
 * - section in the front or rear view: half width from bottom to top at station x;
 * - opening: closed, cuts through the body;
 * - panel: an edge between panels, lies on the body and does not cut it. `panel` names the part
 *   it belongs to; without a name it counts as other. It is open or closed. In the plan, front
 *   and rear view it is the left half, and what ends on the centre plane goes on mirrored.
 *
 * `curve` gives the line between the points, and `half_widths` the one of a plan silhouette. A
 * closed line does not repeat its first point. A smooth line may reach a few millimetres across
 * the centre plane; whoever builds from it cuts it there.
 */
export interface Outline {
  accuracy_mm?: number | null;
  closed: boolean;
  /**
   * @maxItems 200
   */
  corners: number[];
  drawing?: OutlineDrawing | null;
  outline_id: string;
  panel?: ("hood" | "trunk" | "front_door" | "rear_door" | "front_bumper" | "rear_bumper" | "other") | null;
  /**
   * @minItems 2
   * @maxItems 500
   */
  points: [number, number][];
  provenance: string;
  slug: string;
  use?: "reference" | "silhouette" | "section" | "opening" | "panel";
  view: "side" | "plan" | "front" | "rear";
  x?: number | null;
}
/**
 * Where the drawing lay while the outline was traced. The picture itself is not stored.
 */
export interface OutlineDrawing {
  mm_per_pixel: number;
  /**
   * @minItems 2
   * @maxItems 2
   */
  position_mm: [number, number];
  quarter_turns?: number;
  sha256: string;
  size_px?: [number, number] | null;
  tilt_degrees?: number | null;
  tilt_error_degrees?: number | null;
  view: "front" | "rear" | "left" | "right" | "top" | "under";
}
export interface OutlineRef {
  outline_id: string;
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
  graph?: GenerationGraph | null;
  name: string;
  outlines?: Outline[] | null;
  project_id: string;
  revision: number;
  schema_version?: "1.0" | "1.1" | "1.2" | "1.3" | "1.4" | "1.5" | "1.6";
  status?: "draft";
  vehicle_spec?: VehicleSpec | null;
}
export interface GenerationGraph {
  /**
   * @maxItems 4096
   */
  nodes?: GraphNode[];
}
export interface ConfirmRule {
  expected_version: number;
  idempotency_key: string;
}
export interface CreateProject {
  creation_key: string;
  name: string;
}
/**
 * What was accepted for one vehicle, although it does not meet a rule.
 *
 * From `place` to `sha256` it holds what the finding said; `report.said` gives these fields.
 */
export interface Deviation {
  at_mm?: [number, number, number] | null;
  decided_by: "owner" | "team";
  deviation_id: string;
  length_mm?: number | null;
  middle_mm?: [number, number, number] | null;
  on: string;
  /**
   * @maxItems 32
   */
  parts?: string[];
  place?: string | null;
  reason: string;
  rule_id: string;
  rule_version: number;
  /**
   * @maxItems 500
   */
  sha256?: string[];
  state?: "proposed" | "active" | "withdrawn";
  value?: number | null;
  vehicle: string;
  version?: number;
  words?: string | null;
}
export interface Deviations {
  deviations: Deviation[];
  unreadable: string[];
}
export interface Drawing {
  added_at: string;
  file: "ok" | "missing" | "damaged";
  last_used_at: string;
  media_type: "image/png" | "image/jpeg" | "image/webp";
  name: string;
  outlines: DrawingOutline[];
  sha256: string;
  size_bytes: number;
  state: "in_use" | "placed" | "recent" | "unused";
  views: ("front" | "rear" | "left" | "right" | "top" | "under")[];
}
export interface DrawingOutline {
  current: boolean;
  latest_revision: number;
  slug: string;
}
export interface DrawingDeleted {
  delete_pending: boolean;
  project_id: string;
  sha256: string;
  size_bytes: number;
}
/**
 * While a revision cannot be read, no drawing of the project counts as unused.
 */
export interface DrawingList {
  ai_may_see: boolean;
  drawings: Drawing[];
  project_id: string;
  unreadable_drawings: number;
  unreadable_revisions: number[];
  views: PlacedDrawing[];
}
export interface PlacedDrawing {
  mm_per_pixel?: number | null;
  position_mm?: [number, number] | null;
  quarter_turns?: number;
  sha256: string;
  size_px?: [number, number] | null;
  tilt_degrees?: number | null;
  tilt_error_degrees?: number | null;
  version: number;
  view: "front" | "rear" | "left" | "right" | "top" | "under";
}
/**
 * What a clean-up needs to know.
 *
 * in_use: an outline of any saved revision names it.
 * placed: it lies in a view, but nothing is traced from it yet.
 * recent: neither, but added, or taken out of a view, in the last 24 hours.
 * unused: none of these. Only these can be deleted by an AI client.
 */
export interface DrawingSummary {
  added_at: string;
  file: "ok" | "missing" | "damaged";
  last_used_at: string;
  sha256: string;
  size_bytes: number;
  state: "in_use" | "placed" | "recent" | "unused";
}
export interface DrawingsDeleted {
  drawings: DrawingDeleted[];
  freed_bytes: number;
}
/**
 * part_revision is set when subject_ids names a part and only that revision is concerned.
 */
export interface Finding {
  allowed?: number | null;
  measured?: number | null;
  message: string;
  part_revision?: number | null;
  rule: string;
  severity: "error" | "warning";
  subject_ids: string[];
  units?: ("mm" | "rad") | null;
}
/**
 * All lists are topological, so dirty can be regenerated front to back.
 *
 * missing_outputs names the dirty nodes that were built but have lost an output file.
 */
export interface GraphStatus {
  dirty: string[];
  missing_outputs: string[];
  order: string[];
  revision: number;
}
/**
 * succeeded, failed and cancelled are final. new_revision is set only if a job committed.
 *
 * checks is only there for a finished job that checks what it built. Nothing but pass is passed.
 * progress is only there while a job runs that reports it.
 */
export interface Job {
  artifacts?: JobArtifact[];
  attempts: number;
  base_revision: number;
  cancel_requested: boolean;
  checks?: ("pass" | "incomplete" | "fail") | null;
  created_at: string;
  error?: JobError | null;
  finished_at?: string | null;
  idempotency_key: string;
  job_id: string;
  job_type: string;
  max_attempts: number;
  new_revision?: number | null;
  node_id?: string | null;
  params: {
    [k: string]: unknown;
  };
  progress?: JobProgress | null;
  project_id: string;
  replayed?: boolean;
  report?: {
    [k: string]: unknown;
  } | null;
  started_at?: string | null;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  timeout_s: number;
}
export interface JobArtifact {
  artifact_id: string;
  name: string;
  size_bytes: number;
}
export interface JobError {
  code: string;
  message: string;
}
/**
 * What a running job does now. done of total steps are finished; steps differ in length.
 */
export interface JobProgress {
  done: number;
  step: string;
  total: number;
}
/**
 * Queue one allowlisted job. A retry with the same key and input returns the same job.
 *
 * With node_id the job builds that graph node: its job type and parameters come from the node,
 * and success marks the node clean. Without node_id, job_type is required.
 */
export interface JobRequest {
  base_revision: number;
  idempotency_key: string;
  job_type?: string | null;
  max_attempts?: number;
  node_id?: string | null;
  params?: {
    [k: string]: unknown;
  };
  project_id: string;
  schema_version?: "1.2";
  /**
   * Seconds until the job is stopped. Best left out: then the limit of the job type applies, 3600 for vehicle-build, 1800 for build-rules-check and 120 for the others. list_capabilities has the present limit of each type.
   */
  timeout_s?: number;
}
/**
 * What the attempts of one ended job left on the disk: request, log and partial output.
 *
 * The request can hold a copy of the project. What cannot be read in a damaged record is null.
 * With delete_pending the files could not be deleted yet and go when the service starts again.
 */
export interface KeptFiles {
  attempts: number;
  base_revision: number | null;
  delete_pending: boolean;
  error: JobError | null;
  finished_at: string | null;
  job_id: string;
  job_type: string | null;
  project_id: string | null;
  project_name: string | null;
  size_bytes: number;
  status: ("succeeded" | "failed" | "cancelled") | null;
}
/**
 * What a clean-up took. A job in failed_jobs still has its files; try again later.
 */
export interface KeptFilesCleared {
  failed_jobs: string[];
  freed_bytes: number;
  jobs: KeptFilesDeleted[];
}
/**
 * Nothing is left if delete_pending is false. Otherwise the rest goes at the next start.
 */
export interface KeptFilesDeleted {
  delete_pending: boolean;
  job_id: string;
  left_bytes: number;
}
/**
 * Newest first. The totals also count jobs beyond the limit of the list.
 */
export interface KeptFilesList {
  jobs: KeptFiles[];
  total_bytes: number;
  total_jobs: number;
}
export interface NumberedFinding {
  finding: RuleFinding;
  number: number;
}
/**
 * Its own name, because the check of an assembly has a Finding too.
 */
export interface RuleFinding {
  accepted?: Accepted | null;
  at_mm?: [number, number, number] | null;
  length_mm?: number | null;
  limit?: number | null;
  middle_mm?: [number, number, number] | null;
  /**
   * @maxItems 32
   */
  parts?: string[];
  place?: string | null;
  reason?: string | null;
  spacing_mm?: number | null;
  status: "met" | "not_met" | "not_checked";
  unit?: ("mm" | "mm3" | "degrees" | "percent") | null;
  value?: number | null;
  worse?: "higher" | "lower";
}
export interface PlaceDrawing {
  expected_version: number | null;
  mm_per_pixel?: number | null;
  position_mm?: [number, number] | null;
  quarter_turns?: number;
  sha256: string;
  size_px?: [number, number] | null;
  tilt_degrees?: number | null;
  tilt_error_degrees?: number | null;
}
export interface ProjectStorage {
  drawings_in_use: Amount;
  drawings_placed: Amount;
  drawings_recent: Amount;
  drawings_unused: Amount;
  kept_files: Amount;
  name: string | null;
  project_id: string;
}
/**
 * revision is the current one. Read the snapshot for the design.
 *
 * A null name means that the stored creation request is damaged. The project may still open.
 */
export interface ProjectSummary {
  name: string | null;
  project_id: string;
  revision: number;
}
/**
 * With only_project, the rule is for the vehicle of that project alone.
 */
export interface ProposeRule {
  check?:
    | (
        | FallsBetween
        | LedgeWidth
        | BendsOneWay
        | SmoothEdge
        | FreeOpening
        | NoWayThrough
        | HiddenBy
        | SeamWidth
        | FlushSeam
        | SeamDepth
        | JointWidth
        | SheetThickness
        | NoSharedVolume
        | ValidSolid
        | NoHollow
      )
    | null;
  check_text?: string | null;
  decided_by: "owner" | "team";
  idempotency_key: string;
  limits_basis?: ("decided" | "proposed") | null;
  only_project?: string | null;
  /**
   * @maxItems 32
   */
  parts?: string[];
  replaces?: Replaces | null;
  text: string;
  unchecked?: string | null;
}
export interface ReplaceRule {
  expected_version: number;
  idempotency_key: string;
  replaced_by: string;
}
/**
 * operation is the command that made this revision, or create_project for revision 0.
 *
 * A null operation or time was not recorded. Revisions made by older builds have no time.
 * name is that of the outline, part, material, vehicle or checkpoint that the command set.
 */
export interface RevisionSummary {
  created_at: string | null;
  name?: string | null;
  operation: string | null;
  revision: number;
}
export interface RuleFindings {
  findings: NumberedFinding[];
  not_listed: number;
  rule: RuleSummary;
}
export interface SetDrawingAccess {
  ai_may_see: boolean;
}
/**
 * on_load keeps a drawing with the project as soon as a person loads it, on_request only
 * when they ask for it. A change deletes nothing.
 */
export interface SetSettings {
  expected_version: number;
  keep_drawings: "on_load" | "on_request";
}
export interface Settings {
  keep_drawings: "on_load" | "on_request";
  version: number;
}
export interface SettleDeviation {
  expected_version: number;
  idempotency_key: string;
  reason?: string | null;
  state: "active" | "withdrawn";
}
/**
 * For an AI client. details stays null until the person shares the drawings.
 */
export interface SharedDrawings {
  ai_may_see: boolean;
  details: DrawingList | null;
  drawings: DrawingSummary[];
  project_id: string;
}
/**
 * Disk space by use. kept_files counts jobs, the others count files.
 */
export interface Storage {
  artifacts: Amount;
  database_bytes: number;
  drawings_in_use: Amount;
  drawings_placed: Amount;
  drawings_recent: Amount;
  drawings_unused: Amount;
  free_bytes: number;
  keep_drawings: "on_load" | "on_request";
  kept_files: Amount;
  projects: ProjectStorage[];
}
/**
 * What a vehicle build of one revision would lack or assume, without building anything.
 *
 * complete is false for the quick answer: planning can find more, above all assumptions.
 * missing means not given. Only buildable says whether a build can start.
 */
export interface VehicleCheck {
  assumptions?: VehicleItem[];
  buildable: boolean;
  complete: boolean;
  conflicts?: VehicleItem[];
  left_out?: VehicleItem[];
  missing?: VehicleItem[];
  revision: number;
  unsuitable_folder?: string | null;
}
/**
 * One thing a vehicle build lacks, assumes or finds. The sentence is ready to show.
 */
export interface VehicleItem {
  code: string;
  field?: string | null;
  id?: string | null;
  part?: string | null;
  sentence: string;
}
/**
 * The concerns of one vehicle build, high ones first. Empty until the build has succeeded.
 *
 * not_listed counts the entries that are missing here: the report was shortened, or an entry
 * cannot be read. The file report.json of the build has all of them.
 *
 * added holds those of AI clients, oldest first, also closed ones. They are no part of the report.
 */
export interface VehicleConcerns {
  added?: AddedConcern[];
  added_unreadable?: number;
  concerns: VehicleConcern[];
  job_id: string;
  not_listed: number;
  revision: number;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
}
