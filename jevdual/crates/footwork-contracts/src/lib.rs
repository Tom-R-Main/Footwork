//! Plain Rust contract types and strict decoders for Footwork CLI envelopes.
//!
//! This crate decodes raw JSON bytes produced by the Footwork CLI without
//! Python linkage or dynamic `serde_json::Value` trees, preserving absent
//! projections as `Ok(None)` and rejecting contradictory evidence.

mod action;

pub use crate::action::{
    ACTION_SCHEMA_V1, ActionOp, ActionResult, DecodeError, ENVELOPE_SCHEMA_V1, Effect, Phase,
    decode_action,
};
