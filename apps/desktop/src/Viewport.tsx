import { useEffect, useRef, useState, type KeyboardEvent, type RefObject } from 'react';
import { StudioScene, type SceneState } from './scene';

type Props = {
  state: SceneState;
  sceneRef: RefObject<StudioScene | null>;
  onPick: StudioScene['onPick'];
  nameOf: (id: string) => string;
};

export function Viewport({ state, sceneRef, onPick, nameOf }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    try {
      const scene = new StudioScene(canvas.current!);
      scene.onHover = setHovered;
      sceneRef.current = scene;
      return () => {
        scene.dispose();
        sceneRef.current = null;
      };
    } catch {
      setFailed(true);
    }
  }, [sceneRef]);
  useEffect(() => sceneRef.current?.update(state), [state, sceneRef]);
  useEffect(() => {
    if (sceneRef.current) sceneRef.current.onPick = onPick;
  }, [onPick, sceneRef]);

  function onKeyDown(event: KeyboardEvent) {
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
        aria-label="3D viewport. Arrow keys orbit, plus and minus zoom. Select parts in the assembly tree."
        onKeyDown={onKeyDown}
      />
      {failed && <p className="viewport-error">This computer could not start WebGL, so the 3D view is off.</p>}
      {hovered && <span className="hover">{nameOf(hovered)}</span>}
    </div>
  );
}
