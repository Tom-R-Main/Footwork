use footwork_contracts::{
    ACTION_SCHEMA_V1, AxisState, BINDING_SCHEMA_V1, ContractError, DecodeError, ENVELOPE_SCHEMA_V1,
    EmptyData, OBSERVATION_SCHEMA, OBSERVATION_VERSION_V1, PREFLIGHT_SCHEMA_V1, Phase,
    STOP_SCHEMA_V1, SessionStatusKind, StopSettlement, TakeBoundaryKind, decode_capabilities,
    decode_control_status, decode_envelope, decode_observation, decode_preflight,
    decode_session_status, decode_stop_ack, decode_take_boundary, decode_take_export,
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
