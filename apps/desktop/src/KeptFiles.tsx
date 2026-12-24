// What failed jobs left on the disk, for all projects. A person looks at it and deletes it.
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type ApiError } from './api';
import type { KeptFiles as Kept, KeptFilesList } from './contracts.gen';
import { number, when } from './model';
import { BUILD } from './useBuild';
import { OFFERED } from './useJobs';

const JOBS: Record<string, string> = { ...OFFERED, [BUILD]: 'Build vehicle' };
const ENDED: Record<NonNullable<Kept['status']>, string> = { failed: 'Failed', cancelled: 'Cancelled', succeeded: 'Succeeded' };
const size = (bytes: number) => {
  const [unit, per] = bytes >= 1e9 ? ['GB', 1e9] : bytes >= 1e6 ? ['MB', 1e6] : ['kB', 1e3];
  return bytes > 0 && bytes < 100 ? 'less than 1 kB' : `${number(bytes / per, 1)} ${unit}`;
};
const jobs = (n: number) => (n === 1 ? '1 job' : `${n} jobs`);
const sum = (some: Kept[]) => some.reduce((all, each) => all + each.size_bytes, 0);

export function KeptFiles() {
  const [list, setList] = useState<KeptFilesList | null>(null);
  const [error, setError] = useState('');
  /** Exactly the entries that the question names. A list that is loaded meanwhile does not add to them. */
  const [chosen, setAsked] = useState<Kept[] | null>(null);
  const [done, setDone] = useState<number | null>(null);
  const [failed, setFailed] = useState('');
  const latest = useRef(0);

  const load = useCallback(async () => {
    const request = ++latest.current;
    try {
      const next = await api.keptFiles();
      if (request !== latest.current) return;
      setList(next);
      setError('');
    } catch (e) {
      if (request !== latest.current) return;
      // An older service has no such list.
      if ((e as ApiError).status !== 404) setError((e as ApiError).message);
    }
  }, []);
  useEffect(() => {
    void load();
    const onFocus = () => void load();
    window.addEventListener('focus', onFocus);
    return () => {
      latest.current = -1;
      window.removeEventListener('focus', onFocus);
    };
  }, [load]);

  async function remove(some: Kept[]) {
    setFailed('');
    const wrong: string[] = [];
    for (const [i, { job_id }] of some.entries()) {
      setDone(i);
      try {
        await api.deleteKeptFiles(job_id);
      } catch (e) {
        const { status, message } = e as ApiError;
        wrong.push(message);
        if (status === 0) break; // Nobody answers, so the others would fail as well.
      }
    }
    await load();
    setDone(null);
    setAsked(null);
    if (wrong.length) setFailed(`${wrong.length === 1 ? 'Something was' : `${wrong.length} times something was`} not deleted. ${wrong[0]}`);
  }

  if (!list?.total_jobs) return error || failed ? <p className="form-error" role="alert">{failed || `Files left by failed jobs could not be listed. ${error}`}</p> : null;
  const open = list.jobs.filter((each) => !each.delete_pending);
  const busy = done !== null;
  // The question about one entry stands in its row. If another window deleted that entry, the question is gone too.
  const asked = chosen && (busy || chosen.length > 1 || open.some((each) => each.job_id === chosen[0].job_id)) ? chosen : null;
  const question = (some: Kept[], what: string) => (
    <div className="notice" role="group" aria-label="Delete files">
      <p className="warn">
        Delete {what}, {size(sum(some))}? They cannot be brought back. The jobs stay in the history.
      </p>
      <button disabled={busy} onClick={() => void remove(some)}>
        {busy ? `Deleting ${done! + 1} of ${some.length}` : `Delete ${size(sum(some))}`}
      </button>
      <button autoFocus disabled={busy} onClick={() => setAsked(null)}>
        Keep
      </button>
    </div>
  );
  return (
    <details className="kept">
      <summary>
        Files left by failed jobs: {jobs(list.total_jobs)}, {size(list.total_bytes)}
      </summary>
      <p className="hint">
        They help to find out why a job failed: its request, its log and what it had made so far. The request can hold a
        copy of the project. Delete them when you no longer need them.
      </p>
      {error && <p className="form-error" role="alert">The list is from earlier. {error}</p>}
      {failed && <p className="form-error" role="alert">{failed}</p>}
      {open.length > 1 && !asked && (
        <button onClick={() => setAsked(open)}>
          Delete all {open.length} shown
        </button>
      )}
      {asked && asked.length > 1 && question(asked, `the files of ${jobs(asked.length)}`)}
      <ul>
        {list.jobs.map((each) => {
          // The record of a job can be damaged. Its files still take space and can go.
          const name = each.job_type ? (JOBS[each.job_type] ?? each.job_type) : 'A job whose record cannot be read';
          const owner = each.project_name ?? (each.project_id ? 'A project whose name cannot be read' : 'Project not known');
          return (
            <li key={each.job_id}>
              <div>
                <b>{owner}</b>
                <span>
                  {name}
                  {each.base_revision !== null && `, revision ${each.base_revision}`}.
                  {each.status && ` ${ENDED[each.status]}${each.finished_at ? ` ${when(each.finished_at)}` : ''}.`}
                </span>
                {each.error && <span className="muted">{each.error.message}</span>}
              </div>
              <span className="tab-num">{size(each.size_bytes)}</span>
              {each.delete_pending ? (
                <span className="warn">In use. Deleted when the studio starts again.</span>
              ) : (
                <button disabled={asked !== null} onClick={() => setAsked([each])}>
                  Delete<span className="sr"> the files of {name}, {each.project_name ?? each.project_id ?? each.job_id}</span>
                </button>
              )}
              {asked?.length === 1 && asked[0].job_id === each.job_id && question(asked, 'the files of this job')}
            </li>
          );
        })}
      </ul>
      {list.total_jobs > list.jobs.length && <p className="hint">Only the newest {list.jobs.length} are shown. Older ones follow when these are deleted.</p>}
    </details>
  );
}
