import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api, type ApiError, type JobData, type Part } from './api';
import { EMPTY, when } from './model';
import type { BuildState } from './useBuild';
import { canShow, type ExportState } from './useExport';
import { longerLimit, OFFERED, type JobFormState, type Offered } from './useJobs';
import { usePolled } from './usePolled';
import type { ProjectState } from './useProject';

const PURPOSE: Record<string, string> = {
  synthetic_test: 'Synthetic test, invented values',
  preliminary_test: 'PRELIMINARY TEST, values from drawings that are not final',
};
const NEEDS: Record<Offered, string> = {
  'cad-recipe': 'the CAD tools (build123d)',
  'blender-export': 'the CAD tools (build123d), Blender and the glTF Validator',
};

export const Mark = ({ kind, children }: { kind: 'error' | 'warning'; children: string }) => (
  <>
    <span className={`mark ${kind}`} aria-hidden="true" />
    {children}
  </>
);

const active = (job: JobData) => job.status === 'queued' || job.status === 'running';

function jobStatus(job: JobData) {
  if (job.status === 'failed') return <Mark kind="error">Failed</Mark>;
  if (job.cancel_requested && active(job)) return 'Cancelling';
  return { queued: 'Queued', running: 'Running', succeeded: 'Succeeded', cancelled: 'Cancelled' }[job.status];
}
/** Of a job that ran into its limit. */
export const stoppedAt = (job: JobData) => `Stopped at its time limit of ${duration(job.timeout_s)}`;
const duration = (seconds: number) => {
  const [count, unit] = seconds % 60 ? [seconds, 'second'] : [seconds / 60, 'minute'];
  return `${count} ${unit}${count === 1 ? '' : 's'}`;
};
function jobResult(job: JobData) {
  if (job.error?.code === 'timeout') return stoppedAt(job);
  const files = job.artifacts.length;
  return [
    // A queued job keeps the error of the attempt before it.
    job.error && `${job.status === 'queued' ? 'Will try again. ' : ''}${job.error.message.replace(/\.$/, '')}`,
    job.new_revision !== null && `Saved revision ${job.new_revision}`,
    files > 0 && `${files} ${files === 1 ? 'file' : 'files'}`,
  ]
    .filter(Boolean)
    .join('. ');
}

export function Jobs({ state, form, onPlaced, exports, files }: {
  state: ProjectState;
  form: JobFormState;
  onPlaced: () => void;
  exports: ExportState;
  files: Pick<BuildState, 'saveFile' | 'saving'>;
}) {
  const { project } = state.latest!;
  const { refresh } = state;
  const { data, error, reload } = usePolled(() => api.jobs(project.project_id), project.project_id);
  const [cancelError, setCancelError] = useState('');
  const opener = useRef<HTMLButtonElement>(null);
  // A finished job can commit to the project, so follow it to the new revision. Each poll brings new
  // data, so a refresh that failed is tried again.
  const newest = Math.max(0, ...(data ?? []).map((j) => j.new_revision ?? 0));
  useEffect(() => {
    if (newest > project.revision) void refresh();
  }, [data, newest, project.revision, refresh]);

  // Show a new job at once, and return the focus to where the form was opened.
  const was = useRef(form.open);
  useEffect(() => {
    if (was.current && !form.open) {
      reload();
      opener.current?.focus();
    }
    was.current = form.open;
  }, [form.open, reload]);

  async function cancel(job: JobData) {
    setCancelError('');
    try {
      await api.cancelJob(job.job_id);
    } catch (e) {
      setCancelError(`The job could not be cancelled. ${(e as ApiError).message}`);
    }
    reload();
  }

  /** The part a finished recipe defined, while nothing in the project uses it yet. */
  const unplaced = (job: JobData): Part | undefined => {
    const recipe = job.params.recipe as { part_id: string; revision?: number } | undefined;
    if (job.job_type !== 'cad-recipe' || job.status !== 'succeeded' || !recipe) return;
    const { parts, instances } = project.assembly ?? EMPTY;
    const part = parts.find((p) => p.part_id === recipe.part_id && p.revision === (recipe.revision ?? 1));
    return part && !instances.some((i) => i.part_id === part.part_id) ? part : undefined;
  };

  return (
    <>
      {form.open ? (
        <JobForm form={form} state={state} />
      ) : (
        <button ref={opener} className="more" onClick={() => form.setOpen(true)}>
          {form.pending ? 'Check unanswered job' : 'New job'}
        </button>
      )}
      {error && <p className="form-error">Jobs could not be loaded. {error}</p>}
      {cancelError && (
        <p className="form-error" role="alert">
          {cancelError}
        </p>
      )}
      {!data && !error && <p className="empty">Loading jobs</p>}
      {data?.length === 0 && <p className="empty">No jobs.</p>}
      {data && data.length > 0 && (
        <table className="grid">
          <thead>
            <tr>
              <th>Job</th>
              <th>Status</th>
              <th>Step</th>
              <th>Created</th>
              <th className="num">Based on</th>
              <th className="num">Attempts</th>
              <th>Result</th>
              <th>
                <span className="sr">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {data.map((job) => {
              const part = unplaced(job);
              const longer = longerLimit(job);
              const recipe = job.params.recipe as { slug?: unknown } | undefined;
              return (
                <tr key={job.job_id}>
                  <td>
                    {OFFERED[job.job_type as Offered] ?? job.job_type}
                    {typeof recipe?.slug === 'string' && <span className="muted"> {recipe.slug}</span>}
                  </td>
                  <td className="severity">{jobStatus(job)}</td>
                  <td>{job.node_id ?? <span className="muted">None</span>}</td>
                  <td className="tab-num nowrap">{when(job.created_at)}</td>
                  <td className="num nowrap">Revision {job.base_revision}</td>
                  <td className="num nowrap">
                    {job.attempts} of {job.max_attempts}
                  </td>
                  <td className="result">
                    {jobResult(job)}
                    {job.artifacts.length > 0 && (
                      <details>
                        <summary>
                          Save files<span className="sr"> of the job from {when(job.created_at)}</span>
                        </summary>
                        <ul>
                          {job.artifacts.map(({ name }) => (
                            <li key={name}>
                              <button className="link" disabled={files.saving !== null} onClick={() => void files.saveFile(job, name)}>
                                {files.saving === `${job.job_id}/${name}` ? 'Saving' : 'Save'} {name}
                              </button>
                            </li>
                          ))}
                        </ul>
                      </details>
                    )}
                  </td>
                  <td className="num nowrap">
                    {active(job) && !job.cancel_requested && (
                      <button className="link" onClick={() => void cancel(job)}>
                        Cancel
                      </button>
                    )}
                    {canShow(job) && (
                      <button
                        className="link"
                        disabled={exports.loading !== null}
                        onClick={() => (exports.opened?.jobId === job.job_id ? exports.close() : void exports.show(job))}
                      >
                        {exports.loading === job.job_id
                          ? 'Loading'
                          : exports.opened?.jobId === job.job_id
                            ? 'Show placeholders'
                            : 'Show in view'}
                      </button>
                    )}
                    {longer !== null && (
                      <button
                        className="link"
                        disabled={form.busy || form.pending !== null}
                        onClick={() => form.retry(job)}
                      >
                        Try with {longer} min
                      </button>
                    )}
                    {part && (
                      <button
                        className="link"
                        disabled={state.busy || state.draft !== null || state.past !== null}
                        title="A placement for viewing, not a fitted position"
                        onClick={() => void state.place(part).then((done) => done && onPlaced())}
                      >
                        Place at origin
                        <span className="sr"> {part.slug}, for viewing only</span>
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {data?.length === 100 && <p className="empty">Showing the newest 100 jobs.</p>}
    </>
  );
}

function JobForm({ form, state }: { form: JobFormState; state: ProjectState }) {
  const { types, kind, type, recipe, pending, busy } = form;
  const input = useRef<HTMLInputElement>(null);
  const first = useRef<HTMLSelectElement>(null);
  useEffect(() => first.current?.focus(), [types]);
  const locked = busy || pending !== null;
  const number = (label: string, name: string, unit: string, text: string, value: number | null, set: (v: string) => void) => (
    <label>
      <span>{label}</span>
      <input
        inputMode="decimal"
        autoComplete="off"
        aria-label={name}
        aria-invalid={value === null}
        disabled={locked}
        value={text}
        onChange={(e) => set(e.target.value)}
      />
      <span>{unit}</span>
    </label>
  );
  return (
    <form
      className="job-form"
      aria-label="New job"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        void form.start();
      }}
    >
      {types?.length === 0 && <p>This service offers no job that the window can start.</p>}
      {types && types.length > 0 && (
        <div className="fields">
          <label>
            <span>Job</span>
            <select
              ref={first}
              value={type ?? ''}
              disabled={locked}
              onChange={(e) => {
                form.setType(e.target.value as Offered);
                form.setError('');
              }}
            >
              {types.map((t) => (
                <option key={t.name} value={t.name}>
                  {OFFERED[t.name as Offered]}
                  {t.available ? '' : ' (not available)'}
                </option>
              ))}
            </select>
          </label>
          {type === 'cad-recipe' && (
            <>
              <input
                ref={input}
                type="file"
                hidden
                accept=".json,application/json"
                aria-label="Recipe file"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = ''; // So the same file can be chosen again.
                  if (file) void form.choose(file);
                }}
              />
              <button type="button" disabled={locked} onClick={() => input.current!.click()}>
                {recipe ? 'Change recipe' : 'Choose recipe file'}
              </button>
            </>
          )}
          {type === 'blender-export' && (
            <>
              {number('Surface tolerance', 'Surface tolerance in millimetres', 'mm', form.chordal, form.tolerance.chordal_mm, form.setChordal)}
              {number('Angle tolerance', 'Angle tolerance in radians', 'rad', form.angular, form.tolerance.angular_rad, form.setAngular)}
            </>
          )}
          {number('Time limit', 'Time limit in minutes', 'min', form.minutes, form.limit, form.setMinutes)}
        </div>
      )}
      {type === 'cad-recipe' && recipe && (
        <p>
          <b>{recipe.slug}</b>, revision {recipe.revision}. {PURPOSE[recipe.purpose] ?? `Purpose ${recipe.purpose}`}.{' '}
          <span className="muted">{recipe.file}</span>
        </p>
      )}
      {kind && !kind.available && (
        <p className="warn">This job is not available on this computer. It needs {NEEDS[type!]}.</p>
      )}
      {state.draft && <p className="warn">Your unsaved move of {state.draft.slug} is not included.</p>}
      {form.error && (
        <p className="form-error" role="alert">
          {form.error}
          {pending && ' The job may have started. Check again sends the same request, so it cannot start twice.'}
        </p>
      )}
      <div className="actions">
        {!types && form.error && (
          <button type="button" onClick={() => void form.load()}>
            Try again
          </button>
        )}
        {types && types.length > 0 && (
          <button className="primary" disabled={busy || (!pending && !form.ready)}>
            {pending ? 'Check again' : 'Start job'}
          </button>
        )}
        <button type="button" disabled={busy} onClick={form.close}>
          Close
        </button>
        <span className="muted">Runs on revision {state.latest!.project.revision}, the latest.</span>
      </div>
    </form>
  );
}
