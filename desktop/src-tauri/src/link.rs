// Finds Python, pairs Cutline Link and keeps it running while the app is open.
use std::ffi::OsStr;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Condvar, Mutex, MutexGuard};
use std::time::{Duration, Instant};

const NOT_PAIRED: i32 = 3; // exit code of `run` when this computer is not paired
const NO_PYTHON: &str = "Cutline needs Python 3.9 or newer (64-bit) to control DaVinci Resolve. \
    Download it from python.org/downloads, install it, then try again.";
const PAIR_FAILED: &str = "This computer could not be connected. \
    Check your internet connection, then try again with a new code.";
const FIRST_DELAY: Duration = Duration::from_secs(2);
const LONGEST_DELAY: Duration = Duration::from_secs(60);
const PYTHON_RETRY: Duration = Duration::from_secs(15);

#[derive(serde::Serialize)]
pub struct LinkStatus {
    running: bool,
    python: bool,
}

struct State {
    python: Option<PathBuf>,
    child: Option<Child>,
    may_run: bool, // false once the helper said it is not paired
    pairing: bool,
    quitting: bool,
}

pub struct Link {
    script: PathBuf,
    state: Mutex<State>,
    wake: Condvar,
}

impl Link {
    pub fn new(script: PathBuf) -> Self {
        Link {
            script: plain_path(script),
            state: Mutex::new(State {
                python: None,
                child: None,
                may_run: true,
                pairing: false,
                quitting: false,
            }),
            wake: Condvar::new(),
        }
    }

    fn lock(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn status(&self) -> LinkStatus {
        let state = self.lock();
        LinkStatus {
            running: state.child.is_some(),
            python: state.python.is_some(),
        }
    }

    pub fn quit(&self) {
        let mut state = self.lock();
        state.quitting = true;
        stop_child(&mut state);
        drop(state);
        self.wake.notify_all();
    }

    pub fn pair(&self, code: &str) -> Result<(), String> {
        if !valid_code(code) {
            return Err("That code is not right. It looks like ABCD-EFGH.".to_string());
        }
        let python = self.python().ok_or_else(|| NO_PYTHON.to_string())?;
        {
            let mut state = self.lock();
            if state.pairing {
                return Err("Cutline is already connecting. Wait a moment.".to_string());
            }
            state.pairing = true;
            // The old helper must not see its old token refused and then forget the new one.
            stop_child(&mut state);
        }
        let result = python_command(&python)
            .arg(&self.script)
            .args(["pair", code, "--no-run"])
            .output();

        let mut state = self.lock();
        state.pairing = false;
        let outcome = match result {
            Ok(output) if output.status.success() => {
                state.may_run = true;
                Ok(())
            }
            Ok(output) => Err(reason(&output.stderr)),
            Err(_) => {
                state.python = None; // removed or replaced since we found it
                Err(NO_PYTHON.to_string())
            }
        };
        drop(state);
        self.wake.notify_all();
        outcome
    }

    /// The Python found earlier, or a new look for one (it may just have been installed).
    fn python(&self) -> Option<PathBuf> {
        let known = self.lock().python.clone();
        if known.is_some() {
            return known;
        }
        let found = find_python();
        self.lock().python = found.clone();
        found
    }

    /// Runs on its own thread until the app quits.
    pub fn supervise(&self) {
        let mut delay = FIRST_DELAY;
        loop {
            let python = self.python();
            let mut state = self.lock();
            if state.quitting {
                return;
            }
            let Some(python) = python else {
                drop(self.wake.wait_timeout(state, PYTHON_RETRY));
                continue;
            };
            if state.pairing || !state.may_run {
                drop(self.wake.wait(state));
                continue;
            }
            let started = Instant::now();
            let spawned = python_command(&python)
                .arg(&self.script)
                .arg("run")
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .spawn();
            match spawned {
                Ok(child) => state.child = Some(child),
                Err(_) => state.python = None,
            }
            drop(state);

            if !self.wait_for_crash() {
                delay = FIRST_DELAY;
                continue;
            }
            if started.elapsed() > LONGEST_DELAY {
                delay = FIRST_DELAY;
            }
            let state = self.lock();
            if state.quitting {
                return;
            }
            drop(self.wake.wait_timeout(state, delay));
            delay = (delay * 2).min(LONGEST_DELAY);
        }
    }

    /// Waits for the helper to end. True: it ended by itself and should be started again after a pause.
    /// False: we stopped it, or it is not paired.
    fn wait_for_crash(&self) -> bool {
        loop {
            {
                let mut state = self.lock();
                let ended = match state.child.as_mut() {
                    Some(child) => child.try_wait(),
                    // Stopped by pair() or quit(), or it never started.
                    None => return state.python.is_none(),
                };
                match ended {
                    Ok(None) => {}
                    Ok(Some(status)) => {
                        state.child = None;
                        if status.code() == Some(NOT_PAIRED) {
                            state.may_run = false;
                            return false;
                        }
                        return true;
                    }
                    Err(_) => {
                        stop_child(&mut state);
                        return true;
                    }
                }
            }
            std::thread::sleep(Duration::from_millis(500));
        }
    }
}

fn stop_child(state: &mut State) {
    if let Some(mut child) = state.child.take() {
        let _ = child.kill();
        let _ = child.wait();
    }
}

/// ^[A-Z2-9]{4}-?[A-Z2-9]{4}$
fn valid_code(code: &str) -> bool {
    let b = code.as_bytes();
    let ok = |part: &[u8]| part.iter().all(|c| matches!(c, b'A'..=b'Z' | b'2'..=b'9'));
    match b.len() {
        8 => ok(b),
        9 => ok(&b[..4]) && b[4] == b'-' && ok(&b[5..]),
        _ => false,
    }
}

/// The helper's own sentence for the person, or a general one when it crashed.
fn reason(stderr: &[u8]) -> String {
    let text = String::from_utf8_lossy(stderr);
    let last = text.trim().lines().last().unwrap_or("").trim();
    if last.is_empty() || !last.ends_with('.') || last.len() > 300 || text.contains("Traceback") {
        return PAIR_FAILED.to_string();
    }
    last.to_string()
}

fn python_command<S: AsRef<OsStr>>(program: S) -> Command {
    let mut command = Command::new(program);
    command
        .stdin(Stdio::null())
        .env("PYTHONUTF8", "1")
        // Looking for Python with `py` must not install one.
        .env("PYTHON_MANAGER_AUTOMATIC_INSTALL", "false");
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    command
}

/// Runs a Python and returns the path of its real program when it is 3.9 or newer and 64-bit.
fn probe<S: AsRef<OsStr>>(program: S, args: &[&str]) -> Option<PathBuf> {
    const CHECK: &str = "import sys; \
        print(sys.executable if sys.version_info >= (3, 9) and sys.maxsize > 2**32 else '')";
    let output = python_command(program)
        .args(args)
        .args(["-c", CHECK])
        .output()
        .ok()?;
    let path = String::from_utf8_lossy(&output.stdout).trim().to_string();
    if output.status.success() && Path::new(&path).is_file() {
        Some(PathBuf::from(path))
    } else {
        None
    }
}

#[cfg(target_os = "macos")]
fn find_python() -> Option<PathBuf> {
    let installed = [
        "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
        "/opt/homebrew/bin/python3",
        "/usr/local/bin/python3",
    ];
    for path in installed {
        if let Some(python) = probe(path, &[]) {
            return Some(python);
        }
    }
    // /usr/bin/python3 opens an install dialog when Apple's command line tools are missing,
    // so ask where the tools are and use the Python in there.
    let output = Command::new("/usr/bin/xcode-select").arg("-p").output().ok()?;
    if !output.status.success() {
        return None;
    }
    let tools = String::from_utf8_lossy(&output.stdout).trim().to_string();
    probe(Path::new(&tools).join("usr/bin/python3"), &[])
}

#[cfg(windows)]
fn find_python() -> Option<PathBuf> {
    if let Some(python) = probe("py", &["-3"]) {
        return Some(python);
    }
    let path = std::env::var_os("PATH")?;
    for folder in std::env::split_paths(&path) {
        // Programs in WindowsApps can be the stub that opens the Microsoft Store.
        if folder.to_string_lossy().contains("WindowsApps") {
            continue;
        }
        let program = folder.join("python.exe");
        if program.is_file() {
            if let Some(python) = probe(&program, &[]) {
                return Some(python);
            }
        }
    }
    None
}

#[cfg(not(any(target_os = "macos", windows)))]
fn find_python() -> Option<PathBuf> {
    probe("python3", &[])
}

/// Tauri returns \\?\C:\... on Windows, which not every program accepts.
fn plain_path(path: PathBuf) -> PathBuf {
    let plain = path
        .to_str()
        .and_then(|p| p.strip_prefix(r"\\?\"))
        .filter(|rest| !rest.starts_with("UNC"))
        .map(PathBuf::from);
    plain.unwrap_or(path)
}
