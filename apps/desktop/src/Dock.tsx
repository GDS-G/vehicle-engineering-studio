import { useEffect, useState, type KeyboardEvent } from 'react';
import { api, type ApiError, type FindingData } from './api';
import type { RevisionSummary } from './contracts.gen';
import { Generation } from './Generation';
import { Jobs } from './Jobs';
import { concerns, describeChange, EMPTY, findingKey, measured, when } from './model';
import { BuildPanel, type Compare } from './BuildPanel';
import type { BuildState } from './useBuild';
import type { ExportState } from './useExport';
import { useJobs } from './useJobs';
import { usePolled } from './usePolled';
import type { ProjectState } from './useProject';

const RULES: Record<string, string> = {
  'socket-position': 'Socket position',
  'socket-angle': 'Socket angle',
  'socket-open': 'Open socket',
  'artifact-missing': 'Missing file',
};
const COMMANDS: Record<string, string> = {
  create_project: 'Create project',
  set_vehicle_spec: 'Set specification',
  create_checkpoint: 'Create checkpoint',
  define_material: 'Define material',
  define_part: 'Define part',
  attach_component: 'Attach or move',
  detach_component: 'Detach',
  define_joint: 'Define joint',
  connect_sockets: 'Connect sockets',
  disconnect_sockets: 'Disconnect sockets',
  remove_joint: 'Remove joint',
  define_outline: 'Save outline',
  remove_outline: 'Remove outline',
  define_node: 'Define step',
  remove_node: 'Remove step',
  rollback: 'Roll back',
};
const PAGE = 25;
const TABS = [
  ['findings', 'Findings'],
  ['revisions', 'Revisions'],
  ['generation', 'Generation'],
  ['build', 'Build'],
  ['jobs', 'Jobs'],
] as const;
export type Tab = (typeof TABS)[number][0];

export function Dock({ tab, setTab, state, selectedId, onSelect, onPlaced, exports, build, unsaved, onField, compare }: {
  tab: Tab;
  setTab: (tab: Tab) => void;
  state: ProjectState;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onPlaced: () => void;
  exports: ExportState;
  build: BuildState;
  unsaved: number;
  onField: (field: string) => void;
  compare: Compare;
}) {
  const form = useJobs(state);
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
        <span className="counts" data-testid="finding-counts" title="Findings in the project. Those of a build stand in the Build tab.">
          Project: <span className="mark error" aria-hidden="true" /> {errors} {errors === 1 ? 'error' : 'errors'}
          <span className="mark warning" aria-hidden="true" /> {warnings} {warnings === 1 ? 'warning' : 'warnings'}
        </span>
      </header>
      <div className="scroll" id="dock-body" role="tabpanel" aria-labelledby={`tab-${tab}`}>
        {tab === 'findings' && <Findings state={state} selectedId={selectedId} onSelect={onSelect} />}
        {tab === 'revisions' && <Revisions state={state} />}
        {tab === 'generation' && <Generation state={state} />}
        {tab === 'build' && <BuildPanel {...{ state, build, selectedId, onSelect, unsaved, onField, compare }} />}
        {tab === 'jobs' && <Jobs state={state} form={form} onPlaced={onPlaced} exports={exports} files={build} />}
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
  const subjects = (f: FindingData) => instances.filter((i) => concerns(f, i));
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
  const { project } = state.latest!;
  const id = project.project_id;
  const open = state.shown!.project.revision;
  const [count, setCount] = useState(PAGE);
  const [notes, setNotes] = useState<Map<number, string>>(new Map());
  const [noteError, setNoteError] = useState('');
  const { revision, refresh } = state;
  const { data, error } = usePolled(() => api.revisions(id, count), `${id}/${count}`);
  // Asking for more must not empty the list while the longer answer loads.
  const [rows, setRows] = useState<RevisionSummary[] | null>(null);
  useEffect(() => {
    if (data) setRows(data);
  }, [data]);

  // Another client can save while this is open. Each poll tries again if the refresh failed.
  const head = data?.[0]?.revision ?? 0;
  useEffect(() => {
    if (head > project.revision) void refresh();
  }, [data, head, project.revision, refresh]);

  const newest = rows?.[0]?.revision ?? -1;
  const oldest = rows?.[rows.length - 1]?.revision ?? 0;
  useEffect(() => {
    let live = true;
    (async () => {
      // Each description compares a revision with the one before it.
      const first = Math.max(0, oldest - 1);
      const numbers = Array.from({ length: newest - first + 1 }, (_, i) => first + i);
      try {
        const loaded = new Map(
          await Promise.all(numbers.map(async (n) => [n, await revision(n)] as const)),
        );
        if (!live) return;
        const next = new Map<number, string>();
        for (let n = oldest; n <= newest; n++) next.set(n, describeChange(loaded.get(n - 1) ?? null, loaded.get(n)!));
        setNotes(next);
        setNoteError('');
      } catch (e) {
        if (live) setNoteError((e as ApiError).message);
      }
    })();
    return () => void (live = false);
  }, [newest, oldest, revision]);

  if (!rows) {
    return error ? (
      <p className="form-error">Revisions could not be loaded. {error}</p>
    ) : (
      <p className="empty">Loading revisions</p>
    );
  }
  return (
    <>
      {error && <p className="form-error">Newer revisions could not be loaded. {error}</p>}
      {noteError && <p className="form-error">Changes could not be described. {noteError}</p>}
      <table className="grid">
        <thead>
          <tr>
            <th className="num">Revision</th>
            <th>Saved</th>
            <th>Command</th>
            <th>Change</th>
            <th>
              <span className="sr">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ revision: n, operation, created_at }) => (
            <tr key={n} className={n === open ? 'related' : ''}>
              <td className="num">{n}</td>
              <td className="tab-num nowrap">
                {created_at ? when(created_at) : <span className="muted">Not recorded</span>}
              </td>
              <td className="nowrap">
                {operation ? (COMMANDS[operation] ?? operation) : <span className="muted">Not recorded</span>}
              </td>
              <td>{notes.get(n) ?? <span className="muted">{noteError ? 'Unknown' : 'Loading'}</span>}</td>
              <td className="num nowrap">
                {n === open ? (
                  <span className="muted">Shown</span>
                ) : (
                  <button className="link" onClick={() => void state.view(n)}>
                    {n === project.revision ? 'Return to latest' : 'View'}
                    <span className="sr">{n === project.revision ? '' : ` revision ${n}`}</span>
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {oldest > 0 && (
        <button className="more" onClick={() => setCount((c) => c + PAGE)}>
          Show older revisions
        </button>
      )}
    </>
  );
}
