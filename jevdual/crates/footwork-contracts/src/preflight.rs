use std::collections::BTreeMap;
use std::fmt;

use serde::Deserialize;

use crate::envelope::{
    ContractError, JsonObjectOnly, StrictStringMap, decode_envelope, validate_nonempty,
    validate_optional_nonempty, validate_vec_nonempty,
};

/// Supported `footwork --json preflight` report schema identifier.
pub const PREFLIGHT_SCHEMA_V1: &str = "shot_preflight/1";

/// Availability state for a single preflight axis (`observe`, `interact`, `verify`, `film`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum AxisState {
    Available,
    Blocked,
    Unknown,
}

impl AxisState {
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Available => "available",
            Self::Blocked => "blocked",
            Self::Unknown => "unknown",
        }
    }

    fn parse(raw: &str, field: &'static str) -> Result<Self, ContractError> {
        match raw {
            "available" => Ok(Self::Available),
            "blocked" => Ok(Self::Blocked),
            "unknown" => Ok(Self::Unknown),
            _ => Err(ContractError::InvalidField {
                field,
                reason: "axis state must be available, blocked, or unknown",
            }),
        }
    }
}

impl fmt::Display for AxisState {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// First blocking or unknown issue reported by `shot_preflight/1`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PreflightBlocker {
    pub step: Option<u64>,
    pub axis: Option<String>,
    pub status: Option<AxisState>,
    pub code: String,
    pub remediation: String,
}

/// Per-step evaluation row in `shot_preflight/1`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PreflightStep {
    pub step: u64,
    pub action: String,
    pub permission: String,
    pub mutation_class: String,
    pub once_only_locked: bool,
    pub judgment_at_dispatch: bool,
    pub required: Vec<String>,
    pub observe: AxisState,
    pub interact: AxisState,
    pub verify: AxisState,
    pub film: AxisState,
    pub level: String,
    pub reasons: BTreeMap<String, String>,
}

/// Validated read-only `shot_preflight/1` report.
///
/// Preflight is strictly read-only: decoding rejects any report asserting
/// `dispatched == true`, `authorized == true`, or `recheck_at_dispatch == false`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PreflightReport {
    pub schema: String,
    pub route: Option<String>,
    pub dispatched: bool,
    pub authorized: bool,
    pub recheck_at_dispatch: Option<bool>,
    pub ready: bool,
    pub first_blocker: Option<PreflightBlocker>,
    pub steps: Vec<PreflightStep>,
}

/// Decode a `shot_preflight/1` report from a raw Footwork CLI JSON v1 envelope.
///
/// Valid blocked (`exit_code == 4`) and invalid-plan (`exit_code == 2`) reports
/// decode cleanly as `Ok(PreflightReport)` with `ready == false`.
pub fn decode_preflight(bytes: &[u8]) -> Result<PreflightReport, ContractError> {
    let envelope = decode_envelope::<RawPreflight>(bytes)?;
    let raw = envelope.data.ok_or(ContractError::MissingData("data"))?;

    if raw.schema != PREFLIGHT_SCHEMA_V1 {
        return Err(ContractError::UnsupportedSchema {
            expected: PREFLIGHT_SCHEMA_V1,
            actual: raw.schema,
        });
    }
    if raw.dispatched {
        return Err(ContractError::InvalidField {
            field: "data.dispatched",
            reason: "preflight must never report dispatched=true",
        });
    }
    if raw.authorized {
        return Err(ContractError::InvalidField {
            field: "data.authorized",
            reason: "preflight must never report authorized=true",
        });
    }
    if raw.recheck_at_dispatch == Some(false) {
        return Err(ContractError::InvalidField {
            field: "data.recheck_at_dispatch",
            reason: "preflight cannot waive dispatch recheck",
        });
    }
    if raw.ready != (envelope.exit_code == 0) {
        return Err(ContractError::InvalidField {
            field: "data.ready",
            reason: "preflight readiness disagrees with envelope exit_code",
        });
    }

    let route = validate_optional_nonempty(raw.route, "data.route")?;

    let first_blocker = match raw.first_blocker {
        None => None,
        Some(JsonObjectOnly(blocker)) => {
            if let Some(0) = blocker.step {
                return Err(ContractError::InvalidField {
                    field: "data.first_blocker.step",
                    reason: "step index must be >= 1",
                });
            }
            let axis = validate_optional_nonempty(blocker.axis, "data.first_blocker.axis")?;
            let status = match blocker.status {
                None => None,
                Some(raw_status) => {
                    let parsed = AxisState::parse(&raw_status, "data.first_blocker.status")?;
                    if parsed == AxisState::Available {
                        return Err(ContractError::InvalidField {
                            field: "data.first_blocker.status",
                            reason: "blocker status cannot be available",
                        });
                    }
                    Some(parsed)
                }
            };
            let code = validate_nonempty(blocker.code, "data.first_blocker.code")?;
            let remediation =
                validate_nonempty(blocker.remediation, "data.first_blocker.remediation")?;
            Some(PreflightBlocker {
                step: blocker.step,
                axis,
                status,
                code,
                remediation,
            })
        }
    };

    if raw.ready && first_blocker.is_some() {
        return Err(ContractError::InvalidField {
            field: "data.first_blocker",
            reason: "ready preflight cannot carry a first_blocker",
        });
    }
    if !raw.ready && first_blocker.is_none() {
        return Err(ContractError::InvalidField {
            field: "data.first_blocker",
            reason: "blocked preflight must carry a first_blocker",
        });
    }

    let mut steps = Vec::with_capacity(raw.steps.len());
    for JsonObjectOnly(step) in raw.steps {
        if step.step == 0 {
            return Err(ContractError::InvalidField {
                field: "data.steps[].step",
                reason: "step index must be >= 1",
            });
        }
        let action = validate_nonempty(step.action, "data.steps[].action")?;
        let permission = validate_nonempty(step.permission, "data.steps[].permission")?;
        let mutation_class = validate_nonempty(step.mutation_class, "data.steps[].mutation_class")?;
        let required = validate_vec_nonempty(step.required, "data.steps[].required[]")?;
        let observe = AxisState::parse(&step.observe, "data.steps[].observe")?;
        let interact = AxisState::parse(&step.interact, "data.steps[].interact")?;
        let verify = AxisState::parse(&step.verify, "data.steps[].verify")?;
        let film = AxisState::parse(&step.film, "data.steps[].film")?;
        let level = validate_nonempty(step.level, "data.steps[].level")?;
        let StrictStringMap(reasons) = step.reasons;
        for (k, v) in &reasons {
            if k.trim().is_empty() || v.trim().is_empty() {
                return Err(ContractError::EmptyField("data.steps[].reasons"));
            }
        }
        steps.push(PreflightStep {
            step: step.step,
            action,
            permission,
            mutation_class,
            once_only_locked: step.once_only_locked,
            judgment_at_dispatch: step.judgment_at_dispatch,
            required,
            observe,
            interact,
            verify,
            film,
            level,
            reasons,
        });
    }

    if raw.ready {
        for step in &steps {
            for req_axis in &step.required {
                let axis_state = match req_axis.as_str() {
                    "observe" => Some(step.observe),
                    "interact" => Some(step.interact),
                    "verify" => Some(step.verify),
                    "film" => Some(step.film),
                    _ => None,
                };
                if axis_state != Some(AxisState::Available) {
                    return Err(ContractError::InvalidField {
                        field: "data.ready",
                        reason: "ready preflight cannot contain an unresolved required axis",
                    });
                }
            }
        }
    }

    Ok(PreflightReport {
        schema: raw.schema,
        route,
        dispatched: raw.dispatched,
        authorized: raw.authorized,
        recheck_at_dispatch: raw.recheck_at_dispatch,
        ready: raw.ready,
        first_blocker,
        steps,
    })
}

#[derive(Deserialize)]
struct RawPreflight {
    schema: String,
    #[serde(default)]
    route: Option<String>,
    dispatched: bool,
    authorized: bool,
    #[serde(default)]
    recheck_at_dispatch: Option<bool>,
    ready: bool,
    #[serde(default)]
    first_blocker: Option<JsonObjectOnly<RawPreflightBlocker>>,
    steps: Vec<JsonObjectOnly<RawPreflightStep>>,
}

#[derive(Deserialize)]
struct RawPreflightBlocker {
    #[serde(default)]
    step: Option<u64>,
    #[serde(default)]
    axis: Option<String>,
    #[serde(default)]
    status: Option<String>,
    code: String,
    remediation: String,
}

#[derive(Deserialize)]
struct RawPreflightStep {
    step: u64,
    action: String,
    permission: String,
    mutation_class: String,
    once_only_locked: bool,
    judgment_at_dispatch: bool,
    required: Vec<String>,
    observe: String,
    interact: String,
    verify: String,
    film: String,
    level: String,
    reasons: StrictStringMap,
}
