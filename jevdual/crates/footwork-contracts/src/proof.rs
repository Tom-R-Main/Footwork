use std::collections::{BTreeMap, BTreeSet};
use std::error::Error;
use std::fmt;
use std::fs::{self, OpenOptions};
use std::io::Read;
use std::path::{Component, Path, PathBuf};

use serde::Deserialize;
use serde::de::{self, Deserializer, MapAccess, SeqAccess, Visitor};
use sha2::{Digest, Sha256};

/// Supported `take-binding.json` schema version.
pub const BINDING_SCHEMA_V1: &str = "footwork.binding/1";

/// Supported `take-events.jsonl` schema version.
pub const TAKE_SCHEMA_V1: &str = "footwork.take/1";

/// Supported `pointer-gestures.jsonl` schema version.
pub const GESTURE_SCHEMA_V1: &str = "pointer_gesture/1";

/// Exact set of four files allowed in an exported take proof directory.
pub const PROOF_FILES: [&str; 4] = [
    "session.jsonl",
    "pointer-gestures.jsonl",
    "take-events.jsonl",
    "take-binding.json",
];

/// Maximum accepted size for external finalized media (32 MiB).
pub const MAX_MEDIA_BYTES: usize = 32 * 1024 * 1024;

/// Maximum accepted size for each proof or recorder JSON/JSONL sidecar (2 MiB).
pub const MAX_SIDECAR_BYTES: usize = 2 * 1024 * 1024;

/// Maximum accepted line count in any JSONL proof file.
pub const MAX_JSONL_LINES: usize = 20_000;

/// Maximum absolute coordinate magnitude accepted in points or rectangles.
pub const MAX_COORDINATE: f64 = 1.0e7;

const CLOCKS: [&str; 2] = ["CLOCK_UPTIME_RAW", "CLOCK_MONOTONIC"];

const BINDING_KEYS: [&str; 12] = [
    "schema",
    "take",
    "clock",
    "window_id",
    "window",
    "content",
    "media_sha256",
    "capture_sha256",
    "frames_sha256",
    "session_sha256",
    "gestures_sha256",
    "events_sha256",
];

const LEDGER_EVENTS: [&str; 16] = [
    "take_start",
    "take_end",
    "action_start",
    "action_end",
    "typing",
    "typed",
    "pressed",
    "click_returned",
    "release",
    "pointer_arrived",
    "gesture_unassessed",
    "scrolling",
    "scrolled",
    "appeared",
    "observed",
    "held",
];

const LEDGER_KEYS: [&str; 32] = [
    "schema",
    "take",
    "what",
    "clock",
    "t_s",
    "host_ns",
    "uncertainty_ns",
    "action_id",
    "target",
    "basis",
    "profile",
    "command",
    "status",
    "dispatched",
    "application_effect",
    "gesture_count",
    "exit_code",
    "gesture_id",
    "kind",
    "completeness",
    "x",
    "y",
    "viewport",
    "rect",
    "wheel_events",
    "outcome",
    "moved_px",
    "bursts",
    "condition",
    "hold_start_ns",
    "pending",
    "interrupted",
];

const LEDGER_ID_KEYS: [&str; 4] = ["take", "action_id", "target", "gesture_id"];

const GESTURE_OUTCOMES: [&str; 7] = [
    "arrived",
    "exception",
    "not_pressed",
    "dropped",
    "returned",
    "sdk_returned",
    "button_may_be_down",
];

const GESTURE_COMPLETENESS: [&str; 5] = [
    "complete",
    "partial",
    "incomplete",
    "unavailable_sdk_samples",
    "post_error_outcome_unknown",
];

const POST_EVENTS: [&str; 4] = ["move", "drag", "down", "up"];

const GESTURE_ALLOWED_KEYS: [&str; 36] = [
    "schema",
    "gesture_id",
    "take",
    "action_id",
    "label",
    "clock",
    "timestamp_unit",
    "kind",
    "outcome",
    "completeness",
    "geometry_complete",
    "backing_scale",
    "start",
    "requested_target",
    "final_location",
    "window_origin",
    "content_origin",
    "recording_started_ns",
    "t0_ns",
    "playback_started_ns",
    "final_measured_ns",
    "clock_mapping_uncertainty_ns",
    "space",
    "planned_samples",
    "posted_samples",
    "displays",
    "post_errors",
    "metadata_error",
    "final_measurement_error",
    "claim_kept",
    "extra_release",
    "target_rect",
    "posted",
    "max_gap_s",
    "lateness_s",
    "causes",
];

const TIMING_CHOICES: [&str; 7] = [
    "CALM",
    "DELIBERATE",
    "FITTS",
    "FIXED",
    "NATIVE",
    "RELAXED",
    "STEADY",
];

const PROFILE_NAMES: [&str; 6] = [
    "legacy",
    "efficient",
    "natural",
    "presenter",
    "precise",
    "reduced-motion",
];

const PLANNERS: [&str; 2] = ["cua_driver.plan_cursor_move", "fixture"];

const SESSION_KINDS: [&str; 29] = [
    "receipt",
    "observation",
    "stopped",
    "grant",
    "done",
    "attempted_action",
    "browser_holder_unavailable",
    "post_action_observation_unavailable",
    "visual inspection refused",
    "screenshot withheld",
    "visual check unavailable",
    "paused",
    "start",
    "do",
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
];

const SESSION_ACTION_KINDS: [&str; 10] = [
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

const SESSION_DISPATCH_KINDS: [&str; 4] = [
    "receipt",
    "do",
    "attempted_action",
    "post_action_observation_unavailable",
];

const SESSION_EFFECTS: [&str; 5] = [
    "confirmed",
    "partial",
    "unverifiable",
    "suspected_noop",
    "refused",
];

const SESSION_CODE_KEYS: [&str; 4] = ["refused", "code", "driver_effect", "status"];

const SESSION_ALLOWED_KEYS: [&str; 13] = [
    "t",
    "step",
    "kind",
    "take",
    "action_id",
    "effect",
    "dispatched",
    "band",
    "coverage",
    "refused",
    "code",
    "driver_effect",
    "status",
];

const EVIDENCE_SOURCES_ANY: [&str; 4] = ["requested", "effective", "media", "lifecycle"];
const EVIDENCE_SOURCES_OBSERVED: [&str; 2] = ["effective", "media"];

const MIN_CAPTURE_FPS: f64 = 12.0;
const MAX_CAPTURE_FPS: f64 = 240.0;
const MINIMUM_DWELL_FRAMES: i64 = 3;

/// Optional external finalized recorder artifacts bound to a take proof.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ExternalRecorderFiles {
    pub media: PathBuf,
    pub capture: PathBuf,
    pub frames: PathBuf,
}

/// Verification options for [`verify_take_proof`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProofVerifyOptions {
    /// On Unix, require owner == current uid and `mode & 0o077 == 0` on the proof directory and all four files.
    pub require_private_permissions: bool,
    /// Optional external recorder files to hash-check and cross-validate against the proof.
    pub external_recorder: Option<ExternalRecorderFiles>,
}

impl Default for ProofVerifyOptions {
    fn default() -> Self {
        Self {
            require_private_permissions: true,
            external_recorder: None,
        }
    }
}

/// Raw-byte slices for in-memory verification of the four proof files.
#[derive(Debug, Clone, Copy)]
pub struct TakeProofBytes<'a> {
    pub binding: &'a [u8],
    pub session: &'a [u8],
    pub gestures: &'a [u8],
    pub events: &'a [u8],
}

/// Raw-byte slices for optional external recorder artifacts in [`verify_take_proof_bytes`].
#[derive(Debug, Clone, Copy)]
pub struct ExternalRecorderBytes<'a> {
    pub media_filename: &'a str,
    pub media: &'a [u8],
    pub capture: &'a [u8],
    pub frames: &'a [u8],
}

/// Raw-byte SHA-256 digests recorded in `take-binding.json`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BindingHashes {
    pub media_sha256: String,
    pub capture_sha256: String,
    pub frames_sha256: String,
    pub session_sha256: String,
    pub gestures_sha256: String,
    pub events_sha256: String,
}

/// Summary of a structurally verified exported take proof.
///
/// [`Self::structural_only`] is always `true`: passing offline verification establishes
/// binding, integrity, schema, and clock consistency, not visual video quality or
/// application-level success.
#[derive(Debug, Clone, PartialEq)]
pub struct VerifiedTakeProof {
    pub structural_only: bool,
    pub take_id: String,
    pub clock: String,
    pub window_id: u64,
    pub window: [f64; 4],
    pub content: [f64; 4],
    pub take_start_ns: i64,
    pub take_end_ns: i64,
    pub action_count: usize,
    pub interrupted_action_count: usize,
    pub gesture_count: usize,
    pub unassessed_gesture_count: usize,
    pub session_line_count: usize,
    pub event_line_count: usize,
    pub hashes: BindingHashes,
    pub external_recorder_verified: bool,
}

/// Typed errors emitted when offline recording-proof verification fails.
///
/// Neither [`Self::kind`] nor [`fmt::Display`] echoes untrusted file contents or secrets.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ProofError {
    Io {
        file: &'static str,
        detail: &'static str,
    },
    Symlink {
        file: &'static str,
    },
    InvalidFileType {
        file: &'static str,
        detail: &'static str,
    },
    InsecurePermissions {
        file: &'static str,
    },
    InvalidDirectoryLayout {
        detail: &'static str,
    },
    FileSizeOutOfBounds {
        file: &'static str,
    },
    InvalidUtf8 {
        file: &'static str,
    },
    SecretBlockDetected {
        file: &'static str,
    },
    InvalidJsonl {
        file: &'static str,
        detail: &'static str,
    },
    InvalidJson {
        file: &'static str,
        detail: &'static str,
    },
    InvalidBinding {
        detail: &'static str,
    },
    HashMismatch {
        file: &'static str,
    },
    InvalidLedger {
        detail: &'static str,
    },
    InvalidGesture {
        detail: &'static str,
    },
    InvalidSession {
        detail: &'static str,
    },
    InvalidCaptureRecord {
        detail: &'static str,
    },
    InvalidFrames {
        detail: &'static str,
    },
}

impl ProofError {
    /// Returns a stable, untrusted-input-free error category label.
    #[must_use]
    pub const fn kind(&self) -> &'static str {
        match self {
            Self::Io { .. } => "io",
            Self::Symlink { .. } => "symlink",
            Self::InvalidFileType { .. } => "invalid_file_type",
            Self::InsecurePermissions { .. } => "insecure_permissions",
            Self::InvalidDirectoryLayout { .. } => "invalid_directory_layout",
            Self::FileSizeOutOfBounds { .. } => "file_size_out_of_bounds",
            Self::InvalidUtf8 { .. } => "invalid_utf8",
            Self::SecretBlockDetected { .. } => "secret_block_detected",
            Self::InvalidJsonl { .. } => "invalid_jsonl",
            Self::InvalidJson { .. } => "invalid_json",
            Self::InvalidBinding { .. } => "invalid_binding",
            Self::HashMismatch { .. } => "hash_mismatch",
            Self::InvalidLedger { .. } => "invalid_ledger",
            Self::InvalidGesture { .. } => "invalid_gesture",
            Self::InvalidSession { .. } => "invalid_session",
            Self::InvalidCaptureRecord { .. } => "invalid_capture_record",
            Self::InvalidFrames { .. } => "invalid_frames",
        }
    }
}

impl fmt::Display for ProofError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io { file, detail } => write!(f, "I/O error for {file}: {detail}"),
            Self::Symlink { file } => write!(f, "symbolic link refused for {file}"),
            Self::InvalidFileType { file, detail } => {
                write!(f, "invalid file type for {file}: {detail}")
            }
            Self::InsecurePermissions { file } => {
                write!(f, "insecure permissions or ownership for {file}")
            }
            Self::InvalidDirectoryLayout { detail } => {
                write!(f, "invalid proof directory layout: {detail}")
            }
            Self::FileSizeOutOfBounds { file } => {
                write!(f, "{file} is empty or exceeds its size limit")
            }
            Self::InvalidUtf8 { file } => write!(f, "{file} is not valid UTF-8"),
            Self::SecretBlockDetected { file } => {
                write!(f, "{file} holds an unredacted secret block")
            }
            Self::InvalidJsonl { file, detail } => write!(f, "invalid JSONL in {file}: {detail}"),
            Self::InvalidJson { file, detail } => write!(f, "invalid JSON in {file}: {detail}"),
            Self::InvalidBinding { detail } => write!(f, "invalid take-binding.json: {detail}"),
            Self::HashMismatch { file } => write!(f, "SHA-256 digest mismatch for {file}"),
            Self::InvalidLedger { detail } => write!(f, "invalid take-events.jsonl: {detail}"),
            Self::InvalidGesture { detail } => {
                write!(f, "invalid pointer-gestures.jsonl: {detail}")
            }
            Self::InvalidSession { detail } => write!(f, "invalid session.jsonl: {detail}"),
            Self::InvalidCaptureRecord { detail } => {
                write!(f, "invalid capture record: {detail}")
            }
            Self::InvalidFrames { detail } => write!(f, "invalid frames file: {detail}"),
        }
    }
}

impl Error for ProofError {}

/// Verify an exported four-file take proof directory on disk without mutating it.
pub fn verify_take_proof(
    dir: &Path,
    options: &ProofVerifyOptions,
) -> Result<VerifiedTakeProof, ProofError> {
    let abs_dir = reject_symlinks(dir, "proof_dir")?;
    verify_directory_meta(&abs_dir, options.require_private_permissions)?;
    verify_directory_layout(&abs_dir)?;

    let binding_bytes = read_bounded_file(
        &abs_dir.join("take-binding.json"),
        "take-binding.json",
        MAX_SIDECAR_BYTES,
        options.require_private_permissions,
        false,
    )?;
    let session_bytes = read_bounded_file(
        &abs_dir.join("session.jsonl"),
        "session.jsonl",
        MAX_SIDECAR_BYTES,
        options.require_private_permissions,
        true,
    )?;
    let gestures_bytes = read_bounded_file(
        &abs_dir.join("pointer-gestures.jsonl"),
        "pointer-gestures.jsonl",
        MAX_SIDECAR_BYTES,
        options.require_private_permissions,
        false,
    )?;
    let events_bytes = read_bounded_file(
        &abs_dir.join("take-events.jsonl"),
        "take-events.jsonl",
        MAX_SIDECAR_BYTES,
        options.require_private_permissions,
        false,
    )?;

    let proof_bytes = TakeProofBytes {
        binding: &binding_bytes,
        session: &session_bytes,
        gestures: &gestures_bytes,
        events: &events_bytes,
    };

    if let Some(ext) = &options.external_recorder {
        let abs_media = reject_symlinks(&ext.media, "media")?;
        let media_filename = abs_media
            .file_name()
            .and_then(|name| name.to_str())
            .filter(|name| !name.is_empty())
            .ok_or(ProofError::InvalidCaptureRecord {
                detail: "media path has no valid UTF-8 filename",
            })?;
        let media_bytes = read_bounded_file(&abs_media, "media", MAX_MEDIA_BYTES, false, false)?;
        let capture_bytes = read_bounded_file(
            &ext.capture,
            "capture.json",
            MAX_SIDECAR_BYTES,
            false,
            false,
        )?;
        let frames_bytes =
            read_bounded_file(&ext.frames, "frames.json", MAX_SIDECAR_BYTES, false, false)?;
        let ext_bytes = ExternalRecorderBytes {
            media_filename,
            media: &media_bytes,
            capture: &capture_bytes,
            frames: &frames_bytes,
        };
        verify_take_proof_bytes(&proof_bytes, Some(&ext_bytes))
    } else {
        verify_take_proof_bytes(&proof_bytes, None)
    }
}

/// Verify the raw bytes of an exported take proof and optional external recorder artifacts.
pub fn verify_take_proof_bytes(
    proof: &TakeProofBytes<'_>,
    external_recorder: Option<&ExternalRecorderBytes<'_>>,
) -> Result<VerifiedTakeProof, ProofError> {
    check_byte_bounds(proof.binding, "take-binding.json", MAX_SIDECAR_BYTES, false)?;
    check_byte_bounds(proof.session, "session.jsonl", MAX_SIDECAR_BYTES, true)?;
    check_byte_bounds(
        proof.gestures,
        "pointer-gestures.jsonl",
        MAX_SIDECAR_BYTES,
        false,
    )?;
    check_byte_bounds(proof.events, "take-events.jsonl", MAX_SIDECAR_BYTES, false)?;

    let binding_doc = parse_json_object(proof.binding, "take-binding.json", true)?;
    let binding = validate_binding(&binding_doc)?;

    if sha256_hex(proof.session) != binding.hashes.session_sha256 {
        return Err(ProofError::HashMismatch {
            file: "session.jsonl",
        });
    }
    if sha256_hex(proof.gestures) != binding.hashes.gestures_sha256 {
        return Err(ProofError::HashMismatch {
            file: "pointer-gestures.jsonl",
        });
    }
    if sha256_hex(proof.events) != binding.hashes.events_sha256 {
        return Err(ProofError::HashMismatch {
            file: "take-events.jsonl",
        });
    }

    let event_rows = parse_jsonl_objects(proof.events, "take-events.jsonl")?;
    let gesture_rows = parse_jsonl_objects(proof.gestures, "pointer-gestures.jsonl")?;
    let session_rows = parse_jsonl_objects(proof.session, "session.jsonl")?;

    let ledger = validate_ledger(&event_rows, &binding)?;
    let gesture_summary = validate_gestures(&gesture_rows, &binding, &ledger)?;
    validate_session(&session_rows, &binding, &ledger)?;

    let external_recorder_verified = if let Some(ext) = external_recorder {
        validate_external_recorder(ext, &binding, ledger.take_start_ns, ledger.take_end_ns)?;
        true
    } else {
        false
    };

    Ok(VerifiedTakeProof {
        structural_only: true,
        take_id: binding.take,
        clock: binding.clock,
        window_id: binding.window_id,
        window: binding.window,
        content: binding.content,
        take_start_ns: ledger.take_start_ns,
        take_end_ns: ledger.take_end_ns,
        action_count: ledger.actions.len(),
        interrupted_action_count: ledger.interrupted_action_count,
        gesture_count: gesture_summary.gesture_count,
        unassessed_gesture_count: gesture_summary.unassessed_gesture_count,
        session_line_count: session_rows.len(),
        event_line_count: event_rows.len(),
        hashes: binding.hashes,
        external_recorder_verified,
    })
}

fn check_byte_bounds(
    bytes: &[u8],
    file: &'static str,
    limit: usize,
    allow_empty: bool,
) -> Result<(), ProofError> {
    if bytes.len() > limit || (bytes.is_empty() && !allow_empty) {
        return Err(ProofError::FileSizeOutOfBounds { file });
    }
    Ok(())
}

fn sha256_hex(bytes: &[u8]) -> String {
    let digest = Sha256::digest(bytes);
    let mut out = String::with_capacity(64);
    for byte in digest {
        use std::fmt::Write as _;
        let _ = write!(&mut out, "{byte:02x}");
    }
    out
}

// ---------------------------------------------------------------- filesystem helpers

#[cfg(unix)]
mod unix_sys {
    use std::os::unix::fs::{MetadataExt, OpenOptionsExt};

    #[cfg(target_os = "macos")]
    pub const O_NONBLOCK: i32 = 0x0004;
    #[cfg(target_os = "macos")]
    pub const O_NOFOLLOW: i32 = 0x0100;
    #[cfg(target_os = "macos")]
    pub const O_DIRECTORY: i32 = 0x10_0000;
    #[cfg(target_os = "macos")]
    pub const ELOOP_ERRNO: i32 = 62;

    #[cfg(all(target_os = "linux", any(target_arch = "x86_64", target_arch = "x86")))]
    pub const O_NONBLOCK: i32 = 0x0800;
    #[cfg(all(target_os = "linux", any(target_arch = "x86_64", target_arch = "x86")))]
    pub const O_NOFOLLOW: i32 = 0x2_0000;
    #[cfg(all(target_os = "linux", any(target_arch = "x86_64", target_arch = "x86")))]
    pub const O_DIRECTORY: i32 = 0x1_0000;
    #[cfg(all(target_os = "linux", any(target_arch = "x86_64", target_arch = "x86")))]
    pub const ELOOP_ERRNO: i32 = 40;

    #[cfg(all(target_os = "linux", target_arch = "aarch64"))]
    pub const O_NONBLOCK: i32 = 0x0800;
    #[cfg(all(target_os = "linux", target_arch = "aarch64"))]
    pub const O_NOFOLLOW: i32 = 0x1_0000;
    #[cfg(all(target_os = "linux", target_arch = "aarch64"))]
    pub const O_DIRECTORY: i32 = 0x4000;
    #[cfg(all(target_os = "linux", target_arch = "aarch64"))]
    pub const ELOOP_ERRNO: i32 = 40;

    #[cfg(not(any(
        target_os = "macos",
        all(
            target_os = "linux",
            any(target_arch = "x86_64", target_arch = "x86", target_arch = "aarch64")
        )
    )))]
    pub const O_NONBLOCK: i32 = 0;
    #[cfg(not(any(
        target_os = "macos",
        all(
            target_os = "linux",
            any(target_arch = "x86_64", target_arch = "x86", target_arch = "aarch64")
        )
    )))]
    pub const O_NOFOLLOW: i32 = 0;
    #[cfg(not(any(
        target_os = "macos",
        all(
            target_os = "linux",
            any(target_arch = "x86_64", target_arch = "x86", target_arch = "aarch64")
        )
    )))]
    pub const O_DIRECTORY: i32 = 0;
    #[cfg(not(any(
        target_os = "macos",
        all(
            target_os = "linux",
            any(target_arch = "x86_64", target_arch = "x86", target_arch = "aarch64")
        )
    )))]
    pub const ELOOP_ERRNO: i32 = -1;

    unsafe extern "C" {
        fn getuid() -> u32;
    }

    pub fn current_uid() -> u32 {
        // SAFETY: POSIX `getuid` takes no arguments and always returns the calling process's real UID.
        unsafe { getuid() }
    }

    pub fn apply_open_flags(opts: &mut std::fs::OpenOptions, flags: i32) {
        if flags != 0 {
            opts.custom_flags(flags);
        }
    }

    pub fn is_private(meta: &std::fs::Metadata) -> bool {
        meta.uid() == current_uid() && (meta.mode() & 0o077) == 0
    }

    pub fn has_single_link(meta: &std::fs::Metadata) -> bool {
        meta.nlink() == 1
    }

    pub fn same_inode(a: &std::fs::Metadata, b: &std::fs::Metadata) -> bool {
        a.dev() == b.dev() && a.ino() == b.ino()
    }
}

fn normalize_lexical(path: &Path, file: &'static str) -> Result<PathBuf, ProofError> {
    let base = if path.is_absolute() {
        path.to_path_buf()
    } else {
        std::env::current_dir()
            .map_err(|_| ProofError::Io {
                file,
                detail: "cannot resolve current working directory",
            })?
            .join(path)
    };
    let mut normalized = PathBuf::new();
    for component in base.components() {
        match component {
            Component::Prefix(prefix) => normalized.push(prefix.as_os_str()),
            Component::RootDir => normalized.push(component.as_os_str()),
            Component::CurDir => {}
            Component::ParentDir => {
                normalized.pop();
            }
            Component::Normal(part) => normalized.push(part),
        }
    }
    Ok(normalized)
}

fn reject_symlinks(path: &Path, file: &'static str) -> Result<PathBuf, ProofError> {
    let normalized = normalize_lexical(path, file)?;
    let mut probe = PathBuf::new();
    for component in normalized.components() {
        match component {
            Component::Prefix(prefix) => probe.push(prefix.as_os_str()),
            Component::RootDir => probe.push(component.as_os_str()),
            Component::CurDir | Component::ParentDir => {}
            Component::Normal(part) => {
                probe.push(part);
                let meta = fs::symlink_metadata(&probe).map_err(|_| ProofError::Io {
                    file,
                    detail: "cannot stat path component",
                })?;
                if meta.file_type().is_symlink() {
                    return Err(ProofError::Symlink { file });
                }
            }
        }
    }
    Ok(normalized)
}

fn verify_directory_meta(dir: &Path, require_private: bool) -> Result<(), ProofError> {
    let mut opts = OpenOptions::new();
    opts.read(true);
    #[cfg(unix)]
    unix_sys::apply_open_flags(&mut opts, unix_sys::O_DIRECTORY | unix_sys::O_NOFOLLOW);

    let handle = opts.open(dir).map_err(|err| {
        #[cfg(unix)]
        if err.raw_os_error() == Some(unix_sys::ELOOP_ERRNO) {
            return ProofError::Symlink { file: "proof_dir" };
        }
        if err.kind() == std::io::ErrorKind::NotADirectory {
            return ProofError::InvalidFileType {
                file: "proof_dir",
                detail: "path is not a directory",
            };
        }
        ProofError::Io {
            file: "proof_dir",
            detail: "cannot open proof directory",
        }
    })?;
    let meta = handle.metadata().map_err(|_| ProofError::Io {
        file: "proof_dir",
        detail: "cannot inspect proof directory metadata",
    })?;
    if !meta.file_type().is_dir() {
        return Err(ProofError::InvalidFileType {
            file: "proof_dir",
            detail: "path is not a directory",
        });
    }
    #[cfg(unix)]
    {
        let lstat = fs::symlink_metadata(dir).map_err(|_| ProofError::Io {
            file: "proof_dir",
            detail: "cannot re-stat proof directory",
        })?;
        if lstat.file_type().is_symlink() || !unix_sys::same_inode(&meta, &lstat) {
            return Err(ProofError::Symlink { file: "proof_dir" });
        }
        if require_private && !unix_sys::is_private(&meta) {
            return Err(ProofError::InsecurePermissions { file: "proof_dir" });
        }
    }
    #[cfg(not(unix))]
    let _ = require_private;
    Ok(())
}

fn verify_directory_layout(dir: &Path) -> Result<(), ProofError> {
    let entries = fs::read_dir(dir).map_err(|_| ProofError::Io {
        file: "proof_dir",
        detail: "cannot list proof directory",
    })?;
    let mut found = BTreeSet::new();
    for entry in entries {
        let entry = entry.map_err(|_| ProofError::Io {
            file: "proof_dir",
            detail: "cannot read proof directory entry",
        })?;
        let name_os = entry.file_name();
        let Some(name) = name_os.to_str() else {
            return Err(ProofError::InvalidDirectoryLayout {
                detail: "directory contains a non-UTF-8 entry",
            });
        };
        if !PROOF_FILES.contains(&name) {
            return Err(ProofError::InvalidDirectoryLayout {
                detail: "directory contains an unexpected file or subdirectory",
            });
        }
        if !found.insert(name.to_owned()) {
            return Err(ProofError::InvalidDirectoryLayout {
                detail: "directory contains duplicate file entries",
            });
        }
    }
    if found.len() != PROOF_FILES.len() {
        return Err(ProofError::InvalidDirectoryLayout {
            detail: "directory is missing one or more required proof files",
        });
    }
    Ok(())
}

fn read_bounded_file(
    path: &Path,
    file: &'static str,
    limit: usize,
    require_private: bool,
    allow_empty: bool,
) -> Result<Vec<u8>, ProofError> {
    let abs_path = reject_symlinks(path, file)?;
    let mut opts = OpenOptions::new();
    opts.read(true);
    #[cfg(unix)]
    unix_sys::apply_open_flags(&mut opts, unix_sys::O_NOFOLLOW | unix_sys::O_NONBLOCK);

    let handle = opts.open(&abs_path).map_err(|err| {
        #[cfg(unix)]
        if err.raw_os_error() == Some(unix_sys::ELOOP_ERRNO) {
            return ProofError::Symlink { file };
        }
        let _ = err;
        ProofError::Io {
            file,
            detail: "cannot open file",
        }
    })?;
    let meta = handle.metadata().map_err(|_| ProofError::Io {
        file,
        detail: "cannot inspect file metadata",
    })?;
    if !meta.file_type().is_file() {
        return Err(ProofError::InvalidFileType {
            file,
            detail: "not a regular file",
        });
    }
    #[cfg(unix)]
    {
        if !unix_sys::has_single_link(&meta) {
            return Err(ProofError::InvalidFileType {
                file,
                detail: "hard link count must be 1",
            });
        }
        let lstat = fs::symlink_metadata(&abs_path).map_err(|_| ProofError::Io {
            file,
            detail: "cannot re-stat file",
        })?;
        if lstat.file_type().is_symlink() || !unix_sys::same_inode(&meta, &lstat) {
            return Err(ProofError::Symlink { file });
        }
        if require_private && !unix_sys::is_private(&meta) {
            return Err(ProofError::InsecurePermissions { file });
        }
    }
    #[cfg(not(unix))]
    let _ = require_private;

    if meta.len() > limit as u64 || (meta.len() == 0 && !allow_empty) {
        return Err(ProofError::FileSizeOutOfBounds { file });
    }

    let mut data = Vec::new();
    let max_read = (limit as u64).saturating_add(1);
    handle
        .take(max_read)
        .read_to_end(&mut data)
        .map_err(|_| ProofError::Io {
            file,
            detail: "failed reading file bytes",
        })?;
    check_byte_bounds(&data, file, limit, allow_empty)?;
    Ok(data)
}

// ---------------------------------------------------------------- strict JSON & secret scanning

#[derive(Debug, Clone)]
enum StrictNum {
    Int(i64),
    UInt(u64),
    Float(f64),
}

impl StrictNum {
    fn as_strict_i64(&self) -> Option<i64> {
        match *self {
            Self::Int(v) => Some(v),
            Self::UInt(v) => i64::try_from(v).ok(),
            Self::Float(_) => None,
        }
    }

    fn as_strict_u64(&self) -> Option<u64> {
        match *self {
            Self::UInt(v) => Some(v),
            Self::Int(v) if v >= 0 => Some(v as u64),
            Self::Int(_) | Self::Float(_) => None,
        }
    }

    fn as_finite_f64(&self) -> Option<f64> {
        let v = match *self {
            Self::Int(i) => i as f64,
            Self::UInt(u) => u as f64,
            Self::Float(f) => f,
        };
        if v.is_finite() { Some(v) } else { None }
    }
}

#[derive(Debug, Clone)]
enum StrictJson {
    Null,
    Bool(bool),
    Num(StrictNum),
    Str(String),
    Array(Vec<StrictJson>),
    Object(BTreeMap<String, StrictJson>),
}

type JsonObject = BTreeMap<String, StrictJson>;

impl StrictJson {
    fn as_object(&self) -> Option<&JsonObject> {
        match self {
            Self::Object(map) => Some(map),
            _ => None,
        }
    }

    fn as_array(&self) -> Option<&[StrictJson]> {
        match self {
            Self::Array(arr) => Some(arr),
            _ => None,
        }
    }

    fn as_str(&self) -> Option<&str> {
        match self {
            Self::Str(s) => Some(s.as_str()),
            _ => None,
        }
    }

    fn as_bool(&self) -> Option<bool> {
        match self {
            Self::Bool(b) => Some(*b),
            _ => None,
        }
    }

    fn as_strict_i64(&self) -> Option<i64> {
        match self {
            Self::Num(n) => n.as_strict_i64(),
            _ => None,
        }
    }

    fn as_strict_u64(&self) -> Option<u64> {
        match self {
            Self::Num(n) => n.as_strict_u64(),
            _ => None,
        }
    }

    fn as_finite_f64(&self) -> Option<f64> {
        match self {
            Self::Num(n) => n.as_finite_f64(),
            _ => None,
        }
    }

    fn is_null(&self) -> bool {
        matches!(self, Self::Null)
    }

    fn contains_secret_block(&self) -> bool {
        match self {
            Self::Null | Self::Bool(_) | Self::Num(_) => false,
            Self::Str(s) => has_secret_block(s),
            Self::Array(arr) => arr.iter().any(Self::contains_secret_block),
            Self::Object(map) => map
                .iter()
                .any(|(k, v)| has_secret_block(k) || v.contains_secret_block()),
        }
    }
}

impl<'de> Deserialize<'de> for StrictJson {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct StrictJsonVisitor;

        impl<'de> Visitor<'de> for StrictJsonVisitor {
            type Value = StrictJson;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a valid JSON value without duplicate object keys")
            }

            fn visit_bool<E: de::Error>(self, v: bool) -> Result<Self::Value, E> {
                Ok(StrictJson::Bool(v))
            }

            fn visit_i64<E: de::Error>(self, v: i64) -> Result<Self::Value, E> {
                Ok(StrictJson::Num(StrictNum::Int(v)))
            }

            fn visit_u64<E: de::Error>(self, v: u64) -> Result<Self::Value, E> {
                Ok(StrictJson::Num(StrictNum::UInt(v)))
            }

            fn visit_f64<E: de::Error>(self, v: f64) -> Result<Self::Value, E> {
                if !v.is_finite() {
                    return Err(E::custom("non-finite float"));
                }
                Ok(StrictJson::Num(StrictNum::Float(v)))
            }

            fn visit_str<E: de::Error>(self, v: &str) -> Result<Self::Value, E> {
                Ok(StrictJson::Str(v.to_owned()))
            }

            fn visit_string<E: de::Error>(self, v: String) -> Result<Self::Value, E> {
                Ok(StrictJson::Str(v))
            }

            fn visit_unit<E: de::Error>(self) -> Result<Self::Value, E> {
                Ok(StrictJson::Null)
            }

            fn visit_none<E: de::Error>(self) -> Result<Self::Value, E> {
                Ok(StrictJson::Null)
            }

            fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<Self::Value, A::Error> {
                let mut out = Vec::new();
                while let Some(elem) = seq.next_element::<StrictJson>()? {
                    out.push(elem);
                }
                Ok(StrictJson::Array(out))
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut out = BTreeMap::new();
                while let Some((key, value)) = map.next_entry::<String, StrictJson>()? {
                    if out.contains_key(&key) {
                        return Err(de::Error::custom("duplicate JSON object key"));
                    }
                    out.insert(key, value);
                }
                Ok(StrictJson::Object(out))
            }
        }

        deserializer.deserialize_any(StrictJsonVisitor)
    }
}

fn find_secret_close(low: &str, from: usize) -> Option<(usize, usize)> {
    let mut search = from;
    while let Some(rel) = low[search..].find("</secret") {
        let start = search + rel;
        let mut idx = start + "</secret".len();
        for ch in low[idx..].chars() {
            if ch.is_whitespace() {
                idx += ch.len_utf8();
            } else if ch == '>' {
                return Some((start, idx + 1));
            } else {
                break;
            }
        }
        search = start + "</secret".len();
    }
    None
}

fn has_secret_block(text: &str) -> bool {
    let low = text.to_lowercase();
    let mut at = 0;
    while let Some(rel) = low[at..].find("<secret") {
        let open = at + rel;
        let after = open + "<secret".len();
        if after >= low.len() {
            return false;
        }
        let next_ch = match low[after..].chars().next() {
            Some(ch) => ch,
            None => return false,
        };
        let inner = if next_ch == '>' {
            after + 1
        } else if next_ch.is_whitespace() {
            match low[after..].find('>') {
                Some(end_rel) => after + end_rel + 1,
                None => {
                    at = after;
                    continue;
                }
            }
        } else {
            at = after;
            continue;
        };
        let Some((close_start, close_end)) = find_secret_close(&low, inner) else {
            return false;
        };
        if close_start > inner {
            return true;
        }
        at = close_end;
    }
    false
}

fn parse_json_object(
    bytes: &[u8],
    file: &'static str,
    check_secrets: bool,
) -> Result<JsonObject, ProofError> {
    let text = std::str::from_utf8(bytes).map_err(|_| ProofError::InvalidUtf8 { file })?;
    if check_secrets && has_secret_block(text) {
        return Err(ProofError::SecretBlockDetected { file });
    }
    let val: StrictJson = serde_json::from_str(text).map_err(|_| ProofError::InvalidJson {
        file,
        detail: "malformed JSON or duplicate object key",
    })?;
    if check_secrets && val.contains_secret_block() {
        return Err(ProofError::SecretBlockDetected { file });
    }
    match val {
        StrictJson::Object(map) => Ok(map),
        _ => Err(ProofError::InvalidJson {
            file,
            detail: "root value must be a JSON object",
        }),
    }
}

fn parse_jsonl_objects(bytes: &[u8], file: &'static str) -> Result<Vec<JsonObject>, ProofError> {
    let text = std::str::from_utf8(bytes).map_err(|_| ProofError::InvalidUtf8 { file })?;
    if has_secret_block(text) {
        return Err(ProofError::SecretBlockDetected { file });
    }
    if text.is_empty() {
        return Ok(Vec::new());
    }
    if !text.ends_with('\n') {
        return Err(ProofError::InvalidJsonl {
            file,
            detail: "non-empty JSONL must end with a trailing newline",
        });
    }
    let body = &text[..text.len() - 1];
    let mut rows = Vec::new();
    for line in body.split('\n') {
        if rows.len() >= MAX_JSONL_LINES {
            return Err(ProofError::InvalidJsonl {
                file,
                detail: "exceeds maximum JSONL line count",
            });
        }
        let val: StrictJson = serde_json::from_str(line).map_err(|_| ProofError::InvalidJson {
            file,
            detail: "malformed JSONL row or duplicate object key",
        })?;
        if val.contains_secret_block() {
            return Err(ProofError::SecretBlockDetected { file });
        }
        match val {
            StrictJson::Object(map) => rows.push(map),
            _ => {
                return Err(ProofError::InvalidJson {
                    file,
                    detail: "JSONL row must be a JSON object",
                });
            }
        }
    }
    Ok(rows)
}

// ---------------------------------------------------------------- primitive value validators

fn is_canonical_uuid(s: &str) -> bool {
    let b = s.as_bytes();
    if b.len() != 36 {
        return false;
    }
    for (idx, &ch) in b.iter().enumerate() {
        if idx == 8 || idx == 13 || idx == 18 || idx == 23 {
            if ch != b'-' {
                return false;
            }
        } else if !matches!(ch, b'0'..=b'9' | b'a'..=b'f') {
            return false;
        }
    }
    true
}

fn is_sha256_hex(s: &str) -> bool {
    let b = s.as_bytes();
    b.len() == 64 && b.iter().all(|&ch| matches!(ch, b'0'..=b'9' | b'a'..=b'f'))
}

fn is_token(s: &str) -> bool {
    let b = s.as_bytes();
    if b.is_empty() || b.len() > 64 {
        return false;
    }
    if !b[0].is_ascii_lowercase() {
        return false;
    }
    b[1..]
        .iter()
        .all(|&ch| ch.is_ascii_lowercase() || ch.is_ascii_digit() || ch == b'_' || ch == b'-')
}

fn is_ident(s: &str) -> bool {
    let b = s.as_bytes();
    if b.is_empty() || b.len() > 64 {
        return false;
    }
    if !(b[0].is_ascii_alphabetic() || b[0] == b'_') {
        return false;
    }
    b[1..]
        .iter()
        .all(|&ch| ch.is_ascii_alphanumeric() || ch == b'_')
}

fn parse_coord(v: &StrictJson) -> Option<f64> {
    v.as_finite_f64().filter(|x| x.abs() <= MAX_COORDINATE)
}

fn is_point(v: &StrictJson) -> bool {
    match v.as_array() {
        Some(arr) if arr.len() == 2 => {
            parse_coord(&arr[0]).is_some() && parse_coord(&arr[1]).is_some()
        }
        _ => false,
    }
}

fn parse_rect(v: &StrictJson) -> Option<[f64; 4]> {
    let arr = v.as_array()?;
    if arr.len() != 4 {
        return None;
    }
    let x = parse_coord(&arr[0])?;
    let y = parse_coord(&arr[1])?;
    let w = parse_coord(&arr[2])?;
    let h = parse_coord(&arr[3])?;
    if w > 0.0 && h > 0.0 {
        Some([x, y, w, h])
    } else {
        None
    }
}

fn is_positive_scale(v: &StrictJson) -> bool {
    if v.is_null() {
        return true;
    }
    matches!(v.as_finite_f64(), Some(s) if s > 0.0)
}

fn is_safe_value(v: &StrictJson) -> bool {
    match v {
        StrictJson::Null | StrictJson::Bool(_) => true,
        StrictJson::Num(n) => n.as_finite_f64().is_some(),
        StrictJson::Str(s) => is_token(s),
        StrictJson::Array(arr) => arr.iter().all(is_safe_value),
        StrictJson::Object(map) => map.iter().all(|(k, x)| is_token(k) && is_safe_value(x)),
    }
}

fn is_valid_outcome(s: &str) -> bool {
    if GESTURE_OUTCOMES.contains(&s) {
        return true;
    }
    let Some((prefix, cause)) = s.split_once(':') else {
        return false;
    };
    matches!(prefix, "refused" | "aborted" | "error" | "exception")
        && (is_token(cause) || is_ident(cause))
}

fn is_valid_planner_version(s: &str) -> bool {
    let (main, suffix) = match s.split_once("+footwork.") {
        Some((m, suf)) => (m, Some(suf)),
        None => (s, None),
    };
    let mut parts = main.split('.');
    let mut count = 0usize;
    for part in &mut parts {
        if part.is_empty() || !part.bytes().all(|b| b.is_ascii_digit()) {
            return false;
        }
        count += 1;
    }
    if count < 2 {
        return false;
    }
    if let Some(suf) = suffix {
        if suf.is_empty()
            || !suf
                .bytes()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'.')
        {
            return false;
        }
    }
    true
}

fn is_seed_number(s: &str) -> bool {
    let b = s.as_bytes();
    let mut i = 0;
    if b.get(i) == Some(&b'-') {
        i += 1;
    }
    let int_start = i;
    while matches!(b.get(i), Some(c) if c.is_ascii_digit()) {
        i += 1;
    }
    if i == int_start {
        return false;
    }
    if b.get(i) == Some(&b'.') {
        i += 1;
        let frac_start = i;
        while matches!(b.get(i), Some(c) if c.is_ascii_digit()) {
            i += 1;
        }
        if i == frac_start {
            return false;
        }
    }
    if b.get(i) == Some(&b'e') {
        i += 1;
        if matches!(b.get(i), Some(b'+' | b'-')) {
            i += 1;
        }
        let exp_start = i;
        while matches!(b.get(i), Some(c) if c.is_ascii_digit()) {
            i += 1;
        }
        if i == exp_start {
            return false;
        }
    }
    i == b.len()
}

fn is_seed_pair(s: &str) -> bool {
    let Some((a, b)) = s.split_once(',') else {
        return false;
    };
    !b.contains(',') && is_seed_number(a) && is_seed_number(b)
}

fn is_valid_seed(s: &str) -> bool {
    if s == "filmed" {
        return true;
    }
    let parts: Vec<&str> = s.split('|').collect();
    match parts.as_slice() {
        ["glide", digits, p1, p2] => {
            !digits.is_empty()
                && digits.bytes().all(|b| b.is_ascii_digit())
                && is_seed_pair(p1)
                && is_seed_pair(p2)
        }
        ["glide", digits, p1, p2, "approach"] => {
            !digits.is_empty()
                && digits.bytes().all(|b| b.is_ascii_digit())
                && is_seed_pair(p1)
                && is_seed_pair(p2)
        }
        ["drag-points", p1, p2] => is_seed_pair(p1) && is_seed_pair(p2),
        ["drag-points", p1, p2, "approach"] => is_seed_pair(p1) && is_seed_pair(p2),
        _ => false,
    }
}

// ---------------------------------------------------------------- take-binding.json

struct ParsedBinding {
    take: String,
    clock: String,
    window_id: u64,
    window: [f64; 4],
    content: [f64; 4],
    hashes: BindingHashes,
}

fn require_binding_hash(doc: &JsonObject, key: &'static str) -> Result<String, ProofError> {
    let val = doc
        .get(key)
        .and_then(StrictJson::as_str)
        .ok_or(ProofError::InvalidBinding {
            detail: "missing or non-string SHA-256 field",
        })?;
    if !is_sha256_hex(val) {
        return Err(ProofError::InvalidBinding {
            detail: "SHA-256 field must be 64 lowercase hex characters",
        });
    }
    Ok(val.to_owned())
}

fn validate_binding(doc: &JsonObject) -> Result<ParsedBinding, ProofError> {
    if doc.len() != BINDING_KEYS.len() || !BINDING_KEYS.iter().all(|k| doc.contains_key(*k)) {
        return Err(ProofError::InvalidBinding {
            detail: "binding must contain the exact 12 required keys",
        });
    }
    let schema =
        doc.get("schema")
            .and_then(StrictJson::as_str)
            .ok_or(ProofError::InvalidBinding {
                detail: "schema must be a string",
            })?;
    if schema != BINDING_SCHEMA_V1 {
        return Err(ProofError::InvalidBinding {
            detail: "unsupported binding schema",
        });
    }

    let take = doc
        .get("take")
        .and_then(StrictJson::as_str)
        .filter(|s| is_canonical_uuid(s))
        .ok_or(ProofError::InvalidBinding {
            detail: "take must be a canonical lowercase UUID",
        })?
        .to_owned();

    let clock = doc
        .get("clock")
        .and_then(StrictJson::as_str)
        .filter(|c| CLOCKS.contains(c))
        .ok_or(ProofError::InvalidBinding {
            detail: "unsupported host clock",
        })?
        .to_owned();

    let window_id = doc
        .get("window_id")
        .and_then(StrictJson::as_strict_u64)
        .filter(|&id| id > 0)
        .ok_or(ProofError::InvalidBinding {
            detail: "window_id must be a positive integer",
        })?;

    let window = doc
        .get("window")
        .and_then(parse_rect)
        .ok_or(ProofError::InvalidBinding {
            detail: "window must be a finite positive rectangle",
        })?;
    let content = doc
        .get("content")
        .and_then(parse_rect)
        .ok_or(ProofError::InvalidBinding {
            detail: "content must be a finite positive rectangle",
        })?;

    let hashes = BindingHashes {
        media_sha256: require_binding_hash(doc, "media_sha256")?,
        capture_sha256: require_binding_hash(doc, "capture_sha256")?,
        frames_sha256: require_binding_hash(doc, "frames_sha256")?,
        session_sha256: require_binding_hash(doc, "session_sha256")?,
        gestures_sha256: require_binding_hash(doc, "gestures_sha256")?,
        events_sha256: require_binding_hash(doc, "events_sha256")?,
    };

    Ok(ParsedBinding {
        take,
        clock,
        window_id,
        window,
        content,
        hashes,
    })
}

// ---------------------------------------------------------------- take-events.jsonl

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum GestureAssessment {
    PointerArrived,
    GestureUnassessed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum ReleaseStatus {
    Clean,
    Uncertain,
}

struct ActionFacts {
    action_id: String,
    target: String,
    start_ns: i64,
    end_ns: i64,
    gestures: BTreeMap<String, GestureAssessment>,
    releases: BTreeMap<String, ReleaseStatus>,
    gesture_kinds: BTreeMap<String, String>,
    gesture_completeness: BTreeMap<String, String>,
}

struct ValidatedLedger {
    take_start_ns: i64,
    take_end_ns: i64,
    take_start_profile: Option<String>,
    actions: BTreeMap<String, ActionFacts>,
    interrupted_action_count: usize,
    total_assessed_gestures: usize,
}

fn validate_ledger(
    rows: &[JsonObject],
    binding: &ParsedBinding,
) -> Result<ValidatedLedger, ProofError> {
    if rows.len() < 2 {
        return Err(ProofError::InvalidLedger {
            detail: "ledger must contain at least take_start and take_end rows",
        });
    }
    if rows[0].get("what").and_then(StrictJson::as_str) != Some("take_start")
        || rows[rows.len() - 1]
            .get("what")
            .and_then(StrictJson::as_str)
            != Some("take_end")
    {
        return Err(ProofError::InvalidLedger {
            detail: "ledger must begin with take_start and end with take_end",
        });
    }

    let start_ns = rows[0]
        .get("host_ns")
        .and_then(StrictJson::as_strict_i64)
        .ok_or(ProofError::InvalidLedger {
            detail: "take_start missing integer host_ns",
        })?;
    let end_ns = rows[rows.len() - 1]
        .get("host_ns")
        .and_then(StrictJson::as_strict_i64)
        .ok_or(ProofError::InvalidLedger {
            detail: "take_end missing integer host_ns",
        })?;

    let mut actions: BTreeMap<String, ActionFacts> = BTreeMap::new();
    let mut current: Option<ActionFacts> = None;
    let mut referenced_gestures: Vec<(String, String)> = Vec::new();
    let mut last_ns = start_ns;
    let mut interrupted_action_count = 0usize;
    let mut total_assessed_gestures = 0usize;
    let take_start_profile = rows[0]
        .get("profile")
        .and_then(StrictJson::as_str)
        .map(ToOwned::to_owned);

    for (i, row) in rows.iter().enumerate() {
        for key in row.keys() {
            if !LEDGER_KEYS.contains(&key.as_str()) {
                return Err(ProofError::InvalidLedger {
                    detail: "ledger row contains an unallowlisted key",
                });
            }
        }

        let schema = row.get("schema").and_then(StrictJson::as_str);
        let take = row.get("take").and_then(StrictJson::as_str);
        let clock = row.get("clock").and_then(StrictJson::as_str);
        let what = row.get("what").and_then(StrictJson::as_str);
        let host_ns = row.get("host_ns").and_then(StrictJson::as_strict_i64);
        let t_s = row.get("t_s").and_then(StrictJson::as_finite_f64);
        let uncertainty_ns = row
            .get("uncertainty_ns")
            .and_then(StrictJson::as_strict_i64);

        let (Some(what), Some(host_ns), Some(t_s), Some(uncertainty_ns)) =
            (what, host_ns, t_s, uncertainty_ns)
        else {
            return Err(ProofError::InvalidLedger {
                detail: "ledger row missing required core fields",
            });
        };

        let expected_t_s = ((host_ns as i128) - (start_ns as i128)) as f64 / 1e9;
        if schema != Some(TAKE_SCHEMA_V1)
            || take != Some(binding.take.as_str())
            || clock != Some(binding.clock.as_str())
            || !LEDGER_EVENTS.contains(&what)
            || host_ns < last_ns
            || t_s != expected_t_s
            || uncertainty_ns < 0
        {
            return Err(ProofError::InvalidLedger {
                detail: "ledger row is inconsistent with take metadata or monotonic timing",
            });
        }
        last_ns = host_ns;

        for (k, v) in row {
            if LEDGER_ID_KEYS.contains(&k.as_str()) {
                let valid = v.as_str().is_some_and(is_canonical_uuid);
                if !valid {
                    return Err(ProofError::InvalidLedger {
                        detail: "ledger identifier field must be a canonical lowercase UUID",
                    });
                }
            } else if k != "schema" && k != "clock" && !is_safe_value(v) {
                return Err(ProofError::InvalidLedger {
                    detail: "ledger row carries disallowed free text",
                });
            }
        }

        if what == "take_start" || what == "take_end" {
            let valid_pos =
                (i == 0 && what == "take_start") || (i == rows.len() - 1 && what == "take_end");
            if !valid_pos
                || current.is_some()
                || row.contains_key("action_id")
                || row.contains_key("gesture_id")
            {
                return Err(ProofError::InvalidLedger {
                    detail: "misplaced take boundary row or boundary carrying action_id/gesture_id",
                });
            }
        } else if what == "action_start" {
            let aid = row.get("action_id").and_then(StrictJson::as_str).ok_or(
                ProofError::InvalidLedger {
                    detail: "action_start missing action_id",
                },
            )?;
            let target = row.get("target").and_then(StrictJson::as_str).ok_or(
                ProofError::InvalidLedger {
                    detail: "action_start missing target",
                },
            )?;
            if current.is_some() || actions.contains_key(aid) || row.contains_key("gesture_id") {
                return Err(ProofError::InvalidLedger {
                    detail: "invalid nested, duplicate, or gesture-bearing action_start",
                });
            }
            current = Some(ActionFacts {
                action_id: aid.to_owned(),
                target: target.to_owned(),
                start_ns: host_ns,
                end_ns: host_ns,
                gestures: BTreeMap::new(),
                releases: BTreeMap::new(),
                gesture_kinds: BTreeMap::new(),
                gesture_completeness: BTreeMap::new(),
            });
        } else {
            let Some(act) = current.as_mut() else {
                return Err(ProofError::InvalidLedger {
                    detail: "ledger action event lies outside an open action",
                });
            };
            let aid = row.get("action_id").and_then(StrictJson::as_str);
            let target = row.get("target").and_then(StrictJson::as_str);
            if aid != Some(act.action_id.as_str()) || target != Some(act.target.as_str()) {
                return Err(ProofError::InvalidLedger {
                    detail: "ledger event action_id or target disagrees with open action",
                });
            }

            if let Some(gid) = row.get("gesture_id").and_then(StrictJson::as_str) {
                referenced_gestures.push((act.action_id.clone(), gid.to_owned()));
                if let Some(kind) = row.get("kind").and_then(StrictJson::as_str) {
                    if let Some(prev) = act.gesture_kinds.get(gid) {
                        if prev != kind {
                            return Err(ProofError::InvalidLedger {
                                detail: "conflicting gesture kind in ledger",
                            });
                        }
                    } else {
                        act.gesture_kinds.insert(gid.to_owned(), kind.to_owned());
                    }
                }
                if let Some(comp) = row.get("completeness").and_then(StrictJson::as_str) {
                    if let Some(prev) = act.gesture_completeness.get(gid) {
                        if prev != comp {
                            return Err(ProofError::InvalidLedger {
                                detail: "conflicting gesture completeness in ledger",
                            });
                        }
                    } else {
                        act.gesture_completeness
                            .insert(gid.to_owned(), comp.to_owned());
                    }
                }

                if what == "pointer_arrived" || what == "gesture_unassessed" {
                    let assessment = if what == "pointer_arrived" {
                        GestureAssessment::PointerArrived
                    } else {
                        GestureAssessment::GestureUnassessed
                    };
                    if act.gestures.insert(gid.to_owned(), assessment).is_some() {
                        return Err(ProofError::InvalidLedger {
                            detail: "gesture assessed more than once in ledger",
                        });
                    }
                    total_assessed_gestures += 1;
                } else if what == "release" {
                    let release_status = match row.get("status").and_then(StrictJson::as_str) {
                        Some("clean") => ReleaseStatus::Clean,
                        Some("uncertain") => ReleaseStatus::Uncertain,
                        _ => {
                            return Err(ProofError::InvalidLedger {
                                detail: "release event requires status clean or uncertain",
                            });
                        }
                    };
                    if act
                        .releases
                        .insert(gid.to_owned(), release_status)
                        .is_some()
                    {
                        return Err(ProofError::InvalidLedger {
                            detail: "duplicate release event for the same gesture",
                        });
                    }
                }
            } else if what == "pointer_arrived" || what == "gesture_unassessed" || what == "release"
            {
                return Err(ProofError::InvalidLedger {
                    detail: "gesture assessment or release event missing gesture_id",
                });
            }

            if what == "action_end" {
                let status = row.get("status").and_then(StrictJson::as_str);
                let gesture_count = row.get("gesture_count").and_then(StrictJson::as_strict_u64);
                let (Some(status), Some(gesture_count)) = (status, gesture_count) else {
                    return Err(ProofError::InvalidLedger {
                        detail: "action_end missing valid status or integer gesture_count",
                    });
                };
                if status != "returned" && status != "interrupted" {
                    return Err(ProofError::InvalidLedger {
                        detail: "action_end status must be returned or interrupted",
                    });
                }
                if gesture_count != act.gestures.len() as u64 {
                    return Err(ProofError::InvalidLedger {
                        detail: "action_end gesture_count disagrees with assessed gestures",
                    });
                }
                if status == "interrupted" {
                    interrupted_action_count += 1;
                }
                let mut finished = current.take().expect("checked above");
                finished.end_ns = host_ns;
                actions.insert(finished.action_id.clone(), finished);
            }
        }
    }

    if current.is_some() {
        return Err(ProofError::InvalidLedger {
            detail: "ledger contains an unclosed action",
        });
    }

    for (aid, gid) in &referenced_gestures {
        let assessed = actions
            .get(aid)
            .is_some_and(|act| act.gestures.contains_key(gid));
        if !assessed {
            return Err(ProofError::InvalidLedger {
                detail: "ledger gesture event has no assessment",
            });
        }
    }

    Ok(ValidatedLedger {
        take_start_ns: start_ns,
        take_end_ns: end_ns,
        take_start_profile,
        actions,
        interrupted_action_count,
        total_assessed_gestures,
    })
}

// ---------------------------------------------------------------- pointer-gestures.jsonl

struct GestureSummary {
    gesture_count: usize,
    unassessed_gesture_count: usize,
}

fn is_allowed_gesture_key(key: &str) -> bool {
    GESTURE_ALLOWED_KEYS.contains(&key) || key == "dwell" || key == "planning"
}

fn validate_gestures(
    rows: &[JsonObject],
    binding: &ParsedBinding,
    ledger: &ValidatedLedger,
) -> Result<GestureSummary, ProofError> {
    if rows.is_empty() {
        return Err(ProofError::InvalidGesture {
            detail: "pointer-gestures.jsonl must contain at least one gesture",
        });
    }

    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut unassessed_gesture_count = 0usize;
    let mut capture_dwell_decl: Option<(f64, f64)> = None;
    let mut moving_approaches_without_capture_dwell = false;

    for row in rows {
        for key in row.keys() {
            if !is_allowed_gesture_key(key) {
                return Err(ProofError::InvalidGesture {
                    detail: "pointer gesture contains an unallowlisted key",
                });
            }
        }

        let take = row.get("take").and_then(StrictJson::as_str);
        let aid = row.get("action_id").and_then(StrictJson::as_str);
        let (Some(take), Some(aid)) = (take, aid) else {
            return Err(ProofError::InvalidGesture {
                detail: "gesture missing take or action_id",
            });
        };
        if take != binding.take {
            return Err(ProofError::InvalidGesture {
                detail: "gesture take disagrees with take-binding.json",
            });
        }
        let Some(act) = ledger.actions.get(aid) else {
            return Err(ProofError::InvalidGesture {
                detail: "gesture action_id not present in ledger",
            });
        };

        let gid = row
            .get("gesture_id")
            .and_then(StrictJson::as_str)
            .filter(|s| is_canonical_uuid(s))
            .ok_or(ProofError::InvalidGesture {
                detail: "gesture_id must be a canonical lowercase UUID",
            })?;
        if seen.contains(gid) {
            return Err(ProofError::InvalidGesture {
                detail: "duplicate gesture_id in pointer-gestures.jsonl",
            });
        }
        let Some(&assessment) = act.gestures.get(gid) else {
            return Err(ProofError::InvalidGesture {
                detail: "gesture_id is not assessed in its ledger action",
            });
        };
        seen.insert(gid.to_owned());
        if assessment == GestureAssessment::GestureUnassessed {
            unassessed_gesture_count += 1;
        }

        if row.get("label").and_then(StrictJson::as_str) != Some(act.target.as_str()) {
            return Err(ProofError::InvalidGesture {
                detail: "gesture label disagrees with action target UUID",
            });
        }

        let schema = row.get("schema").and_then(StrictJson::as_str);
        let clock = row.get("clock").and_then(StrictJson::as_str);
        let timestamp_unit = row.get("timestamp_unit").and_then(StrictJson::as_str);
        let kind = row.get("kind").and_then(StrictJson::as_str);
        let outcome = row.get("outcome").and_then(StrictJson::as_str);
        let completeness = row.get("completeness").and_then(StrictJson::as_str);
        let geometry_complete = row.get("geometry_complete").and_then(StrictJson::as_bool);
        let backing_scale = row.get("backing_scale");

        let (Some(kind), Some(outcome), Some(completeness), Some(geometry_complete), Some(scale)) = (
            kind,
            outcome,
            completeness,
            geometry_complete,
            backing_scale,
        ) else {
            return Err(ProofError::InvalidGesture {
                detail: "gesture missing required core fields",
            });
        };

        if schema != Some(GESTURE_SCHEMA_V1)
            || clock != Some(binding.clock.as_str())
            || timestamp_unit != Some("ns")
            || !is_token(kind)
            || !is_valid_outcome(outcome)
            || !GESTURE_COMPLETENESS.contains(&completeness)
            || !is_positive_scale(scale)
            || (geometry_complete && scale.is_null())
        {
            return Err(ProofError::InvalidGesture {
                detail: "gesture core fields are malformed",
            });
        }

        if let Some(ledger_kind) = act.gesture_kinds.get(gid) {
            if ledger_kind != kind {
                return Err(ProofError::InvalidGesture {
                    detail: "gesture kind disagrees with ledger assessment",
                });
            }
        }
        if let Some(ledger_comp) = act.gesture_completeness.get(gid) {
            if ledger_comp != completeness {
                return Err(ProofError::InvalidGesture {
                    detail: "gesture completeness disagrees with ledger assessment",
                });
            }
        }

        let lo = act.start_ns;
        let hi = act.end_ns;
        let within = |ns: i64| lo <= ns && ns <= hi;

        for k in [
            "start",
            "requested_target",
            "final_location",
            "window_origin",
            "content_origin",
        ] {
            if let Some(v) = row.get(k) {
                if !v.is_null() && !is_point(v) {
                    return Err(ProofError::InvalidGesture {
                        detail: "gesture point field is malformed",
                    });
                }
            }
        }

        for k in [
            "recording_started_ns",
            "t0_ns",
            "playback_started_ns",
            "final_measured_ns",
        ] {
            if let Some(v) = row.get(k) {
                if !v.is_null() {
                    let Some(ns) = v.as_strict_i64() else {
                        return Err(ProofError::InvalidGesture {
                            detail: "gesture timestamp field must be an integer",
                        });
                    };
                    if (k == "recording_started_ns" || k == "final_measured_ns") && !within(ns) {
                        return Err(ProofError::InvalidGesture {
                            detail: "gesture timestamp falls outside its action interval",
                        });
                    }
                }
            }
        }

        if let Some(v) = row.get("clock_mapping_uncertainty_ns") {
            if !v.is_null() && !matches!(v.as_strict_i64(), Some(n) if n >= 0) {
                return Err(ProofError::InvalidGesture {
                    detail: "clock_mapping_uncertainty_ns must be a non-negative integer",
                });
            }
        }

        if let Some(s) = row.get("space") {
            validate_space(s)?;
        }

        if let Some(ps) = row.get("planned_samples") {
            validate_planned_samples(ps)?;
        }

        let posted_info = if let Some(ps) = row.get("posted_samples") {
            validate_posted_samples(ps, completeness, lo, hi)?
        } else {
            PostedSamplesInfo::default()
        };

        if let Some(ds) = row.get("displays") {
            validate_displays(ds)?;
        }

        let has_post_errors = if let Some(es) = row.get("post_errors") {
            validate_post_errors(es)?
        } else {
            false
        };

        for k in ["metadata_error", "final_measurement_error"] {
            if let Some(v) = row.get(k) {
                if !v.as_str().is_some_and(is_ident) {
                    return Err(ProofError::InvalidGesture {
                        detail: "gesture error field must be an exception identifier",
                    });
                }
            }
        }

        let claim_kept = parse_optional_nullable_bool(row, "claim_kept")?;
        let extra_release = parse_optional_nullable_bool(row, "extra_release")?;

        if let Some(v) = row.get("target_rect") {
            if !v.is_null() && parse_rect(v).is_none() {
                return Err(ProofError::InvalidGesture {
                    detail: "gesture target_rect is malformed",
                });
            }
        }

        for k in ["posted", "max_gap_s"] {
            if let Some(v) = row.get(k) {
                if !v.is_null() && v.as_finite_f64().is_none() {
                    return Err(ProofError::InvalidGesture {
                        detail: "gesture numeric summary field is malformed",
                    });
                }
            }
        }

        if let Some(v) = row.get("lateness_s") {
            if !v.is_null() {
                let Some(arr) = v.as_array() else {
                    return Err(ProofError::InvalidGesture {
                        detail: "gesture lateness_s must be an array of finite numbers",
                    });
                };
                if !arr
                    .iter()
                    .all(|x| matches!(x.as_finite_f64(), Some(val) if val.abs() <= 1.0e6))
                {
                    return Err(ProofError::InvalidGesture {
                        detail: "gesture lateness_s contains an invalid value",
                    });
                }
            }
        }

        if let Some(v) = row.get("causes") {
            if !v.is_null() {
                let ok = (v.as_array().is_some() || v.as_object().is_some()) && is_safe_value(v);
                if !ok {
                    return Err(ProofError::InvalidGesture {
                        detail: "gesture causes must be null or a free-text-free container",
                    });
                }
            }
        }

        // Drag release cross-validation against ledger.
        if kind == "drag" {
            let Some(&release_status) = act.releases.get(gid) else {
                return Err(ProofError::InvalidGesture {
                    detail: "drag gesture is missing a release event in ledger",
                });
            };
            let clean_drag = outcome == "dropped"
                && completeness == "complete"
                && !has_post_errors
                && claim_kept != Some(true)
                && extra_release != Some(true)
                && posted_info.down_count == 1
                && posted_info.up_count == 1
                && posted_info.last_event_is_up;
            if release_status == ReleaseStatus::Clean && !clean_drag {
                return Err(ProofError::InvalidGesture {
                    detail: "clean drag release in ledger contradicts gesture evidence",
                });
            }
            if assessment == GestureAssessment::PointerArrived
                && (release_status != ReleaseStatus::Clean || !clean_drag)
            {
                return Err(ProofError::InvalidGesture {
                    detail: "drag pointer_arrived requires clean release evidence",
                });
            }
        }

        let is_moving_dwell_approach = kind == "approach"
            && posted_info.has_move
            && (outcome == "arrived" || outcome == "exception:dwell");

        if let Some(dwell_val) = row.get("dwell") {
            let decl = validate_dwell(
                dwell_val,
                lo,
                hi,
                is_moving_dwell_approach,
                ledger.take_start_profile.as_deref(),
            )?;
            if let Some((fps, base)) = decl {
                if let Some((prev_fps, prev_base)) = capture_dwell_decl {
                    if prev_fps != fps || prev_base != base {
                        return Err(ProofError::InvalidGesture {
                            detail: "capture dwell settings differ across gestures in one take",
                        });
                    }
                } else {
                    capture_dwell_decl = Some((fps, base));
                }
            } else if is_moving_dwell_approach {
                moving_approaches_without_capture_dwell = true;
            }
        } else if is_moving_dwell_approach {
            moving_approaches_without_capture_dwell = true;
        }

        if let Some(plan_val) = row.get("planning") {
            validate_planning(plan_val, ledger.take_start_profile.as_deref())?;
        }
    }

    if capture_dwell_decl.is_some() && moving_approaches_without_capture_dwell {
        return Err(ProofError::InvalidGesture {
            detail: "moving approach gesture is missing declared capture dwell metadata",
        });
    }

    if seen.len() != ledger.total_assessed_gestures {
        return Err(ProofError::InvalidGesture {
            detail: "assessed ledger gesture is missing from pointer-gestures.jsonl",
        });
    }

    Ok(GestureSummary {
        gesture_count: seen.len(),
        unassessed_gesture_count,
    })
}

#[derive(Default)]
struct PostedSamplesInfo {
    has_move: bool,
    down_count: usize,
    up_count: usize,
    last_event_is_up: bool,
}

fn parse_optional_nullable_bool(row: &JsonObject, key: &str) -> Result<Option<bool>, ProofError> {
    match row.get(key) {
        None | Some(StrictJson::Null) => Ok(None),
        Some(StrictJson::Bool(b)) => Ok(Some(*b)),
        Some(_) => Err(ProofError::InvalidGesture {
            detail: "gesture boolean flag must be bool or null",
        }),
    }
}

fn validate_space(v: &StrictJson) -> Result<(), ProofError> {
    if let Some(s) = v.as_str() {
        if is_token(s) {
            return Ok(());
        }
        return Err(ProofError::InvalidGesture {
            detail: "gesture space token is invalid",
        });
    }
    let Some(map) = v.as_object() else {
        return Err(ProofError::InvalidGesture {
            detail: "gesture space must be a token string or object",
        });
    };
    for key in map.keys() {
        if !matches!(key.as_str(), "coordinates" | "origin" | "unit") {
            return Err(ProofError::InvalidGesture {
                detail: "gesture space contains an unexpected key",
            });
        }
    }
    if !map
        .get("coordinates")
        .and_then(StrictJson::as_str)
        .is_some_and(is_token)
    {
        return Err(ProofError::InvalidGesture {
            detail: "gesture space coordinates must be a token string",
        });
    }
    for k in ["origin", "unit"] {
        if let Some(val) = map.get(k) {
            if !val.is_null() && !val.as_str().is_some_and(is_token) {
                return Err(ProofError::InvalidGesture {
                    detail: "gesture space origin or unit must be null or token",
                });
            }
        }
    }
    Ok(())
}

fn validate_planned_samples(v: &StrictJson) -> Result<(), ProofError> {
    let Some(arr) = v.as_array() else {
        return Err(ProofError::InvalidGesture {
            detail: "planned_samples must be an array",
        });
    };
    let mut prev_t: Option<i64> = None;
    for item in arr {
        let Some(obj) = item.as_object() else {
            return Err(ProofError::InvalidGesture {
                detail: "planned_samples item must be an object",
            });
        };
        if obj.len() != 3
            || !obj.contains_key("t_ns")
            || !obj.contains_key("x")
            || !obj.contains_key("y")
        {
            return Err(ProofError::InvalidGesture {
                detail: "planned_samples item must contain exact keys t_ns, x, y",
            });
        }
        let Some(t_ns) = obj.get("t_ns").and_then(StrictJson::as_strict_i64) else {
            return Err(ProofError::InvalidGesture {
                detail: "planned_samples t_ns must be an integer",
            });
        };
        if obj.get("x").and_then(parse_coord).is_none()
            || obj.get("y").and_then(parse_coord).is_none()
        {
            return Err(ProofError::InvalidGesture {
                detail: "planned_samples coordinates are invalid",
            });
        }
        if let Some(prev) = prev_t {
            if t_ns < prev {
                return Err(ProofError::InvalidGesture {
                    detail: "planned_samples t_ns is not monotonic",
                });
            }
        }
        prev_t = Some(t_ns);
    }
    Ok(())
}

fn validate_posted_samples(
    v: &StrictJson,
    completeness: &str,
    lo: i64,
    hi: i64,
) -> Result<PostedSamplesInfo, ProofError> {
    if v.is_null() {
        if completeness != "unavailable_sdk_samples" {
            return Err(ProofError::InvalidGesture {
                detail: "posted_samples may be null only for unavailable_sdk_samples",
            });
        }
        return Ok(PostedSamplesInfo::default());
    }
    let Some(arr) = v.as_array() else {
        return Err(ProofError::InvalidGesture {
            detail: "posted_samples must be an array or null",
        });
    };
    let mut prev_t: Option<i64> = None;
    let mut info = PostedSamplesInfo::default();
    for item in arr {
        let Some(obj) = item.as_object() else {
            return Err(ProofError::InvalidGesture {
                detail: "posted_samples item must be an object",
            });
        };
        for key in obj.keys() {
            if !matches!(
                key.as_str(),
                "t_ns" | "post_returned_ns" | "x" | "y" | "event" | "backing_scale"
            ) {
                return Err(ProofError::InvalidGesture {
                    detail: "posted_samples item contains an unexpected key",
                });
            }
        }
        let Some(t_ns) = obj.get("t_ns").and_then(StrictJson::as_strict_i64) else {
            return Err(ProofError::InvalidGesture {
                detail: "posted_samples t_ns must be an integer",
            });
        };
        if t_ns < lo || t_ns > hi {
            return Err(ProofError::InvalidGesture {
                detail: "posted_samples t_ns falls outside its action interval",
            });
        }
        if let Some(prev) = prev_t {
            if t_ns < prev {
                return Err(ProofError::InvalidGesture {
                    detail: "posted_samples t_ns is not monotonic",
                });
            }
        }
        prev_t = Some(t_ns);

        if obj.get("x").and_then(parse_coord).is_none()
            || obj.get("y").and_then(parse_coord).is_none()
        {
            return Err(ProofError::InvalidGesture {
                detail: "posted_samples coordinates are invalid",
            });
        }
        let Some(event) = obj.get("event").and_then(StrictJson::as_str) else {
            return Err(ProofError::InvalidGesture {
                detail: "posted_samples missing event string",
            });
        };
        if !POST_EVENTS.contains(&event) {
            return Err(ProofError::InvalidGesture {
                detail: "posted_samples has an invalid event kind",
            });
        }
        if let Some(scale) = obj.get("backing_scale") {
            if !is_positive_scale(scale) {
                return Err(ProofError::InvalidGesture {
                    detail: "posted_samples backing_scale is invalid",
                });
            }
        }
        if let Some(ret) = obj.get("post_returned_ns") {
            if !ret.is_null() {
                let Some(ret_ns) = ret.as_strict_i64() else {
                    return Err(ProofError::InvalidGesture {
                        detail: "posted_samples post_returned_ns must be an integer",
                    });
                };
                if ret_ns < lo || ret_ns > hi || ret_ns < t_ns {
                    return Err(ProofError::InvalidGesture {
                        detail: "posted_samples post_returned_ns outside action or before t_ns",
                    });
                }
            }
        }

        if event == "move" {
            info.has_move = true;
        }
        if event == "down" {
            info.down_count += 1;
        }
        if event == "up" {
            info.up_count += 1;
        }
        info.last_event_is_up = event == "up";
    }
    Ok(info)
}

fn validate_displays(v: &StrictJson) -> Result<(), ProofError> {
    let Some(arr) = v.as_array() else {
        return Err(ProofError::InvalidGesture {
            detail: "displays must be an array",
        });
    };
    for item in arr {
        let Some(obj) = item.as_object() else {
            return Err(ProofError::InvalidGesture {
                detail: "display entry must be an object",
            });
        };
        for key in obj.keys() {
            if !matches!(key.as_str(), "id" | "bounds" | "backing_scale") {
                return Err(ProofError::InvalidGesture {
                    detail: "display entry contains an unexpected key",
                });
            }
        }
        if let Some(id) = obj.get("id") {
            if !id.is_null() && id.as_strict_i64().is_none() {
                return Err(ProofError::InvalidGesture {
                    detail: "display id must be null or integer",
                });
            }
        }
        if let Some(bounds) = obj.get("bounds") {
            if !bounds.is_null() && parse_rect(bounds).is_none() {
                return Err(ProofError::InvalidGesture {
                    detail: "display bounds must be null or valid rect",
                });
            }
        }
        if let Some(scale) = obj.get("backing_scale") {
            if !is_positive_scale(scale) {
                return Err(ProofError::InvalidGesture {
                    detail: "display backing_scale is invalid",
                });
            }
        }
    }
    Ok(())
}

fn validate_post_errors(v: &StrictJson) -> Result<bool, ProofError> {
    let Some(arr) = v.as_array() else {
        return Err(ProofError::InvalidGesture {
            detail: "post_errors must be an array",
        });
    };
    for item in arr {
        let Some(obj) = item.as_object() else {
            return Err(ProofError::InvalidGesture {
                detail: "post_errors item must be an object",
            });
        };
        for key in obj.keys() {
            if !matches!(key.as_str(), "t_ns" | "x" | "y" | "event" | "error") {
                return Err(ProofError::InvalidGesture {
                    detail: "post_errors item contains an unexpected key",
                });
            }
        }
        if obj
            .get("t_ns")
            .and_then(StrictJson::as_strict_i64)
            .is_none()
        {
            return Err(ProofError::InvalidGesture {
                detail: "post_errors t_ns must be an integer",
            });
        }
        if !obj
            .get("event")
            .and_then(StrictJson::as_str)
            .is_some_and(|e| POST_EVENTS.contains(&e))
        {
            return Err(ProofError::InvalidGesture {
                detail: "post_errors event is invalid",
            });
        }
        if !obj
            .get("error")
            .and_then(StrictJson::as_str)
            .is_some_and(is_ident)
        {
            return Err(ProofError::InvalidGesture {
                detail: "post_errors error must be an identifier",
            });
        }
        for coord_key in ["x", "y"] {
            if let Some(c) = obj.get(coord_key) {
                if !c.is_null() && parse_coord(c).is_none() {
                    return Err(ProofError::InvalidGesture {
                        detail: "post_errors coordinate is invalid",
                    });
                }
            }
        }
    }
    Ok(!arr.is_empty())
}

fn validate_dwell(
    v: &StrictJson,
    lo: i64,
    hi: i64,
    is_moving_dwell_approach: bool,
    take_start_profile: Option<&str>,
) -> Result<Option<(f64, f64)>, ProofError> {
    let Some(obj) = v.as_object() else {
        return Err(ProofError::InvalidGesture {
            detail: "dwell must be an object",
        });
    };
    for key in obj.keys() {
        if !matches!(
            key.as_str(),
            "planned_s"
                | "actual_s"
                | "start_ns"
                | "end_ns"
                | "capture_fps"
                | "base_dwell_s"
                | "minimum_frames"
        ) {
            return Err(ProofError::InvalidGesture {
                detail: "dwell contains an unexpected key",
            });
        }
    }

    let planned_s = match obj.get("planned_s") {
        None | Some(StrictJson::Null) => None,
        Some(val) => {
            let Some(num) = val.as_finite_f64() else {
                return Err(ProofError::InvalidGesture {
                    detail: "dwell planned_s must be a finite number",
                });
            };
            if num < 0.0 {
                return Err(ProofError::InvalidGesture {
                    detail: "dwell planned_s must be non-negative",
                });
            }
            Some(num)
        }
    };

    let actual_s = match obj.get("actual_s") {
        None | Some(StrictJson::Null) => None,
        Some(val) => {
            let Some(num) = val.as_finite_f64() else {
                return Err(ProofError::InvalidGesture {
                    detail: "dwell actual_s must be a finite number",
                });
            };
            if num < 0.0 {
                return Err(ProofError::InvalidGesture {
                    detail: "dwell actual_s must be non-negative",
                });
            }
            Some(num)
        }
    };

    let has_start = obj.contains_key("start_ns");
    let has_end = obj.contains_key("end_ns");
    if has_start || has_end {
        let start_ns = obj.get("start_ns").and_then(StrictJson::as_strict_i64);
        let end_ns = obj.get("end_ns").and_then(StrictJson::as_strict_i64);
        let (Some(start_ns), Some(end_ns)) = (start_ns, end_ns) else {
            return Err(ProofError::InvalidGesture {
                detail: "dwell start_ns and end_ns must both be integers when present",
            });
        };
        if start_ns < lo || start_ns > hi || end_ns < lo || end_ns > hi || start_ns > end_ns {
            return Err(ProofError::InvalidGesture {
                detail: "dwell interval falls outside its action or goes backwards",
            });
        }
    }

    let has_capture_field = obj.contains_key("capture_fps")
        || obj.contains_key("base_dwell_s")
        || obj.contains_key("minimum_frames");
    if has_capture_field {
        if !is_moving_dwell_approach {
            return Err(ProofError::InvalidGesture {
                detail: "capture dwell fields are only valid on moving arrived approaches",
            });
        }
        if take_start_profile == Some("legacy") {
            return Err(ProofError::InvalidGesture {
                detail: "capture dwell cannot pair with the legacy profile",
            });
        }
        let min_frames = obj
            .get("minimum_frames")
            .and_then(StrictJson::as_strict_i64);
        let capture_fps = obj.get("capture_fps").and_then(StrictJson::as_finite_f64);
        let base_dwell_s = obj.get("base_dwell_s").and_then(StrictJson::as_finite_f64);

        let (Some(min_frames), Some(capture_fps), Some(base_dwell_s), Some(planned), Some(_actual)) =
            (min_frames, capture_fps, base_dwell_s, planned_s, actual_s)
        else {
            return Err(ProofError::InvalidGesture {
                detail: "capture dwell is missing required numeric fields",
            });
        };
        if !has_start || !has_end {
            return Err(ProofError::InvalidGesture {
                detail: "capture dwell requires start_ns and end_ns",
            });
        }
        if min_frames != MINIMUM_DWELL_FRAMES
            || !(MIN_CAPTURE_FPS..=MAX_CAPTURE_FPS).contains(&capture_fps)
            || base_dwell_s < 0.0
        {
            return Err(ProofError::InvalidGesture {
                detail: "capture dwell settings are out of allowed range",
            });
        }
        let expected_planned = base_dwell_s.max((MINIMUM_DWELL_FRAMES as f64) / capture_fps);
        if planned != expected_planned {
            return Err(ProofError::InvalidGesture {
                detail: "capture dwell planned_s disagrees with base_dwell_s and capture_fps",
            });
        }
        return Ok(Some((capture_fps, base_dwell_s)));
    }

    Ok(None)
}

fn validate_planning(v: &StrictJson, take_start_profile: Option<&str>) -> Result<(), ProofError> {
    let Some(obj) = v.as_object() else {
        return Err(ProofError::InvalidGesture {
            detail: "planning must be an object",
        });
    };

    for (key, val) in obj {
        match key.as_str() {
            "arc" | "arc_admitted" | "effective_width_pt" | "planned_duration_s"
            | "planner_arrival_t" | "planner_duration" | "protected_regions" => {
                if !val.is_null() && val.as_finite_f64().is_none() {
                    return Err(ProofError::InvalidGesture {
                        detail: "planning numeric field is invalid",
                    });
                }
            }
            "reduced_motion" | "planner_target_known" => {
                if val.as_bool().is_none() {
                    return Err(ProofError::InvalidGesture {
                        detail: "planning boolean field must be a boolean",
                    });
                }
            }
            "target_rect" | "cursor_footprint" | "arcs_tried" => {
                if !val.is_null() {
                    let Some(arr) = val.as_array() else {
                        return Err(ProofError::InvalidGesture {
                            detail: "planning numeric list field must be an array",
                        });
                    };
                    if !arr.iter().all(|x| x.as_finite_f64().is_some()) {
                        return Err(ProofError::InvalidGesture {
                            detail: "planning numeric list contains a non-finite element",
                        });
                    }
                }
            }
            "keep_outs" => {
                let Some(arr) = val.as_array() else {
                    return Err(ProofError::InvalidGesture {
                        detail: "planning keep_outs must be an array of rectangles",
                    });
                };
                if !arr.iter().all(|b| parse_rect(b).is_some()) {
                    return Err(ProofError::InvalidGesture {
                        detail: "planning keep_outs contains an invalid rectangle",
                    });
                }
            }
            "arcs_rejected" => {
                let Some(arr) = val.as_array() else {
                    return Err(ProofError::InvalidGesture {
                        detail: "planning arcs_rejected must be an array",
                    });
                };
                for item in arr {
                    let Some(entry) = item.as_object() else {
                        return Err(ProofError::InvalidGesture {
                            detail: "planning arcs_rejected item must be an object",
                        });
                    };
                    if entry.len() != 1
                        || entry
                            .get("arc")
                            .and_then(StrictJson::as_finite_f64)
                            .is_none()
                    {
                        return Err(ProofError::InvalidGesture {
                            detail: "planning arcs_rejected item must have finite arc field",
                        });
                    }
                }
            }
            "timing" => {
                if !val.as_str().is_some_and(|s| TIMING_CHOICES.contains(&s)) {
                    return Err(ProofError::InvalidGesture {
                        detail: "planning timing is not an allowed timing enum",
                    });
                }
            }
            "profile" => {
                let Some(profile) = val.as_str() else {
                    return Err(ProofError::InvalidGesture {
                        detail: "planning profile must be a string",
                    });
                };
                if !PROFILE_NAMES.contains(&profile) {
                    return Err(ProofError::InvalidGesture {
                        detail: "planning profile is not an allowed profile name",
                    });
                }
                if let Some(expected_profile) = take_start_profile {
                    if profile != expected_profile {
                        return Err(ProofError::InvalidGesture {
                            detail: "planning profile disagrees with take_start profile",
                        });
                    }
                }
            }
            "planner" => {
                if !val.as_str().is_some_and(|s| PLANNERS.contains(&s)) {
                    return Err(ProofError::InvalidGesture {
                        detail: "planning planner is not an allowed planner identifier",
                    });
                }
            }
            "planner_version" => {
                if !val.as_str().is_some_and(is_valid_planner_version) {
                    return Err(ProofError::InvalidGesture {
                        detail: "planning planner_version format is invalid",
                    });
                }
            }
            "seed" => {
                if !val.as_str().is_some_and(is_valid_seed) {
                    return Err(ProofError::InvalidGesture {
                        detail: "planning seed format is invalid",
                    });
                }
            }
            _ => {
                return Err(ProofError::InvalidGesture {
                    detail: "planning contains an unallowlisted key",
                });
            }
        }
    }
    Ok(())
}

// ---------------------------------------------------------------- session.jsonl

fn is_valid_dispatched(v: &StrictJson) -> bool {
    match v {
        StrictJson::Null | StrictJson::Bool(_) => true,
        StrictJson::Str(s) => s == "unknown" || s == "ambiguous",
        _ => false,
    }
}

fn validate_session(
    rows: &[JsonObject],
    binding: &ParsedBinding,
    ledger: &ValidatedLedger,
) -> Result<(), ProofError> {
    let mut last_t: Option<f64> = None;
    let mut last_step: Option<i64> = None;

    for row in rows {
        for key in row.keys() {
            if !SESSION_ALLOWED_KEYS.contains(&key.as_str()) {
                return Err(ProofError::InvalidSession {
                    detail: "session row contains an unallowlisted key",
                });
            }
        }

        let Some(kind) = row.get("kind").and_then(StrictJson::as_str) else {
            return Err(ProofError::InvalidSession {
                detail: "session row missing string kind",
            });
        };
        if !SESSION_KINDS.contains(&kind) {
            return Err(ProofError::InvalidSession {
                detail: "session row has an unsupported kind",
            });
        }

        if let Some(take_val) = row.get("take") {
            if take_val.as_str() != Some(binding.take.as_str()) {
                return Err(ProofError::InvalidSession {
                    detail: "session row belongs to another take",
                });
            }
        }

        if SESSION_ACTION_KINDS.contains(&kind) || row.contains_key("action_id") {
            let take_ok =
                row.get("take").and_then(StrictJson::as_str) == Some(binding.take.as_str());
            let aid_ok = row
                .get("action_id")
                .and_then(StrictJson::as_str)
                .is_some_and(|aid| ledger.actions.contains_key(aid));
            if !take_ok || !aid_ok {
                return Err(ProofError::InvalidSession {
                    detail: "session action row is not joined to the take ledger",
                });
            }
        }

        let Some(t) = row.get("t").and_then(StrictJson::as_finite_f64) else {
            return Err(ProofError::InvalidSession {
                detail: "session row missing finite t",
            });
        };
        if t < 0.0 {
            return Err(ProofError::InvalidSession {
                detail: "session row t must be non-negative",
            });
        }
        if let Some(prev) = last_t {
            if t < prev {
                return Err(ProofError::InvalidSession {
                    detail: "session row t goes backwards",
                });
            }
        }
        last_t = Some(t);

        let step = match row.get("step") {
            None | Some(StrictJson::Null) => {
                if kind != "stopped" && kind != "projection_repair" {
                    return Err(ProofError::InvalidSession {
                        detail: "session row missing required step",
                    });
                }
                None
            }
            Some(v) => {
                let Some(s) = v.as_strict_i64() else {
                    return Err(ProofError::InvalidSession {
                        detail: "session row step must be a non-negative integer",
                    });
                };
                if s < 0 {
                    return Err(ProofError::InvalidSession {
                        detail: "session row step must be non-negative",
                    });
                }
                if let Some(prev) = last_step {
                    if s < prev {
                        return Err(ProofError::InvalidSession {
                            detail: "session row step goes backwards",
                        });
                    }
                }
                last_step = Some(s);
                Some(s)
            }
        };
        let _ = step;

        let has_effect = row.contains_key("effect");
        if kind == "receipt" {
            let Some(eff) = row.get("effect").and_then(StrictJson::as_str) else {
                return Err(ProofError::InvalidSession {
                    detail: "receipt row missing string effect",
                });
            };
            if !SESSION_EFFECTS.contains(&eff) {
                return Err(ProofError::InvalidSession {
                    detail: "receipt row has unsupported effect value",
                });
            }
        } else if has_effect {
            return Err(ProofError::InvalidSession {
                detail: "effect is only allowed on receipt rows",
            });
        }

        if let Some(disp) = row.get("dispatched") {
            if !SESSION_DISPATCH_KINDS.contains(&kind) {
                return Err(ProofError::InvalidSession {
                    detail: "dispatched is not allowed on this session kind",
                });
            }
            if !is_valid_dispatched(disp) {
                return Err(ProofError::InvalidSession {
                    detail: "session row has invalid dispatched value",
                });
            }
            if kind == "receipt" && disp.as_bool() == Some(false) {
                let eff = row.get("effect").and_then(StrictJson::as_str);
                if matches!(eff, Some("confirmed" | "partial")) {
                    return Err(ProofError::InvalidSession {
                        detail: "receipt claims confirmed or partial effect while dispatched is false",
                    });
                }
            }
        }

        if let Some(band) = row.get("band") {
            if kind != "done" {
                return Err(ProofError::InvalidSession {
                    detail: "band is only allowed on done rows",
                });
            }
            if !band.is_null() && !band.as_str().is_some_and(is_token) {
                return Err(ProofError::InvalidSession {
                    detail: "done band must be null or token",
                });
            }
        }

        if let Some(cov) = row.get("coverage") {
            if kind != "observation" && kind != "attempted_action" {
                return Err(ProofError::InvalidSession {
                    detail: "coverage is only allowed on observation or attempted_action rows",
                });
            }
            validate_session_coverage(cov)?;
        }

        for k in SESSION_CODE_KEYS {
            if let Some(val) = row.get(k) {
                if !val.as_str().is_some_and(is_token) {
                    return Err(ProofError::InvalidSession {
                        detail: "session code field must be a token string",
                    });
                }
            }
        }
    }

    Ok(())
}

fn validate_session_coverage(v: &StrictJson) -> Result<(), ProofError> {
    let Some(obj) = v.as_object() else {
        return Err(ProofError::InvalidSession {
            detail: "coverage must be an object",
        });
    };
    if obj.len() != 1 {
        return Err(ProofError::InvalidSession {
            detail: "coverage must contain only omitted",
        });
    }
    let Some(omitted) = obj.get("omitted").and_then(StrictJson::as_object) else {
        return Err(ProofError::InvalidSession {
            detail: "coverage.omitted must be an object",
        });
    };
    if omitted.len() != 1 {
        return Err(ProofError::InvalidSession {
            detail: "coverage.omitted must contain only elements_incomplete",
        });
    }
    let Some(inc) = omitted.get("elements_incomplete") else {
        return Err(ProofError::InvalidSession {
            detail: "coverage.omitted missing elements_incomplete",
        });
    };
    let valid = inc.as_bool().is_some() || matches!(inc.as_strict_i64(), Some(n) if n >= 0);
    if !valid {
        return Err(ProofError::InvalidSession {
            detail: "coverage elements_incomplete must be bool or non-negative integer",
        });
    }
    Ok(())
}

// ---------------------------------------------------------------- external recorder artifacts

fn is_evidenced(v: Option<&StrictJson>, observed: bool) -> bool {
    let Some(obj) = v.and_then(StrictJson::as_object) else {
        return false;
    };
    if !obj.contains_key("value") {
        return false;
    }
    let Some(source) = obj.get("source").and_then(StrictJson::as_str) else {
        return false;
    };
    if observed {
        EVIDENCE_SOURCES_OBSERVED.contains(&source)
    } else {
        EVIDENCE_SOURCES_ANY.contains(&source)
    }
}

fn validate_external_recorder(
    ext: &ExternalRecorderBytes<'_>,
    binding: &ParsedBinding,
    take_start_ns: i64,
    take_end_ns: i64,
) -> Result<(), ProofError> {
    check_byte_bounds(ext.media, "media", MAX_MEDIA_BYTES, false)?;
    check_byte_bounds(ext.capture, "capture.json", MAX_SIDECAR_BYTES, false)?;
    check_byte_bounds(ext.frames, "frames.json", MAX_SIDECAR_BYTES, false)?;

    if sha256_hex(ext.media) != binding.hashes.media_sha256 {
        return Err(ProofError::HashMismatch { file: "media" });
    }
    if sha256_hex(ext.capture) != binding.hashes.capture_sha256 {
        return Err(ProofError::HashMismatch {
            file: "capture.json",
        });
    }
    if sha256_hex(ext.frames) != binding.hashes.frames_sha256 {
        return Err(ProofError::HashMismatch {
            file: "frames.json",
        });
    }

    let capture_doc = parse_json_object(ext.capture, "capture.json", false)?;
    let frames_doc = parse_json_object(ext.frames, "frames.json", false)?;

    let stop_host_ticks = validate_capture_record(&capture_doc, binding, ext.media_filename)?;
    validate_frames_file(&frames_doc, take_start_ns, take_end_ns, stop_host_ticks)?;
    Ok(())
}

fn validate_capture_record(
    doc: &JsonObject,
    binding: &ParsedBinding,
    media_filename: &str,
) -> Result<Option<u64>, ProofError> {
    if doc
        .get("version")
        .and_then(StrictJson::as_strict_i64)
        .is_none()
    {
        return Err(ProofError::InvalidCaptureRecord {
            detail: "capture record missing integer version",
        });
    }
    let Some(target) = doc.get("target").and_then(StrictJson::as_object) else {
        return Err(ProofError::InvalidCaptureRecord {
            detail: "capture record missing target object",
        });
    };
    if target
        .get("bundle_id")
        .and_then(StrictJson::as_str)
        .is_none()
    {
        return Err(ProofError::InvalidCaptureRecord {
            detail: "capture target missing bundle_id string",
        });
    }
    let Some(target_window_id) = target
        .get("window_id")
        .and_then(StrictJson::as_strict_u64)
        .filter(|&id| id > 0)
    else {
        return Err(ProofError::InvalidCaptureRecord {
            detail: "capture target window_id must be a positive integer",
        });
    };

    for field in ["cursor", "canvas", "fps", "refresh_hz"] {
        if !is_evidenced(doc.get(field), false) {
            return Err(ProofError::InvalidCaptureRecord {
                detail: "capture record missing evidenced metadata field",
            });
        }
    }
    let Some(path_str) = doc.get("path").and_then(StrictJson::as_str) else {
        return Err(ProofError::InvalidCaptureRecord {
            detail: "capture record missing string path",
        });
    };
    if doc
        .get("start_wall_unix_ns")
        .and_then(StrictJson::as_strict_i64)
        .is_none()
        || doc
            .get("stop_wall_unix_ns")
            .and_then(StrictJson::as_strict_i64)
            .is_none()
        || doc
            .get("launch_mode")
            .and_then(StrictJson::as_object)
            .is_none()
    {
        return Err(ProofError::InvalidCaptureRecord {
            detail: "capture record missing wall timestamps or launch_mode object",
        });
    }

    if let Some(err_val) = doc.get("finalize_error") {
        if !err_val.is_null() {
            return Err(ProofError::InvalidCaptureRecord {
                detail: "capture record has non-null finalize_error",
            });
        }
    }
    for field in ["scale", "encoder", "profile", "audio_source"] {
        if !is_evidenced(doc.get(field), true) {
            return Err(ProofError::InvalidCaptureRecord {
                detail: "capture record missing observed finalized field",
            });
        }
    }

    if doc.get("stop_reason").and_then(StrictJson::as_str) != Some("requested") {
        return Err(ProofError::InvalidCaptureRecord {
            detail: "capture stop_reason must be requested",
        });
    }
    if target_window_id != binding.window_id {
        return Err(ProofError::InvalidCaptureRecord {
            detail: "capture target window_id disagrees with take-binding.json",
        });
    }

    let doc_basename = Path::new(path_str).file_name().and_then(|s| s.to_str());
    if media_filename.is_empty() || doc_basename != Some(media_filename) {
        return Err(ProofError::InvalidCaptureRecord {
            detail: "capture record path basename disagrees with media filename",
        });
    }

    let stop_ticks = match doc.get("capture_stop_host_ticks") {
        None | Some(StrictJson::Null) => None,
        Some(v) => {
            let Some(ticks) = v.as_strict_u64() else {
                return Err(ProofError::InvalidCaptureRecord {
                    detail: "capture_stop_host_ticks must be a non-negative integer",
                });
            };
            Some(ticks)
        }
    };

    Ok(stop_ticks)
}

fn validate_frames_file(
    doc: &JsonObject,
    take_start_ns: i64,
    take_end_ns: i64,
    stop_host_ticks: Option<u64>,
) -> Result<(), ProofError> {
    if doc
        .get("version")
        .and_then(StrictJson::as_strict_i64)
        .is_none()
    {
        return Err(ProofError::InvalidFrames {
            detail: "frames file missing integer version",
        });
    }
    let Some(timescale) = doc.get("timescale").and_then(StrictJson::as_strict_i64) else {
        return Err(ProofError::InvalidFrames {
            detail: "frames file missing integer timescale",
        });
    };
    if timescale <= 0 {
        return Err(ProofError::InvalidFrames {
            detail: "frames timescale must be positive",
        });
    }

    let Some(tb) = doc.get("timebase").and_then(StrictJson::as_object) else {
        return Err(ProofError::InvalidFrames {
            detail: "frames file missing timebase object",
        });
    };
    let Some(num) = tb.get("num").and_then(StrictJson::as_strict_u64) else {
        return Err(ProofError::InvalidFrames {
            detail: "frames timebase.num must be a positive integer",
        });
    };
    let Some(den) = tb.get("den").and_then(StrictJson::as_strict_u64) else {
        return Err(ProofError::InvalidFrames {
            detail: "frames timebase.den must be a positive integer",
        });
    };
    if num == 0 || den == 0 {
        return Err(ProofError::InvalidFrames {
            detail: "frames timebase num and den must be positive",
        });
    }

    let Some(pairs) = doc.get("clock_pairs").and_then(StrictJson::as_array) else {
        return Err(ProofError::InvalidFrames {
            detail: "frames file missing clock_pairs array",
        });
    };
    if pairs.is_empty() {
        return Err(ProofError::InvalidFrames {
            detail: "frames clock_pairs must not be empty",
        });
    }
    for pair in pairs {
        let Some(obj) = pair.as_object() else {
            return Err(ProofError::InvalidFrames {
                detail: "clock_pairs entry must be an object",
            });
        };
        if obj
            .get("host_ticks")
            .and_then(StrictJson::as_strict_i64)
            .is_none()
            || obj
                .get("wall_unix_ns")
                .and_then(StrictJson::as_strict_i64)
                .is_none()
        {
            return Err(ProofError::InvalidFrames {
                detail: "clock_pairs entry missing integer host_ticks or wall_unix_ns",
            });
        }
    }

    let Some(rows) = doc.get("rows").and_then(StrictJson::as_array) else {
        return Err(ProofError::InvalidFrames {
            detail: "frames file missing rows array",
        });
    };
    if rows.is_empty() {
        return Err(ProofError::InvalidFrames {
            detail: "frames rows must not be empty",
        });
    }

    let mut prev_index: Option<i64> = None;
    let mut prev_ticks: Option<u64> = None;
    let mut first_ticks: Option<u64> = None;
    let mut last_row_ticks: u64 = 0;

    for row in rows {
        let Some(obj) = row.as_object() else {
            return Err(ProofError::InvalidFrames {
                detail: "frame row must be an object",
            });
        };
        let Some(index) = obj.get("index").and_then(StrictJson::as_strict_i64) else {
            return Err(ProofError::InvalidFrames {
                detail: "frame row missing integer index",
            });
        };
        if obj.get("pts").and_then(StrictJson::as_strict_i64).is_none() {
            return Err(ProofError::InvalidFrames {
                detail: "frame row missing integer pts",
            });
        }
        let Some(ticks) = obj
            .get("display_host_ticks")
            .and_then(StrictJson::as_strict_u64)
        else {
            return Err(ProofError::InvalidFrames {
                detail: "frame row display_host_ticks must be a non-negative integer",
            });
        };

        if let Some(prev_idx) = prev_index {
            if index <= prev_idx {
                return Err(ProofError::InvalidFrames {
                    detail: "frame row indices must be strictly increasing",
                });
            }
        }
        if let Some(prev_t) = prev_ticks {
            if ticks < prev_t {
                return Err(ProofError::InvalidFrames {
                    detail: "frame display_host_ticks goes backwards",
                });
            }
        }
        if first_ticks.is_none() {
            first_ticks = Some(ticks);
        }
        prev_index = Some(index);
        prev_ticks = Some(ticks);
        last_row_ticks = ticks;
    }

    let first_ticks = first_ticks.expect("rows checked non-empty");
    let last_ticks = match stop_host_ticks {
        Some(stop_ticks) => {
            if stop_ticks < last_row_ticks {
                return Err(ProofError::InvalidFrames {
                    detail: "capture_stop_host_ticks precedes last recorded frame",
                });
            }
            stop_ticks
        }
        None => last_row_ticks,
    };

    let num128 = u128::from(num);
    let den128 = u128::from(den);

    let first_prod =
        u128::from(first_ticks)
            .checked_mul(num128)
            .ok_or(ProofError::InvalidFrames {
                detail: "host clock conversion overflow",
            })?;
    let first_ns = first_prod.div_ceil(den128);

    let last_prod =
        u128::from(last_ticks)
            .checked_mul(num128)
            .ok_or(ProofError::InvalidFrames {
                detail: "host clock conversion overflow",
            })?;
    let last_ns = last_prod / den128;

    if take_start_ns < 0 || take_end_ns < 0 {
        return Err(ProofError::InvalidFrames {
            detail: "take timestamps fall outside recorded frames on host clock",
        });
    }
    let start_u128 = take_start_ns as u128;
    let end_u128 = take_end_ns as u128;
    if !(first_ns <= start_u128 && start_u128 <= end_u128 && end_u128 <= last_ns) {
        return Err(ProofError::InvalidFrames {
            detail: "take timestamps fall outside recorded frames on host clock",
        });
    }

    Ok(())
}
