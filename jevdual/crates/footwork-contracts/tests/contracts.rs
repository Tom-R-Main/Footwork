use std::collections::BTreeMap;
use std::fs;
use std::path::Path;
use std::process::Command;

use footwork_contracts::{
    ACTION_SCHEMA_V1, ActionOp, AxisState, BINDING_SCHEMA_V1, ContractError, DecodeError,
    ENVELOPE_SCHEMA_V1, EmptyData, OBSERVATION_SCHEMA, OBSERVATION_VERSION_V1, PREFLIGHT_SCHEMA_V1,
    PROOF_FILES, PROOF_VERDICT_SCHEMA_V1, Phase, STOP_SCHEMA_V1, SessionStatusKind, StopSettlement,
    TakeBoundaryKind, decode_capabilities, decode_control_status, decode_done, decode_envelope,
    decode_observation, decode_preflight, decode_proof_verdict, decode_session_status,
    decode_start_session, decode_stop_ack, decode_take_boundary, decode_take_export,
};
use serde::Deserialize;
use serde_json::{Value, json};

fn envelope_bytes(exit_code: i64, data: Value, error: Value) -> Vec<u8> {
    serde_json::to_vec(&json!({
        "schema_version": ENVELOPE_SCHEMA_V1,
        "exit_code": exit_code,
        "command_completed": exit_code == 0,
        "effect_verification": "not_asserted",
        "output": "",
        "diagnostics": "",
        "data": data,
        "error": error,
    }))
    .expect("serialize envelope")
}

fn ok_envelope(data: Value) -> Vec<u8> {
    envelope_bytes(0, data, Value::Null)
}

fn err_envelope(exit_code: i64, data: Value, code: &str) -> Vec<u8> {
    envelope_bytes(
        exit_code,
        data,
        json!({
            "code": code,
            "message": "command failed",
            "hint": "footwork status",
        }),
    )
}

#[derive(Debug, Deserialize, PartialEq, Eq)]
struct SampleData {
    name: String,
    count: u64,
}

#[test]
fn envelope_decodes_valid_success_and_error_payloads() {
    let bytes = ok_envelope(json!({"name": "demo", "count": 3, "extra_ignored": true}));
    let env = decode_envelope::<SampleData>(&bytes).expect("valid envelope");
    assert_eq!(env.schema_version, "1");
    assert_eq!(env.exit_code, 0);
    assert!(env.command_completed);
    assert_eq!(env.effect_verification, "not_asserted");
    assert_eq!(
        env.data,
        Some(SampleData {
            name: "demo".to_owned(),
            count: 3,
        })
    );
    assert!(env.error.is_none());

    let err_bytes = err_envelope(4, Value::Null, "stale_ref");
    let err_env = decode_envelope::<EmptyData>(&err_bytes).expect("valid error envelope");
    assert_eq!(err_env.exit_code, 4);
    assert!(!err_env.command_completed);
    assert!(err_env.data.is_none());
    let cli_err = err_env.error.expect("error object");
    assert_eq!(cli_err.code, "stale_ref");
    assert_eq!(cli_err.hint.as_deref(), Some("footwork status"));
}

#[test]
fn envelope_rejects_non_object_duplicate_keys_and_inconsistent_headers() {
    // Non-object top-level JSON (positional array or scalar).
    assert!(matches!(
        decode_envelope::<EmptyData>(br#"["1", 0, true, "not_asserted"]"#),
        Err(ContractError::InvalidJson(_))
    ));
    assert!(matches!(
        decode_envelope::<EmptyData>(br#"null"#),
        Err(ContractError::InvalidJson(_))
    ));

    // Positional array in `data` or `error` rejected.
    let array_data = ok_envelope(json!(["demo", 3]));
    assert!(matches!(
        decode_envelope::<SampleData>(&array_data),
        Err(ContractError::InvalidJson(_))
    ));
    let array_err = envelope_bytes(1, Value::Null, json!(["code", "msg"]));
    assert!(matches!(
        decode_envelope::<EmptyData>(&array_err),
        Err(ContractError::InvalidJson(_))
    ));

    // Duplicate known key in envelope.
    let dup_env = br#"{
        "schema_version": "1",
        "schema_version": "1",
        "exit_code": 0,
        "command_completed": true,
        "effect_verification": "not_asserted"
    }"#;
    assert!(matches!(
        decode_envelope::<EmptyData>(dup_env),
        Err(ContractError::InvalidJson(_))
    ));

    // Duplicate known key in `data`.
    let dup_data = br#"{
        "schema_version": "1",
        "exit_code": 0,
        "command_completed": true,
        "effect_verification": "not_asserted",
        "data": {"name": "a", "name": "b", "count": 1}
    }"#;
    assert!(matches!(
        decode_envelope::<SampleData>(dup_data),
        Err(ContractError::InvalidJson(_))
    ));

    // Wrong schema_version.
    let bad_ver = br#"{
        "schema_version": "2",
        "exit_code": 0,
        "command_completed": true,
        "effect_verification": "not_asserted"
    }"#;
    assert!(matches!(
        decode_envelope::<EmptyData>(bad_ver),
        Err(ContractError::UnsupportedEnvelopeVersion(v)) if v == "2"
    ));

    // command_completed disagrees with exit_code == 0.
    let inconsistent = br#"{
        "schema_version": "1",
        "exit_code": 4,
        "command_completed": true,
        "effect_verification": "not_asserted"
    }"#;
    assert!(matches!(
        decode_envelope::<EmptyData>(inconsistent),
        Err(ContractError::InconsistentEnvelope {
            exit_code: 4,
            command_completed: true
        })
    ));

    // effect_verification != "not_asserted".
    let bad_verify = br#"{
        "schema_version": "1",
        "exit_code": 0,
        "command_completed": true,
        "effect_verification": "asserted"
    }"#;
    assert!(matches!(
        decode_envelope::<EmptyData>(bad_verify),
        Err(ContractError::UnsupportedEffectVerification(_))
    ));

    // Success envelope carrying error object is rejected.
    let ok_with_err = envelope_bytes(0, Value::Null, json!({"code": "bad", "message": "oops"}));
    assert!(matches!(
        decode_envelope::<EmptyData>(&ok_with_err),
        Err(ContractError::InvalidField { field: "error", .. })
    ));

    // Empty error.code rejected.
    let empty_err_code = envelope_bytes(1, Value::Null, json!({"code": "  ", "message": "oops"}));
    assert!(matches!(
        decode_envelope::<EmptyData>(&empty_err_code),
        Err(ContractError::EmptyField("error.code"))
    ));
}

#[test]
fn capabilities_decode_full_partial_and_older_cli_schemas() {
    let full = ok_envelope(json!({
        "command": ["do"],
        "action_result": {
            "schema": ACTION_SCHEMA_V1,
            "prefix": ["--json", "--action-result"],
            "commands": ["do click", "status"]
        },
        "stop": {
            "schema": STOP_SCHEMA_V1,
            "command": "stop",
            "cooperative_pre_dispatch": true,
            "cancellable_gestures": ["move", "drag"]
        }
    }));
    let caps = decode_capabilities(&full).expect("full capabilities");
    assert!(caps.supports_action_result_click());
    assert!(caps.supports_action_result_status());
    assert!(caps.supports_cooperative_stop());
    assert!(caps.supports_gesture_cancellation("move"));
    assert!(caps.supports_gesture_cancellation("drag"));
    assert!(!caps.supports_gesture_cancellation("scroll"));

    // Older CLI omitting both action_result and stop decodes cleanly as None.
    let legacy = ok_envelope(json!({
        "command": ["do"],
        "arguments": [],
        "subcommands": []
    }));
    let legacy_caps = decode_capabilities(&legacy).expect("legacy capabilities");
    assert!(legacy_caps.action_result.is_none());
    assert!(legacy_caps.stop.is_none());
    assert!(!legacy_caps.supports_action_result_click());
    assert!(!legacy_caps.supports_action_result_status());
    assert!(!legacy_caps.supports_cooperative_stop());

    // Partial CLI advertising only status action_result and non-cooperative stop.
    let partial = ok_envelope(json!({
        "action_result": {
            "schema": ACTION_SCHEMA_V1,
            "prefix": ["--json", "--action-result"],
            "commands": ["status"]
        },
        "stop": {
            "schema": STOP_SCHEMA_V1,
            "command": "stop",
            "cooperative_pre_dispatch": false,
            "cancellable_gestures": []
        }
    }));
    let partial_caps = decode_capabilities(&partial).expect("partial capabilities");
    assert!(!partial_caps.supports_action_result_click());
    assert!(partial_caps.supports_action_result_status());
    assert!(!partial_caps.supports_cooperative_stop());

    // Future schema version decodes cleanly but reports false for v1 predicates.
    let future = ok_envelope(json!({
        "action_result": {
            "schema": "footwork.action/2",
            "prefix": ["--json", "--action-result"],
            "commands": ["do click", "status"]
        }
    }));
    let future_caps = decode_capabilities(&future).expect("future schema capabilities");
    assert!(!future_caps.supports_action_result_click());
    assert!(!future_caps.supports_action_result_status());

    // Non-zero exit or missing data is rejected.
    assert!(matches!(
        decode_capabilities(&err_envelope(2, json!({}), "unknown_command")),
        Err(ContractError::InvalidField {
            field: "exit_code",
            ..
        })
    ));
    assert!(matches!(
        decode_capabilities(&ok_envelope(Value::Null)),
        Err(ContractError::MissingData("data"))
    ));
}

#[test]
fn observation_decodes_full_payload_and_rejects_bad_schema_or_version() {
    let valid = ok_envelope(json!({
        "schema": OBSERVATION_SCHEMA,
        "version": OBSERVATION_VERSION_V1,
        "snapshot_id": "snap-42",
        "app": "Calculator",
        "title": "Calculator",
        "incomplete": false,
        "elements": [
            {
                "id": 7,
                "role": "button",
                "label": "7",
                "operations": ["click"],
                "numeric": 7.0,
                "pressed": false,
                "selected": false
            },
            {
                "id": 12,
                "role": "textbox",
                "label": "Display",
                "value": "42",
                "value_truncated": false,
                "section": "Main"
            }
        ],
        "page_text": {
            "chars": 2,
            "shown": "42",
            "truncated": false
        },
        "receipt": {
            "effect": "confirmed",
            "evidence": "display changed",
            "text": "click '7' -> confirmed",
            "dispatched": true
        },
        "menu_bar": ["Calculator > About"]
    }));
    let obs = decode_observation(&valid).expect("valid observation");
    assert_eq!(obs.snapshot_id(), Some("snap-42"));
    assert_eq!(obs.app, "Calculator");
    assert_eq!(obs.elements.len(), 2);
    assert_eq!(obs.element(7).map(|e| e.label.as_str()), Some("7"));
    assert_eq!(obs.page_text.shown, "42");
    assert_eq!(obs.receipt.as_ref().and_then(|r| r.dispatched), Some(true));

    // Wrong schema rejected.
    let bad_schema = ok_envelope(json!({
        "schema": "other.observation",
        "version": 1,
        "snapshot_id": "s1",
        "app": "Calculator",
        "title": "Calculator",
        "incomplete": false,
        "elements": [],
        "page_text": {"chars": 0, "shown": "", "truncated": false}
    }));
    assert!(matches!(
        decode_observation(&bad_schema),
        Err(ContractError::UnsupportedSchema {
            expected: OBSERVATION_SCHEMA,
            ..
        })
    ));

    // Wrong version rejected.
    let bad_version = ok_envelope(json!({
        "schema": OBSERVATION_SCHEMA,
        "version": 2,
        "snapshot_id": "s1",
        "app": "Calculator",
        "title": "Calculator",
        "incomplete": false,
        "elements": [],
        "page_text": {"chars": 0, "shown": "", "truncated": false}
    }));
    assert!(matches!(
        decode_observation(&bad_version),
        Err(ContractError::UnsupportedVersion {
            expected: 1,
            actual: 2
        })
    ));

    // Empty element role rejected.
    let empty_role = ok_envelope(json!({
        "schema": OBSERVATION_SCHEMA,
        "version": 1,
        "snapshot_id": "s1",
        "app": "Calculator",
        "title": "Calculator",
        "incomplete": false,
        "elements": [{"id": 1, "role": "  ", "label": "7"}],
        "page_text": {"chars": 0, "shown": "", "truncated": false}
    }));
    assert!(matches!(
        decode_observation(&empty_role),
        Err(ContractError::EmptyField("data.elements[].role"))
    ));

    // Timeout with `observation: null` fails cleanly instead of fabricating an observation.
    let missing_obs = err_envelope(
        6,
        json!({"schema": OBSERVATION_SCHEMA, "version": 1, "observation": null}),
        "observation_timeout",
    );
    assert!(matches!(
        decode_observation(&missing_obs),
        Err(ContractError::InvalidJson(_))
    ));
}

#[test]
fn preflight_decodes_ready_blocked_and_invalid_plan_and_rejects_dispatched_or_authorized() {
    let step = json!({
        "step": 1,
        "action": "click",
        "permission": "background_only",
        "mutation_class": "reversible",
        "once_only_locked": false,
        "judgment_at_dispatch": true,
        "required": ["observe", "interact", "verify"],
        "observe": "available",
        "interact": "available",
        "verify": "available",
        "film": "unknown",
        "level": "verifiable",
        "reasons": {"film": "filming_disabled"}
    });

    let ready = ok_envelope(json!({
        "schema": PREFLIGHT_SCHEMA_V1,
        "route": "native",
        "dispatched": false,
        "authorized": false,
        "recheck_at_dispatch": true,
        "ready": true,
        "first_blocker": null,
        "steps": [step]
    }));
    let report = decode_preflight(&ready).expect("ready preflight");
    assert!(report.ready);
    assert!(!report.dispatched);
    assert!(!report.authorized);
    assert!(report.first_blocker.is_none());
    assert_eq!(report.steps.len(), 1);
    assert_eq!(report.steps[0].observe, AxisState::Available);
    assert_eq!(report.steps[0].film, AxisState::Unknown);

    // Blocked report on exit 4 decodes cleanly.
    let blocked = err_envelope(
        4,
        json!({
            "schema": PREFLIGHT_SCHEMA_V1,
            "route": "native",
            "dispatched": false,
            "authorized": false,
            "recheck_at_dispatch": true,
            "ready": false,
            "first_blocker": {
                "step": 1,
                "axis": "interact",
                "status": "blocked",
                "code": "stale_ref",
                "remediation": "Use a current snapshot."
            },
            "steps": [{
                "step": 1,
                "action": "click",
                "permission": "unknown",
                "mutation_class": "unknown",
                "once_only_locked": false,
                "judgment_at_dispatch": true,
                "required": ["observe", "interact", "verify"],
                "observe": "blocked",
                "interact": "blocked",
                "verify": "blocked",
                "film": "blocked",
                "level": "none",
                "reasons": {"observe": "stale_ref", "interact": "stale_ref"}
            }]
        }),
        "stale_ref",
    );
    let blocked_report = decode_preflight(&blocked).expect("blocked preflight");
    assert!(!blocked_report.ready);
    assert_eq!(
        blocked_report
            .first_blocker
            .as_ref()
            .map(|b| b.code.as_str()),
        Some("stale_ref")
    );

    // Invalid plan on exit 2 (minimal shape without route/recheck/step/axis/status).
    let invalid_plan = err_envelope(
        2,
        json!({
            "schema": PREFLIGHT_SCHEMA_V1,
            "ready": false,
            "dispatched": false,
            "authorized": false,
            "steps": [],
            "first_blocker": {
                "code": "invalid_plan",
                "remediation": "Use a bounded shot/1 JSON plan."
            }
        }),
        "invalid_plan",
    );
    let invalid_report = decode_preflight(&invalid_plan).expect("invalid_plan preflight");
    assert!(!invalid_report.ready);
    assert_eq!(invalid_report.route, None);
    assert_eq!(
        invalid_report
            .first_blocker
            .as_ref()
            .map(|b| b.code.as_str()),
        Some("invalid_plan")
    );

    // MUST reject dispatched=true.
    let dispatched_true = ok_envelope(json!({
        "schema": PREFLIGHT_SCHEMA_V1,
        "route": "native",
        "dispatched": true,
        "authorized": false,
        "recheck_at_dispatch": true,
        "ready": true,
        "first_blocker": null,
        "steps": []
    }));
    assert!(matches!(
        decode_preflight(&dispatched_true),
        Err(ContractError::InvalidField {
            field: "data.dispatched",
            ..
        })
    ));

    // MUST reject authorized=true.
    let authorized_true = ok_envelope(json!({
        "schema": PREFLIGHT_SCHEMA_V1,
        "route": "native",
        "dispatched": false,
        "authorized": true,
        "recheck_at_dispatch": true,
        "ready": true,
        "first_blocker": null,
        "steps": []
    }));
    assert!(matches!(
        decode_preflight(&authorized_true),
        Err(ContractError::InvalidField {
            field: "data.authorized",
            ..
        })
    ));

    // Rejects recheck_at_dispatch=false and exit_code/ready disagreement.
    let no_recheck = ok_envelope(json!({
        "schema": PREFLIGHT_SCHEMA_V1,
        "route": "native",
        "dispatched": false,
        "authorized": false,
        "recheck_at_dispatch": false,
        "ready": true,
        "first_blocker": null,
        "steps": []
    }));
    assert!(matches!(
        decode_preflight(&no_recheck),
        Err(ContractError::InvalidField {
            field: "data.recheck_at_dispatch",
            ..
        })
    ));

    let exit_mismatch = err_envelope(
        4,
        json!({
            "schema": PREFLIGHT_SCHEMA_V1,
            "route": "native",
            "dispatched": false,
            "authorized": false,
            "ready": true,
            "first_blocker": null,
            "steps": []
        }),
        "action_refused",
    );
    assert!(matches!(
        decode_preflight(&exit_mismatch),
        Err(ContractError::InvalidField {
            field: "data.ready",
            ..
        })
    ));

    // Duplicate key in step `reasons` map is rejected.
    let dup_reasons = br#"{
        "schema_version": "1",
        "exit_code": 0,
        "command_completed": true,
        "effect_verification": "not_asserted",
        "data": {
            "schema": "shot_preflight/1",
            "dispatched": false,
            "authorized": false,
            "ready": true,
            "first_blocker": null,
            "steps": [{
                "step": 1,
                "action": "click",
                "permission": "background_only",
                "mutation_class": "reversible",
                "once_only_locked": false,
                "judgment_at_dispatch": false,
                "required": ["observe"],
                "observe": "available",
                "interact": "unknown",
                "verify": "unknown",
                "film": "unknown",
                "level": "observed",
                "reasons": {"film": "a", "film": "b"}
            }]
        }
    }"#;
    assert!(matches!(
        decode_preflight(dup_reasons),
        Err(ContractError::InvalidJson(_))
    ));
}

#[test]
fn session_status_decodes_ordinary_and_durable_and_enforces_action_consistency() {
    let ordinary = ok_envelope(json!({
        "session": "/tmp/sess-1",
        "status": "open",
        "mode": "native",
        "app": "Calculator",
        "pid": 1234,
        "window_id": 55,
        "posture": "background_only",
        "step": 2,
        "task": "Compute 7",
        "requirements": [],
        "snapshot_id": "snap-2",
        "coordination_token": null,
        "filmed": null,
        "memory": ["step 1: click '7'"],
        "pending": {
            "op": "click",
            "dispatched": true,
            "code": "stop_interrupted",
            "partial": true,
            "release_status": "uncertain",
            "release_uncertain": true,
            "operation_id": "op-9"
        },
        "action": {
            "schema": ACTION_SCHEMA_V1,
            "op": "click",
            "phase": "pending",
            "dispatched": true,
            "operation_id": "op-9",
            "code": "release_uncertain"
        }
    }));
    let decoded = decode_session_status(&ordinary).expect("ordinary status");
    assert!(!decoded.is_durable());
    assert!(decoded.has_pending_or_unresolved());
    assert!(decoded.release_uncertain());
    assert_eq!(decoded.action().map(|a| a.phase()), Some(Phase::Pending));
    assert_eq!(
        decoded
            .ordinary()
            .and_then(|o| o.pending.as_ref())
            .and_then(|p| p.code.as_deref()),
        Some("stop_interrupted")
    );

    // Contradictory pending.dispatched vs data.action.dispatched rejected via decode_action!
    let contradictory = ok_envelope(json!({
        "session": "/tmp/sess-1",
        "status": "open",
        "mode": "native",
        "app": "Calculator",
        "posture": "background_only",
        "step": 2,
        "task": "Compute 7",
        "pending": {
            "op": "click",
            "dispatched": true,
            "operation_id": "op-9"
        },
        "action": {
            "schema": ACTION_SCHEMA_V1,
            "op": "click",
            "phase": "pending",
            "dispatched": false,
            "operation_id": "op-9"
        }
    }));
    assert!(matches!(
        decode_session_status(&contradictory),
        Err(ContractError::InvalidAction(
            DecodeError::ContradictoryDispatch { .. }
        ))
    ));

    // Durable authority status with operations[] and domain_unresolved[].
    let durable = ok_envelope(json!({
        "authority": "/tmp/authority.sqlite",
        "session_id": "sess-durable-1",
        "native_scope": {"app": "Calculator"},
        "operations": [{
            "operation_id": "op_abc123",
            "client_token": "tok-1",
            "state": "final",
            "disposition": "sent",
            "phase": "complete",
            "reservation": "spent",
            "projection": {
                "op": "click",
                "dispatched": true,
                "driver_effect": "confirmed",
                "operation_id": "op_abc123",
                "observation": "snap-1"
            },
            "error": null
        }],
        "domain_unresolved": []
    }));
    let durable_decoded = decode_session_status(&durable).expect("durable status");
    assert!(durable_decoded.is_durable());
    assert!(!durable_decoded.has_pending_or_unresolved());
    assert_eq!(durable_decoded.session_ref(), Some("sess-durable-1"));
    match &durable_decoded.kind {
        SessionStatusKind::Durable(d) => {
            assert_eq!(d.operations.len(), 1);
            assert_eq!(d.operations[0].operation_id, "op_abc123");
            assert_eq!(d.operations[0].client_token.as_deref(), Some("tok-1"));
        }
        SessionStatusKind::Ordinary(_) => panic!("expected durable status"),
    }

    // Mixed durable + ordinary fields rejected.
    let mixed = ok_envelope(json!({
        "authority": "/tmp/authority.sqlite",
        "session_id": "sess-1",
        "operations": [],
        "domain_unresolved": [],
        "status": "open"
    }));
    assert!(matches!(
        decode_session_status(&mixed),
        Err(ContractError::InvalidField { field: "data", .. })
    ));
}

#[test]
fn control_status_stop_ack_and_take_decoders_enforce_contracts() {
    // ControlStatus
    let control = ok_envelope(json!({
        "requests": [{
            "seq": 1,
            "token": "req-1",
            "owner": "/tmp/sess-1",
            "desktop": "console",
            "resources": ["desktop", "app/calculator"],
            "state": "orphaned",
            "reservation": "",
            "pid": 99999,
            "inherited": false
        }],
        "reservations": [{
            "token": "res-1",
            "owner": "/tmp/sess-1",
            "desktop": "console",
            "resources": ["desktop"],
            "state": "active",
            "owner_pid": null,
            "creator_alive": null,
            "owner_alive": null
        }]
    }));
    let ctrl = decode_control_status(&control).expect("control status");
    assert_eq!(ctrl.orphaned_requests().count(), 1);
    assert_eq!(ctrl.active_requests().count(), 0);
    assert_eq!(ctrl.reservations.len(), 1);

    // StopAck valid cases
    let stop_pending = ok_envelope(json!({
        "schema": STOP_SCHEMA_V1,
        "acknowledged": true,
        "stop_id": "stop-1",
        "session_ref": "sess-1",
        "operation_id": "op-1",
        "revoked_tokens": ["tok-a"],
        "settlement": "pending"
    }));
    let ack = decode_stop_ack(&stop_pending).expect("stop ack pending");
    assert_eq!(ack.settlement, StopSettlement::Pending);
    assert_eq!(ack.revoked_tokens, vec!["tok-a"]);

    let stop_idle = ok_envelope(json!({
        "schema": STOP_SCHEMA_V1,
        "acknowledged": true,
        "stop_id": "stop-2",
        "session_ref": null,
        "operation_id": null,
        "revoked_tokens": [],
        "settlement": "no_active_command"
    }));
    let idle_ack = decode_stop_ack(&stop_idle).expect("stop ack idle");
    assert_eq!(idle_ack.settlement, StopSettlement::NoActiveCommand);

    // StopAck rejections: acknowledged=false, revoked_tokens + no_active_command, bad settlement.
    let stop_unacked = ok_envelope(json!({
        "schema": STOP_SCHEMA_V1,
        "acknowledged": false,
        "stop_id": "stop-3",
        "revoked_tokens": [],
        "settlement": "no_active_command"
    }));
    assert!(matches!(
        decode_stop_ack(&stop_unacked),
        Err(ContractError::InvalidField {
            field: "data.acknowledged",
            ..
        })
    ));
    let stop_contradiction = ok_envelope(json!({
        "schema": STOP_SCHEMA_V1,
        "acknowledged": true,
        "stop_id": "stop-4",
        "revoked_tokens": ["tok-a"],
        "settlement": "no_active_command"
    }));
    assert!(matches!(
        decode_stop_ack(&stop_contradiction),
        Err(ContractError::InvalidField {
            field: "data.settlement",
            ..
        })
    ));

    // TakeBoundary
    let take_begin = ok_envelope(json!({
        "take": "11111111-1111-4111-8111-111111111111",
        "boundary": "begin",
        "clock": "CLOCK_UPTIME_RAW",
        "ledger": "take-events.jsonl"
    }));
    let boundary = decode_take_boundary(&take_begin).expect("take begin");
    assert_eq!(boundary.boundary, TakeBoundaryKind::Begin);

    let bad_boundary = ok_envelope(json!({
        "take": "11111111-1111-4111-8111-111111111111",
        "boundary": "pause",
        "clock": "CLOCK_UPTIME_RAW",
        "ledger": "take-events.jsonl"
    }));
    assert!(matches!(
        decode_take_boundary(&bad_boundary),
        Err(ContractError::InvalidField {
            field: "data.boundary",
            ..
        })
    ));

    // TakeExportOutput
    let digest = "a".repeat(64);
    let export = ok_envelope(json!({
        "output": "/tmp/export-1",
        "files": [
            "session.jsonl",
            "pointer-gestures.jsonl",
            "take-events.jsonl",
            "take-binding.json"
        ],
        "binding": {
            "schema": BINDING_SCHEMA_V1,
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
            "events_sha256": digest
        }
    }));
    let exp = decode_take_export(&export).expect("take export");
    assert_eq!(exp.binding.window_id, 42);
    assert_eq!(exp.files.len(), 4);

    // Reject missing file in export list and invalid SHA-256 digest.
    let bad_files = ok_envelope(json!({
        "output": "/tmp/export-1",
        "files": ["session.jsonl", "take-binding.json"],
        "binding": {
            "schema": BINDING_SCHEMA_V1,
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
            "events_sha256": digest
        }
    }));
    assert!(matches!(
        decode_take_export(&bad_files),
        Err(ContractError::InvalidField {
            field: "data.files",
            ..
        })
    ));

    let bad_sha = ok_envelope(json!({
        "output": "/tmp/export-1",
        "files": [
            "session.jsonl",
            "pointer-gestures.jsonl",
            "take-events.jsonl",
            "take-binding.json"
        ],
        "binding": {
            "schema": BINDING_SCHEMA_V1,
            "take": "11111111-1111-4111-8111-111111111111",
            "clock": "CLOCK_UPTIME_RAW",
            "window_id": 42,
            "window": [0.0, 0.0, 800.0, 600.0],
            "content": [0.0, 28.0, 800.0, 572.0],
            "media_sha256": "NOT_A_SHA256",
            "capture_sha256": digest,
            "frames_sha256": digest,
            "session_sha256": digest,
            "gestures_sha256": digest,
            "events_sha256": digest
        }
    }));
    assert!(matches!(
        decode_take_export(&bad_sha),
        Err(ContractError::InvalidField {
            field: "data.binding.media_sha256",
            ..
        })
    ));

    // Reject non-positive window_id and zero-width content rect.
    let bad_rect = ok_envelope(json!({
        "output": "/tmp/export-1",
        "files": [
            "session.jsonl",
            "pointer-gestures.jsonl",
            "take-events.jsonl",
            "take-binding.json"
        ],
        "binding": {
            "schema": BINDING_SCHEMA_V1,
            "take": "11111111-1111-4111-8111-111111111111",
            "clock": "CLOCK_UPTIME_RAW",
            "window_id": 42,
            "window": [0.0, 0.0, 800.0, 600.0],
            "content": [0.0, 28.0, 0.0, 572.0],
            "media_sha256": digest,
            "capture_sha256": digest,
            "frames_sha256": digest,
            "session_sha256": digest,
            "gestures_sha256": digest,
            "events_sha256": digest
        }
    }));
    assert!(matches!(
        decode_take_export(&bad_rect),
        Err(ContractError::InvalidField {
            field: "data.binding.content",
            ..
        })
    ));
}

#[test]
fn extra_invariants_ready_unresolved_axis_redacted_pending_and_session_ref_mismatch() {
    // Preflight claiming ready=true while a required axis is blocked must be rejected.
    let lying_ready = ok_envelope(json!({
        "schema": PREFLIGHT_SCHEMA_V1,
        "route": "native",
        "dispatched": false,
        "authorized": false,
        "recheck_at_dispatch": true,
        "ready": true,
        "first_blocker": null,
        "steps": [{
            "step": 1,
            "action": "click",
            "permission": "background_only",
            "mutation_class": "reversible",
            "once_only_locked": false,
            "judgment_at_dispatch": false,
            "required": ["observe", "interact"],
            "observe": "available",
            "interact": "blocked",
            "verify": "unknown",
            "film": "unknown",
            "level": "observed",
            "reasons": {"interact": "target_disabled"}
        }]
    }));
    assert!(matches!(
        decode_preflight(&lying_ready),
        Err(ContractError::InvalidField {
            field: "data.ready",
            ..
        })
    ));

    // Redacted ordinary pending status preserves dispatched=None.
    let redacted_status = ok_envelope(json!({
        "session": "/tmp/sess-sec",
        "status": "open",
        "mode": "native",
        "app": "Calculator",
        "posture": "background_only",
        "step": 3,
        "task": "{secret_withheld}",
        "requirements": ["{secret_withheld}"],
        "memory": ["{secret_withheld}"],
        "pending": {"redacted": true, "dispatched": null}
    }));
    let decoded = decode_session_status(&redacted_status).expect("redacted status");
    assert!(decoded.has_pending_or_unresolved());
    let pending = decoded
        .ordinary()
        .and_then(|o| o.pending.as_ref())
        .expect("pending");
    assert!(pending.redacted);
    assert_eq!(pending.dispatched, None);

    // Durable status with conflicting data.action.session_ref is rejected.
    let bad_durable_ref = ok_envelope(json!({
        "authority": "/tmp/authority.sqlite",
        "session_id": "sess-A",
        "operations": [],
        "domain_unresolved": [],
        "action": {
            "schema": ACTION_SCHEMA_V1,
            "op": "click",
            "phase": "pending",
            "dispatched": true,
            "session_ref": "sess-B"
        }
    }));
    assert!(matches!(
        decode_session_status(&bad_durable_ref),
        Err(ContractError::InvalidField {
            field: "data.action.session_ref",
            ..
        })
    ));

    // Observation with secrets_withheld, until summary, and receipt.dispatched=null decodes cleanly.
    let withheld_obs = ok_envelope(json!({
        "schema": OBSERVATION_SCHEMA,
        "version": OBSERVATION_VERSION_V1,
        "snapshot_id": "snap-sec",
        "app": "Calculator",
        "title": "{secret_withheld}",
        "incomplete": true,
        "elements": [],
        "page_text": {"chars": 10, "shown": "{secret_withheld}", "truncated": false},
        "secrets_withheld": true,
        "secrets_withheld_reason": "unscrubbable_or_missing_env",
        "receipt": {"effect": "unverifiable", "dispatched": null},
        "until": {"label": "{secret_withheld}", "matches": 1, "timed_out": false, "claim": "appearance_only"}
    }));
    let obs = decode_observation(&withheld_obs).expect("withheld observation");
    assert!(obs.secrets_withheld);
    assert_eq!(obs.receipt.as_ref().and_then(|r| r.dispatched), None);
    assert_eq!(obs.until.as_ref().map(|u| u.matches), Some(1));
}

#[test]
fn capabilities_multi_op_and_legacy_partial_gating() {
    let all_commands: Vec<String> = ActionOp::ALL
        .iter()
        .map(|op| op.do_command_name().to_owned())
        .chain(std::iter::once("status".to_owned()))
        .collect();
    let all_ops: Vec<&str> = ActionOp::ALL.iter().map(|op| op.as_str()).collect();
    let full = ok_envelope(json!({
        "action_result": {
            "schema": ACTION_SCHEMA_V1,
            "prefix": ["--json", "--action-result"],
            "ops": all_ops,
            "commands": all_commands
        }
    }));
    let caps = decode_capabilities(&full).expect("multi-op capabilities");
    for op in ActionOp::ALL {
        assert!(
            caps.supports_action_result_op(op),
            "expected support for {op}"
        );
    }
    assert_eq!(caps.supported_action_result_ops(), ActionOp::ALL.to_vec());
    assert!(caps.supports_action_result_click());
    assert!(caps.supports_action_result_status());

    // Older CLI listing only ["do click", "status"] without `ops` decodes cleanly.
    let click_only = ok_envelope(json!({
        "action_result": {
            "schema": ACTION_SCHEMA_V1,
            "prefix": ["--json", "--action-result"],
            "commands": ["do click", "status"]
        }
    }));
    let old_caps = decode_capabilities(&click_only).expect("click-only capabilities");
    assert!(old_caps.supports_action_result_op(ActionOp::Click));
    assert!(old_caps.supports_action_result_click());
    for op in ActionOp::ALL.into_iter().filter(|&o| o != ActionOp::Click) {
        assert!(!old_caps.supports_action_result_op(op));
    }

    // Empty entry inside optional `ops` array is rejected.
    let bad_ops = ok_envelope(json!({
        "action_result": {
            "schema": ACTION_SCHEMA_V1,
            "prefix": ["--json", "--action-result"],
            "ops": ["click", ""],
            "commands": ["do click", "status"]
        }
    }));
    assert!(matches!(
        decode_capabilities(&bad_ops),
        Err(ContractError::EmptyField("data.action_result.ops"))
    ));
}

#[test]
fn start_session_done_and_proof_verdict_decoders_enforce_contracts() {
    // Ordinary native start with empty filmed `{}` object (matching session.py _start_cli_data).
    let start_native = ok_envelope(json!({
        "session": "/tmp/sess-start",
        "mode": "native",
        "app": "Calculator",
        "pid": 4321,
        "window_id": 88,
        "posture": "background_only",
        "step": 0,
        "snapshot_id": "snap-0",
        "title": "Calculator",
        "url": "",
        "elements_count": 12,
        "elements_complete": true,
        "coordination_token": null,
        "filmed": {}
    }));
    let started = decode_start_session(&start_native).expect("native start");
    assert_eq!(started.session, "/tmp/sess-start");
    assert_eq!(started.mode, "native");
    assert_eq!(started.app, "Calculator");
    assert_eq!(started.pid, Some(4321));
    assert_eq!(started.window_id, Some(88));
    assert_eq!(started.snapshot_id(), Some("snap-0"));
    assert!(!started.is_durable());

    // Durable filmed start with authority + session_id + take.
    let start_durable = ok_envelope(json!({
        "session": "/tmp/sess-dur",
        "mode": "native",
        "app": "Calculator",
        "pid": 4321,
        "window_id": 88,
        "posture": "exclusive_desktop",
        "step": 0,
        "snapshot_id": "snap-dur-0",
        "authority": "/tmp/authority.sqlite",
        "session_id": "sess-dur-99",
        "take": "take-uuid-1",
        "filmed": {"profile": "natural", "take_ended": null}
    }));
    let started_dur = decode_start_session(&start_durable).expect("durable start");
    assert!(started_dur.is_durable());
    assert_eq!(started_dur.session_ref(), Some("sess-dur-99"));
    assert_eq!(started_dur.take.as_deref(), Some("take-uuid-1"));
    assert_eq!(
        started_dur
            .filmed
            .as_ref()
            .and_then(|f| f.profile.as_deref()),
        Some("natural")
    );

    // Non-zero start envelope rejected.
    assert!(matches!(
        decode_start_session(&err_envelope(2, Value::Null, "app_not_running")),
        Err(ContractError::InvalidField {
            field: "exit_code",
            ..
        })
    ));

    // Done: --no-judge output matching _cmd_done_unjudged.
    let done_unjudged = ok_envelope(json!({
        "status": "done",
        "session": "/tmp/sess-start",
        "answer": "42",
        "judge_skipped": true,
        "effect_verification": "not_asserted"
    }));
    let done_u = decode_done(&done_unjudged).expect("unjudged done");
    assert!(done_u.closed);
    assert!(done_u.judge_skipped);
    assert_eq!(done_u.session.as_deref(), Some("/tmp/sess-start"));
    assert_eq!(done_u.answer.as_deref(), Some("42"));
    assert_eq!(done_u.effect_verification, "not_asserted");

    // Done: judged accept with data: null (legacy verified accept).
    let done_null = ok_envelope(Value::Null);
    let done_n = decode_done(&done_null).expect("null-data verified done");
    assert!(done_n.closed);
    assert!(!done_n.judge_skipped);
    assert_eq!(done_n.band, None);

    // Done: judged accept with structured data.
    let done_judged = ok_envelope(json!({
        "status": "done",
        "session": "/tmp/sess-start",
        "band": "accept",
        "judge_skipped": false,
        "effect_verification": "not_asserted"
    }));
    let done_j = decode_done(&done_judged).expect("judged done");
    assert_eq!(done_j.band.as_deref(), Some("accept"));
    assert!(!done_j.judge_skipped);

    // Done rejections: judge_skipped + accept, refuse on exit 0, forged effect_verification.
    let forged_accept = ok_envelope(json!({
        "band": "accept",
        "judge_skipped": true,
        "effect_verification": "not_asserted"
    }));
    assert!(matches!(
        decode_done(&forged_accept),
        Err(ContractError::InvalidField {
            field: "data.band",
            ..
        })
    ));
    let forged_ev = ok_envelope(json!({
        "judge_skipped": true,
        "effect_verification": "verified"
    }));
    assert!(matches!(
        decode_done(&forged_ev),
        Err(ContractError::InvalidField {
            field: "data.effect_verification",
            ..
        })
    ));
    assert!(matches!(
        decode_done(&err_envelope(5, Value::Null, "verification_refused")),
        Err(ContractError::InvalidField {
            field: "exit_code",
            ..
        })
    ));

    // ProofVerdict: valid exit 0 with hashes.
    let digest = "b".repeat(64);
    let verdict_ok = ok_envelope(json!({
        "schema": PROOF_VERDICT_SCHEMA_V1,
        "valid": true,
        "structural_only": true,
        "backend": "native",
        "take_id": "11111111-1111-4111-8111-111111111111",
        "clock": "CLOCK_UPTIME_RAW",
        "window_id": 42,
        "take_start_ns": 1000,
        "take_end_ns": 2000,
        "action_count": 1,
        "interrupted_action_count": 0,
        "gesture_count": 1,
        "unassessed_gesture_count": 0,
        "session_line_count": 2,
        "event_line_count": 4,
        "external_recorder_verified": true,
        "hashes": {
            "media_sha256": digest,
            "capture_sha256": digest,
            "frames_sha256": digest,
            "session_sha256": digest,
            "gestures_sha256": digest,
            "events_sha256": digest
        }
    }));
    let v_ok = decode_proof_verdict(&verdict_ok).expect("valid proof verdict");
    assert!(v_ok.valid);
    assert!(v_ok.structural_only);
    assert_eq!(v_ok.backend.as_deref(), Some("native"));
    assert_eq!(v_ok.window_id, Some(42));
    assert!(v_ok.hashes.is_some());

    // ProofVerdict: invalid exit 4.
    let verdict_invalid = err_envelope(
        4,
        json!({
            "schema": PROOF_VERDICT_SCHEMA_V1,
            "valid": false,
            "structural_only": true,
            "backend": "pure",
            "error_kind": "hash_mismatch"
        }),
        "take_proof_invalid",
    );
    let v_bad = decode_proof_verdict(&verdict_invalid).expect("invalid proof verdict");
    assert!(!v_bad.valid);
    assert!(v_bad.structural_only);
    assert_eq!(v_bad.error_kind.as_deref(), Some("hash_mismatch"));

    // ProofVerdict rejections: structural_only=false, mismatched exit codes, missing error_kind.
    let non_structural = ok_envelope(json!({
        "schema": PROOF_VERDICT_SCHEMA_V1,
        "valid": true,
        "structural_only": false
    }));
    assert!(matches!(
        decode_proof_verdict(&non_structural),
        Err(ContractError::InvalidField {
            field: "data.structural_only",
            ..
        })
    ));
    let valid_on_exit4 = err_envelope(
        4,
        json!({
            "schema": PROOF_VERDICT_SCHEMA_V1,
            "valid": true,
            "structural_only": true
        }),
        "take_proof_invalid",
    );
    assert!(matches!(
        decode_proof_verdict(&valid_on_exit4),
        Err(ContractError::InvalidField {
            field: "data.valid",
            ..
        })
    ));
    let invalid_missing_kind = err_envelope(
        4,
        json!({
            "schema": PROOF_VERDICT_SCHEMA_V1,
            "valid": false,
            "structural_only": true
        }),
        "take_proof_invalid",
    );
    assert!(matches!(
        decode_proof_verdict(&invalid_missing_kind),
        Err(ContractError::MissingData("data.error_kind"))
    ));
}

#[test]
fn footwork_verify_binary_end_to_end() {
    let bin = env!("CARGO_BIN_EXE_footwork-verify");

    // --help and --version exit 0.
    let help = Command::new(bin)
        .arg("--help")
        .output()
        .expect("run --help");
    assert_eq!(help.status.code(), Some(0));
    assert!(String::from_utf8_lossy(&help.stdout).contains("footwork-verify"));

    let version = Command::new(bin)
        .arg("--version")
        .output()
        .expect("run --version");
    assert_eq!(version.status.code(), Some(0));
    assert!(String::from_utf8_lossy(&version.stdout).contains("footwork-verify"));

    // Bad CLI args exit 2.
    let no_args = Command::new(bin).output().expect("run no args");
    assert_eq!(no_args.status.code(), Some(2));
    let partial_ext = Command::new(bin)
        .args(["/tmp/nonexistent", "--media", "/tmp/a.mp4"])
        .output()
        .expect("run partial external flags");
    assert_eq!(partial_ext.status.code(), Some(2));

    // Materialize recorded-take-v1 fixture into a private temp directory.
    let fixture_path =
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tests/contract/recorded-take-v1.json");
    let raw = fs::read_to_string(&fixture_path).expect("read recorded-take-v1.json");
    let map: BTreeMap<String, String> = serde_json::from_str(&raw).expect("parse fixture");

    let base = fs::canonicalize(std::env::temp_dir()).expect("canonicalize temp_dir");
    let root = base.join(format!("footwork-verify-bin-test-{}", std::process::id()));
    let _ = fs::remove_dir_all(&root);
    let export_dir = root.join("export");
    let rec_dir = root.join("rec");
    fs::create_dir_all(&export_dir).expect("create export dir");
    fs::create_dir_all(&rec_dir).expect("create rec dir");

    for name in PROOF_FILES {
        fs::write(export_dir.join(name), map[name].as_bytes()).expect("write proof file");
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&export_dir, fs::Permissions::from_mode(0o700)).expect("chmod dir");
        for name in PROOF_FILES {
            fs::set_permissions(export_dir.join(name), fs::Permissions::from_mode(0o600))
                .expect("chmod file");
        }
    }
    let media = rec_dir.join("take.mp4");
    let capture = rec_dir.join("take.capture.json");
    let frames = rec_dir.join("take.frames.json");
    fs::write(&media, map["take.mp4"].as_bytes()).expect("write media");
    fs::write(&capture, map["take.capture.json"].as_bytes()).expect("write capture");
    fs::write(&frames, map["take.frames.json"].as_bytes()).expect("write frames");

    // Valid proof without external recorder -> exit 0.
    let ok_out = Command::new(bin)
        .arg(&export_dir)
        .output()
        .expect("verify export dir");
    assert_eq!(ok_out.status.code(), Some(0));
    let verdict: Value = serde_json::from_slice(&ok_out.stdout).expect("verdict JSON");
    assert_eq!(verdict["schema"], PROOF_VERDICT_SCHEMA_V1);
    assert_eq!(verdict["valid"], true);
    assert_eq!(verdict["structural_only"], true);
    assert_eq!(verdict["backend"], "rust_standalone");
    assert_eq!(verdict["external_recorder_verified"], false);
    assert_eq!(
        verdict["hashes"]["events_sha256"].as_str().map(str::len),
        Some(64)
    );

    // Valid proof WITH external recorder -> exit 0.
    let ext_out = Command::new(bin)
        .arg(&export_dir)
        .arg("--media")
        .arg(&media)
        .arg("--capture")
        .arg(&capture)
        .arg("--frames")
        .arg(&frames)
        .output()
        .expect("verify with external recorder");
    assert_eq!(ext_out.status.code(), Some(0));
    let ext_verdict: Value = serde_json::from_slice(&ext_out.stdout).expect("ext verdict JSON");
    assert_eq!(ext_verdict["valid"], true);
    assert_eq!(ext_verdict["external_recorder_verified"], true);

    // Tamper 1 byte in take-events.jsonl -> exit 4 with safe JSON + concise stderr.
    let events_path = export_dir.join("take-events.jsonl");
    let mut tampered = fs::read(&events_path).expect("read events");
    tampered.push(b' ');
    fs::write(&events_path, &tampered).expect("write tampered events");
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&events_path, fs::Permissions::from_mode(0o600)).expect("chmod");
    }

    let bad_out = Command::new(bin)
        .arg(&export_dir)
        .output()
        .expect("verify tampered export dir");
    assert_eq!(bad_out.status.code(), Some(4));
    let bad_verdict: Value = serde_json::from_slice(&bad_out.stdout).expect("tampered JSON");
    assert_eq!(bad_verdict["schema"], PROOF_VERDICT_SCHEMA_V1);
    assert_eq!(bad_verdict["valid"], false);
    assert_eq!(bad_verdict["structural_only"], true);
    assert_eq!(bad_verdict["error_kind"], "hash_mismatch");
    let stderr_text = String::from_utf8_lossy(&bad_out.stderr);
    assert!(stderr_text.contains("error: hash_mismatch"));
    assert!(!stderr_text.contains("take_start"));

    let _ = fs::remove_dir_all(&root);
}
