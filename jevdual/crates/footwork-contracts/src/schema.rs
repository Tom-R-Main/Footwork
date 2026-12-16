use serde::Deserialize;

use crate::action::{ACTION_SCHEMA_V1, ActionOp};
use crate::envelope::{
    ContractError, JsonObjectOnly, decode_envelope, validate_nonempty, validate_vec_nonempty,
};

/// Supported cooperative stop wire schema identifier.
pub const STOP_SCHEMA_V1: &str = "footwork.stop/1";

/// Required prefix tokens for opt-in `footwork.action/1` projections.
const ACTION_RESULT_PREFIX: [&str; 2] = ["--json", "--action-result"];

/// Advertised `data.action_result` capability block from `schema` / `schema do`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ActionResultCapability {
    pub schema: String,
    pub prefix: Vec<String>,
    pub commands: Vec<String>,
}

/// Advertised `data.stop` capability block from `schema` / `schema do`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StopCapability {
    pub schema: String,
    pub command: String,
    pub cooperative_pre_dispatch: bool,
    pub cancellable_gestures: Vec<String>,
}

/// Capability discovery result decoded from `footwork --json schema` or `schema do`.
///
/// Older CLIs omit `action_result`, `stop`, or both; absent blocks decode cleanly as
/// `None` so callers refuse unsupported operations before spawning commands.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Capabilities {
    pub action_result: Option<ActionResultCapability>,
    pub stop: Option<StopCapability>,
}

impl Capabilities {
    /// Returns `true` when the CLI advertises `footwork.action/1` with the expected
    /// `["--json", "--action-result"]` prefix for `do <op>`.
    #[must_use]
    pub fn supports_action_result_op(&self, op: ActionOp) -> bool {
        self.supports_action_result_command(op.do_command_name())
    }

    /// Returns all [`ActionOp`] variants currently advertised for `footwork.action/1`.
    #[must_use]
    pub fn supported_action_result_ops(&self) -> Vec<ActionOp> {
        ActionOp::ALL
            .into_iter()
            .filter(|&op| self.supports_action_result_op(op))
            .collect()
    }

    /// Returns `true` when the CLI advertises `footwork.action/1` with the expected
    /// `["--json", "--action-result"]` prefix for `"do click"`.
    #[must_use]
    pub fn supports_action_result_click(&self) -> bool {
        self.supports_action_result_op(ActionOp::Click)
    }

    /// Returns `true` when the CLI advertises `footwork.action/1` with the expected
    /// `["--json", "--action-result"]` prefix for `"status"`.
    #[must_use]
    pub fn supports_action_result_status(&self) -> bool {
        self.supports_action_result_command("status")
    }

    /// Returns `true` when the CLI advertises `footwork.stop/1` with command `"stop"`
    /// and pre-dispatch cooperative stop enabled.
    #[must_use]
    pub fn supports_cooperative_stop(&self) -> bool {
        self.stop.as_ref().is_some_and(|cap| {
            cap.schema == STOP_SCHEMA_V1 && cap.command == "stop" && cap.cooperative_pre_dispatch
        })
    }

    /// Returns `true` when cooperative stop is supported and advertises cancellation
    /// support for `gesture` (for example `"move"` or `"drag"`).
    #[must_use]
    pub fn supports_gesture_cancellation(&self, gesture: &str) -> bool {
        self.supports_cooperative_stop()
            && self
                .stop
                .as_ref()
                .is_some_and(|cap| cap.cancellable_gestures.iter().any(|g| g == gesture))
    }

    fn supports_action_result_command(&self, command: &str) -> bool {
        self.action_result.as_ref().is_some_and(|cap| {
            cap.schema == ACTION_SCHEMA_V1
                && cap.prefix.len() == ACTION_RESULT_PREFIX.len()
                && cap
                    .prefix
                    .iter()
                    .zip(ACTION_RESULT_PREFIX)
                    .all(|(actual, expected)| actual == expected)
                && cap.commands.iter().any(|cmd| cmd == command)
        })
    }
}

/// Decode CLI capabilities from a raw `footwork --json schema` or `schema do` envelope.
pub fn decode_capabilities(bytes: &[u8]) -> Result<Capabilities, ContractError> {
    let envelope = decode_envelope::<RawSchemaData>(bytes)?;
    if envelope.exit_code != 0 {
        return Err(ContractError::InvalidField {
            field: "exit_code",
            reason: "schema discovery envelope did not succeed",
        });
    }
    let raw = envelope.data.ok_or(ContractError::MissingData("data"))?;

    let action_result = match raw.action_result {
        None => None,
        Some(JsonObjectOnly(cap)) => {
            if let Some(ops) = cap.ops {
                validate_vec_nonempty(ops, "data.action_result.ops")?;
            }
            Some(ActionResultCapability {
                schema: validate_nonempty(cap.schema, "data.action_result.schema")?,
                prefix: validate_vec_nonempty(cap.prefix, "data.action_result.prefix")?,
                commands: validate_vec_nonempty(cap.commands, "data.action_result.commands")?,
            })
        }
    };

    let stop = match raw.stop {
        None => None,
        Some(JsonObjectOnly(cap)) => Some(StopCapability {
            schema: validate_nonempty(cap.schema, "data.stop.schema")?,
            command: validate_nonempty(cap.command, "data.stop.command")?,
            cooperative_pre_dispatch: cap.cooperative_pre_dispatch,
            cancellable_gestures: validate_vec_nonempty(
                cap.cancellable_gestures,
                "data.stop.cancellable_gestures",
            )?,
        }),
    };

    Ok(Capabilities {
        action_result,
        stop,
    })
}

#[derive(Deserialize)]
struct RawSchemaData {
    #[serde(default)]
    action_result: Option<JsonObjectOnly<RawActionResultCapability>>,
    #[serde(default)]
    stop: Option<JsonObjectOnly<RawStopCapability>>,
}

#[derive(Deserialize)]
struct RawActionResultCapability {
    schema: String,
    prefix: Vec<String>,
    commands: Vec<String>,
    #[serde(default)]
    ops: Option<Vec<String>>,
}

#[derive(Deserialize)]
struct RawStopCapability {
    schema: String,
    command: String,
    cooperative_pre_dispatch: bool,
    #[serde(default)]
    cancellable_gestures: Vec<String>,
}
