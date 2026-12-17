use std::ffi::OsString;
use std::io::{self, Read};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

use crate::error::{ClientError, OutputStream, PostSpawnCause};

/// Default per-command subprocess deadline.
pub const DEFAULT_TIMEOUT: Duration = Duration::from_secs(30);

/// Default stdout capture ceiling (2 MiB).
pub const DEFAULT_MAX_STDOUT_BYTES: usize = 2 * 1024 * 1024;

/// Default stderr drain ceiling (256 KiB).
pub const DEFAULT_MAX_STDERR_BYTES: usize = 256 * 1024;

const DRAIN_JOIN_GRACE: Duration = Duration::from_millis(200);
const NORMAL_EXIT_DRAIN_MIN: Duration = Duration::from_millis(500);

/// Configuration for invoking the installed Footwork CLI without shell interpolation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ClientConfig {
    pub executable: PathBuf,
    pub base_args: Vec<OsString>,
    pub env: Vec<(OsString, OsString)>,
    pub working_dir: Option<PathBuf>,
    pub timeout: Duration,
    pub max_stdout_bytes: usize,
    pub max_stderr_bytes: usize,
}

impl ClientConfig {
    /// Construct a bounded CLI configuration targeting `executable` directly.
    #[must_use]
    pub fn new(executable: impl Into<PathBuf>) -> Self {
        Self {
            executable: executable.into(),
            base_args: Vec::new(),
            env: Vec::new(),
            working_dir: None,
            timeout: DEFAULT_TIMEOUT,
            max_stdout_bytes: DEFAULT_MAX_STDOUT_BYTES,
            max_stderr_bytes: DEFAULT_MAX_STDERR_BYTES,
        }
    }

    /// Discover the Footwork CLI executable from `FOOTWORK_BIN` (if set and non-empty),
    /// otherwise targeting `"footwork"` via OS `PATH` lookup without shell interpolation
    /// or direct filesystem reads.
    #[must_use]
    pub fn from_env_or_path() -> Self {
        let executable = std::env::var_os("FOOTWORK_BIN")
            .filter(|val| !val.is_empty() && val.to_str().is_none_or(|s| !s.trim().is_empty()))
            .map_or_else(|| PathBuf::from("footwork"), PathBuf::from);
        Self::new(executable)
    }

    /// Alias for [`Self::from_env_or_path`].
    #[must_use]
    pub fn discover() -> Self {
        Self::from_env_or_path()
    }

    #[must_use]
    pub fn with_base_args<I, S>(mut self, args: I) -> Self
    where
        I: IntoIterator<Item = S>,
        S: Into<OsString>,
    {
        self.base_args = args.into_iter().map(Into::into).collect();
        self
    }

    #[must_use]
    pub fn with_env(mut self, key: impl Into<OsString>, value: impl Into<OsString>) -> Self {
        self.env.push((key.into(), value.into()));
        self
    }

    #[must_use]
    pub fn with_working_dir(mut self, dir: impl Into<PathBuf>) -> Self {
        self.working_dir = Some(dir.into());
        self
    }

    #[must_use]
    pub const fn with_timeout(mut self, timeout: Duration) -> Self {
        self.timeout = timeout;
        self
    }

    #[must_use]
    pub const fn with_max_stdout_bytes(mut self, max_stdout_bytes: usize) -> Self {
        self.max_stdout_bytes = max_stdout_bytes;
        self
    }

    #[must_use]
    pub const fn with_max_stderr_bytes(mut self, max_stderr_bytes: usize) -> Self {
        self.max_stderr_bytes = max_stderr_bytes;
        self
    }

    pub(crate) fn validate(&self) -> Result<(), ClientError> {
        if self.executable.as_os_str().is_empty() {
            return Err(ClientError::InvalidConfig(
                "executable path must not be empty",
            ));
        }
        if has_nul_os(self.executable.as_os_str()) {
            return Err(ClientError::InvalidConfig(
                "executable path must not contain NUL",
            ));
        }
        if self.timeout.is_zero() {
            return Err(ClientError::InvalidConfig("timeout must be non-zero"));
        }
        if self.max_stdout_bytes == 0 {
            return Err(ClientError::InvalidConfig(
                "max_stdout_bytes must be positive",
            ));
        }
        if self.max_stderr_bytes == 0 {
            return Err(ClientError::InvalidConfig(
                "max_stderr_bytes must be positive",
            ));
        }
        for arg in &self.base_args {
            if has_nul_os(arg) {
                return Err(ClientError::InvalidConfig("base_args must not contain NUL"));
            }
        }
        for (k, v) in &self.env {
            if k.is_empty() || has_nul_os(k) || has_nul_os(v) {
                return Err(ClientError::InvalidConfig(
                    "env entries must have non-empty keys and no NUL bytes",
                ));
            }
        }
        if let Some(dir) = &self.working_dir
            && (dir.as_os_str().is_empty() || has_nul_os(dir.as_os_str()))
        {
            return Err(ClientError::InvalidConfig(
                "working_dir must be non-empty without NUL",
            ));
        }
        Ok(())
    }
}

pub(crate) fn has_nul_os(value: &std::ffi::OsStr) -> bool {
    value.to_string_lossy().as_bytes().contains(&0)
}

#[derive(Debug)]
pub(crate) struct CommandOutput {
    pub exit_code: Option<i64>,
    pub stdout: Vec<u8>,
}

#[derive(Debug)]
pub(crate) enum RunError {
    PreLaunch(io::ErrorKind),
    PostSpawn(PostSpawnCause),
}

enum DrainResult {
    Bytes(Vec<u8>),
    Counted,
    Overflow,
    IoError,
}

#[derive(Debug, Clone)]
pub(crate) struct SubprocessRunner {
    config: ClientConfig,
}

impl SubprocessRunner {
    pub(crate) fn new(config: ClientConfig) -> Self {
        Self { config }
    }

    pub(crate) fn config(&self) -> &ClientConfig {
        &self.config
    }

    /// Execute `args` directly via `Command::new(&executable)` with zero shell
    /// interpolation, concurrent stdout/stderr drain threads, byte caps, and
    /// bounded timeout with kill-and-reap cleanup.
    pub(crate) fn run(&self, args: &[OsString]) -> Result<CommandOutput, RunError> {
        let mut cmd = Command::new(&self.config.executable);
        cmd.args(&self.config.base_args);
        cmd.args(args);
        cmd.stdin(Stdio::null());
        cmd.stdout(Stdio::piped());
        cmd.stderr(Stdio::piped());
        if let Some(cwd) = &self.config.working_dir {
            cmd.current_dir(cwd);
        }
        for (k, v) in &self.config.env {
            cmd.env(k, v);
        }

        let mut child = cmd.spawn().map_err(|err| RunError::PreLaunch(err.kind()))?;

        let Some(stdout_pipe) = child.stdout.take() else {
            kill_and_reap(&mut child);
            return Err(RunError::PostSpawn(PostSpawnCause::WaitFailed));
        };
        let Some(stderr_pipe) = child.stderr.take() else {
            kill_and_reap(&mut child);
            return Err(RunError::PostSpawn(PostSpawnCause::WaitFailed));
        };

        let stdout_overflow = Arc::new(AtomicBool::new(false));
        let stderr_overflow = Arc::new(AtomicBool::new(false));

        let stdout_rx = spawn_stdout_drain(
            stdout_pipe,
            self.config.max_stdout_bytes,
            Arc::clone(&stdout_overflow),
        );
        let stderr_rx = spawn_stderr_drain(
            stderr_pipe,
            self.config.max_stderr_bytes,
            Arc::clone(&stderr_overflow),
        );

        let deadline = Instant::now() + self.config.timeout;
        let mut poll_ms = 1u64;

        let exit_status = loop {
            if stdout_overflow.load(Ordering::Acquire) {
                kill_and_reap(&mut child);
                let _ = stdout_rx.recv_timeout(DRAIN_JOIN_GRACE);
                let _ = stderr_rx.recv_timeout(DRAIN_JOIN_GRACE);
                return Err(RunError::PostSpawn(PostSpawnCause::OutputLimitExceeded {
                    stream: OutputStream::Stdout,
                    limit_bytes: self.config.max_stdout_bytes,
                }));
            }
            if stderr_overflow.load(Ordering::Acquire) {
                kill_and_reap(&mut child);
                let _ = stdout_rx.recv_timeout(DRAIN_JOIN_GRACE);
                let _ = stderr_rx.recv_timeout(DRAIN_JOIN_GRACE);
                return Err(RunError::PostSpawn(PostSpawnCause::OutputLimitExceeded {
                    stream: OutputStream::Stderr,
                    limit_bytes: self.config.max_stderr_bytes,
                }));
            }

            match child.try_wait() {
                Ok(Some(status)) => break status,
                Ok(None) => {
                    let now = Instant::now();
                    if now >= deadline {
                        kill_and_reap(&mut child);
                        let _ = stdout_rx.recv_timeout(DRAIN_JOIN_GRACE);
                        let _ = stderr_rx.recv_timeout(DRAIN_JOIN_GRACE);
                        return Err(RunError::PostSpawn(PostSpawnCause::Timeout));
                    }
                    let sleep_for =
                        Duration::from_millis(poll_ms).min(deadline.saturating_duration_since(now));
                    thread::sleep(sleep_for);
                    poll_ms = (poll_ms * 2).min(10);
                }
                Err(_) => {
                    kill_and_reap(&mut child);
                    let _ = stdout_rx.recv_timeout(DRAIN_JOIN_GRACE);
                    let _ = stderr_rx.recv_timeout(DRAIN_JOIN_GRACE);
                    return Err(RunError::PostSpawn(PostSpawnCause::WaitFailed));
                }
            }
        };

        let drain_budget = deadline
            .saturating_duration_since(Instant::now())
            .max(NORMAL_EXIT_DRAIN_MIN);

        let stdout_res = match stdout_rx.recv_timeout(drain_budget) {
            Ok(res) => res,
            Err(_) => return Err(RunError::PostSpawn(PostSpawnCause::Timeout)),
        };
        let stderr_res = match stderr_rx.recv_timeout(drain_budget) {
            Ok(res) => res,
            Err(_) => return Err(RunError::PostSpawn(PostSpawnCause::Timeout)),
        };

        match stderr_res {
            DrainResult::Counted => {}
            DrainResult::Overflow => {
                return Err(RunError::PostSpawn(PostSpawnCause::OutputLimitExceeded {
                    stream: OutputStream::Stderr,
                    limit_bytes: self.config.max_stderr_bytes,
                }));
            }
            DrainResult::IoError | DrainResult::Bytes(_) => {
                return Err(RunError::PostSpawn(PostSpawnCause::WaitFailed));
            }
        }

        let stdout = match stdout_res {
            DrainResult::Bytes(bytes) => bytes,
            DrainResult::Overflow => {
                return Err(RunError::PostSpawn(PostSpawnCause::OutputLimitExceeded {
                    stream: OutputStream::Stdout,
                    limit_bytes: self.config.max_stdout_bytes,
                }));
            }
            DrainResult::IoError | DrainResult::Counted => {
                return Err(RunError::PostSpawn(PostSpawnCause::WaitFailed));
            }
        };

        Ok(CommandOutput {
            exit_code: exit_status.code().map(i64::from),
            stdout,
        })
    }
}

fn kill_and_reap(child: &mut Child) {
    let _ = child.kill();
    let _ = child.wait();
}

fn spawn_stdout_drain<R: Read + Send + 'static>(
    mut reader: R,
    max_bytes: usize,
    overflow_flag: Arc<AtomicBool>,
) -> mpsc::Receiver<DrainResult> {
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        let mut buf = Vec::new();
        let mut chunk = [0u8; 8192];
        loop {
            match reader.read(&mut chunk) {
                Ok(0) => {
                    let _ = tx.send(DrainResult::Bytes(buf));
                    return;
                }
                Ok(n) => {
                    if buf.len().saturating_add(n) > max_bytes {
                        overflow_flag.store(true, Ordering::Release);
                        let _ = tx.send(DrainResult::Overflow);
                        return;
                    }
                    buf.extend_from_slice(&chunk[..n]);
                }
                Err(err) if err.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => {
                    let _ = tx.send(DrainResult::IoError);
                    return;
                }
            }
        }
    });
    rx
}

fn spawn_stderr_drain<R: Read + Send + 'static>(
    mut reader: R,
    max_bytes: usize,
    overflow_flag: Arc<AtomicBool>,
) -> mpsc::Receiver<DrainResult> {
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        // Drain stderr concurrently to prevent pipe deadlocks and enforce byte caps,
        // without retaining stderr bytes in memory or exposing them in errors.
        let mut total = 0usize;
        let mut chunk = [0u8; 8192];
        loop {
            match reader.read(&mut chunk) {
                Ok(0) => {
                    let _ = tx.send(DrainResult::Counted);
                    return;
                }
                Ok(n) => {
                    total = total.saturating_add(n);
                    if total > max_bytes {
                        overflow_flag.store(true, Ordering::Release);
                        let _ = tx.send(DrainResult::Overflow);
                        return;
                    }
                }
                Err(err) if err.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => {
                    let _ = tx.send(DrainResult::IoError);
                    return;
                }
            }
        }
    });
    rx
}
