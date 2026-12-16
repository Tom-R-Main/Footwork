use std::error::Error;
use std::fmt;
use std::marker::PhantomData;

use serde::Deserialize;
use serde::de::{self, Deserializer, MapAccess, SeqAccess, Visitor};

/// Supported Footwork CLI envelope `schema_version`.
pub const ENVELOPE_SCHEMA_V1: &str = "1";

/// Required envelope `effect_verification` marker.
const EFFECT_VERIFICATION_NOT_ASSERTED: &str = "not_asserted";

/// Supported `data.action.schema` version.
pub const ACTION_SCHEMA_V1: &str = "footwork.action/1";

/// Supported action operations in `footwork.action/1`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum ActionOp {
    Click,
    Type,
    Append,
    Enter,
    Scroll,
    Hover,
    Drag,
    Key,
    Hotkey,
    Menu,
    Navigate,
}

impl ActionOp {
    /// All 11 qualified operations supported by `footwork.action/1`.
    pub const ALL: [Self; 11] = [
        Self::Click,
        Self::Type,
        Self::Append,
        Self::Enter,
        Self::Scroll,
        Self::Hover,
        Self::Drag,
        Self::Key,
        Self::Hotkey,
        Self::Menu,
        Self::Navigate,
    ];

    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Click => "click",
            Self::Type => "type",
            Self::Append => "append",
            Self::Enter => "enter",
            Self::Scroll => "scroll",
            Self::Hover => "hover",
            Self::Drag => "drag",
            Self::Key => "key",
            Self::Hotkey => "hotkey",
            Self::Menu => "menu",
            Self::Navigate => "navigate",
        }
    }

    /// Parse a wire operation name into a qualified [`ActionOp`].
    #[must_use]
    pub fn parse(raw: &str) -> Option<Self> {
        match raw {
            "click" => Some(Self::Click),
            "type" => Some(Self::Type),
            "append" => Some(Self::Append),
            "enter" => Some(Self::Enter),
            "scroll" => Some(Self::Scroll),
            "hover" => Some(Self::Hover),
            "drag" => Some(Self::Drag),
            "key" => Some(Self::Key),
            "hotkey" => Some(Self::Hotkey),
            "menu" => Some(Self::Menu),
            "navigate" => Some(Self::Navigate),
            _ => None,
        }
    }

    /// Advertised `do <op>` command string for capability checks in `schema`.
    #[must_use]
    pub const fn do_command_name(self) -> &'static str {
        match self {
            Self::Click => "do click",
            Self::Type => "do type",
            Self::Append => "do append",
            Self::Enter => "do enter",
            Self::Scroll => "do scroll",
            Self::Hover => "do hover",
            Self::Drag => "do drag",
            Self::Key => "do key",
            Self::Hotkey => "do hotkey",
            Self::Menu => "do menu",
            Self::Navigate => "do navigate",
        }
    }
}

impl fmt::Display for ActionOp {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Lifecycle phase of a projected action result.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Phase {
    Resolved,
    Refused,
    Pending,
    Replayed,
}

impl Phase {
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Resolved => "resolved",
            Self::Refused => "refused",
            Self::Pending => "pending",
            Self::Replayed => "replayed",
        }
    }

    fn parse(raw: &str) -> Option<Self> {
        match raw {
            "resolved" => Some(Self::Resolved),
            "refused" => Some(Self::Refused),
            "pending" => Some(Self::Pending),
            "replayed" => Some(Self::Replayed),
            _ => None,
        }
    }
}

impl fmt::Display for Phase {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Structured effect reported by a `footwork.action/1` projection.
///
/// Unrecognized non-empty effect strings are retained in [`Effect::Unknown`]
/// for inspection without being coerced into a known variant.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub enum Effect {
    Confirmed,
    Partial,
    Unverifiable,
    SuspectedNoop,
    Refused,
    Unknown(String),
}

impl Effect {
    #[must_use]
    pub fn as_str(&self) -> &str {
        match self {
            Self::Confirmed => "confirmed",
            Self::Partial => "partial",
            Self::Unverifiable => "unverifiable",
            Self::SuspectedNoop => "suspected_noop",
            Self::Refused => "refused",
            Self::Unknown(raw) => raw.as_str(),
        }
    }

    fn from_nonempty(raw: String) -> Self {
        match raw.as_str() {
            "confirmed" => Self::Confirmed,
            "partial" => Self::Partial,
            "unverifiable" => Self::Unverifiable,
            "suspected_noop" => Self::SuspectedNoop,
            "refused" => Self::Refused,
            _ => Self::Unknown(raw),
        }
    }
}

impl fmt::Display for Effect {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Validated `footwork.action/1` projection decoded from a CLI JSON v1 envelope.
///
/// This type intentionally exposes no high-level success boolean; callers must
/// inspect [`Self::phase`], [`Self::dispatched`], [`Self::may_have_dispatched`],
/// and [`Self::effect`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ActionResult {
    op: ActionOp,
    phase: Phase,
    dispatched: Option<bool>,
    effect: Option<Effect>,
    session_ref: Option<String>,
    operation_id: Option<String>,
    action_id: Option<String>,
    take_id: Option<String>,
    snapshot_id: Option<String>,
    readback_snapshot_id: Option<String>,
    delivery: Option<String>,
    code: Option<String>,
}

impl ActionResult {
    #[must_use]
    pub const fn schema(&self) -> &'static str {
        ACTION_SCHEMA_V1
    }

    #[must_use]
    pub const fn op(&self) -> ActionOp {
        self.op
    }

    #[must_use]
    pub const fn phase(&self) -> Phase {
        self.phase
    }

    /// Dispatch state: `Some(true)` dispatched, `Some(false)` not dispatched,
    /// or `None` when dispatch is unknown.
    #[must_use]
    pub const fn dispatched(&self) -> Option<bool> {
        self.dispatched
    }

    /// Returns `false` only when dispatch is explicitly `Some(false)`.
    ///
    /// Both `Some(true)` and `None` (unknown) return `true`, preventing callers
    /// from treating unknown dispatch as safe to retry.
    #[must_use]
    pub const fn may_have_dispatched(&self) -> bool {
        !matches!(self.dispatched, Some(false))
    }

    #[must_use]
    pub const fn effect(&self) -> Option<&Effect> {
        self.effect.as_ref()
    }

    #[must_use]
    pub fn session_ref(&self) -> Option<&str> {
        self.session_ref.as_deref()
    }

    #[must_use]
    pub fn operation_id(&self) -> Option<&str> {
        self.operation_id.as_deref()
    }

    #[must_use]
    pub fn action_id(&self) -> Option<&str> {
        self.action_id.as_deref()
    }

    #[must_use]
    pub fn take_id(&self) -> Option<&str> {
        self.take_id.as_deref()
    }

    #[must_use]
    pub fn snapshot_id(&self) -> Option<&str> {
        self.snapshot_id.as_deref()
    }

    #[must_use]
    pub fn readback_snapshot_id(&self) -> Option<&str> {
        self.readback_snapshot_id.as_deref()
    }

    #[must_use]
    pub fn delivery(&self) -> Option<&str> {
        self.delivery.as_deref()
    }

    #[must_use]
    pub fn code(&self) -> Option<&str> {
        self.code.as_deref()
    }
}

/// Errors produced when decoding or validating a Footwork CLI JSON v1 action envelope.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DecodeError {
    /// Malformed JSON, wrong value type, missing required field, or duplicate known field.
    InvalidJson(String),
    /// Envelope `schema_version` is not `"1"`.
    UnsupportedEnvelopeVersion(String),
    /// Envelope `command_completed` disagrees with `exit_code == 0`.
    InconsistentEnvelope {
        exit_code: i64,
        command_completed: bool,
    },
    /// Envelope `effect_verification` is not `"not_asserted"`.
    UnsupportedEffectVerification(String),
    /// `data.action.schema` is not `"footwork.action/1"`.
    UnsupportedActionSchema(String),
    /// `data.action.op` is not a supported operation.
    UnsupportedOperation(String),
    /// `data.action.phase` is not a supported phase.
    InvalidPhase(String),
    /// A string field that must be non-empty was empty or whitespace-only.
    EmptyField(&'static str),
    /// A legacy sibling field had an invalid JSON shape alongside `data.action`.
    InvalidShape(&'static str),
    /// An internal invariant of `data.action` was violated.
    ContradictoryAction(&'static str),
    /// Legacy sibling dispatch evidence disagrees with `data.action.dispatched`.
    ContradictoryDispatch {
        source: &'static str,
        legacy: Option<bool>,
        action: Option<bool>,
    },
    /// Legacy sibling `operation_id` disagrees with `data.action.operation_id` or another sibling.
    ConflictingOperationId { source: &'static str },
    /// Legacy `data.effect` or `data.receipt.effect` disagrees with `data.action.effect`.
    ConflictingEffect { source: &'static str },
}

impl DecodeError {
    /// Returns a stable, untrusted-input-free error category label.
    #[must_use]
    pub const fn kind(&self) -> &'static str {
        match self {
            Self::InvalidJson(_) => "invalid_json",
            Self::UnsupportedEnvelopeVersion(_) => "unsupported_envelope_version",
            Self::InconsistentEnvelope { .. } => "inconsistent_envelope",
            Self::UnsupportedEffectVerification(_) => "unsupported_effect_verification",
            Self::UnsupportedActionSchema(_) => "unsupported_action_schema",
            Self::UnsupportedOperation(_) => "unsupported_operation",
            Self::InvalidPhase(_) => "invalid_phase",
            Self::EmptyField(_) => "empty_field",
            Self::InvalidShape(_) => "invalid_shape",
            Self::ContradictoryAction(_) => "contradictory_action",
            Self::ContradictoryDispatch { .. } => "contradictory_dispatch",
            Self::ConflictingOperationId { .. } => "conflicting_operation_id",
            Self::ConflictingEffect { .. } => "conflicting_effect",
        }
    }
}

impl fmt::Display for DecodeError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidJson(msg) => write!(f, "invalid JSON envelope: {msg}"),
            Self::UnsupportedEnvelopeVersion(v) => {
                write!(f, "unsupported envelope schema_version: {v:?}")
            }
            Self::InconsistentEnvelope {
                exit_code,
                command_completed,
            } => write!(
                f,
                "envelope command_completed ({command_completed}) disagrees with exit_code ({exit_code})"
            ),
            Self::UnsupportedEffectVerification(v) => {
                write!(f, "unsupported envelope effect_verification: {v:?}")
            }
            Self::UnsupportedActionSchema(v) => {
                write!(f, "unsupported action schema: {v:?}")
            }
            Self::UnsupportedOperation(op) => {
                write!(f, "unsupported action operation: {op:?}")
            }
            Self::InvalidPhase(phase) => write!(f, "invalid action phase: {phase:?}"),
            Self::EmptyField(field) => write!(f, "field {field} must be a non-empty string"),
            Self::InvalidShape(field) => write!(f, "field {field} has invalid JSON shape"),
            Self::ContradictoryAction(reason) => write!(f, "contradictory action: {reason}"),
            Self::ContradictoryDispatch {
                source,
                legacy,
                action,
            } => write!(
                f,
                "contradictory dispatch between {source} ({legacy:?}) and data.action.dispatched ({action:?})"
            ),
            Self::ConflictingOperationId { source } => {
                write!(f, "conflicting operation_id at {source}")
            }
            Self::ConflictingEffect { source } => {
                write!(f, "conflicting effect at {source}")
            }
        }
    }
}

impl Error for DecodeError {}

/// Decode a `footwork.action/1` projection from a raw Footwork CLI JSON v1 envelope.
///
/// Returns `Ok(None)` when the envelope is valid v1 JSON but carries no `data.action`
/// projection (`data` absent/null, or `data.action` absent/null). Absence is never
/// promoted to success, and nothing is inferred from `exit_code`, `output`, or `diagnostics`.
pub fn decode_action(bytes: &[u8]) -> Result<Option<ActionResult>, DecodeError> {
    let JsonObjectOnly(envelope): JsonObjectOnly<RawEnvelope> =
        serde_json::from_slice(bytes).map_err(|err| DecodeError::InvalidJson(err.to_string()))?;

    if envelope.schema_version != ENVELOPE_SCHEMA_V1 {
        return Err(DecodeError::UnsupportedEnvelopeVersion(
            envelope.schema_version,
        ));
    }
    if envelope.command_completed != (envelope.exit_code == 0) {
        return Err(DecodeError::InconsistentEnvelope {
            exit_code: envelope.exit_code,
            command_completed: envelope.command_completed,
        });
    }
    if envelope.effect_verification != EFFECT_VERIFICATION_NOT_ASSERTED {
        return Err(DecodeError::UnsupportedEffectVerification(
            envelope.effect_verification,
        ));
    }

    let mut data = match envelope.data {
        Some(JsonObjectOnly(data)) => data,
        None => return Ok(None),
    };

    let raw_action = match data.action.take() {
        Some(JsonObjectOnly(action)) => action,
        None => return Ok(None),
    };

    let action = validate_action(raw_action)?;
    validate_legacy_consistency(&data, &action)?;

    Ok(Some(action))
}

fn validate_action(raw: RawAction) -> Result<ActionResult, DecodeError> {
    if raw.schema != ACTION_SCHEMA_V1 {
        return Err(DecodeError::UnsupportedActionSchema(raw.schema));
    }

    let op = match ActionOp::parse(&raw.op) {
        Some(op) => op,
        None => return Err(DecodeError::UnsupportedOperation(raw.op)),
    };

    let phase = match Phase::parse(&raw.phase) {
        Some(phase) => phase,
        None => return Err(DecodeError::InvalidPhase(raw.phase)),
    };

    let effect = match raw.effect {
        Some(s) => {
            if s.trim().is_empty() {
                return Err(DecodeError::EmptyField("data.action.effect"));
            }
            Some(Effect::from_nonempty(s))
        }
        None => None,
    };

    let session_ref = validate_optional_nonempty(raw.session_ref, "data.action.session_ref")?;
    let operation_id = validate_optional_nonempty(raw.operation_id, "data.action.operation_id")?;
    let action_id = validate_optional_nonempty(raw.action_id, "data.action.action_id")?;
    let take_id = validate_optional_nonempty(raw.take_id, "data.action.take_id")?;
    let snapshot_id = validate_optional_nonempty(raw.snapshot_id, "data.action.snapshot_id")?;
    let readback_snapshot_id =
        validate_optional_nonempty(raw.readback_snapshot_id, "data.action.readback_snapshot_id")?;
    let delivery = validate_optional_nonempty(raw.delivery, "data.action.delivery")?;
    let code = validate_optional_nonempty(raw.code, "data.action.code")?;

    let dispatched = raw.dispatched;

    match phase {
        Phase::Refused => {
            if dispatched != Some(false) {
                return Err(DecodeError::ContradictoryAction(
                    "refused phase requires dispatched=false",
                ));
            }
            if !matches!(effect, Some(Effect::Refused)) {
                return Err(DecodeError::ContradictoryAction(
                    "refused phase requires effect=refused",
                ));
            }
        }
        Phase::Resolved => {
            if dispatched == Some(false) {
                return Err(DecodeError::ContradictoryAction(
                    "resolved phase cannot have dispatched=false",
                ));
            }
            match &effect {
                None => {
                    return Err(DecodeError::ContradictoryAction(
                        "resolved phase requires an effect",
                    ));
                }
                Some(Effect::Refused) => {
                    return Err(DecodeError::ContradictoryAction(
                        "resolved phase cannot have effect=refused",
                    ));
                }
                Some(Effect::Confirmed) if dispatched != Some(true) => {
                    return Err(DecodeError::ContradictoryAction(
                        "confirmed effect requires dispatched=true",
                    ));
                }
                Some(_) => {}
            }
        }
        Phase::Pending => {
            if effect.is_some() {
                return Err(DecodeError::ContradictoryAction(
                    "pending phase cannot carry an effect",
                ));
            }
        }
        Phase::Replayed => {
            if effect.is_some() {
                return Err(DecodeError::ContradictoryAction(
                    "replayed phase cannot carry an effect",
                ));
            }
            if operation_id.is_none() {
                return Err(DecodeError::ContradictoryAction(
                    "replayed phase requires operation_id",
                ));
            }
        }
    }

    if delivery.as_deref() == Some("delivered") && dispatched == Some(false) {
        return Err(DecodeError::ContradictoryAction(
            "delivery=delivered cannot pair with dispatched=false",
        ));
    }

    Ok(ActionResult {
        op,
        phase,
        dispatched,
        effect,
        session_ref,
        operation_id,
        action_id,
        take_id,
        snapshot_id,
        readback_snapshot_id,
        delivery,
        code,
    })
}

fn validate_optional_nonempty(
    value: Option<String>,
    field: &'static str,
) -> Result<Option<String>, DecodeError> {
    match value {
        Some(s) if s.trim().is_empty() => Err(DecodeError::EmptyField(field)),
        other => Ok(other),
    }
}

fn validate_legacy_consistency(data: &RawData, action: &ActionResult) -> Result<(), DecodeError> {
    check_legacy_dispatch("data.dispatched", &data.dispatched, action.dispatched)?;
    // A timed-out wait marks the legacy reply unverifiable without producing a receipt.
    let unconfirmed = action.phase() == Phase::Pending
        && action.code() == Some("result_unconfirmed")
        && matches!(&data.effect, LegacyString::String(value) if value == "unverifiable");
    if !unconfirmed {
        check_legacy_effect("data.effect", &data.effect, action.effect())?;
    }

    let mut canonical_op_id: Option<&str> = action.operation_id();
    check_legacy_operation_id(
        "data.operation_id",
        &data.operation_id,
        &mut canonical_op_id,
    )?;

    match &data.receipt {
        LegacyObject::Absent | LegacyObject::Null => {}
        LegacyObject::WrongShape => return Err(DecodeError::InvalidShape("data.receipt")),
        LegacyObject::Object(receipt) => {
            check_legacy_dispatch(
                "data.receipt.dispatched",
                &receipt.dispatched,
                action.dispatched,
            )?;
            check_legacy_effect("data.receipt.effect", &receipt.effect, action.effect())?;
            check_legacy_operation_id(
                "data.receipt.operation_id",
                &receipt.operation_id,
                &mut canonical_op_id,
            )?;
        }
    }

    match &data.pending {
        LegacyObject::Absent | LegacyObject::Null => {}
        LegacyObject::WrongShape => return Err(DecodeError::InvalidShape("data.pending")),
        LegacyObject::Object(pending) => {
            check_legacy_dispatch(
                "data.pending.dispatched",
                &pending.dispatched,
                action.dispatched,
            )?;
            check_legacy_operation_id(
                "data.pending.operation_id",
                &pending.operation_id,
                &mut canonical_op_id,
            )?;
        }
    }

    match &data.projection {
        LegacyObject::Absent | LegacyObject::Null => {}
        LegacyObject::WrongShape => return Err(DecodeError::InvalidShape("data.projection")),
        LegacyObject::Object(projection) => {
            check_legacy_dispatch(
                "data.projection.dispatched",
                &projection.dispatched,
                action.dispatched,
            )?;
            check_legacy_operation_id(
                "data.projection.operation_id",
                &projection.operation_id,
                &mut canonical_op_id,
            )?;
        }
    }

    Ok(())
}

fn check_legacy_dispatch(
    source: &'static str,
    legacy: &LegacyBool,
    action_dispatched: Option<bool>,
) -> Result<(), DecodeError> {
    let legacy_value = match legacy {
        LegacyBool::Absent => return Ok(()),
        LegacyBool::Null => None,
        LegacyBool::Bool(b) => Some(*b),
        LegacyBool::WrongShape(_) => return Err(DecodeError::InvalidShape(source)),
    };
    if legacy_value != action_dispatched {
        return Err(DecodeError::ContradictoryDispatch {
            source,
            legacy: legacy_value,
            action: action_dispatched,
        });
    }
    Ok(())
}

fn check_legacy_operation_id<'a>(
    source: &'static str,
    legacy: &'a LegacyString,
    canonical: &mut Option<&'a str>,
) -> Result<(), DecodeError> {
    let value = match legacy {
        LegacyString::Absent | LegacyString::Null => return Ok(()),
        LegacyString::WrongShape(_) => return Err(DecodeError::InvalidShape(source)),
        LegacyString::String(s) => {
            if s.trim().is_empty() {
                return Err(DecodeError::EmptyField(source));
            }
            s.as_str()
        }
    };
    match *canonical {
        Some(expected) if expected != value => Err(DecodeError::ConflictingOperationId { source }),
        Some(_) => Ok(()),
        None => {
            *canonical = Some(value);
            Ok(())
        }
    }
}

fn check_legacy_effect(
    source: &'static str,
    legacy: &LegacyString,
    action_effect: Option<&Effect>,
) -> Result<(), DecodeError> {
    let value = match legacy {
        LegacyString::Absent | LegacyString::Null => return Ok(()),
        LegacyString::WrongShape(_) => return Err(DecodeError::InvalidShape(source)),
        LegacyString::String(s) => {
            if s.trim().is_empty() {
                return Err(DecodeError::EmptyField(source));
            }
            s.as_str()
        }
    };
    match action_effect {
        Some(effect) if effect.as_str() == value => Ok(()),
        _ => Err(DecodeError::ConflictingEffect { source }),
    }
}

#[derive(Deserialize)]
struct RawEnvelope {
    schema_version: String,
    exit_code: i64,
    command_completed: bool,
    effect_verification: String,
    #[serde(default)]
    data: Option<JsonObjectOnly<RawData>>,
}

#[derive(Deserialize)]
struct RawData {
    #[serde(default)]
    action: Option<JsonObjectOnly<RawAction>>,
    #[serde(default)]
    dispatched: LegacyBool,
    #[serde(default)]
    effect: LegacyString,
    #[serde(default)]
    operation_id: LegacyString,
    #[serde(default)]
    receipt: LegacyObject<RawReceipt>,
    #[serde(default)]
    pending: LegacyObject<RawPending>,
    #[serde(default)]
    projection: LegacyObject<RawProjection>,
}

/// Requires a JSON object (`{ ... }`), rejecting positional JSON arrays (`[ ... ]`)
/// that serde's derived struct deserializers otherwise accept via `visit_seq`.
struct JsonObjectOnly<T>(T);

impl<'de, T: Deserialize<'de>> Deserialize<'de> for JsonObjectOnly<T> {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct ObjectOnlyVisitor<T>(PhantomData<T>);

        impl<'de, T: Deserialize<'de>> Visitor<'de> for ObjectOnlyVisitor<T> {
            type Value = JsonObjectOnly<T>;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a JSON object")
            }

            fn visit_map<A: MapAccess<'de>>(self, map: A) -> Result<Self::Value, A::Error> {
                T::deserialize(de::value::MapAccessDeserializer::new(map)).map(JsonObjectOnly)
            }
        }

        deserializer.deserialize_map(ObjectOnlyVisitor(PhantomData))
    }
}

#[derive(Deserialize)]
struct RawAction {
    schema: String,
    op: String,
    phase: String,
    #[serde(default)]
    dispatched: Option<bool>,
    #[serde(default)]
    effect: Option<String>,
    #[serde(default)]
    session_ref: Option<String>,
    #[serde(default)]
    operation_id: Option<String>,
    #[serde(default)]
    action_id: Option<String>,
    #[serde(default)]
    take_id: Option<String>,
    #[serde(default)]
    snapshot_id: Option<String>,
    #[serde(default)]
    readback_snapshot_id: Option<String>,
    #[serde(default)]
    delivery: Option<String>,
    #[serde(default)]
    code: Option<String>,
}

#[derive(Deserialize)]
struct RawReceipt {
    #[serde(default)]
    dispatched: LegacyBool,
    #[serde(default)]
    effect: LegacyString,
    #[serde(default)]
    operation_id: LegacyString,
}

#[derive(Deserialize)]
struct RawPending {
    #[serde(default)]
    dispatched: LegacyBool,
    #[serde(default)]
    operation_id: LegacyString,
}

#[derive(Deserialize)]
struct RawProjection {
    #[serde(default)]
    dispatched: LegacyBool,
    #[serde(default)]
    operation_id: LegacyString,
}

// Delay sibling shape errors until we know this is an action reply. Missing and
// explicit null differ: only the latter asserts that dispatch is unknown.
#[derive(Default, Deserialize)]
#[serde(untagged)]
enum LegacyBool {
    #[default]
    #[serde(skip)]
    Absent,
    Null,
    Bool(bool),
    WrongShape(de::IgnoredAny),
}

#[derive(Default, Deserialize)]
#[serde(untagged)]
enum LegacyString {
    #[default]
    #[serde(skip)]
    Absent,
    Null,
    String(String),
    WrongShape(de::IgnoredAny),
}

/// Captures a legacy object field directly from the deserializer stream so duplicate
/// known keys inside nested legacy objects are still rejected.
#[derive(Default)]
enum LegacyObject<T> {
    #[default]
    Absent,
    Null,
    Object(T),
    WrongShape,
}

impl<'de, T: Deserialize<'de>> Deserialize<'de> for LegacyObject<T> {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct LegacyObjectVisitor<T>(PhantomData<T>);

        impl<'de, T: Deserialize<'de>> Visitor<'de> for LegacyObjectVisitor<T> {
            type Value = LegacyObject<T>;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a JSON object or null")
            }

            fn visit_unit<E: de::Error>(self) -> Result<Self::Value, E> {
                Ok(LegacyObject::Null)
            }

            fn visit_none<E: de::Error>(self) -> Result<Self::Value, E> {
                Ok(LegacyObject::Null)
            }

            fn visit_map<A: MapAccess<'de>>(self, map: A) -> Result<Self::Value, A::Error> {
                T::deserialize(de::value::MapAccessDeserializer::new(map)).map(LegacyObject::Object)
            }

            fn visit_bool<E: de::Error>(self, _: bool) -> Result<Self::Value, E> {
                Ok(LegacyObject::WrongShape)
            }

            fn visit_i64<E: de::Error>(self, _: i64) -> Result<Self::Value, E> {
                Ok(LegacyObject::WrongShape)
            }

            fn visit_u64<E: de::Error>(self, _: u64) -> Result<Self::Value, E> {
                Ok(LegacyObject::WrongShape)
            }

            fn visit_f64<E: de::Error>(self, _: f64) -> Result<Self::Value, E> {
                Ok(LegacyObject::WrongShape)
            }

            fn visit_str<E: de::Error>(self, _: &str) -> Result<Self::Value, E> {
                Ok(LegacyObject::WrongShape)
            }

            fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<Self::Value, A::Error> {
                while seq.next_element::<de::IgnoredAny>()?.is_some() {}
                Ok(LegacyObject::WrongShape)
            }
        }

        deserializer.deserialize_any(LegacyObjectVisitor(PhantomData))
    }
}
