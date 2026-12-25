//! Puts a restored store in the place of the present one. The present one is only renamed, never changed.
//!
//! Everything happens in a work folder beside the store. Its file `before` names the folder that keeps the present
//! projects. While that file is there, the change does not count, and `go_back` undoes it, also after a crash.

use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};
use std::{fs, io, thread};

/// The folder for one restore, on the same disk as the store.
pub fn work(data: &Path) -> Option<PathBuf> {
    Some(data.with_file_name(format!("{}.restoring", data.file_name()?.to_str()?)))
}

/// Windows can hold a folder for a moment after a program that used it has stopped.
fn rename(from: &Path, to: &Path) -> io::Result<()> {
    let end = Instant::now() + Duration::from_secs(if cfg!(windows) { 10 } else { 0 });
    loop {
        // A rename could replace an empty folder.
        if to.symlink_metadata().is_ok() {
            return Err(io::Error::new(io::ErrorKind::AlreadyExists, format!("{} exists", to.display())));
        }
        match fs::rename(from, to) {
            Err(_) if from.exists() && Instant::now() < end => thread::sleep(Duration::from_millis(200)),
            done => return done,
        }
    }
}

/// Moves the present store to a new name and `work/projects` into its place. Returns where the present one is now.
/// Nothing may use the store. If this fails, call `go_back`.
pub fn swap(data: &Path, work: &Path, stamp: &str) -> io::Result<PathBuf> {
    let name = data.file_name().and_then(|name| name.to_str()).unwrap_or("projects");
    let before = (1..1000)
        .map(|n| if n == 1 { format!("{name} before {stamp}") } else { format!("{name} before {stamp} ({n})") })
        .find(|before| data.with_file_name(before).symlink_metadata().is_err())
        .ok_or_else(|| io::Error::other("there are too many folders with this name"))?;
    let note = work.join("before");
    fs::write(&note, &before)?;
    fs::File::options().write(true).open(&note)?.sync_all()?;
    let before = data.with_file_name(before);
    rename(data, &before)?;
    rename(&work.join("projects"), data)?;
    Ok(before)
}

/// The restored store counts from now on.
pub fn keep(work: &Path) -> io::Result<()> {
    fs::remove_file(work.join("before"))?;
    let _ = fs::remove_dir_all(work); // What stays goes at the next start.
    Ok(())
}

/// Undoes a restore that did not get finished. The projects from before are then in their place again.
pub fn go_back(data: &Path) -> Result<(), String> {
    let Some(work) = work(data).filter(|work| work.is_dir()) else { return Ok(()) };
    let named = match fs::read_to_string(work.join("before")) {
        Ok(name) => Some(name),
        Err(e) if e.kind() == io::ErrorKind::NotFound => None,
        Err(e) => return Err(format!("{} cannot be read: {e}.", work.join("before").display())),
    };
    // Without a whole name, nothing was moved yet, because the note is written first.
    let prefix = format!("{} before ", data.file_name().and_then(|name| name.to_str()).unwrap_or_default());
    let before = named
        .filter(|name| name.starts_with(&prefix) && !name.contains(['/', '\\']))
        .map(|name| data.with_file_name(name))
        .filter(|before| before.is_dir());
    if let Some(before) = before {
        let back = || {
            if data.exists() {
                rename(data, &free(&work))?;
            }
            rename(&before, data)
        };
        back().map_err(|e| {
            let (before, name) = (before.display(), data.display());
            format!("Your projects are safe in {before}, but the folder could not get its name {name} back: {e}.")
        })?;
    }
    let _ = fs::remove_dir_all(&work);
    Ok(())
}

fn free(work: &Path) -> PathBuf {
    (0..).map(|n| work.join(format!("unused-{n}"))).find(|path| !path.exists()).expect("a free name")
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A store called "old" and a restored one called "new", each with one file.
    fn stores(test: &str) -> (PathBuf, PathBuf, PathBuf) {
        let home = std::env::temp_dir().join(format!("ves-restore-{test}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&home);
        let data = home.join("projects");
        let work = work(&data).unwrap();
        fs::create_dir_all(&data).unwrap();
        fs::create_dir_all(work.join("projects")).unwrap();
        fs::write(data.join("store"), "old").unwrap();
        fs::write(work.join("projects/store"), "new").unwrap();
        (home, data, work)
    }
    fn store(folder: &Path) -> String {
        fs::read_to_string(folder.join("store")).unwrap()
    }
    fn folders(home: &Path) -> usize {
        fs::read_dir(home).unwrap().count()
    }

    #[test]
    fn a_restored_store_takes_the_place_and_the_old_one_stays() {
        let (home, data, work) = stores("done");
        let taken = home.join("projects before today");
        fs::create_dir(&taken).unwrap(); // Never replaced, even if it is empty.
        let before = swap(&data, &work, "today").unwrap();
        keep(&work).unwrap();
        go_back(&data).unwrap(); // Nothing is left to undo.
        assert_eq!((store(&data).as_str(), store(&before).as_str()), ("new", "old"));
        assert_eq!(before, home.join("projects before today (2)"));
        assert_eq!(folders(&home), 3);
        fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn a_restore_that_stops_anywhere_leaves_the_old_store_in_place() {
        // After the copy, after the note, after the first move, and after the second.
        for step in 0..4 {
            let (home, data, work) = stores(&format!("step-{step}"));
            let before = home.join("projects before today");
            if step > 0 {
                fs::write(work.join("before"), "projects before today").unwrap();
            }
            if step > 1 {
                fs::rename(&data, &before).unwrap();
            }
            if step > 2 {
                fs::rename(work.join("projects"), &data).unwrap();
            }
            go_back(&data).unwrap();
            assert_eq!((store(&data).as_str(), folders(&home)), ("old", 1), "step {step}");
            fs::remove_dir_all(home).unwrap();
        }
    }

    #[test]
    fn a_failed_move_is_undone() {
        let (home, data, work) = stores("failed");
        fs::remove_dir_all(work.join("projects")).unwrap();
        assert!(swap(&data, &work, "today").is_err());
        assert!(!data.exists());
        go_back(&data).unwrap();
        assert_eq!((store(&data).as_str(), folders(&home)), ("old", 1));
        fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn a_note_can_only_name_a_folder_that_a_restore_made() {
        let (home, data, work) = stores("note");
        for name in ["", "projects", "projects before ../elsewhere", "elsewhere"] {
            fs::create_dir_all(home.join("elsewhere")).unwrap();
            fs::create_dir_all(&work).unwrap();
            fs::write(work.join("before"), name).unwrap();
            go_back(&data).unwrap();
            assert_eq!(store(&data), "old", "{name}");
            assert!(home.join("elsewhere").exists());
        }
        fs::remove_dir_all(home).unwrap();
    }
}
