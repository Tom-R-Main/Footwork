use std::collections::HashMap;
use std::ffi::OsString;
use std::path::Path;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};

use footwork_contracts::{
    ActionOp, Capabilities, ControlStatus, DoneOutput, EmptyData, Observation, Phase, ProofVerdict,
    SessionStatus, StartSessionOutput, StopAck, TakeBoundary, TakeBoundaryKind, TakeExportOutput,
    decode_action, decode_capabilities, decode_control_status, decode_done, decode_envelope,
    decode_observation, decode_preflight, decode_proof_verdict, decode_session_status,
    decode_start_session, decode_stop_ack, decode_take_boundary, decode_take_export,
};

use crate::error::{ClientError, PostSpawnCause, sanitize_cli_code};
use crate::runner::{ClientConfig, CommandOutput, RunError, SubprocessRunner, has_nul_os};
use crate::types::{
    ActionRequest, ClickRequest, DoneRequest, ExportTakeRequest, ObserveOptions, PreflightOutcome,
    RequestFingerprint, SessionBinding, StartSessionRequest, StartTarget, StatusQuery,
    SubmitOutcome, VerifyBackend, VerifyTakeProofRequest,
};

/// Local client wrapper around the installed Footwork CLI.
///
/// The client introduces no second execution authority: it never posts OS input
/// directly, never reads `session.json` or `authority.sqlite`, never scrapes
/// human stdout/stderr text, and never automatically retries a spawned command.
#[derive(Debug, Clone)]
pub struct FootworkClient {
    runner: SubprocessRunner,
}

impl FootworkClient {
    /// Validate `config` and construct a client backed by the configured Footwork CLI.
    pub fn new(config: ClientConfig) -> Result<Self, ClientError> {
        config.validate()?;
        Ok(Self {
            runner: SubprocessRunner::new(config),
        })
    }

    /// Construct a client targeting `FOOTWORK_BIN` (when set) or `"footwork"` on `PATH`.
    pub fn discover() -> Result<Self, ClientError> {
        Self::new(ClientConfig::discover())
    }

    #[must_use]
    pub fn config(&self) -> &ClientConfig {
        self.runner.config()
    }

    /// Discover CLI capabilities via `footwork --json schema do`.
    ///
    /// Older CLIs that omit `action_result` and/or `stop` decode cleanly with
    /// `None` capability blocks so callers refuse unsupported operations before launch.
    pub fn capabilities(&self) -> Result<Capabilities, ClientError> {
        let args = os_args(&["--json", "schema", "do"]);
        let output = self.run_read_only("schema do", &args)?;
        let env = decode_and_verify_envelope("schema do", &output, false)?;
        if env.exit_code != 0 {
            return Err(cli_failure(
                "schema do",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        decode_capabilities(&output.stdout).map_err(|err| ClientError::Protocol {
            command: "schema do",
            kind: err.kind(),
            may_have_dispatched: false,
        })
    }

    /// Attach a local session handle after probing CLI capabilities.
    pub fn attach(&self, binding: SessionBinding) -> Result<SessionHandle, ClientError> {
        binding.validate()?;
        let capabilities = self.capabilities()?;
        Ok(SessionHandle::new(self.clone(), binding, capabilities))
    }

    /// Attach a local session handle using previously discovered capabilities.
    pub fn attach_with_capabilities(
        &self,
        binding: SessionBinding,
        capabilities: Capabilities,
    ) -> Result<SessionHandle, ClientError> {
        binding.validate()?;
        Ok(SessionHandle::new(self.clone(), binding, capabilities))
    }

    /// Start a new Footwork session via `footwork --json start`, verifying CLI
    /// capabilities first and returning both the typed start summary and an
    /// attached [`SessionHandle`].
    pub fn start_session(
        &self,
        request: StartSessionRequest,
    ) -> Result<(StartSessionOutput, SessionHandle), ClientError> {
        request.validate()?;
        let capabilities = self.capabilities()?;

        let mut args = os_args(&["--json", "start"]);
        match &request.target {
            StartTarget::App(app) => {
                args.push(OsString::from("--app"));
                args.push(OsString::from(app));
            }
            StartTarget::Browser { url } => {
                args.push(OsString::from("--browser"));
                if let Some(url) = url {
                    args.push(OsString::from("--url"));
                    args.push(OsString::from(url));
                }
            }
        }
        if let Some(pid) = request.pid {
            args.push(OsString::from("--pid"));
            args.push(OsString::from(pid.to_string()));
        }
        if let Some(window) = &request.window {
            args.push(OsString::from("--window"));
            args.push(OsString::from(window));
        }
        if let Some(window_id) = request.window_id {
            args.push(OsString::from("--window-id"));
            args.push(OsString::from(window_id.to_string()));
        }
        if let Some(mode) = request.mode {
            args.push(OsString::from("--mode"));
            args.push(OsString::from(mode.as_str()));
        }
        if let Some(authority) = &request.authority {
            args.push(OsString::from("--authority"));
            args.push(authority.as_os_str().to_os_string());
        }
        if request.filmed {
            args.push(OsString::from("--pointer-motion"));
            args.push(OsString::from("filmed"));
        }
        if let Some(profile) = &request.performance_profile {
            args.push(OsString::from("--performance-profile"));
            args.push(OsString::from(profile));
        }
        if request.timeline {
            args.push(OsString::from("--timeline"));
        }
        if let Some(require) = &request.require {
            args.push(OsString::from("--require"));
            args.push(OsString::from(require));
        }
        if !request.authorize.is_empty() {
            args.push(OsString::from("--authorize"));
            args.push(OsString::from(request.authorize.join(",")));
        }
        if request.answer {
            args.push(OsString::from("--answer"));
        }
        args.push(OsString::from("--session"));
        args.push(request.session_dir.as_os_str().to_os_string());
        args.push(OsString::from("--"));
        args.push(OsString::from(&request.task));

        let output = self.run_read_only("start", &args)?;
        let env = decode_and_verify_envelope("start", &output, false)?;
        if env.exit_code != 0 {
            return Err(cli_failure(
                "start",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        let started =
            decode_start_session(&output.stdout).map_err(|err| ClientError::Protocol {
                command: "start",
                kind: err.kind(),
                may_have_dispatched: false,
            })?;

        let durable = request.authority.is_some() || started.is_durable();
        let mut binding = if durable {
            SessionBinding::durable(request.session_dir)
        } else {
            SessionBinding::ordinary(request.session_dir)
        };
        if let Some(session_ref) = started.session_ref() {
            binding = binding.with_expected_session_ref(session_ref);
        }
        let handle = SessionHandle::new(self.clone(), binding, capabilities);
        Ok((started, handle))
    }

    /// Verify an exported take proof directory offline via `footwork --json take verify`.
    ///
    /// Does not require `--session`. Returns `Ok(ProofVerdict)` on both valid (`exit 0`)
    /// and invalid/tampered (`exit 4`) proofs, keeping `structural_only == true`.
    pub fn verify_take_proof_via_cli(
        &self,
        request: &VerifyTakeProofRequest,
    ) -> Result<ProofVerdict, ClientError> {
        request.validate()?;
        let mut args = os_args(&["--json", "take", "verify"]);
        let dir_starts_with_dash = request
            .export_dir
            .to_str()
            .is_some_and(|s| s.starts_with('-'));
        if !dir_starts_with_dash {
            args.push(request.export_dir.as_os_str().to_os_string());
        }
        if let Some(ext) = &request.external_recorder {
            args.push(OsString::from("--media"));
            args.push(ext.media.as_os_str().to_os_string());
            args.push(OsString::from("--capture"));
            args.push(ext.capture.as_os_str().to_os_string());
            args.push(OsString::from("--frames"));
            args.push(ext.frames.as_os_str().to_os_string());
        }
        if request.backend != VerifyBackend::Auto {
            args.push(OsString::from("--backend"));
            args.push(OsString::from(request.backend.as_str()));
        }
        if request.allow_non_private {
            args.push(OsString::from("--allow-non-private"));
        }
        if dir_starts_with_dash {
            args.push(OsString::from("--"));
            args.push(request.export_dir.as_os_str().to_os_string());
        }

        let output = self.run_read_only("take verify", &args)?;
        let env = decode_and_verify_envelope("take verify", &output, false)?;
        if !matches!(env.exit_code, 0 | 4) {
            return Err(cli_failure(
                "take verify",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        decode_proof_verdict(&output.stdout).map_err(|err| ClientError::Protocol {
            command: "take verify",
            kind: err.kind(),
            may_have_dispatched: false,
        })
    }

    /// Inspect desktop coordination owners, waiters, and reservations via `control status`.
    pub fn control_status(&self) -> Result<ControlStatus, ClientError> {
        let args = os_args(&["--json", "control", "status"]);
        let output = self.run_read_only("control status", &args)?;
        let env = decode_and_verify_envelope("control status", &output, false)?;
        if env.exit_code != 0 {
            return Err(cli_failure(
                "control status",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        decode_control_status(&output.stdout).map_err(|err| ClientError::Protocol {
            command: "control status",
            kind: err.kind(),
            may_have_dispatched: false,
        })
    }

    /// Explicitly release an orphaned coordination request token via `control recover`.
    ///
    /// Refuses before spawning unless `input_cleaned == true`.
    pub fn control_recover(&self, token: &str, input_cleaned: bool) -> Result<(), ClientError> {
        if !input_cleaned {
            return Err(ClientError::InvalidRequest(
                "control_recover requires input_cleaned=true",
            ));
        }
        if token.trim().is_empty() || token.contains('\0') || token.chars().any(char::is_whitespace)
        {
            return Err(ClientError::InvalidRequest(
                "control_recover token must be a non-empty token without whitespace or NUL",
            ));
        }
        let args = os_args(&["--json", "control", "recover", token, "--input-cleaned"]);
        let output = self.run_read_only("control recover", &args)?;
        let env = decode_and_verify_envelope("control recover", &output, false)?;
        if env.exit_code != 0 {
            return Err(cli_failure(
                "control recover",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        Ok(())
    }

    fn run_read_only(
        &self,
        command: &'static str,
        args: &[OsString],
    ) -> Result<CommandOutput, ClientError> {
        self.runner
            .run(args)
            .map_err(|err| map_run_error(command, err, false))
    }

    fn run_mutation(
        &self,
        command: &'static str,
        args: &[OsString],
    ) -> Result<CommandOutput, ClientError> {
        self.runner
            .run(args)
            .map_err(|err| map_run_error(command, err, true))
    }
}

struct HandleState {
    capabilities: Capabilities,
    reconciliation_required: bool,
    reconciliation_inspected: bool,
    last_inspected_release_uncertain: bool,
    stopped: bool,
    seen_requests: HashMap<String, RequestFingerprint>,
}

/// Session-bound client handle enforcing single-in-flight mutations, capability
/// gating, request-ID payload conflict detection, and post-spawn reconciliation latching.
///
/// Dropping a `SessionHandle` performs no I/O and never claims that input stopped
/// or that any coordination reservation was yielded.
pub struct SessionHandle {
    client: FootworkClient,
    binding: SessionBinding,
    in_flight: AtomicBool,
    state: Mutex<HandleState>,
}

impl std::fmt::Debug for SessionHandle {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let state = self.lock_state();
        f.debug_struct("SessionHandle")
            .field("durable", &self.binding.durable)
            .field("reconciliation_required", &state.reconciliation_required)
            .field("stopped", &state.stopped)
            .field("in_flight", &self.in_flight.load(Ordering::Acquire))
            .finish()
    }
}

impl SessionHandle {
    fn new(client: FootworkClient, binding: SessionBinding, capabilities: Capabilities) -> Self {
        Self {
            client,
            binding,
            in_flight: AtomicBool::new(false),
            state: Mutex::new(HandleState {
                capabilities,
                reconciliation_required: false,
                reconciliation_inspected: false,
                last_inspected_release_uncertain: false,
                stopped: false,
                seen_requests: HashMap::new(),
            }),
        }
    }

    fn lock_state(&self) -> std::sync::MutexGuard<'_, HandleState> {
        self.state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
    }

    #[must_use]
    pub fn binding(&self) -> &SessionBinding {
        &self.binding
    }

    #[must_use]
    pub fn capabilities(&self) -> Capabilities {
        self.lock_state().capabilities.clone()
    }

    /// Re-query `schema do` and update the handle's cached capabilities.
    pub fn refresh_capabilities(&self) -> Result<Capabilities, ClientError> {
        let caps = self.client.capabilities()?;
        self.lock_state().capabilities = caps.clone();
        Ok(caps)
    }

    #[must_use]
    pub fn reconciliation_required(&self) -> bool {
        self.lock_state().reconciliation_required
    }

    #[must_use]
    pub fn is_stopped(&self) -> bool {
        self.lock_state().stopped
    }

    /// Observe the bound session via `footwork --json look --format json`.
    pub fn observe(&self) -> Result<Observation, ClientError> {
        self.observe_with(&ObserveOptions::default())
    }

    /// Observe the bound session with explicit look options.
    pub fn observe_with(&self, options: &ObserveOptions) -> Result<Observation, ClientError> {
        let mut args = os_args(&["--json", "look", "--format", "json", "--session"]);
        args.push(self.binding.session_dir.as_os_str().to_os_string());
        if options.no_screenshot {
            args.push(OsString::from("--no-screenshot"));
        }
        if options.menu_bar {
            args.push(OsString::from("--menu-bar"));
        }
        if let Some(chars) = options.text_chars {
            args.push(OsString::from("--text"));
            args.push(OsString::from(chars.to_string()));
        }

        let output = self.client.run_read_only("look", &args)?;
        let env = decode_and_verify_envelope("look", &output, false)?;
        if env.exit_code != 0 {
            return Err(cli_failure(
                "look",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        decode_observation(&output.stdout).map_err(|err| ClientError::Protocol {
            command: "look",
            kind: err.kind(),
            may_have_dispatched: false,
        })
    }

    /// Run read-only shot preflight via `footwork --json preflight --plan <PATH>`.
    ///
    /// Returns `Ok(PreflightOutcome::Ready(..))` on exit 0 and
    /// `Ok(PreflightOutcome::Blocked(..))` cleanly on structured exit 4 / exit 2 blocks.
    pub fn preflight(&self, plan_path: &Path) -> Result<PreflightOutcome, ClientError> {
        if plan_path.as_os_str().is_empty() || has_nul_os(plan_path.as_os_str()) {
            return Err(ClientError::InvalidRequest(
                "preflight plan_path must be non-empty without NUL bytes",
            ));
        }
        let mut args = os_args(&["--json", "preflight", "--session"]);
        args.push(self.binding.session_dir.as_os_str().to_os_string());
        args.push(OsString::from("--plan"));
        args.push(plan_path.as_os_str().to_os_string());

        let output = self.client.run_read_only("preflight", &args)?;
        let env = decode_and_verify_envelope("preflight", &output, false)?;
        if !matches!(env.exit_code, 0 | 2 | 4) {
            return Err(cli_failure(
                "preflight",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        let report = decode_preflight(&output.stdout).map_err(|err| ClientError::Protocol {
            command: "preflight",
            kind: err.kind(),
            may_have_dispatched: false,
        })?;
        if report.ready {
            Ok(PreflightOutcome::Ready(report))
        } else {
            Ok(PreflightOutcome::Blocked(report))
        }
    }

    /// Query session status without ever submitting a mutation.
    ///
    /// Uses `--action-result` only when advertised by CLI capabilities.
    /// Rejects `--operation` / `--reconcile` on non-durable sessions before spawn.
    pub fn status(&self, query: &StatusQuery) -> Result<SessionStatus, ClientError> {
        if !self.binding.durable && (query.reconcile || query.operation_id.is_some()) {
            return Err(ClientError::InvalidRequest(
                "operation lookup and reconcile require a durable session",
            ));
        }
        if let Some(op_id) = &query.operation_id
            && (op_id.trim().is_empty() || op_id.contains('\0'))
        {
            return Err(ClientError::InvalidRequest(
                "status operation_id must be non-empty without NUL bytes",
            ));
        }

        let use_action_result = self
            .lock_state()
            .capabilities
            .supports_action_result_status();
        let mut args = if use_action_result {
            os_args(&["--json", "--action-result", "status", "--session"])
        } else {
            os_args(&["--json", "status", "--session"])
        };
        args.push(self.binding.session_dir.as_os_str().to_os_string());
        if query.reconcile {
            args.push(OsString::from("--reconcile"));
        }
        if let Some(op_id) = &query.operation_id {
            args.push(OsString::from("--operation"));
            args.push(OsString::from(op_id));
        }

        let output = self.client.run_read_only("status", &args)?;
        let env = decode_and_verify_envelope("status", &output, false)?;
        if env.exit_code != 0 {
            return Err(cli_failure(
                "status",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        let status =
            decode_session_status(&output.stdout).map_err(|err| ClientError::Protocol {
                command: "status",
                kind: err.kind(),
                may_have_dispatched: false,
            })?;
        self.check_session_ref(status.session_ref(), false)?;
        Ok(status)
    }

    /// Inspect desktop coordination status via the underlying client.
    pub fn control_status(&self) -> Result<ControlStatus, ClientError> {
        self.client.control_status()
    }

    /// Explicitly recover an orphaned coordination token via the underlying client.
    pub fn control_recover(&self, token: &str, input_cleaned: bool) -> Result<(), ClientError> {
        self.client.control_recover(token, input_cleaned)
    }

    /// Inspect authoritative session/journal status after uncertainty without
    /// submitting a mutation or automatically clearing the reconciliation latch.
    pub fn reconcile(&self, query: &StatusQuery) -> Result<SessionStatus, ClientError> {
        let status = self.status(query)?;
        let mut state = self.lock_state();
        if state.reconciliation_required {
            state.reconciliation_inspected = true;
            state.last_inspected_release_uncertain = status.release_uncertain();
        }
        Ok(status)
    }

    /// Explicitly clear `reconciliation_required` after inspecting status via [`Self::reconcile`].
    ///
    /// Refuses if `reconcile` has not been called since the latch was set, or if
    /// the last inspected status reported `release_uncertain`.
    pub fn clear_reconciliation_after_inspection(&self) -> Result<(), ClientError> {
        let mut state = self.lock_state();
        if !state.reconciliation_required {
            return Ok(());
        }
        if !state.reconciliation_inspected {
            return Err(ClientError::ReconciliationNotInspected);
        }
        if state.last_inspected_release_uncertain {
            return Err(ClientError::ReleaseUncertain);
        }
        state.reconciliation_required = false;
        state.reconciliation_inspected = false;
        state.last_inspected_release_uncertain = false;
        Ok(())
    }

    /// Submit one guarded `do <op>` action through `footwork --json --action-result do ...`.
    ///
    /// Pre-spawn checks enforce request validity, durable-token eligibility,
    /// per-operation `footwork.action/1` capability support, stopped-handle refusal,
    /// reconciliation latch refusal, `request_id` payload-conflict refusal, and
    /// single-in-flight mutation exclusivity.
    ///
    /// Structured refusals and pending projections return `Ok(SubmitOutcome::Action(..))`
    /// even on non-zero CLI exit codes. Any post-spawn failure (crash, signal,
    /// timeout, output cap overflow, missing `data.action`, decode error,
    /// mismatched `op`, or mismatched `session_ref`) latches `reconciliation_required = true`
    /// with `may_have_dispatched == true`. Pre-launch spawn errors keep
    /// `may_have_dispatched == false` and do not latch.
    pub fn submit(&self, request: ActionRequest) -> Result<SubmitOutcome, ClientError> {
        request.validate(self.binding.durable)?;
        let op = request.op();
        let command = op.do_command_name();
        let fingerprint = request.fingerprint();

        let _in_flight_guard = {
            let mut state = self.lock_state();
            if !state.capabilities.supports_action_result_op(op) {
                return Err(ClientError::UnsupportedCapability {
                    capability: action_capability_label(op),
                });
            }
            if state.stopped {
                return Err(ClientError::SessionStopped);
            }
            if state.reconciliation_required {
                return Err(ClientError::ReconciliationRequired);
            }
            if let Some(existing) = state.seen_requests.get(&request.request_id)
                && existing != &fingerprint
            {
                return Err(ClientError::RequestIdConflict);
            }
            if self
                .in_flight
                .compare_exchange(false, true, Ordering::AcqRel, Ordering::Acquire)
                .is_err()
            {
                return Err(ClientError::MutationInFlight);
            }
            state
                .seen_requests
                .entry(request.request_id.clone())
                .or_insert(fingerprint);
            InFlightGuard {
                flag: &self.in_flight,
            }
        };

        let mut args = os_args(&["--json", "--action-result", "do", "--session"]);
        args.push(self.binding.session_dir.as_os_str().to_os_string());
        args.push(OsString::from("--snapshot-id"));
        args.push(OsString::from(&request.snapshot_id));
        if let Some(token) = &request.durable_token {
            args.push(OsString::from("--token"));
            args.push(OsString::from(token));
        }
        if request.no_judge {
            args.push(OsString::from("--no-judge"));
        }
        if let Some(settle_s) = request.settle_s {
            args.push(OsString::from("--settle"));
            args.push(OsString::from(format!("{settle_s}")));
        }
        if !request.authorize.is_empty() {
            args.push(OsString::from("--authorize"));
            args.push(OsString::from(request.authorize.join(",")));
        }
        if request.once_only {
            args.push(OsString::from("--once-only"));
        }
        if let Some(wait) = &request.until {
            args.push(OsString::from("--until"));
            args.push(OsString::from(&wait.label));
            if let Some(cond) = &wait.condition {
                args.push(OsString::from("--condition"));
                args.push(OsString::from(cond));
            }
            if let Some(timeout_s) = wait.timeout_s {
                args.push(OsString::from("--timeout"));
                args.push(OsString::from(format!("{timeout_s}")));
            }
            if let Some(hold_ms) = wait.hold_ms {
                args.push(OsString::from("--hold-ms"));
                args.push(OsString::from(hold_ms.to_string()));
            }
        }
        args.push(OsString::from("--"));
        request.payload.push_cli_words(&mut args);

        let output = match self.client.run_mutation(command, &args) {
            Ok(out) => out,
            Err(err) => {
                if err.may_have_dispatched() {
                    self.latch_reconciliation();
                }
                return Err(err);
            }
        };

        let env = match decode_and_verify_envelope(command, &output, true) {
            Ok(env) => env,
            Err(err) => {
                self.latch_reconciliation();
                return Err(err);
            }
        };

        let maybe_action = match decode_action(&output.stdout) {
            Ok(action) => action,
            Err(err) => {
                self.latch_reconciliation();
                return Err(ClientError::PostSpawn {
                    command,
                    cause: PostSpawnCause::InvalidReply { kind: err.kind() },
                    exit_code: Some(env.exit_code),
                    may_have_dispatched: true,
                });
            }
        };

        let Some(action) = maybe_action else {
            self.latch_reconciliation();
            return Err(ClientError::PostSpawn {
                command,
                cause: PostSpawnCause::MissingActionResult,
                exit_code: Some(env.exit_code),
                may_have_dispatched: true,
            });
        };

        if action.op() != op {
            self.latch_reconciliation();
            return Err(ClientError::PostSpawn {
                command,
                cause: PostSpawnCause::InvalidReply {
                    kind: "action_op_mismatch",
                },
                exit_code: Some(env.exit_code),
                may_have_dispatched: true,
            });
        }

        if let Err(err) = self.check_session_ref(action.session_ref(), true) {
            self.latch_reconciliation();
            return Err(err);
        }

        if action.phase() == Phase::Pending {
            self.latch_reconciliation();
        }

        Ok(SubmitOutcome::Action(action))
    }

    fn submit_expected(
        &self,
        expected: ActionOp,
        request: ActionRequest,
        mismatch_reason: &'static str,
    ) -> Result<SubmitOutcome, ClientError> {
        if request.op() != expected {
            return Err(ClientError::InvalidRequest(mismatch_reason));
        }
        self.submit(request)
    }

    /// Submit one guarded click through `footwork --json --action-result do ... -- click <TARGET>`.
    pub fn submit_click(&self, request: ClickRequest) -> Result<SubmitOutcome, ClientError> {
        self.submit(ActionRequest::from(request))
    }

    /// Submit one guarded `do type` action.
    pub fn submit_type(&self, request: ActionRequest) -> Result<SubmitOutcome, ClientError> {
        self.submit_expected(
            ActionOp::Type,
            request,
            "submit_type requires an ActionPayload::Type request",
        )
    }

    /// Submit one guarded `do append` action.
    pub fn submit_append(&self, request: ActionRequest) -> Result<SubmitOutcome, ClientError> {
        self.submit_expected(
            ActionOp::Append,
            request,
            "submit_append requires an ActionPayload::Append request",
        )
    }

    /// Submit one guarded `do enter` action.
    pub fn submit_enter(&self, request: ActionRequest) -> Result<SubmitOutcome, ClientError> {
        self.submit_expected(
            ActionOp::Enter,
            request,
            "submit_enter requires an ActionPayload::Enter request",
        )
    }

    /// Submit one guarded `do scroll` action.
    pub fn submit_scroll(&self, request: ActionRequest) -> Result<SubmitOutcome, ClientError> {
        self.submit_expected(
            ActionOp::Scroll,
            request,
            "submit_scroll requires an ActionPayload::Scroll request",
        )
    }

    /// Submit one guarded `do hover` action.
    pub fn submit_hover(&self, request: ActionRequest) -> Result<SubmitOutcome, ClientError> {
        self.submit_expected(
            ActionOp::Hover,
            request,
            "submit_hover requires an ActionPayload::Hover request",
        )
    }

    /// Submit one guarded `do drag` action.
    pub fn submit_drag(&self, request: ActionRequest) -> Result<SubmitOutcome, ClientError> {
        self.submit_expected(
            ActionOp::Drag,
            request,
            "submit_drag requires an ActionPayload::Drag request",
        )
    }

    /// Submit one guarded `do key` action.
    pub fn submit_key(&self, request: ActionRequest) -> Result<SubmitOutcome, ClientError> {
        self.submit_expected(
            ActionOp::Key,
            request,
            "submit_key requires an ActionPayload::Key request",
        )
    }

    /// Submit one guarded `do hotkey` action.
    pub fn submit_hotkey(&self, request: ActionRequest) -> Result<SubmitOutcome, ClientError> {
        self.submit_expected(
            ActionOp::Hotkey,
            request,
            "submit_hotkey requires an ActionPayload::Hotkey request",
        )
    }

    /// Submit one guarded `do menu` action.
    pub fn submit_menu(&self, request: ActionRequest) -> Result<SubmitOutcome, ClientError> {
        self.submit_expected(
            ActionOp::Menu,
            request,
            "submit_menu requires an ActionPayload::Menu request",
        )
    }

    /// Submit one guarded `do navigate` action.
    pub fn submit_navigate(&self, request: ActionRequest) -> Result<SubmitOutcome, ClientError> {
        self.submit_expected(
            ActionOp::Navigate,
            request,
            "submit_navigate requires an ActionPayload::Navigate request",
        )
    }

    /// Close the bound session via `footwork --json done [ANSWER] [--no-judge] --session <DIR>`.
    pub fn done(&self, request: DoneRequest) -> Result<DoneOutput, ClientError> {
        request.validate()?;

        let _in_flight_guard = {
            if self
                .in_flight
                .compare_exchange(false, true, Ordering::AcqRel, Ordering::Acquire)
                .is_err()
            {
                return Err(ClientError::MutationInFlight);
            }
            InFlightGuard {
                flag: &self.in_flight,
            }
        };

        let mut args = os_args(&["--json", "done", "--session"]);
        args.push(self.binding.session_dir.as_os_str().to_os_string());
        if request.no_judge {
            args.push(OsString::from("--no-judge"));
        }
        for ctx in &request.context_from {
            args.push(OsString::from("--context-from"));
            args.push(ctx.as_os_str().to_os_string());
        }
        if let Some(answer) = &request.answer
            && !answer.is_empty()
        {
            args.push(OsString::from("--"));
            args.push(OsString::from(answer));
        }

        let output = self.client.run_read_only("done", &args)?;
        let env = decode_and_verify_envelope("done", &output, false)?;
        if env.exit_code != 0 {
            return Err(cli_failure(
                "done",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        decode_done(&output.stdout).map_err(|err| ClientError::Protocol {
            command: "done",
            kind: err.kind(),
            may_have_dispatched: false,
        })
    }

    /// Issue a capability-gated cooperative stop request via `footwork --json stop`.
    ///
    /// Refuses with `ClientError::UnsupportedCapability` before launch if CLI
    /// capabilities omit `footwork.stop/1`. On acknowledgement, marks the handle
    /// stopped so subsequent clicks are refused while `status()` and `reconcile()`
    /// remain usable.
    pub fn request_stop(&self, operation_id: Option<&str>) -> Result<StopAck, ClientError> {
        if !self.lock_state().capabilities.supports_cooperative_stop() {
            return Err(ClientError::UnsupportedCapability {
                capability: "footwork.stop/1",
            });
        }
        if let Some(op_id) = operation_id
            && (op_id.trim().is_empty() || op_id.contains('\0'))
        {
            return Err(ClientError::InvalidRequest(
                "stop operation_id must be non-empty without NUL bytes",
            ));
        }

        let mut args = os_args(&["--json", "stop", "--session"]);
        args.push(self.binding.session_dir.as_os_str().to_os_string());
        if let Some(op_id) = operation_id {
            args.push(OsString::from("--operation"));
            args.push(OsString::from(op_id));
        }

        let output = self.client.run_read_only("stop", &args)?;
        let env = decode_and_verify_envelope("stop", &output, false)?;
        if env.exit_code != 0 {
            return Err(cli_failure(
                "stop",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        let ack = decode_stop_ack(&output.stdout).map_err(|err| ClientError::Protocol {
            command: "stop",
            kind: err.kind(),
            may_have_dispatched: false,
        })?;
        self.check_session_ref(ack.session_ref.as_deref(), false)?;
        if let Some(requested) = operation_id
            && ack.operation_id.as_deref() != Some(requested)
        {
            return Err(ClientError::Protocol {
                command: "stop",
                kind: "stop_operation_id_mismatch",
                may_have_dispatched: false,
            });
        }

        self.lock_state().stopped = true;
        if ack.settlement == footwork_contracts::StopSettlement::Pending {
            self.latch_reconciliation();
        }
        Ok(ack)
    }

    /// Begin a private take ledger via `footwork --json take begin`.
    pub fn begin_take(&self) -> Result<TakeBoundary, ClientError> {
        {
            let state = self.lock_state();
            if state.stopped {
                return Err(ClientError::SessionStopped);
            }
            if state.reconciliation_required {
                return Err(ClientError::ReconciliationRequired);
            }
        }
        let mut args = os_args(&["--json", "take", "begin", "--session"]);
        args.push(self.binding.session_dir.as_os_str().to_os_string());
        let output = self.client.run_read_only("take begin", &args)?;
        let env = decode_and_verify_envelope("take begin", &output, false)?;
        if env.exit_code != 0 {
            return Err(cli_failure(
                "take begin",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        let boundary =
            decode_take_boundary(&output.stdout).map_err(|err| ClientError::Protocol {
                command: "take begin",
                kind: err.kind(),
                may_have_dispatched: false,
            })?;
        if boundary.boundary != TakeBoundaryKind::Begin {
            return Err(ClientError::Protocol {
                command: "take begin",
                kind: "unexpected_take_boundary",
                may_have_dispatched: false,
            });
        }
        Ok(boundary)
    }

    /// Close an active take ledger via `footwork --json take end`.
    pub fn end_take(&self) -> Result<TakeBoundary, ClientError> {
        let mut args = os_args(&["--json", "take", "end", "--session"]);
        args.push(self.binding.session_dir.as_os_str().to_os_string());
        let output = self.client.run_read_only("take end", &args)?;
        let env = decode_and_verify_envelope("take end", &output, false)?;
        if env.exit_code != 0 {
            return Err(cli_failure(
                "take end",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        let boundary =
            decode_take_boundary(&output.stdout).map_err(|err| ClientError::Protocol {
                command: "take end",
                kind: err.kind(),
                may_have_dispatched: false,
            })?;
        if boundary.boundary != TakeBoundaryKind::End {
            return Err(ClientError::Protocol {
                command: "take end",
                kind: "unexpected_take_boundary",
                may_have_dispatched: false,
            });
        }
        Ok(boundary)
    }

    /// Export a closed take into a private four-file directory via `footwork --json take export`.
    pub fn export_closed_take(
        &self,
        request: &ExportTakeRequest,
    ) -> Result<TakeExportOutput, ClientError> {
        request.validate()?;
        let mut args = os_args(&["--json", "take", "export", "--session"]);
        args.push(self.binding.session_dir.as_os_str().to_os_string());
        args.push(OsString::from("--media"));
        args.push(request.media.as_os_str().to_os_string());
        args.push(OsString::from("--frames"));
        args.push(request.frames.as_os_str().to_os_string());
        args.push(OsString::from("--capture"));
        args.push(request.capture.as_os_str().to_os_string());
        args.push(OsString::from("--output"));
        args.push(request.output.as_os_str().to_os_string());

        let output = self.client.run_read_only("take export", &args)?;
        let env = decode_and_verify_envelope("take export", &output, false)?;
        if env.exit_code != 0 {
            return Err(cli_failure(
                "take export",
                env.exit_code,
                env.error.as_ref(),
                false,
            ));
        }
        decode_take_export(&output.stdout).map_err(|err| ClientError::Protocol {
            command: "take export",
            kind: err.kind(),
            may_have_dispatched: false,
        })
    }

    fn latch_reconciliation(&self) {
        let mut state = self.lock_state();
        state.reconciliation_required = true;
        state.reconciliation_inspected = false;
        state.last_inspected_release_uncertain = false;
    }

    fn check_session_ref(
        &self,
        actual: Option<&str>,
        may_have_dispatched: bool,
    ) -> Result<(), ClientError> {
        if let (Some(expected), Some(actual)) =
            (self.binding.expected_session_ref.as_deref(), actual)
            && expected != actual
        {
            return Err(ClientError::SessionRefMismatch {
                may_have_dispatched,
            });
        }
        Ok(())
    }
}

struct InFlightGuard<'a> {
    flag: &'a AtomicBool,
}

impl Drop for InFlightGuard<'_> {
    fn drop(&mut self) {
        self.flag.store(false, Ordering::Release);
    }
}

fn os_args(items: &[&str]) -> Vec<OsString> {
    items.iter().map(OsString::from).collect()
}

const fn action_capability_label(op: ActionOp) -> &'static str {
    match op {
        ActionOp::Click => "footwork.action/1 (do click)",
        ActionOp::Type => "footwork.action/1 (do type)",
        ActionOp::Append => "footwork.action/1 (do append)",
        ActionOp::Enter => "footwork.action/1 (do enter)",
        ActionOp::Scroll => "footwork.action/1 (do scroll)",
        ActionOp::Hover => "footwork.action/1 (do hover)",
        ActionOp::Drag => "footwork.action/1 (do drag)",
        ActionOp::Key => "footwork.action/1 (do key)",
        ActionOp::Hotkey => "footwork.action/1 (do hotkey)",
        ActionOp::Menu => "footwork.action/1 (do menu)",
        ActionOp::Navigate => "footwork.action/1 (do navigate)",
    }
}

fn map_run_error(command: &'static str, err: RunError, may_have_dispatched: bool) -> ClientError {
    match err {
        RunError::PreLaunch(io_kind) => ClientError::PreLaunch { command, io_kind },
        RunError::PostSpawn(cause) => ClientError::PostSpawn {
            command,
            cause,
            exit_code: None,
            may_have_dispatched,
        },
    }
}

fn decode_and_verify_envelope(
    command: &'static str,
    output: &CommandOutput,
    may_have_dispatched: bool,
) -> Result<footwork_contracts::Envelope<EmptyData>, ClientError> {
    let Some(os_exit) = output.exit_code else {
        return Err(ClientError::PostSpawn {
            command,
            cause: PostSpawnCause::SignalTerminated,
            exit_code: None,
            may_have_dispatched,
        });
    };
    let env =
        decode_envelope::<EmptyData>(&output.stdout).map_err(|err| ClientError::PostSpawn {
            command,
            cause: PostSpawnCause::InvalidReply { kind: err.kind() },
            exit_code: Some(os_exit),
            may_have_dispatched,
        })?;
    if env.exit_code != os_exit {
        return Err(ClientError::PostSpawn {
            command,
            cause: PostSpawnCause::ExitCodeMismatch,
            exit_code: Some(os_exit),
            may_have_dispatched,
        });
    }
    Ok(env)
}

fn cli_failure(
    command: &'static str,
    exit_code: i64,
    error: Option<&footwork_contracts::CliError>,
    may_have_dispatched: bool,
) -> ClientError {
    let cli_code = error.and_then(|e| sanitize_cli_code(&e.code));
    ClientError::CliFailure {
        command,
        exit_code,
        cli_code,
        may_have_dispatched,
    }
}
