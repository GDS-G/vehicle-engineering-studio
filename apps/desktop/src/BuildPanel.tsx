// Starts a vehicle build and shows what came out of it, part by part.
import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode, type RefObject } from 'react';
import { api, type ApiError, type Full, type JobData } from './api';
import type { AddedConcern, Outline, OutlineDrawing } from './contracts.gen';
import { cutOut, frameOf, framePixels, type Drawing, type FixedView, type Frame } from './drawing';
import { Mark, stoppedAt } from './Jobs';
import { number, when } from './model';
import type { Shapes } from './exported';
import { absentFrom, asSentence, filesOf, progressOf, readConcern, readReport, resultOf, useQuickCheck, verdict, BUILD, type BuildState, type Check, type Concern, type Item, type Lists, type Report, type Result, type RulesUsed } from './useBuild';
import { RulesReport } from './RulesReport';
import type { StudioScene } from './scene';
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

/** Why a build failed, and what is left of it. A build that its limit stops keeps nothing, not even its finished parts. */
const failure = (job: JobData) =>
  job.error?.code === 'timeout'
    ? `${stoppedAt(job)}. The parts it had finished were not kept, so there is no result.`
    : `${(job.error?.message ?? 'The service gives no reason').replace(/\.$/, '')}. There is no result.`;
const ENDED: Partial<Record<JobData['status'], string>> = { succeeded: 'is finished', failed: 'failed', cancelled: 'was cancelled' };
/** Whether the view can show a build. */
const hasModel = (job: JobData, report: Report) => job.artifacts.some((a) => a.name === (report.files.glb ?? 'vehicle.glb'));

/** What the window can show beside a concern. */
export type Compare = {
  drawings: Partial<Record<FixedView, Drawing>>;
  /** Pictures that outlines were traced on, and where they lay then. */
  traced: OutlineDrawing[];
  scene: RefObject<StudioScene | null>;
  /** Turn the view to the place of a concern and mark it. */
  goTo: (id: number, view: FixedView | null, box: number[] | null, part: string | null) => void;
  /** The concern whose place is marked. */
  marked: number | null;
  unmark: () => void;
};
type Props = {
  compare: Compare;
  state: ProjectState;
  build: BuildState;
  selectedId: string | null;
  onSelect: (id: string) => void;
  /** How many outlines and sizes are not saved. A build uses only what is saved. */
  unsaved: number;
  /** Goes to the input of a field. Returns whether there is one. */
  onField: (field: string) => void;
};

export function BuildPanel({ compare, state, build, selectedId, onSelect, unsaved, onField }: Props) {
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

  const before = type?.available && (
    <section key="before" aria-label="Before a build">
      <p className="hint" role="status">
        {build.checking
          ? `Checking revision ${project.revision}`
          : build.quickError
            ? `The quick check did not work. ${build.quickError}`
            : quick &&
              (quick.buildable === false
                ? `Revision ${project.revision} cannot be built yet.`
                : quick.lists.missing.length || quick.lists.left_out.length || quick.folder
                  ? `Revision ${project.revision} can be built, but its plan is not complete. ${quick.later}`
                  : `${quick.buildable ? 'The plan is complete.' : 'Nothing missing was found.'} ${quick.later}`)}
      </p>
      {quick?.folder && <p className="warn">{quick.folder}</p>}
      {quick && <Items lists={quick.lists} onField={onField} />}
    </section>
  );
  /** Comes first when it is about the revision that the window shows. */
  const result = job && (
    <section key="result" aria-label="Build result">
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
            <Mark kind="error">Failed.</Mark> {failure(job)}
          </span>
        )}
      </div>
      {job.base_revision !== project.revision && (
        <p className="warn">The project is at revision {project.revision}, so this build does not show its latest state.</p>
      )}
      {job.status === 'succeeded' && (
        <BuildResult key={job.job_id} state={state} jobs={data ?? []} reload={reload} outlines={project.outlines ?? []} compare={compare} job={job} build={build} selectedId={selectedId} onSelect={onSelect} onField={onField} />
      )}
    </section>
  );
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
      {error && <p className="form-error">Builds could not be loaded. {error}</p>}
      {cancelError && (
        <p className="form-error" role="alert">
          {cancelError}
        </p>
      )}
      {job?.base_revision === project.revision ? [result, before] : [before, result]}
      {data && !job && <p className="empty">No builds yet.</p>}
    </div>
  );
}

/**
 * Tells once how a build ended that this window saw running, whatever the view shows. A finished vehicle appears by
 * itself in the view that waits for it. Returns the jobs of the project.
 */
export function useBuildEnd(projectId: string, state: ProjectState, build: BuildState, awaited: boolean): JobData[] | null {
  const { data } = usePolled(() => api.jobs(projectId), `${projectId}/${BUILD}`);
  const running = useRef(new Set<string>());
  const revision = state.latest?.project.revision;
  useEffect(() => {
    for (const job of data ?? []) {
      if (job.job_type !== BUILD) continue;
      if (active(job)) running.current.add(job.job_id);
      else if (running.current.delete(job.job_id)) {
        const drawable = job.status === 'succeeded' && hasModel(job, readReport(job.report));
        if (awaited && drawable && job.base_revision === revision) void build.show(job);
        else {
          const text = `The build of revision ${job.base_revision} ${ENDED[job.status] ?? 'has ended'}.`;
          state.setNotice({ text: drawable ? `${text} The Build tab shows it.` : text, bad: job.status === 'failed' });
        }
      }
    }
    // eslint-disable-next-line -- only a new list can end a build
  }, [data]);
  return data;
}

/** In the empty view: how the build of this revision goes. The finished vehicle then takes its place. */
export function NextBuild({ revision, jobs, build, onBuild }: { revision: number; jobs: JobData[] | null; build: BuildState; onBuild: () => void }) {
  const job = jobs?.find((j) => j.job_type === BUILD && j.base_revision === revision);
  const report = job?.status === 'succeeded' ? readReport(job.report) : null;
  const drawable = Boolean(job && report && hasModel(job, report));
  if (job && report) {
    return (
      <>
        <h2>{absentFrom(report).length ? 'The build is not complete' : 'The vehicle is built'}</h2>
        <p>
          Revision {revision}, PRELIMINARY TEST. {verdict(job, report).words}
          {!drawable && ' This build has no 3D model to show. The Build tab says what came out of it.'}
        </p>
        <div className="actions">
          {drawable && (
            <button className="primary" disabled={build.loading === job.job_id} onClick={() => void build.show(job)}>
              Show the vehicle
            </button>
          )}
          <button className={drawable ? undefined : 'primary'} onClick={onBuild}>
            Go to Build
          </button>
        </div>
      </>
    );
  }
  if (job?.status === 'failed') {
    return (
      <>
        <h2>The build failed</h2>
        <p>
          <Mark kind="error">{`Revision ${revision}.`}</Mark> {failure(job)}
        </p>
        <button className="primary" onClick={onBuild}>
          Go to Build
        </button>
      </>
    );
  }
  const running = job && active(job);
  return (
    <>
      <h2>{running ? 'The vehicle is being built' : 'Next: build the vehicle'}</h2>
      <p>
        {running
          ? `${progressOf(job)}. This takes several minutes, on a slow computer up to an hour. The finished vehicle appears here.`
          : 'The Build tab says what is still missing, and builds the vehicle body.'}
      </p>
      <button className={running ? undefined : 'primary'} onClick={onBuild}>
        Go to Build
      </button>
    </>
  );
}

function BuildResult({ state, jobs, reload, outlines, compare, job, build, selectedId, onSelect, onField }: Pick<Props, 'state' | 'compare' | 'build' | 'selectedId' | 'onSelect' | 'onField'> & { job: JobData; jobs: JobData[]; reload: () => void; outlines: Outline[] }) {
  const report = readReport(job.report);
  const { result, words } = verdict(job, report);
  /** Left out checks that belong to no part, or that no part counts. */
  const others = (report.shortened.checks ?? 0) - report.parts.reduce((sum, p) => sum + p.more, 0);
  const files = filesOf(job, report);
  const shown = build.opened?.jobId === job.job_id;
  const hasShapes = hasModel(job, report);
  const absent = absentFrom(report);
  const made = report.parts.filter((p) => p.built).map((p) => p.title);
  /** Rules that nobody could check, because a part is missing. */
  const [held, setHeld] = useState<string[]>([]);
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
      {absent.length > 0 && (
        <section aria-label="Missing parts" className="build-more">
          <h4>Missing parts</h4>
          <ul>
            {absent.map((part, i) => (
              <li key={i}>
                <b>{part.title}</b>
                {`: ${asSentence(part.message)}`}
              </li>
            ))}
          </ul>
          <p>{made.length ? `Finished: ${made.join(', ')}.` : 'No part was finished.'}</p>
          {held.length > 0 ? (
            <>
              <p>
                Because of this, {held.length === 1 ? 'one build rule was' : `${held.length} build rules were`} not checked, or not fully. {held.length === 1 ? 'It does' : 'They do'} not count as met:
              </p>
              <ul className="columns" aria-label="Rules that were not checked">
                {held.map((name) => (
                  <li key={name}>{name}</li>
                ))}
              </ul>
            </>
          ) : (
            <p>What needs a missing part cannot be checked. Fewer faults here do not mean a better vehicle.</p>
          )}
        </section>
      )}
      <Items lists={report.lists} shortened={report.shortened} names={['missing', 'left_out']} onField={onField} />
      <RulesUsedBy rules={report.rules} />
      <Concerns concerns={report.concerns} build={shown ? build : null} compare={compare} onField={onField} />
      <Shortened by={report.shortened.concerns} what="quality concerns" />
      <FromAi key={`ai ${job.job_id}`} jobId={job.job_id} build={shown ? build : null} compare={compare} onField={onField} />
      <RulesReport key={job.job_id} state={state} built={job} build={report} onHeld={setHeld} jobs={jobs} reload={reload} shapes={shown ? build.opened!.shapes : null} compare={compare} />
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
                  {part.message && !saidIn(part.message, part.checks) && <p>{part.message}</p>}
                  {(part.checks.length > 0 || !(part.message || part.more)) && <Checks checks={part.checks} />}
                  <Shortened by={part.more} what="checks" />
                </td>
                <td>{part.depth ?? <span className="muted">Not known</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {(report.checks.length > 0 || others > 0) && (
        <section aria-label="Checks of the whole vehicle" className="build-more">
          <h4>Whole vehicle</h4>
          {report.checks.length > 0 && <Checks checks={report.checks} />}
          <Shortened by={others} what="checks" />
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
            {report.views.map((v, i) => (
              <tr key={i}>
                <td>{[VIEW[v.view] ?? v.view, outlines.find((o) => o.outline_id === v.outline && o.slug !== v.view)?.slug].filter(Boolean).join(', ')}</td>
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
      <Items lists={report.lists} shortened={report.shortened} names={['conflicts', 'assumptions', 'changed']} onField={onField} />
    </>
  );
}

/** Whether the checks below already say all of a message. */
const saidIn = (message: string, checks: Check[]) =>
  !checks.reduce((rest, c) => rest.replace(c.sentence, ''), message).replace(/[.\s]/g, '');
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

const SIDE: Record<NonNullable<Concern['view']>, [FixedView, FixedView?]> = {
  side: ['left', 'right'],
  plan: ['top', 'under'],
  front: ['front'],
  rear: ['rear'],
};
/** Where a place is, for a list that must also be readable without pictures. */
const placeOf = (box: number[]) =>
  `${['X', 'Y', 'Z'].map((axis, i) => `${axis} ${number(box[i], 0)} to ${number(box[i + 3], 0)}`).join(', ')} mm`;
const KINDS = { unclear: 'Unclear in the drawing', design: 'Design notes' } as const;

function Concerns({ concerns, build, compare, onField }: {
  concerns: Concern[];
  /** null while the 3D view does not show this build. */
  build: BuildState | null;
  compare: Compare;
  onField: (field: string) => void;
}) {
  const shapes = build?.opened?.shapes;
  const shared = { shapes, compare, onField };
  return (Object.keys(KINDS) as Concern['kind'][]).map((kind) => {
    const some = concerns.filter((c) => c.kind === kind);
    if (!some.length) return null;
    return (
      <section key={kind} aria-label={KINDS[kind]} className="build-more">
        <h4>
          {KINDS[kind]} ({some.length})
        </h4>
        <ul className="concerns">
          {some.map((c) => (
            <ConcernEntry key={c.id} concern={c} {...shared} />
          ))}
        </ul>
      </section>
    );
  });
}

/** Which build rules the build followed. What it does not say, or what cannot be read, never looks like "none". */
function RulesUsedBy({ rules: { used, notFollowed, damaged, notShown } }: { rules: RulesUsed }) {
  return (
    <>
      <p className="hint">
        {!used
          ? 'This build does not say which build rules it followed.'
          : !used.length
            ? `This build followed no build rule${notShown ? ' that can be named here' : ''}.`
            : `This build followed ${used.length === 1 ? 'rule' : 'the rules'} ${used.join(', ')}. Whether the parts meet them is in the check of the build rules.`}
        {used && !notFollowed && ' It does not say which rules it did not follow.'}
      </p>
      {damaged > 0 && (
        <p className="warn">
          {damaged === 1 ? '1 build rule was damaged, so this build did not get it.' : `${damaged} build rules were damaged, so this build did not get them.`}
        </p>
      )}
      {notShown > 0 && <p className="warn">What this build says about {notShown === 1 ? '1 more rule' : `${notShown} more rules`} cannot be shown.</p>}
      {notFollowed && notFollowed.length > 0 && (
        <section aria-label="Rules that this build did not follow" className="build-more">
          <h4>Rules that this build did not follow</h4>
          <ul>
            {[...new Set(notFollowed.map(({ reason }) => reason))].map((reason) => (
              <li key={reason}>
                {(reason ?? 'The build gives no reason').replace(/\.?$/, ':')} <b>{notFollowed.filter((each) => each.reason === reason).map(({ rule }) => rule).join(', ')}</b>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

/** One quality concern, with what a person can do about it as `children`. */
function ConcernEntry({ concern: c, shapes, compare, onField, children }: {
  concern: Concern;
  shapes: Shapes | undefined;
  compare: Compare;
  onField: (field: string) => void;
  children?: ReactNode;
}) {
  const part = c.part && shapes?.has(c.part) ? c.part : null;
  const lines = [
    [c.kind === 'design' ? 'What was found' : 'What was unclear', c.unclear],
    ['What was assumed', c.assumed],
    ['Size', c.value],
    ['What could settle it', c.settle],
    ['Place', c.box && placeOf(c.box)],
  ].filter(([, words]) => words);
  return (
    <li>
      {(c.box || c.sha256) && <Pictures concern={c} shapes={shapes} compare={compare} />}
      <div>
        <b>{c.title}</b>
        {c.part && <span className="muted"> {c.part}</span>}
        <dl>
          {lines.map(([name, words]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{words}</dd>
            </div>
          ))}
        </dl>
        {shapes && (c.box || part) && (
          <button className="link" onClick={() => compare.goTo(c.id, c.view && SIDE[c.view][0], c.box, part)}>
            Show the place<span className="sr"> of: {c.title}</span>
          </button>
        )}
        {shapes && compare.marked === c.id && (
          <button className="link" onClick={compare.unmark}>
            Remove the mark<span className="sr"> of: {c.title}</span>
          </button>
        )}
        {c.field && canGo(c.field) && (
          <button className="link" onClick={() => onField(c.field!)}>
            Go to input<span className="sr"> for: {c.title}</span>
          </button>
        )}
        {children}
      </div>
    </li>
  );
}

const AI_MARKS = 500_000; // Between the marks of the report and those of the build rules.
const AI_READ_MS = 5000;

/** What an AI client noted about this build. It stays apart from what the studio found, and only a person closes it. */
function FromAi({ jobId, build, compare, onField }: { jobId: string; build: BuildState | null; compare: Compare; onField: (field: string) => void }) {
  const [added, setAdded] = useState<Full<AddedConcern>[]>([]);
  const [unreadable, setUnreadable] = useState(0);
  const [lost, setLost] = useState('');
  const [asked, setAsked] = useState<string | null>(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const latest = useRef(0);
  /** The same request keeps its key until it is answered. */
  const keys = useRef(new Map<string, string>());
  const load = useCallback(async () => {
    const request = ++latest.current;
    try {
      const next = await api.concerns(jobId);
      if (request !== latest.current) return;
      setAdded(next.added);
      setUnreadable(next.added_unreadable);
      setLost('');
    } catch (e) {
      // What was read stays, and the next try comes soon.
      if (request === latest.current) setLost((e as ApiError).message);
    }
  }, [jobId]);
  useEffect(() => {
    void load();
    const timer = setInterval(() => document.hidden || void load(), AI_READ_MS);
    return () => {
      latest.current = -1;
      clearInterval(timer);
    };
  }, [load]);
  async function close(event: FormEvent, { version, concern }: Full<AddedConcern>) {
    event.preventDefault();
    if (busy) return;
    const change = { expected_version: version, reason: reason.trim() || null };
    const content = JSON.stringify([concern.id, change]);
    const key = keys.current.get(content) ?? crypto.randomUUID();
    keys.current.set(content, key);
    setBusy(true);
    setError('');
    try {
      await api.closeConcern(jobId, concern.id, { ...change, idempotency_key: key });
      setAsked(null);
    } catch (e) {
      const { status, message } = e as ApiError;
      setError(status === 0 ? `No answer arrived. ${message} Try the same again.` : `It was not closed. ${message}`);
    }
    await load();
    setBusy(false);
  }
  const all = added.map((a, i) => ({ ...a, shown: readConcern(a.concern, AI_MARKS + i) }));
  const [open, closed] = [all.filter((a) => a.state === 'open'), all.filter((a) => a.state !== 'open')];
  if (!all.length && !unreadable && !lost) return null;
  return (
    <section aria-label="Noted by an AI" className="build-more from-ai">
      <h4>Noted by an AI{(all.length > 0 || !lost) && ` (${open.length})`}</h4>
      {lost && (
        <p className="warn">
          {all.length ? 'Newer notes of an AI could not be read' : 'Whether an AI noted anything could not be read'}. {lost.replace(/\.?$/, '.')} The studio tries again.
        </p>
      )}
      {(all.length > 0 || unreadable > 0) && <p className="hint">An AI client wrote these. The studio did not check them. They stay until you close them.</p>}
      {unreadable > 0 && <p className="warn">{unreadable} more cannot be read.</p>}
      {open.length > 0 && (
        <ul className="concerns">
          {open.map((a) => (
            <ConcernEntry key={a.concern.id} concern={a.shown} shapes={build?.opened?.shapes} compare={compare} onField={onField}>
              <span className="muted">From an AI, {when(a.added_at)}. </span>
              {asked !== a.concern.id ? (
                <button
                  className="link"
                  disabled={busy}
                  onClick={() => {
                    setAsked(a.concern.id);
                    setReason('');
                    setError('');
                  }}
                >
                  Close<span className="sr"> the note: {a.shown.title}</span>
                </button>
              ) : (
                <form onSubmit={(e) => void close(e, a)} aria-label={`Close: ${a.shown.title}`}>
                  <label>
                    Why (you can leave this empty)
                    <input value={reason} autoFocus autoComplete="off" maxLength={2000} onChange={(e) => setReason(e.target.value)} />
                  </label>
                  <button disabled={busy}>Close it</button>
                  <button type="button" disabled={busy} onClick={() => setAsked(null)}>
                    Keep open
                  </button>
                  {error && <p className="form-error" role="alert">{error}</p>}
                </form>
              )}
            </ConcernEntry>
          ))}
        </ul>
      )}
      {closed.length > 0 && (
        <details>
          <summary>Closed ({closed.length})</summary>
          <ul className="findings">
            {closed.map((a) => (
              <li key={a.concern.id}>
                <span>
                  <b>{a.shown.title}.</b> {a.reason && `${a.reason.replace(/\.?$/, '.')} `}
                  {a.closed_at && <span className="muted">Closed {when(a.closed_at)}.</span>}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

const PICTURE = { width: 480, height: 320 };

/**
 * The place in the drawing and in the model. When the report gives the part of the drawing itself, that part is
 * shown. Otherwise both show the same millimetres at one scale.
 */
function Pictures({ concern: { view: seen, box, sha256, pixels }, shapes, compare }: {
  concern: Concern;
  shapes: Shapes | undefined;
  compare: Compare;
}) {
  const { drawings, traced, scene } = compare;
  const view = seen ?? 'side';
  const sides = SIDE[view].flatMap((each) => each ?? []);
  // Where a picture lay while its outline was traced counts more than where it lies now.
  const known = traced.filter((t) => sides.includes(t.view) && (!sha256 || t.sha256 === sha256));
  const wanted = sha256 ? [sha256] : known.map((t) => t.sha256);
  const usable = sides.filter((each) => drawings[each] && (!wanted.length || wanted.includes(drawings[each].sha256)));
  const side = usable.find((each) => drawings[each]!.scaled && drawings[each]!.placed) ?? usable[0];
  const loaded = side && drawings[side];
  /** The picture that the report names, in whatever view it was loaded. It needs no scale or position. */
  const named = sha256 !== null && (pixels || !box) ? Object.values(drawings).find((d) => d.sha256 === sha256) : undefined;
  const lay = known.find((t) => t.view === side && t.sha256 === loaded?.sha256);
  const drawing =
    loaded && lay ? { ...loaded, scale: lay.mm_per_pixel, at: lay.position_mm, turns: lay.quarter_turns ?? 0 } : loaded?.scaled && loaded.placed ? loaded : undefined;
  const from = side ?? sides[0];
  const { width, height } = PICTURE;
  const at = box && frameOf(from, box, width / height);
  /** Nothing of the place is in the picture, for example because it was cropped since. */
  const outside = named && pixels !== null && (pixels[2] <= 0 || pixels[3] <= 0 || pixels[0] >= named.width || pixels[1] >= named.height);
  const part = named && framePixels(named, pixels ?? [0, 0, named.width, named.height], width / height);
  const sheet = outside ? undefined : (part?.sheet ?? (at ? drawing : undefined));
  const [left, right] = [useRef<HTMLCanvasElement>(null), useRef<HTMLCanvasElement>(null)];
  const place = `${from} ${box}`; // The report is read again at each poll, so the box is a new array.
  useEffect(() => {
    const where = part ?? at;
    if (!sheet || !where || !left.current) return;
    blank(left.current);
    cutOut(sheet, where.frame, left.current);
    outline(left.current, where);
  }, [place, String(pixels), sheet?.image, sheet?.scale, sheet?.turns, String(sheet?.at)]);
  useEffect(() => {
    if (!shapes || !at || !right.current) return;
    scene.current?.picture(from, at.frame, right.current);
    outline(right.current, at);
  }, [place, shapes, scene]);
  const name = VIEW[view].toLowerCase();
  return (
    <div className="pictures">
      <figure>
        {sheet ? (
          <canvas ref={left} {...PICTURE} role="img" aria-label={seen || !sha256 ? `The place in the ${name} drawing` : 'The place in the drawing'} />
        ) : (
          <p>
            {outside
              ? 'The place lies outside this drawing.'
              : loaded
                ? 'Set the scale and position of the drawing to compare.'
                : sha256 && !traced.some((t) => t.sha256 === sha256)
                  ? 'The drawing that was used is not in this project. Load it to compare.'
                  : wanted.length
                    ? 'Load the drawing that was used to compare.'
                    : `Load a ${name} drawing to compare.`}
          </p>
        )}
        <figcaption>Drawing{seen || !sha256 ? `, ${name}` : ''}</figcaption>
      </figure>
      {box && (
        <figure>
          {shapes ? (
            <canvas ref={right} {...PICTURE} role="img" aria-label={`The place in the model, ${name}`} />
          ) : (
            <p>Show the build in the view to compare.</p>
          )}
          <figcaption>Model, {name}</figcaption>
        </figure>
      )}
    </div>
  );
}
function blank(canvas: HTMLCanvasElement) {
  const ink = canvas.getContext('2d')!;
  ink.fillStyle = '#fff';
  ink.fillRect(0, 0, canvas.width, canvas.height);
}
/** Mark the place itself, so that both pictures show where to look. */
function outline(canvas: HTMLCanvasElement, { box, frame }: { box: Frame; frame: Frame }) {
  const ink = canvas.getContext('2d')!;
  const scale = canvas.width / (frame.high[0] - frame.low[0]);
  ink.strokeStyle = '#b36b00';
  ink.lineWidth = 3;
  ink.strokeRect(
    ...([(box.low[0] - frame.low[0]) * scale, (frame.high[1] - box.high[1]) * scale] as const),
    ...([(box.high[0] - box.low[0]) * scale, (box.high[1] - box.low[1]) * scale] as const),
  );
}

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

type ItemsProps = { lists: Lists; shortened?: Record<string, number>; names?: (keyof Lists)[]; onField: (field: string) => void };
function Items({ lists, shortened = {}, names = Object.keys(TITLES) as (keyof Lists)[], onField }: ItemsProps) {
  return names
    .filter((name) => lists[name].length > 0 || shortened[name])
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
        <Shortened by={shortened[name]} />
      </section>
    ));
}
/** The job list holds only so much of a report. The whole one is among the files. */
function Shortened({ by, what = '' }: { by: number | undefined; what?: string }) {
  return by ? <p className="muted">{by} more {what && `${what} `}in the full report, which is among the files.</p> : null;
}
const canGo = (field: string) => /^(outline:(side|plan)|[a-z_]+_(mm|in)|construction|body_type)$/.test(field);
