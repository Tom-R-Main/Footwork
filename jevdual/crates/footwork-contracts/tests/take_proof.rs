use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicU64, Ordering};

use footwork_contracts::{
    BINDING_SCHEMA_V1, ExternalRecorderBytes, ExternalRecorderFiles, GESTURE_SCHEMA_V1,
    MAX_JSONL_LINES, MAX_SIDECAR_BYTES, PROOF_FILES, ProofError, ProofVerifyOptions,
    TAKE_SCHEMA_V1, TakeProofBytes, verify_take_proof, verify_take_proof_bytes,
};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

const TAKE_ID: &str = "00000000-0000-4000-8000-000000000001";
const ACTION_ID: &str = "00000000-0000-4000-8000-000000000002";
const TARGET_ID: &str = "00000000-0000-4000-8000-000000000003";
const GESTURE_ID: &str = "00000000-0000-4000-8000-000000000004";
const ACTION2_ID: &str = "00000000-0000-4000-8000-000000000005";
const TARGET2_ID: &str = "00000000-0000-4000-8000-000000000006";
const GESTURE2_ID: &str = "00000000-0000-4000-8000-000000000007";

static NEXT_TEMP_ID: AtomicU64 = AtomicU64::new(1);

struct TempDirGuard {
    path: PathBuf,
}

impl TempDirGuard {
    fn new(tag: &str) -> Self {
        let base = fs::canonicalize(std::env::temp_dir()).expect("canonicalize temp_dir");
        let seq = NEXT_TEMP_ID.fetch_add(1, Ordering::Relaxed);
        let dir = base.join(format!(
            "footwork-proof-test-{tag}-{}-{seq}",
            std::process::id()
        ));
        fs::create_dir_all(&dir).expect("create temp test dir");
        Self { path: dir }
    }

    fn path(&self) -> &Path {
        &self.path
    }
}

impl Drop for TempDirGuard {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.path);
    }
}

fn sha256_hex(bytes: &[u8]) -> String {
    let digest = Sha256::digest(bytes);
    let mut out = String::with_capacity(64);
    for b in digest {
        use std::fmt::Write as _;
        let _ = write!(&mut out, "{b:02x}");
    }
    out
}

#[derive(Clone)]
struct ProofBundle {
    media_filename: String,
    media: Vec<u8>,
    capture: Vec<u8>,
    frames: Vec<u8>,
    session: Vec<u8>,
    gestures: Vec<u8>,
    events: Vec<u8>,
    binding: Vec<u8>,
}

impl ProofBundle {
    fn from_recorded_fixture() -> Self {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../tests/contract/recorded-take-v1.json");
        let raw = fs::read_to_string(&path)
            .unwrap_or_else(|e| panic!("failed to read {}: {e}", path.display()));
        let map: BTreeMap<String, String> =
            serde_json::from_str(&raw).expect("recorded-take-v1.json must parse");
        Self {
            media_filename: "take.mp4".to_owned(),
            media: map["take.mp4"].as_bytes().to_vec(),
            capture: map["take.capture.json"].as_bytes().to_vec(),
            frames: map["take.frames.json"].as_bytes().to_vec(),
            session: map["session.jsonl"].as_bytes().to_vec(),
            gestures: map["pointer-gestures.jsonl"].as_bytes().to_vec(),
            events: map["take-events.jsonl"].as_bytes().to_vec(),
            binding: map["take-binding.json"].as_bytes().to_vec(),
        }
    }

    fn rehash_binding(&mut self) {
        let mut doc: Value = serde_json::from_slice(&self.binding).expect("binding json");
        let obj = doc.as_object_mut().expect("binding object");
        obj.insert("media_sha256".into(), json!(sha256_hex(&self.media)));
        obj.insert("capture_sha256".into(), json!(sha256_hex(&self.capture)));
        obj.insert("frames_sha256".into(), json!(sha256_hex(&self.frames)));
        obj.insert("session_sha256".into(), json!(sha256_hex(&self.session)));
        obj.insert("gestures_sha256".into(), json!(sha256_hex(&self.gestures)));
        obj.insert("events_sha256".into(), json!(sha256_hex(&self.events)));
        let mut encoded = serde_json::to_vec_pretty(&doc).expect("encode binding");
        encoded.push(b'\n');
        self.binding = encoded;
    }

    fn as_proof_bytes(&self) -> TakeProofBytes<'_> {
        TakeProofBytes {
            binding: &self.binding,
            session: &self.session,
            gestures: &self.gestures,
            events: &self.events,
        }
    }

    fn as_external_bytes(&self) -> ExternalRecorderBytes<'_> {
        ExternalRecorderBytes {
            media_filename: &self.media_filename,
            media: &self.media,
            capture: &self.capture,
            frames: &self.frames,
        }
    }

    fn write_to_disk(&self, root: &Path) -> (PathBuf, ExternalRecorderFiles) {
        let export_dir = root.join("export");
        fs::create_dir(&export_dir).expect("create export dir");
        fs::write(export_dir.join("session.jsonl"), &self.session).expect("write session");
        fs::write(export_dir.join("pointer-gestures.jsonl"), &self.gestures)
            .expect("write gestures");
        fs::write(export_dir.join("take-events.jsonl"), &self.events).expect("write events");
        fs::write(export_dir.join("take-binding.json"), &self.binding).expect("write binding");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&export_dir, fs::Permissions::from_mode(0o700))
                .expect("chmod export dir");
            for name in PROOF_FILES {
                fs::set_permissions(export_dir.join(name), fs::Permissions::from_mode(0o600))
                    .expect("chmod proof file");
            }
        }

        let rec_dir = root.join("rec");
        fs::create_dir(&rec_dir).expect("create rec dir");
        let media = rec_dir.join(&self.media_filename);
        let capture = rec_dir.join("take.capture.json");
        let frames = rec_dir.join("take.frames.json");
        fs::write(&media, &self.media).expect("write media");
        fs::write(&capture, &self.capture).expect("write capture");
        fs::write(&frames, &self.frames).expect("write frames");

        (
            export_dir,
            ExternalRecorderFiles {
                media,
                capture,
                frames,
            },
        )
    }
}

fn jsonl_bytes(rows: &[Value]) -> Vec<u8> {
    let mut out = Vec::new();
    for row in rows {
        out.extend(serde_json::to_vec(row).expect("serialize row"));
        out.push(b'\n');
    }
    out
}

fn parse_jsonl(bytes: &[u8]) -> Vec<Value> {
    std::str::from_utf8(bytes)
        .expect("utf8")
        .lines()
        .map(|l| serde_json::from_str(l).expect("json line"))
        .collect()
}

fn snapshot_dir(dir: &Path) -> BTreeMap<String, Vec<u8>> {
    let mut out = BTreeMap::new();
    for entry in fs::read_dir(dir).expect("read_dir") {
        let entry = entry.expect("dir entry");
        let name = entry.file_name().to_string_lossy().into_owned();
        let bytes = fs::read(entry.path()).expect("read file");
        out.insert(name, bytes);
    }
    out
}

fn make_drag_bundle(clean_release: bool, arrival: &str) -> ProofBundle {
    let start_ns = 1_000_000_000i64;
    let act_start = 1_100_000_000i64;
    let down_ns = 1_200_000_000i64;
    let drag_ns = 1_300_000_000i64;
    let up_ns = 1_400_000_000i64;
    let act_end = 1_500_000_000i64;
    let end_ns = 1_600_000_000i64;

    let events = jsonl_bytes(&[
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "take_start",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.0, "host_ns": start_ns,
            "uncertainty_ns": 0, "basis": "performance_start", "profile": "efficient"
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "action_start",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.1, "host_ns": act_start,
            "uncertainty_ns": 0, "action_id": ACTION_ID, "target": TARGET_ID, "command": "drag"
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "release",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.4, "host_ns": up_ns,
            "uncertainty_ns": 0, "action_id": ACTION_ID, "target": TARGET_ID,
            "gesture_id": GESTURE_ID, "kind": "drag", "completeness": "complete",
            "status": if clean_release { "clean" } else { "uncertain" }
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": arrival,
            "clock": "CLOCK_MONOTONIC", "t_s": 0.4, "host_ns": up_ns,
            "uncertainty_ns": 0, "action_id": ACTION_ID, "target": TARGET_ID,
            "gesture_id": GESTURE_ID, "kind": "drag", "completeness": "complete"
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "action_end",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.5, "host_ns": act_end,
            "uncertainty_ns": 0, "action_id": ACTION_ID, "target": TARGET_ID,
            "status": "returned", "dispatched": true, "application_effect": "confirmed",
            "gesture_count": 1, "exit_code": 0
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "take_end",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.6, "host_ns": end_ns,
            "uncertainty_ns": 0, "basis": "performance_end", "pending": false, "interrupted": false
        }),
    ]);

    let gestures = jsonl_bytes(&[json!({
        "schema": GESTURE_SCHEMA_V1,
        "gesture_id": GESTURE_ID,
        "take": TAKE_ID,
        "action_id": ACTION_ID,
        "label": TARGET_ID,
        "clock": "CLOCK_MONOTONIC",
        "timestamp_unit": "ns",
        "kind": "drag",
        "outcome": if clean_release { "dropped" } else { "button_may_be_down" },
        "completeness": "complete",
        "geometry_complete": true,
        "backing_scale": 2,
        "recording_started_ns": down_ns,
        "final_measured_ns": up_ns,
        "claim_kept": !clean_release,
        "extra_release": false,
        "posted_samples": [
            {"t_ns": down_ns, "post_returned_ns": down_ns, "x": 100, "y": 100, "event": "down", "backing_scale": 2},
            {"t_ns": drag_ns, "post_returned_ns": drag_ns, "x": 150, "y": 100, "event": "drag", "backing_scale": 2},
            {"t_ns": up_ns, "post_returned_ns": up_ns, "x": 200, "y": 100, "event": "up", "backing_scale": 2}
        ]
    })]);

    let session = jsonl_bytes(&[
        json!({"t": 0.0, "step": 0, "kind": "start"}),
        json!({"t": 0.2, "step": 1, "kind": "do", "take": TAKE_ID, "action_id": ACTION_ID, "dispatched": true}),
        json!({"t": 0.3, "step": 1, "kind": "receipt", "take": TAKE_ID, "action_id": ACTION_ID, "effect": "confirmed", "dispatched": true}),
    ]);

    let media = b"synthetic-media-bytes".to_vec();
    let capture = serde_json::to_vec(&json!({
        "version": 1,
        "target": {"bundle_id": "com.example.test", "window_id": 42},
        "cursor": {"value": true, "source": "effective"},
        "canvas": {"value": {"width": 1280, "height": 720}, "source": "effective"},
        "scale": {"value": 2, "source": "media"},
        "fps": {"value": {"num": 30, "den": 1}, "source": "effective"},
        "encoder": {"value": "h264", "source": "media"},
        "profile": {"value": "High", "source": "effective"},
        "audio_source": {"value": "silent", "source": "effective"},
        "refresh_hz": {"value": 60, "source": "effective"},
        "path": "nested/clip.mp4",
        "start_wall_unix_ns": 10,
        "stop_wall_unix_ns": 20,
        "stop_reason": "requested",
        "launch_mode": {"mode": "product"},
        "capture_stop_host_ticks": 1_700_000_000i64
    }))
    .expect("capture json");
    let frames = serde_json::to_vec(&json!({
        "version": 1,
        "timescale": 600,
        "timebase": {"num": 1, "den": 1},
        "clock_pairs": [{"host_ticks": 900_000_000i64, "wall_unix_ns": 10}],
        "rows": [
            {"index": 0, "pts": 0, "display_host_ticks": 900_000_000i64},
            {"index": 1, "pts": 20, "display_host_ticks": 1_650_000_000i64}
        ]
    }))
    .expect("frames json");

    let mut bundle = ProofBundle {
        media_filename: "clip.mp4".to_owned(),
        media,
        capture,
        frames,
        session,
        gestures,
        events,
        binding: serde_json::to_vec(&json!({
            "schema": BINDING_SCHEMA_V1,
            "take": TAKE_ID,
            "clock": "CLOCK_MONOTONIC",
            "window_id": 42,
            "window": [0, 0, 800, 600],
            "content": [0, 20, 800, 580],
            "media_sha256": "0".repeat(64),
            "capture_sha256": "0".repeat(64),
            "frames_sha256": "0".repeat(64),
            "session_sha256": "0".repeat(64),
            "gestures_sha256": "0".repeat(64),
            "events_sha256": "0".repeat(64)
        }))
        .expect("binding json"),
    };
    bundle.rehash_binding();
    bundle
}

#[test]
fn recorded_take_v1_fixture_verifies_in_memory_and_on_disk_without_mutation() {
    let bundle = ProofBundle::from_recorded_fixture();

    let mem_only =
        verify_take_proof_bytes(&bundle.as_proof_bytes(), None).expect("proof bytes verify");
    assert!(mem_only.structural_only);
    assert!(!mem_only.external_recorder_verified);
    assert_eq!(mem_only.take_id, TAKE_ID);
    assert_eq!(mem_only.clock, "CLOCK_UPTIME_RAW");
    assert_eq!(mem_only.window_id, 776_858);
    assert_eq!(mem_only.window, [100.0, 80.0, 960.0, 540.0]);
    assert_eq!(mem_only.content, [100.0, 100.0, 960.0, 520.0]);
    assert_eq!(mem_only.take_start_ns, 1_050_000_000);
    assert_eq!(mem_only.take_end_ns, 2_200_000_000);
    assert_eq!(mem_only.action_count, 1);
    assert_eq!(mem_only.interrupted_action_count, 0);
    assert_eq!(mem_only.gesture_count, 1);
    assert_eq!(mem_only.unassessed_gesture_count, 0);
    assert_eq!(mem_only.session_line_count, 4);
    assert_eq!(mem_only.event_line_count, 6);

    let mem_ext =
        verify_take_proof_bytes(&bundle.as_proof_bytes(), Some(&bundle.as_external_bytes()))
            .expect("proof bytes + external verify");
    assert!(mem_ext.structural_only);
    assert!(mem_ext.external_recorder_verified);
    assert_eq!(mem_ext.hashes, mem_only.hashes);

    let tmp = TempDirGuard::new("fixture-disk");
    let (export_dir, ext_files) = bundle.write_to_disk(tmp.path());
    let before = snapshot_dir(&export_dir);

    let disk_only = verify_take_proof(&export_dir, &ProofVerifyOptions::default())
        .expect("disk verify without external");
    assert!(disk_only.structural_only);
    assert!(!disk_only.external_recorder_verified);
    assert_eq!(snapshot_dir(&export_dir), before);

    let disk_ext = verify_take_proof(
        &export_dir,
        &ProofVerifyOptions {
            require_private_permissions: true,
            external_recorder: Some(ext_files),
        },
    )
    .expect("disk verify with external");
    assert!(disk_ext.structural_only);
    assert!(disk_ext.external_recorder_verified);
    assert_eq!(snapshot_dir(&export_dir), before);
}

#[test]
fn synthetic_monotonic_multi_action_capture_dwell_and_optional_features_verify() {
    let start_ns = 1_000_000_000i64;
    let events = jsonl_bytes(&[
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "take_start",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.0, "host_ns": start_ns,
            "uncertainty_ns": 0, "basis": "performance_start", "profile": "efficient"
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "action_start",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.1, "host_ns": start_ns + 100_000_000,
            "uncertainty_ns": 0, "action_id": ACTION_ID, "target": TARGET_ID, "command": "do"
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "pointer_arrived",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.2, "host_ns": start_ns + 200_000_000,
            "uncertainty_ns": 100, "action_id": ACTION_ID, "target": TARGET_ID,
            "gesture_id": GESTURE_ID, "kind": "approach", "completeness": "complete"
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "action_end",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.4, "host_ns": start_ns + 400_000_000,
            "uncertainty_ns": 0, "action_id": ACTION_ID, "target": TARGET_ID,
            "status": "returned", "dispatched": true, "application_effect": "confirmed",
            "gesture_count": 1, "exit_code": 0
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "action_start",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.5, "host_ns": start_ns + 500_000_000,
            "uncertainty_ns": 0, "action_id": ACTION2_ID, "target": TARGET2_ID, "command": "do"
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "gesture_unassessed",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.6, "host_ns": start_ns + 600_000_000,
            "uncertainty_ns": 0, "action_id": ACTION2_ID, "target": TARGET2_ID,
            "gesture_id": GESTURE2_ID, "kind": "approach", "completeness": "unavailable_sdk_samples"
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "action_end",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.7, "host_ns": start_ns + 700_000_000,
            "uncertainty_ns": 0, "action_id": ACTION2_ID, "target": TARGET2_ID,
            "status": "interrupted", "dispatched": null, "application_effect": "unassessed",
            "gesture_count": 1, "exit_code": null
        }),
        json!({
            "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "take_end",
            "clock": "CLOCK_MONOTONIC", "t_s": 0.8, "host_ns": start_ns + 800_000_000,
            "uncertainty_ns": 0, "basis": "performance_end", "pending": false, "interrupted": true
        }),
    ]);

    let gestures = jsonl_bytes(&[
        json!({
            "schema": GESTURE_SCHEMA_V1, "gesture_id": GESTURE_ID, "take": TAKE_ID,
            "action_id": ACTION_ID, "label": TARGET_ID, "clock": "CLOCK_MONOTONIC",
            "timestamp_unit": "ns", "kind": "approach", "outcome": "arrived",
            "completeness": "complete", "geometry_complete": true, "backing_scale": 2.0,
            "recording_started_ns": start_ns + 110_000_000,
            "final_measured_ns": start_ns + 210_000_000,
            "space": "global_screen_points",
            "planned_samples": [{"t_ns": 0, "x": 10.0, "y": 20.0}, {"t_ns": 8_333_333, "x": 12.0, "y": 20.0}],
            "posted_samples": [
                {"t_ns": start_ns + 120_000_000, "post_returned_ns": start_ns + 120_500_000, "x": 10.0, "y": 20.0, "event": "move", "backing_scale": 2.0}
            ],
            "dwell": {
                "capture_fps": 30.0,
                "base_dwell_s": 0.06,
                "minimum_frames": 3,
                "planned_s": 0.1,
                "actual_s": 0.104,
                "start_ns": start_ns + 210_000_000,
                "end_ns": start_ns + 314_000_000
            },
            "planning": {
                "profile": "efficient",
                "timing": "FITTS",
                "planner": "cua_driver.plan_cursor_move",
                "planner_version": "0.1.0+footwork.1",
                "seed": "glide|42|10,20|30.5,-4.25|approach",
                "reduced_motion": false,
                "planner_target_known": true,
                "arcs_rejected": [{"arc": 0.18}]
            }
        }),
        json!({
            "schema": GESTURE_SCHEMA_V1, "gesture_id": GESTURE2_ID, "take": TAKE_ID,
            "action_id": ACTION2_ID, "label": TARGET2_ID, "clock": "CLOCK_MONOTONIC",
            "timestamp_unit": "ns", "kind": "approach", "outcome": "aborted:stop_requested",
            "completeness": "unavailable_sdk_samples", "geometry_complete": false, "backing_scale": null,
            "posted_samples": null,
            "metadata_error": "TimeoutError",
            "post_errors": [{"t_ns": start_ns + 550_000_000, "x": 10, "y": 20, "event": "move", "error": "RuntimeError"}],
            "causes": ["interrupted"]
        }),
    ]);

    let session = jsonl_bytes(&[
        json!({"t": 0.0, "step": 0, "kind": "observation", "coverage": {"omitted": {"elements_incomplete": 2}}}),
        json!({"t": 0.1, "step": 1, "kind": "do", "take": TAKE_ID, "action_id": ACTION_ID, "dispatched": true, "driver_effect": "pressed"}),
        json!({"t": 0.2, "step": 1, "kind": "receipt", "take": TAKE_ID, "action_id": ACTION_ID, "effect": "refused", "dispatched": false, "refused": "outside_window"}),
        json!({"t": 0.5, "step": 2, "kind": "attempted_action", "take": TAKE_ID, "action_id": ACTION2_ID, "dispatched": "unknown", "coverage": {"omitted": {"elements_incomplete": true}}}),
        json!({"t": 0.6, "kind": "projection_repair"}),
        json!({"t": 0.7, "kind": "stopped"}),
        json!({"t": 0.8, "step": 2, "kind": "done", "take": TAKE_ID, "band": null}),
    ]);

    let mut bundle = ProofBundle::from_recorded_fixture();
    bundle.events = events;
    bundle.gestures = gestures;
    bundle.session = session;
    let mut binding_doc: Value = serde_json::from_slice(&bundle.binding).unwrap();
    binding_doc["clock"] = json!("CLOCK_MONOTONIC");
    bundle.binding = serde_json::to_vec(&binding_doc).unwrap();
    bundle.rehash_binding();

    let verified = verify_take_proof_bytes(&bundle.as_proof_bytes(), None)
        .expect("monotonic multi-action bundle verifies");
    assert!(verified.structural_only);
    assert_eq!(verified.clock, "CLOCK_MONOTONIC");
    assert_eq!(verified.action_count, 2);
    assert_eq!(verified.interrupted_action_count, 1);
    assert_eq!(verified.gesture_count, 2);
    assert_eq!(verified.unassessed_gesture_count, 1);
    assert_eq!(verified.session_line_count, 7);
    assert_eq!(verified.event_line_count, 8);

    // Empty session.jsonl is also valid when binding hash matches empty bytes.
    bundle.session = Vec::new();
    bundle.rehash_binding();
    let empty_sess = verify_take_proof_bytes(&bundle.as_proof_bytes(), None)
        .expect("empty session.jsonl verifies");
    assert_eq!(empty_sess.session_line_count, 0);
}

#[test]
fn one_byte_tamper_in_any_proof_or_recorder_file_is_rejected() {
    for target in [
        "session.jsonl",
        "pointer-gestures.jsonl",
        "take-events.jsonl",
        "take-binding.json",
        "media",
        "capture.json",
        "frames.json",
    ] {
        let mut bundle = ProofBundle::from_recorded_fixture();
        let bytes = match target {
            "session.jsonl" => &mut bundle.session,
            "pointer-gestures.jsonl" => &mut bundle.gestures,
            "take-events.jsonl" => &mut bundle.events,
            "take-binding.json" => &mut bundle.binding,
            "media" => &mut bundle.media,
            "capture.json" => &mut bundle.capture,
            "frames.json" => &mut bundle.frames,
            _ => unreachable!(),
        };
        // Flip one byte in the middle (or first byte) so content definitely changes.
        let idx = bytes.len() / 2;
        bytes[idx] ^= 0x01;

        let err =
            verify_take_proof_bytes(&bundle.as_proof_bytes(), Some(&bundle.as_external_bytes()))
                .expect_err(&format!("1-byte tamper in {target} must fail"));
        if target != "take-binding.json" {
            assert_eq!(err, ProofError::HashMismatch { file: target });
        } else {
            assert!(matches!(
                err,
                ProofError::InvalidUtf8 { .. }
                    | ProofError::InvalidJson { .. }
                    | ProofError::InvalidBinding { .. }
                    | ProofError::HashMismatch { .. }
            ));
        }
    }
}

#[test]
fn swapped_sidecars_and_recorder_mismatches_are_rejected() {
    // Swapped capture and frames bytes (without re-hashing -> HashMismatch).
    let mut swapped = ProofBundle::from_recorded_fixture();
    std::mem::swap(&mut swapped.capture, &mut swapped.frames);
    let err = verify_take_proof_bytes(
        &swapped.as_proof_bytes(),
        Some(&swapped.as_external_bytes()),
    )
    .expect_err("swapped sidecars must fail");
    assert_eq!(err.kind(), "hash_mismatch");

    // Wrong window_id (even with re-hashed binding!).
    let mut wrong_win = ProofBundle::from_recorded_fixture();
    let mut cap: Value = serde_json::from_slice(&wrong_win.capture).unwrap();
    cap["target"]["window_id"] = json!(999_999);
    wrong_win.capture = serde_json::to_vec(&cap).unwrap();
    wrong_win.rehash_binding();
    let err = verify_take_proof_bytes(
        &wrong_win.as_proof_bytes(),
        Some(&wrong_win.as_external_bytes()),
    )
    .expect_err("wrong window_id must fail");
    assert_eq!(err.kind(), "invalid_capture_record");

    // Wrong media filename basename (re-hashed).
    let mut wrong_media_name = ProofBundle::from_recorded_fixture();
    let mut cap: Value = serde_json::from_slice(&wrong_media_name.capture).unwrap();
    cap["path"] = json!("job/other.mp4");
    wrong_media_name.capture = serde_json::to_vec(&cap).unwrap();
    wrong_media_name.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(
            &wrong_media_name.as_proof_bytes(),
            Some(&wrong_media_name.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_capture_record"
    );

    // Unfinalized capture: finalize_error set.
    let mut unfinalized = ProofBundle::from_recorded_fixture();
    let mut cap: Value = serde_json::from_slice(&unfinalized.capture).unwrap();
    cap["finalize_error"] = json!({"code": "internal"});
    unfinalized.capture = serde_json::to_vec(&cap).unwrap();
    unfinalized.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(
            &unfinalized.as_proof_bytes(),
            Some(&unfinalized.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_capture_record"
    );

    // Unobserved scale (`source: "requested"` instead of `effective`/`media`).
    let mut unobs = ProofBundle::from_recorded_fixture();
    let mut cap: Value = serde_json::from_slice(&unobs.capture).unwrap();
    cap["scale"]["source"] = json!("requested");
    unobs.capture = serde_json::to_vec(&cap).unwrap();
    unobs.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&unobs.as_proof_bytes(), Some(&unobs.as_external_bytes()))
            .unwrap_err()
            .kind(),
        "invalid_capture_record"
    );

    // stop_reason != "requested".
    let mut target_lost = ProofBundle::from_recorded_fixture();
    let mut cap: Value = serde_json::from_slice(&target_lost.capture).unwrap();
    cap["stop_reason"] = json!("target_lost");
    target_lost.capture = serde_json::to_vec(&cap).unwrap();
    target_lost.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(
            &target_lost.as_proof_bytes(),
            Some(&target_lost.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_capture_record"
    );
}

#[test]
fn frames_discontinuous_clock_early_stop_late_first_frame_and_u128_rounding() {
    // Non-monotonic display_host_ticks (backwards clock).
    let mut backwards = ProofBundle::from_recorded_fixture();
    let mut frames: Value = serde_json::from_slice(&backwards.frames).unwrap();
    frames["rows"][2]["display_host_ticks"] = json!(24_000_000);
    backwards.frames = serde_json::to_vec(&frames).unwrap();
    backwards.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(
            &backwards.as_proof_bytes(),
            Some(&backwards.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_frames"
    );

    // Non-increasing frame index.
    let mut dup_idx = ProofBundle::from_recorded_fixture();
    let mut frames: Value = serde_json::from_slice(&dup_idx.frames).unwrap();
    frames["rows"][1]["index"] = json!(0);
    dup_idx.frames = serde_json::to_vec(&frames).unwrap();
    dup_idx.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(
            &dup_idx.as_proof_bytes(),
            Some(&dup_idx.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_frames"
    );

    // Late first frame: first_ns > take_start_ns (1_050_000_000).
    // With num=125, den=3: 25_200_001 * 125 / 3 = 1_050_000_041.666 -> ceil = 1_050_000_042 > 1_050_000_000.
    let mut late_first = ProofBundle::from_recorded_fixture();
    let mut frames: Value = serde_json::from_slice(&late_first.frames).unwrap();
    frames["rows"] = json!([
        {"index": 0, "pts": 0, "display_host_ticks": 25_200_001},
        {"index": 1, "pts": 1, "display_host_ticks": 71_200_000}
    ]);
    late_first.frames = serde_json::to_vec(&frames).unwrap();
    late_first.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(
            &late_first.as_proof_bytes(),
            Some(&late_first.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_frames"
    );

    // Early capture stop: capture_stop_host_ticks < last row display_host_ticks.
    let mut stop_before_last = ProofBundle::from_recorded_fixture();
    let mut cap: Value = serde_json::from_slice(&stop_before_last.capture).unwrap();
    cap["capture_stop_host_ticks"] = json!(70_000_000);
    stop_before_last.capture = serde_json::to_vec(&cap).unwrap();
    stop_before_last.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(
            &stop_before_last.as_proof_bytes(),
            Some(&stop_before_last.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_frames"
    );

    // Early stop before take_end_ns (2_200_000_000): with 125/3, 52_799_999 * 125 // 3 = 2_199_999_958 < 2_200_000_000.
    let mut early_stop = ProofBundle::from_recorded_fixture();
    let mut cap: Value = serde_json::from_slice(&early_stop.capture).unwrap();
    cap["capture_stop_host_ticks"] = json!(52_799_999);
    early_stop.capture = serde_json::to_vec(&cap).unwrap();
    let mut frames: Value = serde_json::from_slice(&early_stop.frames).unwrap();
    frames["rows"] = json!([
        {"index": 0, "pts": 0, "display_host_ticks": 24_000_000},
        {"index": 1, "pts": 1, "display_host_ticks": 52_799_999}
    ]);
    early_stop.frames = serde_json::to_vec(&frames).unwrap();
    early_stop.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(
            &early_stop.as_proof_bytes(),
            Some(&early_stop.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_frames"
    );

    // Exact ceiling/floor boundary test with fractional timebase num=125, den=3:
    // take_start_ns = 1_050_000_000 -> exact ticks = 25_200_000 (25_200_000 * 125 / 3 = 1_050_000_000).
    // take_end_ns = 2_200_000_000 -> exact ticks = 52_800_000 (52_800_000 * 125 / 3 = 2_200_000_000).
    // Verify exact boundary passes while 1 tick inside fails!
    let mut exact = ProofBundle::from_recorded_fixture();
    let mut cap: Value = serde_json::from_slice(&exact.capture).unwrap();
    cap["capture_stop_host_ticks"] = json!(52_800_000);
    exact.capture = serde_json::to_vec(&cap).unwrap();
    let mut frames: Value = serde_json::from_slice(&exact.frames).unwrap();
    frames["rows"] = json!([
        {"index": 0, "pts": 0, "display_host_ticks": 25_200_000},
        {"index": 1, "pts": 1, "display_host_ticks": 52_800_000}
    ]);
    exact.frames = serde_json::to_vec(&frames).unwrap();
    exact.rehash_binding();
    verify_take_proof_bytes(&exact.as_proof_bytes(), Some(&exact.as_external_bytes()))
        .expect("exact ceiling/floor boundary must pass");
}

#[test]
fn missing_unassessed_gesture_and_drag_release_mismatches_are_rejected() {
    // Clean drag with clean release verifies.
    let clean_drag = make_drag_bundle(true, "pointer_arrived");
    verify_take_proof_bytes(
        &clean_drag.as_proof_bytes(),
        Some(&clean_drag.as_external_bytes()),
    )
    .expect("clean drag verifies");

    // Uncertain drag assessed as gesture_unassessed verifies.
    let unassessed_drag = make_drag_bundle(false, "gesture_unassessed");
    let verified = verify_take_proof_bytes(
        &unassessed_drag.as_proof_bytes(),
        Some(&unassessed_drag.as_external_bytes()),
    )
    .expect("unassessed uncertain drag verifies");
    assert_eq!(verified.unassessed_gesture_count, 1);

    // Drag missing release row in ledger -> rejected!
    let mut missing_release = make_drag_bundle(true, "pointer_arrived");
    let mut evs = parse_jsonl(&missing_release.events);
    evs.retain(|r| r["what"] != "release");
    missing_release.events = jsonl_bytes(&evs);
    missing_release.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&missing_release.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    // Drag with uncertain release claiming pointer_arrived -> rejected!
    let bad_arrival = make_drag_bundle(false, "pointer_arrived");
    assert_eq!(
        verify_take_proof_bytes(&bad_arrival.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    // Drag claiming clean release while gesture has claim_kept=true -> rejected!
    let mut mismatch_release = make_drag_bundle(true, "pointer_arrived");
    let mut gs = parse_jsonl(&mismatch_release.gestures);
    gs[0]["claim_kept"] = json!(true);
    mismatch_release.gestures = jsonl_bytes(&gs);
    mismatch_release.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&mismatch_release.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    // Drag claiming clean release while missing "up" post -> rejected!
    let mut missing_up = make_drag_bundle(true, "pointer_arrived");
    let mut gs = parse_jsonl(&missing_up.gestures);
    gs[0]["posted_samples"].as_array_mut().unwrap().pop();
    missing_up.gestures = jsonl_bytes(&gs);
    missing_up.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&missing_up.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    // Assessed gesture in ledger missing from pointer-gestures.jsonl -> rejected!
    let mut missing_gesture = ProofBundle::from_recorded_fixture();
    missing_gesture.gestures = Vec::new();
    missing_gesture.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&missing_gesture.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "file_size_out_of_bounds"
    );

    // Extra unassessed gesture in pointer-gestures.jsonl -> rejected!
    let mut extra_gesture = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&extra_gesture.gestures);
    let mut second = gs[0].clone();
    second["gesture_id"] = json!(GESTURE2_ID);
    gs.push(second);
    extra_gesture.gestures = jsonl_bytes(&gs);
    extra_gesture.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&extra_gesture.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    // Ledger release referencing an unassessed gesture -> rejected!
    let mut orphan_release = make_drag_bundle(true, "pointer_arrived");
    let mut evs = parse_jsonl(&orphan_release.events);
    evs.retain(|r| r["what"] != "pointer_arrived");
    evs[3]["gesture_count"] = json!(0);
    orphan_release.events = jsonl_bytes(&evs);
    orphan_release.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&orphan_release.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_ledger"
    );
}

#[test]
fn truncated_interrupted_duplicate_keys_and_non_monotonic_inputs_are_rejected() {
    // Missing trailing newline (interrupted/truncated write).
    let mut no_newline = ProofBundle::from_recorded_fixture();
    no_newline.events.pop();
    no_newline.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&no_newline.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_jsonl"
    );

    // Unclosed action (interrupted ledger write before action_end).
    let mut unclosed = ProofBundle::from_recorded_fixture();
    let mut evs = parse_jsonl(&unclosed.events);
    evs.retain(|r| r["what"] != "action_end");
    unclosed.events = jsonl_bytes(&evs);
    unclosed.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&unclosed.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_ledger"
    );

    // Missing take_end (open take).
    let mut open_take = ProofBundle::from_recorded_fixture();
    let mut evs = parse_jsonl(&open_take.events);
    evs.pop();
    open_take.events = jsonl_bytes(&evs);
    open_take.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&open_take.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_ledger"
    );

    // Non-monotonic ledger host_ns.
    let mut non_mono_ledger = ProofBundle::from_recorded_fixture();
    let mut evs = parse_jsonl(&non_mono_ledger.events);
    evs[3]["host_ns"] = json!(1_700_000_000);
    evs[3]["t_s"] = json!((1_700_000_000i64 - 1_050_000_000i64) as f64 / 1e9);
    non_mono_ledger.events = jsonl_bytes(&evs);
    non_mono_ledger.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&non_mono_ledger.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_ledger"
    );

    // Discontinuous t_s in ledger (host_ns/t_s mismatch).
    let mut bad_ts = ProofBundle::from_recorded_fixture();
    let mut evs = parse_jsonl(&bad_ts.events);
    evs[1]["t_s"] = json!(0.2);
    bad_ts.events = jsonl_bytes(&evs);
    bad_ts.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&bad_ts.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_ledger"
    );

    // Non-monotonic session t.
    let mut non_mono_sess = ProofBundle::from_recorded_fixture();
    let mut rows = parse_jsonl(&non_mono_sess.session);
    rows[2]["t"] = json!(1.5);
    non_mono_sess.session = jsonl_bytes(&rows);
    non_mono_sess.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&non_mono_sess.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_session"
    );

    // Non-monotonic posted_samples t_ns.
    let mut non_mono_posts = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&non_mono_posts.gestures);
    let posts = gs[0]["posted_samples"].as_array_mut().unwrap();
    posts.swap(0, 1);
    non_mono_posts.gestures = jsonl_bytes(&gs);
    non_mono_posts.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&non_mono_posts.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    // Duplicate JSON keys in binding and in JSONL row.
    let mut dup_binding = ProofBundle::from_recorded_fixture();
    let raw_binding = String::from_utf8(dup_binding.binding.clone()).unwrap();
    let injected = raw_binding.replacen(
        "\"window_id\": 776858,",
        "\"window_id\": 776858, \"window_id\": 776858,",
        1,
    );
    dup_binding.binding = injected.into_bytes();
    assert_eq!(
        verify_take_proof_bytes(&dup_binding.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_json"
    );

    let mut dup_session = ProofBundle::from_recorded_fixture();
    dup_session.session = b"{\"t\":1,\"t\":1,\"step\":0,\"kind\":\"start\"}\n".to_vec();
    dup_session.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&dup_session.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_json"
    );

    // Boolean where integer is required (`window_id: true`, `gesture_count: true`).
    let mut bool_wid = ProofBundle::from_recorded_fixture();
    let mut bdoc: Value = serde_json::from_slice(&bool_wid.binding).unwrap();
    bdoc["window_id"] = json!(true);
    bool_wid.binding = serde_json::to_vec(&bdoc).unwrap();
    assert_eq!(
        verify_take_proof_bytes(&bool_wid.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_binding"
    );

    // Float where integer is required (`uncertainty_ns: 0.0`).
    let mut float_int = ProofBundle::from_recorded_fixture();
    let mut evs = parse_jsonl(&float_int.events);
    evs[0]["uncertainty_ns"] = json!(0.0);
    float_int.events = jsonl_bytes(&evs);
    float_int.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&float_int.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_ledger"
    );

    // Exceeding MAX_JSONL_LINES (> 20_000 lines).
    let mut too_many = ProofBundle::from_recorded_fixture();
    let mut lines = Vec::new();
    for _ in 0..=MAX_JSONL_LINES {
        lines.extend_from_slice(b"{\"t\":1,\"step\":0,\"kind\":\"start\"}\n");
    }
    too_many.session = lines;
    too_many.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&too_many.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_jsonl"
    );
}

#[test]
fn unsent_effect_contradiction_dwell_planning_and_secret_blocks_are_rejected() {
    // Unsent confirmed and unsent partial receipts refused.
    for effect in ["confirmed", "partial"] {
        let mut bad = ProofBundle::from_recorded_fixture();
        let mut rows = parse_jsonl(&bad.session);
        rows[2]["dispatched"] = json!(false);
        rows[2]["effect"] = json!(effect);
        bad.session = jsonl_bytes(&rows);
        bad.rehash_binding();
        assert_eq!(
            verify_take_proof_bytes(&bad.as_proof_bytes(), None)
                .unwrap_err()
                .kind(),
            "invalid_session"
        );
    }

    // Secret blocks across all 4 files (raw, case-insensitive w/ attrs, JSON unicode-escaped).
    for (file, payload) in [
        (
            "session.jsonl",
            "{\"t\":1,\"step\":0,\"kind\":\"start\",\"code\":\"<secret>hunter2</secret>\"}\n",
        ),
        (
            "session.jsonl",
            "{\"t\":1,\"step\":0,\"kind\":\"start\",\"code\":\"<SECRET id=1>topsecret</SECRET >\"}\n",
        ),
        (
            "session.jsonl",
            "{\"t\":1,\"step\":0,\"kind\":\"start\",\"code\":\"\\u003csecret\\u003ehunter2\\u003c/secret\\u003e\"}\n",
        ),
        (
            "take-events.jsonl",
            "{\"schema\":\"footwork.take/1\",\"note\":\"<secret>hunter2</secret>\"}\n",
        ),
        (
            "pointer-gestures.jsonl",
            "{\"schema\":\"pointer_gesture/1\",\"note\":\"<secret>hunter2</secret>\"}\n",
        ),
        (
            "take-binding.json",
            "{\"schema\":\"<secret>hunter2</secret>\"}",
        ),
    ] {
        let mut bad = ProofBundle::from_recorded_fixture();
        match file {
            "session.jsonl" => {
                bad.session = payload.as_bytes().to_vec();
                bad.rehash_binding();
            }
            "take-events.jsonl" => {
                bad.events = payload.as_bytes().to_vec();
                bad.rehash_binding();
            }
            "pointer-gestures.jsonl" => {
                bad.gestures = payload.as_bytes().to_vec();
                bad.rehash_binding();
            }
            "take-binding.json" => {
                bad.binding = payload.as_bytes().to_vec();
            }
            _ => unreachable!(),
        }
        let err = verify_take_proof_bytes(&bad.as_proof_bytes(), None).unwrap_err();
        assert_eq!(err, ProofError::SecretBlockDetected { file });
        let rendered = err.to_string();
        assert!(!rendered.contains("hunter2"));
        assert!(!rendered.contains("topsecret"));
    }

    // Capture-fps dwell violations (bad minimum_frames, out-of-range fps, mismatched planned_s, planning profile mismatch).
    let mut bad_dwell = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&bad_dwell.gestures);
    gs[0]["dwell"] = json!({
        "capture_fps": 30.0,
        "base_dwell_s": 0.06,
        "minimum_frames": 4,
        "planned_s": 0.1,
        "actual_s": 0.1,
        "start_ns": 1_733_433_333i64,
        "end_ns": 1_913_433_333i64
    });
    bad_dwell.gestures = jsonl_bytes(&gs);
    bad_dwell.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&bad_dwell.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    let mut bad_planned = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&bad_planned.gestures);
    gs[0]["dwell"] = json!({
        "capture_fps": 30.0,
        "base_dwell_s": 0.06,
        "minimum_frames": 3,
        "planned_s": 0.06,
        "actual_s": 0.1,
        "start_ns": 1_733_433_333i64,
        "end_ns": 1_913_433_333i64
    });
    bad_planned.gestures = jsonl_bytes(&gs);
    bad_planned.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&bad_planned.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    let mut bad_profile = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&bad_profile.gestures);
    gs[0]["planning"]["profile"] = json!("natural"); // take_start has "efficient"
    bad_profile.gestures = jsonl_bytes(&gs);
    bad_profile.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&bad_profile.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );
}

#[cfg(unix)]
#[test]
fn filesystem_guards_reject_extra_files_symlinks_hardlinks_bad_modes_and_oversize() {
    use std::os::unix::fs::{PermissionsExt, symlink};

    let bundle = ProofBundle::from_recorded_fixture();

    // Extra file in proof dir.
    let tmp = TempDirGuard::new("extra-file");
    let (export_dir, _) = bundle.write_to_disk(tmp.path());
    fs::write(export_dir.join("extra.txt"), b"nope").unwrap();
    assert_eq!(
        verify_take_proof(&export_dir, &ProofVerifyOptions::default())
            .unwrap_err()
            .kind(),
        "invalid_directory_layout"
    );

    // Missing required file.
    let tmp = TempDirGuard::new("missing-file");
    let (export_dir, _) = bundle.write_to_disk(tmp.path());
    fs::remove_file(export_dir.join("session.jsonl")).unwrap();
    assert_eq!(
        verify_take_proof(&export_dir, &ProofVerifyOptions::default())
            .unwrap_err()
            .kind(),
        "invalid_directory_layout"
    );

    // Symlink as proof dir.
    let tmp = TempDirGuard::new("dir-symlink");
    let (export_dir, _) = bundle.write_to_disk(tmp.path());
    let link_dir = tmp.path().join("export-link");
    symlink(&export_dir, &link_dir).unwrap();
    assert_eq!(
        verify_take_proof(&link_dir, &ProofVerifyOptions::default()).unwrap_err(),
        ProofError::Symlink { file: "proof_dir" }
    );

    // Symlink in ancestor path.
    let tmp = TempDirGuard::new("ancestor-symlink");
    let real_parent = tmp.path().join("real");
    fs::create_dir(&real_parent).unwrap();
    let (_, _) = bundle.write_to_disk(&real_parent);
    let link_parent = tmp.path().join("linked");
    symlink(&real_parent, &link_parent).unwrap();
    assert_eq!(
        verify_take_proof(&link_parent.join("export"), &ProofVerifyOptions::default()).unwrap_err(),
        ProofError::Symlink { file: "proof_dir" }
    );

    // Symlink for file inside proof dir.
    let tmp = TempDirGuard::new("file-symlink");
    let (export_dir, _) = bundle.write_to_disk(tmp.path());
    let moved = tmp.path().join("elsewhere.jsonl");
    fs::rename(export_dir.join("take-events.jsonl"), &moved).unwrap();
    symlink(&moved, export_dir.join("take-events.jsonl")).unwrap();
    assert_eq!(
        verify_take_proof(&export_dir, &ProofVerifyOptions::default()).unwrap_err(),
        ProofError::Symlink {
            file: "take-events.jsonl"
        }
    );

    // Symlink for external media.
    let tmp = TempDirGuard::new("media-symlink");
    let (export_dir, ext) = bundle.write_to_disk(tmp.path());
    let moved_media = tmp.path().join("real.mp4");
    fs::rename(&ext.media, &moved_media).unwrap();
    symlink(&moved_media, &ext.media).unwrap();
    assert_eq!(
        verify_take_proof(
            &export_dir,
            &ProofVerifyOptions {
                require_private_permissions: true,
                external_recorder: Some(ext),
            }
        )
        .unwrap_err(),
        ProofError::Symlink { file: "media" }
    );

    // Hard link (nlink == 2) on proof file.
    let tmp = TempDirGuard::new("hardlink");
    let (export_dir, _) = bundle.write_to_disk(tmp.path());
    fs::hard_link(
        export_dir.join("session.jsonl"),
        tmp.path().join("session-hardlink.jsonl"),
    )
    .unwrap();
    assert_eq!(
        verify_take_proof(&export_dir, &ProofVerifyOptions::default())
            .unwrap_err()
            .kind(),
        "invalid_file_type"
    );

    // Bad mode on proof file (0644) and proof dir (0755) rejected unless allow-non-private.
    let tmp = TempDirGuard::new("bad-mode");
    let (export_dir, _) = bundle.write_to_disk(tmp.path());
    fs::set_permissions(
        export_dir.join("take-events.jsonl"),
        fs::Permissions::from_mode(0o644),
    )
    .unwrap();
    assert_eq!(
        verify_take_proof(&export_dir, &ProofVerifyOptions::default()).unwrap_err(),
        ProofError::InsecurePermissions {
            file: "take-events.jsonl"
        }
    );
    verify_take_proof(
        &export_dir,
        &ProofVerifyOptions {
            require_private_permissions: false,
            external_recorder: None,
        },
    )
    .expect("allow-non-private succeeds on 0644 file");

    fs::set_permissions(&export_dir, fs::Permissions::from_mode(0o755)).unwrap();
    assert_eq!(
        verify_take_proof(&export_dir, &ProofVerifyOptions::default()).unwrap_err(),
        ProofError::InsecurePermissions { file: "proof_dir" }
    );

    // Oversized sidecar (> MAX_SIDECAR_BYTES).
    let tmp = TempDirGuard::new("oversize");
    let (export_dir, _) = bundle.write_to_disk(tmp.path());
    fs::write(
        export_dir.join("session.jsonl"),
        vec![b' '; MAX_SIDECAR_BYTES + 1],
    )
    .unwrap();
    fs::set_permissions(
        export_dir.join("session.jsonl"),
        fs::Permissions::from_mode(0o600),
    )
    .unwrap();
    assert_eq!(
        verify_take_proof(&export_dir, &ProofVerifyOptions::default()).unwrap_err(),
        ProofError::FileSizeOutOfBounds {
            file: "session.jsonl"
        }
    );
}

fn run_verify_example(args: &[&std::ffi::OsStr]) -> std::process::Output {
    let exe_name = if cfg!(windows) {
        "verify_take_proof.exe"
    } else {
        "verify_take_proof"
    };
    if let Ok(cur) = std::env::current_exe() {
        if let Some(target_profile_dir) = cur.parent().and_then(Path::parent) {
            let candidate = target_profile_dir.join("examples").join(exe_name);
            if candidate.is_file() {
                return Command::new(candidate)
                    .args(args)
                    .output()
                    .expect("run compiled verify_take_proof example");
            }
        }
    }
    let cargo = env!("CARGO");
    let workspace_dir = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    Command::new(cargo)
        .current_dir(workspace_dir)
        .args([
            "run",
            "--quiet",
            "--locked",
            "-p",
            "footwork-contracts",
            "--example",
            "verify_take_proof",
            "--",
        ])
        .args(args)
        .output()
        .expect("run verify_take_proof via cargo")
}

#[test]
fn detailed_binding_ledger_gesture_and_session_rule_rejections() {
    // Binding: extra key, missing key, zero width rect, coordinate > MAX_COORDINATE, invalid clock, uppercase UUID.
    let mut extra_key = ProofBundle::from_recorded_fixture();
    let mut bdoc: Value = serde_json::from_slice(&extra_key.binding).unwrap();
    bdoc["extra"] = json!(1);
    extra_key.binding = serde_json::to_vec(&bdoc).unwrap();
    assert_eq!(
        verify_take_proof_bytes(&extra_key.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_binding"
    );

    let mut bad_rect = ProofBundle::from_recorded_fixture();
    let mut bdoc: Value = serde_json::from_slice(&bad_rect.binding).unwrap();
    bdoc["window"] = json!([100, 80, 0, 540]);
    bad_rect.binding = serde_json::to_vec(&bdoc).unwrap();
    assert_eq!(
        verify_take_proof_bytes(&bad_rect.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_binding"
    );

    let mut huge_coord = ProofBundle::from_recorded_fixture();
    let mut bdoc: Value = serde_json::from_slice(&huge_coord.binding).unwrap();
    bdoc["content"] = json!([1.0e8, 100, 960, 520]);
    huge_coord.binding = serde_json::to_vec(&bdoc).unwrap();
    assert_eq!(
        verify_take_proof_bytes(&huge_coord.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_binding"
    );

    let mut bad_clock = ProofBundle::from_recorded_fixture();
    let mut bdoc: Value = serde_json::from_slice(&bad_clock.binding).unwrap();
    bdoc["clock"] = json!("CLOCK_REALTIME");
    bad_clock.binding = serde_json::to_vec(&bdoc).unwrap();
    assert_eq!(
        verify_take_proof_bytes(&bad_clock.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_binding"
    );

    let mut upper_uuid = ProofBundle::from_recorded_fixture();
    let mut bdoc: Value = serde_json::from_slice(&upper_uuid.binding).unwrap();
    bdoc["take"] = json!("00000000-0000-4000-8000-00000000000A");
    upper_uuid.binding = serde_json::to_vec(&bdoc).unwrap();
    assert_eq!(
        verify_take_proof_bytes(&upper_uuid.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_binding"
    );

    // Invalid UTF-8 and NaN token.
    let mut bad_utf8 = ProofBundle::from_recorded_fixture();
    bad_utf8.session = vec![0xff, 0xfe, b'\n'];
    bad_utf8.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&bad_utf8.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_utf8"
    );

    let mut nan_val = ProofBundle::from_recorded_fixture();
    nan_val.session = b"{\"t\":NaN,\"step\":0,\"kind\":\"start\"}\n".to_vec();
    nan_val.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&nan_val.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_json"
    );

    // Ledger: mid-file take_start, take_start with action_id, free text in command, wrong gesture_count.
    let mut free_text = ProofBundle::from_recorded_fixture();
    let mut evs = parse_jsonl(&free_text.events);
    evs[1]["command"] = json!("click https://example.invalid");
    free_text.events = jsonl_bytes(&evs);
    free_text.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&free_text.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_ledger"
    );

    let mut bad_count = ProofBundle::from_recorded_fixture();
    let mut evs = parse_jsonl(&bad_count.events);
    evs[4]["gesture_count"] = json!(2);
    bad_count.events = jsonl_bytes(&evs);
    bad_count.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&bad_count.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_ledger"
    );

    let mut start_with_aid = ProofBundle::from_recorded_fixture();
    let mut evs = parse_jsonl(&start_with_aid.events);
    evs[0]["action_id"] = json!(ACTION_ID);
    start_with_aid.events = jsonl_bytes(&evs);
    start_with_aid.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&start_with_aid.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_ledger"
    );

    // Gesture: posted_samples null without unavailable_sdk_samples, recording_started_ns outside action,
    // post_returned_ns < t_ns, geometry_complete with null backing_scale, non-monotonic planned_samples,
    // invalid planning seed, negative dwell actual_s, capture_fps out of bounds, legacy profile + capture_fps.
    let mut null_posts = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&null_posts.gestures);
    gs[0]["posted_samples"] = Value::Null;
    null_posts.gestures = jsonl_bytes(&gs);
    null_posts.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&null_posts.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    let mut outside_act = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&outside_act.gestures);
    gs[0]["recording_started_ns"] = json!(1_149_999_999);
    outside_act.gestures = jsonl_bytes(&gs);
    outside_act.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&outside_act.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    let mut bad_post_ret = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&bad_post_ret.gestures);
    gs[0]["posted_samples"][0]["post_returned_ns"] = json!(1_208_333_332);
    bad_post_ret.gestures = jsonl_bytes(&gs);
    bad_post_ret.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&bad_post_ret.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    let mut null_scale = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&null_scale.gestures);
    gs[0]["backing_scale"] = Value::Null;
    null_scale.gestures = jsonl_bytes(&gs);
    null_scale.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&null_scale.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    let mut bad_planned_samples = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&bad_planned_samples.gestures);
    gs[0]["planned_samples"] = json!([
        {"t_ns": 100, "x": 1, "y": 2},
        {"t_ns": 50, "x": 2, "y": 2}
    ]);
    bad_planned_samples.gestures = jsonl_bytes(&gs);
    bad_planned_samples.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&bad_planned_samples.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    let mut bad_seed = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&bad_seed.gestures);
    gs[0]["planning"]["seed"] = json!("free-text-seed");
    bad_seed.gestures = jsonl_bytes(&gs);
    bad_seed.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&bad_seed.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    let mut neg_actual = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&neg_actual.gestures);
    gs[0]["dwell"]["actual_s"] = json!(-0.01);
    neg_actual.gestures = jsonl_bytes(&gs);
    neg_actual.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&neg_actual.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    let mut low_fps = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&low_fps.gestures);
    gs[0]["dwell"] = json!({
        "capture_fps": 11.0,
        "base_dwell_s": 0.06,
        "minimum_frames": 3,
        "planned_s": 3.0 / 11.0,
        "actual_s": 0.3,
        "start_ns": 1_733_433_333i64,
        "end_ns": 1_913_433_333i64
    });
    low_fps.gestures = jsonl_bytes(&gs);
    low_fps.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&low_fps.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    // Session: missing step on non-stopped, effect on non-receipt, band on non-done,
    // coverage on receipt, dispatched on start, foreign action_id, unallowlisted key.
    let session_mutations: [fn(&mut Vec<Value>); 7] = [
        |rows| {
            rows[0].as_object_mut().unwrap().remove("step");
        },
        |rows| {
            rows[1]["effect"] = json!("confirmed");
        },
        |rows| {
            rows[0]["band"] = json!("not_judged");
        },
        |rows| {
            rows[2]["coverage"] = json!({"omitted": {"elements_incomplete": false}});
        },
        |rows| {
            rows[0]["dispatched"] = json!(true);
        },
        |rows| {
            rows[1]["action_id"] = json!(ACTION2_ID);
        },
        |rows| {
            rows[0]["text"] = json!("leaked");
        },
    ];
    for mutate in session_mutations {
        let mut bad = ProofBundle::from_recorded_fixture();
        let mut rows = parse_jsonl(&bad.session);
        mutate(&mut rows);
        bad.session = jsonl_bytes(&rows);
        bad.rehash_binding();
        assert_eq!(
            verify_take_proof_bytes(&bad.as_proof_bytes(), None)
                .unwrap_err()
                .kind(),
            "invalid_session"
        );
    }
}

#[test]
fn verify_take_proof_cli_example_reports_safe_json_and_error_kinds() {
    let bundle = ProofBundle::from_recorded_fixture();
    let tmp = TempDirGuard::new("cli-example");
    let (export_dir, ext) = bundle.write_to_disk(tmp.path());
    let before = snapshot_dir(&export_dir);

    let output = run_verify_example(&[
        export_dir.as_os_str(),
        "--media".as_ref(),
        ext.media.as_os_str(),
        "--capture".as_ref(),
        ext.capture.as_os_str(),
        "--frames".as_ref(),
        ext.frames.as_os_str(),
    ]);
    assert!(
        output.status.success(),
        "stderr: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    let summary: Value = serde_json::from_slice(&output.stdout).expect("stdout JSON");
    assert_eq!(summary["status"], "verified");
    assert_eq!(summary["structural_only"], true);
    assert_eq!(summary["external_recorder_verified"], true);
    assert_eq!(summary["action_count"], 1);
    assert_eq!(summary["gesture_count"], 1);
    assert_eq!(summary["session_line_count"], 4);
    assert_eq!(summary["event_line_count"], 6);
    assert_eq!(snapshot_dir(&export_dir), before);

    // Partial external recorder flags rejected cleanly.
    let partial = run_verify_example(&[
        export_dir.as_os_str(),
        "--media".as_ref(),
        ext.media.as_os_str(),
    ]);
    assert!(!partial.status.success());
    assert_eq!(
        String::from_utf8_lossy(&partial.stderr).trim(),
        "error: invalid_args"
    );

    // Tamper one byte in media and verify failure prints safe error kind only.
    fs::write(&ext.media, b"tampered media bytes").unwrap();
    let failed = run_verify_example(&[
        export_dir.as_os_str(),
        "--media".as_ref(),
        ext.media.as_os_str(),
        "--capture".as_ref(),
        ext.capture.as_os_str(),
        "--frames".as_ref(),
        ext.frames.as_os_str(),
    ]);
    assert!(!failed.status.success());
    let stderr = String::from_utf8_lossy(&failed.stderr);
    assert_eq!(stderr.trim(), "error: hash_mismatch");
    assert_eq!(snapshot_dir(&export_dir), before);

    // Non-private permission allowed only with --allow-non-private.
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(
            export_dir.join("session.jsonl"),
            fs::Permissions::from_mode(0o644),
        )
        .unwrap();
        let denied = run_verify_example(&[export_dir.as_os_str()]);
        assert!(!denied.status.success());
        assert_eq!(
            String::from_utf8_lossy(&denied.stderr).trim(),
            "error: insecure_permissions"
        );
        let allowed = run_verify_example(&[export_dir.as_os_str(), "--allow-non-private".as_ref()]);
        assert!(allowed.status.success());
        let ok_json: Value = serde_json::from_slice(&allowed.stdout).unwrap();
        assert_eq!(ok_json["status"], "verified");
        assert_eq!(ok_json["structural_only"], true);
        assert_eq!(ok_json["external_recorder_verified"], false);
    }
}

#[test]
fn all_session_kinds_all_ledger_events_and_fractional_u128_clock_boundaries() {
    // 1. Exercise all 16 allowed ledger events in one valid take.
    let start_ns = 1_000_000_000i64;
    let act_start = 1_100_000_000i64;
    let t_ev = |offset_ms: i64| {
        (
            start_ns + offset_ms * 1_000_000,
            (offset_ms as f64) / 1000.0,
        )
    };
    let make_row = |what: &str, offset_ms: i64, extra: Value| -> Value {
        let (ns, ts) = t_ev(offset_ms);
        let mut obj = json!({
            "schema": TAKE_SCHEMA_V1,
            "take": TAKE_ID,
            "what": what,
            "clock": "CLOCK_UPTIME_RAW",
            "t_s": ts,
            "host_ns": ns,
            "uncertainty_ns": 0
        });
        if let (Some(dst), Some(src)) = (obj.as_object_mut(), extra.as_object()) {
            for (k, v) in src {
                dst.insert(k.clone(), v.clone());
            }
        }
        obj
    };
    let common_act = json!({"action_id": ACTION_ID, "target": TARGET_ID});
    let act_row = |what: &str, offset_ms: i64, extra: Value| -> Value {
        let mut merged = common_act.clone();
        if let (Some(dst), Some(src)) = (merged.as_object_mut(), extra.as_object()) {
            for (k, v) in src {
                dst.insert(k.clone(), v.clone());
            }
        }
        make_row(what, offset_ms, merged)
    };

    let events = jsonl_bytes(&[
        make_row(
            "take_start",
            0,
            json!({"basis": "performance_start", "profile": "natural"}),
        ),
        act_row("action_start", 100, json!({"command": "do"})),
        act_row("typing", 110, json!({"basis": "insertion_call"})),
        act_row("typed", 120, json!({"basis": "settled_field", "bursts": 1})),
        act_row(
            "pressed",
            130,
            json!({"basis": "poster_down", "gesture_id": GESTURE_ID, "kind": "drag", "completeness": "complete"}),
        ),
        act_row("click_returned", 140, json!({"basis": "sdk_call"})),
        act_row(
            "scrolling",
            150,
            json!({"basis": "wheel_call", "wheel_events": 2, "outcome": "complete"}),
        ),
        act_row(
            "scrolled",
            160,
            json!({"basis": "observed_offset", "moved_px": 120}),
        ),
        act_row(
            "appeared",
            170,
            json!({"condition": "appeared", "basis": "first_matching_observation"}),
        ),
        act_row(
            "observed",
            180,
            json!({"condition": "visible", "basis": "first_matching_observation"}),
        ),
        act_row(
            "held",
            190,
            json!({"hold_start_ns": start_ns + 180_000_000, "basis": "reading_hold"}),
        ),
        act_row(
            "release",
            200,
            json!({"gesture_id": GESTURE_ID, "kind": "drag", "completeness": "complete", "status": "clean"}),
        ),
        act_row(
            "pointer_arrived",
            200,
            json!({"gesture_id": GESTURE_ID, "kind": "drag", "completeness": "complete"}),
        ),
        act_row(
            "gesture_unassessed",
            210,
            json!({"gesture_id": GESTURE2_ID, "kind": "click", "completeness": "partial"}),
        ),
        act_row(
            "action_end",
            300,
            json!({"status": "returned", "dispatched": true, "application_effect": "confirmed", "gesture_count": 2, "exit_code": 0}),
        ),
        make_row(
            "take_end",
            400,
            json!({"basis": "performance_end", "pending": false, "interrupted": false}),
        ),
    ]);

    let gestures = jsonl_bytes(&[
        json!({
            "schema": GESTURE_SCHEMA_V1, "gesture_id": GESTURE_ID, "take": TAKE_ID,
            "action_id": ACTION_ID, "label": TARGET_ID, "clock": "CLOCK_UPTIME_RAW",
            "timestamp_unit": "ns", "kind": "drag", "outcome": "dropped",
            "completeness": "complete", "geometry_complete": true, "backing_scale": 2,
            "posted_samples": [
                {"t_ns": act_start + 30_000_000, "post_returned_ns": act_start + 30_000_000, "x": 10, "y": 10, "event": "down", "backing_scale": 2},
                {"t_ns": act_start + 50_000_000, "post_returned_ns": act_start + 50_000_000, "x": 20, "y": 10, "event": "drag", "backing_scale": 2},
                {"t_ns": act_start + 100_000_000, "post_returned_ns": act_start + 100_000_000, "x": 30, "y": 10, "event": "up", "backing_scale": 2}
            ]
        }),
        json!({
            "schema": GESTURE_SCHEMA_V1, "gesture_id": GESTURE2_ID, "take": TAKE_ID,
            "action_id": ACTION_ID, "label": TARGET_ID, "clock": "CLOCK_UPTIME_RAW",
            "timestamp_unit": "ns", "kind": "click", "outcome": "returned",
            "completeness": "partial", "geometry_complete": false, "backing_scale": null,
            "posted_samples": []
        }),
    ]);

    // 2. Exercise ALL 29 allowed session kinds in one valid session.jsonl.
    let all_29_kinds = [
        "start",
        "observation",
        "grant",
        "do",
        "receipt",
        "attempted_action",
        "browser_holder_unavailable",
        "post_action_observation_unavailable",
        "visual inspection refused",
        "screenshot withheld",
        "visual check unavailable",
        "paused",
        "read",
        "point",
        "park",
        "place",
        "approach",
        "keep_out",
        "grant_used",
        "execution_resolution",
        "check_file",
        "projection_repair",
        "qualified_native_control",
        "qualified_target",
        "visual inspection",
        "visual check",
        "s1",
        "stopped",
        "done",
    ];
    let action_kinds = [
        "do",
        "receipt",
        "point",
        "park",
        "place",
        "approach",
        "attempted_action",
        "grant_used",
        "execution_resolution",
        "s1",
    ];
    let mut sess_rows = Vec::new();
    for (idx, kind) in all_29_kinds.iter().enumerate() {
        let mut row = json!({"t": idx as f64, "kind": kind});
        if *kind != "stopped" && *kind != "projection_repair" {
            row["step"] = json!(idx);
        }
        if action_kinds.contains(kind) {
            row["take"] = json!(TAKE_ID);
            row["action_id"] = json!(ACTION_ID);
        }
        if *kind == "receipt" {
            row["effect"] = json!("confirmed");
            row["dispatched"] = json!(true);
        }
        sess_rows.push(row);
    }

    let mut bundle = ProofBundle::from_recorded_fixture();
    bundle.events = events;
    bundle.gestures = gestures;
    bundle.session = jsonl_bytes(&sess_rows);
    bundle.rehash_binding();

    let verified = verify_take_proof_bytes(&bundle.as_proof_bytes(), None)
        .expect("all 16 ledger events and all 29 session kinds verify");
    assert_eq!(verified.event_line_count, 16);
    assert_eq!(verified.session_line_count, 29);
    assert_eq!(verified.gesture_count, 2);
    assert_eq!(verified.unassessed_gesture_count, 1);

    // 3. Fractional u128 ceiling/floor 1-ns precision check:
    // timebase num=125, den=3:
    // first_ticks = 24_000_001 -> 24_000_001 * 125 / 3 = 1_000_000_041.666... -> ceil = 1_000_000_042
    // last_ticks  = 33_600_001 -> 33_600_001 * 125 / 3 = 1_400_000_041.666... -> floor = 1_400_000_041
    let make_frac = |s_ns: i64, e_ns: i64| -> ProofBundle {
        let mut b = ProofBundle::from_recorded_fixture();
        let evs = jsonl_bytes(&[
            json!({
                "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "take_start",
                "clock": "CLOCK_UPTIME_RAW", "t_s": 0.0, "host_ns": s_ns,
                "uncertainty_ns": 0
            }),
            json!({
                "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "action_start",
                "clock": "CLOCK_UPTIME_RAW", "t_s": ((s_ns + 1000) - s_ns) as f64 / 1e9,
                "host_ns": s_ns + 1000, "uncertainty_ns": 0,
                "action_id": ACTION_ID, "target": TARGET_ID
            }),
            json!({
                "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "gesture_unassessed",
                "clock": "CLOCK_UPTIME_RAW", "t_s": ((s_ns + 2000) - s_ns) as f64 / 1e9,
                "host_ns": s_ns + 2000, "uncertainty_ns": 0,
                "action_id": ACTION_ID, "target": TARGET_ID,
                "gesture_id": GESTURE_ID, "kind": "click", "completeness": "complete"
            }),
            json!({
                "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "action_end",
                "clock": "CLOCK_UPTIME_RAW", "t_s": ((s_ns + 3000) - s_ns) as f64 / 1e9,
                "host_ns": s_ns + 3000, "uncertainty_ns": 0,
                "action_id": ACTION_ID, "target": TARGET_ID,
                "status": "returned", "gesture_count": 1
            }),
            json!({
                "schema": TAKE_SCHEMA_V1, "take": TAKE_ID, "what": "take_end",
                "clock": "CLOCK_UPTIME_RAW", "t_s": (e_ns - s_ns) as f64 / 1e9,
                "host_ns": e_ns, "uncertainty_ns": 0
            }),
        ]);
        b.events = evs;
        b.gestures = jsonl_bytes(&[json!({
            "schema": GESTURE_SCHEMA_V1, "gesture_id": GESTURE_ID, "take": TAKE_ID,
            "action_id": ACTION_ID, "label": TARGET_ID, "clock": "CLOCK_UPTIME_RAW",
            "timestamp_unit": "ns", "kind": "click", "outcome": "arrived",
            "completeness": "complete", "geometry_complete": true, "backing_scale": 1
        })]);
        b.session = Vec::new();
        let mut cap: Value = serde_json::from_slice(&b.capture).unwrap();
        cap["capture_stop_host_ticks"] = json!(33_600_001);
        b.capture = serde_json::to_vec(&cap).unwrap();
        let mut fr: Value = serde_json::from_slice(&b.frames).unwrap();
        fr["rows"] = json!([
            {"index": 0, "pts": 0, "display_host_ticks": 24_000_001},
            {"index": 1, "pts": 1, "display_host_ticks": 33_600_001}
        ]);
        b.frames = serde_json::to_vec(&fr).unwrap();
        b.rehash_binding();
        b
    };

    // Exact ceiling start + exact floor end -> PASS
    let exact_ok = make_frac(1_000_000_042, 1_400_000_041);
    verify_take_proof_bytes(
        &exact_ok.as_proof_bytes(),
        Some(&exact_ok.as_external_bytes()),
    )
    .expect("exact fractional ceiling/floor passes");

    // 1 ns before ceiling start -> FAIL
    let early_start = make_frac(1_000_000_041, 1_400_000_041);
    assert_eq!(
        verify_take_proof_bytes(
            &early_start.as_proof_bytes(),
            Some(&early_start.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_frames"
    );

    // 1 ns past floor end -> FAIL
    let late_end = make_frac(1_000_000_042, 1_400_000_042);
    assert_eq!(
        verify_take_proof_bytes(
            &late_end.as_proof_bytes(),
            Some(&late_end.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_frames"
    );
}

#[test]
fn empty_secret_tag_nested_duplicate_keys_and_dwell_edge_cases() {
    // Empty <secret></secret> has zero inner content so it does not trigger SecretBlockDetected
    // (it fails normal token validation as invalid_session, matching take_export.py).
    let mut empty_secret = ProofBundle::from_recorded_fixture();
    empty_secret.session =
        b"{\"t\":1,\"step\":0,\"kind\":\"start\",\"code\":\"<secret></secret>\"}\n".to_vec();
    empty_secret.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&empty_secret.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_session"
    );

    // Duplicate keys in capture.json and frames.json are rejected.
    let mut dup_cap = ProofBundle::from_recorded_fixture();
    let raw_cap = String::from_utf8(dup_cap.capture.clone()).unwrap();
    dup_cap.capture = raw_cap
        .replacen("\"version\": 1,", "\"version\": 1, \"version\": 1,", 1)
        .into_bytes();
    dup_cap.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(
            &dup_cap.as_proof_bytes(),
            Some(&dup_cap.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_json"
    );

    let mut dup_frames = ProofBundle::from_recorded_fixture();
    let raw_fr = String::from_utf8(dup_frames.frames.clone()).unwrap();
    dup_frames.frames = raw_fr
        .replacen(
            "\"timescale\": 30,",
            "\"timescale\": 30, \"timescale\": 30,",
            1,
        )
        .into_bytes();
    dup_frames.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(
            &dup_frames.as_proof_bytes(),
            Some(&dup_frames.as_external_bytes())
        )
        .unwrap_err()
        .kind(),
        "invalid_json"
    );

    // Capture dwell on legacy profile is refused.
    let mut legacy_dwell = ProofBundle::from_recorded_fixture();
    let mut evs = parse_jsonl(&legacy_dwell.events);
    evs[0]["profile"] = json!("legacy");
    legacy_dwell.events = jsonl_bytes(&evs);
    let mut gs = parse_jsonl(&legacy_dwell.gestures);
    gs[0]["dwell"] = json!({
        "capture_fps": 30.0,
        "base_dwell_s": 0.18,
        "minimum_frames": 3,
        "planned_s": 0.18,
        "actual_s": 0.18,
        "start_ns": 1_733_433_333i64,
        "end_ns": 1_913_433_333i64
    });
    legacy_dwell.gestures = jsonl_bytes(&gs);
    legacy_dwell.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&legacy_dwell.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    // Stationary approach (no move samples) with capture dwell is refused.
    let mut stationary_dwell = ProofBundle::from_recorded_fixture();
    let mut gs = parse_jsonl(&stationary_dwell.gestures);
    gs[0]["posted_samples"] = json!([]);
    gs[0]["dwell"] = json!({
        "capture_fps": 30.0,
        "base_dwell_s": 0.06,
        "minimum_frames": 3,
        "planned_s": 0.1,
        "actual_s": 0.1,
        "start_ns": 1_733_433_333i64,
        "end_ns": 1_913_433_333i64
    });
    stationary_dwell.gestures = jsonl_bytes(&gs);
    stationary_dwell.rehash_binding();
    assert_eq!(
        verify_take_proof_bytes(&stationary_dwell.as_proof_bytes(), None)
            .unwrap_err()
            .kind(),
        "invalid_gesture"
    );

    // Non-directory path passed to verify_take_proof and subdirectory named session.jsonl.
    let tmp = TempDirGuard::new("non-dir");
    let regular_file = tmp.path().join("not-a-dir");
    fs::write(&regular_file, b"hi").unwrap();
    assert_eq!(
        verify_take_proof(&regular_file, &ProofVerifyOptions::default())
            .unwrap_err()
            .kind(),
        "invalid_file_type"
    );

    let (export_dir, _) = ProofBundle::from_recorded_fixture().write_to_disk(tmp.path());
    fs::remove_file(export_dir.join("session.jsonl")).unwrap();
    fs::create_dir(export_dir.join("session.jsonl")).unwrap();
    assert_eq!(
        verify_take_proof(&export_dir, &ProofVerifyOptions::default())
            .unwrap_err()
            .kind(),
        "invalid_file_type"
    );
}

#[test]
fn take_and_action_start_boundaries_reject_gesture_id() {
    // Reject both unassessed and assessed canonical UUIDs on take_start (row 0),
    // action_start (row 1), and take_end (last row).
    for row_idx in [0usize, 1usize, 5usize] {
        for gid in [GESTURE2_ID, GESTURE_ID] {
            let mut bad = ProofBundle::from_recorded_fixture();
            let mut evs = parse_jsonl(&bad.events);
            evs[row_idx]["gesture_id"] = json!(gid);
            bad.events = jsonl_bytes(&evs);
            bad.rehash_binding();
            assert_eq!(
                verify_take_proof_bytes(&bad.as_proof_bytes(), None)
                    .unwrap_err()
                    .kind(),
                "invalid_ledger",
                "boundary row {row_idx} carrying gesture_id {gid} must be rejected"
            );
        }
    }
}
