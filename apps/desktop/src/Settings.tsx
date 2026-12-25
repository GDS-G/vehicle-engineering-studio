// The settings of the studio, and the disk space of all projects.
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, canBackUp, type ApiError, type Backup as Saved } from './api';
import type { Activity, ActivityList, Drawing, Settings as Choice, Storage } from './contracts.gen';
import { fileSize, when } from './model';

type Line = Pick<Drawing, 'sha256' | 'name' | 'size_bytes'> & { projectId: string; project: string };
const WAYS: [Choice['keep_drawings'], string, string][] = [
  ['on_load', 'As soon as I load it', 'It is there again when you open the project.'],
  ['on_request', 'Only when I press “Keep with project”', 'Until then it stays in the window and is gone when you close the project.'],
];
const LISTED = 100;
const WHO: Record<Activity['by'], string> = { ai: 'An AI', person: 'You, in the window', command_line: 'A command' };
const DID: Record<string, string> = {
  drawing_read: 'looked at a drawing',
  build_picture_read: 'looked at a picture of a build',
  drawing_deleted: 'deleted a drawing',
  job_files_deleted: 'deleted the files of a failed job',
};
const projectCount = (n: number) => (n === 1 ? '1 project' : `${n} projects`);
const drawings = (n: number) => (n === 1 ? '1 drawing' : `${n} drawings`);

export function Settings() {
  const [open, setOpen] = useState(() => !!sessionStorage.getItem(BEFORE));
  const [choice, setChoice] = useState<Choice | null>(null);
  const [storage, setStorage] = useState<Storage | null>(null);
  /** The unused drawings that the list shows. Only these are deleted. */
  const [unused, setUnused] = useState<Line[]>([]);
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const latest = useRef(0);

  const load = useCallback(async () => {
    const request = ++latest.current;
    try {
      const [now, used] = await Promise.all([api.settings(), api.storage()]);
      if (request !== latest.current) return;
      setChoice(now);
      setStorage(used);
      const lines: Line[] = [];
      for (const { project_id, name, drawings_unused } of used.projects) {
        if (!drawings_unused.count) continue;
        for (const d of (await api.drawings(project_id)).drawings) {
          if (d.state === 'unused') lines.push({ ...d, projectId: project_id, project: name ?? project_id });
        }
      }
      if (request !== latest.current) return;
      setUnused(lines);
      setError('');
    } catch (e) {
      if (request === latest.current) setError(`The settings could not be loaded. ${(e as ApiError).message}`);
    }
  }, []);
  useEffect(() => {
    if (open) void load();
    return () => void latest.current++;
  }, [open, load]);

  async function change(keep_drawings: Choice['keep_drawings']) {
    setBusy(true);
    try {
      setChoice(await api.changeSettings({ keep_drawings, expected_version: choice!.version }));
      setError('');
    } catch (e) {
      const { code, message } = e as ApiError;
      await load();
      setError(code === 'stale_version' ? 'Somebody else changed this setting. Look at it again.' : `The setting was not saved. ${message}`);
    }
    setBusy(false);
  }
  async function clean() {
    setBusy(true);
    let wrong = '';
    for (const { projectId, sha256 } of unused) {
      try {
        // Somebody may have used it since the list was shown.
        const now = (await api.drawings(projectId)).drawings.find((d) => d.sha256 === sha256);
        if (now?.state !== 'unused') continue;
        await api.deleteDrawing(projectId, sha256);
      } catch (e) {
        const { status, code, message } = e as ApiError;
        // Used again or deleted meanwhile. Then there is nothing to do.
        if (code !== 'drawing_in_use' && status !== 404) wrong ||= message;
        if (status === 0) break;
      }
    }
    await load();
    setSure(false);
    setBusy(false);
    if (wrong) setError(`Not everything was deleted. ${wrong}`);
  }

  const kept = storage && [storage.drawings_in_use, storage.drawings_placed, storage.drawings_recent, storage.drawings_unused];
  const all = kept?.reduce((sum, a) => ({ count: sum.count + a.count, size_bytes: sum.size_bytes + a.size_bytes }));
  const space = unused.reduce((sum, d) => sum + d.size_bytes, 0);
  return (
    <details className="settings" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>Settings and disk space</summary>
      {error && <p className="form-error" role="alert">{error}</p>}
      {open && <Backup />}
      {!choice && !error && <p className="muted">Loading</p>}
      {choice && (
        <fieldset disabled={busy}>
          <legend>When a project keeps a drawing</legend>
          {WAYS.map(([way, label, hint]) => (
            <label className="check" key={way}>
              <input type="radio" name="keep-drawings" checked={choice.keep_drawings === way} onChange={() => void change(way)} />
              <span>
                {label}
                <span className="hint">{hint}</span>
              </span>
            </label>
          ))}
          <p className="hint">
            The project keeps the picture file with its name, scale and position. It stays on this computer, unless you let
            an AI see the drawings of that project. Changing this setting deletes nothing.
          </p>
        </fieldset>
      )}
      {choice && <Record projects={storage?.projects ?? []} again={storage} />}
      {storage && all && (
        <section aria-label="Disk space">
          <h3>Disk space</h3>
          <dl>
            <dt>Projects</dt>
            <dd>{fileSize(storage.database_bytes)}</dd>
            <dt>Built files</dt>
            <dd>{fileSize(storage.artifacts.size_bytes)}</dd>
            <dt>Drawings</dt>
            <dd>
              {fileSize(all.size_bytes)}, {drawings(all.count)}
            </dd>
            <dt>Files of failed jobs</dt>
            <dd>{fileSize(storage.kept_files.size_bytes)}</dd>
            <dt>Free on this disk</dt>
            <dd>{fileSize(storage.free_bytes)}</dd>
          </dl>
          {!storage.drawings_unused.count && (
            <p className="hint">Nothing to clean up. Only drawings that nothing has used for 24 hours can be deleted here.</p>
          )}
          {unused.length > 0 && (
            <>
              <p>
                Nothing uses {unused.length === 1 ? 'this drawing' : `these ${unused.length} drawings`}: no view, no outline of any
                revision, and not in the last 24 hours. Projects, outlines and built files stay.
              </p>
              <ul aria-label="Unused drawings">
                {unused.map((d) => (
                  <li key={`${d.projectId} ${d.sha256}`}>
                    <div>
                      <b>{d.name}</b>
                      <span className="muted">{d.project}</span>
                    </div>
                    <span className="tab-num">{fileSize(d.size_bytes)}</span>
                  </li>
                ))}
              </ul>
              {sure ? (
                <div className="notice" role="group" aria-label="Delete unused drawings">
                  <p className="warn">Delete {drawings(unused.length)}, {fileSize(space)}? They cannot be brought back.</p>
                  <button disabled={busy} onClick={() => void clean()}>
                    {busy ? 'Deleting' : `Delete ${fileSize(space)}`}
                  </button>
                  <button autoFocus disabled={busy} onClick={() => setSure(false)}>
                    Keep
                  </button>
                </div>
              ) : (
                <button onClick={() => setSure(true)}>Delete {drawings(unused.length)}</button>
              )}
            </>
          )}
        </section>
      )}
    </details>
  );
}

/** For example "2026-12-25 15.30", in the time of this computer. */
function stamp() {
  const t = new Date();
  const [month, day, hour, minute] = [t.getMonth() + 1, t.getDate(), t.getHours(), t.getMinutes()].map((n) => String(n).padStart(2, '0'));
  return `${t.getFullYear()}-${month}-${day} ${hour}.${minute}`;
}

/** Saves all projects in one file. The person chooses the place. */
function Backup() {
  const [state, setState] = useState<{ busy?: boolean; saved?: Saved; error?: string; damaged?: boolean }>({});
  async function save(allowDamaged: boolean) {
    setState({ busy: true });
    try {
      const saved = await api.backUp(`Studio backup ${stamp()}.zip`, allowDamaged);
      setState(saved ? { saved } : {});
    } catch (e) {
      const { code, message } = e as ApiError;
      const damaged = code === 'store_damaged';
      setState({ damaged, error: damaged ? message.replace(/^.*?continue without: /, '') : message });
    }
  }
  const [restoring, setRestoring] = useState(false);
  const { busy, saved, error, damaged } = state;
  return (
    <section aria-label="Backup">
      <h3>Backup</h3>
      <p className="hint">
        One file with all projects, their drawings and built files. Keep it on another disk, because this one can fail.
      </p>
      {canBackUp ? (
        <button disabled={busy || restoring} onClick={() => void save(false)}>
          Back up all projects
        </button>
      ) : (
        <p>Only the desktop window can save a backup. In the browser studio, use the command <code>ves backup</code>.</p>
      )}
      {busy && <p role="status">Choose a place. Then wait until the backup is saved. Large projects take some minutes.</p>}
      {saved && (
        <div role="status">
          <p>
            Saved and checked: {projectCount(saved.projects)}, {drawings(saved.drawings)}, {fileSize(saved.size_bytes)}.
          </p>
          <p className="path">{saved.backup}</p>
          {saved.damage.length > 0 && (
            <p className="warn">
              {saved.damage.length === 1 ? '1 damaged item is' : `${saved.damage.length} damaged items are`} not in it.
            </p>
          )}
        </div>
      )}
      {error && !damaged && <p className="form-error" role="alert">No backup was saved. {error}</p>}
      {error && damaged && (
        <div role="alert">
          <p className="form-error">No backup was saved, because some things on this disk are damaged or missing:</p>
          <ul className="record" tabIndex={0} aria-label="Damaged">
            {error.split('; ').map((each) => (
              <li key={each}>{each}</li>
            ))}
          </ul>
          <p className="hint">An older backup may still have them.</p>
          <button disabled={restoring} onClick={() => void save(true)}>Save everything else</button>
        </div>
      )}
      {canBackUp && <Restore off={!!busy} onBusy={setRestoring} />}
    </section>
  );
}

/** Where the projects from before a restore are. The page starts anew after it, and says this once. */
const BEFORE = 'projects-before-restore';

/** Puts a backup in the place of all projects. Nothing happens before the person has read what will. */
function Restore({ off, onBusy }: { off: boolean; onBusy: (busy: boolean) => void }) {
  const [step, setStep] = useState<'reading' | 'restoring' | null>(null);
  const [chosen, setChosen] = useState<{ backup: Saved; now: number } | null>(null);
  const [error, setError] = useState('');
  const [before] = useState(() => sessionStorage.getItem(BEFORE));
  const news = useRef<HTMLDivElement>(null);
  useEffect(() => {
    sessionStorage.removeItem(BEFORE);
    news.current?.scrollIntoView({ block: 'center' });
  }, []);

  async function run(next: 'reading' | 'restoring', action: () => Promise<void>) {
    setStep(next);
    onBusy(true);
    setError('');
    try {
      await action();
    } catch (e) {
      setError((e as ApiError).message);
    }
    setStep(null);
    onBusy(false);
  }
  const choose = () =>
    run('reading', async () => {
      setChosen(null);
      const backup = await api.chooseBackup();
      if (backup) setChosen({ backup, now: (await api.projects()).length });
    });
  const restore = () =>
    run('restoring', async () => {
      const kept = await api.restoreBackup(stamp(), chosen!.backup.damage.length > 0);
      sessionStorage.setItem(BEFORE, kept);
      location.reload(); // Everything that the page knows is about the projects from before.
      await new Promise(() => {});
    });
  const lost = chosen?.backup.damage ?? [];
  return (
    <>
      {before && (
        <div role="status" ref={news}>
          <p>The projects of the backup are here now. The projects from before are not deleted. They are in this folder:</p>
          <p className="path">{before}</p>
        </div>
      )}
      {!chosen && (
        <button disabled={off || !!step} onClick={() => void choose()}>
          Restore a backup
        </button>
      )}
      {step === 'reading' && <p role="status">Choose a backup. Then wait until all of it is read and checked. Nothing changes yet.</p>}
      {chosen && (
        <div className="notice" role="group" aria-label="Restore this backup">
          <p className="path">{chosen.backup.backup}</p>
          <p>
            The backup of {when(chosen.backup.created_at)} has <b>{projectCount(chosen.backup.projects)}</b>. The studio has{' '}
            <b>{projectCount(chosen.now)}</b> now.
          </p>
          <p>
            If you restore it, the studio shows only the projects of the backup, with its settings and build rules. The two are not
            joined. Your present projects are not deleted. Their folder stays on this disk and gets a new name with the date and time.
          </p>
          {lost.length > 0 && (
            <>
              <p className="warn">This backup is not complete. These things are damaged or missing in it:</p>
              <ul className="record" tabIndex={0} aria-label="Missing in the backup">
                {lost.map((each) => (
                  <li key={each}>{each}</li>
                ))}
              </ul>
            </>
          )}
          <button disabled={off || !!step} onClick={() => void restore()}>
            Restore {projectCount(chosen.backup.projects)}
          </button>
          <button autoFocus disabled={!!step} onClick={() => setChosen(null)}>
            Keep my present projects
          </button>
          {step === 'restoring' && <p role="status">Restoring. If you close the window before it is done, your projects stay as they are.</p>}
        </div>
      )}
      {error && <p className="form-error" role="alert">Nothing was restored. {error}</p>}
    </>
  );
}

/** What an AI looked at, and what was deleted by whom. */
function Record({ projects, again }: { projects: Storage['projects']; again: unknown }) {
  const [list, setList] = useState<ActivityList | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    api.activity(LISTED).then(
      (next) => {
        if (!live) return;
        setList(next);
        setError('');
      },
      // An older service keeps no such list.
      (e: ApiError) => live && e.status !== 404 && setError(`The list could not be loaded. ${e.message}`),
    );
    return () => {
      live = false;
    };
  }, [again]);
  if (!list && !error) return null;
  return (
    <section aria-label="What an AI looked at, and what was deleted">
      <h3>What an AI looked at, and what was deleted</h3>
      {error && <p className="form-error">{error}</p>}
      {list?.entries.length === 0 && <p className="hint">Nothing so far.</p>}
      {list && list.entries.length > 0 && (
        <ul className="record" tabIndex={0} aria-label="Newest first">
          {list.entries.map((a, i) => (
            <li key={i}>
              <div>
                <span>
                  <b>{WHO[a.by]}</b> {DID[a.action] ?? 'did something that this version of the studio does not know'}
                  {a.name && `: ${a.name}`}
                </span>
                <span className="muted">
                  {a.project_id && `${projects.find((p) => p.project_id === a.project_id)?.name ?? 'A project that is gone'}, `}
                  {when(a.at)}
                </span>
              </div>
              <span className="tab-num">{fileSize(a.size_bytes)}</span>
            </li>
          ))}
        </ul>
      )}
      {list && list.entries.length >= LISTED && <p className="hint">Only the last {LISTED} are listed.</p>}
      {list && list.unreadable > 0 && <p className="warn">{list.unreadable} more cannot be read.</p>}
    </section>
  );
}
