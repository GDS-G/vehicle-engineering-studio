import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api, ApiError, type Project } from './api';
import { isProjectId } from './App';
import { forget, recentIds, remember } from './recent';

type Row = { id: string; project?: Project; error?: string };

export function ProjectBrowser({ onOpen }: { onOpen: (id: string) => void }) {
  const [rows, setRows] = useState<Row[]>(() => recentIds().map((id) => ({ id })));
  const [name, setName] = useState('');
  const [openId, setOpenId] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  // One key per intended project, so a retry after a lost answer cannot create a second one.
  const creation = useRef({ name: '', key: '' });

  useEffect(() => {
    let live = true;
    for (const id of recentIds()) {
      api.snapshot(id).then(
        (project) => live && setRows((all) => all.map((r) => (r.id === id ? { id, project } : r))),
        (e: ApiError) =>
          live && setRows((all) => all.map((r) => (r.id === id ? { id, error: e.message } : r))),
      );
    }
    return () => void (live = false);
  }, []);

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

  function open(event: FormEvent) {
    event.preventDefault();
    const id = openId.trim();
    if (!isProjectId(id)) return setError('A project ID looks like 1b4e28ba-2fa1-41d2-883f-0016d3cca427.');
    onOpen(id.toLowerCase());
  }

  return (
    <main className="browser">
      <h1>Vehicle Engineering Studio</h1>
      <div className="browser-forms">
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
        <form onSubmit={open}>
          <label htmlFor="project-id">Open by project ID</label>
          <div className="field-row">
            <input
              id="project-id"
              value={openId}
              autoComplete="off"
              spellCheck={false}
              placeholder="Project ID"
              onChange={(e) => setOpenId(e.target.value)}
            />
            <button>Open project</button>
          </div>
        </form>
      </div>
      <p className="form-error" role="alert">
        {error}
      </p>
      <h2>Opened on this computer</h2>
      {rows.length === 0 ? (
        <p className="muted">
          No projects yet. Create one above. Projects made by the command line or another client open
          by ID.
        </p>
      ) : (
        <table className="grid">
          <thead>
            <tr>
              <th>Name</th>
              <th className="num">Revision</th>
              <th className="num">Instances</th>
              <th>Project ID</th>
              <th>
                <span className="sr">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ id, project, error: problem }) => (
              <tr key={id}>
                <td>
                  {project ? (
                    <button className="link" onClick={() => onOpen(id)}>
                      {project.name}
                    </button>
                  ) : (
                    <span className={problem ? 'bad' : 'muted'}>{problem ?? 'Loading'}</span>
                  )}
                </td>
                <td className="num">{project?.revision}</td>
                <td className="num">{project && (project.assembly?.instances.length ?? 0)}</td>
                <td className="code">{id}</td>
                <td className="num">
                  <button
                    className="quiet"
                    aria-label={`Remove ${project?.name ?? id} from this list`}
                    title="Removes it from this list only. The project is kept."
                    onClick={() => {
                      forget(id);
                      setRows((all) => all.filter((r) => r.id !== id));
                    }}
                  >
                    Remove from list
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}
