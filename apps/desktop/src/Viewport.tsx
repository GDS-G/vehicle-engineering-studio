import { useEffect, useRef, useState, type KeyboardEvent, type RefObject } from 'react';
import { StudioScene, type SceneState } from './scene';

type Props = {
  state: SceneState;
  sceneRef: RefObject<StudioScene | null>;
  onPick: StudioScene['onPick'];
  onMark: StudioScene['onMark'];
  onOutline: StudioScene['onOutline'];
  /** Keys the outline takes before the camera does. Returns whether it used the key. */
  onKey: (event: KeyboardEvent) => boolean;
  onView: StudioScene['onView'];
  /** The exported shapes in the state could not be drawn. */
  onBroken: () => void;
  nameOf: (id: string) => string;
};

export function Viewport({ state, sceneRef, onPick, onMark, onOutline, onKey, onView, onBroken, nameOf }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    try {
      const scene = new StudioScene(canvas.current!);
      scene.onHover = setHovered;
      scene.onView = onView;
      sceneRef.current = scene;
      return () => {
        scene.dispose();
        sceneRef.current = null;
      };
    } catch {
      setFailed(true);
    }
  }, [sceneRef, onView]);
  useEffect(() => {
    try {
      sceneRef.current?.update(state);
    } catch (error) {
      // An error in an effect would blank the whole window.
      if (!state.shapes) throw error;
      onBroken();
    }
  }, [state, sceneRef, onBroken]);
  useEffect(() => {
    if (sceneRef.current) Object.assign(sceneRef.current, { onPick, onMark, onOutline });
  }, [onPick, onMark, onOutline, sceneRef]);

  function onKeyDown(event: KeyboardEvent) {
    if (onKey(event)) return event.preventDefault();
    const scene = sceneRef.current;
    if (!scene || event.ctrlKey || event.metaKey || event.altKey) return;
    const step = 0.12;
    if (event.key === 'ArrowLeft') scene.orbit(-step, 0);
    else if (event.key === 'ArrowRight') scene.orbit(step, 0);
    else if (event.key === 'ArrowUp') scene.orbit(0, -step);
    else if (event.key === 'ArrowDown') scene.orbit(0, step);
    else if (event.key === '+' || event.key === '=') scene.zoom(1.2);
    else if (event.key === '-') scene.zoom(1 / 1.2);
    else return;
    event.preventDefault();
  }

  return (
    <div className="canvas-box">
      {/* A disposed WebGL context cannot be reused, so React must not share this canvas. */}
      <canvas
        ref={canvas}
        tabIndex={0}
        role="application"
        aria-label="3D viewport. Arrow keys orbit, or pan while a drawing is shown. Plus and minus zoom. Select parts in the assembly tree."
        onKeyDown={onKeyDown}
      />
      {failed && <p className="viewport-error">This computer could not start WebGL, so the 3D view is off.</p>}
      {hovered && <span className="hover">{nameOf(hovered)}</span>}
    </div>
  );
}
