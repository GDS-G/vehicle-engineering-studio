// Three.js viewport. Z is up and one unit is one millimetre, exactly as authored.
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { LineMaterial } from 'three/examples/jsm/lines/LineMaterial.js';
import { LineSegments2 } from 'three/examples/jsm/lines/LineSegments2.js';
import { LineSegmentsGeometry } from 'three/examples/jsm/lines/LineSegmentsGeometry.js';
import type { AssemblyData, Instance } from './api';
import { PLANES, raise, toPlane, type Drawing, type FixedView, type Frame, type Point } from './drawing';
import { SHARP, shapeOf, type Shape, type Shapes } from './exported';
import { localMatrix, partOf, worldMatrices, type Vec3 } from './model';

export type View = 'iso' | FixedView;
export type Pick = { instanceId: string; point: Vec3; snapped: boolean };
export type SceneState = {
  assembly: AssemblyData;
  /** Exported shapes by instance. Parts without one are drawn as see-through placeholders. */
  shapes?: Shapes;
  selectedId: string | null;
  shown: Set<string>;
  explode: number;
  ortho: boolean;
  /** Unsaved move being previewed. The saved position stays visible as a dashed outline. */
  moved?: { id: string; translation: Vec3 };
  /** The next click picks a point on the model. */
  aiming: boolean;
  points: Pick[];
  /** A picture for the current fixed view. While it is shown, the view cannot rotate. */
  drawing?: { view: FixedView; sheet: Drawing; marking: boolean };
  outline?: TracedLine;
  /** A place to look at, by its lowest and its highest corner. */
  spot?: number[];
};
/** An outline in a fixed view. All points are millimetres right and up in that view. */
export type TracedLine = {
  view: FixedView;
  points: Point[];
  corners: number[];
  /** The line is finished, so a press beside it adds nothing. */
  done: boolean;
  line: Point[];
  /** The other half of the line. It is only shown. */
  mirror: Point[];
  /** Other lines in the same plane. They are only shown. */
  others: Point[][];
  /** Where the line crosses itself, or two points coincide. */
  wrong?: Point;
  /** Places where a point is missing. */
  doubts: Point[];
  selected: number | null;
  /** Presses on the view edit the outline instead of picking parts. */
  editing: boolean;
};
export type OutlineEvent =
  | { type: 'point'; index: number }
  | { type: 'drag'; index: number; at: Point; done: boolean }
  | { type: 'click'; at: Point }
  /** A double click, and how many millimetres away from the line still counts as on it. */
  | { type: 'double'; at: Point; reach: number };

const SELECT = 0x0a5fa8;
const EDGE = 0x3b4246;
const MARK = 0xa3123f;
const TRACE = 0x6b2fb3;
const DOUBT = 0xd99000;
/** As in the pictures beside a concern. */
const SPOT = 0xb36b00;
const WRONG = 0xb3261e;
/** How near a press must be to a point or line of the outline, in screen pixels. */
const REACH = 9;
const GRID = 500;
const BARE = 0xb5babb; // A part without a material.
const DIRECTION: Record<View, Vec3> = {
  iso: [1, 0.85, 0.62],
  front: [1, 0, 0],
  rear: [-1, 0, 0],
  left: [0, 1, 0],
  right: [0, -1, 0],
  // A hair off vertical, so vehicle forward points up the screen.
  top: [-1e-4, 0, 1],
  under: [1e-4, 0, -1],
};

/** real is true for an exported shape, and false for a placeholder. */
type Solid = { mesh: THREE.Mesh; edges: THREE.LineSegments; offset: THREE.Vector3; real: boolean };

export class StudioScene {
  onPick: (pick: Pick | null) => void = () => {};
  /** A click on the picture, in millimetres right and up in the view. */
  onMark: (at: Point) => void = () => {};
  onOutline: (event: OutlineEvent) => void = () => {};
  /** The fixed view the camera looks along, or null after it is rotated or in perspective. */
  onView: (view: FixedView | null) => void = () => {};
  onHover: (instanceId: string | null) => void = () => {};

  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private perspective = new THREE.PerspectiveCamera(32, 1, 20, 100_000);
  private flat = new THREE.OrthographicCamera(-1, 1, 1, -1, -50_000, 50_000);
  private camera: THREE.PerspectiveCamera | THREE.OrthographicCamera = this.perspective;
  private controls: OrbitControls;
  private solids = new Map<string, Solid>();
  private overlay = new THREE.Group();
  private sheet: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshBasicMaterial> | null = null;
  private letters: THREE.Sprite[] = [];
  private pivot = new THREE.Vector3();
  private triad = new THREE.Scene();
  private triadCamera = new THREE.OrthographicCamera(-1.7, 1.7, 1.7, -1.7, -5, 5);
  private raycaster = new THREE.Raycaster();
  private state: SceneState | null = null;
  private frameRequest = 0;
  private pressed: { x: number; y: number } | null = null;
  /** The outline point under the pointer when it was pressed. */
  private held: { index: number; dragged: boolean } | null = null;
  private round = roundTexture();
  private observer: ResizeObserver;
  private abort = new AbortController();
  private size = { width: 1, height: 1 };

  constructor(private canvas: HTMLCanvasElement) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.autoClear = false;
    this.scene.background = new THREE.Color(0xe3e6e6);
    this.perspective.up.set(0, 0, 1);
    this.flat.up.set(0, 0, 1);

    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x9a958c, 2.1));
    const key = new THREE.DirectionalLight(0xffffff, 2.2);
    key.position.set(3000, 2200, 5000);
    this.scene.add(key);

    const grid = new THREE.GridHelper(GRID * 16, 16, 0x8e9797, 0xc3c9c9);
    grid.rotation.x = Math.PI / 2;
    this.scene.add(grid);
    const forward = new THREE.ArrowHelper(
      new THREE.Vector3(1, 0, 0),
      new THREE.Vector3(2300, 0, 0),
      600,
      0xa83232,
      150,
      90,
    );
    this.scene.add(forward, this.overlay);
    this.buildTriad();

    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.zoomToCursor = true;
    this.controls.addEventListener('change', () => {
      this.invalidate();
      this.reportView();
    });
    this.controls.target.set(0, 0, 500);
    this.camera.position.set(0, 0, 9500);
    this.look('iso');

    const { signal } = this.abort;
    canvas.addEventListener(
      'pointerdown',
      (e) => {
        this.pressed = { x: e.clientX, y: e.clientY };
        const index = e.button === 0 ? this.outlinePoint(e) : null;
        if (index === null) return;
        // This listener runs before the camera's own, so dragging a point does not move the view.
        this.controls.enabled = false;
        this.held = { index, dragged: false };
        canvas.setPointerCapture(e.pointerId);
      },
      { signal, capture: true },
    );
    canvas.addEventListener(
      'pointerup',
      (e) => {
        const start = this.pressed;
        this.pressed = null;
        const held = this.release();
        if (held) return this.drop(held, e);
        if (e.button !== 0 || !start) return;
        // A drag orbits the camera, so only a still press picks.
        if (Math.hypot(e.clientX - start.x, e.clientY - start.y) >= 4) return;
        const { drawing, outline } = this.state ?? {};
        if (outline?.editing) this.onOutline({ type: 'click', at: this.onPlane(e, outline.view) });
        else if (drawing?.marking) this.onMark(this.onPlane(e, drawing.view));
        else this.onPick(this.pick(e));
      },
      { signal },
    );
    canvas.addEventListener(
      'pointermove',
      (e) => {
        const { held, pressed } = this;
        const outline = this.state?.outline;
        if (held && pressed && outline) {
          held.dragged ||= Math.hypot(e.clientX - pressed.x, e.clientY - pressed.y) >= 4;
          if (held.dragged) this.drop(held, e, false);
        } else if (outline?.editing) {
          if (!e.buttons) this.canvas.style.cursor = this.outlinePoint(e) === null ? this.cursor() : 'move';
        } else if (!e.buttons) this.onHover(this.hit(e)?.id ?? null);
      },
      { signal },
    );
    canvas.addEventListener('pointercancel', () => this.release(), { signal });
    canvas.addEventListener(
      'dblclick',
      (e) => {
        const outline = this.state?.outline;
        if (!outline?.editing || this.outlinePoint(e) !== null) return;
        this.onOutline({ type: 'double', at: this.onPlane(e, outline.view), reach: REACH * this.perPixel() });
      },
      { signal },
    );
    canvas.addEventListener('pointerleave', () => this.onHover(null), { signal });
    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(canvas.parentElement!);
    this.resize();
  }

  dispose() {
    this.abort.abort();
    this.observer.disconnect();
    this.controls.dispose();
    cancelAnimationFrame(this.frameRequest);
    this.clear();
    this.removeSheet();
    this.renderer.dispose();
  }

  private release() {
    const held = this.held;
    this.held = null;
    this.controls.enabled = true;
    return held;
  }

  /** A pressed outline point was moved, or only clicked. */
  private drop({ index, dragged }: { index: number; dragged: boolean }, e: MouseEvent, done = true) {
    const outline = this.state?.outline;
    if (!outline?.editing || index >= outline.points.length) return;
    if (dragged) this.onOutline({ type: 'drag', index, at: this.onPlane(e, outline.view), done });
    else this.onOutline({ type: 'point', index });
  }

  /** The outline point under the pointer, while the outline is being edited. */
  private outlinePoint(e: MouseEvent): number | null {
    const outline = this.state?.outline;
    if (!outline?.editing) return null;
    const at = this.onPlane(e, outline.view);
    const gaps = outline.points.map((p) => Math.hypot(p[0] - at[0], p[1] - at[1]));
    const nearest = gaps.indexOf(Math.min(...gaps));
    return nearest >= 0 && gaps[nearest] <= REACH * this.perPixel() ? nearest : null;
  }

  private cursor() {
    const { aiming, drawing, outline } = this.state!;
    return aiming || drawing?.marking || (outline?.editing && !outline.done) ? 'crosshair' : 'default';
  }

  invalidate = () => {
    if (!this.frameRequest) this.frameRequest = requestAnimationFrame(() => this.render());
  };

  update(next: SceneState) {
    const last = this.state;
    this.state = next;
    // Points were added or removed while one was held, so its number may belong to another point now.
    if (this.held && last?.outline?.points.length !== next.outline?.points.length) {
      this.release();
      this.pressed = null;
    }
    if (last?.assembly !== next.assembly || last?.shapes !== next.shapes) this.build(next);
    if (last?.ortho !== next.ortho) this.setProjection(next.ortho);
    this.place();
    if (last && last.explode !== next.explode) this.follow(1 + last.explode, 1 + next.explode);
    this.hang();
    this.decorate();
    if (!this.held) this.canvas.style.cursor = this.cursor();
    if (next.outline?.editing && !last?.outline?.editing) this.onHover(null);
    this.invalidate();
  }

  look(view: View) {
    const distance = this.camera.position.distanceTo(this.controls.target) || 9000;
    this.camera.position
      .set(...DIRECTION[view])
      .normalize()
      .multiplyScalar(distance)
      .add(this.controls.target);
    this.controls.update();
    this.reportView();
    this.invalidate();
  }

  private reportView() {
    const along = this.camera.position.clone().sub(this.controls.target).normalize();
    const found = (Object.keys(PLANES) as FixedView[]).find(
      (view) => along.dot(new THREE.Vector3(...DIRECTION[view]).normalize()) > 1 - 1e-9,
    );
    this.onView((this.camera === this.flat && found) || null);
  }

  /** What the visible parts cover in a fixed view, in millimetres right and up. */
  extent(view: FixedView): { low: Point; high: Point } | null {
    const box = new THREE.Box3();
    for (const { mesh } of this.solids.values()) if (mesh.visible) box.expandByObject(mesh);
    if (box.isEmpty()) return null;
    const { right, up } = PLANES[view];
    const ends = [right, up].map((axis) => {
      const d = new THREE.Vector3(...axis);
      return [box.min.dot(d), box.max.dot(d)].sort((a, b) => a - b);
    });
    return { low: [ends[0][0], ends[1][0]], high: [ends[0][1], ends[1][1]] };
  }

  /** Frame the given instances, or everything visible. */
  fit(ids?: Iterable<string>) {
    const box = new THREE.Box3();
    for (const id of ids ?? this.solids.keys()) {
      const solid = this.solids.get(id);
      if (solid?.mesh.visible) box.expandByObject(solid.mesh);
    }
    const drawing = this.state?.drawing;
    if (!ids && drawing) {
      const { view, sheet } = drawing;
      for (const corner of [[0, 0], [sheet.width, 0], [0, sheet.height], [sheet.width, sheet.height]]) {
        box.expandByPoint(new THREE.Vector3(...raise(view, toPlane(sheet, corner as Point))));
      }
    }
    if (!box.isEmpty()) this.frame(box);
  }

  /** Frame a place, given by two corners. */
  show(corners: number[]) {
    this.frame(new THREE.Box3().setFromArray(corners).expandByScalar(150));
  }

  private frame(box: THREE.Box3) {
    const center = box.getCenter(new THREE.Vector3());
    const half = box.getSize(new THREE.Vector3()).multiplyScalar(0.5);
    const direction = this.camera.position.clone().sub(this.controls.target).normalize();
    const aspect = this.size.width / this.size.height;
    const slope = Math.tan(THREE.MathUtils.degToRad(this.perspective.fov / 2));
    const turn = this.camera.quaternion.clone().invert();
    let height = 60; // Half of what the view must show, so that a tiny part is not blown up.
    let distance = height / slope;
    for (const x of [-1, 1])
      for (const y of [-1, 1])
        for (const z of [-1, 1]) {
          const corner = new THREE.Vector3(x, y, z).multiply(half).applyQuaternion(turn);
          const reach = Math.max(Math.abs(corner.y), Math.abs(corner.x) / aspect) * 1.12;
          height = Math.max(height, reach);
          distance = Math.max(distance, reach / slope + corner.z);
        }
    this.controls.target.copy(center);
    this.camera.position.copy(center).addScaledVector(direction, distance);
    if (this.camera === this.flat) this.setFlatHeight(height * 2);
    this.controls.update();
    this.invalidate();
  }

  /** Arrow keys. Moves sideways instead while a drawing fixes the view. */
  orbit(yaw: number, pitch: number) {
    const drawing = this.state?.drawing;
    if (drawing) {
      const { right, up } = PLANES[drawing.view];
      const step = this.perPixel() * 400;
      const by = new THREE.Vector3(...right)
        .multiplyScalar(yaw * step)
        .addScaledVector(new THREE.Vector3(...up), -pitch * step);
      this.camera.position.add(by);
      this.controls.target.add(by);
      this.controls.update();
      return this.invalidate();
    }
    const s = new THREE.Spherical();
    // Spherical is Y-up, so swap axes on the way in and out.
    const v = this.camera.position.clone().sub(this.controls.target);
    s.setFromVector3(new THREE.Vector3(v.y, v.z, v.x));
    s.theta += yaw;
    s.phi = THREE.MathUtils.clamp(s.phi + pitch, 1e-4, Math.PI - 1e-4);
    const w = new THREE.Vector3().setFromSpherical(s);
    this.camera.position.set(w.z, w.x, w.y).add(this.controls.target);
    this.controls.update();
    this.invalidate();
  }

  zoom(factor: number) {
    if (this.camera === this.flat) {
      this.flat.zoom *= factor;
      this.flat.updateProjectionMatrix();
    } else {
      const offset = this.camera.position.clone().sub(this.controls.target).divideScalar(factor);
      this.camera.position.copy(this.controls.target).add(offset);
    }
    this.controls.update();
    this.invalidate();
  }

  private buildTriad() {
    const axes: [Vec3, number, string][] = [
      [[1, 0, 0], 0xa83232, 'X'],
      [[0, 1, 0], 0x2d7a3a, 'Y'],
      [[0, 0, 1], 0x2a55a5, 'Z'],
    ];
    for (const [direction, color, name] of axes) {
      const d = new THREE.Vector3(...direction);
      this.triad.add(new THREE.ArrowHelper(d, new THREE.Vector3(), 1, color, 0.28, 0.16));
      const sprite = this.letter(name, color);
      sprite.position.copy(d).multiplyScalar(1.32);
      sprite.scale.setScalar(0.55);
      this.triad.add(sprite);
    }
    this.triadCamera.up.set(0, 0, 1);
  }

  private letter(name: string, color: number) {
    const label = document.createElement('canvas');
    label.width = label.height = 64;
    const ink = label.getContext('2d')!;
    ink.font = '600 46px system-ui, sans-serif';
    ink.textAlign = 'center';
    ink.textBaseline = 'middle';
    ink.fillStyle = `#${color.toString(16).padStart(6, '0')}`;
    ink.fillText(name, 32, 34);
    const map = new THREE.CanvasTexture(label);
    map.colorSpace = THREE.SRGBColorSpace;
    return new THREE.Sprite(new THREE.SpriteMaterial({ map }));
  }

  private removeSheet() {
    if (!this.sheet) return;
    this.scene.remove(this.sheet);
    this.free(this.sheet);
    this.sheet = null;
  }

  /** Show the picture far behind the model, or on top of it, and stop the view from rotating. */
  private hang() {
    const drawing = this.state!.drawing;
    this.controls.enableRotate = !drawing;
    this.controls.mouseButtons.LEFT = drawing ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE;
    this.controls.touches.ONE = drawing ? THREE.TOUCH.PAN : THREE.TOUCH.ROTATE;
    if (!drawing) return this.removeSheet();
    const { view, sheet: d } = drawing;
    if (this.sheet?.userData.image !== d.image) {
      this.removeSheet();
      const map = new THREE.CanvasTexture(d.image);
      map.colorSpace = THREE.SRGBColorSpace;
      const material = new THREE.MeshBasicMaterial({ map, transparent: true, depthWrite: false });
      this.sheet = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), material);
      this.sheet.matrixAutoUpdate = false;
      this.sheet.userData.image = d.image;
      this.scene.add(this.sheet);
    }
    const mesh = this.sheet!;
    mesh.material.opacity = d.opacity;
    mesh.material.depthTest = !d.over;
    mesh.renderOrder = d.over ? 4 : -1;
    // Pushed back along the line of sight itself, so distance does not shift it on screen.
    const back = new THREE.Vector3(...DIRECTION[view]).normalize().multiplyScalar(-20_000);
    const corner = (x: number, y: number) => new THREE.Vector3(...raise(view, toPlane(d, [x, y])));
    const middle = corner(d.width / 2, d.height / 2);
    const x = corner(d.width, d.height / 2).sub(middle).multiplyScalar(2);
    const y = corner(d.width / 2, 0).sub(middle).multiplyScalar(2);
    mesh.matrix.makeBasis(x, y, x.clone().cross(y).normalize()).setPosition(middle.add(back));
    mesh.matrixWorldNeedsUpdate = true;
  }

  /** Millimetres per screen pixel in an orthographic view. */
  private perPixel() {
    return (this.flat.top - this.flat.bottom) / this.flat.zoom / this.size.height;
  }

  private free(root: THREE.Object3D) {
    root.traverse((node) => {
      const item = node as THREE.Mesh;
      item.geometry?.dispose();
      for (const m of [item.material].flat()) {
        (m as THREE.MeshBasicMaterial | undefined)?.map?.dispose();
        m?.dispose();
      }
    });
  }

  private clear() {
    for (const { mesh } of this.solids.values()) {
      this.scene.remove(mesh);
      this.free(mesh);
    }
    this.solids.clear();
    this.free(this.overlay);
    this.overlay.clear();
  }

  private build(state: SceneState) {
    const first = this.solids.size === 0;
    this.clear();
    for (const item of state.assembly.instances) {
      const shape = shapeOf(state.shapes, item);
      const mesh = shape ? this.exported(shape) : this.placeholder(state, item);
      mesh.matrixAutoUpdate = false;
      mesh.userData.id = item.instance_id;
      const edges = new THREE.LineSegments(
        shape?.edges ?? new THREE.EdgesGeometry(mesh.geometry, SHARP),
        new THREE.LineBasicMaterial({ color: EDGE }),
      );
      mesh.add(edges);
      this.scene.add(mesh);
      this.solids.set(item.instance_id, { mesh, edges, offset: new THREE.Vector3(), real: !!shape });
    }
    if (first && state.assembly.instances.length) queueMicrotask(() => this.fit());
  }

  private paint(color: THREE.ColorRepresentation, seeThrough: boolean, side: THREE.Side = THREE.FrontSide) {
    return new THREE.MeshLambertMaterial({
      color,
      side,
      transparent: seeThrough,
      opacity: seeThrough ? 0.38 : 1,
      depthWrite: !seeThrough,
      polygonOffset: true,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
    });
  }

  private exported({ geometry, materials }: Shape) {
    return new THREE.Mesh<THREE.BufferGeometry, THREE.Material | THREE.Material[]>(
      geometry,
      materials.map((m) => this.paint(m.color ?? BARE, m.seeThrough, m.side)),
    );
  }

  /** A box, or a cylinder for wheels, that exactly fills the bounds. */
  private placeholder({ assembly, shapes }: SceneState, item: Instance) {
    const part = partOf(assembly, item);
    let geometry: THREE.BufferGeometry;
    if (part.bounds) {
      const low = new THREE.Vector3(...part.bounds.minimum_mm);
      const high = new THREE.Vector3(...part.bounds.maximum_mm);
      const span = high.clone().sub(low).max(new THREE.Vector3(0.1, 0.1, 0.1));
      const center = low.clone().add(high).multiplyScalar(0.5);
      geometry =
        part.family === 'wheel'
          ? new THREE.CylinderGeometry(0.5, 0.5, 1, 40)
          : new THREE.BoxGeometry(1, 1, 1);
      geometry.scale(span.x, span.y, span.z);
      geometry.translate(center.x, center.y, center.z);
    } else {
      geometry = new THREE.OctahedronGeometry(45);
    }
    const slot = part.material_slots.find((s) => s.material_id !== null);
    const paint = assembly.materials.find((m) => m.material_id === slot?.material_id);
    const seeThrough = (paint?.transmission ?? 0) > 0.3 || !part.bounds || shapes !== undefined;
    const [r, g, b] = paint?.base_color_rgba ?? [];
    const color = paint ? new THREE.Color().setRGB(r!, g!, b!, THREE.LinearSRGBColorSpace) : BARE;
    return new THREE.Mesh(geometry, this.paint(color, seeThrough));
  }

  private place() {
    const { assembly, explode, shown, moved } = this.state!;
    const world = worldMatrices(assembly.instances, moved);
    const all = new THREE.Box3();
    const centers = new Map<string, THREE.Vector3>();
    for (const [id, { mesh }] of this.solids) {
      if (!mesh.geometry.boundingBox) mesh.geometry.computeBoundingBox();
      const box = mesh.geometry.boundingBox!.clone().applyMatrix4(world.get(id)!);
      all.union(box);
      centers.set(id, box.getCenter(new THREE.Vector3()));
    }
    // Spread from the ground upwards, so parts never sink through the grid.
    const middle = all.getCenter(new THREE.Vector3()).setZ(Math.min(all.min.z, 0));
    if (!all.isEmpty()) this.pivot.copy(middle);
    for (const [id, solid] of this.solids) {
      solid.offset.copy(centers.get(id)!).sub(middle).multiplyScalar(explode);
      solid.mesh.matrix.copy(world.get(id)!);
      const at = new THREE.Vector3().setFromMatrixPosition(solid.mesh.matrix).add(solid.offset);
      solid.mesh.matrix.setPosition(at);
      solid.mesh.updateMatrixWorld(true);
      solid.mesh.visible = shown.has(id);
    }
  }

  /** Scale the camera with the exploded view, so the same parts stay in frame both ways. */
  private follow(from: number, to: number) {
    const ratio = to / from;
    for (const point of [this.controls.target, this.camera.position]) {
      point.sub(this.pivot).multiplyScalar(ratio).add(this.pivot);
    }
    if (this.camera === this.flat) {
      this.flat.zoom /= ratio;
      this.flat.updateProjectionMatrix();
    }
    this.controls.update();
  }

  private fat(points: number[], color: number, width: number, dashed = false) {
    const geometry = new LineSegmentsGeometry().setPositions(points);
    const material = new LineMaterial({
      color,
      linewidth: width,
      dashed,
      dashSize: 14,
      gapSize: 10,
      depthTest: false,
      transparent: true,
    });
    const line = new LineSegments2(geometry, material);
    if (dashed) line.computeLineDistances();
    line.renderOrder = 5;
    return line;
  }

  /** Selection outline, sockets, joint axis, saved-position ghost and measurement marks. */
  private decorate() {
    this.free(this.overlay);
    this.overlay.clear();
    this.letters = [];
    const { assembly, selectedId, moved, points, drawing, spot, explode } = this.state!;
    const outline = (solid: Solid, matrix: THREE.Matrix4, color: number, dashed: boolean) => {
      const line = this.fat(
        Array.from(solid.edges.geometry.getAttribute('position').array),
        color,
        dashed ? 1.5 : 2.5,
        dashed,
      );
      // A real shape has too many edges to show the hidden ones as well.
      line.material.depthTest = solid.real;
      line.applyMatrix4(matrix);
      this.overlay.add(line);
    };
    const dot = (at: THREE.Vector3, color: number, size: number) => {
      const mark = new THREE.Points(
        new THREE.BufferGeometry().setFromPoints([at]),
        new THREE.PointsMaterial({ color, size, sizeAttenuation: false, depthTest: false, transparent: true }),
      );
      mark.renderOrder = 6;
      this.overlay.add(mark);
    };

    if (spot && !explode) {
      const box = new THREE.Box3().setFromArray(spot);
      const size = box.getSize(new THREE.Vector3());
      const edges = new THREE.EdgesGeometry(new THREE.BoxGeometry(...size.toArray()));
      const { x, y, z } = box.getCenter(new THREE.Vector3());
      edges.translate(x, y, z);
      this.overlay.add(this.fat(Array.from(edges.getAttribute('position').array), SPOT, 2));
      edges.dispose();
    }
    const ghost = moved && this.solids.get(moved.id);
    if (moved && ghost) {
      const saved = worldMatrices(assembly.instances).get(moved.id)!;
      const at = new THREE.Vector3().setFromMatrixPosition(saved).add(ghost.offset);
      outline(ghost, saved.clone().setPosition(at), EDGE, true);
    }
    const solid = selectedId ? this.solids.get(selectedId) : undefined;
    const item = assembly.instances.find((i) => i.instance_id === selectedId);
    if (solid?.mesh.visible && item) {
      outline(solid, solid.mesh.matrix, SELECT, false);
      for (const socket of partOf(assembly, item).sockets) {
        const at = new THREE.Vector3().setFromMatrixPosition(
          solid.mesh.matrix.clone().multiply(localMatrix(socket.transform)),
        );
        dot(at, 0xffffff, 11);
        dot(at, SELECT, 7);
      }
      const joint = assembly.joints.find((j) => j.child_instance_id === item.instance_id);
      if (joint?.axis && item.parent_id) {
        // Joint data is in the parent frame. Shift by this part's own explode offset.
        const parent = worldMatrices(assembly.instances, moved).get(item.parent_id)!;
        const origin = new THREE.Vector3(...joint.origin_mm).applyMatrix4(parent).add(solid.offset);
        const axis = new THREE.Vector3(...joint.axis).transformDirection(parent).multiplyScalar(420);
        const [a, b] = [origin.clone().sub(axis), origin.clone().add(axis)];
        this.overlay.add(this.fat([...a.toArray(), ...b.toArray()], SELECT, 1.5, true));
      }
    }
    const marks = points.map((p) =>
      new THREE.Vector3(...p.point).add(this.solids.get(p.instanceId)?.offset ?? new THREE.Vector3()),
    );
    if (marks.length === 2) {
      this.overlay.add(this.fat([...marks[0].toArray(), ...marks[1].toArray()], MARK, 2));
    }
    for (const at of marks) dot(at, MARK, 9);
    const marked = this.state!.outline?.editing ? [] : (drawing?.sheet.marks ?? []);
    marked.forEach((pixel, i) => {
      const at = new THREE.Vector3(...raise(drawing!.view, toPlane(drawing!.sheet, pixel)));
      dot(at, 0xffffff, 11);
      dot(at, MARK, 7);
      const letter = this.letter('AB'[i], MARK);
      letter.material.depthTest = false;
      letter.renderOrder = 6;
      letter.position.copy(at);
      letter.center.set(-0.1, -0.1);
      this.letters.push(letter);
      this.overlay.add(letter);
    });
    if (this.state!.outline) this.trace(this.state!.outline);
  }

  /** The traced outline. Corners are square, smooth points are round. */
  private trace({ view, points, corners, line, mirror, others, wrong, doubts, selected }: TracedLine) {
    const place = (p: Point) => new THREE.Vector3(...raise(view, p));
    for (const [flat, width] of [...[...others, mirror].map((each) => [each, 1] as const), [line, 2] as const]) {
      const path = flat.map((p) => raise(view, p));
      if (path.length > 1) this.overlay.add(this.fat(path.slice(1).flatMap((p, i) => [...path[i], ...p]), TRACE, width));
    }
    const dots = (at: Point[], color: number, size: number, square: boolean) => {
      if (!at.length) return;
      const material = new THREE.PointsMaterial({
        color,
        size,
        map: square ? null : this.round,
        sizeAttenuation: false,
        depthTest: false,
        transparent: true,
      });
      const marks = new THREE.Points(new THREE.BufferGeometry().setFromPoints(at.map(place)), material);
      marks.renderOrder = 6;
      this.overlay.add(marks);
    };
    const square = new Set(corners);
    for (const [corner, size] of [[false, 9], [true, 8]] as const) {
      const some = points.filter((_, i) => square.has(i) === corner && i !== selected);
      dots(some, 0xffffff, size + 3, corner);
      dots(some, TRACE, size, corner);
    }
    dots(doubts, DOUBT, 13, false);
    if (wrong) dots([wrong], WRONG, 15, false);
    if (selected !== null && points[selected]) {
      dots([points[selected]], 0xffffff, 17, square.has(selected));
      dots([points[selected]], SELECT, 13, square.has(selected));
    }
  }

  private setProjection(ortho: boolean) {
    const from = this.camera;
    const next = ortho ? this.flat : this.perspective;
    if (from === next) return;
    const target = this.controls.target;
    const slope = 2 * Math.tan(THREE.MathUtils.degToRad(this.perspective.fov / 2));
    next.position.copy(from.position);
    if (next === this.flat) {
      this.setFlatHeight(from.position.distanceTo(target) * slope);
    } else {
      const height = (this.flat.top - this.flat.bottom) / this.flat.zoom;
      const direction = from.position.clone().sub(target).normalize();
      next.position.copy(target).addScaledVector(direction, height / slope);
    }
    this.camera = next;
    this.controls.object = next;
    this.controls.update();
    this.reportView();
  }

  private setFlatHeight(height: number) {
    const half = height / 2;
    const aspect = this.size.width / this.size.height;
    Object.assign(this.flat, { left: -half * aspect, right: half * aspect, top: half, bottom: -half });
    this.flat.zoom = 1;
    this.flat.updateProjectionMatrix();
  }

  private resize() {
    const { clientWidth: width, clientHeight: height } = this.canvas.parentElement!;
    if (!width || !height) return;
    this.size = { width, height };
    this.renderer.setSize(width, height, false);
    this.perspective.aspect = width / height;
    this.perspective.updateProjectionMatrix();
    this.flat.left = (-this.flat.top * width) / height;
    this.flat.right = (this.flat.top * width) / height;
    this.flat.updateProjectionMatrix();
    this.invalidate();
  }

  private aim(event: MouseEvent) {
    const box = this.canvas.getBoundingClientRect();
    const pointer = new THREE.Vector2(
      ((event.clientX - box.left) / box.width) * 2 - 1,
      1 - ((event.clientY - box.top) / box.height) * 2,
    );
    this.raycaster.setFromCamera(pointer, this.camera);
    return pointer;
  }

  private onPlane(event: MouseEvent, view: FixedView): Point {
    this.aim(event);
    const [right, up] = [PLANES[view].right, PLANES[view].up].map((v) => new THREE.Vector3(...v));
    const at = new THREE.Vector3();
    this.raycaster.ray.intersectPlane(new THREE.Plane(right.clone().cross(up)), at);
    return [at.dot(right), at.dot(up)];
  }

  private hit(event: PointerEvent) {
    const pointer = this.aim(event);
    const meshes = [...this.solids.values()].map((s) => s.mesh).filter((m) => m.visible);
    const found = this.raycaster.intersectObjects(meshes, false)[0];
    return found && { id: found.object.userData.id as string, point: found.point, pointer };
  }

  private pick(event: PointerEvent): Pick | null {
    const found = this.hit(event);
    if (!found) return null;
    const { mesh, edges, offset } = this.solids.get(found.id)!;
    let point = found.point;
    let nearest = 12;
    // Snap to a corner of the placeholder within 12 pixels.
    const corners = edges.geometry.getAttribute('position');
    for (let i = 0; i < corners.count; i++) {
      const corner = new THREE.Vector3().fromBufferAttribute(corners, i).applyMatrix4(mesh.matrix);
      const screen = corner.clone().project(this.camera);
      const gap = Math.hypot(
        ((screen.x - found.pointer.x) * this.size.width) / 2,
        ((screen.y - found.pointer.y) * this.size.height) / 2,
      );
      if (gap < nearest) {
        nearest = gap;
        point = corner;
      }
    }
    // Remove the explode offset, so distances are always those of the assembled vehicle.
    const assembled = point.clone().sub(offset).toArray() as Vec3;
    return { instanceId: found.id, point: assembled, snapped: nearest < 12 };
  }

  /** Draw a part of a fixed view into another canvas: all parts as assembled, and nothing else. */
  picture(view: FixedView, { low, high }: Frame, into: HTMLCanvasElement) {
    const [wide, tall] = [high[0] - low[0], high[1] - low[1]];
    const camera = new THREE.OrthographicCamera(-wide / 2, wide / 2, tall / 2, -tall / 2, -50_000, 50_000);
    camera.up.set(0, 0, 1);
    camera.position.set(...raise(view, [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2]));
    camera.lookAt(camera.position.clone().sub(new THREE.Vector3(...DIRECTION[view])));
    const parts = new Set<THREE.Object3D>([...this.solids.values()].map(({ mesh }) => mesh));
    const others = this.scene.children.filter((o) => o.visible && !parts.has(o) && !(o as THREE.Light).isLight);
    for (const other of others) other.visible = false;
    for (const { mesh, offset } of this.solids.values()) {
      const at = new THREE.Vector3().setFromMatrixPosition(mesh.matrix).sub(offset);
      mesh.matrix.setPosition(at);
      mesh.updateMatrixWorld(true);
      mesh.visible = true;
    }
    // The window's own canvas is borrowed and drawn again before the browser can show it.
    try {
      this.renderer.setSize(into.width, into.height, false);
      this.renderer.clear();
      this.renderer.render(this.scene, camera);
      into.getContext('2d')!.drawImage(this.canvas, 0, 0, into.width, into.height);
    } finally {
      for (const other of others) other.visible = true;
      this.place();
      this.renderer.setSize(this.size.width, this.size.height, false);
      this.render();
    }
  }

  private render() {
    this.frameRequest = 0;
    const { width, height } = this.size;
    this.renderer.setViewport(0, 0, width, height);
    this.renderer.clear();
    // Fitting a large drawing moves the camera far away, so its reach grows with the distance.
    const reach = this.camera.position.distanceTo(this.controls.target) + 50_000;
    if (this.camera === this.flat) this.camera.near = -reach;
    this.camera.far = Math.max(reach, 100_000);
    this.camera.updateProjectionMatrix();
    for (const letter of this.letters) letter.scale.setScalar(this.perPixel() * 26);
    this.renderer.render(this.scene, this.camera);
    this.triadCamera.position.copy(this.camera.position).sub(this.controls.target).normalize();
    this.triadCamera.lookAt(0, 0, 0);
    this.renderer.setViewport(10, 10, 92, 92);
    this.renderer.clearDepth();
    this.renderer.render(this.triad, this.triadCamera);
  }
}

function roundTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 32;
  const ink = canvas.getContext('2d')!;
  ink.fillStyle = '#fff';
  ink.arc(16, 16, 15, 0, 2 * Math.PI);
  ink.fill();
  return new THREE.CanvasTexture(canvas);
}
