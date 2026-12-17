//! Verify an exported four-file Footwork take proof directory offline.
//!
//! Usage:
//!   verify_take_proof <export_dir> [--media <p> --capture <p> --frames <p>] [--allow-non-private]
//!
//! Prints a single safe JSON summary object to stdout on success, or
//! `error: <kind>` to stderr on failure. No untrusted text, paths, or
//! opaque identifiers are emitted.

use std::env;
use std::ffi::OsString;
use std::path::PathBuf;
use std::process::ExitCode;

use footwork_contracts::{ExternalRecorderFiles, ProofVerifyOptions, verify_take_proof};

struct CliArgs {
    export_dir: PathBuf,
    options: ProofVerifyOptions,
}

fn parse_args() -> Result<CliArgs, &'static str> {
    let mut args = env::args_os().skip(1);
    let mut export_dir: Option<PathBuf> = None;
    let mut media: Option<PathBuf> = None;
    let mut capture: Option<PathBuf> = None;
    let mut frames: Option<PathBuf> = None;
    let mut require_private_permissions = true;

    while let Some(arg) = args.next() {
        match arg.to_str() {
            Some("--allow-non-private") => {
                require_private_permissions = false;
            }
            Some("--media") => {
                let val = next_path(&mut args, &media)?;
                media = Some(val);
            }
            Some("--capture") => {
                let val = next_path(&mut args, &capture)?;
                capture = Some(val);
            }
            Some("--frames") => {
                let val = next_path(&mut args, &frames)?;
                frames = Some(val);
            }
            Some(flag) if flag.starts_with('-') => {
                return Err("invalid_args");
            }
            _ => {
                if export_dir.is_some() {
                    return Err("invalid_args");
                }
                export_dir = Some(PathBuf::from(arg));
            }
        }
    }

    let Some(export_dir) = export_dir else {
        return Err("invalid_args");
    };

    let external_recorder = match (media, capture, frames) {
        (Some(media), Some(capture), Some(frames)) => Some(ExternalRecorderFiles {
            media,
            capture,
            frames,
        }),
        (None, None, None) => None,
        _ => return Err("invalid_args"),
    };

    Ok(CliArgs {
        export_dir,
        options: ProofVerifyOptions {
            require_private_permissions,
            external_recorder,
        },
    })
}

fn next_path(
    args: &mut impl Iterator<Item = OsString>,
    slot: &Option<PathBuf>,
) -> Result<PathBuf, &'static str> {
    if slot.is_some() {
        return Err("invalid_args");
    }
    args.next().map(PathBuf::from).ok_or("invalid_args")
}

fn main() -> ExitCode {
    let cli = match parse_args() {
        Ok(cli) => cli,
        Err(kind) => {
            eprintln!("error: {kind}");
            return ExitCode::FAILURE;
        }
    };

    match verify_take_proof(&cli.export_dir, &cli.options) {
        Ok(verified) => {
            let summary = serde_json::json!({
                "status": "verified",
                "structural_only": verified.structural_only,
                "clock": verified.clock,
                "window_id": verified.window_id,
                "take_start_ns": verified.take_start_ns,
                "take_end_ns": verified.take_end_ns,
                "action_count": verified.action_count,
                "interrupted_action_count": verified.interrupted_action_count,
                "gesture_count": verified.gesture_count,
                "unassessed_gesture_count": verified.unassessed_gesture_count,
                "session_line_count": verified.session_line_count,
                "event_line_count": verified.event_line_count,
                "external_recorder_verified": verified.external_recorder_verified,
            });
            println!("{summary}");
            ExitCode::SUCCESS
        }
        Err(err) => {
            eprintln!("error: {}", err.kind());
            ExitCode::FAILURE
        }
    }
}
