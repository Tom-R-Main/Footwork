//! Read one Footwork CLI JSON v1 envelope from stdin and print a safe typed summary.
//!
//! Output is a single JSON object on stdout containing only typed summary fields
//! (`status`, and when supported: `phase`, `dispatched`, `effect`, `may_have_dispatched`).
//! No input text, diagnostics, raw unknown strings, or opaque identifiers are emitted.

use std::io::{self, Read};
use std::process::ExitCode;

use footwork_contracts::{Effect, decode_action};

fn safe_effect_label(effect: &Effect) -> &'static str {
    match effect {
        Effect::Confirmed => "confirmed",
        Effect::Partial => "partial",
        Effect::Unverifiable => "unverifiable",
        Effect::SuspectedNoop => "suspected_noop",
        Effect::Refused => "refused",
        Effect::Unknown(_) => "unknown",
    }
}

fn main() -> ExitCode {
    let mut input = Vec::new();
    if io::stdin().read_to_end(&mut input).is_err() {
        eprintln!("error: stdin_io");
        return ExitCode::FAILURE;
    }

    let summary = match decode_action(&input) {
        Ok(Some(action)) => serde_json::json!({
            "status": "supported",
            "phase": action.phase().as_str(),
            "dispatched": action.dispatched(),
            "effect": action.effect().map(safe_effect_label),
            "may_have_dispatched": action.may_have_dispatched()
        }),
        Ok(None) => serde_json::json!({"status": "unsupported"}),
        Err(err) => {
            eprintln!("error: {}", err.kind());
            return ExitCode::FAILURE;
        }
    };
    println!("{summary}");
    ExitCode::SUCCESS
}
