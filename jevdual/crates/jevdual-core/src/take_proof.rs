//! W6/R3: flat-bytes PyO3 boundary for offline recording-proof verification.
//!
//! Wraps `footwork_contracts::verify_take_proof_bytes` with flat `&[u8]` inputs
//! and a single flat summary dict output, keeping `footwork-contracts` 100%
//! Python-free. All SHA-256 hashing, strict JSON decoding, and structural checks
//! run detached from the Python interpreter (`py.detach`).

use footwork_contracts::{
    ExternalRecorderBytes, ProofError, TakeProofBytes, VerifiedTakeProof, verify_take_proof_bytes,
};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

/// Pure-Rust body callable without Python (for unit tests and Criterion benches).
pub fn verify_take_proof_impl(
    proof: &TakeProofBytes<'_>,
    external_recorder: Option<&ExternalRecorderBytes<'_>>,
) -> Result<VerifiedTakeProof, ProofError> {
    verify_take_proof_bytes(proof, external_recorder)
}

/// Flat tuple carrying optional external recorder artifacts across the FFI boundary.
type ExternalRecorderTuple<'a> = (&'a str, &'a [u8], &'a [u8], &'a [u8]);

/// Verify raw bytes of an exported four-file take proof and optional external recorder files.
///
/// Pass `external = Some((media_filename, media, capture, frames))` to verify external
/// recorder artifacts alongside the four proof files. Raises `ValueError(kind, message)`
/// on any proof verification failure without echoing untrusted file contents or secrets.
#[pyfunction]
#[pyo3(signature = (binding, session, gestures, events, external=None))]
pub fn verify_take_proof_flat<'py>(
    py: Python<'py>,
    binding: &[u8],
    session: &[u8],
    gestures: &[u8],
    events: &[u8],
    external: Option<ExternalRecorderTuple<'_>>,
) -> PyResult<Bound<'py, PyDict>> {
    let ext = external.map(
        |(media_filename, media, capture, frames)| ExternalRecorderBytes {
            media_filename,
            media,
            capture,
            frames,
        },
    );

    let proof = TakeProofBytes {
        binding,
        session,
        gestures,
        events,
    };

    let verified = py
        .detach(|| verify_take_proof_impl(&proof, ext.as_ref()))
        .map_err(|err| PyValueError::new_err((err.kind(), err.to_string())))?;

    let hashes = PyDict::new(py);
    hashes.set_item(
        pyo3::intern!(py, "media_sha256"),
        &verified.hashes.media_sha256,
    )?;
    hashes.set_item(
        pyo3::intern!(py, "capture_sha256"),
        &verified.hashes.capture_sha256,
    )?;
    hashes.set_item(
        pyo3::intern!(py, "frames_sha256"),
        &verified.hashes.frames_sha256,
    )?;
    hashes.set_item(
        pyo3::intern!(py, "session_sha256"),
        &verified.hashes.session_sha256,
    )?;
    hashes.set_item(
        pyo3::intern!(py, "gestures_sha256"),
        &verified.hashes.gestures_sha256,
    )?;
    hashes.set_item(
        pyo3::intern!(py, "events_sha256"),
        &verified.hashes.events_sha256,
    )?;

    let out = PyDict::new(py);
    out.set_item(
        pyo3::intern!(py, "structural_only"),
        verified.structural_only,
    )?;
    out.set_item(pyo3::intern!(py, "take_id"), &verified.take_id)?;
    out.set_item(pyo3::intern!(py, "clock"), &verified.clock)?;
    out.set_item(pyo3::intern!(py, "window_id"), verified.window_id)?;
    out.set_item(
        pyo3::intern!(py, "window"),
        PyList::new(py, verified.window)?,
    )?;
    out.set_item(
        pyo3::intern!(py, "content"),
        PyList::new(py, verified.content)?,
    )?;
    out.set_item(pyo3::intern!(py, "take_start_ns"), verified.take_start_ns)?;
    out.set_item(pyo3::intern!(py, "take_end_ns"), verified.take_end_ns)?;
    out.set_item(pyo3::intern!(py, "action_count"), verified.action_count)?;
    out.set_item(
        pyo3::intern!(py, "interrupted_action_count"),
        verified.interrupted_action_count,
    )?;
    out.set_item(pyo3::intern!(py, "gesture_count"), verified.gesture_count)?;
    out.set_item(
        pyo3::intern!(py, "unassessed_gesture_count"),
        verified.unassessed_gesture_count,
    )?;
    out.set_item(
        pyo3::intern!(py, "session_line_count"),
        verified.session_line_count,
    )?;
    out.set_item(
        pyo3::intern!(py, "event_line_count"),
        verified.event_line_count,
    )?;
    out.set_item(pyo3::intern!(py, "hashes"), hashes)?;
    out.set_item(
        pyo3::intern!(py, "external_recorder_verified"),
        verified.external_recorder_verified,
    )?;
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::verify_take_proof_impl;
    use footwork_contracts::{ExternalRecorderBytes, ProofError, TakeProofBytes};
    use sha2::{Digest, Sha256};

    fn sha_hex(bytes: &[u8]) -> String {
        let digest = Sha256::digest(bytes);
        let mut out = String::with_capacity(64);
        for b in digest {
            use std::fmt::Write as _;
            let _ = write!(&mut out, "{b:02x}");
        }
        out
    }

    struct TestBundle {
        binding: Vec<u8>,
        session: Vec<u8>,
        gestures: Vec<u8>,
        events: Vec<u8>,
        media: Vec<u8>,
        capture: Vec<u8>,
        frames: Vec<u8>,
    }

    fn minimal_bundle() -> TestBundle {
        let take = "00000000-0000-4000-8000-000000000001";
        let aid = "00000000-0000-4000-8000-000000000002";
        let target = "00000000-0000-4000-8000-000000000003";
        let gid = "00000000-0000-4000-8000-000000000004";

        let session = format!(
            "{{\"t\":1,\"step\":0,\"kind\":\"start\"}}\n\
             {{\"t\":2,\"step\":1,\"kind\":\"do\",\"take\":\"{take}\",\"action_id\":\"{aid}\",\"dispatched\":true}}\n\
             {{\"t\":3,\"step\":1,\"kind\":\"receipt\",\"take\":\"{take}\",\"action_id\":\"{aid}\",\"effect\":\"confirmed\",\"dispatched\":true}}\n\
             {{\"t\":4,\"step\":1,\"kind\":\"done\",\"take\":\"{take}\",\"band\":\"not_judged\"}}\n"
        )
        .into_bytes();

        let gestures = format!(
            "{{\"schema\":\"pointer_gesture/1\",\"gesture_id\":\"{gid}\",\"take\":\"{take}\",\"action_id\":\"{aid}\",\"label\":\"{target}\",\"clock\":\"CLOCK_UPTIME_RAW\",\"timestamp_unit\":\"ns\",\"kind\":\"approach\",\"outcome\":\"arrived\",\"completeness\":\"complete\",\"geometry_complete\":true,\"backing_scale\":2,\"recording_started_ns\":1200000000,\"final_measured_ns\":1400000000,\"posted_samples\":[{{\"t_ns\":1250000000,\"post_returned_ns\":1250000000,\"x\":200,\"y\":200,\"event\":\"move\",\"backing_scale\":2}}]}}\n"
        )
        .into_bytes();

        let events = format!(
            "{{\"schema\":\"footwork.take/1\",\"take\":\"{take}\",\"what\":\"take_start\",\"clock\":\"CLOCK_UPTIME_RAW\",\"t_s\":0.0,\"host_ns\":1000000000,\"uncertainty_ns\":0}}\n\
             {{\"schema\":\"footwork.take/1\",\"take\":\"{take}\",\"what\":\"action_start\",\"clock\":\"CLOCK_UPTIME_RAW\",\"t_s\":0.1,\"host_ns\":1100000000,\"uncertainty_ns\":0,\"action_id\":\"{aid}\",\"target\":\"{target}\",\"command\":\"do\"}}\n\
             {{\"schema\":\"footwork.take/1\",\"take\":\"{take}\",\"what\":\"pointer_arrived\",\"clock\":\"CLOCK_UPTIME_RAW\",\"t_s\":0.4,\"host_ns\":1400000000,\"uncertainty_ns\":0,\"action_id\":\"{aid}\",\"target\":\"{target}\",\"gesture_id\":\"{gid}\",\"kind\":\"approach\",\"completeness\":\"complete\"}}\n\
             {{\"schema\":\"footwork.take/1\",\"take\":\"{take}\",\"what\":\"action_end\",\"clock\":\"CLOCK_UPTIME_RAW\",\"t_s\":0.5,\"host_ns\":1500000000,\"uncertainty_ns\":0,\"action_id\":\"{aid}\",\"target\":\"{target}\",\"status\":\"returned\",\"gesture_count\":1}}\n\
             {{\"schema\":\"footwork.take/1\",\"take\":\"{take}\",\"what\":\"take_end\",\"clock\":\"CLOCK_UPTIME_RAW\",\"t_s\":1.0,\"host_ns\":2000000000,\"uncertainty_ns\":0}}\n"
        )
        .into_bytes();

        let media = b"fixture media bytes".to_vec();
        let capture = br#"{"version":1,"target":{"bundle_id":"com.example.app","window_id":42},"cursor":{"value":true,"source":"effective"},"canvas":{"value":{"width":800,"height":600},"source":"effective"},"scale":{"value":2,"source":"effective"},"fps":{"value":{"num":30,"den":1},"source":"effective"},"encoder":{"value":"h264","source":"effective"},"profile":{"value":"high","source":"effective"},"audio_source":{"value":"silent","source":"effective"},"refresh_hz":{"value":60,"source":"effective"},"path":"take.mp4","start_wall_unix_ns":1,"stop_wall_unix_ns":2,"stop_reason":"requested","launch_mode":{"mode":"product"},"capture_stop_host_ticks":2100000000}"#.to_vec();
        let frames = br#"{"version":1,"timescale":30,"timebase":{"num":1,"den":1},"clock_pairs":[{"host_ticks":900000000,"wall_unix_ns":1}],"rows":[{"index":0,"pts":0,"display_host_ticks":950000000},{"index":1,"pts":1,"display_host_ticks":2050000000}]}"#.to_vec();

        let binding = format!(
            "{{\"schema\":\"footwork.binding/1\",\"take\":\"{take}\",\"clock\":\"CLOCK_UPTIME_RAW\",\"window_id\":42,\"window\":[0,0,800,600],\"content\":[0,20,800,580],\"media_sha256\":\"{}\",\"capture_sha256\":\"{}\",\"frames_sha256\":\"{}\",\"session_sha256\":\"{}\",\"gestures_sha256\":\"{}\",\"events_sha256\":\"{}\"}}",
            sha_hex(&media),
            sha_hex(&capture),
            sha_hex(&frames),
            sha_hex(&session),
            sha_hex(&gestures),
            sha_hex(&events),
        )
        .into_bytes();

        TestBundle {
            binding,
            session,
            gestures,
            events,
            media,
            capture,
            frames,
        }
    }

    #[test]
    fn verifies_minimal_bundle_with_and_without_external_recorder() {
        let b = minimal_bundle();
        let proof = TakeProofBytes {
            binding: &b.binding,
            session: &b.session,
            gestures: &b.gestures,
            events: &b.events,
        };
        let verified = verify_take_proof_impl(&proof, None).expect("clean bundle must verify");
        assert!(verified.structural_only);
        assert!(!verified.external_recorder_verified);
        assert_eq!(verified.action_count, 1);
        assert_eq!(verified.gesture_count, 1);
        assert_eq!(verified.event_line_count, 5);
        assert_eq!(verified.session_line_count, 4);

        let ext = ExternalRecorderBytes {
            media_filename: "take.mp4",
            media: &b.media,
            capture: &b.capture,
            frames: &b.frames,
        };
        let verified_ext =
            verify_take_proof_impl(&proof, Some(&ext)).expect("external bundle must verify");
        assert!(verified_ext.external_recorder_verified);
        assert_eq!(verified_ext.window_id, 42);
    }

    #[test]
    fn rejects_one_byte_tamper() {
        let mut b = minimal_bundle();
        b.session[0] ^= 0x01;
        let proof = TakeProofBytes {
            binding: &b.binding,
            session: &b.session,
            gestures: &b.gestures,
            events: &b.events,
        };
        let err = verify_take_proof_impl(&proof, None).expect_err("tampered bundle must fail");
        assert_eq!(
            err,
            ProofError::HashMismatch {
                file: "session.jsonl"
            }
        );
    }
}
