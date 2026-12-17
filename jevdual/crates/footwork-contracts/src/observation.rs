use serde::Deserialize;

use crate::envelope::{
    ContractError, JsonObjectOnly, decode_envelope, validate_nonempty, validate_optional_nonempty,
    validate_vec_nonempty,
};

/// Supported `footwork --json look` observation schema identifier.
pub const OBSERVATION_SCHEMA: &str = "footwork.observation";

/// Supported `footwork.observation` version.
pub const OBSERVATION_VERSION_V1: u64 = 1;

/// One observed UI element projected in `footwork.observation` v1.
#[derive(Debug, Clone, PartialEq)]
pub struct ObservedElement {
    pub id: i64,
    pub role: String,
    pub label: String,
    pub operations: Vec<String>,
    pub value: Option<String>,
    pub value_truncated: bool,
    pub numeric: Option<f64>,
    pub href: Option<String>,
    pub native_row: Option<String>,
    pub native_window: Option<String>,
    pub native_infobar: Option<String>,
    pub dom_id: Option<String>,
    pub document: Option<String>,
    pub opaque: bool,
    pub checked: Option<bool>,
    pub pressed: Option<bool>,
    pub expanded: Option<bool>,
    pub selected: bool,
    pub section: Option<String>,
}

/// Page text excerpt projected in `footwork.observation` v1.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PageText {
    pub chars: u64,
    pub shown: String,
    pub truncated: bool,
}

/// Optional previous-action receipt summary attached to an observation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ObservationReceipt {
    pub effect: Option<String>,
    pub evidence: Option<String>,
    pub text: Option<String>,
    pub dispatched: Option<bool>,
}

/// Optional `--until` wait summary attached to an observation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ObservationUntil {
    pub label: String,
    pub matches: u64,
    pub timed_out: bool,
    pub claim: String,
}

/// Validated `footwork.observation` v1 payload decoded from a CLI JSON v1 envelope.
#[derive(Debug, Clone, PartialEq)]
pub struct Observation {
    pub schema: String,
    pub version: u64,
    pub snapshot_id: String,
    pub app: String,
    pub title: String,
    pub incomplete: bool,
    pub elements: Vec<ObservedElement>,
    pub page_text: PageText,
    pub secrets_withheld: bool,
    pub secrets_withheld_reason: Option<String>,
    pub receipt: Option<ObservationReceipt>,
    pub until: Option<ObservationUntil>,
    pub menu_bar: Option<Vec<String>>,
}

impl Observation {
    /// Returns the `snapshot_id` if non-empty.
    #[must_use]
    pub fn snapshot_id(&self) -> Option<&str> {
        if self.snapshot_id.trim().is_empty() {
            None
        } else {
            Some(self.snapshot_id.as_str())
        }
    }

    /// Look up an observed element by its numeric ID.
    #[must_use]
    pub fn element(&self, id: i64) -> Option<&ObservedElement> {
        self.elements.iter().find(|el| el.id == id)
    }
}

/// Decode a `footwork.observation` v1 payload from a raw Footwork CLI JSON v1 envelope.
pub fn decode_observation(bytes: &[u8]) -> Result<Observation, ContractError> {
    let envelope = decode_envelope::<RawObservation>(bytes)?;
    let raw = envelope.data.ok_or(ContractError::MissingData("data"))?;

    if raw.schema != OBSERVATION_SCHEMA {
        return Err(ContractError::UnsupportedSchema {
            expected: OBSERVATION_SCHEMA,
            actual: raw.schema,
        });
    }
    if raw.version != i64::try_from(OBSERVATION_VERSION_V1).expect("version 1 fits in i64") {
        return Err(ContractError::UnsupportedVersion {
            expected: OBSERVATION_VERSION_V1,
            actual: raw.version,
        });
    }

    let app = validate_nonempty(raw.app, "data.app")?;
    let mut elements = Vec::with_capacity(raw.elements.len());
    for JsonObjectOnly(el) in raw.elements {
        let role = validate_nonempty(el.role, "data.elements[].role")?;
        let operations = validate_vec_nonempty(el.operations, "data.elements[].operations[]")?;
        if let Some(num) = el.numeric
            && !num.is_finite()
        {
            return Err(ContractError::InvalidField {
                field: "data.elements[].numeric",
                reason: "numeric value must be finite",
            });
        }
        elements.push(ObservedElement {
            id: el.id,
            role,
            label: el.label,
            operations,
            value: el.value,
            value_truncated: el.value_truncated,
            numeric: el.numeric,
            href: el.href,
            native_row: el.native_row,
            native_window: el.native_window,
            native_infobar: el.native_infobar,
            dom_id: el.dom_id,
            document: el.document,
            opaque: el.opaque,
            checked: el.checked,
            pressed: el.pressed,
            expanded: el.expanded,
            selected: el.selected,
            section: el.section,
        });
    }

    let JsonObjectOnly(page_text) = raw.page_text;
    let page_text = PageText {
        chars: page_text.chars,
        shown: page_text.shown,
        truncated: page_text.truncated,
    };

    let receipt = match raw.receipt {
        None => None,
        Some(JsonObjectOnly(rec)) => Some(ObservationReceipt {
            effect: validate_optional_nonempty(rec.effect, "data.receipt.effect")?,
            evidence: rec.evidence,
            text: rec.text,
            dispatched: rec.dispatched,
        }),
    };

    let until = match raw.until {
        None => None,
        Some(JsonObjectOnly(wait)) => Some(ObservationUntil {
            label: validate_nonempty(wait.label, "data.until.label")?,
            matches: wait.matches,
            timed_out: wait.timed_out,
            claim: validate_nonempty(wait.claim, "data.until.claim")?,
        }),
    };

    let secrets_withheld_reason =
        validate_optional_nonempty(raw.secrets_withheld_reason, "data.secrets_withheld_reason")?;

    Ok(Observation {
        schema: raw.schema,
        version: OBSERVATION_VERSION_V1,
        snapshot_id: raw.snapshot_id,
        app,
        title: raw.title,
        incomplete: raw.incomplete,
        elements,
        page_text,
        secrets_withheld: raw.secrets_withheld,
        secrets_withheld_reason,
        receipt,
        until,
        menu_bar: raw.menu_bar,
    })
}

#[derive(Deserialize)]
struct RawObservation {
    schema: String,
    version: i64,
    snapshot_id: String,
    app: String,
    title: String,
    incomplete: bool,
    elements: Vec<JsonObjectOnly<RawElement>>,
    page_text: JsonObjectOnly<RawPageText>,
    #[serde(default)]
    secrets_withheld: bool,
    #[serde(default)]
    secrets_withheld_reason: Option<String>,
    #[serde(default)]
    receipt: Option<JsonObjectOnly<RawObservationReceipt>>,
    #[serde(default)]
    until: Option<JsonObjectOnly<RawObservationUntil>>,
    #[serde(default)]
    menu_bar: Option<Vec<String>>,
}

#[derive(Deserialize)]
struct RawElement {
    id: i64,
    role: String,
    label: String,
    #[serde(default)]
    operations: Vec<String>,
    #[serde(default)]
    value: Option<String>,
    #[serde(default)]
    value_truncated: bool,
    #[serde(default)]
    numeric: Option<f64>,
    #[serde(default)]
    href: Option<String>,
    #[serde(default)]
    native_row: Option<String>,
    #[serde(default)]
    native_window: Option<String>,
    #[serde(default)]
    native_infobar: Option<String>,
    #[serde(default)]
    dom_id: Option<String>,
    #[serde(default)]
    document: Option<String>,
    #[serde(default)]
    opaque: bool,
    #[serde(default)]
    checked: Option<bool>,
    #[serde(default)]
    pressed: Option<bool>,
    #[serde(default)]
    expanded: Option<bool>,
    #[serde(default)]
    selected: bool,
    #[serde(default)]
    section: Option<String>,
}

#[derive(Deserialize)]
struct RawPageText {
    chars: u64,
    shown: String,
    truncated: bool,
}

#[derive(Deserialize)]
struct RawObservationReceipt {
    #[serde(default)]
    effect: Option<String>,
    #[serde(default)]
    evidence: Option<String>,
    #[serde(default)]
    text: Option<String>,
    #[serde(default)]
    dispatched: Option<bool>,
}

#[derive(Deserialize)]
struct RawObservationUntil {
    label: String,
    matches: u64,
    timed_out: bool,
    claim: String,
}
