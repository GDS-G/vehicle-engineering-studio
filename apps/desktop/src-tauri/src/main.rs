// Desktop shell. It starts the VES API as a sidecar and makes every request on behalf of the page,
// so the page never holds the token and the API needs no CORS headers.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Mutex, OnceLock};
use std::time::Duration;

use serde::Serialize;
use tauri::{Manager, RunEvent};

struct Sidecar {
    url: String,
    token: String,
    agent: ureq::Agent,
}

static SIDECAR: OnceLock<Result<Sidecar, String>> = OnceLock::new();
static CHILD: Mutex<Option<Child>> = Mutex::new(None);

/// The Python service is not bundled yet, so the shell runs it from a repository checkout.
fn repository() -> PathBuf {
    std::env::var_os("VES_REPO")
        .map(PathBuf::from)
        .unwrap_or_else(|| Path::new(env!("CARGO_MANIFEST_DIR")).join("../../.."))
}

fn python(repo: &Path) -> PathBuf {
    let bundled = if cfg!(windows) { ".venv/Scripts/python.exe" } else { ".venv/bin/python" };
    std::env::var_os("VES_PYTHON").map(PathBuf::from).unwrap_or_else(|| repo.join(bundled))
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
    let repo = repository();
    let program = python(&repo);
    let mut command = Command::new(&program);
    command
        .arg(repo.join("apps/desktop/sidecar/serve.py"))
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
        _ => return Err("Only GET and POST are allowed.".into()),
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
    call(method, path, body).map(text)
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

/// The path of one job file. The names that jobs write need no escaping, so nothing else is accepted.
fn job_file_path(job_id: &str, name: &str) -> Option<String> {
    let id = job_id.len() == 36 && job_id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-');
    let plain = name.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b));
    (id && plain && !name.is_empty() && !name.starts_with('.'))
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

fn main() {
    // WebView2 adds this variable to its own arguments, so it could open a debugging port that lets
    // another program control the window.
    // SAFETY: no other thread has started yet.
    #[cfg(windows)]
    unsafe {
        std::env::remove_var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS")
    };
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![api_request, job_file])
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
    use super::{api_url, job_file_path};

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
}
