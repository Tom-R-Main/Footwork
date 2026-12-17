//! Production Rust CLI wrapper over `footwork-client` and offline `verify_take_proof`.
//!
//! Delegates all desktop coordination, policy checks, input dispatch, and session
//! persistence to the installed Footwork CLI while emitting compact structured JSON
//! on stdout with meaningful exit codes:
//!   0  Success (`Resolved` / `Replayed` action, `Ready` preflight, valid proof)
//!   4  Structured refusal (`Phase::Refused`), blocked preflight, or invalid proof
//!   6  Pending / unconfirmed action (`Phase::Pending`)
//!   2  Bad CLI arguments
//!   1  Client, transport, capability, or protocol error

#![forbid(unsafe_code)]

use std::env;
use std::ffi::OsString;
use std::path::PathBuf;
use std::process::ExitCode;
use std::time::Duration;

use footwork_client::{
    ActionOp, ActionRequest, ActionResult, ActionTarget, Capabilities, ClientConfig, ClientError,
    ControlStatus, DoneOutput, DoneRequest, Effect, ExportTakeRequest, ExternalRecorderFiles,
    FootworkClient, Observation, PROOF_VERDICT_SCHEMA_V1, Phase, PreflightOutcome,
    ProofVerifyOptions, ScrollDirection, SessionBinding, SessionHandle, SessionStatus,
    SessionStatusKind, StartMode, StartSessionOutput, StartSessionRequest, StatusQuery, StopAck,
    SubmitOutcome, TakeBoundary, TakeExportOutput, VerifiedTakeProof, verify_take_proof,
};
use serde_json::{Value, json};

const EXIT_CLIENT_ERROR: u8 = 1;
const EXIT_BAD_ARGS: u8 = 2;
const EXIT_REFUSED: u8 = 4;
const EXIT_PENDING: u8 = 6;
const STANDALONE_BACKEND: &str = "rust_standalone";

#[derive(Default)]
struct GlobalOpts {
    footwork: Option<PathBuf>,
    prefix_args: Vec<OsString>,
    session: Option<PathBuf>,
    durable: bool,
    timeout_ms: Option<u64>,
}

impl GlobalOpts {
    fn build_client(&self) -> Result<FootworkClient, CliFail> {
        let mut cfg = match &self.footwork {
            Some(exe) => ClientConfig::new(exe),
            None => ClientConfig::discover(),
        };
        if !self.prefix_args.is_empty() {
            cfg = cfg.with_base_args(self.prefix_args.clone());
        }
        if let Some(ms) = self.timeout_ms {
            cfg = cfg.with_timeout(Duration::from_millis(ms));
        }
        FootworkClient::new(cfg).map_err(CliFail::Client)
    }

    fn require_session(&self) -> Result<PathBuf, CliFail> {
        self.session
            .clone()
            .ok_or(CliFail::BadArgs("missing required --session <DIR>"))
    }

    fn attach(&self) -> Result<SessionHandle, CliFail> {
        let session = self.require_session()?;
        let client = self.build_client()?;
        let binding = if self.durable {
            SessionBinding::durable(session)
        } else {
            SessionBinding::ordinary(session)
        };
        client.attach(binding).map_err(CliFail::Client)
    }
}

enum CliFail {
    BadArgs(&'static str),
    Client(ClientError),
}

struct CmdResult {
    exit_code: u8,
    payload: Value,
    stderr_note: Option<String>,
}

impl CmdResult {
    fn ok(payload: Value) -> Self {
        Self {
            exit_code: 0,
            payload,
            stderr_note: None,
        }
    }
}

fn print_usage() {
    println!(
        "Usage: footwork-ctl [GLOBAL OPTIONS] <SUBCOMMAND> [ARGS...]\n\
         \n\
         Global options:\n\
           --footwork <EXE>      Footwork CLI executable (default: $FOOTWORK_BIN or `footwork`)\n\
           --prefix-arg <ARG>    Prefix argument passed before Footwork CLI flags (repeatable)\n\
           --session <DIR>       Session directory for session-scoped subcommands\n\
           --durable             Attach session binding in durable authority mode\n\
           --timeout-ms <MS>     Subprocess command deadline in milliseconds\n\
           -h, --help            Print help and exit 0\n\
           -V, --version         Print version and exit 0\n\
         \n\
         Subcommands:\n\
           capabilities\n\
           start <TASK> [--app <APP> | --browser [--url <URL>]] [--pid <PID>] [--window <T> | --window-id <W>]\n\
                        [--mode <M>] [--film] [--profile <P>] [--timeline] [--authority <PATH>]\n\
           look [--no-screenshot] [--menu-bar] [--text <CHARS>]\n\
           preflight --plan <PATH>\n\
           click <TARGET> --snapshot-id <SNAP> --request-id <ID> [--token <T>] [--no-judge] [--settle <S>]\n\
           type <TARGET> <TEXT> --snapshot-id <SNAP> --request-id <ID> [--token <T>] [--no-judge] [--settle <S>]\n\
           append <TARGET> <TEXT> --snapshot-id <SNAP> --request-id <ID> [--token <T>] [--no-judge] [--settle <S>]\n\
           scroll <DIR_OR_TARGET> [--target <T>] --snapshot-id <SNAP> --request-id <ID> [--token <T>] [--no-judge]\n\
           enter <TARGET> --snapshot-id <SNAP> --request-id <ID> [--token <T>] [--no-judge]\n\
           hover <TARGET> --snapshot-id <SNAP> --request-id <ID> [--token <T>] [--no-judge]\n\
           drag <SRC> <DST> --snapshot-id <SNAP> --request-id <ID> [--token <T>] [--no-judge]\n\
           key <KEYS...> --snapshot-id <SNAP> --request-id <ID> [--token <T>] [--no-judge]\n\
           hotkey <KEYS...> --snapshot-id <SNAP> --request-id <ID> [--token <T>] [--no-judge]\n\
           menu <PATH...> --snapshot-id <SNAP> --request-id <ID> [--token <T>] [--no-judge]\n\
           navigate <URL> --snapshot-id <SNAP> --request-id <ID> [--token <T>] [--no-judge]\n\
           status [--operation <ID>] [--reconcile]\n\
           stop [--operation <ID>]\n\
           done [ANSWER] [--no-judge] [--context-from <DIR>]\n\
           control-status\n\
           take-begin\n\
           take-end\n\
           take-export --media <P> --capture <P> --frames <P> --output <DIR>\n\
           take-verify <EXPORT_DIR> [--media <P> --capture <P> --frames <P>] [--allow-non-private]"
    );
}

fn next_os(args: &mut impl Iterator<Item = OsString>) -> Result<OsString, CliFail> {
    args.next()
        .ok_or(CliFail::BadArgs("missing value for option"))
}

fn next_str(args: &mut impl Iterator<Item = OsString>) -> Result<String, CliFail> {
    next_os(args)?
        .into_string()
        .map_err(|_| CliFail::BadArgs("non-UTF-8 option value"))
}

fn next_path(args: &mut impl Iterator<Item = OsString>) -> Result<PathBuf, CliFail> {
    let val = next_os(args)?;
    if val.is_empty() {
        return Err(CliFail::BadArgs("empty path option value"));
    }
    Ok(PathBuf::from(val))
}

fn parse_global_flag(
    flag: &str,
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<bool, CliFail> {
    match flag {
        "--footwork" => {
            global.footwork = Some(next_path(args)?);
            Ok(true)
        }
        "--prefix-arg" => {
            global.prefix_args.push(next_os(args)?);
            Ok(true)
        }
        "--session" => {
            global.session = Some(next_path(args)?);
            Ok(true)
        }
        "--durable" => {
            global.durable = true;
            Ok(true)
        }
        "--timeout-ms" => {
            let raw = next_str(args)?;
            let ms = raw
                .parse::<u64>()
                .map_err(|_| CliFail::BadArgs("invalid --timeout-ms integer"))?;
            if ms == 0 {
                return Err(CliFail::BadArgs("--timeout-ms must be positive"));
            }
            global.timeout_ms = Some(ms);
            Ok(true)
        }
        _ => Ok(false),
    }
}

fn parse_action_target(raw: &str) -> Result<ActionTarget, CliFail> {
    if let Some(id_str) = raw.strip_prefix("id:") {
        let id = id_str
            .parse::<i64>()
            .map_err(|_| CliFail::BadArgs("invalid integer id: target"))?;
        return Ok(ActionTarget::ElementId(id));
    }
    if let Some(label) = raw.strip_prefix("label:") {
        return Ok(ActionTarget::Label(label.to_owned()));
    }
    if let Ok(id) = raw.parse::<i64>() {
        return Ok(ActionTarget::ElementId(id));
    }
    Ok(ActionTarget::Label(raw.to_owned()))
}

#[derive(Default)]
struct CommonActionFlags {
    snapshot_id: Option<String>,
    request_id: Option<String>,
    durable_token: Option<String>,
    no_judge: bool,
    settle_s: Option<f64>,
    authorize: Vec<String>,
    once_only: bool,
    scroll_target_flag: Option<String>,
}

fn parse_action_args(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
    allow_target_flag: bool,
) -> Result<(CommonActionFlags, Vec<String>), CliFail> {
    let mut flags = CommonActionFlags::default();
    let mut positionals = Vec::new();
    let mut positional_only = false;

    while let Some(arg) = args.next() {
        if positional_only {
            let s = arg
                .into_string()
                .map_err(|_| CliFail::BadArgs("non-UTF-8 positional argument"))?;
            positionals.push(s);
            continue;
        }
        if let Some(tok) = arg.to_str() {
            if tok == "--" {
                positional_only = true;
                continue;
            }
            if parse_global_flag(tok, args, global)? {
                continue;
            }
            match tok {
                "--snapshot-id" => {
                    flags.snapshot_id = Some(next_str(args)?);
                    continue;
                }
                "--request-id" => {
                    flags.request_id = Some(next_str(args)?);
                    continue;
                }
                "--token" => {
                    flags.durable_token = Some(next_str(args)?);
                    continue;
                }
                "--no-judge" => {
                    flags.no_judge = true;
                    continue;
                }
                "--settle" => {
                    let raw = next_str(args)?;
                    let val = raw
                        .parse::<f64>()
                        .map_err(|_| CliFail::BadArgs("invalid --settle number"))?;
                    flags.settle_s = Some(val);
                    continue;
                }
                "--authorize" => {
                    let raw = next_str(args)?;
                    for item in raw.split(',') {
                        flags.authorize.push(item.to_owned());
                    }
                    continue;
                }
                "--once-only" => {
                    flags.once_only = true;
                    continue;
                }
                "--target" if allow_target_flag => {
                    flags.scroll_target_flag = Some(next_str(args)?);
                    continue;
                }
                _ if tok.starts_with('-') => {
                    return Err(CliFail::BadArgs("unknown option for action subcommand"));
                }
                _ => {}
            }
        }
        let s = arg
            .into_string()
            .map_err(|_| CliFail::BadArgs("non-UTF-8 positional argument"))?;
        positionals.push(s);
    }

    Ok((flags, positionals))
}

fn apply_common_action_flags(
    mut req: ActionRequest,
    flags: CommonActionFlags,
) -> Result<ActionRequest, CliFail> {
    if let Some(tok) = flags.durable_token {
        req = req.with_durable_token(tok);
    }
    req = req.with_no_judge(flags.no_judge);
    if let Some(settle_s) = flags.settle_s {
        req = req.with_settle_s(settle_s);
    }
    if !flags.authorize.is_empty() {
        req = req.with_authorize(flags.authorize);
    }
    if flags.once_only {
        req = req.with_once_only(true);
    }
    Ok(req)
}

fn cmd_capabilities(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    while let Some(arg) = args.next() {
        let tok = arg
            .to_str()
            .ok_or(CliFail::BadArgs("non-UTF-8 argument for capabilities"))?;
        if !parse_global_flag(tok, args, global)? {
            return Err(CliFail::BadArgs("unexpected argument for capabilities"));
        }
    }
    let client = global.build_client()?;
    let caps = client.capabilities().map_err(CliFail::Client)?;
    Ok(CmdResult::ok(capabilities_json(&caps)))
}

fn cmd_start(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    let mut task: Option<String> = None;
    let mut app: Option<String> = None;
    let mut browser = false;
    let mut url: Option<String> = None;
    let mut pid: Option<u32> = None;
    let mut window: Option<String> = None;
    let mut window_id: Option<i64> = None;
    let mut mode: Option<StartMode> = None;
    let mut filmed = false;
    let mut profile: Option<String> = None;
    let mut timeline = false;
    let mut authority: Option<PathBuf> = None;
    let mut positional_only = false;

    while let Some(arg) = args.next() {
        if positional_only {
            if task.is_some() {
                return Err(CliFail::BadArgs("unexpected extra positional for start"));
            }
            task = Some(
                arg.into_string()
                    .map_err(|_| CliFail::BadArgs("non-UTF-8 task argument"))?,
            );
            continue;
        }
        if let Some(tok) = arg.to_str() {
            if tok == "--" {
                positional_only = true;
                continue;
            }
            if parse_global_flag(tok, args, global)? {
                continue;
            }
            match tok {
                "--app" => {
                    app = Some(next_str(args)?);
                    continue;
                }
                "--browser" => {
                    browser = true;
                    continue;
                }
                "--url" => {
                    url = Some(next_str(args)?);
                    continue;
                }
                "--pid" => {
                    let raw = next_str(args)?;
                    pid = Some(
                        raw.parse::<u32>()
                            .map_err(|_| CliFail::BadArgs("invalid --pid integer"))?,
                    );
                    continue;
                }
                "--window" => {
                    window = Some(next_str(args)?);
                    continue;
                }
                "--window-id" => {
                    let raw = next_str(args)?;
                    window_id = Some(
                        raw.parse::<i64>()
                            .map_err(|_| CliFail::BadArgs("invalid --window-id integer"))?,
                    );
                    continue;
                }
                "--mode" => {
                    let raw = next_str(args)?;
                    mode = Some(
                        StartMode::parse(&raw)
                            .ok_or(CliFail::BadArgs("unsupported --mode value"))?,
                    );
                    continue;
                }
                "--film" => {
                    filmed = true;
                    continue;
                }
                "--pointer-motion" => {
                    let raw = next_str(args)?;
                    match raw.as_str() {
                        "filmed" => filmed = true,
                        "off" => filmed = false,
                        _ => return Err(CliFail::BadArgs("invalid --pointer-motion value")),
                    }
                    continue;
                }
                "--profile" | "--performance-profile" => {
                    profile = Some(next_str(args)?);
                    continue;
                }
                "--timeline" => {
                    timeline = true;
                    continue;
                }
                "--authority" => {
                    authority = Some(next_path(args)?);
                    continue;
                }
                _ if tok.starts_with('-') => {
                    return Err(CliFail::BadArgs("unknown option for start"));
                }
                _ => {}
            }
        }
        if task.is_some() {
            return Err(CliFail::BadArgs("unexpected extra positional for start"));
        }
        task = Some(
            arg.into_string()
                .map_err(|_| CliFail::BadArgs("non-UTF-8 task argument"))?,
        );
    }

    let task = task.ok_or(CliFail::BadArgs("start requires <TASK>"))?;
    let session_dir = global.require_session()?;
    if browser && app.is_some() {
        return Err(CliFail::BadArgs(
            "--app and --browser are mutually exclusive",
        ));
    }
    if url.is_some() && !browser {
        return Err(CliFail::BadArgs("--url requires --browser"));
    }

    let mut req = if browser {
        let mut r = StartSessionRequest::browser(task, session_dir);
        if let Some(u) = url {
            r = r.with_url(u);
        }
        r
    } else {
        let app_name = app.ok_or(CliFail::BadArgs("start requires --app <APP> or --browser"))?;
        StartSessionRequest::app(task, app_name, session_dir)
    };
    if let Some(p) = pid {
        req = req.with_pid(p);
    }
    if let Some(w) = window {
        req = req.with_window(w);
    }
    if let Some(wid) = window_id {
        req = req.with_window_id(wid);
    }
    if let Some(m) = mode {
        req = req.with_mode(m);
    }
    if let Some(auth) = authority {
        req = req.with_authority(auth);
    }
    if filmed {
        req = req.with_filmed(true);
    }
    if let Some(prof) = profile {
        req = req.with_performance_profile(prof);
    }
    if timeline {
        req = req.with_timeline(true);
    }

    let client = global.build_client()?;
    let (started, _handle) = client.start_session(req).map_err(CliFail::Client)?;
    Ok(CmdResult::ok(start_session_json(&started)))
}

fn cmd_look(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    let mut opts = footwork_client::ObserveOptions::default();
    while let Some(arg) = args.next() {
        let tok = arg
            .to_str()
            .ok_or(CliFail::BadArgs("non-UTF-8 argument for look"))?;
        if parse_global_flag(tok, args, global)? {
            continue;
        }
        match tok {
            "--no-screenshot" => opts.no_screenshot = true,
            "--menu-bar" => opts.menu_bar = true,
            "--text" => {
                let raw = next_str(args)?;
                opts.text_chars = Some(
                    raw.parse::<usize>()
                        .map_err(|_| CliFail::BadArgs("invalid --text integer"))?,
                );
            }
            _ => return Err(CliFail::BadArgs("unknown option for look")),
        }
    }
    let handle = global.attach()?;
    let obs = handle.observe_with(&opts).map_err(CliFail::Client)?;
    Ok(CmdResult::ok(observation_json(&obs)))
}

fn cmd_preflight(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    let mut plan: Option<PathBuf> = None;
    while let Some(arg) = args.next() {
        let tok = arg
            .to_str()
            .ok_or(CliFail::BadArgs("non-UTF-8 argument for preflight"))?;
        if parse_global_flag(tok, args, global)? {
            continue;
        }
        match tok {
            "--plan" => plan = Some(next_path(args)?),
            _ => return Err(CliFail::BadArgs("unknown option for preflight")),
        }
    }
    let plan = plan.ok_or(CliFail::BadArgs("preflight requires --plan <PATH>"))?;
    let handle = global.attach()?;
    let outcome = handle.preflight(&plan).map_err(CliFail::Client)?;
    let exit_code = if outcome.is_ready() { 0 } else { EXIT_REFUSED };
    Ok(CmdResult {
        exit_code,
        payload: preflight_json(&outcome),
        stderr_note: None,
    })
}

fn cmd_action(
    op: ActionOp,
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    let (flags, pos) = parse_action_args(args, global, op == ActionOp::Scroll)?;
    let snapshot_id = flags
        .snapshot_id
        .clone()
        .ok_or(CliFail::BadArgs("missing required --snapshot-id"))?;
    let request_id = flags
        .request_id
        .clone()
        .ok_or(CliFail::BadArgs("missing required --request-id"))?;

    let req = match op {
        ActionOp::Click => {
            if pos.len() != 1 {
                return Err(CliFail::BadArgs("click requires <TARGET>"));
            }
            ActionRequest::click(request_id, snapshot_id, parse_action_target(&pos[0])?)
        }
        ActionOp::Type => {
            if pos.len() != 2 {
                return Err(CliFail::BadArgs("type requires <TARGET> <TEXT>"));
            }
            ActionRequest::type_text(
                request_id,
                snapshot_id,
                parse_action_target(&pos[0])?,
                pos[1].clone(),
            )
        }
        ActionOp::Append => {
            if pos.len() != 2 {
                return Err(CliFail::BadArgs("append requires <TARGET> <TEXT>"));
            }
            ActionRequest::append_text(
                request_id,
                snapshot_id,
                parse_action_target(&pos[0])?,
                pos[1].clone(),
            )
        }
        ActionOp::Enter => {
            if pos.len() != 1 {
                return Err(CliFail::BadArgs("enter requires <TARGET>"));
            }
            ActionRequest::enter(request_id, snapshot_id, parse_action_target(&pos[0])?)
        }
        ActionOp::Hover => {
            if pos.len() != 1 {
                return Err(CliFail::BadArgs("hover requires <TARGET>"));
            }
            ActionRequest::hover(request_id, snapshot_id, parse_action_target(&pos[0])?)
        }
        ActionOp::Scroll => {
            if pos.is_empty() || pos.len() > 2 {
                return Err(CliFail::BadArgs(
                    "scroll requires <DIRECTION_OR_TARGET> [TARGET]",
                ));
            }
            if let Some(dir) = ScrollDirection::parse(&pos[0]) {
                let target = match (&flags.scroll_target_flag, pos.get(1)) {
                    (Some(_), Some(_)) => {
                        return Err(CliFail::BadArgs(
                            "scroll cannot combine --target with a second positional target",
                        ));
                    }
                    (Some(t), None) | (None, Some(t)) => Some(parse_action_target(t)?),
                    (None, None) => None,
                };
                ActionRequest::scroll(request_id, snapshot_id, Some(dir), target)
            } else {
                if flags.scroll_target_flag.is_some() || pos.len() > 1 {
                    return Err(CliFail::BadArgs(
                        "scroll target form takes a single <TARGET> without --target",
                    ));
                }
                ActionRequest::scroll_target(request_id, snapshot_id, parse_action_target(&pos[0])?)
            }
        }
        ActionOp::Drag => {
            if pos.len() != 2 {
                return Err(CliFail::BadArgs("drag requires <SRC> <DST>"));
            }
            ActionRequest::drag(
                request_id,
                snapshot_id,
                parse_action_target(&pos[0])?,
                parse_action_target(&pos[1])?,
            )
        }
        ActionOp::Key => {
            if pos.is_empty() {
                return Err(CliFail::BadArgs("key requires at least one key token"));
            }
            ActionRequest::key(request_id, snapshot_id, pos)
        }
        ActionOp::Hotkey => {
            if pos.is_empty() {
                return Err(CliFail::BadArgs("hotkey requires at least one key token"));
            }
            ActionRequest::hotkey(request_id, snapshot_id, pos)
        }
        ActionOp::Menu => {
            if pos.is_empty() {
                return Err(CliFail::BadArgs("menu requires a menu path"));
            }
            let joined = pos.join(" ");
            let segments: Vec<String> = joined
                .split('>')
                .map(|s| s.trim().to_owned())
                .filter(|s| !s.is_empty())
                .collect();
            if segments.is_empty() {
                return Err(CliFail::BadArgs("menu path must be non-empty"));
            }
            ActionRequest::menu(request_id, snapshot_id, segments)
        }
        ActionOp::Navigate => {
            if pos.len() != 1 {
                return Err(CliFail::BadArgs("navigate requires <URL>"));
            }
            ActionRequest::navigate(request_id, snapshot_id, pos[0].clone())
        }
    };

    let req = apply_common_action_flags(req, flags)?;
    let handle = global.attach()?;
    let SubmitOutcome::Action(action) = handle.submit(req).map_err(CliFail::Client)?;
    let exit_code = match action.phase() {
        Phase::Resolved | Phase::Replayed => 0,
        Phase::Refused => EXIT_REFUSED,
        Phase::Pending => EXIT_PENDING,
    };
    Ok(CmdResult {
        exit_code,
        payload: action_json(&action),
        stderr_note: None,
    })
}

fn cmd_status(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    let mut query = StatusQuery::default();
    while let Some(arg) = args.next() {
        let tok = arg
            .to_str()
            .ok_or(CliFail::BadArgs("non-UTF-8 argument for status"))?;
        if parse_global_flag(tok, args, global)? {
            continue;
        }
        match tok {
            "--operation" => query.operation_id = Some(next_str(args)?),
            "--reconcile" => query.reconcile = true,
            _ => return Err(CliFail::BadArgs("unknown option for status")),
        }
    }
    let handle = global.attach()?;
    let status = handle.status(&query).map_err(CliFail::Client)?;
    Ok(CmdResult::ok(session_status_json(&status)))
}

fn cmd_stop(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    let mut operation_id: Option<String> = None;
    while let Some(arg) = args.next() {
        let tok = arg
            .to_str()
            .ok_or(CliFail::BadArgs("non-UTF-8 argument for stop"))?;
        if parse_global_flag(tok, args, global)? {
            continue;
        }
        match tok {
            "--operation" => operation_id = Some(next_str(args)?),
            _ => return Err(CliFail::BadArgs("unknown option for stop")),
        }
    }
    let handle = global.attach()?;
    let ack = handle
        .request_stop(operation_id.as_deref())
        .map_err(CliFail::Client)?;
    Ok(CmdResult::ok(stop_ack_json(&ack)))
}

fn cmd_done(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    let mut req = DoneRequest::new();
    let mut positional_only = false;
    while let Some(arg) = args.next() {
        if positional_only {
            if req.answer.is_some() {
                return Err(CliFail::BadArgs("done accepts at most one [ANSWER]"));
            }
            req.answer = Some(
                arg.into_string()
                    .map_err(|_| CliFail::BadArgs("non-UTF-8 answer argument"))?,
            );
            continue;
        }
        if let Some(tok) = arg.to_str() {
            if tok == "--" {
                positional_only = true;
                continue;
            }
            if parse_global_flag(tok, args, global)? {
                continue;
            }
            match tok {
                "--no-judge" => {
                    req.no_judge = true;
                    continue;
                }
                "--context-from" => {
                    req.context_from.push(next_path(args)?);
                    continue;
                }
                _ if tok.starts_with('-') => {
                    return Err(CliFail::BadArgs("unknown option for done"));
                }
                _ => {}
            }
        }
        if req.answer.is_some() {
            return Err(CliFail::BadArgs("done accepts at most one [ANSWER]"));
        }
        req.answer = Some(
            arg.into_string()
                .map_err(|_| CliFail::BadArgs("non-UTF-8 answer argument"))?,
        );
    }
    let handle = global.attach()?;
    let done = handle.done(req).map_err(CliFail::Client)?;
    Ok(CmdResult::ok(done_output_json(&done)))
}

fn cmd_control_status(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    while let Some(arg) = args.next() {
        let tok = arg
            .to_str()
            .ok_or(CliFail::BadArgs("non-UTF-8 argument for control-status"))?;
        if !parse_global_flag(tok, args, global)? {
            return Err(CliFail::BadArgs("unexpected argument for control-status"));
        }
    }
    let client = global.build_client()?;
    let status = client.control_status().map_err(CliFail::Client)?;
    Ok(CmdResult::ok(control_status_json(&status)))
}

fn cmd_take_begin(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    while let Some(arg) = args.next() {
        let tok = arg
            .to_str()
            .ok_or(CliFail::BadArgs("non-UTF-8 argument for take-begin"))?;
        if !parse_global_flag(tok, args, global)? {
            return Err(CliFail::BadArgs("unexpected argument for take-begin"));
        }
    }
    let handle = global.attach()?;
    let boundary = handle.begin_take().map_err(CliFail::Client)?;
    Ok(CmdResult::ok(take_boundary_json(&boundary)))
}

fn cmd_take_end(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    while let Some(arg) = args.next() {
        let tok = arg
            .to_str()
            .ok_or(CliFail::BadArgs("non-UTF-8 argument for take-end"))?;
        if !parse_global_flag(tok, args, global)? {
            return Err(CliFail::BadArgs("unexpected argument for take-end"));
        }
    }
    let handle = global.attach()?;
    let boundary = handle.end_take().map_err(CliFail::Client)?;
    Ok(CmdResult::ok(take_boundary_json(&boundary)))
}

fn cmd_take_export(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    let mut media: Option<PathBuf> = None;
    let mut capture: Option<PathBuf> = None;
    let mut frames: Option<PathBuf> = None;
    let mut output: Option<PathBuf> = None;

    while let Some(arg) = args.next() {
        let tok = arg
            .to_str()
            .ok_or(CliFail::BadArgs("non-UTF-8 argument for take-export"))?;
        if parse_global_flag(tok, args, global)? {
            continue;
        }
        match tok {
            "--media" => media = Some(next_path(args)?),
            "--capture" => capture = Some(next_path(args)?),
            "--frames" => frames = Some(next_path(args)?),
            "--output" => output = Some(next_path(args)?),
            _ => return Err(CliFail::BadArgs("unknown option for take-export")),
        }
    }

    let req = ExportTakeRequest {
        media: media.ok_or(CliFail::BadArgs("take-export requires --media"))?,
        capture: capture.ok_or(CliFail::BadArgs("take-export requires --capture"))?,
        frames: frames.ok_or(CliFail::BadArgs("take-export requires --frames"))?,
        output: output.ok_or(CliFail::BadArgs("take-export requires --output"))?,
    };
    let handle = global.attach()?;
    let out = handle.export_closed_take(&req).map_err(CliFail::Client)?;
    Ok(CmdResult::ok(take_export_json(&out)))
}

fn cmd_take_verify(
    args: &mut impl Iterator<Item = OsString>,
    global: &mut GlobalOpts,
) -> Result<CmdResult, CliFail> {
    let mut export_dir: Option<PathBuf> = None;
    let mut media: Option<PathBuf> = None;
    let mut capture: Option<PathBuf> = None;
    let mut frames: Option<PathBuf> = None;
    let mut require_private_permissions = true;
    let mut positional_only = false;

    while let Some(arg) = args.next() {
        if positional_only {
            if export_dir.is_some() {
                return Err(CliFail::BadArgs(
                    "unexpected extra positional for take-verify",
                ));
            }
            export_dir = Some(PathBuf::from(arg));
            continue;
        }
        if let Some(tok) = arg.to_str() {
            if tok == "--" {
                positional_only = true;
                continue;
            }
            if parse_global_flag(tok, args, global)? {
                continue;
            }
            match tok {
                "--media" => {
                    media = Some(next_path(args)?);
                    continue;
                }
                "--capture" => {
                    capture = Some(next_path(args)?);
                    continue;
                }
                "--frames" => {
                    frames = Some(next_path(args)?);
                    continue;
                }
                "--allow-non-private" => {
                    require_private_permissions = false;
                    continue;
                }
                _ if tok.starts_with('-') => {
                    return Err(CliFail::BadArgs("unknown option for take-verify"));
                }
                _ => {}
            }
        }
        if export_dir.is_some() {
            return Err(CliFail::BadArgs(
                "unexpected extra positional for take-verify",
            ));
        }
        export_dir = Some(PathBuf::from(arg));
    }

    let export_dir = export_dir.ok_or(CliFail::BadArgs("take-verify requires <EXPORT_DIR>"))?;
    let external_recorder = match (media, capture, frames) {
        (Some(media), Some(capture), Some(frames)) => Some(ExternalRecorderFiles {
            media,
            capture,
            frames,
        }),
        (None, None, None) => None,
        _ => {
            return Err(CliFail::BadArgs(
                "--media, --capture, and --frames must be supplied together",
            ));
        }
    };

    let opts = ProofVerifyOptions {
        require_private_permissions,
        external_recorder,
    };
    match verify_take_proof(&export_dir, &opts) {
        Ok(verified) => Ok(CmdResult::ok(verified_proof_json(&verified))),
        Err(err) => {
            let kind = err.kind();
            Ok(CmdResult {
                exit_code: EXIT_REFUSED,
                payload: json!({
                    "schema": PROOF_VERDICT_SCHEMA_V1,
                    "valid": false,
                    "structural_only": true,
                    "backend": STANDALONE_BACKEND,
                    "error_kind": kind,
                }),
                stderr_note: Some(format!("error: {kind}")),
            })
        }
    }
}

fn capabilities_json(caps: &Capabilities) -> Value {
    let supported_ops: Vec<&str> = caps
        .supported_action_result_ops()
        .into_iter()
        .map(ActionOp::as_str)
        .collect();
    json!({
        "supported_ops": supported_ops,
        "supports_action_result_click": caps.supports_action_result_click(),
        "supports_action_result_status": caps.supports_action_result_status(),
        "supports_cooperative_stop": caps.supports_cooperative_stop(),
        "action_result": caps.action_result.as_ref().map(|a| json!({
            "schema": a.schema,
            "prefix": a.prefix,
            "commands": a.commands,
        })),
        "stop": caps.stop.as_ref().map(|s| json!({
            "schema": s.schema,
            "command": s.command,
            "cooperative_pre_dispatch": s.cooperative_pre_dispatch,
            "cancellable_gestures": s.cancellable_gestures,
        })),
    })
}

fn start_session_json(s: &StartSessionOutput) -> Value {
    json!({
        "session": s.session,
        "mode": s.mode,
        "app": s.app,
        "pid": s.pid,
        "window_id": s.window_id,
        "posture": s.posture,
        "step": s.step,
        "snapshot_id": s.snapshot_id,
        "title": s.title,
        "url": s.url,
        "elements_count": s.elements_count,
        "elements_complete": s.elements_complete,
        "coordination_token": s.coordination_token,
        "filmed": s.filmed.as_ref().map(|f| json!({
            "profile": f.profile,
            "take_ended": f.take_ended,
        })),
        "take": s.take,
        "authority": s.authority,
        "session_id": s.session_id,
        "browser_tab": s.browser_tab,
    })
}

fn observation_json(obs: &Observation) -> Value {
    json!({
        "schema": obs.schema,
        "version": obs.version,
        "snapshot_id": obs.snapshot_id,
        "app": obs.app,
        "title": obs.title,
        "incomplete": obs.incomplete,
        "secrets_withheld": obs.secrets_withheld,
        "elements": obs.elements.iter().map(|el| json!({
            "id": el.id,
            "role": el.role,
            "label": el.label,
            "operations": el.operations,
            "value": el.value,
            "section": el.section,
        })).collect::<Vec<_>>(),
        "page_text": {
            "chars": obs.page_text.chars,
            "shown": obs.page_text.shown,
            "truncated": obs.page_text.truncated,
        },
        "menu_bar": obs.menu_bar,
    })
}

fn preflight_json(outcome: &PreflightOutcome) -> Value {
    let report = outcome.report();
    json!({
        "schema": report.schema,
        "ready": report.ready,
        "route": report.route,
        "dispatched": report.dispatched,
        "authorized": report.authorized,
        "recheck_at_dispatch": report.recheck_at_dispatch,
        "step_count": report.steps.len(),
        "first_blocker": report.first_blocker.as_ref().map(|b| json!({
            "step": b.step,
            "axis": b.axis,
            "status": b.status.map(|s| s.as_str()),
            "code": b.code,
            "remediation": b.remediation,
        })),
    })
}

fn effect_str(effect: &Effect) -> &str {
    effect.as_str()
}

fn action_json(action: &ActionResult) -> Value {
    json!({
        "schema": action.schema(),
        "op": action.op().as_str(),
        "phase": action.phase().as_str(),
        "dispatched": action.dispatched(),
        "may_have_dispatched": action.may_have_dispatched(),
        "effect": action.effect().map(effect_str),
        "delivery": action.delivery(),
        "code": action.code(),
        "session_ref": action.session_ref(),
        "operation_id": action.operation_id(),
        "action_id": action.action_id(),
        "take_id": action.take_id(),
        "snapshot_id": action.snapshot_id(),
        "readback_snapshot_id": action.readback_snapshot_id(),
    })
}

fn session_status_json(status: &SessionStatus) -> Value {
    let detail = match &status.kind {
        SessionStatusKind::Ordinary(ord) => json!({
            "kind": "ordinary",
            "session": ord.session,
            "session_id": ord.session_id,
            "status": ord.status,
            "mode": ord.mode,
            "app": ord.app,
            "pid": ord.pid,
            "window_id": ord.window_id,
            "posture": ord.posture,
            "step": ord.step,
            "snapshot_id": ord.snapshot_id,
            "coordination_token": ord.coordination_token,
            "has_pending": ord.pending.is_some(),
        }),
        SessionStatusKind::Durable(dur) => json!({
            "kind": "durable",
            "authority": dur.authority,
            "session_id": dur.session_id,
            "operations": dur.operations.iter().map(|op| json!({
                "operation_id": op.operation_id,
                "client_token": op.client_token,
                "state": op.state,
                "disposition": op.disposition,
                "phase": op.phase,
                "is_unresolved": op.is_unresolved(),
            })).collect::<Vec<_>>(),
            "domain_unresolved_count": dur.domain_unresolved.len(),
        }),
    };
    json!({
        "is_durable": status.is_durable(),
        "session_ref": status.session_ref(),
        "has_pending_or_unresolved": status.has_pending_or_unresolved(),
        "release_uncertain": status.release_uncertain(),
        "action": status.action().map(action_json),
        "detail": detail,
    })
}

fn stop_ack_json(ack: &StopAck) -> Value {
    json!({
        "schema": ack.schema,
        "acknowledged": ack.acknowledged,
        "stop_id": ack.stop_id,
        "session_ref": ack.session_ref,
        "operation_id": ack.operation_id,
        "revoked_tokens": ack.revoked_tokens,
        "settlement": ack.settlement.as_str(),
    })
}

fn done_output_json(done: &DoneOutput) -> Value {
    json!({
        "closed": done.closed,
        "status": done.status,
        "session": done.session,
        "band": done.band,
        "judge_skipped": done.judge_skipped,
        "effect_verification": done.effect_verification,
    })
}

fn control_status_json(ctrl: &ControlStatus) -> Value {
    json!({
        "requests": ctrl.requests.iter().map(|r| json!({
            "seq": r.seq,
            "token": r.token,
            "owner": r.owner,
            "desktop": r.desktop,
            "resources": r.resources,
            "state": r.state,
            "reservation": r.reservation,
            "pid": r.pid,
            "inherited": r.inherited,
        })).collect::<Vec<_>>(),
        "reservations": ctrl.reservations.iter().map(|r| json!({
            "token": r.token,
            "owner": r.owner,
            "desktop": r.desktop,
            "resources": r.resources,
            "state": r.state,
            "owner_pid": r.owner_pid,
            "creator_alive": r.creator_alive,
            "owner_alive": r.owner_alive,
        })).collect::<Vec<_>>(),
    })
}

fn take_boundary_json(b: &TakeBoundary) -> Value {
    json!({
        "take": b.take,
        "boundary": b.boundary.as_str(),
        "clock": b.clock,
        "ledger": b.ledger,
    })
}

fn take_export_json(out: &TakeExportOutput) -> Value {
    json!({
        "output": out.output,
        "files": out.files,
        "binding": {
            "schema": out.binding.schema,
            "take": out.binding.take,
            "clock": out.binding.clock,
            "window_id": out.binding.window_id,
            "window": out.binding.window,
            "content": out.binding.content,
            "media_sha256": out.binding.media_sha256,
            "capture_sha256": out.binding.capture_sha256,
            "frames_sha256": out.binding.frames_sha256,
            "session_sha256": out.binding.session_sha256,
            "gestures_sha256": out.binding.gestures_sha256,
            "events_sha256": out.binding.events_sha256,
        },
    })
}

fn verified_proof_json(verified: &VerifiedTakeProof) -> Value {
    json!({
        "schema": PROOF_VERDICT_SCHEMA_V1,
        "valid": true,
        "structural_only": verified.structural_only,
        "backend": STANDALONE_BACKEND,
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
    })
}

fn dispatch() -> Result<Option<CmdResult>, CliFail> {
    let mut args = env::args_os().skip(1);
    let mut global = GlobalOpts::default();

    let subcommand = loop {
        let Some(arg) = args.next() else {
            return Err(CliFail::BadArgs("missing subcommand"));
        };
        let tok = arg
            .to_str()
            .ok_or(CliFail::BadArgs("non-UTF-8 command argument"))?;
        match tok {
            "-h" | "--help" => {
                print_usage();
                return Ok(None);
            }
            "-V" | "--version" => {
                println!("footwork-ctl {}", env!("CARGO_PKG_VERSION"));
                return Ok(None);
            }
            _ if parse_global_flag(tok, &mut args, &mut global)? => continue,
            _ if tok.starts_with('-') => {
                return Err(CliFail::BadArgs("unknown global option"));
            }
            _ => break tok.to_owned(),
        }
    };

    let result = match subcommand.as_str() {
        "capabilities" => cmd_capabilities(&mut args, &mut global)?,
        "start" => cmd_start(&mut args, &mut global)?,
        "look" => cmd_look(&mut args, &mut global)?,
        "preflight" => cmd_preflight(&mut args, &mut global)?,
        "click" => cmd_action(ActionOp::Click, &mut args, &mut global)?,
        "type" => cmd_action(ActionOp::Type, &mut args, &mut global)?,
        "append" => cmd_action(ActionOp::Append, &mut args, &mut global)?,
        "scroll" => cmd_action(ActionOp::Scroll, &mut args, &mut global)?,
        "enter" => cmd_action(ActionOp::Enter, &mut args, &mut global)?,
        "hover" => cmd_action(ActionOp::Hover, &mut args, &mut global)?,
        "drag" => cmd_action(ActionOp::Drag, &mut args, &mut global)?,
        "key" => cmd_action(ActionOp::Key, &mut args, &mut global)?,
        "hotkey" => cmd_action(ActionOp::Hotkey, &mut args, &mut global)?,
        "menu" => cmd_action(ActionOp::Menu, &mut args, &mut global)?,
        "navigate" => cmd_action(ActionOp::Navigate, &mut args, &mut global)?,
        "status" => cmd_status(&mut args, &mut global)?,
        "stop" => cmd_stop(&mut args, &mut global)?,
        "done" => cmd_done(&mut args, &mut global)?,
        "control-status" => cmd_control_status(&mut args, &mut global)?,
        "take-begin" => cmd_take_begin(&mut args, &mut global)?,
        "take-end" => cmd_take_end(&mut args, &mut global)?,
        "take-export" => cmd_take_export(&mut args, &mut global)?,
        "take-verify" => cmd_take_verify(&mut args, &mut global)?,
        _ => return Err(CliFail::BadArgs("unknown subcommand")),
    };
    Ok(Some(result))
}

fn main() -> ExitCode {
    match dispatch() {
        Ok(None) => ExitCode::SUCCESS,
        Ok(Some(res)) => {
            println!("{}", res.payload);
            if let Some(note) = res.stderr_note {
                eprintln!("{note}");
            }
            ExitCode::from(res.exit_code)
        }
        Err(CliFail::BadArgs(reason)) => {
            let err_json = json!({
                "error": {
                    "kind": "invalid_args",
                    "message": reason,
                }
            });
            println!("{err_json}");
            eprintln!("error: invalid_args: {reason}");
            ExitCode::from(EXIT_BAD_ARGS)
        }
        Err(CliFail::Client(err)) => {
            let err_json = json!({
                "error": {
                    "kind": err.kind(),
                    "may_have_dispatched": err.may_have_dispatched(),
                    "message": err.to_string(),
                }
            });
            println!("{err_json}");
            eprintln!("error: {}", err.kind());
            ExitCode::from(EXIT_CLIENT_ERROR)
        }
    }
}
