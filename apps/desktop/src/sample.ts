// Synthetic assembly for trying the studio. Every size is a made-up test value, not a vehicle design.
import type { Edit } from './api';
import type { Joint, Material, PartDefinition, PartInstance, Socket } from './contracts.gen';
import type { Vec3 } from './model';

type Quat = [number, number, number, number];
type At = { at?: Vec3; q?: Quat };
const NONE: Quat = [0, 0, 0, 1];
const HALF_TURN: Quat = [0, 0, 1, 0];
const pitch = (radians: number): Quat => [0, Math.sin(radians / 2), 0, Math.cos(radians / 2)];
const pose = ({ at = [0, 0, 0], q = NONE }: At) => ({ translation_mm: at, rotation_xyzw: q });
const id = () => crypto.randomUUID();

/** How far the sample seats one wheel off its hub, so the findings list starts with an error. */
export const SAMPLE_MISFIT_MM = 4;

export function sampleEdits(): Edit[] {
  const edits: Edit[] = [];

  const material = (slug: string, rgb: Vec3, more: Partial<Material> = {}) => {
    const args: Material = {
      material_id: id(),
      slug,
      base_color_rgba: [...rgb, 1],
      roughness: 0.6,
      ...more,
    };
    edits.push({ operation: 'define_material', args });
    return args.material_id;
  };
  const paint = material('body-paint', [0.47, 0.44, 0.37], { roughness: 0.35 });
  const alloy = material('structure-alloy', [0.3, 0.32, 0.34], { metallic: 0.6 });
  const rubber = material('tyre-rubber', [0.035, 0.036, 0.04], { roughness: 0.9 });
  const glass = material('glazing', [0.35, 0.45, 0.46], { transmission: 0.85, roughness: 0.05 });
  const trim = material('seat-trim', [0.27, 0.13, 0.07], { roughness: 0.8 });
  const casing = material('drive-casing', [0.45, 0.28, 0.08], { metallic: 0.3 });

  const socket = (name: string, role: string, mate: string, kind: string, where: At = {}): Socket => ({
    socket_id: id(),
    name,
    role,
    interface_type: kind,
    mates_with: [mate],
    transform: pose(where),
    position_tolerance_mm: 1,
    angle_tolerance_rad: Math.PI / 180,
  });
  const part = (
    slug: string,
    family: string,
    box: [Vec3, Vec3] | null,
    materialId: string,
    sockets: Socket[] = [],
    known: { mass?: number; noBounds?: string } = {},
  ) => {
    const reasons: Record<string, string> = {};
    if (!box) reasons.bounds = known.noBounds!;
    if (!known.mass) reasons.mass_kg = 'Synthetic part, never weighed or calculated';
    const args: PartDefinition = {
      part_id: id(),
      revision: 1,
      slug,
      family,
      generator: 'manual',
      generator_version: '1',
      geometry_kind: 'cad',
      bounds: box && { minimum_mm: box[0], maximum_mm: box[1] },
      mass_kg: known.mass ?? null,
      unknown_reasons: reasons,
      material_slots: [{ name: 'body', material_id: materialId }],
      sockets,
      provenance: 'Synthetic studio sample. Sizes are test values, not a vehicle design.',
    };
    edits.push({ operation: 'define_part', args });
    return args;
  };
  const attach = (slug: string, of: PartDefinition, parent: PartInstance | null, where: At = {}) => {
    const args: PartInstance = {
      instance_id: id(),
      slug,
      part_id: of.part_id,
      part_revision: 1,
      parent_id: parent?.instance_id ?? null,
      transform: pose(where),
    };
    edits.push({ operation: 'attach_component', args });
    return args;
  };
  const mate = (a: PartInstance, from: Socket, b: PartInstance, to: Socket) =>
    edits.push({
      operation: 'connect_sockets',
      args: {
        mate_id: id(),
        a: { instance_id: a.instance_id, socket_id: from.socket_id },
        b: { instance_id: b.instance_id, socket_id: to.socket_id },
      },
    });
  const joint = (
    child: PartInstance,
    slug: string,
    axis: Vec3,
    range: [number, number],
    channel: string,
  ) => {
    const args: Joint = {
      joint_id: id(),
      slug,
      kind: 'revolute',
      child_instance_id: child.instance_id,
      origin_mm: child.transform.translation_mm,
      axis,
      minimum: range[0],
      maximum: range[1],
      rest: 0,
      drive_channel: channel,
    };
    edits.push({ operation: 'define_joint', args });
  };

  const corners = [
    { slug: 'fl', at: [1300, 420, 20] as Vec3, q: NONE, front: true },
    { slug: 'fr', at: [1300, -420, 20] as Vec3, q: HALF_TURN, front: true },
    { slug: 'rl', at: [-1300, 420, 20] as Vec3, q: NONE, front: false },
    { slug: 'rr', at: [-1300, -420, 20] as Vec3, q: HALF_TURN, front: false },
  ];
  const cornerMounts = corners.map((c) => socket(`corner-${c.slug}`, 'corner', 'arm', 'pivot-40', c));
  const trayMount = socket('tray-mount', 'carrier', 'tray', 'tray-rail', { at: [0, 0, 40] });
  const driveMount = socket('drive-mount', 'carrier', 'drive', 'drive-3pt', { at: [-1300, 0, 40] });
  const tubMount = socket('tub-mount', 'carrier', 'tub', 'body-6pt', { at: [0, 0, 180] });
  const frame = attach(
    'frame',
    part('frame', 'structure', [[-1880, -420, -40], [1880, 420, 40]], alloy, [
      ...cornerMounts,
      trayMount,
      driveMount,
      tubMount,
    ]),
    null,
    { at: [0, 0, 300] },
  );

  const armIn = socket('arm-inner', 'arm', 'corner', 'pivot-40');
  const armOut = socket('arm-outer', 'arm-end', 'upright', 'ball-22', { at: [0, 260, 0] });
  const arm = part('control-arm', 'suspension', [[-45, 0, -22], [45, 260, 22]], alloy, [armIn, armOut]);
  const uprightIn = socket('upright-inner', 'upright', 'arm-end', 'ball-22');
  const hubFace = socket('hub-face', 'hub', 'wheel', 'hub-5x112', { at: [0, 50, 0] });
  const upright = part('upright', 'suspension', [[-50, 0, -130], [50, 50, 130]], alloy, [
    uprightIn,
    hubFace,
  ]);
  const wheelFace = socket('wheel-face', 'wheel', 'hub', 'hub-5x112');
  const wheel = part('wheel', 'wheel', [[-320, -30, -320], [320, 185, 320]], rubber, [wheelFace]);
  corners.forEach((corner, i) => {
    const a = attach(`arm-${corner.slug}`, arm, frame, corner);
    const u = attach(`upright-${corner.slug}`, upright, a, { at: [0, 260, 0] });
    const off = corner.slug === 'rr' ? SAMPLE_MISFIT_MM : 0;
    const w = attach(`wheel-${corner.slug}`, wheel, u, { at: [0, 50 + off, 0] });
    joint(a, `arm-${corner.slug}-travel`, [1, 0, 0], [-0.2, 0.2], `suspension-${corner.slug}`);
    if (corner.front) joint(u, `steer-${corner.slug}`, [0, 0, 1], [-0.6, 0.6], 'steering');
    joint(w, `spin-${corner.slug}`, [0, 1, 0], [-Math.PI, Math.PI], `wheel-${corner.slug}`);
    mate(frame, cornerMounts[i], a, armIn);
    mate(a, armOut, u, uprightIn);
    mate(u, hubFace, w, wheelFace);
  });

  const trayFoot = socket('tray-foot', 'tray', 'carrier', 'tray-rail');
  const tray = attach(
    'battery-tray',
    part('battery-tray', 'energy', [[-820, -400, 0], [820, 400, 130]], casing, [trayFoot], { mass: 310 }),
    frame,
    { at: [0, 0, 40] },
  );
  mate(frame, trayMount, tray, trayFoot);
  const driveFoot = socket('drive-foot', 'drive', 'carrier', 'drive-3pt');
  const coolant = socket('coolant-inlet', 'coolant-port', 'coolant-hose', 'hose-19', { at: [210, 0, 210] });
  const drive = attach(
    'drive-unit',
    part('drive-unit', 'powertrain', [[-210, -250, 0], [210, 250, 300]], casing, [driveFoot, coolant]),
    frame,
    { at: [-1300, 0, 40] },
  );
  mate(frame, driveMount, drive, driveFoot);
  attach(
    'wiring-harness',
    part('wiring-harness', 'electrical', null, rubber, [], { noBounds: 'Routing has not been designed' }),
    frame,
    { at: [0, 300, 90] },
  );

  const seatSpots: Vec3[] = [[80, 360, 50], [80, -360, 50]];
  const seatMounts = seatSpots.map((at, i) =>
    socket(`seat-mount-${i ? 'r' : 'l'}`, 'seat-rail', 'seat', 'rail-4pt', { at }),
  );
  const hinges = ([[960, 760, 20], [960, -760, 20]] as Vec3[]).map((at, i) =>
    socket(`hinge-${i ? 'r' : 'l'}`, 'hinge-pillar', 'door', 'hinge-pair', { at }),
  );
  const tubFoot = socket('tub-foot', 'tub', 'carrier', 'body-6pt');
  const tub = attach(
    'cabin-tub',
    part('cabin-tub', 'structure', [[-1050, -740, 0], [1000, 740, 50]], alloy, [
      tubFoot,
      ...seatMounts,
      ...hinges,
    ]),
    frame,
    { at: [0, 0, 180] },
  );
  mate(frame, tubMount, tub, tubFoot);

  const seatFoot = socket('seat-foot', 'seat', 'seat-rail', 'rail-4pt');
  const seat = part('front-seat', 'interior', [[-260, -240, 0], [260, 240, 560]], trim, [seatFoot]);
  seatSpots.forEach((at, i) => {
    const item = attach(`seat-front-${i ? 'r' : 'l'}`, seat, tub, { at });
    mate(tub, seatMounts[i], item, seatFoot);
  });
  attach('seat-rear', part('rear-bench', 'interior', [[-260, -620, 0], [260, 620, 520]], trim), tub, {
    at: [-720, 0, 50],
  });
  const column = socket('column-mount', 'column-carrier', 'column', 'column-4pt', { at: [-150, 360, 0] });
  attach('dashboard', part('dashboard', 'interior', [[-150, -660, -110], [150, 660, 110]], rubber, [column]), tub, {
    at: [800, 0, 430],
  });

  (['l', 'r'] as const).forEach((side, i) => {
    const sign = i ? -1 : 1;
    const skin: [Vec3, Vec3] = i
      ? [[-1230, -50, 0], [0, 0, 470]]
      : [[-1230, 0, 0], [0, 50, 470]];
    const doorFoot = socket('door-hinge', 'door', 'hinge-pillar', 'hinge-pair');
    const door = attach(`door-${side}`, part(`door-${side}`, 'closure', skin, paint, [doorFoot]), tub, {
      at: [960, sign * 760, 20],
    });
    joint(door, `door-${side}-hinge`, [0, 0, 1], i ? [0, 1.2] : [-1.2, 0], `door-${side}`);
    mate(tub, hinges[i], door, doorFoot);
  });
  const fender = part('fender', 'body', [[0, -20, 0], [930, 20, 260]], paint);
  const quarter = part('quarter-panel', 'body', [[-1600, -20, 0], [0, 20, 260]], paint);
  for (const [side, y] of [['l', 790], ['r', -790]] as const) {
    attach(`fender-${side}`, fender, tub, { at: [980, y, 230] });
    attach(`quarter-${side}`, quarter, tub, { at: [-290, y, 230] });
  }
  const hood = attach('hood', part('hood', 'closure', [[0, -740, -14], [920, 740, 14]], paint), tub, {
    at: [990, 0, 505],
  });
  joint(hood, 'hood-hinge', [0, 1, 0], [-1, 0], 'hood');
  const deck = attach('decklid', part('decklid', 'closure', [[-600, -740, -14], [0, 740, 14]], paint), tub, {
    at: [-1290, 0, 505],
  });
  joint(deck, 'decklid-hinge', [0, 1, 0], [0, 1], 'decklid');
  attach('roof', part('roof', 'body', [[-660, -600, -14], [660, 600, 14]], paint), tub, {
    at: [-40, 0, 930],
  });
  const screen = (rise: number): [Vec3, Vec3] => [[-8, -620, 0], [8, 620, rise]];
  attach('windscreen', part('windscreen', 'glazing', screen(545), glass), tub, {
    at: [980, 0, 520],
    q: pitch(-Math.atan2(360, 410)),
  });
  attach('rear-screen', part('rear-screen', 'glazing', screen(710), glass), tub, {
    at: [-1280, 0, 520],
    q: pitch(Math.atan2(580, 410)),
  });
  const bumper = part('bumper', 'body', [[-70, -800, 0], [70, 800, 400]], paint);
  attach('bumper-front', bumper, frame, { at: [1960, 0, -60] });
  attach('bumper-rear', bumper, frame, { at: [-1960, 0, -60] });
  return edits;
}
