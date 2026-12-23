import { useCallback, useEffect, useRef, useState } from 'react';
import type { ApiError } from './api';

const POLL_MS = 2000;

/** Loads now and then every two seconds while in use. Keeps the last answer on a failure. */
export function usePolled<T>(load: () => Promise<T>, key: string): { data: T | null; error: string; reload: () => void } {
  const [state, setState] = useState<{ key: string; data: T | null; error: string }>({
    key,
    data: null,
    error: '',
  });
  const start = useRef(() => {});
  const reload = useCallback(() => start.current(), []);
  useEffect(() => {
    let live = true;
    let timer = 0;
    let asked = 0;
    const run = async () => {
      window.clearTimeout(timer);
      const request = ++asked;
      const current = () => live && request === asked;
      try {
        const data = await load();
        if (current()) setState({ key, data, error: '' });
      } catch (e) {
        const error = (e as ApiError).message;
        if (current()) setState((old) => ({ key, data: old.key === key ? old.data : null, error }));
      }
      if (current()) timer = window.setTimeout(run, POLL_MS);
    };
    start.current = () => void run();
    void run();
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line -- key names everything load reads
  }, [key]);
  // Never show one revision's answer under another.
  return { ...(state.key === key ? state : { data: null, error: '' }), reload };
}
