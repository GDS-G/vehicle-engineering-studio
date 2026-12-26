import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { api, type ApiError } from './api';
import { BuildRules } from './BuildRules';
import type { ProjectSummary } from './contracts.gen';
import { FirstSteps } from './FirstSteps';
import { KeptFiles } from './KeptFiles';
import { recentIds, remember } from './recent';
import { Settings } from './Settings';

const PAGE = 100;

/** Projects opened here come first, newest first. The rest follow by name. */
function inOrder(projects: ProjectSummary[]): ProjectSummary[] {
  const recent = new Map(recentIds().map((id, i) => [id, i]));
  const rank = (p: ProjectSummary) => recent.get(p.project_id) ?? recent.size;
  const label = (p: ProjectSummary) => p.name ?? p.project_id;
  return [...projects].sort(
    (a, b) => rank(a) - rank(b) || label(a).localeCompare(label(b), undefined, { numeric: true }),
  );
}

export function ProjectBrowser({ onOpen }: { onOpen: (id: string) => void }) {
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [listError, setListError] = useState('');
  /** Folders with projects from before a restore. Named only while the list is empty, because then somebody may miss them. */
  const [kept, setKept] = useState<string[]>([]);
  const [query, setQuery] = useState('');
  const [count, setCount] = useState(PAGE);
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  // One key per intended project, so a retry after a lost answer cannot create a second one.
  const creation = useRef({ name: '', key: '' });
  const live = useRef(true);
  const asked = useRef(0);

  const load = useCallback(async () => {
    // Requests can overlap. Only the latest one may change the page.
    const request = ++asked.current;
    const current = () => live.current && request === asked.current;
    try {
      const all = inOrder(await api.projects());
      const folders = all.length ? [] : await api.keptProjects();
      if (!current()) return;
      setKept(folders);
      setProjects(all);
      setListError('');
    } catch (e) {
      if (current()) setListError((e as ApiError).message);
    }
  }, []);
  useEffect(() => {
    live.current = true;
    void load();
    const onFocus = () => void load();
    window.addEventListener('focus', onFocus);
    return () => {
      live.current = false;
      window.removeEventListener('focus', onFocus);
    };
  }, [load]);

  const found = useMemo(() => {
    const wanted = query.trim().toLowerCase();
    return (projects ?? []).filter((p) => `${p.name ?? ''}\n${p.project_id}`.toLowerCase().includes(wanted));
  }, [projects, query]);

  async function create(event: FormEvent) {
    event.preventDefault();
    const wanted = name.trim();
    if (!wanted) return setError('Enter a project name.');
    if (creation.current.name !== wanted) {
      creation.current = { name: wanted, key: crypto.randomUUID() };
    }
    setBusy(true);
    setError('');
    try {
      const project = await api.create(wanted, creation.current.key);
      remember(project.project_id);
      onOpen(project.project_id);
    } catch (e) {
      setError(`The project was not confirmed. ${(e as ApiError).message} Try again.`);
      setBusy(false);
    }
  }

  return (
    <main className="browser">
      <h1>Vehicle Engineering Studio</h1>
      <form onSubmit={create}>
        <label htmlFor="project-name">New project</label>
        <div className="field-row">
          <input
            id="project-name"
            value={name}
            maxLength={160}
            autoFocus
            autoComplete="off"
            placeholder="Name"
            onChange={(e) => setName(e.target.value)}
          />
          <button className="primary" disabled={busy}>
            Create project
          </button>
        </div>
      </form>
      <p className="form-error" role="alert">
        {error}
      </p>
      {projects !== null && <FirstSteps open={projects.length === 0} onOpen={onOpen} />}

      <div className="list-head">
        <h2>Projects</h2>
        {projects !== null && projects.length > 0 && (
          <input
            type="search"
            value={query}
            aria-label="Search projects"
            autoComplete="off"
            spellCheck={false}
            placeholder="Search name or ID"
            onChange={(e) => {
              setQuery(e.target.value);
              setCount(PAGE);
            }}
          />
        )}
        <button onClick={() => void load()}>{listError ? 'Try again' : 'Refresh'}</button>
      </div>
      {listError && (
        <p className="form-error" role="alert">
          Projects could not be loaded. {listError}
          {projects && ' This list is from earlier.'}
        </p>
      )}
      {!projects && !listError && <p className="muted">Loading projects</p>}
      {projects?.length === 0 && <p className="muted">No projects yet. Create one above.</p>}
      {projects?.length === 0 && kept.length > 0 && (
        <section aria-label="Projects from before a restore">
          <p>
            A restore has kept earlier projects on this disk. To see them again, close the window, give the present folder of
            the projects another name, and give the kept one its name.
          </p>
          <ul>
            {kept.map((folder) => (
              <li className="path" key={folder}>
                {folder}
              </li>
            ))}
          </ul>
        </section>
      )}
      {projects !== null && projects.length > 0 && found.length === 0 && (
        <p className="muted">No project matches “{query.trim()}”.</p>
      )}
      {found.length > 0 && (
        <table className="grid">
          <thead>
            <tr>
              <th>Name</th>
              <th className="num">Revision</th>
              <th>Project ID</th>
            </tr>
          </thead>
          <tbody>
            {found.slice(0, count).map(({ project_id: id, name: label, revision }) => (
              <tr key={id}>
                <td>
                  <button className="link" onClick={() => onOpen(id)}>
                    {label ?? id}
                  </button>
                  {label === null && <span className="warn"> Name cannot be read</span>}
                </td>
                <td className="num">{revision}</td>
                <td className="code">{id}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {found.length > count && (
        <button className="more" onClick={() => setCount((c) => c + PAGE)}>
          Show more ({found.length - count} left)
        </button>
      )}
      <BuildRules />
      <KeptFiles />
      <Settings />
    </main>
  );
}
