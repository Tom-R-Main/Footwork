//! End-to-end verification driver exercising `footwork_client::FootworkClient`
//! and `footwork_contracts::verify_take_proof` against a real Footwork CLI
//! executable or simulated-Mac CLI wrapper.
//!
//! Subcommands:
//!   capabilities        --exe <path> [--base-arg <arg>...] [--env K=V...] [--cwd <dir>]
//!   golden-take         --exe <path> ... --session <dir> --plan <path> --request-id <id> --target <tok> [--begin-take]
//!   export-and-verify   --exe <path> ... --session <dir> --media <p> --capture <p> --frames <p> --output <dir>
//!   verify-proof        --export-dir <dir> [--media <p> --capture <p> --frames <p>] [--allow-non-private]
//!   submit-click        --exe <path> ... --session <dir> --request-id <id> --snapshot-id <sid|auto> --target <tok> [--durable] [--token <t>]
//!   crash-and-reconcile --exe <path> ... --session <dir> --request-id <id> --second-request-id <id2> --target <tok> [--durable] [--token <t>] [--second-token <t2>]
//!   stop-roundtrip      --exe <path> ... --session <dir> [--operation <op_id>]
//!   control-status      --exe <path> ...
//!
//! Emits a single structured JSON object to stdout on every completed run.

#![forbid(unsafe_code)]

use std::env;
use std::ffi::OsString;
use std::path::PathBuf;
use std::process::{Command, ExitCode, Stdio};
use std::time::Duration;

use footwork_client::{
    ActionResult, Capabilities, ClickRequest, ClickTarget, ClientConfig, ClientError, Effect,
    ExportTakeRequest, FootworkClient, Observation, PreflightOutcome, SessionBinding,
    SessionStatus, SessionStatusKind, StatusQuery, StopAck, SubmitOutcome, TakeBoundary,
    TakeExportOutput,
};
use footwork_contracts::{
    ExternalRecorderFiles, ProofVerifyOptions, VerifiedTakeProof, decode_capabilities,
    verify_take_proof,
};
use serde_json::{Value, json};

#[derive(Default)]
struct CommonCli {
    exe: Option<PathBuf>,
    base_args: Vec<OsString>,
    envs: Vec<(OsString, OsString)>,
    cwd: Option<PathBuf>,
    timeout_ms: Option<u64>,
    session: Option<PathBuf>,
    durable: bool,
    expected_session_ref: Option<String>,
}

impl CommonCli {
    fn build_config(&self) -> Result<ClientConfig, String> {
        let exe = self
            .exe
            .as_ref()
            .ok_or_else(|| "missing required --exe".to_owned())?;
        let mut cfg = ClientConfig::new(exe).with_base_args(self.base_args.clone());
        for (k, v) in &self.envs {
            cfg = cfg.with_env(k.clone(), v.clone());
        }
        if let Some(cwd) = &self.cwd {
            cfg = cfg.with_working_dir(cwd);
        }
        if let Some(ms) = self.timeout_ms {
            cfg = cfg.with_timeout(Duration::from_millis(ms));
        }
        Ok(cfg)
    }

    fn build_client(&self) -> Result<FootworkClient, String> {
        let cfg = self.build_config()?;
        FootworkClient::new(cfg).map_err(|err| format!("client init failed: {err}"))
    }

    fn build_binding(&self) -> Result<SessionBinding, String> {
        let session = self
            .session
            .as_ref()
            .ok_or_else(|| "missing required --session".to_owned())?;
        let mut binding = if self.durable {
            SessionBinding::durable(session)
        } else {
            SessionBinding::ordinary(session)
        };
        if let Some(expected) = &self.expected_session_ref {
            binding = binding.with_expected_session_ref(expected.clone());
        }
        Ok(binding)
    }
}

fn next_os(args: &mut impl Iterator<Item = OsString>, flag: &str) -> Result<OsString, String> {
    args.next()
        .ok_or_else(|| format!("missing value for {flag}"))
}

fn next_str(args: &mut impl Iterator<Item = OsString>, flag: &str) -> Result<String, String> {
    let raw = next_os(args, flag)?;
    raw.into_string()
        .map_err(|_| format!("non-UTF-8 value for {flag}"))
}

fn next_path(args: &mut impl Iterator<Item = OsString>, flag: &str) -> Result<PathBuf, String> {
    Ok(PathBuf::from(next_os(args, flag)?))
}

fn parse_env_pair(raw: &str) -> Result<(OsString, OsString), String> {
    let (k, v) = raw
        .split_once('=')
        .ok_or_else(|| format!("--env must be KEY=VALUE, got {raw:?}"))?;
    Ok((OsString::from(k), OsString::from(v)))
}

fn parse_target(raw: &str) -> Result<ClickTarget, String> {
    if let Some(id_str) = raw.strip_prefix("id:") {
        let id = id_str
            .parse::<i64>()
            .map_err(|_| format!("invalid integer element id in {raw:?}"))?;
        return Ok(ClickTarget::ElementId(id));
    }
    if let Some(label) = raw.strip_prefix("label:") {
        return Ok(ClickTarget::Label(label.to_owned()));
    }
    Ok(ClickTarget::Label(raw.to_owned()))
}

fn parse_common_flag(
    flag: &str,
    args: &mut impl Iterator<Item = OsString>,
    common: &mut CommonCli,
) -> Result<bool, String> {
    match flag {
        "--exe" => {
            common.exe = Some(next_path(args, flag)?);
            Ok(true)
        }
        "--base-arg" => {
            common.base_args.push(next_os(args, flag)?);
            Ok(true)
        }
        "--env" => {
            let pair = next_str(args, flag)?;
            common.envs.push(parse_env_pair(&pair)?);
            Ok(true)
        }
        "--cwd" => {
            common.cwd = Some(next_path(args, flag)?);
            Ok(true)
        }
        "--timeout-ms" => {
            let raw = next_str(args, flag)?;
            let ms = raw
                .parse::<u64>()
                .map_err(|_| format!("invalid --timeout-ms value: {raw:?}"))?;
            common.timeout_ms = Some(ms);
            Ok(true)
        }
        "--session" => {
            common.session = Some(next_path(args, flag)?);
            Ok(true)
        }
        "--durable" => {
            common.durable = true;
            Ok(true)
        }
        "--expected-session-ref" => {
            common.expected_session_ref = Some(next_str(args, flag)?);
            Ok(true)
        }
        _ => Ok(false),
    }
}

fn capabilities_json(caps: &Capabilities) -> Value {
    json!({
        "supports_action_result_click": caps.supports_action_result_click(),
        "supports_action_result_status": caps.supports_action_result_status(),
        "supports_cooperative_stop": caps.supports_cooperative_stop(),
        "supports_gesture_cancellation_move": caps.supports_gesture_cancellation("move"),
        "supports_gesture_cancellation_drag": caps.supports_gesture_cancellation("drag"),
        "action_result": caps.action_result.as_ref().map(|a| json!({
            "schema": a.schema,
            "prefix": a.prefix,
            "commands": a.commands,
        })),
        "stop": caps.stop.as_ref().map(|s| json!({
            "schema": s.schema,
            "command": s.command,
            "cooperative_pre_dispatch": s.cooperative_pre_dispatch,
            "cancellable_gestures": s.cancellable_gestures,
        })),
    })
}

fn observation_json(obs: &Observation) -> Value {
    json!({
        "schema": obs.schema,
        "version": obs.version,
        "snapshot_id": obs.snapshot_id,
        "app": obs.app,
        "title": obs.title,
        "incomplete": obs.incomplete,
        "element_count": obs.elements.len(),
        "secrets_withheld": obs.secrets_withheld,
    })
}

fn preflight_json(outcome: &PreflightOutcome) -> Value {
    let report = outcome.report();
    json!({
        "is_ready": outcome.is_ready(),
        "schema": report.schema,
        "route": report.route,
        "dispatched": report.dispatched,
        "authorized": report.authorized,
        "recheck_at_dispatch": report.recheck_at_dispatch,
        "ready": report.ready,
        "step_count": report.steps.len(),
        "first_blocker": report.first_blocker.as_ref().map(|b| json!({
            "step": b.step,
            "axis": b.axis,
            "status": b.status.map(|s| s.as_str()),
            "code": b.code,
        })),
    })
}

fn effect_label(effect: &Effect) -> String {
    effect.as_str().to_owned()
}

fn action_json(action: &ActionResult) -> Value {
    json!({
        "schema": action.schema(),
        "op": action.op().as_str(),
        "phase": action.phase().as_str(),
        "dispatched": action.dispatched(),
        "may_have_dispatched": action.may_have_dispatched(),
        "effect": action.effect().map(effect_label),
        "delivery": action.delivery(),
        "code": action.code(),
        "session_ref": action.session_ref(),
        "operation_id": action.operation_id(),
        "action_id": action.action_id(),
        "take_id": action.take_id(),
        "snapshot_id": action.snapshot_id(),
        "readback_snapshot_id": action.readback_snapshot_id(),
    })
}

fn take_boundary_json(boundary: &TakeBoundary) -> Value {
    json!({
        "take": boundary.take,
        "boundary": boundary.boundary.as_str(),
        "clock": boundary.clock,
        "ledger": boundary.ledger,
    })
}

fn take_export_json(out: &TakeExportOutput) -> Value {
    json!({
        "output": out.output,
        "files": out.files,
        "binding": {
            "schema": out.binding.schema,
            "take": out.binding.take,
            "clock": out.binding.clock,
            "window_id": out.binding.window_id,
            "window": out.binding.window,
            "content": out.binding.content,
            "media_sha256": out.binding.media_sha256,
            "capture_sha256": out.binding.capture_sha256,
            "frames_sha256": out.binding.frames_sha256,
            "session_sha256": out.binding.session_sha256,
            "gestures_sha256": out.binding.gestures_sha256,
            "events_sha256": out.binding.events_sha256,
        },
    })
}

fn verified_proof_json(verified: &VerifiedTakeProof) -> Value {
    json!({
        "verified": true,
        "structural_only": verified.structural_only,
        "take_id": verified.take_id,
        "clock": verified.clock,
        "window_id": verified.window_id,
        "window": verified.window,
        "content": verified.content,
        "take_start_ns": verified.take_start_ns,
        "take_end_ns": verified.take_end_ns,
        "action_count": verified.action_count,
        "interrupted_action_count": verified.interrupted_action_count,
        "gesture_count": verified.gesture_count,
        "unassessed_gesture_count": verified.unassessed_gesture_count,
        "session_line_count": verified.session_line_count,
        "event_line_count": verified.event_line_count,
        "external_recorder_verified": verified.external_recorder_verified,
        "hashes": {
            "media_sha256": verified.hashes.media_sha256,
            "capture_sha256": verified.hashes.capture_sha256,
            "frames_sha256": verified.hashes.frames_sha256,
            "session_sha256": verified.hashes.session_sha256,
            "gestures_sha256": verified.hashes.gestures_sha256,
            "events_sha256": verified.hashes.events_sha256,
        },
    })
}

fn stop_ack_json(ack: &StopAck) -> Value {
    json!({
        "schema": ack.schema,
        "acknowledged": ack.acknowledged,
        "stop_id": ack.stop_id,
        "session_ref": ack.session_ref,
        "operation_id": ack.operation_id,
        "revoked_tokens": ack.revoked_tokens,
        "settlement": ack.settlement.as_str(),
    })
}

fn session_status_json(status: &SessionStatus) -> Value {
    let detail = match &status.kind {
        SessionStatusKind::Ordinary(ord) => json!({
            "kind": "ordinary",
            "status": ord.status,
            "mode": ord.mode,
            "app": ord.app,
            "pid": ord.pid,
            "window_id": ord.window_id,
            "posture": ord.posture,
            "step": ord.step,
            "snapshot_id": ord.snapshot_id,
            "coordination_token": ord.coordination_token,
            "has_pending": ord.pending.is_some(),
            "pending_dispatched": ord.pending.as_ref().and_then(|p| p.dispatched),
            "pending_code": ord.pending.as_ref().and_then(|p| p.code.as_deref()),
            "pending_release_uncertain": ord.pending.as_ref().is_some_and(|p| p.release_uncertain),
        }),
        SessionStatusKind::Durable(dur) => json!({
            "kind": "durable",
            "authority": dur.authority,
            "session_id": dur.session_id,
            "operations": dur.operations.iter().map(|op| json!({
                "operation_id": op.operation_id,
                "client_token": op.client_token,
                "state": op.state,
                "disposition": op.disposition,
                "phase": op.phase,
                "is_unresolved": op.is_unresolved(),
            })).collect::<Vec<_>>(),
            "domain_unresolved_count": dur.domain_unresolved.len(),
        }),
    };
    json!({
        "is_durable": status.is_durable(),
        "session_ref": status.session_ref(),
        "has_pending_or_unresolved": status.has_pending_or_unresolved(),
        "release_uncertain": status.release_uncertain(),
        "action": status.action().map(action_json),
        "detail": detail,
    })
}

fn client_error_json(err: &ClientError) -> Value {
    let variant = match err {
        ClientError::InvalidConfig(_) => "InvalidConfig",
        ClientError::InvalidRequest(_) => "InvalidRequest",
        ClientError::UnsupportedCapability { .. } => "UnsupportedCapability",
        ClientError::SessionStopped => "SessionStopped",
        ClientError::ReconciliationRequired => "ReconciliationRequired",
        ClientError::ReconciliationNotInspected => "ReconciliationNotInspected",
        ClientError::ReleaseUncertain => "ReleaseUncertain",
        ClientError::MutationInFlight => "MutationInFlight",
        ClientError::RequestIdConflict => "RequestIdConflict",
        ClientError::SessionRefMismatch { .. } => "SessionRefMismatch",
        ClientError::PreLaunch { .. } => "PreLaunch",
        ClientError::PostSpawn { .. } => "PostSpawn",
        ClientError::CliFailure { .. } => "CliFailure",
        ClientError::Protocol { .. } => "Protocol",
    };
    let (post_spawn_cause, exit_code, cli_code) = match err {
        ClientError::PostSpawn {
            cause, exit_code, ..
        } => (Some(cause.kind()), *exit_code, None),
        ClientError::CliFailure {
            exit_code,
            cli_code,
            ..
        } => (None, Some(*exit_code), cli_code.clone()),
        _ => (None, None, None),
    };
    json!({
        "variant": variant,
        "kind": err.kind(),
        "may_have_dispatched": err.may_have_dispatched(),
        "post_spawn_cause": post_spawn_cause,
        "exit_code": exit_code,
        "cli_code": cli_code,
        "display": err.to_string(),
    })
}

fn cmd_capabilities(args: &mut impl Iterator<Item = OsString>) -> Result<Value, String> {
    let mut common = CommonCli::default();
    while let Some(arg) = args.next() {
        let flag = arg
            .to_str()
            .ok_or_else(|| "non-UTF-8 flag in capabilities".to_owned())?;
        if !parse_common_flag(flag, args, &mut common)? {
            return Err(format!("unknown flag for capabilities: {flag}"));
        }
    }

    let client = common.build_client()?;
    let schema_do = client
        .capabilities()
        .map_err(|err| format!("capabilities() failed: {err}"))?;

    // Also probe root `footwork --json schema` and decode with the same contract decoder.
    let cfg = common.build_config()?;
    let mut cmd = Command::new(&cfg.executable);
    cmd.args(&cfg.base_args);
    cmd.args(["--json", "schema"]);
    cmd.stdin(Stdio::null());
    cmd.stdout(Stdio::piped());
    cmd.stderr(Stdio::piped());
    if let Some(cwd) = &cfg.working_dir {
        cmd.current_dir(cwd);
    }
    for (k, v) in &cfg.env {
        cmd.env(k, v);
    }
    let root_out = cmd
        .output()
        .map_err(|err| format!("root schema spawn failed: {}", err.kind()))?;
    if !root_out.status.success() {
        return Err(format!(
            "root schema exited with status {:?}",
            root_out.status.code()
        ));
    }
    let schema_root = decode_capabilities(&root_out.stdout)
        .map_err(|err| format!("root schema decode failed: {}", err.kind()))?;

    Ok(json!({
        "schema_do": capabilities_json(&schema_do),
        "schema_root": capabilities_json(&schema_root),
        "capabilities_match": schema_do == schema_root,
    }))
}

fn cmd_golden_take(args: &mut impl Iterator<Item = OsString>) -> Result<Value, String> {
    let mut common = CommonCli::default();
    let mut plan_path: Option<PathBuf> = None;
    let mut request_id: Option<String> = None;
    let mut target_raw: Option<String> = None;
    let mut begin_take = false;
    let mut no_judge = true;
    let mut settle_s = Some(0.0_f64);

    while let Some(arg) = args.next() {
        let flag = arg
            .to_str()
            .ok_or_else(|| "non-UTF-8 flag in golden-take".to_owned())?;
        if parse_common_flag(flag, args, &mut common)? {
            continue;
        }
        match flag {
            "--plan" => plan_path = Some(next_path(args, flag)?),
            "--request-id" => request_id = Some(next_str(args, flag)?),
            "--target" => target_raw = Some(next_str(args, flag)?),
            "--begin-take" => begin_take = true,
            "--judge" => no_judge = false,
            "--no-judge" => no_judge = true,
            "--settle-s" => {
                let raw = next_str(args, flag)?;
                let parsed = raw
                    .parse::<f64>()
                    .map_err(|_| format!("invalid --settle-s: {raw:?}"))?;
                settle_s = Some(parsed);
            }
            _ => return Err(format!("unknown flag for golden-take: {flag}")),
        }
    }

    let plan_path = plan_path.ok_or_else(|| "missing required --plan".to_owned())?;
    let request_id = request_id.ok_or_else(|| "missing required --request-id".to_owned())?;
    let target = parse_target(&target_raw.ok_or_else(|| "missing required --target".to_owned())?)?;

    let client = common.build_client()?;
    let binding = common.build_binding()?;
    let handle = client
        .attach(binding)
        .map_err(|err| format!("attach failed: {err}"))?;
    let caps = handle.capabilities();

    let begin_boundary = if begin_take {
        Some(
            handle
                .begin_take()
                .map_err(|err| format!("begin_take failed: {err}"))?,
        )
    } else {
        None
    };

    let obs = handle
        .observe()
        .map_err(|err| format!("observe failed: {err}"))?;
    let preflight = handle
        .preflight(&plan_path)
        .map_err(|err| format!("preflight failed: {err}"))?;

    let mut req = ClickRequest::new(request_id, obs.snapshot_id.clone(), target);
    req.no_judge = no_judge;
    req.settle_s = settle_s;

    let SubmitOutcome::Action(action) = handle
        .submit_click(req)
        .map_err(|err| format!("submit_click failed: {err}"))?;

    let end_boundary = handle
        .end_take()
        .map_err(|err| format!("end_take failed: {err}"))?;

    Ok(json!({
        "capabilities": capabilities_json(&caps),
        "begin_take": begin_boundary.as_ref().map(take_boundary_json),
        "observation": observation_json(&obs),
        "preflight": preflight_json(&preflight),
        "click": action_json(&action),
        "end_take": take_boundary_json(&end_boundary),
        "reconciliation_required": handle.reconciliation_required(),
    }))
}

fn cmd_export_and_verify(args: &mut impl Iterator<Item = OsString>) -> Result<Value, String> {
    let mut common = CommonCli::default();
    let mut media: Option<PathBuf> = None;
    let mut capture: Option<PathBuf> = None;
    let mut frames: Option<PathBuf> = None;
    let mut output: Option<PathBuf> = None;

    while let Some(arg) = args.next() {
        let flag = arg
            .to_str()
            .ok_or_else(|| "non-UTF-8 flag in export-and-verify".to_owned())?;
        if parse_common_flag(flag, args, &mut common)? {
            continue;
        }
        match flag {
            "--media" => media = Some(next_path(args, flag)?),
            "--capture" => capture = Some(next_path(args, flag)?),
            "--frames" => frames = Some(next_path(args, flag)?),
            "--output" => output = Some(next_path(args, flag)?),
            _ => return Err(format!("unknown flag for export-and-verify: {flag}")),
        }
    }

    let media = media.ok_or_else(|| "missing required --media".to_owned())?;
    let capture = capture.ok_or_else(|| "missing required --capture".to_owned())?;
    let frames = frames.ok_or_else(|| "missing required --frames".to_owned())?;
    let output = output.ok_or_else(|| "missing required --output".to_owned())?;

    let client = common.build_client()?;
    let binding = common.build_binding()?;
    let handle = client
        .attach(binding)
        .map_err(|err| format!("attach failed: {err}"))?;

    let export_req = ExportTakeRequest {
        media: media.clone(),
        frames: frames.clone(),
        capture: capture.clone(),
        output: output.clone(),
    };
    let exported = handle
        .export_closed_take(&export_req)
        .map_err(|err| format!("export_closed_take failed: {err}"))?;

    let options = ProofVerifyOptions {
        require_private_permissions: true,
        external_recorder: Some(ExternalRecorderFiles {
            media,
            capture,
            frames,
        }),
    };
    let proof = verify_take_proof(&output, &options)
        .map_err(|err| format!("verify_take_proof failed: {}", err.kind()))?;

    Ok(json!({
        "export": take_export_json(&exported),
        "proof": verified_proof_json(&proof),
    }))
}

fn cmd_verify_proof(args: &mut impl Iterator<Item = OsString>) -> Result<Value, String> {
    let mut export_dir: Option<PathBuf> = None;
    let mut media: Option<PathBuf> = None;
    let mut capture: Option<PathBuf> = None;
    let mut frames: Option<PathBuf> = None;
    let mut require_private_permissions = true;

    while let Some(arg) = args.next() {
        let flag = arg
            .to_str()
            .ok_or_else(|| "non-UTF-8 flag in verify-proof".to_owned())?;
        match flag {
            "--export-dir" => export_dir = Some(next_path(args, flag)?),
            "--media" => media = Some(next_path(args, flag)?),
            "--capture" => capture = Some(next_path(args, flag)?),
            "--frames" => frames = Some(next_path(args, flag)?),
            "--allow-non-private" => require_private_permissions = false,
            _ => return Err(format!("unknown flag for verify-proof: {flag}")),
        }
    }

    let export_dir = export_dir.ok_or_else(|| "missing required --export-dir".to_owned())?;
    let external_recorder = match (media, capture, frames) {
        (Some(media), Some(capture), Some(frames)) => Some(ExternalRecorderFiles {
            media,
            capture,
            frames,
        }),
        (None, None, None) => None,
        _ => return Err("--media, --capture, and --frames must be supplied together".to_owned()),
    };

    let options = ProofVerifyOptions {
        require_private_permissions,
        external_recorder,
    };
    match verify_take_proof(&export_dir, &options) {
        Ok(verified) => Ok(verified_proof_json(&verified)),
        Err(err) => Ok(json!({
            "verified": false,
            "error_kind": err.kind(),
            "error_display": err.to_string(),
        })),
    }
}

fn cmd_submit_click(args: &mut impl Iterator<Item = OsString>) -> Result<Value, String> {
    let mut common = CommonCli::default();
    let mut request_id: Option<String> = None;
    let mut snapshot_id: Option<String> = None;
    let mut target_raw: Option<String> = None;
    let mut durable_token: Option<String> = None;
    let mut no_judge = true;
    let mut settle_s = Some(0.0_f64);

    while let Some(arg) = args.next() {
        let flag = arg
            .to_str()
            .ok_or_else(|| "non-UTF-8 flag in submit-click".to_owned())?;
        if parse_common_flag(flag, args, &mut common)? {
            continue;
        }
        match flag {
            "--request-id" => request_id = Some(next_str(args, flag)?),
            "--snapshot-id" => snapshot_id = Some(next_str(args, flag)?),
            "--target" => target_raw = Some(next_str(args, flag)?),
            "--token" => durable_token = Some(next_str(args, flag)?),
            "--judge" => no_judge = false,
            "--no-judge" => no_judge = true,
            "--settle-s" => {
                let raw = next_str(args, flag)?;
                let parsed = raw
                    .parse::<f64>()
                    .map_err(|_| format!("invalid --settle-s: {raw:?}"))?;
                settle_s = Some(parsed);
            }
            _ => return Err(format!("unknown flag for submit-click: {flag}")),
        }
    }

    let request_id = request_id.ok_or_else(|| "missing required --request-id".to_owned())?;
    let snapshot_id_arg = snapshot_id.ok_or_else(|| "missing required --snapshot-id".to_owned())?;
    let target = parse_target(&target_raw.ok_or_else(|| "missing required --target".to_owned())?)?;

    let client = common.build_client()?;
    let binding = common.build_binding()?;
    let handle = client
        .attach(binding)
        .map_err(|err| format!("attach failed: {err}"))?;

    let resolved_snapshot_id = if snapshot_id_arg == "auto" {
        handle
            .observe()
            .map_err(|err| format!("observe failed: {err}"))?
            .snapshot_id
    } else {
        snapshot_id_arg
    };

    let mut req = ClickRequest::new(request_id, resolved_snapshot_id.clone(), target);
    req.durable_token = durable_token;
    req.no_judge = no_judge;
    req.settle_s = settle_s;

    let result = match handle.submit_click(req) {
        Ok(SubmitOutcome::Action(action)) => json!({
            "outcome": "action",
            "snapshot_id_sent": resolved_snapshot_id,
            "action": action_json(&action),
            "reconciliation_required": handle.reconciliation_required(),
        }),
        Err(err) => json!({
            "outcome": "error",
            "snapshot_id_sent": resolved_snapshot_id,
            "error": client_error_json(&err),
            "reconciliation_required": handle.reconciliation_required(),
        }),
    };
    Ok(result)
}

fn cmd_crash_and_reconcile(args: &mut impl Iterator<Item = OsString>) -> Result<Value, String> {
    let mut common = CommonCli::default();
    let mut request_id: Option<String> = None;
    let mut second_request_id: Option<String> = None;
    let mut target_raw: Option<String> = None;
    let mut token: Option<String> = None;
    let mut second_token: Option<String> = None;

    while let Some(arg) = args.next() {
        let flag = arg
            .to_str()
            .ok_or_else(|| "non-UTF-8 flag in crash-and-reconcile".to_owned())?;
        if parse_common_flag(flag, args, &mut common)? {
            continue;
        }
        match flag {
            "--request-id" => request_id = Some(next_str(args, flag)?),
            "--second-request-id" => second_request_id = Some(next_str(args, flag)?),
            "--target" => target_raw = Some(next_str(args, flag)?),
            "--token" => token = Some(next_str(args, flag)?),
            "--second-token" => second_token = Some(next_str(args, flag)?),
            _ => return Err(format!("unknown flag for crash-and-reconcile: {flag}")),
        }
    }

    let request_id = request_id.ok_or_else(|| "missing required --request-id".to_owned())?;
    let second_request_id =
        second_request_id.ok_or_else(|| "missing required --second-request-id".to_owned())?;
    let target = parse_target(&target_raw.ok_or_else(|| "missing required --target".to_owned())?)?;

    let client = common.build_client()?;
    let binding = common.build_binding()?;
    let durable = binding.durable;
    let handle = client
        .attach(binding)
        .map_err(|err| format!("attach failed: {err}"))?;

    let obs = handle
        .observe()
        .map_err(|err| format!("observe failed: {err}"))?;

    let mut first_req = ClickRequest::new(request_id, obs.snapshot_id.clone(), target.clone());
    first_req.durable_token = token;
    first_req.no_judge = true;
    first_req.settle_s = Some(0.0);

    let first_click = match handle.submit_click(first_req) {
        Ok(SubmitOutcome::Action(action)) => json!({
            "outcome": "action",
            "action": action_json(&action),
            "reconciliation_required_after": handle.reconciliation_required(),
        }),
        Err(err) => json!({
            "outcome": "error",
            "error": client_error_json(&err),
            "reconciliation_required_after": handle.reconciliation_required(),
        }),
    };

    // Second click on the same latched handle MUST be rejected locally with ZERO extra spawns.
    let mut second_req = ClickRequest::new(second_request_id, obs.snapshot_id.clone(), target);
    second_req.durable_token = second_token;
    second_req.no_judge = true;
    second_req.settle_s = Some(0.0);

    let second_click = match handle.submit_click(second_req) {
        Ok(SubmitOutcome::Action(action)) => json!({
            "outcome": "action",
            "action": action_json(&action),
            "reconciliation_required_after": handle.reconciliation_required(),
        }),
        Err(err) => json!({
            "outcome": "error",
            "error": client_error_json(&err),
            "reconciliation_required_after": handle.reconciliation_required(),
        }),
    };

    let clear_before_reconcile = match handle.clear_reconciliation_after_inspection() {
        Ok(()) => json!({"ok": true}),
        Err(err) => json!({"ok": false, "error": client_error_json(&err)}),
    };

    // Explicit reconciliation calls real `footwork --json --action-result status`.
    let query = StatusQuery {
        operation_id: None,
        reconcile: durable,
    };
    let status = handle
        .reconcile(&query)
        .map_err(|err| format!("reconcile failed: {err}"))?;
    let latched_after_reconcile = handle.reconciliation_required();

    let clear_after_reconcile = match handle.clear_reconciliation_after_inspection() {
        Ok(()) => json!({
            "ok": true,
            "reconciliation_required_after": handle.reconciliation_required(),
        }),
        Err(err) => json!({
            "ok": false,
            "error": client_error_json(&err),
            "reconciliation_required_after": handle.reconciliation_required(),
        }),
    };

    Ok(json!({
        "observed_snapshot_id": obs.snapshot_id,
        "first_click": first_click,
        "second_click": second_click,
        "clear_before_reconcile": clear_before_reconcile,
        "reconcile_status": session_status_json(&status),
        "reconciliation_required_after_reconcile": latched_after_reconcile,
        "clear_after_reconcile": clear_after_reconcile,
    }))
}

fn cmd_stop_roundtrip(args: &mut impl Iterator<Item = OsString>) -> Result<Value, String> {
    let mut common = CommonCli::default();
    let mut operation_id: Option<String> = None;

    while let Some(arg) = args.next() {
        let flag = arg
            .to_str()
            .ok_or_else(|| "non-UTF-8 flag in stop-roundtrip".to_owned())?;
        if parse_common_flag(flag, args, &mut common)? {
            continue;
        }
        match flag {
            "--operation" => operation_id = Some(next_str(args, flag)?),
            _ => return Err(format!("unknown flag for stop-roundtrip: {flag}")),
        }
    }

    let client = common.build_client()?;
    let binding = common.build_binding()?;
    let handle = client
        .attach(binding)
        .map_err(|err| format!("attach failed: {err}"))?;

    let ack = handle
        .request_stop(operation_id.as_deref())
        .map_err(|err| format!("request_stop failed: {err}"))?;

    let mut blocked_req = ClickRequest::new(
        "post-stop-local",
        "s00000001",
        ClickTarget::Label("7".to_owned()),
    );
    blocked_req.no_judge = true;
    blocked_req.settle_s = Some(0.0);
    let local_post_stop = match handle.submit_click(blocked_req) {
        Ok(SubmitOutcome::Action(action)) => {
            json!({"outcome": "action", "action": action_json(&action)})
        }
        Err(err) => json!({"outcome": "error", "error": client_error_json(&err)}),
    };

    Ok(json!({
        "ack": stop_ack_json(&ack),
        "is_stopped": handle.is_stopped(),
        "reconciliation_required": handle.reconciliation_required(),
        "local_post_stop": local_post_stop,
    }))
}

fn cmd_control_status(args: &mut impl Iterator<Item = OsString>) -> Result<Value, String> {
    let mut common = CommonCli::default();
    while let Some(arg) = args.next() {
        let flag = arg
            .to_str()
            .ok_or_else(|| "non-UTF-8 flag in control-status".to_owned())?;
        if !parse_common_flag(flag, args, &mut common)? {
            return Err(format!("unknown flag for control-status: {flag}"));
        }
    }

    let client = common.build_client()?;
    let status = client
        .control_status()
        .map_err(|err| format!("control_status failed: {err}"))?;

    Ok(json!({
        "requests": status.requests.iter().map(|r| json!({
            "seq": r.seq,
            "token": r.token,
            "owner": r.owner,
            "desktop": r.desktop,
            "resources": r.resources,
            "state": r.state,
            "reservation": r.reservation,
            "pid": r.pid,
            "inherited": r.inherited,
        })).collect::<Vec<_>>(),
        "reservations": status.reservations.iter().map(|r| json!({
            "token": r.token,
            "owner": r.owner,
            "desktop": r.desktop,
            "resources": r.resources,
            "state": r.state,
            "owner_pid": r.owner_pid,
            "creator_alive": r.creator_alive,
            "owner_alive": r.owner_alive,
        })).collect::<Vec<_>>(),
    }))
}

fn run() -> Result<Value, String> {
    let mut args = env::args_os().skip(1);
    let sub = args
        .next()
        .ok_or_else(|| "missing subcommand".to_owned())?
        .into_string()
        .map_err(|_| "non-UTF-8 subcommand".to_owned())?;

    match sub.as_str() {
        "capabilities" => cmd_capabilities(&mut args),
        "golden-take" => cmd_golden_take(&mut args),
        "export-and-verify" => cmd_export_and_verify(&mut args),
        "verify-proof" => cmd_verify_proof(&mut args),
        "submit-click" => cmd_submit_click(&mut args),
        "crash-and-reconcile" => cmd_crash_and_reconcile(&mut args),
        "stop-roundtrip" => cmd_stop_roundtrip(&mut args),
        "control-status" => cmd_control_status(&mut args),
        other => Err(format!("unknown subcommand: {other}")),
    }
}

fn main() -> ExitCode {
    match run() {
        Ok(value) => {
            println!("{value}");
            ExitCode::SUCCESS
        }
        Err(msg) => {
            eprintln!("r1_e2e_driver error: {msg}");
            ExitCode::FAILURE
        }
    }
}
