//! Standalone offline verifier for exported four-file Footwork take proof bundles.
//!
//! Usage:
//!   footwork-verify <EXPORT_DIR> [--media <P> --capture <P> --frames <P>] [--allow-non-private]
//!
//! Exit codes:
//!   0  Proof verified structurally (`structural_only: true`); verdict JSON printed to stdout.
//!   4  Proof invalid or tampered; safe verdict JSON printed to stdout and `error: <kind>` to stderr.
//!   2  Invalid CLI arguments; concise diagnostic printed to stderr.

#![forbid(unsafe_code)]

use std::env;
use std::ffi::OsString;
use std::path::PathBuf;
use std::process::ExitCode;

use footwork_contracts::{
    ExternalRecorderFiles, PROOF_VERDICT_SCHEMA_V1, ProofVerifyOptions, verify_take_proof,
};

const BACKEND_NAME: &str = "rust_standalone";
const EXIT_BAD_ARGS: u8 = 2;
const EXIT_PROOF_INVALID: u8 = 4;

enum ParseAction {
    Run(CliArgs),
    Help,
    Version,
}

struct CliArgs {
    export_dir: PathBuf,
    options: ProofVerifyOptions,
}

fn print_usage() {
    println!(
        "Usage: footwork-verify <EXPORT_DIR> [--media <P> --capture <P> --frames <P>] [--allow-non-private]\n\
         \n\
         Standalone offline take-proof verifier (structural_only=true; zero Python linkage).\n\
         \n\
         Options:\n\
           --media <PATH>         Finalized external media file\n\
           --capture <PATH>       External capture metadata JSON file\n\
           --frames <PATH>        External frame timestamps JSON file\n\
           --allow-non-private    Skip Unix 0700/0600 private-permission checks\n\
           -h, --help             Print this help text and exit 0\n\
           -V, --version          Print version and exit 0"
    );
}

fn parse_args() -> Result<ParseAction, &'static str> {
    let mut args = env::args_os().skip(1);
    let mut export_dir: Option<PathBuf> = None;
    let mut media: Option<PathBuf> = None;
    let mut capture: Option<PathBuf> = None;
    let mut frames: Option<PathBuf> = None;
    let mut require_private_permissions = true;
    let mut positional_only = false;

    while let Some(arg) = args.next() {
        if positional_only {
            if export_dir.is_some() {
                return Err("unexpected extra positional argument");
            }
            export_dir = Some(PathBuf::from(arg));
            continue;
        }
        match arg.to_str() {
            Some("-h" | "--help") => return Ok(ParseAction::Help),
            Some("-V" | "--version") => return Ok(ParseAction::Version),
            Some("--") => {
                positional_only = true;
            }
            Some("--allow-non-private") => {
                require_private_permissions = false;
            }
            Some("--media") => {
                media = Some(next_path(&mut args, &media)?);
            }
            Some("--capture") => {
                capture = Some(next_path(&mut args, &capture)?);
            }
            Some("--frames") => {
                frames = Some(next_path(&mut args, &frames)?);
            }
            Some(flag) if flag.starts_with('-') => {
                return Err("unknown option");
            }
            _ => {
                if export_dir.is_some() {
                    return Err("unexpected extra positional argument");
                }
                export_dir = Some(PathBuf::from(arg));
            }
        }
    }

    let Some(export_dir) = export_dir else {
        return Err("missing required <EXPORT_DIR>");
    };

    let external_recorder = match (media, capture, frames) {
        (Some(media), Some(capture), Some(frames)) => Some(ExternalRecorderFiles {
            media,
            capture,
            frames,
        }),
        (None, None, None) => None,
        _ => return Err("--media, --capture, and --frames must be supplied together"),
    };

    Ok(ParseAction::Run(CliArgs {
        export_dir,
        options: ProofVerifyOptions {
            require_private_permissions,
            external_recorder,
        },
    }))
}

fn next_path(
    args: &mut impl Iterator<Item = OsString>,
    slot: &Option<PathBuf>,
) -> Result<PathBuf, &'static str> {
    if slot.is_some() {
        return Err("duplicate option");
    }
    let val = args.next().ok_or("missing option value")?;
    if val.is_empty() {
        return Err("empty path argument");
    }
    Ok(PathBuf::from(val))
}

fn main() -> ExitCode {
    let cli = match parse_args() {
        Ok(ParseAction::Help) => {
            print_usage();
            return ExitCode::SUCCESS;
        }
        Ok(ParseAction::Version) => {
            println!("footwork-verify {}", env!("CARGO_PKG_VERSION"));
            return ExitCode::SUCCESS;
        }
        Ok(ParseAction::Run(cli)) => cli,
        Err(reason) => {
            eprintln!("error: invalid_args: {reason}");
            return ExitCode::from(EXIT_BAD_ARGS);
        }
    };

    match verify_take_proof(&cli.export_dir, &cli.options) {
        Ok(verified) => {
            let verdict = serde_json::json!({
                "schema": PROOF_VERDICT_SCHEMA_V1,
                "valid": true,
                "structural_only": verified.structural_only,
                "backend": BACKEND_NAME,
                "take_id": verified.take_id,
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
                "hashes": {
                    "media_sha256": verified.hashes.media_sha256,
                    "capture_sha256": verified.hashes.capture_sha256,
                    "frames_sha256": verified.hashes.frames_sha256,
                    "session_sha256": verified.hashes.session_sha256,
                    "gestures_sha256": verified.hashes.gestures_sha256,
                    "events_sha256": verified.hashes.events_sha256,
                },
            });
            println!("{verdict}");
            ExitCode::SUCCESS
        }
        Err(err) => {
            let kind = err.kind();
            let verdict = serde_json::json!({
                "schema": PROOF_VERDICT_SCHEMA_V1,
                "valid": false,
                "structural_only": true,
                "backend": BACKEND_NAME,
                "error_kind": kind,
            });
            println!("{verdict}");
            eprintln!("error: {kind}");
            ExitCode::from(EXIT_PROOF_INVALID)
        }
    }
}
