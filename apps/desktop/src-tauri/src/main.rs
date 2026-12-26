// Desktop shell. It starts the VES API as a sidecar and makes every request on behalf of the page,
// so the page never holds the token and the API needs no CORS headers.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod restore;

use std::fs::{self, OpenOptions};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Condvar, Mutex, OnceLock};
use std::time::Duration;

use serde::Serialize;
use sha2::{Digest, Sha256};
use tauri::utils::{config::BundleType, platform::bundle_type};
use tauri::{Manager, RunEvent};

struct Sidecar {
    url: String,
    token: String,
    agent: ureq::Agent,
}

/// The API that answers now, or why there is none. None while it starts. run counts the starts.
struct Api {
    run: u64,
    state: Option<Result<Arc<Sidecar>, String>>,
}

static API: Mutex<Api> = Mutex::new(Api { run: 0, state: None });
static SETTLED: Condvar = Condvar::new();
static CHILD: Mutex<Option<Child>> = Mutex::new(None);
/// The command that unpacks a backup. It stops with the window.
static UNPACKING: Mutex<Option<Child>> = Mutex::new(None);
/// The folder with all projects.
static DATA: OnceLock<PathBuf> = OnceLock::new();

/// What runs the VES service: a Python and the script to start with it.
struct Service {
    python: PathBuf,
    script: PathBuf,
}

/// An installed app has both beside itself, and then uses nothing else on the computer.
fn installed(folder: &Path) -> Option<Service> {
    let python = folder.join(if cfg!(windows) { "python/python.exe" } else { "python/bin/python3" });
    let script = folder.join("service/serve.py");
    (python.is_file() && script.is_file()).then_some(Service { python, script })
}

/// Without them, a developer runs the app from a repository checkout.
fn checkout() -> Service {
    let repo = std::env::var_os("VES_REPO")
        .map(PathBuf::from)
        .unwrap_or_else(|| Path::new(env!("CARGO_MANIFEST_DIR")).join("../../.."));
    let own = if cfg!(windows) { ".venv/Scripts/python.exe" } else { ".venv/bin/python" };
    let python = std::env::var_os("VES_PYTHON").map(PathBuf::from).unwrap_or_else(|| repo.join(own));
    Service { python, script: repo.join("apps/desktop/sidecar/serve.py") }
}

/// The installer marks its program. One with missing files must not look for a repository.
fn service(beside: Option<Service>, by_installer: bool) -> Result<Service, String> {
    match beside {
        Some(own) => Ok(own),
        None if by_installer => Err("Files of the program are missing. Install it again. Your projects are not affected.".into()),
        None => Ok(checkout()),
    }
}

/// Finds the API address in one line of its log. On Windows the line can contain colour codes around
/// the address, because Python treats the null device used for stdout as a terminal.
fn api_url(line: &str) -> Option<String> {
    const HOST: &str = "http://127.0.0.1:";
    let rest = &line[line.find(HOST)? + HOST.len()..];
    let end = rest.find(|c: char| !c.is_ascii_digit()).unwrap_or(rest.len());
    (end > 0).then(|| format!("{HOST}{}", &rest[..end]))
}

/// The message in an error of the service, which is one line of JSON.
fn error_message(json: &str) -> Option<String> {
    let error: serde_json::Value = serde_json::from_str(json).ok()?;
    Some(error["error"]["message"].as_str()?.to_string())
}

/// The Python that runs VES and the script for its API. Without a console window.
fn python() -> Result<(Command, PathBuf), String> {
    let beside = std::env::current_exe().ok().and_then(|app| installed(app.parent()?));
    let by_installer = matches!(bundle_type(), Some(BundleType::Nsis));
    let Service { python: program, script } = service(beside, by_installer)?;
    #[cfg_attr(not(windows), allow(unused_mut))]
    let mut command = Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    Ok((command, script))
}

/// Which store the API opens.
enum Store {
    /// The present one. A restore that did not get finished is undone first.
    Present,
    /// The same, for a restore that holds the lock already.
    Back(fs::File),
    /// A restored one that does not count yet.
    Restored,
}

/// Starts the API for the folder with all projects. Requests wait until it is ready.
fn start(data: &'static Path, store: Store) {
    let run = {
        let mut api = API.lock().unwrap();
        api.run += 1;
        api.state = None;
        api.run
    };
    std::thread::spawn(move || {
        let undo = || {
            let lock = match store {
                Store::Restored => return Ok(None),
                Store::Back(lock) => lock,
                Store::Present if !restore::work(data).exists() => return Ok(None),
                Store::Present => restore::lock(data)?,
            };
            restore::go_back(data).map(|()| Some(lock))
        };
        if let Err(reason) = undo().and_then(|lock| run_sidecar(data, run, lock)) {
            settle(run, Err(reason));
        }
    });
}

/// Only the first result of the newest start counts. If the API stops later, requests report no answer.
fn settle(run: u64, result: Result<Sidecar, String>) {
    let mut api = API.lock().unwrap();
    if api.run == run && api.state.is_none() {
        api.state = Some(result.map(Arc::new));
        SETTLED.notify_all();
    }
}

fn sidecar() -> Result<Arc<Sidecar>, String> {
    let api = SETTLED.wait_while(API.lock().unwrap(), |api| api.state.is_none()).unwrap();
    api.state.clone().expect("it has settled")
}

/// The same during a restore. A service that neither starts nor stops must not hold the projects.
fn sidecar_soon() -> Result<Arc<Sidecar>, String> {
    let api = API.lock().unwrap();
    let (api, _) = SETTLED.wait_timeout_while(api, Duration::from_secs(180), |api| api.state.is_none()).unwrap();
    api.state.clone().unwrap_or_else(|| Err("The VES API did not start.".into()))
}

fn stop(child: &Mutex<Option<Child>>) {
    if let Some(mut child) = child.lock().unwrap().take() {
        let _ = child.kill();
        let _ = child.wait();
    }
}

/// Starts the API and reports its address once. Then keeps reading its log until it stops,
/// because a full pipe would block the API. With the lock of a restore that was undone, it first reads the projects.
fn run_sidecar(data: &Path, run: u64, mut lock: Option<fs::File>) -> Result<(), String> {
    let mut secret = [0u8; 32];
    getrandom::fill(&mut secret).map_err(|e| format!("No secure random source: {e}"))?;
    let token: String = secret.iter().map(|b| format!("{b:02x}")).collect();
    let (mut command, script) = python()?;
    command
        .arg(script)
        .arg("--data-dir")
        .arg(data)
        // Port 0 lets the API bind any free port itself, so no other process can take it first.
        .args(["serve", "--port", "0"])
        .env("VES_API_TOKEN", &token)
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::piped());
    let mut child = command
        .spawn()
        .map_err(|e| format!("The VES API could not start from {}: {e}.", command.get_program().display()))?;
    let log = child.stderr.take().expect("stderr is piped");
    // The child holds its stdin pipe open. If this app dies, the pipe closes and the API stops.
    *CHILD.lock().unwrap() = Some(child);

    let (mut last, mut reason) = (String::new(), None);
    for line in BufReader::new(log).lines().map_while(Result::ok) {
        if let Some(url) = api_url(&line) {
            let agent = ureq::Agent::config_builder()
                .http_status_as_error(false)
                .proxy(None) // The token must never go to a system proxy.
                .max_redirects(0)
                .build()
                .into();
            let api = Sidecar { url, token: token.clone(), agent };
            if lock.is_some() && projects(&api).is_ok() {
                let _ = restore::done(data); // If this fails, the next start tries again.
            }
            lock = None;
            settle(run, Ok(api));
        }
        reason = error_message(&line).or(reason);
        last = line;
    }
    Err(format!("The VES API stopped before it was ready. {}", reason.unwrap_or(last)))
}

#[derive(Serialize)]
struct Answer {
    status: u16,
    body: String,
}

/// What a request carries.
enum Body {
    Json(String),
    File(Vec<u8>),
}

/// Sends one request and returns the status and the bytes of the answer. limit replaces the usual 20 seconds.
fn call(method: &str, path: &str, body: Option<Body>, limit: Option<Duration>) -> Result<(u16, Vec<u8>), String> {
    ask(&*sidecar()?, method, path, body, limit)
}

fn ask(
    api: &Sidecar,
    method: &str,
    path: &str,
    body: Option<Body>,
    limit: Option<Duration>,
) -> Result<(u16, Vec<u8>), String> {
    if !["GET", "POST", "PUT", "DELETE"].contains(&method) {
        return Err("This method is not allowed.".into());
    }
    let (kind, bytes) = match body {
        Some(Body::File(bytes)) => ("application/octet-stream", bytes),
        Some(Body::Json(text)) => ("application/json", text.into_bytes()),
        None => ("application/json", Vec::new()),
    };
    let mut request = ureq::http::Request::builder()
        .method(method)
        .uri(format!("{}{path}", api.url))
        .header("authorization", format!("Bearer {}", api.token));
    let limit = Some(limit.unwrap_or(Duration::from_secs(20)));
    let agent = &api.agent;
    let sent = if method == "POST" || method == "PUT" {
        request = request.header("content-type", kind);
        let request = request.body(bytes).map_err(|e| e.to_string())?;
        agent.run(agent.configure_request(request).timeout_global(limit).build())
    } else {
        let request = request.body(()).map_err(|e| e.to_string())?;
        agent.run(agent.configure_request(request).timeout_global(limit).build())
    };
    let mut answer = sent.map_err(|_| "The VES API did not answer.".to_string())?;
    let status = answer.status().as_u16();
    // The default limit is 10 MB. Snapshots of large assemblies can exceed it.
    let bytes = answer
        .body_mut()
        .with_config()
        .limit(256 * 1024 * 1024)
        .read_to_vec()
        .map_err(|_| "The VES API answer was cut off.".to_string())?;
    Ok((status, bytes))
}

fn text((status, bytes): (u16, Vec<u8>)) -> Answer {
    Answer { status, body: String::from_utf8_lossy(&bytes).into_owned() }
}

fn forward(method: &str, path: &str, body: Option<String>) -> Result<Answer, String> {
    if !path.starts_with("/v1/") {
        return Err("Only VES API paths are allowed.".into());
    }
    if method == "DELETE" && !deletable(path) {
        return Err("The window cannot delete this.".into());
    }
    call(method, path, body.map(Body::Json), None).map(text)
}

/// The window may delete what one job left on the disk, and drawings and their places. Nothing else.
fn deletable(path: &str) -> bool {
    if let Some(rest) = path.strip_prefix("/v1/jobs/") {
        return rest.strip_suffix("/kept-files").is_some_and(is_id);
    }
    let Some((project, rest)) = path.strip_prefix("/v1/projects/").and_then(|rest| rest.split_once('/')) else {
        return false;
    };
    let drawing = rest.strip_prefix("drawings/").map(|name| name.strip_suffix("?in_use=true").unwrap_or(name));
    let place = rest.strip_prefix("drawing-views/").and_then(|rest| rest.split_once("?expected_version="));
    is_id(project)
        && (drawing.is_some_and(is_digest)
            || place.is_some_and(|(view, version)| {
                ["front", "rear", "left", "right", "top", "under"].contains(&view)
                    && !version.is_empty()
                    && version.bytes().all(|b| b.is_ascii_digit())
            }))
}

#[tauri::command]
async fn api_request(method: String, path: String, body: Option<String>) -> Result<Answer, String> {
    tauri::async_runtime::spawn_blocking(move || forward(&method, &path, body))
        .await
        .map_err(|e| e.to_string())?
}

/// Why a file was not returned: the API refused, or a sentence that says what went wrong.
#[derive(Serialize)]
#[serde(untagged)]
enum NoFile {
    Refused(Answer),
    Failed(String),
}

fn is_id(text: &str) -> bool {
    text.len() == 36 && text.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-')
}

fn is_digest(text: &str) -> bool {
    text.strip_prefix("sha256:")
        .is_some_and(|hex| hex.len() == 64 && hex.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')))
}

/// The path of one kept drawing.
fn drawing_path(project_id: &str, sha256: &str) -> Option<String> {
    (is_id(project_id) && is_digest(sha256)).then(|| format!("/v1/projects/{project_id}/drawings/{sha256}"))
}

/// The path that keeps a drawing. The page has escaped the name, so it cannot add to the address.
fn keep_path(project_id: &str, sha256: &str, name: &str) -> Option<String> {
    let escaped = name.bytes().all(|b| b.is_ascii_alphanumeric() || b"%-_.!~*'()".contains(&b));
    drawing_path(project_id, sha256).filter(|_| escaped && !name.is_empty()).map(|path| format!("{path}?name={name}"))
}

/// The path of one job file. The names that jobs write need no escaping, so nothing else is accepted.
fn job_file_path(job_id: &str, name: &str) -> Option<String> {
    let plain = name.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b));
    (is_id(job_id) && plain && !name.is_empty() && !name.starts_with('.'))
        .then(|| format!("/v1/jobs/{job_id}/artifacts/{name}"))
}

/// A file of the API, as bytes. Text answers would damage it.
async fn file(path: Option<String>, limit: Option<Duration>) -> Result<tauri::ipc::Response, NoFile> {
    let path = path.ok_or_else(|| NoFile::Failed("This is not the name of a file.".into()))?;
    let answer = tauri::async_runtime::spawn_blocking(move || call("GET", &path, None, limit))
        .await
        .map_err(|e| NoFile::Failed(e.to_string()))?
        .map_err(NoFile::Failed)?;
    match answer {
        (200, bytes) => Ok(tauri::ipc::Response::new(bytes)),
        refused => Err(NoFile::Refused(text(refused))),
    }
}

/// One output file of a job.
#[tauri::command]
async fn job_file(job_id: String, name: String) -> Result<tauri::ipc::Response, NoFile> {
    file(job_file_path(&job_id, &name), None).await
}

/// A drawing can have 64 MiB, and a disk can be slow.
const DRAWING_TIME: Option<Duration> = Some(Duration::from_secs(300));

/// One drawing that the project keeps.
#[tauri::command]
async fn drawing_file(project_id: String, sha256: String) -> Result<tauri::ipc::Response, NoFile> {
    file(drawing_path(&project_id, &sha256), DRAWING_TIME).await
}

/// Gives a drawing to the project. The page sends its bytes unchanged, and names it in the headers.
#[tauri::command]
async fn keep_drawing(request: tauri::ipc::Request<'_>) -> Result<Answer, String> {
    let header = |name: &str| request.headers().get(name).and_then(|value| value.to_str().ok()).unwrap_or_default();
    let path = keep_path(header("x-project"), header("x-digest"), header("x-name"))
        .ok_or("This is not a drawing of a project.")?;
    let tauri::ipc::InvokeBody::Raw(bytes) = request.body() else {
        return Err("The drawing did not arrive as a file.".into());
    };
    let body = Body::File(bytes.clone());
    tauri::async_runtime::spawn_blocking(move || call("PUT", &path, Some(body), DRAWING_TIME))
        .await
        .map_err(|e| e.to_string())?
        .map(text)
}

fn sha256(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect()
}

/// The hash that the job recorded for one of its files.
fn recorded_hash(job: &[u8], name: &str) -> Option<String> {
    let job: serde_json::Value = serde_json::from_slice(job).ok()?;
    let file = job["artifacts"].as_array()?.iter().find(|file| file["name"] == name)?;
    Some(file["artifact_id"].as_str()?.trim_start_matches("sha256:").to_string())
}

/// Windows gives some names to devices, whatever their ending, and drops a dot at the end.
fn file_name(name: &str) -> String {
    let name = name.trim_end_matches('.');
    let stem = name.split('.').next().unwrap_or_default().to_ascii_lowercase();
    let port = stem.len() == 4
        && (stem.starts_with("com") || stem.starts_with("lpt"))
        && stem.ends_with(|c: char| c.is_ascii_digit());
    let device = port || ["con", "prn", "aux", "nul"].contains(&stem.as_str());
    if device { format!("_{name}") } else { name.to_string() }
}

/// Writes a new file and never touches an existing one: "a.step" is followed by "a (1).step".
fn write_new(folder: &Path, name: &str, bytes: &[u8]) -> io::Result<PathBuf> {
    let (stem, ending) = match name.rfind('.') {
        Some(dot) if dot > 0 => name.split_at(dot),
        _ => (name, ""),
    };
    for n in 0..1000 {
        let free = if n == 0 { name.to_string() } else { format!("{stem} ({n}){ending}") };
        let path = folder.join(free);
        let mut file = match OpenOptions::new().write(true).create_new(true).open(&path) {
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
            file => file?,
        };
        let written = file.write_all(bytes).and_then(|()| file.sync_all());
        drop(file);
        // A damaged file must not stay behind and look like a good one.
        let checked = written.and_then(|()| fs::read(&path)).and_then(|now| {
            if now == bytes { Ok(()) } else { Err(io::Error::other("it changed while it was written")) }
        });
        if let Err(e) = checked {
            let _ = fs::remove_file(&path);
            return Err(e);
        }
        return Ok(path);
    }
    Err(io::Error::other("there are too many files with this name"))
}

/// Saves one output file of a job in the Downloads folder and returns its full path. The page
/// chooses only the job and the file, never a folder.
fn save(folder: &Path, job_id: &str, name: &str) -> Result<String, NoFile> {
    let failed = |reason: &str| NoFile::Failed(reason.to_string());
    let path = job_file_path(job_id, name).ok_or_else(|| failed("This is not the name of a job file."))?;
    let get = |path: &str| match call("GET", path, None, None).map_err(NoFile::Failed)? {
        (200, bytes) => Ok(bytes),
        refused => Err(NoFile::Refused(text(refused))),
    };
    let hash = recorded_hash(&get(&format!("/v1/jobs/{job_id}"))?, name)
        .ok_or_else(|| failed("The job has no such file."))?;
    let bytes = get(&path)?;
    if sha256(&bytes) != hash {
        return Err(failed("The file is not the one that the job made."));
    }
    let saved = write_new(folder, &file_name(name), &bytes)
        .map_err(|e| NoFile::Failed(format!("The file could not be saved in {}: {e}.", folder.display())))?;
    Ok(saved.display().to_string())
}

#[tauri::command]
async fn save_job_file(app: tauri::AppHandle, job_id: String, name: String) -> Result<String, NoFile> {
    let folder = app
        .path()
        .download_dir()
        .map_err(|_| NoFile::Failed("This computer has no Downloads folder.".into()))?;
    tauri::async_runtime::spawn_blocking(move || save(&folder, &job_id, &name))
        .await
        .map_err(|e| NoFile::Failed(e.to_string()))?
}

/// The page suggests plain names, never a folder.
fn is_plain(name: &str) -> bool {
    let plain = name.bytes().all(|b| b.is_ascii_alphanumeric() || b" .-".contains(&b));
    let end = |c: char| c.is_ascii_alphanumeric();
    plain && name.starts_with(end) && name.ends_with(end)
}

fn is_backup_name(name: &str) -> bool {
    is_plain(name) && name.ends_with(".zip")
}

/// Asks the person where to save a backup. None if they changed their mind.
#[cfg(windows)]
fn backup_place(window: &tauri::WebviewWindow, name: &str) -> Result<Option<PathBuf>, String> {
    let dialog = rfd::FileDialog::new().set_parent(window).set_title("Save a backup of all projects");
    Ok(dialog.set_file_name(name).add_filter("Backup", &["zip"]).save_file())
}

/// The packaged app is for Windows. Elsewhere, only developers run the window.
#[cfg(not(windows))]
fn backup_place(window: &tauri::WebviewWindow, name: &str) -> Result<Option<PathBuf>, String> {
    let folder = window.path().download_dir().map_err(|_| "This computer has no Downloads folder.")?;
    Ok(Some(folder.join(name)))
}

/// The `ves` command line. It has no part in the API, and goes on if the window closes.
fn ves() -> Result<Command, NoFile> {
    let (mut command, _) = python().map_err(NoFile::Failed)?;
    command.args(["-I", "-m", "ves.cli"]).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    Ok(command)
}

fn not_started(e: io::Error) -> NoFile {
    NoFile::Failed(format!("The command could not be started: {e}."))
}

/// The JSON report of a command, or why it gave none.
fn report(stdout: &[u8], stderr: &[u8]) -> Result<String, NoFile> {
    let report = String::from_utf8_lossy(stdout).into_owned();
    if !report.trim().is_empty() {
        return Ok(report);
    }
    let log = String::from_utf8_lossy(stderr);
    Err(match log.lines().rev().find(|line| line.starts_with("{\"error\"")) {
        Some(error) => NoFile::Refused(Answer { status: 409, body: error.to_string() }),
        None => NoFile::Failed(format!("The command stopped. {}", log.lines().last().unwrap_or_default())),
    })
}

/// Runs `ves backup`, which copies the store while the API goes on, reads the file back and never replaces one.
/// If the window closes meanwhile, the backup still gets finished.
fn run_backup(data: &Path, place: &Path, allow_damaged: bool) -> Result<String, NoFile> {
    let mut command = ves()?;
    command.arg("--data-dir").arg(data).arg("backup").arg(place);
    if allow_damaged {
        command.arg("--allow-damaged");
    }
    let done = command.output().map_err(not_started)?;
    report(&done.stdout, &done.stderr)
}

/// Saves all projects in one file, at a place that only the person chooses.
#[tauri::command]
async fn back_up(window: tauri::WebviewWindow, name: String, allow_damaged: bool) -> Result<Option<String>, NoFile> {
    if !is_backup_name(&name) {
        return Err(NoFile::Failed("This is not a name for a backup.".into()));
    }
    tauri::async_runtime::spawn_blocking(move || {
        let data = DATA.get().ok_or_else(|| NoFile::Failed("The folder of the projects is not known.".into()))?;
        match backup_place(&window, &name).map_err(NoFile::Failed)? {
            Some(place) => run_backup(data, &place, allow_damaged).map(Some),
            None => Ok(None),
        }
    })
    .await
    .map_err(|e| NoFile::Failed(e.to_string()))?
}

/// The newest choice of a backup. The page makes up a key for each choice, and never names a file.
struct Choice {
    key: String,
    /// Set once the file was checked.
    file: Option<PathBuf>,
}

static CHOSEN: Mutex<Option<Choice>> = Mutex::new(None);

#[cfg(windows)]
fn chosen_backup(window: &tauri::WebviewWindow) -> Result<Option<PathBuf>, String> {
    let dialog = rfd::FileDialog::new().set_parent(window).set_title("Choose a backup");
    Ok(dialog.add_filter("Backup", &["zip"]).pick_file())
}

/// Where only developers run the window, this is the newest backup in the Downloads folder.
#[cfg(not(windows))]
fn chosen_backup(window: &tauri::WebviewWindow) -> Result<Option<PathBuf>, String> {
    let folder = window.path().download_dir().map_err(|_| "This computer has no Downloads folder.")?;
    let files = fs::read_dir(folder).map_err(|e| e.to_string())?.flatten().map(|file| file.path());
    let backups = files.filter(|path| path.file_name().and_then(|n| n.to_str()).is_some_and(is_backup_name));
    Ok(backups.max_by_key(|path| path.metadata().and_then(|file| file.modified()).ok()))
}

/// Asks for a backup and reads all of it. Returns the report of `ves verify-backup`, and changes nothing.
#[tauri::command]
async fn choose_backup(window: tauri::WebviewWindow, key: String) -> Result<Option<String>, NoFile> {
    *CHOSEN.lock().unwrap() = Some(Choice { key: key.clone(), file: None });
    tauri::async_runtime::spawn_blocking(move || {
        let Some(file) = chosen_backup(&window).map_err(NoFile::Failed)? else { return Ok(None) };
        let done = ves()?.arg("verify-backup").arg(&file).output().map_err(not_started)?;
        let report = report(&done.stdout, &done.stderr)?;
        // The check of an earlier choice can end later. It must not take the place of this one.
        if let Some(choice) = CHOSEN.lock().unwrap().as_mut().filter(|choice| choice.key == key) {
            choice.file = Some(file);
        }
        Ok(Some(report))
    })
    .await
    .map_err(|e| NoFile::Failed(e.to_string()))?
}

const PAGE: usize = 500; // The most the API returns at once.

fn list(api: &Sidecar, path: &str) -> Result<Vec<serde_json::Value>, String> {
    match ask(api, "GET", path, None, None)? {
        (200, bytes) => serde_json::from_slice(&bytes).map_err(|e| e.to_string()),
        (_, bytes) => {
            let body = String::from_utf8_lossy(&bytes).into_owned();
            Err(error_message(&body).unwrap_or(body))
        }
    }
}

/// The ID and the name of every project.
fn projects(api: &Sidecar) -> Result<Vec<(String, String)>, String> {
    let mut all: Vec<(String, String)> = Vec::new();
    loop {
        let after = all.last().map(|(id, _)| format!("&after={id}")).unwrap_or_default();
        let page = list(api, &format!("/v1/projects?limit={PAGE}{after}"))?;
        for project in &page {
            let id = project["project_id"].as_str().ok_or("A project has no ID.")?;
            all.push((id.into(), project["name"].as_str().unwrap_or(id).into()));
        }
        if page.len() < PAGE {
            return Ok(all);
        }
    }
}

/// The names of the projects with a job that waits or runs.
fn open_jobs(api: &Sidecar, projects: &[(String, String)]) -> Result<Vec<String>, String> {
    let mut open = Vec::new();
    for (id, name) in projects {
        let jobs = list(api, &format!("/v1/projects/{id}/jobs?limit={PAGE}"))?;
        if jobs.iter().any(|job| matches!(job["status"].as_str(), Some("queued" | "running"))) {
            open.push(name.clone());
        }
    }
    Ok(open)
}

fn counted(n: usize) -> String {
    if n == 1 { "1 project".into() } else { format!("{n} projects") }
}

/// Counts the present projects, or gives None if they cannot be read. Refuses while a job waits or runs, because it
/// would stop in the middle. Damaged projects may not tell. Then only a person who knows that (unreadable) can go on,
/// because that is when they need a backup most.
fn ready_to_restore(unreadable: bool) -> Result<Option<usize>, NoFile> {
    let read = || {
        let api = sidecar()?;
        let projects = projects(&api)?;
        let open = open_jobs(&api, &projects);
        Ok((projects.len(), open))
    };
    let (count, reason) = match read() {
        Ok((count, Ok(open))) if open.is_empty() => return Ok(Some(count)),
        Ok((_, Ok(open))) => {
            let names = open.join(", ");
            let message = format!("A job still runs or waits. Let it end, or cancel it in the Jobs tab of: {names}.");
            return Err(NoFile::Failed(message));
        }
        Ok((count, Err(reason))) => (Some(count), reason),
        Err(reason) => (None, reason),
    };
    if unreadable {
        return Ok(count);
    }
    let error = serde_json::json!({ "error": { "code": "present_unreadable", "message": reason } });
    Err(NoFile::Refused(Answer { status: 409, body: error.to_string() }))
}

/// Unpacks the backup with `ves restore`, which checks every file. Returns how many projects it has.
fn unpack(file: &Path, new: &Path, allow_damaged: bool) -> Result<usize, NoFile> {
    let mut command = ves()?;
    command.arg("restore").arg(file).arg(new);
    if allow_damaged {
        command.arg("--allow-damaged");
    }
    let mut child = command.spawn().map_err(not_started)?;
    let (mut out, mut log) = (child.stdout.take().expect("piped"), child.stderr.take().expect("piped"));
    *UNPACKING.lock().unwrap() = Some(child);
    let reader = std::thread::spawn(move || {
        let mut bytes = Vec::new();
        let _ = log.read_to_end(&mut bytes);
        bytes
    });
    let mut bytes = Vec::new();
    let _ = out.read_to_end(&mut bytes);
    let log = reader.join().unwrap_or_default();
    if let Some(mut child) = UNPACKING.lock().unwrap().take() {
        let _ = child.wait();
    }
    let report = report(&bytes, &log)?;
    let report: serde_json::Value = serde_json::from_str(&report).map_err(|e| NoFile::Failed(e.to_string()))?;
    let projects = report["projects"].as_u64().ok_or_else(|| NoFile::Failed("The backup does not tell its projects.".into()))?;
    Ok(projects as usize)
}

/// The present store stays in use until the restored one is complete, and comes back if that one does not work.
fn run_restore(
    data: &'static Path,
    file: &Path,
    stamp: &str,
    allow_damaged: bool,
    unreadable: bool,
) -> Result<String, NoFile> {
    let failed = |e: io::Error| NoFile::Failed(format!("{e}."));
    let lock = restore::lock(data).map_err(NoFile::Failed)?;
    // The note of an unfinished restore is the only way back to the projects from before. First, they return.
    if restore::noted(data).map_err(NoFile::Failed)?.is_some() {
        stop(&CHILD);
        let now = back_in_place(data, lock, None);
        return Err(NoFile::Failed(format!("An earlier restore was not finished. {now}")));
    }
    if !data.is_dir() {
        return Err(NoFile::Failed(format!("The folder {} is not there.", data.display())));
    }
    ready_to_restore(unreadable)?;
    let new = restore::prepare(data).map_err(failed)?;
    let ready = unpack(file, &new, allow_damaged).and_then(|expected| Ok((expected, ready_to_restore(unreadable)?)));
    let (expected, count) = ready.inspect_err(|_| {
        let _ = restore::clear(&restore::work(data)); // What stays goes at the next start.
    })?;
    stop(&CHILD);
    let done = restore::swap(data, &new, stamp).map_err(|e| format!("{e}.")).and_then(|before| {
        start_restored(data, expected)?;
        restore::done(data).map_err(|e| format!("{e}."))?;
        Ok(before)
    });
    done.map(|before| before.display().to_string()).map_err(|reason| {
        stop(&CHILD);
        NoFile::Failed(format!("{} {reason}", back_in_place(data, lock, count)))
    })
}

/// Undoes a restore, starts the API again, and says what is there now. was is how many projects there were before.
fn back_in_place(data: &'static Path, lock: fs::File, was: Option<usize>) -> String {
    start(data, Store::Back(lock));
    let now = sidecar_soon().and_then(|api| projects(&api)).map(|projects| projects.len());
    if let (Err(reason), Err(_) | Ok(Some(_))) = (&now, restore::noted(data)) {
        return reason.clone(); // It names the folder where they are.
    }
    let place = "The folder of your projects is in its place again";
    match (was, now) {
        (Some(was), Ok(now)) if was == now => format!("Your projects are as before: {}.", counted(now)),
        (Some(was), Ok(now)) => format!("{place}. It had {} and has {now} now.", counted(was)),
        (None, Ok(now)) => format!("{place}, with {}.", counted(now)),
        (Some(was), Err(reason)) => format!("{place}. It had {}, but cannot be read now. {reason}", counted(was)),
        (None, Err(reason)) => format!("{place}, but it cannot be read. {reason}"),
    }
}

/// Starts the API on the restored store, and counts its projects.
fn start_restored(data: &'static Path, expected: usize) -> Result<(), String> {
    start(data, Store::Restored);
    let found = sidecar_soon()
        .and_then(|api| projects(&api))
        .map_err(|reason| format!("The restored projects cannot be read. {reason}"))?;
    if found.len() == expected {
        return Ok(());
    }
    Err(format!("The backup has {}, but {} can be read.", counted(expected), found.len()))
}

/// The folders with projects from before a restore, newest first.
#[tauri::command]
async fn kept_projects() -> Vec<String> {
    let kept = DATA.get().map(|data| restore::kept(data)).unwrap_or_default();
    kept.iter().map(|folder| folder.display().to_string()).collect()
}

/// Puts the chosen backup in the place of the present projects. Returns the folder where those are now.
#[tauri::command]
async fn restore_backup(key: String, stamp: String, allow_damaged: bool, unreadable: bool) -> Result<String, NoFile> {
    if !is_plain(&stamp) {
        return Err(NoFile::Failed("This is not a name for a folder.".into()));
    }
    tauri::async_runtime::spawn_blocking(move || {
        let data = DATA.get().ok_or_else(|| NoFile::Failed("The folder of the projects is not known.".into()))?;
        let shown = CHOSEN.lock().unwrap().as_ref().filter(|choice| choice.key == key).and_then(|choice| choice.file.clone());
        let file = shown.ok_or_else(|| NoFile::Failed("Choose the backup again.".into()))?;
        run_restore(data, &file, &stamp, allow_damaged, unreadable)
    })
    .await
    .map_err(|e| NoFile::Failed(e.to_string()))?
}

fn main() {
    // WebView2 adds this variable to its own arguments, so it could open a debugging port that lets
    // another program control the window.
    // SAFETY: no other thread has started yet.
    #[cfg(windows)]
    unsafe {
        std::env::remove_var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS")
    };
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            api_request,
            job_file,
            save_job_file,
            drawing_file,
            keep_drawing,
            back_up,
            choose_backup,
            restore_backup,
            kept_projects
        ])
        .setup(|app| {
            let data = match std::env::var_os("VES_DATA_DIR") {
                Some(path) => PathBuf::from(path),
                None => app.path().app_data_dir()?.join("projects"),
            };
            let data = DATA.get_or_init(|| data);
            start(data, Store::Present);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("the desktop shell could not start")
        .run(|_, event| {
            if let RunEvent::Exit = event {
                stop(&UNPACKING);
                stop(&CHILD);
            }
        });
}

#[cfg(test)]
mod tests {
    use super::{
        api_url, deletable, drawing_path, error_message, file_name, installed, is_backup_name, job_file_path, keep_path, recorded_hash, service, sha256,
        write_new,
    };
    use std::fs;

    #[test]
    fn a_backup_gets_a_plain_name_and_no_folder() {
        assert!(is_backup_name("Studio backup 2026-12-25 15.30.zip"));
        for name in ["", ".zip", "-a.zip", "a.txt", "../a.zip", "a/b.zip", "a\\b.zip", "C:a.zip"] {
            assert!(!is_backup_name(name), "{name}");
        }
    }

    #[test]
    fn finds_the_address_in_plain_and_coloured_logs() {
        let expected = Some("http://127.0.0.1:50095".to_string());
        assert_eq!(api_url("Uvicorn running on http://127.0.0.1:50095 (Press CTRL+C)"), expected);
        // Logged by CI on Windows.
        let coloured = "Uvicorn running on \x1b[1mhttp://127.0.0.1:50095\x1b[0m (Press CTRL+C)";
        assert_eq!(api_url(coloured), expected);
        assert_eq!(api_url("Application startup complete."), None);
    }

    #[test]
    fn finds_the_reason_in_the_log() {
        let line = r#"{"error": {"code": "store_error", "message": "file is not a database"}}"#;
        assert_eq!(error_message(line).as_deref(), Some("file is not a database"));
        for line in ["  <no Python frame>", "3", "{}", ""] {
            assert_eq!(error_message(line), None);
        }
    }

    #[test]
    fn reaches_only_job_files() {
        let id = "0f8fad5b-d9cb-469f-a165-70867728950e";
        let expected = Some(format!("/v1/jobs/{id}/artifacts/assembly.glb"));
        assert_eq!(job_file_path(id, "assembly.glb"), expected);
        for (job, name) in [(id, ".."), (id, "a/b"), (id, "a?b"), (id, ""), ("../projects", "a"), ("", "a")] {
            assert_eq!(job_file_path(job, name), None, "{job} {name}");
        }
    }
    #[test]
    fn an_installed_app_uses_the_service_beside_it() {
        let folder = std::env::temp_dir().join(format!("ves installed {}", std::process::id()));
        let python = folder.join(if cfg!(windows) { "python/python.exe" } else { "python/bin/python3" });
        fs::create_dir_all(python.parent().unwrap()).unwrap();
        fs::write(&python, "").unwrap();
        assert!(installed(&folder).is_none(), "half a package is not used");
        fs::create_dir_all(folder.join("service")).unwrap();
        fs::write(folder.join("service/serve.py"), "").unwrap();
        let own = installed(&folder);
        assert_eq!(service(own, true).unwrap().python, python);
        assert!(service(None, true).is_err(), "a damaged installation uses nothing else");
        assert!(service(None, false).is_ok(), "a developer uses the repository");
        fs::remove_dir_all(folder).unwrap();
    }
    #[test]
    fn deletes_only_what_a_job_left() {
        let id = "0f8fad5b-d9cb-469f-a165-70867728950e";
        assert!(deletable(&format!("/v1/jobs/{id}/kept-files")));
        for path in [
            format!("/v1/jobs/{id}"),
            format!("/v1/projects/{id}"),
            format!("/v1/jobs/{id}/kept-files?all=1"),
            format!("/v1/jobs/../projects/{id}/kept-files"),
            "/v1/jobs//kept-files".into(),
        ] {
            assert!(!deletable(&path), "{path}");
        }
    }
    #[test]
    fn deletes_and_keeps_only_drawings_of_a_project() {
        let (id, digest) = ("0f8fad5b-d9cb-469f-a165-70867728950e", format!("sha256:{}", "0a".repeat(32)));
        let project = format!("/v1/projects/{id}");
        for path in [
            format!("{project}/drawings/{digest}"),
            format!("{project}/drawings/{digest}?in_use=true"),
            format!("{project}/drawing-views/left?expected_version=12"),
        ] {
            assert!(deletable(&path), "{path}");
        }
        for path in [
            format!("{project}/drawings"),
            format!("{project}/drawings/"),
            format!("{project}/drawings/{digest}/.."),
            format!("{project}/drawings/{digest}?in_use=true&x=1"),
            format!("{project}/drawing-views/left"),
            format!("{project}/drawing-views/../x?expected_version=1"),
            format!("{project}/drawing-views/left?expected_version=1&x"),
            format!("{project}/unused-drawings"),
            format!("/v1/projects/../drawings/{digest}"),
        ] {
            assert!(!deletable(&path), "{path}");
        }
        let own = format!("{project}/drawings/{digest}");
        assert_eq!(drawing_path(id, &digest), Some(own.clone()));
        assert_eq!(drawing_path(id, &digest.to_uppercase()), None);
        assert_eq!(keep_path(id, &digest, "side%20view.png"), Some(format!("{own}?name=side%20view.png")));
        for name in ["", "a&b", "a#b", "a b", "a?b", "a/b"] {
            assert_eq!(keep_path(id, &digest, name), None, "{name}");
        }
    }
    #[test]
    fn never_overwrites_a_file() {
        let folder = std::env::temp_dir().join(format!("ves-save-{}", std::process::id()));
        fs::create_dir_all(&folder).unwrap();
        let names: Vec<_> = [&b"one"[..], b"two", b"three"]
            .iter()
            .map(|bytes| write_new(&folder, "body.step", bytes).unwrap())
            .collect();
        for (path, (name, bytes)) in
            names.iter().zip([("body.step", "one"), ("body (1).step", "two"), ("body (2).step", "three")])
        {
            assert_eq!(path, &folder.join(name));
            assert_eq!(fs::read_to_string(path).unwrap(), bytes);
        }
        fs::remove_dir_all(&folder).unwrap();
        assert!(write_new(&folder, "body.step", b"x").is_err()); // The folder is gone.
    }

    #[test]
    fn keeps_clear_of_device_names() {
        for (name, expected) in [
            ("body.step", "body.step"),
            ("nul.step", "_nul.step"),
            ("COM1", "_COM1"),
            ("console.step", "console.step"),
            ("a.", "a"),
        ] {
            assert_eq!(file_name(name), expected);
        }
    }

    #[test]
    fn finds_the_recorded_hash() {
        let hash = sha256(b"abc");
        assert_eq!(hash, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
        let job = format!(r#"{{"artifacts":[{{"name":"a","artifact_id":"0"}},{{"name":"b","artifact_id":"sha256:{hash}"}}]}}"#);
        assert_eq!(recorded_hash(job.as_bytes(), "b"), Some(hash));
        assert_eq!(recorded_hash(job.as_bytes(), "c"), None);
        assert_eq!(recorded_hash(b"no", "b"), None);
    }
}
