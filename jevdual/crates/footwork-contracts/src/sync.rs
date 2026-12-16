//! Optional W8 read-only preview isolation and revision-bound chunked state sync
//! (`footwork.preview/1` and `footwork.sync/1`).
//!
//! This module preserves two strict separation invariants:
//! - Preview readers hold zero action or control-plane authority, and coalescing
//!   preview bursts are isolated from ordered control replies.
//! - Chunked state transfers verify base revision, chunk bounds, completeness, and
//!   SHA-256 integrity before atomically advancing the committed revision, and never
//!   replay mutations across restart.

use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::error::Error;
use std::fmt;

use serde::de::{self, Deserializer, MapAccess, Visitor};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

/// Supported revision-bound chunked state sync schema identifier.
pub const SYNC_SCHEMA_V1: &str = "footwork.sync/1";

/// Supported read-only preview stream schema identifier.
pub const PREVIEW_SCHEMA_V1: &str = "footwork.preview/1";

/// Maximum permitted preview frame payload size (4 MiB).
pub const MAX_PREVIEW_FRAME_BYTES: usize = 4 * 1024 * 1024;

/// Maximum permitted `max_chunk_bytes` in a single [`UpdateHeader`] (4 MiB).
pub const MAX_CHUNK_BYTES_LIMIT: usize = 4 * 1024 * 1024;

/// Maximum permitted chunk count in a single [`UpdateHeader`].
pub const MAX_UPDATE_CHUNKS: u32 = 10_000;

/// Maximum permitted total reassembled state transfer size (32 MiB).
pub const MAX_TOTAL_STATE_BYTES: usize = 32 * 1024 * 1024;

/// Maximum UTF-8 byte length for update and correlation identifiers.
const MAX_SYNC_ID_BYTES: usize = 128;

/// Maximum UTF-8 byte length for optional control reply detail messages.
const MAX_CONTROL_DETAIL_BYTES: usize = 1_024;

/// Errors returned by optional W8 preview channels and revision-bound state sync.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SyncError {
    /// Malformed JSON, wrong value type, duplicate key, or unexpected wire field.
    InvalidJson(String),
    /// Wire `schema` did not match [`SYNC_SCHEMA_V1`].
    UnsupportedSchema {
        expected: &'static str,
        actual: String,
    },
    /// Required wire field was missing.
    MissingField(&'static str),
    /// Queue capacity was zero.
    InvalidCapacity {
        queue: &'static str,
        capacity: usize,
    },
    /// Preview frame width or height was zero.
    InvalidPreviewDimensions { width: u32, height: u32 },
    /// Preview frame payload exceeded [`MAX_PREVIEW_FRAME_BYTES`].
    PreviewFrameTooLarge { actual: usize, max: usize },
    /// Preview or control channel has been explicitly closed.
    ChannelClosed { reason: String },
    /// Bounded control-reply queue is at capacity; control replies are never dropped.
    ControlQueueFull { capacity: usize },
    /// Identifier or control metadata failed validation.
    InvalidIdentifier {
        field: &'static str,
        reason: &'static str,
    },
    /// `update_id` was already seen or committed and cannot be replayed.
    DuplicateUpdate { update_id: String },
    /// Declared `base_revision` did not match the stager's current committed revision.
    RevisionMismatch { expected: u64, actual: u64 },
    /// Another update is currently staged; interleaved concurrent updates are forbidden.
    InterleavedUpdate {
        active_update_id: String,
        attempted_update_id: String,
    },
    /// Declared `total_chunks` was zero or exceeded [`MAX_UPDATE_CHUNKS`].
    InvalidChunkCount { total_chunks: u32 },
    /// Declared `max_chunk_bytes` was zero or exceeded [`MAX_CHUNK_BYTES_LIMIT`].
    InvalidMaxChunkBytes { max_chunk_bytes: usize },
    /// Declared transfer capacity exceeded [`MAX_TOTAL_STATE_BYTES`].
    TransferLimitExceeded {
        declared_bytes: u64,
        max_bytes: usize,
    },
    /// Expected SHA-256 digest was not 64 lowercase hexadecimal ASCII characters.
    InvalidDigestFormat { digest: String },
    /// Chunk staging or commit was attempted with no active staged update.
    NoActiveUpdate,
    /// Chunk or commit `update_id` did not match the currently staged update.
    UpdateIdMismatch { expected: String, actual: String },
    /// Chunk index was outside `0..total_chunks`.
    ChunkIndexOutOfRange { chunk_index: u32, total_chunks: u32 },
    /// Chunk payload exceeded the staged header's `max_chunk_bytes`.
    ChunkTooLarge { actual: usize, max: usize },
    /// Chunk index was already staged for the active update.
    DuplicateChunk { update_id: String, chunk_index: u32 },
    /// Commit was attempted before all `0..total_chunks` chunks were staged.
    IncompleteUpdate {
        update_id: String,
        received_chunks: u32,
        expected_chunks: u32,
    },
    /// Recomputed SHA-256 over concatenated chunks did not match `expected_sha256`.
    DigestMismatch {
        update_id: String,
        expected: String,
        actual: String,
    },
    /// Revision counter reached `u64::MAX` and cannot advance safely.
    RevisionOverflow,
}

impl SyncError {
    /// Returns a stable, untrusted-input-free error category label.
    #[must_use]
    pub const fn kind(&self) -> &'static str {
        match self {
            Self::InvalidJson(_) => "invalid_json",
            Self::UnsupportedSchema { .. } => "unsupported_schema",
            Self::MissingField(_) => "missing_field",
            Self::InvalidCapacity { .. } => "invalid_capacity",
            Self::InvalidPreviewDimensions { .. } => "invalid_preview_dimensions",
            Self::PreviewFrameTooLarge { .. } => "preview_frame_too_large",
            Self::ChannelClosed { .. } => "channel_closed",
            Self::ControlQueueFull { .. } => "control_queue_full",
            Self::InvalidIdentifier { .. } => "invalid_identifier",
            Self::DuplicateUpdate { .. } => "duplicate_update",
            Self::RevisionMismatch { .. } => "revision_mismatch",
            Self::InterleavedUpdate { .. } => "interleaved_update",
            Self::InvalidChunkCount { .. } => "invalid_chunk_count",
            Self::InvalidMaxChunkBytes { .. } => "invalid_max_chunk_bytes",
            Self::TransferLimitExceeded { .. } => "transfer_limit_exceeded",
            Self::InvalidDigestFormat { .. } => "invalid_digest_format",
            Self::NoActiveUpdate => "no_active_update",
            Self::UpdateIdMismatch { .. } => "update_id_mismatch",
            Self::ChunkIndexOutOfRange { .. } => "chunk_index_out_of_range",
            Self::ChunkTooLarge { .. } => "chunk_too_large",
            Self::DuplicateChunk { .. } => "duplicate_chunk",
            Self::IncompleteUpdate { .. } => "incomplete_update",
            Self::DigestMismatch { .. } => "digest_mismatch",
            Self::RevisionOverflow => "revision_overflow",
        }
    }
}

impl fmt::Display for SyncError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidJson(msg) => write!(f, "invalid sync JSON: {msg}"),
            Self::UnsupportedSchema { expected, actual } => {
                write!(
                    f,
                    "unsupported sync schema {actual:?}, expected {expected:?}"
                )
            }
            Self::MissingField(field) => write!(f, "missing required sync field: {field}"),
            Self::InvalidCapacity { queue, capacity } => {
                write!(f, "invalid {queue} queue capacity {capacity}: must be >= 1")
            }
            Self::InvalidPreviewDimensions { width, height } => {
                write!(
                    f,
                    "invalid preview dimensions {width}x{height}: width and height must be > 0"
                )
            }
            Self::PreviewFrameTooLarge { actual, max } => {
                write!(
                    f,
                    "preview frame payload ({actual} bytes) exceeds limit ({max} bytes)"
                )
            }
            Self::ChannelClosed { reason } => {
                write!(f, "preview/control channel closed: {reason}")
            }
            Self::ControlQueueFull { capacity } => {
                write!(
                    f,
                    "ordered control-reply queue is full (capacity {capacity})"
                )
            }
            Self::InvalidIdentifier { field, reason } => write!(f, "invalid {field}: {reason}"),
            Self::DuplicateUpdate { update_id } => {
                write!(f, "duplicate or replayed update_id: {update_id:?}")
            }
            Self::RevisionMismatch { expected, actual } => {
                write!(
                    f,
                    "base_revision mismatch: expected {expected}, got {actual}"
                )
            }
            Self::InterleavedUpdate {
                active_update_id,
                attempted_update_id,
            } => write!(
                f,
                "cannot begin update {attempted_update_id:?} while {active_update_id:?} is staged"
            ),
            Self::InvalidChunkCount { total_chunks } => {
                write!(
                    f,
                    "invalid total_chunks {total_chunks}: must be in 1..={MAX_UPDATE_CHUNKS}"
                )
            }
            Self::InvalidMaxChunkBytes { max_chunk_bytes } => {
                write!(
                    f,
                    "invalid max_chunk_bytes {max_chunk_bytes}: must be in 1..={MAX_CHUNK_BYTES_LIMIT}"
                )
            }
            Self::TransferLimitExceeded {
                declared_bytes,
                max_bytes,
            } => write!(
                f,
                "declared transfer size ({declared_bytes} bytes) exceeds limit ({max_bytes} bytes)"
            ),
            Self::InvalidDigestFormat { digest } => {
                write!(
                    f,
                    "invalid SHA-256 hex digest {digest:?}: expected 64 lowercase hex characters"
                )
            }
            Self::NoActiveUpdate => write!(f, "no active staged state update"),
            Self::UpdateIdMismatch { expected, actual } => {
                write!(
                    f,
                    "update_id mismatch: active update is {expected:?}, got {actual:?}"
                )
            }
            Self::ChunkIndexOutOfRange {
                chunk_index,
                total_chunks,
            } => write!(
                f,
                "chunk_index {chunk_index} out of range for total_chunks {total_chunks}"
            ),
            Self::ChunkTooLarge { actual, max } => {
                write!(
                    f,
                    "chunk payload ({actual} bytes) exceeds max_chunk_bytes ({max})"
                )
            }
            Self::DuplicateChunk {
                update_id,
                chunk_index,
            } => write!(
                f,
                "duplicate chunk_index {chunk_index} for update {update_id:?}"
            ),
            Self::IncompleteUpdate {
                update_id,
                received_chunks,
                expected_chunks,
            } => write!(
                f,
                "cannot commit incomplete update {update_id:?}: received {received_chunks}/{expected_chunks} chunks"
            ),
            Self::DigestMismatch {
                update_id,
                expected,
                actual,
            } => write!(
                f,
                "SHA-256 digest mismatch for update {update_id:?}: expected {expected}, computed {actual}"
            ),
            Self::RevisionOverflow => write!(f, "state revision overflow"),
        }
    }
}

impl Error for SyncError {}

/// Computes the lowercase 64-character hexadecimal SHA-256 digest of `bytes`.
#[must_use]
pub fn compute_state_sha256(bytes: &[u8]) -> String {
    let digest = Sha256::digest(bytes);
    let mut out = String::with_capacity(64);
    for byte in digest {
        use std::fmt::Write as _;
        let _ = write!(&mut out, "{byte:02x}");
    }
    out
}

fn is_sha256_hex(raw: &str) -> bool {
    let bytes = raw.as_bytes();
    bytes.len() == 64
        && bytes
            .iter()
            .all(|&b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

fn validate_sync_id(raw: &str, field: &'static str) -> Result<(), SyncError> {
    if raw.is_empty() {
        return Err(SyncError::InvalidIdentifier {
            field,
            reason: "must not be empty",
        });
    }
    if raw.trim().is_empty() {
        return Err(SyncError::InvalidIdentifier {
            field,
            reason: "must not be whitespace-only",
        });
    }
    if raw.trim() != raw {
        return Err(SyncError::InvalidIdentifier {
            field,
            reason: "must not have leading or trailing whitespace",
        });
    }
    if raw.len() > MAX_SYNC_ID_BYTES {
        return Err(SyncError::InvalidIdentifier {
            field,
            reason: "exceeds maximum length of 128 bytes",
        });
    }
    if raw.chars().any(char::is_control) {
        return Err(SyncError::InvalidIdentifier {
            field,
            reason: "must not contain control characters",
        });
    }
    Ok(())
}

// ---------------------------------------------------------------- Preview & Control Isolation

/// Read-only preview frame carried on the isolated coalescing preview lane (`footwork.preview/1`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PreviewFrame {
    frame_seq: u64,
    display_id: u32,
    width: u32,
    height: u32,
    timestamp_ns: u64,
    payload: Vec<u8>,
    payload_sha256: String,
}

impl PreviewFrame {
    /// Creates a validated read-only preview frame.
    pub fn new(
        frame_seq: u64,
        display_id: u32,
        width: u32,
        height: u32,
        timestamp_ns: u64,
        payload: Vec<u8>,
    ) -> Result<Self, SyncError> {
        if width == 0 || height == 0 {
            return Err(SyncError::InvalidPreviewDimensions { width, height });
        }
        if payload.len() > MAX_PREVIEW_FRAME_BYTES {
            return Err(SyncError::PreviewFrameTooLarge {
                actual: payload.len(),
                max: MAX_PREVIEW_FRAME_BYTES,
            });
        }
        let payload_sha256 = compute_state_sha256(&payload);
        Ok(Self {
            frame_seq,
            display_id,
            width,
            height,
            timestamp_ns,
            payload,
            payload_sha256,
        })
    }

    #[must_use]
    pub const fn schema(&self) -> &'static str {
        PREVIEW_SCHEMA_V1
    }

    #[must_use]
    pub const fn frame_seq(&self) -> u64 {
        self.frame_seq
    }

    #[must_use]
    pub const fn display_id(&self) -> u32 {
        self.display_id
    }

    #[must_use]
    pub const fn width(&self) -> u32 {
        self.width
    }

    #[must_use]
    pub const fn height(&self) -> u32 {
        self.height
    }

    #[must_use]
    pub const fn timestamp_ns(&self) -> u64 {
        self.timestamp_ns
    }

    #[must_use]
    pub fn payload(&self) -> &[u8] {
        &self.payload
    }

    #[must_use]
    pub fn payload_sha256(&self) -> &str {
        &self.payload_sha256
    }
}

/// Lifecycle status carried by an ordered control-plane reply.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ControlReplyStatus {
    Accepted,
    Rejected,
    Settled,
    Stopped,
}

/// Ordered control-plane reply isolated from coalescing preview traffic.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ControlReply {
    reply_seq: u64,
    correlation_id: String,
    status: ControlReplyStatus,
    detail: Option<String>,
}

impl ControlReply {
    /// Creates a validated control-plane reply.
    pub fn new(
        reply_seq: u64,
        correlation_id: impl Into<String>,
        status: ControlReplyStatus,
        detail: Option<String>,
    ) -> Result<Self, SyncError> {
        let correlation_id = correlation_id.into();
        validate_sync_id(&correlation_id, "correlation_id")?;
        if let Some(ref msg) = detail {
            if msg.len() > MAX_CONTROL_DETAIL_BYTES {
                return Err(SyncError::InvalidIdentifier {
                    field: "detail",
                    reason: "exceeds maximum length of 1024 bytes",
                });
            }
            if msg.chars().any(char::is_control) {
                return Err(SyncError::InvalidIdentifier {
                    field: "detail",
                    reason: "must not contain control characters",
                });
            }
        }
        Ok(Self {
            reply_seq,
            correlation_id,
            status,
            detail,
        })
    }

    #[must_use]
    pub const fn reply_seq(&self) -> u64 {
        self.reply_seq
    }

    #[must_use]
    pub fn correlation_id(&self) -> &str {
        &self.correlation_id
    }

    #[must_use]
    pub const fn status(&self) -> ControlReplyStatus {
        self.status
    }

    #[must_use]
    pub fn detail(&self) -> Option<&str> {
        self.detail.as_deref()
    }
}

/// Receipt emitted when a [`PreviewControlChannel`] is explicitly closed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ChannelClosureReceipt {
    schema: &'static str,
    reason: String,
    discarded_preview_frames: usize,
    remaining_control_replies: usize,
    local_state_intact: bool,
}

impl ChannelClosureReceipt {
    #[must_use]
    pub const fn schema(&self) -> &'static str {
        self.schema
    }

    #[must_use]
    pub fn reason(&self) -> &str {
        &self.reason
    }

    #[must_use]
    pub const fn discarded_preview_frames(&self) -> usize {
        self.discarded_preview_frames
    }

    #[must_use]
    pub const fn remaining_control_replies(&self) -> usize {
        self.remaining_control_replies
    }

    /// Always `true`: closing the optional preview channel leaves local state untouched.
    #[must_use]
    pub const fn local_state_intact(&self) -> bool {
        self.local_state_intact
    }
}

/// Strictly read-only handle over the preview lane of a [`PreviewControlChannel`].
///
/// Holds only a shared reference and exposes no mutation, control-reply, or
/// desktop action methods.
#[derive(Debug, Clone, Copy)]
pub struct PreviewReader<'a> {
    channel: &'a PreviewControlChannel,
}

impl<'a> PreviewReader<'a> {
    #[must_use]
    pub const fn schema(&self) -> &'static str {
        PREVIEW_SCHEMA_V1
    }

    /// Always `false`: preview readers carry zero desktop action authority.
    #[must_use]
    pub const fn has_action_authority(&self) -> bool {
        false
    }

    /// Always `false`: preview readers cannot emit control commands or mutations.
    #[must_use]
    pub const fn has_control_authority(&self) -> bool {
        false
    }

    /// Returns the most recent buffered preview frame, if any.
    #[must_use]
    pub fn latest_frame(&self) -> Option<&'a PreviewFrame> {
        self.channel.preview_queue.back()
    }

    /// Returns the oldest buffered preview frame currently retained, if any.
    #[must_use]
    pub fn oldest_buffered_frame(&self) -> Option<&'a PreviewFrame> {
        self.channel.preview_queue.front()
    }

    /// Iterates buffered preview frames from oldest retained to newest.
    pub fn buffered_frames(&self) -> impl Iterator<Item = &'a PreviewFrame> {
        self.channel.preview_queue.iter()
    }

    #[must_use]
    pub fn buffered_count(&self) -> usize {
        self.channel.preview_queue.len()
    }

    #[must_use]
    pub const fn coalesced_frames(&self) -> u64 {
        self.channel.coalesced_frames
    }

    #[must_use]
    pub const fn is_closed(&self) -> bool {
        self.channel.closed_reason.is_some()
    }

    #[must_use]
    pub fn closure_reason(&self) -> Option<&'a str> {
        self.channel.closed_reason.as_deref()
    }
}

/// Isolated dual-lane channel separating a bounded coalescing preview queue from
/// an ordered bounded control-reply queue.
#[derive(Debug, Clone)]
pub struct PreviewControlChannel {
    preview_capacity: usize,
    max_control_replies: usize,
    preview_queue: VecDeque<PreviewFrame>,
    coalesced_frames: u64,
    total_preview_frames_received: u64,
    control_replies: VecDeque<ControlReply>,
    closed_reason: Option<String>,
}

impl PreviewControlChannel {
    /// Creates a new isolated preview/control channel with strictly positive bounds.
    pub fn new(preview_capacity: usize, max_control_replies: usize) -> Result<Self, SyncError> {
        if preview_capacity == 0 {
            return Err(SyncError::InvalidCapacity {
                queue: "preview",
                capacity: 0,
            });
        }
        if max_control_replies == 0 {
            return Err(SyncError::InvalidCapacity {
                queue: "control_replies",
                capacity: 0,
            });
        }
        Ok(Self {
            preview_capacity,
            max_control_replies,
            preview_queue: VecDeque::with_capacity(preview_capacity),
            coalesced_frames: 0,
            total_preview_frames_received: 0,
            control_replies: VecDeque::with_capacity(max_control_replies),
            closed_reason: None,
        })
    }

    /// Borrows a read-only [`PreviewReader`] with zero action or control authority.
    #[must_use]
    pub const fn preview_reader(&self) -> PreviewReader<'_> {
        PreviewReader { channel: self }
    }

    /// Pushes a preview frame into the bounded coalescing preview lane.
    ///
    /// When the preview queue is full, the oldest obsolete preview frame is evicted
    /// and `coalesced_frames` is incremented; the control-reply queue is untouched.
    pub fn push_preview(&mut self, frame: PreviewFrame) -> Result<(), SyncError> {
        if let Some(ref reason) = self.closed_reason {
            return Err(SyncError::ChannelClosed {
                reason: reason.clone(),
            });
        }
        if self.preview_queue.len() == self.preview_capacity {
            let _ = self.preview_queue.pop_front();
            self.coalesced_frames = self.coalesced_frames.saturating_add(1);
        }
        self.preview_queue.push_back(frame);
        self.total_preview_frames_received = self.total_preview_frames_received.saturating_add(1);
        Ok(())
    }

    /// Pops the oldest retained preview frame from the preview lane.
    pub fn pop_preview(&mut self) -> Option<PreviewFrame> {
        self.preview_queue.pop_front()
    }

    /// Appends an ordered control reply to the bounded FIFO control lane.
    ///
    /// Preview bursts never evict, delay, or reorder entries in this lane.
    pub fn push_control_reply(&mut self, reply: ControlReply) -> Result<(), SyncError> {
        if let Some(ref reason) = self.closed_reason {
            return Err(SyncError::ChannelClosed {
                reason: reason.clone(),
            });
        }
        if self.control_replies.len() >= self.max_control_replies {
            return Err(SyncError::ControlQueueFull {
                capacity: self.max_control_replies,
            });
        }
        self.control_replies.push_back(reply);
        Ok(())
    }

    /// Pops the next control reply in strict FIFO order.
    pub fn pop_control_reply(&mut self) -> Option<ControlReply> {
        self.control_replies.pop_front()
    }

    /// Explicitly closes the channel, rejecting all future preview and control sends
    /// while recording the closure reason and discarding volatile preview frames.
    pub fn close(&mut self, reason: impl Into<String>) -> ChannelClosureReceipt {
        let raw_reason = reason.into();
        let normalized = if raw_reason.trim().is_empty() {
            "channel_closed".to_string()
        } else {
            raw_reason.trim().to_string()
        };
        let effective_reason = match self.closed_reason {
            Some(ref existing) => existing.clone(),
            None => {
                self.closed_reason = Some(normalized.clone());
                normalized
            }
        };
        let discarded_preview_frames = self.preview_queue.len();
        self.preview_queue.clear();
        ChannelClosureReceipt {
            schema: PREVIEW_SCHEMA_V1,
            reason: effective_reason,
            discarded_preview_frames,
            remaining_control_replies: self.control_replies.len(),
            local_state_intact: true,
        }
    }

    #[must_use]
    pub const fn is_closed(&self) -> bool {
        self.closed_reason.is_some()
    }

    #[must_use]
    pub fn closure_reason(&self) -> Option<&str> {
        self.closed_reason.as_deref()
    }

    #[must_use]
    pub const fn preview_capacity(&self) -> usize {
        self.preview_capacity
    }

    #[must_use]
    pub fn preview_len(&self) -> usize {
        self.preview_queue.len()
    }

    #[must_use]
    pub const fn coalesced_frames(&self) -> u64 {
        self.coalesced_frames
    }

    #[must_use]
    pub const fn total_preview_frames_received(&self) -> u64 {
        self.total_preview_frames_received
    }

    #[must_use]
    pub const fn control_reply_capacity(&self) -> usize {
        self.max_control_replies
    }

    #[must_use]
    pub fn control_reply_len(&self) -> usize {
        self.control_replies.len()
    }
}

// ---------------------------------------------------------------- Revision-Bound Chunked State Sync

/// Header declaring a revision-bound chunked state transfer (`footwork.sync/1`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct UpdateHeader {
    pub update_id: String,
    pub base_revision: u64,
    pub total_chunks: u32,
    pub expected_sha256: String,
    pub max_chunk_bytes: usize,
}

impl UpdateHeader {
    /// Creates a new update header. Full admission checks run in [`StateTransferStager::begin_update`].
    #[must_use]
    pub fn new(
        update_id: impl Into<String>,
        base_revision: u64,
        total_chunks: u32,
        expected_sha256: impl Into<String>,
        max_chunk_bytes: usize,
    ) -> Self {
        Self {
            update_id: update_id.into(),
            base_revision,
            total_chunks,
            expected_sha256: expected_sha256.into(),
            max_chunk_bytes,
        }
    }

    #[must_use]
    pub const fn schema(&self) -> &'static str {
        SYNC_SCHEMA_V1
    }
}

/// Single bounded payload chunk belonging to a staged [`UpdateHeader`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StateChunk {
    pub update_id: String,
    pub chunk_index: u32,
    pub payload: Vec<u8>,
}

impl StateChunk {
    #[must_use]
    pub fn new(update_id: impl Into<String>, chunk_index: u32, payload: Vec<u8>) -> Self {
        Self {
            update_id: update_id.into(),
            chunk_index,
            payload,
        }
    }
}

/// Receipt returned when [`StateTransferStager::commit`] atomically advances the revision.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SyncCommitReceipt {
    schema: &'static str,
    update_id: String,
    previous_revision: u64,
    new_revision: u64,
    state_digest: String,
    chunk_count: u32,
    total_bytes: usize,
}

impl SyncCommitReceipt {
    #[must_use]
    pub const fn schema(&self) -> &'static str {
        self.schema
    }

    #[must_use]
    pub fn update_id(&self) -> &str {
        &self.update_id
    }

    #[must_use]
    pub const fn previous_revision(&self) -> u64 {
        self.previous_revision
    }

    #[must_use]
    pub const fn new_revision(&self) -> u64 {
        self.new_revision
    }

    #[must_use]
    pub fn state_digest(&self) -> &str {
        &self.state_digest
    }

    #[must_use]
    pub const fn chunk_count(&self) -> u32 {
        self.chunk_count
    }

    #[must_use]
    pub const fn total_bytes(&self) -> usize {
        self.total_bytes
    }
}

/// Receipt returned when [`StateTransferStager::restart`] discards any staged incomplete edit.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RestartReceipt {
    schema: &'static str,
    preserved_revision: u64,
    preserved_digest: String,
    discarded_staged_update_id: Option<String>,
    replayed_mutations: u64,
    seen_update_count: usize,
}

impl RestartReceipt {
    #[must_use]
    pub const fn schema(&self) -> &'static str {
        self.schema
    }

    #[must_use]
    pub const fn preserved_revision(&self) -> u64 {
        self.preserved_revision
    }

    #[must_use]
    pub fn preserved_digest(&self) -> &str {
        &self.preserved_digest
    }

    #[must_use]
    pub fn discarded_staged_update_id(&self) -> Option<&str> {
        self.discarded_staged_update_id.as_deref()
    }

    /// Always `0`: restart never replays a prior or staged mutation.
    #[must_use]
    pub const fn replayed_mutations(&self) -> u64 {
        self.replayed_mutations
    }

    #[must_use]
    pub const fn seen_update_count(&self) -> usize {
        self.seen_update_count
    }
}

#[derive(Debug, Clone)]
struct StagedUpdate {
    header: UpdateHeader,
    chunks: BTreeMap<u32, Vec<u8>>,
}

/// Revision-bound atomic state transfer stager enforcing SHA-256 integrity,
/// single-flight staging, and no-replay restarts (`footwork.sync/1`).
#[derive(Debug, Clone)]
pub struct StateTransferStager {
    revision: u64,
    committed_state: Vec<u8>,
    state_digest: String,
    seen_update_ids: BTreeSet<String>,
    staged: Option<StagedUpdate>,
    restart_count: u64,
}

impl StateTransferStager {
    /// Creates a stager initialized at revision `0` with `initial_state`.
    #[must_use]
    pub fn new(initial_state: Vec<u8>) -> Self {
        Self::from_snapshot(0, initial_state)
    }

    /// Creates a stager initialized at revision `0` with empty committed state.
    #[must_use]
    pub fn empty() -> Self {
        Self::new(Vec::new())
    }

    /// Creates a stager restored from an already-committed snapshot and revision.
    #[must_use]
    pub fn from_snapshot(revision: u64, committed_state: Vec<u8>) -> Self {
        let state_digest = compute_state_sha256(&committed_state);
        Self {
            revision,
            committed_state,
            state_digest,
            seen_update_ids: BTreeSet::new(),
            staged: None,
            restart_count: 0,
        }
    }

    #[must_use]
    pub const fn schema(&self) -> &'static str {
        SYNC_SCHEMA_V1
    }

    #[must_use]
    pub const fn revision(&self) -> u64 {
        self.revision
    }

    #[must_use]
    pub fn state_digest(&self) -> &str {
        &self.state_digest
    }

    #[must_use]
    pub fn committed_state(&self) -> &[u8] {
        &self.committed_state
    }

    #[must_use]
    pub const fn has_staged_update(&self) -> bool {
        self.staged.is_some()
    }

    #[must_use]
    pub fn staged_update_id(&self) -> Option<&str> {
        self.staged.as_ref().map(|s| s.header.update_id.as_str())
    }

    #[must_use]
    pub fn seen_update_count(&self) -> usize {
        self.seen_update_ids.len()
    }

    #[must_use]
    pub fn has_seen_update(&self, update_id: &str) -> bool {
        self.seen_update_ids.contains(update_id)
    }

    #[must_use]
    pub const fn restart_count(&self) -> u64 {
        self.restart_count
    }

    /// Begins a new single-flight chunked state transfer against the current revision.
    ///
    /// Rejects duplicate `update_id`, interleaved updates, base revision mismatches,
    /// zero/oversized chunk declarations, and invalid SHA-256 digest formats.
    pub fn begin_update(&mut self, header: UpdateHeader) -> Result<(), SyncError> {
        validate_sync_id(&header.update_id, "update_id")?;

        if self.seen_update_ids.contains(&header.update_id) {
            return Err(SyncError::DuplicateUpdate {
                update_id: header.update_id,
            });
        }
        if let Some(ref active) = self.staged {
            return Err(SyncError::InterleavedUpdate {
                active_update_id: active.header.update_id.clone(),
                attempted_update_id: header.update_id,
            });
        }
        if header.base_revision != self.revision {
            return Err(SyncError::RevisionMismatch {
                expected: self.revision,
                actual: header.base_revision,
            });
        }
        if header.total_chunks == 0 || header.total_chunks > MAX_UPDATE_CHUNKS {
            return Err(SyncError::InvalidChunkCount {
                total_chunks: header.total_chunks,
            });
        }
        if header.max_chunk_bytes == 0 || header.max_chunk_bytes > MAX_CHUNK_BYTES_LIMIT {
            return Err(SyncError::InvalidMaxChunkBytes {
                max_chunk_bytes: header.max_chunk_bytes,
            });
        }
        let declared_bytes =
            u64::from(header.total_chunks).saturating_mul(header.max_chunk_bytes as u64);
        if declared_bytes > MAX_TOTAL_STATE_BYTES as u64 {
            return Err(SyncError::TransferLimitExceeded {
                declared_bytes,
                max_bytes: MAX_TOTAL_STATE_BYTES,
            });
        }
        if !is_sha256_hex(&header.expected_sha256) {
            return Err(SyncError::InvalidDigestFormat {
                digest: header.expected_sha256,
            });
        }

        self.seen_update_ids.insert(header.update_id.clone());
        self.staged = Some(StagedUpdate {
            header,
            chunks: BTreeMap::new(),
        });
        Ok(())
    }

    /// Stages one bounded payload chunk for the currently active update.
    pub fn stage_chunk(&mut self, chunk: StateChunk) -> Result<(), SyncError> {
        let Some(ref mut active) = self.staged else {
            return Err(SyncError::NoActiveUpdate);
        };
        if chunk.update_id != active.header.update_id {
            return Err(SyncError::UpdateIdMismatch {
                expected: active.header.update_id.clone(),
                actual: chunk.update_id,
            });
        }
        if chunk.chunk_index >= active.header.total_chunks {
            return Err(SyncError::ChunkIndexOutOfRange {
                chunk_index: chunk.chunk_index,
                total_chunks: active.header.total_chunks,
            });
        }
        if chunk.payload.len() > active.header.max_chunk_bytes {
            return Err(SyncError::ChunkTooLarge {
                actual: chunk.payload.len(),
                max: active.header.max_chunk_bytes,
            });
        }
        if active.chunks.contains_key(&chunk.chunk_index) {
            return Err(SyncError::DuplicateChunk {
                update_id: active.header.update_id.clone(),
                chunk_index: chunk.chunk_index,
            });
        }
        active.chunks.insert(chunk.chunk_index, chunk.payload);
        Ok(())
    }

    /// Verifies completeness and SHA-256 digest of the staged update and atomically
    /// advances `revision += 1` along with the committed state and digest.
    ///
    /// Any completeness or digest failure leaves `revision`, `committed_state`, and
    /// `state_digest` completely untouched.
    pub fn commit(&mut self, update_id: &str) -> Result<SyncCommitReceipt, SyncError> {
        let Some(ref active) = self.staged else {
            return Err(SyncError::NoActiveUpdate);
        };
        if active.header.update_id != update_id {
            return Err(SyncError::UpdateIdMismatch {
                expected: active.header.update_id.clone(),
                actual: update_id.to_string(),
            });
        }

        let expected_chunks = active.header.total_chunks;
        let received_chunks = u32::try_from(active.chunks.len()).unwrap_or(u32::MAX);
        if received_chunks != expected_chunks {
            return Err(SyncError::IncompleteUpdate {
                update_id: active.header.update_id.clone(),
                received_chunks,
                expected_chunks,
            });
        }
        for idx in 0..expected_chunks {
            if !active.chunks.contains_key(&idx) {
                return Err(SyncError::IncompleteUpdate {
                    update_id: active.header.update_id.clone(),
                    received_chunks,
                    expected_chunks,
                });
            }
        }

        let mut total_bytes: usize = 0;
        for chunk in active.chunks.values() {
            total_bytes = total_bytes
                .checked_add(chunk.len())
                .filter(|&sum| sum <= MAX_TOTAL_STATE_BYTES)
                .ok_or(SyncError::TransferLimitExceeded {
                    declared_bytes: (MAX_TOTAL_STATE_BYTES as u64).saturating_add(1),
                    max_bytes: MAX_TOTAL_STATE_BYTES,
                })?;
        }

        let mut assembled = Vec::with_capacity(total_bytes);
        for idx in 0..expected_chunks {
            if let Some(chunk) = active.chunks.get(&idx) {
                assembled.extend_from_slice(chunk);
            }
        }

        let actual_digest = compute_state_sha256(&assembled);
        if actual_digest != active.header.expected_sha256 {
            let expected = active.header.expected_sha256.clone();
            let id = active.header.update_id.clone();
            // Discard the tampered staged update while retaining its update_id in
            // seen_update_ids so it cannot be replayed and committed state stays intact.
            self.staged = None;
            return Err(SyncError::DigestMismatch {
                update_id: id,
                expected,
                actual: actual_digest,
            });
        }

        let next_revision = self
            .revision
            .checked_add(1)
            .ok_or(SyncError::RevisionOverflow)?;

        let previous_revision = self.revision;
        let committed_id = active.header.update_id.clone();
        self.revision = next_revision;
        self.committed_state = assembled;
        self.state_digest = actual_digest.clone();
        self.staged = None;

        Ok(SyncCommitReceipt {
            schema: SYNC_SCHEMA_V1,
            update_id: committed_id,
            previous_revision,
            new_revision: next_revision,
            state_digest: actual_digest,
            chunk_count: expected_chunks,
            total_bytes,
        })
    }

    /// Explicitly discards any currently staged incomplete update without advancing
    /// `revision` or clearing `seen_update_ids`.
    pub fn abort_staged(&mut self) -> Option<String> {
        self.staged.take().map(|s| s.header.update_id)
    }

    /// Simulates a process/session restart: clears any staged incomplete edit,
    /// preserves the committed `revision`, `state_digest`, and `seen_update_ids`,
    /// and never replays any mutation.
    pub fn restart(&mut self) -> RestartReceipt {
        let discarded_staged_update_id = self.staged.take().map(|s| s.header.update_id);
        self.restart_count = self.restart_count.saturating_add(1);
        RestartReceipt {
            schema: SYNC_SCHEMA_V1,
            preserved_revision: self.revision,
            preserved_digest: self.state_digest.clone(),
            discarded_staged_update_id,
            replayed_mutations: 0,
            seen_update_count: self.seen_update_ids.len(),
        }
    }
}

// ---------------------------------------------------------------- strict JSON wire decoder

/// Decodes and validates a `footwork.sync/1` JSON [`UpdateHeader`] without dynamic `Value` trees.
pub fn decode_update_header(bytes: &[u8]) -> Result<UpdateHeader, SyncError> {
    let raw: RawUpdateHeader =
        serde_json::from_slice(bytes).map_err(|err| SyncError::InvalidJson(err.to_string()))?;
    let schema = raw.schema.ok_or(SyncError::MissingField("schema"))?;
    if schema != SYNC_SCHEMA_V1 {
        return Err(SyncError::UnsupportedSchema {
            expected: SYNC_SCHEMA_V1,
            actual: schema,
        });
    }
    let update_id = raw.update_id.ok_or(SyncError::MissingField("update_id"))?;
    validate_sync_id(&update_id, "update_id")?;
    let base_revision = raw
        .base_revision
        .ok_or(SyncError::MissingField("base_revision"))?;
    let total_chunks = raw
        .total_chunks
        .ok_or(SyncError::MissingField("total_chunks"))?;
    if total_chunks == 0 || total_chunks > MAX_UPDATE_CHUNKS {
        return Err(SyncError::InvalidChunkCount { total_chunks });
    }
    let expected_sha256 = raw
        .expected_sha256
        .ok_or(SyncError::MissingField("expected_sha256"))?;
    if !is_sha256_hex(&expected_sha256) {
        return Err(SyncError::InvalidDigestFormat {
            digest: expected_sha256,
        });
    }
    let max_chunk_bytes = raw
        .max_chunk_bytes
        .ok_or(SyncError::MissingField("max_chunk_bytes"))?;
    if max_chunk_bytes == 0 || max_chunk_bytes > MAX_CHUNK_BYTES_LIMIT {
        return Err(SyncError::InvalidMaxChunkBytes { max_chunk_bytes });
    }
    let declared_bytes = u64::from(total_chunks).saturating_mul(max_chunk_bytes as u64);
    if declared_bytes > MAX_TOTAL_STATE_BYTES as u64 {
        return Err(SyncError::TransferLimitExceeded {
            declared_bytes,
            max_bytes: MAX_TOTAL_STATE_BYTES,
        });
    }
    Ok(UpdateHeader {
        update_id,
        base_revision,
        total_chunks,
        expected_sha256,
        max_chunk_bytes,
    })
}

fn set_once<T, M: de::Error>(slot: &mut Option<T>, value: T, field: &'static str) -> Result<(), M> {
    if slot.is_some() {
        return Err(de::Error::custom(format!("duplicate field {field:?}")));
    }
    *slot = Some(value);
    Ok(())
}

struct RawUpdateHeader {
    schema: Option<String>,
    update_id: Option<String>,
    base_revision: Option<u64>,
    total_chunks: Option<u32>,
    expected_sha256: Option<String>,
    max_chunk_bytes: Option<usize>,
}

impl<'de> Deserialize<'de> for RawUpdateHeader {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct HeaderVisitor;
        impl<'de> Visitor<'de> for HeaderVisitor {
            type Value = RawUpdateHeader;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a footwork.sync/1 update header JSON object")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut schema = None;
                let mut update_id = None;
                let mut base_revision = None;
                let mut total_chunks = None;
                let mut expected_sha256 = None;
                let mut max_chunk_bytes = None;

                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "schema" => set_once(&mut schema, map.next_value()?, "schema")?,
                        "update_id" => set_once(&mut update_id, map.next_value()?, "update_id")?,
                        "base_revision" => {
                            set_once(&mut base_revision, map.next_value()?, "base_revision")?
                        }
                        "total_chunks" => {
                            set_once(&mut total_chunks, map.next_value()?, "total_chunks")?
                        }
                        "expected_sha256" => {
                            set_once(&mut expected_sha256, map.next_value()?, "expected_sha256")?
                        }
                        "max_chunk_bytes" => {
                            set_once(&mut max_chunk_bytes, map.next_value()?, "max_chunk_bytes")?
                        }
                        other => {
                            return Err(de::Error::custom(format!(
                                "unexpected field {other:?} in update header"
                            )));
                        }
                    }
                }
                Ok(RawUpdateHeader {
                    schema,
                    update_id,
                    base_revision,
                    total_chunks,
                    expected_sha256,
                    max_chunk_bytes,
                })
            }
        }
        deserializer.deserialize_map(HeaderVisitor)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn standalone_sync_preview_burst_isolated_from_control_replies() {
        let mut channel = PreviewControlChannel::new(2, 4).expect("channel");
        channel
            .push_control_reply(
                ControlReply::new(1, "req-1", ControlReplyStatus::Accepted, None).expect("reply"),
            )
            .expect("push reply 1");
        for seq in 1..=25u64 {
            let frame = PreviewFrame::new(seq, 1, 1280, 720, seq * 1_000, vec![seq as u8; 8])
                .expect("frame");
            channel.push_preview(frame).expect("push preview");
        }
        channel
            .push_control_reply(
                ControlReply::new(2, "req-2", ControlReplyStatus::Settled, None).expect("reply"),
            )
            .expect("push reply 2");

        let reader = channel.preview_reader();
        assert_eq!(reader.schema(), PREVIEW_SCHEMA_V1);
        assert!(!reader.has_action_authority());
        assert!(!reader.has_control_authority());
        assert_eq!(reader.buffered_count(), 2);
        assert_eq!(reader.coalesced_frames(), 23);
        assert_eq!(reader.latest_frame().expect("latest").frame_seq(), 25);

        let r1 = channel.pop_control_reply().expect("first reply");
        let r2 = channel.pop_control_reply().expect("second reply");
        assert_eq!(r1.reply_seq(), 1);
        assert_eq!(r2.reply_seq(), 2);
    }

    #[test]
    fn standalone_sync_chunked_commit_and_restart_no_replay() {
        let mut stager = StateTransferStager::empty();
        let payload = b"hello-state-v1".to_vec();
        let digest = compute_state_sha256(&payload);

        stager
            .begin_update(UpdateHeader::new("upd-1", 0, 2, digest.clone(), 8))
            .expect("begin");
        stager
            .stage_chunk(StateChunk::new("upd-1", 0, payload[..6].to_vec()))
            .expect("chunk 0");
        assert!(matches!(
            stager.commit("upd-1"),
            Err(SyncError::IncompleteUpdate {
                received_chunks: 1,
                expected_chunks: 2,
                ..
            })
        ));
        assert_eq!(stager.revision(), 0);

        stager
            .stage_chunk(StateChunk::new("upd-1", 1, payload[6..].to_vec()))
            .expect("chunk 1");
        let receipt = stager.commit("upd-1").expect("commit");
        assert_eq!(receipt.schema(), SYNC_SCHEMA_V1);
        assert_eq!(receipt.new_revision(), 1);
        assert_eq!(receipt.state_digest(), digest);
        assert_eq!(stager.committed_state(), payload.as_slice());

        let restart = stager.restart();
        assert_eq!(restart.preserved_revision(), 1);
        assert_eq!(restart.replayed_mutations(), 0);

        assert!(matches!(
            stager.begin_update(UpdateHeader::new("upd-1", 1, 1, digest, 32)),
            Err(SyncError::DuplicateUpdate { .. })
        ));
    }
}
