use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};
use std::thread;
use std::time::{Duration, Instant};

use footwork_client::{
    ClickRequest, ClickTarget, ClientConfig, ClientError, Effect, ExportTakeRequest,
    FootworkClient, OutputStream, Phase, PostSpawnCause, PreflightOutcome, SessionBinding,
    SessionStatusKind, StatusQuery, StopSettlement, SubmitOutcome, TakeBoundaryKind, WaitUntil,
};
use footwork_contracts::{
    ACTION_SCHEMA_V1, ActionResultCapability, Capabilities, STOP_SCHEMA_V1, StopCapability,
};
use serde_json::Value;

static NEXT_DIR_ID: AtomicU64 = AtomicU64::new(1);

struct TempDir {
    path: PathBuf,
}

impl TempDir {
    fn new(label: &str) -> Self {
        let id = NEXT_DIR_ID.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!(
            "footwork-client-test-{}-{}-{}",
            std::process::id(),
            id,
            label
        ));
        let _ = fs::remove_dir_all(&path);
        fs::create_dir_all(&path).expect("create temp test dir");
        Self { path }
    }

    fn path(&self) -> &Path {
        &self.path
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.path);
    }
}

fn write_mock_cli(dir: &Path, body: &str) -> (PathBuf, PathBuf) {
    let script = dir.join("mock_footwork.py");
    let log = dir.join("invocations.jsonl");
    fs::write(&script, body).expect("write mock CLI script");
    (script, log)
}

fn mock_config(script: &Path, log: &Path) -> ClientConfig {
    ClientConfig::new("python3")
        .with_base_args([script.as_os_str()])
        .with_env("MOCK_LOG", log.as_os_str())
        .with_timeout(Duration::from_secs(5))
}

fn read_invocations(log: &Path) -> Vec<Vec<String>> {
    let Ok(raw) = fs::read_to_string(log) else {
        return Vec::new();
    };
    raw.lines()
        .filter(|line| !line.trim().is_empty())
        .map(|line| {
            let val: Value = serde_json::from_str(line).expect("valid invocation json line");
            val.as_array()
                .expect("argv array")
                .iter()
                .map(|s| s.as_str().expect("argv string").to_owned())
                .collect()
        })
        .collect()
}

fn full_capabilities() -> Capabilities {
    Capabilities {
        action_result: Some(ActionResultCapability {
            schema: ACTION_SCHEMA_V1.to_owned(),
            prefix: vec!["--json".to_owned(), "--action-result".to_owned()],
            commands: vec!["do click".to_owned(), "status".to_owned()],
        }),
        stop: Some(StopCapability {
            schema: STOP_SCHEMA_V1.to_owned(),
            command: "stop".to_owned(),
            cooperative_pre_dispatch: true,
            cancellable_gestures: vec!["move".to_owned(), "drag".to_owned()],
        }),
    }
}

const FULL_MOCK_CLI: &str = r#"
import json
import os
import signal
import sys
import time
from pathlib import Path

argv = sys.argv[1:]
log_path = os.environ.get("MOCK_LOG")
if log_path:
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(argv) + "\n")

def emit(exit_code, data=None, error=None, output="", diagnostics=""):
    env = {
        "schema_version": "1",
        "exit_code": exit_code,
        "command_completed": exit_code == 0,
        "effect_verification": "not_asserted",
        "output": output,
        "diagnostics": diagnostics,
        "data": data,
        "error": error,
    }
    sys.stdout.write(json.dumps(env))
    sys.stdout.flush()
    sys.exit(exit_code)

mode = os.environ.get("MOCK_MODE", "full")
state_file = os.environ.get("MOCK_STATE")

def load_state():
    if state_file and Path(state_file).exists():
        return json.loads(Path(state_file).read_text(encoding="utf-8"))
    return {"dispatches": 0, "tokens": {}, "release_uncertain": False}

def save_state(st):
    if state_file:
        Path(state_file).write_text(json.dumps(st), encoding="utf-8")

args = list(argv)
assert args and args[0] == "--json", f"expected --json prefix, got {args!r}"
args = args[1:]
action_result = False
if args and args[0] == "--action-result":
    action_result = True
    args = args[1:]

cmd = args[0]
rest = args[1:]

if cmd == "schema":
    if mode == "legacy":
        emit(0, {"command": ["do"], "arguments": [], "subcommands": []})
    data = {
        "command": ["do"],
        "action_result": {
            "schema": "footwork.action/1",
            "prefix": ["--json", "--action-result"],
            "commands": ["do click", "status"],
        },
        "stop": {
            "schema": "footwork.stop/1",
            "command": "stop",
            "cooperative_pre_dispatch": True,
            "cancellable_gestures": ["move", "drag"],
        },
    }
    emit(0, data)

if cmd == "look":
    if mode == "rogue_error_secret":
        emit(
            4,
            None,
            error={
                "code": "SECRET_CODE_LEAK_999 with spaces",
                "message": "SECRET_MSG_LEAK_999",
                "hint": "SECRET_HINT_LEAK_999",
            },
        )
    if mode == "stderr_overflow":
        sys.stderr.buffer.write(b"E" * 100_000)
        sys.stderr.buffer.flush()
        emit(0, {})
    if mode == "concurrent_pipes":
        # Write > 64 KiB to stderr before writing stdout so sequential drain would deadlock.
        sys.stderr.buffer.write(b"D" * 131_072)
        sys.stderr.buffer.flush()
    emit(0, {
        "schema": "footwork.observation",
        "version": 1,
        "snapshot_id": "snap-100",
        "app": "Calculator",
        "title": "Calculator",
        "incomplete": False,
        "elements": [
            {"id": 7, "role": "button", "label": "7", "operations": ["click"]},
            {"id": 8, "role": "button", "label": "8", "operations": ["click"]},
        ],
        "page_text": {"chars": 1, "shown": "0", "truncated": False},
    })

if cmd == "preflight":
    plan_idx = rest.index("--plan")
    plan_name = Path(rest[plan_idx + 1]).name
    if plan_name == "ready.json":
        emit(0, {
            "schema": "shot_preflight/1",
            "route": "native",
            "dispatched": False,
            "authorized": False,
            "recheck_at_dispatch": True,
            "ready": True,
            "first_blocker": None,
            "steps": [{
                "step": 1,
                "action": "click",
                "permission": "background_only",
                "mutation_class": "reversible",
                "once_only_locked": False,
                "judgment_at_dispatch": False,
                "required": ["observe", "interact", "verify"],
                "observe": "available",
                "interact": "available",
                "verify": "available",
                "film": "unknown",
                "level": "verifiable",
                "reasons": {"film": "filming_disabled"},
            }],
        })
    if plan_name == "blocked.json":
        emit(4, {
            "schema": "shot_preflight/1",
            "route": "native",
            "dispatched": False,
            "authorized": False,
            "recheck_at_dispatch": True,
            "ready": False,
            "first_blocker": {
                "step": 1,
                "axis": "interact",
                "status": "blocked",
                "code": "stale_ref",
                "remediation": "Reobserve before dispatch.",
            },
            "steps": [{
                "step": 1,
                "action": "click",
                "permission": "unknown",
                "mutation_class": "unknown",
                "once_only_locked": False,
                "judgment_at_dispatch": True,
                "required": ["observe", "interact", "verify"],
                "observe": "blocked",
                "interact": "blocked",
                "verify": "blocked",
                "film": "blocked",
                "level": "none",
                "reasons": {"observe": "stale_ref", "interact": "stale_ref"},
            }],
        }, error={"code": "stale_ref", "message": "Shot preflight needs attention."})
    if plan_name == "invalid.json":
        emit(2, {
            "schema": "shot_preflight/1",
            "ready": False,
            "dispatched": False,
            "authorized": False,
            "steps": [],
            "first_blocker": {
                "code": "invalid_plan",
                "remediation": "Use a bounded shot/1 plan.",
            },
        }, error={"code": "invalid_plan", "message": "Shot preflight needs attention."})
    if plan_name == "forged.json":
        emit(0, {
            "schema": "shot_preflight/1",
            "route": "native",
            "dispatched": True,
            "authorized": False,
            "recheck_at_dispatch": True,
            "ready": True,
            "first_blocker": None,
            "steps": [],
        })

if cmd == "status":
    if mode == "legacy" and action_result:
        emit(2, None, error={"code": "arguments_invalid", "message": "unrecognized --action-result"})
    st = load_state()
    if mode == "durable":
        ops = []
        for tok, op_id in st.get("tokens", {}).items():
            ops.append({
                "operation_id": op_id,
                "client_token": tok,
                "state": "final",
                "disposition": "sent",
                "phase": "complete",
                "reservation": "spent",
                "projection": {
                    "op": "click",
                    "dispatched": True,
                    "driver_effect": "confirmed",
                    "operation_id": op_id,
                },
                "error": None,
            })
        emit(0, {
            "authority": "/tmp/mock-authority.sqlite",
            "session_id": "sess-dur-1",
            "native_scope": {"app": "Calculator"},
            "operations": ops,
            "domain_unresolved": [],
        })
    pending = None
    action = None
    if st.get("release_uncertain"):
        pending = {
            "op": "click",
            "dispatched": True,
            "code": "release_uncertain",
            "release_status": "uncertain",
            "release_uncertain": True,
        }
        if action_result:
            action = {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "pending",
                "dispatched": True,
                "code": "release_uncertain",
                "session_ref": "sess-ord-1",
            }
    data = {
        "session": rest[rest.index("--session") + 1],
        "session_id": "sess-ord-1" if mode != "wrong_session_ref" else "sess-other",
        "status": "open",
        "mode": "native",
        "app": "Calculator",
        "pid": 1234,
        "window_id": 55,
        "posture": "background_only",
        "step": 1,
        "task": "Compute 7",
        "requirements": [],
        "snapshot_id": "snap-100",
        "coordination_token": None,
        "filmed": None,
        "memory": [],
        "pending": pending,
    }
    if action is not None:
        data["action"] = action
    emit(0, data)

if cmd == "control":
    sub = rest[0]
    if sub == "status":
        emit(0, {
            "requests": [{
                "seq": 1,
                "token": "orphan-tok-1",
                "owner": "/tmp/sess-1",
                "desktop": "console",
                "resources": ["desktop", "app/calculator"],
                "state": "orphaned",
                "reservation": "",
                "pid": 99999,
                "inherited": False,
            }],
            "reservations": [],
        })
    if sub == "recover":
        assert "--input-cleaned" in rest, "recover requires --input-cleaned"
        st = load_state()
        st["release_uncertain"] = False
        save_state(st)
        emit(0, None, output="orphaned transaction released")

if cmd == "do":
    assert action_result, "do click must pass --action-result"
    if mode == "crash_sigkill":
        os.kill(os.getpid(), signal.SIGKILL)
    if mode == "truncated_secret":
        sys.stdout.write('{"schema_version":"1","exit_code":0,"data":{"secret":"TOP_SECRET_MARKER_XYZ"')
        sys.stdout.flush()
        sys.exit(0)
    if mode == "missing_action":
        emit(0, {}, output="Receipt: confirmed SECRET_OUT")
    if mode == "timeout":
        pid_file = os.environ.get("MOCK_PID_FILE")
        if pid_file:
            Path(pid_file).write_text(str(os.getpid()), encoding="utf-8")
        time.sleep(30)
        emit(0, {})
    if mode == "stdout_overflow":
        sys.stdout.buffer.write(b'{"pad":"' + (b"A" * 200_000) + b'"}')
        sys.stdout.buffer.flush()
        sys.exit(0)
    if mode == "cooperative_stop_click":
        started = os.environ.get("MOCK_STARTED_FILE")
        stop_latch = Path(rest[rest.index("--session") + 1]) / "mock-stop-latch"
        if started:
            Path(started).write_text("started", encoding="utf-8")
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if stop_latch.exists():
                emit(7, {
                    "action": {
                        "schema": "footwork.action/1",
                        "op": "click",
                        "phase": "refused",
                        "dispatched": False,
                        "effect": "refused",
                        "code": "stop_requested",
                        "session_ref": "sess-ord-1",
                    }
                }, error={"code": "stop_requested", "message": "stopped before dispatch"})
            time.sleep(0.01)
        emit(0, {
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "dispatched": True,
                "effect": "confirmed",
                "session_ref": "sess-ord-1",
            }
        })
    if mode == "slow_click":
        started = os.environ.get("MOCK_STARTED_FILE")
        if started:
            Path(started).write_text("started", encoding="utf-8")
        time.sleep(0.35)
        emit(0, {
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "dispatched": True,
                "effect": "confirmed",
                "snapshot_id": "snap-100",
                "readback_snapshot_id": "snap-101",
            }
        })
    if mode == "refused_stale":
        emit(4, {
            "effect": "refused",
            "dispatched": False,
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "refused",
                "dispatched": False,
                "effect": "refused",
                "code": "stale_ref",
            },
        }, error={"code": "stale_ref", "message": "stale snapshot"})
    if mode == "pending_lost":
        emit(6, {
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "pending",
                "dispatched": True,
                "snapshot_id": "snap-100",
            }
        }, error={"code": "post_action_observation_unavailable", "message": "readback unavailable"})
    if mode == "release_uncertain":
        st = load_state()
        st["release_uncertain"] = True
        save_state(st)
        emit(7, {
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "pending",
                "dispatched": True,
                "code": "release_uncertain",
                "session_ref": "sess-ord-1",
            }
        }, error={"code": "release_uncertain", "message": "button release uncertain"})
    if mode == "durable":
        st = load_state()
        tok = rest[rest.index("--token") + 1] if "--token" in rest else None
        if tok and tok in st["tokens"]:
            op_id = st["tokens"][tok]
            emit(0, {
                "operation_id": op_id,
                "replay": True,
                "action": {
                    "schema": "footwork.action/1",
                    "op": "click",
                    "phase": "replayed",
                    "dispatched": True,
                    "operation_id": op_id,
                    "session_ref": "sess-dur-1",
                },
            })
        st["dispatches"] += 1
        op_id = f"op_dur_{st['dispatches']}"
        if tok:
            st["tokens"][tok] = op_id
        save_state(st)
        emit(0, {
            "operation_id": op_id,
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "dispatched": True,
                "effect": "confirmed",
                "operation_id": op_id,
                "session_ref": "sess-dur-1",
                "snapshot_id": "snap-100",
                "readback_snapshot_id": "snap-101",
            },
        })
    emit(0, {
        "action": {
            "schema": "footwork.action/1",
            "op": "click",
            "phase": "resolved",
            "dispatched": True,
            "effect": "confirmed",
            "session_ref": "sess-ord-1",
            "snapshot_id": "snap-100",
            "readback_snapshot_id": "snap-101",
        }
    })

if cmd == "stop":
    op_id = rest[rest.index("--operation") + 1] if "--operation" in rest else None
    sess_dir = Path(rest[rest.index("--session") + 1])
    if sess_dir.is_dir():
        (sess_dir / "mock-stop-latch").write_text("stopped", encoding="utf-8")
    emit(0, {
        "schema": "footwork.stop/1",
        "acknowledged": True,
        "stop_id": "stop-uuid-1",
        "session_ref": "sess-ord-1",
        "operation_id": op_id,
        "revoked_tokens": ["res-tok-1"],
        "settlement": "pending",
    })

if cmd == "take":
    boundary = rest[0]
    if boundary in ("begin", "end"):
        emit(0, {
            "take": "11111111-1111-4111-8111-111111111111",
            "boundary": boundary,
            "clock": "CLOCK_UPTIME_RAW",
            "ledger": "take-events.jsonl",
        })
    if boundary == "export":
        out_dir = rest[rest.index("--output") + 1]
        digest = "0" * 64
        emit(0, {
            "output": out_dir,
            "files": [
                "session.jsonl",
                "pointer-gestures.jsonl",
                "take-events.jsonl",
                "take-binding.json",
            ],
            "binding": {
                "schema": "footwork.binding/1",
                "take": "11111111-1111-4111-8111-111111111111",
                "clock": "CLOCK_UPTIME_RAW",
                "window_id": 42,
                "window": [0.0, 0.0, 800.0, 600.0],
                "content": [0.0, 28.0, 800.0, 572.0],
                "media_sha256": digest,
                "capture_sha256": digest,
                "frames_sha256": digest,
                "session_sha256": digest,
                "gestures_sha256": digest,
                "events_sha256": digest,
            },
        })

emit(2, None, error={"code": "unknown_command", "message": "unhandled mock command"})
"#;

#[test]
fn older_cli_missing_capabilities_refuses_click_and_stop_before_spawn() {
    let tmp = TempDir::new("legacy");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);
    let client = FootworkClient::new(mock_config(&script, &log).with_env("MOCK_MODE", "legacy"))
        .expect("client");

    let caps = client.capabilities().expect("legacy capabilities");
    assert!(!caps.supports_action_result_click());
    assert!(!caps.supports_action_result_status());
    assert!(!caps.supports_cooperative_stop());

    let session = client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("no-session-json")),
            caps,
        )
        .expect("attach");

    // Read-only commands work cleanly without `--action-result`.
    let obs = session.observe().expect("observe");
    assert_eq!(obs.snapshot_id(), Some("snap-100"));
    let status = session.status(&StatusQuery::default()).expect("status");
    assert!(!status.is_durable());
    assert!(status.action().is_none());

    let before_count = read_invocations(&log).len();

    // Unsupported mutation and stop refuse BEFORE spawning!
    let click_err = session
        .submit_click(ClickRequest::new(
            "req-1",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
        .expect_err("older CLI must refuse click before spawn");
    assert!(matches!(
        click_err,
        ClientError::UnsupportedCapability { .. }
    ));
    assert!(!click_err.may_have_dispatched());

    let stop_err = session
        .request_stop(None)
        .expect_err("older CLI must refuse stop before spawn");
    assert!(matches!(
        stop_err,
        ClientError::UnsupportedCapability { .. }
    ));
    assert!(!stop_err.may_have_dispatched());

    let after_count = read_invocations(&log).len();
    assert_eq!(
        before_count, after_count,
        "unsupported click and stop must spawn zero subprocesses"
    );
    assert!(!session.reconciliation_required());
    assert!(!session.is_stopped());
}

#[test]
fn read_only_slice_observe_preflight_status_and_control() {
    let tmp = TempDir::new("readonly");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);
    let client = FootworkClient::new(mock_config(&script, &log)).expect("client");

    let binding = SessionBinding::ordinary(tmp.path().join("opaque-session-dir"))
        .with_expected_session_ref("sess-ord-1");
    let session = client.attach(binding).expect("attach");
    assert!(session.capabilities().supports_action_result_click());
    assert!(session.capabilities().supports_cooperative_stop());

    // Observe succeeds even though session_dir does not exist on disk (proves no session.json read).
    let obs = session.observe().expect("observe");
    assert_eq!(obs.app, "Calculator");
    assert_eq!(obs.elements.len(), 2);

    // Preflight ready (exit 0), blocked (exit 4), invalid plan (exit 2), and forged dispatched=true rejection.
    let ready = session
        .preflight(&tmp.path().join("ready.json"))
        .expect("ready preflight");
    assert!(matches!(ready, PreflightOutcome::Ready(_)));
    assert!(ready.is_ready());

    let blocked = session
        .preflight(&tmp.path().join("blocked.json"))
        .expect("blocked preflight on exit 4 must return Ok(Blocked)");
    assert!(matches!(blocked, PreflightOutcome::Blocked(_)));
    assert_eq!(
        blocked.first_blocker().map(|b| b.code.as_str()),
        Some("stale_ref")
    );

    let invalid = session
        .preflight(&tmp.path().join("invalid.json"))
        .expect("invalid plan on exit 2 must return Ok(Blocked)");
    assert!(matches!(invalid, PreflightOutcome::Blocked(_)));
    assert_eq!(
        invalid.first_blocker().map(|b| b.code.as_str()),
        Some("invalid_plan")
    );

    let forged_err = session
        .preflight(&tmp.path().join("forged.json"))
        .expect_err("dispatched=true preflight must be rejected");
    assert!(matches!(forged_err, ClientError::Protocol { .. }));
    assert!(!forged_err.may_have_dispatched());

    // Status matches expected_session_ref.
    let status = session.status(&StatusQuery::default()).expect("status");
    assert_eq!(status.session_ref(), Some("sess-ord-1"));

    // Control status decodes orphaned request.
    let ctrl = session.control_status().expect("control status");
    assert_eq!(ctrl.orphaned_requests().count(), 1);

    // Wrong session_ref triggers SessionRefMismatch.
    let mismatch_client =
        FootworkClient::new(mock_config(&script, &log).with_env("MOCK_MODE", "wrong_session_ref"))
            .expect("mismatch client");
    let mismatch_session = mismatch_client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("opaque-session-dir"))
                .with_expected_session_ref("sess-ord-1"),
            full_capabilities(),
        )
        .expect("attach");
    let err = mismatch_session
        .status(&StatusQuery::default())
        .expect_err("session_ref mismatch must fail");
    assert_eq!(
        err,
        ClientError::SessionRefMismatch {
            may_have_dispatched: false
        }
    );
}

#[test]
fn guarded_click_resolved_refusal_pending_and_request_id_conflict() {
    let tmp = TempDir::new("mutation");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);
    let client = FootworkClient::new(mock_config(&script, &log)).expect("client");
    let session = client
        .attach(
            SessionBinding::ordinary(tmp.path().join("sess"))
                .with_expected_session_ref("sess-ord-1"),
        )
        .expect("attach");

    // Resolved click with all optional fields and numeric label disambiguation.
    let mut req = ClickRequest::new("req-ok", "snap-100", ClickTarget::Label("7".to_owned()));
    req.no_judge = true;
    req.settle_s = Some(0.25);
    req.authorize = vec!["Save".to_owned()];
    req.until = Some(
        WaitUntil::new("Done")
            .with_condition("unique")
            .with_timeout_s(2.0)
            .with_hold_ms(100),
    );
    let outcome = session.submit_click(req).expect("resolved click");
    let SubmitOutcome::Action(action) = outcome;
    assert_eq!(action.phase(), Phase::Resolved);
    assert_eq!(action.dispatched(), Some(true));
    assert_eq!(action.effect(), Some(&Effect::Confirmed));
    assert!(!session.reconciliation_required());

    let invs = read_invocations(&log);
    let last_argv = invs.last().expect("recorded argv");
    assert_eq!(last_argv[0], "--json");
    assert_eq!(last_argv[1], "--action-result");
    assert_eq!(last_argv[2], "do");
    assert!(
        last_argv
            .windows(3)
            .any(|w| w == ["--", "click", "label:7"])
    );

    // Reusing `req-ok` with a different payload fails BEFORE spawning.
    let before = read_invocations(&log).len();
    let conflict = session
        .submit_click(ClickRequest::new(
            "req-ok",
            "snap-101",
            ClickTarget::ElementId(8),
        ))
        .expect_err("reused request_id with changed payload must conflict");
    assert_eq!(conflict, ClientError::RequestIdConflict);
    assert!(!conflict.may_have_dispatched());
    assert_eq!(read_invocations(&log).len(), before);

    // Structured refusal on nonzero exit 4 returns Ok(SubmitOutcome::Action) and does NOT latch.
    let refused_client =
        FootworkClient::new(mock_config(&script, &log).with_env("MOCK_MODE", "refused_stale"))
            .expect("client");
    let refused_session = refused_client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess")),
            full_capabilities(),
        )
        .expect("attach");
    let SubmitOutcome::Action(refused) = refused_session
        .submit_click(ClickRequest::new(
            "req-refuse",
            "snap-old",
            ClickTarget::ElementId(7),
        ))
        .expect("structured refusal on exit 4 must return Ok");
    assert_eq!(refused.phase(), Phase::Refused);
    assert_eq!(refused.dispatched(), Some(false));
    assert!(!refused.may_have_dispatched());
    assert_eq!(refused.code(), Some("stale_ref"));
    assert!(!refused_session.reconciliation_required());

    // Structured pending on nonzero exit 6 returns Ok(SubmitOutcome::Action) and latches reconciliation.
    let pending_client =
        FootworkClient::new(mock_config(&script, &log).with_env("MOCK_MODE", "pending_lost"))
            .expect("client");
    let pending_session = pending_client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess")),
            full_capabilities(),
        )
        .expect("attach");
    let SubmitOutcome::Action(pending) = pending_session
        .submit_click(ClickRequest::new(
            "req-pending",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
        .expect("structured pending on exit 6 must return Ok");
    assert_eq!(pending.phase(), Phase::Pending);
    assert!(pending.may_have_dispatched());
    assert!(pending_session.reconciliation_required());
}

#[test]
fn single_in_flight_guard_blocks_concurrent_click_without_spawning() {
    let tmp = TempDir::new("inflight");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);
    let started_file = tmp.path().join("started.marker");
    let client = FootworkClient::new(
        mock_config(&script, &log)
            .with_env("MOCK_MODE", "slow_click")
            .with_env("MOCK_STARTED_FILE", started_file.as_os_str()),
    )
    .expect("client");
    let session = Arc::new(
        client
            .attach_with_capabilities(
                SessionBinding::ordinary(tmp.path().join("sess")),
                full_capabilities(),
            )
            .expect("attach"),
    );

    let handle_clone = Arc::clone(&session);
    let t1 = thread::spawn(move || {
        handle_clone.submit_click(ClickRequest::new(
            "req-1",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
    });

    // Wait until the first child process has actually started running.
    let wait_deadline = Instant::now() + Duration::from_secs(3);
    while !started_file.exists() && Instant::now() < wait_deadline {
        thread::sleep(Duration::from_millis(10));
    }
    assert!(
        started_file.exists(),
        "first mock click did not start in time"
    );

    let err = session
        .submit_click(ClickRequest::new(
            "req-2",
            "snap-100",
            ClickTarget::ElementId(8),
        ))
        .expect_err("concurrent mutation must be rejected before spawn");
    assert_eq!(err, ClientError::MutationInFlight);
    assert!(!err.may_have_dispatched());

    let first = t1.join().expect("thread join").expect("first click ok");
    assert_eq!(first.phase(), Phase::Resolved);

    let do_count = read_invocations(&log)
        .iter()
        .filter(|argv| argv.iter().any(|a| a == "do"))
        .count();
    assert_eq!(do_count, 1, "only the first click may spawn `do`");
}

#[test]
fn durable_slice_rejects_token_on_ordinary_and_supports_replay_and_status_reconcile() {
    let tmp = TempDir::new("durable");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);
    let state_file = tmp.path().join("durable_state.json");

    // Non-durable session rejects durable_token, --operation, and --reconcile BEFORE spawn.
    let ordinary_client = FootworkClient::new(mock_config(&script, &log)).expect("client");
    let ordinary = ordinary_client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("ord")),
            full_capabilities(),
        )
        .expect("attach");
    let mut bad_req = ClickRequest::new("req-bad", "snap-100", ClickTarget::ElementId(7));
    bad_req.durable_token = Some("tok-1".to_owned());
    assert!(matches!(
        ordinary.submit_click(bad_req),
        Err(ClientError::InvalidRequest(_))
    ));
    assert!(matches!(
        ordinary.status(&StatusQuery::for_operation("op-1")),
        Err(ClientError::InvalidRequest(_))
    ));
    assert!(matches!(
        ordinary.status(&StatusQuery::default().with_reconcile(true)),
        Err(ClientError::InvalidRequest(_))
    ));
    assert_eq!(
        read_invocations(&log).len(),
        0,
        "durable-only options on ordinary sessions must fail before spawn"
    );

    // Durable session passes --token, handles replay preserving operation_id, and reconciles via status.
    let durable_client = FootworkClient::new(
        mock_config(&script, &log)
            .with_env("MOCK_MODE", "durable")
            .with_env("MOCK_STATE", state_file.as_os_str()),
    )
    .expect("client");
    let durable = durable_client
        .attach_with_capabilities(
            SessionBinding::durable(tmp.path().join("dur")).with_expected_session_ref("sess-dur-1"),
            full_capabilities(),
        )
        .expect("attach");

    let mut req = ClickRequest::new("req-dur-1", "snap-100", ClickTarget::ElementId(7));
    req.durable_token = Some("tok-durable-1".to_owned());
    let first = durable
        .submit_click(req.clone())
        .expect("first durable click");
    assert_eq!(first.phase(), Phase::Resolved);
    assert_eq!(first.operation_id(), Some("op_dur_1"));

    let replayed = durable.submit_click(req).expect("replayed durable click");
    assert_eq!(replayed.phase(), Phase::Replayed);
    assert_eq!(replayed.operation_id(), Some("op_dur_1"));

    // Confirm backend only dispatched once!
    let state_json: Value =
        serde_json::from_str(&fs::read_to_string(&state_file).expect("state file")).expect("json");
    assert_eq!(state_json["dispatches"].as_u64(), Some(1));

    // Durable status --operation --reconcile calls `status`, never `do`.
    let before_invs = read_invocations(&log).len();
    let status = durable
        .reconcile(&StatusQuery::for_operation("op_dur_1").with_reconcile(true))
        .expect("durable reconcile status");
    assert!(status.is_durable());
    match &status.kind {
        SessionStatusKind::Durable(d) => {
            assert_eq!(d.operations.len(), 1);
            assert_eq!(d.operations[0].operation_id, "op_dur_1");
            assert!(d.domain_unresolved.is_empty());
        }
        SessionStatusKind::Ordinary(_) => panic!("expected durable status"),
    }
    let invs = read_invocations(&log);
    assert_eq!(invs.len(), before_invs + 1);
    let last = invs.last().expect("last argv");
    assert!(last.iter().any(|a| a == "status"));
    assert!(last.iter().any(|a| a == "--reconcile"));
    assert!(last.windows(2).any(|w| w == ["--operation", "op_dur_1"]));
    assert!(!last.iter().any(|a| a == "do"));
}

#[test]
fn fault_boundary_1_pre_launch_failure_keeps_may_have_dispatched_false_and_no_latch() {
    let tmp = TempDir::new("prelaunch");
    let missing_exe = tmp.path().join("definitely-missing-footwork-binary");
    let client = FootworkClient::new(ClientConfig::new(&missing_exe)).expect("client");
    let session = client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess")),
            full_capabilities(),
        )
        .expect("attach");

    let err = session
        .submit_click(ClickRequest::new(
            "req-1",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
        .expect_err("missing binary must fail pre-launch");
    assert!(matches!(
        err,
        ClientError::PreLaunch {
            command: "do click",
            ..
        }
    ));
    assert!(!err.may_have_dispatched());
    assert!(!session.reconciliation_required());

    // Display error does not leak file paths.
    let display = format!("{err}");
    assert!(!display.contains("definitely-missing-footwork-binary"));
}

#[test]
fn fault_boundary_2_post_spawn_crash_latches_and_requires_explicit_reconcile() {
    let tmp = TempDir::new("crash");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);
    let client =
        FootworkClient::new(mock_config(&script, &log).with_env("MOCK_MODE", "crash_sigkill"))
            .expect("client");
    let session = client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess")),
            full_capabilities(),
        )
        .expect("attach");

    let err = session
        .submit_click(ClickRequest::new(
            "req-crash",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
        .expect_err("SIGKILL crash must fail post-spawn");
    assert!(matches!(
        err,
        ClientError::PostSpawn {
            cause: PostSpawnCause::SignalTerminated,
            may_have_dispatched: true,
            ..
        }
    ));
    assert!(err.may_have_dispatched());
    assert!(session.reconciliation_required());

    // Resubmission is blocked BEFORE spawning.
    let after_crash_count = read_invocations(&log).len();
    let blocked = session
        .submit_click(ClickRequest::new(
            "req-retry",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
        .expect_err("latched handle must block click");
    assert_eq!(blocked, ClientError::ReconciliationRequired);
    assert_eq!(read_invocations(&log).len(), after_crash_count);

    // Clearing before calling reconcile() is refused.
    assert_eq!(
        session.clear_reconciliation_after_inspection(),
        Err(ClientError::ReconciliationNotInspected)
    );
    assert!(session.reconciliation_required());

    // Inspect status via reconcile() (keeps latch until explicit clear).
    let status = session
        .reconcile(&StatusQuery::default())
        .expect("reconcile status");
    assert!(!status.is_durable());
    assert!(session.reconciliation_required());

    session
        .clear_reconciliation_after_inspection()
        .expect("explicit clear after inspection");
    assert!(!session.reconciliation_required());
}

#[test]
fn fault_boundary_3_truncated_reply_and_missing_action_latch_with_zero_secret_leakage() {
    let tmp = TempDir::new("truncated");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);

    // Truncated JSON reply containing secret text.
    let trunc_client =
        FootworkClient::new(mock_config(&script, &log).with_env("MOCK_MODE", "truncated_secret"))
            .expect("client");
    let trunc_session = trunc_client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess")),
            full_capabilities(),
        )
        .expect("attach");
    let err = trunc_session
        .submit_click(ClickRequest::new(
            "req-trunc",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
        .expect_err("truncated reply must fail");
    assert!(matches!(
        err,
        ClientError::PostSpawn {
            cause: PostSpawnCause::InvalidReply { .. },
            may_have_dispatched: true,
            ..
        }
    ));
    assert!(trunc_session.reconciliation_required());
    assert!(!format!("{err}").contains("TOP_SECRET_MARKER_XYZ"));
    assert!(!format!("{err:?}").contains("TOP_SECRET_MARKER_XYZ"));

    // Valid exit-0 envelope missing `data.action` must NOT scrape `output` and must latch.
    let missing_client =
        FootworkClient::new(mock_config(&script, &log).with_env("MOCK_MODE", "missing_action"))
            .expect("client");
    let missing_session = missing_client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess")),
            full_capabilities(),
        )
        .expect("attach");
    let err = missing_session
        .submit_click(ClickRequest::new(
            "req-missing",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
        .expect_err("missing data.action must fail");
    assert!(matches!(
        err,
        ClientError::PostSpawn {
            cause: PostSpawnCause::MissingActionResult,
            exit_code: Some(0),
            may_have_dispatched: true,
            ..
        }
    ));
    assert!(missing_session.reconciliation_required());
    assert!(!format!("{err}").contains("SECRET_OUT"));
    assert!(!format!("{err:?}").contains("SECRET_OUT"));
}

#[test]
fn fault_boundary_4_timeout_kills_child_and_latches_reconciliation() {
    let tmp = TempDir::new("timeout");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);
    let pid_file = tmp.path().join("child.pid");
    let client = FootworkClient::new(
        mock_config(&script, &log)
            .with_env("MOCK_MODE", "timeout")
            .with_env("MOCK_PID_FILE", pid_file.as_os_str())
            .with_timeout(Duration::from_millis(250)),
    )
    .expect("client");
    let session = client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess")),
            full_capabilities(),
        )
        .expect("attach");

    let start = Instant::now();
    let err = session
        .submit_click(ClickRequest::new(
            "req-timeout",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
        .expect_err("timeout must abort");
    assert!(
        start.elapsed() < Duration::from_secs(3),
        "runner must kill child promptly on timeout"
    );
    assert!(matches!(
        err,
        ClientError::PostSpawn {
            cause: PostSpawnCause::Timeout,
            may_have_dispatched: true,
            ..
        }
    ));
    assert!(session.reconciliation_required());

    // Confirm the timed-out child was killed and reaped (no lingering process).
    if let Ok(pid_raw) = fs::read_to_string(&pid_file) {
        let pid = pid_raw.trim();
        let alive = std::process::Command::new("kill")
            .args(["-0", pid])
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .status()
            .expect("kill -0 probe")
            .success();
        assert!(
            !alive,
            "timed-out child pid {pid} should be dead and reaped"
        );
    }
}

#[test]
fn fault_boundary_5_output_caps_and_concurrent_pipe_drain() {
    let tmp = TempDir::new("overflow");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);

    // Stdout overflow kills child and latches reconciliation on mutation.
    let stdout_client = FootworkClient::new(
        mock_config(&script, &log)
            .with_env("MOCK_MODE", "stdout_overflow")
            .with_max_stdout_bytes(4096),
    )
    .expect("client");
    let stdout_session = stdout_client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess")),
            full_capabilities(),
        )
        .expect("attach");
    let err = stdout_session
        .submit_click(ClickRequest::new(
            "req-ovf",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
        .expect_err("stdout overflow must fail");
    assert!(matches!(
        err,
        ClientError::PostSpawn {
            cause: PostSpawnCause::OutputLimitExceeded {
                stream: OutputStream::Stdout,
                limit_bytes: 4096
            },
            may_have_dispatched: true,
            ..
        }
    ));
    assert!(stdout_session.reconciliation_required());

    // Stderr overflow enforces stderr cap cleanly.
    let stderr_client = FootworkClient::new(
        mock_config(&script, &log)
            .with_env("MOCK_MODE", "stderr_overflow")
            .with_max_stderr_bytes(2048),
    )
    .expect("client");
    let stderr_session = stderr_client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess")),
            full_capabilities(),
        )
        .expect("attach");
    let err = stderr_session
        .observe()
        .expect_err("stderr overflow must fail");
    assert!(matches!(
        err,
        ClientError::PostSpawn {
            cause: PostSpawnCause::OutputLimitExceeded {
                stream: OutputStream::Stderr,
                limit_bytes: 2048
            },
            may_have_dispatched: false,
            ..
        }
    ));

    // Concurrent stdout + large stderr (> 64 KiB pipe buffer) completes without deadlocking.
    let pipe_client = FootworkClient::new(
        mock_config(&script, &log)
            .with_env("MOCK_MODE", "concurrent_pipes")
            .with_max_stderr_bytes(256 * 1024),
    )
    .expect("client");
    let pipe_session = pipe_client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess")),
            full_capabilities(),
        )
        .expect("attach");
    let obs = pipe_session
        .observe()
        .expect("concurrent stdout/stderr drain must not deadlock");
    assert_eq!(obs.snapshot_id(), Some("snap-100"));
}

#[test]
fn recovery_slice_blocks_clear_while_release_uncertain_and_guards_control_recover() {
    let tmp = TempDir::new("recovery");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);
    let state_file = tmp.path().join("rec_state.json");
    let client = FootworkClient::new(
        mock_config(&script, &log)
            .with_env("MOCK_MODE", "release_uncertain")
            .with_env("MOCK_STATE", state_file.as_os_str()),
    )
    .expect("client");
    let session = client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess"))
                .with_expected_session_ref("sess-ord-1"),
            full_capabilities(),
        )
        .expect("attach");

    // Interrupted action reports release_uncertain -> pending outcome + latch.
    let outcome = session
        .submit_click(ClickRequest::new(
            "req-unc",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
        .expect("pending outcome");
    assert_eq!(outcome.phase(), Phase::Pending);
    assert_eq!(outcome.action().code(), Some("release_uncertain"));
    assert!(session.reconciliation_required());

    // Reconcile sees release_uncertain -> clear_reconciliation_after_inspection refuses!
    let st = session
        .reconcile(&StatusQuery::default())
        .expect("reconcile");
    assert!(st.release_uncertain());
    assert_eq!(
        session.clear_reconciliation_after_inspection(),
        Err(ClientError::ReleaseUncertain)
    );
    assert!(session.reconciliation_required());

    // control_recover refuses BEFORE spawn if input_cleaned == false.
    let before = read_invocations(&log).len();
    assert!(matches!(
        session.control_recover("orphan-tok-1", false),
        Err(ClientError::InvalidRequest(_))
    ));
    assert_eq!(read_invocations(&log).len(), before);

    // control_recover with input_cleaned == true succeeds and clears mock uncertain state.
    session
        .control_recover("orphan-tok-1", true)
        .expect("control recover");
    let st2 = session
        .reconcile(&StatusQuery::default())
        .expect("reconcile");
    assert!(!st2.release_uncertain());
    session
        .clear_reconciliation_after_inspection()
        .expect("clear after recovery");
    assert!(!session.reconciliation_required());
}

#[test]
fn stop_and_take_slice_and_drop_noop_and_no_shell_interpolation() {
    let tmp = TempDir::new("stoptake");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);
    let client = FootworkClient::new(mock_config(&script, &log)).expect("client");

    // Take lifecycle: begin -> end -> export.
    let take_session = client
        .attach(
            SessionBinding::ordinary(tmp.path().join("sess"))
                .with_expected_session_ref("sess-ord-1"),
        )
        .expect("attach");

    let began = take_session.begin_take().expect("begin_take");
    assert_eq!(began.boundary, TakeBoundaryKind::Begin);

    // Shell metacharacters in click label are passed verbatim without shell interpolation.
    let tricky_label = "$(touch /tmp/should-never-exist); echo 'hi' | cat";
    let res = take_session
        .submit_click(ClickRequest::new(
            "req-shell",
            "snap-100",
            ClickTarget::Label(tricky_label.to_owned()),
        ))
        .expect("verbatim label click");
    assert_eq!(res.phase(), Phase::Resolved);
    let invs = read_invocations(&log);
    assert!(
        invs.last()
            .expect("last argv")
            .iter()
            .any(|arg| arg == tricky_label),
        "metacharacter label must arrive verbatim in argv"
    );

    let ended = take_session.end_take().expect("end_take");
    assert_eq!(ended.boundary, TakeBoundaryKind::End);

    let export_out = take_session
        .export_closed_take(&ExportTakeRequest {
            media: tmp.path().join("video.mov"),
            frames: tmp.path().join("frames.json"),
            capture: tmp.path().join("capture.json"),
            output: tmp.path().join("exported-take"),
        })
        .expect("export_closed_take");
    assert_eq!(export_out.files.len(), 4);
    assert_eq!(export_out.binding.window_id, 42);

    // Cooperative stop marks handle stopped, blocks new clicks & begin_take, keeps status/reconcile working.
    let ack = take_session
        .request_stop(Some("op-42"))
        .expect("request_stop");
    assert!(ack.acknowledged);
    assert_eq!(ack.settlement, StopSettlement::Pending);
    assert_eq!(ack.operation_id.as_deref(), Some("op-42"));
    assert!(take_session.is_stopped());
    assert!(take_session.reconciliation_required());

    let before_blocked = read_invocations(&log).len();
    assert_eq!(
        take_session.submit_click(ClickRequest::new(
            "req-after-stop",
            "snap-100",
            ClickTarget::ElementId(7),
        )),
        Err(ClientError::SessionStopped)
    );
    assert_eq!(take_session.begin_take(), Err(ClientError::SessionStopped));
    assert_eq!(
        read_invocations(&log).len(),
        before_blocked,
        "stopped handle must refuse clicks and begin_take before spawn"
    );

    // Status and reconcile remain usable after stop.
    let status = take_session
        .reconcile(&StatusQuery::default())
        .expect("status after stop");
    assert_eq!(status.session_ref(), Some("sess-ord-1"));

    // Dropping SessionHandle spawns ZERO commands (never claims stop or reservation yield).
    let before_drop = read_invocations(&log).len();
    drop(take_session);
    assert_eq!(
        read_invocations(&log).len(),
        before_drop,
        "Drop must never spawn CLI commands or claim stop/yield"
    );
}

#[test]
fn concurrent_cooperative_stop_interrupts_in_flight_click_before_dispatch() {
    let tmp = TempDir::new("coop_stop");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);
    let sess_dir = tmp.path().join("sess");
    fs::create_dir_all(&sess_dir).expect("create sess dir");
    let started_file = tmp.path().join("coop_started.marker");
    let client = FootworkClient::new(
        mock_config(&script, &log)
            .with_env("MOCK_MODE", "cooperative_stop_click")
            .with_env("MOCK_STARTED_FILE", started_file.as_os_str()),
    )
    .expect("client");
    let session = Arc::new(
        client
            .attach_with_capabilities(
                SessionBinding::ordinary(&sess_dir).with_expected_session_ref("sess-ord-1"),
                full_capabilities(),
            )
            .expect("attach"),
    );

    let click_handle = Arc::clone(&session);
    let t1 = thread::spawn(move || {
        click_handle.submit_click(ClickRequest::new(
            "req-coop",
            "snap-100",
            ClickTarget::ElementId(7),
        ))
    });

    let wait_deadline = Instant::now() + Duration::from_secs(3);
    while !started_file.exists() && Instant::now() < wait_deadline {
        thread::sleep(Duration::from_millis(10));
    }
    assert!(started_file.exists(), "mock click did not start in time");

    let ack = session.request_stop(None).expect("concurrent stop ack");
    assert!(ack.acknowledged);
    assert_eq!(ack.settlement, StopSettlement::Pending);
    assert!(session.is_stopped());

    let SubmitOutcome::Action(action) = t1.join().expect("join click").expect("structured refusal");
    assert_eq!(action.phase(), Phase::Refused);
    assert_eq!(action.dispatched(), Some(false));
    assert!(!action.may_have_dispatched());
    assert_eq!(action.code(), Some("stop_requested"));
}

#[test]
fn config_validation_and_cli_failure_secret_redaction() {
    assert!(matches!(
        FootworkClient::new(ClientConfig::new("")),
        Err(ClientError::InvalidConfig(_))
    ));
    assert!(matches!(
        FootworkClient::new(ClientConfig::new("footwork").with_timeout(Duration::ZERO)),
        Err(ClientError::InvalidConfig(_))
    ));
    assert!(matches!(
        FootworkClient::new(ClientConfig::new("footwork").with_max_stdout_bytes(0)),
        Err(ClientError::InvalidConfig(_))
    ));
    assert!(matches!(
        FootworkClient::new(ClientConfig::new("footwork").with_max_stderr_bytes(0)),
        Err(ClientError::InvalidConfig(_))
    ));

    let tmp = TempDir::new("redact");
    let (script, log) = write_mock_cli(tmp.path(), FULL_MOCK_CLI);
    let client =
        FootworkClient::new(mock_config(&script, &log).with_env("MOCK_MODE", "rogue_error_secret"))
            .expect("client");
    let session = client
        .attach_with_capabilities(
            SessionBinding::ordinary(tmp.path().join("sess")),
            full_capabilities(),
        )
        .expect("attach");
    let err = session.observe().expect_err("rogue error must fail");
    assert!(matches!(
        err,
        ClientError::CliFailure {
            command: "look",
            exit_code: 4,
            cli_code: None,
            may_have_dispatched: false
        }
    ));
    let display = format!("{err}");
    let debug = format!("{err:?}");
    for secret in [
        "SECRET_CODE_LEAK_999",
        "SECRET_MSG_LEAK_999",
        "SECRET_HINT_LEAK_999",
    ] {
        assert!(!display.contains(secret));
        assert!(!debug.contains(secret));
    }
}
