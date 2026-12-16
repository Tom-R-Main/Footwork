use std::collections::BTreeSet;
use std::fs;
use std::path::Path;

use footwork_contracts::{
    ACTION_SCHEMA_V1, ActionOp, ActionResult, DecodeError, ENVELOPE_SCHEMA_V1, Effect, Phase,
    decode_action,
};
use serde::Deserialize;
use serde_json::{Value, json};

#[derive(Deserialize)]
struct FixtureFile {
    source: String,
    cases: Vec<FixtureCase>,
}

#[derive(Deserialize)]
struct FixtureCase {
    name: String,
    exit_code: i64,
    data: Value,
}

fn load_shared_fixture() -> FixtureFile {
    let path =
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/action_result_v1.json");
    let raw = fs::read_to_string(&path)
        .unwrap_or_else(|err| panic!("failed to read fixture {}: {err}", path.display()));
    serde_json::from_str(&raw).expect("shared fixture JSON must parse")
}

fn wrap_v1_envelope(exit_code: i64, data: Value) -> Vec<u8> {
    let error = if exit_code == 0 {
        Value::Null
    } else {
        json!({
            "code": "simulated_nonzero",
            "message": "simulated nonzero exit",
        })
    };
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
    .expect("envelope serialization must succeed")
}

fn decode_ok_some(bytes: &[u8]) -> ActionResult {
    decode_action(bytes)
        .expect("expected valid envelope")
        .expect("expected present action projection")
}

#[test]
fn shared_fixture_cases_decode_to_expected_typed_results() {
    let fixture = load_shared_fixture();
    assert_eq!(fixture.source, "simulated");

    let mut seen = BTreeSet::new();
    for case in fixture.cases {
        assert!(
            seen.insert(case.name.clone()),
            "duplicate fixture case name: {}",
            case.name
        );
        let bytes = wrap_v1_envelope(case.exit_code, case.data);
        let decoded = decode_action(&bytes)
            .unwrap_or_else(|err| panic!("fixture case {:?} failed to decode: {err}", case.name));

        match case.name.as_str() {
            "legacy" => {
                assert_eq!(
                    decoded, None,
                    "legacy reply without action projection must decode to Ok(None), never success"
                );
            }
            "ordinary" => {
                let res = decoded.expect("ordinary case must produce ActionResult");
                assert_eq!(res.schema(), ACTION_SCHEMA_V1);
                assert_eq!(res.op(), ActionOp::Click);
                assert_eq!(res.phase(), Phase::Resolved);
                assert_eq!(res.dispatched(), Some(true));
                assert!(res.may_have_dispatched());
                assert_eq!(res.effect(), Some(&Effect::Confirmed));
                assert_eq!(res.snapshot_id(), Some("before"));
                assert_eq!(res.readback_snapshot_id(), Some("after"));
                assert_eq!(res.session_ref(), None);
                assert_eq!(res.operation_id(), None);
                assert_eq!(res.action_id(), None);
                assert_eq!(res.take_id(), None);
                assert_eq!(res.delivery(), None);
                assert_eq!(res.code(), None);
            }
            "waited" => {
                let res = decoded.expect("waited case must produce ActionResult");
                assert_eq!(res.op(), ActionOp::Click);
                assert_eq!(res.phase(), Phase::Resolved);
                assert_eq!(res.dispatched(), Some(true));
                assert!(res.may_have_dispatched());
                assert_eq!(res.effect(), Some(&Effect::Confirmed));
                assert_eq!(res.readback_snapshot_id(), Some("after"));
                assert_eq!(res.snapshot_id(), None);
            }
            "stale" => {
                let res = decoded.expect("stale case must produce ActionResult");
                assert_eq!(res.op(), ActionOp::Click);
                assert_eq!(res.phase(), Phase::Refused);
                assert_eq!(res.dispatched(), Some(false));
                assert!(!res.may_have_dispatched());
                assert_eq!(res.effect(), Some(&Effect::Refused));
                assert_eq!(res.code(), Some("stale_ref"));
            }
            "noop" => {
                let res = decoded.expect("noop case must produce ActionResult");
                assert_eq!(res.op(), ActionOp::Click);
                assert_eq!(res.phase(), Phase::Resolved);
                assert_eq!(res.dispatched(), Some(true));
                assert!(res.may_have_dispatched());
                assert_eq!(res.delivery(), Some("delivered"));
                assert_eq!(res.effect(), Some(&Effect::SuspectedNoop));
            }
            "partial" => {
                let res = decoded.expect("partial case must produce ActionResult");
                assert_eq!(res.op(), ActionOp::Click);
                assert_eq!(res.phase(), Phase::Resolved);
                assert_eq!(res.dispatched(), Some(true));
                assert!(res.may_have_dispatched());
                assert_eq!(res.effect(), Some(&Effect::Partial));
            }
            "lost" => {
                let res = decoded.expect("lost case must produce ActionResult");
                assert_eq!(res.op(), ActionOp::Click);
                assert_eq!(res.phase(), Phase::Pending);
                assert_eq!(res.dispatched(), Some(true));
                assert!(res.may_have_dispatched());
                assert_eq!(res.effect(), None);
            }
            "interrupted" => {
                let res = decoded.expect("interrupted case must produce ActionResult");
                assert_eq!(res.op(), ActionOp::Click);
                assert_eq!(res.phase(), Phase::Pending);
                assert_eq!(res.dispatched(), None);
                assert!(res.may_have_dispatched());
                assert_eq!(res.effect(), None);
            }
            "replay" => {
                let res = decoded.expect("replay case must produce ActionResult");
                assert_eq!(res.op(), ActionOp::Click);
                assert_eq!(res.phase(), Phase::Replayed);
                assert_eq!(res.dispatched(), Some(true));
                assert!(res.may_have_dispatched());
                assert_eq!(res.effect(), None);
                assert_eq!(res.operation_id(), Some("op-7"));
                assert_eq!(res.session_ref(), Some("session-2"));
            }
            other => panic!("unexpected fixture case {other:?} without explicit assertion"),
        }
    }

    let expected: BTreeSet<String> = [
        "legacy",
        "ordinary",
        "waited",
        "stale",
        "noop",
        "partial",
        "lost",
        "interrupted",
        "replay",
    ]
    .into_iter()
    .map(str::to_owned)
    .collect();
    assert_eq!(seen, expected);
}

#[test]
fn absent_projection_returns_none_without_inferring_from_exit_or_text() {
    let absent_data = br#"{
        "schema_version": "1",
        "exit_code": 0,
        "command_completed": true,
        "effect_verification": "not_asserted",
        "output": "Receipt: confirmed",
        "diagnostics": "dispatched=true"
    }"#;
    assert_eq!(decode_action(absent_data), Ok(None));

    let empty_data = wrap_v1_envelope(0, json!({}));
    assert_eq!(decode_action(&empty_data), Ok(None));

    let null_action = wrap_v1_envelope(0, json!({"action": null}));
    assert_eq!(decode_action(&null_action), Ok(None));

    // Legacy waited response without opt-in action projection still yields Ok(None).
    let legacy_waited = wrap_v1_envelope(
        0,
        json!({
            "wait": {"satisfied": true},
            "receipt": {"dispatched": true, "effect": "confirmed"}
        }),
    );
    assert_eq!(decode_action(&legacy_waited), Ok(None));

    // Non-action command whose `data` happens to carry string `receipt` still yields Ok(None).
    let unrelated_command = wrap_v1_envelope(
        0,
        json!({
            "receipt": "non-action text",
            "pending": ["unrelated"],
            "projection": 42,
            "dispatched": "not-a-bool",
            "operation_id": 99
        }),
    );
    assert_eq!(decode_action(&unrelated_command), Ok(None));

    // Nonzero exit and misleading text never alter a valid pending/unknown projection.
    let pending_unknown = br#"{
        "schema_version": "1",
        "exit_code": 6,
        "command_completed": false,
        "effect_verification": "not_asserted",
        "output": "confirmed",
        "diagnostics": "refused: stale_ref",
        "data": {
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "pending"
            }
        }
    }"#;
    let res = decode_ok_some(pending_unknown);
    assert_eq!(res.phase(), Phase::Pending);
    assert_eq!(res.dispatched(), None);
    assert!(res.may_have_dispatched());
    assert_eq!(res.effect(), None);
}

#[test]
fn unknown_effect_retains_raw_and_preserves_additive_metadata() {
    let bytes = serde_json::to_vec(&json!({
        "schema_version": "1",
        "exit_code": 0,
        "command_completed": true,
        "effect_verification": "not_asserted",
        "extra_envelope_meta": {"trace": 1},
        "data": {
            "extra_data_meta": true,
            "projection": {
                "dispatched": true,
                "operation_id": "op-42",
                "extra_projection_meta": "keep-ignored"
            },
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "dispatched": true,
                "effect": "future_custom_effect",
                "session_ref": "sess-9",
                "operation_id": "op-42",
                "action_id": "act-12",
                "take_id": "take-3",
                "snapshot_id": "snap-before",
                "readback_snapshot_id": "snap-after",
                "delivery": "by_script",
                "code": "custom_notice",
                "extra_action_meta": {"nested": [1, 2, 3]}
            }
        }
    }))
    .unwrap();

    let res = decode_ok_some(&bytes);
    assert_eq!(res.op(), ActionOp::Click);
    assert_eq!(res.phase(), Phase::Resolved);
    assert_eq!(res.dispatched(), Some(true));
    assert!(res.may_have_dispatched());
    assert_eq!(
        res.effect(),
        Some(&Effect::Unknown("future_custom_effect".to_owned()))
    );
    assert_eq!(
        res.effect().map(Effect::as_str),
        Some("future_custom_effect")
    );
    assert_eq!(res.session_ref(), Some("sess-9"));
    assert_eq!(res.operation_id(), Some("op-42"));
    assert_eq!(res.action_id(), Some("act-12"));
    assert_eq!(res.take_id(), Some("take-3"));
    assert_eq!(res.snapshot_id(), Some("snap-before"));
    assert_eq!(res.readback_snapshot_id(), Some("snap-after"));
    assert_eq!(res.delivery(), Some("by_script"));
    assert_eq!(res.code(), Some("custom_notice"));

    // Resolved with unverifiable effect and absent (unknown) dispatch is allowed.
    let unverifiable_unknown = wrap_v1_envelope(
        0,
        json!({
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "effect": "unverifiable"
            }
        }),
    );
    let res = decode_ok_some(&unverifiable_unknown);
    assert_eq!(res.phase(), Phase::Resolved);
    assert_eq!(res.dispatched(), None);
    assert!(res.may_have_dispatched());
    assert_eq!(res.effect(), Some(&Effect::Unverifiable));
}

#[test]
fn an_unconfirmed_wait_is_not_a_receipt() {
    let mut data = json!({"effect":"unverifiable", "dispatched":true, "action":{
        "schema":"footwork.action/1", "op":"click", "phase":"pending",
        "code":"result_unconfirmed", "dispatched":true
    }});
    let pending = decode_ok_some(&wrap_v1_envelope(6, data.clone()));
    assert_eq!(pending.effect(), None);
    assert!(pending.may_have_dispatched());
    data["receipt"] = json!({"effect":"unverifiable"});
    assert!(matches!(
        decode_action(&wrap_v1_envelope(6, data.clone())),
        Err(DecodeError::ConflictingEffect { .. })
    ));
    data["receipt"] = Value::Null;
    data["effect"] = json!("confirmed");
    assert!(matches!(
        decode_action(&wrap_v1_envelope(6, data)),
        Err(DecodeError::ConflictingEffect { .. })
    ));
}

#[test]
fn rejects_contradictory_false_success_and_action_invariants() {
    // Deliberate false confirmation for a known refusal (legacy data.dispatched=false).
    let false_confirm_from_refusal = wrap_v1_envelope(
        4,
        json!({
            "code": "stale_ref",
            "dispatched": false,
            "effect": "refused",
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "dispatched": true,
                "effect": "confirmed"
            }
        }),
    );
    assert!(matches!(
        decode_action(&false_confirm_from_refusal),
        Err(DecodeError::ContradictoryDispatch {
            source: "data.dispatched",
            legacy: Some(false),
            action: Some(true),
        })
    ));

    // Legacy data.effect disagrees with action.effect.
    let conflicting_data_effect = wrap_v1_envelope(
        0,
        json!({
            "effect": "refused",
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "dispatched": true,
                "effect": "confirmed"
            }
        }),
    );
    assert_eq!(
        decode_action(&conflicting_data_effect),
        Err(DecodeError::ConflictingEffect {
            source: "data.effect",
        })
    );

    // Legacy receipt effect disagrees with action effect.
    let conflicting_receipt_effect = wrap_v1_envelope(
        0,
        json!({
            "receipt": {
                "dispatched": true,
                "effect": "suspected_noop"
            },
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "dispatched": true,
                "effect": "confirmed"
            }
        }),
    );
    assert_eq!(
        decode_action(&conflicting_receipt_effect),
        Err(DecodeError::ConflictingEffect {
            source: "data.receipt.effect",
        })
    );

    // Receipt effect present while action is pending (no effect).
    let receipt_effect_on_pending = wrap_v1_envelope(
        0,
        json!({
            "receipt": {
                "dispatched": true,
                "effect": "confirmed"
            },
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "pending",
                "dispatched": true
            }
        }),
    );
    assert_eq!(
        decode_action(&receipt_effect_on_pending),
        Err(DecodeError::ConflictingEffect {
            source: "data.receipt.effect",
        })
    );

    // Confirmed with false or unknown dispatch.
    for dispatched in [json!(false), json!(null)] {
        let bytes = wrap_v1_envelope(
            0,
            json!({
                "action": {
                    "schema": "footwork.action/1",
                    "op": "click",
                    "phase": "resolved",
                    "dispatched": dispatched,
                    "effect": "confirmed"
                }
            }),
        );
        assert!(matches!(
            decode_action(&bytes),
            Err(DecodeError::ContradictoryAction(_))
        ));
    }
    let confirmed_absent_dispatch = wrap_v1_envelope(
        0,
        json!({
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "effect": "confirmed"
            }
        }),
    );
    assert!(matches!(
        decode_action(&confirmed_absent_dispatch),
        Err(DecodeError::ContradictoryAction(_))
    ));

    // Delivered with false dispatch.
    for action in [
        json!({
            "schema": "footwork.action/1",
            "op": "click",
            "phase": "refused",
            "dispatched": false,
            "effect": "refused",
            "delivery": "delivered"
        }),
        json!({
            "schema": "footwork.action/1",
            "op": "click",
            "phase": "pending",
            "dispatched": false,
            "delivery": "delivered"
        }),
        json!({
            "schema": "footwork.action/1",
            "op": "click",
            "phase": "replayed",
            "dispatched": false,
            "operation_id": "op-1",
            "delivery": "delivered"
        }),
    ] {
        let bytes = wrap_v1_envelope(0, json!({"action": action}));
        assert!(matches!(
            decode_action(&bytes),
            Err(DecodeError::ContradictoryAction(_))
        ));
    }

    // Refused invariants.
    for bad_refused in [
        json!({"schema": "footwork.action/1", "op": "click", "phase": "refused", "dispatched": true, "effect": "refused"}),
        json!({"schema": "footwork.action/1", "op": "click", "phase": "refused", "dispatched": null, "effect": "refused"}),
        json!({"schema": "footwork.action/1", "op": "click", "phase": "refused", "dispatched": false}),
        json!({"schema": "footwork.action/1", "op": "click", "phase": "refused", "dispatched": false, "effect": "confirmed"}),
        json!({"schema": "footwork.action/1", "op": "click", "phase": "refused", "dispatched": false, "effect": "custom"}),
    ] {
        let bytes = wrap_v1_envelope(4, json!({"action": bad_refused}));
        assert!(matches!(
            decode_action(&bytes),
            Err(DecodeError::ContradictoryAction(_))
        ));
    }

    // Resolved invariants.
    for bad_resolved in [
        json!({"schema": "footwork.action/1", "op": "click", "phase": "resolved", "dispatched": true}),
        json!({"schema": "footwork.action/1", "op": "click", "phase": "resolved", "dispatched": true, "effect": "refused"}),
        json!({"schema": "footwork.action/1", "op": "click", "phase": "resolved", "dispatched": false, "effect": "partial"}),
        json!({"schema": "footwork.action/1", "op": "click", "phase": "resolved", "dispatched": false, "effect": "custom"}),
    ] {
        let bytes = wrap_v1_envelope(0, json!({"action": bad_resolved}));
        assert!(matches!(
            decode_action(&bytes),
            Err(DecodeError::ContradictoryAction(_))
        ));
    }

    // Pending and replayed invariants.
    for bad_non_resolved in [
        json!({"schema": "footwork.action/1", "op": "click", "phase": "pending", "dispatched": true, "effect": "confirmed"}),
        json!({"schema": "footwork.action/1", "op": "click", "phase": "pending", "dispatched": null, "effect": "unverifiable"}),
        json!({"schema": "footwork.action/1", "op": "click", "phase": "replayed", "dispatched": true, "operation_id": "op-7", "effect": "confirmed"}),
        json!({"schema": "footwork.action/1", "op": "click", "phase": "replayed", "dispatched": true}),
        json!({"schema": "footwork.action/1", "op": "click", "phase": "replayed", "dispatched": true, "operation_id": null}),
    ] {
        let bytes = wrap_v1_envelope(0, json!({"action": bad_non_resolved}));
        assert!(matches!(
            decode_action(&bytes),
            Err(DecodeError::ContradictoryAction(_))
        ));
    }
}

#[test]
fn rejects_contradictory_legacy_dispatch_and_operation_ids() {
    // receipt.dispatched vs action.dispatched
    let receipt_mismatch = wrap_v1_envelope(
        0,
        json!({
            "receipt": {"dispatched": false, "effect": "partial"},
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "dispatched": true,
                "effect": "partial"
            }
        }),
    );
    assert!(matches!(
        decode_action(&receipt_mismatch),
        Err(DecodeError::ContradictoryDispatch {
            source: "data.receipt.dispatched",
            ..
        })
    ));

    // pending.dispatched=null vs action.dispatched=false (downgrading uncertainty to refusal)
    let pending_null_vs_false = wrap_v1_envelope(
        4,
        json!({
            "pending": {"op": "click", "dispatched": null},
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "refused",
                "dispatched": false,
                "effect": "refused"
            }
        }),
    );
    assert!(matches!(
        decode_action(&pending_null_vs_false),
        Err(DecodeError::ContradictoryDispatch {
            source: "data.pending.dispatched",
            legacy: None,
            action: Some(false),
        })
    ));

    // pending.dispatched=true vs action.dispatched=null
    let pending_true_vs_null = wrap_v1_envelope(
        0,
        json!({
            "pending": {"op": "click", "dispatched": true},
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "pending",
                "dispatched": null
            }
        }),
    );
    assert!(matches!(
        decode_action(&pending_true_vs_null),
        Err(DecodeError::ContradictoryDispatch {
            source: "data.pending.dispatched",
            legacy: Some(true),
            action: None,
        })
    ));

    // projection.dispatched vs action.dispatched
    let projection_mismatch = wrap_v1_envelope(
        0,
        json!({
            "operation_id": "op-7",
            "projection": {"dispatched": false, "operation_id": "op-7"},
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "replayed",
                "dispatched": true,
                "operation_id": "op-7"
            }
        }),
    );
    assert!(matches!(
        decode_action(&projection_mismatch),
        Err(DecodeError::ContradictoryDispatch {
            source: "data.projection.dispatched",
            legacy: Some(false),
            action: Some(true),
        })
    ));

    // Conflicting operation_id across data, receipt, pending, projection vs action.
    for (data, expected_source) in [
        (
            json!({
                "operation_id": "op-1",
                "action": {
                    "schema": "footwork.action/1",
                    "op": "click",
                    "phase": "replayed",
                    "dispatched": true,
                    "operation_id": "op-2"
                }
            }),
            "data.operation_id",
        ),
        (
            json!({
                "receipt": {"dispatched": true, "effect": "confirmed", "operation_id": "op-1"},
                "action": {
                    "schema": "footwork.action/1",
                    "op": "click",
                    "phase": "resolved",
                    "dispatched": true,
                    "effect": "confirmed",
                    "operation_id": "op-2"
                }
            }),
            "data.receipt.operation_id",
        ),
        (
            json!({
                "pending": {"dispatched": null, "operation_id": "op-1"},
                "action": {
                    "schema": "footwork.action/1",
                    "op": "click",
                    "phase": "pending",
                    "dispatched": null,
                    "operation_id": "op-2"
                }
            }),
            "data.pending.operation_id",
        ),
        (
            json!({
                "projection": {"dispatched": true, "operation_id": "op-1"},
                "action": {
                    "schema": "footwork.action/1",
                    "op": "click",
                    "phase": "replayed",
                    "dispatched": true,
                    "operation_id": "op-2"
                }
            }),
            "data.projection.operation_id",
        ),
        (
            json!({
                "operation_id": "op-1",
                "projection": {"dispatched": true, "operation_id": "op-2"},
                "action": {
                    "schema": "footwork.action/1",
                    "op": "click",
                    "phase": "resolved",
                    "dispatched": true,
                    "effect": "confirmed"
                }
            }),
            "data.projection.operation_id",
        ),
    ] {
        let bytes = wrap_v1_envelope(0, data);
        assert_eq!(
            decode_action(&bytes),
            Err(DecodeError::ConflictingOperationId {
                source: expected_source,
            })
        );
    }
}

#[test]
fn rejects_unsupported_versions_ops_phases_and_envelope_inconsistencies() {
    let bad_env_version = br#"{
        "schema_version": "2",
        "exit_code": 0,
        "command_completed": true,
        "effect_verification": "not_asserted",
        "data": null
    }"#;
    assert_eq!(
        decode_action(bad_env_version),
        Err(DecodeError::UnsupportedEnvelopeVersion("2".to_owned()))
    );

    let inconsistent_true = br#"{
        "schema_version": "1",
        "exit_code": 4,
        "command_completed": true,
        "effect_verification": "not_asserted",
        "data": null
    }"#;
    assert_eq!(
        decode_action(inconsistent_true),
        Err(DecodeError::InconsistentEnvelope {
            exit_code: 4,
            command_completed: true,
        })
    );

    let inconsistent_false = br#"{
        "schema_version": "1",
        "exit_code": 0,
        "command_completed": false,
        "effect_verification": "not_asserted",
        "data": null
    }"#;
    assert_eq!(
        decode_action(inconsistent_false),
        Err(DecodeError::InconsistentEnvelope {
            exit_code: 0,
            command_completed: false,
        })
    );

    let bad_effect_verification = br#"{
        "schema_version": "1",
        "exit_code": 0,
        "command_completed": true,
        "effect_verification": "verified",
        "data": null
    }"#;
    assert_eq!(
        decode_action(bad_effect_verification),
        Err(DecodeError::UnsupportedEffectVerification(
            "verified".to_owned()
        ))
    );

    let bad_action_schema = wrap_v1_envelope(
        0,
        json!({
            "action": {
                "schema": "footwork.action/2",
                "op": "click",
                "phase": "resolved",
                "dispatched": true,
                "effect": "confirmed"
            }
        }),
    );
    assert_eq!(
        decode_action(&bad_action_schema),
        Err(DecodeError::UnsupportedActionSchema(
            "footwork.action/2".to_owned()
        ))
    );

    let bad_op = wrap_v1_envelope(
        0,
        json!({
            "action": {
                "schema": "footwork.action/1",
                "op": "move",
                "phase": "resolved",
                "dispatched": true,
                "effect": "confirmed"
            }
        }),
    );
    assert_eq!(
        decode_action(&bad_op),
        Err(DecodeError::UnsupportedOperation("move".to_owned()))
    );

    let bad_phase = wrap_v1_envelope(
        0,
        json!({
            "action": {
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "completed",
                "dispatched": true,
                "effect": "confirmed"
            }
        }),
    );
    assert_eq!(
        decode_action(&bad_phase),
        Err(DecodeError::InvalidPhase("completed".to_owned()))
    );
}

#[test]
fn rejects_malformed_duplicate_known_fields_empty_strings_and_wrong_shapes() {
    // Malformed / truncated / trailing / invalid UTF-8.
    for raw in [
        b"" as &[u8],
        b"{",
        b"\xff\xfe",
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":null} trailing"#,
    ] {
        assert!(matches!(decode_action(raw), Err(DecodeError::InvalidJson(_))));
    }

    // Duplicate known & identity fields at envelope, data, action, and nested legacy levels.
    let duplicate_cases: &[&[u8]] = &[
        br#"{"schema_version":"1","schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":null}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":null,"data":null}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"dispatched":true,"dispatched":false,"action":{"schema":"footwork.action/1","op":"click","phase":"resolved","dispatched":true,"effect":"confirmed"}}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"action":{"schema":"footwork.action/1","op":"click","phase":"replayed","dispatched":true,"operation_id":"op-1","operation_id":"op-2"}}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"action":{"schema":"footwork.action/1","op":"click","phase":"resolved","dispatched":true,"effect":"confirmed","session_ref":"s1","session_ref":"s2"}}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"action":{"schema":"footwork.action/1","op":"click","phase":"resolved","dispatched":true,"effect":"confirmed","action_id":"a1","action_id":"a2"}}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"action":{"schema":"footwork.action/1","op":"click","phase":"resolved","dispatched":true,"effect":"confirmed","take_id":"t1","take_id":"t2"}}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"action":{"schema":"footwork.action/1","op":"click","phase":"resolved","dispatched":true,"effect":"confirmed","snapshot_id":"s1","snapshot_id":"s2"}}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"action":{"schema":"footwork.action/1","op":"click","phase":"resolved","dispatched":true,"effect":"confirmed","readback_snapshot_id":"r1","readback_snapshot_id":"r2"}}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"receipt":{"dispatched":true,"dispatched":false,"effect":"confirmed"},"action":{"schema":"footwork.action/1","op":"click","phase":"resolved","dispatched":true,"effect":"confirmed"}}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"pending":{"dispatched":null,"dispatched":true},"action":{"schema":"footwork.action/1","op":"click","phase":"pending","dispatched":null}}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"projection":{"operation_id":"op-1","operation_id":"op-2"},"action":{"schema":"footwork.action/1","op":"click","phase":"replayed","dispatched":true,"operation_id":"op-2"}}}"#,
    ];
    for raw in duplicate_cases {
        match decode_action(raw) {
            Err(DecodeError::InvalidJson(msg)) => {
                assert!(
                    msg.contains("duplicate field"),
                    "expected duplicate field error, got: {msg}"
                );
            }
            other => panic!("expected duplicate field InvalidJson error, got: {other:?}"),
        }
    }

    // Empty / whitespace-only strings on effect and all optional opaque string fields.
    for (field, expected_name) in [
        ("effect", "data.action.effect"),
        ("session_ref", "data.action.session_ref"),
        ("operation_id", "data.action.operation_id"),
        ("action_id", "data.action.action_id"),
        ("take_id", "data.action.take_id"),
        ("snapshot_id", "data.action.snapshot_id"),
        ("readback_snapshot_id", "data.action.readback_snapshot_id"),
        ("delivery", "data.action.delivery"),
        ("code", "data.action.code"),
    ] {
        for empty in ["", "   "] {
            let mut action = json!({
                "schema": "footwork.action/1",
                "op": "click",
                "phase": "resolved",
                "dispatched": true,
                "effect": "confirmed"
            });
            action
                .as_object_mut()
                .unwrap()
                .insert(field.to_owned(), json!(empty));
            let bytes = wrap_v1_envelope(0, json!({"action": action}));
            assert_eq!(
                decode_action(&bytes),
                Err(DecodeError::EmptyField(expected_name))
            );
        }
    }

    // Wrong JSON shapes at envelope, data, and action levels (including positional JSON arrays).
    let wrong_shape_raw: &[&[u8]] = &[
        b"[]",
        br#"["1",0,true,"not_asserted",null]"#,
        b"null",
        br#"{"schema_version":1,"exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":null}"#,
        br#"{"schema_version":"1","exit_code":0.0,"command_completed":true,"effect_verification":"not_asserted","data":null}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":"true","effect_verification":"not_asserted","data":null}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":[]}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":[null]}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":"ok"}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"action":"click"}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"action":[]}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"action":["footwork.action/1","click","resolved",true,"confirmed"]}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"action":{"schema":"footwork.action/1","op":"click","phase":"resolved","dispatched":"true","effect":"confirmed"}}}"#,
        br#"{"schema_version":"1","exit_code":0,"command_completed":true,"effect_verification":"not_asserted","data":{"action":{"schema":"footwork.action/1","op":"click","phase":"replayed","dispatched":true,"operation_id":7}}}"#,
    ];
    for raw in wrong_shape_raw {
        assert!(
            matches!(decode_action(raw), Err(DecodeError::InvalidJson(_))),
            "expected InvalidJson for wrong shape: {}",
            String::from_utf8_lossy(raw)
        );
    }

    // Wrong shapes on legacy sibling fields when `action` is present.
    let valid_action = json!({
        "schema": "footwork.action/1",
        "op": "click",
        "phase": "resolved",
        "dispatched": true,
        "effect": "confirmed"
    });
    for (data, expected_field) in [
        (
            json!({"dispatched": "true", "action": valid_action}),
            "data.dispatched",
        ),
        (json!({"effect": 1, "action": valid_action}), "data.effect"),
        (
            json!({"operation_id": 7, "action": valid_action}),
            "data.operation_id",
        ),
        (
            json!({"receipt": "bad", "action": valid_action}),
            "data.receipt",
        ),
        (
            json!({"receipt": {"dispatched": 1}, "action": valid_action}),
            "data.receipt.dispatched",
        ),
        (
            json!({"pending": [], "action": valid_action}),
            "data.pending",
        ),
        (
            json!({"projection": 42, "action": valid_action}),
            "data.projection",
        ),
    ] {
        let bytes = wrap_v1_envelope(0, data);
        assert_eq!(
            decode_action(&bytes),
            Err(DecodeError::InvalidShape(expected_field))
        );
    }
}

#[test]
fn all_eleven_action_ops_parse_display_and_decode_strictly() {
    let expected = [
        (ActionOp::Click, "click", "do click"),
        (ActionOp::Type, "type", "do type"),
        (ActionOp::Append, "append", "do append"),
        (ActionOp::Enter, "enter", "do enter"),
        (ActionOp::Scroll, "scroll", "do scroll"),
        (ActionOp::Hover, "hover", "do hover"),
        (ActionOp::Drag, "drag", "do drag"),
        (ActionOp::Key, "key", "do key"),
        (ActionOp::Hotkey, "hotkey", "do hotkey"),
        (ActionOp::Menu, "menu", "do menu"),
        (ActionOp::Navigate, "navigate", "do navigate"),
    ];
    assert_eq!(ActionOp::ALL.len(), expected.len());

    for (idx, (op, name, cmd_name)) in expected.into_iter().enumerate() {
        assert_eq!(ActionOp::ALL[idx], op);
        assert_eq!(op.as_str(), name);
        assert_eq!(op.to_string(), name);
        assert_eq!(op.do_command_name(), cmd_name);
        assert_eq!(ActionOp::parse(name), Some(op));

        // Resolved
        let resolved_bytes = wrap_v1_envelope(
            0,
            json!({
                "action": {
                    "schema": ACTION_SCHEMA_V1,
                    "op": name,
                    "phase": "resolved",
                    "dispatched": true,
                    "effect": "confirmed",
                    "snapshot_id": "snap-1",
                    "readback_snapshot_id": "snap-2"
                }
            }),
        );
        let resolved = decode_ok_some(&resolved_bytes);
        assert_eq!(resolved.op(), op);
        assert_eq!(resolved.phase(), Phase::Resolved);
        assert_eq!(resolved.dispatched(), Some(true));
        assert_eq!(resolved.effect(), Some(&Effect::Confirmed));

        // Refused
        let refused_bytes = wrap_v1_envelope(
            4,
            json!({
                "dispatched": false,
                "effect": "refused",
                "action": {
                    "schema": ACTION_SCHEMA_V1,
                    "op": name,
                    "phase": "refused",
                    "dispatched": false,
                    "effect": "refused",
                    "code": "stale_ref"
                }
            }),
        );
        let refused = decode_ok_some(&refused_bytes);
        assert_eq!(refused.op(), op);
        assert_eq!(refused.phase(), Phase::Refused);
        assert!(!refused.may_have_dispatched());

        // Pending
        let pending_bytes = wrap_v1_envelope(
            6,
            json!({
                "action": {
                    "schema": ACTION_SCHEMA_V1,
                    "op": name,
                    "phase": "pending",
                    "dispatched": null,
                    "code": "post_action_observation_unavailable"
                }
            }),
        );
        let pending = decode_ok_some(&pending_bytes);
        assert_eq!(pending.op(), op);
        assert_eq!(pending.phase(), Phase::Pending);
        assert!(pending.may_have_dispatched());

        // Replayed
        let replayed_bytes = wrap_v1_envelope(
            0,
            json!({
                "operation_id": "op-9",
                "action": {
                    "schema": ACTION_SCHEMA_V1,
                    "op": name,
                    "phase": "replayed",
                    "dispatched": true,
                    "operation_id": "op-9"
                }
            }),
        );
        let replayed = decode_ok_some(&replayed_bytes);
        assert_eq!(replayed.op(), op);
        assert_eq!(replayed.phase(), Phase::Replayed);
        assert_eq!(replayed.operation_id(), Some("op-9"));
    }

    for unsupported in ["move", "look", "invoke", "status", "CLICK", ""] {
        assert_eq!(ActionOp::parse(unsupported), None);
        let bad = wrap_v1_envelope(
            0,
            json!({
                "action": {
                    "schema": ACTION_SCHEMA_V1,
                    "op": unsupported,
                    "phase": "resolved",
                    "dispatched": true,
                    "effect": "confirmed"
                }
            }),
        );
        assert_eq!(
            decode_action(&bad),
            Err(DecodeError::UnsupportedOperation(unsupported.to_owned()))
        );
    }
}
