import { useEffect, useState } from 'react';
import { api, type ApiError, type JobData } from './api';
import type { ProjectState } from './useProject';

const POLL_MS = 2000;

/** Loads now and then every two seconds while its tab is open. Keeps the last answer on a failure. */
function usePolled<T>(load: () => Promise<T>, key: string): { data: T | null; error: string } {
  const [state, setState] = useState<{ key: string; data: T | null; error: string }>({
    key,
    data: null,
    error: '',
  });
  useEffect(() => {
    let live = true;
    let timer = 0;
    const run = async () => {
      try {
        const data = await load();
        if (live) setState({ key, data, error: '' });
      } catch (e) {
        const error = (e as ApiError).message;
        if (live) setState((old) => ({ key, data: old.key === key ? old.data : null, error }));
      }
      if (live) timer = window.setTimeout(run, POLL_MS);
    };
    void run();
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line -- key names everything load reads
  }, [key]);
  // Never show one revision's answer under another.
  return state.key === key ? state : { data: null, error: '' };
}

export function Generation({ state }: { state: ProjectState }) {
  const { project } = state.shown!;
  const nodes = project.graph?.nodes ?? [];
  const { data, error } = usePolled(
    () => api.graph(project.project_id, project.revision),
    `${project.project_id}@${project.revision}`,
  );
  if (!nodes.length) {
    return (
      <p className="empty">
        No generation steps. They describe how parts are built and are added through the command line or
        API.
      </p>
    );
  }
  const byId = new Map(nodes.map((n) => [n.node_id, n]));
  const status = (id: string) => {
    if (!data) return <span className="muted">Loading</span>;
    if (data.missing_outputs.includes(id)) return <Mark kind="error">Output file missing</Mark>;
    if (data.dirty.includes(id)) return <Mark kind="warning">Needs building</Mark>;
    return 'Up to date';
  };
  return (
    <>
      {error && <p className="form-error">Build status could not be loaded. {error}</p>}
      <table className="grid">
        <thead>
          <tr>
            <th>Step</th>
            <th>Status</th>
            <th>Kind</th>
            <th>Generator</th>
            <th>Inputs</th>
          </tr>
        </thead>
        <tbody>
          {(data?.order ?? nodes.map((n) => n.node_id)).map((id) => {
            const node = byId.get(id)!;
            return (
              <tr key={id}>
                <td>{id}</td>
                <td className="severity">{status(id)}</td>
                <td>{node.kind}</td>
                <td>
                  {node.generator}, version {node.generator_version}
                </td>
                <td>{node.inputs.join(', ') || <span className="muted">None</span>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </>
  );
}

const Mark = ({ kind, children }: { kind: 'error' | 'warning'; children: string }) => (
  <>
    <span className={`mark ${kind}`} aria-hidden="true" />
    {children}
  </>
);

function jobStatus(job: JobData) {
  if (job.status === 'failed') return <Mark kind="error">Failed</Mark>;
  if (job.cancel_requested && job.status === 'running') return 'Cancelling';
  return { queued: 'Queued', running: 'Running', succeeded: 'Succeeded', cancelled: 'Cancelled' }[job.status];
}
function jobResult(job: JobData) {
  const files = job.artifacts.length;
  return [
    // A queued job keeps the error of the attempt before it.
    job.error && `${job.status === 'queued' ? 'Will try again. ' : ''}${job.error.message}`,
    job.new_revision !== null && `Saved revision ${job.new_revision}`,
    files > 0 && `${files} ${files === 1 ? 'file' : 'files'}`,
  ]
    .filter(Boolean)
    .join('. ');
}

export function Jobs({ state }: { state: ProjectState }) {
  const { project } = state.latest!;
  const { refresh } = state;
  const { data, error } = usePolled(() => api.jobs(project.project_id), project.project_id);
  // A finished job can commit to the project, so follow it to the new revision. Each poll brings new
  // data, so a refresh that failed is tried again.
  const newest = Math.max(0, ...(data ?? []).map((j) => j.new_revision ?? 0));
  useEffect(() => {
    if (newest > project.revision) void refresh();
  }, [data, newest, project.revision, refresh]);

  return (
    <>
      {error && <p className="form-error">Jobs could not be loaded. {error}</p>}
      {!data && !error && <p className="empty">Loading jobs</p>}
      {data?.length === 0 && (
        <p className="empty">No jobs. They are started through the command line or API.</p>
      )}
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
            </tr>
          </thead>
          <tbody>
            {data.map((job) => (
              <tr key={job.job_id}>
                <td>{job.job_type}</td>
                <td className="severity">{jobStatus(job)}</td>
                <td>{job.node_id ?? <span className="muted">None</span>}</td>
                <td className="tab-num">{new Date(job.created_at).toLocaleString()}</td>
                <td className="num">Revision {job.base_revision}</td>
                <td className="num">
                  {job.attempts} of {job.max_attempts}
                </td>
                <td className="result">{jobResult(job)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {data?.length === 100 && <p className="empty">Showing the newest 100 jobs.</p>}
    </>
  );
}
