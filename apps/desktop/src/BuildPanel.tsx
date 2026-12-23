// Starts a vehicle build and shows what came out of it, part by part.
import { useState } from 'react';
import { api, type ApiError, type JobData } from './api';
import { Mark } from './Jobs';
import { number, when } from './model';
import { filesOf, progressOf, readReport, resultOf, useQuickCheck, verdict, BUILD, type BuildState, type Check, type Item, type Lists, type Result } from './useBuild';
import { usePolled } from './usePolled';
import type { ProjectState } from './useProject';

const TITLES: Record<keyof Lists, string> = {
  missing: 'Missing',
  conflicts: 'Disagreements',
  left_out: 'Left out',
  assumptions: 'Assumed',
  changed: 'Changed to fit',
};
const VIEW: Record<string, string> = { side: 'Side', plan: 'Plan', front: 'Front', rear: 'Rear', top: 'Top' };
const active = (job: JobData) => job.status === 'queued' || job.status === 'running';

type Props = {
  state: ProjectState;
  build: BuildState;
  selectedId: string | null;
  onSelect: (id: string) => void;
  /** How many outlines and sizes are not saved. A build uses only what is saved. */
  unsaved: number;
  /** Goes to the input of a field. Returns whether there is one. */
  onField: (field: string) => void;
};

export function BuildPanel({ state, build, selectedId, onSelect, unsaved, onField }: Props) {
  const { project } = state.latest!;
  const { type, quick, busy, pending } = build;
  const { data, error, reload } = usePolled(() => api.jobs(project.project_id), `${project.project_id}/${BUILD}`);
  const [chosen, setChosen] = useState<string | null>(null);
  const [cancelError, setCancelError] = useState('');
  useQuickCheck(build, project.project_id, project.revision);
  const builds = (data ?? []).filter((job) => job.job_type === BUILD);
  const job = builds.find((each) => each.job_id === chosen) ?? builds[0];
  const running = builds.some((each) => active(each) && each.base_revision === project.revision);

  async function start() {
    await build.start();
    setChosen(null);
    reload();
  }
  async function cancel(id: string) {
    setCancelError('');
    try {
      await api.cancelJob(id);
    } catch (e) {
      setCancelError(`The build could not be cancelled. ${(e as ApiError).message}`);
    }
    reload();
  }

  return (
    <div className="build">
      <div className="build-start">
        <button
          className="primary"
          disabled={busy || (!pending && (!type?.available || running || quick?.buildable === false))}
          onClick={() => void start()}
        >
          {pending ? 'Check again' : `Build revision ${project.revision}`}
        </button>
        {pending ? (
          <p className="warn" role="alert">
            {build.error} The build may or may not have started. Checking again cannot start it twice.
          </p>
        ) : (
          build.error && (
            <p className="form-error" role="alert">
              {build.error}
            </p>
          )
        )}
        {build.typeError && (
          <p className="form-error">
            Whether this computer can build is not known. {build.typeError}{' '}
            <button className="link" onClick={() => void build.load()}>
              Try again
            </button>
          </p>
        )}
        {type === null && <p className="hint">This version of the service cannot build vehicles yet.</p>}
        {type && !type.available && (
          <p className="hint">This computer cannot build vehicles. {type.missing ?? 'The service gives no reason.'}</p>
        )}
        {unsaved > 0 && <p className="warn">Outlines or sizes are not saved. A build uses only what is saved.</p>}
      </div>
      {type?.available && (
        <section aria-label="Before a build">
          <p className="hint" role="status">
            {build.checking
              ? `Checking revision ${project.revision}`
              : build.quickError
                ? `The quick check did not work. ${build.quickError}`
                : quick &&
                  (quick.lists.missing.length || quick.folder
                    ? `Revision ${project.revision} ${quick.buildable === false ? 'cannot be built yet' : 'can be built, but not completely'}.`
                    : 'Nothing missing was found. Some problems show only in a build.')}
          </p>
          {quick?.folder && <p className="warn">{quick.folder}</p>}
          {quick && <Items lists={quick.lists} onField={onField} />}
        </section>
      )}
      {error && <p className="form-error">Builds could not be loaded. {error}</p>}
      {cancelError && (
        <p className="form-error" role="alert">
          {cancelError}
        </p>
      )}
      {job && (
        <section aria-label="Build result">
          <div className="build-head">
            {builds.length > 1 ? (
              <label>
                <span className="sr">Build</span>
                <select value={job.job_id} onChange={(e) => setChosen(e.target.value)}>
                  {builds.map((each) => (
                    <option key={each.job_id} value={each.job_id}>
                      Revision {each.base_revision}, {when(each.created_at)}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <h3>
                Revision {job.base_revision}, {when(job.created_at)}
              </h3>
            )}
            {active(job) && (
              <>
                <span>{job.cancel_requested ? 'Cancelling' : job.status === 'queued' ? 'Waiting to start' : progressOf(job)}</span>
                {!job.cancel_requested && <button onClick={() => void cancel(job.job_id)}>Cancel build</button>}
              </>
            )}
            {job.status === 'cancelled' && <span>Cancelled. There is no result.</span>}
            {job.status === 'failed' && (
              <span>
                <Mark kind="error">Failed.</Mark> {(job.error?.message ?? 'The service gives no reason').replace(/\.$/, '')}. There is no result.
              </span>
            )}
          </div>
          {job.base_revision !== project.revision && (
            <p className="warn">The project is at revision {project.revision}, so this build does not show its latest state.</p>
          )}
          {job.status === 'succeeded' && (
            <BuildResult job={job} build={build} selectedId={selectedId} onSelect={onSelect} onField={onField} />
          )}
        </section>
      )}
      {data && !job && <p className="empty">No builds yet.</p>}
    </div>
  );
}

function BuildResult({ job, build, selectedId, onSelect, onField }: Pick<Props, 'build' | 'selectedId' | 'onSelect' | 'onField'> & { job: JobData }) {
  const report = readReport(job.report);
  const { result, words } = verdict(job, report);
  const files = filesOf(job, report);
  const shown = build.opened?.jobId === job.job_id;
  const hasShapes = files.some((f) => f.name === (report.files.glb ?? 'vehicle.glb'));
  return (
    <>
      <div className="build-head">
        <b className="preliminary">PRELIMINARY TEST</b>
        <span className="severity">{result === 'pass' ? words : <Mark kind={result === 'fail' ? 'error' : 'warning'}>{words}</Mark>}</span>
        {hasShapes ? (
          <button disabled={build.loading !== null} onClick={() => (shown ? build.close() : void build.show(job))}>
            {build.loading === job.job_id ? 'Loading' : shown ? 'Show project' : 'Show in view'}
          </button>
        ) : (
          <span className="hint">It has no 3D model.</span>
        )}
      </div>
      {files.length > 0 && (
        <ul className="build-files" aria-label="Files">
          {files.map(({ name, label }) => (
            <li key={name}>
              <button className="link" disabled={build.saving !== null} onClick={() => void build.saveFile(job, name)} title={name}>
                {build.saving === `${job.job_id}/${name}` ? 'Saving' : 'Save'} {label}
              </button>
            </li>
          ))}
        </ul>
      )}
      {report.parts.length > 0 && (
        <table className="grid" aria-label="Built parts">
          <thead>
            <tr>
              <th>Part</th>
              <th>Result</th>
              <th>Checks</th>
              <th>Depth from</th>
            </tr>
          </thead>
          <tbody>
            {report.parts.map((part, i) => (
              <tr key={i} className={shown && part.name === selectedId ? 'related' : ''}>
                <td>
                  {shown && build.opened!.shapes.has(part.name) ? (
                    <button className="link" onClick={() => onSelect(part.name)}>
                      {part.title}
                    </button>
                  ) : (
                    part.title
                  )}
                </td>
                <td className="severity">{part.built === false ? <Mark kind="error">Not built</Mark> : <PartResult result={resultOf(part)} />}</td>
                <td>
                  {part.message && <p>{part.message}</p>}
                  {(part.checks.length > 0 || !part.message) && <Checks checks={part.checks} />}
                </td>
                <td>{part.depth ?? <span className="muted">Not known</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {report.checks.length > 0 && (
        <section aria-label="Checks of the whole vehicle" className="build-more">
          <h4>Whole vehicle</h4>
          <Checks checks={report.checks} />
        </section>
      )}
      {report.views.length > 0 && (
        <table className="grid" aria-label="Difference from the drawings">
          <thead>
            <tr>
              <th>View</th>
              <th className="num">Average difference</th>
              <th className="num">Largest difference</th>
              <th className="num">Overlap</th>
              <th>Places</th>
            </tr>
          </thead>
          <tbody>
            {report.views.map((v) => (
              <tr key={v.view}>
                <td>{VIEW[v.view] ?? v.view}</td>
                <td className="num">{measured(v.average, ' mm')}</td>
                <td className="num">{measured(v.largest, ' mm')}</td>
                <td className="num">{measured(v.overlap === null ? null : v.overlap * 100, ' %')}</td>
                <td>
                  {v.places === null ? <NotMeasured /> : v.places}
                  {v.notMeasured !== null && v.notMeasured > 0 && `, ${v.notMeasured} not measured`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <Items lists={report.lists} onField={onField} />
    </>
  );
}

const NotMeasured = () => <span className="muted">Not measured</span>;
const measured = (value: number | null, unit: string) => (value === null ? <NotMeasured /> : `${number(value, 1)}${unit}`);

const PartResult = ({ result }: { result: Result | null }) =>
  result === 'pass' ? (
    'Checks passed'
  ) : result === 'fail' ? (
    <Mark kind="error">Check failed</Mark>
  ) : (
    <Mark kind="warning">{result ? 'Not complete' : 'Not checked'}</Mark>
  );

/** Failed checks first. Passed ones are only counted until somebody opens them. */
function Checks({ checks }: { checks: Check[] }) {
  const passed = checks.filter((c) => c.result === 'pass');
  const others = [...checks.filter((c) => c.result === 'fail'), ...checks.filter((c) => c.result === 'not_measured')];
  const line = (c: Check, i: number) => (
    <li key={i}>
      {c.result !== 'pass' && <b>{c.result === 'fail' ? 'Failed: ' : 'Not measured: '}</b>}
      {c.sentence}
      {c.numbers && <span className="muted"> ({c.numbers})</span>}
    </li>
  );
  if (!checks.length) return <span className="muted">None</span>;
  return (
    <>
      {others.length > 0 && <ul>{others.map(line)}</ul>}
      {passed.length > 0 && (
        <details>
          <summary>{passed.length} passed</summary>
          <ul>{passed.map(line)}</ul>
        </details>
      )}
    </>
  );
}

function Items({ lists, onField }: { lists: Lists; onField: (field: string) => void }) {
  return (Object.keys(TITLES) as (keyof Lists)[])
    .filter((name) => lists[name].length > 0)
    .map((name) => (
      <section key={name} aria-label={TITLES[name]} className="build-more">
        <h4>{TITLES[name]}</h4>
        <ul>
          {lists[name].map((item: Item, i) => (
            <li key={i}>
              {item.part && <span className="muted">{item.part}: </span>}
              {item.sentence}{' '}
              {item.field && canGo(item.field) && (
                <button className="link" onClick={() => onField(item.field!)}>
                  Go to input
                  <span className="sr"> for: {item.sentence}</span>
                </button>
              )}
            </li>
          ))}
        </ul>
      </section>
    ));
}
const canGo = (field: string) => /^(outline:(side|plan)|[a-z_]+_(mm|in)|construction|body_type)$/.test(field);
