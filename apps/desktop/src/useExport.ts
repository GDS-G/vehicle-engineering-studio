// The export shown in the view. Its file stays in memory, and is never written anywhere.
import { useCallback, useRef, useState } from 'react';
import { api, type JobData } from './api';
import { readExport, type Shapes } from './exported';
import { EMPTY } from './model';
import type { ProjectState } from './useProject';

const FILE = 'assembly.glb';

export type OpenExport = {
  jobId: string;
  /** The project revision that was exported. */
  revision: number;
  /** How many of its parts use values from drawings that are not final. */
  preliminary: number;
  shapes: Shapes;
};
export type ExportState = ReturnType<typeof useExport>;

export const canShow = (job: JobData) =>
  job.job_type === 'blender-export' &&
  job.status === 'succeeded' &&
  job.artifacts.some((file) => file.name === FILE);

export function useExport(projectId: string, setNotice: ProjectState['setNotice']) {
  const [opened, setOpened] = useState<OpenExport | null>(null);
  const [loading, setLoading] = useState<string | null>(null);
  const asked = useRef(0); // Only the latest choice counts.

  const close = useCallback(() => {
    asked.current++;
    setOpened(null);
    setLoading(null);
  }, []);
  /** The view could not draw the shapes. Go back to the placeholders, which it can always draw. */
  const fail = useCallback(() => {
    close();
    setNotice({ text: 'The export could not be shown. The view could not draw its shapes.', bad: true });
  }, [close, setNotice]);

  async function show(job: JobData) {
    const request = ++asked.current;
    setLoading(job.job_id);
    try {
      const preliminary = job.report?.preliminary_parts;
      // Without this number the view could show unfinished values without saying so.
      if (typeof preliminary !== 'number') throw new Error('Its report does not count the preliminary parts.');
      const [file, project] = await Promise.all([
        api.artifact(job.job_id, FILE),
        api.snapshot(projectId, job.base_revision),
      ]);
      const shapes = await readExport(file, project.assembly ?? EMPTY);
      if (request !== asked.current) return;
      setOpened({ jobId: job.job_id, revision: job.base_revision, preliminary, shapes });
      setNotice({ text: `The view shows the export of revision ${job.base_revision}.` });
    } catch (e) {
      if (request !== asked.current) return;
      setNotice({ text: `The export could not be shown. ${(e as Error).message}`, bad: true });
    }
    setLoading(null);
  }

  return { opened, loading, show, close, fail };
}
