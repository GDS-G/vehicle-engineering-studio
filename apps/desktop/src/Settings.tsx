// The settings of the studio, and the disk space of all projects.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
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
  const [open, setOpen] = useState(false);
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
    <details className="settings" onToggle={(e) => setOpen(e.currentTarget.open)}>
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

type BackupState = { busy?: boolean; saved?: Saved; error?: string; damaged?: boolean; seen?: boolean };
/** The last backup. It lasts as long as the page, because people go on working while a large backup runs. */
let last: BackupState = {};
const watchers = new Set<() => void>();
function tell(next: BackupState) {
  last = next;
  watchers.forEach((each) => each());
}
const useBackup = () =>
  useSyncExternalStore(
    (changed) => {
      watchers.add(changed);
      return () => watchers.delete(changed);
    },
    () => last,
  );
async function save(allowDamaged: boolean) {
  if (last.busy) return;
  tell({ busy: true });
  try {
    const saved = await api.backUp(`Studio backup ${stamp()}.zip`, allowDamaged);
    tell(saved ? { saved } : {});
  } catch (e) {
    const { code, message } = e as ApiError;
    const damaged = code === 'store_damaged';
    // The dialog of Windows offers to replace a file, but a backup never does.
    const taken = message.startsWith('Already exists');
    const error = taken ? 'There is a file with this name, and a backup never replaces one. Choose another name.' : message;
    tell({ damaged, error: damaged ? message.replace(/^.*?continue without: /, '') : error });
  }
}

/** Says in every view how a backup ended, unless the settings have shown it. */
export function BackupNews() {
  const { saved, error, damaged, seen } = useBackup();
  if (seen || (!saved && !error)) return null;
  return (
    <aside className="news" aria-label="Backup news">
      {saved ? (
        <div role="status">
          <p>{saved.damage.length ? 'The backup is saved, without the damaged items.' : 'The backup is saved and checked.'}</p>
          <p className="path">{saved.backup}</p>
        </div>
      ) : (
        <p className="form-error" role="alert">
          No backup was saved. {damaged ? 'Some things on this disk are damaged or missing. The settings on the start page list them.' : error}
        </p>
      )}
      <button onClick={() => tell({ ...last, seen: true })}>Close</button>
    </aside>
  );
}

/** Saves all projects in one file. The person chooses the place. */
function Backup() {
  const state = useBackup();
  const { busy, saved, error, damaged } = state;
  useEffect(() => {
    if ((state.saved || state.error) && !state.seen) tell({ ...state, seen: true });
  }, [state]);
  return (
    <section aria-label="Backup">
      <h3>Backup</h3>
      <p className="hint">
        One file with all projects, their drawings and built files. Keep it on another disk, because this one can fail.
      </p>
      {canBackUp ? (
        <button disabled={busy} onClick={() => void save(false)}>
          Back up all projects
        </button>
      ) : (
        <p>Only the desktop window can save a backup. In the browser studio, use the command <code>ves backup</code>.</p>
      )}
      {busy && <p role="status">Choose a place and a new name. Large projects take some minutes. You can go on working, and the window tells you how it ended.</p>}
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
          <button onClick={() => void save(true)}>Save everything else</button>
        </div>
      )}
      {canBackUp && (
        <button disabled={busy} onClick={() => askToRestore()}>
          Restore a backup
        </button>
      )}
    </section>
  );
}

/** Where the projects from before a restore are. The page starts anew after it, and says this until it is closed. */
const BEFORE = 'projects-before-restore';
/** Opens the dialog of Restore, which belongs to the whole window. */
let askToRestore = () => {};

/** Puts a backup in the place of all projects. A dialog, because work that goes on meanwhile would end in the projects from before. */
export function Restore() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [step, setStep] = useState<'reading' | 'asking' | 'restoring' | 'failed'>('reading');
  const [chosen, setChosen] = useState<{ key: string; backup: Saved; now: number | null; unreadable: string } | null>(null);
  // now is null, and unreadable says why, if the present projects cannot be read.
  const [error, setError] = useState('');
  const [before, setBefore] = useState(() => sessionStorage.getItem(BEFORE));
  /** Counts the times that the dialog opened or closed, so that a late answer changes nothing. */
  const turn = useRef(0);

  function close() {
    turn.current++;
    dialog.current!.close();
  }
  function fail(e: unknown) {
    setError((e as ApiError).message);
    setStep('failed');
  }
  async function choose() {
    const mine = ++turn.current;
    setChosen(null);
    setStep('reading');
    dialog.current!.showModal();
    try {
      const key = crypto.randomUUID();
      const backup = await api.chooseBackup(key);
      if (mine !== turn.current) return;
      if (!backup) return close();
      const present = await api.projects().then(
        (list) => ({ now: list.length, unreadable: '' }),
        (e: ApiError) => ({ now: null, unreadable: e.message }),
      );
      if (mine !== turn.current) return;
      setChosen({ key, backup, ...present });
      setStep('asking');
    } catch (e) {
      if (mine === turn.current) fail(e);
    }
  }
  async function restore() {
    const { key, backup, now } = chosen!;
    setStep('restoring');
    try {
      const allowDamaged = backup.damage.length > 0;
      sessionStorage.setItem(BEFORE, await api.restoreBackup({ key, stamp: stamp(), allowDamaged, unreadable: now === null }));
      // Everything that the page knows is about the projects from before.
      history.replaceState(null, '', '#/');
      location.reload();
    } catch (e) {
      if ((e as ApiError).code !== 'present_unreadable') {
        // The list behind the dialog loads again, as when a person comes back to the window.
        window.dispatchEvent(new Event('focus'));
        return fail(e);
      }
      // Nothing was changed. Say it and ask again.
      setChosen({ ...chosen!, now: null, unreadable: (e as ApiError).message });
      setStep('asking');
    }
  }
  useEffect(() => {
    askToRestore = () => void choose();
  }, []);
  const lost = chosen?.backup.damage ?? [];
  return (
    <>
      {before && (
        <aside className="news" aria-label="Restore news">
          <div role="status">
            <p>The projects of the backup are here now. The projects from before are not deleted. They are in this folder:</p>
            <p className="path">{before}</p>
          </div>
          <button
            onClick={() => {
              sessionStorage.removeItem(BEFORE);
              setBefore(null);
            }}
          >
            Close
          </button>
        </aside>
      )}
      <dialog
        ref={dialog}
        className="restore"
        aria-labelledby="restore-title"
        onCancel={(e) => step === 'restoring' && e.preventDefault()}
        onClose={() => {
          turn.current++;
          // A browser lets the second Escape through, whatever the page says about the first.
          if (step === 'restoring') dialog.current!.showModal();
        }}
      >
        <h2 id="restore-title">Restore a backup</h2>
        {step === 'reading' && (
          <>
            <p role="status">Choose a backup. Then wait until all of it is read and checked. Nothing changes yet.</p>
            <button onClick={close}>Cancel</button>
          </>
        )}
        {(step === 'asking' || step === 'restoring') && chosen && (
          <>
            <p className="path">{chosen.backup.backup}</p>
            <p>
              The backup of {when(chosen.backup.created_at)} has <b>{projectCount(chosen.backup.projects)}</b>.
              {chosen.now !== null && (
                <>
                  {' '}
                  The studio has <b>{projectCount(chosen.now)}</b> now.
                </>
              )}
            </p>
            {chosen.now === null && (
              <p className="warn">
                Your present projects cannot all be read, so nobody can tell whether a job still runs. If one does, it stops.{' '}
                {chosen.unreadable}
              </p>
            )}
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
            {step === 'asking' ? (
              <div className="row">
                <button onClick={() => void restore()}>Restore {projectCount(chosen.backup.projects)}</button>
                <button autoFocus onClick={close}>
                  Keep my present projects
                </button>
              </div>
            ) : (
              <p role="status">Restoring. If you close the window before it is done, your projects stay as they are.</p>
            )}
          </>
        )}
        {step === 'failed' && (
          <>
            <p className="form-error" role="alert">Nothing was restored. {error}</p>
            <button autoFocus onClick={close}>
              Close
            </button>
          </>
        )}
      </dialog>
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
