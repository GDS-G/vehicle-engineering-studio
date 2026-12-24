// Which drawings the project keeps, and where they lie in the views.
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type ApiError } from './api';
import type { DrawingList, PlaceDrawing, PlacedDrawing, Drawing as KeptDrawing } from './contracts.gen';
import type { Drawing, FixedView } from './drawing';

type Place = Omit<PlaceDrawing, 'expected_version'>;

/** Where a drawing lies, as the project stores it. A tilt that another tool saved for the same picture stays. */
export function placeOf(d: Drawing, was?: PlacedDrawing): Place {
  const same = was?.sha256 === d.sha256 ? was : undefined;
  return {
    sha256: d.sha256,
    mm_per_pixel: d.scaled ? d.scale : null,
    position_mm: d.placed ? d.at : null,
    quarter_turns: d.turns,
    size_px: [d.width, d.height],
    tilt_degrees: same?.tilt_degrees ?? null,
    tilt_error_degrees: same?.tilt_error_degrees ?? null,
  };
}
export const samePlace = (a: Place, b: Place) =>
  a.sha256 === b.sha256 &&
  (a.mm_per_pixel ?? null) === (b.mm_per_pixel ?? null) &&
  (a.quarter_turns ?? 0) === (b.quarter_turns ?? 0) &&
  [0, 1].every((i) => (a.position_mm?.[i] ?? null) === (b.position_mm?.[i] ?? null));
/** The drawing where the project has it. What the project does not know stays a first guess. */
export const laid = (d: Drawing, place: PlacedDrawing): Drawing => ({
  ...d,
  turns: place.quarter_turns ?? 0,
  scale: place.mm_per_pixel ?? d.scale,
  scaled: place.mm_per_pixel != null,
  at: place.position_mm ?? d.at,
  placed: place.position_mm != null,
});

/** busy: on its way. failed: with a sentence that says why. changed: another window put something else into the view. */
export type KeepState = { step: 'busy' | 'changed' } | { step: 'failed'; why: string; /** Another try cannot help. */ final?: boolean };
type Views<T> = Partial<Record<FixedView, T>>;
const SETTLED_MS = 600; // A drawing that is being moved is saved once it rests.
const why = (e: unknown) => (e as ApiError).message.replace(/\.?$/, '.');

/**
 * put shows a drawing in a view or empties it. bring does the same with one that is still being read, and returns
 * null if it was no longer wanted. fitted lays a drawing where a saved outline has it. untouched says that nobody has chosen anything for a view since the project opened.
 */
export function useKept({ projectId, drawings, put, bring, fitted, untouched, onNotice }: {
  projectId: string;
  drawings: Views<Drawing>;
  put: (view: FixedView, drawing: Drawing | null) => void;
  bring: (view: FixedView, read: () => Promise<{ file: Blob; name: string; sheet: (d: Drawing) => Drawing }>) => Promise<Drawing | null>;
  fitted: (view: FixedView, drawing: Drawing) => Drawing;
  untouched: (view: FixedView) => boolean;
  onNotice: (notice: { text: string; bad?: boolean }) => void;
}) {
  const [list, setList] = useState<DrawingList | null>(null);
  const [states, setStates] = useState<Views<KeepState>>({});
  /** Why this project folder cannot keep drawings at all. */
  const [unsuitable, setUnsuitable] = useState('');
  /** What lies in each view of the project as this window knows it. Only its own steps change it. */
  const places = useRef<Views<PlacedDrawing>>({});
  const [, redraw] = useState(0);
  const now = useRef(drawings);
  now.current = drawings;
  const live = useRef(true);
  const last = useRef<Promise<unknown>>(Promise.resolve());
  /** One step after the other, so each one sends the version that the one before it made. */
  const inTurn = useCallback((step: () => Promise<void>) => {
    const next = last.current.then(step);
    last.current = next.catch(() => {});
    return next;
  }, []);
  const setPlace = (view: FixedView, place?: PlacedDrawing) => {
    places.current[view] = place;
    redraw((n) => n + 1);
  };
  const say = (view: FixedView, state?: KeepState) => setStates((old) => ({ ...old, [view]: state }));
  const reload = useCallback(async () => {
    const next = await api.drawings(projectId);
    if (live.current) setList(next);
    return next;
  }, [projectId]);

  /** Reads a drawing that the project keeps into a view. */
  const show = async (view: FixedView, { sha256, name, media_type }: KeptDrawing, place?: PlacedDrawing) => {
    say(view);
    try {
      return await bring(view, async () => ({
        file: new Blob([await api.drawingFile(projectId, sha256)], { type: media_type }),
        name,
        sheet: (d) => (place ? laid(d, place) : fitted(view, d)),
      }));
    } catch (e) {
      const { code } = e as ApiError;
      const gone = code === 'drawing_missing' || code === 'drawing_damaged';
      say(view, { step: 'failed', final: gone, why: gone ? `The kept file of ${name} is gone or damaged. Load the drawing again.` : `${name} could not be opened. ${why(e)}` });
      return null;
    }
  };

  useEffect(() => {
    live.current = true;
    void (async () => {
      let found!: DrawingList;
      try {
        // In turn, so that a drawing that is loaded meanwhile replaces what the view had.
        await inTurn(async () => {
          found = await reload();
          for (const place of found.views) setPlace(place.view, place);
        });
      } catch (e) {
        // An older service keeps no drawings.
        if (live.current && (e as ApiError).status !== 404) onNotice({ text: `Kept drawings could not be listed. ${why(e)}`, bad: true });
        return;
      }
      for (const place of found.views) {
        const drawing = found.drawings.find((d) => d.sha256 === place.sha256);
        if (live.current && drawing && untouched(place.view)) await show(place.view, drawing, place);
      }
    })();
    return () => {
      live.current = false;
    };
    // eslint-disable-next-line -- once for a project
  }, [projectId]);

  /** Whether the place on the disk is the wanted one. Otherwise another window was here, or nothing arrived. */
  async function compare(view: FixedView, wanted: Place | null, e: unknown) {
    const { status, code } = e as ApiError;
    if (status !== 0 && code !== 'stale_version') throw e;
    const there = (await reload()).views.find((p) => p.view === view);
    if (wanted ? there && samePlace(there, wanted) : !there) return setPlace(view, there);
    if (code !== 'stale_version') throw e;
    setPlace(view, there);
    say(view, { step: 'changed' });
  }
  async function save(view: FixedView, d: Drawing) {
    const wanted = placeOf(d, places.current[view]);
    try {
      const body = { ...wanted, expected_version: places.current[view]?.version ?? null };
      setPlace(view, await api.placeDrawing(projectId, view, body));
    } catch (e) {
      await compare(view, wanted, e);
    }
  }
  function failed(view: FixedView, e: unknown) {
    if (!['unsuitable_folder', 'unsafe_folder'].includes((e as ApiError).code)) return say(view, { step: 'failed', why: `The drawing was not kept. ${why(e)}` });
    say(view);
    setUnsuitable(why(e));
  }
  /** Gives the drawing in a view to the project, with its place. */
  const keep = (view: FixedView, d: Drawing) => {
    now.current = { ...now.current, [view]: d }; // The window may not have drawn it yet.
    return inTurn(async () => {
      say(view, { step: 'busy' });
      try {
        if (d.file) await api.keepDrawing(projectId, d.sha256, d.name, d.file);
        // It may have moved meanwhile, or left the view.
        const shown = now.current[view];
        say(view);
        if (shown?.sha256 === d.sha256) await save(view, shown);
        await reload();
      } catch (e) {
        failed(view, e);
      }
    });
  };

  /** After a person loaded a file. Until the setting is known, nothing leaves the window. */
  async function loaded(view: FixedView, d: Drawing) {
    say(view);
    if (unsuitable) return;
    // The project has this one already. Its file may be damaged.
    if (places.current[view]?.sha256 === d.sha256) return keep(view, d);
    try {
      if ((await api.settings()).keep_drawings === 'on_load') await keep(view, d);
    } catch (e) {
      if ((e as ApiError).status !== 404) failed(view, e);
    }
  }

  // A kept drawing that was scaled, turned or moved.
  const moved = (Object.keys(drawings) as FixedView[]).filter((view) => {
    const [d, place] = [drawings[view], places.current[view]];
    return d && place && !states[view] && place.sha256 === d.sha256 && !samePlace(placeOf(d, place), place);
  });
  const settle = () => {
    for (const view of moved) {
      void inTurn(async () => {
        const d = now.current[view];
        if (!d || places.current[view]?.sha256 !== d.sha256) return;
        await save(view, d).catch((e) => failed(view, e));
      });
    }
  };
  const settleNow = useRef(settle);
  settleNow.current = settle;
  useEffect(() => {
    if (!moved.length) return;
    const timer = window.setTimeout(() => settleNow.current(), SETTLED_MS);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line -- moved follows from these
  }, [drawings, states, moved.length]);
  useEffect(() => () => settleNow.current(), []); // Leaving the project does not lose the last move.

  /** Takes the drawing out of a view. The project keeps its file until a person deletes it. */
  async function remove(view: FixedView) {
    const [d, place] = [now.current[view], places.current[view]];
    say(view);
    put(view, null);
    now.current = { ...now.current, [view]: undefined };
    if (!place) return;
    const kept = list?.drawings.find((k) => k.sha256 === place.sha256);
    // The person took away a drawing that was never kept. The kept one was under it.
    if (d && d.sha256 !== place.sha256) return void (kept && (await show(view, kept, place)));
    await inTurn(async () => {
      const version = places.current[view]?.version;
      if (version === undefined) return;
      try {
        setList(await api.clearDrawingView(projectId, view, version));
        setPlace(view);
      } catch (e) {
        await compare(view, null, e).catch((again) => say(view, { step: 'failed', why: `The project still has the drawing in this view. ${why(again)}` }));
      }
    });
  }
  /** After another window changed a view: take what it put there. */
  async function takeSaved(view: FixedView) {
    const place = places.current[view];
    const drawing = list?.drawings.find((k) => k.sha256 === place?.sha256);
    if (place && drawing) return void (await show(view, drawing, place));
    say(view);
    put(view, null);
  }
  /** Lays a drawing that the project keeps into a view. */
  async function use(view: FixedView, drawing: KeptDrawing) {
    const d = await show(view, drawing);
    if (d) await keep(view, d);
  }
  async function discard({ sha256, name }: KeptDrawing, sure: boolean) {
    await inTurn(async () => {
      try {
        const { delete_pending } = await api.deleteDrawing(projectId, sha256, sure);
        onNotice({ text: delete_pending ? `Another program uses ${name}. It is deleted at the next start.` : `Deleted ${name} from the project.` });
      } catch (e) {
        onNotice({ text: `${name} was not deleted. ${why(e)}`, bad: true });
      }
      await reload().catch(() => {});
    });
  }
  async function share(aiMaySee: boolean) {
    await inTurn(async () => {
      try {
        setList(await api.shareDrawings(projectId, aiMaySee));
      } catch (e) {
        onNotice({ text: `The choice was not saved. ${why(e)}`, bad: true });
        await reload().catch(() => {});
      }
    });
  }
  /** Where the project has this picture in this view. */
  const placeIn = (view: FixedView, sha256: string) => {
    const place = places.current[view];
    return place?.sha256 === sha256 && place.mm_per_pixel != null ? place : null;
  };
  const isKept = (view: FixedView) => {
    const d = drawings[view];
    return d !== undefined && places.current[view]?.sha256 === d.sha256;
  };
  return { list, states, unsuitable, isKept, placeIn, keep, loaded, remove, takeSaved, use, discard, share };
}
export type Kept = ReturnType<typeof useKept>;
