//! Puts a restored store in the place of the present one. The present one is only renamed, never changed.
//!
//! The names on the disk say how far a restore came, so a later start can go on from any point:
//! `projects` is the store in use, `projects before <time>` keeps the store from before, and the work folder
//! `projects.restoring` holds the new store until it is moved, and the note `before`. The note names the folder that
//! keeps the store from before. It is written before anything moves. While the folder that it names is there, the
//! restore does not count, and `go_back` undoes it. Only `done` removes a note, once the store in use was read.
//! docs/runbooks/desktop.md lists every state.

use std::fs::{File, TryLockError};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};
use std::{fs, io, thread};

const NOTE: &str = "before";

fn name(data: &Path) -> &str {
    data.file_name().and_then(|name| name.to_str()).unwrap_or("projects")
}

/// The folder for one restore, on the same disk as the store.
pub fn work(data: &Path) -> PathBuf {
    data.with_file_name(format!("{}.restoring", name(data)))
}

/// Only one window at a time may move the folders. The system ends the lock with the program.
pub fn lock(data: &Path) -> Result<File, String> {
    let path = data.with_file_name(format!("{}.restoring.lock", name(data)));
    let file = File::options().create(true).truncate(false).write(true).open(&path).map_err(|e| {
        let safe = match noted(data) {
            Ok(Some(before)) => format!("Your projects are safe in {}. ", before.display()),
            _ => String::new(),
        };
        format!("{safe}{} cannot be opened: {e}.", path.display())
    })?;
    match file.try_lock() {
        Ok(()) => Ok(file),
        Err(TryLockError::WouldBlock) => Err("Another window restores a backup. Wait until it is done, then open this one again.".into()),
        Err(TryLockError::Error(e)) => Err(format!("{} cannot be locked: {e}.", path.display())),
    }
}

/// Windows can hold a folder for a moment after a program that used it has stopped.
fn rename(from: &Path, to: &Path) -> io::Result<()> {
    let end = Instant::now() + Duration::from_secs(if cfg!(windows) && !cfg!(test) { 10 } else { 0 });
    loop {
        // A rename could replace an empty folder.
        if to.symlink_metadata().is_ok() {
            return Err(io::Error::new(io::ErrorKind::AlreadyExists, format!("{} exists", to.display())));
        }
        let done = act(from).and_then(|()| fs::rename(from, to));
        match done {
            Err(_) if from.exists() && Instant::now() < end => thread::sleep(Duration::from_millis(200)),
            done => {
                flush(to);
                return done;
            }
        }
    }
}

/// Brings a new name to the disk where the system can do that. NTFS keeps the order of changes by itself.
fn flush(path: &Path) {
    if cfg!(unix) {
        let _ = path.parent().map(File::open).map(|folder| folder.and_then(|folder| folder.sync_all()));
    }
}

/// The folder that the note names, if it is there. That means that a restore stopped before it counted.
pub fn noted(data: &Path) -> Result<Option<PathBuf>, String> {
    let note = work(data).join(NOTE);
    let unread = |e: io::Error| format!("{} cannot be read: {e}.", note.display());
    let text = match fs::read_to_string(&note) {
        Ok(text) => text,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(e) if e.kind() == io::ErrorKind::InvalidData => String::new(),
        Err(e) => return Err(unread(e)),
    };
    let valid = text.starts_with(&format!("{} before ", name(data))) && !text.contains(['/', '\\']);
    let before = data.with_file_name(&text);
    if valid && before.try_exists().map_err(unread)? {
        return Ok(Some(before));
    }
    if data.is_dir() {
        return Ok(None); // Nothing has moved, or everything is back.
    }
    Err(format!(
        "A restore has stopped halfway, and the folder of your projects is not where it was{}. Give it the name {} again. \
         If you cannot find it, move the folder {} away and open the window again. Then you can restore a backup.",
        if valid { format!(": {}", before.display()) } else { String::new() },
        data.display(),
        work(data).display(),
    ))
}

/// Undoes a restore that did not get finished. The store from before is then in its place again. The note stays.
/// No service may use the store, and the caller holds the lock.
pub fn go_back(data: &Path) -> Result<(), String> {
    let Some(before) = noted(data)? else { return Ok(()) };
    let back = || {
        if data.symlink_metadata().is_ok() {
            rename(data, &free(&work(data)))?;
        }
        rename(&before, data)
    };
    back().map_err(|e| {
        format!(
            "Your projects are safe in {}, but the folder could not get its name {} back: {e}. Close other programs that \
             use one of these folders. Then open the window again.",
            before.display(),
            data.display()
        )
    })
}

fn free(work: &Path) -> PathBuf {
    (0..).map(|n| work.join(format!("unused-{n}"))).find(|path| path.symlink_metadata().is_err()).expect("a free name")
}

/// Makes the work folder and returns the place in it for the new store. An old note stays until `swap` replaces it.
pub fn prepare(data: &Path) -> io::Result<PathBuf> {
    let work = work(data);
    match fs::create_dir(&work) {
        Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {}
        made => made?,
    }
    clear(&work)?;
    // A command from an earlier try could still write to its own place.
    Ok(work.join(format!("new-{}", std::process::id())))
}

/// Removes everything but the note.
pub fn clear(work: &Path) -> io::Result<()> {
    for entry in fs::read_dir(work)? {
        let entry = entry?;
        if entry.file_name() == NOTE {
            continue;
        }
        act(&entry.path())?;
        if entry.file_type()?.is_dir() { fs::remove_dir_all(entry.path())? } else { fs::remove_file(entry.path())? }
    }
    Ok(())
}

/// Moves the present store to a new name and the new one into its place. Returns where the present one is now.
/// Nothing may use the store. If this fails, call `go_back`.
pub fn swap(data: &Path, new: &Path, stamp: &str) -> io::Result<PathBuf> {
    let name = name(data);
    let before = (1..1000)
        .map(|n| if n == 1 { format!("{name} before {stamp}") } else { format!("{name} before {stamp} ({n})") })
        .find(|before| data.with_file_name(before).symlink_metadata().is_err())
        .ok_or_else(|| io::Error::other("there are too many folders with this name"))?;
    // Written whole beside the old note, then put in its place in one step.
    let (note, draft) = (work(data).join(NOTE), work(data).join("note"));
    act(&draft)?;
    fs::write(&draft, &before)?;
    File::options().write(true).open(&draft)?.sync_all()?;
    act(&note)?;
    fs::rename(&draft, &note)?;
    flush(&note);
    let before = data.with_file_name(before);
    rename(data, &before)?;
    rename(new, data)?;
    Ok(before)
}

/// The store in its place counts from now on. Call it only after that store was read.
pub fn done(data: &Path) -> io::Result<()> {
    let work = work(data);
    let note = work.join(NOTE);
    if note.symlink_metadata().is_ok() {
        act(&note)?;
        fs::remove_file(&note)?;
        flush(&note);
    }
    // Without a note, what stays means nothing, and goes at the next start.
    let _ = act(&work).and_then(|()| fs::remove_dir_all(&work));
    Ok(())
}

/// The folders that restores have kept, newest first.
pub fn kept(data: &Path) -> Vec<PathBuf> {
    let prefix = format!("{} before ", name(data));
    let beside = data.parent().and_then(|home| fs::read_dir(home).ok()).into_iter().flatten().flatten();
    let is_kept = |path: &PathBuf| path.is_dir() && path.file_name().is_some_and(|n| n.to_string_lossy().starts_with(&prefix));
    let mut found: Vec<_> = beside.map(|entry| entry.path()).filter(is_kept).collect();
    found.sort();
    found.reverse();
    found
}

/// Every change of the disk passes here, so that a test can stop the program before it, or hold a folder.
#[cfg(not(test))]
fn act(_path: &Path) -> io::Result<()> {
    Ok(())
}
#[cfg(test)]
use tests::act;

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::{Cell, RefCell};

    thread_local! {
        /// How many changes the program can still make before it is killed.
        static LEFT: Cell<usize> = const { Cell::new(usize::MAX) };
        /// Another program holds this folder.
        static HELD: RefCell<Option<PathBuf>> = const { RefCell::new(None) };
    }
    pub fn act(path: &Path) -> io::Result<()> {
        if HELD.with_borrow(|held| held.as_deref() == Some(path)) {
            return Err(io::Error::new(io::ErrorKind::PermissionDenied, "held"));
        }
        match LEFT.get() {
            0 => Err(io::Error::other("killed")),
            usize::MAX => Ok(()),
            left => {
                LEFT.set(left - 1);
                Ok(())
            }
        }
    }
    fn hold(path: Option<&Path>) {
        HELD.set(path.map(Path::to_path_buf));
    }

    /// A folder with a store called "old".
    fn home(test: &str) -> (PathBuf, PathBuf) {
        let home = std::env::temp_dir().join(format!("ves-restore-{test}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&home);
        let data = home.join("projects");
        fs::create_dir_all(&data).unwrap();
        fs::write(data.join("store"), "old").unwrap();
        (home, data)
    }
    /// Every step of a restore, with a new store that has this content.
    fn restore(data: &Path, content: &str) -> io::Result<PathBuf> {
        let new = prepare(data)?;
        act(&new)?;
        fs::create_dir(&new)?;
        fs::write(new.join("store"), content)?;
        swap(data, &new, "today")
    }
    fn store(folder: &Path) -> String {
        fs::read_to_string(folder.join("store")).unwrap_or_default()
    }
    fn names(home: &Path) -> Vec<String> {
        let mut names: Vec<_> = fs::read_dir(home).unwrap().map(|e| e.unwrap().file_name().into_string().unwrap()).collect();
        names.sort();
        names
    }

    #[test]
    fn a_restored_store_takes_the_place_and_the_old_one_stays() {
        let (home, data) = home("done");
        fs::create_dir(home.join("projects before today")).unwrap(); // Never replaced, even if it is empty.
        let before = restore(&data, "new").unwrap();
        assert_eq!(noted(&data).unwrap().as_ref(), Some(&before), "it does not count yet");
        done(&data).unwrap();
        go_back(&data).unwrap(); // Nothing is left to undo.
        assert_eq!((store(&data).as_str(), store(&before).as_str()), ("new", "old"));
        assert_eq!(names(&home), ["projects", "projects before today", "projects before today (2)"]);
        assert_eq!(kept(&data), [before, home.join("projects before today")]);
        fs::remove_dir_all(home).unwrap();
    }

    /// Kills the restore before each of its changes, and then the way back before each of its own.
    #[test]
    fn a_kill_at_any_point_leads_to_the_old_store_or_the_whole_new_one() {
        let mut results = Vec::new();
        for kill in 0.. {
            let mut finished = false;
            for again in 0.. {
                let (home, data) = home(&format!("kill-{kill}-{again}"));
                LEFT.set(kill);
                finished = restore(&data, "new").and_then(|_| done(&data)).is_ok() && LEFT.get() > 0;
                LEFT.set(again);
                let back = go_back(&data).is_ok() && done(&data).is_ok() && LEFT.get() > 0;
                LEFT.set(usize::MAX);
                go_back(&data).unwrap();
                done(&data).unwrap();
                let stores = (store(&data), store(&home.join("projects before today")));
                let count = names(&home).len();
                match (stores.0.as_str(), stores.1.as_str()) {
                    ("old", "") => assert_eq!(count, 1, "{kill} {again}"),
                    ("new", "old") => assert_eq!(count, 2, "{kill} {again}"),
                    _ => panic!("killed before change {kill}, then {again}: {stores:?}"),
                }
                results.push(stores.0);
                fs::remove_dir_all(home).unwrap();
                if back {
                    break;
                }
            }
            if finished {
                break;
            }
        }
        assert!(results.len() > 20, "{}", results.len());
        assert!(results.contains(&"old".into()) && results.contains(&"new".into()));
    }

    /// Another program holds one of the folders. The note must stay, however often a person tries again.
    #[test]
    fn a_held_folder_never_loses_the_way_back() {
        let (home, data) = home("held");
        let before = home.join("projects before today");
        // The present store cannot move.
        hold(Some(&data));
        assert!(restore(&data, "new").is_err());
        assert_eq!((noted(&data), store(&data).as_str()), (Ok(None), "old"));
        go_back(&data).unwrap();
        // The new store has come, but it cannot leave again.
        hold(None);
        restore(&data, "new").unwrap();
        for held in [&data, &before] {
            hold(Some(held));
            for _ in 0..3 {
                let reason = go_back(&data).unwrap_err();
                assert!(reason.contains("safe in") && reason.contains("projects before today"), "{reason}");
                assert_eq!((noted(&data).unwrap().as_ref(), store(&before).as_str()), (Some(&before), "old"));
            }
        }
        assert!(!data.exists(), "the service must not start now, because it would make an empty store");
        hold(None);
        go_back(&data).unwrap();
        assert_eq!((store(&data).as_str(), before.exists()), ("old", false));
        // It cannot be read, so the note stays. The next restore replaces it.
        assert!(work(&data).join(NOTE).exists());
        restore(&data, "newer").unwrap();
        done(&data).unwrap();
        assert_eq!((store(&data).as_str(), store(&before).as_str()), ("newer", "old"));
        assert_eq!(names(&home), ["projects", "projects before today"]);
        fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn a_missing_folder_is_reported_and_nothing_starts() {
        let (home, data) = home("missing");
        let before = restore(&data, "new").unwrap();
        fs::rename(&before, home.join("elsewhere")).unwrap();
        fs::rename(&data, home.join("new")).unwrap();
        assert!(go_back(&data).unwrap_err().contains("projects before today"));
        assert!(work(&data).join(NOTE).exists());
        fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn a_note_can_only_name_a_folder_that_a_restore_made() {
        let (home, data) = home("note");
        fs::create_dir_all(home.join("elsewhere")).unwrap();
        prepare(&data).unwrap();
        for name in ["", "projects", "projects before ../elsewhere", "projects before ..\\elsewhere", "elsewhere"] {
            fs::write(work(&data).join(NOTE), name).unwrap();
            go_back(&data).unwrap();
            assert_eq!(store(&data), "old", "{name}");
            assert!(home.join("elsewhere").exists());
        }
        fs::rename(&data, home.join("aside")).unwrap();
        assert!(go_back(&data).is_err(), "a note without a name leads nowhere");
        fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn only_one_window_moves_the_folders() {
        let (home, data) = home("lock");
        let first = lock(&data).unwrap();
        assert!(lock(&data).unwrap_err().contains("Another window"));
        drop(first);
        lock(&data).unwrap();
        fs::remove_dir_all(home).unwrap();
    }
}
