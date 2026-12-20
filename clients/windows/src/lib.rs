//! Freefall client for Windows.
//!
//! The session, protocol, safety and privacy rules come from
//! `freefall-client-core`. This crate adds the Windows backends:
//!
//! - capture: Windows.Graphics.Capture. Full screen (the default): one
//!   monitor item. Private mode (opt-in): one item per top-level window of
//!   the bound process (pid plus creation time), composited on black; no
//!   window, no frame ([`frame`], [`winlist`], `win::capture`).
//! - accessibility: UI Automation, one cache request on the target's own
//!   windows; password fields are never read ([`uia`], `win::ax`).
//! - input: UIA patterns (Invoke, Toggle, Select, Value, SetFocus) for
//!   element lines and posted window messages for raw lines in background
//!   mode, never moving the pointer ([`background`]); SendInput tagged with
//!   EVENT_TAG only in drive mode, refused while a modifier is held ([`keys`]).
//! - user monitor: low-level keyboard and mouse hooks; Esc twice stops
//!   everything, user input takes over ([`hooks`], `win::monitor`).
//!
//! Everything that decides something is OS-neutral and tested on any OS.
//! The `win` module only calls the Windows APIs and is compiled on Windows
//! (checked from a Mac with `make check-windows`).

pub mod background;
pub mod brain;
#[cfg(any(windows, test))]
mod display;
pub mod frame;
pub mod hooks;
pub mod keys;
pub mod uia;
pub mod winlist;

#[cfg(windows)]
pub mod win;

use freefall_client_core::consent::Gate;
use freefall_client_core::fakes;
use freefall_client_core::runner::{self, Args, FAKE_TARGET, RunHooks};

pub const CLIENT_NAME: &str = concat!(
    "freefall-windows/",
    env!("CARGO_PKG_VERSION_MAJOR"),
    ".",
    env!("CARGO_PKG_VERSION_MINOR")
);

/// Shown before the first frame: what is shared, with whom, and how to stop.
pub fn disclosure(a: &Args) -> String {
    disclosure_on(a, None)
}

fn disclosure_on(a: &Args, display: Option<u32>) -> String {
    let what = match &a.private {
        Some(name) => format!("only the windows of {name} (Private mode)"),
        None => format!("your full screen (display {})", display.unwrap_or(1)),
    };
    format!(
        "Freefall is sharing {what} with the brain at {} until this run ends. \
         Windows draws a yellow border around what is shared. Press Esc twice to stop everything. \
         Esc twice may not reach Freefall while a window running as administrator has focus; \
         click another window first, or close this terminal to stop.",
        a.brain
    )
}

#[derive(Debug, PartialEq)]
enum Command {
    ListApps,
    CheckCapture,
    ListDisplays,
    Session(Args, Option<u32>),
}

fn parse_command(args: &[String]) -> Result<Command, String> {
    const LIST: &str = "--list-apps";
    const CHECK: &str = "--check-capture";
    match args {
        [arg] if arg == LIST => Ok(Command::ListApps),
        [arg] if arg == CHECK => Ok(Command::CheckCapture),
        [arg] if arg == "--list-displays" => Ok(Command::ListDisplays),
        _ => runner::parse_args_with_display(args).map(|(a, display)| Command::Session(a, display)),
    }
}

#[test]
fn local_flag_is_only_special_in_option_position() {
    let parse = |args: &[&str]| parse_command(&args.iter().map(|s| s.to_string()).collect::<Vec<_>>());
    assert_eq!(parse(&["--list-apps"]), Ok(Command::ListApps));
    assert_eq!(parse(&["--check-capture"]), Ok(Command::CheckCapture));
    for (flag, other) in [("--list-apps", "--check-capture"), ("--check-capture", "--list-apps")] {
        let Command::Session(a, _) = parse(&["--text", flag, "--private", other]).unwrap() else {
            panic!("option values must not trigger a local operation");
        };
        assert_eq!(a.text.as_deref(), Some(flag));
        assert_eq!(a.private.as_deref(), Some(other));
        assert_eq!(parse(&["--text", flag, "--help"]).unwrap_err(), runner::USAGE);
        for args in [["--fake", flag], [flag, "--fake"], [flag, other]] {
            assert_eq!(parse(&args).unwrap_err(), format!("use {flag} on its own"));
        }
    }
}

#[test]
fn local_names_as_values_do_not_change_the_fake_backend() {
    for local in ["--list-apps", "--check-capture", "--list-displays"] {
        let args = ["--display", "1", "--text", local, "--fake"].map(String::from);
        let Command::Session(session, Some(1)) = parse_command(&args).unwrap() else {
            panic!("selecting a display must preserve the session");
        };
        assert!(session.fake);
        assert_eq!(session.text.as_deref(), Some(local));
        let missing = ["--display", "--fake", local].map(String::from);
        assert_eq!(parse_command(&missing).unwrap_err(), "--display needs a value");
        for field in ["--text", "--private"] {
            let args = [field, local, "--fake"].map(String::from);
            let Command::Session(a, _) = parse_command(&args).unwrap() else {
                panic!("a local name in value position must not start a local operation");
            };
            assert!(a.fake);
            let value = if field == "--text" { a.text } else { a.private };
            assert_eq!(value.as_deref(), Some(local));

            // Omitting that value must not turn --fake into a real session.
            let missing = [field, "--fake", local].map(String::from);
            assert_eq!(parse_command(&missing).unwrap_err(), format!("{field} needs a value"));
        }
    }
}

/// The binary: `--fake` runs the fake backends on any OS; otherwise the real
/// Windows backends (Windows only).
pub fn main() -> i32 {
    let args: Vec<String> = std::env::args().skip(1).collect();
    // A local query only. Never start the brain, capture, or install hooks.
    let (a, display) = match parse_command(&args) {
        Ok(Command::ListApps) => return runner::exit_code(list_apps()),
        Ok(Command::CheckCapture) => return runner::exit_code(check_capture()),
        Ok(Command::ListDisplays) => return runner::exit_code(list_displays()),
        Ok(Command::Session(a, display)) => (a, display),
        Err(e) => {
            eprintln!("{e}");
            if e.ends_with(runner::USAGE) {
                eprintln!("       freefall-windows --list-apps    list local names for --private");
                eprintln!("       freefall-windows --check-capture    check support locally without taking a frame");
                eprintln!("       --list-displays or --display N (full screen only)");
            }
            return 2;
        }
    };
    let print = |line: String| println!("{line}");
    let result = if a.fake {
        // --fake never starts a brain: it is the Start menu entry's check
        // for one that already answers.
        if display.is_some_and(|id| id != 1) {
            eprintln!("--fake has only display 1");
            return 2;
        }
        let backends = fakes::backends(a.private.as_ref().map(|_| FAKE_TARGET)).0;
        runner::run_with_output(CLIENT_NAME, &a, backends, RunHooks::fake(), print).map_err(explain)
    } else {
        run_real(&a, display, print)
    };
    runner::exit_code(result)
}

#[cfg(windows)]
fn check_capture() -> Result<(), String> {
    win::init()?;
    win::capture::check_support()?;
    println!("Windows.Graphics.Capture reports support in this session. No frame was captured.");
    Ok(())
}

#[cfg(not(windows))]
fn check_capture() -> Result<(), String> {
    Err("--check-capture requires Windows".into())
}

#[cfg(windows)]
fn list_apps() -> Result<(), String> {
    use std::io::Write;

    win::init()?;
    let names = winlist::private_app_names(
        &win::probe::raw_windows(),
        &win::probe::start_time,
        &win::probe::image_path,
    );
    if names.is_empty() {
        eprintln!("No apps found for --private. Open or restore an app window and try again.");
    }
    let mut out = std::io::stdout().lock();
    for name in names {
        writeln!(out, "{name}").map_err(|e| e.to_string())?;
    }
    Ok(())
}

#[cfg(not(windows))]
fn list_apps() -> Result<(), String> {
    Err("--list-apps requires Windows".into())
}

#[cfg(windows)]
fn list_displays() -> Result<(), String> {
    win::init()?;
    win::capture::list_displays()
}

#[cfg(not(windows))]
fn list_displays() -> Result<(), String> {
    Err("--list-displays requires Windows".into())
}

/// A real run, with the bundled brain started first when none listens
/// (public #1213), before anything is shared.
fn run_real(a: &Args, display: Option<u32>, print: impl FnMut(String)) -> Result<(), String> {
    // Resolve a requested number before a potentially slow brain startup.
    #[cfg(windows)]
    let selected = if let Some(number) = display {
        win::init()?;
        Some((number, win::capture::select_display(number)?))
    } else {
        None
    };
    #[cfg(not(windows))]
    let selected = display;
    let exe = std::env::current_exe().unwrap_or_default();
    let ensured = brain::ensure(&a.brain, &exe, brain::START_WAIT)?;
    let mut started = ensured.started;
    if let Some(b) = &started {
        for note in b.notes() {
            eprintln!("brain: {note}");
        }
    }
    // The brain may listen on the next free port (another program held the asked one).
    let a = &Args {
        brain: ensured.url,
        ..a.clone()
    };
    let owner_token = ensured.owner_token;
    // A run without --text only checks the connection: no capture backend,
    // no input hooks; the fake ones stand in and no frame is sent. It still
    // proves the token of the brain this run started.
    let result = if a.text.is_none() {
        let backends = fakes::backends(None).0;
        let hooks = RunHooks {
            owner_token,
            ..RunHooks::fake()
        };
        runner::run_with_output(CLIENT_NAME, a, backends, hooks, print)
    } else {
        real(a, owner_token, selected, print)
    };
    match &mut started {
        // The brain this run started: if it died, its own output says why.
        Some(b) => result.map_err(|e| match b.exited() {
            Some(why) => format!("{e}\n{why}"),
            None => e,
        }),
        None => result.map_err(explain),
    }
}

/// "cannot reach the brain" alone does not say what to do: add how to start
/// one. Only for a brain this run did not start.
pub fn explain(error: String) -> String {
    if error.starts_with("cannot reach the brain:") {
        format!("{error}\n{}", brain::START_HINT)
    } else {
        error
    }
}

#[cfg(windows)]
fn real(
    a: &Args,
    owner_token: Option<String>,
    selected: Option<(u32, win::capture::DisplayHandle)>,
    output: impl FnMut(String),
) -> Result<(), String> {
    // An explicit selection already initialized Windows for monitor enumeration.
    if selected.is_none() {
        win::init()?;
    }
    let (number, handle) = selected.unzip();
    let target = a.private.as_deref().map(win::find_target).transpose()?;
    let backends = win::backends_on_display(
        target,
        a.mode == freefall_client_core::protocol::Mode::Background,
        handle,
    )?;
    let monitor = win::monitor::Monitor::start()?;
    let hooks = RunHooks {
        // Unused without --private (full screen binds nothing).
        target: target.unwrap_or(FAKE_TARGET),
        // The session owns the monitor; the hooks come off when it ends.
        user_events: Box::new(move || monitor.drain()),
        // What is shared, printed once the user said yes.
        consent: Some(Gate::terminal(a.yes).sharing(disclosure_on(a, number))),
        owner_token,
    };
    runner::run_with_output(CLIENT_NAME, a, backends, hooks, output)
}

#[cfg(not(windows))]
fn real(a: &Args, owner_token: Option<String>, _: Option<u32>, _: impl FnMut(String)) -> Result<(), String> {
    let _ = RunHooks {
        target: FAKE_TARGET,
        user_events: Box::new(Vec::new),
        consent: Some(Gate::terminal(a.yes)),
        owner_token,
    };
    Err("the real Windows backends run on Windows only; use --fake here".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn client_name_reports_the_package_release() {
        let release = CLIENT_NAME.strip_prefix("freefall-windows/").unwrap();
        assert!(release.split('.').eq(env!("CARGO_PKG_VERSION").split('.').take(2)));
    }

    #[test]
    fn the_disclosure_names_what_is_shared() {
        let full = runner::parse_args(&["--fake".to_string()]).unwrap();
        assert!(disclosure_on(&full, Some(2)).contains("full screen (display 2)"));
        assert!(disclosure(&full).contains("full screen"));
        assert!(disclosure(&full).contains("Esc twice"));
        assert!(
            disclosure(&full).contains("running as administrator has focus"),
            "the hooks' known gap is said"
        );
        let private = runner::parse_args(&["--private".to_string(), "notepad".to_string()]).unwrap();
        assert!(disclosure(&private).contains("only the windows of notepad"));
    }

    #[test]
    fn a_refused_brain_says_how_to_start_one() {
        let refused = "cannot reach the brain: connection refused (os error 10061)".to_string();
        let explained = explain(refused.clone());
        assert!(explained.starts_with(&refused));
        assert!(explained.contains("freefall-brain.cmd"), "{explained}");
        assert!(explained.contains("--port"), "{explained}");
        let other = "handshake failed: bad response".to_string();
        assert_eq!(explain(other.clone()), other);
    }

    #[test]
    fn real_backends_say_where_they_run() {
        #[cfg(not(windows))]
        assert!(
            real(&runner::parse_args(&[]).unwrap(), None, None, |_| {})
                .unwrap_err()
                .contains("Windows only")
        );
    }
}
