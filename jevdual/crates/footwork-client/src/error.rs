use std::error::Error;
use std::fmt;
use std::io;

/// Which subprocess output stream exceeded its configured byte cap.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum OutputStream {
    Stdout,
    Stderr,
}

impl OutputStream {
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Stdout => "stdout",
            Self::Stderr => "stderr",
        }
    }
}

impl fmt::Display for OutputStream {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Specific cause of a post-spawn transport or reply-decoding failure.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum PostSpawnCause {
    Timeout,
    OutputLimitExceeded {
        stream: OutputStream,
        limit_bytes: usize,
    },
    WaitFailed,
    SignalTerminated,
    MissingActionResult,
    InvalidReply {
        kind: &'static str,
    },
    ExitCodeMismatch,
}

impl PostSpawnCause {
    #[must_use]
    pub const fn kind(self) -> &'static str {
        match self {
            Self::Timeout => "timeout",
            Self::OutputLimitExceeded { .. } => "output_limit_exceeded",
            Self::WaitFailed => "wait_failed",
            Self::SignalTerminated => "signal_terminated",
            Self::MissingActionResult => "missing_action_result",
            Self::InvalidReply { kind } => kind,
            Self::ExitCodeMismatch => "exit_code_mismatch",
        }
    }
}

/// Typed client error surface.
///
/// `Display` and `Debug` intentionally exclude raw stdout, raw stderr,
/// untrusted CLI prose, tokens, and session contents so sensitive text cannot
/// leak through error formatting.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ClientError {
    /// Invalid client configuration provided to `FootworkClient::new`.
    InvalidConfig(&'static str),
    /// Invalid request or binding rejected before spawning a subprocess.
    InvalidRequest(&'static str),
    /// The attached CLI did not advertise a required capability.
    UnsupportedCapability { capability: &'static str },
    /// Handle was stopped via `request_stop`; new mutations are refused.
    SessionStopped,
    /// Prior post-spawn failure or pending action requires reconciliation before new mutations.
    ReconciliationRequired,
    /// `clear_reconciliation_after_inspection` was called before inspecting `reconcile`.
    ReconciliationNotInspected,
    /// Inspected status still reports uncertain input release (`release_uncertain`).
    ReleaseUncertain,
    /// Another mutation is currently in flight on this handle.
    MutationInFlight,
    /// Caller reused a `request_id` with a different action payload.
    RequestIdConflict,
    /// Returned `session_ref` / `session_id` disagreed with `SessionBinding::expected_session_ref`.
    SessionRefMismatch { may_have_dispatched: bool },
    /// Subprocess failed to spawn before any child process started (`may_have_dispatched == false`).
    PreLaunch {
        command: &'static str,
        io_kind: io::ErrorKind,
    },
    /// Failure after a child process was spawned.
    PostSpawn {
        command: &'static str,
        cause: PostSpawnCause,
        exit_code: Option<i64>,
        may_have_dispatched: bool,
    },
    /// Valid CLI JSON v1 envelope reported a non-zero exit code for a command
    /// that did not return a typed domain outcome.
    CliFailure {
        command: &'static str,
        exit_code: i64,
        cli_code: Option<String>,
        may_have_dispatched: bool,
    },
    /// Valid envelope violated an operation-specific protocol expectation.
    Protocol {
        command: &'static str,
        kind: &'static str,
        may_have_dispatched: bool,
    },
}

impl ClientError {
    /// Returns `true` when the failed call may already have dispatched OS input.
    #[must_use]
    pub const fn may_have_dispatched(&self) -> bool {
        match self {
            Self::InvalidConfig(_)
            | Self::InvalidRequest(_)
            | Self::UnsupportedCapability { .. }
            | Self::SessionStopped
            | Self::ReconciliationRequired
            | Self::ReconciliationNotInspected
            | Self::ReleaseUncertain
            | Self::MutationInFlight
            | Self::RequestIdConflict
            | Self::PreLaunch { .. } => false,
            Self::SessionRefMismatch {
                may_have_dispatched,
            }
            | Self::PostSpawn {
                may_have_dispatched,
                ..
            }
            | Self::CliFailure {
                may_have_dispatched,
                ..
            }
            | Self::Protocol {
                may_have_dispatched,
                ..
            } => *may_have_dispatched,
        }
    }

    /// Stable, untrusted-input-free error category label.
    #[must_use]
    pub const fn kind(&self) -> &'static str {
        match self {
            Self::InvalidConfig(_) => "invalid_config",
            Self::InvalidRequest(_) => "invalid_request",
            Self::UnsupportedCapability { .. } => "unsupported_capability",
            Self::SessionStopped => "session_stopped",
            Self::ReconciliationRequired => "reconciliation_required",
            Self::ReconciliationNotInspected => "reconciliation_not_inspected",
            Self::ReleaseUncertain => "release_uncertain",
            Self::MutationInFlight => "mutation_in_flight",
            Self::RequestIdConflict => "request_id_conflict",
            Self::SessionRefMismatch { .. } => "session_ref_mismatch",
            Self::PreLaunch { .. } => "pre_launch",
            Self::PostSpawn { cause, .. } => cause.kind(),
            Self::CliFailure { .. } => "cli_failure",
            Self::Protocol { kind, .. } => kind,
        }
    }
}

impl fmt::Display for ClientError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidConfig(reason) => write!(f, "invalid client configuration: {reason}"),
            Self::InvalidRequest(reason) => write!(f, "invalid request: {reason}"),
            Self::UnsupportedCapability { capability } => {
                write!(
                    f,
                    "CLI does not advertise required capability: {capability}"
                )
            }
            Self::SessionStopped => {
                write!(f, "session handle is stopped; new mutations are refused")
            }
            Self::ReconciliationRequired => write!(
                f,
                "reconciliation required before further mutations on this handle"
            ),
            Self::ReconciliationNotInspected => write!(
                f,
                "cannot clear reconciliation latch before inspecting status via reconcile()"
            ),
            Self::ReleaseUncertain => write!(
                f,
                "cannot clear reconciliation latch while session status reports release_uncertain"
            ),
            Self::MutationInFlight => {
                write!(f, "another mutation is already in flight on this handle")
            }
            Self::RequestIdConflict => write!(
                f,
                "request_id was already used with a different action payload"
            ),
            Self::SessionRefMismatch {
                may_have_dispatched,
            } => write!(
                f,
                "returned session_ref disagrees with bound session (may_have_dispatched={may_have_dispatched})"
            ),
            Self::PreLaunch { command, io_kind } => {
                write!(
                    f,
                    "failed to launch `{command}` before child start ({io_kind:?})"
                )
            }
            Self::PostSpawn {
                command,
                cause,
                exit_code,
                may_have_dispatched,
            } => match cause {
                PostSpawnCause::Timeout => write!(
                    f,
                    "`{command}` timed out after launch (may_have_dispatched={may_have_dispatched})"
                ),
                PostSpawnCause::OutputLimitExceeded {
                    stream,
                    limit_bytes,
                } => write!(
                    f,
                    "`{command}` exceeded {stream} limit of {limit_bytes} bytes (may_have_dispatched={may_have_dispatched})"
                ),
                PostSpawnCause::WaitFailed => write!(
                    f,
                    "`{command}` failed while waiting for child exit (may_have_dispatched={may_have_dispatched})"
                ),
                PostSpawnCause::SignalTerminated => write!(
                    f,
                    "`{command}` terminated by signal without exit code (may_have_dispatched={may_have_dispatched})"
                ),
                PostSpawnCause::MissingActionResult => write!(
                    f,
                    "`{command}` reply omitted required data.action projection (exit_code={exit_code:?}, may_have_dispatched={may_have_dispatched})"
                ),
                PostSpawnCause::InvalidReply { kind } => write!(
                    f,
                    "`{command}` produced an invalid reply ({kind}, exit_code={exit_code:?}, may_have_dispatched={may_have_dispatched})"
                ),
                PostSpawnCause::ExitCodeMismatch => write!(
                    f,
                    "`{command}` envelope exit_code disagreed with process exit status (may_have_dispatched={may_have_dispatched})"
                ),
            },
            Self::CliFailure {
                command,
                exit_code,
                cli_code,
                may_have_dispatched,
            } => match cli_code {
                Some(code) => write!(
                    f,
                    "`{command}` exited with status {exit_code} ({code}, may_have_dispatched={may_have_dispatched})"
                ),
                None => write!(
                    f,
                    "`{command}` exited with status {exit_code} (may_have_dispatched={may_have_dispatched})"
                ),
            },
            Self::Protocol {
                command,
                kind,
                may_have_dispatched,
            } => write!(
                f,
                "`{command}` protocol violation ({kind}, may_have_dispatched={may_have_dispatched})"
            ),
        }
    }
}

impl Error for ClientError {}

/// Retain only bounded ASCII structured error identifiers (`[a-z][a-z0-9_:-]{0,63}`)
/// so untrusted prose or secrets in a rogue CLI error field cannot surface in `ClientError`.
pub(crate) fn sanitize_cli_code(raw: &str) -> Option<String> {
    let bytes = raw.as_bytes();
    if bytes.is_empty() || bytes.len() > 64 || !bytes[0].is_ascii_lowercase() {
        return None;
    }
    if bytes
        .iter()
        .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'_' | b':' | b'-'))
    {
        Some(raw.to_owned())
    } else {
        None
    }
}
