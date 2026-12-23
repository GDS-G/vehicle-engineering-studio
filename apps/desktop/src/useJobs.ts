import { useEffect, useRef, useState } from 'react';
import { api, jobBody, type ApiError, type JobData, type JobType } from './api';
import { parseMm } from './model';
import type { ProjectState } from './useProject';

/** The job types this window can start, in the order they are offered. */
export const OFFERED = {
  'cad-recipe': 'Build CAD part',
  'blender-export': 'Export to GLB',
} as const;
export type Offered = keyof typeof OFFERED;

/** A recipe file as the user chose it. text is sent unchanged. */
export type RecipeFile = { file: string; text: string; slug: string; revision: number; purpose: string };

const USUAL_SECONDS = 600; // The service names 2 minutes for a CAD job, which is short for a large part.
const LONGEST_MINUTES = 60; // The service's own limit for a job.

/** Twice the time, for a job that its limit stopped. Null when no longer limit is possible. */
export function longerLimit(job: JobData): number | null {
  if (job.status !== 'failed' || job.error?.code !== 'timeout' || !(job.job_type in OFFERED)) return null;
  const minutes = job.timeout_s / 60;
  return minutes >= LONGEST_MINUTES ? null : Math.min(LONGEST_MINUTES, Math.max(1, Math.ceil(minutes * 2)));
}

const LARGEST_RECIPE = 1024 * 1024; // The service's own limit for recipe files.

/** Reads only what is shown before sending. The service checks the recipe itself. */
export async function readRecipe(file: File): Promise<RecipeFile> {
  if (file.size > LARGEST_RECIPE) throw new Error(`${file.name} is over 1 MiB, the limit for a recipe.`);
  const text = (await file.text()).trim();
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error(`${file.name} is not a JSON file.`);
  }
  if (typeof data?.schema_version !== 'string' || !data.schema_version.startsWith('ves.cad.recipe.')) {
    throw new Error(`${file.name} is not a VES CAD recipe.`);
  }
  return {
    file: file.name,
    text,
    slug: String(data.slug),
    revision: Number(data.revision ?? 1),
    purpose: String(data.purpose),
  };
}

type Sent = { job: JobData; pending?: undefined } | { job?: undefined; pending?: string; error: string };
/** Starts a job. pending is the request without an answer, to be sent again unchanged. */
export async function sendJob(state: ProjectState, body: string): Promise<Sent> {
  try {
    return { job: await api.startJob(state.latest!.project.project_id, body) };
  } catch (e) {
    const { status, code, message } = e as ApiError;
    if (code === 'stale_revision') {
      await state.refresh();
      return { error: 'The job was not started, because the project has changed. Start it again to use the latest revision.' };
    }
    if (status === 0 || (status >= 500 && code !== 'adapter_unavailable')) return { pending: body, error: message };
    return { error: `The job was not started. ${message}` };
  }
}

/** The unsent job form. It is kept above the tabs, so changing tabs cannot lose an unanswered request. */
export function useJobs(state: ProjectState) {
  const [open, setOpen] = useState(false);
  const [types, setTypes] = useState<JobType[] | null>(null);
  const [type, setType] = useState<Offered | null>(null);
  const [recipe, setRecipe] = useState<RecipeFile | null>(null);
  const [chordal, setChordal] = useState('0.5');
  const [angular, setAngular] = useState('0.2');
  /** null until somebody types a limit. Then a job gets 10 minutes, or more if the service gives its type more. */
  const [typed, setMinutes] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // Sent, but no answer arrived. Resent unchanged, so it cannot start twice.
  const [pending, setPending] = useState<string | null>(null);
  // Files sent from this window by job, because the job record does not keep a file's exact text.
  const sent = useRef(new Map<string, RecipeFile>());

  async function load() {
    setError('');
    try {
      const all = (await api.capabilities()).job_types.filter((t) => t.name in OFFERED);
      setTypes(all);
      setType((old) => old ?? ((all.find((t) => t.available) ?? all[0])?.name as Offered) ?? null);
    } catch (e) {
      setError(`Job types could not be loaded. ${(e as ApiError).message}`);
    }
  }
  useEffect(() => {
    if (open && !types) void load();
  }, [open]);

  const kind = types?.find((t) => t.name === type);
  const minutes = typed ?? String(Math.ceil(Math.max(kind?.timeout_s ?? 0, USUAL_SECONDS) / 60));
  const limit = parseMm(minutes);
  const tolerance = { chordal_mm: parseMm(chordal), angular_rad: parseMm(angular) };
  const filled =
    type === 'cad-recipe' ? recipe !== null : tolerance.chordal_mm !== null && tolerance.angular_rad !== null;
  const ready = Boolean(kind?.available && filled && limit !== null && !busy);

  async function start() {
    if (busy || (!pending && !ready)) return;
    const revision = state.latest!.project.revision;
    const params = type === 'cad-recipe' ? `{"recipe":${recipe!.text}}` : JSON.stringify({ tolerance });
    const body =
      pending ?? jobBody(state.latest!.project.project_id, revision, type!, params, Math.round(limit! * 60));
    setBusy(true);
    setError('');
    const answer = await sendJob(state, body);
    setBusy(false);
    setPending(answer.pending ?? null);
    if (!answer.job) return setError(answer.error);
    if (recipe) sent.current.set(answer.job.job_id, recipe);
    setRecipe(null);
    setMinutes(null);
    setOpen(false);
    state.setNotice({ text: `Started ${OFFERED[type!]} on revision ${answer.job.base_revision}.` });
  }
  async function choose(file: File) {
    setError('');
    try {
      setRecipe(await readRecipe(file));
    } catch (e) {
      setRecipe(null);
      setError((e as Error).message);
    }
  }
  /** Opens the form with the settings of a job that ran out of time, and a longer limit. */
  function retry(job: JobData) {
    const { chordal_mm, angular_rad } = (job.params.tolerance ?? {}) as Record<string, number | undefined>;
    if (chordal_mm !== undefined) setChordal(String(chordal_mm));
    if (angular_rad !== undefined) setAngular(String(angular_rad));
    setType(job.job_type as Offered);
    setRecipe(sent.current.get(job.job_id) ?? null);
    setMinutes(String(longerLimit(job)));
    setError('');
    setOpen(true);
  }
  /** An unanswered request stays, because the same recipe under a new key would be a second job. */
  function close() {
    setOpen(false);
    if (!pending) setError('');
  }

  return {
    ...{ open, setOpen, types, kind, type, setType, recipe, choose, chordal, setChordal, angular, setAngular },
    ...{ minutes, setMinutes, limit, tolerance, ready, busy, error, setError, pending, load, start, retry, close },
  };
}
export type JobFormState = ReturnType<typeof useJobs>;
