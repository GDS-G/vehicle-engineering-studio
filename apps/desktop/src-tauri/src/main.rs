// Desktop shell. It starts the VES API as a sidecar and makes every request on behalf of the page,
// so the page never holds the token and the API needs no CORS headers.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::{self, OpenOptions};
use std::io::{self, BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Mutex, OnceLock};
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

static SIDECAR: OnceLock<Result<Sidecar, String>> = OnceLock::new();
static CHILD: Mutex<Option<Child>> = Mutex::new(None);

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

/// Starts the API and reports its address once. Then keeps reading its log until it stops,
/// because a full pipe would block the API.
fn run_sidecar(data: PathBuf) -> Result<(), String> {
    let mut secret = [0u8; 32];
    getrandom::fill(&mut secret).map_err(|e| format!("No secure random source: {e}"))?;
    let token: String = secret.iter().map(|b| format!("{b:02x}")).collect();
    let beside = std::env::current_exe().ok().and_then(|app| installed(app.parent()?));
    let by_installer = matches!(bundle_type(), Some(BundleType::Nsis));
    let Service { python: program, script } = service(beside, by_installer)?;
    let mut command = Command::new(&program);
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
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let mut child = command
        .spawn()
        .map_err(|e| format!("The VES API could not start from {}: {e}.", program.display()))?;
    let log = child.stderr.take().expect("stderr is piped");
    // The child holds its stdin pipe open. If this app dies, the pipe closes and the API stops.
    *CHILD.lock().unwrap() = Some(child);

    let mut last = String::new();
    for line in BufReader::new(log).lines().map_while(Result::ok) {
        if let Some(url) = api_url(&line) {
            let agent = ureq::Agent::config_builder()
                .http_status_as_error(false)
                .proxy(None) // The token must never go to a system proxy.
                .max_redirects(0)
                .timeout_global(Some(Duration::from_secs(20)))
                .build()
                .into();
            let _ = SIDECAR.set(Ok(Sidecar { url, token: token.clone(), agent }));
        }
        last = line;
    }
    Err(format!("The VES API stopped before it was ready. {last}"))
}

#[derive(Serialize)]
struct Answer {
    status: u16,
    body: String,
}

/// Sends one request and returns the status and the bytes of the answer.
fn call(method: &str, path: &str, body: Option<String>) -> Result<(u16, Vec<u8>), String> {
    let api = SIDECAR.wait().as_ref().map_err(Clone::clone)?;
    let url = format!("{}{path}", api.url);
    let bearer = format!("Bearer {}", api.token);
    let sent = match method {
        "GET" => api.agent.get(&url).header("authorization", &bearer).call(),
        "POST" => api
            .agent
            .post(&url)
            .header("authorization", &bearer)
            .header("content-type", "application/json")
            .send(body.unwrap_or_default()),
        "DELETE" => api.agent.delete(&url).header("authorization", &bearer).call(),
        _ => return Err("This method is not allowed.".into()),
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
        return Err("Only files that jobs left can be deleted.".into());
    }
    call(method, path, body).map(text)
}

/// The window may delete what one job left on the disk, and nothing else.
fn deletable(path: &str) -> bool {
    path.strip_prefix("/v1/jobs/").and_then(|rest| rest.strip_suffix("/kept-files")).is_some_and(is_job_id)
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

fn is_job_id(text: &str) -> bool {
    text.len() == 36 && text.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-')
}

/// The path of one job file. The names that jobs write need no escaping, so nothing else is accepted.
fn job_file_path(job_id: &str, name: &str) -> Option<String> {
    let plain = name.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b));
    (is_job_id(job_id) && plain && !name.is_empty() && !name.starts_with('.'))
        .then(|| format!("/v1/jobs/{job_id}/artifacts/{name}"))
}

/// One output file of a job, as bytes. Text answers would damage it.
#[tauri::command]
async fn job_file(job_id: String, name: String) -> Result<tauri::ipc::Response, NoFile> {
    let path = job_file_path(&job_id, &name)
        .ok_or_else(|| NoFile::Failed("This is not the name of a job file.".into()))?;
    let answer = tauri::async_runtime::spawn_blocking(move || call("GET", &path, None))
        .await
        .map_err(|e| NoFile::Failed(e.to_string()))?
        .map_err(NoFile::Failed)?;
    match answer {
        (200, bytes) => Ok(tauri::ipc::Response::new(bytes)),
        refused => Err(NoFile::Refused(text(refused))),
    }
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
    let get = |path: &str| match call("GET", path, None).map_err(NoFile::Failed)? {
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

fn main() {
    // WebView2 adds this variable to its own arguments, so it could open a debugging port that lets
    // another program control the window.
    // SAFETY: no other thread has started yet.
    #[cfg(windows)]
    unsafe {
        std::env::remove_var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS")
    };
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![api_request, job_file, save_job_file])
        .setup(|app| {
            let data = match std::env::var_os("VES_DATA_DIR") {
                Some(path) => PathBuf::from(path),
                None => app.path().app_data_dir()?.join("projects"),
            };
            std::thread::spawn(move || {
                if let Err(reason) = run_sidecar(data) {
                    // Ignored if the API was ready before. Later requests then report no answer.
                    let _ = SIDECAR.set(Err(reason));
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("the desktop shell could not start")
        .run(|_, event| {
            if let RunEvent::Exit = event {
                if let Some(mut child) = CHILD.lock().unwrap().take() {
                    let _ = child.kill();
                    let _ = child.wait();
                }
            }
        });
}

#[cfg(test)]
mod tests {
    use super::{api_url, deletable, file_name, installed, job_file_path, recorded_hash, service, sha256, write_new};
    use std::fs;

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
