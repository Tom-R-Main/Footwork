use std::collections::BTreeMap;
use std::error::Error;
use std::fmt;
use std::marker::PhantomData;

use serde::Deserialize;
use serde::de::{self, DeserializeOwned, Deserializer, MapAccess, Visitor};

use crate::action::{DecodeError, ENVELOPE_SCHEMA_V1};

/// Required envelope `effect_verification` marker.
pub const EFFECT_VERIFICATION_NOT_ASSERTED: &str = "not_asserted";

/// Structured CLI error object embedded in a Footwork JSON v1 envelope on non-zero exit.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CliError {
    pub code: String,
    pub message: String,
    pub hint: Option<String>,
}

/// Validated Footwork CLI JSON v1 envelope with typed optional `data` payload.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Envelope<T> {
    pub schema_version: String,
    pub exit_code: i64,
    pub command_completed: bool,
    pub effect_verification: String,
    pub output: String,
    pub diagnostics: String,
    pub data: Option<T>,
    pub error: Option<CliError>,
}

/// Marker payload type for validating envelopes whose `data` is absent, null, or an empty object.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Deserialize)]
pub struct EmptyData {}

/// Errors produced when decoding or validating Footwork CLI JSON v1 contracts.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ContractError {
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
    /// Required `data` object was absent or null.
    MissingData(&'static str),
    /// Embedded `schema` field did not match the expected contract identifier.
    UnsupportedSchema {
        expected: &'static str,
        actual: String,
    },
    /// Embedded integer `version` field did not match the expected version.
    UnsupportedVersion { expected: u64, actual: i64 },
    /// A string field that must be non-empty was empty or whitespace-only.
    EmptyField(&'static str),
    /// A decoded field violated a contract invariant.
    InvalidField {
        field: &'static str,
        reason: &'static str,
    },
    /// Embedded `data.action` failed strict `footwork.action/1` validation.
    InvalidAction(DecodeError),
}

impl ContractError {
    /// Returns a stable, untrusted-input-free error category label.
    #[must_use]
    pub const fn kind(&self) -> &'static str {
        match self {
            Self::InvalidJson(_) => "invalid_json",
            Self::UnsupportedEnvelopeVersion(_) => "unsupported_envelope_version",
            Self::InconsistentEnvelope { .. } => "inconsistent_envelope",
            Self::UnsupportedEffectVerification(_) => "unsupported_effect_verification",
            Self::MissingData(_) => "missing_data",
            Self::UnsupportedSchema { .. } => "unsupported_schema",
            Self::UnsupportedVersion { .. } => "unsupported_version",
            Self::EmptyField(_) => "empty_field",
            Self::InvalidField { .. } => "invalid_field",
            Self::InvalidAction(err) => err.kind(),
        }
    }
}

impl From<DecodeError> for ContractError {
    fn from(err: DecodeError) -> Self {
        Self::InvalidAction(err)
    }
}

impl fmt::Display for ContractError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidJson(msg) => write!(f, "invalid JSON contract: {msg}"),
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
            Self::MissingData(field) => write!(f, "missing required field: {field}"),
            Self::UnsupportedSchema { expected, actual } => {
                write!(f, "unsupported schema {actual:?}, expected {expected:?}")
            }
            Self::UnsupportedVersion { expected, actual } => {
                write!(f, "unsupported version {actual}, expected {expected}")
            }
            Self::EmptyField(field) => write!(f, "field {field} must be a non-empty string"),
            Self::InvalidField { field, reason } => write!(f, "invalid field {field}: {reason}"),
            Self::InvalidAction(err) => write!(f, "invalid action projection: {err}"),
        }
    }
}

impl Error for ContractError {
    fn source(&self) -> Option<&(dyn Error + 'static)> {
        match self {
            Self::InvalidAction(err) => Some(err),
            _ => None,
        }
    }
}

/// Strictly decode a Footwork CLI JSON v1 envelope.
///
/// Enforces:
/// - top-level JSON object only (rejects arrays and scalars),
/// - duplicate known-key rejection across the envelope, `error`, and `data` objects,
/// - `schema_version == "1"`,
/// - `command_completed == (exit_code == 0)`,
/// - `effect_verification == "not_asserted"`,
/// - `data` is absent, `null`, or a JSON object matching `T`,
/// - `error` is absent on `exit_code == 0` and has a non-empty `code` when present.
pub fn decode_envelope<T: DeserializeOwned>(bytes: &[u8]) -> Result<Envelope<T>, ContractError> {
    let JsonObjectOnly(raw): JsonObjectOnly<RawEnvelope<T>> =
        serde_json::from_slice(bytes).map_err(|err| ContractError::InvalidJson(err.to_string()))?;

    if raw.schema_version != ENVELOPE_SCHEMA_V1 {
        return Err(ContractError::UnsupportedEnvelopeVersion(
            raw.schema_version,
        ));
    }
    if raw.command_completed != (raw.exit_code == 0) {
        return Err(ContractError::InconsistentEnvelope {
            exit_code: raw.exit_code,
            command_completed: raw.command_completed,
        });
    }
    if raw.effect_verification != EFFECT_VERIFICATION_NOT_ASSERTED {
        return Err(ContractError::UnsupportedEffectVerification(
            raw.effect_verification,
        ));
    }

    let error = match raw.error {
        None => None,
        Some(JsonObjectOnly(raw_err)) => {
            if raw.exit_code == 0 {
                return Err(ContractError::InvalidField {
                    field: "error",
                    reason: "successful envelope cannot carry an error object",
                });
            }
            let code = validate_nonempty(raw_err.code, "error.code")?;
            let hint = validate_optional_nonempty(raw_err.hint, "error.hint")?;
            Some(CliError {
                code,
                message: raw_err.message,
                hint,
            })
        }
    };

    Ok(Envelope {
        schema_version: raw.schema_version,
        exit_code: raw.exit_code,
        command_completed: raw.command_completed,
        effect_verification: raw.effect_verification,
        output: raw.output,
        diagnostics: raw.diagnostics,
        data: raw.data.map(|JsonObjectOnly(data)| data),
        error,
    })
}

pub(crate) fn validate_nonempty(
    value: String,
    field: &'static str,
) -> Result<String, ContractError> {
    if value.trim().is_empty() {
        return Err(ContractError::EmptyField(field));
    }
    Ok(value)
}

pub(crate) fn validate_optional_nonempty(
    value: Option<String>,
    field: &'static str,
) -> Result<Option<String>, ContractError> {
    match value {
        Some(s) if s.trim().is_empty() => Err(ContractError::EmptyField(field)),
        other => Ok(other),
    }
}

pub(crate) fn validate_vec_nonempty(
    values: Vec<String>,
    field: &'static str,
) -> Result<Vec<String>, ContractError> {
    for value in &values {
        if value.trim().is_empty() {
            return Err(ContractError::EmptyField(field));
        }
    }
    Ok(values)
}

/// Requires a JSON object (`{ ... }`), rejecting positional JSON arrays (`[ ... ]`)
/// that serde's derived struct deserializers otherwise accept via `visit_seq`.
pub(crate) struct JsonObjectOnly<T>(pub(crate) T);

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

/// Deserializes a JSON string-to-string object while rejecting duplicate keys.
pub(crate) struct StrictStringMap(pub(crate) BTreeMap<String, String>);

impl<'de> Deserialize<'de> for StrictStringMap {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct StrictMapVisitor;

        impl<'de> Visitor<'de> for StrictMapVisitor {
            type Value = StrictStringMap;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a JSON object mapping strings to strings without duplicate keys")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut access: A) -> Result<Self::Value, A::Error> {
                let mut map = BTreeMap::new();
                while let Some((k, v)) = access.next_entry::<String, String>()? {
                    if map.insert(k, v).is_some() {
                        return Err(de::Error::custom("duplicate key in string map"));
                    }
                }
                Ok(StrictStringMap(map))
            }
        }

        deserializer.deserialize_map(StrictMapVisitor)
    }
}

fn default_none<T>() -> Option<T> {
    None
}

#[derive(Deserialize)]
#[serde(bound(deserialize = "T: Deserialize<'de>"))]
struct RawEnvelope<T> {
    schema_version: String,
    exit_code: i64,
    command_completed: bool,
    effect_verification: String,
    #[serde(default)]
    output: String,
    #[serde(default)]
    diagnostics: String,
    #[serde(default = "default_none")]
    data: Option<JsonObjectOnly<T>>,
    #[serde(default)]
    error: Option<JsonObjectOnly<RawCliError>>,
}

#[derive(Deserialize)]
struct RawCliError {
    code: String,
    message: String,
    #[serde(default)]
    hint: Option<String>,
}
