import { useEffect, useState, type KeyboardEvent } from 'react';
import type { ApiError, FindingData } from './api';
import { Generation, Jobs } from './Generation';
import { describeChange, EMPTY, findingKey, measured } from './model';
import type { ProjectState } from './useProject';

const RULES: Record<string, string> = {
  'socket-position': 'Socket position',
  'socket-angle': 'Socket angle',
  'socket-open': 'Open socket',
};
const PAGE = 25;
const TABS = [
  ['findings', 'Findings'],
  ['revisions', 'Revisions'],
  ['generation', 'Generation'],
  ['jobs', 'Jobs'],
] as const;

export function Dock({ state, selectedId, onSelect }: {
  state: ProjectState;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const [tab, setTab] = useState<(typeof TABS)[number][0]>('findings');
  const { findings } = state.shown!;
  const errors = findings.filter((f) => f.severity === 'error').length;
  const warnings = findings.length - errors;
  function onKeyDown(event: KeyboardEvent) {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    const step = event.key === 'ArrowRight' ? 1 : -1;
    const at = TABS.findIndex(([id]) => id === tab);
    const next = TABS[(at + step + TABS.length) % TABS.length][0];
    setTab(next);
    document.getElementById(`tab-${next}`)?.focus();
  }
  return (
    <section className="panel dock" aria-label="Project records">
      <header>
        <div role="tablist" aria-label="Project records" onKeyDown={onKeyDown}>
          {TABS.map(([id, name]) => (
            <button
              key={id}
              id={`tab-${id}`}
              role="tab"
              aria-selected={tab === id}
              aria-controls="dock-body"
              tabIndex={tab === id ? 0 : -1}
              onClick={() => setTab(id)}
            >
              {name}
            </button>
          ))}
        </div>
        <span className="counts" data-testid="finding-counts">
          <span className="mark error" aria-hidden="true" /> {errors} {errors === 1 ? 'error' : 'errors'}
          <span className="mark warning" aria-hidden="true" /> {warnings} {warnings === 1 ? 'warning' : 'warnings'}
        </span>
      </header>
      <div className="scroll" id="dock-body" role="tabpanel" aria-labelledby={`tab-${tab}`}>
        {tab === 'findings' && <Findings state={state} selectedId={selectedId} onSelect={onSelect} />}
        {tab === 'revisions' && <Revisions state={state} />}
        {tab === 'generation' && <Generation state={state} />}
        {tab === 'jobs' && <Jobs state={state} />}
      </div>
    </section>
  );
}

function Findings({ state, selectedId, onSelect }: {
  state: ProjectState;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const { project, findings } = state.shown!;
  const instances = (project.assembly ?? EMPTY).instances;
  const subjects = (f: FindingData) => instances.filter((i) => f.subject_ids.includes(i.instance_id));
  if (!findings.length) {
    return (
      <p className="empty">
        {instances.length
          ? 'No findings. This checks socket fit at rest only, not clearance or motion.'
          : 'Findings appear once parts are attached.'}
      </p>
    );
  }
  return (
    <table className="grid">
      <thead>
        <tr>
          <th>Severity</th>
          <th>Check</th>
          <th>Finding</th>
          <th>Measured</th>
          <th>Instances</th>
        </tr>
      </thead>
      <tbody>
        {findings.map((f) => {
          const involved = subjects(f);
          const isNew = !state.past && state.fresh.has(findingKey(f));
          return (
            <tr key={findingKey(f)} className={involved.some((i) => i.instance_id === selectedId) ? 'related' : ''}>
              <td className="severity">
                <span className={`mark ${f.severity}`} aria-hidden="true" />
                {f.severity === 'error' ? 'Error' : 'Warning'}
              </td>
              <td>{RULES[f.rule] ?? f.rule}</td>
              <td>
                {f.message}
                {isNew && <span className="new">New</span>}
              </td>
              <td className="tab-num">{measured(f)}</td>
              <td>
                {involved.map((i) => (
                  <button key={i.instance_id} className="link" onClick={() => onSelect(i.instance_id)}>
                    {i.slug}
                  </button>
                ))}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function Revisions({ state }: { state: ProjectState }) {
  const head = state.latest!.project.revision;
  const open = state.shown!.project.revision;
  const [count, setCount] = useState(PAGE);
  const [notes, setNotes] = useState<Map<number, string>>(new Map());
  const [error, setError] = useState('');
  const { revision } = state;
  const last = Math.max(0, head - count + 1);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const numbers = Array.from({ length: head - Math.max(0, last - 1) + 1 }, (_, i) => head - i);
        const loaded = new Map(
          await Promise.all(numbers.map(async (n) => [n, await revision(n)] as const)),
        );
        if (!live) return;
        const next = new Map<number, string>();
        for (let n = head; n >= last; n--) next.set(n, describeChange(loaded.get(n - 1) ?? null, loaded.get(n)!));
        setNotes(next);
        setError('');
      } catch (e) {
        if (live) setError((e as ApiError).message);
      }
    })();
    return () => void (live = false);
  }, [head, last, revision]);

  return (
    <>
      {error && <p className="form-error">Revisions could not be loaded. {error}</p>}
      <table className="grid">
        <thead>
          <tr>
            <th className="num">Revision</th>
            <th>Change</th>
            <th>
              <span className="sr">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: head - last + 1 }, (_, i) => head - i).map((n) => (
            <tr key={n} className={n === open ? 'related' : ''}>
              <td className="num">{n}</td>
              <td>{notes.get(n) ?? <span className="muted">Loading</span>}</td>
              <td className="num">
                {n === open ? (
                  <span className="muted">Shown</span>
                ) : (
                  <button className="link" onClick={() => void state.view(n)}>
                    {n === head ? 'Return to latest' : 'View'}
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {last > 0 && (
        <button className="more" onClick={() => setCount((c) => c + PAGE)}>
          Show older revisions
        </button>
      )}
    </>
  );
}
