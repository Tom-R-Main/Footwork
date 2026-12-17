//! Optional W7 typed presentation annotations, zero-input overlay rendering,
//! and host-managed shortcut lifecycle contracts (`footwork.annotation/1`).
//!
//! This module is strictly presentation-only: it exposes no desktop input,
//! pointer/keyboard dispatch, or action-execution capability.

use std::collections::{BTreeMap, BTreeSet};
use std::error::Error;
use std::fmt;
use std::str::FromStr;

use serde::de::{self, Deserializer, MapAccess, Visitor};
use serde::{Deserialize, Serialize, Serializer};

/// Supported presentation annotation contract schema identifier.
pub const ANNOTATION_SCHEMA_V1: &str = "footwork.annotation/1";

/// Maximum absolute finite coordinate or dimension magnitude accepted in annotations.
pub const MAX_ANNOTATION_COORDINATE: f64 = 1.0e7;

/// Maximum number of points permitted in a single ink stroke.
pub const MAX_INK_POINTS: usize = 10_000;

/// Maximum UTF-8 byte length permitted for scoped identifiers and font names.
const MAX_IDENTIFIER_BYTES: usize = 128;

/// Maximum UTF-8 byte length permitted for a label's display text.
const MAX_LABEL_TEXT_BYTES: usize = 4_096;

/// Errors produced when validating, decoding, staging, or rendering W7 annotations
/// and host-managed shortcuts.
#[derive(Debug, Clone, PartialEq)]
pub enum AnnotationError {
    /// Malformed JSON, wrong value type, or duplicate JSON key.
    InvalidJson(String),
    /// Wire `schema` did not match [`ANNOTATION_SCHEMA_V1`].
    UnsupportedSchema {
        expected: &'static str,
        actual: String,
    },
    /// Wire `op` is not a supported presentation annotation operation.
    UnsupportedOperation(String),
    /// Wire JSON included an unrecognized field.
    UnexpectedField {
        container: &'static str,
        field: String,
    },
    /// Required operation-specific attribute was absent or null.
    MissingAttribute {
        op: &'static str,
        attribute: &'static str,
    },
    /// Identifier or text value was empty, whitespace-padded, overlong, or contained controls.
    InvalidIdentifier {
        field: &'static str,
        reason: &'static str,
    },
    /// Color specification was not valid `#RRGGBB` / `#RRGGBBAA` or had invalid alpha.
    InvalidColor(String),
    /// Text style variant or emphasis value was unrecognized or invalid.
    InvalidTextStyle(String),
    /// Geometry coordinate, radius, dimension, angle, or width was NaN or infinite.
    NonFiniteGeometry { field: &'static str },
    /// Geometry dimension, radius, arc sweep, or stroke width was zero or negative.
    NonPositiveGeometry { field: &'static str, value: f64 },
    /// Geometry coordinate or extent exceeded [`MAX_ANNOTATION_COORDINATE`].
    OutOfRangeGeometry { field: &'static str, value: f64 },
    /// Ink stroke contained zero points or exceeded [`MAX_INK_POINTS`].
    InvalidInkStroke { reason: &'static str },
    /// Attempted to commit or finalize an ink stroke before [`InkPhase::End`].
    IncompleteInkStroke { phase: InkPhase },
    /// Attempted an invalid streaming ink phase transition.
    InvalidInkPhaseTransition { from: InkPhase, to: InkPhase },
    /// Item ID already exists in the same canvas scope.
    DuplicateItemId { canvas_id: String, item_id: String },
    /// Item ID was not found in the target canvas scope.
    UnknownItemId { canvas_id: String, item_id: String },
    /// Two canvases passed to a multi-canvas render claimed the same `canvas_id`.
    DuplicateCanvasId(String),
    /// Operation scope did not match the target [`AnnotationCanvas`] scope.
    ScopeMismatch {
        expected: CanvasScope,
        actual: CanvasScope,
    },
    /// Shortcut registration attempted while the optional shortcut helper is unavailable.
    ShortcutHelperUnavailable,
    /// Shortcut ID is already registered in [`HostShortcutRegistry`].
    DuplicateShortcutId(String),
    /// Shortcut key chord is already bound by another active shortcut.
    DuplicateShortcutChord(String),
    /// Shortcut ID was not active in [`HostShortcutRegistry`].
    UnknownShortcutId(String),
}

impl AnnotationError {
    /// Returns a stable, untrusted-input-free error category label.
    #[must_use]
    pub const fn kind(&self) -> &'static str {
        match self {
            Self::InvalidJson(_) => "invalid_json",
            Self::UnsupportedSchema { .. } => "unsupported_schema",
            Self::UnsupportedOperation(_) => "unsupported_operation",
            Self::UnexpectedField { .. } => "unexpected_field",
            Self::MissingAttribute { .. } => "missing_attribute",
            Self::InvalidIdentifier { .. } => "invalid_identifier",
            Self::InvalidColor(_) => "invalid_color",
            Self::InvalidTextStyle(_) => "invalid_text_style",
            Self::NonFiniteGeometry { .. } => "non_finite_geometry",
            Self::NonPositiveGeometry { .. } => "non_positive_geometry",
            Self::OutOfRangeGeometry { .. } => "out_of_range_geometry",
            Self::InvalidInkStroke { .. } => "invalid_ink_stroke",
            Self::IncompleteInkStroke { .. } => "incomplete_ink_stroke",
            Self::InvalidInkPhaseTransition { .. } => "invalid_ink_phase_transition",
            Self::DuplicateItemId { .. } => "duplicate_item_id",
            Self::UnknownItemId { .. } => "unknown_item_id",
            Self::DuplicateCanvasId(_) => "duplicate_canvas_id",
            Self::ScopeMismatch { .. } => "scope_mismatch",
            Self::ShortcutHelperUnavailable => "shortcut_helper_unavailable",
            Self::DuplicateShortcutId(_) => "duplicate_shortcut_id",
            Self::DuplicateShortcutChord(_) => "duplicate_shortcut_chord",
            Self::UnknownShortcutId(_) => "unknown_shortcut_id",
        }
    }
}

impl fmt::Display for AnnotationError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidJson(msg) => write!(f, "invalid annotation JSON: {msg}"),
            Self::UnsupportedSchema { expected, actual } => {
                write!(
                    f,
                    "unsupported annotation schema {actual:?}, expected {expected:?}"
                )
            }
            Self::UnsupportedOperation(op) => {
                write!(f, "unsupported annotation operation: {op:?}")
            }
            Self::UnexpectedField { container, field } => {
                write!(f, "unexpected field {field:?} in {container}")
            }
            Self::MissingAttribute { op, attribute } => {
                write!(
                    f,
                    "missing required attribute {attribute:?} for operation {op:?}"
                )
            }
            Self::InvalidIdentifier { field, reason } => {
                write!(f, "invalid {field}: {reason}")
            }
            Self::InvalidColor(raw) => {
                write!(
                    f,
                    "invalid color {raw:?}: expected #RRGGBB or #RRGGBBAA with finite alpha in 0.0..=1.0"
                )
            }
            Self::InvalidTextStyle(raw) => write!(f, "invalid text style: {raw:?}"),
            Self::NonFiniteGeometry { field } => {
                write!(f, "non-finite geometry value in field {field:?}")
            }
            Self::NonPositiveGeometry { field, value } => {
                write!(
                    f,
                    "geometry field {field:?} must be strictly positive, got {value}"
                )
            }
            Self::OutOfRangeGeometry { field, value } => {
                write!(
                    f,
                    "geometry field {field:?} exceeds coordinate bound +/-{MAX_ANNOTATION_COORDINATE}: {value}"
                )
            }
            Self::InvalidInkStroke { reason } => write!(f, "invalid ink stroke: {reason}"),
            Self::IncompleteInkStroke { phase } => {
                write!(
                    f,
                    "cannot commit partial ink stroke in phase {phase:?}; InkPhase::End is required"
                )
            }
            Self::InvalidInkPhaseTransition { from, to } => {
                write!(f, "invalid ink phase transition from {from:?} to {to:?}")
            }
            Self::DuplicateItemId { canvas_id, item_id } => {
                write!(f, "duplicate item_id {item_id:?} in canvas {canvas_id:?}")
            }
            Self::UnknownItemId { canvas_id, item_id } => {
                write!(f, "unknown item_id {item_id:?} in canvas {canvas_id:?}")
            }
            Self::DuplicateCanvasId(canvas_id) => {
                write!(f, "duplicate canvas_id {canvas_id:?} in overlay render")
            }
            Self::ScopeMismatch { expected, actual } => {
                write!(
                    f,
                    "canvas scope mismatch: expected ({:?}, display {}), got ({:?}, display {})",
                    expected.canvas_id, expected.display_id, actual.canvas_id, actual.display_id
                )
            }
            Self::ShortcutHelperUnavailable => {
                write!(f, "host shortcut helper is unavailable")
            }
            Self::DuplicateShortcutId(id) => write!(f, "duplicate shortcut_id: {id:?}"),
            Self::DuplicateShortcutChord(chord) => {
                write!(f, "shortcut chord already registered: {chord:?}")
            }
            Self::UnknownShortcutId(id) => write!(f, "unknown active shortcut_id: {id:?}"),
        }
    }
}

impl Error for AnnotationError {}

fn validate_identifier(raw: &str, field: &'static str) -> Result<(), AnnotationError> {
    if raw.is_empty() {
        return Err(AnnotationError::InvalidIdentifier {
            field,
            reason: "must not be empty",
        });
    }
    if raw.trim().is_empty() {
        return Err(AnnotationError::InvalidIdentifier {
            field,
            reason: "must not be whitespace-only",
        });
    }
    if raw.trim() != raw {
        return Err(AnnotationError::InvalidIdentifier {
            field,
            reason: "must not have leading or trailing whitespace",
        });
    }
    if raw.len() > MAX_IDENTIFIER_BYTES {
        return Err(AnnotationError::InvalidIdentifier {
            field,
            reason: "exceeds maximum length of 128 bytes",
        });
    }
    if raw.chars().any(char::is_control) {
        return Err(AnnotationError::InvalidIdentifier {
            field,
            reason: "must not contain control characters",
        });
    }
    Ok(())
}

fn validate_label_text(raw: &str) -> Result<(), AnnotationError> {
    if raw.trim().is_empty() {
        return Err(AnnotationError::InvalidIdentifier {
            field: "text",
            reason: "label text must not be empty or whitespace-only",
        });
    }
    if raw.len() > MAX_LABEL_TEXT_BYTES {
        return Err(AnnotationError::InvalidIdentifier {
            field: "text",
            reason: "label text exceeds maximum length of 4096 bytes",
        });
    }
    if raw.chars().any(|c| c.is_control() && c != '\n') {
        return Err(AnnotationError::InvalidIdentifier {
            field: "text",
            reason: "label text must not contain control characters",
        });
    }
    Ok(())
}

fn normalize_zero(v: f64) -> f64 {
    if v == 0.0 { 0.0 } else { v }
}

fn validate_coordinate(value: f64, field: &'static str) -> Result<f64, AnnotationError> {
    if !value.is_finite() {
        return Err(AnnotationError::NonFiniteGeometry { field });
    }
    if value.abs() > MAX_ANNOTATION_COORDINATE {
        return Err(AnnotationError::OutOfRangeGeometry { field, value });
    }
    Ok(normalize_zero(value))
}

fn validate_positive(value: f64, field: &'static str) -> Result<f64, AnnotationError> {
    if !value.is_finite() {
        return Err(AnnotationError::NonFiniteGeometry { field });
    }
    if value <= 0.0 {
        return Err(AnnotationError::NonPositiveGeometry { field, value });
    }
    if value > MAX_ANNOTATION_COORDINATE {
        return Err(AnnotationError::OutOfRangeGeometry { field, value });
    }
    Ok(value)
}

/// Identifies an isolated presentation overlay canvas bound to a target display.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize)]
pub struct CanvasScope {
    pub canvas_id: String,
    pub display_id: u32,
}

impl CanvasScope {
    /// Creates and validates a canvas scope.
    pub fn new(canvas_id: impl Into<String>, display_id: u32) -> Result<Self, AnnotationError> {
        let canvas_id = canvas_id.into();
        validate_identifier(&canvas_id, "canvas_id")?;
        Ok(Self {
            canvas_id,
            display_id,
        })
    }

    /// Validates that this scope has a non-empty, unambiguous canvas identifier.
    pub fn validate(&self) -> Result<(), AnnotationError> {
        validate_identifier(&self.canvas_id, "canvas_id")
    }

    #[must_use]
    pub fn canvas_id(&self) -> &str {
        &self.canvas_id
    }

    #[must_use]
    pub const fn display_id(&self) -> u32 {
        self.display_id
    }

    /// Constructs a canvas-scoped item identity for a local `item_id`.
    pub fn scoped_item_id(
        &self,
        item_id: impl Into<String>,
    ) -> Result<ScopedItemId, AnnotationError> {
        self.validate()?;
        ScopedItemId::new(self.canvas_id.clone(), item_id)
    }
}

/// Canvas-scoped annotation identity `(canvas_id, item_id)`.
///
/// Two distinct canvases may share the same local `item_id` without colliding
/// because equality and ordering include `canvas_id`.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize)]
pub struct ScopedItemId {
    canvas_id: String,
    item_id: String,
}

impl ScopedItemId {
    /// Creates and validates a scoped item identity.
    pub fn new(
        canvas_id: impl Into<String>,
        item_id: impl Into<String>,
    ) -> Result<Self, AnnotationError> {
        let canvas_id = canvas_id.into();
        let item_id = item_id.into();
        validate_identifier(&canvas_id, "canvas_id")?;
        validate_identifier(&item_id, "item_id")?;
        Ok(Self { canvas_id, item_id })
    }

    #[must_use]
    pub fn canvas_id(&self) -> &str {
        &self.canvas_id
    }

    #[must_use]
    pub fn item_id(&self) -> &str {
        &self.item_id
    }
}

/// Finite 2D coordinate bounded to `[-MAX_ANNOTATION_COORDINATE, MAX_ANNOTATION_COORDINATE]`.
#[derive(Debug, Clone, Copy, PartialEq, Serialize)]
pub struct Point2D {
    x: f64,
    y: f64,
}

impl Point2D {
    /// Creates a validated finite point.
    pub fn new(x: f64, y: f64) -> Result<Self, AnnotationError> {
        Ok(Self {
            x: validate_coordinate(x, "x")?,
            y: validate_coordinate(y, "y")?,
        })
    }

    #[must_use]
    pub const fn x(self) -> f64 {
        self.x
    }

    #[must_use]
    pub const fn y(self) -> f64 {
        self.y
    }
}

/// Finite 2D rectangle with strictly positive width and height.
#[derive(Debug, Clone, Copy, PartialEq, Serialize)]
pub struct Rect2D {
    x: f64,
    y: f64,
    width: f64,
    height: f64,
}

impl Rect2D {
    /// Creates a validated finite rectangle with strictly positive dimensions.
    pub fn new(x: f64, y: f64, width: f64, height: f64) -> Result<Self, AnnotationError> {
        Ok(Self {
            x: validate_coordinate(x, "x")?,
            y: validate_coordinate(y, "y")?,
            width: validate_positive(width, "width")?,
            height: validate_positive(height, "height")?,
        })
    }

    #[must_use]
    pub const fn x(self) -> f64 {
        self.x
    }

    #[must_use]
    pub const fn y(self) -> f64 {
        self.y
    }

    #[must_use]
    pub const fn width(self) -> f64 {
        self.width
    }

    #[must_use]
    pub const fn height(self) -> f64 {
        self.height
    }
}

/// Finite circular arc geometry with strictly positive radius and non-zero angular sweep.
#[derive(Debug, Clone, Copy, PartialEq, Serialize)]
pub struct ArcGeometry {
    center: Point2D,
    radius: f64,
    start_angle_rad: f64,
    end_angle_rad: f64,
}

impl ArcGeometry {
    /// Creates a validated finite arc geometry.
    pub fn new(
        center: Point2D,
        radius: f64,
        start_angle_rad: f64,
        end_angle_rad: f64,
    ) -> Result<Self, AnnotationError> {
        let radius = validate_positive(radius, "radius")?;
        let start_angle_rad = validate_coordinate(start_angle_rad, "start_angle_rad")?;
        let end_angle_rad = validate_coordinate(end_angle_rad, "end_angle_rad")?;
        let sweep = end_angle_rad - start_angle_rad;
        if !sweep.is_finite() {
            return Err(AnnotationError::NonFiniteGeometry {
                field: "arc_sweep_rad",
            });
        }
        if sweep == 0.0 {
            return Err(AnnotationError::NonPositiveGeometry {
                field: "arc_sweep_rad",
                value: 0.0,
            });
        }
        Ok(Self {
            center,
            radius,
            start_angle_rad,
            end_angle_rad,
        })
    }

    #[must_use]
    pub const fn center(self) -> Point2D {
        self.center
    }

    #[must_use]
    pub const fn radius(self) -> f64 {
        self.radius
    }

    #[must_use]
    pub const fn start_angle_rad(self) -> f64 {
        self.start_angle_rad
    }

    #[must_use]
    pub const fn end_angle_rad(self) -> f64 {
        self.end_angle_rad
    }

    #[must_use]
    pub fn sweep_rad(self) -> f64 {
        self.end_angle_rad - self.start_angle_rad
    }
}

/// Streaming lifecycle phase of a freehand ink stroke.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum InkPhase {
    Begin,
    Update,
    End,
}

impl InkPhase {
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Begin => "begin",
            Self::Update => "update",
            Self::End => "end",
        }
    }

    fn parse(raw: &str) -> Result<Self, AnnotationError> {
        match raw {
            "begin" => Ok(Self::Begin),
            "update" => Ok(Self::Update),
            "end" => Ok(Self::End),
            _ => Err(AnnotationError::InvalidInkStroke {
                reason: "phase must be one of \"begin\", \"update\", or \"end\"",
            }),
        }
    }
}

/// Finite freehand ink stroke tagged with its lifecycle [`InkPhase`].
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct InkStroke {
    points: Vec<Point2D>,
    phase: InkPhase,
}

impl InkStroke {
    /// Creates a validated non-empty ink stroke.
    pub fn new(points: Vec<Point2D>, phase: InkPhase) -> Result<Self, AnnotationError> {
        if points.is_empty() {
            return Err(AnnotationError::InvalidInkStroke {
                reason: "ink stroke must contain at least one point",
            });
        }
        if points.len() > MAX_INK_POINTS {
            return Err(AnnotationError::InvalidInkStroke {
                reason: "ink stroke exceeds maximum point count",
            });
        }
        Ok(Self { points, phase })
    }

    #[must_use]
    pub fn points(&self) -> &[Point2D] {
        &self.points
    }

    #[must_use]
    pub const fn phase(&self) -> InkPhase {
        self.phase
    }

    /// Returns `true` only when the stroke has reached [`InkPhase::End`].
    #[must_use]
    pub const fn is_complete(&self) -> bool {
        matches!(self.phase, InkPhase::End)
    }
}

/// Explicit sRGBA color value with validated translucent alpha in `0.0..=1.0`.
///
/// Only explicit `#RRGGBB` / `#RRGGBBAA` hex notation or numeric RGBA tuples are
/// accepted; text style names (such as `"title1"`, `"headline"`, `"bold"`) and
/// CSS named colors are strictly rejected.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RgbaColor {
    r: u8,
    g: u8,
    b: u8,
    alpha: f64,
}

impl RgbaColor {
    /// Creates a validated RGBA color with finite alpha in `0.0..=1.0`.
    pub fn from_rgba(r: u8, g: u8, b: u8, alpha: f64) -> Result<Self, AnnotationError> {
        if !alpha.is_finite() || !(0.0..=1.0).contains(&alpha) {
            return Err(AnnotationError::InvalidColor(format!(
                "rgba({r}, {g}, {b}, {alpha})"
            )));
        }
        Ok(Self {
            r,
            g,
            b,
            alpha: normalize_zero(alpha),
        })
    }

    /// Parses an explicit `#RRGGBB` or `#RRGGBBAA` hex color string.
    pub fn parse_hex(raw: &str) -> Result<Self, AnnotationError> {
        let bytes = raw.as_bytes();
        if bytes.first().copied() != Some(b'#') || (bytes.len() != 7 && bytes.len() != 9) {
            return Err(AnnotationError::InvalidColor(raw.to_string()));
        }
        if !bytes[1..].iter().all(u8::is_ascii_hexdigit) {
            return Err(AnnotationError::InvalidColor(raw.to_string()));
        }
        let r = parse_hex_byte(&bytes[1..3]);
        let g = parse_hex_byte(&bytes[3..5]);
        let b = parse_hex_byte(&bytes[5..7]);
        let alpha = if bytes.len() == 9 {
            f64::from(parse_hex_byte(&bytes[7..9])) / 255.0
        } else {
            1.0
        };
        Ok(Self { r, g, b, alpha })
    }

    #[must_use]
    pub const fn r(self) -> u8 {
        self.r
    }

    #[must_use]
    pub const fn g(self) -> u8 {
        self.g
    }

    #[must_use]
    pub const fn b(self) -> u8 {
        self.b
    }

    #[must_use]
    pub const fn alpha(self) -> f64 {
        self.alpha
    }

    /// Returns `true` when alpha is strictly between transparent (`0.0`) and opaque (`1.0`).
    #[must_use]
    pub fn is_translucent(self) -> bool {
        self.alpha > 0.0 && self.alpha < 1.0
    }

    /// Formats the color as lowercase `#rrggbbaa`.
    #[must_use]
    pub fn to_hex_rgba(self) -> String {
        let a = (self.alpha * 255.0).round().clamp(0.0, 255.0) as u8;
        format!("#{:02x}{:02x}{:02x}{:02x}", self.r, self.g, self.b, a)
    }
}

fn parse_hex_byte(pair: &[u8]) -> u8 {
    let hi = hex_nibble(pair[0]);
    let lo = hex_nibble(pair[1]);
    (hi << 4) | lo
}

fn hex_nibble(byte: u8) -> u8 {
    match byte {
        b'0'..=b'9' => byte - b'0',
        b'a'..=b'f' => byte - b'a' + 10,
        b'A'..=b'F' => byte - b'A' + 10,
        _ => 0,
    }
}

impl FromStr for RgbaColor {
    type Err = AnnotationError;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        Self::parse_hex(s)
    }
}

impl Serialize for RgbaColor {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.serialize_str(&self.to_hex_rgba())
    }
}

impl<'de> Deserialize<'de> for RgbaColor {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        let raw = String::deserialize(deserializer)?;
        Self::parse_hex(&raw).map_err(de::Error::custom)
    }
}

/// Fill paint style for closed shapes or label backgrounds.
#[derive(Debug, Clone, Copy, PartialEq, Serialize)]
pub struct FillStyle {
    color: RgbaColor,
}

impl FillStyle {
    #[must_use]
    pub const fn new(color: RgbaColor) -> Self {
        Self { color }
    }

    /// Creates a fill style from explicit RGBA components (supporting translucent alpha).
    pub fn from_rgba(r: u8, g: u8, b: u8, alpha: f64) -> Result<Self, AnnotationError> {
        Ok(Self {
            color: RgbaColor::from_rgba(r, g, b, alpha)?,
        })
    }

    #[must_use]
    pub const fn color(self) -> RgbaColor {
        self.color
    }
}

/// Stroke paint style with validated explicit color and strictly positive width in points.
#[derive(Debug, Clone, Copy, PartialEq, Serialize)]
pub struct StrokeStyle {
    color: RgbaColor,
    width_pt: f64,
}

impl StrokeStyle {
    /// Creates a validated stroke style with `width_pt > 0.0`.
    pub fn new(color: RgbaColor, width_pt: f64) -> Result<Self, AnnotationError> {
        Ok(Self {
            color,
            width_pt: validate_positive(width_pt, "width_pt")?,
        })
    }

    #[must_use]
    pub const fn color(self) -> RgbaColor {
        self.color
    }

    #[must_use]
    pub const fn width_pt(self) -> f64 {
        self.width_pt
    }
}

/// Semantic typographic role for annotation labels, strictly separate from colors.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum TextStyleVariant {
    Title1,
    Title2,
    Body,
    Caption,
    Monospace,
}

impl TextStyleVariant {
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Title1 => "title1",
            Self::Title2 => "title2",
            Self::Body => "body",
            Self::Caption => "caption",
            Self::Monospace => "monospace",
        }
    }

    /// Parses a known semantic text style variant.
    pub fn parse(raw: &str) -> Result<Self, AnnotationError> {
        match raw {
            "title1" => Ok(Self::Title1),
            "title2" => Ok(Self::Title2),
            "body" => Ok(Self::Body),
            "caption" => Ok(Self::Caption),
            "monospace" => Ok(Self::Monospace),
            _ => Err(AnnotationError::InvalidTextStyle(raw.to_string())),
        }
    }
}

/// Optional typographic emphasis for annotation labels.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum TextEmphasis {
    Regular,
    Medium,
    Semibold,
    Bold,
    Italic,
}

impl TextEmphasis {
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Regular => "regular",
            Self::Medium => "medium",
            Self::Semibold => "semibold",
            Self::Bold => "bold",
            Self::Italic => "italic",
        }
    }

    /// Parses a known typographic emphasis token.
    pub fn parse(raw: &str) -> Result<Self, AnnotationError> {
        match raw {
            "regular" => Ok(Self::Regular),
            "medium" => Ok(Self::Medium),
            "semibold" => Ok(Self::Semibold),
            "bold" => Ok(Self::Bold),
            "italic" => Ok(Self::Italic),
            _ => Err(AnnotationError::InvalidTextStyle(raw.to_string())),
        }
    }
}

/// Typed label typography, kept strictly separate from [`RgbaColor`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct TextStyle {
    variant: TextStyleVariant,
    font_family: Option<String>,
    emphasis: Option<TextEmphasis>,
}

impl TextStyle {
    /// Creates a validated text style.
    pub fn new(
        variant: TextStyleVariant,
        font_family: Option<String>,
        emphasis: Option<TextEmphasis>,
    ) -> Result<Self, AnnotationError> {
        if let Some(ref family) = font_family {
            validate_identifier(family, "font_family")?;
        }
        Ok(Self {
            variant,
            font_family,
            emphasis,
        })
    }

    #[must_use]
    pub const fn variant(&self) -> TextStyleVariant {
        self.variant
    }

    #[must_use]
    pub fn font_family(&self) -> Option<&str> {
        self.font_family.as_deref()
    }

    #[must_use]
    pub const fn emphasis(&self) -> Option<TextEmphasis> {
        self.emphasis
    }
}

/// Typed visual geometry and styling payload for a presentation annotation item.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub enum AnnotationKind {
    Label {
        text: String,
        anchor: Point2D,
        text_style: TextStyle,
        color: RgbaColor,
        background: Option<FillStyle>,
    },
    Rect {
        rect: Rect2D,
        fill: Option<FillStyle>,
        stroke: Option<StrokeStyle>,
    },
    Arc {
        geometry: ArcGeometry,
        stroke: StrokeStyle,
        fill: Option<FillStyle>,
    },
    Ink {
        stroke: InkStroke,
        style: StrokeStyle,
    },
}

/// Validated annotation item carrying a canvas-local `item_id` and typed visual payload.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct AnnotationItem {
    item_id: String,
    kind: AnnotationKind,
}

impl AnnotationItem {
    /// Creates a validated styled label item.
    pub fn label(
        item_id: impl Into<String>,
        text: impl Into<String>,
        anchor: Point2D,
        text_style: TextStyle,
        color: RgbaColor,
        background: Option<FillStyle>,
    ) -> Result<Self, AnnotationError> {
        let item_id = item_id.into();
        let text = text.into();
        validate_identifier(&item_id, "item_id")?;
        validate_label_text(&text)?;
        Ok(Self {
            item_id,
            kind: AnnotationKind::Label {
                text,
                anchor,
                text_style,
                color,
                background,
            },
        })
    }

    /// Creates a validated rectangle item; at least one of `fill` or `stroke` must be present.
    pub fn rect(
        item_id: impl Into<String>,
        rect: Rect2D,
        fill: Option<FillStyle>,
        stroke: Option<StrokeStyle>,
    ) -> Result<Self, AnnotationError> {
        let item_id = item_id.into();
        validate_identifier(&item_id, "item_id")?;
        if fill.is_none() && stroke.is_none() {
            return Err(AnnotationError::MissingAttribute {
                op: "rect",
                attribute: "fill or stroke",
            });
        }
        Ok(Self {
            item_id,
            kind: AnnotationKind::Rect { rect, fill, stroke },
        })
    }

    /// Creates a validated circular arc item.
    pub fn arc(
        item_id: impl Into<String>,
        geometry: ArcGeometry,
        stroke: StrokeStyle,
        fill: Option<FillStyle>,
    ) -> Result<Self, AnnotationError> {
        let item_id = item_id.into();
        validate_identifier(&item_id, "item_id")?;
        Ok(Self {
            item_id,
            kind: AnnotationKind::Arc {
                geometry,
                stroke,
                fill,
            },
        })
    }

    /// Creates a validated ink item. Note: [`AnnotationCanvas`] still requires
    /// [`InkPhase::End`] before committing the item to a canvas.
    pub fn ink(
        item_id: impl Into<String>,
        stroke: InkStroke,
        style: StrokeStyle,
    ) -> Result<Self, AnnotationError> {
        let item_id = item_id.into();
        validate_identifier(&item_id, "item_id")?;
        Ok(Self {
            item_id,
            kind: AnnotationKind::Ink { stroke, style },
        })
    }

    #[must_use]
    pub fn item_id(&self) -> &str {
        &self.item_id
    }

    #[must_use]
    pub const fn kind(&self) -> &AnnotationKind {
        &self.kind
    }
}

/// Decoded `footwork.annotation/1` operation targeted at a specific [`CanvasScope`].
#[derive(Debug, Clone, PartialEq)]
pub enum AnnotationOp {
    AddItem {
        scope: CanvasScope,
        item: AnnotationItem,
    },
    RemoveItem {
        scope: CanvasScope,
        item_id: String,
    },
    ClearCanvas {
        scope: CanvasScope,
    },
}

impl AnnotationOp {
    #[must_use]
    pub const fn schema(&self) -> &'static str {
        ANNOTATION_SCHEMA_V1
    }

    #[must_use]
    pub const fn scope(&self) -> &CanvasScope {
        match self {
            Self::AddItem { scope, .. }
            | Self::RemoveItem { scope, .. }
            | Self::ClearCanvas { scope } => scope,
        }
    }
}

#[derive(Debug, Clone)]
struct StagedInk {
    points: Vec<Point2D>,
    phase: InkPhase,
    style: StrokeStyle,
}

/// Scoped presentation canvas storing committed annotations and in-progress ink strokes.
///
/// Enforces:
/// - Scoped `(canvas_id, item_id)` uniqueness within the canvas.
/// - Rejection of partial ink strokes that have not reached [`InkPhase::End`].
/// - Zero desktop input capability.
#[derive(Debug, Clone)]
pub struct AnnotationCanvas {
    scope: CanvasScope,
    items: BTreeMap<ScopedItemId, AnnotationItem>,
    staged_ink: BTreeMap<ScopedItemId, StagedInk>,
}

impl AnnotationCanvas {
    /// Creates an empty presentation canvas for the given validated scope.
    pub fn new(scope: CanvasScope) -> Result<Self, AnnotationError> {
        scope.validate()?;
        Ok(Self {
            scope,
            items: BTreeMap::new(),
            staged_ink: BTreeMap::new(),
        })
    }

    #[must_use]
    pub const fn scope(&self) -> &CanvasScope {
        &self.scope
    }

    /// Adds a validated annotation item to this canvas.
    ///
    /// Rejects duplicate `item_id` within the same canvas and rejects committing
    /// any ink item whose [`InkStroke::phase`] is not [`InkPhase::End`].
    pub fn add_item(&mut self, item: AnnotationItem) -> Result<ScopedItemId, AnnotationError> {
        if let AnnotationKind::Ink { ref stroke, .. } = item.kind {
            if !stroke.is_complete() {
                return Err(AnnotationError::IncompleteInkStroke {
                    phase: stroke.phase(),
                });
            }
        }
        let scoped = self.scope.scoped_item_id(item.item_id())?;
        if self.items.contains_key(&scoped) || self.staged_ink.contains_key(&scoped) {
            return Err(AnnotationError::DuplicateItemId {
                canvas_id: self.scope.canvas_id.clone(),
                item_id: item.item_id,
            });
        }
        self.items.insert(scoped.clone(), item);
        Ok(scoped)
    }

    /// Starts staging a multi-phase ink stroke (`InkPhase::Begin`).
    pub fn begin_ink_stroke(
        &mut self,
        item_id: impl Into<String>,
        stroke: InkStroke,
        style: StrokeStyle,
    ) -> Result<ScopedItemId, AnnotationError> {
        if stroke.phase() != InkPhase::Begin {
            return Err(AnnotationError::InvalidInkPhaseTransition {
                from: InkPhase::Begin,
                to: stroke.phase(),
            });
        }
        let item_id = item_id.into();
        let scoped = self.scope.scoped_item_id(&item_id)?;
        if self.items.contains_key(&scoped) || self.staged_ink.contains_key(&scoped) {
            return Err(AnnotationError::DuplicateItemId {
                canvas_id: self.scope.canvas_id.clone(),
                item_id,
            });
        }
        self.staged_ink.insert(
            scoped.clone(),
            StagedInk {
                points: stroke.points,
                phase: InkPhase::Begin,
                style,
            },
        );
        Ok(scoped)
    }

    /// Appends points to an in-progress ink stroke (`InkPhase::Update` or `InkPhase::End`).
    pub fn update_ink_stroke(
        &mut self,
        item_id: &str,
        points: Vec<Point2D>,
        phase: InkPhase,
    ) -> Result<(), AnnotationError> {
        if points.is_empty() {
            return Err(AnnotationError::InvalidInkStroke {
                reason: "ink update must contain at least one point",
            });
        }
        let scoped = self.scope.scoped_item_id(item_id)?;
        let Some(staged) = self.staged_ink.get_mut(&scoped) else {
            return Err(AnnotationError::UnknownItemId {
                canvas_id: self.scope.canvas_id.clone(),
                item_id: item_id.to_string(),
            });
        };
        if matches!(phase, InkPhase::Begin) || matches!(staged.phase, InkPhase::End) {
            return Err(AnnotationError::InvalidInkPhaseTransition {
                from: staged.phase,
                to: phase,
            });
        }
        if staged.points.len().saturating_add(points.len()) > MAX_INK_POINTS {
            return Err(AnnotationError::InvalidInkStroke {
                reason: "ink stroke exceeds maximum point count",
            });
        }
        staged.points.extend(points);
        staged.phase = phase;
        Ok(())
    }

    /// Finalizes a staged ink stroke into the committed canvas items.
    ///
    /// Rejects any stroke that has not reached [`InkPhase::End`], leaving
    /// committed canvas items untouched.
    pub fn commit_ink_stroke(&mut self, item_id: &str) -> Result<ScopedItemId, AnnotationError> {
        let scoped = self.scope.scoped_item_id(item_id)?;
        let Some(staged) = self.staged_ink.get(&scoped) else {
            return Err(AnnotationError::UnknownItemId {
                canvas_id: self.scope.canvas_id.clone(),
                item_id: item_id.to_string(),
            });
        };
        if staged.phase != InkPhase::End {
            return Err(AnnotationError::IncompleteInkStroke {
                phase: staged.phase,
            });
        }
        let staged = self
            .staged_ink
            .remove(&scoped)
            .expect("staged ink entry verified present");
        let stroke = InkStroke::new(staged.points, InkPhase::End)?;
        let item = AnnotationItem::ink(scoped.item_id(), stroke, staged.style)?;
        self.items.insert(scoped.clone(), item);
        Ok(scoped)
    }

    /// Applies a decoded [`AnnotationOp`] if its scope matches this canvas.
    pub fn apply_op(&mut self, op: AnnotationOp) -> Result<Option<ScopedItemId>, AnnotationError> {
        if op.scope() != &self.scope {
            return Err(AnnotationError::ScopeMismatch {
                expected: self.scope.clone(),
                actual: op.scope().clone(),
            });
        }
        match op {
            AnnotationOp::AddItem { item, .. } => self.add_item(item).map(Some),
            AnnotationOp::RemoveItem { item_id, .. } => {
                let _ = self.remove_item(&item_id)?;
                Ok(None)
            }
            AnnotationOp::ClearCanvas { .. } => {
                self.clear();
                Ok(None)
            }
        }
    }

    /// Removes a committed item by its canvas-local `item_id`.
    pub fn remove_item(&mut self, item_id: &str) -> Result<AnnotationItem, AnnotationError> {
        let scoped = self.scope.scoped_item_id(item_id)?;
        self.items
            .remove(&scoped)
            .ok_or_else(|| AnnotationError::UnknownItemId {
                canvas_id: self.scope.canvas_id.clone(),
                item_id: item_id.to_string(),
            })
    }

    /// Clears all committed items and staged ink strokes from this canvas.
    pub fn clear(&mut self) {
        self.items.clear();
        self.staged_ink.clear();
    }

    /// Looks up a committed item by its canvas-local `item_id`.
    #[must_use]
    pub fn get(&self, item_id: &str) -> Option<&AnnotationItem> {
        let scoped = self.scope.scoped_item_id(item_id).ok()?;
        self.items.get(&scoped)
    }

    #[must_use]
    pub fn len(&self) -> usize {
        self.items.len()
    }

    #[must_use]
    pub fn is_empty(&self) -> bool {
        self.items.is_empty()
    }

    #[must_use]
    pub fn staged_ink_count(&self) -> usize {
        self.staged_ink.len()
    }

    pub fn items(&self) -> impl Iterator<Item = (&ScopedItemId, &AnnotationItem)> {
        self.items.iter()
    }
}

/// Receipt proving a presentation overlay render emitted zero desktop input.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OverlayRenderReceipt {
    schema: &'static str,
    frame_seq: u64,
    scopes: Vec<CanvasScope>,
    rendered_ids: Vec<ScopedItemId>,
    desktop_input_count: u64,
}

impl OverlayRenderReceipt {
    #[must_use]
    pub const fn schema(&self) -> &'static str {
        self.schema
    }

    #[must_use]
    pub const fn frame_seq(&self) -> u64 {
        self.frame_seq
    }

    #[must_use]
    pub fn scopes(&self) -> &[CanvasScope] {
        &self.scopes
    }

    #[must_use]
    pub fn rendered_ids(&self) -> &[ScopedItemId] {
        &self.rendered_ids
    }

    #[must_use]
    pub fn rendered_item_count(&self) -> usize {
        self.rendered_ids.len()
    }

    /// Always returns `0`: overlay rendering holds zero desktop input authority.
    #[must_use]
    pub const fn desktop_input_count(&self) -> u64 {
        self.desktop_input_count
    }

    /// Always returns `false`: overlay rendering never dispatches desktop input.
    #[must_use]
    pub const fn produces_desktop_input(&self) -> bool {
        self.desktop_input_count != 0
    }
}

/// Pure presentation overlay renderer with zero desktop input or dispatch capability.
#[derive(Debug, Default, Clone)]
pub struct OverlayRenderer {
    frame_seq: u64,
}

impl OverlayRenderer {
    #[must_use]
    pub const fn new() -> Self {
        Self { frame_seq: 0 }
    }

    #[must_use]
    pub const fn frames_rendered(&self) -> u64 {
        self.frame_seq
    }

    /// Renders a single [`AnnotationCanvas`] into a zero-input [`OverlayRenderReceipt`].
    pub fn render(
        &mut self,
        canvas: &AnnotationCanvas,
    ) -> Result<OverlayRenderReceipt, AnnotationError> {
        self.render_canvases(&[canvas])
    }

    /// Renders one or more distinct canvases together while enforcing scoped identity
    /// and guaranteeing zero desktop input.
    pub fn render_canvases(
        &mut self,
        canvases: &[&AnnotationCanvas],
    ) -> Result<OverlayRenderReceipt, AnnotationError> {
        let mut seen_canvases = BTreeSet::new();
        let mut scopes = Vec::with_capacity(canvases.len());
        let mut rendered_ids = Vec::new();

        for canvas in canvases {
            canvas.scope.validate()?;
            if !seen_canvases.insert(canvas.scope.canvas_id.clone()) {
                return Err(AnnotationError::DuplicateCanvasId(
                    canvas.scope.canvas_id.clone(),
                ));
            }
            scopes.push(canvas.scope.clone());
            for (scoped_id, item) in &canvas.items {
                if let AnnotationKind::Ink { ref stroke, .. } = item.kind {
                    if !stroke.is_complete() {
                        return Err(AnnotationError::IncompleteInkStroke {
                            phase: stroke.phase(),
                        });
                    }
                }
                rendered_ids.push(scoped_id.clone());
            }
        }

        self.frame_seq = self.frame_seq.saturating_add(1);
        Ok(OverlayRenderReceipt {
            schema: ANNOTATION_SCHEMA_V1,
            frame_seq: self.frame_seq,
            scopes,
            rendered_ids,
            desktop_input_count: 0,
        })
    }
}

/// Host-owned shortcut actions permitted for optional presentation convenience.
///
/// Shortcuts may request presentation visibility changes or cooperative stop,
/// never desktop input dispatch or permission grants.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ShortcutAction {
    TogglePresentation,
    ClearAnnotations,
    RequestStop,
}

/// Validated host-managed shortcut registration entry.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ShortcutBinding {
    shortcut_id: String,
    chord: String,
    action: ShortcutAction,
}

impl ShortcutBinding {
    /// Creates a validated shortcut binding.
    pub fn new(
        shortcut_id: impl Into<String>,
        chord: impl Into<String>,
        action: ShortcutAction,
    ) -> Result<Self, AnnotationError> {
        let shortcut_id = shortcut_id.into();
        let chord = chord.into();
        validate_identifier(&shortcut_id, "shortcut_id")?;
        validate_identifier(&chord, "chord")?;
        Ok(Self {
            shortcut_id,
            chord,
            action,
        })
    }

    #[must_use]
    pub fn shortcut_id(&self) -> &str {
        &self.shortcut_id
    }

    #[must_use]
    pub fn chord(&self) -> &str {
        &self.chord
    }

    #[must_use]
    pub const fn action(&self) -> ShortcutAction {
        self.action
    }
}

/// Receipt recorded when host shortcut convenience is withdrawn due to helper loss.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ShortcutWithdrawalReceipt {
    retired_shortcut_ids: Vec<String>,
    helper_available: bool,
    reason: String,
    local_operations_affected: bool,
}

impl ShortcutWithdrawalReceipt {
    #[must_use]
    pub fn retired_shortcut_ids(&self) -> &[String] {
        &self.retired_shortcut_ids
    }

    #[must_use]
    pub const fn helper_available(&self) -> bool {
        self.helper_available
    }

    #[must_use]
    pub fn reason(&self) -> &str {
        &self.reason
    }

    /// Always `false`: losing the shortcut helper withdraws only shortcut convenience.
    #[must_use]
    pub const fn local_operations_affected(&self) -> bool {
        self.local_operations_affected
    }
}

/// Host-owned registry for optional shortcut registration and retirement.
///
/// Losing the helper withdraws shortcut convenience cleanly without impacting
/// local overlay rendering or local session operations.
#[derive(Debug, Clone)]
pub struct HostShortcutRegistry {
    helper_available: bool,
    active: BTreeMap<String, ShortcutBinding>,
    retired: Vec<String>,
    last_withdrawal_reason: Option<String>,
}

impl Default for HostShortcutRegistry {
    fn default() -> Self {
        Self::new()
    }
}

impl HostShortcutRegistry {
    /// Creates a new registry with an available shortcut helper.
    #[must_use]
    pub fn new() -> Self {
        Self {
            helper_available: true,
            active: BTreeMap::new(),
            retired: Vec::new(),
            last_withdrawal_reason: None,
        }
    }

    #[must_use]
    pub const fn helper_available(&self) -> bool {
        self.helper_available
    }

    #[must_use]
    pub fn active_count(&self) -> usize {
        self.active.len()
    }

    #[must_use]
    pub fn is_active(&self, shortcut_id: &str) -> bool {
        self.active.contains_key(shortcut_id)
    }

    pub fn active_shortcuts(&self) -> impl Iterator<Item = &ShortcutBinding> {
        self.active.values()
    }

    #[must_use]
    pub fn retired_ids(&self) -> &[String] {
        &self.retired
    }

    #[must_use]
    pub fn last_withdrawal_reason(&self) -> Option<&str> {
        self.last_withdrawal_reason.as_deref()
    }

    /// Registers a shortcut binding while the host helper is available.
    pub fn register(&mut self, binding: ShortcutBinding) -> Result<(), AnnotationError> {
        if !self.helper_available {
            return Err(AnnotationError::ShortcutHelperUnavailable);
        }
        validate_identifier(&binding.shortcut_id, "shortcut_id")?;
        validate_identifier(&binding.chord, "chord")?;
        if self.active.contains_key(&binding.shortcut_id) {
            return Err(AnnotationError::DuplicateShortcutId(binding.shortcut_id));
        }
        if self
            .active
            .values()
            .any(|existing| existing.chord == binding.chord)
        {
            return Err(AnnotationError::DuplicateShortcutChord(binding.chord));
        }
        self.active.insert(binding.shortcut_id.clone(), binding);
        Ok(())
    }

    /// Retires an active shortcut binding explicitly.
    pub fn retire(&mut self, shortcut_id: &str) -> Result<ShortcutBinding, AnnotationError> {
        let removed = self
            .active
            .remove(shortcut_id)
            .ok_or_else(|| AnnotationError::UnknownShortcutId(shortcut_id.to_string()))?;
        self.retired.push(removed.shortcut_id.clone());
        Ok(removed)
    }

    /// Withdraws shortcut convenience when the optional helper is lost, retiring
    /// all active shortcuts while leaving local overlay and session operations unaffected.
    pub fn on_helper_lost(&mut self, reason: impl Into<String>) -> ShortcutWithdrawalReceipt {
        let raw_reason = reason.into();
        let reason = if raw_reason.trim().is_empty() {
            "helper_lost".to_string()
        } else {
            raw_reason.trim().to_string()
        };
        self.helper_available = false;
        let retired_shortcut_ids: Vec<String> = self.active.keys().cloned().collect();
        self.active.clear();
        self.retired.extend(retired_shortcut_ids.iter().cloned());
        self.last_withdrawal_reason = Some(reason.clone());
        ShortcutWithdrawalReceipt {
            retired_shortcut_ids,
            helper_available: false,
            reason,
            local_operations_affected: false,
        }
    }

    /// Marks the optional helper available again without auto-resurrecting retired shortcuts.
    pub fn on_helper_restored(&mut self) {
        self.helper_available = true;
        self.last_withdrawal_reason = None;
    }
}

// ---------------------------------------------------------------- strict JSON wire decoder

/// Decodes and strictly validates a `footwork.annotation/1` JSON operation payload.
///
/// Enforces:
/// - Duplicate JSON key and unknown field rejection without dynamic `Value` trees.
/// - Schema version matching [`ANNOTATION_SCHEMA_V1`].
/// - Strict separation between [`RgbaColor`] and [`TextStyle`].
/// - Required operation-specific attributes and finite geometry bounds.
pub fn decode_annotation_op(bytes: &[u8]) -> Result<AnnotationOp, AnnotationError> {
    let raw: RawAnnotationOp = serde_json::from_slice(bytes)
        .map_err(|err| AnnotationError::InvalidJson(err.to_string()))?;
    validate_raw_annotation_op(raw)
}

fn validate_raw_annotation_op(raw: RawAnnotationOp) -> Result<AnnotationOp, AnnotationError> {
    let schema = raw.schema.ok_or(AnnotationError::MissingAttribute {
        op: "annotation",
        attribute: "schema",
    })?;
    if schema != ANNOTATION_SCHEMA_V1 {
        return Err(AnnotationError::UnsupportedSchema {
            expected: ANNOTATION_SCHEMA_V1,
            actual: schema,
        });
    }

    let raw_canvas = raw.canvas.ok_or(AnnotationError::MissingAttribute {
        op: "annotation",
        attribute: "canvas",
    })?;
    let canvas_id = raw_canvas
        .canvas_id
        .ok_or(AnnotationError::MissingAttribute {
            op: "canvas",
            attribute: "canvas_id",
        })?;
    let display_id = raw_canvas
        .display_id
        .ok_or(AnnotationError::MissingAttribute {
            op: "canvas",
            attribute: "display_id",
        })?;
    let scope = CanvasScope::new(canvas_id, display_id)?;

    let op = raw.op.ok_or(AnnotationError::MissingAttribute {
        op: "annotation",
        attribute: "op",
    })?;

    match op.as_str() {
        "label" => {
            reject_unexpected_op_fields(
                "label",
                &[
                    ("rect", raw.rect.is_some()),
                    ("arc", raw.arc.is_some()),
                    ("ink", raw.ink.is_some()),
                    ("fill", raw.fill.is_some()),
                    ("stroke", raw.stroke.is_some()),
                ],
            )?;
            let item_id = raw.item_id.ok_or(AnnotationError::MissingAttribute {
                op: "label",
                attribute: "item_id",
            })?;
            let text = raw.text.ok_or(AnnotationError::MissingAttribute {
                op: "label",
                attribute: "text",
            })?;
            let raw_anchor = raw.anchor.ok_or(AnnotationError::MissingAttribute {
                op: "label",
                attribute: "anchor",
            })?;
            let anchor = validate_raw_point(raw_anchor, "label")?;
            let raw_text_style = raw.text_style.ok_or(AnnotationError::MissingAttribute {
                op: "label",
                attribute: "text_style",
            })?;
            let text_style = validate_raw_text_style(raw_text_style)?;
            let raw_color = raw.color.ok_or(AnnotationError::MissingAttribute {
                op: "label",
                attribute: "color",
            })?;
            let color = RgbaColor::parse_hex(&raw_color)?;
            let background = match raw.background {
                Some(bg) => Some(validate_raw_fill(bg)?),
                None => None,
            };
            let item = AnnotationItem::label(item_id, text, anchor, text_style, color, background)?;
            Ok(AnnotationOp::AddItem { scope, item })
        }
        "rect" => {
            reject_unexpected_op_fields(
                "rect",
                &[
                    ("text", raw.text.is_some()),
                    ("anchor", raw.anchor.is_some()),
                    ("text_style", raw.text_style.is_some()),
                    ("color", raw.color.is_some()),
                    ("background", raw.background.is_some()),
                    ("arc", raw.arc.is_some()),
                    ("ink", raw.ink.is_some()),
                ],
            )?;
            let item_id = raw.item_id.ok_or(AnnotationError::MissingAttribute {
                op: "rect",
                attribute: "item_id",
            })?;
            let raw_rect = raw.rect.ok_or(AnnotationError::MissingAttribute {
                op: "rect",
                attribute: "rect",
            })?;
            let rect = validate_raw_rect(raw_rect)?;
            let fill = match raw.fill {
                Some(f) => Some(validate_raw_fill(f)?),
                None => None,
            };
            let stroke = match raw.stroke {
                Some(s) => Some(validate_raw_stroke(s)?),
                None => None,
            };
            let item = AnnotationItem::rect(item_id, rect, fill, stroke)?;
            Ok(AnnotationOp::AddItem { scope, item })
        }
        "arc" => {
            reject_unexpected_op_fields(
                "arc",
                &[
                    ("text", raw.text.is_some()),
                    ("anchor", raw.anchor.is_some()),
                    ("text_style", raw.text_style.is_some()),
                    ("color", raw.color.is_some()),
                    ("background", raw.background.is_some()),
                    ("rect", raw.rect.is_some()),
                    ("ink", raw.ink.is_some()),
                ],
            )?;
            let item_id = raw.item_id.ok_or(AnnotationError::MissingAttribute {
                op: "arc",
                attribute: "item_id",
            })?;
            let raw_arc = raw.arc.ok_or(AnnotationError::MissingAttribute {
                op: "arc",
                attribute: "arc",
            })?;
            let geometry = validate_raw_arc(raw_arc)?;
            let raw_stroke = raw.stroke.ok_or(AnnotationError::MissingAttribute {
                op: "arc",
                attribute: "stroke",
            })?;
            let stroke = validate_raw_stroke(raw_stroke)?;
            let fill = match raw.fill {
                Some(f) => Some(validate_raw_fill(f)?),
                None => None,
            };
            let item = AnnotationItem::arc(item_id, geometry, stroke, fill)?;
            Ok(AnnotationOp::AddItem { scope, item })
        }
        "ink" => {
            reject_unexpected_op_fields(
                "ink",
                &[
                    ("text", raw.text.is_some()),
                    ("anchor", raw.anchor.is_some()),
                    ("text_style", raw.text_style.is_some()),
                    ("color", raw.color.is_some()),
                    ("background", raw.background.is_some()),
                    ("rect", raw.rect.is_some()),
                    ("arc", raw.arc.is_some()),
                    ("fill", raw.fill.is_some()),
                ],
            )?;
            let item_id = raw.item_id.ok_or(AnnotationError::MissingAttribute {
                op: "ink",
                attribute: "item_id",
            })?;
            let raw_ink = raw.ink.ok_or(AnnotationError::MissingAttribute {
                op: "ink",
                attribute: "ink",
            })?;
            let stroke = validate_raw_ink(raw_ink)?;
            let raw_style = raw.stroke.ok_or(AnnotationError::MissingAttribute {
                op: "ink",
                attribute: "stroke",
            })?;
            let style = validate_raw_stroke(raw_style)?;
            let item = AnnotationItem::ink(item_id, stroke, style)?;
            Ok(AnnotationOp::AddItem { scope, item })
        }
        "remove" => {
            reject_unexpected_op_fields(
                "remove",
                &[
                    ("text", raw.text.is_some()),
                    ("anchor", raw.anchor.is_some()),
                    ("text_style", raw.text_style.is_some()),
                    ("color", raw.color.is_some()),
                    ("background", raw.background.is_some()),
                    ("rect", raw.rect.is_some()),
                    ("arc", raw.arc.is_some()),
                    ("ink", raw.ink.is_some()),
                    ("fill", raw.fill.is_some()),
                    ("stroke", raw.stroke.is_some()),
                ],
            )?;
            let item_id = raw.item_id.ok_or(AnnotationError::MissingAttribute {
                op: "remove",
                attribute: "item_id",
            })?;
            validate_identifier(&item_id, "item_id")?;
            Ok(AnnotationOp::RemoveItem { scope, item_id })
        }
        "clear" => {
            reject_unexpected_op_fields(
                "clear",
                &[
                    ("item_id", raw.item_id.is_some()),
                    ("text", raw.text.is_some()),
                    ("anchor", raw.anchor.is_some()),
                    ("text_style", raw.text_style.is_some()),
                    ("color", raw.color.is_some()),
                    ("background", raw.background.is_some()),
                    ("rect", raw.rect.is_some()),
                    ("arc", raw.arc.is_some()),
                    ("ink", raw.ink.is_some()),
                    ("fill", raw.fill.is_some()),
                    ("stroke", raw.stroke.is_some()),
                ],
            )?;
            Ok(AnnotationOp::ClearCanvas { scope })
        }
        _ => Err(AnnotationError::UnsupportedOperation(op)),
    }
}

fn reject_unexpected_op_fields(
    op: &'static str,
    checks: &[(&'static str, bool)],
) -> Result<(), AnnotationError> {
    for &(field, present) in checks {
        if present {
            return Err(AnnotationError::UnexpectedField {
                container: op,
                field: field.to_string(),
            });
        }
    }
    Ok(())
}

fn validate_raw_point(raw: RawPoint2D, op: &'static str) -> Result<Point2D, AnnotationError> {
    let x = raw
        .x
        .ok_or(AnnotationError::MissingAttribute { op, attribute: "x" })?;
    let y = raw
        .y
        .ok_or(AnnotationError::MissingAttribute { op, attribute: "y" })?;
    Point2D::new(x, y)
}

fn validate_raw_rect(raw: RawRect2D) -> Result<Rect2D, AnnotationError> {
    let x = raw.x.ok_or(AnnotationError::MissingAttribute {
        op: "rect",
        attribute: "x",
    })?;
    let y = raw.y.ok_or(AnnotationError::MissingAttribute {
        op: "rect",
        attribute: "y",
    })?;
    let width = raw.width.ok_or(AnnotationError::MissingAttribute {
        op: "rect",
        attribute: "width",
    })?;
    let height = raw.height.ok_or(AnnotationError::MissingAttribute {
        op: "rect",
        attribute: "height",
    })?;
    Rect2D::new(x, y, width, height)
}

fn validate_raw_arc(raw: RawArcGeometry) -> Result<ArcGeometry, AnnotationError> {
    let raw_center = raw.center.ok_or(AnnotationError::MissingAttribute {
        op: "arc",
        attribute: "center",
    })?;
    let center = validate_raw_point(raw_center, "arc")?;
    let radius = raw.radius.ok_or(AnnotationError::MissingAttribute {
        op: "arc",
        attribute: "radius",
    })?;
    let start_angle_rad = raw
        .start_angle_rad
        .ok_or(AnnotationError::MissingAttribute {
            op: "arc",
            attribute: "start_angle_rad",
        })?;
    let end_angle_rad = raw.end_angle_rad.ok_or(AnnotationError::MissingAttribute {
        op: "arc",
        attribute: "end_angle_rad",
    })?;
    ArcGeometry::new(center, radius, start_angle_rad, end_angle_rad)
}

fn validate_raw_ink(raw: RawInkStroke) -> Result<InkStroke, AnnotationError> {
    let raw_points = raw.points.ok_or(AnnotationError::MissingAttribute {
        op: "ink",
        attribute: "points",
    })?;
    let raw_phase = raw.phase.ok_or(AnnotationError::MissingAttribute {
        op: "ink",
        attribute: "phase",
    })?;
    let phase = InkPhase::parse(&raw_phase)?;
    let mut points = Vec::with_capacity(raw_points.len());
    for pt in raw_points {
        points.push(validate_raw_point(pt, "ink")?);
    }
    InkStroke::new(points, phase)
}

fn validate_raw_fill(raw: RawFillStyle) -> Result<FillStyle, AnnotationError> {
    let raw_color = raw.color.ok_or(AnnotationError::MissingAttribute {
        op: "fill",
        attribute: "color",
    })?;
    let color = RgbaColor::parse_hex(&raw_color)?;
    Ok(FillStyle::new(color))
}

fn validate_raw_stroke(raw: RawStrokeStyle) -> Result<StrokeStyle, AnnotationError> {
    let raw_color = raw.color.ok_or(AnnotationError::MissingAttribute {
        op: "stroke",
        attribute: "color",
    })?;
    let color = RgbaColor::parse_hex(&raw_color)?;
    let width_pt = raw.width_pt.ok_or(AnnotationError::MissingAttribute {
        op: "stroke",
        attribute: "width_pt",
    })?;
    StrokeStyle::new(color, width_pt)
}

fn validate_raw_text_style(raw: RawTextStyle) -> Result<TextStyle, AnnotationError> {
    let raw_variant = raw.variant.ok_or(AnnotationError::MissingAttribute {
        op: "text_style",
        attribute: "variant",
    })?;
    let variant = TextStyleVariant::parse(&raw_variant)?;
    let emphasis = match raw.emphasis {
        Some(e) => Some(TextEmphasis::parse(&e)?),
        None => None,
    };
    TextStyle::new(variant, raw.font_family, emphasis)
}

fn set_once<T, M: de::Error>(slot: &mut Option<T>, value: T, field: &'static str) -> Result<(), M> {
    if slot.is_some() {
        return Err(de::Error::custom(format!("duplicate field {field:?}")));
    }
    *slot = Some(value);
    Ok(())
}

struct RawCanvasScope {
    canvas_id: Option<String>,
    display_id: Option<u32>,
}

impl<'de> Deserialize<'de> for RawCanvasScope {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct CanvasVisitor;
        impl<'de> Visitor<'de> for CanvasVisitor {
            type Value = RawCanvasScope;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a canvas scope object")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut canvas_id = None;
                let mut display_id = None;
                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "canvas_id" => set_once(&mut canvas_id, map.next_value()?, "canvas_id")?,
                        "display_id" => set_once(&mut display_id, map.next_value()?, "display_id")?,
                        other => {
                            return Err(de::Error::custom(format!(
                                "unexpected field {other:?} in canvas"
                            )));
                        }
                    }
                }
                Ok(RawCanvasScope {
                    canvas_id,
                    display_id,
                })
            }
        }
        deserializer.deserialize_map(CanvasVisitor)
    }
}

struct RawPoint2D {
    x: Option<f64>,
    y: Option<f64>,
}

impl<'de> Deserialize<'de> for RawPoint2D {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct PointVisitor;
        impl<'de> Visitor<'de> for PointVisitor {
            type Value = RawPoint2D;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a 2D point object")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut x = None;
                let mut y = None;
                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "x" => set_once(&mut x, map.next_value()?, "x")?,
                        "y" => set_once(&mut y, map.next_value()?, "y")?,
                        other => {
                            return Err(de::Error::custom(format!(
                                "unexpected field {other:?} in point"
                            )));
                        }
                    }
                }
                Ok(RawPoint2D { x, y })
            }
        }
        deserializer.deserialize_map(PointVisitor)
    }
}

struct RawRect2D {
    x: Option<f64>,
    y: Option<f64>,
    width: Option<f64>,
    height: Option<f64>,
}

impl<'de> Deserialize<'de> for RawRect2D {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct RectVisitor;
        impl<'de> Visitor<'de> for RectVisitor {
            type Value = RawRect2D;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a 2D rectangle object")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut x = None;
                let mut y = None;
                let mut width = None;
                let mut height = None;
                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "x" => set_once(&mut x, map.next_value()?, "x")?,
                        "y" => set_once(&mut y, map.next_value()?, "y")?,
                        "width" => set_once(&mut width, map.next_value()?, "width")?,
                        "height" => set_once(&mut height, map.next_value()?, "height")?,
                        other => {
                            return Err(de::Error::custom(format!(
                                "unexpected field {other:?} in rect"
                            )));
                        }
                    }
                }
                Ok(RawRect2D {
                    x,
                    y,
                    width,
                    height,
                })
            }
        }
        deserializer.deserialize_map(RectVisitor)
    }
}

struct RawArcGeometry {
    center: Option<RawPoint2D>,
    radius: Option<f64>,
    start_angle_rad: Option<f64>,
    end_angle_rad: Option<f64>,
}

impl<'de> Deserialize<'de> for RawArcGeometry {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct ArcVisitor;
        impl<'de> Visitor<'de> for ArcVisitor {
            type Value = RawArcGeometry;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("an arc geometry object")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut center = None;
                let mut radius = None;
                let mut start_angle_rad = None;
                let mut end_angle_rad = None;
                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "center" => set_once(&mut center, map.next_value()?, "center")?,
                        "radius" => set_once(&mut radius, map.next_value()?, "radius")?,
                        "start_angle_rad" => {
                            set_once(&mut start_angle_rad, map.next_value()?, "start_angle_rad")?
                        }
                        "end_angle_rad" => {
                            set_once(&mut end_angle_rad, map.next_value()?, "end_angle_rad")?
                        }
                        other => {
                            return Err(de::Error::custom(format!(
                                "unexpected field {other:?} in arc"
                            )));
                        }
                    }
                }
                Ok(RawArcGeometry {
                    center,
                    radius,
                    start_angle_rad,
                    end_angle_rad,
                })
            }
        }
        deserializer.deserialize_map(ArcVisitor)
    }
}

struct RawInkStroke {
    points: Option<Vec<RawPoint2D>>,
    phase: Option<String>,
}

impl<'de> Deserialize<'de> for RawInkStroke {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct InkVisitor;
        impl<'de> Visitor<'de> for InkVisitor {
            type Value = RawInkStroke;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("an ink stroke object")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut points = None;
                let mut phase = None;
                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "points" => set_once(&mut points, map.next_value()?, "points")?,
                        "phase" => set_once(&mut phase, map.next_value()?, "phase")?,
                        other => {
                            return Err(de::Error::custom(format!(
                                "unexpected field {other:?} in ink"
                            )));
                        }
                    }
                }
                Ok(RawInkStroke { points, phase })
            }
        }
        deserializer.deserialize_map(InkVisitor)
    }
}

struct RawFillStyle {
    color: Option<String>,
}

impl<'de> Deserialize<'de> for RawFillStyle {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct FillVisitor;
        impl<'de> Visitor<'de> for FillVisitor {
            type Value = RawFillStyle;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a fill style object")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut color = None;
                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "color" => set_once(&mut color, map.next_value()?, "color")?,
                        other => {
                            return Err(de::Error::custom(format!(
                                "unexpected field {other:?} in fill"
                            )));
                        }
                    }
                }
                Ok(RawFillStyle { color })
            }
        }
        deserializer.deserialize_map(FillVisitor)
    }
}

struct RawStrokeStyle {
    color: Option<String>,
    width_pt: Option<f64>,
}

impl<'de> Deserialize<'de> for RawStrokeStyle {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct StrokeVisitor;
        impl<'de> Visitor<'de> for StrokeVisitor {
            type Value = RawStrokeStyle;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a stroke style object")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut color = None;
                let mut width_pt = None;
                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "color" => set_once(&mut color, map.next_value()?, "color")?,
                        "width_pt" => set_once(&mut width_pt, map.next_value()?, "width_pt")?,
                        other => {
                            return Err(de::Error::custom(format!(
                                "unexpected field {other:?} in stroke"
                            )));
                        }
                    }
                }
                Ok(RawStrokeStyle { color, width_pt })
            }
        }
        deserializer.deserialize_map(StrokeVisitor)
    }
}

struct RawTextStyle {
    variant: Option<String>,
    font_family: Option<String>,
    emphasis: Option<String>,
}

impl<'de> Deserialize<'de> for RawTextStyle {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct TextStyleVisitor;
        impl<'de> Visitor<'de> for TextStyleVisitor {
            type Value = RawTextStyle;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a text style object")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut variant = None;
                let mut font_family: Option<Option<String>> = None;
                let mut emphasis: Option<Option<String>> = None;
                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "variant" => set_once(&mut variant, map.next_value()?, "variant")?,
                        "font_family" => {
                            set_once(&mut font_family, map.next_value()?, "font_family")?
                        }
                        "emphasis" => set_once(&mut emphasis, map.next_value()?, "emphasis")?,
                        other => {
                            return Err(de::Error::custom(format!(
                                "unexpected field {other:?} in text_style"
                            )));
                        }
                    }
                }
                Ok(RawTextStyle {
                    variant,
                    font_family: font_family.flatten(),
                    emphasis: emphasis.flatten(),
                })
            }
        }
        deserializer.deserialize_map(TextStyleVisitor)
    }
}

struct RawAnnotationOp {
    schema: Option<String>,
    canvas: Option<RawCanvasScope>,
    op: Option<String>,
    item_id: Option<String>,
    text: Option<String>,
    anchor: Option<RawPoint2D>,
    text_style: Option<RawTextStyle>,
    color: Option<String>,
    background: Option<RawFillStyle>,
    rect: Option<RawRect2D>,
    arc: Option<RawArcGeometry>,
    ink: Option<RawInkStroke>,
    fill: Option<RawFillStyle>,
    stroke: Option<RawStrokeStyle>,
}

impl<'de> Deserialize<'de> for RawAnnotationOp {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct OpVisitor;
        impl<'de> Visitor<'de> for OpVisitor {
            type Value = RawAnnotationOp;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("a footwork.annotation/1 JSON object")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                let mut schema = None;
                let mut canvas = None;
                let mut op = None;
                let mut item_id = None;
                let mut text = None;
                let mut anchor = None;
                let mut text_style = None;
                let mut color = None;
                let mut background: Option<Option<RawFillStyle>> = None;
                let mut rect = None;
                let mut arc = None;
                let mut ink = None;
                let mut fill: Option<Option<RawFillStyle>> = None;
                let mut stroke: Option<Option<RawStrokeStyle>> = None;

                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "schema" => set_once(&mut schema, map.next_value()?, "schema")?,
                        "canvas" => set_once(&mut canvas, map.next_value()?, "canvas")?,
                        "op" => set_once(&mut op, map.next_value()?, "op")?,
                        "item_id" => set_once(&mut item_id, map.next_value()?, "item_id")?,
                        "text" => set_once(&mut text, map.next_value()?, "text")?,
                        "anchor" => set_once(&mut anchor, map.next_value()?, "anchor")?,
                        "text_style" => set_once(&mut text_style, map.next_value()?, "text_style")?,
                        "color" => set_once(&mut color, map.next_value()?, "color")?,
                        "background" => set_once(&mut background, map.next_value()?, "background")?,
                        "rect" => set_once(&mut rect, map.next_value()?, "rect")?,
                        "arc" => set_once(&mut arc, map.next_value()?, "arc")?,
                        "ink" => set_once(&mut ink, map.next_value()?, "ink")?,
                        "fill" => set_once(&mut fill, map.next_value()?, "fill")?,
                        "stroke" => set_once(&mut stroke, map.next_value()?, "stroke")?,
                        other => {
                            return Err(de::Error::custom(format!(
                                "unexpected field {other:?} in annotation"
                            )));
                        }
                    }
                }

                Ok(RawAnnotationOp {
                    schema,
                    canvas,
                    op,
                    item_id,
                    text,
                    anchor,
                    text_style,
                    color,
                    background: background.flatten(),
                    rect,
                    arc,
                    ink,
                    fill: fill.flatten(),
                    stroke: stroke.flatten(),
                })
            }
        }
        deserializer.deserialize_map(OpVisitor)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn standalone_annotations_color_and_style_separation() {
        for bad in ["title1", "headline", "bold", "red", "#fff", "112233", ""] {
            assert!(matches!(
                RgbaColor::parse_hex(bad),
                Err(AnnotationError::InvalidColor(_))
            ));
        }

        let translucent = RgbaColor::parse_hex("#1e90ff80").expect("valid hex rgba");
        assert!(translucent.is_translucent());
        assert_eq!(translucent.r(), 0x1e);
        assert_eq!(translucent.g(), 0x90);
        assert_eq!(translucent.b(), 0xff);

        let style = TextStyle::new(
            TextStyleVariant::Title1,
            Some("Inter".to_string()),
            Some(TextEmphasis::Bold),
        )
        .expect("valid text style");
        assert_eq!(style.variant(), TextStyleVariant::Title1);
        assert!(matches!(
            TextStyleVariant::parse("headline"),
            Err(AnnotationError::InvalidTextStyle(_))
        ));
    }

    #[test]
    fn standalone_annotations_scoped_canvas_and_zero_input_render() {
        let mut c1 =
            AnnotationCanvas::new(CanvasScope::new("canvas-a", 1).expect("scope")).expect("canvas");
        let mut c2 =
            AnnotationCanvas::new(CanvasScope::new("canvas-b", 2).expect("scope")).expect("canvas");

        let label = AnnotationItem::label(
            "shared-id",
            "Callout",
            Point2D::new(24.0, 40.0).expect("point"),
            TextStyle::new(TextStyleVariant::Title1, None, None).expect("style"),
            RgbaColor::parse_hex("#112233").expect("color"),
            Some(FillStyle::from_rgba(0, 0, 0, 0.35).expect("fill")),
        )
        .expect("label");

        let id1 = c1.add_item(label.clone()).expect("canvas a insert");
        let id2 = c2.add_item(label).expect("canvas b insert");
        assert_ne!(id1, id2);
        assert_eq!(id1.item_id(), id2.item_id());

        let mut renderer = OverlayRenderer::new();
        let receipt = renderer.render_canvases(&[&c1, &c2]).expect("render");
        assert_eq!(receipt.schema(), ANNOTATION_SCHEMA_V1);
        assert_eq!(receipt.rendered_item_count(), 2);
        assert_eq!(receipt.desktop_input_count(), 0);
        assert!(!receipt.produces_desktop_input());
    }

    #[test]
    fn standalone_annotations_reject_partial_ink_and_withdraw_shortcuts() {
        let mut canvas =
            AnnotationCanvas::new(CanvasScope::new("main", 1).expect("scope")).expect("canvas");
        let stroke_style =
            StrokeStyle::new(RgbaColor::parse_hex("#ff5500").expect("color"), 2.0).expect("style");
        let partial = InkStroke::new(
            vec![Point2D::new(10.0, 20.0).expect("pt")],
            InkPhase::Update,
        )
        .expect("ink");
        let item = AnnotationItem::ink("ink-1", partial, stroke_style).expect("item");
        assert!(matches!(
            canvas.add_item(item),
            Err(AnnotationError::IncompleteInkStroke {
                phase: InkPhase::Update
            })
        ));
        assert!(canvas.is_empty());

        let mut shortcuts = HostShortcutRegistry::new();
        shortcuts
            .register(
                ShortcutBinding::new("toggle", "Cmd+Shift+A", ShortcutAction::TogglePresentation)
                    .expect("binding"),
            )
            .expect("register");
        let withdrawal = shortcuts.on_helper_lost("helper terminated");
        assert!(!withdrawal.helper_available());
        assert!(!withdrawal.local_operations_affected());
        assert_eq!(withdrawal.retired_shortcut_ids(), &["toggle"]);
        assert!(!shortcuts.helper_available());
        assert_eq!(shortcuts.active_count(), 0);
    }
}
